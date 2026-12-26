"""Antennas, cable and satellite in Add TV Source: the tuners of a server, their settings and the scan."""

from __future__ import annotations
import sys
import threading
import time
from PyQt6.QtCore import QLocale, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QPalette
from PyQt6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QCompleter, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QProgressBar, QRadioButton, QVBoxLayout, QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from .core.tvheadend import firewall_allow_command, hdhomerun_address
    from .core.tvheadend import (
        device_address, follow_new_channels, FREQ_CHANNELS, FREQ_EMPTY, FREQ_NO_DATA, FREQ_SCANNING, FREQ_SKIPPED,
        FREQ_WAITING, map_services, NETWORK_DEVICES, places, plan_tuner_channels as plan_channels, Prepared,
        remove_networks, scan_progress, scan_regions, scan_summary, ScanProgress, SIGNAL_OF, SIGNAL_WORDS, SIGNALS,
        TunerPlan as ChannelPlan, without_numbers,
    )
    from .core.models import AERIAL, CABLE, SATELLITE
    from .core.signal import SignalReadings
    from .settings_widgets import FlowLayout
    from .signal_meter import SignalMeter
    from .source_widgets import (
        Calls, SourceIcon, _Page, _Section, _plural, card, clear_layout, heading, run_unwatched, small, tuner_words,
    )
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from core.tvheadend import firewall_allow_command, hdhomerun_address
    from core.tvheadend import (
        device_address, follow_new_channels, FREQ_CHANNELS, FREQ_EMPTY, FREQ_NO_DATA, FREQ_SCANNING, FREQ_SKIPPED,
        FREQ_WAITING, map_services, NETWORK_DEVICES, places, plan_tuner_channels as plan_channels, Prepared,
        remove_networks, scan_progress, scan_regions, scan_summary, ScanProgress, SIGNAL_OF, SIGNAL_WORDS, SIGNALS,
        TunerPlan as ChannelPlan, without_numbers,
    )
    from core.models import AERIAL, CABLE, SATELLITE
    from core.signal import SignalReadings
    from settings_widgets import FlowLayout
    from signal_meter import SignalMeter
    from source_widgets import (
        Calls, SourceIcon, _Page, _Section, _plural, card, clear_layout, heading, run_unwatched, small, tuner_words,
    )


# The server makes channels a few seconds after it is asked to; wait at most
# this long for them.
ADD_WAIT_SECONDS = 30


class SearchCombo(QComboBox):
    """A long list to pick from, or to search by typing any part of a name."""

    def __init__(self, hint):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.lineEdit().setPlaceholderText(hint)
        completer = self.completer()
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def fill(self, items):
        """``(text, data)`` to choose from. Nothing is chosen, unless there is only one."""
        self.blockSignals(True)
        self.clear()
        for text, data in items:
            self.addItem(text, data)
        self.setCurrentIndex(0 if self.count() == 1 else -1)
        if self.count() != 1:
            self.clearEditText()
        self.blockSignals(False)

    def choice(self):
        """The data of the item whose name is in the field, or None."""
        text = self.currentText().strip()
        index = self.currentIndex()
        if index < 0 or self.itemText(index) != text:
            index = self.findText(text, Qt.MatchFlag.MatchFixedString) if text else -1
        return self.itemData(index) if index >= 0 else None


def country_name(place):
    if not place.country:
        return 'Other'
    if place.country != place.code:
        return place.country
    # The server has no name for some countries, only their code.
    territory = QLocale.codeToTerritory(place.code.upper())
    return QLocale.territoryToString(territory) if territory != QLocale.Country.AnyCountry else place.code.upper()


def home_country():
    code = QLocale.territoryToCode(QLocale.system().territory()).lower()
    return 'uk' if code == 'gb' else code


