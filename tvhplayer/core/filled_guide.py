"""Programmes from ``Epg`` for the channels a TVHeadend server has none for. No Qt imports.

The server is on another computer, where TVHplayer cannot load a guide into it,
so it knows nothing of these programmes. They have negative numbers, which no
server uses, and are recorded by channel and time. What the server itself has
always wins.
"""

import re
import time
from dataclasses import dataclass, replace
from typing import List, Tuple

from .channel_info import NowNext, channel_key

_ESCAPED = re.compile(r'\\(.)')
_UUID = re.compile(r'[0-9a-f]{32}')


def is_filled(event) -> bool:
    """Whether a programme is one the server does not know."""
    return event is not None and (event.event_id or 0) < 0


def record_programme(backend, channel, event):
    """Have the server record a programme, whichever guide it is from."""
    if is_filled(event):
        return backend.create_dvr_entry(channel, event.start, event.stop, title=event.title or channel.name,
                                        description=event.description or '')
    return backend.create_dvr_entry_by_event(event.event_id)


def entry_of(event, channel, entries):
    """The running or planned recording of a filled programme."""
    return next((entry for entry in entries or [] if entry.category() in ('recording', 'upcoming')
                 and abs(int(entry.start or 0) - event.start) <= 60 and entry.matches_channel(channel)), None)


def server_channel_key(channel) -> str:
    """How the file of guides knows a server's channel. '' for one without a UUID, from an old server."""
    uuid = str(channel.uuid or '').lower()
    return uuid if _UUID.fullmatch(uuid) else ''


@dataclass
class ServerChannels:
    """A server's channels without a guide, for the process that finds one. Only names and groups leave here."""

    rows: List[Tuple[str, str, str]]

    def lists(self, size=10000):
        for start in range(0, len(self.rows), size):
            yield [(bytes.fromhex(key), name, '', '', group) for key, name, group in self.rows[start:start + size]]


def without_programmes(channels, now_events) -> list:
    """The channels that none of ``now_events`` is on."""
    has = {str(event.channel_uuid) for event in now_events}
    names = {event.channel_name for event in now_events if not event.channel_uuid}
    return [channel for channel in channels if str(channel.uuid) not in has and channel.name not in names]


def channels_without_guide(channels, tags, now_events) -> ServerChannels:
    """``now_events`` is what the server has on now. A channel with nothing on has no guide, or a hole in it."""
    groups = {}
    for tag in tags:
        for ident in (tag.uuid, str(tag.htsp_id) if tag.htsp_id is not None else ''):
            if ident:
                groups[ident] = tag.name
    return ServerChannels([
        (server_channel_key(channel), channel.name,
         next((groups[str(ident)] for ident in channel.tag_ids if str(ident) in groups), ''))
        for channel in without_programmes(channels, now_events) if channel.enabled and server_channel_key(channel)])


class FilledBackend:
    """A server connection that also answers from ``guide`` for the channels bound there."""

    def __init__(self, backend, guide, channels):
        self._backend, self._guide, self._channels = backend, guide, channels
        self._all = None

    def __getattr__(self, name):
        return getattr(self._backend, name)

    def _programmes(self, query, channels):
        if channels is self._channels:
            # Asked for once per connection: the guide window reads many hours over one.
            self._all = wanted = self._all or self._guide.wanted(channels)
        else:
            wanted = self._guide.wanted(channels)
        if not wanted.stations:
            return []
        start = query.ends_after or int(time.time())
        if query.title:
            text = _ESCAPED.sub(r'\1', query.title)
            return self._guide.search(wanted, text, start, query.starts_before, query.limit or 200)
        stop = query.starts_before or start + (60 if query.mode == 'now' else 7 * 24 * 3600)
        return self._guide.events(wanted, start, stop)

    def query_epg(self, query):
        events = self._backend.query_epg(query)
        if query.offset or query.content_type is not None:
            # Later pages of the server's own, or types of programme, which these guides do not have.
            return events
        channels = self._channels
        if query.channel is not None:
            channels = [channel for channel in channels if channel_key(channel) == channel_key(query.channel)]
        elif query.channel_tag is not None:
            tag = query.channel_tag
            idents = {str(ident) for ident in (tag.uuid, tag.htsp_id) if ident not in (None, '')}
            members = {str(ident) for ident in tag.member_ids or ()}
            channels = [channel for channel in channels if idents & {str(ident) for ident in channel.tag_ids}
                        or {str(channel.uuid), str(channel.htsp_id)} & members]
        has = {str(event.channel_uuid) for event in events}
        filled = [replace(event, event_id=-1 - event.event_id) for event in self._programmes(query, channels)
                  if event.channel_uuid not in has]
        if query.channel is not None and query.limit:
            filled = filled[:query.limit]
        return events + filled

    def get_epg(self, channel, limit=24):
        from .models import EpgQuery

        return self.query_epg(EpgQuery(channel=channel, limit=limit))

    def _fill(self, found, channels):
        missing = [channel for channel in channels
                   if (entry := found.get(channel_key(channel))) is None or entry.now is None and entry.next is None]
        for key, entry in self._guide.now_next(self._guide.wanted(missing)).items():
            found[key] = NowNext(*(event and replace(event, event_id=-1 - event.event_id)
                                   for event in (entry.now, entry.next)))
        return found

    def get_now_next(self, channels):
        return self._fill(self._backend.get_now_next(channels), channels)

    def get_now_next_live(self, channels):
        return self._fill(self._backend.get_now_next_live(channels), channels)
