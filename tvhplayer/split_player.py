"""Several channels at once: the panes of the player, each with an mpv of its own.

The main window plays in one pane, the selected one, as it does with a single
player: its attributes in ``STATE`` are that pane's. Selecting another pane
puts them away with the old one and brings the new one's. The other panes
play on without sound, and what they report comes here.
"""

import random
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QLabel, QPushButton, QToolButton, QWidget

try:
    from .a11y import describe
    from .channel_view import CHANNEL_MIME
    from .core.channel_info import channel_key
    from .core.media_playback import CLOSED, FAILED, PREEMPTED
    from .core.stream_quality import Stalls
    from .player_bar import svg_icon
except ImportError:
    from a11y import describe
    from channel_view import CHANNEL_MIME
    from core.channel_info import channel_key
    from core.media_playback import CLOSED, FAILED, PREEMPTED
    from core.stream_quality import Stalls
    from player_bar import svg_icon

MOST = 9
GAP = 2
EDGE = '#3584e4'
# A channel in the background that shows no picture for this long does not work.
GIVE_UP_MS = 45000
# A picture that stands still this long for want of data does not come back by itself. mpv
# gives up a silent connection after a minute, and never one that goes on without a picture.
FROZEN_MS = 20000
# One that gathers more than a moment's data may take this many times as long as it plays.
FILL_TIMES = 3
# A live channel that ended is started again after these many seconds, one after the other.
RETRY_SECONDS = (1, 3, 8, 15, 30)
# One that played this long may use all of them again.
STEADY_SECONDS = 60
CLOSE_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 12 12" fill="none" '
             'stroke="{c}" stroke-width="1.5" stroke-linecap="round"><path d="M2 2l8 8M10 2l-8 8"/></svg>')
_ARROWS = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 12 12" fill="none" stroke="{c}" '
           'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="%s"/></svg>')
EXPAND_SVG = _ARROWS % 'M7 2h3v3M10 2L7 5M5 10H2V7M2 10l3-3'
SHRINK_SVG = _ARROWS % 'M7 2v3h3M7 5l3-3M5 10V7H2M5 7l-3 3'
IDLE = {
    'player': None, 'video_frame': None, '_playback_channel': None, '_playback_server': None, '_playback_active': False,
    '_awaiting_playback': False, '_stream': None, '_recording_on': None, '_held_position': None, '_recording_place': None,
    '_position_kept': 0.0, '_playing_event': None, '_play_generation': 0, '_resolving': None,
    # The movie or episode that plays, what follows this start of it, and where the player last said it was.
    '_media_on': None, '_media_watch': None, '_media_at': None,
}
STATE = tuple(IDLE)


