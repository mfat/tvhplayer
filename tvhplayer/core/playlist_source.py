"""A saved playlist, Xtream Codes account or portal: its settings, identity and updates. No Qt imports.

Both the playlists this app reads itself and those imported into a Tvheadend
server are saved this way. Nothing here talks to a server; ``playlist_sync``
does, and keeps what it needs to know in the fields for it.
"""

from __future__ import annotations

import re
import time
import uuid as uuid_module
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .playlist import AccountInfo, has_xtream_account, xtream_identity
from .stalker import portal_identity

# Also how many streams the server tests at once; each failing one waits max_timeout.
# An Xtream Codes account that allows fewer gets its own limit: a stream over it
# would cut off the oldest, and a viewer takes the place of a test, never the reverse.
MAX_STREAMS = 6
_HTTP_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_STATE_ID = re.compile(r'^[0-9a-f]{32}$')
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


class JobAction:
    """What a job does with a playlist imported to a server."""

    SYNC = 'add'
    REMOVE = 'remove'
    CHECK = 'check'
    SHOW = 'show'
    SAVE = 'update'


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
    # Whether a source the app plays by itself lists its movies and its series.
    movies: bool = True
    series: bool = True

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
            movies=data.get('movies') is not False,
            series=data.get('series') is not False,
        )

    def to_dict(self):
        data = {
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
        # Written only where the user turned one off, so that settings without them stay as they were.
        for name in ('movies', 'series'):
            if not getattr(self, name):
                data[name] = False
        return data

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


@dataclass
class ChannelPlan:
    """One mux to write. ``key`` matches the same entry on the next refresh."""

    key: str
    name: str
    url: str
    number: str = ''
    icon: str = ''
    epg_id: str = ''
    groups: List[str] = field(default_factory=list)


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
