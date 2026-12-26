"""How far movies and episodes were watched, and the user's corrections, as kept between runs."""

import sqlite3
import threading

import pytest

from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.media_catalog import MOVIES, SERIES, MediaItem
from tvhplayer.core.media_state import FILE, LIVE, NEWER, MediaState, Progress, same_title
from tvhplayer.core.playlist import EPISODE, MOVIE

SOURCE, OTHER = 'a' * 32, 'b' * 32


def film(key='01', name='Harbour Lights (2019)', source=SOURCE, year=2019, scope='s'):
    return MediaItem(source, MOVIES, 'rev', MOVIE, key * 32, scope, name, year=year)


def part(key, season, number, show='0f', name=None, source=SOURCE):
    return MediaItem(source, SERIES, 'rev', EPISODE, key * 32, 's', name or f'North Bay S{season:02d}E{number:02d}',
                     season=season, episode=number, show=show * 32 if show else '')


@pytest.fixture
def state(tmp_path):
    return MediaState(tmp_path / FILE)


def test_a_position_is_kept_between_runs(state, tmp_path):
    assert state.get(SOURCE, MOVIE, '01' * 32) is None
    assert state.save(film(), 1452.5, 5400, generation=1, sequence=1, now=100.0)
    saved = MediaState(tmp_path / FILE).get(SOURCE, MOVIE, '01' * 32)
    assert (saved.position, saved.duration, saved.watched, saved.resumes, saved.updated) == (1452.5, 5400, False, True, 100.0)
    assert (saved.name, saved.year, saved.scope, saved.show) == ('Harbour Lights (2019)', 2019, 's', '')
    assert state.get(OTHER, MOVIE, '01' * 32) is None and state.get(SOURCE, EPISODE, '01' * 32) is None


def test_nothing_that_plays_is_kept(state, tmp_path):
    state.save(film(), 10, 100, 1, 1)
    state.stage(SOURCE, [('ab' * 32, MOVIE)], [('Movies', MOVIE)])
    with sqlite3.connect(tmp_path / FILE) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        text = ' '.join(str(row) for table in tables for row in db.execute(f'SELECT * FROM {table}'))
    assert 'http' not in text and '://' not in text


def test_a_late_position_does_not_undo_what_came_after_it(state):
    item = film()
    assert state.save(item, 100, 5400, generation=5, sequence=3)
    # The same start: an older report arrives after a newer one.
    assert not state.save(item, 90, 5400, generation=5, sequence=2)
    assert not state.save(item, 100, 5400, generation=5, sequence=3)
    # The title ended, and a position from before the end is still on its way.
    assert state.save(item, 0, 5400, generation=5, sequence=9, watched=True)
    assert not state.save(item, 5390, 5400, generation=5, sequence=8)
    saved = state.get(SOURCE, MOVIE, item.key)
    assert (saved.watched, saved.position, saved.resumes) == (True, 0.0, False)
    # An earlier start that was replaced reports last.
    assert not state.save(item, 40, 5400, generation=4, sequence=99)
    # Started again later, it can be gone on with again.
    assert state.save(item, 12, 5400, generation=6, sequence=1)
    assert state.get(SOURCE, MOVIE, item.key).resumes


def test_the_users_own_word_on_watched_outlasts_a_position_on_its_way(state):
    item = film()
    state.save(item, 100, 5400, generation=5, sequence=3)
    assert state.set_watched(item, True)
    assert not state.save(item, 120, 5400, generation=5, sequence=4)
    assert state.get(SOURCE, MOVIE, item.key).watched
    assert state.set_watched(item, False)
    saved = state.get(SOURCE, MOVIE, item.key)
    assert (saved.watched, saved.position, saved.resumes) == (False, 0.0, False)
    # One never played can be marked too.
    other = film('02', 'Other')
    assert state.set_watched(other, True) and state.get(SOURCE, MOVIE, other.key).watched


