"""What Add TV Source and the pages of TV Sources are built from."""

from __future__ import annotations
import re
import threading
from pathlib import Path
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea, QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)

try:
    from .core.errors import TvhAuthError, TvhConnectionError
    from .core.tvheadend import TvhAdmin
    from .core.models import AERIAL, CABLE, SATELLITE
    from .player_bar import file_icon
    from .ui_theme import color as theme_color, is_active as theme_is_active, is_organic
except ImportError:
    from core.errors import TvhAuthError, TvhConnectionError
    from core.tvheadend import TvhAdmin
    from core.models import AERIAL, CABLE, SATELLITE
    from player_bar import file_icon
    from ui_theme import color as theme_color, is_active as theme_is_active, is_organic


SOURCE_ICONS = {
    AERIAL: 'source_aerial.svg', CABLE: 'source_cable.svg', SATELLITE: 'source_satellite.svg',
    'iptv': 'source_iptv.svg', 'playlist': 'source_playlist.svg',
    'server': 'source_tvheadend.svg', 'network': 'device_network.svg', 'tuner': 'device_tuner.svg',
}
# The blue of Tvheadend's logo, which is not seen on a selected row.
LOGO_BLUE = '#00bcfb'


def _title_font(label):
    """A demibold heading when a Qt style is in use. The TVHplayer theme sets its own."""
    if theme_is_active():
        return
    font = QFont(QApplication.font())
    font.setWeight(QFont.Weight.DemiBold)
    font.setPointSizeF(font.pointSizeF() * 1.35)
    label.setFont(font)


class _Title(QLabel):
    def __init__(self, text):
        super().__init__(text)
        self.setObjectName('pageTitle')
        self.setAccessibleName(text)
        _title_font(self)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _title_font(self)
        super().changeEvent(event)


def _section_font(label):
    """Bold section names when a Qt style is in use. The TVHplayer theme sets its own."""
    if theme_is_active():
        return
    font = QFont(QApplication.font())
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)


class _Section(QLabel):
    def __init__(self, text, buddy=None):
        super().__init__(text)
        self.setObjectName('groupTitle')
        if buddy is not None:
            self.setBuddy(buddy)
        _section_font(self)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _section_font(self)
        super().changeEvent(event)


class ChoiceCard(QFrame):
    """A radio option drawn as a card, with an icon at its end. Clicking the card selects it."""

    picked = pyqtSignal()

    def __init__(self, radio, detail, icon=None):
        super().__init__()
        self.radio = radio
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)
        self._detail = QLabel(detail)
        self._detail.setObjectName('rowDesc')
        self._detail.setWordWrap(True)
        top = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(radio)
        words.addWidget(self._detail)
        top.addLayout(words, 1)
        if icon is not None:
            top.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(top)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        layout.addLayout(self.body)
        radio.toggled.connect(self.update)
        radio.installEventFilter(self)
        self._restyle()
        self._align()
        self._sync_cursor()

    def set_detail(self, detail):
        self._detail.setText(detail)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._restyle()
            self._align()
        super().changeEvent(event)

    def showEvent(self, event):
        self._align()
        super().showEvent(event)

    def _align(self):
        """The note and the tuner list start where the radio's text does."""
        option = QStyleOptionButton()
        self.radio.initStyleOption(option)
        indent = self.style().subElementRect(QStyle.SubElement.SE_RadioButtonContents, option, self.radio).x()
        if indent <= 0:
            return
        self._detail.setContentsMargins(indent, 0, 0, 0)
        self.body.setContentsMargins(indent, 8, 0, 0)

    def eventFilter(self, watched, event):
        # The garbage collector clears a closed card's attributes before Qt is done with it.
        if watched is getattr(self, 'radio', None) and event.type() == QEvent.Type.EnabledChange:
            self._sync_cursor()
            self.update()
        return super().eventFilter(watched, event)

    def _restyle(self):
        self.setFrameShape(QFrame.Shape.NoFrame if theme_is_active() else QFrame.Shape.StyledPanel)

    def _sync_cursor(self):
        cursor = Qt.CursorShape.PointingHandCursor if self.radio.isEnabled() else Qt.CursorShape.ArrowCursor
        self.setCursor(cursor)

    def _selected(self):
        return self.radio.isEnabled() and self.radio.isChecked()

    def mousePressEvent(self, event):
        if self.radio.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.radio.setChecked(True)
            self.picked.emit()
            self.radio.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if not theme_is_active():
            super().paintEvent(event)
            if not self._selected():
                return
            self._stroke(self.palette().color(QPalette.ColorRole.Highlight), 6, 2)
            return
        selected = self._selected()
        width = 2 if selected else 1
        radius = 14 if is_organic() else 8
        self._stroke(theme_color('accent' if selected else 'edge_soft'), radius, width, theme_color('base'))

    def _stroke(self, edge, radius, width, fill=None):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2)
        painter.setPen(QPen(edge, width))
        painter.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, max(0, radius - width / 2), max(0, radius - width / 2))


# Calls whose answer has not been delivered yet. Python may clear a closed window on any
# thread; on a worker's, Qt deletes the call only later, and would first deliver the
# answer to a function that was cleared, which crashed the app.
_UNDELIVERED = set()


