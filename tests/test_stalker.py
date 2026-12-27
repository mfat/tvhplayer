import json
import socket
import threading
import time

import pytest
import requests

from tests.fake_portal import MAC, VIDEO, FakePortal
from builds import optional
from tvhplayer.core import stalker
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.guide_feeds import GuideCache, GuideError, GuideSource
from tvhplayer.core.playlist import STOPPED
from tvhplayer.core.playlist_source import PlaylistSource, same_source, saved_source_key, source_key
from tvhplayer.core.stalker import (
    LOGIN_NEEDED, LOGIN_REFUSED, NO_LIST, PORTAL_FAILED, PORTAL_REFUSED, Portal, clean_mac, decode_reply, endpoints,
    guide_rows, load_portal, needs_new_link, portal_account, portal_identity, portal_location, portal_name,
)
from tvhplayer.core.stalker_helper import PortalHelper, channel_path, read_path

HLS_PROBE, probe_options = optional('core.ffmpeg_starter', 'HLS_PROBE', 'probe_options')
ffmpeg_command, plan_channels = optional('core.stream_commands', 'ffmpeg_command', 'plan_channels')
moved_channels, = optional('core.playlist_sync', 'moved_channels')

STATE = 'a' * 32


@pytest.fixture
def fake():
    made = []

    def make(**options):
        made.append(FakePortal(**options))
        return made[-1]

    yield make
    for portal in made:
        portal.close()
        assert not portal.wrong


@pytest.fixture
def helper():
    made = PortalHelper()
    yield made
    made.stop()


def location(portal, **account):
    return portal_location(portal.address, MAC, **account)


def load(portal, **account):
    return load_portal(Portal(location(portal, **account)), lambda cmd: f'http://local/{cmd}', STATE)


def serve(helper, portal):
    helper.set_accounts([{'source_type': 'stalker', 'state_id': STATE, 'location': location(portal)}])
    helper.start()
    return helper.address(STATE, 'ffrt http://localhost/ch/1%3A2')


# Addresses and accounts

@pytest.mark.parametrize('text', ['00:1a:79:12:34:56', '00-1A-79-12-34-56', ' 001a.7912.3456 '])
def test_a_mac_address_is_read_however_it_is_written(text):
    assert clean_mac(text) == MAC


@pytest.mark.parametrize('text', ['', None, '00:1A:79', '00:1A:79:12:34:5G', '00:1A:79:12:34:56:78'])
def test_other_text_is_not_a_mac_address(text):
    assert clean_mac(text) == ''


def test_an_account_survives_being_saved():
    saved = portal_location('tv.example:8080/c/', MAC, 'me', 'p&s=ü', device='D1')
    server, account = portal_account(saved)
    assert server == 'http://tv.example:8080/c/'
    assert account == {'mac': MAC, 'login': 'me', 'password': 'p&s=ü', 'serial': '', 'device': 'D1', 'device2': ''}
    assert portal_name(saved) == 'tv.example'


@pytest.mark.parametrize('server', ['', 'ftp://x/', 'http://', 'http://[bad'])
def test_an_unusable_portal_address_is_refused(server):
    assert portal_location(server, MAC) == ''


def test_a_new_password_is_the_same_account_and_another_mac_is_not():
    first = portal_location('http://TV.example/c/', MAC, 'me', 'old')
    assert portal_identity(first) == portal_identity(portal_location('http://tv.example/c', MAC, 'me', 'new'))
    assert portal_identity(first) != portal_identity(portal_location('http://tv.example/c/', '00:1A:79:00:00:01'))


def test_the_source_type_is_saved():
    source = PlaylistSource('P', portal_location('http://a/c/', MAC, password='1'), 'builtin', source_type='stalker')
    again = PlaylistSource.from_dict(json.loads(json.dumps(source.to_dict())))
    assert again.source_type == 'stalker' and same_source(source, again)
    assert saved_source_key(source.to_dict()) == source_key(source)
    assert PlaylistSource.from_dict({'source_type': 'other'}).source_type == 'm3u'


