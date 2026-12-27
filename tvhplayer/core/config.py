"""Load and save TVHplayer settings. No Qt imports."""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import threading
import atexit
from uuid import uuid4
from copy import deepcopy
from pathlib import Path

from .channel_info import channel_list_options
from .dns_address import canonical_dns_address
from .guide_feeds import GuideSource
from .guide_match import Choice
from .languages import LANGUAGE_AUTO, clean_language
from .models import ServerConfig, with_server_ids
from .player import (
    BITRATE_MAX, BUFFERING, BUFFERING_OFF, STREAM_BITRATES,
    DEINTERLACE_AUTO, DEINTERLACE_MODES, HARDWARE_DECODING_DEFAULT, HARDWARE_DECODING_MODES,
    SUBTITLE_POSITIONS, SUBTITLE_SCALES,
)
from .saved_servers import BUILTIN_SERVER_KEY, DIRECT_PREFIX, account_key, server_key, without_builtin_secrets
from .playlist_source import UPDATE_NEVER, PlaylistSource, clean_updates, valid_state_id
from .recents import clean_recents
from .guide_policy import clean_policy
from .reminders import clean_reminders
from .online_services import TVMAZE, clean_services
from .teams import clean_favorites
from .suggestions import FAVORITES, RECENTS, clean_dismissed, clean_hidden, clean_positions, clean_sources
from .backdrops import RANDOM, clean_backdrop
from .recorder import DEFAULT_FORMAT, RECORDING_FORMATS
from .urls import pin_http_port

# The app's own theme; any other ui_theme value names a Qt style.
THEME_TVHPLAYER = 'TVHplayer'
# The same, drawn in Jottr's Organic look.
THEME_ORGANIC = 'Organic'
# What a new install starts with.
DEFAULT_THEME = THEME_ORGANIC
# Light or dark: as the desktop is, or always one of them.
SCHEME_SYSTEM = 'system'
SCHEME_LIGHT = 'light'
SCHEME_DARK = 'dark'
SCHEME_CHOICES = (SCHEME_SYSTEM, SCHEME_LIGHT, SCHEME_DARK)
TIMESHIFT_MAX_GB = 500
# Goes up when saved settings change their meaning. Settings of an earlier version
# are kept beside the new ones, under BACKUP_SUFFIX and their version.
SETTINGS_VERSION = 2
BACKUP_SUFFIX = '.v'

log = logging.getLogger(__name__)

DEFAULT_GEOMETRY = {'x': 100, 'y': 100, 'width': 1200, 'height': 700}
# A playlist's channel map and stream verdicts grow with the playlist, to tens
# of megabytes, while the settings are saved on every channel change. They are
# kept in a file of their own in this folder beside the settings, named after
# the playlist's state_id, and written only when they changed.
PLAYLIST_STATE_DIR = 'playlists'
PLAYLIST_STATE_FIELDS = ('muxes', 'health')


# What plays when the app opens.
START_NOTHING, START_CHANNEL, START_LAST, START_FAVORITE = 'nothing', 'channel', 'last', 'favorite'
START_PLAYS = (START_NOTHING, START_CHANNEL, START_LAST, START_FAVORITE)
VIEWS = ('channels', 'guide', 'recordings', 'movies', 'series')


def default_config_dir():
    profile = os.environ.get('TVHPLAYER_PROFILE_DIR')
    if profile:
        return Path(profile).expanduser().resolve() / 'Roaming' / 'TVHplayer'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'TVHplayer'
    if sys.platform == 'win32':
        return Path(os.environ.get('APPDATA') or Path.home()) / 'TVHplayer'
    xdg = os.environ.get('XDG_CONFIG_HOME')
    base = Path(xdg) if xdg else Path.home() / '.config'
    return base / 'tvhplayer'


def default_cache_dir():
    profile = os.environ.get('TVHPLAYER_PROFILE_DIR')
    if profile:
        return Path(profile).expanduser().resolve() / 'Local' / 'TVHplayer' / 'Cache'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Caches' / 'TVHplayer'
    if sys.platform == 'win32':
        return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'TVHplayer' / 'Cache'
    xdg = os.environ.get('XDG_CACHE_HOME')
    base = Path(xdg) if xdg else Path.home() / '.cache'
    return base / 'tvhplayer'


def default_config_path():
    return default_config_dir() / 'tvhplayer.conf'


