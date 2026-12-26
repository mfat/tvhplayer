"""The two connections to a server, with what they send kept and what they get made up."""

import json

from builds import optional
from tvhplayer.core.models import ServerConfig

HttpBackend, = optional('core.http_backend', 'HttpBackend')
HtspBackend, = optional('core.htsp_backend', 'HtspBackend')


class _Response:
    def __init__(self, payload=None, status=200):
        self.status_code = status
        self._payload = {} if payload is None else payload
        self.text = json.dumps(self._payload)
        self.content = self.text.encode('utf-8')


class _Session:
    def __init__(self):
        self.calls = []
        self.queue = []
        self.playlists = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        payload = self.queue.pop(0) if self.queue else {}
        return _Response(payload)

    def get(self, url, **kwargs):
        self.calls.append(('GET', url, kwargs))
        response = _Response(status=404)
        if self.playlists:
            response.status_code = 200
            response.text = self.playlists.pop(0)
        return response

    def close(self):
        return None


def _http():
    backend = HttpBackend(ServerConfig(name='box', url='http://127.0.0.1:9981', username='u', password='p'))
    backend._session.close()
    backend._session = _Session()
    return backend


class _Conn:
    def __init__(self):
        self.calls = []
        self.replies = {}
        self._sock = object()
        self.webroot = ''

    def rpc(self, method, args=None, on_async=None, timeout=None):
        self.calls.append((method, args))
        return self.replies.get(method, {'success': 1})


def _htsp():
    backend = HtspBackend(ServerConfig(
        name='box',
        url='http://127.0.0.1:9981',
        username='u',
        password='p',
        protocol='htsp',
    ))
    conn = _Conn()
    backend._conn = conn
    backend._ready = True
    backend._metadata = True
    return backend, conn
