"""Read M3U playlists and Xtream Codes accounts. No Qt imports, and nothing of Tvheadend.

The reader takes the Kodi IPTV Simple dialect, which is what real playlists
use. ``stream_commands`` makes the entries into channels for a Tvheadend server.
"""

from __future__ import annotations

import codecs
import json
import os
import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import url2pathname

import requests

from . import features
from .dns_errors import dns_problem
from .errors import PlaylistError
from .proxy import configure_session

NOT_A_PLAYLIST = 'This file is not a TV playlist.'
NO_CHANNELS = 'This playlist has no channels TVHplayer can add.'
DOWNLOAD_FAILED = 'Could not download the playlist. Check the address and your internet connection.'
XTREAM_AUTH_FAILED = 'The Xtream Codes server did not accept the username or password.'
ACCOUNT_ENDED = 'This subscription has expired. Renew it with your provider, then refresh the playlist.'
ACCOUNT_BLOCKED = 'The provider has blocked this account. Contact your provider.'
FILE_FAILED = 'Could not open the playlist file.'
TOO_LARGE = 'This playlist is too large to import.'
STOPPED = 'Import stopped.'
ONLY_FILMS = 'This playlist has only movies and series, and TVHplayer imports only TV channels.'
LEFT_OUT_WHY = ('TVHeadend imports live channels only. '
                'Add this playlist as a source in TVHplayer to watch movies and series.')
ONLY_MEDIA = f'This playlist has only movies and series. {LEFT_OUT_WHY}'

# What an entry is. A channel goes on until it is stopped; a movie or an episode has an end.
LIVE, MOVIE, EPISODE = 'live', 'movie', 'episode'

MAX_PLAYLIST_BYTES = 256 * 1024 * 1024
# A direct source is read from disk a piece at a time. A million streams of an
# Xtream account are some 300 MB of JSON.
MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024
_JSON_CHUNK = 1024 * 1024
# No channel is described in more than this; a broken reply is given up on here.
_MAX_JSON_ITEM = 16 * _JSON_CHUNK
DOWNLOAD_TIMEOUT = 30
# File and path stems that say nothing about the playlist; the host names it instead.
_GENERIC_STEMS = {'', 'playlist', 'index', 'get', 'channels', 'list', 'tv', 'iptv', 'live', 'm3u', 'm3u8', 'playlist_m3u'}


_ATTRIBUTE = re.compile(r'''([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"',]+))''')
_CHANNEL_NUMBER = re.compile(r'^\d+(\.\d+)?$')
# Xtream Codes servers list films and series episodes as /movie/<user>/<pass>/<id>.<ext>.
# As a channel a film always starts from the beginning and Tvheadend restarts it when
# it ends, and a large server lists hundreds of thousands of them: each would be a mux,
# service, and channel the server opens once to scan. Nothing else says what an entry
# is: a group called Movies, a length or an .mp4 at the end is also had by channels.
_VOD_PATH = re.compile(r'^/(movie|series)/[^/]+/[^/]+/[^/]+$')
_HEADER_NAMES = {
    'user-agent': 'User-Agent',
    'referer': 'Referer',
    'referrer': 'Referer',
    'origin': 'Origin',
    'cookie': 'Cookie',
}
_VLC_HEADERS = {
    'http-user-agent': 'User-Agent',
    'http-referrer': 'Referer',
    'http-referer': 'Referer',
    'http-origin': 'Origin',
    'http-cookie': 'Cookie',
}
_EXTINF_STOP = re.compile('[,"\']')
_EXTINF_LENGTH = re.compile(r'\s*(\d+(?:\.\d+)?)(?=[\s,]|$)')


@dataclass
class PlaylistEntry:
    name: str
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    groups: List[str] = field(default_factory=list)
    attrs: Dict[str, str] = field(default_factory=dict)
    # LIVE, MOVIE or EPISODE. Always LIVE where movies and series are left out.
    kind: str = LIVE
    # Seconds the playlist says it lasts, or 0: a channel's is -1, and most lists say that of everything.
    duration: int = 0


