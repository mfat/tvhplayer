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
from tvhplayer.core.player import Buffering, Position
from tvhplayer.split_player import FROZEN_MS, MOST, RETRY_SECONDS, STEADY_SECONDS, PaneGrid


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


def _add(split):
    """One more pane, selected, laid out by itself."""
    split._forget_grid()
    pane = split._open()
    if pane is not None:
        split.select(pane)


def _grown(world):
    for _ in range(12):
        world.app.processEvents()


def _choose(world, rows, columns):
    """With the pointer, as a user does."""
    toolbar = world.window.player_toolbar
    picker = toolbar.grid_picker
    picker.closed_at = 0
    toolbar.split_btn.click()
    step = picker.cells.CELL + picker.cells.SPACE
    spot = QPointF((columns - 1) * step + 5, (rows - 1) * step + 5).toPoint()
    QTest.mouseMove(picker.cells, spot)
    QTest.mouseClick(picker.cells, Qt.MouseButton.LeftButton, pos=spot)
    _grown(world)


def _words(world):
    return [pane.words.text() if pane.words.isVisibleTo(pane) else '' for pane in world.split.panes]


def test_one_pane_is_the_player_as_it_was(world):
    assert not world.split.split and world.split.picture_rect() == world.split.view.rect()
    pane, = world.split.panes
    assert not pane.close_btn.isVisible() and pane.surface.geometry() == pane.rect() and world.window.idle_splash.isVisible()


def test_a_second_channel_beside_the_first(world):
    window, split = world.window, world.split
    _play(world, 1)
    _choose(world, 1, 2)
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
    _add(world.split)
    _add(world.split)
    assert _words(world) == ['Drag a channel here', 'Drag a channel here', 'Double-click a channel or drag it here']
    _play(world, 3)
    assert world.made[1].urls == ['http://tv/c3'] and world.split.heard is world.made[1]


def test_volume_and_mute_are_for_the_one_that_is_heard(world):
    window = world.window
    _play(world, 1)
    _add(world.split)
    window.volume_slider.setValue(33)
    window.toggle_mute()
    assert world.first._volume == 33 and world.first.is_muted()
    _play(world, 2)
    second = world.made[0]
    assert second._volume == 33 and second.is_muted()
    window.toggle_mute()
    assert not second.is_muted() and world.first.is_muted()


def _quality_choices(menu):
    return next((a.menu().actions() for a in menu.actions() if a.text() == 'Video &Quality'), [])


def test_video_quality_follows_the_selected_pane_and_channel(world):
    window, split = world.window, world.split
    _play(world, 1)
    _choose(world, 1, 2)
    _play(world, 2)
    first, second = world.first, world.made[0]
    for player in (first, second):
        player.qualities = [(7, '720p · 3 Mb/s'), (9, '480p · 1 Mb/s')]
        player.quality_id = 7

    choices = _quality_choices(window._video_context_menu())
    assert [(a.text(), a.isChecked()) for a in choices] == [('720p · 3 Mb/s', True), ('480p · 1 Mb/s', False)]
    QTest.mouseClick(split.panes[0].surface, Qt.MouseButton.LeftButton)
    assert window.player is first and split.heard is first
    choices[1].trigger()  # A choice left over from the second pane.
    assert (first.quality_id, second.quality_id) == (7, 7)

    window._fill_playback_menu(window.playback_menu)
    _quality_choices(window.playback_menu)[1].trigger()
    assert (first.quality_id, second.quality_id) == (9, 7)
    assert first.urls == ['http://tv/c1'] and second.urls == ['http://tv/c2']
    assert not first.is_muted() and second.is_muted() and second.is_playing()
    choices = _quality_choices(window._video_context_menu())
    assert [a.isChecked() for a in choices] == [False, True]
    _play(world, 3)
    choices[0].trigger()  # Same player, but its old channel is gone.
    assert (first.quality_id, second.quality_id) == (9, 7)


def test_video_quality_needs_a_playing_stream_with_a_choice(world, monkeypatch):
    window, player = world.window, world.first
    player.qualities, player.quality_id = [(1, '720p'), (2, '360p')], 1
    _play(world, 1, starts=False)
    assert not _quality_choices(window._video_context_menu())
    player._events.handlers['playing'](None)
    assert len(_quality_choices(window._video_context_menu())) == 2
    player.qualities = [(1, '720p')]
    assert not _quality_choices(window._video_context_menu())
    player.qualities.append((2, '360p'))
    monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda self: True))
    assert not _quality_choices(window._video_context_menu())


