"""The left side of the main window: the buttons of its views, and the list of channel groups."""

import re

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QListView, QStyledItemDelegate, QVBoxLayout, QWidget,
)

try:
    from .a11y import describe, keys_text
    from .player_bar import IconToolButton
except ImportError:
    from a11y import describe, keys_text
    from player_bar import IconToolButton

VIEW_CHANNELS = 'channels'
VIEW_GUIDE = 'guide'
VIEW_RECORDINGS = 'recordings'

_COUNT = re.compile(r' \([\d,]+\)$')


class ViewRail(QWidget):
    """One button for each view, down the left edge. The checked one is the view shown."""

    chosen = pyqtSignal(str)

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
            (VIEW_GUIDE, "Program Guide", 'event_note.svg', "Ctrl+G"),
            (VIEW_RECORDINGS, "Recordings", 'view_recordings.svg', ''),
        ):
            button = IconToolButton(icons_dir / icon, 22)
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setFixedSize(38, 38)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            describe(button, name)
            button.setToolTip(keys_text(f"{name} ({key})") if key else name)
            button.clicked.connect(lambda _checked, view=view: self.chosen.emit(view))
            self._group.addButton(button)
            self.buttons[view] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.show_view(VIEW_CHANNELS)

    def show_view(self, view):
        self.buttons[view].setChecked(True)


class _GroupDelegate(QStyledItemDelegate):
    """A group's name without its number of channels, which is in the tooltip."""

    HEIGHT = 30

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.text = _COUNT.sub('', option.text)

    def sizeHint(self, option, index):
        return QSize(0, max(self.HEIGHT, option.fontMetrics.height() + 8))


class GroupList(QListView):
    """The channel groups. ``combo``, which is never shown, holds them and the chosen one."""

    WIDTH = 104

    def __init__(self, combo, parent=None):
        super().__init__(parent)
        self._combo = combo
        self.setObjectName('channelGroups')
        self.setItemDelegate(_GroupDelegate(self))
        # A playlist can have thousands of groups: only those in view are measured.
        self.setUniformItemSizes(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedWidth(max(self.WIDTH, self.fontMetrics().averageCharWidth() * 14))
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
        index = model.index(self._combo.currentIndex(), 0)
        if index != self.currentIndex():
            self.setCurrentIndex(index)

    def _chosen(self, index, _old):
        # While the groups are filled in, rows come and go: that is no choice.
        if index.isValid() and not self._combo.signalsBlocked():
            self._combo.setCurrentIndex(index.row())
