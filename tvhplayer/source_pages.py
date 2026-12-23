"""The parts of a source's page in Manage Sources: its tuners, channels, settings, and the steps opened from it."""

from __future__ import annotations

import re
import sys
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast
    from .add_source import ChoiceCard, DeviceRow, PlacePicker, ScanView, _Section, card, clear_layout, heading, page_area, run_unwatched, search_button, small, Calls
    from .core.channel_edit import check_number
    from .core.playlist import xtream_account
    from .core.playlist_sync import account_state, health_counts
    from .core.source_streams import add_stream, make_channel, read_streams, remove_stream, save_stream
    from .core.stalker import portal_account
    from .core.tuner_setup import discover_satip, scan_regions
    from .core.tuner_sources import (
        KIND_OF_CLASS, SATELLITE, Prepared, change_source, copy_tuners, devices, place_of, places, scan_results, set_devices, source_settings,
        tuner_networks,
    )
    from .core.tuners import read_tuners
    from .playlist_dialogs import ChannelChooser, SourceEditor, channel_count, found_text, group_count, health_details, health_text
    from .settings_widgets import SettingRow, SettingsGroup, ToggleSwitch
    from .source_form import PORTAL, XTREAM, fill_updates
    from .two_line_list import status_dot
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast
    from add_source import ChoiceCard, DeviceRow, PlacePicker, ScanView, _Section, card, clear_layout, heading, page_area, run_unwatched, search_button, small, Calls
    from core.channel_edit import check_number
    from core.playlist import xtream_account
    from core.playlist_sync import account_state, health_counts
    from core.source_streams import add_stream, make_channel, read_streams, remove_stream, save_stream
    from core.stalker import portal_account
    from core.tuner_setup import discover_satip, scan_regions
    from core.tuner_sources import (
        KIND_OF_CLASS, SATELLITE, Prepared, change_source, copy_tuners, devices, place_of, places, scan_results, set_devices, source_settings,
        tuner_networks,
    )
    from core.tuners import read_tuners
    from playlist_dialogs import ChannelChooser, SourceEditor, channel_count, found_text, group_count, health_details, health_text
    from settings_widgets import SettingRow, SettingsGroup, ToggleSwitch
    from source_form import PORTAL, XTREAM, fill_updates
    from two_line_list import status_dot

OK_COLOR, BUSY_COLOR, IDLE_COLOR, NEWS_COLOR, BAD_COLOR = '#2e8b57', '#2563eb', '#9ca3af', '#c77700', '#dc2626'
# Looking for network tuners takes the server a few seconds.
DISCOVERY_WAIT_SECONDS = 4
# A source can have thousands of streams; this many rows are made at a time.
STREAM_ROWS = 50
RECEIVER = {'aerial': 'antenna', 'cable': 'cable', 'satellite': 'dish'}


class TintedBar(QFrame):
    """A line that stands out, tinted in ``color``: a title, words under it, and buttons at the end."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = color
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = _Section('')
        self.text = QLabel('')
        for label in (self.title, self.text):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumWidth(1)
            words.addWidget(label)
        row.addLayout(words, 1)
        self.row = row

    def say(self, title, text=''):
        self.text.setText(text)
        self.text.setVisible(bool(text))
        if self.title.text() != title:
            announce_label(self.title, title)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(self._color)
        fill.setAlpha(38)
        edge = QColor(self._color) if prefers_high_contrast() else Qt.GlobalColor.transparent
        painter.setPen(edge)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


class ConfirmBar(TintedBar):
    """Asks before something is removed, in place of the button that asked for it."""

    confirmed = pyqtSignal()

    def __init__(self, asker, parent=None):
        super().__init__(BAD_COLOR, parent)
        self._asker = asker
        self.keep_btn = QPushButton('&Keep')
        self.remove_btn = QPushButton('&Remove')
        explain(self.keep_btn, 'Leave everything as it is')
        explain(self.remove_btn, 'This cannot be undone')
        color_button(self.remove_btn)
        self.keep_btn.clicked.connect(self.dismiss)
        self.remove_btn.clicked.connect(self._confirm)
        self.row.addWidget(self.keep_btn)
        self.row.addWidget(self.remove_btn)
        self.hide()

    def ask(self, question):
        self._asker.hide()
        self.show()
        self.say(question)
        self.keep_btn.setFocus()
        bring_into_view(self)

    def dismiss(self):
        """Back to the button. Its focus too, when it was here."""
        focused = self.isAncestorOf(self.focusWidget()) if self.focusWidget() is not None else False
        self.hide()
        self._asker.show()
        if focused:
            self._asker.setFocus()

    def _confirm(self):
        self.dismiss()
        self.confirmed.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            # Here it means no, not to close the window.
            self.dismiss()
            return
        super().keyPressEvent(event)


def bring_into_view(widget):
    """Scroll the page to ``widget``, once it has its place there."""
    def scroll():
        try:
            parent = widget.parentWidget()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parentWidget()
            if parent is not None and widget.isVisible():
                parent.ensureWidgetVisible(widget, 0, 10)
        except RuntimeError:
            pass  # The page was left meanwhile.

    QTimer.singleShot(0, scroll)


def color_button(button):
    """Red words on a button that removes something."""
    dark = button.palette().color(QPalette.ColorRole.Button).lightness() < 128
    palette = button.palette()
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.ButtonText, QColor('#ff9a8c' if dark else '#a3281b'))
    button.setPalette(palette)


class WheelGuard(QObject):
    """Scrolls the page when the wheel turns over a field that is not in use, rather than changing it."""

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def guard(self, form):
        for field in [*form.findChildren(QSpinBox), *form.findChildren(QComboBox)]:
            # Without this the wheel itself gives the field the focus.
            field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            field.installEventFilter(self)


def button_for(text, words, slot, name=''):
    button = QPushButton(text)
    button.setAutoDefault(False)
    explain(button, words, name or text.replace('&', '').rstrip('…'))
    button.clicked.connect(lambda: slot())
    return button


def more_button(words):
    button = QToolButton()
    button.setText('More &Options')
    button.setCheckable(True)
    button.setAutoRaise(True)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.setArrowType(Qt.ArrowType.RightArrow)
    explain(button, words, 'More options')
    return button


def set_words(row, text):
    """The line under a row's title. A long address must not push the button at its end out of the window."""
    row.description.setMinimumWidth(1)
    if row.description.text() != text:
        row.description.setText(text)
    row.description.setVisible(bool(text))


