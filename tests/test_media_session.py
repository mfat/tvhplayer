"""A source session answers for its movies and series: what is saved, a page at a time, and where a title plays."""

import pytest

from tvhplayer.core import features
from tvhplayer.core.direct_playlist import MediaContext
from tvhplayer.core.direct_session import DirectSession, direct_info
from tvhplayer.core.iptv_catalog import StaleCatalog
from tvhplayer.core.media_catalog import MOVIES, NEVER, READY, SERIES, MediaSummary
from tvhplayer.core.media_state import FILE, MediaState
from tvhplayer.core.models import Channel
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import Capability, CatalogSnapshot, SourceClosed, SourceSession, Stream

HOST = 'http://tv.example'
TEXT = (
    '#EXTM3U\n'
    '#EXTINF:-1 group-title="News",News\n' + HOST + '/user/pass/1\n'
    '#EXTINF:-1 group-title="Films",Harbour Lights (2019)\n#EXTVLCOPT:http-user-agent=Player/1\n' + HOST + '/movie/user/pass/7.mkv\n'
    '#EXTINF:-1 group-title="Drama",North Bay S01 E01\n' + HOST + '/series/user/pass/11.mkv\n'
    '#EXTINF:-1 group-title="Drama",North Bay S01 E02\n' + HOST + '/series/user/pass/12.mkv\n'
    '#EXTINF:-1 group-title="Drama",A talk\n' + HOST + '/series/user/pass/13.mkv\n'
)


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)


@pytest.fixture
def world(tmp_path, switched_on):
    path = tmp_path / 'list.m3u'
    path.write_text(TEXT, encoding='utf-8')
    source = PlaylistSource('Mixed', str(path), '')
    state = MediaState(tmp_path / FILE)

    def session(refresh=False):
        return DirectSession(tmp_path / 'iptv', source, refresh, media=MediaContext(state))

    return path, source, session


