"""Online guides for the empty channels of a TVHeadend server on another computer, when the user wants them.

Servers on this computer take such guides themselves; see ``core.guide_update``.
"""

import hashlib
import threading
import time

from PyQt6.QtCore import QObject, QTimer

try:
    from .core.epg import GUIDE_SECONDS
    from .core.filled_guide import FilledBackend, channels_without_guide, server_channel_key
    from .core.models import EpgQuery
    from .core.playlist_sync import account_key, server_key
    from .core.xmltv import is_local_server
except ImportError:
    from core.epg import GUIDE_SECONDS
    from core.filled_guide import FilledBackend, channels_without_guide, server_channel_key
    from core.models import EpgQuery
    from core.playlist_sync import account_key, server_key
    from core.xmltv import is_local_server

CHECK_MS = 10 * 60 * 1000
RETRY_SECONDS = 1800


class ServerGuide(QObject):
    """``host`` is the main window. It fills the server whose channels are shown."""

    def __init__(self, host, epg, workers):
        super().__init__(host)
        self.host, self.epg, self.workers = host, epg, workers
        self._stop = None
        # The server whose guides are being looked for.
        self._filling = ''
        self._retry = {}
        # The user just turned it on and is waiting to hear.
        self._asked = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(CHECK_MS)

    @staticmethod
    def offered(server):
        """Only for a server that TVHplayer cannot give a guide to."""
        return bool(server) and not is_local_server(server)

    def _keys(self):
        return self.host.config.get('filled_servers') or []

    def is_on(self, server):
        return self.offered(server) and server_key(server) in self._keys()

    def guide(self, server):
        ident = 'server:' + hashlib.sha256(server_key(server).encode()).hexdigest()[:32]
        return self.epg.source(ident, server_channel_key)

    def set_on(self, server, on):
        key = server_key(server)
        self.host.config['filled_servers'] = [item for item in self._keys() if item != key] + [key] * bool(on)
        self.host.save_config()
        shown = server_key(self.host.current_server() or {}) == key
        if shown or self._filling == key:
            # What the server shown is getting goes on when this is another.
            self.stop()
        if on:
            self._retry.clear()
            # Those of a server that is not shown are looked for when it is.
            if shown:
                self._asked = True
                self.host.statusbar.showMessage('Looking for TV guides online…')
                self.refresh()
        else:
            self.workers.in_turn(self.guide(server).erase, lambda _result, _error: self._show())

    def fill(self, server, backend):
        """``backend`` with the online programmes, for a server that is to have them."""
        if not self.is_on(server):
            return backend
        return FilledBackend(backend, self.guide(server), self.host._channels)

    def opener(self, server):
        """How the guide window connects: None for as always."""
        if not self.is_on(server):
            return None
        return lambda _server: self.fill(server, self.host._open_channel_backend(server))

    def refresh(self):
        """Update the guides of the server shown when they are old."""
        server, host = self.host.current_server(), self.host
        if self._stop is not None or self.workers.closed or not self.is_on(server) or not host._channels:
            return
        key = server_key(server)
        if self._retry.get(key, 0) > time.monotonic() or host._channels_server != account_key(server):
            return
        stop = self._stop = threading.Event()
        self._filling = key
        guide, channels, tags = self.guide(server), list(host._channels), list(host._channel_tags)
        cache, open_backend = str(host.guide_cache().folder), host._open_channel_backend

        def update():
            info = guide.info()
            if info and 0 <= time.time() - info[2] < GUIDE_SECONDS:
                return None
            backend = open_backend(server)
            try:
                empty = channels_without_guide(channels, tags, backend.query_epg(EpgQuery(mode='now')))
            finally:
                backend.close()
            if stop.is_set():
                return None
            guide.refresh('', cancelled=stop.is_set, online={'channels': empty, 'cache': cache, 'assigned': []})
            return len(guide.wanted(channels).first)

        def updated(found, error):
            if stop is not self._stop:
                return
            self._stop = None
            asked, self._asked = self._asked, False
            if error is not None:
                self._retry[key] = time.monotonic() + RETRY_SECONDS
                host.statusbar.showMessage(f'TV guides could not be found online. {error}')
            elif found is not None and server_key(host.current_server() or {}) == key:
                self._show()
                if asked:
                    host.statusbar.showMessage(
                        'No TV guides were found online for this server.' if not found else
                        'TV guides were found online for 1 channel.' if found == 1 else
                        f'TV guides were found online for {found} channels.')

        self.workers.apart(update, updated)

    def _show(self):
        host = self.host
        if host._direct_source() is not None:
            return
        if host._channels and host._wants_now_next():
            host._start_now_next_fetch()
        window = getattr(host, '_guide', None)
        if window is not None:
            window.programmes_changed()

    def servers_changed(self, servers):
        """Forget servers that were removed."""
        keys = {server_key(server) for server in servers}
        for key in [key for key in self._keys() if key not in keys]:
            self.host.config['filled_servers'] = [item for item in self._keys() if item != key]
            self.workers.in_turn(self.guide({'url': key}).erase)

    def stop(self):
        if self._stop is not None:
            self._stop.set()
            self._stop = None

    def shutdown(self):
        self._timer.stop()
        self.stop()
