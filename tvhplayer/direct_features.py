"""Favourites, guide and recordings of direct playlists, for the main window.

``DirectFeatures`` belongs to the window. It holds what the user saved for the
selected playlist, its guide, and the recordings of every playlist. Files and
the network are left to ``workers``; an answer for a playlist that is no
longer selected is dropped.
"""

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QMessageBox

try:
    from .core.direct_playlist import DirectPlaylist, MediaContext
    from .core.media_state import FILE as MEDIA_STATE_FILE, MediaState
    from .core.guide_grid import RECORDING, SCHEDULED
    from .core.guide_policy import policy_of
    from .core.logs import log_dir
    from .core.iptv_catalog import CatalogChannels
    from .core.library import Library
    from .core.epg import MAX_CHANNELS, Epg, remove_old_files
    from .core.source_session import SourceClosed
    from .core.direct_session import DirectSession, direct_info as source_info
    from .core.errors import PlaylistError
    from .core.media_catalog import MOVIES, SERIES
    from .core.media_rules import affected_by_group, entry_rule_key
    from .core.source_session import Capability
    from .core.stalker_helper import PortalHelper
    from .direct_dialogs import (
        ChooseStationDialog, PlanRecordingDialog, SavedChannelsDialog,
        recording_file_name,
    )
    from .direct_recordings import DirectRecordings, busy_message
    from .workers import Workers
except ImportError:
    from core.direct_playlist import DirectPlaylist, MediaContext
    from core.media_state import FILE as MEDIA_STATE_FILE, MediaState
    from core.guide_grid import RECORDING, SCHEDULED
    from core.guide_policy import policy_of
    from core.logs import log_dir
    from core.iptv_catalog import CatalogChannels
    from core.library import Library
    from core.epg import MAX_CHANNELS, Epg, remove_old_files
    from core.source_session import SourceClosed
    from core.direct_session import DirectSession, direct_info as source_info
    from core.errors import PlaylistError
    from core.media_catalog import MOVIES, SERIES
    from core.media_rules import affected_by_group, entry_rule_key
    from core.source_session import Capability
    from core.stalker_helper import PortalHelper
    from direct_dialogs import (
        ChooseStationDialog, PlanRecordingDialog, SavedChannelsDialog,
        recording_file_name,
    )
    from direct_recordings import DirectRecordings, busy_message
    from workers import Workers

FAVORITES = 'favorites'
# After a guide could not be downloaded.
GUIDE_RETRY_SECONDS = 1800
MINUTE_MS = 60 * 1000


class GuideBackend:
    """What the guide window asks a server for, answered from a playlist's own guide."""

    def __init__(self, guide, wanted):
        self._guide, self._wanted = guide, wanted

    def query_epg(self, query):
        if query.offset:
            return []
        start = query.ends_after or int(time.time())
        if query.title:
            return self._guide.search(self._wanted, query.title, start, query.starts_before, query.limit)
        return self._guide.events(self._wanted, start, query.starts_before or start + 24 * 3600)

    def close(self):
        pass


class GuideView:
    """The playlist's part of the guide window: some channels of the group shown in the main window."""

    def __init__(self, features, key, channels, wanted):
        self.features = features
        self.server = {'url': key, 'name': ''}
        self.channels = channels
        self._wanted = wanted

    def open_backend(self, _server=None):
        return GuideBackend(self.features.guide, self._wanted)

    def state(self, event):
        item = self.features.recordings.for_programme(event.channel_uuid, event.start, event.stop)
        if item is None:
            return ''
        return RECORDING if self.features.recordings.is_active(item.id) else SCHEDULED

    def toggle(self, channel, event):
        item = self.features.recordings.for_programme(event.channel_uuid, event.start, event.stop)
        if item is not None:
            self.features.recordings.cancel(item.id)
        else:
            self.features.record(channel, event.title or channel.name, event.start, event.stop,
                                 padding=self.features.host.recording_padding())


@dataclass
class GuideState:
    """``channels`` as ``SourceGuide.coverage`` gives them; ``location`` is the guide that comes with the source,
    '' when there is none, and None when the list was saved before that was kept."""

    channels: list
    never_read: bool
    location: Optional[str]

    def line(self):
        """``(how many channels have no guide, all channels)``."""
        return sum(1 for _key, _name, station in self.channels if station is None), len(self.channels)


