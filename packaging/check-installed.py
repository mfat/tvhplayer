#!/usr/bin/env python3
"""Smoke-test an installed tvhplayer .deb/.rpm.

Checks that the files are in place, that every module imports (so a missing
runtime dependency fails here instead of on a user's machine), and that the
built-in Tvheadend starts, answers with its generated login, and stops.
Run from outside the source tree so the installed copy is imported.
"""

import importlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

APP_DIR = Path('/usr/share/tvhplayer')
REQUIRED_PATHS = (
    '/usr/bin/tvhplayer',
    '/usr/libexec/tvhplayer/tvheadend',
    '/usr/share/tvhplayer/tvheadend/src/webui/static',
    '/usr/share/tvhplayer/tvheadend/data/dvb-scan',
    '/usr/share/tvhplayer/tvhplayer.py',
    '/usr/share/tvhplayer/icons/play_circle.svg',
    '/usr/share/tvhplayer/icons/cast.svg',
    '/usr/share/applications/io.github.mfat.tvhplayer.desktop',
    '/usr/share/metainfo/io.github.mfat.tvhplayer.metainfo.xml',
    '/usr/share/icons/hicolor/scalable/apps/io.github.mfat.tvhplayer.svg',
)

missing = [path for path in REQUIRED_PATHS if not Path(path).exists()]
if missing:
    sys.exit('Missing from package: ' + ', '.join(missing))

# The launcher runs tvhplayer.py from APP_DIR, which imports core.* as top-level modules.
sys.path.insert(0, str(APP_DIR))
modules = [
    'tvhplayer', 'builtin_supervisor', 'a11y', 'file_manager', 'player_bar', 'settings_dialog', 'settings_widgets',
    'sleep_inhibit', 'add_source', 'source_form', 'sources_panel', 'source_pages', 'guide_dialogs', 'ui_theme',
    'about_dialog', 'system_color_scheme', 'cursor_debug', 'window_frame', 'squeeze',
]
modules += [f'core.{path.stem}' for path in sorted((APP_DIR / 'core').glob('*.py')) if path.stem != '__init__']
for name in modules:
    module = importlib.import_module(name)
    if not str(getattr(module, '__file__', '')).startswith(str(APP_DIR)):
        sys.exit(f'Imported {name} from {module.__file__}, not the installed package')

# The app loads these when they are first used, so a missing one would only show then.
import server_ui  # noqa: E402

for names in server_ui.NAMES.values():
    for name in names:
        getattr(server_ui, name)

# htsmsg silently falls back to Python when an extension targets another ABI.
# A package must carry a working decoder for the interpreter it depends on.
from core import htsmsg  # noqa: E402

if htsmsg._native is None:
    sys.exit('The packaged C decoder could not be loaded by this Python')
if not Path(htsmsg._native.__file__).is_relative_to(APP_DIR):
    sys.exit(f'Loaded C decoder from {htsmsg._native.__file__}, not the installed package')
message = {'channelName': 'Test ✓', 'channelNumber': -1, 'tags': [1, 2]}
body = htsmsg.serialize(message)[4:]
if htsmsg._native.deserialize(body, False) != message:
    sys.exit('The packaged C decoder failed to decode an HTSP message')

try:
    import pychromecast  # noqa: F401
except ImportError as exc:
    sys.exit(f'pychromecast is not installed: {exc}')

# A PyQt6 installed with pip for this user must not be used by the packaged app (#105).
# --background returns once everything is imported: start at login is off here.
with tempfile.TemporaryDirectory() as home:
    environ = {key: value for key, value in os.environ.items()
               if not key.startswith(('XDG_', 'PYTHON', 'TVHPLAYER_'))}
    environ['HOME'] = home
    user_site = Path(subprocess.check_output(
        ['/usr/bin/python3', '-c', 'import site; print(site.getusersitepackages())'],
        env=environ, text=True, timeout=30).strip())
    (user_site / 'PyQt6').mkdir(parents=True)
    (user_site / 'PyQt6' / '__init__.py').write_text("raise ImportError('PyQt6 of the user')\n", encoding='utf-8')
    shadowed = subprocess.run(['/usr/bin/python3', '-c', 'import PyQt6'], env=environ,
                              capture_output=True, text=True, timeout=30)
    if 'PyQt6 of the user' not in shadowed.stderr:
        sys.exit("The check for the user's own PyQt6 did not set one up")
    started = subprocess.run(['/usr/bin/tvhplayer', '--background'], env=environ,
                             capture_output=True, text=True, timeout=60)
    if started.returncode or 'Error starting application' in started.stdout:
        sys.exit(f"The app does not start beside the user's own PyQt6:\n{started.stdout}{started.stderr}")

from PyQt6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

from builtin_supervisor import BuiltinSupervisor  # noqa: E402
from core.builtin_server import find_bundled_binary, serverinfo_ok  # noqa: E402

binary = find_bundled_binary()
if binary != Path('/usr/libexec/tvhplayer/tvheadend'):
    sys.exit(f'The app found {binary}, not the packaged Tvheadend')

app = QCoreApplication([])
with tempfile.TemporaryDirectory() as config_dir:
    supervisor = BuiltinSupervisor(binary, Path(config_dir) / 'tvheadend')
    outcome = []
    loop = QEventLoop()
    supervisor.ready.connect(lambda http_port, _htsp: (outcome.append(('ready', http_port)), loop.quit()))
    supervisor.failed.connect(lambda reason: (outcome.append(('failed', reason)), loop.quit()))
    QTimer.singleShot(60000, loop.quit)
    supervisor.start()
    loop.exec()
    try:
        if not outcome or outcome[0][0] != 'ready':
            sys.exit(f'Built-in server did not start: {outcome}\n{supervisor.log_text()}')
        http_port = outcome[0][1]
        if not serverinfo_ok(http_port, username=supervisor.username, password=supervisor.password):
            sys.exit('Built-in server did not accept its generated login')
        # It runs with --noacl on 127.0.0.1 only, so it answers without a login too.
        if not serverinfo_ok(http_port):
            sys.exit('Built-in server asked for a login; it should run without access control')
    finally:
        supervisor.stop()

print(f'OK: {len(modules)} modules import from {APP_DIR}; built-in Tvheadend started on port {http_port}')