@dataclass
class AccountInfo:
    """What an Xtream Codes provider says of an account."""

    # Streams at once; 0 when unknown.
    max_connections: int = 0
    # Seconds since the epoch; 0 for no end, or when unknown.
    expires: int = 0
    # As the provider puts it: active, expired, banned, disabled, or nothing.
    status: str = ''

    def ended(self, now: Optional[float] = None) -> bool:
        # The provider's word counts more than its date: this computer's clock may be wrong.
        if self.status:
            return self.status == 'expired'
        return bool(self.expires) and self.expires <= (time.time() if now is None else now)

    def blocked(self) -> bool:
        return self.status in ('banned', 'disabled')


class AccountError(PlaylistError):
    """The provider's account has ended or was blocked; ``account`` says which."""

    def __init__(self, account):
        super().__init__(ACCOUNT_BLOCKED if account.blocked() else ACCOUNT_ENDED)
        self.account = account


@dataclass
class Playlist:
    entries: List[PlaylistEntry]
    guide_url: str = ''
    # Films and series episodes left out; see _VOD_PATH.
    films: int = 0
    # Those read as entries of their own instead: then nothing is left out.
    movies: int = 0
    episodes: int = 0
    # Provider account limit, when its API reports one. Zero means unknown.
    max_connections: int = 0
    account: Optional[AccountInfo] = None


@dataclass
class SkippedEntry:
    name: str
    reason: str


def decode_playlist(data: bytes) -> str:
    """UTF-8, with or without a BOM, falling back to Latin-1."""
    if data.startswith(b'\xef\xbb\xbf'):
        data = data[3:]
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('latin-1')


def is_web_address(location: str) -> bool:
    return (location or '').strip().lower().startswith(('http://', 'https://'))


def _file_path(location: str) -> str:
    """The local path of a ``file://`` address.

    On Windows ``file:///C:/list.m3u`` is ``C:\\list.m3u``, and a host
    names a network share.
    """
    parts = urlsplit(location)
    path = parts.path
    if parts.netloc and parts.netloc.lower() != 'localhost':
        path = '//' + parts.netloc + path
    return url2pathname(path)


def load_playlist(
    location: str,
    cancelled: Optional[Callable[[], bool]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Playlist:
    """Download or read a playlist and parse it. Raises ``PlaylistError``.

    ``cancelled`` is asked between downloaded chunks; a large playlist can take
    minutes to download, and the app waits for this when it quits.
    """
    data = _playlist_bytes(location, cancelled, headers)
    playlist = parse_playlist(decode_playlist(data))
    _apply_provider_headers(playlist, headers)
    return playlist


def _playlist_bytes(location, cancelled, headers):
    location = (location or '').strip()
    if is_web_address(location):
        data = _download(location, cancelled or (lambda: False), headers)
    else:
        path = _file_path(location) if location.lower().startswith('file://') else location
        try:
            with open(path, 'rb') as handle:
                data = handle.read(MAX_PLAYLIST_BYTES + 1)
        except OSError as exc:
            raise PlaylistError(FILE_FAILED) from exc
        if len(data) > MAX_PLAYLIST_BYTES:
            raise PlaylistError(TOO_LARGE)
    return data


@dataclass
class SourceFile:
    """A direct source's list on disk, complete, so nothing waits for a network while a database is written."""

    path: str
    # The file is ours to delete.
    temporary: bool = False
    categories: Dict[str, str] = field(default_factory=dict)
    account: Optional[AccountInfo] = None
    guide_url: str = ''

    def close(self):
        if self.temporary:
            try:
                os.unlink(self.path)
            except OSError:
                pass


def fetch_source(source, part, cancelled, portals=None) -> SourceFile:
    """Get a direct source's channel list. A download is saved as ``part``.

    ``portals`` is the ``PortalHelper`` with the session of a portal's account.
    """
    if source.source_type == 'stalker':
        return _fetch_portal(source, part, cancelled, portals)
    if source.source_type == 'xc':
        return _fetch_xtream(source, part, cancelled)
    location = (source.location or '').strip()
    if not is_web_address(location):
        path = _file_path(location) if location.lower().startswith('file://') else location
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            raise PlaylistError(FILE_FAILED) from exc
        if size > MAX_SOURCE_BYTES:
            raise PlaylistError(TOO_LARGE)
        return SourceFile(path)
    with requests.Session() as session:
        configure_session(session, location)
        session.headers.update(dict(source.request_headers or {}))
        return _saved(session, location, None, part, cancelled)


def _fetch_xtream(source, part, cancelled):
    base, username, password = xtream_account(source.location)
    if not base or not username or not password:
        raise PlaylistError('Enter a valid Xtream Codes server, username, and password.')
    auth = {'username': username, 'password': password}
    api_url = f'{base}/player_api.php'
    with requests.Session() as session:
        configure_session(session, api_url)
        session.headers.update(dict(source.request_headers or {}))
        info = _xtream_login(session, api_url, auth, cancelled)
        categories = _category_names(
            _xtream_json(session, api_url, dict(auth, action='get_live_categories'), cancelled))
        saved = _saved(session, api_url, dict(auth, action='get_live_streams'), part, cancelled)
    saved.categories, saved.account = categories, info
    return saved


def _private_file(path):
    """The list can hold passwords, so only this user may read it."""
    return os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0), 0o600), 'wb')


