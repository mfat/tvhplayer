"""Online guides for the empty channels of a TVHeadend server on another computer."""

import json
import time

import pytest

from tests.test_epg import HOUR
from tests.test_online_guide import FILE, Sites
from tests.test_pyqt6_ui import _make_player, _wait_for_channels, _wait_until
from tvhplayer.core import guide_feeds
from tvhplayer.core.epg import Epg
from tvhplayer.core.filled_guide import (
    FilledBackend, channels_without_guide, entry_of, is_filled, record_programme, server_channel_key,
)
from tvhplayer.core.models import Channel, ChannelTag, DvrEntry, EpgEvent, EpgQuery

REMOTE = {'name': 'Remote', 'url': 'http://192.0.2.1:9981'}
TAGS = [ChannelTag('t1', 'UK', htsp_id=7)]
CHANNELS = [Channel(uuid=f'{number:032x}', name=name, number=number, htsp_id=number, tag_ids=['t1'])
            for number, name in enumerate(['UK: BBC One HD', 'UK: Channel 4', 'UK: Film4', 'UK: Dave', 'Unknown'], 1)]


class Server:
    """A server with programmes for Channel 4 only."""

    def __init__(self, now):
        self.now, self.created, self.by_event, self.entries, self.closed = now, [], [], [], 0
        self.own = [EpgEvent(start=now - HOUR, stop=now + HOUR, title="Server's own", channel_uuid=CHANNELS[1].uuid,
                             channel_name=CHANNELS[1].name, event_id=55)]

    def get_channels(self):
        return list(CHANNELS)

    def list_channel_tags(self):
        return TAGS

    def query_epg(self, query):
        if query.offset or query.content_type is not None or query.title and query.title.lower() not in "server's own":
            return []
        return [event for event in self.own if (query.channel is None or query.channel.uuid == event.channel_uuid)
                and (query.starts_before or 1 << 40) > event.start and (query.ends_after or 0) < event.stop]

    def get_now_next_live(self, channels):
        from tvhplayer.core.channel_info import NowNext
        return {event.channel_uuid: NowNext(event) for event in self.own}

    get_now_next = get_now_next_live

    def create_dvr_entry(self, channel, start, stop, title, description='', comment='', event_id=None):
        assert event_id is None or event_id > 0
        self.created.append((channel.name, start, stop, title))
        self.entries.append(DvrEntry(uuid=f'e{len(self.entries)}', title=title, channel_name=channel.name, start=start,
                                     duration=stop - start, sched_status='scheduled', raw={'channel': channel.uuid}))

    def create_dvr_entry_by_event(self, event_id, config_uuid=''):
        assert event_id > 0
        self.by_event.append(event_id)

    def cancel_dvr_entry(self, entry):
        self.entries.remove(entry)

    def list_dvr_entries(self):
        return list(self.entries)

    def close(self):
        self.closed += 1


@pytest.fixture
def filled(tmp_path, monkeypatch):
    now = int(time.time())
    sites = Sites(monkeypatch)
    sites.now = now
    server = Server(now)
    guide = Epg(tmp_path / 'epg.sqlite3').source('server:x', server_channel_key)
    empty = channels_without_guide(CHANNELS, TAGS, server.own)
    guide.refresh('', now=now, online={'channels': empty, 'cache': str(tmp_path / 'cache'), 'assigned': []})
    backend = FilledBackend(server, guide, CHANNELS)
    backend.sites, backend.server, backend.now, backend.empty = sites, server, now, empty
    return backend


def found(events):
    return {event.channel_name: event.title for event in events}


def test_only_channels_without_a_guide_are_looked_for(filled):
    assert [name for _key, name, _group in filled.empty.rows] == ['UK: BBC One HD', 'UK: Film4', 'UK: Dave', 'Unknown']
    assert {group for _key, _name, group in filled.empty.rows} == {'UK'}
    # HTSP gives the groups by number, and an old server gives no usable key.
    channel = Channel(uuid='12', name='Old', htsp_id=12, tag_ids=['7'])
    assert channels_without_guide([channel], TAGS, []).rows == []
    off = Channel(uuid='a' * 32, name='Off', enabled=False)
    by_number = Channel(uuid='b' * 32, name='On', tag_ids=['7'])
    assert channels_without_guide([off, by_number], TAGS, []).rows == [('b' * 32, 'On', 'UK')]


