"""Native channel source. ChannelFetch owns the import and its cancellation."""

import copy
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

from .catalog_import import run_import
from .iptv_catalog import Catalog, StaleCatalog
from .models import ChannelTag
from .errors import PlaylistError
from .playlist import fetch_source
from .stalker import PORTAL_FAILED, PORTAL_LINK

# A download left by a crash is removed after this long.
STALE_SECONDS = 24 * 3600


class DirectPlaylist:
    def __init__(self, directory, source, refresh, last_key=None, library=None, portals=None):
        self.directory = directory
        # As it is now: an edit while the list is read must not put the old list under the new address.
        self.source = copy.deepcopy(source)
        self.refresh = refresh
        self.last_key = last_key
        self.library = library
        # The PortalHelper with the sessions of portal accounts.
        self.portals = portals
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
                try:
                    run_import(self.directory, self.source, saved, self.last_key, self.cancelled.is_set, staged)
                finally:
                    saved.close()
                if progress:
                    progress('Playlist saved. Opening channels…')
                info = db.info()
                if info is None:
                    raise StaleCatalog('Playlist changed. Reload the channels.')
            self.revision, total, _ = info
            self.details = db.details()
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
