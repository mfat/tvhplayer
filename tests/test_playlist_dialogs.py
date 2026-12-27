import os
import time
import types

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

import tvhplayer.add_source as add_source  # noqa: E402
import tvhplayer.playlist_dialogs as dialogs  # noqa: E402
import tvhplayer.source_pages as source_pages  # noqa: E402
import tvhplayer.sources_panel as sources_panel  # noqa: E402
from tvhplayer.source_form import USER_AGENTS  # noqa: E402
from tvhplayer.two_line_list import STATUS_ROLE  # noqa: E402
from tvhplayer.core.errors import TvhAuthError  # noqa: E402
from tvhplayer.core.playlist_source import PlaylistSource, same_source, source_key  # noqa: E402
from tvhplayer import two_line_list
from tvhplayer.core import tvheadend
from builds import optional, patch_all
server_guide_dialogs = optional('server_guide_dialogs')
server_playlists = optional('server_playlists')
server_sources = optional('server_sources')

BUILTIN = {'name': 'Built-in Server', 'url': 'http://127.0.0.1:20000', 'builtin': True}
OTHER = {'name': 'Living room', 'url': 'http://tv.lan:9981'}


class FakeAdmin:
    """One fake server per URL, kept across connections like a real one."""

    servers = {}

    def __init__(self, server):
        self.server = server
        state = FakeAdmin.servers.setdefault(server.get('url'), {'networks': {}, 'muxes': {}})
        self.networks = state['networks']
        self.muxes = state['muxes']

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass

    def check_admin(self):
        if self.server.get('url') == 'http://denied':
            raise TvhAuthError('HTTP 403')

    def network_exists(self, uuid):
        return uuid in self.networks

    def create_network(self, conf):
        self.networks['net'] = conf
        return 'net'

    def update_network(self, uuid, conf):
        if uuid in self.networks:
            self.networks[uuid].update(conf)

    def has_network_bouquets(self, _network_uuid):
        return True

    def list_muxes(self, _network_uuid, fields=None):
        return [dict(conf, uuid=uuid) for uuid, conf in self.muxes.items()]

    def create_mux(self, _network_uuid, conf):
        uuid = f'm{len(self.muxes) + 1}'
        # The server's scan of these streams has already passed.
        self.muxes[uuid] = dict(conf, scan_state=0, scan_result=1)
        return uuid

    def create_muxes(self, network_uuid, confs):
        return [self.create_mux(network_uuid, conf) for conf in confs]

    def list_services(self, _mux_uuids, fields=None, network_uuid=""):
        return []

    def scan_network(self, _network_uuid):
        pass

    def save(self, nodes):
        for node in nodes:
            if node.get('uuid') in self.muxes:
                self.muxes[node['uuid']].update({key: value for key, value in node.items() if key != 'uuid'})

    def delete(self, uuids):
        pass

    def enable_xmltv_socket(self):
        return ''

    def use_url_grabber(self, _url):
        return False

    def delete_unused_tags(self, names):
        self.tags_deleted = list(names)

    def map_network_bouquet(self, _network_uuid):
        pass

    def delete_orphan_channels(self, _network_uuid):
        return 0


@pytest.fixture(autouse=True)
def no_account_lookup(monkeypatch):
    """The made-up providers here have no account to ask; a real lookup can take 10 seconds."""
    patch_all(monkeypatch, 'read_account', lambda *_args: None)


class FakeHost:
    def __init__(self, targets, current=None):
        self.busy = set()
        self.targets = targets
        self.current = current
        self.stored = []
        self.imported = []
        self.changed = []
        self.shown = []
        self.kept = []
        self.hide_dead = True
        self.synced = []

    portals = None

    def known_tuner_devices(self, _server):
        return []

    def remember_tuner_devices(self, _server, _uuids):
        pass

    def source_places(self, _server):
        return {}

    def supports_portals(self):
        return self.portals is not None

    def portal_helper(self):
        self.portals.start()
        return self.portals

    def import_targets(self):
        return list(self.targets)

    def playlist_sources(self):
        return [PlaylistSource.from_dict(data) for data in self.stored]

    def store_playlist_source(self, data, replaces=None):
        source = PlaylistSource.from_dict(replaces if replaces is not None else data)
        self.stored = [
            item for item in self.stored
            if not same_source(PlaylistSource.from_dict(item), source)
        ] + [data]

    def ensure_server_ready(self, server, on_ready, on_failed):
        on_ready(server)

    def playlist_job(self, source):
        return next((job for job in self.kept if same_source(job.source, source) and job.is_running()), None)

    # The job that gave the server an edit, and whether it can be asked.
    sent = None
    reachable = True

    def save_playlist_settings(self, existing, source, server):
        self.store_playlist_source(source.to_dict(), replaces=existing.to_dict())
        self.sent = None
        if source.applied is not None and source.network_uuid and self.reachable:
            self.sent = server_playlists.PlaylistJob(self, source, server, action=server_playlists.PlaylistJob.SAVE)
            self.sent.finished.connect(lambda message, _skipped: setattr(self, 'sent_message', message))
            if not self.is_playlist_busy(source):
                self.sent.start()
        return self.sent

    def is_current_server(self, server):
        return self.current is not None and server.get('url') == self.current.get('url')

    def playlist_imported(self, server):
        self.imported.append(server)

    def playlist_channels_changed(self, server, added=False):
        self.changed.append(server)

    def show_server(self, server):
        self.shown.append(server)

    def keep_playlist_job(self, job):
        self.kept.append(job)

    updates = 'never'

    def playlist_updates(self):
        return self.updates

    def hides_dead_channels(self):
        return self.hide_dead

    def after_playlist_sync(self, server, source, guide_url, result):
        self.synced.append((server.get('url'), source.name, guide_url, result.added))


    def claim_playlist(self, source):
        key = source_key(source)
        if key in self.busy:
            return False
        self.busy.add(key)
        return True

    def release_playlist(self, source):
        self.busy.discard(source_key(source))

    def is_playlist_busy(self, source):
        return source_key(source) in self.busy

    def stop_playlist_job(self, source):
        for job in self.kept:
            if job.is_running() and job.source.location == source.location:
                job.cancel()
                return job
        return None

    def forget_playlist_source(self, data):
        self.stored = [item for item in self.stored if item['location'] != data['location']]

    def server_for_playlist(self, source):
        for server in self.targets:
            key = 'builtin' if server.get('builtin') else server['url']
            if key == source.server:
                return server
        return None


@pytest.fixture
def app(monkeypatch):
    patch_all(monkeypatch, 'TvhAdmin', FakeAdmin)
    patch_all(monkeypatch, 'ffmpeg_for_server', lambda _server: '/usr/bin/ffmpeg')
    # The tuners, the server's own sources and the guides have tests of their own.
    monkeypatch.setattr(add_source.AddSourceDialog, 'call', lambda *_args: None)
    if tvheadend.PRESENT:
        monkeypatch.setattr(server_sources.SourcesPanel, 'read_server', lambda _panel: None)
        monkeypatch.setattr(server_guide_dialogs.ChannelGuides, 'start', lambda *_args: None)
    FakeAdmin.servers = {}
    return QApplication.instance() or QApplication([])


class AddIptv:
    """Add Source at its IPTV step, with the fields and the outcome under one name each."""

    def __init__(self, host, server=None):
        self.window = add_source.AddSourceDialog(host)
        self.window.next()
        self.add_to(host.targets.index(server) if server is not None else 0)

    def __getattr__(self, name):
        return getattr(self.window.form if hasattr(self.window.form, name) else self.window, name)

    def add_to(self, index):
        """Import to a server, in place of playing directly."""
        self.window.show_page(self.window.iptv_page)
        self.window.iptv_page.server_combo.setCurrentIndex(index + 1)

    @property
    def status_label(self):
        window = self.window
        return {window.failed_page: lambda: window.failed_page.message, window.wait_page: lambda: window.wait_page.status}.get(
            window.page, lambda: window.form.status_label)()

    @property
    def import_btn(self):
        """Next at the IPTV step, from wherever the last try left the window."""
        if self.window.page is not self.window.iptv_page:
            self.window.show_page(self.window.iptv_page)
        return self.window.next_btn


def set_agent(dialog, agent):
    dialog.user_agent_combo.setCurrentText('Custom…')
    dialog.user_agent_input.setText(agent)


def edit_source(host, source):
    dialog = server_playlists.SourceEditor(host, source)
    dialog.is_closed = False
    dialog.closed.connect(lambda: setattr(dialog, 'is_closed', True))
    dialog.import_btn = dialog.save_btn
    for name in ('location_input', 'username_input', 'password_input', 'name_input', 'user_agent_input',
                 'user_agent_combo', 'update_combo', 'mac_input', 'serial_input', 'device_input', 'device2_input'):
        setattr(dialog, name, getattr(dialog.form, name))
    return dialog


def panel(host, server=None, **kwargs):
    made = server_sources.SourcesPanel(host)
    made.show_server(server if server is not None or kwargs else host.targets[0], **kwargs)
    return made


def open_page(made, name=None):
    """The page of a source, as a click on its row opens it."""
    if name is not None:
        made.show_list()
        rows = [made.source_list.item(row).text() for row in range(made.source_list.count())]
        made.source_list.setCurrentRow(rows.index(name))
    made.source_list.itemClicked.emit(made.source_list.currentItem())
    return made


def remove(made):
    made.remove_btn.click()
    made.confirm.remove_btn.click()


def _run(app, dialog, timeout=10):
    window = getattr(dialog, 'window', None)
    window = window if isinstance(window, add_source.AddSourceDialog) else None
    dialog.import_btn.click()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if window is not None:
            if window.page is window.channels_page:
                window.next()
            elif window._job is None:
                break
        else:
            job = dialog._job or dialog._host.sent
            if job is not None and not job.is_running():
                break
            if job is None and dialog.status_label.text().startswith('Saved.'):
                break
        time.sleep(0.02)
    for _ in range(5):
        app.processEvents()


def _playlist(tmp_path, text):
    path = tmp_path / 'news.m3u'
    path.write_text(text, encoding='utf-8')
    return str(path)


TWO = '#EXTM3U\n#EXTINF:-1 tvg-chno="1",A\nhttp://x/a.ts\n#EXTINF:-1,B\nhttp://x/b.m3u8\n'


@pytest.mark.builtin
def test_a_built_in_server_that_cannot_start_says_so_and_offers_setup(app, tmp_path):
    host = FakeHost([BUILTIN, OTHER], current=OTHER)
    host.builtin = types.SimpleNamespace(setup_issue=RuntimeError('Windows restart required'))
    host.ensure_server_ready = lambda server, ready, failed: (
        failed('Restart Windows to finish.') if server.get('builtin') else ready(server))
    dialog = AddIptv(host, server=BUILTIN)
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    page = dialog.window.failed_page
    assert dialog.window.page is page and page.message.text() == 'Restart Windows to finish.'
    assert not page.setup_btn.isHidden() and not page.nothing.isHidden() and page.checks.isHidden()
    # Another server works meanwhile.
    dialog.add_to(1)
    _run(app, dialog)
    assert host.imported == [OTHER]
    dialog.window.reject()


