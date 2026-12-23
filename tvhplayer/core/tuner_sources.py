"""The antennas, cables and dishes set up on a server: what they are, their tuners, and changing them. No Qt imports.

Each is a DVB network on the server. An antenna or cable tuner takes its
networks itself. A satellite tuner takes them on the ports of its dish:

* a Linux DVB tuner has one dish setup below it, whose type says which switch
  is used and whose ``network…`` settings are the switch's ports;
* a SAT>IP tuner has a number of positions, each a node below it with its own
  ``networks``.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from .errors import TvhError
from .tuner_setup import (
    FREQ_CHANNELS,
    FREQ_EMPTY,
    FREQ_SCANNING,
    FREQ_SKIPPED,
    FREQ_WAITING,
    NETWORKS,
    RESULT_OK,
    RESULT_PARTIAL,
    frequency_label,
    frequency_state,
    network_name,
)
from .tuners import Tuner, read_tuners

AERIAL, CABLE, SATELLITE = 'aerial', 'cable', 'satellite'
SIGNALS = (AERIAL, CABLE, SATELLITE)
SIGNAL_WORDS = {AERIAL: 'Antenna', CABLE: 'Cable', SATELLITE: 'Satellite'}
SIGNAL_OF = {
    'DVB-T': AERIAL, 'ATSC-T': AERIAL, 'ISDB-T': AERIAL,
    'DVB-C': CABLE, 'ATSC-C': CABLE,
    'DVB-S': SATELLITE,
}
# How the server's names for network devices start.
NETWORK_DEVICES = ('satip', 'tvhdhomerun')
KIND_OF_CLASS = {network_class: kind for kind, (network_class, _table) in NETWORKS.items()}
# Ports of a switch -> the Linux dish setup with that many (linuxdvb_satconf.c).
SWITCHES = ((1, 'simple'), (2, '2port'), (4, '4port'))
PORT_FIELD = re.compile(r'^network(s|_[a-d]{1,2})$')
GENERIC = '--Generic--'
DISH_BY_HAND = "This tuner's dish was set up on the server by hand. Add the satellite there."


# Places and satellites ----------------------------------------------------

@dataclass(frozen=True)
class Place:
    """Somewhere to receive TV: a transmitter or region, or a satellite."""

    kind: str
    # Every scan table for it; satellites at one position have a table each.
    keys: Tuple[str, ...]
    country: str
    code: str
    label: str
    # What the server's network is called.
    network: str


def _words(name: str) -> str:
    """``CrystalPalace`` as ``Crystal Palace``."""
    name = re.sub(r'(?<=[a-zäöüßéè])(?=[A-Z])', ' ', name)
    return ' '.join(name.replace('_', ' ').replace('-', ' ').split())


# Scan tables that are not a place, whose names on the server say nothing to the user.
TABLE_WORDS = {
    'auto-Default': 'All frequencies',
    'auto-With167kHzOffsets': 'All frequencies (slower, finds more)',
}


def region_words(name: str) -> str:
    """A scan table's name in words: ``uk-CrystalPalace`` as ``Crystal Palace``."""
    if name in TABLE_WORDS:
        return TABLE_WORDS[name]
    _code, dash, rest = name.partition('-')
    if not dash or len(_code) > 4:
        rest = name
    if rest == 'All':
        return 'Whole country'
    return _words(rest) or name


def satellite_position(label: str) -> Optional[Tuple[float, str]]:
    """``(28.2, 'E')`` and the rest from ``> 28.2E:Astra-2``, or None."""
    found = re.match(r'^[<>]?\s*(\d+(?:\.\d+)?)([EW]):(.*)$', label.strip())
    return (float(found[1]), found[2]) if found else None


def _satellite_family(label: str) -> str:
    name = label.split(':', 1)[-1]
    name = re.sub(r'^hot-?bird', 'Hotbird', name, flags=re.IGNORECASE)
    return _words(re.sub(r'-?\d.*$', '', name)) or _words(name)


