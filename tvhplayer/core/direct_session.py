"""A playlist or account this app reads itself, as a channel source. No Qt imports."""

from __future__ import annotations

from . import features, xtream_media
from .channel_info import channel_key
from .direct_playlist import DirectPlaylist
from .iptv_catalog import StaleCatalog
from .media_catalog import SERIES
from .saved_servers import DIRECT_PREFIX
from .source_session import Capability, CatalogSnapshot, SourceInfo, SourceSession, Stream


def direct_key(source) -> str:
    """How settings name a direct playlist. It is not an address."""
    return DIRECT_PREFIX + source.state_id


# The guide and recording are this app's own, see epg and direct_recordings.
DIRECT_CAPABILITIES = frozenset((Capability.GUIDE, Capability.LOCAL_RECORDING, Capability.CAST))


# A playlist file names its movies and episodes among its channels. An account lists them when asked.
ON_DEMAND_TYPES = ('m3u', 'xc')


def direct_info(source) -> SourceInfo:
    capabilities = DIRECT_CAPABILITIES
    if features.MOVIES_AND_SERIES and source.source_type in ON_DEMAND_TYPES:
        capabilities = capabilities | {Capability.ON_DEMAND}
    return SourceInfo(direct_key(source), source.name, capabilities)


class DirectSession(SourceSession):
    """An M3U playlist, Xtream or portal account, read from its own catalog file."""

    def __init__(self, directory, source, refresh=False, last_key=None, library=None, portals=None, media=None):
        super().__init__()
        self._playlist = DirectPlaylist(directory, source, refresh, last_key, library, portals, media)

    def close(self):
        super().close()
        self._playlist.close()

    def load(self, progress=None):
        self._check()
        playlist = self._playlist
        try:
            first = playlist.get_channels(progress)
        except Exception:
            self._check()
            raise
        self._check()
        return CatalogSnapshot(
            source_id=playlist.source.state_id, revision=playlist.revision, size=playlist.size,
            first=first, open=playlist.open, tags=playlist.tags, counts=playlist.counts,
            group_ids=playlist.group_ids, last_channel=playlist.last_channel,
            details=playlist.details, filtered=playlist.filtered, media=playlist.media,
        )

    def resolve_apart(self, channel, profile=None):
        # The list may have been read again since: the channel is looked up in the one of now.
        catalog = self.load()
        with catalog.open() as reader:
            channel = reader.channel(catalog.revision, channel_key(channel))
        if channel is None:
            raise LookupError('The channel is no longer in the playlist')
        return self.resolve(channel, profile)

    def resolve(self, channel, profile=None):
        self._check()
        url, headers = self._playlist.stream(channel)
        self._check()
        return Stream(url, headers)

    # Movies and series: each question opens the saved list for itself, on the thread that asks.

    def _media(self, question):
        self._check()
        with self._playlist.open() as catalog:
            answer = question(catalog.media, catalog)
        self._check()
        return answer

    def media_sections(self):
        return self._media(lambda _media, catalog: self._playlist._summary(catalog))

    def refresh_media(self, section, progress=None, accept=''):
        self._check()
        playlist = self._playlist
        if playlist.media_context is not None and accept:
            playlist.media_context.accept = accept
        try:
            playlist.refresh_media(section, progress)
        except Exception:
            self._check()
            raise
        return self.media_sections()

    def media_details(self, item):
        return self._media(lambda media, _catalog: media.details(item.section, item.revision, item.key))

    def _with_episodes(self, revision, show):
        """An account's show gets its episodes the first time it is opened."""
        playlist = self._playlist
        if show and playlist.source.source_type == 'xc':
            self._check()
            xtream_media.fetch_episodes(playlist.source, playlist.open, revision, show, lambda: self.closed)

    def media_groups(self, section, revision):
        return self._media(lambda media, _catalog: media.groups(section, revision))

    def media_page(self, section, revision, after=0, group=None, text=''):
        return self._media(lambda media, _catalog: media.page(section, revision, after, group, text, lambda: self.closed))

    def media_seasons(self, revision, show):
        self._with_episodes(revision, show)
        return self._media(lambda media, _catalog: media.seasons(SERIES, revision, show))

    def media_episodes(self, revision, show, season=None, after=0):
        self._with_episodes(revision, show)
        return self._media(lambda media, _catalog: media.episodes(SERIES, revision, show, season, after,
                                                                 lambda: self.closed))

    def media_item(self, section, key):
        def find(media, catalog):
            revision = self._playlist._summary(catalog).section(section).revision
            return media.item(section, revision, key) if revision else None

        return self._media(find)

    def media_next(self, item):
        return self._media(lambda media, _catalog: media.after(item.section, item.revision, item.key))

    def resolve_media(self, item):
        if item.source_id != self._playlist.source.state_id or not item.plays:
            raise StaleCatalog('This title belongs to another source.')

        def find(media, catalog):
            try:
                return media.stream(item.section, item.revision, item.key)
            except StaleCatalog:
                # The list was read again since it was chosen: the same key in the list of now, or nothing.
                revision = self._playlist._summary(catalog).section(item.section).revision
                if not revision or revision == item.revision:
                    raise
                return media.stream(item.section, revision, item.key)

        address, headers = self._media(find)
        if self._playlist.source.source_type == 'xc':
            # Saved without the login, which is put in as it is now.
            address, headers = xtream_media.address(self._playlist.source, item.section, address)
        return Stream(address, headers)