@pytest.mark.builtin
def test_a_built_in_server_without_wsl_asks_for_it_in_place_of_an_error(app, tmp_path):
    from tvhplayer.core.windows_wslc import WslcPrerequisiteError
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.builtin = types.SimpleNamespace(setup_issue=WslcPrerequisiteError('WSL Containers is missing.', 'install'))
    host.ensure_server_ready = lambda server, ready, failed: failed('WSL Containers is missing.')
    dialog = AddIptv(host, server=BUILTIN)
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    page = dialog.window.failed_page
    assert dialog.window.page is page and not page.setup_btn.isHidden()
    assert page.heading.text() == 'Install WSL to use the built-in server'
    assert 'missing' not in page.message.text()
    dialog.window.reject()


@pytest.mark.servers
def test_import_to_builtin_server_in_one_step(app, tmp_path):
    host = FakeHost([BUILTIN, OTHER], current=BUILTIN)
    dialog = AddIptv(host)
    assert dialog.iptv_page.server_combo.currentText() == 'Built-in Server'
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    assert dialog.status_label.text() == 'Added 2 channels from news.'
    assert host.stored[-1]['server'] == 'builtin'
    assert set(host.stored[-1]['muxes']) == {'name:A', 'name:B'}
    assert host.imported == [BUILTIN]
    assert host.changed and host.changed[0] == BUILTIN
    assert dialog.wait_page.show_btn.isHidden()
    assert dialog.wait_page.details_btn.isHidden()
    assert dialog.import_btn.isEnabled()


