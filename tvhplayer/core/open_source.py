"""The one source that is open in the window, and who closes it. No Qt imports.

A load opens a session of its own. ``OpenSource.adopt`` takes it over once its
list is shown, with a server's connection still inside, so nothing is read a
second time. Whatever was open before is closed then, exactly once. Everything
else that needs a source at the same time, such as another pane, a recording or
a television, opens and closes its own through the registry.

Used on the GUI thread. Closing a session is quick and may be done there.
"""

from __future__ import annotations

from typing import Any, Optional

from .source_session import SourceSession


def close_session(session: SourceSession) -> None:
    """Close a session whatever state its connection is in."""
    try:
        session.close()
    except Exception as error:
        # Broken already. The next source must open all the same.
        print(f'Debug: Could not close a source: {type(error).__name__}')


class OpenSource:
    def __init__(self):
        self._session: Optional[SourceSession] = None
        self._name: Any = None

    @property
    def session(self) -> Optional[SourceSession]:
        return self._session

    @property
    def backend(self):
        """A server's connection, or None for other sources."""
        return self._session.backend if self._session is not None else None

    @property
    def name(self):
        """What ``adopt`` was told this is: for a server also its address and login."""
        return self._name

    def adopt(self, session: Optional[SourceSession], name=None) -> None:
        """Own ``session`` from now on, and close the one before it."""
        previous, self._session, self._name = self._session, session, name if session is not None else None
        if previous is None or previous is session:
            return
        close_session(previous)

    def close(self) -> None:
        self.adopt(None)
