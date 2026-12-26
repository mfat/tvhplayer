"""What a pane plays, and how far a movie or an episode has been watched while it plays. No Qt imports.

A pane plays one target: a channel, a recording, a movie or an episode. A movie or an
episode keeps the source it came from, so that it is opened again with that source's login,
and never poses as a channel or a recording.

``Watching`` follows one start of a movie or episode. It decides when the position is
written down and, at the end, whether the title was finished.
"""

import time
from dataclasses import dataclass
from typing import Any, Optional

from .playlist import EPISODE, MOVIE

LIVE, RECORDING = 'live', 'recording'

# How often the position of a playing title is written down.
SAVE_EVERY = 15.0
# The end of a title: its last twentieth, never less than a minute. Leaving it there is having finished.
CLOSING_SHARE, CLOSING_SECONDS = 0.05, 60.0

# Why a title stopped playing.
ENDED = 'ended'            # the stream ran to its end
FAILED = 'failed'          # the stream broke
STOPPED = 'stopped'        # the user stopped it
REPLACED = 'replaced'      # something else was started in the pane
CLOSED = 'closed'          # the pane or the window was closed
PREEMPTED = 'preempted'    # the account's one stream was needed elsewhere
REASONS = (ENDED, FAILED, STOPPED, REPLACED, CLOSED, PREEMPTED)


@dataclass(frozen=True)
class PlaybackTarget:
    """What one pane plays. Exactly one of the four kinds, with what belongs to it."""

    kind: str
    # The key of the source it came from, for a channel, a movie or an episode. A recording names none.
    source_key: str = ''
    # A ``Channel``, a recording's entry, or a ``MediaItem``.
    subject: Any = None

    @classmethod
    def live(cls, source_key, channel):
        return cls(LIVE, source_key, channel)

    @classmethod
    def recording(cls, entry):
        return cls(RECORDING, '', entry)

    @classmethod
    def media(cls, source_key, item):
        if item.kind not in (MOVIE, EPISODE):
            raise ValueError('Only a movie or an episode plays')
        return cls(item.kind, source_key, item)

    @property
    def is_media(self):
        return self.kind in (MOVIE, EPISODE)

    @property
    def finite(self):
        """Whether it has a beginning and an end: everything but a channel."""
        return self.kind != LIVE

    @property
    def title(self):
        return getattr(self.subject, 'name', '') or ''


def closing_stretch(duration):
    """How many of the last seconds count as the end, or 0 where the length is not known."""
    if not duration or duration <= 0:
        return 0.0
    # Of a title shorter than two minutes, no more than its second half.
    return min(max(duration * CLOSING_SHARE, CLOSING_SECONDS), duration / 2)


def at_the_end(position, duration):
    stretch = closing_stretch(duration)
    return bool(stretch) and position is not None and position >= duration - stretch


@dataclass(frozen=True)
class Outcome:
    # The title counts as watched.
    watched: bool
    # It ran to its end by itself, so the next episode may be offered.
    offer_next: bool
    position: float
    duration: float


class Watching:
    """One start of a movie or an episode.

    ``save(item, position, duration, generation, sequence, watched)`` writes down, on whatever
    thread it likes. A later start has a higher ``generation`` and a later report a higher
    ``sequence``, so whoever writes can drop a report that arrives after a newer one.
    """

    def __init__(self, item, save, clock=time.monotonic, generation=None):
        self.item, self._save, self._clock = item, save, clock
        # Later starts count higher also after the program was closed in between.
        self.generation = time.time_ns() if generation is None else generation
        self._sequence = 0
        self._saved_at = None
        self.position: Optional[float] = None
        self.duration = 0.0
        self.over = False

    def _write(self, watched=False):
        self._sequence += 1
        self._saved_at = self._clock()
        self._save(self.item, self.position or 0.0, self.duration, self.generation, self._sequence, watched)

    def _take(self, position, duration):
        if position is not None and position >= 0:
            self.position = float(position)
        if duration and duration > 0:
            self.duration = float(duration)

    def began(self, position=0.0, duration=0.0):
        """The first picture is there, at ``position``. Starting over is written down too: it forgets where it was."""
        if self.over:
            return
        self._take(position, duration)
        self._write()

    def playing(self, position, duration=0.0):
        """The player's own word on where it is, asked now and then. Written down every ``SAVE_EVERY`` seconds."""
        if self.over or position is None:
            return
        self._take(position, duration)
        if self._saved_at is None or self._clock() - self._saved_at >= SAVE_EVERY:
            self._write()

    def moved(self, position, duration=0.0):
        """A pause, or a jump that the player has confirmed: written down at once."""
        if self.over or position is None:
            return
        self._take(position, duration)
        self._write()

    def end(self, reason, position=None, duration=0.0):
        """It plays no more. ``position`` is the last the player said, or None to use the last one known.

        Finished is a title that ran to its end, or that was left in its closing stretch. One
        that broke keeps its position whatever it was, and so does one whose length is not known.
        """
        if reason not in REASONS:
            raise ValueError('Unknown reason')
        if self.over:
            return None
        self.over = True
        self._take(position, duration)
        if self.position is None:
            # It never showed a picture: what was saved before stays as it is.
            return Outcome(False, False, 0.0, self.duration)
        watched = reason != FAILED and at_the_end(self.position, self.duration)
        self._write(watched)
        return Outcome(watched, watched and reason == ENDED, self.position, self.duration)
