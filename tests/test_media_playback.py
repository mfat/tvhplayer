"""When the position of a movie or an episode is written down, and when it counts as finished."""

import pytest

from tvhplayer.core.media_catalog import MOVIES, SERIES, MediaItem
from tvhplayer.core.media_playback import (
    CLOSED, ENDED, FAILED, LIVE, PREEMPTED, RECORDING, REPLACED, STOPPED, PlaybackTarget, Watching, at_the_end,
    closing_stretch,
)
from tvhplayer.core.media_state import FILE, MediaState
from tvhplayer.core.playlist import EPISODE, MOVIE

FILM = MediaItem('a' * 32, MOVIES, 'rev', MOVIE, '01' * 32, 's', 'Harbour Lights (2019)', year=2019)
PART = MediaItem('a' * 32, SERIES, 'rev', EPISODE, '11' * 32, 's', 'North Bay S02E03', season=2, episode=3, show='0f' * 32)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def world():
    saved, clock = [], Clock()
    return saved, clock, Watching(FILM, lambda *args: saved.append(args[1:]), clock, generation=7)


def test_what_a_pane_plays_is_one_of_four_things():
    film, channel = PlaybackTarget.media('direct:a', FILM), PlaybackTarget.live('direct:a', object())
    part, recording = PlaybackTarget.media('direct:a', PART), PlaybackTarget.recording(object())
    assert [target.kind for target in (channel, recording, film, part)] == [LIVE, RECORDING, MOVIE, EPISODE]
    assert [target.is_media for target in (channel, recording, film, part)] == [False, False, True, True]
    assert [target.finite for target in (channel, recording, film, part)] == [False, True, True, True]
    assert (film.source_key, film.title, recording.source_key) == ('direct:a', 'Harbour Lights (2019)', '')
    show = MediaItem('a' * 32, SERIES, 'rev', 'show', '0f' * 32, '', 'North Bay')
    with pytest.raises(ValueError):
        PlaybackTarget.media('direct:a', show)


@pytest.mark.parametrize('duration, stretch', [
    (7200, 360), (5400, 270), (2700, 135), (1320, 66), (1200, 60), (600, 60), (119, 59.5), (60, 30), (0, 0), (None, 0), (-5, 0)])
def test_the_end_of_a_title_is_its_last_twentieth_and_at_least_a_minute(duration, stretch):
    assert closing_stretch(duration) == stretch


def test_where_the_end_begins():
    assert at_the_end(5130, 5400) and not at_the_end(5129, 5400)
    assert at_the_end(1140, 1200) and not at_the_end(1139, 1200)
    assert not at_the_end(5390, 0) and not at_the_end(None, 5400)


def test_the_position_is_written_at_the_start_then_every_quarter_minute(world):
    saved, clock, watching = world
    watching.began(0, 5400)
    for second in range(1, 41):
        clock.now += 1
        watching.playing(second, 5400)
    # (position, duration, generation, sequence, watched)
    assert saved == [(0.0, 5400.0, 7, 1, False), (15.0, 5400.0, 7, 2, False), (30.0, 5400.0, 7, 3, False)]


def test_a_pause_or_a_confirmed_jump_is_written_at_once(world):
    saved, clock, watching = world
    watching.began(0, 5400)
    clock.now += 3
    watching.moved(1452, 5400)
    clock.now += 14
    watching.playing(1466)
    assert [row[0] for row in saved] == [0.0, 1452.0]
    clock.now += 1
    watching.playing(1467)
    assert [row[0] for row in saved] == [0.0, 1452.0, 1467.0] and [row[3] for row in saved] == [1, 2, 3]
    # A position the player could not give changes nothing.
    watching.moved(None)
    watching.playing(None)
    assert len(saved) == 3


@pytest.mark.parametrize('reason, position, watched, offer', [
    (ENDED, 5400, True, True),
    (ENDED, 5200, True, True),        # an end a little early, within the closing stretch
    (ENDED, 2000, False, False),      # the stream ended halfway
    (STOPPED, 5200, True, False),     # left during the credits: finished, and nothing is asked
    (CLOSED, 5200, True, False),
    (REPLACED, 5200, True, False),
    (PREEMPTED, 5200, True, False),
    (STOPPED, 5100, False, False),
    (FAILED, 5200, False, False),     # it broke, wherever
    (FAILED, 100, False, False),
])
def test_what_counts_as_finished(world, reason, position, watched, offer):
    saved, _clock, watching = world
    watching.began(0, 5400)
    outcome = watching.end(reason, position, 5400)
    assert (outcome.watched, outcome.offer_next, outcome.position) == (watched, offer, position)
    assert saved[-1] == (float(position), 5400.0, 7, 2, watched)


def test_a_title_of_unknown_length_is_never_finished_by_itself(world):
    saved, _clock, watching = world
    watching.began(0)
    watching.playing(900)
    outcome = watching.end(ENDED, 1800)
    assert (outcome.watched, outcome.offer_next) == (False, False) and saved[-1] == (1800.0, 0.0, 7, 2, False)


def test_the_last_known_position_is_kept_when_the_player_is_gone(world):
    saved, clock, watching = world
    watching.began(0, 5400)
    clock.now += 5
    watching.playing(700)
    # The pane was released: nobody can be asked where it was.
    outcome = watching.end(CLOSED)
    assert outcome.position == 700 and saved[-1] == (700.0, 5400.0, 7, 2, False)


def test_nothing_is_written_after_the_end_or_before_a_picture(world):
    saved, _clock, watching = world
    # It never began: what was saved of an earlier start stays.
    assert watching.end(REPLACED).watched is False and saved == []
    watching.began(10, 5400)
    watching.playing(20)
    watching.moved(30)
    assert watching.end(STOPPED) is None and saved == []
    other = Watching(FILM, lambda *args: saved.append(args[1:]), Clock(), generation=8)
    other.began(10, 5400)
    other.end(STOPPED, 40)
    # A report on its way from the player after the stop.
    other.playing(50)
    other.moved(60)
    assert other.end(ENDED, 5400) is None and [row[0] for row in saved] == [10.0, 40.0]
    with pytest.raises(ValueError):
        Watching(FILM, lambda *args: None).end('whatever')


def test_a_later_start_owns_the_position_whichever_writes_last(tmp_path):
    state = MediaState(tmp_path / FILE)
    first = Watching(FILM, state.save, Clock(), generation=10)
    second = Watching(FILM, state.save, Clock(), generation=11)
    first.began(0, 5400)
    second.began(600, 5400)
    # The pane that started it first goes on reporting, and stops last.
    first.moved(2000)
    second.moved(700)
    first.end(STOPPED, 2100)
    saved = state.get(FILM.source_id, MOVIE, FILM.key)
    assert (saved.position, saved.watched) == (700.0, False)
    second.end(ENDED, 5400)
    first_late = Watching(FILM, state.save, Clock(), generation=10)
    first_late.began(3000, 5400)
    saved = state.get(FILM.source_id, MOVIE, FILM.key)
    assert (saved.watched, saved.position) == (True, 0.0)


def test_starts_count_up_by_the_clock(monkeypatch):
    from tvhplayer.core import media_playback

    times = iter([5, 9])
    monkeypatch.setattr(media_playback.time, 'time_ns', lambda: next(times))
    assert Watching(FILM, lambda *args: None).generation < Watching(FILM, lambda *args: None).generation
