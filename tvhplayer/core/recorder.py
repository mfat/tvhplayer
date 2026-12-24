"""Local ffmpeg recording. No Qt imports."""

from __future__ import annotations

import base64
import logging
import os
import shlex
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import parse_qs, urlparse

from .processes import no_window_flags
from .proxy import child_env

log = logging.getLogger(__name__)

STALL_LIMIT = 5
# Stopping an MP4 rewrites the whole file, which takes minutes for a long
# recording. ffmpeg is only ended by force once the file stops changing this long.
FINISH_IDLE_SECONDS = 10
# Keep the tail. A live stream can warn for hours; the pipe only has to stay drained.
_STDERR_LIMIT = 64 * 1024
HIDDEN_ADDRESS = '(stream address)'


# File extension -> (label, description, ffmpeg output options). The extension picks the format.
RECORDING_FORMATS = {
    'ts': (
        'MPEG-TS (.ts)',
        'The stream exactly as the server sends it. Plays everywhere, even if the recording is cut off.',
        ['-c', 'copy', '-f', 'mpegts'],
    ),
    'mp4': (
        'MP4 (.mp4)',
        'Video copied, audio converted to AAC. Plays on phones and TVs; a recording cut off by a crash cannot be played.',
        ['-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', '-f', 'mp4'],
    ),
    'mkv': (
        'Matroska (.mkv)',
        'The stream as the server sends it, in a file that is quick to seek in.',
        ['-c', 'copy', '-f', 'matroska'],
    ),
}
DEFAULT_FORMAT = 'ts'


def recording_format(file_path):
    ext = os.path.splitext(str(file_path))[1].lower().lstrip('.')
    return ext if ext in RECORDING_FORMATS else DEFAULT_FORMAT


def parse_ffmpeg_options(text):
    """Split the user's extra ffmpeg output options; raises ValueError when they do not parse."""
    return shlex.split(text or '')


@dataclass
class RecorderStatus:
    file_path: str
    exists: bool
    size: int
    elapsed: float
    running: bool
    stalled: bool
    return_code: Optional[int]
    stderr: str = ''


def track_options(subtitles=False) -> List[str]:
    """ffmpeg options that keep the picture and every sound track, not just one.

    "u" takes only tracks with something in them: one that is announced but
    silent, as some broadcasters send, ends ffmpeg. It cannot be marked optional,
    so ``0:a:u`` would fail without sound; all usable tracks are taken instead,
    and those not wanted dropped again.
    """
    options = ['-map', '0:u', '-map', '-0:v', '-map', '-0:d', '-map', '-0:t']
    if not subtitles:
        options += ['-map', '-0:s']
    return options + ['-map', '0:V:0?']


def build_ffmpeg_command(stream_url, file_path, username='', password='', extra_options=(), headers=None):
    """Return the ffmpeg argv used for a local recording.

    ``extra_options`` come after the format's own output options, so they win.
    ``headers`` are given, perhaps empty, for a provider's stream: such a
    stream drops now and then, and ffmpeg opens it again.
    """
    cmd = [
        'ffmpeg',
        '-hide_banner',
        '-loglevel', 'warning',
        '-nostats',
        '-y',
    ]
    parsed = urlparse(stream_url)
    if (username or password) and not parsed.username and 'ticket' not in parse_qs(parsed.query):
        token = base64.b64encode(f'{username}:{password}'.encode('utf-8')).decode('ascii')
        cmd.extend(['-headers', f'Authorization: Basic {token}\r\n'])
    if headers is not None and parsed.scheme in ('http', 'https'):
        cmd.extend(['-reconnect', '1', '-reconnect_streamed', '1',
                    '-reconnect_on_network_error', '1', '-reconnect_delay_max', '5'])
        if headers:
            cmd.extend(['-headers', ''.join(f'{name}: {value}\r\n' for name, value in headers.items())])
    cmd.extend([
        '-i', stream_url,
        '-analyzeduration', '10M',
        '-probesize', '10M',
    ])
    if '-map' not in extra_options:
        # On its own ffmpeg keeps one sound track; a recording keeps every language.
        # Only MPEG-TS holds every kind of broadcast subtitles, and MP4 none.
        extension = recording_format(file_path)
        cmd.extend(track_options(subtitles=extension == 'ts'))
        if extension == 'mkv':
            cmd.extend(['-map', '0:s:0?'])
    cmd.extend(RECORDING_FORMATS[recording_format(file_path)][2])
    cmd.extend(extra_options)
    cmd.append(str(file_path))
    return cmd


def free_path(path, taken=()) -> str:
    """``path``, or ``name_2.ext``, ``name_3.ext``... when it exists or is in ``taken``.

    ffmpeg runs with ``-y``, so a new recording must never reuse a file name.
    """
    stem, ext = os.path.splitext(str(path))
    candidate, number = str(path), 1
    while os.path.lexists(candidate) or candidate in taken:
        number += 1
        candidate = f'{stem}_{number}{ext}'
    return candidate


def _file_stamp(path):
    """Size and time of the last write, or None without a file."""
    try:
        info = os.stat(path)
    except (OSError, TypeError):
        return None
    return info.st_size, info.st_mtime_ns


