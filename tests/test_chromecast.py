from types import SimpleNamespace
from uuid import UUID

import pytest

from tvhplayer.core.chromecast import CastManager, cast_media_type, cast_url_error


@pytest.fixture(autouse=True)
def without_ffmpeg(monkeypatch):
    """Streams go to the receiver as the server sends them; the tests of converting say otherwise."""
    monkeypatch.setattr('tvhplayer.core.chromecast.can_convert', lambda: False)


class ImmediateExecutor:
    def submit(self, function, *args):
        function(*args)

    def shutdown(self, **_kwargs):
        pass


class FakeBrowser:
    def __init__(self):
        self.stopped = False

    def stop_discovery(self):
        self.stopped = True


class FakeMediaController:
    def __init__(self):
        self.listener = None
        self.played = []
        self.stops = 0

    def register_status_listener(self, listener):
        self.listener = listener

    def play_media(self, url, content_type, **options):
        self.played.append((url, content_type, options))
        self.listener.new_media_status(SimpleNamespace(player_state='PLAYING', content_id=url, idle_reason=None))

    def stop(self):
        self.stops += 1


class FakeDefaultMediaReceiver:
    def __init__(self):
        self.played = []

    def play_media(self, url, content_type, **options):
        self.played.append((url, content_type, options))
        callback = options.get('callback_function')
        if callback is not None:
            callback(True, {'type': 'MEDIA_STATUS'})


class FakeCast:
    def __init__(self, uuid, name, cast_type='cast', model='TV'):
        self.cast_info = SimpleNamespace(
            uuid=uuid,
            friendly_name=name,
            cast_type=cast_type,
            model_name=model,
            host='192.168.1.30',
            port=8009,
        )
        self.media_controller = FakeMediaController()
        self.status = SimpleNamespace(volume_muted=False, volume_level=0.5)
        self.socket_client = SimpleNamespace(is_connected=True)
        self.waited = False
        self.disconnected = False
        self.volumes = []
        self.mutes = []
        self.handlers = []

    def wait(self, timeout=None):
        self.waited = timeout

    def set_volume(self, value):
        self.volumes.append(value)

    def set_volume_muted(self, muted):
        self.mutes.append(muted)

    def register_status_listener(self, listener):
        self.receiver_listener = listener

    def register_connection_listener(self, listener):
        self.connection_listener = listener

    def register_handler(self, handler):
        self.handlers.append(handler)

    def disconnect(self, timeout=None):
        self.disconnected = True


def test_cast_urls_must_be_fetchable_by_the_receiver():
    assert 'LAN address' in cast_url_error('http://127.0.0.1:9981/stream/channel/one')
    assert 'LAN address' in cast_url_error('http://localhost:9981/stream/channel/one')
    assert 'username or password' in cast_url_error('http://user:pass@tv.local/stream/channel/one')
    assert cast_url_error('http://192.168.1.20:9981/playlist/ticket/channel/one?ticket=abc') == ''


def test_cast_media_types_cover_live_and_adaptive_streams():
    assert cast_media_type('http://tv/stream.ts?ticket=one') == 'video/mp2t'
    assert cast_media_type('http://tv/live/index.m3u8') == 'application/vnd.apple.mpegurl'
    assert cast_media_type('https://tv/video.mp4') == 'video/mp4'


