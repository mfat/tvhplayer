"""Matches of favorite teams and leagues, found in the TV guide. No Qt imports.

A program is a match when its title or subtitle names two sides. A program
that only speaks of a team, such as a trip to Barcelona, is not one, and one
that does not name both sides is left out rather than guessed at.
"""

import re
import time
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import List

MOST_FAVORITES = 30
# Matches called the same that begin this close are one match on several channels.
SAME_SECONDS = 15 * 60
# What the guide calls Sports: the first half of a DVB content type.
SPORTS = 4
TEAM, LEAGUE = 'Team', 'League'

_KNOWN = {
    LEAGUE: {
        'England': ('Premier League', 'FA Cup', 'Championship'), 'Germany': ('Bundesliga', 'DFB-Pokal'),
        'Spain': ('La Liga', 'Copa del Rey'), 'Italy': ('Serie A', 'Coppa Italia'), 'France': ('Ligue 1',),
        'Netherlands': ('Eredivisie',), 'Portugal': ('Primeira Liga',), 'Turkey': ('Süper Lig',),
        'Iran': ('Persian Gulf Pro League',), 'Saudi Arabia': ('Saudi Pro League',), 'USA': ('MLS', 'NBA', 'NFL', 'NHL', 'MLB'),
        'Europe': ('Champions League', 'Europa League', 'Conference League', 'EuroLeague', 'Nations League'),
        'World': ('World Cup',), 'South America': ('Copa Libertadores', 'Copa América'),
    },
    TEAM: {
        'England': ('Arsenal', 'Aston Villa', 'Chelsea', 'Everton', 'Liverpool', 'Manchester City', 'Manchester United',
                    'Newcastle United', 'Tottenham Hotspur', 'West Ham United'),
        'Spain': ('Athletic Bilbao', 'Atlético Madrid', 'Barcelona', 'Real Betis', 'Real Madrid', 'Real Sociedad', 'Sevilla', 'Valencia'),
        'Germany': ('Bayer Leverkusen', 'Bayern Munich', 'Borussia Dortmund', 'Eintracht Frankfurt', 'RB Leipzig', 'Schalke 04'),
        'Italy': ('AC Milan', 'Atalanta', 'Fiorentina', 'Inter Milan', 'Juventus', 'Lazio', 'Napoli', 'Roma'),
        'France': ('Lyon', 'Marseille', 'Monaco', 'Paris Saint-Germain'), 'Netherlands': ('Ajax', 'Feyenoord', 'PSV'),
        'Portugal': ('Benfica', 'Porto', 'Sporting CP'), 'Turkey': ('Beşiktaş', 'Fenerbahçe', 'Galatasaray'),
        'Scotland': ('Celtic', 'Rangers'), 'Iran': ('Esteghlal', 'Persepolis', 'Sepahan', 'Tractor'),
        'Saudi Arabia': ('Al Ahli', 'Al Hilal', 'Al Ittihad', 'Al Nassr'), 'Brazil': ('Corinthians', 'Flamengo', 'Palmeiras'),
        'Argentina': ('Boca Juniors', 'River Plate'),
        'USA': ('Boston Celtics', 'Chicago Bulls', 'Dallas Cowboys', 'Golden State Warriors', 'Inter Miami',
                'Kansas City Chiefs', 'Los Angeles Lakers', 'New York Knicks', 'New York Yankees'),
    },
}
KNOWN = [(name, kind, place) for kind, places in _KNOWN.items() for place, names in places.items() for name in names]

_SAME_LETTERS = str.maketrans({'ø': 'o', 'ł': 'l', 'đ': 'd', 'ı': 'i', 'æ': 'ae', 'œ': 'oe', 'ي': 'ی', 'ك': 'ک'})
# A dash needs room around it: many names have one.
_BETWEEN = re.compile(r'\s+(?:[-–—]|vs?\.?|gegen|contra)\s+', re.IGNORECASE)
_SAID = re.compile(r'\s(?:vs?\.?|gegen|contra)\s', re.IGNORECASE)
_AFTER = re.compile(r'\s*(?:[(\[|,;/•·]|(?<=\w{3})\.\s|:\s|\s[-–—]\s).*$', re.DOTALL)
# Sides are names. A title with one of these after its dash is about something else.
_NOT_A_SIDE = frozenset(
    'a an the of and in on at with episode season part series documentary guide story history travel special live highlights '
    'review preview news show magazine der das und mit folge staffel y con episodio et du'.split())


@lru_cache(maxsize=16384)
def plain_words(text):
    """The words of ``text`` without case and accents."""
    text = unicodedata.normalize('NFKD', text or '').casefold().translate(_SAME_LETTERS)
    text = ''.join(char for char in text if not unicodedata.combining(char))
    return tuple(re.findall(r'\w+', text))


def _holds(words, name):
    size = len(name)
    return bool(size) and any(words[place:place + size] == name for place in range(len(words) - size + 1))


def clean_favorites(raw):
    """The names the user typed, each once, as saved in the config."""
    kept = {}
    for name in raw if isinstance(raw, list) else []:
        if isinstance(name, str) and plain_words(name):
            kept.setdefault(plain_words(name), ' '.join(name.split())[:60])
    return list(kept.values())[:MOST_FAVORITES]


