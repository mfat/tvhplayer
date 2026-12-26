import functools
import http.server
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request

import pytest

from builds import needs_servers

needs_servers()

from tvhplayer.local_server import find_bundled_binary
from tvhplayer.core.errors import PlaylistError, TvhAuthError, TvhConnectionError
from tvhplayer.core.playlist import SkippedEntry, parse_playlist
from tvhplayer.core.stream_commands import ffmpeg_command, ffmpeg_input, plan_channels
from tvhplayer.core.playlist_sync import (
    failed_channels, retest_entry, NETWORK_CONF, NOT_WORKING, SyncResult, check_message, error_message,
    ffmpeg_for_server, provider_changes, health_counts, mux_conf, remove_playlist, result_message, show_all_channels,
    sync_playlist, update_provider, wait_for_checks, BUSY_SERVER_SECONDS,
)
from tvhplayer.core.playlist_source import choose_channels, chosen_plans
from tvhplayer.core.saved_servers import server_key
from tvhplayer.core.playlist_source import MAX_STREAMS, PlaylistSource, find_source, unique_name
from tvhplayer.core.tvh_admin import TvhAdmin
from tvhplayer.core.xmltv import load_guide


class FakeAdmin:
    """New and rescanned muxes stay pending until ``finish_scans``."""

    def __init__(self, dead=(), bouquets=True):
        self.bouquets = bouquets
        self.channels = {}
        self.tags = {}
        self.networks = {}
        self.muxes = {}
        self.services = {}
        self.saved = []
        self.deleted = []
        self.mapped = []
        self.scanned = []
        self.created_batches = []
        self.orphans_cleared = []
        self.dead = set(dead)
        self._next = 0

    def _uuid(self):
        self._next += 1
        return f'u{self._next}'

    def check_admin(self):
        pass

    def network_exists(self, uuid):
        return uuid in self.networks

    def create_network(self, conf):
        uuid = self._uuid()
        self.networks[uuid] = conf
        return uuid

    def update_network(self, uuid, conf):
        self.networks[uuid].update(conf)

    def has_network_bouquets(self, network_uuid):
        return self.bouquets

    def list_channels(self):
        return [dict(row, uuid=uuid) for uuid, row in self.channels.items()]

    def create_channel(self, conf):
        uuid = self._uuid()
        self.channels[uuid] = conf
        return uuid

    def list_channel_tags(self):
        return [{'uuid': uuid, 'name': name} for uuid, name in self.tags.items()]

    def create_channel_tag(self, conf):
        uuid = self._uuid()
        self.tags[uuid] = conf['name']
        return uuid

    def channel_names(self):
        """Names of the channels on a server without bouquets, from their services."""
        return sorted(
            self.muxes[self.services[service]['multiplex_uuid']]['iptv_sname']
            for row in self.channels.values() for service in row['services']
            if service in self.services and self.services[service]['multiplex_uuid'] in self.muxes
        )

    def list_muxes(self, network_uuid, fields=None):
        return [dict(row, uuid=uuid) for uuid, row in self.muxes.items() if row['network_uuid'] == network_uuid]

    def create_mux(self, network_uuid, conf):
        uuid = self._uuid()
        self.muxes[uuid] = dict(conf, network_uuid=network_uuid, name=conf['iptv_sname'], scan_state=1, scan_result=0)
        self.services[f's{uuid}'] = {'multiplex_uuid': uuid, 'enabled': True, 'channel': [f'c{uuid}']}
        return uuid

    def create_muxes(self, network_uuid, confs):
        self.created_batches.append(len(confs))
        return [self.create_mux(network_uuid, conf) for conf in confs]

    def mux_state(self, uuid):
        return dict(self.muxes.get(uuid) or {})

    def list_services(self, mux_uuids, fields=None, network_uuid=""):
        return [dict(row, uuid=uuid) for uuid, row in self.services.items() if row['multiplex_uuid'] in mux_uuids]

    def scan_network(self, network_uuid):
        self.scanned.append(network_uuid)
        for row in self.muxes.values():
            if row['network_uuid'] == network_uuid:
                row['scan_state'] = 1

    def scan_muxes(self, uuids):
        self.scanned.extend(uuids)
        for uuid in uuids:
            self.muxes[uuid]['scan_state'] = 1

    def finish_scans(self):
        for row in self.muxes.values():
            if row['scan_state']:
                row['scan_state'] = 0
                row['scan_result'] = 2 if row['name'] in self.dead else 1

    def visible(self):
        """Names whose channel the bouquet would show."""
        return sorted(
            self.muxes[row['multiplex_uuid']]['name'] for row in self.services.values()
            if row['enabled'] and row['multiplex_uuid'] in self.muxes
        )

    def save(self, nodes):
        self.saved.extend(nodes)
        for node in nodes:
            target = self.services if node['uuid'] in self.services else self.muxes
            target[node['uuid']].update({k: v for k, v in node.items() if k != 'uuid'})

    def delete(self, uuids):
        self.deleted.extend(uuids)
        for uuid in uuids:
            if uuid in self.muxes:
                # Tvheadend 4.2 keeps a channel whose service is deleted.
                for service in [key for key, row in self.services.items() if row['multiplex_uuid'] == uuid]:
                    del self.services[service]
                    for row in self.channels.values():
                        row['services'] = [other for other in row['services'] if other != service]
            self.channels.pop(uuid, None)
            self.muxes.pop(uuid, None)
            self.networks.pop(uuid, None)

    def delete_unused_tags(self, names):
        self.tags_deleted = list(names)

    def map_network_bouquet(self, network_uuid):
        self.mapped.append(network_uuid)

    def delete_orphan_channels(self, network_uuid):
        self.orphans_cleared.append(network_uuid)
        return 0

    def delete_network(self, network_uuid):
        self.delete([uuid for uuid, row in self.muxes.items() if row['network_uuid'] == network_uuid])
        self.delete([network_uuid])


def _plans(text, ffmpeg='/usr/bin/ffmpeg'):
    plans, _skipped = plan_channels(parse_playlist(text), ffmpeg, 'List')
    return plans


FIRST = (
    '#EXTM3U\n'
    '#EXTINF:-1 tvg-id="a" tvg-chno="1",A\nhttp://x/a.ts\n'
    '#EXTINF:-1 tvg-id="b" tvg-chno="2",B\nhttp://x/b.ts\n'
)


def test_a_big_import_saves_its_channel_map_every_few_seconds_not_every_few_channels():
    # Each save copies the whole map and wrote the settings on the UI thread:
    # every 50 channels made a big import stutter more the further it got.
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://x/{i}.ts\n' for i in range(2000))
    now = [0.0]

    def clock():
        # Each mux takes a millisecond to create.
        now[0] += 0.001
        return now[0]

    checkpoints = []
    sync_playlist(admin, source, _plans(text), checkpoint=lambda: checkpoints.append(len(source.muxes)), clock=clock)
    during = [count for count in checkpoints if 0 < count < 2000]
    # About 4 seconds of creating: none in between, and the full map at the end.
    assert len(during) == 0
    assert checkpoints[-1] == 2000

    now[0] = 0.0
    slow = [0.0]

    def slow_clock():
        slow[0] += 0.01
        return slow[0]

    other = PlaylistSource('Other', 'http://x/other.m3u', 'builtin')
    checkpoints.clear()
    sync_playlist(admin, other, _plans(text), checkpoint=lambda: checkpoints.append(len(other.muxes)), clock=slow_clock)
    during = [count for count in checkpoints if 0 < count < 2000]
    # About 20 seconds of creating: a save every 5 seconds or so.
    assert 2 <= len(during) <= 5


