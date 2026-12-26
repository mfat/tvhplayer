"""A movie or an episode in the window: it starts, shows where it is, and its place is kept however it ends."""

import threading

import pytest
from test_direct_window import Window

from tvhplayer.core import features
from tvhplayer.core.direct_session import DirectSession
from tvhplayer.core.media_catalog import MOVIES, SERIES
from tvhplayer.core.player import Elapsed, Position
from tvhplayer.core.playlist import EPISODE, MOVIE
from tvhplayer.media_playing import BUSY, CAST_ON, NOT_SEEKABLE

HOST = 'https://t.invalid'
TEXT = (
    '#EXTM3U\n'
    '#EXTINF:-1 tvg-id="A" group-title="Even",TV A\n' + HOST + '/A\n'
    '#EXTINF:-1 tvg-id="B" group-title="Odd",TV B\n' + HOST + '/B\n'
    '#EXTINF:-1 group-title="Films",Harbour Lights (2019)\n#EXTVLCOPT:http-user-agent=Player/1\n'
    + HOST + '/movie/user/pass/7.mkv\n'
    '#EXTINF:-1 group-title="Films",The Long Field\n' + HOST + '/movie/user/pass/8.mkv\n'
    '#EXTINF:-1 group-title="Drama",North Bay S01 E01\n' + HOST + '/series/user/pass/11.mkv\n'
    '#EXTINF:-1 group-title="Drama",North Bay S01 E02\n' + HOST + '/series/user/pass/12.mkv\n'
)


class Movies(Window):
    def __init__(self, monkeypatch, tmp_path):
        super().__init__(monkeypatch, tmp_path)
        self.file.write_text(TEXT, encoding='utf-8')
        self.add(guide=False)
        self.key = 'direct:' + self.source.state_id
        self.state = self.features.media_state
        self.played = []
        player = self.player
        monkeypatch.setattr(player, 'play', lambda url, headers=None, start=0: (
            self.played.append((url, headers, start)), setattr(player, '_playing', True)), raising=False)
        self.at(None)
        session = self.window.sources.find(self.key).open()
        try:
            media = session.load().media
            self.film, self.other = (item for _, item in session.media_page(MOVIES, media.movies.revision))
            show = session.media_page(SERIES, media.series.revision)[0][1]
            self.first, self.second = (item for _, item in session.media_episodes(media.series.revision, show.key, 1))
        finally:
            session.close()

    def at(self, seconds, length=5400.0, paused=False, seekable=True, player=None):
        """What the player says of where it is from now on."""
        player = player or self.player
        player.elapsed = lambda: None if seconds is None else Elapsed(paused, float(seconds), float(length), seekable)

    def start(self, item, start=0.0, picture=True):
        """Play ``item`` and wait for its address; with ``picture`` the first picture is there too."""
        before = len(self.played)
        assert self.window.play_media(self.key, item, start)
        self.until(lambda: len(self.played) > before, 'the address')
        if picture:
            self.player._events.handlers['playing'](None)
        self.written()

    def written(self):
        self.until(lambda: not self.features.workers.waiting, 'the position to be written')

    def saved(self, item):
        self.written()
        return self.state.get(item.source_id, item.kind, item.key)


@pytest.fixture
def tv(monkeypatch, tmp_path):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    tv = Movies(monkeypatch, tmp_path)
    yield tv
    tv.close()
    assert not tv.server_calls


def test_a_movie_starts_at_its_address_and_is_not_a_channel(tv):
    window = tv.window
    tv.start(tv.film, picture=False)
    assert tv.played == [(HOST + '/movie/user/pass/7.mkv', {'User-Agent': 'Player/1'}, 0)]
    assert (window._media_on, window._playback_channel, window._recording_on) == (tv.film, None, None)
    assert window._playback_server == tv.key and window._awaiting_playback
    # It counts among the streams of its provider.
    assert window.direct_playback(tv.source.state_id) == 1
    tv.at(0)
    tv.player._events.handlers['playing'](None)
    assert window._playback_active and tv.shown[-1] == 'Playing: Harbour Lights (2019)'
    assert window.windowTitle().startswith('Harbour Lights (2019)') or window.detached is None
    saved = tv.saved(tv.film)
    assert (saved.position, saved.duration, saved.watched) == (0.0, 5400.0, False)
    # It is no channel: the one watched last stays what it was.
    assert not window.config['last_channel'].get('key')


def test_an_episode_starts_where_it_was_left(tv):
    tv.start(tv.second, start=1452.0)
    assert tv.played[-1] == (HOST + '/series/user/pass/12.mkv', None, 1452.0)
    assert tv.window._media_on.kind == EPISODE