@pytest.mark.servers
def test_import_again_refreshes_the_same_playlist(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    _run(app, dialog)
    assert len(host.stored) == 1
    assert dialog.status_label.text() == (
        'The channels from news are up to date. Stream checks were skipped. '
        'To test the channels, choose Settings → Channels → Check channels now.'
    )


@pytest.mark.servers
def test_xtream_provider_and_headers_reuse_the_playlist_pipeline(app, monkeypatch):
    from tvhplayer.core.playlist import parse_playlist

    loaded = []

    def load(location, cancelled=None, headers=None):
        loaded.append((location, headers))
        playlist = parse_playlist(TWO)
        playlist.max_connections = 1
        return playlist

    patch_all(monkeypatch, 'load_xtream', load)
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.set_kind('xc')
    dialog.location_input.setText('https://provider.example:8080')
    dialog.username_input.setText('user')
    dialog.password_input.setText('secret')
    set_agent(dialog, 'Provider App')
    dialog.headers_input.setText('{"Referer":"https://provider.example/"}')
    _run(app, dialog)
    assert loaded == [(
        'https://provider.example:8080/get.php?username=user&password=secret',
        {'Referer': 'https://provider.example/', 'User-Agent': 'Provider App'},
    )]
    source = PlaylistSource.from_dict(host.stored[-1])
    assert source.source_type == 'xc'
    assert source.request_headers['User-Agent'] == 'Provider App'


@pytest.mark.servers
def test_xtream_settings_rotate_password_without_duplicating_source(app, monkeypatch):
    from tvhplayer.core.playlist import parse_playlist

    loaded = []

    def load(location, cancelled=None, headers=None):
        loaded.append((location, headers))
        playlist = parse_playlist(TWO)
        playlist.max_connections = 1
        return playlist

    patch_all(monkeypatch, 'load_xtream', load)
    original = PlaylistSource(
        'Provider',
        'https://provider.example/get.php?username=user&password=old',
        'builtin',
        source_type='xc',
        request_headers={'User-Agent': 'Old App'},
    )
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.stored = [original.to_dict()]
    dialog = edit_source(host, original)
    # Another kind means other channels: a new source.
    assert dialog.form.kinds_row.isHidden() and dialog.form.kind() == 'xc'
    assert dialog.username_input.isEnabled() and dialog.location_input.isEnabled()
    dialog.password_input.setText('new')
    set_agent(dialog, 'New App')
    _run(app, dialog)
    # Never imported, it has no channels to change, and saving does not import it.
    assert loaded == [] and dialog.is_closed
    assert len(host.stored) == 1
    saved = PlaylistSource.from_dict(host.stored[0])
    assert saved.location.endswith('username=user&password=new')
    assert saved.request_headers == {'User-Agent': 'New App'}


def test_import_rejects_unsafe_provider_headers(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.location_input.setText('https://provider.example/list.m3u')
    dialog.headers_input.setText('{"X-Test":"ok\\nInjected: yes"}')
    dialog.import_btn.click()
    assert dialog._job is None
    assert dialog.status_label.text().startswith('Write the other headers as in the example')


@pytest.mark.servers
def test_other_server_offers_to_show_its_channels(app, tmp_path):
    host = FakeHost([BUILTIN, OTHER], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.add_to(1)
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    assert host.stored[-1]['server'] == 'http://tv.lan:9981'
    assert not dialog.wait_page.show_btn.isHidden()
    dialog.wait_page.show_btn.click()
    assert host.shown == [OTHER]


@pytest.mark.servers
def test_errors_are_plain_sentences(app, tmp_path):
    host = FakeHost([{'name': 'Office', 'url': 'http://denied'}])
    dialog = AddIptv(host)
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, dialog)
    assert dialog.status_label.text().startswith('This account cannot add channels to Office.')
    assert host.stored == []

    dialog.location_input.setText(_playlist(tmp_path, 'hello'))
    _run(app, dialog)
    assert dialog.status_label.text() == 'This file is not a TV playlist.'

    dialog.location_input.setText('')
    dialog.import_btn.click()
    assert dialog.status_label.text() == 'Enter a web address or choose a file.'


@pytest.mark.servers
def test_playlist_programs_need_permission(app, tmp_path, monkeypatch):
    asked = []
    patch_all(monkeypatch, 'ask_to_run_commands', lambda _parent, count, name: asked.append(count) or False)
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    text = TWO + '#EXTINF:-1,Live\npipe:///usr/bin/streamlink --stdout https://y/live best\n'
    dialog.location_input.setText(_playlist(tmp_path, text))
    _run(app, dialog)
    assert asked == [1]
    assert dialog.status_label.text() == 'Added 2 channels from news. 1 entry could not be added.'
    assert not dialog.wait_page.details_btn.isHidden()
    assert host.stored[-1]['allow_commands'] is False


def _wait_job(app, dialog, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if dialog._job is not None and not dialog._job.is_running():
            break
        time.sleep(0.02)
    for _ in range(5):
        app.processEvents()


@pytest.mark.servers
@pytest.mark.parametrize('state', ['ready', 'busy', 'removed_server'])
def test_a_click_opens_the_page_of_a_playlist(app, state):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    host = FakeHost([BUILTIN], current=BUILTIN)
    server = 'http://gone' if state == 'removed_server' else 'builtin'
    sources = [PlaylistSource(name, f'http://example.com/{name}.m3u', server) for name in ('one', 'two')]
    host.stored = [source.to_dict() for source in sources]
    if state == 'busy':
        host.busy.add(source_key(sources[1]))
    dialog = panel(host) if state != 'removed_server' else panel(host, orphans=True)
    dialog.show()
    app.processEvents()
    try:
        position = dialog.source_list.visualItemRect(dialog.source_list.item(1)).center()
        QTest.mouseClick(dialog.source_list.viewport(), Qt.MouseButton.LeftButton, pos=position)
        assert dialog.page_title.text() == 'two' and dialog._page_view.isVisible()
        assert dialog.refresh_btn.isEnabled() is (state == 'ready')
        # An edit can be made during an update; it waits for that one.
        assert dialog.playlist.edit_btn.isEnabled() is (state != 'removed_server')
        dialog.back_btn.click()
        assert dialog._list_view.isVisible() and dialog.source_list.hasFocus()
    finally:
        dialog.close_down()


@pytest.mark.servers
def test_playlists_dialog_refreshes_and_removes(app, tmp_path, monkeypatch):
    removed = []
    patch_all(monkeypatch, 'remove_playlist', lambda _admin, source: removed.append(source.name))
    host = FakeHost([BUILTIN], current=BUILTIN)
    importer = AddIptv(host)
    importer.location_input.setText(_playlist(tmp_path, TWO))
    _run(app, importer)

    dialog = panel(host)
    assert dialog.source_list.count() == 1
    assert dialog.source_list.item(0).text() == 'news'
    open_page(dialog)
    # Not checked yet is nothing to point out.
    assert dialog.playlist.check_row.isHidden()
    dialog.refresh_btn.click()
    _wait_job(app, dialog)
    assert dialog.status_label.text() == (
        'The channels from news are up to date. Stream checks were skipped. '
        'To test the channels, choose Settings → Channels → Check channels now.'
    )

    remove(dialog)
    _wait_job(app, dialog)
    assert removed == ['news']
    assert host.stored == []
    assert dialog.status_label.text() == 'Removed the channels from news.'
    assert dialog.source_list.count() == 0 and dialog.note_title.text() == 'No networks yet'


@pytest.mark.servers
def test_one_job_per_playlist(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    location = _playlist(tmp_path, TWO)
    host.busy.add(source_key(PlaylistSource('news', location, 'builtin')))
    dialog = AddIptv(host)
    dialog.location_input.setText(location)
    _run(app, dialog)
    assert dialog.status_label.text() == dialogs.BUSY
    assert dialog.import_btn.isEnabled()


@pytest.mark.servers
def test_missing_guide_does_not_fail_the_import(app, tmp_path, monkeypatch):
    def broken(*_args):
        raise server_playlists.PlaylistError('The program guide could not be loaded.')

    patch_all(monkeypatch, 'load_guide', broken)
    host = FakeHost([OTHER], current=OTHER)
    dialog = AddIptv(host)
    text = TWO.replace('#EXTM3U', '#EXTM3U x-tvg-url="http://127.0.0.1:1/guide.xml"')
    dialog.location_input.setText(_playlist(tmp_path, text))
    _run(app, dialog)
    assert dialog.status_label.text() == 'Added 2 channels from news. The program guide could not be loaded.'


@pytest.mark.servers
def test_a_server_on_this_computer_gets_the_guide_as_a_guide_source(app, tmp_path, monkeypatch):
    sent = []
    patch_all(monkeypatch, 'load_guide', lambda *args: sent.append(args))
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    text = TWO.replace('#EXTM3U', '#EXTM3U x-tvg-url="http://127.0.0.1:1/guide.xml"')
    dialog.location_input.setText(_playlist(tmp_path, text))
    _run(app, dialog)
    assert dialog.status_label.text() == 'Added 2 channels from news.'
    assert sent == []
    assert host.synced == [(BUILTIN['url'], 'news', 'http://127.0.0.1:1/guide.xml', 2)]


@pytest.mark.servers
@pytest.mark.parametrize('hide_dead', [False, True])
def test_import_finishes_without_testing_streams(app, tmp_path, monkeypatch, hide_dead):
    class Unscanned(FakeAdmin):
        def create_mux(self, network_uuid, conf):
            uuid = super().create_mux(network_uuid, conf)
            self.muxes[uuid].update(scan_state=0, scan_result=0)
            return uuid

        def scan_network(self, _network_uuid):
            pytest.fail('Import must not scan the playlist')

    patch_all(monkeypatch, 'TvhAdmin', Unscanned)
    patch_all(monkeypatch, 'wait_for_checks', lambda *_a, **_kw: pytest.fail('Unexpected checks'))
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.hide_dead = hide_dead
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    job = server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True)
    assert _finish(app, job) == ['Added 2 channels from news.']
    stored = PlaylistSource.from_dict(host.stored[-1])
    assert len(stored.muxes) == 2
    assert stored.health == {}
    assert stored.health_totals['untested'] == 2
    assert stored.last_checked == 0
    network = FakeAdmin.servers[BUILTIN['url']]['networks']['net']
    assert network['scan_create'] is False
    assert network['skipinitscan'] is True


def _finish(app, job, timeout=10):
    events = []
    job.checking.connect(lambda: events.append('checking'))
    job.finished.connect(lambda message, _skipped: events.append(message))
    job.failed.connect(lambda message: events.append(('failed', message)))
    job.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and job.is_running():
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    return events


class _OneDead(FakeAdmin):
    """The second stream fails the server's test; each mux feeds one channel."""

    hidden = []

    def create_mux(self, network_uuid, conf):
        uuid = super().create_mux(network_uuid, conf)
        if uuid == 'm2':
            self.muxes[uuid].update(scan_result=2)
        return uuid

    def list_services(self, mux_uuids, fields=None, network_uuid=""):
        return [{'uuid': f's{uuid}', 'multiplex_uuid': uuid, 'enabled': True, 'channel': [f'c{uuid}']}
                for uuid in self.muxes if uuid in set(mux_uuids)]

    def save(self, nodes):
        _OneDead.hidden.extend(node['uuid'] for node in nodes if node.get('enabled') is False)


@pytest.mark.servers
def test_manual_check_without_hiding_tests_and_marks_failures(app, tmp_path, monkeypatch):
    patch_all(monkeypatch, 'TvhAdmin', _OneDead)
    _OneDead.hidden = []
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.hide_dead = False
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    events = _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, action=server_playlists.PlaylistJob.CHECK))
    assert events == ['checking', 'Checked the channels from news: 1 working. 1 is marked in the channel list because it is not working.']
    assert _OneDead.hidden == []
    health = PlaylistSource.from_dict(host.stored[-1]).health
    assert [item['channels'] for item in health.values() if item['status'] == 'failed'] == [['cm2']]


@pytest.mark.servers
def test_turning_hiding_off_during_the_test_marks_instead(app, tmp_path, monkeypatch):
    class SlowScan(_OneDead):
        def create_mux(self, network_uuid, conf):
            uuid = super().create_mux(network_uuid, conf)
            self.muxes[uuid]['scan_state'] = 1
            return uuid

    patch_all(monkeypatch, 'TvhAdmin', SlowScan)
    SlowScan.hidden = []
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    job = server_playlists.PlaylistJob(host, source, BUILTIN, action=server_playlists.PlaylistJob.CHECK)

    def finish_scans():
        host.hide_dead = False
        for mux in FakeAdmin.servers[BUILTIN['url']]['muxes'].values():
            mux['scan_state'] = 0

    job.checking.connect(finish_scans)
    events = _finish(app, job)
    assert events == ['checking', 'Checked the channels from news: 1 working. 1 is marked in the channel list because it is not working.']
    assert SlowScan.hidden == []


@pytest.mark.servers
def test_check_and_show_every_channel_of_an_imported_playlist(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.hide_dead = False
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    source = PlaylistSource.from_dict(host.stored[-1])

    check = server_playlists.PlaylistJob(host, source, BUILTIN, action=server_playlists.PlaylistJob.CHECK)
    assert _finish(app, check) == ['checking', 'Checked the channels from news: all 2 are working.']
    show = server_playlists.PlaylistJob(host, source, BUILTIN, action=server_playlists.PlaylistJob.SHOW)
    assert _finish(app, show) == ['Every channel from news is shown.']

    gone = PlaylistSource('old', source.location, 'builtin', network_uuid='nope')
    check = server_playlists.PlaylistJob(host, gone, BUILTIN, action=server_playlists.PlaylistJob.CHECK)
    assert _finish(app, check) == [('failed', server_playlists.NETWORK_GONE)]


def test_settings_toggle_hiding_and_check_now(app, monkeypatch):
    from PyQt6.QtWidgets import QFileDialog

    from tvhplayer.settings_dialog import SettingsDialog

    class Host:
        def __init__(self):
            self.hide = True
            self.jobs = []
            self.checks = 0

        def playlist_updates(self):
            return 'never'

        def hides_dead_channels(self):
            return self.hide

        class startup:
            chosen = {'start_play': 'nothing', 'start_channel': {}, 'start_view': '', 'start_source': '',
                      'start_fullscreen': False, 'start_muted': False}
            choice = chosen.get
            choose = chosen.__setitem__

            @staticmethod
            def sources():
                return [('Home', 'home')]

            @staticmethod
            def favorites():
                return []

        def shows_last_watched(self):
            return True

        def shows_continue_watching(self):
            return True

        def set_shows_continue_watching(self, on):
            pass

        def shows_suggestions(self):
            return True

        def start_background(self):
            return 'black'

        def start_background_moves(self):
            return True

        def set_start_background(self, key):
            pass

        def set_start_background_moves(self, on):
            pass

        def suggests_from(self):
            return ['favorites']

        def suggestion_groups(self):
            return []

        def hidden_shows(self):
            return []

        def has_recent_channels(self):
            return False

        def favorite_teams(self):
            return []

        def online_recommendations(self):
            return False

        def set_online_recommendations(self, on):
            pass

        def online_service_chosen(self, key):
            return True

        def set_online_service_chosen(self, key, on):
            pass

        from tvhplayer.core.player import HARDWARE_DECODING_DEFAULT

        decoder = HARDWARE_DECODING_DEFAULT

        def hardware_decoding(self):
            return self.decoder

        def set_hardware_decoding(self, mode):
            self.decoder = mode

        def language(self, key):
            return ''

        def set_language(self, key, value):
            pass

        def starts_channels_fast(self):
            return False

        def set_starts_channels_fast(self, on):
            self.fast_start = on

        chosen_buffering, bitrate = 'off', 'max'

        def buffering(self):
            return self.chosen_buffering

        def set_buffering(self, choice):
            self.chosen_buffering = choice

        def stream_bitrate(self):
            return self.bitrate

        def set_stream_bitrate(self, bitrate):
            self.bitrate = bitrate

        timeshift_disk = False
        timeshift_size = 4

        def timeshift_on_disk(self):
            return self.timeshift_disk

        def set_timeshift_on_disk(self, on):
            self.timeshift_disk = on

        def timeshift_gb(self):
            return self.timeshift_size

        def set_timeshift_gb(self, gb):
            self.timeshift_size = gb

        def uses_live_resize(self):
            return getattr(self, 'live_resize', False)

        def set_uses_live_resize(self, on):
            self.live_resize = on

        def shows_channel_logos(self):
            return True

        def set_shows_channel_logos(self, on):
            self.logos = on

        def set_hides_dead_channels(self, on):
            self.hide = on

        mark = True

        def marks_dead_channels(self):
            return self.mark

        def set_marks_dead_channels(self, on):
            self.mark = on

        def local_recording_dir(self):
            # The dialog shows what the host saved, not the path it was given.
            return getattr(self, 'folder', '/videos')

        def set_local_recording_dir(self, folder):
            self.folder = folder
            return True

        def recording_format(self):
            return 'ts'

        def set_recording_format(self, fmt):
            self.format = fmt

        def recording_ffmpeg_options(self):
            return getattr(self, 'options', '')

        def set_recording_ffmpeg_options(self, text):
            self.options = text

        def converts_after_recording(self):
            return False

        def set_converts_after_recording(self, on):
            self.convert = on

        def convert_options(self):
            return getattr(self, 'convert_text', '') or '-c:v libx264 -crf 18'

        def set_convert_options(self, text):
            self.convert_text = text

        def deletes_converted_original(self):
            return False

        def set_deletes_converted_original(self, on):
            self.delete = on

        builtin = object()
        padding = (2, 5)
        space = 5
        picon_job = None
        picons = 0

        def picon_count(self):
            return self.picons

        def download_picons(self):
            from PyQt6.QtCore import QObject, pyqtSignal

            class Job(QObject):
                progress = pyqtSignal(int, int)
                finished = pyqtSignal(object, str)

            self.picon_job = Job()
            return self.picon_job

        def remove_picons(self):
            self.picons = 0

        def recording_padding(self):
            return self.padding

        def set_recording_padding(self, early, late):
            self.padding = (early, late)

        def low_space_gb(self):
            return self.space

        def set_low_space_gb(self, gb):
            self.space = gb

        def stays_awake_for_scheduled(self):
            return True

        def set_stays_awake_for_scheduled(self, on):
            self.awake = on

        def conversion_problem(self, text):
            return 'This ffmpeg has no nope encoder.' if 'nope' in text else ''

        def check_playlist_channels(self):
            self.checks += 1
            return list(self.jobs)

        def playlist_check_text(self):
            return ''

        def playlist_checks(self):
            return self.jobs

        def playlist_sources(self):
            return list(self.sources)

        def server_for_playlist(self, source):
            return None if source.server == 'http://gone' else {'url': source.server}

        sources = []

        def theme_choice(self):
            return 'TVHplayer'

        def set_theme_choice(self, theme):
            self.theme = theme

        def running_theme(self):
            return 'TVHplayer'

        def color_scheme_choice(self):
            return 'system'

        def set_color_scheme_choice(self, mode):
            self.color_scheme = mode

        accent = 'sage'
        window_color = 'default'

        def accent_choice(self):
            return self.accent

        def set_accent_choice(self, key):
            self.accent = key

        def window_color_choice(self):
            return self.window_color

        def set_window_color_choice(self, key):
            self.window_color = key

        title_bar = False

        def can_draw_title_bar(self):
            return True

        def draws_title_bar(self):
            return self.title_bar

        def set_draws_title_bar(self, on):
            self.title_bar = on

        def channel_list_action(self, key):
            from PyQt6.QtGui import QAction
            actions = self.__dict__.setdefault('actions', {})
            if key not in actions:
                actions[key] = QAction(key)
                actions[key].setCheckable(True)
                actions[key].setChecked(key == 'logos')
            return actions[key]

        def channel_density(self):
            return 'comfortable'

        updates = True
        update_checks = 0

        def checks_for_updates(self):
            return self.updates

        def set_checks_for_updates(self, on):
            self.updates = on

        def check_for_updates(self):
            self.update_checks += 1

    host = Host()
    dialog = SettingsDialog(host)
    assert dialog.nav.item(dialog.nav.count() - 1).text() == 'Updates'
    assert dialog.updates_check.isChecked()
    dialog.updates_check.click()
    assert host.updates is False
    dialog.updates_btn.click()
    assert host.update_checks == 1
    # General opens first; Appearance controls remain available on the next page.
    assert dialog.nav.item(0).text() == 'General'
    assert dialog.pages.currentWidget().widget().findChild(QLabel, 'pageTitle').text() == 'General'
    from tvhplayer.settings_widgets import StatusStrip
    assert not dialog.findChildren(StatusStrip)
    dialog.nav.setCurrentRow(1)
    assert dialog.title_bar_check.isVisibleTo(dialog)
    assert dialog._title_bar_row.description.text() == 'Takes effect the next time TVHplayer starts.'
    assert dialog.title_bar_check.accessibleDescription() == 'Takes effect the next time TVHplayer starts.'
    assert not dialog.title_bar_check.isChecked()
    dialog.title_bar_check.click()
    assert host.title_bar is True
    assert dialog.accent_combo.currentData() == 'sage'
    assert not dialog.accent_combo.itemIcon(0).isNull()
    dialog.accent_combo.setCurrentIndex(dialog.accent_combo.findData('ocean'))
    QApplication.processEvents()
    assert host.accent == 'ocean'
    assert dialog.window_color_combo.currentData() == 'default'
    assert dialog.window_color_combo.isVisibleTo(dialog)
    dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData('Organic'))
    QApplication.processEvents()
    assert host.theme == 'Organic'
    assert dialog.window_color_combo.isVisibleTo(dialog)
    dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData('Fusion'))
    QApplication.processEvents()
    assert host.theme == 'Fusion'
    assert not dialog.window_color_combo.isVisibleTo(dialog)
    assert dialog.hide_check.isChecked()
    assert dialog.mark_check.isChecked()
    dialog.mark_check.click()
    assert host.mark is False
    dialog.mark_check.click()
    assert host.mark is True
    assert dialog.start_play_combo.currentData() == 'nothing' and not dialog.start_full_check.isEnabled()
    dialog.start_play_combo.setCurrentIndex(dialog.start_play_combo.findData('channel'))
    assert host.startup.chosen['start_play'] == 'channel' and dialog.start_full_check.isEnabled()
    from tvhplayer.core.player import HARDWARE_DECODING_DEFAULT

    assert dialog.hardware_decoding_combo.currentData() == HARDWARE_DECODING_DEFAULT
    for mode in ('auto-safe', 'auto-copy', 'nvdec-copy', 'no'):
        dialog.hardware_decoding_combo.setCurrentIndex(dialog.hardware_decoding_combo.findData(mode))
        assert host.decoder == mode
    assert not dialog.fast_start_check.isChecked()
    dialog.fast_start_check.click()
    assert host.fast_start is True
    assert dialog.buffering_combo.currentText() == 'Off' and dialog.bitrate_combo.currentText() == 'Highest'
    dialog.buffering_combo.setCurrentIndex(dialog.buffering_combo.findText('Very stable — 30 seconds'))
    dialog.bitrate_combo.setCurrentIndex(dialog.bitrate_combo.findText('Up to 4 Mb/s'))
    assert host.chosen_buffering == 'very_stable' and host.bitrate == 4_000_000
    assert not dialog.timeshift_check.isChecked()
    assert not dialog._timeshift_size_row.isEnabled()
    dialog.timeshift_check.click()
    assert host.timeshift_disk is True
    assert dialog._timeshift_size_row.isEnabled()
    dialog.timeshift_spin.setValue(10)
    dialog.timeshift_spin.editingFinished.emit()
    assert host.timeshift_size == 10
    assert not dialog.live_resize_check.isChecked()
    dialog.live_resize_check.click()
    assert host.live_resize is True
    assert dialog.folder_edit.text() == '/videos'
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_a: '/recordings')
    dialog.folder_btn.click()
    assert host.folder == '/recordings'
    assert dialog.folder_edit.text() == '/recordings'
    assert dialog.format_combo.currentData() == 'ts'
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData('mp4'))
    assert host.format == 'mp4'
    assert dialog.awake_check.isChecked()
    assert dialog.logos_check.isChecked()
    dialog.logos_check.click()
    assert host.logos is False
    assert dialog.picon_btn.text() == '&Download Picons'
    assert not dialog.picon_remove_btn.isEnabled()
    dialog.picon_btn.click()
    assert not dialog.picon_btn.isEnabled()
    host.picon_job.progress.emit(5, 10)
    assert dialog.picon_progress.value() == 5
    host.picons = 24054
    host.picon_job.finished.emit(None, '')
    assert dialog.picon_btn.text() == 'Up&date Picons'
    assert dialog.picon_btn.toolTip().startswith('24,054 picons are ready.')
    dialog.picon_remove_btn.click()
    assert dialog.picon_btn.toolTip() == 'No picons downloaded.'
    assert (dialog.early_spin.value(), dialog.late_spin.value(), dialog.space_spin.value()) == (2, 5, 5)
    dialog.late_spin.setValue(10)
    dialog.space_spin.setValue(0)
    assert dialog.space_spin.text() == 'Never'
    dialog._padding_edited()
    dialog._space_edited()
    assert host.padding == (2, 10)
    assert host.space == 0
    dialog.awake_check.click()
    assert host.awake is False
    dialog.options_edit.setText('-metadata "title=unclosed')
    dialog._options_edited()
    assert not hasattr(host, 'options')
    assert 'not saved' in dialog.options_edit.toolTip()
    dialog.options_edit.setText(' -b:a 128k ')
    dialog._options_edited()
    assert host.options == '-b:a 128k'
    assert 'not saved' not in dialog.options_edit.toolTip()

    assert not dialog.delete_check.isEnabled()
    dialog.convert_check.click()
    assert host.convert is True and dialog.delete_check.isEnabled()
    dialog.delete_check.click()
    assert host.delete is True
    dialog.convert_edit.setText('-c:v nope')
    dialog._convert_edited()
    assert host.convert_text == '-c:v nope'
    assert 'no nope encoder' in dialog.convert_edit.toolTip()
    dialog.convert_edit.setText('')
    dialog._convert_edited()
    assert host.convert_text == ''
    assert dialog.convert_edit.text() == '-c:v libx264 -crf 18'
    assert 'no nope encoder' not in dialog.convert_edit.toolTip()
    dialog.hide_check.click()
    assert host.hide is False
    dialog.check_btn.click()
    assert host.checks == 1
    assert dialog.check_btn.toolTip() == 'There are no imported playlists to check.'
    host.sources = [PlaylistSource('old', 'http://x/old.m3u', 'http://gone')]
    dialog.check_btn.click()
    assert dialog.check_btn.toolTip() == 'The server of 1 playlist was removed, so it cannot be checked.'


