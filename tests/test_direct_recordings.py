import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tvhplayer import direct_recordings as module
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.library import DONE, FAILED, MISSED, RECORDING, SCHEDULED, Library
from tvhplayer.core.models import Channel
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.recorder import HIDDEN_ADDRESS, LocalRecorder, build_ffmpeg_command
from tvhplayer.core.source_session import Stream
from tvhplayer.direct_recordings import DirectRecordings, NeedsChoice, open_stream

T0 = 1_800_000_000


class Workers:
    """Everything at once, or when ``held`` is let go."""

    closed = False

    def __init__(self):
        self.held = None

    def in_turn(self, work, done=None):
        self._run(work, done)

    def apart(self, work, done=None):
        if self.held is not None:
            self.held.append((work, done))
        else:
            self._run(work, done)

    def release(self):
        held, self.held = self.held, None
        for work, done in held:
            self._run(work, done)

    @staticmethod
    def _run(work, done):
        result = error = None
        try:
            result = work()
        except Exception as problem:
            error = problem
        if done is not None:
            done(result, error)


class Recorder:
    def __init__(self):
        self.running, self.size, self.stderr = False, 0, ''

    def start(self, url, path, extra_options=(), headers=None):
        self.url, self.file_path, self.headers, self.running = url, path, headers, True
        open(path, 'wb').close()

    def grow(self, size=1000):
        self.size += size
        with open(self.file_path, 'ab') as out:
            out.write(b'x' * size)

    def stop(self):
        self.running = False

    def status(self):
        return SimpleNamespace(size=self.size, running=self.running, stderr=self.stderr)


class Host:
    def __init__(self, folder):
        self.folder = folder
        self.sources, self.recorders, self.failed, self.stopped = [], [], [], []
        self.playing = 0

    def direct_sources(self):
        return self.sources

    def local_recording_dir(self):
        return str(self.folder)

    def direct_playback(self, _source_id):
        return self.playing

    def stop_for_recording(self, item, limit):
        self.playing = 0
        self.stopped.append((item.title, limit))

    def new_local_recorder(self):
        self.recorders.append(Recorder())
        return self.recorders[-1]

    def direct_recording_name(self, item, _channel, _when):
        return item.title + '.ts'

    def _running_local_paths(self):
        return ()

    def recording_ffmpeg_options(self):
        return ''

    def begin_managed_job(self, manager, recorder, channel, item):
        return SimpleNamespace(recorder=recorder, managed=manager)

    def end_managed_job(self, job):
        job.recorder.stop()

    def direct_recording_failed(self, item, message):
        self.failed.append((item.title, message))


class World:
    def __init__(self, folder):
        self.folder, self.now = folder, T0
        self.host = Host(folder / 'recordings')
        self.source = PlaylistSource('S', 'x.m3u', 'direct')
        self.host.sources = [self.source]
        self.library = Library(folder / 'library.sqlite3')
        self.channel = Channel.from_raw({'uuid': self.source.state_id + '-aa', 'name': 'One'})
        self.answer = lambda: (self.channel, Stream('https://t.invalid/secret/1', {'User-Agent': 'x'}))
        self.start()

    def start(self):
        """A new run of the app."""
        self.workers = Workers()
        self.recordings = DirectRecordings(self.host, self.library, self.workers, self.folder,
                                           open_stream=lambda *args: self.answer(), clock=lambda: self.now)
        self.recordings.load()

    def add(self, title='Film', start=0, stop=600, padding=(0, 0)):
        added = []
        self.recordings.add(self.source, self.channel, title, T0 + start, T0 + stop,
                            lambda item, error: added.append(item), padding)
        return added[0].id

    def at(self, seconds, step=None):
        """Let time pass until ``seconds`` after the start, a tick at a time when asked."""
        while step and self.now + step < T0 + seconds:
            self.now += step
            self.recordings.tick()
        self.now = T0 + seconds
        self.recordings.tick()

    def item(self, number):
        saved, = [item for item in self.library.recordings() if item.id == number]
        shown, = [item for item in self.recordings.items if item.id == number]
        assert (saved.state, saved.message, saved.file) == (shown.state, shown.message, shown.file)
        return saved


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'LEAST_SPACE', 0)
    world = World(tmp_path)
    yield world
    world.recordings.shutdown()


