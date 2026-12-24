"""Manage Sources: the sources of a server, and the page of each."""

from __future__ import annotations

import time

from PyQt6.QtCore import QItemSelectionModel, QPointF, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from .add_source import (
        ADD_WAIT_SECONDS, SOURCE_ICONS, AddSourceDialog, Calls, SourceIcon, _firewall_advice, _Section, _Title, card, clear_layout,
        page_area, run_unwatched,
    )
    from .core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from .core.playlist import ChannelPlan
    from .core.playlist_sync import (
        UPDATE_LABELS, PlaylistSource, account_state, choose_channels, find_server, find_source, same_source, server_key, unique_name,
    )
    from .core.tuner_setup import follow_new_channels, map_services
    from .core.tuner_sources import (
        OtherSource, ServerSources, TunerSource, change_source, drop_empty_channels, read_sources, remove_networks, unused_streams,
    )
    from .core.xmltv import is_local_server
    from .guide_dialogs import ChannelGuides, GuideDialog
    from .player_bar import file_icon
    from .playlist_dialogs import BUSY, CHECK_HINT, PlaylistJob, channel_count, save_edit, waits_for_server
    from .settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from .source_pages import (
        BUSY_COLOR, IDLE_COLOR, NEWS_COLOR, OK_COLOR, RECEIVER, ChooseStep, ConfirmBar, LastScanCard, OtherSettings, PlaylistParts,
        ScanStep, StreamsCard, TintedBar, TunersCard, WheelGuard, button_for, color_button,
    )
    from .two_line_list import STATUS_ROLE, on_enter, smaller_font, status_dot
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, prefers_high_contrast, set_item_access
    from add_source import (
        ADD_WAIT_SECONDS, SOURCE_ICONS, AddSourceDialog, Calls, SourceIcon, _firewall_advice, _Section, _Title, card, clear_layout,
        page_area, run_unwatched,
    )
    from core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from core.playlist import ChannelPlan
    from core.playlist_sync import (
        UPDATE_LABELS, PlaylistSource, account_state, choose_channels, find_server, find_source, same_source, server_key, unique_name,
    )
    from core.tuner_setup import follow_new_channels, map_services
    from core.tuner_sources import (
        OtherSource, ServerSources, TunerSource, change_source, drop_empty_channels, read_sources, remove_networks, unused_streams,
    )
    from core.xmltv import is_local_server
    from guide_dialogs import ChannelGuides, GuideDialog
    from player_bar import file_icon
    from playlist_dialogs import BUSY, CHECK_HINT, PlaylistJob, channel_count, save_edit, waits_for_server
    from settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from source_pages import (
        BUSY_COLOR, IDLE_COLOR, NEWS_COLOR, OK_COLOR, RECEIVER, ChooseStep, ConfirmBar, LastScanCard, OtherSettings, PlaylistParts,
        ScanStep, StreamsCard, TintedBar, TunersCard, WheelGuard, button_for, color_button,
    )
    from two_line_list import STATUS_ROLE, on_enter, smaller_font, status_dot

DOT_ROLE = STATUS_ROLE + 1
KIND_ROLE = STATUS_ROLE + 2
TYPE_ROLE = STATUS_ROLE + 3
IPTV_TYPES = {'m3u': 'Playlist', 'xc': 'Xtream Codes', 'stalker': 'Stalker portal'}
KIND_WORDS = {'aerial': 'Antenna', 'cable': 'Cable', 'satellite': 'Satellite', 'iptv': 'IPTV', 'playlist': 'IPTV'}
ACCOUNT_COLORS = {'ended': '#dc2626', 'blocked': '#dc2626', 'soon': NEWS_COLOR}
BUSY_POLL_MS = 1000
# How often a server that is scanning is asked how many channels it has now.
SCAN_POLL_SECONDS = 5
# How often to look whether the server has made the channels asked for.
ADD_POLL_SECONDS = 1
REMOVED_SERVERS = 'Removed servers'
# What a server call says when there is no answer.
UNREACHABLE = 'The server cannot be reached.'


def _sentence(words):
    return words[:1].upper() + words[1:]


class SourceDelegate(QStyledItemDelegate):
    """A source: its icon, its name over a smaller line, and at the end its type, a dot for its state and an arrow."""

    ICON, DOT, ARROW = 22, 10, 6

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
        painter.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        tip = rect.right()
        painter.drawPolyline([QPointF(tip - self.ARROW, middle - self.ARROW), QPointF(tip, middle),
                              QPointF(tip - self.ARROW, middle + self.ARROW)])
        rect.adjust(0, 0, -self.ARROW - 12, 0)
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


class _PageTitle(_Title):
    """The name of a source, cut short when there is no room for it. A click on it, or Enter, is to change it."""

    clicked = pyqtSignal()
    MARGIN = 6

    def __init__(self, text):
        super().__init__(text)
        self._can_rename = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_can_rename(self, on):
        if on == self._can_rename:
            return
        self._can_rename = on
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if on else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor if on else Qt.CursorShape.ArrowCursor)
        self.setAccessibleDescription('Press Enter to rename' if on else '')
        self.update()

    def sizeHint(self):
        size = super().sizeHint()
        # As tall as the field that takes its place, so nothing below moves.
        return QSize(size.width() + 2 * self.MARGIN, size.height() + 6)

    def minimumSizeHint(self):
        return QSize(60, self.sizeHint().height())

    def mouseReleaseEvent(self, event):
        if self._can_rename and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event):
        if self._can_rename and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        if self._can_rename and (self.underMouse() or self.hasFocus()):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(ink if self.hasFocus() else Qt.PenStyle.NoPen)
            fill = QColor(ink)
            fill.setAlpha(20)
            painter.setBrush(fill)
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
        painter.setPen(ink)
        painter.setFont(self.font())
        room = self.rect().adjusted(self.MARGIN, 0, -self.MARGIN, 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room.width())
        painter.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class _TitleEdit(QLineEdit):
    """The name while it is changed, in the place of the title. ``ended`` says whether to keep it."""

    ended = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.setMaxLength(100)
        describe(self, 'Name', 'Press Enter to keep it, or Escape to leave it as it was.')

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            # Here Escape means no, not to close the window.
            self.ended.emit(event.key() != Qt.Key.Key_Escape)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self.ended.emit(True)