def _fetch_portal(source, part, cancelled, portals):
    from .stalker import PORTAL_LINK, load_portal

    if portals is None:
        raise PlaylistError(DOWNLOAD_FAILED)
    # The command is kept, since the address made from it ends within seconds.
    found = load_portal(portals.portal(source.location), lambda cmd: PORTAL_LINK + cmd, source.state_id, cancelled)
    saved = SourceFile(str(part), temporary=True, guide_url=found.guide_url,
                       account=AccountInfo(found.max_connections))
    try:
        with _private_file(part) as out:
            out.write(b'[')
            for number, entry in enumerate(found.entries):
                out.write(b',' * bool(number) + json.dumps([entry.name, entry.url, entry.groups, entry.attrs]).encode())
            out.write(b']')
    except BaseException:
        saved.close()
        raise
    return saved


def _saved(session, url, params, part, cancelled):
    saved = SourceFile(str(part), temporary=True)
    try:
        with _private_file(part) as out:
            size = 0
            for chunk in _chunks(session, url, params, cancelled):
                size += len(chunk)
                if size > MAX_SOURCE_BYTES:
                    raise PlaylistError(TOO_LARGE)
                out.write(chunk)
    except BaseException:
        saved.close()
        raise
    return saved


def read_source(source, saved, playlist, cancelled, media=False):
    """Yield the entries of a fetched source. ``playlist`` takes the guide address in its first line.

    With ``media`` the movies and episodes of a playlist file are entries too, each with its kind.
    """
    try:
        if source.source_type == 'xc':
            yield from _xtream_entries(iter_json_array(saved.path, cancelled), saved.categories, cancelled)
        elif source.source_type == 'stalker':
            for name, url, groups, attrs in iter_json_array(saved.path, cancelled):
                yield PlaylistEntry(name, url, groups=groups, attrs=attrs)
        else:
            yield from _file_entries(saved.path, source.request_headers, playlist, cancelled, media)
    except UnicodeDecodeError as exc:
        # The file was changed by another program meanwhile.
        raise PlaylistError(FILE_FAILED) from exc


def _file_entries(path, headers, playlist, cancelled, media=False):
    try:
        with open(path, 'rb') as handle:
            # Check the encoding first. The normal reader also falls back to
            # Latin-1 for the entire file if even one line is invalid.
            encoding = _encoding(handle, cancelled)
        with open(path, encoding=encoding, newline=None) as lines:
            header = next((line for line in lines if line.strip()), '').strip()
            if not header.upper().startswith('#EXTM3U'):
                raise PlaylistError(NOT_A_PLAYLIST)
            playlist.guide_url = _header_guide(header)
            for entry in _entries(lines, playlist, cancelled, media):
                if headers:
                    entry.headers = {**headers, **entry.headers}
                yield entry
    except OSError as exc:
        raise PlaylistError(FILE_FAILED) from exc


def _encoding(handle, cancelled):
    decoder = codecs.getincrementaldecoder('utf-8')()
    try:
        while True:
            if cancelled():
                raise PlaylistError(STOPPED)
            chunk = handle.read(65536)
            decoder.decode(chunk, final=not chunk)
            if not chunk:
                return 'utf-8-sig'
    except UnicodeDecodeError:
        return 'latin-1'


