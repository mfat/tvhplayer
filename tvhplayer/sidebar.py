"""The left side of the main window: the buttons of its views, and the list of channel groups."""

import re

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QListView, QListWidget, QMenu, QStyle, QStyledItemDelegate, QStyleOption,
    QStyleOptionViewItem, QVBoxLayout, QWidget,
)

try:
    from . import ui_theme
    from .a11y import describe, keys_text
    from .catalog_view import RECENTS
    from .player_bar import IconToolButton
except ImportError:
    import ui_theme
    from a11y import describe, keys_text
    from catalog_view import RECENTS
    from player_bar import IconToolButton

VIEW_CHANNELS = 'channels'
VIEW_GUIDE = 'guide'
VIEW_RECORDINGS = 'recordings'
# Shown only for a source that has them.
VIEW_MOVIES = 'movies'
VIEW_SERIES = 'series'
MEDIA_VIEWS = (VIEW_MOVIES, VIEW_SERIES)

_COUNT = re.compile(r' \([\d,]+\)$')


class ViewButton(IconToolButton):
    """Only its icon, on the color of a selected row when its view is shown."""

    def _ink_when_on(self):
        # On that color, which can be as dark as the usual ink.
        return ui_theme.color('selected_ink') if ui_theme.is_active() else super()._ink_when_on()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette, box = self.palette(), QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            fill = ui_theme.color('selected') if ui_theme.is_active() else palette.highlight().color()
        else:
            fill = palette.color(QPalette.ColorRole.ButtonText)
            fill.setAlpha(24 if self.underMouse() and self.isEnabled() else 0)
        painter.setBrush(fill)
        focused = self.hasFocus() and self.window().isActiveWindow()
        painter.setPen(QPen(palette.highlight().color(), 2) if focused else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(box, 4, 4)
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self.icon().paint(painter, QRect(QPoint(0, 0), self.iconSize()).translated(
            (self.width() - self.iconSize().width()) // 2, (self.height() - self.iconSize().height()) // 2),
            mode=mode, state=QIcon.State.On if self.isChecked() else QIcon.State.Off)


class ViewRail(QWidget):
    """One button for each view, down the left edge, and Settings at its foot. The checked one is the view shown."""

    chosen = pyqtSignal(str)
    settings_clicked = pyqtSignal()

    def __init__(self, icons_dir, parent=None):
        super().__init__(parent)
        self.setAccessibleName("Views")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._group = QButtonGroup(self)
        self.buttons = {}
        for view, name, icon, key in (
            (VIEW_CHANNELS, "Channels", 'view_channels.svg', ''),
            (VIEW_MOVIES, "Movies", 'view_movies.svg', ''),
            (VIEW_SERIES, "Series", 'view_series.svg', ''),
            (VIEW_GUIDE, "Program Guide", 'event_note.svg', "Ctrl+G"),
            (VIEW_RECORDINGS, "Recordings", 'view_recordings.svg', ''),
        ):
            button = self._button(icons_dir / icon, name, key)
            button.setCheckable(True)
            button.fill_when_on()
            button.clicked.connect(lambda _checked, view=view: self.chosen.emit(view))
            self._group.addButton(button)
            self.buttons[view] = button
            layout.addWidget(button)
            if view in MEDIA_VIEWS:
                button.hide()
        layout.addStretch(1)
        self.settings_btn = self._button(icons_dir / 'settings.svg', "Settings", "Ctrl+,")
        self.settings_btn.clicked.connect(lambda _checked: self.settings_clicked.emit())
        layout.addWidget(self.settings_btn)
        self.show_view(VIEW_CHANNELS)

    @staticmethod
    def _button(icon, name, key):
        button = ViewButton(icon, 22)
        button.setFixedSize(38, 38)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        describe(button, name)
        button.setToolTip(keys_text(f"{name} ({key})") if key else name)
        return button

    def show_view(self, view):
        self.buttons[view].setChecked(True)

    def set_available(self, view, on):
        """Whether the selected source has movies, or series."""
        self.buttons[view].setVisible(on)


class GroupDelegate(QStyledItemDelegate):
    """A group's name without its number of channels, which is in the tooltip."""

    HEIGHT = 30
    GAP = 2
    INDENT = 8

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.text = _COUNT.sub('', option.text)

    def sizeHint(self, option, index):
        return QSize(0, max(self.HEIGHT, option.fontMetrics.height() + 8) + self.GAP)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.rect = opt.rect.adjusted(0, 0, 0, -self.GAP)
        name, opt.text = opt.text, ''
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        # The style draws the row, and the name goes further in than it would put it.
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        chosen = bool(opt.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(opt.palette.color(QPalette.ColorRole.HighlightedText if chosen else QPalette.ColorRole.Text))
        room = opt.rect.adjusted(self.INDENT, 0, -4, 0)
        painter.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         opt.fontMetrics.elidedText(name, Qt.TextElideMode.ElideRight, room.width()))
        painter.restore()


class ChosenWidth:
    """A list whose width is chosen with the GroupEdge beside it."""

    # What a chosen width is kept within.
    LEAST, MOST = 60, 400
    # 0 is as wide as the list is by itself.
    chosen_width = 0
    _natural = 0

    def choose_width(self, width):
        """Keep the list ``width`` wide, or with 0 as wide as it is by itself."""
        self.chosen_width = max(self.LEAST, min(self.MOST, width)) if width else 0
        self._apply_width()

    def _apply_width(self):
        self.setFixedWidth(self.chosen_width or self._natural)


class SideList(ChosenWidth, QListWidget):
    """Categories or seasons, beside what is in them. Gives way in a narrow pane."""

    def __init__(self, natural, parent=None):
        super().__init__(parent)
        self._natural, self._room = natural, self.MOST
        self._apply_width()

    def fit(self, pane):
        """Leave the other list its room in a pane ``pane`` wide; the chosen width returns with the space."""
        self._room = max(self.LEAST, pane - GroupEdge.WIDTH - GroupEdge.ROOM)
        self._apply_width()

    def _apply_width(self):
        self.setFixedWidth(min(self.chosen_width or self._natural, self._room))


class GroupList(ChosenWidth, QListView):
    """The channel groups. ``combo``, which is never shown, holds them and the chosen one."""

    WIDTH = 104
    # Many playlists begin their groups' names alike, such as with a country.
    WIDEST = 190
    clear_recents = pyqtSignal()
    # Enough to know how long the names are; a playlist can have thousands.
    MEASURED = 200

    def __init__(self, combo, parent=None, chosen_width=0):
        super().__init__(parent)
        self._combo = combo
        self._fitted = None
        self._natural = self.WIDTH
        # 0 is as wide as the names need.
        self.chosen_width = chosen_width
        self.setObjectName('channelGroups')
        self.setItemDelegate(GroupDelegate(self))
        # A playlist can have thousands of groups: only those in view are measured.
        self.setUniformItemSizes(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        describe(self, "Groups", "Show only the channels in one group.")
        self.setMouseTracking(True)
        self.entered.connect(lambda index: self.setToolTip(str(index.data() or '')))
        combo.currentIndexChanged.connect(lambda _row: self.follow())
        self.follow()

    def follow(self):
        """Show the combo's groups and choice. Call after either changed with its signals blocked."""
        model = self._combo.model()
        if self.model() is not model:
            self.setModel(model)
            self.selectionModel().currentChanged.connect(self._chosen)
        self._fit()
        index = model.index(self._combo.currentIndex(), 0)
        if index != self.currentIndex():
            self.setCurrentIndex(index)

    def _fit(self):
        """As wide as the longest name, within bounds, and the same again only when the groups are others."""
        model, metrics = self._combo.model(), self.fontMetrics()
        names = [_COUNT.sub('', str(model.index(row, 0).data() or '')) for row in range(min(model.rowCount(), self.MEASURED))]
        if names == self._fitted:
            return
        self._fitted = names
        longest = max((metrics.horizontalAdvance(name) for name in names), default=0)
        room = 28 + self.verticalScrollBar().sizeHint().width()
        self._natural = max(self.WIDTH, min(self.WIDEST, longest + room))
        self._apply_width()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and self.model() is not None:
            self._fitted = None
            self._fit()

    def contextMenuEvent(self, event):
        index = self.currentIndex() if event.reason() == event.Reason.Keyboard else self.indexAt(event.pos())
        if index.isValid() and index.data(Qt.ItemDataRole.UserRole) == RECENTS:
            menu = QMenu(self)
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            menu.addAction("Clear Recents").triggered.connect(lambda: self.clear_recents.emit())
            at = self.visualRect(index).bottomLeft() if event.reason() == event.Reason.Keyboard else event.pos()
            menu.popup(self.viewport().mapToGlobal(at))

    def _chosen(self, index, _old):
        # While the groups are filled in, rows come and go: that is no choice.
        if index.isValid() and not self._combo.signalsBlocked():
            self._combo.setCurrentIndex(index.row())


class GroupEdge(QWidget):
    """Between a list of groups and what is in them: drag it, or use the arrow keys, to resize the groups."""

    WIDTH = 6
    STEP = 10
    # What stays for the other list. Long names take 190 by themselves, and the pane can be about 310.
    ROOM = 112

    changed = pyqtSignal(int)

    def __init__(self, groups, parent=None, name="groups"):
        super().__init__(parent)
        self._groups, self._from, self._most = groups, None, 0
        self.setFixedWidth(self.WIDTH)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("Drag to resize. Double-click to fit the names.")
        describe(self, f"Resize {name}", f"Drag left or right, or use the arrow keys, to resize the list of {name}.")

    def _limit(self):
        """The widest the groups may get. Never less than they are: dragging right must not make them narrower."""
        return max(self.parentWidget().width() - self.WIDTH - self.ROOM, self._groups.width())

    def _resize(self, width, most):
        self._groups.choose_width(max(self._groups.LEAST, min(width, most)))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._from, self._most = event.globalPosition().x() - self._groups.width(), self._limit()
            self.update()

    def mouseMoveEvent(self, event):
        if self._from is not None:
            self._resize(round(event.globalPosition().x() - self._from), self._most)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._from is not None:
            self._from = None
            self.update()
            self.changed.emit(self._groups.chosen_width)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = None
            self._groups.choose_width(0)
            self.changed.emit(0)

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -self.STEP, Qt.Key.Key_Right: self.STEP}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        self._resize(self._groups.width() + step, self._limit())
        self.changed.emit(self._groups.chosen_width)

    def paintEvent(self, _event):
        option = QStyleOption()
        option.initFrom(self)
        option.state |= QStyle.StateFlag.State_Horizontal
        if self._from is not None or self.hasFocus():
            option.state |= QStyle.StateFlag.State_Sunken
        self.style().drawControl(QStyle.ControlElement.CE_Splitter, option, QPainter(self), self)
