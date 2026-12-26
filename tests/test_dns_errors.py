import logging
import socket

import pytest
import requests

from builds import optional
from tvhplayer.core import dns_errors, playlist, updates, xmltv
from tvhplayer.core.dns_errors import dns_problem, report, report_server_line, server_dns_failure, server_problem
from tvhplayer.core.errors import PlaylistError, TvhConnectionError
from tvhplayer.core.models import ServerConfig

playlist_sync = optional('core.playlist_sync')
HtspConnection, = optional('core.htsp_connection', 'HtspConnection')
HttpBackend, = optional('core.http_backend', 'HttpBackend')

FFMPEG = ('2026-12-23 10:00:00.000 [  ERROR] spawn: [tcp @ 0x574c6d18c400] '
          'Failed to resolve hostname tv.example: Temporary failure in name resolution')


@pytest.fixture
def no_dns(monkeypatch):
    """Every lookup fails, as with no DNS server. Nothing leaves this computer."""
    def fail(*_args, **_kwargs):
        raise socket.gaierror(socket.EAI_AGAIN, 'getaddrinfo failed')

    monkeypatch.setattr(socket, 'getaddrinfo', fail)
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        monkeypatch.delenv(name, raising=False)


def dns_lines(caplog):
    return [record.getMessage() for record in caplog.records if record.getMessage().startswith('DNS error:')]


def test_a_failed_download_names_the_host_and_not_the_address(no_dns, caplog):
    with pytest.raises(requests.RequestException) as caught:
        requests.get('http://tv.example/get.php?username=me&password=hunter2', timeout=1)

    words = dns_problem(caught.value)

    assert words.startswith("DNS error: the address of 'tv.example' could not be found (no DNS server answered).")
    assert len(dns_lines(caplog)) == 1 and "'tv.example'" in dns_lines(caplog)[0]
    assert 'hunter2' not in words + ''.join(dns_lines(caplog))


@pytest.mark.parametrize('code, words', [
    (socket.EAI_NONAME, 'no such name'), (11001, 'no such name'), (11004, 'the name has no address'),
    (11002, 'no DNS server answered'), (socket.EAI_AGAIN, 'no DNS server answered'),
])
def test_the_reason_is_in_plain_words(code, words):
    assert f'({words})' in dns_problem(socket.gaierror(code, 'getaddrinfo failed'), 'tv.example')


@pytest.mark.parametrize('exc', [
    ConnectionRefusedError('refused'), TimeoutError(), requests.ConnectionError('Connection refused'), ValueError('x')])
def test_other_failures_are_not_called_dns_errors(exc, caplog):
    assert dns_problem(exc) is None
    assert not dns_lines(caplog)


def test_an_error_that_refers_to_itself_does_not_hang():
    error = ValueError('x')
    error.args = (error,)
    assert dns_problem(error) is None


@pytest.mark.servers
@pytest.mark.parametrize('call, kind', [
    (lambda: HttpBackend(ServerConfig(name='Home', url='http://tv.example:9981')).ping(), TvhConnectionError),
    (lambda: HtspConnection('tv.example', 9982).connect(), TvhConnectionError),
    (lambda: playlist._download('http://tv.example/list.m3u', lambda: False), PlaylistError),
    (lambda: xmltv.download_guide('http://tv.example/guide.xml'), PlaylistError),
    (lambda: updates.fetch_latest('1.0'), updates.UpdateCheckError),
])
def test_what_the_app_connects_to_says_it_was_dns(no_dns, call, kind):
    with pytest.raises(kind) as caught:
        call()
    assert str(caught.value).startswith('DNS error: the address of ')


@pytest.mark.servers
def test_the_words_of_an_import_keep_the_dns_reason(no_dns):
    with pytest.raises(TvhConnectionError) as caught:
        HttpBackend(ServerConfig(name='Home', url='http://tv.example:9981')).ping()
    assert "DNS error: the address of 'tv.example'" in playlist_sync.error_message(caught.value, 'Home')


@pytest.mark.parametrize('line, found', [
    (FFMPEG, ('tv.example', 'Temporary failure in name resolution')),
    ('t [ ERROR] iptv: getaddrinfo: tv.example: Name or service not known', ('tv.example', 'Name or service not known')),
    ('t [ ERROR] http: Name or service not known', ('', 'Name or service not known')),
    ('t [  INFO] mpegts: name lookup service scanned', None),
    ('t [ ERROR] spawn: Connection refused', None),
])
def test_the_servers_log_lines_about_names_are_known(line, found):
    assert server_dns_failure(line) == found


def test_a_scan_of_many_channels_writes_a_host_once(monkeypatch, caplog):
    now = [100.0]
    monkeypatch.setattr(dns_errors.time, 'monotonic', lambda: now[0])
    for _ in range(26_000):
        report_server_line(FFMPEG)
    assert len(dns_lines(caplog)) == 1

    now[0] += dns_errors.REPEAT_SECONDS
    report_server_line(FFMPEG)
    assert len(dns_lines(caplog)) == 2
    assert 'It failed 25999 more times' in dns_lines(caplog)[1]


def test_the_hosts_that_are_remembered_are_bounded():
    for number in range(dns_errors.MOST_HOSTS * 3):
        report('x', f'host{number}.example', 'y')
    assert len(dns_errors._reported) <= dns_errors.MOST_HOSTS


def test_the_channel_message_does_not_claim_which_host_the_channel_uses():
    assert server_problem(['']) == 'The TV server reported a DNS error: it could not look up an address.'
    assert "'b.example' and 1 more." in server_problem(['', 'a.example', 'b.example'])