def test_what_goes_on_is_the_latest_of_each_show_and_each_unfinished_movie(state):
    state.save(film('01', 'Old film'), 50, 5400, 1, 1, now=10)
    state.save(film('02', 'Seen film'), 0, 5400, 1, 1, watched=True, now=20)
    state.save(part('11', 1, 1), 300, 2700, 1, 1, now=30)
    state.save(part('12', 1, 2), 900, 2700, 1, 1, now=40)
    state.save(part('21', 1, 1, show='0e', name='Second Shift S01E01'), 0, 2700, 1, 1, watched=True, now=50)
    state.save(part('31', 1, 1, show='', name='A talk'), 60, 600, 1, 1, now=5)
    state.save(part('32', 1, 1, show='', name='Seen talk'), 0, 600, 1, 1, watched=True, now=60)
    state.save(film('03', 'Not begun'), 0, 5400, 1, 1, now=70)
    state.save(film('04', 'Elsewhere', source=OTHER), 50, 5400, 1, 1, now=80)
    found = state.recent(SOURCE)
    # A show is there once, with its latest episode, also a finished one: the next follows it.
    assert [(item.name, item.watched) for item in found] == [
        ('Second Shift S01E01', True), ('North Bay S01E02', False), ('Old film', False), ('A talk', False)]
    assert [item.name for item in state.recent(SOURCE, limit=2)] == ['Second Shift S01E01', 'North Bay S01E02']
    assert [item.name for item in state.recent(OTHER)] == ['Elsewhere']


def test_many_gives_what_a_page_has(state):
    one, two, three = film('01'), film('02', 'Two'), part('11', 1, 1)
    state.save(one, 10, 100, 1, 1)
    state.save(three, 20, 100, 1, 1)
    found = state.many(SOURCE, [one, two, three])
    assert {key: saved.position for key, saved in found.items()} == {one.key: 10.0, three.key: 20.0}
    assert state.many(SOURCE, []) == {}


@pytest.mark.parametrize('item, same', [
    (film(), True),
    (film(name='Harbour Lights'), True),
    (film(name='Harbor Lights (2019) HD'), True),           # a corrected title shares words
    (film(name='Completely Different', year=0), False),     # the number went to another title
    (film(year=2021), False),
    (film(scope='another account'), False),
    (part('01', 1, 1), False),
])
def test_a_movie_is_still_what_was_watched(state, item, same):
    state.save(film(), 10, 100, 1, 1)
    assert same_title(state.get(SOURCE, MOVIE, '01' * 32), item) is same


def test_an_episode_with_other_numbers_is_not_what_was_watched(state):
    state.save(part('11', 2, 3), 10, 100, 1, 1)
    saved = state.get(SOURCE, EPISODE, '11' * 32)
    assert same_title(saved, part('11', 2, 3, name='North Bay - S02E03 - Drift'))
    assert not same_title(saved, part('11', 2, 4))
    assert not same_title(saved, part('11', 3, 3))
    # Where the list gives no numbers, the name decides.
    loose = Progress(SOURCE, EPISODE, '11' * 32, 10, 100, False, 0, 'A talk about boats')
    assert same_title(loose, MediaItem(SOURCE, SERIES, 'r', EPISODE, '11' * 32, '', 'A talk about ships'))
    assert not same_title(loose, MediaItem(SOURCE, SERIES, 'r', EPISODE, '11' * 32, '', 'Cooking'))


def test_the_user_can_say_which_title_a_position_belongs_to_now(state):
    state.save(film('01', 'Signed link'), 700, 5400, 1, 1)
    saved = state.get(SOURCE, MOVIE, '01' * 32)
    assert state.relink(saved, film('09', 'Signed link'))
    assert state.get(SOURCE, MOVIE, '01' * 32) is None
    assert state.get(SOURCE, MOVIE, '09' * 32).position == 700


def test_a_removed_source_keeps_nothing_and_takes_nothing_more(state):
    state.save(film(), 10, 100, 1, 1)
    state.save(film(source=OTHER), 10, 100, 1, 1)
    staged = state.stage(SOURCE, [], [('Movies', MOVIE)])
    state.settle(SOURCE, staged.id, staged.id)
    state.forget(SOURCE)
    assert state.get(SOURCE, MOVIE, '01' * 32) is None and state.recent(SOURCE) == []
    assert not state.committed(SOURCE) and not state.rules(staged.id)
    # A position that was on its way when the source was removed.
    assert not state.save(film(), 20, 100, 9, 9)
    assert not state.set_watched(film(), True)
    assert state.get(SOURCE, MOVIE, '01' * 32) is None
    with pytest.raises(PlaylistError):
        state.stage(SOURCE, [], [('Movies', MOVIE)])
    assert state.get(OTHER, MOVIE, '01' * 32).position == 10