def default_config():
    return {
        'volume': 50,
        'settings_version': SETTINGS_VERSION,
        # The source shown: account_key() of a server, or direct: and a playlist's state_id.
        'selected_source': '',
        # The same as versions before 2 saved it, the place in the list or the state_id. Still
        # written, so that an earlier version of the app can be used again.
        'last_server': 0,
        'last_direct': '',
        'recording_path': str(Path.home()),
        'window_geometry': dict(DEFAULT_GEOMETRY),
        # Widths of the channel list, the player and Tasks; empty until one is dragged.
        'pane_widths': [],
        # Whether the first of them has room for the list of groups, which came later.
        'pane_widths_with_groups': False,
        # Width of the list of groups and height of the panel under the guide; 0 until dragged.
        'group_list_width': 0,
        # The same for the categories and seasons of Movies and Series.
        'category_list_width': 0,
        'guide_details_height': 0,
        # The channel list and the views' buttons, left of the player.
        'sidebar_visible': True,
        # What the player offers while nothing plays: the last channel, and movies and episodes to go on with.
        'show_last_watched': True,
        'show_continue_watching': True,
        # Shows to watch while nothing plays, and which channels they are from.
        'suggestions': True,
        'suggest_from': [FAVORITES, RECENTS],
        # What is behind them: one of the backgrounds by name, or a random one for each run. Whether it moves.
        'start_background': RANDOM,
        'start_background_moves': True,
        # Shows never to suggest again, and those put away this once.
        'hidden_shows': [],
        'dismissed_shows': [],
        # Nothing is asked of a service on the internet until the user turns this on, and then only of these.
        'online_recommendations': False,
        'online_services': clean_services(None),
        # The program a movie or an episode is opened in when asked, or '' for the first one found.
        'external_player': '',
        # Which of Channels, Movies and Series was looked at last, by source.
        'media_views': {},
        # Teams and leagues whose matches are suggested.
        'teams': [],
        # Programs to be told of before they begin.
        'reminders': [],
        # How far recordings were watched: [seconds, length] by recording.
        'recording_positions': {},
        # The window of the detached player. It never opens by itself.
        'detached_size': None,
        'detached_place': '',
        'detached_on_top': False,
        # Failed recordings the user was told of and put away.
        'dismissed_failures': [],
        'servers': [],
        'builtin_autostart': False,
        'keep_builtin_running': True,
        'start_at_login': False,
        'builtin_http_port': 0,
        'builtin_htsp_port': 0,
        # Channels of Stalker portals hold this port in their addresses.
        'portal_port': 0,
        'playlists': [],
        # Playlists and accounts this app reads itself.
        'direct_playlists': [],
        'channel_list': channel_list_options(None),
        # What plays when the app opens. play_on_start is what earlier versions knew of it, still written for them.
        'start_play': START_NOTHING,
        'play_on_start': False,
        # The favorite to play, as last_channel; {} when none was chosen.
        'start_channel': {},
        'start_fullscreen': False,
        'start_muted': False,
        # The source to open with, or '' for the one shown last.
        'start_source': '',
        # The view to open with; 'last' is last_view. '' is Channels, or a source's own place among movies and series.
        'start_view': '',
        'last_view': '',
        'last_channel': {},
        # The movie or episode of each source that was watched after any of its channels.
        'last_watched': {},
        # Channels watched last, newest first, by source.
        'recent_channels': {},
        'stream_profiles': {},
        'cast_profiles': {},
        'cast_auto_profiles': {},
        'hide_dead_channels': False,
        # When playlists without a choice of their own are read again by themselves.
        'playlist_updates': UPDATE_NEVER,
        # Fade channels that failed the server's stream test and say Not working.
        'mark_dead_channels': True,
        # Empty until chosen: the Videos folder, or asked the first time where that cannot be written.
        'local_recording_dir': '',
        'local_recording_display': '',
        'local_recording_format': DEFAULT_FORMAT,
        'local_recording_ffmpeg_options': '',
        'convert_after_recording': False,
        # Empty while it is the default, so a better default reaches everyone.
        'convert_options': '',
        'delete_converted_original': False,
        # Block sleep until scheduled recordings on this computer are done, not only while recording.
        'stay_awake_for_scheduled': True,
        'deinterlace': DEINTERLACE_AUTO,
        # Preferred languages, for servers without their own; see core/languages.py.
        'audio_language': LANGUAGE_AUTO,
        'subtitle_language': LANGUAGE_AUTO,
        'subtitle_scale': 1.0,
        # Percent of the picture's height; 100 is where the broadcaster puts them.
        'subtitle_position': 100,
        # Probe a new stream for less time, so a channel's picture comes sooner.
        'fast_channel_start': False,
        # How much of a channel is gathered before it starts, and which quality is played; see core/player.py.
        'buffering': BUFFERING_OFF,
        'stream_bitrate': BITRATE_MAX,
        'hardware_decoding': HARDWARE_DECODING_DEFAULT,
        # Timeshift buffer on disk, up to this many GB, instead of mpv's buffer in memory.
        'timeshift_on_disk': False,
        'timeshift_gb': 4,
        # TVHplayer's own look, or the name of a Qt style. Read before the window is built.
        'ui_theme': DEFAULT_THEME,
        'color_scheme': SCHEME_SYSTEM,
        # Keys of ui_theme.ACCENTS and ui_theme.WINDOW_COLORS, or 'default'.
        'accent_color': 'default',
        'window_color': 'default',
        # On GNOME and KDE, the app's own title bar instead of the desktop's. Read before the window is built.
        # None until chosen: on for GNOME on Wayland, off elsewhere.
        'title_bar': None,
        # None until chosen: live resize is off before Qt 6.11, and on from 6.11.
        'live_resize': None,
        # Minutes the built-in server starts recordings early and ends them late.
        'builtin_padding_early': 2,
        'builtin_padding_late': 5,
        # Warn when the recordings folder has less than this many GB free; 0 never warns.
        'low_space_gb': 5,
        # Windows WSLc only: an extra DNS server after the ones Windows already provides.
        'wslc_extra_dns': False,
        'wslc_extra_dns_address': '',
        # Legacy field: having offered setup is not evidence that channels exist.
        'setup_offered': False,
        'setup_started': False,
        'setup_completed': False,
        'setup_dismissed': False,
        # Programme guides for servers on this computer, and each channel's guide
        # chosen by hand: {server key: {channel uuid: choice}}.
        'guide_sources': [],
        'guide_choices': {},
        # Look for free guides for channels that have none, and what is known of that per server:
        # when each country was looked at, and the guides the user removed.
        'find_guides': True,
        # Services, guides and countries of online guides: see core/guide_policy.py.
        'online_guides': clean_policy(None),
        'guide_searches': {},
        'guides_removed': {},
        # Tuners the user has seen, by server; another one is offered as new.
        'tuners_seen': {},
        # What the server called a source for its place before the user named it, by server and network.
        'source_places': {},
        # Missing from configs saved when a port-less http:// address meant port 80.
        'http_ports_pinned': True,
        # Ask GitHub about a newer release at most once a day; the time is seconds since the epoch.
        'check_for_updates': True,
        'last_update_check': 0.0,
        # A release the user chose not to hear about again; a later one is shown.
        'skipped_update_version': '',
    }