class Pane(QWidget):
    """One picture, with words in its place while there is none."""

    closed = pyqtSignal(object)
    again = pyqtSignal(object)
    expand = pyqtSignal(object)

    def __init__(self, serial, player, surface):
        super().__init__()
        self.player, self.surface = player, surface
        # What the main window knows of this pane while another one is selected. Each
        # pane counts its starts from a number of its own, so no two are alike.
        self.state = dict(IDLE, player=player, video_frame=surface, _play_generation=serial * 10 ** 6)
        self.problem = ''
        # What was started here last: its source, and a channel or a recording.
        self.tried = None
        # How often its channel was started again by itself, for which start, and since when it plays.
        self.tries, self.retry_of, self.playing_since = 0, None, None
        # The start whose picture stands still.
        self.frozen_of = None
        # Since when it waits for data, and how many seconds of it were there when last looked at.
        self.waited_since, self.filled = 0.0, 0.0
        # Whether it gathers what it starts with, before it runs for the first time.
        self.filling = False
        # When the picture of what plays had to wait for data.
        self.stalls = Stalls()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        surface.setParent(self)
        self.words = QLabel(self)
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.words.setTextFormat(Qt.TextFormat.PlainText)
        self.words.setWordWrap(True)
        self.words.setMargin(24)
        self.words.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.words.hide()
        self.expand_btn, self.close_btn = QToolButton(self), QToolButton(self)
        self.close_btn.setIcon(svg_icon(CLOSE_SVG, '#ededed', 12))
        for button in (self.expand_btn, self.close_btn):
            button.setFixedSize(24, 24)
            button.setStyleSheet(
                'QToolButton { background: #2b2d2e; border: 1px solid #2b2d2e; border-radius: 4px; }'
                ' QToolButton:hover { background: #45484b; } QToolButton:focus { border-color: #8db8ea; }')
            button.hide()
        self.close_btn.setToolTip("Close pane")
        self.close_btn.clicked.connect(lambda: self.closed.emit(self))
        self.expand_btn.clicked.connect(lambda: self.expand.emit(self))
        self.expanded = None
        self.again_btn = QPushButton("Try Again", self)
        self.again_btn.setAutoDefault(False)
        self.again_btn.setToolTip("Plays it here once more")
        self.again_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.again_btn.setStyleSheet(
            'QPushButton { background: #2b2d2e; color: #ededed; border: 1px solid #5d6166; border-radius: 6px; padding: 5px 14px; }'
            ' QPushButton:hover { background: #45484b; } QPushButton:focus { border-color: #8db8ea; }')
        self.again_btn.clicked.connect(lambda: self.again.emit(self))
        self.again_btn.hide()
        self.edge = 0
        self.show_edge(False, False)

    def show_edge(self, split, lit):
        self.edge = 2 if split else 0
        self.setStyleSheet('Pane { background: %s; }' % (EDGE if split and lit else '#000000'))
        self._place()

    def show_buttons(self, close, expand, expanded):
        self.close_btn.setVisible(close)
        self.expand_btn.setVisible(expand)
        if expanded != self.expanded:
            self.expanded = expanded
            self.expand_btn.setIcon(svg_icon(SHRINK_SVG if expanded else EXPAND_SVG, '#ededed', 12))
            self.expand_btn.setToolTip("Show all panes" if expanded else "Expand pane")

    def say(self, text, over=False, again=''):
        """``again`` names what the button under the words starts once more."""
        self.words.setText(text)
        self.words.setStyleSheet('color: #ededed; background: %s;' % ('rgba(0,0,0,150)' if over else '#000000'))
        self.words.setVisible(bool(text))
        self.words.raise_()
        self.expand_btn.raise_()
        self.close_btn.raise_()
        self.again_btn.setVisible(bool(again))
        self.again_btn.raise_()
        if again:
            describe(self.again_btn, f'Try {again} again')
            self._place()

    def _place(self):
        inside = self.rect().adjusted(self.edge, self.edge, -self.edge, -self.edge)
        self.surface.setGeometry(inside)
        self.words.setGeometry(inside)
        self.close_btn.move(self.width() - 30, 6)
        self.expand_btn.move(self.width() - 58, 6)
        # Under the words, which are in the middle, or at the foot of a small pane.
        size = self.again_btn.sizeHint()
        text = max(0, self.words.heightForWidth(max(1, inside.width())) - 2 * self.words.margin())
        top = min((self.height() + text) // 2 + 10, self.height() - size.height() - 6)
        self.again_btn.setGeometry((self.width() - size.width()) // 2, top, size.width(), size.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()


class PaneGrid(QWidget):
    """Lays the panes out so that the pictures are as large as they can be."""

    def __init__(self):
        super().__init__()
        self.panes, self.alone = [], None
        # (rows, columns) that the user asked for; without it the pictures are as large as they can be.
        self.grid = None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet('PaneGrid { background: #2b2d2e; }')

    def columns(self):
        count, width, height = max(1, len(self.panes)), max(1, self.width()), max(1, self.height())

        def picture(columns):
            rows = -(-count // columns)
            return min(width / columns / 16, height / rows / 9)

        return max(range(1, count + 1), key=lambda columns: (round(picture(columns), 3), -columns))

    def arrange(self):
        """With ``alone``, only that pane is seen: it was expanded, or the player is in the corner of the guide."""
        shown = [self.alone] if self.alone in self.panes else self.panes
        for pane in self.panes:
            pane.setVisible(pane in shown)
        if len(shown) == 1:
            shown[0].setGeometry(self.rect())
            return
        rows, columns = self.grid or (0, self.columns())
        rows = max(rows, -(-len(shown) // columns))
        for number, pane in enumerate(shown):
            row, column = divmod(number, columns)
            left, right = self._cut(self.width(), columns, column)
            top, bottom = self._cut(self.height(), rows, row)
            pane.setGeometry(QRect(left, top, right - left, bottom - top))

    @staticmethod
    def _cut(length, parts, part):
        room = length + GAP
        return room * part // parts, room * (part + 1) // parts - GAP

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()


class SplitPlayer(QObject):
    """``host`` is the main window; ``make`` gives a player and its surface, ready to use."""

    def __init__(self, host, surface, make):
        super().__init__(host)
        self.host, self._make = host, make
        self.view = PaneGrid()
        self._serial = 0
        self.panes = self.view.panes
        self.selected = self.sounding = self._new_pane(host.player, surface)
        self._over = None
        # Only the selected pane is seen: the user expanded it, or the player is in the corner of the guide.
        self.expanded = self._in_corner = False
        self._closing = set()
        # How many panes a chosen grid still needs; one is added at a time, as each starts a player.
        self._wanted = 0
        self._growing = QTimer(self)
        self._growing.setSingleShot(True)
        self._growing.setInterval(0)
        self._growing.timeout.connect(self._grow)

    # What there is

    @property
    def split(self):
        return len(self.panes) > 1

    def players(self):
        return [pane.player for pane in self.panes]

    @property
    def heard(self):
        """The player that has the sound, which the volume and Mute are for."""
        return self.sounding.player

    def of(self, surface):
        return next((pane for pane in self.panes if pane.surface is surface), None)

    def state(self, pane, name):
        return getattr(self.host, name) if pane is self.selected else pane.state[name]

    def is_busy(self, pane):
        return bool(self.state(pane, '_playback_active') or self.state(pane, '_awaiting_playback'))

    def started_as(self, generation):
        """The pane that waits for the answer asked as start ``generation``, or None when it plays something else by now."""
        return next((pane for pane in self.panes if self.state(pane, '_play_generation') == generation), None)

    def playing_from(self, source, but=None):
        return sum(1 for pane in self.panes if pane is not but and self.is_busy(pane)
                   and self.state(pane, '_playback_server') == source)

    def picture_rect(self):
        """The selected picture's place in the player."""
        if not self.split:
            return self.view.rect()
        surface = self.selected.surface
        return QRect(surface.mapTo(self.view, surface.rect().topLeft()), surface.size())

    def room(self):
        """``(whether there can be several panes, why not)``.

        How many streams a provider allows is looked at when a channel starts: an
        empty pane takes none, and another source may play in it.
        """
        if self.host.cast_manager.is_connected:
            return False, "Not while a TV plays the channel"
        return True, ''

    # Panes that come and go

    def _new_pane(self, player, surface):
        pane = Pane(self._serial, player, surface)
        self._serial += 1
        pane.closed.connect(self.close)
        pane.again.connect(self.try_again)
        pane.expand.connect(self._expand_clicked)
        pane.watch = QTimer(pane)
        pane.watch.setSingleShot(True)
        pane.watch.setInterval(GIVE_UP_MS)
        pane.watch.timeout.connect(lambda: self._gave_up(pane))
        pane.retry = QTimer(pane)
        pane.retry.setSingleShot(True)
        pane.retry.timeout.connect(lambda: self._start_again(pane))
        pane.frozen = QTimer(pane)
        pane.frozen.setSingleShot(True)
        pane.frozen.setInterval(FROZEN_MS)
        pane.frozen.timeout.connect(lambda: self._froze(pane))
        self.panes.append(pane)
        pane.setParent(self.view)
        self.view.arrange()
        return pane

    def listen(self, pane, schedule):
        """What the pane's mpv reports goes to the window while it is selected."""
        host = self.host

        def tell(window, behind):
            def report():
                if pane is self.selected:
                    window()
                elif pane in self.panes:
                    behind(pane)
                # Otherwise it was closed while the report was on its way, and may be deleted.
            return report

        started = tell(host._on_playback_started, self._started)

        def plays():
            if pane in self.panes:
                pane.playing_since, pane.filling = time.monotonic(), False
                # Filling the buffer before the first picture is no stall, nor is one of the channel before.
                pane.stalls = Stalls()
                pane.watch.stop()
                started()

        def waits(on):
            if pane in self.panes:
                state = pane.player.buffering() if on else None
                # What was asked for before the start is no stall.
                if state is None or not state.starting:
                    pane.stalls.waits(on, time.monotonic())
                self._waits_for_data(pane, on, state)
                if pane is self.selected:
                    host.sync_buffering()
                else:
                    self.show()

        pane.player.set_handlers(
            plays,
            tell(host._on_playback_stopped, self._stopped),
            schedule,
            on_error=tell(host._on_playback_failed, self._failed),
            on_waiting=waits,
        )

    def _open(self):
        """A new pane, or None when it could not be made. The others play on."""
        pane = None
        try:
            player, surface = self._make()
            pane = self._new_pane(player, surface)
            player.attach(surface)
            player.set_muted(True)
            self.listen(pane, self.host._player_callback.emit)
            surface.show()
        except Exception as error:
            print(f'Debug: Could not open a pane: {error}')
            if pane is not None:
                self.panes.remove(pane)
                pane.hide()
                self._put_away(pane)
                self.view.arrange()
            self.host.statusbar.showMessage("Another pane could not be opened")
            return None
        return pane

    # A grid that was chosen

    def _forget_grid(self):
        self._wanted, self.view.grid = 0, None
        self._growing.stop()

    def set_grid(self, rows, columns):
        """Have ``rows`` by ``columns`` panes. Those without a channel go first when there are too many."""
        count = rows * columns
        if not self.room()[0] or count > MOST:
            return
        spare = sorted(reversed(self.panes), key=lambda pane: (self.is_busy(pane), pane is self.sounding, pane is self.selected))
        for pane in spare[:max(0, len(self.panes) - count)]:
            self.close(pane)
        self._forget_grid()
        self.expanded = False
        if count > 1:
            self._wanted, self.view.grid = count, (rows, columns)
            self._growing.start()
        self.show()

    def fit(self):
        """The same panes, laid out by themselves again."""
        self._forget_grid()
        self.expanded = False
        self.show()

    def _grow(self):
        if self.host._closing or len(self.panes) >= self._wanted or not self.room()[0]:
            self._wanted = 0
            return
        if self._open() is None:
            self._forget_grid()
            self.show()
            self.host.sync_split_button()
            return
        if self.is_busy(self.selected) and not self.expanded:
            # The next channel goes to the first empty one.
            self.select(next(pane for pane in self.panes if not self.is_busy(pane)))
        else:
            # The start screen lies over the panes until it is told that there are several.
            self.host.pane_selected()
        self.show()
        self.host.sync_split_button()
        self._growing.start()

    def select(self, pane):
        host, old = self.host, self.selected
        if pane is old or pane not in self.panes:
            return
        host._stop_start_watch()
        host._set_playback_spinner(False)
        old.state = {name: getattr(host, name) for name in STATE}
        old.problem = host.start.broken[2] if host.start.broken is not None else old.problem
        host.start.broken = None
        # One that is started again by itself has its time already.
        if old.state['_awaiting_playback'] and not old.tries:
            old.watch.start()
        if not pane.tries:
            pane.watch.stop()
        self.selected = pane
        for name, value in pane.state.items():
            setattr(host, name, value)
        if self.is_busy(pane):
            self.sound_here()
        self.show()
        host.pane_selected()

    def close(self, pane):
        if not self.split or pane not in self.panes:
            return
        self._forget_grid()
        self.expanded = False
        host = self.host
        place = self.panes.index(pane)
        if pane is self.selected:
            host.stop_playback()
            self.select(self.panes[place - 1 if place else 1])
        elif pane.state['_recording_on'] is not None:
            host.keep_position_of(pane.state['_recording_place'], pane.player.position())
        elif pane.state['_media_on'] is not None:
            host.media.pane_left(pane, CLOSED)
        pane.watch.stop()
        pane.retry.stop()
        pane.frozen.stop()
        self.panes.remove(pane)
        if pane is self.sounding:
            self.sound_here()
        pane.hide()
        self._put_away(pane)
        if not self.split:
            self.sound_here()
        self.show()
        host.pane_selected()

    def _put_away(self, pane):
        """Its graphics go here, where they were made. mpv may take a while to end, which nobody waits for."""
        player = pane.player
        player.set_handlers(None, None, None)
        try:
            player.stop()
        except Exception as error:
            print(f'Debug: Could not stop the player of a pane: {error}')
        try:
            player.detach()
        except Exception as error:
            # mpv must not end while its renderer may be left: this one stays, without a picture.
            print(f'Debug: Could not free the graphics of a pane, its player is left: {error}')
            pane.deleteLater()
            return
        pane.deleteLater()

        def end():
            try:
                player.close()
            except Exception as error:
                print(f'Debug: Could not close the player of a pane: {error}')
            self._closing.discard(threading.current_thread())

        thread = threading.Thread(target=end, name='pane-player', daemon=True)
        self._closing.add(thread)
        thread.start()

    def close_others(self):
        """Only the selected pane stays, as before a Chromecast takes over or the window goes."""
        self._forget_grid()
        for pane in [pane for pane in self.panes if pane is not self.selected]:
            self.close(pane)

    def finish(self, timeout=5):
        """Wait for the players that are ending, ``timeout`` seconds for all of them together."""
        deadline = time.monotonic() + timeout
        for thread in list(self._closing):
            thread.join(max(0, deadline - time.monotonic()))
        left = sum(thread.is_alive() for thread in list(self._closing))
        if left:
            print(f'Debug: {left} players of panes did not end in time')

    # Sound

    def sound_here(self):
        """The selected pane is heard, and no other."""
        self.sounding = self.selected
        for pane in self.panes:
            if pane is not self.sounding:
                pane.player.set_muted(True)
        if self.host.cast_manager.is_connected:
            return
        self.heard.set_volume(self.host.config['volume'])
        self.heard.set_muted(self.host.mute_btn.isChecked())

    # Panes that are not selected

    def play_behind(self, pane, address, headers=None, error=None, start=0):
        """The address of what was asked for before another pane was selected."""
        pane.state['_resolving'] = None
        if error is not None:
            print(f'Debug: Could not start a pane: {error}')
            self._failed(pane)
            return
        host = self.host
        more = {name: value for name, value in (('headers', headers), ('start', start)) if value}
        try:
            pane.player.set_languages(*host.languages_from(pane.state['_playback_server']))
            if pane.state['_playback_channel'] is not None:
                pane.player.set_buffering(*host.buffering_seconds())
            pane.player.play(address, **more)
        except Exception as problem:
            print(f'Debug: Could not start a pane: {problem}')
            self._failed(pane)
            return
        channel = pane.state['_playback_channel']
        if channel is not None:
            pane.state['_stream'] = host.new_stream(channel, address)

    def _started(self, pane):
        pane.watch.stop()
        pane.state.update(_awaiting_playback=False, _playback_active=True)
        if pane.state['_stream'] is not None:
            pane.state['_stream']['started'] = True
        self.host.media.pane_started(pane)
        pane.problem = ''
        self.show()

    def _failed(self, pane):
        if pane is self.selected or not self.is_busy(pane):
            return
        if pane.tries and self.reconnect(pane):
            return
        channel, row, media = pane.state['_playback_channel'], pane.state['_recording_on'], pane.state['_media_on']
        name = (channel.name if channel is not None else row.title if row is not None
                else media.name if media is not None else 'This')
        self._end(pane, f'{name} does not play right now.', FAILED)

    def _stopped(self, pane):
        # As with one player, a channel's output may go for a moment; a recording comes to its end.
        if pane.state['_media_on'] is not None and pane.state['_playback_active'] and not pane.player.is_playing():
            # A movie ran out. It is never started again by itself.
            pane.tried = None
            self._end(pane, self.host.media.pane_ended(pane))
        elif pane.state['_recording_on'] is not None and pane.state['_playback_active'] and not pane.player.is_playing():
            self.host.keep_position_of(pane.state['_recording_place'], None)
            pane.tried = None
            self._end(pane, f"{pane.state['_recording_on'].title} has ended")
        elif pane.state['_playback_channel'] is not None and pane.state['_playback_active'] and not pane.player.is_playing():
            if pane.player.has_an_end():
                pane.tried = None
                self._end(pane, f"{pane.state['_playback_channel'].name} has ended")
            elif not self.reconnect(pane):
                self._failed(pane)

    # A live channel that ended by itself

    def reconnect(self, pane):
        """Start the pane's channel again in a while. False when it was tried often enough.

        It keeps its place among the streams of its provider meanwhile. Whatever
        else is started or stopped in the pane changes the number of its start,
        which ends this.
        """
        host = self.host
        if host._closing or host.cast_manager.is_connected or self.state(pane, '_playback_channel') is None:
            return False
        since, pane.playing_since = pane.playing_since, None
        if since is not None and time.monotonic() - since >= STEADY_SECONDS:
            pane.tries = 0
        if pane.tries >= len(RETRY_SECONDS):
            return False
        pane.watch.stop()
        pane.player.stop()
        # Not all panes of a server that was gone ask at once.
        delay = RETRY_SECONDS[pane.tries] * random.uniform(1, 1.25)
        pane.tries += 1
        pane.retry_of = self.state(pane, '_play_generation') + 1
        self._put(pane, _play_generation=pane.retry_of, _resolving=None, _awaiting_playback=True, _playback_active=False)
        pane.retry.start(round(delay * 1000))
        if pane is self.selected:
            host.show_reconnecting()
        else:
            self.show()
        return True

    def _waits_for_data(self, pane, on, state=None):
        """The pane's picture stands still, or goes on. ``state`` is how far its player has come."""
        generation = self.state(pane, '_play_generation')
        if not on:
            pane.frozen.stop()
            if pane.filling:
                # Only now it plays: the wait must not count as time that went well.
                pane.filling, pane.playing_since = False, time.monotonic()
            return
        if state is not None and state.starting:
            pane.filling, pane.playing_since = True, None
        if not pane.frozen.isActive() or pane.frozen_of != generation:
            pane.frozen_of = generation
            pane.waited_since, pane.filled = time.monotonic(), 0.0
            pane.frozen.start(FROZEN_MS)

    def _still_fills(self, pane):
        """Whether data still comes in for a picture that stands still, within reason. It is then left alone for longer."""
        state = pane.player.buffering()
        if state is None:
            return False
        left = max(FROZEN_MS / 1000, FILL_TIMES * state.target) - (time.monotonic() - pane.waited_since)
        if state.seconds - pane.filled < 1 or left <= 0:
            return False
        pane.filled = state.seconds
        pane.frozen.start(max(1, min(FROZEN_MS, round(left * 1000))))
        return True

    def _froze(self, pane):
        """The picture stood still for too long: a live channel is started again, as one that ended."""
        host = self.host
        if (pane not in self.panes or host._closing or host.cast_manager.is_connected or not self.is_busy(pane)
                or self.state(pane, '_play_generation') != pane.frozen_of or self.state(pane, '_playback_channel') is None):
            return
        if pane.player.is_paused() or not self.state(pane, '_playback_active'):
            # Paused by the user, or without a first picture yet, which has a wait of its own.
            pane.waited_since = time.monotonic()
            pane.frozen.start(FROZEN_MS)
            return
        if pane.player.has_an_end():
            # A film would begin again at its start.
            return
        if self._still_fills(pane):
            return
        print('Debug: A channel got no picture for too long, starting it again')
        if not self.reconnect(pane):
            pane.player.stop()
            self._lost(pane)

    def _put(self, pane, **values):
        if pane is self.selected:
            for name, value in values.items():
                setattr(self.host, name, value)
        else:
            pane.state.update(values)

    def _still_waits(self, pane):
        return (pane in self.panes and not self.host._closing and not self.host.cast_manager.is_connected
                and self.state(pane, '_play_generation') == pane.retry_of and self.state(pane, '_awaiting_playback'))

    def _start_again(self, pane):
        if not self._still_waits(pane):
            return
        host, channel, start = self.host, self.state(pane, '_playback_channel'), pane.retry_of
        # The channel's own, whichever source is shown by now.
        source = self.state(pane, '_playback_server')

        def removed():
            pane.tries = len(RETRY_SECONDS)
            self._lost(pane)

        def answered(stream, error):
            if not self._still_waits(pane) or pane.retry_of != start:
                return
            if host.sources.find(source) is None:
                removed()
                return
            if error is None:
                try:
                    pane.player.set_languages(*host.languages_from(source))
                    pane.player.set_buffering(*host.buffering_seconds())
                    pane.player.play(stream.url, **({'headers': stream.headers} if stream.headers else {}))
                    self._put(pane, _stream=host.new_stream(channel, stream.url))
                    pane.watch.start()
                    return
                except Exception as problem:
                    error = problem
            print(f'Debug: Could not start a channel again: {error}')
            self._lost(pane)

        if not host.ask_address(source, channel, answered):
            removed()

    def _lost(self, pane):
        if pane is self.selected:
            self.host._on_playback_failed()
        else:
            self._failed(pane)

    def _gave_up(self, pane):
        """No picture for too long."""
        if pane is not self.selected or (pane.tries and self.state(pane, '_awaiting_playback')):
            # Its connection may still be open, and would count for the provider.
            pane.player.stop()
            self._lost(pane)

    def _end(self, pane, words, why=PREEMPTED):
        """The pane plays no more and says ``words``. ``why`` is for a movie, whose place is kept."""
        self.host.media.pane_left(pane, why)
        pane.watch.stop()
        pane.retry.stop()
        kept = pane.state['_play_generation'] + 1
        pane.state = dict(IDLE, player=pane.player, video_frame=pane.surface, _play_generation=kept)
        pane.player.stop()
        pane.problem = words
        if pane is self.sounding:
            self.sound_here()
        self.show()

    def stop_one_of(self, source, words):
        """End a pane in the background that plays from ``source``. False when there is none."""
        for pane in self.panes:
            if pane is not self.selected and self.is_busy(pane) and pane.state['_playback_server'] == source:
                self._end(pane, words)
                return True
        return False

    # Once more

    def remember_start(self):
        """The selected pane starts something: what, for when it does not work."""
        host = self.host
        self.selected.problem = ''
        self.selected.tries, self.selected.playing_since = 0, None
        self.selected.retry.stop()
        self.selected.watch.stop()
        self.selected.tried = host._playback_server, host._playback_channel, host._recording_on, host._media_on

    def try_again(self, pane):
        if pane not in self.panes or pane.tried is None or self.is_busy(pane):
            return
        host = self.host
        source, channel, recording, media = pane.tried
        self.select(pane)
        if media is not None:
            host.play_media_again(source, media)
        elif recording is not None:
            kept = host.config['recording_positions'].get(host.recording_key(recording))
            host.play_recording(recording, start=kept[0] if kept else 0)
        elif source == host._channels_server:
            host.play_channel_by_data(channel)
        else:
            host.watch_on(source, channel_key(channel), channel.name)

    # What is seen

    @property
    def can_expand(self):
        return self.split and not self._in_corner

    def expand(self, on):
        """The selected pane takes the whole player, or gives the others their places back. They play on meanwhile."""
        on = bool(on) and self.split
        if on == self.expanded:
            return
        self.expanded = on
        self.show()
        # It lies over the selected picture.
        self.host.playback_spinner.setGeometry(self.picture_rect())
        self.host.sync_buffering()

    def _expand_clicked(self, pane):
        if pane in self.panes:
            on = not self.expanded
            self.select(pane)
            self.expand(on)

    def show(self):
        split = self.split
        # Nothing lies over a single picture that fills the screen.
        bare = self.expanded and self.host.is_fullscreen
        for number, pane in enumerate(self.panes, start=1):
            chosen = pane is self.selected
            pane.show_edge(split and not self.expanded, pane is self._over if self._over is not None else chosen)
            channel, media = self.state(pane, '_playback_channel'), self.state(pane, '_media_on')
            name = channel.name if channel is not None else media.name if media is not None else ''
            pane.show_buttons(split and not bare, self.can_expand and not bare, self.expanded)
            pane.close_btn.setAccessibleName(f'Close pane {number}')
            pane.expand_btn.setAccessibleName("Show all panes" if self.expanded else f'Expand pane {number}')
            if split:
                describe(pane.surface, f"Pane {number}: {name or 'nothing playing'}")
            pane.say(*self._words(pane, chosen, name), again=self._again(pane))
        self.view.alone = self.selected if self.expanded or self._in_corner else None
        self.view.arrange()

    def _again(self, pane):
        """The name of what can be tried once more in a pane, or nothing."""
        if not self.split or not pane.problem or pane.tried is None or pane is self._over or self.is_busy(pane):
            return ''
        _source, channel, recording, media = pane.tried
        return (channel.name if channel is not None else recording.title if recording is not None
                else media.name if media is not None else '')

    def _words(self, pane, chosen, name):
        dragged = self.host.channel_model.dragged
        if pane is self._over and dragged is not None:
            return f'Play {dragged.name} here', self.is_busy(pane)
        if not self.split:
            return '', False
        if self.is_busy(pane):
            waiting = self.state(pane, '_awaiting_playback')
            starting = 'Reconnecting' if pane.tries else 'Starting'
            if not waiting and not chosen:
                state = pane.player.buffering()
                if state is not None and state.target > 1:
                    return f'Buffering: {name}', True
            return (f'{starting}: {name}' if waiting and not chosen else ''), False
        return pane.problem or ("Double-click a channel or drag it here" if chosen else "Drag a channel here"), False

    def show_problem(self, text):
        """In the selected pane. False with one pane, where the whole player says it."""
        self.selected.problem = text
        if self.split:
            self.show()
        return self.split

    def show_alone(self, on):
        """In the corner of the guide there is room for one."""
        self._in_corner = bool(on)
        self.show()

    # A channel dragged here

    def dragged(self, event):
        """True when the event was about a channel that is dragged over the player."""
        kind = event.type()
        if kind == QEvent.Type.DragLeave:
            self._over = None
            self.show()
            return True
        if not event.mimeData().hasFormat(CHANNEL_MIME) or self.host.channel_model.dragged is None:
            return False
        pane = next((pane for pane in self.panes if pane.isVisible()
                     and pane.geometry().contains(event.position().toPoint())), self.selected)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if kind != QEvent.Type.Drop:
            if pane is not self._over:
                self._over = pane
                self.show()
            return True
        self._over = None
        self.show()
        channel, self.host.channel_model.dragged = self.host.channel_model.dragged, None

        def play():
            if pane in self.panes and not self.host._closing:
                self.select(pane)
                self.host.play_channel_by_data(channel)

        # The list still has the mouse until the drop is over.
        QTimer.singleShot(0, play)
        return True
