"""The movies and series of a playlist as saved: what is listed, in which order, under which key, and
what a refresh may replace."""

import sqlite3
import threading
from contextlib import closing

import pytest

from tvhplayer.core import catalog_import, features
from tvhplayer.core.direct_playlist import DirectPlaylist, MediaContext
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import TURNED_OFF, Catalog, SectionLost, StaleCatalog
from tvhplayer.core.media_catalog import (
    EMPTY, MOVIES, NEVER, OFF, READY, SERIES, STALE, UNSUPPORTED, MediaImport, locator_key,
)
from tvhplayer.core.media_state import FILE, LIVE, MediaState
from tvhplayer.core.playlist import EPISODE, MOVIE, STOPPED, parse_playlist
from tvhplayer.core.playlist_source import PlaylistSource

HOST = 'http://tv.example'
MIXED = (
    '#EXTM3U\n'
    '#EXTINF:-1 group-title="News",News\n' + HOST + '/user/pass/1371\n'
    '#EXTINF:-1 tvg-logo="http://pictures.example/f.jpg" group-title="Films",Harbour Lights (2019)\n'
    + HOST + '/movie/user/pass/835957.mkv\n'
    '#EXTINF:-1 group-title="Drama",North Bay S02 E03\n' + HOST + '/series/user/pass/832464.mp4\n'
    '#EXTINF:-1,Movie Channel\nhttp://example.com/movie/live.m3u8\n'
)
ONLY_LIVE = '#EXTM3U\n#EXTINF:-1 group-title="News",News\n' + HOST + '/user/pass/1371\n'


def m3u(*lines):
    """``(name, address)`` or ``(name, address, group)`` each."""
    text = '#EXTM3U\n'
    for name, address, *group in lines:
        text += f'#EXTINF:-1 group-title="{group[0] if group else ""}",{name}\n{address}\n'
    return text


def movie(number, name, group='Films', ending='mkv'):
    return name, f'{HOST}/movie/user/pass/{number}.{ending}', group


def episode(number, name, group='Drama'):
    return name, f'{HOST}/series/user/pass/{number}.mkv', group


@pytest.fixture
def source():
    return PlaylistSource('Mixed', 'test.m3u', '')


def save(db, text, **options):
    return db.replace(parse_playlist(text, media=True).entries, media=MediaImport(**options))


def names(pairs):
    return [item.name for _cursor, item in pairs]


def test_a_mixed_playlist_keeps_its_channels_and_gains_a_movie_and_an_episode(tmp_path, source):
    with closing(Catalog(tmp_path / 'old', source)) as db:
        db.replace(parse_playlist(MIXED).entries)
        before = [(channel.uuid, channel.name) for _, channel in db.page(db.info()[0])]
    with closing(Catalog(tmp_path / 'new', source)) as db:
        revision = save(db, MIXED)
        assert [(channel.uuid, channel.name) for _, channel in db.page(revision)] == before
        assert db.info()[1] == 2
        summary = db.media.summary()
        assert (summary.movies.state, summary.movies.items, summary.movies.playable) == (READY, 1, 1)
        assert (summary.series.state, summary.series.items, summary.series.playable, summary.series.loose) == (READY, 1, 1, 0)
        assert summary.movies.revision == summary.series.revision == revision and summary.playable == 2
        film = db.media.page(MOVIES, revision)[0][1]
        assert (film.name, film.year, film.kind, film.art) == ('Harbour Lights (2019)', 2019, MOVIE, 'http://pictures.example/f.jpg')
        assert db.media.stream(MOVIES, revision, film.key) == (HOST + '/movie/user/pass/835957.mkv', {})
        show = db.media.page(SERIES, revision)[0][1]
        assert (show.name, show.kind, show.plays) == ('North Bay', 'show', False)
        assert db.media.seasons(SERIES, revision, show.key) == [(2, 1)]
        part = db.media.episodes(SERIES, revision, show.key, 2)[0][1]
        assert (part.name, part.season, part.episode, part.show, part.plays) == ('North Bay S02 E03', 2, 3, show.key, True)
        assert HOST not in repr(db.media.groups(MOVIES, revision)) and db.media.groups(SERIES, revision)[0][1:] == ('Drama', 1)


