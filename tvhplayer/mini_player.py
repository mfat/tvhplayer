"""The picture in a corner of the guide, with the few controls it needs there."""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

try:
    from .a11y import button_stylesheet, describe
    from .player_bar import file_icon
    from .round_corners import RoundCorners
except ImportError:
    from a11y import button_stylesheet, describe
    from player_bar import file_icon
    from round_corners import RoundCorners

INK = '#ededed'


class MiniPlayer(QFrame):
    """Holds the player's picture while another view fills the window.

    The picture stays in the same window, so its graphics context, and with it
    what is playing, goes on without a break.
    """

    play_clicked = pyqtSignal()
    mute_clicked = pyqtSignal()
    open_clicked = pyqtSignal()
    detach_clicked = pyqtSignal()
    LEAST = 213, 120

    def __init__(self, icons_dir, parent=None):
        super().__init__(parent)
        self._icons_dir = icons_dir
        self.setObjectName('miniPlayer')
        self.setAccessibleName("Mini player")
        self.setStyleSheet('#miniPlayer { background: #000000; }')
        # As wide as its height makes it, down to where the buttons still fit.
        self.setMinimumSize(*self.LEAST)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Expanding)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        strip = QFrame()
        strip.setObjectName('miniStrip')
        strip.setStyleSheet('#miniStrip { background: #151616; }')
        strip.setFixedHeight(36)
        row = QHBoxLayout(strip)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(4)
        self.play_btn = self._button(self.play_clicked)
        self.mute_btn = self._button(self.mute_clicked)
        self.open_btn = self._button(self.open_clicked)
        self._show(self.open_btn, 'open_in_main.svg', "Back to the full player")
        self.detach_btn = self._button(self.detach_clicked)
        self._show(self.detach_btn, 'detach.svg', "Detach the player")
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setStyleSheet(f'color: {INK}; font-size: 12px; background: transparent;')
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.play_btn)
        row.addWidget(self.mute_btn)
        row.addWidget(self.name, 1)
        row.addWidget(self.detach_btn)
        row.addWidget(self.open_btn)
        self._layout.addWidget(strip)
        self._strip = strip
        self._round = None
        self.picture = None
        self._shown = None
        self.set_playing(False)
        self.set_muted(False)

    def sizeHint(self):
        height = max(self.LEAST[1], self.height())
        return QSize(round(height * 16 / 9), self.LEAST[1])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().height() != event.oldSize().height():
            self.updateGeometry()

    def _button(self, signal):
        button = QPushButton()
        button.setFixedSize(32, 32)
        button.setIconSize(QSize(22, 22))
        button.setStyleSheet(button_stylesheet(
            "background: transparent; border: none; border-radius: 6px; }"
            " QPushButton:hover { background: rgba(255,255,255,20);", radius=6))
        button.clicked.connect(lambda _checked: signal.emit())
        return button

    def _show(self, button, icon, words):
        button.setIcon(file_icon(self._icons_dir / icon, INK, 22))
        describe(button, words)
        button.setToolTip(words)

    def hold(self, picture):
        self.picture = picture
        picture.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._layout.insertWidget(0, picture, 1)
        picture.show()
        if self._round is None:
            self._round = RoundCorners(self, (picture, self._strip), lambda: self.parentWidget().palette().color(QPalette.ColorRole.Base))
        self._round.place()

    def set_playing(self, playing, can_pause=False, paused=False):
        if playing and can_pause:
            shown = ('play_arrow.svg', "Resume") if paused else ('pause.svg', "Pause")
        else:
            shown = ('stop_circle.svg', "Stop") if playing else ('play_arrow.svg', "Play")
        if shown != self._shown:
            self._shown = shown
            self._show(self.play_btn, *shown)

    def set_name(self, name):
        if self.name.text() != name:
            self.name.setText(name)
            self.name.setToolTip(name)

    def set_muted(self, muted):
        self._show(self.mute_btn, 'volume_off.svg' if muted else 'volume_up.svg', "Unmute" if muted else "Mute")
