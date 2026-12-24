"""The page in TV Sources of a playlist, account or portal played directly.

What it says comes from the saved lists, so nothing here waits for a provider.
"""

import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

try:
    from .a11y import announce_label, describe
    from .add_source import SourceIcon, card, clear_layout, page_area
    from .core.playlist_sync import UPDATE_LABELS, account_state
    from .playlist_dialogs import channel_count
    from .settings_widgets import SettingRow, SettingsGroup
    from .source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ConfirmBar, address_words, button_for, color_button,
    )
    from .sources_panel import (
        ACCOUNT_COLORS, IPTV_ICONS, IPTV_TYPES, KIND_WORDS, _PageTitle,
    )
    from .two_line_list import status_dot
except ImportError:
    from a11y import announce_label, describe
    from add_source import SourceIcon, card, clear_layout, page_area
    from core.playlist_sync import UPDATE_LABELS, account_state
    from playlist_dialogs import channel_count
    from settings_widgets import SettingRow, SettingsGroup
    from source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ConfirmBar, address_words, button_for, color_button,
    )
    from sources_panel import (
        ACCOUNT_COLORS, IPTV_ICONS, IPTV_TYPES, KIND_WORDS, _PageTitle,
    )
    from two_line_list import status_dot

POLL_MS = 500


def _when(stamp):
    if not stamp:
        return ''
    day = time.strftime('%Y-%m-%d', time.localtime(stamp))
    clock = time.strftime('%H:%M', time.localtime(stamp))
    return f'today at {clock}' if day == time.strftime('%Y-%m-%d') else f'on {day}'


class DirectSourcePage(QWidget):
    """The page of a source played directly. ``host`` is the main window; ``host.direct`` does the work."""

    # What ``state`` says of a source may be new.
    states_changed = pyqtSignal()
    edited = pyqtSignal()
    removed = pyqtSignal(str)

    def __init__(self, host, close, parent=None):
        super().__init__(parent)
        self._host, self._close = host, close
        self._features = host.direct
        # {state id: what its saved list says}, and when the list read for it was new.
        self._found, self._stamps = {}, {}
        self._opened = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._make_page())
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow)

    def _make_page(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)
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
        self.show_btn = button_for('S&how Channels', 'Close this window and show these channels', self.show_channels)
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
        self.remove_btn = button_for('Re&move Source', 'Remove this source from TVHplayer', self.ask_remove)
        color_button(self.remove_btn)
        layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self._remove)
        layout.addWidget(self.confirm)
        return page_area(body)

    # What is shown ----------------------------------------------------------

    def start(self):
        """The window is open: read what the saved lists say, and follow updates."""
        self._timer.start(POLL_MS)
        self.read_all()

    def stop(self):
        self._timer.stop()

    def read_all(self):
        for source in self._host.direct_sources():
            self._read(source)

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

    def state(self, source):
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
        self.states_changed.emit()
        source = self._opened
        if source is None:
            return
        color, words = self.state(source)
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
        self.page_status.setVisible(bool(text))
        announce_label(self.page_status, text)

    def show_source(self, source):
        """Show the page of ``source``."""
        if source is self._opened:
            return
        self._opened = source
        self._say('')
        self.confirm.dismiss()
        clear_layout(self._icon_box)
        clear_layout(self._body)
        if source is None:
            return
        self._icon_box.addWidget(SourceIcon(
            getattr(self._host, 'icons_dir', ''), IPTV_ICONS.get(source.source_type, 'iptv'), KIND_WORDS['iptv']), 0,
                                 Qt.AlignmentFlag.AlignCenter)
        self._fill_page()
        self._sync()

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
        shown = self._host._direct_source() is source
        self.saved_btn = button_for('&Open…', 'Your favorites, and channels that changed or are gone' if shown
                                    else 'Show its channels first, then open this', self._show_saved, 'Saved channels')
        # They are matched with the channel selected in the main window.
        self.saved_btn.setEnabled(shown)
        group.add_row(SettingRow('Saved channels', '', self.saved_btn))
        self._body.addWidget(group)

    # What can be done -------------------------------------------------------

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
            self.edited.emit()

    def show_channels(self):
        self._host.select_direct_source(self._opened)
        self._close()

    def _show_saved(self):
        # It works beside the main window, whose selected channel can replace one that is gone.
        self._close()
        self._features.show_saved()

    def ask_remove(self):
        source = self._opened
        text = f'Remove {source.name} from TVHplayer? A playlist file is kept.'
        if self._features.recordings.pending(source.state_id):
            text += ' Its planned recordings are cancelled. What was recorded is kept.'
        self.confirm.ask(text)

    def _remove(self):
        source = self._opened
        self._opened = None
        self._host.remove_direct_source(source)
        self.removed.emit(source.name)
