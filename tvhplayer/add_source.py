"""Add Source: channels from an antenna, cable or dish, or from an IPTV provider.

One window with a page for each step. A tuner is set up here: pick the tuners
and the place, then the server scans and makes channels of what it finds.
IPTV channels are read by a ``PlaylistJob``, chosen, and added. Server calls
run off the UI thread; ``core.tuner_sources`` and ``core.tuner_setup`` hold
the steps.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
    QPushButton, QRadioButton, QStackedWidget, QVBoxLayout, QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain
    from .core.errors import PlaylistError
    from .core.tvheadend import (
        firewall_allow_command,
        firewall_blocked_devices,
        hdhomerun_address,
        read_windows_builtin_tuners,
    )
    from .core.playlist import XTREAM_AUTH_FAILED, AccountError, SkippedEntry
    from .core.tvheadend import (
        PRESENT as HAS_SERVERS, device_name, devices, discover_satip, prepare_networks, without_numbers,
    )
    from .core.models import SATELLITE
    from .core.playlist_source import choose_channels
    from .core.saved_servers import find_server
    from .core.stalker import PortalRefused
    from .core.tvheadend import read_tuners
    from .player_bar import IconToolButton
    from .playlist_dialogs import ChannelChooser, channel_count, found_text, media_words, show_skipped, skipped_words
    from .source_form import PLAYLIST, PORTAL, XTREAM, SourceForm
    from .local_server import setup_step
    from .server_ui import PlaylistJob, ScanPage, TunerBox, TunerPage, firewall_advice, ask_to_run_commands
    from .source_widgets import (
        Calls, ChoiceCard, SourceIcon, _Page, _Section, _plural, card, clear_layout, page_area, small,
    )
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain
    from core.errors import PlaylistError
    from core.tvheadend import (
        firewall_allow_command,
        firewall_blocked_devices,
        hdhomerun_address,
        read_windows_builtin_tuners,
    )
    from core.playlist import XTREAM_AUTH_FAILED, AccountError, SkippedEntry
    from core.tvheadend import (
        PRESENT as HAS_SERVERS, device_name, devices, discover_satip, prepare_networks, without_numbers,
    )
    from core.models import SATELLITE
    from core.playlist_source import choose_channels
    from core.saved_servers import find_server
    from core.stalker import PortalRefused
    from core.tvheadend import read_tuners
    from player_bar import IconToolButton
    from playlist_dialogs import ChannelChooser, channel_count, found_text, media_words, show_skipped, skipped_words
    from source_form import PLAYLIST, PORTAL, XTREAM, SourceForm
    from local_server import setup_step
    from server_ui import PlaylistJob, ScanPage, TunerBox, TunerPage, firewall_advice, ask_to_run_commands
    from source_widgets import (
        Calls, ChoiceCard, SourceIcon, _Page, _Section, _plural, card, clear_layout, page_area, small,
    )

# SAT>IP servers answer discovery within a few seconds. The server looks for HDHomeRun
# tuners by itself every 15 seconds.
DISCOVERY_WAIT_SECONDS = 4
# How often to look what is being done with a playlist.
PREPARE_MS = 250
SIGN_IN_FAILED = 'Could not sign in'
# Where IPTV goes that no server is needed for.
DIRECT = {'name': 'TVHplayer', 'url': 'direct', 'direct': True}
# What to look at when a source could not be read, by its kind.
NOTHING_TO_ADD = 'This source has no channels, movies or series.'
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


def search_button(folder):
    """Searches for tuners again, small beside what was found."""
    button = IconToolButton(Path(folder) / 'refresh.svg', 14)
    # No taller than the words beside it need.
    button.setFixedSize(26, 26)
    explain(button, 'Search for new tuners')
    describe(button, 'Search for new tuners')
    return button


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
        # What the source has in all, when it has more than channels.
        self.summary = QLabel('')
        bold = self.summary.font()
        bold.setBold(True)
        self.summary.setFont(bold)
        self.summary.setWordWrap(True)
        self.summary.hide()
        self.layout_.addWidget(self.summary)
        self.intro = QLabel('')
        self.intro.setWordWrap(True)
        self.layout_.addWidget(self.intro)
        # In place of the channels to choose from, for a source that has none.
        self.only = QFrame()
        self.only.setFrameShape(QFrame.Shape.StyledPanel)
        self.only_rows = QFormLayout(self.only)
        self.only_rows.setContentsMargins(16, 12, 16, 12)
        self.only.hide()
        self.layout_.addWidget(self.only)
        self.where = QLabel('You will find them under Movies and Series.')
        self.where.setEnabled(False)
        self.where.hide()
        self.layout_.addWidget(self.where)
        self._media = None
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

    def load(self, plans, source, chosen=None, skipped=(0, ()), media=None):
        """``skipped`` is how many entries were left out already, and the first of them with why.

        ``media`` says what the source has beside channels. All of that is added; only channels are chosen.
        """
        if self.chooser is not None:
            self.chooser.setParent(None)
            self.chooser.deleteLater()
            self.chooser = None
        words = media_words(media)
        self._media = media if words else None
        only = bool(words) and not plans
        self.summary.setVisible(bool(words))
        self.only.setVisible(only)
        self.where.setVisible(only)
        self.heading.setText(f'Add {source.name}' if only else 'Select channels')
        self._skipped = skipped
        self.skipped_row.setVisible(bool(skipped[0]))
        self.skipped_label.setText(f'{skipped_words(skipped[0])}.')
        if only:
            self.summary.setText(words)
            self.intro.setText(f'{source.name} has no TV channels.')
            while self.only_rows.rowCount():
                self.only_rows.removeRow(0)
            if media.movies.shown:
                self.only_rows.addRow('Movies', QLabel(f'{media.movies.items:,}'))
            if media.series.shown:
                self.only_rows.addRow('Series', QLabel(words.split(' · ')[-1].replace(' series', '').replace('(', '· ').rstrip(')')))
            return
        if words:
            self.summary.setText(f'{channel_count(len(plans))} · {words}')
            self.intro.setText(f'All movies and series of {source.name} are added. Select channels to use. '
                               'You can change this later.')
        else:
            self.intro.setText(f'{found_text(source.name, plans)} You can change this later.')
        self.chooser = ChannelChooser(plans, source, self, chosen)
        self.chooser.changed.connect(self.changed)
        self.layout_.addWidget(self.chooser, 1)

    def ready(self):
        # A source with movies or series can be added without any of its channels.
        return self._media is not None or self.chooser is not None and self.chooser.any_chosen()

    @property
    def adds_a_source(self):
        """Whether more than channels is added, which the button says."""
        return self._media is not None

    def chosen_keys(self):
        return self.chooser.chosen_keys() if self.chooser is not None else set()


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
        self.tuner_page = TunerPage(self) if HAS_SERVERS else None
        self.iptv_page = IptvPage(self)
        self.form = self.iptv_page.form
        self.wait_page = WaitPage(self)
        self.failed_page = FailedPage(self)
        self.channels_page = ChannelsPage(self)
        self.scan_page = None
        self._areas = {}
        for page in (self.source_page, *([self.tuner_page] if self.tuner_page else []), self.iptv_page, self.failed_page):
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
            self.tuner_page: '&Scan', self.failed_page: '&Try Again',
            self.channels_page: '&Add Source' if self.channels_page.adds_a_source else '&Add Channels',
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
                self._add_prepared(page.chosen_keys())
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
            encrypted=page.encrypted_check.isChecked(), advice=firewall_advice(server, tuners))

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
            if not listed and not media_words(prepared.media):
                # An account without channels, movies or series: there is nothing to add.
                self._drop_prepared()
                self.failed_page.show_problem('Could not read the channels', NOTHING_TO_ADD, CHECKS[source.source_type],
                                              True, False)
                self.show_page(self.failed_page)
                return
            self.channels_page.load(listed, source, {channel.key for channel in listed}, skipped, prepared.media)
            self.show_page(self.channels_page)
            if self.channels_page.chooser is not None:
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
