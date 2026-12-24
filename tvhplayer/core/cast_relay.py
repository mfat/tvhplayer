"""Temporary, single-stream HTTP URLs for a Cast receiver on the LAN."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import secrets
import socket
import socketserver
import sys
import threading
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import requests

from .cast_convert import CONVERTED_TYPE, convert
from .proxy import configure_session
from .urls import TvhHttpAuth


def local_address(receiver):
    """Ask the routing table which local interface reaches this receiver."""
    for family, kind, protocol, _, address in socket.getaddrinfo(receiver, 8009, type=socket.SOCK_DGRAM):
        try:
            with socket.socket(family, kind, protocol) as sock:
                sock.connect(address)
                return sock.getsockname()[0]
        except OSError:
            continue
    raise OSError('No network route to the Chromecast')


def media_type(value, url):
    value = (value or '').split(';', 1)[0].strip().lower()
    if value and value not in ('application/octet-stream', 'binary/octet-stream'):
        return value
    path = urlsplit(url).path.lower()
    if path.endswith('.m3u8'):
        return 'application/vnd.apple.mpegurl'
    if path.endswith(('.mp4', '.m4v')):
        return 'video/mp4'
    if path.endswith('.webm'):
        return 'video/webm'
    return 'video/mp2t'


# Always the same few, so that a firewall can be told to let them through.
RELAY_PORTS = range(47210, 47220)
_HLS = 'application/vnd.apple.mpegurl'
# A provider may still count the stream looked at a moment ago.
PROVIDER_TRIES = 3
PROVIDER_WAIT = 1.0


class _ProviderSession(requests.Session):
    """Sends a stream's headers wherever the provider redirects, as mpv and ffmpeg do. Requests drops the cookie."""

    def rebuild_auth(self, prepared_request, response):
        super().rebuild_auth(prepared_request, response)
        if self.headers.get('Cookie'):
            prepared_request.headers['Cookie'] = self.headers['Cookie']


