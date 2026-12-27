"""Building blocks for settings pages: switch, row, group, status strip, sidebar."""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QEvent, QModelIndex, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (
    QApplication,
    QAbstractButton,
    QCheckBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)  # QCheckBox is the base of ToggleSwitch

try:
    from .a11y import describe
    from .player_bar import file_icon
    from .ui_theme import color as theme_color, is_active as theme_is_active, is_organic
except ImportError:
    from a11y import describe
    from player_bar import file_icon
    from ui_theme import color as theme_color, is_active as theme_is_active, is_organic


# QWIDGETSIZE_MAX, the maximum size of a widget with none set.
QWIDGETSIZE_MAX = (1 << 24) - 1


def _heading_font(label, scale=1.0):
    """The TVHplayer theme's style sets headings; with a Qt style they are bold in its font."""
    if theme_is_active():
        return
    font = QApplication.font()
    font.setWeight(QFont.Weight.DemiBold)
    if scale != 1.0:
        font.setPointSizeF(font.pointSizeF() * scale)
    label.setFont(font)


def _alpha(color, alpha):
    """``color`` with an alpha from 0 to 255. Colors come from the palette, so any theme, light or dark, fits."""
    color = QColor(color)
    color.setAlpha(alpha)
    return color


class ToggleSwitch(QCheckBox):
    """A QCheckBox drawn as a switch. ``text`` becomes the accessible name; the row shows the label.

    With a Qt style instead of the TVHplayer theme it is that style's checkbox.
    """

    def __init__(self, text='', parent=None):
        super().__init__(parent)
        self.setAccessibleName(text.replace('&', ''))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b'offset', self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._move)

    def sizeHint(self):
        if not theme_is_active():
            return super().sizeHint()
        return QSize(40, 24)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def _get_offset(self):
        return self._offset

    def _set_offset(self, value):
        self._offset = value
        self.update()

    offset = pyqtProperty(float, _get_offset, _set_offset)

    def _move(self, on):
        end = 1.0 if on else 0.0
        if not self.isVisible():
            self._set_offset(end)
            return
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(end)
        self._anim.start()

    def showEvent(self, event):
        self._set_offset(1.0 if self.isChecked() else 0.0)
        super().showEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            # A switch with the TVHplayer theme, the style's checkbox otherwise: another size.
            self.updateGeometry()
        super().changeEvent(event)

    def paintEvent(self, event):
        if not theme_is_active():
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(2, (self.height() - 20) / 2, 36, 20)
        pal = self.palette()
        accent = pal.color(QPalette.ColorRole.Highlight)
        ink = pal.color(QPalette.ColorRole.Text)
        on_color = accent if self.isEnabled() else _alpha(accent, 90)
        color = on_color if self.isChecked() else _alpha(ink, 72)
        if not self.isEnabled() and not self.isChecked():
            color = _alpha(ink, 40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(track, 10, 10)
        knob = QRectF(track.x() + 2 + self._offset * 16, track.y() + 2, 16, 16)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(knob.translated(0, 0.8))
        # On the accent, the accent's own ink: Organic's dark accent is near white.
        p.setBrush(pal.color(QPalette.ColorRole.HighlightedText) if self.isChecked() else QColor('#ffffff'))
        p.drawEllipse(knob)
        # This control is a compact settings switch: a separate focus outline
        # reads as a broken outer arc at this size. Keep focus indication on
        # the thumb instead, where it follows the moving knob cleanly.
        if self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            focus_pen = p.pen()
            focus_pen.setColor(accent)
            focus_pen.setWidthF(2)
            p.setPen(focus_pen)
            p.drawEllipse(knob.adjusted(-1, -1, 1, 1))


class _Slide(QWidget):
    """Pictures of the page that goes and the one that comes. It takes the clicks meant for the first."""

    def __init__(self, parent, old, back):
        super().__init__(parent)
        self.old, self.new, self.back = old, None, back
        self.at = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setGeometry(parent.rect())

    def paintEvent(self, _event):
        painter = QPainter(self)
        width = self.width()
        if self.new is None:
            painter.drawPixmap(0, 0, self.old)
            return
        # The page on top crosses the whole width, the one below a part of it.
        below, above, away = (self.new, self.old, self.at) if self.back else (self.old, self.new, 1 - self.at)
        painter.drawPixmap(round(-width * (1 - away) / 4), 0, below)
        painter.drawPixmap(round(width * away), 0, above)

    def mousePressEvent(self, event):
        event.accept()


class SlidingStack(QStackedWidget):
    """Pages that slide in from the right, and out again on the way back.

    The page is there at once; only its picture moves. Where the desktop has
    animations turned off, nothing does.
    """

    MILLISECONDS = 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self._held = None
        self._slide = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(self.MILLISECONDS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._move)
        self._anim.finished.connect(self.finish)

    def _picture(self):
        # From the window, whose background shows through the pages.
        return self.window().grab(QRect(self.mapTo(self.window(), QPoint(0, 0)), self.size()))

    def _animated(self):
        return self.isVisible() and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0

    def hold(self):
        """Take the picture of the page now, before it is emptied on the way out."""
        if self._held is None and self._animated():
            self.finish()
            self._held = self._picture()

    def slide_to(self, widget, back=False):
        if widget is self.currentWidget():
            self._held = None
            return
        self.hold()
        old, self._held = self._held, None
        self.setCurrentWidget(widget)
        if old is None:
            return
        self._slide = _Slide(self, old, back)
        self._slide.show()
        self._slide.raise_()
        # Once what led here is done with the new page.
        QTimer.singleShot(0, self._begin)

    def _begin(self):
        slide = self._slide
        if slide is None or slide.new is not None:
            return
        slide.hide()
        slide.new = self._picture()
        slide.show()
        self._anim.start()

    def _move(self, value):
        if self._slide is not None:
            self._slide.at = value
            self._slide.update()

    def finish(self):
        slide, self._slide = self._slide, None
        if slide is not None:
            self._anim.stop()
            slide.hide()
            slide.deleteLater()

    def is_sliding(self):
        return self._slide is not None

    def resizeEvent(self, event):
        self.finish()
        super().resizeEvent(event)


class SettingRow(QWidget):
    """Title and description on the left, the control on the right (or below when ``stacked``)."""

    def __init__(self, title, description='', control=None, stacked=False, parent=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(3)
        self.title = title if isinstance(title, QLabel) else QLabel(title)
        self.title.setObjectName('rowTitle')
        self.title.setWordWrap(True)
        self.description = QLabel(description)
        self.description.setObjectName('rowDesc')
        self.description.setWordWrap(True)
        # Only hidden, never shown here: shown before the grid adopts it, it would be a
        # window of its own, which on Wayland leaves GNOME showing a busy cursor.
        if not description:
            self.description.hide()
            # Alone, the title is level with its control.
            grid.setRowStretch(0, 1)
        grid.addWidget(self.title, 0, 0)
        grid.addWidget(self.description, 1, 0)
        grid.setColumnStretch(0, 1)
        if control is not None:
            self.title.setBuddy(control)
            if stacked:
                grid.setVerticalSpacing(6)
                grid.addWidget(control, 2, 0, 1, 2)
            else:
                grid.addWidget(control, 0, 1, 2, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.control = control

    def add_below(self, widget):
        """Put a widget under the description, with the control level with the middle of all."""
        grid = self.layout()
        grid.addWidget(widget, 2, 0, Qt.AlignmentFlag.AlignLeft)
        if self.control is not None:
            grid.removeWidget(self.control)
            grid.addWidget(self.control, 0, 1, 3, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def mousePressEvent(self, event):
        # Clicking anywhere on a switch row flips the switch, like clicking a checkbox label.
        if isinstance(self.control, ToggleSwitch) and self.control.isEnabled():
            self.control.toggle()
            self.control.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)


class StatusLabel(QLabel):
    """Shows its strip only while it has text, so empty status lines take no space."""

    def __init__(self, strip):
        super().__init__('')
        self._strip = strip
        self.setObjectName('statusText')
        self.setWordWrap(True)

    def setText(self, text):
        super().setText(text)
        self._strip.refresh()


class StatusStrip(QFrame):
    """Tinted footer inside a group for live feedback or a standing note."""

    def __init__(self, text='', progress=False, parent=None):
        super().__init__(parent)
        self.setObjectName('statusStrip')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(8)
        self.progress = None
        if progress:
            self.progress = QProgressBar()
            self.progress.setTextVisible(False)
            self.progress.hide()
            layout.addWidget(self.progress)
        self.label = StatusLabel(self)
        layout.addWidget(self.label)
        self.label.setText(text)

    def refresh(self):
        busy = self.progress is not None and not self.progress.isHidden()
        wanted = bool(self.label.text()) or busy
        # Shown only inside its group, as for row descriptions; add_strip refreshes it there.
        if wanted and self.parentWidget() is None:
            return
        self.setVisible(wanted)


class SettingsGroup(QWidget):
    """A titled card of rows separated by hairlines, with an optional status strip at the bottom."""

    def __init__(self, title='', parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self._heading = None
        if title:
            self._heading = QLabel(title)
            self._heading.setObjectName('groupTitle')
            outer.addWidget(self._heading)
        self.card = QFrame()
        self.card.setObjectName('groupCard')
        self._rows = QVBoxLayout(self.card)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self._lines = []
        self._line_above = {}
        outer.addWidget(self.card)
        self._restyle()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._restyle()
        super().changeEvent(event)

    def _restyle(self):
        """The TVHplayer theme draws the card and its hairlines; a Qt style draws its own panel and lines."""
        if self._heading is not None:
            _heading_font(self._heading)
        active = theme_is_active()
        self.card.setFrameShape(QFrame.Shape.NoFrame if active else QFrame.Shape.StyledPanel)
        for line in self._lines:
            self._restyle_line(line, active)

    @staticmethod
    def _restyle_line(line, active):
        if active:
            line.setFrameShape(QFrame.Shape.NoFrame)
            line.setFixedHeight(1)
        else:
            line.setFrameShape(QFrame.Shape.HLine)
            line.setFrameShadow(QFrame.Shadow.Sunken)
            line.setMinimumHeight(0)
            line.setMaximumHeight(QWIDGETSIZE_MAX)

    def add_row(self, row):
        if self._rows.count():
            line = QFrame()
            line.setObjectName('rowSeparator')
            self._restyle_line(line, theme_is_active())
            self._lines.append(line)
            self._rows.addWidget(line)
            self._line_above[row] = line
        self._rows.addWidget(row)
        return row

    def set_row_visible(self, row, visible):
        """Show or hide a row with the line above it."""
        row.setVisible(visible)
        line = self._line_above.get(row)
        if line is not None:
            line.setVisible(visible)

    def add_strip(self, strip):
        self._rows.addWidget(strip)
        strip.refresh()
        return strip


class SettingsPage(QScrollArea):
    """A scrolling page with a title; add groups to ``layout``."""

    def __init__(self, title, intro='', parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName('settingsPage')
        self.layout_ = QVBoxLayout(body)
        self.layout_.setContentsMargins(28, 24, 28, 32)
        self.layout_.setSpacing(22)
        self._heading = QLabel(title)
        self._heading.setObjectName('pageTitle')
        _heading_font(self._heading, 1.4)
        self._heading.setAccessibleName(title)
        self.layout_.addWidget(self._heading)
        if intro:
            text = QLabel(intro)
            text.setObjectName('pageIntro')
            text.setWordWrap(True)
            self.layout_.addWidget(text)
        self.setWidget(body)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _heading_font(self._heading, 1.4)
        super().changeEvent(event)

    def add(self, widget):
        self.layout_.addWidget(widget)
        return widget

    def finish(self):
        self.layout_.addStretch(1)


SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 1
ICON_ROLE = SUBTITLE_ROLE + 1


class _NavDelegate(QStyledItemDelegate):
    ICON = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        # (file, color) -> QIcon; the color follows the theme and the selection.
        self._icons = {}

    def _icon(self, path, ink):
        key = (path, ink.name())
        if key not in self._icons:
            self._icons[key] = file_icon(path, ink.name(), self.ICON)
        return self._icons[key]

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 50)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(0, 1, 0, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        ink = option.palette.color(QPalette.ColorRole.Text)
        p.setPen(Qt.PenStyle.NoPen)
        if not theme_is_active():
            # A Qt style draws the selection and hover as in its other lists.
            style = option.widget.style() if option.widget is not None else QApplication.style()
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, p, option.widget)
            if selected:
                ink = option.palette.color(QPalette.ColorRole.HighlightedText)
        elif selected and is_organic():
            # Organic fills the selected page with the accent, as its lists.
            p.setBrush(theme_color('selected'))
            p.drawRoundedRect(r, 14, 14)
            ink = theme_color('selected_ink')
        elif selected:
            # The app's highlight: the theme gives lists a clear one, as ThemeStyle draws their selection.
            p.setBrush(_alpha(QApplication.palette().color(QPalette.ColorRole.Highlight), 56))
            p.drawRoundedRect(r, 6, 6)
        elif hover:
            p.setBrush(_alpha(ink, 18))
            radius = 14 if is_organic() else 6
            p.drawRoundedRect(r, radius, radius)
        title_font = QFont(option.font)
        title_font.setPointSizeF(option.font.pointSizeF() * 1.04)
        title_font.setWeight(QFont.Weight.DemiBold)
        p.setFont(title_font)
        p.setPen(ink)
        left = 12
        path = index.data(ICON_ROLE)
        if path:
            place = QRect(int(r.left()) + left, int(r.center().y()) - self.ICON // 2, self.ICON, self.ICON)
            self._icon(path, ink).paint(p, place)
            left += self.ICON + 12
        p.drawText(r.adjusted(left, 7, -12, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, index.data())
        sub_font = QFont(option.font)
        sub_font.setPointSizeF(option.font.pointSizeF() * 0.9)
        p.setFont(sub_font)
        p.setPen(_alpha(ink, 165))
        p.drawText(r.adjusted(left, 0, -12, -7), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                   index.data(SUBTITLE_ROLE) or '')
        p.restore()


class SettingsNav(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('settingsNav')
        self.setFixedWidth(256)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSpacing(1)
        self.setMouseTracking(True)
        self.setItemDelegate(_NavDelegate(self))
        self.setAccessibleName('Settings pages')

    def add_page(self, title, subtitle, icon=None):
        """``icon`` is an icon file, drawn in the color of the text."""
        item = QListWidgetItem(title)
        if icon is not None:
            item.setData(ICON_ROLE, str(icon))
        item.setData(SUBTITLE_ROLE, subtitle)
        item.setToolTip(subtitle)
        self.addItem(item)
        return item


class FlowLayout(QLayout):
    """Puts its widgets side by side, and on to the next line where there is no more room."""

    def __init__(self, spacing=8):
        super().__init__()
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        margins = self.contentsMargins()
        return self._place(QRect(0, 0, width - margins.left() - margins.right(), 0), False) + margins.top() + margins.bottom()

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        # One that is wider than the window wraps rather than widening it.
        return QSize(60, max((item.sizeHint().height() for item in self._items), default=0))

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect.marginsRemoved(self.contentsMargins()), True)

    def _place(self, rect, move):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            size = item.sizeHint()
            width = min(size.width(), rect.width())
            height = item.heightForWidth(width) if width < size.width() and item.hasHeightForWidth() else size.height()
            if line and x + width > rect.x() + rect.width():
                x, y, line = rect.x(), y + line + self.spacing(), 0
            widget = item.widget()
            if widget is not None and widget.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding:
                # A field takes what is left of its line.
                width = rect.x() + rect.width() - x
            if move:
                item.setGeometry(QRect(x, y, width, height))
            x, line = x + width + self.spacing(), max(line, height)
        return y + line - rect.y()


class Chip(QAbstractButton):
    """One of several things that can be chosen together, or with ``drop`` a chosen one that a click takes out."""

    HEIGHT, SIDE, MARK = 30, 13, 16

    def __init__(self, text, drop=False):
        super().__init__()
        self.drop = drop
        self.setText(text)
        self.setCheckable(not drop)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggled.connect(lambda _on: self.updateGeometry())
        describe(self, f'Remove {text}' if drop else text)
        if drop:
            self.setToolTip(f'Remove {text}')

    def _marked(self):
        return self.drop or self.isChecked()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()

    def sizeHint(self):
        # The theme's font comes with the first polish, which may be after the first layout.
        self.ensurePolished()
        width = self.fontMetrics().horizontalAdvance(self.text()) + 2 * self.SIDE + (self.MARK if self._marked() else 0) + 2
        return QSize(min(width, 260), max(self.HEIGHT, self.fontMetrics().height() + 10))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.5)
        palette, on = self.palette(), self._marked()
        accent, ink = palette.color(QPalette.ColorRole.Highlight), palette.color(QPalette.ColorRole.WindowText)
        fill = _alpha(accent, 70) if on else _alpha(ink, 14 if self.underMouse() else 0)
        p.setBrush(fill)
        focused = self.hasFocus()
        p.setPen(QPen(accent if on or focused else _alpha(ink, 80), 2 if focused else 1))
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        left, right = self.SIDE, self.width() - self.SIDE
        p.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        middle = self.height() / 2
        if self.drop:
            x = right - 4
            p.drawLine(QPoint(int(x - 4), int(middle - 4)), QPoint(int(x + 4), int(middle + 4)))
            p.drawLine(QPoint(int(x - 4), int(middle + 4)), QPoint(int(x + 4), int(middle - 4)))
            right -= self.MARK
        elif on:
            p.drawPolyline([QPoint(left, int(middle)), QPoint(left + 3, int(middle + 4)), QPoint(left + 10, int(middle - 4))])
            left += self.MARK
        words = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, right - left)
        p.drawText(QRect(left, 0, right - left + 2, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)


class FindField(QLineEdit):
    """Offers what matches while a name is typed. Enter takes the first one."""

    picked = pyqtSignal(str)

    def __init__(self, find, words):
        """``find(text)`` gives ``(name, kind)`` pairs, the best first."""
        super().__init__()
        self._find, self._found = find, []
        self.setPlaceholderText(words)
        self.setMinimumWidth(190)
        describe(self, words)
        self._model = QStandardItemModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        # Not setCompleter: that would put the line of the list into the field.
        self._completer.setWidget(self)
        self._completer.activated[QModelIndex].connect(lambda index: self._pick(index.data(Qt.ItemDataRole.UserRole)))
        self.textEdited.connect(self._typed)

    def _typed(self, text):
        self._found = list(self._find(text.strip())) if text.strip() else []
        self._model.clear()
        for name, kind in self._found:
            item = QStandardItem(f'{name}  ·  {kind}' if kind else name)
            item.setData(name, Qt.ItemDataRole.UserRole)
            self._model.appendRow(item)
        if self._found and self.isVisible():
            self._completer.complete()
        else:
            self._completer.popup().hide()

    def _pick(self, name):
        self._completer.popup().hide()
        self.clear()
        self._found = []
        if name:
            self.picked.emit(name)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Kept from the window, whose default button is Close.
            event.accept()
            popup = self._completer.popup()
            if popup.isVisible() and popup.currentIndex().isValid():
                self._pick(popup.currentIndex().data(Qt.ItemDataRole.UserRole))
            elif self._found:
                self._pick(self._found[0][0])
            return
        if event.key() == Qt.Key.Key_Escape and self.text():
            event.accept()
            self._pick('')
            return
        super().keyPressEvent(event)


class ChipRow(QWidget):
    """Chips side by side, with an optional field after them to add more."""

    def __init__(self, name, field=None):
        super().__init__()
        self.setAccessibleName(name)
        self.chips, self.field = [], field
        self._flow = FlowLayout(6)
        self.setLayout(self._flow)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        if field is not None:
            self._flow.addWidget(field)

    def show_chips(self, chips):
        """Take these in place of the ones that are here."""
        focused = any(chip.hasFocus() for chip in self.chips)
        while self._flow.count():
            self._flow.takeAt(0)
        for chip in self.chips:
            chip.hide()
            chip.deleteLater()
        self.chips = list(chips)
        for chip in self.chips:
            self._flow.addWidget(chip)
        if self.field is not None:
            self._flow.addWidget(self.field)
        self._flow.invalidate()
        self.updateGeometry()
        if focused and self.field is not None:
            self.field.setFocus()
