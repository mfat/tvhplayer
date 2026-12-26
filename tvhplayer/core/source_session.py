"""What the window needs from a channel source, whatever backend provides it.

``SourceInfo`` describes the selected source before anything is opened.
A ``SourceSession`` is one opening of it. Its owner calls ``load`` and
``resolve`` on workers and ``close`` from any thread. ``close`` is final and
idempotent; work that ends later raises ``SourceClosed`` and is dropped.

Every source keeps its own channels. Nothing here merges two of them, and
only ``server_session.ServerSession`` may open a TVHeadend connection. No Qt
here, and no import that leads to a TVHeadend module.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from .iptv_catalog import PAGE_SIZE
from .models import Channel, ChannelTag, EpgEvent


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
    # Whether this app runs it: it has to be started first, and stops with the app.
    runs_here: bool = False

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
    # Whether the list is read a page at a time.
    paged = False

    @property
    def shown_first(self) -> List[Channel]:
        return self.channels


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

    paged = True
    # What a server says of its channels beside the list.
    services = ()

    @property
    def shown_first(self) -> List[Channel]:
        return self.first

    def __post_init__(self):
        if len(self.first) > PAGE_SIZE:
            raise ValueError('The first page is too long')

    def owns(self, channel: Channel) -> bool:
        return str(channel.uuid or '').startswith(self.source_id + '-')


class SourceSession(ABC):
    """One opening of a source."""

    # Whether it holds a connection that the window keeps using: a server's.
    connected = False
    # That connection while it is open, for what only a server is asked.
    backend = None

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

    def resolve_apart(self, channel: Channel, profile: Optional[str] = None) -> Stream:
        """``resolve`` in a session whose list was not loaded, for a channel of an earlier one. Blocks."""
        return self.resolve(channel, profile)

    def events(self, channel: Channel, limit: int = 24) -> List[EpgEvent]:
        """What is on, from now. Only asked of a source that declares ``Capability.GUIDE``. Blocks."""
        raise NotImplementedError


def stream_apart(session, channel, profile=None):
    """The address of ``channel`` now, over a ``session`` of its own, which is closed. Blocks."""
    try:
        return session.resolve_apart(channel, profile)
    finally:
        session.close()
