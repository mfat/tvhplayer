"""The networks of a TVHeadend server in TV Sources, and the page of each.

A network is what Tvheadend gets channels from: an antenna, a cable, a satellite
or a playlist. The code calls it a source.
"""

from __future__ import annotations


from PyQt6.QtCore import QPointF, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast
    from .source_widgets import _Title
    from .source_widgets import LOGO_BLUE, SOURCE_ICONS, SourceIcon, card, clear_layout
    from .core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from .player_bar import file_icon
    from .source_pages import IDLE_COLOR, NEWS_COLOR, WheelGuard
    from .two_line_list import STATUS_ROLE, smaller_font, StatusDot
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast
    from source_widgets import _Title
    from source_widgets import LOGO_BLUE, SOURCE_ICONS, SourceIcon, card, clear_layout
    from core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from player_bar import file_icon
    from source_pages import IDLE_COLOR, NEWS_COLOR, WheelGuard
    from two_line_list import STATUS_ROLE, smaller_font, StatusDot

DOT_ROLE = STATUS_ROLE + 1
KIND_ROLE = STATUS_ROLE + 2
TYPE_ROLE = STATUS_ROLE + 3
KIND_WORDS = {'aerial': 'Antenna', 'cable': 'Cable', 'satellite': 'Satellite', 'iptv': 'IPTV', 'playlist': 'IPTV'}
ACCOUNT_COLORS = {'ended': '#dc2626', 'blocked': '#dc2626', 'soon': NEWS_COLOR}
REMOVED_SERVERS = 'Removed servers'


class SourceDelegate(QStyledItemDelegate):
    """A source: its icon, its name over a smaller line, and at the end its type, a dot for its state and an arrow."""

    ICON, DOT, ARROW = 22, 10, 6

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self._folder = folder
        self._icons = {}

    def _icon(self, kind, ink, selected):
        key = (kind, ink.name(), selected)
        if key not in self._icons:
            self._icons[key] = file_icon(f'{self._folder}/{SOURCE_ICONS[kind]}', ink.name(), self.ICON,
                                         recolor=LOGO_BLUE if selected else '')
        return self._icons[key]

    def sizeHint(self, option, index):
        height = QFontMetrics(option.font).height() + QFontMetrics(smaller_font(option.font)).height() + 12
        return QSize(super().sizeHint(option, index).width(), max(height, self.ICON + 12))

    def _parts(self, index):
        """The line under the name, and what stands at the end of the row."""
        return index.data(STATUS_ROLE) or '', index.data(TYPE_ROLE) or ''

    def _draw_arrow(self, painter, ink, rect):
        """Draw it at the end of ``rect``, and take its room away."""
        tip, middle = rect.right(), rect.center().y()
        painter.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline([QPointF(tip - self.ARROW, middle - self.ARROW), QPointF(tip, middle),
                              QPointF(tip - self.ARROW, middle + self.ARROW)])
        rect.adjust(0, 0, -self.ARROW - 12, 0)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name = opt.text
        status, kind = self._parts(index)
        opt.text = ''
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        palette = opt.palette
        ink = palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        dim = ink if selected or prefers_high_contrast() else palette.color(QPalette.ColorRole.PlaceholderText)
        rect = opt.rect.adjusted(12, 0, -12, 0)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = rect.center().y()
        self._icon(index.data(KIND_ROLE) or 'iptv', ink, selected).paint(
            painter, QRect(rect.left(), middle - self.ICON // 2, self.ICON, self.ICON))
        self._draw_arrow(painter, ink, rect)
        # On the color of a selected row the dot alone is hard to see.
        painter.setPen(QPen(ink, 1.5) if selected else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(index.data(DOT_ROLE) or IDLE_COLOR))
        painter.drawEllipse(rect.right() - self.DOT, middle - self.DOT // 2, self.DOT, self.DOT)
        rect.adjust(self.ICON + 12, 0, -self.DOT - 12, 0)
        small_font = smaller_font(opt.font)
        above, below = QFontMetrics(opt.font), QFontMetrics(small_font)
        if kind:
            painter.setFont(small_font)
            painter.setPen(dim)
            painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, kind)
            rect.adjust(0, 0, -below.horizontalAdvance(kind) - 16, 0)
        top = rect.top() + (rect.height() - above.height() - below.height()) // 2
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for font, metrics, color, text, y in ((opt.font, above, ink, name, top),
                                              (small_font, below, dim, status, top + above.height())):
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(QRect(rect.left(), y, rect.width(), metrics.height()), align,
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))
        painter.restore()


class TvSourceDelegate(SourceDelegate):
    """A row of TV Sources: its icon, its name over its type and state, and a dot. The page is beside the list, so no arrow."""

    def _parts(self, index):
        kind, status = index.data(TYPE_ROLE) or '', index.data(STATUS_ROLE) or ''
        return ' · '.join(filter(None, (kind, status))), ''

    def _draw_arrow(self, painter, ink, rect):
        pass


class _PageTitle(_Title):
    """The name of a source, cut short when there is no room for it. A click on it, or Enter, is to change it."""

    clicked = pyqtSignal()
    MARGIN = 6

    def __init__(self, text):
        super().__init__(text)
        self._can_rename = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_can_rename(self, on):
        if on == self._can_rename:
            return
        self._can_rename = on
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if on else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor if on else Qt.CursorShape.ArrowCursor)
        self.setAccessibleDescription('Press Enter to rename' if on else '')
        self.update()

    def sizeHint(self):
        size = super().sizeHint()
        # As tall as the field that takes its place, so nothing below moves.
        return QSize(size.width() + 2 * self.MARGIN, size.height() + 6)

    def minimumSizeHint(self):
        return QSize(60, self.sizeHint().height())

    def mouseReleaseEvent(self, event):
        if self._can_rename and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event):
        if self._can_rename and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        if self._can_rename and (self.underMouse() or self.hasFocus()):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(ink if self.hasFocus() else Qt.PenStyle.NoPen)
            fill = QColor(ink)
            fill.setAlpha(20)
            painter.setBrush(fill)
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
        painter.setPen(ink)
        painter.setFont(self.font())
        room = self.rect().adjusted(self.MARGIN, 0, -self.MARGIN, 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room.width())
        painter.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class _TitleEdit(QLineEdit):
    """The name while it is changed, in the place of the title. ``ended`` says whether to keep it."""

    ended = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.setMaxLength(100)
        describe(self, 'Name', 'Press Enter to keep it, or Escape to leave it as it was.')

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            # Here Escape means no, not to close the window.
            self.ended.emit(event.key() != Qt.Key.Key_Escape)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self.ended.emit(True)


