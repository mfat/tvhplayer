"""Posters of movies and series: fetched a few at a time, kept on disk within a budget. No Qt imports.

A list of a hundred thousand titles names a picture for each. Only those near what is on
screen are asked for, by whoever shows the list, and a request can be taken back when the
row scrolls away. A picture comes from whatever host the provider names, so nothing of the
source goes with the request: no login, no cookie and none of the source's headers.

What is kept here is the file as it came. Turning it into a picture of a bounded size is
for whoever draws it.
"""

import hashlib
import os
import threading
import time
from pathlib import Path

import requests

from .proxy import configure_session

# At once, from all hosts together.
WORKERS = 4
# Requests that wait. One more drops the one that has waited longest: its row is long gone.
MOST_WAITING = 200
# A larger file is not a poster.
MAX_BYTES = 5 * 1024 * 1024
# Kept on disk for all sources together; the pictures shown longest ago go first.
DISK_BUDGET = 200 * 1024 * 1024
TIMEOUT = (10, 20)
# A picture that could not be fetched is not asked for again for this long.
RETRY_SECONDS = 600
_KINDS = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/bmp')


def is_picture_address(url):
    return isinstance(url, str) and url.startswith(('http://', 'https://')) and len(url) < 4096


class ArtCache:
    """Files named by a digest of their address. Any thread."""

    def __init__(self, folder, budget=DISK_BUDGET):
        self.folder, self.budget = Path(folder), budget
        self._lock = threading.Lock()
        self._size = None

    def _path(self, url):
        return self.folder / hashlib.sha256(url.encode()).hexdigest()

    def get(self, url):
        """The file of a picture that is kept, or None. Reading it counts as showing it."""
        path = self._path(url)
        try:
            os.utime(path)
        except OSError:
            return None
        return path

    def put(self, url, data):
        path = self._path(url)
        with self._lock:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            part = path.with_name(path.name + '.part')
            part.write_bytes(data)
            os.replace(part, path)
            if self._size is not None:
                self._size += len(data)
            if self._size is None or self._size > self.budget:
                self._trim()
        return path

    def _trim(self):
        """Remove the pictures shown longest ago until what is left fits. Called with the lock held."""
        files = []
        for entry in os.scandir(self.folder):
            try:
                info = entry.stat()
            except OSError:
                continue
            if entry.name.endswith('.part'):
                # Left by a program that ended while writing.
                if time.time() - info.st_mtime > 3600:
                    _remove(entry.path)
                continue
            files.append((info.st_mtime, info.st_size, entry.path))
        size = sum(item[1] for item in files)
        for _shown, length, path in sorted(files):
            # Down to nine tenths, so that not every new picture looks at the whole folder.
            if size <= self.budget * 0.9:
                break
            if _remove(path):
                size -= length
        self._size = size

    def clear(self):
        with self._lock:
            try:
                for entry in os.scandir(self.folder):
                    _remove(entry.path)
            except OSError:
                pass
            self._size = 0


def _remove(path):
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def fetch(url, cancelled=lambda: False):
    """The bytes of a picture, or None when it is not one, too large, or cannot be had."""
    if not is_picture_address(url):
        return None
    try:
        with requests.Session() as session:
            # Its own session: nothing a stream was opened with goes to the picture's host.
            configure_session(session, url)
            with session.get(url, timeout=TIMEOUT, stream=True) as reply:
                kind = reply.headers.get('Content-Type', '').split(';')[0].strip().lower()
                if reply.status_code != 200 or (kind and kind not in _KINDS and kind != 'application/octet-stream'):
                    return None
                try:
                    if int(reply.headers.get('Content-Length') or 0) > MAX_BYTES:
                        return None
                except ValueError:
                    pass
                data = bytearray()
                for chunk in reply.iter_content(64 * 1024):
                    if cancelled():
                        return None
                    data += chunk
                    if len(data) > MAX_BYTES:
                        return None
                return bytes(data) if data else None
    except (requests.RequestException, OSError, ValueError):
        return None


class ArtLoader:
    """``ask(url, done)`` calls ``done(url, path or None)`` on a worker thread, unless the request is taken back.

    The request asked for last is served first: it is the one on screen now.
    """

    def __init__(self, cache, workers=WORKERS, fetch=fetch, clock=time.monotonic):
        self.cache, self._fetch, self._clock = cache, fetch, clock
        self._workers = workers
        self._lock = threading.Condition()
        # Addresses in the order asked, each with those who wait for it.
        self._waiting = {}
        # Those being fetched, with who waits for each: asked again meanwhile, it is not fetched twice.
        self._fetching = {}
        self._failed = {}
        self._threads = []
        self._busy = 0
        self._closed = False

    def ask(self, url, done):
        """A ticket to take the request back with, or None when the picture cannot be asked for."""
        if not is_picture_address(url) or self._closed:
            return None
        ticket = object()
        with self._lock:
            failed = self._failed.get(url)
            if failed is not None and self._clock() - failed < RETRY_SECONDS:
                return None
            if url in self._fetching:
                self._fetching[url][ticket] = done
                return ticket
            self._waiting.setdefault(url, {})[ticket] = done
            # Asked again, it is the newest.
            self._waiting[url] = self._waiting.pop(url)
            while len(self._waiting) > MOST_WAITING:
                self._waiting.pop(next(iter(self._waiting)))
            if len(self._threads) < self._workers and self._busy + len(self._waiting) > len(self._threads):
                thread = threading.Thread(target=self._work, name='artwork', daemon=True)
                self._threads.append(thread)
                thread.start()
            self._lock.notify()
        return ticket

    def take_back(self, url, ticket):
        """Nobody waits for it any more. One that is being fetched is still kept for the next time."""
        with self._lock:
            fetching = self._fetching.get(url)
            if fetching is not None:
                fetching.pop(ticket, None)
            waiting = self._waiting.get(url)
            if waiting is not None:
                waiting.pop(ticket, None)
                if not waiting:
                    del self._waiting[url]

    def _work(self):
        while True:
            with self._lock:
                while not self._waiting and not self._closed:
                    self._lock.wait()
                if self._closed:
                    return
                url = next(reversed(self._waiting))
                asked = self._fetching[url] = self._waiting.pop(url)
                self._busy += 1
            path = None
            try:
                path = self.cache.get(url)
                if path is None:
                    data = self._fetch(url, lambda: self._closed)
                    if data is not None:
                        path = self.cache.put(url, data)
            except Exception as error:
                print(f'Debug: A poster was not kept: {type(error).__name__}')
            with self._lock:
                self._busy -= 1
                if path is None:
                    self._failed[url] = self._clock()
                    if len(self._failed) > 5000:
                        self._failed.clear()
                # With those who asked while it was fetched, and without those who took it back.
                asked = dict(self._fetching.pop(url, {}))
            if self._closed:
                return
            for done in asked.values():
                try:
                    done(url, path)
                except Exception as error:
                    print(f'Debug: A poster was not shown: {type(error).__name__}')

    def close(self):
        """Ask for nothing more and call nobody back. Does not wait for a fetch that is under way."""
        with self._lock:
            self._closed = True
            self._waiting.clear()
            self._fetching.clear()
            self._lock.notify_all()