@pytest.mark.servers
def test_a_playlist_being_updated_cannot_be_refreshed(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    importer = AddIptv(host)
    location = _playlist(tmp_path, TWO)
    importer.location_input.setText(location)
    _run(app, importer)

    # An update started elsewhere, such as the refresh at startup.
    host.busy.add(source_key(PlaylistSource('news', location, 'builtin')))
    dialog = panel(host)
    assert dialog.source_list.item(0).data(STATUS_ROLE) == 'Updating…'
    open_page(dialog)
    assert not dialog.refresh_btn.isEnabled() and not dialog.playlist.choose_btn.isEnabled()
    assert dialog.remove_btn.isEnabled()

    host.busy.clear()
    dialog._follow_busy()
    assert dialog.source_list.item(0).text() == 'news'
    assert dialog.refresh_btn.isEnabled()
    assert dialog.remove_btn.isEnabled()


@pytest.mark.servers
def test_removing_a_playlist_being_updated_stops_the_update_first(app, tmp_path, monkeypatch):
    class SlowScan(FakeAdmin):
        def create_mux(self, network_uuid, conf):
            uuid = super().create_mux(network_uuid, conf)
            self.muxes[uuid].update(scan_state=1, scan_result=0)
            return uuid

    patch_all(monkeypatch, 'TvhAdmin', SlowScan)
    removed = []
    patch_all(monkeypatch, 'remove_playlist', lambda _admin, source: removed.append(source.network_uuid))
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    job = server_playlists.PlaylistJob(host, source, BUILTIN, action=server_playlists.PlaylistJob.CHECK)
    host.kept.append(job)
    job.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not job.is_checking():
        app.processEvents()
        time.sleep(0.02)

    dialog = open_page(panel(host))
    assert dialog.remove_btn.isEnabled()
    assert dialog.refresh_btn.isHidden() and not dialog.stop_btn.isHidden()
    dialog.remove_btn.click()
    assert dialog.confirm.title.text() == 'news is being updated. Stop the update and remove its channels?'
    dialog.confirm.remove_btn.click()
    assert dialog.status_label.text() == 'Stopping the update…'
    assert dialog.is_running() and not dialog.add_btn.isEnabled()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not removed:
        app.processEvents()
        time.sleep(0.02)
    _wait_job(app, dialog)
    assert removed == ['net']
    assert host.stored == []
    assert dialog.status_label.text() == 'Removed the channels from news.'


@pytest.mark.servers
def test_removing_a_playlist_shows_no_check_text(app, tmp_path, monkeypatch):
    # A playlist half way through its check: removing it must not read as checking.
    import threading
    release = threading.Event()
    patch_all(monkeypatch, 'remove_playlist', lambda _admin, _source: release.wait(10))
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    source.health_totals = {'working': 10, 'checking': 500}
    host.stored = [source.to_dict()]
    dialog = panel(host)
    dialog.show()
    open_page(dialog)
    assert 'being checked' in dialog.playlist.check_label.text()
    dialog.hint_label.show()
    try:
        remove(dialog)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and dialog.status_label.text() != 'Removing channels…':
            app.processEvents()
            time.sleep(0.02)
        assert dialog.status_label.text() == 'Removing channels…'
        dialog._follow_busy()
        assert dialog.source_list.item(0).data(two_line_list.STATUS_ROLE) == 'Removing…'
        # Also on its page, opened again meanwhile.
        open_page(dialog)
        assert dialog.state_label.text() == 'Removing…' and not dialog.hint_label.isVisible()
        assert dialog.stop_btn.isHidden() and not dialog.refresh_btn.isEnabled() and not dialog.remove_btn.isEnabled()
    finally:
        release.set()
        _wait_job(app, dialog)
    assert dialog.status_label.text() == 'Removed the channels from news.'


@pytest.mark.servers
def test_a_server_lists_its_own_sources_and_removed_servers_the_rest(app, tmp_path):
    host = FakeHost([BUILTIN, OTHER], current=OTHER)
    host.stored = [
        PlaylistSource('news', str(tmp_path / 'news.m3u'), 'builtin').to_dict(),
        PlaylistSource('films', str(tmp_path / 'films.m3u'), OTHER['url']).to_dict(),
        PlaylistSource('old', str(tmp_path / 'old.m3u'), 'http://gone:9981').to_dict(),
    ]
    dialog = panel(host, OTHER)
    assert dialog.source_list.item(0).text() == 'films' and dialog.source_list.count() == 1
    assert dialog.add_btn.isEnabled() and not dialog.add_btn.isHidden()

    dialog.show_server(None, orphans=True)
    assert [dialog.source_list.item(row).text() for row in range(dialog.source_list.count())] == ['old']
    open_page(dialog)
    assert not dialog.refresh_btn.isEnabled() and dialog.add_btn.isHidden()
    # Only its place in this list goes, so nothing is asked.
    dialog.remove_btn.click()
    assert dialog.source_list.count() == 0 and len(host.stored) == 2

    dialog.show_server(BUILTIN, message='Not running.')
    assert dialog.note_text.text() == 'Not running.' and dialog.add_btn.isHidden()


GROUPS = (
    '#EXTM3U\n'
    '#EXTINF:-1 group-title="News",A\nhttp://x/a.ts\n'
    '#EXTINF:-1 group-title="News",B\nhttp://x/b.ts\n'
    '#EXTINF:-1 group-title="Sport",C\nhttp://x/c.ts\n'
)


def _grouped_plans():
    from tvhplayer.core.playlist import parse_playlist
    from tvhplayer.core.stream_commands import plan_channels

    plans, _skipped = plan_channels(parse_playlist(GROUPS), '/usr/bin/ffmpeg', 'news')
    return plans


@pytest.mark.servers
def test_choose_window_selects_groups_and_searches(app):
    plans = _grouped_plans()
    source = PlaylistSource('news', '/tmp/news.m3u', 'builtin', left_out=['name:B'])
    dialog = source_pages.ChooseStep(plans, source)
    model = dialog.chooser.model
    groups = [model.index(row, 0) for row in range(model.rowCount())]
    assert [index.data() for index in groups] == ['News (2)', 'Sport (1)']
    assert groups[0].data(dialogs.Qt.ItemDataRole.CheckStateRole) == dialogs.Qt.CheckState.PartiallyChecked
    assert dialog.chooser.chosen_keys() == ['name:A', 'name:C']
    assert dialog.chooser.count_label.text() == '2 channels in 2 groups'

    dialog.chooser.search_input.setText('sport')
    app.processEvents()
    assert [model.index(row, 0).data() for row in range(model.rowCount())] == ['Sport (1)']
    dialog.chooser.none_btn.click()
    assert dialog.chooser.chosen_keys() == ['name:A']
    dialog.chooser.search_input.setText('')
    dialog.chooser.none_btn.click()
    assert dialog.chooser.chosen_keys() == []
    assert not dialog.save_btn.isEnabled()
    dialog.chooser.all_btn.click()
    assert dialog.chooser.chosen_keys() == ['name:A', 'name:B', 'name:C']
    sport = model.index(1, 0)
    assert model.setData(sport, dialogs.Qt.CheckState.Unchecked.value, dialogs.Qt.ItemDataRole.CheckStateRole)
    assert dialog.chooser.chosen_keys() == ['name:A', 'name:B']
    assert dialog.chooser.count_label.text() == '2 channels in 1 group'
    news_b = model.index(1, 0, model.index(0, 0))
    assert news_b.data() == 'B'
    model.setData(news_b, dialogs.Qt.CheckState.Unchecked.value, dialogs.Qt.ItemDataRole.CheckStateRole)
    assert dialog.chooser.chosen_keys() == ['name:A']
    assert model.index(0, 0).data(dialogs.Qt.ItemDataRole.CheckStateRole) == dialogs.Qt.CheckState.PartiallyChecked


@pytest.mark.alone
def test_choose_window_stays_quick_with_a_huge_playlist(app):
    # Opening it took 2 seconds for 50000 channels, and each click or key in
    # Search a third of a second, because every row was a widget item.
    from tvhplayer.core.playlist_source import ChannelPlan
    plans = [ChannelPlan(f'id:{i}', f'Channel {i}', 'x', groups=[f'Group {i % 300}']) for i in range(50000)]
    source = PlaylistSource('big', '/tmp/big.m3u', 'builtin')
    started = time.perf_counter()
    dialog = source_pages.ChooseStep(plans, source)
    dialog.show()
    app.processEvents()
    assert time.perf_counter() - started < 1.0
    model = dialog.chooser.model
    started = time.perf_counter()
    for row in range(20):
        model.setData(model.index(row, 0), dialogs.Qt.CheckState.Unchecked.value, dialogs.Qt.ItemDataRole.CheckStateRole)
        app.processEvents()
    assert (time.perf_counter() - started) / 20 < 0.05
    assert dialog.chooser.count_label.text() == f'{50000 - 20 * 167:,} channels in 280 groups'
    started = time.perf_counter()
    dialog.chooser._apply_filter()
    dialog.chooser.search_input.setText('channel 4999')
    dialog.chooser._apply_filter()
    app.processEvents()
    assert time.perf_counter() - started < 0.3
    dialog.close()


@pytest.mark.servers
def test_job_adds_only_the_chosen_channels(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.hide_dead = False
    source = PlaylistSource('news', _playlist(tmp_path, GROUPS), 'builtin')

    from tvhplayer.core.playlist_source import choose_channels

    def keep_news(plans, chosen):
        choose_channels(chosen, plans, ['name:A', 'name:B'])
        return True

    events = _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True, choose=keep_news))
    assert events == ['Added 2 channels from news.']
    stored = PlaylistSource.from_dict(host.stored[-1])
    assert stored.chosen_groups == ['News']
    assert sorted(stored.muxes) == ['name:A', 'name:B']

    # A refresh keeps the choice without asking.
    _finish(app, server_playlists.PlaylistJob(host, stored, BUILTIN))
    assert sorted(PlaylistSource.from_dict(host.stored[-1]).muxes) == ['name:A', 'name:B']


