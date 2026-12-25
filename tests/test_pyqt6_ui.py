import ast
import re
import os
import json
import sys
import time
import types
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
UI_PATH = ROOT / 'tvhplayer' / 'tvhplayer.py'


def test_ui_module_parses():
    ast.parse(UI_PATH.read_text(encoding='utf-8'))


@pytest.mark.parametrize('dismiss', [False, True])
def test_onboarding_cancel_is_not_completion_and_explicit_dismissal_is_saved(monkeypatch, tmp_path, dismiss):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('Built-in Server')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        monkeypatch.setattr(window, 'ensure_server_ready', lambda server, ready, failed: ready(server))
        monkeypatch.setattr(ui.AddSourceDialog, 'call', lambda *args: None)
        monkeypatch.setattr(window, 'import_targets', lambda: [server])
        window.show_add_source(automatic=True)
        wizard = window._add_source
        assert window.config['setup_started']
        assert not window.config['setup_completed']
        wizard.dismiss_automatic.setChecked(dismiss)
        wizard.reject()
        app.processEvents()
        saved = ui.ConfigStore().data
        assert saved['setup_dismissed'] is dismiss
        assert not saved['setup_completed']
        assert window._add_source is None
    finally:
        window.close()
        app.processEvents()


def _load_channels(window, fetch, result):
    """Hand ``window`` the channels a load brought, and wait until they are shown.

    They are prepared off the UI thread; the load ends when the list is in.
    """
    from PyQt6.QtWidgets import QApplication

    window._on_channels_loaded(fetch, result)
    _wait_until(QApplication.instance(), lambda: window._channel_fetch is not fetch, 'the channel list')


def _onboarding_channels(ui, window, server, channels):
    fetch = types.SimpleNamespace(server=server, key=ui.server_key(server), backend=None,
                                  session=ui.ServerSession(),
                                  keep_place=False, _now_next=False, deleteLater=lambda: None)
    window._channel_fetch = fetch
    _load_channels(window, fetch, {'channels': channels, 'tags': [], 'services': [], 'now_next': {}})


def test_guides_an_update_finds_are_kept_until_the_user_removes_them(monkeypatch, tmp_path):
    from tvhplayer.core.guide_feeds import GuideSource
    from tvhplayer.core.guide_update import GuideReport

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        assert window.guide_search(server) == ui.GuideSearch()
        found = GuideSource('https://a/uk.xml.gz', 'builtin', name='UK')
        window.guide_search_done(server, GuideReport(found=[found], searched=['uk']))
        assert [source.label() for source in window.guide_sources(server)] == ['UK']
        assert window.guide_search(server) == ui.GuideSearch(('uk',))
        # Asked by the user, it looks everywhere again.
        assert window.guide_search(server, asked=True) == ui.GuideSearch()
        window.remove_guide_source(window.guide_sources(server)[0], by_user=True)
        assert window.guide_search(server, asked=True) == ui.GuideSearch((), ('https://a/uk.xml.gz',))
        saved = ui.ConfigStore().data
        assert saved['guides_removed'] == {'builtin': ['https://a/uk.xml.gz']}
        window.config['guide_searches']['builtin']['uk'] -= ui.GUIDE_SEARCH_SECONDS + 1
        assert window.guide_search(server).skip_countries == ()
        # Turned off while an update ran.
        window.set_finds_guides(False)
        window.guide_search_done(server, GuideReport(found=[found], searched=['uk']))
        assert window.guide_search(server) is None and window.guide_sources(server) == []
    finally:
        window.close()
        app.processEvents()


def test_an_import_loads_guides_even_when_there_are_none_yet(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        updates = []
        monkeypatch.setattr(window, 'update_guide', lambda server, **kw: updates.append(kw))
        result = types.SimpleNamespace(added=3, updated=0, removed=0)
        source = types.SimpleNamespace(location='http://a/x.m3u', name='x')
        window.after_playlist_sync(server, source, '', result)
        assert len(updates) == 1
        window.set_finds_guides(False)
        window.after_playlist_sync(server, source, '', result)
        assert len(updates) == 1
    finally:
        window.close()
        app.processEvents()


def test_a_loaded_guide_shows_in_the_channel_list_without_a_reload(monkeypatch, tmp_path):
    from tvhplayer.core.guide_update import GuideReport

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        monkeypatch.setattr(ui, 'GUIDE_SHOWN_MS', (0, 30))
        monkeypatch.setattr(window, 'current_server', lambda: server)
        monkeypatch.setattr(window, '_wants_now_next', lambda: True)
        window._channels = [object()]
        reads, shown = [], []
        monkeypatch.setattr(window, '_start_now_next_fetch', lambda: reads.append(True))
        window._guide = types.SimpleNamespace(programmes_changed=lambda: shown.append(True), shutdown=lambda: None)

        def ended(report, ok=True, of=server):
            job = types.SimpleNamespace(ok=ok, report=report, message='', server=of)
            window._guide_done(job, True)

        ended(GuideReport(channels=3, covered=2))
        # The server may still be taking the guide in, so it is asked again.
        assert _wait_until(app, lambda: len(reads) == 2 and shown, 'the programmes') is None
        for report, ok, of in ((GuideReport(unchanged=True), True, server), (None, False, server),
                               (GuideReport(), True, {'name': 'x', 'url': 'http://other:9981'})):
            ended(report, ok, of)
        import time
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            app.processEvents()
        assert len(reads) == 2
    finally:
        window._guide = None
        window._channels = []
        window.close()
        app.processEvents()


def test_choosing_a_guide_from_the_channel_list_loads_it(monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QDialog

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        monkeypatch.setattr(window, 'current_server', lambda: server)
        updates, opened = [], []
        monkeypatch.setattr(window, 'update_guide', updates.append)

        class Chooser:
            changed = True

            def __init__(self, *args):
                opened.append(args[1:4])

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(ui, 'ChooseGuideDialog', Chooser)
        channel = types.SimpleNamespace(uuid='c1', name='ITV HD')
        window.choose_guide(channel)
        assert opened == [(server, 'c1', 'ITV HD')] and updates == [server]
        Chooser.changed = False
        window.choose_guide(channel)
        assert updates == [server]
    finally:
        window.close()
        app.processEvents()


def test_legacy_offered_flag_does_not_suppress_incomplete_onboarding(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'Built-in Server', 'builtin': True, 'url': 'http://127.0.0.1:24111'}
        window.servers = [server]
        window.server_combo.addItem('Built-in Server')
        window.server_combo.setCurrentIndex(0)
        window.config['setup_offered'] = True
        offers = []
        monkeypatch.setattr(window, 'show_add_source', lambda automatic: offers.append(automatic))
        _onboarding_channels(ui, window, server, [])
        app.processEvents()
        assert offers == [True]
        _onboarding_channels(ui, window, server, [])
        app.processEvents()
        assert offers == [True]  # Never repeatedly prompt within the same session.
        window._setup_offer_this_session = False  # A new application session.
        _onboarding_channels(ui, window, server, [])
        app.processEvents()
        assert offers == [True, True]
        _onboarding_channels(ui, window, server, [ui.Channel(uuid='one', name='One', number=1)])
        assert window.config['setup_completed']
    finally:
        window.close()
        app.processEvents()


def test_ui_module_uses_pyqt6(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.modules.pop('tvhplayer.tvhplayer', None)

    import tvhplayer.tvhplayer as ui

    assert ui.QAction.__module__ == 'PyQt6.QtGui'
    assert ui.QShortcut.__module__ == 'PyQt6.QtGui'
    assert not hasattr(ui.QApplication, 'exec_')
    assert ui.ConfigStore is not None
    assert ui.LocalRecorder is not None

    from PyQt6.QtWidgets import QApplication, QDialogButtonBox

    app = QApplication.instance() or QApplication([])
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    assert box.buttons()

    duration = ui.RecordingDurationDialog()
    duration.set_duration(1, 30)
    assert duration.get_duration() == 5400

    server_dialog = ui.TvSourcesDialog()
    server_dialog.load_servers([{
        'name': 'local',
        'url': 'http://127.0.0.1:9981',
        'protocol': 'htsp',
        'htsp_port': 9982,
    }])
    server_dialog.edit_server()
    assert server_dialog.protocol_combo.currentData() == 'htsp'
    assert server_dialog.htsp_port_input.value() == 9982

    app.processEvents()


class _FakeEvents:
    def __init__(self):
        self.handlers = {}


class _FakePlayer:
    """Stand-in for MpvPlayer: the window's Player interface plus event hooks for tests."""

    def __init__(self):
        self.key_input = False
        self.mouse_input = False
        self._muted = False
        self._volume = -1
        self._playing = False
        self.attached = None
        self._on_playing = None
        self._on_stopped = None
        self._on_error = None
        self._schedule = lambda fn: fn()
        self._events = _FakeEvents()
        self.audio = []
        self.audio_id = -1
        self.spu = []
        self.spu_id = -1
        self.delay = 0.0
        self.languages = None
        self._deinterlace = 'auto'

    def set_handlers(self, on_playing=None, on_stopped=None, schedule=None, on_error=None):
        self._on_playing = on_playing
        self._on_stopped = on_stopped
        self._on_error = on_error
        if schedule is not None:
            self._schedule = schedule
        self._events.handlers['playing'] = lambda _e: self._schedule(
            lambda: self._on_playing and self._on_playing()
        )
        self._events.handlers['stopped'] = lambda _e: self._schedule(
            lambda: self._on_stopped and self._on_stopped()
        )
        self._events.handlers['ended'] = self._events.handlers['stopped']
        self._events.handlers['error'] = lambda _e: self._schedule(
            lambda: self._on_error and self._on_error()
        )

    def attach(self, surface):
        self.attached = surface

    def play(self, url):
        self._playing = True

    def stop(self):
        self._playing = False

    def is_playing(self):
        return self._playing

    def set_volume(self, value):
        self._volume = int(value)

    def is_muted(self):
        return bool(self._muted)

    def set_muted(self, muted):
        self._muted = bool(muted)

    def audio_tracks(self):
        return [(int(i), n.decode() if isinstance(n, bytes) else str(n))
                for i, n in self.audio if int(i) != -1]

    def audio_track(self):
        return int(self.audio_id)

    def set_audio_track(self, track_id):
        self.audio_id = int(track_id)

    def subtitle_tracks(self):
        return [(int(i), n.decode() if isinstance(n, bytes) else str(n))
                for i, n in self.spu if int(i) != -1]

    def subtitle_track(self):
        return int(self.spu_id)

    def set_subtitle_track(self, track_id):
        self.spu_id = int(track_id)

    def set_languages(self, audio, subtitles):
        self.languages = (audio, subtitles)

    def subtitle_delay(self):
        return self.delay

    def set_subtitle_delay(self, seconds):
        self.delay = seconds

    def set_subtitle_look(self, scale, position):
        self.subtitle_look = (scale, position)

    def deinterlace(self):
        return self._deinterlace

    def set_deinterlace(self, mode):
        self._deinterlace = mode
        return True

    def set_hardware_decoding(self, mode):
        self.hardware_decoding = mode

    def set_fast_start(self, on):
        self.fast_start = on

    timeshift_state = None

    def timeshift(self):
        return self.timeshift_state

    def set_paused(self, paused):
        self.timeshift_state = self.timeshift_state._replace(paused=paused)

    def skip(self, seconds):
        self.skips = getattr(self, 'skips', []) + [seconds]
        return seconds < 0

    def go_live(self):
        self.timeshift_state = self.timeshift_state._replace(paused=False, behind=0.0)

    def set_timeshift_store(self, folder, size_bytes=0):
        self.store = (folder, size_bytes)

    def show_message(self, text, duration_ms=3000):
        return None

    def log_stats(self):
        return None

    def begin_shutdown(self):
        self._playing = False
        self._on_playing = self._on_stopped = self._on_error = None

    def close(self):
        self._playing = False

    # Compat names some tests still call on the stand-in.
    def audio_get_mute(self):
        return self._muted

    def audio_get_volume(self):
        return self._volume


def _make_player(monkeypatch, tmp_path, prepare=None, start_hidden=False, cards=False):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    fake_player = _FakePlayer()
    sys.modules.pop('tvhplayer.tvhplayer', None)
    import tvhplayer.tvhplayer as ui

    from tvhplayer.core.config import ConfigStore

    # These stand-in player tests must not start a real backend just because
    # the developer checkout contains an offline Windows bundle.
    monkeypatch.setattr(ui, 'find_bundled_binary', lambda: None)
    monkeypatch.setattr(ui, 'windows_backend_enabled', lambda: False)
    monkeypatch.setattr('tvhplayer.core.builtin_runtime.windows_backend_enabled', lambda: False)
    store = ConfigStore(tmp_path / 'tvhplayer.conf')
    # General UI tests exercise normal close/cleanup; background tests opt in below.
    store.data['keep_builtin_running'] = False
    # Most tests here read the columns; test_channel_cards.py has the cards.
    if not cards:
        store.data['channel_list']['table'] = True
    monkeypatch.setattr(ui, 'ConfigStore', lambda *a, **k: store)
    # Not the picon pack on this computer: each window read its tens of thousands of logos.
    monkeypatch.setattr(ui, 'default_picon_dir', lambda: tmp_path / 'picons')
    monkeypatch.setattr(ui.TVHeadendClient, '_new_player', lambda self: fake_player)
    if prepare is None:
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, keep_place=False: None)
    else:
        prepare(ui)

    from PyQt6.QtWidgets import QApplication

    from PyQt6.QtCore import Qt

    app = QApplication.instance() or QApplication([])
    app.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings, True)
    window = ui.TVHeadendClient(start_hidden=start_hidden)
    # Not GitHub: once a newer release is out, its Update Available box waits for a click.
    # On the window, not the class: its check comes 10 s after it opens, often during a
    # later test, when a stub on the class would be undone.
    window._start_update_check = lambda quiet: None
    return app, ui, window, fake_player


def test_a_window_does_not_check_for_updates_after_its_test_ends(tmp_path):
    # Each window checks for updates 10 s after it opens, and that timer keeps
    # it alive. When it fires during a later test, this test's stubs are gone.
    with pytest.MonkeyPatch.context() as mp:
        app, ui, window, _player = _make_player(mp, tmp_path)
    started = []

    class Check:
        def __init__(self, *args, **kwargs):
            started.append(args)
            self.done = types.SimpleNamespace(connect=lambda slot: None)

        def start(self):
            pass

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ui, 'UpdateCheck', Check)
        try:
            window._check_for_updates_when_due()
        finally:
            window.close()
            app.processEvents()
    assert started == []


def _use_remote_server(window):
    """Record on a remote server: the menu of two kinds of recording.

    A new config has the built-in server, which has one Record window.
    """
    window.current_server = lambda: {'name': 'Remote', 'url': 'http://192.0.2.1:9981'}
    window._sync_record_controls()


def test_window_starts_on_the_last_server_only(monkeypatch, tmp_path):
    # The built-in server comes first; the remote one was used last and
    # autostart is off. Starting loads the remote server and nothing else.
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({
        'servers': [
            {'name': 'Built-in', 'builtin': True, 'protocol': 'htsp', 'url': ''},
            {'name': 'Remote', 'url': 'http://192.0.2.1:9981'},
        ],
        'last_server': 1,
        'builtin_autostart': False,
    }), encoding='utf-8')
    events = []

    def prepare(ui):
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: True)
        monkeypatch.setattr(ui, 'find_bundled_binary', lambda: '/bin/true')
        monkeypatch.setattr(ui.BuiltinSupervisor, 'start', lambda self, *a, **k: events.append('builtin'))
        monkeypatch.setattr(ui.ChannelFetch, 'start', lambda self: events.append(self.server['name']))

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        assert window.server_combo.currentIndex() == 1
        assert events == ['Remote']
    finally:
        window.close()
        app.processEvents()


def test_window_starts_at_the_saved_volume(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text('{"volume": 30}', encoding='utf-8')
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        assert window.volume_slider.value() == 30
        assert fake_player.audio_get_volume() == 30
    finally:
        window.close()
        app.processEvents()


def test_same_window_fullscreen_hides_chrome(monkeypatch, tmp_path):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        assert fake_player.mouse_input is False
        assert fake_player.key_input is False
        assert window.video_frame.parent() is window.player_container
        assert 'background-image' not in window.video_frame.styleSheet()
        assert window.idle_splash.isVisible()
        assert window.left_pane.isVisible()
        # Hidden until a task is added.
        assert not window.tasks_pane.isVisible()
        window.tasks_action.trigger()
        app.processEvents()
        assert window.tasks_pane.isVisible()
        assert window.controls_bar.isVisible()
        assert not window.is_fullscreen
        windowed_frame = window.right_pane.frameStyle()
        windowed_handle = window.splitter.handleWidth()

        window.toggle_fullscreen()
        app.processEvents()

        assert window.is_fullscreen
        assert window.video_frame.parent() is window.player_container
        assert window.idle_splash.isVisible()
        assert not window.left_pane.isVisible()
        assert not window.tasks_pane.isVisible()
        # The controls float over the picture as an in-window overlay.
        assert window.floating_bar.bar is window.controls_bar
        assert not window.floating_bar.isWindow()
        window.floating_bar.poke()
        app.processEvents()
        assert window.controls_bar.isVisible()
        assert window.floating_bar.isVisible()
        assert window.floating_bar.geometry().bottom() <= window.geometry().bottom()
        assert not window.menuBar().isVisible()
        assert window.right_pane.frameStyle() == int(ui.QFrame.Shape.NoFrame)
        assert window.right_layout.contentsMargins().left() == 0
        assert window.main_layout.contentsMargins().left() == 0
        assert window.splitter.handleWidth() == 0
        assert window.fullscreen_action.isChecked()
        assert window.fullscreen_action.text() == 'Exit Fullscreen'

        escape = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
        )
        window.keyPressEvent(escape)
        app.processEvents()

        assert not window.is_fullscreen
        assert window.left_pane.isVisible()
        assert window.tasks_pane.isVisible()
        assert window.controls_bar.isVisible()
        assert window.controls_bar.parent() is window.right_pane
        assert not window.floating_bar.isVisible()
        assert window.menuBar().isVisible()
        assert window.right_pane.frameStyle() == windowed_frame
        assert window.splitter.handleWidth() == windowed_handle
        assert not window.fullscreen_action.isChecked()
        assert window.fullscreen_action.text() == 'Fullscreen'
    finally:
        window.close()
        app.processEvents()


