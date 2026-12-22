import io
import os
import subprocess
import threading
import time

from tvhplayer.core.recorder import (
    LocalRecorder,
    build_ffmpeg_command,
    free_path,
    parse_ffmpeg_options,
    redact_command,
)


def test_ts_command_copies_streams():
    cmd = build_ffmpeg_command('http://127.0.0.1:9981/stream/channel/abc', '/tmp/a.ts')
    assert cmd[0] == 'ffmpeg'
    assert '-i' in cmd
    assert cmd[cmd.index('-i') + 1].endswith('/stream/channel/abc')
    assert '-f' in cmd and 'mpegts' in cmd
    assert cmd[-1] == '/tmp/a.ts'
    assert '-headers' not in cmd


def test_mp4_command_transcodes_audio():
    cmd = build_ffmpeg_command('http://host/stream', '/tmp/show.mp4')
    assert 'aac' in cmd
    assert 'mp4' in cmd


def test_mkv_command_copies_streams():
    cmd = build_ffmpeg_command('http://host/stream', '/tmp/show.mkv')
    assert cmd[-5:] == ['-c', 'copy', '-f', 'matroska', '/tmp/show.mkv']


def test_extra_options_come_last_so_they_win():
    extra = parse_ffmpeg_options('-c:a aac -b:a 128k -metadata "title=Evening news"')
    cmd = build_ffmpeg_command('http://host/stream', '/tmp/a.ts', extra_options=extra)
    assert cmd[-7:] == ['-c:a', 'aac', '-b:a', '128k', '-metadata', 'title=Evening news', '/tmp/a.ts']
    assert cmd.index('-c:a') > cmd.index('mpegts')


def test_auth_header_only_when_url_has_no_userinfo():
    with_header = build_ffmpeg_command(
        'http://127.0.0.1:9981/stream/channel/x', '/tmp/a.ts', 'user', 'secret'
    )
    assert '-headers' in with_header
    already_embedded = build_ffmpeg_command(
        'http://user:secret@127.0.0.1:9981/stream/channel/x', '/tmp/a.ts', 'user', 'secret'
    )
    assert '-headers' not in already_embedded
    ticket = build_ffmpeg_command(
        'http://127.0.0.1:9981/stream/channelid/4?ticket=tk', '/tmp/a.ts', 'user', 'secret'
    )
    assert '-headers' not in ticket


def test_redact_hides_basic_auth():
    cmd = build_ffmpeg_command(
        'http://user:secret@127.0.0.1:9981/stream/channel/x', '/tmp/a.ts'
    )
    text = redact_command(cmd)
    assert 'secret' not in text
    assert 'user:secret@' not in text


class _FakeProcess:
    def __init__(self, stderr):
        self.stderr = stderr
        self.returncode = None
        self.terminated = False
        self.killed = False
        self.quits_on_q = True
        self.stdin = self

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 255

    def kill(self):
        self.killed = True
        self.returncode = -9

    # stdin, for the Windows stop: ffmpeg quits on 'q'.
    def write(self, data):
        self.typed = getattr(self, 'typed', b'') + data
        if b'q' in data and self.quits_on_q:
            self.returncode = 0

    def flush(self):
        pass

    def close(self):
        pass

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired('ffmpeg', timeout)
        return self.returncode

    def communicate(self, timeout=None):
        raise AssertionError('communicate would deadlock on an unread pipe')


def test_start_drains_stderr_past_the_kernel_pipe(monkeypatch, tmp_path):
    read_fd, write_fd = os.pipe()
    process = _FakeProcess(os.fdopen(read_fd, 'rb', buffering=0))
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen['kwargs'] = kwargs
        return process

    monkeypatch.setattr('tvhplayer.core.recorder.subprocess.Popen', fake_popen)
    recorder = LocalRecorder()
    # The signal path; Windows asks ffmpeg to quit with 'q' (tested below).
    recorder.stops_with_q = False
    payload = b'START' + (b'x' * (256 * 1024)) + b'END'
    errors = []

    def writer():
        view = payload
        try:
            while view:
                written = os.write(write_fd, view)
                view = view[written:]
        except Exception as exc:
            errors.append(exc)
        finally:
            os.close(write_fd)

    thread = threading.Thread(target=writer, daemon=True)
    try:
        recorder.start('http://127.0.0.1:9981/stream/channel/abc', tmp_path / 'a.ts')
        thread.start()
        thread.join(2)
        assert not thread.is_alive()
        assert errors == []
        deadline = time.time() + 2
        text = ''
        while time.time() < deadline:
            text = recorder._stderr_text()
            if text.endswith('END'):
                break
            time.sleep(0.01)
        assert text.endswith('END')
        assert 'START' not in text
        assert len(text.encode()) <= 64 * 1024
        assert seen['kwargs']['stdin'] is subprocess.DEVNULL
        assert seen['kwargs']['stdout'] is subprocess.DEVNULL
        assert seen['kwargs']['stderr'] is subprocess.PIPE
        assert 'bufsize' not in seen['kwargs']
        process.returncode = 255
        status = recorder.status()
        assert status.return_code == 255
        assert status.stderr.endswith('END')
    finally:
        recorder.stop()
        if thread.ident is not None:
            thread.join(1)


