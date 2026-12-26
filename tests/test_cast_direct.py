"""Direct playlists on a Chromecast: from the provider's stream to what a receiver is given."""

import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from tests.fake_portal import MAC, FakePortal
from tests.test_chromecast import casting  # noqa: F401
from tests.test_direct_window import Window
from tvhplayer.core import cast_relay
from tvhplayer.core.cast_relay import CastRelay
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import Stream
from tvhplayer.core.stalker import portal_location

TS = b'G' + b'\0' * 187


class Provider:
    """Answers only GET with the right headers, and one stream at a time when told to."""

    def __init__(self):
        self.asked, self.refuse, self.video, self.kind = [], 0, TS * 50, 'application/octet-stream'
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                provider.asked.append(self.path)
                if self.headers.get('User-Agent') != 'Box' or self.headers.get('Cookie') != 'k=secret':
                    return self.reply(403, b'')
                if provider.refuse:
                    provider.refuse -= 1
                    return self.reply(403, b'')
                if self.path == '/moved':
                    self.send_response(302)
                    self.send_header('Location', '/list/index')
                    self.send_header('Content-Length', '0')
                    return self.end_headers()
                if self.path == '/list/index':
                    return self.reply(200, b'#EXTM3U\n#EXTINF:5,\nsegment\n', 'text/plain')
                return self.reply(200, provider.video, provider.kind)

            def reply(self, code, body, kind='text/html'):
                self.send_response(code)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(cast_relay, 'PROVIDER_WAIT', 0)
    provider = Provider()
    yield provider
    provider.server.shutdown()
    provider.server.server_close()


@pytest.fixture
def relay(provider):
    relays = []

    def make(path):
        relays.append(CastRelay(provider.url + path, '127.0.0.1', '127.0.0.1',
                                headers={'User-Agent': 'Box', 'Cookie': 'k=secret'}))
        return relays[-1]

    yield make
    for item in relays:
        item.close()


def test_a_stream_is_told_by_how_it_begins(provider, relay):
    live = relay('/live')
    assert live.inspect() == live.detected_content_type == 'video/mp2t'
    answer = requests.get(live.url, timeout=5)
    assert answer.content == provider.video
    # The receiver learns nothing of the provider's login.
    assert 'secret' not in str(answer.headers) and provider.url not in live.url


def test_a_stream_list_is_followed_where_it_was_found(provider, relay):
    moved = relay('/moved')
    assert moved.inspect() == 'application/vnd.apple.mpegurl'
    for _ in range(3):
        text = requests.get(moved.url, timeout=5).text
    # Opening the first address again would begin another stream.
    assert provider.asked.count('/moved') == 1
    segment = text.splitlines()[-1]
    assert segment.startswith(moved.origin) and requests.get(segment, timeout=5).content == provider.video


def test_a_provider_that_still_counts_the_last_stream_is_asked_again(provider, relay):
    provider.refuse = 2
    assert relay('/live').inspect() == 'video/mp2t'
    provider.refuse = 99
    with pytest.raises(requests.HTTPError):
        relay('/live').inspect()


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='needs ffmpeg')
def test_a_broadcast_becomes_something_a_television_plays(provider, relay, tmp_path):
    provider.video = subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25', '-f', 'lavfi', '-i', 'sine',
         '-t', '3', '-c:v', 'mpeg2video', '-c:a', 'mp2', '-f', 'mpegts', '-'],
        capture_output=True, check=True, timeout=30).stdout
    live = relay('/live')
    assert live.inspect() == 'video/mp2t'
    live.convert = True
    answer = requests.get(live.url, timeout=30)
    assert answer.headers['Content-Type'] == 'video/mp4'
    path = tmp_path / 'cast.mp4'
    path.write_bytes(answer.content)
    found = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', path],
                           capture_output=True, text=True, timeout=30).stdout.split()
    assert found == ['h264', 'aac']


def test_the_receiver_gets_the_stream_or_a_plain_reason(casting):  # noqa: F811
    manager, clients = casting
    failed, given = [], []
    manager.failed.connect(failed.append)
    factory = manager._relay_factory
    manager._relay_factory = lambda url, host, **options: given.append((url, options)) or factory(url, host)
    assert manager.play_stream(lambda: Stream('http://tv.invalid/1', {'User-Agent': 'Box'}), 'One')
    assert given == [('http://tv.invalid/1', {'headers': {'User-Agent': 'Box'}})]
    assert clients[-1].media_controller.played[-1][2]['title'] == 'One' and manager.is_playing
    # There are no stream profiles to try.
    manager._load_timeout()
    assert failed == ['Chromecast playback did not start.']

    def broken():
        raise OSError('http://user:secret@tv.invalid')

    manager.play_stream(broken, 'One')
    assert failed[-1] == 'Could not open this channel.'
    # A server's channel after it gets the advice again.
    manager.play('http://tv.invalid/2', 'Two')
    manager._load_timeout()
    assert 'stream profile' in failed[-1]


def test_an_address_that_comes_after_stopping_is_not_cast(casting):  # noqa: F811
    manager, clients = casting
    played = len(clients[-1].media_controller.played)

    def slow():
        manager.stop()
        return Stream('http://tv.invalid/1')

    manager.play_stream(slow, 'One')
    assert len(clients[-1].media_controller.played) == played and not manager.is_playing


@pytest.mark.parametrize('kind', ['playlist', 'portal'])
def test_a_channel_in_the_window_goes_to_the_television(monkeypatch, tmp_path, kind):
    fake = FakePortal() if kind == 'portal' else None
    tv = Window(monkeypatch, tmp_path)
    asked = []
    try:
        if fake:
            tv.source = PlaylistSource('Portal', portal_location(fake.address, MAC), 'direct', source_type='stalker')
        tv.add(guide=False)
        manager = tv.window.cast_manager
        monkeypatch.setattr(type(manager), 'is_connected', property(lambda _self: True))
        monkeypatch.setattr(type(manager), 'connected_name', property(lambda _self: 'Living room'))
        monkeypatch.setattr(manager, 'play_channel', lambda *args: pytest.fail('asked a server'))
        monkeypatch.setattr(manager, 'play_stream', lambda resolve, title: asked.append((resolve(), title)) or True)
        monkeypatch.setattr(manager, 'stop', lambda: None)
        tv.window.play_channel_by_data(tv.channel(0))
        (stream, title), = asked
        assert title == tv.channel(0).name and tv.window._awaiting_playback
        assert 'Living room' in tv.shown[-1]
        if fake:
            assert requests.get(stream.url, timeout=5).ok and not fake.wrong
        else:
            assert stream.url == 'https://t.invalid/A'
        # A recording that needs the only stream still comes first.
        assert tv.features.host.direct_playback(tv.source.state_id) == 1
    finally:
        tv.close()
        if fake:
            fake.close()
    assert not tv.server_calls
