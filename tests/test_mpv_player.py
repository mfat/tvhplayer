import shutil
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import Future

import pytest

from tvhplayer.core import proxy
from tvhplayer.core.player import DEINTERLACE_AUTO, DEINTERLACE_OFF, DEINTERLACE_ON, NO_TRACK


class _EndFile:
    EOF = 0
    RESTARTED = 1
    ABORTED = 2
    QUIT = 3
    ERROR = 4
    REDIRECT = 5


class _EventID:
    START_FILE = 6
    END_FILE = 7
    PLAYBACK_RESTART = 21


def _event(kind, reason=None, entry=None):
    """``entry`` is mpv's number of the file it is about; without it, the one loaded last."""
    return types.SimpleNamespace(
        event_id=types.SimpleNamespace(value=kind),
        data=types.SimpleNamespace(reason=reason, playlist_entry_id=entry),
    )


class _Mpv:
    def __init__(self, log_handler=None, loglevel=None, **options):
        self.options = options
        self.callbacks = []
        self.props = {}
        self.loaded = []
        self.commands = []
        self.messages = []
        self.idle_active = True
        self.volume = 100
        self.mute = False
        self.aid = 1
        self.sid = False
        self.deinterlace = 'no'
        self.track_list = []
        self.terminated = False
        self.kind = 'no no none none mpegts'
        self.observed = {}

    def observe_property(self, name, handler):
        assert name not in self.observed
        self.observed[name] = handler

    def option_info(self, name):
        assert name == 'deinterlace'
        return {'name': name, 'type': 'Choice', 'choices': ['no', 'yes', 'auto']}

    def register_event_callback(self, callback):
        self.callbacks.append(callback)

    def fire(self, event):
        if event.data.playlist_entry_id is None:
            event.data.playlist_entry_id = len(self.loaded)
        for callback in self.callbacks:
            callback(event)

    def __setitem__(self, name, value):
        self.props[name] = value

    def _loadfile(self, url):
        self.loaded.append((url, self.props.get('http-proxy')))
        self.idle_active = False
        self.fire(_event(_EventID.START_FILE))
        return {'playlist_entry_id': len(self.loaded)}

    def command(self, *args):
        if args[0] == 'loadfile':
            return self._loadfile(*args[1:])
        self.commands.append(args)
        if args == ('dump-cache', '0', '0', ''):
            self.dump_future.set_result(None)
        if args == ('stop',):
            self.idle_active = True

    def command_async(self, *args):
        self.messages.append(args)
        if args[0] == 'set' and args[1].startswith('file-local-options/'):
            answer = Future()
            answer.set_result(None)
            return answer
        if args[0] == 'set':
            self.props[args[1]] = {'yes': True, 'no': False}[args[2]]
        if args[0] == 'expand-text' and 'seekable' in args[1]:
            answer = Future()
            answer.set_result(self.kind)
            return answer
        if args[0] == 'dump-cache':
            self.dump_future = Future()
            return self.dump_future

    def terminate(self):
        self.terminated = True


@pytest.fixture
def engine(monkeypatch):
    fake = types.SimpleNamespace(
        MPV=_Mpv,
        MpvEventID=_EventID,
        MpvEventEndFile=_EndFile,
        MpvGlGetProcAddressFn=lambda fn: fn,
        MpvRenderContext=lambda mpv, api, **kw: types.SimpleNamespace(mpv=mpv, api=api, params=kw),
    )
    monkeypatch.setitem(sys.modules, 'mpv', fake)
    monkeypatch.setattr(proxy, '_saved_http_proxy', proxy._HIDDEN)
    # Cleared before http_proxy is set: on Windows HTTP_PROXY is the same variable.
    for name in ('no_proxy', 'NO_PROXY', 'HTTP_PROXY'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('http_proxy', 'http://proxy.example:3128')
    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    seen = []
    player.set_handlers(
        on_playing=lambda: seen.append('playing'),
        on_stopped=lambda: seen.append('stopped'),
        on_error=lambda: seen.append('error'),
    )
    return player, player._mpv, seen


def test_mpv_draws_only_through_the_render_api(engine):
    _player, mpv, _seen = engine
    assert mpv.options['vo'] == 'libmpv'
    assert mpv.options['input_default_bindings'] is False


class _MpvWithoutLua(_Mpv):
    """libmpv built without Lua, as in the Flatpak: no osc or ytdl options."""

    LUA_ONLY = ('osc', 'ytdl')

    def __init__(self, log_handler=None, loglevel=None, **options):
        for name in self.LUA_ONLY:
            if name in options:
                raise AttributeError('mpv option does not exist', -5, (None, name.encode(), b'no'))
        super().__init__(log_handler, loglevel, **options)

    def __setitem__(self, name, value):
        if name in self.LUA_ONLY:
            raise AttributeError('mpv property does not exist', -8, (None, name.encode(), b'no'))
        super().__setitem__(name, value)


def test_mpv_scripts_are_off_with_lua(engine):
    _player, mpv, _seen = engine
    assert mpv.props['osc'] is False
    assert mpv.props['ytdl'] is False


def test_mpv_without_lua_starts(engine, monkeypatch):
    monkeypatch.setattr(sys.modules['mpv'], 'MPV', _MpvWithoutLua)
    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    assert player._mpv.options['vo'] == 'libmpv'


def test_painting_does_not_wait_for_the_next_frame(engine):
    _player, mpv, _seen = engine
    assert mpv.options['video_timing_offset'] == 0


def test_first_picture_of_each_stream_reports_playing_once(engine):
    player, mpv, seen = engine
    player.play('http://nas.example:9981/stream/channel/1')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == ['playing']
    player.play('http://nas.example:9981/stream/channel/2')
    mpv.fire(_event(_EventID.END_FILE, _EndFile.ABORTED, entry=1))
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == ['playing', 'playing']


@pytest.mark.parametrize('reason', [_EndFile.ERROR, _EndFile.EOF, _EndFile.ABORTED])
def test_the_end_of_the_previous_stream_is_not_the_new_ones(engine, reason):
    """mpv may hand over an event of the old stream when the new one is already loaded."""
    player, mpv, seen = engine
    player.play('http://nas.example/1')
    player.play('http://nas.example/2')
    mpv.fire(_event(_EventID.END_FILE, reason, entry=1))
    assert seen == []
    # Nor does it take the first picture from the new one.
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == ['playing']


def test_a_late_first_picture_of_the_previous_stream(engine):
    player, mpv, seen = engine
    player.play('http://nas.example/1')
    player.play('http://nas.example/2')
    player._started_entry = 1
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == []
    mpv.fire(_event(_EventID.START_FILE, entry=2))
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == ['playing']


@pytest.mark.parametrize('then', ['play', 'stop', 'begin_shutdown', 'close', 'set_handlers'])
@pytest.mark.parametrize('kind, reason', [
    (_EventID.PLAYBACK_RESTART, None), (_EventID.END_FILE, _EndFile.ERROR),
    (_EventID.END_FILE, _EndFile.EOF), (_EventID.END_FILE, _EndFile.ABORTED),
])
def test_what_waits_in_the_windows_queue_is_dropped(engine, then, kind, reason):
    player, mpv, seen = engine
    waiting = []
    player.set_handlers(*(lambda name=name: seen.append(name) for name in ('playing', 'stopped')),
                        waiting.append, on_error=lambda: seen.append('error'))
    player.play('http://nas.example/1')
    mpv.fire(_event(kind, reason))
    assert len(waiting) == 1
    getattr(player, then)(*(['http://nas.example/2'] if then == 'play' else []))
    waiting[0]()
    assert seen == []


def test_a_playlist_file_goes_on_as_its_entries(engine):
    player, mpv, seen = engine
    player.play('http://nas.example/list.m3u')
    mpv.fire(_event(_EventID.END_FILE, _EndFile.REDIRECT))
    mpv.fire(_event(_EventID.START_FILE, entry=2))
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF, entry=2))
    assert seen == ['playing', 'stopped']


def test_mpv_ends_even_when_it_cannot_stop(engine, monkeypatch):
    player, mpv, _seen = engine

    def fail(*_args):
        raise SystemError('Error running mpv command')

    monkeypatch.setattr(mpv, 'command', fail)
    player.close()
    assert mpv.terminated


def test_open_failure_reports_an_error(engine):
    player, mpv, seen = engine
    player.play('http://nas.example:9981/stream/channel/1')
    mpv.fire(_event(_EventID.END_FILE, _EndFile.ERROR))
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert seen == ['error']


def test_end_of_a_recording_reports_stopped(engine):
    player, mpv, seen = engine
    player.play('http://nas.example:9981/dvrfile/abc')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF))
    assert seen == ['playing', 'stopped']


def test_stop_then_play_again(engine):
    player, mpv, _seen = engine
    player.play('http://nas.example:9981/stream/channel/1')
    assert player.is_playing()
    player.stop()
    assert not player.is_playing()
    player.play('http://nas.example:9981/stream/channel/2')
    assert player.is_playing()
    assert [url for url, _proxy in mpv.loaded] == [
        'http://nas.example:9981/stream/channel/1',
        'http://nas.example:9981/stream/channel/2',
    ]


def test_proxy_is_chosen_per_stream(engine):
    import os

    player, mpv, _seen = engine
    assert 'http_proxy' not in os.environ
    player.play('http://127.0.0.1:24111/stream/channel/1')
    player.play('http://nas.example:9981/stream/channel/1')
    assert [p for _url, p in mpv.loaded] == ['', 'http://proxy.example:3128']


def test_tracks_volume_and_mute(engine):
    player, mpv, _seen = engine
    mpv.track_list = [
        {'id': 1, 'type': 'video'},
        {'id': 1, 'type': 'audio', 'lang': 'eng'},
        {'id': 2, 'type': 'audio', 'title': 'Audio description', 'lang': 'eng'},
        {'id': 1, 'type': 'sub'},
    ]
    assert player.audio_tracks() == [(1, 'English'), (2, 'Audio description - English')]
    assert player.subtitle_tracks() == [(1, 'Track 1')]
    assert player.subtitle_track() == NO_TRACK
    player.set_subtitle_track(1)
    assert player.subtitle_track() == 1
    player.set_subtitle_track(NO_TRACK)
    assert mpv.sid == 'no'
    player.set_volume(130)
    assert mpv.volume == 100
    player.set_muted(True)
    assert player.is_muted()