def find_known(text, favorites=(), most=4):
    """``(name, what it is)`` for a name being typed. Any other name can be added too."""
    wanted, taken = ' '.join(plain_words(text)), {plain_words(name) for name in favorites}
    if not wanted:
        return []
    found = [(name, f'{kind} · {place}') for name, kind, place in KNOWN
             if wanted in ' '.join(plain_words(name)) and plain_words(name) not in taken]
    found.sort(key=lambda item: not ' '.join(plain_words(item[0])).startswith(wanted))
    exact = any(plain_words(name) == plain_words(text) for name, _kind, _place in KNOWN) or plain_words(text) in taken
    return found[:most] + ([] if exact else [(' '.join(text.split()), 'Finds this name in the guide')])


@lru_cache(maxsize=1024)
def _is_league(text):
    words = plain_words(text)
    return any(words[:len(name)] == name for name in (plain_words(name) for name, kind, _place in KNOWN if kind == LEAGUE))


def sides(text):
    """The two sides that ``text`` names, or None."""
    parts = _BETWEEN.split(text or '')
    if len(parts) < 2:
        return None
    # "Football: Real Madrid - Barcelona (live)", "La Liga - Real Madrid v Barcelona"
    said = list(_SAID.finditer(text))
    if len(said) == 1:
        left, right = text[:said[0].start()], text[said[0].end():]
        left = re.split(r'\s[-–—]\s', left)[-1]
    elif len(parts) == 2:
        left, right = parts
    elif len(parts) == 3 and _is_league(parts[0]):
        left, right = parts[1:]
    elif len(parts) == 3 and _is_league(parts[2]):
        left, right = parts[:2]
    else:
        return None
    left = re.split(r':\s|\||,\s', left)[-1].strip()
    right = _AFTER.sub('', right.strip())
    for side in (left, right):
        words = plain_words(side)
        if not 1 <= len(words) <= 5 or _NOT_A_SIDE.intersection(words) or not any(word[:1].isalpha() for word in words):
            return None
    return left, right


def _may_be_sports(event):
    """False when the guide says that the program is something else. Many guides say nothing."""
    kinds = [kind >> 4 if kind > 15 else kind for kind in event.genre or () if isinstance(kind, int) and kind]
    return not kinds or SPORTS in kinds


@dataclass
class Match:
    title: str
    favorite: str
    start: int
    stop: int
    channels: List[object]
    event: object = None
    # Whether a service on the internet was needed for it, which then has to be named.
    online: bool = False


def match_of(event, favorites):
    """``(the two sides, the favorite it is of)`` when the program is a match of one, or None."""
    text = next((text for text in (event.title, event.subtitle) if sides(text)), None)
    if text is None or not _may_be_sports(event) and not _SAID.search(text):
        # "Barcelona - Porto" can be a cruise; "Barcelona v Porto" is not.
        return None
    found = sides(text)
    playing = [plain_words(side) for side in found]
    texts = [plain_words(text) for text in (event.title, event.subtitle, event.description or event.summary)]
    teams = {plain_words(name) for name, kind, _place in KNOWN if kind == TEAM}
    for favorite in favorites:
        name = plain_words(favorite)
        plays = any(_holds(side, name) for side in playing)
        # A team that is only spoken of does not play. A league is seldom in the title.
        if plays or name not in teams and any(_holds(text, name) for text in texts):
            return found, favorite
    return None


def matches(events, favorites, channel_of, now) -> List[Match]:
    """Matches in ``events`` that are not over, the first to begin first. ``channel_of(event)`` is None for one to leave out."""
    found, places = [], {}
    for event in sorted(events, key=lambda event: event.start):
        if event.stop and event.stop <= now or not event.stop and event.start < now:
            continue
        named, channel = match_of(event, favorites), channel_of(event)
        if named is None or channel is None:
            continue
        (left, right), favorite = named
        key = frozenset((plain_words(left), plain_words(right)))
        match = next((match for match in places.get(key, ()) if abs(match.start - event.start) <= SAME_SECONDS), None)
        if match is None:
            match = Match(f'{left} – {right}', favorite, event.start, event.stop, [], event)
            places.setdefault(key, []).append(match)
            found.append(match)
        if channel not in match.channels:
            match.channels.append(channel)
    return found


def is_program_of(event, match):
    """Whether ``event``, on one of the channels of ``match``, is that match and not what comes before or after it."""
    if abs(event.start - match.start) > SAME_SECONDS:
        return False
    found = next((named for named in map(sides, (event.title, event.subtitle)) if named), None)
    if found is None:
        # The guide has only the league.
        return bool(match.online) and event.start == match.start
    return {plain_words(side) for side in found} == {plain_words(side) for side in match.title.split(' – ')}


def until_when(now):
    """The end of today, or of this evening's late matches."""
    day = time.localtime(now)
    midnight = int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday + 1, 0, 0, 0, 0, 0, -1)))
    return max(midnight, int(now) + 6 * 3600)


def channel_words(channels, most=3):
    names = list(dict.fromkeys(channel.name for channel in channels))
    if len(names) > most:
        names = [*names[:most - 1], f'{len(names) - most + 1} more']
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# Rough patterns to ask a guide with. What they find is looked at with match_of.

_CAN_HAVE_ACCENT = frozenset('aeiouycnsz')


def _loose(name, letter):
    """The words of ``name`` with ``letter`` where an accent may be. A short word would then fit nearly anything."""
    return [''.join(letter if char in _CAN_HAVE_ACCENT or not char.isascii() else char for char in word)
            if len(word) > 4 or not word.isascii() else word for word in plain_words(name)]


def server_pattern(name):
    """For Tvheadend, whose patterns know nothing of accents: such a letter may be one byte or two."""
    return '..?.?'.join(_loose(name, '..?'))


def like_pattern(name):
    """For SQL's LIKE, where ``_`` is any letter."""
    return '%' + '_%'.join(_loose(name, '_')) + '%'