def test_a_planned_recording_starts_and_ends_on_time(world):
    number = world.add(start=100, stop=700)
    world.at(99)
    assert not world.host.recorders and world.item(number).state == SCHEDULED
    world.at(100)
    recorder, = world.host.recorders
    assert (recorder.url, recorder.headers) == ('https://t.invalid/secret/1', {'User-Agent': 'x'})
    assert world.item(number).state == RECORDING
    recorder.grow()
    world.at(699)
    assert recorder.running
    world.at(700)
    item = world.item(number)
    assert not recorder.running and item.state == DONE and item.file.endswith('Film.ts')
    assert not world.recordings._timer.isActive() and not world.host.failed


def test_a_dropped_stream_goes_on_in_new_files(world):
    number = world.add()
    world.host.recorders[0].grow()
    world.at(2)
    world.host.recorders[0].running = False
    world.at(4)
    assert len(world.host.recorders) == 1
    world.at(9)
    assert len(world.host.recorders) == 2 and world.host.recorders[1].file_path.endswith('Film_2.ts')
    world.host.recorders[1].grow()
    world.at(600)
    assert world.item(number).state == DONE and world.item(number).message == 'Saved in 2 files.'


def test_tries_are_spaced_out_and_a_stream_that_never_came_is_a_failure(world):
    tries = []

    def fail():
        tries.append(world.now - T0)
        raise PlaylistError('No answer.')

    world.answer = fail
    number = world.add()
    world.at(400, step=1)
    assert tries == [0, 5, 15, 35, 75, 135, 195, 255, 315, 375]
    assert world.item(number).state == SCHEDULED and world.item(number).message == 'No answer.'
    world.at(600)
    assert world.item(number).state == FAILED and world.host.failed == [('Film', 'No answer.')]


def test_a_silent_connection_is_replaced(world):
    world.add()
    world.host.recorders[0].grow()
    world.at(60, step=2)
    first, second = world.host.recorders
    assert not first.running and second.running


def test_a_full_disk_ends_it(world, monkeypatch):
    number = world.add()
    recorder = world.host.recorders[0]
    recorder.running, recorder.stderr = False, 'av_interleaved_write_frame(): No space left on device'
    world.at(2)
    world.at(60, step=2)
    assert world.item(number).state == FAILED and len(world.host.recorders) == 1
    monkeypatch.setattr(module, 'LEAST_SPACE', 1 << 62)
    number = world.add('Other', 70, 100)
    world.at(100, step=2)
    assert world.item(number).state == FAILED and 'disk space' in world.item(number).message


def test_an_uncertain_channel_is_not_recorded(world):
    def uncertain():
        raise NeedsChoice()

    world.answer = uncertain
    number = world.add()
    assert world.item(number).state == FAILED and not world.host.recorders


def test_a_provider_limit(world):
    world.source.max_streams = 1
    world.host.playing = 1
    first, second = world.add('First', 0, 100), world.add('Second', 50, 200)
    # What is planned comes before what is being watched.
    assert world.host.stopped == [('First', 1)] and len(world.host.recorders) == 1
    world.host.recorders[0].grow()
    world.at(60)
    assert len(world.host.recorders) == 1 and 'one stream' in world.item(second).message
    assert world.recordings.recording_count(world.source.state_id) == 1
    world.at(130, step=2)
    assert world.item(first).state == DONE and world.item(second).state == RECORDING
    assert world.item(second).message == ''


def test_overlaps_are_counted_at_the_worst_moment(world):
    for title, start, stop in (('A', 1000, 2000), ('B', 1500, 2500), ('C', 2200, 3000)):
        world.add(title, start, stop)

    def beside(start, stop):
        return [item.title for item in world.recordings.busiest(world.source.state_id, T0 + start, T0 + stop)]

    assert beside(1000, 3000) == ['A', 'B']
    assert beside(0, 1000) == [] and beside(2500, 2600) == ['C'] and beside(2000, 2200) == ['B']
    assert world.recordings.busiest('other', T0, T0 + 9999) == []


