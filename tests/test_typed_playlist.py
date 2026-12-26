"""A playlist read with its movies and episodes: what each entry is, and what is kept of it."""

from types import SimpleNamespace

import pytest

from tests.fake_xtream import FakeXtream
from tvhplayer.core import features
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.playlist import (
    EPISODE, LIVE, MOVIE, ONLY_FILMS, ONLY_MEDIA, STOPPED, Playlist, _extinf_length, parse_playlist, read_source,
)

MIXED = (
    '#EXTM3U\n'
    '#EXTINF:-1 group-title="News",News\n'
    'http://xtream.example:80/user/pass/1371\n'
    '#EXTINF:-1 tvg-logo="http://pictures.example/f.jpg" group-title="Films | 2019",Harbour Lights (2019)\n'
    'http://xtream.example:80/movie/user/pass/835957.mkv\n'
    '#EXTINF:-1 group-title="Series | Drama",North Bay S02 E03\n'
    'http://xtream.example:80/series/user/pass/832464.mp4\n'
    '#EXTINF:-1,Movie Channel\n'
    'http://example.com/movie/live.m3u8\n'
)
ONLY_MEDIA_TEXT = (
    '#EXTM3U\n'
    '#EXTINF:-1,A Film\nhttp://xtream.example/movie/u/p/1.mkv\n'
    '#EXTINF:-1,A Show S01E01\nhttp://xtream.example/series/u/p/2.mkv\n'
)


def _kinds(playlist):
    return [(entry.name, entry.kind) for entry in playlist.entries]


def test_a_mixed_playlist_has_its_channels_a_movie_and_an_episode():
    playlist = parse_playlist(MIXED, media=True)
    assert _kinds(playlist) == [('News', LIVE), ('Harbour Lights (2019)', MOVIE),
                                ('North Bay S02 E03', EPISODE), ('Movie Channel', LIVE)]
    assert (playlist.movies, playlist.episodes, playlist.films) == (1, 1, 0)


def test_the_same_playlist_for_a_server_still_leaves_them_out():
    playlist = parse_playlist(MIXED)
    assert _kinds(playlist) == [('News', LIVE), ('Movie Channel', LIVE)]
    assert (playlist.movies, playlist.episodes, playlist.films) == (0, 0, 2)


def test_the_channels_are_the_same_either_way():
    with_media, without = parse_playlist(MIXED, media=True), parse_playlist(MIXED)
    live = [entry for entry in with_media.entries if entry.kind == LIVE]
    assert [(e.name, e.url, e.groups, e.attrs, e.headers) for e in live] == [
        (e.name, e.url, e.groups, e.attrs, e.headers) for e in without.entries]


def test_a_movie_keeps_its_name_group_picture_and_whole_address():
    movie = parse_playlist(
        '#EXTM3U\n'
        '#EXTINF:5400 tvg-id="" tvg-logo="http://pictures.example/f.jpg" group-title="Films;Drama",Été, "the" film\n'
        '#EXTVLCOPT:http-user-agent=Player/1\n'
        '#EXTVLCOPT:http-referrer=https://one.example/\n'
        'http://xtream.example/movie/u/p/7.mkv?token=a%2Fb&x=1|Referer=https%3A%2F%2Ftwo.example%2F\n', media=True).entries[0]
    assert (movie.kind, movie.name, movie.duration) == (MOVIE, 'Été, "the" film', 5400)
    assert movie.groups == ['Films', 'Drama']
    assert movie.attrs['tvg-logo'] == 'http://pictures.example/f.jpg'
    assert movie.url == 'http://xtream.example/movie/u/p/7.mkv?token=a%2Fb&x=1'
    # What is said of the address itself wins over what is said before it.
    assert movie.headers == {'User-Agent': 'Player/1', 'Referer': 'https://two.example/'}


@pytest.mark.parametrize('extinf, address', [
    ('5400 group-title="Movies",Other', 'http://files.example/assets/other.mp4'),
    ('-1 group-title="Series",North Bay S01E02', 'http://tv.example/hls/northbay/index.m3u8'),
    ('-1,Unknown', 'http://tv.example/x/y/z.mkv'),
    ('-1,Movie Channel', 'http://example.com/movie/live.m3u8'),
    ('-1,Under a folder', 'http://tv.example/panel/movie/u/p/1.mkv'),
    ('-1,Too deep', 'http://tv.example/movie/u/p/extra/1.mkv'),
    ('-1,In the query', 'http://tv.example/play?path=/movie/u/p/1.mkv'),
])
def test_only_the_address_of_an_account_makes_a_movie(extinf, address):
    entry = parse_playlist(f'#EXTM3U\n#EXTINF:{extinf}\n{address}\n', media=True).entries[0]
    assert entry.kind == LIVE and entry.url == address


def test_a_length_is_kept_also_of_what_stays_a_channel():
    entry = parse_playlist('#EXTM3U\n#EXTINF:5400 group-title="Movies",Other\nhttp://files.example/other.mp4\n',
                           media=True).entries[0]
    assert (entry.kind, entry.duration) == (LIVE, 5400)


