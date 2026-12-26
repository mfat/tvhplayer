"""The recordings of a source beside the player."""

import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from test_direct_window import Window
from test_pyqt6_ui import _slow_dvr_window, _wait_until

from tvhplayer.core import recording_rows as rows
from tvhplayer.core.library import DONE, FAILED, MISSED, RECORDING, SCHEDULED, Recording
from tvhplayer.core.models import DvrEntry

NOW = int(time.mktime((2026, 12, 25, 14, 33, 0, 0, 0, -1)))


def test_when_and_how_long_in_words():
    hour = 3600
    assert rows.span_words(NOW - 1980, NOW + 720, NOW) == 'Today 14:00 – 14:45'
    assert rows.span_words(NOW - 24 * hour, NOW - 23 * hour, NOW) == 'Yesterday 14:33 – 15:33'
    assert rows.span_words(NOW + 24 * hour, 0, NOW) == 'Tomorrow 14:33'
    assert rows.span_words(NOW - 48 * hour, NOW - 47 * hour, NOW) == '23 Dec 14:33 – 15:33'
    assert rows.span_words(0, 0, NOW) == ''
    assert rows.left_words(NOW + 721, NOW) == '13 min left' and rows.left_words(NOW - 5, NOW) == '0 min left'
    assert rows.left_words(NOW + 3900, NOW) == '1 h 05 min left'


def test_a_servers_recordings_as_rows():
    entry = lambda uuid, start, **values: DvrEntry(uuid=uuid, title=uuid, channel_name='City', start=start, duration=2700, **values)
    entries = [
        entry('old', NOW - 90000, status='Completed OK'),
        entry('later', NOW + 9000, sched_status='scheduled'),
        entry('sooner', NOW + 5000, sched_status='scheduled'),
        entry('on', NOW - 1980, sched_status='recording'),
        entry('bad', NOW - 80000, status='Time missed', error='No free tuner'),
        entry('worse', NOW - 95000, errors=3, status='Completed OK'),
    ]
    found = rows.in_order(rows.server_rows(entries, lambda item: 880_000_000 if item.uuid in ('on', 'old') else None))
    assert [(row.title, row.state, row.note(NOW)) for row in found] == [
        ('on', 'Recording', '880 MB · 12 min left'), ('sooner', 'Planned', ''), ('later', 'Planned', ''),
        ('bad', 'Failed', 'No free tuner'), ('old', 'Recorded', '880 MB'), ('worse', 'Failed', '3 errors')]
    assert [row.title for row in rows.matching(found, 'Failed', '')] == ['bad', 'worse']
    assert [row.title for row in rows.matching(found, '', 'CITY')] == [row.title for row in found]
    assert rows.matching(found, 'Planned', 'old') == []


def test_a_playlists_recordings_as_rows():
    item = lambda number, state, **values: Recording(number, 's', 1, f'r{number}', NOW, NOW + 3600, state, channel_name='A', **values)
    items = [item(1, SCHEDULED, early=5, late=10), item(2, DONE, file='/x'), item(3, FAILED, message='No room'),
             item(4, MISSED, message='Off'), item(5, RECORDING, file='/y', late=10), item(6, DONE, file='/gone', message='Cut short')]
    found = rows.playlist_rows(items, {'/x': 1_200_000_000, '/y': None, '/gone': None})
    assert [(row.state, row.note(NOW)) for row in found] == [
        ('Planned', 'Extra time 14:28 – 15:43'), ('Recorded', '1.2 GB'), ('Failed', 'No room'), ('Failed', 'Off'),
        ('Recording', '1 h 10 min left'), ('Recorded', 'Cut short')]


def test_the_disk_in_words():
    disk = rows.disk('Server', (38 * 10 ** 9, 10 ** 12), 50)
    assert (disk.free_words(), disk.total_words(), disk.low, round(disk.used, 2)) == ('38.0 GB free', 'of 1.0 TB', True, 0.96)
    assert not rows.disk('Server', (38 * 10 ** 9, 10 ** 12), 5).low
    assert rows.disk('Server', None, 5) is None and rows.disk('Server', (0, 0), 5) is None
    assert rows.look_at_files(None, ['/not/there']) == ({'/not/there': None}, None)


