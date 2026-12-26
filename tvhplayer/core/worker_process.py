"""Run long work on files in a process of its own. No Qt imports.

On a thread it would keep the window waiting for Python's lock.
"""

import gc
import multiprocessing
import sqlite3
import time

from .errors import PlaylistError

STOPPED = 'Import stopped.'
# How long a worker may take to stop by itself.
CANCEL_GRACE = 1.0
NO_SPACE = 'There is not enough disk space.'


def message(error, failed):
    """What to tell the user of an error: never where a file is or what is in it."""
    if isinstance(error, PlaylistError):
        return str(error)
    text = str(error).lower()
    if isinstance(error, (sqlite3.Error, OSError)) and ('full' in text or 'no space' in text):
        return NO_SPACE
    print(f'Debug: {failed} {type(error).__name__}')
    return failed


def _worker(pipe, stop, task, args, failed):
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
        # Most errors are told in words. One that says so is sent whole, with its numbers.
        pipe.send(('raised', error) if getattr(error, 'carried', False) else ('failed', message(error, failed)))
    finally:
        pipe.close()


def run_process(task, args, cancelled, progress, failed):
    """Run ``task(*args, cancelled, progress)`` in a process and wait here for it.

    ``failed`` is what to say when it ends for no known reason.
    """
    if cancelled():
        raise PlaylistError(STOPPED)
    context = multiprocessing.get_context('spawn')
    reader, writer = context.Pipe(duplex=False)
    stop = context.Event()
    process = context.Process(target=_worker, args=(writer, stop, task, args, failed), name='playlist-import', daemon=True)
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
                raise PlaylistError(STOPPED if stopping is not None else failed)
            try:
                kind, value = reader.recv()
            except EOFError:
                raise PlaylistError(STOPPED if stopping is not None else failed) from None
            if kind == 'progress':
                progress(value)
            elif stopping is not None:
                raise PlaylistError(STOPPED)
            elif kind == 'failed':
                raise PlaylistError(value)
            elif kind == 'raised':
                raise value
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
