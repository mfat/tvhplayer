"""Shows looked up on TVmaze: what is sent, what is accepted, and what is kept. Never the real one."""

import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QColor, QImage

from tests.test_pyqt6_ui import _wait_until
from tests.test_start_screen import _watched, server  # noqa: F401
from tvhplayer.core.config import _normalize
from tvhplayer.core.tvmaze import NOTHING, SEARCH, Busy, ShowCache, pick, show_name

POSTER = 'https://static.tvmaze.com/uploads/images/medium_portrait/1/2.jpg'


def _picture():
    image, buffer = QImage(210, 295, QImage.Format.Format_RGB32), QBuffer()
    image.fill(QColor('green'))
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(buffer.data())


class Web:
    """Stands in for requests' session."""

    def __init__(self, shows=(), status=200, headers=None, picture=b''):
        self.shows, self.status, self.headers, self.picture = shows, status, headers or {}, picture
        self.asked = []

    def get(self, address, params=None, headers=None, **_more):
        self.asked.append((address, params, headers))
        answer = requests.Response()
        answer.status_code = self.status
        answer.headers.update(self.headers)
        data = json.dumps([{'score': 1, 'show': show} for show in self.shows]).encode() if address == SEARCH else self.picture
        answer.raw = _Raw(data)
        return answer


class _Raw(io.BytesIO):
    def read(self, size=-1, decode_content=False):
        return super().read(size)

    def release_conn(self):
        pass


SHOW = {'name': 'Planet Earth', 'summary': '<p>The <b>natural</b> world &amp; more.</p>', 'image': {'medium': POSTER}}


class Clock:
    def __init__(self):
        self.now, self.waits = 1_800_000_000.0, []

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def _cache(tmp_path, web):
    clock = Clock()
    return ShowCache(tmp_path / 'shows', web, clock, clock.wait), clock


@pytest.mark.parametrize('title, name', [
    ('Planet Earth', 'Planet Earth'), ('Planet Earth (2006)', 'Planet Earth'), ('New: Planet Earth [HD]', 'Planet Earth'),
    ('Planet Earth S01E03', 'Planet Earth'), ('Planet Earth Season 2 Episode 1', 'Planet Earth'), ('News', ''), ('Sport', ''),
    ('', ''), (None, ''), ('--', ''), ('24', ''),
])
def test_only_the_name_of_the_show_is_looked_for(title, name):
    assert show_name(title) == name


def test_only_a_show_called_just_that_is_taken():
    answer = [{'show': {'name': 'Planet Earth II'}}, {'show': {'name': 'The PLANET earth'}}]
    assert pick('Planet Earth', answer)['name'] == 'The PLANET earth'
    assert pick('Planet Earth', answer[:1]) is None and pick('X', None) is None and pick('X', [5, {'show': None}, {'show': {'name': 3}}]) is None


def test_what_is_sent_and_kept(tmp_path):
    web = Web([SHOW], picture=_picture())
    cache, clock = _cache(tmp_path, web)
    found = cache.find('Planet Earth (2006)')
    assert found.about == 'The natural world & more.' and open(found.picture, 'rb').read() == web.picture
    assert web.asked[0] == (SEARCH, {'q': 'Planet Earth'}, {'User-Agent': 'TVHplayer'}) and len(web.asked) == 2
    # The second request waits its turn.
    assert clock.waits == [1.0]
    assert cache.find('planet earth') == found and _cache(tmp_path, web)[0].find('Planet Earth') == found and len(web.asked) == 2
    clock.now += 31 * 24 * 3600
    cache.find('Planet Earth')
    assert len(web.asked) == 4


def test_that_nothing_was_found_is_kept_for_a_week(tmp_path):
    web = Web([dict(SHOW, name='Planet Earth II')])
    cache, clock = _cache(tmp_path, web)
    assert cache.find('Planet Earth') == NOTHING and cache.find('Planet Earth') == NOTHING and len(web.asked) == 1
    clock.now += 8 * 24 * 3600
    cache.find('Planet Earth')
    assert len(web.asked) == 2


