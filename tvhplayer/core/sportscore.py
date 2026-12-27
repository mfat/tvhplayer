"""When the matches of a league begin, from SportScore. No Qt imports.

Only leagues and days are asked for, never a team. The terms allow about
10,000 requests a day, and ask for a visible link wherever the data is shown:
https://sportscore.com/developers/terms/
"""

import json
import time
from datetime import datetime, timezone

import requests

from .fixtures import SPORT, Fixture, when_it_begins
from .online_services import PoliteService
from .proxy import configure_session

SITE = 'https://sportscore.com/'
CREDIT = 'Powered by SportScore'
FIXTURES = SITE + 'api/v1/fixtures/'
KEPT_SECONDS = 60 * 60
# As many as one answer can have. One that is full may lack some.
MOST = 200
MOST_BYTES = 2 * 1024 * 1024
# In one round. The rest is asked for in the next.
MOST_REQUESTS = 12
MOST_KEPT = 200

_SLUGS = {
    'Premier League': 'english-premier-league', 'FA Cup': 'fa-cup', 'Championship': 'english-football-league-championship',
    'Bundesliga': 'bundesliga', 'DFB-Pokal': 'dfb-pokal', 'La Liga': 'spanish-la-liga', 'Copa del Rey': 'copa-del-rey',
    'Serie A': 'italian-serie-a', 'Coppa Italia': 'coppa-italia', 'Ligue 1': 'french-ligue-1', 'Eredivisie': 'netherlands-eredivisie',
    # Spelled like this there.
    'Primeira Liga': 'portuguese-primeria-liga',
    'Süper Lig': 'turkish-super-league', 'Persian Gulf Pro League': 'iran-pro-league', 'Saudi Pro League': 'saudi-professional-league',
    'MLS': 'united-states-major-league-soccer', 'NBA': 'national-basketball-association', 'EuroLeague': 'euroleague',
    'Champions League': 'uefa-champions-league', 'Europa League': 'uefa-europa-league', 'Conference League': 'uefa-europa-conference-league',
    'Nations League': 'uefa-nations-league', 'World Cup': 'fifa-world-cup', 'Copa Libertadores': 'conmebol-copa-libertadores',
    'Copa América': 'conmebol-copa-america',
}
_NOT_PLAYED = frozenset(('postponed', 'cancelled', 'abandoned', 'interrupted'))
# Known here by another name than in the app's list of teams.
_CALLED = {'Athletic Club': 'Athletic Bilbao'}


def read_fixtures(data, slug):
    """The matches in an answer. Raises ValueError for one that is not whole."""
    answer = json.loads(data)
    rows = answer.get('matches') if isinstance(answer, dict) else None
    if not isinstance(rows, list) or len(rows) >= MOST:
        raise ValueError('Not a whole list of matches')
    found = []
    for row in rows:
        if not isinstance(row, dict) or row.get('competition_slug') != slug:
            # Without the filter this would be every league's.
            raise ValueError('Not the matches of this league')
        home, away, start = row.get('home'), row.get('away'), row.get('time')
        if not all(isinstance(text, str) and text.strip() for text in (home, away, start)):
            raise ValueError('A match without sides or time')
        when = datetime.fromisoformat(start.replace('Z', '+00:00'))
        if row.get('status') not in _NOT_PLAYED:
            home, away = (' '.join(name.split())[:80] for name in (home, away))
            found.append(Fixture(_CALLED.get(home, home), _CALLED.get(away, away),
                                 int((when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp())))
    return found


def _days(first, last):
    """The days in UTC from one time to another."""
    return [time.strftime('%Y-%m-%d', time.gmtime(day * 86400)) for day in range(int(first) // 86400, int(last) // 86400 + 1)]


class SportScore:
    """``read`` blocks, for a worker; one runs at a time. What was read is kept for an hour, in memory."""

    def __init__(self, session=None, clock=time.time, wait=time.sleep, stopped=lambda: False):
        self._session, self._clock = session, clock
        self._service = PoliteService('SportScore', MOST_BYTES, clock, wait, stopped)
        self._kept = {}

    def read(self, programs):
        """``(fixtures, error)``: ``fixtures(league, first, last)`` for ``named``, and what went wrong, or None.

        After a failure nothing more is asked, and what is known by then still counts.
        """
        now = self._clock()
        self._kept = {key: kept for key, kept in self._kept.items() if 0 <= now - kept[0] < KEPT_SECONDS}
        wanted = dict.fromkeys((program.league, day) for program in programs for day in _days(*when_it_begins(program)))
        missing = [key for key in wanted if key not in self._kept][:MOST_REQUESTS]
        error, session = None, self._session
        if missing:
            if session is None:
                session = requests.Session()
                configure_session(session, FIXTURES)
            try:
                for league, day in missing:
                    slug = _SLUGS[league]
                    data = self._service.get(session, FIXTURES, {'sport': SPORT[league], 'competition': slug, 'date': day, 'limit': MOST})
                    self._kept[league, day] = self._clock(), read_fixtures(data, slug)
            except Exception as problem:
                error = problem
            finally:
                if self._session is None:
                    session.close()
        known = dict(list(self._kept.items())[-MOST_KEPT:])

        def fixtures(league, first, last):
            days = [known.get((league, day)) for day in _days(first, last)]
            if any(day is None for day in days):
                return None
            # A match at midnight is in the lists of both days.
            return list(dict.fromkeys(fixture for _when, day in days for fixture in day if first <= fixture.start <= last))

        return fixtures, error