class _BackButton(QToolButton):
    """Goes back to what its words name."""

    def __init__(self, slot):
        super().__init__()
        self.setAutoRaise(True)
        self.setArrowType(Qt.ArrowType.LeftArrow)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self.clicked.connect(lambda: slot())

    def set_place(self, name):
        self.setText(name.replace('&', '&&'))
        explain(self, f'Back to {name}' if len(name) < 60 else 'Go back', name)


class SourcesPanel(QWidget):
    """The sources of a server, and in their place the page of the one that was opened.

    ``host`` is the main window. ``show_server`` says whose sources to list.
    """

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
        # The source whose page is shown, its parts, and the step opened from it.
        self._opened = None
        self.parts = []
        self.tuners = self.last_scan = self.streams = self.settings = self.playlist = None
        self.step = None
        self._leave_step = lambda: None
        # The name being saved, shown until the server has it.
        self._new_name = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.stack = SlidingStack()
        layout.addWidget(self.stack)
        self._list_view = self._make_list()
        self._page_view = self._make_page()
        self._step_view = self._make_step()
        for view in (self._list_view, self._page_view, self._step_view):
            self.stack.addWidget(view)
        self._guides = ChannelGuides(self, host, self._guides_read, lambda _message: self._guides_read((), None))

        self.source_list.itemClicked.connect(lambda _item: self.open_source())
        self.source_list.itemActivated.connect(lambda _item: self.open_source())
        on_enter(self.source_list, self.open_source)
        # Updates started elsewhere (at startup, from Settings, or by an Add
        # Source window that was closed) end on their own; follow them.
        self._busy_timer = QTimer(self)
        self._busy_timer.timeout.connect(self._follow_busy)
        self._busy_timer.start(BUSY_POLL_MS)
        self.show_server(None)

    def _make_list(self):
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        row = self.top_row = QHBoxLayout()
        self.add_btn = button_for('+ Add S&ource…', 'Add channels from an antenna, cable, satellite or IPTV', self._add, 'Add source')
        self.add_btn.setProperty('primary', True)
        font = QFont(self.add_btn.font())
        font.setWeight(QFont.Weight.DemiBold)
        self.add_btn.setFont(font)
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
        self.note_text.setTextFormat(Qt.TextFormat.PlainText)
        self.note_text.setWordWrap(True)
        note.addWidget(self.note_title)
        note.addWidget(self.note_text)
        self.note_btn = QPushButton('')
        self.note_btn.setAutoDefault(False)
        self.note_btn.clicked.connect(lambda: self._note_action())
        self._note_action = lambda: None
        note.addSpacing(8)
        note.addWidget(self.note_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._note_page = QWidget()
        page = QVBoxLayout(self._note_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.note)
        page.addStretch(1)
        layout.addWidget(self._note_page, 1)

        self.source_list = QListWidget()
        self.source_list.setItemDelegate(SourceDelegate(getattr(self._host, 'icons_dir', ''), self.source_list))
        self.source_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.source_list.setMinimumHeight(120)
        describe(self.source_list, 'Sources', 'Where the channels of this server come from. Press Enter to open one.')
        layout.addWidget(self.source_list, 1)
        self.list_status = QLabel('')
        self.list_status.setWordWrap(True)
        self.list_status.hide()
        layout.addWidget(self.list_status)

        self.bottom = QWidget()
        row = QHBoxLayout(self.bottom)
        row.setContentsMargins(0, 0, 0, 0)
        self.languages_btn = button_for('A&udio/Subtitle settings', 'Set preferred language for audio/subtitle for all sources',
                                        self._languages)
        row.addWidget(self.languages_btn)
        row.addStretch(1)
        self.guide_btn = button_for('T&V Guide Settings…', 'See which channels have no TV guide, and choose one for them',
                                    self._guide_settings, 'TV guide settings')
        row.addWidget(self.guide_btn)
        layout.addWidget(self.bottom)
        return view

    def _make_page(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)
        self.back_btn = _BackButton(self.back)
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
        self.page_title.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.page_title.clicked.connect(self._start_rename)
        self.title_edit = _TitleEdit()
        self.title_edit.ended.connect(self._end_rename)
        self.title_edit.hide()
        self.type_label = QLabel('')
        self.type_label.setObjectName('rowDesc')
        line.addWidget(self.page_title)
        line.addWidget(self.title_edit, 1)
        line.addWidget(self.type_label)
        line.addStretch(1)
        words.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.dot_label = QLabel()
        self.state_label = QLabel('')
        self.state_label.setTextFormat(Qt.TextFormat.PlainText)
        self.state_label.setMinimumWidth(1)
        line.addWidget(self.dot_label)
        line.addWidget(self.state_label, 1)
        words.addLayout(line)
        head.addLayout(words, 1)
        self.refresh_btn = button_for('&Refresh', 'Get the latest channels from your provider', self._refresh)
        self.stop_btn = button_for('S&top', 'Stop the update', self._stop)
        self.scan_btn = button_for('Sc&an…', 'Find new channels, or switch to another transmitter or region', self._scan)
        for button in (self.refresh_btn, self.stop_btn, self.scan_btn):
            head.addWidget(button)
        layout.addLayout(head)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        describe(self.progress_bar, 'Progress')
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)
        self.hint_label = QLabel(CHECK_HINT)
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        layout.addWidget(self.hint_label)
        self.page_status = QLabel('')
        self.page_status.setWordWrap(True)
        self.page_status.hide()
        layout.addWidget(self.page_status)
        # What needs attention, with what can be done about it.
        self.notice = TintedBar(NEWS_COLOR)
        self.notice_btn = QPushButton('')
        self.notice_btn.setAutoDefault(False)
        self.notice_btn.clicked.connect(lambda: self._notice_action())
        self._notice_action = lambda: None
        self.notice.row.addWidget(self.notice_btn)
        self.notice.hide()
        layout.addWidget(self.notice)
        self.origin_label = QLabel('This source was not added with TVHplayer. You can change it here all the same.')
        self.origin_label.setObjectName('rowDesc')
        self.origin_label.setWordWrap(True)
        layout.addWidget(self.origin_label)
        self._body = QVBoxLayout()
        self._body.setSpacing(14)
        layout.addLayout(self._body)
        layout.addStretch(1)
        self.remove_btn = button_for('Re&move Source', 'Remove this source and all its channels', self._ask_remove)
        color_button(self.remove_btn)
        layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self._remove)
        layout.addWidget(self.confirm)
        self._wheel = WheelGuard(self)
        self.page_scroll = page_area(body)
        return self.page_scroll

    def _make_step(self):
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.step_back_btn = _BackButton(lambda: self._leave_step())
        layout.addWidget(self.step_back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._step_box = QVBoxLayout()
        layout.addLayout(self._step_box, 1)
        return view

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
        self.show_list()
        self._server, self._orphans, self._message, self._action = server, orphans, message, action
        self._calls.drop()
        self._read, self._reading, self._read_error = ServerSources(), False, ''
        self.source_list.clear()
        if server is not None and not message:
            self.read_server()
        self._local = server is not None and not message and is_local_server(server)
        if self._local:
            self._guides_read((), None)
            self._guides.start(server)
        self.reload()

    def read_server(self):
        """Read the tuners' sources from the server, off the UI thread."""
        if self._server is None or self._reading:
            return
        self._reading = True
        mine = [source.network_uuid for source in self._sources() if source.network_uuid]
        known = self._host.known_tuner_devices(self._server)
        places = self._host.source_places(self._server)
        self._calls.start(self._server, lambda admin: read_sources(admin, mine, known, places), self._server_read)

    def _try_again(self):
        self.read_server()
        self._show_note()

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
        """List the sources again, keeping the selected one and the page that is open."""
        if self._message:
            self._show_note()
            return
        chosen = self._identity(select if select is not None else self._opened or self.selected())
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
        there = current >= 0
        if not there and found:
            current = min(max(row_before, 0), len(found) - 1)
        # Where the arrow keys start; it is not marked, as clicking a row opens it.
        self.source_list.setCurrentRow(current, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.source_list.blockSignals(False)
        self._show_note()
        if self._opened is not None:
            if there:
                self._opened = self.selected()
                for part in self.parts:
                    part.show_source(self._opened)
            elif self.step is None:
                # A step still has something to say about a source that was replaced.
                self.show_list(keep_words=True)
        self._sync()

    def _show_note(self):
        listed = bool(self.source_list.count()) and not self._message
        title, text, action = '', self._message, self._action if self._message else None
        if not self._message and not listed:
            if self._orphans:
                title = 'No sources'
            elif self._reading:
                text = 'Reading the sources…'
            elif self._read_error:
                text = self._read_error
                if text == UNREACHABLE:
                    title = f"{self._server.get('name') or 'The server'} does not answer."
                    text = 'Check that it is on, and that its address is right.'
                action = ('&Try Again', 'Ask the server for its sources again', self._try_again)
            else:
                title, text = 'No sources yet', 'Add one to get channels.'
        for label, words in ((self.note_title, title), (self.note_text, text)):
            label.setText(words)
            label.setVisible(bool(words))
        self.note_btn.setVisible(action is not None)
        if action is not None:
            self.note_btn.setText(action[0])
            explain(self.note_btn, action[1], action[0].replace('&', ''))
            self._note_action = action[2]
        self._note_page.setVisible(not listed)
        self.source_list.setVisible(listed)
        self.bottom.setVisible(self._server is not None)
        self.guide_btn.setVisible(self._local)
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

    @staticmethod
    def _kind(source):
        """Which icon it has."""
        if isinstance(source, TunerSource):
            return source.signal
        # Streams entered by hand on the server come from no playlist.
        return 'iptv' if isinstance(source, OtherSource) and not source.address else 'playlist'

    @staticmethod
    def _type(source):
        return source.kind if isinstance(source, (TunerSource, OtherSource)) else IPTV_TYPES.get(source.source_type, 'IPTV')

    def _show_state(self, item, source):
        color, words = self._state(source)
        if item.data(STATUS_ROLE) == words and item.text() == source.name and item.data(DOT_ROLE) == color:
            return
        kind = self._kind(source)
        item.setText(source.name)
        item.setData(STATUS_ROLE, words)
        item.setData(DOT_ROLE, color)
        item.setData(KIND_ROLE, kind)
        type_words = self._type(source)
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

    def is_running(self):
        return (self._job is not None and self._job.is_running()) or self._stopping is not None or (
            self.playlist is not None and self.playlist.is_running())

    @property
    def status_label(self):
        return self.list_status if self._opened is None else self.page_status

    def _say(self, text):
        for label in (self.list_status, self.page_status):
            label.setVisible(bool(text))
            if label is self.status_label:
                announce_label(label, text)
            else:
                label.setText(text)

    # The page of a source ---------------------------------------------------------

    def open_source(self):
        """Show the page of the selected source."""
        source = self.selected()
        # With some desktops one click arrives as two signals.
        if source is None or self._opened is not None:
            return
        self._opened = source
        self._say('')
        tuner, other = isinstance(source, TunerSource), isinstance(source, OtherSource)
        kind = self._kind(source)
        clear_layout(self._icon_box)
        self._icon_box.addWidget(SourceIcon(getattr(self._host, 'icons_dir', ''), kind, KIND_WORDS[kind]), 0,
                                 Qt.AlignmentFlag.AlignCenter)
        self.origin_label.setVisible(other)
        if tuner:
            self.tuners = self._part(TunersCard(self._host, self._server, source))
            self.last_scan = self._part(LastScanCard(self._server, source))
        elif other:
            self._open_other(source)
        else:
            self.playlist = self._part(PlaylistParts(self._host, self._server_of(source), source))
            self.playlist.choose.connect(lambda: self._run(choose=True))
            self.playlist.update_chosen.connect(self._set_updates)
            self.playlist.edited.connect(self._edited)
            self.playlist.editing_changed.connect(self._editing_changed)
        self._wheel.guard(self.page_scroll)
        self._sync()
        self.page_scroll.verticalScrollBar().setValue(0)
        self.stack.slide_to(self._page_view)
        self.back_btn.setFocus()

    def _part(self, part, imported=False):
        """Add a part to the page. ``imported`` is for one that changes the channels of the server."""
        server = self._server

        def changed(message=''):
            if imported:
                self._host.playlist_imported(server)
            if not self._closed and self._server is server:
                self._changed(message)

        part.changed.connect(changed)
        part.said.connect(self._say)
        part.left = changed
        self.parts.append(part)
        self._body.addWidget(part)
        return part

    def _open_other(self, source):
        if source.iptv and source.address:
            # The server keeps the streams of a playlist as the playlist has them; others are the user's own.
            group = SettingsGroup()
            self.streams_btn = button_for('Add C&hannels…', 'Add more of its channels to your list', self._read_streams)
            self.streams_row = group.add_row(SettingRow('Channels', ' ', self.streams_btn))
            self._body.addWidget(group)
        elif source.iptv:
            self.streams = self._part(StreamsCard(self._server, source), imported=True)
        self.settings = self._part(OtherSettings(self._server, source))
        server = self._server

        def moved(before):
            run_unwatched(server, lambda admin: drop_empty_channels(admin, before),
                          lambda _error: self._host.playlist_imported(server))

        self.settings.moved = moved
        if self.streams is not None:
            self.streams.form_shown.connect(self._stream_form_shown)

    def _stream_form_shown(self, on):
        """The form of a channel has the page to itself, so its Save is not taken for that of the source."""
        self.settings.setVisible(not on)
        self.confirm.dismiss()
        self.remove_btn.setVisible(not on)

    def back(self):
        """Back to the list, unless something has to stop first."""
        if self.playlist is not None and self.playlist.is_running():
            self.playlist.editor.cancel()
            return
        self.show_list()
        self.source_list.setFocus()

    def show_list(self, keep_words=False):
        """Leave the page of a source. Changes under way go on."""
        if self._opened is not None:
            self.stack.hold()
            if self.tuners is not None and self.tuners.rows:
                # They were shown, so they are no longer news.
                self.tuners.seen()
                self._read.tuners = [
                    TunerSource(**{**vars(source), 'new_devices': []}) if source.uuid == self._opened.uuid else source
                    for source in self._read.tuners]
            self._close_step(leaving=True)
            for part in self.parts:
                part.close_down()
            clear_layout(self._body)
            self.parts = []
            self.tuners = self.last_scan = self.streams = self.settings = self.playlist = None
            self.confirm.dismiss()
            words = self.page_status.text()
            self._opened = None
            self._new_name = ''
            self._show_title_edit(False)
            for row in range(self.source_list.count()):
                item = self.source_list.item(row)
                source = next((source for source in self._read.tuners
                               if source.uuid == self._identity(item.data(Qt.ItemDataRole.UserRole))), None)
                if source is not None:
                    item.setData(Qt.ItemDataRole.UserRole, source)
                    self._show_state(item, source)
            self._say(words if keep_words else '')
        elif not keep_words:
            self._say('')
        self.stack.slide_to(self._list_view, back=True)

    def _current_job(self, source):
        """The job running for a source, started here or elsewhere."""
        if self._job is not None and self._job.is_running() and same_source(self._job.source, source):
            return self._job
        job = self._host.playlist_job(source)
        return job if job is not None and job.is_running() else None

    def _sync(self):
        """What can be done now, and the page of the source that is open."""
        source, running = self._opened, self.is_running()
        self.add_btn.setEnabled(not running)
        if source is None:
            return
        tuner, other = isinstance(source, TunerSource), isinstance(source, OtherSource)
        name = self._new_name or source.name
        self.page_title.setText(name)
        self.page_title.setAccessibleName(name)
        can_rename = self._can_rename(source)
        self.page_title.set_can_rename(can_rename)
        cut = self.page_title.fontMetrics().horizontalAdvance(name) > self.page_title.width()
        self.page_title.setToolTip('\n'.join(([name] if cut else []) + (['Click to rename'] if can_rename else [])))
        self.type_label.setText(self._type(source))
        self._show_progress()
        self.remove_btn.setEnabled(not running)
        self.scan_btn.setVisible(tuner)
        self._show_notice(source)
        if tuner or other:
            self.refresh_btn.hide()
            self.stop_btn.hide()
        if tuner:
            self.scan_btn.setEnabled(not running and bool(source.tuners))
            place = {'aerial': 'transmitter or region', 'cable': 'region or provider', 'satellite': 'satellite'}[source.signal]
            explain(self.scan_btn, f'Find new channels, or switch to another {place}' if source.tuners
                    else 'Choose a tuner for this source first')
        elif other:
            if source.iptv and source.address:
                self.streams_btn.setEnabled(not running and not self._adding and source.streams > source.channels)
                self.streams_row.description.setText(
                    f'{source.channels:,} of {source.streams:,} streams are channels' if source.streams else 'No channels yet')
        else:
            busy = self._host.is_playlist_busy(source)
            job = self._current_job(source)
            stoppable = job is not None and job.action in (PlaylistJob.SYNC, PlaylistJob.CHECK, PlaylistJob.SHOW)
            self.stop_btn.setVisible(stoppable)
            self.refresh_btn.setVisible(not stoppable)
            has_server = self._server_of(source) is not None
            self.refresh_btn.setEnabled(not running and not busy and has_server and self.playlist.editor is None)
            explain(self.refresh_btn, 'This source is being updated now' if busy else 'Get the latest channels from your provider')
            self.playlist.set_enabled(not running)
            self.playlist.choose_btn.setEnabled(self.playlist.choose_btn.isEnabled() and not busy and self.playlist.editor is None)

    def _show_progress(self):
        """How the source that is open is, and how far its job has got."""
        source = self._opened
        color, words = self._state(source)
        self.dot_label.setPixmap(status_dot(color))
        if self.state_label.text() != words:
            self.state_label.setText(words)
        job = None if isinstance(source, (TunerSource, OtherSource)) else self._current_job(source)
        self.progress_bar.setVisible(job is not None)
        if job is not None:
            self.progress_bar.setRange(0, max(job.total, 0))
            self.progress_bar.setValue(job.done)

    def _show_notice(self, source):
        title = text = button = tip = ''
        action, primary = None, False
        if isinstance(source, TunerSource):
            kind = RECEIVER[source.signal]
            if not source.tuners:
                title, text = 'No tuner assigned to this source', 'Its channels do not play until you choose one below.'
            elif source.new_devices:
                device = source.new_devices[0]
                count = len(device.of(source.signal))
                many = len(source.new_devices) > 1
                title = f'New tuners can be used with this {kind}' if many else f'A new tuner can be used with this {kind}'
                text = ('With them' if many else f"{device.name} has {'1 tuner' if count == 1 else f'{count} tuners'}. With it") \
                    + ' you can watch and record more channels at once.'
                button, tip, primary = '&Use Them' if many else '&Use It', 'Use it with this source', True
                found = source.new_devices
                action = lambda: self.tuners.use(found)  # noqa: E731
        elif not isinstance(source, OtherSource) and self.playlist.editor is None:
            state, words = account_state(vars(source), time.time())
            if state in ACCOUNT_COLORS:
                button, tip, action = '&Enter New Account', 'Change the address or login of this source', self.playlist.edit
                primary = state != 'soon'
            if state == 'soon':
                title = f"The subscription {words.replace('expires', 'ends')}"
                text = 'Renew it with your provider. If you get a new account, enter it here.'
            elif state == 'ended':
                title = f"The subscription {words.replace('expired', 'ended') if ' ' in words else 'has ended'}"
                text = 'Its channels stay in your list but do not play. Renew it, then refresh, or enter a new account.'
            elif state == 'blocked':
                title = 'The provider has blocked this account'
                text = 'Its channels stay in your list but do not play. Ask your provider, or enter a new account.'
        self.notice.say(title, text)
        self.notice.setVisible(bool(title))
        self.notice_btn.setVisible(action is not None)
        if action is not None:
            self._notice_action = action
            self.notice_btn.setText(button)
            explain(self.notice_btn, tip, button.replace('&', ''))
            if bool(self.notice_btn.property('primary')) != primary:
                self.notice_btn.setProperty('primary', primary)
                self.notice_btn.update()
            self.notice_btn.setEnabled(not self.is_running() and (
                isinstance(source, TunerSource) or self._server_of(source) is not None))

    # Its name ---------------------------------------------------------------------------

    def _can_rename(self, source):
        if self.is_running() or self._new_name:
            return False
        if isinstance(source, (TunerSource, OtherSource)):
            return True
        # The editor has a field for the name too.
        return self.playlist.editor is None and self._server_of(source) is not None

    def _show_title_edit(self, on):
        self.title_edit.setVisible(on)
        self.page_title.setVisible(not on)
        self.type_label.setVisible(not on)

    def _start_rename(self):
        source = self._opened
        self._say('')
        self.title_edit.setFont(self.page_title.font())
        self.title_edit.setFixedHeight(self.page_title.height())
        self.title_edit.setText(source.name)
        # Emptied, an antenna, cable or dish is called by its place.
        self.title_edit.setPlaceholderText(source.usual_name() if isinstance(source, TunerSource) else '')
        self._show_title_edit(True)
        self.title_edit.setFocus()
        self.title_edit.selectAll()

    def _end_rename(self, keep):
        if self.title_edit.isHidden():
            # Hiding it takes its focus, which ends it once more.
            return
        name = ' '.join(self.title_edit.text().split())
        focused = self.title_edit.hasFocus()
        self._show_title_edit(False)
        if focused:
            self.page_title.setFocus()
        if keep:
            self._rename(name)

    def _rename(self, name):
        source, server = self._opened, self._server
        if isinstance(source, TunerSource):
            usual = source.usual_name()
            if (name or usual) in ('', source.name):
                return
            stored = source.place if name in ('', usual) else name
            if stored != source.place and source.place:
                # Before the server has the name: from then on only this tells which place it is for.
                self._host.remember_source_place(server, source.uuid, source.place)
            self._rename_network(source, stored, name or usual)
        elif not name or name == source.name:
            return
        elif isinstance(source, OtherSource):
            self._rename_network(source, name, name)
        else:
            self._rename_playlist(source, name)

    def _rename_network(self, source, stored, shown):
        server = self._server
        self._new_name = shown
        self._sync()

        def renamed(error):
            # Seen through also when the page or the window was left meanwhile.
            if self._closed or self._server is not server:
                return
            here = self._opened is not None and self._identity(self._opened) == source.uuid
            if here:
                self._new_name = ''
            if error:
                self._sync()
                self._say(f'Could not rename {source.name}: {error}')
                return
            for item in [*self._read.tuners, *self._read.others]:
                if item.uuid == source.uuid:
                    item.name = shown
            self._changed()

        run_unwatched(server, lambda admin: change_source(admin, source.uuid, {'networkname': stored}), renamed)

    def _rename_playlist(self, source, name):
        server = self._server_of(source)
        sources = self._sources()
        existing = next((item for item in sources if same_source(item, source)), None)
        if server is None or existing is None:
            return
        others = [item for item in sources if item is not existing]
        if unique_name(others, name, server_key(server)) != name:
            self._say(f"Another playlist on {server.get('name', 'this server')} is already called {name}.")
            return
        renamed = PlaylistSource.from_dict(existing.to_dict())
        renamed.edit(name=name)
        message, job = save_edit(self._host, existing, renamed, server)
        self.reload()
        self._follow_edit(message, job, server)

    def _follow_edit(self, message, job, server):
        """Tell what comes of an edit that was kept: the server takes it a moment later, or once it can be reached."""
        self._say(message)
        self._edited_server = (server or {}).get('name', 'the server')
        if job is not None and job.is_running():
            job.finished.connect(self._edit_sent)
            job.failed.connect(self._edit_waits)

    # A step opened from the page -----------------------------------------------------

    def _show_step(self, step, leave):
        self.step, self._leave_step = step, leave
        self._step_box.addWidget(step)
        self.step_back_btn.set_place(self._opened.name)
        self.stack.slide_to(self._step_view)
        self.step_back_btn.setFocus()

    def _close_step(self, leaving=False):
        """Back to the page of the source, or with ``leaving`` on the way to the list."""
        if self.step is None:
            return
        self.stack.hold()
        self.step, self._leave_step = None, lambda: None
        clear_layout(self._step_box)
        if not leaving:
            self.stack.slide_to(self._page_view, back=True)
            self.back_btn.setFocus()

    # The languages and the TV guide -------------------------------------------------------------

    def _languages(self):
        dialog = LanguagesDialog(self._host, self._server, self.window())
        dialog.exec()
        dialog.deleteLater()

    def _guides_read(self, channels, guides):
        """How many channels have a guide, when pointing at the button. ``guides`` is None when that is not known."""
        total = len(channels)
        text = 'See which channels have no TV guide, and choose one for them' if guides is None else \
            'TV guide: no channels yet' if not total else \
            'TV guide: all channels have one' if total == len(guides) else \
            f'TV guide: {len(guides):,} of {total:,} channels have one'
        explain(self.guide_btn, text, 'TV guide settings')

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
        self._reading = self._adding = False
        self.read_server()
        if message:
            self._say(message)
        if self._local and self._server is not None:
            self._guides.start(self._server)

    def _set_updates(self, every):
        """When a playlist is read again. Only kept here, so it is taken at once."""
        server = self._server_of(self._opened)
        existing = next((item for item in self._sources() if same_source(item, self._opened)), None)
        if server is None or existing is None:
            return
        source = PlaylistSource.from_dict(existing.to_dict())
        source.edit(update_every=every)
        self._host.save_playlist_settings(existing, source, server)
        self.reload()

    def _edited(self):
        """The editor kept a change, perhaps with another address."""
        editor, source = self.playlist.editor, self._opened
        saved = editor.saved_source
        self._opened = next((item for item in self._sources() if same_source(item, saved)
                             or (item.network_uuid and item.network_uuid == source.network_uuid)), source)
        self.reload()
        self._follow_edit(editor.saved_message, editor.saved_job, self._server_of(self._opened))

    def _editing_changed(self):
        self._sync()
        self.busy_changed.emit()

    def _edit_sent(self, message, _skipped):
        self._say(message)

    def _edit_waits(self, _message):
        self._say(waits_for_server(self._edited_server))

    def _refresh(self):
        self._run()

    def _stop(self):
        job = self._current_job(self._opened)
        if job is None:
            return
        self._say('Stopping…')
        if job is self._job:
            job.cancel()
        else:
            self._host.stop_playlist_job(self._opened)

    def _ask_remove(self):
        source = self._opened
        if isinstance(source, (TunerSource, OtherSource)):
            count = source.channels
        elif self._server_of(source) is None:
            # Nothing is removed but its place in this list.
            self._remove()
            return
        elif self._host.is_playlist_busy(source):
            self.confirm.ask(f'{source.name} is being updated. Stop the update and remove its channels?')
            return
        else:
            count = len(source.muxes)
        where = f" from {self._server.get('name') or 'the server'}" if self._server is not None else ''
        self.confirm.ask(f'Remove {source.name} and its {channel_count(count)}{where}?' if count
                         else f'Remove {source.name}{where}?')

    def _remove(self):
        """Remove the source that is open, and go back to the list."""
        source = self._opened
        if self.is_running():
            return
        self.show_list()
        self.source_list.setFocus()
        if isinstance(source, (TunerSource, OtherSource)):
            self._remove_network(source)
            return
        if self._server_of(source) is None:
            self._host.forget_playlist_source(source.to_dict())
            self.reload()
            self.busy_changed.emit()
            return
        self.hint_label.hide()
        if not self._host.is_playlist_busy(source):
            self._run(remove=True, source=source)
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
        source = source or self._opened
        server = self._server_of(source) if source is not None else None
        if server is None or self.is_running():
            return
        self._say('')
        job = self._job = PlaylistJob(self._host, source, server, choose=self._choose if choose else None,
                                      action=PlaylistJob.REMOVE if remove else PlaylistJob.SYNC, parent=self)
        job.status.connect(self._say)
        job.progress.connect(lambda _done, _total: self._show_progress() if self._opened is not None else None)
        job.checking.connect(self.hint_label.show)
        job.finished.connect(lambda message, _skipped: self._finished(message))
        job.failed.connect(self._failed)
        job.start()
        self._follow_busy()
        self.busy_changed.emit()

    def _choose(self, plans, source):
        """The job has read the playlist: let the user select its channels, if they still wait for that."""
        if self._closed or self._opened is None or self.step is not None or not same_source(self._opened, source):
            return False
        job = self._job
        step = ChooseStep(plans, source)

        def answered(save):
            if save:
                choose_channels(source, plans, step.chooser.chosen_keys())
            self._close_step()
            job.answer_choice(save)

        step.answered.connect(answered)
        self._say('')
        self._show_step(step, lambda: answered(False))
        return PlaylistJob.LATER

    def _finished(self, message):
        self.hint_label.hide()
        self._host.playlist_imported(self._job.server)
        self._changed(message)
        self.busy_changed.emit()

    def _failed(self, message):
        self.hint_label.hide()
        self._close_step()
        self._follow_busy()
        self._say(message)
        self.busy_changed.emit()

    # Antennas, cables and dishes -----------------------------------------------

    def _remove_network(self, source):
        server = self._server
        self._read.tuners = [item for item in self._read.tuners if item.uuid != source.uuid]
        self._read.others = [item for item in self._read.others if item.uuid != source.uuid]
        self.reload()
        self._say('Removing channels…')

        def removed(error):
            # Seen through also when the window was closed meanwhile.
            if not error:
                self._host.playlist_imported(server)
            if not self._closed and self._server is server:
                self._changed(f'Could not remove {source.name}: {error}' if error else f'Removed {source.name}.')

        # A read under way would bring it back.
        self._calls.drop()
        self._reading = True
        run_unwatched(server, lambda admin: remove_networks(admin, [source.uuid]), removed)

    def _scan(self):
        source, server = self._opened, self._server
        tuners = [tuner for device in source.devices for tuner in device.tuners]
        step = ScanStep(server, source, _firewall_advice(server, tuners))

        def replaced():
            self._host.playlist_imported(server)
            if not self._closed and self._server is server:
                self._changed()

        def leave():
            words, added = step.words(), step.added
            step.close_down()
            self._close_step()
            if added:
                self._host.playlist_imported(server)
            if self.last_scan is not None:
                self.last_scan.read()
            self._changed(words)

        step.replaced = replaced
        step.ended.connect(leave)
        self._show_step(step, leave)

    # IPTV the server has by itself -------------------------------------------

    # The streams of such a source are being read or made channels.
    _adding = False

    def _read_streams(self):
        source, server = self._opened, self._server
        self._say('Reading the streams…')
        self._adding = True
        self._sync()
        self._calls.start(server, lambda admin: unused_streams(admin, source.uuid),
                          lambda streams, error: self._choose_streams(source, streams, error))

    def _choose_streams(self, source, streams, error):
        self._adding = False
        self._sync()
        if self._opened is None or self._opened.uuid != source.uuid:
            return
        self._say(f'Could not read the streams: {error}' if error else
                  '' if streams else 'None of the streams that are left worked when the server last tried them.')
        if not streams:
            return
        plans = [ChannelPlan(stream.uuid, stream.name, '', groups=[stream.group] if stream.group else [])
                 for stream in streams]
        count = len(plans)
        step = ChooseStep(plans, PlaylistSource(source.name, '', ''), (
            '1 stream works and is not a channel yet.' if count == 1
            else f'{count:,} streams work and are not channels yet.'))

        def answered(save):
            chosen = step.chooser.chosen_keys() if save else []
            self._close_step()
            if chosen:
                self._add_streams(source, chosen)

        step.answered.connect(answered)
        self._show_step(step, lambda: answered(False))

    def _add_streams(self, source, chosen):
        server, made = self._server, []

        def add(admin):
            map_services(admin, chosen)
            # The server makes them a few seconds later.
            deadline = time.monotonic() + ADD_WAIT_SECONDS
            while True:
                count, waiting = follow_new_channels(admin, source.uuid, chosen, set())
                if not waiting or time.monotonic() > deadline:
                    made.append(count)
                    return
                time.sleep(ADD_POLL_SECONDS)

        def added(error):
            if not error:
                self._host.playlist_imported(server)
            if not self._closed and self._server is server:
                self._changed(f'Could not add the channels: {error}' if error else
                              f'Added {channel_count(made[0])} from {source.name}.')

        self._say(f'Adding {channel_count(len(chosen))}…')
        self._adding = True
        self._sync()
        run_unwatched(server, add, added)

    # Closing --------------------------------------------------------------------

    def can_close(self):
        """Whether the window may close now. A job that changes the server is told to stop first."""
        if self.playlist is not None and self.playlist.is_running():
            self.playlist.editor.cancel()
            return False
        job = self._job
        if job is not None and job.is_checking():
            job.detach()
            self._host.keep_playlist_job(job)
            self._job = None
        elif job is not None and job.is_running():
            # One that waits for the user to select channels ends right here.
            job.cancel()
            if job.is_running():
                self._say('Stopping…')
                return False
        return True

    _closed = False

    def close_down(self):
        self._closed = True
        self._busy_timer.stop()
        self._calls.drop()
        self._guides.close()
        if self.step is not None and hasattr(self.step, 'close_down'):
            self.step.close_down()
            if self.step.added:
                self._host.playlist_imported(self._server)
        if self.tuners is not None:
            self.tuners.seen()
        for part in self.parts:
            part.close_down()


class LanguagesDialog(QDialog):
    """The languages of sound and subtitles for the channels of one server. Taken at once."""

    def __init__(self, host, server, parent=None):
        super().__init__(parent)
        title = f"Audio/Subtitle settings for {server.get('name') or 'the server'}"
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(16)
        self._host, self._server = host, server
        self.same_check = QCheckBox('&Use the languages from Settings')
        explain(self.same_check, 'Clear it to choose other ones for this server', 'Use the languages from Settings')
        layout.addWidget(self.same_check)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.audio_combo, self.subtitles_combo = QComboBox(), QComboBox()
        self._combos = {'audio_language': self.audio_combo, 'subtitle_language': self.subtitles_combo}
        for key, label, extra in (('audio_language', '&Audio:', []), ('subtitle_language', '&Subtitles:', [(SUBTITLES_OFF, 'Off')])):
            combo = self._combos[key]
            for code, name in [(LANGUAGE_AUTO, 'Automatic'), *extra, *language_choices()]:
                combo.addItem(name, code)
            self._show(key, server.get(key))
            describe(combo, description="For this server's channels, from the next one you start.")
            combo.currentIndexChanged.connect(lambda _index, key=key: self._keep(key))
            form.addRow(buddy_label(label, combo), combo)
        self.same_check.setChecked(all(server.get(key) is None for key in self._combos))
        self._sync()
        self.same_check.toggled.connect(self._same_changed)
        layout.addLayout(form)
        layout.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton('&Close')
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        layout.addLayout(row)

    def _show(self, key, value):
        """The language in use: the server's own, or without one that of Settings."""
        combo = self._combos[key]
        combo.blockSignals(True)
        combo.setCurrentIndex(max(combo.findData(self._host.config.get(key) if value is None else value), 0))
        combo.blockSignals(False)

    def _keep(self, key):
        self._host.set_server_language(self._server, key, self._combos[key].currentData())

    def _same_changed(self, same):
        for key in self._combos:
            if same:
                self._show(key, None)
                self._host.set_server_language(self._server, key, None)
            else:
                # Those shown are the server's own from now on, also when Settings changes.
                self._keep(key)
        self._sync()

    def _sync(self):
        for combo in self._combos.values():
            combo.setEnabled(not self.same_check.isChecked())


# The place of a server for playlists that have none.
DIRECT = {'name': 'Played directly', 'url': 'direct', 'direct': True}


def _direct_panel_class():
    # It is built from the parts of this module.
    try:
        from .direct_sources_panel import DirectSourcesPanel
    except ImportError:
        from direct_sources_panel import DirectSourcesPanel
    return DirectSourcesPanel


class SourcesDialog(QDialog):
    """Manage Sources: where the channels of a server come from.

    It opens on ``server``, or the one in use. Only who has several servers
    is offered another. ``source`` is the one to open.
    """

    def __init__(self, host, parent=None, server=None, source=None):
        super().__init__(parent)
        self._host = host
        self._closed = False
        self.setModal(True)
        self.setMinimumSize(640, 460)
        self.resize(760, 700)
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
        # Playlists that belong to no server. Made when first shown.
        self.direct_panel = None
        self._panels = QStackedWidget()
        self._panels.addWidget(self.panel)
        # Beside the button at the top of the list, so the two take one row.
        self.panel.top_row.insertWidget(0, self.server_row)
        inner.addWidget(self._panels, 1)
        self._area = page_area(body)
        layout.addWidget(self._area, 1)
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
            # Enter opens the source, and presses no button.
            button.setAutoDefault(False)

        self.servers = []
        direct = getattr(host, '_direct_source', lambda: None)() if server is None and source is None else None
        self._fill(DIRECT if direct is not None else server if server is not None else host.current_server(),
                   orphans=source is not None and host.server_for_playlist(source) is None)
        if source is not None:
            self.panel.reload(source)
            self.panel.open_source()
        self.server_combo.currentIndexChanged.connect(lambda _index: self._show())
        self.panel.busy_changed.connect(self._busy_changed)
        self._supervisor = getattr(host, 'builtin', None)
        if self._supervisor is not None:
            self._supervisor.status_changed.connect(self._builtin_changed)

    def _fit_width(self):
        """Never so narrow that the buttons at the end are cut off, whatever the font. The page scrolls only down."""
        needed = self._area.widget().minimumSizeHint().width() + self._area.verticalScrollBar().sizeHint().width()
        self.setMinimumWidth(max(640, needed))

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_width()

    def _has_orphans(self):
        return any(self._host.server_for_playlist(source) is None for source in self._host.playlist_sources())

    def _fill(self, server, orphans=False):
        """Offer the servers, and those of removed ones that still have sources."""
        self.servers = list(self._host.import_targets())
        if hasattr(self._host, 'direct_sources') and (self._host.direct_sources() or not self.servers):
            self.servers.insert(0, DIRECT)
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
        self._show_server()
        self._fit_width()

    def _show_server(self):
        server = self.server()
        direct = bool(server) and bool(server.get('direct'))
        self._use_panel(direct)
        if direct:
            self.setWindowTitle('Sources Played Directly')
            self.setAccessibleName('Sources Played Directly')
            return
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

    def _use_panel(self, direct):
        if direct and self.direct_panel is None:
            self.direct_panel = _direct_panel_class()(self._host, self.reject)
            self._panels.addWidget(self.direct_panel)
        panel = self.direct_panel if direct else self.panel
        if self._panels.currentWidget() is not panel:
            panel.top_row.insertWidget(0, self.server_row)
            self._panels.setCurrentWidget(panel)
        if direct:
            panel.start()
        elif self.direct_panel is not None:
            self.direct_panel.stop()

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
        if self.direct_panel is not None:
            self.direct_panel.stop()
        self.panel.close_down()
        if self._supervisor is not None:
            try:
                self._supervisor.status_changed.disconnect(self._builtin_changed)
            except TypeError:
                pass
        super().done(result)
