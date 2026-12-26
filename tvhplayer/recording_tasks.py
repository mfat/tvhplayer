"""What records, converts, comes next or went wrong, for the popup over the player.

``RecordingTasks`` keeps the server's recordings read again, and puts them
together with those made here. It shows nothing itself.
"""

import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

try:
    from .core import convert
    from .core.tvheadend import create_backend
    from .core.library import FAILED as ITEM_FAILED, MISSED, PENDING
    from .core.recorder import STALL_LIMIT
    from .core.recording_rows import join, left_words, span_words
    from .core.storage import format_size
except ImportError:
    from core import convert
    from core.tvheadend import create_backend
    from core.library import FAILED as ITEM_FAILED, MISSED, PENDING
    from core.recorder import STALL_LIMIT
    from core.recording_rows import join, left_words, span_words
    from core.storage import format_size

RECORDING, CONVERTING, NEXT, FAILED = 'recording', 'converting', 'next', 'failed'
REFRESH_MS = 5000
# A failure is told for a day. Older ones are in the list of recordings.
FAILURE_SECONDS = 24 * 3600
MOST_NEXT = 3
MOST_DISMISSED = 200


def fraction(done, total):
    """How far along, from 0 to 1; None without a length. Overruns stay full."""
    if not total or total <= 0:
        return None
    return min(max(done / total, 0.0), 1.0)


class Task:
    __slots__ = ('kind', 'state', 'key', 'title', 'line', 'progress', 'start', 'source')

    def __init__(self, kind, state, key, title, line, progress, start, source):
        self.kind, self.state, self.key, self.title = kind, state, key, title
        self.line, self.progress, self.start, self.source = line, progress, start, source


def server_tasks(entries, size_of, now):
    tasks = []
    for entry in entries:
        category = entry.category()
        start = entry.start or 0
        stop = start + (entry.duration or 0)
        channel, title = entry.channel_name or '', entry.title or 'No title'
        if category == 'recording':
            size = size_of(entry)
            tasks.append(Task('server', RECORDING, ('server', entry.uuid or entry.htsp_id), title,
                              join(channel, left_words(stop, now), format_size(size) if size else ''),
                              fraction(now - start, entry.duration), start, entry))
        elif category == 'upcoming':
            tasks.append(Task('server', NEXT, ('server', entry.uuid or entry.htsp_id), title,
                              join(channel, span_words(start, stop, now)), None, start, entry))
        elif category == 'failed' and now - FAILURE_SECONDS < stop <= now + 60:
            # Its number can be another recording's after the server was started again.
            tasks.append(Task('server', FAILED, ('server', channel, title, start), title,
                              join(channel, entry.error or entry.status or ''), None, start, entry))
    return tasks


def playlist_tasks(items, active, now):
    tasks = []
    for item in items:
        if item.state in PENDING:
            if getattr(active.get(item.id), 'job', None) is None:
                tasks.append(Task('playlist', NEXT, ('playlist', item.id), item.title,
                                  join(item.channel_name, span_words(item.start, item.stop, now), item.message),
                                  None, item.start, item))
        elif item.state in (ITEM_FAILED, MISSED) and now - FAILURE_SECONDS < item.stop:
            tasks.append(Task('playlist', FAILED, ('playlist', item.id), item.title,
                              join(item.channel_name, item.message), None, item.start, item))
    return tasks


def job_tasks(jobs, titles, now):
    """``titles`` has the title of the planned recording that a job is made for."""
    tasks = []
    for job in jobs:
        recorder = job.recorder
        path = getattr(recorder, 'file_path', None) or ''
        channel = getattr(job.channel, 'name', '') or ''
        title = titles.get(id(job)) or channel or Path(path).name or 'Recording'
        start = getattr(recorder, 'started_at', None) or 0
        if job.is_running or job.finishing is not None:
            left = ('Saving the end' if job.finishing is not None else
                    'Nothing is coming in' if getattr(recorder, 'stall_count', 0) > STALL_LIMIT else
                    left_words(job.end, now) if job.end else '')
            tasks.append(Task('job', RECORDING, ('job', id(job)), title,
                              join(channel if channel != title else 'This computer', left),
                              fraction(now - start, job.end - start) if job.end and start else None, start, job))
        elif job.error and not job.planned:
            tasks.append(Task('job', FAILED, ('job', path, int(start)), title, str(job.error), None, start, job))
    return tasks


