"""Matches of favorite teams: what is one, on which channels, and how the guide is asked."""

import re
import sqlite3
import time
from types import SimpleNamespace

import pytest

from tests.test_direct_window import tv  # noqa: F401
from real_server import TVHEADEND, _until, tvheadend  # noqa: F401
from tests.test_start_screen import _rows, _watched, server  # noqa: F401
from builds import optional
from tvhplayer.core.config import _normalize
from tvhplayer.core.fixtures import SPORT, names_of
from tvhplayer.core.guide_feeds import GuideCache, format_time
from tvhplayer.core.guide_update import GuideSource
from tvhplayer.core.models import Channel, EpgEvent
from tvhplayer.core.teams import (
    channel_words, clean_favorites, find_known, like_pattern, matches, server_pattern, sides, until_when,
)

TvhAdmin, = optional('core.tvh_admin', 'TvhAdmin')
update_server_guide, = optional('core.server_guide_update', 'update_server_guide')

NOW = 1_800_000_000


def _event(title, channel='one', start=NOW + 3600, stop=0, **more):
    return EpgEvent(start=start, stop=stop or start + 7200, title=title, channel_uuid=channel, **more)


def _found(events, *favorites, now=NOW):
    return matches(events, favorites, lambda event: Channel(uuid=event.channel_uuid, name=event.channel_uuid.title()), now)


@pytest.mark.parametrize('title, named', [
    ('Real Madrid - Barcelona', ('Real Madrid', 'Barcelona')),
    ('Football: Real Madrid v Barcelona (live)', ('Real Madrid', 'Barcelona')),
    ('La Liga - Atlético Madrid vs. Sevilla', ('Atlético Madrid', 'Sevilla')),
    ('Ligue 1 - Lyon – Monaco', ('Lyon', 'Monaco')),
    ('Lyon - Monaco - Ligue 1', ('Lyon', 'Monaco')),
    ('Fußball: Bayern München - 1. FC Köln', ('Bayern München', '1. FC Köln')),
    ('Brighton & Hove Albion v Arsenal', ('Brighton & Hove Albion', 'Arsenal')),
    ('Manchester City - Liverpool, Matchday 5', ('Manchester City', 'Liverpool')),
    ('پرسپولیس - استقلال', ('پرسپولیس', 'استقلال')),
    ('Barcelona - A City Guide', None), ('Barcelona - Episode 3', None), ('Trips: Barcelona', None),
    ('Paris Saint-Germain', None), ('News', None), ('', None), ('A - B - C - D', None),
])
def test_which_titles_name_two_sides(title, named):
    assert sides(title) == named


def test_a_show_about_a_city_is_no_match():
    shows = [_event('Barcelona'), _event('Barcelona - The Sea and the City'), _event('Travel', description='Two days in Barcelona'),
             _event('Barcelona - Porto', genre=[0x70]), _event('Real Madrid - Valencia', description='Barcelona wait for a slip')]
    assert _found(shows, 'Barcelona') == []
    assert len(_found([_event('Barcelona - Porto', genre=[0x43])], 'Barcelona')) == 1
    assert len(_found([_event('Barcelona v Porto', genre=[0x10])], 'Barcelona')) == 1


def test_names_without_case_and_accents_and_only_as_whole_words():
    assert _found([_event('ATLETICO MADRID - Sevilla')], 'Atlético Madrid')[0].favorite == 'Atlético Madrid'
    assert _found([_event('Beşiktaş - Fenerbahçe')], 'besiktas')
    assert _found([_event('Roman Reigns v Randy Orton')], 'Roma') == []
    assert _found([_event('Intercity - Romania')], 'Inter', 'Roma') == []


def test_teams_in_the_subtitle_and_a_league_in_the_description():
    match, = _found([_event('Premier League Football', subtitle='Arsenal v Chelsea')], 'Premier League')
    assert (match.title, match.favorite) == ('Arsenal – Chelsea', 'Premier League')
    assert _found([_event('Arsenal v Chelsea', description='The Premier League, live.')], 'Premier League')
    # The guide does not say who plays.
    assert _found([_event('Premier League Football'), _event('Champions League', description='Live from Madrid')],
                  'Premier League', 'Champions League') == []


