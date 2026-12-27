"""The Settings window: playback at startup, where recordings go, and imported channels that do not work.

Layout: a sidebar of pages (General, Appearance, Playback, Channels, Recordings, Conversion, Updates). Every setting is a
row with its name and description on the left and the control on the right. The settings logic and
the widget attribute names are unchanged from the tabbed version.
"""

from __future__ import annotations

import os


from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import describe, explain
    from .core import features
    from .core.channel_info import DENSITIES
    from .core.recorder import RECORDING_FORMATS, parse_ffmpeg_options
    from .core.config import (
        SCHEME_CHOICES, SCHEME_DARK, SCHEME_LIGHT, SCHEME_SYSTEM, START_CHANNEL, START_FAVORITE, START_LAST, START_NOTHING,
        THEME_ORGANIC, THEME_TVHPLAYER, TIMESHIFT_MAX_GB,
    )
    from .core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from .core.player import BITRATE_MAX, BITRATE_MIN, STREAM_BITRATES, buffering_choices, hardware_decoding_choices
    from .core.playlist_source import UPDATE_LABELS
    from .core.suggestions import FAVORITES, GROUP, RECENTS
    from .core.online_services import SPORTSCORE, TVMAZE
    from .core.teams import MOST_FAVORITES, find_known
    from .two_line_list import dot_icon
    from .ui_theme import accent_choices, accent_swatch, style_names, window_color_choices, window_swatch
    from .settings_widgets import Chip, ChipRow, FindField, SettingRow, SettingsGroup, SettingsNav, SettingsPage, ToggleSwitch
    from .start_backgrounds import BackdropChooser
except ImportError:
    from a11y import describe, explain
    from core import features
    from core.channel_info import DENSITIES
    from core.recorder import RECORDING_FORMATS, parse_ffmpeg_options
    from core.config import (
        SCHEME_CHOICES, SCHEME_DARK, SCHEME_LIGHT, SCHEME_SYSTEM, START_CHANNEL, START_FAVORITE, START_LAST, START_NOTHING,
        THEME_ORGANIC, THEME_TVHPLAYER, TIMESHIFT_MAX_GB,
    )
    from core.languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_choices
    from core.player import BITRATE_MAX, BITRATE_MIN, STREAM_BITRATES, buffering_choices, hardware_decoding_choices
    from core.playlist_source import UPDATE_LABELS
    from core.suggestions import FAVORITES, GROUP, RECENTS
    from core.online_services import SPORTSCORE, TVMAZE
    from core.teams import MOST_FAVORITES, find_known
    from two_line_list import dot_icon
    from ui_theme import accent_choices, accent_swatch, style_names, window_color_choices, window_swatch
    from settings_widgets import Chip, ChipRow, FindField, SettingRow, SettingsGroup, SettingsNav, SettingsPage, ToggleSwitch
    from start_backgrounds import BackdropChooser

THEME_SHORT = ("TVHplayer is the app's own look, and Organic its rounder, warmer one, as in Jottr. "
               "The others are the styles Qt offers on this computer.")
SCHEME_SHORT = 'Follow system theme, or set Light/Dark theme manually'
ACCENT_SHORT = 'Color of selections, focus and the main buttons'
WINDOW_COLOR_SHORT = 'Background of windows and panels in the TVHplayer and Organic styles'
SCHEME_NAMES = {SCHEME_SYSTEM: 'Follow System', SCHEME_LIGHT: 'Light', SCHEME_DARK: 'Dark'}
HIDE_HELP = (
    'After an import or refresh, the server tests each channel in the background. '
    'When on, channels that fail are hidden and come back once a later test finds them working. '
    'When off, they stay in the list.'
)
MARK_HELP = (
    "Channels that failed the server's last test are faded in the channel list and say Not working. "
    'Right-click one to test it again.'
)
CONTINUE_HELP = 'Movies and episodes you have not finished.'
SUGGEST_HELP = 'Shows that are on now or start within 30 minutes.'
BACKDROP_HELP = 'Random shows a different one each time TVHplayer starts.'
BACKDROP_MOVES_HELP = 'It stays still where your system has animations turned off.'
TEAMS_HELP = 'Today’s matches are suggested from all your channels.'
ONLINE_HELP = 'Finds more about shows and matches with the services below.'
SERVICE_ROWS = (
    (TVMAZE, 'TV&maze', 'Finds a picture and a description when the program guide has none, by the name of the show.'),
    (SPORTSCORE, 'S&portScore', 'Finds who plays when the program guide names only the league. Your teams are not sent.'),
)
ONLINE_GUIDES_HELP = 'Free TV guides from the internet, for channels whose provider has none.'
# More groups than these are found by typing: a playlist can have hundreds.
GROUP_CHIPS = 8
FAST_START_HELP = (
    'Shows the picture sooner. Turn it off if a channel has no sound. '
    'Sets mpv --demuxer-lavf-analyzeduration=0.5. Applies the next time a channel starts.'
)
BUFFERING_HELP = 'A longer wait before a channel starts means fewer interruptions on a slow connection. Used from the next channel you start.'
BITRATE_HELP = 'Lower quality needs less data. Works for channels that come in several qualities, from the next channel you start.'
BITRATE_NAMES = {BITRATE_MAX: 'Highest', BITRATE_MIN: 'Lowest'}
PLAYLIST_UPDATES_HELP = 'Adds new channels and removes old ones. A playlist can have its own choice in TV Sources.'
LANGUAGE_HELP = 'Used when a channel has it, from the next channel you start.'
HARDWARE_DECODING_HELP = (
    'Software uses the CPU. Automatic and copy-back use the GPU when available; '
    'copy-back is more compatible with this window. Default is Software on Windows, '
    'Hardware — automatic elsewhere. Applies the next time a stream starts.'
)
TIMESHIFT_HELP = (
    'Sets mpv --cache-on-disk, so you can pause and go back much further. '
    'Without it, mpv keeps about a minute of HD in memory. Applies the next time a channel starts.'
)
TIMESHIFT_SIZE_HELP = (
    'Disk writes stop near this limit, then buffering continues in memory. '
    'The disk buffer is released when the channel closes. 1 GB holds about 15 minutes of HD.'
)
LIVE_RESIZE_HELP = (
    'Show new video size in real time when resizing the sidebar. '
    'Turn this off if resizing is slow.'
)
FOLDER_HELP = 'Recording to this computer saves here without asking for a file name.'
BUILTIN_FOLDER_HELP = ' The built-in server saves its recordings here too.'
OPTIONS_HELP = (
    'Added after the format\'s own ffmpeg output options, so they override them, '
    'for example -c:a aac -b:a 128k. Leave empty for the defaults.'
)
CONVERT_HELP = (
    'Makes an MP4 next to each new recording with a constant frame rate and a keyframe every second, '
    'so video editors seek through it smoothly. The frame rate is taken from the recording; '
    'the options choose the encoder and quality. Any recording can also be converted by '
    'right-clicking it in Recordings.'
)
CONVERT_INTRO = (
    'Makes an MP4 next to each new recording with a constant frame rate and a keyframe every second, '
    'so video editors seek through it smoothly. Any recording can also be converted by right-clicking it in Recordings.'
)
AWAKE_HELP = (
    'The computer never sleeps while it is recording. With this on, it also stays awake while a '
    'recording is scheduled on the built-in server or another server on this computer, so the '
    'recording is not missed. TVHplayer has to be running for the built-in server to record.'
)
PADDING_HELP = (
    'A recording planned from the TV guide starts this many minutes before the programme and '
    'ends this long after it, in case the broadcast runs early or late.'
)
SPACE_HELP = 'TVHplayer warns when the recordings folder has less space than this. 0 turns the warning off.'
PICON_HELP = (
    'Picons are channel logos collected by the picons project. TVHplayer shows one for each channel '
    'the server has no logo for, matched by the channel name. The pack is about 25 MB.'
)
LOGOS_HELP = "Each channel's logo is shown next to its name in the channel list and the guide."
CHECK_HELP = 'Test every imported channel now and hide the ones that do not work.'
DELETE_HELP = 'Only after a successful conversion. Recordings converted by hand are always kept.'
TITLE_BAR_HELP = 'Takes effect the next time TVHplayer starts.'
UPDATES_HELP = 'Once a day, TVHplayer asks GitHub whether a newer version has been released and tells you if so.'
UPDATES_NOW_HELP = 'Ask GitHub now. A version you skipped is shown again.'
DNS_HELP = (
    'Uses this DNS server first inside the built-in WSLc container, followed '
    'by Windows DNS servers. Windows DNS settings are unchanged. Restart the '
    'app to apply.'
)
DNS_ADDRESS_HELP = 'An IPv4 or IPv6 address, for example 1.1.1.1. Preferred inside this container; Windows DNS follows.'