def test_first_import_creates_muxes_in_save_batches():
    from tvhplayer.core.tvh_admin import SAVE_BATCH

    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    count = SAVE_BATCH * 2 + 3
    text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://x/{i}.ts\n' for i in range(count))
    result = sync_playlist(admin, source, _plans(text), check=False)
    assert result.added == count
    assert len(source.muxes) == count
    assert admin.created_batches == [SAVE_BATCH, SAVE_BATCH, 3]


def test_partial_create_batch_keeps_created_muxes_then_fails():
    from tvhplayer.core.errors import TvhError
    from tvhplayer.core.tvh_admin import SAVE_BATCH

    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    count = SAVE_BATCH + 1
    text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://x/{i}.ts\n' for i in range(count))
    real = admin.create_muxes
    checkpoints = []

    def partial(network_uuid, confs):
        if len(confs) == SAVE_BATCH:
            return real(network_uuid, confs[:2])
        return real(network_uuid, confs)

    admin.create_muxes = partial
    with pytest.raises(TvhError, match='created 2 of'):
        sync_playlist(
            admin, source, _plans(text), check=False,
            checkpoint=lambda: checkpoints.append(dict(source.muxes)),
        )
    assert set(source.muxes) == {'id:c0', 'id:c1'}
    assert checkpoints and set(checkpoints[-1]) == {'id:c0', 'id:c1'}


def test_create_muxes_falls_back_when_server_rejects_a_list():
    from tvhplayer.core.errors import TvhError

    admin = TvhAdmin({'url': 'http://127.0.0.1:9'})
    calls = []

    def request(path, data=None, params=None):
        conf = data['conf']
        calls.append(conf)
        parsed = json.loads(conf)
        if isinstance(parsed, list):
            raise TvhError(f'HTTP 400 for {path}: bad request')
        return {'uuid': f'u{len(calls)}'}

    admin._request = request
    assert admin.create_muxes('net', [{'a': 1}, {'b': 2}]) == ['u2', 'u3']
    assert admin._mux_create_lists is False
    calls.clear()
    assert admin.create_muxes('net', [{'c': 3}, {'d': 4}]) == ['u1', 'u2']
    assert all(not conf.startswith('[') for conf in calls)


def test_create_muxes_keeps_lists_when_payload_also_fails_alone():
    from tvhplayer.core.errors import TvhError

    admin = TvhAdmin({'url': 'http://127.0.0.1:9'})

    def request(path, data=None, params=None):
        raise TvhError(f'HTTP 400 for {path}: invalid conf')

    admin._request = request
    with pytest.raises(TvhError, match='HTTP 400'):
        admin.create_muxes('net', [{'a': 1}, {'b': 2}])
    assert admin._mux_create_lists is True


def test_create_muxes_returns_partial_uuid_list():
    admin = TvhAdmin({'url': 'http://127.0.0.1:9'})
    admin._request = lambda path, data=None, params=None: {'uuid': ['a', 'b']}
    assert admin.create_muxes('net', [{}, {}, {}]) == ['a', 'b']


def test_first_import_creates_network_and_muxes():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    checkpoints = []
    result = sync_playlist(admin, source, _plans(FIRST), checkpoint=lambda: checkpoints.append(dict(source.muxes)))
    assert (result.added, result.updated, result.removed) == (2, 0, 0)
    network = admin.networks[source.network_uuid]
    assert network['networkname'] == 'List'
    assert network['service_sid'] == NETWORK_CONF['service_sid'] == 1
    assert set(source.muxes) == {'id:a', 'id:b'}
    assert checkpoints[-1] == source.muxes
    assert admin.mapped == [source.network_uuid]
    mux = admin.muxes[source.muxes['id:a']]
    assert mux['iptv_sname'] == 'A'
    assert mux['channel_number'] == '1'
    assert mux['epg'] == 0


def test_refresh_edits_in_place_adds_and_removes():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    a_uuid = source.muxes['id:a']
    second = (
        '#EXTM3U\n'
        '#EXTINF:-1 tvg-id="a" tvg-chno="1",A renamed\nhttp://x/a-new.ts\n'
        '#EXTINF:-1 tvg-id="c",C\nhttp://x/c.ts\n'
    )
    result = sync_playlist(admin, source, _plans(second))
    assert (result.added, result.updated, result.removed) == (1, 1, 1)
    assert source.muxes['id:a'] == a_uuid
    assert admin.muxes[a_uuid]['iptv_sname'] == 'A renamed'
    assert 'http://x/a-new.ts' in admin.muxes[a_uuid]['iptv_url']
    assert set(source.muxes) == {'id:a', 'id:c'}


def test_unchanged_refresh_writes_nothing():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    admin.finish_scans()
    wait_for_checks(admin, source, SyncResult())
    admin.saved.clear()
    result = sync_playlist(admin, source, _plans(FIRST))
    assert (result.added, result.updated, result.removed) == (0, 0, 0)
    assert admin.saved == []


@pytest.mark.parametrize("save_seconds, processing_seconds", [(0, 0), (1, 0), (1, 0.3)])
def test_large_url_edit_saves_batches_before_reporting_progress(save_seconds, processing_seconds):
    from tvhplayer.core.tvh_admin import SAVE_BATCH

    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://old.example/list.m3u', 'builtin')
    count = SAVE_BATCH * 2 + 3
    text = '#EXTM3U\n' + ''.join(
        f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://old.example/{i}.ts\n' for i in range(count)
    )
    sync_playlist(admin, source, _plans(text), check=False)
    original = dict(source.muxes)
    admin.finish_scans()
    admin.saved.clear()
    progress = []
    now = [0.0]
    batches = []
    save = admin.save

    def slow_save(nodes):
        batches.append(len(nodes))
        save(nodes)
        now[0] += save_seconds

    admin.save = slow_save

    def clock():
        now[0] += processing_seconds
        return now[0]

    def saved_progress(done, total):
        progress.append((done, total))
        assert len(admin.saved) == done
        assert all('new.example' in admin.muxes[node['uuid']]['iptv_url'] for node in admin.saved)

    source.location = source.location.replace('old.example', 'new.example')
    result = sync_playlist(
        admin, source, _plans(text.replace('old.example', 'new.example')),
        check=False, progress=saved_progress, clock=clock,
    )
    assert (result.added, result.updated, result.removed) == (0, count, 0)
    assert source.muxes == original
    assert batches == [SAVE_BATCH, SAVE_BATCH, 3]
    assert progress == [(SAVE_BATCH, count), (SAVE_BATCH * 2, count), (count, count)]



def test_update_without_checks_cancels_old_scans_only_in_this_playlist():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST), check=False)
    other = PlaylistSource('Other', 'http://x/other.m3u', 'builtin')
    sync_playlist(admin, other, _plans(FIRST), check=False)
    admin.muxes[source.muxes['id:a']]['scan_state'] = 3  # Active scan, not just pending.
    original = dict(source.muxes)
    admin.saved.clear()
    result = sync_playlist(admin, source, _plans(FIRST), check=False)
    assert (result.added, result.updated, result.removed) == (0, 0, 0)
    assert source.muxes == original
    assert admin.saved == [{'uuid': uuid, 'scan_state': 0} for uuid in original.values()]
    assert all(admin.muxes[uuid]['scan_state'] == 0 for uuid in original.values())
    assert all(admin.muxes[uuid]['scan_state'] == 1 for uuid in other.muxes.values())
    assert admin.scanned == []


