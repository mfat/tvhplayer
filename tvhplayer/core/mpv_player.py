"""libmpv engine. The window passes a URL and an OpenGL video widget.

mpv runs with ``vo=libmpv``: it opens no window of its own. The widget owns
the OpenGL context and asks this engine for a render context once it has one.
"""

from __future__ import annotations

import locale
from pathlib import Path
from time import monotonic

from .buffer_recorder import BufferRecorder
from .languages import LANGUAGE_AUTO, SUBTITLES_OFF, language_codes, language_name
from .player import (
    BITRATE_MAX, NO_BUFFERING, Buffering, BufferRecordingPoint, DEINTERLACE_AUTO, DEINTERLACE_MODES, DEINTERLACE_OFF, DEINTERLACE_ON,
    HARDWARE_DECODING_DEFAULT, HARDWARE_DECODING_MODES, NO_TRACK, Player, Timeshift,
    Elapsed,
    Position,
)
from .proxy import hide_http_proxy, stream_proxy
from .video_quality import edition_with_picture, foreign_audio, matching_audio, variants

MPV_OPTIONS = {
    'vo': 'libmpv',
    'hwdec': HARDWARE_DECODING_DEFAULT,
    # A player inside the app: no mpv keys, controls, scripts or config files.
    'input_default_bindings': False,
    'input_vo_keyboard': False,
    'load_scripts': False,
    'config': False,
    'idle': True,
    'keep_open': False,
    'audio_client_name': 'TVHplayer',
    # Deliver frames at their display time: the Qt widget explicitly disables
    # the render API's blocking timing wait to keep the UI responsive.
    'video_timing_offset': 0,
}
CODEC_NAMES = {
    'ac3': 'Dolby Digital', 'eac3': 'Dolby Digital Plus', 'aac': 'AAC', 'aac_latm': 'AAC', 'mp2': 'MP2', 'mp3': 'MP3',
    'dvb_subtitle': 'DVB', 'dvb_teletext': 'Teletext',
}
# mpv's built-in Lua scripts, which load_scripts does not cover. A libmpv built
# without Lua, as in the Flatpak, has neither the scripts nor these options.
LUA_SCRIPT_OPTIONS = {'osc': False, 'ytdl': False}
DEINTERLACE_VALUES = {DEINTERLACE_AUTO: 'auto', DEINTERLACE_ON: 'yes', DEINTERLACE_OFF: 'no'}
# Seconds of stream ffmpeg reads to learn the tracks; 0 leaves it to ffmpeg. Much
# shorter can leave a sound track without the details it needs to play.
FAST_START_ANALYZE_SECONDS = 0.5
# A file that says it is this long when its first picture comes is a film, and no live channel.
FILM_SECONDS = 60
# mpv's own buffer sizes, used again when timeshift leaves the disk.
MEMORY_AHEAD_BYTES = '150MiB'
MEMORY_BEHIND_BYTES = '50MiB'
# Go live waits for this much buffer before seeking. The on-screen delay does
# not use it: a channel that delivers packets in batches sits this far ahead
# of the picture the whole time it is playing live.
LIVE_SLACK_SECONDS = 3.0
# Stop this short of the newest cached packet, and this close to the live
# edge still counts as caught up.
LIVE_MARGIN_SECONDS = 1.0


