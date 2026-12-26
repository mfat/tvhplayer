"""What a correction of a playlist would change, before it is applied."""

from contextlib import closing

import pytest

from tvhplayer.core.iptv_catalog import Catalog, StaleCatalog
from tvhplayer.core.media_catalog import MOVIES, SERIES, MediaImport, locator_key
from tvhplayer.core.media_rules import affected_by_group, entry_rule_key
from tvhplayer.core.playlist import parse_playlist
from tvhplayer.core.playlist_source import PlaylistSource

HOST = 'http://tv.example'
TEXT = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 group-title="{group}",{name}\n{address}\n' for name, address, group in (
    ('One', 'http://files.example/one.mp4', 'Movies'), ('Two', 'http://files.example/two.mp4', 'Movies'),
    ('Three', 'http://files.example/three.mp4', 'Movies;Other'), ('News', HOST + '/a/b/1', 'News'),
    ('Harbour Lights', HOST + '/movie/u/p/7.mkv', 'Movies'), ('North Bay S01E01', HOST + '/series/u/p/11.mkv', 'Movies'),
    ('North Bay S01E02', HOST + '/series/u/p/12.mkv', 'Movies'), ('A talk', HOST + '/series/u/p/13.mkv', 'Movies'),
    *((f'Extra {number}', f'http://files.example/x{number}.mp4', 'Many') for number in range(9))))


@pytest.fixture
def saved(tmp_path):
    with closing(Catalog(tmp_path, PlaylistSource('Mixed', 'test.m3u', ''))) as db:
        yield db, db.replace(parse_playlist(TEXT, media=True).entries, media=MediaImport())


def test_what_a_group_holds_is_counted_and_a_few_are_named(saved):
    db, revision = saved
    found = affected_by_group(db, revision, 'Movies')
    assert (found.channels, found.movies, found.shows, found.episodes) == (3, 1, 1, 1)
    assert found.titles == ('One', 'Two', 'Three', 'Harbour Lights', 'North Bay') and found.any
    many = affected_by_group(db, revision, 'Many')
    assert many.channels == 9 and many.titles == tuple(f'Extra {number}' for number in range(5))
    nothing = affected_by_group(db, revision, 'No such group')
    assert not nothing.any and nothing.titles == ()
    with pytest.raises(StaleCatalog):
        affected_by_group(db, 'another revision', 'Movies')


def test_the_users_own_choices_among_them_are_counted(saved):
    db, revision = saved
    keys = {channel.name: channel.uuid.split('-')[1] for _, channel in db.page(revision)}
    found = affected_by_group(db, revision, 'Movies', favorites=[keys['One'], keys['News'], keys['Three'], 'not hex'],
                              recorded=[keys['Two'], keys['Two'], 'ab' * 32])
    # News is a favorite of another group; a key given twice is one channel.
    assert (found.favorites, found.recordings) == (2, 1)
    assert affected_by_group(db, revision, 'News', favorites=[keys['News']]).favorites == 1


def test_a_list_without_movies_is_counted_too(tmp_path):
    with closing(Catalog(tmp_path, PlaylistSource('Plain', 'plain.m3u', ''))) as db:
        revision = db.replace(parse_playlist(TEXT).entries)
        found = affected_by_group(db, revision, 'Movies')
        assert (found.channels, found.movies, found.shows, found.episodes) == (3, 0, 0, 0)


def test_a_correction_of_one_entry_is_kept_under_its_address(saved):
    db, revision = saved
    channel = next(channel for _, channel in db.page(revision) if channel.name == 'Two')
    assert entry_rule_key(db, revision, channel.uuid.split('-')[1]) == locator_key('http://files.example/two.mp4')
    film = db.media.page(MOVIES, revision)[0][1]
    assert entry_rule_key(db, revision, film.key, MOVIES) == locator_key(HOST + '/movie/u/p/7.mkv')
    loose = db.media.episodes(SERIES, revision, '')[0][1]
    assert entry_rule_key(db, revision, loose.key, SERIES) == locator_key(HOST + '/series/u/p/13.mkv')
    assert entry_rule_key(db, revision, 'ab' * 32) == '' and entry_rule_key(db, revision, 'zz') == ''
    assert entry_rule_key(db, revision, film.key, SERIES) == ''
    # Read again with that correction, the entry is what the user said.
    again = db.replace(parse_playlist(TEXT, media=True).entries, media=MediaImport(
        entries={entry_rule_key(db, revision, film.key, MOVIES): 'live'}, accept=revision))
    assert 'Harbour Lights' in [channel.name for _, channel in db.page(again)]