@pytest.mark.servers
def test_cancelling_the_choice_changes_nothing(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, GROUPS), 'builtin')
    job = server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True, choose=lambda _plans, _source: False)
    assert _finish(app, job) == [('failed', 'Nothing was changed.')]
    assert host.stored == []
    assert FakeAdmin.servers.get(BUILTIN['url'], {}).get('muxes', {}) == {}


@pytest.mark.servers
def test_refresh_says_when_no_chosen_channel_is_left(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, GROUPS), 'builtin', chosen_groups=['Films'])
    assert _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN)) == [('failed', server_playlists.NONE_CHOSEN)]


def test_user_agent_offers_common_players_and_still_takes_typed_text(app):
    form = AddIptv(FakeHost([BUILTIN], current=BUILTIN)).window.form
    combo = form.user_agent_combo
    assert combo.currentText() == 'Default' and form.user_agent() == '' and form.user_agent_input.isHidden()
    for name, agent in USER_AGENTS:
        combo.setCurrentText(name)
        assert form.user_agent() == agent
    combo.setCurrentText('Custom…')
    assert form.user_agent() == '' and not form.user_agent_input.isHidden()
    form.user_agent_input.setText(' My App ')
    assert form.user_agent() == 'My App'


@pytest.mark.servers
def test_edit_saves_new_agent_and_password_into_channels_without_reading_the_playlist(app, monkeypatch):
    from tvhplayer.core.playlist import parse_playlist
    from tvhplayer.core.stream_commands import ffmpeg_input

    loaded = []

    def load(location, cancelled=None, headers=None):
        loaded.append(location)
        playlist = parse_playlist('#EXTM3U\n#EXTINF:-1,News\nhttp://provider.example/live/user/old/1.ts\n')
        for entry in playlist.entries:
            entry.headers = dict(headers or {})
        return playlist

    patch_all(monkeypatch, 'load_xtream', load)
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.set_kind('xc')
    dialog.location_input.setText('http://provider.example')
    dialog.username_input.setText('user')
    dialog.password_input.setText('old')
    set_agent(dialog, 'Old App')
    _run(app, dialog)
    assert len(loaded) == 1
    imported = PlaylistSource.from_dict(host.stored[-1])
    assert imported.network_uuid

    dialog = edit_source(host, imported)
    assert dialog.import_btn.text() == '&Save'
    # A refresh changes the saved playlist while the window is open.
    refreshed = PlaylistSource.from_dict(host.stored[-1])
    refreshed.tags = ['Refreshed']
    host.store_playlist_source(refreshed.to_dict())
    dialog.password_input.setText('new')
    dialog.user_agent_combo.setCurrentIndex(1)
    _run(app, dialog)
    assert len(loaded) == 1
    # Saved, the window closes; the server follows on its own.
    assert dialog.is_closed
    assert host.sent_message.startswith('Saved. 1 channel from')
    [mux] = FakeAdmin.servers[BUILTIN['url']]['muxes'].values()
    assert ffmpeg_input(mux['iptv_url'][7:]) == (
        'http://provider.example/live/user/new/1.ts', {'User-Agent': 'VLC/3.0.21 LibVLC/3.0.21'},
    )
    assert len(host.stored) == 1
    saved = PlaylistSource.from_dict(host.stored[0])
    assert saved.location.endswith('username=user&password=new')
    assert saved.request_headers == {'User-Agent': 'VLC/3.0.21 LibVLC/3.0.21'}
    assert saved.tags == ['Refreshed']
    assert host.synced[-1][2] == 'http://provider.example/xmltv.php?username=user&password=new'


def _imported_xtream(app, monkeypatch, fail_at=None):
    """Import an Xtream Codes account once; returns the host, the source and the addresses read."""
    from tvhplayer.core.playlist import parse_playlist, xtream_account

    loaded = []

    def load(location, cancelled=None, headers=None):
        loaded.append(location)
        if location == fail_at:
            raise server_playlists.PlaylistError('Could not download the playlist.')
        base, user, password = xtream_account(location)
        return parse_playlist(f'#EXTM3U\n#EXTINF:-1,News\n{base}/live/{user}/{password}/1.ts\n')

    patch_all(monkeypatch, 'load_xtream', load)
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    dialog.set_kind('xc')
    dialog.location_input.setText('http://old.example')
    dialog.username_input.setText('user')
    dialog.password_input.setText('pass')
    _run(app, dialog)
    return host, PlaylistSource.from_dict(host.stored[-1]), loaded


@pytest.mark.servers
def test_edit_moves_a_playlist_to_the_providers_new_address(app, monkeypatch):
    from tvhplayer.core.stream_commands import ffmpeg_input

    host, source, loaded = _imported_xtream(app, monkeypatch)
    [uuid] = source.muxes.values()
    patch_all(monkeypatch, 'wait_for_checks', lambda *_a, **_kw: pytest.fail('Unexpected stream checks'))
    dialog = edit_source(host, source)
    dialog.location_input.setText('http://new.example')
    dialog.username_input.setText('renewed')
    _run(app, dialog)
    assert loaded[-1] == 'http://new.example/get.php?username=renewed&password=pass'
    # One playlist, at the new address, with the same channel updated in place.
    assert len(host.stored) == 1
    saved = PlaylistSource.from_dict(host.stored[0])
    assert saved.location == 'http://new.example/get.php?username=renewed&password=pass'
    assert saved.network_uuid == source.network_uuid and list(saved.muxes.values()) == [uuid]
    mux = FakeAdmin.servers[BUILTIN['url']]['muxes'][uuid]
    assert ffmpeg_input(mux['iptv_url'][7:])[0] == 'http://new.example/live/renewed/pass/1.ts'
    assert not host.busy
    # The address works, so the window is done.
    assert dialog.is_closed and dialog.saved_message


