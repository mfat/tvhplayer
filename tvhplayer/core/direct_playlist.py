"""Native channel source. ChannelFetch owns the import and its cancellation."""

import copy
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

from . import features
from . import xtream_media
from .catalog_import import run_import
from .iptv_catalog import Catalog, StaleCatalog
from .media_catalog import MOVIES, SERIES, MediaImport, MediaSummary
from .models import ChannelTag
from .errors import PlaylistError
from .playlist import fetch_source
from .stalker import PORTAL_FAILED, PORTAL_LINK

# A download left by a crash is removed after this long.
STALE_SECONDS = 24 * 3600


class MediaContext:
    """What reading a source's movies and series needs beside the source.

    ``state`` is the ``MediaState`` with the user's corrections. ``staged`` are corrections to
    read with in place of those in use. ``accept`` is the revision the user agreed to replace
    although a part of it becomes empty.
    """

    def __init__(self, state, staged=None, accept=''):
        self.state, self.staged, self.accept = state, staged, accept


class DirectPlaylist:
    def __init__(self, directory, source, refresh, last_key=None, library=None, portals=None, media=None):
        self.directory = directory
        # As it is now: an edit while the list is read must not put the old list under the new address.
        self.source = copy.deepcopy(source)
        self.refresh = refresh
        self.last_key = last_key
        self.library = library
        # The PortalHelper with the sessions of portal accounts.
        self.portals = portals
        # A MediaContext, or None to read channels only.
        self.media_context = media if features.MOVIES_AND_SERIES else None
        # What it has beside channels, once loaded.
        self.media = MediaSummary()
        self.last_channel = None
        self.cancelled = threading.Event()

    def close(self):
        self.cancelled.set()

    def open(self):
        return closing(Catalog(self.directory, self.source))

    def forget(self):
        with self.open() as db:
            db.erase()

    def get_channels(self, progress=None):
        reported = 0.0

        def staged(size):
            nonlocal reported
            now = time.monotonic()
            if progress and now - reported >= 0.25:
                progress(f'Preparing playlist… {size:,} channels processed')
                reported = now

        with self.open() as db:
            if not self.refresh:
                db.upgrade_xc(self.last_key, self.cancelled.is_set, staged)
            info = db.info()
            if self.refresh or not info:
                if progress:
                    progress('Downloading playlist…')
                saved = fetch_source(self.source, self._part(), self.cancelled.is_set, self.portals)
                media, rules = self._media_import()
                try:
                    run_import(self.directory, self.source, saved, self.last_key, self.cancelled.is_set, staged, media)
                finally:
                    saved.close()
                    if rules is not None:
                        self.media_context.state.settle(self.source.state_id, db.media.rules(), rules.id)
                if progress:
                    progress('Playlist saved. Opening channels…')
                info = db.info()
                if info is None:
                    raise StaleCatalog('Playlist changed. Reload the channels.')
            self.revision, total, _ = info
            self.details = db.details()
            self.media = self._summary(db)
            if self.library is not None:
                self.library.reconcile(self.source.state_id, db, self.revision, self.cancelled.is_set)
            self.last_channel = None
            if self.last_key:
                row = db.locate(self.revision, self.last_key)
                if row is not None:
                    # One that was left out is not played either.
                    self.last_channel = next((channel for rank, channel in db.page(self.revision, row)[:1]
                                              if rank == row + 1), None)
            self.size = db.shown_size(self.revision)
            self.filtered = self.size < total
            groups = db.groups(self.revision)
            self.tags = [ChannelTag(str(key), name, key) for key, name, _ in groups]
            self.group_ids = {name: key for key, name, _ in groups}
            self.counts = {key: count for key, _, count in groups}
            return [channel for _, channel in db.page(self.revision)]

    def _reads_media(self):
        """Only a playlist file names its movies and episodes among its channels."""
        return self.media_context is not None and self.source.source_type == 'm3u'

    def _media_import(self):
        """``(how to tell movies and episodes, the corrections used)``, or ``(None, None)`` for channels only."""
        if self.media_context is not None and self.source.source_type == 'xc':
            # Its movies and series are fetched apart. Its channels may be none, and are not lost unasked.
            return MediaImport.of(self.source, None, self.media_context.accept), None
        # With both turned off the list is read as for channels only, which passes over the rest at once.
        if not self._reads_media() or not (self.source.movies or self.source.series):
            return None, None
        context = self.media_context
        rules = context.staged if context.staged is not None else context.state.committed(self.source.state_id)
        return MediaImport.of(self.source, rules, context.accept), rules

    def _summary(self, db):
        if self.media_context is None:
            return MediaSummary()
        wanted = tuple(section for section, on in ((MOVIES, self.source.movies), (SERIES, self.source.series)) if on)
        return db.media.summary(wanted, supported=self.source.source_type in ('m3u', 'xc'))

    def refresh_media(self, section, progress=None):
        """Ask an account for one section and save it. The channels and the other section stay as they are."""
        if self.media_context is None or self.source.source_type != 'xc':
            return
        if progress:
            progress('Downloading movies…' if section == MOVIES else 'Downloading series…')
        with self.open() as db:
            provider = db.provider
        fetched = xtream_media.fetch_section(self.source, section, self._part(), provider, self.cancelled.is_set)
        try:
            with self.open() as db:
                xtream_media.save_section(db, fetched, self.cancelled.is_set,
                                          accept=self.media_context.accept)
        finally:
            fetched.close()

    def _part(self):
        """Where to save a download, once those a crash left behind are gone."""
        folder = Path(self.directory)
        for old in folder.glob(self.source.state_id + '-*.part'):
            try:
                if time.time() - old.stat().st_mtime > STALE_SECONDS:
                    old.unlink()
            except OSError:
                pass
        return folder / f'{self.source.state_id}-{uuid.uuid4().hex}.part'

    def list_channel_tags(self):
        return self.tags

    def stream(self, channel):
        with self.open() as db:
            address, headers = db.stream(self.revision, channel)
        if not address.startswith(PORTAL_LINK):
            return address, headers
        if self.portals is None or not self.portals.running:
            raise PlaylistError(PORTAL_FAILED)
        # The helper asks the portal for a new address whenever this one is opened.
        return self.portals.address(self.source.state_id, address[len(PORTAL_LINK):]), {}
