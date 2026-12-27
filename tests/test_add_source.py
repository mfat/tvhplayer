"""Tuner sources: what is done on the server, and the windows for it."""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

from builds import needs_servers

needs_servers()

from tvhplayer import add_source, source_pages, sources_panel
from tvhplayer.core import source_streams
from tvhplayer.core.errors import TvhError
from tvhplayer.core.tuner_sources import (
    Device,
    TunerSource,
    change_source,
    copy_tuners,
    create_networks,
    device_name,
    devices,
    dish_ports,
    drop_empty_channels,
    place_of,
    places,
    prepare_networks,
    read_sources,
    remove_networks,
    scan_results,
    set_devices,
    source_name,
    unused_streams,
)
from tvhplayer.core.tuners import Tuner, read_tuners
from tvhplayer import direct_source_page, source_widgets, two_line_list
from tvhplayer import server_guide_dialogs, server_playlists, server_source_pages, server_sources, server_tuners
from builds import patch_all

SERVER = {'name': 'Living Room', 'url': 'http://tv.lan:9981'}
OTHER = {'name': 'Office', 'url': 'http://office.lan:9981'}
TABLES = {
    'dvbt': [('dvbt/uk/dvb-t_uk-CrystalPalac', 'United Kingdom: uk-CrystalPalace'),
             ('dvbt/uk/dvb-t_uk-WinterHil', 'United Kingdom: uk-WinterHill'),
             ('dvbt/de/dvb-t_de-Al', 'Germany: de-All'),
             ('dvbt/ke/dvb-t_ke-Nairob', 'ke: ke-Nairobi'),
             ('dvbt/auto/dvb-t_auto-Defaul', '--Generic--: auto-Default')],
    'dvbc': [('dvbc/de/dvb-c_de-Berli', 'Germany: de-Berlin')],
    'dvbs': [('dvbs/geo/dvb-s_> 28.2E:Astra-', '> 28.2E:Astra-2'), ('dvbs/geo/dvb-s_> 13.0E:Hot-Bird-1', '> 13.0E:Hot-Bird-13'),
             ('dvbs/geo/dvb-s_> 13.0E:Hotbird-1', '> 13.0E:Hotbird-13'), ('dvbs/geo/dvb-s_<  5.0W:Eutelsat-5', '<  5.0W:Eutelsat-5-West-')],
}


class Tvh:
    """A Tvheadend with tuners. It keeps nodes as the real one does, with its habit in ``save``."""

    def __init__(self):
        self.nodes, self.children = {}, {'root': []}
        self.muxes, self.services, self.channels = [], [], []
        self.log, self.scanned = [], []
        self.refuse = None
        self.count = 0

    def __call__(self, _server):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass

    def add(self, uuid, node_class, text, parent='root', **params):
        self.nodes[uuid] = {'class': node_class, 'text': text, **params}
        self.children.setdefault(parent, []).append(uuid)
        self.children.setdefault(uuid, [])

    def stick(self, name, *kinds):
        self.add(name, 'linuxdvb_adapter', name)
        for kind in kinds:
            uuid = f'{name}-{kind}'
            self.add(uuid, f'linuxdvb_frontend_{kind}', f'{name} {kind}', name, enabled=False, networks=[])
            if kind == 'dvbs':
                self.nodes[uuid] = {'class': 'linuxdvb_frontend_dvbs', 'text': uuid, 'enabled': False, 'satconf': ''}
                self._satconf(uuid, 'simple')

    def _satconf(self, tuner, kind):
        fields = {'simple': ['networks'], '2port': ['network_a', 'network_b'],
                  '4port': ['network_aa', 'network_ab', 'network_ba', 'network_bb']}[kind]
        self.count += 1
        self.children[tuner] = []
        self.nodes[tuner]['satconf'] = kind
        self.add(f'dish{self.count}', 'linuxdvb_satconf', 'Dish', tuner, **{name: [] for name in fields})

    def satip(self, name, positions=1):
        self.add(name, 'satip_client', name)
        uuid = f'{name}-dvbs'
        self.add(uuid, 'satip_frontend_dvbs', uuid, name, enabled=False, positions=0)
        self._positions(uuid, positions)

    def _positions(self, tuner, count):
        for index in range(len(self.children[tuner]), count):
            self.add(f'{tuner}-{index}', 'satip_satconf', 'Position', tuner, networks=[], position=index + 1)
        self.nodes[tuner]['positions'] = count

    def request(self, path, data=None, params=None):
        self.log.append(path)
        if self.refuse and path.startswith(self.refuse):
            raise TvhError('refused')
        if path == 'api/dvb/scanfile/list':
            return {'entries': [{'key': key, 'val': label} for key, label in TABLES[params['type']]]}
        if path == 'api/mpegts/network/create':
            self.count += 1
            uuid = f'net{self.count}'
            self.nodes[uuid] = dict(json.loads(data['conf']), **{'class': data['class']})
            return {'uuid': uuid}
        if path == 'api/idnode/load':
            node = self.nodes.get(params['uuid'])
            if node is None:
                return {'entries': []}
            return {'entries': [{'params': [dict({'id': key, 'value': value}, **({'enum': self.enums[key]} if key in self.enums else {}))
                                            for key, value in node.items()]}]}
        if path == 'api/intlconv/charsets':
            return {'entries': [{'key': 'UTF-8', 'val': 'UTF-8'}]}
        if path == 'api/service/streams':
            return {'streams': [{'type': 'H264'}]}
        if path == 'api/service/mapper/save':
            for uuid in json.loads(data['node'])['services']:
                self.channel(uuid, uuid)
        return {}

    def channel(self, uuid, *services):
        self.channels.append({'uuid': f'ch-{uuid}', 'services': list(services)})
        for service in self.services:
            if service['uuid'] in services:
                service.setdefault('channel', []).append(f'ch-{uuid}')

    def hardware_tree(self, uuid='root'):
        return [{'uuid': child, 'class': self.nodes[child]['class'], 'text': self.nodes[child]['text'],
                 'leaf': int(not self.children[child]),
                 'params': [{'id': key, 'value': value} for key, value in self.nodes[child].items()]}
                for child in self.children.get(uuid, [])]

    def save(self, nodes):
        # The real server looks up all nodes of one request among those like the first.
        rows = {row['uuid']: row for row in [*self.muxes, *self.channels]}
        if nodes[0]['uuid'] in rows:
            for node in nodes:
                rows[node['uuid']].update(node)
            return
        first = self.nodes[nodes[0]['uuid']]['class']
        for node in nodes:
            target = self.nodes[node['uuid']]
            if target['class'] != first:
                continue
            satconf, positions = node.get('satconf'), node.get('positions')
            if satconf and satconf != target.get('satconf'):
                self._satconf(node['uuid'], satconf)
            elif positions:
                self._positions(node['uuid'], positions)
            target.update({key: value for key, value in node.items() if key != 'uuid'})

    def delete(self, uuids):
        self.log.append(('delete', *uuids))
        for uuid in uuids:
            users = [name for name, node in self.nodes.items() if 'satconf' in node['class']
                     and any(uuid in (value if isinstance(value, list) else []) for value in node.values())]
            assert not users, 'a dish still points at the network'
            self.nodes.pop(uuid, None)
            self.muxes = [mux for mux in self.muxes if mux['network_uuid'] != uuid]
            self.channels = [channel for channel in self.channels if channel['uuid'] != uuid]
            self.muxes = [mux for mux in self.muxes if mux['uuid'] != uuid]

    def scan_network(self, uuid):
        if self.refuse == 'scan':
            raise TvhError('refused')
        self.scanned.append(uuid)

    def list_networks(self):
        return [{'uuid': uuid, 'enabled': node.get('enabled', True), 'networkname': node['networkname'],
                 'num_chn': len({channel for service in self.services for channel in service.get('channel') or []
                                 if any(mux['uuid'] == service['multiplex_uuid'] and mux['network_uuid'] == uuid
                                        for mux in self.muxes)}),
                 'num_svc': sum(service['multiplex_uuid'].startswith(f'{uuid}-') for service in self.services),
                 'scanq_length': 0, **({'max_streams': 0} if node['class'].startswith('iptv_') else {})}
                for uuid, node in self.nodes.items() if 'networkname' in node]

    def node_classes(self, uuids):
        return {uuid: self.nodes[uuid]['class'] for uuid in uuids if uuid in self.nodes}

    def mux_state(self, uuid):
        return self.nodes.get(uuid) or next((mux for mux in self.muxes if mux['uuid'] == uuid), {})

    # Choices of settings, by name.
    enums = {}
    # Addresses that play. The server gives a stream it could play a service.
    plays = ()

    def create_mux(self, network, conf):
        self.count += 1
        uuid = f'mux{self.count}'
        self.muxes.append(dict(conf, uuid=uuid, network_uuid=network, scan_state=0, scan_result=0))
        return uuid

    def scan_muxes(self, uuids):
        for mux in self.muxes:
            if mux['uuid'] in uuids:
                works = mux['iptv_url'] in self.plays
                mux.update(scan_state=0, scan_result=1 if works else 2)
                service = f"{mux['uuid']}-{mux['iptv_url']}"
                if works and not any(row['uuid'] == service for row in self.services):
                    self.services.append({'uuid': service, 'multiplex_uuid': mux['uuid'], 'svcname': 'Service01'})

    def list_muxes(self, uuid, fields=None):
        return [mux for mux in self.muxes if mux['network_uuid'] == uuid]

    def list_services(self, muxes, fields=None, network_uuid=''):
        return [service for service in self.services if service['multiplex_uuid'] in set(muxes)]

    def list_channels(self, fields=None):
        return self.channels

    # What a scan finds.
    def found(self, network, services=2, result=1):
        self.muxes.append({'uuid': f'{network}-m', 'network_uuid': network, 'name': '490MHz', 'frequency': 490000000,
                           'scan_state': 0, 'scan_result': result, 'num_svc': services})
        for index in range(services):
            self.services.append({'uuid': f'{network}-s{index}', 'multiplex_uuid': f'{network}-m', 'svcname': f'S{index}'})

    def ports(self, tuner):
        return [port.networks for port in dish_ports(self, next(t for t in read_tuners(self) if t.uuid == tuner))]


def _place(kind, label):
    table = {'DVB-T': 'dvbt', 'DVB-S': 'dvbs', 'DVB-C': 'dvbc'}[kind]
    return next(place for place in places(kind, TABLES[table]) if place.label == label)


# On the server ------------------------------------------------------------------

def test_places_have_readable_names():
    found = places('DVB-T', TABLES['dvbt'])
    assert [(place.country, place.label) for place in found] == [
        ('United Kingdom', 'Crystal Palace'), ('United Kingdom', 'Winter Hill'), ('Germany', 'Whole country'),
        ('ke', 'Nairobi'), ('', 'All frequencies')]
    assert found[0].network == 'DVB-T uk-CrystalPalace'
    dishes = places('DVB-S', TABLES['dvbs'])
    assert [place.label for place in dishes] == ['Astra 28.2°E', 'Eutelsat 5°W', 'Hotbird 13°E']
    # Both lists for one position are scanned.
    assert len(dishes[2].keys) == 2


def test_source_names():
    assert source_name('DVB-T uk-CrystalPalace', 'DVB-T') == 'Antenna, Crystal Palace'
    assert source_name('DVB-S Astra 28.2°E', 'DVB-S') == 'Satellite, Astra 28.2°E'
    assert source_name('DVB-C de-Berlin', 'DVB-C') == 'Cable, Berlin'
    assert source_name('DVB-T auto-Default', 'DVB-T') == 'Antenna'
    assert source_name('DVB-T de-All', 'DVB-T') == 'Antenna, whole country'
    assert source_name('My roof', 'DVB-T') == 'My roof'
    assert source_name('', 'DVB-T') == 'Antenna'


def test_an_aerial_network_goes_to_each_tuner_and_keeps_theirs():
    tvh = Tvh()
    tvh.stick('usb', 'dvbt', 'dvbc')
    tvh.nodes['usb-dvbt']['networks'] = ['old']
    [net] = create_networks(tvh, [_place('DVB-T', 'Crystal Palace')], read_tuners(tvh))
    assert tvh.nodes['usb-dvbt']['networks'] == ['old', net] and tvh.nodes['usb-dvbt']['enabled']
    # The cable half of the stick is left alone.
    assert tvh.nodes['usb-dvbc']['networks'] == [] and tvh.scanned == [net]


@pytest.mark.parametrize('labels', [['Astra 28.2°E'], ['Astra 28.2°E', 'Hotbird 13°E'],
                                    ['Astra 28.2°E', 'Hotbird 13°E', 'Eutelsat 5°W']])
