import os
import sys
import traceback

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(scope='session', autouse=True)
def qapp():
    """One QApplication for the whole run.

    Tests get the application with ``QApplication.instance() or QApplication([])``
    and keep it only in a local. Without this reference it was destroyed at the
    end of each test, taking that test's windows with it, while Python still held
    wrappers of their menus. The next application could put new menus at the same
    addresses, PyQt handed back the stale wrappers, and the run crashed at random.
    """
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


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


def pytest_addoption(parser):
    parser.addoption(
        '--run-slow', action='store_true', default=False,
        help='also run the slow tests that start a real Tvheadend server',
    )


def pytest_configure(config):
    config.addinivalue_line(
        'markers', 'slow: starts a real Tvheadend server; runs only with --run-slow, best on its own',
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption('--run-slow'):
        return
    skip = pytest.mark.skip(reason='slow: run with --run-slow')
    for item in items:
        if 'slow' in item.keywords:
            item.add_marker(skip)
