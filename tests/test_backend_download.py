"""The Windows built-in server is a download that the user asks for."""

import hashlib
import http.server
import json
import lzma
import random
import threading
import time
from types import SimpleNamespace

import pytest
import requests

from builds import needs_builtin

needs_builtin()

from tests.test_pyqt6_ui import _make_player, _settle, _wait_until
from tvhplayer.core import backend_download as download
from tvhplayer.core import builtin_runtime as runtime
from tvhplayer.core.backend_bundle import TVHEADEND_COMMIT, verify_bundle
from tvhplayer import local_server

# Hard to compress, so that a download is more than one piece.
IMAGE = random.Random(5).randbytes(3_000_000)
PACKED = lzma.compress(IMAGE)


class Web:
    """The release page, on this computer."""

    def __init__(self):
        self.data, self.ranges, self.asked, self.cut, self.status, self.slow = PACKED, True, [], None, 200, None
        web = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                span = self.headers.get('Range')
                web.asked.append(span)
                if web.status != 200:
                    self.send_error(web.status)
                    return
                start = int(span[6:-1]) if span and web.ranges else 0
                data = web.data[start:]
                self.send_response(206 if start else 200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                data = data[:web.cut] if web.cut is not None else data
                try:
                    self.wfile.write(data[:200000])
                    self.wfile.flush()
                    if web.slow is not None:
                        web.slow.wait(10)
                    self.wfile.write(data[200000:])
                except OSError:
                    pass

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self._session = requests.Session()
        self._session.trust_env = False

    # As a session: what is asked of the release page comes here.
    def get(self, _url, **more):
        return self._session.get(f'http://127.0.0.1:{self.server.server_port}/image', **more)

    def close(self):
        self._session.close()


@pytest.fixture
def web():
    web = Web()
    yield web
    if web.slow is not None:
        web.slow.set()
    web.server.shutdown()
    web.server.server_close()


@pytest.fixture
def packaged(tmp_path):
    folder = tmp_path / 'app' / 'backend'
    folder.mkdir(parents=True)
    (folder / 'manifest.json').write_text(json.dumps({
        'schema': 2, 'architecture': 'amd64', 'tvheadend_commit': TVHEADEND_COMMIT, 'image': 'sha256:' + 'b' * 64,
        'sha256': hashlib.sha256(IMAGE).hexdigest()}))
    (folder / 'download.json').write_text(json.dumps({
        'schema': 1, 'url': 'https://example.invalid/tvheadend.tar.xz', 'size': len(PACKED),
        'sha256': hashlib.sha256(PACKED).hexdigest(), 'unpacked': len(IMAGE)}))
    return folder


# The download

def test_a_download_is_checked_unpacked_and_takes_the_place_of_older_ones(tmp_path, packaged, web):
    root, told = tmp_path / 'Backend', []
    old, other = root / ('0' * 16), root / 'notes'
    for folder in (old, other):
        folder.mkdir(parents=True)
        (folder / 'x').write_text('x')
    assert download.downloaded_image(root, packaged) is None
    folder = download.fetch_image(root, packaged, lambda *how: told.append(how), session=web)
    assert download.downloaded_image(root, packaged) == folder and verify_bundle(folder)
    assert sorted(path.name for path in folder.iterdir()) == ['download.json', 'manifest.json', 'tvheadend.tar']
    assert told[-1] == ('unpack', len(IMAGE), len(IMAGE)) and ('download', len(PACKED), len(PACKED)) in told
    # Nothing that is not ours goes.
    assert not old.exists() and other.exists()


def test_an_interrupted_download_goes_on_where_it_stopped(tmp_path, packaged, web):
    web.cut = 2_500_000
    with pytest.raises(download.DownloadError):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    assert download.downloaded_image(tmp_path / 'b', packaged) is None
    web.cut = None
    assert verify_bundle(download.fetch_image(tmp_path / 'b', packaged, session=web))
    first, second = web.asked
    assert first is None and int(second[6:-1]) > 0


def test_a_server_that_always_begins_at_the_start(tmp_path, packaged, web):
    web.cut, web.ranges = 500_000, False
    with pytest.raises(download.DownloadError):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    web.cut = None
    assert verify_bundle(download.fetch_image(tmp_path / 'b', packaged, session=web))


@pytest.mark.parametrize('data', [b'x' * len(PACKED), PACKED + b'more', PACKED[:-1] + b'\1'], ids=['other', 'longer', 'last byte'])
def test_a_damaged_download_is_thrown_away(tmp_path, packaged, web, data):
    web.data = data
    with pytest.raises(download.DownloadError, match='damaged'):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    assert download.downloaded_image(tmp_path / 'b', packaged) is None
    web.data = PACKED
    assert verify_bundle(download.fetch_image(tmp_path / 'b', packaged, session=web))
    assert web.asked == [None, None]


def test_another_image_than_the_packages_is_not_taken(tmp_path, packaged, web):
    # The file is the one that was offered, and its content is not what the package needs.
    web.data = lzma.compress(b'other' * 1000)
    offer = json.loads((packaged / 'download.json').read_text())
    offer.update(size=len(web.data), sha256=hashlib.sha256(web.data).hexdigest())
    (packaged / 'download.json').write_text(json.dumps(offer))
    with pytest.raises(download.DownloadError, match='damaged'):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    assert download.downloaded_image(tmp_path / 'b', packaged) is None


def test_no_room_no_answer_and_no_such_file(tmp_path, packaged, web, monkeypatch):
    web.status = 404
    with pytest.raises(download.DownloadError, match='internet connection'):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    web.status, web.slow = 200, threading.Event()
    monkeypatch.setattr(download, 'TIMEOUT', (1, 0.3))
    with pytest.raises(download.DownloadError):
        download.fetch_image(tmp_path / 'b', packaged, session=web)
    web.slow.set()
    monkeypatch.setattr(download.shutil, 'disk_usage', lambda _path: SimpleNamespace(free=1000))
    asked = len(web.asked)
    with pytest.raises(download.DownloadError, match='free space'):
        download.fetch_image(tmp_path / 'c', packaged, session=web)
    assert len(web.asked) == asked


def test_a_cancelled_download_leaves_no_image_and_can_be_repeated(tmp_path, packaged, web):
    seen = []
    with pytest.raises(download.Cancelled):
        download.fetch_image(tmp_path / 'b', packaged, lambda *how: seen.append(how), lambda: bool(seen), web)
    with pytest.raises(download.Cancelled):
        download.fetch_image(tmp_path / 'b', packaged, lambda stage, *_how: seen.append(stage),
                             lambda: 'unpack' in seen, web)
    assert download.downloaded_image(tmp_path / 'b', packaged) is None
    assert verify_bundle(download.fetch_image(tmp_path / 'b', packaged, session=web))


@pytest.mark.parametrize('change', [
    {'schema': 2}, {'url': 'http://example.invalid/x'}, {'sha256': 'x'}, {'size': 0}, {'size': True}, {'unpacked': '9'}, {'url': 5}])
def test_an_offer_that_cannot_be_used(packaged, change):
    path = packaged / 'download.json'
    assert download.read_offer(packaged).size == len(PACKED)
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **change)))
    assert download.read_offer(packaged) is None
    path.write_text('[]')
    assert download.read_offer(packaged) is None


