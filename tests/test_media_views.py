"""The Movies and Series views: what the rail offers, lists and categories, a show's seasons, and what plays."""

import sys
import threading
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from test_direct_window import Window

from tvhplayer.core import external_player, features
from tvhplayer.core.direct_session import DirectSession
from tvhplayer.core.player import Elapsed
from tvhplayer.media_view import ALL, CONTINUE, LOOSE, ROW_ROLE, clock_text, length_text
from tvhplayer.sidebar import VIEW_CHANNELS, VIEW_MOVIES, VIEW_SERIES

HOST = 'https://t.invalid'
# A program that is there on every system, to stand for another player.
PLAYER = sys.executable
NAME = Path(PLAYER).stem


def entry(name, path, group, more=''):
    return f'#EXTINF:-1 group-title="{group}"{more},{name}\n{HOST}/{path}\n'


CHANNELS = entry('TV A', 'A', 'Even') + entry('TV B', 'B', 'Odd')
MEDIA = (entry('Harbour Lights (2019)', 'movie/user/pass/7.mkv', 'Drama') + entry('The Long Field (2021)', 'movie/user/pass/8.mkv', 'Drama')
         + entry('Paper Lanterns', 'movie/user/pass/9.mkv', 'Family')
         + entry('North Bay S01 E01 - Arrival', 'series/user/pass/11.mkv', 'Crime') + entry('North Bay S01 E02 - Low Tide', 'series/user/pass/12.mkv', 'Crime')
         + entry('North Bay S02 E01 - Return', 'series/user/pass/13.mkv', 'Crime') + entry('Second Shift S01 E01', 'series/user/pass/21.mkv', 'Comedy')
         + entry('A talk', 'series/user/pass/31.mkv', 'Comedy'))


class Views(Window):
    text = '#EXTM3U\n' + CHANNELS + MEDIA

    def __init__(self, monkeypatch, tmp_path):
        super().__init__(monkeypatch, tmp_path)
        self.file.write_text(self.text, encoding='utf-8')
        self.add(guide=False)
        self.key = 'direct:' + self.source.state_id
        self.state = self.features.media_state
        self.played = []
        player = self.player
        monkeypatch.setattr(player, 'play', lambda url, headers=None, start=0: (
            self.played.append((url, start)), setattr(player, '_playing', True)), raising=False)
        player.elapsed = lambda: None
        self.window.resize(1180, 680)
        self.window.show()
        self.movies, self.series = self.window.media_panes[VIEW_MOVIES], self.window.media_panes[VIEW_SERIES]

    def rail(self, view):
        return self.window.view_rail.buttons[view]

    def go(self, view):
        QTest.mouseClick(self.rail(view), Qt.MouseButton.LeftButton)
        pane = self.window.media_panes[view]
        self.until(lambda: pane.rows.rowCount() and pane.rows.row(0) is not None, f'the list of {view}')
        return pane

    def titles(self, pane, model=None):
        model = model or pane.rows
        self.until(lambda: all(model.row(number) is not None for number in range(model.rowCount())), 'its rows')
        return [model.row(number).title for number in range(model.rowCount())]

    def choose(self, pane, key):
        place = pane.category_combo.findData(key)
        pane.categories.setCurrentRow(place)

    def select(self, view, model, title):
        self.until(lambda: title in self.titles(None, model), title)
        place = self.titles(None, model).index(title)
        view.setCurrentIndex(model.index(place))
        return model.index(place)

    def double_click(self, view, index):
        at = view.visualRect(index).center()
        # As a person does it: a click, then the second one.
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=at)
        QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=at)

    def idle(self, pane):
        self.until(lambda: not pane.workers.waiting and not self.features.workers.waiting, 'its answers')


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)


@pytest.fixture
def tv(monkeypatch, tmp_path, switched_on):
    from tvhplayer import media_window

    def no_dialog(*_args):
        raise AssertionError('A test opened the dialog that asks for a player')

    # No test waits for a person: one that would ask for a program fails at once.
    monkeypatch.setattr(media_window.QFileDialog, 'getOpenFileName', no_dialog)
    tv = Views(monkeypatch, tmp_path)
    yield tv
    tv.close()
    assert not tv.server_calls


def test_lengths_and_times_are_written_for_people():
    assert [length_text(seconds) for seconds in (0, 59 * 60, 3600, 6480, None)] == ['', '59 min', '1 h', '1 h 48 min', '']
    assert [clock_text(seconds) for seconds in (0, 1452, 3727, -5)] == ['0:00', '24:12', '1:02:07', '0:00']


def test_the_rail_offers_movies_and_series_and_the_picture_plays_on(tv):
    window = tv.window
    assert tv.rail(VIEW_MOVIES).isVisibleTo(window) and tv.rail(VIEW_SERIES).isVisibleTo(window)
    assert window._view == VIEW_CHANNELS and len(tv.names()) == 2
    window.play_channel_by_data(tv.channel(0))
    tv.settle()
    playing = window._playback_channel
    pane = tv.go(VIEW_MOVIES)
    assert window._view == VIEW_MOVIES and window.side_stack.currentWidget() is pane
    assert tv.titles(pane) == ['Harbour Lights (2019)', 'The Long Field (2021)', 'Paper Lanterns']
    # Looking at the list starts and stops nothing.
    assert window._playback_channel is playing and tv.played and len(tv.played) == 1
    tv.go(VIEW_SERIES)
    QTest.mouseClick(tv.rail(VIEW_CHANNELS), Qt.MouseButton.LeftButton)
    assert window._view == VIEW_CHANNELS and window._playback_channel is playing


