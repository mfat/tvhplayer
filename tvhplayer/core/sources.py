"""The kinds of TV source the app knows, and every source saved of each. No Qt imports.

A ``SourceProvider`` stands for one kind. The window lists, finds and opens
sources only through the ``SourceRegistry``, so another kind needs no change
there. Entries belong to their provider: what is in one, and where it is
saved, is not for anyone else. Used on the GUI thread, except ``open``'s
result, which is a ``SourceSession`` with rules of its own.
"""

from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, List, Optional

from .source_session import SourceInfo, SourceSession


class SourceProvider(ABC):
    """One kind of source. ``id`` is saved in settings and never changes."""

    id = ''

    @abstractmethod
    def entries(self) -> List[Any]:
        """What is saved and can be used now, in the order to list it. Fast: nothing is opened."""

    @abstractmethod
    def info(self, entry) -> SourceInfo:
        """Its key, name and capabilities. The key stays when the entry is edited, moved or renamed."""

    @abstractmethod
    def open(self, entry, refresh: bool = False, last_key: Optional[str] = None) -> SourceSession:
        """A new session of ``entry``. Nothing is read before it is loaded; whoever asked closes it.

        ``refresh`` reads the list again where there is a saved one. ``last_key`` is the
        channel to find first.
        """

    # Its name in Add TV Source and one short sentence under it. Without a name it is not
    # offered there: servers and playlists have pages of their own.
    add_name = add_words = ''
    # Whether TV Sources shows the general page, with Edit and Remove, for its entries.
    plain_page = True

    def add(self, parent) -> Optional[str]:
        """Ask the user for a new entry and save it. Its key, or None when they gave up."""
        return None

    def edit(self, entry, parent) -> bool:
        """Let the user change ``entry``, and save it. Whether anything changed. Its key stays."""
        return False

    def remove(self, entry) -> None:
        """Take ``entry`` out of what is saved. The user has agreed."""
        raise NotImplementedError

    def forget(self, entry) -> None:
        """Delete what was read from an entry that was removed. Called last, when nothing uses it."""

    def label(self, entry):
        """``(icon, words)``: which picture it has in the list, and what kind it is."""
        return 'playlist', ''

    def ready(self, entry) -> str:
        """Why it cannot be opened just now, or ''."""
        return ''


@dataclass(frozen=True)
class SavedSource:
    """One entry of one provider."""

    provider: SourceProvider = field(repr=False)
    # It can hold a login.
    entry: Any = field(repr=False)
    info: SourceInfo

    @property
    def key(self) -> str:
        return self.info.key

    def open(self, refresh=False, last_key=None) -> SourceSession:
        return self.provider.open(self.entry, refresh, last_key)

    def apart(self) -> 'SavedSource':
        """The same source as it is now, for work that goes on while the user edits or removes it."""
        return SavedSource(self.provider, copy.deepcopy(self.entry), self.info)


class SourceRegistry:
    """Every provider, in the order their sources are listed."""

    def __init__(self):
        self._providers = []

    def register(self, provider: SourceProvider) -> None:
        if not provider.id:
            raise ValueError('A provider needs an id')
        if self.provider(provider.id) is not None:
            raise ValueError(f'There is a provider {provider.id} already')
        self._providers.append(provider)

    def provider(self, name: str) -> Optional[SourceProvider]:
        return next((provider for provider in self._providers if provider.id == name), None)

    def addable(self) -> List[SourceProvider]:
        """Those Add TV Source offers besides what it knows itself."""
        return [provider for provider in self._providers if provider.add_name]

    def all(self) -> List[SavedSource]:
        return [SavedSource(provider, entry, provider.info(entry))
                for provider in self._providers for entry in provider.entries()]

    def find(self, key: Optional[str]) -> Optional[SavedSource]:
        """The source saved as ``key``, or None once it is removed."""
        return next((source for source in self.all() if source.key == key), None) if key else None
