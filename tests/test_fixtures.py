"""Who plays when the guide names only the league: what is asked of SportScore, what is accepted, and what shows. Never the real one."""

import io
import json
import threading
import time
from types import SimpleNamespace

import pytest
import requests

from tests.test_direct_window import tv  # noqa: F401
from tests.test_pyqt6_ui import _settle, _wait_until
from tests.test_start_screen import _rows, _watched, server  # noqa: F401
from tvhplayer.core.config import _normalize
from tvhplayer.core.fixtures import SPORT, Fixture, league_of, leagues_for, named, together, unnamed
from tvhplayer.core.models import Channel, EpgEvent
from tvhplayer.core.online_services import SERVICES, SPORTSCORE, TVMAZE, Busy, clean_services
from tvhplayer.core.sportscore import _SLUGS, FIXTURES, SportScore, read_fixtures
from tvhplayer.core.teams import Match, server_pattern

NOW = 1_800_000_000
HOUR = 3600
PREMIER = 'english-premier-league'


def _event(title, channel='one', start=NOW + HOUR, stop=0, **more):
    return EpgEvent(start=start, stop=stop or start + 2 * HOUR, title=title, channel_uuid=channel, **more)


def _channel(event):
    return Channel(uuid=event.channel_uuid, name=event.channel_uuid.title())


def _programs(*events, leagues=tuple(SPORT)):
    return unnamed(events, leagues, _channel, NOW)


def _named(events, fixtures, *favorites):
    known = lambda _league, first, last: [fixture for fixture in fixtures if first <= fixture.start <= last]
    return named(_programs(*events), known, favorites)


def _row(home, away, start, slug=PREMIER, **more):
    return {'home': home, 'away': away, 'time': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(start)),
            'status': 'upcoming', 'competition_slug': slug, **more}


# Which programs

@pytest.mark.parametrize('text, league', [
    ('Premier League', 'Premier League'), ('Live Premier League Football', 'Premier League'), ('Football: Premier League', 'Premier League'),
    ('English Premier League', 'Premier League'), ('Premier League Matchday 18', 'Premier League'), ('UEFA Champions League', 'Champions League'),
    ('UEFA Europa Conference League', 'Conference League'), ('LaLiga', 'La Liga'), ('NBA Basketball', 'NBA'), ('Bundesliga 2026/27', 'Bundesliga'),
    ('1. Bundesliga', 'Bundesliga'), ('DFB Pokal', 'DFB-Pokal'), ('Super Lig', 'Süper Lig'),
    ('2. Bundesliga', None), ('Scottish Premier League', None), ('Premier League Darts', None), ('AFC Champions League', None),
    ('NBA G League', None), ('Basketball Champions League', None), ('World Cup Skiing', None), ('NBA Football', None),
    ('Serie A Women', None), ('News', None), ('', None), (None, None),
])
def test_a_league_is_taken_only_when_nothing_makes_it_another(text, league):
    assert league_of(text) == league


def test_programs_that_are_not_the_match_are_left_alone():
    fine = _event('Premier League')
    other = [_event('Premier League Highlights'), _event('Premier League', subtitle='Review'), _event('Premier League', description='A repeat.'),
             _event('Premier League', stop=NOW + HOUR + 3000), _event('Premier League', genre=[0x10]), _event('Arsenal v Chelsea', subtitle='Premier League'),
             _event('Premier League', start=NOW - 3 * HOUR, stop=NOW - 5), EpgEvent(start=NOW, stop=0, title='Premier League', channel_uuid='one')]
    assert [program.event for program in _programs(fine, *other)] == [fine]
    assert _programs(fine, leagues=['La Liga']) == [] and unnamed([fine], list(SPORT), lambda _event: None, NOW) == []
    assert _programs(_event('Live Football', subtitle='Premier League', genre=[0x43]))[0].league == 'Premier League'


def test_only_leagues_that_the_favorites_can_play_in():
    assert leagues_for([]) == [] and leagues_for(['Premier League']) == ['Premier League']
    arsenal = leagues_for(['Arsenal'])
    assert {'Premier League', 'FA Cup', 'Champions League'} <= set(arsenal) and not {'La Liga', 'NBA', 'EuroLeague', 'Copa Libertadores'} & set(arsenal)
    assert leagues_for(['Chicago Bulls']) == ['NBA'] and 'Copa Libertadores' in leagues_for(['Flamengo'])
    # Nothing is known of a name the user made up.
    assert leagues_for(['Leeds']) == list(SPORT)


