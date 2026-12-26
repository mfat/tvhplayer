#!/usr/bin/env python3
"""Run the tests on a copy with the files of a smaller build left out.

    python3 packaging/test_smaller_build.py tvheadend [pytest options]
    python3 packaging/test_smaller_build.py server    [pytest options]

See leave_out.py for the two builds. The checkout is not changed. Every test runs
that has not said, with a marker or tests/builds.py, that it needs what is gone.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from leave_out import PARTS, leave_out

ROOT = Path(__file__).resolve().parent.parent


def files():
    """What the tests may look at: everything tracked but the large pictures, and what is new and not ignored."""
    asked = subprocess.run(
        ['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', '.', ':!video', ':!Screenshots'],
        cwd=ROOT, capture_output=True, check=True)
    names = [name for name in asked.stdout.decode().split('\0') if name and (ROOT / name).is_file()]
    # Built, not tracked.
    return names + [str(path.relative_to(ROOT)) for path in (ROOT / 'tvhplayer' / 'core').glob('_htsmsg*')
                    if path.suffix in ('.so', '.pyd')]


def main(part, options):
    with tempfile.TemporaryDirectory(prefix='tvhplayer-smaller-') as folder:
        copy = Path(folder).resolve()
        for name in files():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, copy / name)
        leave_out(part, copy / 'tvhplayer')
        env = dict(os.environ, PYTHONPATH=str(copy))
        tests = [] if any(option.startswith('tests') for option in options) else ['tests']
        return subprocess.call([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *options, *tests], cwd=copy, env=env)


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] not in PARTS:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2:]))
