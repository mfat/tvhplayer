"""A bounded page cache for ChannelTableModel. Only its reader touches SQLite."""

import threading
from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, pyqtSignal

try:
    from .core.iptv_catalog import PAGE_SIZE
except ImportError:
    from core.iptv_catalog import PAGE_SIZE


class CatalogGroups(QAbstractListModel):
    """Keep group names in the worker result and format only visible rows."""

    def __init__(self, playlist, parent):
        super().__init__(parent)
        self.playlist = playlist

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 1 + len(self.playlist.tags)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if role == Qt.ItemDataRole.UserRole:
            return str(row) if row else ''
        if role == Qt.ItemDataRole.DisplayRole:
            if not row:
                return 'All channels'
            return f'{self.playlist.tags[row-1].name} ({self.playlist.counts[row]})'
        return None


class CatalogPages(QObject):
    ready = pyqtSignal(object, int, object, object)
    failed = pyqtSignal(object, str)
    capacity = 12

    def __init__(self, playlist, first):
        super().__init__()
        self.playlist = playlist
        self.first = first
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
            with self.playlist.open() as db:
                self._read(db)
        except Exception as error:
            if not self.closed:
                self.failed.emit(self.cancel, str(error))

    def _read(self, db):
        revision = self.playlist.revision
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
                selected = bool(text or order)
                count = None
                if active is not token:
                    if text and not order:
                        # Return matches before counting a common search term.
                        first = db.page(revision, group=group, text=text, cancelled=token.is_set)
                        self.ready.emit(token, 0, len(first), [channel for _, channel in first])
                        if len(first) < PAGE_SIZE:
                            continue
                    if selected:
                        count = db.select(revision, text, group, order, descending, token.is_set)
                    else:
                        count = self.playlist.counts[group] if group else self.playlist.size
                    active = token
                rows = db.page(revision, start, group=group, selected=selected, cancelled=token.is_set)
                if not token.is_set():
                    self.ready.emit(token, start, count, [channel for _, channel in rows])
            except Exception as error:
                if not token.is_set():
                    self.failed.emit(token, str(error))
                    return
