"""The window with sources that are neither TVHeadend nor a playlist."""

import json
import time
import threading
from contextlib import nullcontext

import pytest

from tests.test_pyqt6_ui import _make_player, _wait_for_channels, _wait_until
from tvhplayer import local_server
from tvhplayer.core.iptv_catalog import PAGE_SIZE
from tvhplayer.core.models import Channel, EpgEvent
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import Capability, CatalogSnapshot, ServerSnapshot, SourceInfo, SourceSession, Stream
from tvhplayer.core.sources import SourceProvider
from builds import set_backend
from tvhplayer.calls import ADDRESSES_AT_ONCE

SIZE = 1_000_000


class FakeSession(SourceSession):
    """One page of a very long list. ``gate`` holds back the load, ``address`` the stream."""

    def __init__(self, source):
        super().__init__()
        self.id = source.state_id
        self.name = source.name
        self.gate, self.address = threading.Event(), threading.Event()
        self.gate.set()
        self.address.set()
        self.error = self.find_error = None
        self.find_gate = threading.Event()
        self.find_gate.set()
        self.finds = []
        self.pages = []
        self.asked = []
        self.closes = 0

    def close(self):
        self.closes += 1
        super().close()

    def _rows(self, start):
        return [Channel(uuid=f'{self.id}-{n}', name=f'{self.name} {n}') for n in range(start, start + PAGE_SIZE)]

    def load(self, progress=None):
        assert self.gate.wait(5)
        if self.error:
            raise self.error
        self._check()
        return CatalogSnapshot(self.id, 'r1', SIZE, self._rows(0), lambda: nullcontext(self))

    def page(self, _revision, after=0, **_query):
        self.pages.append(after)
        if _query.get('text'):
            return [(int(_query['text']) + 1, self._rows(int(_query['text']))[0])]
        return list(enumerate(self._rows(after), after + 1))

    def select(self, *_query):
        """Every search finds one channel."""
        return 1

    def find(self, _revision, uuid, selected=False, **_query):
        self.finds.append(uuid)
        assert self.find_gate.wait(5)
        if self.find_error:
            raise self.find_error
        if not uuid.startswith(self.id):
            return None
        return 0 if selected else int(uuid.rpartition('-')[2])

    def resolve(self, channel, profile=None):
        self.asked.append(channel.name)
        assert self.address.wait(5)
        if self.error:
            raise self.error
        self._check()
        return Stream(f'https://fake.invalid/{channel.name}', {'X-Token': 'secret'})


class Window:
    def __init__(self, monkeypatch, tmp_path, servers=()):
        self.server_calls = []
        (tmp_path / 'tvhplayer.conf').write_text(
            json.dumps({'servers': list(servers), 'last_server': -1}), encoding='utf-8')

        def prepare(ui):
            if local_server.PRESENT:
                monkeypatch.setattr(ui, 'windows_backend_enabled', lambda: True)
                monkeypatch.setattr('tvhplayer.builtin_window.create_supervisor', local_server.BuiltinSupervisor)
                monkeypatch.setattr(local_server.BuiltinSupervisor, 'start', lambda *a: self.server_calls.append('start'))
            monkeypatch.setattr(ui.MainWindow, 'ensure_server_ready',
                                lambda *a: self.server_calls.append('setup'))
            set_backend(monkeypatch, ui, lambda *a: self.server_calls.append('connect'))

        self.app, self.ui, self.window, self.player = _make_player(monkeypatch, tmp_path, prepare)
        self.sessions = []
        self.prepare_session = lambda session: None
        self.played = []
        self.player.play = lambda url, headers=None: self.played.append((url, headers))
        self.window.playlists.info = lambda source: SourceInfo('fake:' + source.state_id, source.name)
        self.window.playlists.open = self._open

    def _open(self, source, _refresh=False, _last_key=None):
        session = FakeSession(source)
        self.prepare_session(session)
        self.sessions.append(session)
        return session

    def add(self, name):
        self.window.open_direct_playlist(PlaylistSource(name, name, 'direct'))
        return self.sessions[-1]

    def select(self, index):
        self.window.server_combo.setCurrentIndex(len(self.window.servers) + index)
        return self.sessions[-1]

    def loaded(self):
        _wait_for_channels(self.app, self.window)

    def idle(self):
        _wait_until(self.app, lambda: not self.window._server_calls, 'last reply')

    def first_name(self):
        return self.window.channel_from_row(0).name

    def play(self, row=0):
        self.window.play_channel_by_data(self.window.channel_from_row(row))