@pytest.mark.servers
def test_edit_playlist_url_updates_existing_streams_without_checks(app, tmp_path, monkeypatch):
    from tvhplayer.core.stream_commands import ffmpeg_input

    old = tmp_path / 'old.m3u'
    new = tmp_path / 'new.m3u'
    for path, host_name in ((old, 'old.example'), (new, 'new.example')):
        path.write_text('#EXTM3U\n' + ''.join(
            f'#EXTINF:-1 tvg-id="{i}",Channel {i}\nhttp://{host_name}/{i}.ts\n'
            for i in range(300)
        ))
    host = FakeHost([BUILTIN], current=BUILTIN)
    imported = AddIptv(host)
    imported.location_input.setText(str(old))
    _run(app, imported)
    source = PlaylistSource.from_dict(host.stored[-1])
    assert len(source.muxes) == 300

    def unexpected_check(*_args, **_kwargs):
        raise AssertionError('Changing a playlist address must not test streams')

    monkeypatch.setattr(FakeAdmin, 'scan_muxes', unexpected_check, raising=False)
    patch_all(monkeypatch, 'wait_for_checks', unexpected_check)
    # A previous scan still pending must not hold up this edit either.
    for row in FakeAdmin.servers[BUILTIN['url']]['muxes'].values():
        row['scan_state'] = 1
    statuses = []
    original_start = server_playlists.PlaylistJob.start

    def start(job):
        job.status.connect(statuses.append)
        original_start(job)

    monkeypatch.setattr(server_playlists.PlaylistJob, 'start', start)
    dialog = edit_source(host, source)
    dialog.location_input.setText(str(new))
    _run(app, dialog)
    assert not dialog._job.is_running()
    assert 'Stream checks were skipped.' in dialog.status_label.text()
    assert 'Updating channels…' in statuses
    assert 'Adding channels…' not in statuses
    assert 'Checking channels…' not in statuses
    assert len(host.stored) == 1
    saved = PlaylistSource.from_dict(host.stored[0])
    assert saved.location == str(new)
    assert saved.network_uuid == source.network_uuid
    assert saved.muxes == source.muxes
    rows = FakeAdmin.servers[BUILTIN['url']]['muxes']
    assert len(rows) == 300
    for key, uuid in saved.muxes.items():
        assert ffmpeg_input(rows[uuid]['iptv_url'][7:])[0] == f'http://new.example/{key[3:]}.ts'
    assert not host.busy