def test_after_a_restart(world):
    running, over, later, missed = (world.add(*args) for args in (
        ('Running', 0, 600), ('Over', 0, 100), ('Later', 500, 700), ('Missed', 50, 90)))
    for recorder in world.host.recorders:
        recorder.grow()
    world.recordings.shutdown()
    world.host.recorders.clear()
    world.now = T0 + 200
    world.start()
    # The rest of a programme is recorded, in a file of its own.
    recorder, = world.host.recorders
    assert recorder.file_path.endswith('Running_2.ts') and world.item(running).state == RECORDING
    assert world.item(over).state == DONE and 'closed' in world.item(over).message
    assert world.item(missed).state == MISSED and world.item(later).state == SCHEDULED


def test_extra_time_around_a_programme(world):
    number = world.add(start=600, stop=1200, padding=(2, 5))
    world.at(479)
    assert not world.host.recorders
    world.at(480)
    recorder, = world.host.recorders
    recorder.grow()
    world.at(1499)
    assert recorder.running
    # The programme beside it, short enough to fit in the extra time, is not the one recorded.
    uuid = world.channel.uuid
    assert world.recordings.for_programme(uuid, T0 + 1200, T0 + 1500) is None
    assert world.recordings.for_programme(uuid, T0 + 600, T0 + 1200).id == number
    assert world.recordings.busiest(world.source.state_id, T0 + 1200, T0 + 1800) == []
    world.at(1500)
    item = world.item(number)
    assert item.state == DONE and (item.start, item.stop) == (T0 + 600, T0 + 1200)


def test_extra_time_gives_way_to_the_next_programme(world):
    world.source.max_streams = 1
    first, second = world.add('First', 0, 600, (2, 5)), world.add('Second', 600, 1200, (2, 5))
    for seconds in range(0, 600, 20):
        world.host.recorders[0].grow()
        world.at(seconds)
    # Its own extra time does not cut the first one short.
    assert world.host.recorders[0].running and len(world.host.recorders) == 1
    world.at(610, step=2)
    assert world.item(first).state == DONE and world.item(second).state == RECORDING


def test_a_restart_within_the_extra_time_goes_on(world):
    number = world.add(start=0, stop=100, padding=(0, 5))
    world.host.recorders[0].grow()
    world.recordings.shutdown()
    world.now = T0 + 200
    world.start()
    assert len(world.host.recorders) == 2 and world.item(number).state == RECORDING


def test_waking_up_late(world):
    late, gone = world.add('Late', 100, 1000), world.add('Gone', 100, 300)
    world.at(500)
    assert len(world.host.recorders) == 1
    assert world.item(late).state == RECORDING and world.item(gone).state == MISSED


def test_cancelling(world):
    planned, running = world.add('Planned', 100, 200), world.add('Running')
    world.recordings.cancel(planned)
    assert [item.id for item in world.library.recordings()] == [running]
    world.host.recorders[0].grow()
    world.recordings.cancel(running)
    world.recordings.cancel(running)
    assert world.item(running).state == DONE and not world.host.recorders[0].running
    world.at(100)
    assert len(world.host.recorders) == 1


def test_an_address_that_comes_after_cancelling_is_dropped(world):
    world.workers.held = []
    number = world.add()
    assert world.recordings.recording_count(world.source.state_id) == 1
    world.recordings.cancel(number)
    world.workers.release()
    assert not world.host.recorders and not world.library.recordings()


def test_the_user_stops_it_in_tasks(world):
    number = world.add()
    world.host.recorders[0].grow()
    job = world.recordings.active[number].job
    job.recorder.stop()
    world.recordings.job_stopped(job)
    world.at(30, step=2)
    assert world.item(number).state == DONE and len(world.host.recorders) == 1


def test_a_removed_playlist_stops_its_recordings_only(world):
    other = PlaylistSource('Other', 'y.m3u', 'direct')
    world.host.sources.append(other)
    world.add('Mine')
    mine, world.source = world.source, other
    world.channel = Channel.from_raw({'uuid': other.state_id + '-bb', 'name': 'Two'})
    kept = world.add('Theirs')
    world.recordings.remove_source(mine.state_id)
    assert [recorder.running for recorder in world.host.recorders] == [False, True]
    assert [item.id for item in world.recordings.items] == [kept]


