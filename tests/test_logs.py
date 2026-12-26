import logging
import os
import sys

import pytest

from tvhplayer.core import logs


def test_log_folder_follows_xdg_state_home(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    assert logs.log_dir() == tmp_path / 'state' / 'tvhplayer'
    monkeypatch.delenv('XDG_STATE_HOME')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    assert logs.log_dir() == tmp_path / '.local' / 'state' / 'tvhplayer'


def test_sanitize_hides_secrets():
    text = (
        '"password": "hunter2", url http://tvhplayer:s3cret@127.0.0.1:9981/stream?ticket=stream-secret '
        'Authorization: Basic dXNlcjpwYXNz password=abc'
    )
    clean = logs.sanitize(text)
    for secret in ('hunter2', 's3cret', 'dXNlcjpwYXNz', 'abc', 'stream-secret'):
        assert secret not in clean
    assert 'http://tvhplayer:***@127.0.0.1:9981/stream' in clean


@pytest.mark.parametrize('text', [
    'Debug: mpv error ffmpeg: http://tv.example:8080/series/alice/s3cretpw/991.mkv failed',
    'Opening http://tv.example/movie/alice/s3cretpw/17.mp4',
    'Opening https://tv.example/live/alice/s3cretpw/12.ts?token=abc',
    'Opening http://tv.example/panel/live/alice/s3cretpw/12.m3u8',
    'Opening http://tv.example/timeshift/alice/s3cretpw/60/2026-01-01:10-00/12.ts',
    'Opening http://tv.example:8080/alice/s3cretpw/12',
    'Opening http://tv.example:8080/alice/s3cretpw/12.ts, then waiting',
    'GET http://tv.example/get.php?username=alice&password=s3cretpw&type=m3u_plus',
    'GET http://tv.example/player_api.php?username=alice&password=s3cretpw&action=get_series',
])
def test_sanitize_hides_a_login_inside_an_address(text):
    clean = logs.sanitize(text)
    assert 'alice' not in clean and 's3cretpw' not in clean
    assert 'tv.example' in clean


@pytest.mark.parametrize('text', [
    'Opening https://files.example/a/b/film.mkv?sig=s3cretpw&expires=1700000000',
    'Opening https://files.example/film.mkv?expires=1&Signature=s3cretpw&Key-Pair-Id=s3cretpw',
    'Opening https://files.example/film.m3u8?hdnts=exp=1~acl=/*~hmac=s3cretpw',
    'Opening https://files.example/film.mkv?wmsAuthSign=s3cretpw',
    'Opening https://files.example/film.mkv?x=1&md5=s3cretpw&st=s3cretpw',
    'Opening https://files.example/film.mkv?X-Amz-Signature=s3cretpw&X-Amz-Credential=s3cretpw',
])
def test_sanitize_hides_what_signs_an_address(text):
    clean = logs.sanitize(text)
    assert 's3cretpw' not in clean and 'files.example' in clean and 'film.m' in clean


@pytest.mark.parametrize('text', [
    'Playing http://127.0.0.1:9981/stream/channelnumber/12',
    'Playing http://127.0.0.1:9981/stream/channel/0a1b2c',
    'Playing http://192.168.1.5:5004/auto/v12',
    'See https://github.com/mfat/tvhplayer/issues/119',
    'Loading http://tv.example/hls/news/index.m3u8',
])
def test_sanitize_leaves_an_address_without_a_login_readable(text):
    assert logs.sanitize(text) == text


@pytest.fixture
def restore_logging():
    stdout, stderr = sys.stdout, sys.stderr
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    yield
    sys.stdout, sys.stderr = stdout, stderr
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)
    for name in (logs.SERVER_LOGGER, logs.OUTPUT_LOGGER):
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_configure_writes_app_and_server_logs(tmp_path, restore_logging):
    folder = logs.configure_logging(tmp_path / 'logs', capture_output=False)
    logging.getLogger('tvhplayer.test').warning('something odd')
    logging.getLogger(logs.SERVER_LOGGER).info('Starting HTTP server')
    for handler in logging.getLogger().handlers + logging.getLogger(logs.SERVER_LOGGER).handlers:
        handler.flush()
    app_log = (folder / logs.APP_LOG).read_text(encoding='utf-8')
    server_log = (folder / logs.SERVER_LOG).read_text(encoding='utf-8')
    assert 'something odd' in app_log
    assert 'Starting HTTP server' in server_log
    assert 'Starting HTTP server' not in app_log


@pytest.mark.skipif(os.name != 'posix', reason='POSIX fd and child-process capture; Windows uses Python stream wrappers')
def test_everything_the_process_writes_is_logged_and_hidden(tmp_path):
    """print(), a C library writing to fd 2 (like libmpv), and a child program."""
    import subprocess
    from pathlib import Path

    script = (
        'import logging, os, subprocess, sys\n'
        'from tvhplayer.core import logs\n'
        f'logs.configure_logging({str(tmp_path / "logs")!r})\n'
        'print("Debug: Stream URL: http://tvhplayer:s3cret@127.0.0.1:9981/stream/channel/x")\n'
        'os.write(2, b"[0000] access stream error: HTTP 401 error\\n")\n'
        'subprocess.run(["sh", "-c", "echo child says hello >&2"])\n'
        'logging.getLogger("tvhplayer.test").warning("a warning")\n'
    )
    done = subprocess.run(
        [sys.executable, '-c', script],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    terminal = done.stdout + done.stderr
    assert 's3cret' not in terminal
    assert 'http://tvhplayer:***@127.0.0.1:9981' in done.stdout
    assert 'HTTP 401 error' in done.stderr
    assert 'child says hello' in done.stderr
    assert terminal.count('a warning') == 1
    app_log = (tmp_path / 'logs' / logs.APP_LOG).read_text(encoding='utf-8')
    assert 's3cret' not in app_log
    for text in ('Debug: Stream URL: http://tvhplayer:***@', 'HTTP 401 error', 'child says hello'):
        assert text in app_log
    assert app_log.count('a warning') == 1


def test_unwritable_folder_keeps_the_console(tmp_path, restore_logging):
    blocker = tmp_path / 'file'
    blocker.write_text('x')
    logs.configure_logging(blocker / 'logs', capture_output=False)
    print('still printed')
