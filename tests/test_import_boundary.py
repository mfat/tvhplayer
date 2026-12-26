"""Playing a playlist loads nothing of Tvheadend (#113).

Each check runs in a fresh process: this one has loaded everything already.
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'packaging'))
from leave_out import PARTS  # noqa: E402

# What a build without Tvheadend leaves out, by its name in the package.
TVHEADEND = tuple(sorted({name.rpartition('.')[0].replace('/', '.') for name in PARTS['tvheadend']} | {'core._htsmsg'}))

LOADED = '''
import sys
names = {f'tvhplayer.{name}' for name in sys.argv[1].split(',')}
loaded = sorted(names & set(sys.modules))
assert not loaded, f'loaded: {loaded}'
assert 'PyQt6' not in sys.modules
'''

# As if the modules were not installed. Trying to import one fails, and is
# remembered in case the code that tried goes on without it.
BLOCKED = '''
import sys
names = {f'tvhplayer.{name}' for name in sys.argv[1].split(',')}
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
from tvhplayer.core.direct_session import DirectSession
from tvhplayer.core.source_session import Stream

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


@pytest.mark.builtin
def test_the_files_to_leave_out_are_there():
    """A renamed one would be shipped, and pass every check below."""
    assert not [name for name in PARTS['tvheadend'] if not (ROOT / 'tvhplayer' / name).is_file()]
    assert set(PARTS['server']) < set(PARTS['tvheadend'])


@pytest.mark.parametrize('line', (
    'from tvhplayer.core.direct_session import DirectSession',
    'from tvhplayer.core.source_session import SourceSession',
    'from tvhplayer.core.sources import SourceRegistry',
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


# How many names each shared file still takes through the doors to a server's code. The
# aim is none (#120). Lower a number when code moves to a file of PARTS; never raise one.
THROUGH_THE_DOORS = {
    'add_source.py': 38,
    'core/chromecast.py': 1,
    'guide_dialogs.py': 4,
    'guide_view.py': 4,
    'playlist_dialogs.py': 16,
    'recording_tasks.py': 1,
    'settings_dialog.py': 1,
    'source_pages.py': 21,
    'source_providers.py': 2,
    'sources_panel.py': 10,
    'tvhplayer.py': 21,
}


def through_the_doors(path):
    doors = {'tvheadend', 'local_server', 'server_ui'}
    # What only tells which build this is.
    asked = {'PRESENT', 'platform_supports_builtin', 'windows_backend_enabled', 'find_bundled_binary', 'BuiltinWindow'}
    return {name.name for node in ast.walk(ast.parse(path.read_text(encoding='utf-8')))
            if isinstance(node, ast.ImportFrom) and (node.module or '').rpartition('.')[2] in doors
            for name in node.names} - asked


def test_no_more_server_code_comes_into_shared_files():
    kept = [path for folder in ('', 'core') for path in (ROOT / 'tvhplayer' / folder).glob('*.py')
            if path.relative_to(ROOT / 'tvhplayer').as_posix() not in PARTS['tvheadend']]
    now = {path.relative_to(ROOT / 'tvhplayer').as_posix(): len(through_the_doors(path)) for path in kept}
    now = {name: count for name, count in now.items() if count and name != 'server_ui.py'}
    assert now == THROUGH_THE_DOORS, 'a server\'s code belongs in a file that leave_out.py deletes'
    # And nothing shared goes round the doors.
    gone = {name[:-3].rpartition('/')[2] for name in PARTS['tvheadend'] if name.endswith('.py')}
    for path in kept:
        if path.name in ('tvheadend.py', 'local_server.py', 'server_ui.py'):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ImportFrom):
                assert (node.module or '').rpartition('.')[2] not in gone, f'{path.name} imports {node.module}'
