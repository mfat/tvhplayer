"""The recordings of a source as rows to show: a server's, a playlist's, and those made here by hand. No Qt imports."""

import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .library import DONE, PENDING, RECORDING as ITEM_RECORDING
from .storage import GB, format_size, low_space_message

RECORDING, PLANNED, RECORDED, FAILED = 'Recording', 'Planned', 'Recorded', 'Failed'
STATES = (RECORDING, PLANNED, RECORDED, FAILED)


@dataclass(eq=False)
class Row:
    """Its words are made when it is drawn: a server keeps thousands of recordings, and a few are on screen."""

    __slots__ = ('key', 'title', 'channel', 'state', 'start', 'stop', 'size', 'end', 'extra', 'reason', 'path', 'source')

    key: tuple
    title: str
    channel: str
    state: str
    start: int
    stop: int
    size: Optional[int]
    # When it stops being recorded, 0 when that is not known.
    end: int
    # (begins, ends) with the minutes added to the program's own.
    extra: Optional[tuple]
    # Why it failed, or something else to know about it.
    reason: str
    path: str
    # What a button acts on.
    source: object

    def when(self, now):
        return span_words(self.start, self.stop, now)

    def note(self, now):
        if self.state == FAILED:
            return self.reason
        size = format_size(self.size) if self.size else ''
        if self.state == PLANNED:
            size = f'Extra time {_clock(self.extra[0])} – {_clock(self.extra[1])}' if self.extra else ''
        left = left_words(self.end, now) if self.state == RECORDING and self.end else ''
        return join(size, left, self.reason)


def span_words(start, stop, now):
    """Today 14:00 – 14:45, Yesterday 13:30 – 14:15, or 23 Dec 14:00 – 15:00."""
    if not start:
        return ''
    begin = datetime.fromtimestamp(start)
    days = (begin.date() - datetime.fromtimestamp(now).date()).days
    day = {0: 'Today', 1: 'Tomorrow', -1: 'Yesterday'}.get(days) or f"{begin.day} {begin.strftime('%b')}"
    words = f"{day} {begin.strftime('%H:%M')}"
    return f"{words} – {datetime.fromtimestamp(stop).strftime('%H:%M')}" if stop else words


def left_words(stop, now):
    minutes = max(0, int(stop - now + 59)) // 60
    return f'{minutes} min left' if minutes < 60 else f'{minutes // 60} h {minutes % 60:02d} min left'


def join(*parts):
    return ' · '.join(part for part in parts if part)


_SERVER_STATES = {'recording': RECORDING, 'upcoming': PLANNED, 'finished': RECORDED}


def server_rows(entries, size_of):
    rows = []
    for entry in entries:
        state = _SERVER_STATES.get(entry.category(), FAILED)
        start = entry.start or 0
        stop = start + (entry.duration or 0)
        reason = ''
        if state == FAILED:
            reason = entry.error or (f'{entry.errors} errors' if entry.errors else '') or entry.status or ''
        rows.append(Row(('server', entry.uuid or entry.htsp_id), entry.title or 'No title', entry.channel_name or '',
                        state, start, stop, size_of(entry) if state != PLANNED else None, stop, None, reason, '', entry))
    return rows


def playlist_rows(items, sizes):
    """``sizes`` has the bytes of the files looked at so far, None for one that is gone."""
    rows = []
    for item in items:
        state = (RECORDING if item.state == ITEM_RECORDING else PLANNED if item.state in PENDING
                 else RECORDED if item.state == DONE else FAILED)
        rows.append(Row(('playlist', item.id), item.title, item.channel_name, state, item.start, item.stop,
                        sizes.get(item.file) if item.file else None, item.ends,
                        (item.begins, item.ends) if item.early or item.late else None, item.message, item.file, item))
    return rows


def job_rows(jobs, sizes):
    """Recordings of a channel begun by hand on this computer, for as long as the app runs."""
    rows = []
    for job in jobs:
        recorder = job.recorder
        path = getattr(recorder, 'file_path', None) or ''
        size, busy = sizes.get(path), job.is_running or job.finishing is not None
        if not busy and not size:
            continue
        state = RECORDING if busy else FAILED if job.error else RECORDED
        end = int(job.end or 0) if job.is_running else 0
        rows.append(Row(('job', id(job)), os.path.basename(path) or 'Recording', getattr(job.channel, 'name', '') or '',
                        state, int(getattr(recorder, 'started_at', None) or 0), end, size, end, None,
                        str(job.error) if state == FAILED else '', path, job))
    return rows


def copy_rows(conversions, sizes):
    """Copies for editing that were made since the app started."""
    return [Row(('copy', copy.target), os.path.basename(copy.target), 'Copy for editing', RECORDED,
                int(getattr(copy, 'queued_at', 0)), 0, sizes.get(copy.target), 0, None, '', copy.target, copy)
            for copy in conversions]


def _clock(stamp):
    return datetime.fromtimestamp(stamp).strftime('%H:%M')


def in_order(rows):
    """What runs, then what comes next, then the rest, newest first."""
    first = {RECORDING: 0, PLANNED: 1}
    return sorted(rows, key=lambda row: (first.get(row.state, 2), row.start if row.state in first else -row.start))


def matching(rows, state, text):
    words = text.strip().casefold()
    return [row for row in rows if (not state or row.state == state)
            and (not words or words in f'{row.title}\n{row.channel}'.casefold())]


@dataclass(frozen=True)
class Disk:
    place: str
    free: int
    total: int
    low: bool = False

    @property
    def used(self):
        return 1 - self.free / self.total if self.total else 0.0

    def free_words(self):
        return f'{_round(self.free)} free'

    def total_words(self):
        return f'of {_round(self.total)}'


def _round(num_bytes):
    return f'{num_bytes / 1000 / GB:.1f} TB' if num_bytes >= 1000 * GB else format_size(num_bytes)


def look_at_files(folder, paths):
    """``(sizes, (free, total) or None)``. Blocks: a folder on the network can take seconds."""
    sizes = {}
    for path in paths:
        try:
            sizes[path] = os.path.getsize(path)
        except OSError:
            sizes[path] = None
    try:
        usage = shutil.disk_usage(folder)
        return sizes, (usage.free, usage.total)
    except (OSError, TypeError):
        return sizes, None


def disk(place, space, limit_gb):
    if space is None or not space[1]:
        return None
    return Disk(place, space[0], space[1], bool(low_space_message(space[0], limit_gb)))


def now():
    return int(time.time())