def test_one_match_on_several_channels():
    events = [_event('Real Madrid - Barcelona', 'one'), _event('Football: Barcelona v Real Madrid', 'two', NOW + 3600 + 900),
              _event('Real Madrid - Barcelona', 'one', NOW + 3700), _event('Real Madrid - Barcelona', 'three', NOW + 20000)]
    first, repeat = _found(events, 'Barcelona', 'Real Madrid')
    assert [channel.name for channel in first.channels] == ['One', 'Two'] and first.start == NOW + 3600
    assert [channel.name for channel in repeat.channels] == ['Three']
    assert channel_words(first.channels) == 'One and Two'
    assert channel_words([Channel(uuid=name, name=name) for name in 'ABCDE']) == 'A, B and 3 more'


def test_what_is_over_or_on_a_channel_that_is_gone():
    events = [_event('Ajax - PSV', start=NOW - 9000, stop=NOW - 10), _event('Ajax - PSV', start=NOW - 600)]
    assert [match.start for match in _found(events, 'PSV')] == [NOW - 600]
    assert matches(events, ['PSV'], lambda event: None, NOW) == [] and _found(events) == []


def test_today_goes_on_into_the_night():
    noon = int(time.mktime((2026, 12, 25, 12, 0, 0, 0, 0, -1)))
    assert until_when(noon) == noon + 12 * 3600 and until_when(noon + 11 * 3600) == noon + 17 * 3600


def test_the_names_that_are_kept():
    assert clean_favorites(['Roma', ' roma ', '', '--', 5, 'My  Team']) == ['Roma', 'My Team'] and clean_favorites('x') == []
    assert len(clean_favorites([f'T{n}' for n in range(99)])) == 30
    assert _normalize({'teams': ['Roma', 'ROMA']})['teams'] == ['Roma'] and _normalize({})['teams'] == []


def test_names_while_they_are_typed():
    assert find_known('real m')[0] == ('Real Madrid', 'Team · Spain')
    assert find_known('atletico m')[0][0] == 'Atlético Madrid'
    assert find_known('real m')[-1] == ('real m', 'Finds this name in the guide')
    assert find_known('Real Madrid') == [('Real Madrid', 'Team · Spain')]
    assert find_known('Real Madrid', ['Real Madrid']) == [] and find_known('  ') == []


@pytest.mark.parametrize('name, text', [('Atlético Madrid', 'atletico madrid - x'), ('Atletico Madrid', 'x - Atlético Madrid'),
                                        ('Beşiktaş', 'BEŞIKTAŞ v y'), ('Paris Saint-Germain', 'Paris Saint Germain - Lyon'), ('PSV', 'Ajax - psv')])
def test_the_rough_patterns_find_what_the_matching_accepts(name, text):
    db = sqlite3.connect(':memory:')
    assert db.execute('SELECT ? LIKE ?', (text, like_pattern(name))).fetchone()[0] == 1
    # As in Tvheadend, which looks at bytes.
    assert re.search(server_pattern(name).encode(), text.encode(), re.IGNORECASE)
    assert not re.search(server_pattern(name).encode(), 'Evening news with the weather'.encode(), re.IGNORECASE)


# On the start screen

def _answer(server, events):  # noqa: F811
    request, done = server.calls.pop()
    asked = []
    done(request(SimpleNamespace(query_epg=lambda query: asked.append(query) or events)), None)
    return asked


def test_a_match_on_a_favorite_channel_is_there_once(server):  # noqa: F811
    window, now = server.window, int(time.time())
    playing, ahead = window._now_next['sport'].now, window._now_next['film'].next
    playing.title, ahead.title = 'Arsenal v Chelsea', 'Real Madrid - Porto'
    window.set_favorite_teams(['Arsenal', 'Real Madrid'])
    _watched(server, 'news')
    # Another channel begins a little earlier, and its time is the one of the match.
    _answer(server, [_event('Arsenal v Chelsea', 'kids', playing.start - 300), _event('Arsenal v Chelsea', 'sport', playing.start),
                     _event('Real Madrid - Porto', 'film', ahead.start)])
    titles = [title for title, _line in _rows(server.screen)]
    assert titles.count('Arsenal – Chelsea') == titles.count('Real Madrid – Porto') == 1
    assert 'Arsenal v Chelsea' not in titles and 'Real Madrid - Porto' not in titles
    # What else is on the channel stays, however near it begins.
    playing.title = 'The Studio'
    window.start.refresh()
    assert 'The Studio' in [title for title, _line in _rows(server.screen)]
    # Put away, the match does not come back as a show.
    playing.title = 'Arsenal v Chelsea'
    window.start.refresh()
    window.start.dismiss(next(show for _row, show, _remind in server.screen._rows if show.title == 'Arsenal – Chelsea'))
    assert not [title for title, _line in _rows(server.screen) if 'Arsenal' in title]


