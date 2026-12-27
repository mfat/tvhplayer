"""The dark bar under the picture: Play/Stop, channel switching, timeshift, Record, volume and fullscreen.

In fullscreen the same bar floats over the bottom of the picture as a
child overlay on the OpenGL video widget.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from PyQt6.QtCore import QByteArray, QEvent, QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

try:
    from . import ui_theme
    from .a11y import button_stylesheet, describe, keys_text, prefers_high_contrast, with_keys
    from .squeeze import SqueezeRow
except ImportError:
    import ui_theme
    from a11y import button_stylesheet, describe, keys_text, prefers_high_contrast, with_keys
    from squeeze import SqueezeRow

BAR_BACKGROUND = '#141414'
FLOATING_BACKGROUND = QColor(20, 20, 20, 224)
BUTTON_LIGHT = '#f2f2f2'
PILL_DARK = '#262626'
PILL_DARK_HOVER = '#333333'
RECORD_RED = '#e5484d'
ICON_LIGHT = '#d9d9d9'
CAST_ACTIVE = '#5b9cf8'
MENU_BACKGROUND = '#1f1f1f'

CHEVRON_SVG = (
    '<svg viewBox="0 0 10 10"><path d="M2 3.5 L5 6.5 L8 3.5" stroke="{c}" stroke-width="1.4" '
    'fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>'
)
DOT_SVG = '<svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="6" fill="{c}"/></svg>'
SQUARE_SVG = '<svg viewBox="0 0 10 10"><rect width="10" height="10" rx="1" fill="{c}"/></svg>'
# Menu icons share one square so the dot, the square and the arrow line up.
MENU_DOT_SVG = '<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="5" fill="{c}"/></svg>'
MENU_SQUARE_SVG = '<svg viewBox="0 0 18 18"><rect x="4" y="4" width="10" height="10" rx="1" fill="{c}"/></svg>'

# How long the fullscreen bar stays after the pointer last moved.
FLOATING_HIDE_MS = 3000


def svg_icon(markup, color, size):
    """Draw an SVG at twice its size so it stays sharp on high-density screens."""
    data = markup.replace('{c}', color)
    if 'xmlns' not in data:
        data = data.replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    # Qt renders an SVG at its own width and height; a 16px icon scaled up would blur.
    data = re.sub(r'<svg\b[^>]*>', lambda tag: re.sub(r'\s(width|height)="[^"]*"', '', tag.group(0)),
                  data, count=1)
    data = data.replace('<svg ', f'<svg width="{size * 2}" height="{size * 2}" ', 1)
    pixmap = QPixmap()
    pixmap.loadFromData(QByteArray(data.encode()), 'SVG')
    if pixmap.isNull():
        return QIcon()
    pixmap = pixmap.scaled(
        size * 2, size * 2,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def file_icon(path, color, size, pad=0, recolor=''):
    """Draw an icon file in ``color``, which takes the place of its currentColor.

    ``pad`` widens the viewBox by that many units on each side, so the
    picture sits smaller in its square. ``recolor`` is a color of the picture
    itself that ``color`` replaces too.
    """
    try:
        markup = Path(path).read_text(encoding='utf-8')
    except OSError:
        return QIcon()
    if pad:
        def padded(match):
            x, y, w, h = (float(n) for n in match.group(1).split())
            return f'viewBox="{x - pad} {y - pad} {w + 2 * pad} {h + 2 * pad}"'
        markup = re.sub(r'viewBox="([^"]+)"', padded, markup, count=1)
    if recolor:
        markup = markup.replace(recolor, color)
    return svg_icon(markup.replace('currentColor', '{c}'), color, size)


class IconToolButton(QToolButton):
    """A tool button that draws an icon file in its text color, again when the palette changes."""

    def __init__(self, path, size, parent=None):
        super().__init__(parent)
        self._path = path
        self.setIconSize(QSize(size, size))
        self._paint_icon()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._paint_icon()

    def _paint_icon(self):
        size = self.iconSize().width()
        icon = file_icon(self._path, self.palette().color(QPalette.ColorRole.ButtonText).name(), size)
        if self.property('filledWhenOn'):
            ink = self._ink_when_on()
            on = file_icon(self._path, ink.name(), size).pixmap(QSize(size, size))
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
                icon.addPixmap(on, mode, QIcon.State.On)
        self.setIcon(icon)

    def _ink_when_on(self):
        """What can be read on the button's color while it is checked."""
        if ui_theme.is_organic():
            return ui_theme.color('ink')
        return (ui_theme.color('selected_ink') if ui_theme.is_active()
                else self.palette().color(QPalette.ColorRole.HighlightedText))

    def fill_when_on(self):
        """Filled, much as a selected row for as long as it is checked."""
        self.setProperty('filledWhenOn', True)
        self._paint_icon()


def _icon_label(markup, color, size):
    label = QLabel()
    label.setPixmap(svg_icon(markup, color, size).pixmap(QSize(size, size)))
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    label.setStyleSheet("background: transparent;")
    return label


class SeekSlider(QSlider):
    """A click on the groove moves the handle there, as on a video seek bar."""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            self.setValue(QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(event.position().x()), max(self.width(), 1)))
        super().mousePressEvent(event)