@pytest.fixture
def fake(monkeypatch, tmp_path):
    opened = []

    def make(servers=()):
        opened.append(Window(monkeypatch, tmp_path, servers))
        return opened[-1]

    yield make
    for item in opened:
        for session in item.sessions:
            session.gate.set()
            session.address.set()
            session.find_gate.set()
        item.window.close()
        item.app.processEvents()


def test_another_backend_loads_and_plays_without_a_server(fake):
    t = fake()
    session = t.add('Huge')
    t.loaded()
    model = t.window.channel_model
    assert model.rowCount() == SIZE and len(model._channels) == PAGE_SIZE
    model.data(model.index(900_050, t.ui.COL_NAME))
    _wait_until(t.app, lambda: model.channel_at(900_050) is not None, 'deep page')
    assert model.channel_at(900_050).name == 'Huge 900050'
    assert len(session.pages) < 20
    t.play(3)
    _wait_until(t.app, lambda: bool(t.played), 'playback')
    assert t.played == [('https://fake.invalid/Huge 3', {'X-Token': 'secret'})]
    assert t.window.config['last_channel']['server'].startswith('fake:')
    assert not t.server_calls


@pytest.mark.servers
def test_commands_follow_what_the_source_can_do(fake):
    server = {'name': 'Remote', 'url': 'http://test.invalid:9981'}
    t = fake([server])
    window = t.window
    record, stop, record_local, stop_local = window._record_items
    bar = window.controls_bar
    limited = [window.guide_btn, window.guide_action, window.dvr_status_action,
               record, stop, record_local, bar.record_btn, bar.record_server_action, bar.record_local_action]
    t.add('Huge')
    t.loaded()
    window._sync_record_controls()
    assert not any(item.isEnabled() for item in limited)
    assert not bar.record_server_action.isVisible()
    # A recording started on a server can still be stopped from here.
    assert stop_local.isEnabled()
    menu = {action.text().split('\t')[0]: action for action in window._video_context_menu().actions()}
    assert not any(menu[name].isEnabled() for name in menu if name.startswith(('Record', 'Show EPG')))
    # Callbacks refuse too, whatever called them.
    channel = window.channel_from_row(0)
    shown = []
    window.statusbar.showMessage = lambda text, *_args: shown.append(text)
    for command in (window.start_recording, window.start_local_recording, window.show_guide, window.show_channel_epg):
        shown.clear()
        command(channel)
        assert 'not available for this source' in shown[-1], command.__name__
    window.show_dvr_status()
    assert not t.server_calls
    window.server_combo.setCurrentIndex(0)
    assert all(item.isEnabled() for item in limited) and bar.record_server_action.isVisible()


def test_switching_there_and_back_while_loading(fake):
    t = fake()
    t.add('A')
    t.loaded()
    t.add('B')
    t.loaded()
    t.prepare_session = lambda session: session.gate.clear()
    first, second, third = t.select(0), t.select(1), t.select(0)
    assert first.closed and second.closed and not third.closed
    third.gate.set()
    t.loaded()
    assert t.first_name() == 'A 0' and t.window._session is third
    # Both answer late, one with an error.
    first.gate.set()
    second.error = TimeoutError('late')
    second.gate.set()
    for _ in range(20):
        t.app.processEvents()
        threading.Event().wait(0.01)
    assert t.first_name() == 'A 0' and t.window.channel_model.rowCount() == SIZE
    assert t.window._session is third and not third.closed


def test_a_replaced_or_removed_source_is_closed(fake, monkeypatch):
    t = fake()
    first = t.add('A')
    t.loaded()
    second = t.add('B')
    assert first.closed
    t.loaded()
    t.window.fetch_channels(keep_place=True)
    assert not second.closed
    t.loaded()
    assert second.closed and not t.sessions[-1].closed
    t.window.remove_direct_source(t.window._direct_source())
    assert t.sessions[-1].closed and t.window._session is None