def test_your_teams_are_among_what_is_on_and_what_is_to_come(server):  # noqa: F811
    window, now = server.window, int(time.time())
    window.set_favorite_teams(['Real Madrid', 'Arsenal'])
    _watched(server, 'news')
    events = [_event('Real Madrid - Barcelona', 'sport', now + 7200), _event('Arsenal v Chelsea', 'film', now - 600),
              _event('Real Madrid v Barcelona', 'kids', now + 7300), _event('Real Madrid - Porto', 'unknown', now + 99)]
    asked = _answer(server, events)
    assert [query.fulltext for query in asked] == [True, True] and all(query.ends_after and query.starts_before for query in asked)
    # A match that is on stands before the shows that are on. One to come is among what begins, by its time.
    assert _rows(server.screen)[0] == ('Arsenal – Chelsea', 'Arsenal · Film')
    assert _rows(server.screen)[-1] == ('Real Madrid – Barcelona', 'Real Madrid · Sport and Kids')
    assert [show.start for _row, show, remind in server.screen._rows if remind] == sorted(
        show.start for _row, show, remind in server.screen._rows if remind)
    on, later = server.screen._rows[0][0], server.screen._rows[-1][0]
    assert on.tile and on.remind_btn is None and on.when.text().endswith('min left')
    assert not later.tile and later.when.text() == 'in 2 h 00 min'
    # Its channels stand under the match, and the team it is shown for beside it.
    assert (on.line.text(), on.why.text()) == ('Film', 'Arsenal')
    assert (later.line.text(), later.why.text()) == ('Sport and Kids', 'Real Madrid')
    on.click()
    assert [channel.name for channel in server.played] == ['Film']
    later.remind_btn.click()
    assert window.config['reminders'][0]['title'] == 'Real Madrid – Barcelona' and window.config['reminders'][0]['channel'] == 'sport'
    # Not asked again for each second that is counted.
    window.start.refresh()
    assert server.calls == []


def test_an_answer_for_other_teams_or_none(server):  # noqa: F811
    window, now = server.window, int(time.time())
    window.set_favorite_teams(['Arsenal'])
    _watched(server, 'news')
    request, done = server.calls.pop()
    window.set_favorite_teams(['Ajax'])
    done(request(SimpleNamespace(query_epg=lambda query: [_event('Arsenal v Chelsea', 'film', now - 600)])), None)
    assert not any('Arsenal' in title for title, _line in _rows(server.screen))
    # The new ones are asked for once the old answer is here. A failure shows nothing and is tried again later.
    server.calls.pop()[1](None, OSError('no'))
    assert window.start.teams._again - time.monotonic() < 130 and server.calls == []
    window.set_favorite_teams([])
    assert server.calls == [] and not any('Ajax' in line for _title, line in _rows(server.screen))


def test_teams_are_chosen_in_settings(server):  # noqa: F811
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    dialog = server.window.show_settings()
    dialog.show_page('Content')
    field = dialog.team_chips.field
    QTest.keyClicks(field, 'real mad')
    QTest.keyClick(field, Qt.Key.Key_Return)
    QTest.keyClicks(field, 'My Village FC')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert server.window.config['teams'] == ['Real Madrid', 'My Village FC'] and dialog.isVisible()
    chip = dialog.team_chips.chips[0]
    assert chip.accessibleName() == 'Remove Real Madrid'
    chip.click()
    assert server.window.config['teams'] == ['My Village FC'] and len(dialog.team_chips.chips) == 1


