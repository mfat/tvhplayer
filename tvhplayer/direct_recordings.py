"""Recordings of direct sources, now or at a set time, made by this app with ffmpeg.

Each belongs to one channel of one source and never moves to another. The
stream's address is asked for at the start, with the login the source has by
then. A stream that drops is recorded on in a new file until the end time, also
after the app or the computer was off for a while.

The recordings folder may be on a slow disk or a network, so workers do all
that touches it, starting ffmpeg too.
"""

import copy
import os
import shutil
import threading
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
# How long the app waits, when it closes, for ffmpeg that was just being started.
START_SECONDS = 10
LEAST_SPACE = 200 * 1024 * 1024
NOT_RUNNING = 'TVHplayer was not running at that time.'
CUT_SHORT = 'It ends where TVHplayer was closed.'
NEEDS_CHOICE = 'The channel is gone from the playlist, or is another one now. Plan the recording again on the right channel.'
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
    """A recording whose time has come: waiting for its stream, recording, or waiting to try again.

    A worker starts the recorder, and the user may have cancelled by then.
    Either ``take`` makes it a job or whoever comes last stops it.
    """

    def __init__(self):
        # From the look at the folder until ffmpeg runs. It counts as a stream of the provider.
        self.opening = False
        self.checking = False
        self.job = None
        self.retry_at = 0
        self.delay = RETRY_FIRST
        self.size = 0
        self.grew = 0
        self.files = []
        self._lock = threading.Lock()
        self._over = False
        self._started = None
        # Clear while a worker starts a recorder or stops one that came too late.
        self.settled = threading.Event()
        self.settled.set()

    def start(self, start, recorder):
        """On a worker: ``start()``, unless it is over. Returns whether the recorder is there to ``take``."""
        with self._lock:
            if self._over:
                return False
            self.settled.clear()
        try:
            start()
            with self._lock:
                if not self._over:
                    self._started = recorder
                    return True
            recorder.stop()
            return False
        finally:
            self.settled.set()

    def take(self):
        with self._lock:
            recorder, self._started = self._started, None
        return recorder

    def end(self):
        """Nothing is to be started any more. Returns a recorder that no one took, to be stopped."""
        with self._lock:
            self._over = True
        return self.take()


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
        # {id: what to do once it is known whether there is a file} of those that are over.
        self._ending = {}
        # Counts changes made here, to notice a list that was read before one.
        self._edits = 0
        # File names given to recorders, which make the file a little later.
        self._names, self._names_lock = set(), threading.Lock()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)

    # The list

    def load(self):
        self._reload(self._resume)

    def _reload(self, then=None):
        edits = self._edits

        def read(items, error):
            if error is None and edits != self._edits:
                self._reload(then)
            elif error is None:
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
            self._settle(item, [item.file] if item.state == RECORDING else [], lambda recorded: {
                'state': DONE if recorded else MISSED, 'message': CUT_SHORT if recorded else NOT_RUNNING})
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
                self._edits += 1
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
        self._edits += 1
        self.items = [new if other.id == item.id else other for other in self.items]
        self.workers.in_turn(lambda: self.library.update_recording(item.id, **fields))
        self.changed.emit()
        return new

    def _item(self, item_id):
        return next((item for item in self.items if item.id == item_id), None)

    def cancel(self, item_id):
        """Drop one that has not begun, or stop it and keep its file."""
        item = self._item(item_id)
        if item is None or item.state not in PENDING or item_id in self._ending:
            return
        active = self.active.get(item_id)
        if active is not None and (active.job is not None or active.files):
            self._finish(item)
        elif item.file:
            # Begun before the app was closed. Without anything in the file there is nothing to keep.
            self._drop(item_id)
            self._settle(item, [item.file], lambda recorded: {'state': DONE, 'message': ''} if recorded else None)
        else:
            self._drop(item_id)
            self.remove(item_id)

    def remove(self, item_id):
        """Take a finished or unstarted one off the list."""
        self._edits += 1
        self.items = [item for item in self.items if item.id != item_id]
        self.workers.in_turn(lambda: self.library.remove_recording(item_id))
        self._watch()
        self.changed.emit()

    def remove_source(self, source_id):
        """Its playlist is being removed. What was recorded stays on the disk."""
        for item in self.pending(source_id):
            if self.is_active(item.id):
                self._finish(item)
        self._edits += 1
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
            if item.id in self._ending:
                continue
            if now >= item.ends:
                self._finish(item)
            elif active is None:
                if item.begins <= now:
                    self._begin(item)
            elif active.job is not None:
                self._check(item, active)
            elif not active.opening and now >= active.retry_at:
                self._begin(item)
        self._watch()

    def _begin(self, item):
        active = self.active.setdefault(item.id, _Active())
        source = next((other for other in self.host.direct_sources() if other.state_id == item.source), None)
        if source is None:
            self._fail(item, SOURCE_GONE)
            return
        limit = source.max_streams
        if limit and self.recording_count(source.state_id) >= limit and self._clock() >= item.start:
            self._end_extra_time(source.state_id)
        if limit and self.recording_count(source.state_id) >= limit:
            self._wait(item, active, busy_message(limit))
            return
        active.opening = True
        folder = self.host.local_recording_dir()
        # Its settings can be edited before the worker reads them.
        source = copy.deepcopy(source)

        def looked(problem, error):
            item_now = self._still(item, active)
            if item_now is None:
                return
            if error is not None or problem:
                active.opening = False
                self._wait(item_now, active, problem or NO_FOLDER)
                return
            # It counts itself by now.
            if limit and self.recording_count(source.state_id) + self.host.direct_playback(source.state_id) > limit:
                # What was planned comes before what is being watched.
                self.host.stop_for_recording(item_now, limit)
            self.workers.apart(lambda: self._open_stream(
                self.directory, self.library, source, item.channel, self._portals), opened)

        def opened(result, error):
            item_now = self._still(item, active)
            if item_now is None:
                return
            if error is None:
                self._start(item_now, active, folder, *result)
                return
            active.opening = False
            if isinstance(error, NeedsChoice):
                self._fail(item_now, str(error))
            else:
                self._again(item_now, active, str(error) if isinstance(error, PlaylistError)
                            else 'The stream could not be opened.')

        self.workers.apart(lambda: _folder_problem(folder), looked)

    def _still(self, item, active):
        """The item as it is now, while ``active`` is what goes on with it and there is time left."""
        now = self._item(item.id)
        if self.active.get(item.id) is not active or now is None or now.state not in PENDING or self._clock() >= now.ends:
            return None
        return now

    def _end_extra_time(self, source_id):
        """A programme that begins matters more than the minutes after another one."""
        for other in self.pending(source_id):
            if other.id in self.active and self.active[other.id].job is not None and self._clock() >= other.stop:
                self._finish(other)
                return

    def _start(self, item, active, folder, channel, stream):
        host = self.host
        recorder = host.new_local_recorder()
        wanted = os.path.join(folder, host.direct_recording_name(item, channel, datetime.now()))
        running, options = host._running_local_paths(), host.recording_ffmpeg_options()
        path = ''

        def start():
            nonlocal path
            with self._names_lock:
                path = free_path(wanted, self._names.union(running))
                self._names.add(path)
            recorder.start(stream.url, path, extra_options=parse_ffmpeg_options(options), headers=stream.headers)

        def work():
            started = False
            try:
                started = active.start(start, recorder)
            except (OSError, ValueError) as error:
                print(f'Debug: Could not start a recording: {type(error).__name__}')
            finally:
                if not started:
                    self._names.discard(path)
            return started

        def ready(started, _error):
            item_now = self._still(item, active)
            if item_now is None:
                # Cancelled, which stops it, or its time is over, which the next tick sees.
                return
            active.opening = False
            taken = active.take() if started else None
            if taken is None:
                self._again(item_now, active, 'The recording could not be started.')
                return
            active.job = host.begin_managed_job(self, taken, channel, item_now)
            active.files.append(path)
            active.size, active.grew = 0, self._clock()
            self._update(item_now, state=RECORDING, file=path, message='')

        self.workers.apart(work, ready)

    def _check(self, item, active):
        if active.checking:
            return
        active.checking, job = True, active.job

        def checked(status, error):
            active.checking = False
            item_now = self._item(item.id)
            if error is None and item_now is not None and self.active.get(item.id) is active and active.job is job:
                self._checked(item_now, active, status)

        self.workers.apart(job.recorder.status, checked)

    def _checked(self, item, active, status):
        now = self._clock()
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
            self._names.difference_update(active.files)
            self.host.end_managed_job(job)

    def _drop(self, item_id):
        """Go on with it no more. Returns what was active, whose job is still to be ended."""
        active = self.active.pop(item_id, None)
        late = active.end() if active is not None else None
        if late is not None:
            self.workers.apart(late.stop)
        return active

    def _again(self, item, active, message):
        """The provider did not answer; it gets more time after each try."""
        delay, active.delay = active.delay, min(active.delay * 2, RETRY_LAST)
        self._wait(item, active, message, delay)

    def _wait(self, item, active, message, delay=RETRY_FIRST):
        active.retry_at = self._clock() + delay
        if item.message != message:
            self._update(item, message=message)

    def _fail(self, item, message):
        active = self._drop(item.id)
        if active is not None:
            self._end_part(active)
        self._update(item, state=FAILED, message=message)
        self.host.direct_recording_failed(item, message)

    def _finish(self, item):
        """Its time is over, or the user stopped it."""
        active = self._drop(item.id)
        files = list(active.files) if active is not None else []
        if active is not None:
            self._end_part(active)

        def outcome(recorded):
            if recorded:
                return {'state': DONE, 'message': f'Saved in {len(files)} files.' if len(files) > 1 else ''}
            if active is None:
                return {'state': MISSED, 'message': NOT_RUNNING}
            return {'state': FAILED, 'message': item.message or 'The stream sent nothing.'}

        self._settle(item, [*files, item.file], outcome)

    def _settle(self, item, files, outcome):
        """End an item by whether anything is in its files. ``outcome(recorded)`` has the changes, or None to drop it."""
        files = [path for path in files if path]
        self._ending[item.id] = lambda: outcome(bool(files))

        def looked(recorded, _error):
            self._ending.pop(item.id, None)
            item_now = self._item(item.id)
            if item_now is None:
                return
            fields = outcome(bool(recorded))
            if fields is None:
                self.remove(item.id)
                return
            self._update(item_now, **fields)
            self._watch()
            if fields['state'] == FAILED:
                self.host.direct_recording_failed(item_now, fields['message'])

        self.workers.apart(lambda: any(_has_content(path) for path in files), looked)

    def job_stopped(self, job):
        """The user stopped it in the popup or with Stop."""
        for item_id, active in list(self.active.items()):
            if active.job is job:
                active.job = None
                item = self._item(item_id)
                if item is not None:
                    self._finish(item)

    def shutdown(self):
        """The window ends the jobs. What is unfinished goes on if the app is back in time."""
        self._timer.stop()
        actives, self.active = list(self.active.values()), {}
        late = [recorder for recorder in [active.end() for active in actives] if recorder is not None]
        for recorder in late:
            recorder.stop()
        for active in actives:
            active.settled.wait(START_SECONDS)
        for item_id, outcome in self._ending.items():
            # Whether anything was recorded was still being looked up. Left as it is, it would be begun again.
            fields = outcome()
            if self._item(item_id) is not None and fields is not None:
                self.workers.in_turn(lambda number=item_id, fields=fields: self.library.update_recording(number, **fields))
        self._ending.clear()


def busy_message(limit):
    if limit == 1:
        return 'Your provider allows one stream at a time.'
    return f'Your provider allows {limit} streams at a time.'


def _folder_problem(folder):
    """Why nothing can be recorded there now, or ''."""
    try:
        os.makedirs(folder, exist_ok=True)
        return NO_ROOM if shutil.disk_usage(folder).free < LEAST_SPACE else ''
    except OSError:
        return NO_FOLDER


def _has_content(path):
    try:
        return bool(path) and os.path.getsize(path) > 0
    except OSError:
        return False


__all__ = ['DirectRecordings', 'NeedsChoice', 'SCHEDULED', 'busy_message', 'open_stream']