def test_player_bar_quality_choice_that_disappears(world, monkeypatch):
    window, player = world.window, world.first
    _play(world, 1)
    player.qualities, player.quality_id = [(1, '720p'), (2, '360p')], 1
    shown = []
    bar = window.controls_bar
    monkeypatch.setattr(bar, 'popup_above', lambda menu, anchor: shown.append(menu))
    QTest.mouseClick(bar.tracks_btn, Qt.MouseButton.LeftButton)
    menu, = shown
    assert 'Quality' in menu.accessibleName()
    player.qualities.pop()
    _quality_choices(menu)[1].trigger()
    assert player.quality_id == 1 and 'no longer available' in window.status_label.text()


def test_closing_panes(world):
    window, split = world.window, world.split
    _play(world, 1)
    _add(split)
    _play(world, 2)
    _add(split)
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
    _add(split)
    _play(world, 4)
    split.close(split.panes[0])
    split.finish()
    assert window.player is world.made[-1] and window._playback_channel.name == 'Channel 4'


def test_what_happens_in_a_pane_that_is_not_selected(world):
    window, split = world.window, world.split
    _play(world, 1, starts=False)
    _add(split)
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
    _add(split)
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

    window._open.adopt(SimpleNamespace(closed=False, connected=False, close=lambda: None))
    world.ui.ServerCall, real = Call, world.ui.ServerCall
    try:
        window.play_channel_by_data(window._channels[0])
        _add(split)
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
        _add(split)
        window.play_channel_by_data(window._channels[3])
        split.select(split.panes[0])
        jobs[3](None, OSError('no'))
        assert _words(world)[1] == 'Channel 4 does not play right now.' and window._playback_channel.name == 'Channel 1'
    finally:
        world.ui.ServerCall = real
        window._open.close()


def test_a_provider_that_allows_few_streams(world):
    window, split = world.window, world.split
    source = SimpleNamespace(max_streams=2, state_id='s', name='Mine')
    window._direct_source = lambda: source
    window._open.adopt(SimpleNamespace(closed=False, connected=False, close=lambda: None))
    window._channels_server = 'direct:s'
    count = [0]
    window.direct.recordings.recording_count = lambda _id: count[0]
    _play(world, 1)
    # The limit is for what plays: there can be more panes than streams.
    _choose(world, 2, 2)
    assert len(split.panes) == 4 and split.view.grid == (2, 2)
    _play(world, 2)
    said = []
    window.statusbar.showMessage = said.append
    split.select(split.panes[2])
    window.play_channel_by_data(window._channels[2])
    refused = 'Your provider allows 2 streams at a time. Another pane is using it.'
    assert said[-1] == refused and _words(world)[2] == refused and window._playback_channel is None
    assert not split.panes[2].player.urls and split.panes[2].again_btn.isHidden()
    assert world.first.is_playing() and split.panes[1].player.is_playing()
    # Once a stream is free the same pane plays.
    split.select(split.panes[1])
    window.stop_playback()
    split.select(split.panes[2])
    _play(world, 3)
    assert split.panes[2].player.urls == ['http://tv/c3'] and _words(world)[2] == ''
    # A recording that begins takes the pane that is not listened to.
    assert window.direct_playback('s') == 2
    window.stop_for_recording(SimpleNamespace(source='s', title='Film'), 2)
    assert not world.first.is_playing() and window._playback_active and 'Film is being recorded' in _words(world)[0]
    count[0] = 1
    split.select(split.panes[0])
    window.play_channel_by_data(window._channels[4])
    assert said[-1] == 'Your provider allows 2 streams at a time. A recording is using it.' and window._playback_channel is None
    window._open.close()