def iter_json_array(path, cancelled):
    """Yield the items of the JSON list in a file, without holding the list."""
    decode = json.JSONDecoder().raw_decode
    space = re.compile(r'[ \t\r\n]*')
    with open(path, encoding='utf-8-sig', errors='replace') as handle:
        text, at, ended, opened, separated = '', 0, False, False, True
        while True:
            at = space.match(text, at).end()
            item = None
            if at < len(text):
                if not opened:
                    if text[at] != '[':
                        raise PlaylistError(DOWNLOAD_FAILED)
                    opened, at = True, at + 1
                    continue
                if text[at] == ']':
                    return
                if text[at] == ',' and not separated:
                    separated, at = True, at + 1
                    continue
                if not separated:
                    raise PlaylistError(DOWNLOAD_FAILED)
                try:
                    item, end = decode(text, at)
                except ValueError:
                    end = len(text)
                # A number cut by the end of the piece reads as a shorter one.
                if text[(at_next := space.match(text, end).end()):at_next + 1] in (',', ']'):
                    separated, at = False, end
                    yield item
                    continue
            if ended or len(text) - at > _MAX_JSON_ITEM:
                raise PlaylistError(DOWNLOAD_FAILED)
            if cancelled():
                raise PlaylistError(STOPPED)
            more = handle.read(_JSON_CHUNK)
            ended = not more
            text, at = text[at:] + more, 0


def xtream_live_prefix(location: str) -> str:
    """Shared by direct playback and the TVHeadend playlist importer."""
    base, user, password = xtream_account(location)
    if not base or not user or not password:
        raise PlaylistError('Enter a valid Xtream Codes server, username, and password.')
    return f'{base}/live/{quote(user, safe="")}/{quote(password, safe="")}/'


def load_xtream(
    location: str,
    cancelled: Optional[Callable[[], bool]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Playlist:
    """Read live channels with full stream addresses for TVHeadend imports."""
    cancelled = cancelled or (lambda: False)
    info, streams, categories = _xtream_data(location, cancelled, headers)
    entries = list(_xtream_entries(streams, categories, cancelled, xtream_live_prefix(location), headers))
    if not entries:
        raise PlaylistError(NO_CHANNELS)
    return Playlist(entries, guide_url=xtream_guide_url(location),
                    max_connections=info.max_connections if info is not None else 0, account=info)


def _xtream_data(location, cancelled, headers):
    base, username, password = xtream_account(location)
    if not base or not username or not password:
        raise PlaylistError('Enter a valid Xtream Codes server, username, and password.')
    auth = {'username': username, 'password': password}
    api_url = f'{base}/player_api.php'
    with requests.Session() as session:
        configure_session(session, api_url)
        session.headers.update(dict(headers or {}))
        info = _xtream_login(session, api_url, auth, cancelled)
        categories = _xtream_json(session, api_url, dict(auth, action='get_live_categories'), cancelled)
        streams = _xtream_json(session, api_url, dict(auth, action='get_live_streams'), cancelled)

    if not isinstance(streams, list):
        raise PlaylistError(DOWNLOAD_FAILED)
    return info, streams, _category_names(categories)


def _xtream_login(session, api_url, auth, cancelled):
    account = _xtream_json(session, api_url, auth, cancelled)
    user_info = account.get('user_info') if isinstance(account, dict) else None
    if isinstance(user_info, dict) and 'auth' in user_info and str(user_info.get('auth')).lower() in ('0', 'false'):
        raise PlaylistError(XTREAM_AUTH_FAILED)
    info = account_info(account)
    if info is not None and (info.ended() or info.blocked()):
        # An ended account lists no channels, or one that says to renew.
        raise AccountError(info)
    return info


def _category_names(categories):
    return {
        str(row.get('category_id')): str(row.get('category_name') or '').strip()
        for row in (categories if isinstance(categories, list) else []) if isinstance(row, dict)
    }


def _xtream_entries(streams, category_names, cancelled, prefix='', headers=None):
    """Direct catalogs need only a filename. Playback supplies the account and headers."""
    for row in streams:
        if cancelled():
            raise PlaylistError(STOPPED)
        if not isinstance(row, dict) or not row.get('stream_id'):
            continue
        stream_id = str(row['stream_id'])
        name = str(row.get('name') or stream_id).strip()
        extension = re.sub(r'[^A-Za-z0-9]', '', str(row.get('container_extension') or 'ts')) or 'ts'
        url = f'{prefix}{quote(stream_id, safe="")}.{extension}'
        attrs = {
            'tvg-id': str(row.get('epg_channel_id') or '').strip(),
            'tvg-logo': str(row.get('stream_icon') or '').strip(),
            'tvg-chno': str(row.get('num') or '').strip(),
        }
        group = category_names.get(str(row.get('category_id')), '')
        yield PlaylistEntry(name, url, dict(headers or {}), [group] if group else [], attrs)


def xtream_guide_url(location: str) -> str:
    """The program guide of an Xtream Codes account, or an empty string."""
    base, username, password = xtream_account(location)
    if not base or not username or not password:
        return ''
    return f'{base}/xmltv.php?{urlencode({"username": username, "password": password})}'


def xtream_playlist_url(server: str, username: str, password: str) -> str:
    """Canonical saved XC account address, compatible with older ``get.php`` handling."""
    text = (server or '').strip().rstrip('/')
    if '://' not in text:
        text = f'http://{text}'
    parts = urlsplit(text)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return ''
    base_path = parts.path.rstrip('/')
    for suffix in ('/get.php', '/player_api.php'):
        if base_path.endswith(suffix):
            base_path = base_path[:-len(suffix)]
    path = f'{base_path}/get.php'
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode({
        'username': (username or '').strip(), 'password': password or '',
    }), ''))


