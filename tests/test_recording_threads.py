"""A slow recordings folder keeps only the recording waiting, and a recorder that starts late is stopped."""

import threading
import time

import pytest

from tests.test_direct_recordings import T0, Recorder, World
from tests.test_pyqt6_ui import _wait_until
from tvhplayer import direct_recordings as module
from tvhplayer.core.library import DONE, FAILED, RECORDING, SCHEDULED
from tvhplayer.workers import Workers


class Steps:
    """Workers whose work and answers wait until they are let go, one by one."""

    closed = False

    def __init__(self):
        self.queue = []

    def in_turn(self, work, done=None):
        result = work()
        if done is not None:
            done(result, None)

    def apart(self, work, done=None):
        self.queue.append((work, done))

    def work(self):
        """The oldest job, without its answer, which is returned."""
        work, done = self.queue.pop(0)
        result = error = None
        try:
            result = work()
        except Exception as problem:
            error = problem
        return lambda: done and done(result, error)

    def step(self):
        self.work()()

    def all(self):
        while self.queue:
            self.step()


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'LEAST_SPACE', 0)
    world = World(tmp_path)
    world.workers = world.recordings.workers = Steps()
    yield world
    world.recordings.shutdown()


def to_the_start(world):
    """Up to the job that starts ffmpeg."""
    number = world.add()
    world.workers.step()
    world.workers.step()
    assert len(world.workers.queue) == 1 and world.recordings.recording_count(world.source.state_id) == 1
    return number


@pytest.mark.parametrize('moment', ['before', 'during', 'after'])
def test_cancelling_while_it_starts(world, moment):
    number = to_the_start(world)
    recorder, = world.host.recorders
    if moment == 'before':
        world.recordings.cancel(number)
        world.workers.all()
        assert not hasattr(recorder, 'url')
    elif moment == 'during':
        real = recorder.start
        recorder.start = lambda *args, **options: (real(*args, **options), world.recordings.cancel(number))
        world.workers.all()
        assert hasattr(recorder, 'url')
    else:
        answer = world.workers.work()
        assert recorder.running
        world.recordings.cancel(number)
        answer()
        world.workers.all()
    assert not recorder.running and not world.recordings.active and world.library.recordings() == []
    assert world.recordings.recording_count(world.source.state_id) == 0


@pytest.mark.parametrize('answered', [False, True])
def test_closing_while_it_starts(world, answered):
    number = to_the_start(world)
    recorder, = world.host.recorders
    if answered:
        world.workers.work()
        world.recordings.shutdown()
    else:
        going, go_on, real = threading.Event(), threading.Event(), recorder.start

        def start(*args, **options):
            real(*args, **options)
            going.set()
            assert go_on.wait(10)

        recorder.start = start
        thread = threading.Thread(target=world.workers.work)
        thread.start()
        assert going.wait(10)
        threading.Timer(0.1, go_on.set).start()
        world.recordings.shutdown()
        # Only then may the app end.
        assert not recorder.running
        thread.join(10)
    assert not recorder.running
    # It goes on when the app is back in time.
    assert world.item(number).state == SCHEDULED


def test_two_that_start_together_get_files_of_their_own(world):
    world.add('Same')
    world.add('Same')
    for _ in range(4):
        world.workers.step()
    first, second = world.workers.work(), world.workers.work()
    first(), second()
    paths = [recorder.file_path for recorder in world.host.recorders]
    assert len(set(paths)) == 2


def test_only_one_takes_the_last_stream_while_both_begin(world):
    world.source.max_streams = 1
    first, second = world.add('First'), world.add('Second')
    world.workers.all()
    assert world.item(first).state == RECORDING and 'one stream' in world.item(second).message
    assert len(world.host.recorders) == 1


def test_playback_goes_on_when_there_is_no_folder(world, monkeypatch):
    world.source.max_streams = world.host.playing = 1
    monkeypatch.setattr(module, 'LEAST_SPACE', 1 << 62)
    number = world.add()
    world.workers.all()
    assert not world.host.stopped and 'disk space' in world.item(number).message
    monkeypatch.setattr(module, 'LEAST_SPACE', 0)
    world.at(6)
    world.workers.all()
    assert world.host.stopped == [('Film', 1)] and world.item(number).state == RECORDING


