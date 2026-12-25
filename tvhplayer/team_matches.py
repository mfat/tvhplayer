"""Asks the guide of the shown source for today's matches of the user's teams, off the UI thread."""

import time

try:
    from .core.models import EpgQuery
    from .core.teams import channel_words, like_pattern, matches, server_pattern, until_when
except ImportError:
    from core.models import EpgQuery
    from core.teams import channel_words, like_pattern, matches, server_pattern, until_when

# The guide seldom changes, and a match that ends goes without asking again.
AGAIN_SECONDS = 15 * 60
FAILED_SECONDS = 2 * 60
MOST_EVENTS = 200


class TeamMatches:
    """``host`` is the main window. ``changed`` is called when there is an answer.

    One question at a time. An answer for another source, or for teams that
    are others by now, is dropped.
    """

    def __init__(self, host, changed):
        self.host, self._changed = host, changed
        self._asked, self._again, self._waiting = None, 0.0, False
        self._found = None, []

    def _question(self):
        host = self.host
        if host._direct_source() is not None:
            listed = id(host._catalog), id(host.direct.guide)
        else:
            listed = len(host._channels or ())
        return host._channels_server, tuple(host.config['teams']), listed

    def shown(self, now):
        """Matches that are on or still to come."""
        question = self._question()
        if not question[1]:
            return []
        if question != self._asked or time.monotonic() >= self._again:
            self._ask(question, now)
        asked, found = self._found
        if asked is None or asked[:2] != question[:2]:
            return []
        return [match for match in found if match.stop > now or match.start > now]

    def _ask(self, question, now):
        host = self.host
        if self._waiting or not host._server_requests_ready():
            return
        favorites, until = question[1], until_when(now)
        source = host._direct_source()
        if source is not None:
            catalog, features = host._catalog, host.direct
            guide = features.guide
            if catalog is None or guide is None or features.catalog is not catalog:
                return
            assigned, shifts = features.assigned(), features.shifts()

            def look():
                events = guide.speaking_of(catalog.open, catalog.revision, [like_pattern(name) for name in favorites],
                                           now, until, assigned, shifts, cancelled=lambda: features.workers.closed)
                by_id = {}
                if events:
                    with catalog.open() as reader:
                        for uuid in {event.channel_uuid for event in events}:
                            by_id[uuid] = reader.channel(catalog.revision, uuid)
                return matches(events, favorites, lambda event: by_id.get(event.channel_uuid), now)

            self._begin(question)
            features.workers.apart(look, lambda found, error: self._answered(question, found, error))
            return
        if host.current_server() is None or not host._channels:
            return
        by_id = {str(channel.uuid): channel for channel in host._channels if channel is not None}

        def ask(backend):
            events = {}
            for name in favorites:
                for event in backend.query_epg(EpgQuery(title=server_pattern(name), fulltext=True, limit=MOST_EVENTS,
                                                        ends_after=now, starts_before=until)):
                    events[event.event_id or (event.channel_uuid, event.start)] = event
            return matches(events.values(), favorites, lambda event: by_id.get(str(event.channel_uuid)), now)

        self._begin(question)
        try:
            host.call_server(ask, lambda found, error: self._answered(question, found, error))
        except Exception as error:
            self._answered(question, None, error)

    def _begin(self, question):
        self._waiting, self._asked, self._again = True, question, time.monotonic() + AGAIN_SECONDS

    def _answered(self, question, found, error):
        self._waiting = False
        if self.host._closing:
            return
        if error is not None:
            print(f'Debug: Could not look for matches: {error}')
            # What was found before stays.
            self._again = time.monotonic() + FAILED_SECONDS
            return
        if question[:2] == self._question()[:2]:
            self._found = question, found
        self._changed()


def match_line(match):
    return f'{match.favorite} · {channel_words(match.channels)}'


__all__ = ['TeamMatches', 'match_line']
