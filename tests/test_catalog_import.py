import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tvhplayer.core import catalog_import, playlist, worker_process
from tvhplayer.core.direct_playlist import DirectPlaylist
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.playlist import iter_json_array, xtream_playlist_url
from tvhplayer.core.playlist_source import PlaylistSource


def never():
    return False


def items(tmp_path, text, chunk=None, monkeypatch=None):
    path = tmp_path / 'list.json'
    path.write_text(text, encoding='utf-8')
    if chunk:
        monkeypatch.setattr(playlist, '_JSON_CHUNK', chunk)
    return list(iter_json_array(path, never))


@pytest.mark.parametrize('chunk', [1, 2, 3, 7, 1000])
def test_json_list_is_read_the_same_in_any_pieces(tmp_path, monkeypatch, chunk):
    rows = [{'name': 'ورزش "]},{["', 'id': 12345}, 678901, 'a, b]', None, [1, [2]], {}, -1.5e3]
    for text in (json.dumps(rows), json.dumps(rows, indent=2, ensure_ascii=False), '\ufeff' + json.dumps(rows)):
        assert items(tmp_path, text, chunk, monkeypatch) == rows
    assert items(tmp_path, ' [ ] ', chunk, monkeypatch) == []


@pytest.mark.parametrize('text', ['', '{}', '{"user_info":{"auth":0}}', '[', '[{}', '[{} {}]', '[,{}]', '[{}', '<html>',
                                  '[{"a":}]', '["cut'])
def test_a_broken_json_list_is_refused(tmp_path, text):
    with pytest.raises(PlaylistError):
        items(tmp_path, text)