class SourcePart(QWidget):
    """A part of the page of one source.

    What it reads is dropped once the page is left. A change goes on, and
    ``left`` is called when one ends after that.
    """

    # The source is another one on the server now; with what to tell, if anything.
    changed = pyqtSignal(str)
    # Something to tell, or '' to take it back.
    said = pyqtSignal(str)

    def __init__(self, server, source, parent=None):
        super().__init__(parent)
        self._server, self._source = server, source
        self._calls = Calls(self)
        self._closed = False
        self.left = lambda: None
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(14)

    def call(self, fn, slot):
        self._calls.start(self._server, fn, slot)

    def write(self, fn, slot):
        """``slot(result, error)`` also comes after the page was left; look at ``_closed`` before touching widgets."""
        box = []

        def ended(error):
            slot(box[0] if box else None, error)
            if self._closed:
                self.left()

        run_unwatched(self._server, lambda admin: box.append(fn(admin)), ended)

    def show_source(self, source):
        """The same source, as the server has it now."""
        self._source = source

    def close_down(self):
        self._closed = True
        self._calls.drop()


# Antennas, cables and dishes -------------------------------------------------------


class TunersCard(SourcePart):
    """Which tuners receive a source, taken at once. Its channels stay as they are."""

    INTRO = 'Choose tuners to use with this source.'

    def __init__(self, host, server, source, parent=None):
        super().__init__(server, source, parent)
        self._host = host
        # Devices by uuid; those the server uses, and those the boxes say.
        self._devices = {}
        self._used = set()
        self._wanted = set()
        self._saving = False
        self.rows = []
        frame, inner = card()
        inner.setContentsMargins(14, 12, 14, 8)
        head = QHBoxLayout()
        head.addWidget(_Section('Tuners'), 1)
        self.look_btn = search_button(getattr(host, 'icons_dir', ''))
        self.look_btn.clicked.connect(lambda: self.read(look=True))
        head.addWidget(self.look_btn)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addLayout(head)
        self.status = small(self.INTRO)
        words.addWidget(self.status)
        inner.addLayout(words)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(8)
        inner.addLayout(self._rows)
        self.layout_.addWidget(frame)
        self.read()

    def read(self, look=False):
        uuid, signal = self._source.uuid, self._source.signal
        self.look_btn.setEnabled(False)
        announce_label(self.status, 'Looking for tuners…')
        before = set(self._devices)

        def read(admin):
            if look:
                try:
                    discover_satip(admin)
                    time.sleep(DISCOVERY_WAIT_SECONDS)
                except Exception:
                    pass  # A build without SAT>IP still lists its own tuners.
            kind = KIND_OF_CLASS.get(admin.node_classes([uuid]).get(uuid) or '')
            found = [device for device in devices(read_tuners(admin))
                     if any(tuner.kind == kind for tuner in device.tuners)]
            nets = {tuner.uuid: tuner_networks(admin, tuner) for device in found for tuner in device.tuners}
            used = {device.uuid for device in found if any(uuid in nets[tuner.uuid] for tuner in device.of(signal))}
            free = {device.uuid for device in found if not any(nets[tuner.uuid] for tuner in device.tuners)}
            return found, used, free

        self.call(read, lambda result, error: self._found(result, error, before if look else None))

    def _found(self, result, error, before):
        self.look_btn.setEnabled(True)
        if error:
            announce_label(self.status, f'Could not look for tuners: {error}')
            return
        found, used, free = result
        if not self._saving and self._wanted == self._used:
            # Otherwise a choice made meanwhile is newer than this answer.
            self._used, self._wanted = set(used), set(used)
        self._devices = {device.uuid: device for device in found}
        known = set(self._host.known_tuner_devices(self._server))
        clear_layout(self._rows)
        self.rows = []
        for device in found:
            row = DeviceRow(getattr(self._host, 'icons_dir', ''), device, self._source.signal, device.uuid in self._wanted,
                            new=device.uuid in free and device.uuid not in known)
            row.check.toggled.connect(lambda on, uuid=device.uuid: self._choose([uuid], on))
            self._rows.addWidget(row)
            self.rows.append(row)
        announce_label(self.status, 'The server has no tuner for this.' if not found else
                       'No other tuners found.' if before and not set(self._devices) - before else self.INTRO)

    def use(self, found):
        """Use these devices too."""
        for device in found:
            self._devices.setdefault(device.uuid, device)
        self._choose([device.uuid for device in found], True)

    def seen(self):
        """Tuners shown here are no longer new."""
        if self._devices:
            self._host.remember_tuner_devices(self._server, list(self._devices))

    def _choose(self, uuids, on):
        self._wanted = self._wanted | set(uuids) if on else self._wanted - set(uuids)
        self._show_wanted()
        self._save()

    def _show_wanted(self):
        for row in self.rows:
            row.check.blockSignals(True)
            row.check.setChecked(row.device.uuid in self._wanted)
            row.check.blockSignals(False)

    def _save(self):
        """One change at a time; what is chosen meanwhile goes after it."""
        if self._saving or self._wanted == self._used:
            return
        self._saving = True
        wanted = set(self._wanted)
        on, off = wanted - self._used, self._used - wanted
        uuid, signal = self._source.uuid, self._source.signal
        self.seen()

        def saved(_result, error):
            self._saving = False
            if not error:
                self._used = wanted
                self._save()
            else:
                self._wanted = set(self._used)
            if self._closed:
                return
            self._show_wanted()
            if error:
                # Some of it may have been done.
                self.read()
            if not self._saving:
                self.changed.emit(f'Could not save the tuners: {error}' if error else '')

        def change(admin):
            # As they are now: what else a tuner receives may have changed since the list was read.
            found = devices(read_tuners(admin))
            set_devices(admin, uuid, signal, [device for device in found if device.uuid in on],
                        [device for device in found if device.uuid in off])

        self.write(change, saved)


def _services_on(words):
    """How many services a line of ``scan_results`` says were received."""
    found = re.match(r'(\d+) service', words)
    return int(found[1]) if found else 0


def scan_words(results):
    """What the last scan came to, from the lines of ``scan_results``."""
    if not results:
        return 'Nothing has been scanned yet.'
    counts = [count for count in (_services_on(words) for _name, words in results) if count]
    total = sum(counts)
    text = f"{'1 service' if total == 1 else f'{total:,} services'} on {len(counts)} {'frequency' if len(counts) == 1 else 'frequencies'}" if counts \
        else 'No services'
    silent = sum(words == 'No signal' for _name, words in results)
    return f'{text}, no signal on {silent}' if silent else text


