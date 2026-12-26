"""Add Source: channels from an antenna, cable or dish, or from an IPTV provider.

One window with a page for each step. A tuner is set up here: pick the tuners
and the place, then the server scans and makes channels of what it finds.
IPTV channels are read by a ``PlaylistJob``, chosen, and added. Server calls
run off the UI thread; ``core.tuner_sources`` and ``core.tuner_setup`` hold
the steps.
"""

from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QLocale, QObject, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from .core.errors import PlaylistError, TvhAuthError, TvhConnectionError
    from .core.hdhomerun import (
        firewall_allow_command,
        firewall_blocked_devices,
        hdhomerun_address,
        read_windows_builtin_tuners,
    )
    from .core.playlist import XTREAM_AUTH_FAILED, AccountError, SkippedEntry
    from .core.tvheadend import (
        PRESENT as HAS_SERVERS, AERIAL, CABLE, device_address, device_name, devices, discover_satip,
        follow_new_channels, FREQ_CHANNELS, FREQ_EMPTY, FREQ_NO_DATA, FREQ_SCANNING, FREQ_SKIPPED, FREQ_WAITING,
        map_services, NETWORK_DEVICES, places, plan_tuner_channels as plan_channels, prepare_networks, Prepared,
        remove_networks, SATELLITE, scan_progress, scan_regions, scan_summary, ScanProgress, SIGNAL_OF, SIGNAL_WORDS,
        SIGNALS, TunerPlan as ChannelPlan, TvhAdmin, without_numbers,
    )
    from .core.playlist_source import choose_channels
    from .core.saved_servers import find_server
    from .core.signal import SignalReadings
    from .core.stalker import PortalRefused
    from .core.tuners import read_tuners
    from .player_bar import IconToolButton, file_icon
    from .playlist_dialogs import (
        ChannelChooser,
        PlaylistJob,
        ask_to_run_commands,
        found_text,
        show_skipped,
        skipped_words,
    )
    from .settings_widgets import FlowLayout
    from .signal_meter import SignalMeter
    from .source_form import PLAYLIST, PORTAL, XTREAM, SourceForm
    from .ui_theme import color as theme_color, is_active as theme_is_active, is_organic
    from .local_server import setup_step
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from core.errors import PlaylistError, TvhAuthError, TvhConnectionError
    from core.hdhomerun import (
        firewall_allow_command,
        firewall_blocked_devices,
        hdhomerun_address,
        read_windows_builtin_tuners,
    )
    from core.playlist import XTREAM_AUTH_FAILED, AccountError, SkippedEntry
    from core.tvheadend import (
        PRESENT as HAS_SERVERS, AERIAL, CABLE, device_address, device_name, devices, discover_satip,
        follow_new_channels, FREQ_CHANNELS, FREQ_EMPTY, FREQ_NO_DATA, FREQ_SCANNING, FREQ_SKIPPED, FREQ_WAITING,
        map_services, NETWORK_DEVICES, places, plan_tuner_channels as plan_channels, prepare_networks, Prepared,
        remove_networks, SATELLITE, scan_progress, scan_regions, scan_summary, ScanProgress, SIGNAL_OF, SIGNAL_WORDS,
        SIGNALS, TunerPlan as ChannelPlan, TvhAdmin, without_numbers,
    )
    from core.playlist_source import choose_channels
    from core.saved_servers import find_server
    from core.signal import SignalReadings
    from core.stalker import PortalRefused
    from core.tuners import read_tuners
    from player_bar import IconToolButton, file_icon
    from playlist_dialogs import (
        ChannelChooser,
        PlaylistJob,
        ask_to_run_commands,
        found_text,
        show_skipped,
        skipped_words,
    )
    from settings_widgets import FlowLayout
    from signal_meter import SignalMeter
    from source_form import PLAYLIST, PORTAL, XTREAM, SourceForm
    from ui_theme import color as theme_color, is_active as theme_is_active, is_organic
    from local_server import setup_step

POLL_MS = 2000
# A scan that finds nothing new for this long has stalled.
SCAN_STALL_SECONDS = 600
# The server makes channels a few seconds after it is asked to; wait at most
# this long for them.
ADD_WAIT_SECONDS = 30
# SAT>IP servers answer discovery within a few seconds. The server looks for HDHomeRun
# tuners by itself every 15 seconds.
DISCOVERY_WAIT_SECONDS = 4
SOURCE_ICONS = {
    AERIAL: 'source_aerial.svg', CABLE: 'source_cable.svg', SATELLITE: 'source_satellite.svg',
    'iptv': 'source_iptv.svg', 'playlist': 'source_playlist.svg',
    'server': 'source_tvheadend.svg', 'network': 'device_network.svg', 'tuner': 'device_tuner.svg',
}
# The blue of Tvheadend's logo, which is not seen on a selected row.
LOGO_BLUE = '#00bcfb'
# How often to look what is being done with a playlist.
PREPARE_MS = 250
SIGN_IN_FAILED = 'Could not sign in'
# Where IPTV goes that no server is needed for.
DIRECT = {'name': 'TVHplayer', 'url': 'direct', 'direct': True}
# What to look at when a source could not be read, by its kind.
CHECKS = {
    PLAYLIST: (
        'The address is complete, or the file is still where it was.',
        'The internet connection works.',
    ),
    XTREAM: (
        'The server address, user name and password are exactly as your provider gave them.',
        'Your subscription has not ended.',
    ),
    PORTAL: (
        'The portal address and MAC address are exactly as your provider gave them.',
        'Your subscription has not ended.',
        'If the account works in another app, use the same serial number and device IDs here. '
        'They are under More Options.',
    ),
}


def _title_font(label):
    """A demibold heading when a Qt style is in use. The TVHplayer theme sets its own."""
    if theme_is_active():
        return
    font = QFont(QApplication.font())
    font.setWeight(QFont.Weight.DemiBold)
    font.setPointSizeF(font.pointSizeF() * 1.35)
    label.setFont(font)


class _Title(QLabel):
    def __init__(self, text):
        super().__init__(text)
        self.setObjectName('pageTitle')
        self.setAccessibleName(text)
        _title_font(self)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _title_font(self)
        super().changeEvent(event)