@pytest.fixture
def slow(monkeypatch, tmp_path):
    app, ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    window.server_combo.blockSignals(True)
    backend.get_disk_space = lambda: (300 * 10 ** 9, 500 * 10 ** 9)
    window.channel_recordings_changed(list(backend.entries))
    window.show()
    window.show_dvr_status()
    app.processEvents()
    yield SimpleNamespace(app=app, ui=ui, window=window, backend=backend, gate=gate, pane=window.recordings_pane)
    gate.set()
    window.close()
    app.processEvents()


def _choose(pane, title):
    place = next(number for number, row in enumerate(pane.model.rows) if row.title == title)
    pane.list.setCurrentIndex(pane.model.index(place))


@pytest.mark.servers
def test_stopping_on_a_slow_server_does_not_freeze_the_window(slow):
    pane, window = slow.pane, slow.window
    assert [row.title for row in pane.model.rows] == ['News', 'Later'] and window.view_rail.buttons['recordings'].isChecked()
    _choose(pane, 'News')
    assert not pane.stop_btn.isHidden() and pane.cancel_btn.isHidden() and pane.remove_btn.isHidden()
    started = time.monotonic()
    pane.stop_btn.click()
    pane.stop_selected()
    assert time.monotonic() - started < 1 and slow.backend.stopped == []
    assert pane.stop_btn.isHidden()
    # The rows are read again meanwhile: the chosen one stays chosen.
    window.channel_recordings_changed(list(slow.backend.entries))
    assert pane.current().title == 'News' and pane.stop_btn.isHidden()
    slow.gate.set()
    _wait_until(slow.app, lambda: slow.backend.stopped == ['run'], 'the stop, once')
    _wait_until(slow.app, lambda: 'Stopped recording News' in window.status_label.text(), 'the result')
    window.channel_recordings_changed([entry for entry in slow.backend.entries if entry.uuid == 'soon'])
    assert [row.title for row in pane.model.rows] == ['Later'] and pane.stop_btn.isHidden()


@pytest.mark.servers
def test_a_server_that_refuses_is_reported_and_can_be_asked_again(slow, monkeypatch):
    told = []
    monkeypatch.setattr('tvhplayer.recordings_view.QMessageBox.warning', lambda *args: told.append(args[2]))
    monkeypatch.setattr(slow.window, 'run_dvr_change', lambda change, done: done(None, OSError('gone')))
    _choose(slow.pane, 'Later')
    assert not slow.pane.cancel_btn.isHidden()
    slow.pane.cancel_btn.click()
    assert told == ['Later could not be cancelled: gone'] and not slow.pane.cancel_btn.isHidden()


@pytest.mark.servers
def test_the_filter_the_search_and_the_disk(slow):
    pane, window = slow.pane, slow.window
    _wait_until(slow.app, lambda: not pane.disk_box.isHidden(), 'the disk')
    assert (pane.disk_place.text(), pane.disk_free.text(), pane.disk_total.text()) == ('tv', '300 GB free', 'of 500 GB')
    pane.states.setCurrentRow(2)
    assert [row.title for row in pane.model.rows] == ['Later']
    pane.states.setCurrentRow(4)
    assert pane.stack.currentWidget() is pane.empty
    pane.states.setCurrentRow(0)
    window._focus_search()
    assert window.search_btn.isChecked() and slow.app.focusWidget() is pane.search_box and window.search_box.isHidden()
    pane.search_box.setText('irinn')
    assert [row.title for row in pane.model.rows] == ['News']
    # Each view keeps its own search.
    window.view_rail.buttons['channels'].click()
    assert not window.search_btn.isChecked() and window.channel_list.isVisible()
    window.view_rail.buttons['recordings'].click()
    assert window.search_btn.isChecked()
    QTest.keyClick(pane.search_box, Qt.Key.Key_Escape)
    assert not window.search_btn.isChecked() and len(pane.model.rows) == 2


