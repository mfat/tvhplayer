"""What the app does once when it opens: which source and view it shows, and what plays.

The choices are read when the window is made. The first list of channels that comes
in carries them out, once. Whatever the user does before that drops them: choosing
another source or view, playing or stopping something, or hiding the window.
"""

import time

from PyQt6.QtCore import QObject, QTimer

try:
    from .core.channel_edit import favourites_tag
    from .core.channel_info import channel_key, channels_in_tag
    from .core.config import START_FAVORITE, START_LAST, START_NOTHING
    from .core.media_state import same_title
    from .core.source_session import Capability
    from .sidebar import MEDIA_VIEWS, VIEW_CHANNELS, VIEW_GUIDE, VIEW_RECORDINGS
except ImportError:
    from core.channel_edit import favourites_tag
    from core.channel_info import channel_key, channels_in_tag
    from core.config import START_FAVORITE, START_LAST, START_NOTHING
    from core.media_state import same_title
    from core.source_session import Capability
    from sidebar import MEDIA_VIEWS, VIEW_CHANNELS, VIEW_GUIDE, VIEW_RECORDINGS

# How long full screen waits for a guide that is still being read.
GUIDE_SECONDS = 5


class Startup(QObject):
    """``window`` is the main window, whose ``_play_on_start`` says whether something is still to be played."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        config = window.config
        # The view to open, until it was opened or the user chose another.
        self.view = config['last_view'] if config['start_view'] == 'last' else config['start_view']
        # The key of what was asked to play, until it plays: only that fills the screen.
        self._asked = None
        self._opening_guide = False

    def source(self):
        """The key of the source to open with. A favorite to play decides it, then the user's choice."""
        config = self.window.config
        keys = [source.key for source in self.window.sources.all()]
        wanted = [config['start_source'], config['selected_source']]
        if self.window._play_on_start and config['start_play'] == START_FAVORITE:
            wanted.insert(0, config['start_channel'].get('server'))
        return next((key for key in wanted if key and key in keys), config['selected_source'])

    # What the user does goes first

    def source_chosen(self):
        self.view = ''
        self.window._play_on_start = False
        self.dropped()

    def view_chosen(self):
        self.view = ''
        self._opening_guide = False

    def dropped(self):
        """What was asked for does not play: it failed, or was stopped."""
        self._asked = None

    # Once the first list is here

    def loaded(self, key):
        """The channels of source ``key`` are shown."""
        view, self.view = self.view, ''
        if view:
            self._open_view(view)
        window = self.window
        if window._play_on_start:
            window._play_on_start = False
            # A reminder may have asked for a channel meanwhile.
            if not self._busy() and window._watch_on_load is None:
                self._play(key)

    def failed(self):
        """The source could not be opened. Recordings on this computer can be seen without it."""
        if self.view == VIEW_RECORDINGS:
            self.view = ''
            self._open_view(VIEW_RECORDINGS)

    def _open_view(self, view):
        window = self.window
        if view in MEDIA_VIEWS:
            if not window.view_rail.buttons[view].isHidden():
                window.show_view(view)
        elif view == VIEW_GUIDE:
            # A source with only movies and series has none.
            if window._channels and window._supports(Capability.GUIDE):
                window.show_guide()
                self._opening_guide = window._direct_source() is None or window.direct.has_guide()
        elif view == VIEW_RECORDINGS:
            if window._supports(Capability.SERVER_RECORDING) or window._supports(Capability.LOCAL_RECORDING):
                window.show_view(view)
        elif window._channels:
            window.show_view(VIEW_CHANNELS)

    def _busy(self):
        window = self.window
        return any(playing is not None for playing in (window._playback_channel, window._recording_on, window._media_on))

    def _play(self, key):
        config = self.window.config
        play = config['start_play']
        if play == START_FAVORITE:
            chosen = config['start_channel']
            if chosen:
                self._watch(chosen['server'], chosen['key'], chosen['name'])
            return
        saved = self.window.sources.find(key)
        watched = config['last_watched'].get(key)
        if play == START_LAST and watched and saved is not None and saved.info.supports(Capability.ON_DEMAND):
            self._go_on(saved, watched)
            return
        last, recent = config['last_channel'], config['recent_channels'].get(key) or []
        if last.get('server') == key and last.get('key'):
            self._sound(last['key'])
            self.window._play_last_channel(key)
        elif recent:
            self._watch(key, recent[0], 'The channel you watched last')

    def _watch(self, source, key, name):
        self._sound(key)
        self.window.watch_on(source, key, name)

    def _go_on(self, saved, watched):
        """The movie or episode watched last, from where it was left, or the episode after one seen to its end."""
        window, source, generation = self.window, saved.apart(), self.window._play_generation
        state, name = window.direct.media_state, watched['name']

        def read():
            session = source.open()
            try:
                item = session.media_item(watched['section'], watched['key'])
                if item is None:
                    return None
                progress = state.get(source.entry.state_id, item.kind, item.key)
                if progress is None:
                    return item, 0.0
                if not same_title(progress, item):
                    return None
                if not progress.watched:
                    return item, progress.position if progress.resumes else 0.0
                following = session.media_next(item) if progress.show else None
                if following is None:
                    return ()
                begun = state.get(source.entry.state_id, following.kind, following.key)
                return following, begun.position if begun is not None and begun.resumes else 0.0
            finally:
                session.close()

        def done(found, error):
            if (window._closing or window.background.hidden or self._busy() or window._play_generation != generation
                    or window._channels_server != saved.key):
                return
            if error is not None or found is None:
                window.statusbar.showMessage(f"{name} could not be found in this source.")
            elif not found:
                window.statusbar.showMessage(f"You watched {name} to its end.")
            else:
                item, position = found
                self._sound(item.key)
                window.play_media(saved.key, item, position)

        window.direct.workers.apart(read, done)

    def _sound(self, key):
        """Before ``key`` is asked to play: nothing of it may be heard when the sound is to be off."""
        self._asked = key
        if self.window.config['start_muted']:
            self.window.split.heard.set_muted(True)
            self.window._update_mute_button(True)

    # Once there is a picture

    def playing(self):
        window, asked = self.window, self._asked
        if asked is None:
            return
        self._asked = None
        channel, item = window._playback_channel, window._media_on
        playing = channel_key(channel) if channel is not None else item.key if item is not None else None
        if playing == asked and window.config['start_fullscreen']:
            self._fill_screen(window._play_generation, time.monotonic() + GUIDE_SECONDS)

    def _fill_screen(self, generation, until):
        window = self.window
        if (window._closing or window.is_fullscreen or not window.isVisible() or window.isMinimized()
                or not window._playback_active or window._play_generation != generation):
            return
        if self._opening_guide and window._view != VIEW_GUIDE and time.monotonic() < until:
            # It would open over the picture. In place before, it is there again when full screen ends.
            QTimer.singleShot(100, lambda: self._fill_screen(generation, until))
            return
        window.toggle_fullscreen()

    # For Settings

    def choice(self, key):
        return self.window.config[key]

    def choose(self, key, value):
        config = self.window.config
        config[key] = value
        # Versions before this choice knew only on and off.
        config['play_on_start'] = config['start_play'] != START_NOTHING
        self.window.save_config()

    def sources(self):
        """``(name, key)`` of every source."""
        return [(source.info.name, source.key) for source in self.window.sources.all()]

    def favorites(self):
        """``(words, channel)`` to choose from: the favorites of the source shown, and the one chosen before."""
        window = self.window
        key, source = window._channels_server, window._direct_source()
        if key is None:
            found = []
        elif source is not None:
            saved = window.direct.saved
            found = [(f'{source.state_id}-{name}', saved[name].own_name or saved[name].name)
                     for name in window.direct.favorite_keys()]
        else:
            tag = favourites_tag(window._channel_tags or [])
            channels = channels_in_tag(window._channels, tag) if tag is not None else []
            found = [(channel_key(channel), channel.name) for channel in channels]
        found = [(name, {'server': key, 'key': channel, 'name': name}) for channel, name in found]
        found.sort(key=lambda item: item[0].casefold())
        chosen = window.config['start_channel']
        if chosen and not any((item['server'], item['key']) == (chosen['server'], chosen['key']) for _name, item in found):
            other = window.sources.find(chosen['server'])
            words = f"{chosen['name']} ({other.info.name})" if other is not None and other.key != key else chosen['name']
            found.insert(0, (words, dict(chosen)))
        return found