class _Mpv037(_Mpv):
    """libmpv before 0.38, as in Ubuntu 24.04: deinterlace is a flag, without auto."""

    def __setattr__(self, name, value):
        if name == 'deinterlace' and value not in ('yes', 'no', True, False):
            raise TypeError('Tried to get/set mpv property using wrong format, or passed invalid value',
                            -9, (None, b'deinterlace', str(value).encode()))
        super().__setattr__(name, value)

    def option_info(self, name):
        return {'name': name, 'type': 'Flag'}


def test_deinterlace_auto_on_an_mpv_without_it(engine, monkeypatch):
    monkeypatch.setattr(sys.modules['mpv'], 'MPV', _Mpv037)
    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    player.set_deinterlace(DEINTERLACE_AUTO)
    # With VA-API, 0.37's deinterlacer leaves progressive pictures alone, as auto does.
    assert player._mpv.deinterlace == 'yes'
    assert player.deinterlace() == DEINTERLACE_AUTO
    player.set_deinterlace(DEINTERLACE_OFF)
    assert player._mpv.deinterlace == 'no'


def test_deinterlace_changes_the_running_picture(engine):
    player, mpv, _seen = engine
    assert player.set_deinterlace(DEINTERLACE_ON) is True
    assert mpv.deinterlace == 'yes'
    player.set_deinterlace(DEINTERLACE_OFF)
    assert mpv.deinterlace == 'no'
    player.set_deinterlace(DEINTERLACE_AUTO)
    assert mpv.deinterlace == 'auto'
    assert player.deinterlace() == DEINTERLACE_AUTO


def test_messages_do_not_wait_for_mpv(engine):
    player, mpv, _seen = engine
    player.show_message('101  News', 2500)
    assert mpv.messages == [('show-text', '101  News', '2500')]


def test_render_context_gets_the_wayland_display(engine):
    player, mpv, _seen = engine
    context = player.create_render_context(lambda name: 0, wl_display=1234)
    assert context.api == 'opengl'
    assert context.params['wl_display'] == 1234
    assert 'wl_display' not in player.create_render_context(lambda name: 0).params


def test_close_frees_the_widget_render_context_before_mpv(engine):
    player, mpv, _seen = engine
    order = []

    class _Surface:
        def bind(self, bound):
            order.append(('bind', bound))

        def release(self):
            order.append(('release', mpv.terminated))

    player.attach(_Surface())
    player.close()
    assert order == [('bind', player), ('release', False)]
    assert mpv.terminated
    assert mpv.commands == [('stop',)]
    assert player._on_playing is None
    assert player._on_stopped is None
    assert player._on_error is None


def test_real_libmpv_does_not_blame_a_failure_on_the_next_stream():
    """A stream that fails just as another is chosen, with callbacks queued as Qt does."""
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    import queue

    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    waiting, seen = queue.Queue(), []
    player._mpv['ao'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), lambda: seen.append('stopped'), waiting.put,
                        on_error=lambda: seen.append('error'))
    try:
        for number in range(60):
            player.play('http://127.0.0.1:9/nothing.ts')
            time.sleep(number % 12 / 1000)
            player.play('av://lavfi:sine=frequency=440:duration=60')
            seen.clear()
            deadline = time.monotonic() + 10
            while not seen and time.monotonic() < deadline:
                try:
                    waiting.get(timeout=0.1)()
                except queue.Empty:
                    pass
            assert seen == ['playing'], number
    finally:
        player.close()


def test_real_libmpv_reports_failure_and_playback(monkeypatch):
    """Against the installed libmpv, when there is one."""
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    seen = []
    done = threading.Event()

    def note(name):
        seen.append(name)
        done.set()

    player._mpv['ao'] = 'null'
    player.set_handlers(on_playing=lambda: note('playing'), on_error=lambda: note('error'))
    try:
        player.play('http://127.0.0.1:9/nothing.ts')
        assert done.wait(10)
        assert seen == ['error']
        done.clear()
        player.play('av://lavfi:sine=frequency=440:duration=5')
        assert done.wait(10)
        assert seen == ['error', 'playing']
        player.stop()
    finally:
        player.close()


@pytest.mark.parametrize('position', [None, 0.5])
def test_pause_and_resume_without_a_seekable_buffer(engine, position):
    player, mpv, _seen = engine
    assert player.timeshift() is None
    player.play('http://localhost/live')
    mpv.time_pos = position
    mpv.demuxer_cache_state = {'seekable-ranges': []}

    state = player.timeshift()
    assert state is not None and not state.paused
    assert state.behind == 0 and state.span == 0
    assert not player.skip(-10)

    # Use the same state-based toggle as the window's Pause/Resume command.
    player.set_paused(not player.timeshift().paused)
    assert mpv.pause is True and player.timeshift().paused
    player.set_paused(not player.timeshift().paused)
    assert mpv.pause is False and not player.timeshift().paused

    player.stop()
    assert player.timeshift() is None
    player.close()
    assert player.timeshift() is None


def test_disk_timeshift_stops_writes_at_limit_and_rearms_next_channel(engine, tmp_path):
    player, mpv, _seen = engine
    player.set_timeshift_store(str(tmp_path), 1000)
    assert 'cache-on-disk' not in mpv.props
    player.play('http://localhost/live')
    assert mpv.props['cache-on-disk'] is True
    assert mpv.props['demuxer-max-bytes'] == '150MiB'
    mpv.time_pos = 10.0
    mpv.pause = False
    mpv.demuxer_cache_state = {
        'seekable-ranges': [{'start': 0.0, 'end': 20.0}],
        'file-cache-bytes': 999,
    }
    # The cache runs 10s ahead of the picture. That read-ahead is not time
    # behind live, so the bar covers the history back to the oldest packet.
    playing = player.timeshift()
    assert playing.behind == 0 and playing.span == 10
    assert mpv.props['cache-on-disk'] is True
    mpv.demuxer_cache_state['file-cache-bytes'] = 1001
    assert player.timeshift() == playing
    assert mpv.props['cache-on-disk'] is False
    player.timeshift()
    assert mpv.props['cache-on-disk'] is False
    player.play('http://localhost/next')
    assert mpv.props['cache-on-disk'] is True
    player.set_timeshift_store(None)
    assert mpv.props['cache-on-disk'] is True
    player.play('http://localhost/third')
    assert mpv.props['cache-on-disk'] is False


def test_the_disk_limit_holds_while_nobody_asks_for_the_timeshift(engine, tmp_path):
    player, mpv, _seen = engine
    player.play('http://localhost/memory')
    assert 'demuxer-cache-state' not in mpv.observed
    player.set_timeshift_store(str(tmp_path), 1000)
    player.play('http://localhost/live')
    tell = mpv.observed['demuxer-cache-state']
    tell('demuxer-cache-state', None)
    tell('demuxer-cache-state', {'file-cache-bytes': 999})
    assert mpv.props['cache-on-disk'] is True
    tell('demuxer-cache-state', {'file-cache-bytes': 1000})
    assert mpv.props['cache-on-disk'] is False
    player.play('http://localhost/next')
    assert mpv.props['cache-on-disk'] is True
    # What mpv still says of the last stream does not stop the next one's.
    player._started_entry = 2
    tell('demuxer-cache-state', {'file-cache-bytes': 5000})
    assert mpv.props['cache-on-disk'] is True
    player.stop()
    tell('demuxer-cache-state', {'file-cache-bytes': 5000})
    assert mpv.props['cache-on-disk'] is True


@pytest.mark.parametrize('kind, film', [
    ('no no none none mpegts', False), ('yes yes none none mpegts', False), ('no no 169 none hls', False), ('yes yes 169 9.0 hls', False),
    ('yes no 353 90.0 hls', True), ('yes no 1848604 90.0 mpegts', True), ('no no 1848604 90.0 mpegts', True), ('', False),
    # mpv 0.42 where the server cannot seek: a film says its length, a live channel has what came in so far.
    ('no no none 5400.000000 mkv', True), ('no no none 5400.000000 mov,mp4,m4a,3gp,3g2,mj2', True), ('no no none 0.440000 mkv', False),
    ('no no none none mkv', False), ('no no none 90.0 mpegts', False), ('no no none 90.0 hls', False), ('  none none (unavailable)', False),
])
def test_a_film_is_told_from_a_live_stream(engine, kind, film):
    player, mpv, _seen = engine
    mpv.kind = kind
    player.play('http://localhost/1')
    assert player.has_an_end() is False
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF))
    assert player.has_an_end() is film
    mpv.kind = 'no no none none mpegts'
    player.play('http://localhost/2')
    assert player.has_an_end() is False


def test_a_stream_that_ran_out_is_told_from_one_that_was_stopped(engine):
    player, mpv, seen = engine
    player.play('http://localhost/1')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    assert player.ran_out is False
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF))
    assert seen[-1] == 'stopped' and player.ran_out is True
    # The next stream begins without the word of the last one.
    player.play('http://localhost/2')
    assert player.ran_out is False
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.ABORTED))
    assert seen[-1] == 'stopped' and player.ran_out is False
    # The end of a stream that was replaced meanwhile says nothing of the one that plays.
    player.play('http://localhost/3')
    player.play('http://localhost/4')
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF, entry=3))
    assert player.ran_out is False


def test_where_a_title_is_also_without_a_known_length(engine):
    player, mpv, _seen = engine
    assert player.elapsed() is None
    player.play('http://localhost/1')
    mpv.time_pos, mpv.duration, mpv.pause = None, None, False
    assert player.elapsed() is None
    mpv.time_pos = 12.5
    assert player.elapsed() == (False, 12.5, 0.0, False) and player.position() is None
    mpv.duration, mpv.pause, mpv.seekable, mpv.partially_seekable = 5400.0, True, True, False
    assert player.elapsed() == (True, 12.5, 5400.0, True)
    assert player.position() == (True, 12.5, 5400.0)
    # mpv's own buffer of a live stream is no place to go to.
    mpv.partially_seekable = True
    assert player.elapsed().seekable is False
    mpv.time_pos = -3
    assert player.elapsed().seconds == 0.0
    player.stop()
    assert player.elapsed() is None


