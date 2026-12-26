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
        from .core.windows_dns import DnsAddressError, canonical_dns_address
        from .core.windows_prerequisites import failed_checks, pending_setup, restart_still_required
        from .windows_setup_checks import WindowsSetupChecks, problem_summary, setup_step
    else:
        from backend_download_dialog import BackendDownloadDialog
        from core.builtin_runtime import (
            create_supervisor, windows_backend_dir, windows_backend_enabled, windows_backend_offer,
            windows_download_root, windows_image_dir,
        )
        from core.builtin_server import builtin_config_dir, find_bundled_binary, platform_supports_builtin
        from builtin_supervisor import BuiltinSupervisor
        from windows_backend_setup import WindowsBackendSetup
        from core.windows_dns import DnsAddressError, canonical_dns_address
        from core.windows_prerequisites import failed_checks, pending_setup, restart_still_required
        from windows_setup_checks import WindowsSetupChecks, problem_summary, setup_step
else:
    def windows_backend_enabled():
        return False

    def windows_backend_offer():
        return None

    def platform_supports_builtin():
        return False

    def find_bundled_binary():
        return None


def __getattr__(name):
    return absent(name, PRESENT)