class LastScanCard(SourcePart):
    """What was received on each frequency."""

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, parent)
        self.show_btn = button_for('Sho&w', 'See how many services were found on each frequency', self._flip, 'Show frequencies')
        self.group = SettingsGroup()
        self.row = self.group.add_row(SettingRow('Last scan', 'Reading…', self.show_btn))
        self.row.description.setToolTip('Services are TV, radio and data. Not all of them become channels')
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Frequency', 'Received'])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setTabKeyNavigation(False)
        self.table.setFixedHeight(200)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        describe(self.table, 'Frequencies')
        self.group.add_row(self.table)
        self.group.set_row_visible(self.table, False)
        self.layout_.addWidget(self.group)
        self.show_btn.setEnabled(False)
        self.read()

    def read(self):
        uuid = self._source.uuid
        self.call(lambda admin: scan_results(admin, uuid), self._show)

    def _show(self, results, error):
        set_words(self.row, f'Could not read the frequencies: {error}' if error else scan_words(results))
        self.show_btn.setEnabled(bool(results))
        self.table.setRowCount(len(results or []))
        for row, texts in enumerate(results or []):
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                if _services_on(texts[1]):
                    # Those that brought something stand out.
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row, column, item)

    def _flip(self):
        on = self.table.isHidden()
        self.group.set_row_visible(self.table, on)
        self.show_btn.setText('&Hide' if on else 'Sho&w')
        self.show_btn.setAccessibleName('Hide frequencies' if on else 'Show frequencies')
        if on:
            bring_into_view(self.table)


class NameCard(SourcePart):
    """The name of a source. The user's own is kept on the server; without one it is called by its place."""

    def __init__(self, host, server, source, parent=None):
        super().__init__(server, source, parent)
        self._host = host
        self.edit_btn = button_for('&Edit…', 'Give it a name of your own', self.edit)
        self.group = SettingsGroup()
        self.row = self.group.add_row(SettingRow('Name', source.name, self.edit_btn))
        self.row.description.setTextFormat(Qt.TextFormat.PlainText)
        self.fields = QWidget()
        form = QVBoxLayout(self.fields)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(8)
        self.name_input = QLineEdit()
        self.name_input.setMaxLength(100)
        form.addWidget(buddy_label('&Name:', self.name_input))
        form.addWidget(self.name_input)
        self.hint = small()
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        form.addWidget(self.hint)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.status.hide()
        form.addWidget(self.status)
        self.cancel_btn = button_for('Cancel', 'Go back without changing anything', self.close_editor)
        self.save_btn = button_for('&Save', 'Keep this name on the server', self._save)
        self.save_btn.setProperty('primary', True)
        self.name_input.returnPressed.connect(self.save_btn.click)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        form.addLayout(buttons)
        self.group.add_row(self.fields)
        self.group.set_row_visible(self.fields, False)
        self.layout_.addWidget(self.group)

    def show_source(self, source):
        super().show_source(source)
        set_words(self.row, source.name)

    def _say(self, text):
        self.status.setVisible(bool(text))
        announce_label(self.status, text)

    def edit(self):
        usual = self._source.usual_name()
        self.name_input.setText('' if self._source.name == usual else self._source.name)
        self.name_input.setPlaceholderText(usual)
        self.hint.setText(f'Leave it empty to call it {usual}.' if usual else '')
        self.hint.setVisible(bool(usual))
        self._say('')
        self.group.set_row_visible(self.row, False)
        self.group.set_row_visible(self.fields, True)
        self.name_input.setFocus()
        bring_into_view(self.fields)

    def close_editor(self):
        self.group.set_row_visible(self.fields, False)
        self.group.set_row_visible(self.row, True)
        self.edit_btn.setFocus()

    def _save(self):
        source = self._source
        name = ' '.join(self.name_input.text().split())
        if not name and not source.place:
            self._say('Give this source a name.')
            self.name_input.setFocus()
            return
        if (name or source.usual_name()) == source.name:
            self.close_editor()
            return
        if name and source.place:
            # Before the server has the name: from then on only this tells which place it is for.
            self._host.remember_source_place(self._server, source.uuid, source.place)
        self.fields.setEnabled(False)
        self._say('Saving…')

        def saved(_result, error):
            if self._closed:
                return
            self.fields.setEnabled(True)
            if error:
                self._say(f'Could not save: {error}')
                return
            self.close_editor()
            self.changed.emit('')

        self.write(lambda admin: change_source(admin, source.uuid, {'networkname': name or source.place}), saved)