def test_a_failed_reload_keeps_the_list_and_its_streams(fake):
    t = fake()
    session = t.add('A')
    t.loaded()

    def fail(new):
        new.error = TimeoutError('too slow')

    t.prepare_session = fail
    t.window.fetch_channels(keep_place=True)
    t.loaded()
    assert t.window.channel_model.rowCount() == SIZE and t.window._session is session
    t.play()
    _wait_until(t.app, lambda: bool(t.played), 'playback')


def test_changing_source_drops_an_address_still_on_its_way(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.address.clear()
    t.play()
    _wait_until(t.app, lambda: bool(session.asked), 'address lookup')
    assert t.window._awaiting_playback
    t.add('B')
    assert not t.window._awaiting_playback and t.window._playback_channel is None
    t.loaded()
    session.address.set()
    t.idle()
    assert not t.played and t.first_name() == 'B 0'


def test_reloading_asks_the_new_list_for_the_address(fake):
    t = fake()
    old = t.add('A')
    t.loaded()
    old.address.clear()
    t.play(2)
    _wait_until(t.app, lambda: bool(old.asked), 'address lookup')
    t.window.fetch_channels(keep_place=True)
    t.loaded()
    assert old.closed
    old.address.set()
    _wait_until(t.app, lambda: bool(t.played), 'playback')
    assert t.sessions[-1].asked == ['A 2'] and len(t.played) == 1


def test_only_the_last_channel_chosen_plays(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.address.clear()
    for row in range(5):
        t.play(row)
    session.address.set()
    t.idle()
    assert [url for url, _headers in t.played] == ['https://fake.invalid/A 4']


def test_an_address_that_times_out_leaves_the_list(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.error = TimeoutError('too slow')
    t.play()
    t.idle()
    assert not t.played and not t.window._awaiting_playback
    assert t.window.channel_model.rowCount() == SIZE and not session.closed


def test_closing_the_window_drops_a_late_address(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.address.clear()
    t.play()
    _wait_until(t.app, lambda: bool(session.asked), 'address lookup')
    t.window.close()
    assert session.closed
    session.address.set()
    for _ in range(20):
        t.app.processEvents()
        threading.Event().wait(0.01)
    assert not t.played


def test_a_recording_on_this_computer_survives_a_change_of_source(fake):
    t = fake([{'name': 'Remote', 'url': 'http://test.invalid:9981'}])
    window = t.window
    stopped = []

    class Recorder:
        file_path = '/nowhere/one.ts'
        is_running = True

        def stop(self):
            pass

    job = t.ui.LocalJob(Recorder(), Channel(uuid='server-one', name='One'))
    window.local_jobs.append(job)
    window._stop_local_job = stopped.append
    try:
        for name in ('A', 'B'):
            t.add(name)
            t.loaded()
        assert window.local_jobs == [job] and not stopped
        # Stop, from a source that cannot record, ends that recording.
        window._record_items[3].trigger()
        assert stopped == [job]
    finally:
        window.local_jobs.remove(job)


DEEP = 900_050


def play_deep(t, name='Huge'):
    """Play a channel far down a list that then goes back to its start."""
    session = t.add(name)
    t.loaded()
    window, model = t.window, t.window.channel_model
    t.said = []
    window.statusbar.showMessage = lambda text, *_args: t.said.append(text)
    window.play_channel_by_data(Channel(uuid=f'{session.id}-{DEEP}', name=f'{name} {DEEP}'))
    _wait_until(t.app, lambda: bool(t.played), 'playback')
    t.idle()
    assert model.find_row(lambda channel: channel.name == f'{name} {DEEP}') < 0
    return session


def spin(t, times=30):
    for _ in range(times):
        t.app.processEvents()


def test_jump_in_a_huge_list_does_not_hold_up_the_window(fake):
    t = fake()
    session = play_deep(t)
    session.find_gate.clear()
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: bool(session.finds), 'lookup')
    # Still looking, and the window answers.
    assert t.said[-1] == f'Finding Huge {DEEP}…' and t.window.channel_list.currentRow() != DEEP
    session.find_gate.set()
    _wait_until(t.app, lambda: t.window.channel_list.currentRow() == DEEP, 'jump')
    assert t.said[-1] == f'Showing Huge {DEEP} in the channel list'
    assert len(session.pages) < 20


def test_jump_from_another_source_with_a_search(fake):
    t = fake()
    t.add('Other')
    t.loaded()
    play_deep(t)
    t.select(0)
    t.loaded()
    t.window.search_box.setText(str(DEEP))
    _wait_until(t.app, lambda: t.window.channel_model.rowCount() == 1, 'search')
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: t.window.channel_list.currentRow() >= 0
                and t.said[-1] == f'Showing Huge {DEEP} in the channel list', 'jump')
    assert not any('is not in the channel list' in text for text in t.said)


@pytest.mark.parametrize('change', ['search', 'source', 'play', 'stop'])
def test_a_late_answer_does_not_move_the_list(fake, change):
    t = fake()
    t.add('Other')
    t.loaded()
    session = play_deep(t)
    session.find_gate.clear()
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: bool(session.finds), 'lookup')
    if change == 'search':
        t.window.search_box.setText('5')
    elif change == 'source':
        t.select(0)
    elif change == 'play':
        t.play(3)
    else:
        t.window.stop_playback()
    session.find_gate.set()
    if change == 'source':
        t.loaded()
    t.idle()
    _wait_until(t.app, lambda: t.window.channel_model.rowCount() > 0, 'rows')
    spin(t)
    assert t.window.channel_list.currentRow() != DEEP
    assert not any(text.startswith('Showing') or 'is not in' in text for text in t.said)
    # The list still answers.
    t.window.show_channel_in_list(Channel(uuid=f'{t.window._catalog.source_id}-700', name='Later'))
    if change != 'search':
        _wait_until(t.app, lambda: t.window.channel_list.currentRow() == 700, 'next jump')


def test_a_failed_lookup_says_so_and_can_be_repeated(fake):
    t = fake()
    session = play_deep(t)
    session.find_error = TimeoutError('The playlist is busy.')
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: 'could not be looked up' in t.said[-1], 'failure')
    assert t.window._jump is None
    session.find_error = None
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: t.window.channel_list.currentRow() == DEEP, 'jump')