def test_each_satellite_goes_to_its_port_of_the_switch(labels):
    # In one request with the tuner, the server skipped the dish without a word, so no satellite was ever received.
    tvh = Tvh()
    tvh.stick('card', 'dvbs')
    made = create_networks(tvh, [_place('DVB-S', label) for label in labels], read_tuners(tvh))
    assert tvh.nodes['card-dvbs']['satconf'] == {1: 'simple', 2: '2port', 3: '4port'}[len(labels)]
    assert [port for port in tvh.ports('card-dvbs') if port] == [[net] for net in made]


def test_a_larger_switch_keeps_what_the_dish_received():
    tvh = Tvh()
    tvh.stick('card', 'dvbs')
    [first] = create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E')], read_tuners(tvh))
    two = create_networks(tvh, [_place('DVB-S', 'Hotbird 13°E'), _place('DVB-S', 'Eutelsat 5°W')], read_tuners(tvh))
    assert tvh.ports('card-dvbs') == [[first, two[0]], [two[1]]]
    # One satellite more does not take the switch away.
    create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E')], read_tuners(tvh))
    assert tvh.nodes['card-dvbs']['satconf'] == '2port'


def test_a_network_dish_gets_more_positions_and_a_later_tuner_the_same_one():
    tvh = Tvh()
    tvh.satip('box')
    tvh.satip('box2', positions=2)
    first = [tuner for tuner in read_tuners(tvh) if tuner.device == 'box']
    made = create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E'), _place('DVB-S', 'Hotbird 13°E')], first)
    assert tvh.ports('box-dvbs') == [[made[0]], [made[1]]]
    second = [device for device in devices(read_tuners(tvh)) if device.uuid == 'box2']
    set_devices(tvh, made[1], 'satellite', second, [])
    assert tvh.ports('box2-dvbs') == [[], [made[1]]]
    set_devices(tvh, made[1], 'satellite', [], second)
    assert tvh.ports('box2-dvbs') == [[], []]


def test_a_dish_set_up_by_hand_is_not_touched():
    tvh = Tvh()
    tvh.stick('card', 'dvbs')
    tvh.nodes['card-dvbs']['satconf'] = 'en50494'
    with pytest.raises(TvhError, match='by hand'):
        create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E'), _place('DVB-S', 'Hotbird 13°E')], read_tuners(tvh))
    assert tvh.list_networks() == []


def test_a_setup_that_fails_leaves_no_network():
    tvh = Tvh()
    tvh.satip('box')
    tvh.refuse = 'scan'
    with pytest.raises(TvhError, match='refused'):
        create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E')], read_tuners(tvh))
    assert tvh.list_networks() == [] and tvh.ports('box-dvbs') == [[]]


def test_removing_a_source_keeps_channels_that_have_another_one():
    tvh = Tvh()
    tvh.satip('box')
    tvh.stick('usb', 'dvbt')
    [sat] = create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E')], read_tuners(tvh))
    [antenna] = create_networks(tvh, [_place('DVB-T', 'Crystal Palace')], read_tuners(tvh))
    tvh.found(sat)
    tvh.found(antenna, services=1)
    tvh.channel('sat', f'{sat}-s0')
    tvh.channel('both', f'{sat}-s1', f'{antenna}-s0')
    remove_networks(tvh, [sat])
    assert [channel['uuid'] for channel in tvh.channels] == ['ch-both']
    assert [row['uuid'] for row in tvh.list_networks()] == [antenna]


def test_another_place_uses_the_same_tuners_and_port():
    tvh = Tvh()
    tvh.satip('box', positions=2)
    made = create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E'), _place('DVB-S', 'Hotbird 13°E')], read_tuners(tvh))
    new = copy_tuners(tvh, made[1], _place('DVB-S', 'Eutelsat 5°W'))
    assert tvh.ports('box-dvbs') == [[made[0]], [made[1], new]]
    remove_networks(tvh, [made[0]])
    with pytest.raises(TvhError, match='No tuner'):
        copy_tuners(tvh, 'gone', _place('DVB-S', 'Eutelsat 5°W'))


def test_reading_a_servers_sources():
    tvh = Tvh()
    tvh.stick('usb', 'dvbt', 'dvbc')
    [net] = create_networks(tvh, [_place('DVB-T', 'Crystal Palace')], read_tuners(tvh))
    tvh.found(net)
    tvh.channel('a', f'{net}-s0')
    tvh.nodes['mine'] = {'class': 'iptv_network', 'networkname': 'Provider TV'}
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Cameras'}
    found = read_sources(tvh, ['mine'])
    [source] = found.tuners
    assert (source.name, source.words()) == ('Antenna, Crystal Palace', '1 channel, 1 tuner')
    assert [other.name for other in found.others] == ['Cameras']
    tvh.stick('usb 2', 'dvbt')
    [source] = read_sources(tvh).tuners
    assert source.words() == '1 channel, 1 tuner. New tuner found'
    # Seen and left out by the user, it is not new any more.
    [source] = read_sources(tvh, known=['usb 2']).tuners
    assert source.words() == '1 channel, 1 tuner'
    assert scan_results(tvh, net) == [('490 MHz', '2 services')]


def test_devices_say_what_they_are():
    tvh = Tvh()
    tvh.stick('usb', 'dvbt', 'dvbc')
    tvh.add('hdhr', 'tvhdhomerun_client', 'HDHomeRun(1240C1F5) - 192.168.8.148')
    for index in range(4):
        tvh.add(f'h{index}', 'tvhdhomerun_frontend_dvbt', f'T{index}', 'hdhr', networks=[])
    usb, box = devices(read_tuners(tvh))
    assert usb.detail('aerial') == 'Antenna or cable'
    assert (box.name, box.detail('aerial')) == ('HDHomeRun 1240C1F5', '4 tuners on your network, 192.168.8.148')


# The windows ----------------------------------------------------------------------

class Host(QWidget):
    builtin = None

    def __init__(self, *servers):
        super().__init__()
        self.targets = list(servers)
        self.imported, self.seen = [], []

    def supports_portals(self):
        return False

    def import_targets(self):
        return self.targets

    def playlist_updates(self):
        return 'never'

    def playlist_sources(self):
        return []

    def ensure_server_ready(self, server, ready, _failed):
        ready(server)

    def playlist_imported(self, server):
        self.imported.append(server['name'])

    def known_tuner_devices(self, _server):
        return self.seen

    def remember_tuner_devices(self, _server, uuids):
        self.seen = [*self.seen, *uuids]

    places = None

    def source_places(self, _server):
        return dict(self.places or {})

    def remember_source_place(self, _server, uuid, place):
        self.places = dict(self.places or {}, **{uuid: place})


