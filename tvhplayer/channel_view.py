"""Pieces of the channel list that are not tied to the main window.

Column positions, the table model and view, the thin progress bar under the
programme on now, and the logo loader. Logos are fetched off the UI thread
and cached on disk, so a long list fills in without holding up the window.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests
from PyQt6.QtCore import QAbstractTableModel, QEvent, QItemSelectionModel, QMimeData, QModelIndex, QObject, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPalette, QPen, QPixmap, QRegion, qGray,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
)

log = logging.getLogger(__name__)

try:
    from . import ui_theme
    from .core.channel_info import (
        COLUMN_NAME,
        COLUMN_NEXT,
        COLUMN_NOW,
        COLUMN_NUMBER,
        COLUMN_STATUS,
        COLUMN_TYPE,
        DENSITIES,
        DENSITY_COMFORTABLE,
        DENSITY_COMPACT,
        DENSITY_SPACIOUS,
        channel_key,
        progress,
    )
    from .core.channel_info import channel_sort_key
    from .catalog_view import CatalogPages
    from .core.channel_edit import number_text
    from .core.config import default_cache_dir
    from .core.proxy import configure_session
    from .core.urls import http_auth
    from .player_bar import file_icon
except ImportError:
    import ui_theme
    from core.channel_info import (
        COLUMN_NAME,
        COLUMN_NEXT,
        COLUMN_NOW,
        COLUMN_NUMBER,
        COLUMN_STATUS,
        COLUMN_TYPE,
        DENSITIES,
        DENSITY_COMFORTABLE,
        DENSITY_COMPACT,
        DENSITY_SPACIOUS,
        channel_key,
        progress,
    )
    from core.channel_info import channel_sort_key
    from catalog_view import CatalogPages
    from core.channel_edit import number_text
    from core.config import default_cache_dir
    from core.proxy import configure_session
    from core.urls import http_auth
    from player_bar import file_icon

# Logical column indices. Number, name, and status keep the places older
# code reads them from; the user can still drag them anywhere on screen.
COL_NUMBER = 0
COL_NAME = 1
COL_STATUS = 2
COL_NOW = 3
COL_NEXT = 4
COL_TYPE = 5

COLUMN_INDEX = {
    COLUMN_NUMBER: COL_NUMBER,
    COLUMN_NAME: COL_NAME,
    COLUMN_STATUS: COL_STATUS,
    COLUMN_NOW: COL_NOW,
    COLUMN_NEXT: COL_NEXT,
    COLUMN_TYPE: COL_TYPE,
}
COLUMN_KEYS = {index: key for key, index in COLUMN_INDEX.items()}
COLUMN_TITLES = {
    COL_NUMBER: 'Number',
    COL_NAME: 'Channel Name',
    COL_STATUS: 'Status',
    COL_NOW: 'Now',
    COL_NEXT: 'Next',
    COL_TYPE: 'Type',
}
# Menu labels, in menu order.
COLUMN_MENU = (
    (COLUMN_NUMBER, '&Number'),
    (COLUMN_NOW, 'N&ow Playing'),
    (COLUMN_NEXT, 'Ne&xt'),
    (COLUMN_TYPE, '&Type (Radio, HD, Encrypted)'),
    (COLUMN_STATUS, '&Status'),
)

# Share of the programme already shown, 0 to 1, on Now cells.
PROGRESS_ROLE = Qt.ItemDataRole.UserRole + 1

# Logos are fitted to the largest size a row shows and scaled down to the
# row's own. The row sizes keep this shape so names still line up.
LOGO_SIZE = QSize(56, 32)
# Room around a logo on a backing of its own.
LOGO_PAD = 3
# Logo size and the space above and below a row's contents, by row size.
DENSITY_STYLE = {
    # Room under the text for the progress bar under the programme on now.
    DENSITY_COMPACT: (QSize(28, 16), 10),
    DENSITY_COMFORTABLE: (QSize(42, 24), 12),
    DENSITY_SPACIOUS: (LOGO_SIZE, 20),
}
# The channel's logo reference, read by the logo requests for rows on screen.
LOGO_ROLE = Qt.ItemDataRole.UserRole + 2
CHANNEL_KEY_ROLE = Qt.ItemDataRole.UserRole + 3
# Whether the row's channel is the one on.
PLAYING_ROLE = Qt.ItemDataRole.UserRole + 4
# Title of the programme on now, for the second line under the name.
SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 5
# True on a channel whose stream failed the server's last test.
FAILED_ROLE = Qt.ItemDataRole.UserRole + 6
# What a card says besides the name: the programmes on now and next, and whether it is recorded.
CARD_ROLE = Qt.ItemDataRole.UserRole + 7
NOT_WORKING = 'Not working'
NOT_WORKING_TIP = "This channel's stream failed the server's last test. Right-click it to test it again."

# Red enough on light and dark cards.
RECORDING_COLOR = '#dc2626'

DEFAULT_ICONS_DIR = Path(__file__).resolve().parent.parent / 'icons'

_DISPLAY = Qt.ItemDataRole.DisplayRole
_DECORATION = Qt.ItemDataRole.DecorationRole
_TOOLTIP = Qt.ItemDataRole.ToolTipRole
_ACCESSIBLE_TEXT = Qt.ItemDataRole.AccessibleTextRole
_ACCESSIBLE_DESCRIPTION = Qt.ItemDataRole.AccessibleDescriptionRole


def programme_text(event, now, with_start=False):
    """Cell text, tooltip, and spoken text for one programme, or blanks without one."""
    if event is None:
        return '', '', None
    start = datetime.fromtimestamp(event.start).strftime('%H:%M') if event.start else ''
    stop = datetime.fromtimestamp(event.stop).strftime('%H:%M') if event.stop else ''
    text = f'{start} {event.title}' if with_start and start else event.title
    lines = [event.title]
    if event.subtitle:
        lines.append(event.subtitle)
    when = f'{start}–{stop}' if start and stop else start
    if not with_start and event.stop and event.stop > now:
        minutes = max(1, (event.stop - now + 59) // 60)
        when = f'{when}, {minutes} min left' if when else f'{minutes} min left'
    if when:
        lines.append(when)
    if event.summary and event.summary != event.subtitle:
        lines.append(event.summary)
    return text, '\n'.join(lines), ', '.join(lines[:3])


# Space above and below the text of a card, by row size, and between two cards.
CARD_PADDING = {DENSITY_COMPACT: 2, DENSITY_COMFORTABLE: 5, DENSITY_SPACIOUS: 10}
CARD_GAP = 6
CARD_BAR = 3


def card_height(density, line_spacing):
    """Pixel height of a card's row: two lines, the progress bar under them, and the gap to the next."""
    return line_spacing * 2 + 2 * CARD_BAR + 2 * CARD_PADDING.get(density, CARD_PADDING[DENSITY_COMFORTABLE]) + CARD_GAP


def span_text(event):
    clock = lambda stamp: datetime.fromtimestamp(stamp).strftime('%H:%M')
    return f'{clock(event.start)} – {clock(event.stop)}' if event.start and event.stop else ''


def row_height(density, line_spacing, two_line=False):
    """Pixel height of a channel row: the taller of its text and its logo, plus padding."""
    logo, padding = DENSITY_STYLE.get(density, DENSITY_STYLE[DENSITY_COMFORTABLE])
    text = line_spacing * 2 + 2 if two_line else line_spacing
    return max(text, logo.height()) + padding