def test_a_playlist_of_only_movies_and_episodes_is_a_source(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, m3u(movie(1, 'One'), episode(2, 'Show S01E01')))
        assert db.info()[:2] == (revision, 0) and db.page(revision) == [] and db.groups(revision) == []
        assert db.media.summary().playable == 2
        # It may go on being read, with no channels to lose.
        again = save(db, m3u(movie(1, 'One'), movie(3, 'Three'), episode(2, 'Show S01E01')))
        assert names(db.media.page(MOVIES, again)) == ['One', 'Three']
        assert db.media.summary().series.state == READY


def test_reading_for_channels_only_leaves_no_movies_behind(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        save(db, MIXED)
        db.replace(parse_playlist(MIXED).entries)
        summary = db.media.summary()
        assert (summary.movies.state, summary.series.state, summary.any) == (NEVER, NEVER, False)
        assert not db.db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'media%'").fetchall()
        assert db.media.summary(()).movies.state == OFF and db.media.summary(supported=False).series.state == UNSUPPORTED


def test_seasons_and_episodes_are_in_the_order_of_their_numbers(tmp_path, source):
    text = m3u(
        episode(1, 'North Bay S01 E10'), episode(2, 'North Bay S01 E02'), episode(3, 'North Bay S10E01'),
        episode(4, 'North Bay S02E01'), episode(5, 'North Bay S00E01 - Making of'), episode(6, 'north  bay s01e02 - Again'),
        episode(7, 'North Bay (US) S01E01'), episode(8, 'Pilot of nothing'), episode(9, 'Drama'),
        episode(10, 'North Bay 2x03 - Drift', 'Crime'))
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        shows = db.media.page(SERIES, revision)
        assert names(shows) == ['North Bay', 'North Bay (US)']
        key = shows[0][1].key
        assert db.media.seasons(SERIES, revision, key) == [(1, 3), (2, 2), (10, 1), (0, 1)]
        first = db.media.episodes(SERIES, revision, key, 1)
        # Two versions with one number are both there, in the order of the playlist.
        assert [(item.episode, item.name) for _, item in first] == [
            (2, 'North Bay S01 E02'), (2, 'north  bay s01e02 - Again'), (10, 'North Bay S01 E10')]
        assert first[1][1].title == 'Again' and len({item.key for _, item in first}) == 3
        assert names(db.media.episodes(SERIES, revision, key, 2)) == ['North Bay S02E01', 'North Bay 2x03 - Drift']
        assert names(db.media.episodes(SERIES, revision, key, 0)) == ['North Bay S00E01 - Making of']
        # A name that gives no show stays an episode by itself, and no show is made of a group.
        assert names(db.media.episodes(SERIES, revision, '')) == ['Pilot of nothing', 'Drama']
        summary = db.media.summary().series
        assert (summary.items, summary.playable, summary.loose) == (2, 10, 2)
        # A show is in each group one of its episodes names, once.
        groups = {name: size for _, name, size in db.media.groups(SERIES, revision)}
        assert groups == {'Drama': 4, 'Crime': 1}
        assert db.media.episodes(SERIES, revision, 'ff' * 32) == [] and db.media.episodes(SERIES, revision, 'x') == []


def test_only_loose_episodes_are_counted_as_episodes_not_shows(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, m3u(episode(1, 'A talk'), episode(2, 'Another')))
        summary = db.media.summary().series
        assert (summary.state, summary.items, summary.playable, summary.loose) == (READY, 0, 2, 2)
        assert db.media.page(SERIES, revision) == []
        assert names(db.media.page(SERIES, revision, text='anoth')) == ['Another']


def test_any_page_of_a_long_list_and_a_search_of_it(tmp_path, source):
    text = m3u(*(movie(number, f'Film {number} — ورزش', str(number % 2)) for number in range(1, 2502)))
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        assert len(db.media.page(MOVIES, revision)) == 100
        cursor, item = db.media.page(MOVIES, revision, after=2400)[0]
        assert (cursor, item.name) == (2401, 'Film 2401 — ورزش')
        assert db.media.page(MOVIES, revision, after=2501) == []
        odd = next(key for key, name, _size in db.media.groups(MOVIES, revision) if name == '1')
        assert db.media.groups(MOVIES, revision) == [(1, '1', 1251), (2, '0', 1250)]
        assert db.media.page(MOVIES, revision, after=1250, group=odd)[0][1].name == 'Film 2501 — ورزش'
        assert names(db.media.page(MOVIES, revision, group=odd, text='film 25'))[:2] == ['Film 25 — ورزش', 'Film 251 — ورزش']
        assert names(db.media.page(MOVIES, revision, text='FILM 2500')) == ['Film 2500 — ورزش']
        assert db.media.page(MOVIES, revision, text='ورزش', after=100)[0][0] == 101
        assert db.media.page(MOVIES, revision, text='" OR *') == []
        assert names(db.media.page(MOVIES, revision, text='25'))[:2] == ['Film 25 — ورزش', 'Film 125 — ورزش']
        db.db.execute('UPDATE media_section SET indexed=0')
        assert names(db.media.page(MOVIES, revision, text='film 2500')) == ['Film 2500 — ورزش']
        with pytest.raises(StaleCatalog):
            db.media.page(MOVIES, 'another revision')


def test_a_build_of_sqlite_without_the_search_index_still_searches(tmp_path, source, monkeypatch):
    from tvhplayer.core import media_catalog

    monkeypatch.setattr(media_catalog, '_search_table', lambda db, section: False)
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, m3u(movie(1, 'Harbour Lights'), episode(2, 'North Bay S01E01 - Arrival')))
        assert names(db.media.page(MOVIES, revision, text='harbour')) == ['Harbour Lights']
        assert names(db.media.page(SERIES, revision, text='arrival')) == ['North Bay']


