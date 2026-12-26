"""A recording asked for at one server is made there, though another source is shown by the time it is made (#113)."""

import threading
import time
import types

import pytest

from builds import needs_servers

needs_servers()

from tests import test_server_accounts as accounts
from tvhplayer.core.models import EpgEvent


@pytest.fixture
def tv(monkeypatch, tmp_path):
    """Two servers whose channels and programmes have the same numbers. ``made`` says who recorded what."""
    made, gate = [], threading.Event()
    gate.set()
    now = int(time.time())
    events = [EpgEvent(event_id=7, title='News', start=now - 60, stop=now + 3000)]

    def on_now(self, channels):
        assert gate.wait(10)
        return {}

    monkeypatch.setattr(accounts.Backend, 'get_epg', lambda self, *_a, **_k: gate.wait(10) and events, raising=False)
    monkeypatch.setattr(accounts.Backend, 'get_now_next', on_now, raising=False)
    monkeypatch.setattr(accounts.Backend, 'create_dvr_entry',
                        lambda self, channel, *_a, **_k: made.append((self.login, channel.name)), raising=False)
    monkeypatch.setattr(accounts.Backend, 'stream_url',
                        lambda self, channel, profile=None: made.append((self.login, 'address')) or 'http://x.invalid/1', raising=False)
    window = accounts.Window(monkeypatch, tmp_path, ('First', 'Second'))
    window.made, window.gate = made, gate
    ui = window.ui
    monkeypatch.setattr(ui.QMessageBox, 'information', lambda *_a: None)
    monkeypatch.setattr(ui.QMessageBox, 'critical', lambda *a: pytest.fail(a[-1]))
    monkeypatch.setattr(ui.RecordingDurationDialog, 'exec', lambda _dialog: ui.QDialog.DialogCode.Accepted)
    yield window
    gate.set()
    for dialog in window.window.findChildren(ui.EPGDialog):
        dialog.close()
    window.close()


def show(tv, name):
    tv.window.server_combo.setCurrentIndex(tv.row(name))
    tv.until(lambda: tv.window._channel_fetch is None and tv.window._channels, 'the channels')


@pytest.mark.parametrize('late', (False, True))
def test_the_guide_window_records_on_the_server_it_was_opened_for(tv, late):
    window = tv.window
    show(tv, 'First')
    if late:
        tv.gate.clear()
    window.show_channel_epg(window._channels[0])
    if late:
        show(tv, 'Second')
        tv.gate.set()
    tv.until(lambda: window.findChildren(tv.ui.EPGDialog), 'the guide window')
    show(tv, 'Second')
    dialog, = window.findChildren(tv.ui.EPGDialog)
    dialog.schedule_recording(EpgEvent(event_id=7, title='News', start=1, stop=2))
    tv.until(lambda: tv.made, 'the recording')
    assert tv.made == [('one', 'one only')]


def test_a_recording_whose_question_is_answered_late_goes_to_its_own_server(tv):
    window = tv.window
    show(tv, 'First')
    tv.gate.clear()
    window.start_recording(window._channels[0])
    show(tv, 'Second')
    tv.gate.set()
    tv.until(lambda: tv.made, 'the recording')
    assert tv.made == [('one', 'one only')]


def test_a_recording_here_takes_the_stream_of_its_own_server(tv, monkeypatch, tmp_path):
    window = tv.window
    logins = []

    class Recorder:
        is_running, file_path, error = False, '', ''

        def start(self, url, path, username, password, options):
            logins.append(username)

    window.new_local_recorder = Recorder
    monkeypatch.setattr(window, '_begin_local_job', lambda *_a: None)
    monkeypatch.setattr(window, 'local_recording_dir', lambda: str(tmp_path))
    show(tv, 'First')
    tv.gate.clear()
    window.start_local_recording(window._channels[0])
    show(tv, 'Second')
    tv.gate.set()
    tv.until(lambda: logins, 'the recording')
    assert tv.made == [('one', 'address')] and logins == ['one']


def test_a_server_that_was_removed_records_nothing(tv):
    window = tv.window
    show(tv, 'First')
    window.show_channel_epg(window._channels[0])
    tv.until(lambda: window.findChildren(tv.ui.EPGDialog), 'the guide window')
    dialog, = window.findChildren(tv.ui.EPGDialog)
    said = []
    tv.ui.QMessageBox.critical = lambda *a: said.append(a[-1])
    window._apply_servers([server for server in window.servers if server['name'] != 'First'])
    dialog.schedule_recording(EpgEvent(event_id=7, title='News', start=1, stop=2))
    tv.until(lambda: said, 'the reason')
    assert 'no longer' in said[0] and tv.made == []
