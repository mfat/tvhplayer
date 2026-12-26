"""Write a playlist's channels to a Tvheadend server and keep them in sync. No Qt imports.

Each imported playlist is one IPTV network. Its muxes get their service
without a scan (Service ID 1), and the network's bouquet maps them to
channels. An entry keeps its mux across refreshes through its key, so a
changed stream address or name edits the channel instead of replacing it.

Imports and refreshes can skip stream checks. An explicit playlist check
scans all its muxes. Failed services can then be disabled, making the
bouquet remove their channels; untested channels remain visible.

Tvheadend 4.2 has no network bouquet, so there TVHplayer does its work:
``map_channels`` gives each enabled service a channel and deletes the
channels of disabled ones, and the channels of a mux go before the mux.
"""

from __future__ import annotations

import re
import shutil
import sys
import time
import uuid as uuid_module
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from urllib.parse import quote

from .dns_errors import dns_problem
from .errors import PlaylistError, TvhAuthError, TvhConnectionError, TvhError
from .ffmpeg_starter import install_starter
from .playlist import NO_CHANNELS, AccountInfo, SkippedEntry, has_xtream_account, xtream_account, xtream_identity
from .stalker import portal_identity
from .stream_commands import ChannelPlan, _header_args, _quote, ffmpeg_input, tvh_split
from .tvh_admin import SAVE_BATCH

BUILTIN_SERVER_KEY = 'builtin'
# Distro packages and the common Docker images install ffmpeg here. A bare
# name can match ffmpegthumbnailer in Tvheadend's PATH lookup (issue 1632).
REMOTE_FFMPEG = '/usr/bin/ffmpeg'
NO_FFMPEG = 'TVHplayer could not find ffmpeg, which it needs to play imported channels.'
# Also how many streams the server tests at once; each failing one waits max_timeout.
# An Xtream Codes account that allows fewer gets its own limit: a stream over it
# would cut off the oldest, and a viewer takes the place of a test, never the reverse.
MAX_STREAMS = 6
# While channels are added, how often the playlist's channel map is saved. A
# map lost in a crash is found again on the next refresh, by stream address;
# saving it more often made the window stutter on big playlists.
CHECKPOINT_SECONDS = 5
# How often a playlist import reports progress while it adds channels.
PROGRESS_SECONDS = 0.25
CHECK_POLL_SECONDS = 2
# Each poll reads every mux and service of the server. A big playlist is read
# less often: a second between polls for every thousand muxes.
MUXES_PER_POLL_SECOND = 1000
# A Tvheadend without the fork's bouquet fix maps a big playlist's services
# to channels in one go and answers nothing meanwhile: 50000 took 12 minutes.
# A check waits that long for it before it gives up.
BUSY_SERVER_SECONDS = 15 * 60
CHECK_MUX_FIELDS = ('scan_result', 'scan_state', 'name', 'iptv_sname')
CHECK_SERVICE_FIELDS = ('enabled', 'channel')
NOT_WORKING = 'It is not working right now.'
NETWORK_GONE = 'The channels from this playlist are no longer on the server. Import it again.'
_HTTP_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_STATE_ID = re.compile(r'^[0-9a-f]{32}$')

# mpegts_mux_t scan_state and scan_result values.
SCAN_IDLE = 0
SCAN_NONE = 0
SCAN_PASSED = (1, 3)  # OK, OK (partial)

NETWORK_CONF = {
    'service_sid': 1,
    'scan_create': False,
    'skipinitscan': True,
    'idlescan': False,
    'max_streams': MAX_STREAMS,
    # Seconds a source may stay silent. Some streams need 20 s to send their first data.
    'max_timeout': 30,
    'bouquet': True,
    'epgauto_default': True,
}


# '' follows the choice for all playlists in Settings.
UPDATE_SETTINGS, UPDATE_NEVER, UPDATE_START = '', 'never', 'start'
_HOUR = 3600
_UPDATE_SECONDS = {
    '6h': 6 * _HOUR, '12h': 12 * _HOUR, 'daily': 24 * _HOUR, '3d': 3 * 24 * _HOUR, 'weekly': 7 * 24 * _HOUR,
}
# (value, the choice, the same after a comma).
UPDATE_LABELS = (
    (UPDATE_NEVER, 'Never', ''),
    (UPDATE_START, 'When TVHplayer starts', 'updated when TVHplayer starts'),
    ('6h', 'Every 6 hours', 'updated every 6 hours'),
    ('12h', 'Every 12 hours', 'updated every 12 hours'),
    ('daily', 'Every day', 'updated every day'),
    ('3d', 'Every 3 days', 'updated every 3 days'),
    ('weekly', 'Every week', 'updated every week'),
)
UPDATE_CHOICES = tuple(value for value, _label, _words in UPDATE_LABELS)


def clean_updates(value, default):
    """A saved choice, or ``default`` when it is not one."""
    return value if isinstance(value, str) and value in UPDATE_CHOICES else default


ACCOUNT_SECONDS = 24 * 3600
ACCOUNT_SOON_DAYS = 7


def account_is_due(raw: dict, now: float) -> bool:
    """True when the provider should be asked about a saved playlist's account again."""
    last = _seconds(raw.get('account_checked'))
    return has_xtream_account(raw.get('location')) and (last > now or now - last >= ACCOUNT_SECONDS)


