"""Recordings of direct sources, now or at a set time, made by this app with ffmpeg.

Each belongs to one channel of one source and never moves to another. The
stream's address is asked for at the start, with the login the source has by
then. A stream that drops is recorded on in a new file until the end time, also
after the app or the computer was off for a while.
"""

import copy
import os
import shutil
import time
from datetime import datetime

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

try:
    from .core.direct_playlist import DirectPlaylist
    from .core.library import DONE, FAILED, MISSED, PENDING, RECORDING, SCHEDULED
    from .core.errors import PlaylistError
    from .core.recorder import free_path, parse_ffmpeg_options
    from .core.source_session import DirectSession
except ImportError:
    from core.direct_playlist import DirectPlaylist
    from core.library import DONE, FAILED, MISSED, PENDING, RECORDING, SCHEDULED
    from core.errors import PlaylistError
    from core.recorder import free_path, parse_ffmpeg_options
    from core.source_session import DirectSession

TICK_MS = 2000
# Seconds until a stream that ended or did not open is tried again; it doubles.
RETRY_FIRST, RETRY_LAST = 5, 60
# A file that does not grow for this long belongs to a dead connection.
SILENT_SECONDS = 45
LEAST_SPACE = 200 * 1024 * 1024
NOT_RUNNING = 'TVHplayer was not running at that time.'
CUT_SHORT = 'It ends where TVHplayer was closed.'
NEEDS_CHOICE = 'This channel is no longer certain. Choose it again in Saved Channels.'
SOURCE_GONE = 'Its playlist was removed.'
NO_ROOM = 'There is not enough disk space to record.'
NO_FOLDER = 'The recordings folder cannot be used.'


class NeedsChoice(PlaylistError):
    def __init__(self):
        super().__init__(NEEDS_CHOICE)


def open_stream(directory, library, source, channel_id, portals=None):
    """The stream of a saved channel, with the source's current login. Blocks."""
    session = DirectSession(directory, source, library=library, portals=portals)
    try:
        # This also marks a channel that is no longer certain, also one of another account.
        catalog = session.load()
        saved = next((item for item in library.channels(source.state_id) if item.id == channel_id), None)
        if saved is None or saved.state:
            raise NeedsChoice()
        with catalog.open() as reader:
            channel = reader.channel(catalog.revision, saved.uuid)
        if channel is None:
            raise NeedsChoice()
        return channel, session.resolve(channel)
    finally:
        session.close()


class _Active:
    """A recording whose time has come: waiting for its stream, recording, or waiting to try again."""

    def __init__(self):
        self.opening = False
        self.job = None
        self.retry_at = 0
        self.delay = RETRY_FIRST
        self.size = 0
        self.grew = 0
        self.files = []