def test_xtream_renames_after_5200_channels_reuse_existing_muxes():
    count = 6000
    old_text = '#EXTM3U\n' + ''.join(
        f'#EXTINF:-1,Channel {i}\nhttp://old.example/live/user/pass/{i}.ts\n'
        for i in range(count)
    )
    new_text = '#EXTM3U\n' + ''.join(
        f'#EXTINF:-1,{"Renamed" if i >= 5200 else "Channel"} {i}\n'
        f'http://new.example/live/user/newpass/{i}.m3u8\n'
        for i in range(count)
    )
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin', source_type='xc')
    sync_playlist(admin, source, _plans(old_text), check=False)
    original = dict(source.muxes)
    source.health['name:Channel 5200'] = {'status': 'failed', 'scan_result': 2}
    result = sync_playlist(admin, source, _plans(new_text), check=False)
    assert (result.added, result.updated, result.removed) == (0, count, 0)
    assert len(admin.muxes) == count
    for i in range(count):
        key = f'name:{"Renamed" if i >= 5200 else "Channel"} {i}'
        assert source.muxes[key] == original[f'name:Channel {i}']
    assert source.health['name:Renamed 5200']['status'] == 'failed'
    assert 'name:Channel 5200' not in source.health


@pytest.mark.parametrize('ambiguous_side', ['old', 'new', 'm3u'])
def test_stream_id_fallback_does_not_guess_for_ambiguous_or_m3u_entries(ambiguous_side):
    def text(names):
        return '#EXTM3U\n' + ''.join(
            f'#EXTINF:-1,{name}\nhttp://x/live/u/p/1.ts\n' for name in names
        )
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin', source_type='m3u' if ambiguous_side == 'm3u' else 'xc')
    sync_playlist(admin, source, _plans(text(['Old', 'Other'] if ambiguous_side == 'old' else ['Old'])), check=False)
    original = set(source.muxes.values())
    result = sync_playlist(admin, source, _plans(text(['New', 'Extra'] if ambiguous_side == 'new' else ['New'])), check=False)
    assert result.added == (2 if ambiguous_side == 'new' else 1)
    assert not original.intersection(source.muxes.values())


def test_partial_update_batch_does_not_hide_progress_during_new_channel_creation():
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin')
    sync_playlist(admin, source, _plans(FIRST), check=False)
    admin.finish_scans()
    admin.saved.clear()
    new = FIRST.replace('http://x/a.ts', 'http://x/new-a.ts') + ''.join(
        f'#EXTINF:-1,New {i}\nhttp://x/{i}.ts\n' for i in range(20)
    )
    now = [0.0]
    progress = []

    def clock():
        now[0] += 0.2
        return now[0]

    def report(done, total):
        # One unchanged channel, new channels already created, and saved edits.
        assert done <= 1 + len(admin.muxes) - 2 + len(admin.saved)
        progress.append(done)

    result = sync_playlist(admin, source, _plans(new), check=False, clock=clock, progress=report)
    assert (result.updated, result.added) == (1, 20)
    assert len([done for done in progress if done < 22]) >= 5
    assert progress[-1] == 22

def test_a_slow_small_import_shows_progress_while_it_adds_channels():
    # Creates flush on the progress timer; on a slow server a list shorter
    # than one save batch must not sit at nothing until the end.
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://x/{i}.ts\n' for i in range(20))
    now = [0.0]

    def clock():
        now[0] += 0.2
        return now[0]

    progress = []
    sync_playlist(admin, source, _plans(text), check=False, clock=clock,
                  progress=lambda done, total: progress.append(done))
    assert len([done for done in progress if done < 20]) >= 5
    assert progress[-1] == 20


def test_a_refresh_that_fails_part_way_retests_the_addresses_it_saved():
    # The saved streams match the playlist afterwards, so the next refresh
    # would not test them; they must not keep the old address's verdict.
    from tvhplayer.core.tvh_admin import SAVE_BATCH

    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    count = SAVE_BATCH * 2
    text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://x/{i}.ts\n' for i in range(count))
    sync_playlist(admin, source, _plans(text), check=False)
    admin.scanned.clear()
    saves = [0]
    save = admin.save

    def failing_save(nodes):
        saves[0] += 1
        if saves[0] == 2:
            raise TvhConnectionError('gone')
        save(nodes)

    admin.save = failing_save
    with pytest.raises(TvhConnectionError):
        sync_playlist(admin, source, _plans(text.replace('http://x/', 'http://y/')))
    moved = [uuid for uuid, mux in admin.muxes.items() if 'http://y/' in mux['iptv_url']]
    assert len(moved) == SAVE_BATCH
    assert sorted(admin.scanned) == sorted(moved)


def test_channels_that_fail_the_scan_are_hidden():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    # Not tested yet, so shown.
    assert admin.visible() == ['A', 'B']
    seen = []
    wait_for_checks(admin, source, result, progress=lambda *args: seen.append(args), sleep=lambda _s: admin.finish_scans())
    assert admin.visible() == ['A']
    assert seen == [(0, 2), (2, 2)]
    assert (result.working, result.not_working) == (1, ['B'])
    assert result.skipped[-1] == SkippedEntry('B', NOT_WORKING)

    # A refresh of an unchanged playlist tests nothing.
    admin.dead = {'A'}
    result = sync_playlist(admin, source, _plans(FIRST))
    assert admin.scanned == []
    assert admin.visible() == ['A']

    # Checking the playlist tests every stream again; B kept its mux and comes back once it works.
    admin.scan_network(source.network_uuid)
    wait_for_checks(admin, source, result, sleep=lambda _s: admin.finish_scans())
    assert admin.visible() == ['B']
    assert len(admin.muxes) == 2


def test_a_refresh_tests_only_streams_whose_address_changed():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    admin.finish_scans()
    wait_for_checks(admin, source, SyncResult())
    assert admin.visible() == ['A']
    renamed = FIRST.replace(',A\n', ',A renamed\n')
    assert renamed != FIRST
    sync_playlist(admin, source, _plans(renamed))
    assert admin.scanned == []
    moved = FIRST.replace('http://x/b.ts', 'http://x/b-new.ts')
    assert moved != FIRST
    admin.dead = set()
    result = sync_playlist(admin, source, _plans(moved))
    assert admin.scanned == [source.muxes['id:b']]
    wait_for_checks(admin, source, result, sleep=lambda _s: admin.finish_scans())
    assert admin.visible() == ['A', 'B']


def test_a_refresh_hides_channels_already_known_to_be_dead():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    admin.finish_scans()
    # An older version left every service on, whatever the scan said.
    for row in admin.services.values():
        row['enabled'] = True
    sync_playlist(admin, source, _plans(FIRST))
    assert admin.visible() == ['A']


def test_stopping_the_check_keeps_unchecked_channels_shown():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    wait_for_checks(admin, source, result, cancelled=lambda: True, sleep=lambda _s: None)
    assert result.check_stopped
    assert admin.visible() == ['A', 'B']


def test_a_mux_the_server_never_scanned_is_not_counted_as_working():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    # A disabled mux: Tvheadend declines to scan it, so it stays idle without a verdict.
    admin.muxes[source.muxes['id:a']]['scan_state'] = 0
    wait_for_checks(admin, source, result, sleep=lambda _s: admin.finish_scans())
    assert (result.working, result.not_working, result.untested) == (0, ['B'], 1)
    assert admin.visible() == ['A']