def test_the_servers_own_programmes_come_first(filled):
    span = dict(ends_after=filled.now, starts_before=filled.now + HOUR)
    events = filled.query_epg(EpgQuery(**span))
    assert found(events) == {'UK: Channel 4': "Server's own", 'UK: BBC One HD': 'News at Ten',
                             'UK: Film4': 'Casablanca', 'UK: Dave': 'Taskmaster'}
    assert all(is_filled(event) == (event.title != "Server's own") for event in events)
    assert len({event.event_id for event in events}) == 4
    # The server has a guide for a channel by now: ours is not shown beside it.
    filled.server.own.append(EpgEvent(start=filled.now, stop=filled.now + 60, title='New', event_id=56,
                                      channel_uuid=CHANNELS[2].uuid, channel_name='UK: Film4'))
    assert found(filled.query_epg(EpgQuery(**span)))['UK: Film4'] == 'New'
    assert filled.get_now_next_live(CHANNELS)[CHANNELS[2].uuid].now.title == 'New'


def test_every_question_of_the_window(filled):
    now = filled.get_now_next(CHANNELS)
    assert (now[CHANNELS[0].uuid].now.title, now[CHANNELS[0].uuid].next.title) == ('News at Ten', 'Later')
    assert now[CHANNELS[1].uuid].now.event_id == 55 and CHANNELS[4].uuid not in now
    assert [event.title for event in filled.get_epg(CHANNELS[2], limit=24)] == ['Casablanca', 'Later']
    assert [event.title for event in filled.get_epg(CHANNELS[1])] == ["Server's own"]
    # The window escapes what is typed, for the server.
    assert found(filled.query_epg(EpgQuery(title=r'news\ at', fulltext=True, ends_after=filled.now, limit=10))) == {
        'UK: BBC One HD': 'News at Ten'}
    assert found(filled.query_epg(EpgQuery(mode='now', channel_tag=TAGS[0]))).keys() == {
        'UK: Channel 4', 'UK: BBC One HD', 'UK: Film4', 'UK: Dave'}
    assert len(filled.query_epg(EpgQuery(mode='now', channel_tag=ChannelTag('other', 'Other')))) == 1
    # Types are the server's to know, and a later page is only its own.
    assert filled.query_epg(EpgQuery(content_type=1)) == [] == filled.query_epg(EpgQuery(offset=500))
    assert filled.list_dvr_entries() == []


def test_programmes_are_recorded_by_time(filled):
    ours = filled.get_epg(CHANNELS[2])[0]
    record_programme(filled, CHANNELS[2], ours)
    assert filled.server.created == [('UK: Film4', ours.start, ours.stop, 'Casablanca')] and not filled.server.by_event
    record_programme(filled, CHANNELS[1], filled.get_epg(CHANNELS[1])[0])
    assert filled.server.by_event == [55]
    entry, = filled.server.entries
    assert entry_of(ours, CHANNELS[2], [entry]) is entry
    assert entry_of(ours, CHANNELS[0], [entry]) is None
    assert entry_of(filled.get_epg(CHANNELS[2])[1], CHANNELS[2], [entry]) is None
    entry.sched_status, entry.status = 'completed', 'Completed OK'
    assert entry_of(ours, CHANNELS[2], [entry]) is None