def _satellites(rows) -> List[Place]:
    positions: Dict[tuple, list] = {}
    places = []
    for key, label in rows:
        position = satellite_position(label)
        if position is None:
            places.append(Place('DVB-S', (key,), '', '', label, network_name('DVB-S', label)))
            continue
        positions.setdefault(position, []).append((key, _satellite_family(label)))
    for (degrees, side), found in positions.items():
        families = list(dict.fromkeys(family for _key, family in found if family))
        label = f"{' / '.join(families[:2])} {degrees:g}°{side}".strip()
        keys = tuple(dict.fromkeys(key for key, _family in found))
        places.append(Place('DVB-S', keys, '', '', label, f'DVB-S {label}'))
    return sorted(places, key=lambda place: place.label.casefold())


def places(kind: str, rows: Iterable[Tuple[str, str]]) -> List[Place]:
    """The scan tables of ``scan_regions`` as places with readable names."""
    if kind == 'DVB-S':
        return _satellites(rows)
    found = []
    for key, label in rows:
        country, _colon, name = label.partition(':')
        name = name.strip() or label
        parts = key.split('/')
        code = parts[1].lower() if len(parts) > 2 else ''
        found.append(Place(kind, (key,), '' if country == GENERIC else country.strip(), code,
                           region_words(name), network_name(kind, label)))
    return found


# Tuners by the device they are in -----------------------------------------

@dataclass
class Device:
    """A stick, card or network box with one or more tuners."""

    uuid: str
    name: str
    tuners: List[Tuner] = field(default_factory=list)
    on_network: bool = False
    # Of a network device, where the server says it.
    address: str = ''

    def of(self, signal: str) -> List[Tuner]:
        return [tuner for tuner in self.tuners if SIGNAL_OF.get(tuner.kind) == signal]

    def detail(self, signal: str) -> str:
        signals = [name for name in SIGNALS if self.of(name)]
        if len(signals) > 1 and not self.on_network:
            words = [SIGNAL_WORDS[name].lower() for name in signals]
            return ' or '.join(words).capitalize()
        count = len(self.of(signal))
        text = '1 tuner' if count == 1 else f'{count} tuners'
        if not self.on_network:
            return text
        return f'{text} on your network, {self.address}' if self.address else f'{text} on your network'


def device_name(tuner: Tuner) -> str:
    """What the device of a tuner is called, without the path or address the server puts with it."""
    hardware = (tuner.hardware or '').strip()
    if tuner.device_class.startswith(NETWORK_DEVICES):
        found = re.match(r'^HDHomeRun\((\w+)\)', hardware)
        return f'HDHomeRun {found[1]}' if found else hardware.rpartition(' - ')[0] or hardware or tuner.name
    # Such as "/dev/dvb/adapter0 [Sony CXD2880 #0]".
    found = re.match(r'^/\S+ \[(.+)\]$', hardware)
    if found:
        return found[1]
    # Only a path, or nothing: the tuner says what it is.
    return tuner.name.partition(' : ')[0] if not hardware or hardware.startswith('/') else hardware


def without_numbers(names: List[str]) -> List[str]:
    """The names, without the server's number at the end where there is only one of that name."""
    bare = [re.sub(r' #\d+$', '', name) for name in names]
    return [short if bare.count(short) == 1 else name for name, short in zip(names, bare)]


def device_address(tuner: Tuner) -> str:
    """The address of the network device a tuner is in, or ''."""
    if not tuner.device_class.startswith(NETWORK_DEVICES):
        return ''
    name, _dash, address = (tuner.hardware or '').strip().rpartition(' - ')
    return address if name else ''


def devices(tuners: Iterable[Tuner]) -> List[Device]:
    """The tuners TVHplayer can set up, by device, in the server's order."""
    found: Dict[str, Device] = {}
    for tuner in tuners:
        if tuner.kind not in SIGNAL_OF:
            continue
        key = tuner.device or tuner.uuid
        device = found.get(key)
        if device is None:
            device = found[key] = Device(
                key, device_name(tuner), on_network=tuner.device_class.startswith(NETWORK_DEVICES),
                address=device_address(tuner))
        device.tuners.append(tuner)
    for device, name in zip(found.values(), without_numbers([device.name for device in found.values()])):
        device.name = name
    return list(found.values())