@pytest.mark.servers
def test_an_answer_about_another_source_is_dropped(slow, monkeypatch):
    pane, window = slow.pane, slow.window
    _wait_until(slow.app, lambda: not pane._looking, 'the first look')
    asked = []
    monkeypatch.setattr(window, 'look_at_recordings', lambda paths, done: asked.append(done))
    pane._looks = 0
    pane.refresh()
    window.current_server = lambda: {'name': 'other', 'url': 'http://other'}
    pane.refresh()
    asked[0](({}, (1, 2)), None)
    assert pane._space is None
    # Nothing is asked while the view is not shown.
    window.show_view('channels')
    count = len(asked)
    pane.refresh()
    assert len(asked) == count and not pane._timer.isActive()


def test_the_recordings_of_a_playlist(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    try:
        tv.add(guide=False)
        window = tv.window
        window.config['local_recording_dir'] = str(tmp_path)
        window.show()
        window.dvr_status_action.trigger()
        pane = window.recordings_pane
        assert pane.isVisible() and not pane.note.isHidden() and window.plan_btn.isVisible()
        assert pane.stack.currentWidget() is pane.empty
        tv.features.record(tv.channel(0), 'Film', tv.now + 3000, tv.now + 3600)
        tv.settle()
        tv.until(lambda: len(pane.model.rows) == 1, 'the plan')
        _choose(pane, 'Film')
        assert not pane.cancel_btn.isHidden() and pane.show_btn.isHidden() and pane.remove_btn.isHidden()
        tv.until(lambda: pane.disk_place.text() == 'This computer' and not pane.disk_box.isHidden(), 'the disk')
        # Another playlist has none of them.
        source = window._direct_source()
        monkeypatch.setattr(window, '_direct_source', lambda: SimpleNamespace(state_id='other'))
        pane.refresh()
        assert pane.model.rows == []
        monkeypatch.setattr(window, '_direct_source', lambda: source)
        pane.refresh()
        _choose(pane, 'Film')
        pane.cancel_btn.click()
        tv.settle()
        tv.until(lambda: pane.model.rows == [], 'the cancel')
        assert pane.cancel_btn.isHidden()
    finally:
        tv.close()


@pytest.mark.servers
def test_a_recording_made_by_hand_and_a_file_that_is_gone(slow, monkeypatch, tmp_path):
    pane, window = slow.pane, slow.window
    path = tmp_path / 'News.ts'
    path.write_bytes(b'x' * 2_000_000)
    job = SimpleNamespace(recorder=SimpleNamespace(file_path=str(path), started_at=time.time() - 60), channel=slow.ui.Channel(uuid='n', name='BBC'),
                          is_running=True, finishing=None, error='', end=time.time() + 600, planned=False, managed=None)
    window.local_jobs.append(job)
    monkeypatch.setattr(window, '_refresh_tasks', lambda *_a, **_k: None)
    monkeypatch.setattr(window.tasks, 'refresh', lambda *_a, **_k: None)
    try:
        pane.refresh()
        _wait_until(slow.app, lambda: any(row.title == 'News.ts' and '2 MB' in row.note(time.time()) for row in pane.model.rows), 'the size')
        # One made for a planned recording has a row of its own already.
        job.planned = True
        pane.refresh()
        assert all(row.title != 'News.ts' for row in pane.model.rows)
        job.planned, job.is_running = False, False
        pane.refresh()
        _choose(pane, 'News.ts')
        assert pane.current().state == 'Recorded' and not pane.show_btn.isHidden()
        shown = []
        monkeypatch.setattr('tvhplayer.recordings_view.show_in_file_manager', lambda file: shown.append(file) or True)
        pane.show_btn.click()
        assert shown == [str(path)]
    finally:
        window.local_jobs.clear()


@pytest.mark.servers
def test_the_space_on_a_servers_disk_over_htsp():
    from tvhplayer.core.htsp_backend import HtspBackend

    asked = []
    backend = HtspBackend.__new__(HtspBackend)
    backend._rpc = lambda method, args=None: asked.append(method) or {'freediskspace': 5, 'useddiskspace': 1, 'totaldiskspace': 6}
    assert backend.get_disk_space() == (5, 6) and asked == ['getDiskSpace']
    backend._rpc = lambda method, args=None: {}
    assert backend.get_disk_space() is None
