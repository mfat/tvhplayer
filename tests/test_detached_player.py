"""The player in a window of its own: out and back, fullscreen, the guide, and how it is closed."""

import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from tests.test_pyqt6_ui import _make_player, _settle
from tvhplayer import detached_player
from tvhplayer.core.channel_info import NowNext
from tvhplayer.core.config import _normalize
from tvhplayer.core.models import Channel, DvrEntry, EpgEvent


@pytest.fixture(params=[True])
def world(monkeypatch, tmp_path, request):
    app, ui, window, player = _make_player(monkeypatch, tmp_path, cards=request.param)
    now = int(time.time())
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window._server_requests_ready = lambda: False
    window._channels_server = 'tv'
    window._channels = [Channel(uuid=f'c{n}', name=f'Channel {n}', number=n) for n in range(1, 41)]
    window._now_next = {'c1': NowNext(EpgEvent(start=now - 60, stop=now + 3000, title='Evening Report'), None)}
    window.channel_model.set_channels(window._channels)
    window._show_channel_list()
    window.resize(1180, 680)
    window.show()
    _settle(app)
    stops = []
    monkeypatch.setattr(player, 'stop', lambda: stops.append(1))
    yield SimpleNamespace(app=app, ui=ui, window=window, player=player, stops=stops)
    window.close()
    app.processEvents()


def _play(world):
    window = world.window
    window._playback_channel, window._playback_server = window._channels[0], 'tv'
    window._playback_active, world.player._playing = True, True
    window._mark_playing_channel()


def test_out_and_back_without_a_stop(world):
    window = world.window
    _play(world)
    assert window.controls_bar.detach_btn.isVisible() and not window.controls_bar.pin_btn.isVisible()
    window.controls_bar.detach_btn.click()
    _settle(world.app)
    out = window.detached
    assert out.isVisible() and out.parent() is None and window.player_container.window() is out
    assert window.controls_bar.window() is out and window.controls_bar.detach_btn.accessibleName() == 'Put the player back'
    assert out.windowTitle().startswith('Channel 1 · Evening Report · until ')
    assert not window.right_pane.isVisible() and window.left_pane.width() > 1000
    assert window.player_toolbar.isVisible() and not window.player_toolbar.sidebar_btn.isVisible()
    window.detach_player()
    assert window.detached is out
    window.player_toolbar.put_back_btn.click()
    _settle(world.app)
    assert window.detached is None and window.player_container.window() is window and window.right_pane.isVisible()
    assert window.right_layout.indexOf(window.player_toolbar) < window.right_layout.indexOf(window.player_container) \
        < window.right_layout.indexOf(window.controls_bar)
    assert world.stops == [] and window._playback_active and 300 < window.left_pane.width() < 600


def test_closing_its_window_puts_it_back(world):
    _play(world)
    world.window.detach_player()
    world.window.detached.close()
    _settle(world.app)
    assert world.window.detached is None and world.window.player_container.isVisible()
    assert world.stops == [] and world.window._playback_active


def test_the_channels_lie_side_by_side_and_do_what_the_list_does(world):
    window = world.window
    window.channel_list.setCurrentCell(4, 1)
    window.detach_player()
    _settle(world.app)
    grid = window.channel_grid
    assert grid.isVisible() and not window.channel_list.isVisible() and grid.currentIndex().row() == 4
    first, second, fourth = (grid.visualRect(grid.model().index(row, 1)) for row in (0, 1, 3))
    assert first.top() == second.top() and first.right() < second.left() and fourth.top() > first.top()
    played = []
    window.play_channel_by_data = lambda channel: played.append(channel.name)
    window.channel_list.setFocus()
    assert window.focusWidget() is grid
    QTest.keyClick(grid, Qt.Key.Key_Right)
    assert window.channel_list.currentRow() == 5 and window.selected_channel().name == 'Channel 6'
    QTest.keyClick(grid, Qt.Key.Key_Return)
    assert played == ['Channel 6']
    QTest.keyClick(grid, Qt.Key.Key_Down)
    assert window.channel_list.currentRow() == 8
    QTest.keyClick(grid, Qt.Key.Key_End)
    assert window.channel_list.currentRow() == 39 and grid.viewport().rect().contains(grid.visualRect(grid.currentIndex()))
    QTest.keyClick(grid, Qt.Key.Key_Right)
    assert window.channel_list.currentRow() == 39
    QTest.keyClick(grid, Qt.Key.Key_Home)
    assert window.channel_list.currentRow() == 0
    QTest.keyClicks(grid, 'Channel 6')
    assert window.channel_list.currentRow() == 5
    # A channel is played from it, and has its menu.
    place = grid.visualRect(grid.model().index(2, 1)).center()
    assert grid.indexAt(place).row() == 2
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=place)
    QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert window.channel_list.currentRow() == 2 and played[-1] == 'Channel 3'
    window.channel_list.setCurrentCell(5, 1)
    assert window._in_channel_list(grid)
    top, bottom = grid.rows_in_view()
    assert top == 0 and 10 < bottom < 60
    window.attach_player()
    assert window.channel_views.currentWidget() is window.channel_list and window.channel_list.currentRow() == 5


