"""What can be gone on with: unfinished movies, and for each show the episode to watch next. No Qt imports.

Put together from what was watched (``media_state``) and the list of now, which a session
answers for. A title whose key is no longer in the list, or under whose key the list has
something else now, is left out and kept: it comes back when the list has it again.
"""

from dataclasses import dataclass
from typing import Optional

from .media_catalog import MOVIES, SERIES, MediaItem
from .media_state import same_title
from .playlist import MOVIE


@dataclass(frozen=True)
class Resumable:
    """A movie or an episode to go on with, from ``position`` seconds; 0 for one not begun."""

    item: MediaItem
    position: float = 0.0
    duration: float = 0.0
    # The episode that follows one the user finished.
    is_next: bool = False
    # A show of an account whose episodes are not listed yet: ``item`` is the show, and
    # ``episode`` the key of the one that was watched, to look for once the show is opened.
    episode: str = ''
    updated: float = 0.0

    @property
    def unopened(self):
        return bool(self.episode)


def continue_watching(session, state, source_id, limit=20):
    """Newest first, at most ``limit``. ``session`` is the source's; may block, and asks no provider."""
    found = []
    for saved in state.recent(source_id, limit * 2):
        if len(found) >= limit:
            break
        section = MOVIES if saved.kind == MOVIE else SERIES
        item = session.media_item(section, saved.key)
        if item is None:
            show: Optional[MediaItem] = session.media_item(SERIES, saved.show) if saved.show else None
            if show is not None:
                # Its episodes are asked for when it is opened, not for this list.
                found.append(Resumable(show, saved.position if saved.resumes else 0.0, saved.duration,
                                       saved.watched, saved.key, saved.updated))
            continue
        if not same_title(saved, item):
            continue
        if saved.resumes:
            found.append(Resumable(item, saved.position, saved.duration, updated=saved.updated))
        elif saved.watched and saved.show:
            following = session.media_next(item)
            if following is None:
                continue
            seen = state.get(source_id, following.kind, following.key)
            if seen is not None and seen.watched:
                continue
            found.append(Resumable(following, seen.position if seen is not None and seen.resumes else 0.0,
                                   seen.duration if seen is not None else 0.0, True, updated=saved.updated))
    return found