def test_nine_at_most_and_none_while_casting(world):
    split, button = world.split, world.window.player_toolbar.split_btn
    split.set_grid(4, 3)
    _grown(world)
    assert len(split.panes) == 1
    _choose(world, 3, 3)
    assert len(split.panes) == MOST
    split.close_others()
    split.finish()
    assert len(split.panes) == 1 and all(player.closed for player in world.made if player is not world.window.player)
    world.window.cast_manager = SimpleNamespace(is_connected=True)
    world.window.sync_split_button()
    assert not button.isEnabled() and button.toolTip() == 'Not while a TV plays the channel'
    world.window.cast_manager = SimpleNamespace(is_connected=False, is_playing=False, close=lambda: None)
    world.window.sync_split_button()
    assert button.isEnabled() and button.toolTip() == 'Split player'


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
    _add(split)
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
    _add(split)
    world.first.recorded = Position(False, 900.0, 2700.0)
    split.close(split.panes[0])
    assert window.config['recording_positions'] == {'file|/tmp/film.ts': [900, 2700]}


@pytest.mark.servers
def test_all_panes_go_along_and_one_shows_in_the_corner_of_the_guide(world):
    window, split = world.window, world.split
    _play(world, 1)
    _add(split)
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


# One pane on its own

def _seen(world):
    return [pane.isVisible() for pane in world.split.panes]


def _two(world):
    _play(world, 1)
    _add(world.split)
    _play(world, 2)
    return world.split.panes


def _double_click(world, pane):
    QTest.mouseClick(pane.surface, Qt.MouseButton.LeftButton)
    QTest.mouseDClick(pane.surface, Qt.MouseButton.LeftButton)
    _settle(world.app)


def test_a_pane_is_expanded_and_put_back(world):
    window, split = world.window, world.split
    assert not split.panes[0].expand_btn.isVisible()
    first, second = _two(world)
    place = first.geometry()
    assert first.expand_btn.accessibleName() == 'Expand pane 1'
    assert not first.expand_btn.geometry().intersects(first.close_btn.geometry())
    QTest.mouseClick(first.expand_btn, Qt.MouseButton.LeftButton)
    # It has the sound and the controls, and the other one plays on.
    assert _seen(world) == [True, False] and first.geometry() == split.view.rect() and split.selected is first
    assert not world.first.is_muted() and second.player.is_playing() and not window.is_fullscreen
    assert window.playback_spinner.geometry() == split.picture_rect()
    assert first.expand_btn.toolTip() == 'Show all panes'
    # What the other one says does not bring it back.
    second.player._events.handlers['error'](None)
    assert _seen(world) == [True, False]
    QTest.mouseClick(first.expand_btn, Qt.MouseButton.LeftButton)
    assert _seen(world) == [True, True] and first.geometry() == place and split.selected is first
    assert _words(world)[1] == 'Channel 2 does not play right now.'


def test_a_double_click_fills_the_screen_with_the_pane(world):
    window, split = world.window, world.split
    first, second = _two(world)
    _double_click(world, first)
    assert window.is_fullscreen and _seen(world) == [True, False] and first.geometry() == split.view.rect()
    assert not first.expand_btn.isVisible() and not first.close_btn.isVisible() and first.edge == 0
    assert second.player.is_playing() and window._playback_channel.name == 'Channel 1'
    _double_click(world, first)
    assert not window.is_fullscreen and _seen(world) == [True, True] and first.expand_btn.isVisible()
    # Escape does the same.
    _double_click(world, second)
    assert window.is_fullscreen and _seen(world) == [False, True]
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not window.is_fullscreen and _seen(world) == [True, True]


def test_an_expanded_pane_stays_so_after_fullscreen(world):
    window = world.window
    first, _second = _two(world)
    first.expand_btn.click()
    window.toggle_fullscreen()
    assert window.is_fullscreen and _seen(world) == [True, False] and not first.expand_btn.isVisible()
    window.toggle_fullscreen()
    assert _seen(world) == [True, False] and first.expand_btn.isVisible()


def test_a_pane_is_expanded_while_all_fill_the_screen(world):
    window = world.window
    first, _second = _two(world)
    window.toggle_fullscreen()
    assert _seen(world) == [True, True]
    _double_click(world, first)
    assert window.is_fullscreen and _seen(world) == [True, False]
    _double_click(world, first)
    assert window.is_fullscreen and _seen(world) == [True, True]


def test_one_pane_still_fills_the_screen_with_a_double_click(world):
    pane, = world.split.panes
    _play(world, 1)
    _double_click(world, pane)
    assert world.window.is_fullscreen and not world.split.expanded
    _double_click(world, pane)
    assert not world.window.is_fullscreen