def _until(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    assert condition()


@pytest.fixture
def tvh(monkeypatch):
    server = Tvh()
    patch_all(monkeypatch, 'TvhAdmin', server)
    # Playlists and scans are each looked at again by a page of their own.
    monkeypatch.setattr(direct_source_page, 'POLL_MS', 5)
    monkeypatch.setattr(server_tuners, 'POLL_MS', 5)
    patch_all(monkeypatch, 'ADD_POLL_SECONDS', 0.01)
    patch_all(monkeypatch, 'home_country', lambda: 'uk')
    monkeypatch.setattr(server_guide_dialogs.ChannelGuides, 'start', lambda *_args: None)
    return server


def _at_tuners(tvh, host=None):
    window = add_source.AddSourceDialog(host or Host(SERVER), server=(host.targets[0] if host else SERVER), fixed=True)
    window.show()
    _until(lambda: window.devices)
    assert window.source_page.tuner_radio.isChecked()
    window.next()
    _until(lambda: not window.tuner_page._reading)
    return window


def _choose(picker, text):
    picker.region_combo.setCurrentIndex(picker.region_combo.findText(text))


def test_an_aerial_is_scanned_and_its_channels_added(tvh):
    tvh.stick('usb', 'dvbt', 'dvbc')
    host = Host(SERVER)
    window = _at_tuners(tvh, host)
    page = window.tuner_page
    assert not page.signal_radios['satellite'].isEnabled() and page.signal_radios['aerial'].isChecked()
    assert page.place.country_combo.currentText() == 'United Kingdom'
    assert page.place.region_combo.currentText() == '' and not window.next_btn.isEnabled()
    # Typed, in any case.
    page.place.region_combo.setEditText('crystal palace')
    assert window.next_btn.isEnabled() and window.next_btn.text() == '&Scan'
    page.device_rows[0].check.setChecked(False)
    assert not window.next_btn.isEnabled()
    page.device_rows[0].check.setChecked(True)
    window.next()
    view = window.scan_page.view
    _until(lambda: tvh.scanned)
    assert window.back_btn.isHidden() and window.next_btn.isHidden()
    tvh.found(tvh.scanned[0])
    _until(lambda: view.finished)
    assert view.status.text().startswith('Added 2 channels.') and view.added == 2
    row = view.frequency_list.item(0)
    assert row.data(Qt.ItemDataRole.AccessibleTextRole) == '490MHz: 2 services'
    assert host.imported == ['Living Room'] and host.seen == ['usb'] and window.cancel_btn.text() == 'Close'
    window.reject()
    # Closed after the end, nothing is taken back.
    assert len(tvh.channels) == 2 and len(tvh.list_networks()) == 1


def test_cable_places_and_countries_without_a_name(tvh):
    tvh.stick('usb', 'dvbt', 'dvbc')
    window = _at_tuners(tvh)
    page = window.tuner_page
    names = [page.place.country_combo.itemText(row) for row in range(page.place.country_combo.count())]
    assert names == ['Germany', 'Kenya', 'United Kingdom', 'Other']
    page.signal_radios['cable'].click()
    _until(lambda: not page._reading)
    # The only choice there is, is made.
    assert page.chosen_places()[0].label == 'Berlin' and [t.kind for t in page.chosen_tuners()] == ['DVB-C']
    window.reject()


def test_a_dish_with_a_switch_asks_for_each_satellite(tvh):
    tvh.stick('card', 'dvbs')
    window = _at_tuners(tvh)
    page = window.tuner_page
    assert page.place.isHidden() and not page.dish.isHidden()
    _choose(page.satellites[0], 'Astra 28.2°E')
    assert window.next_btn.isEnabled()
    page.dish_group.button(2).click()
    assert not window.next_btn.isEnabled() and not page.satellites[1].isHidden() and page.satellites[2].isHidden()
    _choose(page.satellites[1], 'Hotbird 13°E')
    window.next()
    _until(lambda: len(tvh.scanned) == 2)
    assert tvh.ports('card-dvbs') == [[tvh.scanned[0]], [tvh.scanned[1]]]
    window.reject()
    _until(lambda: not tvh.list_networks())


def test_closing_during_the_scan_leaves_nothing_on_the_server(tvh, monkeypatch):
    tvh.stick('usb', 'dvbt')
    window = _at_tuners(tvh)
    _choose(window.tuner_page.place, 'Winter Hill')
    # Closed while the server still makes the network: it comes late, and goes again.
    release, real = threading.Event(), add_source.prepare_networks
    patch_all(monkeypatch, 'prepare_networks', lambda *args: (release.wait(10), real(*args))[1])
    window.next()
    window.reject()
    release.set()
    _until(lambda: tvh.scanned and not tvh.list_networks())
    assert window.result() == window.DialogCode.Rejected


def test_a_scan_that_finds_nothing_leaves_no_source_and_can_be_tried_again(tvh):
    tvh.stick('usb', 'dvbt')
    window = _at_tuners(tvh)
    _choose(window.tuner_page.place, 'Winter Hill')
    window.next()
    view = window.scan_page.view
    _until(lambda: tvh.scanned)
    tvh.found(tvh.scanned[0], services=0, result=2)
    _until(lambda: view.finished)
    assert view.status.text().startswith('No channels were found.')
    _until(lambda: not tvh.list_networks())
    window.back()
    assert window.page is window.tuner_page and window.next_btn.isEnabled()
    window.reject()


def test_the_tuners_are_those_of_the_chosen_server(monkeypatch, tvh):
    asked = []
    monkeypatch.setattr(add_source.AddSourceDialog, 'call', lambda self, _fn, slot: asked.append((self.server()['name'], slot)))
    window = add_source.AddSourceDialog(Host(SERVER, OTHER), server=SERVER)
    page = window.source_page
    page.tuner_radio.click()
    page.server_combo.setCurrentIndex(1)
    assert [name for name, _slot in asked] == ['Living Room', 'Office']
    asked[1][1]([], '')
    assert page.status.text().startswith('No tuner found.') and not window.next_btn.isEnabled()
    # IPTV can be added without a tuner, and without a server.
    page.iptv_radio.click()
    assert page.server_row.isHidden() and page.tuner_box.isHidden() and window.server().get('direct')
    assert window.next_btn.isEnabled() and len(asked) == 2
    # An answer that comes now finds nobody.
    page.tuner_radio.click()
    assert [name for name, _slot in asked] == ['Living Room', 'Office', 'Office']
    window.reject()


def test_add_source_from_a_server_does_not_ask_which_one(tvh, monkeypatch):
    opened = []

    def use(window):
        page = window.source_page
        assert page.server_row.isHidden()
        assert page.destination.text() == 'Channels are added to Guest.' and not page.destination.isHidden()
        page.iptv_radio.click()
        window.next()
        opened.append(window.form.server()['username'])
        window.reject()

    monkeypatch.setattr(add_source.AddSourceDialog, 'exec', use)
    monkeypatch.setattr(server_sources.SourcesPanel, 'read_server', lambda _panel: None)
    panel = server_sources.SourcesPanel(Host(FIRST, SECOND, OTHER))
    panel.show_server(SECOND)
    panel.add_btn.click()
    assert opened == ['guest']
    panel.close_down()


def test_iptv_is_played_directly_unless_a_server_is_chosen(tvh, monkeypatch):
    asked = []
    host = Host(SERVER, OTHER)
    host.ensure_server_ready = lambda *_args: asked.append(True)
    host.direct_sources = lambda: []
    opened = []
    host.direct = SimpleNamespace(prepare=lambda source, _done: opened.append(source) or SimpleNamespace(words=''),
                                  drop_prepared=lambda _prepared: None)
    window = add_source.AddSourceDialog(host, server=OTHER)
    page = window.iptv_page
    assert window.source_page.iptv_radio.isChecked() and window.windowTitle() == 'Add TV Source'
    window.next()
    assert not page.server_row.isHidden() and page.destination.isHidden()
    assert [page.server_combo.itemText(row) for row in range(3)] == ['TVHplayer', 'Living Room', 'Office']
    assert page.server_combo.currentIndex() == 0 and window.next_btn.text() == '&Next'
    page.server_combo.setCurrentIndex(2)
    assert window.form.server() == OTHER and window.next_btn.text() == '&Next'
    # The choice stays when going back and forth.
    window.back()
    window.next()
    assert window.form.server() == OTHER
    page.server_combo.setCurrentIndex(0)
    window.form.location_input.setText('http://x.invalid/a.m3u')
    window.next()
    [source] = opened
    assert source.location == 'http://x.invalid/a.m3u' and source.server == 'direct'
    # No server was needed, so none was started.
    assert not asked and window.page is window.wait_page
    window.reject()


@pytest.mark.parametrize('here', [False, True])
def test_a_portal_goes_only_where_it_can_play(tvh, here):
    built_in = {'name': 'Built-in', 'url': 'http://127.0.0.1:1', 'builtin': True}
    host = Host(built_in, OTHER)
    host.direct_sources = lambda: []
    host.supports_portals = lambda: here
    window = add_source.AddSourceDialog(host)
    window.next()
    combo = window.iptv_page.server_combo
    enabled = lambda: [combo.model().item(row).isEnabled() for row in range(3)]
    assert enabled() == [True] * 3
    window.form.set_kind('stalker')
    assert enabled() == [True, here, False]
    window.form.set_kind('m3u')
    combo.setCurrentIndex(2)
    assert window.form.kind_radios['stalker'].isHidden()
    window.reject()


def test_without_a_server_a_tuner_says_what_it_needs(tvh):
    window = add_source.AddSourceDialog(Host())
    page = window.source_page
    window.next()
    assert window.page is window.iptv_page and window.iptv_page.server_row.isHidden()
    window.back()
    page.tuner_radio.click()
    assert page.status.text() == 'A tuner needs a TVHeadend server. Add one first.' and not window.next_btn.isEnabled()
    page.server_radio.click()
    assert page.status.text() == '' and window.next_btn.isEnabled()
    window.next()
    assert window.wants_server and window.closed


def test_every_tuner_found_is_listed_on_the_first_step(tvh):
    tvh.stick('usb', 'dvbt', 'dvbc', 'isdb_s')
    tvh.add('hdhr', 'tvhdhomerun_client', 'HDHomeRun(1240C1F5) - 192.168.8.148')
    for index in range(4):
        tvh.add(f'h{index}', 'tvhdhomerun_frontend_dvbt', f'HDHomeRun DVB-T Tuner #{index} (192.168.8.148)', 'hdhr', networks=[])
    window = add_source.AddSourceDialog(Host(SERVER, OTHER))
    window.source_page.tuner_radio.click()
    window.show()
    page = window.source_page
    _until(lambda: window.devices)
    boxes = page.found.findChildren(server_tuners.TunerBox)
    # By device, each with all of its tuners.
    assert [(box.name.text(), box.where.text(), [(chip.name.text(), chip.detail.text()) for chip in box.chips]) for box in boxes] == [
        ('usb', 'Connected to the server',
         [('dvbt', 'Antenna'), ('dvbc', 'Cable'), ('isdb_s', 'Cannot be set up here yet')]),
        ('HDHomeRun 1240C1F5', 'On your network, 192.168.8.148', [(f'DVB-T Tuner #{index}', 'Antenna') for index in range(4)])]
    assert boxes[1].chips[0].toolTip() == 'HDHomeRun DVB-T Tuner #0 (192.168.8.148)'
    assert page.count_label.text() == '7 tuners found'
    # Whole in the smallest window: those without room go to the next line.
    window.resize(window.minimumSize())

    def whole():
        for box in boxes:
            for chip in box.chips:
                if not chip.isVisible() or not _whole(chip, box):
                    return False
        return True

    _until(whole)
    assert len({chip.y() for chip in boxes[1].chips}) > 1
    # Another server has its own.
    tvh.children['root'].remove('hdhr')
    page.server_combo.setCurrentIndex(1)
    assert page.found.isHidden()
    _until(lambda: len(window.devices) == 1)
    assert page.count_label.text() == '3 tuners found'
    window.reject()


@pytest.mark.parametrize('hardware, device_class, name, device, where, tuner', [
    ('HDHomeRun(1240C1F5) - 192.168.8.148', 'tvhdhomerun_client', 'HDHomeRun DVB-T Tuner #0 (192.168.8.148)',
     'HDHomeRun 1240C1F5', 'On your network, 192.168.8.148', 'DVB-T Tuner #0'),
    ('Attic Box - 10.0.0.7', 'satip_client', 'SAT>IP DVB-S Tuner #1 (10.0.0.7)',
     'Attic Box', 'On your network, 10.0.0.7', 'SAT>IP DVB-S Tuner #1'),
    ('/dev/dvb/adapter0', 'linuxdvb_adapter', 'Sony CXD2880 #0 : DVB-T #0', 'Sony CXD2880 #0', 'Connected to the server', 'DVB-T #0'),
    ('/dev/dvb/adapter0', 'linuxdvb_adapter', 'Sony CXD2880', 'Sony CXD2880', 'Connected to the server', 'DVB-T'),
    ('', '', 'Tuner', 'Tuner', 'Connected to the server', 'DVB-T'),
])
def test_what_a_device_and_its_tuners_are_called(hardware, device_class, name, device, where, tuner):
    found = Tuner('u', name, 'DVB-T', True, hardware, device='d', device_class=device_class)
    assert (device_name(found), server_tuners.device_place(found)) == (device, where)
    assert source_widgets.tuner_words(found, device) == tuner


def test_a_long_tuner_label_wraps_with_a_wide_font(tvh):
    # Windows has a wider one, and the end was cut off in a small window.
    tvh.stick('usb', 'isdb_s')
    window = add_source.AddSourceDialog(Host(SERVER), server=SERVER, fixed=True)
    font = window.font()
    font.setPointSizeF(font.pointSizeF() * 2.4)
    window.setFont(font)
    window.resize(window.minimumSize())
    window.show()
    _until(lambda: window.source_page.found.findChildren(server_tuners.TunerBox))
    [box] = window.source_page.found.findChildren(server_tuners.TunerBox)
    [chip] = box.chips
    _until(lambda: chip.isVisible() and _whole(chip, box) and chip.width() < chip.sizeHint().width())
    window.reject()


def _whole(chip, box):
    """All of its text is shown, on more than one line where it must, and none of it outside of the box."""
    words = chip.detail
    if not words.wordWrap() and words.width() < words.sizeHint().width():
        return False
    return (chip.height() >= chip.heightForWidth(chip.width()) and words.height() >= words.heightForWidth(words.width())
            and box.rect().contains(QRect(chip.mapTo(box, QPoint(0, 0)), chip.size())))


def test_a_late_answer_of_another_server_is_dropped(tvh, monkeypatch):
    release = threading.Event()
    slow = Tvh()
    slow.stick('slow', 'dvbt')
    tvh.stick('usb', 'dvbt')
    entered = []

    def admin(server):
        if server['name'] == 'Living Room':
            entered.append(True)
            release.wait(10)
            return slow
        return tvh

    patch_all(monkeypatch, 'TvhAdmin', admin)
    window = add_source.AddSourceDialog(Host(SERVER, OTHER))
    window.source_page.tuner_radio.click()
    _until(lambda: entered)
    window.source_page.server_combo.setCurrentIndex(1)
    _until(lambda: window.devices)
    release.set()
    for _ in range(30):
        QApplication.processEvents()
        time.sleep(0.005)
    assert [device.name for device in window.devices] == ['usb']
    window.reject()


def test_a_firewall_that_hides_an_hdhomerun(tvh, monkeypatch):
    patch_all(monkeypatch, 'sys', SimpleNamespace(platform='linux'))
    blocked = ['192.168.8.148']
    patch_all(monkeypatch, 'firewall_blocked_devices', lambda: list(blocked))
    patch_all(monkeypatch, 'firewall_allow_command', lambda address: f'sudo ufw allow from {address} proto udp')
    patch_all(monkeypatch, 'DISCOVERY_WAIT_SECONDS', 0)
    window = add_source.AddSourceDialog(Host(), server={'name': 'Built-in', 'url': 'http://127.0.0.1:1', 'builtin': True}, fixed=True)
    window.show()
    page = window.source_page
    _until(lambda: page.firewall.isVisible())
    assert page.status.text() == 'No tuner the server can use was found.'
    assert page.firewall_note.text() == (
        'Found an HDHomeRun at 192.168.8.148, but a firewall on this computer blocks it from the built-in '
        'server. To allow it, run this in a terminal, then press the refresh button:')
    _until(lambda: page.firewall_note.height() >= page.firewall_note.heightForWidth(page.firewall_note.width()))
    page.copy_command_btn.click()
    assert QApplication.clipboard().text() == 'sudo ufw allow from 192.168.8.148 proto udp'
    blocked.clear()
    page.look_again()
    _until(lambda: not page.firewall.isVisible())
    window.reject()


def _aerial(tvh, services=2):
    tvh.stick('usb', 'dvbt')
    [net] = create_networks(tvh, [_place('DVB-T', 'Crystal Palace')], read_tuners(tvh))
    tvh.found(net, services)
    for index in range(services):
        tvh.channel(f'old{index}', f'{net}-s{index}')
    tvh.scanned.clear()
    return net, read_sources(tvh).tuners[0]


@pytest.mark.parametrize('finds', [True, False])
def test_another_region_replaces_the_channels_only_when_it_has_some(tvh, finds):
    net, source = _aerial(tvh)
    dialog = server_source_pages.ScanStep(SERVER, source)
    dialog.other_radio.click()
    dialog.show()
    _until(lambda: dialog.picker.country_combo.count())
    assert not dialog.scan_btn.isEnabled()
    _choose(dialog.picker, 'Winter Hill')
    dialog.scan_btn.click()
    _until(lambda: tvh.scanned)
    new = tvh.scanned[0]
    # Until it is known what the new one brings, the old one stays.
    assert {row['uuid'] for row in tvh.list_networks()} == {net, new} and len(tvh.channels) == 2
    tvh.found(new, 3 if finds else 0, 1 if finds else 2)
    _until(lambda: dialog.view.finished)
    _until(lambda: len(tvh.list_networks()) == 1)
    assert tvh.list_networks()[0]['uuid'] == (new if finds else net)
    assert len(tvh.channels) == (3 if finds else 2)
    assert ('The channels you had were kept.' in dialog.view.status.text()) is not finds
    dialog.close_down()


def test_scanning_again_adds_only_what_is_new(tvh):
    net, source = _aerial(tvh)
    dialog = server_source_pages.ScanStep(SERVER, source)
    assert dialog.same_radio.isChecked() and dialog.choice.isHidden()
    dialog.scan_btn.click()
    _until(lambda: dialog.view.finished)
    assert dialog.view.status.text() == 'No new channels were found.'
    tvh.services.append({'uuid': 'extra', 'multiplex_uuid': f'{net}-m', 'svcname': 'New'})
    dialog = server_source_pages.ScanStep(SERVER, source)
    assert dialog.same_radio.isChecked() and dialog.choice.isHidden()
    dialog.scan_btn.click()
    _until(lambda: dialog.view.finished)
    assert dialog.view.added == 1 and len(tvh.channels) == 3
    # Stopped, the source and its channels stay.
    dialog = server_source_pages.ScanStep(SERVER, source)
    assert dialog.same_radio.isChecked() and dialog.choice.isHidden()
    dialog.scan_btn.click()
    dialog.close_down()
    assert len(tvh.list_networks()) == 1 and len(tvh.channels) == 3


def test_choosing_the_place_it_has_already_replaces_nothing(tvh):
    net, source = _aerial(tvh)
    dialog = server_source_pages.ScanStep(SERVER, source)
    dialog.other_radio.click()
    assert not dialog.choice.isHidden() and not dialog.scan_btn.isEnabled()
    _until(lambda: dialog.picker.country_combo.count())
    _choose(dialog.picker, 'Crystal Palace')
    dialog.scan_btn.click()
    _until(lambda: dialog.view.finished)
    assert tvh.scanned == [net] and [row['uuid'] for row in tvh.list_networks()] == [net] and len(tvh.channels) == 2
    dialog.close_down()


@pytest.mark.parametrize('signal, words', [('aerial', 'transmitter'), ('cable', 'provider'), ('satellite', 'satellite')])
def test_what_can_be_switched_to(tvh, monkeypatch, signal, words):
    monkeypatch.setattr(server_source_pages.ScanStep, 'call', lambda *_args: None)
    dialog = server_source_pages.ScanStep(SERVER, TunerSource('n', 'Mine', signal, 0, tuners=1))
    assert words in dialog.other_radio.text() and dialog.same_radio.text() == '&Rescan'
    # The list of places need not be there to look for new channels.
    assert dialog.scan_btn.isEnabled()
    dialog.close_down()


def _open(panel, name=None):
    """The page of a source, as a click on its row opens it."""
    if name is not None:
        rows = [panel.source_list.item(row).text() for row in range(panel.source_list.count())]
        panel.source_list.setCurrentRow(rows.index(name))
    panel.source_list.itemClicked.emit(panel.source_list.currentItem())
    return panel


def _aerial_page(tvh, host=None):
    panel = server_sources.SourcesPanel(host or Host(SERVER))
    panel.show_server(SERVER)
    _until(lambda: panel.source_list.count())
    _open(panel)
    _until(lambda: panel.tuners.rows)
    return panel


def test_the_tuners_of_a_source_are_taken_at_once(tvh):
    net, _source = _aerial(tvh)
    tvh.stick('usb 2', 'dvbt')
    host = Host(SERVER)
    panel = _aerial_page(tvh, host)
    rows = panel.tuners.rows
    assert [(row.name.text(), row.check.isChecked(), row.where.text()) for row in rows] == [
        ('usb', True, 'Connected to the server'), ('usb 2', False, 'New. Connected to the server')]
    assert panel.notice.title.text() == 'A new tuner can be used with this antenna'
    assert panel.notice.text.text() == 'usb 2 has 1 tuner. With it you can watch and record more channels at once.'
    panel.notice_btn.click()
    assert rows[1].check.isChecked()
    _until(lambda: tvh.nodes['usb 2-dvbt']['networks'] == [net] and panel.notice.isHidden())
    assert host.seen == ['usb', 'usb 2']
    _until(lambda: panel.state_label.text() == '2 channels, 2 tuners')
    # Without any, its channels cannot play.
    for row in panel.tuners.rows:
        row.check.click()
    _until(lambda: panel.notice.title.text() == 'No tuner assigned to this network')
    assert not tvh.nodes['usb 2-dvbt']['networks'] and not tvh.nodes['usb-dvbt']['networks']
    assert panel.notice_btn.isHidden() and not panel.scan_btn.isEnabled()
    panel.close_down()


def test_tuners_chosen_while_others_are_saved_go_after_them(tvh, monkeypatch):
    _aerial(tvh)
    tvh.stick('usb 2', 'dvbt')
    tvh.stick('usb 3', 'dvbt')
    release, sent, real = threading.Event(), [], server_source_pages.set_devices

    def slow(admin, network, signal, on, off):
        sent.append(([device.uuid for device in on], [device.uuid for device in off]))
        release.wait(10)
        real(admin, network, signal, on, off)

    patch_all(monkeypatch, 'set_devices', slow)
    panel = _aerial_page(tvh)
    first, second, third = [row.check for row in panel.tuners.rows]
    second.click()
    _until(lambda: sent)
    third.click()
    first.click()
    first.click()
    assert len(sent) == 1
    # Also when the page is left meanwhile.
    panel.back()
    release.set()
    _until(lambda: tvh.nodes['usb 3-dvbt']['networks'])
    assert sent == [(['usb 2'], []), (['usb 3'], [])]
    _until(lambda: '3 tuners' in panel.source_list.item(0).data(two_line_list.STATUS_ROLE))
    panel.close_down()


def test_a_tuner_the_server_refuses_is_not_shown_as_used(tvh, monkeypatch):
    _aerial(tvh)
    tvh.stick('usb 2', 'dvbt')
    patch_all(monkeypatch, 'set_devices', lambda *_args: (_ for _ in ()).throw(TvhError('refused')))
    panel = _aerial_page(tvh)
    panel.tuners.rows[1].check.click()
    _until(lambda: panel.status_label.text() == 'Could not save the tuners: refused')
    _until(lambda: not panel.tuners.rows[1].check.isChecked() and panel.tuners.look_btn.isEnabled())
    panel.close_down()


def test_looking_again_for_the_tuners_of_a_source(tvh, monkeypatch):
    _aerial(tvh)
    patch_all(monkeypatch, 'DISCOVERY_WAIT_SECONDS', 0)
    panel = _aerial_page(tvh)
    tuners = panel.tuners
    assert tuners.status.text() == tuners.INTRO
    assert tuners.look_btn.toolTip() == tuners.look_btn.accessibleName() == 'Search for new tuners'
    tuners.look_btn.click()
    assert tuners.status.text() == 'Looking for tuners…' and not tuners.look_btn.isEnabled()
    _until(lambda: tuners.look_btn.isEnabled())
    assert tuners.status.text() == 'No other tuners found.'
    tvh.stick('usb 2', 'dvbt')
    tuners.look_btn.click()
    _until(lambda: len(tuners.rows) == 2)
    assert tuners.status.text() == tuners.INTRO
    # An answer after the page was left is dropped.
    tuners.look_btn.click()
    panel.back()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.005)
    assert panel.tuners is None and panel.stack.currentWidget() is panel._list_view
    panel.close_down()


