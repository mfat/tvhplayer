"""What records, comes next or went wrong, in the popup over the player."""

import time
from types import SimpleNamespace

import pytest
from test_pyqt6_ui import _make_player, _settle, _slow_dvr_window, _wait_until

from tvhplayer import recording_tasks as rt
from tvhplayer.core import convert
from tvhplayer.core.library import FAILED, MISSED, SCHEDULED, Recording
from tvhplayer.core.models import DvrEntry

NOW = int(time.mktime((2026, 12, 25, 14, 33, 0, 0, 0, -1)))


def _entry(title, start, minutes=45, now=NOW, **values):
    return DvrEntry(uuid=title, title=title, channel_name='City', start=now + 60 * start, duration=60 * minutes, **values)


def test_a_servers_recordings_become_tasks():
    tasks = rt.server_tasks([
        _entry('On', -33, sched_status='recording'), _entry('Soon', 60, sched_status='scheduled'),
        _entry('Done', -300, status='Completed OK'), _entry('Bad', -120, status='Missed', error='No free tuner'),
        _entry('Old', -3000, status='Missed', error='x')], lambda entry: 880_000_000, NOW)
    assert [(task.title, task.state, task.line) for task in tasks] == [
        ('On', 'recording', 'City · 12 min left · 880 MB'), ('Soon', 'next', 'City · Today 15:33 – 16:18'),
        ('Bad', 'failed', 'City · No free tuner')]
    assert round(tasks[0].progress, 2) == 0.73


def test_planned_and_hand_made_recordings_become_tasks():
    item = lambda number, state, start, **values: Recording(
        number, 's', 1, f'r{number}', NOW + 60 * start, NOW + 60 * start + 3600, state, channel_name='A', **values)
    items = [item(1, SCHEDULED, 60), item(2, SCHEDULED, -10), item(3, FAILED, -90, message='No room'), item(4, MISSED, -4000)]
    job = SimpleNamespace(recorder=SimpleNamespace(file_path='/x/r2.ts', started_at=NOW - 600, stall_count=0), planned=True,
                          channel=SimpleNamespace(name='A'), is_running=True, finishing=None, error='', end=NOW + 3000)
    # The one that is recorded is a job now, and is not also what comes next.
    tasks = rt.playlist_tasks(items, {2: SimpleNamespace(job=job)}, NOW) + rt.job_tasks([job], {id(job): 'r2'}, NOW)
    assert [(task.title, task.state) for task in tasks] == [('r1', 'next'), ('r3', 'failed'), ('r2', 'recording')]
    assert tasks[-1].line == 'A · 50 min left' and round(tasks[-1].progress, 2) == 0.17
    job.recorder.stall_count = 99
    assert 'Nothing is coming in' in rt.job_tasks([job], {}, NOW)[0].line


def test_conversions_become_tasks():
    copy = lambda status, **values: SimpleNamespace(status=status, target='/x/a_edit.mp4', source='/x/a.ts', progress=None, error='', **values)
    running, waiting, bad = copy(convert.CONVERTING), copy(convert.WAITING), copy(convert.FAILED)
    running.progress, bad.error = 0.64, 'Disk full'
    tasks = rt.conversion_tasks([running, waiting, bad, copy(convert.DONE)])
    assert [(task.title, task.state, task.line) for task in tasks] == [
        ('a_edit.mp4', 'converting', '64%'), ('a_edit.mp4', 'converting', 'Waiting for the one before it'),
        ('a.ts', 'failed', 'Not converted. Disk full')]