# Who has the server

@pytest.fixture
def windows(monkeypatch, tmp_path, packaged):
    monkeypatch.setattr(runtime, 'windows_backend_dir', lambda: packaged)
    monkeypatch.setattr(runtime.sys, 'platform', 'win32')
    monkeypatch.setenv('TVHPLAYER_PROFILE_DIR', str(tmp_path / 'profile'))
    monkeypatch.delenv('TVHPLAYER_EXPERIMENTAL_WSLC', raising=False)
    return tmp_path / 'profile'


def test_the_server_is_there_once_it_was_downloaded_or_when_it_ran_before(windows, packaged, web):
    assert not runtime.windows_backend_enabled() and runtime.windows_backend_offer() is not None
    folder = download.fetch_image(runtime.windows_download_root(), packaged, session=web)
    assert runtime.windows_backend_enabled() and runtime.windows_image_dir() == folder
    # A new version needs another image: the old one is not run, and is no reason to hide the server.
    (folder / 'tvheadend.tar').unlink()
    assert not runtime.windows_backend_enabled()
    state = windows / 'Roaming/TVHplayer/tvheadend/.tvhplayer-runtime.json'
    state.parent.mkdir(parents=True)
    state.write_text('{}')
    assert runtime.windows_backend_enabled() and runtime.windows_image_dir() == packaged


