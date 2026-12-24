"""Windows for direct playlists: settings, saved channels, choosing a guide and recordings."""

import os
import time
from datetime import datetime

from PyQt6.QtCore import QDateTime, Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

try:
    from .a11y import announce_label, buddy_label, describe, set_item_access
    from .core.library import CHANGED, DONE, FAILED, MISSED, MISSING, PENDING, RECORDING
    from .core.guide_grid import clock, day_label
    from .file_manager import show_in_file_manager
    from .source_form import SourceForm, fill_updates
except ImportError:
    from a11y import announce_label, buddy_label, describe, set_item_access
    from core.library import CHANGED, DONE, FAILED, MISSED, MISSING, PENDING, RECORDING
    from core.guide_grid import clock, day_label
    from file_manager import show_in_file_manager
    from source_form import SourceForm, fill_updates

_ID = Qt.ItemDataRole.UserRole


def _buttons(layout, *buttons):
    row = QHBoxLayout()
    for button in buttons:
        button.setAutoDefault(False)
        row.addWidget(button)
    row.addStretch(1)
    close = QPushButton('Close')
    close.setAutoDefault(False)
    row.addWidget(close)
    layout.addLayout(row)
    return close


class PlaylistSettingsDialog(QDialog):
    """Everything about one direct playlist: where it is read from, its name, updates and guide."""

    def __init__(self, host, source, guide, own_guide, finds, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f'Edit {source.name}')
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        self.source_form = SourceForm(host, source, server={'name': 'TVHplayer', 'url': 'direct', 'direct': True},
                                      parent=self)
        # It stays what it is; another kind is another source.
        self.source_form.kinds_row.hide()
        self.name_input = self.source_form.name_input
        layout.addWidget(self.source_form)
        form = QFormLayout()
        # The form has one too, but shows it only for a new source.
        self.update_combo = QComboBox()
        fill_updates(self.update_combo, host.playlist_updates())
        self.update_combo.setCurrentIndex(max(self.update_combo.findData(source.update_every), 0))
        describe(self.update_combo, description='When the playlist is read again to add new channels and remove old ones.')
        form.addRow(buddy_label('&Update automatically:', self.update_combo), self.update_combo)
        self.guide_input = QLineEdit(guide)
        self.guide_input.setPlaceholderText('From the playlist' if own_guide else 'Web address or file')
        describe(self.guide_input, 'TV guide', 'Web address or file of the TV guide for this playlist.')
        form.addRow(buddy_label('TV &guide:', self.guide_input), self.guide_input)
        self.find_check = QCheckBox('&Find free TV guides online for channels without one')
        self.find_check.setChecked(finds)
        form.addRow('', self.find_check)
        self.streams_input = QSpinBox()
        self.streams_input.setRange(0, 99)
        self.streams_input.setSpecialValueText('No limit known')
        self.streams_input.setValue(source.max_streams)
        describe(self.streams_input, 'Streams at a time', 'How many channels your provider lets you open at once.')
        if source.source_type == 'm3u':
            # An account says so itself.
            form.addRow(buddy_label('&Streams at a time:', self.streams_input), self.streams_input)
        layout.addLayout(form)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self):
        guide = self.guide_input.text().strip()
        if guide and not guide.lower().startswith(('http://', 'https://')) and not os.path.isfile(guide):
            self.status.show()
            announce_label(self.status, 'Enter a web address or an existing file for the guide.')
            self.guide_input.setFocus()
        elif self.source_form.read() is not None:
            # Otherwise the form said what is wrong.
            self.accept()

    def values(self):
        """The source as it is to be, a copy, and the rest."""
        request = self.source_form.read()
        source = request.source
        source.update_every = self.update_combo.currentData()
        if source.source_type == 'm3u':
            source.max_streams = self.streams_input.value()
        return {'source': source, 'finds': self.find_check.isChecked(), 'guide': self.guide_input.text().strip()}