@pytest.mark.parametrize('world', [False], indirect=True)
def test_a_table_stays_a_table(world):
    world.window.detach_player()
    _settle(world.app)
    assert world.window.channel_list.isVisible() and not world.window.channel_grid.isVisible()


def test_recordings_lie_side_by_side_too(world):
    window, now = world.window, int(time.time())
    window._dvr_entries = [DvrEntry(uuid=str(n), title=f'Film {n}', channel_name='City', start=now - 90000 - n * 60, duration=2700,
                                    status='Completed OK') for n in range(9)]
    window.show_dvr_status()
    window.detach_player()
    _settle(world.app)
    listed = window.recordings_pane.list
    places = [listed.visualRect(listed.model().index(row, 0)) for row in range(4)]
    assert places[0].top() == places[1].top() and places[0].right() < places[1].left()
    window.attach_player()
    _settle(world.app)
    places = [listed.visualRect(listed.model().index(row, 0)) for row in range(2)]
    assert places[0].left() == places[1].left() and places[1].top() > places[0].top()


def test_the_guide_while_it_is_out(world):
    window = world.window
    window._guide_pane()
    window.detach_player()
    window.show_view(world.ui.VIEW_GUIDE)
    _settle(world.app)
    assert window.player_container.window() is window.detached and not window.mini_player.isVisible()
    window.guide_put_back_btn.click()
    _settle(world.app)
    assert window.mini_player.isVisible() and window.mini_player.isAncestorOf(window.player_container)
    assert not window.guide_put_back_btn.isVisible()
    window.show_view(world.ui.VIEW_CHANNELS)
    assert window.right_pane.isAncestorOf(window.player_container)
    # Out of the corner of the guide.
    window.show_view(world.ui.VIEW_GUIDE)
    window.detach_player()
    window.show_view(world.ui.VIEW_CHANNELS)
    assert window.player_container.window() is window.detached


def test_fullscreen_is_of_its_own_window(world):
    window = world.window
    window.detach_player()
    _settle(world.app)
    out = window.detached
    QTest.keyClick(out, Qt.Key.Key_F)
    _settle(world.app)
    assert out.isFullScreen() and not window.isFullScreen() and window.is_fullscreen
    window.floating_bar.poke()
    assert window.floating_bar.isVisible() and window.floating_bar.window() is out
    assert not window.controls_bar.detach_btn.isVisible() and not window.controls_bar.pin_btn.isVisible()
    QTest.keyClick(out, Qt.Key.Key_Escape)
    _settle(world.app)
    assert not out.isFullScreen() and not window.is_fullscreen and window.controls_bar.detach_btn.isVisible()
    # Put back from fullscreen.
    window.toggle_fullscreen()
    window.attach_player()
    _settle(world.app)
    assert not window.is_fullscreen and window.controls_bar.window() is window and not window.isFullScreen()


def test_keys_work_in_its_window(world):
    window = world.window
    window.detach_player()
    _settle(world.app)
    muted = window.mute_btn.isChecked()
    QTest.keyClick(window.detached, Qt.Key.Key_M)
    assert world.player.is_muted() is not muted
    shortcuts = {action.shortcut().toString() for action in window.detached.actions()}
    assert {'F11', 'Ctrl+PgDown'} <= shortcuts or len(shortcuts) > 5


def test_on_top_and_place_where_the_desktop_lets_apps(world, monkeypatch):
    window = world.window
    window.detach_player()
    window.controls_bar.pin_btn.click()
    out = window.detached
    assert out.on_top and out.windowFlags() & Qt.WindowType.WindowStaysOnTopHint and out.isVisible()
    out.resize(700, 500)
    window.attach_player()
    assert window.config['detached_size'] == [700, 500] and window.config['detached_place'] and window.config['detached_on_top']
    window.detach_player()
    assert window.detached.size().width() == 700 and window.controls_bar.pin_btn.isChecked() and window.detached.on_top
    window.attach_player()
    # On Wayland neither: only the size.
    monkeypatch.setattr(detached_player.QGuiApplication, 'platformName', lambda: 'wayland')
    window.detach_player()
    assert not window.detached.on_top and not window.controls_bar.pin_btn.isVisible()
    assert window.detached.width() == 700
    window.attach_player()
    assert window.config['detached_place'] == ''


def test_settings_that_were_changed_by_hand():
    config = _normalize({'detached_size': [1, 'x'], 'detached_place': 7, 'detached_on_top': 'yes'})
    assert (config['detached_size'], config['detached_place'], config['detached_on_top']) == (None, '', False)


def test_quitting_leaves_no_window_and_the_next_start_has_it_attached(world):
    window = world.window
    window.detach_player()
    _settle(world.app)
    window.close()
    _settle(world.app)
    assert window.detached is None
    assert not any(isinstance(widget, detached_player.DetachedPlayer) and widget.isVisible() for widget in world.app.topLevelWidgets())


@pytest.mark.alone
def test_a_long_list_side_by_side(world):
    window = world.window
    window.channel_model.set_channels([Channel(uuid=f'c{n}', name=f'Channel {n}', number=n) for n in range(60000)])
    started = time.perf_counter()
    window.detach_player()
    window.repaint()
    world.app.processEvents()
    assert time.perf_counter() - started < 0.6
    started = time.perf_counter()
    window.resize(1400, 700)
    world.app.processEvents()
    assert time.perf_counter() - started < 0.25
