"""The menu behind its button, the menus of macOS, and the channel list's options in Settings."""

from test_pyqt6_ui import _make_player, _settle


def _labels(menu):
    return [action.text().replace('&', '') if not action.isSeparator() else '-' for action in menu.actions()]


def _sent_by_keys(window):
    return {key.toString(): action for action in window.actions() for key in action.shortcuts()}


def test_the_button_opens_one_menu(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        window.resize(1180, 680)
        window.show()
        _settle(app)
        assert _labels(window.main_menu) == [
            'Add TV Source…', 'TV Sources…', 'Settings…', '-', 'Fullscreen', 'Jump to Now Playing',
            'Reload Channel List', 'Tasks', '-', 'Playback', 'Help', '-', 'Quit TVHplayer']
        assert window.menuWidget() is None or window.window_frame is not None
        button = window.player_toolbar.menu_btn
        assert button.accessibleName() == 'Menu' and button.shortcut().toString() == 'F10'
        button.click()
        assert window.main_menu.isVisible() and button.isChecked()
        assert not window.fullscreen_action.isCheckable()
        window.main_menu.close()
        _settle(app)
        assert not button.isChecked()
        # A click on the button while the menu is open closes it, and does not open it again.
        button.click()
        assert not window.main_menu.isVisible() and not button.isChecked()
        window.player_toolbar._menu_closed -= 1
        button.click()
        assert window.main_menu.isVisible()
        window.main_menu.close()
    finally:
        window.close()
        app.processEvents()


def test_the_menu_ends_where_its_button_does(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        # Narrow enough for the offscreen screen, which would move the menu.
        window.move(0, 0)
        window.show()
        _settle(app)
        asked = []
        monkeypatch.setattr(window.main_menu, 'popup', asked.append)
        button = window.player_toolbar.menu_btn
        button.click()
        corner = button.mapToGlobal(button.rect().bottomRight())
        assert asked[0].x() + window.main_menu.sizeHint().width() == corner.x() + 1
        assert asked[0].y() > corner.y()
    finally:
        window.close()
        app.processEvents()


def test_every_key_still_works_without_a_menu_bar(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        keys = _sent_by_keys(window)
        for key in ('Ctrl+I', 'Ctrl+,', 'Ctrl+J', 'F5', 'Ctrl+G', 'Ctrl+Q', 'Ctrl++', 'Ctrl+-', ui.FULLSCREEN_KEY, ui.HELP_KEY):
            assert ui.QKeySequence(key).toString() in keys, key
    finally:
        window.close()
        app.processEvents()


def test_macos_keeps_its_menus_at_the_top(monkeypatch, tmp_path):
    def mac(ui):
        monkeypatch.setattr(ui.TVHeadendClient, 'uses_menu_bar', staticmethod(lambda: True))
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, keep_place=False: None)

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path, mac)
    try:
        window.show()
        assert window.main_menu is None and not hasattr(window.player_toolbar, 'menu_btn')
        menus = {action.text().replace('&', ''): action.menu() for action in window.menuBar().actions()}
        assert list(menus) == ['File', 'View', 'Playback', 'Help']
        assert _labels(menus['File']) == ['Add TV Source…', 'TV Sources…', '-', 'Settings…', '-', 'Quit TVHplayer']
        assert _labels(menus['View']) == ['Fullscreen', 'Jump to Now Playing', 'Reload Channel List', 'Tasks',
                                          'Program Guide', 'Recordings']
        window.toggle_fullscreen()
        assert not window.menuBar().isVisible()
        window.toggle_fullscreen()
        assert window.menuBar().isVisible()
    finally:
        window.close()
        app.processEvents()


def test_settings_has_what_the_channel_list_shows(monkeypatch, tmp_path):
    from tvhplayer.settings_dialog import SettingsDialog

    app, ui, window, _player = _make_player(monkeypatch, tmp_path, cards=True)
    dialog = SettingsDialog(window, window)
    try:
        saved = lambda: window.config_store.load()['channel_list']
        header = window.channel_list.horizontalHeader()
        assert dialog.list_combo.currentData() is False and dialog.table_group.isHidden()
        # Every option and column has a switch, or is the choice of rows or a table.
        assert set(dialog.channel_switches) | {'table', 'logos'} == {
            *window._channel_option_actions, *window._channel_column_actions}
        dialog.list_combo.setCurrentIndex(1)
        assert saved()['table'] and not header.isHidden() and not dialog.table_group.isHidden()
        dialog.channel_switches['next'].setChecked(True)
        assert saved()['columns']['next'] and not header.isSectionHidden(ui.COL_NEXT)
        dialog.density_combo.setCurrentIndex(dialog.density_combo.findData('spacious'))
        assert saved()['density'] == 'spacious'
        dialog.channel_switches['tag_filter'].setChecked(False)
        assert window.tag_row.isHidden()
        # What changes elsewhere, as with a right click on the header, shows here.
        window._channel_column_actions['type'].setChecked(True)
        assert dialog.channel_switches['type'].isChecked()
        dialog.logos_check.setChecked(False)
        dialog.reset_list_btn.click()
        assert dialog.list_combo.currentData() is False and dialog.density_combo.currentData() == 'comfortable'
        assert dialog.channel_switches['tag_filter'].isChecked() and dialog.logos_check.isChecked()
        assert not dialog.channel_switches['next'].isChecked() and dialog.table_group.isHidden()
        assert not saved()['table'] and saved()['logos'] and not window.tag_row.isHidden()
    finally:
        dialog.close()
        window.close()
        app.processEvents()