def test_jump_says_when_the_list_can_no_longer_be_read(fake):
    t = fake()
    play_deep(t)
    t.window.channel_model.pages._ended('The playlist is gone.')
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: t.said[-1].endswith('The playlist is gone.'), 'failure')


def test_jump_while_the_list_is_read_again(fake):
    t = fake()
    session = play_deep(t)
    session.find_gate.clear()
    t.window.go_to_playing_action.trigger()
    _wait_until(t.app, lambda: bool(session.finds), 'lookup')
    t.window._fill_channel_rows()
    session.find_gate.set()
    _wait_until(t.app, lambda: t.window.channel_list.currentRow() == DEEP, 'jump')


def look_beside(t, session, *steps):
    """Press Next or Previous while the row of the playing channel is still looked for."""
    session.find_gate.clear()
    for step in steps:
        t.window.play_adjacent_channel(step)
    _wait_until(t.app, lambda: bool(session.finds), 'lookup')


def test_pressing_next_repeatedly_counts_every_press(fake):
    t = fake()
    session = play_deep(t)
    look_beside(t, session, 1, 1, 1)
    session.find_gate.set()
    _wait_until(t.app, lambda: t.window._pending_play_row is not None, 'row')
    # The page of the new row is still to be read.
    t.window.play_adjacent_channel(1)
    _wait_until(t.app, lambda: t.window._playback_channel.name == f'Huge {DEEP + 4}', 'switch')
    t.idle()
    assert len(session.finds) == 1 and len(t.played) == 2


@pytest.mark.parametrize('change', ['search', 'source', 'play', 'stop', 'jump'])
def test_a_late_answer_does_not_switch_the_channel(fake, change):
    t = fake()
    t.add('Other')
    t.loaded()
    session = play_deep(t)
    look_beside(t, session, 1)
    if change == 'search':
        t.window.search_box.setText('5')
    elif change == 'source':
        t.select(0)
    elif change == 'play':
        t.play(3)
    elif change == 'stop':
        t.window.stop_playback()
    else:
        t.window.go_to_playing_action.trigger()
    session.find_gate.set()
    if change == 'source':
        t.loaded()
    t.idle()
    spin(t)
    playing = t.window._playback_channel
    assert (playing and playing.name) == {'play': 'Huge 3', 'stop': None}.get(change, f'Huge {DEEP}')
    if change == 'jump':
        _wait_until(t.app, lambda: t.window.channel_list.currentRow() == DEEP, 'jump')