DRAGGED = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDragEnabled
# A channel dragged to the player. Which one is in the model: it stays in this app.
CHANNEL_MIME = 'application/x-tvhplayer-channel'


class ChannelTableModel(QAbstractTableModel):
    """The channel list as a table, worked out cell by cell as the view asks.

    A list of tens of thousands of channels made an item per cell up front,
    and searching hid rows one by one. Here the rows are positions in the
    channel list: sorting and searching rebuild that list in Python, and
    playing marks, programmes, and logos are looked up when a cell is drawn.
    """

    catalog_error = pyqtSignal(str)
    page_loaded = pyqtSignal()
    # The answer to locate: the request, the row, and what went wrong.
    located = pyqtSignal(object, object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages = None
        self.dragged = None
        self._channels = []
        self._keys = []
        self._logo_refs = []
        # Positions in _channels: every channel in sort order, and those the filter keeps.
        self._order = []
        self._rows = []
        self._sort_column = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        self._search = ''
        # What a search looks through, made when one is asked for and dropped with the channels.
        self._names = None
        self._members = None
        self._playing = None
        self._recording = frozenset()
        # Uuids of channels whose stream failed the server's last test.
        self._failed = frozenset()
        self._now_next = {}
        self._epg_loaded = False
        self._show_progress = True
        self._kinds = {}
        self._logos = False
        self._pixmaps = {}
        # Reference -> (pixmap cache key, icon). The view scales an icon to its
        # icon size; a pixmap it draws at the pixmap's own.
        self._icons = {}
        self._placeholder = None
        # Whether the name's cell shows the programmes too, as their columns are hidden.
        self.cards = False
        # Spoken description of a channel row: describe(channel, is_playing, is_recording).
        self.describe = lambda channel, is_playing, is_recording: ''

    # Qt model interface

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMN_TITLES)

    def headerData(self, section, orientation, role=_DISPLAY):
        if role == _DISPLAY and orientation == Qt.Orientation.Horizontal:
            return COLUMN_TITLES.get(section)
        return None

    def flags(self, index):
        return DRAGGED if index.isValid() else Qt.ItemFlag.NoItemFlags

    def mimeTypes(self):
        return [CHANNEL_MIME]

    def mimeData(self, indexes):
        self.dragged = self.channel_at(indexes[0].row()) if indexes else None
        data = QMimeData()
        if self.dragged is not None:
            data.setData(CHANNEL_MIME, str(self.dragged.uuid or '').encode())
        return data

    def data(self, index, role=_DISPLAY):
        if not index.isValid():
            return None
        if index.row() >= len(self._rows):
            return None
        position = self._rows[index.row()]
        if self.pages and position not in self._channels:
            self.pages.request(position)
            return None
        column = index.column()
        if role == _DISPLAY:
            return self._display(position, column)
        if role == _DECORATION:
            if column == COL_NAME and self._logos:
                return self._icon(self._logo_refs[position])
            return None
        if role in (_TOOLTIP, _ACCESSIBLE_TEXT, _ACCESSIBLE_DESCRIPTION, PROGRESS_ROLE):
            return self._extra(position, column, role)
        if role == PLAYING_ROLE:
            return self.is_playing(self._channels[position])
        if role == FAILED_ROLE:
            return self._is_failed(position)
        if role == SUBTITLE_ROLE and column == COL_NAME:
            event = self._programme(position, COL_NOW, int(time.time()))
            return event.title if event is not None else ''
        if role == CARD_ROLE:
            current, following = self._programmes(position, int(time.time()))
            return current, following, self._keys[position] in self._recording
        if role == CHANNEL_KEY_ROLE:
            return self._keys[position]
        if role == LOGO_ROLE and column == COL_NAME:
            return self._logo_refs[position]
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self._sort_column = column
        self._sort_order = order
        if self.pages:
            self.filter_catalog(*self._catalog_filter)
            return
        self._relayout(sort=True)

    def match(self, start, role, value, hits=1, flags=Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchWrap):
        """Type-ahead in the name column, without a call back into Python per row."""
        plain = Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchWrap
        if role != _DISPLAY or start.column() != COL_NAME or flags != plain or hits != 1:
            return super().match(start, role, value, hits, flags)
        text = str(value).casefold()
        if self.pages:
            for row, channel in self._channels.items():
                if channel.name.casefold().startswith(text):
                    return [self.index(row, COL_NAME)]
            return []
        count = len(self._rows)
        first = max(start.row(), 0)
        for step in range(count):
            row = (first + step) % count
            if self._channels[self._rows[row]].name.casefold().startswith(text):
                return [self.index(row, COL_NAME)]
        return []

    # What the window changes

    def close_catalog(self):
        if self.pages:
            self.pages.close()
            self.pages = None

    def set_catalog(self, catalog, text, group, showing=None):
        self.close_catalog()
        self.pages = CatalogPages(catalog, showing)
        self.pages.ready.connect(self._page_ready)
        self.pages.failed.connect(self._page_failed)
        self.pages.located.connect(self.located)
        self._search, self._members = '', None
        self.filter_catalog(text, group)

    def filter_catalog(self, text, group):
        self._catalog_filter = text, group
        order = {COL_NUMBER: 'number', COL_NAME: 'name'}.get(self._sort_column)
        query = text, group, order, self._sort_order == Qt.SortOrder.DescendingOrder
        if query == self.pages.query:
            return
        self.pages.select(query)
        self.beginResetModel()
        self._channels, self._keys, self._logo_refs = {}, {}, {}
        self._natural, self._order, self._position_by_key, self._row_map = [], [], {}, None
        self.pages.pages.clear()
        self._rows = range(0)
        # No favorites yet is an empty group, not every channel.
        if not text and group is None and not order:
            self._rows = range(self.pages.catalog.size)
            self._cache_page(0, self.pages.catalog.first)
        self.endResetModel()

    def cached_channels(self):
        """The channels of a paged list that are in memory, those in view among them."""
        return list(self._channels.values()) if self.pages else []

    def _cache_page(self, start, channels):
        cache = self.pages.pages
        if start not in cache and len(cache) >= self.pages.capacity:
            _, old = cache.popitem(last=False)
            for row in old:
                del self._channels[row], self._keys[row], self._logo_refs[row]
        cache[start] = range(start, start + len(channels))
        for row, channel in enumerate(channels, start):
            self._channels[row] = channel
            self._keys[row] = channel.uuid
            self._logo_refs[row] = channel.icon

    def _page_ready(self, token, start, count, channels):
        if not self.pages or token is not self.pages.cancel or token.is_set():
            return
        reset = count is not None and count != len(self._rows)
        if reset:
            self.beginResetModel()
            self._rows = range(count)
        self._cache_page(start, channels)
        if reset:
            self.endResetModel()
        elif channels:
            self.dataChanged.emit(self.index(start, 0), self.index(start + len(channels) - 1, self.columnCount()-1))
        self.page_loaded.emit()

    def _page_failed(self, token, error):
        if self.pages and token is self.pages.cancel and not token.is_set():
            self.catalog_error.emit(error)

    def set_channels(self, channels, logo_refs=None):
        self._names = None
        self.close_catalog()
        self.beginResetModel()
        self._channels = list(channels)
        self._keys = [channel_key(channel) for channel in self._channels]
        # The order without a sorted column: by number, then name, as the
        # backends list channels. Rows added later go in their place.
        self._natural = [channel_sort_key(channel) for channel in self._channels]
        self._position_by_key = {key: i for i, key in enumerate(self._keys)}
        self._free_positions = []
        self._logo_refs = list(logo_refs) if logo_refs is not None else [''] * len(self._channels)
        # Without a sorted column, the list keeps the order it is given.
        self._order = (list(range(len(self._channels))) if self._sort_column < 0
                       else self._sorted(range(len(self._channels))))
        self._rows = self._filtered(self._order)
        self.endResetModel()

    def update_channels(self, changes, logo_refs=None):
        """Apply a batch of key -> channel/None deltas without resetting the model.

        Source slots stay stable so selection and persistent indexes survive
        updates. Deleted slots are reused, bounding memory during live churn.
        """
        self._names = None
        if not changes:
            return
        if not hasattr(self, '_position_by_key'):
            self._position_by_key = {}
            self._free_positions = []
        if not hasattr(self, '_natural'):
            self._natural = [channel_sort_key(channel) if channel is not None else (0, '')
                             for channel in self._channels]
        if self._update_in_place(changes, logo_refs):
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        old_keys = [self._keys[self._rows[index.row()]] for index in old]
        # Positions already in the order whose channel changed or went away.
        moved = set()
        added = []
        for key, channel in changes.items():
            position = self._position_by_key.get(key)
            if channel is None:
                if position is not None:
                    del self._position_by_key[key]
                    self._channels[position] = None
                    self._free_positions.append(position)
                    moved.add(position)
                continue
            if position is None:
                if self._free_positions:
                    position = self._free_positions.pop()
                    moved.add(position)
                else:
                    position = len(self._channels)
                    self._channels.append(None)
                    self._keys.append('')
                    self._logo_refs.append('')
                    self._natural.append(None)
                self._position_by_key[key] = position
            else:
                moved.add(position)
            self._channels[position] = channel
            self._keys[position] = key
            self._logo_refs[position] = (logo_refs or {}).get(key, '')
            self._natural[position] = channel_sort_key(channel)
            added.append(position)
        if self._sort_column < 0:
            # The order is kept sorted: merge the batch in instead of sorting
            # every channel again. A list that is still arriving keeps its
            # rows in their final places.
            natural = self._natural.__getitem__
            kept = [p for p in self._order if p not in moved] if moved else self._order
            added = sorted(dict.fromkeys(added), key=natural)
            self._order = sorted(kept + added, key=natural)
        else:
            self._order = self._sorted(self._position_by_key.values())
        self._rows = self._filtered(self._order)
        if old:
            row_of = {self._keys[position]: row for row, position in enumerate(self._rows)}
            new = [self.index(row_of[key], index.column()) if key in row_of else QModelIndex()
                   for index, key in zip(old, old_keys)]
            self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()
        self._changed(range(len(COLUMN_TITLES)))

    def _update_in_place(self, changes, logo_refs):
        """Apply changes that move no row, redrawing only their rows. False when one would move.

        Tvheadend sends a channel update whenever a channel's programme
        changes. With tens of thousands of channels that is a steady stream,
        and sorting and filtering every channel again for each kept the
        window busy almost half the time.
        """
        updates = []
        for key, channel in changes.items():
            position = self._position_by_key.get(key)
            if channel is None or position is None:
                return False
            old = self._channels[position]
            if old is None or channel_sort_key(channel) != self._natural[position]:
                return False
            if self._search and (channel.name != old.name or channel.number != old.number):
                return False
            updates.append((position, channel, old))
        if self._sort_column >= 0:
            # Sorted by a column: the channel keeps its row if its value there stays.
            for position, channel, old in updates:
                before = self._sort_value(position)
                self._channels[position] = channel
                try:
                    after = self._sort_value(position)
                finally:
                    self._channels[position] = old
                if before != after:
                    return False
        refs = logo_refs or {}
        rows = []
        for position, channel, _old in updates:
            self._channels[position] = channel
            self._logo_refs[position] = refs.get(self._keys[position], '')
            row = self._row_of_position(position)
            # -1: not shown, the search or group leaves it out.
            if row >= 0:
                rows.append(row)
        last = len(COLUMN_TITLES) - 1
        if rows:
            # A guide import can update thousands of rows per batch. One
            # signal per row made Qt spend the whole UI turn handling model
            # notifications. A range lets the view schedule one repaint.
            self.dataChanged.emit(self.index(min(rows), 0), self.index(max(rows), last), [])
        return True

    def set_filter(self, search, members=None):
        """Keep the channels whose name or number holds ``search``, and in ``members`` when given."""
        search = (search or '').lower()
        members = frozenset(members) if members is not None else None
        if search == self._search and members == self._members:
            return
        self._search = search
        self._members = members
        self._relayout()

    def set_marks(self, playing, recording):
        """The channel that is on, and the keys of channels being recorded."""
        playing_id = (str(playing.uuid or ''), playing.htsp_id) if playing is not None else None
        recording = frozenset(recording)
        if playing_id == self._playing and recording == self._recording:
            return
        self._playing = playing_id
        self._recording = recording
        self._changed(range(len(COLUMN_TITLES)))

    def set_failed(self, uuids):
        """Mark the channels with these uuids as not working."""
        failed = frozenset(uuids)
        if failed == self._failed:
            return
        self._failed = failed
        self._changed(range(len(COLUMN_TITLES)))

    def is_failed(self, channel):
        return bool(self._failed) and channel is not None and str(channel.uuid or '') in self._failed

    def _is_failed(self, position):
        return bool(self._failed) and str(self._channels[position].uuid or '') in self._failed

    def set_programmes(self, now_next, show_progress, fetched=False):
        self._now_next = now_next
        # Do not claim 'No EPG' while a request is pending or has failed.
        self._epg_loaded = bool(fetched)
        self._show_progress = show_progress
        if self._search and not self.pages:
            # Other channels may show what is searched for now.
            self._relayout()
        self._changed((COL_NAME, COL_NOW, COL_NEXT))

    def set_kinds(self, kinds):
        self._kinds = kinds
        self._changed((COL_TYPE,))

    def set_logos(self, enabled, pixmaps, placeholder):
        """Show logos from ``pixmaps``, by reference, and ``placeholder`` for those still loading.

        The window keeps adding to ``pixmaps``; ``logos_arrived`` redraws them.
        """
        self._logos = enabled
        self._pixmaps = pixmaps
        self._icons = {}
        self._placeholder = placeholder
        self.logos_arrived()

    def logos_arrived(self):
        if len(self._icons) > len(self._pixmaps):
            # The window let go of some: an icon would keep the picture.
            self._icons = {key: icon for key, icon in self._icons.items() if key in self._pixmaps}
        self._changed((COL_NAME,), [_DECORATION])

    def _icon(self, reference):
        pixmap = self._pixmaps.get(reference)
        if pixmap is None:
            return self._placeholder
        cached = self._icons.get(reference)
        if cached is None or cached[0] != pixmap.cacheKey():
            cached = self._icons[reference] = (pixmap.cacheKey(), QIcon(pixmap))
        return cached[1]

    # Reading rows

    def channel_at(self, row):
        if 0 <= row < len(self._rows):
            if self.pages and row not in self._channels:
                self.pages.request(row)
                return None
            return self._channels[self._rows[row]]
        return None

    def key_at(self, row):
        if self.pages:
            return self._keys.get(row, '')
        return self._keys[self._rows[row]] if 0 <= row < len(self._rows) else ''

    def logo_reference_at(self, row):
        if self.pages:
            return self._logo_refs.get(row, '')
        return self._logo_refs[self._rows[row]] if 0 <= row < len(self._rows) else ''

    def find_row(self, matches):
        """First shown row whose channel ``matches``, or -1. A paged list has only its loaded rows to look at."""
        channels = self._channels
        if self.pages:
            return next((row for row, channel in channels.items() if matches(channel)), -1)
        return next((row for row, position in enumerate(self._rows) if matches(channels[position])), -1)

    def locate(self, uuid):
        """Look in a whole paged list for a channel's row; ``located`` answers the returned request."""
        return self.pages.locate(uuid)

    def is_listed(self, matches):
        """Whether any channel matches, shown or left out by the filter. Of a paged list, any loaded one."""
        channels = self._channels.values() if self.pages else self._channels
        return any(matches(channel) for channel in channels if channel is not None)

    def is_playing(self, channel):
        playing = self._playing
        if playing is None or channel is None:
            return False
        if playing[0] and channel.uuid and str(channel.uuid) == playing[0]:
            return True
        return playing[1] is not None and channel.htsp_id == playing[1]

    def is_recording(self, row):
        return self.key_at(row) in self._recording

    # Cells

    def _status(self, position):
        parts = []
        if self.is_playing(self._channels[position]):
            parts.append('Playing')
        if self._keys[position] in self._recording:
            parts.append('Recording')
        if self._is_failed(position):
            parts.append(NOT_WORKING)
        return ', '.join(parts)

    def _programmes(self, position, now):
        """The programme on now, unless it ended, and the next one."""
        now_next = self._now_next.get(self._keys[position])
        if now_next is None:
            return None, None
        current = now_next.now
        if current is not None and current.stop and current.stop <= now:
            current = None
        return current, now_next.next

    def _programme(self, position, column, now):
        current, following = self._programmes(position, now)
        return current if column == COL_NOW else following

    def _missing_epg(self, position):
        """An actual empty server answer, not a locally expired known event."""
        entry = self._now_next.get(self._keys[position])
        return entry is None or entry.now is None

    def _display(self, position, column):
        channel = self._channels[position]
        if column == COL_NAME:
            return channel.name
        if column == COL_NUMBER:
            return number_text(channel)
        if column == COL_STATUS:
            return self._status(position)
        if column in (COL_NOW, COL_NEXT):
            now = int(time.time())
            event = self._programme(position, column, now)
            if column == COL_NOW and self._epg_loaded and self._missing_epg(position):
                return 'No EPG'
            return programme_text(event, now, with_start=column == COL_NEXT)[0]
        if column == COL_TYPE:
            kind = self._kinds.get(self._keys[position])
            return kind.label() if kind is not None else ''
        return None

    def _extra(self, position, column, role):
        channel = self._channels[position]
        if column in (COL_NOW, COL_NEXT):
            now = int(time.time())
            event = self._programme(position, column, now)
            if role == PROGRESS_ROLE:
                if column != COL_NOW or not self._show_progress:
                    return None
                return progress(event, now)
            if role == _ACCESSIBLE_DESCRIPTION:
                return None
            if event is None:
                if (column == COL_NOW and self._epg_loaded
                        and self._missing_epg(position) and role in (_TOOLTIP, _ACCESSIBLE_TEXT)):
                    return 'No EPG available for this channel'
                return None
            _, tooltip, spoken = programme_text(event, now, with_start=column == COL_NEXT)
            return tooltip if role == _TOOLTIP else spoken
        if role == PROGRESS_ROLE:
            return None
        if column == COL_TYPE:
            kind = self._kinds.get(self._keys[position])
            if role == _TOOLTIP and kind is not None and kind.provider:
                return f'Provider: {kind.provider}'
            return None
        if role == _TOOLTIP:
            if column in (COL_NAME, COL_STATUS) and self._is_failed(position):
                return NOT_WORKING_TIP
            if column == COL_NAME and self.cards:
                now = int(time.time())
                return programme_text(self._programme(position, COL_NOW, now), now)[1] or None
            return None
        if column == COL_NUMBER:
            return f'Channel {number_text(channel)}' if role == _ACCESSIBLE_TEXT else 'Channel number'
        if column == COL_NAME:
            if role == _ACCESSIBLE_TEXT:
                return channel.name
            description = self.describe(
                channel,
                self.is_playing(channel),
                self._keys[position] in self._recording,
            )
            if self._is_failed(position):
                description = f"{description} {NOT_WORKING_TIP}".strip()
            if self.cards:
                now = int(time.time())
                current, following = self._programmes(position, now)
                spoken = [f'{when}: {programme_text(event, now, with_start=when == "Next")[2]}.'
                          for when, event in (('Now', current), ('Next', following)) if event is not None]
                description = ' '.join([part for part in (description, *spoken) if part])
            return description
        if column == COL_STATUS:
            status = self._status(position)
            if not status:
                return None
            return status if role == _ACCESSIBLE_TEXT else f'{channel.name}: {status.lower()}'
        return None

    # Order and filter

    def _sort_value(self, position):
        column = self._sort_column
        if column == COL_NUMBER:
            channel = self._channels[position]
            return (channel.number or 0, channel.number_minor or 0)
        value = self._display(position, column)
        return str(value or '').casefold()

    def row_of_key(self, key):
        """Row showing the channel with ``key``, or -1."""
        position = getattr(self, '_position_by_key', {}).get(key)
        if position is None:
            return -1
        return self._row_of_position(position)

    def _row_of_position(self, position):
        """Row showing the channel at ``position`` in _channels, or -1.

        Looking through the rows took close to a second for 2,000 programme
        changes on 60,000 channels, as on the hour. The map is made again
        whenever the rows are, which always gives a new list.
        """
        cache = getattr(self, '_row_map', None)
        if cache is None or cache[0] is not self._rows:
            cache = (self._rows, {p: row for row, p in enumerate(self._rows)})
            self._row_map = cache
        return cache[1].get(position, -1)

    def _sorted(self, positions):
        positions = list(positions)
        if self._sort_column < 0:
            natural = getattr(self, '_natural', None)
            if natural is not None and len(natural) == len(self._channels):
                return sorted(positions, key=natural.__getitem__)
            return positions
        return sorted(
            positions,
            key=self._sort_value,
            reverse=self._sort_order == Qt.SortOrder.DescendingOrder,
        )

    def _filtered(self, positions):
        search = self._search
        members = self._members
        if not search and members is None:
            return list(positions)
        keys = self._keys
        if members is not None:
            positions = [position for position in positions if keys[position] in members]
        if not search:
            return list(positions)
        # Every letter typed looks through all channels: their names are put in
        # lower case once, and a title that many channels show is looked at once.
        if self._names is None:
            self._names = ['' if channel is None else f'{channel.name.lower()}\n{number_text(channel)}'
                           for channel in self._channels]
        names, showing = self._names, self._showing(search)
        return [position for position in positions if search in names[position] or keys[position] in showing]

    def _showing(self, search):
        """The keys of the channels with a programme on now or next that is called ``search``."""
        titles, showing = {}, set()
        for key, entry in self._now_next.items():
            for event in (entry.now, entry.next):
                if event is None:
                    continue
                title = event.title
                called = titles.get(title)
                if called is None:
                    called = titles[title] = search in title.lower()
                if called:
                    showing.add(key)
                    break
        return showing

    def _relayout(self, sort=False):
        """Sort or filter again, keeping the current row and selection on their channels."""
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        old_positions = [self._rows[index.row()] if index.isValid() else None for index in old]
        if sort:
            self._order = self._sorted(self._order)
        self._rows = self._filtered(self._order)
        row_of = {position: row for row, position in enumerate(self._rows)} if old else {}
        new = []
        for index, position in zip(old, old_positions):
            row = row_of.get(position)
            new.append(self.index(row, index.column()) if row is not None else QModelIndex())
        self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()

    def _changed(self, columns, roles=None):
        """Tell the view that cells in ``columns`` changed. It repaints the rows on screen."""
        if not self._rows:
            return
        last = len(self._rows) - 1
        for column in columns:
            self.dataChanged.emit(self.index(0, column), self.index(last, column), roles or [])


