"""Who plays in a program that the guide calls only by its league. No Qt imports.

A service knows when the matches of a league begin, not which channel has
them. The guide has the channel. Where just one match of the league fits the
time of the program, that is the one; where two do, neither is offered.
"""

import re
from dataclasses import dataclass, replace
from typing import List

from .teams import KNOWN, LEAGUE, TEAM, Match, _holds, _may_be_sports, plain_words, sides

FOOTBALL, BASKETBALL = 'football', 'basketball'
# A program begins up to this long before its match, or this little after.
AHEAD_SECONDS, LATE_SECONDS = 60 * 60, 10 * 60
# Shorter ones are highlights or a talk about the match.
MATCH_SECONDS = 90 * 60

# Each known league with a sport, and what else guides call it.
_LEAGUES = {
    'Premier League': (FOOTBALL, 'English Premier League'), 'FA Cup': (FOOTBALL,),
    'Championship': (FOOTBALL, 'EFL Championship', 'Sky Bet Championship'), 'Bundesliga': (FOOTBALL, '1. Bundesliga'),
    'DFB-Pokal': (FOOTBALL,), 'La Liga': (FOOTBALL, 'LaLiga', 'Spanish La Liga'), 'Copa del Rey': (FOOTBALL,),
    'Serie A': (FOOTBALL, 'Italian Serie A'), 'Coppa Italia': (FOOTBALL,), 'Ligue 1': (FOOTBALL, 'French Ligue 1'),
    'Eredivisie': (FOOTBALL,), 'Primeira Liga': (FOOTBALL, 'Liga Portugal'), 'Süper Lig': (FOOTBALL, 'Turkish Super League'),
    'Persian Gulf Pro League': (FOOTBALL, 'Iran Pro League'), 'Saudi Pro League': (FOOTBALL, 'Roshn Saudi League'),
    'MLS': (FOOTBALL, 'Major League Soccer'), 'NBA': (BASKETBALL,), 'EuroLeague': (BASKETBALL,),
    'Champions League': (FOOTBALL,), 'Europa League': (FOOTBALL,), 'Conference League': (FOOTBALL, 'Europa Conference League'),
    'Nations League': (FOOTBALL,), 'World Cup': (FOOTBALL,), 'Copa Libertadores': (FOOTBALL,), 'Copa América': (FOOTBALL,),
}
SPORT = {league: names[0] for league, names in _LEAGUES.items()}
_CALLED = {league: (league, *names[1:]) for league, names in _LEAGUES.items()}
# The longest first: "English Premier League" is not something English before a Premier League.
_NAMES = sorted(((plain_words(name), league) for league, names in _CALLED.items() for name in names), key=lambda item: -len(item[0]))
_LEAGUE_PLACE = {name: place for name, kind, place in KNOWN if kind == LEAGUE}
_TEAM_PLACE = {plain_words(name): place for name, kind, place in KNOWN if kind == TEAM}
_BASKETBALL_TEAMS = frozenset(plain_words(name) for name in (
    'Boston Celtics', 'Chicago Bulls', 'Golden State Warriors', 'Los Angeles Lakers', 'New York Knicks'))
_ELSEWHERE = frozenset(('Iran', 'Saudi Arabia', 'Brazil', 'Argentina', 'USA'))
# What may stand beside the name of the league. Any other word, as in "Scottish
# Premier League" or "Champions League Women", may make it another one.
_BESIDE = {
    FOOTBALL: frozenset('football soccer fussball futbol calcio voetbal futebol futbal uefa fifa conmebol'.split()),
    BASKETBALL: frozenset('basketball baloncesto basket'.split()),
}
_BESIDE_ANY = frozenset('live the hd uhd 4k new sport sports matchday round week'.split())
# A program with one of these is not the match itself.
_NOT_LIVE = frozenset(
    'highlights review preview magazine classic classics repeat replay rewind recorded delayed zusammenfassung wiederholung goals '
    'best stories show news talk studio documentary draft women womens frauen femenino youth legends u17 u18 u19 u20 u21 u23'.split())
_NOT_LIVE_TOLD = frozenset('highlights repeat replay recorded zusammenfassung wiederholung'.split())


@dataclass(frozen=True)
class Fixture:
    home: str
    away: str
    start: int


@dataclass(frozen=True)
class Unnamed:
    """A program that may be a match of ``league``."""

    league: str
    event: object
    channel: object


def names_of(leagues):
    """What the guide is to be searched for."""
    return [name for league in leagues for name in _CALLED[league]]


