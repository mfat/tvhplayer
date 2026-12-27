"""What the player offers while nothing plays: the last channel, shows to watch, and recordings to go on with."""

import time
from types import SimpleNamespace

import pytest
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtCore import Qt

from tests.test_direct_window import tv  # noqa: F401
from tests.test_play_recording import world  # noqa: F401
from tests.test_pyqt6_ui import _make_player, _settle
from tvhplayer.core.channel_info import NowNext, channel_key
from tvhplayer.core.config import _normalize
from tvhplayer.core.models import Channel, ChannelTag, EpgEvent
from tvhplayer.core.player import Position
from tvhplayer.core.suggestions import (
    FAVORITES, RECENTS, Liked, clean_positions, clean_sources, keep_position, left_words, starts_words, suggest,
)

NOW = 1_800_000_000


def _entry(now, left, title='Now', after='Then'):
    return NowNext(EpgEvent(start=now - 600, stop=now + left, title=title),
                   EpgEvent(start=now + left, stop=now + left + 1800, title=after))


def _liked(name, left, why='Favorite'):
    entry = _entry(NOW, left, f'{name} now', f'{name} then')
    return Liked(Channel(uuid=name, name=name), why, entry.now, entry.next)


# Which shows

def test_what_is_worth_beginning_and_what_begins_soon():
    liked = [_liked('last', 1200), _liked('ends', 600), _liked('long', 5000), _liked('long', 5000, 'Recent'),
             _liked('mid', 1700), _liked('third', 4000)]
    found = suggest(liked, 'last', channel_key, NOW)
    # The last channel has a button of its own; one that ends in ten minutes is not worth beginning.
    assert [show.title for show in found.on_now] == ['long now', 'mid now']
    assert [show.title for show in found.soon] == ['ends then', 'last then']
    assert found.on_now[0].line == 'long · Favorite'
    assert left_words(found.on_now[0], NOW) == '84 min left'


def test_a_guide_with_gaps_suggests_nothing_wrong():
    over = Liked(Channel(uuid='a', name='A'), 'Recent', EpgEvent(start=NOW - 900, stop=NOW - 1, title='Over'), None)
    endless = Liked(Channel(uuid='b', name='B'), 'Recent', EpgEvent(start=NOW - 900, stop=0, title='Endless'), None)
    begun = Liked(Channel(uuid='c', name='C'), 'Recent', None, EpgEvent(start=NOW - 5, stop=NOW + 900, title='Begun'))
    found = suggest([over, endless, begun], None, channel_key, NOW)
    assert found.on_now == [] and found.soon == []


def test_seconds_are_counted_only_when_it_is_close():
    assert starts_words(NOW + 125, NOW) == ('Starts in 02:05', True)
    assert starts_words(NOW, NOW) == ('Starts now', True)
    words, bright = starts_words(NOW + 1200, NOW)
    assert words == f"Starts at {time.strftime('%H:%M', time.localtime(NOW + 1200))}" and not bright


def test_places_in_recordings_that_are_kept():
    places = {}
    assert not keep_position(places, 'a', 10, 2700)
    assert keep_position(places, 'a', 754.4, 2700) and places == {'a': [754, 2700]}
    assert not keep_position(places, 'a', 754.9, 2700)
    # Seen to its end, it begins again.
    assert keep_position(places, 'a', 2690, 2700) and places == {}
    assert not keep_position(places, 'a', 100, 0)
    for number in range(230):
        keep_position(places, str(number), 100, 2700)
    assert len(places) == 200 and '229' in places and '0' not in places


def test_settings_that_were_changed_by_hand():
    assert clean_sources('news') == [FAVORITES, RECENTS] and clean_sources([]) == []
    assert clean_sources([RECENTS, RECENTS, 7, 'group:', 'group:News']) == [RECENTS, 'group:News']
    assert clean_positions({'a': [5, 10], 'b': [10, 5], 'c': 'x', 'd': [True, 5], 'e': [float('nan'), 5]}) == {'a': [5, 10]}
    config = _normalize({'suggestions': 'yes', 'suggest_from': None, 'recording_positions': []})
    assert config['suggestions'] is True and config['suggest_from'] == [FAVORITES, RECENTS]
    assert config['recording_positions'] == {}


# On the screen, with a server