def test_a_failed_lookup_keeps_the_channel_that_is_on(fake):
    t = fake()
    session = play_deep(t)
    session.find_error = TimeoutError('The playlist is busy.')
    t.window.play_adjacent_channel(1)
    _wait_until(t.app, lambda: 'could not be looked up' in t.said[-1], 'failure')
    assert t.window._playback_channel.name == f'Huge {DEEP}'
    session.find_error = None
    t.window.play_adjacent_channel(-1)
    _wait_until(t.app, lambda: t.window._playback_channel.name == f'Huge {DEEP - 1}', 'switch')


def test_next_while_the_list_is_read_again(fake):
    t = fake()
    session = play_deep(t)
    look_beside(t, session, 1)
    t.window._fill_channel_rows()
    session.find_gate.set()
    _wait_until(t.app, lambda: t.window._playback_channel.name == f'Huge {DEEP + 1}', 'switch')


def test_channels_skipped_while_the_source_is_slow_are_not_asked_for(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.address.clear()
    for row in range(40):
        t.play(row)
        t.app.processEvents()
    most = ADDRESSES_AT_ONCE
    _wait_until(t.app, lambda: len(session.asked) == most, 'address lookups')
    assert len(t.window._server_calls) == most
    session.address.set()
    t.idle()
    # Those under way end by themselves; of the others only the last is asked for.
    assert len(session.asked) == most + 1 and session.asked[-1] == 'A 39'
    assert [url for url, _headers in t.played] == ['https://fake.invalid/A 39']


@pytest.mark.parametrize('what', ['stop', 'closing'])
def test_a_channel_that_waits_its_turn_is_dropped(fake, what):
    t = fake()
    session = t.add('A')
    t.loaded()
    session.address.clear()
    most = ADDRESSES_AT_ONCE
    for row in range(most + 1):
        t.play(row)
    _wait_until(t.app, lambda: len(session.asked) == most, 'address lookups')
    if what == 'stop':
        t.window.stop_playback()
    else:
        t.window._closing = True
    session.address.set()
    t.idle()
    t.window._closing = False
    assert len(session.asked) == most and not t.played


def test_a_slow_source_does_not_hold_up_another(fake):
    t = fake()
    slow = t.add('A')
    t.loaded()
    slow.address.clear()
    for row in range(ADDRESSES_AT_ONCE + 2):
        t.play(row)
    t.add('B')
    t.loaded()
    t.play(1)
    _wait_until(t.app, lambda: bool(t.played), 'playback')
    assert [url for url, _headers in t.played] == ['https://fake.invalid/B 1']


def test_addresses_that_fail_or_cannot_be_asked_leave_room_for_the_next(fake, monkeypatch):
    t = fake()
    session = t.add('A')
    t.loaded()
    call = t.ui.ServerCall

    def broken(*_args):
        raise RuntimeError('no thread')

    session.error = OSError('no')
    for row in range(ADDRESSES_AT_ONCE + 1):
        monkeypatch.setattr(t.ui, 'ServerCall', broken)
        t.play(row)
        assert not t.window._awaiting_playback
        monkeypatch.setattr(t.ui, 'ServerCall', call)
        t.play(row)
        t.idle()
    session.error = None
    t.play(9)
    _wait_until(t.app, lambda: bool(t.played), 'playback')
    assert [url for url, _headers in t.played] == ['https://fake.invalid/A 9']


def test_every_pane_gets_its_address_when_they_wait_in_turn(fake):
    t = fake()
    session = t.add('A')
    t.loaded()
    asked, done = [], []
    queue = t.ui.AddressQueue(2)
    for number in range(5):
        queue.ask(session, lambda: True, lambda number=number: asked.append(number))
    assert asked == [0, 1]
    while len(done) < len(asked):
        done.append(asked[len(done)])
        queue.ended(session)
    # The newest first: it is the one the user looks at.
    assert asked == [0, 1, 4, 3, 2] and queue.idle()


class Aerial(SourceProvider):
    """A third kind of source, known to the window only through the registry."""

    id = 'aerial'

    def __init__(self, *names):
        self.saved, self.sessions, self.address = [PlaylistSource(name, '', '') for name in names], [], threading.Event()
        self.address.set()

    def entries(self):
        return self.saved

    def info(self, entry):
        return SourceInfo('aerial:' + entry.state_id, entry.name)

    def open(self, entry, refresh=False, last_key=None):
        session = FakeSession(entry)
        session.address = self.address
        self.sessions.append(session)
        return session


@pytest.fixture
def aerial(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text('{}', encoding='utf-8')
    opened = []

    def prepare(ui):
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)
        set_backend(monkeypatch, ui, lambda *_a: pytest.fail('connected to a server'))

    app, _ui, window, player = _make_player(monkeypatch, tmp_path, prepare)
    player.play = lambda url, headers=None: opened.append((url, headers))
    provider = Aerial('Roof', 'Attic')
    window.sources.register(provider)
    window._fill_source_picker('')
    yield app, window, provider, opened
    provider.address.set()
    window.close()
    app.processEvents()


def test_a_third_kind_of_source_needs_only_the_registry(aerial):
    app, window, provider, opened = aerial
    combo = window.server_combo
    assert [combo.itemText(row) for row in range(combo.count())] == ['Roof', 'Attic']
    combo.setCurrentIndex(0)
    _wait_for_channels(app, window)
    assert window.channel_model.rowCount() == SIZE and window.current_server() is None and window._direct_source() is None
    # What it did not declare is off, in actions as well as buttons.
    for button in (window.guide_btn, window.dvr_status_action):
        assert not button.isEnabled()
    said = []
    window.statusbar.showMessage = lambda text, *_args: said.append(text)
    window.show_guide(window.channel_from_row(0))
    assert said == ['The guide is not available for this source.']
    window.play_channel_by_data(window.channel_from_row(2))
    _wait_until(app, lambda: bool(opened), 'playback')
    assert opened == [('https://fake.invalid/Roof 2', {'X-Token': 'secret'})]
    window.save_config()
    key = provider.info(provider.saved[0]).key
    assert window.config['selected_source'] == window._playback_server == window.config['last_channel']['server'] == key
    # The channel plays on, and can be asked for again, while another source is browsed.
    combo.setCurrentIndex(1)
    _wait_for_channels(app, window)
    answers = []
    assert window.ask_address(key, window._playback_channel, lambda *answer: answers.append(answer))
    _wait_until(app, lambda: answers, 'address')
    assert answers[0][0].url == 'https://fake.invalid/Roof 2' and provider.sessions[-1].closed


def test_an_address_that_comes_after_the_change_of_a_third_source_is_dropped(aerial):
    app, window, provider, opened = aerial
    window.server_combo.setCurrentIndex(0)
    _wait_for_channels(app, window)
    provider.address.clear()
    window.play_channel_by_data(window.channel_from_row(1))
    _wait_until(app, lambda: provider.sessions[0].asked, 'question')
    window.server_combo.setCurrentIndex(1)
    provider.address.set()
    _wait_for_channels(app, window)
    _wait_until(app, lambda: not window._server_calls, 'last reply')
    assert opened == [] and provider.sessions[0].closed
    # Removed while another is shown: it is not asked again.
    gone = provider.saved.pop(0)
    window._fill_source_picker(window.config['selected_source'])
    assert not window.ask_address(provider.info(gone).key, None, None)


class SavedAerial(Aerial):
    """The same, kept in the settings, and added, edited and removed by the user."""

    add_name, add_words = 'Aerial', 'Channels from the roof.'

    def __init__(self, window):
        super().__init__()
        self.window, self.answers = window, []
        self.kept = window.config.setdefault('aerials', [])
        self.saved = [PlaylistSource(item['name'], '', '', state_id=item['id']) for item in self.kept]

    def _save(self):
        self.window.config['aerials'] = [{'name': item.name, 'id': item.state_id} for item in self.saved]

    def add(self, parent):
        name = self.answers.pop(0)
        if name is None:
            return None
        self.saved.append(PlaylistSource(name, '', ''))
        self._save()
        return self.info(self.saved[-1]).key

    def edit(self, entry, parent):
        name = self.answers.pop(0)
        if name is None:
            return False
        entry.name = name
        self._save()
        return True

    def remove(self, entry):
        self.saved.remove(entry)
        self._save()


def test_a_third_kind_is_added_restarted_edited_and_removed_by_the_user(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text('{}', encoding='utf-8')

    def prepare(ui):
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)

    def start():
        app, ui, window, player = _make_player(monkeypatch, tmp_path, prepare)
        played = []
        player.play = lambda url, headers=None: played.append(url)
        provider = SavedAerial(window)
        window.sources.register(provider)
        window._fill_source_picker(window.config['selected_source'])
        return app, ui, window, provider, played

    app, ui, window, provider, _played = start()
    try:
        provider.answers = [None, 'Roof']
        # Given up, and then added.
        for expected in ([], ['Roof']):
            window.show_add_source()
            wizard = window._add_source
            (offered, card), = wizard.source_page.plain_cards
            assert offered is provider and card.isVisibleTo(wizard)
            card.radio.click()
            wizard.next()
            _wait_until(app, lambda: window._add_source is None and len(provider.answers) == 1 - len(expected), 'the question')
            assert [item.name for item in provider.saved] == expected
        _wait_for_channels(app, window)
        key = window.config['selected_source']
        assert key == provider.info(provider.saved[0]).key
    finally:
        window.close()
        window.config_store.flush(5)
        app.processEvents()

    app, ui, window, provider, played = start()
    try:
        assert window.config['selected_source'] == key and window.server_combo.currentText() == 'Roof'
        window.fetch_channels()
        _wait_for_channels(app, window)
        window.play_channel_by_data(window.channel_from_row(1))
        _wait_until(app, lambda: played, 'playback')
        steps = []

        class Dialog(ui.TvSourcesDialog):
            def exec(self):
                page = self.plain_page
                steps.append((self.pages.currentWidget() is page, page.header.title.text()))
                provider.answers = ['Chimney']
                page.edit_btn.click()
                steps.append((provider.info(provider.saved[0]).key == key, page.header.title.text()))
                page.remove_btn.click()
                assert not page.confirm.isHidden() and provider.saved
                page.confirm.remove_btn.click()
                steps.append((provider.saved == [], self.server_list.count()))

        monkeypatch.setattr(ui, 'TvSourcesDialog', Dialog)
        window.manage_sources()
        assert steps == [(True, 'Roof'), (True, 'Chimney'), (True, 0)]
        assert window.config['selected_source'] == '' and window.server_combo.count() == 0 and window.config['aerials'] == []
        assert all(session.closed for session in provider.sessions)
    finally:
        window.close()
        app.processEvents()


class Station:
    """What a kind of source keeps of one of its own: no playlist, and no server."""

    def __init__(self, name):
        self.name = name


class RadioSession(SourceSession):
    def __init__(self, entry, asked):
        super().__init__()
        self.entry, self.asked = entry, asked

    def load(self, progress=None):
        first = [Channel(uuid=f'{self.entry.name}-{n}', name=f'{self.entry.name} {n}') for n in range(3)]
        return ServerSnapshot(first, [], [])

    def resolve(self, channel, profile=None):
        self._check()
        return Stream(f'https://radio.invalid/{channel.uuid}', {'X-Token': 'secret'})

    def events(self, channel, limit=24):
        self._check()
        self.asked.append(channel.name)
        now = int(time.time())
        return [EpgEvent(title='The news', start=now, stop=now + 600)]


class Radio(SourceProvider):
    id = 'radio'

    def __init__(self, *capabilities):
        self.saved, self.sessions, self.asked = [Station('One'), Station('Two')], [], []
        self.capabilities = frozenset(capabilities)

    def entries(self):
        return self.saved

    def info(self, entry):
        return SourceInfo('radio:' + entry.name, entry.name, self.capabilities)

    def open(self, entry, refresh=False, last_key=None):
        self.sessions.append(RadioSession(entry, self.asked))
        return self.sessions[-1]


@pytest.fixture
def radio(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text('{"play_on_start": false}', encoding='utf-8')
    opened = []

    def make(*capabilities):
        def prepare(ui):
            monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)
            set_backend(monkeypatch, ui, lambda *_a: pytest.fail('connected to a server'))
            monkeypatch.setattr(ui.RecordingDurationDialog, 'exec', lambda _dialog: ui.QDialog.DialogCode.Accepted)

        app, ui, window, _player = _make_player(monkeypatch, tmp_path, prepare)
        provider = Radio(*capabilities)
        window.sources.register(provider)
        # Listed before the servers and playlists: nothing goes by the place in the list.
        window.sources._providers.insert(0, window.sources._providers.pop())
        window.open_direct_playlist(PlaylistSource('Home', str(tmp_path / 'none.m3u'), 'direct'))
        _wait_until(app, lambda: window._channel_fetch is None, 'the playlist')
        assert window._direct_source().name == 'Home' and window.server_combo.currentIndex() == 2
        window.server_combo.setCurrentIndex(0)
        _wait_until(app, lambda: window._channels and window._channel_fetch is None, 'the channels')
        assert window.current_server() is None and window._direct_source() is None
        opened.append((app, window))
        return app, ui, window, provider

    yield make
    for app, window in opened:
        window.close()
        app.processEvents()


def test_a_whole_list_of_a_third_kind_is_shown_and_its_capabilities_work(radio, monkeypatch, tmp_path):
    app, ui, window, provider = radio(Capability.GUIDE, Capability.LOCAL_RECORDING)
    assert window._catalog is None and window.channel_model.rowCount() == 3 and window.guide_btn.isEnabled()
    channel = window.channel_from_row(1)
    for ask in (window.show_channel_epg, window.show_guide):
        provider.asked.clear()
        ask(channel)
        _wait_until(app, lambda: window.findChildren(ui.EPGDialog), 'the guide')
        dialog, = window.findChildren(ui.EPGDialog)
        assert provider.asked == ['One 1'] and dialog.epg_list.count() == 1
        # It has no recording by a server, so no button for it.
        assert not [button for button in dialog.findChildren(ui.QPushButton) if button.isVisibleTo(dialog) and 'Record' in button.text()]
        dialog.close()
        dialog.setParent(None)
    started = []

    class Recorder:
        is_running, file_path, error = False, '', ''

        def start(self, url, path, username, password, options, headers=None):
            started.append((url, username, headers))

    window.new_local_recorder = Recorder
    monkeypatch.setattr(window, '_begin_local_job', lambda *_a: None)
    monkeypatch.setattr(window, 'local_recording_dir', lambda: str(tmp_path))
    window.start_local_recording(channel)
    # Another source is shown before the address comes.
    window.server_combo.setCurrentIndex(1)
    _wait_until(app, lambda: started, 'the recording')
    assert started == [('https://radio.invalid/One-1', '', {'X-Token': 'secret'})]
    assert all(session.closed for session in provider.sessions[:-1])


def test_what_a_third_kind_does_not_declare_stays_off(radio):
    app, _ui, window, provider = radio()
    said = []
    window.statusbar.showMessage = lambda text, *_args: said.append(text)
    channel = window.channel_from_row(0)
    for ask in (window.show_channel_epg, window.show_guide, window.start_local_recording, window.start_recording):
        said.clear()
        ask(channel)
        assert said and 'not available' in said[-1], ask.__name__
    assert provider.asked == [] and not window._server_calls


def test_every_kind_is_added_changed_and_removed_through_its_provider(radio):
    """The window has one way for all of them, and the source shown stays."""
    app, _ui, window, provider = radio()
    shown = window._shown_key()
    assert shown == 'radio:One'
    # Another playlist is edited, then removed.
    home, = window.direct_sources()
    saved = window.sources.find(window.playlists.info(home).key)
    home.name = 'House'
    window.direct_source_edited(home)
    assert window.server_combo.itemText(2) == 'House' and window._shown_key() == shown
    forgotten = []
    window.playlists.forget = forgotten.append
    window.remove_direct_source(home)
    assert window.direct_sources() == [] and forgotten == [home] and window._shown_key() == shown
    assert window.config['direct_playlists'] == []
    # Removed again, as by a second click.
    window.remove_direct_source(home)
    assert forgotten == [home]
    # The one shown is removed by its provider: nothing is shown then, and its session is closed.
    provider.remove = provider.saved.remove
    session = provider.sessions[-1]
    window.remove_source(window.sources.find(shown))
    assert window._shown_key() == '' and session.closed and window.server_combo.count() == 1
    app.processEvents()


@pytest.mark.servers
def test_editing_servers_leaves_a_third_kind_shown(radio):
    app, _ui, window, _provider = radio()
    window._apply_servers([{'name': 'NAS', 'url': 'http://nas.invalid:9981'}])
    assert window._shown_key() == 'radio:One' and window._channels
    window._apply_servers([])
    assert window._shown_key() == 'radio:One'
    app.processEvents()