def _may_play(favorite, league):
    """Whether matches of ``league`` can be of ``favorite``. Of a name the user made up nothing is known."""
    words = plain_words(favorite)
    named = next((name for name, kind, _place in KNOWN if kind == LEAGUE and plain_words(name) == words), None)
    if named is not None:
        return named == league
    place = _TEAM_PLACE.get(words)
    if place is None:
        return True
    if (words in _BASKETBALL_TEAMS) != (SPORT[league] == BASKETBALL):
        return False
    where = _LEAGUE_PLACE[league]
    return where == place or where == 'Europe' and place not in _ELSEWHERE or where == 'South America' and place in ('Brazil', 'Argentina')


def leagues_for(favorites):
    """The leagues whose matches can be of ``favorites``."""
    return [league for league in _LEAGUES if any(_may_play(favorite, league) for favorite in favorites)]


def league_of(text):
    """The league that ``text`` names, when it says nothing else, or None."""
    words = plain_words(text)
    for name, league in _NAMES:
        for place in range(len(words) - len(name) + 1):
            if words[place:place + len(name)] == name:
                before, after = words[:place], words[place + len(name):]
                fine = _BESIDE_ANY | _BESIDE[SPORT[league]]
                # A number after it is a round or a season; before it, as in "2. Bundesliga", it is another league.
                if all(word in fine for word in before) and all(word in fine or word.isdigit() for word in after):
                    return league
                return None
    return None


def unnamed(events, leagues, channel_of, now) -> List[Unnamed]:
    """Programs that can be a match of one of ``leagues`` and do not say who plays."""
    found = []
    for event in sorted(events, key=lambda event: event.start):
        if not event.stop or event.stop <= now or event.stop - event.start < MATCH_SECONDS or not _may_be_sports(event):
            continue
        if sides(event.title) or sides(event.subtitle):
            continue
        if _NOT_LIVE.intersection(plain_words(event.title) + plain_words(event.subtitle)) or \
                _NOT_LIVE_TOLD.intersection(plain_words(event.description or event.summary)):
            continue
        league = league_of(event.title) or league_of(event.subtitle)
        channel = channel_of(event) if league in leagues else None
        if channel is not None:
            found.append(Unnamed(league, event, channel))
    return found


def when_it_begins(program):
    """The first and the last time at which a match in ``program`` can begin."""
    return program.event.start - LATE_SECONDS, program.event.stop - MATCH_SECONDS


def _without_numbers(words):
    return tuple(word for word in words if not word.isdigit()) or words


def _favorite_in(fixture, league, favorites):
    playing = [_without_numbers(plain_words(side)) for side in (fixture.home, fixture.away)]
    for favorite in favorites:
        words = plain_words(favorite)
        if _may_play(favorite, league) and (words == plain_words(league) or any(_holds(side, _without_numbers(words)) for side in playing)):
            return favorite
    return None


def named(programs, fixtures, favorites) -> List[Match]:
    """The matches that ``programs`` are. ``fixtures(league, first, last)`` is None where that is not known."""
    found = {}
    for program in programs:
        first, last = when_it_begins(program)
        fitting = fixtures(program.league, first, last)
        # Several matches in one program, or at one time: the guide does not say which.
        if fitting is None or len(fitting) != 1 or fitting[0].start > program.event.start + AHEAD_SECONDS:
            continue
        fixture, event = fitting[0], program.event
        favorite = _favorite_in(fixture, program.league, favorites)
        if favorite is None:
            continue
        match = found.get(fixture)
        if match is None:
            match = found[fixture] = Match(f'{fixture.home} – {fixture.away}', favorite, event.start, event.stop, [], event, online=True)
        if program.channel not in match.channels:
            match.channels.append(program.channel)
    return list(found.values())


def _same_sides(one, other):
    """Guides shorten names: "Man City" is not found, "Brighton" for "Brighton & Hove Albion" is."""
    ones, others = ([_without_numbers(plain_words(side)) for side in re.split(' – ', match.title)] for match in (one, other))
    alike = lambda left, right: _holds(left, right) or _holds(right, left)
    return len(ones) == len(others) == 2 and (alike(ones[0], others[0]) and alike(ones[1], others[1])
                                              or alike(ones[0], others[1]) and alike(ones[1], others[0]))


def together(guide, online) -> List[Match]:
    """Both in one list, a match once, with all its channels."""
    result = list(guide)
    for match in online:
        place = next((place for place, other in enumerate(result) if abs(other.start - match.start) <= AHEAD_SECONDS
                      and _same_sides(other, match)), None)
        if place is None:
            result.append(match)
            continue
        more = [channel for channel in match.channels if channel not in result[place].channels]
        if more:
            result[place] = replace(result[place], channels=[*result[place].channels, *more], online=True)
    return sorted(result, key=lambda match: match.start)