@pytest.fixture
def world(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window._server_requests_ready = lambda: True
    window.tasks.update_timer.stop()
    monkeypatch.setattr(window.tasks, '_fetch_server_entries', lambda: None)
    window.resize(1180, 680)
    window.show()
    _settle(app)

    def answer(*entries, error=None):
        window.tasks._on_server_fetched(window.tasks._generation, list(entries), error)
        app.processEvents()

    yield SimpleNamespace(app=app, ui=ui, window=window, tasks=window.tasks, answer=answer,
                          button=window.recording_indicator, popup=window.recordings_popup)
    window.close()
    app.processEvents()


def _headings(popup):
    return [popup._body.itemAt(n).widget().text() for n in range(popup._body.count())
            if hasattr(popup._body.itemAt(n).widget(), 'text')]


@pytest.mark.servers
def test_the_button_counts_and_warns_until_the_failure_was_seen(world):
    now = int(time.time())
    button = world.button
    assert button.isVisible() and button.accessibleName() == 'Nothing is recording'
    world.answer(_entry('One', -5, now=now, sched_status='recording'), _entry('Two', -5, now=now, sched_status='recording'))
    assert button.accessibleName() == '2 recordings under way' and world.window.is_recording
    # A server that does not answer for a moment changes nothing.
    world.answer(error=RuntimeError('offline'))
    assert button.accessibleName() == '2 recordings under way' and world.window.is_recording
    bad = _entry('Bad', -60, now=now, status='Missed', error='No free tuner')
    world.answer(_entry('One', -5, now=now, sched_status='recording'), bad)
    assert button.accessibleName() == '1 recording under way, 1 failed' and button.warns()
    button.click()
    assert world.popup.isVisible() and not button.warns()
    assert _headings(world.popup) == ['Failed', 'Recording now']
    world.popup.hide()
    world.answer(bad)
    assert not button.warns() and not world.window.is_recording
    # Another one warns again.
    world.answer(bad, _entry('Worse', -61, now=now, status='Missed'))
    assert button.warns()


@pytest.mark.servers
def test_a_failure_put_away_stays_away(world):
    now = int(time.time())
    bad = _entry('Bad', -60, now=now, status='Missed', error='No free tuner')
    world.answer(bad)
    world.button.click()
    row, = world.popup.rows.values()
    assert row.button.text() == 'Dismiss' and row.button.accessibleName() == 'Dismiss Bad'
    row.button.click()
    assert world.popup.rows == {} and _headings(world.popup) == ['Nothing is recording.']
    world.answer(bad)
    assert world.tasks.tasks == [] and world.window.config_store.load()['dismissed_failures']


@pytest.mark.servers
def test_the_popup_follows_while_it_is_open(world):
    now = int(time.time())
    plans = [_entry(f'Plan {n}', 60 * n, now=now, sched_status='scheduled') for n in (4, 1, 3, 2)]
    world.answer(_entry('One', -5, now=now, sched_status='recording'), *plans)
    world.button.click()
    popup = world.popup
    assert _headings(popup) == ['Recording now', 'Next']
    # Only those that come next, the first one first.
    assert [row.title.text() for row in popup.rows.values()] == ['One', 'Plan 1', 'Plan 2', 'Plan 3']
    first = next(iter(popup.rows.values()))
    first.button.setFocus()
    world.answer(_entry('One', -20, now=now, sched_status='recording'), *plans)
    # The same rows: they are not made again, so the keyboard stays where it is.
    assert next(iter(popup.rows.values())) is first and '25 min left' in first.line.text()
    world.answer(*plans)
    assert _headings(popup)[0] == 'Nothing is recording.' and popup.focusWidget() is popup.all_btn
    popup.all_btn.click()
    assert not popup.isVisible() and world.window.recordings_pane.isVisible()


@pytest.mark.servers
def test_a_long_title_does_not_widen_the_popup(world):
    now = int(time.time())
    world.answer(_entry('A title nobody ends reading ' * 9, -5, now=now, sched_status='recording'))
    world.button.click()
    assert world.popup.width() == world.popup.WIDTH


@pytest.mark.servers
def test_stopping_does_not_freeze_the_window_and_is_asked_once(monkeypatch, tmp_path):
    app, _ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    try:
        window.show()
        window.tasks._on_server_fetched(window.tasks._generation, list(backend.entries), None)
        window.recording_indicator.click()
        rows = {row.title.text(): row for row in window.recordings_popup.rows.values()}
        started = time.monotonic()
        rows['News'].button.click()
        assert time.monotonic() - started < 1 and backend.stopped == []
        assert not rows['News'].button.isEnabled() and not rows['Later'].button.isEnabled()
        window.tasks.stop(rows['News'].task)
        gate.set()
        _wait_until(app, lambda: backend.stopped == ['run'], 'the stop, once')
        _wait_until(app, lambda: [task.title for task in window.tasks.tasks] == ['Later'], 'the refresh')
        assert 'Stopped News' in window.status_label.text() and not window.tasks.changing
    finally:
        gate.set()
        window.close()
        app.processEvents()


@pytest.mark.servers
def test_a_conversion_is_cancelled_and_a_finished_one_is_listed(world, monkeypatch, tmp_path):
    window = world.window
    source, target = tmp_path / 'a.ts', tmp_path / 'a_edit.mp4'
    source.write_bytes(b'x')
    target.write_bytes(b'x' * 5_000_000)
    monkeypatch.setattr(convert.Conversion, 'start', lambda self: setattr(self, 'status', convert.CONVERTING))
    monkeypatch.setattr(window, 'conversion_problem', lambda _text: '')
    copy = window.convert_for_editing(str(source))
    copy.progress = 0.42
    world.tasks.refresh(server=False)
    world.button.click()
    row, = world.popup.rows.values()
    assert row.line.text() == '42%' and row.button.accessibleName().startswith('Cancel ')
    row.button.click()
    assert copy._cancelled and 'original is kept' in window.status_label.text()
    world.popup.hide()
    copy.status, copy.target = convert.DONE, str(target)
    window.show_dvr_status()
    pane = window.recordings_pane
    _wait_until(world.app, lambda: any(row.title == 'a_edit.mp4' and row.size for row in pane.model.rows), 'the copy')


@pytest.mark.servers
def test_the_channel_of_a_recording_is_shown(world, monkeypatch):
    window = world.window
    asked = []
    monkeypatch.setattr(window, 'show_channel_in_list', lambda channel, matches=None: asked.append((channel.name, matches)))
    world.answer(_entry('One', -5, now=int(time.time()), sched_status='recording'))
    window.show_dvr_status()
    row, = window.recordings_pane.model.rows
    window.show_recordings_channel(row)
    (name, matches), = asked
    assert name == 'City' and matches(world.ui.Channel(uuid='c', name='City'))


@pytest.mark.servers
def test_fullscreen_has_the_title_and_the_recordings_in_its_bar(world):
    from tvhplayer.core.channel_info import NowNext, channel_key
    from tvhplayer.core.models import EpgEvent

    window, now = world.window, int(time.time())
    channel = world.ui.Channel(uuid='a', name='City News', number=1)
    window._channels, window._channels_server, window._playback_server = [channel], 's', 's'
    window._playback_channel, window._playback_active = channel, True
    window._now_next = {channel_key(channel): NowNext(EpgEvent(start=now - 9, stop=now + 900, title='Evening Report'), None)}
    window._mark_playing_channel()
    world.answer(_entry('One', -5, now=now, sched_status='recording'))
    title, button = window.fullscreen_title, window.fullscreen_recordings
    assert not title.isVisibleTo(window.controls_bar) and not button.isVisibleTo(window.controls_bar)
    window.toggle_fullscreen()
    window.floating_bar.poke()
    world.app.processEvents()
    assert title.isVisible() and title.name == 'City News' and title.details.startswith('Evening Report')
    assert button.accessibleName() == '1 recording under way'
    button.click()
    assert world.popup.isVisible() and world.popup.geometry().bottom() <= button.mapToGlobal(button.rect().topLeft()).y()
    # The bar stays while the popup over it is open.
    window.floating_bar._hide_if_idle()
    assert window.floating_bar.isVisible()
    world.popup.all_btn.click()
    assert not window.is_fullscreen and window.recordings_pane.isVisible()
    assert not title.isVisibleTo(window.controls_bar) and not button.isVisibleTo(window.controls_bar)
