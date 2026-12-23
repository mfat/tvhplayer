import os
import threading
import time

import pytest

from tvhplayer import spinner_debug

# Reports are written by a thread of their own, which a busy machine can hold up.
REPORT_SECONDS = 20


def test_off_unless_asked(monkeypatch):
    monkeypatch.delenv(spinner_debug.DEBUG_ENV, raising=False)
    assert not spinner_debug.enabled()
    monkeypatch.setenv(spinner_debug.DEBUG_ENV, '0')
    assert not spinner_debug.enabled()
    monkeypatch.setenv(spinner_debug.DEBUG_ENV, '1')
    assert spinner_debug.enabled()


def test_module_hooks_do_nothing_when_off(monkeypatch):
    monkeypatch.setattr(spinner_debug, '_watch', None)
    spinner_debug.started()
    spinner_debug.tick()
    spinner_debug.painted(1.0)
    spinner_debug.stopped()


def test_faulthandler_dump_comes_with_the_late_tick():
    out = []
    watch = spinner_debug.SpinnerWatch(out=out.append)
    watch.started()
    watch.tick()
    # A busy machine writes the dump later than asked.
    deadline = time.monotonic() + REPORT_SECONDS
    while time.monotonic() < deadline and not os.fstat(watch._dump.fileno()).st_size:
        time.sleep(0.01)
    time.sleep(0.05)
    watch.tick()
    watch.stopped()
    deadline = time.monotonic() + REPORT_SECONDS
    while time.monotonic() < deadline and not any('stopped after' in line for line in out):
        time.sleep(0.01)
    report = next(line for line in out if line.startswith('tick late'))
    assert 'faulthandler, all threads' in report
    assert 'test_faulthandler_dump_comes_with_the_late_tick' in report


def test_the_dump_is_read_without_pread_as_on_windows(monkeypatch, tmp_path):
    with open(tmp_path / 'dump', 'w+b', buffering=0) as handle:
        handle.write(b'first')
        for pread in (True, False):
            if not pread:
                monkeypatch.delattr(spinner_debug.os, 'pread', raising=False)
            assert spinner_debug._read_at(handle.fileno(), 3, 2) == b'rst'
        handle.write(b' second')
    assert (tmp_path / 'dump').read_bytes() == b'first second'


def test_on_time_ticks_are_not_reported():
    out = []
    watch = spinner_debug.SpinnerWatch(out=out.append)
    watch.started()
    slowest, last = 0.0, time.perf_counter()
    for _ in range(5):
        time.sleep(0.016)
        watch.tick()
        now = time.perf_counter()
        slowest, last = max(slowest, now - last), now
    watch.stopped()
    deadline = time.monotonic() + REPORT_SECONDS
    while time.monotonic() < deadline and not any('stopped after' in line for line in out):
        time.sleep(0.01)
    if slowest > spinner_debug.LATE_SECONDS * 0.8:
        pytest.skip('the machine was too busy to tick on time')
    assert not any(line.startswith('tick late') for line in out)
    assert '0 late' in out[-1]


def test_threads_in_blocking_calls_are_marked_waiting():
    event = threading.Event()
    waiter = threading.Thread(target=event.wait, name='sleeper')
    waiter.start()
    try:
        time.sleep(0.02)
        text = spinner_debug.format_late(0.2, [spinner_debug.snapshot()])
    finally:
        event.set()
        waiter.join()
    assert 'sleeper: waiting at' in text


def test_a_stall_that_ends_with_the_stop_is_reported():
    # The window is often busy right as the picture comes: the spinner stops
    # without another tick, and that stall must still be reported.
    out = []
    watch = spinner_debug.SpinnerWatch(out=out.append)
    watch.started()
    watch.tick()
    time.sleep(spinner_debug.FAULT_SECONDS + 0.05)
    watch.stopped()
    deadline = time.monotonic() + REPORT_SECONDS
    while time.monotonic() < deadline and not any('stopped after' in line for line in out):
        time.sleep(0.01)
    report = next((line for line in out if line.startswith('tick late')), None)
    assert report is not None, out
    assert 'test_a_stall_that_ends_with_the_stop_is_reported' in report
    assert '1 late' in out[-1]