def test_the_bar_does_not_come_up_in_a_window_that_was_closed(world, monkeypatch):
    window, shown = world.window, []
    monkeypatch.setattr(window.floating_bar, 'poke', lambda: shown.append(True))
    window.toggle_fullscreen()
    window.close()
    shown.clear()
    QTest.qWait(400)
    assert shown == []


def test_the_menu_expands_the_selected_pane(world):
    def entry(name):
        return next((action for action in world.window._video_context_menu().actions() if action.text() == name), None)

    assert entry('Expand Pane') is None
    _two(world)
    entry('Expand Pane').trigger()
    assert _seen(world) == [False, True] and entry('Expand Pane') is None
    entry('Show All Panes').trigger()
    assert _seen(world) == [True, True]


@pytest.mark.parametrize('what', ['close', 'grid', 'fit', 'cast'])
def test_changing_the_panes_shows_them_all_again(world, what):
    split = world.split
    _two(world)
    _add(split)
    split.panes[0].expand_btn.click()
    if what == 'close':
        split.panes[0].close_btn.click()
    elif what == 'grid':
        _choose(world, 2, 2)
    elif what == 'fit':
        split.fit()
    else:
        split.close_others()
    assert not split.expanded and all(_seen(world))
    assert len(split.panes) == {'close': 2, 'grid': 4, 'fit': 3, 'cast': 1}[what]


def test_a_pane_expanded_while_a_grid_fills_stays_in_view(world):
    split = world.split
    _play(world, 1)
    split.set_grid(2, 2)
    split._growing.stop()
    split._grow()
    split.panes[0].expand_btn.click()
    _grown(world)
    assert len(split.panes) == 4 and _seen(world) == [True, False, False, False] and split.selected is split.panes[0]


@pytest.mark.servers
def test_an_expanded_pane_goes_to_the_guide_and_back(world):
    window = world.window
    first, _second = _two(world)
    first.expand_btn.click()
    window._guide_pane()
    window.show_view(world.ui.VIEW_GUIDE)
    assert _seen(world) == [True, False] and not first.expand_btn.isVisible() and not world.split.can_expand
    window.show_view(world.ui.VIEW_CHANNELS)
    assert _seen(world) == [True, False] and first.expand_btn.isVisible()


def test_quitting_closes_every_player(world):
    _add(world.split)
    _add(world.split)
    world.window.close()
    deadline = time.monotonic() + 5
    while not all(player.closed for player in world.made[:1]) and time.monotonic() < deadline:
        world.app.processEvents()
    assert world.made[0].closed and world.split._closing == set()


# Once more

def test_a_pane_that_failed_can_be_tried_again(world):
    window, split = world.window, world.split
    _play(world, 1)
    _add(split)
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
    _add(split)
    assert split.panes[2].again_btn.isHidden()
    split.close_others()
    assert split.panes[0].again_btn.isHidden()


def test_what_failed_from_another_source_is_tried_from_there(world):
    window, split = world.window, world.split
    _play(world, 1)
    _add(split)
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
    _add(split)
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
    _add(split)
    assert split.view.grid is None and len(split.panes) == 4
    # Down to one, it is the one that is heard, though an empty one was selected.
    assert window._playback_channel is None and split.heard is split.panes[1].player
    split.set_grid(1, 1)
    _grown(world)
    assert len(split.panes) == 1 and split.view.grid is None
    assert window._playback_active and window._playback_channel.name == 'Channel 2' and not window.player.is_muted()


def test_panes_are_seen_before_anything_plays(world):
    window, split = world.window, world.split
    assert window.idle_splash.isVisible()
    _choose(world, 2, 2)
    assert not window.idle_splash.isVisible() and all(pane.isVisible() for pane in split.panes)
    assert split.selected is split.panes[0] and _words(world) == [
        'Double-click a channel or drag it here', *['Drag a channel here'] * 3]
    # One picture again: the start screen is back.
    _choose(world, 1, 1)
    assert len(split.panes) == 1 and window.idle_splash.isVisible()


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
    world.window.cast_manager = SimpleNamespace(is_connected=False, is_playing=False, close=lambda: None)