@pytest.mark.parametrize('film', [False, True])
def test_real_libmpv_when_the_server_ends_the_stream(film):
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    import io
    import socket
    import wave

    from tvhplayer.core.mpv_player import MpvPlayer

    sound = io.BytesIO()
    with wave.open(sound, 'wb') as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(8000)
        file.writeframes(bytes(16000))
    data = sound.getvalue()
    server = socket.create_server(('127.0.0.1', 0))

    def serve():
        while True:
            try:
                client, _address = server.accept()
            except OSError:
                return
            with client:
                asked = client.recv(4096).decode().lower()
                if film:
                    # mpv 0.42 knows the size only where it can seek.
                    at = int(asked.partition('range: bytes=')[2].partition('-')[0] or 0)
                    answer = (f'206 Partial Content\r\nAccept-Ranges: bytes\r\nContent-Length: {len(data) - at}\r\n'
                              f'Content-Range: bytes {at}-{len(data) - 1}/{len(data)}')
                else:
                    at, answer = 0, '200 OK'
                client.sendall(f'HTTP/1.1 {answer}\r\nContent-Type: audio/wav\r\n\r\n'.encode() + data[at:])

    threading.Thread(target=serve, daemon=True).start()
    player, seen, done = MpvPlayer(), [], threading.Event()
    player._mpv['ao'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), lambda: (seen.append('stopped'), done.set()),
                        on_error=lambda: (seen.append('error'), done.set()))
    try:
        player.play(f'http://127.0.0.1:{server.getsockname()[1]}/live')
        assert done.wait(15) and seen == ['playing', 'stopped']
        assert not player.is_playing() and player.has_an_end() is film
        assert player.ran_out is True
    finally:
        player.close()
        server.close()


def _wait(what, seconds=15):
    import time

    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = what()
        if value:
            return value
        time.sleep(0.02)
    return what()


def _sound(seconds):
    import io
    import wave

    sound = io.BytesIO()
    with wave.open(sound, 'wb') as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(8000)
        file.writeframes(bytes(16000 * seconds))
    return sound.getvalue()


def test_real_libmpv_plays_a_title_from_a_place_and_says_where_it_is(tmp_path):
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    from tvhplayer.core.mpv_player import MpvPlayer

    path = tmp_path / 'title.wav'
    path.write_bytes(_sound(6))
    player, seen, done = MpvPlayer(), [], threading.Event()
    player._mpv['ao'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), lambda: (seen.append('stopped'), done.set()),
                        on_error=lambda: (seen.append('error'), done.set()))
    try:
        player.play(str(path), start=2.0)
        assert _wait(lambda: seen == ['playing'])
        at = _wait(player.elapsed)
        # It began where it was told to, and its length and whether it can be moved in are known.
        # mpv begins a hair before the place on some versions (1.999998).
        assert 1.9 <= at.seconds < 3.5 and abs(at.length - 6.0) < 0.2 and at.seekable and not at.paused
        player._mpv.pause = True
        assert _wait(lambda: player.elapsed().paused)
        player.seek_to(4.5)
        # mpv lands on the piece of the file that holds the place, a little before it.
        assert _wait(lambda: 4.0 <= player.elapsed().seconds <= 4.6)
        assert not done.is_set() and player.ran_out is False
        player._mpv.pause = False
        assert done.wait(15) and seen == ['playing', 'stopped'] and player.ran_out is True
        # Stopped by hand, the next one did not run out.
        seen.clear()
        player.play(str(path))
        assert _wait(lambda: seen == ['playing'])
        player.stop()
        assert player.ran_out is False and player.elapsed() is None
    finally:
        player.close()


def test_real_libmpv_says_when_a_title_cannot_be_moved_in():
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    import socket

    from tvhplayer.core.mpv_player import MpvPlayer

    data = _sound(4)
    server = socket.create_server(('127.0.0.1', 0))

    def serve():
        while True:
            try:
                client, _address = server.accept()
            except OSError:
                return
            with client:
                client.recv(4096)
                # No length and no ranges: it can only be read from its start to its end.
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\nAccept-Ranges: none\r\n\r\n' + data[:len(data) // 2])
                threading.Event().wait(1.5)
                try:
                    client.sendall(data[len(data) // 2:])
                except OSError:
                    pass

    threading.Thread(target=serve, daemon=True).start()
    player, seen = MpvPlayer(), []
    player._mpv['ao'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), lambda: seen.append('stopped'), on_error=lambda: seen.append('error'))
    try:
        player.play(f'http://127.0.0.1:{server.getsockname()[1]}/title')
        assert _wait(lambda: seen == ['playing'])
        at = _wait(player.elapsed)
        assert at is not None and at.seekable is False and at.seconds >= 0
    finally:
        player.close()
        server.close()


def _clock(monkeypatch):
    now = {'t': 1000.0}
    from tvhplayer.core import mpv_player as engine_module
    monkeypatch.setattr(engine_module, 'monotonic', lambda: now['t'])
    return now


def _cache(mpv, position, end, start=0.0):
    mpv.time_pos = position
    mpv.demuxer_cache_state = {'seekable-ranges': [{'start': start, 'end': end}]}


def test_batched_readahead_stays_live(engine, monkeypatch):
    """TV3-style batches: the cache end jumps, the picture does not rewind."""
    now = _clock(monkeypatch)
    player, mpv, _seen = engine
    player.play('http://localhost/live')
    mpv.pause = False
    behind, spans = [], []
    for step in range(8):
        position = 100.0 + step * 0.5
        _cache(mpv, position, 104.0 if step < 4 else 108.0, start=80.0)
        state = player.timeshift()
        behind.append(state.behind)
        spans.append(state.span)
        now['t'] += 0.5
    assert behind == [0.0] * 8
    assert spans == [20.0 + step * 0.5 for step in range(8)]
    assert not any(command[0] == 'seek' for command in mpv.commands)


def test_pause_and_rewind_hold_still_when_the_buffer_arrives_in_batches(engine, monkeypatch):
    now = _clock(monkeypatch)
    player, mpv, _seen = engine
    player.play('http://localhost/live')
    mpv.pause = False
    _cache(mpv, 100.0, 104.0, start=40.0)
    assert player.timeshift().behind == 0

    player.set_paused(True)
    assert mpv.pause is True
    # No new packets: the delay cannot run past the footage in hand.
    now['t'] += 4
    _cache(mpv, 100.0, 100.0, start=40.0)
    assert player.timeshift().behind == 0
    # A 4s batch must not appear all at once. The edge then keeps real time.
    _cache(mpv, 100.0, 108.0, start=40.0)
    now['t'] += 0.5
    assert player.timeshift().behind == 0.5
    now['t'] += 2
    assert player.timeshift().behind == 2.5

    player.set_paused(False)
    assert mpv.pause is False
    # The pause was long enough to leave live, so resuming keeps that delay
    # while the picture and the cache end both move.
    now['t'] += 2
    _cache(mpv, 102.0, 112.0, start=40.0)
    resumed = player.timeshift()
    assert not resumed.paused and resumed.behind == 2.5 and resumed.span == 64.5

    assert player.skip(-10)
    assert mpv.commands[-1] == ('seek', '92.000', 'absolute')
    _cache(mpv, 92.0, 112.0, start=40.0)
    held = player.timeshift()
    assert held.behind == 12.5
    now['t'] += 3
    _cache(mpv, 95.0, 116.0, start=40.0)
    steady = player.timeshift()
    assert steady.behind == 12.5 and steady.span == held.span + 3

    player.go_live()
    assert mpv.pause is False
    assert mpv.commands[-1] == ('seek', '115.000', 'absolute')
    _cache(mpv, 115.0, 116.0, start=40.0)
    assert player.timeshift().behind == 0
    now['t'] += 0.5
    _cache(mpv, 115.5, 120.0, start=40.0)
    assert player.timeshift().behind == 0


def test_a_short_pause_returns_to_the_picture(engine, monkeypatch):
    now = _clock(monkeypatch)
    player, mpv, _seen = engine
    player.play('http://localhost/live')
    mpv.pause = False
    _cache(mpv, 50.0, 53.0, start=10.0)
    player.set_paused(True)
    now['t'] += 0.5
    assert player.timeshift().behind == 0.5
    player.set_paused(False)
    now['t'] += 0.5
    _cache(mpv, 50.5, 57.0, start=10.0)
    assert mpv.pause is False and player.timeshift().behind == 0


def _buffered_recording_engine(engine):
    player, mpv, _seen = engine
    player.play('http://localhost/live')
    mpv.time_pos = 10.0
    mpv.pause = True
    mpv.demuxer_cache_state = {'seekable-ranges': [{'start': 0.0, 'end': 30.0}]}
    return player, mpv


def test_buffer_recording_keeps_the_start_chosen_before_the_dialog(engine, tmp_path):
    player, mpv = _buffered_recording_engine(engine)
    point = player.buffer_recording_point()
    mpv.time_pos = 15.0
    path = tmp_path / 'recording.ts'
    recorder = player.record_buffer(path, point)
    assert mpv.messages[-1] == ('dump-cache', '10.0', 'no', str(path))
    assert recorder.is_running and not mpv.pause
    path.write_bytes(b'buffered footage')
    assert recorder.status().size == 16
    with pytest.raises(RuntimeError, match='already running'):
        player.record_buffer(tmp_path / 'second.ts', point)
    recorder.stop()
    assert not recorder.is_running
    assert recorder.status().return_code == 0
    recorder.stop()  # Does not stop a later recording.
    assert mpv.commands.count(('dump-cache', '0', '0', '')) == 1


@pytest.mark.parametrize('change', ['expired', 'channel', 'stopped'])
def test_buffer_recording_rejects_a_start_that_is_no_longer_available(engine, tmp_path, change):
    player, mpv = _buffered_recording_engine(engine)
    point = player.buffer_recording_point()
    if change == 'expired':
        mpv.demuxer_cache_state = {'seekable-ranges': [{'start': 11.0, 'end': 40.0}]}
    elif change == 'channel':
        player.play('http://localhost/other')
    else:
        player.stop()
    with pytest.raises(RuntimeError, match='changed|no longer buffered'):
        player.record_buffer(tmp_path / 'recording.ts', point)
    assert not mpv.messages


@pytest.mark.parametrize('action', ['stop', 'play', 'close'])
def test_buffer_recording_finishes_before_playback_changes(engine, tmp_path, action):
    player, mpv = _buffered_recording_engine(engine)
    recorder = player.record_buffer(tmp_path / 'recording.ts', player.buffer_recording_point())
    if action == 'play':
        player.play('http://localhost/other')
    else:
        getattr(player, action)()
    assert not recorder.is_running
    assert ('dump-cache', '0', '0', '') in mpv.commands


def test_buffer_recording_reports_async_write_failure(engine, tmp_path):
    player, mpv = _buffered_recording_engine(engine)
    recorder = player.record_buffer(tmp_path / 'recording.ts', player.buffer_recording_point())
    mpv.dump_future.set_exception(RuntimeError('Disk full'))
    status = recorder.status()
    assert not status.running and status.return_code == 1
    assert status.stderr == 'Disk full'
    recorder.stop()


@pytest.mark.parametrize('disk', [False, True])
def test_real_buffer_recording_contains_rewound_and_new_footage(tmp_path, disk):
    import shutil
    import subprocess
    import time

    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg is not installed')
    from tvhplayer.core.mpv_player import MpvPlayer

    source = tmp_path / 'source.ts'
    output = tmp_path / 'recording.ts'
    subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=10',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '12', '-c:v', 'mpeg2video', '-g', '10', '-c:a', 'mp2', str(source),
    ], check=True, timeout=15)

    def wait_for(predicate):
        deadline = time.monotonic() + 10
        while not predicate():
            assert time.monotonic() < deadline, 'mpv did not reach the expected state'
            time.sleep(0.02)

    def frame_hashes(path):
        result = subprocess.run([
            'ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:v:0',
            '-f', 'framemd5', '-',
        ], capture_output=True, text=True, check=True, timeout=15)
        assert not result.stderr
        return [line.rsplit(',', 1)[-1].strip() for line in result.stdout.splitlines()
                if line and not line.startswith('#')]

    player = MpvPlayer()
    player._mpv['vo'] = 'null'
    player._mpv['ao'] = 'null'
    # A local fixture, with the same seekable cache as a network stream. Limit
    # readahead so recording must append new packets after dumping the cache.
    player._mpv['demuxer-seekable-cache'] = 'yes'
    player._mpv['demuxer-readahead-secs'] = 2
    player._mpv['cache-secs'] = 2
    if disk:
        player.set_timeshift_store(str(tmp_path / 'cache'), 100_000_000)
    try:
        player.play(str(source))
        wait_for(lambda: (player._mpv.time_pos or 0) >= 2.2)
        player.set_paused(True)
        assert player.skip(-1)
        wait_for(lambda: player._mpv.time_pos is not None and player._mpv.time_pos < 2)
        point = player.buffer_recording_point()
        assert point is not None
        initial_end = player._mpv.demuxer_cache_state['seekable-ranges'][0]['end']
        recorder = player.record_buffer(output, point)
        assert not player._mpv.pause
        wait_for(lambda: player._mpv.demuxer_cache_state['seekable-ranges'][0]['end'] > initial_end + 1)
        recorder.stop()
        assert recorder.status().return_code == 0
        original, recorded = frame_hashes(source), frame_hashes(output)
        first = original.index(recorded[0])
        last = original.index(recorded[-1])
        # It starts near the chosen position (rounded back to a keyframe),
        # before the live picture, and includes frames beyond the initial cache.
        assert max(0, int(point.position * 10) - 15) <= first <= int(point.position * 10)
        assert last > int(initial_end * 10)
        assert recorded == original[first:last + 1]
    finally:
        player.close()


