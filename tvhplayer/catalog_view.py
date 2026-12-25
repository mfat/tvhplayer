"""A bounded page cache for ChannelTableModel. Only its reader touches SQLite."""

import logging
import threading
from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, QTimer, pyqtSignal

try:
    from .core.iptv_catalog import PAGE_SIZE
except ImportError:
    from core.iptv_catalog import PAGE_SIZE


log = logging.getLogger(__name__)

FAVORITES = 'favorites'
RECENTS = 'recents'
# Where the groups that every source has are in the list; those of the source follow.
ROW_FAVORITES, ROW_RECENTS, ROW_ALL = range(3)


class CatalogGroups(QAbstractListModel):
    """The favorites, the recent channels, every channel, then the playlist's groups. Only visible rows are formatted."""

    first_group = 3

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
        # A group whose channels were all left out is not among them, so its number is not its place.
        tag = self.catalog.tags[row - self.first_group] if row >= self.first_group else None
        if role == Qt.ItemDataRole.UserRole:
            return tag.uuid if tag is not None else (FAVORITES, RECENTS, '')[row]
        if role == Qt.ItemDataRole.DisplayRole:
            if tag is None:
                return (f'Favorites ({self._favorites})', 'Recents', 'All channels')[row]
            return f'{tag.name} ({self.catalog.counts[int(tag.uuid)]})'
        return None

    def set_favorites(self, count):
        self._favorites = count
        self.dataChanged.emit(self.index(ROW_FAVORITES), self.index(ROW_FAVORITES))

    def row_of(self, name):
        """The row of a saved choice: a group's name, FAVORITES, RECENTS or nothing."""
        if name in (FAVORITES, RECENTS):
            return ROW_FAVORITES if name == FAVORITES else ROW_RECENTS
        if name not in self.catalog.group_ids:
            return ROW_ALL
        return next((row for row, tag in enumerate(self.catalog.tags, self.first_group) if tag.name == name), ROW_ALL)


class CatalogPages(QObject):
    ready = pyqtSignal(object, int, object, object)
    failed = pyqtSignal(object, str)
    # The request, the row as Catalog.find gives it, and what went wrong.
    located = pyqtSignal(object, object, str)
    capacity = 12

    def __init__(self, catalog, showing=None):
        super().__init__()
        self.catalog = catalog
        # showing(text, cancelled) gives the keys of the channels with such a programme on now or next.
        self.showing = showing
        self._shown = None, ()
        self.query = None
        self.pages = OrderedDict()
        self.pending = OrderedDict()
        self.condition = threading.Condition()
        self.cancel = threading.Event()
        self.closed = False
        # The one channel to look for, and why the reader ended, if it did.
        self.wanted = None
        self.error = ''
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
            self.wanted = None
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

    def locate(self, uuid):
        """Look for a channel's row in the current query, in place of the last one looked for.

        Returns the request ``located`` answers. Its first part is set once the
        query changed or the list closed, and then no answer counts.
        """
        with self.condition:
            request = self.cancel, uuid
            if self.error:
                # Later, as any other answer: the caller does not have the request yet.
                error = self.error
                QTimer.singleShot(0, lambda: self.located.emit(request, None, error))
            else:
                self.wanted = request
                self.condition.notify()
        return request

    def _ended(self, error):
        with self.condition:
            self.error = error
            wanted, self.wanted = self.wanted, None
        if wanted is not None and not self.closed:
            self.located.emit(wanted, None, error)

    def _run(self):
        try:
            with self.catalog.open() as db:
                self._read(db)
        except Exception as error:
            if not self.closed:
                self.failed.emit(self.cancel, str(error))
                self._ended(str(error))

    def _channels_showing(self, token, text):
        """Found once for a search. Without the guide, the names found still count."""
        if self._shown[0] is not token:
            keys = ()
            if self.showing is not None and len(text.strip()) >= 2:
                try:
                    keys = self.showing(text.strip(), token.is_set)
                except Exception as error:
                    if not token.is_set():
                        log.warning('The programmes could not be searched: %s', error)
            self._shown = token, keys
        return self._shown[1]

    def _read(self, db):
        revision = self.catalog.revision
        active = None
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending or self.wanted)
                if self.closed:
                    return
                # Pages first: the list knows its length before a row in it is named.
                start = wanted = None
                if self.pending:
                    start, _ = self.pending.popitem(last=False)
                else:
                    wanted, self.wanted = self.wanted, None
                token = self.cancel
                text, group, order, descending = self.query
            try:
                # The keys of the favorite or recent channels, or a group's number.
                chosen = isinstance(group, tuple)
                selected = bool(text or order or chosen or getattr(self.catalog, 'filtered', False))
                count = None
                if active is not token:
                    if wanted is None and text and not order and not chosen:
                        # Return matches before counting a common search term.
                        first = db.page(revision, group=group, text=text, cancelled=token.is_set)
                        self.ready.emit(token, 0, len(first), [channel for _, channel in first])
                        if len(first) < PAGE_SIZE and not self._channels_showing(token, text):
                            continue
                    if selected:
                        count = db.select(revision, text, group, order, descending, token.is_set,
                                          self._channels_showing(token, text) if text else ())
                    else:
                        count = self.catalog.counts[group] if group else self.catalog.size
                    active = token
                if wanted is not None:
                    row = db.find(revision, wanted[1], group=group, selected=selected, cancelled=token.is_set)
                    if not token.is_set():
                        self.located.emit(wanted, row, '')
                    continue
                rows = db.page(revision, start, group=group, selected=selected, cancelled=token.is_set)
                if not token.is_set():
                    self.ready.emit(token, start, count, [channel for _, channel in rows])
            except Exception as error:
                if token.is_set():
                    continue
                if wanted is not None:
                    self.located.emit(wanted, None, str(error))
                    continue
                self.failed.emit(token, str(error))
                self._ended(str(error))
                return
