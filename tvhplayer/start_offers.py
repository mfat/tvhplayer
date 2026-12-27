"""What the start screen offers, gathered from the main window: its channels, guide and recordings."""

import time
from collections import OrderedDict
from dataclasses import dataclass, replace

import requests
from PyQt6.QtCore import QObject, QSize, Qt
from PyQt6.QtGui import QImage, QPixmap

try:
    from .core import recording_rows
    from .core.backdrops import pick
    from .core.channel_edit import favourites_tag
    from .core.channel_info import channel_key, channels_in_tag
    from .core.config import default_cache_dir
    from .core.media_continue import continue_watching
    from .core.online_services import TVMAZE
    from .core.playlist import MOVIE
    from .core.source_session import Capability
    from .core.proxy import configure_session
    from .core.sportscore import CREDIT, SITE
    from .core.teams import channel_words, is_program_of
    from .core.suggestions import (
        FAVORITES, GROUP, MOST_OF_GROUP, RECENTS, Liked, Show, clean_dismissed, clean_hidden, is_on, left_words, show_name,
        starts_words, suggest,
    )
    from .core.urls import http_auth
    from .show_lookup import ShowLookup
    from .start_screen import Card, StartState, Words
    from .team_matches import TeamMatches, match_line
    from .media_view import episode_place, joined, length_text
except ImportError:
    from core import recording_rows
    from core.backdrops import pick
    from core.channel_edit import favourites_tag
    from core.channel_info import channel_key, channels_in_tag
    from core.config import default_cache_dir
    from core.media_continue import continue_watching
    from core.online_services import TVMAZE
    from core.playlist import MOVIE
    from core.source_session import Capability
    from core.proxy import configure_session
    from core.sportscore import CREDIT, SITE
    from core.teams import channel_words, is_program_of
    from core.suggestions import (
        FAVORITES, GROUP, MOST_OF_GROUP, RECENTS, Liked, Show, clean_dismissed, clean_hidden, is_on, left_words, show_name,
        starts_words, suggest,
    )
    from core.urls import http_auth
    from show_lookup import ShowLookup
    from start_screen import Card, StartState, Words
    from team_matches import TeamMatches, match_line
    from media_view import episode_place, joined, length_text

PLAYLIST_SECONDS = 60
# Movies and episodes to go on with, on the start screen.
MOST_CONTINUED = 3


@dataclass(frozen=True)
class Continued(Show):
    """A movie or an episode to go on with, among the rows of the start screen. It is on no channel."""

    # The source it is from, the item, and where it was left.
    source: str = ''
    item: object = None
    position: float = 0.0
    duration: float = 0.0
MOST_MATCHES = 3
# Logos that were asked for and are not here yet. More than this and they are asked for again.
MOST_LOGOS_WANTED = 200
ON_NOW, COMING_UP = 'On now', 'Coming up'
PICTURE_SIZE = QSize(288, 162)
MOST_PICTURE_BYTES = 6 * 1024 * 1024
KEPT_PICTURES = 40


