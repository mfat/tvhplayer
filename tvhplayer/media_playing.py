"""A movie or an episode in the window's panes: starting it, following where it is, and how it ends.

The window keeps, for each pane, the item that plays (``_media_on``), the ``Watching`` that
follows this start of it (``_media_watch``) and the last place the player gave
(``_media_at``). A movie never poses as a channel or a recording: ``_playback_channel`` and
``_recording_on`` are None while it plays, so nothing that restarts a live channel acts on it,
and ``_playback_server`` names its source, so it counts among the streams of its provider.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

try:
    from .calls import ServerCall
    from .core.media_playback import CLOSED, ENDED, FAILED, PREEMPTED, REPLACED, STOPPED, Watching
    from .core.player import Position
except ImportError:
    from calls import ServerCall
    from core.media_playback import CLOSED, ENDED, FAILED, PREEMPTED, REPLACED, STOPPED, Watching
    from core.player import Position

SOURCE_GONE = 'Its source is no longer among your TV sources.'
CAST_ON = "Disconnect the Chromecast to play movies and series here."
NOT_SEEKABLE = "This title can only be played from start to end."
BUSY = "A movie is playing. Stop it to change the channel."
# How often the place of every playing title is asked, for the panes that are not selected too.
TICK_MS = 5000

__all__ = ['MediaPlaying', 'CLOSED', 'ENDED', 'FAILED', 'PREEMPTED', 'REPLACED', 'STOPPED', 'BUSY']


class MediaPlaying(QObject):
    # A title ran to its end in the selected pane: the item, and whether the next episode may be offered.
    finished = pyqtSignal(object, bool)
    # A place was written down, or a title was finished: what lists show of it is out of date.
    changed = pyqtSignal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        # The source of the title that ran out last, for offering what follows it.
        self.last_key = None

    # Starting

    def play(self, key, item, start=0.0):
        """Play ``item`` of the source saved as ``key`` in the selected pane, from ``start`` seconds. False when it cannot."""
        host = self.host
        if host.cast_manager.is_connected:
            host.statusbar.showMessage(CAST_ON)
            return False
        saved = host.sources.find(key)
        if saved is None:
            host.statusbar.showMessage(SOURCE_GONE)
            return False
        # Before anything that plays is disturbed: the provider may have no stream left.
        taken = host._streams_taken(key, saved.entry) if hasattr(saved.entry, 'max_streams') else ''
        if taken:
            host._show_playback_problem(taken)
            return False
        host._pending_play_row = None
        host._jump = host._adjacent = None
        host._play_generation += 1
        generation = host._play_generation
        host.start.broken = None
        host._leave_recording()
        host._playback_channel = host._stream = None
        host._playback_server = key
        host._media_on, host._media_at = item, None
        host._media_watch = Watching(item, host.direct.save_progress)
        watched = {'section': item.section, 'key': item.key, 'name': item.name}
        if host.config['last_watched'].get(key) != watched:
            host.config['last_watched'][key] = watched
            host.save_config()
        host.controls_bar.knows_live = bool(host.config['last_channel'].get('key'))
        host._show_playback_wait(watch=False)
        host._mark_playing_channel()
        host.player.stop()
        host.statusbar.showMessage(f"Starting: {item.name}")
        # As it is now: it may be edited or removed while its address is looked up.
        source = saved.apart()

        def ask(_backend):
            session = source.open()
            try:
                return session.resolve_media(item)
            finally:
                session.close()

        job = ServerCall(None, ask, host)
        host._server_calls.add(job)

        def answered(stream, error):
            host._server_calls.discard(job)
            job.deleteLater()
            self._begin(generation, key, float(start or 0), stream, error)

        job.done.connect(answered)
        job.start()
        return True

    def _begin(self, generation, key, start, stream, error):
        host = self.host
        pane = host.split.started_as(generation)
        if host._closing or pane is None:
            # Something else was chosen, or playback stopped, meanwhile.
            return
        if error is None and host.sources.find(key) is None:
            error = SOURCE_GONE
        if pane is not host.split.selected:
            host.split.play_behind(pane, stream.url if error is None else None,
                                   stream.headers if error is None else None, error, start)
            return
        if error is None:
            try:
                host.player.set_languages(*host.languages_from(key))
                more = {name: value for name, value in (('headers', stream.headers), ('start', start)) if value}
                host.player.play(stream.url, **more)
                return
            except Exception as problem:
                error = problem
        host._leave_recording(FAILED)
        host._playback_start_failed(error)

    # Where it is

    @staticmethod
    def _at(player, held):
        try:
            return player.elapsed() or held
        except Exception:
            return held

    def at(self):
        """The selected pane's ``Elapsed``, the last one known while the player cannot say, or None."""
        host = self.host
        if host._media_on is None or not host._playback_active or host._awaiting_playback:
            return None
        host._media_at = at = self._at(host.player, host._media_at)
        if at is not None and host._media_watch is not None:
            host._media_watch.playing(at.seconds, at.length)
        return at

    def position(self):
        """What the timeline shows: a ``Position``, or None while the length is not known."""
        at = self.at()
        if at is None or not at.length:
            return None
        return Position(at.paused, min(at.seconds, at.length), at.length)

    def _tick(self):
        host, busy = self.host, False
        if host._media_on is not None:
            busy = True
            self.at()
        for pane in host.split.panes:
            state = pane.state
            if pane is host.split.selected or state['_media_on'] is None:
                continue
            busy = True
            if state['_playback_active'] and state['_media_watch'] is not None:
                state['_media_at'] = at = self._at(pane.player, state['_media_at'])
                if at is not None:
                    state['_media_watch'].playing(at.seconds, at.length)
        if not busy:
            self._timer.stop()

    def moved(self, seconds=None):
        """A pause, or a jump to ``seconds``, in the selected pane: written down at once."""
        host = self.host
        at, watch = host._media_at, host._media_watch
        if at is None or watch is None:
            return
        if seconds is not None:
            host._media_at = at = at._replace(seconds=float(seconds))
        watch.moved(at.seconds, at.length)

    # Its first picture

    def started(self):
        host = self.host
        if host._media_watch is not None:
            host._media_at = at = self._at(host.player, None)
            host._media_watch.began(at.seconds if at else 0.0, at.length if at else 0.0)
            self._timer.start()

    def pane_started(self, pane):
        state = pane.state
        if state['_media_watch'] is not None:
            state['_media_at'] = at = self._at(pane.player, None)
            state['_media_watch'].began(at.seconds if at else 0.0, at.length if at else 0.0)
            self._timer.start()

    # Its end

    @staticmethod
    def _end(watch, reason, at):
        if watch is None:
            return None
        return watch.end(reason, at.seconds if at is not None else None, at.length if at is not None else 0.0)

    def leave(self, reason=REPLACED):
        """The selected pane plays its title no more. Asked before its player is stopped, which knows where it was."""
        host = self.host
        if host._media_on is None:
            return None
        outcome = self._end(host._media_watch, reason, self._at(host.player, host._media_at))
        host._media_on = host._media_watch = host._media_at = None
        self.changed.emit()
        return outcome

    def ended(self):
        """The selected pane's stream ran out. ``(item, outcome)``; the caller stops playback."""
        host = self.host
        item, self.last_key = host._media_on, host._playback_server
        # The player is idle by now: the last place it gave is where the stream ended.
        outcome = self._end(host._media_watch, ENDED, host._media_at)
        host._media_watch = None
        return item, outcome

    def announce(self, item, outcome):
        """After playback was stopped for a title that ran out: say so, and let the next episode be offered."""
        whole = outcome is None or outcome.watched or not outcome.duration
        self.host.statusbar.showMessage(f"{item.name} has ended" if whole else f"{item.name} stopped before its end")
        self.finished.emit(item, bool(outcome is not None and outcome.offer_next))

    def pane_left(self, pane, reason):
        """A pane that is not selected plays its title no more."""
        state = pane.state
        if state['_media_on'] is None:
            return None
        outcome = self._end(state['_media_watch'], reason, self._at(pane.player, state['_media_at']))
        state['_media_on'] = state['_media_watch'] = state['_media_at'] = None
        self.changed.emit()
        return outcome

    def pane_ended(self, pane):
        """The stream of a pane that is not selected ran out. What to say in the pane."""
        state = pane.state
        item = state['_media_on']
        outcome = self._end(state['_media_watch'], ENDED, state['_media_at'])
        state['_media_watch'] = None
        whole = outcome is None or outcome.watched or not outcome.duration
        return f"{item.name} has ended" if whole else f"{item.name} stopped before its end"