def test_the_number_of_panes_is_chosen_from_the_button(world):
    window, split = world.window, world.split
    toolbar = window.player_toolbar
    picker = toolbar.grid_picker
    toolbar.split_btn.click()
    assert toolbar.split_btn.isChecked() and picker.isVisible() and picker.words.text() == 'One picture' and picker.fit_btn.isHidden()
    step = picker.cells.CELL + picker.cells.SPACE
    spot = QPointF(step + 5, step + 5).toPoint()
    # From elsewhere: an earlier test may have left the pointer there, and then it does not move.
    QTest.mouseMove(picker.cells, QPointF(5, 5).toPoint())
    QTest.mouseMove(picker.cells, spot)
    assert picker.words.text() == '2 across, 2 down'
    QTest.mouseClick(picker.cells, Qt.MouseButton.LeftButton, pos=spot)
    _grown(world)
    assert not toolbar.split_btn.isChecked() and not picker.isVisible() and len(split.panes) == 4
    # The press that closes it is also a click on the button, and does not open it again.
    # The new panes can take longer to make than that click may be late.
    picker.closed_at = time.monotonic()
    toolbar.split_btn.click()
    assert not toolbar.split_btn.isChecked() and not picker.isVisible()
    # With the keys.
    picker.closed_at = 0
    toolbar.split_btn.click()
    assert picker.cells.at == (2, 2) and picker.fit_btn.isVisible()
    QTest.keyClick(picker.cells, Qt.Key.Key_Right)
    QTest.keyClick(picker.cells, Qt.Key.Key_Up)
    assert picker.words.text() == '3 across, 1 down'
    QTest.keyClick(picker.cells, Qt.Key.Key_Return)
    _grown(world)
    assert len(split.panes) == 3


def _delete_now(app):
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.mark.parametrize('error', [RuntimeError, SystemError])
def test_graphics_go_in_the_ui_thread_when_a_player_cannot_stop(world, error):
    split = world.split
    _add(split)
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
    _add(split)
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
    _add(split)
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


@pytest.mark.alone
def test_players_that_do_not_end_are_waited_for_once(world, capsys):
    split = world.split
    let_go = threading.Event()
    try:
        for _ in range(4):
            _add(split)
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
    _choose(world, 1, 2)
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
    _add(split)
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
    _choose(world, 2, 3)
    for number in (1, 2):
        split.select(split.panes[number - 1])
        _play(world, number)
    window._direct_source = lambda: SimpleNamespace(max_streams=2, state_id='s', name='Mine')
    window._open.adopt(SimpleNamespace(closed=False, connected=False, close=lambda: None))
    window._channels_server = 'direct:s'
    window.direct.recordings.recording_count = lambda _id: 0
    for number in (3, 4, 5):
        split.select(split.panes[number - 1])
        window.play_channel_by_data(window._channels[number - 1])
    assert [bool(pane.player.urls) for pane in split.panes] == [True] * 4 + [False] * 2
    assert _words(world)[4] == 'Your provider allows 2 streams at a time. Another pane is using it.'
    window._open.close()


# A live channel that ends by itself


@pytest.fixture
def again(world, monkeypatch):
    """Its waits are over when the test says so, and so are the answers of its source."""
    asked = []
    monkeypatch.setattr(world.window, 'ask_address',
                        lambda source, channel, answered: asked.append((source, channel.name, answered)) or True)
    monkeypatch.setattr(world.window, 'source_of', lambda key: ({'name': key}, None))
    monkeypatch.setattr(world.window.sources, 'find', lambda key: SimpleNamespace(key=key))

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
        _add(world.split)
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
    _add(split)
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


@pytest.mark.servers
def test_the_address_comes_from_the_channels_own_source(world, monkeypatch):
    window, ui = world.window, world.ui
    threads, closed = [], []

    class Session:
        def __init__(self, server, *_args, **_more):
            self.server = server

        def resolve_apart(self, channel, profile):
            threads.append(threading.current_thread() is threading.main_thread())
            if channel.name == 'Channel 2':
                raise OSError('gone')
            return SimpleNamespace(url=f"{self.server['url']}/{channel.uuid}/{profile}", headers={})

        def close(self):
            closed.append(self.server['name'])

    monkeypatch.setattr('tvhplayer.source_providers.ServerSession', Session)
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


# A channel whose picture stands still, while its connection stays open


def _freeze(pane):
    """Its player has no more data to show, for too long."""
    pane.player.on_waiting(True)
    assert pane.frozen.isActive() and pane.frozen.interval() == FROZEN_MS
    pane.frozen.stop()
    pane.frozen.timeout.emit()


