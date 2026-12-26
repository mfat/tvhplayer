import os
from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication


def _apply(monkeypatch, answers, theme, mode='system', palettes=None):
    """Apply ``theme`` with the desktop's answers in turn; return the desktop's callback and what was applied."""
    from tvhplayer import ui_theme

    app = QApplication.instance()
    callbacks = []
    applied = []
    pinned = []
    styles = []
    answers = iter(answers)
    monkeypatch.setattr(ui_theme.desktop, 'system_color_scheme', lambda _app: next(answers))
    monkeypatch.setattr(ui_theme.desktop, 'watch', lambda _app, callback: callbacks.append(callback))
    monkeypatch.setattr(ui_theme, '_apply_colors', lambda _app, dark: applied.append(dark))
    monkeypatch.setattr(ui_theme, '_load_fonts', lambda: None)
    monkeypatch.setattr(ui_theme, '_kde_color_scheme', lambda _app, _scheme: False)
    monkeypatch.setattr(app.styleHints(), 'setColorScheme', pinned.append, raising=False)
    monkeypatch.setattr(app, 'setStyle', lambda style: styles.append(style.baseStyle().name()))
    for name, value in (('_active', False), ('_organic', False), ('_scheme', None), ('_watching', False),
                        ('_default_font', None), ('_mode', mode)):
        monkeypatch.setattr(ui_theme, name, value)
    monkeypatch.setattr(app, 'setProperty', lambda *_args: True)
    monkeypatch.setattr(app, 'setPalette', (palettes if palettes is not None else []).append)
    assert ui_theme.apply(app, theme)
    return (callbacks[0] if callbacks else None), applied, pinned, styles


def test_tvhplayer_theme_follows_the_desktop_between_light_and_dark(monkeypatch):
    dark, light, unknown = Qt.ColorScheme.Dark, Qt.ColorScheme.Light, Qt.ColorScheme.Unknown
    changed, applied, pinned, styles = _apply(monkeypatch, [dark, dark, light, unknown], 'TVHplayer')
    assert styles == ['fusion']
    assert applied == [True]
    assert pinned == [dark]
    changed()  # Qt echoing the pin: same scheme, nothing to do.
    changed()
    assert applied == [True, False]
    changed()  # No answer any more: keep what is shown.
    assert applied == [True, False]
    assert pinned == [dark, light]


def test_a_qt_style_paints_the_tvhplayer_colors_in_every_role(monkeypatch):
    from PyQt6.QtGui import QPalette
    from tvhplayer import ui_theme

    palettes = []
    changed, applied, pinned, styles = _apply(monkeypatch, [Qt.ColorScheme.Dark], 'Fusion', palettes=palettes)
    assert applied == []
    assert pinned == [Qt.ColorScheme.Dark]
    # Not the desktop's palette, which on GNOME has a white Mid for grid lines and borders.
    for group in ui_theme.ALL:
        assert palettes[-1].color(group, QPalette.ColorRole.Window) == ui_theme._qcolor(ui_theme.DARK['window'])
        assert palettes[-1].color(group, QPalette.ColorRole.Mid) == ui_theme._qcolor(ui_theme.DARK['list_edge'])
        assert palettes[-1].color(group, QPalette.ColorRole.Shadow) == ui_theme._qcolor(ui_theme.DARK['list_edge'])


def test_a_theme_change_while_running_takes_the_tvhplayer_look_off_and_back(monkeypatch):
    from tvhplayer import ui_theme

    dark = Qt.ColorScheme.Dark
    app = QApplication.instance()
    sheets = []
    monkeypatch.setattr(app, 'setStyleSheet', sheets.append)
    _changed, applied, _pinned, styles = _apply(monkeypatch, [dark, dark, dark], 'TVHplayer')
    assert ui_theme.is_active()
    assert ui_theme.apply(app, 'Fusion')
    assert not ui_theme.is_active()
    assert ui_theme.apply(app, 'TVHplayer')
    assert ui_theme.is_active()
    # The look is drawn by the style: Qt does not support a style sheet over a style of the app's own.
    assert sheets == []
    # Each change applies the desktop's scheme again; only TVHplayer brings its colors.
    assert applied == [True, True]
    assert len(styles) == 3


def test_an_unknown_theme_changes_nothing(monkeypatch):
    from tvhplayer import ui_theme

    assert not ui_theme.apply(QApplication.instance(), 'No Such Style')