CARD_COLUMN = 280
MOST_CARD_COLUMNS = 6


class SideBySide(QStyledItemDelegate):
    """Draws with another delegate, in as many columns of cards as fit beside each other."""

    GAP = 6

    def __init__(self, view, delegate, height):
        super().__init__(view)
        self._delegate, self._height = delegate, height
        self._size = QSize(CARD_COLUMN, height())

    def fit(self, view):
        width = view.viewport().width()
        columns = max(1, min(MOST_CARD_COLUMNS, width // CARD_COLUMN))
        size = QSize(max(1, width // columns), self._height())
        if size != self._size:
            self._size = size
            view.scheduleDelayedItemsLayout()

    def sizeHint(self, _option, _index):
        return self._size

    def paint(self, painter, option, index):
        option = QStyleOptionViewItem(option)
        option.rect = option.rect.adjusted(0, 0, -self.GAP, 0)
        self._delegate.paint(painter, option, index)


class ChannelGrid(QAbstractItemView):
    """The cards of the channel list side by side, for when it has the whole window. It shares the list's selection.

    Every card has the same size, so places are worked out and not kept: a
    QListView went through all 60,000 channels each time its width changed.
    """

    GAP = 6

    def __init__(self, table):
        super().__init__()
        self._table = table
        self._columns, self._cell = 1, QSize(CARD_COLUMN, 50)
        self.setModel(table.model())
        self.setSelectionModel(table.selectionModel())
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Else a bar that comes and goes changes the number of columns, and so whether it is needed.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTabKeyNavigation(False)
        self.setDragEnabled(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setProperty('cards', True)
        self.viewport().setBackgroundRole(QPalette.ColorRole.Window)
        self.viewport().setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setItemDelegate(table.itemDelegate())

    def _count(self):
        model = self.model()
        return model.rowCount() if model is not None else 0

    # Places

    def updateGeometries(self):
        super().updateGeometries()
        width = self.viewport().width()
        self._columns = max(1, min(MOST_CARD_COLUMNS, width // CARD_COLUMN))
        self._cell = QSize(max(1, width // self._columns), max(1, self._table.verticalHeader().defaultSectionSize()))
        lines = -(-self._count() // self._columns)
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, lines * self._cell.height() - self.viewport().height()))
        bar.setPageStep(self.viewport().height())
        bar.setSingleStep(self._cell.height())

    def _place(self, row):
        line, column = divmod(row, self._columns)
        return QRect(column * self._cell.width(), line * self._cell.height() - self.verticalOffset(),
                     self._cell.width() - self.GAP, self._cell.height())

    def visualRect(self, index):
        return self._place(index.row()) if index.isValid() else QRect()

    def indexAt(self, point):
        column = point.x() // self._cell.width()
        row = (point.y() + self.verticalOffset()) // self._cell.height() * self._columns + column
        if 0 <= column < self._columns and 0 <= row < self._count():
            return self.model().index(row, COL_NAME)
        return QModelIndex()

    def rows_in_view(self):
        first = self.verticalOffset() // self._cell.height() * self._columns
        lines = self.viewport().height() // self._cell.height() + 2
        return first, min(self._count(), first + lines * self._columns) - 1

    def horizontalOffset(self):
        return 0

    def verticalOffset(self):
        return self.verticalScrollBar().value()

    def isIndexHidden(self, index):
        return index.column() != COL_NAME

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        if not index.isValid():
            return
        place, bar, height = self.visualRect(index), self.verticalScrollBar(), self.viewport().height()
        if hint == QAbstractItemView.ScrollHint.PositionAtCenter:
            bar.setValue(bar.value() + place.center().y() - height // 2)
        elif place.top() < 0:
            bar.setValue(bar.value() + place.top())
        elif place.bottom() > height:
            bar.setValue(bar.value() + place.bottom() + 1 - height)

    def scrollContentsBy(self, _dx, _dy):
        self.viewport().update()

    # Choosing

    def moveCursor(self, action, _modifiers):
        count = self._count()
        if not count:
            return QModelIndex()
        moves, page = QAbstractItemView.CursorAction, max(1, self.viewport().height() // self._cell.height())
        steps = {moves.MoveLeft: -1, moves.MovePrevious: -1, moves.MoveRight: 1, moves.MoveNext: 1,
                 moves.MoveUp: -self._columns, moves.MoveDown: self._columns,
                 moves.MovePageUp: -page * self._columns, moves.MovePageDown: page * self._columns}
        current = self.currentIndex().row()
        if action == moves.MoveHome or current < 0:
            row = 0
        elif action == moves.MoveEnd:
            row = count - 1
        else:
            row = current + steps.get(action, 0)
            if not 0 <= row < count:
                # Up from the first line stays; further on than the end is the end.
                paged = action in (moves.MovePageUp, moves.MovePageDown)
                row = (0 if row < 0 else count - 1) if paged else current
        return self.model().index(row, COL_NAME)

    def setSelection(self, rect, command):
        index = self.indexAt(rect.topLeft())
        if index.isValid():
            self.selectionModel().select(index, command | QItemSelectionModel.SelectionFlag.Rows)

    def visualRegionForSelection(self, _selection):
        return QRegion(self.viewport().rect())

    # Drawing

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        first, last = self.rows_in_view()
        base, current, chosen = option.state, self.currentIndex().row(), self.selectionModel()
        for row in range(first, last + 1):
            place = self._place(row)
            if not place.intersects(event.rect()):
                continue
            index = self.model().index(row, COL_NAME)
            option.rect, option.state = place, base
            if chosen.isRowSelected(row, QModelIndex()):
                option.state |= QStyle.StateFlag.State_Selected
            if row == current and self.hasFocus():
                option.state |= QStyle.StateFlag.State_HasFocus
            self.itemDelegate().paint(painter, option, index)

    def showEvent(self, event):
        super().showEvent(event)
        self.setIconSize(self._table.iconSize())
        self.updateGeometries()
        self.scrollTo(self.currentIndex())

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._table.wheelEvent(event)
            self.setIconSize(self._table.iconSize())
            self.updateGeometries()
            self.viewport().update()
            return
        super().wheelEvent(event)


class ChannelTableView(QTableView):
    """Table view with the row helpers the window reads the channel list through."""

    # The visible area changed size: the pane was resized, or a scroll bar
    # came or went.
    viewport_resized = pyqtSignal()
    # Ctrl and the mouse wheel: +1 for taller rows, -1 for shorter ones.
    density_step = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._density = DENSITY_COMFORTABLE
        self._two_line = False
        self._cards = False
        self._wheel = 0
        # Tab and Shift+Tab leave the list; the arrow keys move between cells.
        # Otherwise keyboard and screen reader users are trapped inside it.
        self.setTabKeyNavigation(False)
        # To the player, which plays it.
        self.setDragEnabled(True)
        rows = self.verticalHeader()
        # Every row is one height, so a long list needs no measuring.
        rows.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        rows.setMinimumSectionSize(1)
        self._apply_row_style()

    def set_row_style(self, density, two_line, cards=False):
        self._density = density if density in DENSITIES else DENSITY_COMFORTABLE
        self._two_line = bool(two_line)
        if self._cards != bool(cards):
            self._cards = bool(cards)
            # Cards lie on the window, without the frame and lines of a table.
            self.setProperty('cards', self._cards)
            self.setShowGrid(not self._cards)
            self.setFrameShape(QFrame.Shape.NoFrame if self._cards else QFrame.Shape.StyledPanel)
            self.viewport().setBackgroundRole(
                QPalette.ColorRole.Window if self._cards else QPalette.ColorRole.Base)
            self.style().unpolish(self)
            self.style().polish(self)
        self._apply_row_style()

    def _apply_row_style(self):
        self.setIconSize(DENSITY_STYLE[self._density][0])
        spacing = self.fontMetrics().lineSpacing()
        height = (card_height(self._density, spacing) if self._cards
                  else row_height(self._density, spacing, self._two_line))
        self.verticalHeader().setDefaultSectionSize(height)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._apply_row_style()

    def wheelEvent(self, event):
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel = 0
            super().wheelEvent(event)
            return
        # A touchpad sends many small steps; one notch of a wheel is 120.
        self._wheel += event.angleDelta().y()
        if abs(self._wheel) >= 120:
            self.density_step.emit(1 if self._wheel > 0 else -1)
            self._wheel = 0
        event.accept()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Resize:
            self.viewport_resized.emit()
        return super().viewportEvent(event)

    def currentRow(self):
        index = self.currentIndex()
        return index.row() if index.isValid() else -1

    def rowCount(self):
        model = self.model()
        return model.rowCount() if model is not None else 0

    def setCurrentCell(self, row, column):
        model = self.model()
        if model is not None:
            self.setCurrentIndex(model.index(row, column))


def _fade_text(opt):
    """Draw the cell's text fainter, for a channel that failed the server's test."""
    palette = QPalette(opt.palette)
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        ink = QColor(palette.color(group, QPalette.ColorRole.Text))
        ink.setAlphaF(ink.alphaF() * 0.55)
        palette.setColor(group, QPalette.ColorRole.Text, ink)
    opt.palette = palette


class ChannelDelegate(QStyledItemDelegate):
    """Draws a channel row's cells with the extras chosen in Settings > Channels.

    A thin bar along the bottom of the programme on now, the programme under
    the name on a second line, a faint line under each row, and, on the
    playing channel, a bold name and a play icon at the start of the row.
    """

    BAR_HEIGHT = 3
    MARK_ICON = 16
    MARK_MARGIN = 4

    def __init__(self, parent=None, icons_dir=None):
        super().__init__(parent)
        self.progress = True
        self.two_line = False
        self.dividers = False
        self.cards = False
        # Whether a card starts with the channel's number.
        self.numbers = False
        self.mark_playing = True
        self._icons_dir = Path(icons_dir) if icons_dir else DEFAULT_ICONS_DIR
        # Color name -> play icon drawn in that color.
        self._mark_icons = {}

    def _marks(self, index, view):
        """Whether the playing mark goes in this cell: the first one shown on the playing row."""
        return (self.mark_playing and bool(index.data(PLAYING_ROLE))
                and _starts_row(view, index.column()))

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if self._marks(index, option.widget or self.parent()):
            size.setWidth(size.width() + self.MARK_MARGIN + self.MARK_ICON)
        return size

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        if self.cards:
            self._paint_card(painter, opt, index)
            return
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        column = index.column()
        playing = self.mark_playing and bool(index.data(PLAYING_ROLE))
        if playing and column == COL_NAME:
            font = QFont(opt.font)
            font.setWeight(QFont.Weight.DemiBold)
            opt.font = font
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        if not selected and index.data(FAILED_ROLE):
            _fade_text(opt)
        if playing and _starts_row(widget, column):
            self._add_playing_mark(opt, selected, painter.device().devicePixelRatioF())
        subtitle = index.data(SUBTITLE_ROLE) if self.two_line and column == COL_NAME else ''
        if subtitle:
            self._paint_two_lines(style, opt, painter, widget, subtitle)
        else:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        if self.progress and column == COL_NOW:
            self._paint_progress(painter, opt, index.data(PROGRESS_ROLE), selected)
        if self.dividers:
            line = QColor(opt.palette.color(QPalette.ColorRole.Text))
            line.setAlpha(26)
            row = option.rect
            ui_theme.hairline(painter, QRect(row.left(), row.bottom(), row.width(), 1), line)

    def _paint_card(self, painter, opt, index):
        """Name and logo with the times on their right, the programme on now with the next one, and its progress."""
        details = index.data(CARD_ROLE)
        current, following, recording = details if details is not None else (None, None, False)
        state, palette = opt.state, opt.palette
        selected = bool(state & QStyle.StateFlag.State_Selected)
        group = QPalette.ColorGroup.Normal if state & QStyle.StateFlag.State_Enabled else QPalette.ColorGroup.Disabled
        fill = palette.color(group, QPalette.ColorRole.Highlight if selected else QPalette.ColorRole.Base)
        ink = palette.color(group, QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        if selected and ui_theme.is_active():
            fill = ui_theme.color('selected')
        if not selected and index.data(FAILED_ROLE):
            ink.setAlphaF(ink.alphaF() * 0.55)
        faint, edge = QColor(ink), QColor(palette.color(group, QPalette.ColorRole.Text))
        faint.setAlphaF(ink.alphaF() * 0.8)
        edge.setAlpha(38)
        focused = selected and state & QStyle.StateFlag.State_HasFocus
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5 - CARD_GAP)
        painter.setPen(QPen(palette.color(group, QPalette.ColorRole.Highlight) if focused else edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(card, 6, 6)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        inside = card.toRect().adjusted(10, 0, -10, 0)
        bold, small = QFont(opt.font), QFont(opt.font)
        bold.setWeight(QFont.Weight.DemiBold)
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.88)
        else:
            small.setPixelSize(max(1, round(small.pixelSize() * 0.88)))
        line = QFontMetrics(opt.font).lineSpacing()
        top = inside.top() + (inside.height() - 2 * line - 2 * CARD_BAR) // 2
        rows = QRect(inside.left(), top, inside.width(), line), QRect(inside.left(), top + line, inside.width(), line)

        # The right side takes what it needs, up to about half of the card.
        metrics = QFontMetrics(small)
        right = [span_text(current) if current is not None else '',
                 f"Next {programme_text(following, 0, with_start=True)[0]}" if following is not None else '']
        most = inside.width() * 55 // 100
        width = min(max(metrics.horizontalAdvance(text) for text in right) + 1, most)
        painter.setFont(small)
        painter.setPen(faint)
        for row, text in zip(rows, right):
            painter.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight, width))
        room = inside.width() - (width + 12 if any(right) else 0)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        left = inside.left()
        if self.mark_playing and index.data(PLAYING_ROLE):
            size = min(self.MARK_ICON, line)
            color = ink if selected else palette.color(group, QPalette.ColorRole.Highlight)
            self._mark_icon(color.name()).paint(painter, QRect(left - 3, rows[0].top() + (line - size) // 2, size, size))
            left += size - 1
        name = opt.text
        if self.numbers:
            number = index.sibling(index.row(), COL_NUMBER).data()
            name = f'{number}  {name}' if number else name
        logo = opt.icon if opt.features & QStyleOptionViewItem.ViewItemFeature.HasDecoration else QIcon()
        logo_size = LOGO_SIZE.scaled(LOGO_SIZE.width(), min(line, 24), Qt.AspectRatioMode.KeepAspectRatio)
        end = inside.left() + room
        space = end - left - (logo_size.width() + 8 if not logo.isNull() else 0)
        metrics = QFontMetrics(bold)
        name = metrics.elidedText(name, Qt.TextElideMode.ElideRight, max(space, 0))
        painter.setFont(bold)
        painter.setPen(ink)
        painter.drawText(QRect(left, rows[0].top(), max(space, 0), line), align, name)
        if not logo.isNull():
            logo.paint(painter, QRect(left + metrics.horizontalAdvance(name) + 8,
                                      rows[0].top() + (line - logo_size.height()) // 2,
                                      logo_size.width(), logo_size.height()))

        left = inside.left()
        if recording:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(RECORDING_COLOR))
            painter.drawEllipse(QRectF(left, rows[1].center().y() - 4, 9, 9))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            left += 15
        title = current.title if current is not None else 'Recording' if recording else ''
        if not title and index.data(FAILED_ROLE):
            title = NOT_WORKING
        painter.setFont(opt.font)
        painter.setPen(ink)
        painter.drawText(QRect(left, rows[1].top(), max(end - left, 0), line), align,
                         QFontMetrics(opt.font).elidedText(title, Qt.TextElideMode.ElideRight, max(end - left, 0)))
        done = progress(current, int(time.time())) if self.progress and current is not None else None
        if done is not None:
            bar = QRect(inside.left(), rows[1].bottom() + 1 + CARD_BAR, inside.width(), CARD_BAR)
            track = QColor(ink)
            track.setAlpha(34)
            painter.fillRect(bar, track)
            bar.setWidth(int(bar.width() * float(done)))
            # On a selection of the accent's own color the bar would not show.
            accent = ui_theme.is_active() and ui_theme.color('accent')
            painter.fillRect(bar, accent if accent and (not selected or accent.rgba() != fill.rgba())
                             else ink if selected else palette.color(group, QPalette.ColorRole.Highlight))
        painter.restore()

    @staticmethod
    def _paint_two_lines(style, opt, painter, widget, subtitle):
        """The name, and the programme on now under it in smaller, fainter text."""
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, widget) + 1
        rect = rect.adjusted(margin, 0, -margin, 0)
        name = opt.text
        opt.text = ''
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        small = QFont(opt.font)
        small.setWeight(QFont.Weight.Normal)
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.9)
        else:
            small.setPixelSize(max(1, round(small.pixelSize() * 0.9)))
        name_metrics, small_metrics = QFontMetrics(opt.font), QFontMetrics(small)
        gap = 2
        top = rect.top() + (rect.height() - name_metrics.height() - gap - small_metrics.height()) // 2
        enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)
        group = QPalette.ColorGroup.Normal if enabled else QPalette.ColorGroup.Disabled
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        ink = opt.palette.color(group, QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        faint = QColor(ink)
        faint.setAlphaF(ink.alphaF() * 0.7)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.save()
        painter.setClipRect(opt.rect)
        painter.setFont(opt.font)
        painter.setPen(ink)
        painter.drawText(
            QRect(rect.left(), top, rect.width(), name_metrics.height()), align,
            name_metrics.elidedText(name, Qt.TextElideMode.ElideRight, rect.width()),
        )
        painter.setFont(small)
        painter.setPen(faint)
        painter.drawText(
            QRect(rect.left(), top + name_metrics.height() + gap, rect.width(), small_metrics.height()), align,
            small_metrics.elidedText(subtitle, Qt.TextElideMode.ElideRight, rect.width()),
        )
        painter.restore()

    def _paint_progress(self, painter, opt, value, selected):
        if value is None:
            return
        rect = opt.rect.adjusted(4, 0, -4, -2)
        bar = QRect(rect.left(), rect.bottom() - self.BAR_HEIGHT + 1, rect.width(), self.BAR_HEIGHT)
        palette = opt.palette
        track = QColor(palette.highlightedText().color() if selected else palette.mid().color())
        track.setAlpha(90)
        fill = palette.highlightedText().color() if selected else palette.highlight().color()
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillRect(bar, track)
        done = QRect(bar.left(), bar.top(), int(bar.width() * float(value)), bar.height())
        painter.fillRect(done, fill)
        painter.restore()

    def _mark_icon(self, color):
        icon = self._mark_icons.get(color)
        if icon is None:
            icon = self._mark_icons[color] = file_icon(self._icons_dir / 'play_arrow.svg', color, self.MARK_ICON)
        return icon

    def _add_playing_mark(self, opt, selected, density):
        """Put the play icon in the cell's decoration, before a logo if it has one.

        The style then draws the cell's background in one piece, selection
        and rounded ends included, and moves the text over for the icon.
        """
        # A selection filled with the accent would hide an accent-colored icon.
        palette = opt.palette
        color = palette.highlightedText().color() if selected else palette.highlight().color()
        mark = self._mark_icon(color.name())
        size = min(self.MARK_ICON, opt.rect.height())
        logo = None
        if opt.features & QStyleOptionViewItem.ViewItemFeature.HasDecoration and not opt.icon.isNull():
            logo = opt.decorationSize
        width = size + (self.MARK_MARGIN + logo.width() if logo is not None else 0)
        height = max(size, logo.height() if logo is not None else 0)
        canvas = QPixmap(round(width * density), round(height * density))
        canvas.setDevicePixelRatio(density)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        mark.paint(painter, QRect(0, (height - size) // 2, size, size))
        if logo is not None:
            mode = QIcon.Mode.Selected if selected else QIcon.Mode.Normal
            opt.icon.paint(painter, QRect(size + self.MARK_MARGIN, (height - logo.height()) // 2,
                                          logo.width(), logo.height()), Qt.AlignmentFlag.AlignCenter, mode)
        painter.end()
        icon = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
            icon.addPixmap(canvas, mode)
        opt.icon = icon
        opt.decorationSize = QSize(width, height)
        opt.features |= QStyleOptionViewItem.ViewItemFeature.HasDecoration


def _starts_row(view, column):
    """Whether ``column`` is the first one shown, wherever the user dragged it."""
    if not isinstance(view, QTableView):
        return column == COL_NAME
    header = view.horizontalHeader()
    for visual in range(header.count()):
        logical = header.logicalIndex(visual)
        if not header.isSectionHidden(logical):
            return logical == column
    return False


def _logo_backing(image):
    """Color to put behind a logo that a row of its own color would hide, or None.

    Many logos are white or black lettering on a clear background. What counts
    is the edge, where the logo meets the row: white on a blue box is seen
    anywhere. The logo is looked at in list size, so its cost does not grow
    with the picture or the screen.
    """
    if not image.hasAlphaChannel():
        return None
    small = image.scaled(LOGO_SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_ARGB32)
    width, height = small.width(), small.height()
    if small.isNull():
        return None
    pixels = memoryview(small.constBits().asstring(small.sizeInBytes())).cast('I')
    solid = [pixel >> 24 >= 96 for pixel in pixels]
    filled = [at for at, is_solid in enumerate(solid) if is_solid]
    if not filled:
        return None
    columns = [at % width for at in filled]
    box = (max(columns) - min(columns) + 1) * (filled[-1] // width - filled[0] // width + 1)
    if len(filled) >= box * 0.75:
        # A picture or a badge, with a background of its own.
        return None
    edge = light = dark = 0
    for at in filled:
        x, y = at % width, at // width
        if ((x and not solid[at - 1]) or (x < width - 1 and not solid[at + 1])
                or (y and not solid[at - width]) or (y < height - 1 and not solid[at + width])):
            gray = qGray(pixels[at])
            edge += 1
            light += gray > 190
            dark += gray < 60
    if light * 2 > edge:
        return '#2b2b2b'
    # White is not seen on a light row, where black needs no help.
    return '#ffffff' if dark * 2 > edge else None


def logo_image(data, size=LOGO_SIZE, density=1.0):
    """Fit image bytes inside ``size`` on a clear canvas, so names line up.

    ``density`` is the screen pixels in one unit of ``size``. Returns None when the bytes are not an image Qt can read. Unlike a
    pixmap, the image can be made off the UI thread.
    """
    image = QImage()
    if not data or not image.loadFromData(data):
        return None
    size = QSize(round(size.width() * density), round(size.height() * density))
    backing = _logo_backing(image)
    pad = round(LOGO_PAD * density) if backing is not None else 0
    scaled = image.scaled(
        size - QSize(2 * pad, 2 * pad),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    canvas = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    place = QRect((size.width() - scaled.width()) // 2, (size.height() - scaled.height()) // 2,
                  scaled.width(), scaled.height())
    painter = QPainter(canvas)
    if backing is not None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(backing))
        painter.drawRoundedRect(QRectF(place.adjusted(-pad, -pad, pad, pad)), 4 * density, 4 * density)
    painter.drawImage(place.topLeft(), scaled)
    painter.end()
    canvas.setDevicePixelRatio(density)
    return canvas


def logo_pixmap(data, size=LOGO_SIZE):
    """Pixmap of ``logo_image``, or None when the bytes are not an image."""
    image = logo_image(data, size)
    return QPixmap.fromImage(image) if image is not None else None


def padded_pixmap(image=None, size=LOGO_SIZE):
    canvas = QPixmap(size)
    canvas.fill(Qt.GlobalColor.transparent)
    if image is not None and not image.isNull():
        painter = QPainter(canvas)
        painter.drawPixmap(
            (size.width() - image.width()) // 2,
            (size.height() - image.height()) // 2,
            image,
        )
        painter.end()
    return canvas


class LogoLoader(QObject):
    """Read and fetch channel logos in the background.

    ``loaded`` carries the reference and the logo fitted by ``logo_image``.
    Bytes are kept on disk under the cache folder, keyed by server and
    reference, so the next start shows logos without asking the server
    again. Reading that cache and decoding happen off the UI thread too: a
    list of thousands of channels would otherwise freeze the window.
    """

    loaded = pyqtSignal(str, QImage)

    MAX_BYTES = 2 * 1024 * 1024
    TIMEOUT = 10
    # Four times the pixels at 200%, nine at 300%: no more than that for lists of thousands.
    MAX_DENSITY = 3.0

    def __init__(self, parent=None, cache_dir=None, workers=4):
        super().__init__(parent)
        self._cache_dir = (cache_dir or default_cache_dir()) / 'logos'
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='logo')
        self._local = threading.local()
        self._lock = threading.Lock()
        self._pending = set()
        self._failed = set()
        # Not cached and asked for without an address; a request with one still fetches.
        self._uncached = set()
        self._generation = 0
        # Of the screen the logos are for; those read from now on are fitted to it.
        self.density = 1.0
        # After shutdown the pool takes no work; a late request is dropped.
        self._closed = False

    def set_density(self, density):
        self.density = min(max(float(density), 1.0), self.MAX_DENSITY)

    def _cache_path(self, server_url, reference):
        digest = hashlib.sha1(f'{server_url}\n{reference}'.encode('utf-8')).hexdigest()
        return self._cache_dir / digest

    def cached(self, server_url, reference):
        """Bytes from the disk cache, or None."""
        try:
            return self._cache_path(server_url, reference).read_bytes() or None
        except OSError:
            return None

    def request(self, server, reference, url):
        """Load ``reference`` from the disk cache, or fetch ``url`` when it is not there.

        Nothing happens while it is queued, or after it failed before. An
        empty ``url`` only reads the cache. ``url`` may be a function giving
        the address: it is called only when the logo is not in the cache, in
        the background, since finding it can mean logging in to the server.
        """
        key = (server.get('url') or '', reference)
        with self._lock:
            if self._closed:
                return
            if key in self._pending or key in self._failed or (not url and key in self._uncached):
                return
            self._pending.add(key)
            generation = self._generation
        self._pool.submit(self._load, dict(server), reference, url, generation)

    def request_file(self, reference, path):
        """Load a logo from a file on this computer, such as a picon."""
        key = ('', reference)
        with self._lock:
            if self._closed:
                return
            if key in self._pending or key in self._failed:
                return
            self._pending.add(key)
            generation = self._generation
        self._pool.submit(self._load_file, reference, path, generation)

    def forget(self):
        """Drop queued work and remembered failures, for example after a server change."""
        with self._lock:
            self._generation += 1
            self._pending.clear()
            self._failed.clear()
            self._uncached.clear()

    def shutdown(self):
        self.forget()
        with self._lock:
            self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _session(self, base):
        sessions = getattr(self._local, 'sessions', None)
        if sessions is None:
            sessions = self._local.sessions = {}
        session = sessions.get(base)
        if session is None:
            session = sessions[base] = requests.Session()
            configure_session(session, base)
        return session

    def _load(self, server, reference, url, generation):
        server_url = server.get('url') or ''
        image = logo_image(self.cached(server_url, reference), density=self.density)
        if image is not None:
            self._finish((server_url, reference), reference, image, generation)
            return
        if callable(url):
            try:
                url = url() or ''
            except Exception as exc:
                log.debug('No address for logo %s: %s', reference, exc)
                url = ''
            if not url.startswith(('http://', 'https://')):
                url = ''
        if not url:
            with self._lock:
                if generation == self._generation:
                    self._pending.discard((server_url, reference))
                    self._uncached.add((server_url, reference))
            return
        data = self._fetch(server, url)
        image = logo_image(data, density=self.density)
        if image is not None:
            try:
                path = self._cache_path(server_url, reference)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            except OSError:
                pass
        self._finish((server_url, reference), reference, image, generation)

    def _load_file(self, reference, path, generation):
        try:
            image = logo_image(Path(path).read_bytes(), density=self.density)
        except OSError:
            image = None
        self._finish(('', reference), reference, image, generation)

    def _fetch(self, server, url):
        try:
            response = self._session(server.get('url') or '').get(
                url, auth=http_auth(server), timeout=self.TIMEOUT, stream=True,
            )
            data = None
            if response.status_code == 200:
                data = response.raw.read(self.MAX_BYTES + 1, decode_content=True)
                if len(data) > self.MAX_BYTES:
                    data = None
            response.close()
            return data
        except (requests.RequestException, OSError, ValueError):
            return None

    def _finish(self, key, reference, image, generation):
        with self._lock:
            if generation != self._generation:
                return
            self._pending.discard(key)
            if image is None:
                self._failed.add(key)
                return
        try:
            self.loaded.emit(reference, image)
        except RuntimeError:
            # The window closed while this logo was on its way.
            pass
