"""Native channel source. ChannelFetch owns the import and its cancellation."""

import threading
import time
from contextlib import closing

from .iptv_catalog import Catalog
from .models import ChannelTag
from .playlist import iter_channels, iter_xtream


class DirectPlaylist:
    def __init__(self, directory, source, refresh, last_key=None):
        self.directory = directory
        self.source = source
        self.refresh = refresh
        self.last_key = last_key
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
                args = self.source.location, self.cancelled.is_set, self.source.request_headers
                read = iter_xtream if self.source.source_type == 'xc' else iter_channels
                entries = read(*args)
                db.replace(entries, self.cancelled.is_set, staged, self.last_key)
                if progress:
                    progress('Playlist saved. Opening channels…')
                info = db.info()
            self.revision, self.size, _ = info
            self.last_channel = None
            if self.last_key:
                row = db.locate(self.revision, self.last_key)
                if row is not None:
                    self.last_channel = db.page(self.revision, row)[0][1]
            groups = db.groups(self.revision)
            self.tags = [ChannelTag(str(key), name, key) for key, name, _ in groups]
            self.group_ids = {name: key for key, name, _ in groups}
            self.counts = {key: count for key, _, count in groups}
            return [channel for _, channel in db.page(self.revision)]

    def list_channel_tags(self):
        return self.tags

    def stream(self, channel):
        with self.open() as db:
            return db.stream(self.revision, channel)