def _normalize(data):
    cfg = default_config()
    if not isinstance(data, dict):
        return cfg
    cfg.update(data)
    geometry = data.get('window_geometry') or {}
    merged_geo = dict(DEFAULT_GEOMETRY)
    if isinstance(geometry, dict):
        merged_geo.update({k: geometry[k] for k in DEFAULT_GEOMETRY if k in geometry})
    cfg['window_geometry'] = merged_geo
    servers = []
    for raw in data.get('servers') or []:
        servers.append(ServerConfig.from_dict(raw).to_dict())
    if not data.get('http_ports_pinned'):
        for server in servers:
            if not server['builtin']:
                server['url'] = pin_http_port(server['url'])
    unnamed = [not server['builtin'] and not server['id'] for server in servers]
    servers = cfg['servers'] = with_server_ids(servers)
    cfg['http_ports_pinned'] = True
    cfg['playlists'] = [
        PlaylistSource.from_dict(raw).to_dict()
        for raw in data.get('playlists') or []
        if isinstance(raw, dict)
    ]
    for playlist in cfg['playlists']:
        if not playlist['login']:
            # Known now, it stays known when another login for that server is added.
            same = [server['id'] for server in servers if server_key(server) == playlist['server'] and not server['builtin']]
            if len(same) == 1:
                playlist['login'] = same[0]
    cfg['guide_sources'] = [
        GuideSource.from_dict(raw).to_dict()
        for raw in data.get('guide_sources') or []
        if isinstance(raw, dict) and raw.get('location')
    ]
    cfg['guide_choices'] = _guide_choices(data.get('guide_choices'))
    cfg['find_guides'] = data.get('find_guides') is not False
    searches, removed = data.get('guide_searches'), data.get('guides_removed')
    cfg['guide_searches'] = {
        str(server): {str(country): when for country, when in seen.items() if isinstance(when, (int, float))}
        for server, seen in searches.items() if isinstance(seen, dict)} if isinstance(searches, dict) else {}
    cfg['guides_removed'] = {
        str(server): [str(location) for location in locations]
        for server, locations in removed.items() if isinstance(locations, list)} if isinstance(removed, dict) else {}
    seen = data.get('tuners_seen')
    cfg['tuners_seen'] = {
        str(server): [str(uuid) for uuid in uuids]
        for server, uuids in seen.items() if isinstance(uuids, list)} if isinstance(seen, dict) else {}
    named = data.get('source_places')
    cfg['source_places'] = {
        str(server): {str(uuid): str(place) for uuid, place in places.items() if place}
        for server, places in named.items() if isinstance(places, dict)} if isinstance(named, dict) else {}
    try:
        cfg['last_server'] = int(cfg.get('last_server') or 0)
    except (TypeError, ValueError):
        cfg['last_server'] = 0
    if not isinstance(cfg.get('last_direct'), str):
        cfg['last_direct'] = ''
    cfg['direct_playlists'] = _direct_playlists(data.get('direct_playlists'))
    cfg['selected_source'] = _selected_source(cfg)
    cfg['settings_version'] = max(_version(data), SETTINGS_VERSION)
    try:
        cfg['volume'] = max(0, min(100, int(cfg.get('volume', 50))))
    except (TypeError, ValueError):
        cfg['volume'] = 50
    cfg['channel_list'] = channel_list_options(data.get('channel_list'))
    cfg['builtin_autostart'] = bool(cfg.get('builtin_autostart'))
    cfg['keep_builtin_running'] = bool(cfg.get('keep_builtin_running'))
    cfg['start_at_login'] = bool(cfg.get('start_at_login'))
    for key in (
        'play_on_start', 'hide_dead_channels', 'mark_dead_channels', 'convert_after_recording', 'delete_converted_original',
        'stay_awake_for_scheduled', 'setup_offered', 'check_for_updates', 'fast_channel_start',
        'timeshift_on_disk', 'setup_started', 'setup_completed', 'setup_dismissed',
    ):
        cfg[key] = bool(cfg.get(key))
    try:
        cfg['last_update_check'] = max(0.0, float(cfg.get('last_update_check') or 0))
    except (TypeError, ValueError):
        cfg['last_update_check'] = 0.0
    # Left unset so the Qt version picks the default, until Settings saves true or false.
    cfg.pop('resize_on_release', None)
    # Up to 4.6 every config held own_title_bar, false unless switched on, so a
    # false one says nothing: only an earlier "on" is kept as a choice.
    earlier = cfg.pop('own_title_bar', None)
    choice = cfg.get('title_bar', None)
    if choice is None and earlier is True:
        choice = True
    cfg['title_bar'] = None if choice is None else bool(choice)
    # Tasks was a panel beside the player until December 2026.
    cfg.pop('tasks_visible', None)
    for key in ('show_last_watched', 'show_continue_watching', 'suggestions'):
        cfg[key] = cfg.get(key) is not False
    cfg['suggest_from'] = clean_sources(cfg.get('suggest_from'))
    cfg['start_background'] = clean_backdrop(cfg.get('start_background'))
    cfg['start_background_moves'] = cfg.get('start_background_moves') is not False
    cfg['hidden_shows'] = clean_hidden(cfg.get('hidden_shows'))
    cfg['dismissed_shows'] = clean_dismissed(cfg.get('dismissed_shows'))
    cfg['recording_positions'] = clean_positions(cfg.get('recording_positions'))
    cfg['online_guides'] = clean_policy(cfg.get('online_guides'))
    # Up to December 2026 only TVmaze was asked, with a switch of its own. Whoever had it on
    # did not agree to more than that.
    if cfg.pop('look_up_shows', None) is True and 'online_recommendations' not in data:
        cfg['online_recommendations'], cfg['online_services'] = True, [TVMAZE]
    cfg['online_recommendations'] = cfg.get('online_recommendations') is True
    cfg['online_services'] = clean_services(cfg.get('online_services'))
    cfg['external_player'] = cfg['external_player'] if isinstance(cfg.get('external_player'), str) else ''
    views = cfg.get('media_views')
    cfg['media_views'] = {key: view for key, view in views.items() if isinstance(key, str)
                          and view in ('channels', 'movies', 'series')} if isinstance(views, dict) else {}
    cfg['teams'] = clean_favorites(cfg.get('teams'))
    cfg['reminders'] = clean_reminders(cfg.get('reminders'))
    size = cfg.get('detached_size')
    sized = isinstance(size, list) and len(size) == 2 and all(type(side) is int and 200 <= side <= 16384 for side in size)
    cfg['detached_size'] = size if sized else None
    if not isinstance(cfg.get('detached_place'), str) or not cfg['detached_place'].isascii():
        cfg['detached_place'] = ''
    cfg['detached_on_top'] = cfg.get('detached_on_top') is True
    told = cfg.get('dismissed_failures')
    cfg['dismissed_failures'] = [key for key in told if isinstance(key, str)] if isinstance(told, list) else []
    widths = cfg.get('pane_widths')
    usable = (isinstance(widths, list) and len(widths) == 3
              and all(isinstance(width, int) and not isinstance(width, bool) and 0 < width < 20000 for width in widths))
    cfg['pane_widths'] = list(widths) if usable else []
    for key in ('group_list_width', 'category_list_width', 'guide_details_height'):
        size = cfg.get(key)
        cfg[key] = size if type(size) is int and 0 < size < 20000 else 0
    choice = cfg.get('live_resize', None)
    cfg['live_resize'] = None if choice is None else bool(choice)
    for key in ('local_recording_dir', 'local_recording_display', 'local_recording_ffmpeg_options', 'convert_options', 'skipped_update_version'):
        if not isinstance(cfg.get(key), str):
            cfg[key] = ''
    if cfg.get('deinterlace') not in DEINTERLACE_MODES:
        cfg['deinterlace'] = DEINTERLACE_AUTO
    cfg['playlist_updates'] = clean_updates(cfg.get('playlist_updates'), UPDATE_NEVER)
    cfg['audio_language'] = clean_language(cfg.get('audio_language'))
    cfg['subtitle_language'] = clean_language(cfg.get('subtitle_language'), subtitles=True)
    if cfg.get('subtitle_scale') not in SUBTITLE_SCALES:
        cfg['subtitle_scale'] = 1.0
    if cfg.get('subtitle_position') not in SUBTITLE_POSITIONS:
        cfg['subtitle_position'] = 100
    if cfg.get('buffering') not in tuple(BUFFERING):
        cfg['buffering'] = BUFFERING_OFF
    if cfg.get('stream_bitrate') not in STREAM_BITRATES:
        cfg['stream_bitrate'] = BITRATE_MAX
    if cfg.get('hardware_decoding') not in HARDWARE_DECODING_MODES:
        cfg['hardware_decoding'] = HARDWARE_DECODING_DEFAULT
    # Legacy Settings choice (auto/mpv/vlc); playback is always libmpv now.
    cfg.pop('player_engine', None)
    if not isinstance(cfg.get('ui_theme'), str) or not cfg['ui_theme'].strip():
        cfg['ui_theme'] = DEFAULT_THEME
    if cfg.get('color_scheme') not in SCHEME_CHOICES:
        cfg['color_scheme'] = SCHEME_SYSTEM
    for key in ('accent_color', 'window_color'):
        if not isinstance(cfg.get(key), str) or not cfg[key].strip():
            cfg[key] = 'default'
    if cfg.get('local_recording_format') not in RECORDING_FORMATS:
        cfg['local_recording_format'] = DEFAULT_FORMAT
    cfg['recent_channels'] = clean_recents(cfg.get('recent_channels'))
    _clean_startup(cfg, data)
    if not isinstance(cfg.get('last_channel'), dict):
        cfg['last_channel'] = {}
    for field in ('stream_profiles', 'cast_profiles', 'cast_auto_profiles'):
        profiles = cfg.get(field)
        cfg[field] = {key: value for key, value in profiles.items()
                      if isinstance(key, str) and isinstance(value, str)} if isinstance(profiles, dict) else {}
    for key in ('builtin_http_port', 'builtin_htsp_port', 'portal_port'):
        try:
            cfg[key] = int(cfg.get(key) or 0)
        except (TypeError, ValueError):
            cfg[key] = 0
    defaults = default_config()
    for key in ('builtin_padding_early', 'builtin_padding_late', 'low_space_gb'):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            cfg[key] = defaults[key]
    value = cfg.get('timeshift_gb')
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= TIMESHIFT_MAX_GB:
        cfg['timeshift_gb'] = defaults['timeshift_gb']
    cfg['wslc_extra_dns'] = bool(cfg.get('wslc_extra_dns'))
    address = cfg.get('wslc_extra_dns_address')
    if not isinstance(address, str):
        address = ''
    else:
        address = address.strip()
    if address:
        try:
            address = canonical_dns_address(address)
        except ValueError:
            address = ''
    if not address:
        cfg['wslc_extra_dns'] = False
    cfg['wslc_extra_dns_address'] = address
    _name_accounts(cfg, [server for server, new in zip(servers, unnamed) if new])
    return cfg


