"""A TV stream made playable on Cast receivers with ffmpeg. No Qt imports.

Receivers refuse a plain MPEG transport stream, which is what broadcasts and
Tvheadend's pass-through are; tried on a Sony BRAVIA, WebM, fragmented MP4 and
HLS play. The picture is copied when a receiver can show it as it is.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import List, Optional

from .processes import no_window_flags

CONVERTED_TYPE = 'video/mp4'
# Before the conversion is chosen, the start of the stream is looked at this often until
# the details of its picture and sound are known, for this long or this much at most.
LOOK_EVERY_SECONDS = 0.7
LOOK_SECONDS = 5.0
LOOK_BYTES = 8_000_000
_CHUNK = 64 * 1024


@dataclass(frozen=True)
class StreamInfo:
    video: str = ''
    # None while no picture could be decoded yet.
    interlaced: Optional[bool] = None
    height: int = 0
    # Which sound track to send, counted among sound tracks; None without a usable one.
    audio: Optional[int] = None

    @property
    def complete(self) -> bool:
        return bool(self.video) and self.interlaced is not None and self.audio is not None


def can_convert() -> bool:
    return bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def look(data: bytes, ffprobe='ffprobe') -> StreamInfo:
    """What a piece of a stream holds; an empty StreamInfo when ffprobe cannot tell."""
    try:
        result = subprocess.run(
            # The pictures themselves say whether they are interlaced: the stream's own
            # field_order was wrong for a channel, which a TV then refused.
            [ffprobe, '-v', 'error', '-show_entries',
             'stream=codec_type,codec_name,height,channels:frame=media_type,interlaced_frame,top_field_first',
             '-show_frames', '-of', 'json', '-i', 'pipe:0'],
            input=data, capture_output=True, timeout=15, creationflags=no_window_flags(),
        )
        found = json.loads(result.stdout or b'{}')
        streams = found.get('streams') or []
        pictures = [bool(frame.get('interlaced_frame')) for frame in found.get('frames') or []
                    if frame.get('media_type') == 'video']
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return StreamInfo()
    video = next((item for item in streams if item.get('codec_type') == 'video' and item.get('height')), {})
    sounds = [item for item in streams if item.get('codec_type') == 'audio']
    # A track may be announced without any sound in it.
    audio = next((at for at, item in enumerate(sounds) if item.get('channels')), None)
    return StreamInfo(str(video.get('codec_name') or ''), any(pictures) if pictures else None,
                      int(video.get('height') or 0), audio)


def convert_command(info: StreamInfo, ffmpeg='ffmpeg') -> List[str]:
    """ffmpeg reading the stream on stdin and writing MP4 in small pieces to stdout."""
    command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-fflags', '+genpts',
               # The stream has been looked at already; waiting for more of it delays the picture.
               '-analyzeduration', '500000', '-probesize', '500000', '-i', 'pipe:0', '-sn', '-dn']
    if info.video:
        command += ['-map', '0:V:0']
        if info.video == 'h264' and info.interlaced is False:
            command += ['-c:v', 'copy']
        elif info.video == 'hevc':
            # Too heavy to re-encode in 4K; receivers that cannot play it fall back to the server's profiles.
            command += ['-c:v', 'copy', '-tag:v', 'hvc1']
        else:
            command += ['-vf', 'yadif=deint=interlaced' + (',scale=-2:1080' if info.height > 1088 else ''),
                        '-c:v', 'libx264', '-preset', 'veryfast', '-tune', 'zerolatency', '-crf', '21',
                        '-pix_fmt', 'yuv420p', '-g', '50']
    if info.audio is not None:
        command += ['-map', f'0:a:{info.audio}', '-c:a', 'aac', '-ac', '2', '-b:a', '160k']
    return command + ['-f', 'mp4', '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
                      '-frag_duration', '500000', 'pipe:1']


def convert(chunks, write, closed, started=lambda _process: None) -> None:
    """Convert the ``chunks`` of a stream and ``write`` the result until either ends or ``closed()``.

    ``started`` gets the ffmpeg process, for whoever has to end it early.
    """
    chunks = iter(chunks)
    head = bytearray()
    info = StreamInfo()
    end = again = None
    for chunk in chunks:
        head += chunk
        if closed():
            return
        now = time.monotonic()
        if end is None:
            # From the first data on: tuning can take a while.
            end, again = now + LOOK_SECONDS, now + LOOK_EVERY_SECONDS
        if len(head) >= LOOK_BYTES or now >= end:
            break
        if now >= again:
            info = look(bytes(head))
            if info.complete:
                break
            again = time.monotonic() + LOOK_EVERY_SECONDS
    if not info.complete:
        info = look(bytes(head))
    if not info.video and info.audio is None:
        raise ValueError('No picture or sound found in the stream')
    process = subprocess.Popen(
        convert_command(info), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=no_window_flags(),
    )
    started(process)

    def feed():
        try:
            process.stdin.write(head)
            for chunk in chunks:
                if closed():
                    break
                process.stdin.write(chunk)
        except Exception:
            # The source or ffmpeg ended; the reader below sees the end of the output.
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    feeder = threading.Thread(target=feed, name='cast-feed', daemon=True)
    feeder.start()
    try:
        while not closed():
            data = process.stdout.read1(_CHUNK)
            if not data:
                break
            write(data)
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