class MpvPlayer(Player):
    """libmpv drawing into the window's OpenGL video widget."""

    def __init__(self):
        super().__init__()
        import mpv

        self._mpv_module = mpv
        self._surface = None
        self._hardware_decoding = MPV_OPTIONS['hwdec']
        self._deinterlace = DEINTERLACE_AUTO
        self._last_buffered = None
        self._live_clock = None
        self._timeshift_active = False
        self._timeshift_store = (None, 0)
        self._disk_limit = 0
        self._watches_disk = False
        self._stream_serial = 0
        # mpv's number for what plays, None after a stop, and the last one it gave.
        self._entry = None
        self._newest_entry = 0
        # The entry mpv opened last, known on its event thread only.
        self._started_entry = 0
        self._quality_properties = {}
        self._quality_request = None
        # The quality asked for last of the stream that plays, which mpv may not have changed to yet.
        self._quality_asked = None
        # The quality streams start with, as in Settings.
        self._bitrate = BITRATE_MAX
        self._languages = (LANGUAGE_AUTO, LANGUAGE_AUTO)
        self._buffer_recorder = None
        # Set by play(); the first picture of that stream reports playback started.
        self._waiting_for_picture = False
        # What to gather of the next stream, and of the one that plays: before it runs, and once it ran out.
        self._next_buffering = self._buffering = NO_BUFFERING
        # Seconds mpv waits for now, how far it is in percent, and whether it waits.
        self._fill_target, self._fill_percent, self._filling = 1, 0, False
        # Whether the stream has yet to gather what it starts with.
        self._first_fill = False
        # How far going to live stays from the newest data, so that what was gathered is not lost.
        self._live_margin = LIVE_MARGIN_SECONDS
        self._shutting_down = False
        # What mpv says of the stream that plays, for has_an_end().
        self._kind = None
        # The proxy goes to mpv per stream, so a local or LAN server is reached directly.
        hide_http_proxy()
        # QApplication sets the numeric locale from the desktop; libmpv refuses anything but C.
        locale.setlocale(locale.LC_NUMERIC, 'C')
        self._mpv = mpv.MPV(log_handler=_log, loglevel='warn', **MPV_OPTIONS)
        # Set after creation: an unknown option at creation leaves a running mpv behind.
        for name, value in LUA_SCRIPT_OPTIONS.items():
            try:
                self._mpv[name] = value
            except AttributeError:
                pass
        self._mpv.register_event_callback(self._on_event)
        self._paused = False
        self._mpv.observe_property('pause', self._on_pause)
        self._mpv.observe_property('paused-for-cache', self._on_cache_wait)
        self._mpv.observe_property('cache-buffering-state', self._on_fill)
        self._mpv.observe_property('core-idle', self._on_idle)
        for name in ('track-list', 'edition-list', 'current-edition'):
            self._mpv.observe_property(name, self._on_quality_property)

    def attach(self, surface):
        """``surface`` is the video widget. It creates the render context when its GL context exists."""
        self._surface = surface
        surface.bind(self)

    def detach(self):
        """Give the video widget back its graphics, in the UI thread. The player can then be closed in another."""
        surface, self._surface = self._surface, None
        if surface is not None:
            surface.release()
            # Painted once more, it would ask the player that is closing for new graphics.
            surface.bind(None)

    def create_render_context(self, get_proc_address, wl_display=None):
        """Called by the video widget with its OpenGL context current.

        ``get_proc_address(name: bytes) -> int`` looks up an OpenGL function.
        ``wl_display`` lets mpv open VA-API on Wayland, so decoded frames stay on the GPU.
        """
        mpv = self._mpv_module
        # Kept on self: ctypes does not hold the C callback alive on its own.
        self._proc_address = mpv.MpvGlGetProcAddressFn(lambda _ctx, name: get_proc_address(name) or None)
        params = {}
        if wl_display:
            params['wl_display'] = wl_display
        return mpv.MpvRenderContext(
            self._mpv, 'opengl', opengl_init_params={'get_proc_address': self._proc_address}, **params
        )

    def _on_event(self, event):
        """On mpv's event thread. mpv names the playlist entry each file came from."""
        mpv = self._mpv_module
        kind = event.event_id.value
        if kind == mpv.MpvEventID.START_FILE:
            self._quality_properties = {}
            self._started_entry = event.data.playlist_entry_id
        elif kind == mpv.MpvEventID.PLAYBACK_RESTART:
            # Also comes after each seek; only the first picture is news.
            if self._waiting_for_picture:
                self._report(self._started_entry, '_on_playing')
        elif kind == mpv.MpvEventID.END_FILE:
            reason = event.data.reason
            if reason == mpv.MpvEventEndFile.ERROR:
                self._report(event.data.playlist_entry_id, '_on_error')
            elif reason in (mpv.MpvEventEndFile.EOF, mpv.MpvEventEndFile.ABORTED):
                # Both end playback. Only one that ran out may count a movie as watched.
                self._report(event.data.playlist_entry_id, '_on_stopped', reason == mpv.MpvEventEndFile.EOF)

    def _report(self, entry, handler, ran_out=False):
        """Tell the window about playlist entry ``entry``, if that is still what plays when the window hears it.

        Events wait in mpv's queue and again in the window's. A channel chosen
        meanwhile must not get the previous one's first picture, error or end,
        and a window or pane that stopped listening must not be called at all.
        """
        if getattr(self, handler) is None:
            return

        def report():
            callback = getattr(self, handler)
            # Entries only count up. A playlist file is replaced by its own, later entries.
            if callback is None or self._entry is None or entry < self._entry:
                return
            if handler == '_on_playing':
                if not self._waiting_for_picture:
                    return
                self._waiting_for_picture = False
                self._kind = self._mpv.command_async(
                    'expand-text', '${=seekable} ${=partially-seekable} ${=file-size:none} ${=duration:none} ${file-format}')
            elif handler == '_on_error':
                self._waiting_for_picture = False
            elif handler == '_on_stopped':
                self.ran_out = ran_out
            callback()

        self._emit(report)

    def play(self, url: str, headers=None, start: float = 0):
        if self._shutting_down:
            return
        self._stop_buffer_recording()
        self._stream_serial += 1
        self._entry = self._kind = self._quality_asked = None
        self.ran_out = False
        self._configure_timeshift_store()
        self._configure_buffering()
        self._waiting_for_picture = True
        self._mpv['http-proxy'] = stream_proxy(url)
        # A native list preserves commas in values. Clear on every switch so a
        # provider's cookies cannot follow the user to the next channel.
        self._mpv['http-header-fields'] = [f'{key}: {value}' for key, value in (headers or {}).items()]
        # mpv keeps pause across files; a new channel always starts playing.
        self._mpv.pause = False
        self._last_buffered = None
        self._live_clock = None
        self._timeshift_active = False
        self._mpv['hwdec'] = self._hardware_decoding
        # mpv keeps a track chosen by hand for the next stream, where the same
        # number is another language; every stream starts from the languages.
        audio, subtitles = self._languages
        self._mpv['alang'] = ','.join(language_codes(audio))
        self._mpv['slang'] = ','.join(language_codes(subtitles))
        self._mpv['aid'] = 'auto'
        self._mpv['sid'] = 'no' if subtitles == SUBTITLES_OFF else 'auto'
        self._mpv['sub-delay'] = 0
        self._mpv['speed'] = 1.0
        # Only a recording that is gone on with begins elsewhere than at its start.
        self._mpv['start'] = f'{start:.3f}' if start else 'none'
        # Whatever mpv reports before it has answered is newer than the last entry.
        self._entry = self._newest_entry + 1
        # python-mpv's loadfile() drops the answer, which has the entry's number.
        self._entry = self._newest_entry = self._mpv.command('loadfile', url)['playlist_entry_id']

    def stop(self):
        self._stop_buffer_recording()
        self._stream_serial += 1
        self._entry = None
        self._waiting_for_picture = False
        self._last_buffered = None
        self._live_clock = None
        self._timeshift_active = False
        self._filling = False
        self._mpv.command('stop')
        self._mpv.pause = False

    def is_playing(self) -> bool:
        try:
            return not self._mpv.idle_active
        except Exception:
            return False

    def set_volume(self, value: int):
        self._mpv.volume = max(0, min(100, int(value)))

    def is_muted(self) -> bool:
        return bool(self._mpv.mute)

    def set_muted(self, muted: bool):
        self._mpv.mute = bool(muted)

    def _on_quality_property(self, name, value):
        # Publish a snapshot from mpv's event thread for the quality menu.
        self._quality_properties = {**self._quality_properties, name: value}
        if name == 'track-list' or edition_with_picture(self._quality_properties, self._bitrate) is None:
            return
        entry = self._started_entry

        def report():
            edition = edition_with_picture(self._quality_properties, self._bitrate)
            # Once for each stream: a choice of the user's comes after it.
            if (edition is not None and self._quality_asked is None and not self._shutting_down
                    and self._entry is not None and self._entry <= entry == self._started_entry):
                self._quality_asked = edition
                self._mpv.command_async('set', 'file-local-options/edition', str(edition))

        self._emit(report)

    def _quality_snapshot(self):
        if self._shutting_down or self._entry is None or self._started_entry < self._entry:
            return {}
        # A running dump-cache is writing the current tracks to one file.
        if self._buffer_recorder is not None and self._buffer_recorder.is_running:
            return {}
        return self._quality_properties

    def video_qualities(self):
        choices, current, _ = variants(self._quality_snapshot())
        return choices, current

    def set_video_quality(self, quality_id):
        properties = self._quality_snapshot()
        choices, current, option = variants(properties)
        if quality_id not in dict(choices):
            return False
        # What was asked for just before may not show yet. It must not win over this.
        unsettled = self._quality_asked not in (None, current)
        audio = matching_audio(properties['track-list'], quality_id, unsettled) if option == 'vid' else None
        if quality_id == current and not unsettled and audio is None:
            return True
        changes = [(option, quality_id)]
        if audio is not None:
            changes.append(('aid', audio))
        self._quality_asked = quality_id

        # File-local options are restored by mpv even when a playlist advances
        # without a new call to play().
        entry, request = self._started_entry, object()
        self._quality_request = request

        def failed():
            if (not self._shutting_down and self._entry is not None and self._entry <= entry == self._started_entry
                    and self._quality_request is request):
                self._quality_request = self._quality_asked = None
                self._keep_gathered()
                self.show_message("Could not change video quality.")

        def finished(reply):
            if not self._shutting_down and not reply.cancelled() and reply.exception() is not None:
                self._emit(failed)

        again = self._gather_again()
        try:
            for name, value in changes:
                reply = self._mpv.command_async('set', 'file-local-options/' + name, str(value))
                reply.add_done_callback(finished)
            if again and option == 'vid':
                # mpv waits after a seek, and not after a change of track. A live stream
                # that cannot seek runs out at once, and waits then.
                self._mpv.command_async('seek', '0', 'relative', 'exact')
        except (AttributeError, OSError, RuntimeError, SystemError, ValueError):
            self._quality_request = self._quality_asked = None
            self._keep_gathered()
            return False
        return True

    def audio_tracks(self):
        return self._tracks('audio')

    def audio_track(self):
        return _track_id(self._mpv.aid)

    def set_audio_track(self, track_id):
        if int(track_id) not in foreign_audio(self._mpv.track_list or []):
            self._mpv.aid = int(track_id)

    def subtitle_tracks(self):
        return self._tracks('sub')

    def subtitle_track(self):
        return _track_id(self._mpv.sid)

    def set_subtitle_track(self, track_id):
        self._mpv.sid = 'no' if int(track_id) == NO_TRACK else int(track_id)

    def _tracks(self, kind):
        tracks, listed = [], self._mpv.track_list or []
        foreign = foreign_audio(listed) if kind == 'audio' else ()
        for track in listed:
            if track.get('type') != kind or track.get('id') in foreign:
                continue
            track_id = int(track['id'])
            language = language_name(track.get('lang'))
            parts = [part for part in (str(track.get('title') or ''), language) if part]
            if track.get('visual-impaired') and language != 'Audio description':
                parts.append('Audio description')
            if track.get('hearing-impaired'):
                parts.append('Hard of hearing')
            if track.get('forced'):
                parts.append('Forced')
            tracks.append((track_id, ' - '.join(parts), str(track.get('codec') or '')))
        names = [name for _id, name, _codec in tracks]
        labels = []
        for track_id, name, codec in tracks:
            if not name:
                name = f'Track {track_id}'
            elif names.count(name) > 1:
                # Two alike differ by format, as stereo and surround sound do, or else by number.
                codecs = [c for _id, n, c in tracks if n == name]
                name += f' ({CODEC_NAMES.get(codec, codec)})' if codec and codecs.count(codec) == 1 else f' ({track_id})'
            labels.append((track_id, name))
        return labels

    def set_languages(self, audio, subtitles):
        self._languages = (audio, subtitles)

    def subtitle_delay(self):
        return float(self._mpv['sub-delay'] or 0)

    def set_subtitle_delay(self, seconds):
        self._mpv['sub-delay'] = round(float(seconds), 1)

    def set_subtitle_look(self, scale, position):
        self._mpv['sub-scale'] = float(scale)
        self._mpv['sub-pos'] = int(position)

    def deinterlace(self):
        return self._deinterlace

    def set_deinterlace(self, mode):
        if mode not in DEINTERLACE_MODES:
            return True
        self._deinterlace = mode
        value = DEINTERLACE_VALUES[mode]
        if value == 'auto' and not self._has_deinterlace_auto():
            # mpv before 0.38 (Ubuntu 24.04, the AppImage) has no auto. Its yes
            # leaves progressive pictures alone when VA-API decodes, as auto does.
            value = 'yes'
        self._mpv.deinterlace = value
        return True

    def _has_deinterlace_auto(self):
        try:
            choices = self._mpv.option_info('deinterlace').get('choices') or ()
        except Exception:
            return True
        return 'auto' in choices

    def set_hardware_decoding(self, mode):
        if mode not in HARDWARE_DECODING_MODES:
            raise ValueError(f'Unknown hardware decoding mode: {mode}')
        # Defer changing the decoder: a runtime change can seek a live stream.
        self._hardware_decoding = mode

    def set_fast_start(self, on):
        self._mpv['demuxer-lavf-analyzeduration'] = FAST_START_ANALYZE_SECONDS if on else 0

    def set_stream_bitrate(self, bitrate):
        self._bitrate = bitrate
        self._mpv['hls-bitrate'] = bitrate

    def set_buffering(self, start, again):
        self._next_buffering = (start, again)

    def _configure_buffering(self):
        self._buffering, self._next_buffering = self._next_buffering, NO_BUFFERING
        start, again = self._buffering
        self._first_fill = start > 0
        self._filling = False
        self._live_margin = max(LIVE_MARGIN_SECONDS, start)
        self._mpv['cache-pause-initial'] = self._first_fill
        self._wait_for(start or again)

    def _wait_for(self, seconds):
        self._fill_target = seconds
        self._mpv['cache-pause-wait'] = seconds

    def buffering(self):
        if not self._filling:
            return None
        return Buffering(self._fill_target * self._fill_percent / 100, self._fill_target, self._first_fill)

    def play_now(self):
        if self._filling:
            # mpv looks at this again each time data comes in.
            self._wait_for(NO_BUFFERING[1])
            self._live_margin = LIVE_MARGIN_SECONDS

    def _on_fill(self, _name, percent):
        """On mpv's event thread."""
        self._fill_percent = max(0, min(100, int(percent or 0)))

    def _on_idle(self, _name, idle):
        """On mpv's event thread, when the picture begins to move and when it stands still.

        mpv says nothing of a wait that is over at once, nor of one it left out for a stream that has no times.
        """
        entry = self._started_entry
        if idle is not False or not self._first_fill:
            return

        def report():
            if self._first_fill and not self._filling and self._entry is not None and entry >= self._entry:
                self._filled()

        self._emit(report)

    def buffering_set(self):
        return self._buffering

    def change_buffering(self, start, again):
        if self._entry is None or (start, again) == self._buffering:
            return
        self._buffering = (start, again)
        if not start:
            self._live_margin = LIVE_MARGIN_SECONDS
            self._filled()
        elif self._first_fill or self._filling or self._waiting_for_picture:
            # It waits, or is about to: only for how long changes.
            self._first_fill = False
            self._gather_again()
        else:
            self._gather_again()
            # mpv waits after a seek, also one to where it is. What is there already is kept.
            self._mpv.command_async('seek', '0', 'relative', 'exact')

    def _gather_again(self):
        """Gather as much as before the start, as when another quality begins with nothing.

        False when that is not asked for, or still goes on.
        """
        start = self._buffering[0]
        if not start or self._first_fill:
            return False
        self._first_fill = True
        self._live_margin = max(LIVE_MARGIN_SECONDS, start)
        self._mpv['cache-pause-initial'] = True
        self._wait_for(start)
        return True

    def _keep_gathered(self):
        """The quality did not change, so nothing was lost."""
        if self._first_fill and not self._filling:
            self._filled()

    def _filled(self):
        """The wait is over. mpv would also gather that much after each seek, so what is for the start ends here."""
        if self._first_fill:
            self._first_fill = False
            self._mpv['cache-pause-initial'] = False
        if self._fill_target != self._buffering[1]:
            self._wait_for(self._buffering[1])

    def _on_pause(self, _name, paused):
        self._paused = bool(paused)

    def _on_cache_wait(self, _name, waiting):
        """On mpv's event thread, when the picture stops for want of data and when it goes on."""
        entry = self._started_entry
        if waiting:
            # Still that of before the wait; mpv says the new one next.
            self._fill_percent = 0
        if self._on_waiting is None:
            return

        def report():
            # As in _report: about what plays now, or nothing.
            if self._on_waiting is None or self._entry is None or entry < self._entry:
                return
            was, self._filling = self._filling, bool(waiting)
            if was and not waiting:
                self._filled()
            self._on_waiting(bool(waiting))

        self._emit(report)

    def is_paused(self):
        return self._paused

    def _buffered(self):
        """``(position, start, end)`` of the buffered stretch being played, or None.

        While a seek or pause settles, mpv can report no position for a moment;
        the last reading stands in for it.
        """
        try:
            if self._mpv is None or self._mpv.idle_active:
                self._last_buffered = None
                return None
            position = self._mpv.time_pos
            state = self._mpv.demuxer_cache_state or {}
            self._keep_disk_limit(state)
        except Exception:
            return self._last_buffered
        ranges = [(r['start'], r['end']) for r in state.get('seekable-ranges') or []]
        here = [] if position is None else [r for r in ranges if r[0] <= position <= r[1] + LIVE_MARGIN_SECONDS]
        if not here:
            return self._last_buffered
        start, end = max(here, key=lambda r: r[1])
        self._last_buffered = (position, start, end)
        return self._last_buffered

    def _keep_disk_limit(self, state):
        if self._disk_limit and state.get('file-cache-bytes', 0) >= self._disk_limit:
            # Disabling writes preserves the existing file and seekable data.
            # The file is released when this channel closes. A little more is
            # written until mpv says how much there is.
            self._disk_limit = 0
            self._mpv.command_async('set', 'cache-on-disk', 'no')

    def _on_cache_state(self, _name, state):
        """On mpv's event thread, also while nobody asks for the timeshift, as in a pane in the background."""
        # Until mpv opens the new stream, this may still be about the one before.
        if self._entry is not None and self._started_entry >= self._entry:
            self._keep_disk_limit(state or {})

    def _live_position(self, buffered):
        """Presentation position of live TV, excluding the demuxer's read-ahead.

        Cache ranges arrive in batches and can run several seconds ahead of
        normal playback. While live, follow the picture. When the user pauses
        or rewinds, advance that reference with a monotonic clock, bounded by
        the footage actually available. Once the edge is waiting on data, the
        next batch continues from there instead of skipping the edge forward.
        """
        position, start, end = buffered
        now = monotonic()
        if not self._timeshift_active:
            self._live_clock = (position, now)
            return position
        anchor, captured = self._live_clock or (position, now)
        live = anchor + max(0.0, now - captured)
        if live > end:
            live = end
        if live < start:
            live = start
        self._live_clock = (live, now)
        return live

    def timeshift(self):
        mpv = self._mpv
        buffered = self._buffered()
        if mpv is None or mpv.idle_active:
            return None
        if buffered is None:
            # Pausing works before a seekable range exists (and on streams
            # without one). Report the real pause state so Resume works too.
            return Timeshift(bool(mpv.pause), 0.0, 0.0)
        position, start, _end = buffered
        live = self._live_position(buffered)
        # Read-ahead past the picture is not time behind live. Only a pause
        # or a rewind, which start the clock above, moves the delay.
        behind = max(0.0, live - position) if self._timeshift_active else 0.0
        return Timeshift(bool(mpv.pause), behind, max(0.0, live - start))

    def set_paused(self, paused):
        if paused and not self._timeshift_active:
            if self._buffered() is not None:
                self._live_position(self._buffered())
            self._timeshift_active = True
        elif not paused and self._timeshift_active:
            buffered = self._buffered()
            # A pause too short to leave the live edge returns to following the
            # picture. A real delay keeps counting from where the picture sits.
            caught_up = buffered is None or self._live_position(buffered) - buffered[0] < LIVE_MARGIN_SECONDS
            if caught_up:
                self._timeshift_active = False
                self._live_clock = None
        self._mpv.pause = bool(paused)

    def buffer_recording_point(self):
        buffered = self._buffered()
        if buffered is None:
            return None
        position, _start, _end = buffered
        return BufferRecordingPoint(self._stream_serial, position, max(0.0, self._live_position(buffered) - position))

    def record_buffer(self, file_path, point):
        mpv = self._mpv
        if mpv is None or mpv.idle_active or point.stream != self._stream_serial:
            raise RuntimeError('The channel changed. Seek back again before recording.')
        # Read fresh ranges: a dialog may have stayed open until the start expired.
        ranges = (mpv.demuxer_cache_state or {}).get('seekable-ranges') or []
        if not any(r['start'] <= point.position <= r['end'] for r in ranges):
            raise RuntimeError('The selected start is no longer buffered. Seek back again before recording.')
        if self._buffer_recorder is not None and self._buffer_recorder.is_running:
            raise RuntimeError('A recording from this timeshift buffer is already running.')
        if Path(file_path).suffix.lower() != '.ts':
            raise ValueError('Timeshift recordings must use MPEG-TS (.ts).')
        future = mpv.command_async('dump-cache', str(max(0.0, point.position)), 'no', str(file_path))
        recorder = BufferRecorder(file_path, future, lambda: mpv.command('dump-cache', '0', '0', ''))
        self._buffer_recorder = recorder
        # Consume packets so a paused player does not fill its forward cache
        # and stop reading the live stream while recording.
        mpv.pause = False
        return recorder

    def _stop_buffer_recording(self):
        if self._buffer_recorder is not None:
            self._buffer_recorder.stop()
            self._buffer_recorder = None

    def skip(self, seconds):
        buffered = self._buffered()
        if buffered is None:
            return False
        position, start, end = buffered
        # Forward stops where live is, and never takes the picture back.
        target = max(start, min(position + seconds, max(end - self._live_margin, min(position, end - LIVE_MARGIN_SECONDS))))
        if abs(target - position) < 0.5:
            return False
        live = self._live_position(buffered)
        self._timeshift_active = bool(self._mpv.pause) or target < live - LIVE_MARGIN_SECONDS
        self._seek_to(target)
        return True

    def go_live(self):
        self._mpv.pause = False
        buffered = self._buffered()
        if buffered is not None and buffered[2] - buffered[0] >= LIVE_SLACK_SECONDS:
            position, _start, end = buffered
            if self._live_margin <= LIVE_MARGIN_SECONDS or end - self._live_margin > position:
                self._seek_to(end - self._live_margin)
        self._timeshift_active = False
        self._live_clock = None

    def _seek_to(self, seconds):
        # mpv counts a negative absolute seek from the end; the buffer can start at -0.0000002.
        self._mpv.command('seek', f'{max(seconds, 0.0):.3f}', 'absolute')

    def set_timeshift_store(self, folder, size_bytes=0):
        self._timeshift_store = (folder, size_bytes)

    def _configure_timeshift_store(self):
        folder, size_bytes = self._timeshift_store
        self._disk_limit = 0
        # In disk mode these bound metadata, not media bytes. Keep RAM bounded
        # independently and use file-cache-bytes to stop disk writes.
        self._mpv['demuxer-max-bytes'] = MEMORY_AHEAD_BYTES
        self._mpv['demuxer-max-back-bytes'] = MEMORY_BEHIND_BYTES
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            self._disk_limit = max(int(size_bytes), 1)
            if not self._watches_disk:
                self._watches_disk = True
                self._mpv.observe_property('demuxer-cache-state', self._on_cache_state)
            self._mpv['cache'] = 'yes'
            self._mpv['demuxer-cache-dir'] = str(folder)
            self._mpv['cache-on-disk'] = True
        else:
            self._mpv['cache-on-disk'] = False
            self._mpv['cache'] = 'auto'
            self._mpv['demuxer-max-bytes'] = MEMORY_AHEAD_BYTES
            self._mpv['demuxer-max-back-bytes'] = MEMORY_BEHIND_BYTES

    def show_message(self, text: str, duration_ms: int = 3000):
        """mpv's on-screen text: drawn into the picture, so it shows in fullscreen too.

        Sent without waiting: while a stream opens, mpv answers late, and the
        window could not draw frames meanwhile.
        """
        self._mpv.command_async('show-text', text, str(int(duration_ms)))

    def log_stats(self):
        if not self.is_playing():
            return
        mpv = self._mpv
        surface = self._surface
        print('mpv Playback Statistics:')
        if surface is not None:
            print(f'Video output: libmpv render API into a Qt OpenGL widget ({surface.platform_name()})')
        print(f'Video codec: {mpv.video_codec}')
        print(f'Hardware decoding: {mpv.hwdec_current or "no"}')
        print(f'Dropped frames: {mpv.frame_drop_count} (decoder: {mpv.decoder_frame_drop_count})')

    def media_info(self):
        # One bounded snapshot on mpv's event thread. Synchronous property reads
        # can wait for the decoder while a stream is opening or stopping.
        return self._mpv.command_async('expand-text', '\n'.join((
            'Resolution: ${video-params/w:Unavailable} × ${video-params/h:Unavailable}',
            'Video codec: ${video-codec:Unavailable}',
            'Pixel format: ${video-params/pixelformat:Unavailable}',
            'Hardware decoding: ${hwdec-current:Unavailable}',
            '',
            'Audio codec: ${audio-codec:Unavailable}',
            'Sample rate: ${audio-params/samplerate:Unavailable} Hz',
            'Audio channels: ${audio-params/channels:Unavailable}',
        )))

    def position(self):
        mpv = self._mpv
        if mpv is None or mpv.idle_active:
            return None
        at, length = mpv.time_pos, mpv.duration
        # A broadcast's clock need not begin at zero, and mpv counts from the file's start.
        return None if at is None or not length else Position(bool(mpv.pause), min(max(at, 0.0), length), length)

    def elapsed(self):
        mpv = self._mpv
        if mpv is None or mpv.idle_active:
            return None
        at = mpv.time_pos
        if at is None:
            return None
        # A live stream is seekable in mpv's own buffer only, which mpv calls partially.
        seekable = bool(getattr(mpv, 'seekable', False)) and not getattr(mpv, 'partially_seekable', False)
        return Elapsed(bool(mpv.pause), max(float(at), 0.0), float(mpv.duration or 0.0), seekable)

    def seek_to(self, seconds):
        self._seek_to(seconds)

    def set_speed(self, speed):
        self._mpv['speed'] = float(speed)

    def has_an_end(self):
        if self._kind is None or not self._kind.done():
            return False
        try:
            seekable, partially, size, length, kind = str(self._kind.result()).split(maxsplit=4)
            length = 0.0 if length == 'none' else float(length)
        except Exception:
            return False
        # A live stream is seekable in mpv's own buffer only. An HLS playlist's size is not its stream's.
        if (seekable == 'yes' and partially != 'yes') or (size != 'none' and kind != 'hls'):
            return True
        # mpv 0.42 tells no size where the server cannot seek. A film's file says how long it is from the start, while
        # a live one is as long as what came in by its first picture. MPEG-TS and HLS do not say, so mpv guesses.
        return length >= FILM_SECONDS and kind not in ('hls', 'mpegts')

    def stream_stats(self):
        # Answered on mpv's event thread, as media_info: a read here could wait for the stream.
        if self._mpv is None:
            return None
        return self._mpv.command_async('expand-text', '\n'.join((
            '${=cache-speed:}', '${=demuxer-cache-duration:}',
            '${=frame-drop-count:}', '${=decoder-frame-drop-count:}')))

    def begin_shutdown(self):
        if self._shutting_down:
            return
        self._shutting_down = True
        super().begin_shutdown()
        self._stream_serial += 1
        self._entry = None
        self._waiting_for_picture = False
        if self._mpv is not None:
            self._mpv.command_async('stop')

    def close(self):
        # Quiesce playback first; native callbacks must not reach a closing Qt window.
        self._shutting_down = True
        self._on_playing = self._on_stopped = self._on_error = self._on_waiting = None
        self._stop_buffer_recording()
        player = self._mpv
        if player is not None:
            try:
                player.command('stop')
            except (OSError, RuntimeError, SystemError):
                # python-mpv raises SystemError for a command that failed.
                pass
        surface, self._surface = self._surface, None
        # Release the GL context (and its live ctypes callback) before the mpv handle.
        if surface is not None:
            surface.release()
        self._mpv = None
        if player is not None:
            player.terminate()


def _track_id(value):
    if isinstance(value, bool) or value is None:
        return NO_TRACK
    try:
        return int(value)
    except (TypeError, ValueError):
        return NO_TRACK


def _log(level, prefix, text):
    print(f'Debug: mpv {level} {prefix}: {text.strip()}')