def test_the_addresses_tried():
    assert [url for url, _ in endpoints('http://a:80/c/')] == [
        'http://a:80/server/load.php', 'http://a:80/portal.php', 'http://a:80/stalker_portal/server/load.php']
    assert endpoints('http://a/x/portal.php') == [('http://a/x/portal.php', 'http://a/x/')]


def test_which_channels_need_a_new_link():
    fixed = {'cmd': 'ffmpeg http://cdn.example/1.ts', 'use_http_tmp_link': '0', 'use_load_balancing': 0}
    assert not needs_new_link(fixed)
    for change in ({'use_http_tmp_link': 1}, {'use_load_balancing': '1'}, {'cmd': 'ffrt http://localhost/ch/1'},
                   {'cmd': 'ffrt4://ch/1'}, {'cmd': 'http://[bad'}):
        assert needs_new_link(dict(fixed, **change))
    assert needs_new_link({'cmd': fixed['cmd']})


# Reading channels

@pytest.mark.servers
def test_channels_become_a_playlist(fake):
    portal = fake()
    playlist = load(portal)
    assert [entry.name for entry in playlist.entries] == ['Channel 1', 'Channel 2', 'Channel 3']
    first = playlist.entries[0]
    assert first.groups == ['news']
    assert first.attrs == {'portal-id': '1', 'tvg-id': 'ch1.nl', 'tvg-chno': '1',
                           'tvg-logo': f'http://127.0.0.1:{portal.port}/misc/logos/320/1.png'}
    assert playlist.max_connections == 3
    plans, skipped = plan_channels(playlist, 'ffmpeg')
    assert [plan.key for plan in plans] == ['portal:1', 'portal:2', 'portal:3'] and not skipped


def test_one_empty_answer_is_asked_again(fake, monkeypatch):
    portal = fake(empty_lists=1)
    session = Portal(location(portal))
    waits = []
    assert len(session.channels(pause=waits.append)) == 3
    assert waits == [2] and portal.count('get_ordered_list') == 0


def test_no_channels_is_an_error_so_none_are_removed(fake):
    session = Portal(location(fake(empty_lists=9)))
    with pytest.raises(PlaylistError) as error:
        session.channels(pause=lambda _seconds: None)
    assert str(error.value) == NO_LIST


def test_channels_page_by_page(fake):
    session = Portal(location(fake(paged=True, count=7)))
    assert len(session.channels(pause=lambda _seconds: None)) == 7


def test_half_a_list_is_an_error(fake):
    session = Portal(location(fake(paged=True, count=7, short=2)))
    with pytest.raises(PlaylistError):
        session.channels(pause=lambda _seconds: None)


def test_a_portal_without_sign_in(fake):
    portal = fake(simple=True)
    assert len(load(portal).entries) == 3
    assert portal.count('handshake') == 1


def test_a_relative_link(fake):
    portal = fake(relative=True)
    address = Portal(location(portal)).link('ffrt http://localhost/ch/1%3A2')
    assert address == f'http://127.0.0.1:{portal.port}/live/secret1'


OWN = 'ffmpeg http://cdn.example/play/live.php?mac=x&stream=42&extension=ts'


@pytest.mark.parametrize('reply, cmd, address', [
    # The channel's number is missing, but its own address has it.
    ({'cmd': 'ffmpeg http://cdn.example/play/live.php?stream=&play_token=t'}, OWN,
     'http://cdn.example/play/live.php?stream=42&play_token=t'),
    ({'cmd': 'http://cdn.example/play/live.php?mac=x&stream='}, OWN,
     'http://cdn.example/play/live.php?mac=x&stream=42'),
    ({'cmd': 'http://cdn.example/1.ts?upstream=&a=1'}, OWN, 'http://cdn.example/1.ts?upstream=&a=1'),
    # The portal's own name for itself.
    ({'cmd': 'ffrt http://localhost:81/live/1.ts'}, OWN, 'http://127.0.0.1:{port}/live/1.ts'),
    ({'url': 'http://cdn.example/2.ts'}, OWN, 'http://cdn.example/2.ts'),
    ('ffmpeg http://cdn.example/3.ts', OWN, 'http://cdn.example/3.ts'),
    # Nothing new: the channel's own address, when it is a real one.
    (False, OWN, OWN.split()[1]),
    ({'cmd': ''}, OWN, OWN.split()[1]),
])
def test_links_some_portals_get_wrong(fake, reply, cmd, address):
    portal = fake(reply=reply)
    assert Portal(location(portal)).link(cmd) == address.replace('{port}', str(portal.port))


