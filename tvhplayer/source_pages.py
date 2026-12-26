"""The parts of a source's page in TV Sources: its tuners, channels, settings, and the steps opened from it."""

from __future__ import annotations

from urllib.parse import urlsplit

from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPalette
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

try:
    from .a11y import announce_label, explain, prefers_high_contrast
    from .source_widgets import _Section, heading
    from .core.playlist import xtream_account
    from .core.stalker import portal_account
    from .playlist_dialogs import ChannelChooser, found_text
    from .source_form import PORTAL, XTREAM
    from .two_line_list import smaller_font, StatusDot
except ImportError:
    from a11y import announce_label, explain, prefers_high_contrast
    from source_widgets import _Section, heading
    from core.playlist import xtream_account
    from core.stalker import portal_account
    from playlist_dialogs import ChannelChooser, found_text
    from source_form import PORTAL, XTREAM
    from two_line_list import smaller_font, StatusDot

OK_COLOR, BUSY_COLOR, IDLE_COLOR, NEWS_COLOR, BAD_COLOR = '#2e8b57', '#2563eb', '#9ca3af', '#c77700', '#dc2626'
RECEIVER = {'aerial': 'antenna', 'cable': 'cable', 'satellite': 'dish'}


class TintedBar(QFrame):
    """A line that stands out, tinted in ``color``: a title, words under it, and buttons at the end."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = color
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = _Section('')
        self.text = QLabel('')
        for label in (self.title, self.text):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumWidth(1)
            words.addWidget(label)
        row.addLayout(words, 1)
        self.row = row

    def say(self, title, text=''):
        self.text.setText(text)
        self.text.setVisible(bool(text))
        if self.title.text() != title:
            announce_label(self.title, title)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(self._color)
        fill.setAlpha(38)
        edge = QColor(self._color) if prefers_high_contrast() else Qt.GlobalColor.transparent
        painter.setPen(edge)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


class SubscriptionBadge(QFrame):
    """That a subscription runs, and until when. What needs attention is said elsewhere, so then it hides."""

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 3, 10, 3)
        row.setSpacing(7)
        self._dot, self._title, self.words = StatusDot(OK_COLOR), QLabel('Subscription active'), QLabel('')
        font = smaller_font(self.font())
        self.words.setFont(font)
        font.setWeight(QFont.Weight.DemiBold)
        self._title.setFont(font)
        for label in (self._dot, self._title, self.words):
            row.addWidget(label)
        self._color()
        self.hide()

    def show_account(self, account):
        """``account`` is what ``account_state`` says."""
        state, words = account
        if state == 'active':
            # One that only is active has said so already.
            words = '' if words == 'active' else words[:1].upper() + words[1:]
            self.words.setText(words)
            self.words.setVisible(bool(words))
            self.setAccessibleName(f'Subscription active. {words}'.strip())
        self.setVisible(state == 'active')

    def _color(self):
        dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        for label in (self._title, self.words):
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.WindowText, QColor('#a5e0bd' if dark else '#1a5c36'))
            label.setPalette(palette)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self._color()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(OK_COLOR)
        fill.setAlpha(50)
        painter.setPen(QColor(OK_COLOR) if prefers_high_contrast() else Qt.GlobalColor.transparent)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)


class ConfirmBar(TintedBar):
    """Asks before something is removed, in place of the button that asked for it."""

    confirmed = pyqtSignal()

    def __init__(self, asker, parent=None):
        super().__init__(BAD_COLOR, parent)
        self._asker = asker
        self.keep_btn = QPushButton('&Keep')
        self.remove_btn = QPushButton('&Remove')
        explain(self.keep_btn, 'Leave everything as it is')
        explain(self.remove_btn, 'This cannot be undone')
        color_button(self.remove_btn)
        self.keep_btn.clicked.connect(self.dismiss)
        self.remove_btn.clicked.connect(self._confirm)
        self.row.addWidget(self.keep_btn)
        self.row.addWidget(self.remove_btn)
        self.hide()

    def ask(self, question):
        self._asker.hide()
        self.show()
        self.say(question)
        self.keep_btn.setFocus()
        bring_into_view(self)

    def dismiss(self):
        """Back to the button. Its focus too, when it was here."""
        focused = self.isAncestorOf(self.focusWidget()) if self.focusWidget() is not None else False
        self.hide()
        self._asker.show()
        if focused:
            self._asker.setFocus()

    def _confirm(self):
        self.dismiss()
        self.confirmed.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            # Here it means no, not to close the window.
            self.dismiss()
            return
        super().keyPressEvent(event)


def bring_into_view(widget):
    """Scroll the page to ``widget``, once it has its place there."""
    def scroll():
        try:
            parent = widget.parentWidget()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parentWidget()
            if parent is not None and widget.isVisible():
                parent.ensureWidgetVisible(widget, 0, 10)
        except RuntimeError:
            pass  # The page was left meanwhile.

    QTimer.singleShot(0, scroll)


def color_button(button):
    """Red words on a button that removes something."""
    dark = button.palette().color(QPalette.ColorRole.Button).lightness() < 128
    palette = button.palette()
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.ButtonText, QColor('#ff9a8c' if dark else '#a3281b'))
    button.setPalette(palette)


def danger_button(button):
    """The button at the end of a page that removes what the page is about: red all over, in a Qt style its words."""
    color_button(button)
    button.setProperty('danger', True)


class WheelGuard(QObject):
    """Scrolls the page when the wheel turns over a field that is not in use, rather than changing it."""

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def guard(self, form):
        for field in [*form.findChildren(QSpinBox), *form.findChildren(QComboBox)]:
            # Without this the wheel itself gives the field the focus.
            field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            field.installEventFilter(self)


def button_for(text, words, slot, name=''):
    button = QPushButton(text)
    button.setAutoDefault(False)
    explain(button, words, name or text.replace('&', '').rstrip('…'))
    button.clicked.connect(lambda: slot())
    return button


def set_words(row, text):
    """The line under a row's title. A long address must not push the button at its end out of the window."""
    row.description.setMinimumWidth(1)
    if row.description.text() != text:
        row.description.setText(text)
    row.description.setVisible(bool(text))