@pytest.mark.parametrize('behind', [False, True])
def test_a_channel_that_stands_still_is_started_again(world, again, behind):
    window, split = world.window, world.split
    pane = _behind(world, behind)
    _freeze(pane)
    assert not pane.player.is_playing() and split.is_busy(pane) and split.playing_from('tv') == 1
    if behind:
        assert _words(world)[0] == 'Reconnecting: Channel 1'
    else:
        assert window.status_label.text() == 'Reconnecting: Channel 1'
    again.wait_over(pane)
    again.answer()
    pane.player._events.handlers['playing'](None)
    assert pane.player.urls == ['http://tv/c1', 'http://tv/again1'] and split.state(pane, '_playback_active')


def test_one_that_stands_still_leaves_the_others(world, again):
    pane = _behind(world, True)
    _play(world, 2)
    other = world.split.selected
    _freeze(pane)
    assert other.player.urls == ['http://tv/c2'] and other.player.is_playing() and world.window._playback_active
    assert not other.frozen.isActive() and world.window._playback_channel.name == 'Channel 2'


@pytest.mark.parametrize('behind', [False, True])
def test_one_that_stands_still_each_time_is_given_up(world, again, behind):
    pane = _behind(world, behind)
    for _number in RETRY_SECONDS:
        _freeze(pane)
        again.wait_over(pane)
        again.answer()
        pane.player._events.handlers['playing'](None)
    _freeze(pane)
    assert not world.split.is_busy(pane) and not pane.retry.isActive() and not pane.player.is_playing()
    said = _words(world)[0] if behind else world.window.status_label.text()
    assert said == 'Channel 1 does not play right now.'


def test_a_short_wait_for_data_is_left_alone(world, again):
    pane = _behind(world, False)
    pane.player.on_waiting(True)
    pane.player.on_waiting(True)
    pane.player.on_waiting(False)
    assert not pane.frozen.isActive() and not pane.tries


def test_each_pane_keeps_its_own_stalls(world, again):
    pane = _behind(world, True)
    other = world.split.selected
    pane.player.on_waiting(True)
    pane.player.on_waiting(False)
    now = time.monotonic()
    assert pane.stalls.bars(now) == 2 and other.stalls.bars(now) == 4
    # Selecting it does not forget what it did behind.
    world.split.select(pane)
    assert world.window.split.selected.stalls.bars(now) == 2


# A channel that gathers data before it runs, as chosen in Settings


@pytest.fixture
def clock(monkeypatch):
    """The time as the panes see it."""
    from tvhplayer import split_player

    now = SimpleNamespace(at=1000.0)
    monkeypatch.setattr(split_player, 'time', SimpleNamespace(monotonic=lambda: now.at))
    return now


def _look(pane, clock, seconds, state):
    """``seconds`` later its player has come as far as ``state``."""
    clock.at += seconds
    pane.player.waits_for = state
    pane.frozen.stop()
    pane.frozen.timeout.emit()


@pytest.mark.parametrize('behind', [False, True])
def test_one_that_still_gathers_is_left_alone(world, again, clock, behind):
    pane = _behind(world, behind)
    pane.player.waits_for = Buffering(0, 60, True)
    pane.player.on_waiting(True)
    for gathered in (19, 38, 57):
        _look(pane, clock, 20, Buffering(gathered, 60, True))
        assert pane.player.is_playing() and not pane.tries and pane.frozen.isActive()
    pane.player.waits_for = None
    pane.player.on_waiting(False)
    assert not pane.frozen.isActive() and pane.player.urls == ['http://tv/c1']


@pytest.mark.parametrize('gathered', [0, 9.5])
def test_one_that_gathers_no_more_is_started_again(world, again, clock, gathered):
    pane = _behind(world, False)
    pane.player.waits_for = Buffering(0, 30, True)
    pane.player.on_waiting(True)
    if gathered:
        _look(pane, clock, 20, Buffering(gathered, 30, True))
        assert not pane.retry.isActive()
    _look(pane, clock, 20, Buffering(gathered, 30, True))
    assert pane.retry.isActive() and not pane.player.is_playing()


def test_one_that_gathers_too_slowly_is_not_waited_for_without_end(world, again, clock):
    pane = _behind(world, False)
    pane.player.waits_for = Buffering(0, 30, True)
    pane.player.on_waiting(True)
    waited = 0
    while not pane.retry.isActive():
        step = pane.frozen.interval() / 1000
        waited += step
        assert waited <= 90
        _look(pane, clock, step, Buffering(waited / 10, 30, True))
    assert waited == 90