def test_a_search_of_series_gives_one_row_for_a_show(tmp_path, source):
    text = m3u(
        episode(1, 'North Bay S01E01 - Arrival'), episode(2, 'North Bay S01E02 - Low Tide'),
        episode(3, 'Second Shift S01E01 - North Road', 'Crime'), episode(4, 'Second Shift S01E02 - North Gate', 'Crime'),
        episode(5, 'A talk about the north'), episode(6, 'South'))
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        found = db.media.page(SERIES, revision, text='north')
        assert [(item.kind, item.name) for _, item in found] == [
            ('show', 'North Bay'), ('show', 'Second Shift'), (EPISODE, 'A talk about the north')]
        # A show found by its own name points to no episode. One found by an episode points to the first.
        assert found[0][1].hit == ''
        road = db.media.episodes(SERIES, revision, found[1][1].key, 1)[0][1]
        assert found[1][1].hit == road.key and road.title == 'North Road'
        assert db.media.page(SERIES, revision, text='north', after=found[1][0])[0][1].name == 'A talk about the north'
        assert db.media.page(SERIES, revision, text='north', after=found[2][0]) == []
        crime = next(key for key, name, _ in db.media.groups(SERIES, revision) if name == 'Crime')
        assert names(db.media.page(SERIES, revision, text='north', group=crime)) == ['Second Shift']
        assert names(db.media.page(SERIES, revision, text='ti')) == ['North Bay']
        assert names(db.media.page(SERIES, revision, text='nothing like it')) == []
        assert names(db.media.page(SERIES, revision, group=crime)) == ['Second Shift']