@pytest.mark.parametrize('mode', ['auto-safe', 'auto-copy', 'nvdec-copy', 'd3d11va-copy', 'no'])
def test_hardware_decoding_changes_only_on_next_stream(engine, mode):
    from tvhplayer.core.player import HARDWARE_DECODING_DEFAULT

    player, mpv, _ = engine
    player.play('http://example.test/first')
    assert mpv.props['hwdec'] == HARDWARE_DECODING_DEFAULT
    player.set_hardware_decoding(mode)
    assert mpv.props['hwdec'] == HARDWARE_DECODING_DEFAULT
    player.play('http://example.test/second')
    assert mpv.props['hwdec'] == mode
    player.play('http://example.test/third')
    assert mpv.props['hwdec'] == mode


def test_invalid_hardware_decoding_keeps_previous_choice(engine):
    player, mpv, _ = engine
    player.set_hardware_decoding('no')
    with pytest.raises(ValueError):
        player.set_hardware_decoding('invalid')
    player.play('http://example.test/stream')
    assert mpv.props['hwdec'] == 'no'


def test_a_late_start_of_the_previous_channel_is_ignored(engine):
    player, mpv, seen = engine
    queued = []
    # Callbacks reach the window later, through its event queue.
    player.set_handlers(
        on_playing=lambda: seen.append('playing'),
        on_stopped=lambda: seen.append('stopped'),
        on_error=lambda: seen.append('error'),
        schedule=queued.append,
    )
    player.play('http://nas.example:9981/stream/channel/1')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.ERROR))
    # Another channel is chosen before the window hears that the first one started.
    player.play('http://nas.example:9981/stream/channel/2')
    for callback in queued:
        callback()
    assert seen == []
    queued.clear()
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    for callback in queued:
        callback()
    assert seen == ['playing']


def test_media_info_requests_one_async_snapshot_without_property_reads(engine, monkeypatch):
    player, mpv, _ = engine
    future = Future()
    calls = []

    def command_async(*args):
        calls.append(args)
        return future

    monkeypatch.setattr(mpv, 'command_async', command_async)
    assert player.media_info() is future
    assert not future.done()
    assert len(calls) == 1
    command, template = calls[0]
    assert command == 'expand-text'
    assert '${video-params/w:Unavailable}' in template
    assert '${video-params/h:Unavailable}' in template
    assert '${video-codec:Unavailable}' in template
    assert '${audio-codec:Unavailable}' in template
    assert '${audio-params/samplerate:Unavailable}' in template
    assert not mpv.commands


@pytest.mark.parametrize('reply', ['pending', 'success', 'failure'])
def test_begin_shutdown_stops_asynchronously_and_rejects_late_playback(engine, monkeypatch, reply):
    player, mpv, seen = engine
    queued = []
    player.set_handlers(on_playing=lambda: seen.append('playing'), schedule=queued.append)
    player.play('http://example.test/stream')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    pending = Future()
    calls = []

    def command_async(*args):
        calls.append(args)
        return pending

    monkeypatch.setattr(mpv, 'command_async', command_async)
    player.begin_shutdown()
    player.begin_shutdown()
    assert calls == [('stop',)]
    assert not pending.done() and not mpv.commands
    for callback in queued:
        callback()
    player.play('http://example.test/obsolete-stream')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.fire(_event(_EventID.END_FILE, _EndFile.EOF))
    assert len(mpv.loaded) == 1 and not seen
    if reply == 'success':
        pending.set_result(None)
    elif reply == 'failure':
        pending.set_exception(RuntimeError('decoder already stopped'))
    player.close()
    assert mpv.terminated


def _hls_tracks():
    return [
        {'id': 1, 'type': 'video', 'program-id': 0, 'hls-bitrate': 850000, 'demux-h': 360},
        {'id': 2, 'type': 'video', 'program-id': 1, 'hls-bitrate': 3500000, 'demux-h': 720, 'selected': True},
        {'id': 3, 'type': 'audio', 'program-id': 0, 'lang': 'eng'},
        {'id': 4, 'type': 'audio', 'program-id': 0, 'lang': 'fra'},
        {'id': 5, 'type': 'audio', 'program-id': 1, 'lang': 'fra', 'selected': True},
    ]


def test_video_quality_switches_the_matching_sound_without_reopening(engine):
    player, mpv, _ = engine
    player.play('https://test.invalid/live', headers={'Cookie': 'session'})
    mpv.observed['track-list']('track-list', _hls_tracks())
    assert player.video_qualities() == ([(2, '720p · 3.5 Mb/s'), (1, '360p · 850 kb/s')], 2)
    assert not player.set_video_quality(7)
    assert player.set_video_quality(2) and not mpv.messages
    assert player.set_video_quality(1)
    assert mpv.messages == [('set', 'file-local-options/vid', '1'), ('set', 'file-local-options/aid', '4')]
    assert len(mpv.loaded) == 1 and mpv.props['http-header-fields'] == ['Cookie: session']
    player.play('https://test.invalid/next')
    assert player.video_qualities() == ([], None)
    assert not player.set_video_quality(1)


@pytest.mark.parametrize('change', [{'program-ids': [0, 1]}, {'selected': False}, {'external': True}])
def test_video_quality_leaves_shared_disabled_or_external_audio_alone(engine, change):
    player, mpv, _ = engine
    player.play('live')
    tracks = _hls_tracks()
    tracks[-1].update(change)
    mpv.observed['track-list']('track-list', tracks)
    assert player.set_video_quality(1)
    assert mpv.messages == [('set', 'file-local-options/vid', '1')]


def test_video_quality_uses_grouped_hls_editions_including_zero(engine):
    player, mpv, _ = engine
    player.play('live')
    mpv.observed['track-list']('track-list', [_hls_tracks()[1]])
    mpv.observed['edition-list']('edition-list', [
        {'id': 0, 'metadata': {'variant_bitrate': '800000'}, 'title': 'Bitrate: 800 kbps (h264 640x360 25 fps)'},
        {'id': 1, 'metadata': {'variant_bitrate': '3500000'}, 'title': 'Bitrate: 3.500 Mbps (h264 1280x720 25 fps)'},
        {'id': 2, 'metadata': {'variant_bitrate': 'unknown'}},
        {'id': 3, 'metadata': {'variant_bitrate': '100000'}, 'title': 'Bitrate: 100 kbps (aac [LC] 1ch 44100 Hz)'},
    ])
    mpv.observed['current-edition']('current-edition', 1)
    assert player.video_qualities() == ([(1, '720p · 3.5 Mb/s'), (0, '360p · 800 kb/s')], 1)
    assert not player.set_video_quality(3)
    assert player.set_video_quality(0)
    assert mpv.messages == [('set', 'file-local-options/edition', '0')]
    mpv.observed['current-edition']('current-edition', 0)
    assert player.video_qualities()[1] == 0
    player.stop()
    assert not player.set_video_quality(1)