def test_the_bar_shows_where_the_movie_is_and_no_live_buffer(tv):
    window = tv.window
    tv.start(tv.film)
    tv.at(754)
    window._sync_timeshift()
    assert window.media.position() == Position(False, 754.0, 5400.0)
    assert window._timeshift_state() is None
    assert window.controls_bar.can_pause()
    # While its length is not known there is no line to show, and it still plays.
    tv.at(760, length=0)
    window._sync_timeshift()
    assert window.media.position() is None and window.media.at().seconds == 760.0


def test_a_pause_and_a_jump_are_written_at_once(tv, monkeypatch):
    window, calls = tv.window, []
    monkeypatch.setattr(tv.player, 'set_paused', lambda paused: calls.append(('paused', paused)))
    monkeypatch.setattr(tv.player, 'seek_to', lambda seconds: calls.append(('seek', seconds)))
    tv.start(tv.film)
    tv.at(754)
    window._sync_timeshift()
    window.toggle_pause()
    assert calls == [('paused', True)] and tv.saved(tv.film).position == 754.0
    window.seek_recording(1452)
    assert calls[-1] == ('seek', 1452.0) and tv.saved(tv.film).position == 1452.0
    # Never past the end, which would end it at once.
    window.seek_recording(99999)
    assert calls[-1] == ('seek', 5399.0)
    window.set_recording_speed(1.5)
    assert tv.player.speed == 1.5


def test_a_title_that_cannot_be_moved_in_says_so(tv, monkeypatch):
    window, calls = tv.window, []
    monkeypatch.setattr(tv.player, 'seek_to', lambda seconds: calls.append(seconds))
    tv.start(tv.film)
    tv.at(754, seekable=False)
    window._sync_timeshift()
    window.seek_recording(1452)
    assert calls == [] and tv.shown[-1] == NOT_SEEKABLE


def test_stopping_keeps_the_place_and_in_the_last_minutes_counts_as_watched(tv):
    window = tv.window
    tv.start(tv.film)
    tv.at(2000)
    window._sync_timeshift()
    window.stop_playback()
    saved = tv.saved(tv.film)
    assert (saved.position, saved.watched, saved.resumes) == (2000.0, False, True)
    assert window._media_on is None and not window._playback_active
    tv.start(tv.film, start=2000.0)
    tv.at(5200)
    window._sync_timeshift()
    window.stop_playback()
    saved = tv.saved(tv.film)
    assert (saved.watched, saved.resumes) == (True, False)


def test_a_movie_that_ran_out_is_finished_and_not_started_again(tv):
    window, heard = tv.window, []
    window.media.finished.connect(lambda item, offer: heard.append((item.name, offer)))
    tv.start(tv.first)
    tv.at(2690, length=2700)
    window._sync_timeshift()
    tv.at(None)
    tv.player._playing = False
    tv.player._events.handlers['stopped'](None)
    assert heard == [('North Bay S01 E01', True)] and tv.shown[-1] == 'North Bay S01 E01 has ended'
    assert not window._playback_active and not window._awaiting_playback and window._media_on is None
    assert len(tv.played) == 1 and tv.saved(tv.first).watched


def test_a_stream_that_ended_halfway_keeps_the_place_and_offers_nothing(tv):
    window, heard = tv.window, []
    window.media.finished.connect(lambda item, offer: heard.append((item.name, offer)))
    tv.start(tv.film)
    tv.at(1800)
    window._sync_timeshift()
    tv.at(None)
    tv.player._playing = False
    tv.player._events.handlers['stopped'](None)
    assert heard == [('Harbour Lights (2019)', False)]
    assert tv.shown[-1] == 'Harbour Lights (2019) stopped before its end'
    saved = tv.saved(tv.film)
    assert (saved.position, saved.watched) == (1800.0, False) and len(tv.played) == 1


def test_a_movie_that_breaks_is_not_reconnected(tv):
    window = tv.window
    tv.start(tv.film)
    tv.at(5300)
    window._sync_timeshift()
    tv.player._events.handlers['error'](None)
    # Also in its last minutes a broken stream is not a finished movie.
    saved = tv.saved(tv.film)
    assert (saved.position, saved.watched) == (5300.0, False)
    assert 'Harbour Lights (2019) does not play right now.' in tv.shown
    assert len(tv.played) == 1 and not window._awaiting_playback and window._media_on is None
    assert not window.split.selected.retry.isActive()


def test_a_channel_started_meanwhile_keeps_the_movies_place(tv):
    window = tv.window
    tv.start(tv.film)
    tv.at(900)
    window._sync_timeshift()
    window.play_channel_by_data(tv.channel(0))
    tv.settle()
    assert window._media_on is None and window._playback_channel is not None
    assert tv.saved(tv.film).position == 900.0