def test_when_tvmaze_asks_to_wait_nothing_more_is_sent(tmp_path):
    web = Web(status=429, headers={'Retry-After': '120'})
    cache, clock = _cache(tmp_path, web)
    for title in ('Planet Earth', 'Another Show'):
        with pytest.raises(Busy):
            cache.find(title)
    assert len(web.asked) == 1
    clock.now += 121
    web.status, web.shows = 200, [dict(SHOW, image=None)]
    assert cache.find('Planet Earth').about and len(web.asked) == 2


def test_failures_are_not_kept(tmp_path):
    web = Web(status=500)
    cache, _clock = _cache(tmp_path, web)
    with pytest.raises(requests.HTTPError):
        cache.find('Planet Earth')
    web.status, web.shows, web.picture = 200, [SHOW], b'<html>no picture</html>'
    found = cache.find('Planet Earth')
    assert found.about and found.picture == ''


def test_a_picture_that_could_not_be_loaded_is_tried_again_soon(tmp_path):
    web = Web([SHOW], picture=_picture())
    real, down = web.get, [True]

    def get(address, **more):
        if address == POSTER and down[0]:
            raise requests.ConnectionError('gone')
        return real(address, **more)

    web.get = get
    cache, clock = _cache(tmp_path, web)
    found = cache.find('Planet Earth')
    assert found.about and not found.picture and not cache.find('Planet Earth').picture and len(web.asked) == 1
    down[0] = False
    clock.now += 3700
    assert cache.find('Planet Earth').picture
    clock.now += 7200
    cache.find('Planet Earth')
    assert len(web.asked) == 3


def test_a_picture_from_elsewhere_and_a_damaged_file(tmp_path):
    folder = tmp_path / 'shows'
    folder.mkdir()
    (folder / 'shows.json').write_text('{"a": 5, "planet earth": ["x", 1, 2]')
    web = Web([dict(SHOW, image={'medium': 'http://127.0.0.1/secret'})])
    cache, _clock = _cache(tmp_path, web)
    assert cache.find('Planet Earth').picture == '' and len(web.asked) == 1


def test_a_service_turned_off_meanwhile_is_not_asked(tmp_path):
    web = Web([SHOW], picture=_picture())
    cache = ShowCache(tmp_path / 'shows', web, wait=lambda _seconds: None, stopped=lambda: bool(web.asked))
    found = cache.find('Planet Earth')
    assert found.about and not found.picture and len(web.asked) == 1


def test_the_oldest_are_forgotten(tmp_path, monkeypatch):
    from tvhplayer.core import tvmaze
    monkeypatch.setattr(tvmaze, 'MOST', 3)
    cache, clock = _cache(tmp_path, Web())
    for number in range(5):
        cache.find(f'Some Show {number}')
        clock.now += 10
    assert list(json.loads((tmp_path / 'shows' / 'shows.json').read_text())) == [f'some show {n}' for n in (2, 3, 4)]


