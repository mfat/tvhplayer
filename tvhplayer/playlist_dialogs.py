"""The work of IPTV sources, and its parts of the windows: importing, choosing channels, editing, and check results.

Add Source and TV Sources start it. Every technical choice is made by
``core.playlist`` and ``core.playlist_sync``; this module runs them off the
UI thread and reports the outcome in plain words.
"""

from __future__ import annotations


from PyQt6.QtCore import QAbstractItemModel, QModelIndex, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTreeView, QVBoxLayout, QWidget

try:
    from .a11y import describe, explain
    from .core.playlist_source import chosen_plans, plan_group
except ImportError:
    from a11y import describe, explain
    from core.playlist_source import chosen_plans, plan_group


class _Task(QThread):
    """Run ``fn(task)`` on a worker thread."""

    progress = pyqtSignal(int, int)
    status = pyqtSignal(str)
    checkpoint = pyqtSignal(object)
    channels_changed = pyqtSignal()
    channels_added = pyqtSignal()
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.succeeded.emit(self._fn(self))
        except Exception as exc:  # reported to the user by the job
            self.failed.emit(exc)


BUSY = 'This playlist is being updated. Try again in a moment.'
NO_GROUP = 'No group'


def waits_for_server(name):
    return f'Saved. The channels take the changes once {name} can be reached.'


