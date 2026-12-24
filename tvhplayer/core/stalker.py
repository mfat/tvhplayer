"""Read channels and stream addresses from a Stalker (Ministra) portal. No Qt imports.

A portal serves set-top boxes: the account is a MAC address, some portals ask
for a user name and password too, and most channels have no lasting address.
The portal makes one when a channel is opened, and it ends seconds later if
nobody uses it. core/stalker_helper.py gives those channels a lasting address.

The protocol follows Kodi's pvr.stalker. Where portals differ from it, the
comments say so.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit, urlunsplit
from xml.sax.saxutils import escape, quoteattr

import requests

from .dns_errors import dns_problem
from .errors import PlaylistError
from .guide_feeds import PORTAL_GUIDE
from .playlist import NO_CHANNELS, STOPPED, TOO_LARGE, Playlist, PlaylistEntry
from .proxy import configure_session

PORTAL_FAILED = 'Could not reach the portal. Check the address and your internet connection.'
PORTAL_REFUSED = 'The portal did not accept this MAC address.'
LOGIN_NEEDED = 'This portal needs a user name and password.'
LOGIN_REFUSED = 'The portal did not accept the user name or password.'
GUIDE_CUT_SHORT = 'The portal sent only part of its guide. TVHplayer will try again later.'
NO_LIST = 'The portal sent no channels. Try again in a few minutes.'

TIMEOUT = 20
# A portal with 11,741 channels took 11 s to start sending its list.
LIST_TIMEOUT = 60
GUIDE_TIMEOUT = 120
# Hours of guide to ask for. A portal with many channels may run out of memory
# over a long guide, so a shorter one is asked for when it fails.
GUIDE_HOURS = (72, 24, 6)
MAX_REPLY_BYTES = 128 * 1024 * 1024
MAX_PAGES = 3000
DEFAULT_KEEP_ALIVE = 120

BOX_AGENT = (
    'Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) '
    'MAG200 stbapp ver: 4 rev: 2116 Mobile Safari/533.3'
)
# The box Kodi reports to be.
_PROFILE = {
    'stb_type': 'MAG250',
    'ver': (
        'ImageDescription: 0.2.16-250; ImageDate: 18 Mar 2013 19:56:53 GMT+0200; PORTAL version: 4.9.9; '
        'API Version: JS API version: 328; STB API version: 134; Player Engine version: 0x566'
    ),
    'hd': '1',
    'num_banks': '1',
    'image_version': '216',
    'hw_version': '1.7-BD-00',
}
# Before a channel's command in a saved list: its address is asked for when it is opened.
PORTAL_LINK = 'portal-link:'
_ACCOUNT_FIELDS = ('mac', 'login', 'password', 'serial', 'device', 'device2')
_MAC = re.compile(r'^[0-9A-F]{12}$')


class PortalError(PlaylistError):
    """The portal could not be reached, or its answer made no sense."""


class SessionEnded(PortalError):
    """The portal no longer knows the token, as after another box signed in."""

    def __init__(self):
        super().__init__(PORTAL_REFUSED)


class PortalRefused(PortalError):
    """The portal answered and said no; asking again would only repeat the login."""


def clean_mac(text: str) -> str:
    """``00:1A:79:AA:BB:CC`` from however the user wrote it, or an empty string."""
    digits = re.sub(r'[\s:.\-]', '', text or '').upper()
    return ':'.join(digits[at:at + 2] for at in range(0, 12, 2)) if _MAC.match(digits) else ''


def portal_location(server: str, mac: str, login='', password='', serial='', device='', device2='') -> str:
    """The saved address of a portal account, or an empty string when it is not usable."""
    text = (server or '').strip()
    if '://' not in text:
        text = f'http://{text}'
    mac = clean_mac(mac)
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except ValueError:
        return ''
    if parts.scheme not in ('http', 'https') or not host or not mac:
        return ''
    values = (mac, (login or '').strip(), password or '', (serial or '').strip(),
              (device or '').strip(), (device2 or '').strip())
    query = urlencode([(key, value) for key, value in zip(_ACCOUNT_FIELDS, values) if value])
    return urlunsplit((parts.scheme, parts.netloc, parts.path or '/', query, ''))


def portal_account(location: str) -> Tuple[str, Dict[str, str]]:
    """``(portal address, account)`` from a saved address."""
    try:
        parts = urlsplit((location or '').strip())
    except ValueError:
        return '', dict.fromkeys(_ACCOUNT_FIELDS, '')
    query = parse_qs(parts.query)
    account = {key: query.get(key, [''])[0] for key in _ACCOUNT_FIELDS}
    return urlunsplit((parts.scheme, parts.netloc, parts.path, '', '')), account


def portal_identity(location: str) -> Tuple[str, str]:
    """What makes two saved accounts the same one: the portal and the MAC address."""
    server, account = portal_account(location)
    parts = urlsplit(server)
    path = parts.path.rstrip('/')
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, '', '')), account['mac']


def portal_name(location: str) -> str:
    host = urlsplit(portal_account(location)[0]).hostname or ''
    return host[4:] if host.startswith('www.') else host or 'Portal'


def endpoints(server: str) -> List[Tuple[str, str]]:
    """``(API address, Referer)`` to try, Kodi's choice first.

    ``portal.php`` is not part of the original software, but many panels have only that.
    """
    parts = urlsplit(server)
    root = f'{parts.scheme}://{parts.netloc}'
    path = parts.path or '/'
    if path.endswith('.php'):
        return [(root + path, root + path.rsplit('/', 1)[0] + '/')]
    path = path.rstrip('/') + '/'
    base = path[:-2] if path.endswith('/c/') else path
    found = [(f'{root}{base}server/load.php', f'{root}{base}c/'), (f'{root}{base}portal.php', f'{root}{base}c/')]
    if base == '/':
        found.append((f'{root}/stalker_portal/server/load.php', f'{root}/stalker_portal/c/'))
    return found


def encode_cmd(value: str) -> str:
    """A channel's command as a box sends it: what is already escaped is not escaped again."""
    return quote(value, safe='-_.~!*()/:?@$,+=[]%')


