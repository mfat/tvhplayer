"""The player in a window of its own, beside the channels."""

from PyQt6.QtCore import QByteArray, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

try:
    from .window_frame import RESTORED_PROPERTY, TitleBar
except ImportError:
    from window_frame import RESTORED_PROPERTY, TitleBar

FIRST_SIZE = QSize(640, 448)
SMALLEST = QSize(480, 330)


def places_windows(platform=None):
    """Whether an app can put its windows somewhere and keep them on top. On Wayland the desktop does."""
    return not (platform or QGuiApplication.platformName()).startswith('wayland')


class DetachedPlayer(QMainWindow):
    """Holds the picture and its bar, given by the main window and taken back before this closes.

    It gets its title bar as the app's other windows do, and is moved and
    resized by the desktop. Keys do what they do in the main window.
    """

    put_back = pyqtSignal()

    def __init__(self, host, config):
        # Without a parent: one with a parent always lies over it, and goes with it when it is minimized.
        super().__init__()
        self._host, self._config = host, config
        self.setAccessibleName("Player")
        self.setMinimumSize(SMALLEST)
        self.holder = QWidget()
        self.holder.setObjectName('detachedPlayer')
        self.holder.setStyleSheet('#detachedPlayer { background: #000000; }')
        self._layout = QVBoxLayout(self.holder)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.setCentralWidget(self.holder)
        self.on_top = False
        self._margins = None
        self._restore()

    def hold(self, picture, bar):
        self._layout.addWidget(picture, 1)
        self._layout.addWidget(bar)
        picture.show()
        bar.show()

    def hold_bar(self, bar):
        self._layout.addWidget(bar)
        bar.show()

    # Where it was

    def _restore(self):
        place, size = self._config.get('detached_place'), self._config.get('detached_size')
        if places_windows() and place:
            if self.restoreGeometry(QByteArray.fromBase64(place.encode('ascii'))):
                self.setProperty(RESTORED_PROPERTY, True)
                return
        if size:
            # The frame that the app draws is in the size that was kept.
            self.setProperty(RESTORED_PROPERTY, True)
            self.resize(*size)
        else:
            self.resize(FIRST_SIZE)

    def keep_place(self):
        """Its size for the next time, and its place where the desktop leaves that to the app."""
        if self.isFullScreen() or not self.isVisible():
            return
        if not self.isMaximized():
            self._config['detached_size'] = [self.width(), self.height()]
        self._config['detached_place'] = bytes(self.saveGeometry().toBase64()).decode('ascii') if places_windows() else ''
        self._config['detached_on_top'] = self.on_top

    def keep_on_top(self, on):
        """The window is told, not made again: that would hide it for a moment."""
        self.on_top = on = bool(on) and places_windows()
        flags = self.windowFlags()
        flags = flags | Qt.WindowType.WindowStaysOnTopHint if on else flags & ~Qt.WindowType.WindowStaysOnTopHint
        self.overrideWindowFlags(flags)
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlags(flags)

    # Fullscreen

    def fill_screen(self, on):
        bar = self.findChild(TitleBar)
        if on:
            self.keep_place()
            self._margins = self.contentsMargins()
            if bar is not None:
                bar.hide()
            self.setContentsMargins(0, 0, 0, 0)
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
            return
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowFullScreen)
        if self._margins is not None:
            self.setContentsMargins(self._margins)
        if bar is not None:
            bar.show()

    # What the window gets

    def keyPressEvent(self, event):
        self._host.keyPressEvent(event)

    def closeEvent(self, event):
        # Closing it puts the player back, which goes on playing. The main window lets it go.
        event.ignore()
        self.put_back.emit()
