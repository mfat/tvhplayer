"""Rows of a name with a smaller status line under it, as in the list of TV Sources."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel, QStyle, QStyledItemDelegate, QStyleOptionViewItem

try:
    from .a11y import prefers_high_contrast
except ImportError:
    from a11y import prefers_high_contrast

# The second line's text.
STATUS_ROLE = Qt.ItemDataRole.UserRole + 1


def _paint_dot(painter, rect, fill, edge=None):
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QColor(edge) if edge is not None else Qt.PenStyle.NoPen)
    painter.setBrush(QColor(fill))
    inset = 0.5 if edge is not None else 1
    painter.drawEllipse(QRectF(rect).adjusted(inset, inset, -inset, -inset))


def dot_icon(fill, edge=None, size=10):
    """A dot for a button or a list, drawn for each density of screen."""
    icon = QIcon()
    for density in (1, 1.25, 1.5, 1.75, 2, 3):
        side = round(size * density)
        pixmap = QPixmap(side, side)
        pixmap.setDevicePixelRatio(side / size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        _paint_dot(painter, QRectF(0, 0, size, size), fill, edge)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class StatusDot(QLabel):
    """A dot that says how something is by its color, drawn as sharp as the screen it is on."""

    SIZE = 10

    def __init__(self, color=None, parent=None):
        super().__init__(parent)
        self._fill = color

    def set_color(self, color):
        if color != self._fill:
            self._fill = color
            self.update()

    def sizeHint(self):
        return QSize(self.SIZE, self.SIZE)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):
        if self._fill is None:
            return
        painter = QPainter(self)
        _paint_dot(painter, QRectF(0, (self.height() - self.SIZE) // 2, self.SIZE, self.SIZE), self._fill)


class _EnterKey(QObject):
    def __init__(self, view, slot):
        super().__init__(view)
        self._slot = slot

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._slot()
            return True
        return super().eventFilter(watched, event)


def on_enter(view, slot):
    """Call ``slot`` when Enter is pressed in a list. On macOS Qt takes that key for editing and activates nothing."""
    view.installEventFilter(_EnterKey(view, slot))


def smaller_font(font):
    small = QFont(font)
    if small.pointSizeF() > 0:
        small.setPointSizeF(max(small.pointSizeF() - 1, 6))
    elif small.pixelSize() > 0:
        small.setPixelSize(max(small.pixelSize() - 1, 8))
    return small


class TwoLineDelegate(QStyledItemDelegate):
    """The item's text, with a smaller line from STATUS_ROLE under it."""

    PADDING = 10

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        height = (
            QFontMetrics(option.font).height()
            + QFontMetrics(smaller_font(option.font)).height()
            + self.PADDING
        )
        return QSize(size.width(), max(size.height(), height))

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name = opt.text
        status = index.data(STATUS_ROLE) or ''
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        opt.text = ''
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        opt.text = name
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        # Beside an icon the text has room already; alone it would touch the edge.
        rect = rect.adjusted(2 if not opt.icon.isNull() else 8, 0, -2, 0)
        palette = opt.palette
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        main = palette.highlightedText().color() if selected else palette.text().color()
        dim = main if selected or prefers_high_contrast() else palette.placeholderText().color()
        small = smaller_font(opt.font)
        name_metrics = QFontMetrics(opt.font)
        status_metrics = QFontMetrics(small)
        top = rect.top() + (rect.height() - name_metrics.height() - status_metrics.height()) // 2
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(main)
        painter.drawText(
            QRect(rect.left(), top, rect.width(), name_metrics.height()),
            align,
            name_metrics.elidedText(name, Qt.TextElideMode.ElideRight, rect.width()),
        )
        painter.setFont(small)
        painter.setPen(dim)
        painter.drawText(
            QRect(rect.left(), top + name_metrics.height(), rect.width(), status_metrics.height()),
            align,
            status_metrics.elidedText(status, Qt.TextElideMode.ElideRight, rect.width()),
        )
        painter.restore()