_DATA = re.compile(r'(?<!\\)"data"\s*:\s*\[')
_NO_STREAM = re.compile(r'(?<![^&])stream=(?=&|$)')
_ADULT = re.compile(r'\b(adults?|xxx|porno?|erotica?|erotik)\b|\b18\s*\+|\+\s*18\b', re.IGNORECASE)
_BETWEEN_ROWS = re.compile(r'[\s,]*')
_LARGE_REPLY = 512 * 1024


def decode_reply(text: str):
    """``json.loads``, row by row for a long list.

    The decoder holds Python's lock until it returns: 0.2 s for a portal with
    11,741 channels, in which the window stood still.
    """
    found = _DATA.search(text) if len(text) >= _LARGE_REPLY else None
    if found is None:
        return json.loads(text)
    decoder = json.JSONDecoder()
    rows = []
    at = _BETWEEN_ROWS.match(text, found.end()).end()
    while text[at:at + 1] != ']':
        row, at = decoder.raw_decode(text, at)
        rows.append(row)
        at = _BETWEEN_ROWS.match(text, at).end()
    reply = json.loads(text[:found.end()] + text[at:])
    holder = reply.get('js') if isinstance(reply, dict) else None
    if not isinstance(holder, dict) or holder.get('data') != []:
        return json.loads(text)
    holder['data'] = rows
    return reply


_GUIDE_DATA = re.compile(r'(?<!\\)"data"\s*:\s*\{')
_COLON = re.compile(r'\s*:\s*')


def guide_rows(text: str) -> Iterator[Tuple[str, List[dict]]]:
    """``(channel's number, programmes)`` of a guide reply, one channel at a time.

    A guide can be a hundred megabytes; decoded at once it would hold Python's
    lock for a second and take several times that memory. Raises ``ValueError``
    when the reply is cut short.
    """
    found = _GUIDE_DATA.search(text)
    if found is None:
        # An empty guide is a list, and some portals leave out ``data``.
        js = json.loads(text).get('js')
        rows = js.get('data', js) if isinstance(js, dict) else None
        if isinstance(rows, dict):
            yield from ((str(key), value) for key, value in rows.items() if isinstance(value, list))
        return
    decoder = json.JSONDecoder()
    at = _BETWEEN_ROWS.match(text, found.end()).end()
    while text[at:at + 1] != '}':
        key, at = decoder.raw_decode(text, at)
        colon = _COLON.match(text, at)
        if colon is None:
            raise ValueError('no value')
        rows, at = decoder.raw_decode(text, colon.end())
        if isinstance(rows, list):
            yield str(key), rows
        at = _BETWEEN_ROWS.match(text, at).end()


def _flag(value) -> bool:
    return str(value).strip().lower() not in ('', '0', 'false', 'none', 'null')