def movies_and_series():
    return features.MOVIES_AND_SERIES


class SettingsDialog(QDialog):
    """``host`` is the main window: it keeps the setting and runs the checks."""

    PAGES = (
        ('General', 'Startup, background, sleep'),
        ('Appearance', 'Theme, light or dark'),
        ('Playback', 'Startup, languages, timeshift'),
        ('Channels', 'Logos, imported playlists'),
        ('Content', 'Last watched, suggestions'),
        ('Recordings', 'Folder, format, padding'),
        ('Conversion', 'Edit-friendly copies'),
        ('Updates', 'New versions'),
    )
    # In the icons folder: Google's Material Symbols, like those of the player.
    PAGE_ICONS = {
        'General': 'tune.svg', 'Appearance': 'palette.svg', 'Playback': 'play_circle.svg',
        'Content': 'view_movies.svg', 'Channels': 'live_tv.svg',
        'Recordings': 'videocam.svg', 'Conversion': 'movie_edit.svg', 'Updates': 'update.svg', 'Built-in Server': 'dns.svg',
    }

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self._host = host
        self._jobs = []
        self.setWindowTitle('Settings')
        # Not modal: on Wayland GNOME keeps the pointer off the window behind a
        # modal dialog, where it then keeps the resize arrow of the dialog's edge.
        self.setModal(False)
        self.setAccessibleName('Settings')
        self.setMinimumSize(720, 520)
        self.resize(860, 640)
        has_builtin = getattr(host, 'builtin', None) is not None

        pages = [
            self._general_page(host),
            self._appearance_page(host),
            self._playback_page(host),
            self._channels_page(host),
            self._content_page(host),
            self._recordings_page(host, has_builtin),
            self._conversion_page(host),
            self._updates_page(host),
        ]

        self.nav = SettingsNav()
        self.pages = QStackedWidget()
        for (title, subtitle), page in zip(self.PAGES, pages):
            self.nav.add_page(title, subtitle, self._page_icon(title))
            self.pages.addWidget(page)
        # Appended, so the page indexes above stay the same on Linux and macOS.
        if getattr(getattr(host, 'builtin', None), 'uses_wslc', False):
            self.nav.add_page('Built-in Server', 'Network', self._page_icon('Built-in Server'))
            self.pages.addWidget(self._builtin_network_page(host))
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)

        footer = QFrame()
        footer.setObjectName('dialogFooter')
        footer_row = QHBoxLayout(footer)
        footer_row.setContentsMargins(20, 10, 16, 10)
        close = QPushButton('Close')
        close.setDefault(True)
        close.clicked.connect(self.reject)
        footer_row.addStretch(1)
        footer_row.addWidget(close)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(body, 1)
        layout.addWidget(footer)

        self.fast_start_check.toggled.connect(host.set_starts_channels_fast)
        self.hardware_decoding_combo.currentIndexChanged.connect(
            lambda: host.set_hardware_decoding(self.hardware_decoding_combo.currentData()))
        self.timeshift_check.toggled.connect(self._timeshift_toggled)
        self.timeshift_spin.editingFinished.connect(self._timeshift_size_edited)
        self.live_resize_check.toggled.connect(host.set_uses_live_resize)
        self.folder_btn.clicked.connect(self._choose_folder)
        self.format_combo.currentIndexChanged.connect(self._format_chosen)
        self.options_edit.editingFinished.connect(self._options_edited)
        self.convert_check.toggled.connect(self._convert_toggled)
        self.convert_edit.editingFinished.connect(self._convert_edited)
        self.delete_check.toggled.connect(host.set_deletes_converted_original)
        self.awake_check.toggled.connect(host.set_stays_awake_for_scheduled)
        self.updates_check.toggled.connect(host.set_checks_for_updates)
        self.updates_btn.clicked.connect(host.check_for_updates)
        self.space_spin.editingFinished.connect(self._space_edited)
        self.logos_check.toggled.connect(host.set_shows_channel_logos)
        self.picon_btn.clicked.connect(self._download_picons)
        self.picon_remove_btn.clicked.connect(self._remove_picons)
        self._picon_job = None
        job = getattr(host, 'picon_job', None)
        if job is not None and job.is_download():
            self._follow_picon_job(job)
        self._show_picons()
        self._delete_row.setEnabled(self.convert_check.isChecked())
        self._show_convert_problem(self.convert_edit.text())
        self.hide_check.toggled.connect(self._toggled)
        self.mark_check.toggled.connect(self._mark_toggled)
        self.check_btn.clicked.connect(self._check)
        self._sync()

    # Pages ---------------------------------------------------------------

    def _page_icon(self, title):
        folder = getattr(self._host, 'icons_dir', None)
        return folder / self.PAGE_ICONS[title] if folder is not None else None

    def _playback_page(self, host):
        page = SettingsPage('Playback')
        self._add_startup(page, host.startup)
        channels = page.add(SettingsGroup('Channels'))
        self.fast_start_check = ToggleSwitch('Start channels faster')
        self.fast_start_check.setChecked(host.starts_channels_fast())
        describe(self.fast_start_check, description=FAST_START_HELP)
        channels.add_row(SettingRow('Start channels &faster', FAST_START_HELP, self.fast_start_check))
        self.buffering_combo = QComboBox()
        for choice, label in buffering_choices():
            self.buffering_combo.addItem(label, choice)
        self.buffering_combo.setCurrentIndex(self.buffering_combo.findData(host.buffering()))
        describe(self.buffering_combo, 'Buffering', BUFFERING_HELP)
        self.buffering_combo.currentIndexChanged.connect(lambda: host.set_buffering(self.buffering_combo.currentData()))
        channels.add_row(SettingRow('&Buffering', BUFFERING_HELP, self.buffering_combo))
        self.bitrate_combo = QComboBox()
        for bitrate in STREAM_BITRATES:
            self.bitrate_combo.addItem(BITRATE_NAMES.get(bitrate) or f'Up to {bitrate // 1_000_000} Mb/s', bitrate)
        self.bitrate_combo.setCurrentIndex(self.bitrate_combo.findData(host.stream_bitrate()))
        describe(self.bitrate_combo, 'Streaming quality', BITRATE_HELP)
        self.bitrate_combo.currentIndexChanged.connect(lambda: host.set_stream_bitrate(self.bitrate_combo.currentData()))
        channels.add_row(SettingRow('Streaming &quality', BITRATE_HELP, self.bitrate_combo))
        languages = page.add(SettingsGroup('Languages'))
        self.language_combos = {}
        for key, label, name, extra in (
            ('audio_language', '&Audio language', 'Audio language', []),
            ('subtitle_language', '&Subtitles', 'Subtitles', [('Off', SUBTITLES_OFF)]),
        ):
            combo = QComboBox()
            for text, value in [('Automatic', LANGUAGE_AUTO), *extra]:
                combo.addItem(text, value)
            for code, text in language_choices():
                combo.addItem(text, code)
            combo.setCurrentIndex(max(combo.findData(host.language(key)), 0))
            describe(combo, name, LANGUAGE_HELP)
            combo.currentIndexChanged.connect(
                lambda _index, combo=combo, key=key: host.set_language(key, combo.currentData()))
            languages.add_row(SettingRow(label, LANGUAGE_HELP, combo))
            self.language_combos[key] = combo
        video = page.add(SettingsGroup('Video'))
        self.hardware_decoding_combo = QComboBox()
        choices = list(hardware_decoding_choices())
        current = host.hardware_decoding()
        if current not in {mode for _, mode in choices}:
            choices.append((current, current))
        for label, mode in choices:
            self.hardware_decoding_combo.addItem(label, mode)
        self.hardware_decoding_combo.setCurrentIndex(
            self.hardware_decoding_combo.findData(current))
        describe(self.hardware_decoding_combo, 'Hardware decoding', HARDWARE_DECODING_HELP)
        video.add_row(SettingRow('&Hardware decoding', HARDWARE_DECODING_HELP, self.hardware_decoding_combo))
        timeshift = page.add(SettingsGroup('Timeshift'))
        self.timeshift_check = ToggleSwitch('Keep the timeshift buffer on disk')
        self.timeshift_check.setChecked(host.timeshift_on_disk())
        describe(self.timeshift_check, description=TIMESHIFT_HELP)
        timeshift.add_row(SettingRow('&Keep the timeshift buffer on disk', TIMESHIFT_HELP, self.timeshift_check))
        self.timeshift_spin = QSpinBox()
        self.timeshift_spin.setRange(1, TIMESHIFT_MAX_GB)
        self.timeshift_spin.setSuffix(' GB')
        self.timeshift_spin.setValue(host.timeshift_gb())
        self.timeshift_spin.setMinimumWidth(110)
        describe(self.timeshift_spin, 'Disk space for timeshift', TIMESHIFT_SIZE_HELP)
        self.timeshift_spin.setToolTip(TIMESHIFT_SIZE_HELP)
        self._timeshift_size_row = timeshift.add_row(
            SettingRow('&Disk space for timeshift', TIMESHIFT_SIZE_HELP, self.timeshift_spin))
        self._timeshift_size_row.setEnabled(self.timeshift_check.isChecked())
        panes = page.add(SettingsGroup('Panes'))
        self.live_resize_check = ToggleSwitch('Live resize')
        self.live_resize_check.setChecked(host.uses_live_resize())
        describe(self.live_resize_check, description=LIVE_RESIZE_HELP)
        panes.add_row(SettingRow('&Live resize', LIVE_RESIZE_HELP, self.live_resize_check))
        self.other_player_btn = None
        # Where there is a window with movies and series; Settings is also opened without one.
        if movies_and_series() and getattr(host, 'media_window', None) is not None:
            other = page.add(SettingsGroup('Movies and series'))
            self.other_player_btn = QPushButton('Choose…')
            self.other_player_btn.setAutoDefault(False)
            explain(self.other_player_btn, 'Choose the program that Open in Another Player uses', 'Choose another player')
            self.other_player_row = other.add_row(
                SettingRow('Another &player', host.media_window.player_words(), self.other_player_btn))

            def choose():
                host.media_window.choose_player()
                self.other_player_row.description.setText(host.media_window.player_words())

            self.other_player_btn.clicked.connect(choose)
        page.finish()
        return page

    def _add_startup(self, page, startup):
        group = self._startup_group = page.add(SettingsGroup('Startup'))

        def menu(title, choices, key, help_text=''):
            combo = QComboBox()
            for text, value in choices:
                combo.addItem(text, value)
            combo.setCurrentIndex(max(combo.findData(startup.choice(key)), 0))
            describe(combo, title.replace('&', ''), help_text)
            return combo, group.add_row(SettingRow(title, help_text, combo))

        watched = [('What I watched last', START_LAST)] if movies_and_series() else []
        self.start_play_combo, _row = menu('&Play when TVHplayer starts', [
            ('Nothing', START_NOTHING), ('The last channel', START_CHANNEL), *watched, ('A favorite channel', START_FAVORITE),
        ], 'start_play')
        self.start_favorite_combo = QComboBox()
        # The name of a channel can be long.
        self.start_favorite_combo.setMaximumWidth(280)
        describe(self.start_favorite_combo, 'Favorite channel')
        self._start_favorite_row = group.add_row(SettingRow('Fa&vorite channel', '', self.start_favorite_combo))
        media = [('Movies', 'movies'), ('Series', 'series')] if movies_and_series() else []
        self.start_view_combo, _row = menu('&Open on', [
            ('Automatic', ''), ('The view used last', 'last'), ('Channels', 'channels'), ('Program Guide', 'guide'),
            ('Recordings', 'recordings'), *media], 'start_view')
        self.start_source_combo, self._start_source_row = menu(
            'TV sou&rce', [('The one used last', ''), *startup.sources()], 'start_source')
        self.start_source_combo.setMaximumWidth(280)
        self.start_full_check = ToggleSwitch('Start in full screen')
        self.start_mute_check = ToggleSwitch('Start with the sound off')
        self._start_toggle_rows = []
        for control, title, key in ((self.start_full_check, 'Start in f&ull screen', 'start_fullscreen'),
                                    (self.start_mute_check, 'Start with the sou&nd off', 'start_muted')):
            control.setChecked(startup.choice(key))
            control.toggled.connect(lambda on, key=key: startup.choose(key, on))
            self._start_toggle_rows.append(group.add_row(SettingRow(title, '', control)))
        self._fill_start_favorites()
        self._show_start_rows()

        def play_chosen():
            startup.choose('start_play', self.start_play_combo.currentData())
            self._fill_start_favorites()
            self._start_favorite_chosen()
            self._show_start_rows()

        self.start_play_combo.currentIndexChanged.connect(play_chosen)
        self.start_favorite_combo.currentIndexChanged.connect(self._start_favorite_chosen)
        for combo, key in ((self.start_view_combo, 'start_view'), (self.start_source_combo, 'start_source')):
            combo.currentIndexChanged.connect(lambda _index, combo=combo, key=key: startup.choose(key, combo.currentData()))

    def _sync_start_menus(self):
        """Sources and favorites can be changed in the main window while this one is open."""
        combo, startup = self.start_source_combo, self._host.startup
        sources = [(combo.itemText(0), ''), *startup.sources()]
        if sources != [(combo.itemText(row), combo.itemData(row)) for row in range(combo.count())]:
            combo.blockSignals(True)
            combo.clear()
            for name, key in sources:
                combo.addItem(name, key)
            combo.setCurrentIndex(max(combo.findData(startup.choice('start_source')), 0))
            combo.blockSignals(False)
        self._fill_start_favorites()

    def _fill_start_favorites(self):
        combo, startup = self.start_favorite_combo, self._host.startup
        found = startup.favorites()
        if found == [(combo.itemText(row), combo.itemData(row)) for row in range(combo.count())] and found:
            return
        chosen = startup.choice('start_channel')
        combo.blockSignals(True)
        combo.clear()
        for words, channel in found:
            combo.addItem(words, channel)
        combo.setCurrentIndex(next((row for row, (_words, channel) in enumerate(found) if chosen
                                    and (channel['server'], channel['key']) == (chosen['server'], chosen['key'])),
                                   0 if found else -1))
        combo.blockSignals(False)
        combo.setEnabled(bool(found))
        words = '' if found else 'Add a channel to your favorites first.'
        self._start_favorite_row.description.setText(words)
        self._start_favorite_row.description.setVisible(bool(words))
        # What the menu shows is what plays.
        self._start_favorite_chosen()

    def _start_favorite_chosen(self, _index=None):
        channel, startup = self.start_favorite_combo.currentData(), self._host.startup
        if channel and startup.choice('start_play') == START_FAVORITE and startup.choice('start_channel') != channel:
            startup.choose('start_channel', channel)

    def _show_start_rows(self):
        play = self._host.startup.choice('start_play')
        favorite = play == START_FAVORITE
        self._startup_group.set_row_visible(self._start_favorite_row, favorite)
        self._start_source_row.setEnabled(not favorite)
        self._start_source_row.description.setText('Your favorite channel decides this.' if favorite else '')
        self._start_source_row.description.setVisible(favorite)
        for row in self._start_toggle_rows:
            row.setEnabled(play != START_NOTHING)

    def _content_page(self, host):
        """What the player offers while nothing plays."""
        page = SettingsPage('Content')
        self._add_idle_offers(page, host)
        self._add_suggestions(page, host)
        self._add_online(page, host)
        page.finish()
        return page

    def _add_idle_offers(self, page, host):
        group = page.add(SettingsGroup('When nothing is playing'))
        self.last_watched_check = ToggleSwitch('Show the last watched channel')
        self.last_watched_check.setChecked(host.shows_last_watched())
        group.add_row(SettingRow('Show the last &watched channel', '', self.last_watched_check))

        def switched(on):
            host.set_shows_last_watched(on)
            self._say_suggest_from()

        self.last_watched_check.toggled.connect(switched)
        self.continue_check = None
        if movies_and_series():
            self.continue_check = ToggleSwitch('Show Continue watching')
            self.continue_check.setChecked(host.shows_continue_watching())
            describe(self.continue_check, description=CONTINUE_HELP)
            self.continue_check.toggled.connect(host.set_shows_continue_watching)
            group.add_row(SettingRow('Show &Continue watching', CONTINUE_HELP, self.continue_check))
        self.suggest_check = ToggleSwitch('Show suggestions')
        self.suggest_check.setChecked(host.shows_suggestions())
        describe(self.suggest_check, description=SUGGEST_HELP)
        group.add_row(SettingRow('Show su&ggestions', SUGGEST_HELP, self.suggest_check))
        self.backdrop_chooser = BackdropChooser(host.start_background())
        self.backdrop_chooser.picked.connect(host.set_start_background)
        group.add_row(SettingRow('Background', BACKDROP_HELP, self.backdrop_chooser, stacked=True))
        self.backdrop_moves_check = ToggleSwitch('Animate the background')
        self.backdrop_moves_check.setChecked(host.start_background_moves())
        describe(self.backdrop_moves_check, description=BACKDROP_MOVES_HELP)
        self.backdrop_moves_check.toggled.connect(host.set_start_background_moves)
        group.add_row(SettingRow('Animate the background', BACKDROP_MOVES_HELP, self.backdrop_moves_check))

    def _add_suggestions(self, page, host):
        group = page.add(SettingsGroup('Suggestions'))
        field = FindField(self._find_groups, 'Add a group')
        field.picked.connect(self._add_group)
        self.suggest_chips = ChipRow('Suggest shows from', field)
        self._suggest_row = group.add_row(SettingRow('Suggest shows from', ' ', self.suggest_chips, stacked=True))
        self._show_suggest_from()
        field = FindField(lambda text: find_known(text, host.favorite_teams()), 'Add a team or league')
        field.picked.connect(self._add_team)
        self.team_chips = ChipRow('Favorite teams and leagues', field)
        self._team_row = group.add_row(SettingRow('Favorite teams and leagues', TEAMS_HELP, self.team_chips, stacked=True))
        self._show_teams()
        self.hidden_btn = QPushButton('Show &Again')
        self.hidden_btn.clicked.connect(lambda: (host.show_hidden_shows(), self.sync_suggestions()))
        self._hidden_row = group.add_row(SettingRow('Hidden shows', ' ', self.hidden_btn))
        self.recents_btn = QPushButton('C&lear')
        describe(self.recents_btn, 'Clear recent channels')
        self.recents_btn.clicked.connect(lambda: (host.clear_recent_channels(), self.sync_suggestions()))
        group.add_row(SettingRow('Recent channels', 'The channels you watched last, from all your sources.', self.recents_btn))
        self.sync_suggestions()
        self._suggest_row.setEnabled(self.suggest_check.isChecked())
        self._team_row.setEnabled(self.suggest_check.isChecked())

        def switched(on):
            host.set_shows_suggestions(on)
            self._suggest_row.setEnabled(on)
            self._team_row.setEnabled(on)

        self.suggest_check.toggled.connect(switched)

    def _add_online(self, page, host):
        group = page.add(SettingsGroup('Online recommendations'))
        self.online_check = ToggleSwitch('Use online recommendations')
        self.online_check.setChecked(host.online_recommendations())
        describe(self.online_check, description=ONLINE_HELP)
        group.add_row(SettingRow('Use &online recommendations', ONLINE_HELP, self.online_check))
        self.service_checks, rows = {}, []
        for key, title, words in SERVICE_ROWS:
            switch = self.service_checks[key] = ToggleSwitch(f"Use {title.replace('&', '')}")
            switch.setChecked(host.online_service_chosen(key))
            describe(switch, description=words)
            switch.toggled.connect(lambda on, key=key: host.set_online_service_chosen(key, on))
            rows.append(group.add_row(SettingRow(title, words, switch)))
            rows[-1].setEnabled(self.online_check.isChecked())

        def switched(on):
            host.set_online_recommendations(on)
            for row in rows:
                row.setEnabled(on)

        self.online_check.toggled.connect(switched)

    def sync_suggestions(self):
        """What can be brought back or cleared, also after that was changed in the main window."""
        count = len(self._host.hidden_shows())
        words = 'No show is hidden.' if not count else '1 show is not suggested.' if count == 1 else f'{count} shows are not suggested.'
        self._hidden_row.description.setText(words)
        describe(self.hidden_btn, 'Show hidden shows again', words)
        self.hidden_btn.setEnabled(bool(count))
        self.recents_btn.setEnabled(self._host.has_recent_channels())

    def _show_teams(self):
        chips, names = [], self._host.favorite_teams()
        for name in names:
            chip = Chip(name, drop=True)
            chip.clicked.connect(lambda _checked, name=name: self._drop_team(name))
            chips.append(chip)
        self.team_chips.field.setEnabled(len(names) < MOST_FAVORITES)
        self.team_chips.show_chips(chips)

    def _add_team(self, name):
        self._host.set_favorite_teams([*self._host.favorite_teams(), name])
        self._show_teams()
        self.team_chips.field.setFocus()

    def _drop_team(self, name):
        self._host.set_favorite_teams([other for other in self._host.favorite_teams() if other != name])
        self._show_teams()

    def _find_groups(self, text):
        chosen, text = self._host.suggests_from(), text.casefold()
        names = [name for name in self._host.suggestion_groups() if text in name.casefold() and GROUP + name not in chosen]
        return [(name, '') for name in sorted(names, key=lambda name: not name.casefold().startswith(text))[:8]]

    def _show_suggest_from(self):
        """Chosen groups stay here when the source that has them is not shown."""
        chosen, groups = self._host.suggests_from(), self._host.suggestion_groups()
        shown = [FAVORITES, RECENTS, *(item for item in chosen if item.startswith(GROUP))]
        for name in groups:
            if len(shown) >= GROUP_CHIPS + 2:
                break
            if GROUP + name not in shown:
                shown.append(GROUP + name)
        chips = []
        for item in shown:
            chip = Chip({FAVORITES: 'Favorites', RECENTS: 'Recents'}.get(item) or item[len(GROUP):])
            chip.setChecked(item in chosen)
            chip.toggled.connect(lambda on, item=item: self._suggest_from(item, on))
            chips.append(chip)
        self.suggest_chips.field.setVisible(any(GROUP + name not in shown for name in groups))
        self.suggest_chips.show_chips(chips)
        self._say_suggest_from()

    def _suggest_from(self, item, on):
        chosen = [other for other in self._host.suggests_from() if other != item]
        self._host.set_suggests_from([*chosen, item] if on else chosen)
        self._say_suggest_from()

    def _add_group(self, name):
        self._suggest_from(GROUP + name, True)
        self._show_suggest_from()

    def _say_suggest_from(self):
        chosen, last = self._host.suggests_from(), self._host.shows_last_watched()
        if last:
            words = 'Your last channel is always included.' if chosen else 'With nothing chosen, only your last channel is used.'
        else:
            words = '' if chosen else 'With nothing chosen, no channel is used.'
        self._suggest_row.description.setText(words)
        self._suggest_row.description.setVisible(bool(words))

    def show_page(self, title):
        self.nav.setCurrentRow([name for name, _words in self.PAGES].index(title))

    def _channels_page(self, host):
        page = SettingsPage('Channels')
        logos = page.add(SettingsGroup('Channel logos'))
        self.logos_check = ToggleSwitch('Show channel logos')
        self.logos_check.setChecked(host.shows_channel_logos())
        describe(self.logos_check, description=LOGOS_HELP)
        logos.add_row(SettingRow('Show channel &logos', LOGOS_HELP, self.logos_check))

        buttons = QWidget()
        button_row = QHBoxLayout(buttons)
        button_row.setContentsMargins(0, 0, 0, 0)
        button_row.setSpacing(8)
        self.picon_remove_btn = QPushButton('Remo&ve')
        describe(self.picon_remove_btn, 'Remove Picons', 'Delete the downloaded picons.')
        self.picon_btn = QPushButton('&Download Picons')
        self.picon_btn.setProperty('primary', True)
        describe(self.picon_btn, 'Download Picons', PICON_HELP)
        button_row.addWidget(self.picon_remove_btn)
        button_row.addWidget(self.picon_btn)
        picon_controls = QWidget()
        picon_layout = QVBoxLayout(picon_controls)
        picon_layout.setContentsMargins(0, 0, 0, 0)
        picon_layout.addWidget(buttons)
        self.picon_progress = QProgressBar()
        self.picon_progress.setTextVisible(False)
        self.picon_progress.setAccessibleName('Picon download')
        self.picon_progress.hide()
        picon_layout.addWidget(self.picon_progress)
        logos.add_row(SettingRow('Picons', PICON_HELP, picon_controls))

        self._add_channel_list_groups(page, host)
        imported = page.add(SettingsGroup('Imported channels'))
        self.updates_combo = QComboBox()
        for value, label, _words in UPDATE_LABELS:
            self.updates_combo.addItem(label, value)
        self.updates_combo.setCurrentIndex(max(self.updates_combo.findData(host.playlist_updates()), 0))
        describe(self.updates_combo, 'Update playlists', PLAYLIST_UPDATES_HELP)
        self.updates_combo.currentIndexChanged.connect(
            lambda _index: host.set_playlist_updates(self.updates_combo.currentData()))
        imported.add_row(SettingRow('&Update playlists', PLAYLIST_UPDATES_HELP, self.updates_combo))
        self.guides_btn = QPushButton('Mana&ge…')
        describe(self.guides_btn, 'Manage online guides', ONLINE_GUIDES_HELP)
        self.guides_btn.setToolTip('See which guides are used, and choose where they may come from')
        self.guides_btn.clicked.connect(lambda: host.show_online_guides(None, self))
        imported.add_row(SettingRow('Online TV guides', ONLINE_GUIDES_HELP, self.guides_btn))
        self.hide_check = ToggleSwitch('Hide channels that do not work')
        self.hide_check.setChecked(host.hides_dead_channels())
        describe(self.hide_check, description=HIDE_HELP)
        imported.add_row(SettingRow('&Hide channels that do not work', HIDE_HELP, self.hide_check))
        self.mark_check = ToggleSwitch('Mark channels that do not work')
        self.mark_check.setChecked(host.marks_dead_channels())
        describe(self.mark_check, description=MARK_HELP)
        imported.add_row(SettingRow('&Mark channels that do not work', MARK_HELP, self.mark_check))
        self.check_btn = QPushButton('&Check Now')
        describe(self.check_btn, 'Check Channels Now', CHECK_HELP)
        self.check_btn.setToolTip(CHECK_HELP)
        imported.add_row(SettingRow('Check channels now', CHECK_HELP, self.check_btn))
        page.finish()
        return page

    def _add_channel_list_groups(self, page, host):
        """What the channel list shows. Each switch follows the window's own action, which saves it."""
        self.channel_switches = {}

        def switch(group, key, title, help_text=''):
            control = ToggleSwitch(title.replace('&', ''))
            describe(control, description=help_text)
            action = host.channel_list_action(key)
            control.setChecked(action.isChecked())
            control.toggled.connect(action.setChecked)
            action.toggled.connect(control.setChecked)
            self.channel_switches[key] = control
            return group.add_row(SettingRow(title, help_text, control))

        listed = page.add(SettingsGroup('Channel list'))
        self.list_combo = QComboBox()
        self.list_combo.addItem('Rows with programs', False)
        self.list_combo.addItem('Table with columns', True)
        describe(self.list_combo, 'Show channels as')
        listed.add_row(SettingRow('&Show channels as', '', self.list_combo))
        self.density_combo = QComboBox()
        for density in DENSITIES:
            self.density_combo.addItem(density.capitalize(), density)
        describe(self.density_combo, 'Row size')
        listed.add_row(SettingRow('&Row size', '', self.density_combo))
        switch(listed, 'number', 'Show channel &numbers')
        switch(listed, 'now_progress', 'Show how far programs have &got')
        switch(listed, 'mark_playing', 'Mark the channel you are &watching')
        switch(listed, 'recording_status', 'Mark channels that are being r&ecorded')
        switch(listed, 'tag_filter', 'Show &groups', 'Lists favorites, recent channels and groups beside the channels.')
        switch(listed, 'hide_disabled', 'Hide channels turned off on the ser&ver')

        self.table_group = page.add(SettingsGroup('Table'))
        switch(self.table_group, 'now', 'Show what is &on now')
        switch(self.table_group, 'next', 'Show what is on ne&xt')
        switch(self.table_group, 'type', 'Show the &type', 'Radio, HD or encrypted.')
        switch(self.table_group, 'status', 'Show the st&atus', 'Playing or recording.')
        switch(self.table_group, 'two_line', 'Show the program &under the channel name')
        switch(self.table_group, 'stripes', 'Shade ever&y other row')
        switch(self.table_group, 'dividers', 'Draw lines &between rows')

        self.reset_list_btn = QPushButton('Reset')
        describe(self.reset_list_btn, 'Reset the channel list', 'Goes back to how the list looked at first.')
        reset = page.add(SettingsGroup())
        reset.add_row(SettingRow('Reset the channel list', '', self.reset_list_btn))
        self._sync_channel_list()
        table = host.channel_list_action('table')
        self.list_combo.currentIndexChanged.connect(lambda _index: table.setChecked(self.list_combo.currentData()))
        table.toggled.connect(self._sync_channel_list)
        self.density_combo.currentIndexChanged.connect(
            lambda _index: host.set_channel_density(self.density_combo.currentData()))

        def reset_list():
            host.reset_channel_list()
            self._sync_channel_list()

        self.reset_list_btn.clicked.connect(reset_list)

    def _sync_channel_list(self, *_args):
        """Show the choices the list has now. Setting an action to what it is does nothing."""
        table = self._host.channel_list_action('table').isChecked()
        for combo, value in ((self.list_combo, table), (self.density_combo, self._host.channel_density())):
            combo.setCurrentIndex(combo.findData(value))
        for key, control in [*self.channel_switches.items(), ('logos', self.logos_check)]:
            control.setChecked(self._host.channel_list_action(key).isChecked())
        self.table_group.setVisible(table)

    def _recordings_page(self, host, has_builtin):
        page = SettingsPage('Recordings')
        storage = page.add(SettingsGroup('Storage'))
        folder = QWidget()
        folder_row = QHBoxLayout(folder)
        folder_row.setContentsMargins(0, 0, 0, 0)
        folder_row.setSpacing(8)
        self.folder_edit = QLineEdit(getattr(host, 'local_recording_display', host.local_recording_dir)())
        self.folder_edit.setReadOnly(True)
        self.folder_edit.setPlaceholderText('Chosen the first time you record')
        folder_text = FOLDER_HELP + (BUILTIN_FOLDER_HELP if has_builtin else '')
        describe(self.folder_edit, 'Recordings folder', folder_text)
        self.folder_btn = QPushButton('&Browse…')
        describe(self.folder_btn, 'Browse', 'Choose the folder for recordings.')
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.folder_btn)
        storage.add_row(SettingRow('&Save recordings in', folder_text, folder, stacked=True))
        supervisor = getattr(host, 'builtin', None)
        if supervisor is not None and hasattr(supervisor, 'recordings_dir_changed'):
            supervisor.recordings_dir_changed.connect(self._refresh_folder_status)
            supervisor.status_changed.connect(self._refresh_folder_status)
        self._refresh_folder_status()
        self.space_spin = QSpinBox()
        self.space_spin.setRange(0, 10000)
        self.space_spin.setSuffix(' GB')
        self.space_spin.setSpecialValueText('Never')
        self.space_spin.setValue(host.low_space_gb())
        self.space_spin.setMinimumWidth(110)
        describe(self.space_spin, 'Warn when free space is below', SPACE_HELP)
        self.space_spin.setToolTip(SPACE_HELP)
        storage.add_row(SettingRow('&Warn when free space is below', SPACE_HELP, self.space_spin))

        fmt = page.add(SettingsGroup('File format'))
        self.format_combo = QComboBox()
        self.format_combo.setMinimumWidth(170)
        for key, (label, _description, _options) in RECORDING_FORMATS.items():
            self.format_combo.addItem(label, key)
        self.format_combo.setCurrentIndex(max(self.format_combo.findData(host.recording_format()), 0))
        describe(self.format_combo, 'Format', 'The file format of recordings to this computer.')
        format_row = fmt.add_row(SettingRow('&Format', ' ', self.format_combo))
        self.format_help = format_row.description
        self._show_format_help()
        self.options_edit = QLineEdit(host.recording_ffmpeg_options())
        self.options_edit.setPlaceholderText('None')
        self.options_edit.setProperty('mono', True)
        describe(self.options_edit, 'Extra ffmpeg options', OPTIONS_HELP)
        self.options_edit.setToolTip(OPTIONS_HELP)
        fmt.add_row(SettingRow('Extra ffmpeg &options', OPTIONS_HELP, self.options_edit, stacked=True))

        self.early_spin = self.late_spin = None
        if has_builtin or hasattr(host, 'direct_sources'):
            # For the built-in server and for direct playlists.
            early, late = host.recording_padding()
            padding = page.add(SettingsGroup('Programmes from the TV guide'))
            early_label = QLabel('Start &early by')
            self.early_spin = self._minutes_spin(early, 'Start recordings early by', early_label)
            padding.add_row(SettingRow(early_label, '', self.early_spin))
            late_label = QLabel('End &late by')
            self.late_spin = self._minutes_spin(late, 'End recordings late by', late_label)
            padding.add_row(SettingRow(late_label, '', self.late_spin))
        page.finish()
        return page

    def _builtin_network_page(self, host):
        page = SettingsPage('Built-in server')
        group = page.add(SettingsGroup('Network'))
        self.dns_check = ToggleSwitch('Custom DNS server')
        self.dns_check.setChecked(host.extra_dns_enabled())
        describe(self.dns_check, description=DNS_HELP)
        group.add_row(SettingRow('Custom DNS server', DNS_HELP, self.dns_check))
        self.dns_edit = QLineEdit(host.extra_dns_address())
        self.dns_edit.setPlaceholderText('1.1.1.1')
        self.dns_edit.setEnabled(self.dns_check.isChecked())
        describe(self.dns_edit, 'DNS server address', DNS_ADDRESS_HELP)
        group.add_row(SettingRow('DNS server &address', DNS_ADDRESS_HELP, self.dns_edit, stacked=True))
        self.dns_check.toggled.connect(self._dns_toggled)
        self.dns_edit.editingFinished.connect(self._dns_edited)
        page.finish()
        return page

    def _dns_toggled(self, on):
        self.dns_edit.blockSignals(True)
        self.dns_edit.setEnabled(on)
        self.dns_edit.blockSignals(False)
        if not on:
            self._host.set_extra_dns(False, self.dns_edit.text())
            self._feedback(self.dns_edit, DNS_HELP)
            self._dns_restart_hint()
            return
        self._dns_edited()

    def _dns_edited(self):
        if not self.dns_check.isChecked():
            return
        try:
            from .local_server import DnsAddressError
        except ImportError:
            from local_server import DnsAddressError
        try:
            self._host.set_extra_dns(True, self.dns_edit.text())
        except DnsAddressError as exc:
            self._feedback(self.dns_edit, str(exc), notify=True)
            return
        self.dns_edit.setText(self._host.extra_dns_address())
        self._feedback(self.dns_edit, DNS_HELP)
        self._dns_restart_hint()

    def _dns_restart_hint(self):
        builtin = getattr(self._host, 'builtin', None)
        running = builtin is not None and getattr(builtin, 'is_running', lambda: False)()
        bar = getattr(self._host, 'statusbar', None)
        if running and bar is not None:
            bar.showMessage('Restart the built-in server to apply the DNS change.')

    def _conversion_page(self, host):
        page = SettingsPage('Converting for editing', CONVERT_INTRO)
        group = page.add(SettingsGroup())
        self.convert_check = ToggleSwitch('Convert recordings for editing when they finish')
        self.convert_check.setChecked(host.converts_after_recording())
        describe(self.convert_check, description=CONVERT_HELP)
        group.add_row(SettingRow('Con&vert recordings when they finish',
                                 'The frame rate is taken from the recording.', self.convert_check))
        self.convert_edit = QLineEdit(host.convert_options())
        self.convert_edit.setProperty('mono', True)
        describe(self.convert_edit, 'Conversion options', 'ffmpeg options for the edit-friendly copy.')
        group.add_row(SettingRow('Conversion op&tions',
                                 'ffmpeg options for the edit-friendly copy: the encoder and quality. '
                                 'Leave empty to restore the defaults.', self.convert_edit, stacked=True))
        self.delete_check = ToggleSwitch('Delete the original once a new recording is converted')
        self.delete_check.setChecked(host.deletes_converted_original())
        describe(self.delete_check, description=DELETE_HELP)
        self._delete_row = group.add_row(
            SettingRow('&Delete the original once a new recording is converted', DELETE_HELP, self.delete_check))
        page.finish()
        return page

    def _general_page(self, host):
        page = SettingsPage('General')
        background = getattr(host, 'background', None)
        if background is not None:
            startup = page.add(SettingsGroup('Application startup'))
            self.login_check = ToggleSwitch('Start TVHplayer at login')
            startup.add_row(SettingRow(
                'Start TVHplayer at login',
                'Start the app in the background when you sign in. The built-in server starts only '
                'if Start with TVHplayer is enabled in Servers. Off by default.', self.login_check))
            self.login_check.toggled.connect(background.set_starts_at_login)
            background.changed.connect(self._sync_login_startup)
            self._sync_login_startup()
        if background is not None and getattr(host, 'builtin', None) is not None:
            group = page.add(SettingsGroup('Run in background'))
            self.background_check = ToggleSwitch('Keep the app running when the window closes')
            self.background_check.setChecked(background.enabled)
            group.add_row(SettingRow(
                'Keep the app running when the window closes',
                'Enable this to keep the app running in background when you close the window. '
                'Recommended if you use the built-in server with many channels', self.background_check))
            self.background_check.toggled.connect(background.set_enabled)
            background.changed.connect(self._sync_background)
            self._sync_background()
        group = page.add(SettingsGroup('Keep computer awake'))
        self.awake_check = ToggleSwitch('Keep the computer awake for scheduled recordings')
        self.awake_check.setChecked(host.stays_awake_for_scheduled())
        describe(self.awake_check, description=AWAKE_HELP)
        group.add_row(SettingRow(
            '&Keep the computer awake for scheduled recordings',
            'Also stays awake while a recording is scheduled on the built-in server or another server '
            'on this computer, so the recording is not missed.',
            self.awake_check,
        ))
        page.finish()
        return page

    def _updates_page(self, host):
        page = SettingsPage('Updates')
        group = page.add(SettingsGroup())
        self.updates_check = ToggleSwitch('Check for updates automatically')
        self.updates_check.setChecked(host.checks_for_updates())
        describe(self.updates_check, description=UPDATES_HELP)
        group.add_row(SettingRow('&Check for updates automatically', UPDATES_HELP, self.updates_check))
        self.updates_btn = QPushButton('Check &Now')
        describe(self.updates_btn, 'Check for Updates Now', UPDATES_NOW_HELP)
        self.updates_btn.setToolTip(UPDATES_NOW_HELP)
        group.add_row(SettingRow('Check for updates now', UPDATES_NOW_HELP, self.updates_btn))
        page.finish()
        return page

    def _appearance_page(self, host):
        page = SettingsPage('Appearance')
        group = page.add(SettingsGroup('Theme'))
        self.theme_combo = QComboBox()
        self.theme_combo.setMinimumWidth(170)
        self.theme_combo.addItem('TVHplayer', THEME_TVHPLAYER)
        self.theme_combo.addItem('Organic', THEME_ORGANIC)
        for name in style_names():
            self.theme_combo.addItem(name, name)
        chosen = host.theme_choice()
        index = self.theme_combo.findData(chosen)
        if index < 0:
            index = next((i for i in range(self.theme_combo.count())
                          if str(self.theme_combo.itemData(i)).casefold() == chosen.casefold()), 0)
        self.theme_combo.setCurrentIndex(index)
        describe(self.theme_combo, 'Application style', THEME_SHORT)
        group.add_row(SettingRow('&Application style', THEME_SHORT, self.theme_combo))
        self.scheme_combo = QComboBox()
        self.scheme_combo.setMinimumWidth(170)
        for mode in SCHEME_CHOICES:
            self.scheme_combo.addItem(SCHEME_NAMES[mode], mode)
        self.scheme_combo.setCurrentIndex(max(0, self.scheme_combo.findData(host.color_scheme_choice())))
        describe(self.scheme_combo, 'Theme', SCHEME_SHORT)
        group.add_row(SettingRow('&Theme', SCHEME_SHORT, self.scheme_combo))
        self.accent_combo = self._swatch_combo(accent_choices(), host.accent_choice())
        describe(self.accent_combo, 'Accent color', ACCENT_SHORT)
        group.add_row(SettingRow('Acc&ent color', ACCENT_SHORT, self.accent_combo))
        self.window_color_combo = self._swatch_combo(window_color_choices(), host.window_color_choice())
        describe(self.window_color_combo, 'Window color', WINDOW_COLOR_SHORT)
        self._window_color_group = group
        self._window_color_row = group.add_row(SettingRow(
            '&Window color', WINDOW_COLOR_SHORT, self.window_color_combo))
        self._show_window_color_row()
        self._paint_swatches()
        # GNOME and KDE; on X11 only while a compositor can show the shadow. Shown
        # as the next start will be, since the engine chosen decides Wayland or X11.
        self.title_bar_check = ToggleSwitch("Use TVHplayer's own title bar")
        self.title_bar_check.setChecked(host.draws_title_bar())
        describe(self.title_bar_check, description=TITLE_BAR_HELP)
        self._title_bar_group = group
        self._title_bar_row = group.add_row(SettingRow(
            "Use TVHplayer's own title &bar", TITLE_BAR_HELP, self.title_bar_check))
        self.title_bar_check.toggled.connect(host.set_draws_title_bar)
        self._show_title_bar_row()
        self.theme_combo.currentIndexChanged.connect(self._theme_chosen)
        self.scheme_combo.currentIndexChanged.connect(self._scheme_chosen)
        self.accent_combo.currentIndexChanged.connect(self._accent_chosen)
        self.window_color_combo.currentIndexChanged.connect(self._window_color_chosen)
        page.finish()
        return page

    # Behaviour (unchanged from the tabbed dialog) --------------------------

    def _feedback(self, control, text, notify=False):
        """Keep feedback with its control, without adding a settings footer."""
        control.setToolTip(text)
        control.setAccessibleDescription(text)
        statusbar = getattr(self._host, 'statusbar', None)
        if notify and text and statusbar is not None:
            statusbar.showMessage(text)

    def _sync_login_startup(self):
        background = self._host.background
        self.login_check.blockSignals(True)
        self.login_check.setChecked(background.starts_at_login)
        self.login_check.setEnabled(not background.pending)
        self.login_check.blockSignals(False)
        self._feedback(self.login_check,
            'Waiting for desktop permission…' if background.pending else
            background.startup_problem or ('Enabled for your next login.' if background.starts_at_login
                                           else 'TVHplayer will not start automatically at login.'))

    def _sync_background(self):
        background = self._host.background
        self.background_check.blockSignals(True)
        self.background_check.setChecked(background.enabled and not background.pending)
        self.background_check.setEnabled(not background.pending)
        self.background_check.blockSignals(False)
        self._feedback(self.background_check,
            'Waiting for desktop permission…' if background.pending else
            'Enabled for this session.' if background.enabled and background.granted else
            'Desktop permission will be requested before hiding the window.' if background.enabled else
            'Closing the window quits TVHplayer.')

    def _theme_chosen(self, _index):
        # Once the list has closed: a theme change restyles every widget, the list's too.
        QTimer.singleShot(0, self._use_chosen_theme)

    def _use_chosen_theme(self):
        self._host.set_theme_choice(self.theme_combo.currentData())
        self._show_window_color_row()

    def _accent_chosen(self, _index):
        # Once the list has closed, as for the theme.
        QTimer.singleShot(0, lambda: self._host.set_accent_choice(self.accent_combo.currentData()))

    def _window_color_chosen(self, _index):
        QTimer.singleShot(0, lambda: self._host.set_window_color_choice(self.window_color_combo.currentData()))

    def _show_window_color_row(self):
        self._window_color_group.set_row_visible(
            self._window_color_row, self.theme_combo.currentData() in (THEME_TVHPLAYER, THEME_ORGANIC))

    @staticmethod
    def _swatch_combo(choices, chosen):
        combo = QComboBox()
        combo.setMinimumWidth(170)
        for key, label in choices:
            combo.addItem(label, key)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))
        return combo

    def _paint_swatches(self):
        """Swatches show each color as it looks in the scheme in use."""
        edge = self.palette().color(QPalette.ColorRole.WindowText)
        edge.setAlpha(90)
        for combo, swatch in ((self.accent_combo, accent_swatch), (self.window_color_combo, window_swatch)):
            for i in range(combo.count()):
                combo.setItemIcon(i, dot_icon(swatch(combo.itemData(i)), edge, 14))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, 'window_color_combo'):
            self._paint_swatches()
        elif event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, '_start_source_row'):
            self._sync_start_menus()

    def _scheme_chosen(self, _index):
        # Once the list has closed, as for the theme: the new colors repaint every widget.
        QTimer.singleShot(0, lambda: self._host.set_color_scheme_choice(self.scheme_combo.currentData()))

    def _show_title_bar_row(self):
        self._title_bar_group.set_row_visible(self._title_bar_row, self._host.can_draw_title_bar())

    def _show_picons(self, text=None):
        count = self._host.picon_count()
        busy = self._picon_job is not None
        self.picon_btn.setText('Up&date Picons' if count else '&Download Picons')
        self.picon_btn.setEnabled(not busy)
        self.picon_remove_btn.setEnabled(bool(count) and not busy)
        if text is None:
            text = (f'{count:,} picons are ready. Channels without a logo from the server use them.'
                    if count else 'No picons downloaded.')
        self._feedback(self.picon_btn, text)

    def _download_picons(self):
        self._follow_picon_job(self._host.download_picons())

    def _follow_picon_job(self, job):
        self._picon_job = job
        self.picon_progress.setRange(0, 0)
        self.picon_progress.show()
        job.progress.connect(self._picon_progress)
        job.finished.connect(self._picons_done)
        self._show_picons('Downloading picons…')

    def _picon_progress(self, done, total):
        if total:
            self.picon_progress.setRange(0, total)
            self.picon_progress.setValue(min(done, total))
            if done >= total:
                self.picon_progress.setRange(0, 0)
                self._feedback(self.picon_btn, 'Unpacking the picons…')

    def _picons_done(self, _index, error):
        self._picon_job = None
        self.picon_progress.hide()
        self._show_picons(f'Could not download the picons: {error}' if error else None)
        if error:
            self._feedback(self.picon_btn, f'Could not download the picons: {error}', notify=True)

    def _remove_picons(self):
        self._host.remove_picons()
        self._show_picons()

    def _minutes_spin(self, value, name, label):
        spin = QSpinBox()
        spin.setRange(0, 240)
        spin.setSuffix(' min')
        spin.setValue(value)
        spin.setMinimumWidth(110)
        describe(spin, name, PADDING_HELP)
        spin.setToolTip(PADDING_HELP)
        label.setBuddy(spin)
        spin.editingFinished.connect(self._padding_edited)
        return spin

    def _padding_edited(self):
        padding = (self.early_spin.value(), self.late_spin.value())
        if padding != tuple(self._host.recording_padding()):
            self._host.set_recording_padding(*padding)

    def _timeshift_toggled(self, on):
        self._host.set_timeshift_on_disk(on)
        self._timeshift_size_row.setEnabled(on)

    def _timeshift_size_edited(self):
        if self.timeshift_spin.value() != self._host.timeshift_gb():
            self._host.set_timeshift_gb(self.timeshift_spin.value())

    def _space_edited(self):
        if self.space_spin.value() != self._host.low_space_gb():
            self._host.set_low_space_gb(self.space_spin.value())

    def _choose_folder(self):
        current = self._host.local_recording_dir()
        start = current if os.path.isdir(current) else os.path.expanduser('~')
        folder = QFileDialog.getExistingDirectory(self, 'Recordings Folder', start)
        if folder and self._host.set_local_recording_dir(folder):
            self.folder_edit.setText(getattr(self._host, 'local_recording_display', self._host.local_recording_dir)())
            self._refresh_folder_status()

    def _refresh_folder_status(self, *_args):
        self.folder_edit.setText(getattr(self._host, 'local_recording_display', self._host.local_recording_dir)())
        supervisor = getattr(self._host, 'builtin', None)
        problem = getattr(self._host, 'recording_folder_problem', lambda: '')()
        text = f'Cannot save recordings here: {problem}' if problem else ''
        if not problem and supervisor is not None and hasattr(supervisor, 'applied_recordings_dir'):
            requested = self._host.local_recording_dir()
            if requested and supervisor.applied_recordings_dir != requested:
                if supervisor.is_running():
                    text = ('The built-in server has not accepted this folder. '
                            'TVHplayer cannot schedule new recordings until the folder can be applied.')
                else:
                    text = 'The built-in server will check this folder when it starts.'
        folder = self._host.local_recording_dir()
        self._feedback(self.folder_edit, f'{folder}\n{text}' if text else folder)

    def _show_format_help(self):
        description = RECORDING_FORMATS[self.format_combo.currentData()][1]
        self.format_help.setText(description)
        self.format_combo.setAccessibleDescription(description)

    def _format_chosen(self, _index):
        self._show_format_help()
        self._host.set_recording_format(self.format_combo.currentData())

    def _options_edited(self):
        text = self.options_edit.text().strip()
        try:
            parse_ffmpeg_options(text)
        except ValueError as e:
            self._feedback(self.options_edit, f'These options cannot be read ({e}); they were not saved.', notify=True)
            return
        self._feedback(self.options_edit, OPTIONS_HELP)
        if text != self._host.recording_ffmpeg_options():
            self._host.set_recording_ffmpeg_options(text)

    def _convert_toggled(self, on):
        self._host.set_converts_after_recording(on)
        self._delete_row.setEnabled(on)

    def _show_convert_problem(self, text):
        problem = self._host.conversion_problem(text)
        if problem:
            self._feedback(self.convert_edit, f'{problem} Recordings cannot be converted with these options.')
        else:
            self._feedback(self.convert_edit, 'ffmpeg options for the edit-friendly copy.')
        return problem

    def _convert_edited(self):
        text = self.convert_edit.text().strip()
        if not text:
            # Empty brings back the default options.
            self._host.set_convert_options('')
            self.convert_edit.setText(self._host.convert_options())
            self._show_convert_problem(self.convert_edit.text())
            return
        try:
            parse_ffmpeg_options(text)
        except ValueError as e:
            self._feedback(self.convert_edit, f'These options cannot be read ({e}); they were not saved.', notify=True)
            return
        # A missing encoder is shown but the options are kept: it may be installed later.
        self._show_convert_problem(text)
        if text != self._host.convert_options():
            self._host.set_convert_options(text)

    def done(self, result):
        # Closing with an options field focused does not finish editing first.
        self._options_edited()
        self._convert_edited()
        self._space_edited()
        self._timeshift_size_edited()
        if self.early_spin is not None:
            self._padding_edited()
        super().done(result)

    def _toggled(self, on):
        self._host.set_hides_dead_channels(on)

    def _mark_toggled(self, on):
        self._host.set_marks_dead_channels(on)

    def _check(self):
        self._jobs = self._host.check_playlist_channels()
        orphans = sum(1 for source in self._host.playlist_sources() if self._host.server_for_playlist(source) is None)
        not_checked = ''
        if orphans:
            not_checked = (
                'The server of 1 playlist was removed, so it cannot be checked.' if orphans == 1
                else f'The servers of {orphans} playlists were removed, so they cannot be checked.'
            )
        if not self._jobs:
            self._feedback(self.check_btn, not_checked or 'There are no imported playlists to check.', notify=True)
            return
        for job in self._jobs:
            job.progress.connect(lambda *_args: self._sync())
            job.finished.connect(lambda *_args: self._sync())
            job.failed.connect(lambda *_args: self._sync())
        count = len(self._jobs)
        playlists = '1 playlist' if count == 1 else f'{count} playlists'
        self._feedback(
            self.check_btn,
            f'Checking {playlists} in the background. Channels that do not work are hidden as they are found; '
            f'the status bar says when it is done. {not_checked}'.rstrip(),
        )
        self._sync()

    def _sync(self):
        running = bool(self._host.playlist_checks())
        self.check_btn.setEnabled(not running)
        self._feedback(self.check_btn, self._host.playlist_check_text() or 'Channels are being checked.'
                       if running else CHECK_HELP)