def test_the_last_scan_lists_each_frequency(tvh):
    _aerial(tvh)
    panel = _aerial_page(tvh)
    scan = panel.last_scan
    _until(lambda: scan.table.rowCount())
    assert scan.row.description.text() == '2 services on 1 frequency' and scan.table.isHidden()
    scan.show_btn.click()
    assert not scan.table.isHidden() and scan.show_btn.text() == '&Hide'
    assert [scan.table.item(0, column).text() for column in (0, 1)] == ['490 MHz', '2 services']
    # Those that brought something are bold.
    scan._show([('490 MHz', '2 services'), ('514 MHz', 'No signal'), ('546 MHz', '1 service'), ('554 MHz', 'No services')], '')
    assert [[scan.table.item(row, column).font().bold() for column in (0, 1)] for row in range(4)] == [
        [True] * 2, [False] * 2, [True] * 2, [False] * 2]
    panel.close_down()
    words = server_source_pages.scan_words
    assert words([]) == 'Nothing has been scanned yet.' and words([('490 MHz', 'No signal')]) == 'No services, no signal on 1'
    assert words([('a', '1,200 services'.replace(',', '')), ('b', '1 service'), ('c', 'No signal')]) == (
        '1,201 services on 2 frequencies, no signal on 1')


def test_the_panel_lists_and_removes_an_aerial(tvh):
    _aerial(tvh)
    host = Host(SERVER)
    panel = server_sources.SourcesPanel(host)
    panel.show_server(SERVER)
    assert panel.note_text.text() == 'Reading the networks…'
    _until(lambda: panel.source_list.count())
    assert panel.source_list.item(0).text() == 'Antenna, Crystal Palace'
    _open(panel)
    assert panel.stack.currentWidget() is panel._page_view and panel.page_title.text() == 'Antenna, Crystal Palace'
    assert panel.refresh_btn.isHidden() and not panel.scan_btn.isHidden()
    panel.remove_btn.click()
    assert panel.confirm.title.text() == 'Remove Antenna, Crystal Palace and its 2 channels from Living Room?'
    panel.confirm.keep_btn.click()
    assert panel.confirm.isHidden() and not panel.remove_btn.isHidden() and len(tvh.list_networks()) == 1
    panel.remove_btn.click()
    panel.confirm.remove_btn.click()
    assert panel.source_list.count() == 0 and panel.stack.currentWidget() is panel._list_view
    _until(lambda: not tvh.list_networks() and host.imported)
    assert tvh.channels == []
    panel.close_down()


def test_switching_region_from_the_page(tvh):
    net, _source = _aerial(tvh)
    host = Host(SERVER)
    panel = _aerial_page(tvh, host)
    panel.scan_btn.click()
    step = panel.step
    assert panel.stack.currentWidget() is panel._step_view and panel.step_back_btn.text() == 'Antenna, Crystal Palace'
    step.other_radio.click()
    _until(lambda: step.picker.country_combo.count())
    _choose(step.picker, 'Winter Hill')
    step.scan_btn.click()
    _until(lambda: tvh.scanned)
    assert not step.stop_btn.isHidden() and step.done_btn.isHidden()
    tvh.found(tvh.scanned[0], 3)
    _until(lambda: step.view.finished and [row['uuid'] for row in tvh.list_networks()] == [tvh.scanned[0]])
    _until(lambda: not panel._reading)
    # The old source is gone, and what came of it is still there to read.
    assert panel.step is step and step.again_btn.isHidden()
    step.done_btn.click()
    _until(lambda: panel.stack.currentWidget() is panel._list_view)
    assert _rows(panel) == ['Antenna, Winter Hill'] and 'channels' in panel.status_label.text() and host.imported
    panel.close_down()


def test_stopping_a_scan_from_the_page_keeps_the_channels(tvh):
    net, _source = _aerial(tvh)
    tvh.muxes[0]['scan_state'] = 1
    panel = _aerial_page(tvh)
    panel.scan_btn.click()
    step = panel.step
    step.scan_btn.click()
    _until(lambda: tvh.scanned)
    step.stop_btn.click()
    assert step.view.status.text() == 'Scan stopped. Your channels were kept.'
    step.again_btn.click()
    assert step.view is None and not step.scan_btn.isHidden()
    panel.step_back_btn.click()
    assert panel.step is None and panel.stack.currentWidget() is panel._page_view
    assert [row['uuid'] for row in tvh.list_networks()] == [net] and len(tvh.channels) == 2
    panel.close_down()


def _rows(panel):
    return [panel.source_list.item(row).text() for row in range(panel.source_list.count())]


def test_a_login_that_may_not_change_the_server_says_so(tvh, monkeypatch):
    from tvhplayer.core.errors import TvhAuthError

    patch_all(monkeypatch, 'read_sources', lambda *_args: (_ for _ in ()).throw(TvhAuthError('403')))
    panel = server_sources.SourcesPanel(Host(SERVER))
    panel.show_server(SERVER)
    _until(lambda: 'not allowed' in panel.note_text.text())
    panel.close_down()


def _by_hand(tvh, address=''):
    """An IPTV source made in the server's web interface: one stream is a channel, two work, one does not."""
    tvh.nodes['web'] = {'class': 'iptv_auto_network' if address else 'iptv_network', 'networkname': 'German', 'url': address}
    for index, result in enumerate((1, 1, 1, 2)):
        tvh.muxes.append({'uuid': f'web-m{index}', 'network_uuid': 'web', 'iptv_sname': f'Radio {index}',
                          'iptv_tags': 'Radio-DE', 'scan_state': 0, 'scan_result': result, 'num_svc': 1})
        tvh.services.append({'uuid': f'web-s{index}', 'multiplex_uuid': f'web-m{index}', 'svcname': 'Service01'})
    tvh.channel('first', 'web-s0')
    panel = server_sources.SourcesPanel(Host(SERVER))
    panel.show_server(SERVER)
    _until(lambda: panel.source_list.count())
    return _open(panel)


def test_streams_the_server_has_by_itself_become_channels(tvh):
    panel = _by_hand(tvh, 'http://list.example/a.m3u')
    assert panel.state_label.text() == '1 channel' and not panel.origin_label.isHidden()
    assert panel.streams_row.description.text() == '1 of 4 streams are channels'
    assert panel.refresh_btn.isHidden() and panel.streams_btn.isEnabled()
    assert [stream.name for stream in unused_streams(tvh, 'web')] == ['Radio 1', 'Radio 2']
    # Cancelled, nothing is added.
    panel.streams_btn.click()
    assert not panel.streams_btn.isEnabled()
    _until(lambda: panel.step is not None)
    assert panel.step.chooser.chosen_keys() == ['web-s1', 'web-s2']
    panel.step_back_btn.click()
    assert panel.step is None and panel.streams_btn.isEnabled() and len(tvh.channels) == 1
    panel.streams_btn.click()
    _until(lambda: panel.step is not None)
    model = panel.step.chooser.model
    model.setData(model.index(0, 0), Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
    panel.step.save_btn.click()
    _until(lambda: panel.status_label.text() == 'Added 1 channel from German.')
    assert len(tvh.channels) == 2 and panel._host.imported == ['Living Room']
    _until(lambda: panel.streams_row.description.text() == '2 of 4 streams are channels')
    # Read for a page that was left, they are not offered on another one.
    panel.streams_btn.click()
    panel.back()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.005)
    assert panel.step is None and panel.stack.currentWidget() is panel._list_view
    panel.close_down()