def test_what_tells_a_title_apart_is_the_accounts_number_not_its_name_or_password(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, m3u(movie(7, 'One'), episode(7, 'Show S01E01'), ('News', HOST + '/user/pass/7')))
        film = db.media.page(MOVIES, revision)[0][1]
        show = db.media.page(SERIES, revision)[0][1]
        part = db.media.episodes(SERIES, revision, show.key, 1)[0][1]
        channel = db.page(revision)[0][1]
        # One number in three lists is three things.
        assert len({film.key, part.key, show.key, channel.uuid.split('-')[1]}) == 4
        assert film.scope == part.scope != '' and 'pass' not in film.scope
        renamed = save(db, m3u(('Renamed', HOST + '/movie/user/new%20password/7.mp4', 'Other'),
                               ('Elsewhere', 'http://other.example/movie/user/pass/7.mkv'),
                               ('Other user', HOST + '/movie/second/pass/7.mkv')), accept=revision)
        again, elsewhere, other = (item for _, item in db.media.page(MOVIES, renamed))
        assert again.key == film.key and again.name == 'Renamed'
        assert len({again.key, elsewhere.key, other.key}) == 3 and len({again.scope, elsewhere.scope, other.scope}) == 3
        assert db.media.item(MOVIES, renamed, film.key).name == 'Renamed'
        assert db.media.item(MOVIES, renamed, part.key) is None and db.media.item(MOVIES, renamed, 'zz') is None
        assert db.media.stream(MOVIES, renamed, film.key)[0].endswith('/new%20password/7.mp4')
        with pytest.raises(StaleCatalog):
            db.media.stream(MOVIES, renamed, part.key)
        with pytest.raises(StaleCatalog):
            db.media.stream(MOVIES, revision, film.key)


def test_two_entries_with_one_address_are_two_titles(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, m3u(movie(7, 'One'), movie(7, 'Copy'), movie(8, 'Other')))
        one, copy, other = (item for _, item in db.media.page(MOVIES, revision))
        assert len({one.key, copy.key, other.key}) == 3 and len(other.key) == 64
        assert db.media.item(MOVIES, revision, copy.key).name == 'Copy'


def test_headers_of_the_playlist_stay_with_the_title(tmp_path, source):
    text = ('#EXTM3U\n#EXTINF:-1,One\n#EXTVLCOPT:http-user-agent=Player/1\n' + HOST + '/movie/u/p/1.mkv\n')
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        key = db.media.page(MOVIES, revision)[0][1].key
        assert db.media.stream(MOVIES, revision, key) == (HOST + '/movie/u/p/1.mkv', {'User-Agent': 'Player/1'})


def test_the_next_episode_is_named_only_when_it_is_certain(tmp_path, source):
    text = m3u(
        episode(1, 'A S01E01'), episode(2, 'A S01E02'), episode(3, 'A S01E04'), episode(4, 'A S02E01'),
        episode(5, 'B S01E01'), episode(6, 'B S01E02'), episode(7, 'B S01E02'), episode(8, 'B S01E03'),
        episode(9, 'C S01E01'), episode(10, 'C S02E02'), episode(11, 'Loose one'), episode(12, 'C S00E01'), episode(13, 'C S00E02'))
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        shows = {item.name: item.key for _, item in db.media.page(SERIES, revision)}

        def following(show, season, position):
            item = db.media.episodes(SERIES, revision, shows[show], season)[position][1]
            found = db.media.after(SERIES, revision, item.key)
            return found and (found.season, found.episode)

        assert following('A', 1, 0) == (1, 2)
        assert following('A', 1, 1) is None      # 3 is missing
        assert following('A', 1, 2) == (2, 1)    # the last of a season, and the next begins with 1
        assert following('A', 2, 0) is None      # the last of all
        assert following('B', 1, 0) is None      # two versions of the next
        assert following('B', 1, 1) is None      # one of two versions
        assert following('C', 1, 0) is None      # the next season does not begin with 1
        assert following('C', 0, 0) == (0, 2) and following('C', 0, 1) is None
        loose = db.media.episodes(SERIES, revision, '')[0][1]
        assert db.media.after(SERIES, revision, loose.key) is None and db.media.after(SERIES, revision, 'zz') is None