def test_manager_discovers_video_devices_and_controls_one(qapp):
    ident = '00000000-0000-0000-0000-000000000001'
    living = FakeCast(ident, 'Living room')
    kitchen = FakeCast('00000000-0000-0000-0000-000000000002', 'Kitchen display', model='Nest Hub')
    speaker = FakeCast('00000000-0000-0000-0000-000000000003', 'Speaker', cast_type='audio')
    browser = FakeBrowser()
    backend = SimpleNamespace(
        discovery=SimpleNamespace(discover_chromecasts=lambda **_kwargs: (
            [living.cast_info, speaker.cast_info, kitchen.cast_info], browser)),
        get_chromecast_from_host=lambda *_args, **_kwargs: living,
    )
    manager = CastManager(backend=backend, executor=ImmediateExecutor(), relay_factory=FakeRelay)
    devices = []
    connections = []
    playing = []
    manager.devices_changed.connect(lambda found: devices.extend(found))
    manager.connected.connect(lambda uuid, name: connections.append((uuid, name)))
    manager.playing.connect(lambda: playing.append(True))

    manager.discover()

    assert [device.name for device in devices] == ['Kitchen display', 'Living room']
    manager.connect_to(ident)
    assert living.waited == 10
    assert connections == [(ident, 'Living room')]

    assert manager.play('http://tv.local/live.ts?ticket=one', 'News') is True
    assert living.media_controller.played == [(
        manager._expected_url,
        'video/mp2t',
        {'title': 'News', 'stream_type': 'LIVE',
         'callback_function': living.media_controller.played[0][2]['callback_function']},
    )]
    assert playing == [True]
    assert manager.is_playing is True

    manager.set_volume(35)
    manager.set_muted(True)
    assert living.volumes == [0.35]
    assert living.mutes == [True]

    manager.stop()
    assert living.media_controller.stops == 1
    manager.disconnect()
    assert living.disconnected is True
    manager.close()
    assert browser.stopped is True


class FakeRelay:
    counter = 0

    def __init__(self, source, receiver):
        type(self).counter += 1
        self.source = source
        self.url = f'http://192.168.1.2:40000/token/{self.counter}'
        self.closed = False

    def inspect(self):
        return 'video/mp2t'

    def close(self):
        self.closed = True


@pytest.fixture
def casting(qapp):
    info = FakeCast(str(UUID(int=1)), 'TV').cast_info
    clients = []

    def factory(*_args, **_kwargs):
        client = FakeCast(info.uuid, info.friendly_name)
        clients.append(client)
        return client

    backend = SimpleNamespace(
        discovery=SimpleNamespace(discover_chromecasts=lambda **_kwargs: ([info], FakeBrowser())),
        get_chromecast_from_host=factory,
    )
    manager = CastManager(backend=backend, executor=ImmediateExecutor(), relay_factory=FakeRelay)
    manager.discover()
    manager.connect_to(info.uuid)
    yield manager, clients
    manager.close()


def status(state, url=None):
    return SimpleNamespace(player_state=state, content_id=url, idle_reason=None)


def test_disconnect_and_reconnect_constructs_a_new_socket_client(casting):
    manager, clients = casting
    uuid = manager.connected_uuid
    manager.disconnect()
    manager.connect_to(uuid)
    assert len(clients) == 2
    assert clients[0].disconnected
    assert not clients[1].disconnected


def test_late_receiver_status_cannot_revive_disconnected_playback(casting):
    manager, clients = casting
    manager.play('http://127.0.0.1:9981/live', 'News')
    url = manager._expected_url
    listener = clients[-1].media_controller.listener
    relay = manager._relay
    manager.disconnect()
    listener.new_media_status(status('PLAYING', url))
    assert not manager.is_playing
    assert relay.closed


def test_old_channel_status_and_load_failure_do_not_change_new_channel(casting):
    manager, clients = casting
    manager.play('http://127.0.0.1:9981/one', 'One')
    old_url = manager._expected_url
    callback = clients[-1].media_controller.played[-1][2]['callback_function']
    manager.play('http://127.0.0.1:9981/two', 'Two')
    url = manager._expected_url
    clients[-1].media_controller.listener.new_media_status(status('IDLE', old_url))
    callback(False, None)
    assert manager.is_playing
    assert manager._expected_url == url


def test_idle_without_new_content_during_startup_is_ignored(casting):
    manager, clients = casting
    clients[-1].media_controller.play_media = lambda *_args, **_kwargs: None
    manager.play('http://localhost:9981/live', 'News')
    clients[-1].media_controller.listener.new_media_status(status('IDLE'))
    assert manager._watchdog.isActive()
    assert manager._expected_url
    assert not manager.is_playing


