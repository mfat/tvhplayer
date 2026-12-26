"""Which show, season and episode a playlist's episode name stands for. No Qt imports.

A playlist names an episode in one line, ``North Bay S02 E03`` or ``North Bay 2x03 - Drift``,
and says nothing else about the show. Only these two forms are read, and only of an entry
already known to be an episode. A name that fits neither stays an episode without a show.
"""

import re
import unicodedata
from typing import NamedTuple, Optional

# Longer names are not searched: a line of a broken list can be megabytes.
MAX_NAME = 300
# Numbers no show has, so that a year or a resolution is not taken for an episode.
MAX_SEASON, MAX_EPISODE = 199, 9999
_SPACE = re.compile(r'\s+')
_BETWEEN = r'[\s._\-–—:|]*'
# The show, then S02E03 or S02 E03, then what is left as the episode's own title.
_S_E = re.compile(
    r'^(?P<show>.+?)' + _BETWEEN + r'(?<![A-Za-z0-9])S(?P<season>\d{1,3})[\s._-]{0,3}E(?P<episode>\d{1,4})(?![0-9])'
    + _BETWEEN + r'(?P<title>.*)$', re.IGNORECASE | re.DOTALL)
# The show, then 2x03.
_X = re.compile(
    r'^(?P<show>.+?)' + _BETWEEN + r'(?<![A-Za-z0-9])(?P<season>\d{1,2})x(?P<episode>\d{2,3})(?![0-9A-Za-z])'
    + _BETWEEN + r'(?P<title>.*)$', re.IGNORECASE | re.DOTALL)


class Episode(NamedTuple):
    """``show`` as the playlist wrote it, ``key`` to tell shows apart, and the episode's own title or ''."""

    show: str
    key: str
    season: int
    episode: int
    title: str


def show_key(name: str) -> str:
    """The same for names that differ only in case and spacing. A year, language or edition keeps shows apart."""
    return unicodedata.normalize('NFC', _SPACE.sub(' ', name).strip().casefold())


def read_episode(name: str) -> Optional[Episode]:
    """The show and numbers in an episode's name, or None when it has neither form."""
    text = _SPACE.sub(' ', (name or '')[:MAX_NAME]).strip()
    for pattern in (_S_E, _X):
        found = pattern.match(text)
        if not found:
            continue
        show = found.group('show').strip(' ._-–—:|')
        season, episode = int(found.group('season')), int(found.group('episode'))
        if not show or season > MAX_SEASON or episode > MAX_EPISODE:
            continue
        return Episode(show, show_key(show), season, episode, found.group('title').strip(' ._-–—:|'))
    return None


_YEAR = re.compile(r'[\(\[]((?:19|20)\d{2})[\)\]]\s*$')


def year_of(name: str) -> int:
    """The year in brackets at the end of a title, or 0."""
    found = _YEAR.search((name or '')[:MAX_NAME].strip())
    return int(found.group(1)) if found else 0