def test_without_checks_a_refresh_tests_nothing_and_hides_nothing():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    wait_for_checks(admin, source, result, sleep=lambda _s: admin.finish_scans())
    assert admin.visible() == ['A']
    sync_playlist(admin, source, _plans(FIRST), check=False)
    assert admin.scanned == []
    assert admin.visible() == ['A']
    assert show_all_channels(admin, source) == 1
    assert admin.visible() == ['A', 'B']
    assert show_all_channels(admin, PlaylistSource('Gone', 'http://x/gone.m3u', 'builtin')) == 0


def test_without_checks_reconciles_health_after_channels_are_removed():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST), check=False)
    source.health_totals = {'working': 2, 'failed': 0, 'untested': 0, 'checking': 0}
    sync_playlist(admin, source, _plans(FIRST)[:1], check=False)
    assert health_counts(source) == {'working': 1, 'failed': 0, 'untested': 0, 'checking': 0}


def test_lost_muxes_are_adopted_by_address_and_duplicates_deleted():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    plans = _plans(FIRST)
    sync_playlist(admin, source, plans)
    # An older version lost the map and imported the playlist a second time.
    for plan in plans:
        admin.create_mux(source.network_uuid, mux_conf(plan))
    a_uuid = source.muxes['id:a']
    source.muxes = {'id:b': source.muxes['id:b']}
    result = sync_playlist(admin, source, plans)
    assert len(admin.muxes) == 2
    assert (result.added, result.removed) == (0, 2)
    assert source.muxes['id:a'] == a_uuid
    assert set(source.muxes.values()) == set(admin.muxes)


def test_refresh_switches_the_network_back_on():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    admin.networks[source.network_uuid]['enabled'] = False
    admin.networks[source.network_uuid]['max_streams'] = 2
    sync_playlist(admin, source, _plans(FIRST))
    assert admin.networks[source.network_uuid]['enabled'] is True
    assert admin.networks[source.network_uuid]['max_timeout'] == 30
    assert admin.networks[source.network_uuid]['max_streams'] == MAX_STREAMS
    assert admin.orphans_cleared == [source.network_uuid]


def test_network_streams_follow_the_account_limit():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/get.php', 'builtin', max_streams=1)
    sync_playlist(admin, source, _plans(FIRST))
    assert admin.networks[source.network_uuid]['max_streams'] == 1
    source.max_streams = 20
    sync_playlist(admin, source, _plans(FIRST))
    assert admin.networks[source.network_uuid]['max_streams'] == MAX_STREAMS
    assert PlaylistSource.from_dict(dict(source.to_dict(), max_streams='2')).max_streams == 2
    assert PlaylistSource.from_dict({'max_streams': 'x'}).max_streams == 0


def test_stream_health_is_saved_per_channel():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    assert health_counts(source) == {'working': 0, 'failed': 0, 'untested': 0, 'checking': 2}
    wait_for_checks(admin, source, result, sleep=lambda _seconds: admin.finish_scans())
    assert health_counts(source) == {'working': 1, 'failed': 1, 'untested': 0, 'checking': 0}
    assert 'id:a' not in source.health
    assert source.health['id:b']['status'] == 'failed'
    assert source.last_checked > 0
    assert PlaylistSource.from_dict(source.to_dict()).health == source.health


def test_failures_keep_their_channels_for_the_list_to_mark():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST), hide=False)
    wait_for_checks(admin, source, result, sleep=lambda _seconds: admin.finish_scans(), hide=lambda: False)
    assert admin.visible() == ['A', 'B']
    assert result.hidden is False
    assert result_message('List', result, True).endswith('1 is marked in the channel list because it is not working.')
    dead = 'c' + source.muxes['id:b']
    assert source.health['id:b']['channels'] == [dead]
    playlists = [source.to_dict(), dict(source.to_dict(), server='http://other')]
    assert failed_channels(playlists, 'builtin') == {dead: ('http://x/list.m3u', 'id:b')}
    assert failed_channels(playlists, 'http://nowhere') == {}


def test_a_retest_saves_the_new_verdict():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST), hide=False)
    wait_for_checks(admin, source, result, sleep=lambda _seconds: admin.finish_scans(), hide=lambda: False)
    uuid = source.muxes['id:b']

    assert retest_entry(admin, source, 'id:b', sleep=lambda _s: admin.finish_scans()) == 'failed'
    assert admin.scanned[-1] == uuid
    assert source.health['id:b']['channels'] == ['c' + uuid]
    assert admin.visible() == ['A', 'B']

    admin.dead = set()
    assert retest_entry(admin, source, 'id:b', sleep=lambda _s: admin.finish_scans()) == 'working'
    assert 'id:b' not in source.health
    assert health_counts(source) == {'working': 2, 'failed': 0, 'untested': 0, 'checking': 0}
    assert failed_channels([source.to_dict()], 'builtin') == {}


def test_a_retest_hides_a_failure_when_asked():
    admin = FakeAdmin(dead={'B'})
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST), hide=False)
    wait_for_checks(admin, source, result, sleep=lambda _seconds: admin.finish_scans(), hide=lambda: False)
    assert retest_entry(admin, source, 'id:b', hide=True, sleep=lambda _s: admin.finish_scans()) == 'failed'
    assert admin.visible() == ['A']


def test_a_retest_of_a_gone_playlist_says_so():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin', network_uuid='gone', muxes={'id:a': 'm'})
    with pytest.raises(PlaylistError):
        retest_entry(admin, source, 'id:a', sleep=lambda _s: None)


def test_server_values_compare_equal_to_planned_values():
    plan = _plans(FIRST)[0]
    conf = mux_conf(plan)
    row = dict(conf, channel_number=1, enabled=True)
    row.pop('iptv_icon')
    row.pop('iptv_tags')
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin', network_uuid='n', muxes={plan.key: 'm'})
    admin.networks['n'] = {}
    admin.muxes['m'] = dict(row, network_uuid='n')
    sync_playlist(admin, source, [plan])
    assert admin.saved == []


def test_missing_network_is_created_again():
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin', network_uuid='gone', muxes={'id:a': 'old'})
    result = sync_playlist(admin, source, _plans(FIRST))
    assert source.network_uuid != 'gone'
    assert result.added == 2
    assert 'old' not in source.muxes.values()


def test_cancel_keeps_saved_map_matching_server():
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin')
    calls = []

    def cancelled():
        calls.append(1)
        return len(calls) > 1

    result = sync_playlist(admin, source, _plans(FIRST), cancelled=cancelled)
    assert result.cancelled
    assert result.added == 1
    assert set(source.muxes.values()) == set(admin.muxes)


def test_empty_playlist_never_removes_channels():
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    with pytest.raises(PlaylistError):
        sync_playlist(admin, source, [])
    assert len(admin.muxes) == 2


def test_remove_playlist_deletes_network():
    admin = FakeAdmin()
    source = PlaylistSource('List', '', 'builtin')
    sync_playlist(admin, source, _plans(FIRST))
    source.tags = ['News']
    remove_playlist(admin, source)
    assert admin.networks == {}
    assert admin.muxes == {}
    assert admin.tags_deleted == ['News']
    assert source.network_uuid == ''
    assert source.tags == []


GROUPED = (
    '#EXTM3U\n'
    '#EXTINF:-1 tvg-id="a" group-title="News",A\nhttp://x/a.ts\n'
    '#EXTINF:-1 tvg-id="b" group-title="news;Sport",B\nhttp://x/b.ts\n'
)