def _section_font(label):
    """Bold section names when a Qt style is in use. The TVHplayer theme sets its own."""
    if theme_is_active():
        return
    font = QFont(QApplication.font())
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)


class _Section(QLabel):
    def __init__(self, text, buddy=None):
        super().__init__(text)
        self.setObjectName('groupTitle')
        if buddy is not None:
            self.setBuddy(buddy)
        _section_font(self)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _section_font(self)
        super().changeEvent(event)


class ChoiceCard(QFrame):
    """A radio option drawn as a card, with an icon at its end. Clicking the card selects it."""

    picked = pyqtSignal()

    def __init__(self, radio, detail, icon=None):
        super().__init__()
        self.radio = radio
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)
        self._detail = QLabel(detail)
        self._detail.setObjectName('rowDesc')
        self._detail.setWordWrap(True)
        top = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(radio)
        words.addWidget(self._detail)
        top.addLayout(words, 1)
        if icon is not None:
            top.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(top)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        layout.addLayout(self.body)
        radio.toggled.connect(self.update)
        radio.installEventFilter(self)
        self._restyle()
        self._align()
        self._sync_cursor()

    def set_detail(self, detail):
        self._detail.setText(detail)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._restyle()
            self._align()
        super().changeEvent(event)

    def showEvent(self, event):
        self._align()
        super().showEvent(event)

    def _align(self):
        """The note and the tuner list start where the radio's text does."""
        option = QStyleOptionButton()
        self.radio.initStyleOption(option)
        indent = self.style().subElementRect(QStyle.SubElement.SE_RadioButtonContents, option, self.radio).x()
        if indent <= 0:
            return
        self._detail.setContentsMargins(indent, 0, 0, 0)
        self.body.setContentsMargins(indent, 8, 0, 0)

    def eventFilter(self, watched, event):
        # The garbage collector clears a closed card's attributes before Qt is done with it.
        if watched is getattr(self, 'radio', None) and event.type() == QEvent.Type.EnabledChange:
            self._sync_cursor()
            self.update()
        return super().eventFilter(watched, event)

    def _restyle(self):
        self.setFrameShape(QFrame.Shape.NoFrame if theme_is_active() else QFrame.Shape.StyledPanel)

    def _sync_cursor(self):
        cursor = Qt.CursorShape.PointingHandCursor if self.radio.isEnabled() else Qt.CursorShape.ArrowCursor
        self.setCursor(cursor)

    def _selected(self):
        return self.radio.isEnabled() and self.radio.isChecked()

    def mousePressEvent(self, event):
        if self.radio.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.radio.setChecked(True)
            self.picked.emit()
            self.radio.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if not theme_is_active():
            super().paintEvent(event)
            if not self._selected():
                return
            self._stroke(self.palette().color(QPalette.ColorRole.Highlight), 6, 2)
            return
        selected = self._selected()
        width = 2 if selected else 1
        radius = 14 if is_organic() else 8
        self._stroke(theme_color('accent' if selected else 'edge_soft'), radius, width, theme_color('base'))

    def _stroke(self, edge, radius, width, fill=None):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2)
        painter.setPen(QPen(edge, width))
        painter.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, max(0, radius - width / 2), max(0, radius - width / 2))


# Calls whose answer has not been delivered yet. Python may clear a closed window on any
# thread; on a worker's, Qt deletes the call only later, and would first deliver the
# answer to a function that was cleared, which crashed the app.
_UNDELIVERED = set()


class ServerCall(QObject):
    """Run ``fn(admin)`` off the UI thread. ``done`` carries the result, or an error message."""

    done = pyqtSignal(object, str)

    def __init__(self, server, fn, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._fn = fn

    def start(self):
        """Once ``done`` is connected: a quick answer sent before that was lost."""
        _UNDELIVERED.add(self)
        # Connected last, so it comes after whoever waits for the answer.
        self.done.connect(self._delivered)
        threading.Thread(target=self._run, name='setup-call', daemon=True).start()

    def _delivered(self, _result, _error):
        _UNDELIVERED.discard(self)

    def _run(self):
        result, error = None, ''
        try:
            with TvhAdmin(self._server) as admin:
                result = self._fn(admin)
        except TvhAuthError:
            error = "This server's login is not allowed to change its settings."
        except TvhConnectionError as exc:
            print(f'Debug: {exc}')
            error = 'The server cannot be reached.'
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(result, error)
        except RuntimeError:
            pass


def _plural(number, one, many):
    return f'{number:,} {one if number == 1 else many}'


def _firewall_advice(server, tuners):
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


def heading(text):
    return _Title(text)


def small(text=''):
    """A line in the small, dim text of descriptions."""
    label = QLabel(text)
    label.setObjectName('rowDesc')
    label.setWordWrap(True)
    return label


def card():
    frame = _Card()
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 8, 14, 8)
    layout.setSpacing(10)
    return frame, layout


class _Card(QFrame):
    """A frame around settings that belong together, drawn by the theme or the Qt style."""

    def __init__(self):
        super().__init__()
        self.setObjectName('groupCard')
        self._restyle()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._restyle()
        super().changeEvent(event)

    def _restyle(self):
        self.setFrameShape(QFrame.Shape.NoFrame if theme_is_active() else QFrame.Shape.StyledPanel)