# Which networks a tuner receives ------------------------------------------

@dataclass
class _Port:
    node: str
    field: str
    networks: List[str]


def _params(node) -> dict:
    return {param.get('id'): param.get('value') for param in node.get('params') or [] if isinstance(param, dict)}


def _ports_of(node) -> List[_Port]:
    params = _params(node)
    return [_Port(node['uuid'], name, [net for net in params.get(name) or [] if isinstance(net, str)])
            for name in sorted(params) if PORT_FIELD.match(name or '')]


def dish_ports(admin, tuner: Tuner) -> List[_Port]:
    """The places a satellite tuner takes networks, first port first."""
    found = []
    children = [node for node in admin.hardware_tree(tuner.uuid) if isinstance(node, dict) and node.get('uuid')]
    children.sort(key=lambda node: _params(node).get('position') or 0)
    for node in children:
        ports = _ports_of(node)
        if not ports and not node.get('leaf'):
            for child in admin.hardware_tree(node['uuid']):
                if isinstance(child, dict) and child.get('uuid'):
                    ports += _ports_of(child)
        found += ports
    return found


def tuner_networks(admin, tuner: Tuner) -> List[str]:
    if tuner.kind != 'DVB-S':
        return list(tuner.networks)
    return list(dict.fromkeys(net for port in dish_ports(admin, tuner) for net in port.networks))


def _save_ports(admin, ports: List[_Port]) -> None:
    nodes: Dict[str, dict] = {}
    for port in ports:
        nodes.setdefault(port.node, {'uuid': port.node, 'enabled': True})[port.field] = port.networks
    _save_each(admin, nodes.values())


def _save_each(admin, nodes) -> None:
    """One node a request: the server skips a node of another kind than the first in a list, without an error."""
    for node in nodes:
        admin.save([node])


def assign_networks(admin, tuner: Tuner, networks: List[str]) -> None:
    """Have the tuner receive ``networks`` too. For a dish, one for each position, the first position first.

    '' leaves a position as it is.
    """
    on = {'uuid': tuner.uuid, 'enabled': True}
    if tuner.kind != 'DVB-S':
        admin.save([dict(on, networks=list(dict.fromkeys(net for net in [*tuner.networks, *networks] if net)))])
        return
    ports = dish_ports(admin, tuner)
    if len(ports) < len(networks):
        old = [port.networks for port in ports]
        settings = _tuner_settings(admin, tuner)
        if 'positions' in settings:
            admin.save([dict(on, positions=len(networks))])
        elif settings.get('satconf') in {name for _count, name in SWITCHES}:
            # A new type is a new dish setup, so what the old one received is given to it again.
            admin.save([dict(on, satconf=next(name for count, name in SWITCHES if count >= len(networks)))])
        else:
            raise TvhError(DISH_BY_HAND)
        ports = dish_ports(admin, tuner)
        if len(ports) < len(networks):
            raise TvhError(DISH_BY_HAND)
        for port, before in zip(ports, old):
            port.networks = list(dict.fromkeys([*before, *port.networks]))
    for port, network in zip(ports, networks):
        if network and network not in port.networks:
            port.networks = [*port.networks, network]
    _save_each(admin, [on])
    _save_ports(admin, ports)


def unassign_network(admin, tuner: Tuner, network: str) -> None:
    if tuner.kind != 'DVB-S':
        admin.save([{'uuid': tuner.uuid, 'networks': [net for net in tuner.networks if net != network]}])
        return
    ports = [port for port in dish_ports(admin, tuner) if network in port.networks]
    for port in ports:
        port.networks = [net for net in port.networks if net != network]
    if ports:
        _save_ports(admin, ports)


def _tuner_settings(admin, tuner: Tuner) -> dict:
    entries = admin.request('api/idnode/load', params={'uuid': tuner.uuid}).get('entries') or []
    return _params(entries[0]) if entries else {}


# Making, changing and removing them ---------------------------------------

@dataclass
class Prepared:
    """The networks to scan, and those of them that were made for it."""

    networks: List[str]
    made: List[str]


