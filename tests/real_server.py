"""A real Tvheadend for the tests that need one, where there is a build of it."""

import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request

import pytest

from tvhplayer.local_server import find_bundled_binary

TVHEADEND = find_bundled_binary()


def _free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _api(port, path):
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/{path}', timeout=5) as response:
        return json.loads(response.read().decode('utf-8'), strict=False)


def _until(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.3)
    return predicate()


class _Ports(int):
    """The HTTP port, which the older tests use as is, with the HTSP port beside it."""

    def __new__(cls, http_port, htsp_port):
        ports = super().__new__(cls, http_port)
        ports.htsp = htsp_port
        return ports


@pytest.fixture
def tvheadend():
    # Short config path: the XMLTV socket inside it must fit a Unix socket name.
    config = tempfile.mkdtemp(prefix='tvh', dir='/tmp')
    http_port, htsp_port = _free_port(), _free_port()
    process = subprocess.Popen(
        [str(TVHEADEND), '-c', config, '-C', '--noacl', '-B', '--bindaddr', '127.0.0.1',
         '--http_port', str(http_port), '--htsp_port', str(htsp_port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def ready():
        try:
            return _api(http_port, 'serverinfo')
        except OSError:
            return None

    try:
        assert _until(ready, 60), 'Tvheadend did not start'
        yield _Ports(http_port, htsp_port)
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        shutil.rmtree(config, ignore_errors=True)
