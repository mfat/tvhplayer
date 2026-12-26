"""Google Cast discovery and playback with Qt-owned state and scoped loads."""

from dataclasses import dataclass
from types import SimpleNamespace
from uuid import UUID
import ipaddress
import queue
import threading
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from .cast_relay import CastRelay, media_type
from .cast_convert import CONVERTED_TYPE, can_convert
from .cast_profiles import AUTO_PROFILE, original_profile, profile_media_type, ranked_cast_profiles

try:
    import pychromecast as _pychromecast
except ImportError as exc:
    _pychromecast = None
    _IMPORT_ERROR = str(exc)
else:
    _IMPORT_ERROR = ''


APP_MEDIA_RECEIVER = 'CC1AD845'
# A receiver still loading does not answer a stop; the next channel must not wait 10 seconds for it.
STOP_SECONDS = 2


@dataclass(frozen=True)
class CastDevice:
    uuid: str
    name: str
    model: str = ''
    host: str = ''
    port: int = 8009


def cast_url_error(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ''
    except ValueError:
        return 'The stream URL is invalid.'
    if parsed.scheme not in ('http', 'https') or not host:
        return 'Chromecast needs an HTTP or HTTPS stream URL.'
    if parsed.username is not None or parsed.password is not None:
        return 'The stream must pass through the relay to keep its username or password private.'
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host.lower().rstrip('.') == 'localhost' or host.lower().endswith('.localhost')
    if loopback:
        return 'Chromecast needs the stream relay for a loopback address, rather than a LAN address change.'
    return ''


def cast_media_type(url):
    return media_type('', url)


class _ReceiverListener:
    def __init__(self, manager, connection):
        self.manager, self.connection = manager, connection

    def new_cast_status(self, status):
        volume = int(round(float(getattr(status, 'volume_level', 0.5)) * 100))
        muted = bool(getattr(status, 'volume_muted', False))
        self.manager._post(lambda: self.manager._audio_status(self.connection, volume, muted))

    def new_connection_status(self, status):
        state = getattr(status, 'status', '')
        if state in ('DISCONNECTED', 'LOST', 'FAILED'):
            self.manager._post(lambda: self.manager._connection_lost(self.connection))


class _MediaListener:
    def __init__(self, manager, connection):
        self.manager, self.connection = manager, connection

    def new_media_status(self, status):
        # PyChromecast mutates its status on the socket thread. Copy what the
        # UI needs before queuing delivery to Qt's main thread.
        snapshot = SimpleNamespace(**{
            field: getattr(status, field, None)
            for field in ('player_state', 'content_id', 'media_session_id', 'idle_reason')
        })
        self.manager._post(lambda: self.manager._media_status(self.connection, snapshot))

    def load_media_failed(self, _queue_item_id, error_code, error_description=None):
        # This event has no content URL. The scoped LOAD response handles the
        # failure; otherwise the watchdog expires without blaming a newer load.
        pass


class _Worker:
    """Runs calls one after another on a daemon thread.

    ThreadPoolExecutor's threads are waited for as Python exits, which kept a
    closed app running until a connection attempt gave up.
    """

    def __init__(self, name):
        self._name = name
        self._calls = queue.SimpleQueue()
        self._thread = None
        self._lock = threading.Lock()

    def submit(self, function, *args):
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()
        self._calls.put((function, args))

    def _run(self):
        while True:
            function, args = self._calls.get()
            if function is None:
                return
            try:
                function(*args)
            except Exception as error:
                print(f'Debug: Cast worker: {type(error).__name__}')

    def shutdown(self, wait=0.0):
        """Let what is queued finish, waiting at most ``wait`` seconds for it."""
        self._calls.put((None, ()))
        thread = self._thread
        if wait and thread is not None:
            thread.join(wait)


class CastManager(QObject):
    devices_changed = pyqtSignal(object)
    discovery_failed = pyqtSignal(str)
    connecting = pyqtSignal(str)
    connected = pyqtSignal(str, str)
    disconnected = pyqtSignal()
    playing = pyqtSignal()
    stopped = pyqtSignal()
    failed = pyqtSignal(str)
    audio_changed = pyqtSignal(int, bool)
    operation_failed = pyqtSignal(str)
    profiles_ready = pyqtSignal(str, object, str)
    profile_selected = pyqtSignal(str)
    automatic_profile_worked = pyqtSignal(str, str)
    _dispatch = pyqtSignal(object)
    START_TIMEOUT_MS = 30000
    SEARCH_SECONDS = 5
    # A receiver reports every step of a volume change; its reports wait this long after the last one asked for.
    VOLUME_SETTLE_MS = 1000
    # A receiver asks for the stream within a second or two of starting to load it.
    REACH_TIMEOUT_MS = 8000
    # How long closing waits for the receiver to be told to stop.
    CLOSE_SECONDS = 2.0

    def __init__(self, parent=None, backend=None, executor=None, relay_factory=CastRelay, known_profiles=None):
        super().__init__(parent)
        self._backend = _pychromecast if backend is None else backend
        # A slow search or server must not hold up a stop, so each has a thread. Everything
        # sent to the receiver goes through one, in order: a stop never overtakes a later channel.
        self._control = executor or _Worker('tvh-cast')
        self._streams = executor or _Worker('tvh-cast-stream')
        self._search = executor or _Worker('tvh-cast-search')
        self._relay_factory = relay_factory
        self._devices = []
        self._cast = self._device = self._relay = self._connecting = None
        # Addresses this app sent to the connected receiver: only those are ever stopped.
        self._sent = set()
        self._discovering = self._playing = self._muted = self._closed = False
        self._connection = self._request = 0
        # Whether what plays comes from a server, with stream profiles.
        self._profiles = True
        self._expected_url = ''
        self._session_id = None
        self._volume = 50
        self._wanted_volume = None
        self._volume_lock = threading.Lock()
        self._late_audio = None
        self._volume_settle = QTimer(self)
        self._volume_settle.setSingleShot(True)
        self._volume_settle.setInterval(self.VOLUME_SETTLE_MS)
        self._volume_settle.timeout.connect(self._volume_settled)
        self._working_profiles = dict(known_profiles or {})
        self._auto_context = None
        self._resource_lock = threading.Lock()
        self._pending_resources = set()
        self._dispatch.connect(lambda function: function())
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._load_timeout)
        self._reach = QTimer(self)
        self._reach.setSingleShot(True)
        self._reach.timeout.connect(self._check_reached)

    @property
    def available(self):
        return self._backend is not None

    @property
    def unavailable_reason(self):
        return '' if self.available else f'Chromecast support is unavailable: {_IMPORT_ERROR}'

    @property
    def devices(self):
        return list(self._devices)

    @property
    def discovering(self):
        return self._discovering

    @property
    def is_connected(self):
        return self._cast is not None

    @property
    def connected_name(self):
        return self._device.name if self._device else ''

    @property
    def connected_uuid(self):
        return self._device.uuid if self._device else ''

    @property
    def connecting_name(self):
        return self._connecting.name if self._connecting else ''

    @property
    def connecting_uuid(self):
        return self._connecting.uuid if self._connecting else ''

    @property
    def is_playing(self):
        return self._playing

    @property
    def is_muted(self):
        return self._muted

    @property
    def volume(self):
        return self._volume

    def _post(self, function, cleanup=None):
        if self._closed:
            if cleanup is not None:
                cleanup()
            return
        if QThread.currentThread() == self.thread():
            function()
        else:
            self._dispatch.emit(lambda: cleanup() if self._closed and cleanup else
                                (None if self._closed else function()))

    def _submit(self, function, *args, worker=None):
        if not self._closed:
            (worker or self._control).submit(function, *args)

    def discover(self, force=False):
        if not self.available:
            self.discovery_failed.emit(self.unavailable_reason)
            return
        if self._discovering or (self._devices and not force):
            return
        self._discovering = True
        self._submit(self._discover, worker=self._search)

    @staticmethod
    def _described(infos):
        return [CastDevice(str(info.uuid), info.friendly_name or 'Chromecast',
                           info.model_name or '', info.host, info.port or 8009)
                for info in infos if info.cast_type not in ('audio', 'group')]

    def _discover(self):
        browser = None
        try:
            discovery = self._backend.discovery
            if hasattr(discovery, 'CastBrowser'):
                import zeroconf

                changed = threading.Event()
                listener = discovery.SimpleCastListener(
                    lambda *_args: changed.set(), lambda *_args: changed.set(), lambda *_args: changed.set())
                browser = discovery.CastBrowser(listener, zeroconf.Zeroconf())
                browser.start_discovery()
                # Most receivers answer within two seconds: show each as it is found.
                end = time.monotonic() + self.SEARCH_SECONDS
                while not self._closed and time.monotonic() < end:
                    if changed.wait(0.2):
                        changed.clear()
                        found = self._described(list(browser.devices.values()))
                        self._post(lambda found=found: self._found(found))
                infos = list(browser.devices.values())
            else:
                infos, browser = discovery.discover_chromecasts(timeout=self.SEARCH_SECONDS)
            devices = self._described(infos)
            self._post(lambda: self._discovered(devices))
        except Exception:
            self._post(lambda: self._discovery_error('Could not search for Chromecast devices.'))
        finally:
            if browser is not None:
                browser.stop_discovery()

    def _keep(self, devices, kept):
        merged = {device.uuid: device for device in kept}
        merged.update({device.uuid: device for device in devices})
        return sorted(merged.values(), key=lambda device: device.name.casefold())

    def _found(self, devices):
        """Some of a search's devices, while it goes on."""
        merged = self._keep(devices, self._devices)
        if merged != self._devices:
            self._devices = merged
            self.devices_changed.emit(self.devices)

    def _discovered(self, devices):
        self._discovering = False
        # The receiver in use stays listed though it missed this search.
        self._devices = self._keep(devices, [item for item in (self._device, self._connecting) if item and item.uuid])
        self.devices_changed.emit(self.devices)

    def _discovery_error(self, message):
        self._discovering = False
        self.discovery_failed.emit(message)

    def connect_to(self, uuid):
        device = next((item for item in self._devices if item.uuid == str(uuid)), None)
        if device is None:
            self.operation_failed.emit('That Chromecast is no longer available. Search again.')
            return
        self._begin_connect(device)

    def connect_host(self, host):
        try:
            host = str(ipaddress.ip_address(host.strip()))
        except ValueError:
            self.operation_failed.emit('Enter the Chromecast’s IP address.')
            return
        self._begin_connect(CastDevice('', host, host=host))

    def _begin_connect(self, device):
        self._connection += 1
        connection = self._connection
        old, sent = self._cast, self._sent
        self._cast = self._device = None
        self._connecting, self._sent = device, set()
        self._cancel_load()
        self.connecting.emit(device.name)
        self._submit(self._connect, connection, device, old, sent)

    def _connect(self, connection, device, old, sent=()):
        cast = None
        try:
            if old is not None:
                self._release(old, sent)
            if self._closed or connection != self._connection:
                return
            if not device.uuid:
                info = self._backend.discovery.get_device_info(device.host, timeout=5)
                if info is None or info.cast_type in ('audio', 'group'):
                    raise ValueError('No video receiver found')
                device = CastDevice(str(info.uuid), info.friendly_name, info.model_name, device.host)
            # A stopped socket thread cannot be restarted. Only device
            # descriptions are cached; every connection gets a fresh client.
            host = (device.host, device.port, UUID(device.uuid), device.model, device.name)
            cast = self._backend.get_chromecast_from_host(host, tries=1, timeout=5)
            with self._resource_lock:
                self._pending_resources.add(('cast', cast))
            cast.wait(timeout=10)
            if not cast.socket_client.is_connected:
                raise OSError('Receiver did not connect')
            if self._closed or connection != self._connection:
                self._release(cast)
                return
            cast.media_controller.register_status_listener(_MediaListener(self, connection))
            receiver = _ReceiverListener(self, connection)
            cast.register_status_listener(receiver)
            cast.register_connection_listener(receiver)
            self._post(lambda: self._connected(connection, cast, device),
                       lambda: self._release(cast))
        except Exception:
            if cast is not None:
                self._release(cast)
            self._post(lambda: self._connect_failed(connection, device.name))

    def _connect_failed(self, connection, name):
        if connection == self._connection:
            self._connecting = None
            self.disconnected.emit()
            self.operation_failed.emit(f'Could not connect to {name}. Check the receiver and network.')

    def _connected(self, connection, cast, device):
        with self._resource_lock:
            self._pending_resources.discard(('cast', cast))
        if connection != self._connection:
            self._submit(self._release, cast)
            return
        self._cast, self._device, self._connecting = cast, device, None
        self._volume_settle.stop()
        status = cast.status
        self._audio_status(connection, int(round(status.volume_level * 100)), status.volume_muted)
        self.connected.emit(device.uuid, device.name)

    def play(self, url, title):
        if self._cast is None:
            self.failed.emit('Choose a Chromecast first.')
            return False
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            self.failed.emit('This stream does not have a valid HTTP address.')
            return False
        self._cancel_load()
        request, connection = self._request, self._connection
        self._expected_url = 'pending'
        self._watchdog.start(self.START_TIMEOUT_MS)
        self._submit(self._prepare, connection, request, self._cast, self._device, url, title, worker=self._streams)
        return True

    def play_channel(self, server, channel, profile=AUTO_PROFILE):
        """Resolve the Cast profile and ticket on a worker before sharing it."""
        if self._cast is None:
            self.failed.emit('Choose a Chromecast first.')
            return False
        self._cancel_load()
        self._expected_url = 'pending'
        self._watchdog.start(self.START_TIMEOUT_MS)
        self._submit(self._prepare_channel, self._connection, self._request,
                     self._cast, self._device, dict(server), channel, profile, worker=self._streams)
        return True

    def play_stream(self, resolve, title):
        """Play a provider's stream. ``resolve()`` gives its address and headers, on a worker."""
        if self._cast is None:
            self.failed.emit('Choose a Chromecast first.')
            return False
        self._cancel_load()
        self._profiles = False
        self._expected_url = 'pending'
        self._watchdog.start(self.START_TIMEOUT_MS)
        self._submit(self._prepare_stream, self._connection, self._request, self._cast, self._device, resolve, title,
                     worker=self._streams)
        return True

    def _prepare_stream(self, connection, request, cast, device, resolve, title):
        try:
            if not self._current(connection, request):
                return
            stream = resolve()
        except Exception:
            self._post(lambda: self._load_failed(connection, request, 'Could not open this channel.'))
            return
        self._prepare(connection, request, cast, device, stream.url, title, headers=stream.headers)

    def _advice(self, problem, advice):
        """Only a server has stream profiles to choose from."""
        return f'{problem} {advice}' if self._profiles else problem

    def _prepare_channel(self, connection, request, cast, device, server, channel, profile, candidates=None):
        from .tvheadend import create_backend
        from .saved_servers import account_key
        backend = None
        try:
            if not self._current(connection, request):
                return
            backend = create_backend(server)
            name = 'Server default'
            context = None
            hint = None
            if profile == AUTO_PROFILE:
                # The 2: what worked before streams were converted here was a poorer choice.
                key = f'2|{device.uuid}|{account_key(server)}'
                if candidates is None:
                    try:
                        profiles = backend.list_profiles()
                        ranked = ranked_cast_profiles(profiles)
                        original = original_profile(profiles) if can_convert() else None
                        if original is not None:
                            # The broadcast itself, converted here: the server's profiles shrink the picture.
                            ranked = [original] + [item for item in ranked if item is not original]
                        candidates = [(item.uuid or item.name, item.name, profile_media_type(item)) for item in ranked]
                    except Exception:
                        candidates = []
                    candidates = candidates or [('', 'Server default', None)]
                    preferred = self._working_profiles.get(key)
                    candidates.sort(key=lambda item: item[0] != preferred)
                profile, name, hint = candidates[0]
                context = (server, channel, candidates, key)
            elif profile:
                name = profile
                try:
                    selected = next((item for item in backend.list_profiles()
                                     if profile in (item.uuid, item.name)), None)
                    if selected:
                        hint = profile_media_type(selected)
                        name = selected.name
                except Exception:
                    pass
            self._post(lambda: self._profile_chosen(connection, request, name, context))
            url = backend.stream_url(channel, profile=profile or None)
            if not self._current(connection, request):
                return
            self._prepare(connection, request, cast, device, url, channel.name, hint)
        except Exception:
            self._post(lambda: self._load_failed(connection, request,
                       'Could not open this channel using the selected Cast profile.'))
        finally:
            if backend is not None:
                backend.close()

    def _profile_chosen(self, connection, request, name, context=None):
        if self._current(connection, request):
            self._auto_context = context
            self.profile_selected.emit(name)

    def _current(self, connection, request):
        return not self._closed and connection == self._connection and request == self._request

    def _prepare(self, connection, request, cast, device, url, title, content_hint=None, headers=None):
        relay = None
        try:
            if not self._current(connection, request):
                return
            relay = self._relay_factory(url, device.host, **({} if headers is None else {'headers': headers}))
            with self._resource_lock:
                self._pending_resources.add(('relay', relay))
            kind = relay.inspect()
            kind = getattr(relay, 'detected_content_type', '') or content_hint or kind
            if kind == 'video/mp2t' and can_convert():
                relay.convert, kind = True, CONVERTED_TYPE
            if not self._current(connection, request):
                relay.close()
                with self._resource_lock:
                    self._pending_resources.discard(('relay', relay))
                return
            self._post(lambda: self._prepared(connection, request, cast, relay, kind, title), relay.close)
        except Exception:
            if relay is not None:
                relay.close()
                with self._resource_lock:
                    self._pending_resources.discard(('relay', relay))
            self._post(lambda: self._load_failed(connection, request,
                       'Could not share this stream with the Chromecast. Check the network connection.'))

    def _prepared(self, connection, request, cast, relay, kind, title):
        with self._resource_lock:
            self._pending_resources.discard(('relay', relay))
        if not self._current(connection, request):
            relay.close()
            return
        self._relay = relay
        self._expected_url = relay.url
        self._submit(self._send_load, connection, request, cast, relay.url, kind, title)

    def _default_media_receiver_class(self):
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.controllers.media.DefaultMediaReceiverController
        except AttributeError:
            return None

    def _default_media_receiver_id(self):
        backend = self._backend
        try:
            return backend.config.APP_MEDIA_RECEIVER
        except AttributeError:
            return APP_MEDIA_RECEIVER

    def _default_media_player(self, cast, connection):
        # MediaController uses app_must_match=False, so LOAD goes into YouTube
        # (and similar) when they already expose the media namespace. Prefer the
        # Default Media Receiver controller, which launches CC1AD845 first.
        player = getattr(cast, '_tvhplayer_dmr', None)
        if player is not None:
            return player
        dmr_cls = self._default_media_receiver_class()
        if dmr_cls is not None and hasattr(cast, 'register_handler'):
            manager = self

            class ScopedReceiver(dmr_cls):
                def send_message_nocheck(self, data, **options):
                    # PyChromecast may defer this send until LAUNCH completes.
                    # Check the unique relay URL here, not just before play_media:
                    # Stop, a new channel, or disconnect can arrive in between.
                    if data.get('type') == 'LOAD' and (
                        manager._closed or connection != manager._connection
                        or cast is not manager._cast
                        or data.get('media', {}).get('contentId') != manager._expected_url
                    ):
                        callback = options.get('callback_function')
                        if callback is not None:
                            callback(False, None)
                        return
                    return super().send_message_nocheck(data, **options)

            player = ScopedReceiver()
            cast.register_handler(player)
            cast._tvhplayer_dmr = player
            return player
        start_app = getattr(cast, 'start_app', None)
        app_id = self._default_media_receiver_id()
        if start_app is not None and app_id:
            start_app(app_id)
        return cast.media_controller

    def _send_load(self, connection, request, cast, url, kind, title):
        if not self._current(connection, request):
            return

        def loaded(sent, response):
            if not sent or (response or {}).get('type') in ('LOAD_FAILED', 'INVALID_REQUEST'):
                self._post(lambda: self._load_failed(connection, request,
                           self._advice('The Chromecast could not load this stream.',
                                        'Try a compatible stream profile.')))

        try:
            player = self._default_media_player(cast, connection)
            # The compatibility path can synchronously launch the receiver.
            if not self._current(connection, request):
                return
            self._sent.add(url)
            player.play_media(
                url, kind, title=title, stream_type='LIVE', callback_function=loaded)
        except Exception:
            self._post(lambda: self._load_failed(connection, request, 'Could not send the stream to Chromecast.'))

    def _media_status(self, connection, status):
        if connection != self._connection or not self.is_connected or not self._expected_url:
            return
        # Each load gets a unique URL: an earlier channel cannot change the
        # state of a newer request on the same receiver.
        if status.content_id != self._expected_url:
            return
        session = getattr(status, 'media_session_id', None)
        if self._session_id is not None and session is not None and session != self._session_id:
            return
        state = (status.player_state or '').upper()
        if not self._playing and not self._reach.isActive() and not getattr(self._relay, 'requested', True):
            self._reach.start(self.REACH_TIMEOUT_MS)
        if state in ('PLAYING', 'PAUSED'):
            first = not self._playing
            self._playing = True
            self._session_id = session
            self._watchdog.stop()
            if first:
                if self._auto_context is not None:
                    _, _, candidates, key = self._auto_context
                    profile = candidates[0][0]
                    self._working_profiles[key] = profile
                    self.automatic_profile_worked.emit(key, profile)
                self.playing.emit()
        elif state == 'IDLE':
            if (status.idle_reason or '').upper() == 'ERROR':
                self._load_failed(connection, self._request,
                                  self._advice('The Chromecast could not decode this stream.',
                                               'Try another stream profile.'))
            elif self._playing:
                self._cancel_load()
                self.stopped.emit()

    def _check_reached(self):
        if self._relay is None or getattr(self._relay, 'requested', True):
            return
        # Another profile would not be fetched either.
        self._auto_context = None
        self._load_failed(self._connection, self._request,
                          'The TV could not reach this computer. A firewall may be blocking it: '
                          'see Watching on a TV in Help.')

    def _load_timeout(self):
        self._load_failed(self._connection, self._request,
                          self._advice('Chromecast playback did not start.',
                                       'Check connectivity and the stream profile.'))

    def _load_failed(self, connection, request, message):
        if self._current(connection, request) and self._expected_url:
            cast = self._cast
            context = self._auto_context
            self._cancel_load()
            again = context is not None and len(context[2]) > 1
            if cast is not None:
                self._submit(self._command, connection, self._stop_ours, cast, self._sent, not again)
            if cast is not None and context is not None and len(context[2]) > 1:
                server, channel, candidates, _key = context
                self._expected_url = 'pending'
                self._watchdog.start(self.START_TIMEOUT_MS)
                self._submit(self._prepare_channel, connection, self._request, cast,
                             self._device, server, channel, AUTO_PROFILE, candidates[1:], worker=self._streams)
                return
            self.failed.emit(message)

    def _cancel_load(self):
        self._request += 1
        self._profiles = True
        self._watchdog.stop()
        self._reach.stop()
        self._playing = False
        self._expected_url = ''
        self._session_id = None
        self._auto_context = None
        relay, self._relay = self._relay, None
        if relay is not None:
            relay.close()

    def stop(self):
        self._cancel_load()
        if self._cast is not None:
            self._submit(self._command, self._connection, self._stop_ours, self._cast, self._sent)

    def _audio_status(self, connection, volume, muted):
        if connection != self._connection or self._cast is None:
            return
        volume = max(0, min(100, volume))
        self._muted = bool(muted)
        if self._volume_settle.isActive():
            # An earlier step of the change under way: it would pull the slider back.
            self._late_audio = volume
        else:
            self._volume = volume
        self.audio_changed.emit(self._volume, self._muted)

    def _volume_settled(self):
        late, self._late_audio = self._late_audio, None
        if late is not None and self._cast is not None and late != self._volume:
            self._volume = late
            self.audio_changed.emit(self._volume, self._muted)

    def request_profiles(self, server, key):
        self._submit(self._read_profiles, server, key, worker=self._streams)

    def _read_profiles(self, server, key):
        from .tvheadend import create_backend
        backend = None
        try:
            backend = create_backend(server)
            profiles = backend.list_profiles()
            self._post(lambda: self.profiles_ready.emit(key, profiles, ''))
        except Exception:
            self._post(lambda: self.profiles_ready.emit(key, [], 'Could not read the server’s stream profiles.'))
        finally:
            if backend is not None:
                backend.close()

    def _command(self, connection, function, *args):
        if connection != self._connection or self._closed:
            return
        try:
            function(*args)
        except Exception:
            self._post(lambda: self._control_failed(connection))

    def _control_failed(self, connection):
        if connection == self._connection and self.is_connected:
            self.operation_failed.emit('The Chromecast did not respond to the control command.')

    def set_volume(self, value):
        if self._cast is None:
            return
        self._volume = max(0, min(100, int(value)))
        self._volume_settle.start()
        with self._volume_lock:
            waiting = self._wanted_volume is not None
            self._wanted_volume = self._volume
        if not waiting:
            # Dragging the slider asks for dozens of values; only the latest is sent when the receiver is free.
            self._submit(self._command, self._connection, self._send_volume, self._cast)

    def _send_volume(self, cast):
        with self._volume_lock:
            volume, self._wanted_volume = self._wanted_volume, None
        if volume is not None:
            cast.set_volume(volume / 100.0)

    def set_muted(self, muted):
        if self._cast is not None:
            self._submit(self._command, self._connection, self._cast.set_volume_muted, bool(muted))

    def _connection_lost(self, connection):
        if connection == self._connection and self.is_connected:
            self.disconnect()
            self.operation_failed.emit('The Chromecast connection was lost.')

    def disconnect(self):
        self._connection += 1
        self._cancel_load()
        cast, self._cast = self._cast, None
        sent, self._sent = self._sent, set()
        self._device = self._connecting = None
        self._volume_settle.stop()
        with self._volume_lock:
            self._wanted_volume = None
        if cast is not None:
            self._submit(self._release, cast, sent)
        self.disconnected.emit()

    @staticmethod
    def _stop_ours(cast, sent, leave=True):
        """Stop the receiver only while it plays something this app sent, never someone's video.

        ``leave`` closes the player too, which otherwise stays on the TV as a black screen.
        """
        if not sent:
            return
        playing = getattr(getattr(cast.media_controller, 'status', None), 'content_id', None)
        if playing is not None and playing not in sent:
            return
        if leave and getattr(cast, 'app_id', None) == APP_MEDIA_RECEIVER:
            cast.quit_app(timeout=STOP_SECONDS)
            return
        try:
            cast.media_controller.stop(timeout=STOP_SECONDS)
        except TypeError:
            # PyChromecast 13 has no timeout.
            cast.media_controller.stop()

    def _release(self, cast, sent=()):
        with self._resource_lock:
            self._pending_resources.discard(('cast', cast))
        try:
            self._stop_ours(cast, sent)
        except Exception:
            pass
        try:
            cast.disconnect(timeout=2)
        except Exception:
            pass

    def close(self):
        if self._closed:
            return
        self.disconnect()
        self._closed = True
        with self._resource_lock:
            resources = list(self._pending_resources)
            self._pending_resources.clear()
        for kind, resource in resources:
            if kind == 'relay':
                resource.close()
            else:
                self._control.submit(self._release, resource)
        self._control.shutdown(wait=self.CLOSE_SECONDS)
        for worker in (self._streams, self._search):
            if worker is not self._control:
                worker.shutdown(wait=0)


__all__ = ['CastDevice', 'CastManager', 'cast_media_type', 'cast_url_error']