def test_a_refresh_that_empties_a_part_keeps_the_list_until_it_is_accepted(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, MIXED)
        with pytest.raises(SectionLost) as lost:
            save(db, ONLY_LIVE)
        assert (lost.value.before, lost.value.after, lost.value.revision) == ((2, 1, 1), (1, 0, 0), revision)
        assert str(lost.value) == 'The playlist no longer lists its 1 movie and 1 episode. The list saved before was kept.'
        assert db.info()[0] == revision and db.media.summary().playable == 2
        # Agreeing to an older list than the one saved now agrees to nothing.
        with pytest.raises(SectionLost):
            save(db, ONLY_LIVE, accept='an older revision')
        with pytest.raises(SectionLost) as lost:
            save(db, m3u(movie(1, 'One')))
        assert lost.value.before == (2, 1, 1) and lost.value.after == (0, 1, 0)
        assert 'its 2 channels and 1 episode' in str(lost.value)
        accepted = save(db, ONLY_LIVE, accept=revision)
        assert db.info()[:2] == (accepted, 1) and db.media.summary().movies.state == EMPTY
        # Nothing was there to lose: a part that fills again needs no asking.
        assert db.media.summary().playable == 0 and save(db, MIXED)


def test_an_empty_or_unplayable_list_is_refused_and_the_old_one_kept(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, MIXED)
        for text, message in ((m3u(('Radio', 'rtmp://tv.example/live')), 'cannot play'),
                              ('#EXTM3U\n', 'no channels')):
            with pytest.raises(PlaylistError, match=message):
                save(db, text)
        assert db.info()[0] == revision and db.media.summary().playable == 2
        save(db, m3u(movie(1, 'One'), ('Radio', 'rtmp://tv.example/movie/u/p/2.mkv')), accept=revision)
        assert db.skipped()[0] == 1 and db.media.summary().movies.items == 1


def test_stopping_or_failing_halfway_keeps_the_saved_list(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, MIXED)
        entries = parse_playlist(m3u(*(movie(number, f'Film {number}') for number in range(3000)), ('News', HOST + '/a/b/1'),
                                     episode(1, 'A S01E01')), media=True).entries
        seen = []

        def some():
            for entry in entries:
                seen.append(entry)
                yield entry

        with pytest.raises(PlaylistError, match=STOPPED):
            db.replace(some(), cancelled=lambda: len(seen) > 1500, media=MediaImport())

        def broken():
            yield from entries[:1200]
            raise sqlite3.OperationalError('database or disk is full')

        with pytest.raises(sqlite3.OperationalError):
            db.replace(broken(), media=MediaImport())
        assert db.info()[0] == revision
        assert names(db.media.page(MOVIES, revision)) == ['Harbour Lights (2019)']
        assert db.media.summary().playable == 2


