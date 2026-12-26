"""What the window needs from a channel source, whatever backend provides it.

``SourceInfo`` describes the selected source before anything is opened.
A ``SourceSession`` is one opening of it. Its owner calls ``load`` and
``resolve`` on workers and ``close`` from any thread. ``close`` is final and
idempotent; work that ends later raises ``SourceClosed`` and is dropped.

Every source keeps its own channels. Nothing here merges two of them, and
only ``ServerSession`` may open a TVHeadend connection. No Qt here.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from .backend import create_backend
from .channel_info import channel_key
from .direct_playlist import DirectPlaylist
from .iptv_catalog import PAGE_SIZE
from .models import Channel, ChannelTag
from .playlist_sync import account_key

DIRECT_PREFIX = 'direct:'


class Capability(Enum):
    """Optional actions. Loading and playing channels are not optional."""

    GUIDE = 'guide'
    SERVER_RECORDING = 'server recording'
    LOCAL_RECORDING = 'local recording'
    CAST = 'cast'
    ADMINISTRATION = 'administration'


class SourceClosed(Exception):
    """The session was closed before the work ended. Nobody waits for the result."""

    def __init__(self):
        super().__init__('Channel fetch cancelled')


@dataclass(frozen=True)
class SourceInfo:
    """The selected source. ``key`` tells sources apart and is saved in settings."""

    key: str = field(repr=False)
    name: str
    capabilities: frozenset = frozenset()

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities


@dataclass(frozen=True)
class Stream:
    """What the player opens. Both parts can hold a login, so neither is printed."""

    url: str = field(repr=False)
    headers: Dict[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ServerSnapshot:
    """A server's whole channel list. ``backend`` keeps it up to date."""

    channels: List[Channel] = field(repr=False)
    tags: List[ChannelTag] = field(repr=False)
    services: List[dict] = field(repr=False)


@dataclass(frozen=True)
class CatalogSnapshot:
    """One committed revision of a channel list too long to load at once.

    Channel uuids start with ``source_id`` and a dash. ``tags`` are numbered
    from 1 in order; ``counts`` and ``group_ids`` use those numbers. ``open``
    returns a context manager around a reader with the ``page``, ``select``
    and ``find`` of ``iptv_catalog.Catalog``. A reader stays on the thread that opened it.
    """

    source_id: str
    revision: str
    size: int
    first: List[Channel] = field(repr=False)
    open: Callable[[], Any] = field(repr=False)
    tags: List[ChannelTag] = field(default_factory=list, repr=False)
    counts: Dict[int, int] = field(default_factory=dict, repr=False)
    group_ids: Dict[str, int] = field(default_factory=dict, repr=False)
    last_channel: Optional[Channel] = field(default=None, repr=False)
    # What the provider said beside the channels; the guide address can hold a login.
    details: Dict[str, str] = field(default_factory=dict, repr=False)
    # Whether the user left channels out, so that rows are not the playlist's own.
    filtered: bool = False

    def __post_init__(self):
        if len(self.first) > PAGE_SIZE:
            raise ValueError('The first page is too long')

    def owns(self, channel: Channel) -> bool:
        return str(channel.uuid or '').startswith(self.source_id + '-')


class SourceSession(ABC):
    """One opening of a source."""

    def __init__(self):
        self._closed = threading.Event()

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def close(self) -> None:
        self._closed.set()

    def _check(self) -> None:
        if self.closed:
            raise SourceClosed

    @abstractmethod
    def load(self, progress: Callable[[str], None] = None):
        """Return a ``ServerSnapshot`` or a ``CatalogSnapshot``. Blocks."""

    @abstractmethod
    def resolve(self, channel: Channel, profile: Optional[str] = None) -> Stream:
        """Return the address of a channel from this source. Blocks."""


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


def direct_key(source) -> str:
    """How settings name a direct playlist. It is not an address."""
    return DIRECT_PREFIX + source.state_id


# The guide and recording are this app's own, see epg and direct_recordings.
DIRECT_CAPABILITIES = frozenset((Capability.GUIDE, Capability.LOCAL_RECORDING, Capability.CAST))


def direct_info(source) -> SourceInfo:
    return SourceInfo(direct_key(source), source.name, DIRECT_CAPABILITIES)


class DirectSession(SourceSession):
    """An M3U playlist, Xtream or portal account, read from its own catalog file."""

    def __init__(self, directory, source, refresh=False, last_key=None, library=None, portals=None):
        super().__init__()
        self._playlist = DirectPlaylist(directory, source, refresh, last_key, library, portals)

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

    def resolve(self, channel, profile=None):
        self._check()
        url, headers = self._playlist.stream(channel)
        self._check()
        return Stream(url, headers)


def stream_apart(session, channel, profile=None):
    """The address of ``channel`` now, over a ``session`` of its own, which is closed. Blocks."""
    try:
        if isinstance(session, DirectSession):
            catalog = session.load()
            with catalog.open() as reader:
                channel = reader.channel(catalog.revision, channel_key(channel))
            if channel is None:
                raise LookupError('The channel is no longer in the playlist')
        return session.resolve(channel, profile)
    finally:
        session.close()
