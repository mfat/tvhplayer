"""The two kinds of source the app comes with: playlists it reads itself, and TVHeadend servers.

They read the window's own lists, which is where both are edited and saved.
"""

try:
    from .core.tvheadend import server_info, ServerSession
    from .core.sources import SourceProvider
    from .sources_panel import IPTV_TYPES
except ImportError:
    from core.tvheadend import server_info, ServerSession
    from core.sources import SourceProvider
    from sources_panel import IPTV_TYPES


class ServerProvider(SourceProvider):
    id = 'tvheadend'
    plain_page = False

    def __init__(self, host):
        self._host = host

    def entries(self):
        return list(self._host.servers)

    def info(self, entry):
        return server_info(entry)

    def open(self, entry, refresh=False, last_key=None):
        return ServerSession(dict(entry))

    def label(self, entry):
        return 'server', "TVHeadend"


class PlaylistProvider(SourceProvider):
    id = 'playlist'
    plain_page = False

    def __init__(self, host):
        self._host = host

    def entries(self):
        return self._host.direct_sources()

    def info(self, entry):
        return self._host._source_info(entry)

    def open(self, entry, refresh=False, last_key=None):
        return self._host._open_source_session(entry, refresh, last_key)

    def label(self, entry):
        return 'playlist', IPTV_TYPES.get(entry.source_type, 'IPTV')