class PlaylistGuide:
    """The guide of one playlist, shown or not, for ``ChooseStationDialog``. The choices are those last read."""

    def __init__(self, features, source):
        self._features, self._source = features, source
        self._guide = features.epg.source(source.state_id)
        self._assigned, self._shifts = {}, {}
        # Called after a choice was saved.
        self.changed = None

    def _open(self):
        return DirectPlaylist(self._features.directory, self._source, False).open()

    def assigned(self):
        return self._assigned

    def shifts(self):
        return self._shifts

    def find_channel(self, key, done):
        """``done(channel, problem)``, with the user's choices known. None when the playlist does not have it now."""
        library, source_id = self._features.library, self._source.state_id

        def find():
            with self._open() as db:
                info = db.info()
                return library.channels(source_id), db.channel(info[0], f'{source_id}-{key}') if info else None

        def found(result, error):
            if error is not None:
                done(None, str(error))
                return
            saved, channel = result
            self._assigned, self._shifts = assigned_in(saved), shifts_in(saved)
            done(channel, '')

        self._features.workers.in_turn(find, found)

    def find_stations(self, text, done):
        self._features.workers.apart(lambda: self._guide.stations(text), done)

    def current_guide(self, channel, done):
        assigned, shifts = self._assigned, self._shifts
        self._features.workers.apart(lambda: self._guide.current(channel, assigned, shifts), done)

    def set_shift(self, channel, shift):
        self.set_guide(channel, self._assigned.get(channel.uuid.partition('-')[2], ''), shift)

    def set_guide(self, channel, station, shift=None):
        features, source_id = self._features, self._source.state_id
        cache = features.host.guide_cache().folder

        def choose():
            features.library.set_guide(source_id, channel, station, self._open, shift)
            self._guide.add_station(station, cache)

        def chosen(_result, error):
            if error is not None:
                features.host.statusbar.showMessage(str(error))
            features.guide_changed(self._source)
            features.guide_ended.emit(source_id)
            if self.changed is not None:
                self.changed()

        features.workers.in_turn(choose, chosen)


def assigned_in(saved):
    return {item.key: item.guide for item in saved if item.guide and not item.state}


def shifts_in(saved):
    return {item.key: item.guide_shift for item in saved if item.guide_shift is not None and not item.state}


class Prepared:
    """A playlist read before it is added."""

    def __init__(self, source, session):
        self.source, self.session = source, session
        # What is being done, for who looks.
        self.words = ''
        self.reading, self.dropped = True, False
        # What it has beside channels, once it was read.
        self.media = None


