"""The groups, views and search box at the left of the main window."""

import json
from collections import Counter

from test_pyqt6_ui import _make_player, _settle

from tvhplayer.core.models import ChannelTag
from tvhplayer.core.recents import MOST, clean_recents, remember
from PyQt6 import QtWidgets


def test_recents_keep_the_newest_first_and_only_so_many():
    recents = {}
    for number in range(MOST + 5):
        assert remember(recents, 'one', f'c{number}')
    assert recents['one'][0] == f'c{MOST + 4}' and len(recents['one']) == MOST
    assert not remember(recents, 'one', f'c{MOST + 4}')
    assert remember(recents, 'one', f'c{MOST}') and recents['one'][:2] == [f'c{MOST}', f'c{MOST + 4}']
    assert not remember(recents, '', 'c1') and not remember(recents, 'one', '')


def test_a_damaged_list_of_recents_is_left_out():
    assert clean_recents(None) == clean_recents([1]) == {}
    assert clean_recents({'a': 'x', 'b': [1, 'k', 'k', ''], 'c': []}) == {'b': ['k']}


def _server_window(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    tags = [ChannelTag(uuid='t-fav', name='Favourites'), ChannelTag(uuid='t-news', name='News (24h)')]
    window._channels = [
        ui.Channel(uuid='a', name='Alpha', number=1, tag_ids=['t-fav']),
        ui.Channel(uuid='b', name='Beta', number=2, tag_ids=['t-news']),
        ui.Channel(uuid='c', name='Gamma', number=3),
    ]
    window._channel_tags, window._catalog, window._channels_server = tags, None, 'server'
    window._refresh_tag_combo()
    window._fill_channel_rows()
    window.show()
    _settle(app)
    names = lambda: [window.channel_model.channel_at(row).name for row in range(window.channel_model.rowCount())]
    return app, ui, window, names


def test_a_servers_groups_start_with_favorites_and_recents(monkeypatch, tmp_path):
    app, ui, window, names = _server_window(monkeypatch, tmp_path)
    try:
        groups, model = window.tag_row, window.tag_combo.model()
        shown = [model.index(row, 0).data() for row in range(model.rowCount())]
        # The server's own tag for favorites is not listed a second time.
        assert shown == ['Favorites (1)', 'Recents', 'All channels', 'News (24h) (1)']
        option = QtWidgets.QStyleOptionViewItem()
        groups.itemDelegate().initStyleOption(option, model.index(3, 0))
        assert option.text == 'News (24h)'
        assert groups.currentIndex().row() == 2 and names() == ['Alpha', 'Beta', 'Gamma']
        groups.setCurrentIndex(model.index(0, 0))
        assert names() == ['Alpha']
        groups.setCurrentIndex(model.index(1, 0))
        assert names() == []
        window._remember_channel(window._channels[2])
        assert names() == ['Gamma']
        # The choice stays while the groups are read again, and Jump to Now Playing leaves it.
        window._refresh_tag_combo()
        assert groups.currentIndex().row() == 1 and window.tag_combo.currentData() == 'recents'
        assert window.show_channel_in_list(window._channels[0])
        assert groups.currentIndex().row() == 2
        # A server without favorites has an empty group, not every channel.
        window._channel_tags = window._channel_tags[1:]
        window._refresh_tag_combo()
        groups.setCurrentIndex(model.index(0, 0))
        assert names() == []
    finally:
        window.close()
        app.processEvents()


def test_the_search_box_opens_and_a_closed_one_hides_no_channels(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    app, _ui, window, names = _server_window(monkeypatch, tmp_path)
    try:
        assert not window.search_box.isVisible()
        window._focus_search()
        assert window.search_box.isVisible() and window.search_btn.isChecked()
        window.search_box.setText('bet')
        assert names() == ['Beta']
        QTest.keyClick(window.search_box, Qt.Key.Key_Escape)
        assert not window.search_box.isVisible() and not window.search_btn.isChecked()
        assert names() == ['Alpha', 'Beta', 'Gamma']
    finally:
        window.close()
        app.processEvents()


def test_the_views_hide_in_fullscreen_and_come_back(monkeypatch, tmp_path):
    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        window.toggle_fullscreen()
        assert not window.view_rail.isVisible()
        window.toggle_fullscreen()
        assert window.view_rail.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_a_saved_channel_list_width_gets_room_for_the_groups_once(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({'pane_widths': [300, 640, 260]}))
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    groups = window.tag_row.width() + 6
    assert window.config['pane_widths'] == [300 + groups, 640, 260]
    window.save_config()
    window.close()
    app.processEvents()
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        assert window.config['pane_widths'][0] == 300 + groups
    finally:
        window.close()
        app.processEvents()


def test_long_group_names_get_room_up_to_a_limit(monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QComboBox

    from tvhplayer.sidebar import GroupList

    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        combo = QComboBox()
        combo.addItems(['TV'])
        groups = GroupList(combo)
        assert groups.width() == GroupList.WIDTH
        combo.clear()
        # As long as it takes with this computer's font.
        name = 'USA'
        combo.addItems(['TV', name])
        groups.follow()
        while groups.width() < GroupList.WIDTH + 20:
            name += ' W'
            combo.setItemText(1, name)
            groups.follow()
        middle = groups.width()
        assert GroupList.WIDTH < middle < GroupList.WIDEST
        combo.addItems(['A name longer than anybody would want to read beside the channels'])
        groups.follow()
        assert groups.width() == GroupList.WIDEST
    finally:
        window.close()
        app.processEvents()


def test_a_selected_button_has_an_icon_that_shows_on_its_color(monkeypatch, tmp_path):
    from PyQt6.QtGui import QIcon

    from tvhplayer import ui_theme

    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        ui_theme.apply(app, 'Organic')
        _settle(app)
        button = window.view_rail.buttons['channels']

        def ink(state):
            image = button.icon().pixmap(button.iconSize(), QIcon.Mode.Normal, state).toImage()
            points = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
            return max(points, key=lambda color: color.alpha()).lightness()

        assert abs(ink(QIcon.State.On) - ui_theme.color('selected').lightness()) > 80
        assert ink(QIcon.State.On) != ink(QIcon.State.Off)
    finally:
        ui_theme.apply(app, 'Fusion')
        window.close()
        app.processEvents()


def test_settings_open_from_the_foot_of_the_rail(monkeypatch, tmp_path):
    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        rail, button = window.view_rail, window.view_rail.settings_btn
        # Under every view, at the bottom, and no view itself.
        assert button.geometry().bottom() == rail.rect().bottom()
        assert button.y() > max(view.geometry().bottom() for view in rail.buttons.values())
        assert not button.isCheckable() and not button.icon().isNull()
        button.click()
        dialog = window.show_settings()
        assert dialog.isVisible() and rail.buttons['channels'].isChecked()
        button.click()
        assert window.show_settings() is dialog
        dialog.close()
    finally:
        window.close()
        app.processEvents()


def test_organics_buttons_that_are_on_are_tinted_not_filled(monkeypatch, tmp_path):
    from PyQt6.QtGui import QColor, QIcon, QImage

    from tvhplayer import ui_theme

    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        for dark in (False, True):
            ui_theme.apply(app, 'Organic')
            monkeypatch.setattr(ui_theme, 'colors', ui_theme.compose(dark, organic=True))
            window.search_btn.setChecked(True)
            for button in (window.search_btn, window.player_toolbar.sidebar_btn):
                button._paint_icon()
                image = QImage(button.size(), QImage.Format.Format_RGB32)
                image.fill(ui_theme.color('window'))
                button.render(image, flags=button.RenderFlag.DrawChildren)
                # Most of it is the fill; the rest is its edge, a ring for the focus, and the icon.
                middle = image.copy(4, 4, button.width() - 8, button.height() - 8)
                points = Counter(middle.pixel(x, y) for x in range(middle.width()) for y in range(middle.height()))
                fill = QColor(points.most_common(1)[0][0])
                # Another shade of the window, with an icon that can be read on it.
                assert fill != ui_theme.color('window')
                assert abs(fill.lightness() - ui_theme.color('window').lightness()) < 70
                icon = button.icon().pixmap(button.iconSize(), QIcon.Mode.Normal, QIcon.State.On).toImage()
                points = [icon.pixelColor(x, y) for x in range(icon.width()) for y in range(icon.height())]
                assert abs(max(points, key=lambda color: color.alpha()).lightness() - fill.lightness()) > 100
    finally:
        ui_theme.apply(app, 'Fusion')
        window.close()
        app.processEvents()


def test_the_list_of_groups_is_dragged_wider_and_stays_so(monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    from tvhplayer.sidebar import GroupList

    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    window.resize(1300, 700)
    window.splitter.setSizes([600, 700])
    _settle(app)
    groups, edge = window.tag_row, window.tag_edge
    before, listed = groups.width(), window.channel_list.width()
    QTest.mousePress(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
    QTest.mouseMove(edge, QPoint(83, 50))
    QTest.mouseRelease(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
    _settle(app)
    wide = groups.width()
    assert wide > before and window.channel_list.width() == listed - (wide - before)
    assert window.config['group_list_width'] == wide
    # Other groups do not change a width that was chosen.
    window._refresh_tag_combo()
    assert groups.width() == wide
    # The arrow keys do the same, and the channels keep room.
    QTest.keyClick(edge, Qt.Key.Key_Left)
    assert groups.width() == wide - edge.STEP == window.config['group_list_width']
    for _ in range(80):
        QTest.keyClick(edge, Qt.Key.Key_Right)
    assert groups.width() <= GroupList.MOST and groups.width() <= window.lists.width() - edge.ROOM
    for _ in range(80):
        QTest.keyClick(edge, Qt.Key.Key_Left)
    assert groups.width() == GroupList.LEAST
    window.close()
    app.processEvents()
    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        assert window.tag_row.width() == GroupList.LEAST
        # Back to what the names need.
        QTest.mouseDClick(window.tag_edge, Qt.MouseButton.LeftButton)
        assert window.tag_row.width() == before and window.config['group_list_width'] == 0
        window._show_groups(False)
        assert window.tag_edge.isHidden()
    finally:
        window.close()
        app.processEvents()


def test_in_a_narrow_pane_the_groups_still_follow_the_pointer(monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        window.resize(1200, 700)
        window.splitter.setSizes([200, 1000])
        _settle(app)
        groups, edge = window.tag_row, window.tag_edge

        def drag(by):
            before = groups.width()
            QTest.mousePress(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
            QTest.mouseMove(edge, QPoint(3 + by, 50))
            QTest.mouseRelease(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
            _settle(app)
            return groups.width() - before

        # As wide as long names make them by themselves.
        groups.choose_width(groups.WIDEST - 40)
        _settle(app)
        pane = window.left_pane.width()
        assert drag(40) == 40
        # At the most there is room for, dragging further does not make them narrower.
        assert drag(200) >= 0
        assert drag(20) == 0
        QTest.keyClick(edge, Qt.Key.Key_Right)
        assert groups.width() >= groups.WIDEST
        assert window.channel_list.width() >= 90 and window.left_pane.width() <= pane + 16
        assert drag(-60) == -60
    finally:
        window.close()
        app.processEvents()