def place_of(name: str, remembered: str = '') -> str:
    """The network name of a source's place. ``remembered`` is that of one the user gave another name."""
    # As this app names them: a scan table's region, or a satellite with its position.
    ours = re.match(r'^(DVB|ATSC|ISDB)-[TCS] ([a-z]{2,4}-\S|.*\d°[EW]$)', name)
    return name if ours else remembered


def _present(admin, chosen: List[Place], remembered: Dict[str, str]) -> Dict[str, str]:
    """``{network name: uuid}`` of the places the server has already, whatever the user called them.

    Of several copies, the one with the most channels, then one with a tuner.
    """
    names = {place.network for place in chosen}
    called = {}
    rows = []
    for row in admin.list_networks():
        name = row.get('networkname') or ''
        name = place_of(name, remembered.get(row.get('uuid'), '')) or name
        if row.get('uuid') and name in names:
            called[row['uuid']] = name
            rows.append(row)
    if not rows:
        return {}
    classes = admin.node_classes([row['uuid'] for row in rows])
    used = {net for tuner in read_tuners(admin) for net in tuner_networks(admin, tuner)}
    rows.sort(key=lambda row: (int(row.get('num_chn') or 0), row['uuid'] in used))
    wanted = {(place.network, NETWORKS[place.kind][0]) for place in chosen}
    return {called[row['uuid']]: row['uuid'] for row in rows
            if (called[row['uuid']], classes.get(row['uuid'])) in wanted}


def prepare_networks(admin, chosen: List[Place], tuners: Iterable[Tuner],
                     remembered: Optional[Dict[str, str]] = None) -> Prepared:
    """Scan the places with the tuners. One the server has already is scanned again, not made twice.

    ``remembered`` are the places of the networks the user gave another name, by uuid.
    """
    tuners = [tuner for tuner in tuners if tuner.kind == chosen[0].kind]
    present = _present(admin, chosen, remembered or {})
    if not present:
        made = create_networks(admin, chosen, tuners)
        return Prepared(made, made)
    missing = [place for place in chosen if place.network not in present]
    made = create_networks(admin, missing, []) if missing else []
    try:
        new = iter(made)
        networks = [present.get(place.network) or next(new) for place in chosen]
        for tuner in tuners:
            has = tuner_networks(admin, tuner)
            # A dish that receives a satellite already keeps it where it is.
            wanted = ['' if network in has else network for network in networks]
            if any(wanted):
                assign_networks(admin, tuner, wanted)
        for network in networks:
            if network not in made:
                admin.scan_network(network)
    except Exception:
        try:
            _delete_networks(admin, made)
        except TvhError:
            pass  # The first problem is the one to report.
        raise
    return Prepared(list(dict.fromkeys(networks)), made)


def create_networks(admin, chosen: List[Place], tuners: Iterable[Tuner]) -> List[str]:
    """Make a network for each place, give them to the tuners, and start the scan.

    Several places are the positions of one dish. When a step fails, the
    networks made so far are deleted again.
    """
    tuners = [tuner for tuner in tuners if tuner.kind == chosen[0].kind]
    made = []
    try:
        for place in chosen:
            network_class, _table = NETWORKS[place.kind]
            data = admin.request('api/mpegts/network/create', data={'class': network_class, 'conf': json.dumps({
                'networkname': place.network, 'scanfile': place.keys[0]})})
            uuid = data.get('uuid') if isinstance(data, dict) else ''
            if not uuid:
                raise TvhError('The server did not create the network')
            made.append(uuid)
            for key in place.keys[1:]:
                # Each table set adds its frequencies to those there.
                admin.save([{'uuid': uuid, 'scanfile': key}])
        for tuner in tuners:
            assign_networks(admin, tuner, made)
        for uuid in made:
            admin.scan_network(uuid)
    except Exception:
        try:
            _delete_networks(admin, made)
        except TvhError:
            pass  # The first problem is the one to report.
        raise
    return made


