import gc
import os
import sys
import threading
import traceback

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


# Kept until the process ends: see qapp.
_application = None


@pytest.fixture(scope='session', autouse=True)
def qapp():
    """One QApplication for the whole run.

    Tests get the application with ``QApplication.instance() or QApplication([])``
    and keep it only in a local. Without this reference it was destroyed at the
    end of each test, taking that test's windows with it, while Python still held
    wrappers of their menus. The next application could put new menus at the same
    addresses, PyQt handed back the stale wrappers, and the run crashed at random.

    The fixture alone let go of it at the end of the run, while windows and
    threads of the last tests were left, and some runs crashed there.
    """
    global _application
    from PyQt6.QtWidgets import QApplication

    _application = QApplication.instance() or QApplication([])
    return _application


@pytest.fixture(autouse=True)
def no_log_of_the_users(tmp_path, monkeypatch):
    """What tests do is not for the user's own log of guide updates."""
    from tvhplayer import direct_features

    monkeypatch.setattr(direct_features, 'log_dir', lambda: tmp_path / 'logs')


@pytest.fixture(autouse=True)
def forget_dns_errors():
    """A host is written to the log once in a while, so one test must not silence the next."""
    from tvhplayer.core import dns_errors

    dns_errors._reported.clear()


@pytest.fixture(autouse=True)
def no_missing_part():
    """Fail a test in which the app used a part this build was made without.

    It says so itself in many places, so the test could pass all the same. The
    test needs the marker ``servers`` or ``builtin``, or the app a check.
    """
    from tvhplayer.core import absent

    absent.used.clear()
    yield
    used = sorted(set(absent.used))
    absent.used.clear()
    assert not used, f'not in this build, and used: {used}'


@pytest.fixture(autouse=True)
def no_hidden_errors():
    """Fail a test when Qt called code of ours that raised.

    PyQt aborts the process on such an error, or only prints it where a
    debugger or crash reporter has replaced ``sys.excepthook``, as Ubuntu does.
    The tests then passed on one computer and ended the whole run on another.
    """
    errors = []
    previous = sys.excepthook
    sys.excepthook = lambda *error: errors.append(''.join(traceback.format_exception(*error)))
    yield
    sys.excepthook = previous
    assert not errors, errors[0]


@pytest.fixture(autouse=True)
def free_closed_windows():
    """Delete the main windows a test closed.

    Closing only hides them, and timers and signals keep them alive. With some
    40 MB each, one file of tests took over 3 GB, and several files at a time
    filled the memory and froze the computer.
    """
    yield
    from PyQt6 import sip
    from PyQt6.QtCore import QEvent
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    windows = [window for window in app.topLevelWidgets() if type(window).__name__ == 'MainWindow']
    closed = [window for window in windows if getattr(window, '_close_resources_done', False)]
    left_open = [window for window in windows if window not in closed and not hasattr(window, '_left_open')]
    for window in left_open:
        window._left_open = True
    for window in closed:
        # Its workers report to the window, which must still be there then.
        workers = [thread for thread in (getattr(child, '_thread', None) for child in window.children())
                   if isinstance(thread, threading.Thread) and thread.is_alive()]
        for thread in workers:
            thread.join(2)
        app.sendPostedEvents(None, QEvent.Type.MetaCall)
        if not sip.isdeleted(window) and not any(thread.is_alive() for thread in workers):
            window.deleteLater()
    if closed:
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        closed.clear()
        gc.collect()
    # Its timers would go on, and what they do would fail some later test.
    assert not left_open, 'the test left its main window open'


def pytest_addoption(parser):
    parser.addoption(
        '--run-slow', action='store_true', default=False,
        help='also run the slow tests that start a real Tvheadend server',
    )


def pytest_configure(config):
    config.addinivalue_line(
        'markers', 'slow: starts a real Tvheadend server; runs only with --run-slow, best on its own',
    )
    config.addinivalue_line(
        'markers', 'servers: needs the Tvheadend part of the app, which a build can leave out',
    )
    config.addinivalue_line(
        'markers', 'builtin: needs the built-in server, which a build can leave out',
    )
    config.addinivalue_line(
        'markers', 'alone: measures time, so CI runs it after the others and not beside them',
    )


def pytest_collection_modifyitems(config, items):
    from builds import NO_BUILTIN, NO_SERVERS, local_server, tvheadend

    for name, present, reason in (('servers', tvheadend.PRESENT, NO_SERVERS), ('builtin', local_server.PRESENT, NO_BUILTIN)):
        if not present:
            for item in items:
                if name in item.keywords:
                    item.add_marker(pytest.mark.skip(reason=reason))
    if config.getoption('--run-slow'):
        return
    skip = pytest.mark.skip(reason='slow: run with --run-slow')
    for item in items:
        if 'slow' in item.keywords:
            item.add_marker(skip)