# Who plays

def test_the_one_match_that_fits_is_the_one():
    game = Fixture('Crystal Palace', 'Arsenal', NOW + HOUR + 1800)
    events = [_event('Premier League', stop=NOW + 4 * HOUR), _event('Live Premier League Football', 'two', NOW + HOUR + 900)]
    match, = _named(events, [game], 'Arsenal')
    assert (match.title, match.favorite, match.start, match.online) == ('Crystal Palace – Arsenal', 'Arsenal', NOW + HOUR, True)
    assert [channel.name for channel in match.channels] == ['One', 'Two']
    assert _named(events, [game], 'Premier League')[0].favorite == 'Premier League' and _named(events, [game], 'Chelsea') == []


def test_nothing_is_guessed():
    event, start = _event('Premier League', stop=NOW + 5 * HOUR), NOW + HOUR
    game, same, later = (Fixture('Arsenal', 'Leeds', start), Fixture('Everton', 'Hull', start), Fixture('Everton', 'Hull', start + 2 * HOUR))
    assert _named([event], [game], 'Arsenal')
    for fixtures in ([game, same], [game, later], [], [Fixture('Arsenal', 'Leeds', start - 1200)], [Fixture('Arsenal', 'Leeds', start + 4000)]):
        assert _named([event], fixtures, 'Arsenal') == []
    assert named(_programs(event), lambda *_asked: None, ['Arsenal']) == []


@pytest.mark.parametrize('favorite, side, league, plays', [
    ('Bayer Leverkusen', 'Bayer 04 Leverkusen', 'Bundesliga', True), ('Schalke 04', 'Schalke 04', 'Bundesliga', True),
    ('Bayern Munich', 'FC Bayern Munich', 'Bundesliga', True), ('Roma', 'AS Roma', 'Serie A', True), ('Real Madrid', 'Real Madrid', 'EuroLeague', False),
    ('Barcelona', 'Barcelona SC', 'Copa Libertadores', False), ('Inter Milan', 'Inter Milan', 'Champions League', True), ('Roma', 'Romania', 'World Cup', False),
])
def test_a_team_of_the_same_name_is_not_taken_for_the_favorite(favorite, side, league, plays):
    assert bool(_named([_event(league)], [Fixture(side, 'Others', NOW + HOUR)], favorite)) is plays


def test_a_match_is_listed_once():
    guide = [Match('Brighton – Arsenal', 'Arsenal', NOW + HOUR, NOW + 3 * HOUR, ['One'])]
    same = Match('Arsenal – Brighton & Hove Albion', 'Arsenal', NOW + HOUR + 900, NOW + 3 * HOUR, ['One', 'Two'], online=True)
    other = Match('Ajax – PSV', 'PSV', NOW, NOW + 2 * HOUR, ['Three'], online=True)
    first, second = together(guide, [same, other])
    assert first is other and (second.title, second.channels, second.online) == ('Brighton – Arsenal', ['One', 'Two'], True)
    # What the guide found is not changed, and needs no credit when nothing was added.
    assert guide[0].channels == ['One'] and together(guide, [Match('Brighton – Arsenal', 'x', NOW + HOUR, 0, ['One'], online=True)]) == guide


# What is asked

class _Raw(io.BytesIO):
    def read(self, size=-1, decode_content=False):
        return super().read(size)

    def release_conn(self):
        pass


class Web:
    """Stands in for requests' session. ``held`` keeps an answer back until it is set."""

    def __init__(self, rows=(), status=200, headers=None, body=None):
        self.rows, self.status, self.headers, self.body = rows, status, headers or {}, body
        self.asked, self.held, self.begun = [], None, threading.Event()

    def get(self, address, params=None, headers=None, **more):
        assert more['timeout'] and address == FIXTURES
        self.asked.append(params)
        self.agent = headers
        self.begun.set()
        if self.held is not None:
            assert self.held.wait(20)
        rows = [row for row in self.rows if row['competition_slug'] == params['competition'] and row['time'].startswith(params['date'])]
        answer = requests.Response()
        answer.status_code = self.status
        answer.headers.update(self.headers)
        answer.raw = _Raw(self.body if self.body is not None else json.dumps({'count': len(rows), 'matches': rows}).encode())
        return answer


class Clock:
    def __init__(self):
        self.now, self.waits = float(NOW), []

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def _service(web, **more):
    clock = Clock()
    return SportScore(web, clock, clock.wait, **more), clock