def test_a_setup_that_has_begun_goes_on_and_one_that_cannot_work_does_not_count(windows):
    from tvhplayer.core.windows_prerequisites import save_setup

    config = windows / 'Roaming/TVHplayer/tvheadend'
    save_setup(config, 'restart_required', 'reboot')
    assert runtime.windows_backend_enabled()
    save_setup(config, 'disabled', 'bios')
    assert not runtime.windows_backend_enabled()


def test_other_systems_and_packages_without_it_offer_nothing(windows, packaged, monkeypatch):
    monkeypatch.setattr(runtime.sys, 'platform', 'linux')
    assert runtime.windows_backend_offer() is None
    monkeypatch.setattr(runtime.sys, 'platform', 'win32')
    (packaged / 'manifest.json').unlink()
    assert runtime.windows_backend_offer() is None and not runtime.windows_backend_enabled()


def test_a_missing_image_asks_for_the_download_and_one_still_in_wsl_does_not(packaged, monkeypatch):
    from tvhplayer.core.windows_wslc import WslcPrerequisiteError, WslcRuntimeAdapter

    adapter = WslcRuntimeAdapter('wslc.exe', lambda *_a, **_k: None)
    monkeypatch.setattr(adapter, 'has_image', lambda _image: False)
    monkeypatch.setattr(adapter, 'command', lambda *_a, **_k: pytest.fail('Nothing to import'))
    with pytest.raises(WslcPrerequisiteError) as problem:
        adapter.provision(packaged)
    assert problem.value.action == 'download'
    (packaged / 'tvheadend.tar').write_bytes(b'damaged')
    with pytest.raises(WslcPrerequisiteError) as problem:
        adapter.provision(packaged)
    assert problem.value.action == 'download'
    (packaged / 'tvheadend.tar').unlink()
    monkeypatch.setattr(adapter, 'has_image', lambda _image: True)
    assert adapter.provision(packaged) == 'sha256:' + 'b' * 64


# In the windows

@pytest.fixture
def world(monkeypatch, tmp_path, packaged, web):
    from tvhplayer import backend_download_dialog as dialogs

    root, started = tmp_path / 'Backend', []
    offer = download.read_offer(packaged)

    def prepare(ui):
        monkeypatch.setattr('tvhplayer.builtin_window.windows_backend_offer', lambda: offer)
        monkeypatch.setattr('tvhplayer.builtin_window.windows_backend_dir', lambda: packaged)
        monkeypatch.setattr('tvhplayer.builtin_window.windows_download_root', lambda: root)
        monkeypatch.setattr('tvhplayer.builtin_window.windows_image_dir', lambda: download.downloaded_image(root, packaged) or packaged)
        monkeypatch.setattr('tvhplayer.builtin_window.create_supervisor', local_server.BuiltinSupervisor)
        monkeypatch.setattr(local_server.BuiltinSupervisor, 'start', lambda self: started.append(self))
        monkeypatch.setattr(local_server.BuiltinSupervisor, 'available', True)

    fetch = download.fetch_image
    monkeypatch.setattr(dialogs, 'fetch_image', lambda *args: fetch(*args, session=web))
    monkeypatch.setattr(dialogs, 'probe_windows', lambda: {})
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({'last_server': 2, 'servers': [
        {'name': 'Attic', 'url': 'http://attic.invalid'}, {'name': 'Built-in Server', 'builtin': True, 'url': ''},
        {'name': 'NAS', 'url': 'http://nas.invalid'}]}))
    app, ui, window, _player = _make_player(monkeypatch, tmp_path, lambda ui: (
        prepare(ui), monkeypatch.setattr(ui.MainWindow, '_load_channels', lambda *_a, **_k: None, raising=False)))
    window.show()
    _settle(app)
    yield SimpleNamespace(app=app, ui=ui, window=window, web=web, started=started, dialogs=dialogs, root=root, packaged=packaged,
                          monkeypatch=monkeypatch)
    window.close()
    app.processEvents()


