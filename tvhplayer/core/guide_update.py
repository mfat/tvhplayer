"""Read guide sources again when they are due, and look for free ones. No Qt imports.

Used for the guides this app reads itself and for those it loads into a server,
see ``epg_update`` and ``server_guide_update``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .guide_feeds import GuideCache, GuideError, GuideSource, fetch_text, find_guides, guide_countries
from .guide_policy import ALL_SERVICES, guide_country


def refresh_sources(
    cache: GuideCache,
    sources: List[GuideSource],
    force: bool = False,
    status: Callable[[str], None] = lambda _text: None,
    progress: Callable[[int, int], None] = lambda _done, _total: None,
    cancelled: Callable[[], bool] = lambda: False,
    now: Optional[float] = None,
) -> Dict[str, str]:
    """Download the sources that are due, or all with ``force``. Returns the failures by name.

    Each source is updated in place: ``tried``, ``updated`` and ``error``.
    """
    failed = {}
    for source in sources:
        if cancelled():
            break
        if not force and not source.is_due(now) and cache.summary(source.location) is not None:
            continue
        status(f'Downloading {source.label()}…')
        source.tried = time.time() if now is None else now
        try:
            cache.refresh(source.location, progress, cancelled)
        except GuideError as exc:
            source.error = str(exc)
            failed[source.label()] = source.error
            continue
        source.updated = source.tried
        source.error = ''
    return failed


@dataclass
class GuideSearch:
    """Looking for free guides for channels that have none."""

    # Countries looked at lately; nothing new is expected there.
    skip_countries: tuple = ()
    # Guides the user removed.
    skip_guides: tuple = ()
    services: tuple = ALL_SERVICES
    # Countries the user does not want.
    off_countries: tuple = ()


# A guide is a large download: not for a channel or two of many.
MIN_FOUND = 3


def search_guides(cache, server, sources, channels, assignments, choices, search, status, cancelled, find=find_guides,
                  log=lambda _text: None):
    """``(new sources, countries looked at)`` for channels without a guide.

    A site that fails raises nothing, but then no country counts as looked at.
    """
    missing = [channel for channel in channels
               if channel.uuid not in assignments and channel.uuid not in choices and not channel.broadcast]
    # Those looked at lately are left out first: the biggest ones kept the others from their turn.
    countries = guide_countries(missing, skip={*search.skip_countries, *search.off_countries})
    if not countries or not search.services:
        return [], []
    log(f"Looking for guides for {len(missing):,} channels in {', '.join(country.upper() for country in countries)}")
    known = {source.location for source in sources} | set(search.skip_guides)
    downloaded = []

    def fetch_summary(location):
        summary = cache.summary(location)
        if summary is None:
            summary = cache.refresh(location, cancelled=cancelled)
            downloaded.append(location)
        return summary

    candidates, problems = find(missing, fetch_text, fetch_summary, status=status, cancelled=cancelled,
                                 known=known, countries=countries, services=search.services)
    if cancelled():
        return [], []
    chosen = [candidate for candidate in candidates
              if candidate.recommended and candidate.matched >= min(MIN_FOUND, len(missing))]
    locations = {candidate.location for candidate in chosen}
    for candidate in candidates:
        log(f"{candidate.name}: has {candidate.matched:,} of them, {'used' if candidate.location in locations else 'not needed'}")
    for problem in problems:
        log(problem)
    without = set(countries) - {guide_country(candidate.location) for candidate in candidates}
    if without:
        log(f"No guide was found for {', '.join(sorted(code.upper() for code in without))}")
    for location in downloaded:
        if location not in locations:
            cache.forget(location)
    key = 'builtin' if server.get('builtin') else (server.get('url') or '').strip().rstrip('/')
    return [GuideSource(candidate.location, key, name=candidate.name) for candidate in chosen], [] if problems else countries