@pytest.mark.parametrize('address, kind', [
    ('http://tv.example/movie/u/p/77', MOVIE),
    ('http://tv.example/movie/u/p/77.m3u8', MOVIE),
    ('https://tv.example:8443/series/u%40x/p%20w/9.mkv', EPISODE),
    ('http://tv.example/series/u/p/9.mp4?sig=abc', EPISODE),
])
def test_a_manifest_or_an_address_without_an_ending_is_one_title(address, kind):
    playlist = parse_playlist(f'#EXTM3U\n#EXTINF:-1,One\n{address}\n', media=True)
    assert [(entry.kind, entry.url) for entry in playlist.entries] == [(kind, address)]


def test_a_playlist_of_only_movies_and_episodes_is_read():
    playlist = parse_playlist(ONLY_MEDIA_TEXT, media=True)
    assert _kinds(playlist) == [('A Film', MOVIE), ('A Show S01E01', EPISODE)]


def test_a_server_is_told_why_such_a_playlist_has_nothing_for_it(monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    with pytest.raises(PlaylistError) as info:
        parse_playlist(ONLY_MEDIA_TEXT)
    assert str(info.value) == ONLY_FILMS and 'movies and series' in ONLY_FILMS
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    with pytest.raises(PlaylistError) as info:
        parse_playlist(ONLY_MEDIA_TEXT)
    assert str(info.value) == ONLY_MEDIA
    assert ONLY_MEDIA.endswith('Add this playlist as a source in TVHplayer to watch movies and series.')


def test_names_groups_and_broken_entries_are_read_as_for_channels():
    playlist = parse_playlist(
        '#EXTM3U\n'
        '#EXTGRP:Kino;Neu\n'
        '#EXTINF:-1,\n'
        'http://tv.example/movie/u/p/leaf.mkv\n'
        '#EXTINF:-1 tvg-name="Größe"\n'
        'http://tv.example/movie/u/p/2.mkv\n'
        '#EXTINF:-1 group-title="Unclosed,Lost\n'
        '#EXTINF:-1 tvh-tags="A|B",Tagged\n'
        'http://tv.example/series/u/p/3.mkv\n'
        'http://tv.example/series/u/p/4.mkv\n', media=True)
    assert [(e.name, e.groups) for e in playlist.entries] == [
        ('leaf.mkv', ['Kino', 'Neu']), ('Größe', ['Kino', 'Neu']), ('Tagged', ['A', 'B']), ('4.mkv', ['Kino', 'Neu'])]
    assert (playlist.movies, playlist.episodes) == (2, 2)


@pytest.mark.parametrize('text, seconds', [
    ('-1 tvg-id="a",Name', 0), ('0,Name', 0), ('5400,Name', 5400), ('5400 tvg-id="a",Name', 5400),
    ('12.7,Name', 12), (' 90 ,Name', 90), ('abc,Name', 0), ('', 0), (None, 0), ('9' * 400 + '.5,Name', 0),
    ('54x,Name', 0),
])
def test_the_length_before_the_name(text, seconds):
    assert _extinf_length(text) == seconds


def _file(tmp_path, text, encoding='utf-8'):
    path = tmp_path / 'list.m3u'
    path.write_bytes(text.encode(encoding))
    return SimpleNamespace(path=str(path))


def _source(headers=None):
    return SimpleNamespace(source_type='m3u', request_headers=headers or {})


def test_a_file_is_read_with_the_headers_of_its_source(tmp_path):
    playlist = Playlist([])
    saved = _file(tmp_path, MIXED.replace('#EXTM3U', '#EXTM3U x-tvg-url="http://guide.example/x.xml"')
                  + '#EXTINF:-1,Own\n#EXTVLCOPT:http-user-agent=Own/2\nhttp://xtream.example/movie/u/p/9.mkv\n')
    entries = list(read_source(_source({'User-Agent': 'Source/1'}), saved, playlist, lambda: False, media=True))
    assert [entry.kind for entry in entries] == [LIVE, MOVIE, EPISODE, LIVE, MOVIE]
    assert entries[1].headers == {'User-Agent': 'Source/1'} and entries[4].headers == {'User-Agent': 'Own/2'}
    assert (playlist.movies, playlist.episodes, playlist.guide_url) == (2, 1, 'http://guide.example/x.xml')
    assert [entry.name for entry in read_source(_source(), saved, Playlist([]), lambda: False)] == ['News', 'Movie Channel']


def test_a_file_that_is_not_unicode_is_still_read(tmp_path):
    saved = _file(tmp_path, '#EXTM3U\n#EXTINF:-1,Été\nhttp://tv.example/movie/u/p/1.mkv\n', 'latin-1')
    assert [entry.name for entry in read_source(_source(), saved, Playlist([]), lambda: False, media=True)] == ['Été']


def test_reading_stops_when_asked(tmp_path):
    saved = _file(tmp_path, MIXED)
    seen = []
    with pytest.raises(PlaylistError) as info:
        for entry in read_source(_source(), saved, Playlist([]), lambda: len(seen) >= 2, media=True):
            seen.append(entry)
    assert str(info.value) == STOPPED and len(seen) == 2


def test_the_playlist_of_an_account_is_told_apart():
    with FakeXtream() as server:
        playlist = parse_playlist(server.playlist(), media=True)
    assert [entry.name for entry in playlist.entries if entry.kind == LIVE] == ['News', 'Movie Channel']
    assert (playlist.movies, playlist.episodes) == (2, 5)
    assert [entry.url for entry in playlist.entries if entry.kind == MOVIE] == [
        server.address('movie', '501.mp4'), server.address('movie', '502.mkv')]
