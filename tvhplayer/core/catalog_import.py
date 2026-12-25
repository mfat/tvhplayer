"""Turn a fetched channel list into a catalog. No Qt imports.

A long list is read in a process of its own. Doing it on a thread kept the
window waiting for Python's lock, for over 100 ms at a time with a million
channels. Killing the process at any moment leaves the last committed list.
"""

import os
import sqlite3
from contextlib import closing

from .errors import PlaylistError
from .iptv_catalog import Catalog
from .playlist import Playlist, read_source, xtream_guide_url
from .worker_process import message, run_process

# A shorter list is ready before a process has started.
PROCESS_BYTES = 4 * 1024 * 1024
WORKER_FAILED = 'The playlist could not be read. Try again.'


def import_file(directory, source, saved, last_key, cancelled, progress):
    """Read ``saved`` into the source's catalog, here."""
    playlist = Playlist([])

    def details():
        # Known once the first line has been read.
        # An account's playlist can be added by its address alone. It seldom names the account's guide.
        named = '' if source.source_type == 'xc' else saved.guide_url or playlist.guide_url
        guide = named or xtream_guide_url(source.location)
        account = saved.account
        return {'guide': guide, 'connections': account.max_connections if account else 0,
                'expires': account.expires if account else 0}

    try:
        with closing(Catalog(directory, source)) as db:
            db.replace(read_source(source, saved, playlist, cancelled), cancelled, progress, last_key, details)
    except PlaylistError:
        raise
    except (sqlite3.Error, OSError) as error:
        raise PlaylistError(message(error, WORKER_FAILED)) from error


def run_import(directory, source, saved, last_key, cancelled, progress):
    """Import on this thread, or wait here for a process that does."""
    try:
        size = os.path.getsize(saved.path)
    except OSError:
        size = 0
    if size < PROCESS_BYTES:
        import_file(directory, source, saved, last_key, cancelled, progress)
    else:
        run_process(import_file, (str(directory), source, saved, last_key), cancelled, progress,
                    WORKER_FAILED)
