"""An account's movies and series: asked for apart from its channels, a show's episodes when it is opened."""

import threading
from contextlib import closing

import pytest

from tests.fake_xtream import FakeXtream, _show
from tvhplayer.core import features, xtream_media
from tvhplayer.core.direct_playlist import MediaContext
from tvhplayer.core.direct_session import DirectSession, direct_info
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog, SectionLost, StaleCatalog
from tvhplayer.core.media_catalog import EMPTY, MOVIES, NEVER, READY, SERIES, STALE
from tvhplayer.core.media_state import FILE, MediaState
from tvhplayer.core.playlist import XTREAM_AUTH_FAILED, AccountError
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import Capability, SourceClosed


@pytest.fixture
def server():
    with FakeXtream() as fake:
        yield fake


@pytest.fixture
def account(tmp_path, server, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    source = PlaylistSource('Account', server.location, '', source_type='xc', request_headers={'User-Agent': 'Player/1'})
    state = MediaState(tmp_path / FILE)

    def session(refresh=False):
        return DirectSession(tmp_path / 'iptv', source, refresh, media=MediaContext(state))

    session.source, session.folder = source, tmp_path / 'iptv'
    return session


def asked(server):
    return [name for name, _params in server.asked]


def test_opening_an_account_asks_for_its_channels_only(server, account):
    opened = account(True)
    snapshot = opened.load()
    assert [channel.name for channel in snapshot.first] == ['News', 'Movie Channel']
    assert asked(server) == ['login', 'get_live_categories', 'get_live_streams']
    # It can have movies and series, and none was read yet.
    assert direct_info(account.source).supports(Capability.ON_DEMAND)
    assert (snapshot.media.movies.state, snapshot.media.series.state, snapshot.media.any) == (NEVER, NEVER, False)


def test_each_section_is_asked_for_by_itself(server, account):
    opened = account(True)
    opened.load()
    del server.asked[:]
    summary = opened.refresh_media(MOVIES)
    assert asked(server) == ['login', 'get_vod_categories', 'get_vod_streams']
    assert (summary.movies.state, summary.movies.items, summary.series.state) == (READY, 2, NEVER)
    del server.asked[:]
    summary = opened.refresh_media(SERIES)
    # The list of shows, and not one show's episodes.
    assert asked(server) == ['login', 'get_series_categories', 'get_series']
    assert (summary.series.state, summary.series.items, summary.series.lazy, summary.movies.items) == (READY, 2, True, 2)
    assert summary.movies.revision != summary.series.revision
    names = [item.name for _, item in opened.media_page(MOVIES, summary.movies.revision)]
    assert names == ['Harbour Lights (2019)', 'The Long Field (2021)']
    assert opened.media_groups(MOVIES, summary.movies.revision)[0][1:] == ('Films | 2019', 2)
    film = opened.media_page(MOVIES, summary.movies.revision)[0][1]
    assert (film.year, film.art) == (2019, 'https://pictures.invalid/movie-501.jpg')
    # Another opening has both from the file, without asking anyone.
    del server.asked[:]
    assert account().media_sections() == summary and asked(server) == []


def test_a_movie_plays_at_the_accounts_address_with_the_login_of_now(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(MOVIES).movies.revision
    first, second = (item for _, item in opened.media_page(MOVIES, revision))
    stream = opened.resolve_media(second)
    assert stream.url == server.address('movie', '502.mkv') and stream.headers == {'User-Agent': 'Player/1'}
    assert 'pass' not in repr(stream) and 'pass' not in repr(second)
    # Nothing saved holds the login.
    assert all(b'pass%20word' not in file.read_bytes() and b'pass word' not in file.read_bytes()
               for file in account.folder.iterdir())
    # The password is changed: the same titles, under the same keys, play with the new one.
    server.password = 'renewed'
    account.source.location = server.location
    again = account(True)
    again.load()
    assert again.media_sections().movies.revision == revision
    assert again.resolve_media(first).url == server.address('movie', '501.mp4')
    assert again.media_item(MOVIES, first.key).name == first.name


def test_a_shows_episodes_are_asked_for_once_when_it_is_opened(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    assert server.count('get_series_info') == 0
    assert opened.media_seasons(revision, show.key) == [(1, 2), (2, 2)]
    episodes = [item for _, item in opened.media_episodes(revision, show.key, 2)]
    assert [(item.season, item.episode, item.title, item.runtime) for item in episodes] == [
        (2, 1, 'Return', 2700), (2, 3, 'Drift', 2700)]
    assert episodes[0].name == 'North Bay - S02E01 - Return' and episodes[0].show == show.key
    assert server.count('get_series_info') == 1
    assert opened.resolve_media(episodes[1]).url == server.address('series', '9004.mkv')
    # A gap in the numbers: the next is not certain. Without one it is.
    assert opened.media_next(episodes[0]) is None
    first = opened.media_episodes(revision, show.key, 1)[0][1]
    assert opened.media_next(first).title == 'Low Tide'
    # Found by an episode's own title, the show points to it.
    found = opened.media_page(SERIES, revision, text='drift')
    assert [(item.name, item.hit) for _, item in found] == [('North Bay', episodes[1].key)]
    # Another opening and another look ask nobody.
    account().media_seasons(revision, show.key)
    assert server.count('get_series_info') == 1


def test_ten_thousand_shows_are_listed_without_asking_for_one(server, account):
    server.shows = [_show(number, 1000 + number, f'Show {number}') for number in range(10000)]
    opened = account(True)
    opened.load()
    summary = opened.refresh_media(SERIES)
    assert summary.series.items == 10000 and server.count('get_series_info') == 0
    assert opened.media_page(SERIES, summary.series.revision, after=9900)[0][1].name == 'Show 9900'
    assert [item.name for _, item in opened.media_page(SERIES, summary.series.revision, text='show 9999')] == ['Show 9999']
    assert server.count('get_series_info') == 0


def test_several_who_open_one_show_at_once_ask_once(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    server.hold['get_series_info'] = threading.Event()
    server.started.clear()
    answers, errors = [], []

    def look():
        try:
            answers.append(account().media_seasons(revision, show.key))
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=look) for _ in range(4)]
    for thread in threads:
        thread.start()
    assert server.started.wait(10)
    server.hold['get_series_info'].set()
    for thread in threads:
        thread.join(20)
    assert not errors and answers == [[(1, 2), (2, 2)]] * 4
    assert server.count('get_series_info') == 1 and not xtream_media._asking


def test_reading_the_channels_again_leaves_movies_and_series(server, account):
    opened = account(True)
    opened.load()
    opened.refresh_media(MOVIES)
    summary = opened.refresh_media(SERIES)
    show = opened.media_page(SERIES, summary.series.revision)[0][1]
    opened.media_seasons(summary.series.revision, show.key)
    server.live.pop()
    again = account(True)
    snapshot = again.load()
    assert [channel.name for channel in snapshot.first] == ['News'] and snapshot.media == summary
    assert again.media_seasons(summary.series.revision, show.key) == [(1, 2), (2, 2)]
    assert server.count('get_series_info') == 1


def test_reading_a_section_again_asks_for_a_shows_episodes_anew(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    opened.media_seasons(revision, show.key)
    server.episodes[71]['2'].pop()
    changed = opened.refresh_media(SERIES).series.revision
    assert changed != revision
    with pytest.raises(StaleCatalog):
        opened.media_seasons(revision, show.key)
    assert opened.media_seasons(changed, show.key) == [(1, 2), (2, 1)] and server.count('get_series_info') == 2
    assert opened.media_item(SERIES, show.key).key == show.key


def test_one_section_that_fails_leaves_the_rest_and_can_be_tried_again(server, account):
    opened = account(True)
    opened.load()
    series = opened.refresh_media(SERIES)
    server.status['get_vod_streams'] = 500
    with pytest.raises(PlaylistError):
        opened.refresh_media(MOVIES)
    summary = opened.media_sections()
    assert (summary.movies.state, summary.series) == (NEVER, series.series)
    assert [channel.name for channel in account().load().first] == ['News', 'Movie Channel']
    del server.status['get_vod_streams']
    assert opened.refresh_media(MOVIES).movies.items == 2
    # A list cut short on its way is refused and the saved one kept.
    before = opened.media_sections()
    server.cut['get_vod_streams'] = 40
    with pytest.raises(PlaylistError):
        opened.refresh_media(MOVIES)
    assert opened.media_sections() == before
    assert not list(account.folder.glob('*.part'))


def test_a_refused_or_ended_account_fails_as_a_whole(server, account):
    opened = account(True)
    opened.load()
    before = opened.refresh_media(MOVIES)
    server.account['status'] = 'Expired'
    with pytest.raises(AccountError):
        opened.refresh_media(SERIES)
    server.account['status'] = 'Active'
    account.source.location = server.location.replace('pass%20word', 'wrong')
    with pytest.raises(PlaylistError) as info:
        account().refresh_media(MOVIES)
    assert str(info.value) == XTREAM_AUTH_FAILED
    account.source.location = server.location
    assert account().media_sections() == before


def test_an_empty_section_is_empty_and_one_that_empties_is_asked_about(server, account):
    movies, server.movies = server.movies, []
    opened = account(True)
    opened.load()
    assert opened.refresh_media(MOVIES).movies.state == EMPTY
    server.movies = movies
    revision = opened.refresh_media(MOVIES).movies.revision
    server.movies = []
    with pytest.raises(SectionLost) as lost:
        opened.refresh_media(MOVIES)
    assert str(lost.value) == 'The provider no longer lists its 2 movies. The list saved before was kept.'
    assert lost.value.revision == revision and opened.media_sections().movies.items == 2
    summary = opened.refresh_media(MOVIES, accept=revision)
    assert summary.movies.state == EMPTY
    server.shows = []
    assert opened.refresh_media(SERIES).series.state == EMPTY


def test_an_account_with_movies_and_series_only_is_a_source(server, account):
    server.live = []
    opened = account(True)
    snapshot = opened.load()
    assert snapshot.size == 0 and snapshot.first == []
    assert opened.refresh_media(SERIES).series.items == 2
    # Channels that an account had are not lost unasked either.
    server.live = [{'num': 1, 'name': 'News', 'stream_id': 101, 'category_id': '10'}]
    assert account(True).load().size == 1
    server.live = []
    with pytest.raises(SectionLost) as lost:
        account(True).load()
    assert 'its 1 channel' in str(lost.value) and account().load().size == 1


def test_another_user_of_the_server_has_nothing_of_the_first(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(MOVIES).movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    server.user = 'second'
    account.source.location = server.location
    other = account(True)
    other.load()
    # What is saved was the first user's, and is not shown.
    assert other.media_sections().movies.state == STALE
    with pytest.raises(StaleCatalog):
        other.media_page(MOVIES, revision)
    again = other.refresh_media(MOVIES).movies.revision
    same = other.media_page(MOVIES, again)[0][1]
    assert same.name == film.name and same.key != film.key and same.scope != film.scope


def test_a_show_the_server_no_longer_has_is_empty_and_asked_for_once(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[1][1]
    server.shows.pop()
    assert opened.media_seasons(revision, show.key) == [] and opened.media_episodes(revision, show.key, 1) == []
    assert server.count('get_series_info') == 1
    # A key that is no show of the list is not asked about at all.
    with pytest.raises(StaleCatalog):
        opened.media_seasons(revision, 'ab' * 32)
    assert server.count('get_series_info') == 1


def test_an_entry_without_the_parts_of_its_address_is_left_out_not_guessed(server, account):
    server.movies[0]['container_extension'] = ''
    server.movies.append({'name': 'No number', 'container_extension': 'mkv', 'category_id': '20'})
    server.movies.append('not a movie')
    server.episodes[71]['1'][0]['container_extension'] = None
    server.episodes[71]['2'][1]['id'] = ''
    opened = account(True)
    opened.load()
    summary = opened.refresh_media(MOVIES)
    assert [item.name for _, item in opened.media_page(MOVIES, summary.movies.revision)] == ['The Long Field (2021)']
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    assert opened.media_seasons(revision, show.key) == [(1, 1), (2, 1)]


def test_episodes_sent_as_a_list_of_seasons_are_read(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    with closing(Catalog(account.folder, account.source)) as catalog:
        parent = catalog.db.execute("SELECT id FROM media_item WHERE kind='show' AND name='North Bay'").fetchone()[0]
        reply = {'episodes': list(server.episodes[71].values())}
        xtream_media._save_episodes(catalog, revision, parent, 'North Bay', reply, lambda: False)
    assert opened.media_seasons(revision, show.key) == [(1, 2), (2, 2)] and server.count('get_series_info') == 0
    # An answer that arrives after the section was read again is dropped.
    changed = opened.refresh_media(SERIES).series.revision
    with closing(Catalog(account.folder, account.source)) as catalog:
        with pytest.raises(StaleCatalog):
            xtream_media._save_episodes(catalog, revision, parent, 'North Bay', reply, lambda: False)
    assert changed != revision


def test_what_else_the_provider_said_of_a_show(server, account):
    opened = account(True)
    opened.load()
    revision = opened.refresh_media(SERIES).series.revision
    show = opened.media_page(SERIES, revision)[0][1]
    said = opened.media_details(show)
    assert said == {'plot': 'About North Bay.', 'genre': 'Drama', 'cast': 'A. Player, B. Actor', 'released': '2019-03-01'}
    assert show.year == 2019


def test_a_session_closed_while_a_section_is_fetched_saves_nothing(server, account):
    opened = account(True)
    opened.load()
    server.hold['get_vod_streams'] = threading.Event()
    server.started.clear()
    errors = []

    def fetch():
        try:
            opened.refresh_media(MOVIES)
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=fetch)
    thread.start()
    while 'get_vod_streams' not in asked(server):
        assert server.started.wait(10)
        server.started.clear()
    opened.close()
    server.hold['get_vod_streams'].set()
    thread.join(20)
    assert not thread.is_alive() and len(errors) == 1 and isinstance(errors[0], (SourceClosed, PlaylistError))
    assert account().media_sections().movies.state == NEVER
    assert not list(account.folder.glob('*.part'))


def test_a_playlist_has_nothing_to_ask_for_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    path = tmp_path / 'list.m3u'
    path.write_text('#EXTM3U\n#EXTINF:-1,One\nhttp://tv.example/movie/u/p/1.mkv\n', encoding='utf-8')
    session = DirectSession(tmp_path / 'iptv', PlaylistSource('List', str(path), ''), True,
                            media=MediaContext(MediaState(tmp_path / FILE)))
    before = session.load().media
    assert session.refresh_media(MOVIES) == before and before.movies.items == 1


def test_switched_off_an_account_is_asked_for_nothing_more(tmp_path, server, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    source = PlaylistSource('Account', server.location, '', source_type='xc')
    session = DirectSession(tmp_path / 'iptv', source, True, media=MediaContext(MediaState(tmp_path / FILE)))
    session.load()
    del server.asked[:]
    assert not session.refresh_media(MOVIES).any and asked(server) == []
    assert not direct_info(source).supports(Capability.ON_DEMAND)