def xtream_account(location: str) -> Tuple[str, str, str]:
    """``(server base, username, password)`` from a saved XC playlist URL."""
    parts = urlsplit((location or '').strip())
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return '', '', ''
    query = parse_qs(parts.query)
    username = query.get('username', [''])[0]
    password = query.get('password', [''])[0]
    path = parts.path.rstrip('/')
    for suffix in ('/get.php', '/player_api.php'):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
    base = urlunsplit((parts.scheme, parts.netloc, path, '', '')).rstrip('/')
    return base, username, password


def xtream_identity(location: str) -> Tuple[str, str]:
    """Password-independent XC identity: normalized server plus username."""
    base, username, _password = xtream_account(location)
    parts = urlsplit(base)
    normalized = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip('/'), '', ''))
    return normalized, username


def has_xtream_account(location: str) -> bool:
    """True for an Xtream Codes server's ``get.php?username=…&password=…``, as many M3U links are."""
    try:
        parts = urlsplit((location or '').strip())
        query = parse_qs(parts.query)
    except ValueError:
        return False
    return (parts.scheme in ('http', 'https') and posixpath.basename(parts.path) == 'get.php'
            and bool(query.get('username', [''])[0]) and bool(query.get('password', [''])[0]))


def account_info(data) -> Optional['AccountInfo']:
    """The account in a ``player_api.php`` reply, or None when it tells nothing of one."""
    user = data.get('user_info') if isinstance(data, dict) else None
    if not isinstance(user, dict):
        return None

    def number(key):
        try:
            # Some panels report 0 for no limit, and null for no end.
            return max(0, int(float(user.get(key) or 0)))
        except (TypeError, ValueError, OverflowError):
            return 0

    return AccountInfo(number('max_connections'), number('exp_date'), str(user.get('status') or '').strip().lower())


def read_account(location: str, headers: Optional[Dict[str, str]] = None) -> Optional['AccountInfo']:
    """Ask the provider about the account in a playlist's address; None without one or an answer."""
    if not has_xtream_account(location):
        return None
    parts = urlsplit(location.strip())
    query = parse_qs(parts.query)
    path = posixpath.join(posixpath.dirname(parts.path), 'player_api.php')
    login = urlencode({'username': query['username'][0], 'password': query['password'][0]})
    url = urlunsplit((parts.scheme, parts.netloc, path, login, ''))
    with requests.Session() as session:
        configure_session(session, url)
        session.headers.update(dict(headers or {}))
        try:
            return account_info(session.get(url, timeout=DOWNLOAD_TIMEOUT).json())
        except (requests.RequestException, ValueError):
            return None


def xtream_connections(location: str, headers: Optional[Dict[str, str]] = None) -> Optional[int]:
    """How many streams at once the Xtream Codes account of a playlist allows, or None.

    Such a server drops the account's oldest stream when it opens one more.
    """
    account = read_account(location, headers)
    return account.max_connections or None if account is not None else None