class Window:
    def __init__(self, monkeypatch, tmp_path, servers=(REMOTE,), **config):
        self.now = int(time.time())
        self.sites = Sites(monkeypatch)
        self.sites.now = self.now
        self.server = Server(self.now)
        (tmp_path / 'tvhplayer.conf').write_text(json.dumps({'servers': list(servers), 'last_server': 0, **config}))
        monkeypatch.setattr('tvhplayer.guide_view.create_backend', lambda *_args: self.server, raising=False)

        def prepare(ui):
            monkeypatch.setattr(ui, 'create_backend', lambda *_args: self.server)

        self.app, self.ui, self.window, _player = _make_player(monkeypatch, tmp_path, prepare)
        self.window.guide_cache = lambda: guide_feeds.GuideCache(tmp_path / 'cache')
        self.window.open_backend = lambda *_args: self.server
        self.window.channel_options['two_line'] = True
        self.window._confirm_quit = lambda: True
        self.shown = []
        self.window.statusbar.showMessage = lambda text, *_args: self.shown.append(text)

    def until(self, predicate, what):
        _wait_until(self.app, predicate, what, timeout=15)

    def on_now(self):
        names = {channel.uuid: channel.name for channel in CHANNELS}
        return {names[uuid]: entry.now.title for uuid, entry in self.window._now_next.items() if entry.now}

    def close(self):
        self.window.close()
        self.app.processEvents()


ALL = {'UK: Channel 4': "Server's own", 'UK: BBC One HD': 'News at Ten', 'UK: Film4': 'Casablanca',
       'UK: Dave': 'Taskmaster'}


def toggle(window):
    window.server_guide.set_on(window.current_server(), not window.server_guide.is_on(window.current_server()))


@pytest.fixture
def opened(monkeypatch):
    """Opens the window of a server from its page in TV Sources, without waiting for someone to close it."""
    from tvhplayer import playlist_guide, sources_panel
    dialogs, panels = [], []
    monkeypatch.setattr(playlist_guide.ServerGuideDialog, 'exec', lambda dialog: (dialogs.append(dialog), dialog.show()))
    monkeypatch.setattr(playlist_guide.ServerGuideDialog, 'deleteLater', lambda _dialog: None)

    def open_window(window, server):
        panel = sources_panel.SourcesPanel(window)
        panels.append(panel)
        panel.read_server = lambda: None
        panel.show_server(server)
        assert not panel.guide_btn.isHidden()
        panel.guide_btn.click()
        return dialogs[-1]

    yield open_window
    for dialog in dialogs:
        dialog.done(0)
    for panel in panels:
        panel.close_down()


def listed(dialog):
    return [channel.name for channel in dialog.model.channels]


NONE = ['UK: BBC One HD', 'UK: Film4', 'UK: Dave', 'Unknown']


def test_the_window_lists_the_channels_and_finds_guides(monkeypatch, tmp_path, opened):
    tv = Window(monkeypatch, tmp_path)
    try:
        _wait_for_channels(tv.app, tv.window)
        dialog = opened(tv.window, tv.window.current_server())
        tv.until(lambda: listed(dialog) == NONE, 'the channels')
        assert dialog.windowTitle() == 'TV Guide for Remote' and not dialog.find_check.isChecked()
        assert dialog.count_label.text() == '4 of 5 channels have no programmes.' and not tv.sites.asked
        assert dialog.choose_btn.isHidden() and dialog.another_btn.isHidden() and dialog.provider_btn.isHidden()
        assert dialog.status_label.text() == dialog.OFF
        dialog._choose()
        dialog.find_check.click()
        assert not dialog.find_check.isEnabled()
        tv.until(lambda: listed(dialog) == ['Unknown'] and not dialog._busy, 'the guides')
        tv.until(lambda: dialog.status_label.text() == dialog.LOOKED, 'what was found')
        tv.until(lambda: tv.on_now() == ALL, 'the channel list')
        dialog.show_combo.setCurrentIndex(dialog.ALL)
        assert len(listed(dialog)) == 5 and dialog._names[CHANNELS[1].uuid] == 'From the server'
        dialog.show_combo.setCurrentIndex(dialog.MISSING)
        # Turned off, they go.
        dialog.find_check.click()
        tv.until(lambda: listed(dialog) == NONE, 'none again')
        tv.until(lambda: tv.window.server_guide.guide(REMOTE).info() is None, 'forgetting')
    finally:
        tv.close()