def test_the_server_is_not_listed_until_it_is_downloaded_from_add_tv_source(world):
    window = world.window
    assert window.builtin is None and [server['name'] for server in window.servers] == ['Attic', 'NAS']
    # The one that was used last is still the one, though its place changed.
    assert window.current_server()['name'] == 'NAS'
    window.show_add_source()
    wizard = window._add_source
    page = wizard.source_page
    assert page.builtin_card.isVisibleTo(wizard)
    page.builtin_radio.click()
    wizard.next()
    _wait_until(world.app, lambda: window._backend_download is not None, 'the question')
    dialog = window._backend_download
    # Nothing is fetched before the user says so.
    assert dialog.isVisible() and world.web.asked == [] and dialog.job is None
    dialog.start_btn.click()
    dialog.start()
    _wait_until(world.app, lambda: window.builtin is not None, 'the server')
    assert len(world.web.asked) == 1 and window._backend_download is None
    assert [server['name'] for server in window.servers] == ['Attic', 'Built-in Server', 'NAS']
    assert window.current_server()['builtin'] and world.started == [window.builtin]
    # There is no more to download.
    assert window.builtin_offer() is None


def test_closing_the_question_or_the_download_changes_nothing(world):
    window = world.window
    window.show_backend_download().reject()
    _settle(world.app)
    assert window._backend_download is None and world.web.asked == []
    world.web.slow = threading.Event()
    dialog = window.show_backend_download()
    assert window.show_backend_download() is dialog
    dialog.start_btn.click()
    _wait_until(world.app, lambda: world.web.asked, 'the request')
    job = dialog.job
    dialog.reject()
    world.web.slow.set()
    _wait_until(world.app, lambda: not job.is_running(), 'the end of the thread')
    _settle(world.app)
    assert window.builtin is None and window.current_server()['name'] == 'NAS' and world.started == []
    assert download.downloaded_image(world.root, world.packaged) is None


def test_a_download_that_failed_says_why_and_is_tried_again(world):
    dialog = world.window.show_backend_download()
    world.web.status = 500
    dialog.start_btn.click()
    _wait_until(world.app, lambda: dialog.start_btn.isEnabled(), 'the reason')
    assert 'internet connection' in dialog.status.text() and dialog.start_btn.text() == '&Try Again'
    world.web.status = 200
    dialog.start_btn.click()
    _wait_until(world.app, lambda: world.window.builtin is not None, 'the server')


def test_a_computer_that_cannot_run_it_is_told_before_the_download(world):
    world.monkeypatch.setattr(world.dialogs, 'probe_windows', lambda: {'firmware': False, 'hypervisor': False})
    dialog = world.window.show_backend_download()
    dialog.start_btn.click()
    _wait_until(world.app, lambda: dialog.start_btn.isEnabled(), 'the reason')
    assert 'BIOS' in dialog.status.text() and world.web.asked == []


def test_quitting_during_a_download_does_not_wait_for_it(world):
    world.web.slow = threading.Event()
    dialog = world.window.show_backend_download()
    dialog.start_btn.click()
    _wait_until(world.app, lambda: world.web.asked, 'the request')
    began = time.monotonic()
    world.window.close()
    assert time.monotonic() - began < 3 and dialog.job is None


def test_a_version_that_needs_a_newer_server_asks_and_goes_on_after_it(world):
    window = world.window
    window._create_builtin()
    window._apply_servers(window.servers)
    window.server_combo.setCurrentIndex(1)
    supervisor = window.builtin
    supervisor.setup_issue = SimpleNamespace(action='download')
    supervisor.setup_checks = []
    window._on_builtin_failed('The built-in server has to be downloaded for this version.')
    # It is said in the list, and no window opens by itself.
    assert window._backend_download is None and 'newer one' in window.channel_state.checklist.window().channel_state.message.text()
    world.started.clear()
    window.channel_state.checklist.buttons['download'].click()
    dialog = window._backend_download
    assert dialog.windowTitle() == 'Update the built-in server'
    supervisor.setup_issue = None
    dialog.start_btn.click()
    _wait_until(world.app, lambda: world.started, 'the start')
    assert window.builtin is supervisor and supervisor.backend_dir == download.downloaded_image(world.root, world.packaged)
