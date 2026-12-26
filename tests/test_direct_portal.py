"""Stalker portals played without a server."""

import time

import pytest
import requests

from tests.fake_portal import MAC, VIDEO, FakePortal
from tests.test_direct_window import Recorder, Window
from tests.test_pyqt6_ui import _make_player
from tvhplayer.core.epg import Epg
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.library import CHANGED, Library
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import SourceClosed
from tvhplayer.core.direct_session import DirectSession
from tvhplayer.core.stalker import portal_location
from tvhplayer.core.stalker_helper import PortalHelper


class World:
    def __init__(self, folder, **options):
        self.folder, self.fake = folder, FakePortal(**options)
        self.source = PlaylistSource(
            'Portal', portal_location(self.fake.address, MAC, 'me', options.get('login', '')), 'direct',
            source_type='stalker')
        self.library = Library(folder / 'library.sqlite3')
        self.helper = PortalHelper()
        self.helper.set_accounts([self.source.to_dict()])
        self.helper.start()

    def session(self, refresh=False):
        return DirectSession(self.folder / 'iptv', self.source, refresh, library=self.library, portals=self.helper)

    def close(self):
        self.helper.stop()
        self.fake.close()


@pytest.fixture
def portal(tmp_path):
    worlds = []

    def make(**options):
        worlds.append(World(tmp_path, **options))
        return worlds[-1]

    yield make
    for world in worlds:
        world.close()


def test_channels_are_listed_and_each_opening_gets_a_new_address(portal):
    world = portal()
    session = world.session()
    loaded = session.load()
    assert [(channel.name, channel.number) for channel in loaded.first] == [
        ('Channel 1', 1), ('Channel 2', 2), ('Channel 3', 3)]
    assert loaded.group_ids == {'news': 1} and loaded.details['connections'] == '3'
    stream = session.resolve(loaded.first[1])
    assert stream.url.startswith(f'http://127.0.0.1:{world.helper.port}/portal/') and stream.headers == {}
    # A player or recorder that opens it again is given another one.
    for made in (1, 2):
        assert requests.get(stream.url, timeout=5).content == VIDEO
        assert world.fake.made == made
    assert world.fake.count('handshake') == 1 and not world.fake.wrong
    session.close()
    with pytest.raises(SourceClosed):
        session.resolve(loaded.first[0])


@pytest.mark.parametrize('options', [{'signed': True}, {'login': 'hunter2'}, {'simple': True}, {'relative': True}])
def test_kinds_of_portals(portal, options):
    world = portal(**options)
    session = world.session()
    stream = session.resolve(session.load().first[0])
    assert requests.get(stream.url, timeout=5).content == VIDEO
    assert 'hunter2' not in stream.url


def test_the_list_opens_without_the_portal_and_failures_keep_it(portal):
    world = portal()
    world.session().load()
    asked = len(world.fake.asked)
    assert world.session().load().size == 3 and len(world.fake.asked) == asked
    world.fake.options['garbage'] = True
    with pytest.raises(PlaylistError):
        world.session(refresh=True).load()
    assert world.session().load().size == 3
    assert not list((world.folder / 'iptv').glob('*.part'))


def test_a_refused_mac_address_is_named(portal):
    with pytest.raises(PlaylistError, match='MAC address'):
        portal(reject=True).session().load()


def test_the_login_is_not_in_the_saved_list(portal):
    world = portal(login='hunter2')
    world.session().load()
    for path in (world.folder / 'iptv').glob('*.sqlite3*'):
        assert b'hunter2' not in path.read_bytes() and MAC.encode() not in path.read_bytes()


@pytest.mark.parametrize('xmltv', [True, False])
def test_a_portals_number_given_to_another_channel(portal, xmltv):
    world = portal(xmltv=xmltv)
    loaded = world.session().load()
    world.library.set_favorite(world.source.state_id, loaded.first[0], True, loaded.open)
    rows = world.fake.rows
    # Renamed, or replaced? Only a guide ID of the portal's own can tell.
    world.fake.rows = lambda: [dict(row, name='New name') if row['id'] == '1' else row for row in rows()]
    renamed = world.session(refresh=True).load()
    assert renamed.first[0].uuid == loaded.first[0].uuid
    saved, = world.library.channels(world.source.state_id)
    assert (saved.state, saved.name) == (('', 'New name') if xmltv else (CHANGED, 'Channel 1'))


