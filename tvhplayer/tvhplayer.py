from datetime import datetime, timedelta
import os
import shutil
import sys
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QSplitter, QFrame,
    QListWidget, QDialog, QFormLayout, QLineEdit,
    QDialogButtonBox, QMessageBox, QApplication,
    QPushButton, QLabel, QSlider, QStatusBar, QSpinBox, QFileDialog,
    QMenu, QMenuBar, QListWidgetItem, QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget, QTextEdit, QPlainTextEdit, QSizePolicy, QToolButton,
    QAbstractItemView, QStyledItemDelegate, QStyle, QStyleOptionViewItem, QCheckBox, QStackedWidget, QProgressBar, QButtonGroup, QRadioButton,
    QInputDialog, QSpacerItem,
)
from PyQt6.QtCore import QThread, Qt, QObject, pyqtSignal, QSize, QStandardPaths, QTimer, QEvent, QPoint, QPointF, QRect, QRectF, QUrl
from PyQt6.QtGui import (
    QIcon, QStandardItemModel, QAction, QActionGroup, QShortcut, QPainter, QPen, QColor, QPixmap, QDesktopServices,
    QFont, QFontDatabase, QFontMetrics, QKeySequence, QPalette, QValidator, QTextCursor,
)
import html
import ipaddress
import json
import re
try:
    from .portal_paths import document_host_path
    from .core.recording_folder import validate_recording_folder, recording_folder_display, recording_folder_error
except ImportError:
    from portal_paths import document_host_path
    from core.recording_folder import validate_recording_folder, recording_folder_display, recording_folder_error
# Replace this line:
#from . import resources_rc

# With this more flexible import approach:
try:
    from . import resources_rc  # noqa: F401  # package import; registers Qt icons
except ImportError:
    import resources_rc  # noqa: F401  # source-tree fallback; registers Qt icons
try:
    from .core.backend import create_backend
    from .core.source_session import (
        Capability, CatalogSnapshot, DirectSession, ServerSession, direct_info, server_info,
    )
    from .catalog_view import FAVORITES, RECENTS, ROW_ALL, ROW_FAVORITES, CatalogGroups
    from .direct_features import DirectFeatures
    from .direct_recordings import busy_message
    from .server_guide import ServerGuide
    from .mini_player import MiniPlayer
    from .player_toolbar import NoticeButton, PlayerToolbar, menu_button
    from .sidebar import GroupList, VIEW_CHANNELS, VIEW_GUIDE, VIEW_RECORDINGS, ViewRail
    from .core.filled_guide import is_filled, record_programme
    from .core.builtin_server import (
        apply_builtin_endpoint,
        builtin_config_dir,
        ensure_builtin_server,
        find_builtin_server,
        find_bundled_binary,
        builtin_requests_ready,
        is_builtin_server,
        platform_supports_builtin,
        quit_confirmation,
        recording_titles,
        upcoming_recordings,
    )
    from .core.config import DEFAULT_THEME, ConfigStore, default_cache_dir
    from .core.chromecast import CastManager
    from .core.cast_profiles import AUTO_PROFILE
    from .core.guide_feeds import GuideCache, GuideSource
    from .core.guide_match import Choice
    from .core.guide_update import GuideSearch
    from .core.xmltv import is_local_server
    from .core.logs import SERVER_LOG, configure_logging, log_dir
    from .core.dvr import instant_recording_title
    from .core.dns_errors import dns_problem, report_server_line, server_dns_failure, server_problem
    from .core.errors import TvhAuthError, TvhConnectionError, TvhError
    from .core.server_log import ServerLogFeed
    from .core.models import PROTOCOL_HTTP, PROTOCOL_HTSP, Channel, DvrEntryUpdate, recordings_to_stop
    from .core.urls import http_base_url, append_profile, insert_basic_auth
    from .core.recorder import DEFAULT_FORMAT, STALL_LIMIT, LocalRecorder, free_path, parse_ffmpeg_options
    from .core import convert
    from .core import frozen_libs
    from .core.engine import mpv_missing
    from .core.mpv_player import MpvPlayer
    from .core.player import DEINTERLACE_AUTO, DEINTERLACE_OFF, DEINTERLACE_ON, NO_TRACK, Timeshift
    from .core.playlist import read_account
    from .core.playlist_sync import (
        PlaylistSource, failed_channels, find_server, retest_entry, same_source, saved_source_key, server_key, source_key,
        account_is_due, account_state, update_is_due,
        valid_state_id,
    )
    from .core.playback_status import (
        SIGNAL_FAIR, SIGNAL_GOOD, STARTING, find_subscription, find_tuner, receiving, scrambled_notice, signal_report,
        starting_caption, stream_path, stream_reason,
    )
    from .background import BackgroundMode
    from .builtin_supervisor import BuiltinSupervisor
    from .core.builtin_runtime import create_supervisor, windows_backend_enabled
    from . import cursor_debug
    from . import spinner_debug
    from . import window_frame
    from .file_manager import show_in_file_manager
    from .ui_theme import (
        THEME_TVHPLAYER, ThemeStyle, apply as apply_theme, color as theme_color, is_organic, normalize_accent,
        polish_main_window, set_accent, set_color_scheme, set_window_color, style_key,
    )
    from .player_bar import (
        DOT_SVG,
        MENU_DOT_SVG,
        PILL_DARK,
        PILL_DARK_HOVER,
        RECORD_RED,
        FloatingBar,
        IconToolButton,
        PlayerBar,
        RecordingBadge,
        file_icon,
        svg_icon,
    )
    from .add_source import LOGO_BLUE, SOURCE_ICONS, AddSourceDialog, _Section as section_title, card as source_card, page_area
    from .playlist_dialogs import PlaylistJob, channel_count
    from .direct_source_page import DirectSourcePage
    from .source_form import reveal_button
    from .source_pages import BAD_COLOR, ConfirmBar, TintedBar, button_for, danger_button
    from .settings_widgets import SettingRow, SettingsGroup, SlidingStack, ToggleSwitch
    from .sources_panel import (
        DOT_ROLE, IPTV_TYPES, KIND_ROLE, REMOVED_SERVERS, TYPE_ROLE, LanguagesDialog, NetworksView, SourceHeader, TvSourceDelegate, _BackButton,
    )
    from .guide_dialogs import ChooseGuideDialog, GuideJob
    from .about_dialog import AboutDialog
    from .media_info import MediaInfoDialog
    from .settings_dialog import SettingsDialog
    from .two_line_list import STATUS_ROLE as SERVER_STATUS_ROLE, on_enter, smaller_font, status_dot
    from .sleep_inhibit import SleepInhibitor
    from .core.sleep_guard import SCHEDULED_REASON, awake_reason, server_on_this_computer
    from .core.storage import free_bytes, low_space_message
    from .core.updates import UpdateCheckError, check_due, fetch_latest, installed_by_flatpak, is_newer
    from .core.channel_edit import ChannelEditor, check_number, favourites_tag, is_favourite, number_text
    from .core.stream_quality import StreamWatch, parse_stats, server_quality
    from .core.recents import remember as remember_recent
    from .core.tvh_admin import TvhAdmin
    from .core.conflicts import conflict_key, find_conflicts, read_tuner_use
    from .core.picons import STYLE_DARK, STYLE_LIGHT, PiconIndex, default_picon_dir, download_pack
    from .guide_view import GuidePane
    from .core.channel_info import (
        DENSITIES,
        channel_icon_reference,
        channel_key,
        channel_kinds,
        channel_list_options,
        channels_in_tag,
        recording_channel_keys,
        tag_channel_counts,
    )
    from .channel_view import (
        COL_NAME,
        COL_NEXT,
        COL_NOW,
        COL_NUMBER,
        COL_STATUS,
        COL_TYPE,
        COLUMN_INDEX,
        COLUMN_KEYS,
        COLUMN_MENU,
        ChannelDelegate,
        ChannelTableModel,
        ChannelTableView,
        LogoLoader,
        padded_pixmap,
    )
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from core.backend import create_backend
    from core.source_session import (
        Capability, CatalogSnapshot, DirectSession, ServerSession, direct_info, server_info,
    )
    from catalog_view import FAVORITES, RECENTS, ROW_ALL, ROW_FAVORITES, CatalogGroups
    from direct_features import DirectFeatures
    from direct_recordings import busy_message
    from server_guide import ServerGuide
    from mini_player import MiniPlayer
    from player_toolbar import NoticeButton, PlayerToolbar, menu_button
    from sidebar import GroupList, VIEW_CHANNELS, VIEW_GUIDE, VIEW_RECORDINGS, ViewRail
    from core.filled_guide import is_filled, record_programme
    from core.builtin_server import (
        apply_builtin_endpoint,
        builtin_config_dir,
        ensure_builtin_server,
        find_builtin_server,
        find_bundled_binary,
        builtin_requests_ready,
        is_builtin_server,
        platform_supports_builtin,
        quit_confirmation,
        recording_titles,
        upcoming_recordings,
    )
    from core.config import DEFAULT_THEME, ConfigStore, default_cache_dir
    from core.chromecast import CastManager
    from core.cast_profiles import AUTO_PROFILE
    from core.guide_feeds import GuideCache, GuideSource
    from core.guide_match import Choice
    from core.guide_update import GuideSearch
    from core.xmltv import is_local_server
    from core.logs import SERVER_LOG, configure_logging, log_dir
    from core.dvr import instant_recording_title
    from core.dns_errors import dns_problem, report_server_line, server_dns_failure, server_problem
    from core.errors import TvhAuthError, TvhConnectionError, TvhError
    from core.server_log import ServerLogFeed
    from core.models import PROTOCOL_HTTP, PROTOCOL_HTSP, Channel, DvrEntryUpdate, recordings_to_stop
    from core.urls import http_base_url, append_profile, insert_basic_auth
    from core.recorder import DEFAULT_FORMAT, STALL_LIMIT, LocalRecorder, free_path, parse_ffmpeg_options
    from core import convert
    from core import frozen_libs
    from core.engine import mpv_missing
    from core.mpv_player import MpvPlayer
    from core.player import DEINTERLACE_AUTO, DEINTERLACE_OFF, DEINTERLACE_ON, NO_TRACK, Timeshift
    from core.playlist import read_account
    from core.playlist_sync import (
        PlaylistSource, failed_channels, find_server, retest_entry, same_source, saved_source_key, server_key, source_key,
        account_is_due, account_state, update_is_due,
        valid_state_id,
    )
    from core.playback_status import (
        SIGNAL_FAIR, SIGNAL_GOOD, STARTING, find_subscription, find_tuner, receiving, scrambled_notice, signal_report,
        starting_caption, stream_path, stream_reason,
    )
    from background import BackgroundMode
    from builtin_supervisor import BuiltinSupervisor
    from core.builtin_runtime import create_supervisor, windows_backend_enabled
    import cursor_debug
    import spinner_debug
    import window_frame
    from file_manager import show_in_file_manager
    from ui_theme import (
        THEME_TVHPLAYER, ThemeStyle, apply as apply_theme, color as theme_color, is_organic, normalize_accent,
        polish_main_window, set_accent, set_color_scheme, set_window_color, style_key,
    )
    from player_bar import (
        DOT_SVG,
        MENU_DOT_SVG,
        PILL_DARK,
        PILL_DARK_HOVER,
        RECORD_RED,
        FloatingBar,
        IconToolButton,
        PlayerBar,
        RecordingBadge,
        file_icon,
        svg_icon,
    )
    from add_source import LOGO_BLUE, SOURCE_ICONS, AddSourceDialog, _Section as section_title, card as source_card, page_area
    from playlist_dialogs import PlaylistJob, channel_count
    from direct_source_page import DirectSourcePage
    from source_form import reveal_button
    from source_pages import BAD_COLOR, ConfirmBar, TintedBar, button_for, danger_button
    from settings_widgets import SettingRow, SettingsGroup, SlidingStack, ToggleSwitch
    from sources_panel import (
        DOT_ROLE, IPTV_TYPES, KIND_ROLE, REMOVED_SERVERS, TYPE_ROLE, LanguagesDialog, NetworksView, SourceHeader, TvSourceDelegate, _BackButton,
    )
    from guide_dialogs import ChooseGuideDialog, GuideJob
    from about_dialog import AboutDialog
    from media_info import MediaInfoDialog
    from settings_dialog import SettingsDialog
    from two_line_list import STATUS_ROLE as SERVER_STATUS_ROLE, on_enter, smaller_font, status_dot
    from sleep_inhibit import SleepInhibitor
    from core.sleep_guard import SCHEDULED_REASON, awake_reason, server_on_this_computer
    from core.storage import free_bytes, low_space_message
    from core.updates import UpdateCheckError, check_due, fetch_latest, installed_by_flatpak, is_newer
    from core.channel_edit import ChannelEditor, check_number, favourites_tag, is_favourite, number_text
    from core.stream_quality import StreamWatch, parse_stats, server_quality
    from core.recents import remember as remember_recent
    from core.tvh_admin import TvhAdmin
    from core.conflicts import conflict_key, find_conflicts, read_tuner_use
    from core.picons import STYLE_DARK, STYLE_LIGHT, PiconIndex, default_picon_dir, download_pack
    from guide_view import GuidePane
    from core.channel_info import (
        DENSITIES,
        channel_icon_reference,
        channel_key,
        channel_kinds,
        channel_list_options,
        channels_in_tag,
        recording_channel_keys,
        tag_channel_counts,
    )
    from channel_view import (
        COL_NAME,
        COL_NEXT,
        COL_NOW,
        COL_NUMBER,
        COL_STATUS,
        COL_TYPE,
        COLUMN_INDEX,
        COLUMN_KEYS,
        COLUMN_MENU,
        ChannelDelegate,
        ChannelTableModel,
        ChannelTableView,
        LogoLoader,
        padded_pixmap,
    )
try:
    from .a11y import (
        FULLSCREEN_KEY,
        HELP_KEY,
        ShortcutHelpDialog,
        announce,
        announce_label,
        buddy_label,
        button_stylesheet,
        describe, explain,
        find_shortcut,
        keys_text,
        prefers_high_contrast,
        quality_colors,
        quality_phrase,
        set_item_access,
        with_keys,
    )
except ImportError:
    from a11y import (
        FULLSCREEN_KEY,
        HELP_KEY,
        ShortcutHelpDialog,
        announce,
        announce_label,
        buddy_label,
        button_stylesheet,
        describe, explain,
        find_shortcut,
        keys_text,
        prefers_high_contrast,
        quality_colors,
        quality_phrase,
        set_item_access,
        with_keys,
    )
# or
#from tvhplayer import resources_rc  # Use absolute import
import time
import subprocess
import threading
import traceback
from pathlib import Path
import logging
import platform

# Shown in About; the release notes in the metainfo file give the same version.
APP_VERSION = "4.9.1"
UPDATE_CHECK_DELAY_MS = 10_000
CHANNEL_RELOAD_SECONDS = 30
# The not-working marks wait this long after the channel list fills.
FAILED_MARKS_DELAY_MS = 3000
# A reload of a big list freezes the window a while: space them by a second per this many channels.
CHANNELS_PER_RELOAD_SECOND = 100
# Now/next is asked for again this often, and sooner when a programme ends.
NOW_NEXT_REFRESH_SECONDS = 120
NOW_NEXT_TICK_MS = 30000
# How often to check whether a recording needs the computer awake.
AWAKE_CHECK_MS = 30000
# How often to check whether a guide for a server on this computer is due for download.
GUIDE_CHECK_MS = 30 * 60 * 1000
# How often to look for a playlist due for its automatic update, and how long to
# leave one alone after it could not be updated.
PLAYLIST_CHECK_MS = 60 * 1000
PLAYLIST_RETRY_SECONDS = 3600
# How often the status bar says how far playlist checks and updates have got.
PLAYLIST_WATCH_MS = 1000
# After a server starts, its guide loads this long after the channel list, or after this at the latest.
GUIDE_AFTER_CHANNELS_MS = 3000
GUIDE_START_FALLBACK_MS = 60000
# When the channel list asks for programmes after a guide was loaded into the server.
GUIDE_SHOWN_MS = (1000, 8000, 25000, 60000)
# A country's free guides are looked at again after this long, for channels still without one.
GUIDE_SEARCH_SECONDS = 30 * 86400
# How long a server's tuner count and channel muxes are trusted before reading them again.
TUNER_USE_REFRESH_SECONDS = 600
# How often the meter over the player looks at the stream, and how often a server is asked for its tuner.
QUALITY_MS = 2000
TUNER_SECONDS = 6
# The channel list with its groups, the player and Tasks.
DEFAULT_PANE_WIDTHS = [430, 640, 260]
TIMESHIFT_SKIP_SECONDS = 10

DEINTERLACE_CHOICES = (
    (DEINTERLACE_AUTO, "&Automatic", "Deinterlace streams marked as interlaced, such as 1080i broadcasts"),
    (DEINTERLACE_ON, "Al&ways", "Deinterlace every stream, for channels that are interlaced but not marked as such"),
    (DEINTERLACE_OFF, "&Off", "Show the picture as it is sent"),
)


SUBTITLE_SIZES = ((0.75, "&Small"), (1.0, "&Normal"), (1.5, "&Large"), (2.0, "&Very Large"))
SUBTITLE_PLACES = ((100, "&Normal"), (90, "&Higher"), (80, "Hi&ghest"))
SUBTITLE_DELAY_STEP = 0.5
# Long enough for the player to have tried the subtitles just chosen.
SUBTITLE_CHECK_MS = 1000


def subtitle_delay_text(seconds):
    if not seconds:
        return "Subtitles at their normal time"
    return f"Subtitles {abs(seconds):g} s {'later' if seconds > 0 else 'earlier'}"


class AccountCheck(QThread):
    """Asks a playlist's provider about its account; ``done`` has the answer or None."""

    done = pyqtSignal(object)

    def __init__(self, location, headers, parent=None):
        super().__init__(parent)
        self._location, self._headers = location, headers

    def run(self):
        try:
            account = read_account(self._location, self._headers)
        except Exception as error:
            print(f"Debug: Could not read a playlist's account: {type(error).__name__}")
            account = None
        self.done.emit(account)


class StayOpenMenu(QMenu):
    """A menu that stays open when an entry marked STAYS is chosen, to show what it did."""

    STAYS = 'stays_open'

    def _chosen(self):
        action = self.activeAction()
        return action if action is not None and action.isEnabled() and action.property(self.STAYS) else None

    def mouseReleaseEvent(self, event):
        action = self._chosen()
        if action is not None and self.actionAt(event.position().toPoint()) is action:
            action.trigger()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            action = self._chosen()
            if action is not None:
                action.trigger()
                return
        super().keyPressEvent(event)


class LocalJob:
    """One recording to this computer: recorder, channel and stop timer."""

    def __init__(self, recorder, channel):
        self.recorder = recorder
        self.channel = channel
        self.end = None
        self.timer = None
        self.stall_noted = False
        # Set when the recording ended by itself with an error.
        self.error = ''
        # The thread that waits for the file to be finished, while there is one.
        self.finishing = None
        self.convert_when_finished = False
        # The DirectRecordings that looks after it; None for one that ends with its stream.
        self.managed = None

    @property
    def is_running(self):
        return self.finishing is None and bool(getattr(self.recorder, 'is_running', False))

    def finish_in_background(self, done):
        """Stop the recorder on a thread; ``done(job)`` runs there once the file is complete."""
        def finish():
            try:
                self.recorder.stop()
            except Exception as error:
                print(f"Debug: Error finishing a local recording: {error}")
            done(self)

        self.finishing = threading.Thread(target=finish, name='finish-recording', daemon=True)
        self.finishing.start()

    def wait_until_stopped(self):
        """Stop the recorder, or wait for the stop already under way. For shutdown."""
        thread = self.finishing
        if thread is not None:
            thread.join()
        else:
            self.recorder.stop()

    def describe(self):
        name = getattr(self.channel, 'name', '') or 'Unknown channel'
        return f'{name} ({os.path.basename(getattr(self.recorder, "file_path", None) or "")})'



def fit_table_columns(table, stretch_columns):
    """Size short columns to their text and give the leftover window width to stretch_columns."""
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    for column in stretch_columns:
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.TextElideMode.ElideRight)
    # Qt's headers cut a title that does not fit at both ends; shorten it with … instead.
    header.setTextElideMode(Qt.TextElideMode.ElideRight)


class DVRStatusDialog(QDialog):
    def __init__(self, backend, parent=None, server=None):
        super().__init__(parent)
        self.backend = backend
        # The server this dialog shows, so a stop goes there even after the window switches server.
        if server is None and parent is not None and hasattr(parent, 'current_server'):
            server = parent.current_server()
        self.server = dict(server) if server else None
        self._stop_pending = False
        # The server is asked off the UI thread, one request at a time;
        # refreshes asked for meanwhile become one more request after it.
        self._fetching = False
        self._fetch_again = False
        self._sync_indicator = False
        self.setWindowTitle("Recordings")
        self.resize(800, 600)
        self.setup_ui()
        
        # Update timer
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_status)
        self.update_timer.start(5000)  # Update every 5 seconds
        
        # Initial update
        self.update_status()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Create tab widget
        self.setAccessibleName("Recordings")
        self.setAccessibleDescription(
            "Scheduled, finished, and failed recordings. "
            "The Status column says whether a recording is in progress."
        )
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Recording categories")
        layout.addWidget(self.tabs)
        
        # Upcoming/Current recordings tab
        self.upcoming_table = QTableWidget()
        self.upcoming_table.setTabKeyNavigation(False)
        self.upcoming_table.setColumnCount(5)  # Added one more column for status
        self.upcoming_table.setHorizontalHeaderLabels(['Channel', 'Title', 'Start Time', 'Duration', 'Status'])
        fit_table_columns(self.upcoming_table, (1,))
        self._prepare_table(self.upcoming_table)
        describe(
            self.upcoming_table,
            "Upcoming and current recordings",
            "Channel, title, start time, duration, and status. Status is written in the last column.",
        )
        self.tabs.addTab(self.upcoming_table, "Upcoming/Current")  # Changed tab title
        
        # Finished recordings tab
        self.finished_table = QTableWidget()
        self.finished_table.setTabKeyNavigation(False)
        self.finished_table.setColumnCount(4)
        self.finished_table.setHorizontalHeaderLabels(['Channel', 'Title', 'Start Time', 'Duration'])
        fit_table_columns(self.finished_table, (1,))
        self._prepare_table(self.finished_table)
        describe(self.finished_table, "Finished recordings", "Channel, title, start time, and duration.")
        self.tabs.addTab(self.finished_table, "Finished")
        
        # Failed recordings tab
        self.failed_table = QTableWidget()
        self.failed_table.setTabKeyNavigation(False)
        self.failed_table.setColumnCount(4)
        self.failed_table.setHorizontalHeaderLabels(['Channel', 'Title', 'Start Time', 'Error'])
        fit_table_columns(self.failed_table, (1, 3))
        self._prepare_table(self.failed_table)
        describe(self.failed_table, "Failed recordings", "Channel, title, start time, and the error text.")
        self.tabs.addTab(self.failed_table, "Failed")

        self.tabs.currentChanged.connect(self._update_controls)

        btn_layout = QHBoxLayout()
        self.stop_btn = QPushButton("Stop &Recording")
        self.stop_btn.setToolTip("Stop the selected in-progress recording. The recorded file is kept.")
        describe(
            self.stop_btn,
            "Stop Recording",
            "Stop the selected in-progress recording. The recorded file is kept.",
        )
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_selected)
        btn_layout.addWidget(self.stop_btn)
        btn_layout.addStretch()
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        close_btn.setAutoDefault(True)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        self.action_label = QLabel("")
        self.action_label.setWordWrap(True)
        self.action_label.setAccessibleName("Recording action result")
        layout.addWidget(self.action_label)

    def _prepare_table(self, table):
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.itemSelectionChanged.connect(self._update_controls)

    def _selected_entry(self):
        table = self.tabs.currentWidget()
        if not isinstance(table, QTableWidget):
            return None
        row = table.currentRow()
        if row < 0:
            return None
        item = table.item(row, 0)
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _update_controls(self):
        entry = self._selected_entry()
        can_stop = entry is not None and entry.category() == 'recording' and not self._stop_pending
        self.stop_btn.setEnabled(can_stop)

    def stop_selected(self):
        """Stop the selected in-progress recording via the backend."""
        entry = self._selected_entry()
        if entry is None or entry.category() != 'recording' or self._stop_pending:
            return
        title = entry.title or 'recording'
        channel = entry.channel_name or 'channel'
        print(f"Debug: Stopping DVR entry: {title} ({entry.uuid}) on {channel}")
        host = self.parent()
        if self.server is None or not hasattr(host, 'run_dvr_change'):
            try:
                self.backend.stop_dvr_entry(entry)
            except Exception as e:
                self._stop_failed(e)
                return
            self._stopped(title, channel)
            return

        def done(_result, error):
            self._stop_pending = False
            # Closing the dialog stops its polling; only an open one polls again.
            if self.isVisible():
                self.update_timer.start(5000)
            if error is not None:
                self._update_controls()
                self._stop_failed(error)
                return
            self._stopped(title, channel)

        # The server can take seconds to write the file out. Polling waits,
        # so it does not queue behind the stop on the same connection.
        self.update_timer.stop()
        self._stop_pending = True
        self._update_controls()
        try:
            host.run_dvr_change(lambda backend: backend.stop_dvr_entry(entry), done, server=self.server)
        except Exception as e:
            self._stop_pending = False
            if self.isVisible():
                self.update_timer.start(5000)
            self._update_controls()
            self._stop_failed(e)
            return
        announce_label(self.action_label, f"Stopping {title} on {channel}")

    def _stopped(self, title, channel):
        announce_label(
            self.action_label,
            f"Stopped {title} on {channel}. The recorded file is kept.",
        )
        self._sync_indicator = True
        self.update_status()

    def _stop_failed(self, error):
        print(f"Debug: Error stopping DVR entry: {error}")
        QMessageBox.critical(self, "Error", f"Failed to stop recording: {error}")

    def _sync_parent_indicator(self, entries):
        """Clear the main-window pulse when no server recording is still running."""
        parent = self.parent()
        if parent is None or not hasattr(parent, 'stop_recording_indicator'):
            return
        local_running = getattr(parent, 'local_recording_running', None)
        if local_running is not None and local_running():
            return
        running = [item for item in entries if item.category() == 'recording']
        if not running and getattr(parent, 'is_recording', False):
            parent.stop_recording_indicator()
            if hasattr(parent, 'statusbar'):
                parent.statusbar.showMessage("Recording stopped")

    def _fill_row(self, table, row, values, entry):
        summary = ", ".join(str(value) for value in values if value)
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            if col == 0:
                item.setData(Qt.ItemDataRole.UserRole, entry)
                set_item_access(item, summary)
            table.setItem(row, col, item)

    def _entry_key(self, entry):
        if entry is None:
            return None
        if entry.htsp_id is not None:
            return ('htsp', entry.htsp_id)
        return ('uuid', entry.uuid)

    def _restore_selection(self, table, key):
        if key is None:
            return
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is None:
                continue
            if self._entry_key(item.data(Qt.ItemDataRole.UserRole)) == key:
                table.selectRow(row)
                return
        
    def update_status(self):
        """Ask the server for its recordings; the tables fill when it answers.

        A slow server kept the whole app from answering while this dialog
        was open, on opening and on every refresh.
        """
        if self._fetching:
            self._fetch_again = True
            return
        self._fetching = True
        self._fetch_again = False
        call = ServerCall(self.backend, lambda backend: backend.list_dvr_entries(), self)
        call.done.connect(self._entries_arrived)
        call.start()

    def _entries_arrived(self, entries, error):
        self._fetching = False
        if self._fetch_again:
            self.update_status()
            return
        if error is not None:
            print(f"Debug: Error updating DVR status: {error}")
            return
        if self._sync_indicator:
            self._sync_indicator = False
            self._sync_parent_indicator(entries or [])
        self._show_entries(entries or [])

    def _show_entries(self, entries):
        selected_key = self._entry_key(self._selected_entry())
        try:
            upcoming = []
            finished = []
            failed = []
            for entry in entries:
                start = datetime.fromtimestamp(entry.start)
                duration = timedelta(seconds=entry.duration)
                bucket = entry.category()
                if bucket == 'recording':
                    upcoming.append((entry, start, duration, True))
                elif bucket == 'upcoming':
                    upcoming.append((entry, start, duration, False))
                elif bucket == 'finished':
                    finished.append((entry, start, duration))
                else:
                    error_msg = entry.error
                    if not error_msg and entry.errors:
                        error_msg = f"Recording failed with {entry.errors} errors"
                    if not error_msg and entry.errorcode:
                        error_msg = f"Error code: {entry.errorcode}"
                    failed.append((entry, start, error_msg or 'Unknown error'))

            upcoming.sort(key=lambda x: x[1])
            self.upcoming_table.setRowCount(len(upcoming))
            for i, (entry, start, duration, is_recording) in enumerate(upcoming):
                self._fill_row(
                    self.upcoming_table,
                    i,
                    [
                        entry.channel_name,
                        entry.title,
                        start.strftime('%Y-%m-%d %H:%M'),
                        str(duration),
                        "Recording" if is_recording else "Scheduled",
                    ],
                    entry,
                )

            finished.sort(key=lambda x: x[1], reverse=True)
            self.finished_table.setRowCount(len(finished))
            for i, (entry, start, duration) in enumerate(finished):
                self._fill_row(
                    self.finished_table,
                    i,
                    [
                        entry.channel_name,
                        entry.title,
                        start.strftime('%Y-%m-%d %H:%M'),
                        str(duration),
                    ],
                    entry,
                )

            failed.sort(key=lambda x: x[1], reverse=True)
            self.failed_table.setRowCount(len(failed))
            for i, (entry, start, error) in enumerate(failed):
                self._fill_row(
                    self.failed_table,
                    i,
                    [
                        entry.channel_name,
                        entry.title,
                        start.strftime('%Y-%m-%d %H:%M'),
                        error,
                    ],
                    entry,
                )

            self._restore_selection(self.tabs.currentWidget(), selected_key)
            self._update_controls()
        except Exception as e:
            print(f"Debug: Error updating DVR status: {str(e)}")
            print(f"Debug: Traceback: {traceback.format_exc()}")
    
    def closeEvent(self, event):
        self.update_timer.stop()
        super().closeEvent(event)


def _clock(seconds):
    """Format a duration as HH:MM:SS."""
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _short_duration(seconds):
    """A duration in words short enough for a narrow panel: 1 h 05 min, 18 min, 40 s."""
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"


def _short_when(timestamp, now=None):
    """A time near now in few words: today 20:00, tomorrow 06:30, Sun 20:00, 3 Dec 20:00."""
    moment = datetime.fromtimestamp(timestamp)
    today = datetime.fromtimestamp(now if now is not None else time.time()).date()
    days = (moment.date() - today).days
    clock = moment.strftime('%H:%M')
    if days == 0:
        return f"today {clock}"
    if days == 1:
        return f"tomorrow {clock}"
    if days == -1:
        return f"yesterday {clock}"
    if 1 < days < 7:
        return f"{moment.strftime('%a')} {clock}"
    return f"{moment.day} {moment.strftime('%b')} {clock}"


def _format_size(num_bytes):
    """Format a byte count. ``None`` means the file does not exist yet."""
    if num_bytes is None:
        return ""
    size = max(0, int(num_bytes))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.2f} GB"


def _byte_count(value):
    if isinstance(value, bool) or value is None or value == '':
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip('-').isdigit():
        return int(value.strip())
    return None


# Where Tvheadend puts a recording's size; see _entry_filesize.
_SIZE_KEYS = ('dataSize', 'data_size', 'filesize', 'file_size', 'size')


def _entry_filesize(entry):
    """Bytes recorded so far.

    HTSP reports the growing file in ``dataSize``. The copy under
    ``files[].size`` is taken when the file is opened and does not grow.
    HTTP reports the same live size as ``filesize``.
    """
    raw = getattr(entry, 'raw', None) or {}
    live = []
    stored = []
    for key in ('dataSize', 'data_size'):
        count = _byte_count(raw.get(key))
        if count is not None:
            live.append(count)
    for key in ('filesize', 'file_size', 'size'):
        count = _byte_count(raw.get(key))
        if count is not None:
            stored.append(count)
    positive = [count for count in live if count > 0]
    if positive:
        return max(positive)
    positive = [count for count in stored if count > 0]
    if positive:
        return max(positive)
    if live or stored:
        return 0
    return None


_TASK_TABLE_DESCRIPTION = (
    "Ongoing, scheduled, and completed recordings, and conversions for editing. "
    "Recordings in progress are listed first."
)
_TASK_STATUS_ICONS = {}


def _task_status_icon(status):
    """Small glyph for a task status. The status word stays in its own column."""
    cached = _TASK_STATUS_ICONS.get(status)
    if cached is not None:
        return cached
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if status == 'Recording':
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#dc2626'))
        painter.drawEllipse(QRectF(2, 2, 12, 12))
    elif status == 'Converting':
        pen = QPen(QColor('#1d4ed8'))
        pen.setWidthF(2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(2.5, 2.5, 11, 11), 90 * 16, -270 * 16)
        painter.drawLine(QPointF(8, 2.5), QPointF(10.5, 0.8))
        painter.drawLine(QPointF(8, 2.5), QPointF(10.5, 4.6))
    elif status in ('Failed', 'Conversion failed', 'Cancelled'):
        pen = QPen(QColor('#6b7280' if status == 'Cancelled' else '#b91c1c'))
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(4, 4), QPointF(12, 12))
        painter.drawLine(QPointF(12, 4), QPointF(4, 12))
    elif status in ('Scheduled', 'Waiting', 'Finishing'):
        pen = QPen(QColor('#1d4ed8'))
        pen.setWidthF(1.6)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(2, 2, 12, 12))
        painter.drawLine(QPointF(8, 8), QPointF(8, 4.5))
        painter.drawLine(QPointF(8, 8), QPointF(11, 9))
    else:
        pen = QPen(QColor('#166534'))
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(3, 8.5), QPointF(6.5, 12))
        painter.drawLine(QPointF(6.5, 12), QPointF(13, 4))
    painter.end()
    icon = QIcon(pixmap)
    _TASK_STATUS_ICONS[status] = icon
    return icon


def _fraction(done, total):
    """How far along, from 0 to 1; None without a length. Overruns stay full."""
    if not total or total <= 0:
        return None
    return min(max(done / total, 0.0), 1.0)


def _task_line(kind, channel, brief, builtin=False):
    """The card's second line: its state in few words, then where it runs and the channel.

    The state and time come first: a narrow pane cuts the end of the line.
    The built-in server records on this computer too, so ``builtin`` drops Local.
    """
    where = {'Local': '' if builtin else 'Local', 'Convert': 'For editing'}.get(kind, '')
    return " · ".join(part for part in (brief, where, channel) if part)


def _task_where(kind, builtin):
    """The kind as screen readers hear it first; none for recordings of the built-in server."""
    return '' if builtin and kind in ('Local', 'Server') else kind


def _conversion_brief(status, progress):
    if status == 'Converting' and progress is not None:
        return f"Converting, {progress * 100:.0f}%"
    if status == 'Waiting':
        return "Waiting for the one before it"
    if status == 'Cancelled':
        return "Cancelled, original kept"
    return status


class _TaskCardDelegate(QStyledItemDelegate):
    """Draw a task as a two-line card for the narrow Tasks pane.

    Line one: status icon, title, and size on the right. Line two: kind,
    channel, and a short status with the time. A thin bar under them shows
    how far a running recording or conversion has got. Text too long for
    the pane ends in an ellipsis; the hover text has all of it.
    """

    PAD = 6
    ICON = 16
    GAP = 8
    BAR = 3

    def _fonts(self, option):
        title_font = QFont(option.font)
        title_font.setBold(True)
        return title_font, QFont(option.font)

    def sizeHint(self, option, index):
        title_font, body_font = self._fonts(option)
        height = (
            self.PAD + QFontMetrics(title_font).height() + 2
            + QFontMetrics(body_font).height() + 4 + self.BAR + self.PAD
        )
        return QSize(max(option.rect.width(), 120), height)

    def paint(self, painter, option, index):
        task = index.data(Qt.ItemDataRole.UserRole)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.icon = QIcon()
        opt.features = opt.features & ~QStyleOptionViewItem.ViewItemFeature.HasDecoration
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        if not task:
            return
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        palette = opt.palette
        text_color = palette.color(
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        )
        background = palette.color(
            QPalette.ColorRole.Highlight if selected else QPalette.ColorRole.Base
        )
        # Secondary text: the text color moved a third of the way to the
        # background, which keeps it readable in light, dark and high contrast.
        muted = QColor(
            round(text_color.red() * 0.7 + background.red() * 0.3),
            round(text_color.green() * 0.7 + background.green() * 0.3),
            round(text_color.blue() * 0.7 + background.blue() * 0.3),
        )
        title_font, body_font = self._fonts(opt)
        title_metrics = QFontMetrics(title_font)
        body_metrics = QFontMetrics(body_font)
        rect = opt.rect.adjusted(self.PAD, self.PAD, -self.PAD, -self.PAD)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        line_one = QRect(rect.x(), rect.y(), rect.width(), title_metrics.height())
        icon_rect = QRect(
            rect.x(),
            line_one.y() + (line_one.height() - self.ICON) // 2,
            self.ICON,
            self.ICON,
        )
        _task_status_icon(task['status']).paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter)
        text_left = rect.x() + self.ICON + self.GAP
        text_width = rect.right() - text_left + 1

        size = task.get('size') or ''
        size_width = body_metrics.horizontalAdvance(size) if size else 0
        painter.setFont(body_font)
        painter.setPen(muted)
        if size:
            painter.drawText(
                QRect(rect.right() - size_width + 1, line_one.y(), size_width, line_one.height()),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                size,
            )
        title_width = max(0, text_width - (size_width + self.GAP if size else 0))
        painter.setFont(title_font)
        painter.setPen(text_color)
        painter.drawText(
            QRect(text_left, line_one.y(), title_width, line_one.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title_metrics.elidedText(task.get('title') or '', Qt.TextElideMode.ElideRight, title_width),
        )

        line_two = QRect(text_left, line_one.bottom() + 3, text_width, body_metrics.height())
        painter.setFont(body_font)
        painter.setPen(muted)
        painter.drawText(
            line_two,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            body_metrics.elidedText(task.get('line', ''), Qt.TextElideMode.ElideRight, text_width),
        )

        progress = task.get('progress')
        if progress is not None:
            bar = QRectF(text_left, line_two.bottom() + 4, text_width, self.BAR)
            track = QColor(muted)
            track.setAlpha(70)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(bar, 1.5, 1.5)
            fill = QColor(text_color) if selected else QColor(
                '#dc2626' if task['bucket'] == 'recording' else '#1d4ed8'
            )
            painter.setBrush(fill)
            filled = QRectF(bar)
            filled.setWidth(bar.width() * min(max(progress, 0.0), 1.0))
            painter.drawRoundedRect(filled, 1.5, 1.5)

        separator = QColor(muted)
        separator.setAlpha(50)
        painter.setPen(separator)
        painter.drawLine(opt.rect.left() + self.PAD, opt.rect.bottom(), opt.rect.right() - self.PAD, opt.rect.bottom())
        painter.restore()


class TasksPanel(QFrame):
    """Ongoing, scheduled, and completed recordings, with search and a status filter."""

    close_requested = pyqtSignal()
    # A task appeared that was not there before.
    task_added = pyqtSignal()
    # How many recordings run, server and local, after each redraw.
    recordings_changed = pyqtSignal(int)
    # Generation, entries or None, error or None; sent from the fetch thread.
    _server_fetched = pyqtSignal(int, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        # The splitter reparents this pane, so keep the window that owns the backend.
        self._host = parent
        self._server_tasks = []
        # Server recordings are read off the UI thread over a connection of the
        # pane's own, which only the fetch thread touches. One fetch runs at a time.
        self.open_backend = create_backend
        self._backend = None
        self._backend_key = None
        self._fetching = False
        self._fetch_again = False
        # A stop or cancel sent to the server and not answered yet; one at a time.
        self._server_change_pending = False
        # Bumped when the server changes, so an answer from the old one is dropped.
        self._generation = 0
        self._server_fetched.connect(self._on_server_fetched)
        self._tasks = []
        # Keys of the tasks shown last, to tell when a new one appears. The first
        # answer from a server only fills this: its recordings are not new.
        self._known_keys = set()
        self._server_seen = False
        # The first answer from the server after startup opens the pane when a
        # recording is running or scheduled.
        self._startup_checked = False
        self._error_text = ""
        self._table_description = None
        self.setFrameStyle(QFrame.Shape.Panel | QFrame.Shadow.Raised)
        self.setAccessibleName("Tasks")
        self.setAccessibleDescription(
            "Ongoing, scheduled, and completed recordings. "
            "Filter by text or by status, then stop, cancel, or reveal the selected one."
        )
        self.setMinimumWidth(220)
        self._build_ui()
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.refresh)
        self.update_timer.start(5000)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        heading = QLabel("Tasks")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        heading.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        heading.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.close_btn = QToolButton()
        self.close_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarCloseButton))
        self.close_btn.setAutoRaise(True)
        describe(self.close_btn, "Close Tasks", "Hide the Tasks panel. Tasks in the menu shows it again.")
        self.close_btn.setToolTip("Close Tasks")
        self.close_btn.clicked.connect(self.close_requested.emit)
        heading_row = QHBoxLayout()
        heading_row.addWidget(heading, 1)
        heading_row.addWidget(self.close_btn)
        layout.addLayout(heading_row)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Channel or title")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        describe(
            self.search_box,
            "Filter tasks",
            "Filter tasks by channel, title, kind, or status.",
        )
        self.search_box.textChanged.connect(self._apply_filter)
        filter_row = QHBoxLayout()
        filter_label = buddy_label("Fi&lter:", self.search_box)
        filter_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        filter_row.addWidget(filter_label)
        filter_row.addWidget(self.search_box, 1)
        layout.addLayout(filter_row)

        self.status_combo = QComboBox()
        self.status_combo.addItems(["Active", "All", "Recording", "Scheduled", "Completed"])
        self.status_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        describe(
            self.status_combo,
            "Task status",
            "Show scheduled and in-progress recordings, every task, only recordings, "
            "only scheduled recordings, or only completed recordings.",
        )
        self.status_combo.currentIndexChanged.connect(self._apply_filter)
        show_row = QHBoxLayout()
        show_label = buddy_label("Sho&w:", self.status_combo)
        show_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        show_row.addWidget(show_label)
        show_row.addWidget(self.status_combo, 1)
        layout.addLayout(show_row)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.task_list = QListWidget()
        self.task_list.setItemDelegate(_TaskCardDelegate(self.task_list))
        self.task_list.setUniformItemSizes(True)
        self.task_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.task_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.task_list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.task_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.task_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.task_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        describe(
            self.task_list,
            "Tasks",
            _TASK_TABLE_DESCRIPTION,
        )
        self.task_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.task_list.customContextMenuRequested.connect(self._show_task_menu)
        self.task_list.itemSelectionChanged.connect(self._update_action)
        layout.addWidget(self.task_list, 1)

        self.action_btn = QPushButton("Stop")
        self.action_btn.setEnabled(False)
        self.action_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.action_btn.clicked.connect(self.run_action)
        self._set_action("Stop", "Stop the selected recording. The recorded file is kept.", False)
        self.reveal_btn = QPushButton("Reveal")
        self.reveal_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        describe(
            self.reveal_btn,
            "Reveal in File Manager",
            "Show the selected local recording in the file manager, with the file selected.",
        )
        self.reveal_btn.setToolTip("Show the file in the file manager")
        self.reveal_btn.clicked.connect(self.reveal_selected)
        self._set_reveal(False)
        action_row = QHBoxLayout()
        action_row.addWidget(self.action_btn, 1)
        action_row.addWidget(self.reveal_btn, 1)
        layout.addLayout(action_row)

    def clear_server_tasks(self):
        """Drop cached server rows, for example after the server changes."""
        self._server_tasks = []
        self._generation += 1
        self._server_seen = False

    def refresh(self, server=True):
        """Redraw the tasks and, with server, start reading the server's recordings.

        The server's answer redraws the rows when it arrives. A failed server
        fetch keeps the rows already shown.
        """
        if getattr(self._host, '_closing', False):
            return
        if server:
            self._fetch_server_tasks()
        self._redraw()

    def _redraw(self):
        tasks = list(self._server_tasks)
        tasks.extend(self._local_tasks())
        tasks.extend(self._conversion_tasks())
        self._tasks = sorted(tasks, key=self._sort_key)
        self._apply_filter()
        self.recordings_changed.emit(sum(1 for task in tasks if task['bucket'] == 'recording'))
        keys = {task['key'] for task in tasks}
        added = keys - self._known_keys
        self._known_keys = keys
        if added:
            self.task_added.emit()

    def selected_task(self):
        row = self.task_list.currentRow()
        if row < 0:
            return None
        item = self.task_list.item(row)
        if item is None or not item.isSelected():
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def run_action(self):
        """Stop a recording or cancel a scheduled timer."""
        task = self.selected_task()
        host = self._host
        if task is None or host is None:
            return
        try:
            if task['kind'] == 'Convert':
                host.cancel_conversion(task['conversion'])
            elif task['kind'] == 'Local':
                host.stop_local_recording(task['job'])
            else:
                self._change_server_task(task)
                return
        except Exception as exc:
            self._task_failed(exc)
            return
        self.refresh()

    def _change_server_task(self, task):
        """Stop or cancel a server recording; the server's answer comes back later."""
        if self._server_change_pending:
            return
        host = self._host
        title = task.get('title') or 'recording'
        channel = task.get('channel') or 'channel'
        entry = task['entry']
        stopping = task['bucket'] == 'recording'

        def change(backend):
            if stopping:
                backend.stop_dvr_entry(entry)
            else:
                backend.cancel_dvr_entry(entry)

        def done(_result, error):
            self._server_change_pending = False
            self._update_action()
            if error is not None:
                self._task_failed(error)
                self.refresh()
                return
            if stopping:
                self._tell(host, f"Stopped {title} on {channel}. The recorded file is kept.")
                if hasattr(host, 'sync_recording_indicator'):
                    host.sync_recording_indicator()
            else:
                self._tell(host, f"Cancelled {title} on {channel}.")
            self.refresh()

        self._server_change_pending = True
        self._update_action()
        try:
            host.run_dvr_change(change, done)
        except Exception:
            self._server_change_pending = False
            self._update_action()
            raise
        self._tell(host, f"Stopping {title} on {channel}" if stopping else f"Cancelling {title} on {channel}")

    def _task_failed(self, exc):
        print(f"Debug: Error updating task: {exc}")
        QMessageBox.critical(self, "Error", f"Failed to update the task: {exc}")

    def reveal_selected(self):
        """Show the selected local recording in the file manager."""
        task = self.selected_task()
        path = (task or {}).get('path') or ''
        host = self._host
        if not self._can_reveal(task):
            return
        if show_in_file_manager(path):
            self._tell(host, f"Showing {Path(path).name} in the file manager")
            return
        folder = os.path.dirname(os.path.abspath(path))
        if folder and os.path.isdir(folder) and show_in_file_manager(folder):
            self._tell(host, f"Showing {Path(folder).name} in the file manager")
            return
        self._tell(host, "Couldn't show the recording in the file manager")

    def _show_task_menu(self, position):
        index = self.task_list.indexAt(position)
        if not index.isValid():
            return
        self.task_list.setCurrentRow(index.row())
        menu = QMenu(self)
        menu.setAccessibleName("Task actions")
        task = self.selected_task()
        bucket = task['bucket'] if task is not None else None
        if bucket == 'converting':
            label = "Cancel Conversion"
        elif bucket == 'scheduled':
            label = "Cancel Scheduled Recording"
        else:
            label = "Stop Recording"
        # The same as the Stop or Cancel button under the list.
        stop = menu.addAction(label)
        stop.setEnabled(bucket in ('recording', 'converting', 'scheduled') and not self._waiting_for_server(task))
        stop.triggered.connect(self.run_action)
        menu.addSeparator()
        action = menu.addAction("Reveal in File Manager")
        action.setEnabled(self._can_reveal(task))
        action.triggered.connect(self.reveal_selected)
        convert_action = menu.addAction("Convert for Editing")
        convert_action.setEnabled(self._can_convert(task))
        convert_action.triggered.connect(lambda: self._host.convert_for_editing(task['path']))
        menu.addSeparator()
        go_action = menu.addAction("Go to Channel")
        go_action.setEnabled(bool(task and task.get('channel') and task['kind'] != 'Convert'))
        go_action.triggered.connect(self.show_selected_channel)
        menu.exec(self.task_list.viewport().mapToGlobal(position))

    def show_selected_channel(self):
        """Select the selected task's channel in the channel list."""
        task = self.selected_task()
        host = self._host
        if task is None or host is None or not hasattr(host, 'show_channel_in_list'):
            return
        entry, job = task.get('entry'), task.get('job')
        if entry is not None:
            host.show_channel_in_list(
                Channel(uuid='', name=task['channel']), matches=entry.matches_channel,
            )
        elif job is not None and getattr(job, 'channel', None) is not None:
            host.show_channel_in_list(Channel.from_raw(job.channel) if isinstance(job.channel, dict) else job.channel)

    def _tell(self, host, message):
        statusbar = getattr(host, 'statusbar', None)
        if statusbar is not None:
            statusbar.showMessage(message)

    def _fetch_server_tasks(self):
        host = self._host
        server = host.current_server() if host is not None and hasattr(host, 'current_server') else None
        if not server or (hasattr(host, '_server_requests_ready') and not host._server_requests_ready()):
            # Not an answer from the server: its recordings, when they come, are not new.
            self._server_seen = False
            self._apply_server_entries([], answered=False)
            return
        if self._fetching:
            # Ask again once the running fetch is done, so a change just made shows.
            self._fetch_again = True
            return
        # Over HTSP, listing recordings means the server first sends every
        # channel. The window's connection already holds them; with a huge
        # playlist, a second connection doubled the work of loading the list.
        synced = getattr(host, 'synced_recordings', None)
        state, entries = synced(server) if synced is not None else ('unknown', None)
        if state == 'loading':
            # The window will refresh this pane once its channels are in.
            return
        if state == 'synced':
            self._close_backend()
            self._on_server_fetched(self._generation, entries, None)
            return
        self._fetching = True
        self._fetch_again = False
        thread = threading.Thread(
            target=self._read_server_entries,
            args=(self._generation, dict(server)),
            name='tasks-fetch',
            daemon=True,
        )
        thread.start()

    def _read_server_entries(self, generation, server):
        """Runs on the fetch thread."""
        entries = error = None
        try:
            key = sorted((name, str(value)) for name, value in server.items())
            if self._backend is not None and self._backend_key != key:
                self._close_backend()
            if self._backend is None:
                self._backend = self.open_backend(server)
                self._backend_key = key
            entries = self._backend.list_dvr_entries()
        except Exception as exc:
            error = exc
            # Connect again next time; the connection may be broken.
            self._close_backend()
        if getattr(self._host, '_closing', False):
            self._close_backend()
            return
        try:
            self._server_fetched.emit(generation, entries, error)
        except RuntimeError:
            # The window closed while the server was answering.
            self._close_backend()

    def _close_backend(self):
        backend, self._backend, self._backend_key = self._backend, None, None
        if backend is not None:
            try:
                backend.close()
            except Exception:
                pass

    def _on_server_fetched(self, generation, entries, error):
        self._fetching = False
        if getattr(self._host, '_closing', False):
            return
        if generation != self._generation:
            # The server changed while this one was answering.
            self._fetch_server_tasks()
            return
        if error is None:
            self._apply_server_entries(entries)
            if not self._startup_checked:
                self._startup_checked = True
                # Closed by the user last time, it stays closed until a task is added.
                config = getattr(self._host, 'config', None) or {}
                if config.get('tasks_visible') is not False and any(
                        task['bucket'] in ('recording', 'scheduled') for task in self._server_tasks):
                    self.task_added.emit()
        else:
            print(f"Debug: Error refreshing tasks: {error}")
            self._set_error("Couldn't refresh server recordings")
        self._redraw()
        if self._fetch_again:
            self._fetch_server_tasks()

    def _apply_server_entries(self, entries, answered=True):
        fetched = self._tasks_from_entries(entries)
        self._server_tasks = fetched
        if answered and not self._server_seen:
            self._server_seen = True
            self._known_keys |= {task['key'] for task in fetched}
        self._set_error("")
        host = self._host
        if host is not None and hasattr(host, 'channel_recordings_changed'):
            host.channel_recordings_changed(
                [task['entry'] for task in fetched if task.get('entry') is not None]
            )

    def _tasks_from_entries(self, entries):
        """Tasks for the server's recordings.

        Writing out the dates and sizes of thousands of finished recordings
        took over 100 ms on every refresh, every 5 seconds. A finished
        recording does not change, so its task is made once and kept while
        the recording stays the same, until the day changes ("today" turns
        to "yesterday").
        """
        tasks = []
        builtin = self._builtin_server()
        now = int(datetime.now().timestamp())
        day = (datetime.fromtimestamp(now).date(), builtin)
        if getattr(self, '_finished_day', None) != day:
            self._finished_day = day
            self._finished_tasks = {}
        kept = self._finished_tasks
        fresh = {}
        for entry in entries:
            category = entry.category()
            if category in ('finished', 'failed'):
                raw = entry.raw or {}
                same = (category, getattr(entry, 'status', ''), getattr(entry, 'error', ''), entry.htsp_id, entry.uuid, entry.start,
                        entry.duration, entry.title, entry.channel_name, tuple(raw.get(key) for key in _SIZE_KEYS))
                known = kept.get(same)
                if known is None:
                    known = self._task_from_entry(entry, category, now, builtin)
                fresh[same] = known
                tasks.append(dict(known, entry=entry))
                continue
            task = self._task_from_entry(entry, category, now, builtin)
            if task is not None:
                tasks.append(task)
        self._finished_tasks = fresh
        return tasks

    def _task_from_entry(self, entry, category, now, builtin):
        if category == 'recording':
            bucket = 'recording'
            status = 'Recording'
            start_text = datetime.fromtimestamp(entry.start).strftime('%Y-%m-%d %H:%M')
            detail = (
                f"Started {start_text}, elapsed {_clock(now - entry.start)}, "
                f"{_clock(entry.start + entry.duration - now)} left"
            )
            brief = f"Recording, {_short_duration(entry.start + entry.duration - now)} left"
            progress = _fraction(now - entry.start, entry.duration)
        elif category == 'upcoming':
            bucket = 'scheduled'
            status = 'Scheduled'
            start_text = datetime.fromtimestamp(entry.start).strftime('%Y-%m-%d %H:%M')
            detail = f"Starts {start_text}, duration {_clock(entry.duration)}"
            brief = f"Scheduled {_short_when(entry.start, now)}, {_short_duration(entry.duration)}"
            progress = None
        elif category == 'finished':
            bucket = 'completed'
            status = 'Completed'
            finished_at = (entry.start or 0) + (entry.duration or 0)
            finished_text = datetime.fromtimestamp(finished_at).strftime('%Y-%m-%d %H:%M')
            detail = f"Finished {finished_text}, duration {_clock(entry.duration)}"
            brief = f"Completed {_short_when(finished_at, now)}"
            progress = None
        elif category == 'failed':
            # Left out, a recording that went wrong just vanished from the list.
            bucket = 'completed'
            status = 'Failed'
            start_text = datetime.fromtimestamp(entry.start or 0).strftime('%Y-%m-%d %H:%M')
            reason = entry.error or entry.status
            detail = f"Was to start {start_text}" + (f": {reason}" if reason else '')
            brief = f"Failed {_short_when(entry.start or 0, now)}"
            progress = None
        else:
            return None
        size_bytes = _entry_filesize(entry)
        if size_bytes is None or (bucket not in ('recording', 'completed') and not size_bytes):
            size_text = ""
        else:
            size_text = _format_size(size_bytes)
        if entry.htsp_id is not None:
            key = ('server', 'htsp', entry.htsp_id)
        else:
            key = ('server', 'uuid', entry.uuid)
        return {
            'kind': 'Server',
            'bucket': bucket,
            'key': key,
            'entry': entry,
            'channel': entry.channel_name or '',
            'title': entry.title or '',
            'status': status,
            'size': size_text,
            'detail': detail,
            'line': _task_line('Server', entry.channel_name or '', brief),
            'where': _task_where('Server', builtin),
            'progress': progress,
            'start': entry.start or 0,
            'path': '',
        }

    def _local_tasks(self):
        host = self._host
        jobs = getattr(host, 'local_jobs', None) if host is not None else None
        return [task for task in map(self._local_task, jobs or []) if task is not None]

    def _builtin_server(self):
        host = self._host
        current = getattr(host, 'current_server', None)
        return bool(current is not None and is_builtin_server(current()))

    def _local_task(self, job):
        builtin = self._builtin_server()
        recorder = job.recorder
        running = job.is_running
        # Read the file here. LocalRecorder.status() is what counts stalls,
        # and the recording monitor is the only caller of that.
        path = getattr(recorder, 'file_path', None) or ''
        if not running and (not path or not os.path.exists(path)):
            return None
        try:
            size = os.path.getsize(path) if path and os.path.exists(path) else 0
        except OSError:
            size = 0
        channel_name = getattr(job.channel, 'name', '') or 'Local'
        title = Path(path).name or 'Local recording'
        started = getattr(recorder, 'started_at', None) or 0
        elapsed = time.time() - started if started else 0
        progress = None
        if running:
            detail = f"{path}, {_clock(elapsed)}"
            if job.end:
                left = max(job.end - time.time(), 0)
                detail += f", {_clock(left)} left"
                brief = f"Recording, {_short_duration(left)} left"
                if started and job.end > started:
                    progress = _fraction(elapsed, job.end - started)
            else:
                brief = f"Recording, {_short_duration(elapsed)} so far"
            if getattr(recorder, 'stall_count', 0) > STALL_LIMIT:
                detail += ", stalled"
                brief += ", stalled"
            bucket = 'recording'
            status = 'Recording'
        elif job.finishing is not None:
            detail = f"{path}, saving the end of the recording"
            brief = 'Finishing'
            bucket = 'finishing'
            status = 'Finishing'
        elif job.error:
            detail = f"{path}: {job.error}"
            brief = 'Failed'
            bucket = 'completed'
            status = 'Failed'
        else:
            detail = path
            brief = 'Completed'
            bucket = 'completed'
            status = 'Completed'
        return {
            'kind': 'Local',
            'bucket': bucket,
            'key': ('local', id(job)),
            'entry': None,
            'job': job,
            'channel': channel_name,
            'title': title,
            'status': status,
            'size': _format_size(size),
            'detail': detail,
            'line': _task_line('Local', channel_name, brief, builtin),
            'where': _task_where('Local', builtin),
            'progress': progress,
            'start': int(started),
            'path': path,
        }

    def _conversion_tasks(self):
        host = self._host
        tasks = []
        for conversion in getattr(host, 'conversions', None) or []:
            source = Path(conversion.source).name
            target = conversion.target
            progress = None
            if conversion.status == convert.WAITING:
                status, bucket, detail = 'Waiting', 'converting', f"From {source}, waiting for the conversion before it"
            elif conversion.status == convert.CONVERTING:
                status, bucket = 'Converting', 'converting'
                done = conversion.progress
                detail = f"From {source}, {done * 100:.0f}%" if done is not None else f"From {source}"
                progress = done
            elif conversion.status == convert.DONE:
                status, bucket, detail = 'Converted', 'completed', target
            elif conversion.status == convert.FAILED:
                status, bucket, detail = 'Conversion failed', 'completed', f"{source}: {conversion.error}"
            else:
                status, bucket, detail = 'Cancelled', 'completed', f"From {source}; the original is kept"
            try:
                size = _format_size(os.path.getsize(target)) if os.path.exists(target) else ''
            except OSError:
                size = ''
            tasks.append({
                'kind': 'Convert',
                'bucket': bucket,
                'key': ('convert', id(conversion)),
                'entry': None,
                'conversion': conversion,
                'channel': '',
                'title': Path(target).name,
                'status': status,
                'size': size,
                'detail': detail,
                'line': _task_line('Convert', '', _conversion_brief(status, progress)),
                'progress': progress,
                'start': int(getattr(conversion, 'queued_at', 0)),
                'path': target if conversion.status == convert.DONE else '',
            })
        return tasks

    def _can_convert(self, task):
        if not task or task.get('bucket') != 'completed' or task.get('kind') not in ('Local', 'Convert'):
            return False
        path = task.get('path') or ''
        return bool(path) and os.path.exists(path)

    def _sort_key(self, task):
        order = {'recording': 0, 'finishing': 1, 'converting': 1, 'scheduled': 2, 'completed': 3}.get(task['bucket'], 9)
        start = task['start']
        if task['bucket'] == 'completed':
            start = -start
        return (order, start, task.get('title') or '')

    def _can_reveal(self, task):
        return bool(task and task.get('kind') in ('Local', 'Convert') and task.get('path'))

    def _matches(self, task, query, status_filter):
        if status_filter == 'Active' and task['bucket'] not in (
                'recording', 'finishing', 'converting', 'scheduled'):
            return False
        if status_filter == 'Recording' and task['bucket'] != 'recording':
            return False
        if status_filter == 'Scheduled' and task['bucket'] != 'scheduled':
            return False
        if status_filter == 'Completed' and task['bucket'] != 'completed':
            return False
        if not query:
            return True
        haystack = " ".join([
            task.get('kind') or '',
            task.get('channel') or '',
            task.get('title') or '',
            task.get('status') or '',
        ]).casefold()
        return query in haystack

    def _apply_filter(self, *_args):
        selected = None
        current = self.selected_task()
        if current is not None:
            selected = current.get('key')
        query = self.search_box.text().strip().casefold()
        status_filter = self.status_combo.currentText()
        visible = [
            task for task in self._tasks
            if self._matches(task, query, status_filter)
        ]
        items = [self.task_list.item(row) for row in range(self.task_list.count())]
        shown = [(item.data(Qt.ItemDataRole.UserRole) or {}).get('key') for item in items]
        # Emptying the list scrolled it to the top at every refresh, every 2 to 5 seconds.
        bar = self.task_list.verticalScrollBar()
        place = bar.value()
        self.task_list.blockSignals(True)
        same = bool(visible) and shown == [task['key'] for task in visible]
        if same:
            for item, task in zip(items, visible):
                self._fill_row(item, task)
        else:
            self.task_list.clear()
            for task in visible:
                item = QListWidgetItem()
                self._fill_row(item, task)
                self.task_list.addItem(item)
        self.task_list.blockSignals(False)
        if visible:
            self._set_empty("")
            if not same:
                self._restore_selection(selected)
                self.task_list.doItemsLayout()
                bar.setValue(min(place, bar.maximum()))
        else:
            self.task_list.clearSelection()
            if self._tasks:
                self._set_empty("No matching tasks")
            else:
                self._set_empty("No tasks")
        self._update_action()

    def _fill_row(self, item, task):
        summary = ", ".join(
            part for part in (
                task.get('where', task['kind']), task['channel'], task['title'], task['status'],
                task.get('size') or 'no file yet',
            ) if part
        ) + f". {task['detail']}"
        item.setData(Qt.ItemDataRole.UserRole, task)
        if item.text() == summary:
            return
        item.setText(summary)
        item.setIcon(_task_status_icon(task['status']))
        set_item_access(item, summary, task['detail'])
        # The card cuts long titles and paths short; hovering shows all of it.
        tip = [task['title']]
        if task['channel']:
            tip.append(task['channel'])
        tip.append(f"{task['status']}: {task['detail']}" if task['detail'] else task['status'])
        if task.get('size'):
            tip.append(task['size'])
        item.setToolTip("\n".join(tip))

    def _restore_selection(self, key):
        if key is None:
            self.task_list.clearSelection()
            return
        for row in range(self.task_list.count()):
            item = self.task_list.item(row)
            task = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if task is not None and task.get('key') == key:
                self.task_list.setCurrentRow(row)
                return
        self.task_list.clearSelection()

    def _update_action(self):
        task = self.selected_task()
        self._set_reveal(self._can_reveal(task))
        if task is None:
            self._set_action(
                "Stop",
                "Stop the selected recording. The recorded file is kept.",
                False,
            )
            return
        if task['bucket'] == 'completed':
            self._set_action(
                "Stop",
                "Completed recordings are finished. There is nothing to stop.",
                False,
            )
            return
        if task['bucket'] == 'finishing':
            self._set_action("Stop", "The end of this recording is being saved.", False)
            return
        if self._waiting_for_server(task):
            self._set_action(
                "Cancel" if task['bucket'] == 'scheduled' else "Stop",
                "Waiting for the server to answer the last stop or cancel.",
                False,
            )
            return
        if task['bucket'] == 'scheduled':
            self._set_action(
                "Cancel",
                "Cancel the selected scheduled recording.",
                True,
            )
            return
        if task['kind'] == 'Convert':
            self._set_action(
                "Cancel",
                "Stop converting this recording. The original is kept.",
                True,
            )
            return
        if task['kind'] == 'Local':
            self._set_action(
                "Stop",
                "Stop this local recording and keep the file saved so far.",
                True,
            )
            return
        self._set_action(
            "Stop",
            "Stop the selected recording. The recorded file is kept.",
            True,
        )

    def _waiting_for_server(self, task):
        """A server task while the server has not answered the last stop or cancel.

        Local recordings and conversions do not wait for the server.
        """
        return bool(self._server_change_pending and task and task.get('kind') == 'Server')

    def _set_action(self, name, description, enabled):
        self.action_btn.setText(name)
        self.action_btn.setEnabled(enabled)
        explain(self.action_btn, description.rstrip("."), name)

    def _set_reveal(self, enabled):
        self.reveal_btn.setEnabled(enabled)

    def _set_error(self, message):
        if message == self._error_text:
            return
        self._error_text = message
        if message:
            announce_label(self.error_label, message)
            self.error_label.show()
            return
        self.error_label.hide()
        self.error_label.setText("")
        self.error_label.setAccessibleName("")

    def _set_empty(self, message):
        """Keep the list visible. Speak the empty state without a filler label."""
        if message:
            description = message
        else:
            description = _TASK_TABLE_DESCRIPTION
        if description == self._table_description:
            return
        self._table_description = description
        self.task_list.setAccessibleDescription(description)


def format_minutes(minutes):
    """'1 h 30 min', '45 min', '2 h'."""
    hours, rest = divmod(int(minutes), 60)
    parts = []
    if hours:
        parts.append(f"{hours} h")
    if rest:
        parts.append(f"{rest} min")
    return ' '.join(parts) or '0 min'


class MinutesSpinBox(QSpinBox):
    """Minutes, shown as '1 h 30 min'."""

    def textFromValue(self, value):
        return format_minutes(value)

    def valueFromText(self, text):
        hours = minutes = 0
        parts = text.replace('h', ' h ').replace('min', ' min ').split()
        for number, unit in zip(parts, parts[1:]):
            if number.isdigit() and unit == 'h':
                hours = int(number)
            elif number.isdigit() and unit == 'min':
                minutes = int(number)
        if text.strip().isdigit():
            minutes = int(text.strip())
        return hours * 60 + minutes

    def validate(self, text, pos):
        return QValidator.State.Acceptable, text, pos


class RecordingDurationDialog(QDialog):
    """Record on Server, or to this computer: how long to record, and when it will stop.

    With the programme on now known, "This programme" records until it ends.
    ``save_dir`` makes it the local version, which names the folder it saves to.
    ``builtin`` is the one Record window of the built-in server, which saves in
    that folder too: the server records live, the player from the timeshift.
    """

    PRESETS = [('30', "30 min", 30), ('60', "1 h", 60), ('120', "2 h", 120), ('240', "4 h", 240)]
    CUSTOM_STEP = 15

    def __init__(self, parent=None, channel=None, event=None, save_dir=None, builtin=False):
        super().__init__(parent)
        self._buffer_start = None
        self.buffer_check = None
        self.live_choice = None
        self._save_dir = save_dir
        self._builtin = builtin
        if builtin:
            self._title = "Record"
        else:
            self._title = "Record to This Computer" if save_dir else "Record on Server"
        self.setWindowTitle(self._title)
        self.setModal(True)
        self._channel = channel
        now = int(time.time())
        self._event = event if event is not None and event.event_id and event.stop > now else None
        self._choice = 'prog' if self._event is not None else '60'
        self.setup_ui()
        # The start is "now", so keep the end time shown up to date.
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._update_summary)
        self._clock.start(15000)

    def setup_ui(self):
        contrast = prefers_high_contrast()
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(14)
        self.setAccessibleName(self._title)
        if self._builtin:
            self.setAccessibleDescription("Choose how long to record the selected channel.")
        else:
            where = "on this computer" if self._save_dir else "on the server"
            self.setAccessibleDescription(f"Choose how long to record the selected channel {where}.")

        if self._channel is not None:
            heading = QVBoxLayout()
            heading.setSpacing(2)
            name = QLabel(self._channel.name)
            font = name.font()
            font.setBold(True)
            if font.pointSizeF() > 0:
                font.setPointSizeF(font.pointSizeF() + 2)
            name.setFont(font)
            heading.addWidget(name)
            if self._event is not None:
                until = datetime.fromtimestamp(self._event.stop).strftime('%H:%M')
                now_label = QLabel(f"Now: {self._event.title} · until {until}")
                _text_color(now_label, 'palette(placeholder-text)')
                heading.addWidget(now_label)
            layout.addLayout(heading)

        choose = QVBoxLayout()
        choose.setSpacing(6)
        record_for = QLabel("Record for")
        choose.addWidget(record_for)
        segments = QFrame()
        segments.setObjectName("segments")
        if not contrast:
            segments.setStyleSheet(
                "#segments { border: 1px solid palette(mid); border-radius: 4px; background: palette(base); }"
                "#segments QPushButton { border: none; border-left: 1px solid palette(mid); "
                "background: transparent; color: palette(text); min-height: 32px; padding: 0 6px; }"
                "#segments QPushButton[first=\"true\"] { border-left: none; }"
                "#segments QPushButton:checked { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; }"
                "#segments QPushButton:focus { border: 2px solid palette(highlight); }"
            )
        segment_layout = QHBoxLayout(segments)
        segment_layout.setContentsMargins(0, 0, 0, 0)
        segment_layout.setSpacing(0 if not contrast else 4)
        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(True)
        self.preset_buttons = {}
        options = []
        if self._event is not None:
            options.append(('prog', "This programme", f"Record until {self._event.title} ends"))
        for key, label, minutes in self.PRESETS:
            options.append((key, label, f"Record for {format_minutes(minutes)}"))
        options.append(('custom', "Custom", "Choose the length in steps of 15 minutes"))
        for index, (key, label, description) in enumerate(options):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty('first', index == 0)
            describe(button, label, description)
            button.toggled.connect(lambda on, key=key: on and self._choose(key))
            self.preset_group.addButton(button)
            self.preset_buttons[key] = button
            segment_layout.addWidget(button, 2 if key == 'prog' else 1)
        record_for.setBuddy(self.preset_buttons[options[0][0]])
        choose.addWidget(segments)
        layout.addLayout(choose)

        self.custom_row = QWidget()
        custom_layout = QHBoxLayout(self.custom_row)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.setSpacing(8)
        self.less_btn = QPushButton("−")
        self.less_btn.setFixedSize(32, 32)
        describe(self.less_btn, "Shorter", "15 minutes shorter")
        self.custom_spin = MinutesSpinBox()
        self.custom_spin.setRange(self.CUSTOM_STEP, 24 * 60)
        self.custom_spin.setSingleStep(self.CUSTOM_STEP)
        self.custom_spin.setValue(90)
        self.custom_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.custom_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.custom_spin.setFixedSize(110, 32)
        describe(self.custom_spin, "Length", "Recording length, in steps of 15 minutes. Up and Down change it.")
        self.more_btn = QPushButton("+")
        self.more_btn.setFixedSize(32, 32)
        describe(self.more_btn, "Longer", "15 minutes longer")
        self.less_btn.clicked.connect(self.custom_spin.stepDown)
        self.more_btn.clicked.connect(self.custom_spin.stepUp)
        self.custom_spin.valueChanged.connect(self._update_summary)
        steps = QLabel("steps of 15 min")
        _text_color(steps, 'palette(placeholder-text)')
        custom_layout.addWidget(self.less_btn)
        custom_layout.addWidget(self.custom_spin)
        custom_layout.addWidget(self.more_btn)
        custom_layout.addWidget(steps)
        custom_layout.addStretch(1)
        layout.addWidget(self.custom_row)

        summary = QFrame()
        summary.setObjectName("summary")
        if not contrast:
            summary.setStyleSheet(
                "#summary { background: palette(base); border: 1px solid palette(mid); border-radius: 4px; }"
            )
        summary_layout = QHBoxLayout(summary)
        summary_layout.setContentsMargins(12, 10, 12, 10)
        summary_layout.setSpacing(8)
        dot = QLabel()
        dot.setPixmap(status_dot(STATUS_UNREACHABLE, 10))
        summary_layout.addWidget(dot)
        self.summary_label = QLabel()
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        summary_layout.addWidget(self.summary_label, 1)
        layout.addWidget(summary)

        if self._save_dir:
            self.folder_label = QLabel(f"Saved in {self._save_dir}")
            self.folder_label.setWordWrap(True)
            self.folder_label.setToolTip("Change the folder in Settings.")
            _text_color(self.folder_label, 'palette(placeholder-text)')
            layout.addWidget(self.folder_label)

        buttons = QDialogButtonBox()
        cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.record_btn = buttons.addButton(" &Record", QDialogButtonBox.ButtonRole.AcceptRole)
        self.record_btn.setIcon(QIcon(status_dot(
            theme_color('on_accent').name() if not contrast else STATUS_UNREACHABLE, 10)))
        self.record_btn.setDefault(True)
        if not contrast:
            self.record_btn.setStyleSheet(
                f"QPushButton {{ background: {theme_color('primary').name()}; "
                f"color: {theme_color('on_accent').name()}; font-weight: 600; "
                f"border: 1px solid {theme_color('primary_edge').name()}; "
                f"border-radius: {15 if is_organic() else 3}px; "
                "min-width: 96px; min-height: 28px; padding: 0 10px; } "
                "QPushButton:focus { border: 2px solid palette(highlight); }"
            )
        describe(cancel, "Cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.preset_buttons[self._choice].setChecked(True)
        self._choose(self._choice)

    def _choose(self, key):
        self._choice = key
        self.custom_row.setVisible(key == 'custom')
        self._update_summary()
        self.adjustSize()

    def _minutes(self):
        if self._choice == 'custom':
            return self.custom_spin.value()
        for key, _label, minutes in self.PRESETS:
            if key == self._choice:
                return minutes
        return 0

    def set_timeshift_start(self, behind):
        """Offer the position captured when Record was opened, or live.

        The two behave differently, so each choice says how: the timeshift
        recording ends with the playback of this channel; the live one does not.
        """
        self._buffer_start = datetime.now() - timedelta(seconds=behind)
        group = QWidget()
        layout = QVBoxLayout(group)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        start_label = QLabel("Start")
        layout.addWidget(start_label)
        live_note = (
            "The server records it on its own, even if you change channel or stop playback."
            if self._builtin else
            "Records on its own, even if you change channel or stop playback."
        )
        choices = (
            ('buffer', f"From {self._buffer_start.strftime('%H:%M')}, where I'm watching",
             "Saved as a .ts file. Keep this channel playing; stopping or changing channel ends the recording."),
            ('live', "From now (live)", live_note),
        )
        self.start_group = QButtonGroup(self)
        for key, text, note_text in choices:
            button = QRadioButton(text)
            describe(button, text, note_text)
            note = QLabel(note_text)
            note.setWordWrap(True)
            note.setContentsMargins(24, 0, 0, 4)
            _text_color(note, 'palette(placeholder-text)')
            self.start_group.addButton(button)
            layout.addWidget(button)
            layout.addWidget(note)
            if key == 'buffer':
                self.buffer_check = button
            else:
                self.live_choice = button
        start_label.setBuddy(self.buffer_check)
        self.buffer_check.setChecked(True)
        self.layout().insertWidget(1, group)
        self.buffer_check.toggled.connect(self._update_summary)
        self._update_summary()
        self.adjustSize()

    def records_from_buffer(self):
        return self.buffer_check is not None and self.buffer_check.isChecked()

    def _update_summary(self):
        start = datetime.now()
        start_text = (self._buffer_start if self.records_from_buffer() else start).strftime('%H:%M')
        if self.programme_event() is not None:
            end = datetime.fromtimestamp(self._event.stop)
            detail = f"stops when {html.escape(self._event.title)} ends"
        else:
            end = start + timedelta(minutes=self._minutes())
            detail = format_minutes(self._minutes())
        if self.records_from_buffer():
            detail += ' plus buffered footage'
        self.summary_label.setText(f"Records <b>{start_text} – {end.strftime('%H:%M')}</b> · {detail}")
        self.summary_label.setAccessibleName(
            f"Records {start_text} to {end.strftime('%H:%M')}, {html.unescape(detail)}"
        )

    def programme_event(self):
        """The programme on now when "This programme" is chosen, else None."""
        return self._event if self._choice == 'prog' else None

    def set_duration(self, hours, minutes):
        total = hours * 60 + minutes
        for key, _label, preset in self.PRESETS:
            if preset == total:
                self.preset_buttons[key].setChecked(True)
                return
        self.custom_spin.setValue(total)
        self.preset_buttons['custom'].setChecked(True)

    def get_duration(self):
        """Return duration in seconds"""
        event = self.programme_event()
        if event is not None:
            return max(event.stop - int(time.time()), 0)
        return self._minutes() * 60

def in_flatpak():
    return os.path.exists('/.flatpak-info')


def default_recording_dir():
    """The user's Videos folder, or '' when TVHplayer cannot write there.

    The Flatpak cannot see the Videos folder: the home folder inside the sandbox
    is thrown away on exit. The user picks a folder through the file chooser
    portal instead, the first time they record.
    """
    videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
    if videos and (not in_flatpak() or os.access(videos, os.W_OK)):
        return videos
    return ''


def ensure_recording_dir(folder):
    """Make ``folder`` if needed; True when recordings can be written there."""
    return not recording_dir_error(folder)


def recording_dir_error(folder):
    """An actionable filesystem error, or '' after a successful write probe."""
    try:
        validate_recording_folder(folder, create_missing=not in_flatpak())
    except OSError as exc:
        return recording_folder_error(folder, exc)
    return ''


def local_recording_name(channel_name, when, extension=DEFAULT_FORMAT):
    """A file name for a recording to this computer, safe on every file system."""
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', channel_name).strip(' ._') or 'channel'
    return f"recording_{safe}_{when.strftime('%Y%m%d_%H%M%S')}.{extension}"


URL_HINT = "Defaults to http:// and port 9981. For HTTPS, include https://; for a reverse proxy, enter its port explicitly."
UNTITLED_SERVER = "Untitled server"
# A test the user asked for shows that it runs for at least this long: a near
# server answers within milliseconds, and the button seemed to do nothing.
SHOW_TEST_MS = 600
# Status dot colours. The status is always spelled out too.
STATUS_CONNECTED = '#27ae60'
STATUS_UNREACHABLE = '#da4453'
STATUS_INVALID = '#f67400'
STATUS_TESTING = '#3daee9'
STATUS_UNKNOWN = '#bdc3c7'
STATUS_STOPPED = '#7f8c8d'
POSITIVE_TEXT = '#27ae60'
NEGATIVE_TEXT = '#da4453'


def validate_server_url(url):
    """What is wrong with a server address, or '' when it looks usable."""
    try:
        http_base_url(url)
    except ValueError as exc:
        return str(exc)
    return ""


def same_server_address(a, b):
    try:
        return http_base_url(a) == http_base_url(b)
    except ValueError:
        return (a or '').strip() == (b or '').strip()


def server_connection_key(server):
    if server is None:
        return None
    try:
        url = http_base_url(server.get('url'))
    except ValueError:
        # The built-in server has no address until its ports are chosen.
        url = (server.get('url') or '').strip()
    return (url, server.get('username') or '',
            server.get('password') or '', (server.get('protocol') or PROTOCOL_HTTP).lower(),
            int(server.get('htsp_port') or 9982), bool(server.get('builtin')))


def _text_color(label, color):
    """Colour a label's text, or use the style's own colour."""
    label.setStyleSheet(f"color: {color};" if color and not prefers_high_contrast() else "")


def connection_problem(exc):
    """What is wrong with a connection, in plain words. The error itself goes to the log."""
    print(f"Debug: Connection test failed: {type(exc).__name__}: {exc}")
    if isinstance(exc, TvhAuthError):
        return "The server did not accept the username and password."
    problem = dns_problem(exc)
    if problem:
        return problem
    if isinstance(exc, (TvhConnectionError, OSError)):
        return "Nothing answers at this address. Check that the server is on, and that the address is right."
    return "The server gave an answer that could not be understood. Check the address and the connection method."


class ConnectionTest(QObject):
    """Try to reach one server off the UI thread."""

    # token, ok, milliseconds, error text
    done = pyqtSignal(int, bool, int, str)

    def __init__(self, server, token):
        super().__init__()
        self._server = dict(server)
        self._token = token
        self._thread = threading.Thread(target=self._run, name='server-test', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        started = time.monotonic()
        backend = None
        ok, error = True, ''
        try:
            backend = create_backend(self._server)
            backend.ping()
            if (self._server.get('protocol') or PROTOCOL_HTTP).lower() == PROTOCOL_HTSP:
                backend.close()
                backend = None
                http_backend = None
                try:
                    http_backend = create_backend(dict(self._server, protocol=PROTOCOL_HTTP))
                    http_backend.ping()
                except Exception as exc:
                    connection_problem(exc)
                    error = ('Live TV works, but the server address does not answer, so sources cannot be '
                             'listed or changed here.')
                finally:
                    if http_backend is not None:
                        try:
                            http_backend.close()
                        except Exception:
                            pass
        except Exception as exc:
            ok, error = False, connection_problem(exc)
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        self.done.emit(self._token, ok, int((time.monotonic() - started) * 1000), error)


class ChannelCount(QObject):
    """Ask one server how many channels it has, off the UI thread."""

    # What was asked for, and ``(channels, those with a programme on now)``, None for what the server did not say.
    done = pyqtSignal(object, object)

    def __init__(self, server, key):
        super().__init__()
        # Every server has it over HTTP, where one short answer is enough.
        self._server = dict(server, protocol=PROTOCOL_HTTP)
        self._key = key

    def start(self):
        threading.Thread(target=self._run, name='channel-count', daemon=True).start()

    def _run(self):
        count = backend = None
        try:
            backend = create_backend(self._server)
            count = backend.channel_count(), None
            count = count[0], backend.channels_on_now()
        except Exception as exc:
            print(f"Debug: Channels not counted: {type(exc).__name__}: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(self._key, count)
        except RuntimeError:
            # The app ended meanwhile.
            pass


class TvSourcesDialog(QDialog):
    """TV Sources: everything that can be watched from on the left, the page of the selected one on the right.

    A TVHeadend server has its networks and its connection; a playlist, account
    or portal played directly has a page of its own. The rows of the list are the
    servers, in the order of ``servers``, then the direct sources, then one for
    the networks left from servers that were removed.

    The fields of a connection are a draft, which Save keeps and gives to the
    main window with ``applied``.
    """

    applied = pyqtSignal(list)
    LIST_WIDTH = 300

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("TV Sources")
        self.setModal(True)
        # The main window, when it can say what the servers and playlists have.
        self._host = parent if hasattr(parent, 'direct_sources') else None
        self.servers = []
        # The copy being edited, the server it is of, and whether that one is new and in no list yet.
        self.draft = None
        self._edited = None
        self._new = False
        self._row = -1
        # id(server) -> {'phase': 'testing'|'done', 'ok', 'ms', 'error', 'token'}
        self.test_results = {}
        self._tests = set()
        self._test_token = 0
        # How many channels a server has, by its connection, and the question under way for each.
        self._channel_counts = {}
        self._counting = {}
        self._initial_checks_started = False
        self._loading = False
        self._supervisor = getattr(parent, 'builtin', None)
        self.setup_ui()
        # Lower, the rows of a server's page are cut off above its networks.
        self.setMinimumSize(760, 600)
        self.resize(1000, 700)

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setAccessibleName("TV Sources")
        columns = QHBoxLayout()
        columns.setSpacing(0)
        layout.addLayout(columns, 1)

        left = QWidget()
        left.setFixedWidth(self.LIST_WIDTH)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 16, 14, 16)
        self.server_list = QListWidget()
        self.server_list.setItemDelegate(TvSourceDelegate(getattr(self._host, 'icons_dir', ''), self.server_list))
        self.server_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        describe(
            self.server_list,
            "TV sources",
            "Press Enter to go to the selected source, or Delete to remove it.",
        )
        left_layout.addWidget(self.server_list, 1)
        self.add_btn = QPushButton("+ &Add TV Source…")
        explain(self.add_btn, "Add IPTV, a TVHeadend server, an antenna, cable or satellite", "Add TV source")
        self.add_btn.clicked.connect(self.add_source)
        self.add_btn.setVisible(self._host is not None)
        left_layout.addWidget(self.add_btn)
        columns.addWidget(left)

        right = QWidget()
        side = QVBoxLayout(right)
        side.setContentsMargins(0, 0, 4, 0)
        side.setSpacing(14)
        self.back_btn = _BackButton(self._leave_connection)
        side.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(section_title("Connection"))
        self.run_btn = QPushButton("S&tart Server")
        explain(self.run_btn, "Start the server that runs on this computer")
        self.run_btn.clicked.connect(self._toggle_builtin)
        self.more_btn = QToolButton()
        self.more_btn.setText("⋯")
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.more_btn.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self.more_btn.setToolTip("More actions for this server")
        describe(self.more_btn, "More actions for this server")
        menu = QMenu(self.more_btn)
        self.status_action = menu.addAction("Server &Status…", self._show_status)
        self.status_action.setVisible(self._host is not None)
        self.open_web_action = menu.addAction("Open &Web Interface", self._open_web)
        self.log_action = menu.addAction("Server &Log", self._show_log)
        self.duplicate_action = menu.addAction("&Duplicate", self.duplicate_server)
        menu.setToolTipsVisible(True)
        for action, words in ((self.status_action, "Show connections, signal quality and version"),
                              (self.open_web_action, "Open the server's own settings in your browser"),
                              (self.log_action, "See what the server has been doing, to find a problem"),
                              (self.duplicate_action, "Make a copy, for example to use another login")):
            action.setToolTip(words)
        self.more_btn.setMenu(menu)
        self.header = SourceHeader(getattr(self._host, 'icons_dir', ''))
        self.header.set_icon('server', "TVHeadend server")
        self.server_title = self.header.title
        self.header.add_buttons(self.run_btn, self.more_btn)
        self.header.renamed.connect(self._rename_server)
        # Why it does not answer, with what can be done about it.
        self.notice = TintedBar(BAD_COLOR)
        self.retry_btn = button_for("Tr&y Again", "Connect to this server again", self._try_again)
        self.notice.row.addWidget(self.retry_btn)
        self.notice.hide()
        self._notice_of = None
        self.edit_btn = button_for("&Edit…", "Change its name, address or login", self._open_connection)
        self.connection_group = SettingsGroup('')
        self.address_row = SettingRow("Address", " ", self.edit_btn)
        self.autostart = ToggleSwitch("Start with TVHplayer")
        self.autostart.toggled.connect(self._autostart_toggled)
        self.autostart_row = SettingRow("Start with TVHplayer", "When off, you start the server here yourself", self.autostart)
        # The built-in server has no address to change, so it has the switch there.
        first = QWidget()
        either = QVBoxLayout(first)
        either.setContentsMargins(0, 0, 0, 0)
        either.addWidget(self.address_row)
        either.addWidget(self.autostart_row)
        self.connection_group.add_row(first)
        # Filled with what the networks know: either opens the guides or has them looked for here.
        self._guide_controls = QWidget()
        controls = QHBoxLayout(self._guide_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        self.guide_row = self.connection_group.add_row(SettingRow("Program guide", " ", self._guide_controls))
        self.remove_btn = button_for("Re&move Source", "Remove this server from TVHplayer", self.remove_server)
        danger_button(self.remove_btn)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self._remove_server)
        self.connection, detail = source_card()
        detail.setContentsMargins(18, 16, 18, 16)
        detail.setSpacing(12)
        self.problem_label = QLabel()
        self.problem_label.setWordWrap(True)
        detail.addWidget(self.problem_label)

        self.editor = QWidget()
        editor = QVBoxLayout(self.editor)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(12)
        editor.addWidget(self._fields())
        line = QFrame()
        line.setObjectName('rowSeparator')
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        editor.addWidget(line)
        footer = QHBoxLayout()
        self.test_btn = QPushButton("&Test Connection")
        explain(self.test_btn, "See whether this server answers", "Test connection")
        self.test_btn.clicked.connect(self.test_connection)
        self.test_label = QLabel()
        self.test_label.setWordWrap(True)
        self.test_label.setFont(smaller_font(self.test_label.font()))
        self.test_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self._cancel_and_leave)
        self.save_btn = QPushButton("Sa&ve")
        self.save_btn.setProperty('primary', True)
        self.save_btn.clicked.connect(self._save_and_leave)
        footer.addWidget(self.test_btn)
        footer.addWidget(self.test_label, 1)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.save_btn)
        editor.addLayout(footer)
        detail.addWidget(self.editor)
        side.addWidget(self.connection)
        side.addStretch(1)
        # Scrolls rather than squeezing the fields, with a large font or in a small window.
        self.connection_page = page_area(right)
        # The page of the server, and in its place its connection.
        self.server_page = self.parts = SlidingStack()
        remove = QWidget()
        row = QVBoxLayout(remove)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        row.addWidget(self.confirm)
        self.networks = None
        if self._host is not None:
            self.networks = NetworksView(self._host)
            self.networks.busy_changed.connect(self._networks_busy)
            self.networks.languages_changed.connect(self._take_languages)
            self.networks.panel.networks_read.connect(lambda: self._count_channels(self._selected_server()))
            self.networks.frame_list(self.header, self.notice, self.connection_group, below=(remove,))
            self.connection_group.add_row(SettingRow("Languages", '', self.networks.panel.languages))
            for control in (self.networks.panel.guide_btn, self.networks.panel.fill_check):
                controls.addWidget(control)
            self.networks.panel.guide_said.connect(self._show_guide_line)
            self.parts.addWidget(self.networks)
        else:
            # Only the connection can be shown.
            self._unshown = QWidget(self)
            self._unshown.hide()
            for part in (self.header, self.notice, self.connection_group, remove):
                part.setParent(self._unshown)
        self.parts.addWidget(self.connection_page)
        self.direct_page = None
        if self._host is not None:
            self.direct_page = DirectSourcePage(self._host, self.reject)
            self.direct_page.states_changed.connect(self._sync_extras)
            self.direct_page.removed.connect(self._direct_removed)
        self.empty_page = QLabel("No TV sources yet. Add one to get channels.")
        self.empty_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_page.setWordWrap(True)
        self.pages = QStackedWidget()
        for page in (self.server_page, self.direct_page, self.empty_page):
            if page is not None:
                self.pages.addWidget(page)
        shown = QVBoxLayout()
        shown.setContentsMargins(8, 16, 20, 12)
        shown.addWidget(self.pages)
        columns.addLayout(shown, 1)

        bottom = QFrame()
        bottom.setObjectName('dialogFooter')
        row = QHBoxLayout(bottom)
        row.setContentsMargins(18, 12, 18, 12)
        row.addStretch(1)
        self.close_btn = QPushButton("&Close")
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        layout.addWidget(bottom)
        for button in self.findChildren(QPushButton):
            # Enter saves the fields it is pressed in, and presses no other button.
            button.setAutoDefault(False)

        self.server_list.itemActivated.connect(lambda _item: self.edit_server())
        on_enter(self.server_list, self.edit_server)
        self.server_list.currentRowChanged.connect(self._row_changed)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.server_list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.remove_server)
        if self._supervisor is not None:
            self._supervisor.status_changed.connect(self._on_builtin_status)
        self._refresh_selected()

    def _fields(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 0, 0, 0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("My Server")
        form.addRow(buddy_label("Na&me:", self.name_input), self.name_input)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("http://127.0.0.1:9981")
        form.addRow(buddy_label("Server a&ddress:", self.url_input), self.url_input)
        self.url_hint = QLabel()
        self.url_hint.setWordWrap(True)
        self.url_hint.setFont(smaller_font(self.url_hint.font()))
        form.addRow("", self.url_hint)

        self.protocol_combo = QComboBox()
        self.protocol_combo.addItem("HTSP (recommended)", PROTOCOL_HTSP)
        self.protocol_combo.addItem("HTTP / HTTPS", PROTOCOL_HTTP)
        explain(self.protocol_combo, "Keep HTSP, unless the connection only works with the other one", "Connection method")
        self.htsp_port_input = QSpinBox()
        self.htsp_port_input.setRange(1, 65535)
        self.htsp_port_input.setValue(9982)
        explain(self.htsp_port_input, "Usually 9982", "HTSP port")
        self.port_label = buddy_label("&Port:", self.htsp_port_input)
        protocol_row = QHBoxLayout()
        protocol_row.addWidget(self.protocol_combo)
        protocol_row.addWidget(self.port_label)
        protocol_row.addWidget(self.htsp_port_input)
        protocol_row.addStretch(1)
        form.addRow(buddy_label("Connect&ion method:", self.protocol_combo), protocol_row)
        self._protocol_row = protocol_row

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Optional")
        form.addRow(buddy_label("&Username:", self.username_input), self.username_input)
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Optional")
        describe(self.password_input, description="Password is hidden while you type.")
        password_row = QHBoxLayout()
        password_row.addWidget(self.password_input, 1)
        self.reveal_btn = reveal_button(self.password_input)
        password_row.addWidget(self.reveal_btn)
        form.addRow(buddy_label("Pass&word:", self.password_input), password_row)
        self._password_row = password_row
        self._form = form

        self.name_input.textChanged.connect(lambda text: self._edit('name', text))
        self.url_input.textChanged.connect(lambda text: self._edit('url', text))
        self.url_input.editingFinished.connect(self._normalize_address)
        self.protocol_combo.currentIndexChanged.connect(
            lambda _index: self._edit('protocol', self.protocol_combo.currentData() or PROTOCOL_HTTP)
        )
        self.htsp_port_input.valueChanged.connect(lambda value: self._edit('htsp_port', value))
        self.username_input.textChanged.connect(lambda text: self._edit('username', text))
        self.password_input.textChanged.connect(lambda text: self._edit('password', text))
        for field in (self.name_input, self.url_input, self.username_input, self.password_input):
            field.returnPressed.connect(self._save_and_leave)
        return page

    # The list -----------------------------------------------------------------

    def load_servers(self, servers):
        self.servers = [dict(server) for server in servers]
        self.test_results.clear()
        self.draft = self._edited = None
        self._list_servers(0)

    def _list_servers(self, row):
        self.server_list.blockSignals(True)
        self.server_list.clear()
        for index in range(len(self.servers)):
            self.server_list.addItem(QListWidgetItem())
            self._sync_item(index)
        for _extra in self._extras():
            self.server_list.addItem(QListWidgetItem())
        self._sync_extras()
        self.server_list.setCurrentRow(min(max(row, 0), self.server_list.count() - 1))
        self.server_list.blockSignals(False)
        self._row = self.server_list.currentRow()
        self._refresh_selected()
        self._show_page()

    # What is no server --------------------------------------------------------

    def _extras(self):
        """The rows after the servers: the direct sources, and None for networks of removed servers."""
        if self._host is None:
            return []
        left = any(self._host.server_for_playlist(source) is None for source in self._host.playlist_sources())
        return [*self._host.direct_sources(), *([None] if left else [])]

    def _selected_extra(self):
        """The direct source selected, None for the removed servers, and False for a server or nothing."""
        row, extras = self.server_list.currentRow() - len(self.servers), self._extras()
        return extras[row] if 0 <= row < len(extras) else False

    def _sync_extras(self):
        """Say how the direct sources are."""
        for row, source in enumerate(self._extras(), len(self.servers)):
            item = self.server_list.item(row)
            if item is None:
                return
            if source is None:
                name, kind, icon = REMOVED_SERVERS, '', 'server'
                color, words = STATUS_STOPPED, "Still have networks here"
            else:
                name, kind = source.name, IPTV_TYPES.get(source.source_type, 'IPTV')
                icon = 'playlist'
                color, words = self.direct_page.state(source, in_list=True)
            if (item.text(), item.data(SERVER_STATUS_ROLE)) == (name, words):
                continue
            self._fill_item(item, name, icon, kind, color, words)

    def _usable(self, server):
        """Whether it can be asked for networks: not before it is saved with an address."""
        return server is not None and not self._new and (
            bool(server.get('builtin')) or not validate_server_url(server.get('url') or ''))

    def _show_page(self, stay=False):
        """Show the page of the selected row: called when another is selected, or the servers changed.

        With ``stay`` the connection stays open when it is.
        """
        server, extra = self._selected_server(), self._selected_extra()
        direct = extra or None
        if self.direct_page is not None:
            self.direct_page.show_source(direct)
        if direct is not None:
            self.pages.setCurrentWidget(self.direct_page)
            return
        if server is None and extra is False:
            self.pages.setCurrentWidget(self.empty_page)
            return
        self.pages.setCurrentWidget(self.server_page)
        for part in (self.more_btn, self.connection_group):
            part.setVisible(server is not None)
        if not stay:
            self.confirm.dismiss()
        self.remove_btn.setVisible(server is not None and not server.get('builtin') and self.confirm.isHidden())
        if server is None:
            self.run_btn.hide()
            self.notice.hide()
            self._notice_of = None
            self.header.show_state(REMOVED_SERVERS, '', STATUS_STOPPED, "Still have networks here")
        if self.networks is None:
            return
        usable = server is None or self._usable(server)
        if not usable:
            self.parts.setCurrentWidget(self.connection_page)
        elif not stay:
            self.parts.setCurrentWidget(self.networks)
        # There is nothing to go back to from an address that must be put right first.
        self.back_btn.setVisible(usable or self._new)
        self.networks.show_server(dict(server) if server is not None and usable else None, orphans=server is None)
        self._show_guide_line()
        self._show_guide_count()

    def show_network(self, source):
        """Open the page of one of the networks of the selected server."""
        self.parts.setCurrentWidget(self.networks)
        self.networks.open_network(source)

    def select_extra(self, source):
        """Go to a direct source, or with None to the networks of removed servers."""
        for row, extra in enumerate(self._extras(), len(self.servers)):
            if extra is source:
                self.server_list.setCurrentRow(row)

    def _direct_removed(self, _name):
        self._list_servers(self.server_list.currentRow())
        self.server_list.setFocus()

    def _networks_busy(self):
        """The rest of the window waits for a job that changes the server."""
        busy = self.networks.panel.is_running()
        for part in (self.server_list, self.add_btn, self.more_btn, self.edit_btn, self.remove_btn):
            part.setEnabled(not busy)
        if not busy and self.server_list.count() != len(self.servers) + len(self._extras()):
            self._list_servers(self.server_list.currentRow())

    def _take_languages(self):
        """The main window keeps the languages with the server at once; Save must not bring the old ones back."""
        server = self._selected_server()
        index = find_server(self._host.servers, server) if server is not None else None
        if index is None:
            return
        for entry in (server, self.draft):
            for key in ('audio_language', 'subtitle_language'):
                if entry is None:
                    continue
                entry.pop(key, None)
                if key in self._host.servers[index]:
                    entry[key] = self._host.servers[index][key]

    def add_source(self):
        if not self._leave_edit():
            return
        before = {source.state_id for source in self._host.direct_sources()}
        dialog = AddSourceDialog(self._host, self, server=self._selected_server())
        dialog.exec()
        dialog.deleteLater()
        if dialog.wants_server:
            self.add_server()
            return
        added = next((source for source in self._host.direct_sources() if source.state_id not in before), None)
        self._list_servers(self.server_list.currentRow())
        self.direct_page.read_all()
        if added is not None:
            self.select_extra(added)
        elif dialog.message:
            self.select_server(dialog.server())
            self.networks.panel._changed(dialog.message)

    def select_server(self, server):
        """Go to the entry of ``server``."""
        row = find_server(self.servers, server)
        if row is not None:
            self.server_list.setCurrentRow(row)

    def _row_changed(self, row):
        if row == self._row:
            return
        if not self._leave_edit():
            self.server_list.blockSignals(True)
            self.server_list.setCurrentRow(self._row)
            self.server_list.blockSignals(False)
            return
        # Leaving a new server takes its row away.
        self._row = self.server_list.currentRow()
        self._refresh_selected()
        self._show_page()

    def _selected_server(self):
        row = self.server_list.currentRow()
        return self.servers[row] if 0 <= row < len(self.servers) else None

    def _shown_server(self):
        """The selected server as the fields have it."""
        return self.draft if self.draft is not None else self._selected_server()

    # The state of a server ------------------------------------------------------

    def _builtin_state(self):
        if self._supervisor is None:
            return 'stopped'
        if self._supervisor.status == 'running' and not self._supervisor.is_running():
            return 'stopped'
        return self._supervisor.status

    def _builtin_url(self, server):
        if self._supervisor is not None and self._supervisor.is_running():
            return f"http://127.0.0.1:{self._supervisor.http_port}"
        return server.get('url') or ''

    def _status(self, server, in_list=False):
        """Dot colour and words for a server's state, with its channels once it answered; ``in_list`` only those."""
        color, words = self._state(server)
        counted = self._channel_counts.get(server_connection_key(server)) if color == STATUS_CONNECTED else None
        if counted is None:
            return color, words
        channels = channel_count(counted[0]) if counted[0] else "No channels yet"
        # The dot says there that it is connected.
        return color, channels if in_list else f"{channels}, {words.lower()}"

    def _count_channels(self, server):
        """Ask a server that answers how many channels it has. Asked again meanwhile, the last answer counts."""
        index = find_server(self._host.servers, server) if self._host is not None and server is not None else None
        if index is None or self._closed:
            return
        # As the main window has it: the built-in server gets its address when it starts.
        entry = self._host.servers[index]
        if is_builtin_server(entry) and not builtin_requests_ready(entry, self._supervisor.is_running()):
            return
        key = server_connection_key(server)
        question = self._counting[key] = ChannelCount(entry, key)
        question.done.connect(lambda key, count, question=question: self._counted(question, key, count))
        question.start()

    def _counted(self, question, key, count):
        if self._closed or self._counting.get(key) is not question:
            return
        del self._counting[key]
        if count is None:
            return
        self._channel_counts[key] = count
        self._show_guide_count()
        for row, server in enumerate(self.servers):
            if server_connection_key(server) == key:
                self._sync_item(row)
        self._refresh_selected()

    def _show_guide_count(self):
        """A server on another computer says itself how many channels have a programme."""
        server = self._selected_server()
        counted = self._channel_counts.get(server_connection_key(server)) if server is not None else None
        if self.networks is not None and counted and counted[1] is not None and not is_local_server(server):
            self.networks.panel.guide_counted(*counted)

    def _show_guide_line(self):
        panel = self.networks.panel
        self.guide_row.description.setText(panel.guide_text)
        # Nothing is known of the guide of a server that does not answer.
        self.connection_group.set_row_visible(self.guide_row, bool(panel.guide_text) and not panel.is_explained())

    def _state(self, server):
        if server.get('builtin'):
            if getattr(self._supervisor, 'disabled', False):
                return STATUS_STOPPED, 'Not available on this computer'
            if self._builtin_state() == 'running' and getattr(self._supervisor, 'startup_warnings', []):
                return STATUS_INVALID, 'Running. Some settings need attention'
            return {
                'running': (STATUS_CONNECTED, "Running"),
                'starting': (STATUS_TESTING, "Starting…"),
                'installing': (STATUS_TESTING, "Getting ready…"),
                'stopping': (STATUS_TESTING, "Stopping…"),
                'failed': (STATUS_UNREACHABLE, "Could not start"),
            }.get(self._builtin_state(), (STATUS_STOPPED, "Stopped"))
        if validate_server_url(server.get('url') or ''):
            return STATUS_INVALID, "Address needs fixing" if server.get('url') else "Not set up yet"
        result = self.test_results.get(id(server))
        if result is None:
            return STATUS_UNKNOWN, "Not checked"
        if result['phase'] == 'testing':
            return STATUS_TESTING, "Connecting…"
        if result['ok']:
            if result['error']:
                return STATUS_INVALID, "Partly connected"
            return STATUS_CONNECTED, "Connected"
        return STATUS_UNREACHABLE, "Cannot be reached"

    def _sync_item(self, row):
        item = self.server_list.item(row)
        if item is None:
            return
        server = self.servers[row]
        name = server.get('name') or UNTITLED_SERVER
        color, text = self._status(server, in_list=True)
        self._fill_item(item, name, 'server', "TVHeadend", color, text)

    @staticmethod
    def _fill_item(item, name, icon, kind, color, words):
        item.setText(name)
        for role, value in ((SERVER_STATUS_ROLE, words), (DOT_ROLE, color), (KIND_ROLE, icon), (TYPE_ROLE, kind)):
            item.setData(role, value)
        # The line in the list is cut short when it is long.
        item.setToolTip('\n'.join(filter(None, (name, kind, words))))
        set_item_access(item, ', '.join(filter(None, (name, kind, words))))

    def _sync_server(self, server):
        for row, entry in enumerate(self.servers):
            if entry is server:
                self._sync_item(row)

    @staticmethod
    def _is_htsp(server):
        return (server.get('protocol') or PROTOCOL_HTTP).lower() == PROTOCOL_HTSP

    # The right side ---------------------------------------------------------------

    def _unreachable(self, server):
        result = self.test_results.get(id(server))
        return not server.get('builtin') and bool(
            result and result['phase'] == 'done' and not result['ok']
            or validate_server_url(server.get('url') or ''))

    def _refresh_selected(self):
        """Fill the right side from the selected server, keeping what was changed in its fields."""
        server = self._selected_server()
        if self.draft is not None and self._edited is not server:
            self._drop_draft()
        if server is not None and self.draft is None:
            self._begin_edit(server)
        self.connection.setVisible(server is not None)
        if server is None:
            return
        name = server.get('name') or UNTITLED_SERVER
        self.header.show_state(name, "TVHeadend", *self._status(server), can_rename=self._can_rename(server))
        self.back_btn.set_place(name)
        self.connection_group.setVisible(True)
        self.address_row.description.setText(server.get('url') or "Not set up yet")
        self._sync_item(self.server_list.currentRow())
        shown = self.draft
        builtin = bool(server.get('builtin'))
        self.address_row.setVisible(not builtin)
        self.autostart_row.setVisible(builtin)
        self.connection.setVisible(not builtin)
        self._show_notice(server)
        if not builtin and id(shown) not in self.test_results and self._same_connection():
            result = self.test_results.get(id(server))
            if result is not None:
                self.test_results[id(shown)] = result
        self.run_btn.setVisible(builtin)
        for field in (self.name_input, self.url_input, self._protocol_row, self.username_input, self._password_row):
            self._form.setRowVisible(field, not builtin)
        if builtin:
            self._form.setRowVisible(self.url_hint, False)
        self.test_btn.setVisible(not builtin)
        self.duplicate_action.setVisible(not builtin)
        self.remove_btn.setVisible(not builtin and self.confirm.isHidden())
        result = self.test_results.get(id(shown))
        testing = bool(result and result['phase'] == 'testing')
        error = '' if builtin else validate_server_url(shown.get('url') or '')
        problem = ''
        if builtin:
            state = self._builtin_state()
            active = state in ('starting', 'installing', 'running')
            setup = getattr(self._supervisor, 'setup_issue', None) is not None
            self.run_btn.setText("S&top Server" if active else ("Set &Up Server…" if setup else "S&tart Server"))
            disabled = bool(getattr(self._supervisor, 'disabled', False))
            words = ("Its channels stop playing until you start it again" if active
                     else "See what this computer still needs to run it" if setup
                     else "Start the server that runs on this computer")
            if disabled:
                self.run_btn.setText('Check &Again…')
                words = "See whether this computer can run it now"
            if self.networks is not None:
                # In place of its networks there is a button to start it.
                self.run_btn.setVisible(state != 'stopped' or setup or disabled)
            explain(self.run_btn, words, self.run_btn.text().replace('&', '').rstrip('…'))
            self.autostart.setEnabled(self._supervisor is not None and not disabled)
            self.run_btn.setEnabled(self._supervisor is not None and state != 'stopping')
            self.open_web_action.setEnabled(state == 'running')
            self.status_action.setEnabled(state == 'running')
            self.log_action.setEnabled(self._supervisor is not None)
        else:
            if result and result['phase'] == 'done' and result['error']:
                problem = result['error']
            self.open_web_action.setEnabled(not error)
            # Of the server as it was saved.
            self.status_action.setEnabled(not self._new and not validate_server_url(server.get('url') or ''))
            self.log_action.setEnabled(not error)
            self.test_btn.setEnabled(not error and not testing)
        if self.problem_label.text() != problem:
            announce_label(self.problem_label, problem)
        self.problem_label.setVisible(bool(problem))
        if not builtin:
            self._show_address_problem(shown, error)
        self._show_test_result(result, error)
        # The built-in server uses HTSP too, but has no fields for it.
        htsp = not builtin and self._is_htsp(shown)
        self.port_label.setVisible(htsp)
        self.htsp_port_input.setVisible(htsp)
        dirty, retry = self._is_dirty(), self._unreachable(server)
        self.save_btn.setText("Sa&ve and Connect" if retry else "Sa&ve")
        self.save_btn.setEnabled(dirty or retry)
        self.cancel_btn.setVisible(dirty)

    def _show_address_problem(self, server, error):
        # An empty address of a new server is not a mistake yet.
        wrong = error if server.get('url') else ''
        self.url_hint.setText(wrong)
        self._form.setRowVisible(self.url_hint, bool(wrong))
        describe(self.url_input, description=wrong or URL_HINT)
        _text_color(self.url_hint, NEGATIVE_TEXT)
        if wrong and not prefers_high_contrast():
            self.url_input.setStyleSheet(
                f"QLineEdit {{ border: 1px solid {NEGATIVE_TEXT}; border-radius: 3px; padding: 2px 4px; }}"
            )
        else:
            self.url_input.setStyleSheet("")

    def _show_test_result(self, result, error):
        color, text = None, ''
        if error or result is None:
            pass
        elif result['phase'] == 'testing':
            text = "Connecting…"
        elif result['ok'] and not result['error']:
            text, color = f"Connected in {result['ms']} ms", POSITIVE_TEXT
        else:
            # The words are above the fields.
            text, color = ("Partly connected", STATUS_INVALID) if result['ok'] else ("Cannot be reached", NEGATIVE_TEXT)
        _text_color(self.test_label, color)
        if self.test_label.text() != text:
            announce_label(self.test_label, text)

    # Editing ------------------------------------------------------------------------

    def _begin_edit(self, server):
        self.draft, self._edited = dict(server), server
        # What was shown is the password of another server, or one that was left.
        self.reveal_btn.setChecked(False)
        self._fill_fields(self.draft)

    def _same_connection(self):
        """Whether the fields still say how the server is reached now, so what is known of it holds for them."""
        return not self._new and server_connection_key(self.draft) == server_connection_key(self._edited)

    def _fill_fields(self, server):
        self._loading = True
        try:
            self.name_input.setText(server.get('name') or '')
            self.url_input.setText(server.get('url') or '')
            index = self.protocol_combo.findData((server.get('protocol') or PROTOCOL_HTTP).lower())
            self.protocol_combo.setCurrentIndex(index if index >= 0 else self.protocol_combo.findData(PROTOCOL_HTTP))
            try:
                self.htsp_port_input.setValue(int(server.get('htsp_port') or 9982))
            except (TypeError, ValueError):
                self.htsp_port_input.setValue(9982)
            self.username_input.setText(server.get('username') or '')
            self.password_input.setText(server.get('password') or '')
            self.autostart.setChecked(self._saved_autostart())
        finally:
            self._loading = False

    def _saved_autostart(self):
        host = self.parent()
        return self._supervisor is not None and bool(host.config.get('builtin_autostart'))

    def _is_dirty(self):
        if self.draft is None:
            return False
        # An address completed with its port is the same address.
        if self._new or not same_server_address(self.draft.get('url'), self._edited.get('url')) or {
                k: v for k, v in self.draft.items() if v is not None and k != 'url'} != {
                k: v for k, v in self._edited.items() if v is not None and k != 'url'}:
            return True
        return False

    def edit_server(self):
        server = self._selected_server()
        if server is None:
            if self._selected_extra():
                self.direct_page.take_focus()
            elif self._selected_extra() is None:
                self.networks.take_focus()
            return
        if self.networks is not None and self.parts.currentWidget() is self.networks:
            self.networks.take_focus()
            return
        (self.autostart if server.get('builtin') else self.name_input).setFocus()

    def _autostart_toggled(self, on):
        if not self._loading:
            self.parent()._set_builtin_autostart(on)

    def _can_rename(self, server):
        return (self.networks is not None and not self._new and not server.get('builtin')
                and not self.networks.panel.is_running())

    def _rename_server(self, name):
        server = self._selected_server()
        if self._closed or server is None or name in ('', server.get('name')) or not self._can_rename(server):
            return
        server['name'] = name
        if self.draft is not None:
            # Anything else typed in the fields stays there.
            self.draft['name'] = name
            self.name_input.blockSignals(True)
            self.name_input.setText(name)
            self.name_input.blockSignals(False)
        self._emit()
        self._refresh_selected()

    def _show_notice(self, server):
        """Say on the page itself why the server does not answer, or what of it does not work."""
        result = self.test_results.get(id(server)) or {}
        if result.get('phase') == 'testing' and self._notice_of is server:
            # The words stay while it is tried again, so nothing jumps.
            self.retry_btn.setEnabled(False)
            return
        why = '' if server.get('builtin') else result.get('error') or ''
        self.retry_btn.setEnabled(True)
        self._notice_of = server if why else None
        if why:
            self.notice.say("Some things do not work" if result.get('ok') else "No connection", why)
        self.notice.setVisible(bool(why))
        if self.networks is not None:
            self.networks.panel.set_explained(bool(why) and not result.get('ok'))
            self._show_guide_line()

    def _try_again(self):
        self._test_server(self._selected_server(), asked=True)
        self.networks.panel.try_again()

    def _edit(self, key, value):
        if self._loading or self.draft is None or self.draft.get('builtin'):
            return
        if key == 'url':
            changed = not same_server_address(self.draft.get(key), value)
        else:
            changed = self.draft.get(key) != value
        self.draft[key] = value
        if changed and key != 'name':
            self.test_results.pop(id(self.draft), None)
        self._refresh_selected()

    def _normalize_address(self):
        if self.draft is None or self.draft.get('builtin'):
            return
        url = self.draft.get('url') or ''
        if url and not validate_server_url(url):
            self.url_input.setText(http_base_url(url))

    def save_edit(self):
        """Keep the draft. Returns False, with the wrong field in focus, when something is missing."""
        if self.draft is None or not (self._is_dirty() or self._unreachable(self._edited)):
            return True
        draft, server = self.draft, self._edited
        if not draft.get('builtin'):
            field = problem = None
            if not (draft.get('name') or '').strip():
                problem, field = "Give this server a name.", self.name_input
            elif validate_server_url(draft.get('url') or ''):
                problem, field = f"{validate_server_url(draft.get('url') or '')}.", self.url_input
            if field is not None:
                QMessageBox.warning(self, "Check the Server", problem)
                field.setFocus()
                return False
            draft['url'] = http_base_url(draft['url'])
        result = self.test_results.pop(id(draft), None)
        reconnect = draft.get('builtin') is not True and (
            self._unreachable(server) or server_connection_key(draft) != server_connection_key(server))
        server.clear()
        server.update(draft)
        self.draft = self._edited = None
        self._new = False
        if reconnect:
            self.test_results.pop(id(server), None)
            if result is not None and result['phase'] == 'done' and result['ok']:
                self.test_results[id(server)] = result
        self._emit()
        if reconnect and id(server) not in self.test_results:
            self._test_server(server)
        self._refresh_selected()
        return True

    def _emit(self):
        self.applied.emit([dict(server) for server in self.servers if not (self._new and server is self._edited)])
        if self.server_list.count() == len(self.servers) + len(self._extras()):
            self._show_page(stay=True)

    def _open_connection(self):
        self.parts.slide_to(self.connection_page)
        self.edit_server()

    def _close_connection(self):
        """Back to the server's page, which one that was not saved does not have."""
        if self.networks is not None and self._usable(self._selected_server()):
            self.parts.slide_to(self.networks, back=True)
            self.edit_btn.setFocus()

    def _leave_connection(self):
        """The way back asks about changes first."""
        if self._leave_edit():
            self._row = self.server_list.currentRow()
            self._refresh_selected()
            if self._usable(self._selected_server()):
                self._close_connection()
            else:
                self._show_page()

    def _save_and_leave(self):
        if self.save_edit():
            self._close_connection()

    def _cancel_and_leave(self):
        self.cancel_edit()
        self._close_connection()

    def _drop_draft(self):
        """Forget the draft. Returns whether it was a new server, whose row goes too."""
        if self.draft is None:
            return False
        self.test_results.pop(id(self.draft), None)
        new, server = self._new, self._edited
        self.draft = self._edited = None
        self._new = False
        if new:
            row = next(index for index, entry in enumerate(self.servers) if entry is server)
            self.servers.pop(row)
            self.server_list.blockSignals(True)
            self.server_list.takeItem(row)
            self.server_list.blockSignals(False)
        return new

    def cancel_edit(self):
        new = self._drop_draft()
        self._row = self.server_list.currentRow()
        self._refresh_selected()
        if new:
            self._show_page()

    def _leave_edit(self):
        """Ask about unsaved changes before something else is shown. False when the user stays."""
        if self.direct_page is not None and self.direct_page.has_changes():
            answer = self._ask_to_save(self.direct_page.page_title.text())
            if answer == QMessageBox.StandardButton.Save:
                return self.direct_page.editor.save()
            if answer != QMessageBox.StandardButton.Discard:
                return False
            self.direct_page.close_editor()
        if self.draft is None:
            return True
        if self._is_dirty():
            answer = self._ask_to_save(self.draft.get('name') or UNTITLED_SERVER)
            if answer == QMessageBox.StandardButton.Save:
                row = self.server_list.currentRow()
                if not self._save_from_elsewhere(row):
                    return False
                # The fields were filled from the saved server again.
                self._drop_draft()
                return True
            if answer != QMessageBox.StandardButton.Discard:
                return False
        self._drop_draft()
        return True

    def _ask_to_save(self, name):
        box = QMessageBox(QMessageBox.Icon.Question, "Save Changes?", f"Save the changes to {name}?",
                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                          | QMessageBox.StandardButton.Cancel, self)
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        return box.exec()

    def _save_from_elsewhere(self, row):
        """Save the draft while the list has already gone to another row."""
        self.server_list.blockSignals(True)
        self.server_list.setCurrentRow(next(i for i, entry in enumerate(self.servers) if entry is self._edited))
        saved = self.save_edit()
        if saved:
            self.server_list.setCurrentRow(row)
        self.server_list.blockSignals(False)
        return saved

    def _insert_server(self, row, server):
        self.servers.insert(row, server)
        self.server_list.blockSignals(True)
        self.server_list.insertItem(row, QListWidgetItem())
        self._sync_item(row)
        self.server_list.setCurrentRow(row)
        self.server_list.blockSignals(False)
        self._row = row
        self._begin_edit(server)
        self._new = True
        self._refresh_selected()
        self._show_page()
        self.name_input.setFocus()
        self.name_input.selectAll()

    def add_server(self):
        if not self._leave_edit():
            return
        self._insert_server(len(self.servers), {
            'name': 'New server',
            'url': '',
            'username': '',
            'password': '',
            'protocol': PROTOCOL_HTSP,
            'htsp_port': 9982,
        })

    def duplicate_server(self):
        server = self._selected_server()
        if server is None or server.get('builtin') or not self._leave_edit():
            return
        copy = dict(server)
        copy['name'] = f"{server.get('name') or UNTITLED_SERVER} (copy)"
        self._insert_server(self.server_list.currentRow() + 1, copy)

    def remove_server(self):
        server = self._selected_server()
        if self._selected_extra():
            self.direct_page.ask_remove()
        if server is None or server.get('builtin'):
            return
        if self._new:
            self.cancel_edit()
            return
        if self.networks is not None and self._usable(server):
            self.parts.setCurrentWidget(self.networks)
        self.confirm.ask(f"Remove {server.get('name') or UNTITLED_SERVER} from TVHplayer? The server itself is not changed.")

    def _remove_server(self):
        server = self._selected_server()
        self._drop_draft()
        self.test_results.pop(id(server), None)
        row = self.server_list.currentRow()
        self.servers.pop(row)
        self._emit()
        self._list_servers(row)

    # Testing -------------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        # Never so narrow that buttons are cut off, whatever the font.
        if self.networks is not None:
            # The list on the left, and the margins around the two.
            needed = self.networks.panel._list_view.minimumSizeHint().width() + self.LIST_WIDTH + 60
            self.setMinimumWidth(max(self.minimumWidth(), needed))
        if not self._initial_checks_started:
            self._initial_checks_started = True
            if self.direct_page is not None:
                self.direct_page.start()
            for server in self.servers:
                self._test_server(server)
                if server.get('builtin'):
                    self._count_channels(server)

    def test_connection(self):
        self._test_server(self._shown_server(), asked=True)

    def _test_server(self, server, asked=False):
        if server is None or server.get('builtin') or validate_server_url(server.get('url') or ''):
            return
        if self.test_results.get(id(server), {}).get('phase') == 'testing':
            return
        self._test_token += 1
        token = self._test_token
        self.test_results[id(server)] = {
            'phase': 'testing', 'token': token, 'asked': asked, 'since': time.monotonic()}
        test = ConnectionTest(server, token)
        test.done.connect(
            lambda done_token, ok, ms, error, test=test, server=server:
            self._tested(test, server, done_token, ok, ms, error)
        )
        self._tests.add(test)
        self._sync_server(server)
        test.start()
        self._refresh_selected()

    def _tested(self, test, server, token, ok, ms, error):
        self._tests.discard(test)
        current = self.test_results.get(id(server))
        known = server is self.draft or any(entry is server for entry in self.servers)
        # Ignore a result for a server that was edited or removed meanwhile.
        if self._closed or not known or not current or current.get('token') != token:
            return
        if current['asked']:
            left = SHOW_TEST_MS - int((time.monotonic() - current['since']) * 1000)
            if left > 0:
                QTimer.singleShot(left, lambda: self._tested(test, server, token, ok, ms, error))
                return
        self.test_results[id(server)] = {
            'phase': 'done', 'ok': ok, 'ms': ms, 'error': error, 'asked': current['asked']}
        if self.draft is not None and not self.draft.get('builtin') and self._same_connection():
            # The fields and the saved server are the same connection: what is found of one holds for the other.
            if server is self.draft:
                server = self._edited
                self.test_results[id(server)] = self.test_results[id(self.draft)]
            elif server is self._edited:
                self.test_results[id(self.draft)] = self.test_results[id(server)]
        self._sync_server(server)
        if server is self.draft or self._selected_server() is server:
            self._refresh_selected()
        if ok and server is not self.draft:
            self._count_channels(server)

    # The built-in server ----------------------------------------------------------------

    def _on_builtin_status(self, _status):
        for row, server in enumerate(self.servers):
            if server.get('builtin'):
                self._sync_item(row)
        server = self._selected_server()
        if server is not None and server.get('builtin'):
            # Later: the main window takes the new address on the same signal.
            QTimer.singleShot(0, self._builtin_changed)

    def _builtin_changed(self):
        server = self._selected_server()
        if server is not None and server.get('builtin') and not self._closed:
            self._refresh_selected()

    _closed = False

    def _toggle_builtin(self):
        if self._supervisor is None:
            return
        if getattr(self._supervisor, 'disabled', False):
            self._supervisor.enable_and_check()
        elif self._builtin_state() in ('starting', 'installing', 'running'):
            self._supervisor.stop()
        elif getattr(self._supervisor, 'setup_issue', None) is not None:
            self.parent().show_windows_backend_setup()
        else:
            self._supervisor.start()
        self._refresh_selected()

    # Closing ----------------------------------------------------------------------------

    def reject(self):
        if self._leave_edit() and (self.networks is None or self.networks.panel.can_close()):
            super().reject()

    def done(self, result):
        if not self._closed and self.networks is not None:
            self.networks.close_down()
            self.direct_page.stop()
        self._closed = True
        self._counting.clear()
        for test in self._tests:
            try:
                test.done.disconnect()
            except TypeError:
                pass
        self._tests.clear()
        if self._supervisor is not None:
            try:
                self._supervisor.status_changed.disconnect(self._on_builtin_status)
            except TypeError:
                pass
        super().done(result)

    def _show_log(self):
        server = self._shown_server()
        if server is None:
            return
        if server.get('builtin'):
            self.parent().show_builtin_log(dialog_parent=self)
        else:
            self.parent().show_server_log(server, dialog_parent=self)

    def _show_status(self):
        # As the main window has it: the built-in server gets its address when it starts.
        index = find_server(self._host.servers, self._selected_server())
        if index is not None:
            self._host.show_server_status(self._host.servers[index], dialog_parent=self)

    def _open_web(self):
        server = self._shown_server()
        if server is None:
            return
        if server.get('builtin'):
            self.parent().open_builtin_web()
        else:
            QDesktopServices.openUrl(QUrl(http_base_url(server['url'])))


class ServerStatusDialog(QDialog):
    """What a server is doing. ``backend`` is a connection of its own, closed with the window."""

    _closed = False

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.server = backend.server.to_dict()
        self.parent = parent
        # One request to the server at a time, off the UI thread.
        self._fetching = False
        self._fetch_again = False
        self.setWindowTitle("Server Status")
        self.resize(800, 600)
        self.setup_ui()
        
        # Update timer
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_status)
        self.update_timer.start(5000)  # Update every 5 seconds
        
        # Initial update
        self.update_status()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        self.setAccessibleName("Server Status")
        self.setAccessibleDescription(
            "Active streams, signal quality, and server information. "
            "Signal quality is written as good, fair, weak, or poor."
        )
        
        # Create tab widget
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Server status categories")
        layout.addWidget(self.tabs)
        
        # Active streams/subscriptions tab
        self.subscriptions_table = QTableWidget()
        self.subscriptions_table.setTabKeyNavigation(False)
        self.subscriptions_table.setColumnCount(5)
        self.subscriptions_table.setHorizontalHeaderLabels([
            'Channel/Peer', 
            'User', 
            'Start Time', 
            'Duration',
            'Type/Status'
        ])
        fit_table_columns(self.subscriptions_table, (0, 4))
        describe(self.subscriptions_table, "Active streams", "Connections and subscriptions, with type or status in the last column.")
        self.tabs.addTab(self.subscriptions_table, "Active Streams")
        
        # Signal Status tab (new)
        self.signal_table = QTableWidget()
        self.signal_table.setTabKeyNavigation(False)
        self.signal_table.setColumnCount(5)
        self.signal_table.setHorizontalHeaderLabels([
            'Input', 
            'Signal Strength', 
            'SNR',
            'Stream',
            'Weight'
        ])
        fit_table_columns(self.signal_table, (0, 3))
        describe(
            self.signal_table,
            "Signal status",
            "Signal and SNR values include a quality word: good, fair, weak, or poor.",
        )
        self.tabs.addTab(self.signal_table, "Signal Status")
        
        # Server info tab
        self.info_text = QTextEdit()
        self.info_text.setReadOnly(True)
        describe(self.info_text, "Server information", "Name, address, protocol, and version.")
        self.tabs.addTab(self.info_text, "Server Info")
        
        # Close button
        close_btn = QPushButton("&Close")
        close_btn.setAutoDefault(True)
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        
    @staticmethod
    def _ask_server(backend):
        """Everything the dialog shows, as ``{part: (result, error)}``; runs off the UI thread."""
        answers = {}
        for part, request in (
            ('info', backend.get_server_info),
            ('inputs', backend.get_inputs),
            ('connections', backend.get_connections),
            ('subscriptions', backend.get_subscriptions),
        ):
            try:
                answers[part] = (request(), None)
            except Exception as exc:
                answers[part] = (None, exc)
        return answers

    def update_status(self):
        """Ask the server for its status; the tabs fill when it answers.

        A slow server kept the whole app from answering while this dialog
        was open, on opening and on every refresh.
        """
        if self._fetching:
            self._fetch_again = True
            return
        self._fetching = True
        self._fetch_again = False
        call = ServerCall(self.backend, self._ask_server, self)
        call.done.connect(self._status_arrived)
        call.start()

    def _status_arrived(self, answers, error):
        self._fetching = False
        if self._closed:
            self._release()
            return
        if self._fetch_again:
            self.update_status()
            return
        if error is not None:
            print(f"Debug: Error in update_status: {error}")
            return
        self._show_status(answers)

    def _show_status(self, answers):
        def answer(part):
            result, error = answers[part]
            if error is not None:
                raise error
            return result

        try:
            # 1. Update Server Info Tab
            protocol = self.server.get('protocol', PROTOCOL_HTTP)
            server_info = "Server Information:\n\n"
            server_info += f"Name: {self.server.get('name', 'Unknown')}\n"
            server_info += f"URL: {self.server.get('url', 'Unknown')}\n"
            server_info += f"Protocol: {protocol.upper()}\n"
            if protocol == PROTOCOL_HTSP:
                server_info += f"HTSP port: {self.server.get('htsp_port', 9982)}\n"
            try:
                info = answer('info')
                server_info += f"\nServer Version: {info.version or 'Unknown'}\n"
                server_info += f"API Version: {info.api_version or 'Unknown'}\n"
                server_info += f"Server Name: {info.name or 'Unknown'}\n"
                if info.capabilities:
                    server_info += "\nCapabilities:\n"
                    for cap in info.capabilities:
                        server_info += f"- {cap}\n"
            except Exception as e:
                server_info += f"\nError fetching server info: {str(e)}\n"
            
            self.info_text.setText(server_info)

            # 2. Update Signal Status Tab
            try:
                inputs = answer('inputs') or []
                if inputs is not None:
                    
                    # Set up table with double the rows (signal and SNR on separate rows)
                    self.signal_table.setRowCount(len(inputs) * 2)
                    
                    for i, input in enumerate(inputs):
                        # Base row for this input (multiply by 2 since we're using 2 rows per input)
                        base_row = i * 2
                        
                        # Input name spans both rows
                        input_item = QTableWidgetItem(str(input.get('input', 'Unknown')))
                        self.signal_table.setItem(base_row, 0, input_item)
                        self.signal_table.setSpan(base_row, 0, 2, 1)  # Span 2 rows
                        
                        # Signal row
                        signal = input.get('signal')
                        signal_scale = input.get('signal_scale', 0)
                        if signal is not None and signal_scale > 0:
                            if signal_scale == 1:  # Relative (65535 = 100%)
                                signal_value = f"{(signal * 100 / 65535):.1f}%"
                            elif signal_scale == 2:  # Absolute (1000 = 1dB)
                                signal_value = f"{(signal / 1000):.1f} dB"
                            else:
                                signal_value = "N/A"
                        else:
                            signal_value = "N/A"
                        
                        signal_item = QTableWidgetItem(signal_value)
                        self.signal_table.setItem(base_row, 1, signal_item)
                        self.signal_table.setItem(base_row, 2, QTableWidgetItem("Signal"))
                        
                        # SNR row
                        snr = input.get('snr')
                        snr_scale = input.get('snr_scale', 0)
                        if snr is not None and snr_scale > 0:
                            if snr_scale == 1:  # Relative (65535 = 100%)
                                snr_value = f"{(snr * 100 / 65535):.1f}%"
                            elif snr_scale == 2:  # Absolute (1000 = 1dB)
                                snr_value = f"{(snr / 1000):.1f} dB"
                            else:
                                snr_value = "N/A"
                        else:
                            snr_value = "N/A"
                        
                        snr_item = QTableWidgetItem(snr_value)
                        self.signal_table.setItem(base_row + 1, 1, snr_item)
                        self.signal_table.setItem(base_row + 1, 2, QTableWidgetItem("SNR"))
                        
                        # Stream and Weight info (spans both rows)
                        self.signal_table.setItem(base_row, 3, QTableWidgetItem(str(input.get('stream', 'N/A'))))
                        self.signal_table.setItem(base_row, 4, QTableWidgetItem(str(input.get('weight', 'N/A'))))
                        self.signal_table.setSpan(base_row, 3, 2, 1)  # Span 2 rows for stream
                        self.signal_table.setSpan(base_row, 4, 2, 1)  # Span 2 rows for weight
                        
                        # Color coding for signal and SNR
                        self.color_code_cell(signal_item, signal, signal_scale, 'signal')
                        self.color_code_cell(snr_item, snr, snr_scale, 'snr')
            except Exception as e:
                print(f"Debug: Error updating signal status: {str(e)}")

            # 3. Update Active Streams Tab
            try:
                connections = answer('connections') or []
                subscriptions = answer('subscriptions') or []
                if connections is not None:
                    
                    # Calculate total rows needed (connections + subscriptions)
                    total_rows = len(connections) + len(subscriptions)
                    self.subscriptions_table.setRowCount(total_rows)
                    
                    # Add connections
                    row = 0
                    for conn in connections:
                        # Peer (IP address/hostname)
                        peer = conn.get('peer', 'Unknown')
                        self.subscriptions_table.setItem(row, 0, QTableWidgetItem(str(peer)))
                        self.subscriptions_table.setItem(row, 1, QTableWidgetItem(str(conn.get('user', 'N/A'))))
                        
                        # Start time
                        start = datetime.fromtimestamp(conn.get('started', 0)).strftime('%H:%M:%S')
                        self.subscriptions_table.setItem(row, 2, QTableWidgetItem(start))
                        
                        # Duration
                        duration = int(time.time() - conn.get('started', 0))
                        hours = duration // 3600
                        minutes = (duration % 3600) // 60
                        seconds = duration % 60
                        duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                        self.subscriptions_table.setItem(row, 3, QTableWidgetItem(duration_str))
                        
                        # Type/Status
                        self.subscriptions_table.setItem(row, 4, QTableWidgetItem("Connection"))
                        
                        row += 1
                    
                    # Add subscriptions
                    for sub in subscriptions:
                        # Channel/Service name
                        channel = sub.get('channel', 'Unknown')
                        if isinstance(channel, dict):
                            channel = channel.get('name', 'Unknown')
                        self.subscriptions_table.setItem(row, 0, QTableWidgetItem(str(channel)))
                        self.subscriptions_table.setItem(row, 1, QTableWidgetItem(str(sub.get('username', 'N/A'))))
                        
                        # Start time
                        start = datetime.fromtimestamp(sub.get('start', 0)).strftime('%H:%M:%S')
                        self.subscriptions_table.setItem(row, 2, QTableWidgetItem(start))
                        
                        # Duration
                        duration = int(time.time() - sub.get('start', 0))
                        hours = duration // 3600
                        minutes = (duration % 3600) // 60
                        seconds = duration % 60
                        duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                        self.subscriptions_table.setItem(row, 3, QTableWidgetItem(duration_str))
                        
                        # Type/Status
                        status = f"Subscription ({sub.get('state', 'Unknown')})"
                        self.subscriptions_table.setItem(row, 4, QTableWidgetItem(status))
                        
                        row += 1

            except Exception as e:
                print(f"Debug: Error fetching connections/subscriptions: {str(e)}")

        except Exception as e:
            print(f"Debug: Error in update_status: {str(e)}")
            print(f"Debug: Traceback: {traceback.format_exc()}")

    def color_code_cell(self, item, value, scale, type='signal'):
        """Color a signal cell and add a quality word so color is not the only cue."""
        if value is None or scale <= 0:
            return
        if scale == 1:
            quality = (value * 100 / 65535)
        elif type == 'signal':
            quality = min(100, max(0, (value / 1000 + 15) * 6.67))
        else:
            quality = min(100, max(0, (value / 1000 - 10) * 10))

        phrase = quality_phrase(quality)
        reading = f"{item.text()} ({phrase})"
        item.setText(reading)
        kind = "Signal" if type == "signal" else "SNR"
        set_item_access(item, reading, f"{kind} quality is {phrase}")
        if prefers_high_contrast():
            return
        background, foreground = quality_colors(quality)
        item.setBackground(background)
        item.setForeground(foreground)
    
    def done(self, result):
        # The Close button comes here too, and not to closeEvent.
        if not self._closed:
            self._closed = True
            self.update_timer.stop()
            if not self._fetching:
                self._release()
            # Otherwise when the answer is in: a request on a closed connection would open it again.
        super().done(result)

    def _release(self):
        # Not in the GUI thread: a connection can wait for the network when it ends.
        threading.Thread(target=self.backend.close, name='status-close', daemon=True).start()
        self.deleteLater()


# Dot colours for tuner reception; the words beside them say the same.
SIGNAL_COLORS = {
    SIGNAL_GOOD: QColor('#22c55e'),
    SIGNAL_FAIR: QColor('#eab308'),
    '': QColor('#ef4444'),
}


class IdleSplash(QWidget):
    """Logo on the black player, and a line under it while a Cast device is playing."""

    LOGO_SIZE = 240
    LOGO_SMALLEST = 48

    def __init__(self, logo_path, parent=None):
        super().__init__(parent)
        self.setObjectName('idle_splash')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        logo = Path(logo_path).as_posix()
        self.setStyleSheet(
            "#idle_splash { background-color: black; }"
            "#idle_logo {"
            "background-color: transparent;"
            f"border-image: url(\"{logo}\") 0 0 0 0 stretch stretch;"
            "}"
            "#idle_cast_caption {"
            "color: rgba(255, 255, 255, 230);"
            "background: transparent;"
            "font-size: 11pt;"
            "}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addStretch(1)
        self.logo = QLabel(self)
        self.logo.setObjectName('idle_logo')
        self.logo.setFixedSize(self.LOGO_SIZE, self.LOGO_SIZE)
        self.logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignHCenter)
        self.caption = QLabel(self)
        self.caption.setObjectName('idle_cast_caption')
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.caption.setWordWrap(True)
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.caption.hide()
        layout.addWidget(self.caption)
        layout.addStretch(1)
        self.clear_caption()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_logo()

    def _fit_logo(self):
        """The logo shrinks with a narrow or short player, down to a small icon."""
        margins = self.layout().contentsMargins()
        room_w = self.width() - margins.left() - margins.right()
        room_h = self.height() - margins.top() - margins.bottom()
        if not self.caption.isHidden():
            room_h -= self.caption.sizeHint().height() + self.layout().spacing()
        side = max(self.LOGO_SMALLEST, min(self.LOGO_SIZE, room_w, room_h))
        if side != self.logo.width():
            self.logo.setFixedSize(side, side)

    def set_playing_on(self, name):
        text = f"Playing on {name}" if name else "Playing on Chromecast"
        self.caption.setText(text)
        self.caption.show()
        self._fit_logo()
        describe(self, text, "The channel is playing on this Chromecast.")

    def clear_caption(self):
        self.caption.hide()
        self.caption.clear()
        describe(self, "Nothing playing", "TVHplayer logo, shown when nothing is playing")


def _same_groups(old, new):
    """Whether a channel's update leaves it in the same groups, as group counts see them."""
    if old is None or new is None:
        return old is new
    return (old.uuid == new.uuid and old.htsp_id == new.htsp_id
            and list(old.tag_ids) == list(new.tag_ids))


class PlaybackSpinner(QWidget):
    """Ring drawn over the player until the first picture arrives.

    When the channel fails, it stays up without the ring to show why.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self._caption = STARTING
        self._signal_level = ''
        self._signal_words = ''
        self._problem = ''
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("background-color: black;")
        self.hide()

    def set_caption(self, text):
        self._caption = text or STARTING
        self._update_accessible_name()
        self.update()

    def set_signal(self, level, words):
        """Tuner reception under the caption: a coloured dot and words, or nothing."""
        self._signal_level = level or ''
        self._signal_words = words or ''
        self._update_accessible_name()
        self.update()

    def show_problem(self, text):
        """Show why the channel did not start or stopped, until the next start or stop."""
        self._problem = text
        self._timer.stop()
        spinner_debug.stopped()
        self.setAccessibleName(text)
        self.show()
        self.raise_()
        self.update()

    def showing_problem(self):
        return bool(self._problem)

    def _update_accessible_name(self):
        name = self._caption
        if self._signal_words:
            name = f"{name} {self._signal_words}"
        self.setAccessibleName(name)

    def set_running(self, running):
        self._problem = ''
        if running:
            if not self._timer.isActive():
                self._timer.start()
                spinner_debug.started()
            self.show()
            self.raise_()
        else:
            self._timer.stop()
            spinner_debug.stopped()
            self.hide()

    def _ring(self):
        """The ring's square and line width for the current size."""
        span = min(self.width(), self.height())
        diameter = max(36, min(72, span // 6 if span else 36))
        rect = QRectF(
            (self.width() - diameter) / 2,
            (self.height() - diameter) / 2,
            diameter,
            diameter,
        )
        return rect, max(4, diameter // 10)

    def _advance(self):
        spinner_debug.tick()
        self._angle = (self._angle + 8) % 360
        # Only the ring moves: repainting the whole player area each tick is
        # wasted work on a large or fullscreen window.
        rect, thickness = self._ring()
        self.update(rect.adjusted(-thickness, -thickness, thickness, thickness).toAlignedRect())

    def paintEvent(self, _event):
        started = time.perf_counter()
        self._paint()
        spinner_debug.painted(time.perf_counter() - started)

    def _paint(self):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(0, 0, 0))
        if self._problem:
            painter.setPen(QColor(255, 255, 255, 230))
            font = painter.font()
            font.setPointSize(11)
            painter.setFont(font)
            painter.drawText(
                QRectF(16, 0, max(0, self.width() - 32), self.height()),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._problem,
            )
            painter.end()
            return
        rect, thickness = self._ring()
        track = QPen(QColor(255, 255, 255, 50), thickness)
        track.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track)
        painter.drawEllipse(rect)
        arc = QPen(QColor(255, 255, 255, 235), thickness)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc)
        painter.drawArc(rect, int(-self._angle * 16), int(110 * 16))
        painter.setPen(QColor(255, 255, 255, 230))
        font = painter.font()
        font.setPointSize(11)
        painter.setFont(font)
        caption = QRectF(16, rect.bottom() + 12, max(0, self.width() - 32), 48)
        painter.drawText(
            caption,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            self._caption,
        )
        if self._signal_words:
            self._paint_signal(painter, caption.top() + painter.fontMetrics().lineSpacing() * 2)
        painter.end()

    def _paint_signal(self, painter, top):
        metrics = painter.fontMetrics()
        dot = metrics.height() * 0.6
        gap = dot * 0.6
        width = min(metrics.horizontalAdvance(self._signal_words), max(0, self.width() - 32 - dot - gap))
        left = (self.width() - (dot + gap + width)) / 2
        color = SIGNAL_COLORS.get(self._signal_level, SIGNAL_COLORS[''])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(left, top + (metrics.height() - dot) / 2, dot, dot))
        painter.setPen(QColor(255, 255, 255, 230))
        text = metrics.elidedText(self._signal_words, Qt.TextElideMode.ElideRight, int(width))
        painter.drawText(QRectF(left + dot + gap, top, width + 1, metrics.height()), Qt.AlignmentFlag.AlignLeft, text)


class ServerPicker(QComboBox):
    """The sources to choose from, with Manage TV Sources under them while the list is open.

    That row is no server. It is there only in the open list, so the arrow
    keys and the wheel never come upon it, and it is not counted as one.
    """

    manage_requested = pyqtSignal()
    MANAGE = object()
    # The icon and the type of a source.
    ICON_NAME, KIND = Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2

    def __init__(self, icons_dir=''):
        super().__init__()
        self._icons_dir = Path(icons_dir)
        self._opened_at = 0.0
        self.view().viewport().installEventFilter(self)
        self.view().installEventFilter(self)

    def add_source(self, name, icon, kind):
        """Add a source with the icon of its type. ``kind`` is the type in words."""
        self.addItem(name)
        row = self.count() - 1
        self.setItemData(row, icon, self.ICON_NAME)
        self.setItemData(row, kind, self.KIND)
        self.setItemIcon(row, self._icon(icon))
        self.setItemData(row, kind, Qt.ItemDataRole.ToolTipRole)
        self._say_type(row)

    def rename_source(self, row, name):
        self.setItemText(row, name)
        self._say_type(row)

    def _say_type(self, row):
        self.setItemData(row, f"{self.itemText(row)}, {self.itemData(row, self.KIND)}", Qt.ItemDataRole.AccessibleTextRole)

    def _icon(self, name):
        path, palette = str(self._icons_dir / SOURCE_ICONS[name]), self.palette()
        icon = file_icon(path, palette.color(QPalette.ColorRole.Text).name(), 16)
        # On the row under the pointer, whose text changes color too.
        chosen = file_icon(path, palette.color(QPalette.ColorRole.HighlightedText).name(), 16, recolor=LOGO_BLUE)
        for mode in (QIcon.Mode.Selected, QIcon.Mode.Active):
            icon.addPixmap(chosen.pixmap(QSize(16, 16)), mode)
        return icon

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            for row in range(self.count()):
                name = self.itemData(row, self.ICON_NAME)
                if name:
                    self.setItemIcon(row, self._icon(name))

    def showPopup(self):
        self._drop_extra()
        chosen = self.currentIndex()
        blocked = self.blockSignals(True)
        if self.count():
            self.insertSeparator(self.count())
            self.setItemData(self.count() - 1, self.MANAGE)
        self.addItem("Manage TV Sources…", self.MANAGE)
        # Qt chooses the first row that comes into an empty list.
        self.setCurrentIndex(chosen)
        self.blockSignals(blocked)
        self._opened_at = time.monotonic()
        super().showPopup()
        if not self.view().isVisible():
            # A list drawn by the system has already closed again.
            self._drop_extra()

    def hidePopup(self):
        super().hidePopup()
        self._drop_extra()

    def _drop_extra(self):
        blocked = self.blockSignals(True)
        while self.count() and self.itemData(self.count() - 1) is self.MANAGE:
            self.removeItem(self.count() - 1)
        self.blockSignals(blocked)

    def _on_manage(self, index):
        return index.isValid() and index.row() == self.count() - 1 and self.itemData(index.row()) is self.MANAGE

    def eventFilter(self, watched, event):
        view = self.view()
        chosen = None
        if watched is view.viewport() and event.type() == QEvent.Type.MouseButtonRelease:
            # As Qt does for the servers: the click that opened the list chooses nothing.
            if time.monotonic() - self._opened_at > QApplication.doubleClickInterval() / 1000:
                chosen = view.indexAt(event.position().toPoint())
        elif watched is view and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Select, Qt.Key.Key_Space):
            chosen = view.currentIndex()
            if event.type() == QEvent.Type.ShortcutOverride and self._on_manage(chosen):
                # Qt would close the list here and choose the server left at the
                # end of it. The key press that follows opens the window.
                event.accept()
                return True
        if chosen is not None and self._on_manage(chosen):
            self.hidePopup()
            # After the list is gone: the window opened then waits for its own events.
            QTimer.singleShot(0, self.manage_requested.emit)
            return True
        return super().eventFilter(watched, event)


class BusyRing(QWidget):
    """Small spinning ring in the theme's text color. It only turns while shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self.setFixedSize(36, 36)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def showEvent(self, event):
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self):
        self._angle = (self._angle + 8) % 360
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        thickness = 4
        rect = QRectF(self.rect()).adjusted(thickness, thickness, -thickness, -thickness)
        color = self.palette().color(QPalette.ColorRole.WindowText)
        track = QColor(color)
        track.setAlpha(50)
        pen = QPen(track, thickness)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawEllipse(rect)
        pen.setColor(color)
        painter.setPen(pen)
        painter.drawArc(rect, int(-self._angle * 16), int(110 * 16))
        painter.end()


class ChannelListState(QWidget):
    """Shown in place of the channel list while it loads, when it is empty, or when loading failed."""

    retry = pyqtSignal()
    setup_action = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addStretch(1)
        self.ring = BusyRing(self)
        layout.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.message)
        try:
            from .windows_setup_checks import WindowsSetupChecks
        except ImportError:
            from windows_setup_checks import WindowsSetupChecks
        self.checklist = WindowsSetupChecks(self)
        self.checklist.action_requested.connect(self.setup_action)
        self.checklist.hide()
        layout.addWidget(self.checklist)
        self.add_btn = QPushButton("&Add TV Source…", self)
        explain(self.add_btn, "Open a playlist or add channels to a TVHeadend server")
        self.add_btn.hide()
        layout.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self.retry_btn = QPushButton("&Retry", self)
        self.retry_btn.clicked.connect(self.retry)
        explain(self.retry_btn, "Try to load the channel list again")
        layout.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(2)

    def show_state(self, text, busy=False, retry=False):
        self.checklist.hide()
        self.add_btn.hide()
        self.ring.setVisible(busy)
        self.retry_btn.setVisible(retry)
        announce_label(self.message, text)


class ChannelFetch(QObject):
    """Load a source's channels and what is shown beside them, off the UI thread.

    It opens its own session, so it never shares a connection with the window
    while it runs. After loaded, ``session`` is open, for a server already in
    sync with it; the window takes it over or closes it. Exactly one of loaded
    or failed is emitted.
    """

    loaded = pyqtSignal(dict)
    failed = pyqtSignal(str)
    progress = pyqtSignal(str)

    def __init__(self, server, kinds=False, now_next=False, open_backend=create_backend, parent=None, session=None):
        super().__init__(parent)
        self.server = dict(server)
        self.key = server_key(self.server)
        self._now_next = now_next
        self.session = session or ServerSession(self.server, open_backend, services=kinds)
        self._thread = threading.Thread(target=self._run, name='channel-fetch', daemon=True)

    @property
    def backend(self):
        """The server connection, or None before it is open and for other sources."""
        return getattr(self.session, 'backend', None)

    @backend.setter
    def backend(self, backend):
        self.session.backend = backend

    def start(self):
        self._thread.start()

    def cancel(self):
        self._close_session()

    def _close_session(self):
        try:
            self.session.close()
        except Exception as e:
            print(f"Debug: Could not close a source: {e}")

    def _run(self):
        try:
            loaded = self.session.load(self.progress.emit)
            catalog = loaded if isinstance(loaded, CatalogSnapshot) else None
            result = {
                'channels': catalog.first if catalog else loaded.channels,
                'tags': loaded.tags,
                'services': [] if catalog else loaded.services,
                # Read after the list shows, from what is on now. The event
                # each HTSP channel points at can be days old when no newer
                # programme came in. None keeps what a reload showed before.
                'now_next': {},
                'catalog': catalog,
            }
            if self._now_next and result['channels']:
                result['now_next'] = None
        except Exception as e:
            print(f"Debug: Could not fetch channels: {e}")
            self._close_session()
            try:
                self.failed.emit(str(e) or type(e).__name__)
            except RuntimeError:
                pass
            return
        try:
            self.loaded.emit(result)
        except RuntimeError:
            self._close_session()


class NowNextFetch(QObject):
    """Fetch what is on now and next for the channel list, off the UI thread.

    On the UI thread, a new HTSP connection waited for every channel of a big
    list before it could ask, freezing the window for seconds. ``done`` carries
    the server key and the result, or None when it could not be read.
    """

    done = pyqtSignal(str, object)

    def __init__(self, server, channels, open_backend=create_backend, parent=None):
        super().__init__(parent)
        self.server = dict(server)
        self.key = server_key(self.server)
        self._channels = list(channels)
        self._open_backend = open_backend
        self._thread = threading.Thread(target=self._run, name='now-next', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = None
        backend = None
        try:
            backend = self._open_backend(self.server)
            # Refresh directly from the current EPG grid. For HTSP this avoids
            # enableAsyncMetadata and a full channel sync every two minutes.
            live = getattr(backend, 'get_now_next_live', None)
            result = live(self._channels) if live is not None else backend.get_now_next(self._channels)
        except Exception as e:
            print(f"Debug: Could not refresh now and next: {e}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(self.key, result)
        except RuntimeError:
            # The window closed while this was on its way.
            pass


# Logo references that name a picon file on this computer instead of a server image.
PICON_PREFIX = 'picon:'


class PiconJob(QObject):
    """Read the picon folder, or download a new pack into it first, off the UI thread.

    ``finished`` carries the PiconIndex, or None and an error message.
    """

    progress = pyqtSignal(int, int)
    finished = pyqtSignal(object, str)

    def __init__(self, folder, style=None, parent=None):
        super().__init__(parent)
        self.folder = Path(folder)
        self.style = style
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run, name='picons', daemon=True)

    def start(self):
        self._thread.start()

    def cancel(self):
        self._cancelled.set()

    def is_download(self):
        return self.style is not None

    def _run(self):
        index, error = None, ''
        try:
            if self.style is not None:
                download_pack(
                    self.folder, self.style,
                    progress=lambda done, total: self.progress.emit(done, total),
                    cancelled=self._cancelled.is_set,
                )
            index = PiconIndex(self.folder)
        except InterruptedError:
            error = 'Cancelled.'
        except Exception as exc:
            error = dns_problem(exc) or str(exc) or type(exc).__name__
        try:
            self.finished.emit(index, error)
        except RuntimeError:
            pass


class TunerUseFetch(QObject):
    """Read how many tuners a server has and which mux each channel needs, off the UI thread."""

    done = pyqtSignal(str, object)

    def __init__(self, server, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self.key = server_key(self._server)
        self._thread = threading.Thread(target=self._run, name='tuner-use', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        use = None
        try:
            with TvhAdmin(self._server) as admin:
                use = read_tuner_use(admin)
        except Exception as exc:
            # Without admin rights there is nothing to compare; no warnings for this server.
            print(f"Debug: Could not read the server's tuners: {exc}")
        try:
            self.done.emit(self.key, use)
        except RuntimeError:
            pass


class DvrChange(QObject):
    """Stop or cancel recordings on a server, off the UI thread, over a connection of its own."""

    # Result of the change or None, error or None.
    done = pyqtSignal(object, object)

    def __init__(self, server, change, open_backend=create_backend, parent=None):
        super().__init__(parent)
        self._server = server
        self._change = change
        self._open_backend = open_backend
        self._thread = threading.Thread(target=self._run, name='dvr-change', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = error = None
        backend = None
        try:
            backend = self._open_backend(self._server)
            result = self._change(backend)
        except Exception as exc:
            error = exc
            print(f"Debug: Recording change failed: {exc}")
            print(f"Debug: Traceback: {traceback.format_exc()}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(result, error)
        except RuntimeError:
            # The window closed while the server was answering.
            pass


class ServerCall(QObject):
    """One request to the window's server connection, off the UI thread.

    A server that is slow or gone kept the whole window from answering for
    as long as the request took, up to the network timeout.
    """

    # Result of the request or None, error or None.
    done = pyqtSignal(object, object)

    def __init__(self, backend, request, parent=None):
        super().__init__(parent)
        self._backend = backend
        self._request = request
        self._thread = threading.Thread(target=self._run, name='server-call', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = error = None
        try:
            result = self._request(self._backend)
        except Exception as exc:
            error = exc
            print(f"Debug: Server request failed: {exc}")
        try:
            self.done.emit(result, error)
        except RuntimeError:
            # The window closed while the server was answering.
            pass


# Tvheadend's highest recording priority.
PRIORITY_IMPORTANT = 0


class RecordingConflictDialog(QDialog):
    """Recordings that overlap on more muxes than the server has tuners; pick the one to keep."""

    def __init__(self, entries, tuners, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Not Enough Tuners")
        self.setAccessibleName("Not enough tuners")
        self.entries = list(entries)
        layout = QVBoxLayout(self)
        tuner_words = "1 tuner" if tuners == 1 else f"{tuners} tuners"
        intro = QLabel(
            f"These recordings overlap, and the server has only {tuner_words} for them. "
            "The server records the most important ones; the others will fail.\n\n"
            "Choose the recording that must not be missed:"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.list = QListWidget()
        self.list.setAccessibleName("Overlapping recordings")
        for entry in self.entries:
            start = datetime.fromtimestamp(entry.start)
            stop = datetime.fromtimestamp(entry.start + entry.duration)
            self.list.addItem(
                f"{entry.title} on {entry.channel_name}, {start:%a %H:%M}–{stop:%H:%M}"
            )
        self.list.setCurrentRow(0)
        intro.setBuddy(self.list)
        layout.addWidget(self.list)
        buttons = QDialogButtonBox()
        self.keep_button = buttons.addButton("&Record This One First", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("&Leave as Is", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self):
        row = self.list.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) else None


class ChannelEditJob(QObject):
    """Run one channel change on the server, off the UI thread. Emits ``done`` with an error or ''."""

    done = pyqtSignal(str)

    def __init__(self, server, change, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._change = change
        self._thread = threading.Thread(target=self._run, name='channel-edit', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        error = ''
        try:
            with TvhAdmin(self._server) as admin:
                self._change(ChannelEditor(admin))
        except TvhAuthError:
            error = "This server's login is not allowed to change channels."
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(error)
        except RuntimeError:
            pass


class RetestJob(QObject):
    """Have the server test one playlist channel's stream again, off the UI thread.

    ``done`` carries the verdict ('working', 'failed', 'untested', 'checking',
    or '' on error), an error message, and the playlist source as saved.
    """

    done = pyqtSignal(str, str, object)

    def __init__(self, server, source, key, hide, channel_uuid, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self.source = source
        self._key = key
        self._hide = hide
        self._channel = channel_uuid
        self._thread = threading.Thread(target=self._run, name='channel-retest', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        status, error = '', ''
        try:
            with TvhAdmin(self._server) as admin:
                status = retest_entry(admin, self.source, self._key, hide=self._hide, channel=self._channel)
        except TvhAuthError:
            error = "This server's login is not allowed to test channels."
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(status, error, self.source.to_dict())
        except RuntimeError:
            pass


class UpdateCheck(QObject):
    """Ask GitHub for the latest release, off the UI thread.

    ``done`` carries the Release, or None and an error message.
    """

    done = pyqtSignal(object, str)

    def __init__(self, current_version, fetch=fetch_latest, parent=None):
        super().__init__(parent)
        self._current = current_version
        self._fetch = fetch
        self._thread = threading.Thread(target=self._run, name='update-check', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        release, error = None, ''
        try:
            release = self._fetch(self._current)
        except UpdateCheckError as e:
            error = str(e)
        except Exception as e:
            error = f'Unexpected error: {e}'
        try:
            self.done.emit(release, error)
        except RuntimeError:
            # The window closed while this was on its way.
            pass


class StartWatch(QObject):
    """Follow the server's status for a channel that is starting, off the UI thread.

    It uses its own backend connection, so it never shares one with the window.
    """

    caption = pyqtSignal(str)
    # Tuner reception as (level, words); empty when the source gives no reading, as IPTV does.
    signal = pyqtSignal(str, str)
    give_up = pyqtSignal()

    def __init__(self, server, channel_name, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._name = channel_name
        # Which start it follows, as (play generation, channel), set by the window.
        self.start_of = None
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, name='start-watch', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stopped.set()

    def _run(self):
        backend = None
        started = time.monotonic()
        retried = False
        last = None
        last_signal = None
        try:
            backend = create_backend(self._server)
            while not self._stopped.is_set():
                try:
                    subscription = find_subscription(backend.get_subscriptions(), self._name)
                except Exception:
                    subscription = None
                report = None
                if subscription is not None and not receiving(subscription):
                    try:
                        report = signal_report(find_tuner(subscription, backend.get_inputs()))
                    except Exception:
                        report = None
                retried = retried or (subscription is not None and subscription.state == 'Bad')
                text, done = starting_caption(subscription, time.monotonic() - started, retried)
                if self._stopped.is_set():
                    break
                if text != last:
                    last = text
                    self.caption.emit(text)
                if report != last_signal:
                    last_signal = report
                    self.signal.emit(*(report or ('', '')))
                if done:
                    self.give_up.emit()
                    break
                self._stopped.wait(1.0)
        except Exception as exc:
            print(f"Debug: Start status unavailable: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass


class ServerLogWatch(QObject):
    """Read a remote server's live log off the UI thread."""

    lines = pyqtSignal(list)
    # Text for the note above the log; empty when there is nothing to say.
    note = pyqtSignal(str)

    RETRY_SECONDS = 5

    def __init__(self, server):
        super().__init__()
        self._server = dict(server)
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, name='server-log', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stopped.set()

    def _run(self):
        feed = None
        try:
            feed = ServerLogFeed(self._server)
            failing = False
            while not self._stopped.is_set():
                try:
                    poll = feed.poll()
                except TvhAuthError:
                    if self._stopped.is_set():
                        break
                    self.note.emit(
                        "The server did not accept this sign-in. "
                        "Check the username and password in the server settings."
                    )
                    break
                except Exception as exc:
                    if self._stopped.is_set():
                        break
                    if not failing:
                        print(f"Debug: Server log unavailable: {exc}")
                    failing = True
                    self.note.emit("Cannot reach the server. Trying again every few seconds.")
                    self._stopped.wait(self.RETRY_SECONDS)
                    continue
                if self._stopped.is_set():
                    break
                if poll.admin is False:
                    self.note.emit(
                        "This account is not an administrator on the server, and "
                        "Tvheadend only sends its log to administrators. "
                        "Sign in with an admin account in the server settings to see it."
                    )
                    break
                if poll.admin or failing:
                    failing = False
                    self.note.emit("")
                if poll.lines:
                    for line in poll.lines:
                        report_server_line(line)
                    self.lines.emit(poll.lines)
        except Exception as exc:
            if not self._stopped.is_set():
                self.note.emit(f"Cannot show this server's log: {exc}")
        finally:
            if feed is not None:
                feed.close()


class BuiltinLogDialog(QDialog):
    """Retained built-in log followed by live process output."""

    def __init__(self, supervisor, parent=None):
        super().__init__(parent)
        self._supervisor = supervisor
        self.setWindowTitle("Built-in server log")
        layout = QVBoxLayout(self)
        where = QLabel(f"The full log is saved in {log_dir() / SERVER_LOG}")
        where.setWordWrap(True)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(where)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setPlaceholderText("No log yet.")
        describe(self.view, "Built-in server log", "Live log messages, newest at the bottom")
        layout.addWidget(self.view)
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        self.resize(640, 360)
        if supervisor is not None:
            self.add_output(supervisor.log_text())
            supervisor.log_output.connect(self.add_output)
            self.finished.connect(self._stop_updates)

    def add_output(self, text):
        bar = self.view.verticalScrollBar()
        position = bar.value()
        at_end = position == bar.maximum()
        previous_blocks = self.view.document().blockCount()
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        if at_end:
            bar.setValue(bar.maximum())
        else:
            removed = max(0, previous_blocks + text.count('\n') - self.view.document().blockCount())
            bar.setValue(max(0, position - removed))

    def _stop_updates(self):
        if self._supervisor is not None:
            self._supervisor.log_output.disconnect(self.add_output)
            self._supervisor = None


class ServerLogDialog(QDialog):
    """A remote server's live log, from when the window opens until it closes."""

    def __init__(self, server, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Server log: {server.get('name') or server.get('url')}")
        layout = QVBoxLayout(self)
        about = QLabel(
            "Messages appear here as the server logs them, starting when this window opened."
        )
        about.setWordWrap(True)
        layout.addWidget(about)
        self.note = QLabel("Connecting…")
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.note)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        describe(self.view, "Server log", "Log messages from the server, newest at the bottom")
        layout.addWidget(self.view)
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        self.resize(760, 420)

        self._watch = ServerLogWatch(server)
        self._watch.note.connect(self.show_note)
        self._watch.lines.connect(self.add_lines)
        self.finished.connect(self._stop_watch)
        self._watch.start()

    def show_note(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def add_lines(self, lines):
        bar = self.view.verticalScrollBar()
        at_end = bar.value() == bar.maximum()
        for line in lines:
            self.view.appendPlainText(line)
        if at_end:
            bar.setValue(bar.maximum())

    def _stop_watch(self):
        self._watch.stop()
        self._watch.note.disconnect(self.show_note)
        self._watch.lines.disconnect(self.add_lines)


# The environment as the app was started (before any Qt platform tweaks).
LAUNCH_ENVIRON = {}


class TVHeadendClient(QMainWindow):
    # DVR entries of the built-in server, read in the background while another server is selected.
    _builtin_entries_read = pyqtSignal(object)
    # A LocalJob whose file is complete; sent from the thread that waited for it.
    _local_job_finished = pyqtSignal(object)
    # Player callbacks. The engine calls from its own threads; a signal runs them on this one.
    _player_callback = pyqtSignal(object)

    def __init__(self, start_hidden=False):
        super().__init__()
        self.engine = 'mpv'
        self.setup_paths()
        # Windows and macOS take the title bar, taskbar and Dock icon from the window;
        # Linux desktops take it from the desktop file, an AppImage without one from here.
        icon_name = 'tvhplayer-windows.svg' if sys.platform == 'win32' else 'tvhplayer.svg'
        app_icon = QIcon(str(self.icons_dir / icon_name))
        if not app_icon.isNull():
            QApplication.instance().setWindowIcon(app_icon)
            self.setWindowIcon(app_icon)
        self.config_store = ConfigStore()
        self.config_file = str(self.config_store.path)
        self.config_dir = str(self.config_store.path.parent)
        self.config = self.config_store.data
        print(f"Debug: Config file location: {self.config_file}")
        print(
            f"Debug: Config has {len(self.config.get('servers') or [])} servers and "
            f"{len(self.config.get('playlists') or [])} playlists"
        )
        print("Debug: Initializing TVHeadendClient")
        
        # Initialize fullscreen state        
        # Rest of initialization code...


        # Set window title and geometry from config
        self.setWindowTitle("TVHplayer")
        app = QApplication.instance()
        if app is not None:
            app.setApplicationName("TVHplayer")
            app.setApplicationDisplayName("TVHplayer")
            if not app.desktopFileName():
                app.setDesktopFileName("io.github.mfat.tvhplayer")
        geometry = self.config['window_geometry']
        saved_placement = self.config.get('window_placement')

        # Initialize servers from config. Without a packaged Tvheadend there is no built-in entry.
        self._direct_sources = [PlaylistSource.from_dict(raw) for raw in self.config.get('direct_playlists') or []
                                if isinstance(raw, dict) and raw.get('location')]
        # A paged channel list and the session that resolves its streams.
        # None for a server, whose connection is _backend.
        self._catalog = None
        self._session = None
        self._refresh_direct = False
        self.direct = DirectFeatures(self)
        self.direct.accounts_changed(self._direct_sources)
        self.server_guide = ServerGuide(self, self.direct.epg, self.direct.workers)
        self._builtin_binary = find_bundled_binary() if platform_supports_builtin() and not windows_backend_enabled() else None
        self.servers = ensure_builtin_server(
            self.config_store.servers,
            self.config['builtin_http_port'],
            self.config['builtin_htsp_port'],
            available=self._builtin_binary is not None or windows_backend_enabled(),
        )
        self._backend = None
        self._backend_key = None
        # Stops and cancels go over a connection of their own, off the UI thread.
        self.open_backend = create_backend
        self._dvr_changes = set()
        self._server_calls = set()
        # Counts channel changes, so a stream address that arrives late for
        # a channel no longer wanted is dropped.
        self._play_generation = 0
        self._pending_play_row = None
        # The channel to jump to in a paged list, the request for its row, and the row once known.
        self._jump = None
        # The channel to step from in a paged list, the request for its row, and how many rows to step.
        self._adjacent = None
        # Play generation whose stream address has not arrived yet.
        self._resolving = None
        self._stopping_recording = False
        # A server recording being set up: the server is asked, or the length chosen.
        self._asking_to_record = False
        # Channels whose recording to this computer is being set up.
        self._starting_local = set()
        self._busy_playlists = set()
        # Background playlist jobs until they end; those not started yet wait their turn.
        self._playlist_jobs = []
        self._waiting_playlist_jobs = []
        # Guide updates for servers on this computer, one per server.
        self._guide_jobs = {}
        # A server that just started, waiting for the channel list before its guide loads.
        self._guide_waiting = None
        self._guide_timer = QTimer(self)
        self._guide_timer.timeout.connect(self._update_due_guides)
        self._guide_timer.start(GUIDE_CHECK_MS)
        self._started_at = time.time()
        # source_key -> time.monotonic() before which an automatic update is not tried again.
        self._playlist_retry = {}
        # The same for asking a provider about an account, and the question under way.
        self._account_retry = {}
        self._account_task = None
        self._playlist_update_timer = QTimer(self)
        self._playlist_update_timer.timeout.connect(self._update_due_playlist)
        self._playlist_update_timer.timeout.connect(self._ask_due_account)
        self._playlist_update_timer.timeout.connect(self._show_playlist_warning)
        self._playlist_update_timer.start(PLAYLIST_CHECK_MS)
        self._closing = False
        self.background = BackgroundMode(self)
        self.background.hidden = start_hidden
        self._settings_dialog = None
        # A playlist check shows and hides channels for hours; reload the list at most this often.
        self._channel_reload_timer = QTimer(self)
        self._channel_reload_timer.setSingleShot(True)
        self._channel_reload_timer.timeout.connect(self._reload_changed_channels)
        # Channel uuid -> (playlist location, entry key) of channels that failed
        # the server's stream test. Worked out from the saved verdicts only,
        # well after the list is on screen, so it never slows a start.
        self._failed_channels = {}
        self._failed_marks_for = None
        # Goes up whenever the saved playlists change.
        self._playlists_revision = 0
        self._failed_marks_timer = QTimer(self)
        self._failed_marks_timer.setSingleShot(True)
        self._failed_marks_timer.setInterval(FAILED_MARKS_DELAY_MS)
        self._failed_marks_timer.timeout.connect(self._mark_failed_channels)
        self._last_channel_reload = 0.0
        # Extras shown beside each channel, keyed by channel_key().
        self._channels = []
        self._setup_offer_this_session = False
        # Play the last channel once the first channel list arrives.
        self._play_on_start = self.plays_on_start() and not start_hidden
        # server_key() of the server _channels came from, and the fetch still running.
        self._channels_server = None
        self._channel_fetch = None
        self._live_channels = {}
        self._metadata_retry_at = 0.0
        self._metadata_timer = QTimer(self)
        self._metadata_timer.setInterval(50)
        self._metadata_timer.timeout.connect(self._poll_channel_metadata)
        self._metadata_timer.start()
        self._channel_tags = []
        self._now_next = {}
        self._now_next_loaded = False
        self._now_next_fetched = 0.0
        self._now_next_fetch = None
        self._update_check = None
        self._update_check_quiet = True
        self._channel_kinds = {}
        self._recording_keys = set()
        self._logo_pixmaps = {}
        self._logo_server = None
        self.logo_loader = LogoLoader(self)
        self.logo_loader.loaded.connect(self._on_logo_loaded)
        self._logos_arrived = set()
        self._logo_timer = QTimer(self)
        self._logo_timer.setSingleShot(True)
        self._logo_timer.setInterval(100)
        self._logo_timer.timeout.connect(self._apply_arrived_logos)
        # Logos load for the rows on screen. Asking for every row of a list of
        # thousands kept the logo threads and the server busy for minutes.
        self._visible_logo_timer = QTimer(self)
        self._visible_logo_timer.setSingleShot(True)
        self._visible_logo_timer.setInterval(150)
        self._visible_logo_timer.timeout.connect(self._request_visible_logos)
        self._placeholder_icon = None
        # Logos for channels the server has none for, once a picon pack is downloaded.
        self.picons = None
        self.picon_job = None
        if default_picon_dir().is_dir():
            # Once the window is up: reading a pack's tens of thousands of logos
            # beside the window being built held it up by half a second.
            QTimer.singleShot(0, self._read_picons)
        self._now_next_timer = QTimer(self)
        self._now_next_timer.timeout.connect(self._tick_now_next)
        self._now_next_timer.start(NOW_NEXT_TICK_MS)
        # Recordings to this computer, finished ones too so Tasks can list them.
        self.local_jobs = []
        self.new_local_recorder = LocalRecorder
        self.recording_monitor = None
        # Conversions for editing run one at a time, in the order asked.
        self.conversions = []
        self._conversion_timer = QTimer(self)
        self._conversion_timer.timeout.connect(self._tick_conversions)
        self.builtin = None
        if self._builtin_binary is not None or windows_backend_enabled():
            self.builtin = create_supervisor(
                self._builtin_binary,
                builtin_config_dir(self.config_dir),
                self.config['builtin_http_port'],
                self.config['builtin_htsp_port'],
            )
            folder = self.local_recording_dir()
            if ensure_recording_dir(folder):
                self.builtin.recordings_dir = folder
            self.builtin.padding = self.recording_padding()
            if hasattr(self.builtin, 'portals'):
                self.builtin.portal_port = self.config['portal_port']
                self.builtin.portals.set_accounts(self.config.get('playlists'))
            if getattr(self.builtin, 'uses_wslc', False):
                self.builtin.extra_dns = (
                    self.config['wslc_extra_dns_address'] if self.config['wslc_extra_dns'] else '')
            self.builtin.ready.connect(self._on_builtin_ready)
            self.builtin.failed.connect(self._on_builtin_failed)
            self.builtin.status_changed.connect(self._on_builtin_phase, Qt.ConnectionType.QueuedConnection)
            if hasattr(self.builtin, 'setup_progress'):
                self.builtin.setup_progress.connect(self._on_builtin_progress)
        # Keep the computer awake while a recording on it is running or waiting.
        self.sleep_inhibitor = SleepInhibitor()
        self._builtin_entries = []
        self._builtin_entries_fetching = False
        self._builtin_entries_read.connect(self._on_builtin_entries_read)
        self._local_job_finished.connect(self._on_local_job_finished)
        # Per server_key(): (when read, TunerUse or None), the reads running, and the warnings given.
        self._tuner_use = {}
        self._tuner_use_fetches = {}
        self._conflicts_shown = set()
        self._dvr_entries = []
        self._awake_timer = QTimer(self)
        self._awake_timer.timeout.connect(self._check_awake)
        self._awake_timer.start(AWAKE_CHECK_MS)
        print(f"Debug: Loaded {len(self.servers)} servers")
        
        # Initialize channels list
        self.channels = []
        
        self.is_fullscreen = False
        self._pre_fullscreen_state = None
        self._playback_active = False
        self._awaiting_playback = False
        self._playback_channel = None
        self._playback_server = None
        self._show_playing_on_load = False
        self._playing_event = None
        self._view, self._guide, self.mini_player = VIEW_CHANNELS, None, None
        self._video_menu = None
        self.cast_manager = CastManager(self, known_profiles=self.config.get('cast_auto_profiles'))

        
        # Add recording indicator variables
        self.is_recording = False
        
        print(f"Debug: Initializing the {self.engine} playback engine")
        try:
            self.player = self._new_player()
            self.player.set_deinterlace(self.config['deinterlace'])
            self.player.set_fast_start(self.config['fast_channel_start'])
            self.player.set_subtitle_look(self.config['subtitle_scale'], self.config['subtitle_position'])
            self.player.set_hardware_decoding(self.config['hardware_decoding'])
            self._apply_timeshift_store()
            print("Debug: Media player created successfully")
        except Exception as e:
            print(f"Error initializing {self.engine}: {str(e)}")
            raise RuntimeError(f"Failed to initialize {self.engine}: {str(e)}")

        # Then setup UI
        self.setup_ui()
        window_frame.restore_window_placement(self, geometry, saved_placement)
        QTimer.singleShot(0, self._restore_pane_widths)
        self._bind_chromecast()
        self._bind_playback_splash()
        self._check_disk_space()
        # Late enough that the window and the channel list come first.
        QTimer.singleShot(UPDATE_CHECK_DELAY_MS, self._check_for_updates_when_due)

        if self.builtin is not None and self.config.get('builtin_autostart'):
            self.builtin.start()
        if self.builtin is not None and hasattr(self.builtin, 'setup_issue'):
            QTimer.singleShot(0, self._resume_windows_backend_setup)

        try:
            self.player.attach(self.video_frame)
            # Started by each new picture: the stats say little before a stream has run a moment.
            self.hw_check_timer = QTimer(self)
            self.hw_check_timer.setSingleShot(True)
            self.hw_check_timer.timeout.connect(self.player.log_stats)
            # Again later: dropped frames that keep rising mean playback cannot keep up.
            self.hw_check_late_timer = QTimer(self)
            self.hw_check_late_timer.setSingleShot(True)
            self.hw_check_late_timer.timeout.connect(self.player.log_stats)
            print(f"Debug: Hardware acceleration configured for {self.engine}")
        except Exception as e:
            print(f"Warning: Could not configure hardware acceleration: {str(e)}")
            print("Continuing without hardware acceleration")
    
    def setup_paths(self):
        """Setup application paths for resources"""
        if getattr(sys, 'frozen', False):
            # Running as PyInstaller bundle
            self.app_dir = Path(sys._MEIPASS)
        else:
            # Running in development
            self.app_dir = Path(os.path.dirname(os.path.abspath(__file__)))
            
        # Ensure icons directory exists
        self.icons_dir = self.app_dir / 'icons'
        if not self.icons_dir.exists():
            print(f"Warning: Icons directory not found at {self.icons_dir}")
            # Try looking up one directory (in case we're in src/)
            self.icons_dir = self.app_dir.parent / 'icons'
            if not self.icons_dir.exists():
                # Try system icon directories
                system_icon_dirs = []
                if sys.platform.startswith('linux'):
                    system_icon_dirs = [
                        Path('/usr/share/icons/tvhplayer'),
                        Path('/usr/local/share/icons/tvhplayer'),
                        Path(os.path.expanduser('~/.local/share/icons/tvhplayer'))
                    ]
                elif sys.platform == 'darwin':
                    system_icon_dirs = [
                        Path('/System/Library/Icons'),
                        Path('/Library/Icons'),
                        Path(os.path.expanduser('~/Library/Icons'))
                    ]
                elif sys.platform == 'win32':
                    system_icon_dirs = [
                        Path(os.environ.get('PROGRAMDATA', 'C:/ProgramData')) / 'Icons',
                        Path(os.environ['SYSTEMROOT']) / 'System32' / 'icons'
                    ]
                
                for dir in system_icon_dirs:
                    if dir.exists():
                        self.icons_dir = dir
                        print(f"Using system icons directory: {self.icons_dir}")
                        break
                else:
                    raise RuntimeError(f"Icons directory not found in {self.app_dir}, parent directory, or system locations")
        
        print(f"Debug: Using icons directory: {self.icons_dir}")
        
    def get_icon(self, icon_name):
        """Get icon path and verify it exists"""
        # setup_paths found the folder: next to the code in packages, one up in a checkout.
        icon_path = Path(self.icons_dir) / icon_name
        if not icon_path.exists():
            print(f"Warning: Icon not found: {icon_path}")
            return None
        return str(icon_path)
    
    def setup_ui(self):
        """Setup the UI elements"""

        
        

        
        self.setAccessibleName("TVHplayer")
        self.setAccessibleDescription(keys_text(
            "Watch and record TVHeadend channels. "
            f"Press {FULLSCREEN_KEY} or F for fullscreen, Ctrl+F to search, "
            f"and {HELP_KEY} for keyboard shortcuts."
        ))

        # One menu, behind a button over the player. On macOS the menus are at the top of the screen.
        self.main_menu = menubar = None
        if self.uses_menu_bar():
            menubar = QMenuBar(self)
            menubar.setAccessibleName("Main menu")
            file_menu = menubar.addMenu("&File")
            view_menu = menubar.addMenu("&View")
        else:
            self.main_menu = QMenu(self)
            self.main_menu.setAccessibleName("Main menu")
            file_menu = view_menu = self.main_menu
        self.playback_menu = (menubar or self.main_menu).addMenu("&Playback")
        self._build_playback_actions()
        self.playback_menu.aboutToShow.connect(lambda: self._fill_playback_menu(self.playback_menu))
        # Filled each time it opens: the tracks belong to the stream playing then.
        self._fill_playback_menu(self.playback_menu)
        help_menu = (menubar or self.main_menu).addMenu("&Help")

        # Add User Guide action to Help menu
        user_guide_action = QAction("User &Guide", self)
        user_guide_action.setStatusTip("Open the TVHplayer user guide in a browser")
        user_guide_action.triggered.connect(self.show_user_guide)
        help_menu.addAction(user_guide_action)

        shortcuts_action = QAction("Keyboard &Shortcuts", self)
        shortcuts_action.setShortcut(HELP_KEY)
        shortcuts_action.triggered.connect(self.show_keyboard_shortcuts)
        help_menu.addAction(shortcuts_action)
        
        log_folder_action = QAction("Open &Log Folder", self)
        log_folder_action.triggered.connect(self.open_log_folder)
        help_menu.addAction(log_folder_action)

        self.check_updates_action = QAction("Check for &Updates…", self)
        self.check_updates_action.setStatusTip("Ask GitHub whether a newer TVHplayer has been released")
        self.check_updates_action.triggered.connect(self.check_for_updates)
        help_menu.addAction(self.check_updates_action)

        # Add About action to Help menu
        about_action = QAction("&About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
        
        # F11 (Control+Command+F on macOS) is the menu shortcut. Plain F is
        # handled when it will not interrupt typing.
        self.fullscreen_action = QAction("Fullscreen", self)
        self.fullscreen_action.setShortcut(FULLSCREEN_KEY)
        self.fullscreen_action.triggered.connect(self.toggle_fullscreen)

        self.go_to_playing_action = QAction("&Jump to Now Playing", self)
        self.go_to_playing_action.setShortcut("Ctrl+J")
        self.go_to_playing_action.setStatusTip("Select the channel that is on in the channel list")
        self.go_to_playing_action.triggered.connect(self.show_playing_channel)

        self.reload_channels_action = QAction("&Reload Channel List", self)
        self.reload_channels_action.setShortcut("F5")
        self.reload_channels_action.setStatusTip("Read the channels from the selected source again")
        self.reload_channels_action.triggered.connect(self._reload_view)

        self.add_source_action = QAction("&Add TV Source…", self)
        self.add_source_action.setShortcut("Ctrl+I")
        self.add_source_action.setStatusTip("Add IPTV, a TVHeadend server, an antenna, cable or satellite")
        self.add_source_action.triggered.connect(lambda: self.show_add_source())

        self.sources_action = QAction("&TV Sources…", self)
        self.sources_action.setStatusTip("Your playlists and TVHeadend servers")
        self.sources_action.triggered.connect(lambda: self.manage_sources())

        settings_action = QAction("S&ettings…", self)
        settings_action.setShortcut("Ctrl+,")
        settings_action.triggered.connect(self.show_settings)

        # Create actions
        exit_action = QAction("&Quit TVHplayer", self)
        # Qt's Ctrl is Command on macOS: Ctrl+Q is ⌘Q there. "Cmd+Q" is no key at all.
        exit_action.setShortcut("Ctrl+Q")
        exit_action.setMenuRole(QAction.MenuRole.QuitRole)
        exit_action.triggered.connect(self.background.quit)

        self.tasks_action = QAction("&Tasks", self)
        self.tasks_action.setCheckable(True)
        self.tasks_action.setStatusTip("Show or hide ongoing and scheduled recordings")
        self.tasks_action.triggered.connect(self._toggle_tasks_pane)
        self.guide_action = QAction("Program &Guide", self)
        self.guide_action.setShortcut("Ctrl+G")
        self.guide_action.setStatusTip("Show what is on every channel, now and later")
        self.guide_action.triggered.connect(lambda: self.show_guide())
        self.dvr_status_action = QAction("Recor&dings", self)
        self.dvr_status_action.setStatusTip("Show scheduled, finished, and failed recordings")
        self.dvr_status_action.triggered.connect(self.show_dvr_status)

        top = [self.add_source_action, self.sources_action, settings_action]
        view = [self.fullscreen_action, self.go_to_playing_action, self.reload_channels_action, self.tasks_action]
        if menubar is not None:
            file_menu.addActions([*top[:2]])
            file_menu.addSeparator()
            file_menu.addAction(settings_action)
            file_menu.addSeparator()
            file_menu.addAction(exit_action)
            view_menu.addActions([*view, self.guide_action, self.dvr_status_action])
        else:
            # The guide and the recordings have buttons of their own at the left.
            before = self.playback_menu.menuAction()
            menu = self.main_menu
            menu.insertActions(before, top)
            menu.insertSeparator(before)
            menu.insertActions(before, view)
            menu.insertSeparator(before)
            menu.addSeparator()
            menu.addAction(exit_action)
        # The keys work whichever menu an action is in, and without one.
        self.addActions([*top, *view, self.guide_action, self.dvr_status_action, shortcuts_action, exit_action])
        self.window_frame = window_frame.install(
            self, menubar, self.draws_title_bar(), guard_path=os.path.join(self.config_dir, 'window-menu.json'),
        )
        
        # Create main widget and layout
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout(main_widget)
        
        # Create splitter for resizable panes
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        # Live resize of the mpv widget falls behind the pointer on Qt before 6.11.
        # The setting stays off there until someone turns it on.
        self.splitter.setOpaqueResize(self.uses_live_resize())

        # Left pane
        self.left_pane = QFrame()
        self.left_pane.setFrameStyle(QFrame.Shape.Panel | QFrame.Shadow.Raised)
        self.left_pane.setAccessibleName("Channels")
        left_layout = QVBoxLayout(self.left_pane)
        
        # Server selection with add/remove buttons. In a narrow pane the
        # server names are cut short.
        server_layout = QHBoxLayout()
        self.server_combo = ServerPicker(self.icons_dir)
        self.server_combo.manage_requested.connect(lambda: self.manage_sources())
        self.server_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.server_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.server_combo.setMinimumContentsLength(7)
        # A packaged server is an option, not consent to start it on first use.
        last = self.config.get('last_server', 0) if self.config_store.servers else -1
        self._fill_source_picker(last, self.config.get('last_direct'))
        self.server_combo.currentIndexChanged.connect(self.on_server_changed)
        describe(self.server_combo, "Source", "Playlist or TVHeadend server used for the channel list")
        
        self.manage_sources_btn = IconToolButton(self.icons_dir / 'source_playlist.svg', 18)
        self.manage_sources_btn.clicked.connect(lambda: self.manage_sources())
        
        server_layout.addWidget(self.server_combo, 1)
        describe(
            self.manage_sources_btn,
            "TV sources",
            "Opens the source you are watching from, among all of them.",
        )
        self.manage_sources_btn.setToolTip("Your playlists and TVHeadend servers")
        server_layout.addWidget(self.manage_sources_btn)
        self.search_btn = IconToolButton(self.icons_dir / 'search.svg', 18)
        self.search_btn.setCheckable(True)
        self.search_btn.setProperty('filledWhenOn', True)
        self.search_btn.toggled.connect(self._toggle_search)
        describe(self.search_btn, "Search channels and programs", "Shows or hides the search box.")
        self.search_btn.setToolTip(keys_text("Search channels and programs (Ctrl+F)"))
        server_layout.addWidget(self.search_btn)
        left_layout.addLayout(server_layout)
        self.view_rail = ViewRail(self.icons_dir)
        self.view_rail.chosen.connect(self._choose_view)
        self.guide_btn = self.view_rail.buttons[VIEW_GUIDE]
        # The groups, and beside them the search box over the channels.
        lists_layout = QHBoxLayout()
        lists_layout.setSpacing(6)
        channels_layout = QVBoxLayout()
        channels_layout.setSpacing(6)
        left_layout.addLayout(lists_layout, 1)
        
    

        # Channel list. Which columns show, their order, logos, and the group
        # filter are user settings kept under channel_list in the config.
        self.channel_options = channel_list_options(self.config.get('channel_list'))
        # The model works cells out as they are drawn: an item per cell took
        # seconds to make, sort, and search for a list of tens of thousands.
        self.channel_model = ChannelTableModel(self)
        self.channel_model.describe = self._channel_description
        self.channel_model.catalog_error.connect(lambda message: self.statusbar.showMessage(message))
        self.channel_model.page_loaded.connect(self._catalog_page_loaded)
        self.channel_model.located.connect(self._channel_located)
        self.channel_list = ChannelTableView()
        self.channel_list.setModel(self.channel_model)
        describe(
            self.channel_list,
            "Channels",
            "Channel numbers, names, what is on now, and playing status. Type to jump to a channel. "
            "Press Enter to play. Press Shift+F10 for more actions. Press Tab to leave the list.",
        )
        header = self.channel_list.horizontalHeader()
        # Every column can be dragged wider or narrower. Until the user does,
        # number, status, and type fit their contents and the others share
        # the rest of the width (see _fit_channel_columns).
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setResizeContentsPrecision(100)
        header.setStretchLastSection(False)
        header.setSectionsMovable(True)
        header.sectionMoved.connect(self._channel_columns_moved)
        header.sectionResized.connect(self._channel_column_resized)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_channel_column_menu)
        header.setToolTip(
            "Drag a column to move it. Drag a column edge to resize it. Right-click to choose columns."
        )
        self._fitting_channel_columns = False
        # (column, pixels) the last column was widened by to reach the list's edge.
        self._channel_column_gap = None
        self._channel_width_save_timer = QTimer(self)
        self._channel_width_save_timer.setSingleShot(True)
        self._channel_width_save_timer.setInterval(500)
        self._channel_width_save_timer.timeout.connect(self._save_channel_options)
        self._channel_measure_timer = QTimer(self)
        self._channel_measure_timer.setSingleShot(True)
        self._channel_measure_timer.setInterval(150)
        self._channel_measure_timer.timeout.connect(lambda: self._fit_channel_columns(measure=True))
        self.channel_list.viewport_resized.connect(self._fit_channel_columns)
        for signal in (
            self.channel_model.modelReset,
            self.channel_model.dataChanged,
            self.channel_model.layoutChanged,
            self.channel_model.rowsInserted,
        ):
            signal.connect(lambda *_: self._channel_measure_timer.start())
        self.channel_list.setWordWrap(False)
        self.channel_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        header.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._channel_delegate = ChannelDelegate(self.channel_list, self.icons_dir)
        self.channel_list.setItemDelegate(self._channel_delegate)
        self._apply_channel_row_style()
        self.channel_list.density_step.connect(self._step_channel_density)
        self.channel_list.verticalHeader().setVisible(False)
        self.channel_list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # Stop recording follows the highlighted channel.
        self.channel_list.selectionModel().currentRowChanged.connect(lambda *_: self._sync_record_controls())
        self.channel_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # Channels come sorted by number; a column click sorts by that column.
        self.channel_list.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.channel_list.setSortingEnabled(True)
        self.channel_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Scrolling, resizing, filtering, and sorting bring other rows on screen.
        scroll = self.channel_list.verticalScrollBar()
        scroll.valueChanged.connect(lambda *_: self._visible_logo_timer.start())
        scroll.rangeChanged.connect(lambda *_: self._visible_logo_timer.start())
        self.channel_list.horizontalHeader().sortIndicatorChanged.connect(lambda *_: self._visible_logo_timer.start())
        
        # Connect double-click to play
        self.channel_list.doubleClicked.connect(self.play_channel_from_table)
        
        # Connect context menu
        self.channel_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.channel_list.customContextMenuRequested.connect(self.show_channel_context_menu)
        self.channel_list.installEventFilter(self)
        
        # A thin bar shows a reload while the old list stays usable. A first
        # load, an empty list, or a failure shows a page in place of the list.
        self.channel_busy = QProgressBar()
        self.channel_busy.setRange(0, 0)
        self.channel_busy.setTextVisible(False)
        self.channel_busy.setFixedHeight(4)
        describe(self.channel_busy, "Refreshing channels")
        self.channel_busy.hide()
        channels_layout.addWidget(self.channel_busy)
        self.channel_state = ChannelListState()
        self.channel_state.add_btn.clicked.connect(lambda: self.show_add_source())
        self.channel_state.retry.connect(lambda: self.fetch_channels(keep_place=bool(self._direct_source())))
        self.channel_state.setup_action.connect(self._fix_builtin_setup)
        self.channel_stack = QStackedWidget()
        self.channel_stack.addWidget(self.channel_list)
        self.channel_stack.addWidget(self.channel_state)
        channels_layout.addWidget(self.channel_stack, 1)
        self._build_channel_list_actions()

        # The groups and the chosen one. Built here because the first channel load
        # runs before the rest of the window. What the user sees is the list.
        self.tag_combo = QComboBox(self.left_pane)
        self.tag_combo.hide()
        for name, value in (("Favorites", FAVORITES), ("Recents", RECENTS), ("All channels", "")):
            self.tag_combo.addItem(name, value)
        self.tag_combo.setCurrentIndex(ROW_ALL)
        self.tag_combo.currentIndexChanged.connect(self._on_channel_tag_changed)
        self.tag_row = GroupList(self.tag_combo, self.left_pane)
        self.tag_row.setVisible(self.channel_options['tag_filter'])
        lists_layout.addWidget(self.tag_row)
        lists_layout.addLayout(channels_layout, 1)
        
        # Right pane
        self.right_pane = QFrame()
        self.right_pane.setFrameStyle(QFrame.Shape.Panel | QFrame.Shadow.Raised)
        self.right_pane.setAccessibleName("Player")
        self.right_layout = QVBoxLayout(self.right_pane)
        self.right_layout.setObjectName("right_layout")
        self.player_toolbar = PlayerToolbar(self.icons_dir)
        self.player_toolbar.sidebar_btn.toggled.connect(self._show_sidebar)
        self.right_layout.addWidget(self.player_toolbar)
        # How well the stream comes in. One stream is judged at a time, and an
        # answer about an earlier one is dropped.
        self._quality_timer = QTimer(self)
        self._quality_timer.setInterval(QUALITY_MS)
        self._quality_timer.timeout.connect(self._read_quality)
        self._forget_quality()
        
        # libmpv draws into the OpenGL video widget; splash and spinner sit on top as siblings.
        self.player_container = QWidget()
        self.player_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.player_container.setStyleSheet("background-color: black;")
        player_layout = QVBoxLayout(self.player_container)
        player_layout.setContentsMargins(0, 0, 0, 0)
        player_layout.setSpacing(0)

        self.video_frame = self._new_video_surface()
        self.video_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video_frame.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Pointer movement brings back the floating bar in fullscreen.
        self.video_frame.setMouseTracking(True)
        describe(
            self.video_frame,
            "Video player",
            f"Playback picture. F or {FULLSCREEN_KEY} toggles fullscreen, Escape leaves fullscreen, "
            "M mutes, P plays, and Ctrl+. stops. Shift+F10 opens the playback menu.",
        )
        self.video_frame.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.video_frame.customContextMenuRequested.connect(self.show_video_context_menu)

        splash_path = Path(self.icons_dir) / 'playerbg.svg'
        self.idle_splash = IdleSplash(splash_path, self.player_container)

        self.playback_spinner = PlaybackSpinner(self.player_container)
        describe(
            self.playback_spinner,
            "Starting playback",
            "Shown from the moment a channel is opened until the picture starts",
        )

        player_layout.addWidget(self.video_frame)
        self.player_container.installEventFilter(self)
        self.right_layout.addWidget(self.player_container, 1)
        self._set_idle_splash(True)
        
        # Player controls, joined to the bottom of the picture.
        self.right_layout.setSpacing(0)
        self.controls_bar = PlayerBar(self.icons_dir)
        bar = self.controls_bar
        self.play_btn = bar.play_btn
        self.play_btn.clicked.connect(self.toggle_playback)
        bar.prev_btn.clicked.connect(lambda: self.play_adjacent_channel(-1))
        bar.next_btn.clicked.connect(lambda: self.play_adjacent_channel(1))
        bar.back_btn.clicked.connect(lambda: self.skip_timeshift(-TIMESHIFT_SKIP_SECONDS))
        bar.forward_btn.clicked.connect(lambda: self.skip_timeshift(TIMESHIFT_SKIP_SECONDS))
        bar.pause_btn.clicked.connect(self.toggle_pause)
        bar.live_btn.clicked.connect(self.go_live)
        bar.seek_requested.connect(self.seek_timeshift)
        self._timeshift_timer = QTimer(self)
        self._timeshift_timer.setInterval(500)
        self._timeshift_timer.timeout.connect(self._sync_timeshift)
        self.record_btn = bar.record_btn
        self.stop_record_btn = bar.stop_record_btn
        self.stop_record_btn.clicked.connect(self.stop_any_recording)
        self.record_more_btn = bar.record_more_btn
        bar.record_server_action.triggered.connect(self.start_recording)
        bar.record_local_action.triggered.connect(
            lambda: self.start_local_recording(self.selected_channel())
        )
        bar.stop_server_action.triggered.connect(self.stop_recording)
        bar.stop_local_action.triggered.connect(self.stop_local_recording)
        bar.stop_both_action.triggered.connect(self.stop_both_recordings)

        self.cast_btn = bar.cast_btn

        self.mute_btn = bar.mute_btn
        self.mute_btn.clicked.connect(self.toggle_mute)
        describe(self.mute_btn, "Mute", "Turn sound off. Keyboard: M. The button stays pressed while muted.")
        self.mute_btn.setToolTip("Mute (M)")

        self.volume_slider = bar.volume_slider
        self.volume_slider.setValue(self.config['volume'])
        self.player.set_volume(self.volume_slider.value())
        self.volume_slider.valueChanged.connect(self.on_volume_changed)
        describe(self.volume_slider, "Volume", "Playback volume from 0 to 100. Keyboard: Ctrl+Up and Ctrl+Down.")
        self.volume_slider.setToolTip("Volume")

        self.fullscreen_btn = bar.fullscreen_btn
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        describe(
            self.fullscreen_btn,
            "Fullscreen",
            f"Fill the screen with the picture. Keyboard: {FULLSCREEN_KEY} or F. Escape leaves fullscreen.",
        )
        self.fullscreen_btn.setToolTip(keys_text(f"Fullscreen ({FULLSCREEN_KEY})"))
        self.right_layout.addWidget(self.controls_bar)
        # In fullscreen the bar is a child overlay on the picture.
        self.floating_bar = FloatingBar(self)
        
        # Add panes to splitter instead of layout
        self.tasks_pane = TasksPanel(self)
        self.splitter.addWidget(self.left_pane)
        self.splitter.addWidget(self.right_pane)
        self.splitter.addWidget(self.tasks_pane)
        self.splitter.setAccessibleName("Channels, player, and tasks")
        self._name_splitter_handles()

        self.tasks_pane.close_requested.connect(self._close_tasks_pane)
        self.tasks_pane.task_added.connect(self._open_tasks_pane)
        # Hidden until there is something to show, or as it was left; a new task opens it.
        self.tasks_pane.setVisible(self.config.get('tasks_visible') is True)
        self.tasks_action.setChecked(self.config.get('tasks_visible') is True)
        self.player_toolbar.sidebar_btn.setChecked(self.config.get('sidebar_visible') is not False)

        
        # Set initial sizes (optional)
        widths = self.config.get('pane_widths')
        if widths and not self.config.get('pane_widths_with_groups'):
            # Kept from before the groups were beside the channels: leave those as wide as they were.
            self.config['pane_widths'] = widths = [widths[0] + self.tag_row.width() + 6, *widths[1:]]
        self.config['pane_widths_with_groups'] = True
        self.splitter.setSizes(widths or DEFAULT_PANE_WIDTHS)
        self.splitter.splitterMoved.connect(lambda *_args: self._remember_pane_widths())
        
        # Add splitter to main layout
        views = QHBoxLayout()
        views.setSpacing(8)
        views.addWidget(self.view_rail)
        # The channels beside the player; the guide joins them when it is first opened.
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.splitter)
        views.addWidget(self.view_stack, 1)
        layout.addLayout(views)
        self.main_layout = layout
        
        
        # Buttons removed
        
        # What the app says goes over the player. The status bar only takes the messages.
        self.statusbar = QStatusBar(self)
        self.statusbar.hide()

        # Text plus a red pill, so recording state is not color alone.
        self.recording_indicator = RecordingBadge()
        self.recording_indicator.clicked.connect(self._show_recordings_in_tasks)
        self.tasks_pane.recordings_changed.connect(self._recording_count_changed)
        
        # Shown while the recordings folder runs low on space.
        self.space_warning = QLabel("")
        self.space_warning.setVisible(False)
        if not prefers_high_contrast():
            self.space_warning.setStyleSheet(
                "QLabel { background-color: #78350f; color: #ffffff; padding: 1px 6px; border-radius: 8px; }"
            )

        # Playlists being checked or updated in the background, and those whose
        # subscription has ended or is about to. Both open that source.
        self.playlist_activity = NoticeButton()
        self.playlist_warning = NoticeButton()
        for button, name in ((self.playlist_activity, "Playlist activity"), (self.playlist_warning, "Subscription")):
            button.setAutoRaise(True)
            button.setVisible(False)
            button.setToolTip("Open TV Sources")
            describe(button, name, "Open TV Sources.")
        self.playlist_activity.clicked.connect(lambda: self.show_source(self._active_source()))
        self.playlist_warning.clicked.connect(lambda: self.show_source(self._warned_source))
        self._warned_source = None
        if not prefers_high_contrast():
            self.playlist_warning.setStyleSheet(
                "QToolButton { background-color: #78350f; color: #ffffff; padding: 1px 6px; border-radius: 8px; }"
            )
        self._add_source = None
        self._playlist_watch = QTimer(self)
        self._playlist_watch.setInterval(PLAYLIST_WATCH_MS)
        self._playlist_watch.timeout.connect(self._show_playlist_activity)
        self._show_playlist_warning()

        self.status_label = self.player_toolbar.status_label
        for notice in (self.space_warning, self.playlist_warning, self.playlist_activity):
            self.player_toolbar.notices.addWidget(notice)
        self.player_toolbar.layout().addWidget(self.recording_indicator)
        if self.main_menu is not None:
            self.player_toolbar.add_menu(self.main_menu, self.icons_dir)

        def custom_show_message(message, timeout=0):
            announce_label(self.status_label, message)
            self.player_toolbar.message_shown()
            if self._view == VIEW_GUIDE and message:
                self._guide.show_message(message)
        self.statusbar.showMessage = custom_show_message
        
        self.direct.recordings.load()
        # Hidden login still loads the last server (starting the built-in one when needed).
        self.fetch_channels()

        # Connect channel list double click to play

        # Add event filter to video frame for double-click
        self.video_frame.installEventFilter(self)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Channel or program")
        self.search_box.textChanged.connect(self.filter_channels)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.installEventFilter(self)
        describe(
            self.search_box,
            "Search channels and programs",
            "Shows the channels called that, or with such a program on now or next. Ctrl+F moves here, and so does S when the list is not focused. "
            "Escape closes it.",
        )
        self.search_box.hide()
        channels_layout.insertWidget(0, self.search_box)

        search_shortcut = QShortcut(find_shortcut(), self)
        search_shortcut.setObjectName("focus-search")
        search_shortcut.activated.connect(self._focus_search)
        
        polish_main_window(self)
        self._apply_channel_columns()
        self._apply_tab_order()
        self.tasks_pane.refresh()

    def _apply_tab_order(self):
        """Follow the visual order: views, source, groups, channels, picture, then controls."""
        order = [
            *self.view_rail.buttons.values(),
            self.server_combo,
            self.manage_sources_btn,
            self.search_btn,
            self.tag_row,
            self.search_box,
            self.channel_list,
            self.channel_state.add_btn,
            self.channel_state.retry_btn,
            self.video_frame,
            self.play_btn,
            self.controls_bar.prev_btn,
            self.controls_bar.next_btn,
            self.record_btn,
            self.stop_record_btn,
            self.record_more_btn,
            self.cast_btn,
            self.mute_btn,
            self.volume_slider,
            self.fullscreen_btn,
            self.tasks_pane.search_box,
            self.tasks_pane.status_combo,
            self.tasks_pane.task_list,
            self.tasks_pane.action_btn,
            self.tasks_pane.reveal_btn,
            self.tasks_pane.close_btn,
        ]
        for first, second in zip(order, order[1:]):
            self.setTabOrder(first, second)

    def _show_sidebar(self, on):
        self.view_rail.setVisible(on or self._view == VIEW_GUIDE)
        self.left_pane.setVisible(on)
        self.config['sidebar_visible'] = bool(on)

    def _forget_quality(self):
        self._stream_watch, self._watched_play = StreamWatch(), getattr(self, '_play_generation', 0)
        self._stats_request, self._stats_asked = None, 0.0
        self._tuner_call, self._tuner_quality, self._tuner_asked = None, None, None
        # Asked until the server has nothing to say, as for IPTV or without the rights.
        self._asks_tuner, self._tuner_misses = True, 0
        self.player_toolbar.meter.show_quality(None)

    def _sync_toolbar(self):
        """What is on, over the player, and whether its stream is looked at."""
        channel = self._playing_channel()
        details = ''
        if channel is not None:
            now = time.time()
            entry = self._now_next.get(channel_key(channel)) if self._playing_listed_here() else None
            event = entry.now if entry is not None else None
            # Another source or page of the list may be shown: keep to what was known.
            if event is not None and (not event.stop or event.stop > now):
                self._playing_event = channel_key(channel), event
            known, event = self._playing_event or ('', None)
            if known == channel_key(channel) and (not event.stop or event.stop > now):
                until = f" · until {datetime.fromtimestamp(event.stop).strftime('%H:%M')}" if event.stop else ''
                details = event.title + until
        self.player_toolbar.now.show_playing(channel.name if channel is not None else '', details)
        here = channel is not None and self._playback_active and not self.cast_manager.is_connected
        if here and (not self._quality_timer.isActive() or self._watched_play != self._play_generation):
            self._forget_quality()
            self._quality_timer.start()
        elif not here and self._quality_timer.isActive():
            self._quality_timer.stop()
            self._forget_quality()

    def _read_quality(self):
        """Take the player's last answer and ask again; now and then ask the server for its tuner."""
        self._sync_toolbar()
        if not self._quality_timer.isActive():
            return
        now, request = time.monotonic(), self._stats_request
        if request is not None and request.done():
            self._stats_request = None
            try:
                quality = self._stream_watch.judge(parse_stats(request.result()), now)
            except Exception as error:
                print(f"Debug: Could not read the stream's quality: {error}")
                quality = None
            self.player_toolbar.meter.show_quality(self._tuner_quality or quality)
        if self._stats_request is None or now - self._stats_asked > 10:
            try:
                self._stats_request, self._stats_asked = self.player.stream_stats(), now
            except Exception:
                self._stats_request = None
        if (self._asks_tuner and self._tuner_call is None
                and (self._tuner_asked is None or now - self._tuner_asked >= TUNER_SECONDS)
                and self._direct_source() is None and self._playing_listed_here() and self._server_requests_ready()):
            self._ask_tuner(now)

    def _ask_tuner(self, now):
        watch, name = self._stream_watch, self._playback_channel.name

        def answered(quality, error):
            if watch is not self._stream_watch:
                return
            self._tuner_call = None
            self._tuner_quality = quality
            # A tuner says something from the start; after the first answers without, stop asking.
            if quality is None:
                self._tuner_misses += 1
                self._asks_tuner = error is None and self._tuner_misses < 3
            else:
                self._tuner_misses = 0

        self._tuner_asked = now
        try:
            self._tuner_call = self.call_server(lambda backend: server_quality(backend, name), answered)
        except Exception as error:
            print(f"Debug: Could not ask the server for its tuner: {error}")
            self._asks_tuner = False

    def _toggle_search(self, on):
        self.search_box.setVisible(on)
        if on:
            self.search_box.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            # A search nobody can see must not keep channels out of the list.
            self.search_box.clear()

    def _choose_view(self, view):
        # The guide opens once its channels are known, or says why it cannot;
        # the recordings still have a window of their own.
        self.view_rail.show_view(self._view)
        if view == VIEW_CHANNELS:
            self.show_view(VIEW_CHANNELS)
        elif view == VIEW_GUIDE:
            if self._view != VIEW_GUIDE:
                self.show_guide()
        else:
            self.show_dvr_status()

    def _reload_view(self):
        self.fetch_channels(keep_place=True)
        if self._view == VIEW_GUIDE:
            self._guide.reload()

    def show_view(self, view):
        """Fill the window with the channels and the player, or with the guide, which takes the picture along."""
        if view == self._view:
            return
        self._view = view
        guide = view == VIEW_GUIDE
        self.setUpdatesEnabled(False)
        try:
            # Within one window the picture keeps its graphics context, so nothing starts again.
            if guide:
                self.mini_player.hold(self.player_container)
                self.view_stack.setCurrentWidget(self._guide)
            else:
                self.right_layout.insertWidget(self.right_layout.indexOf(self.player_toolbar) + 1, self.player_container, 1)
                self.player_container.show()
                self.view_stack.setCurrentWidget(self.splitter)
            self.view_rail.show_view(view)
            # The way back from the guide shows even while the channel list is hidden.
            self.view_rail.setVisible(guide or self.player_toolbar.sidebar_btn.isChecked())
        finally:
            self.setUpdatesEnabled(True)
        if not guide:
            target = self.channel_list if self.channel_list.isVisible() else self.video_frame
            target.setFocus(Qt.FocusReason.OtherFocusReason)

    def guide_is_shown(self):
        return self._view == VIEW_GUIDE

    def _guide_pane(self):
        if getattr(self, '_guide', None) is None:
            self._guide = guide = GuidePane(self, self.view_stack)
            guide.left.connect(lambda: self.show_view(VIEW_CHANNELS))
            if self.main_menu is not None:
                guide.bar.addWidget(menu_button(self.main_menu, self.icons_dir))
            self.mini_player = mini = MiniPlayer(self.icons_dir)
            mini.play_clicked.connect(self.toggle_playback)
            mini.mute_clicked.connect(self.toggle_mute)
            mini.open_clicked.connect(lambda: self.show_view(VIEW_CHANNELS))
            mini.set_muted(self.mute_btn.isChecked())
            guide.details_layout.addWidget(mini, 0, Qt.AlignmentFlag.AlignTop)
            self.view_stack.addWidget(guide)
            self._sync_play_button()
        return self._guide

    def _focus_search(self):
        if self._view == VIEW_GUIDE:
            self._guide.find_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self._guide.find_box.selectAll()
            return
        self.player_toolbar.sidebar_btn.setChecked(True)
        self.search_btn.setChecked(True)
        self.search_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_box.selectAll()

    def show_keyboard_shortcuts(self):
        ShortcutHelpDialog(self).exec()

    def _blocks_plain_keys(self):
        """Letter keys belong to text fields and to channel type-ahead."""
        widget = QApplication.focusWidget()
        if widget is None:
            return False
        if isinstance(widget, (QLineEdit, QTextEdit, QSpinBox, QComboBox)):
            return True
        return widget is self.channel_list or self.channel_list.isAncestorOf(widget)

    def _is_context_menu_key(self, event):
        if event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        ):
            return False
        if event.key() == Qt.Key.Key_Menu:
            return True
        return (
            event.key() == Qt.Key.Key_F10
            and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        )

    def _adjust_volume(self, delta):
        value = max(0, min(100, self.volume_slider.value() + delta))
        self.volume_slider.setValue(value)
        self.statusbar.showMessage(f"Volume {value}")

    def _channel_menu_position(self):
        row = self.channel_list.currentRow()
        if row < 0:
            return QPoint(0, 0)
        rect = self.channel_list.visualRect(self.channel_list.model().index(row, 1))
        return rect.center()

    def direct_sources(self):
        return list(self._direct_sources)

    def _direct_source(self):
        index = self.server_combo.currentIndex() - len(self.servers)
        if 0 <= index < len(self._direct_sources):
            return self._direct_sources[index]
        return None

    def _source_info(self, source):
        """What a source of ours, not a server, is called and can do."""
        return direct_info(source)

    def _open_source_session(self, source, refresh, last_key):
        return DirectSession(self.direct.directory, source, refresh, last_key, self.direct.library, self.direct.portals)

    def selected_source(self):
        """The ``SourceInfo`` of the row chosen in the picker, or None."""
        source = self._direct_source()
        if source is not None:
            return self._source_info(source)
        server = self.current_server()
        return server_info(server) if server else None

    def _supports(self, capability):
        """Whether the selected source can do this. With none selected, commands explain themselves."""
        source = self.selected_source()
        return source is None or source.supports(capability)

    def _sync_source_actions(self):
        self.guide_btn.setEnabled(self._supports(Capability.GUIDE))
        self.guide_action.setEnabled(self._supports(Capability.GUIDE))
        self.dvr_status_action.setEnabled(
            self._supports(Capability.SERVER_RECORDING) or self._supports(Capability.LOCAL_RECORDING))
        record, stop, record_local, _stop_local = self._record_items
        record.setEnabled(self._supports(Capability.SERVER_RECORDING))
        stop.setEnabled(self._supports(Capability.SERVER_RECORDING))
        # A recording on this computer outlives a change of source, and so does its Stop.
        record_local.setEnabled(self._supports(Capability.LOCAL_RECORDING))

    def _fill_source_picker(self, selected, direct_id=None):
        combo = self.server_combo
        blocked = combo.blockSignals(True)
        combo.clear()
        combo.setPlaceholderText("Choose a source" if self.servers or self._direct_sources else "")
        for server in self.servers:
            combo.add_source(server['name'], 'server', "TVHeadend")
        if direct_id or not 0 <= selected < len(self.servers):
            selected = -1
        for source in self._direct_sources:
            if source.state_id == direct_id:
                selected = combo.count()
            combo.add_source(source.name, 'playlist', IPTV_TYPES.get(source.source_type, 'IPTV'))
        combo.setCurrentIndex(selected)
        combo.blockSignals(blocked)

    def open_direct_playlist(self, source, read=False):
        """Add a playlist and show it. ``read`` is whether its list was just read."""
        self._direct_sources = [item for item in self._direct_sources if item.state_id != source.state_id]
        self._direct_sources.append(source)
        self._refresh_direct = not read
        self._save_direct_selection(source.state_id)

    def remove_direct_source(self, source):
        """Forget a playlist, shown or not. The one shown stays unless it is this one."""
        shown = self._direct_source()
        index = self.server_combo.currentIndex()
        if source not in self._direct_sources:
            return
        self._direct_sources.remove(source)
        for kept in ('direct_groups', 'playlist_languages'):
            (self.config.get(kept) or {}).pop(source.state_id, None)
        if source is shown:
            self._save_direct_selection(None)
        else:
            self._store_direct_sources()
            self._fill_source_picker(index if shown is None else -1, shown.state_id if shown else None)
            self.save_config()
        self._show_playlist_warning()
        self.direct.remove_source(source)

    def direct_source_updated(self, source):
        """Its saved list is new: show it, when it is the one shown."""
        self._store_direct_sources()
        self.save_config()
        if source is self._direct_source():
            self.fetch_channels(keep_place=True, refresh=False)

    def stop_direct_update(self):
        """Stop reading the playlist shown. Its last list stays."""
        fetch = self._channel_fetch
        if fetch is not None and self._direct_source() is not None:
            fetch.cancel()

    def _store_direct_sources(self):
        fields = ('state_id', 'name', 'location', 'source_type', 'request_headers', 'server', 'update_every',
                  'last_updated', 'max_streams', 'expires', 'account_status', 'account_checked')
        self.config['direct_playlists'] = [
            {key: getattr(item, key) for key in fields} for item in self._direct_sources
        ]
        self.direct.accounts_changed(self._direct_sources)

    def direct_account_changed(self):
        """A subscription ends at another time than was known."""
        self._store_direct_sources()
        self.save_config()
        self._show_playlist_warning()

    def direct_source_edited(self, source, moved=False):
        """Its settings changed, and with ``moved`` where it is read from."""
        self._store_direct_sources()
        self.server_combo.rename_source(len(self.servers) + self._direct_sources.index(source), source.name)
        self.save_config()
        if moved and source is self._direct_source():
            self.fetch_channels(keep_place=True)

    def update_others_when_due(self):
        """Read a playlist that is not shown again when its automatic update is due, one at a time."""
        if self._closing or any(self.direct.updating(source) for source in self._direct_sources):
            return
        now, shown = time.time(), self._direct_source()
        for source in self._direct_sources:
            if source is shown or self._playlist_retry.get(source.state_id, 0) > time.monotonic():
                continue
            if update_is_due({'update_every': source.update_every, 'last_updated': source.last_updated},
                             self._started_at, now, self.config['playlist_updates']):
                self._playlist_retry[source.state_id] = time.monotonic() + PLAYLIST_RETRY_SECONDS
                # What went wrong is said on its page when the user asks for an update there.
                self.direct.update_source(source, lambda _problem: None)
                return

    def update_direct_when_due(self):
        """Read the shown playlist again when its automatic update is due. The list stays while it is read."""
        source = self._direct_source()
        if source is None or self._channel_fetch is not None or not self._catalog or self._closing:
            return
        now = time.time()
        if (update_is_due({'update_every': source.update_every, 'last_updated': source.last_updated},
                          self._started_at, now, self.config['playlist_updates'])
                and self._playlist_retry.get(source.state_id, 0) <= time.monotonic()):
            self._playlist_retry[source.state_id] = time.monotonic() + PLAYLIST_RETRY_SECONDS
            self.fetch_channels(keep_place=True)

    # What direct_features and direct_recordings ask of the window.

    def guide_opener(self):
        """How the guide window connects to a server, or None for as always."""
        server = self.current_server()
        return self.server_guide.opener(server) if server else None

    def native_guide(self):
        return self.direct.view if self._direct_source() is not None else None

    def direct_choices_changed(self):
        """The favorites of the shown playlist are known, or changed."""
        model = self.tag_combo.model()
        if isinstance(model, CatalogGroups):
            model.set_favorites(len(self.direct.favorite_keys()))
            if self.tag_combo.currentData() == FAVORITES:
                self._apply_channel_filter()

    def show_direct_programmes(self, now_next):
        self._now_next = now_next
        self._now_next_loaded = True
        self._update_programme_cells()

    def open_guide_window(self, channel):
        if getattr(self, '_guide', None) is None:
            self._guide_pane()
        else:
            self._guide.channels_changed()
        self.show_view(VIEW_GUIDE)
        self._guide.show_channel(channel)

    def direct_playback(self, source_id):
        """Streams of a playlist that are being watched: 0 or 1."""
        on = self._playback_active or self._awaiting_playback
        return int(bool(on and self._playback_server == 'direct:' + source_id))

    def stop_for_recording(self, item, limit):
        self.stop_playback()
        self._show_playback_problem(f'{busy_message(limit)} {item.title} is being recorded.')

    def direct_recording_name(self, item, channel, when):
        return self.direct.file_name(item, channel, when)

    def direct_recording_failed(self, item, message):
        text = f'{item.title} was not recorded. {message}'
        self.statusbar.showMessage(text)
        self._show_on_picture(text)

    def begin_managed_job(self, manager, recorder, channel, item):
        job = LocalJob(recorder, channel)
        job.managed = manager
        job.end = item.ends
        self.local_jobs.append(job)
        self.start_recording_indicator()
        self.statusbar.showMessage(f'Recording {item.title}.')
        self._refresh_tasks(server=False)
        self._sync_awake()
        return job

    def end_managed_job(self, job):
        job.managed = None
        self._stop_local_job(job)
        self.sync_recording_indicator()
        self._sync_record_controls()
        self._refresh_tasks(server=False)

    def _save_direct_selection(self, selected):
        self._store_direct_sources()
        self._fill_source_picker(-1, selected)
        self._source_changed()

    def current_server(self):
        combo = getattr(self, 'server_combo', None)
        if not self.servers or combo is None:
            return None
        index = combo.currentIndex()
        if index < 0 or index >= len(self.servers):
            return None
        return self.servers[index]

    def close_backend(self):
        backend = getattr(self, '_backend', None)
        if backend is not None:
            try:
                backend.close()
            except Exception:
                pass
        self._backend = None
        self._backend_key = None
        session, self._session = self._session, None
        if session is not None:
            session.close()

    def _server_requests_ready(self):
        server = self.current_server()
        supervisor = getattr(self, 'builtin', None)
        running = supervisor is not None and supervisor.is_running()
        return builtin_requests_ready(server, running)

    def get_backend(self):
        server = self.current_server()
        if not server:
            raise TvhError('No server selected')
        if is_builtin_server(server) and not self._server_requests_ready():
            raise TvhError('Built-in server is not running yet')
        key = self._backend_key_for(server)
        if self._backend is None or self._backend_key != key:
            self.close_backend()
            self._backend = create_backend(server)
            self._backend_key = key
        return self._backend

    def run_dvr_change(self, change, on_done, server=None):
        """Run ``change(backend)`` against the server off the UI thread.

        A server can take seconds to stop a recording while it writes the
        file out. The change runs over a connection of its own, so the
        window's connection stays free; ``on_done(result, error)`` runs on
        the UI thread. Raises ``TvhError`` at once when no server can be asked.
        """
        if server is None:
            server = self.current_server()
        if not server:
            raise TvhError('No server selected')
        supervisor = getattr(self, 'builtin', None)
        running = supervisor is not None and supervisor.is_running()
        if is_builtin_server(server) and not builtin_requests_ready(server, running):
            raise TvhError('Built-in server is not running yet')
        job = DvrChange(dict(server), change, self.open_backend, self)
        self._dvr_changes.add(job)

        def finished(result, error):
            self._dvr_changes.discard(job)
            if getattr(self, '_closing', False):
                return
            on_done(result, error)

        job.done.connect(finished)
        job.start()
        return job

    def call_server(self, request, on_done):
        """Run ``request(backend)`` on the window's connection off the UI thread.

        ``on_done(result, error)`` runs on the UI thread. Raises ``TvhError``
        at once when no server can be asked.
        """
        job = ServerCall(self.get_backend(), request, self)
        self._server_calls.add(job)

        def finished(result, error):
            self._server_calls.discard(job)
            if getattr(self, '_closing', False):
                return
            on_done(result, error)

        job.done.connect(finished)
        job.start()
        return job

    def synced_recordings(self, server):
        """``(state, entries)`` for the Tasks pane, from this window's HTSP connection.

        'synced' with the recordings the connection holds; 'loading' while the
        channel list is still coming over HTSP; otherwise 'unknown'.
        """
        key = self._backend_key_for(server)
        if key[1] != PROTOCOL_HTSP:
            return 'unknown', None
        fetch = self._channel_fetch
        if fetch is not None and self._backend_key_for(fetch.server) == key:
            return 'loading', None
        backend = self._backend
        if backend is not None and self._backend_key == key:
            entries = getattr(backend, 'synced_dvr_entries', lambda: None)()
            if entries is not None:
                return 'synced', entries
        return 'unknown', None

    @staticmethod
    def _backend_key_for(server):
        return (
            server.get('url'),
            (server.get('protocol') or PROTOCOL_HTTP).lower(),
            server.get('username') or '',
            server.get('password') or '',
            int(server.get('htsp_port') or 9982),
        )

    def _adopt_backend(self, fetch):
        """Keep a finished fetch's connection as the window's, else close it.

        It already holds the server's channels, tags, and recordings, so the
        window does not read them all again over a second connection.
        """
        session = fetch.session
        if not isinstance(session, ServerSession):
            source = self.selected_source()
            if (fetch is self._channel_fetch and not self._closing
                    and source is not None and source.key == fetch.key):
                self.close_backend()
                self._session = session
            else:
                session.close()
            return
        backend = session.detach()
        if backend is None:
            return
        server = self.current_server()
        if (
            fetch is self._channel_fetch
            and not getattr(self, '_closing', False)
            and server
            and self._backend_key_for(server) == self._backend_key_for(fetch.server)
        ):
            self.close_backend()
            self._backend = backend
            self._backend_key = self._backend_key_for(server)
            return
        try:
            backend.close()
        except Exception:
            pass

    def channel_from_row(self, row):
        if row is None:
            return None
        return self.channel_model.channel_at(row)

    def selected_channel(self):
        channel = self.channel_from_row(self.channel_list.currentRow())
        if channel:
            return channel
        if self.channel_list.rowCount() > 0:
            return self.channel_from_row(0)
        return None

    def active_channel(self):
        """Channel the record controls apply to.

        The highlighted row wins. With no highlight, use the channel that is playing.
        """
        row = self.channel_list.currentRow()
        if row >= 0:
            channel = self.channel_from_row(row)
            if channel:
                return channel
        return getattr(self, '_playback_channel', None)

    def _channels_match(self, left, right):
        if left is None or right is None:
            return False
        if left.uuid and right.uuid and str(left.uuid) == str(right.uuid):
            return True
        return left.htsp_id is not None and left.htsp_id == right.htsp_id

    def _playing_channel(self):
        """Channel that should show as playing, or None when playback is idle."""
        channel = getattr(self, '_playback_channel', None)
        if channel is None:
            return None
        if getattr(self, '_playback_active', False) or getattr(self, '_awaiting_playback', False):
            return channel
        return None

    def _channel_description(self, channel, is_playing=False, is_recording=False):
        description = f"Channel {number_text(channel)}, {channel.name}."
        if is_playing:
            description += " Playing."
        if is_recording:
            description += " Recording."
        now_next = self._now_next.get(channel_key(channel))
        if now_next is not None and now_next.now is not None:
            description += f" Now: {now_next.now.title}."
        description += " Press Enter to play."
        return description

    def _mark_playing_channel(self, scroll=False):
        """Highlight the channel that is on, and write Playing in its status cell.

        Selection can move to another row. The playing row keeps its own color
        and status so the list still shows what is on. Channels the server is
        recording say so too, unless the user turned that off.
        """
        guide = getattr(self, '_guide', None)
        if guide is not None:
            guide.playing_changed()
        table = getattr(self, 'channel_list', None)
        if table is None:
            return
        playing = self._playing_channel()
        recording = self._recording_keys if self.channel_options['recording_status'] else set()
        listed = playing if self._playing_listed_here() else None
        self.channel_model.set_marks(listed, recording)
        if scroll and listed is not None:
            row = self.channel_model.find_row(lambda listed: self._channels_match(listed, playing))
            if row >= 0:
                index = self.channel_model.index(row, COL_NAME)
                table.scrollTo(index)
                table.setCurrentIndex(index)
        self._sync_window_title(playing)
        self._sync_toolbar()

    def _playing_listed_here(self):
        """Whether the channel list shows the server the playing channel is from."""
        server = getattr(self, '_playback_server', None)
        return server is None or server == self._channels_server

    def _sync_window_title(self, playing):
        """Put the channel that is on in the title bar, so the taskbar shows it too."""
        title = f"{playing.name} – TVHplayer" if playing is not None and playing.name else "TVHplayer"
        if self.windowTitle() != title:
            self.setWindowTitle(title)

    def show_playing_channel(self):
        """Select the channel that is on in the channel list."""
        playing = self._playing_channel()
        if playing is None:
            self.statusbar.showMessage("Nothing is playing")
            return
        if self._playing_listed_here():
            self.show_channel_in_list(playing)
            return
        # It plays from another server: list that server's channels, then show it.
        keys = [server_key(server) for server in self.servers]
        keys.extend(self._source_info(item).key for item in self._direct_sources)
        for index, key in enumerate(keys):
            if key == self._playback_server:
                self._show_playing_on_load = True
                if self.server_combo.currentIndex() != index:
                    self.server_combo.setCurrentIndex(index)
                elif self._channel_fetch is None:
                    self.fetch_channels()
                return
        self.statusbar.showMessage(f"The server {playing.name} plays from is no longer in the server list")

    def show_channel_in_list(self, channel=None, matches=None):
        """Select a channel in the list and move focus there.

        matches tells whether a listed channel is the one wanted; without it the
        channel's UUID or HTSP id decides. A search or group that hides the row
        is cleared first. A paged list is asked for the row, which is selected
        when the answer is in.
        """
        # A paged list looks for one channel at a time.
        self._jump = self._adjacent = None
        if self._catalog and matches is None:
            row = self.channel_model.find_row(lambda listed: self._channels_match(listed, channel))
            if row >= 0:
                return self._select_listed_row(row)
            self._jump = channel, self.channel_model.locate(channel.uuid), None
            self.statusbar.showMessage(f"Finding {channel.name}…", 5000)
            return True
        if matches is None:
            matches = lambda listed: self._channels_match(listed, channel)
        model = self.channel_model
        if not model.is_listed(matches):
            name = getattr(channel, 'name', None) or 'That channel'
            self.statusbar.showMessage(f"{name} is not in the channel list")
            return False
        row = model.find_row(matches)
        if row < 0:
            # A search or group leaves it out.
            if self.search_box.text():
                self.search_box.clear()
            row = model.find_row(matches)
            if row < 0 and self.tag_combo.currentIndex() != ROW_ALL:
                self.tag_combo.setCurrentIndex(ROW_ALL)
                row = model.find_row(matches)
        return row >= 0 and self._select_listed_row(row)

    def _channel_located(self, request, row, error):
        """A paged list says where the channel to jump to or to step from is."""
        if self._adjacent is not None and self._adjacent[1] is request:
            (channel, _request, step), self._adjacent = self._adjacent, None
            if request[0].is_set():
                return
            if error:
                self.statusbar.showMessage(f"{channel.name} could not be looked up. {error}")
            else:
                self._play_beside(-1 if row is None else row, step)
            return
        if self._jump is None or self._jump[1] is not request:
            return
        channel, self._jump = self._jump[0], None
        if request[0].is_set():
            # Another search, group, order or source was chosen meanwhile.
            return
        if error:
            self.statusbar.showMessage(f"{channel.name} could not be looked up. {error}")
        elif row is None:
            self.statusbar.showMessage(f"{channel.name} is not in the channel list")
        elif row >= 0:
            self._jump = channel, request, row
            self._finish_jump()
        elif self.search_box.text() or self.tag_combo.currentIndex() != ROW_ALL:
            # A search or group leaves it out.
            if self.search_box.text():
                self.search_box.clear()
            else:
                self.tag_combo.setCurrentIndex(ROW_ALL)
            self._jump = channel, self.channel_model.locate(channel.uuid), None

    def _finish_jump(self):
        """Select the row to jump to once its page is loaded."""
        if self._jump is None or self._jump[2] is None:
            return
        _channel, request, row = self._jump
        if request[0].is_set():
            self._jump = None
        elif self.channel_model.channel_at(row) is not None:
            # Asking for the row above also loads its page.
            self._jump = None
            self._select_listed_row(row)

    def _select_listed_row(self, row):
        """Select a row of the channel list, in view, and move focus there."""
        table, model = self.channel_list, self.channel_model
        if self.is_fullscreen:
            self.toggle_fullscreen()
        self.show_view(VIEW_CHANNELS)
        self.player_toolbar.sidebar_btn.setChecked(True)
        index = model.index(row, COL_NAME)
        table.setCurrentIndex(index)
        table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        table.setFocus(Qt.FocusReason.OtherFocusReason)
        found = self.channel_from_row(row)
        self.statusbar.showMessage(f"Showing {found.name if found else 'the channel'} in the channel list")
        return True

    def _visible_channel_column(self, key):
        return bool(self.channel_options['columns'].get(key))

    def _wants_now_next(self):
        return (self._visible_channel_column('now') or self._visible_channel_column('next')
                or self.channel_options['two_line'] or not self.channel_options['table'])

    def _load_channel_kinds(self, backend):
        services = []
        if self._visible_channel_column('type'):
            try:
                services = backend.list_channel_services()
            except Exception as e:
                print(f"Debug: Could not load channel services: {e}")
        self._channel_kinds = channel_kinds(self._channels, services, self._channel_tags)

    def _fetch_now_next(self):
        """Read now and next in the background, from what the server has on now."""
        if not self._wants_now_next() or not self._channels:
            self._now_next = {}
            self._now_next_loaded = False
            return
        self._start_now_next_fetch()

    def _tick_now_next(self):
        """Move the progress bars on, and fetch now/next again when a programme ends."""
        if not self._channels or not self._wants_now_next():
            return
        now = int(time.time())
        since = time.monotonic() - self._now_next_fetched
        ended = any(
            entry.now is not None and entry.now.stop and entry.now.stop <= now
            for entry in self._now_next.values()
        )
        if since >= NOW_NEXT_REFRESH_SECONDS or (ended and since >= 60):
            self._start_now_next_fetch()
        self._update_programme_cells()

    def _start_now_next_fetch(self):
        server = self.current_server()
        if self._now_next_fetch is not None or not server or not self._server_requests_ready():
            return
        fetch = NowNextFetch(server, self._channels, parent=self,
                             open_backend=self.guide_opener() or self._open_channel_backend)
        fetch.done.connect(lambda key, result, fetch=fetch: self._on_now_next_fetched(fetch, key, result))
        self._now_next_fetch = fetch
        fetch.start()

    def _on_now_next_fetched(self, fetch, key, result):
        fetch.deleteLater()
        if fetch is not self._now_next_fetch:
            return
        self._now_next_fetch = None
        if key != self._channels_server or self._closing:
            return
        # A failed fetch keeps what is shown and waits as long as a good one.
        self._now_next_fetched = time.monotonic()
        if result is not None:
            self._now_next = result
            self._now_next_loaded = True
            self._update_programme_cells()

    def _update_programme_cells(self):
        """Redraw now and next, and the progress bars, from the last fetch."""
        self.channel_model.set_programmes(
            self._now_next, self.channel_options['now_progress'], self._now_next_loaded
        )
        self._sync_toolbar()

    def _fill_channel_rows(self):
        """Rebuild the table from the fetched channels and the current settings."""
        options = self.channel_options
        if self._catalog:
            model = self.channel_model
            model.set_logos(options['logos'], self._logo_pixmaps, None)
            model.set_kinds({})
            model.set_programmes(self._now_next, options['now_progress'], self._now_next_loaded)
            model.set_catalog(self._catalog, self.search_box.text(), self._selected_group(),
                              self.direct.programme_search(self._catalog))
            if self._jump is not None:
                # The list was read again meanwhile: look in the new one.
                channel, self._jump = self._jump[0], None
                if self._catalog.owns(channel):
                    self._jump = channel, model.locate(channel.uuid), None
            if self._adjacent is not None:
                (channel, _request, step), self._adjacent = self._adjacent, None
                if self._catalog.owns(channel):
                    self._adjacent = channel, model.locate(channel.uuid), step
            self._visible_logo_timer.start()
            return
        shown = self._channels
        if options['hide_disabled']:
            shown = [channel for channel in shown if channel.enabled]
        model = self.channel_model
        # Blank space keeps names lined up, but only when some channel has a logo
        # (from the server or a matching picon).
        prepared, self._prepared_logo_references = getattr(self, '_prepared_logo_references', None), None
        if (options['logos'] and prepared is not None and prepared[0] is self._channels
                and prepared[1] == options['hide_disabled'] and prepared[2] is self.picons):
            references = prepared[3]
        else:
            references = ([self.channel_logo_reference(channel) for channel in shown]
                          if options['logos'] else None)
        logos = bool(references) and any(references)
        model.set_logos(logos, self._logo_pixmaps, self._logo_placeholder() if logos else None)
        model.set_kinds(self._channel_kinds)
        model.set_programmes(self._now_next, options['now_progress'], self._now_next_loaded)
        model.set_channels(shown, references)
        self._apply_channel_filter()
        self._visible_logo_timer.start()
        self._failed_marks_timer.start()

    def _mark_failed_channels(self):
        """Mark the listed channels whose stream failed the server's last test."""
        server = self.current_server()
        playlists = self.config.get('playlists') or []
        key = server_key(server) if server and self.config['mark_dead_channels'] else ''
        cache = (self._playlists_revision, id(self.config), key)
        if cache != self._failed_marks_for:
            self._failed_marks_for = cache
            self._failed_channels = failed_channels(playlists, key) if key and playlists else {}
        self.channel_model.set_failed(self._failed_channels)

    def _logo_placeholder(self):
        """Blank space the size of a logo, shared by every row still without one."""
        if self._placeholder_icon is None:
            self._placeholder_icon = QIcon(padded_pixmap())
        return self._placeholder_icon

    def _request_visible_logos(self):
        """Ask for the logos of the rows on screen and a screenful either side."""
        if not self.channel_options['logos']:
            return
        table = self.channel_list
        rows = table.rowCount()
        if not rows:
            return
        viewport = table.viewport()
        top = table.rowAt(0)
        bottom = table.rowAt(viewport.height() - 1)
        top = 0 if top < 0 else top
        bottom = rows - 1 if bottom < 0 else bottom
        page = max(bottom - top, 20)
        backend = None
        for row in range(max(0, top - page), min(rows, bottom + page + 1)):
            reference = self.channel_model.logo_reference_at(row)
            if not reference or reference in self._logo_pixmaps:
                continue
            if backend is None and not reference.startswith(PICON_PREFIX):
                backend = self._logo_backend()
            self._logo_for(reference, backend)

    def _update_channel_extras(self):
        """Redraw now, next, and type from what was last fetched."""
        self.channel_model.set_kinds(self._channel_kinds)
        self._update_programme_cells()

    def _logo_backend(self):
        try:
            if self.current_server() and self._server_requests_ready():
                return self.get_backend()
        except Exception as e:
            print(f"Debug: Could not reach the server for logos: {e}")
        return None

    def channel_logo_reference(self, channel):
        """The server's logo for the channel, else a matching picon, else ''."""
        reference = channel_icon_reference(channel)
        if reference or self.picons is None:
            return reference
        path = self.picons.find(channel.name)
        return f"{PICON_PREFIX}{path}" if path is not None else ''

    def _logo_for(self, reference, backend):
        """Pixmap for a logo reference, or None while it loads in the background."""
        pixmap = self._logo_pixmaps.get(reference)
        if pixmap is not None:
            return pixmap
        if reference.startswith(PICON_PREFIX):
            self.logo_loader.request_file(reference, reference[len(PICON_PREFIX):])
            return None
        # The address is found by the loader, in the background, and only for
        # a logo not cached: over HTSP it can mean logging in to the server.
        url = (lambda: backend.image_url(reference)) if backend is not None else ''
        if self._catalog and reference.startswith(('http://', 'https://')):
            url = reference
        self.logo_loader.request(self.current_server() or {}, reference, url)
        return None

    def _on_logo_loaded(self, reference, image):
        self._logo_pixmaps[reference] = QPixmap.fromImage(image)
        # Logos arrive one by one, thousands for a large list; set them on the rows together.
        self._logos_arrived.add(reference)
        if not self._logo_timer.isActive():
            self._logo_timer.start()

    def _apply_arrived_logos(self):
        arrived, self._logos_arrived = self._logos_arrived, set()
        if not self.channel_options['logos']:
            return
        # A server change in the meantime drops what had arrived.
        if any(reference in self._logo_pixmaps for reference in arrived):
            self.channel_model.logos_arrived()

    def channel_recordings_changed(self, entries):
        """The tasks pane read the server's recordings; mark channels being recorded."""
        self._dvr_entries = list(entries or [])
        guide = getattr(self, '_guide', None)
        if guide is not None:
            guide.recordings_changed(self._dvr_entries)
        keys = recording_channel_keys(self._channels, self._dvr_entries)
        if keys != self._recording_keys:
            self._recording_keys = keys
            self._mark_playing_channel()
        self._sync_record_controls()
        self._sync_awake()
        self._check_conflicts()

    def _check_conflicts(self):
        """Warn once about each group of recordings that needs more tuners than the server has."""
        server = self.current_server()
        if not server or not self._server_requests_ready():
            return
        key = server_key(server)
        cached = self._tuner_use.get(key)
        if cached is None or time.monotonic() - cached[0] > TUNER_USE_REFRESH_SECONDS:
            if key not in self._tuner_use_fetches:
                fetch = TunerUseFetch(server, self)
                fetch.done.connect(self._on_tuner_use)
                self._tuner_use_fetches[key] = fetch
                fetch.start()
            if cached is None:
                return
        groups = find_conflicts(self._dvr_entries, cached[1], int(time.time()))
        new = [group for group in groups if conflict_key(group) not in self._conflicts_shown]
        if not new or getattr(self, '_conflict_dialog', None) is not None:
            return
        group = new[0]
        self._conflicts_shown.add(conflict_key(group))
        dialog = RecordingConflictDialog(group, cached[1].tuners, self)
        self._conflict_dialog = dialog
        dialog.finished.connect(lambda result, dialog=dialog: self._conflict_answered(dialog, result))
        dialog.open()

    def _on_tuner_use(self, key, use):
        self._tuner_use_fetches.pop(key, None)
        self._tuner_use[key] = (time.monotonic(), use)
        self._check_conflicts()

    def _conflict_answered(self, dialog, result):
        self._conflict_dialog = None
        entry = dialog.chosen()
        if result != QDialog.DialogCode.Accepted or entry is None:
            return

        def failed(exc):
            QMessageBox.warning(self, "Not Enough Tuners", f"Could not change {entry.title}: {exc}")

        def done(_result, error):
            if error is not None:
                failed(error)
                return
            self.statusbar.showMessage(f"{entry.title} is now the most important recording.")
            self._refresh_tasks()

        # A slow server kept the whole window from answering until it had made the change.
        try:
            self.run_dvr_change(
                lambda backend: backend.update_dvr_entry(entry, DvrEntryUpdate(priority=PRIORITY_IMPORTANT)),
                done,
            )
        except Exception as exc:
            failed(exc)

    def _check_awake(self):
        """Read the built-in server's recordings when it is not the selected server, then decide."""
        supervisor = getattr(self, 'builtin', None)
        running = supervisor is not None and supervisor.is_running()
        if not running or is_builtin_server(self.current_server()):
            self._builtin_entries = []
        elif not self._builtin_entries_fetching:
            server = find_builtin_server(self.servers)
            if server is not None:
                self._builtin_entries_fetching = True
                threading.Thread(
                    target=self._read_builtin_entries, args=(dict(server),), name='awake-fetch', daemon=True,
                ).start()
        self._sync_awake()
        self._check_disk_space()

    def _check_disk_space(self):
        """Show a warning in the status bar while the recordings folder is nearly full.

        The disk is asked off the UI thread: a network share that has gone
        away can take seconds to answer, all that time with the window frozen.
        """
        if getattr(self, '_space_checking', False):
            self._space_check_again = True
            return
        self._space_checking = True
        self._space_check_again = False
        folder = self.config.get('local_recording_dir') or default_recording_dir()
        call = ServerCall(None, lambda _backend: free_bytes(folder), self)
        call.done.connect(lambda free, _error: self._disk_space_read(folder, free))
        call.start()

    def _disk_space_read(self, folder, free):
        self._space_checking = False
        if self._space_check_again:
            self._check_disk_space()
            return
        message = low_space_message(free, self.low_space_gb())
        label = getattr(self, 'space_warning', None)
        if label is None:
            return
        if message and message != label.text():
            announce_label(label, message)
            label.setToolTip(f"{message} in {folder}. Recordings stop when the disk is full.")
        label.setVisible(bool(message))
        if not message:
            label.setText("")

    def _read_builtin_entries(self, server):
        """Runs on the fetch thread."""
        backend = None
        entries = None
        try:
            # Over HTTP: an HTSP connection first sends every channel, which
            # took the app most of a second for 50000 channels, every 30 seconds.
            backend = create_backend(dict(server, protocol=PROTOCOL_HTTP))
            entries = backend.list_dvr_entries()
        except Exception as exc:
            print(f"Debug: Could not read the built-in server's recordings: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self._builtin_entries_read.emit(entries)
        except RuntimeError:
            pass

    def _on_builtin_entries_read(self, entries):
        self._builtin_entries_fetching = False
        if entries is not None:
            self._builtin_entries = list(entries)
        self._sync_awake()

    def _sync_awake(self):
        if self._closing:
            return
        entries = []
        server = self.current_server()
        if server_on_this_computer(server):
            entries.extend(getattr(self, '_dvr_entries', []))
        if not is_builtin_server(server):
            entries.extend(self._builtin_entries)
        reason = awake_reason(
            entries,
            int(datetime.now().timestamp()),
            local_recording=self.local_recording_running(),
            keep_for_scheduled=self.stays_awake_for_scheduled(),
        )
        if not reason and self.stays_awake_for_scheduled() and self.direct.recordings.pending():
            reason = SCHEDULED_REASON
        self.sleep_inhibitor.hold(reason)

    def _selected_group(self):
        """The paged list's group: its number, the keys of the favorite or recent channels, or None for every channel."""
        chosen = (self.tag_combo.currentData() or '') if self.channel_options['tag_filter'] else ''
        if chosen == FAVORITES:
            return self.direct.favorite_keys()
        if chosen == RECENTS:
            # A playlist's channel is found by the part after the playlist's own.
            return tuple(sorted(key.partition('-')[2] for key in self._recent_keys()))
        return int(chosen) if chosen else None

    def _recent_keys(self):
        return self.config['recent_channels'].get(self._channels_server, [])

    def _selected_channel_tag(self):
        if not self.channel_options['tag_filter']:
            return None
        uuid = self.tag_combo.currentData() or ''
        if uuid in ('', RECENTS):
            return None
        if self._catalog:
            return None if uuid == FAVORITES else self._channel_tags[int(uuid) - 1]
        if uuid == FAVORITES:
            return favourites_tag(self._channel_tags)
        for tag in self._channel_tags:
            if tag.uuid == uuid:
                return tag
        return None

    def _refresh_tag_combo(self):
        combo = self.tag_combo
        wanted = self.channel_options['tag']
        if self._catalog:
            combo.blockSignals(True)
            try:
                groups = CatalogGroups(self._catalog, len(self.direct.favorite_keys()), combo)
                combo.setModel(groups)
                combo.setCurrentIndex(groups.row_of(self.config.get('direct_groups', {}).get(self._catalog.source_id, '')))
            finally:
                combo.blockSignals(False)
            self.tag_row.follow()
            return
        combo.blockSignals(True)
        if isinstance(combo.model(), CatalogGroups):
            combo.setModel(QStandardItemModel(combo))
        try:
            combo.clear()
            # A server keeps the favorites under a tag of their own.
            favourites = favourites_tag(self._channel_tags)
            combo.addItem("Favorites", FAVORITES)
            combo.addItem("Recents", RECENTS)
            combo.addItem("All channels", "")
            if favourites is not None and wanted == favourites.uuid:
                wanted = FAVORITES
            prepared, self._prepared_tag_counts = getattr(self, '_prepared_tag_counts', None), None
            if prepared is not None and prepared[0] is self._channel_tags:
                counts = prepared[1]
            else:
                counts = tag_channel_counts(self._channels, self._channel_tags)
            for tag, count in zip(self._channel_tags, counts):
                if tag is favourites:
                    combo.setItemText(ROW_FAVORITES, f"Favorites ({count})")
                elif count:
                    combo.addItem(f"{tag.name or 'Unnamed'} ({count})", tag.uuid)
            index = combo.findData(wanted) if wanted else ROW_ALL
            combo.setCurrentIndex(index if index >= 0 else ROW_ALL)
        finally:
            combo.blockSignals(False)
        self.tag_row.follow()

    def _on_channel_tag_changed(self, index):
        if self._catalog:
            groups = self.config.setdefault('direct_groups', {})
            tag = self._selected_channel_tag()
            groups[self._catalog.source_id] = tag.name if tag else self.tag_combo.currentData() or ''
        else:
            self.channel_options['tag'] = self.tag_combo.itemData(index) or ''
        self._save_channel_options()
        self._apply_channel_filter()

    def filter_channels(self, search_text):
        """Filter channel list based on search text"""
        self._apply_channel_filter()

    def _apply_channel_filter(self):
        """Hide rows that miss the search text or the selected group."""
        search_text = self.search_box.text() if hasattr(self, 'search_box') else ""
        if self._catalog:
            self.channel_model.filter_catalog(search_text, self._selected_group())
            self.direct.reload_guide_view()
            return
        tag = self._selected_channel_tag()
        members = None
        chosen = self.tag_combo.currentData() if self.channel_options['tag_filter'] else ''
        if chosen == RECENTS:
            members = set(self._recent_keys())
        elif chosen == FAVORITES and tag is None:
            members = set()
        if tag is not None:
            members = {channel_key(channel) for channel in channels_in_tag(self._channels, tag)}
        self.channel_model.set_filter(search_text, members)
        self._visible_logo_timer.start()

    def _build_channel_list_actions(self):
        """What the channel list shows. Settings > Channels has a switch for each action here."""
        self.channel_columns_menu = QMenu(self)
        self.channel_columns_menu.setAccessibleName("Channel list columns")
        self._channel_column_actions = {}
        for key, label in COLUMN_MENU:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setChecked(self._visible_channel_column(key))
            action.toggled.connect(lambda checked, key=key: self._set_channel_column(key, checked))
            self.channel_columns_menu.addAction(action)
            self._channel_column_actions[key] = action
        group = QActionGroup(self)
        self._channel_density_actions = {}
        for density in DENSITIES:
            action = QAction(density.capitalize(), group)
            action.setCheckable(True)
            action.setChecked(self.channel_options['density'] == density)
            action.triggered.connect(lambda checked, density=density: self._set_channel_density(density))
            self._channel_density_actions[density] = action
        taller = QAction("Taller Rows", self)
        # Ctrl+= is Ctrl++ without Shift. Each key once: a key listed twice is
        # ambiguous and does nothing.
        taller.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        taller.triggered.connect(lambda: self._step_channel_density(1))
        shorter = QAction("Shorter Rows", self)
        shorter.setShortcut(QKeySequence("Ctrl+-"))
        shorter.triggered.connect(lambda: self._step_channel_density(-1))
        self.addActions([taller, shorter])
        self._channel_option_actions = {}
        for key in ('table', 'logos', 'now_progress', 'two_line', 'mark_playing', 'stripes', 'dividers',
                    'recording_status', 'tag_filter', 'hide_disabled'):
            action = QAction(key, self)
            action.setCheckable(True)
            action.setChecked(bool(self.channel_options[key]))
            action.toggled.connect(lambda checked, key=key: self._set_channel_option(key, checked))
            self._channel_option_actions[key] = action

    def channel_list_action(self, key):
        """The action that turns an option or a column of the channel list on and off."""
        return self._channel_option_actions.get(key) or self._channel_column_actions[key]

    def channel_density(self):
        return self.channel_options['density']

    def set_channel_density(self, density):
        self._set_channel_density(density)

    def reset_channel_list(self):
        self._reset_channel_list_layout()

    def _show_channel_column_menu(self, position):
        header = self.channel_list.horizontalHeader()
        self.channel_columns_menu.exec(header.mapToGlobal(position))

    def _save_channel_options(self):
        self.config['channel_list'] = channel_list_options(self.channel_options)
        self.save_config()

    def _apply_channel_columns(self):
        """Show the chosen columns in the chosen order."""
        header = self.channel_list.horizontalHeader()
        header.blockSignals(True)
        try:
            for position, key in enumerate(self.channel_options['order']):
                logical = COLUMN_INDEX[key]
                current = header.visualIndex(logical)
                if current != position:
                    header.moveSection(current, position)
            table = self.channel_options['table']
            for key, visible in self.channel_options['columns'].items():
                header.setSectionHidden(COLUMN_INDEX[key], not (visible and table))
            header.setVisible(table)
        finally:
            header.blockSignals(False)
        self._apply_channel_row_style()
        self._fit_channel_columns(measure=True)

    def _apply_channel_row_style(self):
        options = self.channel_options
        delegate = self._channel_delegate
        delegate.progress = options['now_progress']
        delegate.two_line = options['two_line']
        delegate.dividers = options['dividers']
        delegate.mark_playing = options['mark_playing']
        delegate.cards = self.channel_model.cards = not options['table']
        delegate.numbers = self._visible_channel_column('number')
        table = self.channel_list
        table.setAlternatingRowColors(options['stripes'] and options['table'])
        table.set_row_style(options['density'], options['two_line'], delegate.cards)
        table.viewport().update()

    def _fit_channel_columns(self, measure=False):
        """Size the columns the user has not resized.

        Number, status, and type fit their contents; name, now, and next share
        what is left of the list's width. ``measure`` reads the contents again,
        which is slow on a long list, so a plain resize of the pane skips it.
        """
        if self._channel_fetch is not None:
            measure = False
        table = self.channel_list
        header = table.horizontalHeader()
        widths = self.channel_options['widths']
        self._fitting_channel_columns = True
        try:
            if not self.channel_options['table']:
                self._channel_column_gap = None
                header.resizeSection(COL_NAME, table.viewport().width())
                return
            if self._channel_column_gap is not None:
                column, gap = self._channel_column_gap
                self._channel_column_gap = None
                if not header.isSectionHidden(column):
                    header.resizeSection(column, max(header.sectionSize(column) - gap, 1))
            left = table.viewport().width()
            sharing = []
            last = None
            for visual in range(header.count()):
                column = header.logicalIndex(visual)
                if header.isSectionHidden(column):
                    continue
                last = column
                key = COLUMN_KEYS[column]
                if key in widths:
                    header.resizeSection(column, widths[key])
                elif column in (COL_NAME, COL_NOW, COL_NEXT):
                    sharing.append(column)
                    continue
                elif measure:
                    header.resizeSection(
                        column, max(header.sectionSizeHint(column), table.sizeHintForColumn(column))
                    )
                left -= header.sectionSize(column)
            for place, column in enumerate(sharing):
                share = max(left // (len(sharing) - place), header.sectionSizeHint(column))
                header.resizeSection(column, share)
                left -= share
            if not sharing and last is not None and left > 0:
                # Every column has its width: the last one runs on to the list's edge,
                # so a selected row does too. Not saved as the user's width.
                header.resizeSection(last, header.sectionSize(last) + left)
                self._channel_column_gap = (last, left)
        finally:
            self._fitting_channel_columns = False

    def _channel_column_resized(self, column, old_size, new_size):
        """Keep a width the user dragged a column to."""
        if self._fitting_channel_columns or new_size <= 0:
            return
        header = self.channel_list.horizontalHeader()
        if header.isSectionHidden(column):
            return
        if self._channel_column_gap is not None and self._channel_column_gap[0] == column:
            self._channel_column_gap = None
        self.channel_options['widths'][COLUMN_KEYS[column]] = new_size
        self._channel_width_save_timer.start()
        # The columns still sharing the width make room or fill the gap.
        self._fit_channel_columns()

    def _channel_columns_moved(self, logical, old_visual, new_visual):
        header = self.channel_list.horizontalHeader()
        self.channel_options['order'] = [
            COLUMN_KEYS[header.logicalIndex(visual)] for visual in range(header.count())
        ]
        self._save_channel_options()
        # Another column may be last now.
        self._fit_channel_columns()

    def _set_channel_column(self, key, visible):
        had_now_next = self._wants_now_next()
        self.channel_options['columns'][key] = bool(visible)
        self._save_channel_options()
        self._apply_channel_columns()
        if not visible or not self._channels:
            return
        if key in ('now', 'next') and not had_now_next:
            self._fetch_now_next()
        backend = self._logo_backend()
        if backend is None:
            return
        if key == 'type':
            self._load_channel_kinds(backend)
        self._update_channel_extras()
        self._mark_playing_channel()

    def _set_channel_option(self, key, value):
        had_now_next = self._wants_now_next()
        self.channel_options[key] = bool(value)
        self._save_channel_options()
        if key in ('logos', 'hide_disabled'):
            self._reload_channel_rows()
        elif key == 'now_progress':
            self._apply_channel_row_style()
            self._update_channel_extras()
        elif key in ('two_line', 'stripes', 'dividers', 'mark_playing'):
            self._apply_channel_row_style()
        elif key == 'recording_status':
            self._mark_playing_channel()
        elif key == 'table':
            if not value:
                # Without a header there would be no way back to the channels' own order.
                self.channel_list.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
            self._apply_channel_columns()
            self._visible_logo_timer.start()
        elif key == 'tag_filter':
            self.tag_row.setVisible(bool(value))
            self._apply_channel_filter()
        if not had_now_next and self._wants_now_next():
            self._fetch_now_next()

    def _set_channel_density(self, density):
        if density not in DENSITIES:
            return
        action = self._channel_density_actions[density]
        if not action.isChecked():
            action.setChecked(True)
        if density == self.channel_options['density']:
            return
        self.channel_options['density'] = density
        self._save_channel_options()
        # Keep the selected channel where the user can see it as every row moves.
        table = self.channel_list
        current = table.currentIndex()
        self._apply_channel_row_style()
        if current.isValid():
            table.scrollTo(current)
        self._visible_logo_timer.start()
        self.statusbar.showMessage(f"Channel rows: {action.text().replace('&', '')}", 2000)

    def _step_channel_density(self, step):
        """One row size taller (+1) or shorter (-1), stopping at the ends."""
        position = DENSITIES.index(self.channel_options['density']) + step
        if 0 <= position < len(DENSITIES):
            self._set_channel_density(DENSITIES[position])

    def _reload_channel_rows(self):
        """Rebuild the rows from fetched data, keeping the selection and scroll place."""
        table = self.channel_list
        selected = self.channel_from_row(table.currentRow())
        scroll = table.verticalScrollBar().value()
        self._fill_channel_rows()
        self._mark_playing_channel()
        if selected is not None:
            row = self.channel_model.find_row(lambda listed: self._channels_match(listed, selected))
            if row >= 0:
                table.setCurrentCell(row, COL_NAME)
        table.verticalScrollBar().setValue(scroll)

    def _reset_channel_list_layout(self):
        had_type = self._visible_channel_column('type')
        had_now_next = self._wants_now_next()
        self.channel_options = channel_list_options(None)
        for key, action in self._channel_column_actions.items():
            action.blockSignals(True)
            action.setChecked(self._visible_channel_column(key))
            action.blockSignals(False)
        for key, action in self._channel_option_actions.items():
            action.blockSignals(True)
            action.setChecked(bool(self.channel_options[key]))
            action.blockSignals(False)
        self._channel_density_actions[self.channel_options['density']].setChecked(True)
        self._save_channel_options()
        self._apply_channel_columns()
        if self._channels and self._wants_now_next() and not had_now_next:
            self._fetch_now_next()
        backend = self._logo_backend() if self._channels else None
        if backend is not None:
            if self._visible_channel_column('type') and not had_type:
                self._load_channel_kinds(backend)
        self.tag_row.setVisible(self.channel_options['tag_filter'])
        self._refresh_tag_combo()
        self._reload_channel_rows()

    def fetch_channels(self, keep_place=False, refresh=True):
        """Load the channel list from the current server in the background.

        With keep_place, a reload of the same server keeps the selected row and
        the scroll position instead of moving to the playing channel. Without
        refresh, a playlist's saved list is opened and its provider not asked.
        """
        # A fetch still running for an earlier request is ignored when it ends.
        previous = self._channel_fetch
        self._channel_fetch = None
        if previous is not None and hasattr(previous, 'cancel'):
            previous.cancel()
        self.channel_busy.hide()
        # The built-in server has one Record button; others a menu of two kinds.
        self._sync_record_controls()
        server = self.current_server()
        source = self._direct_source()
        if source is not None:
            info = self._source_info(source)
            server = {'url': info.key, 'name': info.name}
        self._sync_source_actions()
        if not server:
            self._clear_channels()
            self._show_channel_state("Add a TV source, or choose one above.")
            self.channel_state.add_btn.show()
            self.statusbar.showMessage("Choose a TV source")
            return
        if is_builtin_server(server) and not self._server_requests_ready():
            self._clear_channels()
            supervisor = getattr(self, 'builtin', None)
            if supervisor is None:
                message = "Built-in server is not available in this build."
                self._show_channel_state(message)
                self.statusbar.showMessage(message)
                return
            if not supervisor.available:
                message = "Built-in Tvheadend is not packaged in this build."
                self._show_channel_state(message)
                self.statusbar.showMessage(message)
                print("Debug: Built-in Tvheadend binary was not found in this build.")
                return
            if getattr(supervisor, 'disabled', False):
                self._show_builtin_problem()
                self.statusbar.showMessage('The built-in server needs attention.')
                return
            self._show_channel_state('Loading channels', busy=True)
            self.statusbar.showMessage('Starting the built-in server…')
            supervisor.start()
            return
        print(f"Debug: Fetching channels from server: {server['url']}")
        self._watch_stream_log()
        refresh = keep_place and refresh or self._refresh_direct
        self._refresh_direct = False
        if source is None:
            fetch = ChannelFetch(
                server,
                kinds=self._visible_channel_column('type'),
                now_next=self._wants_now_next(),
                open_backend=self._open_channel_backend,
                parent=self,
            )
        else:
            # Keep the saved selection available during offline Xtream cache upgrades.
            need_key = self._play_on_start or source.source_type == 'xc'
            last_key = self.config['last_channel'].get('key') if need_key else None
            fetch = ChannelFetch(
                server, parent=self, session=self._open_source_session(source, refresh, last_key))
        fetch.keep_place = keep_place
        fetch.refreshed = refresh or source is not None and not source.last_updated
        if source:
            def progress(message):
                if fetch is self._channel_fetch and not self._closing:
                    self.statusbar.showMessage(message)

            fetch.progress.connect(progress)
        fetch.loaded.connect(lambda result, fetch=fetch: self._on_channels_loaded(fetch, result))
        fetch.failed.connect(lambda message, fetch=fetch: self._on_channels_failed(fetch, message))
        self._channel_fetch = fetch
        if self._channels and self._channels_server == fetch.key:
            self.channel_busy.show()
        else:
            self._clear_channels()
            if is_builtin_server(server):
                caption = 'Loading channels'
            else:
                caption = f"Loading channels from {server.get('name') or 'the server'}…"
            self._show_channel_state(caption, busy=True)
        self.statusbar.showMessage("Opening playlist…" if source else "Connecting to server...")
        fetch.start()

    def _open_channel_backend(self, server):
        return create_backend(server)

    def _on_channels_loaded(self, fetch, result):
        """Prepare the channels that came in off the UI thread, then show them.

        Counting the channels of each group, finding each channel's kind and
        logo took 700 ms for 58,868 channels in 1,034 groups, with the window
        frozen: a menu clicked meanwhile opened only afterwards. The load
        counts as running until the list is in, so live updates wait for it.
        """
        if fetch is not self._channel_fetch or getattr(fetch, 'preparing', False):
            fetch.deleteLater()
            self._adopt_backend(fetch)
            return
        fetch.preparing = True
        backend = fetch.backend
        hide_disabled = self.channel_options['hide_disabled']
        logos = self.channel_options['logos']
        picons = self.picons

        def logo_reference(channel):
            reference = channel_icon_reference(channel)
            if reference or picons is None:
                return reference
            path = picons.find(channel.name)
            return f"{PICON_PREFIX}{path}" if path is not None else ''

        def prepare(_backend):
            if hasattr(backend, 'channel_snapshot'):
                # Everything the connection holds now, including what arrived
                # while tags and programmes were read.
                snapshot = backend.channel_snapshot()
                if snapshot is not None:
                    result['channels'], result['tags'] = snapshot
                    result['tags'] = [tag for tag in result['tags'] if tag.enabled]
            if result.get('catalog'):
                result['kinds'] = {}
                return result
            channels, tags = result['channels'], result['tags']
            result['kinds'] = channel_kinds(channels, result['services'], tags)
            result['tag_counts'] = (tags, tag_channel_counts(channels, tags))
            if logos:
                shown = [channel for channel in channels if channel.enabled] if hide_disabled else channels
                result['logo_references'] = (
                    channels, hide_disabled, picons, [logo_reference(channel) for channel in shown],
                )
            return result

        def prepared(_result, error):
            if error is not None:
                print(f"Debug: Preparing the channel list failed: {error}")
            self._channels_prepared(fetch, result)

        call = ServerCall(None, prepare, self)
        call.done.connect(prepared)
        call.start()

    def _channels_prepared(self, fetch, result):
        fetch.deleteLater()
        self._adopt_backend(fetch)
        if fetch is not self._channel_fetch or getattr(self, '_closing', False):
            return
        self._channel_fetch = None
        # A background refresh for the previous channel snapshot must not
        # overwrite EPG data obtained by this Reload.
        self._now_next_fetch = None
        self.channel_busy.hide()
        # Any load counts: a reload for shown or hidden channels waits its turn after it.
        self._last_channel_reload = time.monotonic()
        reload = bool(self._channels) and self._channels_server == fetch.key
        url = fetch.server.get('url')
        if url != self._logo_server:
            self.logo_loader.forget()
            self._logo_pixmaps.clear()
            self._logo_server = url
        self._catalog = result.get('catalog')
        self._channels = result['channels']
        self._live_channels = {channel.htsp_id: channel for channel in self._channels}
        self._channels_server = fetch.key
        self._channel_tags = result['tags']
        kinds = result.get('kinds')
        self._channel_kinds = (kinds if kinds is not None
                               else channel_kinds(self._channels, result['services'], self._channel_tags))
        self._prepared_tag_counts = result.get('tag_counts')
        self._prepared_logo_references = result.get('logo_references')
        if result['now_next'] is not None:
            self._now_next = result['now_next']
            self._now_next_loaded = bool(fetch._now_next and self._channels)
        elif not reload:
            # Another server: never show stale programme data from the old one.
            self._now_next = {}
            self._now_next_loaded = False
        self._now_next_fetched = time.monotonic()
        self._recording_keys = recording_channel_keys(self._channels, getattr(self, '_dvr_entries', []))
        source = self._direct_source()
        if self._catalog and source is not None:
            if getattr(fetch, 'refreshed', False):
                source.last_updated = time.time()
            self.direct.source_loaded(source, self._catalog)
            self._store_direct_sources()
            self.save_config()
        self._refresh_tag_combo()
        if reload and fetch.keep_place:
            self._reload_channel_rows()
        else:
            self._fill_channel_rows()
            self._mark_playing_channel(scroll=True)
        if fetch._now_next and self._channels:
            self._start_now_next_fetch()
        if self._channels:
            if is_builtin_server(fetch.server) and not self.config.get('setup_completed'):
                self.config['setup_completed'] = True
                self.save_config()
            self._show_channel_list()
        elif is_builtin_server(fetch.server):
            self._show_channel_state(
                "The built-in server has no channels yet. Add some with Add TV Source… in the menu."
            )
            if self.config.get('setup_completed'):
                self.config['setup_completed'] = False
                self.save_config()
            if not self.config.get('setup_dismissed') and not self._setup_offer_this_session:
                # Cancellation allows another offer next launch, not on every reload.
                self._setup_offer_this_session = True
                QTimer.singleShot(0, self._offer_channel_setup)
        else:
            self._show_channel_state("This server has no channels yet.")
        if is_builtin_server(fetch.server) and getattr(self.builtin, 'startup_warnings', []):
            self.statusbar.showMessage('Channels loaded. Some server preferences need attention; open Server Log for details.')
        else:
            self.statusbar.showMessage("Channels loaded successfully")
        self._guide_channels_changed()
        self._channel_list_settled()
        self.server_guide.refresh()
        # It waited for this connection instead of opening its own.
        self.tasks_pane.refresh()
        if self._show_playing_on_load:
            self._show_playing_on_load = False
            if fetch.key == self._playback_server:
                self.show_playing_channel()
        if self._play_on_start:
            self._play_on_start = False
            self._play_last_channel(fetch.key)

    def _play_last_channel(self, server):
        last = self.config['last_channel']
        if last.get('server') != server or self._playback_channel is not None:
            return
        if self._catalog:
            if self._catalog.last_channel:
                self.play_channel_by_data(self._catalog.last_channel)
            return
        for channel in self._channels:
            if channel_key(channel) == last.get('key'):
                self.play_channel_by_data(channel)
                return

    def _on_channels_failed(self, fetch, message):
        fetch.deleteLater()
        if fetch is not self._channel_fetch:
            return
        self._channel_fetch = None
        self._show_playing_on_load = False
        self.channel_busy.hide()
        name = fetch.server.get('name') or 'the server'
        if self._channels and self._channels_server == fetch.key:
            # Keep the list from the last load; it is still useful.
            self.statusbar.showMessage(f"Could not refresh channels from {name}: {message}")
            return
        self._clear_channels()
        if self._direct_source():
            self._show_channel_state(f"Could not open {name}.\n{message}", retry=True)
            self.statusbar.showMessage("Could not open playlist")
            self._channel_list_settled()
            return
        self._show_channel_state(f"Could not connect to {name}.\n{message}", retry=True)
        self.statusbar.showMessage(f"Could not connect to {name}")
        self._channel_list_settled()

    def _clear_channels(self):
        self._catalog = None
        self.direct.source_closed()
        self._channels = []
        self._live_channels = {}
        self._channels_server = None
        self._channel_tags = []
        self._channel_kinds = {}
        self._now_next = {}
        self._now_next_loaded = False
        self.channel_model.set_channels([])
        self._refresh_tag_combo()
        self._guide_channels_changed()

    def _poll_channel_metadata(self):
        """Deliver coalesced HTSP updates on the Qt thread, including initial sync."""
        if getattr(self, '_closing', False):
            return
        server = self.current_server()
        if not server or not self._server_requests_ready():
            return
        fetch = self._channel_fetch
        backend = fetch.backend if fetch is not None else getattr(self, '_backend', None)
        expected = self._backend_key_for(fetch.server) if fetch is not None else self._backend_key
        if expected != self._backend_key_for(server):
            return
        if fetch is None and getattr(backend, 'metadata_disconnected', False):
            if time.monotonic() >= self._metadata_retry_at:
                self._metadata_retry_at = time.monotonic() + 5
                self.fetch_channels(keep_place=True)
            return
        take = getattr(backend, 'take_channel_changes', None)
        if take is None:
            return
        if fetch is not None:
            # A list being loaded appears whole when it is in. Showing it in
            # pieces meant a list that was incomplete for searching and
            # scrolling, while the work of adding the pieces made the window
            # pause twice as long. Only the count is shown meanwhile.
            now = time.monotonic()
            if now - getattr(fetch, 'counted_at', 0.0) >= 0.5:
                fetch.counted_at = now
                received = getattr(backend, 'pending_channel_count', 0)
                if received:
                    self.statusbar.showMessage(f'Loading channels… {received:,} received')
            return
        changes, tags, reset = take(limit=2000)
        if not changes and tags is None and not reset:
            return
        if reset:
            self._clear_channels()
        self._channels_server = server_key(server)
        updates = {}
        # Whether any change can alter how many channels a group has. Most are
        # a channel's programme changing, which does not; counting every
        # group again for each of those held up the window for 200-350 ms on
        # a server with tens of thousands of channels.
        regroup = False
        guide_changed = reset or tags is not None
        for channel_id, channel in changes.items():
            old = self._live_channels.pop(channel_id, None)
            if not regroup and not _same_groups(old, channel):
                regroup = True
            if not guide_changed and (old is None or channel is None or
                    (old.name, old.number, old.number_minor, old.icon, old.enabled) !=
                    (channel.name, channel.number, channel.number_minor, channel.icon, channel.enabled)):
                guide_changed = True
            if old is not None:
                old_key = channel_key(old)
                updates[old_key] = None
                self._channel_kinds.pop(old_key, None)
                if channel is None or channel_key(channel) != old_key:
                    self._now_next.pop(old_key, None)
            if channel is not None:
                self._live_channels[channel_id] = channel
                updates[channel_key(channel)] = (
                    channel if channel.enabled or not self.channel_options['hide_disabled'] else None
                )
        self._channels = list(self._live_channels.values())
        if tags is not None:
            self._channel_tags = [tag for tag in tags if tag.enabled]
        if tags is not None or (regroup and self._channel_tags):
            self._refresh_tag_combo()
        changed_channels = [channel for channel in changes.values() if channel is not None]
        self._channel_kinds.update(channel_kinds(changed_channels, (), self._channel_tags))
        self.channel_model.set_kinds(self._channel_kinds)
        references = {key: self.channel_logo_reference(channel) for key, channel in updates.items()
                      if channel is not None} if self.channel_options['logos'] else {}
        if any(references.values()):
            self.channel_model.set_logos(True, self._logo_pixmaps, self._logo_placeholder())
        # Rows go in their sorted places, many of them above the ones on
        # screen: keep the channel at the top of the list where it is.
        table = self.channel_list
        anchor = ''
        if table.verticalScrollBar().value() > 0:
            top = table.rowAt(0)
            anchor = self.channel_model.key_at(top) if top >= 0 else ''
        self.channel_model.update_channels(updates, references)
        # Programme IDs change in a flood during guide imports. They do not
        # change group membership; avoid scanning every channel per batch.
        if regroup or tags is not None or reset:
            self._apply_channel_filter()
        if anchor:
            row = self.channel_model.row_of_key(anchor)
            if row >= 0:
                table.scrollTo(self.channel_model.index(row, COL_NAME),
                               QAbstractItemView.ScrollHint.PositionAtTop)
        if self._channels:
            self._show_channel_list()
        if guide_changed or regroup:
            self._guide_channels_changed()
        self._visible_logo_timer.start()

    def _show_channel_state(self, text, busy=False, retry=False):
        """Put a message, and a spinner or Retry button, where the channel list is."""
        stack = self.channel_stack
        focus = QApplication.focusWidget()
        had_focus = focus is not None and (focus is stack or stack.isAncestorOf(focus))
        self.channel_state.show_state(text, busy=busy, retry=retry)
        stack.setCurrentWidget(self.channel_state)
        if had_focus and retry:
            self.channel_state.retry_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_channel_list(self):
        stack = self.channel_stack
        if stack.currentWidget() is self.channel_list:
            return
        focus = QApplication.focusWidget()
        had_focus = focus is not None and (focus is stack or stack.isAncestorOf(focus))
        stack.setCurrentWidget(self.channel_list)
        if had_focus:
            self.channel_list.setFocus(Qt.FocusReason.OtherFocusReason)

    @staticmethod
    def _event_on_now(now_next):
        """The programme on now in ``now_next``, if it can be recorded by its event."""
        event = now_next.now if now_next is not None else None
        now = time.time()
        if event is None or not event.event_id or not event.start <= now < event.stop:
            return None
        return event

    def _with_programme_on_now(self, channel, then):
        """Call ``then(event)`` with the channel's programme on now.

        It comes from the list's guide data, or else from the server, asked
        in the background so a slow server does not hold up the window.
        """
        key = channel_key(channel)
        if key in self._now_next or self._direct_source():
            then(self._event_on_now(self._now_next.get(key)))
            return

        def answered(result, error):
            if error is not None:
                print(f"Debug: No programme information for {channel.name}: {error}")
            then(self._event_on_now(result))

        server = self.current_server()
        self.call_server(
            lambda backend: self.server_guide.fill(server, backend).get_now_next([channel]).get(key), answered)

    def start_recording(self, channel=None):
        """Record on the server: the selected channel, or ``channel``.

        The built-in server saves on this computer, so its Record window also
        offers to start where the player is behind live, as recording to this
        computer does.
        """
        if not self._supports(Capability.SERVER_RECORDING):
            self.statusbar.showMessage("Recording is not available for this source.")
            return
        print("Debug: Starting recording")
        if self._asking_to_record:
            self.statusbar.showMessage("Still waiting for the server")
            return
        try:
            # Actions pass their checked state.
            if isinstance(channel, dict):
                channel = Channel.from_raw(channel)
            if not isinstance(channel, Channel):
                channel = self.selected_channel()
            if not channel:
                print("Debug: No channel selected for recording")
                self.statusbar.showMessage("Please select a channel to record")
                return

            if not self.server_recordings_ready():
                return
            point = None
            if is_builtin_server(self.current_server()) and not self._local_jobs_for(channel):
                point = self._timeshift_point(channel)
            self._asking_to_record = True
            self.statusbar.showMessage(f"Asking the server about {channel.name}…")
            self._with_programme_on_now(channel, lambda event: self._record_on_server(channel, event, point))
        except Exception as e:
            self._recording_failed(e)

    def _record_on_server(self, channel, programme, point=None):
        """Ask how long to record, then have the server record it.

        With ``point``, the built-in server's window can record from the
        timeshift instead, as recording to this computer does.
        """
        try:
            builtin = is_builtin_server(self.current_server())
            folder = self.local_recording_dir() if builtin else None
            duration_dialog = RecordingDurationDialog(self, channel, programme, save_dir=folder, builtin=builtin)
            if point is not None:
                duration_dialog.set_timeshift_start(point.behind)
            if duration_dialog.exec() != QDialog.DialogCode.Accepted:
                print("Debug: Recording cancelled by user")
                self._asking_to_record = False
                self.statusbar.clearMessage()
                return
            if point is not None and duration_dialog.records_from_buffer():
                self._asking_to_record = False
                self._record_from_buffer(
                    channel, folder, point, duration_dialog.get_duration(), duration_dialog.programme_event())
                return

            event = duration_dialog.programme_event()
            if event is not None:
                # The server records the programme and stops when it ends.
                until = datetime.fromtimestamp(event.stop).strftime('%H:%M')
                request = lambda backend: record_programme(backend, channel, event)
                status = f"Recording started for: {channel.name} ({event.title}, until {until})"
                picture = f"Recording {event.title} (until {until})"
            else:
                duration = duration_dialog.get_duration()
                now = int(datetime.now().timestamp())
                title = instant_recording_title(channel.name, datetime.fromtimestamp(now))
                request = lambda backend: backend.create_dvr_entry(
                    channel,
                    now,
                    now + duration,
                    title=title,
                    description='Recorded via TVHplayer',
                    comment='Instant recording via TVHplayer',
                )
                duration_minutes = duration // 60
                status = f"Recording started for: {channel.name} ({duration_minutes} minutes)"
                picture = f"Recording {channel.name} ({duration_minutes} min)"

            def created(_result, error):
                self._asking_to_record = False
                if error is not None:
                    self._recording_failed(error)
                    return
                self.statusbar.showMessage(status)
                self._show_on_picture(picture)
                self.start_recording_indicator()
                self._refresh_tasks()

            self.statusbar.showMessage(f"Asking the server to record {channel.name}…")
            self.call_server(request, created)
        except Exception as e:
            self._recording_failed(e)

    def _recording_failed(self, error):
        self._asking_to_record = False
        print(f"Debug: Recording error: {error}")
        self.statusbar.showMessage(f"Recording error: {error}")

    def _show_muted(self, muted):
        self.controls_bar.set_muted(muted)
        if getattr(self, 'mini_player', None) is not None:
            self.mini_player.set_muted(muted)

    def toggle_playback(self):
        """The Play/Stop button and P: stop what plays, or play the selected channel."""
        if self._playback_active or self._awaiting_playback:
            self.stop_playback()
        else:
            self.play_channel_by_data(self.selected_channel())

    def _sync_play_button(self):
        playing = bool(getattr(self, '_playback_active', False) or getattr(self, '_awaiting_playback', False))
        for bar in (getattr(self, 'controls_bar', None), getattr(self, 'mini_player', None)):
            if bar is not None:
                bar.set_playing(playing)

    def _timeshift_state(self):
        """The player's ``Timeshift`` while a channel plays here, else None.

        A channel keeps its last state when the player cannot say for a moment,
        so the controls do not blink while a seek settles.
        """
        player = getattr(self, 'player', None)
        if (
            player is None
            or not getattr(self, '_playback_active', False)
            or getattr(self, '_awaiting_playback', False)
            or self.cast_manager.is_connected
        ):
            self._held_timeshift = None
            return None
        state = player.timeshift() or getattr(self, '_held_timeshift', None) or Timeshift(False, 0.0, 0.0)
        self._held_timeshift = state
        return state

    def _sync_timeshift(self):
        """Show the timeshift controls while they work, and follow how far behind live the picture is."""
        timer = getattr(self, '_timeshift_timer', None)
        if timer is None:
            return
        state = self._timeshift_state()
        playing_here = getattr(self, '_playback_active', False) and not self.cast_manager.is_connected
        if playing_here and not timer.isActive():
            timer.start()
        elif not playing_here:
            timer.stop()
        shown = state is not None
        self.controls_bar.set_timeshift(state)
        if shown != getattr(self, '_timeshift_shown', None):
            self._timeshift_shown = shown
            if getattr(self, 'is_fullscreen', False):
                bar = getattr(self, 'floating_bar', None)
                if bar is not None:
                    bar.place()

    def toggle_pause(self):
        state = self._timeshift_state()
        if state is None:
            return
        paused = not state.paused
        self.player.set_paused(paused)
        self.statusbar.showMessage("Paused" if paused else "Resumed")
        self._sync_timeshift()

    def skip_timeshift(self, seconds):
        if self._timeshift_state() is None:
            return
        if not self.player.skip(seconds):
            self.statusbar.showMessage(
                "Nothing more buffered to go back to" if seconds < 0 else "Already live")
        self._sync_timeshift()

    def seek_timeshift(self, behind):
        """Go to this many seconds behind live, as the seek bar counts."""
        state = self._timeshift_state()
        if state is None:
            return
        self.player.skip(state.behind - behind)
        self._sync_timeshift()

    def go_live(self):
        if self._timeshift_state() is None:
            return
        self.player.go_live()
        self.statusbar.showMessage("Live")
        self._sync_timeshift()

    def _server_recordings_for(self, channel):
        """Running server recordings of channel."""
        if channel is None:
            return []
        return [
            entry for entry in getattr(self, '_dvr_entries', None) or []
            if entry.category() == 'recording' and entry.matches_channel(channel)
        ]

    def _sync_record_controls(self):
        """Show Stop recording only while the active channel records.

        Recordings of other channels are listed, and stopped, in Tasks.
        """
        bar = getattr(self, 'controls_bar', None)
        if bar is None:
            return
        server_side = self._supports(Capability.SERVER_RECORDING)
        here = self._supports(Capability.LOCAL_RECORDING)
        bar.record_btn.setEnabled(server_side or here)
        bar.set_single_record(is_builtin_server(self.current_server()))
        channel = self.active_channel()
        local = bool(self._local_jobs_for(channel))
        bar.set_recording(
            bool(self._server_recordings_for(channel)), local,
            channel.name if channel is not None else '',
            local_here=local,
        )
        if not server_side:
            bar.record_server_action.setEnabled(False)
        if not here:
            bar.record_local_action.setEnabled(False)

    def local_recording_running(self):
        return any(job.is_running for job in getattr(self, 'local_jobs', None) or [])

    def _local_jobs_for(self, channel):
        """Running local recordings of channel."""
        if channel is None:
            return []
        key = channel_key(channel)
        return [
            job for job in getattr(self, 'local_jobs', None) or []
            if job.is_running and job.channel is not None and channel_key(job.channel) == key
        ]

    def stop_any_recording(self):
        """Stop recording ends the active channel's recording, and asks only when both kinds run."""
        channel = self.active_channel()
        server = bool(self._server_recordings_for(channel))
        local = bool(self._local_jobs_for(channel))
        if server and local:
            bar = self.controls_bar
            bar.popup_above(bar.stop_menu, bar.recording_group)
        elif local:
            self.stop_local_recording()
        else:
            self.stop_recording()

    def stop_both_recordings(self):
        self.stop_recording()
        self.stop_local_recording()

    def stop_playback(self):
        """Stop current playback"""
        print("Debug: Stopping playback")
        self._play_generation += 1
        self._pending_play_row = None
        self._jump = self._adjacent = None
        self._stream = None
        self._stop_start_watch()
        self._awaiting_playback = False
        self._playback_active = False
        self._playback_channel = None
        self._mark_playing_channel()
        self._set_playback_spinner(False)
        self._sync_play_button()
        if self.cast_manager.is_connected:
            self.cast_manager.stop()
        else:
            self.player.stop()
        self._protect_video_surface(False)
        self.statusbar.showMessage("Playback stopped")

    def _set_idle_splash(self, visible):
        """Show the logo overlay only when nothing is playing."""
        if not hasattr(self, 'idle_splash'):
            return
        if visible:
            self.idle_splash.setGeometry(self.player_container.rect())
            self._sync_cast_caption()
            self.idle_splash.show()
            self.idle_splash.raise_()
            spinner = getattr(self, 'playback_spinner', None)
            if spinner is not None and spinner.isVisible():
                spinner.raise_()
        else:
            self.idle_splash.clear_caption()
            self.idle_splash.setAccessibleName("")
            self.idle_splash.hide()

    def _sync_cast_caption(self):
        """Name the receiver under the logo once it is actually playing."""
        splash = getattr(self, 'idle_splash', None)
        if splash is None:
            return
        manager = getattr(self, 'cast_manager', None)
        playing_on = (
            manager is not None
            and manager.is_connected
            and getattr(self, '_playback_active', False)
            and not getattr(self, '_awaiting_playback', False)
        )
        if playing_on:
            splash.set_playing_on(manager.connected_name)
        else:
            splash.clear_caption()

    def _set_playback_spinner(self, visible):
        """Show a spinner from the play request until the picture starts."""
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is None:
            return
        if visible:
            already = spinner.isVisible() and not spinner.showing_problem()
            spinner.setGeometry(self.player_container.rect())
            spinner.set_running(True)
            if not already:
                announce(spinner, "Starting playback")
        else:
            spinner.set_running(False)
            spinner.setAccessibleName("")

    def _show_playback_wait(self, watch=True):
        """Cover the player until mpv reports that playback has started.

        ``watch`` follows the server's status meanwhile; a cast device reports its own.
        """
        self._awaiting_playback = True
        if hasattr(self, '_splash_idle_timer'):
            self._splash_idle_timer.stop()
        self._set_idle_splash(True)
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is not None:
            spinner.set_caption(STARTING)
        self._set_playback_spinner(True)
        self._sync_play_button()
        if watch:
            self._watch_start()
        else:
            self._stop_start_watch()

    def _watch_start(self):
        """Show what the server says about the channel while it starts."""
        channel = getattr(self, '_playback_channel', None)
        generation = getattr(self, '_play_generation', 0)
        current = getattr(self, '_start_watch', None)
        if current is not None and channel is not None and current.start_of == (generation, channel):
            # The same start, now past asking for the stream address: keep its watch and connection.
            return
        self._stop_start_watch()
        server = self.current_server()
        if channel is None or not server:
            return
        watch = StartWatch(server, channel.name, self)
        watch.start_of = (generation, channel)
        watch.caption.connect(lambda text, watch=watch: self._on_start_caption(watch, text))
        watch.signal.connect(lambda level, words, watch=watch: self._on_start_signal(watch, level, words))
        self._start_signal = ('', '')
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is not None:
            spinner.set_signal('', '')
        watch.give_up.connect(lambda watch=watch: self._on_start_given_up(watch))
        self._start_watch = watch
        watch.start()

    def _stop_start_watch(self):
        watch = getattr(self, '_start_watch', None)
        if watch is not None:
            watch.stop()
        self._start_watch = None

    def _on_start_caption(self, watch, text):
        if watch is not getattr(self, '_start_watch', None) or not self._awaiting_playback:
            return
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is not None:
            spinner.set_caption(text)
        channel = getattr(self, '_playback_channel', None)
        if channel is not None:
            self.statusbar.showMessage(f"{channel.name}: {text}")

    def _on_start_signal(self, watch, level, words):
        if watch is not getattr(self, '_start_watch', None) or not self._awaiting_playback:
            return
        self._start_signal = (level, words)
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is not None:
            spinner.set_signal(level, words)

    def _on_start_given_up(self, watch):
        if watch is not getattr(self, '_start_watch', None) or not self._awaiting_playback:
            return
        channel = getattr(self, '_playback_channel', None)
        name = channel.name if channel is not None else 'This channel'
        level, words = getattr(self, '_start_signal', ('', ''))
        stream = getattr(self, '_stream', None)
        self.stop_playback()
        if stream is not None and stream['scrambled']:
            self._show_playback_problem(f"{name} could not start: {stream['scrambled']}")
        elif stream is not None and stream['dns']:
            self._show_playback_problem(f"{name} is not working right now. {server_problem(stream['dns'])}")
        elif level and level != SIGNAL_GOOD:
            self._show_playback_problem(f"{name} is not working right now. {words}.")
        else:
            self._show_playback_problem(f"{name} is not working right now. Try another channel.")

    def _protect_video_surface(self, playing):
        """While a channel is on, keep the splash and spinner in sync with the picture."""
        self._playback_active = playing
        self._sync_play_button()
        self._sync_timeshift()
        if hasattr(self, '_splash_idle_timer'):
            self._splash_idle_timer.stop()
        waiting = bool(getattr(self, '_awaiting_playback', False))
        casting = self.cast_manager.is_connected
        self._set_idle_splash(casting or (not playing) or waiting)
        if waiting:
            self._set_playback_spinner(True)

    def _show_on_picture(self, text):
        """Repeat a status message over the video, where it shows in fullscreen too.

        Only while a picture is on screen; the status bar keeps the message for screen readers.
        """
        if (
            getattr(self, '_playback_active', False)
            and getattr(self, 'player', None) is not None
            and not self.cast_manager.is_connected
        ):
            self.player.show_message(text)

    def _on_playback_started(self, casting=False):
        if self._closing:
            return
        if self.cast_manager.is_connected and not casting:
            return
        stream = getattr(self, '_stream', None)
        if stream is not None:
            stream['started'] = True
        self._stop_start_watch()
        self._awaiting_playback = False
        self._set_playback_spinner(False)
        self._protect_video_surface(True)
        self._mark_playing_channel()
        if not self.cast_manager.is_connected:
            for name, delay in (('hw_check_timer', 3000), ('hw_check_late_timer', 30000)):
                timer = getattr(self, name, None)
                if timer is not None:
                    timer.start(delay)
        channel = getattr(self, '_playback_channel', None)
        if channel is not None:
            self.statusbar.showMessage(f"Playing: {channel.name}")
            self._show_on_picture(f"{number_text(channel)}  {channel.name}" if channel.number else channel.name)

    def _on_playback_failed(self, casting=False):
        if self.cast_manager.is_connected and not casting:
            return
        if not self._awaiting_playback and not self._playback_active:
            # Already stopped, for example by the server's reason; keep that message.
            return
        self._stop_start_watch()
        self._awaiting_playback = False
        self._playback_active = False
        self._sync_play_button()
        self._playback_channel = None
        self._mark_playing_channel()
        self._set_playback_spinner(False)
        self._protect_video_surface(False)
        stream = getattr(self, '_stream', None)
        if stream is not None:
            # The server's reason may still be on its way; it replaces this message when it comes.
            stream['failed_at'] = time.monotonic()
            if stream['scrambled']:
                self._show_playback_problem(f"{stream['name']} could not start: {stream['scrambled']}")
                return
            if stream['dns'] and not stream['started']:
                self._show_playback_problem(f"{stream['name']} could not start. {server_problem(stream['dns'])}")
                return
        self._show_playback_problem("Playback failed")

    def _show_playback_problem(self, text):
        """Say why playback ended in the status bar and over the player, where it shows in fullscreen too."""
        self.statusbar.showMessage(text)
        spinner = getattr(self, 'playback_spinner', None)
        if spinner is not None:
            spinner.setGeometry(self.player_container.rect())
            spinner.show_problem(text)

    def _watch_stream_log(self):
        """Follow the current server's log for why a stream does not start or stops.

        It stays open while the server is in use, so it hears a reason given the
        moment a stream opens. Tvheadend sends its log only to admin logins; with
        another login the window falls back to the subscription status.
        """
        server = self.current_server()
        key = self._backend_key_for(server) if server else None
        if getattr(self, '_stream_log', None) is not None and key == self._stream_log_key:
            return
        self._stop_stream_log()
        if server is None:
            return
        watch = ServerLogWatch(server)
        watch.lines.connect(lambda lines, watch=watch: self._on_stream_log(watch, lines))
        self._stream_log = watch
        self._stream_log_key = key
        watch.start()

    def _stop_stream_log(self):
        watch = getattr(self, '_stream_log', None)
        if watch is not None:
            watch.stop()
        self._stream_log = None
        self._stream_log_key = None

    STREAM_REASON_SECONDS = 10
    MOST_DNS_HOSTS = 8

    def _on_stream_log(self, watch, lines):
        stream = getattr(self, '_stream', None)
        if watch is not getattr(self, '_stream_log', None) or stream is None:
            return
        for line in lines:
            notice = scrambled_notice(line, stream['name'])
            if notice:
                print(f"Debug: Server says: {notice}")
                stream['scrambled'] = notice
                continue
            failure = server_dns_failure(line)
            if failure and not stream['started'] and failure[0] not in stream['dns']:
                # The server does not say which channel a lookup was for, so all are kept.
                stream['dns'] = (stream['dns'] + [failure[0]])[-self.MOST_DNS_HOSTS:]
                continue
            reason = stream_reason(line, stream['path'])
            if reason is None:
                continue
            outcome = 'stopped' if stream['started'] else 'could not start'
            print(f"Debug: Server says {stream['name']} {outcome}: {reason}")
            failed_at = stream['failed_at']
            if failed_at is not None and time.monotonic() - failed_at > self.STREAM_REASON_SECONDS:
                return
            if failed_at is None:
                self.stop_playback()
            self._stream = None
            problem = f"{stream['name']} {outcome}: {reason}"
            if outcome == 'could not start' and stream['dns']:
                problem = f"{problem}. {server_problem(stream['dns'])}"
            self._show_playback_problem(problem)
            return

    def _on_playback_stopped(self):
        # A menu or resize can make the engine tear down its output for a moment.
        # Do not treat that as a real stop or the splash will flash.
        if self._playback_active or self._awaiting_playback:
            return
        if not hasattr(self, '_splash_idle_timer'):
            return
        self._splash_idle_timer.start(400)

    def _show_splash_if_idle(self):
        if self._playback_active or self._awaiting_playback:
            return
        if self.cast_manager.is_connected and self.cast_manager.is_playing:
            return
        if self.player and self.player.is_playing():
            return
        self._protect_video_surface(False)

    def _new_player(self):
        return MpvPlayer()

    def _new_video_surface(self):
        try:
            from .video_widget import MpvVideoWidget
        except ImportError:
            from video_widget import MpvVideoWidget
        return MpvVideoWidget()

    def _bind_chromecast(self):
        """Connect the player-bar Cast menu to background discovery and playback."""
        self.cast_menu = StayOpenMenu(self)
        self._cast_more = None
        self._cast_search_asked = False
        self.cast_menu.setAccessibleName("Chromecast devices")
        self.cast_btn.clicked.connect(self._show_cast_menu)
        manager = self.cast_manager
        manager.devices_changed.connect(self._cast_devices_changed)
        manager.discovery_failed.connect(self._on_cast_discovery_failed)
        manager.connecting.connect(self._on_cast_connecting)
        manager.connected.connect(self._on_cast_connected)
        manager.disconnected.connect(self._on_cast_disconnected)
        manager.playing.connect(self._on_cast_playing)
        manager.stopped.connect(self._on_cast_stopped)
        manager.failed.connect(self._on_cast_failed)
        manager.operation_failed.connect(self._on_cast_operation_failed)
        manager.audio_changed.connect(self._on_cast_audio_changed)
        manager.profiles_ready.connect(self._on_stream_profiles)
        manager.profile_selected.connect(self._on_cast_profile_selected)
        manager.automatic_profile_worked.connect(self._on_cast_profile_worked)
        self._cast_target = False
        self._cast_saved_audio = None
        self._stream_profiles_cache = {}
        self._stream_profiles_loading = None
        self._stream_profile_menu = None
        if not manager.available:
            self.cast_btn.setEnabled(False)
            self.cast_btn.setToolTip(manager.unavailable_reason)
            describe(self.cast_btn, "Cast unavailable", manager.unavailable_reason)

    def _sync_cast_button(self):
        manager = self.cast_manager
        connecting = manager.connecting_name
        self.controls_bar.set_casting(manager.is_connected, connecting or manager.connected_name, bool(connecting))

    def _show_cast_menu(self):
        manager = self.cast_manager
        self._sync_cast_button()
        if not manager.available:
            self.statusbar.showMessage(manager.unavailable_reason)
            return
        # Every time: a TV turned on since the last search is found too.
        manager.discover(force=True)
        if self.current_server() is not None:
            self._prefetch_stream_profiles()
        self._fill_cast_menu()
        self.controls_bar.popup_above(self.cast_menu, self.cast_btn)

    def _refill_cast_menu(self):
        """Bring the open menu up to date, where it is and on the same entry."""
        menu = self.cast_menu
        if not menu.isVisible():
            return
        if self._cast_more is not None and self._cast_more.isVisible():
            # Its entries are being used; it is refilled once that closes.
            return
        active = menu.activeAction().data() if menu.activeAction() is not None else None
        self._fill_cast_menu()
        self.controls_bar.keep_above(menu, self.cast_btn)
        for action in menu.actions():
            if active is not None and action.data() == active:
                menu.setActiveAction(action)

    def _fill_cast_menu(self):
        menu = self.cast_menu
        menu.clear()
        manager = self.cast_manager
        title = menu.addAction("Play channels on")
        title.setEnabled(False)
        group = QActionGroup(menu)
        group.setExclusive(True)
        chosen = manager.connecting_uuid or manager.connected_uuid
        busy = manager.is_connected or bool(manager.connecting_name)

        def choice(label, data, checked, choose):
            action = menu.addAction(label.replace('&', '&&'))
            action.setCheckable(True)
            action.setChecked(checked)
            action.setData(data)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False: choose())

        choice("This computer", 'computer', not busy, self._cast_to_this_computer)
        names = [device.name for device in manager.devices]
        listed = False
        for device in manager.devices:
            label = device.name
            if names.count(device.name) > 1:
                # Two alike are told apart by model and address.
                label += f" — {device.model or device.host}" if device.model else f" — {device.host}"
            if device.uuid == manager.connecting_uuid:
                label += " (connecting…)"
            listed = listed or device.uuid == chosen
            choice(label, device.uuid, busy and device.uuid == chosen,
                   lambda uuid=device.uuid: self._select_cast_device(uuid))
        if busy and not listed:
            # Reached by its address, so no search lists it.
            name = manager.connecting_name or manager.connected_name
            choice(f"{name} (connecting…)" if manager.connecting_name else name, 'current', True, lambda: None)
        if manager.discovering:
            search = menu.addAction("Searching…")
            search.setEnabled(False)
        else:
            if not manager.devices:
                nothing = menu.addAction("No TV found. Is it on, and on the same network?")
                nothing.setEnabled(False)
            search = menu.addAction("Search Again")
            search.setProperty(StayOpenMenu.STAYS, True)
            search.triggered.connect(self._refresh_cast_devices)
        search.setData('search')
        menu.addSeparator()
        if manager.is_connected:
            stop = menu.addAction("Stop Casting")
            stop.setData('stop')
            stop.triggered.connect(self._disconnect_cast)
        more = menu.addMenu("&More Options")
        more.menuAction().setData('more')
        address = more.addAction("Connect by &IP Address…")
        address.triggered.connect(self._cast_by_address)
        self._add_stream_profile_menu(more, cast=True)
        more.aboutToHide.connect(lambda: QTimer.singleShot(0, self._refill_cast_menu))
        self._cast_more = more

    def _cast_by_address(self):
        prompt, host = "IP address of the TV or Chromecast:", ''
        while True:
            host, accepted = QInputDialog.getText(
                self, "Connect to Chromecast", prompt, QLineEdit.EchoMode.Normal, host)
            if not accepted or not host.strip():
                return
            try:
                ipaddress.ip_address(host.strip())
                break
            except ValueError:
                prompt = "That is not an IP address. It looks like 192.168.1.20:"
        self.cast_manager.connect_host(host)

    def _cast_notice(self, message):
        """A message that also shows in fullscreen, where the status bar is hidden."""
        self.statusbar.showMessage(message)
        if not self.is_fullscreen:
            return
        if self._playback_active and not self.cast_manager.is_connected:
            self._show_on_picture(message)
        elif not self._awaiting_playback and not self._playback_active:
            self._show_playback_problem(message)

    def _on_cast_connecting(self, name):
        self._sync_cast_button()
        self._refill_cast_menu()
        self.statusbar.showMessage(f"Connecting to {name}…")
        self._show_on_picture(f"Connecting to {name}…")

    def _cast_to_this_computer(self):
        """Bring the channel back from the receiver, or give up connecting to one."""
        manager = self.cast_manager
        if not manager.is_connected and not manager.connecting_name:
            return
        # While still connecting, the channel plays here already.
        moves = self._cast_target and (self._playback_active or self._awaiting_playback) and self._playing_listed_here()
        channel = self._playback_channel if moves else None
        manager.disconnect()
        if channel is not None:
            self.play_channel_by_data(channel)

    def _prefetch_stream_profiles(self, force=False):
        server = self.current_server()
        if server is None:
            return
        key = server_key(server)
        if self._stream_profiles_loading == key:
            return
        if not force and key in self._stream_profiles_cache:
            return
        self._stream_profiles_loading = key
        self.cast_manager.request_profiles(dict(server), key)

    def _add_stream_profile_menu(self, menu, cast):
        """Add a Stream profile submenu: the Cast choice when ``cast``, else local playback's."""
        submenu = menu.addMenu("Stream Pro&file")
        submenu.setEnabled(self.current_server() is not None)
        submenu.aboutToShow.connect(lambda: self._on_stream_profile_menu_about_to_show(submenu, cast))
        self._fill_stream_profile_menu(submenu, cast)
        return submenu

    def _on_stream_profile_menu_about_to_show(self, menu, cast):
        self._stream_profile_menu = (menu, cast)
        self._prefetch_stream_profiles(force=True)
        self._fill_stream_profile_menu(menu, cast)

    def _fill_stream_profile_menu(self, menu, cast):
        menu.clear()
        server = self.current_server()
        if server is None:
            return
        key = server_key(server)
        field = 'cast_profiles' if cast else 'stream_profiles'
        selected = self.config.get(field, {}).get(key, AUTO_PROFILE if cast else '')
        group = QActionGroup(menu)
        group.setExclusive(True)
        choices = [(AUTO_PROFILE, 'Automatic (recommended)')] if cast else []
        choices.append(('', 'Server default'))
        for item in self._stream_profiles_cache.get(key, []):
            choices.append((item.uuid or item.name, item.name.replace('&', '&&')))
        for value, label in choices:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == selected)
            group.addAction(action)
            action.triggered.connect(
                lambda _checked=False, value=value: self._set_stream_profile(field, value)
            )
        if self._stream_profiles_loading == key:
            waiting = menu.addAction('Loading profiles…')
            waiting.setEnabled(False)

    def _set_stream_profile(self, field, value):
        """Save the profile, then restart the channel that is on so the change shows at once."""
        server = self.current_server()
        if server is None:
            return
        self.config.setdefault(field, {})[server_key(server)] = value
        self.save_config()
        channel = self._playing_channel()
        applies_now = (field == 'cast_profiles') == bool(self.cast_manager.is_connected)
        if channel is None or not applies_now or not self._playing_listed_here():
            self.statusbar.showMessage('Stream profile saved; it applies to the next channel')
            return
        self.play_channel_by_data(channel)

    def _on_stream_profiles(self, key, profiles, error):
        # A response for a server we have since left still completes its request.
        # Do not clear a newer request for another server, however.
        if self._stream_profiles_loading == key:
            self._stream_profiles_loading = None
        if self._closing or self.current_server() is None or server_key(self.current_server()) != key:
            return
        if error:
            self.statusbar.showMessage(error)
        else:
            self._stream_profiles_cache[key] = profiles
        shown = self._stream_profile_menu
        if shown is None:
            return
        menu, cast = shown
        try:
            visible = menu.isVisible()
        except RuntimeError:
            self._stream_profile_menu = None
            return
        if visible:
            self._fill_stream_profile_menu(menu, cast)

    def _on_cast_profile_selected(self, name):
        if self._awaiting_playback and self.cast_manager.is_connected:
            self.statusbar.showMessage(f"Starting on {self.cast_manager.connected_name} using {name}")

    def _on_cast_profile_worked(self, key, profile):
        profiles = self.config.setdefault('cast_auto_profiles', {})
        if profiles.get(key) == profile:
            return
        profiles[key] = profile
        self.save_config()

    def _refresh_cast_devices(self):
        self._cast_search_asked = True
        self.cast_manager.discover(force=True)
        # Later: the entry that was clicked is still being handled.
        QTimer.singleShot(0, self._refill_cast_menu)

    def _cast_devices_changed(self, devices):
        self._refill_cast_menu()
        if self.cast_manager.discovering or not self._cast_search_asked:
            # Opening the menu searches too; its result is in the menu.
            return
        self._cast_search_asked = False
        count = len(devices)
        self.statusbar.showMessage(
            f"Found {count} TV{'s' if count != 1 else ''} to cast to" if count else "No TV to cast to was found")

    def _on_cast_discovery_failed(self, message):
        self._refill_cast_menu()
        self.statusbar.showMessage(message)

    def _select_cast_device(self, uuid):
        if uuid in (self.cast_manager.connected_uuid, self.cast_manager.connecting_uuid):
            return
        self.cast_manager.connect_to(uuid)

    def _on_cast_connected(self, _uuid, name):
        manager = self.cast_manager
        if not self._cast_target:
            self._cast_saved_audio = (self.config['volume'], self.player.is_muted())
        self._cast_target = True
        self._sync_cast_button()
        self._refill_cast_menu()
        self._on_cast_audio_changed(manager.volume, manager.is_muted)
        channel = self._playback_channel if (self._playback_active or self._awaiting_playback) else None
        if channel is not None:
            self.play_channel_by_data(channel)
        else:
            self.statusbar.showMessage(f"Connected to {name}; the next channel will play there")

    def _disconnect_cast(self):
        name = self.cast_manager.connected_name
        if self._playback_active or self._awaiting_playback:
            self.stop_playback()
        self.cast_manager.disconnect()
        if name:
            self.statusbar.showMessage(f"Stopped casting to {name}")

    def _on_cast_disconnected(self):
        if self._cast_target:
            self._clear_cast_playback("Chromecast disconnected")
        was_casting, self._cast_target = self._cast_target, False
        self._sync_cast_button()
        self._refill_cast_menu()
        if self._cast_saved_audio is not None:
            volume, muted = self._cast_saved_audio
            self._cast_saved_audio = None
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(volume)
            self.volume_slider.blockSignals(False)
            self.player.set_volume(volume)
            self.player.set_muted(muted)
            self._update_mute_button(muted)
        self.statusbar.showMessage("Chromecast disconnected" if was_casting else "Not casting")

    def _on_cast_audio_changed(self, volume, muted):
        if not self.cast_manager.is_connected:
            return
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(volume)
        self.volume_slider.blockSignals(False)
        self._update_mute_button(muted)

    def _update_mute_button(self, muted):
        self._show_muted(muted)
        label = "Unmute" if muted else "Mute"
        describe(self.mute_btn, label, "Turn sound on or off. Keyboard: M.")
        self.mute_btn.setToolTip(f"{label} (M)")

    def _on_cast_operation_failed(self, message):
        self._cast_notice(f"Chromecast: {message}")

    def _on_cast_playing(self):
        if not self.cast_manager.is_connected or not self._awaiting_playback:
            return
        self._on_playback_started(casting=True)
        self._set_idle_splash(True)
        name = self.cast_manager.connected_name
        channel = self._playback_channel
        if channel is not None:
            self.statusbar.showMessage(f"Casting {channel.name} to {name}")

    def _clear_cast_playback(self, message):
        self._stream = None
        self._stop_start_watch()
        self._awaiting_playback = False
        self._playback_active = False
        self._playback_channel = None
        self._mark_playing_channel()
        self._set_playback_spinner(False)
        self._sync_play_button()
        self._protect_video_surface(False)
        self.statusbar.showMessage(message)

    def _on_cast_stopped(self):
        if self._playback_active or self._awaiting_playback:
            self._clear_cast_playback("Chromecast playback stopped")

    def _on_cast_failed(self, message):
        text = f"Chromecast: {message}"
        if self._playback_active or self._awaiting_playback:
            self._on_playback_failed(casting=True)
            self._show_playback_problem(text)
        else:
            self.statusbar.showMessage(text)

    def _bind_playback_splash(self):
        """Keep the splash in sync if playback starts or stops on its own."""
        self._splash_idle_timer = QTimer(self)
        self._splash_idle_timer.setSingleShot(True)
        self._splash_idle_timer.timeout.connect(self._show_splash_if_idle)
        self._player_callback.connect(lambda fn: fn())
        try:
            self.player.set_handlers(
                self._on_playback_started,
                self._on_playback_stopped,
                self._player_callback.emit,
                on_error=self._on_playback_failed,
            )
        except Exception as e:
            print(f"Debug: Could not attach playback events: {e}")

    def toggle_fullscreen(self, checked=None):
        """Fill the screen with the current window; hide list, controls, and bars."""
        print(f"Debug: Toggling fullscreen. Current state: {self.is_fullscreen}")
        try:
            if self.is_fullscreen:
                self._exit_fullscreen()
            else:
                self._enter_fullscreen()
            self._sync_fullscreen_ui()
            print(f"Debug: New fullscreen state: {self.is_fullscreen}")
        except Exception as e:
            print(f"Debug: Error in toggle_fullscreen: {str(e)}")
            print(f"Debug: Traceback: {traceback.format_exc()}")

    def _name_splitter_handles(self):
        names = [
            (
                "Resize channels and player",
                "Drag left or right, or use the arrow keys, to resize the channel list and the player.",
            ),
            (
                "Resize player and tasks",
                "Drag left or right, or use the arrow keys, to resize the player and the task list.",
            ),
        ]
        for index, (name, description) in enumerate(names, start=1):
            handle = self.splitter.handle(index)
            if handle is None:
                continue
            handle.setAccessibleName(name)
            handle.setAccessibleDescription(description)

    def _splitter_handles(self):
        handles = []
        splitter = getattr(self, 'splitter', None)
        if splitter is None:
            return handles
        for index in range(1, splitter.count()):
            handle = splitter.handle(index)
            if handle is not None:
                handles.append(handle)
        return handles

    def _remember_pane_widths(self):
        """Keep the widths just dragged; a hidden pane keeps the one it had."""
        if self.is_fullscreen:
            return
        kept = self.config.get('pane_widths') or DEFAULT_PANE_WIDTHS
        self.config['pane_widths'] = [
            size if size > 0 else old for size, old in zip(self.splitter.sizes(), kept)
        ]

    def _restore_pane_widths(self):
        """Apply the saved widths once the window has its own size, which stretches the panes."""
        widths = self.config.get('pane_widths')
        if not widths or self.is_fullscreen:
            return
        total = sum(self.splitter.sizes())
        tasks = widths[2] if self.tasks_pane.isVisibleTo(self.splitter) else 0
        self.splitter.setSizes([widths[0], max(total - widths[0] - tasks, 1), widths[2]])

    def _toggle_tasks_pane(self, checked):
        self.tasks_pane.setVisible(bool(checked))
        self.config['tasks_visible'] = bool(checked)

    def _open_tasks_pane(self):
        if self.is_fullscreen:
            # Leaving fullscreen brings the panel back.
            if self._pre_fullscreen_state is not None:
                self._pre_fullscreen_state['tasks_visible'] = True
            self.tasks_action.setChecked(True)
            return
        self.tasks_action.setChecked(True)
        self.tasks_pane.show()

    def _close_tasks_pane(self):
        self.config['tasks_visible'] = False
        self.tasks_action.setChecked(False)
        self.tasks_pane.hide()

    def _refresh_tasks(self, server=True):
        pane = getattr(self, 'tasks_pane', None)
        if pane is not None:
            pane.refresh(server=server)

    def sync_recording_indicator(self, entries=None):
        """Show REC while a server recording or a local job is running.

        ``entries`` are the server's recordings when already known; otherwise
        the server is asked in the background.
        """
        if self.local_recording_running():
            self._show_recording_indicator(True)
            return
        if entries is not None:
            self._show_recording_indicator(any(entry.category() == 'recording' for entry in entries))
            return
        try:
            if not self.current_server() or not self._server_requests_ready():
                self._show_recording_indicator(False)
                return

            def answered(entries, error):
                if error is not None or self.local_recording_running():
                    # Unknown: leave REC as it is.
                    return
                self._show_recording_indicator(any(entry.category() == 'recording' for entry in entries))

            self.call_server(lambda backend: backend.list_dvr_entries(), answered)
        except Exception as e:
            print(f"Debug: Could not read the server's recordings: {e}")

    def _show_recording_indicator(self, on):
        if on and not self.is_recording:
            self.start_recording_indicator()
        elif not on and self.is_recording:
            self.stop_recording_indicator()

    @staticmethod
    def uses_menu_bar():
        return sys.platform == 'darwin'

    def _show_menu_widget(self, on):
        """The menu bar or our title bar, where there is one."""
        widget = self.menuWidget()
        if widget is not None:
            widget.setVisible(on)

    def _enter_fullscreen(self):
        # The picture fills the window from its place over the controls, and goes back to the guide after.
        view = self._view
        self.show_view(VIEW_CHANNELS)
        handles = self._splitter_handles()
        self._pre_fullscreen_state = {
            'view': view,
            'geometry': self.saveGeometry(),
            'splitter': self.splitter.saveState(),
            'right_margins': self.right_layout.contentsMargins(),
            'main_margins': self.main_layout.contentsMargins(),
            'window_margins': self.contentsMargins(),
            'right_frame': self.right_pane.frameStyle(),
            'right_line': self.right_pane.lineWidth(),
            'splitter_frame': self.splitter.frameStyle(),
            'splitter_handle_width': self.splitter.handleWidth(),
            'splitter_handles_visible': [handle.isVisible() for handle in handles],
            'tasks_visible': self.tasks_pane.isVisible(),
        }
        self.setUpdatesEnabled(False)
        try:
            self._show_menu_widget(False)
            self.player_toolbar.hide()
            self.view_rail.hide()
            self.left_pane.hide()
            self.tasks_pane.hide()
            self.right_layout.removeWidget(self.controls_bar)
            self.floating_bar.hold(self.controls_bar)
            self.right_pane.setFrameStyle(QFrame.Shape.NoFrame)
            self.right_pane.setLineWidth(0)
            self.splitter.setFrameStyle(QFrame.Shape.NoFrame)
            self.splitter.setHandleWidth(0)
            for handle in handles:
                handle.hide()
            self.right_layout.setContentsMargins(0, 0, 0, 0)
            self.main_layout.setContentsMargins(0, 0, 0, 0)
            self.setContentsMargins(0, 0, 0, 0)
            self.showFullScreen()
        finally:
            self.setUpdatesEnabled(True)
            self._protect_video_surface(self._playback_active)
        self.is_fullscreen = True
        # Show the bar once so it is clear where the controls went.
        QTimer.singleShot(300, lambda: self.is_fullscreen and self.floating_bar.poke())

    def _exit_fullscreen(self):
        state = self._pre_fullscreen_state or {}
        self.setUpdatesEnabled(False)
        try:
            geometry = state.get('geometry')
            if geometry:
                # restoreGeometry() of a maximized window adds Maximized but keeps FullScreen,
                # and on Wayland the window then stays borderless and cannot be resized.
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowFullScreen)
                self.restoreGeometry(geometry)
            else:
                self.showNormal()
            self._show_menu_widget(True)
            self.player_toolbar.show()
            self._show_sidebar(self.player_toolbar.sidebar_btn.isChecked())
            bar = self.floating_bar.release()
            if bar is not None:
                self.right_layout.addWidget(bar)
                bar.show()
            self.right_pane.setFrameStyle(
                state.get('right_frame', QFrame.Shape.Panel | QFrame.Shadow.Raised)
            )
            self.right_pane.setLineWidth(state.get('right_line', 1))
            self.splitter.setFrameStyle(state.get('splitter_frame', QFrame.Shape.NoFrame))
            self.splitter.setHandleWidth(state.get('splitter_handle_width', 5))
            visibilities = state.get('splitter_handles_visible')
            handles = self._splitter_handles()
            if visibilities is None:
                for handle in handles:
                    handle.show()
            else:
                for handle, visible in zip(handles, visibilities):
                    handle.setVisible(bool(visible))
            margins = state.get('right_margins')
            if margins is not None:
                self.right_layout.setContentsMargins(margins)
            main_margins = state.get('main_margins')
            if main_margins is not None:
                self.main_layout.setContentsMargins(main_margins)
            window_margins = state.get('window_margins')
            if window_margins is not None:
                self.setContentsMargins(window_margins)
            splitter_state = state.get('splitter')
            if splitter_state:
                self.splitter.restoreState(splitter_state)
            tasks_visible = state.get('tasks_visible', True)
            self.tasks_pane.setVisible(tasks_visible)
            if hasattr(self, 'tasks_action'):
                self.tasks_action.blockSignals(True)
                self.tasks_action.setChecked(tasks_visible)
                self.tasks_action.blockSignals(False)
        finally:
            self.setUpdatesEnabled(True)
            self._protect_video_surface(self._playback_active)
        self.is_fullscreen = False
        self._pre_fullscreen_state = None
        if state.get('view') == VIEW_GUIDE and self._guide is not None:
            self.show_view(VIEW_GUIDE)

    def _sync_fullscreen_ui(self):
        if hasattr(self, 'fullscreen_action'):
            self.fullscreen_action.setText('Exit Fullscreen' if self.is_fullscreen else 'Fullscreen')
        if hasattr(self, 'fullscreen_btn'):
            if self.is_fullscreen:
                self.fullscreen_btn.setToolTip("Exit fullscreen (Esc)")
                describe(
                    self.fullscreen_btn,
                    "Exit fullscreen",
                    f"Return to the window. Keyboard: Escape, {FULLSCREEN_KEY}, or F.",
                )
            else:
                self.fullscreen_btn.setToolTip(keys_text(f"Fullscreen ({FULLSCREEN_KEY})"))
                describe(
                    self.fullscreen_btn,
                    "Fullscreen",
                    f"Fill the screen with the picture. Keyboard: {FULLSCREEN_KEY} or F.",
                )
            self.controls_bar.set_fullscreen(self.is_fullscreen)
        if hasattr(self, 'video_frame'):
            announce(
                self.video_frame,
                "Fullscreen video player" if self.is_fullscreen else "Video player",
            )

    def _video_context_menu(self):
        """Build the right-click menu for the video surface."""
        menu = QMenu(self)
        menu.setAccessibleName("Playback")
        channel = self.selected_channel()
        playing = bool(self.player and self.player.is_playing())
        muted = bool(self.player and self.player.is_muted())
        text_color = menu.palette().color(QPalette.ColorRole.WindowText).name()

        def tinted(name):
            return file_icon(self.icons_dir / name, text_color, 16)

        play_action = menu.addAction(tinted('play_circle.svg'), "Play")
        play_action.setEnabled(channel is not None)
        play_action.triggered.connect(lambda: self.play_channel_by_data(channel))

        stop_action = menu.addAction(tinted('stop_circle.svg'), with_keys("Stop", "Ctrl+."))
        stop_action.setEnabled(playing)
        stop_action.triggered.connect(self.stop_playback)

        has_channels = self.channel_list.rowCount() > 0
        prev_action = menu.addAction(tinted('skip_previous.svg'), with_keys("Previous Channel", "Ctrl+PgUp"))
        prev_action.setEnabled(has_channels)
        prev_action.triggered.connect(lambda: self.play_adjacent_channel(-1))
        next_action = menu.addAction(tinted('skip_next.svg'), with_keys("Next Channel", "Ctrl+PgDown"))
        next_action.setEnabled(has_channels)
        next_action.triggered.connect(lambda: self.play_adjacent_channel(1))

        menu.addSeparator()

        mute_action = menu.addAction(
            tinted('volume_up.svg' if muted else 'volume_off.svg'),
            with_keys("Unmute" if muted else "Mute", "M"),
        )
        mute_action.triggered.connect(self.toggle_mute)

        fullscreen_action = menu.addAction(
            tinted('fullscreen_exit.svg' if self.is_fullscreen else 'fullscreen.svg'),
            with_keys("Exit Fullscreen" if self.is_fullscreen else "Fullscreen", FULLSCREEN_KEY),
        )
        fullscreen_action.triggered.connect(self.toggle_fullscreen)

        menu.addSeparator()

        record_action = menu.addAction(svg_icon(MENU_DOT_SVG, RECORD_RED, 16), with_keys("Record", "Ctrl+R"))
        record_action.setEnabled(channel is not None and self._supports(Capability.SERVER_RECORDING))
        record_action.triggered.connect(self.start_recording)

        if not is_builtin_server(self.current_server()):
            local_action = menu.addAction(
                tinted('download.svg'),
                with_keys("Record Locally", "Ctrl+Shift+R"),
            )
            local_action.setEnabled(channel is not None and self._supports(Capability.LOCAL_RECORDING))
            local_action.triggered.connect(lambda: self.start_local_recording(channel))

        epg_action = menu.addAction(tinted('event_note.svg'), "Show EPG")
        epg_action.setEnabled(channel is not None and self._supports(Capability.GUIDE))
        epg_action.triggered.connect(lambda: self.show_channel_epg(channel))

        guide_action = menu.addAction(with_keys("Show in TV Guide", "Ctrl+G"))
        guide_action.setEnabled(channel is not None and self._supports(Capability.GUIDE))
        guide_action.triggered.connect(lambda: self.show_guide(channel))

        go_action = menu.addAction(with_keys("Jump to Now Playing", "Ctrl+J"))
        go_action.setEnabled(self._playing_channel() is not None)
        go_action.triggered.connect(self.show_playing_channel)

        menu.addSeparator()
        self._fill_playback_menu(menu)
        return menu

    def _build_playback_actions(self):
        """Play, sound, and recording commands for the Playback menu, with their keys.

        The actions belong to the window, so their shortcuts work wherever the
        focus is, the channel list included, and take the key from it: Ctrl+Up
        changes the volume without moving the list.
        """
        def action(text, slot, shortcut=None):
            item = QAction(text, self)
            if shortcut:
                item.setShortcut(shortcut)
            item.triggered.connect(slot)
            self.addAction(item)
            return item

        # P and M are handled in keyPressEvent, which leaves them to typing.
        self.playback_actions = [
            action(with_keys("&Play or Stop", "P"), lambda: self.toggle_playback()),
            action("S&top Playback", lambda: self.stop_playback(), "Ctrl+."),
            action("Pre&vious Channel", lambda: self.play_adjacent_channel(-1), "Ctrl+PgUp"),
            action("Ne&xt Channel", lambda: self.play_adjacent_channel(1), "Ctrl+PgDown"),
            None,
        ]
        # Without shortcuts on purpose: keys stay free for other commands.
        self.timeshift_actions = [
            action("Pause &or Resume", lambda: self.toggle_pause()),
            action("&Back 10 Seconds", lambda: self.skip_timeshift(-TIMESHIFT_SKIP_SECONDS)),
            action("Forward 10 Seco&nds", lambda: self.skip_timeshift(TIMESHIFT_SKIP_SECONDS)),
            action("&Go to Live", lambda: self.go_live()),
        ]
        self.playback_actions += self.timeshift_actions + [
            None,
            action(with_keys("&Mute or Unmute", "M"), lambda: self.toggle_mute()),
            action("Volume &Up", lambda: self._adjust_volume(5), "Ctrl+Up"),
            action("Volume Do&wn", lambda: self._adjust_volume(-5), "Ctrl+Down"),
            None,
            action("&Record on Server", self._record_from_key, "Ctrl+R"),
            action("Stop Server R&ecording", lambda: self.stop_recording(), "Ctrl+E"),
            action(
                "Record on This &Computer",
                lambda: self.start_local_recording(self.selected_channel()),
                "Ctrl+Shift+R",
            ),
            action("Stop &Local Recording", lambda: self.stop_local_recording(), "Ctrl+Shift+E"),
            None,
        ]
        self._record_items = self.playback_actions[-5:-1]

    def _record_from_key(self):
        """Ctrl+R in the guide is about the program chosen there, wherever in the guide the focus is."""
        if self._view == VIEW_GUIDE:
            self._guide.toggle_recording(self._guide.grid.current_channel(), self._guide.grid.current_event())
        else:
            self.start_recording()

    def _fill_playback_menu(self, menu):
        """Playback commands, then Stream Profile, Audio Track, Subtitles, and Deinterlace for the stream playing now."""
        if menu is getattr(self, 'playback_menu', None):
            state = self._timeshift_state()
            for item in self.timeshift_actions:
                item.setEnabled(state is not None)
            menu.clear()
            # The built-in server's one Record window covers both kinds. The
            # actions stay on the window, so Ctrl+Shift+R still opens it.
            builtin = is_builtin_server(self.current_server())
            record, stop, record_local, stop_local = self._record_items
            record.setText("&Record" if builtin else "&Record on Server")
            stop.setText("Stop R&ecording" if builtin else "Stop Server R&ecording")
            stop_local.setText("Stop &Timeshift Recording" if builtin else "Stop &Local Recording")
            hidden = {record_local} if builtin else set()
            if builtin and not self.local_recording_running():
                hidden.add(stop_local)
            for item in self.playback_actions:
                if item is None:
                    menu.addSeparator()
                elif item not in hidden:
                    menu.addAction(item)
        casting = self.cast_manager.is_connected
        info = menu.addAction('Media &Information…')
        info.setEnabled(self._media_info_available())
        info.triggered.connect(self.show_media_info)
        self._add_stream_profile_menu(menu, cast=casting)
        if casting:
            return
        player = getattr(self, 'player', None)
        audio = menu.addMenu("&Audio Track")
        tracks = player.audio_tracks() if player is not None else []
        generation = self._play_generation
        self._add_track_choices(audio, tracks, player.audio_track() if tracks else NO_TRACK,
                                lambda track_id: self._choose_audio(track_id, generation))
        if not tracks:
            audio.addAction("No Sound Tracks").setEnabled(False)

        subtitles = menu.addMenu("&Subtitles")
        tracks = player.subtitle_tracks() if player is not None else []
        current = player.subtitle_track() if tracks else NO_TRACK
        self._add_track_choices(subtitles, [(NO_TRACK, "Off")] + tracks, current,
                                lambda track_id: self._choose_subtitles(track_id, generation))
        if not tracks:
            subtitles.actions()[0].setEnabled(False)
            subtitles.addAction("No Subtitles in This Channel").setEnabled(False)
        if player is not None:
            self._add_subtitle_adjustments(subtitles, player, bool(tracks), generation)

        server = self._watched_languages()
        if server is not None:
            name = (server.get('name') or UNTITLED_SERVER).replace('&', '&&')
            languages = menu.addAction(f"Lan&guages for {name}…")
            languages.triggered.connect(lambda: self.show_server_languages(server))

        deinterlace = menu.addMenu("&Deinterlace")
        group = QActionGroup(deinterlace)
        mode = self.config['deinterlace']
        for value, label, tip in DEINTERLACE_CHOICES:
            action = deinterlace.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == mode)
            action.setStatusTip(tip)
            action.setToolTip(tip)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, value=value: self.set_deinterlace(value))
        deinterlace.setToolTipsVisible(True)

    def _media_info_available(self):
        return (self._playback_active and not self._awaiting_playback
                and not self.cast_manager.is_connected and not self._closing)

    def show_media_info(self):
        if not self._media_info_available():
            return
        player, stream = self.player, self._stream
        dialog = getattr(self, '_media_info_dialog', None)
        if dialog is not None:
            old_player, old_stream = self._media_info_context
            if old_player is player and old_stream is stream:
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
                return
            dialog.close()
        channel = self._playback_channel
        dialog = MediaInfoDialog(
            self, player.media_info,
            lambda: (self._media_info_available() and self.player is player and self._stream is stream),
            getattr(channel, 'name', ''),
        )
        self._media_info_dialog = dialog
        self._media_info_context = (player, stream)

        def closed(_result):
            self._media_info_dialog = None
            self._media_info_context = None
            dialog.deleteLater()

        dialog.finished.connect(closed)
        dialog.show()

    def _choose_audio(self, track_id, generation):
        # The menu may have been open while the channel changed; its tracks are gone.
        if generation == self._play_generation:
            self.player.set_audio_track(track_id)

    def _choose_subtitles(self, track_id, generation):
        if generation != self._play_generation:
            return
        self.player.set_subtitle_track(track_id)
        if track_id != NO_TRACK:
            QTimer.singleShot(SUBTITLE_CHECK_MS, lambda: self._check_subtitles(generation))

    def _check_subtitles(self, generation):
        """Say so when the player had to drop the subtitles just chosen: it cannot read every kind."""
        if self._closing or generation != self._play_generation or not self._playback_active:
            return
        if self.player.subtitle_track() == NO_TRACK:
            self.statusbar.showMessage("These subtitles can't be shown")

    def _add_subtitle_adjustments(self, menu, player, shown, generation):
        menu.addSeparator()
        for title, key, choices in (
            ("Text Si&ze", 'subtitle_scale', SUBTITLE_SIZES), ("&Position", 'subtitle_position', SUBTITLE_PLACES),
        ):
            choice_menu = menu.addMenu(title)
            self._add_track_choices(
                choice_menu, choices, self.config[key], lambda value, key=key: self._set_subtitle_look(key, value),
                mnemonics=True)
        delay = player.subtitle_delay() if shown else 0.0
        timing = menu.addMenu("&Timing")
        timing.setEnabled(shown)

        def change(seconds):
            if generation == self._play_generation:
                self.player.set_subtitle_delay(seconds)
                self.statusbar.showMessage(subtitle_delay_text(seconds))

        timing.addAction("Show &Earlier").triggered.connect(lambda: change(delay - SUBTITLE_DELAY_STEP))
        timing.addAction("Show &Later").triggered.connect(lambda: change(delay + SUBTITLE_DELAY_STEP))
        reset = timing.addAction("&Reset")
        reset.setEnabled(bool(delay))
        reset.triggered.connect(lambda: change(0.0))

    def _set_subtitle_look(self, key, value):
        self.config[key] = value
        self.save_config()
        self.player.set_subtitle_look(self.config['subtitle_scale'], self.config['subtitle_position'])

    def _languages_for(self, server):
        """``(audio, subtitles)`` to play this source's channels with: its own, or those in Settings."""
        return tuple(
            own if own is not None else self.config[key]
            for key, own in ((key, (server or {}).get(key)) for key in ('audio_language', 'subtitle_language'))
        )

    def _add_track_choices(self, menu, tracks, current, choose, mnemonics=False):
        group = QActionGroup(menu)
        for track_id, name in tracks:
            action = menu.addAction(name if mnemonics else name.replace('&', '&&'))
            action.setCheckable(True)
            action.setChecked(track_id == current)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, track_id=track_id: choose(track_id))

    def set_deinterlace(self, mode):
        self.config['deinterlace'] = mode
        self.save_config()
        if self.player.set_deinterlace(mode):
            return
        # The engine starts over for this one; play the channel again.
        channel = self._playing_channel()
        if channel is not None:
            self.play_channel_by_data(channel)

    def show_video_context_menu(self, position):
        """Right-click menu on the video surface."""
        menu = self._video_context_menu()
        menu.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        menu.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        menu.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if hasattr(Qt.WidgetAttribute, 'WA_X11DoNotAcceptFocus'):
            menu.setAttribute(Qt.WidgetAttribute.WA_X11DoNotAcceptFocus, True)
        self._video_menu = menu
        # popup() avoids exec()'s modal loop, which deactivates the window
        # and can interrupt the OpenGL video surface.
        menu.popup(self.video_frame.mapToGlobal(position))

    def manage_sources(self, server=None, source=None, add_server=False, playlist=None):
        """Open TV Sources at ``server``, or what is in use, and at its network ``source`` when given.

        ``add_server`` is to enter a new server there; ``playlist`` is one of this app's own to open it at.
        """
        dialog = TvSourcesDialog(self)
        dialog.load_servers(self.servers)
        dialog.applied.connect(self._apply_servers)
        if server is not None:
            dialog.select_server(server)
        elif source is not None:
            dialog.select_extra(None)
        elif playlist is not None:
            dialog.select_extra(playlist)
        else:
            # The picker has the same rows.
            dialog.server_list.setCurrentRow(max(self.server_combo.currentIndex(), 0))
        if source is not None:
            dialog.show_network(source)
        if add_server:
            dialog.add_server()
        dialog.exec()
        dialog.deleteLater()

    def show_server_languages(self, server):
        dialog = LanguagesDialog(self, server, self)
        dialog.exec()
        dialog.deleteLater()

    def playlist_languages(self, source):
        """The languages of one of this app's own playlists, as a server has them among its settings."""
        return dict((self.config.get('playlist_languages') or {}).get(source.state_id) or {},
                    name=source.name, playlist=source.state_id)

    def _watched_languages(self):
        """The settings with the languages of the source chosen in the Source menu, or None."""
        # The Playback menu is made before the Source menu.
        source = self._direct_source() if hasattr(self, 'server_combo') else None
        return self.playlist_languages(source) if source is not None else self.current_server()

    def set_server_language(self, server, key, value):
        """Keep the language of sound or subtitles for a source's channels. None follows Settings."""
        playlist = server.get('playlist')
        if playlist:
            every = self.config.setdefault('playlist_languages', {})
            kept = {name: code for name, code in {**every.get(playlist, {}), key: value}.items() if code is not None}
            if kept:
                every[playlist] = kept
            else:
                every.pop(playlist, None)
            self.save_config()
            return
        index = find_server(self.servers, server)
        if index is not None and self.servers[index].get(key) != value:
            self.servers[index][key] = value
            self.save_config()

    def _apply_servers(self, servers):
        """Take the edited list of servers. The channels are loaded again only for another connection."""
        previous = self.server_combo.currentIndex()
        previous_key = server_connection_key(self.current_server())
        direct = self._direct_source()
        self.servers = ensure_builtin_server(
            servers,
            self.config['builtin_http_port'],
            self.config['builtin_htsp_port'],
            *self._builtin_credentials(),
            available=self.builtin is not None,
        )
        self.config_store.servers = self.servers
        if hasattr(self, 'server_guide'):
            self.server_guide.servers_changed(self.servers)
        selected = next((index for index, server in enumerate(self.servers)
                         if server_connection_key(server) == previous_key),
                        min(max(previous, 0), len(self.servers) - 1))
        if previous < 0:
            selected = next((i for i, server in enumerate(self.servers) if not is_builtin_server(server)), -1)
        self._fill_source_picker(selected, direct.state_id if direct else None)
        self.save_config()
        if server_connection_key(self.current_server()) != previous_key:
            self.close_backend()
            self.fetch_channels()

    def show_source(self, raw):
        """Open TV Sources at a playlist, or at the server in use without one."""
        if raw is None:
            self.manage_sources()
            return
        source = PlaylistSource.from_dict(raw)
        own = next((item for item in self._direct_sources if item.state_id == source.state_id), None)
        if own is not None:
            self.manage_sources(playlist=own)
            return
        self.manage_sources(self.server_for_playlist(source), source)

    def _active_source(self):
        """The playlist being updated or checked now, or None."""
        job = next((job for job in self._playlist_jobs if job.is_running()), None)
        return job.source.to_dict() if job is not None else None

    def known_tuner_devices(self, server):
        """The tuners the user has seen for ``server``. Others are offered as new."""
        return list(self.config['tuners_seen'].get(server_key(server)) or [])

    def remember_tuner_devices(self, server, uuids):
        seen = self.known_tuner_devices(server)
        added = [uuid for uuid in uuids if uuid not in seen]
        if added:
            self.config['tuners_seen'][server_key(server)] = seen + added
            self.save_config()

    def source_places(self, server):
        """``{network: name}`` for the places of the sources the user gave another name."""
        return dict(self.config['source_places'].get(server_key(server)) or {})

    def remember_source_place(self, server, uuid, place):
        if self.source_places(server).get(uuid) != place:
            self.config['source_places'].setdefault(server_key(server), {})[uuid] = place
            self.save_config()

    def save_config(self):
        """Save current configuration"""
        try:
            if not self.is_fullscreen:
                window_frame.save_window_placement(self, self.config)
            self.config_store.servers = self.servers
            direct = self._direct_source()
            self.config['last_direct'] = direct.state_id if direct else ''
            self.config['last_server'] = -1 if direct else self.server_combo.currentIndex()
            self.config_store.data = self.config
            # Written to disk on another thread: a save comes with every channel change.
            self.config_store.save(background=True)
            self.config = self.config_store.data
            self.servers = self.config_store.servers
            print("Debug: Configuration saved successfully")
        except Exception as e:
            print(f"Debug: Error saving config: {str(e)}")

            print(f"Debug: Traceback: {traceback.format_exc()}")

    def on_server_changed(self, index):
        if index >= len(self.servers) + len(self._direct_sources):
            # A native popup chose Manage TV Sources itself.
            self._fill_source_picker(self.config.get('last_server', -1), self.config.get('last_direct'))
            QTimer.singleShot(0, self.manage_sources)
        elif index >= 0:
            self._source_changed()

    def _source_changed(self):
        self.save_config()
        if self._resolving is not None and self._resolving == self._play_generation:
            # The source that was asked for this channel is about to close.
            self.stop_playback()
        self._resolving = None
        self.close_backend()
        self._stop_stream_log()
        self._dvr_entries = []
        self._recording_keys = set()
        self.fetch_channels()
        pane = getattr(self, 'tasks_pane', None)
        if pane is not None:
            pane.clear_server_tasks()
            pane.refresh()

    def on_volume_changed(self, value):
        print(f"Debug: Volume changed to {value}")
        if self.cast_manager.is_connected:
            self.cast_manager.set_volume(value)
        elif self._cast_target:
            # Between two receivers: the slider is neither's, nor this computer's.
            return
        else:
            self.player.set_volume(value)
            self.config['volume'] = value
        self._show_on_picture(f"Volume {value}")

    def eventFilter(self, obj, event):
        """Keep the video surface stable and handle player gestures."""
        channel_list = getattr(self, 'channel_list', None)
        if obj is channel_list and channel_list is not None and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
                self.play_channel_by_data(self.selected_channel())
                return True
            if self._is_context_menu_key(event):
                self.show_channel_context_menu(None)
                return True
        if (obj is getattr(self, 'search_box', None) and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape and not self.is_fullscreen):
            self.search_btn.setChecked(False)
            self.channel_list.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        player_container = getattr(self, 'player_container', None)
        if (
            player_container is not None
            and obj is player_container
            and event.type() == QEvent.Type.Resize
        ):
            # Resize the overlays even while the window is not shown yet:
            # isVisible() is False then, and skipping them left the logo
            # sized to the container's first, smaller rect (off-centre).
            idle_splash = getattr(self, 'idle_splash', None)
            if idle_splash is not None:
                idle_splash.setGeometry(player_container.rect())
            spinner = getattr(self, 'playback_spinner', None)
            if spinner is not None:
                spinner.setGeometry(player_container.rect())
                if spinner.isVisible():
                    spinner.raise_()
            return False
        video_frame = getattr(self, 'video_frame', None)
        if video_frame is not None and obj is video_frame:
            if event.type() == QEvent.Type.MouseMove and self.is_fullscreen:
                self.floating_bar.poke()
            if event.type() == QEvent.Type.MouseButtonDblClick:
                self.toggle_fullscreen()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.is_fullscreen:
            self.toggle_fullscreen()
            event.accept()
            return
        if self.is_fullscreen:
            self.floating_bar.poke()

        modifiers = event.modifiers()
        key = event.key()
        # Space belongs to the focused control unless focus is on the player
        # surface (or the window itself). Avoid a window-wide shortcut, which
        # would steal it from buttons, editors, lists, and sliders.
        if key == Qt.Key.Key_Space and modifiers == Qt.KeyboardModifier.NoModifier:
            focus = QApplication.focusWidget()
            if focus is None or focus is self or focus is self.video_frame:
                if not event.isAutoRepeat():
                    self.toggle_pause()
                event.accept()
                return
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if modifiers & Qt.KeyboardModifier.AltModifier:
            super().keyPressEvent(event)
            return

        if key in (Qt.Key.Key_VolumeUp, Qt.Key.Key_VolumeDown):
            self._adjust_volume(5 if key == Qt.Key.Key_VolumeUp else -5)
            event.accept()
            return
        if key in (Qt.Key.Key_VolumeMute, Qt.Key.Key_MediaTogglePlayPause):
            if key == Qt.Key.Key_MediaTogglePlayPause:
                self.toggle_playback()
            else:
                self.toggle_mute()
            event.accept()
            return
        if key == Qt.Key.Key_MediaPlay:
            self.play_channel_by_data(self.selected_channel())
            event.accept()
            return
        if key == Qt.Key.Key_MediaStop:
            self.stop_playback()
            event.accept()
            return
        if key in (Qt.Key.Key_MediaNext, Qt.Key.Key_ChannelUp):
            self.play_adjacent_channel(1)
            event.accept()
            return
        if key in (Qt.Key.Key_MediaPrevious, Qt.Key.Key_ChannelDown):
            self.play_adjacent_channel(-1)
            event.accept()
            return

        if self._is_context_menu_key(event):
            focus = QApplication.focusWidget()
            if focus is self.channel_list or (
                focus is not None and self.channel_list.isAncestorOf(focus)
            ):
                self.show_channel_context_menu(None)
            else:
                self.show_video_context_menu(self.video_frame.rect().center())
            event.accept()
            return

        if not self._blocks_plain_keys():
            if key == Qt.Key.Key_F and not ctrl and not shift:
                self.toggle_fullscreen()
                event.accept()
                return
            if key == Qt.Key.Key_M and not ctrl and not shift:
                self.toggle_mute()
                event.accept()
                return
            if key == Qt.Key.Key_P and not ctrl and not shift:
                self.toggle_playback()
                event.accept()
                return
            if key == Qt.Key.Key_S and not ctrl and not shift:
                self._focus_search()
                event.accept()
                return

        super().keyPressEvent(event)

    def toggle_mute(self):
        """Toggle audio mute state"""
        print("Debug: Toggling mute")
        casting = self.cast_manager.is_connected
        is_muted = self.cast_manager.is_muted if casting else self.player.is_muted()
        if casting:
            self.cast_manager.set_muted(not is_muted)
        else:
            self.player.set_muted(not is_muted)
        
        self._show_muted(not is_muted)
        if not is_muted:  # Switching to muted
            describe(self.mute_btn, "Unmute", "Turn sound on. Keyboard: M. The button stays pressed while muted.")
            self.mute_btn.setToolTip("Unmute (M)")
            self.statusbar.showMessage("Muted")
            self._show_on_picture("Muted")
            print("Debug: Audio muted")
        else:  # Switching to unmuted
            describe(self.mute_btn, "Mute", "Turn sound off. Keyboard: M. The button stays pressed while muted.")
            self.mute_btn.setToolTip("Mute (M)")
            self.statusbar.showMessage("Sound on")
            self._show_on_picture("Sound on")
            print("Debug: Audio unmuted")

    def show_about(self):
        """Show the about dialog"""
        print("Debug: Showing about dialog")
        AboutDialog(APP_VERSION, str(self.icons_dir / 'tvhplayer.svg'), self.engine, self).exec()

    def checks_for_updates(self):
        return self.config['check_for_updates']

    def set_checks_for_updates(self, on):
        self.config['check_for_updates'] = bool(on)
        self.save_config()

    def _check_for_updates_when_due(self):
        if self.config['check_for_updates'] and check_due(self.config['last_update_check'], time.time()):
            self._start_update_check(quiet=True)

    def check_for_updates(self):
        """Help → Check for Updates: always answers, and shows a skipped version too."""
        self._start_update_check(quiet=False)

    def _start_update_check(self, quiet):
        if self._update_check is not None:
            # A quiet check already running answers out loud once asked by hand.
            self._update_check_quiet = self._update_check_quiet and quiet
            return
        self._update_check_quiet = quiet
        if not quiet:
            self.statusbar.showMessage("Checking for updates…")
        check = UpdateCheck(APP_VERSION, parent=self)
        check.done.connect(lambda release, error, check=check: self._on_update_checked(check, release, error))
        self._update_check = check
        self.check_updates_action.setEnabled(False)
        check.start()

    def _on_update_checked(self, check, release, error):
        if check is not self._update_check:
            return
        self._update_check = None
        self.check_updates_action.setEnabled(True)
        quiet = self._update_check_quiet
        if error:
            print(f"Debug: Update check failed: {error}")
            if not quiet:
                self.statusbar.showMessage("Could not check for updates")
                box = self._update_box(QMessageBox.Icon.Warning, "Check for Updates", "Could not check for updates.")
                box.setInformativeText(error)
                box.exec()
            return
        self.config['last_update_check'] = time.time()
        self.save_config()
        if not is_newer(release.version, APP_VERSION):
            print(f"Debug: TVHplayer {APP_VERSION} is up to date (latest release {release.version})")
            if not quiet:
                self.statusbar.showMessage("TVHplayer is up to date")
                self._update_box(
                    QMessageBox.Icon.Information, "Check for Updates",
                    f"You have the latest version of TVHplayer ({APP_VERSION}).",
                ).exec()
            return
        if quiet and release.version == self.config['skipped_update_version']:
            print(f"Debug: TVHplayer {release.version} is available but was skipped")
            return
        self.statusbar.showMessage(f"TVHplayer {release.version} is available")
        self._show_update_available(release)

    def _update_box(self, icon, title, text):
        # Settings is not modal: a box on the main window can open behind it.
        settings = self._settings_dialog
        parent = settings if settings is not None and settings.isVisible() else self
        box = QMessageBox(parent)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setText(text)
        # QMessageBox fits its text only; the title bar also needs room for its buttons.
        title_font = QFont(box.font())
        title_font.setBold(True)
        width = QFontMetrics(title_font).horizontalAdvance(title) + 200
        layout = box.layout()
        layout.addItem(
            QSpacerItem(width, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding),
            layout.rowCount(), 0, 1, layout.columnCount(),
        )
        return box

    def _show_update_available(self, release):
        if self._closing:
            return
        if self.background.hidden:
            self.background.deferred_update = release
            return
        box = self._update_box(
            QMessageBox.Icon.Information, "Update Available", f"TVHplayer {release.version} is available.")
        flatpak = installed_by_flatpak()
        if flatpak:
            box.setInformativeText(
                "This copy was installed with Flatpak. Update it from your software center, "
                "or run: flatpak update io.github.mfat.tvhplayer")
            open_page = None
        else:
            open_page = box.addButton("&Download", QMessageBox.ButtonRole.AcceptRole)
        skip = box.addButton("&Skip This Version", QMessageBox.ButtonRole.DestructiveRole)
        later = box.addButton("OK" if flatpak else "&Later", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(open_page or later)
        box.setEscapeButton(later)
        box.exec()
        clicked = box.clickedButton()
        if open_page is not None and clicked is open_page:
            QDesktopServices.openUrl(QUrl(release.url))
        elif clicked is skip:
            self.config['skipped_update_version'] = release.version
            self.save_config()

    def show_user_guide(self):
        """Open the user guide documentation"""
        print("Debug: Opening user guide")
        try:
            # Open the GitHub wiki URL in the default web browser
            url = "https://github.com/mfat/tvhplayer/wiki/User-Guide"
            
            # Open URL in the default web browser based on platform
            if platform.system() == "Linux":
                subprocess.Popen(["xdg-open", url])
            elif platform.system() == "Darwin":  # macOS
                subprocess.Popen(["open", url])
            elif platform.system() == "Windows":
                os.startfile(url)
            else:
                # Fallback using webbrowser module
                import webbrowser
                webbrowser.open(url)
                
            print(f"Opened user guide URL: {url}")
            
        except Exception as e:
            print(f"Error opening user guide URL: {str(e)}")
            QMessageBox.critical(
                self, 
                "Error",
                f"Failed to open user guide: {str(e)}",
                QMessageBox.StandardButton.Ok
            )

    def stop_recording(self):
        """Stop the running recording for the active channel.

        A lone running job is stopped even when no channel is highlighted.
        When several jobs are running, only the active channel is stopped.
        """
        print("Debug: Attempting to stop recordings")
        if self._stopping_recording:
            self.statusbar.showMessage("Still waiting for the server to stop the recording")
            return
        channel = self.active_channel()
        # Filled in by the job: what the server was recording when asked.
        running = []
        try:
            def change(stop_backend):
                # Which recordings to stop is read on the job's own connection
                # too: a slow server kept the window from answering meanwhile.
                entries = stop_backend.list_dvr_entries()
                running[:] = [entry for entry in entries if entry.category() == 'recording']
                targets = recordings_to_stop(entries, channel)
                for entry in targets:
                    print(f"Debug: Stopping recording: {entry.title} ({entry.uuid}) on {entry.channel_name}")
                    stop_backend.stop_dvr_entry(entry)
                return entries, targets

            def done(result, error):
                self._stopping_recording = False
                if error is not None:
                    self._stop_recording_failed(error, running)
                    return
                entries, targets = result
                if not targets:
                    if len(running) > 1 and channel is not None:
                        self.statusbar.showMessage(f"No recording in progress for {channel.name}")
                    elif len(running) > 1:
                        self.statusbar.showMessage("Select a channel to stop its recording")
                    else:
                        print("Debug: No active recordings found")
                        self.statusbar.showMessage("No active recordings to stop")
                        self.sync_recording_indicator(entries)
                    self._refresh_tasks()
                    return
                left = [entry for entry in entries if entry not in targets]
                self.channel_recordings_changed(left)
                if len(targets) >= len(running):
                    self.sync_recording_indicator(left)
                channel_name = targets[0].channel_name or (channel.name if channel else 'channel')
                if len(targets) == 1:
                    self.statusbar.showMessage(f"Stopped recording for {channel_name}")
                else:
                    self.statusbar.showMessage(f"Stopped {len(targets)} recordings for {channel_name}")
                self._show_on_picture("Recording stopped")
                self._refresh_tasks()

            # The server can take seconds to write the file out; the window stays usable.
            self.run_dvr_change(change, done)
            self._stopping_recording = True
            self.statusbar.showMessage("Stopping recording")
        except Exception as e:
            self._stop_recording_failed(e, running)

    def _stop_recording_failed(self, error, running):
        print(f"Debug: Error stopping recordings: {error}")
        self.statusbar.showMessage(f"Error stopping recordings: {error}")
        if len(running) <= 1:
            self.sync_recording_indicator()
        self._refresh_tasks()

    def _recording_count_changed(self, count):
        """Keep the indicator in sync with the unfiltered server and local tasks."""
        self.recording_indicator.set_count(count)
        if count > 0:
            if not self.is_recording:
                self.start_recording_indicator()
        elif self.is_recording:
            self.stop_recording_indicator()

    def start_recording_indicator(self):
        """Show the Recording pill in the status bar."""
        print("Debug: Starting recording indicator")
        self.is_recording = True
        self.recording_indicator.start()
        self._sync_record_controls()

    def stop_recording_indicator(self):
        """Hide the Recording pill."""
        print("Debug: Stopping recording indicator")
        self.is_recording = False
        self.recording_indicator.stop()
        self._sync_record_controls()

    def _show_recordings_in_tasks(self):
        """The Recording pill opens Tasks with the list focused."""
        self._open_tasks_pane()
        if self.tasks_pane.isVisible():
            self.tasks_pane.task_list.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_dvr_status(self):
        """Show DVR status dialog"""
        if not self._supports(Capability.SERVER_RECORDING):
            if self._supports(Capability.LOCAL_RECORDING):
                self.direct.show_recordings()
            else:
                self.statusbar.showMessage("Recordings are not available for this source.")
            return
        try:
            print("\nDebug: Opening DVR Status Dialog")
            dialog = DVRStatusDialog(self.get_backend(), self, server=self.current_server())
            dialog.show()
        except Exception as e:
            print(f"Debug: Error showing DVR status: {str(e)}")
            print(f"Debug: Traceback: {traceback.format_exc()}")
            self.statusbar.showMessage("The recordings could not be shown.")

    def play_url(self, url):
        """Play media from URL"""
        try:
            self._playback_channel = None
            self._stream = None
            self._show_playback_wait()
            self.player.play(url)
            self.statusbar.showMessage("Starting playback")
        except Exception as e:
            if self._awaiting_playback:
                self._awaiting_playback = False
                self._playback_active = False
                self._set_playback_spinner(False)
                self._protect_video_surface(False)
            QMessageBox.critical(self, "Error", f"Failed to play media: {str(e)}")

    def start_local_recording(self, channel):
        """Record a live channel, or the playing channel's buffered position."""
        if not self._supports(Capability.LOCAL_RECORDING):
            self.statusbar.showMessage("Recording is not available for this source.")
            return
        try:
            if isinstance(channel, dict):
                channel = Channel.from_raw(channel)
            elif isinstance(channel, str):
                selected = self.selected_channel()
                channel = selected if selected and selected.name == channel else None
            if not channel:
                print("Debug: No channel selected for recording")
                self.statusbar.showMessage("Please select a channel to record")
                return

            if is_builtin_server(self.current_server()):
                # The built-in server saves on this computer too: one Record window.
                self.start_recording(channel)
                return
            channel_name = channel.name
            if self._local_jobs_for(channel):
                self.statusbar.showMessage(f"{channel_name} is already recording to this computer")
                return
            print(f"Debug: Starting local recording for channel: {channel_name}")

            folder = self.local_recording_dir()
            if not ensure_recording_dir(folder):
                folder = self._ask_recording_dir(folder)
                if not folder:
                    return
            point = self._timeshift_point(channel)
            key = channel_key(channel)
            if key in self._starting_local:
                self.statusbar.showMessage("Still waiting for the server")
                return
            self._starting_local.add(key)
            self._with_programme_on_now(
                channel, lambda event: self._record_locally(channel, folder, point, event))
        except Exception as e:
            self._local_recording_failed(channel, e)

    def _timeshift_point(self, channel):
        """Where the player is when it plays ``channel`` behind live or paused, else None."""
        playing = getattr(self, '_playback_channel', None)
        if playing is None or channel_key(playing) != channel_key(channel):
            return None
        state = self._timeshift_state()
        if state is None or not (state.behind > 0 or state.paused):
            return None
        return self.player.buffer_recording_point()

    def _running_local_paths(self):
        return {job.recorder.file_path for job in self.local_jobs if job.is_running}

    def _record_from_buffer(self, channel, folder, point, duration, event):
        """Save the timeshift buffer from ``point`` on, then live, as a .ts file in ``folder``."""
        file_path = free_path(
            os.path.join(folder, local_recording_name(channel.name, datetime.now(), 'ts')),
            self._running_local_paths(),
        )
        try:
            recorder = self.player.record_buffer(file_path, point)
        except (RuntimeError, ValueError) as e:
            self._starting_local.discard(channel_key(channel))
            QMessageBox.warning(self, "Record from Timeshift", str(e))
            return
        self._begin_local_job(LocalJob(recorder, channel), duration, event, file_path)

    def _record_locally(self, channel, folder, point, programme):
        """Ask how long to record, then start recording to this computer."""
        try:
            channel_name = channel.name
            dialog = RecordingDurationDialog(self, channel, programme, save_dir=folder)
            if point is not None:
                dialog.set_timeshift_start(point.behind)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                print("Debug: Recording cancelled by user")
                self._starting_local.discard(channel_key(channel))
                return
            duration = dialog.get_duration()
            event = dialog.programme_event()
            from_buffer = point is not None and dialog.records_from_buffer()
            extra_options = []
            if not from_buffer:
                try:
                    extra_options = parse_ffmpeg_options(self.recording_ffmpeg_options())
                except ValueError as e:
                    self._starting_local.discard(channel_key(channel))
                    QMessageBox.warning(
                        self, "Record to This Computer",
                        f"The extra ffmpeg options in Settings cannot be read: {e}.",
                    )
                    return
            if from_buffer:
                self._record_from_buffer(channel, folder, point, duration, event)
                return
            if self._direct_source():
                self._starting_local.discard(channel_key(channel))
                now = int(time.time())
                self.direct.record(channel, event.title if event is not None else channel_name, now, now + duration)
                return
            file_path = free_path(
                os.path.join(folder, local_recording_name(channel_name, datetime.now(), self.recording_format())),
                self._running_local_paths(),
            )

            server = self.current_server() or {}

            def address_ready(stream_url, error):
                if error is not None:
                    self._local_recording_failed(channel, error)
                    return
                try:
                    job = LocalJob(self.new_local_recorder(), channel)
                    job.recorder.start(
                        stream_url,
                        file_path,
                        server.get('username') or '',
                        server.get('password') or '',
                        extra_options,
                    )
                    self._begin_local_job(job, duration, event, file_path)
                except Exception as e:
                    self._local_recording_failed(channel, e)

            # The server gives the stream address in the background.
            self.statusbar.showMessage(f"Asking the server for {channel_name}…")
            self.call_server(lambda backend: backend.stream_url(channel), address_ready)
        except Exception as e:
            self._local_recording_failed(channel, e)

    def _begin_local_job(self, job, duration, event, file_path):
        self._starting_local.discard(channel_key(job.channel))
        self.local_jobs.append(job)
        if self.recording_monitor is None:
            self.recording_monitor = QTimer(self)
            self.recording_monitor.timeout.connect(self.check_recording_status)
            self.recording_monitor.start(2000)
        job.end = time.time() + duration
        job.timer = QTimer(self)
        job.timer.setSingleShot(True)
        job.timer.timeout.connect(lambda: self.stop_local_recording(job))
        job.timer.start(duration * 1000)
        if event is not None:
            until = f"{event.title}, until {datetime.fromtimestamp(event.stop).strftime('%H:%M')}"
        else:
            until = f"{duration // 60} minutes"
        if is_builtin_server(self.current_server()):
            self.statusbar.showMessage(f"Recording started ({until}): {file_path}")
            self._show_on_picture("Recording from where you were watching")
        else:
            self.statusbar.showMessage(f"Local recording started ({until}): {file_path}")
            self._show_on_picture("Recording to this computer")
        self.start_recording_indicator()
        self._refresh_tasks(server=False)

    def _local_recording_failed(self, channel, error):
        if channel is not None and not isinstance(channel, str):
            try:
                self._starting_local.discard(channel_key(channel))
            except Exception:
                pass
        print(f"Debug: Local recording error: {error}")
        print(f"Debug: Traceback: {traceback.format_exc()}")
        self.statusbar.showMessage(f"Local recording error: {error}")

    def check_recording_status(self):
        """Check that each local recording is actually working"""
        for job in list(self.local_jobs):
            if job.managed is None and (job.is_running or job.end is not None):
                self._check_local_job(job)
        self._refresh_tasks(server=False)

    def _check_local_job(self, job):
        name = getattr(job.channel, 'name', '') or 'Unknown channel'
        try:
            status = job.recorder.status()
            if status.return_code is not None:
                if not status.exists or status.size == 0 or status.return_code != 0:
                    lines = [line.strip() for line in (status.stderr or '').splitlines() if line.strip()]
                    job.error = lines[-1] if lines else 'The recording ended early.'
                self.stop_local_recording(job)
                if job.error:
                    QMessageBox.critical(
                        self, "Recording Error",
                        f"Recording {name} failed. {status.stderr or 'No footage was saved.'}"
                    )
                return
            if not status.exists:
                if status.elapsed > 10:
                    self.stop_local_recording(job)
                    QMessageBox.warning(
                        self, "Local Recording Status", f"The recording file for {name} does not exist"
                    )
                return
            if status.stalled:
                # Keep the ffmpeg process. Restarting would discard the file
                # already being written.
                if not job.stall_noted:
                    job.stall_noted = True
                    self.statusbar.showMessage("Local recording stalled")
                return
            job.stall_noted = False
        except Exception as e:
            print(f"Debug: Error checking recording status: {str(e)}")
            QMessageBox.critical(self, "Recording Error", str(e))

    def stop_local_recording(self, job=None):
        """Stop job; without one, the active channel's local recordings, or else all of them."""
        if isinstance(job, LocalJob):
            jobs = [job]
        else:
            jobs = self._local_jobs_for(self.active_channel()) or [
                item for item in self.local_jobs if item.is_running
            ]
        try:
            for item in jobs:
                self._stop_local_job(item)
            if self.recording_monitor is not None and not self.local_recording_running():
                self.recording_monitor.stop()
                self.recording_monitor = None
            finishing = any(item.finishing is not None for item in jobs)
            self.statusbar.showMessage(
                "Finishing the local recording…" if finishing else "Local recording stopped")
            self._show_on_picture("Recording to this computer stopped")
            self.sync_recording_indicator()
            self._sync_record_controls()
        except Exception as e:
            print(f"Debug: Error stopping local recording: {str(e)}")
            self.statusbar.showMessage(f"Error stopping local recording: {str(e)}")
            self.sync_recording_indicator()
        self._refresh_tasks()

    def _stop_local_job(self, job):
        if job.managed is not None:
            # The user's doing: no other file is begun for it.
            manager, job.managed = job.managed, None
            manager.job_stopped(job)
        was_running = job.is_running or job.end is not None
        if job.timer is not None:
            job.timer.stop()
            job.timer = None
        job.end = None
        if job.finishing is not None:
            return
        if getattr(job.recorder, 'stops_in_background', False):
            job.convert_when_finished = was_running
            job.finish_in_background(self._local_job_finished_on_thread)
            return
        job.recorder.stop()
        self._convert_finished_job(job, was_running)

    def _local_job_finished_on_thread(self, job):
        try:
            self._local_job_finished.emit(job)
        except RuntimeError:
            # The window closed meanwhile.
            pass

    def _on_local_job_finished(self, job):
        job.finishing = None
        if getattr(self, '_closing', False):
            return
        if not any(item.finishing is not None for item in self.local_jobs):
            self.statusbar.showMessage("Local recording stopped")
        self._convert_finished_job(job, job.convert_when_finished)
        self._refresh_tasks(server=False)

    def _convert_finished_job(self, job, was_running):
        path = job.recorder.file_path
        if was_running and self.converts_after_recording() and not getattr(self, '_closing', False):
            if path and os.path.exists(path) and os.path.getsize(path) > 0:
                self.convert_for_editing(path, automatic=True)

    def closeEvent(self, event):
        """Save configuration when closing the application"""
        if self._closing:
            if getattr(self, '_close_resources_done', False):
                event.accept()
            else:
                event.ignore()
            return
        if self.background.close_to_background():
            event.ignore()
            return
        if not self.background.session_ending and not self._confirm_quit():
            if getattr(self, '_quit_lookup_call', None) is None:
                was_quitting = self.background.quitting
                self.background.quitting = False
                if was_quitting:
                    self.background.show_window()
            event.ignore()
            return
        self._closing = True
        self._shutdown_started_at = time.monotonic()
        # Stop foreground work before waiting for the backend. A queued stream
        # URL or playback-start callback must not revive it during shutdown.
        self._play_generation += 1
        self._pending_play_row = None
        self._jump = self._adjacent = None
        self._play_on_start = False
        self._playback_active = self._awaiting_playback = False
        for name in ('_playlist_update_timer', 'hw_check_timer', 'hw_check_late_timer', '_now_next_timer', '_conversion_timer'):
            timer = getattr(self, name, None)
            if timer is not None:
                timer.stop()
        self.tasks_pane.update_timer.stop()
        try:
            self.player.begin_shutdown()
        except (OSError, RuntimeError) as error:
            print(f'Debug: Could not request playback shutdown: {error}')
        media_info = getattr(self, '_media_info_dialog', None)
        if media_info is not None:
            media_info.close()
        self.background.shutdown()
        self._metadata_timer.stop()
        self.channel_model.set_channels([])
        fetch, self._channel_fetch = self._channel_fetch, None
        if fetch is not None and hasattr(fetch, 'cancel'):
            fetch.cancel()
        timer = getattr(self, '_timeshift_timer', None)
        if timer is not None:
            timer.stop()
        # Closing Settings saves an edit still being typed there.
        if self._settings_dialog is not None:
            self._settings_dialog.close()
        # Stopping the built-in server and background work takes seconds; out of
        # sight, the desktop does not offer to force quit a window that stopped answering.
        self.hide()
        QApplication.processEvents()
        self.save_config()
        self._stop_stream_log()
        self._waiting_playlist_jobs.clear()
        for job in self._playlist_jobs:
            job.cancel()
        self._guide_timer.stop()
        for job in self._guide_jobs.values():
            job.cancel()
        if self.builtin is not None:
            if getattr(self.builtin, 'uses_wslc', False):
                self._shutdown_backend_started_at = time.monotonic()
                self.builtin.shutdown_finished.connect(self._builtin_shutdown_finished)
                if not self.builtin.shut_down():
                    # Keep Qt and the supervisor alive while its worker stops
                    # the container. Never join it here.
                    event.ignore()
                    return
                self.builtin.shutdown_finished.disconnect(self._builtin_shutdown_finished)
            else:
                self.builtin.shut_down()
        self._finish_close_resources()
        super().closeEvent(event)
        self._quit_after_close()

    def _builtin_shutdown_finished(self):
        print(f'Debug: Shutdown: built-in backend took '
              f'{time.monotonic() - self._shutdown_backend_started_at:.3f}s')
        self.builtin.shutdown_finished.disconnect(self._builtin_shutdown_finished)
        self._finish_close_resources()
        self.close()
        self._quit_after_close()

    def _finish_close_resources(self):
        """Release remaining resources once the built-in backend is stopped."""
        if getattr(self, '_close_resources_done', False):
            return
        self.server_guide.shutdown()
        self._shutdown_step('direct playlists', self.direct.shutdown)
        workers_started = time.monotonic()
        # With the server gone, a running stream test notices within seconds.
        for job in self._playlist_jobs:
            if not job.shutdown(10000):
                print("Debug: A playlist refresh did not stop in time")
        if self._account_task is not None and not self._account_task.wait(10000):
            print("Debug: A provider did not answer in time")
        for job in self._guide_jobs.values():
            if not job.shutdown(10000):
                print("Debug: A guide update did not stop in time")
        print(f'Debug: Shutdown: playlist and guide workers took {time.monotonic() - workers_started:.3f}s')
        for job in self.local_jobs:
            self._shutdown_step('local recorder', job.wait_until_stopped)
        self._awake_timer.stop()
        self.sleep_inhibitor.release()
        for conversion in self.conversions:
            conversion.cancel()
        self._now_next_timer.stop()
        guide = getattr(self, '_guide', None)
        if guide is not None:
            self._shutdown_step('TV guide', guide.shutdown)
            guide.close()
        self._visible_logo_timer.stop()
        self._shutdown_step('logo loader', self.logo_loader.shutdown)
        if self.picon_job is not None:
            self.picon_job.cancel()
        self._shutdown_step('server connections', self.close_backend)
        if getattr(self, 'cast_manager', None) is not None:
            self._shutdown_step('Chromecast', self.cast_manager.close)
        if getattr(self, 'player', None) is not None:
            self._shutdown_step('mpv', self.player.close)
        if not self._shutdown_step('settings flush', self.config_store.flush, timeout=30):
            print("Debug: The settings were still being saved when TVHplayer closed")
        self._close_resources_done = True

    def _shutdown_step(self, name, operation, *args, **kwargs):
        started = time.monotonic()
        try:
            return operation(*args, **kwargs)
        finally:
            print(f'Debug: Shutdown: {name} took {time.monotonic() - started:.3f}s')

    def _quit_after_close(self):
        print(f'Debug: Shutdown: cleanup complete in {time.monotonic() - self._shutdown_started_at:.3f}s')
        # Hidden/transient windows must not keep an explicitly quit app alive.
        if getattr(QApplication.instance(), '_tvhplayer_instance', None) is not None:
            QApplication.instance().quit()

    def _builtin_credentials(self):
        supervisor = getattr(self, 'builtin', None)
        if supervisor is None:
            return '', ''
        return supervisor.username, supervisor.password

    def _confirm_quit(self):
        """Ask before quitting would lose a recording."""
        local_recording = ', '.join(
            job.describe() for job in getattr(self, 'local_jobs', None) or [] if job.is_running
        )
        titles = []
        upcoming = []
        lookup_failed = False
        supervisor = getattr(self, 'builtin', None)
        if supervisor is not None and supervisor.is_running():
            # Ask the built-in server itself, whichever server is selected. A
            # busy server kept the window from answering while it was asked, so
            # the question is asked off the UI thread; with the answer in, the
            # window is closed again and the answer is used.
            lookup, self._quit_lookup = getattr(self, '_quit_lookup', None), None
            if lookup is None:
                self._start_quit_lookup()
                return False
            titles, upcoming, lookup_failed = lookup
        playlist_updates = [
            job.source.name for job in getattr(self, '_playlist_jobs', []) if job.is_writing()
        ]
        converting = [Path(c.source).name for c in getattr(self, 'conversions', []) if c.is_active]
        message = quit_confirmation(
            titles, lookup_failed, upcoming, local_recording, playlist_updates, conversions=converting,
            planned=[item for item in self.direct.recordings.pending()
                     if not self.direct.recordings.is_active(item.id)],
        )
        if not message:
            return True
        answer = QMessageBox.question(
            self,
            "Quit TVHplayer?",
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _start_quit_lookup(self):
        """Ask the built-in server for its recordings, then close the window again."""
        if getattr(self, '_quit_lookup_call', None) is not None:
            return
        server = find_builtin_server(self.servers)

        def ask(_backend):
            if server is None:
                raise TvhError('Built-in server entry is missing')
            # Over HTSP the recordings come only after every channel, seconds
            # for a big list; the HTTP API answers with just the recordings.
            backend = create_backend(dict(server, protocol=PROTOCOL_HTTP))
            try:
                return backend.list_dvr_entries()
            finally:
                try:
                    backend.close()
                except Exception:
                    pass

        started = time.monotonic()

        def done(entries, error):
            print(f'Debug: Shutdown: recording check took {time.monotonic() - started:.3f}s')
            self._quit_lookup_call = None
            if error is not None:
                self._quit_lookup = ([], [], True)
            else:
                self._quit_lookup = (recording_titles(entries), upcoming_recordings(entries), False)
            self.close()

        self.statusbar.showMessage("Checking for recordings before quitting…")
        call = ServerCall(None, ask, self)
        self._quit_lookup_call = call
        call.done.connect(done)
        call.start()

    def _on_builtin_ready(self, http_port, htsp_port):
        self.servers = apply_builtin_endpoint(
            self.servers, http_port, htsp_port, *self._builtin_credentials()
        )
        self.config['builtin_http_port'] = http_port
        self.config['builtin_htsp_port'] = htsp_port
        # Setup is over; should the server need it again, that is news.
        self.config['setup_window_shown'] = 0
        self.config['portal_port'] = getattr(self.builtin, 'portal_port', 0) or self.config['portal_port']
        # Only the built-in server's connection is out of date. Another server's
        # holds its channel list: dropped, the next request opened a new one
        # whose fresh start emptied the list, and nothing loaded it again.
        if is_builtin_server(self.current_server()):
            self.close_backend()
            self.fetch_channels()
        self._load_guides_after_start(find_builtin_server(self.servers))
        if (self.builtin is not None and hasattr(self.builtin, 'applied_recordings_dir')
                and self.builtin.recordings_dir
                and self.builtin.applied_recordings_dir != self.builtin.recordings_dir):
            self.statusbar.showMessage(
                'The built-in server is available, but its recordings folder could not be applied. '
                'Check the folder in Settings before recording.'
            )

    def _on_builtin_failed(self, message):
        print(f"Debug: Built-in server failed: {message}")
        if self.background.hidden:
            self.background.show_window()
        if getattr(self.builtin, 'disabled', False):
            self.config['builtin_autostart'] = False
            self.save_config()
        windows_problem = hasattr(self.builtin, 'setup_checks')
        issue = getattr(self.builtin, 'setup_issue', None)
        step = self._builtin_setup_step(issue.action) if issue is not None else None
        self.statusbar.showMessage(step[0] if step else
                                   'The built-in server needs attention.' if windows_problem else message)
        if is_builtin_server(self.current_server()) and not self._channels:
            if windows_problem:
                self._show_builtin_problem()
            else:
                self._show_channel_state(message, retry=True)
        if (getattr(self.builtin, 'setup_issue', None) is not None
                and not getattr(self.builtin, 'disabled', False) and is_builtin_server(self.current_server())):
            self._offer_windows_backend_setup()

    def _offer_windows_backend_setup(self, restarted=0):
        """Open the setup window without being asked: once, and once more after the restart an install needs.

        The channel list and Add Source show the same step with a button, so a
        window that was closed does not come back until it is asked for.
        """
        shown = self.config.get('setup_window_shown') or 0
        if shown and (not restarted or restarted == shown):
            return
        self.config['setup_window_shown'] = restarted or 1
        self.save_config()
        self.show_windows_backend_setup()

    @staticmethod
    def _builtin_setup_step(action):
        try:
            from .windows_setup_checks import setup_step
        except ImportError:
            from windows_setup_checks import setup_step
        return setup_step(action)

    def _show_builtin_problem(self):
        try:
            from .core.windows_prerequisites import failed_checks
        except ImportError:
            from core.windows_prerequisites import failed_checks
        issue = getattr(self.builtin, 'setup_issue', None)
        action = issue.action if issue else ('bios' if getattr(self.builtin, 'disabled', False) else 'diagnose')
        rows = getattr(self.builtin, 'setup_checks', []) or failed_checks([], action)
        try:
            from .windows_setup_checks import problem_summary
        except ImportError:
            from windows_setup_checks import problem_summary
        diagnostic = getattr(self.builtin, 'last_error', '')
        summary = problem_summary(diagnostic) if diagnostic and action == 'diagnose' else 'The built-in server needs attention'
        step = self._builtin_setup_step(action) if issue else None
        if step:
            summary = '\n\n'.join(step)
        self._show_channel_state(summary,
                                 retry=not getattr(self.builtin, 'disabled', False))
        self.channel_state.checklist.set_checks(rows, setup=action if step else None)
        self.channel_state.checklist.set_diagnostics(getattr(self.builtin, 'last_error', ''))
        self.channel_state.checklist.show()

    def _on_builtin_progress(self, message):
        if is_builtin_server(self.current_server()) and not self._channels:
            self._show_channel_state('Loading channels', busy=True)
            self.statusbar.showMessage(message)

    def _fix_builtin_setup(self, action):
        dialog = self.show_windows_backend_setup()
        if action in ('install', 'update', 'repair'):
            dialog._fix(action)

    def _on_builtin_phase(self, phase):
        if (self.builtin is not None and self.builtin.status == phase
                and phase in ('stopped', 'failed') and self.background.hidden):
            self.background.show_window()
        if self.builtin is None or self.builtin.status != phase or not is_builtin_server(self.current_server()):
            return
        if phase == 'installing':
            if not self._channels:
                self._show_channel_state('Loading channels', busy=True)
        elif phase == 'stopping':
            self._show_channel_state('Stopping the built-in server…', busy=True)
        elif phase == 'stopped':
            self._show_channel_state('The built-in server is stopped.', retry=True)
            self.statusbar.showMessage('The built-in server is stopped.')

    def _resume_windows_backend_setup(self):
        if self.background.hidden:
            self.background.deferred_backend_setup = True
            return
        if getattr(self.builtin, 'disabled', False):
            return
        try:
            from .core.windows_prerequisites import pending_setup, restart_still_required
        except ImportError:
            from core.windows_prerequisites import pending_setup, restart_still_required
        # An unfinished setup is remembered. Someone who uses another server was
        # asked to install WSL at every start, with no way to say no.
        if not is_builtin_server(self.current_server()) and not self.config.get('builtin_autostart'):
            return
        pending = None if self.builtin.is_running() else pending_setup(self.builtin.config_dir)
        if pending:
            restarted = (pending.get('stage') == 'restart_required'
                         and not restart_still_required(self.builtin.config_dir))
            self._offer_windows_backend_setup((pending.get('boot_time') or 1) if restarted else 0)
            self.builtin.start()

    def show_windows_backend_setup(self, parent=None):
        parent = parent or QApplication.activeModalWidget() or self
        if getattr(self, '_windows_setup_dialog', None) is not None:
            if parent is not None and self._windows_setup_dialog.parentWidget() is not parent:
                dialog = self._windows_setup_dialog
                dialog.setParent(parent, dialog.windowFlags())
                dialog.show()
            self._windows_setup_dialog.raise_()
            return self._windows_setup_dialog
        try:
            from .windows_backend_setup import WindowsBackendSetup
        except ImportError:
            from windows_backend_setup import WindowsBackendSetup
        dialog = WindowsBackendSetup(self.builtin, parent or self)
        self._windows_setup_dialog = dialog
        def closed(_result):
            self._windows_setup_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(closed)
        dialog.show()
        return dialog

    def _set_builtin_autostart(self, checked):
        self.config['builtin_autostart'] = bool(checked)
        self.save_config()

    def open_builtin_web(self):
        supervisor = getattr(self, 'builtin', None)
        if supervisor is None or not supervisor.is_running():
            self.statusbar.showMessage("The built-in server is not running.")
            return
        # Access control is off (--noacl); the loopback URL needs no login.
        QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{supervisor.http_port}/"))

    def show_add_source(self, automatic=False):
        """Add channels to a server. ``automatic`` when the app offers it for a built-in server without any."""
        existing = self._add_source
        if existing is not None and existing.isVisible():
            existing.raise_()
            return
        dialog = self._add_source = AddSourceDialog(
            self, self, server=self.current_server(), automatic=automatic)
        dialog.dismiss_automatic.setChecked(bool(self.config.get('setup_dismissed')))
        self.config['setup_started'] = True
        self.save_config()
        dialog.finished.connect(lambda _result: self._add_source_closed(dialog))
        dialog.open()

    def _offer_channel_setup(self):
        if self._closing:
            return
        if self.background.hidden:
            self.background.deferred_setup = True
            return
        if (is_builtin_server(self.current_server()) and not self._channels
                and not self.config.get('setup_dismissed')):
            self.show_add_source(automatic=True)

    def _add_source_closed(self, dialog):
        if dialog.automatic:
            self.config['setup_dismissed'] = dialog.dismiss_automatic.isChecked()
            self.save_config()
        if self._add_source is dialog:
            self._add_source = None
        dialog.deleteLater()
        if dialog.wants_server:
            # After this window is gone.
            QTimer.singleShot(0, lambda: self.manage_sources(add_server=True))

    def picon_count(self):
        return len(self.picons) if self.picons is not None else 0

    def download_picons(self):
        """Fetch the newest picon pack, light or dark to suit the window. Returns the running job."""
        if self.picon_job is not None and self.picon_job.is_download():
            return self.picon_job
        dark_window = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        return self._start_picon_job(STYLE_LIGHT if dark_window else STYLE_DARK)

    def remove_picons(self):
        if self.picon_job is not None and self.picon_job.is_download():
            self.picon_job.cancel()
        # A pack is tens of thousands of files, seconds to delete on a slow
        # disk, all that time with the window frozen. Moved aside at once, so
        # a new download starts clean, the files are deleted off the UI thread.
        folder = Path(default_picon_dir())
        doomed = folder.with_name(f'{folder.name}.removing-{time.time_ns()}')
        try:
            folder.rename(doomed)
        except FileNotFoundError:
            pass
        except OSError:
            shutil.rmtree(folder, ignore_errors=True)
        # Also what an earlier removal left when the app quit before it was done.
        leftovers = list(folder.parent.glob(f'{folder.name}.removing-*'))
        if leftovers:
            threading.Thread(
                target=lambda: [shutil.rmtree(path, ignore_errors=True) for path in leftovers],
                name='picon-removal', daemon=True,
            ).start()
        self.picons = None
        self._picons_changed()

    def _read_picons(self):
        if self.picon_job is None:
            self._start_picon_job(None)

    def _start_picon_job(self, style):
        job = PiconJob(default_picon_dir(), style, self)
        self.picon_job = job
        job.finished.connect(lambda index, error, job=job: self._picon_job_done(job, index, error))
        job.start()
        return job

    def _picon_job_done(self, job, index, error):
        if job is self.picon_job:
            self.picon_job = None
        if error:
            if job.is_download():
                self.statusbar.showMessage(f"Could not download the picons: {error}")
            return
        self.picons = index if index is not None and len(index) else None
        if job.is_download():
            self.statusbar.showMessage(f"Downloaded {self.picon_count():,} channel logos.")
        self._picons_changed()

    def _picons_changed(self):
        # Picon files that could not be read before may be there now.
        self.logo_loader.forget()
        self._logo_pixmaps = {
            key: pixmap for key, pixmap in self._logo_pixmaps.items() if not key.startswith(PICON_PREFIX)
        }
        if self._channels:
            self._reload_channel_rows()
        guide = getattr(self, '_guide', None)
        if guide is not None:
            guide.grid.viewport().update()

    def server_for_playlist(self, source):
        """The server entry a playlist source was imported to, or None when it is gone."""
        for server in self.import_targets():
            if server_key(server) == source.server:
                return server
        return None

    def claim_playlist(self, source):
        key = source_key(source)
        if key in self._busy_playlists:
            return False
        self._busy_playlists.add(key)
        return True

    def release_playlist(self, source):
        self._busy_playlists.discard(source_key(source))
        if self._waiting_playlist_jobs:
            # Later, so a job that ends while it starts does not start others meanwhile.
            QTimer.singleShot(0, self._start_waiting_playlist_jobs)

    def is_playlist_busy(self, source):
        return source_key(source) in self._busy_playlists

    def stop_playlist_job(self, source):
        """Stop the update of ``source`` running here. Returns its job, or None."""
        for job in self._playlist_jobs:
            if job.is_running() and same_source(job.source, source):
                job.cancel()
                return job
        return None

    def forget_playlist_source(self, data):
        gone = PlaylistSource.from_dict(data)
        key = source_key(gone)
        # Saved playlists are compared without copying them: each holds its whole channel map.
        self.config['playlists'] = [
            raw for raw in self.config.get('playlists') or [] if saved_source_key(raw) != key
        ]
        self._playlist_accounts_changed()
        self._playlists_revision += 1
        self._failed_marks_timer.start()
        for guide in self.all_guide_sources():
            if guide.server == gone.server and guide.playlist == gone.location:
                self.remove_guide_source(guide)
        self.save_config()
        self._show_playlist_warning()

    def keep_playlist_job(self, job):
        """Let a playlist's stream test go on after its window closes."""
        job.setParent(self)
        if job not in self._playlist_jobs:
            self._playlist_jobs.append(job)
        self._playlist_watch.start()
        job.finished.connect(lambda message, _skipped: self._playlist_refreshed(message, job.server))
        job.failed.connect(self.statusbar.showMessage)
        job.finished.connect(lambda *_args: self._playlist_job_ended(job))
        job.failed.connect(lambda *_args: self._playlist_job_ended(job))

    def _playlist_job_ended(self, job):
        if job in self._playlist_jobs:
            self._playlist_jobs.remove(job)
            job.dispose()
        self._show_playlist_activity()
        self._show_playlist_warning()

    def show_settings(self):
        dialog = self._settings_dialog
        if dialog is None:
            dialog = SettingsDialog(self, self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.finished.connect(self._settings_closed)
            self._settings_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _settings_closed(self, _result):
        self._settings_dialog = None

    # Programme guides for servers on this computer -----------------------

    def choose_guide(self, channel):
        """Let the user pick the guide of one channel of the current server."""
        server = self.current_server()
        dialog = ChooseGuideDialog(self, server, str(channel.uuid), channel.name, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.changed:
            self.update_guide(server)

    def guide_servers(self):
        """Servers on this computer, which take a guide through their XMLTV socket."""
        return [server for server in self.import_targets() if is_local_server(server)]

    def guide_cache(self):
        portals = getattr(self.builtin, 'portals', None)
        return GuideCache(default_cache_dir() / 'guides',
                          portal_guide=portals.write_guide if portals is not None else None)

    def all_guide_sources(self):
        return [GuideSource.from_dict(raw) for raw in self.config.get('guide_sources') or []]

    def guide_sources(self, server):
        key = server_key(server)
        return [source for source in self.all_guide_sources() if source.server == key]

    def _save_guide_sources(self, sources):
        self.config['guide_sources'] = [source.to_dict() for source in sources]
        self.save_config()

    def add_guide_sources(self, server, entries, playlist=''):
        """Add ``(location, name)`` guides for ``server``. Returns whether any was new."""
        key = server_key(server)
        sources = self.all_guide_sources()
        cache = self.guide_cache()
        added = False
        for location, name in entries:
            if any(source.server == key and source.location == location for source in sources):
                continue
            source = GuideSource(location, key, name=name, playlist=playlist)
            if cache.summary(location) is not None:
                # The search for guides downloaded it already.
                try:
                    source.updated = source.tried = os.path.getmtime(cache.file(location))
                except OSError:
                    pass
            sources.append(source)
            added = True
        self._save_guide_sources(sources)
        return added

    def store_guide_source(self, changed):
        sources = self.all_guide_sources()
        for index, source in enumerate(sources):
            if (source.server, source.location) == (changed.server, changed.location):
                sources[index] = changed
        self._save_guide_sources(sources)

    def store_guide_states(self, updated):
        """Keep what an update learned about each source, without undoing changes made meanwhile."""
        states = {(source.server, source.location): source for source in updated}
        sources = self.all_guide_sources()
        for source in sources:
            state = states.get((source.server, source.location))
            if state is not None:
                source.updated, source.tried, source.error = state.updated, state.tried, state.error
        self._save_guide_sources(sources)

    def finds_guides(self):
        return bool(self.config['find_guides'])

    def set_finds_guides(self, on):
        self.config['find_guides'] = bool(on)
        self.save_config()

    def guide_search(self, server, asked=False):
        """What an update may look for, or None when the user does not want that. ``asked`` looks everywhere again."""
        if not self.finds_guides():
            return None
        key = server_key(server)
        now = time.time()
        seen = (self.config['guide_searches'].get(key) or {}).items()
        recent = () if asked else tuple(country for country, when in seen if 0 <= now - when < GUIDE_SEARCH_SECONDS)
        return GuideSearch(recent, tuple(self.config['guides_removed'].get(key) or ()))

    def guide_search_done(self, server, report):
        """Keep the guides an update found, unless the search was turned off meanwhile."""
        if not (report.searched or report.found) or not self.finds_guides():
            return
        key = server_key(server)
        self.config['guide_searches'][key] = {
            **(self.config['guide_searches'].get(key) or {}), **dict.fromkeys(report.searched, time.time())}
        self.add_guide_sources(server, [(source.location, source.name) for source in report.found])

    def remove_guide_source(self, gone, by_user=False):
        if by_user:
            removed = self.config['guides_removed'].setdefault(gone.server, [])
            if gone.location not in removed:
                removed.append(gone.location)
        remaining = [
            source for source in self.all_guide_sources()
            if (source.server, source.location) != (gone.server, gone.location)
        ]
        self._save_guide_sources(remaining)
        if not any(source.location == gone.location for source in remaining):
            self.guide_cache().forget(gone.location)

    def guide_choices(self, server):
        raw = (self.config.get('guide_choices') or {}).get(server_key(server)) or {}
        return {uuid: Choice.from_dict(data) for uuid, data in raw.items() if Choice.from_dict(data) is not None}

    def set_guide_choices(self, server, changes):
        """Channels' guides chosen by hand, saved at once: ``{uuid: Choice}``, or None to match by ID again."""
        key = server_key(server)
        choices = self.config.setdefault('guide_choices', {})
        channels = dict(choices.get(key) or {})
        for uuid, choice in changes.items():
            if choice is None:
                channels.pop(uuid, None)
            else:
                channels[uuid] = choice.to_dict()
        if channels:
            choices[key] = channels
        else:
            choices.pop(key, None)
        self.save_config()

    def guide_job(self, server):
        job = self._guide_jobs.get(server_key(server))
        return job if job is not None and job.is_running() else None

    def update_guide(self, server, force=False, automatic=False):
        """Update the server's guides and load them into it. Returns the running job."""
        running = self.guide_job(server)
        if running is not None:
            return running
        job = GuideJob(self, server, force, parent=self)
        self._guide_jobs[server_key(server)] = job
        job.finished.connect(lambda _report, job=job: self._guide_done(job, automatic))
        job.failed.connect(lambda _message, job=job: self._guide_done(job, automatic))
        job.start()
        return job

    def _load_guides_after_start(self, server):
        """Load a just started server's guides once the channel list has loaded, so the two do not compete."""
        self._guide_waiting = server
        # In case the list shown is another server's and is already loaded.
        QTimer.singleShot(GUIDE_START_FALLBACK_MS, self._start_waiting_guides)

    def _channel_list_settled(self):
        if self._guide_waiting is not None:
            QTimer.singleShot(GUIDE_AFTER_CHANNELS_MS, self._start_waiting_guides)

    def _start_waiting_guides(self):
        server, self._guide_waiting = self._guide_waiting, None
        if server is not None:
            self._update_due_guides(started=server)

    def _guide_done(self, job, automatic):
        if self._closing:
            return
        if job.ok and not getattr(job.report, 'unchanged', False):
            self._programmes_changed(job.server)
        if automatic and job.ok and job.report is not None and job.report.unchanged:
            return
        if automatic and not job.ok:
            # A server that is not running now should not fill the status bar every half hour.
            print(f"Debug: Guide update for {job.server.get('name', '')}: {job.message}")
            return
        self.statusbar.showMessage(job.message)

    def _programmes_changed(self, server):
        """Show a guide just loaded into ``server`` in the channel list and the guide window.

        The server takes in what it was sent in its own time, seconds to a
        minute for a large guide, so it is asked a few times.
        """
        key = server_key(server)
        for wait in GUIDE_SHOWN_MS:
            QTimer.singleShot(wait, lambda last=wait == GUIDE_SHOWN_MS[-1]: self._show_new_programmes(key, last))

    def _show_new_programmes(self, key, last):
        current = self.current_server()
        if self._closing or not current or server_key(current) != key:
            return
        if self._channels and self._wants_now_next():
            self._start_now_next_fetch()
        guide = getattr(self, '_guide', None)
        if last and guide is not None:
            guide.programmes_changed()

    def _update_due_guides(self, started=None):
        """Load the guides of servers on this computer when one of them is due.

        A server that just ``started`` gets them anyway, from the copies kept
        when none is due: its own EPG may be gone or older than they are.
        """
        if self._closing:
            return
        for server in self.guide_servers():
            sources = self.guide_sources(server)
            just_started = started is not None and self._same_server(server, started)
            if not sources or not (just_started or any(source.is_due() for source in sources)):
                continue
            if is_builtin_server(server) and not (self.builtin is not None and self.builtin.is_running()):
                continue
            self.update_guide(server, automatic=True)

    def after_playlist_sync(self, server, source, guide_url, result):
        """Use the playlist's own guide, and match the guide to channels it added or changed."""
        if self._closing or not is_local_server(server):
            return
        added = False
        if guide_url:
            key = server_key(server)
            for guide in self.all_guide_sources():
                if guide.server == key and guide.playlist == source.location and guide.location != guide_url:
                    self.remove_guide_source(guide)
            added = self.add_guide_sources(server, [(guide_url, f'{source.name} guide')], playlist=source.location)
        if (self.guide_sources(server) or self.finds_guides()) and (
                added or result.added or result.updated or result.removed):
            self.update_guide(server, automatic=not added)

    def shows_channel_logos(self):
        return bool(self.channel_options['logos'])

    def set_shows_channel_logos(self, on):
        # The action saves the option and redraws the list.
        self._channel_option_actions['logos'].setChecked(bool(on))

    def plays_on_start(self):
        return self.config['play_on_start']

    def set_plays_on_start(self, on):
        self.config['play_on_start'] = bool(on)
        self.save_config()

    def hardware_decoding(self):
        return self.config['hardware_decoding']

    def set_hardware_decoding(self, mode):
        self.player.set_hardware_decoding(mode)
        self.config['hardware_decoding'] = mode
        self.save_config()

    def language(self, key):
        return self.config[key]

    def set_language(self, key, value):
        """Applies the next time a channel starts."""
        self.config[key] = value
        self.save_config()

    def starts_channels_fast(self):
        return self.config['fast_channel_start']

    def set_starts_channels_fast(self, on):
        """Applies the next time a channel starts."""
        self.config['fast_channel_start'] = bool(on)
        self.save_config()
        self.player.set_fast_start(bool(on))

    def timeshift_on_disk(self):
        return self.config['timeshift_on_disk']

    def set_timeshift_on_disk(self, on):
        """Applies the next time a channel starts."""
        self.config['timeshift_on_disk'] = bool(on)
        self.save_config()
        self._apply_timeshift_store()

    def timeshift_gb(self):
        return self.config['timeshift_gb']

    def set_timeshift_gb(self, gb):
        self.config['timeshift_gb'] = int(gb)
        self.save_config()
        self._apply_timeshift_store()

    def _apply_timeshift_store(self):
        on = self.config['timeshift_on_disk']
        folder = str(default_cache_dir() / 'timeshift') if on else None
        self.player.set_timeshift_store(folder, self.config['timeshift_gb'] * 1024 ** 3)

    def uses_live_resize(self):
        """The picture changes size while a divider moves. Off before Qt 6.11 until chosen."""
        try:
            from .video_widget import use_live_resize
        except ImportError:
            from video_widget import use_live_resize
        return use_live_resize(self.config.get('live_resize'))

    def set_uses_live_resize(self, on):
        self.config['live_resize'] = bool(on)
        self.save_config()
        self.splitter.setOpaqueResize(bool(on))

    def can_draw_title_bar(self):
        """Whether the title bar switch applies on this desktop (GNOME/KDE)."""
        environ = LAUNCH_ENVIRON or os.environ
        return window_frame.wants_own_title_bar(QApplication.platformName(), environ)

    def draws_title_bar(self):
        """The Settings choice, or the desktop's default until one is made; the
        window in use keeps its title bar until the next start."""
        environ = LAUNCH_ENVIRON or os.environ
        return window_frame.uses_own_title_bar(self.config.get('title_bar'), QApplication.platformName(), environ)

    def set_draws_title_bar(self, on):
        self.config['title_bar'] = bool(on)
        self.save_config()

    def theme_choice(self):
        """The Settings choice: TVHplayer or a Qt style."""
        return self.config['ui_theme']

    def set_theme_choice(self, theme):
        """Save the choice and use it now, unless high contrast keeps the system look."""
        self.config['ui_theme'] = theme
        self.save_config()
        app = QApplication.instance()
        running = self.running_theme()
        if running is None or theme == running:
            return
        if apply_theme(app, theme, NoDialogButtonIconsStyle):
            polish_main_window(self)

    def color_scheme_choice(self):
        """Light or dark as the desktop is (system), or always light or dark."""
        return self.config['color_scheme']

    def set_color_scheme_choice(self, mode):
        self.config['color_scheme'] = mode
        self.save_config()
        set_color_scheme(QApplication.instance(), mode)

    def accent_choice(self):
        return normalize_accent(self.config['accent_color'])

    def set_accent_choice(self, key):
        self.config['accent_color'] = key
        self.save_config()
        if self.running_theme() is not None:
            set_accent(QApplication.instance(), key)

    def window_color_choice(self):
        return self.config['window_color']

    def set_window_color_choice(self, key):
        self.config['window_color'] = key
        self.save_config()
        if self.running_theme() is not None:
            set_window_color(QApplication.instance(), key)

    def running_theme(self):
        """The theme in use; None when high contrast kept the system look."""
        app = QApplication.instance()
        return app.property('tvhplayer_theme') if app is not None else None

    def stays_awake_for_scheduled(self):
        return self.config['stay_awake_for_scheduled']

    def set_stays_awake_for_scheduled(self, on):
        self.config['stay_awake_for_scheduled'] = bool(on)
        self.save_config()
        self._sync_awake()

    def extra_dns_enabled(self):
        return bool(self.config.get('wslc_extra_dns'))

    def extra_dns_address(self):
        return self.config.get('wslc_extra_dns_address') or ''

    def set_extra_dns(self, enabled, address):
        """Save an extra WSLc DNS server. It is used the next time the server starts."""
        try:
            from .core.windows_dns import DnsAddressError, canonical_dns_address
        except ImportError:
            from core.windows_dns import DnsAddressError, canonical_dns_address
        enabled = bool(enabled)
        text = '' if address is None else str(address)
        if enabled:
            stored = canonical_dns_address(text)
        else:
            try:
                stored = canonical_dns_address(text) if text.strip() else self.extra_dns_address()
            except DnsAddressError:
                stored = self.extra_dns_address()
        self.config['wslc_extra_dns'] = bool(enabled and stored)
        if stored:
            self.config['wslc_extra_dns_address'] = stored
        elif not enabled:
            self.config['wslc_extra_dns_address'] = ''
        self.save_config()
        if getattr(self.builtin, 'uses_wslc', False):
            self.builtin.extra_dns = stored if self.config['wslc_extra_dns'] else ''
        return self.config['wslc_extra_dns']

    def recording_padding(self):
        """Minutes that recordings of the built-in server and direct playlists start early and end late."""
        return self.config['builtin_padding_early'], self.config['builtin_padding_late']

    def set_recording_padding(self, early, late):
        self.config['builtin_padding_early'] = int(early)
        self.config['builtin_padding_late'] = int(late)
        self.save_config()
        if self.builtin is not None and not self.builtin.set_padding(self.recording_padding()):
            self.statusbar.showMessage("The built-in server keeps its old margins until it starts again.")

    def low_space_gb(self):
        return self.config['low_space_gb']

    def set_low_space_gb(self, gb):
        self.config['low_space_gb'] = int(gb)
        self.save_config()
        self._check_disk_space()

    def local_recording_dir(self):
        return self.config.get('local_recording_dir') or default_recording_dir()

    def local_recording_display(self):
        return recording_folder_display(
            self.local_recording_dir(), self.config.get('local_recording_display', ''), document_host_path)

    def recording_folder_problem(self):
        folder = self.local_recording_dir()
        return recording_dir_error(folder) if folder else ''

    def set_local_recording_dir(self, folder):
        error = recording_dir_error(folder)
        if error:
            QMessageBox.warning(self, "Recordings Folder", f"TVHplayer cannot save recordings in {folder}.\n\n{error}")
            return False
        self.config['local_recording_dir'] = folder
        self.config['local_recording_display'] = recording_folder_display(folder, '', document_host_path)
        self.save_config()
        if self._settings_dialog is not None:
            self._settings_dialog.folder_edit.setText(self.local_recording_display())
        if self.builtin is not None and not self.builtin.set_recordings_dir(folder):
            self.statusbar.showMessage("The built-in server keeps its old recordings folder until it starts again.")
        if self._settings_dialog is not None:
            self._settings_dialog._refresh_folder_status()
        self._check_disk_space()
        return True

    def server_recordings_ready(self):
        """Before recording on the built-in server: a folder it can save in, asked for if needed."""
        if not is_builtin_server(self.current_server()):
            return True
        folder = self.local_recording_dir()
        if not ensure_recording_dir(folder):
            folder = self._ask_recording_dir(folder)
            if not folder:
                return False
        # recordings_dir is the desired folder, including after a failed update.
        # Confirm the server's profile before scheduling, even when it matches.
        if self.builtin is not None and not self.builtin.set_recordings_dir(folder):
            QMessageBox.warning(
                self, "Recordings Folder",
                "The built-in server could not use the recordings folder. Try recording again when the server is ready.",
            )
            return False
        return True

    def recording_format(self):
        return self.config['local_recording_format']

    def set_recording_format(self, fmt):
        self.config['local_recording_format'] = fmt
        self.save_config()

    def recording_ffmpeg_options(self):
        return self.config['local_recording_ffmpeg_options']

    def set_recording_ffmpeg_options(self, text):
        self.config['local_recording_ffmpeg_options'] = text
        self.save_config()

    def converts_after_recording(self):
        return self.config['convert_after_recording']

    def set_converts_after_recording(self, on):
        self.config['convert_after_recording'] = bool(on)
        self.save_config()

    def convert_options(self):
        return self.config['convert_options'] or convert.DEFAULT_CONVERT_OPTIONS

    def set_convert_options(self, text):
        # Kept empty while it is the default, so a better default reaches everyone.
        self.config['convert_options'] = '' if text == convert.DEFAULT_CONVERT_OPTIONS else text
        self.save_config()

    def deletes_converted_original(self):
        return self.config['delete_converted_original']

    def set_deletes_converted_original(self, on):
        self.config['delete_converted_original'] = bool(on)
        self.save_config()

    def conversion_problem(self, text):
        """Why ``text`` cannot convert with this computer's ffmpeg, or ''. Bad quoting counts."""
        try:
            return convert.missing_encoder(convert.usable_options(text)) or ''
        except ValueError as e:
            return f"These options cannot be read ({e})."

    def convert_for_editing(self, path, automatic=False):
        """Queue an edit-friendly copy of ``path``. ``automatic`` is the one made after a recording."""
        text = self.convert_options()
        problem = self.conversion_problem(text)
        if problem:
            message = f"Cannot convert {Path(path).name} for editing. {problem} Change the conversion options in Settings."
            if automatic:
                self.statusbar.showMessage(message)
            else:
                QMessageBox.warning(self, "Convert for Editing", message)
            return None
        text = convert.usable_options(text)
        # A file picked through the Flatpak's portal sits in a folder the app cannot write to.
        folder = os.path.dirname(os.path.abspath(path))
        if not os.access(folder, os.W_OK):
            folder = self.local_recording_dir()
            if not ensure_recording_dir(folder):
                folder = self._ask_recording_dir(folder)
                if not folder:
                    return None
        conversion = convert.Conversion(
            path,
            convert.edit_path(path, folder, {c.target for c in self.conversions if c.is_active}),
            parse_ffmpeg_options(text),
            delete_original=automatic and self.deletes_converted_original(),
        )
        conversion.queued_at = time.time()
        self.conversions.append(conversion)
        self.statusbar.showMessage(f"Converting {Path(path).name} for editing")
        self._conversion_timer.start(1000)
        self._tick_conversions()
        return conversion

    def cancel_conversion(self, conversion):
        conversion.cancel()
        self.statusbar.showMessage(f"Stopped converting {Path(conversion.source).name}. The original is kept.")
        self._tick_conversions()

    def _tick_conversions(self):
        """Start the next conversion when none runs, and tell how finished ones went."""
        for conversion in self.conversions:
            if conversion.status in (convert.DONE, convert.FAILED) and not getattr(conversion, 'announced', False):
                conversion.announced = True
                name = Path(conversion.source).name
                if conversion.status == convert.DONE:
                    self.statusbar.showMessage(f"Converted {name} for editing: {conversion.target}")
                else:
                    self.statusbar.showMessage(f"Could not convert {name} for editing: {conversion.error}")
        if not any(c.status == convert.CONVERTING for c in self.conversions):
            waiting = next((c for c in self.conversions if c.status == convert.WAITING), None)
            if waiting is not None:
                waiting.start()
        if not any(c.is_active for c in self.conversions):
            self._conversion_timer.stop()
        pane = getattr(self, 'tasks_pane', None)
        if pane is not None:
            pane.refresh(server=False)

    def _ask_recording_dir(self, previous):
        """Ask for the recordings folder and keep it; '' when none was chosen."""
        if previous:
            text = (f"TVHplayer cannot save recordings in {previous}. "
                    "Choose another folder; recordings go there from now on.")
            error = recording_dir_error(previous)
            if error:
                text += f"\n\n{error}"
        else:
            text = ("Choose a folder for recordings. "
                    "Recordings go there from now on; you can change it in Settings.")
        box = QMessageBox(QMessageBox.Icon.Information, "Recordings Folder", text, parent=self)
        choose = box.addButton("&Choose Folder…", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(choose)
        box.exec()
        if box.clickedButton() is not choose:
            return ''
        folder = QFileDialog.getExistingDirectory(self, "Recordings Folder", str(Path.home()))
        if not folder:
            return ''
        return folder if self.set_local_recording_dir(folder) else ''

    def _remember_channel(self, channel):
        last = {'server': self._channels_server, 'key': channel_key(channel), 'name': channel.name}
        if not self._channels_server:
            return
        recent = remember_recent(self.config['recent_channels'], self._channels_server, last['key'])
        if recent and self.tag_combo.currentData() == RECENTS:
            self._apply_channel_filter()
        if recent or self.config['last_channel'] != last:
            self.config['last_channel'] = last
            self.save_config()

    def playlist_updates(self):
        return self.config['playlist_updates']

    def set_playlist_updates(self, every):
        """When playlists that follow Settings are updated; one already due starts within a minute."""
        self.config['playlist_updates'] = every
        self.save_config()

    def hides_dead_channels(self):
        return self.config['hide_dead_channels']

    def marks_dead_channels(self):
        return self.config['mark_dead_channels']

    def set_marks_dead_channels(self, on):
        self.config['mark_dead_channels'] = bool(on)
        self.save_config()
        self._mark_failed_channels()

    def set_hides_dead_channels(self, on):
        self.config['hide_dead_channels'] = bool(on)
        self.save_config()
        if on:
            for job in [job for job in self._waiting_playlist_jobs if job.action == PlaylistJob.SHOW]:
                self._waiting_playlist_jobs.remove(job)
                self._playlist_job_ended(job)
        else:
            # A playlist being updated is shown once its update ends.
            self._start_playlist_jobs(PlaylistJob.SHOW)

    def check_playlist_channels(self):
        """Test every imported playlist's streams now and hide those that fail."""
        return self._start_playlist_jobs(PlaylistJob.CHECK)

    def playlist_checks(self):
        """Checks of playlists that are running or waiting to start."""
        return [job for job in self._playlist_jobs if job.action == PlaylistJob.CHECK]

    def playlist_job(self, source):
        """The background job of a playlist, the running one first, or None."""
        jobs = [job for job in self._playlist_jobs if same_source(job.source, source)]
        return next((job for job in jobs if job.is_running()), jobs[0] if jobs else None)

    def playlist_check_text(self):
        """How far the running checks have got together, or ''."""
        jobs = [job for job in self.playlist_checks() if job.is_running()]
        done, total = sum(job.done for job in jobs), sum(job.total for job in jobs)
        if not jobs:
            return ''
        waiting = len(self.playlist_checks()) - len(jobs)
        more = '' if not waiting else ', 1 more playlist to go' if waiting == 1 else f', {waiting} more playlists to go'
        if total <= 0:
            return f'Checking channels…{more}'
        return f'Checking channels: {done:,} of {total:,} ({min(done * 100 // total, 100)}%){more}'

    def _show_playlist_activity(self):
        if self._closing:
            self._playlist_watch.stop()
            return
        text = self.playlist_check_text()
        if not text:
            job = next((job for job in self._playlist_jobs if job.is_running()), None)
            text = f'{job.source.name}: {job.activity()}' if job is not None else ''
        if self.playlist_activity.text() != text:
            self.playlist_activity.setText(text.replace('&', '&&'))
            self.playlist_activity.setAccessibleName(text or "Playlist activity")
        self.playlist_activity.setVisible(bool(text))
        if not self._playlist_jobs:
            self._playlist_watch.stop()

    def _show_playlist_warning(self):
        """Say which subscription has ended, or ends within days."""
        now = time.time()
        found = {'blocked': [], 'ended': [], 'soon': []}
        for raw in [*(self.config.get('playlists') or []), *(self.config.get('direct_playlists') or [])]:
            state, words = account_state(raw, now)
            if state in found:
                text = f"{raw.get('name') or 'A playlist'} {'is ' if state == 'blocked' else ''}{words}"
                found[state].append((text, raw))
        worst = found['blocked'] + found['ended'] + found['soon']
        self._warned_source = worst[0][1] if worst else None
        messages = [text for text, _raw in worst]
        more = f' (and {len(messages) - 1} more)' if len(messages) > 1 else ''
        text = messages[0] + more if messages else ''
        self.playlist_warning.setText(text.replace('&', '&&'))
        self.playlist_warning.setAccessibleName(text or "Subscription")
        self.playlist_warning.setVisible(bool(text))

    def _ask_due_account(self):
        """Ask one provider, off the window's thread, when its account ends; once a day for each playlist."""
        if self._closing or self._account_task is not None:
            return
        now = time.time()
        for raw in [*(self.config.get('playlists') or []), *(self.config.get('direct_playlists') or [])]:
            key = saved_source_key(raw)
            if not account_is_due(raw, now) or self._account_retry.get(key, 0) > time.monotonic():
                continue
            self._account_retry[key] = time.monotonic() + PLAYLIST_RETRY_SECONDS
            location, headers = raw['location'], dict(raw.get('request_headers') or {})
            task = AccountCheck(location, headers, self)
            task.done.connect(lambda account, key=key, location=location: self._account_answered(key, location, account))
            self._account_task = task
            task.start()
            return

    def _account_answered(self, key, location, account):
        task, self._account_task = self._account_task, None
        if task is not None:
            task.wait()
            task.deleteLater()
        if self._closing or account is None:
            return
        for source in self._direct_sources:
            if saved_source_key(source.to_dict()) == key and source.location == location:
                source.take_account(account, time.time())
                self.direct_account_changed()
        for raw in self.config.get('playlists') or []:
            # Edited meanwhile, the answer is about another password.
            if saved_source_key(raw) == key and raw.get('location') == location:
                source = PlaylistSource.from_dict(raw)
                source.take_account(account, time.time())
                for job in self._playlist_jobs:
                    if same_source(job.source, source):
                        job.source.take_account(account, time.time())
                self.store_playlist_source(source.to_dict())
                break
        self._show_playlist_warning()

    def _update_due_playlist(self):
        """Read one playlist again when its automatic update is due; the next one waits its turn."""
        if self._closing or any(job.is_running() for job in self._playlist_jobs):
            return
        now = time.time()
        for raw in self.config.get('playlists') or []:
            due = update_is_due(raw, self._started_at, now, self.config['playlist_updates'])
            if not due and not (raw.get('applied') and raw.get('network_uuid')):
                continue
            if self._playlist_retry.get(saved_source_key(raw), 0) > time.monotonic():
                continue
            source = PlaylistSource.from_dict(raw)
            server = self.server_for_playlist(source)
            if server is None or self.is_playlist_busy(source):
                continue
            if not self._server_can_be_asked(server):
                continue
            if not due:
                # An edit the server could not be given when it was made.
                self._send_playlist_settings(source, server)
                return
            self._playlist_retry[source_key(source)] = time.monotonic() + PLAYLIST_RETRY_SECONDS
            job = PlaylistJob(self, source, server, parent=self)
            self._playlist_jobs.append(job)
            self._playlist_watch.start()
            job.finished.connect(lambda *_args, job=job: self._playlist_updated_itself(job))
            # A server that is off now should not fill the status bar every hour.
            job.failed.connect(lambda message, name=source.name: print(f'Debug: Automatic update of {name}: {message}'))
            for signal in (job.finished, job.failed):
                signal.connect(lambda *_args, job=job: self._playlist_job_ended(job))
            print(f'Debug: Updating playlist {source.name}')
            job.start()
            return

    def _playlist_updated_itself(self, job):
        result = job.result
        if self._closing or result is None or result.cancelled:
            return
        if result.added or result.updated or result.removed:
            self.statusbar.showMessage(f'Updated the channels from {job.source.name}.')
            if self.is_current_server(job.server):
                self.fetch_channels(keep_place=True)

    def save_playlist_settings(self, existing, source, server):
        """Keep an edited playlist's name, account, headers and schedule at once.

        An update or check still running takes them too, or its next save would
        undo them. Returns the job that gives them to the channels on the server,
        which waits while the playlist is busy, or None when there is nothing to
        send or the server is not running; ``_update_due_playlist`` sends it later.
        """
        settings = dict(source.server_settings(), update_every=source.update_every)
        for job in self._playlist_jobs:
            if same_source(job.source, existing):
                job.source.edit(**settings)
        self.store_playlist_source(source.to_dict(), replaces=existing.to_dict())
        if source.applied is None or not source.network_uuid or not self._server_can_be_asked(server):
            return None
        waiting = [job for job in self._waiting_playlist_jobs
                   if job.action == PlaylistJob.SAVE and same_source(job.source, source)]
        return waiting[0] if waiting else self._send_playlist_settings(source, server)

    def _server_can_be_asked(self, server):
        # The built-in server is not started only for this.
        return not is_builtin_server(server) or (self.builtin is not None and self.builtin.is_running())

    def _send_playlist_settings(self, source, server):
        self._playlist_retry[source_key(source)] = time.monotonic() + PLAYLIST_RETRY_SECONDS
        job = PlaylistJob(self, source, server, action=PlaylistJob.SAVE, parent=self)
        self._playlist_jobs.append(job)
        for signal in (job.finished, job.failed):
            signal.connect(lambda *_args, job=job: self._playlist_job_ended(job))
        self._waiting_playlist_jobs.append(job)
        self._start_waiting_playlist_jobs()
        return job

    def _start_playlist_jobs(self, action):
        # A job doing this already, or waiting to, is enough.
        doing = {source_key(job.source) for job in self._playlist_jobs if job.action == action}
        jobs = []
        for source in self.playlist_sources():
            server = self.server_for_playlist(source)
            if server is None or source_key(source) in doing:
                continue
            job = PlaylistJob(self, source, server, action=action, parent=self)
            self.keep_playlist_job(job)
            jobs.append(job)
        # Started after all are listed, so a job that fails at once is still counted.
        self._waiting_playlist_jobs.extend(jobs)
        self._start_waiting_playlist_jobs()
        return jobs

    def _start_waiting_playlist_jobs(self):
        """Start each waiting job whose playlist is free.

        A server checks one playlist at a time: each check tests as many
        streams at once as its playlist allows, and playlists often share a
        provider account.
        """
        if self._closing:
            return
        saved = {source_key(source): source for source in self.playlist_sources()}
        checking = {
            job.source.server for job in self._playlist_jobs
            if job.action == PlaylistJob.CHECK and job.is_running()
        }
        for job in list(self._waiting_playlist_jobs):
            if job not in self._waiting_playlist_jobs:
                continue
            if source_key(job.source) not in saved:
                # Removed while it waited.
                self._waiting_playlist_jobs.remove(job)
                self._playlist_job_ended(job)
                continue
            if self.is_playlist_busy(job.source):
                continue
            if job.action == PlaylistJob.CHECK:
                if job.source.server in checking:
                    continue
                checking.add(job.source.server)
            self._waiting_playlist_jobs.remove(job)
            # The playlist may have been edited while the job waited; saving an old copy would undo that.
            job.source = saved[source_key(job.source)]
            job.start()

    def _playlist_refreshed(self, message, server):
        self.playlist_imported(server)
        self.statusbar.showMessage(message)

    def import_targets(self):
        """Servers a playlist can go to: the built-in server first, then the user's."""
        targets = []
        builtin = find_builtin_server(self.servers)
        if builtin is not None and self.builtin is not None and self.builtin.available:
            targets.append(builtin)
        targets.extend(server for server in self.servers if not is_builtin_server(server))
        return targets

    def playlist_sources(self):
        return [PlaylistSource.from_dict(raw) for raw in self.config.get('playlists') or []]

    def supports_portals(self):
        """Whether the built-in server can have them: it runs with the app that asks the portal."""
        return self.builtin is not None and self.builtin.available and hasattr(self.builtin, 'portals')

    def portal_helper(self):
        """The helper that gives portal channels their addresses, started."""
        helper = self.builtin.start_portals()
        self.config['portal_port'] = helper.port
        return helper

    def _playlist_accounts_changed(self):
        if self.builtin is not None and hasattr(self.builtin, 'portals'):
            self.builtin.portals.set_accounts(self.config.get('playlists'))

    def store_playlist_source(self, data, replaces=None):
        """Save a playlist over its saved copy, or over ``replaces`` when its address or account changed.

        A running import calls this every few seconds, so only the playlist
        that changed is touched: the others, each with its whole channel map,
        are neither copied nor written to disk again.
        """
        raw = PlaylistSource.from_dict(data).to_dict()
        key = saved_source_key(replaces if replaces is not None else raw)
        playlists = list(self.config.get('playlists') or [])
        replaced_location = ''
        for index, existing in enumerate(playlists):
            if saved_source_key(existing) == key:
                location = str(existing.get('location') or '')
                replaced_location = location if location != raw['location'] else ''
                # The saved copy names the state file; a job's copy may have been made before it had one.
                raw['state_id'] = valid_state_id(existing.get('state_id')) or raw['state_id']
                playlists[index] = raw
                break
        else:
            playlists.append(raw)
        self.config['playlists'] = playlists
        self._playlist_accounts_changed()
        self._playlists_revision += 1
        self._failed_marks_timer.start()
        if replaced_location:
            guides = self.all_guide_sources()
            for guide in guides:
                if guide.server == raw['server'] and guide.playlist == replaced_location:
                    guide.playlist = raw['location']
            self.config['guide_sources'] = [guide.to_dict() for guide in guides]
        self.save_config()

    def ensure_server_ready(self, server, on_ready, on_failed):
        """Call ``on_ready`` with a usable server entry, starting the built-in server if needed."""
        if not is_builtin_server(server):
            on_ready(server)
            return
        supervisor = self.builtin
        if supervisor is None or not supervisor.available:
            on_failed("The built-in server is not part of this version of TVHplayer.")
            return
        if getattr(supervisor, 'disabled', False):
            on_failed('The built-in server is disabled because virtualization is unavailable. '
                      'Choose another server, or use Check Again for the built-in server in TV Sources.')
            return
        current = find_builtin_server(self.servers)
        if builtin_requests_ready(current, supervisor.is_running()):
            on_ready(current)
            return

        def disconnect():
            for signal, slot in ((supervisor.ready, ready), (supervisor.failed, failed),
                                 (supervisor.status_changed, status_changed)):
                try:
                    signal.disconnect(slot)
                except TypeError:
                    pass

        def ready(_http_port, _htsp_port):
            disconnect()
            on_ready(find_builtin_server(self.servers))

        def failed(message):
            disconnect()
            on_failed(message)

        def status_changed(status):
            if status == 'stopped':
                failed('Built-in server startup was cancelled.')

        supervisor.ready.connect(ready)
        supervisor.failed.connect(failed)
        supervisor.status_changed.connect(status_changed)
        self.statusbar.showMessage("Starting built-in server...")
        supervisor.start()

    def _same_server(self, first, second):
        if not first or not second:
            return False
        return server_key(first) == server_key(second)

    def is_current_server(self, server):
        return self._same_server(self.current_server(), server)

    def playlist_imported(self, server):
        if self.is_current_server(server):
            self.close_backend()
            self.fetch_channels()

    def playlist_channels_changed(self, server, added=False):
        """A running import showed or hid channels on ``server``.

        Channels it ``added`` are shown at once; the check's changes after
        that wait their turn so a big list is not reloaded over and over.
        """
        if not self.is_current_server(server):
            return
        if added:
            self._channel_reload_timer.stop()
            self._reload_changed_channels()
            return
        if self._channel_reload_timer.isActive():
            return
        spacing = max(CHANNEL_RELOAD_SECONDS, len(self._channels) / CHANNELS_PER_RELOAD_SECOND)
        wait = self._last_channel_reload + spacing - time.monotonic()
        self._channel_reload_timer.start(max(0, int(wait * 1000)))

    def _reload_changed_channels(self):
        self._last_channel_reload = time.monotonic()
        self.close_backend()
        self.fetch_channels(keep_place=True)

    def show_server(self, server):
        index = find_server(self.servers, server)
        if index is not None:
            self.server_combo.setCurrentIndex(index)

    def open_log_folder(self):
        folder = log_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self.statusbar.showMessage(f"Logs are in {folder}")

    def show_builtin_log(self, *, dialog_parent=None):
        supervisor = getattr(self, 'builtin', None)
        dialog = BuiltinLogDialog(supervisor, dialog_parent if dialog_parent is not None else self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.exec()
        dialog.deleteLater()

    def show_server_log(self, server, *, dialog_parent=None):
        dialog = ServerLogDialog(server, dialog_parent if dialog_parent is not None else self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.exec()
        dialog.deleteLater()

    def show_channel_context_menu(self, position):
        """Show context menu for channel list items"""
        menu = QMenu()
        menu.setAccessibleName("Channel actions")
        
        # Get the item at the position. Keyboard callers pass None and use the selection.
        if position is None:
            row = self.channel_list.currentRow()
            position = self._channel_menu_position()
        else:
            row = self.channel_list.rowAt(position.y())
        if row >= 0:
            channel_data = self.channel_from_row(row)
            if channel_data is None:
                return
            
            # Add menu actions
            play_action = menu.addAction(with_keys("Play", "Enter"))
            play_action.triggered.connect(lambda: self.play_channel_by_data(channel_data))
            if self._supports(Capability.SERVER_RECORDING):
                record_action = menu.addAction(with_keys("Record", "Ctrl+R"))
                record_action.triggered.connect(lambda: self.start_recording())
            if self._supports(Capability.LOCAL_RECORDING) and not is_builtin_server(self.current_server()):
                local_record_action = menu.addAction(with_keys("Record Locally", "Ctrl+Shift+R"))
                local_record_action.triggered.connect(
                    lambda: self.start_local_recording(channel_data))
            
            # Add EPG action
            direct = self.direct.source is not None and self._catalog is not None
            if direct:
                favorite = self.direct.is_favorite(channel_data)
                favorite_action = menu.addAction("Remove From &Favorites" if favorite else "Add to &Favorites")
                favorite_action.triggered.connect(lambda: self.direct.toggle_favorite(channel_data))
                menu.addAction("Re&name…").triggered.connect(lambda: self._ask_channel_name(channel_data))
                menu.addAction("Change N&umber…").triggered.connect(lambda: self._ask_channel_number(channel_data))
                if any(self.direct.own(channel_data)):
                    menu.addAction("Use the &Provider's Name and Number").triggered.connect(
                        lambda: self.direct.use_providers(channel_data))
            if self._supports(Capability.GUIDE):
                if not direct:
                    epg_action = menu.addAction("Show EPG")
                    epg_action.triggered.connect(lambda: self.show_channel_epg(channel_data))
                else:
                    station_action = menu.addAction("Choose &Guide…")
                    station_action.triggered.connect(lambda: self.direct.choose_guide(channel_data))
                guide_action = menu.addAction(with_keys("Show in TV Guide", "Ctrl+G"))
                guide_action.triggered.connect(lambda: self.show_guide(channel_data))
            if channel_data.uuid and is_local_server(self.current_server()):
                choose_guide_action = menu.addAction("Choose &Guide…")
                choose_guide_action.setEnabled(self._server_requests_ready())
                choose_guide_action.triggered.connect(lambda: self.choose_guide(channel_data))
            if str(channel_data.uuid or '') in self._failed_channels:
                retest_action = menu.addAction("&Test Stream Again")
                retest_action.setToolTip("Ask the server to test this channel's stream now.")
                retest_action.setEnabled(self._server_requests_ready())
                retest_action.triggered.connect(lambda: self.retest_channel(channel_data))

            if self._supports(Capability.ADMINISTRATION):
                menu.addSeparator()
                self._add_channel_edit_actions(menu, channel_data)

            # Show the menu at the cursor position
            menu.exec(self.channel_list.viewport().mapToGlobal(position))

    def retest_channel(self, channel):
        """Have the server test a channel that failed its stream test again."""
        entry = self._failed_channels.get(str(channel.uuid or ''))
        server = self.current_server()
        if entry is None or not server or not self._server_requests_ready():
            return
        location, key = entry
        source = next((
            item for item in self.playlist_sources()
            if item.server == server_key(server) and item.location == location
        ), None)
        if source is None or key not in source.muxes:
            self.statusbar.showMessage(f"{channel.name} is no longer in an imported playlist.")
            return
        if not self.claim_playlist(source):
            self.statusbar.showMessage(f"{source.name} is being updated. Try again when it is done.")
            return
        job = RetestJob(server, source, key, self.hides_dead_channels(), str(channel.uuid), self)

        def finished(status, error, data, job=job):
            self.release_playlist(job.source)
            job.deleteLater()
            if error:
                self.statusbar.showMessage(f"Could not test {channel.name}: {error}")
                return
            self.store_playlist_source(data)
            self._mark_failed_channels()
            self.statusbar.showMessage({
                'working': f"{channel.name} works now.",
                'failed': f"{channel.name} still does not work.",
                'untested': f"The server could not test {channel.name}.",
                'checking': f"The server is still testing {channel.name}. Try again in a minute.",
            }.get(status, ''))
            if status == 'failed' and self.hides_dead_channels() and self._same_server(server, self.current_server()):
                self.fetch_channels(keep_place=True)

        job.done.connect(finished)
        self.statusbar.showMessage(f"Testing {channel.name}…")
        job.start()

    def _add_channel_edit_actions(self, menu, channel):
        """Favourites, name, number, and hiding: saved on the server for every client."""
        server = self.current_server()
        usable = bool(server) and self._server_requests_ready()
        favourite = is_favourite(channel, self._channel_tags)
        actions = (
            ("Remove from &Favourites" if favourite else "Add to &Favourites",
             lambda: self._edit_channel(
                 channel,
                 lambda editor: editor.set_favourite(channel, not favourite),
                 f"{channel.name} is {'no longer a favourite' if favourite else 'a favourite'}.",
             )),
            ("Re&name…", lambda: self._ask_channel_name(channel)),
            ("Change N&umber…", lambda: self._ask_channel_number(channel)),
            ("&Show Channel" if not channel.enabled else "&Hide Channel",
             lambda: self._edit_channel(
                 channel,
                 lambda editor: editor.set_enabled(channel, not channel.enabled),
                 f"{channel.name} is {'shown again' if not channel.enabled else 'hidden'}. "
                 + ("" if not channel.enabled else "To see it, show hidden channels under Settings > Channels."),
             )),
        )
        for label, slot in actions:
            action = menu.addAction(label)
            action.setEnabled(usable)
            action.triggered.connect(slot)

    def _ask_channel_name(self, channel):
        name, ok = QInputDialog.getText(self, "Rename Channel", f"New name for {channel.name}:", text=channel.name)
        name = name.strip()
        if ok and name and name != channel.name:
            if self._direct_source():
                self.direct.rename(channel, name)
                return
            self._edit_channel(channel, lambda editor: editor.rename(channel, name), f"{channel.name} is now {name}.")

    def _ask_channel_number(self, channel):
        current = number_text(channel)
        text, ok = QInputDialog.getText(
            self, "Change Channel Number", f"Number for {channel.name}, such as 12 or 12.1:", text=current,
        )
        if not ok or text.strip() == current:
            return
        try:
            number = check_number(text)
        except ValueError as exc:
            QMessageBox.warning(self, "Change Channel Number", f"{exc}.")
            return
        if self._direct_source():
            self.direct.renumber(channel, number)
            return
        self._edit_channel(
            channel, lambda editor: editor.set_number(channel, number), f"{channel.name} is now number {number}.",
        )

    def _edit_channel(self, channel, change, success):
        server = self.current_server()
        if not server or not self._server_requests_ready():
            return
        job = ChannelEditJob(server, change, self)
        self._channel_edits = [*getattr(self, '_channel_edits', []), job]

        def finished(error, job=job):
            self._channel_edits = [other for other in self._channel_edits if other is not job]
            if error:
                QMessageBox.warning(self, "Change Channel", f"Could not change {channel.name}: {error}")
                return
            self.statusbar.showMessage(success)
            if self._same_server(server, self.current_server()):
                self.fetch_channels(keep_place=True)

        job.done.connect(finished)
        self.statusbar.showMessage(f"Changing {channel.name}…")
        job.start()

    def show_guide(self, channel=None):
        """Open the TV guide at ``channel``, or at the highlighted channel."""
        if not self._supports(Capability.GUIDE):
            self.statusbar.showMessage("The guide is not available for this source.")
            return
        if isinstance(channel, dict):
            channel = Channel.from_raw(channel)
        if channel is None:
            channel = self.selected_channel()
        if self._direct_source():
            self.direct.show_guide(channel)
            return
        self._guide_pane()
        self.show_view(VIEW_GUIDE)
        self._guide.show_channel(channel)

    def _guide_channels_changed(self):
        guide = getattr(self, '_guide', None)
        if guide is not None:
            guide.channels_changed()

    def show_channel_epg(self, channel):
        """Fetch and show EPG data for the selected channel"""
        if not self._supports(Capability.GUIDE):
            self.statusbar.showMessage("The guide is not available for this source.")
            return
        if self._direct_source():
            self.direct.show_guide(channel)
            return
        try:
            if isinstance(channel, dict):
                channel = Channel.from_raw(channel)
            elif isinstance(channel, str):
                selected = self.selected_channel()
                channel = selected if selected and selected.name == channel else None
            if not channel:
                self.statusbar.showMessage("Channel not found")
                return
            print(f"Debug: Fetching EPG for channel: {channel.name}")
            self.statusbar.showMessage(f"Reading the guide for {channel.name}…")

            def answered(events, error):
                if error is not None:
                    print(f"Debug: Error fetching EPG: {error}")
                    self.statusbar.showMessage(f"Error fetching EPG: {error}")
                    return
                if not events:
                    self.statusbar.showMessage("No EPG data available")
                    return
                try:
                    self.statusbar.clearMessage()
                    dialog = EPGDialog(channel, events, self.get_backend(), self)
                    dialog.show()
                except Exception as e:
                    print(f"Debug: Error showing EPG: {e}")
                    self.statusbar.showMessage(f"Error fetching EPG: {e}")

            server = self.current_server()
            self.call_server(lambda backend: self.server_guide.fill(server, backend).get_epg(channel, limit=24), answered)
        except Exception as e:
            print(f"Debug: Error fetching EPG: {str(e)}")
            self.statusbar.showMessage(f"Error fetching EPG: {str(e)}")

    def play_adjacent_channel(self, step):
        """Play the channel ``step`` rows from the playing one in the list, wrapping at the ends.

        With nothing playing from this list, count from the selected row.
        """
        if self.channel_list.rowCount() == 0:
            self.statusbar.showMessage("No channels to switch to")
            return
        if self._adjacent is not None and not self._adjacent[1][0].is_set():
            # Pressed again while the row is looked for.
            channel, request, steps = self._adjacent
            self._adjacent = channel, request, steps + step
            return
        if self._pending_play_row and not self._pending_play_row[0].is_set():
            # The channel stepped to last is still being read.
            self._play_beside(self._pending_play_row[1], step)
            return
        row = -1
        playing = self._playing_channel()
        if playing is not None and self._playing_listed_here():
            row = self.channel_model.find_row(lambda listed: self._channels_match(listed, playing))
            if row < 0 and self._catalog and self._catalog.owns(playing):
                # Its row may be in a part of the list that is not loaded.
                self._jump = None
                self._adjacent = playing, self.channel_model.locate(playing.uuid), step
                return
        self._play_beside(row, step)

    def _play_beside(self, row, step):
        """Play the channel ``step`` rows from ``row``, or from the selected row when that is -1."""
        count = self.channel_list.rowCount()
        if count == 0:
            return
        if row < 0:
            row = self.channel_list.currentRow()
        if row < 0:
            row = 0 if step > 0 else count - 1
        else:
            row = (row + step) % count
        self._play_row(row)

    def _play_row(self, row):
        self._jump = self._adjacent = None
        channel = self.channel_from_row(row)
        pages = self.channel_model.pages
        if channel is None and pages and 0 <= row < self.channel_model.rowCount():
            self._play_generation += 1
            self._pending_play_row = (pages.cancel, row)
            return
        self.play_channel_by_data(channel)

    def _catalog_page_loaded(self):
        self._visible_logo_timer.start()
        self.direct.rows_changed()
        self._finish_jump()
        if self._pending_play_row:
            token, row = self._pending_play_row
            if token.is_set():
                self._pending_play_row = None
            else:
                channel = self.channel_from_row(row)
                if channel:
                    self.play_channel_by_data(channel)

    def play_channel_from_table(self, index):
        """Play the channel of a double-clicked row."""
        self._play_row(index.row())

    def play_channel_by_data(self, channel_data):
        """Play channel using channel data"""
        self._pending_play_row = None
        self._jump = self._adjacent = None
        try:
            if channel_data is None:
                self.statusbar.showMessage("Please select a channel to play")
                return
            if not self._server_requests_ready():
                self.statusbar.showMessage("Built-in server is not running yet")
                return
            if isinstance(channel_data, Channel):
                channel = channel_data
            else:
                channel = Channel.from_raw(channel_data)
            if self._direct_source() and not self._session:
                self.statusbar.showMessage("Waiting for the playlist to open.")
                return
            if self._catalog and not self._catalog.owns(channel):
                self.statusbar.showMessage("This channel is no longer in the playlist.")
                return
            if self.cast_manager.is_connected and not self._supports(Capability.CAST):
                self.statusbar.showMessage("Disconnect the Chromecast to play channels from this source.")
                return
            source = self._direct_source()
            if source and source.max_streams and self.direct.recordings.recording_count(source.state_id) >= source.max_streams:
                self.statusbar.showMessage(f'{busy_message(source.max_streams)} A recording is using it.')
                return
            self._play_generation += 1
            self._playback_channel = channel
            self._playback_server = self._channels_server
            self._remember_channel(channel)
            server = self.current_server()
            casting = self.cast_manager.is_connected
            profiles = self.config.get('cast_profiles' if casting else 'stream_profiles', {})
            profile = profiles.get(server_key(server), AUTO_PROFILE if casting else '') if server else ''
            if casting:
                self._stream = None
                self._show_playback_wait(watch=False)
                self._mark_playing_channel(scroll=True)
                self.player.stop()
                session = self._session
                if session is not None:
                    started = self.cast_manager.play_stream(lambda: session.resolve(channel), channel.name)
                else:
                    started = self.cast_manager.play_channel(server, channel, profile)
                if not started:
                    return
                self.statusbar.showMessage(
                    f"Starting {channel.name} on {self.cast_manager.connected_name}"
                )
                return
            if is_builtin_server(server) and channel.htsp_id is not None:
                # The owned server's HTTP endpoint and Basic login are
                # configured by readiness. Do not wait for an HTSP ticket
                # while its metadata is still arriving.
                base = http_base_url(server['url']).rstrip('/')
                stream_url = append_profile(insert_basic_auth(
                    f'{base}/stream/channelid/{int(channel.htsp_id)}',
                    server.get('username') or '', server.get('password') or '',
                ), profile or None)
                self._play_stream(channel, stream_url)
                return
            # Any other source gives the stream address, for a server with a
            # ticket for its login, when asked. The window shows the channel
            # starting and stays usable while it answers.
            self._stream = None
            self._show_playback_wait()
            self._mark_playing_channel(scroll=True)
            self.player.stop()
            self.statusbar.showMessage(f"Starting: {channel.name}")

            self._resolve_stream(channel, profile)
        except Exception as e:
            self._playback_start_failed(e)

    def _resolve_stream(self, channel, profile):
        """Ask the selected source for the stream address on a worker, then play it."""
        generation = self._resolving = self._play_generation
        session = self._session or ServerSession(backend=self.get_backend())
        job = ServerCall(session, lambda source: source.resolve(channel, profile), self)
        self._server_calls.add(job)

        def address_ready(stream, error):
            self._server_calls.discard(job)
            job.deleteLater()
            if self._closing or generation != self._play_generation or self._playback_channel is not channel:
                # Another channel was chosen, or playback stopped, meanwhile.
                return
            try:
                if session.closed and self._catalog and self._catalog.owns(channel):
                    # The same source was reloaded meanwhile. Ask its new list.
                    self._resolve_stream(channel, profile)
                    return
                self._resolving = None
                if error is not None:
                    self._playback_start_failed(error)
                    return
                # The row was scrolled to already; the user may have scrolled since.
                self._play_stream(channel, stream.url, scroll=False, headers=stream.headers)
            except Exception as e:
                self._playback_start_failed(e)

        job.done.connect(address_ready)
        job.start()

    def _play_stream(self, channel, stream_url, scroll=True, headers=None):
        """Hand the channel's stream address to the player."""
        self._watch_stream_log()
        self._stream = {'path': stream_path(stream_url), 'name': channel.name, 'started': False,
                        'scrambled': '', 'dns': [], 'failed_at': None}
        self._show_playback_wait()
        self._mark_playing_channel(scroll=scroll)
        self.player.set_languages(*self._languages_for(self._watched_languages()))
        if headers:
            self.player.play(stream_url, headers=headers)
        else:
            self.player.play(stream_url)
        self.statusbar.showMessage(f"Starting: {channel.name}")

    def _playback_start_failed(self, error):
        print(f"Debug: Error in play_channel: {error}")
        if self._awaiting_playback:
            self._awaiting_playback = False
            self._playback_active = False
            self._set_playback_spinner(False)
            self._protect_video_surface(False)
            self._stop_start_watch()
            self._sync_play_button()
        self._playback_channel = None
        self._mark_playing_channel()
        # Over the player as well, where it is seen in fullscreen.
        self._show_playback_problem(f"Playback error: {error}")

    def show_server_status(self, server, *, dialog_parent=None):
        """Show the connections, signal and version of ``server``, over a connection of its own."""
        dialog = ServerStatusDialog(create_backend(server), dialog_parent if dialog_parent is not None else self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.exec()


class EPGDialog(QDialog):
    def __init__(self, channel, epg_data, backend, parent=None):
        super().__init__(parent)
        self.channel = channel
        self.backend = backend
        self.channel_name = channel.name
        self.setWindowTitle(f"EPG Guide - {self.channel_name}")
        self.setModal(False)
        self.resize(800, 500)
        self.setup_ui(epg_data)
        
    def setup_ui(self, epg_data):
        layout = QVBoxLayout(self)
        self.setAccessibleName(f"Program guide for {self.channel_name}")
        self.setAccessibleDescription("Programs and a button to schedule each one.")
        
        # Create list widget for EPG entries
        self.epg_list = QListWidget()
        describe(
            self.epg_list,
            f"Programs on {self.channel_name}",
            "Each row is a program. Use the Record button to schedule it.",
        )
        layout.addWidget(self.epg_list)
        
        # Add EPG entries to list with record buttons
        for entry in epg_data:
            item_widget = QWidget()
            item_layout = QHBoxLayout(item_widget)
            item_layout.setContentsMargins(5, 2, 5, 2)
            start_time = datetime.fromtimestamp(entry.start).strftime('%H:%M')
            stop_time = datetime.fromtimestamp(entry.stop).strftime('%H:%M')
            title = entry.title or 'No title'
            description = entry.description or 'No description'
            summary = f"{start_time} - {stop_time}: {title}"
            info_label = QLabel(summary)
            info_label.setToolTip(description)
            info_label.setAccessibleDescription(description)
            item_layout.addWidget(info_label, stretch=1)
            # The same dark pill with a red dot as Record in the player bar.
            record_btn = QPushButton(" Record")
            record_btn.setIcon(svg_icon(DOT_SVG, RECORD_RED, 12))
            record_btn.setIconSize(QSize(12, 12))
            record_btn.setFixedHeight(32)
            record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            record_btn.setStyleSheet(button_stylesheet(
                f"background: {PILL_DARK}; color: #ededed; font-weight: 500; border: none;"
                " border-radius: 16px; padding: 0 12px; }"
                f" QPushButton:hover {{ background: {PILL_DARK_HOVER};",
                radius=16,
            ))
            record_btn.setToolTip("Schedule Recording")
            describe(record_btn, f"Schedule recording for {title}", description)
            record_btn.clicked.connect(lambda checked, e=entry: self.schedule_recording(e))
            item_layout.addWidget(record_btn)
            list_item = QListWidgetItem(self.epg_list)
            list_item.setSizeHint(item_widget.sizeHint())
            set_item_access(list_item, summary, description)
            self.epg_list.addItem(list_item)
            self.epg_list.setItemWidget(list_item, item_widget)

        # Close button
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        close_btn.setAutoDefault(True)
        layout.addWidget(close_btn)
        
    def schedule_recording(self, entry):
        """Schedule a recording for the selected EPG entry, without holding up the window."""
        parent = self.parent()
        if parent is not None and hasattr(parent, 'server_recordings_ready') and not parent.server_recordings_ready():
            return
        title = entry.title or 'Unknown'
        print(f"Debug: Scheduling recording for: {entry.title}")

        def request(backend):
            return backend.create_dvr_entry(
                self.channel,
                entry.start,
                entry.stop,
                title=entry.title or 'Scheduled Recording',
                description=entry.description or '',
                comment='Scheduled via TVHplayer',
                event_id=None if is_filled(entry) else entry.event_id,
            )

        def answered(_result, error):
            if error is not None:
                print(f"Debug: Error scheduling recording: {error}")
                QMessageBox.critical(self, "Error", f"Failed to schedule recording: {error}")
                return
            QMessageBox.information(self, "Success", f"Recording scheduled successfully for {title}")
            if parent is not None and hasattr(parent, '_refresh_tasks'):
                parent._refresh_tasks()

        if parent is not None and hasattr(parent, 'call_server'):
            try:
                parent.call_server(request, answered)
            except Exception as e:
                answered(None, e)
            return
        try:
            result = request(self.backend)
        except Exception as e:
            answered(None, e)
        else:
            answered(result, None)


class NoDialogButtonIconsStyle(ThemeStyle):
    """The desktop style, without icons on dialog buttons (OK, Cancel, Yes, No...)."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons:
            return 0
        return super().styleHint(hint, option, widget, returnData)


def main():
    """Main entry point for the application"""
    # Frozen builds must dispatch spawned guide workers before starting Qt
    # or acquiring the single-instance lock.
    import multiprocessing
    multiprocessing.freeze_support()
    configure_logging()
    background_launch = '--background' in sys.argv[1:]
    try:
        try:
            settings = ConfigStore().data
            # Old login registrations must become harmless once disabled.
            if background_launch and not settings.get('start_at_login'):
                return
            theme = settings['ui_theme']
            scheme = settings['color_scheme']
            accent = settings['accent_color']
            window_color = settings['window_color']
        except Exception as e:
            print(f"Debug: Could not read the theme settings: {e}")
            if background_launch:
                return
            theme = DEFAULT_THEME
            scheme = accent = window_color = None
        # A Windows or macOS build carries its own libmpv.
        frozen_libs.prepare()
        LAUNCH_ENVIRON.update(os.environ)
        cursor_debug.prepare()
        app = QApplication(sys.argv)
        print(f"Debug: Qt platform: {app.platformName()}")
        cursor_debug.install(app)
        spinner_debug.install()
        app.setApplicationName("TVHplayer")
        app.setApplicationDisplayName("TVHplayer")
        app.setDesktopFileName("io.github.mfat.tvhplayer")
        app.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings, True)
        try:
            from .app_instance import AppInstance
            from .core.config import default_config_dir
        except ImportError:
            from app_instance import AppInstance
            from core.config import default_config_dir
        instance = AppInstance(default_config_dir(), app)
        try:
            if not instance.acquire(activate=not background_launch):
                return
        except (OSError, RuntimeError) as error:
            QMessageBox.warning(None, 'TVHplayer', str(error))
            return
        app._tvhplayer_instance = instance
        app.aboutToQuit.connect(instance.close)
        app.setQuitOnLastWindowClosed(False)
        problem = mpv_missing()
        if problem:
            print(f"Error: libmpv is required: {problem}")
            sys.exit(1)
        print("Debug: Playback engine: mpv")
        # Before any widget exists: a style change goes to every widget alive.
        # The TVHplayer theme runs on Fusion, the same base on Linux, macOS and
        # Windows; another theme is that Qt style. High contrast keeps the system look.
        if prefers_high_contrast():
            theme = None
        elif style_key(theme) is None:
            print(f"Debug: Theme {theme!r} is not available here; using {DEFAULT_THEME}")
            theme = DEFAULT_THEME
        if theme is not None:
            set_color_scheme(app, scheme)
            set_accent(app, accent)
            set_window_color(app, window_color)
            apply_theme(app, theme, NoDialogButtonIconsStyle)
        print(f"Debug: Theme: {theme or 'system (high contrast)'}")
        player = None
        activation_requested = False

        def activate():
            nonlocal activation_requested
            activation_requested = True
            if player is not None:
                player.background.show_window()

        instance.show_requested.connect(activate)

        def start_player(hidden, portal=None):
            nonlocal player
            try:
                player = TVHeadendClient(start_hidden=hidden and not activation_requested)
                app.commitDataRequest.connect(player.background.end_session)
                if portal is not None:
                    portal.setParent(player.background)
                    player.background.portal = portal
                    player.background.granted = hidden
                    portal.finished.connect(player.background._permission)
                if hidden and not activation_requested:
                    player.background.start_hidden()
                else:
                    player.show()
            except Exception:
                print(f"Error starting TVHplayer: {traceback.format_exc()}")
                app.exit(1)

        if background_launch and installed_by_flatpak():
            try:
                from .background_portal import BackgroundPortal
                from .core.autostart import launch_command
            except ImportError:
                from background_portal import BackgroundPortal
                from core.autostart import launch_command
            portal = BackgroundPortal(app)

            def checked(granted, reason):
                portal.finished.disconnect(checked)
                if portal.succeeded:
                    store = ConfigStore()
                    store.data['start_at_login'] = bool(portal.autostart)
                    if not granted:
                        store.data['keep_builtin_running'] = False
                    try:
                        store.save()
                    except OSError as error:
                        print(f"Error saving login startup permission: {error}")
                        app.exit(1)
                        return
                if portal.succeeded and not portal.autostart and not activation_requested:
                    print('Debug: Login startup is no longer permitted by the desktop.')
                    app.quit()
                elif granted:
                    start_player(True, portal)
                elif (portal.succeeded and portal.autostart) or activation_requested:
                    # Autostart and background grants are independent. If the
                    # desktop allows only login startup, open a visible window.
                    start_player(False, portal)
                else:
                    print(f"Debug: Background login launch was not allowed: {reason}")
                    app.quit()

            portal.finished.connect(checked)
            # Start after exec(), so even an immediate connection failure can quit.
            QTimer.singleShot(0, lambda: portal.request(autostart=True, commandline=launch_command()))
        else:
            QTimer.singleShot(0, lambda: start_player(background_launch))
        exit_code = app.exec()
        if player is not None and getattr(player, '_closing', False):
            print('Debug: Shutdown: Qt event loop exited')
        sys.exit(exit_code)
    except Exception as e:
        print(f"Error starting application: {str(e)}")
        print(f"Traceback: {traceback.format_exc()}")
        sys.exit(1)

if __name__ == '__main__':
    main()