def redact_command(cmd: List[str]) -> str:
    """Hide Basic-auth tokens and user:pass in URLs for logs."""
    redacted = []
    skip_next = False
    for index, part in enumerate(cmd):
        if skip_next:
            skip_next = False
            redacted.append('Authorization: Basic ***' if part.startswith('Authorization:') else '***')
            continue
        if part == '-headers':
            redacted.append(part)
            skip_next = True
            continue
        if '://' in part and '@' in part:
            parsed = urlparse(part)
            host = parsed.hostname or ''
            port = f':{parsed.port}' if parsed.port else ''
            redacted.append(parsed._replace(netloc=f'***:***@{host}{port}').geturl())
            continue
        redacted.append(part)
    return ' '.join(redacted)


class LocalRecorder:
    # ``stop`` may take minutes, so the window runs it on a thread.
    stops_in_background = True
    # Windows has no SIGTERM: terminate() kills ffmpeg before it writes the end
    # of the file, which an MP4 needs. There ffmpeg is asked to quit with 'q'.
    stops_with_q = sys.platform == 'win32'

    def __init__(self, ffmpeg_executable='ffmpeg'):
        self.ffmpeg_executable = ffmpeg_executable
        self.process = None
        self.file_path = None
        self.started_at = None
        self.last_size = None
        self.stall_count = 0
        self._stderr = bytearray()
        self._stderr_lock = threading.Lock()
        self._stderr_thread = None
        self._private = ''

    @property
    def is_running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, stream_url, file_path, username='', password='', extra_options=(), headers=None):
        self.stop()
        cmd = build_ffmpeg_command(stream_url, file_path, username, password, extra_options, headers)
        if cmd[0] != self.ffmpeg_executable:
            cmd[0] = self.ffmpeg_executable
        # A provider's address often has the login in its path. It is not for logs or messages.
        self._private = stream_url if headers is not None else ''
        shown = [HIDDEN_ADDRESS if self._private and part == stream_url else part for part in cmd]
        log.info('Starting local recording: %s', redact_command(shown))
        # stdout is unused. stderr has to be drained: the kernel pipe is 64 KB,
        # and a full pipe blocks ffmpeg so SIGTERM never reaches the trailer.
        self.process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if self.stops_with_q else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=child_env(stream_url),
            creationflags=no_window_flags(),
        )
        self.file_path = str(file_path)
        self.started_at = time.time()
        self.last_size = None
        self.stall_count = 0
        with self._stderr_lock:
            self._stderr = bytearray()
        self._stderr_thread = threading.Thread(
            target=self._read_stderr,
            args=(self.process.stderr,),
            daemon=True,
        )
        self._stderr_thread.start()
        return cmd

    def _read_stderr(self, pipe):
        try:
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    break
                with self._stderr_lock:
                    self._stderr.extend(chunk)
                    extra = len(self._stderr) - _STDERR_LIMIT
                    if extra > 0:
                        del self._stderr[:extra]
        except Exception:
            log.debug('stderr reader stopped', exc_info=True)
        finally:
            try:
                pipe.close()
            except Exception:
                pass

    def _stderr_text(self) -> str:
        with self._stderr_lock:
            data = bytes(self._stderr)
        text = data.decode('utf-8', 'replace')
        return text.replace(self._private, HIDDEN_ADDRESS) if self._private else text

    def _wait_until_written(self, process, timeout):
        """Wait for ffmpeg to end. False once it neither ended nor wrote for ``timeout`` seconds."""
        path = self.file_path
        before = _file_stamp(path)
        while True:
            try:
                process.wait(timeout=timeout)
                return True
            except subprocess.TimeoutExpired:
                now = _file_stamp(path)
                if now is None or now == before:
                    return False
                before = now

    def stop(self, timeout=FINISH_IDLE_SECONDS):
        process = self.process
        thread = self._stderr_thread
        self.process = None
        self._stderr_thread = None
        if process is None:
            return
        if process.poll() is None and self.stops_with_q and process.stdin is not None:
            try:
                process.stdin.write(b'q')
                process.stdin.flush()
                process.stdin.close()
                self._wait_until_written(process, timeout)
            except (OSError, ValueError):
                pass
        if process.poll() is None:
            process.terminate()
            if not self._wait_until_written(process, timeout):
                process.kill()
                process.wait(timeout=timeout)
        if thread is not None:
            thread.join(timeout=1)
        self.last_size = None
        self.stall_count = 0

    def status(self) -> RecorderStatus:
        # Another thread may stop it meanwhile.
        process, thread = self.process, self._stderr_thread
        path = self.file_path or ''
        exists = bool(path) and os.path.exists(path)
        try:
            size = os.path.getsize(path) if exists else 0
        except OSError:
            exists, size = False, 0
        elapsed = time.time() - self.started_at if self.started_at else 0.0
        return_code = process.poll() if process is not None else None
        running = return_code is None and process is not None
        stalled = False
        if running and exists:
            if self.last_size is not None and size == self.last_size:
                self.stall_count += 1
                stalled = self.stall_count > STALL_LIMIT
            else:
                self.stall_count = 0
            self.last_size = size
        stderr = ''
        if return_code is not None:
            if thread is not None:
                thread.join(timeout=1)
            stderr = self._stderr_text()
        return RecorderStatus(
            file_path=path,
            exists=exists,
            size=size,
            elapsed=elapsed,
            running=running,
            stalled=stalled,
            return_code=return_code,
            stderr=stderr,
        )