def playlist_name(location: str) -> str:
    """A short name: the file name, or the web host when the file name is generic."""
    location = (location or '').strip()
    if is_web_address(location):
        parts = urlsplit(location)
        stem = posixpath.splitext(posixpath.basename(unquote(parts.path).rstrip('/')))[0]
        host = parts.hostname or ''
        if host.startswith('www.'):
            host = host[4:]
        return stem if stem.lower() not in _GENERIC_STEMS else (host or 'Playlist')
    path = _file_path(location) if location.lower().startswith('file://') else location
    stem = posixpath.splitext(posixpath.basename(path.replace('\\', '/').rstrip('/')))[0]
    return stem or 'Playlist'


def parse_playlist(text: str, media: bool = False) -> Playlist:
    """Raise ``PlaylistError`` when the text is not an M3U playlist or has only films.

    With ``media`` films and episodes are entries too, as in ``read_source``.
    """
    lines = (text or '').lstrip('﻿').splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines or not lines[0].strip().upper().startswith('#EXTM3U'):
        raise PlaylistError(NOT_A_PLAYLIST)
    playlist = Playlist([], guide_url=_header_guide(lines[0].strip()))
    playlist.entries = list(_entries(lines[1:], playlist, media=media))
    return playlist


def _header_guide(line):
    header = _attributes(line[7:])
    for value in (header.get('x-tvg-url', ''), header.get('url-tvg', '')):
        for candidate in value.split(','):
            if candidate.strip().startswith(('http://', 'https://')):
                return candidate.strip()
    return ''


def _entries(lines, playlist, cancelled=None, media=False):
    found = False
    pending = None
    extgrp: List[str] = []
    for raw in lines:
        if cancelled and cancelled():
            raise PlaylistError(STOPPED)
        line = raw.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith('#EXTINF:'):
            # Read only once its address shows it is a channel, not a film.
            pending = {'extinf': line[8:], 'headers': {}}
        elif upper.startswith('#EXTGRP:'):
            extgrp = _split_groups(line[8:], ';')
        elif upper.startswith('#EXTVLCOPT:'):
            key, _, value = line[11:].partition('=')
            header = _VLC_HEADERS.get(key.strip().lower())
            if header and value.strip():
                if pending is None:
                    pending = {'extinf': None, 'headers': {}}
                pending['headers'][header] = value.strip()
        elif line.startswith('#'):
            continue
        else:
            info = pending or {'extinf': None, 'headers': {}}
            pending = None
            url, url_headers = _split_url(line)
            kind = _kind(url)
            if kind != LIVE:
                if not media:
                    playlist.films += 1
                    continue
                if kind == MOVIE:
                    playlist.movies += 1
                else:
                    playlist.episodes += 1
            headers = dict(info['headers'])
            headers.update(url_headers)
            attrs, name = _extinf(info['extinf']) if info['extinf'] is not None else ({}, '')
            if 'group-title' in attrs:
                groups = _split_groups(attrs['group-title'], ';')
            elif 'tvh-tags' in attrs:
                groups = _split_groups(attrs['tvh-tags'], '|')
            else:
                groups = list(extgrp)
            name = name or attrs.get('tvg-name', '').strip() or _name_from_url(url)
            found = True
            entry = PlaylistEntry(name=name, url=url, headers=headers, groups=groups, attrs=attrs)
            if media:
                entry.kind = kind
                entry.duration = _extinf_length(info['extinf'])
            yield entry
    if playlist.films and not found:
        # Once movies and series are shown, only a TVHeadend server still leaves them out.
        raise PlaylistError(ONLY_MEDIA if features.MOVIES_AND_SERIES else ONLY_FILMS)


_SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*')
_PLAIN_ADDRESS = re.compile(r'[^\s\x00-\x1f\[\]\\]*')


def _kind(url: str) -> str:
    """What the address alone says the entry is. Its query stays part of the address that plays."""
    if '/movie/' not in url and '/series/' not in url:
        return LIVE
    # A long list has hundreds of thousands of these. A plain address is cut by hand, as
    # urlsplit would cut it; any other is left to urlsplit.
    scheme, colon, rest = url.partition('://')
    if colon and _SCHEME.fullmatch(scheme) and _PLAIN_ADDRESS.fullmatch(rest):
        netloc, slash, path = rest.partition('/')
        if '?' in netloc or '#' in netloc:
            return LIVE
        for mark in '?#':
            if mark in path:
                path = path.split(mark, 1)[0]
        path = slash + path
    else:
        try:
            path = urlsplit(url).path
        except ValueError:
            return LIVE
    found = _VOD_PATH.match(path)
    if not found:
        return LIVE
    return MOVIE if found.group(1) == 'movie' else EPISODE