def test_only_a_source_that_has_them_says_so(monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    playlist, account, portal = (PlaylistSource('A', 'x', '', source_type=kind) for kind in ('m3u', 'xc', 'stalker'))
    assert not direct_info(playlist).supports(Capability.ON_DEMAND)
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    assert direct_info(playlist).supports(Capability.ON_DEMAND) and direct_info(playlist).supports(Capability.GUIDE)
    assert not direct_info(portal).supports(Capability.ON_DEMAND)
    assert direct_info(account).supports(Capability.ON_DEMAND)


def test_a_session_that_has_none_is_not_asked():
    class Plain(SourceSession):
        def load(self, progress=None):
            return None

        def resolve(self, channel, profile=None):
            return None

    plain = Plain()
    for ask in (plain.media_sections, lambda: plain.media_page(MOVIES, 'r'), lambda: plain.resolve_media(None),
                lambda: plain.media_groups(MOVIES, 'r'), lambda: plain.media_seasons('r', 'k'),
                lambda: plain.media_episodes('r', 'k'), lambda: plain.media_item(MOVIES, 'k'), lambda: plain.media_next(None)):
        with pytest.raises(NotImplementedError):
            ask()
    # A list of channels made without them has none.
    snapshot = CatalogSnapshot('s', 'r', 0, [], lambda: None)
    assert snapshot.media == MediaSummary() and not snapshot.media.any


def test_the_loaded_list_says_what_it_has_beside_channels(world):
    _path, source, session = world
    opened = session(True)
    snapshot = opened.load()
    assert snapshot.size == 1 and [channel.name for channel in snapshot.first] == ['News']
    assert (snapshot.media.movies.state, snapshot.media.movies.items) == (READY, 1)
    assert (snapshot.media.series.items, snapshot.media.series.playable, snapshot.media.series.loose) == (1, 3, 1)
    # Channels are still told from everything else.
    assert snapshot.owns(snapshot.first[0]) and not snapshot.owns(Channel(uuid='x-1', name='X'))
    assert opened.media_sections() == snapshot.media
    # Another opening, without reading the playlist again, has the same from the file.
    assert session().media_sections() == snapshot.media


def test_a_session_lists_pages_seasons_and_episodes(world):
    _path, _source, session = world
    opened = session(True)
    revision = opened.load().media.movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    assert film.name == 'Harbour Lights (2019)' and opened.media_groups(MOVIES, revision)[0][1:] == ('Films', 1)
    show = opened.media_page(SERIES, revision)[0][1]
    assert opened.media_seasons(revision, show.key) == [(1, 2)]
    first, second = (item for _, item in opened.media_episodes(revision, show.key, 1))
    assert [item.name for _, item in opened.media_episodes(revision, '')] == ['A talk']
    assert opened.media_next(first).key == second.key and opened.media_next(second) is None
    assert opened.media_item(MOVIES, film.key).name == film.name and opened.media_item(MOVIES, 'ab' * 32) is None
    assert [item.name for _, item in opened.media_page(SERIES, revision, text='talk')] == ['A talk']


def test_a_title_plays_at_its_address_with_its_headers(world):
    _path, _source, session = world
    opened = session(True)
    revision = opened.load().media.movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    stream = opened.resolve_media(film)
    assert isinstance(stream, Stream)
    assert (stream.url, stream.headers) == (HOST + '/movie/user/pass/7.mkv', {'User-Agent': 'Player/1'})
    # Neither the item nor what it plays at shows a login when printed.
    assert 'pass' not in repr(stream) and 'pass' not in repr(film)
    show = opened.media_page(SERIES, revision)[0][1]
    with pytest.raises(StaleCatalog):
        opened.resolve_media(show)


def test_a_title_chosen_before_a_refresh_plays_at_its_address_of_now(world):
    path, _source, session = world
    opened = session(True)
    revision = opened.load().media.movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    lone = opened.media_episodes(revision, '')[0][1]
    # The password changed and the talk is gone.
    path.write_text(TEXT.replace('/pass/', '/renewed/').replace('#EXTINF:-1 group-title="Drama",A talk\n' + HOST
                                                                 + '/series/user/renewed/13.mkv\n', ''), encoding='utf-8')
    again = session(True)
    assert again.load().media.movies.revision != revision
    assert again.resolve_media(film).url == HOST + '/movie/user/renewed/7.mkv'
    # The session that was open before answers the same.
    assert opened.resolve_media(film).url == HOST + '/movie/user/renewed/7.mkv'
    with pytest.raises(StaleCatalog):
        again.resolve_media(lone)
    with pytest.raises(StaleCatalog):
        again.media_page(MOVIES, revision)


def test_a_title_of_another_source_is_not_played(world, tmp_path):
    path, _source, session = world
    opened = session(True)
    revision = opened.load().media.movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    other = DirectSession(tmp_path / 'iptv', PlaylistSource('Other', str(path), ''), True,
                          media=MediaContext(MediaState(tmp_path / FILE)))
    other.load()
    with pytest.raises(StaleCatalog):
        other.resolve_media(film)


def test_a_closed_session_answers_nothing(world):
    _path, _source, session = world
    opened = session(True)
    revision = opened.load().media.movies.revision
    film = opened.media_page(MOVIES, revision)[0][1]
    opened.close()
    for ask in (opened.media_sections, lambda: opened.media_page(MOVIES, revision), lambda: opened.resolve_media(film),
                lambda: opened.media_seasons(revision, 'ab'), lambda: opened.media_item(MOVIES, film.key)):
        with pytest.raises(SourceClosed):
            ask()


def test_switched_off_a_session_has_no_movies(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    path = tmp_path / 'list.m3u'
    path.write_text(TEXT, encoding='utf-8')
    session = DirectSession(tmp_path / 'iptv', PlaylistSource('Mixed', str(path), ''), True,
                            media=MediaContext(MediaState(tmp_path / FILE)))
    snapshot = session.load()
    assert snapshot.size == 1 and not snapshot.media.any and snapshot.media.movies.state == NEVER
    assert not session.media_sections().any
