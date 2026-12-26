#!/usr/bin/env python3
"""Run the tests that a smaller build must pass, on a copy with its files left out.

    python3 packaging/test_smaller_build.py tvheadend [pytest options]
    python3 packaging/test_smaller_build.py server    [pytest options]

See leave_out.py for the two builds. The checkout is not changed.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from leave_out import PARTS, leave_out

ROOT = Path(__file__).resolve().parent.parent
# Start, import, offline reopening, playback, guide, recording, casting, refresh and removal.
PLAYLISTS = (
    'cast_direct', 'cast_relay', 'catalog_import', 'config', 'direct_portal', 'direct_recordings',
    'direct_window', 'epg', 'import_boundary', 'iptv_catalog', 'library', 'online_guide', 'online_guides',
    'playlist_guide', 'recordings_popup', 'saved_sources', 'settings_widgets', 'source_isolation', 'source_window', 'sources',
    'split_player', 'start_screen',
)
# Connections, login, guide, recordings and playlists of a server elsewhere.
REMOTE = PLAYLISTS + (
    'channel_info', 'chromecast', 'conflicts', 'dvr_api', 'guide_api', 'htsmsg', 'htsp_digest', 'htsp_dvr', 'htsp_reader',
    'now_next_refresh', 'open_source', 'playing_source', 'playlist', 'server_accounts', 'server_guide', 'server_log', 'source_session',
    'tuner_setup', 'urls',
)
TESTS = {'tvheadend': PLAYLISTS, 'server': REMOTE}


def main(part, options):
    with tempfile.TemporaryDirectory(prefix='tvhplayer-smaller-') as folder:
        copy = Path(folder)
        for name in ('tvhplayer', 'icons', 'tests'):
            shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns('__pycache__'))
        leave_out(part, copy / 'tvhplayer')
        names = [f'tests/test_{name}.py' for name in TESTS[part]]
        missing = [name for name in names if not (copy / name).is_file()]
        if missing:
            raise SystemExit(f'Not found: {", ".join(missing)}')
        env = dict(os.environ, PYTHONPATH=str(copy))
        return subprocess.call([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *options, *names], cwd=copy, env=env)


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] not in PARTS:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2:]))