@pytest.mark.parametrize('reply', [False, {'cmd': ''}, {'cmd': 'http://cdn.example/live.php?stream='}])
def test_no_link_and_no_address_is_an_error(fake, reply):
    with pytest.raises(PlaylistError):
        Portal(location(fake(reply=reply))).link('ffrt http://localhost/ch/1_')


def test_channels_the_whole_list_leaves_out(fake):
    portal = fake(adult=3)
    entries = load(portal).entries
    assert [entry.name for entry in entries][3:] == ['Late 0', 'Late 1', 'Late 2']
    assert entries[-1].groups == ['For adults']


def test_a_portal_that_lists_everything_is_not_asked_again(fake):
    portal = fake()
    load(portal)
    assert portal.count('get_ordered_list') == 0


def test_left_out_channels_that_cannot_be_read_stop_the_import(fake):
    with pytest.raises(PlaylistError):
        load(fake(adult=3, adult_fails=True))


@pytest.mark.parametrize('options, account, message', [
    ({'reject': True}, {}, PORTAL_REFUSED),
    ({'login': 'right'}, {}, LOGIN_NEEDED),
    ({'login': 'right'}, {'login': 'me', 'password': 'wrong'}, LOGIN_REFUSED),
    ({'garbage': True}, {}, PORTAL_FAILED),
])
def test_refusals_are_told_apart(fake, options, account, message):
    portal = fake(**options)
    with pytest.raises(PlaylistError) as error:
        load(portal, **account)
    assert str(error.value) == message
    assert portal.count('get_profile') <= 2


def test_a_user_name_and_password(fake):
    assert len(load(fake(login='right'), login='me', password='right').entries) == 3


def test_a_portal_that_is_not_there():
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', 0))
        address = portal_location(f'http://127.0.0.1:{taken.getsockname()[1]}/c/', MAC)
        with pytest.raises(PlaylistError) as error:
            Portal(address, timeout=1).channels()
    assert str(error.value) == PORTAL_FAILED


def test_a_silent_portal_times_out(fake):
    portal = fake()
    portal.gate.clear()
    begun = time.monotonic()
    with pytest.raises(PlaylistError):
        Portal(portal_location(f'http://127.0.0.1:{portal.port}/portal.php', MAC), timeout=0.2).link('x')
    assert time.monotonic() - begun < 5


def test_reading_can_be_stopped(fake):
    with pytest.raises(PlaylistError) as error:
        Portal(location(fake())).channels(cancelled=lambda: True)
    assert str(error.value) == STOPPED


