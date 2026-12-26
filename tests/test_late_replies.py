"""Answers of a server that come after TV Sources was closed or deleted, or shows another server (#116)."""

import gc

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QWidget

from builds import needs_servers

needs_servers()

from tests import test_server_accounts as accounts
from tvhplayer import add_source
from tvhplayer.core.tuner_sources import ServerSources
from tvhplayer import source_widgets



@pytest.fixture
def tv(monkeypatch, tmp_path):
    window = accounts.Window(monkeypatch, tmp_path, ('First', 'Second'))
    window.pending = []
    monkeypatch.setattr(window.ui.TvSourcesDialog, '_test_server', lambda *_a, **_k: None)

    def start(call):
        # As ServerCall.start does, without the thread: the test answers.
        source_widgets._UNDELIVERED.add(call)
        call.done.connect(call._delivered)
        window.pending.append(call)

    monkeypatch.setattr(source_widgets.ServerCall, 'start', start)
    yield window
    window.close()


def opened(tv, name='First'):
    dialog = tv.ui.TvSourcesDialog(tv.window)
    dialog.load_servers(tv.window.servers)
    dialog.select_server(tv.entry(name))
    return dialog


def deleted(tv, widget):
    widget.deleteLater()
    tv.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    tv.app.processEvents()
    assert sip.isdeleted(widget)


def answer(tv, calls, error):
    for call in calls:
        call.done.emit(None if error else ServerSources(), error)
    tv.app.processEvents()
    assert not source_widgets._UNDELIVERED.intersection(calls), 'an answer that is dropped lets go of its call too'


@pytest.mark.parametrize('error', ('', 'Late reply'), ids=('success', 'failure'))
@pytest.mark.parametrize('end', ('closed', 'closed and deleted', 'deleted', 'deleted with its parent'))
def test_an_answer_after_the_end_is_dropped(tv, end, error):
    """The deleted ones raised RuntimeError: the list was gone."""
    parent = QWidget()
    dialog = opened(tv)
    if 'parent' in end:
        dialog.setParent(parent)
    calls, panel = list(tv.pending), dialog.networks.panel
    assert calls
    if end.startswith('closed'):
        dialog.close()
    if 'parent' in end:
        deleted(tv, parent)
        assert sip.isdeleted(dialog)
    elif 'deleted' in end:
        deleted(tv, dialog)
    answer(tv, calls, error)
    assert not panel._calls._running
    gc.collect()


def test_an_old_answer_leaves_a_window_opened_again_alone(tv):
    first = opened(tv)
    old = list(tv.pending)
    first.close()
    deleted(tv, first)
    again = opened(tv)
    panel, read = again.networks.panel, []
    panel.networks_read.connect(lambda: read.append(True))
    new = [call for call in tv.pending if call not in old]
    answer(tv, old, 'Late reply')
    assert panel._reading and not read and panel._read_error == ''
    # Its own arrives, once.
    answer(tv, new, '')
    assert not panel._reading and read == [True]
    answer(tv, old, '')
    assert read == [True]
    again.close()


def test_an_answer_of_the_server_shown_before_is_dropped(tv):
    dialog = opened(tv)
    panel, read = dialog.networks.panel, []
    old = list(tv.pending)
    dialog.select_server(tv.entry('Second'))
    new = [call for call in tv.pending if call not in old]
    assert new
    panel.networks_read.connect(lambda: read.append(panel._server['name']))
    answer(tv, old, '')
    assert not read and panel._reading
    answer(tv, new, '')
    assert read == ['Second']
    dialog.close()