def test_without_bouquets_the_app_makes_the_channels():
    admin = FakeAdmin(bouquets=False)
    admin.tags['t0'] = 'Sport'
    source = PlaylistSource('List', 'http://x/list.m3u', 'local')
    sync_playlist(admin, source, _plans(GROUPED))
    assert admin.mapped == []
    assert admin.channel_names() == ['A', 'B']
    # Channels take name and number from their service, and tags match by name without regard to case.
    assert all(set(row) == {'enabled', 'services', 'tags'} for row in admin.channels.values())
    assert sorted(admin.tags.values()) == ['News', 'Sport']
    news = next(uuid for uuid, name in admin.tags.items() if name == 'News')
    assert sorted(row['tags'] for row in admin.channels.values()) == [[news], [news, 't0']]

    # A refresh makes no second channel.
    sync_playlist(admin, source, _plans(GROUPED))
    assert len(admin.channels) == 2


def test_without_bouquets_hidden_channels_are_deleted_and_come_back():
    admin = FakeAdmin(dead={'B'}, bouquets=False)
    source = PlaylistSource('List', 'http://x/list.m3u', 'local')
    result = sync_playlist(admin, source, _plans(FIRST))
    wait_for_checks(admin, source, result, sleep=lambda _s: admin.finish_scans())
    assert admin.channel_names() == ['A']
    assert show_all_channels(admin, source) == 1
    assert admin.channel_names() == ['A', 'B']


def test_without_bouquets_removed_streams_take_their_channels():
    admin = FakeAdmin(bouquets=False)
    source = PlaylistSource('List', 'http://x/list.m3u', 'local')
    sync_playlist(admin, source, _plans(FIRST))
    admin.channels['mine'] = {'services': [], 'tags': []}
    second = '#EXTM3U\n#EXTINF:-1 tvg-id="a",A\nhttp://x/a.ts\n'
    sync_playlist(admin, source, _plans(second))
    assert admin.channel_names() == ['A']
    # A channel the user made without a service is not the playlist's.
    assert set(admin.channels) == {next(iter(admin.channels)), 'mine'} and len(admin.channels) == 2
    remove_playlist(admin, source)
    assert list(admin.channels) == ['mine']


def test_source_round_trips_and_names_its_server():
    source = PlaylistSource('L', '/tmp/a.m3u', 'builtin', 'n', {'id:a': 'm'}, True, ['News'])
    assert PlaylistSource.from_dict(source.to_dict()) == source
    assert server_key({'builtin': True, 'url': 'http://127.0.0.1:1'}) == 'builtin'
    assert server_key({'url': 'http://tv.lan:9981/'}) == 'http://tv.lan:9981'


# End to end against a real Tvheadend.

FFMPEG = shutil.which('ffmpeg')
TVHEADEND = find_bundled_binary()


def _free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _api(port, path):
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/{path}', timeout=5) as response:
        return json.loads(response.read().decode('utf-8'), strict=False)


def _wait(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.3)
    return predicate()


@pytest.fixture
def media(tmp_path):
    """A test-pattern MPEG-TS whose program number is 1234, served over HTTP."""
    folder = tmp_path / 'media'
    folder.mkdir()
    subprocess.run(
        [FFMPEG, '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=25',
         '-f', 'lavfi', '-i', 'sine', '-t', '20', '-c:v', 'mpeg2video', '-c:a', 'mp2',
         '-mpegts_service_id', '1234', '-f', 'mpegts', str(folder / 'a.ts')],
        check=True,
    )
    shutil.copy(folder / 'a.ts', folder / 'a2.ts')
    start = time.strftime('%Y%m%d%H%M%S', time.gmtime(time.time() - 600))
    stop = time.strftime('%Y%m%d%H%M%S', time.gmtime(time.time() + 3600))
    (folder / 'guide.xml').write_text(
        '<?xml version="1.0" encoding="UTF-8"?><tv>'
        '<channel id="a"><display-name>Pattern</display-name></channel>'
        f'<programme start="{start} +0000" stop="{stop} +0000" channel="a"><title>Test Card</title></programme>'
        '</tv>\n',
        encoding='utf-8',
    )
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()


