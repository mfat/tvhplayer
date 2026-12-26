"""Runtime selection without importing Qt or starting WSL during app startup."""
from __future__ import annotations

import os
import sys
import json
from pathlib import Path


def windows_backend_dir() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent / 'backend'
    return Path(__file__).resolve().parents[2] / 'windows' / 'backend' / 'dist'


def windows_download_root() -> Path:
    """Where the server's image goes once the user asked for it."""
    from .config import default_cache_dir
    return default_cache_dir().parent / 'Backend'


def windows_image_dir() -> Path:
    """The folder to run the server from: the downloaded image's, else the package's own."""
    from .backend_download import downloaded_image
    return downloaded_image(windows_download_root(), windows_backend_dir()) or windows_backend_dir()


def windows_backend_used() -> bool:
    """Whether the server ran on this computer before, or its setup has begun, as before a restart of Windows."""
    from .builtin_server import builtin_config_dir
    from .config import default_config_dir
    from .windows_prerequisites import pending_setup
    folder = builtin_config_dir(default_config_dir())
    # An image that ran may still be in WSL. A computer that cannot run it has it disabled.
    return (folder / '.tvhplayer-runtime.json').is_file() or (pending_setup(folder) or {}).get('stage', 'disabled') != 'disabled'


def windows_backend_offer():
    """What there is to download, whether the server is in use or not. None elsewhere and without a package for it."""
    if sys.platform != 'win32' or os.environ.get('TVHPLAYER_EXPERIMENTAL_WSLC') == '0' or not _packaged():
        return None
    from .backend_download import read_offer
    return read_offer(windows_backend_dir())


def windows_backend_enabled() -> bool:
    """Whether the user has the built-in server: downloaded it, or ran it before it became a download."""
    if sys.platform != 'win32':
        return False
    override = os.environ.get('TVHPLAYER_EXPERIMENTAL_WSLC')
    if override in ('0', '1'):
        return override == '1'
    if not _packaged():
        return False
    return (windows_image_dir() / 'tvheadend.tar').is_file() or windows_backend_used()


def _packaged() -> bool:
    """Whether this package names an image. WSL may still be missing, and the archive is hashed on first use."""
    from .backend_bundle import TVHEADEND_COMMIT
    try:
        manifest = json.loads((windows_backend_dir() / 'manifest.json').read_text(encoding='utf-8-sig'))
        return (manifest.get('schema') == 2 and manifest.get('architecture') == 'amd64'
                and manifest.get('tvheadend_commit') == TVHEADEND_COMMIT)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def create_supervisor(binary, config_dir, http_port=0, htsp_port=0):
    if windows_backend_enabled():
        try:
            from ..wslc_builtin_supervisor import WslcBuiltinSupervisor
        except ImportError:
            from wslc_builtin_supervisor import WslcBuiltinSupervisor
        return WslcBuiltinSupervisor(config_dir, windows_image_dir(), http_port, htsp_port)
    try:
        from ..builtin_supervisor import BuiltinSupervisor
    except ImportError:
        from builtin_supervisor import BuiltinSupervisor
    return BuiltinSupervisor(binary, config_dir, http_port, htsp_port)
