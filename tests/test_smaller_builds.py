"""The app without its Tvheadend part, or without only the built-in server (#113).

The files are really gone from a copy of the code, which runs in a process of
its own. CI also runs the tests of playlists on such a copy.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LEAVE_OUT = ROOT / 'packaging' / 'leave_out.py'
SERVERS = [
    {'name': 'Built-in Server', 'builtin': True, 'url': '', 'audio_language': 'fa'},
    {'name': 'Me', 'url': 'http://nas.invalid:9981', 'username': 'me', 'password': 'one', 'id': 'a' * 32},
    {'name': 'You', 'url': 'http://nas.invalid:9981', 'username': 'you', 'password': 'two', 'id': 'b' * 32},
]

# Any import of a part that is gone is remembered, though the code may go on without it.
WATCH = '''
import builtins, sys
# Before the watch: this helper looks for the server's code itself.
from tests.test_pyqt6_ui import _FakePlayer
assert 'tvhplayer.tvhplayer' not in sys.modules
gone, tried, real = set(sys.argv[2].split(',')), [], builtins.__import__
def watched(name, globals=None, locals=None, fromlist=(), level=0):
    for part in [name.split('.')[-1], *(fromlist or ())]:
        if part in gone and (name.startswith('tvhplayer') or level):
            tried.append((name, part))
    return real(name, globals, locals, fromlist, level)
builtins.__import__ = watched
'''

RUN = '''
import time
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QWidget
import tvhplayer.tvhplayer as ui
from tvhplayer.core import tvheadend
from tvhplayer import local_server

app, home = QApplication([]), Path(sys.argv[1])
player, played = _FakePlayer(), []
player.play = lambda url, headers=None: played.append(url)
ui.MainWindow._new_player = lambda self: player
ui.MainWindow._new_video_surface = lambda self: QWidget()

def until(ready, what):
    end = time.monotonic() + 20
    while not ready():
        assert time.monotonic() < end, what
        app.processEvents()
        time.sleep(0.01)

def opened():
    window = ui.MainWindow()
    window._start_update_check = lambda quiet: None
    return window
'''

PLAYLISTS = WATCH + RUN + '''
assert not tvheadend.PRESENT and not local_server.PRESENT
from tvhplayer.core.playlist_source import PlaylistSource
window = opened()
window.show()
assert window.servers == [] and window.builtin is None and window.server_combo.count() == 0
window.open_direct_playlist(PlaylistSource('Home', str(home / 'tv.m3u'), 'direct'))
until(lambda: window._catalog and window._channel_fetch is None, 'the channels')
window.play_channel_by_data(window.channel_from_row(0))
until(lambda: played, 'playback')
assert played == ['https://test.invalid/1']
window.show_add_source()
page = window._add_source.source_page
shown = [card.isVisibleTo(window._add_source) for card in (page.iptv_card, page.server_card, page.builtin_card, page.tuner_card)]
assert shown == [True, False, False, False], shown
window._add_source.reject()
window.close()
app.processEvents()
# Started again without the playlist: its saved list opens.
(home / 'tv.m3u').unlink()
played.clear()
window = opened()
until(lambda: window._catalog and window._channel_fetch is None, 'the saved channels')
assert window.channel_from_row(0).name == 'One'
window.remove_direct_source(window._direct_sources[0])
assert window.server_combo.count() == 0
window.close()
window.config_store.flush(10)
assert not tried, tried
'''

REMOTE = WATCH + RUN + '''
assert tvheadend.PRESENT and not local_server.PRESENT
for name in ('http', 'htsp'):
    tvheadend.create_backend({'name': 'x', 'url': 'http://127.0.0.1:1', 'protocol': name}).close()
window = opened()
assert [server['name'] for server in window.servers] == ['Me', 'You'] and window.builtin is None
until(lambda: window._channel_fetch is None, 'the answer')
window.close()
window.config_store.flush(10)
assert not tried, tried
'''


@pytest.fixture
def build(tmp_path):
    def make(part):
        copy = tmp_path / 'copy'
        shutil.copytree(ROOT / 'tvhplayer', copy / 'tvhplayer', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'icons', copy / 'icons')
        (copy / 'tests').mkdir()
        for name in ('test_pyqt6_ui.py', 'builds.py'):
            shutil.copy(ROOT / 'tests' / name, copy / 'tests')
        done = subprocess.run([sys.executable, str(LEAVE_OUT), part, str(copy / 'tvhplayer')],
                              capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return copy, sorted({Path(name).stem for name in done.stdout.split()})

    return make


def run(copy, gone, code, home, **settings):
    home.mkdir()
    (home / 'tv.m3u').write_text('#EXTM3U\n#EXTINF:-1 group-title="News",One\nhttps://test.invalid/1\n')
    profile = home / 'profile'
    # As core/config.py finds it with TVHPLAYER_PROFILE_DIR.
    conf = profile / 'Roaming' / 'TVHplayer' / 'tvhplayer.conf'
    conf.parent.mkdir(parents=True)
    conf.write_text(json.dumps(settings), encoding='utf-8')
    env = dict(os.environ, TVHPLAYER_PROFILE_DIR=str(profile), QT_QPA_PLATFORM='offscreen', PYTHONPATH=os.pathsep.join((str(copy), str(copy / 'tests'))))
    done = subprocess.run([sys.executable, '-c', code, str(home), ','.join(gone)],
                          cwd=copy, env=env, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-5000:]
    return conf


# Only the whole app can be cut.
pytestmark = pytest.mark.builtin


@pytest.mark.builtin
def test_playlists_need_none_of_the_tvheadend_files(build, tmp_path):
    from tvhplayer.core.config import ConfigStore

    copy, gone = build('tvheadend')
    assert 'htsp_backend' in gone and 'builtin_server' in gone
    playlist = {'name': 'TV', 'location': '/tmp/tv.m3u', 'server': 'builtin', 'state_id': 'd' * 32}
    kept = {'guide_choices': {'builtin': {'c': {'source': 'x', 'channel': 'y'}}}, 'tuners_seen': {'builtin': ['t']},
            'stream_profiles': {'server:' + 'a' * 32: 'pass'}, 'recording_positions': {'builtin|r': [5, 60]}}
    before = ConfigStore(tmp_path / 'none.conf').data
    before.update(servers=SERVERS, last_server=2, playlists=[playlist], settings_version=1, **kept)
    conf = run(copy, gone, PLAYLISTS, tmp_path / 'home', **before)
    # The whole app again, after saves in between.
    after = ConfigStore(conf)
    assert [(server['name'], server['id'], server['username'], server['password']) for server in after.servers] == [
        (server['name'], server.get('id') or '', server.get('username') or '', server.get('password') or '') for server in SERVERS]
    assert after.servers[0]['audio_language'] == 'fa'
    assert [item['server'] for item in after.data['playlists']] == ['builtin']
    fresh = ConfigStore(tmp_path / 'none.conf')
    fresh.data.update(kept)
    fresh.save()
    for name in kept:
        assert after.data[name] == fresh.data[name], name


@pytest.mark.builtin
def test_remote_servers_need_no_built_in_one(build, tmp_path):
    from tvhplayer.core.config import ConfigStore

    copy, gone = build('server')
    assert 'htsp_backend' not in gone and 'windows_wslc' in gone
    conf = run(copy, gone, REMOTE, tmp_path / 'home', servers=SERVERS, last_server=1)
    assert [server['name'] for server in ConfigStore(conf).servers] == ['Built-in Server', 'Me', 'You']


def test_the_checkout_is_never_cut():
    if not (ROOT / '.git').exists():
        pytest.skip('not a checkout')
    done = subprocess.run([sys.executable, str(LEAVE_OUT), 'tvheadend', str(ROOT / 'tvhplayer')],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode != 0 and 'checkout' in done.stderr
    assert (ROOT / 'tvhplayer' / 'core' / 'backend.py').exists()