def test_load_timeout_closes_relay_and_reports_failure(casting):
    manager, clients = casting
    clients[-1].media_controller.play_media = lambda *_args, **_kwargs: None
    errors = []
    manager.failed.connect(errors.append)
    manager.play('http://localhost:9981/live', 'News')
    relay = manager._relay
    manager._load_timeout()
    assert errors and 'did not start' in errors[0]
    assert relay.closed
    assert not manager._expected_url


def test_receiver_volume_and_mute_updates_are_reported_without_commands(casting):
    manager, clients = casting
    updates = []
    manager.audio_changed.connect(lambda volume, muted: updates.append((volume, muted)))
    clients[-1].receiver_listener.new_cast_status(SimpleNamespace(volume_level=0.27, volume_muted=True))
    assert updates == [(27, True)]
    assert manager.is_muted
    assert manager.volume == 27
    assert not clients[-1].volumes


class QueuedExecutor:
    def __init__(self):
        self.pending = []

    def submit(self, fn, *args):
        self.pending.append((fn, args))

    def drain(self):
        while self.pending:
            fn, args = self.pending.pop(0)
            fn(*args)

    def shutdown(self, **_kwargs):
        self.drain()


def test_stop_cancels_a_load_still_in_the_worker_queue(casting):
    manager, clients = casting
    executor = QueuedExecutor()
    manager._control = manager._streams = executor
    manager.play('http://localhost:9981/live', 'News')
    manager.stop()
    executor.drain()
    assert not clients[-1].media_controller.played
    assert not manager._expected_url


def test_switching_receiver_invalidates_the_old_receiver_callbacks(casting):
    manager, clients = casting
    manager.play('http://localhost:9981/live', 'News')
    listener = clients[0].media_controller.listener
    old_url = manager._expected_url
    manager.connect_to(manager.connected_uuid)
    listener.new_media_status(status('PLAYING', old_url))
    assert len(clients) == 2
    assert clients[0].disconnected
    assert not manager.is_playing


def test_socket_callbacks_update_state_only_on_the_qt_thread(casting, qapp):
    import threading

    manager, clients = casting
    clients[-1].media_controller.play_media = lambda *_args, **_kwargs: None
    manager.play('http://localhost:9981/live', 'News')
    listener = clients[-1].media_controller.listener
    thread = threading.Thread(target=lambda: listener.new_media_status(status('PLAYING', manager._expected_url)))
    thread.start()
    thread.join(timeout=1)
    assert not manager.is_playing
    qapp.processEvents()
    assert manager.is_playing


def test_shutdown_closes_a_relay_waiting_for_qt_delivery(casting):
    manager, clients = casting
    manager._post = lambda fn, cleanup=None: None
    manager.play('http://localhost:9981/live', 'News')
    pending = [resource for kind, resource in manager._pending_resources if kind == 'relay']
    assert len(pending) == 1
    manager.close()
    assert pending[0].closed


def test_current_load_failure_clears_watchdog_and_stream(casting):
    manager, clients = casting
    errors = []
    manager.failed.connect(errors.append)
    manager.play('http://localhost:9981/live', 'News')
    callback = clients[-1].media_controller.played[-1][2]['callback_function']
    callback(True, {'type': 'LOAD_FAILED'})
    assert errors
    assert not manager.is_playing
    assert not manager._watchdog.isActive()


def test_idle_from_an_old_media_session_does_not_stop_current_stream(casting):
    manager, clients = casting
    clients[-1].media_controller.play_media = lambda *_args, **_kwargs: None
    manager.play('http://localhost:9981/live', 'News')
    listener = clients[-1].media_controller.listener
    current = status('PLAYING', manager._expected_url)
    current.media_session_id = 20
    listener.new_media_status(current)
    stale = status('IDLE', manager._expected_url)
    stale.media_session_id = 19
    listener.new_media_status(stale)
    assert manager.is_playing


