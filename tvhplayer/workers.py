"""Run work off the UI thread and bring its result back to it."""

import queue
import threading

from PyQt6.QtCore import QObject, pyqtSignal


class Workers(QObject):
    """``done(result, error)`` runs on the UI thread, unless this was closed meanwhile."""

    _finished = pyqtSignal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._finished.connect(self._deliver)
        self._queue = queue.SimpleQueue()
        self._thread = None
        self.closed = False
        # Work asked for whose answer has not been delivered.
        self.waiting = 0

    def in_turn(self, work, done=None):
        """One after another, in the order asked: changes to the user's files."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._drain, name='saved-choices', daemon=True)
            self._thread.start()
        self.waiting += 1
        self._queue.put((work, done))

    def apart(self, work, done=None):
        """On a thread of its own: what may take long."""
        self.waiting += 1
        threading.Thread(target=self._run, args=(work, done), name='direct-source', daemon=True).start()

    def _drain(self):
        while True:
            item = self._queue.get()
            if item is None:
                return
            self._run(*item)

    def _run(self, work, done):
        result = error = None
        try:
            result = work()
        except Exception as problem:
            error = problem
            print(f'Debug: {getattr(work, "__name__", "work")} failed: {type(problem).__name__}: {problem}')
        try:
            self._finished.emit(done, result, error)
        except RuntimeError:
            # The window is gone.
            pass

    def _deliver(self, done, result, error):
        self.waiting -= 1
        if done is not None and not self.closed:
            done(result, error)

    def close(self, timeout=10):
        """Let changes already asked for reach the disk; drop every answer."""
        self.closed = True
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout)
            self._thread = None