def test_video_quality_keeps_the_recorded_tracks_during_a_cache_dump(engine):
    player, mpv, _ = engine
    player.play('live')
    mpv.observed['track-list']('track-list', _hls_tracks())
    player._buffer_recorder = types.SimpleNamespace(is_running=True)
    assert player.video_qualities() == ([], None)
    assert not player.set_video_quality(1) and not mpv.messages
    player._buffer_recorder.is_running = False
    assert player.set_video_quality(1)


def test_video_quality_ignores_artwork_unrelated_tracks_and_missing_metadata(engine):
    player, mpv, _ = engine
    player.play('live')
    tracks = _hls_tracks()
    for other in ({'albumart': True}, {'image': True}, {'external': True}, {'hls-bitrate': None},
                  {'hls-bitrate': 0}, {'hls-bitrate': 'unknown'}):
        mpv.observed['track-list']('track-list', [{**tracks[0], **other}, tracks[1]])
        assert player.video_qualities() == ([], None)
    mpv.observed['track-list']('track-list', tracks)
    mpv.observed['edition-list']('edition-list', [{'id': 0, 'title': 'News'}, {'id': 1, 'title': 'Sport'}])
    assert player.video_qualities() == ([], None)


@pytest.mark.parametrize('after', ['same', 'switch', 'stop', 'close', 'retry', 'cancel'])
def test_video_quality_failure_is_reported_only_on_its_own_stream(engine, after):
    player, mpv, _ = engine
    queued, replies, said = [], [], []
    player.set_handlers(schedule=queued.append)
    player.show_message = said.append
    player.play('live')
    mpv.observed['track-list']('track-list', _hls_tracks())
    mpv.command_async = lambda *args: replies.append(Future()) or replies[-1]
    assert player.set_video_quality(1)
    for reply in replies:
        if after == 'cancel':
            reply.cancel()
        else:
            reply.set_exception(SystemError('failed'))
    if after == 'switch':
        player.play('other')
    elif after == 'stop':
        player.stop()
    elif after == 'close':
        player.begin_shutdown()
        player.close()
    elif after == 'retry':
        assert player.set_video_quality(1)
    for deliver in queued:
        deliver()
    assert said == (['Could not change video quality.'] if after == 'same' else [])


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
def test_real_libmpv_changes_hls_picture_and_audio_in_place(tmp_path):
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    from tvhplayer.core.mpv_player import MpvPlayer

    # Different sample rates tell us which variant supplies the sound, even
    # when the player only exposes the tracks in the current edition.
    master = tmp_path / 'master.m3u8'
    lines = ['#EXTM3U']
    for name, size, rate, hz in [('low', '160x90', 350000, 44100), ('high', '320x180', 900000, 48000)]:
        subprocess.run([
            'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=12',
            '-f', 'lavfi', '-i', f'sine=sample_rate={hz}',
            '-t', '20', '-c:v', 'mpeg2video', '-g', '12', '-c:a', 'aac', '-f', 'hls', '-hls_time', '1',
            '-hls_list_size', '0', f'{name}.m3u8',
        ], cwd=tmp_path, check=True, timeout=60)
        lines.extend([f'#EXT-X-STREAM-INF:BANDWIDTH={rate},RESOLUTION={size}', f'{name}.m3u8'])
    master.write_text('\n'.join(lines) + '\n')
    player = MpvPlayer()
    player._mpv['vo'] = player._mpv['ao'] = 'null'

    def playing(height, hz):
        return player._mpv.height == height and (player._mpv.audio_params or {}).get('samplerate') == hz

    try:
        player.play(str(master))
        assert _wait(lambda: len(player.video_qualities()[0]) == 2 and playing(180, 48000)
                     and (player._mpv.time_pos or 0) > 0.05)
        choices, high = player.video_qualities()
        low = choices[-1][0]
        entry = player._entry
        assert high != low and player.set_video_quality(low)
        assert _wait(lambda: player.video_qualities()[1] == low and playing(90, 44100))
        assert player._entry == entry
        player.play(str(master))
        assert _wait(lambda: player.video_qualities()[1] == high and playing(180, 48000))
    finally:
        player.close()


def test_tracks_that_look_alike_are_told_apart(engine):
    player, mpv, _seen = engine
    mpv.track_list = [
        {'id': 1, 'type': 'audio', 'lang': 'deu', 'codec': 'mp2'},
        {'id': 2, 'type': 'audio', 'lang': 'ger', 'codec': 'ac3'},
        {'id': 3, 'type': 'audio', 'lang': 'ger', 'visual-impaired': True},
        {'id': 4, 'type': 'audio', 'lang': 'xyz'},
        {'id': 1, 'type': 'sub', 'lang': 'fra', 'codec': 'dvb_subtitle'},
        {'id': 2, 'type': 'sub', 'lang': 'fra', 'codec': 'dvb_subtitle'},
        {'id': 3, 'type': 'sub', 'lang': 'fra', 'hearing-impaired': True},
        {'id': 4, 'type': 'sub', 'lang': 'und'},
    ]
    assert [name for _id, name in player.audio_tracks()] == [
        'German (MP2)', 'German (Dolby Digital)', 'German - Audio description', 'xyz']
    assert [name for _id, name in player.subtitle_tracks()] == [
        'French (1)', 'French (2)', 'French - Hard of hearing', 'Track 4']


def test_every_stream_starts_from_the_chosen_languages(engine):
    player, mpv, _seen = engine
    player.play('http://nas.example/1')
    assert (mpv.props['alang'], mpv.props['slang'], mpv.props['aid'], mpv.props['sid']) == ('', '', 'auto', 'auto')
    player.set_languages('de', 'off')
    player.set_subtitle_delay(1.5)
    player.play('http://nas.example/2')
    assert mpv.props['alang'].split(',') == ['deu', 'ger', 'de'] and mpv.props['slang'] == ''
    assert mpv.props['sid'] == 'no' and mpv.props['sub-delay'] == 0


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
def test_real_mpv_picks_the_chosen_languages(tmp_path):
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    from tvhplayer.core.mpv_player import MpvPlayer

    srt = tmp_path / 'a.srt'
    srt.write_text('1\n00:00:00,000 --> 00:00:09,000\nHello\n')
    source = tmp_path / 'languages.mkv'
    subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25', '-f', 'lavfi', '-i', 'sine',
        '-i', str(srt), '-map', '0', '-map', '1', '-map', '1', '-map', '2', '-map', '2', '-t', '8',
        '-c:v', 'mpeg4', '-c:a', 'aac', '-c:s', 'srt', '-disposition:s', '0',
        '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fre',
        '-metadata:s:s:0', 'language=eng', '-metadata:s:s:1', 'language=ger', str(source),
    ], check=True, timeout=60)
    player = MpvPlayer()
    player._mpv['ao'] = 'null'
    player._mpv['vo'] = 'null'

    def play(audio, subtitles):
        def wait_for(predicate):
            end = time.monotonic() + 10
            while not predicate():
                assert time.monotonic() < end, 'mpv did not reach the expected state'
                time.sleep(0.02)

        # mpv loads in the background; until then it still tells of the stream before.
        player.stop()
        wait_for(lambda: player._mpv.idle_active and not player.audio_tracks())
        player.set_languages(audio, subtitles)
        player.play(str(source))
        wait_for(lambda: len(player.audio_tracks()) == 2 and (player._mpv.time_pos or 0) > 0.05)
        return player.audio_track(), player.subtitle_track()

    try:
        assert play('', '') == (1, NO_TRACK)
        assert play('fr', 'de') == (2, 2)
        # Chosen by hand, it holds for this stream only.
        player.set_audio_track(1)
        player.set_subtitle_track(1)
        assert play('fr', 'de') == (2, 2)
        # Not in the stream: the usual track, and no subtitles in another language.
        assert play('it', 'it') == (1, NO_TRACK)
        assert play('', 'off') == (1, NO_TRACK)
        player.set_subtitle_look(1.5, 90)
        player.set_subtitle_delay(-0.5)
        assert player.subtitle_delay() == -0.5
    finally:
        player.close()


def test_playlist_headers_are_cleared_on_next_channel(engine):
    player, mpv, _seen = engine
    player.play('https://test.invalid/live', headers={'Cookie': 'first,second'})
    assert mpv.props['http-header-fields'] == ['Cookie: first,second']
    player.play('https://another.invalid/live')
    assert mpv.props['http-header-fields'] == []


def test_waiting_for_data_is_said_of_the_stream_that_plays(engine):
    player, mpv, _seen = engine
    said, queued = [], []
    player.set_handlers(on_waiting=said.append)
    wait = mpv.observed['paused-for-cache']
    # mpv tells the state once before anything plays.
    wait('paused-for-cache', None)
    player.play('http://localhost/1')
    wait('paused-for-cache', True)
    wait('paused-for-cache', False)
    assert said == [True, False]
    player.set_handlers(on_waiting=said.append, schedule=queued.append)
    wait('paused-for-cache', True)
    player.play('http://localhost/2')
    queued.pop()()
    assert said == [True, False]
    wait('paused-for-cache', True)
    player.stop()
    queued.pop()()
    player.play('http://localhost/3')
    wait('paused-for-cache', True)
    player.begin_shutdown()
    queued.pop()()
    wait('paused-for-cache', True)
    assert said == [True, False] and not queued


def test_paused_is_known_without_asking_mpv(engine):
    player, mpv, _seen = engine
    assert player.is_paused() is False
    mpv.observed['pause']('pause', True)
    assert player.is_paused() is True


