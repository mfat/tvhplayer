#!/usr/bin/env python3
"""Take the Tvheadend parts out of a copy of the app's code.

    python3 packaging/leave_out.py server       COPY/tvhplayer   # keep remote servers
    python3 packaging/leave_out.py tvheadend    COPY/tvhplayer   # playlists only

For tests, and for an AppImage to try: no released package is made this way. COPY is never the checkout, since the
files are deleted. ``core/tvheadend.py`` and ``local_server.py`` notice they are gone.
"""

import sys
from pathlib import Path

# The built-in server: running, setting up and downloading it, and WSL.
SERVER = (
    'builtin_window.py', 'builtin_supervisor.py', 'wslc_builtin_supervisor.py', 'windows_backend_setup.py', 'windows_setup_checks.py',
    'backend_download_dialog.py', 'core/builtin_server.py', 'core/builtin_runtime.py', 'core/backend_bundle.py',
    'core/backend_download.py', 'core/container_dns.py', 'core/portal_tunnel.py', 'core/windows_backend_paths.py',
    'core/windows_backend_storage.py', 'core/windows_dns.py', 'core/windows_prerequisites.py', 'core/windows_wslc.py',
    'core/wslc_guide.py',
)
# Everything that talks to a server, wherever it is.
CLIENT = (
    'server_dialogs.py', 'server_guide.py', 'server_guide_dialogs.py', 'server_jobs.py',
    'server_playlists.py', 'server_source_pages.py', 'server_sources.py', 'server_tuners.py', 'signal_meter.py',
    'core/conflicts.py', 'core/filled_guide.py',
    'core/server_guide_update.py', 'core/tuners.py', 'core/hdhomerun.py',
    'core/backend.py', 'core/http_backend.py', 'core/htsp_backend.py', 'core/htsp_connection.py', 'core/htsmsg.py',
    'core/_htsmsg.c', 'core/server_session.py', 'core/dvr.py', 'core/guide.py', 'core/guide_process.py',
    'core/server_log.py', 'core/tvh_admin.py', 'core/tuner_setup.py', 'core/tuner_sources.py', 'core/source_streams.py',
    'core/playlist_sync.py', 'core/stream_commands.py', 'core/ffmpeg_starter.py',
)
PARTS = {'server': SERVER, 'tvheadend': SERVER + CLIENT}


def leave_out(part, app):
    """Delete the files of ``part`` from ``app``, a copy of the package. Returns their names."""
    app = Path(app).resolve()
    if (app.parent / '.git').exists():
        raise SystemExit(f'{app} is the checkout. Name a copy of it.')
    if not (app / 'core' / 'sources.py').is_file():
        raise SystemExit(f'{app} does not hold the app')
    names = PARTS[part]
    missing = [name for name in names if not (app / name).is_file()]
    if missing:
        # Renamed since: what replaced them would be shipped.
        raise SystemExit(f'Not found: {", ".join(missing)}')
    for name in names:
        (app / name).unlink()
    if part == 'tvheadend':
        for built in (app / 'core').glob('_htsmsg*'):
            built.unlink()
    return names


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] not in PARTS:
        raise SystemExit(__doc__)
    print('\n'.join(leave_out(*sys.argv[1:])))