def test_style_key_finds_qt_styles_and_falls_back_for_unknown_names():
    from tvhplayer.ui_theme import style_key

    assert style_key('TVHplayer') == 'Fusion'
    assert style_key('fusion') == 'Fusion'
    assert style_key('No Such Style') is None


def test_both_color_sets_have_every_color():
    from tvhplayer.ui_theme import DARK, LABELS, LIGHT, _qcolor

    assert LIGHT.keys() == DARK.keys()
    for colors in (LIGHT, DARK):
        assert all(_qcolor(value).isValid() for value in colors.values())
    for _size, _weight, ink, ink_off in LABELS.values():
        assert {ink, ink_off} - {None} <= LIGHT.keys()


def test_the_tvhplayer_look_s_default_accent_is_gnome_blue():
    from tvhplayer.ui_theme import DARK, LIGHT, compose

    for dark, base in ((False, LIGHT), (True, DARK)):
        colors = compose(dark)
        assert colors == compose(dark, 'blue')
        assert colors['accent'] == '#3584e4'
        assert colors['window'] == base['window'] and colors['ink'] == base['ink']
    assert compose(True, 'No such accent', 'No such window') == compose(True)
    # Organic keeps its own graphite accent.
    assert compose(False, organic=True)['accent'] != '#3584e4'


def test_every_accent_and_window_color_gives_every_color(qapp):
    from tvhplayer.ui_theme import LIGHT, _qcolor, accent_choices, compose, window_color_choices

    for accent, _label in accent_choices():
        for window, _label in window_color_choices():
            for dark in (False, True):
                colors = compose(dark, accent, window)
                assert colors.keys() == LIGHT.keys()
                assert all(_qcolor(value).isValid() for value in colors.values()), (accent, window, dark)


def test_a_retired_accent_becomes_the_one_it_looked_like():
    from tvhplayer.ui_theme import ACCENTS, RETIRED_ACCENTS, compose, normalize_accent

    assert normalize_accent('orange') == 'terracotta'
    assert normalize_accent(' Ochre ') == 'marigold'
    assert compose(False, 'orange') == compose(False, 'terracotta')
    assert not set(RETIRED_ACCENTS) & set(ACCENTS)
    assert set(RETIRED_ACCENTS.values()) <= set(ACCENTS)
    assert ACCENTS['blue'][1] == '#3584e4'


def test_organic_colors_are_jottr_s_paper_with_selections_filled_by_the_accent(qapp):
    from tvhplayer.ui_theme import (
        ACCENTS, LIGHT, ORGANIC_ACT, WINDOW_COLORS, _qcolor, accent_choices, compose, window_color_choices,
    )

    light = compose(False, organic=True)
    assert light['window'] == WINDOW_COLORS['paper'][1][0]
    assert light['accent'] == ORGANIC_ACT['paper'][0][0]
    assert light['on_accent'] == ORGANIC_ACT['paper'][0][3]
    assert (light['selected'], light['selected_ink']) == (light['accent'], light['on_accent'])
    assert compose(True, 'teal', 'cream', organic=True)['selected'] == ACCENTS['teal'][3]
    for accent, _label in accent_choices():
        for window, _label in window_color_choices():
            for dark in (False, True):
                colors = compose(dark, accent, window, organic=True)
                assert colors.keys() == LIGHT.keys()
                assert all(_qcolor(value).isValid() for value in colors.values()), (accent, window, dark)


def test_organic_runs_on_fusion_as_the_app_s_own_theme(monkeypatch):
    from tvhplayer import ui_theme

    assert ui_theme.style_key('Organic') == 'Fusion'
    _changed, applied, _pinned, styles = _apply(monkeypatch, [Qt.ColorScheme.Light] * 2, 'Organic')
    assert styles == ['fusion']
    assert applied == [False]
    assert ui_theme.is_active() and ui_theme.is_organic()
    assert ui_theme.apply(QApplication.instance(), 'TVHplayer')
    assert ui_theme.is_active() and not ui_theme.is_organic()


