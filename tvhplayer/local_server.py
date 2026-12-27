"""The one door to the built-in Tvheadend: its supervisor, setup, download and WSL.

Apart from ``core.tvheadend``, since a server on another computer needs none
of it. See there for how a build leaves it out.
"""

from importlib.util import find_spec

try:
    from .core.absent import absent
except ImportError:
    from core.absent import absent

_CORE = f'{__package__}.core' if __package__ else 'core'
PRESENT = find_spec(f'{_CORE}.builtin_server') is not None and find_spec(f'{_CORE}.backend') is not None

if PRESENT:
    if __package__:
        from .backend_download_dialog import BackendDownloadDialog
        from .core.builtin_runtime import (
            create_supervisor, windows_backend_dir, windows_backend_enabled, windows_backend_offer,
            windows_download_root, windows_image_dir,
        )
        from .core.builtin_server import builtin_config_dir, find_bundled_binary, platform_supports_builtin
        from .builtin_supervisor import BuiltinSupervisor
        from .windows_backend_setup import WindowsBackendSetup
        from .core.dns_address import DnsAddressError, canonical_dns_address
        from .core.windows_prerequisites import failed_checks, pending_setup
        from .windows_setup_checks import WindowsSetupChecks, problem_summary, setup_step
        # Last: it takes names from here.
        from .builtin_window import BuiltinWindow
    else:
        from backend_download_dialog import BackendDownloadDialog
        from core.builtin_runtime import (
            create_supervisor, windows_backend_dir, windows_backend_enabled, windows_backend_offer,
            windows_download_root, windows_image_dir,
        )
        from core.builtin_server import builtin_config_dir, find_bundled_binary, platform_supports_builtin
        from builtin_supervisor import BuiltinSupervisor
        from windows_backend_setup import WindowsBackendSetup
        from core.dns_address import DnsAddressError, canonical_dns_address
        from core.windows_prerequisites import failed_checks, pending_setup
        from windows_setup_checks import WindowsSetupChecks, problem_summary, setup_step
        # Last: it takes names from here.
        from builtin_window import BuiltinWindow
else:
    def windows_backend_enabled():
        return False

    def windows_backend_offer():
        return None

    def platform_supports_builtin():
        return False

    def find_bundled_binary():
        return None

    class BuiltinWindow:
        """The same part of the main window without a built-in server: nothing to start, set up or ask."""

        def builtin_offer(self):
            return None

        def _builtin_credentials(self):
            return '', ''

        def _on_builtin_entries_read(self, _entries):
            pass

        def _fix_builtin_setup(self, _action):
            pass

        def _resume_windows_backend_setup(self):
            pass

        def _offer_channel_setup(self):
            pass

        def _keep_builtin_bitrate(self, _bitrate):
            pass


def __getattr__(name):
    return absent(name, PRESENT)