def test_leaving_fullscreen_restores_a_maximized_window(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.showMaximized()
        app.processEvents()

        window.toggle_fullscreen()
        app.processEvents()
        window.toggle_fullscreen()
        app.processEvents()

        # Left fullscreen, so the desktop gives back the title bar and resizing.
        assert not window.windowState() & Qt.WindowState.WindowFullScreen
        assert window.windowState() & Qt.WindowState.WindowMaximized
    finally:
        window.close()
        app.processEvents()


def test_video_context_menu_and_double_click(monkeypatch, tmp_path):
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    try:
        window.show()
        app.processEvents()

        assert (
            window.video_frame.contextMenuPolicy()
            == ui.Qt.ContextMenuPolicy.CustomContextMenu
        )

        menu = window._video_context_menu()
        from tvhplayer.a11y import keys_text  # macOS shows Ctrl+. as ⌘.
        assert [action.text().split('\t')[1:] for action in menu.actions()[:8]] == [
            [], [keys_text('Ctrl+.')], [keys_text('Ctrl+PgUp')], [keys_text('Ctrl+PgDown')], [], ['M'],
            [keys_text(ui.FULLSCREEN_KEY)], [],
        ]
        labels = [action.text().split('\t')[0] for action in menu.actions() if not action.isSeparator()]
        assert labels == [
            'Play',
            'Stop',
            'Previous Channel',
            'Next Channel',
            'Mute',
            'Fullscreen',
            'Record',
            'Record Locally',
            'Show EPG',
            'Show in TV Guide',
            'Jump to Now Playing',
            'Media &Information…',
            'Stream Pro&file',
            '&Audio Track',
            '&Subtitles',
            'Lan&guages for Remote…',
            '&Deinterlace',
        ]
        enabled = {
            action.text().split('\t')[0]: action.isEnabled()
            for action in menu.actions()
            if not action.isSeparator()
        }
        assert enabled['Play'] is False
        assert enabled['Jump to Now Playing'] is False
        assert enabled['Stop'] is False
        assert enabled['Mute'] is True
        assert enabled['Fullscreen'] is True

        fake_player._playing = True
        window.player.set_muted(True)
        window.is_fullscreen = True
        playing_menu = window._video_context_menu()
        playing_labels = [
            action.text().split('\t')[0]
            for action in playing_menu.actions()
            if not action.isSeparator()
        ]
        assert 'Unmute' in playing_labels
        assert 'Exit Fullscreen' in playing_labels
        assert playing_menu.actions()[1].isEnabled() is True  # Stop

        click = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.is_fullscreen = False
        consumed = window.eventFilter(window.video_frame, click)
        app.processEvents()
        assert consumed is True
        assert window.is_fullscreen
        assert window.video_frame.parent() is window.player_container
        assert 'background-image' not in window.video_frame.styleSheet()

        window._protect_video_surface(True)
        app.processEvents()
        assert not window.idle_splash.isVisible()
        assert window.video_frame.updatesEnabled()
        window.toggle_fullscreen()
        app.processEvents()
        assert not window.idle_splash.isVisible()
        assert window.video_frame.updatesEnabled()
    finally:
        window.close()
        app.processEvents()


def test_playback_surface_ignores_transient_stop_and_qt_paints(monkeypatch, tmp_path):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtGui import QPaintEvent
    from PyQt6.QtCore import QRect

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        window._protect_video_surface(True)
        assert window._playback_active
        assert not window.idle_splash.isVisible()
        assert window.video_frame.updatesEnabled()

        paint = QPaintEvent(QRect(0, 0, 10, 10))
        # OpenGL video widget paints itself; the filter does not swallow paints.
        assert window.eventFilter(window.video_frame, paint) is False

        fake_player._events.handlers['stopped'](None)
        app.processEvents()
        assert not window.idle_splash.isVisible()
        assert window._playback_active

        window.show_video_context_menu(QPoint(8, 8))
        app.processEvents()
        menu = window._video_menu
        assert menu is not None
        assert menu.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert bool(menu.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        assert not window.idle_splash.isVisible()
        menu.hide()

        window.stop_playback()
        app.processEvents()
        assert not window._playback_active
        assert window.idle_splash.isVisible()
        assert window.video_frame.updatesEnabled()
    finally:
        window.close()
        app.processEvents()


def test_spinner_shows_until_playback_starts(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        assert window.idle_splash.isVisible()
        assert not window.playback_spinner.isVisible()

        class Backend:
            def stream_url(self, channel, profile=None):
                return 'http://tv.example/stream'

        window.get_backend = lambda: Backend()
        window.servers = []
        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        app.processEvents()

        assert window._awaiting_playback
        assert window.playback_spinner.isVisible()
        assert window.playback_spinner._timer.isActive()
        assert window.idle_splash.isVisible()
        assert window.status_label.text() == 'Starting: News'
        image = window.playback_spinner.grab().toImage()
        assert image.width() > 0
        assert any(
            image.pixelColor(x, image.height() // 2).red() > 200
            for x in range(image.width())
        )

        # The stream address comes from the server in the background; on a busy
        # computer it can arrive after an early "playing" and start the channel again.
        _wait_until(app, lambda: window._stream is not None, 'the stream address')
        fake_player._events.handlers['playing'](None)
        app.processEvents()

        assert not window._awaiting_playback
        assert not window.playback_spinner.isVisible()
        assert not window.playback_spinner._timer.isActive()
        assert not window.idle_splash.isVisible()
        assert window.status_label.text() == 'Playing: News'

        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        app.processEvents()
        assert window.playback_spinner.isVisible()
        fake_player._events.handlers['error'](None)
        app.processEvents()

        # The spinner stays up without its ring to say what went wrong.
        assert window.playback_spinner.isVisible()
        assert not window.playback_spinner._timer.isActive()
        assert window.playback_spinner.accessibleName() == 'Playback failed'
        assert window.status_label.text() == 'Playback failed'

        window.stop_playback()
        app.processEvents()
        assert not window.playback_spinner.isVisible()
        assert window.idle_splash.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_the_servers_reason_shows_over_the_player(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        class Backend:
            def stream_url(self, channel, profile=None):
                return 'http://tv.example/stream/channel/news?profile=pass'

        window.get_backend = lambda: Backend()
        window.servers = []
        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        # The server is asked for the stream address in the background.
        _wait_until(app, lambda: window._stream is not None, 'the stream address')
        fake_player._events.handlers['playing'](None)
        app.processEvents()
        log = object()
        window._stream_log = log

        window._on_stream_log(log, ['t webui: Stop streaming /stream/channel/news?profile=pass, Subscription overridden'])
        app.processEvents()

        assert not window._playback_active
        assert window.status_label.text() == 'News stopped: Subscription overridden'
        assert window.playback_spinner.isVisible()
        assert window.playback_spinner.accessibleName() == 'News stopped: Subscription overridden'

        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        app.processEvents()
        # Starting again shows the spinner at once, before the server answers.
        assert window.playback_spinner._timer.isActive()
        assert not window.playback_spinner.showing_problem()
    finally:
        window._stream_log = None
        window.close()
        app.processEvents()


_DNS_LINE = ('t [  ERROR] spawn: [tcp @ 0x57] Failed to resolve hostname cdn.example: '
             'Temporary failure in name resolution')
_DNS_WORDS = "The TV server reported a DNS error: it could not find the address of 'cdn.example'."


@pytest.mark.parametrize('end, message', [
    ('reason', f'News could not start: No input detected. {_DNS_WORDS}'),
    ('player', f'News could not start. {_DNS_WORDS}'),
    ('given up', f'News is not working right now. {_DNS_WORDS}'),
    ('late', 'News stopped: No input detected'),
])
def test_a_channel_that_fails_after_a_dns_error_says_so(monkeypatch, tmp_path, end, message):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        channel = ui.Channel(uuid='news', name='News')
        log, watch = object(), types.SimpleNamespace(stop=lambda: None)
        window._stream_log, window._start_watch = log, watch
        window._playback_channel, window._awaiting_playback = channel, True
        window._start_signal = ('', '')
        window._stream = {'path': '/stream/channel/news', 'name': 'News', 'started': end == 'late',
                          'scrambled': '', 'dns': [], 'failed_at': None}
        window._on_stream_log(object(), [_DNS_LINE])  # Another server's log.
        assert window._stream['dns'] == []
        window._on_stream_log(log, [_DNS_LINE] * 50)
        if end in ('reason', 'late'):
            window._on_stream_log(log, ["t webui: Couldn't start streaming /stream/channel/news, No input detected"])
        elif end == 'player':
            window._on_playback_failed()
        else:
            window._on_start_given_up(watch)
        assert window.status_label.text() == message
    finally:
        window._stream_log = None
        window.close()
        app.processEvents()


def test_a_connection_test_says_it_was_dns(monkeypatch, tmp_path):
    import socket

    _app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        error = ui.TvhConnectionError('x')
        error.__cause__ = socket.gaierror(socket.EAI_NONAME, 'getaddrinfo failed')
        assert ui.connection_problem(error).startswith('DNS error: ')
        assert ui.connection_problem(ui.TvhConnectionError('refused')).startswith('Nothing answers')
    finally:
        window.close()


class _Cell:
    """One channel list cell, read through the model as the view would."""

    def __init__(self, table, row, column):
        self._index = table.model().index(row, column)

    def data(self, role):
        return self._index.data(role)

    def text(self):
        from PyQt6.QtCore import Qt

        value = self.data(Qt.ItemDataRole.DisplayRole)
        return '' if value is None else str(value)

    def toolTip(self):
        from PyQt6.QtCore import Qt

        return self.data(Qt.ItemDataRole.ToolTipRole) or ''

    def background(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QBrush

        value = self.data(Qt.ItemDataRole.BackgroundRole)
        return QBrush(value) if value is not None else QBrush()

    def foreground(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QBrush

        value = self.data(Qt.ItemDataRole.ForegroundRole)
        return QBrush(value) if value is not None else QBrush()

    def icon(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QIcon

        value = self.data(Qt.ItemDataRole.DecorationRole)
        return QIcon(value) if value is not None else QIcon()


def _cell(table, row, column):
    return _Cell(table, row, column)


def _channel_row(table, name):
    for row in range(table.rowCount()):
        if _cell(table, row, 1).text() == name:
            return row
    return -1


def _wait_for_now_next(app, window, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while window._now_next_fetch is not None:
        assert time.monotonic() < deadline, "now/next fetch did not finish"
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _wait_for_channels(app, window, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while window._channel_fetch is not None:
        assert time.monotonic() < deadline, "channel fetch did not finish"
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_channel_list_shows_loading_empty_and_error_states(monkeypatch, tmp_path):
    import threading
    import time

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        news = ui.Channel(uuid='news', name='News', number=1)
        gate = threading.Event()
        answers = []
        finished = []

        class Backend:
            def __init__(self, answer):
                self.answer = answer

            def get_channels(self):
                gate.wait(5)
                finished.append(self.answer)
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer

        # Each fetch takes its answer when it starts, so the order is fixed.
        window._open_channel_backend = lambda server: Backend(answers.pop(0))
        window.servers = [{'name': 'Home', 'url': 'http://127.0.0.1:9981', 'protocol': 'http'}]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('Home')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        monkeypatch.undo()
        state = window.channel_state

        # First load: a spinner page stands in for the list.
        answers.append(OSError('Connection refused'))
        window.fetch_channels()
        assert window.channel_stack.currentWidget() is state
        assert not state.ring.isHidden()
        assert state.retry_btn.isHidden()
        assert "Loading channels from Home" in state.message.text()
        gate.set()
        _wait_for_channels(app, window)

        # Failure: the message and a Retry button, no dialog.
        assert window.channel_stack.currentWidget() is state
        assert state.ring.isHidden()
        assert not state.retry_btn.isHidden()
        assert "Could not connect to Home" in state.message.text()
        assert "Connection refused" in state.message.text()

        answers.append([news])
        state.retry_btn.click()
        _wait_for_channels(app, window)
        assert window.channel_stack.currentWidget() is window.channel_list
        assert _channel_row(window.channel_list, 'News') >= 0

        # Reload of the same server: the list stays and a thin bar runs.
        gate.clear()
        answers.append(OSError('timed out'))
        window.fetch_channels()
        assert window.channel_stack.currentWidget() is window.channel_list
        assert not window.channel_busy.isHidden()
        gate.set()
        _wait_for_channels(app, window)
        assert window.channel_busy.isHidden()
        assert window.channel_stack.currentWidget() is window.channel_list
        assert _channel_row(window.channel_list, 'News') >= 0

        # A fetch replaced by a newer one is ignored when it ends.
        gate.clear()
        finished.clear()
        answers.extend([[ui.Channel(uuid='old', name='Old', number=9)], []])
        window.fetch_channels()
        window.fetch_channels()
        gate.set()
        _wait_for_channels(app, window)
        deadline = time.monotonic() + 5
        while len(finished) < 2 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        for _ in range(20):
            app.processEvents()
            time.sleep(0.01)
        assert _channel_row(window.channel_list, 'Old') == -1
        assert window.channel_stack.currentWidget() is state
        assert "no channels" in state.message.text()
    finally:
        window.close()
        app.processEvents()


def test_channel_fetch_hands_its_connection_to_the_window(monkeypatch, tmp_path):
    import threading

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        gate = threading.Event()
        opened = []

        class Backend:
            def __init__(self):
                self.closed = False
                opened.append(self)

            def get_channels(self):
                gate.wait(5)
                return [ui.Channel(uuid='news', name='News', number=1)]

            def close(self):
                self.closed = True

        window._open_channel_backend = lambda server: Backend()
        window.servers = [{'name': 'Home', 'url': 'http://127.0.0.1:9981', 'protocol': 'http'}]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('Home')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        monkeypatch.undo()
        # Only the channel connections are counted; now and next reads on one of its own.
        window._start_now_next_fetch = lambda: None

        # The finished fetch's connection becomes the window's, still open.
        gate.set()
        window.fetch_channels()
        _wait_for_channels(app, window)
        first = opened[0]
        assert window.get_backend() is first
        assert not first.closed

        # A reload replaces it; a fetch overtaken by a newer one closes its own.
        gate.clear()
        window.fetch_channels()
        window.fetch_channels()
        gate.set()
        _wait_for_channels(app, window)
        deadline = time.monotonic() + 5
        while not opened[1].closed and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert first.closed
        assert opened[1].closed
        assert window.get_backend() is opened[2]
        assert not opened[2].closed
    finally:
        window.close()
        app.processEvents()


def test_channel_list_marks_the_playing_channel(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        news = ui.Channel(uuid='news', name='News', number=1)
        sport = ui.Channel(uuid='sport', name='Sport', number=2)

        class Backend:
            def get_channels(self):
                return [news, sport]

            def stream_url(self, channel, profile=None):
                return f'http://tv.example/stream/{channel.uuid}'

        window.get_backend = lambda: Backend()
        window._open_channel_backend = lambda server: Backend()
        window.servers = [{
            'name': 'local',
            'url': 'http://127.0.0.1:9981',
            'protocol': 'http',
        }]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('local')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)

        monkeypatch.undo()
        window.fetch_channels()
        _wait_for_channels(app, window)

        news_row = _channel_row(window.channel_list, 'News')
        sport_row = _channel_row(window.channel_list, 'Sport')
        assert news_row >= 0 and sport_row >= 0
        assert _cell(window.channel_list, news_row, 2).text() == ""
        assert _cell(window.channel_list, sport_row, 2).text() == ""

        window.play_channel_by_data(sport)
        app.processEvents()

        assert window.channel_list.currentRow() == sport_row
        assert window.windowTitle() == "Sport – TVHplayer"
        assert _cell(window.channel_list, sport_row, 2).text() == "Playing"
        assert _cell(window.channel_list, sport_row, 2).data(
            Qt.ItemDataRole.AccessibleTextRole
        ) == "Playing"
        assert "Playing." in _cell(window.channel_list, sport_row, 1).data(
            Qt.ItemDataRole.AccessibleDescriptionRole
        )
        assert _cell(window.channel_list, news_row, 2).text() == ""
        assert _cell(window.channel_list, sport_row, 1).data(Qt.ItemDataRole.BackgroundRole) is None

        window.channel_list.setCurrentCell(news_row, 1)
        app.processEvents()
        assert _cell(window.channel_list, sport_row, 2).text() == "Playing"
        assert _cell(window.channel_list, news_row, 2).text() == ""

        # Jump to Now Playing clears a search that hides the row and selects it.
        window.search_box.setText("News")
        app.processEvents()
        assert _channel_row(window.channel_list, 'Sport') < 0
        window.go_to_playing_action.trigger()
        app.processEvents()
        assert window.search_box.text() == ""
        assert _channel_row(window.channel_list, 'Sport') == sport_row
        assert window.channel_list.currentRow() == sport_row
        window.channel_list.setCurrentCell(news_row, 1)

        window.fetch_channels()
        _wait_for_channels(app, window)
        sport_row = _channel_row(window.channel_list, 'Sport')
        news_row = _channel_row(window.channel_list, 'News')
        assert _cell(window.channel_list, sport_row, 2).text() == "Playing"
        assert window.channel_list.currentRow() == sport_row

        window.stop_playback()
        app.processEvents()
        assert window.windowTitle() == "TVHplayer"
        window.show_playing_channel()
        assert window.status_label.text() == "Nothing is playing"
        assert _cell(window.channel_list, sport_row, 2).text() == ""
        assert _cell(window.channel_list, sport_row, 1).background().style() == Qt.BrushStyle.NoBrush
        assert "Playing." not in _cell(window.channel_list, sport_row, 1).data(
            Qt.ItemDataRole.AccessibleDescriptionRole
        )

        window.play_channel_by_data(news)
        app.processEvents()
        news_row = _channel_row(window.channel_list, 'News')
        assert _cell(window.channel_list, news_row, 2).text() == "Playing"
        fake_player._events.handlers['error'](None)
        app.processEvents()
        assert _cell(window.channel_list, news_row, 2).text() == ""
    finally:
        window.close()
        app.processEvents()


def test_go_to_playing_channel_switches_to_its_server(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        lineups = {
            'http://home.example:9981': [
                ui.Channel(uuid='news', name='News', number=1),
                ui.Channel(uuid='sport', name='Sport', number=2),
            ],
            'http://away.example:9981': [ui.Channel(uuid='sport', name='Movies', number=1)],
        }

        class Backend:
            def __init__(self, server):
                self.server = server

            def get_channels(self):
                return lineups[self.server['url']]

            def stream_url(self, channel, profile=None):
                return f'{self.server["url"]}/stream/{channel.uuid}'

        window.get_backend = lambda: Backend(window.current_server())
        window._open_channel_backend = Backend
        window.servers = [
            {'name': 'Home', 'url': 'http://home.example:9981', 'protocol': 'http'},
            {'name': 'Away', 'url': 'http://away.example:9981', 'protocol': 'http'},
        ]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('Home')
        window.server_combo.addItem('Away')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)

        monkeypatch.undo()
        window.fetch_channels()
        _wait_for_channels(app, window)
        window.play_channel_by_data(lineups['http://home.example:9981'][1])
        app.processEvents()

        window.server_combo.setCurrentIndex(1)
        _wait_for_channels(app, window)
        # A channel on the other server with the same UUID is not the one playing.
        assert _cell(window.channel_list, _channel_row(window.channel_list, 'Movies'), 2).text() == ""

        window.go_to_playing_action.trigger()
        _wait_for_channels(app, window)
        app.processEvents()
        assert window.server_combo.currentIndex() == 0
        sport_row = _channel_row(window.channel_list, 'Sport')
        assert window.channel_list.currentRow() == sport_row
        assert _cell(window.channel_list, sport_row, 2).text() == "Playing"
    finally:
        window.close()
        app.processEvents()


def test_dvr_status_dialog_stops_selected_recording(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.modules.pop('tvhplayer.tvhplayer', None)

    import tvhplayer.tvhplayer as ui
    from PyQt6.QtWidgets import QApplication, QWidget
    from tvhplayer.core.models import DvrEntry

    app = QApplication.instance() or QApplication([])

    class FakeBackend:
        def __init__(self):
            self.stopped = []
            self.entries = [
                DvrEntry(
                    uuid='soon', title='Later', channel_name='BBC', start=100, duration=60,
                    status='Scheduled', sched_status='scheduled',
                ),
                DvrEntry(
                    uuid='run', title='News', channel_name='IRINN', start=200, duration=60,
                    status='Running', sched_status='recording', htsp_id=7,
                ),
                DvrEntry(
                    uuid='done', title='Old', channel_name='BBC', start=50, duration=60,
                    status='Completed',
                ),
            ]

        def list_dvr_entries(self):
            return list(self.entries)

        def stop_dvr_entry(self, entry):
            self.stopped.append(entry.uuid)
            self.entries = [item for item in self.entries if item.uuid != entry.uuid]

    class Parent(QWidget):
        def __init__(self):
            super().__init__()
            self.is_recording = True
            self.cleared = False
            self.local_recording_running = lambda: False
            self.messages = []
            self.statusbar = types.SimpleNamespace(showMessage=self.messages.append)

        def stop_recording_indicator(self):
            self.is_recording = False
            self.cleared = True

    backend = FakeBackend()
    parent = Parent()
    dialog = ui.DVRStatusDialog(backend, parent)
    dialog.update_timer.stop()
    try:
        _wait_until(app, lambda: dialog.upcoming_table.rowCount() == 2, 'the recordings')
        assert dialog.stop_btn.isEnabled() is False

        dialog.upcoming_table.selectRow(0)
        app.processEvents()
        assert dialog.stop_btn.isEnabled() is False
        dialog.stop_selected()
        assert backend.stopped == []

        dialog.upcoming_table.selectRow(1)
        app.processEvents()
        assert dialog.stop_btn.isEnabled() is True
        dialog.stop_selected()
        assert backend.stopped == ['run']
        assert 'News' in dialog.action_label.text()
        _wait_until(app, lambda: dialog.upcoming_table.rowCount() == 1, 'the refresh')
        assert dialog.stop_btn.isEnabled() is False
        assert parent.cleared is True
        assert parent.messages == ['Recording stopped']

        dialog.tabs.setCurrentWidget(dialog.finished_table)
        dialog.finished_table.selectRow(0)
        app.processEvents()
        assert dialog.stop_btn.isEnabled() is False
        assert dialog.upcoming_table.accessibleName() == "Upcoming and current recordings"
    finally:
        dialog.close()
        parent.close()
        app.processEvents()


def _column_widths_fill_viewport(table):
    header = table.horizontalHeader()
    widths = sum(header.sectionSize(column) for column in range(table.columnCount()))
    return abs(widths - table.viewport().width()) <= 2


def test_status_dialogs_fill_window_width(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.modules.pop('tvhplayer.tvhplayer', None)
    import tvhplayer.tvhplayer as ui
    from PyQt6.QtWidgets import QApplication, QHeaderView

    app = QApplication.instance() or QApplication([])

    class Backend:
        def __init__(self):
            self.server = types.SimpleNamespace(to_dict=lambda: {
                "name": "local",
                "url": "http://127.0.0.1:9981",
                "protocol": "http",
            })

        def list_dvr_entries(self):
            return []

        def get_server_info(self):
            raise RuntimeError("offline")

        def get_inputs(self):
            return []

        def get_connections(self):
            return []

        def get_subscriptions(self):
            return []

        def close(self):
            pass

    backend = Backend()
    dvr = ui.DVRStatusDialog(backend, None)
    server = ui.ServerStatusDialog(backend, None)
    dvr.update_timer.stop()
    server.update_timer.stop()
    try:
        for dialog in (dvr, server):
            dialog.resize(900, 500)
            dialog.show()
        app.processEvents()

        assert dvr.upcoming_table.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
        assert dvr.finished_table.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
        assert dvr.failed_table.horizontalHeader().sectionResizeMode(3) == QHeaderView.ResizeMode.Stretch
        assert server.subscriptions_table.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
        assert server.signal_table.horizontalHeader().sectionResizeMode(3) == QHeaderView.ResizeMode.Stretch
        # A column title too wide for its column ends in … rather than being cut at both ends.
        assert dvr.upcoming_table.horizontalHeader().textElideMode() == ui.Qt.TextElideMode.ElideRight

        for table in (
            dvr.upcoming_table,
            dvr.finished_table,
            dvr.failed_table,
            server.subscriptions_table,
            server.signal_table,
        ):
            assert table.viewport().width() > 100
            assert _column_widths_fill_viewport(table)
    finally:
        dvr.close()
        server.close()
        app.processEvents()


def test_accessibility_names_keyboard_and_contrast(monkeypatch, tmp_path):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtTest import QTest
    from tvhplayer.core.models import Channel, EpgEvent

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        assert app.applicationName() == "TVHplayer"
        assert window.play_btn.accessibleName() == "Play"
        assert window.play_btn.toolTip() == "Play / Stop (P)"
        assert window.play_btn.statusTip() == ""
        from tvhplayer.a11y import keys_text  # macOS shows Ctrl+R as ⌘R.
        # The built-in server has one Record window, so one key. Without a Tvheadend
        # on this computer (as on CI) there is no built-in server, and Record offers both kinds.
        if ui.is_builtin_server(window.current_server()):
            assert window.record_btn.toolTip() == keys_text("Record (Ctrl+R)")
        else:
            assert window.record_btn.toolTip() == keys_text("Record (Ctrl+R / Ctrl+Shift+R)")
        assert window.record_btn.statusTip() == ""
        assert window.record_btn.isVisible()
        assert not window.stop_record_btn.isVisible()
        assert window.mute_btn.toolTip() == "Mute (M)"
        assert window.volume_slider.toolTip() == "Volume"
        # macOS uses its own full screen key, Control+Command+F.
        assert window.fullscreen_btn.toolTip() == keys_text(f"Fullscreen ({ui.FULLSCREEN_KEY})")
        assert window.fullscreen_btn.statusTip() == ""
        assert window.video_frame.toolTip() == ""
        assert window.video_frame.statusTip() == ""
        assert window.channel_list.toolTip() == ""
        assert window.channel_list.statusTip() == ""
        assert window.search_box.toolTip() == ""
        assert window.search_box.statusTip() == ""
        assert window.server_combo.statusTip() == ""
        assert window.status_label.toolTip() == ""
        assert window.status_label.statusTip() == ""
        assert window.record_btn.accessibleName() == "Record"
        assert window.stop_record_btn.accessibleName() == "Stop recording"
        assert window.record_more_btn.accessibleName() == "Start another recording"
        assert window.mute_btn.accessibleName() == "Mute"
        assert window.fullscreen_btn.accessibleName() == "Fullscreen"
        assert window.manage_sources_btn.accessibleName() == "TV sources"
        assert window.volume_slider.accessibleName() == "Volume"
        assert window.video_frame.accessibleName() == "Video player"
        assert window.channel_list.accessibleName() == "Channels"
        assert window.channel_model.headerData(0, Qt.Orientation.Horizontal) == "Number"
        assert window.channel_model.headerData(2, Qt.Orientation.Horizontal) == "Status"
        assert window.splitter.accessibleName() == "Channels, player, and tasks"
        from PyQt6.QtCore import QT_VERSION_STR
        from tvhplayer.video_widget import live_splitter_keeps_up
        assert window.splitter.opaqueResize() is live_splitter_keeps_up(QT_VERSION_STR)
        assert window.splitter.handle(2).accessibleName() == "Resize player and tasks"
        assert window.tasks_pane.accessibleName() == "Tasks"
        assert window.tasks_pane.search_box.accessibleName() == "Filter tasks"
        assert window.tasks_pane.status_combo.accessibleName() == "Task status"
        assert window.tasks_pane.status_combo.currentText() == "Active"
        assert [
            window.tasks_pane.status_combo.itemText(index)
            for index in range(window.tasks_pane.status_combo.count())
        ] == ["Active", "All", "Recording", "Scheduled", "Completed"]
        assert window.tasks_pane.task_list.accessibleName() == "Tasks"
        assert not window.tasks_pane.isVisible()
        assert window.tasks_pane.task_list.isVisibleTo(window.tasks_pane)
        assert window.tasks_pane.task_list.count() == 0
        assert window.tasks_pane.task_list.accessibleDescription() == "No tasks"
        assert window.tasks_pane.action_btn.accessibleName() == "Stop"
        assert window.tasks_pane.action_btn.isEnabled() is False
        assert window.tasks_pane.reveal_btn.accessibleName() == "Reveal in File Manager"
        assert window.tasks_pane.reveal_btn.isEnabled() is False
        assert window.tasks_action.isChecked() is False
        assert any(label.buddy() is window.tasks_pane.search_box for label in window.findChildren(ui.QLabel))
        assert any(label.buddy() is window.tasks_pane.status_combo for label in window.findChildren(ui.QLabel))
        focus_chain = []
        focus_widget = window.fullscreen_btn
        for _ in range(40):
            focus_widget = focus_widget.nextInFocusChain()
            if focus_widget is window.fullscreen_btn:
                break
            focus_chain.append(focus_widget)
        search_at = focus_chain.index(window.tasks_pane.search_box)
        status_at = focus_chain.index(window.tasks_pane.status_combo)
        list_at = focus_chain.index(window.tasks_pane.task_list)
        action_at = focus_chain.index(window.tasks_pane.action_btn)
        reveal_at = focus_chain.index(window.tasks_pane.reveal_btn)
        close_at = focus_chain.index(window.tasks_pane.close_btn)
        assert search_at < status_at < list_at < action_at < reveal_at < close_at
        assert window.tasks_pane.close_btn.accessibleName() == "Close Tasks"
        assert "focus" in window.play_btn.styleSheet()
        assert window.fullscreen_action.shortcut().toString() == ui.QKeySequence(ui.FULLSCREEN_KEY).toString()
        assert window.search_box.accessibleName() == "Search channels and programs"
        assert window.server_combo.accessibleName() == "Source"
        assert window.search_box.accessibleDescription()

        help_labels = []
        view_labels = []
        for action in window.menuBar().actions():
            menu = action.menu()
            if menu and menu.title().replace("&", "") == "Help":
                help_labels = [item.text().replace("&", "") for item in menu.actions()]
            if menu and menu.title().replace("&", "") == "View":
                view_labels = [item.text().replace("&", "") for item in menu.actions()]
        assert "Keyboard Shortcuts" in help_labels
        assert "Tasks" in view_labels

        shortcuts = ui.ShortcutHelpDialog()
        help_body = shortcuts.help_text.toPlainText()
        assert "Enter" in help_body
        assert keys_text("Ctrl+F") in help_body  # ⌘F on macOS
        assert shortcuts.help_text.accessibleName() == "Keyboard shortcuts"
        shortcuts.close()

        window.statusbar.showMessage("Playing: News")
        window.statusbar.showMessage("Playing: News")
        assert window.status_label.text() == "Playing: News"
        # Read from its text: a name of its own would stop the label reporting changes.
        assert window.status_label.accessibleName() == ""

        window.video_frame.setFocus()
        app.processEvents()
        mute = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_M, Qt.KeyboardModifier.NoModifier)
        window.keyPressEvent(mute)
        app.processEvents()
        assert fake_player.audio_get_mute()
        assert window.mute_btn.isChecked() is True
        assert window.mute_btn.accessibleName() == "Unmute"
        assert window.status_label.text() == "Muted"

        window.channel_list.setFocus()
        app.processEvents()
        focus = app.focusWidget()
        assert focus is window.channel_list or window.channel_list.isAncestorOf(focus)
        letter_f = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F, Qt.KeyboardModifier.NoModifier)
        window.keyPressEvent(letter_f)
        assert window.is_fullscreen is False

        window.video_frame.setFocus()
        app.processEvents()
        search = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, Qt.KeyboardModifier.NoModifier)
        window.keyPressEvent(search)
        app.processEvents()
        assert app.focusWidget() is window.search_box

        typed = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, Qt.KeyboardModifier.NoModifier)
        window.keyPressEvent(typed)
        assert window.search_box.text() == ""

        # Ctrl+Up in the channel list changes the volume and leaves the list's row.
        window.channel_model.set_channels([
            ui.Channel(uuid="abc", name="News", number=4),
            ui.Channel(uuid="def", name="Sport", number=5),
        ])
        window.channel_list.setCurrentCell(1, 1)
        window.activateWindow()
        QTest.qWaitForWindowActive(window)
        window.channel_list.setFocus()
        QTest.keyClick(window.channel_list, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
        assert window.volume_slider.value() == 55
        assert window.status_label.text() == "Volume 55"
        assert window.config['volume'] == 55
        assert window.channel_list.currentRow() == 1

        playback_labels = [action.text().replace("&", "") for action in window.playback_menu.actions()]
        assert playback_labels[:11] == [
            "Play or Stop\tP", "Stop Playback", "Previous Channel", "Next Channel", "",
            "Pause or Resume", "Back 10 Seconds", "Forward 10 Seconds", "Go to Live", "", "Mute or Unmute\tM",
        ]
        shortcuts = {
            action.text().replace("&", ""): action.shortcut().toString()
            for action in window.playback_menu.actions()
            if not action.shortcut().isEmpty()
        }
        assert shortcuts == {
            "Stop Playback": "Ctrl+.",
            "Previous Channel": "Ctrl+PgUp",
            "Next Channel": "Ctrl+PgDown",
            "Volume Up": "Ctrl+Up",
            "Volume Down": "Ctrl+Down",
            "Record on Server": "Ctrl+R",
            "Stop Server Recording": "Ctrl+E",
            "Record on This Computer": "Ctrl+Shift+R",
            "Stop Local Recording": "Ctrl+Shift+E",
        }

        window.channel_model.set_channels([ui.Channel(uuid="abc", name="News", number=4)])
        window.channel_list.setCurrentCell(0, 1)
        window.servers = []
        enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
        assert window.eventFilter(window.channel_list, enter) is True
        assert "Playback error" in window.status_label.text()

        window.start_recording_indicator()
        badge = window.recording_indicator
        assert badge.text() == "Recording"
        assert badge.isVisible()
        assert badge.dot.is_pulsing()
        assert "Recording" in badge.accessibleName()
        window.tasks_pane.recordings_changed.emit(2)
        assert badge.text() == "2 recordings"
        assert badge.accessibleName() == "2 recordings in progress"
        window._close_tasks_pane()
        badge.click()
        assert window.tasks_pane.isVisible()
        assert window.tasks_action.isChecked()
        window.stop_recording_indicator()
        assert not badge.dot.is_pulsing()
        assert window.recording_indicator.text() == ""
        assert window.recording_indicator.accessibleName() == "Not recording"

        window.toggle_fullscreen()
        app.processEvents()
        assert window.video_frame.accessibleName() == "Fullscreen video player"
        assert window.fullscreen_btn.accessibleName() == "Exit fullscreen"
        window.toggle_fullscreen()
        app.processEvents()
        assert window.video_frame.accessibleName() == "Video player"

        duration = ui.RecordingDurationDialog()
        assert duration.custom_spin.accessibleName() == "Length"
        assert duration.preset_buttons['60'].accessibleName() == "1 h"
        assert any(label.buddy() is duration.preset_buttons['30'] for label in duration.findChildren(ui.QLabel))
        duration.close()

        config = ui.TvSourcesDialog()
        assert config.password_input.echoMode() == ui.QLineEdit.EchoMode.Password
        assert any(label.buddy() is config.password_input for label in config.findChildren(ui.QLabel))
        assert any(label.buddy() is config.url_input for label in config.findChildren(ui.QLabel))
        # The window is called TV Sources, so the list needs no label of its own.
        assert config.server_list.accessibleName() == "TV sources"
        config.close()

        channel = Channel(uuid="c", name="News", number=1)
        event = EpgEvent(
            start=1_700_000_000,
            stop=1_700_003_600,
            title="Evening News",
            description="Headlines tonight",
        )
        guide = ui.EPGDialog(channel, [event], None)
        button_names = [button.accessibleName() for button in guide.findChildren(ui.QPushButton)]
        assert any("Evening News" in button_name for button_name in button_names)
        assert any("Evening News" in label.text() for label in guide.findChildren(ui.QLabel))
        guide.close()

        class _StatusBackend:
            def __init__(self):
                self.server = types.SimpleNamespace(to_dict=lambda: {
                    "name": "local",
                    "url": "http://127.0.0.1:9981",
                    "protocol": "http",
                })

            def get_server_info(self):
                raise RuntimeError("offline")

            def get_inputs(self):
                return []

            def get_connections(self):
                return []

            def get_subscriptions(self):
                return []

        status = ui.ServerStatusDialog(_StatusBackend(), None)
        status.update_timer.stop()
        good = ui.QTableWidgetItem("80.0%")
        status.color_code_cell(good, 52428, 1, "signal")
        assert good.text() == "80.0% (good)"
        poor = ui.QTableWidgetItem("1.0%")
        status.color_code_cell(poor, 655, 1, "signal")
        assert poor.text().endswith("(poor)")
        assert poor.foreground().color().name() == "#ffffff"
        status.close()

        assert ui.prefers_high_contrast() is False
    finally:
        window.close()
        app.processEvents()


def _task_texts(panel):
    return [panel.task_list.item(row).text() for row in range(panel.task_list.count())]


def _task_at(panel, row):
    from PyQt6.QtCore import Qt

    return panel.task_list.item(row).data(Qt.ItemDataRole.UserRole)


def _select_task(panel, needle):
    for row, text in enumerate(_task_texts(panel)):
        if needle in text:
            panel.task_list.setCurrentRow(row)
            return
    raise AssertionError(needle)


def _wait_for_tasks(app, panel, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while panel._fetching:
        assert time.monotonic() < deadline, "task fetch did not finish"
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_tasks_panel_reads_the_server_without_blocking(monkeypatch, tmp_path):
    import threading
    import time

    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()
    gate = threading.Event()

    class SlowBackend:
        def __init__(self, title):
            self.title = title

        def list_dvr_entries(self):
            gate.wait(5)
            return [DvrEntry(
                uuid=self.title, title=self.title, channel_name='BBC', start=int(time.time()) + 600,
                duration=60, status='Scheduled', sched_status='scheduled',
            )]

        def close(self):
            pass

    servers = {'name': 'old', 'url': 'http://old'}
    window.current_server = lambda: servers
    window._server_requests_ready = lambda: True
    panel = window.tasks_pane
    panel.open_backend = lambda server: SlowBackend(server['name'])
    try:
        started = time.monotonic()
        panel.refresh()
        assert time.monotonic() - started < 1
        assert panel._fetching
        assert panel.task_list.count() == 0

        # The server changes while the old one is still answering.
        servers = {'name': 'new', 'url': 'http://new'}
        panel.clear_server_tasks()
        gate.set()
        deadline = time.monotonic() + 5
        while not any('new' in text for text in _task_texts(panel)):
            assert time.monotonic() < deadline, "the new server's recordings never showed"
            app.processEvents()
            time.sleep(0.01)
        assert all('old' not in text for text in _task_texts(panel))
        _wait_for_tasks(app, panel)
    finally:
        window.close()
        app.processEvents()


class _SlowDvrBackend:
    """A server that takes its time to stop or cancel a recording, like one flushing a big file."""

    def __init__(self, gate, entries):
        self.gate = gate
        self.entries = list(entries)
        self.stopped = []
        self.cancelled = []
        self.closed = 0

    def list_dvr_entries(self):
        return list(self.entries)

    def _drop(self, entry):
        self.entries = [item for item in self.entries if item.uuid != entry.uuid]

    def stop_dvr_entry(self, entry):
        self.gate.wait(5)
        self.stopped.append(entry.uuid)
        self._drop(entry)

    def cancel_dvr_entry(self, entry):
        self.gate.wait(5)
        self.cancelled.append(entry.uuid)
        self._drop(entry)

    def close(self):
        self.closed += 1


def _slow_dvr_window(monkeypatch, tmp_path):
    import threading
    import time

    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()
    now = int(time.time())
    gate = threading.Event()
    backend = _SlowDvrBackend(gate, [
        DvrEntry(
            uuid='run', title='News', channel_name='IRINN', start=now - 60, duration=3600,
            status='Running', sched_status='recording', htsp_id=7,
        ),
        DvrEntry(
            uuid='soon', title='Later', channel_name='BBC', start=now + 600, duration=60,
            status='Scheduled', sched_status='scheduled', htsp_id=8,
        ),
    ])
    server = {'name': 'tv', 'url': 'http://tv'}
    window.current_server = lambda: server
    window._server_requests_ready = lambda: True
    window.get_backend = lambda: backend
    window.open_backend = lambda srv: backend
    window.tasks_pane.open_backend = lambda srv: backend
    return app, ui, window, backend, gate


def _wait_until(app, predicate, what, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, f"{what} did not happen"
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_stopping_a_server_recording_from_tasks_does_not_freeze_the_window(monkeypatch, tmp_path):
    import time

    app, ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    try:
        window.show()
        panel = window.tasks_pane
        panel.refresh()
        _wait_for_tasks(app, panel)
        _select_task(panel, 'News')
        started = time.monotonic()
        panel.run_action()
        # The window answers while the server is still stopping the recording.
        assert time.monotonic() - started < 1
        assert backend.stopped == []
        # One change at a time: the Stop button waits for the server's answer.
        assert panel.action_btn.isEnabled() is False
        panel.run_action()
        # A local recording does not wait for the server.
        panel._server_tasks = []
        panel._tasks = [{'kind': 'Local', 'bucket': 'recording', 'key': 'l'}]
        assert panel._waiting_for_server(panel._tasks[0]) is False
        assert panel._waiting_for_server({'kind': 'Server', 'bucket': 'scheduled'}) is True
        gate.set()
        _wait_until(app, lambda: backend.stopped == ['run'], 'the stop')
        _wait_until(app, lambda: all('News' not in text for text in _task_texts(panel)), 'the refresh')
        _wait_for_tasks(app, panel)
        assert 'Stopped News on IRINN' in window.status_label.text()
    finally:
        gate.set()
        window.close()
        app.processEvents()


def test_cancelling_a_scheduled_recording_from_tasks_does_not_freeze_the_window(monkeypatch, tmp_path):
    import time

    app, ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    try:
        window.show()
        panel = window.tasks_pane
        panel.refresh()
        _wait_for_tasks(app, panel)
        _select_task(panel, 'Later')
        started = time.monotonic()
        panel.run_action()
        assert time.monotonic() - started < 1
        assert backend.cancelled == []
        gate.set()
        _wait_until(app, lambda: backend.cancelled == ['soon'], 'the cancel')
        _wait_until(app, lambda: all('Later' not in text for text in _task_texts(panel)), 'the refresh')
        assert 'Cancelled Later on BBC' in window.status_label.text()
    finally:
        gate.set()
        window.close()
        app.processEvents()


def test_stop_server_recording_command_does_not_freeze_the_window(monkeypatch, tmp_path):
    import time

    app, ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    try:
        window.show()
        window.start_recording_indicator()
        started = time.monotonic()
        window.stop_recording()
        assert time.monotonic() - started < 1
        assert backend.stopped == []
        # Pressing it again while the server works sends no second stop.
        window.stop_recording()
        assert len(window._dvr_changes) == 1
        gate.set()
        _wait_until(app, lambda: backend.stopped == ['run'], 'the stop')
        _wait_until(app, lambda: window.is_recording is False, 'REC turning off')
        assert window.status_label.text() == 'Stopped recording for IRINN'
        assert backend.stopped == ['run']
        assert not window._dvr_changes

        # The built-in server not running yet is said at once, without asking it.
        builtin = {'name': 'Built-in', 'builtin': True, 'protocol': 'htsp', 'url': ''}
        window.current_server = lambda: builtin
        try:
            window.run_dvr_change(lambda b: None, lambda r, e: None)
        except ui.TvhError as exc:
            assert 'not running yet' in str(exc)
        else:
            raise AssertionError('a stopped built-in server was asked')
    finally:
        gate.set()
        window.close()
        app.processEvents()


def test_dvr_status_stop_does_not_freeze_the_window(monkeypatch, tmp_path):
    import time

    app, ui, window, backend, gate = _slow_dvr_window(monkeypatch, tmp_path)
    dialog = ui.DVRStatusDialog(backend, window)
    dialog.update_timer.stop()
    try:
        dialog.show()
        _wait_until(app, lambda: dialog.upcoming_table.rowCount() == 2, 'the recordings')
        dialog.upcoming_table.selectRow(0)
        app.processEvents()
        assert dialog.stop_btn.isEnabled() is True
        opened = []
        window.open_backend = lambda srv: opened.append(srv['name']) or backend
        # The window switched server since the dialog opened; the stop goes to the dialog's own.
        window.current_server = lambda: {'name': 'other', 'url': 'http://other'}
        started = time.monotonic()
        dialog.stop_selected()
        assert time.monotonic() - started < 1
        assert backend.stopped == []
        assert dialog.stop_btn.isEnabled() is False
        assert dialog.update_timer.isActive() is False
        gate.set()
        _wait_until(app, lambda: backend.stopped == ['run'], 'the stop')
        _wait_until(app, lambda: 'Stopped News' in dialog.action_label.text(), 'the result')
        _wait_until(app, lambda: dialog.upcoming_table.rowCount() == 1, 'the refresh')
        assert dialog.update_timer.isActive() is True
        assert opened == ['tv']

        # Closed before the server answers: the dialog does not poll again.
        backend.entries.append(backend.entries[0].__class__(
            uuid='again', title='Again', channel_name='IRINN', start=int(time.time()) - 60,
            duration=3600, status='Running', sched_status='recording', htsp_id=9,
        ))
        dialog.update_status()
        _wait_until(app, lambda: not dialog._fetching and dialog.upcoming_table.rowCount() == 2, 'the refresh')
        gate.clear()
        dialog.upcoming_table.selectRow(0)
        app.processEvents()
        dialog.stop_selected()
        dialog.close()
        gate.set()
        _wait_until(app, lambda: 'again' in backend.stopped, 'the second stop')
        _wait_until(app, lambda: not window._dvr_changes, 'the answer')
        assert dialog.update_timer.isActive() is False
    finally:
        gate.set()
        dialog.close()
        window.close()
        app.processEvents()


def test_tasks_panel_reuses_the_window_htsp_connection_instead_of_a_second_sync(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()
    server = {'name': 'big', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp', 'htsp_port': 9982}
    window.current_server = lambda: server
    window._server_requests_ready = lambda: True
    panel = window.tasks_pane
    opened = []
    panel.open_backend = lambda srv: opened.append(srv)
    entry = DvrEntry(
        uuid='rec', title='Match', channel_name='Sport', start=int(time.time()) + 600,
        duration=60, status='Scheduled', sched_status='scheduled',
    )

    class SyncedBackend:
        synced = None

        def synced_dvr_entries(self):
            return self.synced

        def close(self):
            pass

    class LoadingFetch:
        def __init__(self, srv):
            self.server = srv

    try:
        # While the channel list is still coming, the pane waits for that connection.
        window._channel_fetch = LoadingFetch(server)
        panel.refresh()
        assert opened == [] and not panel._fetching

        window._channel_fetch = None
        backend = SyncedBackend()
        backend.synced = [entry]
        window._backend = backend
        window._backend_key = window._backend_key_for(server)
        panel.refresh()
        assert opened == []
        assert any('Match' in text for text in _task_texts(panel))

        # A connection not in sync (dropped) leaves the pane to read on its own.
        backend.synced = None
        panel.open_backend = lambda srv: opened.append(srv) or SimpleBackend()
        panel.refresh()
        _wait_for_tasks(app, panel)
        assert len(opened) == 1
    finally:
        window._channel_fetch = None
        window._backend = None
        window.close()
        app.processEvents()


class SimpleBackend:
    def list_dvr_entries(self):
        return []

    def close(self):
        pass


def test_tasks_panel_opens_when_a_task_is_added(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    panel = window.tasks_pane
    panel.update_timer.stop()

    def entry(name):
        return DvrEntry(
            uuid=name, title=name, channel_name='BBC', start=int(time.time()) + 600,
            duration=60, status='Scheduled', sched_status='scheduled',
        )

    try:
        window.show()
        app.processEvents()
        assert not panel.isVisible()
        assert window.tasks_action.isChecked() is False

        # Recordings already on the server when it first answers are not new.
        panel.clear_server_tasks()
        panel._apply_server_entries([entry('Old')])
        panel._redraw()
        app.processEvents()
        assert not panel.isVisible()

        panel._apply_server_entries([entry('Old'), entry('New')])
        panel._redraw()
        app.processEvents()
        assert panel.isVisible()
        assert window.tasks_action.isChecked() is True

        # Closed by the user, it stays closed until another task is added.
        panel.close_btn.click()
        panel._redraw()
        app.processEvents()
        assert not panel.isVisible()

        # A task added in fullscreen shows the panel on leaving fullscreen.
        window.toggle_fullscreen()
        app.processEvents()
        panel._apply_server_entries([entry('Old'), entry('New'), entry('Later')])
        panel._redraw()
        app.processEvents()
        assert not panel.isVisible()
        window.toggle_fullscreen()
        app.processEvents()
        assert panel.isVisible()
        assert window.tasks_action.isChecked() is True

        # A new server's recordings are not new either.
        panel.close_btn.click()
        panel.clear_server_tasks()
        panel._apply_server_entries([entry('Other')])
        panel._redraw()
        app.processEvents()
        assert not panel.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_tasks_panel_goes_to_the_task_channel(monkeypatch, tmp_path):
    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()
    news = ui.Channel(uuid='news', name='News', number=1, htsp_id=7)
    sport = ui.Channel(uuid='sport', name='Sport', number=2, htsp_id=8)
    try:
        panel = window.tasks_pane
        shown = []
        window.show_channel_in_list = lambda channel=None, matches=None: shown.append(
            [name for name in ('News', 'Sport')
             if (matches or (lambda listed: window._channels_match(listed, channel)))(
                 news if name == 'News' else sport)]
        )
        entry = DvrEntry(uuid='e', title='Match', channel_name='Sport', start=1, duration=1, raw={'channel': 8})
        panel.selected_task = lambda: {'kind': 'Server', 'entry': entry, 'channel': 'Sport'}
        panel.show_selected_channel()
        job = types.SimpleNamespace(channel=news)
        panel.selected_task = lambda: {'kind': 'Local', 'entry': None, 'job': job, 'channel': 'News'}
        panel.show_selected_channel()
        assert shown == [['Sport'], ['News']]
    finally:
        window.close()
        app.processEvents()


def test_tasks_panel_lists_filters_and_controls_jobs(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel, DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()

    class FakeBackend:
        def __init__(self):
            self.stopped = []
            self.cancelled = []
            self.offline = False
            self.entries = [
                DvrEntry(
                    uuid='soon', title='Later', channel_name='BBC', start=300, duration=60,
                    status='Scheduled', sched_status='scheduled',
                ),
                DvrEntry(
                    uuid='run', title='News', channel_name='IRINN', start=200, duration=3600,
                    status='Running', sched_status='recording', htsp_id=7,
                    raw={
                        'dataSize': 12 * 1024 * 1024,
                        'files': [{'filename': '/news.ts', 'size': 23688}],
                    },
                ),
                DvrEntry(
                    uuid='done', title='Old', channel_name='BBC', start=50, duration=60,
                    status='Completed',
                    raw={'filesize': 4096},
                ),
                DvrEntry(
                    uuid='older', title='Archive', channel_name='BBC', start=10, duration=30,
                    status='Completed',
                ),
            ]

        def list_dvr_entries(self):
            if self.offline:
                raise RuntimeError('offline')
            return list(self.entries)

        def stop_dvr_entry(self, entry):
            self.stopped.append(entry.uuid)
            self.entries = [item for item in self.entries if item.uuid != entry.uuid]

        def cancel_dvr_entry(self, entry):
            self.cancelled.append(entry.uuid)
            self.entries = [item for item in self.entries if item.uuid != entry.uuid]

    class FakeRecorder:
        def __init__(self):
            self.running = True
            self.started_at = 50
            self.file_path = '/tmp/recording_irinn.ts'
            self.stall_count = 6
            self.stopped = False

        @property
        def is_running(self):
            return self.running

        def stop(self):
            self.running = False
            self.stopped = True

    backend = FakeBackend()
    recorder = FakeRecorder()
    window.get_backend = lambda: backend
    window.open_backend = lambda server: backend
    window.tasks_pane.open_backend = lambda server: backend
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window.local_jobs = [ui.LocalJob(recorder, Channel(uuid='c', name='IRINN'))]
    try:
        window.show()
        app.processEvents()
        panel = window.tasks_pane
        panel.refresh()
        _wait_for_tasks(app, panel)

        texts = _task_texts(panel)
        assert panel.status_combo.currentText() == 'Active'
        assert len(texts) == 3
        assert 'Local' in texts[0] and 'recording_irinn.ts' in texts[0] and 'stalled' in texts[0]
        items = [panel.task_list.item(row) for row in range(3)]
        assert items[0].icon().isNull() is False
        assert items[0].icon().cacheKey() == items[1].icon().cacheKey()
        assert items[0].icon().cacheKey() != items[2].icon().cacheKey()
        # The card's second line is short; the hover text has the full path.
        assert _task_at(panel, 0)['line'].startswith('Recording, ')
        assert _task_at(panel, 0)['line'].endswith(', stalled · Local · IRINN')
        assert '/tmp/recording_irinn.ts' in items[0].toolTip()
        assert '/tmp/' not in _task_at(panel, 0)['line']
        assert _task_at(panel, 0)['size'].endswith('B')
        assert 'News' in texts[1] and 'Recording' in texts[1]
        from tvhplayer.tvhplayer import _entry_filesize
        assert _entry_filesize(DvrEntry(
            uuid='http', title='Http', channel_name='IRINN', start=1, duration=1,
            status='Running', raw={'filesize': 2048},
        )) == 2048
        assert _entry_filesize(DvrEntry(
            uuid='both', title='Both', channel_name='IRINN', start=1, duration=1,
            status='Running', raw={'dataSize': 0, 'filesize': 4096},
        )) == 4096
        assert _task_at(panel, 1)['size'] == '12.0 MB'
        assert '12.0 MB' in items[1].toolTip()
        assert _task_at(panel, 1)['title'] in items[1].toolTip()
        assert 'Started' in items[1].toolTip()
        assert ' left' in _task_at(panel, 1)['line'] and 'Started' not in _task_at(panel, 1)['line']
        assert 0 <= _task_at(panel, 1)['progress'] <= 1
        assert _task_at(panel, 2)['size'] == ''
        assert _task_at(panel, 2)['line'].startswith('Scheduled ')
        assert _task_at(panel, 2)['progress'] is None
        assert 'Later' in texts[2] and 'Scheduled' in texts[2]
        assert all('Old' not in text and 'Archive' not in text for text in texts)
        assert panel.action_btn.isEnabled() is False
        assert panel.reveal_btn.isEnabled() is False

        panel.search_box.setText('Later')
        assert _task_texts(panel) == [texts[2]]
        panel.search_box.clear()
        panel.status_combo.setCurrentText('Recording')
        shown = _task_texts(panel)
        assert len(shown) == 2
        assert all('Later' not in text for text in shown)
        panel.search_box.setText('News')
        shown = _task_texts(panel)
        assert len(shown) == 1 and 'News' in shown[0]
        panel.status_combo.setCurrentText('Scheduled')
        assert panel.task_list.count() == 0
        assert panel.task_list.isVisible()
        assert panel.task_list.accessibleDescription() == 'No matching tasks'
        panel.search_box.clear()
        assert len(_task_texts(panel)) == 1 and 'Later' in _task_texts(panel)[0]
        panel.status_combo.setCurrentText('All')
        panel.search_box.setText('Old')
        assert panel.task_list.count() == 1
        assert 'Old' in _task_texts(panel)[0]
        _select_task(panel, 'Old')
        assert panel.reveal_btn.isEnabled() is False
        panel.search_box.clear()
        panel.status_combo.setCurrentText('Completed')
        shown = _task_texts(panel)
        assert [text for text in shown if 'Old' in text or 'Archive' in text]
        assert shown[0].index('Old') >= 0
        assert 'Archive' in shown[1]
        assert 'Completed' in shown[0] and 'Finished' in shown[0]
        from tvhplayer.tvhplayer import _task_status_icon
        assert _task_at(panel, 0)['line'].startswith('Completed ')
        assert panel.task_list.item(0).icon().cacheKey() == _task_status_icon('Completed').cacheKey()
        assert _task_at(panel, 0)['size'] == '4.0 KB'
        _select_task(panel, 'Old')
        assert panel.action_btn.isEnabled() is False
        assert panel.reveal_btn.isEnabled() is False
        _select_task(panel, 'Archive')
        assert panel.reveal_btn.isEnabled() is False
        panel.status_combo.setCurrentText('All')
        assert panel.task_list.count() == 5

        opened = []
        panel.open_backend = lambda server: opened.append(server) or backend
        backend.offline = True
        panel.refresh()
        _wait_for_tasks(app, panel)
        assert panel.error_label.text() == "Couldn't refresh server recordings"
        assert panel.task_list.count() == 5
        assert any('Old' in text for text in _task_texts(panel))
        backend.offline = False
        panel.refresh()
        _wait_for_tasks(app, panel)
        # A failed read drops the connection, and the next one connects again.
        assert len(opened) == 1
        assert panel.error_label.text() == ''
        assert panel.task_list.count() == 5

        _select_task(panel, 'News')
        assert panel.action_btn.accessibleName() == 'Stop'
        assert panel.action_btn.isEnabled() is True
        assert panel.reveal_btn.isEnabled() is False
        panel.run_action()
        _wait_until(app, lambda: not window._dvr_changes, 'the stop')
        _wait_for_tasks(app, panel)
        assert backend.stopped == ['run']
        assert recorder.running is True
        assert window.is_recording is True
        assert all('News' not in text for text in _task_texts(panel))

        _select_task(panel, 'Local')
        assert 'local recording' in panel.action_btn.accessibleDescription()
        assert panel.reveal_btn.isEnabled() is True
        recording = tmp_path / 'recording_irinn.ts'
        recording.write_bytes(b'ts')
        recorder.file_path = str(recording)
        panel.refresh()
        _wait_for_tasks(app, panel)
        _select_task(panel, 'Local')
        revealed = []

        def fake_show(path, platform=None):
            revealed.append(os.path.abspath(path))
            return os.path.isfile(path)

        monkeypatch.setattr(ui, 'show_in_file_manager', fake_show)
        panel.reveal_selected()
        assert revealed == [str(recording)]
        assert window.status_label.text() == 'Showing recording_irinn.ts in the file manager'
        revealed.clear()

        def show_folder(path, platform=None):
            revealed.append(os.path.abspath(path))
            return os.path.isdir(path)

        monkeypatch.setattr(ui, 'show_in_file_manager', show_folder)
        recorder.file_path = str(tmp_path / 'not-written.ts')
        panel.refresh()
        _wait_for_tasks(app, panel)
        _select_task(panel, 'Local')
        panel.reveal_selected()
        assert revealed == [
            str(tmp_path / 'not-written.ts'),
            str(tmp_path),
        ]
        revealed.clear()
        monkeypatch.setattr(ui, 'show_in_file_manager', lambda path, platform=None: False)
        panel.reveal_selected()
        assert window.status_label.text() == "Couldn't show the recording in the file manager"
        labels = []

        def capture_menu(menu, *_args, **_kwargs):
            labels.extend((action.text(), action.isEnabled()) for action in menu.actions() if not action.isSeparator())
            return None

        monkeypatch.setattr(ui.QMenu, 'exec', capture_menu)
        panel._show_task_menu(panel.task_list.visualItemRect(panel.task_list.item(0)).center())
        # A recording still going cannot be converted yet.
        assert labels == [
            ('Stop Recording', True), ('Reveal in File Manager', True), ('Convert for Editing', False),
            ('Go to Channel', True),
        ]
        labels.clear()
        _select_task(panel, 'Scheduled')
        row = panel.task_list.currentRow()
        panel._show_task_menu(panel.task_list.visualItemRect(panel.task_list.item(row)).center())
        assert labels[0] == ('Cancel Scheduled Recording', True)
        recorder.file_path = str(recording)
        panel.refresh()
        _wait_for_tasks(app, panel)
        _select_task(panel, 'Local')
        panel.run_action()
        assert recorder.stopped is True
        assert window.is_recording is False
        finished_local = [text for text in _task_texts(panel) if 'Local' in text]
        assert len(finished_local) == 1
        assert 'Completed' in finished_local[0]
        _select_task(panel, 'Local')
        assert panel.reveal_btn.isEnabled() is True
        assert panel.action_btn.isEnabled() is False

        window.start_recording_indicator()
        _select_task(panel, 'Later')
        assert panel.reveal_btn.isEnabled() is False
        assert panel.action_btn.accessibleName() == 'Cancel'
        assert panel.action_btn.text() == 'Cancel'
        panel.run_action()
        _wait_until(app, lambda: not window._dvr_changes, 'the cancel')
        _wait_for_tasks(app, panel)
        assert backend.cancelled == ['soon']
        # The refresh after cancelling finds nothing recording, so the
        # indicator follows the real count and turns off (#52).
        assert window.is_recording is False
        assert any('Old' in text for text in _task_texts(panel))
        assert panel.task_list.isVisible()
        _select_task(panel, 'Old')
        assert panel.reveal_btn.isEnabled() is False
        _select_task(panel, 'Local')
        assert panel.reveal_btn.isEnabled() is True

        panel.close_btn.click()
        app.processEvents()
        assert not panel.isVisible()
        assert window.tasks_action.isChecked() is False
        window.tasks_action.trigger()
        app.processEvents()
        assert panel.isVisible()

        window.tasks_action.setChecked(False)
        window._toggle_tasks_pane(False)
        window.toggle_fullscreen()
        app.processEvents()
        assert not panel.isVisible()
        window.toggle_fullscreen()
        app.processEvents()
        assert not panel.isVisible()
        assert window.tasks_action.isChecked() is False
    finally:
        # A failed check can leave the recording running; do not wait on the quit question.
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


def test_stalled_local_recording_is_left_running(monkeypatch, tmp_path):
    from tvhplayer.core.recorder import RecorderStatus

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    stopped = []

    class Recorder:
        is_running = True

        def status(self):
            return RecorderStatus(
                file_path='/tmp/a.ts',
                exists=True,
                size=10,
                elapsed=30,
                running=True,
                stalled=True,
                return_code=None,
            )

        def stop(self):
            stopped.append(True)

    def dialog(*_args, **_kwargs):
        raise AssertionError('dialog')

    monkeypatch.setattr(ui.QMessageBox, 'warning', dialog)
    monkeypatch.setattr(ui.QMessageBox, 'critical', dialog)
    monkeypatch.setattr(ui.QFileDialog, 'getSaveFileName', dialog)
    window.local_jobs = [ui.LocalJob(Recorder(), None)]
    try:
        window.check_recording_status()
        window.check_recording_status()
        assert stopped == []
        assert window.status_label.text() == 'Local recording stalled'
    finally:
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


def test_local_recording_saves_to_the_settings_folder_and_stops_on_time(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    started, options = [], []

    class Recorder:
        is_running = False
        file_path = None

        def start(self, url, path, _user, _password, extra_options):
            started.append(path)
            options.append(extra_options)
            self.is_running = True
            self.file_path = path

        def stop(self):
            self.is_running = False

    class Dialog:
        def __init__(self, _parent, _channel, _event, save_dir=None):
            assert save_dir == str(tmp_path / 'videos')

        def exec(self):
            return ui.QDialog.DialogCode.Accepted

        def get_duration(self):
            return 1800

        def programme_event(self):
            return None

    monkeypatch.setattr(ui, 'RecordingDurationDialog', Dialog)
    monkeypatch.setattr(ui.QFileDialog, 'getSaveFileName', lambda *_a, **_k: pytest.fail('asked for a file'))
    window.get_backend = lambda: types.SimpleNamespace(stream_url=lambda _c, profile=None: 'http://tv/stream')
    window._with_programme_on_now = lambda _c, then: then(None)
    window.new_local_recorder = Recorder
    window.set_local_recording_dir(str(tmp_path / 'videos'))
    try:
        window.start_local_recording(Channel(uuid='c', name='BBC/News'))
        # The server gives the stream address in the background.
        _wait_until(app, lambda: len(started) == 1, 'the recording')
        path = Path(started[0])
        assert path.parent == tmp_path / 'videos' and path.parent.is_dir()
        assert path.name.startswith('recording_BBC_News_') and path.suffix == '.ts'
        job = window.local_jobs[0]
        assert job.timer.interval() == 1800 * 1000
        job.timer.timeout.emit()
        assert job.recorder.is_running is False
        assert job.timer is None
        assert options == [[]]

        window.set_recording_format('mp4')
        window.set_recording_ffmpeg_options('-b:a 128k -metadata "title=Evening news"')
        window.start_local_recording(Channel(uuid='c', name='BBC/News'))
        _wait_until(app, lambda: len(started) == 2, 'the second recording')
        assert Path(started[1]).suffix == '.mp4'
        assert options[1] == ['-b:a', '128k', '-metadata', 'title=Evening news']
        window.stop_local_recording()

        # Options that do not parse stop before anything starts.
        warnings = []
        monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *a: warnings.append(a[2]))
        window.set_recording_ffmpeg_options('-metadata "title=unclosed')
        window.start_local_recording(Channel(uuid='c', name='BBC/News'))
        assert len(started) == 2 and 'cannot be read' in warnings[0]
    finally:
        window.close()
        app.processEvents()


def test_several_channels_record_to_this_computer_at_once(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    started = []

    class Recorder:
        is_running = False
        file_path = None

        def start(self, url, path, *_rest):
            started.append(url)
            self.is_running = True
            self.file_path = path

        def stop(self):
            self.is_running = False

    class Dialog:
        def __init__(self, *_args, **_kwargs):
            pass

        def exec(self):
            return ui.QDialog.DialogCode.Accepted

        def get_duration(self):
            return 600

        def programme_event(self):
            return None

    monkeypatch.setattr(ui, 'RecordingDurationDialog', Dialog)
    window.get_backend = lambda: types.SimpleNamespace(stream_url=lambda c, profile=None: f'http://tv/{c.uuid}')
    window._with_programme_on_now = lambda _c, then: then(None)
    window.new_local_recorder = Recorder
    window.set_local_recording_dir(str(tmp_path / 'videos'))
    one, two = Channel(uuid='a', name='One'), Channel(uuid='b', name='Two')
    try:
        window.start_local_recording(one)
        _wait_until(app, lambda: len(started) == 1, 'the first recording')
        window.active_channel = lambda: two
        window._sync_record_controls()
        assert window.controls_bar.record_local_action.isEnabled() is True
        window.start_local_recording(two)
        _wait_until(app, lambda: len(started) == 2, 'the second recording')
        assert started == ['http://tv/a', 'http://tv/b']
        assert [job.is_running for job in window.local_jobs] == [True, True]
        assert window.controls_bar.record_local_action.isEnabled() is False

        # The same channel twice would only make a second copy.
        window.start_local_recording(one)
        assert len(started) == 2
        assert 'already recording' in window.status_label.text()

        # Stop ends the active channel's recording; the other keeps going.
        window.stop_local_recording()
        assert [job.is_running for job in window.local_jobs] == [True, False]
        assert window.recording_monitor is not None
        window.local_jobs[0].timer.timeout.emit()
        assert window.local_recording_running() is False
        assert window.recording_monitor is None
    finally:
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


def test_local_recordings_default_to_the_videos_folder(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.config.pop('local_recording_dir', None)
    assert window.local_recording_dir() == ui.default_recording_dir()
    window.close()
    app.processEvents()


def test_recordings_folder_rejects_unwritable_settings_and_persists_selection(monkeypatch, tmp_path):
    from tvhplayer.core.config import ConfigStore

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    warnings = []
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *args: warnings.append(args[2]))
    try:
        assert window.set_local_recording_dir(str(tmp_path))
        dialog = window.show_settings()
        rejected = str(tmp_path / 'read-only')
        monkeypatch.setattr(ui.QFileDialog, 'getExistingDirectory', lambda *_a: rejected)
        monkeypatch.setattr(ui, 'recording_dir_error', lambda folder: 'Read-only filesystem' if folder == rejected else '')
        updates = []
        window.builtin = types.SimpleNamespace(set_recordings_dir=lambda folder: updates.append(folder) or True)
        dialog._choose_folder()
        assert warnings
        assert dialog.folder_edit.text() == str(tmp_path)
        assert window.local_recording_dir() == str(tmp_path)
        assert updates == []
        # Reopen the configuration from disk, rather than checking in-memory data.
        assert ConfigStore(window.config_store.path).load()['local_recording_dir'] == str(tmp_path)
    finally:
        window.builtin = None
        window.close()
        app.processEvents()


def test_server_recordings_retry_failed_folder_updates(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    warnings, calls = [], []
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(ui, 'is_builtin_server', lambda _server: True)
    window.current_server = lambda: {}
    answers = iter([False, True])

    def update(folder):
        calls.append(folder)
        return next(answers)

    try:
        window.set_local_recording_dir(str(tmp_path))
        window.builtin = types.SimpleNamespace(recordings_dir=str(tmp_path), set_recordings_dir=update)
        assert not window.server_recordings_ready()
        assert warnings
        assert window.server_recordings_ready()
        assert calls == [str(tmp_path), str(tmp_path)]
    finally:
        window.builtin = None
        window.close()
        app.processEvents()


def test_settings_folder_change_shows_server_acceptance(monkeypatch, tmp_path):
    from tvhplayer import builtin_supervisor as module

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    supervisor = module.BuiltinSupervisor(tmp_path / 'tvheadend', tmp_path / 'server-config')
    monkeypatch.setattr(supervisor, '_child_alive', lambda: True)
    supervisor._status = 'running'
    accepted = True
    monkeypatch.setattr(module, 'set_recordings_dir', lambda *_a: accepted)
    first, second = tmp_path / 'first', tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    try:
        window.builtin = supervisor
        window.set_local_recording_dir(str(first))
        dialog = window.show_settings()
        monkeypatch.setattr(ui.QFileDialog, 'getExistingDirectory', lambda *_a: str(second))
        accepted = False
        dialog._choose_folder()
        assert dialog.folder_edit.text() == str(second)
        assert window.config_store.load()['local_recording_dir'] == str(second)
        assert supervisor.recordings_dir == str(second)
        assert supervisor.applied_recordings_dir == str(first)
        assert 'has not accepted' in dialog.folder_edit.toolTip()
        accepted = True
        assert supervisor.set_recordings_dir(str(second))
        assert supervisor.applied_recordings_dir == str(second)
        assert dialog.folder_edit.toolTip() == window.local_recording_dir()
    finally:
        window.builtin = None
        window.close()
        app.processEvents()


@pytest.mark.parametrize('stale', ['deleted', 'access_revoked'])
def test_flatpak_stale_saved_folder_is_replaced_before_server_recording(monkeypatch, tmp_path, stale):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    old, replacement = tmp_path / 'old', tmp_path / 'replacement'
    old.mkdir()
    replacement.mkdir()
    monkeypatch.setattr(ui, 'in_flatpak', lambda: True)
    monkeypatch.setattr(ui, 'is_builtin_server', lambda _server: True)
    window.current_server = lambda: {}
    calls, prompts = [], []
    try:
        assert window.set_local_recording_dir(str(old))
        if stale == 'deleted':
            old.rmdir()
        else:
            validate = ui.validate_recording_folder

            def revoked(folder, **kwargs):
                if folder == str(old):
                    raise PermissionError('Portal access was revoked')
                return validate(folder, **kwargs)

            monkeypatch.setattr(ui, 'validate_recording_folder', revoked)

        dialog = window.show_settings()
        assert 'Cannot save recordings here:' in dialog.folder_edit.toolTip()

        class Box(ui.QMessageBox):
            def exec(self):
                prompts.append(self.text())

            def clickedButton(self):
                return self.defaultButton()

        monkeypatch.setattr(ui, 'QMessageBox', Box)
        monkeypatch.setattr(ui.QFileDialog, 'getExistingDirectory', lambda *_a: str(replacement))
        window.builtin = types.SimpleNamespace(set_recordings_dir=lambda folder: calls.append(folder) or True)
        assert window.server_recordings_ready()
        assert prompts and str(old) in prompts[0]
        assert calls and all(folder == str(replacement) for folder in calls)
        assert window.config_store.load()['local_recording_dir'] == str(replacement)
        assert dialog.folder_edit.text() == str(replacement)
        assert dialog.folder_edit.toolTip() == window.local_recording_dir()
        if stale == 'deleted':
            assert not old.exists()
    finally:
        window.builtin = None
        window.close()
        app.processEvents()


def test_flatpak_asks_for_the_recordings_folder_once(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    videos = tmp_path / 'Videos'
    monkeypatch.setattr(ui.QStandardPaths, 'writableLocation', lambda _kind: str(videos))
    monkeypatch.setattr(ui, 'in_flatpak', lambda: True)
    # Without access, the Videos folder is not there; never make it in the sandbox.
    assert ui.default_recording_dir() == ''
    assert not ui.ensure_recording_dir(str(videos))
    assert not videos.exists()

    started, asked, prompts = [], [], []
    chosen = tmp_path / 'portal'
    chosen.mkdir()

    class Recorder:
        is_running = False
        file_path = None

        def start(self, _url, path, *_auth):
            started.append(path)

        def stop(self):
            pass

    class Box(ui.QMessageBox):
        # Choose Folder… is the default button: "click" it without a modal loop.
        def exec(self):
            prompts.append(self.text())

        def clickedButton(self):
            return self.defaultButton()

    class Dialog:
        def __init__(self, _parent, _channel, _event, save_dir=None):
            assert save_dir == str(chosen)

        def exec(self):
            return ui.QDialog.DialogCode.Accepted

        def get_duration(self):
            return 60

        def programme_event(self):
            return None

    monkeypatch.setattr(ui, 'QMessageBox', Box)
    monkeypatch.setattr(ui.QFileDialog, 'getExistingDirectory', lambda *_a: asked.append(1) or str(chosen))
    monkeypatch.setattr(ui, 'RecordingDurationDialog', Dialog)
    window.get_backend = lambda: types.SimpleNamespace(stream_url=lambda _c, profile=None: 'http://tv/stream')
    window._with_programme_on_now = lambda _c, then: then(None)
    window.new_local_recorder = Recorder
    window.config.pop('local_recording_dir', None)
    try:
        assert window.local_recording_dir() == ''
        window.start_local_recording(Channel(uuid='c', name='One'))
        _wait_until(app, lambda: len(started) == 1, 'the first recording')
        window.stop_local_recording()
        window.start_local_recording(Channel(uuid='c', name='One'))
        _wait_until(app, lambda: len(started) == 2, 'the second recording')
        window.stop_local_recording()
        assert len(asked) == 1 and len(prompts) == 1
        assert 'from now on' in prompts[0]
        assert window.config_store.data['local_recording_dir'] == str(chosen)
        assert [Path(path).parent for path in started] == [chosen, chosen]
    finally:
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


def test_conversions_show_in_tasks_and_follow_a_recording(monkeypatch, tmp_path):
    from tvhplayer.core import convert

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    started = []
    monkeypatch.setattr(convert.Conversion, 'start', lambda self: started.append(self) or setattr(self, 'status', convert.CONVERTING))
    monkeypatch.setattr(window, 'conversion_problem', lambda _text: '')
    recording = tmp_path / 'recording_One.ts'
    recording.write_bytes(b'ts data')

    class Recorder:
        is_running = True
        file_path = str(recording)
        started_at = time.time()
        stall_count = 0

        def stop(self):
            self.is_running = False

    window.local_jobs = [ui.LocalJob(Recorder(), None)]
    window.set_converts_after_recording(True)
    window.set_deletes_converted_original(True)
    window.current_server = lambda: None
    try:
        window.show()
        app.processEvents()
        window.stop_local_recording()
        assert len(window.conversions) == 1
        job = window.conversions[0]
        assert job.target == str(tmp_path / 'recording_One_edit.mp4')
        assert job.delete_original is True
        assert job.options == convert.parse_ffmpeg_options(convert.DEFAULT_CONVERT_OPTIONS)
        assert started == [job]

        # A second one waits for the first.
        manual = window.convert_for_editing(str(recording))
        assert manual.delete_original is False and manual.status == convert.WAITING
        assert manual.target == str(tmp_path / 'recording_One_edit_2.mp4')

        panel = window.tasks_pane
        panel.status_combo.setCurrentText('Active')
        panel.refresh(server=False)
        rows = {_task_at(panel, r)['status']: r for r in range(panel.task_list.count())}
        assert 'Converting' in rows and 'Waiting' in rows
        job.progress = 0.42
        panel.refresh(server=False)
        row = next(r for r in range(panel.task_list.count()) if _task_at(panel, r)['status'] == 'Converting')
        assert _task_at(panel, row)['detail'].endswith('42%')
        assert _task_at(panel, row)['line'] == 'Converting, 42% · For editing'
        assert _task_at(panel, row)['progress'] == 0.42
        panel.task_list.setCurrentRow(row)
        assert panel.action_btn.text() == 'Cancel' and panel.action_btn.isEnabled()

        # The first is done: the next one starts and the finish is told.
        job.status = convert.DONE
        window._tick_conversions()
        assert started == [job, manual]
        assert 'Converted recording_One.ts for editing' in window.status_label.text()

        # Cancel from Tasks.
        panel.refresh(server=False)
        row = next(r for r in range(panel.task_list.count()) if _task_at(panel, r)['status'] == 'Converting')
        panel.task_list.setCurrentRow(row)
        menus = []
        monkeypatch.setattr(ui.QMenu, 'exec', lambda menu, *_a: menus.append(menu.actions()))
        panel._show_task_menu(panel.task_list.visualItemRect(panel.task_list.item(row)).center())
        assert menus[0][0].text() == 'Cancel Conversion' and menus[0][0].isEnabled()
        menus[0][0].trigger()
        assert manual._cancelled
        assert 'original is kept' in window.status_label.text()
    finally:
        for job in window.conversions:
            job.status = convert.DONE
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


def test_conversion_is_refused_when_ffmpeg_cannot_encode(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    warnings = []
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *a: warnings.append(a[2]))
    monkeypatch.setattr(window, 'conversion_problem', lambda _text: 'This ffmpeg has no libx264 encoder.')
    try:
        assert window.convert_for_editing(str(tmp_path / 'a.ts')) is None
        assert window.conversions == []
        assert 'no libx264 encoder' in warnings[0] and 'Settings' in warnings[0]
    finally:
        window.close()
        app.processEvents()


def test_quit_asks_while_recording_to_this_computer(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window.builtin = None
    recorder = types.SimpleNamespace(is_running=True, file_path='/tmp/rec_One.ts', stop=lambda: None)
    window.local_jobs = [ui.LocalJob(recorder, types.SimpleNamespace(name='One'))]
    messages = []
    monkeypatch.setattr(
        ui.QMessageBox, 'question',
        lambda _parent, _title, text, *a: messages.append(text) or ui.QMessageBox.StandardButton.No,
    )
    assert window._confirm_quit() is False
    assert 'One (rec_One.ts)' in messages[0]
    recorder.is_running = False
    assert window._confirm_quit() is True
    app.processEvents()


def test_opening_builtin_web_ui_does_not_copy_a_password(monkeypatch, tmp_path):
    # Built-in uses --noacl on loopback, so the web UI needs no login handoff.
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    password = 'secret-secret-secret'
    window.builtin = types.SimpleNamespace(
        is_running=lambda: True, http_port=24111,
        username='tvhplayer', password=password,
        # Closing the window stops the server; an error there aborts the whole run on some systems.
        shut_down=lambda: True,
    )
    opened = []
    monkeypatch.setattr(ui.QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()))
    clipboard = ui.QApplication.clipboard()
    clipboard.setText('keep-me')
    window.open_builtin_web()
    assert opened == ['http://127.0.0.1:24111/']
    assert clipboard.text() == 'keep-me'
    assert password not in window.statusbar.currentMessage()
    assert 'clipboard' not in window.statusbar.currentMessage().lower()
    # The stand-in server has no recordings to ask about; a failed answer opened a real dialog.
    window._confirm_quit = lambda: True
    window.close()
    app.processEvents()


def test_quit_asks_the_builtin_server_even_when_another_is_selected(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    from tvhplayer.core.models import DvrEntry

    window.servers = [
        {'name': 'NAS', 'url': 'http://nas:9981', 'protocol': 'http'},
        {
            'name': 'Built-in Server', 'url': 'http://127.0.0.1:24111', 'protocol': 'htsp',
            'username': 'tvhplayer', 'password': 'secret-secret-secret', 'builtin': True,
        },
    ]
    window.server_combo.blockSignals(True)
    window.server_combo.clear()
    window.server_combo.addItems(['NAS', 'Built-in Server'])
    window.server_combo.setCurrentIndex(0)
    window.server_combo.blockSignals(False)
    window.builtin = types.SimpleNamespace(
        is_running=lambda: True, username='tvhplayer', password='secret-secret-secret',
        stop=lambda: None,
    )

    asked = []

    class _Backend:
        def __init__(self, server):
            asked.append(server)

        def list_dvr_entries(self):
            return [DvrEntry(
                uuid='1', title='News Hour', channel_name='One', start=0, duration=60,
                status='Running', sched_status='recording',
            )]

        def close(self):
            pass

    monkeypatch.setattr(ui, 'create_backend', _Backend)
    messages = []
    monkeypatch.setattr(
        ui.QMessageBox, 'question',
        lambda _parent, _title, text, *a: messages.append(text) or ui.QMessageBox.StandardButton.No,
    )
    assert window._confirm_quit() is False
    _wait_until(app, lambda: bool(messages), 'the question')
    assert [server['name'] for server in asked] == ['Built-in Server']
    assert asked[0]['protocol'] == 'http'
    assert 'News Hour' in messages[0]
    app.processEvents()


def test_status_is_repeated_on_the_picture_only_while_a_channel_shows(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    from tvhplayer.core.models import Channel

    shown = []
    monkeypatch.setattr(window.player, 'show_message', lambda text, duration_ms=3000: shown.append(text))

    window._playback_active = False
    window.on_volume_changed(30)
    assert shown == []

    window._playback_channel = Channel(uuid='c1', name='News One', number=5)
    window._on_playback_started()
    assert shown == ['5  News One']

    window.on_volume_changed(40)
    window.toggle_mute()
    window.toggle_mute()
    assert shown[1:] == ['Volume 40', 'Muted', 'Sound on']
    app.processEvents()


def test_channel_list_reloads_at_most_every_30_seconds_during_a_playlist_check(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        reloads = []
        server = {'name': 'Built-in Server', 'url': 'http://127.0.0.1:1', 'builtin': True}
        monkeypatch.setattr(window, 'is_current_server', lambda candidate: candidate is server)
        monkeypatch.setattr(window, 'current_server', lambda: server)
        # The reload keeps the selected row and scroll place.
        monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: keep_place and reloads.append(server))
        clock = [1000.0]
        monkeypatch.setattr(ui.time, 'monotonic', lambda: clock[0])

        window.playlist_channels_changed(server)
        window._channel_reload_timer.timeout.emit()
        window._channel_reload_timer.stop()
        assert reloads == [server]

        clock[0] += 10
        window.playlist_channels_changed(server)
        assert window._channel_reload_timer.remainingTime() > 19000
        window.playlist_channels_changed(server)
        window.playlist_channels_changed({'url': 'http://other'})
        window._channel_reload_timer.stop()
        assert reloads == [server]
    finally:
        window.close()


def test_channel_list_reloads_at_once_when_an_import_adds_channels(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        reloads = []
        server = {'name': 'Built-in Server', 'url': 'http://127.0.0.1:1', 'builtin': True}
        monkeypatch.setattr(window, 'is_current_server', lambda candidate: candidate is server)
        monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: keep_place and reloads.append(server))
        clock = [1000.0]
        monkeypatch.setattr(ui.time, 'monotonic', lambda: clock[0])
        # The list loaded a moment ago, and a check reload is already waiting.
        window._last_channel_reload = clock[0]
        clock[0] += 5
        window.playlist_channels_changed(server)
        assert window._channel_reload_timer.isActive()

        window.playlist_channels_changed(server, added=True)
        assert reloads == [server]
        assert not window._channel_reload_timer.isActive()
        window.playlist_channels_changed({'url': 'http://other'}, added=True)
        assert reloads == [server]
    finally:
        window.close()


def test_reload_channel_list_reads_the_channels_again_in_place(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        reloads = []
        monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: reloads.append(keep_place))
        action = window.reload_channels_action
        assert action.shortcut().toString() == 'F5'
        assert action in window.menuBar().actions()[1].menu().actions()
        action.trigger()
        assert reloads == [True]
    finally:
        window.close()


def test_spinner_sits_above_the_video_and_shows_the_server_status(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import Channel, SubscriptionStatus
    from tvhplayer.core.playback_status import RETRYING, STARTING, WAITING

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        spinner = window.playback_spinner
        assert not spinner.testAttribute(ui.Qt.WidgetAttribute.WA_NativeWindow)
        assert not window.player_container.testAttribute(ui.Qt.WidgetAttribute.WA_NativeWindow)

        states = iter(['Testing', 'Bad', 'Testing'])

        class FakeBackend:
            def get_subscriptions(self):
                state = next(states, 'Testing')
                return [SubscriptionStatus(channel='TBN', title='HTTP', state=state, start=1, raw={'in': 0})]

            def close(self):
                pass

        monkeypatch.setattr(ui, 'create_backend', lambda _server: FakeBackend())
        monkeypatch.setattr(window, 'current_server', lambda: {'url': 'http://127.0.0.1:1'})
        window._playback_channel = Channel.from_raw({'name': 'TBN', 'uuid': 'u1'})
        window._show_playback_wait()
        assert spinner._caption == STARTING
        captions = []
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and RETRYING not in captions:
            app.processEvents()
            if not captions or captions[-1] != spinner._caption:
                captions.append(spinner._caption)
            time.sleep(0.02)
        assert [text for text in captions if text != STARTING][:2] == [WAITING, RETRYING]
        assert window.status_label.text() == f'TBN: {RETRYING}'

        window._on_playback_started()
        assert window._start_watch is None
    finally:
        window.close()


def test_playlists_are_not_refreshed_when_the_builtin_server_starts(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        # The server keeps the channels; only the user's Refresh fetches the playlist again.
        started = []
        monkeypatch.setattr(ui, 'PlaylistJob', lambda *args, **kwargs: started.append(args))
        monkeypatch.setattr(window, 'playlist_sources', lambda: [ui.PlaylistSource('eng', 'http://x/eng.m3u', 'builtin')])
        monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: None)
        monkeypatch.setattr(window, '_load_guides_after_start', lambda _server: None)
        window._on_builtin_ready(23702, 42918)
        assert started == []
    finally:
        window.close()


def _fake_playlist_jobs(monkeypatch, ui, window):
    """Playlist jobs that run until the test ends them; returns those created."""
    from PyQt6.QtCore import QObject, pyqtSignal

    created = []

    class Job(QObject):
        done = total = 0
        activity = staticmethod(lambda: 'updating…')

        SYNC, REMOVE, CHECK, SHOW = 'add', 'remove', 'check', 'show'
        finished = pyqtSignal(str, object)
        failed = pyqtSignal(str)

        def __init__(self, host, source, server, action='add', parent=None):
            super().__init__(parent)
            self.host, self.source, self.server, self.action = host, source, server, action
            self.running = self.disposed = False
            created.append(self)

        def start(self):
            assert self.host.claim_playlist(self.source)
            self.running = True

        def is_running(self):
            return self.running

        def is_writing(self):
            return self.running

        def cancel(self):
            pass

        def shutdown(self, _timeout_ms):
            return True

        def dispose(self):
            self.disposed = True

        def end(self):
            self.running = False
            self.host.release_playlist(self.source)
            self.finished.emit('done', [])

    monkeypatch.setattr(ui, 'PlaylistJob', Job)
    monkeypatch.setattr(window, 'save_config', lambda: None)
    monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: None)
    window.servers = [{'name': 'A', 'url': 'http://a:9981'}, {'name': 'B', 'url': 'http://b:9981'}]
    window.config['playlists'] = [
        ui.PlaylistSource(name, f'http://x/{name}.m3u', server).to_dict()
        for name, server in (('one', 'http://a:9981'), ('two', 'http://a:9981'), ('three', 'http://b:9981'))
    ]
    return created


def _run_queued(app):
    for _ in range(3):
        app.processEvents()


def test_check_now_checks_one_playlist_per_server_at_a_time(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        _fake_playlist_jobs(monkeypatch, ui, window)
        one, two, three = window.check_playlist_channels()
        assert (one.running, two.running, three.running) == (True, False, True)
        assert window.playlist_checks() == [one, two, three]
        one.end()
        _run_queued(app)
        assert two.running
        # An ended job is let go.
        assert one.disposed and window.playlist_checks() == [two, three]
        two.end()
        three.end()
        _run_queued(app)
        assert window.playlist_checks() == []
    finally:
        window.close()


def test_turning_hiding_off_shows_a_busy_playlist_once_it_is_free(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        created = _fake_playlist_jobs(monkeypatch, ui, window)
        check = window.check_playlist_channels()[0]
        window.set_hides_dead_channels(False)
        # One and three are being checked.
        shows = [job for job in created if job.action == ui.PlaylistJob.SHOW]
        assert [job.running for job in shows] == [False, True, False]
        # Asked again, the waiting one is not doubled.
        window.set_hides_dead_channels(True)
        window.set_hides_dead_channels(False)
        shows = [job for job in created if job.action == ui.PlaylistJob.SHOW and not job.disposed]
        waiting = [job for job in shows if not job.running]
        assert [job.source.name for job in waiting] == ['one', 'three']
        check.end()
        _run_queued(app)
        assert [job.running for job in waiting] == [True, False]
    finally:
        window.close()


def test_turning_hiding_back_on_drops_the_waiting_show(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        created = _fake_playlist_jobs(monkeypatch, ui, window)
        check = window.check_playlist_channels()[0]
        window.set_hides_dead_channels(False)
        waiting = [job for job in created if job.action == ui.PlaylistJob.SHOW and not job.running]
        window.set_hides_dead_channels(True)
        assert waiting[0].disposed
        check.end()
        _run_queued(app)
        assert not waiting[0].running
    finally:
        window.close()


def test_last_channel_plays_at_start_when_asked(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        played = []
        monkeypatch.setattr(window, 'save_config', lambda: None)
        news, sport = Channel(uuid='u1', name='News'), Channel(uuid='u2', name='Sport')
        window._channels = [news, sport]
        window._channels_server = 'builtin'
        window._remember_channel(sport)
        assert window.config['last_channel'] == {'server': 'builtin', 'key': 'u2', 'name': 'Sport'}

        monkeypatch.setattr(window, 'play_channel_by_data', played.append)
        window._playback_channel = None
        window._play_last_channel('http://other')
        assert played == []
        window._play_last_channel('builtin')
        assert played == [sport]

        window.set_plays_on_start(True)
        assert window.plays_on_start()

        from tvhplayer.core.player import HARDWARE_DECODING_DEFAULT

        assert window.hardware_decoding() == HARDWARE_DECODING_DEFAULT
        assert window.player.hardware_decoding == HARDWARE_DECODING_DEFAULT
        other = 'no' if HARDWARE_DECODING_DEFAULT == 'auto-safe' else 'auto-safe'
        window.set_hardware_decoding(other)
        assert window.config['hardware_decoding'] == other
        assert window.player.hardware_decoding == other

        assert not window.starts_channels_fast()
        assert window.player.fast_start is False
        window.set_starts_channels_fast(True)
        assert window.config['fast_channel_start'] is True
        assert window.player.fast_start is True

        window.set_uses_live_resize(True)
        assert window.uses_live_resize()
        assert window.config['live_resize'] is True
        assert window.splitter.opaqueResize() is True
        window.set_uses_live_resize(False)
        assert window.splitter.opaqueResize() is False

        # Settings and View > Channel List share the logos option.
        window.set_shows_channel_logos(False)
        assert not window.shows_channel_logos()
        assert not window._channel_option_actions['logos'].isChecked()
        assert window.config['channel_list']['logos'] is False
        window._channel_option_actions['logos'].setChecked(True)
        assert window.shows_channel_logos()
    finally:
        window.close()


def _channel_list_window(monkeypatch, tmp_path, backend):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    window.get_backend = lambda: backend
    window._open_channel_backend = lambda server: backend
    window.servers = [{'name': 'local', 'url': 'http://127.0.0.1:9981', 'protocol': 'http'}]
    window.server_combo.blockSignals(True)
    window.server_combo.addItem('local')
    window.server_combo.setCurrentIndex(0)
    window.server_combo.blockSignals(False)
    window.logo_loader = ui.LogoLoader(window, cache_dir=tmp_path / 'cache')
    window.logo_loader.loaded.connect(window._on_logo_loaded)
    monkeypatch.undo()
    return app, ui, window


class _ExtrasBackend:
    def __init__(self, now):
        from tvhplayer.core.channel_info import NowNext
        from tvhplayer.core.models import Channel, ChannelTag, EpgEvent

        self.news = Channel(uuid='news', name='News', number=1, tag_ids=['t-news'],
                               raw={'icon_public_url': 'imagecache/1'})
        self.sport = Channel(uuid='sport', name='Sport', number=2, tag_ids=['t-hd'])
        self.off = Channel(uuid='off', name='Off', number=3, enabled=False)
        self.tags = [ChannelTag(uuid='t-news', name='News'), ChannelTag(uuid='t-hd', name='HDTV')]
        headline = EpgEvent(start=now - 600, stop=now + 600, title='Headlines', channel_uuid='news', event_id=1)
        weather = EpgEvent(start=now + 600, stop=now + 1200, title='Weather', channel_uuid='news', event_id=2)
        self.now_next = {'news': NowNext(headline, weather)}
        self.now_next_calls = 0
        self.service_calls = 0
        self.image_requests = []

    def get_channels(self):
        return [self.news, self.sport, self.off]

    def list_channel_tags(self):
        return self.tags

    def list_channel_services(self):
        self.service_calls += 1
        return [{'channel': ['news'], 'dvb_servicetype': 2, 'encrypted': True}]

    def get_now_next(self, channels):
        self.now_next_calls += 1
        return self.now_next

    def image_url(self, reference):
        self.image_requests.append(reference)
        return f'http://127.0.0.1:9981/{reference}'

    def stream_url(self, channel, profile=None):
        return f'http://tv.example/stream/{channel.uuid}'


def _hold_logo_timer(window):
    """Logos are asked for only when the test emits the timer, however slow the machine."""
    window._visible_logo_timer.setInterval(3_600_000)


def test_logos_load_for_the_rows_on_screen(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    backend = _ExtrasBackend(int(time.time()))
    requested = []
    app, ui, window = _channel_list_window(monkeypatch, tmp_path, backend)
    window.logo_loader.request = lambda server, reference, url: requested.append(reference)
    _hold_logo_timer(window)
    try:
        window.channel_options['logos'] = True
        window._channels = [
            Channel(uuid=f'c{n}', name=f'Channel {n:04d}', number=n + 1, raw={'icon_public_url': f'imagecache/{n}'})
            for n in range(2000)
        ]
        window.resize(800, 600)
        window.show()
        window._show_channel_list()
        window._fill_channel_rows()
        app.processEvents()
        table = window.channel_list
        assert table.rowCount() == 2000
        assert requested == []
        window._visible_logo_timer.timeout.emit()
        # The rows on screen and a screenful either side, not all 2000.
        assert 'imagecache/0' in requested
        assert 0 < len(requested) < 300
        assert 'imagecache/1999' not in requested

        table.verticalScrollBar().setValue(table.verticalScrollBar().maximum())
        app.processEvents()
        window._visible_logo_timer.timeout.emit()
        assert 'imagecache/1999' in requested
        assert len(requested) < 600
    finally:
        window.close()


def test_channel_list_columns_and_options_are_user_settings(monkeypatch, tmp_path):
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PyQt6.QtGui import QColor, QPixmap

    from tvhplayer.channel_view import PROGRESS_ROLE, logo_image
    from tvhplayer.core.models import DvrEntry

    now = int(time.time())
    backend = _ExtrasBackend(now)
    requested = []
    app, ui, window = _channel_list_window(monkeypatch, tmp_path, backend)
    # The loader finds the address itself, in the background; here at once.
    window.logo_loader.request = lambda server, reference, url: requested.append(
        (reference, url() if callable(url) else url))
    _hold_logo_timer(window)
    try:
        table = window.channel_list
        header = table.horizontalHeader()
        window.fetch_channels()
        _wait_for_channels(app, window)
        assert header.textElideMode() == ui.Qt.TextElideMode.ElideRight

        # Defaults: name, now, and status show; disabled channels are left out.
        assert [_cell(table, row, ui.COL_NAME).text() for row in range(table.rowCount())] == ['News', 'Sport']
        assert not header.isSectionHidden(ui.COL_NOW)
        assert header.isSectionHidden(ui.COL_NUMBER)
        assert header.isSectionHidden(ui.COL_NEXT) and header.isSectionHidden(ui.COL_TYPE)
        news_row = _channel_row(table, 'News')
        now_item = _cell(table, news_row, ui.COL_NOW)
        assert now_item.text() == 'Headlines'
        assert 'min left' in now_item.toolTip()
        assert abs(now_item.data(PROGRESS_ROLE) - 0.5) < 0.01
        assert _cell(table, news_row, ui.COL_NEXT).text().endswith('Weather')
        assert 'Now: Headlines.' in _cell(table, news_row, ui.COL_NAME).data(Qt.ItemDataRole.AccessibleDescriptionRole)
        assert backend.service_calls == 0
        # Logos are asked for once the rows are on screen, not while the list fills.
        # A slow machine gets here after the logo timer's own interval has passed.
        time.sleep(0.2)
        app.processEvents()
        assert requested == []
        window._visible_logo_timer.timeout.emit()
        assert requested == [('imagecache/1', 'http://127.0.0.1:9981/imagecache/1')]

        # A logo that arrives later is drawn next to the name.
        image = QPixmap(80, 40)
        image.fill(Qt.GlobalColor.red)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, 'PNG')
        window._on_logo_loaded('imagecache/1', logo_image(bytes(data)))
        window._logo_timer.timeout.emit()
        icon = _cell(table, news_row, ui.COL_NAME).icon().pixmap(80, 40).toImage()
        assert icon.pixelColor(icon.width() // 2, icon.height() // 2) == QColor(Qt.GlobalColor.red)

        # Columns: the menu shows and hides them, and the choice is saved.
        window._channel_column_actions['type'].setChecked(True)
        assert not header.isSectionHidden(ui.COL_TYPE)
        assert backend.service_calls == 1
        assert _cell(table, _channel_row(table, 'News'), ui.COL_TYPE).text() == 'Radio, Encrypted'
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_TYPE).text() == 'HD'
        window._channel_column_actions['now'].setChecked(False)
        assert header.isSectionHidden(ui.COL_NOW)
        saved = window.config_store.load()['channel_list']
        assert saved['columns']['type'] is True and saved['columns']['now'] is False

        # Dragging a column saves the new order.
        header.moveSection(header.visualIndex(ui.COL_STATUS), 0)
        assert window.config_store.load()['channel_list']['order'][0] == 'status'

        # Options: progress bar, disabled channels, and the group filter.
        window._channel_option_actions['now_progress'].setChecked(False)
        assert _cell(table, _channel_row(table, 'News'), ui.COL_NOW).data(PROGRESS_ROLE) is None
        window._channel_option_actions['hide_disabled'].setChecked(False)
        assert _channel_row(table, 'Off') >= 0
        assert window.tag_row.isVisibleTo(window)
        window.tag_combo.setCurrentIndex(window.tag_combo.findData('t-hd'))
        visible = [_cell(table, row, ui.COL_NAME).text() for row in range(table.rowCount())]
        assert visible == ['Sport']
        assert window.config_store.load()['channel_list']['tag'] == 't-hd'
        window._channel_option_actions['tag_filter'].setChecked(False)
        assert not window.tag_row.isVisibleTo(window)
        assert table.rowCount() == 3

        # Recording marks come from the tasks pane's DVR read.
        entry = DvrEntry(uuid='r', title='T', channel_name='Sport', start=now, duration=60,
                         sched_status='recording', raw={'channel': 'sport'})
        window.channel_recordings_changed([entry])
        sport_row = _channel_row(table, 'Sport')
        assert _cell(table, sport_row, ui.COL_STATUS).text() == 'Recording'
        window.play_channel_by_data(backend.sport)
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_STATUS).text() == 'Playing, Recording'
        window._channel_option_actions['recording_status'].setChecked(False)
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_STATUS).text() == 'Playing'

        # Row size: the menu and the zoom steps change it, stopping at the ends, and it is saved.
        comfortable = table.rowHeight(0)
        window._channel_density_actions['spacious'].trigger()
        assert table.rowHeight(0) > comfortable
        assert window.config_store.load()['channel_list']['density'] == 'spacious'
        table.density_step.emit(1)
        assert window.channel_options['density'] == 'spacious'
        table.density_step.emit(-1)
        table.density_step.emit(-1)
        assert window.channel_options['density'] == 'compact'
        assert window._channel_density_actions['compact'].isChecked()
        assert table.rowHeight(0) < comfortable
        # A key bound twice is ambiguous and does nothing.
        from PyQt6.QtGui import QAction
        from PyQt6.QtTest import QTest
        keys = [key.toString() for action in window.findChildren(QAction) for key in action.shortcuts()]
        assert sorted({key for key in keys if keys.count(key) > 1}) == []
        window.show()
        window.activateWindow()
        assert QTest.qWaitForWindowActive(window)
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        assert window.channel_options['density'] == 'comfortable'
        QTest.keyClick(table, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        assert window.channel_options['density'] == 'compact'
        window._channel_option_actions['stripes'].setChecked(True)
        assert table.alternatingRowColors()
        window._channel_option_actions['two_line'].setChecked(True)
        assert window._channel_delegate.two_line
        assert window.config_store.load()['channel_list']['two_line'] is True

        # Reset brings the defaults back.
        window._reset_channel_list_layout()
        assert window._channel_density_actions['comfortable'].isChecked()
        assert header.isHidden() and not window._channel_option_actions['table'].isChecked()
        window._channel_option_actions['table'].setChecked(True)
        assert table.rowHeight(0) == comfortable
        assert not table.alternatingRowColors() and not window._channel_delegate.two_line
        assert header.visualIndex(ui.COL_NUMBER) == 0
        assert not header.isSectionHidden(ui.COL_NOW) and header.isSectionHidden(ui.COL_TYPE)
        assert _channel_row(table, 'Off') < 0
        assert window._channel_option_actions['tag_filter'].isChecked()
        assert window.config_store.load()['channel_list']['tag'] == ''
    finally:
        window.close()
        app.processEvents()


def test_channel_list_columns_can_be_resized(monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QHeaderView

    backend = _ExtrasBackend(int(time.time()))
    app, ui, window = _channel_list_window(monkeypatch, tmp_path, backend)
    window.logo_loader.request = lambda *args: None
    try:
        table = window.channel_list
        header = table.horizontalHeader()
        table.resize(600, 400)
        window.fetch_channels()
        _wait_for_channels(app, window)
        window._fit_channel_columns(measure=True)
        for column in range(header.count()):
            assert header.sectionResizeMode(column) == QHeaderView.ResizeMode.Interactive

        # Untouched columns fill the list: name and now share what number and status leave.
        shown = [c for c in range(header.count()) if not header.isSectionHidden(c)]
        assert sum(header.sectionSize(c) for c in shown) >= table.viewport().width() - 1

        # A dragged width is kept and saved; now takes up the difference.
        before_now = header.sectionSize(ui.COL_NOW)
        header.resizeSection(ui.COL_NAME, header.sectionSize(ui.COL_NAME) - 40)
        assert header.sectionSize(ui.COL_NOW) == before_now + 40
        name_width = header.sectionSize(ui.COL_NAME)
        window._channel_width_save_timer.timeout.emit()
        assert window.config_store.load()['channel_list']['widths'] == {'name': name_width}

        # A wider pane goes to the columns the user has not sized.
        window.show()
        app.processEvents()
        now_width = header.sectionSize(ui.COL_NOW)
        window.splitter.moveSplitter(window.splitter.sizes()[0] + 150, 1)
        app.processEvents()
        assert table.viewport().width() > 0
        assert header.sectionSize(ui.COL_NAME) == name_width
        assert header.sectionSize(ui.COL_NOW) > now_width

        # With every column dragged, the last one runs on to the list's edge, so a
        # selected row does too, without saving the extra as its width.
        header.resizeSection(ui.COL_NOW, 120)
        shown = sorted((c for c in range(header.count()) if not header.isSectionHidden(c)),
                       key=header.visualIndex)
        last = shown[-1]
        last_width = window.channel_options['widths'].get(ui.COLUMN_KEYS[last])
        if last_width is None:
            header.resizeSection(last, 60)
            last_width = 60
        window._fit_channel_columns()
        assert sum(header.sectionSize(c) for c in shown) == table.viewport().width()
        assert window.channel_options['widths'][ui.COLUMN_KEYS[last]] == last_width
        # A wider pane and back again: the extra follows the pane and does not pile up.
        widths = [header.sectionSize(c) for c in shown]
        start = window.splitter.sizes()[0]
        window.splitter.moveSplitter(start + 80, 1)
        app.processEvents()
        assert sum(header.sectionSize(c) for c in shown) == table.viewport().width()
        # Back to where it was: a small screen can stop the move short of 80.
        window.splitter.moveSplitter(start, 1)
        app.processEvents()
        assert [header.sectionSize(c) for c in shown] == widths

        # Reset forgets the widths.
        window._reset_channel_list_layout()
        assert window.config_store.load()['channel_list']['widths'] == {}
    finally:
        window.close()
        app.processEvents()


class _GuidePointerBackend:
    """HTSP channels whose event pointers can be days old, as Tvheadend sends them
    when no newer programme arrived, and a live grid of what is really on now."""

    from tvhplayer.core.backend import TvhBackend as _Base

    get_now_next = _Base.get_now_next
    get_now_next_live = _Base.get_now_next_live

    def __init__(self, now, gate=None):
        from tvhplayer.core.models import Channel, EpgEvent

        days = 2 * 24 * 3600
        self.gate = gate
        self.news = Channel(uuid='news', name='News', number=1, raw={'eventId': 1, 'nextEventId': 2})
        self.sport = Channel(uuid='sport', name='Sport', number=2, raw={'eventId': 3, 'nextEventId': 4})
        self.events = {
            # Ended two days ago; the server has nothing newer for News.
            1: EpgEvent(start=now - days - 600, stop=now - days, title='Old news', channel_uuid='news',
                        event_id=1, next_event_id=2),
            2: EpgEvent(start=now - days, stop=now - days + 600, title='Old weather', channel_uuid='news',
                        event_id=2),
            3: EpgEvent(start=now - 60, stop=now + 3600, title='Match', channel_uuid='sport',
                        event_id=3, next_event_id=4),
            4: EpgEvent(start=now + 3600, stop=now + 7200, title='Highlights', channel_uuid='sport',
                        event_id=4),
        }
        self.live_reads = 0

    def get_channels(self):
        return [self.news, self.sport]

    def list_channel_tags(self):
        return []

    def query_epg(self, query):
        assert query.mode == 'now'
        self.live_reads += 1
        if self.gate is not None:
            assert self.gate.wait(5), 'the test never let the guide answer'
        return [self.events[3]]

    def load_events(self, ids):
        return [self.events[i] for i in ids if i in self.events]

    def close(self):
        pass


def _guide_pointer_window(monkeypatch, tmp_path, backend):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path, prepare=lambda _ui: None)
    window._open_channel_backend = lambda _server: backend
    window.servers = [{'name': 'TVH', 'url': 'http://127.0.0.1:9981', 'protocol': 'http'}]
    window.server_combo.blockSignals(True)
    window.server_combo.addItem('TVH')
    window.server_combo.setCurrentIndex(0)
    window.server_combo.blockSignals(False)
    window.logo_loader.request = lambda *args: None
    return app, ui, window


def test_first_channel_load_does_not_show_programmes_that_ended_days_ago(monkeypatch, tmp_path):
    backend = _GuidePointerBackend(int(time.time()))
    app, ui, window = _guide_pointer_window(monkeypatch, tmp_path, backend)
    try:
        window.fetch_channels()
        _wait_for_channels(app, window)
        _wait_for_now_next(app, window)
        table = window.channel_list
        news = _channel_row(table, 'News')
        sport = _channel_row(table, 'Sport')
        # Nothing is on News now; a programme from two days ago is not "next".
        assert _cell(table, news, ui.COL_NOW).text() == 'No EPG'
        assert _cell(table, news, ui.COL_NEXT).text() == ''
        assert _cell(table, sport, ui.COL_NOW).text() == 'Match'
        assert _cell(table, sport, ui.COL_NEXT).text().endswith('Highlights')
    finally:
        window.close()
        app.processEvents()


def test_channels_show_before_now_and_next_arrive(monkeypatch, tmp_path):
    import threading

    gate = threading.Event()
    backend = _GuidePointerBackend(int(time.time()), gate)
    app, ui, window = _guide_pointer_window(monkeypatch, tmp_path, backend)
    try:
        window.fetch_channels()
        _wait_for_channels(app, window)
        # The guide has not answered, and the list is already there.
        assert window.channel_stack.currentWidget() is window.channel_list
        table = window.channel_list
        assert _channel_row(table, 'Sport') >= 0
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_NOW).text() == ''
        gate.set()
        _wait_for_now_next(app, window)
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_NOW).text() == 'Match'
        assert backend.live_reads == 1
    finally:
        gate.set()
        window.close()
        app.processEvents()


@pytest.mark.parametrize('enabled_before_load', [True, False])
def test_programme_under_channel_name_without_now_or_next_columns(monkeypatch, tmp_path, enabled_before_load):
    from tvhplayer.channel_view import SUBTITLE_ROLE
    from tvhplayer.core.channel_info import NowNext
    from tvhplayer.core.models import EpgEvent

    now = int(time.time())
    backend = _ExtrasBackend(now)
    app, ui, window = _channel_list_window(monkeypatch, tmp_path, backend)
    window.logo_loader.request = lambda *args: None
    try:
        window._channel_column_actions['now'].setChecked(False)
        window._channel_option_actions['two_line'].setChecked(enabled_before_load)
        window.fetch_channels()
        _wait_for_channels(app, window)
        _wait_for_now_next(app, window)
        if not enabled_before_load:
            assert backend.now_next_calls == 0
            window._channel_option_actions['two_line'].setChecked(True)
            _wait_for_now_next(app, window)

        table = window.channel_list
        assert table.isColumnHidden(ui.COL_NOW)
        assert table.isColumnHidden(ui.COL_NEXT)
        assert window._channel_delegate.two_line
        assert backend.now_next_calls == 1
        news_row = _channel_row(table, 'News')
        assert _cell(table, news_row, ui.COL_NAME).data(SUBTITLE_ROLE) == 'Headlines'

        # Programme changes still refresh when only the subtitle needs them.
        backend.now_next['news'].now.stop = now - 1
        backend.now_next = {'news': NowNext(EpgEvent(
            start=now - 1, stop=now + 1200, title='Weather', channel_uuid='news', event_id=2
        ), None)}
        window._now_next_fetched -= 61
        window._tick_now_next()
        _wait_for_now_next(app, window)
        assert backend.now_next_calls == 2
        assert _cell(table, news_row, ui.COL_NAME).data(SUBTITLE_ROLE) == 'Weather'

        window._channel_option_actions['two_line'].setChecked(False)
        window._now_next_fetched -= 700
        window._tick_now_next()
        _wait_for_now_next(app, window)
        assert backend.now_next_calls == 2
    finally:
        window.close()
        app.processEvents()


def test_now_next_is_fetched_again_when_a_programme_ends(monkeypatch, tmp_path):
    now = int(time.time())
    backend = _ExtrasBackend(now)
    app, ui, window = _channel_list_window(monkeypatch, tmp_path, backend)
    window.logo_loader.request = lambda *args: None
    try:
        window.fetch_channels()
        _wait_for_channels(app, window)
        assert backend.now_next_calls == 1
        window._tick_now_next()
        assert backend.now_next_calls == 1
        backend.now_next['news'].now.stop = now - 1
        window._now_next_fetched -= 61
        window._tick_now_next()
        # Fetched in the background: a tick never waits for the server.
        _wait_for_now_next(app, window)
        assert backend.now_next_calls == 2
        news_row = _channel_row(window.channel_list, 'News')
        assert _cell(window.channel_list, news_row, ui.COL_NOW).text() == ''
        assert _cell(window.channel_list, news_row, ui.COL_NEXT).text().endswith('Weather')

        # A channel that had no programme gets one, and one that drops out of the guide is cleared.
        from tvhplayer.core.channel_info import NowNext
        from tvhplayer.core.models import EpgEvent
        match = EpgEvent(start=now - 60, stop=now + 3600, title='Match', channel_uuid='sport', event_id=3)
        backend.now_next = {'sport': NowNext(match, None)}
        window._now_next_fetched -= 700
        window._tick_now_next()
        _wait_for_now_next(app, window)
        assert backend.now_next_calls == 3
        table = window.channel_list
        assert _cell(table, _channel_row(table, 'Sport'), ui.COL_NOW).text() == 'Match'
        news_row = _channel_row(table, 'News')
        assert _cell(table, news_row, ui.COL_NEXT).text() == ''
        assert _cell(table, news_row, ui.COL_NEXT).toolTip() == ''
    finally:
        window.close()
        app.processEvents()


def test_record_dialog_offers_the_programme_on_now(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import Channel, EpgEvent

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.close()
    now = int(time.time())
    event = EpgEvent(start=now - 600, stop=now + 1800, title='Newsday', event_id=42)
    dialog = ui.RecordingDurationDialog(channel=Channel(uuid='c', name='BBC News'), event=event)
    try:
        assert dialog.windowTitle() == "Record on Server"
        assert list(dialog.preset_buttons) == ['prog', '30', '60', '120', '240', 'custom']
        assert dialog.preset_buttons['prog'].isChecked()
        assert dialog.programme_event() is event
        assert 1790 <= dialog.get_duration() <= 1800
        assert "stops when Newsday ends" in dialog.summary_label.text()
        assert dialog.custom_row.isHidden()

        dialog.preset_buttons['120'].setChecked(True)
        assert dialog.programme_event() is None
        assert dialog.get_duration() == 7200
        assert "2 h" in dialog.summary_label.text()

        dialog.preset_buttons['custom'].setChecked(True)
        assert not dialog.custom_row.isHidden()
        assert dialog.custom_spin.text() == "1 h 30 min"
        dialog.more_btn.click()
        assert dialog.get_duration() == 105 * 60
        dialog.less_btn.click()
        dialog.less_btn.click()
        assert dialog.custom_spin.text() == "1 h 15 min"
        dialog.set_duration(0, 30)
        assert dialog.preset_buttons['30'].isChecked()
    finally:
        dialog.close()

    # Without guide data, or once the programme is over, there is nothing to offer.
    ended = EpgEvent(start=now - 3600, stop=now - 60, title='Old', event_id=7)
    for given in (None, ended):
        dialog = ui.RecordingDurationDialog(event=given)
        assert 'prog' not in dialog.preset_buttons
        assert dialog.preset_buttons['60'].isChecked()
        assert dialog.get_duration() == 3600
        dialog.close()
    app.processEvents()


def test_player_bar_play_stop_and_record_controls(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import Channel, DvrEntry

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)

    class FakeRecorder:
        is_running = False
        file_path = ''

        def stop(self):
            self.is_running = False

    try:
        window.show()
        app.processEvents()
        bar = window.controls_bar
        assert window.play_btn.accessibleName() == "Play"

        played = []
        stopped = []
        window.play_channel_by_data = lambda channel: played.append(channel)
        real_stop = window.stop_playback
        window.stop_playback = lambda: (stopped.append(True), real_stop())
        window.play_btn.click()
        assert played and not stopped

        window._show_playback_wait()
        assert window.play_btn.accessibleName() == "Stop"
        window._on_playback_started()
        assert window.play_btn.accessibleName() == "Stop"
        window.play_btn.click()
        assert stopped == [True]
        assert window.play_btn.accessibleName() == "Play"

        recorder = FakeRecorder()
        channel = Channel(uuid='c', name='BBC News')
        window.local_jobs = [ui.LocalJob(recorder, channel)]
        window.active_channel = lambda: channel
        recording = DvrEntry(
            uuid='r', title='Newsday', channel_name='BBC News', raw={'channel': 'c'},
            start=int(time.time()) - 60, duration=600, status='Running', sched_status='recording',
        )
        assert recording.category() == 'recording'

        # Recording on the server: the red pill stops it straight away.
        window.channel_recordings_changed([recording])
        assert not window.record_btn.isVisible()
        assert window.stop_record_btn.isVisible()
        assert bar.record_server_action.isEnabled() is False
        assert bar.record_local_action.isEnabled() is True
        calls = []
        window.stop_recording = lambda: calls.append('server')
        window.stop_local_recording = lambda: calls.append('local')
        window.stop_record_btn.click()
        assert calls == ['server']

        # Both kinds: Stop asks which, and the menu can stop both.
        recorder.is_running = True
        window._sync_record_controls()
        assert bar.record_local_action.isEnabled() is False
        assert "BBC News" in bar._stop_detail.text()
        window.stop_record_btn.click()
        app.processEvents()
        assert bar.stop_menu.isVisible()
        bar.stop_menu.hide()
        assert calls == ['server']
        bar.stop_both_action.trigger()
        assert calls == ['server', 'server', 'local']

        # Another channel: its own Record button, the recordings stay in Tasks.
        other = Channel(uuid='o', name='Other')
        window.active_channel = lambda: other
        window._sync_record_controls()
        assert window.record_btn.isVisible()
        assert not window.stop_record_btn.isVisible()
        assert bar.record_server_action.isEnabled() is True
        assert bar.record_local_action.isEnabled() is True
        window.active_channel = lambda: channel

        # Only this computer: Stop ends the local recording.
        window.channel_recordings_changed([])
        window.stop_record_btn.click()
        assert calls[-1] == 'local'

        recorder.is_running = False
        window._sync_record_controls()
        assert window.record_btn.isVisible()
        assert not window.stop_record_btn.isVisible()
        window.record_btn.click()
        app.processEvents()
        assert bar.record_menu.isVisible()
        bar.record_menu.hide()
    finally:
        window.close()
        app.processEvents()


def test_player_bar_casts_the_selected_channel_and_routes_audio(monkeypatch, tmp_path):
    from PyQt6.QtCore import QObject, pyqtSignal

    class FakeCastManager(QObject):
        devices_changed = pyqtSignal(object)
        discovery_failed = pyqtSignal(str)
        connecting = pyqtSignal(str)
        connected = pyqtSignal(str, str)
        connecting_name = connecting_uuid = ''
        disconnected = pyqtSignal()
        playing = pyqtSignal()
        stopped = pyqtSignal()
        failed = pyqtSignal(str)
        operation_failed = pyqtSignal(str)
        audio_changed = pyqtSignal(int, bool)
        profiles_ready = pyqtSignal(str, object, str)
        profile_selected = pyqtSignal(str)
        automatic_profile_worked = pyqtSignal(str, str)

        def __init__(self, parent=None, known_profiles=None):
            super().__init__(parent)
            self.available = True
            self.unavailable_reason = ''
            self.devices = []
            self.discovering = False
            self.is_connected = False
            self.connected_name = ''
            self.connected_uuid = ''
            self.is_playing = False
            self.is_muted = False
            self.volume = 50
            self.played = []
            self.volumes = []
            self.mutes = []
            self.stops = 0

        def play(self, url, title):
            self.played.append((url, title))
            return True

        def play_channel(self, server, channel, profile='auto'):
            url = window.get_backend().stream_url(channel, profile=None if profile == 'auto' else profile)
            return self.play(url, channel.name)

        def stop(self):
            self.stops += 1

        def set_volume(self, value):
            self.volumes.append(value)

        def set_muted(self, muted):
            self.is_muted = muted
            self.mutes.append(muted)

        def close(self):
            pass

    def prepare(ui):
        monkeypatch.setattr(ui, 'CastManager', FakeCastManager)
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, keep_place=False: None)
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)
        # Not the server's log: reading it from the made-up address waits
        # 30 seconds, keeping this window and its shortcuts alive into later tests.
        monkeypatch.setattr(ui.ServerLogWatch, 'start', lambda self: None)

    # A server of its own: without one only a computer with Tvheadend
    # installed had a server (the built-in one) to cast from.
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({
        'servers': [{'name': 'Home', 'url': 'http://192.0.2.1:9981'}],
    }), encoding='utf-8')
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        manager = window.cast_manager
        manager.is_connected = True
        manager.connected_name = 'Living room'
        manager.connected_uuid = 'living'
        manager.connected.emit('living', 'Living room')
        assert window.cast_btn.isChecked()
        assert window.cast_btn.accessibleName() == 'Casting to Living room'
        assert window.idle_splash.caption.isHidden()

        channel = ui.Channel(uuid='news', name='News')
        window._remember_channel = lambda _channel: None
        window._server_requests_ready = lambda: True
        window.get_backend = lambda: types.SimpleNamespace(
            stream_url=lambda _channel, profile=None: 'http://tv.local/live.ts?ticket=one'
        )
        window.play_channel_by_data(channel)
        assert manager.played == [('http://tv.local/live.ts?ticket=one', 'News')]
        window._on_playback_started()
        assert window._awaiting_playback
        manager.playing.emit()
        assert not window._awaiting_playback
        assert window._playback_active
        assert window.idle_splash.caption.text() == 'Playing on Living room'
        assert not window.idle_splash.caption.isHidden()
        assert window.idle_splash.accessibleName() == 'Playing on Living room'
        window.show()
        app.processEvents()
        assert window.idle_splash.caption.geometry().top() >= window.idle_splash.logo.geometry().bottom()

        before = list(manager.volumes)
        manager.audio_changed.emit(27, True)
        assert window.volume_slider.value() == 27
        assert window.mute_btn.isChecked()
        assert manager.volumes == before

        from tvhplayer.core.models import StreamProfile
        profile = StreamProfile(uuid='cast-h264', name='Chromecast')
        key = ui.server_key(window.current_server())
        window._on_stream_profiles(key, [profile], '')
        requested = []
        window.get_backend = lambda: types.SimpleNamespace(
            stream_url=lambda _channel, profile=None: requested.append(profile) or 'http://tv.local/live.ts'
        )
        window._set_stream_profile('cast_profiles', 'cast-h264')
        assert requested == ['cast-h264']
        assert manager.played[-1] == ('http://tv.local/live.ts', 'News')
        manager.playing.emit()

        learned = f'living|{key}'
        writes = []
        original_save = window.save_config

        def counting_save():
            writes.append(1)
            original_save()

        window.save_config = counting_save
        window._on_cast_profile_worked(learned, 'webm-profile')
        assert window.config['cast_auto_profiles'][learned] == 'webm-profile'
        # The window saves on another thread.
        assert window.config_store.flush(timeout=10)
        saved = json.loads((tmp_path / 'tvhplayer.conf').read_text(encoding='utf-8'))
        assert saved['cast_auto_profiles'][learned] == 'webm-profile'
        window._on_cast_profile_worked(learned, 'webm-profile')
        assert writes == [1]
        window._on_cast_profile_worked(learned, 'pass-profile')
        assert window.config_store.flush(timeout=10)
        saved = json.loads((tmp_path / 'tvhplayer.conf').read_text(encoding='utf-8'))
        assert saved['cast_auto_profiles'][learned] == 'pass-profile'
        assert writes == [1, 1]

        window.on_volume_changed(37)
        window.toggle_mute()
        assert manager.volumes[-1] == 37
        assert manager.mutes[-1] is True

        window.stop_playback()
        assert manager.stops == 1
        assert window.idle_splash.caption.isHidden()
        assert window.idle_splash.accessibleName() == 'Nothing playing'
    finally:
        window.close()
        app.processEvents()


def test_cast_profile_request_finishes_after_switching_away_and_can_refresh_again(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    requests = []
    current = [{'url': 'http://server-a:9981'}]
    monkeypatch.setattr(window, 'current_server', lambda: current[0])
    monkeypatch.setattr(window.cast_manager, 'request_profiles',
                        lambda _server, key: requests.append(key))
    try:
        window._prefetch_stream_profiles()
        current[0] = {'url': 'http://server-b:9981'}
        window._on_stream_profiles('http://server-a:9981', [], '')
        assert window._stream_profiles_loading is None
        current[0] = {'url': 'http://server-a:9981'}
        window._prefetch_stream_profiles(force=True)
        assert requests == ['http://server-a:9981', 'http://server-a:9981']
    finally:
        window.close()
        app.processEvents()


def test_stale_cast_profile_response_does_not_clear_newer_server_request(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    current = [{'url': 'http://server-a:9981'}]
    monkeypatch.setattr(window, 'current_server', lambda: current[0])
    monkeypatch.setattr(window.cast_manager, 'request_profiles', lambda *_args: None)
    try:
        window._prefetch_stream_profiles()
        current[0] = {'url': 'http://server-b:9981'}
        window._prefetch_stream_profiles()
        window._on_stream_profiles('http://server-a:9981', [], '')
        assert window._stream_profiles_loading == 'http://server-b:9981'
        window._on_stream_profiles('http://server-b:9981', [], '')
        assert window._stream_profiles_loading is None
    finally:
        window.close()
        app.processEvents()


def test_next_and_previous_channel_follow_the_list_and_wrap(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    played = []
    window.get_backend = lambda: types.SimpleNamespace(
        stream_url=lambda channel, profile=None: played.append(channel.name) or 'http://tv/stream'
    )
    window._remember_channel = lambda _channel: None
    window._server_requests_ready = lambda: True
    try:
        window.channel_model.set_channels([
            ui.Channel(uuid='a', name='One', number=1),
            ui.Channel(uuid='b', name='Two', number=2),
            ui.Channel(uuid='c', name='Three', number=3),
        ])
        # Nothing playing: start next to the selected row.
        window.channel_list.setCurrentCell(1, 1)
        window.play_adjacent_channel(1)
        window._on_playback_started()
        assert played == ['Three']

        # Playing: step from the playing channel, wrapping at both ends.
        window.controls_bar.next_btn.click()
        assert played[-1] == 'One'
        window.controls_bar.prev_btn.click()
        assert played[-1] == 'Three'
        assert window.channel_list.currentRow() == 2

        window.channel_model.set_channels([])
        window.play_adjacent_channel(1)
        assert played[-1] == 'Three'
        assert window.status_label.text() == 'No channels to switch to'
    finally:
        window.close()
        app.processEvents()


def test_timeshift_controls_follow_the_player(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    bar = window.controls_bar
    try:
        assert fake_player.store == (None, 4 * 1024 ** 3)
        window.set_timeshift_on_disk(True)
        folder, size = fake_player.store
        assert folder.endswith('timeshift') and size == 4 * 1024 ** 3
        window.set_timeshift_gb(2)
        assert fake_player.store[1] == 2 * 1024 ** 3
        assert window.config['timeshift_on_disk'] is True and window.config['timeshift_gb'] == 2

        # Hidden until a channel plays here; shown even before mpv reports a buffer.
        assert not bar.pause_btn.isVisibleTo(bar)
        from tvhplayer.core.player import Timeshift
        fake_player.timeshift_state = None
        window._protect_video_surface(True)
        assert bar.pause_btn.isVisibleTo(bar) and bar.seek_slider.isVisibleTo(bar)
        fake_player.timeshift_state = Timeshift(False, 0.0, 120.0)
        window._sync_timeshift()
        assert window._timeshift_timer.isActive()
        assert bar.pause_btn.isVisibleTo(bar)
        assert bar.live_btn.text() == 'LIVE' and not bar.live_btn.isEnabled()
        assert (bar.seek_slider.maximum(), bar.seek_slider.value()) == (120, 120)
        window._fill_playback_menu(window.playback_menu)
        assert all(action.isEnabled() for action in window.timeshift_actions)
        assert all(action.shortcut().isEmpty() for action in window.timeshift_actions)

        bar.pause_btn.click()
        assert fake_player.timeshift_state.paused
        assert bar.pause_btn.accessibleName() == 'Resume'
        fake_player.timeshift_state = Timeshift(True, 75.4, 120.0)
        window._sync_timeshift()
        assert bar.seek_slider.value() == 45
        # mpv dropping old packets must not yank the handle left.
        fake_player.timeshift_state = Timeshift(True, 75.4, 90.0)
        window._sync_timeshift()
        assert (bar.seek_slider.maximum(), bar.seek_slider.value()) == (120, 45)
        # Expired positions clamp before a seek request is sent.
        requested = []
        bar.seek_requested.connect(requested.append)
        bar.seek_slider.setValue(0)
        assert requested == [90]
        assert fake_player.skips == [pytest.approx(75.4 - 90)]
        fake_player.skips = []
        # The player cannot say for a moment, as while a seek settles: the controls stay.
        fake_player.timeshift_state = None
        window._sync_timeshift()
        assert bar.pause_btn.isVisibleTo(bar) and bar.live_btn.text() == '−1:15'
        fake_player.timeshift_state = Timeshift(True, 75.4, 120.0)
        bar.seek_slider.setValue(100)
        assert fake_player.skips == [pytest.approx(55.4)]
        fake_player.skips = []
        assert bar.live_btn.text() == '−1:15' and bar.live_btn.isEnabled()
        assert bar.live_btn.accessibleName() == 'Go to live'

        bar.back_btn.click()
        bar.forward_btn.click()
        assert fake_player.skips == [-10, 10]
        assert window.status_label.text() == 'Already live'
        bar.live_btn.click()
        assert bar.live_btn.text() == 'LIVE' and bar.pause_btn.accessibleName() == 'Pause'

        window.stop_playback()
        assert not window._timeshift_timer.isActive()
        assert not bar.pause_btn.isVisibleTo(bar)
        window._fill_playback_menu(window.playback_menu)
        assert not any(action.isEnabled() for action in window.timeshift_actions)

        fake_player.timeshift_state = Timeshift(False, 0.0, 30.0)
        window._protect_video_surface(True)
        assert window._timeshift_timer.isActive()
        window.close()
        assert not window._timeshift_timer.isActive()
    finally:
        window.close()
        app.processEvents()


def test_choosing_a_stream_profile_restarts_the_local_channel(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    server = {'url': 'http://server-a:9981'}
    monkeypatch.setattr(window, 'current_server', lambda: server)
    monkeypatch.setattr(window.cast_manager, 'request_profiles', lambda *_args: None)
    requested = []
    window.get_backend = lambda: types.SimpleNamespace(
        stream_url=lambda _channel, profile=None: requested.append(profile) or 'http://tv/stream'
    )
    window._remember_channel = lambda _channel: None
    window._server_requests_ready = lambda: True
    try:
        from tvhplayer.core.models import StreamProfile
        window._on_stream_profiles('http://server-a:9981', [StreamProfile(uuid='low', name='Low & slow')], '')
        submenus = [action.menu() for action in window._video_context_menu().actions() if action.menu()]
        profile_menu = next(menu for menu in submenus if menu.title() == 'Stream Pro&file')
        labels = [action.text() for action in profile_menu.actions()]
        assert labels == ['Server default', 'Low && slow']
        assert profile_menu.actions()[0].isChecked()

        # Nothing playing: the choice is saved for the next channel.
        profile_menu.actions()[1].trigger()
        assert requested == []
        assert window.config['stream_profiles'] == {'http://server-a:9981': 'low'}

        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        assert requested == ['low']
        window._on_playback_started()

        # Playing: the channel restarts with the new profile at once.
        window._set_stream_profile('stream_profiles', '')
        assert requested == ['low', None]
        assert window._playing_channel().uuid == 'news'
    finally:
        window.close()
        app.processEvents()


def test_tv_guide_opens_from_the_view_menu_at_the_selected_channel(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        import tvhplayer.guide_view as guide_view

        actions = {action.text(): action for menu in window.menuBar().findChildren(ui.QMenu) for action in menu.actions()}
        guide_action = actions['TV &Guide']
        assert guide_action.shortcut().toString() == 'Ctrl+G'
        channels = [ui.Channel(uuid='a', name='Alpha', number=1), ui.Channel(uuid='b', name='Bravo', number=2)]
        window._channels = channels
        monkeypatch.setattr(window, 'selected_channel', lambda: channels[1])
        monkeypatch.setattr(window, '_server_requests_ready', lambda: False)
        guide_action.trigger()
        guide = window._guide
        assert isinstance(guide, guide_view.GuideWindow)
        assert guide.isVisible()
        assert [channel.name for channel in guide.grid.channels] == ['Alpha', 'Bravo']
        assert guide.grid.current_channel().name == 'Bravo'
        # Without a server there is nothing to read, and the grid says why.
        assert 'server' in guide.grid.message
        window.channel_recordings_changed([])
        assert guide.grid.recordings == {}
        assert window.guide_btn.accessibleName() == 'Program Guide'
        assert window.guide_btn.text() == ''
        window.selected_channel = lambda: channels[0]
        window.guide_btn.click()
        assert window._guide is guide
        assert guide.grid.current_channel().name == 'Alpha'
        window.show_guide(channels[0])
        assert window._guide is guide
        assert guide.grid.current_channel().name == 'Alpha'
    finally:
        guide = getattr(window, '_guide', None)
        if guide is not None:
            guide.shutdown()
            guide.close()
        window.close()
        app.processEvents()


def test_playback_menu_lists_tracks_and_deinterlace(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    try:
        fake_player.audio = [(-1, b'Disable'), (1, b'Track 1 - [English]'), (2, b'Track 2 - [Deutsch]')]
        fake_player.audio_id = 1
        fake_player.spu = [(-1, b'Disable'), (5, b'DVB subtitles')]
        menu = window.playback_menu
        window._fill_playback_menu(menu)
        submenus = {action.text(): action.menu() for action in menu.actions()}
        audio = submenus['&Audio Track']
        assert [a.text() for a in audio.actions()] == ['Track 1 - [English]', 'Track 2 - [Deutsch]']
        assert audio.actions()[0].isChecked()
        audio.actions()[1].trigger()
        assert fake_player.audio_id == 2

        subtitles = submenus['&Subtitles']
        assert [a.text() for a in subtitles.actions()] == [
            'Off', 'DVB subtitles', '', 'Text Si&ze', '&Position', '&Timing']
        assert subtitles.actions()[0].isChecked()
        subtitles.actions()[1].trigger()
        assert fake_player.spu_id == 5

        deinterlace = submenus['&Deinterlace']
        assert [a.isChecked() for a in deinterlace.actions()] == [True, False, False]
        deinterlace.actions()[1].trigger()
        assert window.config['deinterlace'] == 'on'
        assert fake_player.deinterlace() == 'on'
        deinterlace.actions()[2].trigger()
        assert fake_player.deinterlace() == 'off'
        # Filled again when it opens, so the list follows the stream.
        window._fill_playback_menu(menu)
        assert len(menu.actions()) == len(window.playback_actions) + 6
        assert menu.actions()[0] is window.playback_actions[0]
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize('entry', ['playback', 'video-context'])
def test_media_information_is_reachable_and_reuses_its_pending_dialog(monkeypatch, tmp_path, entry):
    from concurrent.futures import Future

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    requests = []

    def request():
        future = Future()
        requests.append(future)
        return future

    monkeypatch.setattr(player, 'media_info', request, raising=False)
    window._playback_active = True
    window._stream = {'name': 'One'}
    window._playback_channel = types.SimpleNamespace(name='One')
    try:
        if entry == 'playback':
            menu = window.playback_menu
            window._fill_playback_menu(menu)
        else:
            menu = window._video_context_menu()
        action = next(a for a in menu.actions() if a.text() == 'Media &Information…')
        assert action.isEnabled()
        assert not requests  # Opening a menu never requests media properties.
        action.trigger()
        dialog = window._media_info_dialog
        assert dialog.note.text() == 'One'
        action.trigger()
        assert window._media_info_dialog is dialog
        assert len(requests) == 1
        requests[0].set_result('Resolution: 1920 × 1080\nVideo codec: h264')
        dialog._poll()
        assert '1920 × 1080' in dialog.view.toPlainText()
        dialog.close()
        assert window._media_info_dialog is None
        action.trigger()
        assert len(requests) == 2
        assert window._media_info_dialog is not dialog
        # Shutdown cancels the read before the playback engine is released.
        window.close()
        assert requests[1].cancelled()
        assert window._media_info_dialog is None
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize('state', ['idle', 'starting', 'casting', 'playing'])
def test_media_information_menu_follows_local_playback(monkeypatch, tmp_path, state):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        window._playback_active = state != 'idle'
        window._awaiting_playback = state == 'starting'
        monkeypatch.setattr(type(window.cast_manager), 'is_connected', property(lambda self: state == 'casting'))
        window._fill_playback_menu(window.playback_menu)
        info = next(a for a in window.playback_menu.actions() if a.text() == 'Media &Information…')
        assert info.isEnabled() == (state == 'playing')
    finally:
        window.close()
        app.processEvents()


def test_media_information_rejects_a_late_reply_after_switching_channels(monkeypatch, tmp_path):
    from concurrent.futures import Future

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    future = Future()
    monkeypatch.setattr(player, 'media_info', lambda: future, raising=False)
    window._playback_active = True
    window._stream = {'name': 'One'}
    try:
        window.show_media_info()
        dialog = window._media_info_dialog
        window._stream = {'name': 'Two'}
        future.set_result('Resolution of One')
        dialog._poll()
        assert 'Playback changed' in dialog.view.toPlainText()
        assert 'Resolution of One' not in dialog.view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_opening_media_information_after_a_channel_switch_reads_the_new_stream(monkeypatch, tmp_path):
    from concurrent.futures import Future

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    requests = []

    def request():
        future = Future()
        requests.append(future)
        return future

    monkeypatch.setattr(player, 'media_info', request, raising=False)
    window._playback_active = True
    window._stream = {'name': 'One'}
    try:
        window.show_media_info()
        first = window._media_info_dialog
        window._stream = {'name': 'Two'}
        window.show_media_info()
        second = window._media_info_dialog
        assert second is not first
        assert requests[0].cancelled()
        assert len(requests) == 2
        requests[1].set_result('Video codec of Two')
        second._poll()
        assert second.view.toPlainText() == 'Video codec of Two'
    finally:
        window.close()
        app.processEvents()


def test_spinner_shows_tuner_signal(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        spinner = ui.PlaybackSpinner()
        spinner.resize(400, 300)
        spinner.set_caption('Waiting for channel')
        spinner.set_signal('poor', 'Signal too weak (SNR 5 dB): check the antenna, dish, or cable')
        assert spinner.accessibleName() == (
            'Waiting for channel Signal too weak (SNR 5 dB): check the antenna, dish, or cable'
        )
        assert not spinner.grab().isNull()
        spinner.set_signal('', '')
        assert spinner.accessibleName() == 'Waiting for channel'

        window._awaiting_playback = True
        watch = types.SimpleNamespace(stop=lambda: None)
        window._start_watch = watch
        window._on_start_signal(watch, 'none', 'No signal: check the antenna, dish, or cable')
        window._on_start_given_up(watch)
        assert window.status_label.text() == (
            'This channel is not working right now. No signal: check the antenna, dish, or cable.'
        )
    finally:
        window.close()
        app.processEvents()


def test_conflict_dialog_makes_the_chosen_recording_important(monkeypatch, tmp_path):
    from tvhplayer.core.models import DvrEntry

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        entries = [
            DvrEntry(uuid='a', title='News', channel_name='BBC ONE', start=1_800_000_000, duration=3600),
            DvrEntry(uuid='b', title='Film', channel_name='ITV', start=1_800_001_800, duration=7200),
        ]
        dialog = ui.RecordingConflictDialog(entries, 1, window)
        assert dialog.list.count() == 2
        assert dialog.list.item(1).text().startswith('Film on ITV, ')
        dialog.list.setCurrentRow(1)
        updates = []
        backend = types.SimpleNamespace(update_dvr_entry=lambda entry, update: updates.append((entry, update)))
        monkeypatch.setattr(window, 'current_server', lambda: {'name': 'tv', 'url': 'http://tv'})
        monkeypatch.setattr(window, 'open_backend', lambda _server: backend)
        window._conflict_answered(dialog, ui.QDialog.DialogCode.Accepted)
        _wait_until(app, lambda: bool(updates), 'the change')
        assert updates[0][0] is entries[1]
        assert updates[0][1].priority == 0
        window._conflict_answered(dialog, ui.QDialog.DialogCode.Rejected)
        assert len(updates) == 1
    finally:
        window.close()
        app.processEvents()


def test_picons_are_read_once_the_window_is_up(monkeypatch, tmp_path):
    # Reading a pack beside the window being built held the window up by half a second.
    (tmp_path / 'picons').mkdir()
    (tmp_path / 'picons' / 'bbcone.png').write_bytes(b'png')
    started = []

    def prepare(ui):
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, keep_place=False: None)
        real_start = ui.PiconJob.start
        monkeypatch.setattr(ui.PiconJob, 'start', lambda self: (started.append(self), real_start(self)))

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        assert started == []
        deadline = time.monotonic() + 5
        while window.picons is None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert len(started) == 1
        assert window.picon_count() == 1
    finally:
        window.close()
        app.processEvents()


def test_channels_without_a_logo_use_a_picon(monkeypatch, tmp_path):
    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtGui import QColor, QPixmap

    from tvhplayer.core.models import Channel
    from tvhplayer.core.picons import PiconIndex

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        pixmap = QPixmap(10, 6)
        pixmap.fill(QColor('red'))
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buffer, 'PNG')
        (tmp_path / 'bbcone.png').write_bytes(bytes(buffer.data()))
        window.picons = PiconIndex(tmp_path)
        plain = Channel(uuid='1', name='BBC One HD')
        reference = window.channel_logo_reference(plain)
        assert reference == f"picon:{tmp_path / 'bbcone.png'}"
        # The file is read off the UI thread; the logo is there once it arrives.
        assert window._logo_for(reference, None) is None
        deadline = time.monotonic() + 5
        while window._logo_for(reference, None) is None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert window._logo_for(reference, None) is not None
        served = Channel(uuid='2', name='BBC One', icon='imagecache/7')
        assert window.channel_logo_reference(served) == 'imagecache/7'
        assert window.channel_logo_reference(Channel(uuid='3', name='Nothing')) == ''
        # A list with no server logos still shows the picon column.
        window.channel_options['logos'] = True
        window._channels = [plain, Channel(uuid='3', name='Nothing')]
        window._fill_channel_rows()
        assert window.channel_model._logos is True
        assert window.channel_model.logo_reference_at(0) == reference
        window.picons = None
        assert window.channel_logo_reference(plain) == ''
    finally:
        window.close()
        app.processEvents()


def test_mpv_engine_uses_plain_widgets_qt_keeps_painting(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        from tvhplayer.video_widget import MpvVideoWidget

        assert isinstance(window.video_frame, MpvVideoWidget)
        assert fake_player.attached is window.video_frame
        assert not window.video_frame.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        assert not window.playback_spinner.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        assert not window.floating_bar.isWindow()
        # A child shows with its window unless hidden on purpose. (The OpenGL
        # widget cannot be shown on the offscreen platform, so check the flag.)
        assert window.floating_bar.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide)
        assert window.floating_bar.isHidden()
        window._show_playback_wait()
        assert window.video_frame.updatesEnabled()
        window._on_playback_started()
        assert window.video_frame.updatesEnabled()
    finally:
        window.close()
        app.processEvents()


def test_settings_leave_the_window_usable(monkeypatch, tmp_path):
    # A modal dialog makes GNOME keep the pointer off the window on Wayland,
    # where it then keeps the resize arrow of the dialog's edge.
    from PyQt6.QtCore import Qt

    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        dialog = window.show_settings()
        app.processEvents()
        assert dialog.isVisible()
        assert dialog.windowModality() == Qt.WindowModality.NonModal
        assert window.show_settings() is dialog
        # The folder chosen when recording first goes to this computer shows in Settings.
        window.set_local_recording_dir(str(tmp_path))
        assert dialog.folder_edit.text() == str(tmp_path)
        # Quitting closes Settings first, which saves an edit still being typed.
        dialog.convert_edit.setText('-c:v libx264')
        monkeypatch.setattr(window, '_confirm_quit', lambda: True)
        window.close()
        app.processEvents()
        assert window.config['convert_options'] == '-c:v libx264'
    finally:
        window.close()
        app.processEvents()


def _dvr_entry(category, htsp_id):
    return types.SimpleNamespace(
        category=lambda: category,
        start=int(time.time()) - 7200,
        duration=3600,
        htsp_id=htsp_id,
        uuid=None,
        channel_name='One',
        title=f'Show {htsp_id}',
        raw={},
    )


def test_recording_indicator_follows_task_refreshes(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        pane = window.tasks_pane
        pane.update_timer.stop()
        badge = window.recording_indicator

        def refresh(entries, error=None):
            pane._on_server_fetched(pane._generation, entries, error)

        refresh([_dvr_entry('recording', 1), _dvr_entry('recording', 2)])
        assert window.is_recording
        assert badge.count() == 2
        assert not badge.isHidden()
        assert badge.dot.is_pulsing()

        pane.search_box.setText('no matching task')
        assert window.is_recording
        refresh([], RuntimeError('offline'))
        assert window.is_recording
        assert badge.count() == 2

        refresh([_dvr_entry('finished', 1), _dvr_entry('recording', 2)])
        assert window.is_recording
        assert badge.count() == 1
        refresh([_dvr_entry('finished', 1), _dvr_entry('upcoming', 3)])
        assert not window.is_recording
        assert badge.count() == 0
        assert badge.isHidden()
        assert not badge.dot.is_pulsing()
        assert badge.accessibleName() == 'Not recording'

        job = types.SimpleNamespace(
            recorder=types.SimpleNamespace(), is_running=True,
            channel=ui.Channel(uuid='local', name='Local'), end=None,
        )
        window.local_jobs.append(job)
        pane.refresh(server=False)
        assert window.is_recording
        refresh([])
        assert window.is_recording
        job.is_running = False
        pane.refresh(server=False)
        assert not window.is_recording
        assert badge.isHidden()
        window.local_jobs.remove(job)
    finally:
        window.close()
        app.processEvents()


def test_tasks_stay_hidden_when_the_server_starts_with_only_completed_recordings(monkeypatch, tmp_path):
    # The built-in server is not ready on the first refresh, so the pane sees no
    # recordings; its first real answer lists old recordings, which are not new.
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        ready = [False]
        monkeypatch.setattr(window, 'current_server', lambda: {'name': 'Built-in'})
        monkeypatch.setattr(window, '_server_requests_ready', lambda: ready[0])
        pane = window.tasks_pane
        pane.refresh()
        ready[0] = True
        pane._on_server_fetched(pane._generation, [_dvr_entry('finished', 1), _dvr_entry('finished', 2)], None)
        app.processEvents()
        assert not window.tasks_action.isChecked()
        assert not pane.isVisibleTo(window)

        # A recording scheduled later is new and opens the pane.
        pane._on_server_fetched(
            pane._generation,
            [_dvr_entry('finished', 1), _dvr_entry('finished', 2), _dvr_entry('upcoming', 3)],
            None,
        )
        app.processEvents()
        assert window.tasks_action.isChecked()
    finally:
        window.close()
        app.processEvents()


def test_tasks_open_when_the_server_starts_with_a_scheduled_recording(monkeypatch, tmp_path):
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        ready = [False]
        monkeypatch.setattr(window, 'current_server', lambda: {'name': 'Built-in'})
        monkeypatch.setattr(window, '_server_requests_ready', lambda: ready[0])
        pane = window.tasks_pane
        pane.refresh()
        ready[0] = True
        pane._on_server_fetched(pane._generation, [_dvr_entry('upcoming', 1)], None)
        app.processEvents()
        assert window.tasks_action.isChecked()
    finally:
        window.close()
        app.processEvents()


def test_the_window_carries_the_app_icon(monkeypatch, tmp_path):
    # Windows and macOS take the title bar, taskbar and Dock icon from the window.
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        assert not window.windowIcon().isNull()
        assert not app.windowIcon().isNull()
        assert window.windowIcon().cacheKey() == app.windowIcon().cacheKey()
    finally:
        window.close()


@pytest.mark.parametrize('choice', ['buffer', 'live', 'cancel', 'expired', 'other_channel'])
def test_recording_from_timeshift_uses_the_captured_position(monkeypatch, tmp_path, choice):
    from concurrent.futures import Future
    from tvhplayer.core.buffer_recorder import BufferRecorder
    from tvhplayer.core.models import Channel
    from tvhplayer.core.player import BufferRecordingPoint, Timeshift

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    channel = Channel(uuid='one', name='One')
    point = BufferRecordingPoint(1, 10.0, 20.0)
    player.timeshift_state = Timeshift(True, 20.0, 30.0)
    player.buffer_recording_point = lambda: point
    window._playback_channel = channel
    window._playback_active = True
    window._with_programme_on_now = lambda _c, then: then(None)
    window.set_local_recording_dir(str(tmp_path))
    window.set_recording_format('mp4')
    window.set_recording_ffmpeg_options('-b:a 128k')
    calls, warnings = [], []
    future = Future()

    def record_buffer(path, start):
        assert start is point
        if choice == 'expired':
            raise RuntimeError('The selected start is no longer buffered.')
        calls.append(('buffer', path))
        Path(path).write_bytes(b'recorded packets')
        return BufferRecorder(path, future, lambda: future.set_result(None))

    player.record_buffer = record_buffer

    class LiveRecorder:
        is_running = False
        file_path = None

        def start(self, url, path, user, password, options):
            calls.append(('live', path))
            assert options == ['-b:a', '128k']
            self.file_path = path
            self.is_running = True

        def stop(self):
            self.is_running = False

    window.new_local_recorder = LiveRecorder
    window.get_backend = lambda: types.SimpleNamespace(stream_url=lambda _c: 'http://tv/live')
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *args: warnings.append(args[2]))

    def confirm(dialog):
        assert dialog.records_from_buffer() == (choice != 'other_channel')
        if choice != 'other_channel':
            assert 'plus buffered footage' in dialog.summary_label.text()
        if choice == 'live':
            dialog.live_choice.setChecked(True)
            assert 'plus buffered footage' not in dialog.summary_label.text()
        # Opening the dialog captures the point, even if playback moves meanwhile.
        player.timeshift_state = Timeshift(False, 10.0, 30.0)
        return ui.QDialog.DialogCode.Rejected if choice == 'cancel' else ui.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.RecordingDurationDialog, 'exec', confirm)
    try:
        selected = Channel(uuid='two', name='Two') if choice == 'other_channel' else channel
        window.start_local_recording(selected)
        if choice in ('cancel', 'expired'):
            assert not calls and not window.local_jobs
            assert bool(warnings) == (choice == 'expired')
        else:
            # A live recording starts once the server gives the stream address.
            _wait_until(app, lambda: bool(window.local_jobs), 'the recording')
            job = window.local_jobs[0]
            buffered = choice == 'buffer'
            assert calls[0][0] == ('buffer' if buffered else 'live')
            assert Path(calls[0][1]).suffix == ('.ts' if buffered else '.mp4')
            assert job.timer.interval() == 3600 * 1000
            job.timer.timeout.emit()
            assert not job.is_running and job.timer is None
    finally:
        window._confirm_quit = lambda: True
        window.close()
        app.processEvents()


@pytest.mark.parametrize('entry', ['button', 'local_shortcut'])
@pytest.mark.parametrize('choice', ['buffer', 'live'])
def test_builtin_server_records_through_one_window(monkeypatch, tmp_path, choice, entry):
    # The built-in server saves its recordings in the same folder on this
    # computer, so there is one Record window. When the player is behind live
    # it offers to start where you were watching; otherwise the server records.
    from concurrent.futures import Future
    from tvhplayer.core.buffer_recorder import BufferRecorder
    from tvhplayer.core.models import Channel
    from tvhplayer.core.player import BufferRecordingPoint, Timeshift

    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    channel = Channel(uuid='one', name='One')
    point = BufferRecordingPoint(1, 10.0, 20.0)
    player.timeshift_state = Timeshift(True, 20.0, 30.0)
    player.buffer_recording_point = lambda: point
    window._playback_channel = channel
    window._playback_active = True
    window.selected_channel = lambda: channel
    window.active_channel = lambda: channel
    window._with_programme_on_now = lambda _c, then: then(None)
    window.current_server = lambda: {'name': 'Built-in', 'builtin': True, 'url': 'http://127.0.0.1:9981'}
    window.builtin = types.SimpleNamespace(set_recordings_dir=lambda _folder: True, is_running=lambda: False)
    window.set_local_recording_dir(str(tmp_path))
    window._refresh_tasks = lambda **_k: None
    buffered, created, titles = [], [], []
    future = Future()

    def record_buffer(path, start):
        assert start is point
        buffered.append(path)
        Path(path).write_bytes(b'recorded packets')
        return BufferRecorder(path, future, lambda: future.set_result(None))

    player.record_buffer = record_buffer
    window.new_local_recorder = lambda: pytest.fail('the built-in server records without ffmpeg')
    window.get_backend = lambda: types.SimpleNamespace(
        create_dvr_entry=lambda *args, **kwargs: created.append(args))

    def confirm(dialog):
        titles.append(dialog.windowTitle())
        assert dialog.records_from_buffer()
        assert str(tmp_path) in dialog.folder_label.text()
        if choice == 'live':
            dialog.live_choice.setChecked(True)
            assert not dialog.records_from_buffer()
        return ui.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.RecordingDurationDialog, 'exec', confirm)
    try:
        window.show()
        window._sync_record_controls()
        bar = window.controls_bar
        assert bar.record_more_btn.isHidden()
        window._fill_playback_menu(window.playback_menu)
        texts = [a.text() for a in window.playback_menu.actions()]
        assert not any('This &Computer' in t for t in texts)
        if entry == 'button':
            window.record_btn.click()
        else:
            shortcut = next(a for a in window.playback_actions
                            if a is not None and a.shortcut().toString() == 'Ctrl+Shift+R')
            shortcut.trigger()
        app.processEvents()
        assert not bar.record_menu.isVisible()
        assert titles == ['Record']
        if choice == 'buffer':
            _wait_until(app, lambda: bool(window.local_jobs), 'the timeshift recording')
            assert Path(buffered[0]).suffix == '.ts' and not created
            # It can still be stopped from the Playback menu.
            window._fill_playback_menu(window.playback_menu)
            texts = [a.text() for a in window.playback_menu.actions()]
            assert 'Stop &Timeshift Recording' in texts
            # Stopped here: left running, its status check would open a dialog later.
            window.local_jobs[0].timer.timeout.emit()
            assert not window.local_jobs[0].is_running
        else:
            _wait_until(app, lambda: bool(created), 'the server recording')
            assert not buffered and not window.local_jobs
    finally:
        window._confirm_quit = lambda: True
        window.builtin = None
        window.close()
        app.processEvents()


def test_builtin_server_tasks_do_not_say_where_they_record(monkeypatch, tmp_path):
    # Every recording of the built-in server is on this computer, so Tasks
    # does not call some of them Local; remote servers keep the word.
    from tvhplayer.core.models import Channel, DvrEntry

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    recorder = types.SimpleNamespace(
        is_running=True, file_path=str(tmp_path / 'One.ts'), started_at=time.time() - 60, stall_count=0)
    job = ui.LocalJob(recorder, Channel(uuid='one', name='One'))
    job.end = time.time() + 600
    entry = DvrEntry(
        uuid='r', title='News', channel_name='Two', raw={'channel': 'two'},
        start=int(time.time()) - 60, duration=600, status='Running', sched_status='recording',
    )
    panel = window.tasks_pane
    try:
        for builtin in (True, False):
            window.current_server = lambda: {'name': 'tv', 'url': 'http://tv', 'builtin': builtin}
            local = panel._local_task(job)
            server = next(t for t in panel._tasks_from_entries([entry]) if t['entry'] is entry)
            panel.task_list.clear()
            panel._tasks = [local, server]
            panel._apply_filter()
            texts = _task_texts(panel)
            if builtin:
                assert ' · Local' not in local['line'] and not texts[0].startswith('Local')
                assert not texts[1].startswith('Server')
            else:
                assert local['line'].endswith(' · Local · One') and texts[0].startswith('Local, ')
                assert texts[1].startswith('Server, ')
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize('failed', [False, True])
def test_finished_buffer_recording_is_finalized_by_monitor(monkeypatch, tmp_path, failed):
    from concurrent.futures import Future
    from tvhplayer.core.buffer_recorder import BufferRecorder
    from tvhplayer.core.models import Channel

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    future = Future()
    path = tmp_path / 'buffer.ts'
    if failed:
        future.set_exception(RuntimeError('Cannot write recording'))
    else:
        path.write_bytes(b'footage')
        future.set_result(None)
    recorder = BufferRecorder(path, future, lambda: pytest.fail('stopped a finished dump'))
    job = ui.LocalJob(recorder, Channel(uuid='one', name='One'))
    job.end = time.time() + 3600
    job.timer = ui.QTimer(window)
    job.timer.start(3600000)
    window.local_jobs = [job]
    window.recording_monitor = ui.QTimer(window)
    window.recording_monitor.start(2000)
    errors = []
    monkeypatch.setattr(ui.QMessageBox, 'critical', lambda *args: errors.append(args[2]))
    try:
        window.check_recording_status()
        assert job.timer is None and job.end is None
        assert window.recording_monitor is None
        assert bool(errors) == failed
        if failed:
            assert 'Cannot write recording' in errors[0]
        window.check_recording_status()
        assert len(errors) == int(failed)
    finally:
        window.close()
        app.processEvents()
def test_windows_backend_setup_requires_explicit_install_click(tmp_path, monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QProcess
    from tvhplayer.windows_backend_setup import WindowsBackendSetup
    from tvhplayer.wslc_builtin_supervisor import WslcBuiltinSupervisor
    from tvhplayer.core.windows_wslc import WslcPrerequisiteError
    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(QProcess, 'start', lambda self, program, args: calls.append((program, args)))
    monkeypatch.setattr('tvhplayer.windows_backend_setup.shutil.which', lambda name: 'powershell.exe')
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('WSL is missing')
    dialog = WindowsBackendSetup(supervisor)
    assert calls == [] and not dialog.resume_file.exists()
    assert not dialog.isModal()
    dialog.install.click()
    assert len(calls) == 1 and '--no-distribution' in calls[0][1][-1]
    assert '-Verb RunAs' in calls[0][1][-1]
    assert json.loads(dialog.resume_file.read_text())['stage'] == 'installing'
    dialog._installed(3010, QProcess.ExitStatus.NormalExit)
    assert 'restart' in dialog.message.text().lower()
    assert json.loads(dialog.resume_file.read_text())['stage'] == 'restart_required'
    dialog.reject()
    app.processEvents()
def test_cancelling_backend_start_disconnects_queued_actions(monkeypatch, tmp_path):
    from PyQt6.QtCore import QObject, pyqtSignal
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    class Supervisor(QObject):
        ready = pyqtSignal(int, int)
        failed = pyqtSignal(str)
        status_changed = pyqtSignal(str)
        available = True
        username = password = ''
        def is_running(self):
            return False
        def start(self):
            self.status_changed.emit('stopped')
        def shut_down(self):
            pass
    supervisor = Supervisor()
    window.builtin = supervisor
    window.servers = [{'builtin': True, 'url': ''}]
    ready, failed = [], []
    try:
        window.ensure_server_ready(window.servers[0], ready.append, failed.append)
        assert failed and 'cancelled' in failed[0]
        supervisor.ready.emit(24111, 24112)
        assert ready == []
    finally:
        window.close()
        app.processEvents()


def test_recording_folder_display_never_becomes_picker_or_writer_path(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    folder = tmp_path / 'recordings'
    folder.mkdir()
    friendly = '/media/Storage/Recordings'
    try:
        monkeypatch.setattr(ui, 'in_flatpak', lambda: True)
        monkeypatch.setattr(ui, 'recording_folder_display', lambda *_: friendly)
        assert window.set_local_recording_dir(str(folder))
        dialog = window.show_settings()
        assert dialog.folder_edit.text() == friendly
        # With a packaged built-in server a second line says when it takes the folder.
        assert dialog.folder_edit.toolTip().splitlines()[0] == str(folder)
        assert window.config_store.load()['local_recording_display'] == friendly
        calls = []
        monkeypatch.setattr(ui.QFileDialog, 'getExistingDirectory', lambda *args: calls.append(args[2]) or '')
        dialog._choose_folder()
        assert calls == [str(folder)]
        folder.rmdir()
        dialog._refresh_folder_status()
        dialog._choose_folder()
        assert calls[-1] == os.path.expanduser('~')
        assert window.local_recording_dir() == str(folder)
        folder.mkdir()
        dialog._refresh_folder_status()
        assert window.recording_folder_problem() == ''
        assert 'Cannot save recordings here:' not in dialog.folder_edit.toolTip()
        assert window.local_recording_dir() == str(folder)
    finally:
        window.close()
        app.processEvents()


def test_channels_that_failed_the_stream_test_are_marked_later_and_can_be_retested(monkeypatch, tmp_path):
    from PyQt6.QtCore import QObject, QPoint, pyqtSignal

    from tvhplayer.channel_view import COL_STATUS
    from tvhplayer.core.models import Channel
    from tvhplayer.core.playlist_sync import PlaylistSource

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'TV', 'url': 'http://tv:9981'}
        monkeypatch.setattr(window, 'current_server', lambda: server)
        monkeypatch.setattr(window, '_server_requests_ready', lambda: True)
        monkeypatch.setattr(window, 'save_config', lambda: None)
        source = PlaylistSource('List', 'http://x/list.m3u', 'http://tv:9981', network_uuid='net',
                                muxes={'id:a': 'ma', 'id:b': 'mb'})
        source.health = {'id:b': {'name': 'Sport', 'status': 'failed', 'channels': ['sport']}}
        window.config['playlists'] = [source.to_dict()]
        news, sport = Channel(uuid='news', name='News', number=1), Channel(uuid='sport', name='Sport', number=2)
        window._channels = [news, sport]
        window._fill_channel_rows()
        # Nothing is worked out while the list is being shown.
        assert window.channel_model.index(1, COL_STATUS).data() == ''
        assert window._failed_marks_timer.isActive()
        assert window._failed_marks_timer.interval() >= 1000
        window._failed_marks_timer.stop()
        window._mark_failed_channels()
        assert window.channel_model.index(1, COL_STATUS).data() == 'Not working'
        assert window.channel_model.index(0, COL_STATUS).data() == ''
        # Marking can be turned off and on in Settings; on by default.
        assert window.marks_dead_channels() is True
        window.set_marks_dead_channels(False)
        assert window.channel_model.index(1, COL_STATUS).data() == ''
        window.set_marks_dead_channels(True)
        assert window.channel_model.index(1, COL_STATUS).data() == 'Not working'

        started = []

        class FakeRetest(QObject):
            done = pyqtSignal(str, str, object)

            def __init__(self, server, source, key, hide, channel_uuid, parent=None):
                super().__init__(parent)
                self.source = source
                started.append((key, hide, channel_uuid, window.is_playlist_busy(source)))

            def start(self):
                self.source.health = {}
                self.done.emit('working', '', self.source.to_dict())

        monkeypatch.setattr(ui, 'RetestJob', FakeRetest)
        menus = []

        def open_menu(menu, *_args):
            actions = {action.text().replace('&', ''): action for action in menu.actions()}
            menus.append(sorted(actions))
            retest = actions.get('Test Stream Again')
            if retest is not None:
                assert retest.isEnabled()
                retest.trigger()

        monkeypatch.setattr(ui.QMenu, 'exec', open_menu)
        rect = window.channel_list.visualRect(window.channel_model.index(0, 1))
        window.show_channel_context_menu(rect.center())
        assert 'Test Stream Again' not in menus[-1]
        rect = window.channel_list.visualRect(window.channel_model.index(1, 1))
        window.show_channel_context_menu(QPoint(rect.center()))
        assert 'Test Stream Again' in menus[-1]
        app.processEvents()
        # The playlist is claimed while the server tests it.
        assert started == [('id:b', window.hides_dead_channels(), 'sport', True)]
        assert window.channel_model.index(1, COL_STATUS).data() == ''
        assert window.status_label.text() == 'Sport works now.'
        assert not window.is_playlist_busy(source)
    finally:
        window.close()
        app.processEvents()


def test_own_title_bar_frames_the_window_and_not_its_parts(monkeypatch, tmp_path):
    # The window's parts are built on their own and put in later; with the
    # app's title bar on, each got a title bar of its own inside the window.
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({'title_bar': True}), encoding='utf-8')
    from tvhplayer import window_frame

    monkeypatch.setattr(window_frame, 'wants_own_title_bar', lambda *a, **k: True)
    monkeypatch.setattr(window_frame, 'desktop_button_layout', lambda *a, **k: window_frame.DEFAULT_BUTTON_LAYOUT)
    app, ui, window, fake_player = _make_player(monkeypatch, tmp_path)
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QWidget

        assert window.window_frame is not None
        window.resize(1000, 700)
        window.show()
        app.processEvents()
        assert window.findChildren(window_frame.TitleBar) == [window.window_frame.title_bar]
        see_through = [
            widget for widget in window.findChildren(QWidget)
            if widget.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            and widget.property(window_frame.PREPARED_PROPERTY) is not None
        ]
        assert see_through == []
    finally:
        app.removeEventFilter(window._dialog_framer)
        window._dialog_framer.deleteLater()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_a_waiting_playlist_job_starts_with_the_saved_playlist(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        _fake_playlist_jobs(monkeypatch, ui, window)
        first, second, _third = window.check_playlist_channels()
        # The second waits for the first, which checks the same server.
        assert first.running and not second.running
        edited = ui.PlaylistSource.from_dict(window.config['playlists'][1])
        edited.request_headers = {'User-Agent': 'New App'}
        window.store_playlist_source(edited.to_dict())
        first.end()
        _run_queued(app)
        assert second.running
        # Its copy is the edited one, so saving it does not undo the edit.
        assert second.source.request_headers == {'User-Agent': 'New App'}
    finally:
        window.close()


def test_a_playlist_moved_to_a_new_address_keeps_one_entry_and_its_guide(monkeypatch, tmp_path):
    _app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        monkeypatch.setattr(window, 'save_config', lambda: None)
        old = ui.PlaylistSource('Provider', 'http://old.example/get.php?username=u&password=p', 'builtin',
                                source_type='xc')
        window.config['playlists'] = [old.to_dict()]
        window.config['guide_sources'] = [
            {'location': 'http://old.example/xmltv.php', 'server': 'builtin', 'playlist': old.location},
        ]
        moved = ui.PlaylistSource.from_dict(old.to_dict())
        moved.location = 'http://new.example/get.php?username=u&password=p'
        window.store_playlist_source(moved.to_dict(), replaces=old.to_dict())
        assert [source.location for source in window.playlist_sources()] == [moved.location]
        assert [guide.playlist for guide in window.all_guide_sources()] == [moved.location]
    finally:
        window.close()


def test_reading_the_builtin_servers_recordings_does_not_sync_every_channel(monkeypatch, tmp_path):
    # The awake check opened an HTSP connection every 30 seconds, and HTSP
    # first sends every channel: most of a second of decoding with 50000.
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        opened = []

        class Backend:
            def __init__(self, server):
                opened.append(server)

            def list_dvr_entries(self):
                return []

            def close(self):
                pass

        monkeypatch.setattr(ui, 'create_backend', Backend)
        window._read_builtin_entries({'name': 'Built-in Server', 'builtin': True, 'protocol': 'htsp',
                                      'url': 'http://127.0.0.1:24111'})
        assert [server['protocol'] for server in opened] == ['http']
    finally:
        window.close()
        app.processEvents()


def test_htsp_list_appears_whole_then_takes_live_changes_and_ignores_old_server(monkeypatch, tmp_path):
    from tvhplayer.core.htsp_backend import HtspBackend
    from tvhplayer.core.models import ServerConfig

    app, ui, window, _ = _make_player(monkeypatch, tmp_path)
    backend = HtspBackend(ServerConfig(name='HTSP', url='http://127.0.0.1:9981', protocol='htsp'))
    server = {'name': 'HTSP', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp'}
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('HTSP')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        window.channel_options['logos'] = False
        fetch = types.SimpleNamespace(server=dict(server), backend=backend, key=ui.server_key(server),
                                      session=ui.ServerSession(backend=backend),
                                      keep_place=False, _now_next=False, deleteLater=lambda: None)
        window._channel_fetch = fetch
        backend._on_async({'method': 'channelAdd', 'channelId': 1, 'channelName': 'First', 'channelNumber': 1})
        window._poll_channel_metadata()
        # Still arriving: counted, not listed.
        assert window.channel_model.rowCount() == 0
        assert '1 received' in window.status_label.text()
        backend._on_async({'method': 'initialSyncCompleted'})
        _load_channels(window, fetch, {'channels': [], 'tags': [], 'services': [], 'now_next': None})
        assert window.channel_model.rowCount() == 1
        assert window.channel_from_row(0).name == 'First'
        assert window.channel_stack.currentWidget() is window.channel_list

        # Afterwards, changes apply in place, each in its sorted row.
        resets = []
        window.channel_model.modelReset.connect(lambda: resets.append(True))
        backend._on_async({'method': 'channelUpdate', 'channelId': 1, 'channelName': 'New name'})
        backend._on_async({'method': 'channelAdd', 'channelId': 2, 'channelName': 'Before', 'channelNumber': 0})
        backend._on_async({'method': 'channelAdd', 'channelId': 3, 'channelName': 'Zero', 'channelNumber': 0})
        window._poll_channel_metadata()
        assert window.channel_model.rowCount() == 3
        assert [window.channel_from_row(r).name for r in range(3)] == ['New name', 'Before', 'Zero']
        assert resets == []
        # Credential changes at the same address are also a different session.
        server['username'] = 'different-user'
        backend._on_async({'method': 'channelDelete', 'channelId': 1})
        window._poll_channel_metadata()
        assert window.channel_model.rowCount() == 3
        assert 1 in backend._channel_changes  # The stale batch wasn't consumed.
    finally:
        window._channel_fetch = None
        backend.close()
        window.close()
        app.processEvents()


def test_htsp_completion_keeps_updates_received_during_optional_requests(monkeypatch, tmp_path):
    from tvhplayer.core.htsp_backend import HtspBackend
    from tvhplayer.core.models import ServerConfig

    app, ui, window, _ = _make_player(monkeypatch, tmp_path)
    backend = HtspBackend(ServerConfig(name='HTSP', url='http://127.0.0.1:9981', protocol='htsp'))
    server = {'name': 'HTSP', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp'}
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('HTSP')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        window.channel_options['logos'] = False
        fetch = types.SimpleNamespace(server=server, backend=backend, key=ui.server_key(server),
                                      session=ui.ServerSession(backend=backend),
                                      keep_place=False, _now_next=False, deleteLater=lambda: None)
        window._channel_fetch = fetch
        backend._on_async({'method': 'channelAdd', 'channelId': 1, 'channelName': 'Old'})
        stale = list(backend._channels.values())
        backend._on_async({'method': 'channelUpdate', 'channelId': 1, 'channelName': 'Latest'})
        backend._on_async({'method': 'initialSyncCompleted'})
        window._poll_channel_metadata()
        _load_channels(window, fetch, {'channels': stale, 'tags': [], 'services': [], 'now_next': {}})
        assert window.channel_from_row(0).name == 'Latest'
        assert window._backend is backend
        backend._on_async({'method': 'channelDelete', 'channelId': 1})
        window._poll_channel_metadata()
        assert window.channel_model.rowCount() == 0
    finally:
        window._channel_fetch = None
        backend.close()
        window.close()
        app.processEvents()


def test_disconnected_metadata_retries_are_throttled(monkeypatch, tmp_path):
    app, ui, window, _ = _make_player(monkeypatch, tmp_path)
    server = {'name': 'HTSP', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp'}
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('HTSP')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        window._backend = types.SimpleNamespace(metadata_disconnected=True, close=lambda: None)
        window._backend_key = window._backend_key_for(server)
        calls = []
        monkeypatch.setattr(window, 'fetch_channels', lambda keep_place=False: calls.append(keep_place))
        monkeypatch.setattr(ui.time, 'monotonic', lambda: 100)
        window._poll_channel_metadata()
        window._poll_channel_metadata()
        assert calls == [True]
        monkeypatch.setattr(ui.time, 'monotonic', lambda: 106)
        window._poll_channel_metadata()
        assert calls == [True, True]
    finally:
        window.close()
        app.processEvents()


def test_channels_still_arriving_are_counted_not_added_row_by_row(monkeypatch, tmp_path):
    from tvhplayer.core.htsp_backend import HtspBackend
    from tvhplayer.core.models import ServerConfig
    app, ui, window, _ = _make_player(monkeypatch, tmp_path)
    server = {'name': 'HTSP', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp'}
    backend = HtspBackend(ServerConfig(name='HTSP', url=server['url'], protocol='htsp'))
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('HTSP')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        window._channel_fetch = types.SimpleNamespace(server=server, backend=backend)
        monkeypatch.setattr(window, '_refresh_tag_combo', lambda: pytest.fail('recounted tags while loading'))
        monkeypatch.setattr(window, 'channel_logo_reference', lambda channel: pytest.fail('prepared logos while loading'))
        shown = []
        monkeypatch.setattr(window.statusbar, 'showMessage', lambda text, *a: shown.append(text))
        for i in range(5000):
            backend._on_async({'method': 'channelAdd', 'channelId': i, 'channelName': str(i)})
        window._poll_channel_metadata()
        # Nothing is added while the list arrives; it appears whole when loaded.
        assert window.channel_model.rowCount() == 0
        assert backend.pending_channel_count == 5000
        assert shown == ['Loading channels… 5,000 received']
    finally:
        window._channel_fetch = None
        backend.close()
        window.close()
        app.processEvents()


def test_finished_load_shows_every_channel_without_working_through_queued_rows(monkeypatch, tmp_path):
    from tvhplayer.core.htsp_backend import HtspBackend
    from tvhplayer.core.models import ServerConfig
    app, ui, window, _ = _make_player(monkeypatch, tmp_path)
    server = {'name': 'HTSP', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp'}
    backend = HtspBackend(ServerConfig(name='HTSP', url=server['url'], protocol='htsp'))
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('HTSP')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        fetch = ui.ChannelFetch(server, kinds=False, now_next=False, parent=window)
        fetch.backend = backend
        fetch.keep_place = False
        window._channel_fetch = fetch
        for i in range(5000):
            backend._on_async({'method': 'channelAdd', 'channelId': i, 'channelName': f'Channel {i:04d}'})
        backend._on_async({'method': 'initialSyncCompleted'})
        window._poll_channel_metadata()
        assert window.channel_model.rowCount() == 0
        channels = list(backend._channels.values())
        _load_channels(window, fetch, {'channels': channels, 'tags': [], 'services': [], 'now_next': None})
        # The snapshot holds every channel: all shown at once.
        assert window.channel_model.rowCount() == 5000
        assert backend.pending_channel_count == 0
        assert window._channel_fetch is None
    finally:
        window._channel_fetch = None
        backend.close()
        window.close()
        app.processEvents()


def test_builtin_playback_does_not_wait_for_htsp_metadata(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    server = {'name': 'Built-in', 'builtin': True, 'url': 'http://127.0.0.1:24111',
              'username': 'local', 'password': 'secret', 'protocol': 'htsp'}
    try:
        window.servers = [server]
        window.server_combo.blockSignals(True)
        window.server_combo.addItem('Built-in')
        window.server_combo.setCurrentIndex(0)
        window.server_combo.blockSignals(False)
        monkeypatch.setattr(window, '_server_requests_ready', lambda: True)
        monkeypatch.setattr(window, 'get_backend', lambda: pytest.fail('waited for HTSP'))
        monkeypatch.setattr(window, '_watch_stream_log', lambda: None)
        urls = []
        monkeypatch.setattr(player, 'play', urls.append)
        window.play_channel_by_data(ui.Channel(uuid='', name='First', htsp_id=7))
        assert urls and '/stream/channelid/7' in urls[0]
    finally:
        window.close()
        app.processEvents()


def test_task_cards_fit_the_narrow_tasks_pane(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.models import DvrEntry
    from tvhplayer.tvhplayer import _short_duration, _short_when

    assert _short_duration(40) == '40 s'
    assert _short_duration(18 * 60 + 5) == '18 min'
    assert _short_duration(3600 + 5 * 60) == '1 h 05 min'
    noon = time.mktime((2026, 11, 15, 12, 0, 0, 0, 0, -1))
    assert _short_when(noon + 8 * 3600, noon) == 'today 20:00'
    assert _short_when(noon + 26 * 3600, noon) == 'tomorrow 14:00'
    assert _short_when(noon - 24 * 3600, noon) == 'yesterday 12:00'
    assert _short_when(noon + 30 * 86400, noon) == '15 Dec 12:00'

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    window.tasks_pane.update_timer.stop()
    now = int(time.time())

    class Backend:
        def list_dvr_entries(self):
            return [DvrEntry(
                uuid='long', title='A very long programme title that cannot fit in the pane at all',
                # 20 min 10 s left: whole minutes round down, and the pane reads the clock later.
                channel_name='A channel with a long name', start=now - 590, duration=1800,
                status='Running', sched_status='recording', raw={'dataSize': 5 * 1024 * 1024},
            )]

        def close(self):
            pass

    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window._server_requests_ready = lambda: True
    window.synced_recordings = lambda server: ('unknown', None)
    panel = window.tasks_pane
    panel.open_backend = lambda server: Backend()
    try:
        window.show()
        panel.show()
        window.splitter.setSizes([300, 640, 260])
        app.processEvents()
        panel.refresh()
        _wait_for_tasks(app, panel)
        assert panel.task_list.count() == 1
        task = _task_at(panel, 0)
        assert task['line'] == 'Recording, 20 min left · A channel with a long name'
        assert abs(task['progress'] - 1 / 3) < 0.01
        # Two lines and the bar fit in the row; nothing scrolls sideways.
        rect = panel.task_list.visualItemRect(panel.task_list.item(0))
        assert rect.height() >= 2 * panel.task_list.fontMetrics().height() + 10
        assert rect.width() <= panel.task_list.viewport().width()
        assert panel.task_list.horizontalScrollBar().maximum() == 0
        assert 'A very long programme title that cannot fit in the pane at all' in panel.task_list.item(0).toolTip()
        image = panel.task_list.viewport().grab(rect).toImage()
        # The red part of the bar is painted on the bottom line of the card.
        reds = sum(
            1 for y in range(image.height() // 2, image.height()) for x in range(image.width())
            if image.pixelColor(x, y).red() > 180 and image.pixelColor(x, y).green() < 80
        )
        assert reds > 10
    finally:
        window.close()
        app.processEvents()


def test_builtin_server_starting_keeps_the_other_servers_connection(monkeypatch, tmp_path):
    # The built-in server starts in the background while another server is
    # shown. When it was ready, the window dropped its connection to the server
    # being watched. The next request (Play) opened a new one, whose fresh
    # start emptied the channel list, and nothing loaded the channels again.
    from tvhplayer.core.models import Channel

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    local = {'name': 'local', 'url': 'http://127.0.0.1:9981', 'protocol': 'htsp', 'htsp_port': 9982}
    builtin = {'name': 'Built-in Server', 'builtin': True, 'protocol': 'htsp', 'url': 'http://127.0.0.1:1'}
    window.servers = [local, builtin]
    window.server_combo.blockSignals(True)
    window.server_combo.clear()
    window.server_combo.addItems(['local', 'Built-in Server'])
    window.server_combo.setCurrentIndex(0)
    window.server_combo.blockSignals(False)
    channels = [Channel(uuid=f'u{i}', name=f'IRIB {i}', number=i + 1, htsp_id=i + 1) for i in range(5)]
    _onboarding_channels(ui, window, local, channels)

    class Backend:
        closed = False

        def close(self):
            self.closed = True

    held = Backend()
    window._backend = held
    window._backend_key = window._backend_key_for(local)
    fetched = []
    monkeypatch.setattr(window, 'fetch_channels', lambda *a, **k: fetched.append(True))
    monkeypatch.setattr(window, '_load_guides_after_start', lambda server: None)
    try:
        app.processEvents()
        assert window.channel_model.rowCount() == 5
        window._on_builtin_ready(23702, 42918)
        app.processEvents()
        assert window.get_backend() is held
        assert held.closed is False
        assert fetched == []
        assert window.channel_model.rowCount() == 5
        # Shown, the built-in server does get a new connection and its channels.
        window.server_combo.blockSignals(True)
        window.server_combo.setCurrentIndex(1)
        window.server_combo.blockSignals(False)
        window._on_builtin_ready(23703, 42919)
        assert held.closed is True
        assert fetched == [True]
    finally:
        window.close()
        app.processEvents()


def _settle(app):
    for _ in range(3):
        app.processEvents()


def test_the_window_narrows_to_half_a_1080p_screen_at_125_percent(monkeypatch, tmp_path):
    # Issue #58: the row over the channel list and the player bar kept every
    # control at full size, so the window could not be narrower than 865 px
    # idle and 1081 px while playing with timeshift and a recording. Half of a
    # 1080p screen at 125% is 768 px. The exact widths depend on the system's font:
    # 540 and 653 px on Ubuntu, 642 and 795 px with the wide font Windows tests get.
    half_screen = 768 if sys.platform != 'win32' else 830
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    bar = window.controls_bar
    try:
        window.resize(1400, 700)
        window.show()
        _settle(app)
        assert window.minimumSizeHint().width() <= half_screen
        bar.set_timeshift((False, 30, 600))
        bar.set_recording(True, False)
        _settle(app)
        assert window.minimumSizeHint().width() <= half_screen
        # Wide, everything shows at full size.
        assert bar.squeeze.level == 0
        assert bar.volume_slider.isVisibleTo(bar) and bar.back_btn.isVisibleTo(bar)
        assert bar.stop_record_btn.text().strip() == "Stop recording"

        window.resize(300, 500)
        _settle(app)
        assert window.width() <= half_screen
        # Narrow: the extras are hidden, Record keeps its icon.
        assert not bar.volume_slider.isVisibleTo(bar)
        assert not bar.prev_btn.isVisibleTo(bar) and not bar.back_btn.isVisibleTo(bar)
        assert bar.mute_btn.isVisibleTo(bar) and bar.pause_btn.isVisibleTo(bar) and bar.live_btn.isVisibleTo(bar)
        assert bar.stop_record_btn.isVisibleTo(bar) and bar.stop_record_btn.text() == ""
        assert bar.stop_record_btn.accessibleName() == "Stop recording"
        # Nothing in the bar is cut: it is as wide as its controls need.
        assert bar.width() >= bar.layout().totalMinimumSize().width()

        # Recording stops while narrow: Record comes back as its icon, the hidden extras stay hidden.
        bar.set_recording(False, False)
        _settle(app)
        assert bar.record_btn.isVisibleTo(bar) and not bar._record_text.isVisibleTo(bar)
        assert not bar.volume_slider.isVisibleTo(bar)

        window.resize(1400, 700)
        _settle(app)
        assert bar.squeeze.level == 0
        assert bar.volume_slider.isVisibleTo(bar) and bar.prev_btn.isVisibleTo(bar) and bar.back_btn.isVisibleTo(bar)
        assert bar._record_text.isVisibleTo(bar)
        # Timeshift ends: its controls hide even though the room for them is back.
        bar.set_timeshift(None)
        _settle(app)
        assert not bar.back_btn.isVisibleTo(bar) and not bar.pause_btn.isVisibleTo(bar)
    finally:
        window.close()
        app.processEvents()


def test_the_idle_logo_shrinks_with_the_player(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    splash = window.idle_splash
    try:
        window.show()
        splash.show()
        splash.resize(800, 600)
        _settle(app)
        assert splash.logo.width() == 240
        splash.resize(150, 600)
        _settle(app)
        assert splash.logo.width() == 150 - 48
        splash.resize(30, 30)
        _settle(app)
        assert splash.logo.width() == splash.LOGO_SMALLEST
    finally:
        window.close()
        app.processEvents()


def test_long_group_and_server_names_do_not_widen_the_channel_pane(monkeypatch, tmp_path):
    # The Group list grew to its longest name, so the channel pane could not
    # be dragged narrower than that.
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        # The groups arrive before the row first shows, when the list sizes itself.
        combos = window.tag_combo, window.server_combo
        for combo in combos:
            combo.blockSignals(True)
            combo.clear()
        window.tag_combo.addItem("Persian satellite channels in high definition (123)", "x")
        window.server_combo.addItem("A very long server name for testing purposes")
        window.tag_row.setVisible(True)
        window.show()
        _settle(app)
        long = window.left_pane.minimumSizeHint().width()
        for combo in combos:
            combo.clear()
            combo.addItem("TV")
        _settle(app)
        assert long <= window.left_pane.minimumSizeHint().width() + 10
    finally:
        window.close()
        app.processEvents()


def test_spinner_ticks_repaint_only_the_ring(monkeypatch, tmp_path):
    from PyQt6.QtCore import QEvent, QObject

    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        spinner = ui.PlaybackSpinner()
        spinner.resize(1920, 1080)
        spinner.set_running(True)
        app.processEvents()
        painted = []

        class Paints(QObject):
            def eventFilter(self, obj, event):
                if obj is spinner and event.type() == QEvent.Type.Paint:
                    painted.append(event.rect())
                return False

        watcher = Paints()
        spinner.installEventFilter(watcher)
        spinner._advance()
        app.processEvents()
        spinner.removeEventFilter(watcher)
        spinner.set_running(False)
        assert painted
        # The ring is at most 72 pixels across; the rest of a 1080p overlay does not change.
        assert all(rect.width() <= 100 and rect.height() <= 100 for rect in painted)
    finally:
        window.close()
        app.processEvents()


def test_one_start_watch_per_channel_start(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    created = []

    class Watch(ui.StartWatch):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

        def start(self):
            pass

    monkeypatch.setattr(ui, 'StartWatch', Watch)
    try:
        window.show()
        app.processEvents()

        class Backend:
            def stream_url(self, channel, profile=None):
                return 'http://tv.example/stream/channel/news'

        window.get_backend = lambda: Backend()
        window.current_server = lambda: {'name': 'Home', 'url': 'http://192.0.2.1:9981'}
        window._server_requests_ready = lambda: True
        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        _wait_until(app, lambda: window._stream is not None, 'the stream address')
        # Asking for the address and starting the player are one start: one watch, still running.
        assert len(created) == 1
        assert window._start_watch is created[0]
        assert not created[0]._stopped.is_set()

        window.stop_playback()
        manager = window.cast_manager
        monkeypatch.setattr(type(manager), 'is_connected', property(lambda _self: True))
        monkeypatch.setattr(manager, 'play_channel', lambda *_args: False)
        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        # The cast device reports how the channel starts; no watch on this server.
        assert len(created) == 1
        assert window._start_watch is None
    finally:
        window.close()
        app.processEvents()


def test_stream_address_failure_shows_over_the_player(monkeypatch, tmp_path):
    app, ui, window, _fake_player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()

        class Backend:
            def stream_url(self, channel, profile=None):
                raise RuntimeError('No such channel')

        window.get_backend = lambda: Backend()
        window.servers = []
        window.play_channel_by_data(ui.Channel(uuid='news', name='News'))
        _wait_until(app, lambda: not window._awaiting_playback, 'the failure')
        # Shown over the player too, where it is seen in fullscreen.
        assert window.playback_spinner.isVisible()
        assert window.playback_spinner.showing_problem()
        assert 'No such channel' in window.playback_spinner.accessibleName()
    finally:
        window.close()
        app.processEvents()


def _make_background_player(monkeypatch, tmp_path):
    # These tests exercise window lifetime, without an OpenGL renderer. The
    # stand-in player does not install mpv's render context on the real surface.
    def prepare(ui):
        monkeypatch.setattr(ui.TVHeadendClient, '_new_video_surface', lambda self: ui.QWidget())
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, keep_place=False: None)
    return _make_player(monkeypatch, tmp_path, prepare=prepare)


@pytest.mark.parametrize('error', ['', 'Backend cleanup failed: command timed out'])
@pytest.mark.parametrize('primary_instance', [False, True])
def test_close_waits_asynchronously_for_windows_backend_cleanup(
        monkeypatch, tmp_path, error, primary_instance):
    from PyQt6.QtCore import QTimer
    from tvhplayer.wslc_builtin_supervisor import WslcBuiltinSupervisor

    app, ui, window, player = _make_background_player(monkeypatch, tmp_path)
    supervisor = WslcBuiltinSupervisor(tmp_path / 'backend', tmp_path, parent=window)

    class Worker:
        def join(self, *args, **kwargs):
            pytest.fail('The window must not wait for the backend thread')

    supervisor._thread = Worker()
    supervisor._status = 'running'
    window.builtin = supervisor
    monkeypatch.setattr(window, '_confirm_quit', lambda: True)
    closed = []
    monkeypatch.setattr(player, 'close', lambda: closed.append('player'))
    quits = []
    monkeypatch.setattr(app, '_tvhplayer_instance', object() if primary_instance else None, raising=False)
    monkeypatch.setattr(app, 'quit', lambda: quits.append(True))
    window._on_playback_started()
    assert window.hw_check_timer.isActive() and window.hw_check_late_timer.isActive()
    assert window.tasks_pane.update_timer.isActive()
    tasks = []
    monkeypatch.setattr(window.tasks_pane, '_fetch_server_tasks', lambda: tasks.append('fetch'))
    monkeypatch.setattr(window.tasks_pane, '_redraw', lambda: tasks.append('redraw'))
    window.show()
    try:
        assert not window.close()
        assert window._closing and supervisor._cancel.is_set()
        assert not closed and not quits
        assert not player._playing and not window._playback_active
        assert not window.hw_check_timer.isActive() and not window.hw_check_late_timer.isActive()
        assert not window.tasks_pane.update_timer.isActive()
        # Already-queued timer and server results cannot restart work while
        # the supervisor is still stopping its container.
        window._on_playback_started()
        window.tasks_pane.refresh()
        window.tasks_pane._on_server_fetched(window.tasks_pane._generation, [], None)
        assert not tasks and not window.hw_check_timer.isActive()
        assert not window.close()  # Repeated close cannot bypass pending cleanup.
        pulses = []
        QTimer.singleShot(0, lambda: pulses.append(True))
        app.processEvents()
        assert pulses and not closed and not quits
        supervisor._completed.emit(error)
        app.processEvents()
        assert closed == ['player']
        assert supervisor.last_error == error
        assert window._close_resources_done
        assert quits == ([True] if primary_instance else [])
        assert window.close()
        assert closed == ['player']
    finally:
        if supervisor._thread is not None:
            supervisor._completed.emit('')
        window.close()
        app.processEvents()


def test_late_tasks_read_closes_its_backend_on_the_worker_during_quit(monkeypatch, tmp_path):
    import threading

    app, ui, window, player = _make_background_player(monkeypatch, tmp_path)
    panel = window.tasks_pane
    closed, delivered = [], []
    panel._backend_key = []
    panel._backend = types.SimpleNamespace(
        list_dvr_entries=lambda: [], close=lambda: closed.append(threading.current_thread()))
    panel._server_fetched.connect(lambda *_: delivered.append(True))
    window._closing = True
    worker = threading.Thread(target=panel._read_server_entries, args=(panel._generation, {}), daemon=True)
    try:
        worker.start()
        worker.join(2)
        assert not worker.is_alive()
        app.processEvents()
        assert closed == [worker] and not delivered
        assert panel._backend is None
    finally:
        window._closing = False
        window.close()
        app.processEvents()


@pytest.mark.parametrize('failure', ['poll', 'auth', 'constructor'])
def test_stopped_log_watcher_does_not_report_shutdown_disconnect(monkeypatch, capsys, failure):
    import tvhplayer.tvhplayer as ui

    watch = ui.ServerLogWatch({'url': 'http://example.test:9981'})
    notes, lines, closed = [], [], []
    watch.note.connect(notes.append)
    watch.lines.connect(lines.append)

    class Feed:
        def __init__(self, server):
            if failure == 'constructor':
                watch.stop()
                raise RuntimeError('closed during construction')

        def poll(self):
            watch.stop()
            if failure == 'auth':
                raise ui.TvhAuthError('connection closed')
            raise RuntimeError('Remote end closed connection without response')

        def close(self):
            closed.append(True)

    monkeypatch.setattr(ui, 'ServerLogFeed', Feed)
    watch._run()
    assert notes == lines == []
    assert 'Server log unavailable' not in capsys.readouterr().out
    assert closed == ([] if failure == 'constructor' else [True])


def test_log_watcher_reports_a_real_connection_failure(monkeypatch, capsys):
    import tvhplayer.tvhplayer as ui

    watch = ui.ServerLogWatch({'url': 'http://example.test:9981'})
    watch.RETRY_SECONDS = 0
    notes, closed = [], []
    watch.note.connect(notes.append)

    class Feed:
        polls = 0

        def __init__(self, server):
            pass

        def poll(self):
            self.polls += 1
            if self.polls == 1:
                raise RuntimeError('server unreachable')
            return types.SimpleNamespace(admin=False, lines=[])

        def close(self):
            closed.append(True)

    monkeypatch.setattr(ui, 'ServerLogFeed', Feed)
    watch._run()
    assert 'Server log unavailable: server unreachable' in capsys.readouterr().out
    assert notes[0] == 'Cannot reach the server. Trying again every few seconds.'
    assert closed == [True]


def test_windows_backend_that_already_stopped_does_not_defer_close(monkeypatch, tmp_path):
    from tvhplayer.wslc_builtin_supervisor import WslcBuiltinSupervisor

    app, ui, window, player = _make_background_player(monkeypatch, tmp_path)
    window.builtin = WslcBuiltinSupervisor(tmp_path / 'backend', tmp_path, parent=window)
    monkeypatch.setattr(window, '_confirm_quit', lambda: True)
    closed = []
    monkeypatch.setattr(player, 'close', lambda: closed.append(True))
    assert window.close()
    assert window._close_resources_done and closed == [True]
    assert window.close()
    assert closed == [True]
    app.processEvents()


def test_background_close_preserves_server_and_recording_jobs(monkeypatch, tmp_path):
    app, ui, window, player = _make_background_player(monkeypatch, tmp_path)
    stops = []
    window.builtin = types.SimpleNamespace(status='running', shut_down=lambda: stops.append('server'))
    recorder = types.SimpleNamespace(is_running=True, file_path='/tmp/recording.ts',
                                     stop=lambda: stops.append('recording'))
    window.local_jobs = [ui.LocalJob(recorder, types.SimpleNamespace(name='One'))]
    window.config['keep_builtin_running'] = True
    window.background.granted = True
    monkeypatch.setattr(window.background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(window, '_confirm_quit', lambda: pytest.fail('close-to-background must not ask to quit'))
    window.show()
    try:
        window.close()
        app.processEvents()
        assert window.background.hidden
        assert not window.isVisible()
        assert not window.isMinimized()
        assert not window._closing
        assert stops == []
        assert window._awake_timer.isActive()
        assert window._guide_timer.isActive()
        assert not window._metadata_timer.isActive()
        window.background.show_window()
        assert window.isVisible()
        assert window._metadata_timer.isActive()
        assert stops == []
    finally:
        monkeypatch.setattr(window, '_confirm_quit', lambda: True)
        window.background.quit()
        app.processEvents()
    assert stops == ['server', 'recording']


def test_background_quit_cancel_allows_subsequent_close_to_hide(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    window.builtin = types.SimpleNamespace(status='running', shut_down=lambda: None)
    window.config['keep_builtin_running'] = True
    window.background.granted = True
    monkeypatch.setattr(window.background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(window, '_confirm_quit', lambda: False)
    try:
        window.background.quit()
        assert window.isVisible()
        assert not window.background.quitting
        assert window._metadata_timer.isActive()
        window.close()
        assert window.background.hidden
    finally:
        monkeypatch.setattr(window, '_confirm_quit', lambda: True)
        window.background.quit()
        app.processEvents()


def test_background_permission_pending_does_not_hide_or_stop_server(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    stops = []
    window.builtin = types.SimpleNamespace(status='running', shut_down=lambda: stops.append(True))
    window.config['keep_builtin_running'] = True
    window.background.granted = False
    requested = []
    monkeypatch.setattr(window.background, 'set_enabled', requested.append)
    window.show()
    try:
        window.close()
        assert window.isVisible()
        assert not window.background.hidden
        assert requested == [True]
        assert stops == []
    finally:
        window._confirm_quit = lambda: True
        window.background.quit()
        app.processEvents()


def test_background_setting_and_denial_are_saved_truthfully(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    window.builtin = types.SimpleNamespace(status='stopped', is_running=lambda: False, shut_down=lambda: None)
    from tvhplayer.settings_dialog import SettingsDialog
    monkeypatch.setattr(window.background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *a: None)
    dialog = SettingsDialog(window, window)
    try:
        window.background.granted = True
        dialog.background_check.setChecked(True)
        assert window.config['keep_builtin_running']
        window.background._permission(False, 'Denied')
        assert not window.config['keep_builtin_running']
        assert not dialog.background_check.isChecked()
        assert 'quits' in dialog.background_check.toolTip()
    finally:
        dialog.close()
        window.close()
        app.processEvents()


def test_background_permission_grant_completes_pending_close(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    window.builtin = types.SimpleNamespace(status='running', shut_down=lambda: None)
    window.config['keep_builtin_running'] = True
    background = window.background
    background.granted = False
    monkeypatch.setattr(background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(background, 'set_enabled', lambda enabled: setattr(background, 'pending', enabled))
    window.show()
    try:
        window.close()
        assert background.pending and window.isVisible()
        background._permission(True, '')
        assert background.hidden and not window.isVisible()
    finally:
        window._confirm_quit = lambda: True
        background.quit()
        app.processEvents()


def test_background_explicit_quit_survives_async_recording_lookup(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    stopped = []
    window.builtin = types.SimpleNamespace(
        status='running', is_running=lambda: True, shut_down=lambda: stopped.append(True))
    window.config['keep_builtin_running'] = True
    window.background.granted = True
    monkeypatch.setattr(window.background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(window, '_start_quit_lookup', lambda: setattr(window, '_quit_lookup_call', object()))
    window.show()
    window.close()
    assert window.background.hidden
    window.background.quit()
    assert window.background.quitting and not window._closing
    assert window.isVisible()
    assert not stopped
    # The real server call closes the window again once it has its answer.
    window._quit_lookup_call = None
    window._quit_lookup = ([], [], False)
    window.close()
    app.processEvents()
    assert window._closing
    assert stopped == [True]


def test_stopped_server_does_not_leave_idle_app_hidden(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    stopped = []
    window.builtin = types.SimpleNamespace(
        status='stopped', is_running=lambda: False, shut_down=lambda: stopped.append(True))
    window.config['keep_builtin_running'] = True
    window.close()
    app.processEvents()
    assert window._closing and not window.background.hidden
    assert stopped == [True]


def test_login_startup_setting_is_independent_and_registration_failure_is_visible(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    from tvhplayer.settings_dialog import SettingsDialog
    from tvhplayer.core import autostart
    applied = []
    window.builtin = None  # App startup is available without a packaged server.
    window.background.flatpak = False
    monkeypatch.setattr(autostart, 'set_enabled', applied.append)
    messages = []
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *args: messages.append(args[2]))
    dialog = SettingsDialog(window, window)
    try:
        assert not dialog.login_check.isChecked()
        dialog.login_check.setChecked(True)
        assert applied == [True]
        assert window.config['start_at_login']
        assert not window.config['builtin_autostart']
        assert not window.config['keep_builtin_running']  # Existing explicit opt-out is preserved.
        dialog.login_check.setChecked(False)
        assert applied == [True, False]
        def fail(enabled):
            raise OSError('Registration cannot be written')
        monkeypatch.setattr(autostart, 'set_enabled', fail)
        dialog.login_check.setChecked(True)
        assert not window.config['start_at_login']
        assert not dialog.login_check.isChecked()
        assert 'cannot be written' in dialog.login_check.toolTip()
        assert messages
    finally:
        dialog.close()
        window.close()
        app.processEvents()


@pytest.mark.parametrize('autostart_granted,background_granted', [(True, True), (False, True), (True, False)])
def test_login_startup_checks_flatpak_grants_independently(monkeypatch, tmp_path,
                                                        autostart_granted, background_granted):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    background = window.background
    background.flatpak = True
    background.granted = False
    requests = []
    background.portal = types.SimpleNamespace(
        succeeded=True, autostart=autostart_granted,
        request=lambda **options: requests.append(options), cancel=lambda: None)
    monkeypatch.setattr(background, '_ensure_tray', lambda: None)
    monkeypatch.setattr(ui.QMessageBox, 'warning', lambda *args: None)
    try:
        background.set_starts_at_login(True)
        assert background.pending
        assert not window.config['start_at_login']  # No optimistic checkbox/save.
        assert requests[0]['autostart'] is True
        background._permission(background_granted, 'Permission denied')
        assert window.config['start_at_login'] is autostart_granted
        assert not background.pending
        if not autostart_granted or not background_granted:
            assert background.startup_problem
        if not background_granted:
            assert not window.config['keep_builtin_running']
    finally:
        window.close()
        app.processEvents()


def test_background_permission_refresh_keeps_flatpak_login_registration(monkeypatch, tmp_path):
    app, ui, window, _player = _make_background_player(monkeypatch, tmp_path)
    window.builtin = types.SimpleNamespace(status='stopped', is_running=lambda: False, shut_down=lambda: None)
    background = window.background
    background.flatpak = True
    background.granted = False
    window.config['start_at_login'] = True
    requests = []
    background.portal = types.SimpleNamespace(request=lambda **options: requests.append(options), cancel=lambda: None)
    try:
        background.set_enabled(True)
        assert requests[0]['autostart'] is True
    finally:
        window._confirm_quit = lambda: True
        window.background.quit()
        app.processEvents()


def test_hidden_login_loads_the_last_server_without_play_on_start(monkeypatch, tmp_path):
    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({'play_on_start': True, 'builtin_autostart': False}))
    calls = []
    def prepare(ui):
        monkeypatch.setattr(ui.TVHeadendClient, '_new_video_surface', lambda self: ui.QWidget())
        monkeypatch.setattr(ui.TVHeadendClient, 'fetch_channels', lambda self, **kwargs: calls.append('fetch'))
        monkeypatch.setattr(ui, 'find_bundled_binary', lambda: tmp_path / 'tvheadend')
        monkeypatch.setattr(ui.BuiltinSupervisor, 'start', lambda self: calls.append('server'))
    app, ui, window, player = _make_player(monkeypatch, tmp_path, prepare=prepare, start_hidden=True)
    try:
        window.background.start_hidden()
        assert not window.isVisible()
        assert window.background.hidden
        assert not window._play_on_start
        assert calls == ['fetch']
        window.background.show_window()
        assert window.isVisible()
        assert calls == ['fetch']
    finally:
        window._confirm_quit = lambda: True
        window.background.quit()
        app.processEvents()


def _dvr(name, status='Completed', start=1000, **extra):
    from tvhplayer.core.models import DvrEntry

    return DvrEntry(uuid=name, title=name, channel_name='BBC', start=start, duration=60, status=status, **extra)


class _SlowToFinishRecorder:
    """A recorder whose file takes a while to complete after the stop."""

    stops_in_background = True
    stall_count = 0
    started_at = 50

    def __init__(self, path):
        import threading

        self.file_path = str(path)
        self.is_running = True
        self.gate = threading.Event()
        self.stops = 0

    def stop(self):
        self.stops += 1
        self.is_running = False
        assert self.gate.wait(10)


def test_stopping_a_local_recording_waits_for_its_file_without_freezing(monkeypatch, tmp_path):
    import time

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    path = tmp_path / 'show.mp4'
    path.write_bytes(b'x' * 100)
    recorder = _SlowToFinishRecorder(path)
    job = ui.LocalJob(recorder, types.SimpleNamespace(name='One'))
    job.end = time.time() + 600
    window.local_jobs = [job]
    converted = []
    window.converts_after_recording = lambda: True
    window.convert_for_editing = lambda path, automatic=False: converted.append(path)
    pane = window.tasks_pane
    pane.update_timer.stop()
    try:
        started = time.monotonic()
        window.stop_local_recording(job)
        assert time.monotonic() - started < 1
        assert not job.is_running
        task = next(task for task in pane._tasks if task['kind'] == 'Local')
        assert (task['status'], task['bucket']) == ('Finishing', 'finishing')
        assert pane.status_combo.currentText() == 'Active' and len(_task_texts(pane)) == 1
        pane.task_list.setCurrentRow(0)
        assert not pane.action_btn.isEnabled()
        # Stopped again, it is not stopped twice, and an unfinished file is not converted.
        window.stop_local_recording(job)
        assert recorder.stops <= 1 and converted == []

        recorder.gate.set()
        _wait_until(app, lambda: job.finishing is None, 'the end of the recording')
        assert recorder.stops == 1 and converted == [str(path)]
        task = next(task for task in pane._tasks if task['kind'] == 'Local')
        assert task['status'] == 'Completed'
    finally:
        recorder.gate.set()
        window.close()
        app.processEvents()


def test_quitting_waits_for_a_recording_being_finished(monkeypatch, tmp_path):
    import threading

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    recorder = _SlowToFinishRecorder(tmp_path / 'show.mp4')
    job = ui.LocalJob(recorder, None)
    window.local_jobs = [job]
    window.converts_after_recording = lambda: True
    window.convert_for_editing = lambda *_a, **_k: pytest.fail('converted while quitting')
    window.stop_local_recording(job)
    thread = job.finishing
    threading.Timer(0.3, recorder.gate.set).start()
    window.close()
    assert not thread.is_alive() and recorder.stops == 1
    app.processEvents()


def test_a_local_recording_that_broke_off_is_listed_as_failed(monkeypatch, tmp_path):
    from tvhplayer.core.recorder import RecorderStatus

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    path = tmp_path / 'show.ts'
    path.write_bytes(b'x')

    class Recorder:
        is_running = False
        file_path = str(path)
        started_at = 50

        def status(self):
            return RecorderStatus(file_path=str(path), exists=True, size=1, elapsed=30, running=False,
                                  stalled=False, return_code=1, stderr='warning\nServer returned 404\n')

        def stop(self):
            pass

    shown = []
    monkeypatch.setattr(ui.QMessageBox, 'critical', lambda *args: shown.append(args[2]))
    job = ui.LocalJob(Recorder(), types.SimpleNamespace(name='One'))
    job.end = 1
    window.local_jobs = [job]
    try:
        window.check_recording_status()
        window.check_recording_status()
        assert len(shown) == 1 and 'Server returned 404' in shown[0]
        task = next(task for task in window.tasks_pane._tasks if task['kind'] == 'Local')
        assert task['status'] == 'Failed' and 'Server returned 404' in task['detail']
    finally:
        window.close()
        app.processEvents()


def test_tasks_list_failed_server_recordings_under_completed(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    pane = window.tasks_pane
    pane.update_timer.stop()
    try:
        pane._apply_server_entries([
            _dvr('Good'), _dvr('Missed', 'Time missed', start=2000), _dvr('Odd', 'Completed', start=500, errorcode=1),
        ])
        pane._redraw()
        assert _task_texts(pane) == []
        pane.status_combo.setCurrentText('Completed')
        assert [_task_at(pane, row)['title'] for row in range(3)] == ['Missed', 'Good', 'Odd']
        assert _task_at(pane, 0)['status'] == 'Failed' and 'Time missed' in _task_at(pane, 0)['detail']
        pane.task_list.setCurrentRow(0)
        assert not pane.action_btn.isEnabled()
    finally:
        window.close()
        app.processEvents()


def test_a_tasks_refresh_keeps_the_place_and_the_selection(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    pane = window.tasks_pane
    pane.update_timer.stop()
    entries = [_dvr(f'Show {number}', start=100000 - number * 100) for number in range(200)]
    try:
        window.show()
        window._open_tasks_pane()
        pane.status_combo.setCurrentText('All')
        pane._apply_server_entries(entries)
        pane._redraw()
        app.processEvents()
        bar = pane.task_list.verticalScrollBar()
        assert bar.maximum() > 0
        place = bar.maximum() // 2
        bar.setValue(place)
        pane._apply_server_entries(entries)
        pane._redraw()
        app.processEvents()
        assert bar.value() == place
        # Also when a recording is added, with a selected row out of sight.
        pane.task_list.setCurrentRow(0)
        bar.setValue(place)
        pane._apply_server_entries(entries + [_dvr('Oldest', start=1)])
        pane._redraw()
        app.processEvents()
        assert bar.value() == place and pane.task_list.count() == 201
        assert pane.selected_task()['title'] == 'Show 0'
    finally:
        window.close()
        app.processEvents()


def test_a_reconnected_server_does_not_reopen_a_closed_tasks_pane(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    pane = window.tasks_pane
    pane.update_timer.stop()
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window.synced_recordings = lambda server: ('synced', [_dvr('Old', 'Scheduled', sched_status='scheduled')])
    ready = [True]
    window._server_requests_ready = lambda: ready[0]
    try:
        window.show()
        pane.refresh()
        pane.close_btn.click()
        ready[0] = False
        pane.refresh()
        ready[0] = True
        pane.refresh()
        app.processEvents()
        assert not pane.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_tasks_and_pane_widths_are_remembered(monkeypatch, tmp_path):
    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    window.show()
    app.processEvents()
    window.tasks_action.trigger()
    app.processEvents()
    total = sum(window.splitter.sizes())
    # Not the default 300 and 260, and narrow enough for the 800 px offscreen screen.
    window.splitter.setSizes([285, total - 285 - 230, 230])
    window.splitter.splitterMoved.emit(285, 1)
    app.processEvents()
    left, _middle, tasks = window.splitter.sizes()
    window.close()
    app.processEvents()

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    window.show()
    for _ in range(5):
        app.processEvents()
    assert window.tasks_pane.isVisible() and window.tasks_action.isChecked()
    # The 800 px offscreen screen is too narrow for all three at these widths.
    window.resize(1200, 700)
    app.processEvents()
    window._restore_pane_widths()
    app.processEvents()
    # Fonts decide how narrow the panes can get, so a few pixels may be missing; the default is 300 and 260.
    assert abs(window.splitter.sizes()[0] - left) <= 8 and abs(window.splitter.sizes()[2] - tasks) <= 8
    # Dragged while Tasks is closed, the channel list's width is kept and Tasks keeps its own.
    window.tasks_pane.close_btn.click()
    window._remember_pane_widths()
    assert abs(window.config['pane_widths'][2] - tasks) <= 8
    window.close()
    app.processEvents()

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        window.show()
        # Closed last time: a recording already scheduled does not open it, a new one does.
        pane = window.tasks_pane
        pane.update_timer.stop()
        old = _dvr('Old', 'Scheduled', sched_status='scheduled')
        pane._generation += 1
        pane.clear_server_tasks()
        pane._startup_checked = False
        pane._on_server_fetched(pane._generation, [old], None)
        app.processEvents()
        assert not pane.isVisible()
        pane._on_server_fetched(pane._generation, [old, _dvr('New', 'Scheduled', sched_status='scheduled')], None)
        assert pane.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_playlists_update_themselves_one_at_a_time(monkeypatch, tmp_path):
    from PyQt6.QtCore import QObject, pyqtSignal
    from tvhplayer.core.playlist_sync import PlaylistSource, SyncResult, server_key

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window._playlist_update_timer.stop()
    started = []

    class Job(QObject):
        done = total = 0
        activity = staticmethod(lambda: 'updating…')

        finished = pyqtSignal(str, object)
        failed = pyqtSignal(str)

        def __init__(self, _host, source, server, parent=None):
            super().__init__(parent)
            self.source, self.server, self.running, self.result = source, server, False, None
            self.action = 'add'

        def start(self):
            self.running = True
            started.append(self)

        def is_running(self):
            return self.running

        def is_writing(self):
            return self.running

        def cancel(self):
            self.running = False

        def shutdown(self, _timeout):
            return True

        def dispose(self):
            pass

        def end(self, result=None):
            self.running, self.result = False, result
            if result is None:
                self.failed.emit('The server is off')
            else:
                self.finished.emit('done', [])

    monkeypatch.setattr(ui, 'PlaylistJob', Job)
    server = {'name': 'tv', 'url': 'http://tv:9981', 'protocol': 'http'}
    window.servers = [server]
    key = server_key(server)
    window.config['playlists'] = [
        PlaylistSource(name, f'http://example.com/{name}', where, update_every=every).to_dict()
        for name, where, every in (
            ('never', key, ''), ('gone', 'http://removed', 'daily'), ('one', key, 'daily'), ('two', key, 'start'))
    ]
    reloads = []
    window.is_current_server = lambda _server: True
    window.fetch_channels = lambda keep_place=False: reloads.append(keep_place)
    try:
        window._update_due_playlist()
        window._update_due_playlist()
        assert [job.source.name for job in started] == ['one']
        started[0].end()
        assert window._playlist_jobs == [] and window.statusbar.currentMessage() != 'The server is off'
        # The one that failed is left alone for a while; the next has its turn.
        window._update_due_playlist()
        assert [job.source.name for job in started] == ['one', 'two']
        started[1].end(SyncResult())
        assert reloads == []
        window._update_due_playlist()
        assert len(started) == 2
        window._playlist_retry.clear()
        window._update_due_playlist()
        started[2].end(SyncResult(added=1))
        # Whoever is looking at the list keeps their place.
        assert reloads == [True]

        # The built-in server is not started just for this.
        builtin = {'name': 'Built-in Server', 'builtin': True, 'url': '', 'protocol': 'htsp'}
        window.server_for_playlist = lambda _source: builtin
        window.builtin = None
        window._playlist_retry.clear()
        window._update_due_playlist()
        assert len(started) == 3
    finally:
        window.close()
        app.processEvents()


def _subtitle_menus(window):
    window._fill_playback_menu(window.playback_menu)
    subtitles = next(a.menu() for a in window.playback_menu.actions() if a.text() == '&Subtitles')
    return subtitles, {a.text(): a.menu() for a in subtitles.actions() if a.menu() is not None}


def test_subtitles_can_be_moved_resized_and_shifted(monkeypatch, tmp_path):
    app, _ui, window, player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    try:
        assert player.subtitle_look == (1.0, 100)
        _menu, menus = _subtitle_menus(window)
        assert not menus['&Timing'].isEnabled()
        menus['Text Si&ze'].actions()[2].trigger()
        menus['&Position'].actions()[1].trigger()
        assert player.subtitle_look == (1.5, 90)
        assert (window.config['subtitle_scale'], window.config['subtitle_position']) == (1.5, 90)

        player.spu = [(5, b'English')]
        _menu, menus = _subtitle_menus(window)
        assert menus['Text Si&ze'].actions()[2].isChecked()
        earlier, later, reset = menus['&Timing'].actions()
        assert not reset.isEnabled()
        later.trigger()
        assert player.delay == 0.5 and window.status_label.text() == 'Subtitles 0.5 s later'
        _menu, menus = _subtitle_menus(window)
        menus['&Timing'].actions()[2].trigger()
        assert player.delay == 0
    finally:
        window.close()
        app.processEvents()


def test_a_track_chosen_from_the_last_channels_menu_is_ignored(monkeypatch, tmp_path):
    app, _ui, window, player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    try:
        player.audio, player.audio_id = [(1, b'English'), (2, b'French')], 1
        player.spu = [(5, b'English')]
        subtitles, menus = _subtitle_menus(window)
        audio = next(a.menu() for a in window.playback_menu.actions() if a.text() == '&Audio Track')
        later = menus['&Timing'].actions()[1]
        window._play_generation += 1
        audio.actions()[1].trigger()
        subtitles.actions()[1].trigger()
        later.trigger()
        assert (player.audio_id, player.spu_id, player.delay) == (1, -1, 0.0)
    finally:
        window.close()
        app.processEvents()


def test_subtitles_the_player_cannot_show_are_reported(monkeypatch, tmp_path):
    app, _ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        window._playback_active = True
        player.spu_id = 5
        window._check_subtitles(window._play_generation)
        assert "can't be shown" not in window.status_label.text()
        # mpv turns a track off when it has no decoder for it.
        player.spu_id = -1
        window._check_subtitles(window._play_generation - 1)
        assert "can't be shown" not in window.status_label.text()
        window._check_subtitles(window._play_generation)
        assert window.status_label.text() == "These subtitles can't be shown"
    finally:
        window._playback_active = False
        window.close()
        app.processEvents()


def test_a_servers_own_languages_win_over_those_in_settings(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, _ui, window, player = _make_player(monkeypatch, tmp_path)
    try:
        window.set_language('audio_language', 'fr')
        window.set_language('subtitle_language', 'de')
        assert window._languages_for({'name': 'old'}) == ('fr', 'de')
        assert window._languages_for({'audio_language': 'en', 'subtitle_language': None}) == ('en', 'de')
        assert window._languages_for({'audio_language': '', 'subtitle_language': 'off'}) == ('', 'off')
        window.current_server = lambda: {'name': 'tv', 'url': 'http://tv', 'audio_language': 'es'}
        window._play_stream(Channel(uuid='c', name='One'), 'http://tv/stream')
        assert player.languages == ('es', 'de')
    finally:
        window.close()
        app.processEvents()


def test_a_servers_languages_are_kept_without_loading_its_channels_again(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        login = {'url': 'http://tv:9981', 'protocol': 'http'}
        window.servers = [dict(login, name='one', username='a'), dict(login, name='two', username='b')]
        loaded, saves = [], []
        monkeypatch.setattr(window, 'fetch_channels', lambda *_args, **_kwargs: loaded.append(True))
        monkeypatch.setattr(window, 'save_config', lambda: saves.append(True))
        # Two logins on one server: the one meant gets it.
        window.set_server_language(dict(window.servers[1]), 'audio_language', 'de')
        assert [server.get('audio_language') for server in window.servers] == [None, 'de'] and len(saves) == 1
        window.set_server_language(window.servers[1], 'audio_language', 'de')
        window.set_server_language({'name': 'gone', 'url': 'http://gone:9981'}, 'audio_language', 'fr')
        assert len(saves) == 1 and not loaded
        window.set_server_language(window.servers[1], 'audio_language', None)
        assert window.servers[1]['audio_language'] is None and len(saves) == 2
    finally:
        window.close()
        app.processEvents()


def test_playlist_edits_reach_the_server_when_it_can_be_asked(monkeypatch, tmp_path):
    from tests.test_playlist_dialogs import FakeAdmin
    from tvhplayer.core.playlist_sync import PlaylistSource, server_key, source_key

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window._playlist_update_timer.stop()
    monkeypatch.setitem(ui.PlaylistJob._save.__globals__, 'TvhAdmin', FakeAdmin)
    server = {'name': 'tv', 'url': 'http://tv.edit:9981', 'protocol': 'http'}
    monkeypatch.setattr(FakeAdmin, 'servers', {
        server['url']: {'networks': {'net': {'networkname': 'Sport'}}, 'muxes': {}}})
    window.servers = [server]
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', server_key(server), network_uuid='net')
    window.store_playlist_source(source.to_dict())
    network = FakeAdmin.servers[server['url']]['networks']['net']

    def saved():
        return window.playlist_sources()[0]

    def edit(name):
        changed = saved()
        changed.edit(name=name)
        return window.save_playlist_settings(saved(), changed, server)

    try:
        assert edit('Football') is not None and saved().name == 'Football'
        _wait_until(app, lambda: not window._playlist_jobs, 'the rename')
        assert network['networkname'] == 'Football' and saved().applied is None

        # While an update runs, the edit is saved and waits its turn, once.
        window._busy_playlists.add(source_key(source))
        first = edit('Tennis')
        assert edit('Golf') is first and saved().name == 'Golf' and network['networkname'] == 'Football'
        window.release_playlist(source)
        _wait_until(app, lambda: not window._playlist_jobs, 'the waiting rename')
        assert network['networkname'] == 'Golf' and saved().applied is None

        # The server is off: kept, and sent later without another edit.
        def off(_self):
            raise ui.TvhError('off')

        with monkeypatch.context() as patch:
            patch.setattr(FakeAdmin, 'check_admin', off)
            edit('Rugby')
            _wait_until(app, lambda: not window._playlist_jobs, 'the failed rename')
        assert saved().name == 'Rugby' and saved().applied['name'] == 'Golf'
        window._update_due_playlist()
        assert not window._playlist_jobs
        window._playlist_retry.clear()
        window._update_due_playlist()
        _wait_until(app, lambda: not window._playlist_jobs, 'the later rename')
        assert network['networkname'] == 'Rugby' and saved().applied is None
        window._playlist_retry.clear()
        window._update_due_playlist()
        assert not window._playlist_jobs

        # The built-in server is not started for it.
        window.builtin = None
        with monkeypatch.context() as patch:
            patch.setattr(ui, 'is_builtin_server', lambda _server: True)
            assert edit('Chess') is None and saved().name == 'Chess'
    finally:
        window.close()
        app.processEvents()


def test_the_status_bar_says_how_far_a_channel_check_is(monkeypatch, tmp_path):
    from tvhplayer.core.playlist_sync import PlaylistSource

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    server = {'name': 'tv', 'url': 'http://tv'}
    opened = []
    monkeypatch.setattr(window, 'manage_sources', lambda *_a: opened.append(True))

    def job(name, action, running=True):
        made = ui.PlaylistJob(window, PlaylistSource(name, f'http://example.com/{name}', 'http://tv'), server, action=action)
        made._busy = running
        window.keep_playlist_job(made)
        return made

    try:
        assert window.playlist_activity.isHidden() and not window._playlist_watch.isActive()
        first = job('Sport', ui.PlaylistJob.CHECK)
        assert window._playlist_watch.isActive()
        window._show_playlist_activity()
        assert window.playlist_activity.text() == 'Checking channels…' and not window.playlist_activity.isHidden()
        first.progress.emit(1200, 5000)
        second = job('News', ui.PlaylistJob.CHECK, running=False)
        window._show_playlist_activity()
        assert window.playlist_activity.text() == 'Checking channels: 1,200 of 5,000 (24%), 1 more playlist to go'
        assert first.activity() == 'checking 1,200 of 5,000 (24%)' and second.activity() == 'waiting to be checked'
        assert window.playlist_job(first.source) is first
        window.playlist_activity.click()
        assert opened == [True]

        for ended in (first, second):
            ended._busy = False
            window._playlist_job_ended(ended)
        assert window.playlist_activity.isHidden() and not window._playlist_watch.isActive()
        update = job('Fun & Games', ui.PlaylistJob.SYNC)
        update.progress.emit(3, 10)
        window._show_playlist_activity()
        assert window.playlist_activity.text() == 'Fun && Games: updating 3 of 10 (30%)'
        update._busy = False
        window._playlist_job_ended(update)
    finally:
        window.close()
        app.processEvents()


def test_an_ended_subscription_is_found_and_shown(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.playlist import AccountInfo
    from tvhplayer.core.playlist_sync import PlaylistSource

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window._playlist_update_timer.stop()
    now = time.time()
    asked, answers = [], [None, AccountInfo(1, int(now) - 86400 * 3, 'expired')]

    def read(location, headers):
        asked.append((location, headers))
        return answers.pop(0)

    monkeypatch.setattr(ui, 'read_account', read)
    account = 'http://xt.example/get.php?username=u&password=p'
    window.store_playlist_source(PlaylistSource('Plain', 'http://example.com/a.m3u', 'http://tv').to_dict())
    window.store_playlist_source(PlaylistSource(
        'Sport', account, 'http://tv', request_headers={'User-Agent': 'VLC'}, muxes={'a': 'm'}).to_dict())

    def ask():
        window._ask_due_account()
        _wait_until(app, lambda: window._account_task is None, 'the answer')

    try:
        ask()
        # No answer: nothing is claimed, and it is not asked again at once.
        assert asked == [(account, {'User-Agent': 'VLC'})] and window.playlist_warning.isHidden()
        ask()
        assert len(asked) == 1
        window._account_retry.clear()
        ask()
        assert len(asked) == 2 and not window.playlist_warning.isHidden()
        assert window.playlist_warning.text().startswith('Sport expired on ')
        assert window.playlist_sources()[1].muxes == {'a': 'm'}
        # Asked once a day.
        window._account_retry.clear()
        ask()
        assert len(asked) == 2
        window.forget_playlist_source(window.playlist_sources()[1].to_dict())
        assert window.playlist_warning.isHidden()
    finally:
        window.close()
        app.processEvents()


def test_every_settings_page_has_an_icon_in_the_color_of_its_text(monkeypatch, tmp_path):
    from PyQt6.QtGui import QColor
    from tvhplayer.settings_widgets import ICON_ROLE

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        dialog = window.show_settings()
        nav = dialog.nav
        paths = [Path(nav.item(row).data(ICON_ROLE)) for row in range(nav.count())]
        assert len(set(paths)) == nav.count() and set(dialog.PAGE_ICONS) >= {title for title, _ in dialog.PAGES}
        for name in dialog.PAGE_ICONS.values():
            assert 'currentColor' in (window.icons_dir / name).read_text(encoding='utf-8')
        delegate = nav.itemDelegate()
        for color in ('#ff0000', '#00ff00'):
            image = delegate._icon(str(paths[0]), QColor(color)).pixmap(20, 20).toImage()
            colors = {image.pixelColor(x, y).name() for x in range(20) for y in range(20)
                      if image.pixelColor(x, y).alpha() == 255}
            assert colors == {color}
        # A missing file leaves the text alone.
        nav.item(0).setData(ICON_ROLE, str(tmp_path / 'gone.svg'))
        nav.grab()
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize("scale, stretch", [(1.4, 100), (1.0, 170), (1.2, 200)])
def test_server_management_leaves_every_field_its_whole_height(monkeypatch, tmp_path, scale, stretch):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    dialog = ui.TvSourcesDialog(window)
    dialog._test_server = lambda *_args: None
    try:
        # A larger font needs more than the fixed minimum, as the Organic theme does,
        # and a wider one more lines for the hints, as the one of the tests on Windows.
        font = dialog.font()
        font.setPointSizeF(font.pointSizeF() * scale)
        font.setStretch(stretch)
        dialog.setFont(font)
        dialog.load_servers([{'name': 'tv', 'url': 'http://tv:9981', 'protocol': 'http'}])
        dialog.parts.setCurrentWidget(dialog.connection_page)
        dialog.edit_server()
        dialog.url_input.setText('ftp://tv')
        dialog.show()
        for _ in range(4):
            app.processEvents()
        fields = [dialog.name_input, dialog.url_input, dialog.username_input, dialog.password_input,
                  dialog.protocol_combo, dialog.test_btn]
        for field in fields:
            assert field.height() >= field.minimumSizeHint().height(), field.accessibleName()
        assert dialog.url_hint.height() >= dialog.url_hint.heightForWidth(dialog.url_hint.width())
    finally:
        dialog.cancel_edit()
        dialog.reject()
        window.close()
        app.processEvents()


def test_settings_choose_when_playlists_are_updated(monkeypatch, tmp_path):
    import time

    from tvhplayer.core.playlist_sync import PlaylistSource, server_key

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    window._playlist_update_timer.stop()
    started = []
    monkeypatch.setattr(ui.PlaylistJob, 'start', lambda job: started.append(job.source.name))
    server = {'name': 'tv', 'url': 'http://tv:9981', 'protocol': 'http'}
    window.servers = [server]
    hours_ago = time.time() - 7 * 3600
    for name, every in (('Own', 'never'), ('Shared', '')):
        window.store_playlist_source(PlaylistSource(
            name, f'http://example.com/{name}', server_key(server), update_every=every, last_updated=hours_ago).to_dict())
    try:
        combo = window.show_settings().updates_combo
        assert combo.currentText() == 'Never' and 'new channels' in combo.accessibleDescription()
        window._update_due_playlist()
        assert started == []
        combo.setCurrentText('Every 6 hours')
        assert window.config['playlist_updates'] == '6h'
        window._update_due_playlist()
        assert started == ['Shared']
    finally:
        window._playlist_jobs.clear()
        window.close()
        app.processEvents()


def _cast_window(monkeypatch, tmp_path):
    from tvhplayer.core.chromecast import CastDevice

    # Before the window is made: without the library it turns the button off.
    monkeypatch.setattr('tvhplayer.core.chromecast._pychromecast', types.SimpleNamespace())
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    _use_remote_server(window)
    manager = window.cast_manager
    searches = []

    def discover(force=False):
        searches.append(force)
        manager._discovering = True

    monkeypatch.setattr(manager, 'discover', discover)
    monkeypatch.setattr(window, '_prefetch_stream_profiles', lambda force=False: None)
    devices = [CastDevice('a', 'Tom & Jerry TV', 'BRAVIA', '192.0.2.1'), CastDevice('b', 'Bedroom', '', '192.0.2.2')]
    window.resize(1100, 700)
    window.show()
    app.processEvents()
    return app, ui, window, player, manager, searches, devices


class _CastClient:
    def __init__(self, status):
        self.status = status


def _cast_entries(window):
    return [action.text() for action in window.cast_menu.actions() if not action.isSeparator()]


def test_the_cast_menu_stays_right_while_it_searches(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    app, _ui, window, _player, manager, searches, devices = _cast_window(monkeypatch, tmp_path)
    menu = window.cast_menu

    def above_button():
        app.processEvents()
        top = window.cast_btn.mapToGlobal(window.cast_btn.rect().topLeft()).y()
        return menu.geometry().bottom() < top

    try:
        window.cast_btn.click()
        assert searches == [True] and menu.isVisible() and above_button()
        assert _cast_entries(window) == ['Play channels on', 'This computer', 'Searching…', '&More Options']
        before = window.status_label.text()
        manager._devices = devices
        manager.devices_changed.emit(devices)
        assert above_button()
        assert _cast_entries(window)[1:4] == ['This computer', 'Tom && Jerry TV', 'Bedroom']
        manager._discovering = False
        manager.devices_changed.emit(devices)
        assert above_button() and 'Search Again' in _cast_entries(window)
        # Found by opening the menu, which shows it: no message on top.
        assert window.status_label.text() == before

        # Asked for, a search keeps the menu open and says what it found.
        menu.setActiveAction(next(a for a in menu.actions() if a.text() == 'Search Again'))
        QTest.keyClick(menu, Qt.Key.Key_Return)
        app.processEvents()
        assert menu.isVisible() and len(searches) == 2 and 'Searching…' in _cast_entries(window)
        manager._devices, manager._discovering = [], False
        manager.devices_changed.emit([])
        assert 'No TV found. Is it on, and on the same network?' in _cast_entries(window)
        assert window.status_label.text() == 'No TV to cast to was found'
        menu.close()
        window.cast_btn.click()
        assert len(searches) == 3
        menu.close()
    finally:
        window.close()
        app.processEvents()


def test_the_cast_button_and_menu_say_when_it_connects(monkeypatch, tmp_path):
    app, _ui, window, _player, manager, _searches, devices = _cast_window(monkeypatch, tmp_path)
    submitted = []
    monkeypatch.setattr(manager, '_submit', lambda function, *args, worker=None: submitted.append(function.__name__))
    try:
        manager._devices = devices
        window._select_cast_device('b')
        assert window.cast_btn.toolTip() == 'Connecting to Bedroom…' and window.controls_bar._cast_blink.isActive()
        window._fill_cast_menu()
        checked = [a.text() for a in window.cast_menu.actions() if a.isChecked()]
        assert checked == ['Bedroom (connecting…)']
        # Chosen again it goes on connecting.
        window._select_cast_device('b')
        assert submitted == ['_connect']

        status = types.SimpleNamespace(volume_level=0.4, volume_muted=False)
        manager._connected(manager._connection, _CastClient(status), devices[1])
        assert window.cast_btn.toolTip() == 'Casting to Bedroom' and window.cast_btn.isChecked()
        assert not window.controls_bar._cast_blink.isActive()
        window._fill_cast_menu()
        assert [a.text() for a in window.cast_menu.actions() if a.isChecked()] == ['Bedroom']
        assert 'Stop Casting' in _cast_entries(window)

        window._disconnect_cast()
        assert window.status_label.text() == 'Stopped casting to Bedroom'
        assert window.cast_btn.toolTip() == 'Cast to a TV' and not window.cast_btn.isChecked()
        window._fill_cast_menu()
        assert [a.text() for a in window.cast_menu.actions() if a.isChecked()] == ['This computer']
    finally:
        window.close()
        app.processEvents()


def test_this_computer_brings_the_channel_back(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel

    app, _ui, window, _player, manager, _searches, devices = _cast_window(monkeypatch, tmp_path)
    monkeypatch.setattr(manager, '_submit', lambda *_args, worker=None: None)
    played = []
    monkeypatch.setattr(window, 'play_channel_by_data', lambda channel: played.append((channel.name, manager.is_connected)))
    monkeypatch.setattr(window, '_playing_listed_here', lambda: True)
    try:
        manager._devices = devices
        # While it still connects, the channel plays here and is left alone.
        window._playback_channel, window._playback_active = Channel(uuid='n', name='News'), True
        window._select_cast_device('a')
        window._cast_to_this_computer()
        assert played == [] and window._playback_active and not manager.connecting_name

        window._select_cast_device('a')
        status = types.SimpleNamespace(volume_level=0.4, volume_muted=False)
        manager._connected(manager._connection, _CastClient(status), devices[0])
        assert played == [('News', True)]
        window._cast_to_this_computer()
        assert played[1:] == [('News', False)] and window.config['volume'] != 40
    finally:
        window._playback_active = False
        window.close()
        app.processEvents()


def test_cast_errors_show_in_fullscreen(monkeypatch, tmp_path):
    app, _ui, window, _player, manager, _searches, _devices = _cast_window(monkeypatch, tmp_path)
    shown = []
    monkeypatch.setattr(window, '_show_playback_problem', shown.append)
    try:
        manager.operation_failed.emit('Could not connect to TV.')
        assert shown == [] and window.status_label.text() == 'Chromecast: Could not connect to TV.'
        window.is_fullscreen = True
        manager.operation_failed.emit('Could not connect to TV.')
        assert shown == ['Chromecast: Could not connect to TV.']
    finally:
        window.is_fullscreen = False
        window.close()
        app.processEvents()


def test_a_mistyped_cast_address_can_be_corrected(monkeypatch, tmp_path):
    app, ui, window, _player, manager, _searches, _devices = _cast_window(monkeypatch, tmp_path)
    prompts, answers, connected = [], [('192.168.1', True), ('192.168.1.20', True)], []

    def ask(_parent, _title, prompt, _echo, text):
        prompts.append((prompt, text))
        return answers.pop(0)

    monkeypatch.setattr(ui.QInputDialog, 'getText', ask)
    monkeypatch.setattr(manager, 'connect_host', connected.append)
    try:
        window._cast_by_address()
        assert connected == ['192.168.1.20'] and prompts[1][0].startswith('That is not an IP address')
        assert prompts[1][1] == '192.168.1'
    finally:
        window.close()
        app.processEvents()


def test_the_file_menu_has_the_sources_settings_and_quit(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        file_menu = next(menu for menu in window.findChildren(ui.QMenu) if menu.title() == '&File')
        names = [action.text() for action in file_menu.actions()]
        assert names == ['&Add TV Source…', '&TV Sources…', '', 'S&ettings…', '', '&Quit TVHplayer']
        assert window.add_source_action.shortcut().toString() == 'Ctrl+I'
        opened = []
        monkeypatch.setattr(window, 'manage_sources', lambda: opened.append('sources'))
        monkeypatch.setattr(window, 'show_add_source', lambda *args: opened.append('add'))
        window.add_source_action.trigger()
        window.sources_action.trigger()
        assert opened == ['add', 'sources']
    finally:
        window.close()
        app.processEvents()


def test_the_subscription_warning_opens_its_source(monkeypatch, tmp_path):
    import time

    from tvhplayer import sources_panel

    from tvhplayer.core.playlist_sync import PlaylistSource, server_key

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    server = {'name': 'tv', 'url': 'http://tv:9981', 'protocol': 'http'}
    shown = []

    class Dialog(ui.TvSourcesDialog):
        def showEvent(self, event):
            pass

        def exec(self):
            shown.append((self.server_list.currentItem().text(), self.networks.panel.selected().name))
            self.reject()

    try:
        monkeypatch.setattr(ui, 'TvSourcesDialog', Dialog)
        monkeypatch.setattr(sources_panel.SourcesPanel, 'read_server', lambda _panel: None)
        window.servers = [{'name': 'first', 'url': 'http://first:9981'}, server]
        for name in ('Fine', 'Ending'):
            source = PlaylistSource(name, f'http://example.com/{name}', server_key(server))
            if name == 'Ending':
                source.expires, source.account_checked = time.time() + 86400 * 2.5, time.time()
            window.store_playlist_source(source.to_dict())
        window._show_playlist_warning()
        window.playlist_warning.click()
        assert shown == [('tv', 'Ending')]
    finally:
        window.close()
        app.processEvents()


def test_places_of_named_sources_are_remembered_by_server(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        server, other = {'name': 'tv', 'url': 'http://tv:9981'}, {'url': 'http://other:9981'}
        window.remember_source_place(server, 'n', 'DVB-T uk-CrystalPalace')
        assert window.source_places(server) == {'n': 'DVB-T uk-CrystalPalace'} and window.source_places(other) == {}
        window.config_store.save()
        assert ui.ConfigStore().data['source_places'] == {'http://tv:9981': {'n': 'DVB-T uk-CrystalPalace'}}
    finally:
        window.close()
        app.processEvents()


def test_tuners_seen_are_remembered_by_server(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        server = {'name': 'tv', 'url': 'http://tv:9981'}
        window.remember_tuner_devices(server, ['a'])
        window.remember_tuner_devices(server, ['a', 'b'])
        assert window.known_tuner_devices(server) == ['a', 'b']
        assert window.known_tuner_devices({'url': 'http://other:9981'}) == []
        window.config_store.save()
        assert ui.ConfigStore().data['tuners_seen'] == {'http://tv:9981': ['a', 'b']}
    finally:
        window.close()
        app.processEvents()


def test_the_playback_menu_leads_to_the_servers_languages(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    shown = []

    class Dialog(ui.LanguagesDialog):
        def exec(self):
            self.show()
            for _ in range(4):
                app.processEvents()
            shown.append((self.windowTitle(), self.focusWidget() is self.audio_combo))
            self.reject()

    try:
        monkeypatch.setattr(ui, 'LanguagesDialog', Dialog)
        first, second = ({'name': name, 'url': f'http://{name}:9981'} for name in ('one', 'R&D'))
        window.servers = [first, second]
        window.current_server = lambda: second
        menu = ui.QMenu()
        window._fill_playback_menu(menu)
        item = next(action for action in menu.actions() if 'guages' in action.text())
        assert item.text() == 'Lan&guages for R&&D…'
        item.trigger()
        assert shown == [('Languages for R&D', True)]
    finally:
        window.close()
        app.processEvents()


def _servers_window(ui, window, monkeypatch, *servers):
    tests = []
    monkeypatch.setattr(ui.ConnectionTest, 'start', lambda test: tests.append(test))
    dialog = ui.TvSourcesDialog(window)
    dialog.load_servers(list(servers))
    dialog.show()
    return dialog, tests


def test_enter_in_the_list_of_servers_goes_to_the_fields(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        dialog, _tests = _servers_window(ui, window, monkeypatch, {'name': 'one', 'url': 'http://one:9981', 'protocol': 'http'})
        dialog.server_list.setFocus()
        QTest.keyClick(dialog.server_list, Qt.Key.Key_Return)
        assert dialog.focusWidget() is not dialog.server_list and dialog.parts.currentWidget() is dialog.networks
        dialog.parts.setCurrentWidget(dialog.connection_page)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            dialog.server_list.setFocus()
            QTest.keyClick(dialog.server_list, key)
            assert dialog.focusWidget() is dialog.name_input
        dialog.reject()
    finally:
        window.close()
        app.processEvents()


def test_a_server_says_why_it_does_not_answer_and_keeps_its_languages(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    first, second = ({'name': name, 'url': f'http://{name}:9981', 'protocol': 'http', 'audio_language': 'fr'}
                     for name in ('one', 'two'))
    try:
        dialog, tests = _servers_window(ui, window, monkeypatch, first, second)
        saved = []
        dialog.applied.connect(saved.append)
        dialog.parts.setCurrentWidget(dialog.connection_page)
        assert dialog.connection.isVisible()
        by_name = {test._server['name']: test for test in tests}
        by_name['one'].done.emit(by_name['one']._token, False, 5, 'Nothing answers.')
        assert dialog.problem_label.text() == 'Nothing answers.' and dialog.connection.isVisible()
        # The languages, set at its networks, stay with the server.
        dialog.name_input.setText('Changed')
        dialog.save_edit()
        assert saved[-1][0]['name'] == 'Changed' and saved[-1][0]['audio_language'] == 'fr'
        dialog.reject()
    finally:
        window.close()
        app.processEvents()


def test_saving_on_the_way_to_another_server_shows_that_server(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    try:
        dialog, _tests = _servers_window(
            ui, window, monkeypatch, *({'name': name, 'url': f'http://{name}:9981'} for name in ('one', 'two')))
        dialog.name_input.setText('Changed')
        monkeypatch.setattr(ui.QMessageBox, 'exec', lambda _box: ui.QMessageBox.StandardButton.Save)
        dialog.server_list.setCurrentRow(1)
        assert [server['name'] for server in dialog.servers] == ['Changed', 'two']
        assert dialog.name_input.text() == 'two'
        assert not dialog.save_btn.isEnabled()
        dialog.reject()
    finally:
        window.close()
        app.processEvents()


# Buttons whose label says it all, or whose explanation stands beside them.
SAYS_IT_ALL = {
    'Cancel', 'Close', 'Save', 'Save and Connect', 'Back', 'Next', 'Add', 'Add Channels', 'OK',
    'Use this network', 'Rescan', 'Antenna, cable or satellite', 'IPTV', 'Antenna', 'Cable', 'Satellite',
    'Also add encrypted channels, which need a subscription card', 'Don’t open setup automatically',
    'Switch to another transmitter or region', 'Start with TVHplayer',
}
# Words for programmers, which say nothing to the people who use the app.
JARGON = re.compile(
    r'\b(mux|service|idnode|uuid|json|api|m3u|url|ffmpeg|http|socket|daemon|xmltv|epg|config|boolean|null|'
    r'playlist source|instance|parameter|thread|cache|scan(ned)? table|dvb-\w+)\b', re.IGNORECASE)


def _buttons(window):
    from PyQt6.QtWidgets import QAbstractButton, QTabBar

    for button in window.findChildren(QAbstractButton):
        if isinstance(button.parent(), QTabBar):
            # The arrows Qt itself gives a row of tabs.
            continue
        label = (button.text() or button.accessibleName()).replace('&', '').rstrip('…').strip()
        if label:
            yield label, button


def test_buttons_say_what_they_do_in_plain_words(monkeypatch, tmp_path):
    from tvhplayer import guide_dialogs, playlist_dialogs, source_pages, sources_panel
    from tvhplayer.core.playlist import ChannelPlan
    from tvhplayer.core.playlist_sync import PlaylistSource, server_key
    from tvhplayer.core.source_streams import SourceStream
    from tvhplayer.core.tuner_sources import OtherSource, TunerSource

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    server = {'name': 'tv', 'url': 'http://127.0.0.1:9981', 'protocol': 'http'}
    source = PlaylistSource('News', 'http://example.com/a', server_key(server))
    stream = SourceStream('s', 'One', 'http://example.com/s')
    antenna, other = TunerSource('a', 'Antenna', 'aerial', 9, tuners=1), OtherSource('o', 'Mine', 1, 2)
    monkeypatch.setattr(source_pages.SourcePart, 'call', lambda *_args: None)
    monkeypatch.setattr(ui.AddSourceDialog, 'call', lambda *_args: None)
    monkeypatch.setattr(guide_dialogs._Loader, 'start', lambda *_args: None)
    monkeypatch.setattr(sources_panel.SourcesPanel, 'read_server', lambda _panel: None)
    try:
        window.servers = [server]
        window.store_playlist_source(source.to_dict())
        servers, _tests = _servers_window(ui, window, monkeypatch, server)
        opened = [
            window, servers, ui.LanguagesDialog(window, server), ui.AddSourceDialog(window, None, server=server),
            source_pages.TunersCard(window, server, antenna), source_pages.LastScanCard(server, antenna),
            source_pages.ScanStep(server, antenna), source_pages.StreamsCard(server, other), source_pages.StreamForm(),
            source_pages._StreamLine(stream, None, None), source_pages.OtherSettings(server, other),
            source_pages.PlaylistParts(window, server, source),
            source_pages.ChooseStep([ChannelPlan('a', 'A', '')], source), playlist_dialogs.SourceEditor(window, source),
            guide_dialogs.GuideDialog(window, server=server), guide_dialogs.MyGuidesDialog(window, server),
            guide_dialogs.AddGuideDialog(),
        ]
        missing, unclear = [], []
        for shown in opened:
            for label, button in _buttons(shown):
                tip = button.toolTip()
                if not tip and label not in SAYS_IT_ALL:
                    missing.append((type(shown).__name__, label))
                # On a button with only an icon the tooltip is its name; elsewhere it must add something.
                repeats = bool(button.text()) and tip.lower() == label.lower()
                if tip and (JARGON.search(tip) or len(tip) > 90 or tip.endswith('.') or repeats):
                    unclear.append((type(shown).__name__, label, tip))
        assert missing == [] and unclear == []
        servers.reject()
    finally:
        window.close()
        app.processEvents()


def test_manage_sources_opens_at_the_server_in_use(monkeypatch, tmp_path):
    from tvhplayer import sources_panel

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    opened = []

    class Dialog(ui.TvSourcesDialog):
        def exec(self):
            opened.append((self.windowTitle(), self.server_title.text(), self.networks.panel._server['name']))
            self.reject()

    try:
        monkeypatch.setattr(ui, 'TvSourcesDialog', Dialog)
        monkeypatch.setattr(sources_panel.SourcesPanel, 'read_server', lambda _panel: None)
        window.servers = [{'name': name, 'url': f'http://{name}:9981'} for name in ('one', 'two')]
        window._fill_source_picker(1)
        window.sources_action.trigger()
        window.manage_sources_btn.click()
        assert opened == [('TV Sources', 'two', 'two')] * 2 and not window.manage_sources_btn.icon().isNull()
    finally:
        window.close()
        app.processEvents()


def test_the_source_picker_leads_to_the_sources(monkeypatch, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    app, ui, window, _player = _make_player(monkeypatch, tmp_path)
    opened, changed = [], []
    monkeypatch.setattr(window, 'manage_sources', lambda: opened.append(True))
    monkeypatch.setattr(window, 'fetch_channels', lambda *_args, **_kwargs: changed.append(window.server_combo.currentIndex()))
    try:
        combo = window.server_combo
        window.servers = [{'name': name, 'url': f'http://{name}:9981'} for name in ('one', 'two')]
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(['one', 'two'])
        combo.setCurrentIndex(0)
        combo.blockSignals(False)
        window.show()
        app.processEvents()

        def rows():
            return [combo.itemText(row) for row in range(combo.count())]

        def click(row):
            view = combo.view()
            place = view.visualRect(combo.model().index(row, 0)).center()
            QTest.mouseMove(view.viewport(), place)
            # Qt takes no click as a choice in the first moment after the list opens.
            QTest.qWait(app.doubleClickInterval() + 50)
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=place)
            app.processEvents()

        combo.showPopup()
        assert rows() == ['one', 'two', '', 'Manage TV Sources…']
        # The end of the click that opened the list, when the list comes up under the mouse.
        view = combo.view()
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton,
                           pos=view.visualRect(combo.model().index(3, 0)).center())
        app.processEvents()
        assert not opened and view.isVisible()
        click(3)
        assert opened == [True] and rows() == ['one', 'two'] and combo.currentIndex() == 0 and not changed
        # From the keyboard.
        combo.showPopup()
        combo.view().setCurrentIndex(combo.model().index(3, 0))
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        app.processEvents()
        assert opened == [True] * 2 and combo.currentIndex() == 0 and not changed
        # A server is chosen as before.
        combo.showPopup()
        click(1)
        assert combo.currentIndex() == 1 and changed == [1] and rows() == ['one', 'two'] and len(opened) == 2
        # With the list closed, the keys stop at the last server.
        QTest.keyClick(combo, Qt.Key.Key_Down)
        assert combo.currentIndex() == 1 and len(opened) == 2
        # Where the system draws the list, it can choose the row itself.
        window.on_server_changed(2)
        app.processEvents()
        assert combo.currentIndex() == 1 and len(opened) == 3 and changed == [1]
        # It is there without any server too.
        window.servers = []
        combo.clear()
        app.processEvents()
        opened.clear()
        combo.showPopup()
        app.processEvents()
        assert rows() == ['Manage TV Sources…'] and combo.currentIndex() == -1 and not opened
        combo.hidePopup()
        app.processEvents()
        assert rows() == [] and not opened
        combo.showPopup()
        click(0)
        assert rows() == [] and opened == [True] and changed == [1]
    finally:
        window.close()
        app.processEvents()


def test_first_run_direct_playlist_does_not_start_packaged_server(monkeypatch, tmp_path):
    calls = []

    def prepare(ui):
        monkeypatch.setattr(ui, 'windows_backend_enabled', lambda: True)
        monkeypatch.setattr(ui, 'create_supervisor', ui.BuiltinSupervisor)
        monkeypatch.setattr(ui.BuiltinSupervisor, 'start', lambda *args: calls.append('start'))
        monkeypatch.setattr(ui.TVHeadendClient, 'ensure_server_ready', lambda *args: calls.append('setup'))
        monkeypatch.setattr(ui, 'create_backend', lambda *args: calls.append('backend'))

    playlist = tmp_path / 'news.m3u'
    playlist.write_text('#EXTM3U\n#EXTINF:-1 group-title="Local" tvg-chno="3.2",News\nhttps://example.test/live\n')
    app, ui, window, player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        assert not calls
        assert window.current_server() is None
        window.show_add_source()
        wizard = window._add_source
        wizard.next()
        wizard.form.location_input.setText(str(playlist))
        wizard.next()
        _wait_until(app, lambda: wizard.page is wizard.channels_page, 'the channels')
        wizard.next()
        _wait_for_channels(app, window)
        channel, = window._channels
        assert (channel.name, channel.number, channel.number_minor) == ('News', 3, 2)
        assert [tag.name for tag in window._channel_tags] == ['Local']
        played = []
        player.play = played.append
        window.play_channel_by_data(channel)
        _wait_until(app, lambda: bool(played), "direct playback")
        assert played == ['https://example.test/live']
        playlist.unlink()
        window.fetch_channels(keep_place=True)
        _wait_for_channels(app, window)
        assert window._channels == [channel]
        assert window.config['direct_playlists'][0]['location'] == str(playlist)
        assert not window.config['playlists']
        assert not calls
    finally:
        window.close()
        app.processEvents()


def test_native_page_cache_search_restart_and_removal(monkeypatch, tmp_path):
    from tvhplayer.core.playlist_sync import PlaylistSource

    path = tmp_path / 'native.m3u'
    path.write_text('#EXTM3U\n' + ''.join(
        f'#EXTINF:-1 group-title="Region {n % 4}" tvg-chno="{n}",TV {n:05}\nhttps://test.invalid/{n}\n'
        for n in range(4000)))
    source = PlaylistSource('TV', str(path), 'direct')
    app, ui, window, player = _make_player(monkeypatch, tmp_path, lambda ui: None)
    try:
        window.open_direct_playlist(source)
        _wait_for_channels(app, window)
        model = window.channel_model
        assert model.rowCount() == 4000
        for row in range(3999, 0, -200):
            _wait_until(app, lambda: model.channel_at(row) is not None, 'deep page')
            assert model.channel_at(row).name == f'TV {row:05}'
        assert len(model._channels) <= 1200
        window.search_box.setText('TV')
        window.search_box.setText('tv 03999')
        _wait_until(app, lambda: model.rowCount() == 1, 'latest search')
        assert model.channel_at(0).name == 'TV 03999'
        window.search_box.clear()
        window.channel_options['tag_filter'] = True
        window.tag_combo.setCurrentIndex(4)  # after Favorites, Recents and All channels
        _wait_until(app, lambda: model.rowCount() == 1000, 'group filter')
        assert model.channel_at(0).name == 'TV 00001'
        model.sort(ui.COL_NAME, ui.Qt.SortOrder.DescendingOrder)
        _wait_until(app, lambda: model.rowCount() == 1000, 'group sort')
        assert model.channel_at(0).name == 'TV 03997'
        window.tag_combo.setCurrentIndex(window.tag_combo.findData(''))
    finally:
        window.close()
        app.processEvents()

    path.unlink()
    app, ui, window, player = _make_player(monkeypatch, tmp_path, lambda ui: None)
    try:
        _wait_for_channels(app, window)
        assert window.channel_model.rowCount() == 4000
        assert window.current_server() is None
        assert window._direct_source().state_id == source.state_id
        window.remove_direct_source(window._direct_source())
        assert not window.direct_sources()
        assert window.channel_model.rowCount() == 0
        assert window.current_server() is None
    finally:
        window.close()
        app.processEvents()


def test_direct_playback_stopped_before_address_arrives(monkeypatch, tmp_path):
    import threading
    from tvhplayer.core.playlist_sync import PlaylistSource
    from tvhplayer.core.source_session import Stream

    path = tmp_path / 'tv.m3u'
    path.write_text('#EXTM3U\nhttps://test.invalid/live\n')
    app, ui, window, player = _make_player(monkeypatch, tmp_path, lambda ui: None)
    ready, release = threading.Event(), threading.Event()
    played = []
    player.play = played.append

    def slow(_channel, _profile=None):
        ready.set()
        assert release.wait(5)
        return Stream('https://test.invalid/late')

    try:
        window.open_direct_playlist(PlaylistSource('TV', str(path), 'direct'))
        _wait_for_channels(app, window)
        window._session.resolve = slow
        window.play_channel_by_data(window.channel_from_row(0))
        _wait_until(app, ready.is_set, 'stream lookup')
        window.stop_playback()
        release.set()
        _wait_until(app, lambda: not window._server_calls, 'late reply')
        assert played == []
    finally:
        release.set()
        window.close()
        app.processEvents()


def test_direct_sources_and_server_keep_separate_channel_lists(monkeypatch, tmp_path):
    from tvhplayer.core.models import Channel
    from tvhplayer.core.playlist_sync import PlaylistSource

    class Server:
        def get_channels(self):
            return [Channel(uuid='server-news', name='News', number=1, raw={'tvg-id': 'news'})]

        def list_channel_tags(self):
            return []

        def close(self):
            pass

    def prepare(ui):
        monkeypatch.setattr(ui, 'create_backend', lambda server: Server())

    (tmp_path / 'tvhplayer.conf').write_text(json.dumps({
        'servers': [{'name': 'Remote', 'url': 'http://test.invalid:9981'}], 'last_server': 0,
    }), encoding='utf-8')
    app, ui, window, player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        _wait_for_channels(app, window)
        assert window.channel_from_row(0).uuid == 'server-news'
        keys = []
        for name in ('East', 'West'):
            path = tmp_path / f'{name}.m3u'
            path.write_text(f'#EXTM3U\n#EXTINF:-1 tvg-id="news" group-title="{name}",News\n'
                            f'https://test.invalid/{name}\n')
            window.open_direct_playlist(PlaylistSource(name, str(path), 'direct'))
            _wait_for_channels(app, window)
            assert window.channel_model.rowCount() == 1
            assert window.current_server() is None
            assert [tag.name for tag in window._channel_tags] == [name]
            keys.append(window.channel_from_row(0).uuid)
        assert keys[0] != keys[1]
        window.server_combo.setCurrentIndex(0)
        _wait_for_channels(app, window)
        assert window._catalog is None
        assert window.channel_model.rowCount() == 1
        assert window.channel_from_row(0).uuid == 'server-news'
        assert not window._channel_tags
        window.server_combo.setCurrentIndex(len(window.servers))
        _wait_for_channels(app, window)
        assert window.channel_from_row(0).uuid == keys[0]
        assert [tag.name for tag in window._channel_tags] == ['East']
        played = []
        player.play = played.append
        window.play_channel_by_data(window.channel_from_row(0))
        _wait_until(app, lambda: bool(played), 'selected source playback')
        assert played == ['https://test.invalid/East']
    finally:
        window.close()
        app.processEvents()