def test_matches_from_a_playlists_guide(tv):  # noqa: F811
    now = tv.now
    stamp = lambda when: time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(when))
    show = lambda name, start, title, more='': (f'<programme channel="{name}" start="{stamp(start)}" stop="{stamp(start + 5000)}">'
                                                f'<title>{title}</title>{more}</programme>')
    tv.xml.write_text('<tv>' + ''.join(f'<channel id="{name}"><display-name>{name}</display-name></channel>' for name in 'abc')
                      + show('a', now + 1800, 'Atl&#233;tico Madrid - Sevilla') + show('b', now + 1900, 'Football: Sevilla v Atletico Madrid')
                      + show('c', now + 1800, 'Sevilla', '<desc>Atletico Madrid is far away.</desc>') + '</tv>')
    tv.add()
    tv.window.resize(1180, 680)
    tv.window.show()
    tv.window.set_favorite_teams(['Atletico Madrid'])
    screen = tv.window.idle_splash
    # The last channel is there first, so that the teams have a place.
    tv.window.config['recent_channels'] = {tv.window._channels_server: [str(tv.channel(0).uuid)]}
    tv.until(lambda: (tv.window.start.refresh(), any('Atlético' in title for title, _line in _rows(screen)))[1], 'the match')
    assert ('Atlético Madrid – Sevilla', 'Atletico Madrid · TV A and TV B') in _rows(screen)


@pytest.mark.skipif(not TVHEADEND, reason='needs a Tvheadend build')
def test_a_real_server_finds_what_is_asked(tvheadend, tmp_path):  # noqa: F811
    """Its patterns look at bytes, and at titles, subtitles and descriptions."""
    from tvhplayer.core.backend import create_backend
    from tvhplayer.core.models import EpgQuery
    server, now = {'url': f'http://127.0.0.1:{tvheadend}', 'builtin': True}, int(time.time())
    shows = [('Atl&#233;tico Madrid - Sevilla', '', ''), ('Football', 'ATLETICO MADRID v Roma', ''),
             ('Evening', '', 'With Atl&#233;tico Madrid'), ('Weather', '', 'Rain in Madrid'), ('Be&#351;ikta&#351; - Ajax', '', '')]
    location = tmp_path / 'guide.xml'
    location.write_text('<tv><channel id="one"><display-name>One</display-name></channel>' + ''.join(
        f'<programme channel="one" start="{format_time(now + 600 + n * 900)}" stop="{format_time(now + 1500 + n * 900)}">'
        f'<title>{title}</title><sub-title>{subtitle}</sub-title><desc>{text}</desc></programme>'
        for n, (title, subtitle, text) in enumerate(shows)) + '</tv>')
    with TvhAdmin(server) as admin:
        network = admin.create_network({'networkname': 'Test', 'service_sid': 1, 'skipinitscan': True, 'bouquet': True, 'epgauto_default': True})
        admin.create_mux(network, {'enabled': 1, 'iptv_url': 'http://127.0.0.1:1/1', 'iptv_sname': 'One', 'iptv_muxname': 'One',
                                   'iptv_epgid': 'one', 'epg': 0})
        admin.map_network_bouquet(network)
        assert _until(lambda: len(admin.list_channels()) == 1)
        update_server_guide(admin, server, GuideCache(tmp_path / 'cache'), [GuideSource(str(location), 'builtin')], {})
    backend = create_backend({**server, 'name': 'Test', 'protocol': 'http'})
    query = lambda name: EpgQuery(title=server_pattern(name), fulltext=True, limit=200, ends_after=now, starts_before=now + 86400)
    found = _until(lambda: backend.query_epg(query('Atletico Madrid')))
    assert sorted(event.title for event in found) == ['Atlético Madrid - Sevilla', 'Evening', 'Football']
    assert [event.title for event in backend.query_epg(query('Besiktas'))] == ['Beşiktaş - Ajax']
    # Several leagues in one question, only in titles.
    leagues = EpgQuery(title='|'.join(server_pattern(name) for name in (*names_of(SPORT), 'Football')), limit=200,
                       ends_after=now, starts_before=now + 86400)
    assert [event.title for event in backend.query_epg(leagues)] == ['Football']
    assert [match.title for match in _found(found, 'Atletico Madrid', now=now)] == ['Atlético Madrid – Sevilla', 'ATLETICO MADRID – Roma']