class ChannelChoiceModel(QAbstractItemModel):
    """The playlist's channels under their groups, each with a check box.

    A playlist can list a hundred thousand channels. The model keeps the
    check marks in a list and counts them as they change, so a click or a
    search never walks every row through Qt.
    """

    _GROUP = 0

    def __init__(self, plans, chosen, parent=None):
        super().__init__(parent)
        self._plans = list(plans)
        self._names = [plan.name.casefold() for plan in self._plans]
        self._checked = bytearray(1 if plan.key in chosen else 0 for plan in self._plans)
        self.checked_total = sum(self._checked)
        members = {}
        for index, plan in enumerate(self._plans):
            members.setdefault(plan_group(plan), []).append(index)
        self._groups = list(members)
        self._group_keys = [group.casefold() for group in self._groups]
        self._members = [members[group] for group in self._groups]
        self._group_checked = [sum(self._checked[index] for index in rows) for rows in self._members]
        self.flat = len(self._groups) < 2
        self._shown_groups = list(range(len(self._groups)))
        self._shown = [list(rows) for rows in self._members]
        self.needle = ''

    def filter(self, text):
        """Show only channels whose name, or whose group's name, contains ``text``."""
        needle = text.strip().casefold()
        self.beginResetModel()
        self.needle = needle
        shown_groups, shown = [], []
        for group, rows in enumerate(self._members):
            if not needle or needle in self._group_keys[group]:
                kept = list(rows)
            else:
                kept = [index for index in rows if needle in self._names[index]]
            shown.append(kept)
            if kept or self.flat:
                shown_groups.append(group)
        self._shown_groups, self._shown = shown_groups, shown
        self.endResetModel()

    def set_all(self, state, shown_only=False):
        """Check or clear every channel, or only those the search shows."""
        value = 1 if state == Qt.CheckState.Checked else 0
        groups = self._shown_groups if shown_only else range(len(self._groups))
        for group in groups:
            rows = self._shown[group] if shown_only else self._members[group]
            self._set_rows(group, rows, value)
        self._changed_everything()

    def groups_chosen(self):
        return sum(1 for count in self._group_checked if count)

    def chosen_keys(self):
        return [plan.key for plan, checked in zip(self._plans, self._checked) if checked]

    def _set_rows(self, group, rows, value):
        checked = self._checked
        change = 0
        for index in rows:
            if checked[index] != value:
                checked[index] = value
                change += 1 if value else -1
        self._group_checked[group] += change
        self.checked_total += change

    def _changed_everything(self):
        if self.flat:
            rows = self.rowCount()
            if rows:
                self.dataChanged.emit(self.index(0, 0), self.index(rows - 1, 0), [Qt.ItemDataRole.CheckStateRole])
            return
        for row, group in enumerate(self._shown_groups):
            parent = self.index(row, 0)
            self.dataChanged.emit(parent, parent, [Qt.ItemDataRole.CheckStateRole])
            children = len(self._shown[group])
            if children:
                self.dataChanged.emit(
                    self.index(0, 0, parent), self.index(children - 1, 0, parent), [Qt.ItemDataRole.CheckStateRole]
                )

    # Rows: in a flat list, the channels; otherwise groups, each with its channels.
    # A channel's internal id is its group's place in the shown groups plus one.

    def _leaf(self, index):
        if self.flat:
            return self._shown[self._shown_groups[0]][index.row()] if self._shown_groups else None
        if index.internalId() == self._GROUP:
            return None
        group = self._shown_groups[index.internalId() - 1]
        return self._shown[group][index.row()]

    def _group_of(self, index):
        if self.flat:
            return self._shown_groups[0]
        if index.internalId() == self._GROUP:
            return self._shown_groups[index.row()]
        return self._shown_groups[index.internalId() - 1]

    def index(self, row, column=0, parent=QModelIndex()):
        if column != 0 or row < 0:
            return QModelIndex()
        if not parent.isValid():
            if row >= self.rowCount():
                return QModelIndex()
            return self.createIndex(row, 0, self._GROUP)
        if self.flat or parent.internalId() != self._GROUP:
            return QModelIndex()
        if row >= len(self._shown[self._shown_groups[parent.row()]]):
            return QModelIndex()
        return self.createIndex(row, 0, parent.row() + 1)

    def parent(self, index=QModelIndex()):
        if not index.isValid() or self.flat or index.internalId() == self._GROUP:
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, self._GROUP)

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            if self.flat:
                return len(self._shown[self._shown_groups[0]]) if self._shown_groups else 0
            return len(self._shown_groups)
        if self.flat or parent.internalId() != self._GROUP or parent.column() != 0:
            return 0
        return len(self._shown[self._shown_groups[parent.row()]])

    def columnCount(self, parent=QModelIndex()):
        return 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        leaf = self._leaf(index)
        if role == Qt.ItemDataRole.DisplayRole:
            if leaf is not None:
                return self._plans[leaf].name
            group = self._group_of(index)
            return f'{self._groups[group] or NO_GROUP} ({len(self._members[group])})'
        if role == Qt.ItemDataRole.CheckStateRole:
            if leaf is not None:
                return Qt.CheckState.Checked if self._checked[leaf] else Qt.CheckState.Unchecked
            group = self._group_of(index)
            count = self._group_checked[group]
            if count == 0:
                return Qt.CheckState.Unchecked
            if count == len(self._members[group]):
                return Qt.CheckState.Checked
            return Qt.CheckState.PartiallyChecked
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole:
            return False
        state = Qt.CheckState(value) if not isinstance(value, Qt.CheckState) else value
        checked = 1 if state == Qt.CheckState.Checked else 0
        group = self._group_of(index)
        leaf = self._leaf(index)
        if leaf is not None:
            self._set_rows(group, [leaf], checked)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            if not self.flat:
                parent = index.parent()
                self.dataChanged.emit(parent, parent, [Qt.ItemDataRole.CheckStateRole])
            return True
        # A group: all of its channels, as a check box with a tristate group does.
        self._set_rows(group, self._members[group], checked)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        children = self.rowCount(index)
        if children:
            self.dataChanged.emit(
                self.index(0, 0, index), self.index(children - 1, 0, index), [Qt.ItemDataRole.CheckStateRole]
            )
        return True


# Playlists this big filter as the user stops typing, not on every key.
FILTER_AT_ONCE = 5000
FILTER_DELAY_MS = 200