def test_automatic_profile_falls_back_and_remembers_working_receiver_choice(casting, monkeypatch):
    from tvhplayer.core import tvheadend
    from tvhplayer.core.models import Channel, StreamProfile

    manager, clients = casting
    requested = []
    profiles = [StreamProfile('mp4', 'webtv-h264-aac-mp4'), StreamProfile('ts', 'webtv-h264-aac-mpegts'),
                StreamProfile('webm', 'webtv-vp8-vorbis-webm'),
                StreamProfile('silent', 'webtv-h264-vorbis-mp4')]
    source = SimpleNamespace(
        list_profiles=lambda: profiles,
        stream_url=lambda _channel, profile=None: requested.append(profile) or f'http://localhost/{profile}',
        close=lambda: None,
    )
    monkeypatch.setattr(tvheadend, 'create_backend', lambda _server: source)
    original_play = clients[-1].media_controller.play_media

    def receiver_play(url, kind, **options):
        if kind == 'video/mp4':
            options['callback_function'](True, {'type': 'LOAD_FAILED'})
        else:
            original_play(url, kind, **options)

    clients[-1].media_controller.play_media = receiver_play
    learned = []
    manager.automatic_profile_worked.connect(lambda key, profile: learned.append((key, profile)))
    channel = Channel(uuid='channel', name='TV')
    manager.play_channel({'url': 'http://localhost:9981'}, channel)
    assert requested == ['mp4', 'webm']
    assert manager.is_playing
    assert learned[-1][1] == 'webm'
    assert clients[-1].media_controller.played[-1][1] == 'video/webm'

    requested.clear()
    manager.stop()
    manager.play_channel({'url': 'http://localhost:9981'}, channel)
    assert requested == ['webm']

    # A choice learned on one server does not reorder another server's profiles.
    requested.clear()
    manager.play_channel({'url': 'http://other:9981'}, channel)
    assert requested == ['mp4', 'webm']


def test_manual_cast_profile_is_respected_without_automatic_fallback(casting, monkeypatch):
    from tvhplayer.core import tvheadend
    from tvhplayer.core.models import Channel, StreamProfile

    manager, clients = casting
    requested = []
    source = SimpleNamespace(
        list_profiles=lambda: [StreamProfile('chosen', 'webtv-h264-aac-matroska')],
        stream_url=lambda _channel, profile=None: requested.append(profile) or 'http://localhost/live',
        close=lambda: None,
    )
    monkeypatch.setattr(tvheadend, 'create_backend', lambda _server: source)
    errors = []
    manager.failed.connect(errors.append)
    clients[-1].media_controller.play_media = lambda _url, _kind, **options: options['callback_function'](False, None)
    manager.play_channel({'url': 'http://localhost:9981'}, Channel(uuid='c', name='TV'), 'chosen')
    assert requested == ['chosen']
    assert len(errors) == 1


def test_load_uses_default_media_receiver_instead_of_active_cast_app(qapp):
    # YouTube and similar apps expose the media namespace; without forcing the
    # Default Media Receiver, LOAD would target that app instead of CC1AD845.
    living = FakeCast('00000000-0000-0000-0000-000000000001', 'Living room')
    backend = SimpleNamespace(
        discovery=SimpleNamespace(discover_chromecasts=lambda **_kwargs: ([living.cast_info], FakeBrowser())),
        get_chromecast_from_host=lambda *_args, **_kwargs: living,
        controllers=SimpleNamespace(media=SimpleNamespace(
            DefaultMediaReceiverController=FakeDefaultMediaReceiver)),
        config=SimpleNamespace(APP_MEDIA_RECEIVER='CC1AD845'),
    )
    manager = CastManager(backend=backend, executor=ImmediateExecutor(), relay_factory=FakeRelay)
    manager.discover()
    manager.connect_to(living.cast_info.uuid)

    assert manager.play('http://tv.local/live.ts?ticket=one', 'News') is True

    assert len(living.handlers) == 1
    dmr = living.handlers[0]
    assert isinstance(dmr, FakeDefaultMediaReceiver)
    assert living._tvhplayer_dmr is dmr
    assert dmr.played[0][0] == manager._expected_url
    assert dmr.played[0][1] == 'video/mp2t'
    assert dmr.played[0][2]['title'] == 'News'
    assert dmr.played[0][2]['stream_type'] == 'LIVE'
    assert living.media_controller.played == []
    manager.close()