class CastRelay:
    """Expose only explicitly registered media URLs until playback stops.

    No file browsing or arbitrary URL parameter is exposed. Each playback has
    an unguessable path, a selected LAN interface, and its own HTTP server.
    HLS playlists register their referenced segments, keys and sub-playlists.

    ``headers`` are given, perhaps empty, for a provider's stream. They are
    sent to the provider and never to the receiver.
    """

    def __init__(self, source, receiver, bind_address=None, headers=None):
        self.source = source
        self._headers = headers
        # A provider's stream list, whatever type the provider calls it.
        self._list = ''
        self.address = bind_address or local_address(receiver)
        self._paths = {}
        self._lock = threading.Lock()
        self._responses = set()
        self._closed = threading.Event()
        self._root = '/' + secrets.token_urlsafe(24) + '/'
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                relay._serve(self, False)

            def do_HEAD(self):
                relay._serve(self, True)

            def do_OPTIONS(self):
                with relay._lock:
                    allowed = self.path in relay._paths and not relay._closed.is_set()
                if not allowed:
                    self.send_error(404)
                    return
                self.send_response(204)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Access-Control-Allow-Methods', 'GET, HEAD, OPTIONS')
                self.send_header('Access-Control-Allow-Headers', 'Range')
                self.end_headers()

            def log_message(self, *_args):
                pass  # Neither upstream credentials nor playback tokens enter logs.

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows this lets two servers listen on one port, and the TV reach the wrong one.
            allow_reuse_address = sys.platform != 'win32'
            address_family = socket.AF_INET6 if ':' in relay.address else socket.AF_INET

            def server_bind(self):
                # HTTPServer also looks up the computer's name, which nothing here
                # uses: 10 seconds on a network whose router does not answer.
                socketserver.TCPServer.server_bind(self)
                self.server_name, self.server_port = self.server_address[:2]

        # Whether the receiver has asked for anything: if not, it cannot reach this computer.
        self.requested = False
        # Convert the stream on the way; see cast_convert.
        self.convert = False
        self._processes = set()
        self._server = None
        for port in (*RELAY_PORTS, 0):
            try:
                self._server = Server((self.address, port), Handler)
                break
            except OSError:
                # Taken, by a stream that is ending or another program; any port is the last resort.
                if port == 0:
                    raise
        host = f'[{self.address}]' if ':' in self.address else self.address
        self.origin = f'http://{host}:{self._server.server_port}'
        self.url = self._register(source)
        self.content_type = media_type('', source)
        self.detected_content_type = ''
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={'poll_interval': 0.05}, daemon=True)
        self._thread.start()

    def _register(self, url):
        if urlsplit(url).scheme not in ('http', 'https'):
            raise ValueError('The stream references an unsupported URL')
        with self._lock:
            if len(self._paths) >= 10000:
                raise ValueError('The stream playlist has too many resources')
            # Reuse live playlist entries rather than growing for each refresh.
            for path, existing in self._paths.items():
                if existing == url:
                    return self.origin + path
            path = self._root + secrets.token_urlsafe(12)
            self._paths[path] = url
        return self.origin + path

    def _session(self, url):
        session = requests.Session() if self._headers is None else _ProviderSession()
        configure_session(session, url)
        # After it, since it names this app.
        session.headers.update(self._headers or {})
        parsed = urlsplit(url)
        if parsed.username is not None:
            session.auth = TvhHttpAuth(unquote(parsed.username), unquote(parsed.password or ''))
            host = parsed.netloc.rsplit('@', 1)[-1]
            url = urlunsplit(parsed._replace(netloc=host))
        else:
            original = urlsplit(self.source)
            if (original.username is not None
                    and (original.scheme, original.hostname, original.port)
                    == (parsed.scheme, parsed.hostname, parsed.port)):
                session.auth = TvhHttpAuth(unquote(original.username), unquote(original.password or ''))
        return session, url

    def inspect(self):
        """Use HEAD for metadata without opening a second live subscription."""
        if self._headers is not None:
            return self._look()
        session, url = self._session(self.source)
        try:
            with session.head(url, timeout=(3, 3), allow_redirects=True) as response:
                if response.ok:
                    value = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
                    if value and value not in ('application/octet-stream', 'binary/octet-stream'):
                        self.detected_content_type = value
                    self.content_type = media_type(value, response.url)
        except requests.RequestException:
            pass  # Some TV servers implement GET only.
        finally:
            session.close()
        return self.content_type

    def _look(self):
        """Tell a provider's stream by how it begins. Few of them answer HEAD, and their types are often wrong."""
        session, url = self._session(self.source)
        try:
            with self._open(session, url) as response:
                kind = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
                begins = next(response.iter_content(188), b'')
                if begins.lstrip(b'\xef\xbb\xbf \r\n').startswith(b'#EXTM3U'):
                    kind = _HLS
                    # Each time a portal's own address is opened it begins another stream, so the
                    # list the receiver asks for every few seconds is the one that was found.
                    self.source = self._list = response.url
                    self.url = self._register(response.url)
                elif begins.startswith(b'G'):
                    kind = 'video/mp2t'
                self.content_type = self.detected_content_type = media_type(kind, response.url)
        finally:
            session.close()
        return self.content_type

    def _open(self, session, url):
        """Open a provider's stream, a few times when it is refused."""
        tries = PROVIDER_TRIES if self._headers is not None else 1
        while True:
            response = session.get(url, headers={'Accept-Encoding': 'identity'}, stream=True, timeout=(5, 10))
            tries -= 1
            if response.ok or not tries or self._closed.wait(PROVIDER_WAIT):
                response.raise_for_status()
                return response
            response.close()

    def _playlist(self, body, base):
        text = body.decode('utf-8-sig')
        lines = []
        for line in text.splitlines():
            if line and not line.startswith('#'):
                line = self._register(urljoin(base, line.strip()))
            elif line.startswith('#'):
                line = re.sub(r'URI="([^"]+)"',
                              lambda match: 'URI="' + self._register(urljoin(base, match[1])) + '"', line)
            lines.append(line)
        return ('\n'.join(lines) + '\n').encode('utf-8')

    def _serve(self, handler, head):
        self.requested = True
        with self._lock:
            source = self._paths.get(handler.path)
        if source is None or self._closed.is_set():
            handler.send_error(404)
            return
        if self.convert and source == self.source:
            self._serve_converted(handler, head)
            return
        session, url = self._session(source)
        response = None
        sent = False
        try:
            headers = {'Accept-Encoding': 'identity'}
            if handler.headers.get('Range'):
                headers['Range'] = handler.headers['Range']
            response = session.request('HEAD' if head else 'GET', url, headers=headers,
                                       stream=True, timeout=(5, 10), allow_redirects=True)
            with self._lock:
                if self._closed.is_set():
                    return
                self._responses.add(response)
            kind = (response.headers.get('Content-Type') or media_type('', response.url)).split(';', 1)[0].lower()
            if source == self._list:
                kind = _HLS
            playlist = kind in ('application/vnd.apple.mpegurl', 'application/x-mpegurl',
                                'audio/mpegurl', 'audio/x-mpegurl')
            body = None
            if playlist and not head and response.ok:
                chunks = []
                size = 0
                for chunk in response.iter_content(8192):
                    size += len(chunk)
                    if size > 1024 * 1024:
                        raise ValueError('Stream playlist is too large')
                    chunks.append(chunk)
                body = self._playlist(b''.join(chunks), response.url)
            handler.send_response(response.status_code)
            handler.send_header('Content-Type', kind)
            handler.send_header('Access-Control-Allow-Origin', '*')
            handler.send_header('Access-Control-Expose-Headers', 'Content-Length, Content-Range, Accept-Ranges')
            if body is not None:
                handler.send_header('Content-Length', str(len(body)))
            elif not playlist:
                for name in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
                    if name == 'Content-Length' and response.headers.get('Content-Encoding'):
                        continue
                    if name in response.headers:
                        handler.send_header(name, response.headers[name])
            handler.end_headers()
            sent = True
            if not head:
                if body is not None:
                    handler.wfile.write(body)
                else:
                    for chunk in response.iter_content(8192):
                        if self._closed.is_set():
                            break
                        handler.wfile.write(chunk)
        except (requests.RequestException, OSError, ValueError):
            if not sent:
                try:
                    handler.send_error(502, 'Could not read the TV stream')
                except OSError:
                    pass
        finally:
            if response is not None:
                with self._lock:
                    self._responses.discard(response)
                response.close()
            session.close()

    def _serve_converted(self, handler, head):
        session, url = self._session(self.source)
        response = None
        sent = [False]

        def write(data):
            if not sent[0]:
                sent[0] = True
                self._send_converted_headers(handler)
            handler.wfile.write(data)

        def started(process):
            with self._lock:
                self._processes.add(process)

        try:
            if head:
                self._send_converted_headers(handler)
                return
            response = self._open(session, url)
            with self._lock:
                self._responses.add(response)
            convert(response.iter_content(8192), write, self._closed.is_set, started)
            if not sent[0]:
                raise ValueError('Nothing was converted')
        except (requests.RequestException, OSError, ValueError):
            if not sent[0]:
                try:
                    handler.send_error(502, 'Could not convert the TV stream')
                except OSError:
                    pass
        finally:
            with self._lock:
                self._responses.discard(response)
                self._processes = {process for process in self._processes if process.poll() is None}
            if response is not None:
                response.close()
            session.close()

    @staticmethod
    def _send_converted_headers(handler):
        handler.send_response(200)
        handler.send_header('Content-Type', CONVERTED_TYPE)
        handler.send_header('Access-Control-Allow-Origin', '*')
        handler.end_headers()

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        with self._lock:
            processes = list(self._processes)
        for process in processes:
            process.kill()
        self._server.shutdown()
        self._server.server_close()
        # Wake blocked reads without waiting for their HTTP read timeout.
        with self._lock:
            responses = list(self._responses)
        for response in responses:
            try:
                connection = response.raw._connection
                sock = connection.sock if connection is not None else None
                if sock is None:
                    sock = response.raw._fp.fp.raw._sock
                sock.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):
                pass