class SavedChannelsDialog(QDialog):
    """Favourites and other chosen channels, those that need a decision first.

    It stays open beside the main window, whose selected channel can take the
    place of one that is gone.
    """

    def __init__(self, features, parent=None):
        super().__init__(parent)
        self.features = features
        self.setWindowTitle('Saved Channels')
        self.resize(520, 420)
        layout = QVBoxLayout(self)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.list = QListWidget()
        describe(self.list, 'Saved channels')
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        layout.addWidget(self.list, 1)
        self.accept_btn = QPushButton('&Keep This Channel')
        self.accept_btn.clicked.connect(self._accept)
        self.replace_btn = QPushButton('&Replace')
        self.replace_btn.clicked.connect(self._replace)
        self.remove_btn = QPushButton('Re&move')
        self.remove_btn.clicked.connect(self._remove)
        _buttons(layout, self.accept_btn, self.replace_btn, self.remove_btn).clicked.connect(self.close)
        features.changed.connect(self.fill)
        # The main window's selection has no single signal for every way it moves.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._sync)
        self._timer.start(500)
        self.fill()

    def fill(self):
        chosen = self.current()
        self.list.clear()
        saved = sorted(self.features.saved.values(), key=lambda item: (not item.state, item.shown_name.casefold()))
        for item in saved:
            state = {CHANGED: 'the provider changed this channel', MISSING: 'no longer in the playlist'}.get(item.state)
            words = state or ', '.join(filter(None, (
                'favorite' if item.favorite else '', 'own guide' if item.guide else '',
                'guide times moved' if item.guide_shift else '',
                f'renamed from {item.name}' if item.own_name else '', 'own number' if item.own_number else '',
                'to be recorded' if self.features.has_recording(item.uuid) else ''))) or 'saved'
            row = QListWidgetItem(f'{item.shown_name} — {words}')
            row.setData(_ID, item.id)
            set_item_access(row, f'{item.shown_name}, {words}')
            self.list.addItem(row)
            if chosen is not None and item.id == chosen.id:
                self.list.setCurrentItem(row)
        doubtful = sum(1 for item in saved if item.state)
        self.note.setText('You have no saved channels in this playlist.' if not saved else
                          'Select a channel in the main window to use it in place of one that is gone.' if doubtful else
                          'Your saved channels are all in the playlist.')
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        self._sync()

    def current(self):
        row = self.list.currentItem()
        number = row.data(_ID) if row is not None else None
        return next((item for item in self.features.saved.values() if item.id == number), None)

    def _sync(self):
        item = self.current()
        other = self.features.host.selected_channel()
        self.accept_btn.setEnabled(item is not None and item.state == CHANGED)
        usable = item is not None and bool(item.state) and other is not None and other.uuid != item.uuid
        self.replace_btn.setEnabled(usable)
        self.replace_btn.setText(f"&Replace With {other.name.replace('&', '&&')[:30]}" if usable else '&Replace')
        self.remove_btn.setEnabled(item is not None)

    def _accept(self):
        self.features.accept_changed(self.current())

    def _replace(self):
        self.features.replace_saved(self.current(), self.features.host.selected_channel())

    def _remove(self):
        item = self.current()
        if self.features.has_recording(item.uuid) and QMessageBox.question(
                self, 'Remove Saved Channel', f'Remove {item.shown_name} and the recordings planned on it?'
        ) != QMessageBox.StandardButton.Yes:
            return
        self.features.remove_saved(item)


