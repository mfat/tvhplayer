"""What plays and shows when the app opens, over real restarts of the window with a playlist."""

import json
import time

import pytest
from test_direct_window import Window
from test_media_views import MEDIA, Views, switched_on  # noqa: F401

from tvhplayer.core.config import _name_accounts, _normalize
from tvhplayer.core.models import Channel, ChannelTag
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.sidebar import VIEW_CHANNELS, VIEW_GUIDE, VIEW_MOVIES, VIEW_RECORDINGS, VIEW_SERIES


class Restarts:
    """The window, closed and opened again with other choices saved."""

    def watch(self):
        self.played, player = [], self.player

        def play(url, headers=None, start=0):
            self.played.append((url.rpartition('/')[2], start, player.is_muted()))
            player._playing = True

        self.monkeypatch.setattr(player, 'play', play, raising=False)
        player.elapsed = lambda: None

    def again(self, before=lambda: None, settle=True, **choices):
        self.window.config.update(choices)
        self.window.save_config()
        self.close()
        self.open()
        self.features = self.window.direct
        self.watch()
        self.window.show()
        before()
        if settle:
            self.settle_start()

    def settle_start(self):
        window = self.window
        self.until(lambda: window._channel_fetch is None and window._channels_server is not None, 'the list')
        self.until(lambda: not window.direct.workers.waiting and not window._server_calls, 'the answers')

    @property
    def names_played(self):
        return [name for name, _start, _muted in self.played]


class Plain(Restarts, Window):
    pass


class WithMedia(Restarts, Views):
    pass


@pytest.fixture
def home(monkeypatch, tmp_path):
    tv = Plain(monkeypatch, tmp_path)
    tv.add()
    tv.key = 'direct:' + tv.source.state_id
    tv.watch()
    yield tv
    tv.close()


@pytest.fixture
def media(monkeypatch, tmp_path, switched_on):  # noqa: F811
    tv = WithMedia(monkeypatch, tmp_path)
    yield tv
    tv.close()


def favorite(tv, *rows):
    for row in rows:
        tv.features.toggle_favorite(tv.channel(row))
    tv.settle()


def second_source(tv):
    """Another playlist, shown now. Its key."""
    path = tv.folder / 'other.m3u'
    path.write_text('#EXTM3U\n#EXTINF:-1,Other X\nhttps://t.invalid/X\n')
    source = PlaylistSource('Other', str(path), 'direct')
    tv.window.open_direct_playlist(source)
    key = 'direct:' + source.state_id
    tv.until(lambda: tv.window._channels_server == key and tv.window._channel_fetch is None, 'the other list')
    return key


# The settings

def test_the_switch_of_earlier_versions_is_kept():
    assert _normalize({})['start_play'] == 'nothing'
    assert _normalize({'play_on_start': True})['start_play'] == 'channel'
    # The menu decides once it was used, and an earlier version finds its switch as it was.
    config = _normalize({'play_on_start': True, 'start_play': 'nothing'})
    assert config['start_play'] == 'nothing' and config['play_on_start'] is False
    assert _normalize({'start_play': 'favorite'})['play_on_start'] is True


def test_startup_settings_that_were_damaged():
    config = _normalize({'start_play': 7, 'start_channel': {'server': 'a'}, 'start_view': 'x', 'last_view': [], 'start_source': 3,
                         'start_fullscreen': 'yes', 'start_muted': 1, 'last_watched': {'a': 'b', 'c': {'section': 'movie'}}})
    assert (config['start_play'], config['start_channel'], config['start_view'], config['last_view'], config['start_source'],
            config['start_fullscreen'], config['start_muted'], config['last_watched']) == ('nothing', {}, '', '', '', False, False, {})


def test_a_server_that_gets_its_id_keeps_its_startup_choices():
    server = {'name': 'S', 'url': 'http://s.invalid:9981'}
    config = _normalize({'servers': [server]})
    from tvhplayer.core.saved_servers import account_key, server_key
    old = server_key(config['servers'][0])
    named = {**config['servers'][0], 'id': 'abc'}
    config['servers'] = [named]
    config['start_channel'] = {'server': old, 'key': 'k', 'name': 'K'}
    config['start_source'] = old
    _name_accounts(config, [named])
    assert config['start_channel']['server'] == config['start_source'] == account_key(named)


# What plays