def test_the_window_finds_guides_for_a_server_that_is_not_shown(monkeypatch, tmp_path, opened):
    other = dict(REMOTE, name='Other', url='http://192.0.2.9:9981')
    tv = Window(monkeypatch, tmp_path, servers=[REMOTE, other])
    try:
        _wait_for_channels(tv.app, tv.window)
        dialog = opened(tv.window, other)
        tv.until(lambda: listed(dialog) == NONE, 'the channels')
        dialog.find_check.click()
        # Asked again meanwhile, it is one search.
        dialog.update_guide()
        assert len(tv.window.server_guide._stops) == 1
        tv.until(lambda: listed(dialog) == ['Unknown'], 'the guides')
        assert not tv.window.server_guide.is_on(REMOTE) and tv.window.server_guide.guide(REMOTE).info() is None
        assert not any('found online' in text for text in tv.shown)
    finally:
        tv.close()


def test_the_window_says_what_went_wrong(monkeypatch, tmp_path, opened):
    tv = Window(monkeypatch, tmp_path)
    try:
        _wait_for_channels(tv.app, tv.window)

        def gone(_server):
            raise OSError('The server does not answer.')

        monkeypatch.setattr(tv.window, '_open_channel_backend', gone)
        dialog = opened(tv.window, tv.window.current_server())
        tv.until(lambda: dialog.status_label.text() == 'The server does not answer.', 'the reason')
        dialog.find_check.click()
        tv.until(lambda: not dialog._busy and not tv.window.server_guide._waiting, 'the end')
        assert dialog.update_btn.isEnabled() and tv.window.server_guide.is_on(REMOTE)
    finally:
        tv.close()


@pytest.mark.parametrize('end', ['close', 'remove'])
def test_ending_while_guides_are_looked_for(monkeypatch, tmp_path, opened, end):
    import threading
    tv = Window(monkeypatch, tmp_path)
    release, begun = threading.Event(), threading.Event()
    real = tv.window._open_channel_backend
    try:
        _wait_for_channels(tv.app, tv.window)
        dialog = opened(tv.window, tv.window.current_server())
        tv.until(lambda: listed(dialog) == NONE, 'the channels')

        def slow(server):
            begun.set()
            release.wait(10)
            return real(server)

        monkeypatch.setattr(tv.window, '_open_channel_backend', slow)
        dialog.find_check.click()
        tv.until(begun.is_set, 'the search')
        dialog.done(0)
        if end == 'remove':
            tv.window._apply_servers([])
            assert not tv.window.server_guide._stops and not tv.window.server_guide._waiting
        release.set()
        tv.until(lambda: not tv.window.server_guide._stops and not tv.window.direct.workers.waiting, 'the end')
        assert listed(dialog) == NONE
        assert (tv.window.server_guide.guide(REMOTE).info() is None) == (end == 'remove')
    finally:
        release.set()
        tv.close()