class PlacePicker(QWidget):
    """A country, then a transmitter or region in it; for a dish, one satellite."""

    changed = pyqtSignal()

    def __init__(self, satellite=False):
        super().__init__()
        self._places = []
        self._satellite = satellite
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.region_combo = SearchCombo('Choose or type a name')
        self.region_label = buddy_label(
            'Satellit&e:' if satellite else 'Transmitter or &region:', self.region_combo)
        self.country_combo = QComboBox()
        self.country_combo.setPlaceholderText('Choose')
        self.country_label = buddy_label('Co&untry:', self.country_combo)
        column = 0
        if not satellite:
            grid.addWidget(self.country_label, 0, 0)
            grid.addWidget(self.country_combo, 1, 0)
            column = 1
        else:
            self.country_label.setParent(self)
            self.country_combo.setParent(self)
            self.country_label.hide()
            self.country_combo.hide()
        grid.addWidget(self.region_label, 0, column)
        grid.addWidget(self.region_combo, 1, column)
        for index in range(column + 1):
            grid.setColumnStretch(index, 1)
        self.country_combo.currentIndexChanged.connect(self._country_chosen)
        self.region_combo.editTextChanged.connect(lambda _text: self.changed.emit())
        self.region_combo.currentIndexChanged.connect(lambda _index: self.changed.emit())

    def set_places(self, found):
        self._places = list(found)
        if self._satellite:
            self.region_combo.fill([(place.label, place) for place in self._places])
            self.changed.emit()
            return
        names = {}
        for place in self._places:
            names.setdefault(country_name(place), place.code)
        self.country_combo.blockSignals(True)
        self.country_combo.clear()
        for name in sorted(names, key=lambda name: (name == 'Other', name.casefold())):
            self.country_combo.addItem(name, names[name])
        index = self.country_combo.findData(home_country())
        # Without a match the user picks: the first of the list would only look like a choice.
        self.country_combo.setCurrentIndex(0 if self.country_combo.count() == 1 else index)
        self.country_combo.blockSignals(False)
        self._country_chosen()

    def _country_chosen(self, *_args):
        code = self.country_combo.currentData()
        self.region_combo.fill([(place.label, place) for place in self._places if place.code == code])
        self.changed.emit()

    def place(self):
        return self.region_combo.choice()


POLL_MS = 2000
# A scan that finds nothing new for this long has stalled.
SCAN_STALL_SECONDS = 600


def firewall_advice(server, tuners):
    """For a scan on this computer's built-in server: the command that lets its HDHomeRuns through ufw."""
    if not (server.get('builtin') and sys.platform.startswith('linux')):
        return ''
    commands = [firewall_allow_command(address) for address in
                dict.fromkeys(hdhomerun_address(tuner) for tuner in tuners) if address]
    commands = [command for command in commands if command]
    if not commands:
        return ''
    return 'If ufw is on, this lets the HDHomeRun through: ' + ' && '.join(commands)


def _scan_activity(progress):
    """What the tuners are doing now."""
    if progress.done:
        return 'Scan finished.'
    # Which frequencies, the list below shows.
    if any(item.state == FREQ_SCANNING for item in progress.frequencies):
        return 'Scanning…'
    if progress.scanned:
        return 'Waiting for a free tuner…'
    return 'Starting the scan…'


def _scan_counts(progress):
    """The scan so far: how far it got, and the services found: not all of them become channels. Each frequency's result is in the list."""
    checked = f'Checked {progress.scanned} of {_plural(progress.muxes, "frequency", "frequencies")}.'
    return f"{checked} {_plural(progress.services, 'service', 'services')} found so far."


def _frequency_text(item):
    """One frequency's line in the scan list. Its signal readings go in the meter below it."""
    if item.state == FREQ_SCANNING:
        reception = item.reception
        if reception is None or not reception.signal:
            return f'{item.label}: scanning, looking for a signal'
        return f'{item.label}: scanning'
    if item.state == FREQ_CHANNELS:
        return f"{item.label}: {_plural(item.services, 'service', 'services')}"
    if item.state == FREQ_EMPTY:
        return f'{item.label}: received, but no services on it'
    if item.state == FREQ_NO_DATA:
        return f'{item.label}: signal found, but no data reached the server'
    if item.state == FREQ_SKIPPED:
        return f'{item.label}: skipped'
    return f'{item.label}: no station'