@pytest.mark.servers
def test_refresh_existing_playlist_does_not_restart_stream_checks(app, tmp_path, monkeypatch):
    host = FakeHost([BUILTIN], current=BUILTIN)
    path = _playlist(tmp_path, TWO)
    source = PlaylistSource('news', path, 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    original = dict(source.muxes)
    # Retry a previous refresh with pending server scans and new addresses.
    for row in FakeAdmin.servers[BUILTIN['url']]['muxes'].values():
        row['scan_state'] = 1
    _playlist(tmp_path, TWO.replace('http://x/', 'http://new.example/'))
    patch_all(monkeypatch, 'wait_for_checks', lambda *_a, **_kw: pytest.fail('Unexpected checks'))
    job = server_playlists.PlaylistJob(host, source, BUILTIN)
    events = _finish(app, job)
    assert len(events) == 1 and 'Stream checks were skipped.' in events[0]
    assert source.muxes == original
    assert all(row['scan_state'] == 0 for row in FakeAdmin.servers[BUILTIN['url']]['muxes'].values())

@pytest.mark.servers
def test_edit_to_an_address_that_does_not_work_changes_nothing(app, monkeypatch):
    bad = 'http://wrong.example/get.php?username=user&password=pass'
    host, source, _loaded = _imported_xtream(app, monkeypatch, fail_at=bad)
    dialog = edit_source(host, source)
    dialog.location_input.setText('http://wrong.example')
    _run(app, dialog)
    assert 'Could not download the playlist.' in dialog.status_label.text()
    # Still open, to correct the address.
    assert not dialog.is_closed and not dialog.saved_message
    assert [PlaylistSource.from_dict(item).location for item in host.stored] == [source.location]
    assert not host.busy


@pytest.mark.servers
def test_edit_cannot_take_the_address_of_another_playlist(app, monkeypatch):
    host, source, loaded = _imported_xtream(app, monkeypatch)
    other = PlaylistSource('Other', 'http://taken.example/get.php?username=user&password=x', 'builtin',
                           source_type='xc')
    host.stored.append(other.to_dict())
    dialog = edit_source(host, source)
    dialog.location_input.setText('http://taken.example')
    dialog.import_btn.click()
    assert dialog._job is None
    assert dialog.status_label.text().startswith('Other already reads from this address')
    assert len(loaded) == 1


@pytest.mark.servers
def test_the_list_says_what_happens_to_each_playlist(app):
    source = PlaylistSource('My list', 'http://example.com/a.m3u', 'http://tv:9981')
    other = PlaylistSource('Other', 'http://example.com/b.m3u', 'http://tv:9981')
    host = FakeHost([BUILTIN], current=BUILTIN)

    def job(action, about=source, running=True):
        made = server_playlists.PlaylistJob(host, about, BUILTIN, action=action)
        made._busy = running
        return made

    def words(own=None):
        dialog = types.SimpleNamespace(_host=host, _job=own)
        return server_sources.SourcesPanel._state(dialog, source)[1]

    assert words() == 'No channels yet' == words(job(server_playlists.PlaylistJob.REMOVE, other))
    source.muxes = {str(number): 'm' for number in range(1200)}
    assert words() == '1,200 channels'
    host.updates = '6h'
    assert words() == '1,200 channels, updated every 6 hours'
    source.update_every = 'never'
    assert words() == '1,200 channels'
    source.update_every = 'daily'
    assert words() == '1,200 channels, updated every day'
    assert words(job(server_playlists.PlaylistJob.REMOVE)) == 'Removing…'
    assert words(job(server_playlists.PlaylistJob.SYNC)) == 'Updating…'
    check = job(server_playlists.PlaylistJob.CHECK)
    host.kept.append(check)
    check.progress.emit(50, 200)
    assert words() == 'Checking 50 of 200 (25%)'
    host.kept.clear()
    host.busy.add(source_key(source))
    assert words() == 'Updating…'
    host.busy.clear()
    source.expires, source.account_checked = time.time() + 86400 * 2.5, time.time()
    assert words() == '1,200 channels. Expires in 2 days'
    source.account_status = 'expired'
    assert words() == '1,200 channels. Expired'


@pytest.mark.servers
def test_source_rows_have_two_lines_an_icon_and_words_for_screen_readers(app):
    from PyQt6.QtGui import QFontMetrics

    host = FakeHost([BUILTIN], current=BUILTIN)
    host.store_playlist_source(PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin').to_dict())
    rows = panel(host).source_list
    assert rows.sizeHintForRow(0) > 2 * QFontMetrics(rows.font()).height()
    item = rows.item(0)
    assert item.data(sources_panel.KIND_ROLE) == 'playlist' and item.toolTip() == 'IPTV'
    assert item.data(dialogs.Qt.ItemDataRole.AccessibleTextRole) == 'Sport, IPTV, Playlist, No channels yet'


@pytest.mark.servers
def test_refreshing_an_ended_subscription_says_so_and_keeps_the_channels(app, monkeypatch):
    from tvhplayer.core.playlist import AccountInfo

    host, source, _loaded = _imported_xtream(app, monkeypatch)

    def refused(*_args, **_kwargs):
        raise server_playlists.PlaylistError('Could not download the playlist.')

    patch_all(monkeypatch, 'load_xtream', refused)
    window = open_page(panel(host))
    window.refresh_btn.click()
    _wait_job(app, window)
    assert 'Could not download' in window.status_label.text() and 'Subscription' not in window.playlist.account_row.description.text()

    patch_all(monkeypatch, 'read_account', lambda *_args: AccountInfo(1, 1700000000, 'expired'))
    window.refresh_btn.click()
    _wait_job(app, window)
    assert window.status_label.text().startswith('This subscription has expired.')
    [saved] = [PlaylistSource.from_dict(data) for data in host.stored]
    assert saved.account_status == 'expired' and saved.muxes == source.muxes
    window.reload()
    assert 'Expired on 2023-11-1' in window.source_list.item(0).data(STATUS_ROLE)
    assert 'Subscription: expired on 2023-11-1' in window.playlist.account_row.description.text()
    assert window.notice.title.text().startswith('The subscription ended on 2023-11-1')


@pytest.mark.servers
def test_a_playlist_gets_the_name_the_user_types(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    location = _playlist(tmp_path, TWO)
    dialog = AddIptv(host)
    dialog.name_input.setText('  My   TV ')
    dialog.location_input.setText(location)
    _run(app, dialog)
    source = PlaylistSource.from_dict(host.stored[-1])
    assert source.name == 'My TV' and source.last_updated > 0
    networks = FakeAdmin.servers[BUILTIN['url']]['networks']
    assert networks[source.network_uuid]['networkname'] == 'My TV'

    # Renamed later, the server's network follows, and nothing else changes.
    editor = edit_source(host, source)
    assert editor.name_input.text() == 'My TV'
    editor.name_input.setText('Holiday TV')
    _run(app, editor)
    [saved] = [PlaylistSource.from_dict(data) for data in host.stored]
    assert saved.name == 'Holiday TV' and saved.muxes == source.muxes
    assert networks[source.network_uuid]['networkname'] == 'Holiday TV'

    # Emptied, the name stays.
    editor = edit_source(host, saved)
    editor.name_input.clear()
    _run(app, editor)
    assert PlaylistSource.from_dict(host.stored[-1]).name == 'Holiday TV'


def test_two_playlists_on_a_server_cannot_share_a_name(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.store_playlist_source(PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin').to_dict())
    dialog = AddIptv(host)
    dialog.name_input.setText('Sport')
    dialog.location_input.setText(_playlist(tmp_path, TWO))
    dialog.import_btn.click()
    assert dialog._job is None and len(host.stored) == 1
    assert dialog.status_label.text() == 'Another playlist on Built-in Server is already called Sport.'


@pytest.mark.servers
def test_an_edit_is_saved_at_once_whatever_the_server_does(app, monkeypatch):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin', network_uuid='net', muxes={'a': 'm'})
    host.store_playlist_source(source.to_dict())
    patch_all(monkeypatch, 'TvhAdmin', lambda _server: pytest.fail('asked the server'))

    def edit():
        return edit_source(host, PlaylistSource.from_dict(host.stored[-1]))

    # The schedule is only this app's.
    dialog = edit()
    assert dialog.update_combo.currentText() == 'Never (default)'
    dialog.update_combo.setCurrentText('Every week')
    dialog.import_btn.click()
    assert dialog.status_label.text() == 'Saved.' and host.sent is None
    assert host.stored[-1]['update_every'] == 'weekly' and host.stored[-1]['applied'] is None

    # An update is running.
    host.busy.add(source_key(source))
    dialog.name_input.setText('Football')
    dialog.import_btn.click()
    assert dialog.status_label.text() == 'Saved. The channels take the changes when the current update ends.'
    assert host.stored[-1]['name'] == 'Football' and host.stored[-1]['applied']['name'] == 'Sport'
    host.busy.clear()

    # The server is off; what it still has is remembered from the first edit on.
    host.reachable = False
    dialog = edit()
    set_agent(dialog, 'VLC')
    dialog.import_btn.click()
    assert dialog.status_label.text() == (
        'Saved. The channels take the changes once Built-in Server can be reached.')
    [saved] = [PlaylistSource.from_dict(data) for data in host.stored]
    assert saved.request_headers == {'User-Agent': 'VLC'} and saved.muxes == {'a': 'm'}
    assert saved.applied == {'name': 'Sport', 'location': source.location, 'request_headers': {}}


@pytest.mark.servers
def test_an_edit_the_server_refuses_is_kept(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin', network_uuid='gone')
    host.store_playlist_source(source.to_dict())
    window = open_page(panel(host))
    window.playlist.edit_btn.click()
    editor = window.playlist.editor
    editor.form.name_input.setText('Football')
    editor.save_btn.click()
    assert window.playlist.editor is None and not window.playlist.account_row.isHidden()
    assert window.status_label.text() == 'Saved. Updating the channels on Built-in Server…'
    assert window.page_title.text() == 'Football' == window.source_list.item(0).text()
    deadline = time.monotonic() + 10
    while host.sent.is_running() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert window.status_label.text() == dialogs.waits_for_server('Built-in Server')
    assert host.stored[-1]['name'] == 'Football' and host.stored[-1]['applied']['name'] == 'Sport'
    window.close_down()


@pytest.mark.servers
def test_a_playlist_is_renamed_by_its_title(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    for name in ('Films', 'Sport'):
        host.store_playlist_source(PlaylistSource(name, f'http://example.com/{name}.m3u', 'builtin', muxes={'a': 'm'}).to_dict())
    window = open_page(panel(host), 'Sport')

    def rename(name):
        window.page_title.clicked.emit()
        window.title_edit.setText(name)
        window.title_edit.ended.emit(True)

    rename('Films')
    assert window.status_label.text() == 'Another playlist on Built-in Server is already called Films.'
    rename('Football')
    assert window.page_title.text() == 'Football' and window.status_label.text() == 'Saved.'
    assert sorted(item['name'] for item in host.stored) == ['Films', 'Football'] and host.stored[-1]['muxes'] == {'a': 'm'}
    # The title is the one place for it, but not while the account is being changed.
    window.playlist.edit()
    assert window.playlist.editor.form.name_input.parentWidget().isHidden()
    assert not window._can_rename(window._opened) and 'rename' not in window.page_title.toolTip()
    window.close_down()


@pytest.mark.servers
def test_when_a_playlist_updates_is_chosen_on_its_page(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin', network_uuid='net', muxes={'a': 'm'})
    host.store_playlist_source(source.to_dict())
    window = open_page(panel(host))
    combo = window.playlist.update_combo
    assert combo.currentText() == 'Never (default)' and window.state_label.text() == '1 channel'
    window.playlist.edit()
    combo.setCurrentText('Every week')
    assert host.stored[-1]['update_every'] == 'weekly' and host.stored[-1]['applied'] is None and host.sent is None
    assert window.state_label.text() == '1 channel, updated every week' and host.stored[-1]['muxes'] == {'a': 'm'}
    # An editor that was open does not undo it.
    window.playlist.editor.form.name_input.setText('Football')
    window.playlist.editor.save_btn.click()
    assert host.stored[-1]['name'] == 'Football' and host.stored[-1]['update_every'] == 'weekly'
    window.close_down()


@pytest.mark.servers
def test_a_new_address_is_read_on_the_page(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    window = open_page(panel(host))
    window.playlist.edit()
    editor = window.playlist.editor
    editor.form.location_input.setText(str(tmp_path / 'gone.m3u'))
    editor.save_btn.click()
    assert window.is_running() and not window.remove_btn.isEnabled()
    _until(app, lambda: not window.is_running())
    # It does not work, so nothing has changed and the fields are still there.
    assert window.playlist.editor is editor and editor.status_label.text() and window.remove_btn.isEnabled()
    other = tmp_path / 'other.m3u'
    other.write_text(TWO, encoding='utf-8')
    editor.form.location_input.setText(str(other))
    editor.save_btn.click()
    _until(app, lambda: window.playlist.editor is None)
    assert [item['location'] for item in host.stored] == [str(other)]
    # The page is that of the same source, with its new address.
    assert window.stack.currentWidget() is window._page_view
    assert window.playlist.account_row.description.text().endswith('other.m3u')
    assert (window.playlist.account_row.description.toolTip() or window.playlist.account_row.description.text()) == str(other)
    window.close_down()


def _until(app, condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


@pytest.mark.servers
def test_channels_are_selected_on_the_page(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin')
    _finish(app, server_playlists.PlaylistJob(host, source, BUILTIN, first_import=True))
    window = open_page(panel(host))
    from PyQt6.QtCore import Qt

    # Cancelled, nothing changes.
    window.playlist.choose_btn.click()
    _until(app, lambda: window.step is not None)
    window.step.cancel_btn.click()
    assert window.step is None and not window.is_running() and len(host.stored[-1]['muxes']) == 2
    window.playlist.choose_btn.click()
    _until(app, lambda: window.step is not None)
    model = window.step.chooser.model
    model.setData(model.index(1, 0), Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
    window.step.save_btn.click()
    _until(app, lambda: not window.is_running())
    assert list(host.stored[-1]['muxes']) == ['name:A'] and not host.busy
    # Read for a page that was left meanwhile, they are not asked for.
    window.playlist.choose_btn.click()
    window.back()
    _until(app, lambda: not window.is_running())
    assert window.step is None and window.stack.currentWidget() is window._list_view
    # Closing the window while they are being selected ends it, and lets go of the playlist.
    open_page(window)
    window.playlist.choose_btn.click()
    _until(app, lambda: window.step is not None)
    assert window.can_close() and not host.busy
    window.close_down()


@pytest.mark.servers
def test_an_update_can_be_stopped_from_the_page(app, tmp_path, monkeypatch):
    import threading
    release, real = threading.Event(), server_playlists.load_playlist
    patch_all(monkeypatch, 'load_playlist', lambda *args, **kwargs: release.wait(10) and real(*args, **kwargs))
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.stored = [PlaylistSource('news', _playlist(tmp_path, TWO), 'builtin', muxes={'a': 'm'}).to_dict()]
    window = open_page(panel(host))
    window.refresh_btn.click()
    assert window.refresh_btn.isHidden() and not window.stop_btn.isHidden() and not window.progress_bar.isHidden()
    assert window.state_label.text() == 'Updating…' and not window.playlist.choose_btn.isEnabled()
    window.stop_btn.click()
    release.set()
    _until(app, lambda: not window.is_running())
    assert window.stop_btn.isHidden() and window.progress_bar.isHidden() and window.status_label.text() == 'Import stopped.'
    assert host.stored[-1]['muxes'] == {'a': 'm'}
    window.close_down()


@pytest.mark.servers
@pytest.mark.parametrize('days, status, title, primary', [
    (5.5, 'active', 'The subscription ends in 5 days', False),
    (-3, 'expired', 'The subscription ended on ', True),
    (90, 'banned', 'The provider has blocked this account', True),
    (90, 'active', '', False),
])
def test_an_account_that_ends_is_pointed_out(app, days, status, title, primary):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('TV', dialogs_url('me', 'secret'), 'builtin', source_type='xc', account_status=status)
    source.expires, source.account_checked = time.time() + 86400 * days, time.time()
    host.stored = [source.to_dict()]
    window = open_page(panel(host))
    assert window.notice.title.text().startswith(title) and window.notice.isHidden() is (not title)
    account = window.playlist.account_row.description.text()
    assert account.startswith('http://provider.example:8080, user me') and 'secret' not in account
    # Said once: green while it runs, in words when not.
    assert window.playlist.badge.isHidden() is ('Subscription: ' in account) is bool(title)
    if title:
        assert bool(window.notice_btn.property('primary')) is primary
        window.notice_btn.click()
        assert window.playlist.editor is not None and window.notice.isHidden()
        window.playlist.editor.close_btn.click()
        assert window.playlist.editor is None and not window.notice.isHidden()
    window.close_down()


def dialogs_url(user, password):
    from tvhplayer.core.playlist import xtream_playlist_url

    return xtream_playlist_url('http://provider.example:8080', user, password)


@pytest.mark.servers
def test_a_playlist_never_imported_is_renamed_without_importing_it(app, monkeypatch):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin')
    host.store_playlist_source(source.to_dict())
    patch_all(monkeypatch, 'load_playlist', lambda *_a, **_k: pytest.fail('read the playlist'))
    dialog = edit_source(host, source)
    dialog.name_input.setText('Football')
    dialog.import_btn.click()
    assert dialog.status_label.text() == 'Saved.' and host.stored[-1]['name'] == 'Football'


@pytest.mark.servers
def test_an_update_does_not_undo_an_edit_made_meanwhile(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin', network_uuid='net')
    job = server_playlists.PlaylistJob(host, source, BUILTIN)
    job._sending = source.server_settings()
    written = dict(source.to_dict(), muxes={'a': 'm'})
    source.edit(name='Football', update_every='daily')
    job._store_checkpoint(written)
    saved = PlaylistSource.from_dict(host.stored[-1])
    assert (saved.name, saved.update_every, saved.muxes) == ('Football', 'daily', {'a': 'm'})
    # The update gave the server the old name; the new one is still to be sent.
    source.mark_applied(job._sending)
    assert source.applied['name'] == 'Sport'
    source.edit(name='Sport')
    assert source.applied is None


@pytest.mark.servers
def test_check_results_group_the_channels_that_need_attention(app):
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'http://tv')
    assert server_playlists.health_text(source) == server_playlists.NOT_CHECKED and server_playlists.health_details(source) == ''
    source.health = {
        'a': {'name': 'Zulu', 'status': 'failed', 'checked': 1700000000}, 'b': {'name': 'alpha', 'status': 'failed'},
        'c': {'status': 'untested'}, 'd': {'name': 'Odd', 'status': 'failed', 'checked': 'x'},
    }
    source.health_totals = {'working': 5, 'failed': 3, 'untested': 1, 'checking': 0}
    source.muxes = {str(number): str(number) for number in range(9)}
    lines = server_playlists.health_details(source).splitlines()
    assert lines[:3] == ['Not working (3)', '    alpha', '    Odd'] and lines[3].startswith('    Zulu — checked 2023-11-1')
    assert lines[-2:] == ['Not checked yet (1)', '    (no name)']
    assert '3 not working' in server_playlists.health_text(source)


@pytest.mark.servers
def test_the_number_that_do_not_work_opens_the_list_of_them(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('Sport', 'http://example.com/a.m3u', 'builtin')
    source.health = {'a': {'name': 'One', 'status': 'failed'}, 'b': {'name': 'Two', 'status': 'failed'}}
    source.health_totals = {'working': 5, 'failed': 2}
    source.muxes = {str(number): str(number) for number in range(7)}
    host.stored = [source.to_dict()]
    window = open_page(panel(host))
    text, shown = window.playlist.check_label, window.playlist.failed_list
    assert '<a href="failed">2 not working</a>' in text.text() and shown.isHidden()
    text.linkActivated.emit('failed')
    assert not shown.isHidden() and 'One' in shown.toPlainText() and 'Two' in shown.toPlainText()
    text.linkActivated.emit('failed')
    assert shown.isHidden()
    text.linkActivated.emit('failed')
    # Part of them checked, the rest is said.
    source.health, source.health_totals = {}, {'working': 5, 'untested': 2}
    host.stored = [source.to_dict()]
    window.reload()
    assert '5 working, 2 not checked yet' in text.text()
    # With nothing wrong there is nothing to open.
    source.health, source.health_totals = {}, {'working': 7}
    host.stored = [source.to_dict()]
    window.reload()
    assert '<a' not in text.text() and '7 working' in text.text() and text.textFormat() == dialogs.Qt.TextFormat.PlainText
    assert shown.isHidden()
    window.close_down()


@pytest.mark.servers
def test_source_buttons_show_their_whole_text(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    host.store_playlist_source(PlaylistSource('Sport with a very long name ' * 6, 'http://example.com/' + 'a' * 200, 'builtin').to_dict())
    dialog = open_page(panel(host))
    dialog.show()
    dialog.resize(600, 420)
    app.processEvents()
    try:
        for button in (dialog.refresh_btn, dialog.playlist.choose_btn, dialog.playlist.edit_btn, dialog.remove_btn):
            assert button.width() >= button.sizeHint().width(), button.text()
            left = button.mapTo(dialog, button.rect().topLeft()).x()
            assert left >= 0 and left + button.width() <= dialog.width(), button.text()
    finally:
        dialog.close_down()


# Stalker portals

@pytest.fixture
def portal_host(app, monkeypatch):
    from tests.fake_portal import FakePortal
    from tvhplayer.core.stalker_helper import PortalHelper

    patch_all(monkeypatch, 'TvhAdmin', FakeAdmin)
    patch_all(monkeypatch, 'ffmpeg_for_server', lambda _server: 'ffmpeg')
    FakeAdmin.servers.clear()
    host = FakeHost([BUILTIN, OTHER])
    host.portals = PortalHelper()
    host.fake = FakePortal()
    yield host
    host.portals.stop()
    host.fake.close()


def _portal_job(host, server=BUILTIN):
    from tests.fake_portal import MAC
    from tvhplayer.core.stalker import portal_location

    source = PlaylistSource('Box', portal_location(host.fake.address, MAC), 'builtin', source_type='stalker')
    if host.stored:
        source = PlaylistSource.from_dict(host.stored[0])
    job = server_playlists.PlaylistJob(host, source, server)
    ends = []
    job.finished.connect(lambda message, _skipped: ends.append(message))
    job.failed.connect(ends.append)
    job.start()
    deadline = time.monotonic() + 15
    while not ends and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    job.dispose()
    return ends


@pytest.mark.servers
def test_a_portal_is_imported_with_local_addresses(portal_host):
    _portal_job(portal_host)
    saved = portal_host.stored[0]
    muxes = list(FakeAdmin.servers[BUILTIN['url']]['muxes'].values())
    assert len(muxes) == 3 and set(saved['muxes']) == {'portal:1', 'portal:2', 'portal:3'}
    assert all(f"http://127.0.0.1:{portal_host.portals.port}/portal/{saved['state_id']}/" in mux['iptv_url']
               for mux in muxes)
    assert saved['max_streams'] == 3
    # Nothing on the server holds the account.
    assert not any('00:1A' in mux['iptv_url'] or '00%3A1A' in mux['iptv_url'] for mux in muxes)


@pytest.mark.servers
def test_a_portal_that_sends_no_channels_changes_nothing(portal_host, monkeypatch):
    _portal_job(portal_host)
    before = dict(portal_host.stored[0]['muxes'])
    portal_host.fake.options['empty_lists'] = 9
    from tvhplayer.core.stalker import NO_LIST
    assert _portal_job(portal_host) == [NO_LIST]
    assert portal_host.stored[0]['muxes'] == before


@pytest.mark.servers
def test_a_portal_the_server_cannot_reach_adds_nothing(portal_host, monkeypatch):
    monkeypatch.setattr(portal_host.portals, 'wait_reached', lambda cancelled: False)
    assert _portal_job(portal_host) == [server_playlists.PORTAL_NOT_REACHED]
    assert not FakeAdmin.servers.get(BUILTIN['url'], {}).get('muxes')


@pytest.mark.servers
def test_a_portal_cannot_go_to_another_server(portal_host):
    assert _portal_job(portal_host, OTHER) == [server_playlists.PORTAL_NEEDS_BUILTIN]
    assert portal_host.fake.asked == []


def test_the_portal_fields(portal_host):
    dialog = AddIptv(portal_host)
    assert dialog.mac_box.isHidden()
    dialog.set_kind('stalker')
    assert not dialog.mac_box.isHidden() and not dialog.login_box.isHidden() and not dialog.portal_note.isHidden()
    assert dialog.browse_btn.isHidden() and dialog.web_box.isHidden()
    assert dialog.device_box.isHidden()
    dialog.more_btn.setChecked(True)
    assert not dialog.device_box.isHidden() and dialog.web_box.isHidden()
    dialog.location_input.setText('http://tv.example/c/')
    dialog.mac_input.setText('nonsense')
    dialog.import_btn.click()
    assert 'MAC address' in dialog.status_label.text() and dialog._job is None
    dialog.window.reject()


def test_a_portal_is_only_for_the_built_in_server(portal_host):
    dialog = AddIptv(portal_host, server=BUILTIN)
    portal = dialog.kind_radios['stalker']
    assert not portal.isHidden()
    dialog.set_kind('stalker')
    # Another server cannot take one, so the choice made before does not stay.
    dialog.add_to(1)
    assert portal.isHidden() and dialog.kind() == 'm3u'
    assert dialog.form.server() == OTHER
    dialog.add_to(0)
    assert not portal.isHidden() and dialog.form.server() == BUILTIN
    dialog.window.reject()


def test_portals_are_offered_only_where_they_work(app):
    dialog = AddIptv(FakeHost([OTHER]))
    assert set(dialog.kind_radios) == {'m3u', 'xc'}
    dialog.window.reject()
    window = add_source.AddSourceDialog(FakeHost([OTHER]), server=OTHER, fixed=True)
    assert 'Stalker' not in window.source_page.iptv_radio.accessibleDescription()
    window.reject()


@pytest.mark.servers
def test_a_saved_portal_is_shown_for_editing(portal_host):
    from tests.fake_portal import MAC
    from tvhplayer.core.stalker import portal_location

    source = PlaylistSource('Box', portal_location('http://tv.example/c/', MAC, 'me', 'pw', 'S', 'D1', 'D2'), 'builtin',
                            source_type='stalker')
    dialog = edit_source(portal_host, source)
    assert [field.text() for field in (
        dialog.location_input, dialog.mac_input, dialog.username_input, dialog.password_input, dialog.serial_input,
        dialog.device_input, dialog.device2_input,
    )] == ['http://tv.example/c/', MAC, 'me', 'pw', 'S', 'D1', 'D2']
    # What is filled in is not hidden.
    assert not dialog.form.device_box.isHidden()
    dialog.close()


# The steps of Add Source

def _until(app, condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


@pytest.mark.servers
def test_channels_are_chosen_before_anything_is_added(app, tmp_path):
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    window = dialog.window
    dialog.location_input.setText(_playlist(tmp_path, GROUPS))
    dialog.import_btn.click()
    assert window.page is window.wait_page and window.wait_page.heading.text() == 'Reading the channels…'
    assert not window.back_btn.isHidden() and not window.next_btn.isEnabled()
    _until(app, lambda: window.page is window.channels_page)
    assert window.channels_page.intro.text() == 'news has 3 channels in 2 groups. You can change this later.'
    assert window.next_btn.text() == '&Add Channels'
    window.channels_page.chooser.none_btn.click()
    assert not window.next_btn.isEnabled()
    window.channels_page.chooser.model.setData(
        window.channels_page.chooser.model.index(0, 0), dialogs.Qt.CheckState.Checked.value,
        dialogs.Qt.ItemDataRole.CheckStateRole)
    assert window.next_btn.isEnabled() and host.stored == []
    window.next()
    _until(app, lambda: window._job is None)
    assert sorted(PlaylistSource.from_dict(host.stored[-1]).muxes) == ['name:A', 'name:B']
    assert window.cancel_btn.text() == 'Close' and window.next_btn.isHidden() and window.back_btn.isHidden()
    window.reject()


@pytest.mark.servers
@pytest.mark.parametrize('leave', ['back', 'close'])
def test_leaving_the_choice_of_channels_adds_nothing(app, tmp_path, leave):
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    window = dialog.window
    dialog.location_input.setText(_playlist(tmp_path, GROUPS))
    dialog.import_btn.click()
    _until(app, lambda: window.page is window.channels_page)
    if leave == 'back':
        window.back()
        assert window.page is window.iptv_page and dialog.location_input.text()
        # And it can be tried again at once.
        _run(app, dialog)
        assert len(host.stored) == 1
    else:
        window.reject()
        assert host.stored == []
    assert not host.busy


@pytest.mark.servers
@pytest.mark.parametrize('leave', ['back', 'close'])
def test_going_back_while_reading_drops_the_late_answer(app, monkeypatch, leave):
    import threading

    from tvhplayer.core.playlist import parse_playlist

    release, asked = threading.Event(), []

    def load(location, cancelled=None, headers=None):
        asked.append(location)
        if len(asked) == 1:
            release.wait(10)
        return parse_playlist(TWO)

    patch_all(monkeypatch, 'load_playlist', load)
    host = FakeHost([BUILTIN], current=BUILTIN)
    dialog = AddIptv(host)
    window = dialog.window
    dialog.location_input.setText('http://slow.example/a.m3u')
    dialog.import_btn.click()
    _until(app, lambda: asked)
    try:
        if leave == 'close':
            window.reject()
            assert window.result() == window.DialogCode.Rejected and len(host.kept) == 1
            release.set()
            _until(app, lambda: not host.kept[0].is_running())
            assert host.stored == [] and not host.busy
            return
        window.back()
        assert window.page is window.iptv_page
        # The same source waits for the first try to end.
        dialog.import_btn.click()
        assert window.page is window.wait_page and len(asked) == 1
        release.set()
        _until(app, lambda: window.page is window.channels_page)
        assert len(asked) == 2 and host.stored == []
        window.next()
        _until(app, lambda: window._job is None)
        assert len(host.stored) == 1
    finally:
        release.set()
        window.reject()


@pytest.mark.servers
def test_a_refused_portal_says_what_to_check_and_can_be_tried_again(portal_host, monkeypatch):
    from tvhplayer.core.stalker import PORTAL_REFUSED, PortalRefused

    app = QApplication.instance()
    patch_all(monkeypatch, 'load_portal', lambda *_a, **_k: (_ for _ in ()).throw(PortalRefused(PORTAL_REFUSED)))
    dialog = AddIptv(portal_host)
    window = dialog.window
    dialog.set_kind('stalker')
    dialog.location_input.setText('http://tv.example/c/')
    dialog.mac_input.setText('00:1A:79:00:00:01')
    _run(app, dialog)
    page = window.failed_page
    assert window.page is page and page.heading.text() == 'Could not sign in'
    assert page.message.text() == PORTAL_REFUSED and not page.nothing.isHidden()
    assert any('More Options' in label.text() for label in page.checks.findChildren(QLabel))
    assert window.next_btn.text() == '&Try Again'
    window.next()
    assert window.page is window.wait_page
    _until(app, lambda: window.page is page)
    window.reject()


@pytest.mark.servers
def test_the_badge_of_a_subscription_follows_the_time_on_an_open_page(app):
    host = FakeHost([BUILTIN], current=BUILTIN)
    source = PlaylistSource('TV', dialogs_url('me', 'secret'), 'builtin', source_type='xc', account_status='active')
    source.expires, source.account_checked = time.time() + 86400 * 90, time.time()
    host.stored = [source.to_dict()]
    window = open_page(panel(host))
    assert not window.playlist.badge.isHidden()
    window._opened.expires = time.time() + 86400 * 2.5
    window._follow_busy()
    assert window.playlist.badge.isHidden() and not window.notice.isHidden()
    assert 'Subscription: expires in 2 days' in window.playlist.account_row.description.text()
    window.close_down()