class ScanStep(SourcePart):
    """Scan an antenna, cable or dish: again for new channels, or for another place it is to receive instead."""

    OTHER = {
        'aerial': 'Switch to another transmitter or re&gion',
        'cable': 'Switch to another re&gion or provider',
        'satellite': 'Switch to another &satellite',
    }
    # Over, with the channels it made.
    ended = pyqtSignal()

    def __init__(self, server, source, advice='', parent=None):
        super().__init__(server, source, parent)
        self.view = None
        self.added = 0
        self._advice = advice
        # What the server calls the place it receives now.
        self._current = ''
        # Called once the old channels are gone, also after this page was left.
        self.replaced = None
        dish = source.signal == SATELLITE
        self.page = QWidget()
        page = QVBoxLayout(self.page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(14)
        page.addWidget(heading(f'Scan {source.name}'))
        self.same_radio = QRadioButton('&Rescan')
        self.other_radio = QRadioButton(self.OTHER[source.signal])
        self.group = QButtonGroup(self)
        for radio in (self.same_radio, self.other_radio):
            self.group.addButton(radio)
        page.addWidget(ChoiceCard(self.same_radio, 'Looks for new channels. Existing channels stay.'))
        other = ChoiceCard(self.other_radio, (
            f'Replaces the {channel_count(source.channels)} from {source.name}. They stay until the scan has found '
            'new ones. Recordings scheduled on them may need to be set again.') if source.channels
            else f'Replaces {source.name}.')
        page.addWidget(other)
        self.choice = QWidget()
        choice = QVBoxLayout(self.choice)
        choice.setContentsMargins(0, 0, 0, 0)
        self.picker = PlacePicker(satellite=dish)
        choice.addWidget(self.picker)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        choice.addWidget(self.status)
        self.choice.hide()
        other.body.addWidget(self.choice)
        page.addStretch(1)
        self.area = page_area(self.page)
        self.layout_.addWidget(self.area, 1)
        self.scan_btn = button_for('&Scan', 'This takes a few minutes, and you can keep watching meanwhile', self._scan)
        self.scan_btn.setProperty('primary', True)
        self.cancel_btn = button_for('Cancel', 'Go back without scanning', self.ended.emit)
        self.again_btn = button_for('&Back to Scan', 'Choose again what to scan for', self._again)
        self.done_btn = button_for('&Done', 'Go back to the source', self.ended.emit)
        self.done_btn.setProperty('primary', True)
        self.stop_btn = button_for('S&top', 'Stop the scan and keep the channels you had', self._stop)
        row = QHBoxLayout()
        row.addStretch(1)
        for button in (self.cancel_btn, self.scan_btn, self.stop_btn, self.again_btn, self.done_btn):
            row.addWidget(button)
        self.layout_.addLayout(row)
        self.same_radio.setChecked(True)
        self.same_radio.toggled.connect(lambda _on: self._sync())
        self.picker.changed.connect(self._sync)
        announce_label(self.status, 'Reading the list of satellites…' if dish else 'Reading the list of places…')
        uuid = source.uuid
        canonical = sys.platform == 'win32' and bool(server.get('builtin'))

        def read(admin):
            kind = KIND_OF_CLASS[admin.node_classes([uuid])[uuid]]
            name = next((row.get('networkname') for row in admin.list_networks() if row.get('uuid') == uuid), '')
            return places(kind, scan_regions(admin, kind, canonical=canonical)), name

        self.call(read, self._places_read)
        self._sync()

    def _places_read(self, result, error):
        found, name = result or ([], '')
        # Also when the user calls it something else.
        self._current = place_of(name, self._source.place) or name
        announce_label(self.status, f'Could not read the list: {error}' if error else '')
        self.picker.set_places(found)
        self._sync()

    def _sync(self):
        other = self.other_radio.isChecked()
        self.choice.setVisible(other)
        choosing, scanning = self.view is None, self.view is not None and self.view.running
        self.scan_btn.setEnabled(not other or self.picker.place() is not None)
        for button, shown in ((self.cancel_btn, choosing), (self.scan_btn, choosing), (self.stop_btn, scanning),
                              (self.again_btn, not choosing and not scanning and not self._moved),
                              (self.done_btn, not choosing and not scanning)):
            button.setVisible(shown)

    # The source was replaced: there is no old one to scan again.
    _moved = False

    def _scan(self):
        place = self.picker.place() if self.other_radio.isChecked() else None
        if self.other_radio.isChecked() and place is None:
            return
        uuid = self._source.uuid
        moves = place is not None and place.network != self._current
        self.area.hide()
        self.view = ScanView(self._server, f'Scanning for {place.label}' if moves else f'Scanning {self._source.name}')
        self.view.ended.connect(lambda added: self._over(added, moves))
        self.layout_.insertWidget(0, self.view, 1)
        if not moves:
            # The place it has already is only looked through again.
            self.view.start(network=uuid, advice=self._advice)
        else:
            def make(admin):
                made = [copy_tuners(admin, uuid, place)]
                return Prepared(made, made)

            self.view.replaced = self.replaced
            self.view.start(make, advice=self._advice, replaces=uuid)
        self._sync()
        self.stop_btn.setFocus()

    def _over(self, added, moves):
        self.added += added
        self._moved = moves and bool(added)
        self._sync()
        self.done_btn.setFocus()

    def _stop(self):
        self.view.stop()
        self.view.progress.setRange(0, 1)
        announce_label(self.view.status, 'Scan stopped. Your channels were kept.')
        self._sync()
        self.done_btn.setFocus()

    def _again(self):
        view, self.view = self.view, None
        self.layout_.removeWidget(view)
        view.hide()
        view.deleteLater()
        self.area.show()
        self._sync()
        self.scan_btn.setFocus()

    def words(self):
        """What came of the last scan."""
        return self.view.status.text() if self.view is not None and self.view.finished else ''

    def close_down(self):
        if self.view is not None:
            self.view.stop()
        super().close_down()


# IPTV added here -------------------------------------------------------------------


class ChooseStep(QWidget):
    """Select which channels of a source are in the channel list. ``answered`` says whether to save."""

    answered = pyqtSignal(bool)

    def __init__(self, plans, source, intro='', parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(heading('Select channels'))
        self.intro = QLabel(intro or found_text(source.name, plans))
        self.intro.setTextFormat(Qt.TextFormat.PlainText)
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)
        self.chooser = ChannelChooser(plans, source, self)
        layout.addWidget(self.chooser, 1)
        self.cancel_btn = button_for('Cancel', 'Go back without changing anything', lambda: self.answered.emit(False))
        self.save_btn = button_for('&Save', 'Put the selected channels in your list', lambda: self.answered.emit(True))
        self.save_btn.setProperty('primary', True)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        layout.addLayout(row)
        self.chooser.changed.connect(self._sync)
        self._sync()

    def _sync(self):
        self.save_btn.setEnabled(self.chooser.any_chosen())


def _short(text, limit=70):
    """``text`` without its middle when it is long: an address cannot be wrapped."""
    if len(text) <= limit:
        return text
    return f'{text[:limit * 2 // 3]}…{text[-limit // 3:]}'


def address_words(source):
    """``(title, words)`` for where a playlist comes from, without its password."""
    if source.source_type == XTREAM:
        base, user, _password = xtream_account(source.location)
        return 'Account', f'{base}, user {user}' if user else base
    if source.source_type == PORTAL:
        server, account = portal_account(source.location)
        return 'Account', f"{server}, {account['mac']}"
    try:
        parts = urlsplit(source.location)
        web = parts.scheme in ('http', 'https') and bool(parts.hostname)
    except ValueError:
        parts, web = None, False
    if not web:
        return 'File', source.location
    # Many providers put the user name and password in the address.
    host = parts.netloc.rpartition('@')[2]
    return 'Address', f"{parts.scheme}://{host}{parts.path}{'?…' if parts.query else ''}"


class PlaylistParts(SourcePart):
    """The channels, updates and account of an IPTV source. ``server`` is None once its server was removed."""

    choose = pyqtSignal()
    update_chosen = pyqtSignal(str)
    # The editor saved, or a move to a new address began or ended.
    edited = pyqtSignal()
    editing_changed = pyqtSignal()

    def __init__(self, host, server, source, parent=None):
        super().__init__(server, source, parent)
        self._host = host
        self.editor = None
        self.channels_group = SettingsGroup()
        self.choose_btn = button_for('&Select Channels…', 'Pick which channels you want in your list', self.choose.emit)
        self.channels_row = self.channels_group.add_row(SettingRow('Channels', ' ', self.choose_btn))
        self.check_row = self.channels_group.add_row(SettingRow('Channel check', ' '))
        # The number of channels that do not work opens the list of them.
        self.check_label = self.check_row.description
        self.check_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.check_label.linkActivated.connect(lambda _link: self._show_failed(self.failed_list.isHidden()))
        self.failed_list = QPlainTextEdit()
        self.failed_list.setReadOnly(True)
        self.failed_list.setTabChangesFocus(True)
        self.failed_list.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.failed_list.setFixedHeight(160)
        self.failed_list.setFrameShape(QFrame.Shape.NoFrame)
        self.failed_list.document().setDocumentMargin(14)
        describe(self.failed_list, 'Channels that need attention')
        self.channels_group.add_row(self.failed_list)
        self.channels_group.set_row_visible(self.failed_list, False)
        self.layout_.addWidget(self.channels_group)

        self.account_group = SettingsGroup()
        self.update_combo = QComboBox()
        fill_updates(self.update_combo, host.playlist_updates())
        describe(self.update_combo, 'Update automatically', 'Adds new channels and removes those that are gone')
        self.update_combo.currentIndexChanged.connect(lambda _index: self.update_chosen.emit(self.update_combo.currentData()))
        self.account_group.add_row(SettingRow(
            'Update automatically', 'Adds new channels and removes those that are gone', self.update_combo))
        self.edit_btn = button_for('&Edit…', 'Change its name, address or login', self.edit)
        self.account_row = self.account_group.add_row(SettingRow('Account', ' ', self.edit_btn))
        self.account_row.description.setTextFormat(Qt.TextFormat.PlainText)
        self.editor_box = QWidget()
        self._editor_box = QVBoxLayout(self.editor_box)
        self._editor_box.setContentsMargins(16, 14, 16, 14)
        self.account_group.add_row(self.editor_box)
        self.account_group.set_row_visible(self.editor_box, False)
        self.layout_.addWidget(self.account_group)
        self.show_source(source)

    def show_source(self, source):
        super().show_source(source)
        count = len(source.muxes)
        groups = len(source.tags)
        set_words(self.channels_row, 'No channels yet' if not count else
                  f'{channel_count(count)} in {group_count(groups)}' if groups > 1 else channel_count(count))
        counts = health_counts(source)
        # Before any check there is nothing to say: "170 not checked yet" sounded like something to put right.
        checked = counts['working'] or counts['failed'] or counts['checking']
        self.channels_group.set_row_visible(self.check_row, bool(checked))
        self._show_health(health_text(source) if checked else '')
        title, words = address_words(source)
        self.account_row.title.setText(title)
        account = account_state(vars(source), time.time())[1]
        set_words(self.account_row, f'{_short(words)}\nSubscription: {account}' if account else _short(words))
        self.account_row.description.setToolTip(words if len(words) > len(_short(words)) else '')
        self.update_combo.blockSignals(True)
        self.update_combo.setCurrentIndex(max(self.update_combo.findData(source.update_every), 0))
        self.update_combo.blockSignals(False)
        if self.editor is not None:
            # It saves this with the rest.
            self.editor.form.set_updates(source.update_every)

    def _show_health(self, words):
        """The words of the check, with "9 not working" as a link."""
        count = re.search(r'[\d,]+ not working', words)
        if count:
            # Only our own words and numbers.
            words = f'{words[:count.start()]}<a href="failed">{count[0]}</a>{words[count.end():]}'
        self.check_label.setTextFormat(Qt.TextFormat.RichText if count else Qt.TextFormat.PlainText)
        # Written again only when it changed, or the link would lose the keyboard focus every second.
        if self.check_label.text() != words:
            self.check_label.setText(words)
        self.check_label.setVisible(bool(words))
        self.check_label.setToolTip('See which channels do not work' if count else '')
        if not count:
            self._show_failed(False)
        elif not self.failed_list.isHidden():
            self._show_failed(True)

    def _show_failed(self, on):
        details = health_details(self._source) if on else ''
        if self.failed_list.toPlainText() != details:
            self.failed_list.setPlainText(details)
        self.channels_group.set_row_visible(self.failed_list, bool(details))

    def set_enabled(self, on):
        """Whether anything may be changed now."""
        on = on and self._server is not None
        self.choose_btn.setEnabled(on)
        self.update_combo.setEnabled(on)
        self.edit_btn.setEnabled(on)

    # Editing ----------------------------------------------------------------

    def edit(self):
        if self._server is None or self.editor is not None:
            return
        self.editor = SourceEditor(self._host, self._source, self._server, self.editor_box)
        self.editor.saved.connect(self.edited)
        self.editor.closed.connect(self._close_editor)
        self.editor.running_changed.connect(self.editing_changed)
        self._editor_box.addWidget(self.editor)
        self.account_group.set_row_visible(self.account_row, False)
        self.account_group.set_row_visible(self.editor_box, True)
        self.editing_changed.emit()
        self.editor.form.location_input.setFocus()
        bring_into_view(self.editor_box)

    def is_running(self):
        """Whether the editor is reading from a new address."""
        return self.editor is not None and self.editor.is_running()

    def _close_editor(self):
        if self.editor is None:
            return
        editor, self.editor = self.editor, None
        self._editor_box.removeWidget(editor)
        editor.hide()
        editor.deleteLater()
        self.account_group.set_row_visible(self.editor_box, False)
        self.account_group.set_row_visible(self.account_row, True)
        self.edit_btn.setFocus()
        self.editing_changed.emit()


# IPTV the server has by itself ---------------------------------------------------------


REREAD_CHOICES = ((60, 'Every hour'), (360, 'Every 6 hours'), (720, 'Every 12 hours'), (1440, 'Every day'),
                  (10080, 'Every week'))


# The rest of the server's settings for a source: (its name for it, the words, the kind of field).
# Numbers have the words for 0. A server that does not have one of them does not get the field.
MORE_SETTINGS = (
    ('Channels', (
        ('channel_number', 'Number new channels from', 'number', 'Not set'),
        ('ignore_chnum', "Ignore the provider's channel numbers", 'check', ''),
        ('sid_chnum', 'Number channels by their programme number in the stream', 'check', ''),
        ('epgauto_default', 'Look for a TV guide for new channels', 'check', ''),
        ('bouquet', 'Make a bouquet of all its streams', 'check', ''),
        ('icon_url', 'Web address of channel logos', 'text', ''),
    )),
    ('Playing', (
        ('priority', 'Preference over other sources with the same channel', 'rank', ''),
        ('spriority', 'The same, for watching on other devices', 'rank', ''),
        ('max_bandwidth', 'Data limit, in kilobits per second', 'number', 'No limit'),
        ('use_libav', 'Convert streams the server cannot read as they are', 'check', ''),
        ('remove_scrambled', 'Play streams that are wrongly marked as encrypted', 'check', ''),
        ('service_sid', 'Programme number in the stream', 'number', 'Any'),
        ('tsid_zero', 'Accept streams without an ID', 'check', ''),
    )),
    ('Scanning', (
        ('scan_create', 'Try new streams when they are added', 'check', ''),
        ('skipinitscan', 'Do not try all streams when the server starts', 'check', ''),
        ('idlescan', 'Keep trying streams while nothing plays', 'check', ''),
        ('nid', 'Only take the network with this number', 'number', 'Any'),
        ('satip_source', 'Number for sharing it with other TV devices', 'number', 'None'),
    )),
    ('Playlist', (
        ('ssl_peer_verify', 'Only read it from an address with a valid certificate', 'check', ''),
        ('ctx_charset', 'Text encoding of the playlist', 'choice', ''),
        ('remove_args', 'Parts to leave out of stream addresses', 'text', ''),
        ('ignore_args', 'Parts to ignore when looking for the same stream', 'text', ''),
        ('ignore_path', 'Steps to ignore at the end of an address when looking for the same stream', 'number', 'None'),
    )),
    ('Names and times in the streams', (
        ('pnetworkname', "Provider's name", 'text', ''),
        ('charset', 'Text encoding of names', 'choice', ''),
        ('localtime', 'Time zone of the TV guide in the streams', 'choice', ''),
    )),
)


def _whole(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


class _Setting:
    """One setting with its field. ``value()`` is what it says now, in the server's form."""

    def __init__(self, layout, words, kind, zero, value, choices):
        self.kind = kind
        if kind == 'check':
            self.field = QCheckBox(words)
            self.field.setChecked(bool(value))
            layout.addWidget(self.field)
            return
        if kind in ('number', 'rank'):
            self.field = QSpinBox()
            self.field.setRange(-9999 if kind == 'rank' else 0, 2147483647 if kind == 'number' else 9999)
            if zero:
                self.field.setSpecialValueText(zero)
            self.field.setValue(_whole(value))
        elif kind == 'choice':
            self.field = QComboBox()
            self.field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.field.setMinimumContentsLength(12)
            value = '' if value is None else value
            if value not in [key for key, _text in choices]:
                self.field.addItem('Automatic' if value == '' else str(value), value)
            for key, text in choices:
                self.field.addItem(text, key)
            self.field.setCurrentIndex(self.field.findData(value))
        else:
            self.field = QLineEdit(str(value or ''))
        layout.addWidget(buddy_label(f'{words}:', self.field))
        layout.addWidget(self.field)

    def value(self):
        if self.kind == 'check':
            return self.field.isChecked()
        if self.kind == 'choice':
            return self.field.currentData()
        return self.field.text().strip() if self.kind == 'text' else self.field.value()


def _fill_choices(combo, choices, value, other):
    """Offer ``choices``, and ``other(value)`` for one set elsewhere that is not among them."""
    choices = dict(choices)
    choices.setdefault(value, other(value))
    combo.blockSignals(True)
    combo.clear()
    for key in sorted(choices):
        combo.addItem(choices[key], key)
    combo.setCurrentIndex(combo.findData(value))
    combo.blockSignals(False)


class OtherSettings(SourcePart):
    """The settings of a source the server has by itself.

    The first ones are taken at once. The rest have an editor with Save.
    """

    LIMITS = {0: 'No limit', **{number: str(number) for number in range(1, 11)}}
    WAITS = {0: 'As the server is set', **{number: f'{number} seconds' for number in (10, 20, 30, 60)}}

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, parent)
        # Called with the channels it had, once its playlist is another one; also after the page was left.
        self.moved = lambda _channels: None
        # What the server has, as far as known, and what is still to be sent.
        self._before = None
        self._waiting = {}
        self._sending = False
        self.settings = {}
        self.group = SettingsGroup()
        self.limit_combo, self.wait_combo = QComboBox(), QComboBox()
        self.enabled_check = ToggleSwitch('Use this source')
        rows = [('Use this source', 'When off, its channels stay in the list but do not play', self.enabled_check)]
        if source.iptv:
            rows[:0] = [('Streams at the same time', 'As many as your provider allows', self.limit_combo),
                        ('Wait for a stream to start', 'For streams that are slow to begin', self.wait_combo)]
        else:
            for combo in (self.limit_combo, self.wait_combo):
                combo.setParent(self)
                combo.hide()
        for combo in (self.limit_combo, self.wait_combo):
            # Filled once the server has answered.
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for title, words, field in rows:
            describe(field, title, words)
            self.group.add_row(SettingRow(title, words, field))
        self.limit_combo.currentIndexChanged.connect(lambda _index: self._take('max_streams', self.limit_combo.currentData()))
        self.wait_combo.currentIndexChanged.connect(lambda _index: self._take('max_timeout', self.wait_combo.currentData()))
        self.enabled_check.toggled.connect(lambda on: self._take('enabled', on))
        self.edit_btn = button_for('&Edit…', 'Change its name and other settings', self.edit)
        self.edit_row = self.group.add_row(SettingRow(
            'Name, address and more' if source.address else 'Name and more', 'Reading the settings…', self.edit_btn))
        self.edit_row.description.setTextFormat(Qt.TextFormat.PlainText)
        self.fields = QWidget()
        form = QVBoxLayout(self.fields)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(8)
        self.name_input = QLineEdit(source.name)
        self.address_input = QLineEdit(source.address)
        self.address_input.setCursorPosition(0)
        self.reread_combo = QComboBox()
        form.addWidget(buddy_label('&Name:', self.name_input))
        form.addWidget(self.name_input)
        if source.address:
            form.addWidget(buddy_label('Web &address:', self.address_input))
            form.addWidget(self.address_input)
            form.addWidget(small('Channels that are not at a new address are removed.'))
            form.addWidget(buddy_label('&Read the playlist again:', self.reread_combo))
            form.addWidget(self.reread_combo)
        self.more_btn = more_button('Settings you will rarely need')
        form.addWidget(self.more_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.more = QWidget()
        self._more = QVBoxLayout(self.more)
        self._more.setContentsMargins(0, 0, 0, 0)
        self._more.setSpacing(8)
        self.more.hide()
        form.addWidget(self.more)
        self.more_btn.toggled.connect(self._show_more)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        form.addWidget(self.status)
        self.cancel_btn = button_for('Cancel', 'Go back without changing anything', self._close_editor)
        self.save_btn = button_for('&Save', 'Give the server these settings', self._save)
        self.save_btn.setProperty('primary', True)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        form.addLayout(row)
        self.group.add_row(self.fields)
        self.group.set_row_visible(self.fields, False)
        self.layout_.addWidget(self.group)
        self._wheel = WheelGuard(self)
        for field in (self.limit_combo, self.wait_combo, self.enabled_check, self.edit_btn):
            field.setEnabled(False)
        uuid = source.uuid
        self.call(lambda admin: source_settings(admin, uuid), self._read)

    def _show_more(self, on):
        self.more_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.more.setVisible(on)

    def _read(self, settings, error):
        if error:
            set_words(self.edit_row, f'Could not read the settings: {error}')
            return
        self._server_settings = settings
        values = settings.values
        self._before = {'max_streams': _whole(values.get('max_streams')), 'max_timeout': _whole(values.get('max_timeout')),
                        'enabled': bool(values.get('enabled', True))}
        self._show_taken()
        self._fill_editor()
        for field in (self.limit_combo, self.wait_combo, self.enabled_check, self.edit_btn):
            field.setEnabled(True)
        self.show_source(self._source)

    def show_source(self, source):
        super().show_source(source)
        if self._before is not None:
            set_words(self.edit_row, _short(source.address.partition('?')[0] or source.name))

    # Taken at once ----------------------------------------------------------------

    def _show_taken(self):
        values = {**self._before, **self._waiting}
        _fill_choices(self.limit_combo, self.LIMITS, values['max_streams'], str)
        _fill_choices(self.wait_combo, self.WAITS, values['max_timeout'], lambda seconds: f'{seconds} seconds')
        self.enabled_check.blockSignals(True)
        self.enabled_check.setChecked(values['enabled'])
        self.enabled_check.blockSignals(False)
        self.enabled_check.offset = 1.0 if values['enabled'] else 0.0

    def _take(self, key, value):
        if self._before is None or value is None:
            return
        self._waiting[key] = value
        self._send()

    def _send(self):
        """One change at a time; what is chosen meanwhile goes after it."""
        changes = {key: value for key, value in self._waiting.items() if value != self._before[key]}
        if self._sending or not changes:
            if not self._sending:
                self._waiting = {}
            return
        self._sending, self._waiting = True, {}
        uuid = self._source.uuid

        def sent(_result, error):
            self._sending = False
            if error:
                self._waiting = {}
            else:
                self._before.update(changes)
                self._send()
            if self._closed:
                return
            if error:
                self._show_taken()
            if not self._sending:
                self.changed.emit(f'Could not save: {error}' if error else '')

        self.write(lambda admin: change_source(admin, uuid, changes), sent)

    # The editor ---------------------------------------------------------------------

    def _fill_editor(self):
        """The fields as the server had them. ``_fields`` is what they say then, to send only what was changed."""
        values, choices = self._server_settings.values, self._server_settings.choices
        self.name_input.setText(str(values.get('networkname') or self._source.name))
        self.address_input.setText(str(values.get('url') or self._source.address))
        self.address_input.setCursorPosition(0)
        _fill_choices(self.reread_combo, dict(REREAD_CHOICES), _whole(values.get('refetch_period')),
                      lambda minutes: 'Every minute' if minutes < 2 else f'Every {minutes:,} minutes')
        clear_layout(self._more)
        self.settings = {}
        for title, group in MORE_SETTINGS:
            group = [setting for setting in group if setting[0] in values
                     and (setting[2] != 'choice' or choices.get(setting[0]))]
            if group:
                self._more.addWidget(_Section(title))
            for key, words, kind, zero in group:
                self.settings[key] = _Setting(self._more, words, kind, zero, values[key], choices.get(key))
        self.more_btn.setVisible(bool(self.settings))
        self._wheel.guard(self.fields)
        self._fields = self._values()

    def _values(self):
        """The fields of the editor by the server's names for them."""
        values = {'networkname': ' '.join(self.name_input.text().split())}
        if self._source.address:
            values.update(url=self.address_input.text().strip(), refetch_period=self.reread_combo.currentData())
        values.update({key: setting.value() for key, setting in self.settings.items()})
        return values

    def edit(self):
        self.group.set_row_visible(self.edit_row, False)
        self.group.set_row_visible(self.fields, True)
        announce_label(self.status, '')
        self.name_input.setFocus()
        bring_into_view(self.fields)

    def _close_editor(self):
        self._fill_editor()
        self.group.set_row_visible(self.fields, False)
        self.group.set_row_visible(self.edit_row, True)
        self.edit_btn.setFocus()

    def _save(self):
        values = self._values()
        for field, key, problem in ((self.name_input, 'networkname', 'Give this source a name.'),
                                    (self.address_input, 'url', 'Enter the web address.')):
            if values.get(key) == '':
                announce_label(self.status, problem)
                field.setFocus()
                return
        # Only what was changed here: the rest may have been changed on the server meanwhile.
        changes = {key: value for key, value in values.items() if value != self._fields[key]}
        if not changes:
            self._close_editor()
            return
        self.fields.setEnabled(False)
        announce_label(self.status, 'Saving…')
        uuid = self._source.uuid

        def saved(channels, error):
            if not error and channels:
                self.moved(list(channels))
            if self._closed:
                return
            self.fields.setEnabled(True)
            if error:
                announce_label(self.status, f'Could not save: {error}')
                return
            self._server_settings.values.update(changes)
            self._close_editor()
            self.changed.emit('Saved.' if 'url' not in changes else
                              'Saved. The server reads the new address by itself, which can take a while.')

        self.write(lambda admin: change_source(admin, uuid, changes), saved)


class StreamForm(QWidget):
    """The name, number and address of one stream. ``stream`` is None for a new one."""

    save = pyqtSignal()
    closed = pyqtSignal()
    remove = pyqtSignal()

    def __init__(self, stream=None, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(6)
        layout.addWidget(_Section('Edit channel' if stream is not None else 'Add channel'))
        self.name_input = QLineEdit(stream.name if stream is not None else '')
        self.number_input = QLineEdit(stream.number if stream is not None else '')
        self.number_input.setPlaceholderText('Optional')
        self.number_input.setMaximumWidth(140)
        self.address_input = QLineEdit(stream.address if stream is not None else '')
        self.address_input.setPlaceholderText('https://example.com/stream.m3u8')
        self.address_input.setCursorPosition(0)
        for text, field in (('&Name:', self.name_input), ('N&umber:', self.number_input),
                            ('Stream &address:', self.address_input)):
            label = buddy_label(text, field)
            layout.addWidget(label)
            layout.addWidget(field)
            field.returnPressed.connect(self._check)
            if field is self.number_input and stream is not None and not stream.channel:
                # Only a channel has a number.
                label.hide()
                field.hide()
        self.status = QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.remove_btn = button_for('Remove C&hannel', 'Remove this channel from the server', self._ask)
        color_button(self.remove_btn)
        self.remove_btn.setVisible(stream is not None)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self.remove)
        self._name = stream.name if stream is not None else ''
        layout.addWidget(self.confirm)
        self.cancel_btn = button_for('Cancel', 'Go back without changing anything', self.closed.emit)
        self.save_btn = button_for('&Save' if stream is not None else '&Add', 'The server tries whether it plays', self._check)
        self.save_btn.setProperty('primary', True)
        row = QHBoxLayout()
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        layout.addLayout(row)

    def _ask(self):
        self.confirm.ask(f'Remove {self._name} from the server?')

    def values(self):
        return (' '.join(self.name_input.text().split()), self.number_input.text().strip(),
                self.address_input.text().strip())

    def _check(self):
        name, number, address = self.values()
        field = problem = None
        if not name:
            field, problem = self.name_input, 'Give this channel a name.'
        elif '://' not in address:
            field, problem = self.address_input, 'Enter the whole address, such as https://example.com/stream.m3u8.'
        elif number:
            try:
                self.number_input.setText(check_number(number))
            except ValueError as exc:
                field, problem = self.number_input, f'{exc}.'
        if field is not None:
            announce_label(self.status, problem)
            field.setFocus()
            return
        self.save.emit()


def stream_words(stream):
    words = (f'Channel {stream.number}' if stream.number else 'Channel without a number') if stream.channel \
        else 'Not a channel yet'
    return f'{words}. Did not work when last tried' if stream.works is False else words


class _StreamLine(QWidget):
    """A stream: how it is, its name, and what can be done with it."""

    def __init__(self, stream, edit, make):
        super().__init__()
        self.stream = stream
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(10)
        dot = QLabel()
        dot.setPixmap(status_dot(BAD_COLOR if stream.works is False else OK_COLOR if stream.channel else IDLE_COLOR))
        row.addWidget(dot)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.name = QLabel(stream.name)
        self.words = small(stream_words(stream))
        for label in (self.name, self.words):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(1)
            words.addWidget(label)
        row.addLayout(words, 1)
        self.make_btn = button_for('Make Channel', 'Put it in your channel list', lambda: make(stream),
                                   f'Make {stream.name} a channel')
        self.make_btn.setVisible(not stream.channel)
        self.make_btn.setEnabled(stream.works is not False)
        self.edit_btn = button_for('Edit…', 'Change its name, number or web address', lambda: edit(stream), f'Edit {stream.name}')
        row.addWidget(self.make_btn)
        row.addWidget(self.edit_btn)


class StreamsCard(SourcePart):
    """The channels of an IPTV source entered by hand on the server: change, add and remove them."""

    # The form is open or not, which has the card to itself.
    form_shown = pyqtSignal(bool)

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, parent)
        self.streams = []
        self.rows = []
        self.form = None
        self._busy = False
        self._shown = STREAM_ROWS
        frame, inner = card()
        inner.setContentsMargins(14, 12, 14, 10)
        self.list_box = QWidget()
        box = QVBoxLayout(self.list_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(_Section('Channels'), 1)
        self.add_btn = button_for('&Add Channel…', 'Add a channel by its web address', lambda: self._open(None))
        head.addWidget(self.add_btn)
        box.addLayout(head)
        self.status = small()
        box.addWidget(self.status)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(2)
        box.addLayout(self._rows)
        self.more_btn = button_for('Show &More', 'Show more of its channels', self._show_more)
        self.more_btn.hide()
        box.addWidget(self.more_btn, 0, Qt.AlignmentFlag.AlignLeft)
        inner.addWidget(self.list_box)
        self._inner = inner
        self.layout_.addWidget(frame)
        self._read()

    def _say(self, text):
        self.status.setVisible(bool(text))
        announce_label(self.status, text)

    def _set_busy(self, busy):
        self._busy = busy
        self.list_box.setEnabled(not busy)

    def _read(self, message=''):
        uuid = self._source.uuid
        self._set_busy(True)
        self._say(message or 'Reading the channels…')

        def done(streams, error):
            self._set_busy(False)
            if error:
                self._say(f'Could not read the channels: {error}')
                return
            self.streams = streams
            self._say(message or ('' if streams else 'This source has no channels yet.'))
            self._list()

        self.call(lambda admin: read_streams(admin, uuid), done)

    def _list(self):
        clear_layout(self._rows)
        self.rows = []
        self._add_rows()

    def _add_rows(self):
        for stream in self.streams[len(self.rows):self._shown]:
            row = _StreamLine(stream, self._open, self._make)
            self._rows.addWidget(row)
            self.rows.append(row)
        self.more_btn.setVisible(len(self.streams) > len(self.rows))

    def _show_more(self):
        self._shown += STREAM_ROWS
        self._add_rows()

    def _open(self, stream):
        if self._busy:
            return
        self.form = StreamForm(stream)
        self.form.closed.connect(self.close_form)
        self.form.save.connect(lambda: self._save(stream))
        self.form.remove.connect(lambda: self._remove(stream))
        self.list_box.hide()
        self._inner.addWidget(self.form)
        self.form.name_input.setFocus()
        self.form_shown.emit(True)

    def close_form(self):
        if self.form is None:
            return
        form, self.form = self.form, None
        self._inner.removeWidget(form)
        form.hide()
        form.deleteLater()
        self.list_box.show()
        self.add_btn.setFocus()
        self.form_shown.emit(False)

    def _change(self, text, fn, message):
        """A change on the server. ``message(result)`` says what came of it."""
        self.close_form()
        self._set_busy(True)
        self._say(text)

        def done(result, error):
            if self._closed:
                return
            # Half of it may be done, so the list is read again after a failure too.
            self._read(f'That did not work: {error}' if error else message(result))
            self.changed.emit('')

        self.write(fn, done)

    @staticmethod
    def _played(name, done):
        return lambda played: f'{done} {name}.' if played else (
            f'{done} {name}, but the server is still trying the address.' if played is None
            else f'{done} {name}, but the server could not play that address. Check it with Edit.')

    def _save(self, stream):
        uuid, values = self._source.uuid, self.form.values()
        if stream is None:
            self._change('Adding the channel, and trying whether it plays…',
                         lambda admin: add_stream(admin, uuid, *values), self._played(values[0], 'Added'))
        elif values == (stream.name, stream.number, stream.address):
            self.close_form()
        else:
            self._change('Saving…' if values[2] == stream.address else 'Saving, and trying whether it plays…',
                         lambda admin: save_stream(admin, uuid, stream, *values), self._played(values[0], 'Saved'))

    def _make(self, stream):
        uuid = self._source.uuid
        self._change('Making the channel…', lambda admin: make_channel(admin, uuid, stream),
                     lambda made: f'{stream.name} is a channel now.' if made
                     else f'The server could not make a channel of {stream.name}.')

    def _remove(self, stream):
        self._change('Removing…', lambda admin: remove_stream(admin, stream), lambda _result: f'Removed {stream.name}.')