class DirectRecordings(QObject):
    """``host`` is the main window. ``workers`` runs what touches the disk or the network."""

    changed = pyqtSignal()

    def __init__(self, host, library, workers, directory, parent=None, open_stream=open_stream, clock=time.time,
                 portals=None):
        super().__init__(parent)
        self.host, self.library, self.workers, self.directory = host, library, workers, directory
        self._open_stream = open_stream
        self._portals = portals
        self._clock = clock
        self.items = []
        self.active = {}
        self.loaded = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)

    # The list

    def load(self):
        self._reload(self._resume)

    def _reload(self, then=None):
        def read(items, error):
            if error is None:
                self.items = items
                self.loaded = True
                if then is not None:
                    then()
                self.changed.emit()
                self.tick()

        self.workers.in_turn(self.library.recordings, read)

    def refresh(self):
        """The saved channels changed; the names and states shown with recordings may have too."""
        self._reload()

    def _resume(self):
        """Settle what the app was busy with when it last closed."""
        now = self._clock()
        for item in self.pending():
            if item.ends > now:
                continue
            recorded = item.state == RECORDING and _has_content(item.file)
            self._update(item, state=DONE if recorded else MISSED, message=CUT_SHORT if recorded else NOT_RUNNING)
        self._watch()

    def _watch(self):
        if self.pending():
            if not self._timer.isActive():
                self._timer.start(TICK_MS)
        else:
            self._timer.stop()

    def pending(self, source_id=None):
        return [item for item in self.items
                if item.state in PENDING and (source_id is None or item.source == source_id)]

    def is_active(self, item_id):
        return item_id in self.active

    def for_programme(self, channel_uuid, start, stop):
        """The recording that covers most of a programme, if any."""
        for item in self.pending():
            if item.channel_uuid == channel_uuid and min(item.stop, stop) - max(item.start, start) > (stop - start) / 2:
                return item
        return None

    def busiest(self, source_id, start, stop):
        """The recordings of a source that a new one from ``start`` to ``stop`` would run beside, at the worst moment."""
        beside = [item for item in self.pending(source_id) if item.start < stop and item.stop > start]
        moments = [start] + [item.start for item in beside if item.start > start]
        return max(([item for item in beside if item.start <= at < item.stop] for at in moments), key=len)

    def add(self, source, channel, title, start, stop, done=None, padding=(0, 0)):
        """``padding`` is the minutes to record before and after."""
        def added(item, error):
            if error is None:
                self.items = sorted([*self.items, item], key=lambda other: (other.start, other.id))
                self._watch()
                self.changed.emit()
                self.tick()
            if done is not None:
                done(item, error)

        listed = DirectPlaylist(self.directory, source, False)
        self.workers.in_turn(lambda: self.library.add_recording(
            source.state_id, channel, title, start, stop, *padding, catalog=listed.open), added)

    def _update(self, item, **fields):
        """Change an item here and in the file. Returns the new one."""
        from dataclasses import replace

        new = replace(item, **fields)
        self.items = [new if other.id == item.id else other for other in self.items]
        self.workers.in_turn(lambda: self.library.update_recording(item.id, **fields))
        self.changed.emit()
        return new

    def _item(self, item_id):
        return next((item for item in self.items if item.id == item_id), None)

    def cancel(self, item_id):
        """Drop one that has not begun, or stop it and keep its file."""
        item = self._item(item_id)
        if item is None or item.state not in PENDING:
            return
        active = self.active.get(item_id)
        if (active is not None and (active.job is not None or active.files)) or _has_content(item.file):
            self._finish(item)
        else:
            self.active.pop(item_id, None)
            self.remove(item_id)

    def remove(self, item_id):
        """Take a finished or unstarted one off the list."""
        self.items = [item for item in self.items if item.id != item_id]
        self.workers.in_turn(lambda: self.library.remove_recording(item_id))
        self._watch()
        self.changed.emit()

    def remove_source(self, source_id):
        """Its playlist is being removed. What was recorded stays on the disk."""
        for item in self.pending(source_id):
            if self.is_active(item.id):
                self._finish(item)
        self.items = [item for item in self.items if item.source != source_id]
        self._watch()
        self.changed.emit()

    # Recording

    def recording_count(self, source_id):
        """Connections to the provider that recordings use now."""
        return sum(1 for item in self.items if item.source == source_id and item.id in self.active
                   and (self.active[item.id].opening or self.active[item.id].job is not None))

    def tick(self):
        if not self.loaded or self.workers.closed:
            return
        now = self._clock()
        for item in self.pending():
            active = self.active.get(item.id)
            if now >= item.ends:
                self._finish(item)
            elif active is None:
                if item.begins <= now:
                    self._begin(item)
            elif active.job is not None:
                self._check(item, active, now)
            elif not active.opening and now >= active.retry_at:
                self._begin(item)
        self._watch()

    def _begin(self, item):
        active = self.active.setdefault(item.id, _Active())
        source = next((other for other in self.host.direct_sources() if other.state_id == item.source), None)
        if source is None:
            self._fail(item, SOURCE_GONE)
            return
        folder = self.host.local_recording_dir()
        try:
            os.makedirs(folder, exist_ok=True)
            space = shutil.disk_usage(folder).free
        except OSError:
            self._wait(item, active, NO_FOLDER)
            return
        if space < LEAST_SPACE:
            self._wait(item, active, NO_ROOM)
            return
        limit = source.max_streams
        if limit and self.recording_count(source.state_id) >= limit and self._clock() >= item.start:
            self._end_extra_time(source.state_id)
        if limit and self.recording_count(source.state_id) >= limit:
            self._wait(item, active, busy_message(limit))
            return
        if limit and self.recording_count(source.state_id) + self.host.direct_playback(source.state_id) >= limit:
            # What was planned comes before what is being watched.
            self.host.stop_for_recording(item, limit)
        active.opening = True
        # Its settings can be edited before the worker reads them.
        source = copy.deepcopy(source)

        def opened(result, error):
            active.opening = False
            item_now = self._item(item.id)
            if self.active.get(item.id) is not active or item_now is None or item_now.state not in PENDING:
                return
            if isinstance(error, NeedsChoice):
                self._fail(item_now, str(error))
            elif error is not None:
                self._again(item_now, active, str(error) if isinstance(error, PlaylistError)
                            else 'The stream could not be opened.')
            elif self._clock() < item_now.ends:
                self._start(item_now, active, folder, *result)

        self.workers.apart(lambda: self._open_stream(
            self.directory, self.library, source, item.channel, self._portals), opened)

    def _end_extra_time(self, source_id):
        """A programme that begins matters more than the minutes after another one."""
        for other in self.pending(source_id):
            if other.id in self.active and self.active[other.id].job is not None and self._clock() >= other.stop:
                self._finish(other)
                return

    def _start(self, item, active, folder, channel, stream):
        host = self.host
        recorder = host.new_local_recorder()
        path = free_path(os.path.join(folder, host.direct_recording_name(item, channel, datetime.now())),
                         host._running_local_paths())
        try:
            recorder.start(stream.url, path, extra_options=parse_ffmpeg_options(host.recording_ffmpeg_options()),
                           headers=stream.headers)
        except (OSError, ValueError) as error:
            print(f'Debug: Could not start a recording: {type(error).__name__}')
            self._again(item, active, 'The recording could not be started.')
            return
        active.job = host.begin_managed_job(self, recorder, channel, item)
        active.files.append(path)
        active.size, active.grew = 0, self._clock()
        self._update(item, state=RECORDING, file=path, message='')

    def _check(self, item, active, now):
        status = active.job.recorder.status()
        if status.size > active.size:
            active.size, active.grew, active.delay = status.size, now, RETRY_FIRST
        silent = now - active.grew > SILENT_SECONDS
        if status.running and not silent:
            return
        full = 'no space left' in status.stderr.lower()
        self._end_part(active)
        if full:
            self._fail(item, NO_ROOM)
        else:
            self._again(item, active, 'The stream stopped. It is being tried again.')

    def _end_part(self, active):
        job, active.job = active.job, None
        if job is not None:
            self.host.end_managed_job(job)

    def _again(self, item, active, message):
        """The provider did not answer; it gets more time after each try."""
        delay, active.delay = active.delay, min(active.delay * 2, RETRY_LAST)
        self._wait(item, active, message, delay)

    def _wait(self, item, active, message, delay=RETRY_FIRST):
        active.retry_at = self._clock() + delay
        if item.message != message:
            self._update(item, message=message)

    def _fail(self, item, message):
        active = self.active.pop(item.id, None)
        if active is not None:
            self._end_part(active)
        self._update(item, state=FAILED, message=message)
        self.host.direct_recording_failed(item, message)

    def _finish(self, item):
        """Its time is over, or the user stopped it."""
        active = self.active.pop(item.id, None)
        files = list(active.files) if active is not None else []
        if active is not None:
            self._end_part(active)
        recorded = any(_has_content(path) for path in files) or _has_content(item.file)
        if recorded:
            self._update(item, state=DONE, message=f'Saved in {len(files)} files.' if len(files) > 1 else '')
        else:
            message = item.message or 'The stream sent nothing.'
            self._update(item, state=FAILED if active is not None else MISSED,
                         message=message if active is not None else NOT_RUNNING)
            if active is not None:
                self.host.direct_recording_failed(item, message)

    def job_stopped(self, job):
        """The user stopped it in Tasks or with Stop."""
        for item_id, active in list(self.active.items()):
            if active.job is job:
                active.job = None
                item = self._item(item_id)
                if item is not None:
                    self._finish(item)

    def shutdown(self):
        """The window ends the jobs. What is unfinished goes on if the app is back in time."""
        self._timer.stop()
        self.active.clear()


def busy_message(limit):
    if limit == 1:
        return 'Your provider allows one stream at a time.'
    return f'Your provider allows {limit} streams at a time.'


def _has_content(path):
    try:
        return bool(path) and os.path.getsize(path) > 0
    except OSError:
        return False


__all__ = ['DirectRecordings', 'NeedsChoice', 'SCHEDULED', 'busy_message', 'open_stream']
