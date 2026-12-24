"""A bounded page cache for ChannelTableModel. Only its reader touches SQLite."""

import threading
from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, pyqtSignal

try:
    from .core.iptv_catalog import PAGE_SIZE
except ImportError:
    from core.iptv_catalog import PAGE_SIZE


FAVORITES = 'favorites'


class CatalogGroups(QAbstractListModel):
    """Every channel, the favorites, then the playlist's groups. Only visible rows are formatted."""

    first_group = 2

    def __init__(self, catalog, favorites, parent):
        super().__init__(parent)
        self.catalog = catalog
        self._favorites = favorites

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.first_group + len(self.catalog.tags)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        group = row - self.first_group + 1
        if role == Qt.ItemDataRole.UserRole:
            return str(group) if group > 0 else FAVORITES if row else ''
        if role == Qt.ItemDataRole.DisplayRole:
            if not row:
                return 'All channels'
            if group < 1:
                return f'Favorites ({self._favorites})'
            return f'{self.catalog.tags[group-1].name} ({self.catalog.counts[group]})'
        return None

    def set_favorites(self, count):
        self._favorites = count
        self.dataChanged.emit(self.index(1), self.index(1))

    def row_of(self, name):
        """The row of a saved choice: a group's name, FAVORITES or nothing."""
        if name == FAVORITES:
            return 1
        group = self.catalog.group_ids.get(name, 0)
        return group + self.first_group - 1 if group else 0


class CatalogPages(QObject):
    ready = pyqtSignal(object, int, object, object)
    failed = pyqtSignal(object, str)
    capacity = 12

    def __init__(self, catalog):
        super().__init__()
        self.catalog = catalog
        self.query = None
        self.pages = OrderedDict()
        self.pending = OrderedDict()
        self.condition = threading.Condition()
        self.cancel = threading.Event()
        self.closed = False
        threading.Thread(target=self._run, name='playlist-pages', daemon=True).start()

    def close(self):
        with self.condition:
            self.closed = True
            self.cancel.set()
            self.condition.notify()

    def select(self, query):
        if query == self.query:
            return
        with self.condition:
            self.cancel.set()
            self.cancel = threading.Event()
            self.query = query
            self.pending.clear()
            self.pending[0] = None
            self.condition.notify()

    def request(self, row):
        start = row // PAGE_SIZE * PAGE_SIZE
        if start in self.pages:
            self.pages.move_to_end(start)
            return
        with self.condition:
            if start not in self.pending and not self.closed:
                if len(self.pending) >= self.capacity:
                    self.pending.popitem(last=False)
                self.pending[start] = None
                self.condition.notify()

    def _run(self):
        try:
            with self.catalog.open() as db:
                self._read(db)
        except Exception as error:
            if not self.closed:
                self.failed.emit(self.cancel, str(error))

    def _read(self, db):
        revision = self.catalog.revision
        active = None
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending)
                if self.closed:
                    return
                start, _ = self.pending.popitem(last=False)
                token = self.cancel
                text, group, order, descending = self.query
            try:
                # The keys of the favorites, or a group's number.
                chosen = isinstance(group, tuple)
                selected = bool(text or order or chosen)
                count = None
                if active is not token:
                    if text and not order and not chosen:
                        # Return matches before counting a common search term.
                        first = db.page(revision, group=group, text=text, cancelled=token.is_set)
                        self.ready.emit(token, 0, len(first), [channel for _, channel in first])
                        if len(first) < PAGE_SIZE:
                            continue
                    if selected:
                        count = db.select(revision, text, group, order, descending, token.is_set)
                    else:
                        count = self.catalog.counts[group] if group else self.catalog.size
                    active = token
                rows = db.page(revision, start, group=group, selected=selected, cancelled=token.is_set)
                if not token.is_set():
                    self.ready.emit(token, start, count, [channel for _, channel in rows])
            except Exception as error:
                if not token.is_set():
                    self.failed.emit(token, str(error))
                    return