def test_gathering_is_not_time_that_went_well(world, again, clock):
    """Or a channel that ends each time after a long wait would be started again for ever."""
    pane = _behind(world, False)
    for _number in RETRY_SECONDS:
        pane.player.waits_for = Buffering(0, 60, True)
        pane.player.on_waiting(True)
        clock.at += STEADY_SECONDS + 5
        pane.player.waits_for = None
        pane.player.on_waiting(False)
        clock.at += 2
        again.ends(pane)
        again.wait_over(pane)
        again.answer()
        pane.player._events.handlers['playing'](None)
    assert pane.tries == len(RETRY_SECONDS)


def test_gathering_before_the_start_is_no_stall(world, again):
    pane = _behind(world, False)
    pane.player.waits_for = Buffering(0, 30, True)
    pane.player.on_waiting(True)
    assert pane.stalls.bars(time.monotonic()) == 4
    pane.player.waits_for = None
    pane.player.on_waiting(False)
    assert pane.stalls.bars(time.monotonic()) == 4
    pane.player.waits_for = Buffering(0, 15, False)
    pane.player.on_waiting(True)
    assert pane.stalls.bars(time.monotonic()) == 1


def test_every_start_of_a_channel_gathers_what_settings_say(world, again):
    world.window.config['buffering'] = 'stable'
    pane = _behind(world, True)
    assert pane.player.gathers == (15, 10)
    # Changed since: the next start has it, also one the app makes by itself.
    world.window.config['buffering'] = 'maximum'
    again.ends(pane)
    again.wait_over(pane)
    again.answer()
    assert pane.player.gathers == (60, 30)
    # A movie or a recording in a pane behind does not.
    pane.state['_playback_channel'], pane.player.gathers = None, None
    world.split.play_behind(pane, 'http://tv/film')
    assert pane.player.urls[-1] == 'http://tv/film' and pane.player.gathers is None


def test_how_far_a_channel_is_shows_over_its_picture(world):
    window, card = world.window, world.window.buffering_card
    _play(world, 1)
    player = window.player
    # The moment that every stream takes is not worth a word.
    player.waits_for = Buffering(0, 1, False)
    player.on_waiting(True)
    assert not card.isVisible() and not window._buffering_timer.isActive()
    player.waits_for = Buffering(18.7, 30, True)
    player.on_waiting(True)
    assert card.isVisible() and card.words.text() == 'Buffering… 18 of 30 seconds' and card.bar.value() == 62
    assert window.player_container.rect().contains(card.geometry())
    player.waits_for = Buffering(21, 30, True)
    window._buffering_timer.timeout.emit()
    assert card.words.text() == 'Buffering… 21 of 30 seconds'
    QTest.mouseClick(card.button, Qt.MouseButton.LeftButton)
    assert player.waits_for.target == 1 and not card.isVisible() and not window._buffering_timer.isActive()


@pytest.mark.parametrize('what', ['runs', 'stop', 'another', 'select'])
def test_the_words_about_gathering_go_with_it(world, what):
    window, split, card = world.window, world.split, world.window.buffering_card
    _add(split)
    _play(world, 1)
    pane = split.selected
    pane.player.waits_for = Buffering(3, 30, True)
    pane.player.on_waiting(True)
    assert card.isVisible() and split.picture_rect().contains(card.geometry())
    if what == 'select':
        split.select(split.panes[0])
        assert not card.isVisible() and 'Buffering: Channel 1' in _words(world)
        split.select(pane)
        assert card.isVisible() and 'Buffering: Channel 1' not in _words(world)
        split.select(split.panes[0])
        pane.player.waits_for = None
        pane.player.on_waiting(False)
        assert 'Buffering: Channel 1' not in _words(world)
        return
    if what == 'runs':
        pane.player.waits_for = None
        pane.player.on_waiting(False)
    elif what == 'stop':
        window.stop_playback()
    else:
        _play(world, 2, starts=False)
    assert not card.isVisible() and not window._buffering_timer.isActive()


def _buffering_menu(menu):
    return next((a.menu().actions() for a in menu.actions() if a.text() == 'B&uffering'), [])


