"""Asks the guide of the shown source for today's matches of the user's teams, off the UI thread.

Where the guide names only the league, SportScore is asked who plays, if the user wants that.
"""

import time

try:
    from .core.fixtures import leagues_for, named, names_of, together, unnamed
    from .core.models import EpgQuery
    from .core.online_services import SPORTSCORE
    from .core.sportscore import SportScore
    from .core.teams import channel_words, like_pattern, matches, server_pattern, until_when
except ImportError:
    from core.fixtures import leagues_for, named, names_of, together, unnamed
    from core.models import EpgQuery
    from core.online_services import SPORTSCORE
    from core.sportscore import SportScore
    from core.teams import channel_words, like_pattern, matches, server_pattern, until_when

# The guide seldom changes, and a match that ends goes without asking again.
AGAIN_SECONDS = 15 * 60
FAILED_SECONDS = 2 * 60
MOST_EVENTS = 200


class TeamMatches:
    """``host`` is the main window. ``changed`` is called when there is an answer.

    One question at a time. An answer for another source, or for teams that
    are others by now, is dropped. What the guide has shows at once, and does
    not wait for the service on the internet.
    """

    def __init__(self, host, changed):
        self.host, self._changed = host, changed
        self._asked, self._again, self._waiting = None, 0.0, False
        self._found = None, []
        self.service = SportScore(stopped=lambda: not host.may_ask_online(SPORTSCORE))
        # What the service added to the guide's, for which question, and the look that waits for the one under way.
        self._online, self._looking, self._next = (None, []), False, None

    def _question(self):
        host = self.host
        if host._direct_source() is not None:
            listed = id(host._catalog), id(host.direct.guide)
        else:
            listed = len(host._channels or ())
        return host._channels_server, tuple(host.config['teams']), listed, host.may_ask_online(SPORTSCORE)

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
        if question[3] and self._online[0] == question[:2]:
            found = self._online[1]
        return [match for match in found if match.stop > now or match.start > now]

    def _ask(self, question, now):
        host = self.host
        if self._waiting or not host._server_requests_ready():
            return
        favorites, until = question[1], until_when(now)
        leagues = leagues_for(favorites) if question[3] else []
        source = host._direct_source()
        if source is not None:
            catalog, features = host._catalog, host.direct
            guide = features.guide
            if catalog is None or guide is None or features.catalog is not catalog:
                return
            assigned, shifts = features.assigned(), features.shifts()

            def look():
                def speaking_of(names, **more):
                    return guide.speaking_of(catalog.open, catalog.revision, [like_pattern(name) for name in names],
                                             now, until, assigned, shifts, cancelled=lambda: features.workers.closed, **more)

                events = speaking_of(favorites)
                # Apart, so that the many programs of a league do not crowd out the teams.
                of_leagues = speaking_of(names_of(leagues), columns=('title', 'subtitle')) if leagues else []
                by_id = {}
                if events or of_leagues:
                    with catalog.open() as reader:
                        for uuid in {event.channel_uuid for event in (*events, *of_leagues)}:
                            by_id[uuid] = reader.channel(catalog.revision, uuid)
                channel_of = lambda event: by_id.get(event.channel_uuid)
                return matches(events, favorites, channel_of, now), unnamed(of_leagues, leagues, channel_of, now)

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
            channel_of = lambda event: by_id.get(str(event.channel_uuid))
            found, of_leagues = matches(events.values(), favorites, channel_of, now), []
            if leagues:
                # One request for all, and only for titles: descriptions speak of leagues all day.
                try:
                    of_leagues = backend.query_epg(EpgQuery(title='|'.join(server_pattern(name) for name in names_of(leagues)),
                                                            limit=MOST_EVENTS, ends_after=now, starts_before=until))
                except Exception as error:
                    # The matches that the guide names are good without it.
                    print(f'Debug: Could not look for programs of leagues: {type(error).__name__}')
            return found, unnamed(of_leagues, leagues, channel_of, now)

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
            found, programs = found
            self._found = question, found
            if programs:
                self._look_up(question[:2], found, programs)
            else:
                self._online = question[:2], found
        self._changed()

    def _look_up(self, asked, found, programs):
        """Ask who plays in ``programs``. One look at a time; of those that wait only the last counts."""
        if self._looking:
            self._next = asked, found, programs
            return
        self._looking = True
        favorites = asked[1]

        def look():
            fixtures, error = self.service.read(programs)
            return named(programs, fixtures, favorites), error

        self.host.direct.workers.apart(look, lambda result, error: self._looked_up(asked, found, result, error))

    def _looked_up(self, asked, found, result, error):
        self._looking = False
        waiting, self._next = self._next, None
        if self.host._closing:
            return
        named_online, problem = result if result is not None else ([], error)
        if problem is not None:
            print(f'Debug: Could not look up who plays: {type(problem).__name__}')
        if waiting is None and asked == self._question()[:2]:
            self._online = asked, together(found, named_online)
            self._changed()
        if waiting is not None and self.host.may_ask_online(SPORTSCORE):
            self._look_up(*waiting)


def match_line(match):
    return f'{match.favorite} · {channel_words(match.channels)}'


__all__ = ['TeamMatches', 'match_line']
