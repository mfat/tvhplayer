"""The groups, views and search box at the left of the main window."""

import json

from test_pyqt6_ui import _make_player, _settle

from tvhplayer.core.models import ChannelTag
from tvhplayer.core.recents import MOST, clean_recents, remember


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
        option = ui.QStyleOptionViewItem()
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


def test_the_views_open_the_guide_and_recordings_and_hide_in_fullscreen(monkeypatch, tmp_path):
    app, _ui, window, _names = _server_window(monkeypatch, tmp_path)
    try:
        opened = []
        monkeypatch.setattr(window, 'show_guide', lambda: opened.append('guide'))
        monkeypatch.setattr(window, 'show_dvr_status', lambda: opened.append('recordings'))
        for view in ('guide', 'recordings'):
            window.view_rail.buttons[view].click()
        assert opened == ['guide', 'recordings'] and window.view_rail.buttons['channels'].isChecked()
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