class SeekLine(SeekSlider):
    """Where the picture is in a program or a recording, and in grey how much of it can be gone to."""

    HANDLE = 12

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._ready = 0, 0
        self.setMinimumHeight(16)

    def show_ready(self, start, end):
        if (start, end) != self._ready:
            self._ready = start, end
            self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        room, middle, size = self.width() - self.HANDLE, self.height() / 2, max(self.maximum(), 1)
        at = lambda value: self.HANDLE / 2 + room * min(max(value, 0), size) / size
        value = self.sliderPosition()
        for start, end, color in ((0, size, '#3d4144'), (*self._ready, '#6b7074'), (self._ready[0], value, '#3584e4')):
            if end > start:
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(QRectF(at(start), middle - 2, at(end) - at(start), 4), 2, 2)
        if self.hasFocus():
            painter.setBrush(self.palette().highlight())
            painter.drawEllipse(QRectF(at(value) - 8, middle - 8, 16, 16))
        painter.setPen(QPen(QColor('#3584e4'), 2))
        painter.setBrush(QColor(BUTTON_LIGHT))
        painter.drawEllipse(QRectF(at(value) - 5.5, middle - 5.5, 11, 11))


def _slider_stylesheet():
    return (
        "QSlider { background: transparent; min-height: 16px; }"
        "QSlider::groove:horizontal { height: 3px; border-radius: 1px; background: #3a3a3a; }"
        f"QSlider::sub-page:horizontal {{ height: 3px; border-radius: 1px; background: {BUTTON_LIGHT}; }}"
        f"QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -5px 0; "
        f"border-radius: 6px; background: {BUTTON_LIGHT}; }}"
        "QSlider::handle:horizontal:focus { border: 2px solid palette(highlight); "
        "width: 10px; height: 10px; margin: -6px 0; border-radius: 7px; }"
    )


def _menu_stylesheet():
    if prefers_high_contrast():
        return ""
    return (
        f"QMenu {{ background: {MENU_BACKGROUND}; color: #ededed; border: 1px solid #333333; "
        "border-radius: 8px; padding: 5px; }"
        "QMenu::item { padding: 8px 12px 8px 8px; border-radius: 5px; }"
        "QMenu::item:selected { background: #2e2e2e; }"
        "QMenu::item:disabled { color: #7a7a7a; }"
        "QMenu::separator { height: 1px; background: #333333; margin: 4px 6px; }"
        "QMenu::icon { padding-left: 6px; }"
        "QLabel { color: #ededed; background: transparent; }"
    )


