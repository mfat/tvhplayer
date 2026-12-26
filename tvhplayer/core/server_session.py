"""A TVHeadend server as a channel source. No Qt imports.

It is apart from ``source_session``, so that playing a playlist loads nothing
of TVHeadend.
"""

from __future__ import annotations

import threading

from .backend import create_backend
from .saved_servers import account_key
from .source_session import Capability, ServerSnapshot, SourceClosed, SourceInfo, SourceSession, Stream

SERVER_CAPABILITIES = frozenset(Capability)


def server_info(server) -> SourceInfo:
    return SourceInfo(account_key(server), server.get('name') or '', SERVER_CAPABILITIES)


class ServerSession(SourceSession):
    """A TVHeadend server over HTTP or HTSP.

    ``backend`` is the whole server interface, for the guide, recording, live
    updates and administration. Whoever takes it with ``detach`` closes it.
    """

    def __init__(self, server=None, open_backend=create_backend, services=False, backend=None):
        super().__init__()
        self._server = server
        self._open_backend = open_backend
        self._services = services
        self._lock = threading.Lock()
        self.backend = backend

    def close(self):
        with self._lock:
            super().close()
            backend, self.backend = self.backend, None
        if backend is not None:
            backend.close()

    def detach(self):
        with self._lock:
            backend, self.backend = self.backend, None
        return backend

    def _connect(self):
        self._check()
        if self.backend is not None:
            return self.backend
        backend = self._open_backend(self._server)
        with self._lock:
            if not self.closed:
                self.backend = backend
                return backend
        # Closed while it was opening: close() had nothing to close yet.
        backend.close()
        raise SourceClosed

    def load(self, progress=None):
        backend = self._connect()
        channels = backend.get_channels()
        self._check()
        # Everything after the channels is optional. A server that refuses
        # one (the service grid needs admin rights) leaves that part empty.
        tags, services = [], []
        try:
            tags = [tag for tag in backend.list_channel_tags() if tag.enabled]
        except Exception as error:
            print(f"Debug: Could not load channel tags: {error}")
        self._check()
        if self._services:
            try:
                services = backend.list_channel_services()
            except Exception as error:
                print(f"Debug: Could not load channel services: {error}")
            self._check()
        return ServerSnapshot(channels, tags, services)

    def resolve(self, channel, profile=None):
        url = self._connect().stream_url(channel, profile=profile or None)
        self._check()
        return Stream(url)