def test_a_source_the_server_has_by_itself_is_edited_and_removed(tvh):
    panel = _by_hand(tvh, 'http://old.example/a.m3u')
    panel.back()
    tvh.nodes['web'].update(max_streams=0, max_timeout=15, enabled=True, refetch_period=45)
    _open(panel)
    settings = panel.settings
    assert not settings.limit_combo.isEnabled() and not settings.edit_btn.isEnabled()
    _until(lambda: settings.edit_btn.isEnabled())
    # What is set on the server and is not among the choices is kept.
    assert settings.limit_combo.currentText() == 'No limit' and settings.wait_combo.currentText() == '15 seconds'
    assert settings.enabled_check.isChecked() and settings.fields.isHidden()
    settings.edit_btn.click()
    assert not settings.fields.isHidden() and settings.reread_combo.currentText() == 'Every 45 minutes'
    assert (settings.name_input.text(), settings.address_input.text()) == ('German', 'http://old.example/a.m3u')
    settings.address_input.clear()
    settings.save_btn.click()
    assert settings.status.text() == 'Enter the web address.'
    # Cancel forgets what was typed.
    settings.cancel_btn.click()
    settings.edit_btn.click()
    assert settings.address_input.text() == 'http://old.example/a.m3u'
    settings.name_input.setText(' Radio ')
    settings.address_input.setText('http://new.example/a.m3u')
    settings.reread_combo.setCurrentText('Every day')
    # Changed on the server meanwhile, and not here.
    tvh.nodes['web']['max_timeout'] = 40
    settings.save_btn.click()
    _until(lambda: panel.status_label.text().startswith('Saved. The server reads the new address'))
    assert settings.fields.isHidden()
    assert [tvh.nodes['web'][key] for key in ('networkname', 'url', 'max_timeout', 'refetch_period')] == [
        'Radio', 'http://new.example/a.m3u', 40, 1440]
    _until(lambda: panel.page_title.text() == 'Radio')
    panel.remove_btn.click()
    panel.confirm.remove_btn.click()
    _until(lambda: not tvh.list_networks() and not tvh.channels)
    panel.close_down()


def test_the_first_settings_of_a_source_are_taken_at_once(tvh, monkeypatch):
    panel = _by_hand(tvh, 'http://old.example/a.m3u')
    settings, sent, release, real = panel.settings, [], threading.Event(), server_source_pages.change_source
    _until(lambda: settings.edit_btn.isEnabled())

    def slow(admin, uuid, changes):
        sent.append(dict(changes))
        release.wait(10)
        if changes.get('max_timeout') == 60:
            raise TvhError('refused')
        return real(admin, uuid, changes)

    patch_all(monkeypatch, 'change_source', slow)
    settings.limit_combo.setCurrentText('2')
    _until(lambda: sent)
    # Those chosen meanwhile go together, after it.
    settings.limit_combo.setCurrentText('3')
    settings.enabled_check.click()
    assert sent == [{'max_streams': 2}]
    release.set()
    _until(lambda: tvh.nodes['web'].get('enabled') is False)
    assert sent[1:] == [{'max_streams': 3, 'enabled': False}] and tvh.nodes['web']['max_streams'] == 3
    _until(lambda: panel.state_label.text() == '1 channel. Turned off')
    # Refused, the field goes back to what the server has.
    settings.wait_combo.setCurrentText('60 seconds')
    _until(lambda: panel.status_label.text() == 'Could not save: refused')
    assert settings.wait_combo.currentText() == 'As the server is set' and settings.limit_combo.currentText() == '3'
    # Left at once, a change is made all the same.
    settings.limit_combo.setCurrentText('4')
    panel.back()
    _until(lambda: tvh.nodes['web']['max_streams'] == 4)
    panel.close_down()


GOOD, BETTER, BAD = 'http://x/good.ts', 'http://x/better.ts', 'http://x/bad.ts'


def _own_streams(tvh, monkeypatch):
    """IRIB: a source whose streams were entered by hand, with one channel."""
    monkeypatch.setattr(source_streams.time, 'sleep', lambda _seconds: None)
    tvh.plays = (GOOD, BETTER)
    tvh.nodes['irib'] = {'class': 'iptv_network', 'networkname': 'IRIB'}
    assert source_streams.add_stream(tvh, 'irib', 'TV3', '3', GOOD) is True
    return source_streams.read_streams(tvh, 'irib')


def test_a_stream_added_by_hand_becomes_a_channel_only_when_it_plays(tvh, monkeypatch):
    [stream] = _own_streams(tvh, monkeypatch)
    assert (stream.name, stream.number, stream.address, stream.works) == ('TV3', '3', GOOD, True) and stream.channel
    assert source_streams.add_stream(tvh, 'irib', 'Bad', '', BAD) is False
    assert len(tvh.channels) == 1
    # Corrected, it can be made a channel.
    bad = next(item for item in source_streams.read_streams(tvh, 'irib') if item.name == 'Bad')
    assert bad.works is False and not bad.channel
    assert source_streams.save_stream(tvh, 'irib', bad, 'Good', '', BETTER) is True
    assert source_streams.make_channel(tvh, 'irib', bad) and len(tvh.channels) == 2


def test_changing_a_channels_name_number_and_stream(tvh, monkeypatch):
    [stream] = _own_streams(tvh, monkeypatch)
    assert source_streams.save_stream(tvh, 'irib', stream, 'Three', '12.1', GOOD) is True
    [channel] = tvh.channels
    assert (channel['name'], channel['number'], channel['autoname']) == ('Three', '12.1', False)
    # Another address has another service on the server, and the channel plays that.
    [stream] = source_streams.read_streams(tvh, 'irib')
    assert source_streams.save_stream(tvh, 'irib', stream, 'Three', '', BETTER) is True
    [channel] = tvh.channels
    assert any(BETTER in service for service in channel['services']) and channel['number'] == '0'
    # One that does not play is saved, and said to not play; the channel stays.
    [stream] = source_streams.read_streams(tvh, 'irib')
    assert source_streams.save_stream(tvh, 'irib', stream, 'Three', '', BAD) is False and len(tvh.channels) == 1


def test_a_stream_the_server_keeps_trying_is_not_waited_for_forever(tvh, monkeypatch):
    [stream] = _own_streams(tvh, monkeypatch)
    monkeypatch.setattr(Tvh, 'scan_muxes', lambda self, _uuids: self.muxes[0].update(scan_state=1))
    assert source_streams.save_stream(tvh, 'irib', stream, 'TV3', '3', BETTER, wait=0) is None


def test_removing_a_stream_keeps_a_channel_with_another_one(tvh, monkeypatch):
    [stream] = _own_streams(tvh, monkeypatch)
    tvh.channel('both', *stream.services, 'other')
    source_streams.remove_stream(tvh, stream)
    assert [channel['uuid'] for channel in tvh.channels] == ['ch-both'] and tvh.muxes == []


def test_the_channels_of_a_source_entered_by_hand(tvh, monkeypatch):
    _own_streams(tvh, monkeypatch)
    host = Host(SERVER)
    panel = server_sources.SourcesPanel(host)
    panel.show_server(SERVER)
    _until(lambda: panel.source_list.count())
    _open(panel)
    card = panel.streams

    def words():
        return [(row.name.text(), row.words.text()) for row in card.rows]

    def fill(name, number, address):
        form = card.form
        for field, text in ((form.name_input, name), (form.number_input, number), (form.address_input, address)):
            field.setText(text)
        form.save_btn.click()

    def settled(text):
        _until(lambda: text in card.status.text() and not card._busy)

    _until(lambda: card.rows)
    assert words() == [('TV3', 'Channel 3')] and card.rows[0].make_btn.isHidden() and not host.imported
    card.rows[0].edit_btn.click()
    # The form has the page to itself.
    assert card.list_box.isHidden() and panel.settings.isHidden() and panel.remove_btn.isHidden()
    fill('Three', '4', GOOD)
    assert card._busy and card.form is None and not card.list_box.isEnabled() and not panel.settings.isHidden()
    settled('Saved Three.')
    assert host.imported == ['Living Room']
    card.add_btn.click()
    assert card.form.remove_btn.isHidden()
    fill('Broken', '', BAD)
    settled('could not play that address')
    assert words() == [('Broken', 'Not a channel yet. Did not work when last tried'), ('Three', 'Channel 4')]
    assert not card.rows[0].make_btn.isHidden() and not card.rows[0].make_btn.isEnabled()
    card.rows[0].edit_btn.click()
    card.form.remove_btn.click()
    assert card.form.confirm.title.text() == 'Remove Broken from the server?'
    card.form.confirm.remove_btn.click()
    settled('Removed Broken.')
    assert words() == [('Three', 'Channel 4')]
    # Nothing changed, nothing is asked of the server.
    count = len(host.imported)
    card.rows[0].edit_btn.click()
    card.form.save_btn.click()
    assert not card._busy and card.form is None and len(host.imported) == count
    # Left while it saves, the channel list of the app follows all the same.
    card.rows[0].edit_btn.click()
    fill('Drei', '4', GOOD)
    panel.back()
    _until(lambda: len(host.imported) > count)
    assert tvh.channels[0]['name'] == 'Drei'
    panel.close_down()


def test_a_source_with_many_streams_shows_them_in_parts(tvh, monkeypatch):
    streams = [source_streams.StreamInfo(f'm{number}') if hasattr(source_streams, 'StreamInfo') else SimpleNamespace(
        uuid=f'm{number}', name=f'Radio {number}', number='', address=GOOD, channel='c', works=True, services=[])
        for number in range(1200)]
    patch_all(monkeypatch, 'read_streams', lambda *_args: streams)
    card = server_source_pages.StreamsCard(SERVER, SimpleNamespace(uuid='x', name='Radio'))
    _until(lambda: card.rows)
    assert len(card.rows) == server_source_pages.STREAM_ROWS and not card.more_btn.isHidden()
    card.more_btn.click()
    assert len(card.rows) == 2 * server_source_pages.STREAM_ROWS
    card.close_down()


def test_what_a_channel_needs(qapp):
    form, saved = server_source_pages.StreamForm(), []
    form.save.connect(lambda: saved.append(form.values()))
    for name, number, address, problem in (('', '', GOOD, 'a name'), ('TV', '', 'x/good.ts', 'whole address'),
                                           ('TV', 'abc', GOOD, 'a number such as')):
        for field, text in ((form.name_input, name), (form.number_input, number), (form.address_input, address)):
            field.setText(text)
        form.save_btn.click()
        assert problem in form.status.text() and not saved
    form.number_input.setText('012')
    form.save_btn.click()
    assert saved == [('TV', '12', GOOD)]


def test_only_channels_that_lost_their_stream_go_after_a_new_address(tvh):
    _by_hand(tvh, 'http://old.example/a.m3u').close_down()
    tvh.channel('second', 'web-s1')
    tvh.channels.append({'uuid': 'mine', 'services': []})
    before = change_source(tvh, 'web', {'networkname': 'German', 'url': 'http://new.example/a.m3u'})
    assert sorted(before) == ['ch-first', 'ch-second']
    # Nothing has left yet, or the new address does not work.
    assert drop_empty_channels(tvh, before, wait=0) == 0 and len(tvh.channels) == 3
    tvh.channels[0]['services'] = []
    assert drop_empty_channels(tvh, before, wait=0) == 1
    # An empty channel of something else is not touched.
    assert [channel['uuid'] for channel in tvh.channels] == ['ch-second', 'mine']
    # A new name alone moves nothing.
    assert change_source(tvh, 'web', {'networkname': 'Radio'}) == []


def _settings(tvh):
    [source] = read_sources(tvh).others
    settings = server_source_pages.OtherSettings(SERVER, source)
    settings.told = []
    settings.changed.connect(settings.told.append)
    return settings


def test_a_source_without_a_playlist_has_its_settings_too(tvh, monkeypatch):
    _own_streams(tvh, monkeypatch)
    settings = _settings(tvh)
    _until(lambda: settings.edit_btn.isEnabled())
    settings.edit()
    settings.save_btn.click()
    # Nothing was changed.
    assert settings.fields.isHidden() and not settings.told
    settings.limit_combo.setCurrentText('4')
    _until(lambda: settings.told == [''])
    assert tvh.nodes['irib']['max_streams'] == 4 and 'url' not in tvh.nodes['irib']
    settings.close_down()