def test_the_portals_guide(portal):
    now = int(time.time())
    world = portal(guide={'2': [dict(name='Film', descr='Good', start_timestamp=now - 60, stop_timestamp=now + 60)]},
                   xmltv=False)
    loaded = world.session().load()
    assert loaded.details['guide'] == 'portal:' + world.source.state_id
    guide = Epg(world.folder / 'epg.sqlite3').source(world.source.state_id)
    guide.refresh(loaded.details['guide'], portal_guide=world.helper.write_guide)
    found = guide.now_next(guide.wanted(loaded.first))
    assert {uuid: entry.now.title for uuid, entry in found.items()} == {loaded.first[1].uuid: 'Film'}


def test_one_login_for_the_account_in_the_whole_app(portal):
    world = portal()
    other = PortalHelper()
    other.set_accounts([world.source.to_dict()])
    assert other.portal(world.source.location) is world.helper.portal(world.source.location)
    world.session().load()
    assert world.fake.count('handshake') == 1
    # It lasts while either of them has the account, and no longer.
    session = world.helper.portal(world.source.location)
    world.helper.set_accounts([])
    world.helper.set_accounts([world.source.to_dict()])
    assert world.helper.portal(world.source.location) is session
    for helper in (other, world.helper):
        helper.set_accounts([])
    world.helper.set_accounts([world.source.to_dict()])
    assert world.helper.portal(world.source.location) is not session


def test_a_portal_in_the_window(monkeypatch, tmp_path):
    fake = FakePortal()
    tv = Window(monkeypatch, tmp_path)
    recorders, played = [], []
    try:
        tv.window.new_local_recorder = lambda: recorders.append(Recorder()) or recorders[-1]
        tv.window.config['local_recording_dir'] = str(tmp_path)
        tv.player.play = lambda url, headers=None: played.append(url)
        tv.window.show_add_source()
        wizard = tv.window._add_source
        assert 'Stalker' in wizard.source_page.iptv_radio.accessibleDescription()
        wizard.next()
        radio = wizard.form.kind_radios['stalker']
        assert not radio.isHidden()
        radio.setChecked(True)
        wizard.form.location_input.setText(fake.address)
        wizard.form.mac_input.setText(MAC)
        wizard.next()
        tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
        wizard.next()
        tv.settle()
        assert tv.names() == ['Channel 1', 'Channel 2', 'Channel 3'] and tv.window.current_server() is None
        tv.window.play_channel_by_data(tv.channel(0))
        tv.until(lambda: played, 'playback')
        assert requests.get(played[0], timeout=5).content == VIDEO
        tv.features.toggle_favorite(tv.channel(1))
        tv.features.record(tv.channel(2), 'Film', tv.now, tv.now + 3600)
        tv.until(lambda: recorders, 'the recorder')
        assert requests.get(recorders[0].url, timeout=5).content == VIDEO
        tv.settle()
        saved = tv.window._direct_source()
        assert (saved.source_type, saved.max_streams) == ('stalker', 3)
        tv.close()
        # The saved list and its channels work after a restart.
        tv.window.local_jobs.clear()
        fake.asked.clear()
        tv.open()
        tv.settle()
        # Reading the list asks for the groups too; the guide does not.
        assert len(tv.names()) == 3 and 'get_genres' not in fake.asked
        assert len(tv.features.favorite_keys()) == 1
        tv.window.remove_direct_source(tv.window._direct_source())
        tv.settle()
        assert not tv.features.portals.has_accounts
    finally:
        tv.close()
        fake.close()
    assert not tv.server_calls and not fake.wrong


def test_no_portal_means_no_helper(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        assert not window.direct.portals.running
    finally:
        window.close()
        app.processEvents()