@pytest.fixture
def tvheadend():
    # Short config path: the XMLTV socket inside it must fit a Unix socket name.
    config = tempfile.mkdtemp(prefix='tvh', dir='/tmp')
    http_port, htsp_port = _free_port(), _free_port()
    process = subprocess.Popen(
        [str(TVHEADEND), '-c', config, '-C', '--noacl', '-B', '--bindaddr', '127.0.0.1',
         '--http_port', str(http_port), '--htsp_port', str(htsp_port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def ready():
        try:
            return _api(http_port, 'serverinfo')
        except OSError:
            return None

    try:
        assert _wait(ready, 60), 'Tvheadend did not start'
        yield http_port
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        shutil.rmtree(config, ignore_errors=True)



@pytest.mark.slow
@pytest.mark.skipif(not TVHEADEND, reason='needs a Tvheadend build')
def test_real_server_refresh_clears_scan_backlog_and_keeps_update_batches(tvheadend):
    from tvhplayer.core.tvh_admin import SAVE_BATCH

    count = SAVE_BATCH * 2 + 3
    text = '#EXTM3U\n' + ''.join(
        f'#EXTINF:-1 tvg-id="c{i}",C{i}\nhttp://127.0.0.1:9/live/user/old/{i}.ts\n'
        for i in range(count)
    )
    source = PlaylistSource('Batch test', '', 'builtin', source_type='xc')
    with TvhAdmin({'url': f'http://127.0.0.1:{tvheadend}'}) as admin:
        source.network_uuid = admin.create_network(dict(NETWORK_CONF, networkname=source.name))
        for plan in _plans(text):
            source.muxes[plan.key] = admin.create_mux(source.network_uuid, dict(mux_conf(plan), scan_result=1))
        original = dict(source.muxes)
        admin.scan_muxes(list(source.muxes.values()))
        batches = []
        save = admin.save

        def record_save(nodes):
            if nodes and 'iptv_url' in nodes[0]:
                batches.append(len(nodes))
            save(nodes)

        admin.save = record_save
        result = sync_playlist(admin, source, _plans(text.replace('/old/', '/new/').replace('tvg-id="c', 'tvg-id="renamed')), check=False)
        assert (result.added, result.updated, result.removed) == (0, count, 0)
        assert source.muxes == {f'id:renamed{i}': original[f'id:c{i}'] for i in range(count)}
        assert batches == [SAVE_BATCH, SAVE_BATCH, 3]
        rows = admin.list_muxes(source.network_uuid, fields=('scan_state', 'iptv_url'))
        assert len(rows) == count
        assert all(row['scan_state'] == 0 and '/new/' in row['iptv_url'] for row in rows)

def _channels(port):
    return {row['name']: row for row in _api(port, 'channel/grid?limit=1000')['entries']}


def _first_bytes(port, channel_uuid, size=188 * 200):
    url = f'http://127.0.0.1:{port}/stream/channel/{channel_uuid}?profile=pass'
    with urllib.request.urlopen(url, timeout=20) as response:
        return response.read(size)


# About 30 seconds with a real Tvheadend, and its stream checks can time out
# when other tests keep the computer busy: run it alone, with --run-slow.
@pytest.mark.slow
@pytest.mark.skipif(not (FFMPEG and TVHEADEND), reason='needs ffmpeg and a Tvheadend build')
def test_import_plays_refreshes_and_removes(tvheadend, media, monkeypatch):
    port = tvheadend
    # The server ends the test of a working stream only when its tables are all in,
    # and ffmpeg's lack a few (CAT, NIT, TDT): each waited the full 30 s. The
    # streams here are local and answer at once.
    monkeypatch.setitem(NETWORK_CONF, 'max_timeout', 5)
    text = (
        '#EXTM3U\n'
        f'#EXTINF:-1 tvg-id="a" tvg-chno="7" group-title="News",Pattern\n{media}/a.ts\n'
        '#EXTINF:-1 tvg-chno="8",Tone\n'
        f'pipe://{FFMPEG} -re -f lavfi -i sine -f lavfi -i testsrc -c:v mpeg2video -c:a mp2 -f mpegts pipe:1\n'
        f'#EXTINF:-1 tvg-chno="9",Gone\n{media}/missing.ts\n'
    )
    plans, skipped = plan_channels(parse_playlist(text), FFMPEG, 'Test', allow_commands=True)
    assert skipped == []
    source = PlaylistSource('Test', 'test.m3u', 'builtin')
    with TvhAdmin({'url': f'http://127.0.0.1:{port}'}) as admin:
        result = sync_playlist(admin, source, plans)
        assert result.added == 3
        wait_for_checks(admin, source, result, sleep=time.sleep)
        assert (result.working, result.not_working, result.check_stopped) == (2, ['Gone'], False)

        channels = _wait(lambda: len(_channels(port)) == 2 and _channels(port))
        server = {'url': f'http://127.0.0.1:{port}', 'builtin': True}
        assert load_guide(admin, server, f'{media}/guide.xml', new_channels=True)
        events = _wait(lambda: _api(port, 'epg/events/grid?limit=10')['entries'])
        assert [(row['channelName'], row['title']) for row in events] == [('Pattern', 'Test Card')]
        assert channels['Pattern']['number'] == 7
        pattern_uuid = channels['Pattern']['uuid']
        data = _first_bytes(port, pattern_uuid)
        assert len(data) == 188 * 200 and data[0] == 0x47
        data = _first_bytes(port, channels['Tone']['uuid'])
        assert len(data) == 188 * 200 and data[0] == 0x47

        # A switched-off network hides its muxes from the default grid and is never scanned.
        admin.save([{'uuid': source.network_uuid, 'enabled': False}])
        source.muxes = {}
        result = sync_playlist(admin, source, plans)
        assert (result.added, result.removed) == (0, 0)
        assert _api(port, 'mpegts/mux/grid?limit=100')['total'] == 3
        wait_for_checks(admin, source, result)
        assert (result.working, result.not_working) == (2, ['Gone'])
        assert sorted(_channels(port)) == ['Pattern', 'Tone']

        text = (
            '#EXTM3U\n'
            f'#EXTINF:-1 tvg-id="a" tvg-chno="7",Pattern renamed\n{media}/a2.ts\n'
        )
        plans, _skipped = plan_channels(parse_playlist(text), FFMPEG, 'Test')
        result = sync_playlist(admin, source, plans)
        assert (result.added, result.updated, result.removed) == (0, 1, 2)
        wait_for_checks(admin, source, result)
        assert (result.working, result.not_working) == (1, [])
        channels = _wait(lambda: list(_channels(port)) == ['Pattern renamed'] and _channels(port))
        assert channels['Pattern renamed']['uuid'] == pattern_uuid

        remove_playlist(admin, source)
        assert _wait(lambda: _channels(port) == {})
        tags = [row['name'] for row in _api(port, 'channeltag/grid')['entries']]
        assert not any(name.startswith('*** ') for name in tags)
        assert 'News' not in tags


def test_ffmpeg_location_per_server(monkeypatch):
    monkeypatch.setattr('sys.platform', 'linux')
    no_starter = functools.partial(ffmpeg_for_server, starter=lambda _path: None)
    assert no_starter({'builtin': True}, which=lambda _name: '/app/bin/ffmpeg') == '/app/bin/ffmpeg'
    with pytest.raises(PlaylistError):
        no_starter({'builtin': True}, which=lambda _name: None)
    assert ffmpeg_for_server({'url': 'http://tv.lan:9981'}) == '/usr/bin/ffmpeg'


def test_sources_are_found_and_named_per_server():
    sources = [PlaylistSource('ir', 'http://a/ir.m3u', 'builtin')]
    assert find_source(sources, ' http://a/ir.m3u ', 'builtin') is sources[0]
    assert find_source(sources, 'http://a/ir.m3u', 'http://tv.lan') is None
    assert unique_name(sources, 'ir', 'builtin') == 'ir 2'
    assert unique_name(sources, 'ir', 'http://tv.lan') == 'ir'


def test_xtream_source_identity_ignores_a_rotated_password():
    old = PlaylistSource(
        'Provider',
        'https://xc.example/get.php?username=viewer&password=old',
        'builtin',
        source_type='xc',
    )
    sources = [old]
    assert find_source(
        sources,
        'https://xc.example/get.php?username=viewer&password=new',
        'builtin',
        'xc',
    ) is old
    assert find_source(
        sources,
        'https://xc.example/get.php?username=other&password=new',
        'builtin',
        'xc',
    ) is None


def test_check_messages_read_naturally():
    assert check_message('ir', SyncResult(working=3)) == 'Checked the channels from ir: all 3 are working.'
    assert check_message('ir', SyncResult(working=3, not_working=['b'])) == (
        'Checked the channels from ir: 3 working. 1 is hidden because it is not working.'
    )
    assert check_message('ir', SyncResult(working=1, not_working=['b', 'c'], check_stopped=True)) == (
        'Stopped checking the channels from ir. 2 are hidden because they are not working.'
    )
    assert check_message('ir', SyncResult(working=3, untested=1)) == (
        'Checked the channels from ir: 3 working. 1 could not be tested and stays in the list.'
    )
    assert check_message('ir', SyncResult(working=0, not_working=['b'], untested=2)) == (
        'Checked the channels from ir: 0 working. 1 is hidden because it is not working.'
        ' 2 could not be tested and stay in the list.'
    )


def test_left_out_movies_are_pointed_to_once_they_can_be_watched(monkeypatch):
    from tvhplayer.core import features
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    assert result_message('ir', SyncResult(added=1, films=244693), True) == (
        'Added 1 channel from ir. 244,693 movies and series episodes were left out. '
        'TVHeadend imports live channels only. Add this playlist as a source in TVHplayer to watch movies and series.'
    )
    assert result_message('ir', SyncResult(films=2), False) == 'The channels from ir are up to date.'


def test_result_messages_read_naturally(monkeypatch):
    from tvhplayer.core import features

    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    assert result_message('ir', SyncResult(added=1, working=1), True) == 'Added 1 channel from ir.'
    assert result_message('ir', SyncResult(added=1, films=244693), True) == (
        'Added 1 channel from ir. 244,693 movies and series episodes were left out '
        'because TVHplayer imports only TV channels.'
    )
    assert result_message('ir', SyncResult(added=1, films=1), True) == (
        'Added 1 channel from ir. 1 movie or series episode was left out because TVHplayer imports only TV channels.')
    assert result_message('ir', SyncResult(films=2), False) == 'The channels from ir are up to date.'
    assert result_message('ir', SyncResult(added=3, working=1, not_working=['b', 'c']), True) == (
        'Added 3 channels from ir. 2 are hidden because they are not working.'
    )
    assert result_message('ir', SyncResult(not_working=['b']), False) == (
        'The channels from ir are up to date. 1 channel is not working right now and is hidden.'
    )
    assert result_message('ir', SyncResult(added=2, check_stopped=True), True) == (
        'Added 2 channels from ir. Channels that were not checked yet stay in the list.'
    )
    assert result_message('ir', SyncResult(added=3, removed=2), False) == (
        'Updated the channels from ir: 3 added, 2 removed.'
    )
    assert result_message('ir', SyncResult(updated=4), False) == 'The channels from ir are up to date.'
    skipped = [SkippedEntry('a', 'x'), SkippedEntry('b', 'y')]
    assert result_message('ir', SyncResult(added=5, working=5, skipped=skipped), True) == (
        'Added 5 channels from ir. 2 entries could not be added.'
    )
    assert result_message('ir', SyncResult(added=2, cancelled=True), True) == (
        'Import stopped. 2 channels from ir were added.'
    )


def test_error_messages_are_plain():
    assert 'administrator' in error_message(TvhAuthError('HTTP 403'), 'Home')
    assert error_message(TvhConnectionError('refused'), 'Home').startswith('Could not reach Home.')
    assert error_message(PlaylistError('This file is not a TV playlist.'), 'Home') == (
        'This file is not a TV playlist.'
    )


CHOOSABLE = (
    '#EXTM3U\n'
    '#EXTINF:-1 tvg-id="a" group-title="News",A\nhttp://x/a.ts\n'
    '#EXTINF:-1 tvg-id="b" group-title="News",B\nhttp://x/b.ts\n'
    '#EXTINF:-1 tvg-id="c" group-title="Sport;News",C\nhttp://x/c.ts\n'
    '#EXTINF:-1 tvg-id="d",D\nhttp://x/d.ts\n'
)


def _keys(plans):
    return [plan.key for plan in plans]


def test_keeping_every_group_also_keeps_groups_added_later():
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    plans = _plans(CHOOSABLE)
    assert _keys(chosen_plans(source, plans)) == ['id:a', 'id:b', 'id:c', 'id:d']
    choose_channels(source, plans, ['id:a', 'id:c', 'id:d'])
    assert (source.chosen_groups, source.left_out) == (None, ['id:b'])
    later = _plans(CHOOSABLE + '#EXTINF:-1 tvg-id="e" group-title="Films",E\nhttp://x/e.ts\n')
    assert _keys(chosen_plans(source, later)) == ['id:a', 'id:c', 'id:d', 'id:e']


def test_leaving_out_a_group_also_leaves_out_groups_added_later():
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    plans = _plans(CHOOSABLE)
    # C is chosen by its first group, Sport; D has no group.
    choose_channels(source, plans, ['id:a', 'id:b', 'id:d'])
    assert (source.chosen_groups, source.left_out) == (['', 'News'], [])
    later = _plans(
        CHOOSABLE
        + '#EXTINF:-1 tvg-id="e" group-title="Films",E\nhttp://x/e.ts\n'
        + '#EXTINF:-1 tvg-id="f" group-title="News",F\nhttp://x/f.ts\n'
    )
    assert _keys(chosen_plans(source, later)) == ['id:a', 'id:b', 'id:d', 'id:f']
    restored = PlaylistSource.from_dict(source.to_dict())
    assert restored == source
    # Playlists saved before channels could be chosen keep every channel.
    assert PlaylistSource.from_dict({'name': 'Old'}).chosen_groups is None


def test_sync_removes_channels_no_longer_chosen():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    plans = _plans(CHOOSABLE)
    sync_playlist(admin, source, chosen_plans(source, plans))
    assert len(source.muxes) == 4
    choose_channels(source, plans, ['id:a'])
    result = sync_playlist(admin, source, chosen_plans(source, plans))
    assert result.removed == 3
    assert list(source.muxes) == ['id:a']


def test_admin_grids_read_every_page(monkeypatch):
    import tvhplayer.core.tvh_admin as tvh_admin

    monkeypatch.setattr(tvh_admin, 'GRID_PAGE', 2)
    rows = [{'uuid': str(n), 'network_uuid': 'net'} for n in range(5)]
    calls = []

    def request(path, data=None, params=None):
        calls.append((params['start'], params['limit']))
        return {'total': 5, 'entries': rows[params['start']:params['start'] + params['limit']]}

    with TvhAdmin({'url': 'http://127.0.0.1:9981'}) as admin:
        monkeypatch.setattr(admin, '_request', request)
        assert [row['uuid'] for row in admin.list_muxes('net')] == ['0', '1', '2', '3', '4']
    assert calls == [(0, 2), (2, 2), (4, 2)]


def test_admin_asks_only_for_the_networks_rows_in_pages(monkeypatch):
    # A server with a big playlist sent every mux and service it has in one
    # reply, which Python reads while the window waits.
    import tvhplayer.core.tvh_admin as tvh_admin

    calls = []

    def request(path, data=None, params=None):
        calls.append((path, dict(params or {})))
        if path == 'api/idnode/load':
            return {'entries': [{'class': 'iptv_network', 'params': [{'id': 'networkname', 'value': 'My List'}]}]}
        return {'total': 1, 'entries': [{'uuid': 'm1', 'network_uuid': 'n' * 32, 'multiplex_uuid': 'm1'}]}

    with TvhAdmin({'url': 'http://127.0.0.1:9981'}) as admin:
        monkeypatch.setattr(admin, '_request', request)
        admin.list_muxes('n' * 32, fields=('name',))
        admin.list_services(['m1'], fields=('enabled',), network_uuid='n' * 32)
        admin.list_services(['m1'], fields=('enabled',))
    muxes, _load, services, unfiltered = calls
    assert json.loads(muxes[1]['filter']) == [{'type': 'string', 'field': 'network_uuid', 'value': f'^{"n" * 32}$'}]
    assert muxes[1]['limit'] == tvh_admin.GRID_PAGE <= 5000
    assert json.loads(services[1]['filter']) == [{'type': 'string', 'field': 'network', 'value': '^My List$'}]
    assert 'filter' not in unfiltered[1]


def test_a_network_name_with_regex_characters_is_not_filtered_on(monkeypatch):
    calls = []

    def request(path, data=None, params=None):
        calls.append(dict(params or {}))
        if path == 'api/idnode/load':
            return {'entries': [{'params': [{'id': 'networkname', 'value': 'Sport (HD)+'}]}]}
        return {'total': 0, 'entries': []}

    with TvhAdmin({'url': 'http://127.0.0.1:9981'}) as admin:
        monkeypatch.setattr(admin, '_request', request)
        admin.list_services(['m1'], network_uuid='n' * 32)
    assert 'filter' not in calls[-1]


def test_provider_changes_swap_headers_and_password_in_place():
    old = {'User-Agent': 'Old App', 'X-Token': 'shared'}
    new = {'User-Agent': 'VLC/3.0.21 LibVLC/3.0.21'}
    live = 'http://xc.example/live/u%40x/old/1.ts'
    rows = [
        # Got the provider's defaults.
        {'uuid': 'a', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', live, old, 'One', 'XC')},
        # The playlist gave this channel its own agent.
        {'uuid': 'b', 'iptv_url': ffmpeg_command(
            '/usr/bin/ffmpeg', 'http://other/2.ts', dict(old, **{'User-Agent': 'Own'}), 'Two', 'XC')},
        # A program from the playlist is left alone.
        {'uuid': 'c', 'iptv_url': 'pipe:///bin/sh -c "streamer | ffmpeg -i pipe:0"'},
    ]
    changes = {row['uuid']: row['iptv_url'] for row in provider_changes(
        rows, old, new,
        'http://xc.example/get.php?username=u%40x&password=old',
        'http://xc.example/get.php?username=u%40x&password=new',
    )}
    assert set(changes) == {'a', 'b'}
    assert ffmpeg_input(changes['a'][7:]) == (
        'http://xc.example/live/u%40x/new/1.ts', {'User-Agent': 'VLC/3.0.21 LibVLC/3.0.21'},
    )
    assert ffmpeg_input(changes['b'][7:]) == ('http://other/2.ts', {'User-Agent': 'Own'})
    # The rest of the command is what an import would write.
    assert changes['a'] == ffmpeg_command(
        '/usr/bin/ffmpeg', 'http://xc.example/live/u%40x/new/1.ts', new, 'One', 'XC',
    )


def test_provider_changes_move_xtream_channels_left_on_an_old_server():
    # A move to a new server stopped after a few channels. The playlist already
    # has the new address, so saving it again is what moves the rest.
    location = 'http://new.example/get.php?username=u%40x&password=pw'
    rows = [
        {'uuid': 'a', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://old.example/live/u%40x/pw/1.ts', {}, 'One')},
        {'uuid': 'b', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://new.example/live/u%40x/pw/2.ts', {}, 'Two')},
        # Another account's stream is not this playlist's to move.
        {'uuid': 'c', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://old.example/live/them/pw/3.ts', {}, 'Three')},
    ]
    changes = {row['uuid']: row['iptv_url'] for row in provider_changes(
        rows, {}, {}, location, location, xtream=True,
    )}
    assert set(changes) == {'a'}
    assert ffmpeg_input(changes['a'][7:])[0] == 'http://new.example/live/u%40x/pw/1.ts'
    # An M3U playlist names its own stream addresses; they are not moved.
    assert provider_changes(rows, {}, {}, location, location) == []


def test_update_provider_moves_xtream_channels_to_the_saved_server():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://new.example/get.php?username=u&password=pw', 'builtin')
    source.source_type = 'xc'
    source.network_uuid = admin.create_network({})
    uuid = admin.create_mux(source.network_uuid, {
        'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://old.example/live/u/pw/1.ts', {}, 'One'),
        'iptv_sname': 'One',
    })
    source.muxes = {'one': uuid}
    assert update_provider(admin, source, {}, source.location) == 1
    assert ffmpeg_input(admin.muxes[uuid]['iptv_url'][7:])[0] == 'http://new.example/live/u/pw/1.ts'


def test_provider_changes_leave_unchanged_channels_alone():
    headers = {'User-Agent': 'App'}
    rows = [{'uuid': 'a', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://x/1.ts', headers, 'One')}]
    assert provider_changes(rows, headers, dict(headers)) == []
    # Adding a header where there was none.
    plain = [{'uuid': 'a', 'iptv_url': ffmpeg_command('/usr/bin/ffmpeg', 'http://x/1.ts', {}, 'One')}]
    [change] = provider_changes(plain, {}, headers)
    assert change['iptv_url'] == rows[0]['iptv_url']


def test_a_check_waits_while_the_server_is_too_busy_to_answer():
    # A Tvheadend mapping 50000 services to channels answered nothing for
    # minutes, and the first timeout ended the check with "Could not reach".
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))
    real = admin.list_muxes
    silent = [3]

    def busy(network_uuid, fields=None):
        if silent[0]:
            silent[0] -= 1
            raise TvhConnectionError('Read timed out. (read timeout=30)')
        for row in admin.muxes.values():
            row.update(scan_state=0, scan_result=1)
        return real(network_uuid, fields)

    admin.list_muxes = busy
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    wait_for_checks(admin, source, result, sleep=sleep, clock=lambda: now[0])
    assert silent[0] == 0
    assert result.working == 2 and not result.check_stopped


def test_a_check_gives_up_on_a_server_silent_for_too_long():
    admin = FakeAdmin()
    source = PlaylistSource('List', 'http://x/list.m3u', 'builtin')
    result = sync_playlist(admin, source, _plans(FIRST))

    def gone(_network_uuid, fields=None):
        raise TvhConnectionError('Connection refused')

    admin.list_muxes = gone
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    with pytest.raises(TvhConnectionError):
        wait_for_checks(admin, source, result, sleep=sleep, clock=lambda: now[0])
    assert now[0] >= BUSY_SERVER_SECONDS

    # Stopping while it waits ends the check without an error.
    stop = [False]

    def stopping(seconds):
        now[0] += seconds
        stop[0] = True

    wait_for_checks(admin, source, result, sleep=stopping, clock=lambda: now[0], cancelled=lambda: stop[0])
    assert result.check_stopped


def test_when_a_playlist_is_due_for_its_own_update():
    from tvhplayer.core.playlist_source import PlaylistSource, update_is_due

    day, started, now = 86400, 1_000_000, 1_000_600

    def due(every, last, default='never'):
        return update_is_due({'update_every': every, 'last_updated': last}, started, now, default)

    assert not due('', 0) and not due('nonsense', 0) and not update_is_due({}, started, now)
    assert due('start', started - 1) and not due('start', started + 1)
    assert due('daily', 0) and due('daily', now - day) and not due('daily', now - day + 1)
    assert due('weekly', now - 7 * day) and not due('weekly', now - day)
    assert due('6h', now - 6 * 3600) and not due('6h', now - 5 * 3600)
    assert due('12h', now - day / 2) and due('3d', now - 3 * day) and not due('3d', now - 2 * day)
    # Without its own choice a playlist follows Settings; 'never' of its own does not.
    assert due('', now - day, 'daily') and not due('', now - day, 'weekly') and due('', started - 1, 'start')
    assert not due('never', 0, 'daily') and due('weekly', now - 7 * day, 'never')
    # Saved while the clock was wrong.
    assert due('weekly', now + 10 * day) and due('daily', 'broken')
    assert PlaylistSource.from_dict({'update_every': 'hourly'}).update_every == ''


def test_the_state_of_a_subscription_in_words():
    import time

    from tvhplayer.core.playlist_source import PlaylistSource, account_is_due, account_state

    now, day = 1_800_000_000, 86400

    def state(expires=0, status='', checked=now):
        return account_state({'expires': expires, 'account_status': status, 'account_checked': checked}, now)

    def date(seconds):
        return time.strftime('%Y-%m-%d', time.localtime(seconds))

    assert state() == ('', '') and account_state({}, now) == ('', '')
    assert state(status='active') == ('active', 'does not expire')
    assert state(now + 30 * day, 'active') == ('active', f'expires on {date(now + 30 * day)}')
    assert state(now + 3.5 * day, 'active') == ('soon', 'expires in 3 days')
    assert state(now + 1.5 * day) == ('soon', 'expires tomorrow') and state(now + 60) == ('soon', 'expires today')
    assert state(now - day, 'expired') == ('ended', f'expired on {date(now - day)}')
    assert state(now + day, 'expired') == ('ended', 'expired')
    # Active when asked, the date has passed since.
    assert state(now - 60, 'active', now - day)[0] == 'ended'
    # Active although the date is past: a renewal the date does not show, or a wrong clock.
    assert state(now - day, 'active') == ('active', 'active')
    assert state(status='banned') == ('blocked', 'blocked by the provider')
    assert state(1e300)[1] == ''

    account = {'location': 'http://a/get.php?username=u&password=p'}
    assert account_is_due(account, now) and account_is_due(dict(account, account_checked=now + day), now)
    assert not account_is_due(dict(account, account_checked=now - day + 1), now)
    assert not account_is_due({'location': 'http://a/list.m3u'}, now)
    kept = PlaylistSource.from_dict({'name': 'a', 'expires': 5, 'account_status': 'active', 'account_checked': 6})
    assert PlaylistSource.from_dict(kept.to_dict()) == kept
