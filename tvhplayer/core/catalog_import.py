"""Turn a fetched channel list into a catalog. No Qt imports.

A long list is read in a process of its own. Doing it on a thread kept the
window waiting for Python's lock, for over 100 ms at a time with a million
channels. Killing the process at any moment leaves the last committed list.
"""

import gc
import multiprocessing
import os
import sqlite3
import time
from contextlib import closing

from .errors import PlaylistError
from .iptv_catalog import Catalog
from .playlist import STOPPED, Playlist, read_source, xtream_guide_url

# A shorter list is ready before a process has started.
PROCESS_BYTES = 4 * 1024 * 1024
# How long a worker may take to stop by itself.
CANCEL_GRACE = 1.0
NO_SPACE = 'There is not enough disk space to save this playlist.'
WORKER_FAILED = 'The playlist could not be read. Try again.'


def _message(error):
    if isinstance(error, PlaylistError):
        return str(error)
    text = str(error).lower()
    if isinstance(error, (sqlite3.Error, OSError)) and ('full' in text or 'no space' in text):
        return NO_SPACE
    print(f'Debug: Playlist import failed: {type(error).__name__}')
    return WORKER_FAILED


def import_file(directory, source, saved, last_key, cancelled, progress):
    """Read ``saved`` into the source's catalog, here."""
    playlist = Playlist([])

    def details():
        # Known once the first line has been read.
        guide = xtream_guide_url(source.location) if source.source_type == 'xc' else saved.guide_url or playlist.guide_url
        account = saved.account
        return {'guide': guide, 'connections': account.max_connections if account else 0,
                'expires': account.expires if account else 0}

    try:
        with closing(Catalog(directory, source)) as db:
            db.replace(read_source(source, saved, playlist, cancelled), cancelled, progress, last_key, details)
    except PlaylistError:
        raise
    except (sqlite3.Error, OSError) as error:
        raise PlaylistError(_message(error)) from error


def _worker(pipe, stop, task, args):
    # Short-lived, and it makes no cycles worth looking for.
    gc.disable()
    last = 0.0

    def progress(size):
        nonlocal last
        now = time.monotonic()
        if now - last >= 0.1:
            pipe.send(('progress', size))
            last = now

    try:
        task(*args, stop.is_set, progress)
        pipe.send(('done', None))
    except Exception as error:
        pipe.send(('failed', _message(error)))
    finally:
        pipe.close()


def run_import(directory, source, saved, last_key, cancelled, progress):
    """Import on this thread, or wait here for a process that does."""
    try:
        size = os.path.getsize(saved.path)
    except OSError:
        size = 0
    if size < PROCESS_BYTES:
        import_file(directory, source, saved, last_key, cancelled, progress)
    else:
        run_process(import_file, (str(directory), source, saved, last_key), cancelled, progress)


def run_process(task, args, cancelled, progress):
    """Run ``task(*args, cancelled, progress)`` in a process and wait here for it."""
    if cancelled():
        raise PlaylistError(STOPPED)
    context = multiprocessing.get_context('spawn')
    reader, writer = context.Pipe(duplex=False)
    stop = context.Event()
    process = context.Process(target=_worker, args=(writer, stop, task, args), name='playlist-import', daemon=True)
    started = False
    try:
        process.start()
        started = True
        writer.close()
        stopping = None
        while True:
            if cancelled():
                if stopping is None:
                    stop.set()
                    stopping = time.monotonic()
                elif time.monotonic() - stopping >= CANCEL_GRACE:
                    raise PlaylistError(STOPPED)
            if not reader.poll(0.05):
                if process.is_alive() or reader.poll(0):
                    continue
                raise PlaylistError(STOPPED if stopping is not None else WORKER_FAILED)
            try:
                kind, value = reader.recv()
            except EOFError:
                raise PlaylistError(STOPPED if stopping is not None else WORKER_FAILED) from None
            if kind == 'progress':
                progress(value)
            elif stopping is not None:
                raise PlaylistError(STOPPED)
            elif kind == 'failed':
                raise PlaylistError(value)
            else:
                return
    finally:
        if started:
            process.join(timeout=0.5)
            if process.is_alive():
                process.terminate()
                process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join()
        reader.close()
        writer.close()
        process.close()