def test_a_reader_keeps_its_list_until_another_is_saved(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as writer, closing(Catalog(tmp_path, source)) as reader:
        revision = save(writer, MIXED)
        assert names(reader.media.page(MOVIES, revision)) == ['Harbour Lights (2019)']
        changed = save(writer, m3u(movie(1, 'New'), ('News', HOST + '/a/b/1'), episode(2, 'A S01E01')))
        with pytest.raises(StaleCatalog):
            reader.media.page(MOVIES, revision)
        assert names(reader.media.page(MOVIES, changed)) == ['New']
        assert reader.media.summary().movies.revision == changed


def test_the_users_corrections_decide_before_the_address(tmp_path, source):
    text = m3u(('Other', 'http://files.example/assets/other.mp4', 'Movies'), ('Talk', 'http://files.example/talk.mp4', 'Movies'),
               ('Both', 'http://files.example/both.mp4', 'Movies'), movie(5, 'Trailer loop', 'Channels'),
               ('Late Show', 'http://files.example/late.mp4', 'Shows'), ('News', HOST + '/a/b/1', 'News'))
    text = text.replace('group-title="Movies",Both', 'group-title="Movies;Shows",Both')
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, text)
        assert names(db.page(revision)) == ['Other', 'Talk', 'Both', 'Late Show', 'News']
        ruled = save(db, text, accept=revision, rules_id='r1',
                     groups={'Movies': MOVIE, 'Shows': EPISODE, 'Channels': LIVE},
                     entries={locator_key('http://files.example/talk.mp4'): LIVE})
        # The entry's own correction wins over its group's. Two groups that disagree leave it as it was.
        assert names(db.page(ruled)) == ['Talk', 'Both', 'Trailer loop', 'News']
        assert names(db.media.page(MOVIES, ruled)) == ['Other']
        assert names(db.media.episodes(SERIES, ruled, '')) == ['Late Show']
        assert db.details()['undecided'] == '1' and db.media.rules() == 'r1'
        other = db.media.page(MOVIES, ruled)[0][1]
        assert other.scope == '' and db.media.stream(MOVIES, ruled, other.key)[0] == 'http://files.example/assets/other.mp4'
        # Without the corrections everything is what its address says again.
        back = save(db, text, accept=ruled)
        assert names(db.page(back)) == ['Other', 'Talk', 'Both', 'Late Show', 'News']
        assert names(db.media.page(MOVIES, back)) == ['Trailer loop'] and db.media.rules() == ''


def test_a_part_that_is_turned_off_is_left_out_and_counted(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, MIXED, sections=(MOVIES,))
        assert db.details()['left_out'] == '1' and db.info()[1] == 2
        summary = db.media.summary((MOVIES,))
        assert (summary.movies.state, summary.series.state) == (READY, OFF)
        # Turned on again, it has not been read yet.
        assert db.media.summary().series.state == NEVER
        save(db, MIXED, sections=(), accept=revision)
        assert db.details()['left_out'] == '2' and db.media.summary(()).any is False
    with closing(Catalog(tmp_path / 'other', source)) as db:
        with pytest.raises(PlaylistError) as info:
            save(db, m3u(movie(1, 'One')), sections=())
        assert str(info.value) == TURNED_OFF and db.info() is None


def test_a_list_saved_by_an_older_program_shows_no_movies_of_before(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        revision = save(db, MIXED)
        # What a program without movies does when it reads the playlist again: its own tables only.
        db.db.execute('UPDATE meta SET revision=?', ('written by an older program',))
        summary = db.media.summary()
        assert (summary.movies.state, summary.series.state, summary.any) == (STALE, STALE, False)
        with pytest.raises(StaleCatalog):
            db.media.page(MOVIES, revision)
        with pytest.raises(StaleCatalog):
            db.media.stream(MOVIES, revision, 'aa')
        db.db.execute('UPDATE media_section SET format=99, live=?', ('written by an older program',))
        assert db.media.summary().movies.state == STALE


def test_forgetting_a_source_leaves_no_address_in_its_file(tmp_path, source):
    with closing(Catalog(tmp_path, source)) as db:
        save(db, MIXED.replace('pass', 'hunter2secret'))
        path = db.path
        db.erase()
        assert db.info() is None and db.media.summary().any is False
    assert all(b'hunter2secret' not in file.read_bytes() for file in path.parent.iterdir())


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)


def _playlist(tmp_path, text, name='list.m3u'):
    path = tmp_path / name
    path.write_text(text, encoding='utf-8')
    return PlaylistSource('Mixed', str(path), '')


def test_nothing_is_read_or_shown_while_movies_and_series_are_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    source = _playlist(tmp_path, MIXED)
    direct = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(MediaState(tmp_path / FILE)))
    assert [channel.name for channel in direct.get_channels()] == ['News', 'Movie Channel']
    assert direct.media.any is False and direct.media.movies.state == NEVER
    with direct.open() as db:
        assert not db.db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'media%'").fetchall()
    assert not (tmp_path / FILE).exists()


