"""Rows of a name with a smaller status line under it, as in the server list of the Servers window."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

try:
    from .a11y import prefers_high_contrast
except ImportError:
    from a11y import prefers_high_contrast

# The second line's text.
STATUS_ROLE = Qt.ItemDataRole.UserRole + 1


def status_dot(color, size=10):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    painter.end()
    return pixmap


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