class SourceHeader(QWidget):
    """The top of a page in TV Sources: icon, name, type and state, and what can be done with it.

    A click on the name changes it, where ``show_name`` allows that; ``renamed`` has the new one.
    """

    rename_started = pyqtSignal()
    renamed = pyqtSignal(str)

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self._folder = folder
        # What the field for the name says when it is emptied.
        self.usual_name = ''
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        tile, self._icon_box = card()
        tile.setFixedSize(46, 46)
        self._icon_box.setContentsMargins(0, 0, 0, 0)
        row.addWidget(tile)
        words = QVBoxLayout()
        words.setSpacing(0)
        line = QHBoxLayout()
        line.setSpacing(10)
        self.title = _PageTitle('')
        self.title.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.title.clicked.connect(self._start_rename)
        self.title_edit = _TitleEdit()
        self.title_edit.ended.connect(self._end_rename)
        self.title_edit.hide()
        self.type_label = QLabel('')
        self.type_label.setObjectName('rowDesc')
        line.addWidget(self.title)
        line.addWidget(self.title_edit, 1)
        line.addWidget(self.type_label)
        line.addStretch(1)
        words.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.dot_label, self.state_label = StatusDot(), QLabel('')
        self.state_label.setTextFormat(Qt.TextFormat.PlainText)
        self.state_label.setMinimumWidth(1)
        line.addWidget(self.dot_label)
        line.addWidget(self.state_label, 1)
        words.addLayout(line)
        row.addLayout(words, 1)

    def add_buttons(self, *buttons):
        for button in buttons:
            self.layout().addWidget(button)

    def set_icon(self, name, words):
        clear_layout(self._icon_box)
        self._icon_box.addWidget(SourceIcon(self._folder, name, words), 0, Qt.AlignmentFlag.AlignCenter)

    def show_name(self, name, can_rename=False):
        self.title.setText(name)
        self.title.setAccessibleName(name)
        self.title.set_can_rename(can_rename)
        cut = self.title.fontMetrics().horizontalAdvance(name) > self.title.width()
        self.title.setToolTip('\n'.join(([name] if cut else []) + (['Click to rename'] if can_rename else [])))

    def show_state(self, name, kind, color, words, can_rename=False):
        self.show_name(name, can_rename)
        self.type_label.setText(kind)
        self.dot_label.set_color(color)
        if self.state_label.text() != words:
            announce_label(self.state_label, words)

    def show_edit(self, on):
        self.title_edit.setVisible(on)
        self.title.setVisible(not on)
        self.type_label.setVisible(not on)

    def _start_rename(self):
        self.rename_started.emit()
        self.title_edit.setFont(self.title.font())
        self.title_edit.setFixedHeight(self.title.height())
        self.title_edit.setText(self.title.text())
        self.title_edit.setPlaceholderText(self.usual_name)
        self.show_edit(True)
        self.title_edit.setFocus()
        self.title_edit.selectAll()

    def _end_rename(self, keep):
        if self.title_edit.isHidden():
            # Hiding it takes its focus, which ends it once more.
            return
        name = ' '.join(self.title_edit.text().split())
        focused = self.title_edit.hasFocus()
        self.show_edit(False)
        if focused:
            self.title.setFocus()
        if keep:
            self.renamed.emit(name)


