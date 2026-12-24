import threading
from contextlib import closing

import pytest

from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog, StaleCatalog
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_sync import PlaylistSource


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


def test_catalog_reopen_without_provider_and_cache_erasure(tmp_path, source, monkeypatch):
    from tvhplayer.core import direct_playlist
    from tvhplayer.core.playlist import Playlist

    source.source_type = 'xc'
    reads = []

    def load(location, cancelled, headers):
        reads.append(location)
        return Playlist(list(rows(500)))

    monkeypatch.setattr(direct_playlist, 'load_xtream', load)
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

    def download(url, cancelled, headers):
        if not waiting.is_set():
            waiting.set()
            assert resume.wait(5)
            return b'#EXTM3U\nhttps://test.invalid/obsolete'
        return b'#EXTM3U\nhttps://test.invalid/current'

    def first_load():
        try:
            old.get_channels()
        except PlaylistError as error:
            failures.append(str(error))

    monkeypatch.setattr(playlist, '_download', download)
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
