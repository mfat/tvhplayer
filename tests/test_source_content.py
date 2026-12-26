"""A source's page: whether its movies and series are shown, and the correction of a group in the wrong part."""

import pytest
from test_direct_window import manager  # noqa: F401
from test_media_views import CHANNELS, HOST, MEDIA, Views, entry

from tvhplayer.core import features
from tvhplayer.core.media_rules import Affected
from tvhplayer.sidebar import VIEW_MOVIES, VIEW_SERIES
from tvhplayer.source_content import NOT_SHOWN, affected_words, choice_words

CINEMA = entry('Old Cinema 1', 'files/one.mp4', 'Cinema') + entry('Old Cinema 2', 'files/two.mp4', 'Cinema')


class WithCinema(Views):
    text = '#EXTM3U\n' + CHANNELS + CINEMA + MEDIA


@pytest.fixture
def tv(monkeypatch, tmp_path):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', True)
    tv = WithCinema(monkeypatch, tmp_path)
    yield tv
    tv.close()
    assert not tv.server_calls


def page_of(tv, manager):
    page = manager().direct_page
    tv.until(lambda: page.content is not None and page.content._content is not None, 'what the source has')
    return page


def test_what_a_correction_does_is_said_in_plain_words():
    assert affected_words(Affected(channels=42), 'Movies') == '42 channels will be listed under Movies'
    assert affected_words(Affected(channels=1, movies=2, shows=1, episodes=3), 'Channels') == (
        '1 channel, 2 movies, 1 show and 3 episodes will be listed under Channels')
    assert affected_words(Affected(movies=1), None) == '1 movie is sorted as the playlist says'
    assert affected_words(Affected(movies=2), None) == '2 movies are sorted as the playlist says'
    assert choice_words(Affected(channels=3)) == ''
    assert choice_words(Affected(channels=3, favorites=1)) == (
        '1 favorite is among them and will wait for you to choose a channel again')
    assert choice_words(Affected(channels=3, favorites=2, recordings=1)).startswith('2 favorites and 1 planned recording are')


def test_the_page_says_what_the_source_has_and_a_switch_leaves_a_part_out(tv, manager):
    window = tv.window
    page = page_of(tv, manager)
    content = page.content
    assert content.movies_switch.isChecked() and content.series_switch.isChecked()
    assert content.movies_row.description.text() == '3 movies'
    assert content.series_row.description.text() == '2 series · 5 episodes'
    content.series_switch.click()
    tv.settle()
    tv.until(lambda: not tv.rail(VIEW_SERIES).isVisibleTo(window), 'the series to go')
    assert tv.source.series is False and tv.rail(VIEW_MOVIES).isVisibleTo(window)
    # Left out on purpose: nothing asks whether the series may be lost.
    assert window.media_window._loss is None and page.page_status.text() == ''
    tv.until(lambda: content.series_row.description.text() == NOT_SHOWN, 'the words')
    assert [item['series'] for item in window.config['direct_playlists']] == [False]
    content.series_switch.click()
    tv.settle()
    tv.until(lambda: tv.rail(VIEW_SERIES).isVisibleTo(window), 'the series to come back')
    tv.until(lambda: content.series_row.description.text() == '2 series · 5 episodes', 'the count')
    assert 'series' not in window.config['direct_playlists'][0]


def test_a_group_in_the_wrong_part_is_corrected_after_saying_what_that_does(tv, manager):
    window = tv.window
    assert tv.names() == ['TV A', 'TV B', 'Old Cinema 1', 'Old Cinema 2']
    # One of them is a favorite.
    window.direct.library.set_favorite(tv.source.state_id, tv.channel(2), True, window._catalog.open)
    page = page_of(tv, manager)
    content = page.content
    groups = [content.group_combo.itemText(row) for row in range(content.group_combo.count())]
    assert groups == ['Cinema', 'Comedy', 'Crime', 'Drama', 'Even', 'Family', 'Odd']
    assert content.kind_combo.currentText() == 'Automatic' and content.preview.isHidden()
    content.group_combo.setCurrentText('Cinema')
    content.group_combo.activated.emit(content.group_combo.currentIndex())
    content.kind_combo.setCurrentText('Movies')
    content.kind_combo.activated.emit(content.kind_combo.currentIndex())
    tv.until(lambda: content.preview.isVisibleTo(page), 'what it would do')
    assert content.change_label.text() == '2 channels will be listed under Movies'
    assert content.titles_label.text() == 'Old Cinema 1, Old Cinema 2'
    assert content.own_label.text() == '1 favorite is among them and will wait for you to choose a channel again'
    # Cancelled, nothing changes.
    content.cancel_btn.click()
    assert content.preview.isHidden() and content.kind_combo.currentText() == 'Automatic'
    assert tv.names() == ['TV A', 'TV B', 'Old Cinema 1', 'Old Cinema 2']
    content.kind_combo.setCurrentText('Movies')
    content.kind_combo.activated.emit(content.kind_combo.currentIndex())
    tv.until(lambda: content.preview.isVisibleTo(page), 'what it would do')
    content.apply_btn.click()
    tv.settle()
    tv.until(lambda: tv.names() == ['TV A', 'TV B'], 'the channels without them')
    tv.until(lambda: tv.movies.rows.rowCount() == 5, 'the movies with them')
    assert window.direct.media_state.committed(tv.source.state_id).groups == (('Cinema', 'movie'),)
    tv.until(lambda: content.movies_row.description.text() == '5 movies', 'the count')
    assert content.kind_combo.currentText() == 'Movies' and page.page_status.text() == ''
    # The favorite was not moved to anything else: it waits.
    saved = [channel for channel in window.direct.library.channels(tv.source.state_id) if channel.favorite]
    assert len(saved) == 1 and saved[0].name == 'Old Cinema 1' and saved[0].state != 'ok'
    # Automatic takes the correction back.
    content.kind_combo.setCurrentText('Automatic')
    content.kind_combo.activated.emit(content.kind_combo.currentIndex())
    tv.until(lambda: content.preview.isVisibleTo(page), 'what it would do')
    assert content.change_label.text() == '2 movies are sorted as the playlist says'
    content.apply_btn.click()
    tv.settle()
    tv.until(lambda: tv.names() == ['TV A', 'TV B', 'Old Cinema 1', 'Old Cinema 2'], 'the channels again')
    assert not window.direct.media_state.committed(tv.source.state_id)


def test_switched_off_the_page_has_no_such_rows(monkeypatch, tmp_path, manager):
    monkeypatch.setattr(features, 'MOVIES_AND_SERIES', False)
    tv = WithCinema(monkeypatch, tmp_path)
    try:
        import test_direct_window

        dialogs = []

        class Dialog(tv.ui.TvSourcesDialog):
            def exec(self):
                dialogs.append(self)
                self.show()

            def deleteLater(self):
                pass

        monkeypatch.setattr(tv.ui, 'TvSourcesDialog', Dialog)
        tv.window.manage_sources()
        tv.settle()
        assert dialogs[-1].direct_page.content is None
        dialogs[-1].done(0)
        assert test_direct_window is not None and HOST
    finally:
        tv.close()