def conversion_tasks(conversions):
    tasks = []
    for conversion in conversions:
        start = getattr(conversion, 'queued_at', 0)
        if conversion.status in (convert.WAITING, convert.CONVERTING):
            running = conversion.status == convert.CONVERTING
            done = conversion.progress if running else None
            words = f'{done * 100:.0f}%' if done is not None else '' if running else 'Waiting for the one before it'
            tasks.append(Task('conversion', CONVERTING, ('conversion', id(conversion)), Path(conversion.target).name,
                              words or 'Starting', done, start, conversion))
        elif conversion.status == convert.FAILED:
            tasks.append(Task('conversion', FAILED, ('conversion', conversion.target, int(start)),
                              Path(conversion.source).name, f'Not converted. {conversion.error}', None, start, conversion))
    return tasks


def key_text(key):
    return '|'.join(str(part) for part in key)


class RecordingTasks(QObject):
    """``host`` is the main window."""

    changed = pyqtSignal()
    # How many recordings run, on the server and here.
    recordings_changed = pyqtSignal(int)
    # Generation, entries or None, error or None; sent from the fetch thread.
    _server_fetched = pyqtSignal(int, object, object)

    def __init__(self, host):
        super().__init__(host)
        self._host = host
        self.tasks = []
        self._server_entries = []
        # The server is read off the UI thread over a connection of its own,
        # which only the fetch thread touches. One fetch runs at a time.
        self.open_backend = create_backend
        self._backend = None
        self._backend_key = None
        self._fetching = False
        self._fetch_again = False
        # Bumped when the server changes, so an answer from the old one is dropped.
        self._generation = 0
        self.error = ''
        # A stop or cancel sent to the server and not answered yet; one at a time.
        self.changing = False
        self._server_fetched.connect(self._on_server_fetched)
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.refresh)
        self.update_timer.start(REFRESH_MS)

    def clear_server_tasks(self):
        """Drop what the server said, for example after the server changes."""
        self._server_entries = []
        self._generation += 1

    def refresh(self, server=True):
        """Put the tasks together again and, with ``server``, begin to read the server's recordings.

        What it answers shows when it arrives. A failed read keeps what is known.
        """
        if getattr(self._host, '_closing', False):
            return
        if server:
            self._fetch_server_entries()
        self._put_together()

    def _put_together(self):
        host, now = self._host, int(time.time())
        recordings = getattr(getattr(host, 'direct', None), 'recordings', None)
        active = dict(getattr(recordings, 'active', None) or {})
        items = list(getattr(recordings, 'items', None) or [])
        titles = {id(active[item.id].job): item.title for item in items
                  if item.id in active and getattr(active[item.id], 'job', None) is not None}
        tasks = server_tasks(self._server_entries, host.recording_size, now)
        tasks += job_tasks(getattr(host, 'local_jobs', None) or [], titles, now)
        tasks += playlist_tasks(items, active, now)
        tasks += conversion_tasks(getattr(host, 'conversions', None) or [])
        dismissed = set(host.config.get('dismissed_failures') or [])
        self.tasks = [task for task in tasks if task.state != FAILED or key_text(task.key) not in dismissed]
        self.recordings_changed.emit(self.running())
        self.changed.emit()

    def running(self):
        return sum(1 for task in self.tasks if task.state == RECORDING)

    def in_state(self, state):
        """The tasks of one part of the popup, in the order they are shown."""
        tasks = sorted((task for task in self.tasks if task.state == state), key=lambda task: task.start)
        if state == FAILED:
            tasks.reverse()
        return tasks[:MOST_NEXT] if state == NEXT else tasks

    def dismiss(self, task):
        """Tell a failure no more, also after the next start."""
        kept = [*(self._host.config.get('dismissed_failures') or []), key_text(task.key)]
        self._host.config['dismissed_failures'] = kept[-MOST_DISMISSED:]
        self._host.save_config()
        self._put_together()

    def can_stop(self, task):
        """Not while the server has not answered the last change, or the end of a file is being saved."""
        if task.kind == 'server':
            return not self.changing
        return task.kind != 'job' or task.source.finishing is None

    def stop(self, task):
        """Stop a recording or a conversion, or cancel what is planned."""
        if not self.can_stop(task):
            return
        host = self._host
        if task.kind == 'server':
            self._change_on_server(task)
            return
        if task.kind == 'conversion':
            host.cancel_conversion(task.source)
        elif task.kind == 'job':
            host.stop_local_recording(task.source)
        else:
            host.direct.recordings.cancel(task.source.id)
        self.refresh(server=False)

    def _change_on_server(self, task):
        """The answer comes later: a server can take seconds to write a recording out."""
        if self.changing:
            return
        host, entry, stopping = self._host, task.source, task.state == RECORDING

        def change(backend):
            (backend.stop_dvr_entry if stopping else backend.cancel_dvr_entry)(entry)

        def done(_result, error):
            self.changing = False
            if error is not None:
                print(f"Debug: Could not change a recording: {error}")
                QMessageBox.critical(host, "Recordings",
                                     f"{task.title} could not be {'stopped' if stopping else 'cancelled'}: {error}")
            else:
                host.statusbar.showMessage(f"Stopped {task.title}. The recorded file is kept." if stopping
                                           else f"Cancelled {task.title}.")
                if stopping:
                    host.sync_recording_indicator()
            self.refresh()

        self.changing = True
        self.changed.emit()
        try:
            host.run_dvr_change(change, done)
        except Exception as error:
            done(None, error)

    # The server

    def _fetch_server_entries(self):
        host = self._host
        server = host.current_server()
        if not server or not host._server_requests_ready():
            self._apply_server_entries([])
            return
        if self._fetching:
            # Ask again once the running fetch is done, so a change just made shows.
            self._fetch_again = True
            return
        # Over HTSP, listing recordings means the server first sends every
        # channel. The window's connection already holds them; with a huge
        # playlist, a second connection doubled the work of loading the list.
        state, entries = host.synced_recordings(server)
        if state == 'loading':
            # The window asks again once its channels are in.
            return
        if state == 'synced':
            self._close_backend()
            self._on_server_fetched(self._generation, entries, None)
            return
        self._fetching = True
        self._fetch_again = False
        threading.Thread(target=self._read_server_entries, args=(self._generation, dict(server)),
                         name='tasks-fetch', daemon=True).start()

    def _read_server_entries(self, generation, server):
        """Runs on the fetch thread."""
        entries = error = None
        try:
            key = sorted((name, str(value)) for name, value in server.items())
            if self._backend is not None and self._backend_key != key:
                self._close_backend()
            if self._backend is None:
                self._backend = self.open_backend(server)
                self._backend_key = key
            entries = self._backend.list_dvr_entries()
        except Exception as exc:
            error = exc
            # Connect again next time; the connection may be broken.
            self._close_backend()
        if getattr(self._host, '_closing', False):
            self._close_backend()
            return
        try:
            self._server_fetched.emit(generation, entries, error)
        except RuntimeError:
            # The window closed while the server was answering.
            self._close_backend()

    def _close_backend(self):
        backend, self._backend, self._backend_key = self._backend, None, None
        if backend is not None:
            try:
                backend.close()
            except Exception:
                pass

    def _on_server_fetched(self, generation, entries, error):
        self._fetching = False
        if getattr(self._host, '_closing', False):
            return
        if generation != self._generation:
            # The server changed while this one was answering.
            self._fetch_server_entries()
            return
        if error is None:
            self._apply_server_entries(entries)
        else:
            print(f"Debug: Error reading the server's recordings: {error}")
            self.error = "The server's recordings could not be read."
        self._put_together()
        if self._fetch_again:
            self._fetch_server_entries()

    def _apply_server_entries(self, entries):
        self._server_entries = list(entries)
        self.error = ''
        self._host.channel_recordings_changed(self._server_entries)
