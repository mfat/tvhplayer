"""Work off the UI thread that ends with an answer on it."""

import threading
from PyQt6.QtCore import QObject, pyqtSignal

try:
    pass
except ImportError:
    pass


class ServerCall(QObject):
    """One request to the window's server connection, off the UI thread.

    A server that is slow or gone kept the whole window from answering for
    as long as the request took, up to the network timeout.
    """

    # Result of the request or None, error or None.
    done = pyqtSignal(object, object)

    def __init__(self, backend, request, parent=None):
        super().__init__(parent)
        self._backend = backend
        self._request = request
        self._thread = threading.Thread(target=self._run, name='server-call', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = error = None
        try:
            result = self._request(self._backend)
        except Exception as exc:
            error = exc
            print(f"Debug: Server request failed: {exc}")
        try:
            self.done.emit(result, error)
        except RuntimeError:
            # The window closed while the server was answering.
            pass


# Requests for a channel's address to one connection. A slow server answers them one after
# the other or not at all, and going through the channels would add one with each step.
ADDRESSES_AT_ONCE = 3


class AddressQueue:
    """Lets only a few requests at a time go to one connection. For the UI thread.

    One that waits is dropped, unasked, once nobody wants it any more. The
    newest goes first: it is what the user looks at. One already under way
    cannot be taken back from a connection others use, so it ends by itself.
    """

    def __init__(self, at_once=ADDRESSES_AT_ONCE):
        self._at_once = at_once
        self._waiting = []
        # By the connection's id(): each one is kept alive by its request until that has ended.
        self._running = {}

    def ask(self, connection, wanted, start):
        """Call ``start()`` when there is room, if ``wanted()`` still holds. It must not raise, and ``ended`` must follow it."""
        self._waiting.append((connection, wanted, start))
        self._next()

    def ended(self, connection):
        left = self._running.get(id(connection), 0) - 1
        if left > 0:
            self._running[id(connection)] = left
        else:
            self._running.pop(id(connection), None)
        self._next()

    def idle(self):
        return not self._waiting and not self._running

    def _next(self):
        self._waiting = [request for request in self._waiting if request[1]()]
        while True:
            # Looked up again each time: a start that fails at once has ended and let others go already.
            request = next((request for request in reversed(self._waiting)
                            if self._running.get(id(request[0]), 0) < self._at_once), None)
            if request is None:
                return
            self._waiting.remove(request)
            connection, _wanted, start = request
            self._running[id(connection)] = self._running.get(id(connection), 0) + 1
            start()
