"""The two kinds of source the app comes with: playlists it reads itself, and TVHeadend servers.

Each gets what it needs when it is made and knows nothing of the window. Both
have pages of their own in TV Sources and Add TV Source, which save through here.
"""

try:
    from .core.direct_session import DirectSession, direct_info
    from .core.playlist_source import PlaylistSource
    from .core.sources import SourceProvider
    from .core.tvheadend import ServerSession, server_info
except ImportError:
    from core.direct_session import DirectSession, direct_info
    from core.playlist_source import PlaylistSource
    from core.sources import SourceProvider
    from core.tvheadend import ServerSession, server_info

IPTV_TYPES = {'m3u': 'Playlist', 'xc': 'Xtream Codes', 'stalker': 'Stalker portal'}


class ServerProvider(SourceProvider):
    id = 'tvheadend'
    plain_page = False

    def __init__(self, servers, open_backend, services=lambda: False):
        """``servers()`` are those that can be used now, ``open_backend(server)`` connects to one, and
        ``services()`` says whether a load reads what kind each channel is, which takes longer."""
        self._servers, self._open_backend, self._services = servers, open_backend, services

    def entries(self):
        return list(self._servers())

    def info(self, entry):
        return server_info(entry)

    def open(self, entry, refresh=False, last_key=None):
        return ServerSession(dict(entry), self._open_backend, services=self._services())

    def label(self, entry):
        return 'server', "TVHeadend"


class PlaylistProvider(SourceProvider):
    """``sources`` are the playlists and accounts, ``PlaylistSource`` objects that are changed in place."""

    id = 'playlist'
    plain_page = False
    SAVED = ('state_id', 'name', 'location', 'source_type', 'request_headers', 'server', 'update_every',
             'last_updated', 'max_streams', 'expires', 'account_status', 'account_checked')
    # Settings by state_id that belong to a playlist and go with it.
    BESIDE = ('direct_groups', 'playlist_languages')

    def __init__(self, features, config):
        """``features`` has the folder of the lists, the library and the portals; ``config()`` is the settings."""
        self._features, self._config = features, config
        self.sources = [PlaylistSource.from_dict(raw) for raw in config().get('direct_playlists') or []
                        if isinstance(raw, dict) and raw.get('location')]

    def entries(self):
        return list(self.sources)

    def info(self, entry):
        return direct_info(entry)

    def open(self, entry, refresh=False, last_key=None):
        features = self._features
        return DirectSession(features.directory, entry, refresh, last_key, features.library, features.portals,
                             features.media_context(source=entry if refresh else None))

    def label(self, entry):
        return 'playlist', IPTV_TYPES.get(entry.source_type, 'IPTV')

    def put(self, entry):
        """Save a new one, or one in place of that with the same ID, last in the list."""
        self.sources = [item for item in self.sources if item.state_id != entry.state_id] + [entry]
        self.store()

    def store(self):
        """Put the sources as they are now in the settings, and tell who uses their accounts."""
        # Movies and Series are written only where the user turned one off, so that settings without them stay as they were.
        self._config()['direct_playlists'] = [
            dict({key: getattr(item, key) for key in self.SAVED},
                 **{key: False for key in ('movies', 'series') if not getattr(item, key)}) for item in self.sources]
        self._features.accounts_changed(self.sources)

    def remove(self, entry):
        """Take it out of the settings. Its files go with ``forget``, once nothing reads them."""
        self.sources.remove(entry)
        for kept in self.BESIDE:
            (self._config().get(kept) or {}).pop(entry.state_id, None)
        self.store()

    def forget(self, entry):
        self._features.remove_source(entry)