def copy_tuners(admin, network: str, place: Place) -> str:
    """A new network for ``place``, on the port of each tuner that has ``network``. Returns its uuid."""
    users = [tuner for tuner in read_tuners(admin) if network in tuner_networks(admin, tuner)]
    if not users:
        raise TvhError('No tuner assigned to this source. Choose one with Tuners first.')
    made = create_networks(admin, [place], [])[0]
    try:
        for tuner in users:
            if tuner.kind != 'DVB-S':
                assign_networks(admin, tuner, [made])
                continue
            ports = [port for port in dish_ports(admin, tuner) if network in port.networks]
            for port in ports:
                port.networks = [*port.networks, made]
            _save_ports(admin, ports)
        admin.scan_network(made)
    except Exception:
        try:
            _delete_networks(admin, [made])
        except TvhError:
            pass
        raise
    return made


def set_devices(admin, network: str, signal: str, on: Iterable[Device], off: Iterable[Device]) -> None:
    """Give the network to every tuner of the devices ``on``, and take it from those ``off``."""
    kind = KIND_OF_CLASS.get(admin.node_classes([network]).get(network) or '')
    # A dish added later has the satellite where the others have it.
    position = _position(admin, network) if kind == 'DVB-S' else 0
    for device in on:
        for tuner in device.of(signal):
            if tuner.kind == kind and network not in tuner_networks(admin, tuner):
                assign_networks(admin, tuner, [''] * position + [network])
    for device in off:
        for tuner in device.of(signal):
            if network in tuner_networks(admin, tuner):
                unassign_network(admin, tuner, network)


def _position(admin, network: str) -> int:
    for tuner in read_tuners(admin):
        if tuner.kind == 'DVB-S':
            for index, port in enumerate(dish_ports(admin, tuner)):
                if network in port.networks:
                    return index
    return 0


def _delete_networks(admin, networks: List[str]) -> None:
    """Take the networks from every dish, then delete them.

    A SAT>IP dish keeps pointing at a network that was deleted, and the
    server then reads freed memory.
    """
    if not networks:
        return
    if any(KIND_OF_CLASS.get(name or '') == 'DVB-S' for name in admin.node_classes(networks).values()):
        for tuner in read_tuners(admin):
            if tuner.kind == 'DVB-S':
                for network in networks:
                    unassign_network(admin, tuner, network)
    admin.delete(networks)


def remove_networks(admin, networks: Iterable[str]) -> None:
    """Delete the networks, and the channels that have nothing else to play."""
    networks = [uuid for uuid in networks if uuid]
    if not networks:
        return
    muxes = [mux['uuid'] for network in networks for mux in admin.list_muxes(network) if mux.get('uuid')]
    services = {}
    if muxes:
        services = {row['uuid']: row for row in admin.list_services(muxes) if row.get('uuid')}
    mapped = {channel for row in services.values() for channel in row.get('channel') or []}
    gone = []
    if mapped:
        gone = [row['uuid'] for row in admin.list_channels(['services'])
                if row.get('uuid') in mapped and set(row.get('services') or []) <= set(services)]
    admin.delete(gone)
    _delete_networks(admin, networks)


# What a server has --------------------------------------------------------

@dataclass
class TunerSource:
    uuid: str
    name: str
    signal: str
    channels: int = 0
    scanning: bool = False
    devices: List[Device] = field(default_factory=list)
    tuners: int = 0
    new_devices: List[Device] = field(default_factory=list)
    # How it is broadcast, such as DVB-T.
    kind: str = ''
    # What the server's network for its place is called, also when the user gave it a name; '' when not known.
    place: str = ''

    def usual_name(self) -> str:
        """The name it has without one of the user's, or '' when its place is not known."""
        return source_name(self.place, self.kind) if self.place else ''

    def words(self) -> str:
        """The line under its name."""
        channels = '1 channel' if self.channels == 1 else f'{self.channels:,} channels'
        if not self.channels:
            channels = 'No channels yet'
        tuners = 'no tuner' if not self.tuners else '1 tuner' if self.tuners == 1 else f'{self.tuners} tuners'
        text = f'{channels}, {tuners}'
        if self.scanning:
            return f'{text}. Scanning…'
        if self.new_devices:
            return f'{text}. New tuner found'
        return text


