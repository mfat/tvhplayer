"""The guide as a view of the main window, with the picture in its corner."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from test_direct_window import Window
from test_pyqt6_ui import _make_player, _settle


@pytest.fixture
def world(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    window._channels = [ui.Channel(uuid='a', name='Alpha', number=1), ui.Channel(uuid='b', name='Bravo', number=2)]
    window._channels_server = window._playback_server = 'server'
    window._fill_channel_rows()
    window._show_channel_list()
    window.resize(1180, 680)
    window.show()
    _settle(app)
    yield app, ui, window, player
    window.close()
    app.processEvents()


def test_the_picture_goes_to_the_guide_and_back(world):
    app, _ui, window, _player = world
    picture, frame = window.player_container, window.video_frame
    window._playback_channel, window._playback_active = window._channels[0], True
    window._sync_play_button()
    window.view_rail.buttons['guide'].click()
    _settle(app)
    guide, mini = window._guide, window.mini_player
    assert guide.isVisible() and not window.splitter.isVisible() and guide.window() is window
    assert window.view_rail.buttons['guide'].isChecked()
    assert mini.isAncestorOf(picture) and picture.isVisible() and window.video_frame is frame
    assert window.idle_splash.size() == picture.size()
    # Its controls are those of the player.
    assert mini.play_btn.accessibleName() == 'Stop'
    window.toggle_mute()
    assert mini.mute_btn.accessibleName() == 'Unmute'
    mini.mute_btn.click()
    assert mini.mute_btn.accessibleName() == 'Mute' and not window.mute_btn.isChecked()
    mini.open_btn.click()
    _settle(app)
    assert window.splitter.isVisible() and window.right_pane.isAncestorOf(picture) and picture.isVisible()
    # Between the toolbar and the controls, as before.
    order = [window.right_layout.itemAt(n).widget() for n in range(window.right_layout.count())]
    assert order == [window.player_toolbar, picture, window.controls_bar]
    # What is playing went on.
    assert window._playback_active and window._playback_channel is window._channels[0]
    for _ in range(5):
        window.show_view('guide')
        window.show_view('channels')
    assert window.right_layout.count() == 3 and window.view_stack.count() == 2


def test_escape_leaves_the_guide_and_a_hidden_sidebar_stays_hidden(world):
    app, _ui, window, _player = world
    window.player_toolbar.sidebar_btn.click()
    assert not window.view_rail.isVisible()
    window.guide_action.trigger()
    assert window.guide_is_shown() and window.view_rail.isVisible()
    window._guide.find_box.setFocus()
    window._guide.find_box.setText('al')
    QTest.keyClick(window._guide.find_box, Qt.Key.Key_Escape)
    assert window.guide_is_shown() and not window._guide.find_box.text()
    QTest.keyClick(window._guide.grid, Qt.Key.Key_Escape)
    assert not window.guide_is_shown() and not window.view_rail.isVisible() and not window.left_pane.isVisible()


def test_fullscreen_from_the_guide_comes_back_to_it(world):
    app, _ui, window, _player = world
    window.show_guide()
    window.toggle_fullscreen()
    _settle(app)
    assert window.is_fullscreen and window.right_pane.isAncestorOf(window.player_container)
    assert window.player_container.isVisible() and not window._guide.isVisible()
    window.toggle_fullscreen()
    _settle(app)
    assert window.guide_is_shown() and window.mini_player.isAncestorOf(window.player_container)


def test_keys_and_messages_are_those_of_the_guide(world, monkeypatch):
    app, _ui, window, _player = world
    window.show_guide()
    recorded = []
    monkeypatch.setattr(window._guide, 'toggle_recording', lambda channel, event: recorded.append(channel.name))
    monkeypatch.setattr(window, 'start_recording', lambda: recorded.append('the channel being watched'))
    next(item for item in window.playback_actions if item is not None and item.shortcut().toString() == 'Ctrl+R').trigger()
    assert recorded == ['Alpha']
    window._focus_search()
    assert app.focusWidget() is window._guide.find_box and not window.search_box.isVisible()
    window.statusbar.showMessage('The disk is full')
    assert window._guide.status_label.text() == 'The disk is full'
    window._guide._status_timer.timeout.emit()
    assert window._guide.status_label.text() == ''
    reloads = []
    monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: reloads.append('channels'))
    monkeypatch.setattr(window._guide, 'reload', lambda: reloads.append('guide'))
    window.reload_channels_action.trigger()
    assert reloads == ['channels', 'guide']
    # Jump to Now Playing shows the channel in its list.
    window.show_channel_in_list(window._channels[1])
    assert not window.guide_is_shown()


def test_the_window_can_stay_small_with_the_guide(world):
    app, _ui, window, _player = world
    before = window.minimumSizeHint().width()
    window.show_guide()
    _settle(app)
    assert window.minimumSizeHint().width() <= max(before, 900)


def test_the_guide_of_a_playlist_has_its_groups(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    try:
        tv.add()
        window = tv.window
        window.show()
        window.show_guide(tv.channel(1))
        tv.until(window.guide_is_shown, 'the guide')
        guide = window._guide
        names = lambda: [channel.name for channel in guide.grid.channels]
        assert names() == ['TV A', 'TV B', 'TV C'] and guide.tag_combo.isVisible()
        rows = [guide.tag_combo.itemText(row) for row in range(guide.tag_combo.count())]
        assert rows == ['Favorites (0)', 'Recents', 'All channels', 'Even (3)', 'Odd (2)']
        guide.tag_combo.setCurrentIndex(4)
        tv.until(lambda: names() == ['TV B'], 'the group')
        assert window.tag_combo.currentIndex() == 4 and window.tag_row.currentIndex().row() == 4
        # In the tray with the guide open, a guide that was read again is still this playlist's.
        window.hide()
        window.tag_combo.setCurrentIndex(2)
        tv.until(lambda: names() == ['TV A', 'TV B', 'TV C'], 'all channels')
        assert guide.tag_combo.currentIndex() == 2 and window.native_guide() is not None
    finally:
        tv.close()


def test_the_panel_under_the_guide_is_dragged_higher_and_stays_so(world):
    app, _ui, window, _player = world
    window.show_guide()
    _settle(app)
    guide, mini = window._guide, window.mini_player
    height, width = guide.details.height(), mini.width()
    # As it was drawn, until it is dragged.
    assert (mini.width(), mini.height()) == (284, 160)
    grid, words = guide.grid.height(), guide.description_text.height()
    guide.upright.setSizes([guide.upright.height() - height - 120, height + 120])
    guide.upright.splitterMoved.emit(0, 1)
    _settle(app)
    higher = guide.details.height()
    assert higher > height + 100 and guide.grid.height() == grid - (higher - height)
    assert guide.description_text.height() > words + 100
    # The picture grows with it, in its shape.
    assert mini.width() > width + 150 and abs(mini.width() / mini.height() - 16 / 9) < 0.02
    assert window.config['guide_details_height'] == higher
    # A larger window gives its height to the guide.
    window.resize(window.width(), window.height() + 60)
    _settle(app)
    assert guide.details.height() == higher
    window.show_view('channels')
    window.show_view('guide')
    _settle(app)
    assert guide.details.height() == higher
    # Smaller than it was drawn too, and never so small that the buttons are cut.
    guide.upright.setSizes([5000, 1])
    _settle(app)
    assert guide.details.height() < height and mini.height() >= mini.LEAST[1]
    for button in (guide.watch_btn, guide.record_btn):
        assert button.height() >= button.minimumSizeHint().height()


def test_a_saved_height_of_the_guides_panel_comes_back_within_the_window(world):
    app, _ui, window, _player = world
    window.config['guide_details_height'] = 290
    window.show_guide()
    _settle(app)
    assert window._guide.details.height() == 290
    window.config['guide_details_height'] = 9000
    window._show_guide_details()
    _settle(app)
    assert window._guide.grid.height() > 0 and window.height() <= 700


def test_damaged_sizes_are_left_out():
    from tvhplayer.core.config import _normalize

    for bad in ('wide', -4, True, None, 10 ** 6, 2.5):
        config = _normalize({'group_list_width': bad, 'category_list_width': bad, 'guide_details_height': bad})
        assert config['group_list_width'] == config['category_list_width'] == config['guide_details_height'] == 0
