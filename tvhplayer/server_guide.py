"""Online guides for the empty channels of a TVHeadend server on another computer, when the user wants them.

Servers on this computer take such guides themselves; see ``core.guide_update``.
"""

import hashlib
import threading
import time

from PyQt6.QtCore import QObject, QTimer

try:
    from .core.epg import GUIDE_SECONDS
    from .core.filled_guide import FilledBackend, channels_without_guide, server_channel_key, without_programmes
    from .core.models import EpgQuery
    from .core.playlist_sync import server_key
    from .core.xmltv import is_local_server
    from .direct_features import GuideState
except ImportError:
    from core.epg import GUIDE_SECONDS
    from core.filled_guide import FilledBackend, channels_without_guide, server_channel_key, without_programmes
    from core.models import EpgQuery
    from core.playlist_sync import server_key
    from core.xmltv import is_local_server
    from direct_features import GuideState

CHECK_MS = 10 * 60 * 1000
RETRY_SECONDS = 1800
FROM_SERVER = 'From the server'


class ServerGuide(QObject):
    """``host`` is the main window. It fills the server whose channels are shown."""

    def __init__(self, host, epg, workers):
        super().__init__(host)
        self.host, self.epg, self.workers = host, epg, workers
        # {server key: stop of its search}, and who waits for the end of it.
        self._stops = {}
        self._waiting = {}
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
        # What another server is getting goes on.
        self._cancel(key)
        if on:
            self._retry.pop(key, None)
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
        if self.workers.closed or not self.is_on(server) or not host._channels:
            return
        key = server_key(server)
        if self.updating(server) or self._retry.get(key, 0) > time.monotonic() or host._channels_server != key:
            return
        self._search(server, list(host._channels), list(host._channel_tags))

    def updating(self, server):
        return server_key(server) in self._stops

    def update(self, server, done):
        """Look for the guides of any server again. ``done`` gets what went wrong, or ''."""
        if self.workers.closed or not self.is_on(server):
            done('')
            return
        self._waiting.setdefault(server_key(server), []).append(done)
        if not self.updating(server):
            self._search(server, force=True)

    def _search(self, server, channels=None, tags=(), force=False):
        """The channels are asked of the server when they are not given."""
        host, key = self.host, server_key(server)
        stop = self._stops[key] = threading.Event()
        guide, cache, open_backend = self.guide(server), str(host.guide_cache().folder), host._open_channel_backend

        def update():
            info = guide.info()
            if stop.is_set() or not force and info and 0 <= time.time() - info[2] < GUIDE_SECONDS:
                return None
            backend = open_backend(server)
            try:
                listed, groups = (backend.get_channels(), backend.list_channel_tags()) if channels is None else (channels, tags)
                empty = channels_without_guide(listed, groups, backend.query_epg(EpgQuery(mode='now')))
            finally:
                backend.close()
            if stop.is_set():
                return None
            guide.refresh('', cancelled=stop.is_set, online={'channels': empty, 'cache': cache, 'assigned': []})
            return len(guide.wanted(listed).first)

        def updated(found, error):
            if stop is not self._stops.get(key):
                return
            del self._stops[key]
            shown = server_key(host.current_server() or {}) == key
            asked = shown and self._asked
            if shown:
                self._asked = False
            if error is not None:
                self._retry[key] = time.monotonic() + RETRY_SECONDS
                host.statusbar.showMessage(f'TV guides could not be found online. {error}')
            elif found is not None and shown:
                self._show()
                if asked:
                    host.statusbar.showMessage(
                        'No TV guides were found online for this server.' if not found else
                        'TV guides were found online for 1 channel.' if found == 1 else
                        f'TV guides were found online for {found} channels.')
            self._tell(key, str(error) if error is not None else '')

        # After what was asked before it, such as forgetting the old ones.
        self.workers.in_turn(lambda: None, lambda _result, _error: self.workers.apart(update, updated))

    def _tell(self, key, problem):
        for done in self._waiting.pop(key, ()):
            done(problem)

    def state(self, server, done):
        """``done(GuideState, problem)``: which channels of any server have programmes, and from where."""
        guide, on, open_backend = self.guide(server), self.is_on(server), self.host._open_channel_backend

        def read():
            backend = open_backend(server)
            try:
                channels, events = backend.get_channels(), backend.query_epg(EpgQuery(mode='now'))
            finally:
                backend.close()
            empty = without_programmes(channels, events)
            found = guide.wanted(empty).first if on else {}
            missing = {id(channel) for channel in empty}
            return GuideState([
                (str(channel.uuid), channel.name,
                 found.get(channel.uuid, (None,))[0] if id(channel) in missing else FROM_SERVER)
                for channel in channels], guide.info() is None, '')

        self.workers.apart(read, lambda state, error: done(state, str(error) if error is not None else ''))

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
            self._cancel(key)
            self.workers.in_turn(self.guide({'url': key}).erase)

    def _cancel(self, key):
        stop = self._stops.pop(key, None)
        if stop is not None:
            stop.set()
            self._tell(key, '')

    def stop(self):
        self._waiting.clear()
        for key in list(self._stops):
            self._cancel(key)

    def shutdown(self):
        self._timer.stop()
        self.stop()