def test_an_ended_session_signs_in_once_for_all_threads(fake):
    portal = fake()
    session = Portal(location(portal))
    session.link('a:2')
    portal.token += 1  # a box signed in
    results = []
    threads = [threading.Thread(target=lambda: results.append(session.link('a:2'))) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert len(results) == 6
    assert portal.count('handshake') == 2


def test_reporting_in_never_takes_the_account_back(fake):
    portal = fake()
    session = Portal(location(portal))
    session.link('a:2')
    session.keep_alive()
    portal.token += 1
    with pytest.raises(stalker.SessionEnded):
        session.keep_alive()
    assert portal.count('handshake') == 1


# A long list

def big_reply(count=11741):
    row = {'name': 'Tricky "data":[ name \\', 'cmd': 'ffmpeg http://localhost/ch/1_', **{f'f{i}': 'x' * 10 for i in range(45)}}
    return json.dumps({'js': {'total_items': count, 'data': [dict(row, id=str(at)) for at in range(count)], 'page': 0}})


def test_a_long_list_is_decoded_as_json_does():
    text = big_reply(3000)
    assert decode_reply(text) == json.loads(text)
    assert decode_reply('{"js": {"data": []}}') == {'js': {'data': []}}
    padded = json.dumps({'js': {'note': 'x' * 600_000, 'data': []}, 'data': [1]})
    assert decode_reply(padded) == json.loads(padded)
    with pytest.raises(ValueError):
        decode_reply(text[:-100])


def longest_gap(work):
    """The longest another thread stood still during ``work``."""
    done = threading.Event()
    gaps = []

    def watch():
        last = time.perf_counter()
        while not done.is_set():
            time.sleep(0.001)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    watcher = threading.Thread(target=watch)
    watcher.start()
    work()
    done.set()
    watcher.join()
    return max(gaps)


def test_other_threads_run_while_a_long_list_is_decoded():
    text = big_reply()
    # json.loads alone held every thread for about 200 ms.
    assert longest_gap(lambda: decode_reply(text)) < 0.1


# The helper

def test_a_channel_address_reads_back():
    for cmd in ('ffrt http://localhost/ch/1%3A2', 'ü?&#/ x'):
        assert read_path(channel_path(STATE, cmd)) == (STATE, cmd)
    for path in ('', '/', '/portal/x/YQ', f'/portal/{STATE}/', f'/portal/{STATE}/_w'):
        assert read_path(path) is None


def test_each_opening_gets_a_new_link(fake, helper):
    portal = fake()
    address = serve(helper, portal)
    for _ in range(3):
        assert requests.get(address, timeout=10).content == VIDEO
    assert portal.made == 3 and portal.count('handshake') == 1
    # The first showed that the stream needs no login; ffmpeg opens the others itself.
    assert requests.get(address, timeout=10, allow_redirects=False).status_code == 302


def test_a_stream_that_needs_the_login_passes_through(fake, helper):
    address = serve(helper, fake(signed=True))
    for _ in range(2):
        reply = requests.get(address, timeout=10, allow_redirects=False)
        assert reply.status_code == 200 and reply.content == VIDEO


def test_a_stream_elsewhere_is_never_given_the_login(helper):
    class Elsewhere(Portal):
        def link(self, _cmd):
            return 'http://cdn.example/1.ts?token=x'

    helper._portal_class = Elsewhere
    helper.set_accounts([{'source_type': 'stalker', 'state_id': STATE, 'location': portal_location('http://a/', MAC)}])
    helper.start()
    reply = requests.get(helper.address(STATE, 'x'), timeout=10, allow_redirects=False)
    assert reply.status_code == 302 and reply.headers['Location'] == 'http://cdn.example/1.ts?token=x'


def test_an_hls_stream_is_opened_by_ffmpeg(fake, helper):
    address = serve(helper, fake(hls=True))
    assert requests.get(address, timeout=10, allow_redirects=False).status_code == 302


def test_unknown_and_removed_playlists_are_refused(fake, helper):
    address = serve(helper, fake())
    assert requests.get(address.replace(STATE, 'b' * 32), timeout=10).status_code == 404
    helper.set_accounts([])
    assert requests.get(address, timeout=10).status_code == 404


def test_a_refused_account_ends_the_request(fake, helper):
    assert requests.get(serve(helper, fake(reject=True)), timeout=10).status_code == 502


def test_a_changed_password_starts_a_new_session(helper):
    old, new = (portal_location('http://a/', MAC, 'me', word) for word in ('old', 'new'))
    helper.set_accounts([{'source_type': 'stalker', 'state_id': STATE, 'location': old}])
    session = helper.portal(old)
    assert helper.portal(old) is session
    helper.set_accounts([{'source_type': 'stalker', 'state_id': STATE, 'location': new}])
    assert helper.portal(old) is not session


@pytest.mark.alone
def test_stopping_ends_streams_at_once(fake, helper):
    address = serve(helper, fake(signed=True, endless=True))
    started, ended = threading.Event(), threading.Event()

    def play():
        try:
            with requests.get(address, stream=True, timeout=10) as reply:
                for _chunk in reply.iter_content(65536):
                    started.set()
        except requests.RequestException:
            pass
        ended.set()

    threading.Thread(target=play, daemon=True).start()
    assert started.wait(10)
    begun = time.monotonic()
    helper.stop()
    assert time.monotonic() - begun < 0.2
    assert ended.wait(5) and not helper.running
    helper.stop()


def test_a_taken_port_is_replaced(helper):
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert helper.start(port) not in (0, port)
    assert helper.start(port) == helper.port


def test_a_free_port_is_kept():
    first = PortalHelper()
    port = first.start()
    first.stop()
    deadline = time.monotonic() + 5
    second = PortalHelper()
    while second.start(port) != port and time.monotonic() < deadline:
        second.stop()
        time.sleep(0.05)
    assert second.port == port
    second.stop()


@pytest.mark.servers
def test_channels_follow_the_helper_to_a_new_port():
    mine = ffmpeg_command('/usr/bin/ffmpeg', f'http://127.0.0.1:4000{channel_path(STATE, "a b")}', name='One "1"')
    rows = [{'uuid': 'a', 'iptv_url': mine},
            {'uuid': 'b', 'iptv_url': ffmpeg_command('ffmpeg', 'http://127.0.0.1:4000/portal/other')},
            {'uuid': 'c', 'iptv_url': ffmpeg_command('ffmpeg', 'http://a/portal/x')}, {'uuid': 'd'}]
    assert moved_channels(rows, 5000) == [{'uuid': 'a', 'iptv_url': mine.replace(':4000/', ':5000/')}]
    assert moved_channels(rows, 4000) == []


@pytest.mark.servers
def test_ffmpeg_looks_longer_at_a_portal_channel():
    assert probe_options(f'http://127.0.0.1:4000{channel_path(STATE, "a")}') == HLS_PROBE
    assert probe_options('http://a.example/portal/1.ts') != HLS_PROBE


# The guide

NOW = 1_800_000_000


def programmes(count=2, **more):
    return [dict({'name': f'Show {at}', 'descr': 'A & B', 'start_timestamp': str(NOW + at * 3600),
                  'stop_timestamp': NOW + at * 3600 + 3600}, **more) for at in range(count)]


@pytest.fixture
def cache(tmp_path, helper):
    return GuideCache(tmp_path / 'guides', portal_guide=helper.write_guide)


def test_the_portals_guide_joins_its_channels(fake, helper, cache):
    portal = fake(xmltv=False, guide={'1': programmes(), '3': programmes(1), '99': programmes()})
    serve(helper, portal)
    playlist = load(portal)
    assert playlist.guide_url == f'portal:{STATE}'
    summary = cache.refresh(playlist.guide_url)
    assert summary.programmes == 3 and summary.no_zone == 0
    ids = [entry.attrs['tvg-id'] for entry in playlist.entries]
    assert len(set(ids)) == 3 and set(summary.channels) == {ids[0], ids[2]}
    first = summary.channels[ids[0]]
    assert first == {'names': ['Channel 1'], 'programmes': 2, 'last': NOW + 2 * 3600}
    assert '<desc>A &amp; B</desc>' in open(cache.file(playlist.guide_url), encoding='utf-8').read()


def test_the_portals_own_guide_ids_are_kept(fake, helper, cache):
    portal = fake(guide={'2': programmes()})
    serve(helper, portal)
    assert cache.refresh(f'portal:{STATE}').channels['ch2.nl']['programmes'] == 2
    assert load(portal).entries[1].attrs['tvg-id'] == 'ch2.nl'


def test_a_shorter_guide_when_the_portal_cannot_send_a_long_one(fake, helper, cache):
    portal = fake(guide={'1': programmes()}, guide_limit=24)
    serve(helper, portal)
    assert cache.refresh(f'portal:{STATE}').programmes == 2
    assert portal.count('get_epg_info') == 3


@pytest.mark.parametrize('change', [
    {'guide': None}, {'guide_limit': 1}, {'empty_lists': 9}, {'guide': {'1': [{'name': 'No times'}, 'x', None]}},
])
def test_a_failed_guide_keeps_the_last_one(fake, helper, cache, change):
    portal = fake(guide={'1': programmes()})
    serve(helper, portal)
    cache.refresh(f'portal:{STATE}')
    portal.options.update(change)
    with pytest.raises(GuideError):
        cache.refresh(f'portal:{STATE}')
    assert cache.summary(f'portal:{STATE}').programmes == 2


def test_a_guide_can_be_stopped_and_needs_its_playlist(fake, helper, cache):
    serve(helper, fake(guide={'1': programmes()}))
    with pytest.raises(GuideError) as error:
        cache.refresh(f'portal:{STATE}', cancelled=lambda: True)
    assert str(error.value) == STOPPED
    with pytest.raises(GuideError):
        cache.refresh(f"portal:{'b' * 32}")


def test_a_guide_cut_short_is_asked_for_again(fake, helper, cache):
    portal = fake(guide={'1': programmes()}, guide_cut=1)
    serve(helper, portal)
    assert cache.refresh(f'portal:{STATE}').programmes == 2
    portal.options['guide_cut'] = 9
    with pytest.raises(GuideError) as error:
        cache.refresh(f'portal:{STATE}')
    assert str(error.value) == stalker.GUIDE_CUT_SHORT


def test_another_guide_serves_channels_the_portal_has_no_programmes_for(fake, helper, cache, tmp_path):
    from tvhplayer.core.guide_feeds import build_index
    from tvhplayer.core.guide_match import ServerChannel, assign

    portal = fake(guide={'1': programmes()})
    serve(helper, portal)
    other = tmp_path / 'other.xml'
    other.write_text('<tv><channel id="ch2.nl"><display-name>Two</display-name></channel>'
                     '<programme start="20270101000000 +0000" stop="20270101010000 +0000" channel="ch2.nl">'
                     '<title>x</title></programme></tv>')
    sources = [GuideSource(f'portal:{STATE}', 'builtin'), GuideSource(str(other), 'builtin')]
    for source in sources:
        cache.refresh(source.location)
    channels = [ServerChannel(uuid=str(at), name='', epg_ids=(f'ch{at}.nl',)) for at in (1, 2, 3)]
    found = assign(channels, build_index(cache, sources), {})
    assert {uuid: made.channel.source for uuid, made in found.items()} == {
        '1': f'portal:{STATE}', '2': str(other)}


def test_a_guide_that_is_too_large_is_asked_for_shorter(fake, helper, cache, monkeypatch):
    portal = fake(guide={'1': programmes(300)})
    serve(helper, portal)
    monkeypatch.setattr(stalker, 'MAX_REPLY_BYTES', 20_000)
    with pytest.raises(GuideError):
        cache.refresh(f'portal:{STATE}')
    assert portal.count('get_epg_info') == len(stalker.GUIDE_HOURS) + 1


def test_characters_xml_cannot_hold_are_left_out(fake, helper, cache):
    serve(helper, fake(guide={'1': programmes(name='Bad \x00\x0b\ud800 <name>')}))
    assert cache.refresh(f'portal:{STATE}').programmes == 2


def test_guide_replies_of_every_shape():
    rows = {'1': programmes(), '2': []}
    for reply in ({'js': {'data': rows}}, {'js': rows}):
        assert dict(guide_rows(json.dumps(reply))) == rows
    for reply in ({'js': {'data': []}}, {'js': []}, {'js': False}, {'js': {'data': {}}}):
        assert list(guide_rows(json.dumps(reply))) == []
    with pytest.raises(ValueError):
        list(guide_rows(json.dumps({'js': {'data': rows}})[:-60]))


def test_other_threads_run_while_a_long_guide_is_read():
    text = json.dumps({'js': {'data': {str(at): programmes(60) for at in range(4000)}}})
    longest = longest_gap(lambda: [None for _ in guide_rows(text)])
    assert longest < 0.1, (len(text), longest)


# With the built-in server

@pytest.mark.builtin
def test_the_helper_lives_as_long_as_the_server(tmp_path, monkeypatch, qapp):
    import tvhplayer.builtin_supervisor as module

    supervisor = module.BuiltinSupervisor(None, tmp_path)
    monkeypatch.setattr(supervisor, '_start_attempt', lambda: supervisor._set_status('starting'))
    monkeypatch.setattr(module, 'stop_leftover_servers', lambda _folder: [])
    supervisor.binary = tmp_path / 'tvheadend'
    supervisor.start()
    assert not supervisor.portals.running  # nothing needs it
    supervisor.stop()
    supervisor.portals.set_accounts(
        [{'source_type': 'stalker', 'state_id': STATE, 'location': portal_location('http://a/', MAC)}])
    supervisor.start()
    assert supervisor.portals.running and supervisor.portal_port == supervisor.portals.port
    supervisor.stop()
    assert not supervisor.portals.running


@pytest.mark.builtin
def test_channels_on_the_server_take_a_new_port(monkeypatch):
    from tvhplayer.core import builtin_server

    old = ffmpeg_command('/usr/bin/ffmpeg', f'http://127.0.0.1:4000{channel_path(STATE, "a")}', name='One')
    other = ffmpeg_command('/usr/bin/ffmpeg', 'http://a/1.ts')
    saved = []
    monkeypatch.setattr(builtin_server, '_post_json', lambda *_a, **_k: {
        'entries': [{'uuid': 'a', 'iptv_url': old}, {'uuid': 'b', 'iptv_url': other}]})
    monkeypatch.setattr(builtin_server, '_post', lambda _port, _path, form, *_a, **_k: saved.extend(
        json.loads(form['node'])) or True)
    changed = builtin_server.use_ffmpeg_starter(
        1, which=lambda _name: '/usr/bin/ffmpeg', starter=lambda _path: '/x/ffmpeg', portal_port=5000)
    assert changed == 2
    assert {row['uuid']: row['iptv_url'] for row in saved} == {
        'a': old.replace('/usr/bin/ffmpeg', '/x/ffmpeg').replace(':4000/', ':5000/'),
        'b': other.replace('/usr/bin/ffmpeg', '/x/ffmpeg')}


@pytest.mark.slow
def test_tvheadend_plays_a_portal_channel_again_and_again(tmp_path, fake, qapp):
    """The real server, with the port of the helper changing between two starts."""
    import shutil
    import subprocess

    from PyQt6.QtTest import QTest

    from tvhplayer.builtin_supervisor import BuiltinSupervisor
    from tvhplayer.core.builtin_server import find_bundled_binary
    from tvhplayer.core.playlist_sync import ffmpeg_for_server, sync_playlist
    from tvhplayer.core.server_guide_update import update_server_guide
    from tvhplayer.core.tvh_admin import TvhAdmin

    binary = find_bundled_binary()
    if binary is None or not shutil.which('ffmpeg'):
        pytest.skip('needs Tvheadend and ffmpeg')
    video = tmp_path / 'v.ts'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25', '-f', 'lavfi', '-i', 'sine',
                    '-t', '20', '-c:v', 'mpeg2video', '-b:v', '2M', '-c:a', 'mp2', str(video)], check=True, timeout=60)
    begun = int(time.time()) // 3600 * 3600
    portal = fake(video=video.read_bytes(), xmltv=False, guide={
        str(number): [{'name': f'Show {at}?', 'start_timestamp': begun + at * 3600,
                       'stop_timestamp': begun + at * 3600 + 3600} for at in range(24)] for number in (1, 2, 3)})
    source = PlaylistSource('Box', location(portal), 'builtin', source_type='stalker', state_id=STATE)

    def run(supervisor):
        supervisor.portals.set_accounts([source.to_dict()])
        ready = []
        supervisor.ready.connect(lambda *ports: ready.append(ports))
        supervisor.start()
        for _ in range(600):
            if ready:
                break
            QTest.qWait(50)
        assert ready, supervisor.log_text()[-2000:]
        return {'name': 'B', 'url': f'http://127.0.0.1:{ready[0][0]}', 'builtin': True,
                'username': supervisor.username, 'password': supervisor.password}

    def play(server, uuid):
        size = 0
        with requests.get(f"{server['url']}/stream/channel/{uuid}?profile=pass", stream=True, timeout=30,
                          auth=(server['username'], server['password'])) as reply:
            assert reply.status_code == 200
            for chunk in reply.iter_content(65536):
                size += len(chunk)
                if size > 500_000:
                    return size
        return size

    first = BuiltinSupervisor(binary, tmp_path / 'config')
    try:
        server = run(first)
        helper = first.portals
        playlist = load_portal(helper.portal(source.location), lambda cmd: helper.address(STATE, cmd), STATE)
        plans, _ = plan_channels(playlist, ffmpeg_for_server(server))
        with TvhAdmin(server) as admin:
            assert sync_playlist(admin, source, plans, check=False).added == 3
        for _ in range(100):
            rows = requests.get(f"{server['url']}/api/channel/list", timeout=10,
                                auth=(server['username'], server['password'])).json()['entries']
            if len(rows) == 3:
                break
            time.sleep(0.1)
        assert len(rows) == 3
        for _ in range(2):
            assert play(server, rows[0]['key']) > 500_000
        assert portal.made >= 2
        with TvhAdmin(server) as admin:
            report = update_server_guide(
                admin, server, GuideCache(tmp_path / 'guides', portal_guide=helper.write_guide),
                [GuideSource(playlist.guide_url, 'builtin', name='Box guide')], {})
        assert (report.channels, report.covered, report.failed) == (3, 3, {})
        # The guide window's search, with what the server would take for a pattern.
        from tvhplayer.core.backend import create_backend
        from tvhplayer.core.guide import literal
        from tvhplayer.core.models import EpgQuery

        backend = create_backend(server)
        try:
            def found(text, **more):
                return [event.title for event in backend.query_epg(
                    EpgQuery(title=literal(text) or None, fulltext=True, ends_after=begun, limit=201, **more))]

            taken = time.monotonic()
            while not found('Show 5?') and time.monotonic() - taken < 20:
                time.sleep(0.2)
            assert found('show 5?') == ['Show 5?'] * 3 and found('Show .') == []
            assert found('Show 5?', starts_before=begun + 3600) == []
        finally:
            backend.close()
    finally:
        first.stop()
    again = BuiltinSupervisor(binary, tmp_path / 'config')
    # Another program has the last port now.
    blocker = socket.socket()
    try:
        blocker.bind(('127.0.0.1', 0))
        blocker.listen()
        again.portal_port = blocker.getsockname()[1]
        server = run(again)
        assert again.portal_port != first.portal_port
        for _ in range(100):
            with TvhAdmin(server) as admin:
                urls = [row['iptv_url'] for row in admin.list_muxes(source.network_uuid, fields=('uuid', 'iptv_url'))]
            if urls and all(f':{again.portal_port}/portal/' in url for url in urls):
                break
            time.sleep(0.1)
        assert play(server, rows[0]['key']) > 500_000
    finally:
        blocker.close()
        again.stop()