class ChooseStationDialog(QDialog):
    """Which channel of the guide belongs to a channel of the playlist."""

    def __init__(self, features, channel, parent=None):
        super().__init__(parent)
        self.features, self.channel = features, channel
        self.setWindowTitle(f'Guide for {channel.name}')
        self.resize(420, 420)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('Channel name')
        describe(self.search, 'Search the guide')
        layout.addWidget(self.search)
        self.list = QListWidget()
        describe(self.list, "The guide's channels")
        layout.addWidget(self.list, 1)
        self.shift_spin = QSpinBox()
        self.shift_spin.setRange(-1440, 1440)
        self.shift_spin.setSingleStep(15)
        self.shift_spin.setSuffix(' min')
        describe(self.shift_spin, 'Show programmes later by', "Use this when the guide's times are wrong for the channel.")
        row = QHBoxLayout()
        row.addWidget(buddy_label('Show programmes &later by:', self.shift_spin))
        row.addWidget(self.shift_spin)
        row.addStretch(1)
        layout.addLayout(row)
        # The shift it has now, once known, and whether the user set another.
        self._shift, self._touched = None, False
        self.shift_spin.valueChanged.connect(self._shift_changed)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.own_btn = buttons.addButton("&Playlist's Own Guide", QDialogButtonBox.ButtonRole.ResetRole)
        self.own_btn.clicked.connect(self._reset)
        key = channel.uuid.partition('-')[2]
        self.own_btn.setEnabled(key in features.assigned() or key in features.shifts())
        self.ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setEnabled(False)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.currentItemChanged.connect(self._station_changed)
        self.list.itemActivated.connect(self._save_station)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._read)
        self.search.textChanged.connect(lambda _text: self._timer.start(200))
        features.current_guide(channel, self._current_known)
        self._read()

    def _read(self):
        text = self.search.text()

        def found(stations, error):
            if text != self.search.text() or not self.isVisible() and self.result():
                return
            self.list.clear()
            for key, name in stations or []:
                item = QListWidgetItem(name)
                item.setData(_ID, key)
                self.list.addItem(item)
            if text and not stations:
                announce_label(self.status, 'No channels found.')

        self.features.find_stations(text, found)

    def _set_shift(self, minutes):
        self.shift_spin.blockSignals(True)
        self.shift_spin.setValue(minutes)
        self.shift_spin.blockSignals(False)

    def _current_known(self, current, error):
        if error is not None:
            return
        name, self._shift = current
        if not self._touched and self.list.currentItem() is None:
            self._set_shift(self._shift)
        announce_label(self.status, f'Now: {name}' if name else 'This channel has no programmes now.')

    def _shift_changed(self, _minutes):
        self._touched = True
        self._sync()

    def _station_changed(self, item, _old):
        if not self._touched:
            # What was right for the last one says nothing about another.
            self._set_shift(0 if item is not None else self._shift or 0)
        self._sync()

    def _sync(self):
        moved = self._touched and self._shift is not None and self.shift_spin.value() != self._shift
        self.ok_btn.setEnabled(self.list.currentItem() is not None or moved)

    def _save(self):
        item = self.list.currentItem()
        if item is not None:
            self._save_station(item)
            return
        self.features.set_shift(self.channel, self.shift_spin.value())
        self.accept()

    def _save_station(self, item):
        self.features.set_guide(self.channel, item.data(_ID), self.shift_spin.value())
        self.accept()

    def _reset(self):
        self.features.set_guide(self.channel, '')
        self.accept()


def when_words(start, stop, now=None):
    return f'{day_label(start, int(now or time.time()))} {clock(start)}–{clock(stop)}'