def _version(data):
    version = data.get('settings_version') if isinstance(data, dict) else None
    return version if type(version) is int and version > 0 else 1


def _direct_playlists(saved):
    """The saved playlists, each with an ID of its own. A copied one that kept the ID gets another."""
    result, used = [], set()
    for raw in saved if isinstance(saved, list) else []:
        if not isinstance(raw, dict):
            continue
        state_id = valid_state_id(raw.get('state_id'))
        if not state_id or state_id in used:
            raw = dict(raw, state_id=uuid4().hex)
        used.add(raw['state_id'])
        result.append(raw)
    return result


def _selected_source(cfg):
    """The source ``last_direct`` or ``last_server`` stands for, which every version writes.

    A version before 2 keeps ``selected_source`` as it found it, so the older settings are right
    where they differ. A place outside the list stands for nothing. They cannot say another kind
    of source, whose key is kept while they say none.
    """
    if cfg['last_direct']:
        return DIRECT_PREFIX + cfg['last_direct']
    place = cfg['last_server']
    if 0 <= place < len(cfg['servers']):
        return account_key(cfg['servers'][place])
    key = cfg.get('selected_source')
    known = (BUILTIN_SERVER_KEY, 'server:', DIRECT_PREFIX, 'http://', 'https://')
    return key if isinstance(key, str) and not key.startswith(known) else ''


