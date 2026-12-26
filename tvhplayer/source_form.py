"""The fields of an IPTV source, shared by Add Source and the page of a source, and reading them into a source to save."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain
    from .core import features
    from .core.playlist import playlist_name, xtream_account, xtream_playlist_url
    from .core.saved_servers import server_key
    from .core.playlist_source import (
        UPDATE_LABELS, UPDATE_SETTINGS, PlaylistSource, find_source, normalize_request_headers, same_source,
        unique_name,
    )
    from .core.stalker import clean_mac, portal_account, portal_location, portal_name
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain
    from core import features
    from core.playlist import playlist_name, xtream_account, xtream_playlist_url
    from core.saved_servers import server_key
    from core.playlist_source import (
        UPDATE_LABELS, UPDATE_SETTINGS, PlaylistSource, find_source, normalize_request_headers, same_source,
        unique_name,
    )
    from core.stalker import clean_mac, portal_account, portal_location, portal_name

PLAYLIST, XTREAM, PORTAL = 'm3u', 'xc', 'stalker'
KINDS = (
    (PLAYLIST, 'P&laylist', 'You have a web address or a file from your provider'),
    (XTREAM, '&Xtream Codes', 'You have a server address, a user name and a password'),
    (PORTAL, 'S&talker portal', 'You have a portal address and a MAC address'),
)
# What common players and browsers call themselves, for providers that serve only known apps. An address saved with
# one of these is shown by its name, so keep the old words when adding a newer version.
USER_AGENTS = (
    ('VLC', 'VLC/3.0.21 LibVLC/3.0.21'),
    ('Kodi', 'Kodi/21.2 (X11; Linux x86_64) LibreELEC/12.0 App_Bitness/64 Version/21.2-Git:21.2-Omega'),
    ('Firefox', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0'),
    ('Chrome', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
               'Chrome/131.0.0.0 Safari/537.36'),
)
# The choice to type one, which no provider can ask for by this name.
CUSTOM = '\n'
COMMON_HEADERS = (
    ('Referer', 'https://example.com/', 'The web page the stream is played from'),
    ('Origin', 'https://example.com', 'The website, without the page'),
    ('Cookie', 'name=value', 'Keeps you signed in to a website'),
    ('Authorization', 'Bearer TOKEN', 'An access token from your provider'),
)
PORTAL_NOTE = 'The channels play and record while TVHplayer is open.'
DEVICE_NOTE = (
    'Fill these in only if this account already uses them in another app. '
    'Some providers keep the first ones they get for good.'
)


@dataclass
class SourceRequest:
    """What the form asks for: ``existing`` is the saved source it changes, if any."""

    source: PlaylistSource
    server: dict
    existing: Optional[PlaylistSource] = None
    # The saved source is read from a new address or account.
    moved: bool = False


def update_label(every):
    return next((label for value, label, _words in UPDATE_LABELS if value == every), 'Never')


def fill_updates(combo, usual):
    """Offer when to read a playlist again. ``usual`` is the choice in Settings, for those without their own."""
    combo.addItem(f'{update_label(usual)} (default)', UPDATE_SETTINGS)
    for value, label, _words in UPDATE_LABELS:
        combo.addItem(label, value)
    combo.setToolTip('The default is set in Settings, under Channels')


def _field(label, *widgets):
    """A label with its field under it."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    layout.addWidget(label)
    row = QHBoxLayout()
    for index, widget in enumerate(widgets):
        row.addWidget(widget, 0 if index else 1)
    layout.addLayout(row)
    return box


def reveal_button(field):
    """Shows what is typed in a password field, until it is pressed again."""
    button = QPushButton('Show')
    button.setCheckable(True)
    button.setAutoDefault(False)

    def toggled(on):
        field.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        button.setText('Hide' if on else 'Show')
        explain(button, 'Cover the password again' if on else 'See the password as it is typed',
                'Hide password' if on else 'Show password')

    toggled(False)
    # As wide with either word, so that the field stays as it is.
    width = button.sizeHint().width()
    button.setText('Hide')
    button.setMinimumWidth(max(width, button.sizeHint().width()))
    button.setText('Show')
    button.toggled.connect(toggled)
    return button