def test_real_libmpv_says_when_a_stream_goes_on_without_a_picture():
    """A tuner without a signal goes on sending, so no connection ever times out."""
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    if shutil.which('ffmpeg') is None:
        pytest.skip('ffmpeg is not installed')
    import socket

    from tvhplayer.core.mpv_player import MpvPlayer

    data = subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=160x90:r=25', '-t', '2', '-c:v', 'mpeg2video', '-g', '12',
         '-f', 'mpegts', '-'], capture_output=True, timeout=30, check=True).stdout
    empty = (b'\x47\x1f\xff\x10' + b'\xff' * 184) * 20
    server, over = socket.create_server(('127.0.0.1', 0)), threading.Event()

    def serve():
        client, _address = server.accept()
        with client:
            client.recv(4096)
            try:
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: video/mp2t\r\n\r\n' + data)
                while not over.wait(0.1):
                    client.sendall(empty)
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    player, seen, waits = MpvPlayer(), [], threading.Event()
    player._mpv['vo'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), lambda: seen.append('stopped'), on_error=lambda: seen.append('error'),
                        on_waiting=lambda on: on and waits.set())
    try:
        player.play(f'http://127.0.0.1:{server.getsockname()[1]}/live')
        assert waits.wait(20) and seen == ['playing']
        assert player.is_playing() and not player.has_an_end() and not player.is_paused()
    finally:
        over.set()
        player.close()
        server.close()


def _fills(mpv, on, percent=0):
    mpv.observed['paused-for-cache']('paused-for-cache', on)
    mpv.observed['cache-buffering-state']('cache-buffering-state', percent)


def test_a_channel_gathers_before_it_starts_and_less_once_it_ran_out(engine):
    player, mpv, _seen = engine
    said = []
    player.set_handlers(on_waiting=lambda on: said.append((on, player.buffering())))
    player.set_buffering(30, 15)
    player.play('http://localhost/1')
    assert mpv.props['cache-pause-initial'] is True and mpv.props['cache-pause-wait'] == 30 and player.buffering() is None
    # What mpv last said was about the time before the wait.
    mpv.observed['cache-buffering-state']('cache-buffering-state', 100)
    mpv.observed['paused-for-cache']('paused-for-cache', True)
    assert said == [(True, (0, 30, True))]
    mpv.observed['cache-buffering-state']('cache-buffering-state', 60)
    assert player.buffering() == (18, 30, True)
    _fills(mpv, False, 100)
    # mpv would gather as much again after each seek.
    assert mpv.props['cache-pause-initial'] is False and mpv.props['cache-pause-wait'] == 15 and player.buffering() is None
    _fills(mpv, True, 20)
    assert player.buffering() == (3, 15, False)
    player.stop()
    assert player.buffering() is None


def test_only_the_stream_it_was_asked_for_gathers(engine):
    player, mpv, _seen = engine
    player.set_handlers(on_waiting=lambda _on: None)
    player.set_buffering(30, 15)
    player.play('http://localhost/1')
    # A movie, chosen while the channel gathers.
    player.play('http://localhost/2')
    assert mpv.props['cache-pause-initial'] is False and mpv.props['cache-pause-wait'] == 1


def test_a_late_word_about_the_previous_stream_leaves_the_next_one_gathering(engine):
    player, mpv, _seen = engine
    queued = []
    player.set_handlers(on_waiting=lambda _on: None, schedule=queued.append)
    player.set_buffering(5, 5)
    player.play('http://localhost/1')
    _fills(mpv, True)
    queued.pop()()
    _fills(mpv, False)
    player.set_buffering(30, 15)
    player.play('http://localhost/2')
    queued.pop()()
    assert mpv.props['cache-pause-initial'] is True and mpv.props['cache-pause-wait'] == 30


def test_playing_now_ends_only_the_wait_there_is(engine):
    player, mpv, _seen = engine
    player.set_handlers(on_waiting=lambda _on: None)
    player.set_buffering(30, 15)
    player.play('http://localhost/1')
    player.play_now()
    assert mpv.props['cache-pause-wait'] == 30
    _fills(mpv, True, 40)
    player.play_now()
    player.play_now()
    assert mpv.props['cache-pause-wait'] == 1
    _fills(mpv, False, 100)
    assert mpv.props['cache-pause-wait'] == 15 and mpv.props['cache-pause-initial'] is False


def test_going_live_keeps_what_was_gathered(engine):
    player, mpv, _seen = engine
    player.set_buffering(15, 10)
    player.play('http://localhost/1')
    _cache(mpv, position=100.0, end=115.0)
    mpv.commands.clear()
    player.go_live()
    assert not player.skip(10)
    # It is live already: the picture does not go back either.
    _cache(mpv, position=105.0, end=115.0)
    player.go_live()
    assert not player.skip(10) and not mpv.commands
    _cache(mpv, position=60.0, end=115.0)
    player.go_live()
    assert mpv.commands == [('seek', '100.000', 'absolute')]


def test_the_quality_of_a_stream_is_mpvs_own_choice(engine):
    player, mpv, _seen = engine
    for bitrate in ('min', 4_000_000, 'max'):
        player.set_stream_bitrate(bitrate)
        assert mpv.props['hls-bitrate'] == bitrate


def _needs_mpv_and_ffmpeg():
    try:
        import mpv  # noqa: F401
    except (ImportError, OSError):
        pytest.skip('libmpv is not installed')
    if shutil.which('ffmpeg') is None:
        pytest.skip('ffmpeg is not installed')


@pytest.mark.parametrize('hurry', [False, True])
def test_real_libmpv_gathers_before_a_live_channel_runs(hurry):
    _needs_mpv_and_ffmpeg()
    import socket

    from tvhplayer.core.mpv_player import MpvPlayer

    server, over = socket.create_server(('127.0.0.1', 0)), threading.Event()

    def serve():
        client, _address = server.accept()
        source = subprocess.Popen(
            ['ffmpeg', '-v', 'error', '-re', '-f', 'lavfi', '-i', 'testsrc=s=160x90:r=25', '-t', '40', '-c:v', 'mpeg2video',
             '-g', '12', '-f', 'mpegts', '-flush_packets', '1', '-'], stdout=subprocess.PIPE)
        with client:
            client.recv(4096)
            try:
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: video/mp2t\r\n\r\n')
                while not over.is_set() and (data := source.stdout.read1(4096)):
                    client.sendall(data)
            except OSError:
                pass
        source.kill()
        source.wait()
        source.stdout.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    target = 30 if hurry else 4
    player, seen = MpvPlayer(), []
    player._mpv['vo'] = 'null'
    player.set_handlers(lambda: seen.append('playing'), on_waiting=lambda on: seen.append((on, player.buffering())))
    try:
        player.set_buffering(target, 2)
        player.play(f'http://127.0.0.1:{server.getsockname()[1]}/live')
        assert _wait(lambda: (state := player.buffering()) and state.seconds >= 2)
        # The first picture is said to be there before anything was gathered, and stands still.
        assert seen[-2:] == ['playing', (True, (0, target, True))]
        assert player._mpv.time_pos < 0.5
        if hurry:
            player.play_now()
        assert _wait(lambda: player.buffering() is None)
        assert _wait(lambda: player._mpv.time_pos > 0.5)
        assert player._mpv.demuxer_cache_duration > (1 if hurry else 3)
        assert not player._mpv['cache-pause-initial'] and player._mpv['cache-pause-wait'] == 2
    finally:
        over.set()
        player.close()
        server.close()
        thread.join(5)


def test_real_libmpv_plays_the_chosen_quality(tmp_path):
    _needs_mpv_and_ffmpeg()
    import functools
    import http.server

    from tvhplayer.core.mpv_player import MpvPlayer

    master = '#EXTM3U\n'
    for width, bandwidth in ((160, 1_000_000), (320, 3_000_000), (480, 7_000_000)):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc=s={width}x90:r=25', '-t', '4', '-c:v', 'mpeg2video',
                        '-g', '12', '-f', 'hls', '-hls_time', '2', '-hls_list_size', '0', str(tmp_path / f'{width}.m3u8')],
                       timeout=30, check=True)
        master += f'#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},RESOLUTION={width}x90\n{width}.m3u8\n'
    (tmp_path / 'all.m3u8').write_text(master)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    player = MpvPlayer()
    player._mpv['vo'] = 'null'
    try:
        for bitrate, width in (('max', 480), (4_000_000, 320), ('min', 160), (500_000, 160)):
            started = threading.Event()
            player.set_handlers(started.set)
            player.set_stream_bitrate(bitrate)
            player.play(f'http://127.0.0.1:{server.server_port}/all.m3u8')
            assert started.wait(15)
            assert _wait(lambda: (player._mpv.video_params or {}).get('w') == width)
    finally:
        player.close()
        server.shutdown()
        server.server_close()


def test_a_channel_that_ran_without_a_wait_does_not_gather_later(engine):
    player, mpv, _seen = engine
    queued = []
    player.set_handlers(on_waiting=lambda _on: None, schedule=queued.append)
    idle = mpv.observed['core-idle']
    player.set_buffering(30, 15)
    player.play('http://localhost/1')
    idle('core-idle', True)
    idle('core-idle', None)
    assert not queued and mpv.props['cache-pause-initial'] is True
    idle('core-idle', False)
    # Another channel meanwhile has a start of its own.
    player.set_buffering(5, 5)
    player.play('http://localhost/2')
    queued.pop()()
    assert mpv.props['cache-pause-initial'] is True and mpv.props['cache-pause-wait'] == 5
    idle('core-idle', False)
    queued.pop()()
    assert mpv.props['cache-pause-initial'] is False and mpv.props['cache-pause-wait'] == 5
    # From here on it is of no interest: it changes with every pause.
    idle('core-idle', False)
    assert not queued


def _made(*options):
    return subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=160x90:r=25', '-t', '40', *options, '-'],
                          capture_output=True, timeout=30, check=True).stdout