@pytest.mark.parametrize('action', ['stop', 'replace', 'disconnect', 'close'])
def test_deferred_receiver_launch_cannot_send_a_cancelled_load(casting, action):
    # Use the real controller's launch chaining: a fake that sends immediately
    # cannot expose the race between play_media() returning and LAUNCH finishing.
    pychromecast = pytest.importorskip('pychromecast')
    manager, clients = casting
    manager._backend = pychromecast
    cast = clients[-1]
    launches = []
    sent = []
    receiver = SimpleNamespace(
        app_id='YouTube',
        launch_app=lambda _app_id, **options: launches.append(options['callback_function']),
    )
    socket = SimpleNamespace(
        receiver_controller=receiver,
        app_namespaces={'urn:x-cast:com.google.cast.media'},
        send_app_message=lambda _namespace, data, **_options: sent.append(data),
    )
    cast.register_handler = lambda handler: handler.registered(socket)
    failures = []
    manager.failed.connect(failures.append)
    manager.play('http://localhost/one', 'One')
    old_url = manager._expected_url
    assert len(launches) == 1
    assert not sent

    if action == 'replace':
        manager.play('http://localhost/two', 'Two')
        current_url = manager._expected_url
    else:
        getattr(manager, action)()

    # The TV finishes the launch after the user has already cancelled the load.
    launches[0](True, {})
    assert not sent
    assert not failures
    if action == 'replace':
        launches[1](True, {})
        assert [message['media']['contentId'] for message in sent] == [current_url]
        assert current_url != old_url


def test_cancel_during_legacy_blocking_launch_does_not_send_load(casting):
    manager, clients = casting
    cast = clients[-1]
    cast.start_app = lambda _app_id: manager.stop()
    manager.play('http://localhost/live', 'News')
    assert not cast.media_controller.played



def test_a_receiver_playing_something_else_is_never_stopped(casting):
    # Connecting and disconnecting ended the video someone was watching in another app.
    manager, clients = casting
    first = clients[0]
    first.media_controller.status = SimpleNamespace(content_id='someones-video')
    manager.stop()
    manager.disconnect()
    assert first.disconnected and first.media_controller.stops == 0

    # Ours at first, then someone starts another app on it.
    manager.connect_to(manager.devices[0].uuid)
    second = clients[1]
    manager.play('http://localhost:9981/live', 'News')
    second.media_controller.status = SimpleNamespace(content_id='someones-video')
    manager.disconnect()
    assert second.media_controller.stops == 0

    manager.connect_to(manager.devices[0].uuid)
    third = clients[2]
    manager.play('http://localhost:9981/live', 'News')
    third.media_controller.status = SimpleNamespace(content_id=manager._expected_url)
    manager.disconnect()
    assert third.media_controller.stops == 1


def _pump(qapp, until, seconds=5):
    import time

    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, 'it did not happen'
        qapp.processEvents()
        time.sleep(0.005)


def _threaded(qapp, client, relay=FakeRelay, search=None):
    info = client.cast_info
    backend = SimpleNamespace(
        discovery=SimpleNamespace(discover_chromecasts=search or (lambda **_kwargs: ([info], FakeBrowser()))),
        get_chromecast_from_host=lambda *_args, **_kwargs: client)
    manager = CastManager(backend=backend, relay_factory=relay)
    manager.discover()
    _pump(qapp, lambda: manager.devices)
    return manager


