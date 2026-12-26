"""Lasting local addresses for the channels of Stalker portals. No Qt imports.

A portal's stream address ends seconds after it was made, so the built-in
server cannot keep it. It keeps an address on this computer instead:

    http://127.0.0.1:<port>/portal/<playlist's state_id>/<channel's command>

Each time ffmpeg opens it, the helper asks the portal for a new address and
sends ffmpeg there. A stream that needs the account's login is on the portal's
own host and passes through the helper, since a redirect cannot carry a login.

The helper runs in the app, which also owns the built-in server: neither is
there without the other. On Windows the server is in a container, where
127.0.0.1 is the container itself; core/portal_tunnel.py brings its requests
here. The state_id is random, so a web page in a browser on
this computer cannot guess an address.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
import socket
import socketserver
import sys
import threading
import time
import weakref
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional
from urllib.parse import urlsplit

import requests

from .dns_errors import dns_problem
from .errors import PlaylistError
from .guide_feeds import DOWNLOAD_FAILED, GuideError
from .stream_commands import _quote, ffmpeg_input, tvh_split
from .playlist_source import valid_state_id
from .proxy import configure_session
from .stalker import GUIDE_CUT_SHORT, Portal, PortalError, SessionEnded, write_guide

log = logging.getLogger('tvhplayer.portal')

# How long after the last channel was opened the account still reports in; a
# recording that runs longer goes on, only the portal stops being told.
KEEP_ALIVE_HOURS = 6
# Tvheadend ends a channel that sends nothing for 30 s.
LINK_TIMEOUT = 12
STREAM_TIMEOUT = 20
REACH_TIMEOUT = 20
_PATH = re.compile(r'^/portal/([0-9a-f]{32})/([A-Za-z0-9_-]+)$')
_HLS_TYPES = ('mpegurl',)


class Sessions:
    """The one session of each account in this app.

    The same account can be on the built-in server and be played directly. With
    a session each, every sign-in of one would end the other's. A session ends
    when the last helper lets go of it, so an account added again signs in anew.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._held = {}

    def take(self, location: str, holder, timeout: float) -> Portal:
        with self._lock:
            portal, holders = self._held.get(location, (None, ()))
            if not holders:
                portal, holders = Portal(location, timeout=timeout), weakref.WeakSet()
                self._held[location] = portal, holders
            holders.add(holder)
            return portal

    def release(self, location: str, holder) -> None:
        with self._lock:
            _portal, holders = self._held.get(location, (None, None))
            if holders is not None:
                holders.discard(holder)
                if not holders:
                    del self._held[location]


SESSIONS = Sessions()


def channel_path(state_id: str, cmd: str) -> str:
    return f'/portal/{state_id}/{base64.urlsafe_b64encode(cmd.encode("utf-8")).decode("ascii").rstrip("=")}'


def read_path(path: str):
    """``(state_id, command)`` of a channel's address, or None."""
    match = _PATH.match(path or '')
    if match is None:
        return None
    code = match[2]
    try:
        return match[1], base64.urlsafe_b64decode(code + '=' * (-len(code) % 4)).decode('utf-8')
    except (binascii.Error, UnicodeDecodeError):
        return None


def moved_channels(rows, port: int) -> List[dict]:
    """Mux changes that point portal channels at the helper's current port."""
    changes = []
    for row in rows:
        url = row.get('iptv_url') or ''
        # Reading every command of a large playlist takes seconds; most have no such address.
        if '/portal/' not in url or not url.startswith('pipe://') or not row.get('uuid'):
            continue
        wrapped = ffmpeg_input(url[7:])
        if wrapped is None:
            continue
        try:
            parts = urlsplit(wrapped[0])
            ours = parts.hostname == '127.0.0.1' and read_path(parts.path) is not None and parts.port != port
        except ValueError:
            continue
        if ours:
            args = tvh_split(url[7:])
            args[args.index('-i') + 1] = f'http://127.0.0.1:{port}{parts.path}'
            changes.append({'uuid': row['uuid'], 'iptv_url': 'pipe://' + ' '.join(_quote(arg) for arg in args)})
    return changes