def test_the_recording_of_a_programme(world):
    number = world.add('Film', 100, 700)
    uuid = world.channel.uuid
    assert world.recordings.for_programme(uuid, T0 + 100, T0 + 700).id == number
    assert world.recordings.for_programme(uuid, T0 + 700, T0 + 900) is None
    assert world.recordings.for_programme('x', T0 + 100, T0 + 700) is None


def test_the_current_login_is_used_and_changed_channels_refused(tmp_path):
    path = tmp_path / 'tv.m3u'
    path.write_text('#EXTM3U\n#EXTINF:-1 tvg-id="one",One\nhttps://t.invalid/old\n')
    source = PlaylistSource('S', str(path), 'direct')
    library = Library(tmp_path / 'library.sqlite3')
    from tvhplayer.core.source_session import DirectSession
    loaded = DirectSession(tmp_path / 'c', source, library=library).load()
    channel, = loaded.first
    item = library.add_recording(source.state_id, channel, 'Film', 0, 1, catalog=loaded.open)
    path.write_text('#EXTM3U\n#EXTINF:-1 tvg-id="one",One\nhttps://t.invalid/new\n')
    DirectSession(tmp_path / 'c', source, refresh=True, library=library).load()
    assert open_stream(tmp_path / 'c', library, source, item.channel)[1].url == 'https://t.invalid/new'
    path.write_text('#EXTM3U\n#EXTINF:-1 tvg-id="two",Two\nhttps://t.invalid/two\n')
    DirectSession(tmp_path / 'c', source, refresh=True, library=library).load()
    with pytest.raises(NeedsChoice):
        open_stream(tmp_path / 'c', library, source, item.channel)


def test_the_login_stays_out_of_logs_and_messages(caplog, monkeypatch, tmp_path):
    url = 'http://127.0.0.1:1/live/user/hunter2/1.ts'
    command = build_ffmpeg_command(url, 'x.ts', headers={'Cookie': 'hunter2', 'User-Agent': 'TV'})
    assert command[command.index('-headers') + 1] == 'Cookie: hunter2\r\nUser-Agent: TV\r\n'
    assert command.index('-reconnect') < command.index('-i')
    assert '-reconnect' not in build_ffmpeg_command('http://server/stream', 'x.ts')
    # Python in place of ffmpeg: Windows starts no script by its name.
    script = ("import sys\nfor a in sys.argv[1:]:\n"
              "    if a.startswith('http'): print('Error opening input', a, file=sys.stderr)")
    popen = subprocess.Popen
    monkeypatch.setattr('tvhplayer.core.recorder.subprocess.Popen',
                        lambda command, **options: popen([sys.executable, '-c', script, *command[1:]], **options))
    recorder = LocalRecorder('ffmpeg')
    with caplog.at_level('INFO'):
        recorder.start(url, tmp_path / 'x.ts', headers={'Cookie': 'hunter2'})
    recorder.process.wait(20)
    status = recorder.status()
    assert HIDDEN_ADDRESS in status.stderr
    assert 'hunter2' not in status.stderr + caplog.text


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='needs ffmpeg')
def test_ffmpeg_records_a_real_stream_that_drops(world, tmp_path):
    clip = tmp_path / 'clip.ts'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=128x96:rate=10', '-t', '4',
                    '-c:v', 'mpeg2video', str(clip)], check=True, timeout=30)
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            asked.append(self.headers.get('User-Agent'))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(clip.read_bytes())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    world.answer = lambda: (world.channel, Stream(f'http://127.0.0.1:{server.server_port}/live', {'User-Agent': 'Box'}))
    world.host.new_local_recorder = lambda: world.host.recorders.append(LocalRecorder()) or world.host.recorders[-1]
    try:
        number = world.add()
        until = time.monotonic() + 20
        while clip.stat().st_size > 2 * sum(
                path.stat().st_size for path in world.host.folder.glob('*.ts')) and time.monotonic() < until:
            time.sleep(0.05)
        world.recordings.cancel(number)
    finally:
        server.shutdown()
        server.server_close()
    item = world.item(number)
    assert item.state == DONE and set(asked) == {'Box'}
    probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', item.file],
                           capture_output=True, text=True, timeout=30)
    assert probe.stdout.split()[0].strip(',') == 'mpeg2video'
