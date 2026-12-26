"""What tests/conftest.py promises to every test."""

import os
import subprocess
import sys
from pathlib import Path


def test_qt_is_still_there_after_the_last_test(tmp_path):
    """The last test's application was destroyed while its windows were left, which crashed some runs at their end."""
    (tmp_path / 'at_the_end.py').write_text(
        'def pytest_unconfigure(config):\n'
        '    from PyQt6.QtWidgets import QApplication\n'
        '    print("application left:", QApplication.instance() is not None)\n')
    root = Path(__file__).parent.parent
    path = os.pathsep.join(filter(None, (str(tmp_path), os.environ.get('PYTHONPATH'))))
    run = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-s', '-p', 'no:cacheprovider', '-p', 'no:xvfb', '-p', 'at_the_end',
         'tests/test_signal_meter.py'],
        cwd=root, env={**os.environ, 'PYTHONPATH': path}, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    assert 'application left: True' in run.stdout