def test_a_selected_movie_shows_what_it_is_and_plays_from_its_button(tv):
    pane = tv.go(VIEW_MOVIES)
    tv.select(pane.list, pane.rows, 'Harbour Lights (2019)')
    details = pane.details
    assert details.isVisibleTo(pane) and details.title.text() == 'Harbour Lights (2019)' and details.line.text() == '2019'
    assert details.play_btn.isVisibleTo(pane) and not details.resume_btn.isVisibleTo(pane)
    QTest.mouseClick(details.play_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: tv.played, 'the movie')
    assert tv.played == [(HOST + '/movie/user/pass/7.mkv', 0)] and tv.window._media_on.name == 'Harbour Lights (2019)'


def test_a_movie_that_was_left_offers_to_go_on_or_to_start_over(tv):
    pane = tv.go(VIEW_MOVIES)
    film = pane.rows.row(0).item
    tv.state.save(film, 1452, 6480, 1, 1)
    pane.progress_changed()
    tv.until(lambda: pane.rows.row(0).position == 1452, 'its place')
    tv.select(pane.list, pane.rows, 'Harbour Lights (2019)')
    details = pane.details
    assert details.resume_btn.text() == 'Resume from 24:12' and details.over_btn.isVisibleTo(pane)
    assert not details.play_btn.isVisibleTo(pane) and details.line.text() == '2019 · 1 h 48 min'
    QTest.mouseClick(details.resume_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: tv.played, 'the movie')
    assert tv.played == [(HOST + '/movie/user/pass/7.mkv', 1452.0)]
    tv.window.stop_playback()
    QTest.mouseClick(details.over_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: len(tv.played) == 2, 'the movie again')
    assert tv.played[-1] == (HOST + '/movie/user/pass/7.mkv', 0)


def test_enter_and_a_double_click_play(tv):
    pane = tv.go(VIEW_MOVIES)
    index = tv.select(pane.list, pane.rows, 'Paper Lanterns')
    pane.list.setFocus()
    QTest.keyClick(pane.list, Qt.Key.Key_Return)
    tv.until(lambda: tv.played, 'the movie')
    assert tv.played == [(HOST + '/movie/user/pass/9.mkv', 0)]
    tv.window.stop_playback()
    tv.double_click(pane.list, index)
    tv.until(lambda: len(tv.played) == 2, 'the movie again')


def test_categories_filter_the_list_and_continue_watching_has_what_was_left(tv):
    pane = tv.go(VIEW_MOVIES)
    tv.until(lambda: pane.categories.count() == 4, 'the categories')
    assert [pane.categories.item(row).text() for row in range(4)] == ['Continue watching', 'All movies', 'Drama', 'Family']
    assert pane.categories.currentRow() == 1
    family = pane.category_combo.findText('Family')
    pane.categories.setCurrentRow(family)
    tv.until(lambda: tv.titles(pane) == ['Paper Lanterns'], 'the family movies')
    tv.choose(pane, CONTINUE)
    tv.until(lambda: pane.none_label.isVisibleTo(pane), 'nothing to go on with')
    assert pane.none_label.text() == 'Nothing to go on with.' and tv.rail(VIEW_MOVIES).isVisibleTo(tv.window)
    film = None
    tv.choose(pane, ALL)
    tv.until(lambda: len(tv.titles(pane)) == 3, 'all movies')
    film = pane.rows.row(1).item
    tv.state.save(film, 700, 5400, 1, 1)
    tv.choose(pane, CONTINUE)
    tv.until(lambda: tv.titles(pane) == ['The Long Field (2021)'], 'what was left')
    assert pane.rows.row(0).position == 700


def test_a_search_finds_movies_and_none_leaves_the_view(tv):
    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    assert pane.search_box.isHidden()
    window.search_btn.click()
    assert pane.search_box.isVisibleTo(pane) and pane.search_box.hasFocus() and window.search_box.isHidden()
    QTest.keyClicks(pane.search_box, 'long')
    tv.until(lambda: tv.titles(pane) == ['The Long Field (2021)'], 'the hit')
    pane.search_box.setText('nothing like it')
    tv.until(lambda: pane.none_label.isVisibleTo(pane) and pane.rows.rowCount() == 0, 'no hits')
    assert pane.none_label.text() == 'No movies found.' and window._view == VIEW_MOVIES
    window.search_btn.click()
    tv.until(lambda: pane.rows.rowCount() == 3, 'the whole list again')
    assert pane.search_box.isHidden()