class PlayerBar(SqueezeRow):
    """Controls joined to the bottom of the picture.

    The window connects the buttons and reports state back through
    set_playing(), set_timeshift(), set_recording(), set_muted() and set_fullscreen().
    """

    # Seconds behind live, chosen on the seek bar.
    seek_requested = pyqtSignal(int)
    # Seconds from the start of a recording, chosen there.
    position_requested = pyqtSignal(int)
    speed_chosen = pyqtSignal(float)
    SPEEDS = (0.5, 1.0, 1.5, 2.0)
    # What the seek bar shows of a channel without a program on now.
    UNKNOWN_SPAN = 1800

    def __init__(self, icons_dir, parent=None):
        super().__init__(parent)
        self._icons_dir = Path(icons_dir)
        self.setObjectName("player_bar")
        self.setAccessibleName("Player controls")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._contrast = prefers_high_contrast()
        self._playing = False
        self._server = False
        self._local = False
        self._floating = False
        # Whether there is a channel to go back to from a recording.
        self.knows_live = False
        # Visibility the bar's state asks for, and the controls hidden for want of room.
        self._wanted = {}
        self._dropped = set()
        self._live_width = None
        self._record_short = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(4)

        # The program on now from start to end, or a recording; a click or drag seeks.
        self.seek_slider = SeekLine()
        self.seek_slider.setTracking(False)
        self.seek_slider.setSingleStep(10)
        self.seek_slider.setPageStep(60)
        describe(self.seek_slider, "Position", "Where the picture is. The arrow keys move it.")
        self._seek_updating = False
        self.seek_slider.valueChanged.connect(self._seek_moved)

        # Sound at the left, playing in the middle, and the rest at the right.
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        root.addLayout(layout)
        left, middle, right = (QHBoxLayout() for _ in range(3))
        for part in (left, middle, right):
            part.setSpacing(4)
        layout.addLayout(left, 1)
        layout.addLayout(middle)
        layout.addLayout(right, 1)
        self._parts = left, middle, right
        self._fullscreen_only = []

        self.prev_btn = self._channel_button('skip_previous.svg', "Previous channel", "Ctrl+PgUp")
        self.back_btn = self._icon_button('replay_10.svg')
        describe(self.back_btn, "Back 10 seconds", "Goes back 10 seconds.")
        self.back_btn.setToolTip("Back 10 seconds")
        self.play_btn = QPushButton()
        self.play_btn.setFixedSize(42, 42)
        self.play_btn.setIconSize(QSize(28, 28))
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setStyleSheet(button_stylesheet(
            "background: #ffffff; border: none; border-radius: 21px; }"
            " QPushButton:hover { background: #dfe2e4;",
            radius=21,
        ))
        self.forward_btn = self._icon_button('forward_10.svg')
        self.next_btn = self._channel_button('skip_next.svg', "Next channel", "Ctrl+PgDown")
        for control in (self.prev_btn, self.back_btn, self.play_btn, self.forward_btn, self.next_btn):
            middle.addWidget(control)

        # Under them the time line, while something plays on this computer.
        line = QHBoxLayout()
        line.setContentsMargins(2, 0, 2, 0)
        line.setSpacing(10)
        self.start_label, self.end_label = QLabel(), QLabel()
        for label in (self.start_label, self.end_label):
            label.setStyleSheet("" if self._contrast else "color: #a9adb1; background: transparent; font-size: 12px;")
        self.live_btn = QPushButton("LIVE")
        self.live_btn.setToolTip("Go to live")
        self.live_btn.setFixedHeight(26)
        self.live_btn.setIconSize(QSize(8, 8))
        self.live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: 1px solid #3d4144; border-radius: 4px; padding: 0 8px; "
            "color: #ededed; font-size: 12px; font-weight: 600; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=4,
        ))
        line.addWidget(self.start_label)
        line.addWidget(self.seek_slider, 1)
        line.addWidget(self.end_label)
        line.addWidget(self.live_btn)
        # In its place while a recording plays.
        self.back_live_btn = QPushButton("Back to Live TV")
        self.back_live_btn.setFixedHeight(26)
        self.back_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_live_btn.setStyleSheet(self.live_btn.styleSheet())
        self.back_live_btn.setToolTip("Plays the channel you watched last")
        describe(self.back_live_btn, "Back to Live TV", "Plays the channel you watched last.")
        self.back_live_btn.hide()
        line.addWidget(self.back_live_btn)
        root.addLayout(line)
        self._timeshift_controls = (self.seek_slider, self.start_label, self.end_label, self.back_btn, self.forward_btn)
        self._paused = None
        self._behind = None
        self._program = None
        # What the line begins at, as a time of day, and how much of it is buffered.
        self._line_start = 0.0
        self._line_now = 0.0
        self._available_span = 0
        self._recorded = None
        self._forward_seconds = None

        self.speed_btn = QPushButton("1×")
        self.speed_btn.setFixedHeight(28)
        self.speed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speed_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: 1px solid #3d4144; border-radius: 4px; padding: 0 10px; color: #ededed; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=4,
        ))
        self.speed_menu = QMenu(self)
        self.speed_menu.setAccessibleName("Speed")
        self.speed_menu.setStyleSheet(_menu_stylesheet())
        for speed in self.SPEEDS:
            self.speed_menu.addAction(f"{speed:g}×").triggered.connect(
                lambda _checked, speed=speed: (self.show_speed(speed), self.speed_chosen.emit(speed)))
        self.speed_btn.clicked.connect(lambda: self.popup_above(self.speed_menu, self.speed_btn))
        self.show_speed(1.0)

        # Shown while nothing records: a dark pill that opens the Record menu.
        self.record_btn = QPushButton()
        self.record_btn.setFixedHeight(36)
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        # Tab focus only, so a mouse click doesn't leave the focus ring behind.
        self.record_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.record_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 18px; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=18,
        ))
        inner = QHBoxLayout(self.record_btn)
        inner.setContentsMargins(12, 0, 10, 0)
        inner.setSpacing(8)
        inner.addWidget(_icon_label(DOT_SVG, RECORD_RED, 12))
        self._record_text = QLabel("Record")
        self._record_text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if not self._contrast:
            self._record_text.setStyleSheet(
                "color: #ededed; background: transparent; font-weight: 500;"
            )
        inner.addWidget(self._record_text)
        self._record_chevron = _icon_label(CHEVRON_SVG, '#c8c8c8', 10)
        inner.addWidget(self._record_chevron)
        self.record_btn.setMinimumWidth(inner.sizeHint().width())
        right.addStretch(1)
        right.addWidget(self.speed_btn)
        right.addWidget(self.record_btn)
        # The built-in server saves on this computer: one kind of recording, no menu.
        self._single = None
        # Whether the one kind of recording is this app's own.
        self._single_local = False

        # Shown while recording: a red pill. Stop on the left, the Record menu on the right.
        self.recording_group = QFrame()
        self.recording_group.setObjectName("recording_group")
        self.recording_group.setFixedHeight(36)
        self.recording_group.setAccessibleName("Recording")
        if not self._contrast:
            self.recording_group.setStyleSheet(
                f"#recording_group {{ background: {RECORD_RED}; border-radius: 18px; }}"
            )
        group_layout = QHBoxLayout(self.recording_group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(0)
        self.stop_record_btn = QPushButton(" Stop recording")
        self.stop_record_btn.setFixedHeight(36)
        self.stop_record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_record_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.stop_record_btn.setIcon(svg_icon(SQUARE_SVG, '#ffffff', 10))
        self.stop_record_btn.setIconSize(QSize(10, 10))
        self.stop_record_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; color: #ffffff; font-weight: 600; "
            "padding: 0 12px; border-top-left-radius: 18px; border-bottom-left-radius: 18px; }"
            " QPushButton:hover { background: rgba(255,255,255,36);",
            radius=18,
        ))
        group_layout.addWidget(self.stop_record_btn)
        divider = QFrame()
        divider.setFixedWidth(1)
        if not self._contrast:
            divider.setStyleSheet("background: rgba(255,255,255,102); margin: 9px 0;")
        group_layout.addWidget(divider)
        self.record_more_btn = QPushButton()
        self.record_more_btn.setFixedSize(30, 36)
        self.record_more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_more_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.record_more_btn.setIcon(svg_icon(CHEVRON_SVG, '#ffffff', 10))
        self.record_more_btn.setIconSize(QSize(10, 10))
        self.record_more_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; padding-right: 2px; "
            "border-top-right-radius: 18px; border-bottom-right-radius: 18px; }"
            " QPushButton:hover { background: rgba(255,255,255,36);",
            radius=18,
        ))
        describe(
            self.record_more_btn,
            "Start another recording",
            "Open the record menu to start the other kind of recording.",
        )
        self.record_more_btn.setToolTip("Start another recording")
        group_layout.addWidget(self.record_more_btn)
        self.recording_group.hide()
        right.addWidget(self.recording_group)
        self.tracks_btn = self._icon_button('tracks.svg')
        describe(self.tracks_btn, "Quality, audio and subtitles",
                 "Choose video quality when available, the sound track and subtitles.")
        self.tracks_btn.setToolTip(self.tracks_btn.accessibleName())
        right.addWidget(self.tracks_btn)

        # The save icon is as wide as the menu's dot and square.
        local_icon = file_icon(
            Path(icons_dir) / 'download.svg', '#ededed' if not self._contrast else '#000000', 18
        )
        self.record_menu = QMenu(self)
        self.record_menu.setAccessibleName("Record")
        self.record_menu.setStyleSheet(_menu_stylesheet())
        self.record_server_action = self.record_menu.addAction(
            svg_icon(MENU_DOT_SVG, RECORD_RED, 18), with_keys("Record on server…", "Ctrl+R")
        )
        self.record_local_action = self.record_menu.addAction(
            local_icon,
            with_keys("Record on this computer", "Ctrl+Shift+R"),
        )

        self.stop_menu = QMenu(self)
        self.stop_menu.setAccessibleName("Stop which recording?")
        self.stop_menu.setStyleSheet(_menu_stylesheet())
        heading = QWidget()
        heading_layout = QVBoxLayout(heading)
        heading_layout.setContentsMargins(10, 6, 10, 6)
        heading_layout.setSpacing(2)
        title = QLabel("Stop which recording?")
        title.setStyleSheet("" if self._contrast else "color: #ededed; font-weight: 600;")
        self._stop_detail = QLabel("")
        self._stop_detail.setWordWrap(True)
        self._stop_detail.setFixedWidth(280)
        self._stop_detail.setStyleSheet("" if self._contrast else "color: #9a9a9a;")
        heading_layout.addWidget(title)
        heading_layout.addWidget(self._stop_detail)
        heading_action = QWidgetAction(self.stop_menu)
        heading_action.setDefaultWidget(heading)
        heading_action.setEnabled(False)
        self.stop_menu.addAction(heading_action)
        self.stop_server_action = self.stop_menu.addAction(
            svg_icon(MENU_DOT_SVG, RECORD_RED, 18), with_keys("Stop server recording", "Ctrl+E")
        )
        self.stop_local_action = self.stop_menu.addAction(
            local_icon,
            with_keys("Stop local recording", "Ctrl+Shift+E"),
        )
        self.stop_both_action = self.stop_menu.addAction(
            svg_icon(MENU_SQUARE_SVG, '#ff6b6f', 18), "Stop both"
        )
        self.stop_menu.addSeparator()
        self.stop_menu.addAction("Cancel\tEsc")

        self.record_btn.clicked.connect(self._record_clicked)
        self.set_single_record(False)
        self.record_more_btn.clicked.connect(
            lambda: self.popup_above(self.record_menu, self.recording_group)
        )

        self._cast_lit = False
        self._cast_blink = QTimer(self)
        self._cast_blink.setInterval(600)
        self._cast_blink.timeout.connect(self._blink_cast)
        self.cast_btn = QPushButton()
        self.cast_btn.setFixedSize(32, 32)
        self.cast_btn.setIconSize(QSize(24, 24))
        self.cast_btn.setCheckable(True)
        self.cast_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cast_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:checked { background: rgba(91,156,248,40); }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=6,
        ))
        right.addWidget(self.cast_btn)

        self.mute_btn = QPushButton()
        self.mute_btn.setFixedSize(32, 32)
        self.mute_btn.setIconSize(QSize(24, 24))
        self.mute_btn.setCheckable(True)
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=6,
        ))
        left.addWidget(self.mute_btn)

        self.volume_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(50)
        self.volume_slider.setFixedWidth(84)
        self.volume_slider.setSingleStep(1)
        self.volume_slider.setPageStep(10)
        if not self._contrast:
            self.volume_slider.setStyleSheet(_slider_stylesheet())
        left.addWidget(self.volume_slider)
        left.addStretch(1)
        self._muted = False
        self.volume_slider.valueChanged.connect(self._update_speaker)

        self.fullscreen_btn = QPushButton()
        self.fullscreen_btn.setFixedSize(32, 32)
        self.fullscreen_btn.setIconSize(QSize(24, 24))
        self.fullscreen_btn.setCheckable(True)
        self.fullscreen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fullscreen_btn.setStyleSheet(self.mute_btn.styleSheet())
        self.detach_btn = self._icon_button('detach.svg')
        self.pin_btn = self._icon_button('keep_on_top.svg')
        self.pin_btn.setCheckable(True)
        self.pin_btn.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:checked { background: #b5d1f4; }"
            " QPushButton:hover { background: rgba(255,255,255,20);", radius=6))
        describe(self.pin_btn, "Keep on top", "Keeps the player over other windows.")
        self.pin_btn.setToolTip("Keep on top")
        self.pin_btn.toggled.connect(lambda on: self.pin_btn.setIcon(
            file_icon(self._icons_dir / 'keep_on_top.svg', '#15396b' if on else self._icon_color(), 24)))
        right.addWidget(self.pin_btn)
        right.addWidget(self.detach_btn)
        right.addWidget(self.fullscreen_btn)
        self._detached, self._can_pin = False, False
        self.show_detached(False)

        for control in (self.pin_btn, self.detach_btn, self.play_btn, self.prev_btn, self.next_btn, self.seek_slider, self.back_btn,
                        self.forward_btn, self.live_btn, self.back_live_btn, self.speed_btn, self.tracks_btn, self.cast_btn, self.mute_btn, self.volume_slider, self.fullscreen_btn):
            control.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        # Taken in this order as the bar gets narrower.
        self.set_steps((
            lambda on: self._drop((self.volume_slider,), on),
            lambda on: self._drop((self.prev_btn, self.next_btn), on),
            lambda on: self._drop((self.back_btn, self.forward_btn), on),
            self._record_compact,
        ))

        self.set_playing(False)
        self.set_timeshift(None)
        self.set_casting(False)
        self.set_muted(False)
        self.set_fullscreen(False)
        self._apply_background()

    def _want(self, widget, visible):
        """Show or hide a control for the bar's state; a narrow bar may still keep it hidden."""
        visible = bool(visible)
        if self._wanted.get(widget) == visible:
            return
        self._wanted[widget] = visible
        widget.setVisible(visible and widget not in self._dropped)
        self.refit()

    def _drop(self, widgets, on):
        for widget in widgets:
            if on:
                self._dropped.add(widget)
            else:
                self._dropped.discard(widget)
            widget.setVisible(self._wanted.get(widget, True) and not on)

    def _record_compact(self, on):
        """Record and Stop recording as their icons alone."""
        self._record_short = bool(on)
        # Its name is in the tooltip and for screen readers.
        self._record_text.hide()
        inner = self.record_btn.layout()
        inner.invalidate()
        self.record_btn.setMinimumWidth(inner.sizeHint().width())
        self.stop_record_btn.setText("")
        self.recording_group.layout().invalidate()
        self.recording_group.updateGeometry()

    def _icon_color(self):
        return '#000000' if self._contrast else ICON_LIGHT

    def _icon_button(self, icon):
        button = QPushButton()
        button.setFixedSize(32, 32)
        button.setIconSize(QSize(24, 24))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=6,
        ))
        button.setIcon(file_icon(self._icons_dir / icon, self._icon_color(), 24))
        return button

    def _channel_button(self, icon, label, keys):
        button = self._icon_button(icon)
        button.setToolTip(keys_text(f"{label} ({keys})"))
        describe(button, label, keys_text(f"Play the {label.split()[0].lower()} channel in the list. Keyboard: {keys}."))
        return button

    def _apply_background(self):
        if self._contrast:
            return
        if self._floating:
            self.setStyleSheet("#player_bar { background: transparent; }")
        else:
            self.setStyleSheet(f"#player_bar {{ background: {BAR_BACKGROUND}; }}")

    def show_detached(self, detached, can_pin=False):
        """The button takes the player out of the window, or puts it back."""
        self._detached, self._can_pin = detached, can_pin
        words = "Put the player back" if detached else "Detach the player"
        self.detach_btn.setIcon(file_icon(self._icons_dir / ('attach.svg' if detached else 'detach.svg'), self._icon_color(), 24))
        describe(self.detach_btn, words, "The channel goes on playing.")
        self.detach_btn.setToolTip(words)
        self._sync_window_buttons()

    def _sync_window_buttons(self):
        # In fullscreen there is no window to take it out of.
        self._want(self.detach_btn, not self._floating)
        self._want(self.pin_btn, self._detached and self._can_pin and not self._floating)

    def add_fullscreen_title(self, title):
        """Beside the volume, only while the bar floats over the picture."""
        self._fullscreen_only.append(title)
        left = self._parts[0]
        # Nearly all of the room there: what is left of it only keeps the buttons in the middle.
        left.insertWidget(left.count() - 1, title, 50)
        title.hide()

    def add_fullscreen_button(self, button):
        self._fullscreen_only.append(button)
        button.setFixedHeight(32)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:hover { background: rgba(255,255,255,20);",
            radius=6,
        ))
        self._parts[2].insertWidget(1, button)
        button.hide()

    def set_floating(self, floating):
        for widget in self._fullscreen_only:
            widget.setVisible(bool(floating))
        self._floating = bool(floating)
        self._apply_background()
        self._sync_window_buttons()

    def popup_above(self, menu, anchor):
        """Open a menu just above a control, where it does not hide the bar."""
        hint = menu.sizeHint()
        menu.popup(anchor.mapToGlobal(QPoint(0, -hint.height() - 6)))

    def keep_above(self, menu, anchor):
        """Put an open menu that changed its height back just above its control."""
        menu.adjustSize()
        place = anchor.mapToGlobal(QPoint(0, -menu.height() - 6))
        menu.move(menu.x(), max(place.y(), menu.screen().availableGeometry().top()))

    def set_playing(self, playing):
        self._playing = bool(playing)
        channel = self._playing and self._recorded is None
        for control in (self.prev_btn, self.next_btn):
            self._want(control, channel)
        self._want(self.tracks_btn, self._playing)
        self._show_play()

    def can_pause(self):
        """Whether the button in the middle pauses. A channel that is starting, or plays on a TV, can only be stopped."""
        return self._playing and self._paused is not None

    def _show_play(self):
        if self.can_pause():
            words = (("Resume", "Go on from where it paused.") if self._paused else
                     ("Pause", "Pause it, to go on from the same place later."))
            icon = 'play_arrow.svg' if self._paused else 'pause.svg'
            tip = f"{words[0]} (Space)"
        elif self._playing:
            words, icon, tip = ("Stop", "Stop playback. Keyboard: P or Ctrl+."), 'stop_circle.svg', "Stop (P)"
        else:
            words = "Play", "Play the selected channel. Keyboard: P, or Enter on the channel list."
            icon, tip = 'play_arrow.svg', "Play (P)"
        if (words, icon) != getattr(self, '_play_shown', None):
            self._play_shown = words, icon
            self.play_btn.setIcon(file_icon(self._icons_dir / icon, '#151616' if not self._contrast else '#000000', 28))
            describe(self.play_btn, *words)
            self.play_btn.setToolTip(tip)

    def _show_line(self, visible):
        for control in self._timeshift_controls:
            self._want(control, visible)
        self._want(self.live_btn, visible and self._recorded is None)
        self._want(self.back_live_btn, visible and self._recorded is not None and self.knows_live)
        self._want(self.speed_btn, visible and self._recorded is not None)
        for control in (self.prev_btn, self.next_btn):
            self._want(control, self._playing and self._recorded is None)
        self._show_record()
        seconds = 30 if self._recorded is not None else 10
        if seconds != self._forward_seconds:
            self._forward_seconds = seconds
            self.forward_btn.setIcon(file_icon(self._icons_dir / f'forward_{seconds}.svg', self._icon_color(), 24))
            describe(self.forward_btn, f"Forward {seconds} seconds", f"Goes forward {seconds} seconds.")
            self.forward_btn.setToolTip(f"Forward {seconds} seconds")

    def _set_line(self, size, value, ready, start, end):
        if not self.seek_slider.isSliderDown():
            self._seek_updating = True
            self.seek_slider.setRange(0, max(int(size), 0))
            self.seek_slider.setValue(int(value))
            self._seek_updating = False
        self.seek_slider.show_ready(*ready)
        for label, text in ((self.start_label, start), (self.end_label, end)):
            if label.text() != text:
                label.setText(text)

    def _seek_moved(self, value):
        if self._seek_updating:
            return
        if self._recorded is not None:
            self.position_requested.emit(value)
            return
        # Only what is buffered can be gone to.
        first = self._line_now - self._available_span - self._line_start
        wanted = min(max(value, first), self._line_now - self._line_start)
        if int(wanted) != value:
            self._seek_updating = True
            self.seek_slider.setValue(int(wanted))
            self._seek_updating = False
        self.seek_requested.emit(int(round(self._line_now - self._line_start - wanted)))

    def set_program(self, span):
        """``(start, stop)`` of the program on now, which the line then shows, or None."""
        self._program = span

    def set_recorded(self, state):
        """The player's ``(paused, seconds, length)`` in a recording, or None when none plays."""
        if state is None:
            if self._recorded is not None:
                self._recorded = self._paused = None
                self._show_line(False)
                self._show_play()
            return
        changed = self._recorded is None
        self._recorded = state
        paused, at, length = state
        if changed:
            self._behind = None
            # Each recording begins at its own speed.
            self.show_speed(1.0)
            self._show_line(True)
        self._set_line(length, at, (0, length), _clock(int(at)), _clock(int(length)))
        self._paused = bool(paused)
        self._show_play()

    def show_speed(self, speed):
        self.speed_btn.setText(f"{speed:g}×")
        describe(self.speed_btn, f"Speed {speed:g}×", "Chooses how fast the recording plays.")
        self.speed_btn.setToolTip("Speed")

    def set_timeshift(self, state, now=None):
        """The player's ``(paused, behind, span)``, or None to hide the timeshift controls."""
        if self._recorded is not None:
            return
        self._show_line(state is not None)
        if state is None:
            self._paused = self._behind = None
            self._show_play()
            return
        paused, behind, span = state
        now = time.time() if now is None else now
        self._available_span = max(0, int(span))
        start, stop = self._program or (0, 0)
        if not start <= now < stop:
            start, stop = now - max(self.UNKNOWN_SPAN, self._available_span), now
        self._line_start, self._line_now = start, now
        clock = lambda when: time.strftime('%H:%M', time.localtime(when))
        self._set_line(stop - start, now - behind - start,
                       (max(now - self._available_span - start, 0), now - start), clock(start), clock(stop))
        self._paused = bool(paused)
        self._show_play()
        behind = int(behind)
        if behind == self._behind:
            return
        # The name changes only between live and behind, so screen readers are not told every second.
        if self._behind is None or (behind > 0) != (self._behind > 0):
            if behind > 0:
                describe(self.live_btn, "Go to live", "Shows how far behind live the picture is.")
                self.live_btn.setToolTip("Go to live")
            else:
                describe(self.live_btn, "Live", "The picture is live.")
                self.live_btn.setToolTip("Live")
            dot = svg_icon(DOT_SVG, '#8b8e92' if behind > 0 else '#e5484d', 8)
            # Live, there is nowhere to go and the button is off, but its dot is red.
            dot.addPixmap(dot.pixmap(QSize(8, 8)), QIcon.Mode.Disabled)
            self.live_btn.setIcon(dot)
        self._behind = behind
        self.live_btn.setText(f"−{_clock(behind)}" if behind > 0 else "LIVE")
        self.live_btn.setEnabled(behind > 0)
        if self.live_btn.sizeHint().width() != self._live_width:
            self._live_width = self.live_btn.sizeHint().width()
            self.refit()

    def _show_record(self):
        """Record belongs to a channel, so a recording that plays has neither button."""
        busy = self._server or self._local
        self._want(self.recording_group, busy and self._recorded is None)
        self._want(self.record_btn, not busy and self._recorded is None)

    def _record_clicked(self):
        if self._single:
            (self.record_local_action if self._single_local else self.record_server_action).trigger()
        else:
            self.popup_above(self.record_menu, self.record_btn)

    def set_single_record(self, single, local=False):
        """One Record button where there is one kind of recording: with a playlist, and with the built-in server.

        That server saves on this computer too, and its Record window offers recording from the timeshift position, so the
        menu of two kinds of recording and Start another recording go away.
        """
        single, local = bool(single), bool(single and local)
        if (single, local) == (self._single, self._single_local):
            return
        self._single, self._single_local = single, local
        self._record_chevron.setVisible(not single)
        self.record_more_btn.setVisible(not single)
        self._record_compact(self._record_short)
        self.refit()
        if single:
            keys = "Ctrl+Shift+R" if local else "Ctrl+R"
            describe(self.record_btn, "Record", f"Record the channel. Keyboard: {keys}.")
            self.record_btn.setToolTip(keys_text(f"Record ({keys})"))
        else:
            describe(
                self.record_btn,
                "Record",
                "Open the record menu: record on the server or on this computer. "
                "Keyboard: Ctrl+R records on the server, Ctrl+Shift+R on this computer.",
            )
            self.record_btn.setToolTip(keys_text("Record (Ctrl+R / Ctrl+Shift+R)"))

    def set_recording(self, server, local, channel_name='', local_here=None):
        """Swap Record for Stop recording while either kind runs.

        ``local_here`` says this channel records to this computer; another
        channel can still start one. It defaults to ``local``.
        """
        local_here = bool(local) if local_here is None else bool(local_here)
        self._server, self._local = bool(server), bool(local)
        self._show_record()
        both = self._server and self._local
        if both:
            self.stop_record_btn.setToolTip("Stop recording… (asks which)")
            describe(
                self.stop_record_btn,
                "Stop recording",
                "Recording on the server and on this computer. Asks which to stop.",
            )
        elif self._single:
            keys = "Ctrl+E" if self._server else "Ctrl+Shift+E"
            self.stop_record_btn.setToolTip(keys_text(f"Stop the recording ({keys})"))
            describe(self.stop_record_btn, "Stop recording", f"Stop the recording. Keyboard: {keys}.")
        elif self._server:
            self.stop_record_btn.setToolTip(keys_text("Stop the server recording (Ctrl+E)"))
            describe(self.stop_record_btn, "Stop recording", "Stop the recording on the server. Keyboard: Ctrl+E.")
        else:
            self.stop_record_btn.setToolTip(keys_text("Stop the recording on this computer (Ctrl+Shift+E)"))
            describe(
                self.stop_record_btn,
                "Stop recording",
                "Stop the recording on this computer. Keyboard: Ctrl+Shift+E.",
            )
        name = channel_name or 'This channel'
        if self._single:
            self._stop_detail.setText(f"{name} has two recordings: one live, one from where you were watching.")
            self.stop_server_action.setText(with_keys("Stop the live recording", "Ctrl+E"))
            self.stop_local_action.setText(with_keys("Stop the timeshift recording", "Ctrl+Shift+E"))
        else:
            self._stop_detail.setText(f"{name} is recording on the server and on this computer.")
            self.stop_server_action.setText(with_keys("Stop server recording", "Ctrl+E"))
            self.stop_local_action.setText(with_keys("Stop local recording", "Ctrl+Shift+E"))
        if self._server:
            self.record_server_action.setText("Record on server\tRecording")
        else:
            self.record_server_action.setText(with_keys("Record on server…", "Ctrl+R"))
        self.record_server_action.setEnabled(not self._server)
        if local_here:
            self.record_local_action.setText("Record on this computer\tRecording")
        else:
            self.record_local_action.setText(with_keys("Record on this computer", "Ctrl+Shift+R"))
        self.record_local_action.setEnabled(not local_here)

    def set_muted(self, muted):
        self._muted = bool(muted)
        self.mute_btn.setChecked(self._muted)
        self._update_speaker()

    def _update_speaker(self):
        volume = self.volume_slider.value()
        if self._muted:
            name = 'volume_off.svg'
        elif volume == 0:
            name = 'volume_mute.svg'
        elif volume < 50:
            name = 'volume_down.svg'
        else:
            name = 'volume_up.svg'
        self.mute_btn.setIcon(file_icon(self._icons_dir / name, self._icon_color(), 24))

    def set_casting(self, casting, name='', connecting=False):
        """Show whether channels play on a receiver, or that it is being connected to."""
        casting, connecting = bool(casting), bool(connecting)
        self.cast_btn.setChecked(casting)
        if not connecting:
            self._cast_blink.stop()
        elif not self._cast_blink.isActive():
            self._cast_lit = True
            self._cast_blink.start()
        self._draw_cast_icon(casting, connecting)
        if connecting:
            label = f'Connecting to {name}…'
            describe(self.cast_btn, label, 'Choose another Chromecast or stop connecting.')
        elif casting:
            label = f'Casting to {name}' if name else 'Casting'
            describe(self.cast_btn, label, 'Choose another Chromecast or stop casting.')
        else:
            label = 'Cast to a TV'
            describe(self.cast_btn, 'Cast', 'Play channels on a Chromecast or Cast-enabled television.')
        self.cast_btn.setToolTip(label)

    def _draw_cast_icon(self, casting, connecting):
        lit = casting or (connecting and self._cast_lit)
        color = CAST_ACTIVE if lit and not self._contrast else self._icon_color()
        # The shape changes too: color is not the only cue.
        name = 'cast_connected.svg' if lit else 'cast.svg'
        self.cast_btn.setIcon(file_icon(self._icons_dir / name, color, 24))

    def _blink_cast(self):
        self._cast_lit = not self._cast_lit
        self._draw_cast_icon(self.cast_btn.isChecked(), True)

    def set_fullscreen(self, fullscreen):
        self.fullscreen_btn.setChecked(bool(fullscreen))
        name = 'fullscreen_exit.svg' if fullscreen else 'fullscreen.svg'
        self.fullscreen_btn.setIcon(file_icon(self._icons_dir / name, self._icon_color(), 24))