def test_a_source_with_the_id_of_a_removed_one_is_taken_again_later(state, monkeypatch):
    from tvhplayer.core import media_state

    state.forget(SOURCE)
    assert not state.save(film(), 20, 100, 1, 1)
    # Settings put back from a copy bring the id back long after.
    monkeypatch.setattr(media_state, 'GONE_SECONDS', -1)
    assert state.save(film(), 20, 100, 1, 1) and state.get(SOURCE, MOVIE, '01' * 32).position == 20
    assert state.stage(SOURCE, [], [('Movies', MOVIE)])


def test_corrections_are_staged_then_in_use_then_replaced(state):
    assert not state.committed(SOURCE) and not state.pending(SOURCE)
    first = state.stage(SOURCE, [('ab' * 32, LIVE)], [('Movies', MOVIE), ('Shows', EPISODE)])
    assert first.entries == (('ab' * 32, LIVE),) and dict(first.groups) == {'Movies': MOVIE, 'Shows': EPISODE}
    assert state.pending(SOURCE) == first and not state.committed(SOURCE)
    # The program ended before a list was saved with them: the list of before says so.
    state.settle(SOURCE, '', first.id)
    assert not state.pending(SOURCE) and not state.committed(SOURCE) and not state.rules(first.id)
    second = state.stage(SOURCE, [], [('Movies', MOVIE)])
    state.settle(SOURCE, second.id, second.id)
    assert state.committed(SOURCE) == second and not state.pending(SOURCE)
    # Automatic again: an empty set, staged and saved with as any other.
    third = state.stage(SOURCE, [], [])
    assert not third and third.id
    state.settle(SOURCE, third.id, third.id)
    assert state.committed(SOURCE).id == third.id and not state.rules(second.id)
    # A reading that is still going on keeps its staged set while another ends.
    fourth = state.stage(SOURCE, [], [('News', LIVE)])
    state.settle(SOURCE, third.id, '')
    assert state.pending(SOURCE) == fourth and state.committed(SOURCE).id == third.id
    with pytest.raises(ValueError):
        state.stage(SOURCE, [], [('Movies', 'cartoon')])
    assert state.committed(OTHER) == state.rules('')
    state.settle(OTHER, 'whatever')


def test_a_file_of_a_newer_program_is_left_alone(state, tmp_path):
    state.save(film(), 10, 100, 1, 1)
    with sqlite3.connect(tmp_path / FILE) as db:
        db.execute('PRAGMA user_version=99')
    with pytest.raises(PlaylistError) as info:
        state.get(SOURCE, MOVIE, '01' * 32)
    assert str(info.value) == NEWER
    with pytest.raises(PlaylistError):
        state.save(film(), 20, 100, 2, 1)
    with sqlite3.connect(tmp_path / FILE) as db:
        assert db.execute('SELECT position FROM progress').fetchone()[0] == 10


def test_a_broken_file_is_put_aside_and_begun_again(state, tmp_path):
    (tmp_path / FILE).write_bytes(b'this is not a database, not at all' * 200)
    assert state.get(SOURCE, MOVIE, '01' * 32) is None
    assert state.save(film(), 10, 100, 1, 1)
    assert (tmp_path / (FILE + '.broken')).exists()


def test_positions_from_several_threads_are_all_written(state):
    errors = []

    def write(number):
        try:
            for sequence in range(1, 21):
                state.save(film(f'{number:02x}', f'Film {number}'), sequence, 100, 1, sequence)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=write, args=(number,)) for number in range(1, 9)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors
    assert sorted(saved.position for saved in state.recent(SOURCE)) == [20.0] * 8


def test_several_threads_may_open_a_new_file_at_once(tmp_path):
    # One time in twenty this said the file was locked, before making it waited its turn.
    for attempt in range(60):
        state, errors = MediaState(tmp_path / f'{attempt}.sqlite3'), []

        def write(number, state=state, errors=errors):
            try:
                state.save(film(f'{number:02x}', f'Film {number}'), 20, 100, 1, 1)
            except Exception as error:
                errors.append(error)

        threads = [threading.Thread(target=write, args=(number,)) for number in range(1, 9)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert not errors and len(state.recent(SOURCE)) == 8
