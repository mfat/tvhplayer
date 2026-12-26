"""The one door to the windows and jobs that only a TVHeadend server needs. See core/tvheadend.py."""

try:
    from .core.absent import absent
    from .core.tvheadend import PRESENT
except ImportError:
    from core.absent import absent
    from core.tvheadend import PRESENT

if PRESENT:
    if __package__:
        from .server_guide import ServerGuide
        from .server_dialogs import (
            BuiltinLogDialog, RecordingConflictDialog, ServerLogDialog, ServerLogWatch, ServerStatusDialog, StartWatch,
        )
        from .server_jobs import (
            ChannelCount, ChannelEditJob, ConnectionTest, DvrChange, NowNextFetch, RetestJob, TunerUseFetch,
        )
        from .signal_meter import SignalMeter
    else:
        from server_guide import ServerGuide
        from server_dialogs import (
            BuiltinLogDialog, RecordingConflictDialog, ServerLogDialog, ServerLogWatch, ServerStatusDialog, StartWatch,
        )
        from server_jobs import (
            ChannelCount, ChannelEditJob, ConnectionTest, DvrChange, NowNextFetch, RetestJob, TunerUseFetch,
        )
        from signal_meter import SignalMeter


def __getattr__(name):
    return absent(name, PRESENT)