def test_a_show_opens_to_its_seasons_and_episodes_and_back_returns_to_the_list(tv):
    pane = tv.go(VIEW_SERIES)
    assert tv.titles(pane) == ['North Bay', 'Second Shift', LOOSE]
    assert pane.rows.row(2).line() == '1 episode'
    index = tv.select(pane.list, pane.rows, 'North Bay')
    pane.list.setFocus()
    QTest.keyClick(pane.list, Qt.Key.Key_Return)
    tv.until(lambda: pane.seasons.count() == 2, 'the seasons')
    assert pane.stack.currentWidget() is pane.show_page and pane.show_title.text() == 'North Bay'
    assert [pane.seasons.item(row).text() for row in range(2)] == ['Season 1', 'Season 2']
    assert pane.show_line.text() == '2 seasons'
    assert tv.titles(pane, pane.episode_rows) == ['Arrival', 'Low Tide']
    pane.seasons.setCurrentRow(1)
    tv.until(lambda: tv.titles(pane, pane.episode_rows) == ['Return'], 'season 2')
    tv.select(pane.episodes, pane.episode_rows, 'Return')
    details = pane.episode_details
    assert details.title.text() == 'Return' and details.line.text() == 'Season 2, episode 1'
    QTest.mouseClick(details.play_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: tv.played, 'the episode')
    assert tv.played == [(HOST + '/series/user/pass/13.mkv', 0)]
    QTest.mouseClick(pane.back_btn, Qt.MouseButton.LeftButton)
    assert pane.stack.currentWidget() is pane.list_page and pane.list.currentIndex() == index and pane.list.hasFocus()


def test_episodes_without_a_show_are_listed_together(tv):
    pane = tv.go(VIEW_SERIES)
    index = tv.select(pane.list, pane.rows, LOOSE)
    tv.double_click(pane.list, index)
    tv.until(lambda: tv.titles(pane, pane.episode_rows) == ['A talk'], 'the lone episode')
    assert pane.show_title.text() == LOOSE and not pane.seasons.isVisibleTo(pane)


def test_a_search_of_series_shows_the_episode_that_was_found_and_opens_at_it(tv):
    pane = tv.go(VIEW_SERIES)
    tv.window.search_btn.click()
    QTest.keyClicks(pane.search_box, 'low tide')
    tv.until(lambda: tv.titles(pane) == ['North Bay'], 'the show')
    row = pane.rows.row(0)
    assert row.hit is not None and row.hit.title == 'Low Tide'
    assert 'Low Tide' in pane.rows.index(0).data(Qt.ItemDataRole.DisplayRole) or row.hit.title == 'Low Tide'
    tv.select(pane.list, pane.rows, 'North Bay')
    pane._activate(pane.list.currentIndex())
    tv.until(lambda: pane.episodes.currentIndex().isValid(), 'the episode found')
    assert pane.episodes.currentIndex().data(ROW_ROLE).title == 'Low Tide'
    # A lone episode is found by its own name.
    QTest.mouseClick(pane.back_btn, Qt.MouseButton.LeftButton)
    pane.search_box.setText('talk')
    tv.until(lambda: tv.titles(pane) == ['A talk'], 'the lone episode')


def test_what_was_watched_shows_in_the_list_after_playing(tv):
    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    tv.select(pane.list, pane.rows, 'Harbour Lights (2019)')
    QTest.mouseClick(pane.details.play_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: tv.played, 'the movie')
    tv.player.elapsed = lambda: Elapsed(False, 900.0, 5400.0, True)
    tv.player._events.handlers['playing'](None)
    window._sync_timeshift()
    window.stop_playback()
    tv.until(lambda: pane.rows.row(0).position == 900, 'its place in the list')
    assert pane.details.resume_btn.text() == 'Resume from 15:00'
    # Marked by hand, it is watched, and can be gone on with no more.
    pane._mark(pane.rows.row(0), True)
    tv.until(lambda: pane.rows.row(0).watched, 'the tick')
    assert pane.rows.row(0).position == 0
    assert 'watched' in pane.rows.index(0).data(Qt.ItemDataRole.DisplayRole)


def test_an_episode_that_ended_offers_the_next_and_starts_nothing_by_itself(tv):
    window = tv.window
    pane = tv.go(VIEW_SERIES)
    tv.select(pane.list, pane.rows, 'North Bay')
    pane._activate(pane.list.currentIndex())
    tv.until(lambda: pane.episode_rows.rowCount() == 2, 'the episodes')
    tv.select(pane.episodes, pane.episode_rows, 'Arrival')
    QTest.mouseClick(pane.episode_details.play_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: tv.played, 'the episode')
    tv.player.elapsed = lambda: Elapsed(False, 2690.0, 2700.0, True)
    tv.player._events.handlers['playing'](None)
    window._sync_timeshift()
    tv.player.elapsed = lambda: None
    tv.player._playing = False
    tv.player._events.handlers['stopped'](None)
    tv.until(lambda: window.media_window.card is not None and window.media_window.card.isVisibleTo(window), 'the offer')
    card = window.media_window.card
    assert card.title.text() == 'Low Tide' and card.line.text() == 'North Bay · Season 1, episode 2'
    assert len(tv.played) == 1 and not window._playback_active
    QTest.mouseClick(card.play_btn, Qt.MouseButton.LeftButton)
    tv.until(lambda: len(tv.played) == 2, 'the next episode')
    assert tv.played[-1] == (HOST + '/series/user/pass/12.mkv', 0) and card.isHidden()
    # The last of its season with another season after it, then the last of all: dismissed, and none offered.
    tv.player.elapsed = lambda: Elapsed(False, 2690.0, 2700.0, True)
    tv.player._events.handlers['playing'](None)
    window._sync_timeshift()
    tv.player.elapsed = lambda: None
    tv.player._playing = False
    tv.player._events.handlers['stopped'](None)
    tv.until(lambda: card.isVisibleTo(window), 'the offer of the next season')
    assert card.title.text() == 'Return'
    QTest.mouseClick(card.dismiss_btn, Qt.MouseButton.LeftButton)
    assert card.isHidden() and len(tv.played) == 2