def test_only_the_league_and_the_day_are_sent():
    web = Web([_row('Crystal Palace', 'Arsenal', NOW + HOUR)])
    service, clock = _service(web)
    programs = _programs(_event('Premier League'), _event('Premier League', 'two'))
    fixtures, error = service.read(programs)
    assert error is None and named(programs, fixtures, ['Arsenal'])[0].title == 'Crystal Palace – Arsenal'
    assert web.asked == [{'sport': 'football', 'competition': PREMIER, 'date': '2027-01-15', 'limit': 200}] and web.agent == {'User-Agent': 'TVHplayer'}
    service.read(programs)
    assert len(web.asked) == 1
    clock.now += 3700
    service.read(programs)
    assert len(web.asked) == 2


def test_a_program_over_midnight_needs_both_days():
    midnight = (NOW // 86400 + 1) * 86400
    web = Web([_row('Chicago Bulls', 'Miami Heat', midnight, 'national-basketball-association')])
    programs = _programs(_event('NBA', start=midnight - 600, stop=midnight + 2 * HOUR))
    service, clock = _service(web)
    fixtures, error = service.read(programs)
    assert error is None and [asked['date'] for asked in web.asked] == ['2027-01-15', '2027-01-16'] and clock.waits == [1.0]
    assert named(programs, fixtures, ['Chicago Bulls'])[0].online


@pytest.mark.parametrize('body', [
    b'<html>', b'[]', b'{}', b'{"matches": [5]}', json.dumps({'matches': [_row('A', 'B', NOW, 'other')]}).encode(),
    json.dumps({'matches': [_row('A', '', NOW)]}).encode(), json.dumps({'matches': [dict(_row('A', 'B', NOW), time='soon')]}).encode(),
    json.dumps({'matches': [_row('A', 'B', NOW)] * 200}).encode(), b' ' * (2 * 1024 * 1024 + 1),
])
def test_an_answer_that_is_not_whole_says_nothing(body):
    service, _clock = _service(Web(body=body))
    fixtures, error = service.read(_programs(_event('Premier League')))
    assert isinstance(error, (ValueError, TypeError)) and fixtures('Premier League', NOW, NOW + HOUR) is None and service._kept == {}


def test_matches_that_are_not_played_do_not_count():
    rows = [_row('A', 'B', NOW, status='postponed'), _row('Athletic Club', 'C', NOW, status='live')]
    assert read_fixtures(json.dumps({'matches': rows}), PREMIER) == [Fixture('Athletic Bilbao', 'C', NOW)]


def test_when_it_asks_to_wait_or_fails_nothing_more_is_sent():
    web = Web(status=429, headers={'Retry-After': '120'})
    service, clock = _service(web)
    programs = _programs(_event('Premier League'), _event('FA Cup'))
    assert isinstance(service.read(programs)[1], Busy) and isinstance(service.read(programs)[1], Busy) and len(web.asked) == 1
    clock.now += 121
    web.status = 500
    assert isinstance(service.read(programs)[1], requests.HTTPError) and len(web.asked) == 2


def test_a_failure_keeps_what_was_read_before_it():
    web = Web([_row('Arsenal', 'Leeds', NOW + HOUR)])
    real = web.get

    def get(address, params=None, **more):
        if params['competition'] == 'fa-cup':
            raise requests.Timeout('slow')
        return real(address, params, **more)

    web.get = get
    programs = _programs(_event('Premier League'), _event('FA Cup', 'two'))
    fixtures, error = _service(web)[0].read(programs)
    assert isinstance(error, requests.Timeout) and [match.title for match in named(programs, fixtures, ['Arsenal'])] == ['Arsenal – Leeds']


def test_one_turned_off_is_left_alone_and_a_round_has_an_end():
    web, off = Web(), []
    service, _clock = _service(web, stopped=lambda: bool(web.asked) and bool(off))
    programs = _programs(*(_event(league, start=NOW + HOUR) for league in SPORT))
    assert len(programs) == len(SPORT) == len(_SLUGS)
    assert service.read(programs)[1] is None and len(web.asked) == 12
    # The rest comes in the next rounds.
    service.read(programs)
    service.read(programs)
    assert len(web.asked) == len(SPORT)
    off.append(True)
    service._kept.clear()
    assert isinstance(service.read(programs)[1], Busy) and len(web.asked) == len(SPORT)


# Settings that are kept

def test_nothing_is_asked_until_it_is_turned_on():
    config = _normalize({})
    assert config['online_recommendations'] is False and config['online_services'] == list(SERVICES) and 'look_up_shows' not in config
    for wrong in ('yes', 1, None):
        assert _normalize({'online_recommendations': wrong})['online_recommendations'] is False
    assert clean_services(['sportscore', 'other', 5]) == [SPORTSCORE] and clean_services([]) == [] and clean_services('x') == list(SERVICES)


def test_who_looked_up_shows_goes_on_with_only_that():
    config = _normalize({'look_up_shows': True})
    assert config['online_recommendations'] is True and config['online_services'] == [TVMAZE] and _normalize(dict(config)) == config
    assert _normalize({'look_up_shows': False})['online_recommendations'] is False
    # An earlier version may have left it there again.
    assert _normalize({'look_up_shows': True, 'online_recommendations': False})['online_recommendations'] is False


# On the start screen

@pytest.fixture
def games(server):  # noqa: F811
    now = int(time.time())
    window = server.window
    web = Web([_row('Crystal Palace', 'Arsenal', now + 600)])
    window.start.teams.service = SportScore(web, wait=lambda _seconds: None, stopped=lambda: not window.may_ask_online(SPORTSCORE))
    server.web, server.now = web, now
    server.leagues = [_event('Premier League', 'film', now - 600, now + 3 * HOUR)]
    server.teams = [_event('Arsenal v Porto', 'kids', now + 4 * HOUR)]

    def answer():
        """The guide's answers to all that was asked of it."""
        asked = []

        def query_epg(query):
            asked.append(query)
            return server.teams if query.fulltext else server.leagues
        while server.calls:
            request, done = server.calls.pop(0)
            done(request(SimpleNamespace(query_epg=query_epg)), None)
        return asked

    server.answer = answer
    window.set_favorite_teams(['Arsenal'])
    yield server
    if web.held is not None:
        web.held.set()


def _titles(server):  # noqa: F811
    return [title for title, _line in _rows(server.screen)]


def _links(server):  # noqa: F811
    from PyQt6.QtWidgets import QPushButton
    return [button for button in server.screen.findChildren(QPushButton) if button.text() == 'Powered by SportScore' and button.isVisible()]


def test_who_plays_is_shown_with_a_link_once_it_is_turned_on(games, monkeypatch):
    from tvhplayer import start_screen
    window = games.window
    _watched(games, 'news')
    assert [query.fulltext for query in games.answer()] == [True]
    _settle(games.app)
    assert games.web.asked == [] and 'Arsenal – Porto' in _titles(games) and _links(games) == []
    dialog = window.show_settings()
    dialog.show_page('Content')
    assert not dialog.online_check.isChecked() and not dialog.service_checks[SPORTSCORE].isEnabled()
    dialog.online_check.click()
    assert dialog.service_checks[SPORTSCORE].isEnabled() and dialog.service_checks[SPORTSCORE].isChecked()
    asked = games.answer()
    assert [bool(query.fulltext) for query in asked] == [True, False] and server_pattern('Premier League') in asked[1].title.split('|')
    assert server_pattern('Eredivisie') not in asked[1].title.split('|')
    _wait_until(games.app, lambda: 'Crystal Palace – Arsenal' in _titles(games), 'the match')
    assert _rows(games.screen)[0] == ('Crystal Palace – Arsenal', 'Arsenal · Film') and 'Arsenal' not in str(games.web.asked)
    opened = []
    monkeypatch.setattr(start_screen.QDesktopServices, 'openUrl', lambda address: opened.append(address.toString()))
    link, = _links(games)
    link.click()
    assert opened == ['https://sportscore.com/']
    count = len(games.web.asked)
    # Off by itself: its match and the link go at once, and the guide's stay.
    dialog.service_checks[SPORTSCORE].click()
    assert window.config['online_services'] == [TVMAZE] and _links(games) == []
    assert 'Crystal Palace – Arsenal' not in _titles(games) and 'Arsenal – Porto' in _titles(games)
    games.answer()
    _settle(games.app)
    assert len(games.web.asked) == count


def test_the_guides_matches_do_not_wait_for_the_service(games):
    window, games.web.held = games.window, threading.Event()
    window.set_online_recommendations(True)
    _watched(games, 'news')
    games.answer()
    assert games.web.begun.wait(10)
    assert 'Arsenal – Porto' in _titles(games) and _links(games) == []
    games.web.held.set()
    _wait_until(games.app, lambda: 'Crystal Palace – Arsenal' in _titles(games), 'the match')


@pytest.mark.parametrize('change', ['off', 'service', 'teams'])
def test_an_answer_that_is_no_longer_wanted(games, change):
    window, games.web.held = games.window, threading.Event()
    window.set_online_recommendations(True)
    _watched(games, 'news')
    games.answer()
    assert games.web.begun.wait(10)
    if change == 'off':
        window.set_online_recommendations(False)
    elif change == 'service':
        window.set_online_service_chosen(SPORTSCORE, False)
    else:
        games.teams, games.leagues = [], []
        window.set_favorite_teams(['Ajax'])
    games.web.held.set()
    _wait_until(games.app, lambda: not window.start.teams._looking, 'the answer')
    games.answer()
    assert 'Crystal Palace – Arsenal' not in _titles(games) and _links(games) == []


def test_of_looks_that_wait_only_the_last_is_made(games):
    window, games.web.held = games.window, threading.Event()
    window.set_online_recommendations(True)
    _watched(games, 'news')
    games.answer()
    assert games.web.begun.wait(10)
    for names in (['Chelsea'], ['Crystal Palace']):
        window.set_favorite_teams(names)
        games.answer()
    games.web.held.set()
    _wait_until(games.app, lambda: ('Crystal Palace – Arsenal', 'Crystal Palace · Film') in _rows(games.screen), 'the match')
    assert window.start.teams._next is None and len(games.web.asked) == len({str(asked) for asked in games.web.asked})


def test_a_service_that_is_down_leaves_the_guides_matches(games):
    games.web.status = 503
    games.window.set_online_recommendations(True)
    _watched(games, 'news')
    games.answer()
    _wait_until(games.app, lambda: games.web.asked and not games.window.start.teams._looking, 'the failure')
    assert 'Arsenal – Porto' in _titles(games) and _links(games) == [] and games.calls == []


def test_a_server_that_cannot_answer_about_leagues_still_gives_the_teams(games):
    games.window.set_online_recommendations(True)
    _watched(games, 'news')
    request, done = games.calls.pop()

    def query_epg(query):
        if not query.fulltext:
            raise OSError('no')
        return games.teams

    done(request(SimpleNamespace(query_epg=query_epg)), None)
    assert 'Arsenal – Porto' in _titles(games) and games.web.asked == []


def test_closing_while_the_service_is_asked(games):
    window, games.web.held = games.window, threading.Event()
    window.set_online_recommendations(True)
    _watched(games, 'news')
    games.answer()
    assert games.web.begun.wait(10)
    count = len(games.web.asked)
    window.close()
    games.web.held.set()
    _settle(games.app)
    assert window.may_ask_online(SPORTSCORE) is False and len(games.web.asked) == count


def test_who_plays_with_a_playlists_guide(tv):  # noqa: F811
    now = tv.now
    stamp = lambda when: time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(when))
    show = lambda name, title, more='': (f'<programme channel="{name}" start="{stamp(now + 1800)}" stop="{stamp(now + 1800 + 2 * HOUR)}">'
                                         f'<title>{title}</title>{more}</programme>')
    tv.xml.write_text('<tv>' + ''.join(f'<channel id="{name}"><display-name>{name}</display-name></channel>' for name in 'abc')
                      + show('a', 'Premier League Football') + show('b', 'Live Sport', '<sub-title>Premier League</sub-title>')
                      + show('c', 'Quiz', '<desc>Premier League questions</desc>') + '</tv>')
    tv.add()
    window = tv.window
    web = Web([_row('Crystal Palace', 'Arsenal', now + 1800)])
    window.start.teams.service = SportScore(web, wait=lambda _seconds: None)
    window.resize(1180, 680)
    window.show()
    window.set_online_recommendations(True)
    window.set_favorite_teams(['Arsenal'])
    window.config['recent_channels'] = {window._channels_server: [str(tv.channel(0).uuid)]}
    wanted = ('Crystal Palace – Arsenal', 'Arsenal · TV A and TV B')
    tv.until(lambda: (window.start.refresh(), wanted in _rows(window.idle_splash))[1], 'the match')


def test_about_names_sportscore():
    from PyQt6.QtWidgets import QLabel
    from tvhplayer.about_dialog import AboutDialog
    dialog = AboutDialog('1', '', 'mpv')
    assert any('https://sportscore.com/' in label.text() for label in dialog.findChildren(QLabel))
