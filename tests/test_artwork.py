"""Posters: fetched a few at a time, without anything of the source, and kept on disk within a budget."""

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tvhplayer.core import artwork
from tvhplayer.core.artwork import ArtCache, ArtLoader, fetch, is_picture_address

PICTURE = b'\x89PNG\r\n\x1a\n' + bytes(2000)


@pytest.fixture
def host():
    state = type('State', (), {'asked': [], 'headers': [], 'hold': None, 'kind': 'image/png', 'body': PICTURE,
                               'status': 200, 'length': True})()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state.asked.append(self.path)
            state.headers.append(dict(self.headers))
            if state.hold is not None:
                state.hold.wait(20)
            self.send_response(state.status)
            self.send_header('Content-Type', state.kind)
            if state.length:
                self.send_header('Content-Length', str(len(state.body)))
            self.end_headers()
            try:
                self.wfile.write(state.body)
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f'http://127.0.0.1:{server.server_address[1]}'
    yield state
    if state.hold is not None:
        state.hold.set()
    server.shutdown()
    server.server_close()


def _wait(what, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until and not what():
        time.sleep(0.01)
    return what()


def test_a_picture_is_fetched_with_nothing_of_the_source(host, monkeypatch):
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    assert fetch(host.url + '/a.png') == PICTURE
    sent = {name.lower() for name in host.headers[0]}
    assert not sent & {'cookie', 'authorization', 'referer', 'origin'}
    # It says which program asks, and nothing of whose stream it is.
    assert host.headers[0]['User-Agent'] == 'TVHplayer'


@pytest.mark.parametrize('change, value', [
    ('kind', 'text/html'), ('status', 404), ('status', 500), ('body', b''), ('body', bytes(artwork.MAX_BYTES + 1))])
def test_what_is_no_poster_is_not_kept(host, change, value):
    setattr(host, change, value)
    assert fetch(host.url + '/a.png') is None


def test_a_file_that_grows_past_the_limit_without_saying_its_length_is_given_up(host):
    host.body, host.length = bytes(artwork.MAX_BYTES + 70000), False
    assert fetch(host.url + '/a.png') is None


@pytest.mark.parametrize('url', ['', None, 'file:///etc/passwd', 'ftp://x/a.png', 'data:image/png;base64,AAAA', 'x' * 9,
                                 'http://x/' + 'a' * 5000])
def test_only_a_web_address_is_asked(url):
    assert not is_picture_address(url) and fetch(url) is None


def test_a_server_that_is_not_there_gives_nothing():
    assert fetch('http://127.0.0.1:9/a.png') is None


def test_pictures_are_kept_and_the_ones_shown_longest_ago_go_first(tmp_path):
    cache = ArtCache(tmp_path / 'art', budget=10000)
    assert cache.get('http://p/1') is None
    for number in range(1, 4):
        path = cache.put(f'http://p/{number}', bytes(3000))
        os.utime(path, (number * 100, number * 100))
    assert cache.get('http://p/1').read_bytes() == bytes(3000)
    # The first was shown just now; the second is the oldest.
    cache.put('http://p/4', bytes(3000))
    kept = {number for number in range(1, 5) if cache.get(f'http://p/{number}') is not None}
    assert kept == {1, 3, 4}
    assert sum(file.stat().st_size for file in (tmp_path / 'art').iterdir()) <= 10000
    assert 'p' not in ''.join(file.name for file in (tmp_path / 'art').iterdir()).replace('part', '')
    cache.clear()
    assert not list((tmp_path / 'art').iterdir())
    # A cache whose folder is gone starts again.
    assert ArtCache(tmp_path / 'none').get('http://p/1') is None


def test_a_loader_fetches_keeps_and_tells_everyone_who_asked(host, tmp_path):
    loader = ArtLoader(ArtCache(tmp_path / 'art'))
    got = []
    try:
        host.hold = threading.Event()
        first = loader.ask(host.url + '/a.png', lambda url, path: got.append(('one', path)))
        assert _wait(lambda: host.asked)
        second = loader.ask(host.url + '/a.png', lambda url, path: got.append(('two', path)))
        assert first is not None and second is not None
        host.hold.set()
        assert _wait(lambda: len(got) == 2)
        assert {name for name, _path in got} == {'one', 'two'} and got[0][1].read_bytes() == PICTURE
        # Asked twice at once, fetched once; asked again, it comes from the disk.
        loader.ask(host.url + '/a.png', lambda url, path: got.append(('three', path)))
        assert _wait(lambda: len(got) == 3) and host.asked == ['/a.png']
    finally:
        loader.close()


def test_at_most_four_are_fetched_at_once_and_the_newest_first(tmp_path):
    may_end, started, order, most = threading.Semaphore(0), threading.Semaphore(0), [], [0, 0]
    guard = threading.Lock()

    def slow(url, cancelled):
        with guard:
            most[0] += 1
            most[1] = max(most)
            order.append(url)
        started.release()
        may_end.acquire(timeout=20)
        with guard:
            most[0] -= 1
        return PICTURE

    loader = ArtLoader(ArtCache(tmp_path / 'art'), fetch=slow)
    done = []
    try:
        for number in range(12):
            loader.ask(f'http://p/{number}', lambda url, path: done.append(url))
        for _ in range(4):
            assert started.acquire(timeout=10)
        time.sleep(0.1)
        assert most[1] == 4 and len(order) == 4
        # The next four are held as well: free to end, one could overtake another before it is noted.
        may_end.release(4)
        for _ in range(4):
            assert started.acquire(timeout=10)
        second = set(order[4:8])
        may_end.release(12)
        assert _wait(lambda: len(done) == 12)
        assert most[1] == 4
        # Of those that waited, the one asked for last was fetched first.
        waited = [f'http://p/{number}' for number in range(12) if f'http://p/{number}' not in order[:4]]
        # Four are picked at once when the first four end, so their order among themselves is not fixed.
        assert second == set(waited[-4:])
    finally:
        may_end.release(12)
        loader.close()


def test_a_request_taken_back_is_not_fetched_and_tells_nobody(tmp_path):
    release, fetched, done = threading.Event(), [], []

    def slow(url, cancelled):
        fetched.append(url)
        release.wait(20)
        return PICTURE

    loader = ArtLoader(ArtCache(tmp_path / 'art'), workers=1, fetch=slow)
    try:
        loader.ask('http://p/busy', lambda url, path: done.append(url))
        assert _wait(lambda: fetched == ['http://p/busy'])
        ticket = loader.ask('http://p/gone', lambda url, path: done.append(url))
        kept = loader.ask('http://p/kept', lambda url, path: done.append(url))
        loader.take_back('http://p/gone', ticket)
        loader.take_back('http://p/unknown', object())
        release.set()
        assert _wait(lambda: len(done) == 2) and kept is not None
        assert 'http://p/gone' not in fetched and sorted(done) == ['http://p/busy', 'http://p/kept']
    finally:
        release.set()
        loader.close()


def test_more_requests_than_can_wait_drop_the_oldest(tmp_path, monkeypatch):
    monkeypatch.setattr(artwork, 'MOST_WAITING', 5)
    release, fetched = threading.Event(), []

    def slow(url, cancelled):
        fetched.append(url)
        release.wait(20)
        return PICTURE

    loader = ArtLoader(ArtCache(tmp_path / 'art'), workers=1, fetch=slow)
    done = []
    try:
        loader.ask('http://p/busy', lambda url, path: done.append(url))
        assert _wait(lambda: fetched)
        for number in range(20):
            loader.ask(f'http://p/{number}', lambda url, path: done.append(url))
        release.set()
        assert _wait(lambda: len(done) == 6)
        time.sleep(0.1)
        assert sorted(done) == sorted(['http://p/busy'] + [f'http://p/{number}' for number in range(15, 20)])
    finally:
        release.set()
        loader.close()


def test_a_picture_that_failed_is_not_asked_for_again_at_once(tmp_path):
    now, fetched, done = [1000.0], [], []

    def failing(url, cancelled):
        fetched.append(url)
        return None

    loader = ArtLoader(ArtCache(tmp_path / 'art'), fetch=failing, clock=lambda: now[0])
    try:
        assert loader.ask('http://p/1', lambda url, path: done.append(path)) is not None
        assert _wait(lambda: done == [None])
        assert loader.ask('http://p/1', lambda url, path: done.append(path)) is None
        now[0] += artwork.RETRY_SECONDS + 1
        assert loader.ask('http://p/1', lambda url, path: done.append(path)) is not None
        assert _wait(lambda: len(fetched) == 2)
        assert loader.ask('not an address', lambda url, path: None) is None
    finally:
        loader.close()


def test_a_closed_loader_asks_and_tells_nothing_more(tmp_path):
    release, done = threading.Event(), []

    def slow(url, cancelled):
        release.wait(20)
        return PICTURE

    loader = ArtLoader(ArtCache(tmp_path / 'art'), workers=1, fetch=slow)
    loader.ask('http://p/1', lambda url, path: done.append(url))
    loader.ask('http://p/2', lambda url, path: done.append(url))
    loader.close()
    release.set()
    time.sleep(0.2)
    assert done == [] and loader.ask('http://p/3', lambda url, path: done.append(url)) is None