class ChannelChooser(QWidget):
    """The channels of a playlist by group, each with a check box, a search, and how many are selected."""

    changed = pyqtSignal()

    def __init__(self, plans, source, parent=None, chosen=None):
        """``chosen`` are the keys selected now, when ``source`` does not say."""
        super().__init__(parent)
        self.plans = plans
        if chosen is None:
            chosen = {plan.key for plan in chosen_plans(source, plans)}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText('Search groups and channels')
        self.search_input.setClearButtonEnabled(True)
        describe(self.search_input, 'Search groups and channels')
        self.all_btn = QPushButton('Select &All')
        self.none_btn = QPushButton('Select &None')
        explain(self.all_btn, 'Tick every channel shown', 'Select all')
        explain(self.none_btn, 'Untick every channel shown', 'Select none')
        self.all_btn.clicked.connect(lambda: self._select_shown(Qt.CheckState.Checked))
        self.none_btn.clicked.connect(lambda: self._select_shown(Qt.CheckState.Unchecked))
        row.addWidget(self.search_input, 1)
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        layout.addLayout(row)

        self.model = ChannelChoiceModel(plans, chosen, self)
        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setModel(self.model)
        if self.model.flat:
            self.tree.setRootIsDecorated(False)
        describe(self.tree, 'Channels', 'Channels of the playlist by group. Selected channels are added.')
        layout.addWidget(self.tree, 1)
        self.count_label = QLabel()
        layout.addWidget(self.count_label)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DELAY_MS if len(plans) > FILTER_AT_ONCE else 0)
        self._filter_timer.timeout.connect(self._apply_filter)
        self.search_input.textChanged.connect(lambda _text: self._filter_timer.start())
        self.model.dataChanged.connect(lambda *_args: self._count())
        self._count()

    def _apply_filter(self):
        self._filter_timer.stop()
        self.model.filter(self.search_input.text())
        if self.model.needle and not self.model.flat:
            self.tree.expandAll()

    def _select_shown(self, state):
        # A search still waiting to run decides what is shown.
        if self._filter_timer.isActive():
            self._apply_filter()
        self.model.set_all(state, shown_only=bool(self.search_input.text().strip()))
        self._count()

    def _count(self):
        selected, groups = self.model.checked_total, self.model.groups_chosen()
        if not selected:
            text = 'Select at least one channel.'
        else:
            text = channel_count(selected)
            if not self.model.flat:
                text += f" in {group_count(groups)}"
        self.count_label.setText(text)
        self.changed.emit()

    def any_chosen(self):
        return self.model.checked_total > 0

    def chosen_keys(self):
        return self.model.chosen_keys()


def channel_count(count):
    return '1 channel' if count == 1 else f'{count:,} channels'


def skipped_words(count):
    """That a playlist has channels only a server may play."""
    return f'{channel_count(count)} {"is" if count == 1 else "are"} of a kind TVHplayer cannot play without a server'


def group_count(count):
    return '1 group' if count == 1 else f'{count:,} groups'


def found_text(name, plans):
    """What a playlist holds, above the choice of its channels."""
    groups = len({plan_group(plan) for plan in plans})
    text = f'{name} has {channel_count(len(plans))}'
    return f'{text} in {group_count(groups)}.' if groups > 1 else f'{text}.'


def counted(number, one, many):
    return f'1 {one}' if number == 1 else f'{number:,} {many}'


def media_words(media):
    """``340 movies · 19 series (271 episodes)``: what a source has beside channels, or ''."""
    parts = []
    if media is not None and media.movies.shown:
        parts.append(counted(media.movies.items, 'movie', 'movies'))
    if media is not None and media.series.shown:
        series = media.series
        # An account lists a show's episodes when it is opened; then only the shows are counted.
        episodes = '' if series.lazy else f" ({counted(series.playable, 'episode', 'episodes')})"
        parts.append((f'{series.items:,} series' if series.items else '') + episodes if series.items
                     else counted(series.playable, 'episode', 'episodes'))
    return ' · '.join(parts)


def show_skipped(parent, skipped, more=0):
    """``more`` is how many there are beside those listed."""
    lines = '\n'.join(f'{entry.name or "(no name)"}: {entry.reason}' for entry in skipped)
    if more:
        lines += f'\nand {more:,} more'
    box = QMessageBox(parent)
    box.setWindowTitle('Channels not added')
    box.setText('These playlist entries could not be added or are not working right now.')
    box.setDetailedText(lines)
    box.exec()


CHECK_HINT = 'Channels were imported successfully. You can close this window now; checking goes on in background.'