class ServerCall(QObject):
    """Run ``fn(admin)`` off the UI thread. ``done`` carries the result, or an error message."""

    done = pyqtSignal(object, str)

    def __init__(self, server, fn, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._fn = fn

    def start(self):
        """Once ``done`` is connected: a quick answer sent before that was lost."""
        _UNDELIVERED.add(self)
        # Connected last, so it comes after whoever waits for the answer.
        self.done.connect(self._delivered)
        threading.Thread(target=self._run, name='setup-call', daemon=True).start()

    def _delivered(self, _result, _error):
        _UNDELIVERED.discard(self)

    def _run(self):
        result, error = None, ''
        try:
            with TvhAdmin(self._server) as admin:
                result = self._fn(admin)
        except TvhAuthError:
            error = "This server's login is not allowed to change its settings."
        except TvhConnectionError as exc:
            print(f'Debug: {exc}')
            error = 'The server cannot be reached.'
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(result, error)
        except RuntimeError:
            pass


def _plural(number, one, many):
    return f'{number:,} {one if number == 1 else many}'


def heading(text):
    return _Title(text)


def small(text=''):
    """A line in the small, dim text of descriptions."""
    label = QLabel(text)
    label.setObjectName('rowDesc')
    label.setWordWrap(True)
    return label


def card():
    frame = _Card()
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 8, 14, 8)
    layout.setSpacing(10)
    return frame, layout


class _Card(QFrame):
    """A frame around settings that belong together, drawn by the theme or the Qt style."""

    def __init__(self):
        super().__init__()
        self.setObjectName('groupCard')
        self._restyle()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._restyle()
        super().changeEvent(event)

    def _restyle(self):
        self.setFrameShape(QFrame.Shape.NoFrame if theme_is_active() else QFrame.Shape.StyledPanel)


class SourceIcon(QLabel):
    """The icon of a kind of source, in the color of the text."""

    def __init__(self, folder, kind, words, size=22):
        super().__init__()
        self._size = size
        self._path = Path(folder) / SOURCE_ICONS[kind]
        self.setToolTip(words)
        self._draw()

    def _draw(self):
        ink = self.palette().color(QPalette.ColorRole.WindowText).name()
        self.setPixmap(file_icon(str(self._path), ink, self._size).pixmap(QSize(self._size, self._size)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self._draw()


def tuner_words(tuner, device):
    """The name of a tuner without that of its device, which stands above it, and without its address."""
    name = re.sub(r'\s*\([\d.:a-fA-F]+\)$', '', tuner.name).rpartition(' : ')[2]
    if not name or name == device:
        return tuner.kind
    for start in ((tuner.hardware or '').strip(), device, device.partition(' ')[0]):
        if start and name.startswith(f'{start} '):
            name = name[len(start):].strip()
            break
    return name or tuner.kind


def clear_layout(layout):
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class Calls:
    """Server calls of a window, for the server chosen last. Answers for another one, or after closing, are dropped."""

    def __init__(self, owner):
        self._owner = owner
        self._generation = 0
        self._running = []

    def drop(self):
        self._generation += 1

    def start(self, server, fn, slot):
        generation = self._generation
        call = ServerCall(server, fn)
        self._running.append(call)

        def done(result, error):
            if call in self._running:
                self._running.remove(call)
            # A window deleted with its parent was not closed first, and dropped nothing.
            gone = isinstance(self._owner, QObject) and sip.isdeleted(self._owner)
            if generation == self._generation and not gone:
                slot(result, error)

        call.done.connect(done)
        call.start()


# Calls that go on after their window closed.
_LEFT_RUNNING = set()


def run_unwatched(server, fn, then=None):
    """Run ``fn(admin)`` for its effect on the server, whether or not a window waits for it. ``then(error)`` ends it."""
    call = ServerCall(server, fn)
    _LEFT_RUNNING.add(call)

    def done(_result, error):
        _LEFT_RUNNING.discard(call)
        if error:
            print(f'Debug: Clearing up on the server failed: {error}')
        if then is not None:
            then(error)

    call.done.connect(done)
    call.start()


def page_area(page):
    """``page`` in a scroll area, so nothing in it is squeezed in a small window or with a big font."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(page)
    return area


class _Page(QWidget):
    changed = pyqtSignal()

    def __init__(self, window, title):
        super().__init__()
        self.window_ = window
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(28, 24, 28, 16)
        self.layout_.setSpacing(16)
        self.heading = heading(title)
        self.layout_.addWidget(self.heading)
        # Where the channels go, on the steps after the one that asks.
        self.destination = QLabel('')
        self.destination.setObjectName('pageIntro')
        self.destination.setTextFormat(Qt.TextFormat.PlainText)
        self.destination.setWordWrap(True)
        self.destination.hide()
        self.layout_.addWidget(self.destination)

    def set_destination(self, name):
        self.destination.setText(f'Channels are added to {name}.')
        self.destination.show()

    def set_title(self, title):
        self.heading.setText(title)
        self.heading.setAccessibleName(title)

    def ready(self):
        """Whether Next can be pressed."""
        return True
