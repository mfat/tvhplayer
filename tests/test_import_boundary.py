"""Playing a playlist loads nothing of Tvheadend (#113).

Each check runs in a fresh process: this one has loaded everything already.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / 'tvhplayer' / 'core'

# What only a Tvheadend server needs: its protocols, its administration, what is
# written to it, and the built-in one with its setup.
TVHEADEND = (
    'backend', 'http_backend', 'htsp_backend', 'htsp_connection', 'htsmsg', '_htsmsg', 'server_session',
    'dvr', 'guide', 'guide_process', 'server_log', 'tvh_admin', 'tuner_setup', 'tuner_sources', 'source_streams',
    'playlist_sync', 'stream_commands', 'ffmpeg_starter', 'portal_tunnel',
    'builtin_server', 'builtin_runtime', 'backend_bundle', 'backend_download', 'container_dns',
    'windows_backend_paths', 'windows_backend_storage', 'windows_dns', 'windows_prerequisites', 'windows_wslc', 'wslc_guide',
)

LOADED = '''
import sys
names = {f'tvhplayer.core.{name}' for name in sys.argv[1].split(',')}
loaded = sorted(names & set(sys.modules))
assert not loaded, f'loaded: {loaded}'
assert 'PyQt6' not in sys.modules
'''

# As if the modules were not installed. Trying to import one fails, and is
# remembered in case the code that tried goes on without it.
BLOCKED = '''
import sys
names = {f'tvhplayer.core.{name}' for name in sys.argv[1].split(',')}
tried = []
class Absent:
    def find_spec(self, name, path=None, target=None):
        if name in names:
            tried.append(name)
            raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, Absent())
'''

PLAY = '''
from pathlib import Path
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import DirectSession, Stream

folder = Path(sys.argv[2])
source = PlaylistSource('Home', str(folder / 'tv.m3u'), 'direct')
for refresh in (False, True, False):
    session = DirectSession(folder / 'iptv', source, refresh=refresh)
    loaded = session.load()
    channel, = loaded.first
    with loaded.open() as reader:
        assert reader.page(loaded.revision)[0][1] == channel
    assert session.resolve(channel) == Stream('https://test.invalid/1', {'User-Agent': 'Box'})
    session.close()
    # The list is kept: the last round opens it without the playlist.
    if refresh:
        (folder / 'tv.m3u').unlink()
assert not tried, f'tried to import: {tried}'
'''


def run(code, *args):
    path = os.pathsep.join(filter(None, (str(ROOT), os.environ.get('PYTHONPATH'))))
    done = subprocess.run([sys.executable, '-c', code, ','.join(TVHEADEND), *map(str, args)],
                          env=dict(os.environ, PYTHONPATH=path), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


@pytest.mark.servers
def test_the_modules_are_still_there():
    """A renamed module would pass every check below."""
    from tvhplayer import local_server

    if not local_server.PRESENT:
        pytest.skip('this build has no built-in server')
    gone = [name for name in TVHEADEND if not list(CORE.glob(f'{name}.py')) + list(CORE.glob(f'{name}.c'))]
    assert not gone


@pytest.mark.parametrize('line', (
    'from tvhplayer.core.source_session import DirectSession',
    'from tvhplayer.core.config import ConfigStore',
))
def test_importing_loads_nothing_of_tvheadend(line):
    run(line + LOADED)


def test_a_playlist_plays_without_the_modules(tmp_path):
    """Also what is imported only while the code runs."""
    (tmp_path / 'tv.m3u').write_text('#EXTM3U\n#EXTINF:-1 group-title="News",One\n'
                                     '#EXTVLCOPT:http-user-agent=Box\nhttps://test.invalid/1\n')
    run(BLOCKED + PLAY, tmp_path)


NORMALIZE_SERVER_KEYS = '''
import json
from pathlib import Path
from tvhplayer.core import config

settings = {
    'settings_version': config.SETTINGS_VERSION,
    'wslc_extra_dns': True,
    'wslc_extra_dns_address': ' 1.1.1.1 ',
    'builtin_http_port': 19981,
    'builtin_htsp_port': 19982,
    'portal_port': 19983,
    'builtin_padding_early': 5,
    'builtin_padding_late': 10,
    'servers': [{'name': 'Home', 'url': 'http://192.168.1.10:9981'}],
}
normalized = config._normalize(dict(settings))
assert normalized['wslc_extra_dns'] is True
assert normalized['wslc_extra_dns_address'] == '1.1.1.1'
assert normalized['builtin_http_port'] == 19981
assert normalized['builtin_htsp_port'] == 19982
assert normalized['portal_port'] == 19983
assert len(normalized['servers']) == 1

ipv6 = config._normalize({'wslc_extra_dns': True, 'wslc_extra_dns_address': '[2001:db8:0:0:0:0:0:1]'})
assert ipv6['wslc_extra_dns'] is True
assert ipv6['wslc_extra_dns_address'] == '2001:db8::1'

bad = config._normalize({'wslc_extra_dns': True, 'wslc_extra_dns_address': 'not-an-ip'})
assert bad['wslc_extra_dns'] is False
assert bad['wslc_extra_dns_address'] == ''

path = Path(sys.argv[2]) / 'config.json'
path.write_text(json.dumps(settings), encoding='utf-8')
loaded = config.ConfigStore(str(path)).load()
assert loaded['wslc_extra_dns'] is True
assert loaded['wslc_extra_dns_address'] == '1.1.1.1'
assert not tried, f'tried to import: {tried}'
'''


def test_config_loads_server_only_keys_without_the_modules(tmp_path):
    """Smaller builds keep server-only settings (including WSL DNS) without importing removed modules."""
    run(BLOCKED + NORMALIZE_SERVER_KEYS, tmp_path)