def _frequency_readings(item):
    return item.reception.signal if item.reception is not None else SignalReadings()


def _frequency_access(item):
    """The row in words for assistive technology: the line, then the readings."""
    readings = _frequency_readings(item)
    text = _frequency_text(item)
    return f'{text}. {readings.describe()}' if readings else text


class _FrequencyRow(QWidget):
    """A frequency and what it came to, with its signal strength and quality below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        self.text = QLabel('')
        self.meter = SignalMeter()
        layout.addWidget(self.text)
        layout.addWidget(self.meter)

    def show_frequency(self, item):
        self.text.setText(_frequency_text(item))
        self.meter.set_readings(_frequency_readings(item))


class _TunerChip(QFrame):
    """One tuner of a device and what it receives."""

    def __init__(self, folder, tuner, name):
        super().__init__()
        self.setToolTip(tuner.name)
        row = QHBoxLayout(self)
        row.setContentsMargins(11, 5, 11, 5)
        row.setSpacing(7)
        signal = SIGNAL_OF.get(tuner.kind)
        if signal:
            row.addWidget(SourceIcon(folder, signal, tuner.name, 14))
        self.name = QLabel(name)
        self.detail = small(SIGNAL_WORDS[signal] if signal else 'Cannot be set up here yet')
        for label in (self.name, self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(label, int(label is self.detail))

    def sizeHint(self):
        """With all of it on one line. With less room the second part wraps."""
        size = super().sizeHint()
        whole = self.detail.fontMetrics().horizontalAdvance(self.detail.text()) + 2
        width = size.width() - self.detail.sizeHint().width() + whole
        return QSize(width, self.heightForWidth(width))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        painter.setPen(ink if prefers_high_contrast() else Qt.PenStyle.NoPen)
        ink.setAlpha(18)
        painter.setBrush(ink)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)


def device_place(tuner):
    """Where the device of a tuner is."""
    if not tuner.device_class.startswith(NETWORK_DEVICES):
        return 'Connected to the server'
    address = device_address(tuner)
    return f'On your network, {address}' if address else 'On your network'


class TunerBox(QWidget):
    """A device with each of its tuners in it: its name, where it is, and a label for every tuner."""

    def __init__(self, folder, name, tuners, among=None):
        """``among`` are all the tuners of the device, where only some of them are shown."""
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, inner = card()
        inner.setContentsMargins(12, 12, 12, 12)
        outer.addWidget(frame)
        where = device_place(tuners[0])
        network = tuners[0].device_class.startswith(NETWORK_DEVICES)
        row = self.row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(SourceIcon(folder, 'network' if network else 'tuner', where), 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.name = _Section(name)
        self.where = small(where)
        for label in (self.name, self.where):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            words.addWidget(label)
        words.addSpacing(8)
        flow = FlowLayout()
        among = among or tuners
        names = dict(zip((tuner.uuid for tuner in among), without_numbers([tuner_words(tuner, name) for tuner in among])))
        self.chips = [_TunerChip(folder, tuner, names[tuner.uuid]) for tuner in tuners]
        for chip in self.chips:
            flow.addWidget(chip)
        words.addLayout(flow)
        row.addLayout(words, 1)
        inner.addLayout(row)


class DeviceRow(TunerBox):
    """A device to use or not, with its tuners for ``signal``. A click anywhere on it changes the check box."""

    def __init__(self, folder, device, signal, checked=True, new=False):
        super().__init__(folder, device.name, device.of(signal), device.tuners)
        self.device = device
        if new:
            self.where.setText(f'New. {self.where.text()}')
        self.check = QCheckBox()
        self.check.setChecked(checked)
        describe(self.check, device.name, f"{'New. ' if new else ''}{device.detail(signal)}")
        self.row.insertWidget(0, self.check, 0, Qt.AlignmentFlag.AlignTop)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.check.isEnabled():
            self.check.toggle()
            self.check.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)


class _NewNetworks:
    """The networks a scan made, so a scan the user stops leaves none behind.

    They are made on a worker thread, which may still be at it when the user
    stops: whichever comes last deletes them.
    """

    def __init__(self, make):
        self._make = make
        self._lock = threading.Lock()
        self._stopped = False
        self.made = []

    def create(self, admin):
        prepared = self._make(admin)
        with self._lock:
            self.made = prepared.made
            stopped = self._stopped
        if stopped:
            remove_networks(admin, prepared.made)
            return Prepared([], [])
        return prepared

    def stop(self):
        """The networks to delete now. Later ones ``create`` deletes itself."""
        with self._lock:
            self._stopped = True
            return list(self.made)


class ScanView(QWidget):
    """Scans the networks it is given, and makes channels of what is found.

    ``ended`` says it is over: with the channels it made, or 0.
    """

    ended = pyqtSignal(int)

    def __init__(self, server, title='Scanning', parent=None):
        super().__init__(parent)
        self.server = dict(server)
        self.added = 0
        self.finished = False
        self.running = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(heading(title))
        intro = self.intro = QLabel('This takes a few minutes. You can keep watching other channels meanwhile.')
        intro.setObjectName('pageIntro')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        frame, inner = card()
        inner.setContentsMargins(18, 16, 18, 16)
        inner.setSpacing(14)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName('Scan progress')
        self.counts = small()
        self.counts.hide()
        self.frequency_list = QListWidget()
        self.frequency_list.setAccessibleName('Frequencies scanned')
        self.frequency_list.setAccessibleDescription('Each frequency checked so far, and what was found on it')
        self.frequency_list.hide()
        self._rows = {}
        inner.addWidget(self.status)
        inner.addWidget(self.progress)
        inner.addWidget(self.counts)
        inner.addWidget(self.frequency_list, 1)
        inner.addStretch(0)
        layout.addWidget(frame, 1)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._polling = False
        self._step = ''
        self._calls = Calls(self)
        self._new = None
        self._left = False
        # Called when the old networks are gone, or could not be removed.
        self.replaced = None

    def call(self, fn, slot):
        self._calls.start(self.server, fn, slot)

    def start(self, make=None, network='', encrypted=False, advice='', replaces=''):
        """Scan the networks ``make(admin)`` prepares, or the one that is there.

        ``replaces`` is the network the new one takes the place of, once it has channels.
        """
        self._new = _NewNetworks(make) if make is not None else None
        self._encrypted, self._advice, self._replaces = encrypted, advice, replaces
        self._networks = []
        self._best, self._seen = (0, 0), {}
        self._progress, self._plan = ScanProgress(), ChannelPlan()
        self.running = True
        self._step = 'create'
        self.progress.setRange(0, 0)
        if self._new is not None:
            announce_label(self.status, 'Setting up the tuners…')
            self.call(self._new.create, self._created)
            return
        announce_label(self.status, 'Starting the scan…')

        def scan(admin):
            admin.scan_network(network)
            return Prepared([network], [])

        self.call(scan, self._created)

    def stop(self):
        """Leave the scan. Networks made for it are deleted, with any channels; one that was there stays."""
        self._timer.stop()
        self._calls.drop()
        self._left = True
        if not self.running:
            return
        self.running = False
        made = self._new.stop() if self._new is not None else []
        if made:
            run_unwatched(self.server, lambda admin: remove_networks(admin, made))

    def _created(self, prepared, error):
        if error:
            self._fail(f'Could not set up the tuners: {error}')
            return
        self._networks = prepared.networks
        if self._new is not None and not prepared.made:
            self.intro.setText('The server has this source already, so it is scanned again for new channels.')
        self._step = 'scan'
        self._last_change = time.monotonic()
        announce_label(self.status, 'Scanning…')
        self.counts.show()
        self.frequency_list.show()
        self._timer.start()

    def _poll(self):
        if self._polling:
            return
        networks = self._networks
        if self._step == 'scan':
            seen = self._seen
            self._polling = True
            self.call(lambda admin: scan_progress(admin, networks, seen), self._scanned)
        elif self._step == 'map':
            services, named = self._plan.services, self._named_channels
            self._polling = True
            self.call(lambda admin: follow_new_channels(admin, networks, services, named), self._mapped)

    def _scanned(self, progress, error):
        self._polling = False
        if error or progress is None:
            self._fail(f'Could not follow the scan: {error}')
            return
        self._progress = progress
        if (progress.scanned, progress.services) != self._best:
            self._best = (progress.scanned, progress.services)
            self._last_change = time.monotonic()
        self.progress.setRange(0, max(progress.muxes, 1))
        self.progress.setValue(progress.scanned)
        self.status.setText(_scan_activity(progress))
        self.counts.setText(_scan_counts(progress))
        self._show_frequencies(progress)
        if progress.done or time.monotonic() - self._last_change > SCAN_STALL_SECONDS:
            self._timer.stop()
            self._step = 'list'
            announce_label(self.status, 'Reading the channels found…')
            include, networks = self._encrypted, self._networks
            self.call(lambda admin: plan_channels(admin, networks, include), self._listed)

    def _show_frequencies(self, progress):
        """One row a frequency once it is scanned, in frequency order, updated in place."""
        shown = [item for item in progress.frequencies if item.state != FREQ_WAITING]
        for index, item in enumerate(shown):
            row = self._rows.get(item.uuid)
            if row is None:
                # The widget draws the row; the item carries its words for screen readers.
                row = QListWidgetItem()
                self._rows[item.uuid] = row
                self.frequency_list.insertItem(index, row)
                self.frequency_list.setItemWidget(row, _FrequencyRow())
            widget = self.frequency_list.itemWidget(row)
            access = _frequency_access(item)
            if row.data(Qt.ItemDataRole.AccessibleTextRole) != access:
                widget.show_frequency(item)
                set_item_access(row, access)
                row.setSizeHint(widget.sizeHint())

    def _listed(self, plan, error):
        if error:
            self._fail(f'Could not read the channels found: {error}')
            return
        self._plan = plan or ChannelPlan()
        if not self._plan.services:
            self._none()
            return
        services = self._plan.services
        self._step = 'map'
        self._named_channels = set()
        self._made = -1
        self._add_deadline = time.monotonic() + ADD_WAIT_SECONDS
        announce_label(self.status, f"Adding {_plural(len(services), 'channel', 'channels')}…")
        self.progress.setRange(0, len(services))
        self.progress.setValue(0)
        self.call(lambda admin: map_services(admin, services), self._map_started)

    def _map_started(self, _result, error):
        if error:
            self._fail(f'Could not add the channels: {error}')
            return
        self._timer.start()

    def _mapped(self, counts, error):
        self._polling = False
        if error or counts is None:
            self._fail(f'Could not follow the channels being added: {error}')
            return
        made, waiting = counts
        self.progress.setValue(min(made, self.progress.maximum()))
        # The server makes all the channels at once. Some services it does
        # not take (data ones), so once channels came and stopped coming, or
        # the time is up, the rest are not coming.
        settled = made > 0 and made == self._made
        self._made = made
        if waiting and not settled and time.monotonic() < self._add_deadline:
            return
        self._timer.stop()
        if not made:
            self._none()
            return
        self.added = made
        text = scan_summary(self._progress, self._plan, made, self._advice)
        if not self._replaces:
            self._finish(text)
            return
        old = self._replaces
        self._step = 'replace'
        # From here on the new networks are the source: stopping must not take them away.
        self._new = None
        announce_label(self.status, 'Removing the old channels…')

        def removed(error):
            if not self._left:
                self._finish(text if not error else f'{text} The old channels could not be removed: {error}')
            if self.replaced is not None:
                self.replaced()

        # Seen through also when the window is closed meanwhile.
        run_unwatched(self.server, lambda admin: remove_networks(admin, [old]), removed)

    def _none(self):
        """The scan came to nothing. What was made for it goes, and what was there stays."""
        text = scan_summary(self._progress, self._plan, 0, self._advice)
        made = self._new.stop() if self._new is not None else []
        if not made:
            if not self._plan.services and self._progress.services:
                text = 'No new channels were found.'
            self._finish(text)
            return
        run_unwatched(self.server, lambda admin: remove_networks(admin, made))
        self._finish(f'{text} The channels you had were kept.' if self._replaces else text)

    def _fail(self, text):
        made = self._new.stop() if self._new is not None and not self.added else []
        if made:
            run_unwatched(self.server, lambda admin: remove_networks(admin, made))
        self._finish(text)

    def _finish(self, text):
        self._timer.stop()
        self._step = 'done'
        self.running = False
        self.finished = True
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        announce_label(self.status, text)
        self.ended.emit(self.added)


class TunerPage(_Page):
    """Which tuners to use, and what they receive."""

    DISHES = (
        (1, 'O&ne satellite', 'The dish receives a single satellite'),
        (2, 'Switch for &2', 'A small box joins the signals of two satellites'),
        (4, 'Switch for &4', 'A small box joins the signals of up to four satellites'),
    )

    def __init__(self, window):
        super().__init__(window, 'Tuner setup')
        self._places = {}
        self._reading = set()
        self._devices = None
        row = QHBoxLayout()
        row.setSpacing(28)
        self.signal_group = QButtonGroup(self)
        self.signal_radios = {}
        for signal, text in ((AERIAL, '&Antenna'), (CABLE, '&Cable'), (SATELLITE, '&Satellite')):
            radio = self.signal_radios[signal] = QRadioButton(text)
            self.signal_group.addButton(radio)
            row.addWidget(radio)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.layout_.addWidget(_Section('Tuners to use'))
        self._rows = QVBoxLayout()
        self._rows.setSpacing(8)
        self.layout_.addLayout(self._rows)
        self.device_rows = []

        self.place_title = _Section('Where do you live?')
        self.layout_.addWidget(self.place_title)
        self.place = PlacePicker()
        self.layout_.addWidget(self.place)
        self.dish = QWidget()
        dish = QVBoxLayout(self.dish)
        dish.setContentsMargins(0, 0, 0, 0)
        dish.setSpacing(14)
        row = QHBoxLayout()
        row.setSpacing(24)
        self.dish_group = QButtonGroup(self)
        for count, text, words in self.DISHES:
            radio = QRadioButton(text)
            explain(radio, words)
            self.dish_group.addButton(radio, count)
            row.addWidget(radio)
        row.addStretch(1)
        self.dish_group.button(1).setChecked(True)
        dish.addLayout(row)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        self.satellites = []
        for index in range(4):
            picker = PlacePicker(satellite=True)
            picker.changed.connect(self.changed)
            self.satellites.append(picker)
            grid.addWidget(picker, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        dish.addLayout(grid)
        self.layout_.addWidget(self.dish)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.status.hide()
        self.layout_.addWidget(self.status)
        self.encrypted_check = QCheckBox('Also add &encrypted channels, which need a subscription card')
        self.layout_.addWidget(self.encrypted_check)
        self.layout_.addStretch(1)
        self.signal_group.buttonToggled.connect(lambda _button, on: self._show() if on else None)
        self.dish_group.idToggled.connect(lambda _count, on: self._show_dish() if on else None)
        self.place.changed.connect(self.changed)
        self._show_dish()

    def load(self):
        """Show the tuners of the server chosen on the page before."""
        found = self.window_.devices
        if self._devices is found:
            if any(tuner.kind not in self._places for device in found for tuner in device.of(self.signal())):
                # The list of places could not be read the last time.
                self._show()
            return
        self._devices = found
        self._places, self._reading = {}, set()
        # A place chosen for another server means nothing on this one.
        for picker in (self.place, *self.satellites):
            picker.set_places([])
        first = None
        for signal in SIGNALS:
            has = any(device.of(signal) for device in found)
            self.signal_radios[signal].setEnabled(has)
            self.signal_radios[signal].setToolTip('' if has else 'No tuner for this was found')
            first = first or (signal if has else None)
        if self.signal_radios[first].isChecked():
            self._show()
        else:
            self.signal_radios[first].setChecked(True)

    def signal(self):
        return next((name for name, radio in self.signal_radios.items() if radio.isChecked()), AERIAL)

    def _show(self):
        signal = self.signal()
        clear_layout(self._rows)
        self.device_rows = []
        for device in self.window_.devices:
            if device.of(signal):
                row = DeviceRow(getattr(self.window_.host, 'icons_dir', ''), device, signal)
                row.check.toggled.connect(lambda _on: self.changed.emit())
                self._rows.addWidget(row)
                self.device_rows.append(row)
        dish = signal == SATELLITE
        self.place_title.setText('How is your dish connected?' if dish else 'Where do you live?')
        self.place.setVisible(not dish)
        self.dish.setVisible(dish)
        kinds = {tuner.kind for device in self.window_.devices for tuner in device.of(signal)}
        missing = sorted(kinds - set(self._places) - self._reading)
        for kind in missing:
            self._read_places(kind)
        self._fill()

    def _read_places(self, kind):
        self._reading.add(kind)
        found = self._devices
        canonical = sys.platform == 'win32' and bool(self.window_.server().get('builtin'))

        def read(rows, error):
            if self._devices is not found:
                return
            self._reading.discard(kind)
            if error:
                self._say(f'Could not read the list of places: {error}')
                self.changed.emit()
                return
            self._places[kind] = places(kind, rows or [])
            self._fill()

        self.window_.call(lambda admin: scan_regions(admin, kind, canonical=canonical), read)

    def _say(self, text):
        self.status.setVisible(bool(text))
        announce_label(self.status, text)

    def _fill(self):
        """Offer the places of the signal once every list it needs is read."""
        signal = self.signal()
        if any(SIGNAL_OF[kind] == signal for kind in self._reading):
            self._say('Reading the list of satellites…' if signal == SATELLITE else 'Reading the list of places…')
            self.changed.emit()
            return
        found = [place for kind, known in self._places.items() if SIGNAL_OF[kind] == signal for place in known]
        self._say('' if found else 'The server has no list of places for this kind of TV.')
        if signal == SATELLITE:
            for picker in self.satellites:
                picker.set_places(found)
        else:
            self.place.set_places(sorted(found, key=lambda place: place.label.casefold()))
        self.changed.emit()

    def _show_dish(self):
        count = self.dish_group.checkedId()
        for index, picker in enumerate(self.satellites):
            picker.setVisible(index < count)
            picker.region_label.setText('Satellit&e:' if count == 1 else f'Position {index + 1}:')
            picker.region_combo.setAccessibleName('Satellite' if count == 1 else f'Position {index + 1}')
        self.changed.emit()

    def chosen_places(self):
        """The places to scan, or [] while one is still to be chosen."""
        if self.signal() == SATELLITE:
            chosen = [picker.place() for picker in self.satellites[:self.dish_group.checkedId()]]
        else:
            chosen = [self.place.place()]
        known = all(place is not None and place in self._places.get(place.kind, ()) for place in chosen)
        return chosen if known else []

    def chosen_tuners(self):
        chosen = self.chosen_places()
        kind = chosen[0].kind if chosen else ''
        return [tuner for row in self.device_rows if row.check.isChecked()
                for tuner in row.device.tuners if tuner.kind == kind]

    def ready(self):
        chosen = self.chosen_places()
        if chosen and any(row.check.isChecked() for row in self.device_rows) and not self.chosen_tuners():
            self._say('None of these tuners can receive TV there.')
        elif chosen:
            self._say('')
        return bool(self.chosen_tuners())


class ScanPage(_Page):
    def __init__(self, window, server):
        super().__init__(window, 'Scanning')
        self.heading.hide()
        self.view = ScanView(server)
        self.layout_.addWidget(self.view, 1)

    finished = property(lambda self: self.view.finished)
    added = property(lambda self: self.view.added)
