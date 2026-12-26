"""Several channels at once: panes, which one has the sound and the controls, and what each says."""

import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtTest import QTest

from tests.test_pyqt6_ui import _FakePlayer, _make_player, _settle
from tvhplayer.core.models import Channel
from tvhplayer.core.player import Position
from tvhplayer.split_player import MOST, RETRY_SECONDS, STEADY_SECONDS, PaneGrid


class Player(_FakePlayer):
    def __init__(self):
        super().__init__()
        self.urls, self.closed, self.detached = [], False, False

    def play(self, url, headers=None, start=0):
        self.urls.append(url)
        self._playing = True

    def detach(self):
        self.detached = True

    def close(self):
        # Off the UI thread its graphics must be gone already.
        assert self.detached or threading.current_thread() is threading.main_thread()
        self.closed = True


@pytest.fixture
def world(monkeypatch, tmp_path):
    app, ui, window, first = _make_player(monkeypatch, tmp_path)
    made = []
    monkeypatch.setattr(window, '_new_player', lambda: made.append(Player()) or made[-1])
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window._server_requests_ready = lambda: True
    window._channels_server = 'tv'
    window._channels = [Channel(uuid=f'c{n}', name=f'Channel {n}', number=n) for n in range(1, 30)]
    window.channel_model.set_channels(window._channels)
    window._show_channel_list()
    first.urls = []
    monkeypatch.setattr(first, 'play', lambda url, headers=None, start=0: (first.urls.append(url), setattr(first, '_playing', True)))
    monkeypatch.setattr(first, 'detach', lambda: setattr(first, 'detached', True), raising=False)
    asked = []
    window._resolve_stream = lambda channel, profile: asked.append(channel) or window._play_stream(channel, f'http://tv/{channel.uuid}')
    window._watch_stream_log = window._watch_start = lambda: None
    window.resize(1180, 680)
    window.show()
    _settle(app)
    yield SimpleNamespace(app=app, ui=ui, window=window, first=first, made=made, split=window.split)
    window.close()
    app.processEvents()


def _play(world, number, starts=True):
    window = world.window
    window.play_channel_by_data(window._channels[number - 1])
    if starts:
        window.player._events.handlers['playing'](None)
    return window._playback_channel


def _words(world):
    return [pane.words.text() if pane.words.isVisibleTo(pane) else '' for pane in world.split.panes]


def test_one_pane_is_the_player_as_it_was(world):
    assert not world.split.split and world.split.picture_rect() == world.split.view.rect()
    pane, = world.split.panes
    assert not pane.close_btn.isVisible() and pane.surface.geometry() == pane.rect() and world.window.idle_splash.isVisible()


def test_a_second_channel_beside_the_first(world):
    window, split = world.window, world.split
    _play(world, 1)
    window.player_toolbar.split_btn.click()
    _settle(world.app)
    second = world.made[0]
    assert window.player is second and split.selected is split.panes[1] and window._playback_channel is None
    assert _words(world) == ['', 'Double-click a channel or drag it here'] and not window.idle_splash.isVisible()
    # An empty pane takes nothing away: the first is heard until something plays here.
    assert not world.first.is_muted() and world.first.is_playing() and split.heard is world.first
    assert not window.controls_bar.can_pause()
    _play(world, 2)
    assert second.urls == ['http://tv/c2'] and world.first.urls == ['http://tv/c1']
    assert world.first.is_muted() and not second.is_muted() and split.heard is second
    assert window.player_toolbar.now.name == 'Channel 2' and _words(world) == ['', '']
    # A click on the first gives it the sound and the controls, and stops nothing.
    QTest.mouseClick(split.panes[0].surface, Qt.MouseButton.LeftButton)
    assert window.player is world.first and window._playback_channel.name == 'Channel 1' and window._playback_active
    assert not world.first.is_muted() and second.is_muted() and second.is_playing()
    assert window.player_toolbar.now.name == 'Channel 1' and split.panes[1].surface.accessibleName() == 'Pane 2: Channel 2'
    window.stop_playback()
    assert not world.first.is_playing() and second.is_playing()


def test_a_pane_before_anything_played(world):
    world.split.add()
    world.split.add()
    assert _words(world) == ['Drag a channel here', 'Drag a channel here', 'Double-click a channel or drag it here']
    _play(world, 3)
    assert world.made[1].urls == ['http://tv/c3'] and world.split.heard is world.made[1]


