"""Playback engine used by the desktop window.

The window owns the video widget. An engine opens a URL in that widget.
"""

from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from typing import Callable, List, NamedTuple, Optional, Sequence, Tuple

# Deinterlacing: the engine decides from the stream, always on, or off.
DEINTERLACE_AUTO = 'auto'
DEINTERLACE_ON = 'on'
DEINTERLACE_OFF = 'off'
DEINTERLACE_MODES = (DEINTERLACE_AUTO, DEINTERLACE_ON, DEINTERLACE_OFF)

# mpv --hwdec. Software on Windows (libmpv/OpenGL path); auto-safe elsewhere.
_HARDWARE_DECODING_COMMON: Tuple[Tuple[str, str], ...] = (
    ('Software', 'no'),
    ('Hardware — automatic', 'auto-safe'),
    ('Hardware — copy-back', 'auto-copy'),
    ('NVIDIA — copy-back', 'nvdec-copy'),
)
_HARDWARE_DECODING_WINDOWS: Tuple[Tuple[str, str], ...] = (
    ('Direct3D 11 — copy-back', 'd3d11va-copy'),
)
HARDWARE_DECODING_MODES = tuple(dict.fromkeys(
    mode for _, mode in _HARDWARE_DECODING_COMMON + _HARDWARE_DECODING_WINDOWS
))


def hardware_decoding_default(platform: Optional[str] = None) -> str:
    """Default ``hwdec`` for new configs on this platform."""
    platform = sys.platform if platform is None else platform
    return 'no' if platform == 'win32' else 'auto-safe'


HARDWARE_DECODING_DEFAULT = hardware_decoding_default()


def hardware_decoding_choices(platform: Optional[str] = None) -> Sequence[Tuple[str, str]]:
    """Labels and mpv ``hwdec`` values for Settings on this platform."""
    platform = sys.platform if platform is None else platform
    if platform == 'win32':
        return _HARDWARE_DECODING_COMMON + _HARDWARE_DECODING_WINDOWS
    return _HARDWARE_DECODING_COMMON


# How much of a live channel is gathered: seconds before it starts, and seconds
# before it goes on once it ran out of data. (0, 1) is what mpv does by itself.
NO_BUFFERING = (0, 1)
BUFFERING_OFF = 'off'
BUFFERING = {
    BUFFERING_OFF: NO_BUFFERING,
    'balanced': (5, 5),
    'stable': (15, 10),
    'very_stable': (30, 15),
    'maximum': (60, 30),
}

_BUFFERING_NAMES = {BUFFERING_OFF: 'Off', 'balanced': 'Balanced', 'stable': 'Stable', 'very_stable': 'Very stable', 'maximum': 'Maximum'}


def buffering_choices() -> List[Tuple[str, str]]:
    """``(choice, label)`` for Settings and the player's menus."""
    return [(choice, f'{_BUFFERING_NAMES[choice]} — {start} seconds' if start else _BUFFERING_NAMES[choice])
            for choice, (start, _again) in BUFFERING.items()]


# Which quality of an HLS stream is played: the best, the lowest, or the best up to so many bits per second.
BITRATE_MAX, BITRATE_MIN = 'max', 'min'
STREAM_BITRATES = (BITRATE_MAX, 8_000_000, 4_000_000, 2_000_000, BITRATE_MIN)

SUBTITLE_SCALES = (0.75, 1.0, 1.5, 2.0)
SUBTITLE_POSITIONS = (100, 90, 80)
# The track id that turns subtitles off.
NO_TRACK = -1


class Buffering(NamedTuple):
    """How far a stream that waits for data has come."""

    seconds: float
    # It goes on once this many are there.
    target: float
    # Whether this is the wait before the stream first runs.
    starting: bool


class Timeshift(NamedTuple):
    """Where the picture is in what the player has buffered of a live stream."""
    paused: bool
    # Seconds behind live; 0 when live.
    behind: float
    # Seconds buffered in all, from the oldest picture kept to live.
    span: float