# Antennas, cables and dishes -------------------------------------------------------


# IPTV added here -------------------------------------------------------------------


class ChooseStep(QWidget):
    """Select which channels of a source are in the channel list. ``answered`` says whether to save."""

    answered = pyqtSignal(bool)

    def __init__(self, plans, source, intro='', parent=None, chosen=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(heading('Select channels'))
        self.intro = QLabel(intro or found_text(source.name, plans))
        self.intro.setTextFormat(Qt.TextFormat.PlainText)
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)
        self.chooser = ChannelChooser(plans, source, self, chosen)
        layout.addWidget(self.chooser, 1)
        self.cancel_btn = button_for('Cancel', 'Go back without changing anything', lambda: self.answered.emit(False))
        self.save_btn = button_for('&Save', 'Put the selected channels in your list', lambda: self.answered.emit(True))
        self.save_btn.setProperty('primary', True)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        layout.addLayout(row)
        self.chooser.changed.connect(self._sync)
        self._sync()

    def _sync(self):
        self.save_btn.setEnabled(self.chooser.any_chosen())


def address_words(source):
    """``(title, words)`` for where a playlist comes from, without its password."""
    if source.source_type == XTREAM:
        base, user, _password = xtream_account(source.location)
        return 'Account', f'{base}, user {user}' if user else base
    if source.source_type == PORTAL:
        server, account = portal_account(source.location)
        return 'Account', f"{server}, {account['mac']}"
    try:
        parts = urlsplit(source.location)
        web = parts.scheme in ('http', 'https') and bool(parts.hostname)
    except ValueError:
        parts, web = None, False
    if not web:
        return 'File', source.location
    # Many providers put the user name and password in the address.
    host = parts.netloc.rpartition('@')[2]
    return 'Address', f"{parts.scheme}://{host}{parts.path}{'?…' if parts.query else ''}"


# IPTV the server has by itself ---------------------------------------------------------