def _clock(seconds):
    """1:05 or 1:02:05."""
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


class FloatingBar(QWidget):
    """Holds the player bar over the bottom of the picture in fullscreen.

    It appears when the pointer moves or a key is pressed, and fades out
    of the way after a few seconds unless the pointer rests on it.
    """

    MARGIN_X = 24
    # On a wide screen the ends of a longer line would be far from each other.
    WIDEST = 920
    MARGIN_BOTTOM = 28
    RADIUS = 14

    def __init__(self, window):
        # Child of the main window over the OpenGL video widget. A separate
        # Tool window cannot place itself on Wayland.
        super().__init__(window)
        # A child shows with its window; the bar waits for fullscreen.
        self.hide()
        self._window = window
        self._bar = None
        # Something else the bar opens, and stays for.
        self.also_open = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAccessibleName("Player controls")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_if_idle)

    @property
    def bar(self):
        return self._bar

    def move_to(self, window):
        """Over the picture of another window from now on."""
        self._window = window
        self.setParent(window)
        self.hide()

    def hold(self, bar):
        self._bar = bar
        bar.set_floating(True)
        self.layout().addWidget(bar)
        bar.show()

    def release(self):
        bar, self._bar = self._bar, None
        self._hide_timer.stop()
        self.hide()
        if bar is not None:
            self.layout().removeWidget(bar)
            bar.set_floating(False)
        return bar

    def place(self):
        frame = self._window.rect()
        height = self._bar.sizeHint().height() if self._bar is not None else 52
        width = min(self.WIDEST, max(frame.width() - 2 * self.MARGIN_X, 200))
        self.setGeometry(
            frame.x() + (frame.width() - width) // 2,
            frame.y() + frame.height() - self.MARGIN_BOTTOM - height,
            width,
            height,
        )

    def poke(self):
        """Show the bar and start the countdown to hiding it again."""
        if self._bar is None:
            return
        self.place()
        if not self.isVisible():
            self.show()
        self.raise_()
        self._hide_timer.start(FLOATING_HIDE_MS)

    def _hide_if_idle(self):
        if self._bar is None:
            return
        menus = (self._bar.record_menu, self._bar.stop_menu, self._bar.speed_menu)
        if self.also_open is not None:
            menus += (self.also_open,)
        if self.underMouse() or any(menu.isVisible() for menu in menus):
            self._hide_timer.start(FLOATING_HIDE_MS)
            return
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self.RADIUS, self.RADIUS)
        painter.fillPath(path, FLOATING_BACKGROUND)
        painter.end()


__all__ = ['PlayerBar', 'FloatingBar', 'file_icon', 'svg_icon']
