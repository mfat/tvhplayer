"""The sources of one server, as shown in the Servers window, and the small windows opened from there."""

from __future__ import annotations

import html
import re
import sys
import time

from PyQt6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from .add_source import (
        ADD_WAIT_SECONDS, SOURCE_ICONS, AddSourceDialog, Calls, ChoiceCard, DeviceRow, PlacePicker, ScanView, _firewall_advice, _Section, card, clear_layout,
        heading, page_area, run_unwatched, small,
    )
    from .core.playlist import ChannelPlan
    from .core.playlist_sync import (
        UPDATE_LABELS, PlaylistSource, account_state, find_server, find_source, health_counts, same_source, server_key,
    )
    from .core.channel_edit import check_number
    from .core.source_streams import add_stream, make_channel, read_streams, remove_stream, save_stream
    from .core.tuner_setup import discover_satip, follow_new_channels, map_services, scan_regions
    from .core.tuner_sources import (
        KIND_OF_CLASS, SATELLITE, OtherSource, Prepared, ServerSources, TunerSource, change_source, copy_tuners, devices,
        drop_empty_channels, places, read_sources, remove_networks, scan_results, set_devices, source_settings, tuner_networks, unused_streams,
    )
    from .core.tuners import read_tuners
    from .core.xmltv import is_local_server
    from .guide_dialogs import ChannelGuides, GuideDialog
    from .player_bar import file_icon
    from .playlist_dialogs import (
        BUSY, CHECK_HINT, CheckResultsDialog, ChooseChannelsDialog, EditSourceDialog, PlaylistJob, ask_to_choose, channel_count, health_text,
        waits_for_server,
    )
    from .two_line_list import STATUS_ROLE, TwoLineDelegate, smaller_font, status_dot
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from add_source import (
        ADD_WAIT_SECONDS, SOURCE_ICONS, AddSourceDialog, Calls, ChoiceCard, DeviceRow, PlacePicker, ScanView, _firewall_advice, _Section, card, clear_layout,
        heading, page_area, run_unwatched, small,
    )
    from core.playlist import ChannelPlan
    from core.playlist_sync import (
        UPDATE_LABELS, PlaylistSource, account_state, find_server, find_source, health_counts, same_source, server_key,
    )
    from core.channel_edit import check_number
    from core.source_streams import add_stream, make_channel, read_streams, remove_stream, save_stream
    from core.tuner_setup import discover_satip, follow_new_channels, map_services, scan_regions
    from core.tuner_sources import (
        KIND_OF_CLASS, SATELLITE, OtherSource, Prepared, ServerSources, TunerSource, change_source, copy_tuners, devices,
        drop_empty_channels, places, read_sources, remove_networks, scan_results, set_devices, source_settings, tuner_networks, unused_streams,
    )
    from core.tuners import read_tuners
    from core.xmltv import is_local_server
    from guide_dialogs import ChannelGuides, GuideDialog
    from player_bar import file_icon
    from playlist_dialogs import (
        BUSY, CHECK_HINT, CheckResultsDialog, ChooseChannelsDialog, EditSourceDialog, PlaylistJob, ask_to_choose, channel_count, health_text,
        waits_for_server,
    )
    from two_line_list import STATUS_ROLE, TwoLineDelegate, smaller_font, status_dot

DOT_ROLE = STATUS_ROLE + 1
KIND_ROLE = STATUS_ROLE + 2
TYPE_ROLE = STATUS_ROLE + 3
IPTV_TYPES = {'m3u': 'Playlist', 'xc': 'Xtream Codes', 'stalker': 'Stalker portal'}
KIND_WORDS = {'aerial': 'Aerial', 'cable': 'Cable', 'satellite': 'Satellite', 'iptv': 'IPTV'}
OK_COLOR, BUSY_COLOR, IDLE_COLOR, NEWS_COLOR = '#2e8b57', '#2563eb', '#9ca3af', '#c77700'
ACCOUNT_COLORS = {'ended': '#dc2626', 'blocked': '#dc2626', 'soon': NEWS_COLOR}
BUSY_POLL_MS = 1000
# How often a server that is scanning is asked how many channels it has now.
SCAN_POLL_SECONDS = 5
# How often to look whether the server has made the channels asked for.
ADD_POLL_SECONDS = 1
REMOVED_SERVERS = 'Removed servers'
# Looking for network tuners takes the server a few seconds.
DISCOVERY_WAIT_SECONDS = 4


def _sentence(words):
    return words[:1].upper() + words[1:]


