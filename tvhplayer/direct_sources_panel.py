"""The playlists played directly, in Manage TV Sources: a list, and in its place the page of the one opened.

They are read from their saved lists, so nothing here waits for a provider.
``SourcesPanel`` is the same for the sources of a server.
"""

import time

from PyQt6.QtCore import QItemSelectionModel, Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

try:
    from .a11y import announce_label, describe, set_item_access
    from .add_source import AddSourceDialog, SourceIcon, card, clear_layout, page_area
    from .core.playlist_sync import UPDATE_LABELS, account_state
    from .playlist_dialogs import channel_count
    from .settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from .source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ConfirmBar, address_words, button_for, color_button,
    )
    from .sources_panel import (
        ACCOUNT_COLORS, DIRECT, DOT_ROLE, IPTV_TYPES, KIND_ROLE, KIND_WORDS, TYPE_ROLE, SourceDelegate, _BackButton, _PageTitle,
    )
    from .two_line_list import STATUS_ROLE, on_enter, status_dot
except ImportError:
    from a11y import announce_label, describe, set_item_access
    from add_source import AddSourceDialog, SourceIcon, card, clear_layout, page_area
    from core.playlist_sync import UPDATE_LABELS, account_state
    from playlist_dialogs import channel_count
    from settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ConfirmBar, address_words, button_for, color_button,
    )
    from sources_panel import (
        ACCOUNT_COLORS, DIRECT, DOT_ROLE, IPTV_TYPES, KIND_ROLE, KIND_WORDS, TYPE_ROLE, SourceDelegate, _BackButton, _PageTitle,
    )
    from two_line_list import STATUS_ROLE, on_enter, status_dot

POLL_MS = 500


def _when(stamp):
    if not stamp:
        return ''
    day = time.strftime('%Y-%m-%d', time.localtime(stamp))
    clock = time.strftime('%H:%M', time.localtime(stamp))
    return f'today at {clock}' if day == time.strftime('%Y-%m-%d') else f'on {day}'