def _named(item, *fields):
    """``fields`` and the name of a channel or title, or {} without all of them."""
    fields = (*fields, 'name')
    if not isinstance(item, dict) or not all(isinstance(item.get(field), str) and item[field] for field in fields):
        return {}
    return {field: item[field] for field in fields}


def _clean_startup(cfg, data):
    play = data.get('start_play')
    if play not in START_PLAYS:
        play = START_CHANNEL if cfg['play_on_start'] else START_NOTHING
    cfg['start_play'], cfg['play_on_start'] = play, play != START_NOTHING
    cfg['start_channel'] = _named(cfg.get('start_channel'), 'server', 'key')
    for key in ('start_fullscreen', 'start_muted'):
        cfg[key] = cfg.get(key) is True
    if not isinstance(cfg.get('start_source'), str):
        cfg['start_source'] = ''
    if cfg.get('start_view') not in (*VIEWS, 'last'):
        cfg['start_view'] = ''
    if cfg.get('last_view') not in VIEWS:
        cfg['last_view'] = ''
    watched = cfg.get('last_watched')
    watched = {key: _named(item, 'section', 'key') for key, item in watched.items()} if isinstance(watched, dict) else {}
    cfg['last_watched'] = {key: item for key, item in watched.items() if item and isinstance(key, str)}