def test_dragging_the_volume_sends_the_latest_and_the_slider_stays(qapp):
    import time

    client = FakeCast(str(UUID(int=1)), 'TV')

    def slow(value):
        time.sleep(0.03)
        client.volumes.append(value)
        client.receiver_listener.new_cast_status(SimpleNamespace(volume_level=value, volume_muted=False))

    client.set_volume = slow
    manager = _threaded(qapp, client)
    manager.VOLUME_SETTLE_MS = 1
    try:
        manager.connect_to(client.cast_info.uuid)
        _pump(qapp, lambda: manager.is_connected)
        manager._volume_settle.setInterval(200)
        shown = []
        for value in range(50, 90):
            manager.set_volume(value)
        manager.audio_changed.connect(lambda volume, _muted: shown.append(volume))
        _pump(qapp, lambda: client.volumes and client.volumes[-1] == 0.89)
        assert len(client.volumes) <= 3
        _pump(qapp, lambda: not manager._volume_settle.isActive())
        assert set(shown) <= {89} and manager.volume == 89
        # The TV's own remote is followed again after that.
        client.receiver_listener.new_cast_status(SimpleNamespace(volume_level=0.2, volume_muted=False))
        _pump(qapp, lambda: manager.volume == 20)
    finally:
        manager.close()


def test_a_slow_server_or_search_does_not_hold_up_the_receiver(qapp):
    import threading
    import time

    gate = threading.Event()

    class SlowRelay(FakeRelay):
        def inspect(self):
            gate.wait(10)
            return 'video/mp2t'

    client = FakeCast(str(UUID(int=1)), 'TV')
    searches = []

    def search(**_kwargs):
        searches.append(True)
        if len(searches) > 1:
            gate.wait(10)
        return [client.cast_info], FakeBrowser()

    manager = _threaded(qapp, client, SlowRelay, search)
    try:
        manager.discover(force=True)
        started = time.monotonic()
        manager.connect_to(client.cast_info.uuid)
        assert manager.connecting_name == 'TV' and not manager.is_connected
        _pump(qapp, lambda: manager.is_connected)
        assert manager.discovering and manager.connecting_name == ''
        manager.play('http://localhost:9981/live', 'News')
        manager.set_muted(True)
        _pump(qapp, lambda: client.mutes)
        assert time.monotonic() - started < 2
    finally:
        gate.set()
        manager.close()


def test_closing_does_not_wait_for_a_connection_attempt(qapp):
    import threading
    import time

    client = FakeCast(str(UUID(int=1)), 'TV')
    gate = threading.Event()
    client.wait = lambda timeout=None: gate.wait(10)
    manager = _threaded(qapp, client)
    manager.CLOSE_SECONDS = 0.2
    manager.connect_to(client.cast_info.uuid)
    started = time.monotonic()
    manager.close()
    assert time.monotonic() - started < 1
    assert all(worker._thread is None or worker._thread.daemon
               for worker in (manager._control, manager._streams, manager._search))
    gate.set()


def test_a_search_shows_devices_as_they_answer_and_keeps_the_one_in_use(qapp, monkeypatch):
    import sys
    import time

    # The real one would open sockets on the network, and may not be installed.
    monkeypatch.setitem(sys.modules, 'zeroconf', SimpleNamespace(Zeroconf=lambda: None))

    client = FakeCast(str(UUID(int=1)), 'TV')
    other = FakeCast(str(UUID(int=2)), 'Bedroom')
    browsers = []

    class Browser(FakeBrowser):
        def __init__(self, listener, _zeroconf):
            self.listener, self.devices = listener, {}
            browsers.append(self)

        def start_discovery(self):
            pass

        def answer(self, info):
            self.devices[info.uuid] = info
            self.listener()

    manager = CastManager(backend=SimpleNamespace(
        discovery=SimpleNamespace(CastBrowser=Browser, SimpleCastListener=lambda add, _remove, _update: add),
        get_chromecast_from_host=lambda *_args, **_kwargs: client))
    manager.SEARCH_SECONDS = 1.5
    try:
        manager.discover()
        _pump(qapp, lambda: browsers)
        started = time.monotonic()
        browsers[0].answer(client.cast_info)
        _pump(qapp, lambda: manager.devices)
        assert manager.discovering and time.monotonic() - started < 1
        manager.connect_to(client.cast_info.uuid)
        _pump(qapp, lambda: manager.is_connected and not manager.discovering)
        assert browsers[0].stopped
        manager.discover(force=True)
        _pump(qapp, lambda: len(browsers) == 2)
        browsers[1].answer(other.cast_info)
        _pump(qapp, lambda: not manager.discovering)
        assert [device.name for device in manager.devices] == ['Bedroom', 'TV']
    finally:
        manager.close()