class SourceIcon(QLabel):
    """The icon of a kind of source, in the color of the text."""

    def __init__(self, folder, kind, words, size=22):
        super().__init__()
        self._size = size
        self._path = Path(folder) / SOURCE_ICONS[kind]
        self.setToolTip(words)
        self._draw()

    def _draw(self):
        ink = self.palette().color(QPalette.ColorRole.WindowText).name()
        self.setPixmap(file_icon(str(self._path), ink, self._size).pixmap(QSize(self._size, self._size)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self._draw()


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


def tuner_words(tuner, device):
    """The name of a tuner without that of its device, which stands above it, and without its address."""
    name = re.sub(r'\s*\([\d.:a-fA-F]+\)$', '', tuner.name).rpartition(' : ')[2]
    if not name or name == device:
        return tuner.kind
    for start in ((tuner.hardware or '').strip(), device, device.partition(' ')[0]):
        if start and name.startswith(f'{start} '):
            name = name[len(start):].strip()
            break
    return name or tuner.kind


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


def search_button(folder):
    """Searches for tuners again, small beside what was found."""
    button = IconToolButton(Path(folder) / 'refresh.svg', 14)
    # No taller than the words beside it need.
    button.setFixedSize(26, 26)
    explain(button, 'Search for new tuners')
    describe(button, 'Search for new tuners')
    return button


def clear_layout(layout):
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class Calls:
    """Server calls of a window, for the server chosen last. Answers for another one, or after closing, are dropped."""

    def __init__(self, owner):
        self._owner = owner
        self._generation = 0
        self._running = []

    def drop(self):
        self._generation += 1

    def start(self, server, fn, slot):
        generation = self._generation
        call = ServerCall(server, fn)
        self._running.append(call)

        def done(result, error):
            if call in self._running:
                self._running.remove(call)
            # A window deleted with its parent was not closed first, and dropped nothing.
            gone = isinstance(self._owner, QObject) and sip.isdeleted(self._owner)
            if generation == self._generation and not gone:
                slot(result, error)

        call.done.connect(done)
        call.start()


# Calls that go on after their window closed.
_LEFT_RUNNING = set()


def run_unwatched(server, fn, then=None):
    """Run ``fn(admin)`` for its effect on the server, whether or not a window waits for it. ``then(error)`` ends it."""
    call = ServerCall(server, fn)
    _LEFT_RUNNING.add(call)

    def done(_result, error):
        _LEFT_RUNNING.discard(call)
        if error:
            print(f'Debug: Clearing up on the server failed: {error}')
        if then is not None:
            then(error)

    call.done.connect(done)
    call.start()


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


def page_area(page):
    """``page`` in a scroll area, so nothing in it is squeezed in a small window or with a big font."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(page)
    return area


class _Page(QWidget):
    changed = pyqtSignal()

    def __init__(self, window, title):
        super().__init__()
        self.window_ = window
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(28, 24, 28, 16)
        self.layout_.setSpacing(16)
        self.heading = heading(title)
        self.layout_.addWidget(self.heading)
        # Where the channels go, on the steps after the one that asks.
        self.destination = QLabel('')
        self.destination.setObjectName('pageIntro')
        self.destination.setTextFormat(Qt.TextFormat.PlainText)
        self.destination.setWordWrap(True)
        self.destination.hide()
        self.layout_.addWidget(self.destination)

    def set_destination(self, name):
        self.destination.setText(f'Channels are added to {name}.')
        self.destination.show()

    def set_title(self, title):
        self.heading.setText(title)
        self.heading.setAccessibleName(title)

    def ready(self):
        """Whether Next can be pressed."""
        return True


class SourcePage(_Page):
    """What the source is, and for a tuner which server has it.

    For a network of one server the tuners are looked for at once. Otherwise
    only when the user chooses a tuner: that starts the built-in server.
    """

    def __init__(self, window, folder):
        super().__init__(window, 'Select the type of network' if window.fixed else 'Select your channel source')
        self._folder = folder
        # The run that looks for tuners, or None when none was asked for.
        self._run = None
        self.server_combo = QComboBox()
        self.server_combo.setMinimumWidth(200)
        for entry in window.targets:
            self.server_combo.addItem(entry.get('name') or 'Server')
        self.server_combo.setCurrentIndex(max(window.server_index - window.first_target, 0) if window.targets else -1)
        describe(self.server_combo, 'Server with the tuner', 'The server that gets the channels.')
        self.server_row = QWidget()
        row = QHBoxLayout(self.server_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(buddy_label('Server &with the tuner:', self.server_combo))
        row.addWidget(self.server_combo)
        row.addStretch(1)
        self.server_row.setVisible(len(window.targets) > 1)
        if window.fixed:
            self.set_destination(window.server().get('name') or 'the server')
        self.group = QButtonGroup(self)
        self.tuner_radio = QRadioButton('&Antenna, cable or satellite')
        self.iptv_radio = QRadioButton('&IPTV')
        self.server_radio = QRadioButton('TVHeadend &server')
        tuner_words = 'Uses a TV tuner on this server.' if window.fixed else 'Uses a TV tuner, through a TVHeadend server.'
        describe(self.tuner_radio, 'Antenna, cable or satellite', tuner_words)
        server_words = 'Watch and record with a server you have.'
        explain(self.server_radio, 'You need its address, and the login if it has one', 'TVHeadend server')
        # Only where it is a download that was not made yet.
        offer = getattr(window.host, 'builtin_offer', lambda: None)() if not window.fixed else None
        self.builtin_radio = QRadioButton('Server on this &computer')
        builtin_words = 'Runs a TVHeadend server here, for a TV tuner and for recordings. It is downloaded first.'
        explain(self.builtin_radio, 'You see how large the download is before it begins', 'Server on this computer')
        for radio in (self.tuner_radio, self.iptv_radio, self.server_radio, self.builtin_radio):
            self.group.addButton(radio)
        self.tuner_card = ChoiceCard(self.tuner_radio, tuner_words, SourceIcon(folder, SATELLITE, 'Antenna, cable or satellite'))
        self.iptv_card = ChoiceCard(self.iptv_radio, '', SourceIcon(folder, 'iptv', 'IPTV'))
        self.server_card = ChoiceCard(self.server_radio, server_words, SourceIcon(folder, 'server', 'TVHeadend server'))
        self.server_card.setVisible(HAS_SERVERS and not window.fixed)
        self.tuner_card.setVisible(HAS_SERVERS)
        self.builtin_card = ChoiceCard(self.builtin_radio, builtin_words, SourceIcon(folder, 'server', 'Server on this computer'))
        self.builtin_card.setVisible(offer is not None)
        self._no_server = ('A tuner needs a TVHeadend server. Choose Server on this computer, or add one first.' if offer is not None
                           else 'A tuner needs a TVHeadend server. Add one first.')

        self.tuner_box = QWidget()
        rows = QVBoxLayout(self.tuner_box)
        rows.setContentsMargins(0, 0, 0, 0)
        self.count_label = small()
        self.look_btn = search_button(folder)
        self.look_btn.clicked.connect(self.look_again)
        row = QHBoxLayout()
        row.addWidget(self.count_label, 1)
        row.addWidget(self.look_btn)
        rows.addLayout(row)
        self.found = QWidget()
        self._found = QVBoxLayout(self.found)
        self._found.setContentsMargins(0, 0, 0, 0)
        self._found.setSpacing(8)
        self.found.hide()
        rows.addWidget(self.found)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        rows.addWidget(self.status)
        # An HDHomeRun that a firewall on this computer hides from the built-in server.
        self.firewall = QWidget()
        firewall_rows = QVBoxLayout(self.firewall)
        firewall_rows.setContentsMargins(0, 0, 0, 0)
        self.firewall_note = QLabel('')
        self.firewall_note.setWordWrap(True)
        self.firewall_command = QLineEdit()
        self.firewall_command.setReadOnly(True)
        describe(self.firewall_command, 'Command', 'The command that lets the HDHomeRun through the firewall.')
        self.copy_command_btn = QPushButton('&Copy Command')
        explain(self.copy_command_btn, 'Copy it, to paste in a terminal window', 'Copy command')
        self.copy_command_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self.firewall_command.text()))
        firewall_rows.addWidget(self.firewall_note)
        firewall_rows.addWidget(self.firewall_command)
        firewall_rows.addWidget(self.copy_command_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.firewall.hide()
        rows.addWidget(self.firewall)
        self.tuner_card.body.addWidget(self.server_row)
        self.tuner_card.body.addWidget(self.tuner_box)

        # Every other kind of source that can be added.
        self.plain_cards = []
        if not window.fixed:
            for provider in getattr(getattr(window.host, 'sources', None), 'addable', list)():
                radio = QRadioButton(provider.add_name.replace('&', '&&'))
                describe(radio, provider.add_name, provider.add_words)
                self.group.addButton(radio)
                part = ChoiceCard(radio, provider.add_words, SourceIcon(folder, 'iptv', provider.add_name))
                radio.clicked.connect(self._pick)
                part.picked.connect(self._pick)
                self.plain_cards.append((provider, part))
        for part in (self.tuner_card, self.iptv_card) if window.fixed else (
                self.iptv_card, self.server_card, self.builtin_card, self.tuner_card,
                *(part for _provider, part in self.plain_cards)):
            self.layout_.addWidget(part)
        self.layout_.addStretch(1)
        self.dismiss_automatic = QCheckBox('Don’t open setup automatically')
        self.dismiss_automatic.setVisible(window.automatic)
        self.layout_.addWidget(self.dismiss_automatic)

        self._blocked = []
        self._looking = False
        self._picked = False
        self.iptv_radio.setChecked(True)
        self.tuner_radio.toggled.connect(self._kind_changed)
        for radio in (self.tuner_radio, self.iptv_radio, self.server_radio, self.builtin_radio):
            radio.clicked.connect(self._pick)
        self.tuner_card.picked.connect(self._pick)
        self.iptv_card.picked.connect(self._pick)
        self.server_card.picked.connect(self._pick)
        self.builtin_card.picked.connect(self._pick)
        self.server_combo.currentIndexChanged.connect(self.choose_server)
        self._show_iptv_kinds()
        self._show_tuner_part()

    def _show_iptv_kinds(self):
        """What IPTV can come from: a server elsewhere takes no Stalker portal."""
        server = self.window_.server()
        portals = not self.window_.fixed or self.window_.host.supports_portals() and server.get('builtin')
        words = 'Channels over the internet, from a playlist, Xtream Codes or a Stalker portal.' if portals else \
            'Channels over the internet, from a playlist or Xtream Codes.'
        self.iptv_card.set_detail(words)
        describe(self.iptv_radio, 'IPTV', words)

    def _pick(self, *_args):
        self._picked = True

    def _kind_changed(self, on):
        if not self.window_.fixed:
            if not on:
                self.leave_server()
            elif self._run is None:
                self.choose_server(self.server_combo.currentIndex())
        self._show_tuner_part()
        self.changed.emit()

    def _show_tuner_part(self):
        shown = self.window_.fixed or self.is_tuner() or self._run is not None
        self.tuner_box.setVisible(shown)
        self.server_row.setVisible(shown and len(self.window_.targets) > 1)

    def leave_server(self):
        """Forget the server whose tuners were looked for: something else was chosen."""
        window = self.window_
        window.calls.drop()
        window.server_index = 0
        window.devices = []
        self._run, self._looking, self._blocked = None, False, []
        self.firewall.hide()
        self.count_label.setText('')
        self._show_found([])
        self._say('')
        self._show_tuner_part()

    def _show_found(self, tuners):
        clear_layout(self._found)
        found = {}
        for tuner in tuners:
            found.setdefault(tuner.device or tuner.uuid, []).append(tuner)
        names = without_numbers([device_name(same[0]) for same in found.values()]) if found else []
        for name, same in zip(names, found.values()):
            self._found.addWidget(TunerBox(self._folder, name, same))
        self.found.setVisible(bool(tuners))

    def is_tuner(self):
        return self.tuner_radio.isChecked()

    def is_server(self):
        return self.server_radio.isChecked()

    def plain(self):
        """The provider of the other kind of source chosen, or None."""
        return next((provider for provider, part in self.plain_cards if part.radio.isChecked()), None)

    def ready(self):
        return not self.is_tuner() or bool(self.window_.devices)

    def _say(self, text):
        self.status.setVisible(bool(text))
        announce_label(self.status, text)

    def choose_server(self, index):
        """Look for the tuners of a server, once it runs. ``index`` is its place in the list of servers."""
        window = self.window_
        if not 0 <= index < len(window.targets):
            self.look_btn.setEnabled(False)
            self._say(self._no_server)
            return
        window.calls.drop()
        window.server_index = index = index + window.first_target
        window.devices = []
        self._show_iptv_kinds()
        self._looking = False
        self._blocked = []
        self.firewall.hide()
        self.count_label.setText('')
        self._show_found([])
        self.look_btn.setEnabled(False)
        chosen = window.servers[index]
        run = self._run = object()
        self._show_tuner_part()
        self._say(f'Looking for tuners on {chosen.get("name") or "the server"}…')
        self.changed.emit()

        def ready(server):
            if run is self._run and not window.closed:
                window.servers[index] = dict(server)
                self._read()

        def failed(message):
            if run is self._run and not window.closed:
                self.look_btn.setEnabled(True)
                self._say(message)

        window.host.ensure_server_ready(dict(chosen), ready, failed)

    def _reader(self):
        builtin = self.window_.server().get('builtin')
        if sys.platform == 'win32' and builtin:
            return read_windows_builtin_tuners
        if sys.platform.startswith('linux') and builtin:
            return self._read_local
        return read_tuners

    def _read_local(self, admin):
        """The built-in server's tuners, and any HDHomeRun a firewall on this computer hides from it."""
        tuners = read_tuners(admin)
        self._blocked = []
        if not any(hdhomerun_address(tuner) for tuner in tuners):
            self._blocked = firewall_blocked_devices()
        return tuners

    def _read(self):
        self._looking = True
        self.look_btn.setEnabled(False)
        self.window_.call(self._reader(), self.tuners_read)

    def look_again(self):
        if self._looking:
            return
        if not self.window_.server_known():
            # It did not start the last time.
            self.choose_server(self.server_combo.currentIndex())
            return
        self._looking = True
        self.look_btn.setEnabled(False)
        # Those found before may be gone, so they cannot be used until they are found again.
        self.window_.devices = []
        self.count_label.setText('')
        self._show_found([])
        self._say('Looking for tuners, also on the network…')
        self.changed.emit()
        read = self._reader()

        def discover(admin):
            try:
                discover_satip(admin)
                time.sleep(DISCOVERY_WAIT_SECONDS)
            except Exception:
                pass  # A build without SAT>IP still lists its own tuners.
            return read(admin)

        self.window_.call(discover, self.tuners_read)

    def tuners_read(self, tuners, error):
        self._looking = False
        self.look_btn.setEnabled(True)
        found = self.window_.devices = devices(tuners or [])
        count = len(tuners or [])
        self.count_label.setText(f"{_plural(count, 'tuner', 'tuners')} found" if count else '')
        self._show_found(tuners or [])
        if error:
            self._blocked = []
            self._say(f'Could not look for tuners: {error}')
        elif found:
            self._say('')
        elif tuners:
            self._say('The tuners found are of a kind TVHplayer cannot set up yet.')
        elif self._blocked:
            self._say('No tuner the server can use was found.')
        else:
            self._say('No tuner found. Plug in a USB tuner, or turn on a SAT>IP or HDHomeRun tuner on this '
                      'network, then press the refresh button.')
        self._show_firewall()
        if found and not self._picked:
            self.tuner_radio.setChecked(True)
        self.changed.emit()

    def _show_firewall(self):
        blocked = self._blocked
        self.firewall.setVisible(bool(blocked))
        if not blocked:
            return
        where = blocked[0] if len(blocked) == 1 else ', '.join(blocked[:-1]) + f' and {blocked[-1]}'
        device = 'an HDHomeRun' if len(blocked) == 1 else 'HDHomeRuns'
        commands = [firewall_allow_command(address) for address in blocked]
        if all(commands):
            them = 'it' if len(blocked) == 1 else 'them'
            how = f'To allow {them}, run this in a terminal, then press the refresh button:'
            self.firewall_command.setText(' && '.join(commands))
            # Show its start, "sudo ufw", when the box is too narrow for all of it.
            self.firewall_command.setCursorPosition(0)
        else:
            how = f'Allow UDP traffic from {where} in the firewall, then press the refresh button.'
            self.firewall_command.clear()
        for widget in (self.firewall_command, self.copy_command_btn):
            widget.setVisible(all(commands))
        announce_label(self.firewall_note, f'Found {device} at {where}, but a firewall on this computer '
                                           f'blocks it from the built-in server. {how}')
        if not self._picked:
            # Where the note is.
            self.tuner_radio.setChecked(True)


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


class IptvPage(_Page):
    """The address and account, and where the channels go: played directly, unless a server is chosen."""

    def __init__(self, window):
        super().__init__(window, 'IPTV')
        self.server_combo = QComboBox()
        self.server_combo.setMinimumWidth(200)
        for entry in window.servers:
            self.server_combo.addItem(entry.get('name') or 'Server')
        describe(self.server_combo, 'Add channels to', 'TVHplayer plays them by itself; a server can also record them and share them.')
        self.server_row = QWidget()
        row = QHBoxLayout(self.server_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(buddy_label('Add channels &to:', self.server_combo))
        row.addWidget(self.server_combo)
        row.addStretch(1)
        self.layout_.addWidget(self.server_row)
        self.server_row.setVisible(not window.fixed and len(window.servers) > 1)
        self.form = SourceForm(window.host, server=window.servers[0] if window.servers else None)
        self.form.changed.connect(self._form_changed)
        self.layout_.addWidget(self.form)
        self.layout_.addStretch(1)
        self.server_combo.currentIndexChanged.connect(self._choose_server)
        self._form_changed()

    def _choose_server(self, _index):
        self.window_.server_index = self.server_combo.currentIndex()
        self.form.set_server(self.window_.server())
        self.changed.emit()

    def _form_changed(self):
        """While a portal is entered, only what can play one can be chosen: a server elsewhere cannot."""
        portal = self.form.kind() == PORTAL
        for index, server in enumerate(self.window_.servers):
            takes = server.get('direct') or server.get('builtin') and self.window_.host.supports_portals()
            self.server_combo.model().item(index).setEnabled(bool(takes) or not portal)
        self.changed.emit()

    def open(self):
        """The page is about to be shown: the server is the one chosen here."""
        self.window_.server_index = self.server_combo.currentIndex()
        self.form.set_server(self.window_.server())
        if self.window_.fixed:
            self.set_destination(self.window_.server().get('name') or 'the server')


class WaitPage(_Page):
    """What is being done, and at the end what came of it."""

    def __init__(self, window):
        super().__init__(window, 'Reading the channels…')
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.layout_.addWidget(self.progress)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.layout_.addWidget(self.status)
        self.details_btn = QPushButton('&Details…')
        explain(self.details_btn, 'See which channels were not added, and why', 'Details')
        self.show_btn = QPushButton('&Show Channels')
        explain(self.show_btn, 'Go to the channels you just added')
        row = QHBoxLayout()
        row.addWidget(self.details_btn)
        row.addWidget(self.show_btn)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.layout_.addStretch(1)

    def busy(self, title, text=''):
        self.set_title(title)
        self.progress.setAccessibleName(title)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.details_btn.hide()
        self.show_btn.hide()
        announce_label(self.status, text)

    def ready(self):
        return False


class FailedPage(_Page):
    def __init__(self, window):
        super().__init__(window, SIGN_IN_FAILED)
        self.message = QLabel('')
        self.message.setWordWrap(True)
        self.layout_.addWidget(self.message)
        self.checks, self._checks = card()
        self._checks.setContentsMargins(18, 14, 18, 14)
        self.layout_.addWidget(self.checks)
        self.setup_btn = QPushButton('Set &Up the Built-in Server…')
        explain(self.setup_btn, 'See what this computer still needs to run it')
        self.setup_btn.clicked.connect(lambda: window.host.show_windows_backend_setup(parent=window))
        self.layout_.addWidget(self.setup_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.nothing = small('Nothing was added.')
        self.layout_.addWidget(self.nothing)
        self.layout_.addStretch(1)

    def show_problem(self, title, message, checks, nothing_added, setup):
        self.set_title(title)
        clear_layout(self._checks)
        if checks:
            self._checks.addWidget(_Section('What to check'))
            for text in checks:
                line = QLabel(f'•  {text}')
                line.setWordWrap(True)
                self._checks.addWidget(line)
        self.checks.setVisible(bool(checks))
        self.setup_btn.setVisible(setup)
        self.nothing.setVisible(nothing_added)
        announce_label(self.message, message)


class ChannelsPage(_Page):
    def __init__(self, window):
        super().__init__(window, 'Select channels')
        self.intro = QLabel('')
        self.intro.setWordWrap(True)
        self.layout_.addWidget(self.intro)
        self._skipped = 0, ()
        self.skipped_row = QWidget()
        row = QHBoxLayout(self.skipped_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.skipped_label = QLabel('')
        self.skipped_label.setWordWrap(True)
        self.skipped_btn = QPushButton('&Details…')
        self.skipped_btn.setAutoDefault(False)
        explain(self.skipped_btn, 'See which channels were left out, and why', 'Details')
        self.skipped_btn.clicked.connect(self._show_skipped)
        row.addWidget(self.skipped_label, 1)
        row.addWidget(self.skipped_btn)
        self.skipped_row.hide()
        self.layout_.addWidget(self.skipped_row)
        self.chooser = None

    def _show_skipped(self):
        count, named = self._skipped
        show_skipped(self, [SkippedEntry(*item) for item in named], count - len(named))

    def load(self, plans, source, chosen=None, skipped=(0, ())):
        """``skipped`` is how many entries were left out already, and the first of them with why."""
        if self.chooser is not None:
            self.chooser.setParent(None)
            self.chooser.deleteLater()
        self.intro.setText(f'{found_text(source.name, plans)} You can change this later.')
        self._skipped = skipped
        self.skipped_row.setVisible(bool(skipped[0]))
        self.skipped_label.setText(f'{skipped_words(skipped[0])}.')
        self.chooser = ChannelChooser(plans, source, self, chosen)
        self.chooser.changed.connect(self.changed)
        self.layout_.addWidget(self.chooser, 1)

    def ready(self):
        return self.chooser is not None and self.chooser.any_chosen()


class AddSourceDialog(QDialog):
    """``host`` is the main window.

    IPTV is played directly unless a server is chosen for it. A tuner needs a
    server; ``server`` is the one chosen first. With ``fixed`` the window adds a
    network to that server and nothing else. When a server itself is to be added
    the window ends with ``wants_server``. ``automatic`` is whether the app opened
    this by itself, for a built-in server without channels.
    """

    def __init__(self, host, parent=None, server=None, automatic=False, fixed=False):
        super().__init__(parent)
        self.host = host
        self.automatic = automatic
        self.closed = False
        self.calls = Calls(self)
        self.fixed = fixed
        self.wants_server = False
        # The built-in server is to be downloaded.
        self.wants_builtin = False
        # The provider of another kind of source that was chosen: it asks for the rest itself.
        self.wants_plain = None
        # Where channels can go, and those of them that are servers, from ``first_target`` on.
        self.first_target = 0 if fixed else 1
        self.servers = [dict(server)] if fixed else [dict(DIRECT), *(dict(target) for target in host.import_targets())]
        self.targets = self.servers[self.first_target:]
        self.server_index = 0 if fixed or not self.targets else (find_server(self.targets, server) or 0) + 1
        self.devices = []
        self._job = None
        # A job the user went back from, which has not ended yet, and the request that waits for it.
        self._leaving = None
        self._queued = None
        self._request = None
        self._skipped = []
        # A playlist of this app's own that is being read, and then its channels to choose from.
        self._prepared = None
        self._listed = []
        self._prepare_timer = QTimer(self)
        self._prepare_timer.timeout.connect(self._show_preparing)
        # What was added, for the window that opened this one.
        self.message = ''
        self.scanned = False
        title = 'Add Network' if fixed else 'Add TV Source'
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumSize(520, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.source_page = SourcePage(self, getattr(host, 'icons_dir', ''))
        self.tuner_page = TunerPage(self)
        self.iptv_page = IptvPage(self)
        self.form = self.iptv_page.form
        self.wait_page = WaitPage(self)
        self.failed_page = FailedPage(self)
        self.channels_page = ChannelsPage(self)
        self.scan_page = None
        self._areas = {}
        for page in (self.source_page, self.tuner_page, self.iptv_page, self.failed_page):
            self._add_page(page, page_area(page))
        for page in (self.wait_page, self.channels_page):
            self._add_page(page, page)
        self.dismiss_automatic = self.source_page.dismiss_automatic

        footer = QFrame()
        footer.setObjectName('dialogFooter')
        row = QHBoxLayout(footer)
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(10)
        self.back_btn = QPushButton('&Back')
        self.cancel_btn = QPushButton('Cancel')
        self.next_btn = QPushButton('&Next')
        self.next_btn.setProperty('primary', True)
        for button in (self.back_btn, self.cancel_btn, self.next_btn):
            button.setAutoDefault(False)
        self.next_btn.setAutoDefault(True)
        self.next_btn.setDefault(True)
        row.addWidget(self.back_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.next_btn)
        layout.addWidget(footer)
        self.back_btn.clicked.connect(self.back)
        self.cancel_btn.clicked.connect(self.reject)
        self.next_btn.clicked.connect(self.next)
        self.wait_page.details_btn.clicked.connect(lambda: show_skipped(self, self._skipped))
        self.wait_page.show_btn.clicked.connect(self._show_channels)
        self.page = None
        self.show_page(self.source_page)
        self.resize(680, 640)
        if not fixed:
            self.server_index = 0
        if fixed or automatic:
            self.source_page.choose_server(self.source_page.server_combo.currentIndex())

    def _add_page(self, page, area):
        self._areas[page] = area
        self.stack.addWidget(area)
        page.changed.connect(self._sync)

    # The window ------------------------------------------------------------

    def call(self, fn, slot):
        """Run ``fn(admin)`` for the chosen server and give ``slot`` the answer."""
        self.calls.start(self.server(), fn, slot)

    def server(self):
        return self.servers[self.server_index] if self.servers else {}

    def server_known(self):
        return bool(self.server().get('url'))

    def show_page(self, page):
        self.page = page
        self.stack.setCurrentWidget(self._areas[page])
        self._sync()

    def _sync(self):
        page = self.page
        if page is None:
            return
        wait, scan = page is self.wait_page, page is self.scan_page
        over = scan and self.scan_page.finished or wait and self._job is None and self._queued is None and self._prepared is None
        self.back_btn.setVisible(page in (self.tuner_page, self.iptv_page, self.failed_page, self.channels_page)
                                 or (wait and self._reading()) or (scan and over and not self.scan_page.added))
        self.next_btn.setVisible(not scan and not (wait and not self._reading()))
        self.next_btn.setText({
            self.iptv_page: '&Next',
            self.tuner_page: '&Scan', self.failed_page: '&Try Again', self.channels_page: '&Add Channels',
        }.get(page, '&Next'))
        self.next_btn.setEnabled(page.ready() if not scan else False)
        self.next_btn.setToolTip('This takes a few minutes, and you can keep watching meanwhile'
                                 if page is self.tuner_page else '')
        self.cancel_btn.setText('Close' if over or (wait and self._job is not None and self._job.is_checking())
                                else 'Cancel')

    def _reading(self):
        """Reading a source, before anything on the server changed."""
        return self._prepared is not None or self._queued is not None or (self._job is not None and not self._job.wrote
                                            and self._request.existing is None)

    def back(self):
        page = self.page
        if page is self.scan_page:
            self.show_page(self.tuner_page)
        elif page in (self.wait_page, self.channels_page):
            self._leave_job()
            self.show_page(self.iptv_page)
        elif page is self.failed_page:
            self.show_page(self.iptv_page)
        else:
            self.show_page(self.source_page)

    def next(self):
        page = self.page
        if page is not self.scan_page and not page.ready():
            return
        if page is self.source_page:
            if page.is_tuner():
                self.tuner_page.set_destination(self.server().get('name') or 'the server')
                self.tuner_page.load()
                self.show_page(self.tuner_page)
            elif page.is_server():
                self.wants_server = True
                self.accept()
            elif page.builtin_radio.isChecked():
                self.wants_builtin = True
                self.accept()
            elif page.plain() is not None:
                self.wants_plain = page.plain()
                self.accept()
            else:
                if not self.fixed:
                    page.leave_server()
                self.iptv_page.open()
                self.show_page(self.iptv_page)
                self.form.location_input.setFocus()
        elif page is self.tuner_page:
            self._scan()
        elif page in (self.iptv_page, self.failed_page):
            request = self.form.read()
            if request is None:
                self.show_page(self.iptv_page)
                return
            if request.server.get('direct'):
                if request.existing is not None:
                    # It keeps the channels chosen before, and is only read again.
                    self.host.open_direct_playlist(request.source)
                    self.accept()
                    return
                self._prepare(request)
                return
            self._start_job(request)
        elif page is self.channels_page:
            if self._prepared is not None:
                self._add_prepared(page.chooser.chosen_keys())
                return
            job, chooser = self._job, page.chooser
            choose_channels(job.source, chooser.plans, chooser.chosen_keys())
            self.wait_page.busy('Adding the channels…')
            job.answer_choice(True)
            if self._job is job:
                self.show_page(self.wait_page)

    # Tuners -----------------------------------------------------------------

    def _scan(self):
        page = self.tuner_page
        chosen, tuners = page.chosen_places(), page.chosen_tuners()
        if not chosen or not tuners:
            return
        if self.scan_page is not None:
            area = self._areas.pop(self.scan_page)
            self.stack.removeWidget(area)
            area.deleteLater()
        server = self.server()
        self.scan_page = ScanPage(self, server)
        self._add_page(self.scan_page, self.scan_page)
        self.scan_page.view.ended.connect(self._scan_ended)
        self.show_page(self.scan_page)
        self.host.remember_tuner_devices(server, [device.uuid for device in self.devices])
        remembered = self.host.source_places(server)
        self.scan_page.view.start(
            lambda admin: prepare_networks(admin, chosen, tuners, remembered),
            encrypted=page.encrypted_check.isChecked(), advice=_firewall_advice(server, tuners))

    def _scan_ended(self, added):
        self._sync()
        if added:
            self.scanned = True
            self.message = self.scan_page.view.status.text()
            self.host.playlist_imported(self.server())
        self.cancel_btn.setFocus()

    # IPTV -------------------------------------------------------------------

    def _prepare(self, request):
        """Read a playlist this app plays by itself, so that its channels can be chosen."""
        source = request.source
        self.wait_page.busy('Reading the channels…', f'{source.name}. Loading a large playlist can take a while.')

        def ready(listed, skipped, problem):
            if self._prepared is not prepared:
                return
            self._prepare_timer.stop()
            if problem:
                self._drop_prepared()
                self.failed_page.show_problem(
                    'Could not read the channels', problem, CHECKS[source.source_type], True, False)
                self.show_page(self.failed_page)
                return
            self._listed = listed
            self.channels_page.load(listed, source, {channel.key for channel in listed}, skipped)
            self.show_page(self.channels_page)
            self.channels_page.chooser.search_input.setFocus()

        prepared = self._prepared = self.host.direct.prepare(source, ready)
        self._prepare_timer.start(PREPARE_MS)
        self.show_page(self.wait_page)

    def _show_preparing(self):
        if self._prepared is not None and self._prepared.words and self.page is self.wait_page:
            announce_label(self.wait_page.status, self._prepared.words)

    def _add_prepared(self, kept):
        prepared = self._prepared
        self.wait_page.busy('Adding the channels…')
        self.show_page(self.wait_page)

        def added(problem):
            if self._prepared is not prepared:
                return
            if problem:
                self._drop_prepared()
                self.failed_page.show_problem('Could not add the channels', problem, (), True, False)
                self.show_page(self.failed_page)
                return
            self._prepared = None
            self.accept()

        self.host.direct.add_prepared(prepared, self._listed, kept, added)

    def _drop_prepared(self):
        self._prepare_timer.stop()
        prepared, self._prepared, self._listed = self._prepared, None, []
        if prepared is not None:
            self.host.direct.drop_prepared(prepared)

    def _start_job(self, request):
        self._request = request
        name = self.form.name_input.text().strip() or request.source.name
        new = request.existing is None
        self.wait_page.busy('Reading the channels…' if new else 'Updating the channels…',
                            f'{name}. Loading a large playlist can take a while.')
        if self._leaving is not None:
            # The source it reads may be this one, and only one job a source runs at a time.
            self._queued = request
            self.show_page(self.wait_page)
            return
        self._queued = None
        job = self._job = PlaylistJob(
            self.host, request.source, request.server, first_import=new,
            ask_commands=lambda count, server: ask_to_run_commands(self, count, server),
            choose=self._choose if new else None, parent=self,
        )
        job.status.connect(lambda message: self._step(job, message))
        job.progress.connect(lambda done, total: self._progress(job, done, total))
        job.checking.connect(self._sync)
        job.finished.connect(lambda message, skipped: self._finished(job, message, skipped))
        job.failed.connect(lambda message: self._failed(job, message))
        self.show_page(self.wait_page)
        job.start()

    def _leave_job(self):
        self._queued = None
        self._drop_prepared()
        job, self._job = self._job, None
        if job is None:
            return
        self._leaving = job
        job.cancel()

    def _left(self, job):
        """A job the user went back from has ended."""
        if job is self._leaving:
            self._leaving = None
            job.dispose()
            if self._queued is not None and not self.closed:
                self._start_job(self._queued)

    def _choose(self, plans, source):
        if self._job is None:
            return False
        self.channels_page.load(plans, source)
        self.show_page(self.channels_page)
        self.channels_page.chooser.search_input.setFocus()
        return PlaylistJob.LATER

    def _step(self, job, message):
        if job is self._job and job.wrote:
            announce_label(self.wait_page.status, message)
            self.wait_page.progress.setRange(0, 0)
            self._sync()

    def _progress(self, job, done, total):
        if job is self._job:
            self.wait_page.progress.setRange(0, max(total, 1))
            self.wait_page.progress.setValue(done)

    def _finished(self, job, message, skipped):
        if job is not self._job:
            self._left(job)
            return
        self._job = None
        self._skipped = list(skipped)
        self.message = message
        page, server = self.wait_page, job.server
        stopped = job.result is not None and job.result.cancelled
        page.set_title('Stopped' if stopped else 'Channels added' if job.result.added else 'Channels up to date')
        page.progress.hide()
        page.details_btn.setVisible(bool(self._skipped))
        self._done_server = server
        page.show_btn.setVisible(not self.host.is_current_server(server))
        announce_label(page.status, message)
        self.show_page(page)
        self.cancel_btn.setFocus()
        self.host.playlist_imported(server)

    def _failed(self, job, message):
        if job is not self._job:
            self._left(job)
            return
        self._job = None
        error, kind = job.error, job.source.source_type
        refused = isinstance(error, (PortalRefused, AccountError)) or str(error) == XTREAM_AUTH_FAILED
        title = SIGN_IN_FAILED if refused else (
            'Could not read the channels' if isinstance(error, PlaylistError) and not job.wrote
            else 'Could not add the channels')
        supervisor = getattr(self.host, 'builtin', None)
        setup = bool(job.server.get('builtin')) and getattr(supervisor, 'setup_issue', None) is not None
        step = setup_step(getattr(supervisor.setup_issue, 'action', '')) if setup else None
        if step:
            title, message = step
        self.failed_page.show_problem(
            title, message, CHECKS[kind] if isinstance(error, PlaylistError) and not job.wrote else (),
            not job.wrote, setup)
        self.show_page(self.failed_page)

    def _show_channels(self):
        self.host.show_server(self._done_server)
        self.accept()

    # Closing ------------------------------------------------------------------

    def reject(self):
        job = self._job
        if job is not None and job.is_running() and job.is_writing() and job.wrote:
            # Half of the channels are on the server; it ends with what is there saved.
            job.cancel()
            announce_label(self.wait_page.status, 'Stopping…')
            return
        super().reject()

    def done(self, result):
        self.closed = True
        self.calls.drop()
        self._queued = None
        self._drop_prepared()
        if self.scan_page is not None:
            self.scan_page.view.stop()
        job, self._job = self._job, None
        if job is not None and not job.is_checking():
            job.cancel()
        for left in (job, self._leaving):
            if left is not None and left.is_running():
                # Its worker returns in a while; the main window keeps it until then.
                left.detach()
                self.host.keep_playlist_job(left)
        self._leaving = None
        super().done(result)


class ScanPage(_Page):
    def __init__(self, window, server):
        super().__init__(window, 'Scanning')
        self.heading.hide()
        self.view = ScanView(server)
        self.layout_.addWidget(self.view, 1)

    finished = property(lambda self: self.view.finished)
    added = property(lambda self: self.view.added)