def _download(url: str, cancelled: Callable[[], bool], headers=None) -> bytes:
    with requests.Session() as session:
        configure_session(session, url)
        session.headers.update(dict(headers or {}))
        chunks = []
        size = 0
        for chunk in _chunks(session, url, None, cancelled):
            size += len(chunk)
            if size > MAX_PLAYLIST_BYTES:
                raise PlaylistError(TOO_LARGE)
            chunks.append(chunk)
    return b''.join(chunks)


def _chunks(session, url, params, cancelled):
    if cancelled():
        raise PlaylistError(STOPPED)
    try:
        with session.get(url, params=params, timeout=DOWNLOAD_TIMEOUT, stream=True) as response:
            if response.status_code >= 400:
                raise PlaylistError(DOWNLOAD_FAILED)
            for chunk in response.iter_content(64 * 1024):
                if cancelled():
                    raise PlaylistError(STOPPED)
                yield chunk
    except requests.RequestException as exc:
        raise PlaylistError(dns_problem(exc) or DOWNLOAD_FAILED) from exc


def _apply_provider_headers(playlist: Playlist, headers) -> None:
    defaults = dict(headers or {})
    if not defaults:
        return
    for entry in playlist.entries:
        merged = dict(defaults)
        merged.update(entry.headers)
        entry.headers = merged


def _xtream_json(session, url, params, cancelled):
    if cancelled():
        raise PlaylistError(STOPPED)
    try:
        response = session.get(url, params=params, timeout=DOWNLOAD_TIMEOUT)
        if response.status_code >= 400:
            raise PlaylistError(DOWNLOAD_FAILED)
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise PlaylistError(dns_problem(exc) or DOWNLOAD_FAILED) from exc


def _attributes(text: str) -> Dict[str, str]:
    attrs = {}
    for match in _ATTRIBUTE.finditer(text or ''):
        # The one of the three ways of writing a value that matched is the last group that did.
        attrs[match.group(1).lower()] = match.group(match.lastindex)
    return attrs


def _extinf(text: str) -> Tuple[Dict[str, str], str]:
    """Attributes and the name after the first comma outside quotes."""
    position = 0
    while True:
        found = _EXTINF_STOP.search(text, position)
        if found is None:
            return _attributes(text), ''
        if found.group() == ',':
            index = found.start()
            return _attributes(text[:index]), text[index + 1:].strip()
        # Jump over the quoted text; one never closed leaves no name.
        close = text.find(found.group(), found.end())
        if close < 0:
            return _attributes(text), ''
        position = close + 1


def _extinf_length(text) -> int:
    """The whole seconds before the attributes, or 0 where there are none or the number is not above zero."""
    found = _EXTINF_LENGTH.match(text or '')
    try:
        return max(0, int(float(found.group(1)))) if found else 0
    except (ValueError, OverflowError):
        return 0


def _split_url(line: str) -> Tuple[str, Dict[str, str]]:
    """Split Kodi's ``url|Key=value&Key=value`` header suffix."""
    if line.startswith('pipe://') or '|' not in line:
        return line, {}
    url, _, suffix = line.partition('|')
    headers = {}
    for part in suffix.split('&'):
        key, sep, value = part.partition('=')
        key = key.strip().lstrip('!')
        if sep and key and value.strip():
            headers[_header_name(key)] = unquote(value.strip())
    return url.strip(), headers


def _header_name(name: str) -> str:
    return _HEADER_NAMES.get(name.lower(), name)


def _split_groups(value: str, separator: str) -> List[str]:
    return [group.strip() for group in (value or '').split(separator) if group.strip()]


def _name_from_url(url: str) -> str:
    if url.startswith('pipe://'):
        return ''
    parts = urlsplit(url)
    return posixpath.basename(parts.path.rstrip('/')) or parts.hostname or ''


def _channel_number(attrs) -> str:
    for key in ('tvh-chnum', 'tvg-chno', 'channel-number'):
        value = (attrs.get(key) or '').strip()
        if _CHANNEL_NUMBER.match(value):
            return value
    return ''


def _icon(attrs) -> str:
    icon = (attrs.get('tvg-logo') or attrs.get('logo') or '').strip()
    return icon if icon.startswith(('http://', 'https://')) else ''