def _count_programmes(_server, cache, sources, _choices, force, **callbacks):
    """What a guide update does in its own process, up to the server."""
    from tvhplayer.core.guide_update import refresh_sources

    failed = refresh_sources(cache, sources, force, **callbacks)
    return failed, [cache.summary(source.location) and cache.summary(source.location).programmes for source in sources]


@pytest.mark.servers
def test_the_guide_reaches_the_process_that_loads_it(fake, helper, cache):
    # That process has no session with the portal, and the guide failed there every time.
    from tvhplayer.core.guide_process import run_guide_update

    portal = fake(guide={'1': programmes()})
    serve(helper, portal)
    source = GuideSource(f'portal:{STATE}', 'builtin', name='Box guide')
    assert run_guide_update({}, cache, [source], {}, update=_count_programmes) == ({}, [2])
    assert source.updated and not source.error
    # A copy that is not due is used as it is.
    asked = portal.count('get_epg_info')
    run_guide_update({}, cache, [source], {}, update=_count_programmes)
    assert portal.count('get_epg_info') == asked
    # A failure keeps the copy, with the portal's own reason.
    portal.options['reject'] = True
    helper.set_accounts([])
    serve(helper, portal)
    failed, counts = run_guide_update({}, cache, [source], {}, True, update=_count_programmes)
    assert failed == {'Box guide': PORTAL_REFUSED} and counts == [2]