def test_nothing_plays_unless_it_is_asked_for(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again()
    assert home.played == []


def test_the_last_channel(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel')
    assert home.played == [('B', 0, False)] and not home.window.is_fullscreen


def test_a_favorite_is_played_from_its_own_source(home):
    favorite(home, 2)
    words, chosen = home.window.startup.favorites()[0]
    assert words == 'TV C' and chosen['server'] == home.key
    other = second_source(home)
    # The source shown last, and even the one chosen to start with, is another.
    home.again(start_play='favorite', start_channel=chosen, start_source=other)
    assert home.names_played == ['C'] and home.window._channels_server == home.key


def test_a_favorite_whose_source_is_gone(home):
    home.again(start_play='favorite', start_channel={'server': 'direct:gone', 'key': 'x', 'name': 'Old One'})
    assert home.played == [] and home.window._channels_server == home.key
    assert any('Old One' in text for text in home.shown)


def test_a_favorite_that_left_the_list(home):
    home.again(start_play='favorite', start_channel={'server': home.key, 'key': f'{home.source.state_id}-{"0" * 64}', 'name': 'Old One'})
    assert home.played == [] and any('Old One is no longer' in text for text in home.shown)


def test_the_source_to_start_with(home):
    home.window.play_channel_by_data(home.channel(3))
    home.settle()
    second_source(home)
    home.window.play_channel_by_data(home.channel(0))
    home.settle()
    # Its own last channel plays, although one of another source was watched later.
    home.again(start_source=home.key, start_play='channel')
    assert home.window._channels_server == home.key and home.names_played == ['D']
    # One that was removed is not looked for.
    home.again(start_source='direct:gone', start_play='nothing')
    assert home.window._channels_server == home.key


def test_a_movie_goes_on_where_it_was_left(media):
    pane = media.go(VIEW_MOVIES)
    film = pane.rows.row(0).item
    media.window.play_media(media.key, film, 0.0)
    media.until(lambda: media.played, 'the movie')
    media.state.save(film, 1452, 6480, 9, 9)
    media.again(start_play='last')
    media.until(lambda: media.played, 'the movie again')
    assert [(name, start) for name, start, _muted in media.played] == [('7.mkv', 1452.0)]
    # The last channel is still a channel, and one watched after the movie is what was watched last.
    media.window.stop_playback()
    media.window.play_channel_by_data(media.window._channels[0] if media.window._channels else media.channel(0))
    media.idle(media.window.media_panes[VIEW_MOVIES])
    assert media.window.config['last_watched'] == {}
    media.again(start_play='last')
    assert media.names_played == ['A']


def test_after_an_episode_that_was_finished_the_next_one_plays(media):
    pane = media.go(VIEW_SERIES)
    media.select(pane.list, pane.rows, 'North Bay')
    pane._activate(pane.list.currentIndex())
    media.until(lambda: pane.episode_rows.rowCount() == 2 and pane.episode_rows.row(1) is not None, 'the episodes')
    first = pane.episode_rows.row(0).item
    media.window.config['last_watched'] = {media.key: {'section': first.section, 'key': first.key, 'name': first.name}}
    media.state.set_watched(first, True)
    media.again(start_play='last')
    media.until(lambda: media.played, 'the next episode')
    assert media.names_played == ['12.mkv']


def test_a_movie_that_is_finished_or_gone_does_not_play(media):
    pane = media.go(VIEW_MOVIES)
    film = pane.rows.row(0).item
    watched = {'section': film.section, 'key': film.key, 'name': film.name}
    media.state.set_watched(film, True)
    media.again(start_play='last', last_watched={media.key: watched})
    assert media.played == [] and any('to its end' in text for text in media.shown)
    media.again(last_watched={media.key: {**watched, 'key': 'nothing'}})
    assert media.played == [] and any('could not be found' in text for text in media.shown)


# What the user does first

def test_what_the_user_does_before_the_list_is_there_goes_first(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    other = second_source(home)
    home.again(start_play='channel', start_source=home.key, start_view='recordings', settle=False)
    window = home.window
    row = [source.key for source in window.sources.all()].index(other)
    window.server_combo.setCurrentIndex(row)
    home.settle_start()
    assert window._channels_server == other and home.played == [] and window._view == VIEW_CHANNELS


def test_a_view_the_user_chose_is_not_changed(home):
    home.again(start_view='guide', settle=False)
    home.window._choose_view(VIEW_RECORDINGS)
    home.settle_start()
    assert home.window._view == VIEW_RECORDINGS


def test_nothing_plays_once_the_window_was_closed(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel', settle=False)
    played = home.played
    home.window._confirm_quit = lambda: True
    home.window.close()
    home.app.processEvents()
    assert played == []


def test_reloading_the_list_does_not_do_it_again(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel', start_view='recordings')
    home.window.stop_playback()
    home.window._choose_view(VIEW_CHANNELS)
    home.window.fetch_channels()
    home.settle_start()
    assert home.names_played == ['B'] and home.window._view == VIEW_CHANNELS


# The view

@pytest.mark.parametrize('view', [VIEW_GUIDE, VIEW_RECORDINGS])
def test_the_view_to_open_on(home, view):
    home.again(start_view=view)
    home.until(lambda: home.window._view == view, view)


def test_a_source_that_cannot_be_read_still_shows_recordings(home):
    home.window.config['start_view'] = 'recordings'
    home.window.startup.view = 'recordings'
    home.window.startup.failed()
    assert home.window._view == VIEW_RECORDINGS and home.window.startup.view == ''


def test_the_view_used_last(home):
    home.window._choose_view(VIEW_RECORDINGS)
    home.again(start_view='last')
    assert home.window._view == VIEW_RECORDINGS
    # Quitting before the list is there does not forget it.
    home.again(settle=False)
    home.again()
    assert home.window._view == VIEW_RECORDINGS


def test_movies_open_only_where_there_are_any(media):
    assert media.window._view == VIEW_CHANNELS
    media.again(start_view='movies')
    assert media.window._view == VIEW_MOVIES
    # A chosen view goes before the one this source was left in.
    media.again(start_view='channels')
    assert media.window._view == VIEW_CHANNELS
    second_source(media)
    media.again(start_view='movies')
    assert media.window._view == VIEW_CHANNELS


# Full screen and sound

def test_full_screen_once_there_is_a_picture_and_without_sound(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel', start_fullscreen=True, start_muted=True)
    window = home.window
    # Before it plays: not a moment of it is heard.
    assert home.played == [('B', 0, True)] and window.mute_btn.isChecked()
    assert not window.is_fullscreen
    window._on_playback_started()
    assert window.is_fullscreen
    window.toggle_fullscreen()
    # Only what plays by itself fills the screen.
    window.play_channel_by_data(home.channel(2))
    home.settle()
    window._on_playback_started()
    assert not window.is_fullscreen
    window.toggle_mute()
    assert not window.mute_btn.isChecked()


def test_a_channel_that_fails_does_not_fill_the_screen_later(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel', start_fullscreen=True)
    window = home.window
    window._on_playback_failed()
    assert not window.is_fullscreen
    window.play_channel_by_data(home.channel(1))
    home.settle()
    window._on_playback_started()
    assert not window.is_fullscreen


def test_the_guide_is_there_when_full_screen_ends(home):
    home.window.play_channel_by_data(home.channel(1))
    home.settle()
    home.again(start_play='channel', start_fullscreen=True, start_view='guide', settle=False)
    window = home.window
    home.until(lambda: home.played, 'the channel')
    window._on_playback_started()
    home.until(lambda: window.is_fullscreen, 'full screen')
    # As it is saved meanwhile, the guide is the view in use.
    window.save_config()
    assert window.config['last_view'] == VIEW_GUIDE
    window.toggle_fullscreen()
    assert window._view == VIEW_GUIDE


# In Settings

def test_the_choices_in_settings(home):
    window = home.window
    dialog = window.show_settings()
    dialog.show_page('Playback')
    favorites, play = dialog.start_favorite_combo, dialog.start_play_combo
    assert not favorites.isVisibleTo(dialog) and not dialog.start_mute_check.isEnabled()
    play.setCurrentIndex(play.findData('favorite'))
    assert favorites.isVisibleTo(dialog) and not favorites.isEnabled() and not dialog.start_source_combo.isEnabled()
    assert dialog._start_favorite_row.description.text() == 'Add a channel to your favorites first.'
    # Added in the main window meanwhile. The one the menu shows is the one that plays. The menu may be filled between
    # the two, when the window is activated, and keeps what it chose then.
    favorite(home, 0)
    dialog._sync_start_menus()
    favorite(home, 3)
    dialog._fill_start_favorites()
    assert [favorites.itemText(row) for row in range(favorites.count())] == ['TV A', 'TV D']
    assert window.config['start_channel']['name'] == 'TV A'
    favorites.setCurrentIndex(1)
    assert window.config['start_channel']['name'] == 'TV D' and window.config['play_on_start'] is True
    # Of another source it stays chosen, and says which it is from.
    second_source(home)
    dialog._sync_start_menus()
    assert [favorites.itemText(row) for row in range(favorites.count())] == ['TV D (Home)']
    assert window.config['start_channel']['name'] == 'TV D'
    play.setCurrentIndex(play.findData('nothing'))
    assert not favorites.isVisibleTo(dialog) and dialog.start_source_combo.isEnabled()
    sources = dialog.start_source_combo
    assert [sources.itemText(row) for row in range(sources.count())] == ['The one used last', 'Home', 'Other']
    sources.setCurrentIndex(1)
    dialog.start_view_combo.setCurrentIndex(dialog.start_view_combo.findData('guide'))
    assert window.config['start_source'] == home.key and window.config['start_view'] == 'guide'
    dialog.close()


@pytest.mark.alone
def test_the_favorites_of_a_server(home, monkeypatch):
    from tvhplayer.core import channel_edit

    window = home.window
    monkeypatch.setattr(window, '_direct_source', lambda: None)
    window._channels_server = 'tv'
    window._channels = [Channel(uuid=str(n), name=f'C {n}', tag_ids=['fav'] if n in (7, 3) else []) for n in range(20000)]
    window._channel_tags = [ChannelTag('fav', channel_edit.FAVOURITES)]
    started = time.perf_counter()
    found = window.startup.favorites()
    assert time.perf_counter() - started < 0.1
    assert found == [('C 3', {'server': 'tv', 'key': '3', 'name': 'C 3'}), ('C 7', {'server': 'tv', 'key': '7', 'name': 'C 7'})]
    window._channel_tags = []
    assert window.startup.favorites() == []
    assert json.dumps(window.config['start_channel']) == '{}'