class SourceDelegate(QStyledItemDelegate):
    """A source: its icon, its name over a smaller line, and at the end its type and a dot for its state."""

    ICON, DOT = 22, 10

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self._folder = folder
        self._icons = {}

    def _icon(self, kind, ink):
        key = (kind, ink.name())
        if key not in self._icons:
            self._icons[key] = file_icon(f'{self._folder}/{SOURCE_ICONS[kind]}', ink.name(), self.ICON)
        return self._icons[key]

    def sizeHint(self, option, index):
        height = QFontMetrics(option.font).height() + QFontMetrics(smaller_font(option.font)).height() + 12
        return QSize(super().sizeHint(option, index).width(), max(height, self.ICON + 12))

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name, status = opt.text, index.data(STATUS_ROLE) or ''
        opt.text = ''
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        palette = opt.palette
        ink = palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        dim = ink if selected or prefers_high_contrast() else palette.color(QPalette.ColorRole.PlaceholderText)
        rect = opt.rect.adjusted(12, 0, -12, 0)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = rect.center().y()
        self._icon(index.data(KIND_ROLE) or 'iptv', ink).paint(
            painter, QRect(rect.left(), middle - self.ICON // 2, self.ICON, self.ICON))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(index.data(DOT_ROLE) or IDLE_COLOR))
        painter.drawEllipse(rect.right() - self.DOT, middle - self.DOT // 2, self.DOT, self.DOT)
        rect.adjust(self.ICON + 12, 0, -self.DOT - 12, 0)
        small_font = smaller_font(opt.font)
        above, below = QFontMetrics(opt.font), QFontMetrics(small_font)
        kind = index.data(TYPE_ROLE) or ''
        if kind:
            painter.setFont(small_font)
            painter.setPen(dim)
            painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, kind)
            rect.adjust(0, 0, -below.horizontalAdvance(kind) - 16, 0)
        top = rect.top() + (rect.height() - above.height() - below.height()) // 2
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for font, metrics, color, text, y in ((opt.font, above, ink, name, top),
                                              (small_font, below, dim, status, top + above.height())):
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(QRect(rect.left(), y, rect.width(), metrics.height()), align,
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))
        painter.restore()


class SourcesPanel(QWidget):
    """``host`` is the main window. ``show_server`` says whose sources to list."""

    # A job that changes the server started or ended.
    busy_changed = pyqtSignal()

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self._host = host
        self._server = None
        self._message = ''
        self._action = None
        self._shown = ()
        self._local = False
        self._read_at = 0.0
        self._orphans = False
        self._job = None
        self._stopping = None
        self._edited_server = 'the server'
        self._read = ServerSources()
        self._reading = False
        self._read_error = ''
        self._calls = Calls(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        row = self.top_row = QHBoxLayout()
        self.add_btn = QPushButton('+ Add S&ource…')
        self.add_btn.setProperty('primary', True)
        font = QFont(self.add_btn.font())
        font.setWeight(QFont.Weight.DemiBold)
        self.add_btn.setFont(font)
        explain(self.add_btn, 'Add channels from an aerial, cable, satellite or IPTV', 'Add source')
        self.add_btn.clicked.connect(self._add)
        row.addStretch(1)
        row.addWidget(self.add_btn)
        layout.addLayout(row)

        # A line in place of the list, with what can be done about it.
        self.note, note = card()
        note.setContentsMargins(16, 12, 16, 12)
        note.setSpacing(2)
        self.note_title = _Section('')
        self.note_title.setTextFormat(Qt.TextFormat.PlainText)
        self.note_text = QLabel('')
        self.note_text.setWordWrap(True)
        note.addWidget(self.note_title)
        note.addWidget(self.note_text)
        self.note_btn = QPushButton('')
        self.note_btn.clicked.connect(lambda: self._note_action())
        self._note_action = lambda: None
        note.addSpacing(8)
        note.addWidget(self.note_btn, 0, Qt.AlignmentFlag.AlignLeft)
        note_page = QWidget()
        page = QVBoxLayout(note_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.note)
        page.addStretch(1)
        layout.addWidget(note_page, 1)
        self._note_page = note_page

        list_page = QWidget()
        page = QVBoxLayout(list_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(8)
        self.source_list = QListWidget()
        self.source_list.setItemDelegate(SourceDelegate(getattr(host, 'icons_dir', ''), self.source_list))
        self.source_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.source_list.setMinimumHeight(120)
        describe(self.source_list, 'Sources', 'Where the channels of this server come from.')
        page.addWidget(self.source_list, 1)
        self.detail, detail = card()
        detail.setContentsMargins(16, 12, 16, 12)
        self.detail_title = _Section('')
        self.detail_title.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_text = QLabel('')
        self.detail_text.setWordWrap(True)
        # The number of channels that do not work leads to the list of them.
        self.detail_text.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.detail_text.linkActivated.connect(lambda _link: self._show_health())
        detail.addWidget(self.detail_title)
        detail.addWidget(self.detail_text)
        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        detail.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        describe(self.progress_bar, 'Progress')
        self.progress_bar.hide()
        detail.addWidget(self.progress_bar)
        self.hint_label = QLabel(CHECK_HINT)
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        detail.addWidget(self.hint_label)
        buttons = QHBoxLayout()
        self.refresh_btn = self._button('&Refresh', 'Get the latest channels from your provider', self._refresh)
        self.choose_btn = self._button('&Select Channels…', 'Pick which channels you want in your list',
                                       lambda: self._run(choose=True))
        self.edit_btn = self._button('&Edit…', 'Change its name, address, login or how often it updates', self._edit)
        self.scan_btn = self._button('Sc&an…', 'Find new channels, or switch to another transmitter or region', self._scan)
        self.tuners_btn = self._button('T&uners…', 'Choose which tuners are used for this source', self._tuners)
        self.details_btn = self._button('Detai&ls…', 'See how many channels were found on each frequency', self._details)
        self.remove_btn = self._button('Re&move', 'Remove this source and all its channels', self._confirm_remove)
        self.streams_btn = self._button('Add C&hannels…', 'Add more of its channels to your list',
                                        self._show_streams)
        self._iptv_buttons = (self.refresh_btn, self.choose_btn, self.edit_btn)
        self._tuner_buttons = (self.scan_btn, self.tuners_btn, self.details_btn)
        for button in (self.streams_btn, *self._iptv_buttons, *self._tuner_buttons):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.remove_btn)
        detail.addLayout(buttons)
        page.addWidget(self.detail)
        layout.addWidget(list_page, 1)
        self._list_page = list_page

        self.guide_row = QWidget()
        row = QHBoxLayout(self.guide_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.guide_label = QLabel('')
        self.guide_label.setTextFormat(Qt.TextFormat.PlainText)
        self.guide_btn = QPushButton('T&V Guide Settings…')
        explain(self.guide_btn, 'See which channels have no TV guide, and choose one for them', 'TV guide settings')
        self.guide_btn.clicked.connect(self._guide_settings)
        row.addWidget(self.guide_label, 1)
        row.addWidget(self.guide_btn)
        layout.addWidget(self.guide_row)
        self._guides = ChannelGuides(self, host, self._guides_read, lambda _message: self.guide_label.setText('TV guide'))

        self.source_list.currentRowChanged.connect(lambda _row: self._selection_changed())
        self.source_list.itemDoubleClicked.connect(lambda _item: self._default_action())
        # Updates started elsewhere (at startup, from Settings, or by an Add
        # Source window that was closed) end on their own; follow them.
        self._busy_timer = QTimer(self)
        self._busy_timer.timeout.connect(self._follow_busy)
        self._busy_timer.start(BUSY_POLL_MS)
        self.show_server(None)

    def _button(self, text, words, slot):
        button = QPushButton(text)
        explain(button, words, text.replace('&', '').rstrip('…'))
        button.clicked.connect(lambda: slot())
        button.setMinimumWidth(button.sizeHint().width())
        return button

    # What is shown ----------------------------------------------------------

    def show_server(self, server, *, orphans=False, message='', action=None):
        """List the server's sources. With ``message`` there is none to list yet, and it says why.

        ``action`` is a button for the message: its text, its tooltip and what it does.

        ``orphans`` lists the sources whose server is no longer there.
        """
        # The login too: another one may see and do other things on the same server.
        shown = (server and server_key(server), *((server or {}).get(name) for name in (
            'url', 'username', 'password', 'protocol')), orphans, message, action and action[0])
        if shown == self._shown:
            return
        self._shown = shown
        self._server, self._orphans, self._message, self._action = server, orphans, message, action
        self._calls.drop()
        self._read, self._reading, self._read_error = ServerSources(), False, ''
        self._say('')
        self.source_list.clear()
        if server is not None and not message:
            self.read_server()
        local = server is not None and not message and is_local_server(server)
        self._local = local
        if local:
            self.guide_label.setText('TV guide')
            self._guides.start(server)
        self.reload()

    def read_server(self):
        """Read the tuners' sources from the server, off the UI thread."""
        if self._server is None or self._reading:
            return
        self._reading = True
        mine = [source.network_uuid for source in self._sources() if source.network_uuid]
        known = self._host.known_tuner_devices(self._server)
        self._calls.start(self._server, lambda admin: read_sources(admin, mine, known), self._server_read)

    def _try_again(self):
        self.read_server()
        self._show_page()

    def _server_read(self, found, error):
        self._reading = False
        self._read_at = time.monotonic()
        same, self._read_error = self._read_error == error and found == self._read, error
        if found is not None:
            self._read = found
        if not same or not self.source_list.count():
            self.reload()
            if error and self.source_list.count():
                # The playlists are known here without the server.
                self._say(error)

    def _sources(self):
        sources = self._host.playlist_sources()
        if self._orphans:
            return [source for source in sources if self._host.server_for_playlist(source) is None]
        if self._server is None:
            return []
        key = server_key(self._server)
        return [source for source in sources if source.server == key]

    def _server_of(self, source):
        """The server of a playlist, with the login chosen here when that is one of its."""
        if self._server is not None and source.server == server_key(self._server):
            return self._server
        return self._host.server_for_playlist(source)

    @staticmethod
    def _identity(source):
        if source is None:
            return None
        if isinstance(source, (TunerSource, OtherSource)):
            return source.uuid
        return source.source_type, source.location

    def reload(self, select=None):
        """List the sources again, keeping the selected one."""
        if self._message:
            self._show_page()
            return
        chosen = self._identity(select if select is not None else self.selected())
        row_before = self.source_list.currentRow()
        found = [*self._read.tuners, *self._sources(), *self._read.others]
        self.source_list.blockSignals(True)
        self.source_list.clear()
        current = -1
        for row, source in enumerate(found):
            item = QListWidgetItem()
            # The source itself, not a dict: reading a dict back copied its whole channel map, every second.
            item.setData(Qt.ItemDataRole.UserRole, source)
            self._show_state(item, source)
            self.source_list.addItem(item)
            if self._identity(source) == chosen:
                current = row
        if current < 0 and found:
            current = min(max(row_before, 0), len(found) - 1)
        self.source_list.setCurrentRow(current)
        self.source_list.blockSignals(False)
        self._show_page()
        self._sync()

    def _show_page(self):
        items = [self.source_list.item(row) for row in range(self.source_list.count())]
        text = title = ''
        action = self._action if self._message else None
        if self._message:
            text = self._message
        elif not items:
            title = '' if self._reading else 'No sources yet'
            text = 'Reading the sources…' if self._reading else self._read_error or 'Add one to get channels.'
            if self._orphans:
                title = 'No sources'
                text = ''
            elif self._read_error and not self._reading:
                title = ''
                action = ('&Try Again', 'Ask the server for its sources again', self._try_again)
        self.note_title.setText(title)
        self.note_title.setVisible(bool(title))
        self.note_text.setText(text)
        self.note_text.setVisible(bool(text))
        self.note_btn.setVisible(action is not None)
        if action is not None:
            self.note_btn.setText(action[0])
            explain(self.note_btn, action[1], action[0].replace('&', ''))
            self._note_action = action[2]
        listed = not title and not text
        self._note_page.setVisible(not listed)
        self._list_page.setVisible(listed)
        self.guide_row.setVisible(self._local)
        self.add_btn.setVisible(self._server is not None and not self._message)

    def _state(self, source):
        """``(color, words)`` for the line under a source's name."""
        if isinstance(source, TunerSource):
            color = BUSY_COLOR if source.scanning else NEWS_COLOR if source.new_devices else \
                OK_COLOR if source.channels and source.tuners else IDLE_COLOR
            return color, source.words()
        if isinstance(source, OtherSource):
            if not source.enabled:
                return IDLE_COLOR, f'{channel_count(source.channels)}. Turned off'
            return (OK_COLOR, channel_count(source.channels)) if source.channels else (IDLE_COLOR, 'No channels yet')
        job = self._job
        if job is None or not job.is_running() or not same_source(job.source, source):
            job = self._host.playlist_job(source)
        if job is not None:
            return BUSY_COLOR, _sentence(job.activity())
        if self._host.is_playlist_busy(source):
            return BUSY_COLOR, 'Updating…'
        state, words = account_state(vars(source), time.time())
        count = len(source.muxes)
        if state in ACCOUNT_COLORS:
            return ACCOUNT_COLORS[state], f'{channel_count(count)}. {_sentence(words)}' if count else _sentence(words)
        if not count:
            return IDLE_COLOR, 'No channels yet'
        every = source.update_every or self._host.playlist_updates()
        updates = next((words for value, _label, words in UPDATE_LABELS if value == every), '')
        return OK_COLOR, f'{channel_count(count)}, {updates}' if updates else channel_count(count)

    def _show_state(self, item, source):
        color, words = self._state(source)
        if item.data(STATUS_ROLE) == words and item.text() == source.name and item.data(DOT_ROLE) == color:
            return
        kind = source.signal if isinstance(source, TunerSource) else 'iptv'
        item.setText(source.name)
        item.setData(STATUS_ROLE, words)
        item.setData(DOT_ROLE, color)
        item.setData(KIND_ROLE, kind)
        type_words = source.kind if isinstance(source, (TunerSource, OtherSource)) else \
            IPTV_TYPES.get(source.source_type, 'IPTV')
        item.setData(TYPE_ROLE, type_words)
        item.setToolTip(KIND_WORDS[kind])
        spoken = ', '.join(dict.fromkeys(part for part in (source.name, KIND_WORDS[kind], type_words, words) if part))
        set_item_access(item, spoken)

    def _follow_busy(self):
        for row in range(self.source_list.count()):
            item = self.source_list.item(row)
            self._show_state(item, item.data(Qt.ItemDataRole.UserRole))
        self._sync()
        if any(source.scanning for source in self._read.tuners) \
                and time.monotonic() - self._read_at > SCAN_POLL_SECONDS and self.isVisible():
            self.read_server()

    def selected(self):
        item = self.source_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _selection_changed(self):
        self._say('')
        self._sync()

    def is_running(self):
        return (self._job is not None and self._job.is_running()) or self._stopping is not None

    def _sync(self):
        """The strip under the list, for the selected source."""
        source, running = self.selected(), self.is_running()
        self.detail.setVisible(source is not None)
        self.source_list.setEnabled(not running)
        self.add_btn.setEnabled(not running)
        if source is None:
            return
        tuner, other = isinstance(source, TunerSource), isinstance(source, OtherSource)
        for button in self._iptv_buttons:
            button.setVisible(not tuner and not other)
        for button in self._tuner_buttons:
            button.setVisible(tuner)
        self.streams_btn.setVisible(other and source.iptv)
        self.edit_btn.setVisible(not tuner)
        self.detail_title.setText(source.name)
        # A removal is not a check: the health of channels on their way out would read as one.
        removing = self._stopping is not None or (
            running and self._job is not None and self._job.action == PlaylistJob.REMOVE)
        self._show_detail('' if removing else self._detail_words(source))
        self.detail_text.setVisible(bool(self.detail_text.text()))
        self.remove_btn.setEnabled(not running)
        if tuner:
            self.scan_btn.setEnabled(not running and bool(source.tuners))
            place = {'aerial': 'transmitter or region', 'cable': 'region or provider', 'satellite': 'satellite'}[source.signal]
            explain(self.scan_btn, f'Find new channels, or switch to another {place}' if source.tuners
                    else 'Choose a tuner for this source first')
            return
        if other:
            # The server keeps the streams of a playlist as the playlist has them; others are the user's own.
            own = not source.address
            self.streams_btn.setText('C&hannels…' if own else 'Add C&hannels…')
            self.streams_btn.setMinimumWidth(self.streams_btn.sizeHint().width())
            explain(self.streams_btn, 'Change, add or remove its channels' if own
                    else 'Add more of its channels to your list', 'Channels' if own else 'Add channels')
            self.streams_btn.setEnabled(not running and (own or source.streams > source.channels))
            self.edit_btn.setEnabled(not running)
            explain(self.edit_btn, 'Change its name and settings')
            return
        busy = self._host.is_playlist_busy(source)
        has_server = self._server_of(source) is not None
        explain(self.edit_btn, 'Change its name, address, login or how often it updates')
        self.refresh_btn.setEnabled(not running and not busy and has_server)
        explain(self.refresh_btn, 'This source is being updated now' if busy else 'Get the latest channels from your provider')
        self.choose_btn.setEnabled(not running and not busy and has_server)
        self.edit_btn.setEnabled(not running and has_server)

    def _show_detail(self, words):
        """The text under the source's name, with "9 not working" as a link."""
        count = re.search(r'[\d,]+ not working', words)
        if count:
            before, after = html.escape(words[:count.start()]), html.escape(words[count.end():])
            words = f'{before}<a href="failed">{count[0]}</a>{after}'.replace('\n', '<br>')
        self.detail_text.setTextFormat(Qt.TextFormat.RichText if count else Qt.TextFormat.PlainText)
        # Written again only when it changed, or the link would lose the keyboard focus every second.
        if self.detail_text.text() != words:
            self.detail_text.setText(words)
        self.detail_text.setToolTip('See which channels do not work' if count else '')

    def _detail_words(self, source):
        if isinstance(source, TunerSource):
            if not source.tuners:
                return 'No tuner assigned to this source. Choose one with Tuners.'
            channels = channel_count(source.channels) if source.channels else 'No channels yet'
            if source.new_devices:
                kind = {'aerial': 'aerial', 'cable': 'cable', 'satellite': 'dish'}[source.signal]
                return f'{channels}. A new tuner can be used with this {kind}.'
            return channels
        if isinstance(source, OtherSource):
            text = 'This source was not added with TVHplayer.'
            if source.iptv and source.streams > source.channels:
                text += ' Some of its streams are not channels yet.'
            return text
        words = account_state(vars(source), time.time())[1]
        counts = health_counts(source)
        # Before any check there is nothing to say: "170 not checked yet" sounded like something to put right.
        checked = counts['working'] or counts['failed'] or counts['checking']
        lines = [f'Channel check: {health_text(source)}'] if checked else []
        if words:
            lines.append(f'Subscription: {words}')
        return '\n'.join(lines)

    def _say(self, text):
        self.status_label.setVisible(bool(text))
        announce_label(self.status_label, text)

    # The TV guide -------------------------------------------------------------

    def _guides_read(self, channels, guides):
        total, have = len(channels), len(guides)
        if not total:
            text = 'TV guide: no channels yet'
        elif total == have:
            text = 'TV guide: all channels have one'
        else:
            text = f'TV guide: {have:,} of {total:,} channels have one'
        self.guide_label.setText(text)

    def _guide_settings(self):
        GuideDialog(self._host, self.window(), server=self._server).exec()
        self._guides.start(self._server)

    # What can be done -----------------------------------------------------------

    def _add(self):
        dialog = AddSourceDialog(self._host, self.window(), server=self._server, fixed=True)
        dialog.exec()
        self._changed(dialog.message)
        dialog.deleteLater()

    def _changed(self, message=''):
        """Something was added, changed or removed: list the server's sources again."""
        self.reload()
        self._calls.drop()
        self._reading = False
        self.read_server()
        if message:
            self._say(message)
        if self.guide_row.isVisibleTo(self) and self._server is not None:
            self._guides.start(self._server)

    def _default_action(self):
        source = self.selected()
        button = self.tuners_btn if isinstance(source, TunerSource) else self.edit_btn
        if button.isVisibleTo(self) and button.isEnabled():
            button.click()

    def _show_health(self):
        source = self.selected()
        if source is not None and (source.health or source.health_totals):
            CheckResultsDialog(source, self.window()).exec()

    def _edit(self):
        source = self.selected()
        if isinstance(source, OtherSource):
            self._edit_other(source)
            return
        server = self._server_of(source) if source is not None else None
        if server is None:
            return
        editor = EditSourceDialog(self._host, source, self.window(), server=server)
        editor.exec()
        self.reload(self._saved_copy(editor.form.source, source))
        if not editor.saved_message:
            return
        self._say(editor.saved_message)
        self._edited_server = server.get('name', 'the server')
        job = editor.saved_job
        if job is not None and job.is_running():
            job.finished.connect(self._edit_sent)
            job.failed.connect(self._edit_waits)

    def _saved_copy(self, _edited, source):
        return next((item for item in self._sources() if item.network_uuid and item.network_uuid == source.network_uuid),
                    source)

    def _edit_sent(self, message, _skipped):
        self._say(message)

    def _edit_waits(self, _message):
        self._say(waits_for_server(self._edited_server))

    def _refresh(self):
        self._run()

    def _ask(self, title, text, informative=''):
        box = QMessageBox(QMessageBox.Icon.Question, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self.window())
        box.setInformativeText(informative)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _confirm_remove(self):
        source = self.selected()
        if source is None:
            return
        if isinstance(source, (TunerSource, OtherSource)):
            if self._ask('Remove Source', f'Remove {source.name} and its {channel_count(source.channels)}?'
                         if source.channels else f'Remove {source.name}?'):
                self._remove_network(source)
            return
        if self._server_of(source) is None:
            self._host.forget_playlist_source(source.to_dict())
            self.reload()
            self.busy_changed.emit()
            return
        busy = self._host.is_playlist_busy(source)
        if not self._ask('Remove Source', (
                f'{source.name} is being updated. Stop the update and remove its channels?' if busy
                else f'Remove the channels from {source.name}?')):
            return
        self.hint_label.hide()
        if not busy:
            self._run(remove=True)
            return
        job = self._host.stop_playlist_job(source)
        if job is None:
            self._say(BUSY)
            return
        self._stopping = job
        self._say('Stopping the update…')
        job.finished.connect(lambda *_args: self._stopped(source))
        job.failed.connect(lambda *_args: self._stopped(source))
        self._sync()
        self.busy_changed.emit()

    def _stopped(self, source):
        if self._stopping is None:
            return
        self._stopping = None
        # The stopped job saved the source's latest state; remove that one.
        current = find_source(
            self._host.playlist_sources(), source.location, source.server, source.source_type
        )
        self.reload()
        self.busy_changed.emit()
        if current is not None:
            self._run(remove=True, source=current)

    def _run(self, remove=False, source=None, choose=False):
        source = source or self.selected()
        server = self._server_of(source) if source is not None else None
        if server is None:
            return
        ask = (lambda plans, chosen: ask_to_choose(self.window(), plans, chosen, '&Save')) if choose else None
        job = self._job = PlaylistJob(self._host, source, server, choose=ask,
                                      action=PlaylistJob.REMOVE if remove else PlaylistJob.SYNC, parent=self)
        job.status.connect(self._say)
        job.progress.connect(self._progress)
        job.checking.connect(self.hint_label.show)
        job.finished.connect(lambda message, _skipped: self._finished(message))
        job.failed.connect(self._failed)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        job.start()
        self._sync()
        self.busy_changed.emit()

    def _progress(self, done, total):
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(done)

    def _over(self):
        self.progress_bar.hide()
        self.hint_label.hide()

    def _finished(self, message):
        self._over()
        self._host.playlist_imported(self._job.server)
        self._changed(message)
        self.busy_changed.emit()

    def _failed(self, message):
        self._over()
        self._say(message)
        self._sync()
        self.busy_changed.emit()

    # Aerials, cables and dishes -----------------------------------------------

    def _remove_network(self, source):
        server = self._server
        self._read.tuners = [item for item in self._read.tuners if item.uuid != source.uuid]
        self._read.others = [item for item in self._read.others if item.uuid != source.uuid]
        self.reload()
        self._say('Removing channels…')

        def removed(_result, error):
            if not error:
                self._host.playlist_imported(server)
            self._changed(f'Could not remove {source.name}: {error}' if error else f'Removed {source.name}.')

        # A read under way would bring it back.
        self._calls.drop()
        self._reading = True
        self._calls.start(server, lambda admin: remove_networks(admin, [source.uuid]), removed)

    # IPTV the server has by itself -------------------------------------------

    def _edit_other(self, source):
        dialog = EditOtherDialog(self._server, source, self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._changed(dialog.message)
            if dialog.channels:
                server, before = self._server, dialog.channels
                run_unwatched(server, lambda admin: drop_empty_channels(admin, before),
                              lambda _error: self._host.playlist_imported(server))
        dialog.deleteLater()

    def _show_streams(self):
        source = self.selected()
        if source.address:
            self._read_streams(source)
            return
        dialog = StreamsDialog(self._server, source, self.window())
        dialog.exec()
        if dialog.changed:
            self._host.playlist_imported(self._server)
            self._changed()
        dialog.deleteLater()

    def _read_streams(self, source):
        self._say('Reading the streams…')
        self.streams_btn.setEnabled(False)
        self._calls.start(self._server, lambda admin: unused_streams(admin, source.uuid),
                          lambda streams, error: self._choose_streams(source, streams, error))

    def _choose_streams(self, source, streams, error):
        self._say(f'Could not read the streams: {error}' if error else
                  '' if streams else 'None of the streams that are left worked when the server last tried them.')
        self._sync()
        if not streams:
            return
        plans = [ChannelPlan(stream.uuid, stream.name, '', groups=[stream.group] if stream.group else [])
                 for stream in streams]
        count = len(plans)
        dialog = ChooseChannelsDialog(
            plans, PlaylistSource(source.name, '', ''), self.window(), intro_text=(
                '1 stream works and is not a channel yet.' if count == 1
                else f'{count:,} streams work and are not channels yet.'))
        chosen = dialog.chosen_keys() if dialog.exec() == QDialog.DialogCode.Accepted else []
        dialog.deleteLater()
        if chosen:
            self._add_streams(source, chosen)

    def _add_streams(self, source, chosen):
        server = self._server

        def add(admin):
            map_services(admin, chosen)
            # The server makes them a few seconds later.
            deadline = time.monotonic() + ADD_WAIT_SECONDS
            while True:
                made, waiting = follow_new_channels(admin, source.uuid, chosen, set())
                if not waiting or time.monotonic() > deadline:
                    return made
                time.sleep(ADD_POLL_SECONDS)

        def added(made, error):
            if not error:
                self._host.playlist_imported(server)
            self._changed(f'Could not add the channels: {error}' if error else
                          f'Added {channel_count(made)} from {source.name}.')

        self._say(f'Adding {channel_count(len(chosen))}…')
        self.streams_btn.setEnabled(False)
        self._calls.start(server, add, added)

    def _scanned(self, dialog):
        dialog.exec()
        if dialog.view is not None and dialog.view.added:
            self._host.playlist_imported(self._server)
        self._changed(dialog.view.status.text() if dialog.view is not None and dialog.view.finished else '')
        dialog.deleteLater()

    def _scan(self):
        source = self.selected()
        tuners = [tuner for device in source.devices for tuner in device.tuners]
        dialog = ScanDialog(self._server, source, _firewall_advice(self._server, tuners), self.window())
        server = self._server

        def replaced():
            self._host.playlist_imported(server)
            if self._server is server and not self._closed:
                self._changed()

        dialog.replaced = replaced
        self._scanned(dialog)

    def _tuners(self):
        dialog = TunersDialog(self._host, self._server, self.selected(), self.window())
        dialog.exec()
        self._changed()
        dialog.deleteLater()

    def _details(self):
        dialog = DetailsDialog(self._server, self.selected(), self.window())
        dialog.exec()
        dialog.deleteLater()

    # Closing --------------------------------------------------------------------

    def can_close(self):
        """Whether the window may close now. A job that changes the server is told to stop first."""
        job = self._job
        if job is not None and job.is_checking():
            job.detach()
            self._host.keep_playlist_job(job)
            self._job = None
        elif job is not None and job.is_running():
            job.cancel()
            self._say('Stopping…')
            return False
        return True

    _closed = False

    def close_down(self):
        self._closed = True
        self._busy_timer.stop()
        self._calls.drop()
        self._guides.close()


def _footer(dialog, *, extra=None, primary=None, close='Cancel'):
    """The buttons of a small window: ``extra`` at the start, then the one that closes it, then the main one."""
    row = QHBoxLayout()
    if extra is not None:
        row.addWidget(extra)
    row.addStretch(1)
    button = QPushButton(close)
    button.clicked.connect(dialog.reject)
    row.addWidget(button)
    if primary is not None:
        primary.setProperty('primary', True)
        primary.setDefault(True)
        row.addWidget(primary)
    return row, button


class SourcesDialog(QDialog):
    """Manage Sources: where the channels of a server come from.

    It opens on ``server``, or the one in use. Only who has several servers
    is offered another. ``source`` is the one to select.
    """

    def __init__(self, host, parent=None, server=None, source=None):
        super().__init__(parent)
        self._host = host
        self._closed = False
        self.setModal(True)
        self.setMinimumSize(600, 460)
        self.resize(760, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(20, 16, 20, 12)
        inner.setSpacing(4)
        self.server_combo = QComboBox()
        self.server_combo.setMinimumWidth(200)
        describe(self.server_combo, 'Server')
        self.server_row = QWidget()
        row = QHBoxLayout(self.server_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(buddy_label('Ser&ver:', self.server_combo))
        row.addWidget(self.server_combo)
        self.panel = SourcesPanel(host)
        # Beside the button at the top of the list, so the two take one row.
        self.panel.top_row.insertWidget(0, self.server_row)
        inner.addWidget(self.panel, 1)
        layout.addWidget(page_area(body), 1)
        footer = QFrame()
        footer.setObjectName('dialogFooter')
        row = QHBoxLayout(footer)
        row.setContentsMargins(20, 12, 20, 12)
        row.addStretch(1)
        self.close_btn = QPushButton('&Close')
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        layout.addWidget(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

        self.servers = []
        self._fill(server if server is not None else host.current_server(),
                   orphans=source is not None and host.server_for_playlist(source) is None)
        if source is not None:
            self.panel.reload(source)
        self.server_combo.currentIndexChanged.connect(lambda _index: self._show())
        self.panel.busy_changed.connect(self._busy_changed)
        self._supervisor = getattr(host, 'builtin', None)
        if self._supervisor is not None:
            self._supervisor.status_changed.connect(self._builtin_changed)

    def _has_orphans(self):
        return any(self._host.server_for_playlist(source) is None for source in self._host.playlist_sources())

    def _fill(self, server, orphans=False):
        """Offer the servers, and those of removed ones that still have sources."""
        self.servers = list(self._host.import_targets())
        index = find_server(self.servers, server)
        if self._has_orphans():
            self.servers.append(None)
            if orphans or len(self.servers) == 1:
                index = len(self.servers) - 1
        self.server_combo.blockSignals(True)
        self.server_combo.clear()
        for entry in self.servers:
            self.server_combo.addItem(REMOVED_SERVERS if entry is None else entry.get('name') or 'Server')
        self.server_combo.setCurrentIndex((index or 0) if self.servers else -1)
        self.server_combo.blockSignals(False)
        self.server_row.setVisible(len(self.servers) > 1)
        self._show()

    def server(self):
        """The chosen server as it is now, or None for the removed ones and without any."""
        index = self.server_combo.currentIndex()
        chosen = self.servers[index] if 0 <= index < len(self.servers) else None
        if chosen is not None and chosen.get('builtin'):
            # It gets its address when it starts.
            return next((target for target in self._host.import_targets() if target.get('builtin')), chosen)
        return chosen

    def _show(self):
        server = self.server()
        name = (server.get('name') or 'Server') if server is not None else REMOVED_SERVERS
        title = f'Sources on {name}' if server is not None else 'Sources of Removed Servers' if self.servers else 'Sources'
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        if server is None:
            self.panel.show_server(None, orphans=bool(self.servers),
                                   message='' if self.servers else 'Add a server first, under File → Servers.')
            return
        supervisor = getattr(self._host, 'builtin', None)
        if not server.get('builtin') or supervisor is None or supervisor.is_running():
            self.panel.show_server(server)
        elif supervisor.status in ('starting', 'installing'):
            self.panel.show_server(server, message=f'{name} is starting…')
        else:
            self.panel.show_server(
                server, message=f'The sources appear here once {name} is running.',
                action=('&Start Server', 'Start the server that runs on this computer', self._start))

    def _start(self):
        server = self.server()
        if server is None:
            return

        def failed(message):
            if not self._closed and self.server() is not None and self.server().get('builtin'):
                self.panel.show_server(self.server(), message=message, action=(
                    '&Try Again', 'Start the server that runs on this computer', self._start))

        self.panel.show_server(server, message=f"{server.get('name') or 'The server'} is starting…")
        self._host.ensure_server_ready(server, lambda _server: None if self._closed else self._show(), failed)

    def _builtin_changed(self, _status):
        server = self.server()
        if server is not None and server.get('builtin') and self._supervisor.status != 'failed':
            # Later: the main window takes the new address on the same signal.
            QTimer.singleShot(0, lambda: None if self._closed else self._show())

    def _busy_changed(self):
        busy = self.panel.is_running()
        self.server_combo.setEnabled(not busy)
        if not busy and None in self.servers and not self._has_orphans():
            self._fill(self.server())

    def reject(self):
        if self.panel.can_close():
            super().reject()

    def done(self, result):
        self._closed = True
        self.panel.close_down()
        if self._supervisor is not None:
            try:
                self._supervisor.status_changed.disconnect(self._builtin_changed)
            except TypeError:
                pass
        super().done(result)


class _SourceWindow(QDialog):
    """A small window about one tuner source."""

    def __init__(self, server, source, title, parent=None):
        super().__init__(parent)
        self._server, self._source = server, source
        self._calls = Calls(self)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumSize(460, 360)
        self.resize(560, 520)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 20, 24, 16)
        self.layout_.setSpacing(14)

    def call(self, fn, slot):
        self._calls.start(self._server, fn, slot)

    def done(self, result):
        self._calls.drop()
        super().done(result)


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


class _WheelGuard(QObject):
    """Scrolls the form when the wheel turns over a field that is not in use, rather than changing it."""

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


class EditOtherDialog(_SourceWindow):
    """The settings of a source the server has by itself."""

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, f'Edit {source.name}', parent)
        self.resize(560, 620 if source.address else 460)
        self.message = ''
        # Those it had, when its playlist is another one now.
        self.channels = []
        self._before = None
        self.settings = {}
        self._wheel = _WheelGuard(self)
        self.fields = QWidget()
        form = self._form = QVBoxLayout(self.fields)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(8)
        self.name_input = QLineEdit(source.name)
        self.address_input = QLineEdit(source.address)
        self.address_input.setCursorPosition(0)
        self.reread_combo = QComboBox()
        self.streams_spin = QSpinBox()
        self.streams_spin.setRange(0, 999)
        self.streams_spin.setSpecialValueText('No limit')
        self.wait_spin = QSpinBox()
        self.wait_spin.setRange(0, 600)
        self.wait_spin.setSpecialValueText('As the server is set')
        self.wait_spin.setSuffix(' seconds')
        self.enabled_check = QCheckBox('&Use this source')
        form.addWidget(buddy_label('&Name:', self.name_input))
        form.addWidget(self.name_input)
        if source.address:
            form.addWidget(buddy_label('Web &address:', self.address_input))
            form.addWidget(self.address_input)
            form.addWidget(small('Channels that are not at a new address are removed.'))
            form.addWidget(buddy_label('&Read the playlist again:', self.reread_combo))
            form.addWidget(self.reread_combo)
        if source.iptv:
            form.addWidget(buddy_label('Streams at the same &time:', self.streams_spin))
            form.addWidget(self.streams_spin)
            form.addWidget(small('As many as your provider allows.'))
            form.addWidget(buddy_label('&Wait for a stream to start:', self.wait_spin))
            form.addWidget(self.wait_spin)
            form.addSpacing(4)
        form.addWidget(self.enabled_check)
        form.addWidget(small('When off, its channels stay in the list but do not play.'))
        self.more_btn = QToolButton()
        self.more_btn.setText('&More Options')
        self.more_btn.setCheckable(True)
        self.more_btn.setAutoRaise(True)
        self.more_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.more_btn.setArrowType(Qt.ArrowType.RightArrow)
        explain(self.more_btn, 'Settings you will rarely need', 'More options')
        form.addWidget(self.more_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.more = QWidget()
        self._more = QVBoxLayout(self.more)
        self._more.setContentsMargins(0, 0, 0, 0)
        self._more.setSpacing(8)
        self.more.hide()
        form.addWidget(self.more)
        form.addStretch(1)
        self.more_btn.toggled.connect(self._show_more)
        self.area = page_area(self.fields)
        self.layout_.addWidget(self.area, 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.layout_.addWidget(self.status)
        self.save_btn = QPushButton('&Save')
        self.save_btn.clicked.connect(self._save)
        self.layout_.addLayout(_footer(self, primary=self.save_btn)[0])
        self._set_busy('Reading the settings…')
        self.call(lambda admin: source_settings(admin, source.uuid), self._read)

    def _set_busy(self, text):
        self.fields.setEnabled(False)
        self.save_btn.setEnabled(False)
        announce_label(self.status, text)

    def _show_more(self, on):
        self.more_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.more.setVisible(on)

    def _read(self, settings, error):
        if error:
            announce_label(self.status, f'Could not read the settings: {error}')
            return
        values = settings.values
        self.streams_spin.setValue(_whole(values.get('max_streams')))
        self.wait_spin.setValue(_whole(values.get('max_timeout')))
        self.enabled_check.setChecked(bool(values.get('enabled', True)))
        self.reread_combo.clear()
        minutes = _whole(values.get('refetch_period'))
        choices = dict(REREAD_CHOICES)
        if minutes not in choices:
            choices[minutes] = 'Every minute' if minutes < 2 else f'Every {minutes:,} minutes'
        for value in sorted(choices):
            self.reread_combo.addItem(choices[value], value)
        self.reread_combo.setCurrentIndex(self.reread_combo.findData(minutes))
        for title, group in MORE_SETTINGS:
            group = [setting for setting in group if setting[0] in values
                     and (setting[2] != 'choice' or settings.choices.get(setting[0]))]
            if group:
                self._more.addSpacing(6)
                self._more.addWidget(_Section(title))
            for key, words, kind, zero in group:
                self.settings[key] = _Setting(self._more, words, kind, zero, values[key], settings.choices.get(key))
        self.more_btn.setVisible(bool(self.settings))
        self._wheel.guard(self.fields)
        self._before = self._values()
        self.fields.setEnabled(True)
        self.save_btn.setEnabled(True)
        announce_label(self.status, '')
        self.name_input.setFocus()

    def _values(self):
        """The fields by the server's names for them."""
        values = {'networkname': ' '.join(self.name_input.text().split()), 'enabled': self.enabled_check.isChecked()}
        if self._source.iptv:
            values.update(max_streams=self.streams_spin.value(), max_timeout=self.wait_spin.value())
        if self._source.address:
            values.update(url=self.address_input.text().strip(), refetch_period=self.reread_combo.currentData())
        values.update({key: setting.value() for key, setting in self.settings.items()})
        return values

    def _save(self):
        values = self._values()
        for field, key, problem in ((self.name_input, 'networkname', 'Give this source a name.'),
                                    (self.address_input, 'url', 'Enter the web address.')):
            if values.get(key) == '':
                announce_label(self.status, problem)
                field.setFocus()
                return
        # Only what was changed here: the rest may have been changed on the server meanwhile.
        changes = {key: value for key, value in values.items() if value != self._before[key]}
        if not changes:
            self.reject()
            return
        self._set_busy('Saving…')
        uuid = self._source.uuid
        self.message = 'Saved.' if 'url' not in changes else \
            'Saved. The server reads the new address by itself, which can take a while.'
        self.call(lambda admin: change_source(admin, uuid, changes), self._saved)

    def _saved(self, channels, error):
        if not error:
            self.channels = channels or []
            self.accept()
            return
        self.fields.setEnabled(True)
        self.save_btn.setEnabled(True)
        announce_label(self.status, f'Could not save: {error}')


class StreamDialog(QDialog):
    """The name, number and address of one stream."""

    def __init__(self, stream=None, parent=None):
        super().__init__(parent)
        title = 'Edit Channel' if stream is not None else 'Add Channel'
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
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
            if field is self.number_input and stream is not None and not stream.channel:
                # Only a channel has a number.
                label.hide()
                field.hide()
        self.status = QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch(1)
        self.save_btn = QPushButton('&Save' if stream is not None else '&Add')
        self.save_btn.clicked.connect(self._check)
        layout.addLayout(_footer(self, primary=self.save_btn)[0])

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
        self.accept()


class StreamsDialog(_SourceWindow):
    """The channels of an IPTV source entered by hand on the server: change, add and remove them."""

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, f'Channels of {source.name}', parent)
        # Whether the server's channels are other ones now.
        self.changed = False
        self.streams = []
        self._busy = False
        self.list = QListWidget()
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setIconSize(QSize(10, 10))
        describe(self.list, 'Channels', 'Press Enter to edit the selected channel.')
        self.layout_.addWidget(self.list, 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.layout_.addWidget(self.status)
        row = QHBoxLayout()
        self.add_btn = QPushButton('&Add…')
        self.edit_btn = QPushButton('&Edit…')
        self.make_btn = QPushButton('&Make Channel')
        self.remove_btn = QPushButton('&Remove')
        explain(self.add_btn, 'Add a channel by its web address')
        explain(self.edit_btn, 'Change its name, number or web address')
        explain(self.make_btn, 'Put it in your channel list', 'Make channel')
        explain(self.remove_btn, 'Remove this channel from the server')
        for button, slot in ((self.add_btn, self._add), (self.edit_btn, self._edit), (self.make_btn, self._make),
                             (self.remove_btn, self._remove)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked, slot=slot: slot())
            row.addWidget(button)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.layout_.addLayout(_footer(self, close='Close')[0])
        self.list.currentRowChanged.connect(lambda _row: self._sync())
        self.list.itemActivated.connect(lambda _item: self._edit())
        self._read()

    def _selected(self):
        row = self.list.currentRow()
        return self.streams[row] if 0 <= row < len(self.streams) else None

    def _sync(self):
        stream = self._selected()
        self.list.setEnabled(not self._busy)
        self.add_btn.setEnabled(not self._busy)
        self.edit_btn.setEnabled(not self._busy and stream is not None)
        self.remove_btn.setEnabled(not self._busy and stream is not None)
        self.make_btn.setVisible(stream is not None and not stream.channel)
        self.make_btn.setEnabled(not self._busy and stream is not None and stream.works is not False)

    @staticmethod
    def _words(stream):
        words = (f'Channel {stream.number}' if stream.number else 'Channel without a number') if stream.channel \
            else 'Not a channel yet'
        return f'{words}. Did not work when last tried' if stream.works is False else words

    def _read(self, message=''):
        uuid = self._source.uuid
        self._start(message or 'Reading the channels…', lambda admin: read_streams(admin, uuid),
                    lambda streams: self._show(streams, message))

    def _show(self, streams, message):
        chosen = self._selected()
        self.streams = streams
        self.list.clear()
        for stream in streams:
            color = '#da4453' if stream.works is False else OK_COLOR if stream.channel else IDLE_COLOR
            item = QListWidgetItem(QIcon(status_dot(color)), stream.name)
            item.setData(STATUS_ROLE, self._words(stream))
            set_item_access(item, f'{stream.name}, {self._words(stream)}')
            self.list.addItem(item)
        rows = [stream.uuid for stream in streams]
        if rows:
            self.list.setCurrentRow(rows.index(chosen.uuid) if chosen is not None and chosen.uuid in rows else 0)
        announce_label(self.status, message or ('' if streams else 'This source has no channels yet.'))

    def _start(self, text, fn, then, failed=None):
        """One thing at a time: ``fn(admin)`` off the UI thread, then ``then(result)``, or ``failed(words)``."""
        self._busy = True
        self._sync()
        announce_label(self.status, text)

        def done(result, error):
            self._busy = False
            words = f'That did not work: {error}' if error else ''
            if not error:
                then(result)
            elif failed is not None:
                failed(words)
            else:
                announce_label(self.status, words)
            self._sync()

        self.call(fn, done)

    def _change(self, text, fn, message):
        """A change on the server. ``message(result)`` says what came of it."""
        self.changed = True
        # Half of it may be done, so the list is read again after a failure too.
        self._start(text, fn, lambda result: self._read(message(result)), self._read)

    @staticmethod
    def _played(name, done):
        return lambda played: f'{done} {name}.' if played else (
            f'{done} {name}, but the server is still trying the address.' if played is None
            else f'{done} {name}, but the server could not play that address. Check it with Edit.')

    def _add(self):
        dialog = StreamDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            uuid, (name, number, address) = self._source.uuid, dialog.values()
            self._change('Adding the channel, and trying whether it plays…',
                         lambda admin: add_stream(admin, uuid, name, number, address), self._played(name, 'Added'))
        dialog.deleteLater()

    def _edit(self):
        stream = self._selected()
        if stream is None or self._busy:
            return
        dialog = StreamDialog(stream, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            uuid, values = self._source.uuid, dialog.values()
            if values != (stream.name, stream.number, stream.address):
                self._change('Saving…' if values[2] == stream.address else 'Saving, and trying whether it plays…',
                             lambda admin: save_stream(admin, uuid, stream, *values), self._played(values[0], 'Saved'))
        dialog.deleteLater()

    def _make(self):
        stream, uuid = self._selected(), self._source.uuid
        self._change('Making the channel…', lambda admin: make_channel(admin, uuid, stream),
                     lambda made: f'{stream.name} is a channel now.' if made
                     else f'The server could not make a channel of {stream.name}.')

    def _remove(self):
        stream = self._selected()
        if self._ask(f'Remove {stream.name} from the server?'):
            self._change('Removing…', lambda admin: remove_stream(admin, stream), lambda _result: f'Removed {stream.name}.')

    def _ask(self, text):
        return QMessageBox.question(
            self, 'Remove Channel', text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


class TunersDialog(_SourceWindow):
    """Which tuners receive a source. Its channels stay as they are."""

    def __init__(self, host, server, source, parent=None):
        super().__init__(server, source, 'Tuners', parent)
        self._host = host
        self._used = set()
        self.layout_.addWidget(heading(source.name))
        intro = QLabel('Choose tuners to use with this source.')
        intro.setWordWrap(True)
        self.layout_.addWidget(intro)
        frame, self._rows = card()
        self.rows = []
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(frame)
        inner.addStretch(1)
        self._frame = frame
        self.layout_.addWidget(page_area(body), 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.layout_.addWidget(self.status)
        self.look_btn = QPushButton('&Look Again')
        self.look_btn.setAutoDefault(False)
        self.save_btn = QPushButton('&Save')
        explain(self.look_btn, 'Search again, for example after you plugged in a tuner', 'Look again')
        self.look_btn.clicked.connect(lambda: self.read(look=True))
        self.save_btn.clicked.connect(self._save)
        row, self.cancel_btn = _footer(self, extra=self.look_btn, primary=self.save_btn)
        self.layout_.addLayout(row)
        self.read()

    def read(self, look=False):
        uuid, signal = self._source.uuid, self._source.signal
        self._set_busy('Looking for tuners…')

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

        self.call(read, self._found)

    def _set_busy(self, text):
        for button in (self.look_btn, self.save_btn):
            button.setEnabled(False)
        self._frame.setEnabled(False)
        announce_label(self.status, text)

    def _found(self, result, error):
        self.look_btn.setEnabled(True)
        self._frame.setEnabled(True)
        if error:
            announce_label(self.status, f'Could not look for tuners: {error}')
            return
        ticked = {row.device.uuid: row.check.isChecked() for row in self.rows}
        found, self._used, free = result
        known = set(self._host.known_tuner_devices(self._server))
        clear_layout(self._rows)
        self.rows = []
        for device in found:
            detail = device.detail(self._source.signal)
            if device.uuid in free and device.uuid not in known:
                detail = f'New. {detail}'
            row = DeviceRow(device, detail, ticked.get(device.uuid, device.uuid in self._used))
            self._rows.addWidget(row)
            self.rows.append(row)
        self.save_btn.setEnabled(bool(self.rows))
        announce_label(self.status, '' if self.rows else 'The server has no tuner for this.')

    def _save(self):
        on = [row.device for row in self.rows if row.check.isChecked() and row.device.uuid not in self._used]
        off = [row.device for row in self.rows if not row.check.isChecked() and row.device.uuid in self._used]
        self._host.remember_tuner_devices(self._server, [row.device.uuid for row in self.rows])
        if not on and not off:
            self.accept()
            return
        self._set_busy('Saving…')
        uuid, signal = self._source.uuid, self._source.signal
        self.call(lambda admin: set_devices(admin, uuid, signal, on, off), self._saved)

    def _saved(self, _result, error):
        if not error:
            self.accept()
            return
        self.look_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        self._frame.setEnabled(True)
        announce_label(self.status, f'Could not save the tuners: {error}')


class DetailsDialog(_SourceWindow):
    """What was received on each frequency."""

    def __init__(self, server, source, parent=None):
        super().__init__(server, source, 'Details', parent)
        self.layout_.addWidget(heading(source.name))
        self.intro = QLabel('What was received on each frequency in the last scan.')
        self.intro.setWordWrap(True)
        self.layout_.addWidget(self.intro)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Frequency', 'Received'])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setTabKeyNavigation(False)
        describe(self.table, 'Frequencies')
        self.layout_.addWidget(self.table, 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.layout_.addWidget(self.status)
        self.layout_.addLayout(_footer(self, close='Close')[0])
        announce_label(self.status, 'Reading…')
        self.call(lambda admin: scan_results(admin, source.uuid), self._show)

    def _show(self, results, error):
        announce_label(self.status, f'Could not read the frequencies: {error}' if error else
                       '' if results else 'Nothing has been scanned yet.')
        self.table.setRowCount(len(results or []))
        for row, texts in enumerate(results or []):
            for column, text in enumerate(texts):
                self.table.setItem(row, column, QTableWidgetItem(text))


class ScanDialog(_SourceWindow):
    """Scan an aerial, cable or dish: again for new channels, or for another place it is to receive instead."""

    OTHER = {
        'aerial': 'Switch to another transmitter or re&gion',
        'cable': 'Switch to another re&gion or provider',
        'satellite': 'Switch to another &satellite',
    }

    def __init__(self, server, source, advice='', parent=None):
        super().__init__(server, source, f'Scan {source.name}', parent)
        self.resize(600, 600)
        self.view = None
        self._advice = advice
        # What the server calls the place it receives now.
        self._current = ''
        # Called once the old channels are gone, also after this window has closed.
        self.replaced = None
        dish = source.signal == SATELLITE
        self.page = QWidget()
        page = QVBoxLayout(self.page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(14)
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
        self.scan_btn = QPushButton('&Scan')
        explain(self.scan_btn, 'This takes a few minutes, and you can keep watching meanwhile')
        row, self.close_btn = _footer(self, primary=self.scan_btn)
        self.layout_.addLayout(row)
        self.same_radio.setChecked(True)
        self.same_radio.toggled.connect(lambda _on: self._sync())
        self.picker.changed.connect(self._sync)
        self.scan_btn.clicked.connect(self._scan)
        announce_label(self.status, 'Reading the list of satellites…' if dish else 'Reading the list of places…')
        uuid = source.uuid
        canonical = sys.platform == 'win32' and bool(server.get('builtin'))

        def read(admin):
            kind = KIND_OF_CLASS[admin.node_classes([uuid])[uuid]]
            name = next((row.get('networkname') for row in admin.list_networks() if row.get('uuid') == uuid), '')
            return places(kind, scan_regions(admin, kind, canonical=canonical)), name

        self.call(read, self._places_read)

    def _places_read(self, result, error):
        found, self._current = result or ([], '')
        announce_label(self.status, f'Could not read the list: {error}' if error else '')
        self.picker.set_places(found)
        self._sync()

    def _sync(self):
        other = self.other_radio.isChecked()
        self.choice.setVisible(other)
        self.scan_btn.setEnabled(not other or self.picker.place() is not None)

    def _scan(self):
        place = self.picker.place() if self.other_radio.isChecked() else None
        if self.other_radio.isChecked() and place is None:
            return
        uuid = self._source.uuid
        self.area.hide()
        self.scan_btn.hide()
        self.view = ScanView(self._server)
        self.view.ended.connect(lambda _added: self.close_btn.setText('Close'))
        self.layout_.insertWidget(0, self.view, 1)
        if place is None or place.network == self._current:
            # The place it has already is only looked through again.
            self.view.start(network=uuid, advice=self._advice)
            return

        def make(admin):
            made = [copy_tuners(admin, uuid, place)]
            return Prepared(made, made)

        self.view.replaced = self.replaced
        self.view.start(make, advice=self._advice, replaces=uuid)

    def done(self, result):
        if self.view is not None:
            self.view.stop()
        super().done(result)