class DirectSourcesPanel(QWidget):
    """``host`` is the main window; ``host.direct`` does the work."""

    def __init__(self, host, close, parent=None):
        super().__init__(parent)
        self._host, self._close = host, close
        self._features = host.direct
        # {state id: what its saved list says}, and when the list read for it was new.
        self._found, self._stamps = {}, {}
        self._opened = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.stack = SlidingStack()
        layout.addWidget(self.stack)
        self._list_view, self._page_view = self._make_list(), self._make_page()
        self.stack.addWidget(self._list_view)
        self.stack.addWidget(self._page_view)
        self.source_list.itemClicked.connect(lambda _item: self.open_source())
        on_enter(self.source_list, self.open_source)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow)

    def _make_list(self):
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        row = self.top_row = QHBoxLayout()
        self.add_btn = button_for('+ Add S&ource…', 'Open a playlist, an Xtream Codes account or a Stalker portal',
                                  self._add, 'Add source')
        self.add_btn.setProperty('primary', True)
        row.addStretch(1)
        row.addWidget(self.add_btn)
        layout.addLayout(row)
        self.source_list = QListWidget()
        self.source_list.setItemDelegate(SourceDelegate(getattr(self._host, 'icons_dir', ''), self.source_list))
        self.source_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.source_list.setMinimumHeight(120)
        describe(self.source_list, 'Sources', 'Playlists played directly in TVHplayer. Press Enter to open one.')
        layout.addWidget(self.source_list, 1)
        self.list_status = QLabel('')
        self.list_status.setWordWrap(True)
        layout.addWidget(self.list_status)
        return view

    def _make_page(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)
        self.back_btn = _BackButton(self.show_list)
        self.back_btn.set_place('All sources')
        layout.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(14)
        tile, self._icon_box = card()
        tile.setFixedSize(46, 46)
        self._icon_box.setContentsMargins(0, 0, 0, 0)
        head.addWidget(tile)
        words = QVBoxLayout()
        words.setSpacing(0)
        line = QHBoxLayout()
        line.setSpacing(10)
        self.page_title = _PageTitle('')
        self.page_title.set_can_rename(False)
        self.type_label = QLabel('')
        self.type_label.setObjectName('rowDesc')
        line.addWidget(self.page_title)
        line.addWidget(self.type_label)
        line.addStretch(1)
        words.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.dot_label, self.state_label = QLabel(), QLabel('')
        self.state_label.setTextFormat(Qt.TextFormat.PlainText)
        self.state_label.setMinimumWidth(1)
        line.addWidget(self.dot_label)
        line.addWidget(self.state_label, 1)
        words.addLayout(line)
        head.addLayout(words, 1)
        self.refresh_btn = button_for('&Refresh', 'Get the latest channels from your provider', self._refresh)
        self.stop_btn = button_for('S&top', 'Stop the update', lambda: self._features.stop_update(self._opened))
        self.show_btn = button_for('S&how Channels', 'Close this window and show these channels', self._show_channels)
        for button in (self.refresh_btn, self.stop_btn, self.show_btn):
            head.addWidget(button)
        layout.addLayout(head)
        self.page_status = QLabel('')
        self.page_status.setWordWrap(True)
        layout.addWidget(self.page_status)
        self._body = QVBoxLayout()
        self._body.setSpacing(14)
        layout.addLayout(self._body)
        layout.addStretch(1)
        self.remove_btn = button_for('Re&move Source', 'Remove this source from TVHplayer', self._ask_remove)
        color_button(self.remove_btn)
        layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self._remove)
        layout.addWidget(self.confirm)
        self.page_scroll = page_area(body)
        return self.page_scroll

    # What is shown ----------------------------------------------------------

    def start(self, source=None):
        """The panel is in view. ``source`` is the one to open."""
        self._timer.start(POLL_MS)
        self.reload()
        if source is not None:
            for row in range(self.source_list.count()):
                if self.source_list.item(row).data(Qt.ItemDataRole.UserRole) == source.state_id:
                    self.source_list.setCurrentRow(row)
                    self.open_source()

    def stop(self):
        self._timer.stop()

    def _source(self, state_id):
        return next((item for item in self._host.direct_sources() if item.state_id == state_id), None)

    def reload(self):
        """List the playlists again, and read what their saved lists say."""
        chosen = self.source_list.currentRow()
        self.source_list.clear()
        for source in self._host.direct_sources():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, source.state_id)
            self.source_list.addItem(item)
            self._read(source)
        # Where the arrow keys start; it is not marked, as clicking a row opens it.
        self.source_list.setCurrentRow(min(max(chosen, 0), self.source_list.count() - 1),
                                       QItemSelectionModel.SelectionFlag.NoUpdate)
        self.source_list.setVisible(self.source_list.count() > 0)
        self._say('' if self.source_list.count() else
                  'Nothing is played directly yet. Add a playlist, an Xtream Codes account or a Stalker portal.')
        self._sync()

    def _read(self, source):
        self._stamps[source.state_id] = source.last_updated
        self._features.summary(source, lambda found, state_id=source.state_id: self._known(state_id, found))

    def _known(self, state_id, found):
        try:
            self._found[state_id] = found
            self._sync()
        except RuntimeError:
            # The window was closed meanwhile.
            pass

    def _state(self, source):
        """``(color, words)`` for the line under a playlist's name."""
        busy = self._features.updating(source)
        if busy:
            return BUSY_COLOR, busy
        found = self._found.get(source.state_id)
        if found is None:
            return IDLE_COLOR, 'Reading…'
        state, words = account_state({'expires': found.get('expires')}, time.time())
        count = channel_count(found['channels']) if found['channels'] else ''
        if state in ACCOUNT_COLORS:
            words = words[:1].upper() + words[1:]
            return ACCOUNT_COLORS[state], f'{count}. {words}' if count else words
        if not count:
            return IDLE_COLOR, 'No channels yet'
        when = _when(source.last_updated)
        return OK_COLOR, f'{count}, updated {when}' if when else count

    def _sync(self):
        for row in range(self.source_list.count()):
            item = self.source_list.item(row)
            source = self._source(item.data(Qt.ItemDataRole.UserRole))
            if source is None:
                continue
            color, words = self._state(source)
            if (item.text(), item.data(STATUS_ROLE), item.data(DOT_ROLE)) == (source.name, words, color):
                continue
            kind = IPTV_TYPES.get(source.source_type, 'IPTV')
            item.setText(source.name)
            for role, value in ((STATUS_ROLE, words), (DOT_ROLE, color), (KIND_ROLE, 'playlist'), (TYPE_ROLE, kind)):
                item.setData(role, value)
            set_item_access(item, f'{source.name}, {kind}, {words}')
        source = self._opened
        if source is None:
            return
        color, words = self._state(source)
        busy = bool(self._features.updating(source))
        self.page_title.setText(source.name)
        self.type_label.setText(IPTV_TYPES.get(source.source_type, 'IPTV'))
        self.dot_label.setPixmap(status_dot(color))
        if self.state_label.text() != words:
            announce_label(self.state_label, words)
        self.refresh_btn.setVisible(not busy)
        self.stop_btn.setVisible(busy)

    def _follow(self):
        """An update ended, started or got further; the main window can start one too."""
        for source in self._host.direct_sources():
            # One can also have ended since the last look.
            if not self._features.updating(source) and self._stamps.get(source.state_id) != source.last_updated:
                self._read(source)
        self._sync()

    def _say(self, text):
        for label in (self.list_status, self.page_status):
            label.setVisible(bool(text))
            announce_label(label, text)

    def open_source(self):
        """Show the page of the selected playlist."""
        item = self.source_list.currentItem()
        source = self._source(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None
        if source is None or self._opened is not None:
            return
        self._opened = source
        self._say('')
        clear_layout(self._icon_box)
        self._icon_box.addWidget(SourceIcon(getattr(self._host, 'icons_dir', ''), 'playlist', KIND_WORDS['playlist']), 0,
                                 Qt.AlignmentFlag.AlignCenter)
        self._fill_page()
        self._sync()
        self.confirm.dismiss()
        self.stack.slide_to(self._page_view)
        self.back_btn.setFocus()

    def _fill_page(self):
        source = self._opened
        clear_layout(self._body)
        group = SettingsGroup('')
        title, words = address_words(source)
        edit = QPushButton('&Edit…')
        edit.setAutoDefault(False)
        describe(edit, f'Edit {source.name}', 'Change its name, address, account, updates or TV guide.')
        edit.clicked.connect(self._edit)
        group.add_row(SettingRow(title, words, edit))
        every = source.update_every or self._host.playlist_updates()
        label = next((label for value, label, _words in UPDATE_LABELS if value == every), 'Never')
        group.add_row(SettingRow('Updated automatically', label, None))
        group.add_row(SettingRow('TV guide', self._features.guide_words(source), None))
        if source.max_streams:
            group.add_row(SettingRow('Streams at a time', str(source.max_streams), None))
        self._body.addWidget(group)

    def show_list(self):
        self._opened = None
        self._say('')
        self.reload()
        self.stack.slide_to(self._list_view)
        self.source_list.setFocus()

    # What can be done -------------------------------------------------------

    def _add(self):
        before = {source.state_id for source in self._host.direct_sources()}
        dialog = AddSourceDialog(self._host, self.window(), server=DIRECT, fixed=True)
        dialog.exec()
        dialog.deleteLater()
        self.reload()
        added = next((item for item in self._host.direct_sources() if item.state_id not in before), None)
        if added is not None:
            self._say(f'{added.name} was added.')

    def _refresh(self):
        source = self._opened
        self._say('')
        self._features.update_source(source, lambda problem: self._updated(source, problem))
        self._sync()

    def _updated(self, source, problem):
        try:
            if self._opened is source:
                self._say(problem)
            self._follow()
        except RuntimeError:
            pass

    def _edit(self):
        source = self._opened
        if self._features.show_settings(source, self.window()):
            self._stamps.pop(source.state_id, None)
            self._fill_page()
            self._follow()

    def _show_channels(self):
        self._host.select_direct_source(self._opened)
        self._close()

    def _ask_remove(self):
        source = self._opened
        text = f'Remove {source.name} from TVHplayer? A playlist file is kept.'
        if self._features.recordings.pending(source.state_id):
            text += ' Its planned recordings are cancelled. What was recorded is kept.'
        self.confirm.ask(text)

    def _remove(self):
        source = self._opened
        self._host.remove_direct_source(source)
        self.show_list()
        if self._host.direct_sources():
            self._say(f'{source.name} was removed.')