@pytest.fixture
def server(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    now = int(time.time())
    calls = []
    window.servers = [{'name': 'tv', 'url': 'http://tv.invalid'}]
    window.current_server = lambda: window.servers[0] if window.servers else None
    window._server_requests_ready = lambda: True
    monkeypatch.setattr(window, 'call_server', lambda request, done, _server=None: calls.append((request, done)))
    window._channels_server = 'tv'
    window._channels = [Channel(uuid=name, name=name.title(), tag_ids=['fav'] if name in ('sport', 'film') else ['kid'] if name == 'kids' else [])
                        for name in ('news', 'sport', 'film', 'kids')]
    window._channel_tags = [ChannelTag('fav', 'Favorites'), ChannelTag('kid', 'Children')]
    from tvhplayer.core import channel_edit
    window._channel_tags[0].name = channel_edit.FAVOURITES
    window._now_next = {'news': _entry(now, 1500, 'Evening Report', 'Weather'), 'sport': _entry(now, 3600, 'Match', 'Studio'),
                        'film': _entry(now, 300, 'Old Film', 'New Film'), 'kids': _entry(now, 4000, 'Cartoon', 'Story')}
    window.resize(1180, 680)
    window.show()
    _settle(app)
    played = []
    monkeypatch.setattr(window, 'play_channel_by_data', played.append)
    yield SimpleNamespace(app=app, ui=ui, window=window, player=player, calls=calls, played=played, screen=window.idle_splash)
    window.close()
    app.processEvents()


def soon_start(server):
    return server.window._now_next['film'].next.start


def _watched(server, *keys):
    server.window.config['recent_channels'] = {'tv': list(keys)}
    server.window.start.refresh()


def _rows(screen):
    """Each show on the screen with its channel and why it is there, which the screen says in two places."""
    return [(row.title.text(), show.line) for row, show, _remind in screen._rows]


def test_first_start_says_what_to_do(server):
    server.window.servers = []
    server.window.start.refresh()
    button = server.screen.card_widgets['main']
    assert button.text() == 'Add TV Source…' and not server.screen.logo.isVisible()
    server.window.servers = [{'name': 'tv', 'url': 'http://tv.invalid'}]
    server.window._now_next = {}
    server.window.start.refresh()
    assert 'main' not in server.screen.card_widgets
    assert server.screen._state.words.title == 'Choose a channel to start watching'


def test_the_last_channel_and_shows_on_liked_channels(server):
    _watched(server, 'news', 'kids')
    widgets, screen = server.screen.card_widgets, server.screen
    assert (widgets['caption'].text(), widgets['name'].text(), widgets['main'].text()) == ('Last watched', 'News', 'Watch')
    # The show leads, with until when it runs beside how far it is.
    assert widgets['title'].text() == 'Evening Report' and widgets['line'].text().startswith('until ')
    assert widgets['bar'].isVisible() and 250 < widgets['bar'].value() < 320
    assert _rows(screen) == [('Match', 'Sport · Favorite'), ('Cartoon', 'Kids · Recent'),
                             ('New Film', 'Film · Favorite'), ('Weather', 'News · Last watched')]
    # Where it is on stands under the title, and why it is offered beside it.
    assert [(row.line.text(), row.why.text()) for row, _show, _remind in screen._rows] == [
        ('Sport', 'Favorite'), ('Kids', 'Recent'), ('Film', 'Favorite'), ('News', 'Last watched')]
    # What is on says how far it is, and what is to come when it begins.
    assert [row.tile for row, _show, _remind in screen._rows] == [True, True, False, False]
    assert screen._rows[0][0].when.text() == '60 min left' and screen._rows[0][0].bar.isVisible()
    soon = screen._rows[2][0]
    assert soon.clock.text() == time.strftime('%H:%M', time.localtime(soon_start(server))) and soon.when.text().startswith('in 4:')
    assert screen._rows[3][0].when.text() == 'in 25 min' and not soon.bar.isVisible()
    # What is on is watched with a click, and has no button.
    assert [row.remind_btn is not None for row, _show, _remind in screen._rows] == [False, False, True, True]
    widgets['main'].click()
    screen._rows[1][0].click()
    # What only begins later cannot be watched yet.
    screen._rows[2][0].click()
    assert [channel.name for channel in server.played] == ['News', 'Kids']


@pytest.mark.servers
def test_what_suggestions_come_from_is_chosen_in_settings(server):
    _watched(server, 'news', 'kids')
    dialog = server.window.show_settings()
    server.window.start.show_suggestion_settings()
    assert dialog.nav.currentItem().text() == 'Content'
    chips = {chip.text(): chip for chip in dialog.suggest_chips.chips}
    assert list(chips) == ['Favorites', 'Recents', 'Children'] and not dialog.suggest_chips.field.isVisibleTo(dialog)
    chips['Favorites'].click()
    chips['Recents'].click()
    assert dialog._suggest_row.description.text() == 'With nothing chosen, only your last channel is used.'
    assert _rows(server.screen) == [('Weather', 'News · Last watched')]
    chips['Children'].click()
    assert _rows(server.screen)[0] == ('Cartoon', 'Kids · Children')
    assert server.window.config['suggest_from'] == ['group:Children']
    dialog.suggest_check.click()
    assert not dialog.suggest_chips.isEnabled() and _rows(server.screen) == []
    # The last channel stays, without suggestions.
    assert server.screen.card_widgets['name'].text() == 'News'


@pytest.mark.servers
def test_the_last_watched_channel_is_turned_off_in_settings(server):
    _watched(server, 'news', 'kids')
    window, screen = server.window, server.screen
    dialog = window.show_settings()
    dialog.show_page('Content')
    assert dialog.last_watched_check.isChecked()
    dialog.last_watched_check.click()
    assert screen._state.card is None and 'main' not in screen.card_widgets
    assert screen._state.words.title == 'Choose a channel to start watching'
    # Without a button of its own it is suggested like any recent channel, and nothing says "Last watched".
    assert ('Evening Report', 'News · Recent') in _rows(screen)
    assert not any('Last watched' in line for _title, line in _rows(screen))
    assert not dialog._suggest_row.description.isVisibleTo(dialog._suggest_row)
    window.set_suggests_from([])
    dialog._say_suggest_from()
    assert dialog._suggest_row.description.text() == 'With nothing chosen, no channel is used.' and _rows(screen) == []
    # It stays off when the app is started again, and what was watched is kept.
    assert _normalize(dict(window.config))['show_last_watched'] is False
    assert window.config['recent_channels'] == {'tv': ['news', 'kids']}
    # A channel that stopped is still said, with its reason.
    window._playback_server = 'tv'
    window._show_playback_problem('News does not play right now.', window._channels[0])
    assert screen.card_widgets['main'].text() == 'Try Again'
    window.start.broken = None
    dialog.last_watched_check.click()
    assert screen.card_widgets['caption'].text() == 'Last watched'
    assert dialog._suggest_row.description.text() == 'With nothing chosen, only your last channel is used.'


def test_what_is_offered_has_a_settings_page_of_its_own(server):
    dialog = server.window.show_settings()
    dialog.show_page('Content')
    page = dialog.pages.currentWidget()
    for control in (dialog.last_watched_check, dialog.continue_check, dialog.suggest_check, dialog.suggest_chips,
                    dialog.team_chips, dialog.online_check, *dialog.service_checks.values(), dialog.hidden_btn, dialog.recents_btn):
        assert page.isAncestorOf(control)
    # What turns each of the three on or off is together.
    assert dialog.last_watched_check.parentWidget().parentWidget() is dialog.suggest_check.parentWidget().parentWidget()
    assert dialog.suggest_chips.parentWidget().parentWidget() is not dialog.suggest_check.parentWidget().parentWidget()
    dialog.show_page('Playback')
    assert dialog.pages.currentWidget().isAncestorOf(dialog.start_play_combo)
    assert not dialog.pages.currentWidget().isAncestorOf(dialog.suggest_check)


def test_content_comes_after_channels_in_settings(server):
    dialog = server.window.show_settings()
    titles = [dialog.nav.item(row).text() for row in range(dialog.nav.count())]
    assert titles.index('Channels') + 1 == titles.index('Content')
    # Each name still opens its own page.
    dialog.show_page('Channels')
    assert dialog.pages.currentWidget().isAncestorOf(dialog.logos_check)
    dialog.show_page('Content')
    assert dialog.pages.currentWidget().isAncestorOf(dialog.suggest_check)


def test_what_is_offered_is_on_until_it_is_turned_off():
    for key in ('show_last_watched', 'show_continue_watching'):
        assert _normalize({})[key] is True and _normalize({key: None})[key] is True
        assert _normalize({key: False})[key] is False


def test_one_of_many_groups_is_found_by_typing(server):
    server.window._channel_tags += [ChannelTag(str(n), f'Group {n}') for n in range(400)]
    dialog = server.window.show_settings()
    dialog.show_page('Content')
    field = dialog.suggest_chips.field
    assert len(dialog.suggest_chips.chips) == 10 and field.isVisibleTo(dialog)
    QTest.keyClicks(field, 'group 39')
    assert len(field._found) == 8 and field._found[0][0] == 'Group 39'
    QTest.keyClick(field, Qt.Key.Key_Return)
    # Enter adds it, and does not close the window.
    assert dialog.isVisible() and field.text() == ''
    assert 'group:Group 39' in server.window.config['suggest_from']
    assert any(chip.text() == 'Group 39' and chip.isChecked() for chip in dialog.suggest_chips.chips)
    QTest.keyClicks(field, 'zzz')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert field.text() == 'zzz' and dialog.isVisible()
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert field.text() == '' and dialog.isVisible()


def test_a_channel_that_stopped_is_offered_again(server):
    _watched(server, 'news')
    server.window._playback_server = 'tv'
    server.window._show_playback_problem('News does not play right now.', server.window._channels[0])
    widgets = server.screen.card_widgets
    assert (widgets['caption'].text(), widgets['line'].text(), widgets['main'].text()) == (
        'Stopped', 'News does not play right now.', 'Try Again')
    assert not server.window.playback_spinner.isVisible()
    # The server's reason, which comes after the player's.
    server.window._show_playback_problem('News could not start: No free tuner.')
    assert server.screen.card_widgets['line'].text() == 'News could not start: No free tuner.'
    # Another source has other channels.
    server.window._channels_server = 'other'
    server.window.start.refresh()
    assert not server.screen.shows_problem()


def test_the_guides_own_picture_and_description(server, monkeypatch):
    event = server.window._now_next['news'].now
    event.image, event.description = 'imagecache/7', 'The top stories.\n Then sport.'
    _watched(server, 'news')
    widgets = server.screen.card_widgets
    # Nothing in its place until it is here, and it is asked for once.
    assert not widgets['picture'].isVisible() and widgets['about'].text() == 'The top stories. Then sport.'
    server.window.start.refresh()
    (request, done), = server.calls
    image = QImage(288, 162, QImage.Format.Format_RGB32)
    image.fill(QColor('red'))
    done(image, None)
    assert server.screen.card_widgets['picture'].isVisible()
    event.image = 'imagecache/8'
    server.window.start.refresh()
    server.calls[-1][1](None, OSError('no'))
    server.window.start.refresh()
    assert not server.screen.card_widgets['picture'].isVisible() and len(server.calls) == 2


def test_little_room_keeps_the_way_to_watch(server):
    _watched(server, 'news', 'kids')
    screen = server.screen
    screen.resize(520, 230)
    assert screen.card_widgets['main'].isVisible() and not screen._parts[-1].isVisible()
    screen.resize(300, 180)
    assert screen.logo.isVisible() and not screen.offer.isVisible()
    screen.resize(700, 700)
    assert all(part.isVisible() for part in screen._parts) and not screen.logo.isVisible()


def test_the_clock_rests_while_a_channel_plays(server):
    _watched(server, 'news')
    assert server.screen._clock.isActive()
    server.window._set_idle_splash(False)
    assert not server.screen._clock.isActive()


@pytest.mark.alone
def test_thousands_of_channels_do_not_hold_up_the_window(server):
    now, window = int(time.time()), server.window
    window._channels = [Channel(uuid=f'c{n}', name=f'C {n}', tag_ids=['fav']) for n in range(20000)]
    window._now_next = {f'c{n}': _entry(now, 3600) for n in range(20000)}
    _watched(server, 'c5')
    started = time.perf_counter()
    for _ in range(5):
        window.start.refresh()
    assert (time.perf_counter() - started) / 5 < 0.01


# A playlist

def test_a_playlists_shows_come_from_its_own_guide(tv):  # noqa: F811
    tv.add()
    tv.window.resize(1180, 680)
    tv.window.show()
    for row in (1, 2):
        tv.features.toggle_favorite(tv.channel(row))
    tv.settle()
    source = tv.window._channels_server
    tv.window.config['recent_channels'] = {source: [channel_key(tv.channel(0))]}
    screen = tv.window.idle_splash
    tv.until(lambda: (tv.window.start.refresh(), screen._rows and 'name' in screen.card_widgets)[1], 'suggestions')
    assert screen.card_widgets['name'].text() == 'TV A' and screen.card_widgets['title'].text() == 'a0'
    assert screen.card_widgets['line'].text().startswith('until ')
    assert sorted(_rows(screen)[:2]) == [('b0', 'TV B · Favorite'), ('c0', 'TV C · Favorite')]
    # A group, by name.
    tv.window.set_suggests_from(['group:Odd'])
    tv.until(lambda: _rows(screen)[:1] == [('b0', 'TV B · Odd')], 'the group')
    assert tv.window.suggestion_groups() == ['Even', 'Odd']


# Recordings

def test_a_recording_goes_on_where_it_was_left(world, monkeypatch):  # noqa: F811
    window, screen = world.window, world.window.idle_splash
    started = []
    monkeypatch.setattr(world.player, 'play', lambda url, headers=None, start=0: started.append((url, start)))
    row = next(row for row in world.pane.model.rows if row.title == 'Film')
    world.pane.list.setCurrentIndex(world.pane.model.index(world.pane.model.rows.index(row)))
    _settle(world.app)
    assert screen.card_widgets['main'].text() == 'Play' and not screen.card_widgets['other'].isVisible()
    screen.card_widgets['main'].click()
    world.calls.pop()[1]('http://tv/film', None)
    world.player.recorded, world.player._playing = Position(False, 754.0, 2700.0), True
    window._on_playback_started()
    world.player._playing = False
    window.stop_playback()
    window._protect_video_surface(False)
    _settle(world.app)
    assert list(window.config['recording_positions'].values()) == [[754, 2700]]
    widgets = screen.card_widgets
    assert widgets['main'].text() == 'Resume From 12:34' and widgets['other'].isVisible()
    assert widgets['bar'].isVisible() and widgets['bar'].value() == 279
    widgets['main'].click()
    world.calls.pop()[1]('http://tv/film', None)
    screen.card_widgets['other'].click()
    world.calls.pop()[1]('http://tv/film', None)
    assert started == [('http://tv/film', 0), ('http://tv/film', 754), ('http://tv/film', 0)]


# Shows and channels that are not wanted here

def _choose(server, row, words):
    server.screen._rows[row][0].drop_btn.click()
    menu = server.screen.drop_menu
    next(action for action in menu.actions() if action.text() == words).trigger()
    menu.close()
    _settle(server.app)


def test_a_suggestion_is_put_away_once_or_for_good(server):
    _watched(server, 'news', 'kids')
    window, screen = server.window, server.screen
    assert screen._rows[0][0].drop_btn.accessibleName() == "Don't show Match"
    _choose(server, 0, 'Not This Time')
    assert 'Match' not in [title for title, _line in _rows(screen)] and server.played == []
    # The next airing is another one.
    now = int(time.time())
    window._now_next['sport'] = NowNext(EpgEvent(start=now - 60, stop=now + 5000, title='Match'))
    window.start.refresh()
    assert ('Match', 'Sport · Favorite') in _rows(screen)
    place = [title for title, _line in _rows(screen)].index('Match')
    _choose(server, place, "Don't Suggest This Show Again")
    window._now_next['kids'] = NowNext(EpgEvent(start=now - 30, stop=now + 6000, title=' MATCH '))
    window.start.refresh()
    assert not any('match' in title.casefold() for title, _line in _rows(screen))
    # It stays so, and Settings brings it back.
    assert _normalize(dict(window.config))['hidden_shows'] == ['match']
    dialog = window.show_settings()
    dialog.show_page('Content')
    assert dialog._hidden_row.description.text() == '1 show is not suggested.'
    dialog.hidden_btn.click()
    assert dialog._hidden_row.description.text() == 'No show is hidden.' and not dialog.hidden_btn.isEnabled()
    assert any('Match' == title for title, _line in _rows(screen))


@pytest.mark.parametrize('scheme', ('light', 'dark'))
@pytest.mark.parametrize('theme', ('TVHplayer', 'Organic', 'Fusion'))
def test_the_menu_of_a_suggestion_can_be_read(server, theme, scheme):
    """The black behind the picture is not the menu's, whose words are dark in a light theme."""
    from tvhplayer import ui_theme

    before, mode = server.app.property('tvhplayer_theme') or 'Fusion', ui_theme._mode
    try:
        ui_theme.apply(server.app, theme)
        ui_theme.set_color_scheme(server.app, scheme)
        _watched(server, 'news', 'kids')
        server.screen._rows[0][0].drop_btn.click()
        menu = server.screen.drop_menu
        _settle(server.app)
        image = menu.grab().toImage()
        spot = menu.actionGeometry(menu.actions()[1])
        ratio = image.devicePixelRatio()
        shades = [image.pixelColor(round(x * ratio), round(y * ratio)).lightness()
                  for x in range(spot.left() + 4, spot.right() - 4) for y in range(spot.top() + 4, spot.bottom() - 4)]
        menu.close()
        assert max(shades) - min(shades) > 120
    finally:
        ui_theme.set_color_scheme(server.app, mode)
        ui_theme.apply(server.app, before)


def test_all_suggestions_are_cleared_until_there_are_new_ones(server):
    _watched(server, 'news', 'kids')
    window, screen = server.window, server.screen
    from PyQt6.QtWidgets import QPushButton
    link = lambda: next((b for b in screen.offer.findChildren(QPushButton) if b.text() == 'Clear Suggestions' and b.isVisible()), None)
    link().click()
    _settle(server.app)
    # Not even those there was no room for, and the last channel stays.
    assert _rows(screen) == [] and link() is None and screen.card_widgets['name'].text() == 'News'
    now = int(time.time())
    window._now_next['kids'] = _entry(now, 4000, 'New Cartoon', 'Later')
    window.start.refresh()
    assert _rows(screen) == [('New Cartoon', 'Kids · Recent')]


def test_recents_are_cleared_for_a_source_and_for_all(server):
    window = server.window
    window._refresh_tag_combo()
    window._fill_channel_rows()
    window.config['recent_channels'] = {'tv': ['news'], 'other': ['x']}
    window.tag_combo.setCurrentIndex(1)
    window._apply_channel_filter()
    dialog = window.show_settings()
    dialog.show_page('Content')
    assert window.channel_model.rowCount() == 1 and dialog.recents_btn.isEnabled()
    from PyQt6.QtGui import QContextMenuEvent
    from PyQt6.QtWidgets import QMenu
    groups = window.tag_row
    for row, offered in ((2, False), (1, True)):
        spot = groups.visualRect(groups.model().index(row, 0)).center()
        server.app.sendEvent(groups.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, spot, groups.viewport().mapToGlobal(spot)))
        menus = [menu for menu in groups.findChildren(QMenu) if menu.isVisible()]
        assert bool(menus) is offered
    menus[0].actions()[0].trigger()
    menus[0].close()
    assert window.config['recent_channels'] == {'other': ['x']} and window.channel_model.rowCount() == 0
    assert server.screen._state.card is None and dialog.recents_btn.isEnabled()
    dialog.recents_btn.click()
    assert window.config['recent_channels'] == {} and not dialog.recents_btn.isEnabled()


def test_lists_of_unwanted_shows_that_were_damaged_or_are_old():
    from tvhplayer.core.suggestions import MOST_DISMISSED, MOST_HIDDEN, clean_dismissed, clean_hidden

    assert clean_hidden('x') == clean_hidden([1, '', '  ']) == [] and clean_hidden(['A  b', 'a B']) == ['a b']
    assert len(clean_hidden([str(n) for n in range(900)])) == MOST_HIDDEN
    assert clean_dismissed([['a', NOW], ['b', NOW - 90000], ['c'], 'd', [1, NOW], ['e', True]], NOW) == [['a', NOW]]
    assert len(clean_dismissed([['a', NOW + n] for n in range(900)], NOW)) == MOST_DISMISSED