class LanguageChoices(QWidget):
    """The languages of sound and subtitles for the channels of one source. Taken at once.

    ``show_source`` gets a server's settings, or those of a playlist from the main window's ``playlist_languages``.
    """

    changed = pyqtSignal()

    def __init__(self, host, stacked=False, parent=None):
        super().__init__(parent)
        self._host, self._source = host, None
        self.audio_combo, self.subtitles_combo = QComboBox(), QComboBox()
        self._combos = {'audio_language': self.audio_combo, 'subtitle_language': self.subtitles_combo}
        if stacked:
            layout = QFormLayout(self)
            layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        else:
            layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for key, label, extra in (('audio_language', 'A&udio:', []), ('subtitle_language', 'Su&btitles:', [(SUBTITLES_OFF, 'Off')])):
            combo = self._combos[key]
            combo.addItem('Default', None)
            for code, name in [(LANGUAGE_AUTO, 'Automatic'), *extra, *language_choices()]:
                combo.addItem(name, code)
            describe(combo, description='For the channels of this source, from the next one you start.')
            combo.currentIndexChanged.connect(lambda _index, key=key: self._keep(key))
            if stacked:
                layout.addRow(buddy_label(label, combo), combo)
            else:
                # Room for the usual choice; a longer name is cut short, and whole in the list.
                combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(12)
                combo.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                layout.addWidget(buddy_label(label, combo))
                layout.addWidget(combo)
        self._wheel = WheelGuard(self)
        self._wheel.guard(self)

    def show_source(self, source):
        self._source = source
        usual = getattr(self._host, 'config', None) or {}
        for key, combo in self._combos.items():
            own = (source or {}).get(key)
            combo.blockSignals(True)
            combo.setCurrentIndex(0 if own is None else max(combo.findData(own), 0))
            combo.blockSignals(False)
            in_settings = combo.itemText(max(combo.findData(usual.get(key) or LANGUAGE_AUTO), 1))
            combo.setToolTip(f'Default: {in_settings}, as in Settings')

    def _keep(self, key):
        if self._source is not None:
            self._host.set_server_language(self._source, key, self._combos[key].currentData())
            self.changed.emit()


class _BackButton(QToolButton):
    """Goes back to what its words name."""

    def __init__(self, slot):
        super().__init__()
        self.setAutoRaise(True)
        self.setArrowType(Qt.ArrowType.LeftArrow)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self.clicked.connect(lambda: slot())

    def set_place(self, name):
        self.setText(name.replace('&', '&&'))
        explain(self, f'Back to {name}' if len(name) < 60 else 'Go back', name)


class LanguagesDialog(QDialog):
    """The languages of one source, from the Playback menu. In TV Sources they are on its page."""

    def __init__(self, host, server, parent=None):
        super().__init__(parent)
        title = f"Languages for {server.get('name') or 'the server'}"
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(16)
        self.languages = LanguageChoices(host, stacked=True)
        self.audio_combo, self.subtitles_combo = self.languages.audio_combo, self.languages.subtitles_combo
        self.languages.show_source(server)
        layout.addWidget(self.languages)
        layout.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton('&Close')
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        layout.addLayout(row)
