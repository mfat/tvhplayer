"""How well what is playing comes in, for the meter over the player. No Qt imports."""

from collections import deque
from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

from .playback_status import SIGNAL_FAIR, SIGNAL_GOOD, SIGNAL_NONE, find_subscription, find_tuner, signal_report
from .signal import signal_readings

# A single stall is shown for this long after it is over.
STALL_SECONDS = 15
# From this many seconds on a stall is no short one, also once it is over.
LONG_STALL = 5
# Two stalls that ended within this time make a slow stream.
REPEAT_SECONDS = 60
# The most room the number takes, by its unit, so that it does not move what is beside it.
WIDEST = {'Mb/s': '88.8 Mb/s', 'kb/s': '88.8 Mb/s', '%': '100%', 'dB': '88.8 dB', 'dBm': '-100 dBm'}


class StreamStats(NamedTuple):
    """What the player says of its stream. None where it does not know."""

    bytes_per_second: Optional[int] = None
    buffered: Optional[float] = None
    lost_frames: Optional[int] = None


@dataclass(frozen=True)
class Quality:
    title: str
    text: str
    # How many of four bars are lit.
    bars: int
    weak: bool
    rows: Tuple[Tuple[str, str], ...]
    advice: str = ''

    @property
    def widest(self) -> str:
        """The longest text to keep room for while this one is shown."""
        return WIDEST.get(self.text.lstrip('-.0123456789 '), self.text)


def parse_stats(text) -> StreamStats:
    """The player's answer: speed, buffer, and two counts of dropped frames, one on each line."""
    lines = [line.strip() for line in str(text or '').split('\n')]
    lines += [''] * (4 - len(lines))

    def number(line):
        try:
            return max(0.0, float(line))
        except ValueError:
            return None

    speed, buffered = number(lines[0]), number(lines[1])
    lost = [count for count in map(number, lines[2:4]) if count is not None]
    return StreamStats(None if speed is None else int(speed), buffered,
                       int(sum(lost)) if lost else None)


def speed_text(bytes_per_second) -> str:
    megabits = bytes_per_second * 8 / 1_000_000
    if megabits >= 99.95:
        return f'{megabits:.0f} Mb/s'
    return f'{megabits:.1f} Mb/s' if megabits >= 0.1 else f'{bytes_per_second * 8 / 1000:.0f} kb/s'


class Stalls:
    """When one stream's picture had to wait for data. A new stream gets a new one.

    Told by the player as it happens: a look now and then would miss short ones.
    """

    def __init__(self):
        # Since when it waits, or None.
        self._since = None
        # When the last ones ended, and whether each was long.
        self._ended = deque(maxlen=2)

    def waits(self, on: bool, now: float):
        if on:
            self._since = now if self._since is None else self._since
        elif self._since is not None:
            self._ended.append((now, now - self._since >= LONG_STALL))
            self._since = None

    def bars(self, now: float) -> int:
        """Four without a recent stall, two after a single short one, one while it lasts, after a long one or when they repeat."""
        recent = [stall for stall in self._ended if now - stall[0] < REPEAT_SECONDS]
        if self._since is not None or len(recent) > 1:
            return 1
        if not recent or now - recent[-1][0] >= STALL_SECONDS:
            return 4
        return 1 if recent[-1][1] else 2


# What is said for that many bars: the title and the advice.
STREAM_WORDS = {
    1: ('Slow stream', 'The picture may stop. The provider or your connection is slow.'),
    2: ('Short interruption', 'The picture stopped for a moment to wait for data.'),
    4: ('Stream is fine', ''),
}


class StreamWatch:
    """Judges one stream from its readings over time. A new stream gets a new one."""

    def __init__(self):
        self._speeds = deque(maxlen=3)

    def judge(self, stats: StreamStats, bars: int) -> Optional[Quality]:
        """None until there is something to show. ``bars`` are those of its ``Stalls``.

        The speed alone says nothing: a radio channel needs little. Only a
        picture that had to wait for data means that it comes in too slowly.
        """
        if stats.bytes_per_second is None:
            return None
        # A server sends in bursts, so one reading jumps up and down.
        self._speeds.append(stats.bytes_per_second)
        speed = speed_text(sum(self._speeds) / len(self._speeds))
        rows = [('Receiving', speed)]
        if stats.buffered is not None:
            rows.append(('Buffered', f'{stats.buffered:.1f} s'))
        if stats.lost_frames is not None:
            rows.append(('Lost frames', f'{stats.lost_frames:,}'))
        title, advice = STREAM_WORDS[bars]
        return Quality(title, speed, bars, bars < 4, tuple(rows), advice)


def tuner_quality(tuner) -> Optional[Quality]:
    """The reception of a tuner, or None when it gives no reading, as for IPTV."""
    report = signal_report(tuner)
    readings = signal_readings(tuner)
    if report is None or not readings:
        return None
    level = report[0]
    rows = [(name, f'{reading.text} · {reading.level.capitalize()}' if reading.level else reading.text)
            for name, reading in (('Strength', readings.strength), ('Quality', readings.quality)) if reading is not None]
    if tuner.name:
        rows.append(('Tuner', tuner.name))
    title, bars = {SIGNAL_GOOD: ('Good signal', 4), SIGNAL_FAIR: ('Fair signal', 3),
                   SIGNAL_NONE: ('No signal', 0)}.get(level, ('Weak signal', 1))
    weak = level not in (SIGNAL_GOOD, SIGNAL_FAIR)
    return Quality(title, (readings.strength or readings.quality).text, bars, weak, tuple(rows),
                   'Check the antenna and its cable.' if weak else '')


def server_quality(backend, channel_name) -> Optional[Quality]:
    """Ask a server how well it receives the channel being watched. Runs off the UI thread."""
    subscription = find_subscription(backend.get_subscriptions(), channel_name)
    return tuner_quality(find_tuner(subscription, backend.get_inputs())) if subscription is not None else None