@pytest.fixture
def provider():
    """A local Xtream server. ``wait`` holds the stream list back halfway."""
    state = type('State', (), {'streams': [], 'wait': None, 'asked': 0, 'truncate': False})()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if 'get_live_streams' in self.path:
                body = json.dumps(state.streams).encode()
                state.asked += 1
            elif 'get_live_categories' in self.path:
                body = json.dumps([{'category_id': '1', 'category_name': 'News'}]).encode()
            else:
                body = json.dumps({'user_info': {'auth': 1, 'max_connections': '2'}}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            half = len(body) // 2
            try:
                self.wfile.write(body[:half])
                self.wfile.flush()
                if state.wait is not None and 'get_live_streams' in self.path:
                    state.wait.wait(5)
                if not (state.truncate and 'get_live_streams' in self.path):
                    self.wfile.write(body[half:])
            except OSError:
                pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.source = PlaylistSource('X', xtream_playlist_url(
        f'http://127.0.0.1:{server.server_port}', 'user', 'secret'), 'direct', source_type='xc')
    yield state
    server.shutdown()
    server.server_close()


def streams(count):
    return [dict(stream_id=n, name=f'TV {n}', category_id='1', epg_channel_id=f'id{n}') for n in range(1, count + 1)]


@pytest.fixture
def in_process(monkeypatch):
    monkeypatch.setattr(catalog_import, 'PROCESS_BYTES', 0)


def test_a_long_list_is_imported_by_another_process(tmp_path, provider, in_process, monkeypatch):
    monkeypatch.setattr(catalog_import, 'read_source', lambda *args: pytest.fail('imported here'))
    provider.streams = streams(2500)
    direct = DirectPlaylist(tmp_path, provider.source, True)
    messages = []
    first = direct.get_channels(messages.append)
    assert (direct.size, first[0].name, direct.counts) == (2500, 'TV 1', {1: 2500})
    assert direct.stream(first[0])[0].endswith('/live/user/secret/1.ts')
    assert direct.details['connections'] == '2' and 'xmltv.php' in direct.details['guide']
    assert 'secret' not in ''.join(messages)
    assert not list(tmp_path.glob('*.part'))


@pytest.mark.parametrize('moment', ['download', 'import'])
def test_cancelling_a_refresh_is_quick_and_keeps_the_list(tmp_path, provider, in_process, monkeypatch, moment):
    provider.streams = streams(20)
    direct = DirectPlaylist(tmp_path, provider.source, True)
    direct.get_channels()
    revision = direct.revision
    again = DirectPlaylist(tmp_path, provider.source, True)
    provider.streams = streams(60000)
    provider.wait = threading.Event() if moment == 'download' else None
    errors = []

    def progress(message):
        if moment == 'import' and 'processed' in message:
            again.close()

    def load():
        try:
            again.get_channels(progress)
        except PlaylistError as error:
            errors.append(str(error))

    worker = threading.Thread(target=load)
    worker.start()
    if moment == 'download':
        while provider.asked < 2:
            time.sleep(0.01)
        again.close()
        provider.wait.set()
    worker.join(20)
    assert not worker.is_alive() and errors == [playlist.STOPPED]
    assert not list(tmp_path.glob('*.part'))
    with again.open() as db:
        assert db.info()[:2] == (revision, 20)
        db.db.execute('BEGIN IMMEDIATE')
        db.db.rollback()


def test_a_worker_that_dies_is_reported(tmp_path, provider, in_process, monkeypatch):
    provider.streams = streams(5)
    monkeypatch.setattr(worker_process, '_worker', os.abort)
    with pytest.raises(PlaylistError, match='could not be read'):
        DirectPlaylist(tmp_path, provider.source, True).get_channels()


def test_a_reply_cut_short_keeps_the_list(tmp_path, provider):
    provider.streams = streams(50)
    DirectPlaylist(tmp_path, provider.source, True).get_channels()
    provider.truncate = True
    with pytest.raises(PlaylistError):
        DirectPlaylist(tmp_path, provider.source, True).get_channels()
    saved = DirectPlaylist(tmp_path, provider.source, False)
    saved.get_channels()
    assert saved.size == 50


def test_a_full_disk_is_named_and_the_list_kept(tmp_path, provider, monkeypatch):
    provider.streams = streams(50)
    DirectPlaylist(tmp_path, provider.source, True).get_channels()

    def full(*_args):
        raise sqlite3.OperationalError('database or disk is full')

    with monkeypatch.context() as patch:
        patch.setattr(Catalog, '_index_identities', full)
        with pytest.raises(PlaylistError, match='disk space'):
            DirectPlaylist(tmp_path, provider.source, True).get_channels()
    saved = DirectPlaylist(tmp_path, provider.source, False)
    saved.get_channels()
    assert saved.size == 50


def test_reading_goes_on_while_the_list_is_replaced(tmp_path, provider, in_process):
    provider.streams = streams(3000)
    direct = DirectPlaylist(tmp_path, provider.source, True)
    direct.get_channels()
    stop, errors, reads = threading.Event(), [], []

    def read():
        try:
            with direct.open() as db:
                while not stop.is_set():
                    try:
                        for query in ({'text': 'TV 29'}, {'text': 'v'}, {'group': 1, 'after': 2500}):
                            assert db.page(direct.revision, **query)
                            reads.append(1)
                    except playlist.PlaylistError as error:
                        assert 'Reload' in str(error)
                        return
        except Exception as error:
            errors.append(error)

    readers = [threading.Thread(target=read) for _ in range(3)]
    for reader in readers:
        reader.start()
    provider.streams = streams(20000)
    new = DirectPlaylist(tmp_path, provider.source, True)
    new.get_channels()
    stop.set()
    for reader in readers:
        reader.join(10)
    assert not errors and len(reads) > 10 and new.size == 20000


def test_the_guide_address_of_an_m3u_is_kept(tmp_path):
    path = tmp_path / 'tv.m3u'
    path.write_bytes('\ufeff\r\n#EXTM3U url-tvg="https://g.invalid/a.xml.gz,https://g.invalid/b"\r'
                     '#EXTINF:-1,Ä\rhttps://test.invalid/1\r\n'.encode())
    direct = DirectPlaylist(tmp_path / 'c', PlaylistSource('M', str(path), 'direct'), True)
    assert [channel.name for channel in direct.get_channels()] == ['Ä']
    assert direct.details == {'guide': 'https://g.invalid/a.xml.gz'}
    path.write_bytes('#EXTM3U\n#EXTINF:-1,Ä\nhttps://test.invalid/1\n'.encode('latin-1'))
    assert [channel.name for channel in direct.get_channels()] == ['Ä']
    assert direct.details == {'guide': ''}


def test_only_old_leftover_downloads_are_removed(tmp_path, provider):
    provider.streams = streams(1)
    old, new, other = (tmp_path / name for name in (
        f'{provider.source.state_id}-1.part', f'{provider.source.state_id}-2.part', 'other-1.part'))
    for path in (old, new, other):
        path.write_text('x')
    os.utime(old, (1, 1))
    os.utime(other, (1, 1))
    DirectPlaylist(tmp_path, provider.source, True).get_channels()
    assert not old.exists() and new.exists() and other.exists()


def test_a_list_saved_before_details_were_kept_still_opens(tmp_path, provider):
    provider.streams = streams(3)
    direct = DirectPlaylist(tmp_path, provider.source, True)
    direct.get_channels()
    with closing(sqlite3.connect(tmp_path / (provider.source.state_id + '.sqlite3'))) as db:
        db.execute('DROP TABLE detail')
        db.commit()
    direct = DirectPlaylist(tmp_path, provider.source, False)
    assert len(direct.get_channels()) == 3 and direct.details == {}


@pytest.mark.parametrize('said, address, guide', [
    ('', 'http://tv.invalid:80/get.php?username=me&password=pw&type=m3u_plus',
     'http://tv.invalid:80/xmltv.php?username=me&password=pw'),
    (' url-tvg="https://g.invalid/a.xml"', 'http://tv.invalid/get.php?username=me&password=pw', 'https://g.invalid/a.xml'),
    ('', 'http://tv.invalid/list.m3u', ''),
])
def test_an_accounts_playlist_that_names_no_guide_has_the_accounts(tmp_path, said, address, guide):
    """Added as a plain playlist, it had no guide of the provider's at all."""
    from types import SimpleNamespace
    from tvhplayer.core.catalog_import import import_file
    from tvhplayer.core.iptv_catalog import Catalog
    from tvhplayer.core.playlist_source import PlaylistSource
    path = tmp_path / 'list.m3u'
    path.write_text(f'#EXTM3U{said}\n#EXTINF:-1,One\nhttp://tv.invalid/1\n')
    source = PlaylistSource('Mine', address, 'direct')
    import_file(tmp_path / 'iptv', source, SimpleNamespace(path=str(path), guide_url='', account=None), None, lambda: False, lambda *_a: None)
    with closing(Catalog(tmp_path / 'iptv', source)) as catalog:
        assert catalog.details()['guide'] == guide