def account_state(raw: dict, now: float):
    """``(state, words)`` of a saved playlist's account: 'ended', 'blocked', 'soon', 'active', or '' when unknown."""
    expires = _seconds(raw.get('expires'))
    account = AccountInfo(expires=expires, status=str(raw.get('account_status') or ''))
    try:
        day = time.strftime('%Y-%m-%d', time.localtime(expires)) if expires else ''
    except (OverflowError, OSError, ValueError):
        expires, day = 0, ''
    if account.blocked():
        return 'blocked', 'blocked by the provider'
    if account.ended(now) or (expires and expires <= now and _seconds(raw.get('account_checked')) < expires):
        # Also once the date has passed since the provider was last asked.
        return 'ended', f'expired on {day}' if day and expires <= now else 'expired'
    if not expires:
        return ('active', 'does not expire') if account.status else ('', '')
    if expires <= now:
        # The provider calls it active all the same.
        return 'active', 'active'
    days = int((expires - now) // 86400)
    if 0 <= days < ACCOUNT_SOON_DAYS:
        return 'soon', 'expires today' if days == 0 else 'expires tomorrow' if days == 1 else f'expires in {days} days'
    return 'active', f'expires on {day}'


def update_is_due(raw: dict, started: float, now: float, default: str = UPDATE_NEVER) -> bool:
    """True when a saved playlist should be read again by itself.

    ``raw`` is the saved dict, read as it is: turning it into a PlaylistSource
    copies its whole channel map. ``started`` is when the app started, and
    ``default`` the choice for playlists without their own.
    """
    every = clean_updates(raw.get('update_every'), default)
    last = _seconds(raw.get('last_updated'))
    if every == UPDATE_START:
        return last < started
    if every not in _UPDATE_SECONDS:
        return False
    # A time in the future is from a clock that was wrong.
    return last > now or now - last >= _UPDATE_SECONDS[every]


# An M3U playlist, an Xtream Codes account, or a Stalker portal account.
SOURCE_TYPES = ('m3u', 'xc', 'stalker')


def clean_source_type(value) -> str:
    return value if value in SOURCE_TYPES else 'm3u'


@dataclass
class PlaylistSource:
    """An imported playlist, saved in tvhplayer.conf."""

    name: str
    location: str
    server: str
    network_uuid: str = ''
    muxes: Dict[str, str] = field(default_factory=dict)
    allow_commands: bool = False
    # Channel tag names this playlist's groups created on the server.
    tags: List[str] = field(default_factory=list)
    # Streams the provider account allows at once; 0 when unknown.
    max_streams: int = 0
    # Groups whose channels are added, or None for every group, including
    # groups the playlist gains later. A channel counts as being in its first group.
    chosen_groups: Optional[List[str]] = None
    # Keys of channels left out of the chosen groups.
    left_out: List[str] = field(default_factory=list)
    # One of SOURCE_TYPES. Older saved sources default to M3U.
    source_type: str = 'm3u'
    # Sent while fetching the provider and while ffmpeg opens its streams.
    request_headers: Dict[str, str] = field(default_factory=dict)
    # Latest Tvheadend scan verdict per stable channel key.
    health: Dict[str, dict] = field(default_factory=dict)
    # All statuses are counted, while ``health`` keeps only channels needing attention.
    health_totals: Dict[str, int] = field(default_factory=dict)
    last_checked: float = 0.0
    # When the playlist is read again by itself: one of UPDATE_CHOICES, or UPDATE_SETTINGS.
    update_every: str = UPDATE_SETTINGS
    last_updated: float = 0.0
    # The provider's account, for playlists with one: see core/playlist.AccountInfo.
    expires: float = 0.0
    account_status: str = ''
    account_checked: float = 0.0
    # What the server still has, by name, where SERVER_SETTINGS were edited and it
    # has not been told yet; None when it has them all.
    applied: Optional[dict] = None
    # Names the file that keeps ``muxes`` and ``health`` beside the settings.
    state_id: str = field(default_factory=lambda: uuid_module.uuid4().hex)
    # The ID of the saved server whose login last wrote the channels. Others at the
    # same address may not be allowed to. Empty for the built-in server, or not known.
    login: str = ''

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        muxes = data.get('muxes') if isinstance(data.get('muxes'), dict) else {}
        chosen = data.get('chosen_groups')
        return cls(
            name=str(data.get('name') or ''),
            location=str(data.get('location') or ''),
            server=str(data.get('server') or ''),
            network_uuid=str(data.get('network_uuid') or ''),
            muxes={str(key): str(value) for key, value in muxes.items()},
            allow_commands=bool(data.get('allow_commands')),
            tags=[str(tag) for tag in data.get('tags') or [] if tag],
            max_streams=_count(data.get('max_streams')),
            chosen_groups=[str(group) for group in chosen] if isinstance(chosen, list) else None,
            left_out=[str(key) for key in data.get('left_out') or [] if key],
            source_type=clean_source_type(data.get('source_type')),
            request_headers=normalize_request_headers(data.get('request_headers')),
            health={str(key): value for key, value in (data.get('health') or {}).items() if isinstance(value, dict)}
            if isinstance(data.get('health'), dict) else {},
            health_totals=_health_totals(data.get('health_totals')),
            last_checked=_seconds(data.get('last_checked')),
            update_every=clean_updates(data.get('update_every'), UPDATE_SETTINGS),
            last_updated=_seconds(data.get('last_updated')),
            expires=_seconds(data.get('expires')),
            account_status=str(data.get('account_status') or ''),
            account_checked=_seconds(data.get('account_checked')),
            applied=_applied(data.get('applied')),
            state_id=valid_state_id(data.get('state_id')) or uuid_module.uuid4().hex,
            login=str(data.get('login') or ''),
        )

    def to_dict(self):
        return {
            'name': self.name,
            'location': self.location,
            'server': self.server,
            'network_uuid': self.network_uuid,
            'muxes': dict(self.muxes),
            'allow_commands': self.allow_commands,
            'tags': list(self.tags),
            'max_streams': self.max_streams,
            'chosen_groups': list(self.chosen_groups) if self.chosen_groups is not None else None,
            'left_out': list(self.left_out),
            'source_type': self.source_type,
            'request_headers': dict(self.request_headers),
            'health': dict(self.health),
            'health_totals': dict(self.health_totals),
            'last_checked': self.last_checked,
            'update_every': self.update_every,
            'last_updated': self.last_updated,
            'expires': self.expires,
            'account_status': self.account_status,
            'account_checked': self.account_checked,
            'applied': dict(self.applied) if self.applied is not None else None,
            'state_id': self.state_id,
            'login': self.login,
        }

    def server_settings(self) -> dict:
        """The settings the playlist's channels on the server carry."""
        return {'name': self.name, 'location': self.location, 'request_headers': dict(self.request_headers)}

    def edit(self, name=None, location=None, request_headers=None, update_every=None):
        """Take the user's changes, remembering what the server still has."""
        before = self.server_settings()
        if name is not None:
            self.name = name
        if location is not None:
            self.location = location
        if request_headers is not None:
            self.request_headers = dict(request_headers)
        if update_every is not None:
            self.update_every = update_every
        if self.applied is None and self.server_settings() != before:
            self.applied = before
        elif self.applied == self.server_settings():
            self.applied = None

    def take_account(self, account, now: float):
        """Keep what the provider said of the account."""
        self.expires, self.account_status, self.account_checked = float(account.expires), account.status, now

    def current_fields(self) -> dict:
        """What may change while a worker writes the channels, and must outlast its checkpoints."""
        return dict(self.server_settings(), update_every=self.update_every, applied=self.applied, expires=self.expires,
                    account_status=self.account_status, account_checked=self.account_checked)

    def mark_applied(self, settings: dict):
        """The server has ``settings`` now; anything edited since is still to be sent."""
        self.applied = None if settings == self.server_settings() else dict(settings)

    def stream_limit(self) -> int:
        """The network's max_streams: the account's limit, at most MAX_STREAMS."""
        return min(self.max_streams, MAX_STREAMS) if self.max_streams > 0 else MAX_STREAMS


def _applied(value) -> Optional[dict]:
    if not isinstance(value, dict) or not value.get('location'):
        return None
    return {'name': str(value.get('name') or ''), 'location': str(value['location']),
            'request_headers': normalize_request_headers(value.get('request_headers'))}


def valid_state_id(value) -> str:
    """``value`` when it can name a playlist's state file, else ''."""
    return value if isinstance(value, str) and _STATE_ID.match(value) else ''


def _count(value) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _seconds(value) -> float:
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def normalize_request_headers(value, strict: bool = False) -> Dict[str, str]:
    """Clean provider HTTP headers; in strict mode reject malformed input."""
    if not isinstance(value, dict):
        if strict:
            raise ValueError('headers must be a dictionary')
        return {}
    headers = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            if strict:
                raise ValueError('header names and values must be text')
            continue
        if not _HTTP_HEADER_NAME.match(key) or '\r' in item or '\n' in item:
            if strict:
                raise ValueError('invalid HTTP header')
            continue
        if item.strip():
            headers[key] = item.strip()
    return headers


def _health_totals(value) -> Dict[str, int]:
    if not isinstance(value, dict):
        return {}
    counts = {key: _count(value.get(key)) for key in ('working', 'failed', 'untested', 'checking')}
    return counts if any(counts.values()) else {}


@dataclass
class SyncResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    skipped: List[SkippedEntry] = field(default_factory=list)
    cancelled: bool = False
    guide_failed: bool = False
    # Films and series episodes the playlist lists, which are not imported.
    films: int = 0
    # Channels whose stream passed the server's scan, names of those that failed,
    # and how many the server finished without a verdict.
    working: int = 0
    not_working: List[str] = field(default_factory=list)
    untested: int = 0
    check_stopped: bool = False
    # Whether channels that failed were hidden, or only marked in the list.
    hidden: bool = True


def plan_group(plan: ChannelPlan) -> str:
    """The group a channel is chosen by: its first, or '' when it has none."""
    return plan.groups[0] if plan.groups else ''


def chosen_plans(source: PlaylistSource, plans: List[ChannelPlan]) -> List[ChannelPlan]:
    """The channels of ``plans`` the user chose to add."""
    groups = None if source.chosen_groups is None else set(source.chosen_groups)
    left_out = set(source.left_out)
    return [
        plan for plan in plans
        if plan.key not in left_out and (groups is None or plan_group(plan) in groups)
    ]


def choose_channels(source: PlaylistSource, plans: List[ChannelPlan], keys) -> None:
    """Save that of ``plans`` only those with one of ``keys`` are added.

    With every group kept, groups the playlist gains later are added too;
    otherwise they are left out. New channels in a kept group are added.
    """
    keys = set(keys)
    every = {plan_group(plan) for plan in plans}
    kept = {plan_group(plan) for plan in plans if plan.key in keys}
    source.chosen_groups = None if kept == every else sorted(kept)
    source.left_out = sorted(plan.key for plan in plans if plan.key not in keys and plan_group(plan) in kept)


def server_key(server) -> str:
    """How a playlist source names its server: ``builtin`` or the server URL."""
    if server.get('builtin'):
        return BUILTIN_SERVER_KEY
    return (server.get('url') or '').strip().rstrip('/')


def account_key(server) -> str:
    """How channels, playback and history name the saved server they belong to.

    Two entries at one address have different logins and may see different
    channels, so this is the entry's own ID. ``server_key`` is for what belongs
    to the server itself, whoever logs in: its playlists, tuners and guides.
    """
    if not server.get('builtin') and server.get('id'):
        return f"server:{server['id']}"
    return server_key(server)


def login_key(server):
    """``account_key`` with the address and login used now, which an edit of the entry changes. Not for saving."""
    if server.get('builtin'):
        return BUILTIN_SERVER_KEY
    return (account_key(server), *(server.get(name) or '' for name in ('url', 'username', 'password', 'protocol', 'htsp_port')))


def find_server(servers, server):
    """The place of ``server`` in ``servers``, or None.

    Its ID says which it is. Without one, an entry with the same login is
    taken, or the only entry at its address: never one login of several.
    """
    if server is None:
        return None
    if server.get('id') and not server.get('builtin'):
        for index, entry in enumerate(servers):
            if entry.get('id') == server['id']:
                return index
    login = ('username', 'password', 'protocol', 'htsp_port')
    same = [index for index, entry in enumerate(servers) if server_key(entry) == server_key(server)
            and not (entry.get('id') and server.get('id') and not server.get('builtin'))]
    for fields in (('name', *login), login):
        for index in same:
            if all((servers[index].get(name) or '') == (server.get(name) or '') for name in fields):
                return index
    return same[0] if len(same) == 1 else None


def ffmpeg_for_server(server, which=shutil.which, starter=install_starter) -> str:
    """The ffmpeg Tvheadend should run. The built-in server shares this app's PATH.

    The built-in server runs the app's stand-in, which opens one quality of an HLS stream.
    """
    if server.get('builtin'):
        if sys.platform == 'win32':
            return REMOTE_FFMPEG
        path = which('ffmpeg')
        if not path:
            raise PlaylistError(NO_FFMPEG)
        return starter(path) or path
    return REMOTE_FFMPEG


def retarget_commands(rows, ffmpeg: str, others) -> List[dict]:
    """Mux changes that make commands starting with one of ``others`` run ``ffmpeg`` instead."""
    wanted = 'pipe://' + _quote(ffmpeg) + ' '
    unwanted = ['pipe://' + _quote(other) + ' ' for other in others if other and other != ffmpeg]
    changes = []
    for row in rows:
        url = row.get('iptv_url') or ''
        for prefix in unwanted:
            if row.get('uuid') and url.startswith(prefix):
                changes.append({'uuid': row['uuid'], 'iptv_url': wanted + url[len(prefix):]})
                break
    return changes


def guest_ffmpeg_changes(rows) -> List[dict]:
    """Idempotently migrate app FFmpeg wrappers to the container's executable."""
    changes = []
    for row in rows:
        url = row.get('iptv_url') or ''
        if not row.get('uuid') or not url.startswith('pipe://'):
            continue
        args = tvh_split(url[7:])
        if not args or args[0] == '/usr/bin/ffmpeg':
            continue
        name = args[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
        if name not in ('ffmpeg', 'ffmpeg.exe', 'tvhplayer-ffmpeg'):
            continue
        args[0] = '/usr/bin/ffmpeg'
        changes.append({'uuid': row['uuid'], 'iptv_url': 'pipe://' + ' '.join(_quote(arg) for arg in args)})
    return changes


_HEADER_OPTIONS = ('-user_agent', '-user-agent', '-headers', '-referer')


def provider_changes(
    rows, old_headers, new_headers, old_location: str = '', new_location: str = '', xtream: bool = False,
) -> List[dict]:
    """Mux changes that give saved channels new provider headers or a new Xtream password.

    The stream commands are rewritten in place, so the playlist is not read
    again. A header a channel got from the playlist itself, rather than from
    the provider's defaults, is kept. With ``xtream`` every stream of the
    account goes to ``new_location``'s server and password, which also
    finishes a move to a new server that stopped part way.
    """
    old_headers = dict(old_headers or {})
    new_headers = dict(new_headers or {})
    swap = _password_swap(old_location, new_location)
    account = _xtream_streams(new_location) if xtream else None
    changes = []
    for row in rows:
        url = row.get('iptv_url') or ''
        wrapped = ffmpeg_input(url[7:]) if url.startswith('pipe://') else None
        if not row.get('uuid') or wrapped is None:
            continue
        address, headers = wrapped
        args = tvh_split(url[7:])
        at = args.index('-i')
        if account:
            args[at + 1] = address = _move_stream(address, *account)
        elif swap:
            args[at + 1] = address = address.replace(*swap)
        if address.split(':', 1)[0].lower() in ('http', 'https'):
            own = {key: value for key, value in headers.items() if old_headers.get(key) != value}
            merged = dict(new_headers)
            merged.update(own)
            if merged != headers:
                options, index = [], 1
                while index < at:
                    if args[index] in _HEADER_OPTIONS and index + 1 < at:
                        index += 2
                        continue
                    options.append(args[index])
                    index += 1
                args = [args[0], *options, *_header_args(merged), *args[at:]]
        command = 'pipe://' + ' '.join(_quote(arg) for arg in args)
        if command != url:
            changes.append({'uuid': row['uuid'], 'iptv_url': command})
    return changes


def rename_playlist(admin, source: PlaylistSource) -> None:
    """Give the playlist's network on the server the playlist's name."""
    admin.check_admin()
    if not source.network_uuid or not admin.network_exists(source.network_uuid):
        raise PlaylistError(NETWORK_GONE)
    admin.update_network(source.network_uuid, {'networkname': source.name})


def update_provider(admin, source: PlaylistSource, old_headers, old_location: str) -> int:
    """Give the playlist's channels on the server its new headers or password. Returns how many changed."""
    admin.check_admin()
    if not source.network_uuid or not admin.network_exists(source.network_uuid):
        raise PlaylistError(NETWORK_GONE)
    ours = set(source.muxes.values())
    rows = [
        row for row in admin.list_muxes(source.network_uuid, fields=('uuid', 'iptv_url'))
        if row.get('uuid') in ours
    ]
    changes = provider_changes(
        rows, old_headers, source.request_headers, old_location, source.location,
        xtream=source.source_type == 'xc',
    )
    if changes:
        admin.save(changes)
    return len(changes)


_XTREAM_STREAM = re.compile(r'^(?P<base>https?://.+?)/(?P<kind>live|movie|series)/(?P<user>[^/]+)/[^/]+/(?P<rest>[^/]+)$')


def _xtream_streams(location: str):
    """``(server base, quoted username, quoted password)`` streams of this Xtream account use, or None."""
    base, user, password = xtream_account(location)
    if not base or not user or not password:
        return None
    return base, quote(user, safe=''), quote(password, safe='')


def _move_stream(address: str, base: str, user: str, password: str) -> str:
    """``address`` on the account's current server and password, when it is this account's stream."""
    match = _XTREAM_STREAM.match(address)
    if match is None or match['user'] != user:
        return address
    return f"{base}/{match['kind']}/{user}/{password}/{match['rest']}"


def _password_swap(old_location: str, new_location: str):
    """The ``/user/password/`` part of Xtream stream addresses before and after, or None."""
    old_base, user, old_password = xtream_account(old_location)
    new_base, new_user, new_password = xtream_account(new_location)
    if not user or not old_password or not new_password or old_password == new_password:
        return None
    if old_base != new_base or user != new_user:
        return None
    name = quote(user, safe='')
    return f'/{name}/{quote(old_password, safe="")}/', f'/{name}/{quote(new_password, safe="")}/'


def source_identity(source_type: str, location: str):
    """Stable identity for one provider source; passwords are deliberately excluded."""
    if source_type == 'xc':
        return 'xc', *xtream_identity(location)
    if source_type == 'stalker':
        return 'stalker', *portal_identity(location)
    return 'm3u', (location or '').strip()


def source_key(source: PlaylistSource):
    return source.server, *source_identity(source.source_type, source.location)


def saved_source_key(data):
    """``source_key`` of a saved playlist dict, read without copying its channel map."""
    if not isinstance(data, dict):
        return None
    source_type = clean_source_type(data.get('source_type'))
    return str(data.get('server') or ''), *source_identity(source_type, str(data.get('location') or ''))


def same_source(left: PlaylistSource, right: PlaylistSource) -> bool:
    return source_key(left) == source_key(right)


def find_source(
    sources: List[PlaylistSource], location: str, key: str, source_type: str = 'm3u'
) -> Optional[PlaylistSource]:
    identity = (key, *source_identity(source_type, location))
    for source in sources:
        if source_key(source) == identity:
            return source
    return None


def unique_name(sources: List[PlaylistSource], name: str, key: str) -> str:
    taken = {source.name for source in sources if source.server == key}
    if name not in taken:
        return name
    number = 2
    while f'{name} {number}' in taken:
        number += 1
    return f'{name} {number}'


def _channels(count: int) -> str:
    return '1 channel' if count == 1 else f'{count} channels'


def _failed_fate(result: SyncResult, plural: bool) -> str:
    if result.hidden:
        return 'are hidden' if plural else 'is hidden'
    return 'are marked in the channel list' if plural else 'is marked in the channel list'


def result_message(name: str, result: SyncResult, first_import: bool) -> str:
    if result.cancelled:
        return f'Import stopped. {_channels(result.added)} from {name} were added.'
    failed = len(result.not_working)
    if first_import:
        message = f'Added {_channels(result.added)} from {name}.'
        if failed:
            message += (
                f' 1 {_failed_fate(result, False)} because it is not working.' if failed == 1
                else f' {failed} {_failed_fate(result, True)} because they are not working.'
            )
    elif result.added or result.removed:
        parts = []
        if result.added:
            parts.append(f'{result.added} added')
        if result.removed:
            parts.append(f'{result.removed} removed')
        message = f'Updated the channels from {name}: {", ".join(parts)}.'
    else:
        message = f'The channels from {name} are up to date.'
    if failed and not first_import:
        message += (
            f' 1 channel is not working right now and {_failed_fate(result, False)}.' if failed == 1
            else f' {failed} channels are not working right now and {_failed_fate(result, True)}.'
        )
    if result.check_stopped:
        message += ' Channels that were not checked yet stay in the list.'
    count = sum(1 for entry in result.skipped if entry.reason != NOT_WORKING)
    if count:
        message += ' 1 entry could not be added.' if count == 1 else f' {count} entries could not be added.'
    if result.guide_failed:
        message += ' The program guide could not be loaded.'
    if result.films and first_import:
        message += (
            ' 1 film or series episode was left out' if result.films == 1
            else f' {result.films:,} films and series episodes were left out'
        ) + ' because TVHplayer imports only TV channels.'
    return message


def check_message(name: str, result: SyncResult) -> str:
    """What a check of every channel, started from Settings, found."""
    failed = len(result.not_working)
    untested = result.untested
    if result.check_stopped:
        message = f'Stopped checking the channels from {name}.'
    elif failed or untested:
        message = f'Checked the channels from {name}: {result.working} working.'
    else:
        return f'Checked the channels from {name}: all {result.working} are working.'
    if failed:
        message += (
            f' 1 {_failed_fate(result, False)} because it is not working.' if failed == 1
            else f' {failed} {_failed_fate(result, True)} because they are not working.'
        )
    if untested:
        message += (
            ' 1 could not be tested and stays in the list.' if untested == 1
            else f' {untested} could not be tested and stay in the list.'
        )
    return message


def show_all_channels(admin, source: PlaylistSource) -> int:
    """Show every channel of the playlist again. Returns how many were hidden."""
    if not admin.network_exists(source.network_uuid):
        return 0
    shown = apply_checks(admin, source, hide_failed=False)[3]
    if shown:
        _map_without_bouquet(admin, source)
    return shown


def error_message(exc: Exception, server_name: str, verb: str = 'add') -> str:
    """Plain words for a failed import, removal, check, or show (``verb``)."""
    if isinstance(exc, PlaylistError):
        return str(exc)
    if isinstance(exc, TvhAuthError):
        return (
            f'This account cannot add channels to {server_name}. '
            'Sign in with an administrator account in TV Sources.'
        )
    if isinstance(exc, TvhConnectionError):
        problem = dns_problem(exc)
        if problem:
            return f'Could not reach {server_name}. {problem}'
        return f'Could not reach {server_name}. Check that it is running and that its address is right.'
    return f'{server_name} could not {verb} the channels: {exc}'


MUX_CONF_FIELDS = (
    'enabled', 'iptv_url', 'iptv_sname', 'iptv_muxname', 'channel_number', 'iptv_icon', 'iptv_epgid', 'iptv_tags', 'epg',
)


def mux_conf(plan: ChannelPlan) -> dict:
    return {
        'enabled': 1,
        'iptv_url': plan.url,
        'iptv_sname': plan.name,
        'iptv_muxname': plan.name,
        'channel_number': plan.number or '0',
        'iptv_icon': plan.icon,
        'iptv_epgid': plan.epg_id,
        'iptv_tags': '\n'.join(plan.groups),
        # Over-the-air EPG would re-tune every watched stream twice a day.
        'epg': 0,
    }



def _reuse_xtream_muxes(source: PlaylistSource, plans, rows) -> bool:
    """Keep a renamed XC stream's mux when its old and new keys differ.

    EPG IDs and display names can change between provider mirrors. The
    account's stream ID is a better fallback, but only when it identifies
    exactly one saved mux and one incoming channel. Never cross playlists.
    """
    if source.source_type != 'xc':
        return False
    wanted = {plan.key for plan in plans}
    if not (set(source.muxes) - wanted) or all(plan.key in source.muxes for plan in plans):
        return False

    def stream_id(url):
        address, _headers = _stream_source(url)
        match = _XTREAM_STREAM.match(address)
        if match is None or match['kind'] != 'live':
            return None
        # XC exposes the same numeric ID with .ts or .m3u8 playback.
        number = match['rest'].split('.', 1)[0]
        return number if number.isascii() and number.isdigit() else None

    old_by_id = {}
    new_by_id = {}
    for key, uuid in source.muxes.items():
        ident = stream_id(rows[uuid].get('iptv_url', ''))
        if ident is not None:
            old_by_id.setdefault(ident, []).append(key)
    for plan in plans:
        ident = stream_id(plan.url)
        if ident is not None:
            new_by_id.setdefault(ident, []).append(plan.key)

    moved = {}
    for ident, new_keys in new_by_id.items():
        old_keys = old_by_id.get(ident, [])
        if len(old_keys) != 1 or len(new_keys) != 1:
            continue
        old, new = old_keys[0], new_keys[0]
        if old in wanted or new in source.muxes:
            continue
        source.muxes[new] = source.muxes.pop(old)
        if old in source.health:
            source.health[new] = source.health.pop(old)
        moved[old] = new
    if moved:
        source.left_out = [moved.get(key, key) for key in source.left_out]
    return bool(moved)

def sync_playlist(
    admin,
    source: PlaylistSource,
    plans: List[ChannelPlan],
    skipped=(),
    progress: Optional[Callable[[int, int], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
    checkpoint: Optional[Callable[[], None]] = None,
    check: bool = True,
    hide: bool = True,
    clock: Callable[[], float] = time.monotonic,
) -> SyncResult:
    """Create, update, and remove muxes so the network matches ``plans``.

    With ``check`` a refresh tests the streams whose address changed and
    reads the verdicts the server has; the others keep their last verdict
    until the playlist is checked. With ``hide`` too, channels known not to
    work are hidden, and without it every channel is shown. Without
    ``check`` visibility is left alone and previously queued stream checks
    are cancelled before updating the playlist.
    ``source`` is updated in place. ``checkpoint`` is called whenever its
    mux map changed, so a cancelled or failed import leaves the saved map
    matching the server.
    """
    if not plans:
        raise PlaylistError(NO_CHANNELS)
    progress = progress or (lambda _done, _total: None)
    cancelled = cancelled or (lambda: False)
    checkpoint = checkpoint or (lambda: None)
    result = SyncResult(skipped=list(skipped))

    admin.check_admin()
    refresh = admin.network_exists(source.network_uuid)
    if not refresh:
        conf = dict(NETWORK_CONF, networkname=source.name, max_streams=source.stream_limit())
        source.network_uuid = admin.create_network(conf)
        source.muxes = {}
        checkpoint()
    else:
        # A switched-off network is never scanned and its channels do not play.
        admin.update_network(source.network_uuid, {
            'enabled': True,
            'max_timeout': NETWORK_CONF['max_timeout'],
            'max_streams': source.stream_limit(),
        })
    bouquets = admin.has_network_bouquets(source.network_uuid)

    rows = {
        row['uuid']: row
        for row in admin.list_muxes(source.network_uuid, fields=(*MUX_CONF_FIELDS, 'scan_state'))
        if row.get('uuid')
    }
    known = {key: uuid for key, uuid in source.muxes.items() if uuid in rows}
    if known != source.muxes:
        source.muxes = known
        checkpoint()

    if _reuse_xtream_muxes(source, plans, rows):
        checkpoint()

    # Muxes in this network the saved map lost: an import that stopped before
    # its checkpoint, or an older version that duplicated the playlist. Adopt
    # one per entry by stream address and delete the rest.
    tracked = set(source.muxes.values())
    untracked = {}
    for uuid, row in rows.items():
        if uuid not in tracked:
            untracked.setdefault(row.get('iptv_url') or '', []).append(uuid)
    if untracked:
        for plan in plans:
            if plan.key not in source.muxes:
                spare = untracked.get(mux_conf(plan)['iptv_url'])
                if spare:
                    source.muxes[plan.key] = spare.pop(0)
        leftover = [uuid for uuids in untracked.values() for uuid in uuids]
        if leftover:
            if not bouquets:
                _delete_channels_of(admin, leftover, source.network_uuid)
            admin.delete(leftover)
            result.removed += len(leftover)
        checkpoint()

    if not check:
        # A stopped import/refresh can leave thousands of scans queued on the
        # server. Merely declining to enqueue more does not stop that work.
        pending = [
            {'uuid': uuid, 'scan_state': SCAN_IDLE}
            for uuid in source.muxes.values()
            if rows[uuid].get('scan_state', SCAN_IDLE) != SCAN_IDLE
        ]
        for start in range(0, len(pending), SAVE_BATCH):
            if cancelled():
                result.cancelled = True
                return result
            admin.save(pending[start:start + SAVE_BATCH])

    wanted = {plan.key for plan in plans}
    stale = [key for key in source.muxes if key not in wanted]
    total = len(plans) + len(stale)
    done = 0
    changes = []
    pending_creates = []
    # A new address may work where the old one failed, or fail where it worked.
    retest = []
    created_since_checkpoint = 0
    reported = 0
    last_checkpoint = last_progress = clock()

    def save_changes():
        # A saved address is tested at once: afterwards it matches the
        # playlist, so a later refresh would not test it, even when this
        # one stops or fails before the end.
        if changes:
            admin.save(changes)
            result.updated += len(changes)
            changes.clear()
        if check and retest:
            admin.scan_muxes(retest)
            retest.clear()

    def persist_creates():
        nonlocal created_since_checkpoint, last_checkpoint
        if not created_since_checkpoint:
            return
        checkpoint()
        created_since_checkpoint = 0
        last_checkpoint = clock()

    def flush_creates():
        nonlocal created_since_checkpoint
        while pending_creates:
            batch = pending_creates[:SAVE_BATCH]
            del pending_creates[:SAVE_BATCH]
            try:
                uuids = admin.create_muxes(source.network_uuid, [conf for _plan, conf in batch])
            except Exception:
                # Earlier batches in this flush may already be in source.muxes.
                pending_creates[:0] = batch
                persist_creates()
                raise
            for (plan, _conf), uuid in zip(batch, uuids):
                source.muxes[plan.key] = uuid
            result.added += len(uuids)
            created_since_checkpoint += len(uuids)
            if len(uuids) < len(batch):
                # Keep uncreated plans queued; persist what the server did make
                # before the import stops so the next run does not duplicate them.
                pending_creates[:0] = batch[len(uuids):]
                persist_creates()
                raise TvhError(
                    f'The server created {len(uuids)} of {len(batch)} muxes'
                )

    for plan in plans:
        if cancelled():
            result.cancelled = True
            break
        conf = mux_conf(plan)
        uuid = source.muxes.get(plan.key)
        if uuid:
            if _differs(conf, rows[uuid]):
                changes.append(dict(conf, uuid=uuid))
                if check and _stream_source(conf['iptv_url']) != _stream_source(rows[uuid].get('iptv_url', '')):
                    retest.append(uuid)
        else:
            pending_creates.append((plan, conf))
        done += 1
        now = clock()
        if len(pending_creates) >= SAVE_BATCH:
            flush_creates()
        if created_since_checkpoint and now - last_checkpoint >= CHECKPOINT_SECONDS:
            persist_creates()
        # Flush edits by size even when processing is slow. Report completed
        # work separately: a partial edit batch must not suppress progress
        # while new channels are still queued for create.
        flushed = len(changes) >= SAVE_BATCH
        if flushed:
            flush_creates()
            save_changes()
        due_progress = now - last_progress >= PROGRESS_SECONDS
        # A short playlist on a slow server must not sit at 0 until the end:
        # flush whatever creates are queued when it is time to report.
        if pending_creates and due_progress:
            flush_creates()
        completed = done - len(changes) - len(pending_creates)
        if completed > reported and (flushed or due_progress):
            progress(completed, total)
            last_progress, reported = clock(), completed
    # Plans accepted before cancel still need their create requests sent so the
    # saved map matches the server.
    flush_creates()
    persist_creates()

    save_changes()
    if reported != done:
        progress(done, total)

    if not result.cancelled and stale:
        if not bouquets:
            _delete_channels_of(admin, [source.muxes[key] for key in stale], source.network_uuid)
        admin.delete([source.muxes[key] for key in stale])
        for key in stale:
            del source.muxes[key]
        result.removed += len(stale)
        checkpoint()
        progress(total, total)

    tags = set(source.tags)
    for plan in plans:
        tags.update(plan.groups)
    source.tags = sorted(tags)
    source.health = {key: value for key, value in source.health.items() if key in source.muxes}
    if not check:
        _reconcile_health_totals(source)
    checkpoint()
    if check:
        # Hide channels already known not to work before the bouquet maps them.
        apply_checks(admin, source, hide_failed=hide)
    if bouquets:
        admin.map_network_bouquet(source.network_uuid)
        if refresh:
            admin.delete_orphan_channels(source.network_uuid)
    else:
        map_channels(admin, source)
    return result


def map_channels(admin, source: PlaylistSource) -> int:
    """Do the network bouquet's work on a server without one (Tvheadend 4.2).

    Each enabled service gets a channel, which takes its name, number and
    icon from the service, and tags named after the mux's groups. A channel
    whose services are all disabled is deleted. Returns how many channels
    were added or deleted.
    """
    muxes = {row['uuid']: row for row in admin.list_muxes(source.network_uuid, fields=('iptv_tags',))}
    services = admin.list_services(muxes, fields=('enabled',), network_uuid=source.network_uuid)
    ours = {row['uuid'] for row in services}
    enabled = {row['uuid'] for row in services if row.get('enabled')}
    mapped = set()
    unwanted = []
    for channel in admin.list_channels():
        linked = set(channel.get('services') or [])
        if not linked & ours:
            continue
        mapped |= linked
        # A channel the user also gave another service stays.
        if linked <= ours and not linked & enabled:
            unwanted.append(channel['uuid'])
    admin.delete(unwanted)

    # Tvheadend matches tag names without regard to case.
    tags = {}
    for row in admin.list_channel_tags():
        tags.setdefault((row.get('name') or '').lower(), row.get('uuid'))
    added = 0
    for service in services:
        if service['uuid'] in mapped or service['uuid'] not in enabled:
            continue
        mux = muxes.get(service.get('multiplex_uuid')) or {}
        tag_uuids = []
        for name in (mux.get('iptv_tags') or '').split('\n'):
            name = name.strip()
            if not name:
                continue
            if not tags.get(name.lower()):
                tags[name.lower()] = admin.create_channel_tag({'name': name, 'enabled': True})
            tag_uuids.append(tags[name.lower()])
        admin.create_channel({'enabled': True, 'services': [service['uuid']], 'tags': tag_uuids})
        added += 1
    return added + len(unwanted)


def _map_without_bouquet(admin, source: PlaylistSource) -> None:
    if not admin.has_network_bouquets(source.network_uuid):
        map_channels(admin, source)


def _delete_channels_of(admin, mux_uuids, network_uuid='') -> None:
    """Delete the channels of these muxes, which Tvheadend 4.2 keeps without a stream."""
    services = {
        row['uuid'] for row in admin.list_services(set(mux_uuids), fields=('enabled',), network_uuid=network_uuid)
    }
    if services:
        admin.delete([
            row['uuid'] for row in admin.list_channels()
            if row.get('services') and set(row['services']) <= services
        ])


def apply_checks(admin, source: PlaylistSource, hide_failed: bool = True):
    """Hide channels whose stream failed the server's scan and show the rest.

    A mux not scanned yet is shown; one being scanned again follows its last
    verdict until the new one arrives. Without ``hide_failed`` every channel
    is shown. Returns (checked, total, names that failed, number of channels
    shown or hidden, number checked without a verdict). A mux the server is
    done with but never scanned, such as a disabled one, counts as checked
    without a verdict.
    """
    ours = set(source.muxes.values())
    rows = [
        row for row in admin.list_muxes(source.network_uuid, fields=CHECK_MUX_FIELDS)
        if row.get('uuid') in ours
    ]
    services = admin.list_services(
        [row['uuid'] for row in rows], fields=CHECK_SERVICE_FIELDS, network_uuid=source.network_uuid,
    )
    channels = {}
    for service in services:
        channels.setdefault(service.get('multiplex_uuid'), []).extend(
            str(uuid) for uuid in service.get('channel') or [] if uuid
        )
    _update_health(source, rows, channels)
    wanted = {}
    checked = 0
    untested = 0
    failed = []
    for row in rows:
        result = row.get('scan_result', SCAN_NONE)
        dead = result not in SCAN_PASSED and result != SCAN_NONE
        wanted[row['uuid']] = not (dead and hide_failed)
        if row.get('scan_state', SCAN_IDLE) != SCAN_IDLE:
            continue
        checked += 1
        if dead:
            failed.append(row.get('name') or row.get('iptv_sname') or '')
        elif result == SCAN_NONE:
            untested += 1
    changes = []
    for service in services:
        want = wanted.get(service.get('multiplex_uuid'))
        if want is not None and bool(service.get('enabled')) != want:
            changes.append({'uuid': service['uuid'], 'enabled': want})
    if changes:
        admin.save(changes)
    return checked, len(rows), failed, len(changes), untested


def health_counts(source: PlaylistSource) -> Dict[str, int]:
    """Counts of the persisted stream-check states for display."""
    counts = {'working': 0, 'failed': 0, 'untested': 0, 'checking': 0}
    if source.health_totals:
        counts.update({key: _count(value) for key, value in source.health_totals.items() if key in counts})
        return counts
    for item in source.health.values():
        status = item.get('status')
        if status in counts:
            counts[status] += 1
    return counts


def _update_health(source: PlaylistSource, rows, channels=None) -> None:
    """Save each entry's verdict; ``channels`` maps a mux to the channels it feeds."""
    channels = channels or {}
    now = time.time()
    key_for_uuid = {uuid: key for key, uuid in source.muxes.items()}
    health = {}
    counts = {'working': 0, 'failed': 0, 'untested': 0, 'checking': 0}
    for row in rows:
        key = key_for_uuid.get(row.get('uuid'))
        if not key:
            continue
        result = row.get('scan_result', SCAN_NONE)
        status = _status_of(row)
        counts[status] += 1
        # Healthy rows are represented by the aggregate. This keeps the config
        # small even for providers with hundreds of thousands of channels.
        if status in ('failed', 'untested'):
            health[key] = {
                'name': row.get('name') or row.get('iptv_sname') or key,
                'status': status,
                'scan_result': result,
                'checked': now,
            }
            if status == 'failed' and channels.get(row.get('uuid')):
                health[key]['channels'] = channels[row['uuid']]
    source.health = health
    source.health_totals = counts
    if rows and not counts['checking']:
        source.last_checked = now


def _reconcile_health_totals(source: PlaylistSource) -> None:
    """Keep aggregates honest when a sync deliberately skips server checks."""
    failed = sum(item.get('status') == 'failed' for item in source.health.values())
    detailed_untested = sum(item.get('status') == 'untested' for item in source.health.values())
    remaining = max(len(source.muxes) - failed - detailed_untested, 0)
    previous_working = _count(source.health_totals.get('working'))
    working = min(previous_working, remaining)
    source.health_totals = {
        'working': working,
        'failed': failed,
        'untested': detailed_untested + remaining - working,
        'checking': 0,
    }


def wait_for_checks(
    admin,
    source: PlaylistSource,
    result: SyncResult,
    progress: Optional[Callable[[int, int], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
    changed: Optional[Callable[[], None]] = None,
    sleep=time.sleep,
    hide: Callable[[], bool] = lambda: True,
    verdicts: Optional[Callable[[], None]] = None,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Apply scan verdicts as the server finishes them, until every mux is checked.

    ``changed`` is called whenever channels were shown or hidden, and
    ``verdicts`` whenever the server finished more of them. ``hide`` says,
    each round, whether channels that fail are hidden or only marked.
    A server that does not answer is asked again, for BUSY_SERVER_SECONDS.
    """
    progress = progress or (lambda _done, _total: None)
    cancelled = cancelled or (lambda: False)
    changed = changed or (lambda: None)
    verdicts = verdicts or (lambda: None)
    seen = -1
    silent_since = None
    checked = total = untested = 0
    failed = []
    hidden = bool(hide())
    while True:
        hidden = bool(hide())
        try:
            checked, total, failed, shown_or_hidden, untested = apply_checks(admin, source, hide_failed=hidden)
            if shown_or_hidden:
                _map_without_bouquet(admin, source)
        except TvhConnectionError:
            now = clock()
            silent_since = now if silent_since is None else silent_since
            if cancelled():
                break
            if now - silent_since >= BUSY_SERVER_SECONDS:
                raise
            waited = 0
            while waited < CHECK_POLL_SECONDS * 5 and not cancelled():
                sleep(CHECK_POLL_SECONDS)
                waited += CHECK_POLL_SECONDS
            continue
        silent_since = None
        if shown_or_hidden:
            changed()
        if checked != seen:
            verdicts()
        seen = checked
        progress(checked, total)
        if checked >= total or cancelled():
            break
        waited = 0
        while waited < max(CHECK_POLL_SECONDS, total / MUXES_PER_POLL_SECOND) and not cancelled():
            sleep(CHECK_POLL_SECONDS)
            waited += CHECK_POLL_SECONDS
    result.check_stopped = checked < total or silent_since is not None
    result.hidden = hidden
    result.working = checked - len(failed) - untested
    result.not_working = failed
    result.untested = untested
    result.skipped.extend(SkippedEntry(name, NOT_WORKING) for name in failed)


def _status_of(row) -> str:
    state = row.get('scan_state', SCAN_IDLE)
    result = row.get('scan_result', SCAN_NONE)
    if state != SCAN_IDLE:
        return 'checking'
    if result in SCAN_PASSED:
        return 'working'
    return 'untested' if result == SCAN_NONE else 'failed'


def failed_channels(playlists, server: str) -> Dict[str, tuple]:
    """Channel uuid -> (playlist location, entry key) for every entry the server's test failed.

    Reads the saved playlist dicts as they are, so it costs no more than
    the failures it finds.
    """
    found = {}
    for raw in playlists or []:
        if not isinstance(raw, dict) or raw.get('server') != server:
            continue
        for key, item in (raw.get('health') or {}).items():
            if isinstance(item, dict) and item.get('status') == 'failed':
                for uuid in item.get('channels') or []:
                    found[str(uuid)] = (raw.get('location') or '', str(key))
    return found


def retest_entry(
    admin,
    source: PlaylistSource,
    key: str,
    hide: bool = False,
    channel: str = '',
    cancelled: Optional[Callable[[], bool]] = None,
    sleep=time.sleep,
    timeout: float = 0,
) -> str:
    """Have the server test one entry's stream again and save the verdict.

    Returns 'working', 'failed', 'untested', or 'checking' when it ran out of
    time. ``channel`` is the channel the user picked, kept with a failure.
    With ``hide`` a failure is hidden and a pass shown.
    """
    cancelled = cancelled or (lambda: False)
    uuid = source.muxes.get(key)
    if not uuid or not admin.network_exists(source.network_uuid):
        raise PlaylistError(NETWORK_GONE)
    # The server declines to scan the muxes of a switched-off network.
    admin.update_network(source.network_uuid, {'enabled': True})
    admin.scan_muxes([uuid])
    timeout = timeout or NETWORK_CONF['max_timeout'] * 2 + 30
    deadline = time.monotonic() + timeout
    row = {}
    while True:
        sleep(1)
        row = admin.mux_state(uuid)
        if not row:
            raise PlaylistError(NETWORK_GONE)
        status = _status_of(row)
        if status != 'checking' or cancelled() or time.monotonic() >= deadline:
            break
    if status == 'checking':
        return status
    previous = source.health.get(key) or {}
    old = previous.get('status') or 'working'
    if status in ('failed', 'untested'):
        item = {
            'name': row.get('name') or row.get('iptv_sname') or previous.get('name') or key,
            'status': status,
            'scan_result': row.get('scan_result', SCAN_NONE),
            'checked': time.time(),
        }
        channels = list(previous.get('channels') or ([channel] if channel else []))
        if status == 'failed' and channels:
            item['channels'] = channels
        source.health[key] = item
    else:
        source.health.pop(key, None)
    if source.health_totals and old != status:
        totals = dict(source.health_totals)
        totals[old] = max(_count(totals.get(old)) - 1, 0)
        totals[status] = _count(totals.get(status)) + 1
        source.health_totals = totals
    if hide:
        want = status != 'failed'
        changes = [
            {'uuid': service['uuid'], 'enabled': want}
            for service in admin.list_services([uuid], fields=('enabled',))
            if bool(service.get('enabled')) != want
        ]
        if changes:
            admin.save(changes)
            _map_without_bouquet(admin, source)
    return status


def remove_playlist(admin, source: PlaylistSource) -> None:
    """Delete the playlist's network, its channels, and tags no other channel uses."""
    if admin.network_exists(source.network_uuid):
        if not admin.has_network_bouquets(source.network_uuid):
            _delete_channels_of(
                admin, [row['uuid'] for row in admin.list_muxes(source.network_uuid, fields=('uuid',))],
                source.network_uuid,
            )
        admin.delete_network(source.network_uuid)
    admin.delete_unused_tags(source.tags)
    source.network_uuid = ''
    source.muxes = {}
    source.tags = []


def _stream_source(url) -> tuple:
    """What a mux plays: the input of an ffmpeg wrapper, which also names the channel, else the address."""
    url = str(url or '')
    wrapped = ffmpeg_input(url[7:]) if url.startswith('pipe://') else None
    if wrapped is None:
        return url, ()
    address, headers = wrapped
    return address, tuple(sorted(headers.items()))


def _differs(conf: dict, row: dict) -> bool:
    for key, value in conf.items():
        if _normal(value) != _normal(row.get(key, '')):
            return True
    return False


def _normal(value) -> str:
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)