def _number(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _address(cmd) -> str:
    """The address in a command such as ``ffmpeg http://…``."""
    return str(cmd or '').strip().rsplit(' ', 1)[-1]


def _is_local_host(host) -> bool:
    host = (host or '').rstrip('.').lower()
    return (host in ('localhost', 'localhost.localdomain', '0.0.0.0', '::1', '::')
            or host.endswith('.localhost') or host.startswith('127.'))


def needs_new_link(row: dict) -> bool:
    """Whether the portal must be asked for the channel's address at each start. Unsure counts as yes."""
    if _flag(row.get('use_http_tmp_link', 0)) or _flag(row.get('use_load_balancing', 0)):
        return True
    if 'use_http_tmp_link' not in row and 'use_load_balancing' not in row:
        return True
    try:
        parts = urlsplit(_address(row.get('cmd')))
        # ``http://localhost/ch/12`` is a note to the portal, not an address.
        return parts.scheme not in ('http', 'https') or not parts.hostname or _is_local_host(parts.hostname)
    except ValueError:
        return True


def _rows(reply) -> List[dict]:
    rows = reply.get('data') if isinstance(reply, dict) else reply
    if isinstance(rows, dict):
        rows = list(rows.values())
    return [row for row in rows if isinstance(row, dict) and row.get('cmd')] if isinstance(rows, list) else []


class Portal:
    """One account's session with its portal. Safe to use from several threads.

    Every sign-in ends the session before it, on this computer or on a box, so
    everything in the app that uses an account shares one of these.
    """

    def __init__(self, location: str, timeout: float = TIMEOUT):
        self.location = location
        self.server, self.account = portal_account(location)
        self.timeout = timeout
        self.url = self.referer = ''
        self.token = ''
        # Panels without a sign-in answer without a token.
        self.token_free = False
        self.max_streams = 0
        self.keep_alive_seconds = DEFAULT_KEEP_ALIVE
        self._valid = True
        self._signed_in = False
        self._lock = threading.Lock()

    def headers(self) -> Dict[str, str]:
        """What a box sends, with the login. For the portal's own host only."""
        headers = {
            'User-Agent': BOX_AGENT,
            'X-User-Agent': 'Model: MAG250; Link: WiFi',
            'Referer': self.referer,
            # Plain colons, as Kodi sends them: strict portals refuse %3A.
            'Cookie': f"mac={self.account['mac']}; stb_lang=en; timezone=Europe/London",
        }
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        return headers

    def owns(self, address: str) -> bool:
        """Whether a stream is on the portal's own host, the only one that may see the login."""
        try:
            here, there = urlsplit(self.url), urlsplit(address)
            same = (here.hostname or '').rstrip('.') == (there.hostname or '').rstrip('.')
        except ValueError:
            return False
        return same and not (here.scheme == 'https' and there.scheme == 'http')

    def request(self, kind, action, cancelled=None, timeout=None, decode=None, **params):
        """One call to the portal: the ``js`` part of its answer, or what ``decode`` makes of its text."""
        cmd = params.pop('cmd', None)
        query = urlencode(dict(type=kind, action=action, **params, JsHttpRequest='1-xml'))
        if cmd is not None:
            query += '&cmd=' + encode_cmd(cmd)
        headers = self.headers()
        if action == 'handshake':
            headers.pop('Authorization', None)
        body = bytearray()
        try:
            with requests.Session() as session:
                configure_session(session, self.url)
                with session.get(f'{self.url}?{query}', headers=headers, stream=True,
                                 timeout=(self.timeout, timeout or self.timeout)) as response:
                    if response.status_code in (401, 403) and action != 'handshake':
                        raise SessionEnded()
                    if response.status_code >= 400:
                        raise PortalError(PORTAL_FAILED)
                    for chunk in response.iter_content(64 * 1024):
                        if cancelled is not None and cancelled():
                            raise PlaylistError(STOPPED)
                        body += chunk
                        if len(body) > MAX_REPLY_BYTES:
                            raise PortalError(TOO_LARGE)
        except requests.RequestException as exc:
            raise PortalError(dns_problem(exc) or PORTAL_FAILED) from exc
        try:
            if decode is not None and body.lstrip()[:1] == b'{':
                return decode(body.decode('utf-8', 'replace'))
            reply = decode_reply(body.decode('utf-8', 'replace'))
        except ValueError as exc:
            # A lost session is answered in plain words, with status 200.
            words = bytes(body[:200]).strip().lower()
            if words.startswith((b'authorization failed', b'access denied', b'unauthorized request')):
                raise SessionEnded() from None
            raise PortalError(PORTAL_FAILED) from exc
        if not isinstance(reply, dict) or 'js' not in reply:
            raise PortalError(PORTAL_FAILED)
        return reply['js']

    def ask(self, kind, action, cancelled=None, timeout=None, decode=None, **params):
        """A call that signs in first when needed, and once more when the session has ended."""
        self._sign_in_after(None)
        token = self.token
        try:
            return self.request(kind, action, cancelled, timeout, decode, **params)
        except SessionEnded:
            if self.token_free:
                raise
        self._sign_in_after(token)
        return self.request(kind, action, cancelled, timeout, decode, **params)

    def _sign_in_after(self, stale: Optional[str]):
        """Sign in unless another thread already replaced the ``stale`` token."""
        with self._lock:
            if self._signed_in and (stale is None or stale != self.token):
                return
            self._signed_in = False
            if self.url:
                self._sign_in()
            else:
                self._find()
            self._signed_in = True

    def _find(self):
        problem = None
        for self.url, self.referer in endpoints(self.server):
            self.token = ''
            try:
                self._sign_in()
                return
            except PortalRefused:
                self.url = ''
                raise
            except PortalError as exc:
                problem = problem or exc
            self.token = ''
            try:
                if isinstance(self.request('itv', 'get_genres'), (list, dict)):
                    self.token_free = True
                    return
            except PortalError:
                pass
        self.url = ''
        raise problem or PortalError(PORTAL_FAILED)

    def _sign_in(self):
        if self.token_free:
            return
        reply = self.request('stb', 'handshake', token=self.token)
        token = str(reply.get('token') or self.token) if isinstance(reply, dict) else ''
        if not token:
            raise PortalError(PORTAL_FAILED)
        self.token = token
        self._valid = not _flag(reply.get('not_valid', 0))
        profile = self._profile(0)
        if str(profile.get('status')) == '2':
            if not self.account['login']:
                raise PortalRefused(LOGIN_NEEDED)
            accepted = self.request('stb', 'do_auth', login=self.account['login'],
                                    password=self.account['password'], **self._device())
            if not _flag(accepted):
                raise PortalRefused(LOGIN_REFUSED)
            profile = self._profile(1)
        if _flag(profile.get('status', 0)):
            raise PortalRefused(PORTAL_REFUSED)
        self.max_streams = max(0, _number(profile.get('playback_limit')))
        self.keep_alive_seconds = min(max(_number(profile.get('watchdog_timeout'), DEFAULT_KEEP_ALIVE), 30), 3600)
        try:
            # Some providers refuse the stream until the box has reported in.
            self.request('watchdog', 'get_events', init=1, cur_play_type=0, event_active_id=0)
        except PortalError:
            pass

    def _device(self) -> Dict[str, str]:
        # A portal may tie the first device ID it sees to the MAC address for
        # good, so only one the user typed is ever sent.
        values = (('device_id', self.account['device']), ('device_id2', self.account['device2']))
        return {key: value for key, value in values if value}

    def _profile(self, second_step) -> dict:
        serial = {'sn': self.account['serial']} if self.account['serial'] else {}
        reply = self.request('stb', 'get_profile', **_PROFILE, **serial, **self._device(),
                             not_valid_token=int(not self._valid), auth_second_step=second_step)
        if not isinstance(reply, dict):
            raise PortalError(PORTAL_FAILED)
        return reply

    def keep_alive(self):
        """Report in. Never signs in: a box that took the account over keeps it until a channel is opened."""
        if self._signed_in and not self.token_free:
            self.request('watchdog', 'get_events', init=0, cur_play_type=0, event_active_id=0)

    def link(self, cmd: str) -> str:
        """A new stream address for a channel. It must be opened at once."""
        reply = self.ask('itv', 'create_link', cmd=cmd)
        if isinstance(reply, dict):
            reply = reply.get('cmd') or reply.get('url')
        address = self._usable(_address(reply) if isinstance(reply, str) else '', _address(cmd))
        if not address and not needs_new_link({'cmd': cmd, 'use_http_tmp_link': 0}):
            # No new link, but the channel's own address is a real one.
            address = _address(cmd)
        if not address:
            raise PortalError(PORTAL_FAILED)
        return address

    def _usable(self, address: str, own: str) -> str:
        """The portal's new address with what some portals leave out, or an empty string."""
        if not address:
            return ''
        try:
            # Some answer with an address relative to their own.
            parts = urlsplit(urljoin(self.url, address))
            if parts.scheme not in ('http', 'https') or not parts.hostname:
                return ''
            if _is_local_host(parts.hostname):
                # The portal's name for itself, not this computer.
                here = urlsplit(self.url)
                parts = parts._replace(scheme=here.scheme, netloc=here.netloc)
            if _NO_STREAM.search(parts.query):
                # Others lose the channel's number, which its own address still has.
                stream = parse_qs(urlsplit(own).query).get('stream', [''])[0]
                if not stream:
                    return ''
                parts = parts._replace(query=_NO_STREAM.sub(lambda _found: f'stream={quote(stream)}', parts.query))
            return urlunsplit(parts)
        except ValueError:
            return ''

    def channels(self, cancelled: Callable[[], bool] = lambda: False, pause=None) -> List[dict]:
        """Every channel. Raises rather than returning none, which would remove them from the server."""
        pause = pause or threading.Event().wait
        problem = None
        for attempt in range(2):
            # The same portal answered with its whole list, then with none, minutes apart.
            if attempt:
                pause(2)
            if cancelled():
                raise PlaylistError(STOPPED)
            try:
                rows = _rows(self.ask('itv', 'get_all_channels', cancelled, LIST_TIMEOUT))
                if rows:
                    return rows
            except (PortalRefused, SessionEnded):
                raise
            except PortalError as exc:
                problem = exc
        return self._paged_channels(cancelled, problem)

    def hidden_channels(self, rows, adult_groups, cancelled: Callable[[], bool] = lambda: False) -> List[dict]:
        """Channels of adult groups, which many portals leave out of the whole list.

        A failed request is an error: without it a refresh would remove these channels.
        """
        listed = {str(row.get('tv_genre_id')) for row in rows}
        found = []
        for ident, adult in adult_groups.items():
            if adult and ident not in listed:
                found += [dict(row, tv_genre_id=ident) for row in self._paged_channels(cancelled, None, ident)]
        return found

    def _paged_channels(self, cancelled, problem, genre='*') -> List[dict]:
        """For portals that only give their channels page by page, and for one group."""
        found: Dict[str, dict] = {}
        total = 0
        for page in range(1, MAX_PAGES):
            if cancelled():
                raise PlaylistError(STOPPED)
            reply = self.ask('itv', 'get_ordered_list', cancelled, genre=genre, fav=0, sortby='number', p=page)
            if isinstance(reply, dict):
                total = max(total, _number(reply.get('total_items')))
            new = {str(row.get('id') or row['cmd']): row for row in _rows(reply)}
            # Some portals ignore the page number and send the first page again.
            if not set(new) - set(found):
                break
            found.update(new)
            if total and len(found) >= total:
                break
        if not found and genre != '*':
            return []
        if not found:
            raise problem or PortalError(NO_LIST)
        if len(found) < total:
            # Half a list would remove the other half's channels.
            raise PortalError(NO_LIST)
        return list(found.values())

    def genres(self, cancelled=None) -> Tuple[Dict[str, str], Dict[str, bool]]:
        """Each group's name, and whether it is an adult one."""
        reply = self.ask('itv', 'get_genres', cancelled)
        rows = reply.values() if isinstance(reply, dict) else reply if isinstance(reply, list) else []
        names, adult = {}, {}
        for row in rows:
            if isinstance(row, dict) and str(row.get('id')) != '*':
                ident, name = str(row.get('id')), str(row.get('title') or '').strip()
                names[ident] = name
                # Not every portal sets the mark, but they still name the group.
                adult[ident] = _flag(row.get('censored', 0)) or bool(_ADULT.search(name))
        return names, adult

    def guide(self, cancelled: Callable[[], bool] = lambda: False) -> Iterator[Tuple[str, List[dict]]]:
        """``(channel's number, programmes)``, for as many hours as the portal manages."""
        def decode(text):
            # Checked now: once programmes are written it is too late to ask again.
            if not text.rstrip().endswith('}'):
                raise PortalError(GUIDE_CUT_SHORT)
            return guide_rows(text)

        problem = None
        # The longest twice, since a failure may be the portal's bad moment.
        for hours in (GUIDE_HOURS[0], *GUIDE_HOURS):
            if cancelled():
                raise PlaylistError(STOPPED)
            try:
                return self.ask('itv', 'get_epg_info', cancelled, GUIDE_TIMEOUT, decode=decode, period=hours)
            except (PortalRefused, SessionEnded):
                raise
            except PortalError as exc:
                problem = exc
        raise problem

    def logo(self, value) -> str:
        logo = str(value or '').strip()
        if not logo or logo.startswith('data:'):
            return ''
        if '://' in logo:
            return logo
        base = self.referer[:-2] if self.referer.endswith('/c/') else self.referer
        return urljoin(base, f'misc/logos/320/{logo}')


def guide_id(state_id: str, channel_id: str, xmltv_id='') -> str:
    """What joins a channel to its programmes: the portal's guide ID, or one made from its number."""
    return str(xmltv_id or '').strip() or f'portal.{state_id[:12]}.{channel_id}'


def made_up_guide_id(value: str) -> bool:
    """Whether ``guide_id`` made it from the channel's number, so that it says nothing about the channel."""
    return value.startswith('portal.')


def write_guide(portal: Portal, state_id: str, out, cancelled: Callable[[], bool] = lambda: False) -> None:
    """Write the portal's guide to the binary file ``out`` as XMLTV.

    Only channels with programmes are written: one without would take the
    place of another guide that has them.
    """
    ids, names = {}, {}
    out.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="TVHplayer">\n')
    for row in portal.channels(cancelled):
        number = str(row.get('id') or '').strip()
        if number:
            ids[number] = guide_id(state_id, number, row.get('xmltv_id'))
            names[number] = _text(row.get('name'))
    # Channels in two qualities often share an ID; one guide does for both.
    written = set()
    for number, programmes in portal.guide(cancelled):
        if cancelled():
            raise PlaylistError(STOPPED)
        ident = ids.get(number)
        if ident is None or ident in written:
            continue
        lines = []
        for programme in programmes:
            if not isinstance(programme, dict):
                continue
            # The times in words are in the portal's own time zone, which it does not name.
            start, stop = _number(programme.get('start_timestamp')), _number(programme.get('stop_timestamp'))
            title = _text(programme.get('name'))
            if not title or not 0 < start < stop < 1 << 33:
                continue
            words = _text(programme.get('descr'))
            lines.append(
                f'<programme start="{_xmltv_time(start)}" stop="{_xmltv_time(stop)}" channel={_attribute(ident)}>'
                f'<title>{title}</title>' + (f'<desc>{words}</desc>' if words else '') + '</programme>\n'
            )
        if lines:
            written.add(ident)
            lines.insert(0, f'<channel id={_attribute(ident)}><display-name>{names[number]}</display-name></channel>\n')
            out.write(''.join(lines).encode('utf-8'))
    out.write(b'</tv>\n')


# XML cannot hold these, even escaped.
_NOT_XML = re.compile('[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')


def _text(value) -> str:
    return escape(_NOT_XML.sub('', str(value or '')).strip())


def _attribute(value) -> str:
    return quoteattr(_NOT_XML.sub('', value))


def _xmltv_time(stamp: int) -> str:
    return time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(stamp))


