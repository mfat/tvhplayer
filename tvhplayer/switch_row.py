"""A switch between the pages of a window: one rounded track, with the page shown as a raised part in it."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

try:
    from .a11y import prefers_high_contrast
    from .ui_theme import is_active as theme_is_active, is_organic
except ImportError:
    from a11y import prefers_high_contrast
    from ui_theme import is_active as theme_is_active, is_organic

HEIGHT, PADDING = 38, 3


def _mix(below, above, amount):
    return QColor(*(round(b + (a - b) * amount) for b, a in zip(below.getRgb()[:3], above.getRgb()[:3])))


def _radius(height):
    return height / 2 if is_organic() else 9 if theme_is_active() else 6


class _Part(QPushButton):
    """One page's part of the track. It is a button to the keyboard and to screen readers."""

    def __init__(self, text):
        super().__init__(text)
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _bold(self):
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self):
        # As wide as its bold text, so nothing moves when another part is chosen.
        width = QFontMetrics(self._bold()).horizontalAdvance(self.text().replace('&', '')) + 56
        return QSize(max(width, 130), max(HEIGHT - 2 * PADDING, QFontMetrics(self.font()).height() + 10))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        window, ink = palette.color(QPalette.ColorRole.Window), palette.color(QPalette.ColorRole.WindowText)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = _radius(rect.height())
        painter.setPen(Qt.PenStyle.NoPen)
        if self.isChecked():
            if prefers_high_contrast():
                painter.setBrush(palette.color(QPalette.ColorRole.Highlight))
                ink = palette.color(QPalette.ColorRole.HighlightedText)
            else:
                dark = window.lightness() < 128
                painter.setBrush(_mix(window, ink, 0.24) if dark else palette.color(QPalette.ColorRole.Base))
                painter.setPen(QPen(_mix(window, ink, 0.32 if dark else 0.16), 1))
            painter.drawRoundedRect(rect, radius, radius)
        elif self.underMouse() and self.isEnabled():
            painter.setBrush(_mix(window, ink, 0.14))
            painter.drawRoundedRect(rect, radius, radius)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 2))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1)
        painter.setFont(self._bold() if self.isChecked() else self.font())
        painter.setPen(ink if self.isEnabled() else _mix(window, ink, 0.45))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextShowMnemonic, self.text())


class SwitchRow(QWidget):
    """``pages`` are ``(key, text)``. ``chosen`` says which one the user picked."""

    chosen = pyqtSignal(str)

    def __init__(self, pages, name, parent=None):
        super().__init__(parent)
        self.setAccessibleName(name)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(PADDING, PADDING, PADDING, PADDING)
        layout.setSpacing(2)
        self.buttons = {}
        # One at a time, and the arrow keys go from one to the next.
        self._group = QButtonGroup(self)
        for key, text in pages:
            button = self.buttons[key] = _Part(text)
            button.clicked.connect(lambda _checked, key=key: self.chosen.emit(key))
            self._group.addButton(button)
            layout.addWidget(button, 1)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        window = self.palette().color(QPalette.ColorRole.Window)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        painter.setBrush(_mix(window, ink, 0.09))
        painter.setPen(QPen(ink, 1) if prefers_high_contrast() else Qt.PenStyle.NoPen)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRoundedRect(rect, _radius(rect.height()), _radius(rect.height()))

    def current(self):
        return next((key for key, button in self.buttons.items() if button.isChecked()), '')

    def set_current(self, key):
        self.buttons[key].setChecked(True)
