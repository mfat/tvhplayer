import json
import subprocess
import threading
import time

import pytest

from tvhplayer.core import cast_convert
from tvhplayer.core.cast_convert import StreamInfo, convert, convert_command, look

needs_ffmpeg = pytest.mark.skipif(not cast_convert.can_convert(), reason='needs ffmpeg')
X264 = ['-c:v', 'libx264', '-preset', 'ultrafast', '-g', '25']
STREAMS = {
    'progressive': [*X264, '-c:a', 'mp2'],
    'interlaced': [*X264, '-flags', '+ildct+ilme', '-x264-params', 'interlaced=1:tff=1', '-c:a', 'mp2'],
    'mpeg2': ['-c:v', 'mpeg2video', '-c:a', 'ac3'],
    'radio': ['-vn', '-c:a', 'mp2'],
}


def make(kind):
    return subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25', '-f', 'lavfi', '-i', 'sine', '-t', '4',
        *STREAMS[kind], '-f', 'mpegts', 'pipe:1'], capture_output=True, check=True, timeout=60).stdout


def pieces(data, size=8192):
    return [data[at:at + size] for at in range(0, len(data), size)]


@needs_ffmpeg
@pytest.mark.parametrize('kind, info', [
    ('progressive', StreamInfo('h264', False, 240, 0)), ('interlaced', StreamInfo('h264', True, 240, 0)),
    ('mpeg2', StreamInfo('mpeg2video', False, 240, 0)), ('radio', StreamInfo('', None, 0, 0)),
])
def test_every_kind_of_channel_becomes_mp4(tmp_path, kind, info):
    data = make(kind)
    assert look(data) == info
    out = bytearray()
    convert(pieces(data), out.extend, lambda: False)
    path = tmp_path / 'out.mp4'
    path.write_bytes(out)
    streams = json.loads(subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name:format=duration', '-of', 'json', str(path)],
        capture_output=True, timeout=60).stdout)
    assert [stream['codec_name'] for stream in streams['streams']] == (['aac'] if kind == 'radio' else ['h264', 'aac'])
    assert float(streams['format']['duration']) > 3


def test_the_picture_is_copied_only_when_a_receiver_can_show_it():
    def video(info):
        command = convert_command(info)
        return command[command.index('-c:v') + 1]

    assert video(StreamInfo('h264', False, 1080, 0)) == 'copy'
    # Not known: passed on as it was, a TV refused it.
    assert video(StreamInfo('h264', None, 576, 0)) == video(StreamInfo('h264', True, 576, 0)) == 'libx264'
    assert video(StreamInfo('mpeg2video', False, 576, 0)) == 'libx264'
    assert video(StreamInfo('hevc', False, 2160, 0)) == 'copy' and 'hvc1' in convert_command(StreamInfo('hevc', False, 2160, 0))
    assert '-c:v' not in convert_command(StreamInfo('', None, 0, 0))
    assert '-c:a' not in convert_command(StreamInfo('h264', False, 576, None))
    assert '0:a:2' in convert_command(StreamInfo('h264', False, 576, 2))


def test_a_stream_without_anything_to_play_is_an_error(monkeypatch):
    monkeypatch.setattr(cast_convert, 'look', lambda _data: StreamInfo())
    with pytest.raises(ValueError):
        convert([b'junk'], lambda _data: pytest.fail('wrote'), lambda: False)
    with pytest.raises(ValueError):
        convert([], lambda _data: pytest.fail('wrote'), lambda: False)


@needs_ffmpeg
def test_closing_ends_ffmpeg_and_a_silent_source():
    data, processes, closed, waiting = make('progressive'), [], threading.Event(), threading.Event()

    def source():
        for piece in pieces(data):
            time.sleep(0.01)
            yield piece
        # The server sends nothing more.
        waiting.wait(20)

    worker = threading.Thread(target=convert, args=(source(), lambda _data: None, closed.is_set, processes.append))
    worker.start()
    end = time.monotonic() + 15
    while not processes and time.monotonic() < end:
        time.sleep(0.01)
    closed.set()
    processes[0].kill()
    worker.join(5)
    waiting.set()
    assert not worker.is_alive() and processes[0].poll() is not None
