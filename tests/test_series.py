"""Which show, season and episode a playlist's episode name stands for."""

import time

import pytest

from tvhplayer.core.series import read_episode, show_key, year_of


@pytest.mark.parametrize('name, show, season, episode, title', [
    ('North Bay S02 E03', 'North Bay', 2, 3, ''),
    ('North Bay S02E03 – Drift', 'North Bay', 2, 3, 'Drift'),
    ('North Bay - S01E02 - Low Tide', 'North Bay', 1, 2, 'Low Tide'),
    ('North Bay 2x03', 'North Bay', 2, 3, ''),
    ('North Bay 2x03 - Drift', 'North Bay', 2, 3, 'Drift'),
    ('north  bay s2e3', 'north bay', 2, 3, ''),
    ('North Bay (US) S01E01', 'North Bay (US)', 1, 1, ''),
    ('Area 51 S01E01', 'Area 51', 1, 1, ''),
    ('The 4400 S1 E2', 'The 4400', 1, 2, ''),
    ('24 S01E01', '24', 1, 1, ''),
    ('North Bay S00E01 - Making of', 'North Bay', 0, 1, 'Making of'),
    ('Größe S01E01: Anfang', 'Größe', 1, 1, 'Anfang'),
])
def test_a_name_with_its_numbers(name, show, season, episode, title):
    read = read_episode(name)
    assert (read.show, read.season, read.episode, read.title) == (show, season, episode, title)
    assert read.key == show_key(show)


@pytest.mark.parametrize('name', [
    'S01E02', 'Show 1080x720', 'Movie 2019', 'Show S01', 'Show S200E01', 'Hawaii 5x0', 'ES01E02 x', 'A talk', '', None,
    'Drama', 'Show 2x3', 'Class of S1E'])
def test_a_name_without_them_gives_no_show(name):
    assert read_episode(name) is None


def test_shows_differ_by_more_than_case_and_spacing():
    assert show_key('North  Bay') == show_key('north bay ') != show_key('North Bay (US)')
    assert show_key('North Bay 2019') != show_key('North Bay')


@pytest.mark.parametrize('name, year', [
    ('Harbour Lights (2019)', 2019), ('X [1999] ', 1999), ('2019', 0), ('A (2019) B', 0), ('Old (1850)', 0), ('', 0), (None, 0)])
def test_the_year_at_the_end_of_a_title(name, year):
    assert year_of(name) == year


@pytest.mark.alone
def test_a_very_long_or_odd_name_is_read_quickly():
    started = time.perf_counter()
    for name in ('a ' * 100000, 'S' * 100000, '1x' * 50000, 'S01E' * 50000, ' - ' * 50000 + 'S01E01'):
        read_episode(name)
        year_of(name)
    assert time.perf_counter() - started < 0.5