def test_stop_sends_sigterm_without_reading_the_pipe_itself(monkeypatch, tmp_path):
    read_fd, write_fd = os.pipe()
    process = _FakeProcess(os.fdopen(read_fd, 'rb', buffering=0))
    monkeypatch.setattr(
        'tvhplayer.core.recorder.subprocess.Popen',
        lambda cmd, **kwargs: process,
    )
    recorder = LocalRecorder()
    # The signal path; Windows asks ffmpeg to quit with 'q' (tested below).
    recorder.stops_with_q = False
    try:
        recorder.start('http://127.0.0.1:9981/stream/channel/abc', tmp_path / 'a.ts')
        os.write(write_fd, b'warning\n')
        os.close(write_fd)
        write_fd = -1
        recorder.stop()
        assert process.terminated is True
        assert process.killed is False
        assert recorder._stderr_text() == 'warning\n'
    finally:
        if write_fd >= 0:
            os.close(write_fd)
        recorder.stop()


def test_free_path_never_reuses_a_recording_name(tmp_path):
    path = str(tmp_path / 'recording_News_20260101_120000.ts')
    assert free_path(path) == path
    (tmp_path / 'recording_News_20260101_120000.ts').write_bytes(b'x')
    second = str(tmp_path / 'recording_News_20260101_120000_2.ts')
    assert free_path(path) == second
    assert free_path(path, {second}) == str(tmp_path / 'recording_News_20260101_120000_3.ts')


def test_windows_stop_lets_ffmpeg_finish_the_file(monkeypatch, tmp_path):
    # Windows has no SIGTERM: terminate() kills ffmpeg before it writes an MP4's index.
    process = _FakeProcess(io.BytesIO())
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen.update(kwargs)
        return process

    monkeypatch.setattr('tvhplayer.core.recorder.subprocess.Popen', fake_popen)
    recorder = LocalRecorder()
    recorder.stops_with_q = True
    recorder.start('http://127.0.0.1:9981/stream/channel/abc', tmp_path / 'a.mp4')
    assert seen['stdin'] == subprocess.PIPE
    recorder.stop()
    assert process.typed == b'q'
    assert process.terminated is False and process.killed is False


def test_windows_stop_kills_an_ffmpeg_that_does_not_quit(monkeypatch, tmp_path):
    process = _FakeProcess(io.BytesIO())
    process.quits_on_q = False
    monkeypatch.setattr('tvhplayer.core.recorder.subprocess.Popen', lambda cmd, **kwargs: process)
    recorder = LocalRecorder()
    recorder.stops_with_q = True
    recorder.start('http://127.0.0.1:9981/stream/channel/abc', tmp_path / 'a.mp4')
    recorder.stop(timeout=0)
    assert process.typed == b'q'
    assert process.terminated is True


def test_a_recording_keeps_every_language():
    def maps(path, extra=()):
        cmd = build_ffmpeg_command('http://host/stream', path, extra_options=extra)
        return [cmd[at + 1] for at, arg in enumerate(cmd) if arg == '-map']

    assert maps('/tmp/a.ts') == ['0:u', '-0:v', '-0:d', '-0:t', '0:V:0?']
    assert maps('/tmp/a.mkv') == ['0:u', '-0:v', '-0:d', '-0:t', '-0:s', '0:V:0?', '0:s:0?']
    assert maps('/tmp/a.mp4') == ['0:u', '-0:v', '-0:d', '-0:t', '-0:s', '0:V:0?']
    # The user's own choice of tracks is the only one.
    assert maps('/tmp/a.ts', ['-map', '0']) == ['0']


class _SlowFinish(_FakeProcess):
    """ffmpeg rewriting a long MP4: it ends only after ``writes`` more waits."""

    def __init__(self, path, writes):
        super().__init__(io.BytesIO(b''))
        self.path, self.writes = path, writes

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        if self.killed:
            return self.returncode
        if self.writes == 0:
            self.returncode = 255
            return 255
        if self.writes > 0:
            self.writes -= 1
            with open(self.path, 'ab') as handle:
                handle.write(b'more')
        raise subprocess.TimeoutExpired('ffmpeg', timeout)


def _stop_slow(monkeypatch, tmp_path, writes, with_q=False):
    path = tmp_path / 'a.mp4'
    path.write_bytes(b'start')
    process = _SlowFinish(path, writes)
    process.quits_on_q = False
    monkeypatch.setattr('tvhplayer.core.recorder.subprocess.Popen', lambda cmd, **kwargs: process)
    recorder = LocalRecorder()
    recorder.stops_with_q = with_q
    recorder.start('http://host/stream', path)
    recorder.stop()
    return process


def test_stop_waits_while_ffmpeg_still_writes_the_file(monkeypatch, tmp_path):
    # Killed after 5 seconds, a long MP4 recording could not be played at all.
    process = _stop_slow(monkeypatch, tmp_path, writes=4)
    assert process.terminated and not process.killed


def test_windows_stop_waits_while_ffmpeg_still_writes_the_file(monkeypatch, tmp_path):
    process = _stop_slow(monkeypatch, tmp_path, writes=4, with_q=True)
    assert process.typed == b'q' and not process.terminated and not process.killed


def test_stop_ends_ffmpeg_that_no_longer_writes(monkeypatch, tmp_path):
    process = _stop_slow(monkeypatch, tmp_path, writes=-1)
    assert process.terminated and process.killed