class PortalHelper:
    """Serves the addresses and holds each account's one session.

    ``set_accounts``, ``start`` and ``stop`` return at once and are for the
    window's thread; everything that asks a portal runs in threads of its own.
    """

    def __init__(self, portal=None, clock=time.monotonic, channel_port=0):
        # The port channels hold when they reach the helper through a tunnel; 0 for the helper's own.
        self._channel_port = channel_port
        # Set while the tunnel works.
        self.reached = threading.Event()
        self._portal_class = portal
        self._clock = clock
        self._lock = threading.Lock()
        self._locations: Dict[str, str] = {}
        self._portals: Dict[str, Portal] = {}
        self._last_opened: Dict[str, float] = {}
        # Accounts whose streams played without the login.
        self._open_streams = set()
        self._server: Optional[ThreadingHTTPServer] = None
        self._stopping = threading.Event()
        self._sockets = set()
        self.port = 0

    def set_accounts(self, playlists) -> None:
        """Take the saved portal playlists; sessions of changed or removed accounts are dropped."""
        locations = {
            str(raw.get('state_id')): str(raw.get('location') or '')
            for raw in playlists or []
            if isinstance(raw, dict) and raw.get('source_type') == 'stalker' and valid_state_id(raw.get('state_id'))
        }
        with self._lock:
            self._locations = locations
            for location in set(self._portals) - set(locations.values()):
                del self._portals[location]
                SESSIONS.release(location, self)
                self._last_opened.pop(location, None)
                self._open_streams.discard(location)

    def portal(self, location: str) -> Portal:
        """The one session of an account."""
        with self._lock:
            portal = self._portals.get(location)
            if portal is None:
                portal = self._portals[location] = (
                    self._portal_class(location, timeout=LINK_TIMEOUT) if self._portal_class is not None
                    else SESSIONS.take(location, self, LINK_TIMEOUT))
            return portal

    def write_guide(self, state_id: str, out, cancelled) -> None:
        """Write a playlist's guide as XMLTV. Runs in the guide's own thread."""
        with self._lock:
            location = self._locations.get(state_id)
        if location is None:
            log.warning('The guide of a portal playlist that is not saved was asked for')
            raise GuideError(DOWNLOAD_FAILED)
        try:
            write_guide(self.portal(location), state_id, out, cancelled)
        except PlaylistError as exc:
            log.warning('The guide of a portal could not be read: %s, %s', exc, type(exc.__cause__).__name__)
            raise GuideError(str(exc)) from exc
        except ValueError as exc:
            log.warning('The guide of a portal is not complete: %s', exc)
            raise GuideError(GUIDE_CUT_SHORT) from exc
        except OSError as exc:
            log.warning('The guide of a portal could not be saved: %s', type(exc).__name__)
            raise GuideError(DOWNLOAD_FAILED) from exc

    def address(self, state_id: str, cmd: str) -> str:
        return f'http://127.0.0.1:{self._channel_port or self.port}{channel_path(state_id, cmd)}'

    def wait_reached(self, cancelled, timeout=REACH_TIMEOUT) -> bool:
        """Whether the server can open the addresses. Waits for a tunnel that is starting; not for the window's thread."""
        if not self._channel_port:
            return True
        deadline = time.monotonic() + timeout
        while not self.reached.wait(0.1):
            if cancelled() or time.monotonic() >= deadline:
                return False
        return True

    def answer(self, sock) -> None:
        """Answer a request that came through the tunnel, in a thread of its own."""
        server = self._server
        if server is None:
            sock.close()
            return
        server.process_request(sock, ('127.0.0.1', 0))

    @property
    def has_accounts(self) -> bool:
        return bool(self._locations)

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self, port: int = 0) -> int:
        """Listen on ``port``, or on another when it is taken. Returns the port."""
        if self._server is not None:
            return self.port
        helper = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                helper._serve(self)

            def log_message(self, *_args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows this would let two programs share the port.
            allow_reuse_address = sys.platform != 'win32'

            def server_bind(self):
                # HTTPServer also looks up the computer's name, which can take 10 s.
                socketserver.TCPServer.server_bind(self)
                self.server_name, self.server_port = self.server_address[:2]

            def handle_error(self, _request, _client_address):
                pass

        try:
            server = Server(('127.0.0.1', int(port or 0)), Handler)
        except (OSError, OverflowError, ValueError):
            server = Server(('127.0.0.1', 0), Handler)
        self._stopping = threading.Event()
        self._server = server
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1},
                         name='portal-helper', daemon=True).start()
        threading.Thread(target=self._report_in, args=(self._stopping,), name='portal-keep-alive', daemon=True).start()
        return self.port

    def stop(self) -> None:
        """End every stream and stop listening, without waiting for either."""
        server, self._server = self._server, None
        if server is None:
            return
        self._stopping.set()
        with self._lock:
            sockets = list(self._sockets)
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        def close():
            server.shutdown()
            server.server_close()

        threading.Thread(target=close, name='portal-helper-stop', daemon=True).start()

    def _serve(self, handler) -> None:
        asked = read_path(handler.path)
        with self._lock:
            location = self._locations.get(asked[0]) if asked else None
            if location is not None:
                self._last_opened[location] = self._clock()
        if location is None:
            handler.send_error(404)
            return
        stopping = self._stopping
        portal = self.portal(location)
        try:
            address = portal.link(asked[1])
            if not portal.owns(address) or location in self._open_streams:
                self._send_to(handler, address)
                return
            self._pass_on(handler, portal, location, address, asked[1], stopping)
        except (PortalError, requests.RequestException) as exc:
            # No address in the log: it holds the account.
            log.warning('A portal channel could not be opened: %s%s', type(exc).__name__,
                        ' (DNS error)' if dns_problem(exc) else '')
            try:
                handler.send_error(502)
            except OSError:
                pass

    @staticmethod
    def _send_to(handler, address) -> None:
        try:
            handler.send_response(302)
            handler.send_header('Location', address)
            handler.send_header('Content-Length', '0')
            handler.end_headers()
        except OSError:
            pass

    def _pass_on(self, handler, portal, location, address, cmd, stopping) -> None:
        """Open a stream on the portal's host, with the login only if it is refused without."""
        with requests.Session() as session:
            configure_session(session, address)
            # Some panels refuse a box's name on the stream itself, so ffmpeg's comes first.
            session.headers['User-Agent'] = 'Lavf/60.16.100'
            timeout = (LINK_TIMEOUT, STREAM_TIMEOUT)
            response = session.get(address, stream=True, timeout=timeout)
            if response.status_code < 400:
                # From now on ffmpeg opens this account's streams itself.
                self._open_streams.add(location)
            elif response.status_code in (401, 403):
                response.close()
                address = portal.link(cmd)
                if not portal.owns(address):
                    self._send_to(handler, address)
                    return
                response = session.get(address, stream=True, timeout=timeout, headers=portal.headers(),
                                       allow_redirects=False)
                if response.is_redirect:
                    # The login stays with the portal.
                    response.close()
                    self._send_to(handler, requests.compat.urljoin(address, response.headers['Location']))
                    return
            with response:
                response.raise_for_status()
                kind = response.headers.get('Content-Type', '')
                if any(word in kind.lower() for word in _HLS_TYPES):
                    # A list of segments: ffmpeg must know where it came from.
                    self._send_to(handler, address)
                    return
                self._copy(handler, response, kind, stopping)

    def _copy(self, handler, response, kind, stopping) -> None:
        sock = handler.connection
        with self._lock:
            self._sockets.add(sock)
        try:
            handler.send_response(200)
            handler.send_header('Content-Type', kind or 'video/mp2t')
            handler.end_headers()
            for chunk in response.iter_content(64 * 1024):
                if stopping.is_set():
                    break
                handler.wfile.write(chunk)
        except (OSError, requests.RequestException):
            # The channel was closed, or the portal ended the stream; ffmpeg asks again.
            pass
        finally:
            handler.close_connection = True
            with self._lock:
                self._sockets.discard(sock)

    def _report_in(self, stopping) -> None:
        reported: Dict[str, float] = {}
        while not stopping.wait(5):
            now = self._clock()
            with self._lock:
                active = [
                    (location, self._portals[location]) for location, opened in self._last_opened.items()
                    if location in self._portals and now - opened < KEEP_ALIVE_HOURS * 3600
                ]
            for location, portal in active:
                if now - reported.setdefault(location, now) < portal.keep_alive_seconds:
                    continue
                reported[location] = now
                try:
                    portal.keep_alive()
                except SessionEnded:
                    # A box took the account over; leave it alone until a channel is opened here.
                    with self._lock:
                        self._last_opened.pop(location, None)
                    reported.pop(location, None)
                except PortalError:
                    pass