def load_portal(portal: Portal, address: Callable[[str], str], state_id: str = '',
                cancelled: Optional[Callable[[], bool]] = None) -> Playlist:
    """The portal's channels as a playlist.

    ``address(cmd)`` gives the lasting address of a channel that needs a new link at each start.
    """
    cancelled = cancelled or (lambda: False)
    rows = portal.channels(cancelled)
    groups, adult = portal.genres(cancelled)
    rows = rows + portal.hidden_channels(rows, adult, cancelled)
    entries = []
    seen = set()
    for row in rows:
        if cancelled():
            raise PlaylistError(STOPPED)
        ident = str(row.get('id') or '').strip()
        if ident and ident in seen:
            continue
        seen.add(ident)
        cmd = str(row['cmd']).strip()
        attrs = {
            'portal-id': ident,
            'tvg-id': guide_id(state_id, ident, row.get('xmltv_id')) if ident else '',
            'tvg-logo': portal.logo(row.get('logo')),
            'tvg-chno': str(row.get('number') or '').strip(),
        }
        group = groups.get(str(row.get('tv_genre_id')), '')
        entries.append(PlaylistEntry(
            name=str(row.get('name') or ident or 'Channel').strip(),
            url=address(cmd) if needs_new_link(row) else _address(cmd),
            groups=[group] if group else [],
            attrs=attrs,
        ))
    if not entries:
        raise PlaylistError(NO_CHANNELS)
    # Unknown means one: a portal ends the account's other stream when it opens one too many.
    return Playlist(entries, guide_url=f'{PORTAL_GUIDE}{state_id}' if state_id else '',
                    max_connections=portal.max_streams or 1)
