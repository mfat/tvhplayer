"""Pictures and descriptions of shows from the internet, for those the guide has none of."""

import time

from PyQt6.QtGui import QImage, QPixmap

try:
    from .core.tvmaze import ShowCache, show_name
except ImportError:
    from core.tvmaze import ShowCache, show_name

AGAIN_SECONDS = 10 * 60
MOST = 40


class ShowLookup:
    """``find`` answers with what is known now, and asks for the rest on a worker. ``changed`` tells when it came."""

    def __init__(self, workers, folder, changed, stopped=lambda: False):
        self._workers, self._changed = workers, changed
        self._cache = ShowCache(folder, stopped=stopped)
        self._known, self._asking, self._failed = {}, None, {}

    def find(self, title):
        """``(description, picture or None)`` of the show called ``title``."""
        name = show_name(title)
        if not name:
            return '', None
        if name in self._known:
            return self._known[name]
        if self._asking is None and time.monotonic() >= self._failed.get(name, 0):
            self._asking = name
            self._workers.apart(lambda: self._read(name), lambda found, error: self._answered(name, found, error))
        return '', None

    def _read(self, name):
        found = self._cache.find(name)
        # Read here: a picture is not to be decoded in the UI thread.
        return found.about, QImage(found.picture) if found.picture else None

    def _answered(self, name, found, error):
        self._asking = None
        if error is not None:
            self._failed[name] = time.monotonic() + AGAIN_SECONDS
            return
        about, image = found
        if len(self._known) >= MOST:
            self._known.pop(next(iter(self._known)))
        self._known[name] = about, QPixmap.fromImage(image) if image is not None and not image.isNull() else None
        self._changed()