@pytest.mark.parametrize('process', [False, True])
def test_a_source_reads_its_movies_and_series_and_asks_before_losing_them(tmp_path, switched_on, monkeypatch, process):
    if process:
        monkeypatch.setattr(catalog_import, 'PROCESS_BYTES', 0)
    state = MediaState(tmp_path / FILE)
    source = _playlist(tmp_path, MIXED)
    direct = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    messages = []
    assert [channel.name for channel in direct.get_channels(messages.append)] == ['News', 'Movie Channel']
    assert (direct.size, direct.media.movies.items, direct.media.series.playable) == (2, 1, 1)
    assert 'pass' not in ''.join(messages)
    # Opened again without reading: the same, from the file.
    again = DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state))
    again.get_channels()
    assert again.revision == direct.revision and again.media == direct.media
    _playlist(tmp_path, ONLY_LIVE)
    with pytest.raises(SectionLost) as lost:
        DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state)).get_channels()
    assert (lost.value.before, lost.value.after, lost.value.revision) == ((2, 1, 1), (1, 0, 0), direct.revision)
    kept = DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state))
    kept.get_channels()
    assert kept.revision == direct.revision and kept.media.playable == 2
    accepted = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state, accept=direct.revision))
    assert [channel.name for channel in accepted.get_channels()] == ['News']
    assert accepted.media.movies.state == EMPTY


def test_a_playlist_of_only_movies_opens_as_a_source(tmp_path, switched_on):
    source = _playlist(tmp_path, m3u(movie(1, 'One'), episode(2, 'A S01E01')))
    direct = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(MediaState(tmp_path / FILE)))
    assert direct.get_channels() == [] and (direct.size, direct.filtered, direct.tags) == (0, False, [])
    assert direct.media.playable == 2 and direct.last_channel is None


def test_staged_corrections_are_in_use_once_a_list_was_saved_with_them(tmp_path, switched_on):
    state = MediaState(tmp_path / FILE)
    text = m3u(('Other', 'http://files.example/other.mp4', 'Movies'), ('News', HOST + '/a/b/1', 'News'))
    source = _playlist(tmp_path, text)
    first = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    first.get_channels()
    staged = state.stage(source.state_id, [], [('Movies', MOVIE)])
    assert state.committed(source.state_id) == state.rules('') and state.pending(source.state_id) == staged
    ruled = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state, staged, accept=first.revision))
    assert [channel.name for channel in ruled.get_channels()] == ['News'] and ruled.media.movies.items == 1
    assert state.committed(source.state_id) == staged and not state.pending(source.state_id)
    # The next reading uses them without being told.
    later = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    later.get_channels()
    assert later.media.movies.items == 1
    # A set whose reading fails is dropped, and the one in use stays.
    failing = state.stage(source.state_id, [], [('News', MOVIE), ('Movies', LIVE)])
    (tmp_path / 'list.m3u').write_text('not a playlist', encoding='utf-8')
    with pytest.raises(PlaylistError):
        DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state, failing)).get_channels()
    assert state.committed(source.state_id) == staged and not state.pending(source.state_id)
    assert state.rules(failing.id) == state.rules('')


def test_an_import_that_is_stopped_from_outside_keeps_the_list(tmp_path, switched_on, monkeypatch):
    monkeypatch.setattr(catalog_import, 'PROCESS_BYTES', 0)
    state = MediaState(tmp_path / FILE)
    source = _playlist(tmp_path, MIXED)
    first = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    first.get_channels()
    _playlist(tmp_path, m3u(*(movie(number, f'Film {number}') for number in range(60000)), ('News', HOST + '/a/b/1'),
                            episode(1, 'A S01E01')))
    again = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    errors = []

    def load():
        try:
            again.get_channels(lambda words: 'processed' in words and again.close())
        except PlaylistError as error:
            errors.append(str(error))

    thread = threading.Thread(target=load)
    thread.start()
    thread.join(60)
    assert not thread.is_alive() and errors == [STOPPED]
    kept = DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state))
    kept.get_channels()
    assert kept.revision == first.revision and kept.media.movies.items == 1