@pytest.fixture
def sends():
    """``sends(data, wait)`` serves it once, in tenths of a second of its 40; ``wait(n)`` is how long before piece ``n``."""
    import socket

    over, servers, threads = threading.Event(), [], []

    def start(data, wait):
        server = socket.create_server(('127.0.0.1', 0))
        servers.append(server)

        def serve():
            try:
                client, _address = server.accept()
            except OSError:
                return
            with client:
                client.recv(4096)
                try:
                    client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n\r\n')
                    step = len(data) // 400
                    for number, at in enumerate(range(0, len(data), step)):
                        if over.wait(wait(number)):
                            return
                        client.sendall(data[at:at + step])
                    over.wait(30)
                except OSError:
                    pass

        threads.append(threading.Thread(target=serve, daemon=True))
        threads[-1].start()
        return f'http://127.0.0.1:{server.getsockname()[1]}/live'

    yield start
    over.set()
    for server in servers:
        server.close()
    for thread in threads:
        thread.join(5)


@pytest.fixture
def real():
    """A player with a real libmpv, and when its picture stopped for want of data after it ran."""
    _needs_mpv_and_ffmpeg()
    from tvhplayer.core.mpv_player import MpvPlayer

    player = MpvPlayer()
    player._mpv['vo'] = player._mpv['ao'] = 'null'
    player.stops = []

    def waits(on):
        state = player.buffering()
        if on and not state.starting and (player._mpv.time_pos or 0) > 0.5:
            player.stops.append(player._mpv.time_pos)

    player.set_handlers(on_playing=lambda: None, on_waiting=waits)
    yield player
    player.close()


@pytest.mark.parametrize('options', [('-c:v', 'mpeg2video', '-g', '12', '-f', 'mpegts'), ('-c:v', 'libx264', '-g', '25', '-f', 'h264')])
def test_real_libmpv_gathers_only_once_also_when_it_did_not_wait(real, sends, tmp_path, options):
    """All of it is there at once, or it has no times to count. Going back must not begin the long wait again."""
    try:
        data = _made(*options)
    except subprocess.CalledProcessError:
        pytest.skip(f'ffmpeg has no {options[1]}')
    timed = 'mpegts' in options
    real.set_buffering(10, 2)
    real.play(sends(data, lambda _n: 0 if timed else 0.05))
    assert _wait(lambda: (real._mpv.time_pos or 0) > 1)
    assert _wait(lambda: not real._mpv['cache-pause-initial'])
    assert real._mpv['cache-pause-wait'] == 2 and real.buffering() is None
    if not timed:
        return
    real.seek_to(0)
    assert _wait(lambda: 0.2 < real._mpv.time_pos < 1, 5)
    recorder = real.record_buffer(tmp_path / 'kept.ts', real.buffer_recording_point())
    assert _wait(lambda: (tmp_path / 'kept.ts').is_file() and (tmp_path / 'kept.ts').stat().st_size > 100_000)
    recorder.stop()
    assert not real.stops


@pytest.mark.parametrize('gathered', [False, True])
def test_real_libmpv_plays_on_while_nothing_comes_in(real, sends, gathered):
    """The connection is gone for three seconds, and then sends what it missed."""
    data = _made('-c:v', 'mpeg2video', '-g', '12', '-f', 'mpegts')

    def wait(number):
        return 3 if number == 80 else 0 if 80 < number <= 110 else 0.1

    if gathered:
        real.set_buffering(5, 2)
    real.play(sends(data, wait))
    end = 7 if gathered else 10
    assert _wait(lambda: (real._mpv.time_pos or 0) > end, 25)
    assert bool(real.stops) is not gathered


@pytest.mark.parametrize('bitrate', ['max', 4_000_000])
def test_real_libmpv_on_a_connection_too_slow_for_the_best_quality(real, tmp_path, bitrate):
    """What was gathered runs out all the same. Only a quality that fits plays on."""
    import http.server

    rates, master = {}, '#EXTM3U\n'
    for name, kilobits, bandwidth in (('high', 1600, 8_000_000), ('low', 500, 3_000_000)):
        rate = f'{kilobits}k'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25', '-t', '40', '-c:v', 'mpeg2video', '-g', '25',
                        '-b:v', rate, '-minrate', rate, '-maxrate', rate, '-bufsize', rate, '-f', 'hls', '-hls_time', '1',
                        '-hls_list_size', '0', f'{name}.m3u8'], cwd=tmp_path, timeout=30, check=True)
        rates[name] = sum(part.stat().st_size for part in tmp_path.glob(f'{name}*.ts')) / 40
        master += f'#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},RESOLUTION=320x180\n{name}.m3u8\n'
    (tmp_path / 'all.m3u8').write_text(master)
    link, line = rates['high'] * 0.6, threading.Lock()
    assert link > rates['low'] * 1.3

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = (tmp_path / self.path.strip('/')).read_bytes()
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            piece = int(link / 20)
            try:
                for at in range(0, len(data), piece):
                    if self.path.endswith('.ts'):
                        # One connection for all of them, however many are asked for at once.
                        with line:
                            time.sleep(0.05)
                    self.wfile.write(data[at:at + piece])
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Slow)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        real.set_stream_bitrate(bitrate)
        real.set_buffering(2, 1)
        real.play(f'http://127.0.0.1:{server.server_port}/all.m3u8')
        assert _wait(lambda: real.stops or (real._mpv.time_pos or 0) > 12, 40)
        assert bool(real.stops) is (bitrate == 'max')
    finally:
        real.stop()
        server.shutdown()
        server.server_close()


def _gathered(engine):
    """A channel with two qualities that gathered what it starts with, and plays."""
    player, mpv, _seen = engine
    player.set_handlers(on_waiting=lambda _on: None)
    player.set_buffering(30, 15)
    player.play('live')
    mpv.observed['track-list']('track-list', _hls_tracks())
    _fills(mpv, True)
    _fills(mpv, False, 100)
    assert mpv.props['cache-pause-wait'] == 15 and mpv.props['cache-pause-initial'] is False
    mpv.messages.clear()
    return player, mpv


def test_another_quality_is_gathered_before_it_runs(engine):
    player, mpv = _gathered(engine)
    assert player.set_video_quality(1)
    assert mpv.messages[-1] == ('seek', '0', 'relative', 'exact')
    assert mpv.props['cache-pause-wait'] == 30 and mpv.props['cache-pause-initial'] is True
    _fills(mpv, True, 50)
    assert player.buffering() == (15, 30, True)
    # Changed once more meanwhile: it waits already.
    mpv.messages.clear()
    assert player.set_video_quality(1)
    assert not [message for message in mpv.messages if message[0] == 'seek'] and mpv.props['cache-pause-wait'] == 30
    _fills(mpv, False, 100)
    assert mpv.props['cache-pause-wait'] == 15 and mpv.props['cache-pause-initial'] is False


def test_the_same_quality_or_no_buffering_leaves_the_channel_running(engine):
    player, mpv = _gathered(engine)
    assert player.set_video_quality(2) and not mpv.messages and mpv.props['cache-pause-wait'] == 15
    player.play('other')
    mpv.observed['track-list']('track-list', _hls_tracks())
    mpv.messages.clear()
    assert player.set_video_quality(1)
    assert [message[0] for message in mpv.messages] == ['set', 'set'] and mpv.props['cache-pause-initial'] is False


@pytest.mark.parametrize('at_once', [False, True])
def test_a_quality_that_could_not_be_chosen_gathers_nothing(engine, monkeypatch, at_once):
    player, mpv = _gathered(engine)
    player.show_message = lambda _text: None
    replies = []

    def refuse(*_args):
        if at_once:
            raise RuntimeError('closing')
        replies.append(Future())
        return replies[-1]

    monkeypatch.setattr(mpv, 'command_async', refuse)
    assert player.set_video_quality(1) is not at_once
    for reply in replies[:2]:
        reply.set_exception(SystemError('failed'))
    assert mpv.props['cache-pause-wait'] == 15 and mpv.props['cache-pause-initial'] is False


@pytest.mark.parametrize('live', [False, True])
def test_real_libmpv_gathers_again_after_a_change_of_quality(real, tmp_path, live):
    import http.server

    master = '#EXTM3U\n'
    for name, size, rate in (('low', '160x90', 350_000), ('high', '320x180', 900_000)):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25', '-f', 'lavfi', '-i', 'sine', '-t', '50',
                        '-c:v', 'mpeg2video', '-g', '25', '-c:a', 'aac', '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0',
                        f'{name}.m3u8'], cwd=tmp_path, timeout=30, check=True)
        master += f'#EXT-X-STREAM-INF:BANDWIDTH={rate},RESOLUTION={size}\n{name}.m3u8\n'
    (tmp_path / 'all.m3u8').write_text(master)
    began = time.monotonic()

    class Lists(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = tmp_path / self.path.strip('/')
            body = path.read_bytes()
            if live and path.stem in ('low', 'high'):
                # The last six seconds, as a broadcaster offers them.
                last = int(time.monotonic() - began) + 8
                body = (f'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:{last - 6}\n' + ''.join(
                    f'#EXTINF:1.0,\n{path.stem}{number}.ts\n' for number in range(last - 6, min(last, 50)))).encode()
            elif path.suffix == '.ts':
                time.sleep(0.4)
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Lists)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        real.set_buffering(4, 1)
        real.play(f'http://127.0.0.1:{server.server_port}/all.m3u8')
        assert _wait(lambda: (real._mpv.time_pos or 0) > 1 and real.buffering() is None)
        choices, high = real.video_qualities()
        low = choices[-1][0]
        assert low != high and real.set_video_quality(low)
        assert _wait(lambda: (state := real.buffering()) and state.starting and state.target == 4)
        assert _wait(lambda: real.buffering() is None)
        assert real.video_qualities()[1] == low and real._mpv.demuxer_cache_duration > 3
        at = real._mpv.time_pos
        assert _wait(lambda: real._mpv.time_pos > at + 1)
        assert not real._mpv['cache-pause-initial'] and real._mpv['cache-pause-wait'] == 1
    finally:
        real.stop()
        server.shutdown()
        server.server_close()