def _name_accounts(cfg, servers):
    """Move what was saved under the address of ``servers``, which just got their IDs, to those IDs.

    Where several entries share an address nothing says whose it was. That is
    kept as it is, under the address, and not given to any of them.
    """
    addresses = [server_key(server) for server in cfg['servers']]
    names = {server_key(server): account_key(server) for server in servers
             if server_key(server) and addresses.count(server_key(server)) == 1}
    if not names:
        return
    for field in ('stream_profiles', 'cast_profiles', 'recent_channels'):
        cfg[field] = {names.get(key, key): value for key, value in cfg[field].items()}
    # device|address
    cfg['cast_auto_profiles'] = {
        _renamed_end(key, names): value for key, value in cfg['cast_auto_profiles'].items()}
    positions = {}
    for key, value in cfg['recording_positions'].items():
        # address|recording
        address, bar, recording = key.rpartition('|')
        positions[names.get(address, address) + bar + recording] = value
    cfg['recording_positions'] = positions
    if cfg['last_channel'].get('server') in names:
        cfg['last_channel'] = {**cfg['last_channel'], 'server': names[cfg['last_channel']['server']]}
    if cfg['start_channel'].get('server') in names:
        cfg['start_channel'] = {**cfg['start_channel'], 'server': names[cfg['start_channel']['server']]}
    cfg['start_source'] = names.get(cfg['start_source'], cfg['start_source'])
    cfg['reminders'] = [{**item, 'source': names.get(item['source'], item['source'])} for item in cfg['reminders']]


def _renamed_end(key, names):
    for address, name in names.items():
        if key.endswith(f'|{address}'):
            return key[:-len(address)] + name
    return key


def _guide_choices(data):
    if not isinstance(data, dict):
        return {}
    result = {}
    for server, channels in data.items():
        if not isinstance(channels, dict):
            continue
        kept = {}
        for uuid, raw in channels.items():
            choice = Choice.from_dict(raw)
            if choice is not None:
                kept[str(uuid)] = choice.to_dict()
        if kept:
            result[str(server)] = kept
    return result


class ConfigStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_config_path()
        self.data = default_config()
        # state_id -> the (muxes, health) objects last written to its state file.
        self._written = {}
        # state_ids of the playlists in the settings this store read or wrote.
        self._known = set()
        self._written_lock = threading.Lock()
        # The version of the settings on disk, until they are kept beside the new ones.
        self._earlier = None
        self.load()

    def _target(self):
        # A link is followed, so a config kept elsewhere stays there.
        return Path(os.path.realpath(self.path))

    def _state_dir(self, target=None):
        return (target or self._target()).parent / PLAYLIST_STATE_DIR

    def load(self):
        # Settings still being written in the background are read as written.
        _writer_for(self._target()).flush()
        try:
            if self.path.exists():
                with self.path.open('r', encoding='utf-8') as handle:
                    raw = json.load(handle)
                self._earlier = _version(raw) if _version(raw) < SETTINGS_VERSION else None
                from_files = self._attach_playlist_states(raw)
                self.data = _normalize(raw)
                with self._written_lock:
                    self._written = {
                        playlist['state_id']: tuple(playlist[key] for key in PLAYLIST_STATE_FIELDS)
                        for playlist in self.data['playlists'] if playlist['state_id'] in from_files
                    }
                self._known = {playlist['state_id'] for playlist in self.data['playlists']}
            else:
                self.data = default_config()
        except OSError as exc:
            log.warning('Could not load config from %s: %s', self.path, exc)
            self.data = default_config()
        except ValueError as exc:
            # Kept aside, so the next save does not replace the user's settings with defaults.
            broken = self.path.with_name(self.path.name + '.broken')
            try:
                os.replace(self.path, broken)
                log.warning('Config %s cannot be read (%s); moved it to %s', self.path, exc, broken)
            except OSError:
                log.warning('Config %s cannot be read: %s', self.path, exc)
            self.data = default_config()
        return self.data

    def _attach_playlist_states(self, raw):
        """Put each playlist's state file back into it. Older configs hold it inline.

        Returns the state_ids read from their files.
        """
        found = set()
        if not isinstance(raw, dict) or not isinstance(raw.get('playlists'), list):
            return found
        folder = self._state_dir()
        for playlist in raw['playlists']:
            if not isinstance(playlist, dict) or 'muxes' in playlist:
                continue
            state_id = valid_state_id(playlist.get('state_id'))
            if not state_id:
                continue
            try:
                with open(folder / f'{state_id}.json', 'r', encoding='utf-8') as handle:
                    state = json.load(handle)
            except (OSError, ValueError) as exc:
                # The channels stay on the server; the next refresh finds them by address.
                log.warning('Could not read the saved state of playlist %s: %s', playlist.get('name'), exc)
                continue
            if isinstance(state, dict):
                for key in PLAYLIST_STATE_FIELDS:
                    if isinstance(state.get(key), dict):
                        playlist[key] = state[key]
                found.add(state_id)
        return found

    def save(self, background=False):
        """Write the settings. With ``background`` the disk is written on another thread.

        The ``muxes`` and ``health`` of a saved playlist are never changed in
        place: a change replaces the playlist's dict. That lets this compare
        them by identity and hand them to the writer without a copy.
        """
        target = self._target()
        playlists = self.data.get('playlists')
        if isinstance(playlists, list):
            for index, raw in enumerate(playlists):
                if isinstance(raw, dict) and not valid_state_id(raw.get('state_id')):
                    # Saved by an older version, or not by this app: normalized once, which names its state file.
                    playlists[index] = PlaylistSource.from_dict(raw).to_dict()
        payload = _normalize(_without_playlist_states(self.data))
        heavy = {}
        for raw in self.data.get('playlists') or []:
            if isinstance(raw, dict) and valid_state_id(raw.get('state_id')):
                heavy[raw['state_id']] = tuple(
                    raw.get(key) if isinstance(raw.get(key), dict) else {} for key in PLAYLIST_STATE_FIELDS
                )
        states = {}
        for playlist in payload['playlists']:
            state = heavy.get(playlist['state_id'], ({}, {}))
            playlist['muxes'], playlist['health'] = state
            with self._written_lock:
                previous = self._written.get(playlist['state_id'])
            if previous is None or any(
                old is not new and old != new for old, new in zip(previous, state)
            ):
                states[playlist['state_id']] = state
        on_disk = _without_playlist_states(payload)
        on_disk['servers'] = without_builtin_secrets(payload['servers'])
        main = json.dumps(on_disk, indent=2)
        keep = {playlist['state_id'] for playlist in payload['playlists']}
        # Only the files of playlists removed since are deleted, never ones this store did not know.
        gone, self._known = self._known - keep, set(keep)
        with self._written_lock:
            self._written.update(states)
            for state_id in list(self._written):
                if state_id not in keep:
                    del self._written[state_id]
        writer = _writer_for(target)
        writer.submit(self, main, states, gone)
        if not background:
            writer.flush(raise_errors=True)
        self.data = payload
        return payload

    def flush(self, timeout=None):
        """Wait until background saves are on disk. False when the time ran out."""
        return _writer_for(self._target()).flush(timeout)

    def _write(self, target, main, states, gone):
        """Write state files first, then the settings that name them."""
        folder = self._state_dir(target)
        if states:
            folder.mkdir(parents=True, exist_ok=True)
        for state_id, (muxes, health) in states.items():
            try:
                _write_file(folder / f'{state_id}.json', json.dumps({'muxes': muxes, 'health': health}))
            except BaseException:
                with self._written_lock:
                    # Written again on the next save.
                    self._written.pop(state_id, None)
                raise
        target.parent.mkdir(parents=True, exist_ok=True)
        if self._earlier is not None:
            # Fails with the save, which is then tried again: the old settings are never lost.
            _keep_copy(target, self._earlier)
            self._earlier = None
        _write_file(target, main)
        for state_id in gone:
            try:
                os.unlink(folder / f'{state_id}.json')
            except OSError:
                pass

    @property
    def servers(self):
        return self.data.setdefault('servers', [])

    @servers.setter
    def servers(self, value):
        self.data['servers'] = [
            ServerConfig.from_dict(item).to_dict() if isinstance(item, dict) else item.to_dict()
            for item in (value or [])
        ]

    def snapshot(self):
        return deepcopy(self.data)