def read_picture(url, auth=None):
    """The picture at ``url`` cut to the shape of the start screen's, or None. Blocks."""
    session = requests.Session()
    configure_session(session, url)
    try:
        with session.get(url, auth=auth, timeout=(5, 10), stream=True) as answer:
            if answer.status_code != 200:
                return None
            data = answer.raw.read(MOST_PICTURE_BYTES + 1, decode_content=True)
    finally:
        session.close()
    if len(data) > MOST_PICTURE_BYTES:
        return None
    image = QImage.fromData(data)
    if image.isNull():
        return None
    image = image.scaled(PICTURE_SIZE, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    left, top = (image.width() - PICTURE_SIZE.width()) // 2, (image.height() - PICTURE_SIZE.height()) // 2
    return image.copy(left, top, PICTURE_SIZE.width(), PICTURE_SIZE.height())


def without_matches(liked, matches):
    """``liked`` without the programs that are one of ``matches``, which has the channel among its own."""
    on_channel = {}
    for match in matches:
        for channel in match.channels:
            on_channel.setdefault(channel_key(channel), []).append(match)

    def other(event, there):
        return None if event is not None and any(is_program_of(event, match) for match in there) else event

    return [replace(item, now=other(item.now, there), next=other(item.next, there)) if there else item
            for item, there in ((item, on_channel.get(channel_key(item.channel))) for item in liked)]


class StartOffers(QObject):
    """``window`` is the main window.

    A server's channels and what they show are in memory. A playlist's are
    read off the UI thread, only those that are asked for, once a minute, and
    an answer for another playlist is dropped.
    """

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        # ``(source key, rows)`` of what can be gone on with, and how often it was looked for.
        self._continued, self._continued_asked = (None, []), 0
        # Those the user took off the start screen, until the app is started again.
        self._continued_dropped = set()
        self.broken = None
        self.teams = TeamMatches(window, self.refresh)
        self.shows = ShowLookup(window.direct.workers, default_cache_dir() / 'shows', self.refresh,
                                stopped=lambda: not window.may_ask_online(TVMAZE))
        self._server = self._members = None, {}
        self._playlist = None, {}, {}, {}
        self._reading, self._read_at, self._wanted = False, 0.0, None
        self._pictures = OrderedDict()
        self._picture_wanted = set()
        self._logo_wanted = set()
        # The background of this run, once it was asked for: a random one stays until another is chosen.
        self._backdrop = None

    # For the screen

    def show_video_context_menu(self, position):
        self.window.show_video_context_menu(position)

    def toggle_fullscreen(self):
        self.window.toggle_fullscreen()

    def show_suggestion_settings(self):
        self.window.show_settings().show_page('Content')

    def backdrop(self):
        """``(the background behind what is offered, whether it moves)``."""
        if self._backdrop is None:
            self._backdrop = pick(self.window.config['start_background'])
        return self._backdrop, self.window.config['start_background_moves']

    def choose_backdrop(self):
        """After Settings changed it: Random picks anew."""
        self._backdrop = None
        self.refresh()

    def logo(self, channel):
        """The channel's logo once it is here, else None.

        It is asked for off this thread, as the channel list does, and once there is a server to ask only once.
        """
        window = self.window
        if channel is None or not window.channel_options['logos']:
            return None
        reference = window.channel_logo_reference(channel)
        if not reference:
            return None
        pixmap = window._logo_pixmaps.get(reference)
        wanted = window._channels_server, reference
        if pixmap is not None:
            self._logo_wanted.discard(wanted)
        elif wanted not in self._logo_wanted:
            backend = None if reference.startswith('picon:') else window._logo_backend()
            if backend is not None:
                # Without one only the logos kept on disk are looked at, and the loader knows which it looked for.
                if len(self._logo_wanted) >= MOST_LOGOS_WANTED:
                    self._logo_wanted.clear()
                self._logo_wanted.add(wanted)
            try:
                window._logo_for(reference, backend)
            except Exception as error:
                print(f'Debug: Could not ask for the logo of a channel: {type(error).__name__}')
        return pixmap

    def has_reminder(self, show):
        return self.window.reminders.has(self.window._channels_server, channel_key(show.channel), show.title, show.start)

    def toggle_reminder(self, show):
        self.window.reminders.toggle(self.window._channels_server, channel_key(show.channel), show.channel.name,
                                     show.title, show.start, show.stop)
        self.refresh()

    def watch_suggested(self, show):
        if isinstance(show, Continued):
            self.window.play_media(show.source, show.item, show.position)
            return
        self.window.play_channel_by_data(show.channel)

    # Movies and episodes to go on with

    def read_continued(self):
        """Find what can be gone on with in the selected source, off this thread, then show it."""
        window = self.window
        key = window._channels_server
        saved = window.sources.find(key) if key is not None else None
        if saved is None or not saved.info.supports(Capability.ON_DEMAND) or window._closing:
            if self._continued[1]:
                self._continued = (None, [])
                self.refresh()
            return
        source, state, source_id = saved.apart(), window.direct.media_state, saved.entry.state_id
        self._continued_asked += 1
        asked = self._continued_asked

        def read():
            session = source.open()
            try:
                rows = []
                for entry in continue_watching(session, state, source_id, limit=MOST_CONTINUED * 2):
                    item = entry.item
                    if entry.unopened or not item.plays:
                        # Its episodes are listed once the show is opened; nothing is asked of a provider for this.
                        continue
                    if item.kind == MOVIE:
                        line = joined('Movie', item.year or '')
                    else:
                        show = session.media_item(item.section, item.show) if item.show else None
                        line = joined(show.name if show is not None else '', episode_place(item))
                    title = item.title if item.title else item.name
                    rows.append(Continued(title, line, None, 0, 0, None, source=key, item=item, position=entry.position,
                                          duration=entry.duration or float(item.runtime or 0)))
                return rows[:MOST_CONTINUED]
            finally:
                session.close()

        def done(rows, error):
            # Another source is shown by now, or a newer look is on its way.
            if asked != self._continued_asked or window._channels_server != key:
                return
            self._continued = (key, rows if error is None else [])
            self.refresh()

        window.direct.workers.apart(read, done)

    # Shows the user does not want to see here

    def _unwanted(self):
        config = self.window.config
        hidden, dismissed = set(config['hidden_shows']), {tuple(item) for item in config['dismissed_shows']}

        def unwanted(show):
            name = show_name(show.title)
            return name in hidden or (name, show.start) in dismissed
        return unwanted

    def _put_away(self, shows):
        config = self.window.config
        config['dismissed_shows'] = clean_dismissed(
            [*config['dismissed_shows'], *([show_name(show.title), int(show.start)] for show in shows)])
        self.window.save_config()
        self.refresh()

    def dismiss(self, show):
        """Not this time; the show's next airing may be suggested."""
        if isinstance(show, Continued):
            self._continued_dropped.add(show.item.key)
            self.refresh()
            return
        self._put_away([show])

    def dismiss_all(self):
        """Everything that could be suggested now, not only what there is room for."""
        now = int(time.time())
        known, now_next, groups = self._channels()
        recents = [key for key in self.window._recent_keys() if key in known]
        last = self._last_watched(recents)
        liked = self._liked(known, now_next, groups, last, recents)
        found = suggest(liked, last, channel_key, now, self._unwanted(), most=len(liked))
        self._put_away([*found.on_now, *found.soon, *self.teams.shown(now)])

    def hide_show(self, show):
        """Never again, on any channel, until Settings brings it back."""
        if isinstance(show, Continued):
            self.dismiss(show)
            return
        config = self.window.config
        config['hidden_shows'] = clean_hidden([*config['hidden_shows'], show.title])
        self.window.save_config()
        self.window.sync_suggestion_settings()
        self.refresh()

    def refresh(self):
        self.window.idle_splash.refresh()

    def forget_channels(self):
        """The list of channels is another one."""
        self._server = self._members = None, {}
        self._read_at = 0.0
        # What was asked for may have been dropped with the list before.
        self._logo_wanted.clear()

    # A channel that stopped

    def channel_broke(self, channel, words):
        self.broken = channel, self.window._playback_server, words

    def start_state(self):
        window, now = self.window, int(time.time())
        if window._view == 'recordings':
            return self._recording_state(now)
        if not window.servers and not window._direct_sources and window.builtin is None:
            return StartState(words=Words("Add a TV source to start watching",
                                          "It can be a playlist, a provider account, a TV tuner or a TV server.",
                                          "Add TV Source…", window.show_add_source,
                                          "Choose where your channels come from"))
        known, now_next, groups = self._channels()
        recents = [key for key in window._recent_keys() if key in known]
        last = self._last_watched(recents)
        sections, credits, settings = [], {}, bool(window.config['suggestions'])
        if settings:
            liked = self._liked(known, now_next, groups, last, recents)
            unwanted = self._unwanted()
            matches = self.teams.shown(now)
            playing = [match for match in matches if not unwanted(match)][:MOST_MATCHES]
            # A match has a place of its own, and one that was put away does not come back as a show.
            liked = without_matches(liked, [match for match in matches if match in playing or unwanted(match)])
            found = suggest(liked, last, channel_key, now, unwanted)
            games = [(match, Show(match.title, match_line(match), match.channels[0], match.start, match.stop, match.event,
                                  channel_words(match.channels), match.favorite)) for match in playing]
            # A match that is on stands before the shows that are on; those to come are in the order they begin.
            on_now = [game for match, game in games if match.start <= now] + found.on_now
            coming = sorted([game for match, game in games if match.start > now] + found.soon, key=lambda show: show.start)
            for title, online in ((ON_NOW, [match for match, _game in games if match.online and match.start <= now]),
                                  (COMING_UP, [match for match, _game in games if match.online and match.start > now])):
                if online:
                    # Its terms ask for a link wherever its data is seen.
                    credits[title] = CREDIT, SITE
            sections = [part for part in ((ON_NOW, on_now), (COMING_UP, coming)) if part[1]]
        continued = [show for show in self._continued[1] if show.item.key not in self._continued_dropped] \
            if window.config['show_continue_watching'] and self._continued[0] == window._channels_server else []
        if continued:
            sections.insert(0, ("Continue watching", list(continued)))

        def when(show, remind):
            if isinstance(show, Continued):
                left = length_text(show.duration - show.position) if show.duration > show.position else ''
                return (f'{left} left' if left else ''), False
            if remind:
                return starts_words(show.start, time.time())
            return left_words(show, int(time.time())), False

        state = StartState(sections=sections, when=when, settings=settings, reminds=True, credits=credits, logo=self.logo)
        if self.broken is not None and self.broken[1] == window._channels_server:
            channel, _server, words = self.broken
            state.card = Card('Stopped', channel.name, words, 'Try Again',
                              lambda: window.play_channel_by_data(channel), bad=True, channel=channel)
        elif last is not None:
            channel, entry = known[last], now_next.get(last)
            event = entry.now if entry is not None and is_on(entry.now, now) else None
            line, about, picture, title, until, progress = '', '', None, '', '', None
            if event is not None:
                until = f"until {time.strftime('%H:%M', time.localtime(event.stop))}" if event.stop else ''
                title, line = event.title, ' · '.join(part for part in (event.title, until) if part)
                about, picture = self._about(event)
                if event.stop and event.stop > event.start:
                    progress = min(1.0, max(0.0, (now - event.start) / (event.stop - event.start)))
            state.card = Card('Last watched', channel.name, line, 'Watch', lambda: window.play_channel_by_data(channel),
                              about=about, picture=picture, title=title, until=until, progress=progress if title else None,
                              channel=channel)
        else:
            text = "Double-click a channel, or drag it here."
            if settings:
                text += " Shows on your favorite and recent channels will appear here."
            state.words = Words("Choose a channel to start watching", text)
            state.settings = settings and bool(sections)
            if continued and not known:
                state.words = Words("Choose a movie or an episode to start watching", "Or go on with one below.")
        return state

    def _about(self, event):
        """The description and picture that the guide has. Without a picture there is no empty place for one."""
        about = event.description or event.summary or event.subtitle or ''
        reference = event.image or event.image_still or event.image_backdrop or event.image_poster
        about, picture = ' '.join(about.split()), self._picture(reference) if reference else None
        if self.window.may_ask_online(TVMAZE) and not (about and reference):
            # The guide's own comes first, and only the name of the show is sent.
            found = self.shows.find(event.title)
            about, picture = about or found[0], picture if reference else found[1]
        return about, picture

    def _recording_state(self, now):
        window = self.window
        row = window.recordings_pane.current()
        if not window.recordings_pane.can_play(row):
            return StartState(words=Words("Choose a recording to play", "Double-click a finished recording."))
        minutes = f'{round((row.stop - row.start) / 60)} min' if row.stop > row.start else ''
        line = recording_rows.join(row.channel, row.when(now), minutes)
        # A server keeps the picture that the guide had.
        raw = getattr(row.source, 'raw', None) or {} if row.key[0] == 'server' else {}
        reference = raw.get('image') or raw.get('fanart_image')
        picture = self._picture(reference) if isinstance(reference, str) and reference else None
        kept = window.config['recording_positions'].get(window.recording_key(row))
        if kept is None:
            return StartState(card=Card('', row.title, line, 'Play', lambda: window.play_recording(row),
                                        picture=picture, middle=True))
        seconds, length = kept
        minute, second = f'{seconds // 60 % 60:02d}', f'{seconds % 60:02d}'
        clock = f'{seconds // 3600}:{minute}:{second}' if seconds >= 3600 else f'{minute}:{second}'
        return StartState(card=Card('', row.title, line, f'Resume From {clock}',
                                    lambda: window.play_recording(row, start=seconds),
                                    progress=seconds / length, over=lambda: window.play_recording(row),
                                    picture=picture, middle=True))

    # Channels to suggest from

    def _last_watched(self, recents):
        """The channel with a button of its own. Without one it is a recent channel like the others."""
        return recents[0] if recents and self.window.config['show_last_watched'] else None

    def _channels(self):
        """``(channels by key, now and next by key, keys by group name)`` of the shown source."""
        window = self.window
        if window._direct_source() is None:
            if self._server[0] is not window._channels:
                self._server = window._channels, {channel_key(channel): channel for channel in window._channels or []
                                                  if channel is not None}
            return self._server[1], window._now_next, None
        self._read_playlist()
        source = window._direct_source().state_id
        if self._playlist[0] != source:
            return {}, {}, {}
        return self._playlist[1:]

    def _liked(self, known, now_next, groups, last, recents):
        chosen = self.window.config['suggest_from']
        keys = [(last, 'Last watched')] if last is not None else []
        for origin in chosen:
            if origin == FAVORITES:
                keys += [(key, 'Favorite') for key in self._favorites()]
            elif origin == RECENTS:
                keys += [(key, 'Recent') for key in recents]
            else:
                name = origin[len(GROUP):]
                keys += [(key, name) for key in (groups or {}).get(name, ())] if groups is not None else [
                    (key, name) for key in self._keys_of_tag(
                        next((tag for tag in self.window._channel_tags or [] if tag.name == name), None))]
        liked = []
        for key, why in keys:
            channel = known.get(key)
            if channel is not None:
                entry = now_next.get(key)
                liked.append(Liked(channel, why, entry.now if entry else None, entry.next if entry else None))
        return liked

    def _favorites(self):
        window = self.window
        source = window._direct_source()
        if source is not None:
            return [f'{source.state_id}-{key}' for key in window.direct.favorite_keys()[:MOST_OF_GROUP]]
        return self._keys_of_tag(favourites_tag(window._channel_tags or []))

    def _keys_of_tag(self, tag):
        """The first channels of a server's group. The screen asks every second, so they are looked up once."""
        if tag is None:
            return []
        if self._members[0] is not self.window._channels:
            self._members = self.window._channels, {}
        known = self._members[1]
        if id(tag) not in known:
            known[id(tag)] = tag, [channel_key(channel) for channel in channels_in_tag(self.window._channels, tag)[:MOST_OF_GROUP]]
        return known[id(tag)][1]

    def group_names(self):
        """The groups of the shown source, for Settings."""
        return [tag.name for tag in self.window._channel_tags or [] if tag.name and tag is not favourites_tag(self.window._channel_tags)]

    def _read_playlist(self):
        window, features = self.window, self.window.direct
        source, catalog, guide = window._direct_source(), window._catalog, features.guide
        if catalog is None or features.catalog is not catalog:
            return
        uuids = list(dict.fromkeys([*window._recent_keys(), *self._favorites()]))
        names = [origin[len(GROUP):] for origin in window.config['suggest_from'] if origin.startswith(GROUP)]
        numbers = {tag.name: int(tag.uuid) for tag in catalog.tags if tag.name in names}
        wanted = source.state_id, id(catalog), tuple(uuids), tuple(names)
        if self._reading or (wanted == self._wanted and time.monotonic() - self._read_at < PLAYLIST_SECONDS):
            return
        self._reading, self._wanted, self._read_at = True, wanted, time.monotonic()
        assigned, shifts = features.assigned(), features.shifts()

        def read():
            channels, groups = {}, {}
            with catalog.open() as reader:
                for uuid in uuids:
                    channel = reader.channel(catalog.revision, uuid)
                    if channel is not None:
                        channels[channel_key(channel)] = channel
                for name, number in numbers.items():
                    page = [channel for _rank, channel in reader.page(catalog.revision, group=number)[:MOST_OF_GROUP]]
                    groups[name] = [channel_key(channel) for channel in page]
                    channels.update((channel_key(channel), channel) for channel in page)
            shown = guide.now_next(guide.wanted(list(channels.values()), assigned, shifts)) if guide is not None else {}
            return channels, shown, groups

        def done(result, error):
            self._reading = False
            if error is not None:
                print(f"Debug: Could not read the channels to suggest from: {error}")
                return
            if window._closing or wanted != self._wanted:
                return
            self._playlist = source.state_id, *result
            window.reminders.guide_changed(window._channels_server, result[1])
            self.refresh()

        features.workers.apart(read, done)

    # Pictures

    def _picture(self, reference):
        """The picture once it is here. It is asked for once; without it the screen has none."""
        window = self.window
        key = window._channels_server, reference
        if key in self._pictures:
            self._pictures.move_to_end(key)
            return self._pictures[key]
        server = window.current_server()
        if key in self._picture_wanted or server is None or not window._server_requests_ready():
            return None
        self._picture_wanted.add(key)

        def answered(image, error):
            if error is not None:
                print("Debug: Could not load the picture of a program")
            self.keep_picture(key, image)

        try:
            window.call_server(lambda backend: read_picture(backend.image_url(reference), http_auth(server)), answered)
        except Exception:
            pass
        return None

    def keep_picture(self, key, image):
        self._picture_wanted.discard(key)
        self._pictures[key] = QPixmap.fromImage(image) if image is not None else None
        while len(self._pictures) > KEPT_PICTURES:
            self._pictures.popitem(last=False)
        self.refresh()