class BufferRecordingPoint(NamedTuple):
    """A position in one particular playback session, captured before the recording dialog."""
    stream: int
    position: float
    behind: float


class Position(NamedTuple):
    """Where a recording that plays is, in seconds."""

    paused: bool
    seconds: float
    length: float


class Elapsed(NamedTuple):
    """Where a movie or an episode is. Each part is known by itself: a title can play without a known length."""

    paused: bool
    seconds: float
    # 0 while it is not known, and for a stream that has none.
    length: float
    # Whether another place in it can be gone to.
    seekable: bool


class Player(ABC):
    """Play one media URL into the window's video surface."""

    def __init__(self):
        # Whether what last stopped ran to its own end, as told with ``on_stopped``. A stop that was asked for is not.
        self.ran_out = False
        self._on_playing: Optional[Callable[[], None]] = None
        self._on_stopped: Optional[Callable[[], None]] = None
        self._on_error: Optional[Callable[[], None]] = None
        self._on_waiting: Optional[Callable[[bool], None]] = None
        self._schedule: Callable[[Callable[[], None]], None] = lambda fn: fn()

    def set_handlers(self, on_playing=None, on_stopped=None, schedule=None, on_error=None, on_waiting=None):
        """Register start, stop, and failure callbacks.

        ``schedule`` runs a callback on the UI thread. The default calls it
        immediately. ``on_stopped`` also covers the media ending on its own.
        ``on_error`` runs when the engine cannot open the stream.
        ``on_waiting(bool)`` tells that the picture stands still because no
        data comes in, and that it goes on.
        """
        self._on_playing = on_playing
        self._on_stopped = on_stopped
        self._on_error = on_error
        self._on_waiting = on_waiting
        if schedule is not None:
            self._schedule = schedule

    def _emit(self, callback):
        if callback is not None:
            self._schedule(callback)

    @abstractmethod
    def attach(self, window_id):
        """Draw video into this native window id, or the video widget for libmpv."""

    def detach(self):
        """Stop drawing. Call in the UI thread before ``close`` in another."""

    @abstractmethod
    def play(self, url: str, headers=None, start: float = 0):
        """Open ``url`` and start playback."""

    @abstractmethod
    def stop(self):
        """Stop playback."""

    @abstractmethod
    def is_playing(self) -> bool:
        """True while a picture or sound is coming out."""

    @abstractmethod
    def set_volume(self, value: int):
        """Set volume. The window uses 0–100."""

    @abstractmethod
    def is_muted(self) -> bool:
        """True when sound is silenced."""

    @abstractmethod
    def set_muted(self, muted: bool):
        """Silence or restore sound."""

    def video_qualities(self) -> Tuple[List[Tuple[int, str]], Optional[int]]:
        """Available (id, label) pairs and the current id, local to this stream."""
        return [], None

    def set_video_quality(self, quality_id: int) -> bool:
        """Request a quality change in place. False if the choice is unavailable."""
        return False

    def audio_tracks(self) -> List[Tuple[int, str]]:
        """``(id, name)`` of each sound track in the stream. The default has none."""
        return []

    def audio_track(self) -> int:
        return NO_TRACK

    def set_audio_track(self, track_id: int):
        """Play this sound track. The default does nothing."""

    def subtitle_tracks(self) -> List[Tuple[int, str]]:
        """``(id, name)`` of each subtitle track, teletext pages included. The default has none."""
        return []

    def subtitle_track(self) -> int:
        return NO_TRACK

    def set_subtitle_track(self, track_id: int):
        """Show this subtitle track, or none with ``NO_TRACK``. The default does nothing."""

    def set_languages(self, audio: str, subtitles: str):
        """Languages to pick from the next stream on, as kept in the settings (core/languages.py)."""

    def subtitle_delay(self) -> float:
        """Seconds subtitles are shown later than sent. Each stream starts at 0."""
        return 0.0

    def set_subtitle_delay(self, seconds: float):
        """Show subtitles later, or earlier when negative. The default does nothing."""

    def set_subtitle_look(self, scale: float, position: int):
        """Size of text subtitles and height of all subtitles. The default does nothing."""

    def deinterlace(self) -> str:
        return DEINTERLACE_AUTO

    def set_deinterlace(self, mode: str) -> bool:
        """Choose one of ``DEINTERLACE_MODES``.

        Returns True when the picture already changed, False when it takes
        effect the next time a stream starts.
        """
        return False

    def set_hardware_decoding(self, mode: str):
        """Choose hardware decoding for the next stream. The default does nothing."""

    def set_fast_start(self, on: bool):
        """Probe new streams briefly, for a quicker first picture. Applies from the next stream.

        The default does nothing.
        """

    def set_buffering(self, start: float, again: float):
        """Seconds to gather before the next stream runs, and each time it ran out of data.

        For that stream only; without this a stream runs as soon as it can. The default does nothing.
        """

    def buffering_set(self) -> Tuple[float, float]:
        """What the stream that plays was told to gather, as for ``set_buffering``."""
        return NO_BUFFERING

    def change_buffering(self, start: float, again: float):
        """As ``set_buffering``, for the stream that plays now: it stands still until enough is there.

        ``(0, 1)`` ends such a wait at once. The default does nothing.
        """

    def buffering(self) -> Optional[Buffering]:
        """How far the stream has come while it waits for data, else None. Never waits for the engine."""
        return None

    def play_now(self):
        """End the wait for more data, with what is there. The default does nothing."""

    def set_stream_bitrate(self, bitrate):
        """One of ``STREAM_BITRATES``, for streams that offer several qualities. Applies from the next stream.

        The default does nothing.
        """

    def timeshift(self) -> Optional[Timeshift]:
        """Where the picture is while the stream can pause and go back, else None."""
        return None

    def is_paused(self) -> bool:
        """Whether the user paused the stream. Never waits for the engine."""
        return False

    def set_paused(self, paused: bool):
        """Pause or resume the stream. The default does nothing."""

    def skip(self, seconds: float) -> bool:
        """Move within what is buffered, back when negative. False when it cannot."""
        return False

    def go_live(self):
        """Resume at the newest buffered picture. The default does nothing."""

    def set_timeshift_store(self, folder: Optional[str], size_bytes: int = 0):
        """Buffer streams in ``folder`` on disk up to ``size_bytes``, or in memory with None.

        Applies from the next stream. The default does nothing.
        """

    def buffer_recording_point(self):
        """Capture a buffered recording start, or None when unavailable."""
        return None

    def record_buffer(self, file_path, point):
        """Record from a captured position through live; return a local recorder."""
        raise RuntimeError('Recording from the timeshift buffer is unavailable')

    def show_message(self, text: str, duration_ms: int = 3000):
        """Draw short text over the picture, then let it fade. The default does nothing."""

    def log_stats(self):
        """Print engine-specific playback stats. The default does nothing."""

    def media_info(self):
        """Return a cancellable Future containing a plain-text media snapshot.

        Submitting the request must not wait for the playback engine.
        """
        from concurrent.futures import Future

        result = Future()
        result.set_result(None)
        return result

    def position(self) -> Optional[Position]:
        """Where a recording is, or None while its length is not known."""
        return None

    def elapsed(self) -> Optional[Elapsed]:
        """Where what plays is, also while its length is not known. None when nothing plays or the engine cannot say."""
        return None

    def seek_to(self, seconds: float):
        """Go to a place in a recording."""

    def set_speed(self, speed: float):
        """How fast a recording plays. Every stream starts at 1."""

    def has_an_end(self) -> bool:
        """True when the stream that plays, or just ended, is a film and not live. The default is live."""
        return False

    def stream_stats(self):
        """A Future of text for ``stream_quality.parse_stats``, or None when nothing can be asked."""
        return None

    def begin_shutdown(self):
        """Quiesce playback without waiting; close() releases native resources later."""
        self._on_playing = self._on_stopped = self._on_error = self._on_waiting = None

    def close(self):
        """Release the engine. The default does nothing."""