def test_an_address_that_arrives_after_something_else_was_chosen_plays_nothing(tv, monkeypatch):
    window = tv.window
    release, asked = threading.Event(), threading.Event()
    real = DirectSession.resolve_media

    def slow(session, item):
        asked.set()
        release.wait(20)
        return real(session, item)

    monkeypatch.setattr(DirectSession, 'resolve_media', slow)
    try:
        assert window.play_media(tv.key, tv.film)
        tv.until(asked.is_set, 'the question')
        window.stop_playback()
    finally:
        release.set()
    tv.until(lambda: not window._server_calls, 'the late answer')
    assert tv.played == [] and not window._awaiting_playback and window._media_on is None
    # And one that fails says why and leaves nothing behind.
    monkeypatch.setattr(DirectSession, 'resolve_media', lambda session, item: (_ for _ in ()).throw(OSError('gone')))
    assert window.play_media(tv.key, tv.film)
    tv.until(lambda: not window._server_calls, 'the failure')
    assert tv.played == [] and not window._awaiting_playback and window._media_on is None
    assert tv.saved(tv.film) is None


def test_next_channel_and_record_are_not_for_a_movie(tv):
    window = tv.window
    assert window.controls_bar.record_btn.isEnabled()
    tv.start(tv.film)
    window._sync_record_controls()
    assert not window.controls_bar.record_btn.isEnabled()
    window.play_adjacent_channel(1)
    assert tv.shown[-1] == BUSY and window._media_on is tv.film and len(tv.played) == 1
    window.stop_playback()
    window._sync_record_controls()
    assert window.controls_bar.record_btn.isEnabled()


def test_a_provider_without_a_stream_left_refuses_before_anything_is_disturbed(tv, monkeypatch):
    window = tv.window
    window.play_channel_by_data(tv.channel(0))
    tv.settle()
    playing = window._playback_channel
    tv.source.max_streams = 1
    monkeypatch.setattr(tv.features.recordings, 'recording_count', lambda source: 1)
    assert not window.play_media(tv.key, tv.film)
    assert window._playback_channel is playing and window._media_on is None
    assert 'recording is using it' in tv.shown[-1].lower()


def test_a_planned_recording_takes_the_only_stream_and_the_place_is_kept(tv):
    from types import SimpleNamespace

    window = tv.window
    tv.start(tv.film)
    tv.at(1200)
    window._sync_timeshift()
    window.stop_for_recording(SimpleNamespace(source=tv.source.state_id, title='News at Nine'), 1)
    assert window._media_on is None and not window._playback_active
    assert tv.saved(tv.film).position == 1200.0
    assert 'News at Nine is being recorded' in tv.shown[-1]


def test_a_chromecast_is_asked_to_be_disconnected_first(tv, monkeypatch):
    window = tv.window
    monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda self: True))
    assert not window.play_media(tv.key, tv.film)
    assert tv.shown[-1] == CAST_ON and tv.played == []


def test_a_source_that_is_gone_plays_nothing(tv):
    assert not tv.window.play_media('direct:' + 'f' * 32, tv.film)
    assert tv.played == [] and tv.window._media_on is None


def test_a_movie_in_a_pane_that_is_not_selected_keeps_its_place(tv, monkeypatch):
    from test_split_player import Player, _add

    window, split = tv.window, tv.window.split
    made = []
    monkeypatch.setattr(window, '_new_player', lambda: made.append(Player()) or made[-1])
    tv.start(tv.film)
    tv.at(600)
    window._sync_timeshift()
    behind = split.selected
    _add(split)
    # The first pane plays on behind the new one, which is selected.
    assert split.selected is not behind and behind.state['_media_on'] == tv.film and window._media_on is None
    tv.at(700, player=behind.player)
    window.media._tick()
    assert behind.state['_media_at'].seconds == 700.0
    tv.at(820, player=behind.player)
    split.close(behind)
    assert tv.saved(tv.film).position == 820.0
    # A movie that ran out in a pane behind is finished there, and the pane says so.
    # The new pane has a player of its own.
    made[0].elapsed = lambda: None
    assert window.play_media(tv.key, tv.other)
    tv.until(lambda: made[0].urls, 'the address')
    assert made[0].urls == [HOST + '/movie/user/pass/8.mkv']
    made[0]._events.handlers['playing'](None)
    front = split.selected
    _add(split)
    tv.at(5380, player=front.player)
    window.media._tick()
    front.player._playing = False
    front.player.elapsed = lambda: None
    split._stopped(front)
    assert front.problem == 'The Long Field has ended' and front.state['_media_on'] is None
    assert tv.saved(tv.other).watched


def test_closing_the_window_keeps_the_place(tv):
    window = tv.window
    tv.start(tv.film)
    tv.at(3100)
    window._sync_timeshift()
    state, item = tv.state, tv.film
    tv.close()
    saved = state.get(item.source_id, MOVIE, item.key)
    assert (saved.position, saved.watched) == (3100.0, False)