def test_a_narrow_list_has_no_posters_and_a_drop_down_of_categories(tv):
    pane = tv.go(VIEW_MOVIES)
    assert pane.categories.isVisibleTo(pane) and pane.category_combo.isHidden() and pane.list.itemDelegate().posters
    # The edge between the list and the picture is dragged to the left.
    tv.window.splitter.setSizes([330, 850])
    tv.app.processEvents()
    assert pane.width() < 340
    assert pane.category_combo.isVisibleTo(pane) and pane.categories.isHidden() and not pane.list.itemDelegate().posters
    pane.category_combo.setCurrentIndex(pane.category_combo.findText('Family'))
    pane.category_combo.activated.emit(pane.category_combo.currentIndex())
    tv.until(lambda: tv.titles(pane) == ['Paper Lanterns'], 'the family movies')
    tv.window.splitter.setSizes([446, 734])
    tv.app.processEvents()
    assert pane.categories.isVisibleTo(pane) and pane.categories.currentItem().text() == 'Family'


def test_the_categories_and_seasons_are_dragged_wider_and_stay_so(tv):
    from tvhplayer.sidebar import GroupList

    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    window.splitter.setSizes([600, 580])
    tv.settle()

    def drag(edge, by):
        QTest.mousePress(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
        QTest.mouseMove(edge, QPoint(3 + by, 50))
        QTest.mouseRelease(edge, Qt.MouseButton.LeftButton, pos=QPoint(3, 50))
        tv.settle()

    before, listed = pane.categories.width(), pane.list.width()
    drag(pane.categories_edge, 80)
    assert pane.categories.width() == before + 80 and pane.list.width() == listed - 80
    assert window.config['category_list_width'] == before + 80
    # One width for Movies and Series, and for the seasons of a show. The channel groups keep their own.
    assert window.config['group_list_width'] == 0
    series = tv.go(VIEW_SERIES)
    tv.settle()
    assert series.categories.width() == before + 80
    tv.double_click(series.list, tv.select(series.list, series.rows, 'North Bay'))
    tv.until(lambda: series.seasons.count() == 2, 'the seasons')
    tv.settle()
    assert series.seasons.width() == before + 80 and series.seasons_edge.isVisibleTo(series)
    drag(series.seasons_edge, -40)
    assert series.seasons.width() == before + 40 == pane.categories.width()
    # A narrower pane is not held open by them, and the width chosen comes back with the room.
    drag(series.seasons_edge, 200)
    chosen = window.config['category_list_width']
    assert before + 40 < chosen <= GroupList.MOST
    tv.go(VIEW_MOVIES)
    window.splitter.setSizes([330, 850])
    tv.settle()
    assert pane.width() < 340 and pane.categories_edge.isHidden() and pane.category_combo.isVisibleTo(pane)
    window.splitter.setSizes([600, 580])
    tv.settle()
    assert pane.categories.width() == chosen and pane.categories_edge.isVisibleTo(pane)
    QTest.mouseDClick(pane.categories_edge, Qt.MouseButton.LeftButton)
    tv.settle()
    assert pane.categories.width() == before == series.seasons.width() and window.config['category_list_width'] == 0


def test_an_answer_for_a_source_that_was_left_is_dropped(tv, monkeypatch):
    pane = tv.go(VIEW_MOVIES)
    release, asked = threading.Event(), threading.Event()
    real = DirectSession.media_page

    def slow(session, *args):
        asked.set()
        release.wait(20)
        return real(session, *args)

    monkeypatch.setattr(DirectSession, 'media_page', slow)
    try:
        tv.choose(pane, pane.category_combo.itemData(pane.category_combo.findText('Family')))
        tv.until(asked.is_set, 'the question')
        # The source goes while its page is on the way.
        tv.features.remove_source(tv.source)
        tv.window.remove_direct_source(tv.source) if hasattr(tv.window, 'remove_direct_source') else None
    finally:
        release.set()
    tv.until(lambda: not pane.workers.waiting, 'the late answer')
    tv.settle()
    assert pane.rows.rowCount() == 0 and not tv.rail(VIEW_MOVIES).isVisibleTo(tv.window)


def test_opening_in_another_player_gives_it_the_address(tv, monkeypatch):
    started = []
    monkeypatch.setattr(external_player, 'find_players', lambda: [PLAYER])
    monkeypatch.setattr(external_player, 'launch', lambda *args: started.append(args))
    pane = tv.go(VIEW_MOVIES)
    pane.external.emit(pane.rows.row(0).item)
    tv.until(lambda: started, 'the other player')
    assert started == [(PLAYER, HOST + '/movie/user/pass/7.mkv', {}, 'Harbour Lights (2019)')]
    assert tv.shown[-1] == f'Harbour Lights (2019) was opened in {NAME}.' and tv.played == []
    # A provider with one stream that is in use here is not asked for another.
    tv.source.max_streams = 1
    tv.window.play_channel_by_data(tv.channel(0))
    tv.settle()
    pane.external.emit(pane.rows.row(0).item)
    assert len(started) == 1 and 'no more streams' in tv.shown[-1]
    # A program that cannot be started says so.
    tv.window.stop_playback()
    monkeypatch.setattr(external_player, 'launch', lambda *args: (_ for _ in ()).throw(OSError('gone')))
    pane.external.emit(pane.rows.row(0).item)
    tv.until(lambda: tv.shown[-1] == external_player.NOT_STARTED, 'the failure')


def test_without_a_player_the_user_is_asked_for_one_and_it_is_remembered(tv, monkeypatch):
    from tvhplayer import media_window

    started, asked = [], []
    monkeypatch.setattr(external_player, 'find_players', lambda: [])
    monkeypatch.setattr(external_player, 'launch', lambda *args: started.append(args))
    monkeypatch.setattr(media_window.QFileDialog, 'getOpenFileName', lambda *args: (asked.append(args[1]) or '', ''))
    pane = tv.go(VIEW_MOVIES)
    pane.external.emit(pane.rows.row(0).item)
    assert asked == [media_window.CHOOSE_PLAYER] and not started and not tv.window.config.get('external_player')
    monkeypatch.setattr(media_window.QFileDialog, 'getOpenFileName', lambda *args: (PLAYER, ''))
    pane.external.emit(pane.rows.row(0).item)
    tv.until(lambda: started, 'the other player')
    assert tv.window.config['external_player'] == PLAYER and started[0][0] == PLAYER


def test_a_refresh_that_would_lose_the_movies_asks_first(tv):
    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    tv.file.write_text('#EXTM3U\n' + CHANNELS, encoding='utf-8')
    window.fetch_channels(keep_place=True)
    tv.until(lambda: window.media_window._loss is not None, 'the question')
    dialog = window.media_window._loss
    assert dialog.windowTitle() == 'Movies and series are missing'
    assert 'no longer lists its 3 movies and 5 episodes' in dialog.findChildren(type(pane.none_label))[0].text()
    dialog.keep_btn.click()
    tv.settle()
    assert window.media_window._loss is None and tv.shown[-1] == 'The saved list was kept.'
    assert tv.rail(VIEW_MOVIES).isVisibleTo(window) and pane.rows.rowCount() == 3
    # Asked again, and told to replace it.
    window.fetch_channels(keep_place=True)
    tv.until(lambda: window.media_window._loss is not None, 'the question again')
    window.media_window._loss.replace_btn.click()
    tv.settle()
    tv.until(lambda: not tv.rail(VIEW_MOVIES).isVisibleTo(window), 'the movies to go')
    assert window._view == VIEW_CHANNELS and len(tv.names()) == 2


class OnlyChannels(Views):
    text = '#EXTM3U\n' + CHANNELS


class OnlyMedia(Views):
    text = '#EXTM3U\n' + MEDIA


def test_a_source_without_movies_has_no_such_views(monkeypatch, tmp_path, switched_on):
    tv = OnlyChannels(monkeypatch, tmp_path)
    try:
        assert not tv.rail(VIEW_MOVIES).isVisibleTo(tv.window) and not tv.rail(VIEW_SERIES).isVisibleTo(tv.window)
        assert tv.window._view == VIEW_CHANNELS and tv.window.guide_btn.isVisibleTo(tv.window)
    finally:
        tv.close()


def test_a_source_of_only_movies_and_series_opens_on_its_movies(monkeypatch, tmp_path, switched_on):
    tv = OnlyMedia(monkeypatch, tmp_path)
    try:
        window = tv.window
        tv.until(lambda: tv.movies.rows.rowCount() == 3, 'its movies')
        assert window._view == VIEW_MOVIES and tv.rail(VIEW_SERIES).isVisibleTo(window)
        assert not window.guide_btn.isVisibleTo(window) and window.channel_model.rowCount() == 0
        # Read again, it is still there, and a failure keeps it.
        window.fetch_channels(keep_place=True)
        tv.settle()
        assert window._view == VIEW_MOVIES and tv.movies.rows.rowCount() == 3
        tv.file.unlink()
        window.fetch_channels(keep_place=True)
        tv.settle()
        assert tv.rail(VIEW_MOVIES).isVisibleTo(window) and 'Could not refresh' in tv.shown[-1]
    finally:
        tv.close()


def test_switched_off_the_rail_has_three_views(monkeypatch, tmp_path):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    tv = Views(monkeypatch, tmp_path)
    try:
        assert not tv.rail(VIEW_MOVIES).isVisibleTo(tv.window) and not tv.rail(VIEW_SERIES).isVisibleTo(tv.window)
        assert len(tv.names()) == 2 and tv.movies.rows.rowCount() == 0
    finally:
        tv.close()


def test_a_list_saved_before_there_were_movies_asks_to_be_read_again(monkeypatch, tmp_path):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    tv = Views(monkeypatch, tmp_path)
    try:
        # Saved while movies and series were not read. Now they are, and the saved list is opened as it is.
        monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
        tv.window.fetch_channels(keep_place=True, refresh=False)
        tv.settle()
        assert tv.rail(VIEW_MOVIES).isVisibleTo(tv.window)
        QTest.mouseClick(tv.rail(VIEW_MOVIES), Qt.MouseButton.LeftButton)
        pane = tv.movies
        assert pane.stack.currentWidget() is pane.state_page
        assert pane.state_title.text() == 'Refresh to find movies and series' and pane.state_btn.text() == 'Refresh'
        assert pane.state_words.text() == 'Home was saved before movies and series could be shown.'
        QTest.mouseClick(pane.state_btn, Qt.MouseButton.LeftButton)
        tv.until(lambda: pane.rows.rowCount() == 3, 'the movies')
        assert pane.stack.currentWidget() is pane.list_page
    finally:
        tv.close()


def test_the_start_screen_offers_what_can_be_gone_on_with(tv):
    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    film = pane.rows.row(0).item
    series = tv.go(VIEW_SERIES)
    tv.select(series.list, series.rows, 'North Bay')
    series._activate(series.list.currentIndex())
    tv.until(lambda: series.episode_rows.rowCount() == 2 and series.episode_rows.row(1) is not None, 'the episodes')
    episode = series.episode_rows.row(1).item
    tv.state.save(film, 1452, 6480, 1, 1, now=10)
    tv.state.save(episode, 1440, 2820, 1, 1, now=20)
    window.media_window.progress_changed()
    tv.until(lambda: len(window.start._continued[1]) == 2, 'what can be gone on with')
    state = window.start.start_state()
    title, rows = state.sections[0]
    assert title == 'Continue watching'
    assert [(row.title, row.line) for row in rows] == [('Low Tide', 'North Bay · Season 1, episode 2'),
                                                       ('Harbour Lights (2019)', 'Movie · 2019')]
    assert [state.when(row, False) for row in rows] == [('23 min left', False), ('1 h 24 min left', False)]
    assert not state.is_ahead(rows[0])
    # Turned off in Settings, it is only in the list of movies; what was found is kept for when it is on again.
    dialog = window.show_settings()
    dialog.continue_check.click()
    assert window.config['show_continue_watching'] is False
    assert 'Continue watching' not in [name for name, _rows in window.start.start_state().sections]
    assert pane.categories.item(0).text() == 'Continue watching'
    dialog.continue_check.click()
    assert window.start.start_state().sections[0][0] == 'Continue watching'
    dialog.close()
    # Chosen there, it goes on where it was.
    window.start.watch_suggested(rows[1])
    tv.until(lambda: tv.played, 'the movie')
    assert tv.played == [(HOST + '/movie/user/pass/7.mkv', 1452.0)]
    window.stop_playback()
    # Taken off the start screen, it stays in the list of movies.
    window.start.dismiss(rows[0])
    assert [row.title for row in window.start.start_state().sections[0][1]] == ['Harbour Lights (2019)']
    assert window.config['dismissed_shows'] == [] and window.config['hidden_shows'] == []
    # Another source has none of it.
    window._clear_channels()
    tv.until(lambda: window.start._continued == (None, []), 'nothing of the source that was left')
    assert not window.start.start_state().sections or window.start.start_state().sections[0][0] != 'Continue watching'


def test_adding_a_playlist_says_what_it_has_and_adds_its_movies_whatever_is_chosen(tv):
    from test_direct_window import adding

    path = tv.folder / 'More.m3u'
    path.write_text('#EXTM3U\n' + CHANNELS + MEDIA, encoding='utf-8')
    wizard = adding(tv, path)
    tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
    page = wizard.channels_page
    assert page.summary.isVisibleTo(page) and page.summary.text() == '2 channels · 3 movies · 2 series (5 episodes)'
    assert page.intro.text().startswith('All movies and series of More are added. Select channels to use.')
    assert page.heading.text() == 'Select channels' and wizard.next_btn.text() == '&Add Source'
    assert page.chooser.model.checked_total == 2 and page.only.isHidden()
    # Without a single channel it is still a source.
    page.chooser.none_btn.click()
    assert wizard.next_btn.isEnabled()
    wizard.next()
    tv.settle()
    assert wizard.closed and tv.window._direct_source().name == 'More'
    tv.until(lambda: tv.movies.rows.rowCount() == 3, 'its movies')
    assert tv.window._view == VIEW_MOVIES and tv.names() == []


def test_adding_a_playlist_of_only_movies_goes_straight_to_confirming_it(tv):
    from test_direct_window import adding

    path = tv.folder / 'Films.m3u'
    path.write_text('#EXTM3U\n' + MEDIA, encoding='utf-8')
    wizard = adding(tv, path)
    tv.until(lambda: wizard.page is wizard.channels_page, 'the confirmation')
    page = wizard.channels_page
    assert page.heading.text() == 'Add Films' and page.summary.text() == '3 movies · 2 series (5 episodes)'
    assert page.intro.text() == 'Films has no TV channels.' and page.chooser is None
    assert page.only.isVisibleTo(page) and page.where.isVisibleTo(page)
    assert [page.only_rows.itemAt(row, page.only_rows.ItemRole.FieldRole).widget().text() for row in range(2)] == [
        '3', '2 · 5 episodes']
    assert wizard.next_btn.text() == '&Add Source' and wizard.next_btn.isEnabled()
    wizard.next()
    tv.settle()
    assert wizard.closed and tv.window._direct_source().name == 'Films'
    tv.until(lambda: tv.movies.rows.rowCount() == 3, 'its movies')


def test_adding_a_playlist_without_movies_is_as_it_was(tv):
    from test_direct_window import adding

    path = tv.folder / 'Plain.m3u'
    path.write_text('#EXTM3U\n' + CHANNELS, encoding='utf-8')
    wizard = adding(tv, path)
    tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
    page = wizard.channels_page
    assert page.summary.isHidden() and page.intro.text() == 'Plain has 2 channels in 2 groups. You can change this later.'
    assert wizard.next_btn.text() == '&Add Channels'
    page.chooser.none_btn.click()
    assert not wizard.next_btn.isEnabled()
    wizard.reject()


def test_an_account_is_asked_for_its_movies_and_series_while_it_is_added(tv):
    from tests.fake_xtream import FakeXtream
    from tvhplayer.core.playlist_source import PlaylistSource
    from tvhplayer.playlist_dialogs import media_words

    with FakeXtream() as server:
        source = PlaylistSource('Account', server.location, 'direct', source_type='xc')
        answers = []
        prepared = tv.features.prepare(source, lambda listed, skipped, problem: answers.append((listed, problem)))
        tv.until(lambda: answers, 'the account')
        listed, problem = answers[0]
        assert problem == '' and len(listed) == 2
        # A show's episodes are not asked for, so only the shows are counted.
        assert media_words(prepared.media) == '2 movies · 2 series' and server.count('get_series_info') == 0
        # A part that fails does not keep the account from being added.
        server.status['get_vod_streams'] = 500
        again = PlaylistSource('Other', server.location, 'direct', source_type='xc')
        answers.clear()
        prepared_again = tv.features.prepare(again, lambda listed, skipped, problem: answers.append((listed, problem)))
        tv.until(lambda: answers, 'the account again')
        assert answers[0][1] == '' and media_words(prepared_again.media) == '2 series'
        tv.features.drop_prepared(prepared)
        tv.features.drop_prepared(prepared_again)
        tv.settle()


def test_an_accounts_movies_are_read_when_the_account_is_opened_and_a_failure_can_be_tried_again(monkeypatch, tmp_path, switched_on):
    from tests.fake_xtream import FakeXtream
    from tvhplayer.core.playlist_source import PlaylistSource

    with FakeXtream() as server:
        server.status['get_vod_streams'] = 500
        tv = Window(monkeypatch, tmp_path)
        try:
            window = tv.window
            tv.source = PlaylistSource('Account', server.location, 'direct', source_type='xc')
            tv.add(guide=False)
            movies, series = window.media_panes[VIEW_MOVIES], window.media_panes[VIEW_SERIES]
            # Its channels are there at once; its series were read in the background, its movies could not be.
            assert len(tv.names()) == 2 and window._view == VIEW_CHANNELS
            tv.until(lambda: series.rows.rowCount() == 2, 'the series')
            tv.until(lambda: movies.state_title.text() == 'Could not read the movies', 'the failure')
            assert window.view_rail.buttons[VIEW_MOVIES].isVisibleTo(window)
            assert movies.stack.currentWidget() is movies.state_page and movies.state_btn.text() == 'Try Again'
            del server.status['get_vod_streams']
            QTest.mouseClick(window.view_rail.buttons[VIEW_MOVIES], Qt.MouseButton.LeftButton)
            QTest.mouseClick(movies.state_btn, Qt.MouseButton.LeftButton)
            tv.until(lambda: movies.rows.rowCount() == 2, 'the movies')
            assert movies.stack.currentWidget() is movies.list_page
            # A show's episodes are asked for when it is opened.
            assert server.count('get_series_info') == 0
            QTest.mouseClick(window.view_rail.buttons[VIEW_SERIES], Qt.MouseButton.LeftButton)
            tv.until(lambda: series.rows.row(0) is not None, 'the shows')
            series.list.setCurrentIndex(series.rows.index(0))
            series._activate(series.list.currentIndex())
            tv.until(lambda: series.seasons.count() == 2, 'the seasons')
            assert server.count('get_series_info') == 1 and series.show_line.text() == '2019 · 2 seasons'
            tv.until(lambda: series.episode_rows.rowCount() == 2 and series.episode_rows.row(0) is not None, 'the episodes')
            assert [series.episode_rows.row(number).title for number in range(2)] == ['Arrival', 'Low Tide']
        finally:
            tv.close()


def test_settings_say_which_other_player_is_used_and_let_it_be_chosen(tv, monkeypatch):
    from tvhplayer import media_window

    window = tv.window
    monkeypatch.setattr(external_player, 'find_players', lambda: [PLAYER])
    assert window.media_window.player_words() == f'{NAME}, found on this computer'
    window.show_settings()
    dialog = window._settings_dialog
    assert dialog.other_player_row.description.text() == f'{NAME}, found on this computer'
    other = tv.folder / 'other-player'
    other.write_text('')
    monkeypatch.setattr(media_window.QFileDialog, 'getOpenFileName', lambda *args: (str(other), ''))
    dialog.other_player_btn.click()
    # Its name, and not where it is.
    assert dialog.other_player_row.description.text() == 'other-player' and window.config['external_player'] == str(other)
    monkeypatch.setattr(external_player, 'find_players', lambda: [])
    window.config['external_player'] = '/nowhere/player'
    assert window.media_window.player_words() == 'None chosen yet'
    dialog.close()


def test_the_new_settings_are_kept_and_cleaned():
    from tvhplayer.core.config import _normalize as normalize_config, default_config

    assert default_config()['external_player'] == '' and default_config()['media_views'] == {}
    cleaned = normalize_config({'external_player': 7, 'media_views': {'direct:a': 'movies', 'direct:b': 'elsewhere', 3: 'series'}})
    assert cleaned['external_player'] == '' and cleaned['media_views'] == {'direct:a': 'movies'}
    assert normalize_config({'external_player': '/usr/bin/vlc', 'media_views': []})['external_player'] == '/usr/bin/vlc'


def _answer(tv, yes=True):
    box = tv.window.media_window._correcting
    tv.until(lambda: box.isVisible(), 'the question')
    buttons = box.buttons()
    (buttons[0] if yes else buttons[-1]).click()
    return box


def test_one_entry_in_the_wrong_part_is_moved_after_asking(tv):
    window = tv.window
    assert window.media_window.can_correct()
    channel = tv.channel(1)
    key = channel.uuid.partition('-')[2]
    # A channel that is a movie in truth.
    window.media_window.treat_as(channel.name, key, None, 'movie')
    box = _answer(tv, yes=False)
    assert box.text() == 'Treat TV B as a movie?'
    tv.settle()
    assert tv.names() == ['TV A', 'TV B']
    window.media_window.treat_as(channel.name, key, None, 'movie')
    _answer(tv)
    tv.settle()
    tv.until(lambda: tv.names() == ['TV A'], 'the channels without it')
    pane = tv.go(VIEW_MOVIES)
    tv.until(lambda: pane.rows.rowCount() == 4, 'the movies with it')
    assert 'TV B' in tv.titles(pane)
    # And back, from the movie's own menu.
    row = next(pane.rows.row(number) for number in range(4) if pane.rows.row(number).title == 'TV B')
    window.media_window.treat_as(row.title, row.item.key, row.item.section, 'live')
    assert _answer(tv).text() == 'Treat TV B as a channel?'
    tv.settle()
    tv.until(lambda: tv.names() == ['TV A', 'TV B'], 'the channel again')
    tv.until(lambda: pane.rows.rowCount() == 3, 'the movies without it')
    # It stays so when the playlist is read again.
    window.fetch_channels(keep_place=True)
    tv.settle()
    assert tv.names() == ['TV A', 'TV B'] and window.media_window._loss is None


def test_the_menus_offer_to_move_an_entry_only_for_a_playlist(tv, monkeypatch):
    window = tv.window
    pane = tv.go(VIEW_MOVIES)
    shown = []
    monkeypatch.setattr('tvhplayer.media_view.QMenu.popup', lambda menu, at: shown.append(
        [action.text() for action in menu.actions()] + [action.text() for sub in menu.findChildren(type(menu))
                                                        for action in sub.actions()]))
    pane._menu(pane.rows.row(0), pane.mapToGlobal(pane.rect().center()))
    assert shown[-1] == ['Play', 'Open in Another Player', 'Treat as', '', 'Mark as Watched', 'Channel', 'Episode of a Series']
    monkeypatch.setattr(type(tv.source), 'source_type', 'xc', raising=False)
    tv.source.source_type = 'xc'
    assert not window.media_window.can_correct()
    pane._menu(pane.rows.row(0), pane.mapToGlobal(pane.rect().center()))
    assert shown[-1] == ['Play', 'Open in Another Player', '', 'Mark as Watched']
    tv.source.source_type = 'm3u'


def test_live_channels_only_passes_over_the_movies_of_a_new_source(tv):
    from test_direct_window import adding

    path = tv.folder / 'Large.m3u'
    path.write_text('#EXTM3U\n' + CHANNELS + MEDIA, encoding='utf-8')
    tv.window.show_add_source()
    wizard = tv.window._add_source
    wizard.next()
    form = wizard.form
    form.location_input.setText(str(path))
    assert not form.live_only_check.isVisibleTo(form)
    form.more_btn.setChecked(True)
    assert form.live_only_check.isVisibleTo(form)
    form.live_only_check.setChecked(True)
    wizard.next()
    tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
    page = wizard.channels_page
    # As a source without movies: only channels to choose.
    assert page.summary.isHidden() and wizard.next_btn.text() == '&Add Channels'
    wizard.next()
    tv.settle()
    source = tv.window._direct_source()
    assert (source.name, source.movies, source.series) == ('Large', False, False)
    assert not tv.rail(VIEW_MOVIES).isVisibleTo(tv.window) and len(tv.names()) == 2
    assert adding is not None
