"""A playlist or account this app reads itself, as a channel source. No Qt imports."""

from __future__ import annotations

from .channel_info import channel_key
from .direct_playlist import DirectPlaylist
from .saved_servers import DIRECT_PREFIX
from .source_session import Capability, CatalogSnapshot, SourceInfo, SourceSession, Stream


def direct_key(source) -> str:
    """How settings name a direct playlist. It is not an address."""
    return DIRECT_PREFIX + source.state_id


# The guide and recording are this app's own, see epg and direct_recordings.
DIRECT_CAPABILITIES = frozenset((Capability.GUIDE, Capability.LOCAL_RECORDING, Capability.CAST))


def direct_info(source) -> SourceInfo:
    return SourceInfo(direct_key(source), source.name, DIRECT_CAPABILITIES)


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
            details=playlist.details, filtered=playlist.filtered,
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
