"""Rounded corners for the player.

mpv's picture is drawn by OpenGL, which a mask or a style sheet's radius does
not cut. The corners are covered instead, in the color of what is behind.
"""

from PyQt6.QtCore import QEvent, QObject, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QPainter, QPainterPath
from PyQt6.QtWidgets import QWidget

RADIUS = 6


class _Corner(QWidget):
    def __init__(self, parent, number, color):
        super().__init__(parent)
        self._number, self._color = number, color
        self.setFixedSize(RADIUS, RADIUS)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def paintEvent(self, _event):
        left, top = self._number % 2 == 0, self._number < 2
        outside, circle = QPainterPath(), QPainterPath()
        outside.addRect(QRectF(self.rect()))
        circle.addEllipse(QRectF(0 if left else -RADIUS, 0 if top else -RADIUS, 2 * RADIUS, 2 * RADIUS))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(outside.subtracted(circle), self._color())


class RoundCorners(QObject):
    """Rounds the box around ``widgets``, while they are children of ``parent`` and ``wanted()`` is true."""

    def __init__(self, parent, widgets, color, wanted=lambda: True):
        super().__init__(parent)
        self._parent, self._widgets, self._wanted = parent, widgets, wanted
        self.corners = [_Corner(parent, number, color) for number in range(4)]
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.place)
        for widget in (parent, *widgets):
            widget.installEventFilter(self)
        self._timer.start(0)

    def place(self):
        box = QRect()
        for widget in self._widgets:
            if widget.parentWidget() is self._parent and not widget.isHidden():
                box = box.united(widget.geometry())
        shown = not box.isEmpty() and self._wanted()
        for number, corner in enumerate(self.corners):
            corner.setVisible(shown)
            if shown:
                corner.move(box.left() if number % 2 == 0 else box.right() + 1 - RADIUS,
                            box.top() if number < 2 else box.bottom() + 1 - RADIUS)
                corner.raise_()

    def eventFilter(self, _widget, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.ParentChange):
            timer = getattr(self, '_timer', None)
            if timer is not None:
                # Placed at once while the size changes, and once more when the layout is done.
                self.place()
                timer.start(0)
        return False
