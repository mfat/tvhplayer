"""The one door to the windows, pages and jobs that only a TVHeadend server needs. See core/tvheadend.py.

Each file is loaded when a name of it is first asked for. The pages import
shared parts of the pages that ask for them, so all at once would go round in circles.
"""

from importlib import import_module
from typing import TYPE_CHECKING

try:
    from .core.absent import absent
    from .core.tvheadend import PRESENT
except ImportError:
    from core.absent import absent
    from core.tvheadend import PRESENT

NAMES = {
    'server_dialogs': (
        'BuiltinLogDialog', 'RecordingConflictDialog', 'ServerLogDialog', 'ServerLogWatch', 'ServerStatusDialog', 'StartWatch',
    ),
    'server_guide': ('ServerGuide',),
    'server_guide_dialogs': ('ChooseGuideDialog', 'GuideJob',),
    'server_jobs': (
        'ChannelCount', 'ChannelEditJob', 'ConnectionTest', 'DvrChange', 'NowNextFetch', 'RetestJob', 'TunerUseFetch',
    ),
    'server_playlists': ('PlaylistJob', 'ask_to_run_commands',),
    'server_sources': ('NetworksView',),
    'server_tuners': ('ScanPage', 'TunerBox', 'TunerPage', 'firewall_advice',),
}
_FILE = {name: file for file, names in NAMES.items() for name in names}

if TYPE_CHECKING:
    # Never run. The programs that make the Windows and macOS packages look for imports such as these.
    from server_dialogs import (
        BuiltinLogDialog, RecordingConflictDialog, ServerLogDialog, ServerLogWatch, ServerStatusDialog, StartWatch,
    )
    from server_guide import ServerGuide
    from server_guide_dialogs import ChooseGuideDialog, GuideJob
    from server_jobs import (
        ChannelCount, ChannelEditJob, ConnectionTest, DvrChange, NowNextFetch, RetestJob, TunerUseFetch,
    )
    from server_playlists import PlaylistJob, ask_to_run_commands
    from server_sources import NetworksView
    from server_tuners import ScanPage, TunerBox, TunerPage, firewall_advice


def __getattr__(name):
    file = _FILE.get(name)
    if file is None or not PRESENT:
        return absent(name, PRESENT)
    found = getattr(import_module(f'.{file}', __package__) if __package__ else import_module(file), name)
    globals()[name] = found
    return found
