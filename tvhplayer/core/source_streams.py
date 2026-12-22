"""The streams of an IPTV source entered by hand on the server, and their channels. No Qt imports.

A stream is a mux with the address. Once the server has received it, it has
a service, and a channel plays that. A mux, a service and a channel are nodes
of different kinds, so each is saved in a request of its own: in one, the
server skips those unlike the first.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List

from .errors import TvhError
from .tuner_setup import RESULT_NONE, RESULT_OK, RESULT_PARTIAL, SCAN_IDLE, follow_new_channels, map_services

# A stream that plays answers within seconds; the server gives up on one after a while.
CHECK_SECONDS = 60
CHANNEL_SECONDS = 30


@dataclass
class SourceStream:
    uuid: str
    name: str
    address: str
    # The channel that plays it, or ''.
    channel: str = ''
    number: str = ''
    services: List[str] = field(default_factory=list)
    # None before the server has tried it.
    works: object = None


def _works(mux: dict):
    result = int(mux.get('scan_result') or 0)
    return None if result == RESULT_NONE else result in (RESULT_OK, RESULT_PARTIAL)


def _number(value) -> str:
    try:
        return f'{float(value):g}' if float(value) else ''
    except (TypeError, ValueError):
        return ''


def read_streams(admin, network: str) -> List[SourceStream]:
    muxes = [mux for mux in admin.list_muxes(network) if mux.get('uuid')]
    services = {}
    for row in admin.list_services([mux['uuid'] for mux in muxes]):
        services.setdefault(row.get('multiplex_uuid'), []).append(row)
    channels = {row['uuid']: row for row in admin.list_channels(['name', 'number', 'services']) if row.get('uuid')}
    found = []
    for mux in muxes:
        rows = services.get(mux['uuid'], [])
        channel = next((channels[uuid] for row in rows for uuid in row.get('channel') or [] if uuid in channels), {})
        found.append(SourceStream(
            mux['uuid'], channel.get('name') or mux.get('iptv_sname') or mux.get('name') or 'Stream',
            mux.get('iptv_url') or '', channel.get('uuid') or '', _number(channel.get('number')),
            [row['uuid'] for row in rows if row.get('uuid')], _works(mux)))
    return sorted(found, key=lambda stream: stream.name.casefold())


def _check(admin, uuid: str, wait: float, poll: float):
    """Have the server try the stream. True or False for whether it played, None when it is still at it."""
    admin.scan_muxes([uuid])
    deadline = time.monotonic() + wait
    while True:
        time.sleep(poll)
        mux = admin.mux_state(uuid)
        if not mux:
            raise TvhError('The stream is no longer on the server')
        if int(mux.get('scan_state') or 0) == SCAN_IDLE and _works(mux) is not None:
            return _works(mux)
        if time.monotonic() >= deadline:
            return None


def make_channel(admin, network: str, stream: SourceStream, wait: float = CHANNEL_SECONDS, poll: float = 1) -> str:
    """A channel for the stream. Returns its uuid, or '' when the server made none."""
    services = [row['uuid'] for row in admin.list_services([stream.uuid]) if row.get('uuid')]
    if not services:
        return ''
    map_services(admin, services)
    deadline = time.monotonic() + wait
    while True:
        made, _waiting = follow_new_channels(admin, network, services, set())
        if made:
            return next(uuid for row in admin.list_services([stream.uuid]) for uuid in row.get('channel') or [])
        if time.monotonic() >= deadline:
            return ''
        time.sleep(poll)


def _save_channel(admin, uuid: str, name: str, number: str) -> None:
    # A name taken from the stream would come back on the next scan.
    admin.save([{'uuid': uuid, 'name': name, 'autoname': False, 'number': number or '0'}])


def save_stream(admin, network: str, stream: SourceStream, name: str, number: str, address: str,
                wait: float = CHECK_SECONDS, poll: float = 1):
    """Change a stream and its channel. With a new address, returns what ``_check`` says of it; else True."""
    changes = {'uuid': stream.uuid, 'iptv_sname': name}
    if address != stream.address:
        changes['iptv_url'] = address
    admin.save([changes])
    if stream.channel:
        _save_channel(admin, stream.channel, name, number)
    if address == stream.address:
        return True
    played = _check(admin, stream.uuid, wait, poll)
    if played and stream.channel:
        # The new stream can come with a service of its own, which the channel must play too.
        services = [row['uuid'] for row in admin.list_services([stream.uuid]) if row.get('uuid')]
        if set(services) - set(stream.services):
            admin.save([{'uuid': stream.channel, 'services': services}])
    return played


def add_stream(admin, network: str, name: str, number: str, address: str,
               wait: float = CHECK_SECONDS, poll: float = 1):
    """Add a stream, and a channel for it once the server could play it. Returns whether it could."""
    uuid = admin.create_mux(network, {
        'enabled': 1, 'iptv_url': address, 'iptv_sname': name, 'iptv_muxname': name,
        # Reading a guide from the stream would open it again and again.
        'epg': 0,
    })
    played = _check(admin, uuid, wait, poll)
    if played:
        channel = make_channel(admin, network, SourceStream(uuid, name, address), poll=poll)
        if not channel:
            raise TvhError('The server made no channel of the stream')
        _save_channel(admin, channel, name, number)
    return played


def remove_stream(admin, stream: SourceStream) -> None:
    """Delete the stream, and its channel unless that has something else to play."""
    services = set(stream.services)
    gone = [row['uuid'] for row in admin.list_channels(['services'])
            if row.get('uuid') and row.get('services') and set(row['services']) <= services]
    admin.delete(gone)
    admin.delete([stream.uuid])