def test_volume_and_mute_are_for_the_one_that_is_heard(world):
    window = world.window
    _play(world, 1)
    world.split.add()
    window.volume_slider.setValue(33)
    window.toggle_mute()
    assert world.first._volume == 33 and world.first.is_muted()
    _play(world, 2)
    second = world.made[0]
    assert second._volume == 33 and second.is_muted()
    window.toggle_mute()
    assert not second.is_muted() and world.first.is_muted()


def test_closing_panes(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _play(world, 2)
    split.add()
    _play(world, 3)
    second, third = world.made
    # One in the background.
    split.panes[1].close_btn.click()
    split.finish()
    assert second.closed and not second.is_playing() and window._playback_channel.name == 'Channel 3'
    # The selected one: its neighbour is next, with its sound.
    split.panes[1].close_btn.click()
    split.finish()
    assert third.closed and window.player is world.first and not split.split
    assert window._playback_channel.name == 'Channel 1' and not world.first.is_muted() and window._playback_active
    assert not split.panes[0].close_btn.isVisible()
    split.close(split.panes[0])
    assert len(split.panes) == 1
    # The first one can go as well.
    split.add()
    _play(world, 4)
    split.close(split.panes[0])
    split.finish()
    assert window.player is world.made[-1] and window._playback_channel.name == 'Channel 4'


def test_what_happens_in_a_pane_that_is_not_selected(world):
    window, split = world.window, world.split
    _play(world, 1, starts=False)
    split.add()
    _play(world, 2)
    behind = split.panes[0]
    assert _words(world) == ['Starting: Channel 1', ''] and behind.watch.isActive()
    world.first._events.handlers['playing'](None)
    assert _words(world) == ['', ''] and not behind.watch.isActive() and window._playback_channel.name == 'Channel 2'
    world.first._events.handlers['error'](None)
    assert _words(world)[0] == 'Channel 1 does not play right now.' and window._playback_active
    # Selected again, it is an empty pane that says why, and the other one plays on, heard.
    split.select(behind)
    assert window._playback_channel is None and split.heard is world.made[0] and not world.made[0].is_muted()
    assert _words(world)[0] == 'Channel 1 does not play right now.'
    _play(world, 3)
    assert _words(world) == ['', '']
    # Nothing comes for a long time.
    window.stop_playback()
    _play(world, 5, starts=False)
    split.select(split.panes[1])
    behind.watch.timeout.emit()
    assert _words(world)[0] == 'Channel 5 does not play right now.' and not world.first.is_playing()


def test_a_failure_in_the_selected_pane_stays_in_it(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _play(world, 2, starts=False)
    window.player._events.handlers['error'](None)
    assert _words(world) == ['', 'Channel 2 does not play right now.']
    assert not window.playback_spinner.isVisible() and not window.idle_splash.isVisible() and world.first.is_playing()
    split.select(split.panes[0])
    assert _words(world) == ['', 'Channel 2 does not play right now.']


def test_an_address_that_comes_after_another_pane_was_selected(world):
    window, split = world.window, world.split
    del window._resolve_stream
    jobs = []

    class Call:
        def __init__(self, session, request, parent):
            self.done = SimpleNamespace(connect=lambda slot: jobs.append(slot))

        def start(self):
            pass

        def deleteLater(self):
            pass

    window._session = SimpleNamespace(closed=False)
    world.ui.ServerCall, real = Call, world.ui.ServerCall
    try:
        window.play_channel_by_data(window._channels[0])
        split.add()
        window.play_channel_by_data(window._channels[1])
        stream = lambda name: SimpleNamespace(url=f'http://tv/{name}', headers={})
        jobs[0](stream('one'), None)
        assert world.first.urls == ['http://tv/one'] and world.made[0].urls == []
        jobs[1](stream('two'), None)
        assert world.made[0].urls == ['http://tv/two']
        # Too late: something else was chosen there.
        window.play_channel_by_data(window._channels[2])
        jobs[1](stream('late'), None)
        assert world.made[0].urls == ['http://tv/two']
        # One whose pane was closed.
        split.close(split.panes[1])
        jobs[2](stream('gone'), None)
        assert world.made[0].urls == ['http://tv/two'] and world.first.urls == ['http://tv/one']
        # An error of one that is not selected.
        split.add()
        window.play_channel_by_data(window._channels[3])
        split.select(split.panes[0])
        jobs[3](None, OSError('no'))
        assert _words(world)[1] == 'Channel 4 does not play right now.' and window._playback_channel.name == 'Channel 1'
    finally:
        world.ui.ServerCall = real
        window._session = None


def test_a_provider_that_allows_few_streams(world):
    window, split = world.window, world.split
    source = SimpleNamespace(max_streams=2, state_id='s', name='Mine')
    window._direct_source = lambda: source
    window._session = object()
    window._channels_server = 'direct:s'
    count = [0]
    window.direct.recordings.recording_count = lambda _id: count[0]
    _play(world, 1)
    split.add()
    window.sync_split_button()
    button = window.player_toolbar.split_btn
    assert not button.isEnabled() and button.toolTip() == 'Your provider allows 2 streams at a time'
    split.add()
    assert len(split.panes) == 2
    # A recording that begins takes the pane that is not listened to.
    _play(world, 2)
    assert window.direct_playback('s') == 2
    window.stop_for_recording(SimpleNamespace(source='s', title='Film'), 2)
    assert not world.first.is_playing() and window._playback_active and 'Film is being recorded' in _words(world)[0]
    count[0] = 1
    said = []
    window.statusbar.showMessage = said.append
    split.select(split.panes[0])
    window.play_channel_by_data(window._channels[4])
    assert said[-1] == 'Your provider allows 2 streams at a time. A recording is using it.' and window._playback_channel is None
    window._session = None


def test_nine_at_most_and_none_while_casting(world):
    split = world.split
    for _ in range(12):
        split.add()
    assert len(split.panes) == MOST and split.room()[0] is False
    split.close_others()
    split.finish()
    assert len(split.panes) == 1 and all(player.closed for player in world.made[:-1])
    world.window.cast_manager = SimpleNamespace(is_connected=True)
    assert split.room() == (False, 'Not while a TV plays the channel')
    world.window.cast_manager = SimpleNamespace(is_connected=False, is_playing=False, close=lambda: None)


@pytest.mark.parametrize('size, count, columns', [
    ((640, 700), 2, 1), ((1400, 700), 2, 2), ((1000, 560), 4, 2), ((1000, 560), 9, 3), ((1000, 560), 1, 1), ((300, 1200), 3, 1)])
def test_pictures_are_as_large_as_they_can_be(world, size, count, columns):
    grid = PaneGrid()
    grid.panes = [None] * count

    grid.width, grid.height = (lambda: size[0]), (lambda: size[1])
    assert grid.columns() == columns


def test_a_channel_is_dragged_to_a_pane(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _settle(world.app)
    model = window.channel_model
    data = model.mimeData([model.index(4, 1)])
    assert model.flags(model.index(4, 1)) & Qt.ItemFlag.ItemIsDragEnabled
    target = split.panes[0].geometry().center()
    enter = QDragEnterEvent(target, Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    world.app.sendEvent(window.player_container, enter)
    assert enter.isAccepted() and _words(world)[0] == 'Play Channel 5 here'
    drop = QDropEvent(QPointF(target), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    world.app.sendEvent(window.player_container, drop)
    _settle(world.app)
    assert split.selected is split.panes[0] and world.first.urls == ['http://tv/c1', 'http://tv/c5']
    # Dragged away again, or something else dragged here.
    data = model.mimeData([model.index(5, 1)])
    world.app.sendEvent(window.player_container, QDragEnterEvent(
        target, Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    world.app.sendEvent(window.player_container, QEvent(QEvent.Type.DragLeave))
    assert 'here' not in _words(world)[0]
    from PyQt6.QtCore import QMimeData
    other = QMimeData()
    other.setText('Channel 1')
    event = QDragEnterEvent(target, Qt.DropAction.CopyAction, other, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    world.app.sendEvent(window.player_container, event)
    assert world.first.urls[-1] == 'http://tv/c5'


def test_a_recording_in_a_pane_keeps_its_place(world):
    window, split = world.window, world.split
    row = SimpleNamespace(key=('job', 1), path='/tmp/film.ts', title='Film', channel='City', when=lambda now: 'Today')
    window.play_recording(row)
    world.first.recorded = Position(False, 600.0, 2700.0)
    world.first._events.handlers['playing'](None)
    split.add()
    world.first.recorded = Position(False, 900.0, 2700.0)
    split.close(split.panes[0])
    assert window.config['recording_positions'] == {'file|/tmp/film.ts': [900, 2700]}


def test_all_panes_go_along_and_one_shows_in_the_corner_of_the_guide(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _play(world, 2)
    window._guide_pane()
    window.show_view(world.ui.VIEW_GUIDE)
    assert [pane.isVisible() for pane in split.panes] == [False, True] and world.first.is_playing()
    window.show_view(world.ui.VIEW_CHANNELS)
    assert all(pane.isVisible() for pane in split.panes)
    window.detach_player()
    _settle(world.app)
    assert all(pane.window() is window.detached for pane in split.panes)
    window.attach_player()
    window.toggle_fullscreen()
    window.toggle_fullscreen()
    assert len(split.panes) == 2 and window._playback_channel.name == 'Channel 2'


def test_quitting_closes_every_player(world):
    world.split.add()
    world.split.add()
    world.window.close()
    deadline = time.monotonic() + 5
    while not all(player.closed for player in world.made[:1]) and time.monotonic() < deadline:
        world.app.processEvents()
    assert world.made[0].closed and world.split._closing == set()


# Once more

def test_a_pane_that_failed_can_be_tried_again(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _play(world, 2)
    behind, front = split.panes
    assert behind.again_btn.isHidden() and front.again_btn.isHidden()
    # One in the background: the click selects it too.
    world.first._events.handlers['error'](None)
    assert behind.again_btn.isVisible() and behind.again_btn.accessibleName() == 'Try Channel 1 again'
    assert behind.rect().contains(behind.again_btn.geometry()) and front.again_btn.isHidden()
    behind.again_btn.click()
    assert split.selected is behind and world.first.urls == ['http://tv/c1', 'http://tv/c1']
    assert behind.again_btn.isHidden() and front.player.is_playing()
    # Twice in a row does not start it twice.
    split.try_again(behind)
    assert len(world.first.urls) == 2
    # It fails again, now as the selected one.
    window.player._events.handlers['error'](None)
    assert behind.again_btn.isVisible()
    behind.again_btn.click()
    window.player._events.handlers['playing'](None)
    assert window._playback_channel.name == 'Channel 1' and behind.again_btn.isHidden() and len(world.first.urls) == 3
    # An empty pane, and one alone, have nothing to try.
    split.add()
    assert split.panes[2].again_btn.isHidden()
    split.close_others()
    assert split.panes[0].again_btn.isHidden()


def test_what_failed_from_another_source_is_tried_from_there(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    world.first._events.handlers['error'](None)
    window._channels_server = 'other'
    asked = []
    window.watch_on = lambda *what: asked.append(what)
    split.panes[0].again_btn.click()
    assert asked == [('tv', 'c1', 'Channel 1')] and len(world.first.urls) == 1


def test_a_recording_that_failed_goes_on_where_it_was_and_one_that_ended_is_over(world):
    window, split = world.window, world.split
    row = SimpleNamespace(key=('job', 1), path='/tmp/film.ts', title='Film', channel='City', when=lambda now: 'Today')
    window.config['recording_positions'] = {'file|/tmp/film.ts': [900, 2700]}
    started = []
    window.play_recording(row)
    split.add()
    behind = split.panes[0]
    world.first._events.handlers['error'](None)
    assert behind.again_btn.accessibleName() == 'Try Film again'
    window.play_recording = lambda row, start=0: started.append((row.title, start))
    behind.again_btn.click()
    assert started == [('Film', 900)]
    del window.play_recording
    window.play_recording(row)
    world.first._events.handlers['playing'](None)
    split.select(split.panes[1])
    world.first._playing = False
    split._stopped(behind)
    assert _words(world)[0] == 'Film has ended' and behind.again_btn.isHidden()


# A chosen number of panes

def _grown(world):
    for _ in range(12):
        world.app.processEvents()


def test_a_grid_is_filled_with_panes_one_at_a_time(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.set_grid(2, 2)
    assert len(split.panes) == 1
    _grown(world)
    assert len(split.panes) == 4 and split.view.grid == (2, 2)
    # What played goes on with its sound; the next channel goes to an empty pane.
    assert world.first.is_playing() and split.heard is world.first and split.selected is split.panes[1]
    _play(world, 2)
    # Three across lie so, however wide the window is.
    split.set_grid(1, 3)
    _grown(world)
    assert len(split.panes) == 3 and len({pane.y() for pane in split.panes}) == 1
    assert [split.state(pane, '_playback_channel').name for pane in split.panes[:2]] == ['Channel 1', 'Channel 2']
    split.set_grid(3, 1)
    assert len({pane.x() for pane in split.panes}) == 1
    split.fit()
    assert split.view.grid is None and len(split.panes) == 3
    # One more, or one less, is no longer that grid.
    split.set_grid(1, 3)
    split.add()
    assert split.view.grid is None and len(split.panes) == 4
    # Down to one, it is the one that is heard, though an empty one was selected.
    assert window._playback_channel is None and split.heard is split.panes[1].player
    split.set_grid(1, 1)
    _grown(world)
    assert len(split.panes) == 1 and split.view.grid is None
    assert window._playback_active and window._playback_channel.name == 'Channel 2' and not window.player.is_muted()


def test_choosing_again_or_casting_ends_the_filling_of_a_grid(world):
    split = world.split
    split.set_grid(3, 3)
    world.app.processEvents()
    split.set_grid(1, 2)
    _grown(world)
    assert len(split.panes) == 2
    split.set_grid(3, 3)
    split.close_others()
    _grown(world)
    assert len(split.panes) == 1 and split.view.grid is None
    world.window.cast_manager = SimpleNamespace(is_connected=True)
    split.set_grid(2, 2)
    _grown(world)
    assert len(split.panes) == 1
    world.window.sync_split_button()
    assert not world.window.player_toolbar.grid_btn.isEnabled()
    world.window.cast_manager = SimpleNamespace(is_connected=False, is_playing=False, close=lambda: None)


def test_the_number_of_panes_is_chosen_from_the_button(world):
    window, split = world.window, world.split
    toolbar = window.player_toolbar
    picker = toolbar.grid_picker
    toolbar.grid_btn.click()
    assert picker.isVisible() and picker.words.text() == 'One picture' and picker.fit_btn.isHidden()
    step = picker.cells.CELL + picker.cells.SPACE
    spot = QPointF(step + 5, step + 5).toPoint()
    QTest.mouseMove(picker.cells, spot)
    assert picker.words.text() == '2 across, 2 down'
    QTest.mouseClick(picker.cells, Qt.MouseButton.LeftButton, pos=spot)
    _grown(world)
    assert not picker.isVisible() and len(split.panes) == 4
    # With the keys.
    picker.closed_at = 0
    toolbar.grid_btn.click()
    assert picker.cells.at == (2, 2) and picker.fit_btn.isVisible()
    QTest.keyClick(picker.cells, Qt.Key.Key_Right)
    QTest.keyClick(picker.cells, Qt.Key.Key_Up)
    assert picker.words.text() == '3 across, 1 down'
    QTest.keyClick(picker.cells, Qt.Key.Key_Return)
    _grown(world)
    assert len(split.panes) == 3
    # A provider that allows few streams.
    window._direct_source = lambda: SimpleNamespace(max_streams=2, state_id='s', name='Mine')
    window.direct.recordings.recording_count = lambda _id: 0
    split.set_grid(1, 1)
    picker.closed_at = 0
    toolbar.grid_btn.click()
    QTest.keyClick(picker.cells, Qt.Key.Key_Right)
    QTest.keyClick(picker.cells, Qt.Key.Key_Right)
    assert picker.cells.at == (1, 2)
    split.set_grid(2, 2)
    _grown(world)
    assert len(split.panes) == 1
    picker.hide()


def _delete_now(app):
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.mark.parametrize('error', [RuntimeError, SystemError])
def test_graphics_go_in_the_ui_thread_when_a_player_cannot_stop(world, error):
    split = world.split
    split.add()
    pane, player, order = split.selected, world.made[0], []
    split.select(split.panes[0])

    def stop():
        raise error('mpv')

    player.stop = stop
    player.detach = lambda: order.append(('graphics', threading.current_thread() is threading.main_thread()))
    player.close = lambda: order.append(('mpv', threading.current_thread() is threading.main_thread()))
    split.close(pane)
    split.finish()
    assert order == [('graphics', True), ('mpv', False)] and len(split.panes) == 1
    _delete_now(world.app)
    assert sip.isdeleted(pane)


def test_mpv_does_not_end_while_its_graphics_are_left(world):
    split = world.split
    split.add()
    player = world.made[0]

    def detach():
        raise RuntimeError('no context')

    player.detach = detach
    split.close(split.selected)
    split.finish()
    assert not player.closed and len(split.panes) == 1 and not split._closing


@pytest.mark.parametrize('deleted', [False, True])
@pytest.mark.parametrize('report', ['playing', 'stopped', 'error'])
@pytest.mark.parametrize('recording', [False, True])
def test_a_report_that_comes_after_its_pane_was_closed(world, deleted, report, recording):
    split = world.split
    split.add()
    _play(world, 2, starts=False)
    pane, player = split.selected, world.made[0]
    reports = {'playing': player._on_playing, 'stopped': player._on_stopped, 'error': player._on_error}
    split.select(split.panes[0])
    if recording:
        pane.state.update(_recording_on=SimpleNamespace(title='Film'), _recording_place='film', _playback_active=True)
    split.close(pane)
    split.finish()
    if deleted:
        _delete_now(world.app)
        assert sip.isdeleted(pane)
    before = dict(pane.state)
    reports[report]()
    assert pane.state == before and pane.problem == '' and len(split.panes) == 1


def test_players_that_do_not_end_are_waited_for_once(world, capsys):
    split = world.split
    let_go = threading.Event()
    try:
        for _ in range(4):
            split.add()
        for player in world.made:
            player.close = let_go.wait
        split.close_others()
        started = time.monotonic()
        split.finish(timeout=0.2)
        assert time.monotonic() - started < 0.6
        assert '3 players of panes did not end in time' in capsys.readouterr().out
    finally:
        let_go.set()
    split.finish()
    assert not split._closing


# A pane that cannot be made or started


@pytest.mark.parametrize('stage', ['player', 'surface', 'attach'])
def test_a_pane_that_cannot_be_opened_leaves_the_others(world, monkeypatch, stage):
    window, split = world.window, world.split
    _play(world, 1)

    def fail(*_args):
        raise RuntimeError('no engine')

    if stage == 'player':
        monkeypatch.setattr(window, '_new_player', fail)
    elif stage == 'surface':
        monkeypatch.setattr(window, '_new_video_surface', fail)
    else:
        monkeypatch.setattr(Player, 'attach', fail)
    window.player_toolbar.split_btn.click()
    split.finish()
    assert window.status_label.text() == 'Another pane could not be opened'
    assert len(split.panes) == 1 and window._playback_active and world.first.is_playing() and not world.first.is_muted()
    assert all(player.closed for player in world.made)
    # A grid gives up as well, and does not go on trying.
    split.set_grid(2, 2)
    _grown(world)
    split.finish()
    assert len(split.panes) == 1 and split.view.grid is None and len(world.made) <= 2
    monkeypatch.undo()


def test_a_pane_in_the_background_that_cannot_start(world):
    split = world.split
    _play(world, 1)
    split.add()
    _play(world, 2, starts=False)
    pane = split.selected
    split.select(split.panes[0])

    def fail(*_args, **_more):
        raise RuntimeError('mpv')

    pane.player.play = fail
    split.play_behind(pane, 'http://tv/c2')
    assert _words(world)[1] == 'Channel 2 does not play right now.' and not split.is_busy(pane)
    assert world.first.is_playing()


def test_streams_of_another_source_do_not_count_for_a_provider(world):
    window, split = world.window, world.split
    _play(world, 1)
    split.add()
    _play(world, 2)
    window._direct_source = lambda: SimpleNamespace(max_streams=2, state_id='s', name='Mine')
    window._channels_server = 'direct:s'
    count = [0]
    window.direct.recordings.recording_count = lambda _id: count[0]
    assert split.most() == 4 and split.room() == (True, '')
    count[0] = 1
    assert split.most() == 3 and split.room()[0]
    count[0] = 2
    assert not split.room()[0]
    count[0] = 0
    split.add()
    split.add()
    assert len(split.panes) == 4 and split.room() == (False, 'Your provider allows 2 streams at a time')


# A live channel that ends by itself


@pytest.fixture
def again(world, monkeypatch):
    """Its waits are over when the test says so, and so are the answers of its source."""
    asked = []
    monkeypatch.setattr(world.window, 'ask_address',
                        lambda source, channel, answered: asked.append((source, channel.name, answered)) or True)

    def ends(pane):
        pane.player._playing = False
        pane.player._events.handlers['ended'](None)

    def wait_over(pane):
        assert pane.retry.isActive()
        pane.retry.stop()
        pane.retry.timeout.emit()

    def answer(error=None):
        asked[-1][2](None if error else SimpleNamespace(url=f'http://tv/again{len(asked)}', headers={}), error)

    return SimpleNamespace(asked=asked, ends=ends, wait_over=wait_over, answer=answer)


def _behind(world, behind):
    """Channel 1 plays, alone or behind an empty pane."""
    _play(world, 1)
    pane = world.split.selected
    if behind:
        world.split.add()
    return pane


@pytest.mark.parametrize('behind', [False, True])
def test_a_live_channel_that_ends_is_started_again(world, again, behind):
    window, split = world.window, world.split
    pane = _behind(world, behind)
    again.ends(pane)
    assert split.is_busy(pane) and not split.state(pane, '_playback_active') and split.playing_from('tv') == 1
    if behind:
        assert _words(world)[0] == 'Reconnecting: Channel 1'
    else:
        assert window.playback_spinner.isVisible() and window.playback_spinner._caption == 'Reconnecting…'
        assert window.status_label.text() == 'Reconnecting: Channel 1'
    again.wait_over(pane)
    assert again.asked[0][:2] == ('tv', 'Channel 1')
    again.answer()
    assert pane.player.urls == ['http://tv/c1', 'http://tv/again1'] and pane.watch.isActive()
    pane.player._events.handlers['playing'](None)
    assert split.state(pane, '_playback_active') and not split.state(pane, '_awaiting_playback') and not pane.watch.isActive()
    assert split.state(pane, '_playback_channel').name == 'Channel 1'
    if behind:
        assert _words(world)[0] == ''
    else:
        assert not window.playback_spinner.isVisible() and not window.idle_splash.isVisible()


@pytest.mark.parametrize('behind', [False, True])
@pytest.mark.parametrize('how', ['no address', 'does not open', 'no picture', 'ends at once'])
def test_it_is_given_up_after_a_few_times(world, again, behind, how):
    window, split = world.window, world.split
    pane = _behind(world, behind)
    again.ends(pane)
    waits = []
    for _number in RETRY_SECONDS:
        waits.append(pane.retry.interval() / 1000)
        again.wait_over(pane)
        if how == 'no address':
            again.answer(OSError('no'))
            continue
        again.answer()
        if how == 'does not open':
            pane.player._playing = False
            pane.player._events.handlers['error'](None)
        elif how == 'no picture':
            pane.watch.timeout.emit()
        else:
            pane.player._events.handlers['playing'](None)
            again.ends(pane)
    assert all(least <= wait <= least * 1.25 for least, wait in zip(RETRY_SECONDS, waits))
    assert not pane.retry.isActive() and not split.is_busy(pane) and split.playing_from('tv') == 0
    assert not pane.player.is_playing() and len(again.asked) == len(RETRY_SECONDS)
    if behind:
        assert _words(world)[0] == 'Channel 1 does not play right now.' and pane.again_btn.isVisible()
        pane.again_btn.click()
    else:
        assert window.status_label.text() == 'Channel 1 does not play right now.'
        _play(world, 1, starts=False)
    # Asked for by the user, it has all its times again.
    assert pane.tries == 0 and split.is_busy(pane)


def test_one_that_played_well_has_all_its_times_again(world, again):
    pane = _behind(world, False)
    again.ends(pane)
    again.wait_over(pane)
    again.answer()
    pane.player._events.handlers['playing'](None)
    assert pane.tries == 1
    pane.playing_since -= STEADY_SECONDS
    again.ends(pane)
    assert pane.tries == 1 and pane.retry.interval() < 1000 * RETRY_SECONDS[1]


@pytest.mark.parametrize('when', ['waiting', 'asked'])
@pytest.mark.parametrize('what', ['stop', 'another', 'close', 'recording', 'cast', 'closing'])
def test_whatever_else_is_done_ends_it(world, again, monkeypatch, when, what):
    window, split = world.window, world.split
    pane = _behind(world, False)
    split.add()
    split.select(pane)
    again.ends(pane)
    if when == 'asked':
        again.wait_over(pane)
    before = list(pane.player.urls)
    if what == 'stop':
        window.stop_playback()
    elif what == 'another':
        _play(world, 5)
        before.append('http://tv/c5')
    elif what == 'close':
        split.close(pane)
    elif what == 'recording':
        window.stop_for_recording(SimpleNamespace(source='s', title='Film'), 1)
    elif what == 'cast':
        monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda _self: True))
    else:
        monkeypatch.setattr(window, '_closing', True)
    if when == 'asked':
        again.answer()
    else:
        split._start_again(pane)
        assert not again.asked
    assert pane.player.urls == before
    monkeypatch.undo()


@pytest.mark.parametrize('behind', [False, True])
@pytest.mark.parametrize('kind', ['server', 'playlist'])
@pytest.mark.parametrize('when', ['before', 'asked'])
def test_it_keeps_the_languages_of_its_own_source(world, again, monkeypatch, behind, kind, when):
    window, ui = world.window, world.ui
    shown = {'name': 'Shown', 'url': 'http://192.0.2.1:9981', 'audio_language': 'de', 'subtitle_language': 'de'}
    window.config['subtitle_language'] = 'en'
    if kind == 'server':
        # It has no choice of its own for subtitles, so those follow Settings.
        own = {'name': 'Own', 'url': 'http://192.0.2.7:9981', 'audio_language': 'es'}
        window.servers, key = [shown, own], ui.server_key(own)
    else:
        own = SimpleNamespace(state_id='own', name='Own')
        window.servers, window._direct_sources, key = [shown], [own], 'direct:own'
        monkeypatch.setattr(window, '_source_info', lambda source: SimpleNamespace(key=f'direct:{source.state_id}'))
        window.config['playlist_languages'] = {'own': {'audio_language': 'es'}}
    window._channels_server = key
    pane = _behind(world, behind)
    heard = []
    monkeypatch.setattr(pane.player, 'set_languages', lambda *languages: heard.append((languages, len(pane.player.urls))))
    again.ends(pane)
    if when == 'before':
        window.current_server = lambda: shown
        again.wait_over(pane)
    else:
        again.wait_over(pane)
        window.current_server = lambda: shown
    again.answer()
    # They are set before the player gets the address.
    assert heard == [(('es', 'en'), 1)] and pane.player.urls == ['http://tv/c1', 'http://tv/again1']


def test_selecting_panes_does_not_disturb_it(world, again):
    window, split = world.window, world.split
    pane = _behind(world, True)
    again.ends(pane)
    split.select(pane)
    assert window.playback_spinner._caption == 'Reconnecting…' and pane.retry.isActive()
    again.wait_over(pane)
    split.select(split.panes[1])
    again.answer()
    assert pane.player.urls[-1] == 'http://tv/again1' and pane.watch.isActive()
    split.select(pane)
    split.select(split.panes[1])
    assert pane.watch.isActive()
    pane.player._events.handlers['playing'](None)
    assert pane.state['_playback_active'] and window._playback_channel is None


@pytest.mark.parametrize('behind', [False, True])
def test_a_film_in_a_playlist_ends_for_good(world, again, monkeypatch, behind):
    pane = _behind(world, behind)
    monkeypatch.setattr(pane.player, 'has_an_end', lambda: True)
    again.ends(pane)
    assert not world.split.is_busy(pane) and not pane.retry.isActive()
    said = _words(world)[0] if behind else world.window.status_label.text()
    assert said == 'Channel 1 has ended'


def test_a_source_that_was_removed_is_not_asked_again(world):
    pane = _behind(world, True)
    pane.player._playing = False
    pane.player._events.handlers['ended'](None)
    pane.retry.stop()
    pane.retry.timeout.emit()
    assert not pane.retry.isActive() and _words(world)[0] == 'Channel 1 does not play right now.'


def test_the_address_comes_from_the_channels_own_source(world, monkeypatch):
    window, ui = world.window, world.ui
    threads, closed = [], []

    class Session:
        def __init__(self, server):
            self.server = server

        def resolve(self, channel, profile):
            threads.append(threading.current_thread() is threading.main_thread())
            if channel.name == 'Channel 2':
                raise OSError('gone')
            return SimpleNamespace(url=f"{self.server['url']}/{channel.uuid}/{profile}", headers={})

        def close(self):
            closed.append(self.server['name'])

    monkeypatch.setattr(ui, 'ServerSession', Session)
    other = {'name': 'Other', 'url': 'http://192.0.2.7:9981'}
    window.servers = [{'name': 'Shown', 'url': 'http://192.0.2.1:9981'}, other]
    window.config['stream_profiles'] = {ui.server_key(other): 'pass'}
    answers = []
    for number in (0, 1):
        assert window.ask_address(ui.server_key(other), window._channels[number], lambda *answer: answers.append(answer))
    deadline = time.monotonic() + 5
    while len(answers) < 2 and time.monotonic() < deadline:
        world.app.processEvents()
    assert sorted(stream.url if stream else str(error) for stream, error in answers) == ['gone', 'http://192.0.2.7:9981/c1/pass']
    assert threads == [False, False] and closed == ['Other', 'Other']
    assert not window.ask_address('direct:nothing', window._channels[0], None)
