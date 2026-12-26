"""Opening a stream in another program: which programs there are, and how each is told the address. No Qt imports.

The program runs by itself and is not watched: what it plays counts as one of the
provider's streams for as long as the user leaves it open, which this app cannot know.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

# In the order they are tried when the user chose none.
KNOWN = ('vlc', 'mpv', 'celluloid', 'mpc-hc64', 'mpc-hc', 'iina')
_WINDOWS = (r'VideoLAN\VLC\vlc.exe', r'mpv\mpv.exe', r'MPC-HC\mpc-hc64.exe', r'MPC-HC\mpc-hc.exe')
_MAC = ('/Applications/VLC.app/Contents/MacOS/VLC', '/Applications/IINA.app/Contents/MacOS/iina-cli',
        '/Applications/mpv.app/Contents/MacOS/mpv')
NONE_FOUND = 'No other player was found on this computer.'
NOT_STARTED = 'The player could not be started.'


def find_players(platform=None, which=shutil.which, exists=os.path.exists, environ=None):
    """The programs found, as paths, the first being the one used when none was chosen."""
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    found = [path for path in (which(name) for name in KNOWN) if path]
    if platform == 'win32':
        for root in (environ.get('ProgramFiles'), environ.get('ProgramFiles(x86)'), environ.get('LOCALAPPDATA')):
            found += [os.path.join(root, tail) for tail in _WINDOWS if root and exists(os.path.join(root, tail))]
    elif platform == 'darwin':
        found += [path for path in _MAC if exists(path)]
    return list(dict.fromkeys(found))


def command(player, address, headers=None, title=''):
    """The command that opens ``address`` in ``player``, with the headers where the program is known to take them."""
    kind = Path(player).stem.lower()
    headers = dict(headers or {})
    words = [player]
    if kind in ('mpv', 'iina-cli', 'celluloid'):
        prefix = '--mpv-' if kind in ('iina-cli', 'celluloid') else '--'
        if headers:
            # One option for each header: a value may hold a comma.
            words += [f'{prefix}http-header-fields-append={name}: {value}' for name, value in headers.items()]
        if title and kind == 'mpv':
            words.append(f'--force-media-title={title}')
    elif kind == 'vlc':
        for name, option in (('User-Agent', 'http-user-agent'), ('Referer', 'http-referrer')):
            value = next((value for key, value in headers.items() if key.lower() == name.lower()), '')
            if value:
                words.append(f'--{option}={value}')
        if title:
            words.append(f'--meta-title={title}')
    # After every option, and never read as one.
    return words + ['--', address] if kind in ('mpv', 'vlc', 'iina-cli') else words + [address]


def launch(player, address, headers=None, title='', popen=subprocess.Popen):
    """Start the program and leave it. Raises ``OSError`` when it cannot be started."""
    extra = {}
    if sys.platform == 'win32':
        extra['creationflags'] = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    else:
        extra['start_new_session'] = True
    popen(command(player, address, headers, title), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, close_fds=True, **extra)
