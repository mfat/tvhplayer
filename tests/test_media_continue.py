"""What can be gone on with: unfinished movies, and for each show the episode to watch next."""

import pytest

from tests.fake_xtream import FakeXtream
from tvhplayer.core import features
from tvhplayer.core.direct_playlist import MediaContext
from tvhplayer.core.direct_session import DirectSession
from tvhplayer.core.media_catalog import MOVIES, SERIES
from tvhplayer.core.media_continue import continue_watching
from tvhplayer.core.media_state import FILE, MediaState
from tvhplayer.core.playlist_source import PlaylistSource

HOST = 'http://tv.example'


def m3u(*lines):
    return '#EXTM3U\n' + ''.join(f'#EXTINF:-1,{name}\n{HOST}/{path}\n' for name, path in lines)


TEXT = m3u(('News', 'user/pass/1'), ('Harbour Lights (2019)', 'movie/user/pass/7.mkv'), ('The Long Field', 'movie/user/pass/8.mkv'),
           ('North Bay S01 E01', 'series/user/pass/11.mkv'), ('North Bay S01 E02', 'series/user/pass/12.mkv'),
           ('North Bay S01 E03', 'series/user/pass/13.mkv'), ('Second Shift S01 E01', 'series/user/pass/21.mkv'),
           ('Second Shift S01 E03', 'series/user/pass/23.mkv'), ('A talk', 'series/user/pass/31.mkv'))


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    path = tmp_path / 'list.m3u'
    path.write_text(TEXT, encoding='utf-8')
    source = PlaylistSource('Mixed', str(path), '')
    state = MediaState(tmp_path / FILE)
    session = DirectSession(tmp_path / 'iptv', source, True, media=MediaContext(state))
    media = session.load().media
    items = {item.name: item for _, item in session.media_page(MOVIES, media.movies.revision)}
    for _, show in session.media_page(SERIES, media.series.revision):
        for season, _count in session.media_seasons(media.series.revision, show.key):
            items.update({item.name: item for _, item in session.media_episodes(media.series.revision, show.key, season)})
    items.update({item.name: item for _, item in session.media_episodes(media.series.revision, '')})

    def again(text):
        path.write_text(text, encoding='utf-8')
        fresh = DirectSession(tmp_path / 'iptv', source, True, media=MediaContext(state, accept=media.movies.revision))
        fresh.load()
        return fresh

    return session, state, source.state_id, items, again


def listed(found):
    return [(entry.item.name, entry.position, entry.is_next) for entry in found]


def test_unfinished_movies_and_the_episode_to_watch_next(world):
    session, state, source, items, _again = world
    state.save(items['Harbour Lights (2019)'], 1452, 5400, 1, 1, now=10)
    state.save(items['The Long Field'], 0, 5400, 1, 1, watched=True, now=20)
    state.save(items['North Bay S01 E01'], 0, 2700, 1, 1, watched=True, now=30)
    state.save(items['North Bay S01 E02'], 600, 2700, 1, 1, now=40)
    state.save(items['Second Shift S01 E01'], 0, 2700, 1, 1, watched=True, now=50)
    state.save(items['A talk'], 90, 600, 1, 1, now=60)
    found = continue_watching(session, state, source)
    # Newest first. A show is there once. After episode 1 of Second Shift comes 3: not certain, so nothing.
    assert listed(found) == [('A talk', 90.0, False), ('North Bay S01 E02', 600.0, False),
                             ('Harbour Lights (2019)', 1452.0, False)]
    assert continue_watching(session, state, source, limit=1)[0].item.name == 'A talk'
    assert continue_watching(session, state, 'f' * 32) == []


def test_a_finished_episode_points_to_the_one_that_follows(world):
    session, state, source, items, _again = world
    state.save(items['North Bay S01 E01'], 0, 2700, 1, 1, watched=True, now=30)
    assert listed(continue_watching(session, state, source)) == [('North Bay S01 E02', 0.0, True)]
    # Begun before, it goes on where it was.
    state.save(items['North Bay S01 E02'], 300, 2700, 1, 1, now=20)
    assert listed(continue_watching(session, state, source)) == [('North Bay S01 E02', 300.0, True)]
    # Seen as well, and later: the third. After the last there is nothing.
    state.save(items['North Bay S01 E02'], 0, 2700, 2, 1, watched=True, now=40)
    assert listed(continue_watching(session, state, source)) == [('North Bay S01 E03', 0.0, True)]
    state.save(items['North Bay S01 E03'], 0, 2700, 1, 1, watched=True, now=50)
    assert continue_watching(session, state, source) == []


def test_a_title_left_in_its_first_seconds_is_not_listed(world):
    session, state, source, items, _again = world
    state.save(items['Harbour Lights (2019)'], 4, 5400, 1, 1)
    assert continue_watching(session, state, source) == []


def test_what_left_the_list_is_left_out_and_comes_back_with_it(world):
    session, state, source, items, again = world
    state.save(items['Harbour Lights (2019)'], 1452, 5400, 1, 1, now=10)
    state.save(items['The Long Field'], 700, 5400, 1, 1, now=20)
    gone = again(TEXT.replace(f'#EXTINF:-1,Harbour Lights (2019)\n{HOST}/movie/user/pass/7.mkv\n', ''))
    assert listed(continue_watching(gone, state, source)) == [('The Long Field', 700.0, False)]
    back = again(TEXT)
    assert listed(continue_watching(back, state, source)) == [('The Long Field', 700.0, False),
                                                              ('Harbour Lights (2019)', 1452.0, False)]


def test_a_number_given_to_another_title_does_not_inherit_the_place(world):
    session, state, source, items, again = world
    state.save(items['Harbour Lights (2019)'], 1452, 5400, 1, 1)
    other = again(TEXT.replace('Harbour Lights (2019)', 'Something Else Entirely (1999)'))
    assert continue_watching(other, state, source) == []
    # Renamed a little, it is the same movie.
    same = again(TEXT.replace('Harbour Lights (2019)', 'Harbour Lights HD (2019)'))
    assert listed(continue_watching(same, state, source)) == [('Harbour Lights HD (2019)', 1452.0, False)]


def test_an_accounts_show_is_listed_without_asking_for_its_episodes(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    with FakeXtream() as server:
        source = PlaylistSource('Account', server.location, '', source_type='xc')
        state = MediaState(tmp_path / FILE)
        session = DirectSession(tmp_path / 'iptv', source, True, media=MediaContext(state))
        session.load()
        revision = session.refresh_media(SERIES).series.revision
        show = session.media_page(SERIES, revision)[0][1]
        episode = session.media_episodes(revision, show.key, 1)[0][1]
        state.save(episode, 900, 2700, 1, 1)
        assert listed(continue_watching(session, state, source.state_id)) == [('North Bay - S01E01 - Arrival', 900.0, False)]
        # The series are read again: the show's episodes are not listed until it is opened.
        session.refresh_media(SERIES)
        asked = server.count('get_series_info')
        found = continue_watching(session, state, source.state_id)
        assert [(entry.item.name, entry.item.kind, entry.unopened, entry.episode, entry.position) for entry in found] == [
            ('North Bay', 'show', True, episode.key, 900.0)]
        assert server.count('get_series_info') == asked