def _pair(*boxes):
    """Two fields side by side, equally wide."""
    row = QWidget()
    grid = QGridLayout(row)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(12)
    for index, box in enumerate(boxes):
        # Level at the top, also when one says under it what is wrong.
        grid.addWidget(box, index // 2, index % 2, Qt.AlignmentFlag.AlignTop)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    return row


class SourceForm(QWidget):
    """``source`` is the saved source to edit, or None for a new one on ``server``."""

    changed = pyqtSignal()

    def __init__(self, host, source=None, server=None, parent=None):
        super().__init__(parent)
        self._host = host
        self.source = PlaylistSource.from_dict(source.to_dict()) if source is not None else None
        # The field that is wrong, with the words under it.
        self._wrong = None
        self._server = server
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        kinds = QHBoxLayout()
        kinds.setSpacing(28)
        self.kind_group = QButtonGroup(self)
        self.kind_radios = {}
        portals = host.supports_portals() or hasattr(host, 'direct_sources') or (source is not None and source.source_type == PORTAL)
        for kind, text, words in KINDS:
            if kind == PORTAL and not portals:
                continue
            radio = QRadioButton(text)
            explain(radio, words)
            self.kind_radios[kind] = radio
            self.kind_group.addButton(radio)
            kinds.addWidget(radio)
        kinds.addStretch(1)
        self.kinds_row = QWidget()
        self.kinds_row.setLayout(kinds)
        kinds.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.kinds_row)

        self.location_input = QLineEdit()
        self.browse_btn = QPushButton('&Browse…')
        self.browse_btn.clicked.connect(self._browse)
        explain(self.browse_btn, 'Choose a playlist file on this computer', 'Browse')
        self.location_label = buddy_label('Web address or &file:', self.location_input)
        layout.addWidget(_field(self.location_label, self.location_input, self.browse_btn))

        self.mac_input = QLineEdit()
        self.mac_input.setPlaceholderText('00:1A:79:00:00:00')
        self.mac_box = _field(buddy_label('M&AC address:', self.mac_input), self.mac_input)
        layout.addWidget(self.mac_box)

        self.username_input = QLineEdit()
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.reveal_btn = reveal_button(self.password_input)
        self.login_box = _pair(
            _field(buddy_label('Us&er name:', self.username_input), self.username_input),
            _field(buddy_label('Pass&word:', self.password_input), self.password_input, self.reveal_btn))
        layout.addWidget(self.login_box)

        self.portal_note = QLabel(PORTAL_NOTE)
        self.portal_note.setWordWrap(True)
        self.portal_note.setObjectName('rowDesc')
        layout.addWidget(self.portal_note)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText('Taken from the playlist')
        self.update_combo = QComboBox()
        fill_updates(self.update_combo, host.playlist_updates())
        describe(self.update_combo, description='When the playlist is read again to add new channels and remove old ones.')
        name_box = _field(buddy_label('Na&me:', self.name_input), self.name_input)
        update_box = _field(buddy_label('&Update automatically:', self.update_combo), self.update_combo)
        self.update_box = update_box
        if source is None:
            layout.addWidget(_pair(name_box, update_box))
        else:
            # The page of the source has its kind, name and updates, and sets them itself.
            self.kinds_row.hide()
            for box in (name_box, update_box):
                box.setParent(self)
                box.hide()

        self.more_btn = QToolButton()
        self.more_btn.setText('More &Options')
        self.more_btn.setCheckable(True)
        self.more_btn.setAutoRaise(True)
        self.more_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        explain(self.more_btn, 'For providers that ask for extra details', 'More options')
        layout.addWidget(self.more_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.user_agent_combo = QComboBox()
        for name, agent in (('Default', ''), *USER_AGENTS, ('Custom…', CUSTOM)):
            self.user_agent_combo.addItem(name, agent)
        describe(self.user_agent_combo, description='Which app the provider is told it talks to.')
        self.user_agent_input = QLineEdit()
        self.user_agent_input.setPlaceholderText('Type a user agent')
        describe(self.user_agent_input, 'Custom user agent')
        self.headers_input = QLineEdit()
        self.headers_input.setPlaceholderText('{"Referer":"https://example.com/"}')
        self.headers_btn = QToolButton()
        self.headers_btn.setText('?')
        self.headers_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.headers_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.headers_btn.setStyleSheet('QToolButton::menu-indicator { image: none; }')
        explain(self.headers_btn, 'Add a common header, then change its value', 'Common headers')
        menu = QMenu(self.headers_btn)
        for name, value, words in COMMON_HEADERS:
            # The words stand where other menus have the keys.
            action = menu.addAction(f'{name}\t{words}')
            action.triggered.connect(lambda _checked=False, name=name, value=value: self._add_header(name, value))
        self.headers_btn.setMenu(menu)
        agent_box = _field(buddy_label('User a&gent:', self.user_agent_combo), self.user_agent_combo)
        agent_box.layout().addWidget(self.user_agent_input)
        self.web_box = _pair(
            agent_box, _field(buddy_label('Ot&her headers:', self.headers_input), self.headers_input, self.headers_btn))
        self.user_agent_combo.currentIndexChanged.connect(self._agent_chosen)
        self.user_agent_input.hide()
        layout.addWidget(self.web_box)
        # For a source this app plays by itself: a server leaves movies and series out anyway.
        self.live_only_check = QCheckBox('Li&ve channels only')
        explain(self.live_only_check, 'Leave out movies and series, which makes a very large source quicker to read',
                'Live channels only')
        layout.addWidget(self.live_only_check)

        self.serial_input, self.device_input, self.device2_input = QLineEdit(), QLineEdit(), QLineEdit()
        boxes = []
        for text, field in (('&Serial number:', self.serial_input), ('Device ID &1:', self.device_input),
                            ('Device ID &2:', self.device2_input)):
            field.setPlaceholderText('Optional')
            boxes.append(_field(buddy_label(text, field), field))
        self.device_box = QWidget()
        device = QVBoxLayout(self.device_box)
        device.setContentsMargins(0, 0, 0, 0)
        note = QLabel(DEVICE_NOTE)
        note.setWordWrap(True)
        note.setObjectName('rowDesc')
        device.addWidget(note)
        device.addWidget(_pair(*boxes))
        layout.addWidget(self.device_box)

        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)
        for field in self.findChildren(QLineEdit):
            field.textEdited.connect(lambda _text, field=field: self._corrected(field))

        self.kind_radios[self.source.source_type if self.source is not None else PLAYLIST].setChecked(True)
        if self.source is not None:
            self._fill(self.source)
        self.kind_group.buttonToggled.connect(lambda _button, on: self._kind_changed() if on else None)
        self.more_btn.toggled.connect(lambda _on: self._sync())
        self.set_server(server)

    def user_agent(self):
        """What the provider is told, or '' for the app's own."""
        agent = self.user_agent_combo.currentData()
        return self.user_agent_input.text().strip() if agent == CUSTOM else agent

    def set_user_agent(self, agent):
        known = self.user_agent_combo.findData(agent)
        self.user_agent_input.setText('' if known >= 0 else agent)
        self.user_agent_combo.setCurrentIndex(known if known >= 0 else self.user_agent_combo.findData(CUSTOM))

    def _agent_chosen(self):
        custom = self.user_agent_combo.currentData() == CUSTOM
        if self._wrong is self.user_agent_input:
            self.say('')
        self.user_agent_input.setVisible(custom)
        if custom and self.isVisible():
            self.user_agent_input.setFocus()

    def _add_header(self, name, value):
        """Add a header to those typed, with its value selected to be typed over. One that is there keeps its own."""
        try:
            headers = json.loads(self.headers_input.text().strip() or '{}')
            if not isinstance(headers, dict) or not all(isinstance(item, str) for item in headers.values()):
                # Save would not take them either.
                raise ValueError
        except ValueError:
            self._bad_headers()
            return
        there = next((key for key in headers if key.lower() == name.lower()), name)
        value = headers.setdefault(there, value)
        self.headers_input.setText(json.dumps(headers, separators=(',', ':'), ensure_ascii=False))
        self._corrected(self.headers_input)
        self.headers_input.setFocus()
        # The value stands behind its name as it is written there.
        written = json.dumps(value, ensure_ascii=False)
        lead = f'{json.dumps(there, ensure_ascii=False)}:'
        start = self.headers_input.text().index(lead + written) + len(lead)
        self.headers_input.setSelection(start + 1, max(len(written) - 2, 0))

    def _bad_headers(self):
        return self.say('Write the other headers as in the example: {"Referer":"https://example.com/"}', self.headers_input)

    def kind(self):
        return next((kind for kind, radio in self.kind_radios.items() if radio.isChecked()), PLAYLIST)

    def set_kind(self, kind):
        self.kind_radios[kind].setChecked(True)

    def set_server(self, server):
        """Where a new source goes. A portal can be played directly or go to the built-in server."""
        self._server = server
        if self.source is None:
            self.update_box.setVisible(not (server or {}).get('direct'))
        portal = self.kind_radios.get(PORTAL)
        if self.source is None and portal is not None:
            here = bool(server) and bool(
                server.get('direct') or server.get('builtin') and self._host.supports_portals())
            if not here and portal.isChecked():
                self.set_kind(PLAYLIST)
            portal.setVisible(here)
        self._sync()

    def set_updates(self, every):
        self.update_combo.setCurrentIndex(max(self.update_combo.findData(every), 0))

    def server(self):
        """The server that gets the channels, or None without any."""
        if self.source is not None:
            return self._server or self._host.server_for_playlist(self.source)
        return self._server or None

    def _sync(self):
        kind = self.kind()
        portal, more = kind == PORTAL, self.more_btn.isChecked()
        label, example = {
            XTREAM: ('Server a&ddress:', 'http://provider.example:8080'),
            PORTAL: ('&Portal address:', 'http://provider.example:8080/c/'),
        }.get(kind, ('Web address or &file:', 'https://example.com/channels.m3u'))
        self.location_label.setText(label)
        self.location_input.setAccessibleName(label.replace('&', '').rstrip(':'))
        self.location_input.setPlaceholderText(example)
        self.browse_btn.setVisible(kind == PLAYLIST)
        self.mac_box.setVisible(portal)
        self.login_box.setVisible(kind != PLAYLIST)
        for field in (self.username_input, self.password_input):
            field.setPlaceholderText('Optional' if portal else '')
        self.portal_note.setVisible(portal and self.source is None)
        self.more_btn.setArrowType(Qt.ArrowType.DownArrow if more else Qt.ArrowType.RightArrow)
        self.web_box.setVisible(more and not portal)
        server = self.server()
        self.live_only_check.setVisible(more and not portal and self.source is None and features.MOVIES_AND_SERIES
                                        and bool(server and server.get('direct')))
        self.device_box.setVisible(more and portal)
        self.changed.emit()

    def _fill(self, source):
        self.name_input.setText(source.name)
        self.set_updates(source.update_every)
        if source.source_type == XTREAM:
            base, username, password = xtream_account(source.location)
            self.location_input.setText(base)
            self.username_input.setText(username)
            self.password_input.setText(password)
        elif source.source_type == PORTAL:
            server, account = portal_account(source.location)
            self.location_input.setText(server)
            self.mac_input.setText(account['mac'])
            self.username_input.setText(account['login'])
            self.password_input.setText(account['password'])
            self.serial_input.setText(account['serial'])
            self.device_input.setText(account['device'])
            self.device2_input.setText(account['device2'])
        else:
            self.location_input.setText(source.location)
        headers = dict(source.request_headers)
        self.set_user_agent(headers.pop('User-Agent', ''))
        self.headers_input.setText(json.dumps(headers, separators=(',', ':')) if headers else '')
        self.more_btn.setChecked(bool(self.user_agent()) or any(field.text() for field in (
            self.headers_input, self.serial_input, self.device_input, self.device2_input)))

    def _browse(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, 'Choose a Playlist', '', 'Playlists (*.m3u *.m3u8);;All files (*)'
        )
        if path:
            self.location_input.setText(path)

    def _kind_changed(self):
        # What was wrong in the fields of the other kind says nothing about these.
        if self.status_label.isVisibleTo(self):
            self.say('')
        self._sync()

    def say(self, message, field=None, failed=False):
        """Show ``message`` at the end, in red when something ``failed``.

        With the ``field`` that is wrong it stands in red under that one, which gets the focus.
        """
        layout = self.layout() if field is None else field.parentWidget().layout()
        if self.status_label.parentWidget() is not layout.parentWidget():
            layout.addWidget(self.status_label)
        self._mark(field)
        self._bad = field is not None or failed
        self._color_words()
        self.status_label.setVisible(bool(message))
        announce_label(self.status_label, message)
        if field is not None:
            if field in (self.headers_input, self.user_agent_input):
                self.more_btn.setChecked(True)
            field.setFocus()
        return None

    def _mark(self, field):
        """Give the field that is wrong a red edge, and the last one its own again."""
        for one, wrong in ((self._wrong, False), (field, True)):
            if one is not None:
                one.setProperty('wrong', wrong)
                one.update()
        self._wrong = field

    def _color_words(self):
        palette = QPalette()
        if self._bad:
            dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
            palette.setColor(QPalette.ColorRole.WindowText, QColor('#ff9a8c' if dark else '#a3281b'))
        self.status_label.setPalette(palette)

    _bad = False

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and self._bad:
            # Light or dark was changed while something is wrong.
            self._color_words()

    def _corrected(self, field):
        """What was wrong is being put right."""
        if field is self._wrong:
            self.say('')

    def _location(self):
        """The address with the account in it, or None once told what is missing."""
        kind, location = self.kind(), self.location_input.text().strip()
        if not location:
            return self.say({
                XTREAM: 'Enter the server address.', PORTAL: 'Enter the portal address.',
            }.get(kind, 'Enter a web address or choose a file.'), self.location_input)
        if kind == XTREAM:
            for field, name in ((self.username_input, 'user name'), (self.password_input, 'password')):
                if not field.text().strip():
                    return self.say(f'Enter the {name} your provider gave you.', field)
            return xtream_playlist_url(location, self.username_input.text(), self.password_input.text())
        if kind == PORTAL:
            if not clean_mac(self.mac_input.text()):
                return self.say('Enter the MAC address your provider registered, such as 00:1A:79:00:00:00.',
                                self.mac_input)
            return portal_location(
                location, self.mac_input.text(), self.username_input.text(), self.password_input.text(),
                self.serial_input.text(), self.device_input.text(), self.device2_input.text())
        return location

    def _headers(self):
        if self.kind() == PORTAL:
            return {}
        try:
            headers = normalize_request_headers(json.loads(self.headers_input.text().strip() or '{}'), strict=True)
        except ValueError:
            return self._bad_headers()
        agent = self.user_agent()
        if '\r' in agent or '\n' in agent:
            return self.say('The user agent must be one line.', self.user_agent_input)
        if agent:
            headers['User-Agent'] = agent
        return normalize_request_headers(headers)

    def read(self):
        """The ``SourceRequest`` of the fields, or None once told what is wrong."""
        self.say('')
        kind = self.kind()
        location = self._location()
        if location is None:
            return None
        headers = self._headers()
        if headers is None:
            return None
        server = self.server()
        if server is None:
            return self.say('This playlist\'s server is no longer available.' if self.source is not None
                            else 'Add a server first.', failed=True)
        key, where = server_key(server), server.get('name', 'this server')
        sources = self._host.direct_sources() if server.get('direct') else self._host.playlist_sources()
        if self.source is not None:
            # The saved copy, which a refresh may have changed while this window was open.
            existing = next((item for item in sources if same_source(item, self.source)), self.source)
        else:
            existing = find_source(sources, location, key, kind)
        if existing is not None:
            source = PlaylistSource.from_dict(existing.to_dict())
        else:
            found = portal_name(location) if kind == PORTAL else playlist_name(location)
            source = PlaylistSource(unique_name(sources, found, key), location, key)
        name = ' '.join(self.name_input.text().split())
        if name and name != source.name:
            others = [item for item in sources if existing is None or not same_source(item, existing)]
            if unique_name(others, name, key) != name:
                return self.say(f'Another playlist on {where} is already called {name}.', self.name_input)
        update_every = self.update_combo.currentData()
        if self.source is None and existing is not None and not update_every:
            update_every = source.update_every
        source.source_type = kind
        source.edit(name or source.name, location, headers, update_every)
        if self.source is None and existing is None and self.live_only_check.isChecked():
            # Its movies and series are passed over, which a very large source is read faster without.
            source.movies = source.series = False
        # A new address or account is read from there; the channels stay and are updated.
        moved = self.source is not None and not same_source(existing, source)
        if moved:
            other = find_source(sources, location, key, kind)
            if other is not None and not same_source(other, existing):
                return self.say(f'{other.name} already reads from this address on {where}.', self.location_input)
        return SourceRequest(source, server, existing, moved)