def test_buffering_turned_on_and_off_while_a_channel_plays(engine):
    player, mpv, _seen = engine
    player.set_handlers(on_playing=lambda: None, on_waiting=lambda _on: None)
    player.change_buffering(5, 5)
    assert 'cache-pause-wait' not in mpv.props
    player.play('live')
    mpv.fire(_event(_EventID.PLAYBACK_RESTART))
    mpv.messages.clear()
    player.change_buffering(0, 1)
    assert not mpv.messages
    player.change_buffering(30, 15)
    player.change_buffering(30, 15)
    assert mpv.messages == [('seek', '0', 'relative', 'exact')]
    assert mpv.props['cache-pause-initial'] is True and mpv.props['cache-pause-wait'] == 30
    _fills(mpv, True, 10)
    # Another choice while it waits, and then none.
    player.change_buffering(5, 5)
    assert player.buffering().target == 5 and player.buffering().starting and len(mpv.messages) == 1
    player.change_buffering(0, 1)
    assert mpv.props['cache-pause-initial'] is False and mpv.props['cache-pause-wait'] == 1 and len(mpv.messages) == 1
    _fills(mpv, False, 100)
    assert player.buffering() is None and mpv.props['cache-pause-wait'] == 1


def test_buffering_turned_on_before_the_first_picture(engine):
    player, mpv, _seen = engine
    player.set_handlers(on_playing=lambda: None, on_waiting=lambda _on: None)
    player.play('live')
    player.change_buffering(15, 10)
    assert mpv.props['cache-pause-initial'] is True and mpv.props['cache-pause-wait'] == 15 and not mpv.messages
    # It was for this channel only; the next one is told by the window.
    player.play('other')
    assert mpv.props['cache-pause-initial'] is False and mpv.props['cache-pause-wait'] == 1


def test_real_libmpv_gathers_when_buffering_is_turned_on(real, sends):
    data = _made('-c:v', 'mpeg2video', '-g', '12', '-f', 'mpegts')
    real.play(sends(data, lambda _number: 0.1))
    assert _wait(lambda: (real._mpv.time_pos or 0) > 1)
    at = real._mpv.time_pos
    real.change_buffering(4, 2)
    assert _wait(lambda: (state := real.buffering()) and state.target == 4 and state.seconds > 1)
    # It stands still where it was.
    assert real._mpv.time_pos < at + 1
    assert _wait(lambda: real.buffering() is None) and real._mpv.demuxer_cache_duration > 3
    assert _wait(lambda: real._mpv.time_pos > at + 1) and real._mpv['cache-pause-wait'] == 2
    # Turned off in the middle of a wait, it plays with what is there.
    real.change_buffering(30, 15)
    assert _wait(lambda: real.buffering() is not None)
    real.change_buffering(0, 1)
    assert _wait(lambda: real.buffering() is None, 5)
    assert not real._mpv['cache-pause-initial'] and real._mpv['cache-pause-wait'] == 1


def test_only_the_sound_of_the_quality_that_plays_is_offered(engine):
    """With another's, both pictures would be downloaded."""
    player, mpv, _seen = engine
    player.play('live')
    mpv.track_list = _hls_tracks()
    assert [track for track, _name in player.audio_tracks()] == [5]
    mpv.aid = 5
    player.set_audio_track(3)
    assert mpv.aid == 5
    # Sound of its own is for every quality.
    mpv.track_list[2]['program-ids'] = [0, 1]
    mpv.track_list[3]['external'] = True
    assert [track for track, _name in player.audio_tracks()] == [3, 4, 5]
    player.set_audio_track(3)
    assert mpv.aid == 3
    # Without program numbers the rate tells them apart.
    mpv.track_list = [{'id': 1, 'type': 'video', 'hls-bitrate': 8, 'selected': True}, {'id': 2, 'type': 'video', 'hls-bitrate': 4},
                      {'id': 1, 'type': 'audio', 'hls-bitrate': 8}, {'id': 2, 'type': 'audio', 'hls-bitrate': 4}, {'id': 3, 'type': 'audio'}]
    assert [track for track, _name in player.audio_tracks()] == [1, 3]


def test_choosing_the_same_quality_brings_its_own_sound_back(engine):
    player, mpv, _seen = engine
    player.play('live')
    tracks = _hls_tracks()
    tracks[4]['selected'], tracks[2]['selected'] = False, True
    mpv.observed['track-list']('track-list', tracks)
    assert player.set_video_quality(2)
    assert mpv.messages == [('set', 'file-local-options/vid', '2'), ('set', 'file-local-options/aid', '5')]


def test_the_last_of_two_quick_choices_wins(engine):
    player, mpv, _seen = engine
    player.play('live')
    mpv.observed['track-list']('track-list', _hls_tracks())
    # mpv has not said yet that it changed.
    assert player.set_video_quality(1) and player.set_video_quality(2)
    assert mpv.messages[-2:] == [('set', 'file-local-options/vid', '2'), ('set', 'file-local-options/aid', '5')]
    mpv.messages.clear()
    assert player.set_video_quality(2) and not mpv.messages


def _mpv_042(mpv, current, rates=((0, 550_000, '320x180'), (1, 950_000, '640x360'), (2, 100_000, ''))):
    mpv.observed['edition-list']('edition-list', [
        {'id': key, 'metadata': {'variant_bitrate': str(rate)}, 'title': f'Bitrate: {rate} ({size} aac)'} for key, rate, size in rates])
    mpv.observed['current-edition']('current-edition', current)


@pytest.mark.parametrize('bitrate, chosen', [('min', '0'), (300_000, '0'), (600_000, '0'), (2_000_000, '1'), ('max', '1')])
def test_the_lowest_quality_still_has_a_picture(engine, bitrate, chosen):
    player, mpv, _seen = engine
    player.set_stream_bitrate(bitrate)
    player.play('live')
    _mpv_042(mpv, 2)
    assert mpv.messages == [('set', 'file-local-options/edition', chosen)]
    # Only once. The menu stays, also while sound alone plays.
    mpv.observed['current-edition']('current-edition', 2)
    assert len(mpv.messages) == 1
    assert [key for key, _label in player.video_qualities()[0]] == [1, 0] and player.video_qualities()[1] is None
    assert player.set_video_quality(1) and mpv.messages[-1] == ('set', 'file-local-options/edition', '1')


def test_radio_and_pictures_are_left_as_they_are(engine):
    player, mpv, _seen = engine
    player.set_stream_bitrate('min')
    player.play('radio')
    _mpv_042(mpv, 0, ((0, 64_000, ''), (1, 128_000, '')))
    player.play('live')
    _mpv_042(mpv, 0)
    queued = []
    player.set_handlers(schedule=queued.append)
    player.play('sound')
    _mpv_042(mpv, 2)
    player.play('next')
    for deliver in queued:
        deliver()
    assert not mpv.messages


@pytest.fixture
def two_qualities(tmp_path):
    """A live channel with two pictures, and one quality of sound alone. ``asked()`` is what was fetched since the last time."""
    _needs_mpv_and_ffmpeg()
    import http.server

    master = '#EXTM3U\n'
    for name, size, rate in (('low', '160x90', 550_000), ('high', '320x180', 950_000), ('sound', '', 100_000)):
        picture = ['-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25'] if size else []
        subprocess.run(['ffmpeg', '-v', 'error', *picture, '-f', 'lavfi', '-i', 'sine', '-t', '50', '-c:v', 'mpeg2video', '-g', '25', '-c:a', 'aac',
                        '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0', f'{name}.m3u8'], cwd=tmp_path, timeout=30, check=True)
        master += f'#EXT-X-STREAM-INF:BANDWIDTH={rate}{",RESOLUTION=" + size if size else ""}\n{name}.m3u8\n'
    (tmp_path / 'all.m3u8').write_text(master)
    began, fetched = time.monotonic(), []

    class Lists(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = tmp_path / self.path.strip('/')
            body = path.read_bytes()
            if path.suffix == '.ts':
                fetched.append(path.stem.rstrip('0123456789'))
            elif path.stem != 'all':
                last = int(time.monotonic() - began) + 6
                body = (f'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:{last - 6}\n' + ''.join(
                    f'#EXTINF:1.0,\n{path.stem}{number}.ts\n' for number in range(last - 6, min(last, 50)))).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Lists)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def asked(seconds=3):
        time.sleep(1.5)
        fetched.clear()
        time.sleep(seconds)
        return set(fetched)

    yield types.SimpleNamespace(url=f'http://127.0.0.1:{server.server_port}/all.m3u8', asked=asked)
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize('bitrate', ['min', 300_000])
def test_real_libmpv_shows_a_picture_at_the_lowest_quality(real, two_qualities, bitrate):
    ended = []
    real.set_handlers(on_playing=lambda: None, on_stopped=lambda: ended.append('stopped'), on_error=lambda: ended.append('error'))
    real.set_stream_bitrate(bitrate)
    real.play(two_qualities.url)
    assert _wait(lambda: real._mpv.height == 90)
    assert two_qualities.asked() == {'low'} and not ended
    assert len(real.video_qualities()[0]) == 2


def test_real_libmpv_downloads_one_quality(real, two_qualities):
    real.play(two_qualities.url)
    assert _wait(lambda: real._mpv.height == 180 and (real._mpv.time_pos or 0) > 0.5)
    choices, high = real.video_qualities()
    low = choices[-1][0]
    # The last of two quick choices.
    assert real.set_video_quality(low) and real.set_video_quality(high)
    assert two_qualities.asked() == {'high'} and real._mpv.height == 180
    assert real.set_video_quality(low)
    assert _wait(lambda: real._mpv.height == 90)
    for track in [track['id'] for track in real._mpv.track_list if track['type'] == 'audio']:
        real.set_audio_track(track)
    assert len(real.audio_tracks()) == 1 and two_qualities.asked() == {'low'}


@pytest.mark.parametrize('film', [True, False])
def test_real_libmpv_tells_a_film_where_the_server_cannot_seek(real, sends, tmp_path, film):
    """Such a server says no size to mpv 0.42, and the film would begin again as a channel that was cut off."""
    path = tmp_path / 'film.mkv'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=160x90:r=5', '-t', '90', '-c:v', 'mpeg4', '-g', '5', '-f', 'matroska',
                    *([] if film else ['-live', '1']), str(path)], timeout=30, check=True)
    playing, ended = threading.Event(), threading.Event()
    real.set_handlers(on_playing=playing.set, on_stopped=ended.set)
    # A film comes as fast as it can, a channel as it is sent.
    real.play(sends(path.read_bytes(), lambda _number: 0 if film else 0.1))
    assert playing.wait(15)
    assert _wait(real.has_an_end, 3) is film