class DirectFeatures(QObject):
    # What the user saved for the selected playlist is different now.
    changed = pyqtSignal()
    # The guide of the playlist with this state id may be another one now.
    guide_ended = pyqtSignal(str)

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.directory = Path(host.config_dir) / 'iptv'
        self.library = Library(Path(host.config_dir) / 'iptv-library.sqlite3')
        # How far movies and episodes were watched, and corrections to what a playlist's entries are.
        self.media_state = MediaState(Path(host.config_dir) / MEDIA_STATE_FILE)
        self._agreed = {}
        # Every guide this app reads itself, for all playlists.
        self.epg = Epg(Path(host.config_dir) / 'epg.sqlite3')
        self.workers = Workers(self)
        self.guide_log = str(log_dir() / 'guides.log')
        self._guide_state, self._renew = {}, {}
        self.workers.in_turn(lambda: remove_old_files(self.directory))
        # Opens the channels of portals played directly. It needs no server.
        self.portals = PortalHelper()
        self.recordings = DirectRecordings(host, self.library, self.workers, self.directory, self, portals=self.portals)
        self.recordings.changed.connect(self._recordings_changed)
        self.saved = {}
        self.source = None
        self.catalog = None
        self.guide = None
        self.view = None
        self._view_number = 0
        self._show_at = None
        self._guide_stop = None
        self._guide_retry = {}
        # {state id: [who waits]} of guides being updated because the user asked, and the stop of those not shown.
        self._guide_waiting = {}
        self._guide_stops = {}
        self._dialogs = {}
        # {state id: [session, what it is doing, who waits for it]} of playlists being read for TV Sources.
        self._updates = {}
        # {state id: Prepared} of playlists being added.
        self._prepared = {}
        self._visible_timer = QTimer(self)
        self._visible_timer.setSingleShot(True)
        self._visible_timer.timeout.connect(self._read_now_next)
        self._minute = QTimer(self)
        self._minute.timeout.connect(self._every_minute)
        self._minute.start(MINUTE_MS)

    def accounts_changed(self, sources):
        """The direct playlists in use, before any of them is read."""
        self.portals.set_accounts([source.to_dict() for source in sources if source.source_type == 'stalker'])
        if self.portals.has_accounts:
            self.portals.start()

    # The selected playlist

    def source_loaded(self, source, catalog):
        """The window shows a list of ``source``."""
        if self.source is None or self.source.state_id != source.state_id:
            self.source_closed()
        if self.catalog is not None and self.catalog.revision != catalog.revision:
            # What kept the guide from being updated may be over.
            self._guide_retry.clear()
        self.source, self.catalog = source, catalog
        self.guide = self.epg.source(source.state_id)
        if source.source_type != 'm3u':
            source.max_streams = int(catalog.details.get('connections') or 0)
        self._take_account(source, catalog.details)
        self._read_saved()
        self.recordings.refresh()
        self._refresh_guide()
        self.reload_guide_view()

    def _take_account(self, source, details):
        """Keep when a subscription ends, as the provider said with the list. A later answer of its own counts more."""
        expires = float(details.get('expires') or 0)
        if expires and source.account_checked <= source.last_updated and expires != source.expires:
            source.expires, source.account_checked = expires, source.last_updated
            self.host.direct_account_changed()

    def source_closed(self):
        if self._guide_stop is not None:
            self._guide_stop.set()
            self._guide_stop = None
            self._guide_updated(self.source, '')
        self.source = self.catalog = self.guide = self.view = None
        self.saved = {}
        for name in ('saved', 'station'):
            dialog = self._dialogs.pop(name, None)
            if dialog is not None:
                dialog.close()

    def _for_source(self, done):
        """Call ``done`` only while the playlist it was asked for is selected."""
        source = self.source

        def answered(result, error):
            if self.source is not None and source is not None and self.source.state_id == source.state_id:
                done(result, error)

        return answered

    def _read_saved(self):
        source_id = self.source.state_id

        def read(items, error):
            if error is not None:
                self.host.statusbar.showMessage(str(error))
                return
            self.saved = {item.key: item for item in items}
            self.host.direct_choices_changed()
            self.changed.emit()
            self._visible_timer.start(50)
            doubtful = sum(1 for item in items if item.state)
            if doubtful:
                self.host.statusbar.showMessage(
                    'One of your favorites or changed channels is gone from this playlist, or is another channel now.'
                    if doubtful == 1 else
                    f'{doubtful} of your favorites or changed channels are gone from this playlist, or are other channels now.')

        self.workers.in_turn(lambda: self.library.channels(source_id), self._for_source(read))

    def _change(self, work):
        """Change the user's file, then show what it holds."""
        def changed(_result, error):
            if error is not None:
                self.host.statusbar.showMessage(str(error))
        self.workers.in_turn(work, changed)
        self._read_saved()
        self.recordings.refresh()

    # Favourites and saved channels

    def is_favorite(self, channel):
        item = self.saved.get(channel.uuid.partition('-')[2])
        return item is not None and item.favorite and not item.state

    def favorite_keys(self):
        return tuple(sorted(key for key, item in self.saved.items() if item.favorite and not item.state))

    def toggle_favorite(self, channel):
        source_id, catalog, on = self.source.state_id, self.catalog, not self.is_favorite(channel)
        self._change(lambda: self.library.set_favorite(source_id, channel, on, catalog.open))
        self.host.statusbar.showMessage(
            f'{channel.name} is now a favorite.' if on else f'{channel.name} is no longer a favorite.')

    def own(self, channel):
        """The user's ``(name, number)`` for a channel, '' where it has the provider's."""
        item = self.saved.get(channel.uuid.partition('-')[2])
        return (item.own_name, item.own_number) if item is not None else ('', '')

    def rename(self, channel, name):
        source_id, catalog = self.source.state_id, self.catalog
        self._relist(lambda: self.library.set_name(source_id, channel, name, catalog.open))

    def renumber(self, channel, number):
        source_id, catalog = self.source.state_id, self.catalog
        self._relist(lambda: self.library.set_number(source_id, channel, number, catalog.open))

    def use_providers(self, channel):
        source_id, catalog = self.source.state_id, self.catalog

        def forget():
            self.library.set_name(source_id, channel, '', catalog.open)
            self.library.set_number(source_id, channel, '', catalog.open)

        self._relist(forget)

    def _relist(self, work):
        """Change the user's file, then open the saved list again: opening gives it the user's names."""
        def changed(_result, error):
            if error is not None:
                self.host.statusbar.showMessage(str(error))
            else:
                self.host.fetch_channels(keep_place=True, refresh=False)

        self.workers.in_turn(work, self._for_source(changed))

    def replace_saved(self, item, channel):
        catalog = self.catalog
        if item is not None and channel is not None and catalog is not None:
            self._relist(lambda: self.library.replace(item.id, channel, catalog.open))

    def accept_changed(self, item):
        """The user says that the channel its id leads to is the one."""
        catalog = self.catalog
        if item is None or catalog is None:
            return

        def accept():
            with catalog.open() as reader:
                channel = reader.channel(catalog.revision, item.uuid)
            if channel is not None:
                self.library.replace(item.id, channel, catalog.open)

        self._relist(accept)

    def remove_saved(self, item):
        for recording in self.recordings.pending(item.source):
            if recording.channel == item.id:
                self.recordings.cancel(recording.id)
        self._relist(lambda: self.library.remove(item.id))

    def has_recording(self, uuid):
        return any(item.channel_uuid == uuid for item in self.recordings.pending())

    # Guide

    def assigned(self):
        return assigned_in(self.saved.values())

    def shifts(self):
        return shifts_in(self.saved.values())

    def guide_location(self):
        if self.source is None:
            return ''
        chosen = (self.host.config.get('direct_guides') or {}).get(self.source.state_id)
        return chosen or self.catalog.details.get('guide', '')

    def has_guide(self):
        """Whether there is a guide to look at, or one may be found."""
        return self.source is not None and bool(self.guide_location() or self.host.finds_guides())

    def _refresh_guide(self, force=False):
        """Download the guide when it is old or its address changed."""
        location, guide, source = self.guide_location(), self.guide, self.source
        if not self.has_guide() or self._guide_stop is not None or self.workers.closed:
            return
        if not force and self._guide_retry.get((source.state_id, location), 0) > time.monotonic():
            return
        stop = self._guide_stop = threading.Event()
        # Only the playlist's own address is the provider's; its headers are no one else's business.
        headers = source.request_headers if location == self.catalog.details.get('guide') else {}

        online = self._online(source, self.assigned())
        told = self._guide_told(source)

        def refresh():
            if not force and guide.is_fresh(location, headers):
                return False
            problem = guide.refresh(location, headers, stop.is_set, portal_guide=self.portals.write_guide, online=online,
                                    progress=told, log=self.guide_log, name=source.name)
            if problem:
                print(f"Debug: The playlist's own guide could not be read: {problem}")
            return True

        def refreshed(new, error):
            if stop is not self._guide_stop:
                return
            self._guide_stop = None
            if error is not None:
                self._guide_retry[source.state_id, location] = time.monotonic() + GUIDE_RETRY_SECONDS
                self.host.statusbar.showMessage(f'The TV guide could not be updated. {error}')
            elif new:
                self._visible_timer.start(0)
                self.reload_guide_view()
            self._guide_updated(source, str(error) if error is not None else '')

        self.workers.apart(refresh, refreshed)

    def _online(self, source, assigned):
        """What the process that reads guides is told of the online ones, or None when they are not wanted."""
        if not self.host.finds_guides():
            return None
        return {'channels': CatalogChannels(self.directory, source), 'cache': str(self.host.guide_cache().folder),
                'assigned': sorted(assigned.values()), 'policy': policy_of(self.host.config), 'renew': self._renew.pop(source.state_id, '')}

    def _guide_told(self, source):
        """Keeps the last thing an update said it is doing. Called on its thread, and read by the windows."""
        def told(state):
            if isinstance(state, tuple):
                self._guide_state[source.state_id] = state
        self._guide_state.pop(source.state_id, None)
        return told

    def guide_doing(self, source):
        """``(what, bytes done, bytes in all)`` of the update that runs, or None."""
        return self._guide_state.get(source.state_id) if self.guide_updating(source) else None

    def renew_guide(self, source, location, done):
        """Download one online guide again."""
        self._renew[source.state_id] = location
        self.update_guide(source, done)

    def stop_guide(self, source):
        """End an update. What was downloaded whole is kept for the next."""
        if self.guide_updating(source):
            self._stop_guide(source)
            self._guide_updated(source, '')

    # The guide of any playlist, for its page in TV Sources

    def guide_of(self, source):
        return PlaylistGuide(self, source)

    def guide_state(self, source, done):
        """``done(GuideState, problem)``: which of the channels shown have a guide."""
        directory, library, guide = self.directory, self.library, self.epg.source(source.state_id)

        def read():
            playlist = DirectPlaylist(directory, source, False)
            with playlist.open() as db:
                info, details = db.info(), db.details()
            channels = guide.coverage(playlist.open, info[0], assigned_in(library.channels(source.state_id))) if info else []
            return GuideState(channels, guide.info() is None, details.get('guide'))

        self.workers.apart(read, lambda state, error: done(state, str(error) if error is not None else ''))

    def own_address(self, source):
        """The guide the user chose in place of the provider's, or ''."""
        return (self.host.config.get('direct_guides') or {}).get(source.state_id, '')

    def set_own_address(self, source, location):
        guides = self.host.config.setdefault('direct_guides', {})
        if location:
            guides[source.state_id] = location
        else:
            guides.pop(source.state_id, None)
        self.host.save_config()

    def can_find(self, source, state):
        """Whether an update has anywhere to look."""
        return bool(self.own_address(source) or state.location or self.host.finds_guides())

    def set_finds(self, source, on):
        """Look for free guides or not, for every source. Those found go at once when it is turned off."""
        self.host.set_finds_guides(on)
        # One under way still looks, or does not, as was chosen before.
        self._stop_guide(source)
        if not on:
            self.workers.in_turn(self.epg.source(source.state_id).erase, lambda _result, _error: self.guide_changed(source))

    def guide_updating(self, source):
        shown = self.source is not None and self.source.state_id == source.state_id
        return source.state_id in self._guide_stops or shown and self._guide_stop is not None

    def _stop_guide(self, source):
        """Give up an update of the guide. Who waits for it is answered by the next one."""
        stop = self._guide_stops.pop(source.state_id, None)
        if self.source is not None and self.source.state_id == source.state_id and self._guide_stop is not None:
            stop, self._guide_stop = self._guide_stop, None
        if stop is not None:
            stop.set()

    def update_guide(self, source, done):
        """Read a playlist's guide again, whichever is shown. ``done`` gets what went wrong, or ''."""
        self._guide_waiting.setdefault(source.state_id, []).append(done)
        if self.guide_updating(source):
            return
        if self.source is not None and self.source.state_id == source.state_id:
            # After what was asked before it, such as forgetting the old one.
            self.workers.in_turn(lambda: None, self._for_source(lambda _result, _error: self._update_shown_guide()))
            return
        stop = self._guide_stops[source.state_id] = threading.Event()
        own, directory, library, guide = self.own_address(source), self.directory, self.library, self.epg.source(source.state_id)
        finds, portals, told = self.host.finds_guides(), self.portals, self._guide_told(source)
        online_for = self._online

        def update():
            with DirectPlaylist(directory, source, False).open() as db:
                provided = db.details().get('guide', '')
            location = own or provided
            if not (location or finds):
                # What an earlier guide said is no longer wanted.
                guide.erase()
                return
            online = online_for(source, assigned_in(library.channels(source.state_id)))
            guide.refresh(location, {} if own else source.request_headers, stop.is_set,
                          portal_guide=portals.write_guide, online=online, progress=told, log=self.guide_log, name=source.name)

        def updated(_result, error):
            if self._guide_stops.get(source.state_id) is not stop:
                # It was given up, and another may run by now.
                return
            del self._guide_stops[source.state_id]
            self._guide_updated(source, str(error) if error is not None and not stop.is_set() else '')
            self.guide_changed(source)

        self.workers.in_turn(lambda: None, lambda _result, _error: self.workers.apart(update, updated))

    def _update_shown_guide(self):
        source = self.source
        if not self.has_guide():
            def erased(_result, _error):
                self.guide_changed(source)
                self._guide_updated(source, '')

            self.workers.in_turn(self.guide.erase, erased)
            return
        self._refresh_guide(force=True)

    def _guide_updated(self, source, problem):
        for done in self._guide_waiting.pop(source.state_id, ()):
            done(problem)
        self.guide_ended.emit(source.state_id)

    def guide_changed(self, source):
        """Show what a playlist's channels have now, if it is the one shown."""
        if self.source is not None and self.source.state_id == source.state_id:
            self._read_saved()
            self._visible_timer.start(0)
            self.reload_guide_view()

    def _every_minute(self):
        self.host.update_others_when_due()
        if self.source is None:
            return
        self._visible_timer.start(0)
        self._refresh_guide()
        self.host.update_direct_when_due()

    def rows_changed(self):
        """Other rows are in view."""
        if self.source is not None:
            self._visible_timer.start(150)

    def _read_now_next(self):
        if self.guide is None or not self.host._wants_now_next():
            return
        guide, channels = self.guide, self.host.channel_model.cached_channels()
        assigned, shifts = self.assigned(), self.shifts()
        self.workers.apart(lambda: guide.now_next(guide.wanted(channels, assigned, shifts)), self._for_source(self._now_next_read))

    def programme_search(self, catalog):
        """What the list of ``catalog`` finds channels by their programmes with, on its reader's thread."""
        def showing(text, cancelled):
            guide, saved = self.guide, self.saved
            if guide is None or self.catalog is not catalog:
                return ()
            return guide.showing(catalog.open, catalog.revision, text, assigned_in(saved.values()),
                                 shifts_in(saved.values()), cancelled)
        return showing

    def _now_next_read(self, result, error):
        if error is None:
            self.host.show_direct_programmes(result)

    def find_stations(self, text, done):
        guide = self.guide
        self.workers.apart(lambda: guide.stations(text) if guide else [], self._for_source(done))

    def current_guide(self, channel, done):
        """``done((name of its guide channel, minutes of shift), error)``."""
        guide, assigned, shifts = self.guide, self.assigned(), self.shifts()
        self.workers.apart(lambda: guide.current(channel, assigned, shifts), self._for_source(done))

    def set_shift(self, channel, shift):
        """Show the programmes of the guide it has now ``shift`` minutes later."""
        self.set_guide(channel, self.assigned().get(channel.uuid.partition('-')[2], ''), shift)

    def set_guide(self, channel, station, shift=None):
        source_id, guide, cache = self.source.state_id, self.guide, self.host.guide_cache().folder
        catalog = self.catalog
        self._change(lambda: self.library.set_guide(source_id, channel, station, catalog.open, shift))

        def added(_result, error):
            if error is not None:
                self.host.statusbar.showMessage(str(error))
            self._visible_timer.start(0)
            self.reload_guide_view()

        self.workers.apart(lambda: guide.add_station(station, cache), self._for_source(added))

    def choose_guide(self, channel):
        if not self.has_guide():
            self.host.statusbar.showMessage('This playlist has no TV guide. Add one in TV Sources.')
            return
        self._show('station', ChooseStationDialog(self, channel, self.host))

    def show_guide(self, channel=None):
        """Open the guide window at a channel once its channels are known."""
        if self.catalog is None:
            self.host.statusbar.showMessage('Waiting for the playlist to open.')
            return
        if not self.has_guide():
            self.host.statusbar.showMessage('This playlist has no TV guide. Add one in TV Sources.')
            return
        self._show_at = channel
        self.reload_guide_view(opening=True)

    def reload_guide_view(self, opening=False):
        """Read which channels the guide window shows. Without that window there is nothing to do."""
        window = getattr(self.host, '_guide', None)
        # Not whether it is on screen: the app can be in the tray with the guide open.
        shown_now = window is not None and self.host.guide_is_shown()
        if self.catalog is None or not (opening or shown_now):
            self.view = self.view if shown_now else None
            return
        self._view_number += 1
        number, guide, catalog, source = self._view_number, self.guide, self.catalog, self.source
        group, assigned, shifts = self.host._selected_group(), self.assigned(), self.shifts()
        anchor = self._show_at.uuid if self._show_at is not None else ''

        def read():
            channels = guide.channels(catalog.open, catalog.revision, group, assigned, anchor, MAX_CHANNELS)
            return channels, guide.wanted(channels, assigned, shifts)

        def shown(result, error):
            if number != self._view_number:
                return
            if error is not None:
                self.host.statusbar.showMessage(f'The TV guide could not be read. {error}')
                return
            channels, wanted = result
            # The number makes the guide window read the programmes of a new choice of channels.
            self.view = GuideView(self, f'direct:{source.state_id}#{number}', channels, wanted)
            if opening:
                at, self._show_at = self._show_at, None
                if not channels and self._guide_stop is not None:
                    self.host.statusbar.showMessage('The TV guide is being downloaded…')
                elif not channels:
                    self.host.statusbar.showMessage('The TV guide has nothing for these channels.')
                self.host.open_guide_window(at if at is not None and at in channels else None)
            else:
                self.host._guide_channels_changed()

        self.workers.apart(read, self._for_source(shown))

    # Recordings

    def _recordings_changed(self):
        window = getattr(self.host, '_guide', None)
        if window is not None and self.view is not None:
            window.refresh_states()
        self.host.recordings_pane.refresh()
        self.host._sync_awake()

    def file_name(self, item, channel, when):
        return recording_file_name(item.title, channel.name, when, self.host.recording_format())

    def record(self, channel, title, start, stop, source=None, padding=(0, 0)):
        """Plan a recording, once the user knows of others at that time."""
        source = source or self.source
        beside = self.recordings.busiest(source.state_id, start, stop)
        if source.max_streams and len(beside) >= source.max_streams:
            names = ', '.join(item.title for item in beside)
            if QMessageBox.question(
                    self.host, 'Too Many Recordings',
                    f'{busy_message(source.max_streams)} {names} is recorded at the same time. Record {title} anyway?'
            ) != QMessageBox.StandardButton.Yes:
                return

        def added(_item, error):
            self.host.statusbar.showMessage(
                str(error) if error is not None else
                f'Recording {title}.' if start <= time.time() else f'{title} will be recorded.')
            if error is None and self.source is not None and self.source.state_id == source.state_id:
                self._read_saved()

        self.recordings.add(source, channel, title, int(start), int(stop), added, padding)

    def plan_recording(self):
        channel = self.host.selected_channel()
        if self.source is None or channel is None or not channel.uuid.startswith(self.source.state_id + '-'):
            self.host.statusbar.showMessage('Please select a channel to record')
            return
        source = self.source
        dialog = PlanRecordingDialog(channel, self.host)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.record(channel, *dialog.values(), source=source)

    # TV Sources, for any playlist

    def summary(self, source, done):
        """``done({'channels': …, 'expires': …})`` from the saved list, without asking the provider."""
        directory = self.directory

        def read():
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                shown = db.shown_size(info[0]) if info else 0
                return {'channels': shown, 'skipped': db.skipped(), 'all': info[1] if info else 0, 'expires': float(db.details().get('expires') or 0)}

        self.workers.apart(read, lambda found, error: done(found if error is None else {'channels': 0}))

    def content(self, source, done):
        """``done(dict or None)``: what the saved list has beside channels, its groups and its corrections."""
        directory, state = self.directory, self.media_state

        def read():
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                if not info:
                    return None
                wanted = tuple(section for section, on in ((MOVIES, source.movies), (SERIES, source.series)) if on)
                media = db.media.summary(wanted)
                names = {name for _key, name, _size in db.groups(info[0])}
                for section in (MOVIES, SERIES):
                    shown = media.section(section)
                    if shown.shown:
                        names |= {name for _key, name, _size in db.media.groups(section, shown.revision)}
            rules = state.committed(source.state_id)
            return {'media': media, 'groups': sorted(names, key=str.casefold), 'rules': dict(rules.groups),
                    'revision': info[0]}

        self.workers.apart(read, lambda found, error: done(found if error is None else None))

    def group_preview(self, source, name, done):
        """``done(Affected or None, problem)``: what is in a group of the saved list, and the user's choices among it."""
        directory, library, source_id = self.directory, self.library, source.state_id

        def read():
            favorites = [channel.key for channel in library.channels(source_id) if channel.favorite]
            now = time.time()
            planned = [recording.channel_uuid.partition('-')[2] for recording in library.recordings()
                       if recording.source == source_id and recording.ends > now]
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                return affected_by_group(db, info[0], name, favorites, planned) if info else None

        self.workers.apart(read, lambda found, error: done(found if error is None else None,
                                                           str(error) if error is not None else ''))

    def correct_group(self, source, name, kind, done):
        """Treat the group ``name`` as ``kind`` ('live', 'movie', 'episode', or None for what the playlist says)
        and read the playlist again with that. ``done`` gets what went wrong, or ''."""
        directory, state = self.directory, self.media_state

        def stage():
            rules = state.committed(source.state_id)
            groups = dict(rules.groups)
            if kind is None:
                groups.pop(name, None)
            else:
                groups[name] = kind
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
            # A part that the correction empties is what the user asked for.
            return state.stage(source.state_id, list(rules.entries), list(groups.items())), info[0] if info else ''

        def staged(result, error):
            if error is not None:
                done(str(error))
                return
            rules, revision = result
            self.agree(source, accept=revision, staged=rules)
            self.update_source(source, done)

        self.workers.in_turn(stage, staged)

    def correct_entry(self, source, key, section, kind, done):
        """Treat one entry as ``kind`` and read the playlist again with that. ``key`` is a channel's key, or with
        ``section`` that of a movie or an episode. ``done`` gets what went wrong, or ''."""
        directory, state = self.directory, self.media_state

        def stage():
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                under = entry_rule_key(db, info[0], key, section) if info else ''
            if not under:
                raise PlaylistError('It is no longer in the list.')
            rules = state.committed(source.state_id)
            entries = dict(rules.entries)
            entries[under] = kind
            return state.stage(source.state_id, list(entries.items()), list(rules.groups)), info[0]

        def staged(result, error):
            if error is not None:
                done(str(error))
                return
            rules, revision = result
            self.agree(source, accept=revision, staged=rules)
            self.update_source(source, done)

        self.workers.in_turn(stage, staged)

    def list_channels(self, source, done):
        """``done(channels, problem)`` with all in the saved list, also those left out."""
        directory = self.directory

        def read():
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                return db.listing(info[0]) if info else []

        self.workers.apart(read, lambda found, error: done(found or [], str(error) if error is not None else ''))

    def choose_channels(self, source, listed, kept, done):
        """Show only the channels with the keys ``kept`` of ``listed``. ``done`` gets what went wrong, or ''."""
        directory, library, source_id = self.directory, self.library, source.state_id

        def choose():
            choice = library.choose(source_id, listed, kept)
            with DirectPlaylist(directory, source, False).open() as db:
                info = db.info()
                if info:
                    db.hide(info[0], choice)

        def chosen(_result, error):
            if error is None and self.host._direct_source() is source:
                self.host.fetch_channels(keep_place=True, refresh=False)
            done(str(error) if error is not None else '')

        self.workers.in_turn(choose, chosen)

    def guide_words(self, source, provided):
        """Where the guide of a playlist comes from. ``provided`` is the ``location`` of its ``GuideState``."""
        if self.own_address(source):
            return 'This source uses a guide of your own.'
        if provided is None:
            return 'This source uses the guide of its provider, if there is one.'
        return 'Program guide comes from your IPTV provider.' if provided else 'Your IPTV provider has no program guide.'

    def updating(self, source):
        """What an update of the playlist is doing, or ''."""
        if source.state_id in self._updates:
            return self._updates[source.state_id][1] or 'Updating…'
        shown = self.host._direct_source()
        reading = shown is not None and shown.state_id == source.state_id and self.host._channel_fetch is not None
        return 'Updating…' if reading else ''

    def update_source(self, source, done):
        """Read a playlist again, whichever is shown. ``done`` gets what went wrong, or ''."""
        if self.updating(source):
            return
        session = DirectSession(self.directory, source, True, None, self.library, self.portals,
                                self.media_context(source=source))
        update = self._updates[source.state_id] = [session, '', done]

        def progress(message):
            update[1] = message

        def updated(_loaded, error):
            if self._updates.get(source.state_id) is not update:
                return
            del self._updates[source.state_id]
            session.close()
            if error is None:
                source.last_updated = time.time()
                self._take_account(source, _loaded.details)
                self.host.direct_source_updated(source)
            done('' if error is None or isinstance(error, SourceClosed) else str(error))

        self.workers.apart(lambda: session.load(progress), updated)

    # A playlist that is being added

    def prepare(self, source, done):
        """Read a new playlist, to choose its channels before it is added. ``done(listed, skipped, problem)``.

        Returns a ``Prepared``. ``add_prepared`` or ``drop_prepared`` follows.
        """
        session = DirectSession(self.directory, source, True, None, self.library, self.portals,
                                self.media_context(source=source))
        prepared = self._prepared[source.state_id] = Prepared(source, session)
        directory = self.directory

        def progress(words):
            prepared.words = words

        def read():
            loaded = session.load(progress)
            media = loaded.media
            if source.source_type == 'xc' and source_info(source).supports(Capability.ON_DEMAND):
                # An account is asked for each by itself. One that fails is read again when its view is opened.
                for section, on in ((MOVIES, source.movies), (SERIES, source.series)):
                    if on and not session.closed:
                        try:
                            media = session.refresh_media(section, progress)
                        except PlaylistError as error:
                            print(f'Debug: A part of the account was not read: {type(error).__name__}')
            with DirectPlaylist(directory, source, False).open() as db:
                return (loaded, media), db.listing(loaded.revision, lambda: session.closed), db.skipped()

        def ready(result, error):
            prepared.reading = False
            if prepared.dropped:
                self._forget_prepared(prepared)
                return
            if error is not None:
                done([], (0, []), str(error))
                return
            (loaded, prepared.media), listed, skipped = result
            source.last_updated = time.time()
            self._take_account(source, loaded.details)
            done(listed, skipped, '')

        self.workers.apart(read, ready)
        return prepared

    def add_prepared(self, prepared, listed, kept, done):
        """Add the playlist with only the channels ``kept``. ``done`` gets what went wrong, or ''."""
        source = prepared.source

        def chosen(problem):
            if not problem:
                self._prepared.pop(source.state_id, None)
                prepared.session.close()
                self.host.open_direct_playlist(source, read=True)
            done(problem)

        if len(kept) == len(listed):
            chosen('')
        else:
            self.choose_channels(source, listed, kept, chosen)

    def drop_prepared(self, prepared):
        """The playlist is not added after all: nothing of it stays."""
        if self._prepared.pop(prepared.source.state_id, None) is None:
            return
        prepared.dropped = True
        prepared.session.close()
        if not prepared.reading:
            self._forget_prepared(prepared)

    def _forget_prepared(self, prepared):
        directory, library, source = self.directory, self.library, prepared.source

        def forget():
            library.forget(source.state_id)
            DirectPlaylist(directory, source, False).forget()

        self.workers.in_turn(forget)

    def stop_update(self, source):
        update = self._updates.get(source.state_id)
        if update is not None:
            update[0].close()
        elif self.updating(source):
            self.host.stop_direct_update()

    # Windows

    def _show(self, name, dialog):
        old = self._dialogs.pop(name, None)
        if old is not None:
            old.close()
        self._dialogs[name] = dialog
        dialog.setModal(False)
        dialog.finished.connect(lambda _result: self._dialogs.get(name) is dialog and self._dialogs.pop(name))
        dialog.finished.connect(dialog.deleteLater)
        dialog.show()

    def show_saved(self):
        if self.source is not None:
            self._show('saved', SavedChannelsDialog(self, self.host))

    def save_edit(self, source, new):
        """Take the name, address and login of ``new``. Returns whether it is read from somewhere else now."""
        moved = (new.location, new.request_headers) != (source.location, source.request_headers)
        for name in ('name', 'location', 'request_headers'):
            setattr(source, name, getattr(new, name))
        # What is being read is from the old address or with the old login.
        update = self._updates.pop(source.state_id, None) if moved else None
        if update is not None:
            update[0].close()
        self.host.direct_source_edited(source, moved)
        if update is not None:
            # The main window reads the one it shows by itself.
            self.update_source(source, update[2])
        return moved

    # The end

    def save_progress(self, item, position, duration, generation, sequence, watched=False):
        """Write down where a movie or an episode is, in turn with the other changes to the user's files."""
        state = self.media_state

        def write():
            state.save(item, position, duration, generation, sequence, watched)

        self.workers.in_turn(write)

    def progress_of(self, item, done):
        """``done(Progress or None, error)``: how far ``item`` was watched."""
        state = self.media_state
        self.workers.in_turn(lambda: state.get(item.source_id, item.kind, item.key), done)

    def media_context(self, staged=None, accept='', source=None):
        """What a session needs to read a source's movies and series.

        With ``source``, what the user agreed to for its next reading is used, once.
        """
        agreed = self._agreed.pop(source.state_id, None) if source is not None else None
        if agreed is not None:
            staged, accept = agreed
        return MediaContext(self.media_state, staged, accept)

    def agree(self, source, accept='', staged=None):
        """For the next reading of ``source``: the saved revision the user agreed to replace although a part
        of it becomes empty, and corrections to read it with."""
        self._agreed[source.state_id] = (staged, accept)

    def remove_source(self, source):
        """Forget a playlist, its choices and its guide. Recorded files stay."""
        update = self._updates.pop(source.state_id, None)
        if update is not None:
            update[0].close()
        stop = self._guide_stops.pop(source.state_id, None)
        if stop is not None:
            stop.set()
        self._guide_waiting.pop(source.state_id, None)
        self.recordings.remove_source(source.state_id)
        (self.host.config.get('direct_guides') or {}).pop(source.state_id, None)
        if self.source is not None and self.source.state_id == source.state_id:
            self.source_closed()
        directory, media_state = self.directory, self.media_state

        def forget():
            self.library.forget(source.state_id)
            # First, so that a position still on its way is refused from here on.
            media_state.forget(source.state_id)
            self.epg.source(source.state_id).erase()
            DirectPlaylist(directory, source, False).forget()

        def forgotten(_result, error):
            if error is not None:
                self.host.statusbar.showMessage(f'Could not clear the playlist cache: {error}')

        self.workers.in_turn(forget, forgotten)

    def shutdown(self):
        self._minute.stop()
        self._visible_timer.stop()
        self.recordings.shutdown()
        for session, _words, _done in self._updates.values():
            session.close()
        for prepared in self._prepared.values():
            prepared.session.close()
        for stop in self._guide_stops.values():
            stop.set()
        self._guide_waiting.clear()
        self.source_closed()
        for dialog in list(self._dialogs.values()):
            dialog.close()
        self.portals.stop()
        self.workers.close()