def test_a_slow_check_is_not_asked_twice_nor_applied_late(world):
    number = world.add()
    world.workers.all()
    recorder, = world.host.recorders
    recorder.grow()
    world.at(2)
    world.at(4)
    assert len(world.workers.queue) == 1
    recorder.running = False
    late = world.workers.work()
    world.recordings.cancel(number)
    late()
    world.workers.all()
    assert world.item(number).state == DONE and len(world.host.recorders) == 1


def test_what_ends_is_not_begun_again_meanwhile(world):
    number = world.add()
    world.workers.all()
    world.host.recorders[0].grow()
    world.recordings.cancel(number)
    world.recordings.cancel(number)
    world.at(10, step=2)
    assert len(world.workers.queue) == 1 and world.item(number).state == RECORDING
    # Closing the app now does not lose that it was stopped.
    world.recordings.shutdown()
    saved, = world.library.recordings()
    assert saved.state == DONE and len(world.host.recorders) == 1


def test_a_list_read_before_a_change_is_read_again(world):
    number = world.add()
    world.workers.all()
    held = []
    read = world.workers.in_turn
    world.workers.in_turn = lambda work, done=None: held.append((work(), done))
    world.recordings.refresh()
    world.workers.in_turn = read
    world.host.recorders[0].grow()
    world.recordings.cancel(number)
    world.workers.all()
    (items, done), = held
    assert items[0].state == RECORDING
    done(items, None)
    assert world.item(number).state == DONE


def test_the_window_answers_while_the_folder_is_slow(tmp_path, monkeypatch):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    main, on_main = threading.current_thread(), []

    def slow(name, real, seconds=0.2):
        def call(*args, **options):
            if threading.current_thread() is main:
                on_main.append(name)
            time.sleep(seconds)
            return real(*args, **options)
        return call

    monkeypatch.setattr(module, 'LEAST_SPACE', 0)
    monkeypatch.setattr(module, '_folder_problem', slow('folder', module._folder_problem))
    monkeypatch.setattr(module, 'free_path', slow('name', module.free_path))
    monkeypatch.setattr(module, '_has_content', slow('content', module._has_content))
    monkeypatch.setattr(Recorder, 'start', slow('start', Recorder.start))
    monkeypatch.setattr(Recorder, 'status', slow('status', Recorder.status))
    world = World(tmp_path)
    workers = world.recordings.workers = Workers()
    beats = []
    timer = QTimer()
    timer.timeout.connect(lambda: beats.append(time.monotonic()))
    timer.start(10)
    try:
        added = []
        world.recordings.add(world.source, world.channel, 'Film', T0, T0 + 600, lambda item, _error: added.append(item.id))
        _wait_until(app, lambda: added and world.recordings.items[0].state == RECORDING, 'the recording')
        number, = added
        world.host.recorders[0].grow()
        world.recordings.tick()
        _wait_until(app, lambda: not workers.waiting, 'the check')
        assert world.recordings.active[number].size == 1000
        world.recordings.cancel(number)
        _wait_until(app, lambda: world.recordings.items[0].state == DONE, 'the end')
    finally:
        timer.stop()
        world.recordings.shutdown()
        workers.close()
    assert on_main == []
    assert max(after - before for before, after in zip(beats, beats[1:])) < 0.15


def test_ffmpeg_that_cannot_be_started_is_tried_again(world):
    def fail(*_args, **_options):
        raise OSError('no ffmpeg')

    number = to_the_start(world)
    world.host.recorders[0].start = fail
    world.workers.all()
    assert world.item(number).message == 'The recording could not be started.'
    assert world.recordings.recording_count(world.source.state_id) == 0
    world.at(5)
    world.workers.all()
    assert world.item(number).state == RECORDING and world.host.recorders[1].file_path.endswith('Film.ts')
    world.at(700)
    world.workers.all()
    assert world.item(number).state == FAILED