def test_settings_that_cannot_be_read_are_not_saved_over(tvh, monkeypatch):
    _own_streams(tvh, monkeypatch)
    [source] = read_sources(tvh).others
    del tvh.nodes['irib']
    settings = server_source_pages.OtherSettings(SERVER, source)
    _until(lambda: settings.edit_row.description.text().startswith('Could not read'))
    assert not settings.edit_btn.isEnabled() and not settings.limit_combo.isEnabled()
    settings.close_down()


def test_a_source_that_is_not_iptv_has_only_the_settings_it_has(tvh):
    tvh.nodes['odd'] = {'class': 'dvb_network_isdb_c', 'networkname': 'Odd', 'enabled': True, 'nid': 7}
    panel = server_sources.SourcesPanel(Host(SERVER))
    panel.show_server(SERVER)
    _until(lambda: panel.source_list.count())
    _open(panel)
    settings = panel.settings
    assert panel.streams is None and settings.limit_combo.isHidden()
    _until(lambda: settings.edit_btn.isEnabled())
    assert list(settings.settings) == ['nid'] and 'max_streams' not in settings._values()
    panel.close_down()


def test_more_options_have_the_servers_other_settings(tvh, monkeypatch):
    _own_streams(tvh, monkeypatch)
    tvh.nodes['irib'].update(
        channel_number='12', ignore_chnum=False, priority=-2, icon_url=None, charset=None, localtime=60,
        max_bandwidth=0, unknown_setting='kept')
    tvh.enums = {'charset': {'type': 'api', 'uri': 'intlconv/charsets'}, 'localtime': [{'key': 0, 'val': 'UTC'}, {'key': 60, 'val': 'UTC+1'}]}
    dialog = _settings(tvh)
    dialog.show()
    _until(lambda: dialog.edit_btn.isEnabled())
    dialog.edit()
    settings = dialog.settings
    assert set(settings) == {'channel_number', 'ignore_chnum', 'priority', 'icon_url', 'charset', 'localtime', 'max_bandwidth'}
    assert dialog.more.isHidden()
    dialog.more_btn.click()
    assert dialog.more.isVisible()
    assert settings['channel_number'].field.value() == 12 and settings['priority'].field.value() == -2
    assert settings['charset'].field.currentText() == 'Automatic' and settings['localtime'].field.currentText() == 'UTC+1'
    # The wheel scrolls the form; it does not change what the pointer is over.
    for field in (settings['priority'].field, settings['localtime'].field):
        value = settings['priority'].value(), settings['localtime'].value()
        middle = QPointF(field.rect().center())
        turn = QWheelEvent(middle, QPointF(field.mapToGlobal(field.rect().center())), QPoint(), QPoint(0, -120),
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(field, turn)
        assert (settings['priority'].value(), settings['localtime'].value()) == value
    before = dict(tvh.nodes['irib'])
    settings['charset'].field.setCurrentIndex(settings['charset'].field.findText('UTF-8'))
    settings['ignore_chnum'].field.setChecked(True)
    dialog.save_btn.click()
    _until(lambda: dialog.told == ['Saved.'])
    # Only those two.
    assert tvh.nodes['irib'] == dict(before, charset='UTF-8', ignore_chnum=True)
    dialog.close_down()


def test_an_aerial_the_server_has_is_scanned_again_not_added_twice(tvh):
    net, _source = _aerial(tvh)
    tvh.stick('usb 2', 'dvbt')
    window = _at_tuners(tvh)
    _choose(window.tuner_page.place, 'Crystal Palace')
    window.next()
    view = window.scan_page.view
    _until(lambda: view.finished)
    assert view.intro.text().startswith('The server has this source already')
    assert view.status.text() == 'No new channels were found.'
    assert tvh.scanned == [net] and [row['uuid'] for row in tvh.list_networks()] == [net] and len(tvh.channels) == 2
    # The tuner it did not have yet receives it too.
    assert tvh.nodes['usb 2-dvbt']['networks'] == [net] and tvh.nodes['usb-dvbt']['networks'] == [net]
    window.reject()


def test_stopping_a_scan_of_a_source_that_was_there_keeps_it(tvh):
    net, _source = _aerial(tvh)
    tvh.muxes[0]['scan_state'] = 1
    window = _at_tuners(tvh)
    _choose(window.tuner_page.place, 'Crystal Palace')
    window.next()
    _until(lambda: tvh.scanned)
    window.reject()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.005)
    assert [row['uuid'] for row in tvh.list_networks()] == [net] and len(tvh.channels) == 2


def test_of_several_copies_the_one_with_channels_is_scanned():
    tvh = Tvh()
    tvh.stick('usb', 'dvbt')
    place = _place('DVB-T', 'Crystal Palace')
    empty, full, last = (create_networks(tvh, [place], [])[0] for _ in range(3))
    tvh.found(full)
    tvh.channel('a', f'{full}-s0')
    prepared = prepare_networks(tvh, [place], read_tuners(tvh))
    assert (prepared.networks, prepared.made) == ([full], [])
    # A cable network of that name is another thing.
    tvh.nodes[full]['class'] = tvh.nodes[empty]['class'] = tvh.nodes[last]['class'] = 'dvb_network_dvbc'
    assert prepare_networks(tvh, [place], read_tuners(tvh)).made


def test_a_dish_gets_only_the_satellite_it_does_not_have():
    tvh = Tvh()
    tvh.stick('card', 'dvbs')
    [astra] = create_networks(tvh, [_place('DVB-S', 'Astra 28.2°E')], read_tuners(tvh))
    prepared = prepare_networks(tvh, [_place('DVB-S', 'Astra 28.2°E'), _place('DVB-S', 'Hotbird 13°E')], read_tuners(tvh))
    assert prepared.networks == [astra, *prepared.made] and len(prepared.made) == 1
    assert tvh.ports('card-dvbs') == [[astra], prepared.made]


@pytest.mark.parametrize('fails', [False, True])
def test_closing_while_the_old_region_is_removed_keeps_the_new_one(tvh, monkeypatch, fails):
    # The new channels are in, and the old ones on their way out: closing deleted the new ones as well.
    net, source = _aerial(tvh)
    release, entered, real = threading.Event(), threading.Event(), server_tuners.remove_networks

    def slow(admin, networks):
        if networks == [net]:
            entered.set()
            release.wait(10)
            if fails:
                raise TvhError('refused')
        real(admin, networks)

    patch_all(monkeypatch, 'remove_networks', slow)
    dialog = server_source_pages.ScanStep(SERVER, source)
    dialog.other_radio.click()
    over = []
    dialog.replaced = lambda: over.append(True)
    dialog.show()
    _until(lambda: dialog.picker.country_combo.count())
    _choose(dialog.picker, 'Winter Hill')
    dialog.scan_btn.click()
    _until(lambda: tvh.scanned)
    new = tvh.scanned[0]
    tvh.found(new, 3)
    _until(entered.is_set)
    dialog.close_down()
    release.set()
    _until(lambda: over)
    left = {row['uuid'] for row in tvh.list_networks()}
    assert left == ({net, new} if fails else {new})
    assert len(tvh.channels) == (5 if fails else 3)


FIRST = {'name': 'Admin', 'url': 'http://tv.lan:9981', 'username': 'admin', 'password': 'a'}
SECOND = {'name': 'Guest', 'url': 'http://tv.lan:9981', 'username': 'guest', 'password': 'b'}


def test_the_chosen_login_is_used_when_two_share_an_address(monkeypatch, tvh):
    used = []
    patch_all(monkeypatch, 'TvhAdmin', lambda server: used.append(server['username']) or tvh)
    window = add_source.AddSourceDialog(Host(FIRST, SECOND), server=SECOND)
    assert window.source_page.server_combo.currentText() == 'Guest'
    window.source_page.tuner_radio.click()
    _until(lambda: used)
    window.source_page.iptv_radio.click()
    window.next()
    window.iptv_page.server_combo.setCurrentIndex(2)
    assert window.form.server()['username'] == 'guest' and used == ['guest']
    window.reject()


def test_the_panel_reads_again_with_another_login_and_drops_the_old_answer(monkeypatch, tvh):
    release, used = threading.Event(), []
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Seen by the guest'}
    hidden = Tvh()
    hidden.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Only for the admin'}

    def admin(server):
        used.append(server['username'])
        if server['username'] == 'admin':
            release.wait(10)
            return hidden
        return tvh

    patch_all(monkeypatch, 'TvhAdmin', admin)
    panel = server_sources.SourcesPanel(Host(FIRST, SECOND))
    panel.show_server(FIRST)
    _until(lambda: used == ['admin'])
    panel.show_server(SECOND)
    _until(lambda: panel.source_list.count())
    release.set()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.005)
    assert used == ['admin', 'guest'] and panel.source_list.item(0).text() == 'Seen by the guest'
    panel.close_down()


def test_a_playlist_is_refreshed_and_edited_with_the_chosen_login(monkeypatch, tvh):
    from tvhplayer.core.playlist_source import PlaylistSource

    host = Host(FIRST, SECOND)
    source = PlaylistSource('News', 'http://x/a.m3u', FIRST['url'])
    host.playlist_sources = lambda: [source]
    host.playlist_job = lambda _source: None
    host.is_playlist_busy = lambda _source: False
    # The app itself takes the first with that address.
    host.server_for_playlist = lambda _source: FIRST
    monkeypatch.setattr(server_sources.SourcesPanel, 'read_server', lambda _panel: None)
    started = []
    monkeypatch.setattr(server_playlists.PlaylistJob, 'start', lambda job: started.append(job.server['username']))
    panel = server_sources.SourcesPanel(host)
    panel.show_server(SECOND)
    _open(panel)
    panel.refresh_btn.click()
    panel.playlist.edit_btn.click()
    assert panel.playlist.editor.form.server()['username'] == 'guest' and started == ['guest']
    panel.close_down()


@pytest.mark.parametrize('answer', ['late', 'failed', 'empty'])
def test_a_place_chosen_for_one_server_is_not_scanned_on_another(tvh, monkeypatch, answer):
    release, real = threading.Event(), server_tuners.scan_regions
    tvh.stick('usb', 'dvbt')
    window = add_source.AddSourceDialog(Host(SERVER, OTHER))
    window.source_page.tuner_radio.click()
    _until(lambda: window.devices)
    window.next()
    page = window.tuner_page
    _until(lambda: not page._reading)
    _choose(page.place, 'Crystal Palace')
    assert window.next_btn.isEnabled()

    def regions(admin, kind, canonical=False):
        release.wait(10)
        if answer == 'failed':
            raise TvhError('refused')
        return [] if answer == 'empty' else real(admin, kind, canonical=canonical)

    patch_all(monkeypatch, 'scan_regions', regions)
    window.back()
    window.source_page.server_combo.setCurrentIndex(1)
    _until(lambda: window.devices)
    window.next()
    try:
        assert window.page is page and page._reading and not window.next_btn.isEnabled()
        window.next()
        assert window.scan_page is None
    finally:
        release.set()
    _until(lambda: not page._reading)
    assert not window.next_btn.isEnabled() and page.chosen_places() == []
    if answer == 'late':
        _choose(page.place, 'Winter Hill')
        assert window.next_btn.isEnabled()
    window.reject()


@pytest.mark.parametrize('answer', ['failed', 'none', 'changed'])
def test_looking_again_forgets_the_tuners_found_before(tvh, monkeypatch, answer):
    release, real = threading.Event(), add_source.read_tuners
    patch_all(monkeypatch, 'DISCOVERY_WAIT_SECONDS', 0)
    tvh.stick('usb', 'dvbt')
    window = add_source.AddSourceDialog(Host(SERVER), server=SERVER, fixed=True)
    page = window.source_page
    _until(lambda: window.devices)
    assert window.next_btn.isEnabled()

    def again(admin):
        release.wait(10)
        if answer == 'failed':
            raise TvhError('refused')
        return real(admin)

    patch_all(monkeypatch, 'read_tuners', again)
    page.look_again()
    page.look_again()
    assert window.devices == [] and not window.next_btn.isEnabled()
    window.next()
    assert window.page is page
    tvh.children['root'].remove('usb')
    if answer == 'changed':
        tvh.stick('usb 2', 'dvbt')
    release.set()
    _until(lambda: not page._looking)
    assert window.next_btn.isEnabled() is (answer == 'changed')
    if answer == 'changed':
        window.next()
        assert [row.device.uuid for row in window.tuner_page.device_rows] == ['usb 2']
    window.reject()


class Manager(Host):
    """A main window with saved playlists and a server in use."""

    def __init__(self, *servers, current=None):
        super().__init__(*servers)
        self.current = current or (servers[0] if servers else None)
        self.saved = []

    def current_server(self):
        return self.current

    def playlist_sources(self):
        return list(self.saved)

    def server_for_playlist(self, source):
        return next((server for server in self.targets if server['url'] == source.server), None)

    def playlist_job(self, _source):
        return None

    def is_playlist_busy(self, _source):
        return False

    def forget_playlist_source(self, data):
        self.saved = [source for source in self.saved if source.name != data['name']]


