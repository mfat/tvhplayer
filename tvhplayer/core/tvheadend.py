"""The one door to what only a Tvheadend server needs. No Qt imports.

The window and its pages take all of it from here, so a build can leave the
modules out (packaging/leave_out.py). Then ``PRESENT`` is False and every name
stands for something missing: naming it does no harm, using it raises
``Missing``. Nobody offers a server's pages then, so nobody should get there.
"""

from __future__ import annotations

from importlib.util import find_spec

from .absent import absent

# Looked for, not tried: a module that is there and broken is an error, not a smaller build.
PRESENT = find_spec(f'{__package__}.backend') is not None

if PRESENT:
    from .backend import create_backend
    from .conflicts import conflict_key, find_conflicts, read_tuner_use
    from .filled_guide import entry_of, record_programme
    from .guide import literal
    from .guide_process import run_guide_update
    from .hdhomerun import (
        firewall_allow_command, firewall_blocked_devices, hdhomerun_address, read_windows_builtin_tuners,
    )
    from .playlist_sync import (
        NETWORK_GONE, SyncResult, check_message, error_message, failed_channels,
        ffmpeg_for_server, health_counts, remove_playlist, rename_playlist, result_message, retest_entry,
        show_all_channels, sync_playlist, update_provider, wait_for_checks,
    )
    from .server_guide_update import server_channels
    from .server_log import ServerLogFeed
    from .server_session import ServerSession, ready_address, server_info
    from .source_streams import add_stream, make_channel, read_streams, remove_stream, save_stream
    from .stream_commands import plan_channels, playlist_commands
    from .tuner_setup import (
        ChannelPlan as TunerPlan, FREQ_CHANNELS, FREQ_EMPTY, FREQ_NO_DATA, FREQ_SCANNING, FREQ_SKIPPED, FREQ_WAITING,
        ScanProgress, discover_satip, follow_new_channels, map_services, plan_channels as plan_tuner_channels,
        scan_progress, scan_regions, scan_summary,
    )
    from .tuner_sources import (
        AERIAL, CABLE, KIND_OF_CLASS, NETWORK_DEVICES, OtherSource, Prepared, SATELLITE, SIGNALS, SIGNAL_OF,
        SIGNAL_WORDS, ServerSources, TunerSource, change_source, copy_tuners, device_address, device_name, devices,
        drop_empty_channels, place_of, places, prepare_networks, read_sources, remove_networks, scan_results,
        set_devices, source_settings, tuner_networks, unused_streams, without_numbers,
    )
    from .tuners import read_tuners
    from .tvh_admin import TvhAdmin


def __getattr__(name):
    return absent(name, PRESENT)
