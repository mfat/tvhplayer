"""Questions and changes for a TVHeadend server, each off the UI thread over a connection of its own."""

import time
import threading
import traceback
from PyQt6.QtCore import QObject, pyqtSignal

try:
    from .core.tvheadend import TvhAdmin, create_backend, retest_entry
    from .core.dns_errors import dns_problem
    from .core.errors import TvhAuthError, TvhConnectionError
    from .core.models import PROTOCOL_HTSP, PROTOCOL_HTTP
    from .core.saved_servers import account_key
    from .core.channel_edit import ChannelEditor
    from .core.conflicts import read_tuner_use
except ImportError:
    from core.tvheadend import TvhAdmin, create_backend, retest_entry
    from core.dns_errors import dns_problem
    from core.errors import TvhAuthError, TvhConnectionError
    from core.models import PROTOCOL_HTSP, PROTOCOL_HTTP
    from core.saved_servers import account_key
    from core.channel_edit import ChannelEditor
    from core.conflicts import read_tuner_use


def connection_problem(exc):
    """What is wrong with a connection, in plain words. The error itself goes to the log."""
    print(f"Debug: Connection test failed: {type(exc).__name__}: {exc}")
    if isinstance(exc, TvhAuthError):
        return "The server did not accept the username and password."
    problem = dns_problem(exc)
    if problem:
        return problem
    if isinstance(exc, (TvhConnectionError, OSError)):
        return "Nothing answers at this address. Check that the server is on, and that the address is right."
    return "The server gave an answer that could not be understood. Check the address and the connection method."


class ConnectionTest(QObject):
    """Try to reach one server off the UI thread."""

    # token, ok, milliseconds, error text
    done = pyqtSignal(int, bool, int, str)

    def __init__(self, server, token):
        super().__init__()
        self._server = dict(server)
        self._token = token
        self._thread = threading.Thread(target=self._run, name='server-test', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        started = time.monotonic()
        backend = None
        ok, error = True, ''
        try:
            backend = create_backend(self._server)
            backend.ping()
            if (self._server.get('protocol') or PROTOCOL_HTTP).lower() == PROTOCOL_HTSP:
                backend.close()
                backend = None
                http_backend = None
                try:
                    http_backend = create_backend(dict(self._server, protocol=PROTOCOL_HTTP))
                    http_backend.ping()
                except Exception as exc:
                    connection_problem(exc)
                    error = ('Live TV works, but the server address does not answer, so sources cannot be '
                             'listed or changed here.')
                finally:
                    if http_backend is not None:
                        try:
                            http_backend.close()
                        except Exception:
                            pass
        except Exception as exc:
            ok, error = False, connection_problem(exc)
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        self.done.emit(self._token, ok, int((time.monotonic() - started) * 1000), error)


class ChannelCount(QObject):
    """Ask one server how many channels it has, off the UI thread."""

    # What was asked for, and ``(channels, those with a programme on now)``, None for what the server did not say.
    done = pyqtSignal(object, object)

    def __init__(self, server, key):
        super().__init__()
        # Every server has it over HTTP, where one short answer is enough.
        self._server = dict(server, protocol=PROTOCOL_HTTP)
        self._key = key

    def start(self):
        threading.Thread(target=self._run, name='channel-count', daemon=True).start()

    def _run(self):
        count = backend = None
        try:
            backend = create_backend(self._server)
            count = backend.channel_count(), None
            count = count[0], backend.channels_on_now()
        except Exception as exc:
            print(f"Debug: Channels not counted: {type(exc).__name__}: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(self._key, count)
        except RuntimeError:
            # The app ended meanwhile.
            pass


class NowNextFetch(QObject):
    """Fetch what is on now and next for the channel list, off the UI thread.

    On the UI thread, a new HTSP connection waited for every channel of a big
    list before it could ask, freezing the window for seconds. ``done`` carries
    the server key and the result, or None when it could not be read.
    """

    done = pyqtSignal(str, object)

    def __init__(self, server, channels, open_backend=create_backend, parent=None):
        super().__init__(parent)
        self.server = dict(server)
        self.key = account_key(self.server)
        self._channels = list(channels)
        self._open_backend = open_backend
        self._thread = threading.Thread(target=self._run, name='now-next', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = None
        backend = None
        try:
            backend = self._open_backend(self.server)
            # Refresh directly from the current EPG grid. For HTSP this avoids
            # enableAsyncMetadata and a full channel sync every two minutes.
            live = getattr(backend, 'get_now_next_live', None)
            result = live(self._channels) if live is not None else backend.get_now_next(self._channels)
        except Exception as e:
            print(f"Debug: Could not refresh now and next: {e}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(self.key, result)
        except RuntimeError:
            # The window closed while this was on its way.
            pass


class TunerUseFetch(QObject):
    """Read how many tuners a server has and which mux each channel needs, off the UI thread."""

    done = pyqtSignal(str, object)

    def __init__(self, server, key, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self.key = key
        self._thread = threading.Thread(target=self._run, name='tuner-use', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        use = None
        try:
            with TvhAdmin(self._server) as admin:
                use = read_tuner_use(admin)
        except Exception as exc:
            # Without admin rights there is nothing to compare; no warnings for this server.
            print(f"Debug: Could not read the server's tuners: {exc}")
        try:
            self.done.emit(self.key, use)
        except RuntimeError:
            pass


class DvrChange(QObject):
    """Stop or cancel recordings on a server, off the UI thread, over a connection of its own."""

    # Result of the change or None, error or None.
    done = pyqtSignal(object, object)

    def __init__(self, server, change, open_backend=create_backend, parent=None):
        super().__init__(parent)
        self._server = server
        self._change = change
        self._open_backend = open_backend
        self._thread = threading.Thread(target=self._run, name='dvr-change', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        result = error = None
        backend = None
        try:
            backend = self._open_backend(self._server)
            result = self._change(backend)
        except Exception as exc:
            error = exc
            print(f"Debug: Recording change failed: {exc}")
            print(f"Debug: Traceback: {traceback.format_exc()}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self.done.emit(result, error)
        except RuntimeError:
            # The window closed while the server was answering.
            pass


class ChannelEditJob(QObject):
    """Run one channel change on the server, off the UI thread. Emits ``done`` with an error or ''."""

    done = pyqtSignal(str)

    def __init__(self, server, change, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._change = change
        self._thread = threading.Thread(target=self._run, name='channel-edit', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        error = ''
        try:
            with TvhAdmin(self._server) as admin:
                self._change(ChannelEditor(admin))
        except TvhAuthError:
            error = "This server's login is not allowed to change channels."
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(error)
        except RuntimeError:
            pass


class RetestJob(QObject):
    """Have the server test one playlist channel's stream again, off the UI thread.

    ``done`` carries the verdict ('working', 'failed', 'untested', 'checking',
    or '' on error), an error message, and the playlist source as saved.
    """

    done = pyqtSignal(str, str, object)

    def __init__(self, server, source, key, hide, channel_uuid, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self.source = source
        self._key = key
        self._hide = hide
        self._channel = channel_uuid
        self._thread = threading.Thread(target=self._run, name='channel-retest', daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        status, error = '', ''
        try:
            with TvhAdmin(self._server) as admin:
                status = retest_entry(admin, self.source, self._key, hide=self._hide, channel=self._channel)
        except TvhAuthError:
            error = "This server's login is not allowed to test channels."
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        try:
            self.done.emit(status, error, self.source.to_dict())
        except RuntimeError:
            pass
