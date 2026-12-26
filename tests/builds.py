"""What a test needs of the build it runs in. See docs/sources.md, Builds.

A whole file that needs a part calls ``needs_servers()`` or ``needs_builtin()``
before it imports it. A single test has the marker ``servers`` or ``builtin``.
"""

import importlib
from pathlib import Path

import pytest

from tvhplayer import local_server, server_ui
from tvhplayer.core import tvheadend

NO_SERVERS = 'this build has no Tvheadend part'
NO_BUILTIN = 'this build has no built-in server'


def needs_servers():
    if not tvheadend.PRESENT:
        pytest.skip(NO_SERVERS, allow_module_level=True)


def needs_builtin():
    if not local_server.PRESENT:
        pytest.skip(NO_BUILTIN, allow_module_level=True)


def optional(module, *names):
    """Names of a module that a smaller build leaves out, for a file with tests of both. None there."""
    try:
        found = importlib.import_module(f'tvhplayer.{module}')
    except ModuleNotFoundError as error:
        if error.name != f'tvhplayer.{module}':
            raise
        return [None] * len(names) if names else None
    return [getattr(found, name) for name in names] if names else found


def set_backend(monkeypatch, ui, factory):
    """Connect to ``factory(server)`` in place of a server, from the window and from its jobs."""
    monkeypatch.setattr(ui, 'create_backend', factory)
    if tvheadend.PRESENT:
        parts = ['server_jobs', 'server_dialogs'] + (['builtin_window'] if local_server.PRESENT else [])
        for part in parts:
            monkeypatch.setattr(f'tvhplayer.{part}.create_backend', factory)


def patch_all(monkeypatch, name, value):
    """Replace ``name`` in every module of the app's window that has it, wherever the code using it is."""
    pages = [path.stem for path in Path(server_ui.__file__).parent.glob('server_*.py')]
    for file in ('add_source', 'source_widgets', 'playlist_dialogs', 'guide_dialogs', 'guide_view', 'source_pages', 'sources_panel', *pages):
        module = importlib.import_module(f'tvhplayer.{file}')
        if name in vars(module):
            monkeypatch.setattr(module, name, value)