def test_organic_rounds_popups_and_draws_its_own_check_boxes(qapp, monkeypatch):
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QCheckBox, QMenu, QStyleOptionButton
    from tvhplayer import ui_theme

    monkeypatch.setattr(ui_theme, '_active', True)
    monkeypatch.setattr(ui_theme, '_organic', True)
    monkeypatch.setattr(ui_theme, 'colors', ui_theme.compose(False, organic=True))
    style = ui_theme.ThemeStyle('Fusion')
    menu = QMenu()
    style.polish(menu)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    box = QCheckBox()
    option = QStyleOptionButton()
    option.initFrom(box)
    option.rect = QRect(0, 0, 18, 18)
    option.state |= ui_theme.State.State_On | ui_theme.State.State_Enabled
    image = QImage(18, 18, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    style.drawPrimitive(ui_theme.PE.PE_IndicatorCheckBox, option, painter, box)
    painter.end()
    # Filled with the accent at its edge, the check in the accent's ink at its middle.
    assert image.pixelColor(9, 2).name() == ui_theme.colors['accent']
    assert image.pixelColor(0, 0).alpha() == 0


def test_accent_reaches_every_theme_but_window_color_only_the_tvhplayer_theme(qapp, monkeypatch):
    from PyQt6.QtGui import QPalette
    from tvhplayer import ui_theme

    palettes = []
    monkeypatch.setattr(ui_theme, '_set_palette', lambda _app, palette: palettes.append(palette))
    monkeypatch.setattr(ui_theme, '_scheme', Qt.ColorScheme.Dark)
    monkeypatch.setattr(ui_theme, '_watching', True)
    monkeypatch.setattr(ui_theme, '_accent', ui_theme.ACCENT_DEFAULT)
    monkeypatch.setattr(ui_theme, '_window', ui_theme.WINDOW_DEFAULT)
    monkeypatch.setattr(ui_theme, 'colors', ui_theme.DARK)
    window = QPalette.ColorRole.Window
    highlight = QPalette.ColorRole.Highlight

    monkeypatch.setattr(ui_theme, '_active', False)
    ui_theme.set_window_color(qapp, 'cream')
    ui_theme.set_accent(qapp, 'Sage')
    assert palettes[-1].color(window) == ui_theme._qcolor(ui_theme.DARK['window'])
    assert palettes[-1].color(highlight) == QColor(ui_theme.ACCENTS['sage'][3])

    monkeypatch.setattr(ui_theme, '_active', True)
    ui_theme.set_window_color(qapp, 'cream')
    assert palettes[-1].color(window) == QColor(ui_theme.WINDOW_COLORS['cream'][2][0])
    assert palettes[-1].color(highlight) == QColor(ui_theme.ACCENTS['sage'][3])
    assert ui_theme.color('window') == QColor(ui_theme.WINDOW_COLORS['cream'][2][0])


def test_tables_get_their_grid_back_with_a_qt_style(qapp, monkeypatch):
    from PyQt6.QtWidgets import QTableWidget
    from tvhplayer import ui_theme

    style = ui_theme.ThemeStyle('Fusion')
    table = QTableWidget(2, 2)
    monkeypatch.setattr(ui_theme, '_active', True)
    style.polish(table)
    assert not table.showGrid()
    monkeypatch.setattr(ui_theme, '_active', False)
    style.unpolish(table)
    assert table.showGrid()


def test_dropdowns_get_the_style_s_own_list_back_after_the_tvhplayer_theme(qapp, monkeypatch):
    from PyQt6.QtWidgets import QComboBox
    from tvhplayer import ui_theme

    combo = QComboBox()
    native = combo.itemDelegate()
    style = ui_theme.ThemeStyle('Fusion')
    monkeypatch.setattr(ui_theme, '_active', True)
    style.polish(combo)
    assert combo.itemDelegate() is not native
    style.polish(combo)  # Polished again, as after a light or dark change: still the same one.
    ours = combo.itemDelegate()
    style.polish(combo)
    assert combo.itemDelegate() is ours
    monkeypatch.setattr(ui_theme, '_active', False)
    style.unpolish(combo)
    assert combo.itemDelegate() is native


def test_labels_take_the_new_colors_after_a_light_or_dark_change(qapp, monkeypatch):
    from PyQt6.QtGui import QPalette
    from PyQt6.QtWidgets import QLabel
    from tvhplayer import ui_theme

    label = QLabel('A description')
    label.setObjectName('rowDesc')
    style = ui_theme.ThemeStyle('Fusion')
    palette = qapp.palette()
    monkeypatch.setattr(ui_theme, '_active', True)
    monkeypatch.setattr(ui_theme, 'colors', ui_theme.LIGHT)
    try:
        style.polish(label)
        ink = QPalette.ColorRole.WindowText
        assert label.palette().color(ink) == ui_theme._qcolor(ui_theme.LIGHT['muted'])
        assert label.font().pointSizeF() == 9
        ui_theme._apply_colors(qapp, True)
        assert label.palette().color(ink) == ui_theme._qcolor(ui_theme.DARK['muted'])
        assert qapp.styleSheet() == ''
        monkeypatch.setattr(ui_theme, '_active', False)
        style.unpolish(label)
        assert label.palette().color(ink) == qapp.palette().color(ink)
    finally:
        qapp.setPalette(palette)


def test_an_option_wrapped_as_another_class_is_drawn_as_its_own(qapp):
    from PyQt6 import sip
    from PyQt6.QtWidgets import QStyleOption, QStyleOptionFrame, QStyleOptionViewItem
    from tvhplayer import ui_theme

    item = QStyleOptionViewItem()
    stale = sip.cast(sip.cast(item, QStyleOption), QStyleOptionFrame)
    assert type(ui_theme._typed(stale)) is QStyleOptionViewItem
    assert ui_theme._typed(item) is item


def test_light_or_dark_can_be_set_over_the_desktop_and_given_back(monkeypatch):
    from tvhplayer import ui_theme

    dark, light = Qt.ColorScheme.Dark, Qt.ColorScheme.Light
    changed, applied, pinned, _styles = _apply(monkeypatch, [dark, dark, dark], 'TVHplayer')
    app = QApplication.instance()
    ui_theme.set_color_scheme(app, 'light')
    assert applied == [True, False]
    changed()  # The desktop changing has no say while Light is set.
    assert applied == [True, False]
    ui_theme.set_color_scheme(app, 'system')
    assert applied == [True, False, True]
    # Following the desktop again first takes off the app's own pin.
    assert pinned == [dark, light, Qt.ColorScheme.Unknown, dark]


def test_light_or_dark_set_before_start_is_used_from_the_first_paint(monkeypatch):
    _changed, applied, pinned, _styles = _apply(monkeypatch, [Qt.ColorScheme.Light], 'TVHplayer', mode='dark')
    assert applied == [True]
    assert pinned == [Qt.ColorScheme.Dark]


def test_kde_styles_get_a_dark_scheme_outside_kde_but_kde_keeps_its_own(qapp, monkeypatch):
    from tvhplayer import ui_theme

    monkeypatch.setattr(ui_theme.QStandardPaths, 'locate', lambda _where, name: f'/schemes/{name}')
    monkeypatch.setattr(qapp, 'setProperty', lambda _name, value: setattr(qapp, '_kde', value) or True)
    monkeypatch.setattr(qapp, 'property', lambda _name: getattr(qapp, '_kde', None))
    monkeypatch.setattr(qapp, '_kde', None, raising=False)
    monkeypatch.setenv('XDG_CURRENT_DESKTOP', 'ubuntu:GNOME')
    monkeypatch.setattr(ui_theme, '_mode', 'system')
    assert ui_theme._kde_color_scheme(qapp, Qt.ColorScheme.Dark)
    assert qapp._kde == '/schemes/color-schemes/BreezeDark.colors'
    assert not ui_theme._kde_color_scheme(qapp, Qt.ColorScheme.Dark)  # No change, no new style.
    monkeypatch.setenv('XDG_CURRENT_DESKTOP', 'KDE')
    assert ui_theme._kde_color_scheme(qapp, Qt.ColorScheme.Dark)
    assert qapp._kde is None
    monkeypatch.setattr(ui_theme, '_mode', 'light')
    ui_theme._kde_color_scheme(qapp, Qt.ColorScheme.Light)
    assert qapp._kde == '/schemes/color-schemes/BreezeLight.colors'


def test_tvhplayer_dropdowns_show_every_item_without_scrolling(qapp, monkeypatch):
    from PyQt6.QtWidgets import QComboBox, QStyle
    from tvhplayer import ui_theme

    style = ui_theme.ThemeStyle('Fusion')
    monkeypatch.setattr(ui_theme, '_active', True)
    assert style.styleHint(QStyle.StyleHint.SH_ComboBox_Popup, None, QComboBox()) == 0
    monkeypatch.setattr(ui_theme, '_active', False)
    assert style.styleHint(QStyle.StyleHint.SH_ComboBox_Popup, None, QComboBox()) == \
        ui_theme.QStyleFactory.create('Fusion').styleHint(QStyle.StyleHint.SH_ComboBox_Popup, None, QComboBox())


def test_tooltips_take_the_app_palette_after_qt_gives_them_the_desktops(qapp):
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QLabel, QToolTip
    from tvhplayer import ui_theme

    text = QPalette.ColorRole.ToolTipText
    app_palette, tip_palette = qapp.palette(), QToolTip.palette()
    ours = QPalette(app_palette)
    ours.setColor(text, QColor('#fcfcfc'))
    # At startup Qt's theme change gives tooltips the desktop's palette again, black text on GNOME.
    desktops = QPalette(tip_palette)
    desktops.setColor(text, QColor('#000000'))
    try:
        qapp.setPalette(ours)
        QToolTip.setPalette(desktops)
        tip = QLabel(None, Qt.WindowType.ToolTip)
        tip.setPalette(QToolTip.palette())
        ui_theme.ThemeStyle('Fusion').polish(tip)
        assert tip.palette().color(text) == QColor('#fcfcfc')
    finally:
        qapp.setPalette(app_palette)
        QToolTip.setPalette(tip_palette)


def test_organic_buttons_distinguish_checked_pressed_and_disabled(qapp, monkeypatch):
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QPushButton, QStyleOptionButton
    from tvhplayer import ui_theme as theme

    monkeypatch.setattr(theme, '_organic', True)
    button = QPushButton('Play')

    def render(state):
        option = QStyleOptionButton()
        option.rect = QRect(0, 0, 120, 36)
        option.state = state
        image = QImage(120, 36, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        theme.ThemeStyle._button(option, painter, button)
        painter.end()
        return image

    enabled = theme.State.State_Enabled
    for dark in (False, True):
        monkeypatch.setattr(theme, 'colors', theme.compose(dark, organic=True))
        normal = render(enabled)
        checked = render(enabled | theme.State.State_On)
        assert checked != normal
        # Disabled controls must ignore stale interaction flags.
        assert render(theme.State.State_None) == render(theme.State.State_Sunken | theme.State.State_MouseOver)
        button.setProperty('primary', True)
        assert render(enabled) != render(enabled | theme.State.State_Sunken)
        assert render(enabled) != render(enabled | theme.State.State_HasFocus)
        button.setProperty('primary', False)


def test_organic_status_strip_leaves_card_corners_clear(qapp, monkeypatch):
    from PyQt6.QtGui import QImage, QPainter
    from tvhplayer import ui_theme

    monkeypatch.setattr(ui_theme, '_organic', True)
    for dark in (False, True):
        monkeypatch.setattr(ui_theme, 'colors', ui_theme.compose(dark, organic=True))
        for scale in (1, 1.5, 2):
            image = QImage(round(120 * scale), round(40 * scale), QImage.Format.Format_ARGB32)
            image.setDevicePixelRatio(scale)
            image.fill(0)
            painter = QPainter(image)
            ui_theme._draw_frame('statusStrip', painter, QRect(0, 0, 120, 40))
            painter.end()
            # These pixels are outside the card's inner 13px corner, but
            # the old 7px footer painted them and interrupted the outline.
            for x in (3, 116):
                assert image.pixelColor(round(x * scale), round(37 * scale)).alpha() == 0
            assert image.pixelColor(round(60 * scale), round(37 * scale)).alpha() == 255


def test_menu_outline_follows_its_rounded_corners(qapp, monkeypatch):
    from PyQt6.QtGui import QColor, QImage
    from PyQt6.QtWidgets import QMenu, QProxyStyle
    from tvhplayer import ui_theme

    # QMenu clips its frame to a one pixel band along its square edge; a
    # rounded outline curves out of that band and vanished at the corners.
    style = ui_theme.ThemeStyle('Fusion')
    for organic in (False, True):
        monkeypatch.setattr(ui_theme, '_active', True)
        monkeypatch.setattr(ui_theme, '_organic', organic)
        monkeypatch.setattr(ui_theme, 'colors', ui_theme.compose(True, organic=organic))
        menu = QMenu()
        menu.setStyle(style)
        menu.addAction('Open')
        menu.addAction('Quit')
        menu.adjustSize()
        image = QImage(menu.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(0, 255, 0))
        menu.render(image)
        fill = ui_theme.color('popover')
        w, h = image.width(), image.height()
        for x, y, dx, dy in ((0, 0, 1, 1), (w - 1, h - 1, -1, -1)):
            diagonal = [image.pixelColor(x + dx * i, y + dy * i) for i in range(1, 8)]
            # Some pixel where the curve crosses the diagonal shows the
            # lighter outline, not just the fill blended into what is behind.
            assert any(c.green() < 200 and c.lightness() > fill.lightness() + 12 for c in diagonal)


def test_closed_windows_are_not_freed_while_the_style_changes():
    """Qt goes through a list of all widgets then: one freed by Python meanwhile crashed the app.

    In a process of its own, because it is the process that ends.
    """
    import subprocess
    import sys

    code = '''
import gc
from PyQt6.QtWidgets import QApplication, QLabel, QWidget
from tvhplayer import ui_theme
app = QApplication([])
gc.disable()
for _ in range(400):
    window = QWidget()
    window.myself = window
    for _ in range(5):
        QLabel("x", window)
del window
gc.set_threshold(1, 1, 1)
gc.enable()
for theme in ("Organic", "TVHplayer", "Fusion"):
    ui_theme.apply(app, theme)
assert gc.isenabled()
print("done")
'''
    environment = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen'}
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60, env=environment,
                            cwd=Path(__file__).resolve().parent.parent)
    assert (result.returncode, result.stdout.strip()) == (0, 'done'), result.stderr[-600:]


def test_check_boxes_and_radio_buttons_are_the_themes_own(qapp, monkeypatch):
    """The TVHplayer theme left them to Fusion (#107)."""
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QCheckBox, QStyleOptionButton
    from tvhplayer import ui_theme as theme

    monkeypatch.setattr(theme, '_active', True)
    monkeypatch.setattr(theme, '_organic', False)
    style, box = theme.ThemeStyle('Fusion'), QCheckBox()
    side = style.pixelMetric(theme.PM.PM_IndicatorWidth)
    assert side == style.pixelMetric(theme.PM.PM_ExclusiveIndicatorHeight) == 16

    def drawn(element, state):
        option = QStyleOptionButton()
        option.rect = QRect(0, 0, side, side)
        option.state = state
        image = QImage(side, side, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        style.drawPrimitive(element, option, painter, box)
        painter.end()
        return image

    enabled, on = theme.State.State_Enabled, theme.State.State_On
    for dark in (False, True):
        monkeypatch.setattr(theme, 'colors', theme.compose(dark))
        for element in (theme.PE.PE_IndicatorCheckBox, theme.PE.PE_IndicatorRadioButton):
            checked = drawn(element, enabled | on)
            assert checked.pixelColor(8, 1).name() == theme.colors['accent']
            assert checked.pixelColor(0, 0).alpha() < 128
            empty = drawn(element, enabled | theme.State.State_Off)
            assert empty.pixelColor(8, 8).name() == theme.colors['base']
            looks = [checked, empty, drawn(element, on), drawn(element, theme.State.State_Off),
                     drawn(element, enabled | on | theme.State.State_MouseOver),
                     drawn(element, enabled | theme.State.State_MouseOver)]
            assert all(a != b for i, a in enumerate(looks) for b in looks[:i])
        assert drawn(theme.PE.PE_IndicatorCheckBox, enabled | theme.State.State_NoChange) != \
            drawn(theme.PE.PE_IndicatorCheckBox, enabled | on)


def test_the_busy_bar_moves_by_less_than_a_pixel_and_rests_when_hidden(qapp, monkeypatch):
    """It went on by whole pixels, some 30 times a second (#107)."""
    from PyQt6.QtWidgets import QProgressBar
    from tvhplayer import ui_theme as theme

    monkeypatch.setattr(theme, '_active', True)
    monkeypatch.setattr(theme, '_organic', False)
    monkeypatch.setattr(theme, 'colors', theme.compose(False))
    now = [100.0]
    monkeypatch.setattr(theme.time, 'monotonic', lambda: now[0])
    style, bar = theme.ThemeStyle('Fusion'), QProgressBar()
    bar.setStyle(style)
    bar.setTextVisible(False)
    bar.setRange(0, 0)
    bar.resize(200, 4)
    bar.show()
    pictures = []
    # 160 pixels a second: a third of a pixel each time.
    for step in range(4):
        now[0] = 100.6 + step / 480
        pictures.append(bar.grab().toImage())
    assert all(a != b for a, b in zip(pictures, pictures[1:]))
    assert style._busy_timer.isActive() and style._busy_timer.interval() <= 17
    bar.hide()
    style._step_busy()
    assert not style._busy_timer.isActive() and not style._busy
    bar.close()
