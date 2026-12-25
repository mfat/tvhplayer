"""How well what is playing comes in, for the meter over the player. No Qt imports."""

from collections import deque
from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

from .playback_status import SIGNAL_FAIR, SIGNAL_GOOD, SIGNAL_NONE, find_subscription, find_tuner, signal_report
from .signal import signal_readings

# After the picture had to wait for data, the stream counts as slow for this long.
SLOW_SECONDS = 15


class StreamStats(NamedTuple):
    """What the player says of its stream. None where it does not know."""

    bytes_per_second: Optional[int] = None
    buffered: Optional[float] = None
    lost_frames: Optional[int] = None
    # Whether the picture stands still until more data is in.
    waiting: bool = False


@dataclass(frozen=True)
class Quality:
    title: str
    text: str
    # How many of four bars are lit.
    bars: int
    weak: bool
    rows: Tuple[Tuple[str, str], ...]
    advice: str = ''


def parse_stats(text) -> StreamStats:
    """The player's answer: speed, buffer, two counts of dropped frames, and yes or no, one on each line."""
    lines = [line.strip() for line in str(text or '').split('\n')]
    lines += [''] * (5 - len(lines))

    def number(line):
        try:
            return max(0.0, float(line))
        except ValueError:
            return None

    speed, buffered = number(lines[0]), number(lines[1])
    lost = [count for count in map(number, lines[2:4]) if count is not None]
    return StreamStats(None if speed is None else int(speed), buffered,
                       int(sum(lost)) if lost else None, lines[4] == 'yes')


def speed_text(bytes_per_second) -> str:
    megabits = bytes_per_second * 8 / 1_000_000
    return f'{megabits:.1f} Mb/s' if megabits >= 0.1 else f'{bytes_per_second * 8 / 1000:.0f} kb/s'


class StreamWatch:
    """Judges one stream from its readings over time. A new stream gets a new one."""

    def __init__(self):
        self._waited = None
        self._speeds = deque(maxlen=3)

    def judge(self, stats: StreamStats, now: float) -> Optional[Quality]:
        """None until there is something to show. ``now`` is a monotonic time.

        The speed alone says nothing: a radio channel needs little. Only a
        picture that had to wait for data means that it comes in too slowly.
        """
        if stats.waiting:
            self._waited = now
        if stats.bytes_per_second is None:
            return None
        # A server sends in bursts, so one reading jumps up and down.
        self._speeds.append(stats.bytes_per_second)
        speed = speed_text(sum(self._speeds) / len(self._speeds))
        slow = self._waited is not None and now - self._waited < SLOW_SECONDS
        rows = [('Receiving', speed)]
        if stats.buffered is not None:
            rows.append(('Buffered', f'{stats.buffered:.1f} s'))
        if stats.lost_frames is not None:
            rows.append(('Lost frames', f'{stats.lost_frames:,}'))
        return Quality('Slow stream' if slow else 'Stream is fine', speed, 1 if slow else 4, slow, tuple(rows),
                       'The picture may stop. The provider or your connection is slow.' if slow else '')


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