def _names(dialog):
    return [dialog.panel.source_list.item(row).text() for row in range(dialog.panel.source_list.count())]


class Shown(QDialog):
    """A window with the networks of a server, as in TV Sources."""

    def __init__(self, host, server=None, orphans=False):
        super().__init__()
        self.view = server_sources.NetworksView(host, self)
        self.panel = self.view.panel
        layout = QVBoxLayout(self)
        layout.addWidget(self.view)
        self.resize(760, 700)
        self.view.show_server(None if orphans else server or host.current, orphans=orphans)

    def done(self, result):
        self.view.close_down()
        super().done(result)


def test_the_networks_of_another_server_are_listed(tvh):
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Cameras'}
    dialog = Shown(Manager(SERVER, OTHER, current=OTHER))
    assert dialog.panel._server == OTHER
    _until(lambda: _names(dialog) == ['Cameras'])
    dialog.view.show_server(SERVER)
    assert dialog.panel._server == SERVER and _names(dialog) == []
    _until(lambda: _names(dialog) == ['Cameras'])
    dialog.reject()


def test_networks_of_removed_servers_can_be_forgotten(tvh):
    from tvhplayer.core.playlist_source import PlaylistSource

    host = Manager(SERVER)
    left = PlaylistSource('Old', 'http://x/old.m3u', 'http://gone:9981')
    host.saved = [left]
    dialog, ended = Shown(host, orphans=True), []
    dialog.view.busy_changed.connect(lambda: ended.append(True))
    dialog.view.open_network(left)
    assert dialog.panel.page_title.text() == 'Old' and not dialog.panel.playlist.edit_btn.isEnabled()
    dialog.panel.remove_btn.click()
    assert host.saved == [] and ended and _names(dialog) == []
    dialog.reject()


def test_a_server_that_cannot_be_reached_can_be_tried_again(tvh, monkeypatch):
    from tvhplayer.core.errors import TvhConnectionError
    from tvhplayer.core.playlist_source import PlaylistSource

    real, down = server_sources.read_sources, [True]

    def read(*args):
        if down[0]:
            raise TvhConnectionError("HTTPConnectionPool(host='tv.lan', port=9981): Max retries exceeded")
        return real(*args)

    patch_all(monkeypatch, 'read_sources', read)
    host = Manager(SERVER)
    dialog = Shown(host)
    panel = dialog.panel
    _until(lambda: panel.note_title.text() == 'Living Room does not answer.')
    assert panel.note_text.text() == 'Check that it is on, and that its address is right.'
    assert panel.note_btn.text() == '&Try Again' and not panel.note_btn.isHidden()
    down[0] = False
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Cameras'}
    panel.note_btn.click()
    assert panel.note_btn.isHidden() and panel.note_text.text() == 'Reading the networks…'
    _until(lambda: _names(dialog) == ['Cameras'])
    dialog.reject()
    # Its playlists are known here all the same.
    down[0] = True
    host.saved = [PlaylistSource('News', 'http://x/a.m3u', SERVER['url'])]
    dialog = Shown(host)
    _until(lambda: dialog.panel.status_label.text() == 'The server cannot be reached.')
    assert _names(dialog) == ['News']
    dialog.reject()


def test_the_built_in_server_is_started_from_its_sources(tvh):
    from PyQt6.QtCore import QObject, pyqtSignal

    class Supervisor(QObject):
        status_changed = pyqtSignal(str)
        status = 'stopped'

        def is_running(self):
            return self.status == 'running'

    built_in = {'name': 'Built-in Server', 'url': '', 'builtin': True}
    host = Manager(built_in)
    host.builtin = Supervisor()
    asked = []
    host.ensure_server_ready = lambda _server, ready, failed: asked.append((ready, failed))
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Cameras'}
    dialog = Shown(host)
    panel = dialog.panel
    assert panel.note_text.text() == 'The networks appear here once Built-in Server is running.'
    assert panel.note_btn.text() == '&Start Server' and panel.add_btn.isHidden()
    panel.note_btn.click()
    assert len(asked) == 1 and panel.note_text.text() == 'Built-in Server is starting…' and panel.note_btn.isHidden()
    asked[0][1]('It could not start.')
    assert panel.note_text.text() == 'It could not start.' and panel.note_btn.text() == '&Try Again'
    panel.note_btn.click()
    host.builtin.status = 'running'
    host.targets = [dict(built_in, url='http://127.0.0.1:20000')]
    asked[1][0](host.targets[0])
    _until(lambda: _names(dialog) == ['Cameras'])
    assert panel._server['url'] == 'http://127.0.0.1:20000'
    dialog.reject()
    # An answer after closing changes nothing.
    asked[1][1]('Late.')
    host.builtin.status_changed.emit('stopped')
    QApplication.processEvents()
    assert _names(dialog) == ['Cameras']


def test_every_source_shows_its_type(tvh):
    from tvhplayer.core.playlist_source import PlaylistSource

    _aerial(tvh)
    for uuid, node_class in (('list', 'iptv_auto_network'), ('hand', 'iptv_network'), ('odd', 'dvb_network_isdb_c')):
        tvh.nodes[uuid] = {'class': node_class, 'networkname': uuid}
    host = Host(SERVER)
    mine = [PlaylistSource(name, f'http://x/{name}', SERVER['url'], source_type=kind)
            for name, kind in (('a', 'm3u'), ('b', 'xc'), ('c', 'stalker'))]
    host.playlist_sources = lambda: mine
    host.playlist_job = lambda _source: None
    host.is_playlist_busy = lambda _source: False
    host.server_for_playlist = lambda _source: SERVER
    panel = server_sources.SourcesPanel(host)
    panel.show_server(SERVER)
    _until(lambda: panel.source_list.count() == 7)
    rows = [panel.source_list.item(row) for row in range(7)]
    assert [(row.text(), row.data(sources_panel.TYPE_ROLE)) for row in rows] == [
        ('Antenna, Crystal Palace', 'DVB-T'), ('a', 'Playlist'), ('b', 'Xtream Codes'), ('c', 'Stalker portal'),
        ('hand', 'IPTV'), ('list', 'Playlist'), ('odd', 'ISDB-C')]
    assert [row.data(sources_panel.KIND_ROLE) for row in rows] == ['aerial', *['playlist'] * 3, 'iptv', 'iptv', 'iptv']
    assert rows[0].data(Qt.ItemDataRole.AccessibleTextRole).startswith('Antenna, Crystal Palace, Antenna, DVB-T, 2 channels')
    panel.close_down()


def test_the_languages_of_a_server_are_set_where_its_sources_are(tvh):
    host = Manager(dict(SERVER, audio_language='fr'), OTHER)
    host.config = {'audio_language': 'de', 'subtitle_language': 'off'}
    changes, told = [], []
    host.set_server_language = lambda server, key, value: changes.append((server['name'], key, value))
    dialog = Shown(host)
    languages = dialog.panel.languages
    dialog.view.languages_changed.connect(lambda: told.append(True))
    combos = languages.audio_combo, languages.subtitles_combo
    assert [combo.currentText() for combo in combos] == ['French', 'Default']
    assert [combo.toolTip() for combo in combos] == ['Default: German, as in Settings', 'Default: Off, as in Settings']
    # Showing another server changes nothing.
    dialog.view.show_server(OTHER)
    assert [combo.currentText() for combo in combos] == ['Default'] * 2 and changes == []
    # Each is taken at once, and by itself.
    combos[1].setCurrentText('Automatic')
    combos[0].setCurrentText('Italian')
    combos[0].setCurrentText('Default')
    assert changes == [('Office', 'subtitle_language', ''), ('Office', 'audio_language', 'it'), ('Office', 'audio_language', None)]
    assert len(told) == 3
    dialog.reject()


def test_enter_works_in_a_list_where_qt_activates_nothing(qapp):
    # As on macOS: only our own handling is there, without itemActivated.
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QListWidget

    from tvhplayer.two_line_list import on_enter

    rows, pressed = QListWidget(), []
    rows.addItems(['a', 'b'])
    on_enter(rows, lambda: pressed.append(rows.currentRow()))
    rows.setCurrentRow(0)
    # Not shown, and so not the active window either.
    QTest.keyClick(rows, Qt.Key.Key_Return)
    QTest.keyClick(rows, Qt.Key.Key_Down)
    QTest.keyClick(rows, Qt.Key.Key_Enter)
    assert pressed == [0, 1]


def test_escape_answers_the_question_and_leaves_the_window_open(tvh):
    from PyQt6.QtTest import QTest

    _aerial(tvh)
    dialog = Shown(Manager(SERVER))
    dialog.show()
    panel = dialog.panel
    _until(lambda: panel.source_list.count())
    QTest.keyClick(panel.source_list, Qt.Key.Key_Return)
    assert panel.page_title.text() == 'Antenna, Crystal Palace'
    panel.remove_btn.click()
    QTest.keyClick(panel.confirm.keep_btn, Qt.Key.Key_Escape)
    assert panel.confirm.isHidden() and dialog.isVisible() and len(tvh.list_networks()) == 1
    dialog.reject()


@pytest.mark.parametrize('location, kind, title, words', [
    ('http://x.tv/get.php?username=me&password=secret', 'm3u', 'Address', 'http://x.tv/get.php?…'),
    ('https://me:secret@x.tv/a.m3u', 'm3u', 'Address', 'https://x.tv/a.m3u'),
    ('/home/me/a.m3u', 'm3u', 'File', '/home/me/a.m3u'),
    ('C:\\TV\\a.m3u', 'm3u', 'File', 'C:\\TV\\a.m3u'),
])
def test_the_page_does_not_show_a_password(location, kind, title, words):
    from tvhplayer.core.playlist_source import PlaylistSource

    assert source_pages.address_words(PlaylistSource('a', location, 'x', source_type=kind)) == (title, words)


def test_the_buttons_of_the_window_are_whole_at_its_smallest(tvh, monkeypatch):
    monkeypatch.setattr(server_guide_dialogs.ChannelGuides, 'start', lambda *_args: None)
    here = {'name': 'Here', 'url': 'http://127.0.0.1:9981'}
    tvh.nodes['web'] = {'class': 'iptv_network', 'networkname': 'Cameras'}
    dialog = Shown(Manager(here, OTHER))
    font = dialog.font()
    font.setPointSizeF(font.pointSizeF() * 1.4)
    dialog.setFont(font)
    dialog.show()
    panel = dialog.panel
    _until(lambda: panel.source_list.count())
    dialog.resize(dialog.minimumSizeHint())
    for button in (panel.add_btn, panel.languages.subtitles_combo, panel.guide_btn):
        _until(lambda: button.isVisible() and button.mapTo(dialog, button.rect().topRight()).x() < dialog.width() - 5)
        assert button.width() >= button.sizeHint().width()
    dialog.reject()


def test_an_answer_for_a_window_that_is_gone_does_not_crash():
    """Python cleared the window's code on the worker's thread, and Qt still delivered the answer to it."""
    import subprocess
    import sys

    script = '''
import gc, threading, time
from PyQt6.QtCore import QCoreApplication
from tvhplayer import source_widgets

class Admin:
    def __init__(self, _server): pass
    def __enter__(self): return self
    def __exit__(self, *_exc): pass

app = QCoreApplication([])
source_widgets.TvhAdmin = Admin
gc.disable()

class Window:
    def __init__(self):
        self.calls = source_widgets.Calls(self)
        self.answers = []

for _ in range(20):
    window, sent = Window(), threading.Event()
    window.calls.start({}, lambda _admin: 'answer', lambda *answer, window=window: window.answers.append(answer))
    while any(thread.name == 'setup-call' for thread in threading.enumerate()):
        time.sleep(0.001)
    # The answer waits for the event loop. The window is closed, and cleared by another thread.
    del window
    cleaner = threading.Thread(target=gc.collect)
    cleaner.start()
    cleaner.join()
    app.processEvents()
print('fine')
'''
    done = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.strip()) == (0, 'fine'), done.stderr[-2000:]


def _sliding(tvh):
    _aerial(tvh)
    dialog = Shown(Manager(SERVER))
    dialog.show()
    _until(lambda: dialog.panel.source_list.count())
    return dialog, dialog.panel, dialog.panel.stack


