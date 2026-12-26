import json
import threading
from contextlib import closing

import pytest

from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog, StaleCatalog
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource


def rows(n):
    for i in range(n):
        yield PlaylistEntry(f'TV {i} — ورزش', f'https://test.invalid/{i}', {'Cookie': 'session=1'},
                            ['All', str(i % 2), 'All'], {'tvg-chno': f'{i}.1', 'tvg-id': str(i)})


@pytest.fixture
def source():
    return PlaylistSource('News', 'test.m3u', 'direct')


def test_deep_pages_and_literal_search(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        assert db.info() is None
        rev = db.replace(rows(10501))
        assert db.groups(rev) == [(1, 'All', 10501), (2, '0', 5251), (3, '1', 5250)]
        assert len(db.page(rev)) == 100
        assert db.page(rev, after=10501) == []
        rank, channel = db.page(rev, after=5250, group=2)[0]
        assert (rank, channel.number, channel.number_minor) == (5251, 10500, 1)
        assert 'session' not in repr(channel) and 'test.invalid' not in repr(channel)
        assert db.stream(rev, channel) == ('https://test.invalid/10500', {'Cookie': 'session=1'})
        assert db.page(rev, text='10500.1')[0][1].uuid == channel.uuid
        assert db.page(rev, group=3, text='TV 10500') == []
        assert db.page(rev, text='tv 10500')[0][1].uuid == channel.uuid
        assert db.page(rev, text='ورزش', after=100)[0][0] == 101
        assert db.page(rev, text='TV')[0][0] == 1
        assert db.page(rev, text='" OR *') == []
        db.db.execute('UPDATE meta SET indexed=0')
        assert db.page(rev, text='tv 10500')[0][1].uuid == channel.uuid
    with closing(Catalog(tmp_path, source)) as db:
        assert db.info() == (rev, 10501, 0)
        assert db.stream(rev, channel)[0].endswith('/10500')
    source.location = 'another.m3u'
    with closing(Catalog(tmp_path, source)) as db:
        assert db.info() is None
        with pytest.raises(StaleCatalog):
            db.stream(rev, channel)


def test_a_search_can_be_sorted(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = db.replace(PlaylistEntry(name, f'https://test.invalid/{number}', {}, [], {'tvg-chno': number})
                              for name, number in (('TV b', '3'), ('Radio', '1'), ('TV a', '2')))
        for order, descending, names in (('', False, ['TV b', 'TV a']), ('name', False, ['TV a', 'TV b']),
                                         ('number', False, ['TV a', 'TV b']), ('number', True, ['TV b', 'TV a'])):
            assert db.select(revision, 'tv ', None, order, descending, lambda: False) == 2
            assert [channel.name for _, channel in db.page(revision, selected=True)] == names


def test_finding_the_row_of_a_channel(tmp_path, source):
    never = lambda: False
    with closing(Catalog(tmp_path, source)) as db:
        rev = db.replace(rows(10501))
        uuid = db.page(rev, text='tv 10500')[0][1].uuid
        assert db.find(rev, uuid) == 10500
        assert db.find(rev, uuid, group=2) == 5250
        assert db.find(rev, uuid, group=3) == -1
        for text, group, order, descending in (('tv 105', None, None, False), ('', None, 'name', True),
                                               ('', 2, 'number', True), ('500', 2, 'name', False)):
            db.select(rev, text, group, order, descending, never)
            row = db.find(rev, uuid, group=group, selected=True)
            assert db.page(rev, row, selected=True)[0][1].uuid == uuid
        db.select(rev, 'tv 7', None, None, False, never)
        assert db.find(rev, uuid, selected=True) == -1
        assert db.find(rev, uuid[:-2] + ('00' if uuid[-2:] != '00' else '11')) is None
        assert db.find(rev, 'another-source') is None
        with pytest.raises(PlaylistError):
            db.find(rev, uuid, cancelled=lambda: True)
        db.replace(rows(3))
        with pytest.raises(StaleCatalog):
            db.find(rev, uuid)


def test_duplicate_ids_survive_reordering(tmp_path, source):
    feeds = list(rows(3))
    for entry in feeds:
        entry.attrs['tvg-id'] = 'shared'
    feeds.append(feeds[0])
    with closing(Catalog(tmp_path, source)) as db:
        first = db.replace(feeds)
        before = {channel.uuid: db.stream(first, channel) for _, channel in db.page(first)}
        assert len(before) == 4
        second = db.replace(reversed(feeds))
        assert before == {channel.uuid: db.stream(second, channel) for _, channel in db.page(second)}
        with pytest.raises(StaleCatalog):
            db.page(first)


def test_failed_and_cancelled_refresh_keep_committed_snapshot(tmp_path, source):
    def interrupted():
        yield from rows(1100)
        raise TimeoutError

    with closing(Catalog(tmp_path, source)) as db:
        rev = db.replace(rows(1))
        for entries, error in ((interrupted(), TimeoutError), ([], PlaylistError),
                               ([PlaylistEntry('No', 'pipe://bad')], PlaylistError)):
            with pytest.raises(error):
                db.replace(entries)
            assert db.info()[:2] == (rev, 1)
        cancel = threading.Event()
        with pytest.raises(PlaylistError):
            db.replace(rows(10000), cancel.is_set, lambda n: cancel.set())
        assert db.page(rev, text='ورزش')[0][1].name == 'TV 0 — ورزش'
        with pytest.raises(PlaylistError):
            db.page(rev, cancelled=cancel.is_set)


def test_reader_during_slow_replacement(tmp_path, source):
    ready, resume = threading.Event(), threading.Event()
    results = []

    def write():
        with closing(Catalog(tmp_path, source)) as writer:
            def staged(count):
                ready.set()
                assert resume.wait(5)
            results.append(writer.replace(rows(1000), progress=staged))

    with closing(Catalog(tmp_path, source)) as db:
        old = db.replace(rows(2))
        worker = threading.Thread(target=write)
        worker.start()
        try:
            assert ready.wait(5)
            assert len(db.page(old, text='ورزش')) == 2
        finally:
            resume.set()
            worker.join(5)
        assert not worker.is_alive()
        assert len(db.page(results[0], text='ورزش')) == 100


def test_catalog_reopen_without_provider_and_cache_erasure(tmp_path, monkeypatch):
    from tvhplayer.core import direct_playlist

    source = xc_source()
    reads = []
    serve_xc(monkeypatch, [{'stream_id': i, 'name': str(i)} for i in range(1, 501)])
    fetch = direct_playlist.fetch_source
    monkeypatch.setattr(direct_playlist, 'fetch_source', lambda *args: reads.append(source.location) or fetch(*args))
    playlist = direct_playlist.DirectPlaylist(tmp_path, source, True)
    playlist.get_channels()
    with playlist.open() as db:
        channel = db.page(playlist.revision, after=401)[0][1]
    reopened = direct_playlist.DirectPlaylist(tmp_path, source, False, channel.uuid)
    reopened.get_channels()
    assert reads == [source.location]
    assert reopened.last_channel.uuid == channel.uuid
    reopened.forget()
    with reopened.open() as db:
        assert db.info() is None
        with pytest.raises(StaleCatalog):
            db.stream(playlist.revision, channel)


def test_direct_m3u_file_and_provider_options(tmp_path, source):
    from tvhplayer.core.direct_playlist import DirectPlaylist

    path = tmp_path / 'télé 1.m3u'
    path.write_bytes(('#EXTM3U\r#EXTINF:-1,Café\r#EXTVLCOPT:http-user-agent=Radio\r'
                      'https://example.invalid/live\rpipe://untrusted\rfile:///private\r').encode('latin-1'))
    source.location = path.as_uri()
    source.request_headers = {'User-Agent': 'Player', 'Referer': 'https://test.invalid'}
    playlist = DirectPlaylist(tmp_path, source, True)
    channel, = playlist.get_channels()
    assert channel.name == 'Café'
    assert playlist.stream(channel) == ('https://example.invalid/live',
                                        {'User-Agent': 'Radio', 'Referer': 'https://test.invalid'})


def test_superseded_download_does_not_hold_writer_lock(tmp_path, source, monkeypatch):
    from tvhplayer.core import playlist
    from tvhplayer.core.direct_playlist import DirectPlaylist

    source.location = 'https://test.invalid/live.m3u'
    waiting, resume = threading.Event(), threading.Event()
    old = DirectPlaylist(tmp_path, source, True)
    current = DirectPlaylist(tmp_path, source, True)
    failures = []

    def download(*_args):
        if not waiting.is_set():
            waiting.set()
            assert resume.wait(5)
            return [b'#EXTM3U\nhttps://test.invalid/obsolete']
        return [b'#EXTM3U\nhttps://test.invalid/current']

    def first_load():
        try:
            old.get_channels()
        except PlaylistError as error:
            failures.append(str(error))

    monkeypatch.setattr(playlist, '_chunks', download)
    worker = threading.Thread(target=first_load)
    worker.start()
    try:
        assert waiting.wait(5)
        old.close()
        channel, = current.get_channels()
    finally:
        resume.set()
        worker.join(5)
    assert failures == [playlist.STOPPED]
    assert current.stream(channel)[0] == 'https://test.invalid/current'


def xc_source(password='before', user='a@b', state_id='a' * 32):
    from tvhplayer.core.playlist import xtream_playlist_url

    location = xtream_playlist_url('https://test.invalid/base', user, password)
    return PlaylistSource('Demo', location, 'direct', state_id=state_id, source_type='xc',
                          request_headers={'User-Agent': 'demo'})


def serve_xc(patch, streams):
    """Answer an Xtream account's three requests."""
    from tvhplayer.core import playlist

    replies = iter([{'user_info': {'auth': 1}}, []])
    patch.setattr(playlist, '_xtream_json', lambda *args: next(replies))
    patch.setattr(playlist, '_chunks', lambda *args: [json.dumps(streams).encode()])


def import_xc(monkeypatch, directory, source, streams, last_key=None):
    from tvhplayer.core.direct_playlist import DirectPlaylist

    direct = DirectPlaylist(directory, source, True, last_key)
    with monkeypatch.context() as patch:
        serve_xc(patch, streams)
        return direct, {ch.name: ch for ch in direct.get_channels()}


def test_direct_xc_password_guide_and_format_changes(monkeypatch, tmp_path):
    streams = [dict(name=name, stream_id=i, epg_channel_id=guide) for i, (name, guide) in
               enumerate([('A', ''), ('B', 'shared'), ('C', 'shared'), ('D', 'unique')], 1)]
    first, old = import_xc(monkeypatch, tmp_path, xc_source(), streams)
    changed = xc_source('new/ pass')
    with closing(Catalog(tmp_path, changed)) as db:
        assert db.info() is None
        with pytest.raises(StaleCatalog):
            db.stream(first.revision, old['A'])
    streams[0].update(container_extension='m3u8')
    streams[-1].update(epg_channel_id='corrected')
    fresh, new = import_xc(monkeypatch, tmp_path, changed, streams[::-1], old['A'].uuid)
    assert {n: c.uuid for n, c in old.items()} == {n: c.uuid for n, c in new.items()}
    assert fresh.last_channel == new['A']
    assert fresh.stream(new['A']) == ('https://test.invalid/base/live/a%40b/new%2F%20pass/1.m3u8',
                                        {'User-Agent': 'demo'})
    with fresh.open() as db:
        assert db.db.execute('SELECT address FROM stream ORDER BY id').fetchall() == [
            ('4.ts',), ('3.ts',), ('2.ts',), ('1.m3u8',)]
    with pytest.raises(StaleCatalog):
        first.stream(old['A'])
    for source in (xc_source(user='different'), xc_source(state_id='b' * 32)):
        other, channels = import_xc(monkeypatch, tmp_path, source, streams, new['A'].uuid)
        assert other.last_channel is None
        assert channels['A'].uuid != new['A'].uuid


def test_direct_xc_duplicate_and_missing_stream_ids(monkeypatch, tmp_path):
    streams = [dict(name='A', stream_id='a/b.42'), dict(name='Skip'), dict(name='B', stream_id='a/b.42')]
    direct, channels = import_xc(monkeypatch, tmp_path, xc_source(), streams)
    assert set(channels) == {'A', 'B'}
    assert channels['A'].uuid != channels['B'].uuid
    assert direct.stream(channels['A'])[0].endswith('/a%2Fb.42.ts')
    again, _ = import_xc(monkeypatch, tmp_path, xc_source(), streams[::-1], channels['A'].uuid)
    assert again.last_channel is None
    with pytest.raises(PlaylistError):
        import_xc(monkeypatch, tmp_path, xc_source(), [dict(name='Skip')])
    with again.open() as db:
        assert db.info()[0] == again.revision


def legacy_xc(directory):
    """Build the v1 layout with the same address and guide keys as M3U."""
    from dataclasses import replace
    from tvhplayer.core.iptv_catalog import fingerprint

    source = xc_source()
    entries = list(rows(1100))
    for i, entry in enumerate(entries):
        entry.url = f'https://test.invalid/base/live/a%40b/before/{i}.ts'
        entry.headers = source.request_headers
        entry.attrs['tvg-id'] = 'shared'
    with closing(Catalog(directory, replace(source, source_type='m3u'))) as db:
        revision = db.replace(entries)
        channel = db.page(revision, after=1050)[0][1]
        db.db.execute('UPDATE meta SET fingerprint=?', (fingerprint(source),))
    return source, revision, channel


def test_offline_xc_upgrade_can_be_cancelled_and_retried(tmp_path, monkeypatch):
    from tvhplayer.core import direct_playlist

    source, revision, previous = legacy_xc(tmp_path)
    monkeypatch.setattr(direct_playlist, 'fetch_source', lambda *a, **kw: pytest.fail('network'))
    direct = direct_playlist.DirectPlaylist(tmp_path, source, False, previous.uuid)
    with pytest.raises(PlaylistError, match='stopped'):
        direct.get_channels(lambda message: direct.close())
    with direct.open() as db:
        assert db.db.execute('PRAGMA user_version').fetchone() == (1,)
        assert db.db.execute('SELECT revision FROM meta').fetchone() == (revision,)
        assert db.db.execute("SELECT count(*) FROM stream WHERE address LIKE 'https%'").fetchone() == (1100,)
    for _ in range(2):
        direct = direct_playlist.DirectPlaylist(tmp_path, source, False, previous.uuid)
        direct.get_channels()
        assert direct.last_channel.name == previous.name
        assert direct.last_channel.uuid != previous.uuid
        assert direct.stream(direct.last_channel) == ('https://test.invalid/base/live/a%40b/before/1050.ts',
                                                       source.request_headers)
        with direct.open() as db:
            assert db.db.execute('PRAGMA user_version').fetchone() == (2,)
            assert db.db.execute("SELECT count(*) FROM stream WHERE address LIKE 'https%'").fetchone() == (0,)
            assert db.page(direct.revision, group=2, text='TV 1050')[0][1] == direct.last_channel
            assert db.page(direct.revision, text='TV 1050')[0][1] == direct.last_channel
            with pytest.raises(StaleCatalog):
                db.stream(revision, previous)


@pytest.mark.parametrize('user,duplicate,restore', [('a@b', False, True), ('a@b', True, False),
                                                    ('different', False, False)])
def test_xc_refresh_upgrades_only_unambiguous_saved_keys(tmp_path, monkeypatch, user, duplicate, restore):
    _, _, previous = legacy_xc(tmp_path)
    streams = [dict(name='A', stream_id=1050)]
    if duplicate:
        streams.append(dict(name='B', stream_id=1050))
    direct, channels = import_xc(monkeypatch, tmp_path, xc_source('new', user), streams, previous.uuid)
    assert direct.last_channel == (channels['A'] if restore else None)


def test_ambiguous_legacy_xc_id_cannot_resume_after_one_copy_disappears(tmp_path, monkeypatch):
    source, _, previous = legacy_xc(tmp_path)
    with closing(Catalog(tmp_path, source)) as db:
        db.db.execute("UPDATE stream SET address='https://test.invalid/base/live/a%40b/before/1050.m3u8' WHERE id=1")
    direct, _ = import_xc(monkeypatch, tmp_path, source, [dict(name='A', stream_id=1050)], previous.uuid)
    assert direct.last_channel is None


def test_direct_xc_download_precedes_write_and_conversion_is_batched(tmp_path, monkeypatch):
    from tvhplayer.core import playlist
    from tvhplayer.core.direct_playlist import DirectPlaylist

    source = xc_source()
    direct = DirectPlaylist(tmp_path, source, True)
    visited = []

    def unlocked():
        # Downloads never take a writer lock, even on a retry.
        with direct.open() as other:
            other.db.execute('BEGIN IMMEDIATE')
            other.db.rollback()

    def chunks(*args):
        unlocked()
        yield b'['
        yield json.dumps({'stream_id': 1}).encode() + b']'
        unlocked()

    def streams(_path, _cancelled):
        for i in range(1, 3001):
            visited.append(i)
            yield {'stream_id': i}

    monkeypatch.setattr(playlist, '_xtream_json', lambda *args: unlocked() or [])
    monkeypatch.setattr(playlist, '_chunks', chunks)
    monkeypatch.setattr(playlist, 'iter_json_array', streams)

    def progress(message):
        if 'processed' in message:
            direct.close()

    with pytest.raises(PlaylistError, match='stopped'):
        direct.get_channels(progress)
    assert len(visited) == 1000
    assert not list(tmp_path.glob('*.part'))
    with direct.open() as db:
        assert db.info() is None


def test_xc_password_retry_cannot_reuse_previous_account_on_timeout(tmp_path, monkeypatch):
    from tvhplayer.core import playlist
    from tvhplayer.core.direct_playlist import DirectPlaylist

    streams = [dict(name='Station', stream_id=12)]
    original, channels = import_xc(monkeypatch, tmp_path, xc_source(), streams)
    channel = channels['Station']
    replacement = xc_source('changed')
    retry = DirectPlaylist(tmp_path, replacement, False, channel.uuid)

    def timeout(*args, **kwargs):
        raise playlist.requests.Timeout()

    with monkeypatch.context() as patch:
        patch.setattr(playlist.requests.Session, 'get', timeout)
        with pytest.raises(PlaylistError):
            retry.get_channels()
    with retry.open() as db:
        assert db.info() is None
    assert original.stream(channel)[0].endswith('/before/12.ts')
    updated, _ = import_xc(monkeypatch, tmp_path, replacement, streams, channel.uuid)
    assert updated.stream(updated.last_channel)[0].endswith('/changed/12.ts')


def _hidden_list(tmp_path, entries, listed=None):
    from tvhplayer.core.iptv_catalog import Choice
    source = PlaylistSource('Hidden', 'x', 'direct', state_id='c' * 32)
    db = Catalog(tmp_path, source)
    return db, db.replace(entries), Choice


def _entry(name, url, group='', guide=''):
    return PlaylistEntry(name, f'https://h.invalid/{url}', {}, [group] if group else [], {'tvg-id': guide} if guide else {})


def test_left_out_channels_are_in_no_list_and_search(tmp_path):
    entries = [_entry(f'TV {n}', n, ('One', 'Two', '')[n % 3]) for n in range(400)]
    db, revision, Choice = _hidden_list(tmp_path, entries)
    with closing(db):
        listed = db.listing(revision)
        assert [channel.name for channel in listed[:2]] == ['TV 0', 'TV 1'] and not any(ch.hidden for ch in listed)
        # The whole of Two, and the first channel of the others.
        kept = [channel.key for n, channel in enumerate(listed) if n % 3 != 1 and n > 2]
        choice = Choice.of(listed, kept)
        assert choice.groups == ('Two',) and len(choice.channels) == 2
        db.hide(revision, choice)
        assert db.shown_size(revision) == len(kept) == sum(not channel.hidden for channel in db.listing(revision))
        assert db.groups(revision) == [(1, 'One', 133)]
        for text, group, order in (('', None, None), ('tv 1', None, None), ('1', None, None), ('tv 3', 1, None),
                                   ('', 1, 'name'), ('', None, 'number'), ('tv 1', None, 'name')):
            size = db.select(revision, text, group, order, False, lambda: False)
            found = []
            while len(found) < size:
                found += [channel for _, channel in db.page(revision, len(found), selected=True)]
            names = {channel.name for channel in found}
            wanted = {f'TV {n}' for n in range(3, 400) if n % 3 != 1 and text in f'tv {n}' and (group is None or not n % 3)}
            assert names == wanted and len(found) == len(wanted)
            first = {channel.name for _, channel in db.page(revision, text=text, group=group)}
            assert first <= wanted and len(first) == min(len(wanted), 100)
        gone = db._channel(bytes.fromhex(listed[0].key), 'TV 0', '', '', '').uuid
        db.select(revision, '', None, None, False, lambda: False)
        assert db.find(revision, gone, selected=True) == -1
        # Nothing is written for the choice it has, and all are back without one.
        changes = db.db.total_changes
        db.hide(revision, choice)
        assert db.db.total_changes == changes
        db.hide(revision, Choice())
        assert db.shown_size(revision) == 400 and len(db.groups(revision)) == 2


def test_a_choice_follows_channels_whose_addresses_change(tmp_path):
    def entries(day):
        return [_entry('News', f'{day}/1', 'A'), _entry('Sport', f'{day}/2', 'A'), _entry('Sport', f'{day}/3', 'A'),
                _entry('Film', f'{day}/4', 'A'), _entry('Kids', f'{day}/5', 'B')]

    db, revision, Choice = _hidden_list(tmp_path, entries('mon'))
    with closing(db):
        listed = db.listing(revision)
        # News and one of the two called Sport.
        choice = Choice.of(listed, [channel.key for channel in listed[2:]])
        revision = db.replace(entries('tue'))
        db.hide(revision, choice)
        # Which Sport it was cannot be told any more, so neither is hidden.
        assert [channel.name for channel in db.listing(revision) if channel.hidden] == ['News']
        # A group that is away for a day is still left out when it comes back.
        listed = db.listing(revision)
        choice = Choice.of(listed, [channel.key for channel in listed[:4]])
        assert choice.groups == ('B',)
        revision = db.replace(entries('wed')[:4])
        listed = db.listing(revision)
        choice = Choice.of(listed, [channel.key for channel in listed], choice)
        assert choice.groups == ('B',)
        revision = db.replace(entries('thu'))
        db.hide(revision, choice)
        assert db.shown_size(revision) == 4


def test_choosing_from_a_long_list_is_quick(tmp_path):
    import time
    size = 60000
    db, revision, Choice = _hidden_list(tmp_path, (_entry(f'TV {n}', n, f'Group {n % 500}') for n in range(size)))
    with closing(db):
        started = time.monotonic()
        listed = db.listing(revision)
        choice = Choice.of(listed, [channel.key for n, channel in enumerate(listed) if n % 500 < 250 and n % 7])
        db.hide(revision, choice)
        assert db.select(revision, '', None, None, False, lambda: False) == db.shown_size(revision)
        took = time.monotonic() - started
        assert took < 8, took