def _without_playlist_states(data):
    """``data`` with playlists that leave out their state, sharing everything else."""
    result = dict(data)
    result['playlists'] = [
        {key: value for key, value in raw.items() if key not in PLAYLIST_STATE_FIELDS}
        for raw in data.get('playlists') or [] if isinstance(raw, dict)
    ]
    return result


def _keep_copy(target, version):
    """Keep the settings of ``version`` as they are on disk, once."""
    copy = target.with_name(f'{target.name}{BACKUP_SUFFIX}{version}')
    if copy.exists() or not target.exists():
        return
    # Owner-only and whole, like the settings: they hold passwords.
    _write_file(copy, target.read_text(encoding='utf-8'))


def _write_file(target, text):
    # Written whole beside the old file, then swapped in: a crash or full
    # disk midway leaves the old one. mkstemp makes it owner-only, as the
    # settings hold server passwords.
    fd, temp = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


class _Writer:
    """Writes one settings file on its own thread, newest content first.

    Saves that come while one is written are merged: the newest settings,
    and the newest state of each playlist.
    """

    def __init__(self, target):
        self._target = target
        self._cond = threading.Condition()
        self._pending = None
        self._busy = False
        self._error = None
        self._thread = None

    def submit(self, store, main, states, gone):
        with self._cond:
            if self._pending is None:
                self._pending = [store, main, dict(states), set(gone)]
            else:
                self._pending[0] = store
                self._pending[1] = main
                for state_id in gone:
                    self._pending[2].pop(state_id, None)
                self._pending[2].update(states)
                self._pending[3] = (self._pending[3] | set(gone)) - set(states)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name='config-writer', daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def _run(self):
        while True:
            with self._cond:
                if self._pending is None:
                    self._thread = None
                    self._cond.notify_all()
                    return
                store, main, states, gone = self._pending
                self._pending = None
                self._busy = True
            error = None
            try:
                store._write(self._target, main, states, gone)
            except BaseException as exc:  # reported by flush, or logged
                error = exc
                log.warning('Could not save settings to %s: %s', self._target, exc)
            with self._cond:
                self._busy = False
                self._error = error
                self._cond.notify_all()

    def flush(self, timeout=None, raise_errors=False):
        with self._cond:
            done = self._cond.wait_for(lambda: self._pending is None and not self._busy, timeout)
            error, self._error = self._error, None
        if raise_errors and error is not None:
            raise error
        return done


_writers = {}
_writers_lock = threading.Lock()


def _writer_for(target):
    key = str(target)
    with _writers_lock:
        writer = _writers.get(key)
        if writer is None:
            writer = _writers[key] = _Writer(Path(target))
        return writer


@atexit.register
def _flush_all():
    with _writers_lock:
        writers = list(_writers.values())
    for writer in writers:
        writer.flush(timeout=30)