def test_a_tv_that_cannot_reach_this_computer_is_said_so_at_once(casting, qapp):
    # Behind a firewall the TV showed a black player, and every profile was tried for 30 seconds.
    manager, clients = casting
    messages = []
    manager.failed.connect(messages.append)
    manager.REACH_TIMEOUT_MS = 20
    client = clients[-1]
    client.app_id, client.quits = 'CC1AD845', []
    client.quit_app = lambda timeout=None: client.quits.append(timeout)
    client.media_controller.play_media = lambda *_args, **_options: None
    manager.play('http://localhost:9981/live', 'News')
    manager._relay.requested = False
    manager._auto_context = ({}, None, [('a', 'A', None), ('b', 'B', None)], 'key')
    loading = status('IDLE', manager._expected_url)
    client.media_controller.status = SimpleNamespace(content_id=manager._expected_url)
    manager._media_status(manager._connection, loading)
    _pump(qapp, lambda: messages)
    assert len(messages) == 1 and 'could not reach this computer' in messages[0]
    assert not manager._expected_url and client.quits == [2]

    # Once it has asked for the stream, it is only slow.
    manager.play('http://localhost:9981/live', 'News')
    manager._relay.requested = False
    manager._media_status(manager._connection, status('IDLE', manager._expected_url))
    manager._relay.requested = True
    _pump(qapp, lambda: not manager._reach.isActive())
    assert len(messages) == 1 and manager._expected_url


def test_only_our_own_player_is_closed_on_the_tv():
    from tvhplayer.core.chromecast import CastManager

    calls = []

    def cast(app, playing):
        return SimpleNamespace(
            app_id=app, quit_app=lambda timeout: calls.append('quit'),
            media_controller=SimpleNamespace(
                status=SimpleNamespace(content_id=playing), stop=lambda timeout: calls.append('stop')))

    CastManager._stop_ours(cast('CC1AD845', 'ours'), {'ours'})
    CastManager._stop_ours(cast('CC1AD845', 'ours'), {'ours'}, False)
    CastManager._stop_ours(cast('Other', 'ours'), {'ours'})
    assert calls == ['quit', 'stop', 'stop']
    CastManager._stop_ours(cast('YouTube', 'video'), {'ours'})
    CastManager._stop_ours(cast('CC1AD845', 'someone else'), {'ours'})
    CastManager._stop_ours(cast('CC1AD845', 'ours'), set())
    assert calls == ['quit', 'stop', 'stop']


def test_a_broadcast_is_converted_here_before_the_servers_profiles(casting, monkeypatch):
    # A TV refused every transport stream, and the server's profiles shrink the picture.
    from tvhplayer.core import tvheadend
    from tvhplayer.core.models import Channel, StreamProfile

    monkeypatch.setattr('tvhplayer.core.chromecast.can_convert', lambda: True)
    manager, clients = casting
    requested = []
    profiles = [StreamProfile('webm', 'webtv-vp8-vorbis-webm'), StreamProfile('ts', 'webtv-h264-aac-mpegts'),
                StreamProfile('pass', 'pass')]
    monkeypatch.setattr(tvheadend, 'create_backend', lambda _server: SimpleNamespace(
        list_profiles=lambda: profiles, close=lambda: None,
        stream_url=lambda _channel, profile=None: requested.append(profile) or f'http://localhost/{profile}'))
    manager._working_profiles = {f'{manager.connected_uuid}|http://localhost:9981': 'webm'}
    manager.play_channel({'url': 'http://localhost:9981'}, Channel(uuid='c', name='TV'))
    # What worked before converting was possible does not come first any more.
    assert requested == ['pass'] and manager._relay.convert
    assert clients[-1].media_controller.played[-1][1] == 'video/mp4'
    manager.play_channel({'url': 'http://localhost:9981'}, Channel(uuid='c', name='TV'), 'webm')
    assert not getattr(manager._relay, 'convert', False)
    assert clients[-1].media_controller.played[-1][1] == 'video/webm'