def test_the_page_of_a_source_slides_in_and_out(tvh):
    from PyQt6.QtTest import QTest

    dialog, panel, stack = _sliding(tvh)
    _open(panel)
    # The page is there at once; a second click does not reach what came under the pointer.
    assert stack.is_sliding() and stack.currentWidget() is panel._page_view and not stack._slide.back
    where = panel.remove_btn.mapTo(stack, panel.remove_btn.rect().center())
    assert stack.childAt(where) is stack._slide
    QTest.mouseClick(stack._slide, Qt.MouseButton.LeftButton, pos=where)
    assert panel.confirm.isHidden()
    _until(lambda: not stack.is_sliding())
    panel.back_btn.click()
    assert stack.is_sliding() and stack._slide.back and stack.currentWidget() is panel._list_view
    # In again before it is out, and back before that has begun.
    _open(panel)
    panel.back()
    assert len(stack.findChildren(type(stack._slide), options=Qt.FindChildOption.FindDirectChildrenOnly)) >= 1
    _until(lambda: not stack.is_sliding())
    assert stack.currentWidget() is panel._list_view and panel.source_list.isVisible()
    # Closed on the way.
    _open(panel)
    dialog.reject()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.005)


def test_nothing_slides_where_animations_are_off(tvh, monkeypatch):
    dialog, panel, stack = _sliding(tvh)
    monkeypatch.setattr(stack, 'style', lambda: SimpleNamespace(styleHint=lambda *_args: 0))
    _open(panel)
    assert not stack.is_sliding() and stack.currentWidget() is panel._page_view
    panel.back()
    assert not stack.is_sliding() and stack.currentWidget() is panel._list_view
    monkeypatch.undo()
    dialog.reject()


def test_resizing_the_window_ends_a_slide(tvh):
    dialog, panel, stack = _sliding(tvh)
    _open(panel)
    dialog.resize(dialog.width() + 60, dialog.height())
    _until(lambda: not stack.is_sliding(), timeout=0.15)
    dialog.reject()


def test_a_stick_is_called_by_its_name_not_its_path(tvh):
    # As Tvheadend names them.
    for number in range(2):
        tvh.add(f'a{number}', 'linuxdvb_adapter', f'/dev/dvb/adapter{number} [Sony CXD2880 #{number}]')
        for kind, words in (('dvbt', 'DVB-T'), ('dvbc', 'DVB-C')):
            tvh.add(f'a{number}{kind}', f'linuxdvb_frontend_{kind}', f'Sony CXD2880 #{number} : {words} #0', f'a{number}', networks=[])
    tvh.add('old', 'linuxdvb_adapter', '/dev/dvb/adapter7')
    tvh.add('oldt', 'linuxdvb_frontend_dvbt', 'Old Stick #7 : DVB-T #0', 'old', networks=[])
    # Of two alike the number tells them apart; of one it says nothing.
    names = ['Sony CXD2880 #0', 'Sony CXD2880 #1', 'Old Stick']
    window = _at_tuners(tvh)
    assert [box.name.text() for box in window.source_page.found.findChildren(server_tuners.TunerBox)] == names
    rows = window.tuner_page.device_rows
    assert [row.device.name for row in rows] == names and [chip.name.text() for row in rows for chip in row.chips] == ['DVB-T'] * 3
    window.reject()


def test_each_tuner_of_a_device_is_shown_where_tuners_are_chosen(tvh):
    # A device with two tuners read as one.
    tvh.stick('usb', 'dvbt', 'dvbc')
    [net] = create_networks(tvh, [_place('DVB-T', 'Crystal Palace')], read_tuners(tvh))
    tvh.found(net, 1)
    tvh.add('hdhr', 'tvhdhomerun_client', 'HDHomeRun(1240C1F5) - 192.168.8.148')
    for index in range(2):
        tvh.add(f'h{index}', 'tvhdhomerun_frontend_dvbt', f'HDHomeRun DVB-T Tuner #{index} (192.168.8.148)', 'hdhr', networks=[net])
    expected = [('usb', ['dvbt']), ('HDHomeRun 1240C1F5', ['DVB-T Tuner #0', 'DVB-T Tuner #1'])]

    def shown(rows):
        return [(row.device.name, [chip.name.text() for chip in row.chips]) for row in rows]

    panel = _aerial_page(tvh)
    # Only those that receive this kind of source.
    assert shown(panel.tuners.rows) == expected
    row = panel.tuners.rows[1]
    assert row.where.text() == 'On your network, 192.168.8.148' and row.check.accessibleName() == 'HDHomeRun 1240C1F5'
    # A click anywhere on the card counts.
    from PyQt6.QtTest import QTest

    assert row.check.isChecked()
    QTest.mouseClick(row.chips[0], Qt.MouseButton.LeftButton)
    assert not row.check.isChecked()
    _until(lambda: not tvh.nodes['h0']['networks'] and not tvh.nodes['h1']['networks'])
    panel.close_down()
    window = _at_tuners(tvh)
    assert shown(window.tuner_page.device_rows) == expected
    window.show()
    _until(lambda: all(chip.isVisible() and chip.geometry().bottom() < row.height()
                       for row in window.tuner_page.device_rows for chip in row.chips))
    window.reject()


def _name(panel, name, key=Qt.Key.Key_Return):
    """Click the title, type, and press Enter."""
    from PyQt6.QtTest import QTest

    QTest.mouseClick(panel.page_title, Qt.MouseButton.LeftButton)
    assert not panel.title_edit.isHidden() and panel.page_title.isHidden()
    panel.title_edit.setText(name)
    QTest.keyClick(panel.title_edit, key)
    assert panel.title_edit.isHidden() and not panel.page_title.isHidden()


def test_an_antenna_is_renamed_by_clicking_its_title(tvh):
    net, _source = _aerial(tvh)
    host = Host(SERVER)
    panel = _aerial_page(tvh, host)
    assert panel.page_title.toolTip().endswith('Click to rename')
    # Escape leaves it, and nothing typed sends nothing.
    _name(panel, 'No', Qt.Key.Key_Escape)
    _name(panel, 'Antenna, Crystal Palace')
    assert host.places is None and panel.page_title.text() == 'Antenna, Crystal Palace'
    _name(panel, '  Rooftop  mast ')
    # Shown at once.
    assert panel.page_title.text() == 'Rooftop mast'
    _until(lambda: tvh.nodes[net]['networkname'] == 'Rooftop mast' and not panel._new_name and not panel._reading)
    assert host.places == {net: 'DVB-T uk-CrystalPalace'}
    assert panel.page_title.text() == 'Rooftop mast' == panel.selected().name and panel.stack.currentWidget() is panel._page_view
    panel.page_title.clicked.emit()
    assert panel.title_edit.selectedText() == 'Rooftop mast' and panel.title_edit.placeholderText() == 'Antenna, Crystal Palace'
    panel.title_edit.ended.emit(False)
    # Emptied, it has its usual one again, on the server too.
    _name(panel, '')
    _until(lambda: tvh.nodes[net]['networkname'] == 'DVB-T uk-CrystalPalace' and not panel._reading and not panel._new_name)
    assert panel.page_title.text() == 'Antenna, Crystal Palace'
    panel.close_down()


def test_leaving_the_title_keeps_the_name_and_escape_does_not_close_the_window(tvh):
    from PyQt6.QtTest import QTest

    net, _source = _aerial(tvh)
    dialog = Shown(Manager(SERVER))
    dialog.show()
    panel = dialog.panel
    _until(lambda: panel.source_list.count())
    _open(panel)
    _until(lambda: not panel.stack.is_sliding())
    panel.page_title.setFocus()
    QTest.keyClick(panel.page_title, Qt.Key.Key_Return)
    QTest.keyClick(panel.title_edit, Qt.Key.Key_Escape)
    assert dialog.isVisible() and panel.title_edit.isHidden()
    below = panel.dot_label.mapTo(panel, QPoint(0, 0))
    QTest.mouseClick(panel.page_title, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert panel.dot_label.mapTo(panel, QPoint(0, 0)) == below
    panel.title_edit.setText('Rooftop')
    panel.scan_btn.setFocus()
    assert panel.title_edit.isHidden() and panel.page_title.text() == 'Rooftop'
    _until(lambda: tvh.nodes[net]['networkname'] == 'Rooftop')
    dialog.reject()


def test_a_source_the_server_has_by_itself_is_renamed_by_its_title(tvh):
    panel = _by_hand(tvh, 'http://list.example/a.m3u')
    _until(lambda: panel.settings.edit_btn.isEnabled())
    _name(panel, '')
    assert panel.page_title.text() == 'German'
    _name(panel, 'Radio')
    _until(lambda: tvh.nodes['web']['networkname'] == 'Radio' and not panel._reading and not panel._new_name)
    # The editor further down knows it.
    panel.settings.edit_btn.click()
    assert panel.settings.name_input.text() == 'Radio'
    panel.close_down()


def test_a_named_antenna_is_not_added_twice(tvh):
    net, _source = _aerial(tvh)
    host = Host(SERVER)
    panel = _aerial_page(tvh, host)
    _name(panel, 'Rooftop')
    _until(lambda: tvh.nodes[net]['networkname'] == 'Rooftop' and not panel._reading and not panel._new_name)
    # Scanning for the place it has replaces nothing.
    panel.scan_btn.click()
    step = panel.step
    step.other_radio.click()
    _until(lambda: step.picker.country_combo.count())
    _choose(step.picker, 'Crystal Palace')
    step.scan_btn.click()
    _until(lambda: step.view.finished)
    assert tvh.scanned == [net] and [row['uuid'] for row in tvh.list_networks()] == [net] and len(tvh.channels) == 2
    panel.close_down()
    # Added again, it is only scanned.
    place = _place('DVB-T', 'Crystal Palace')
    prepared = prepare_networks(tvh, [place], read_tuners(tvh), host.places)
    assert (prepared.networks, prepared.made) == ([net], []) and tvh.nodes[net]['networkname'] == 'Rooftop'
    # Another place is another source.
    assert prepare_networks(tvh, [_place('DVB-T', 'Winter Hill')], read_tuners(tvh), host.places).made


def test_add_source_knows_the_places_of_named_antennas(tvh):
    net, _source = _aerial(tvh)
    tvh.nodes[net]['networkname'] = 'Rooftop'
    host = Host(SERVER)
    host.places = {net: 'DVB-T uk-CrystalPalace'}
    window = add_source.AddSourceDialog(host, server=SERVER, fixed=True)
    window.source_page.tuner_radio.click()
    _until(lambda: window.devices)
    window.next()
    _until(lambda: not window.tuner_page._reading)
    _choose(window.tuner_page.place, 'Crystal Palace')
    window.next()
    _until(lambda: window.scan_page.view.finished)
    assert [row['uuid'] for row in tvh.list_networks()] == [net] and tvh.nodes[net]['networkname'] == 'Rooftop'
    window.reject()


def test_a_name_the_server_refuses_or_gave_itself(tvh, monkeypatch):
    net, _source = _aerial(tvh)
    # Named in the web interface: its place is not known, so there is no usual name to go back to.
    tvh.nodes[net]['networkname'] = 'Attic'
    panel = _aerial_page(tvh)
    _name(panel, '')
    assert panel.page_title.text() == 'Attic' and not panel._new_name
    patch_all(monkeypatch, 'change_source', lambda *_args: (_ for _ in ()).throw(TvhError('refused')))
    _name(panel, 'Loft')
    _until(lambda: panel.status_label.text() == 'Could not rename Attic: refused')
    assert panel.page_title.text() == 'Attic' and tvh.nodes[net]['networkname'] == 'Attic'
    panel.close_down()


def test_a_name_is_kept_when_the_page_is_left_while_saving(tvh, monkeypatch):
    net, _source = _aerial(tvh)
    release, real = threading.Event(), server_sources.change_source
    patch_all(monkeypatch, 'change_source', lambda *args: release.wait(10) and real(*args))
    panel = _aerial_page(tvh)
    _name(panel, 'Rooftop')
    panel.back()
    release.set()
    _until(lambda: _rows(panel) == ['Rooftop'])
    panel.close_down()


def test_which_place_a_name_stands_for():
    old = 'DVB-T uk-CrystalPalace'
    assert place_of(old) == old and place_of('Rooftop', old) == old and place_of('Rooftop') == ''
    # Put back or changed on the server, that counts and not what was remembered.
    assert place_of('DVB-T uk-WinterHill', old) == 'DVB-T uk-WinterHill'
    assert place_of('DVB-S Astra 28.2°E') == 'DVB-S Astra 28.2°E'
    # A name of the user's that only starts like one.
    assert place_of('DVB-T on the roof', old) == old


def test_an_answer_after_the_window_is_deleted_is_dropped():
    """Deleted without being closed, as with its parent: the answer went to a list that was gone."""
    from PyQt6 import sip
    from PyQt6.QtWidgets import QWidget

    owner, go_on, asked, answers = QWidget(), threading.Event(), threading.Event(), []
    calls = source_widgets.Calls(owner)

    def ask(*_server):
        asked.set()
        assert go_on.wait(5)
        return 'late'

    calls.start(SERVER, ask, lambda result, error: answers.append((result, error)))
    assert asked.wait(5)
    sip.delete(owner)
    go_on.set()
    _until(lambda: not calls._running)
    assert answers == []