@dataclass
class OtherSource:
    """Channels set up on the server some other way, such as in its web interface."""

    uuid: str
    name: str
    channels: int = 0
    # Streams found so far, whether or not they are channels.
    streams: int = 0
    iptv: bool = True
    # The playlist the server reads by itself, or '' when it reads none.
    address: str = ''
    enabled: bool = True
    # What it is, such as Playlist.
    kind: str = ''


@dataclass
class Stream:
    """A stream that works and is no channel yet."""

    uuid: str
    name: str
    group: str = ''


def unused_streams(admin, network: str) -> List[Stream]:
    muxes = {mux['uuid']: mux for mux in admin.list_muxes(network) if mux.get('uuid')}
    found = []
    for service in admin.list_services(muxes):
        mux = muxes.get(service.get('multiplex_uuid')) or {}
        if not service.get('uuid') or service.get('channel') \
                or int(mux.get('scan_result') or 0) not in (RESULT_OK, RESULT_PARTIAL):
            continue
        # As the server names the channel.
        name = mux.get('iptv_sname') or service.get('svcname') or 'Channel'
        found.append(Stream(service['uuid'], name, (mux.get('iptv_tags') or '').split('\n')[0]))
    return sorted(found, key=lambda stream: stream.name.casefold())


@dataclass
class SourceSettings:
    """The settings of a source by the server's names, and the choices of those with a fixed set."""

    values: Dict[str, object]
    choices: Dict[str, List[Tuple[object, str]]] = field(default_factory=dict)


def source_settings(admin, network: str) -> SourceSettings:
    entries = admin.request('api/idnode/load', params={'uuid': network}).get('entries') or []
    if not entries:
        raise TvhError('The source is no longer on the server')
    found = SourceSettings({})
    for param in entries[0].get('params') or []:
        key = param.get('id')
        if not key or param.get('rdonly') or param.get('noui'):
            continue
        found.values[key] = param.get('value')
        choices = param.get('enum')
        if isinstance(choices, dict) and choices.get('uri'):
            # The server lists long ones separately.
            data = admin.request(f"api/{choices['uri']}", params={'enum': 1})
            choices = data.get('entries') if isinstance(data, dict) else None
        if isinstance(choices, list):
            found.choices[key] = [(item['key'], str(item.get('val', item['key']))) if isinstance(item, dict)
                                  else (item, str(item)) for item in choices]
    return found


def change_source(admin, network: str, changes: dict) -> List[str]:
    """Save these settings of a source. With a new ``url`` the server reads its playlist from there.

    Returns the channels it had before a new address, for ``drop_empty_channels``.
    """
    before = _channels_of(admin, network) if changes.get('url') else []
    admin.save([dict(changes, uuid=network)])
    return before


def _channels_of(admin, network: str) -> List[str]:
    muxes = [mux['uuid'] for mux in admin.list_muxes(network) if mux.get('uuid')]
    return list(dict.fromkeys(channel for row in admin.list_services(muxes) for channel in row.get('channel') or []))


def drop_empty_channels(admin, channels: Iterable[str], wait: float = 30, poll: float = 2) -> int:
    """Delete those of ``channels`` whose stream leaves with the old playlist.

    The server reads the new one in its own time, all at once, and keeps the
    channel of a stream that is gone, without a name and with nothing to play.
    """
    channels = set(channels)
    deadline = time.monotonic() + wait
    while channels:
        empty = [row['uuid'] for row in admin.list_channels(['services'])
                 if row.get('uuid') in channels and not row.get('services')]
        if empty:
            admin.delete(empty)
            return len(empty)
        if time.monotonic() >= deadline:
            break
        time.sleep(poll)
    return 0


@dataclass
class ServerSources:
    tuners: List[TunerSource] = field(default_factory=list)
    others: List[OtherSource] = field(default_factory=list)


def _other_kind(node_class: str) -> str:
    """``Playlist`` or ``IPTV``, or for a broadcast TVHplayer does not set up its name, such as ``ISDB-C``."""
    if node_class == 'iptv_auto_network':
        return 'Playlist'
    prefix, found, rest = node_class.partition('dvb_network_')
    return rest.replace('_', '-').upper() if found and not prefix else 'IPTV'