def test_buffering_is_chosen_in_the_player(world, monkeypatch):
    window, split, player = world.window, world.split, world.first
    _play(world, 1)
    _add(split)
    _play(world, 2)
    other = window.player
    shown = []
    monkeypatch.setattr(window.controls_bar, 'popup_above', lambda menu, anchor: shown.append(menu))
    QTest.mouseClick(window.controls_bar.tracks_btn, Qt.MouseButton.LeftButton)
    window._fill_playback_menu(window.playback_menu)
    for menu in (shown[0], window.playback_menu, window._video_context_menu()):
        choices = _buffering_menu(menu)
        assert [a.text() for a in choices][:2] == ['Off', 'Balanced — 5 seconds'] and [a.isChecked() for a in choices][:2] == [True, False]
    choices[1].trigger()
    # Kept as in Settings, and at once in this pane. The others are not stopped for it.
    assert window.config['buffering'] == 'balanced' and other.changed == [(5, 5)] and not hasattr(player, 'changed')
    # The other pane's channel goes on as it was, and its menu says so.
    split.select(split.panes[0])
    assert [a.isChecked() for a in _buffering_menu(window._video_context_menu())][:2] == [True, False]
    split.select(split.panes[1])
    other.waits_for = Buffering(2, 5, True)
    other.on_waiting(True)
    assert window.buffering_card.isVisible()
    choices = _buffering_menu(window._video_context_menu())
    assert choices[1].isChecked()
    other.waits_for = None
    choices[0].trigger()
    assert window.config['buffering'] == 'off' and other.changed[-1] == (0, 1) and not window.buffering_card.isVisible()


@pytest.mark.parametrize('what', ['nothing', 'cast', 'recording', 'movie'])
def test_buffering_without_a_channel_in_the_player(world, monkeypatch, what):
    window = world.window
    if what != 'nothing':
        _play(world, 1)
    if what in ('recording', 'movie'):
        # They have an end, and wait for nothing.
        window._playback_channel = None
        setattr(window, '_recording_on' if what == 'recording' else '_media_on', SimpleNamespace(title='Film', name='Film'))
        assert not _buffering_menu(window._video_context_menu())
        window._recording_on = window._media_on = None
        return
    choices = _buffering_menu(window._video_context_menu())
    if what == 'cast':
        monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda _self: True))
    choices[2].trigger()
    # For the next channel.
    assert window.config['buffering'] == 'stable' and not hasattr(world.first, 'changed')


def test_a_paused_channel_is_not_started_again(world, again, monkeypatch):
    pane = _behind(world, False)
    monkeypatch.setattr(pane.player, 'is_paused', lambda: True)
    _freeze(pane)
    # What was kept to go back in stays. Once it goes on, it is looked at again.
    assert pane.player.is_playing() and not pane.tries and pane.frozen.isActive()
    monkeypatch.setattr(pane.player, 'is_paused', lambda: False)
    pane.frozen.timeout.emit()
    assert pane.retry.isActive()


def test_one_that_waits_before_its_first_picture_is_not_forgotten(world, again):
    _play(world, 1, starts=False)
    pane = world.split.selected
    _freeze(pane)
    assert pane.player.is_playing() and not pane.tries and pane.frozen.isActive()
    pane.player._events.handlers['playing'](None)
    pane.frozen.timeout.emit()
    assert pane.retry.isActive()


@pytest.mark.parametrize('what', ['film', 'recording', 'stop', 'another', 'close', 'cast', 'closing'])
def test_what_stands_still_for_another_reason_is_left_alone(world, again, monkeypatch, what):
    window, split = world.window, world.split
    pane = _behind(world, False)
    if what == 'film':
        # It would begin again at its start.
        monkeypatch.setattr(pane.player, 'has_an_end', lambda: True)
    elif what == 'recording':
        window._playback_channel, window._recording_on = None, SimpleNamespace(title='Film')
    pane.player.on_waiting(True)
    if what == 'stop':
        window.stop_playback()
    elif what == 'another':
        _play(world, 2)
    elif what == 'close':
        _add(split)
        split.close(pane)
        assert not pane.frozen.isActive()
    elif what == 'cast':
        monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda _self: True))
    elif what == 'closing':
        monkeypatch.setattr(window, '_closing', True)
    before = list(pane.player.urls)
    split._froze(pane)
    assert pane.player.urls == before and not pane.tries and not pane.retry.isActive()
    window._recording_on = None
    monkeypatch.undo()