def test_with_both_turned_off_the_rest_is_passed_over_and_counted(tmp_path, switched_on):
    state = MediaState(tmp_path / FILE)
    source = _playlist(tmp_path, MIXED)
    source.movies = source.series = False
    direct = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    assert [channel.name for channel in direct.get_channels()] == ['News', 'Movie Channel']
    assert (direct.media.movies.state, direct.media.series.state, direct.details['left_out']) == (OFF, OFF, '2')
    # Turned on, they are there after the next reading, and what was watched before is found again by its key.
    source.movies = source.series = True
    assert DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state)).media.movies.state == NEVER
    again = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    again.get_channels()
    assert again.media.playable == 2 and 'left_out' not in again.details or again.details['left_out'] == '0'
    only = _playlist(tmp_path, m3u(movie(1, 'One')), 'only.m3u')
    only.movies = only.series = False
    with pytest.raises(PlaylistError) as info:
        DirectPlaylist(tmp_path / 'iptv', only, True, media=MediaContext(state)).get_channels()
    assert str(info.value) == TURNED_OFF


def test_settings_keep_which_parts_are_turned_off():
    source = PlaylistSource('Mixed', 'x.m3u', '')
    assert (source.movies, source.series) == (True, True)
    source.series = False
    again = PlaylistSource.from_dict(source.to_dict())
    assert (again.movies, again.series) == (True, False)
    # Settings saved before there were movies and series.
    # Settings without them, as saved before there were movies and series, and as written while both are on.
    plain = PlaylistSource('Mixed', 'x.m3u', '').to_dict()
    assert 'movies' not in plain and 'series' not in plain and source.to_dict()['series'] is False
    assert (PlaylistSource.from_dict(plain).movies, PlaylistSource.from_dict(plain).series) == (True, True)


def test_a_list_saved_before_movies_were_read_opens_as_it_is_without_its_file(tmp_path, monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    state = MediaState(tmp_path / FILE)
    source = _playlist(tmp_path, MIXED)
    old = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    old.get_channels()
    (tmp_path / 'list.m3u').unlink()
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    now = DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state))
    assert [channel.name for channel in now.get_channels()] == ['News', 'Movie Channel']
    # What was passed over then needs the playlist again: nothing is shown, and it says why.
    assert now.revision == old.revision and (now.media.movies.state, now.media.series.state) == (NEVER, NEVER)


def test_killing_the_reading_process_keeps_the_saved_list(tmp_path, switched_on, monkeypatch):
    import multiprocessing

    monkeypatch.setattr(catalog_import, 'PROCESS_BYTES', 0)
    state = MediaState(tmp_path / FILE)
    source = _playlist(tmp_path, MIXED)
    first = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    first.get_channels()
    _playlist(tmp_path, m3u(*(movie(number, f'Film {number}') for number in range(120000)), ('News', HOST + '/a/b/1'),
                            episode(1, 'A S01E01')))
    again = DirectPlaylist(tmp_path / 'iptv', source, True, media=MediaContext(state))
    killed = []

    def progress(words):
        if 'processed' in words and not killed:
            for child in multiprocessing.active_children():
                if child.name == 'playlist-import':
                    child.kill()
                    killed.append(child)

    with pytest.raises(PlaylistError) as info:
        again.get_channels(progress)
    assert killed and str(info.value) == catalog_import.WORKER_FAILED
    kept = DirectPlaylist(tmp_path / 'iptv', source, False, media=MediaContext(state))
    kept.get_channels()
    assert kept.revision == first.revision and kept.media.movies.items == 1
    assert not list((tmp_path / 'iptv').glob('*.part'))