def test_it_is_off_until_asked_for_and_can_be_turned_off(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    window = tv.window
    try:
        _wait_for_channels(tv.app, window)
        window._start_now_next_fetch()
        tv.until(lambda: tv.on_now(), "the server's own guide")
        assert tv.on_now() == {'UK: Channel 4': "Server's own"} and not tv.sites.asked
        assert window.server_guide.offered(window.current_server()) and not window.server_guide.is_on(window.current_server())
        assert window.guide_opener() is None
        toggle(window)
        tv.until(lambda: tv.on_now() == ALL, 'the missing guides')
        assert window.config['filled_servers'] == ['http://192.0.2.1:9981'] and FILE in tv.sites.asked
        assert 'TV guides were found online for 3 channels.' in tv.shown
        toggle(window)
        tv.until(lambda: tv.on_now() == {'UK: Channel 4': "Server's own"}, 'only its own again')
        assert window.config['filled_servers'] == [] and window.server_guide.guide(REMOTE).info() is None
    finally:
        tv.close()


def test_the_guide_window_records_them_by_time(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path, filled_servers=['http://192.0.2.1:9981'])
    window = tv.window
    try:
        _wait_for_channels(tv.app, window)
        assert window.server_guide.is_on(window.current_server())
        tv.until(lambda: tv.on_now() == ALL, 'the missing guides')
        window.show_guide(window.channel_from_row(2))
        guide = window._guide
        key = CHANNELS[2].uuid
        tv.until(lambda: guide.grid.data.events(key), 'programmes')
        later = next(event for event in guide.grid.data.events(key) if event.title == 'Later')
        guide.toggle_recording(CHANNELS[2], later)
        tv.until(lambda: tv.server.created, 'the recording')
        assert tv.server.created == [('UK: Film4', later.start, later.stop, 'Later')] and not tv.server.by_event
        tv.until(lambda: guide._state(later) == 'scheduled', 'its mark')
        # Known again from the server's list alone, as after a restart.
        guide._overrides.clear()
        guide.recordings_changed(tv.server.entries)
        assert guide._state(later) == guide.grid.state_of(later) == 'scheduled'
        assert guide.grid.state_of(next(e for e in guide.grid.data.events(key) if e.title == 'Casablanca')) == ''
        guide.toggle_recording(CHANNELS[2], later)
        tv.until(lambda: not tv.server.entries, 'cancelling')
    finally:
        tv.close()


@pytest.mark.parametrize('url', ['http://127.0.0.1:9981', 'http://localhost:9981'])
def test_a_server_on_this_computer_has_its_own_way(monkeypatch, tmp_path, url):
    tv = Window(monkeypatch, tmp_path, servers=[dict(REMOTE, url=url)], filled_servers=[url])
    try:
        _wait_for_channels(tv.app, tv.window)
        assert not tv.window.server_guide.offered(tv.window.current_server()) and tv.window.guide_opener() is None
        assert not tv.sites.asked
    finally:
        tv.close()


def test_guides_of_a_server_that_is_not_shown_wait_until_it_is(monkeypatch, tmp_path):
    other = dict(REMOTE, name='Other', url='http://192.0.2.9:9981')
    tv = Window(monkeypatch, tmp_path, servers=[REMOTE, other], filled_servers=['http://192.0.2.1:9981'])
    try:
        _wait_for_channels(tv.app, tv.window)
        tv.shown.clear()
        tv.window.server_guide.set_on(other, True)
        # Those of the server shown go on.
        tv.until(lambda: tv.on_now() == ALL, 'the missing guides')
        assert not any('Looking' in text or 'found online' in text for text in tv.shown)
        assert tv.window.server_guide.is_on(other) and tv.window.server_guide.guide(other).info() is None
    finally:
        tv.close()


def test_a_removed_server_is_forgotten(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path, filled_servers=['http://192.0.2.1:9981'])
    try:
        _wait_for_channels(tv.app, tv.window)
        tv.until(lambda: tv.on_now() == ALL, 'the missing guides')
        tv.window._apply_servers([])
        tv.until(lambda: not tv.window.direct.workers.waiting, 'forgetting')
        assert tv.window.config['filled_servers'] == [] and tv.window.server_guide.guide(REMOTE).info() is None
    finally:
        tv.close()


def test_sites_that_are_down_leave_the_servers_guide(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path, filled_servers=['http://192.0.2.1:9981'])
    tv.sites.down = True
    try:
        _wait_for_channels(tv.app, tv.window)
        tv.until(lambda: not tv.window.server_guide._stops and not tv.window.direct.workers.waiting, 'the search')
        tv.window._start_now_next_fetch()
        tv.until(lambda: tv.on_now() == {'UK: Channel 4': "Server's own"}, "the server's own")
    finally:
        tv.close()


def test_it_says_when_there_is_nothing_to_find(monkeypatch, tmp_path):
    """As for the channels of IRIB, which no free guide has."""
    monkeypatch.setitem(globals(), 'CHANNELS', [
        Channel(uuid=f'{number:032x}', name=name, number=number, htsp_id=number) for number, name in
        enumerate(['IRINN', 'POOYA', 'OFOGH', 'RADIO TEHRAN'], 1)])
    tv = Window(monkeypatch, tmp_path)
    try:
        _wait_for_channels(tv.app, tv.window)
        toggle(tv.window)
        tv.until(lambda: 'No TV guides were found online for this server.' in tv.shown, 'the answer')
        assert tv.window.server_guide.is_on(tv.window.current_server())
    finally:
        tv.close()