class RecordingsDialog(QDialog):
    """Recordings of direct playlists: planned, under way and finished."""

    def __init__(self, features, parent=None):
        super().__init__(parent)
        self.features = features
        self.setWindowTitle('Recordings')
        self.resize(620, 420)
        layout = QVBoxLayout(self)
        note = QLabel('Planned recordings are made while TVHplayer is open and the computer is awake.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list = QListWidget()
        describe(self.list, 'Recordings')
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        layout.addWidget(self.list, 1)
        self.add_btn = QPushButton('&Plan a Recording…')
        self.add_btn.clicked.connect(features.plan_recording)
        self.stop_btn = QPushButton('&Cancel')
        self.stop_btn.clicked.connect(lambda: features.recordings.cancel(self.current().id))
        self.show_btn = QPushButton('&Show File')
        self.show_btn.clicked.connect(lambda: show_in_file_manager(self.current().file))
        self.remove_btn = QPushButton('Remove From &List')
        self.remove_btn.clicked.connect(lambda: features.recordings.remove(self.current().id))
        _buttons(layout, self.add_btn, self.stop_btn, self.show_btn, self.remove_btn).clicked.connect(self.close)
        features.recordings.changed.connect(self.fill)
        self.fill()

    def fill(self):
        chosen, scroll = self.current(), self.list.verticalScrollBar().value()
        self.list.clear()
        items = self.features.recordings.items
        order = [item for item in items if item.state in PENDING]
        order += [item for item in reversed(items) if item.state not in PENDING]
        for item in order:
            state = {RECORDING: 'recording now', DONE: 'recorded', FAILED: 'failed', MISSED: 'missed'}.get(
                item.state, 'planned')
            text = f'{item.title} — {item.channel_name}\n{when_words(item.start, item.stop)}, {state}'
            if item.early or item.late:
                text += f', with extra time from {clock(item.begins)} to {clock(item.ends)}'
            if item.message:
                text += f'. {item.message}'
            row = QListWidgetItem(text)
            row.setData(_ID, item.id)
            set_item_access(row, text.replace('\n', ', '))
            self.list.addItem(row)
            if chosen is not None and chosen.id == item.id:
                self.list.setCurrentItem(row)
        self.list.verticalScrollBar().setValue(scroll)
        self._sync()

    def current(self):
        row = self.list.currentItem()
        number = row.data(_ID) if row is not None else None
        return next((item for item in self.features.recordings.items if item.id == number), None)

    def _sync(self):
        item = self.current()
        pending = item is not None and item.state in PENDING
        self.stop_btn.setEnabled(pending)
        self.stop_btn.setText('&Stop' if pending and self.features.recordings.is_active(item.id) else '&Cancel')
        self.show_btn.setEnabled(item is not None and bool(item.file) and os.path.exists(item.file))
        self.remove_btn.setEnabled(item is not None and not pending)


class PlanRecordingDialog(QDialog):
    """Record a channel at a time the user sets."""

    def __init__(self, channel, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f'Record {channel.name}')
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title_input = QLineEdit(channel.name)
        form.addRow(buddy_label('&Title:', self.title_input), self.title_input)
        begin = QDateTime.fromSecsSinceEpoch(int(time.time()) // 300 * 300 + 300)
        self.start_input = QDateTimeEdit(begin)
        self.start_input.setCalendarPopup(True)
        form.addRow(buddy_label('&Start:', self.start_input), self.start_input)
        self.minutes_input = QSpinBox()
        self.minutes_input.setRange(1, 24 * 60)
        self.minutes_input.setSingleStep(15)
        self.minutes_input.setValue(60)
        self.minutes_input.setSuffix(' min')
        form.addRow(buddy_label('&Length:', self.minutes_input), self.minutes_input)
        layout.addLayout(form)
        self.status = QLabel()
        self.status.hide()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._check)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _check(self):
        _title, _start, stop = self.values()
        if stop > time.time():
            self.accept()
            return
        self.status.show()
        announce_label(self.status, 'That time has passed.')
        self.start_input.setFocus()

    def values(self):
        start = self.start_input.dateTime().toSecsSinceEpoch()
        return ' '.join(self.title_input.text().split()) or 'Recording', start, start + self.minutes_input.value() * 60


def recording_file_name(title, channel_name, when: datetime, extension):
    """Safe on every file system."""
    import re

    name = title if title == channel_name else f'{title} - {channel_name}'
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', name).strip(' ._')[:120] or 'recording'
    return f"{safe}_{when.strftime('%Y%m%d_%H%M%S')}.{extension}"