def source_name(network: str, kind: str) -> str:
    """``DVB-T uk-CrystalPalace`` as ``Antenna, Crystal Palace``; a name given by hand as it is."""
    signal = SIGNAL_WORDS[SIGNAL_OF[kind]]
    prefix = f'{kind} '
    if not network.startswith(prefix):
        return network or signal
    rest = network[len(prefix):].strip()
    if kind == 'DVB-S':
        return f'{signal}, {rest}'
    if re.match(r'^[a-z]{2,4}-', rest):
        if rest in TABLE_WORDS:
            # Every frequency: there is no place to name.
            return signal
        words = region_words(rest)
        if rest.endswith('-All'):
            # Not the name of a place.
            words = words[:1].lower() + words[1:]
        return f'{signal}, {words}'
    return network


def read_sources(admin, playlist_networks: Iterable[str] = (), known: Iterable[str] = (),
                 remembered: Optional[Dict[str, str]] = None) -> ServerSources:
    """The server's networks, apart from the playlists' own.

    ``known`` are the devices the user has seen and decided on: one of them
    without a network is not new. ``remembered`` is as for ``prepare_networks``.
    """
    remembered = remembered or {}
    mine = set(playlist_networks)
    rows = [row for row in admin.list_networks() if row.get('uuid') and row['uuid'] not in mine]
    classes = admin.node_classes([row['uuid'] for row in rows])
    found = ServerSources()
    receives: Dict[str, List[str]] = {}
    boxes: List[Device] = []
    if any(classes.get(row['uuid']) in KIND_OF_CLASS for row in rows):
        boxes = devices(read_tuners(admin))
        receives = {tuner.uuid: tuner_networks(admin, tuner) for box in boxes for tuner in box.tuners}
    known = set(known)
    for row in rows:
        uuid, name = row['uuid'], row.get('networkname') or ''
        channels = int(row.get('num_chn') or 0)
        kind = KIND_OF_CLASS.get(classes.get(uuid) or '')
        if kind is None:
            address = admin.mux_state(uuid).get('url') if classes.get(uuid) == 'iptv_auto_network' else ''
            found.others.append(OtherSource(
                uuid, name, channels, int(row.get('num_svc') or 0), 'max_streams' in row, address or '',
                bool(row.get('enabled', True)), _other_kind(classes.get(uuid) or '')))
            continue
        signal = SIGNAL_OF[kind]
        used = [box for box in boxes if any(uuid in receives[tuner.uuid] for tuner in box.tuners)]
        new = [box for box in boxes if box.uuid not in known
               and any(tuner.kind == kind for tuner in box.tuners)
               and not any(receives[tuner.uuid] for tuner in box.tuners)]
        found.tuners.append(TunerSource(
            uuid, source_name(name, kind), signal, channels, bool(int(row.get('scanq_length') or 0)), used,
            sum(1 for box in used for tuner in box.tuners if uuid in receives[tuner.uuid]), new, kind,
            place_of(name, remembered.get(uuid, ''))))
    found.tuners.sort(key=lambda source: source.name.casefold())
    found.others.sort(key=lambda source: source.name.casefold())
    return found


def scan_results(admin, network: str) -> List[Tuple[str, str]]:
    """``(frequency, what was received)`` for each of the network's frequencies, in order."""
    muxes = sorted(admin.list_muxes(network), key=lambda mux: int(mux.get('frequency') or 0))
    results = []
    for mux in muxes:
        state = frequency_state(mux, None)
        count = int(mux.get('num_svc') or 0)
        words = {
            FREQ_CHANNELS: '1 service' if count == 1 else f'{count} services',
            FREQ_EMPTY: 'No services',
            FREQ_SCANNING: 'Scanning…',
            FREQ_WAITING: 'Not scanned yet',
            FREQ_SKIPPED: 'Skipped',
        }.get(state, 'No signal')
        results.append((re.sub(r'(?<=\d)(?=MHz)', ' ', frequency_label(mux)), words))
    return results