@pytest.fixture
def site():
    """A web server on this computer, for the sessions the app really makes."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers.get('Authorization')))
            body = _picture() if 'picture' in self.path else json.dumps([{'show': dict(SHOW, image=None)}]).encode()
            self.send_response(404 if 'gone' in self.path else 200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    web = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{web.server_port}', asked
    web.shutdown()
    web.server_close()


def test_over_a_connection_of_its_own(tmp_path, monkeypatch, site):
    from tvhplayer.core import tvmaze
    address, asked = site
    monkeypatch.setattr(tvmaze, 'SEARCH', address + '/search')
    assert ShowCache(tmp_path / 'shows').find('Planet Earth').about == 'The natural world & more.'
    assert asked == [('/search?q=Planet+Earth', None)]


def test_a_picture_of_the_guide_is_read_from_the_server(site):
    from tvhplayer.start_offers import PICTURE_SIZE, read_picture
    address, asked = site
    image = read_picture(address + '/imagecache/picture', ('user', 'secret'))
    assert image.size() == PICTURE_SIZE and asked[0][1].startswith('Basic ')
    assert read_picture(address + '/picture/gone') is None and read_picture(address + '/text') is None


# On the start screen

@pytest.fixture
def looked(server, tmp_path):  # noqa: F811
    web = Web([dict(SHOW, name='Evening Report')], picture=_picture())
    server.window.start.shows._cache = ShowCache(tmp_path / 'shows', web, wait=lambda _seconds: None)
    server.web = web
    return server


def test_nothing_is_sent_until_it_is_turned_on(looked):
    window = looked.window
    assert _normalize({})['online_recommendations'] is False
    _watched(looked, 'news')
    time.sleep(0.05)
    assert looked.web.asked == []
    dialog = window.show_settings()
    dialog.show_page('Content')
    dialog.online_check.click()
    assert window.config['online_recommendations'] is True
    widgets = lambda: looked.screen.card_widgets
    # The screen does not wait for it.
    assert widgets()['name'].text() == 'News' and not widgets()['picture'].isVisible()
    _wait_until(looked.app, lambda: widgets()['about'].text(), 'the description')
    assert widgets()['about'].text() == 'The natural world & more.' and widgets()['picture'].isVisible()
    assert widgets()['picture'].height() == 81 and widgets()['picture'].width() == 58
    assert [params for _address, params, _headers in looked.web.asked if params] == [{'q': 'Evening Report'}]


def test_it_is_turned_off_by_itself(looked):
    window = looked.window
    window.set_online_recommendations(True)
    _watched(looked, 'news')
    _wait_until(looked.app, lambda: looked.screen.card_widgets['about'].text(), 'the description')
    window.set_online_service_chosen('tvmaze', False)
    assert not looked.screen.card_widgets['about'].isVisible() and window.may_ask_online('sportscore')
    count = len(looked.web.asked)
    window.start.shows._known.clear()
    window.start.refresh()
    time.sleep(0.05)
    assert len(looked.web.asked) == count


def test_the_guides_own_comes_first(looked):
    window = looked.window
    event = window._now_next['news'].now
    event.description, event.image = 'From the guide.', 'imagecache/1'
    window.set_online_recommendations(True)
    _watched(looked, 'news')
    time.sleep(0.05)
    assert looked.web.asked == [] and looked.screen.card_widgets['about'].text() == 'From the guide.'
    # Only the picture is missing.
    event.image = ''
    window.start.refresh()
    _wait_until(looked.app, lambda: looked.screen.card_widgets['picture'].isVisible(), 'the picture')
    assert looked.screen.card_widgets['about'].text() == 'From the guide.'


def test_no_match_and_no_answer_leave_no_empty_place(looked):
    looked.web.shows = []
    looked.window.set_online_recommendations(True)
    _watched(looked, 'news')
    shows = looked.window.start.shows
    _wait_until(looked.app, lambda: 'Evening Report' in shows._known, 'the answer')
    assert not looked.screen.card_widgets['picture'].isVisible() and not looked.screen.card_widgets['about'].isVisible()
    shows._known.clear()
    shows._cache.find = lambda name: (_ for _ in ()).throw(OSError('no'))
    looked.window.start.refresh()
    _wait_until(looked.app, lambda: shows._failed, 'the failure')
    assert shows._asking is None and not looked.screen.card_widgets['picture'].isVisible()


def test_about_names_tvmaze():
    from PyQt6.QtWidgets import QLabel
    from tvhplayer.about_dialog import AboutDialog
    dialog = AboutDialog('1', '', 'mpv')
    assert any('https://www.tvmaze.com' in label.text() and 'CC BY-SA' in label.text() for label in dialog.findChildren(QLabel))
