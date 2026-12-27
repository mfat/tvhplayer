"""Favourites, guide and recordings of direct playlists in the real window."""

import json
import time

import pytest

from tests.test_pyqt6_ui import _make_player, _wait_until
from tvhplayer.core.library import DONE, MISSING, RECORDING, SCHEDULED
from tvhplayer import channel_view
from tvhplayer.core import tvheadend
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.saved_servers import account_key
from builds import optional, set_backend
server_sources = optional('server_sources')


class Window:
    finds = False

    def __init__(self, monkeypatch, tmp_path):
        self.monkeypatch, self.folder = monkeypatch, tmp_path
        self.server_calls = []
        self.now = int(time.time())
        self.file, self.xml = tmp_path / 'tv.m3u', tmp_path / 'guide.xml'
        self.write(*'ABCDE')
        self.xml.write_text('<tv>' + ''.join(
            f'<channel id="{name}"><display-name>Station {name}</display-name></channel>'
            + ''.join(self.programme(name, hour, f'{name}{hour}') for hour in range(-1, 6)) for name in 'abc') + '</tv>')
        self.source = PlaylistSource('Home', str(self.file), 'direct')
        self.open()

    def programme(self, name, hour, title):
        # Half an hour off, so that none begins or ends while the test runs.
        start = self.now + hour * 3600 - 1800
        def stamp(when):
            return time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(when))
        return (f'<programme channel="{name}" start="{stamp(start)}" stop="{stamp(start + 3600)}">'
                f'<title>{title}</title></programme>')

    def write(self, *names):
        self.file.write_text('#EXTM3U\n' + ''.join(
            f'#EXTINF:-1 tvg-id="{name}" group-title="{"Odd" if n % 2 else "Even"}",TV {name}\nhttps://t.invalid/{name}\n'
            for n, name in enumerate(names)))

    def open(self):
        def prepare(ui):
            set_backend(self.monkeypatch, ui, lambda *args: self.server_calls.append(args))

        self.app, self.ui, self.window, self.player = _make_player(self.monkeypatch, self.folder, prepare)
        self.features = self.window.direct
        self.window.channel_options['tag_filter'] = True
        # Never the guide sites themselves; the tests of online guides bring their own.
        self.window.config['find_guides'] = self.finds
        # Nor the guides this computer has downloaded.
        from tvhplayer.core.guide_feeds import GuideCache
        self.window.guide_cache = lambda: GuideCache(self.folder / 'cache')
        self.shown = []
        self.window.statusbar.showMessage = lambda text, *_args: self.shown.append(text)

    def close(self):
        self.window.local_jobs.clear()
        # Nobody is there to answer whether planned recordings matter.
        self.window._confirm_quit = lambda: True
        self.window.close()
        self.app.processEvents()

    def add(self, guide=True):
        if guide:
            self.window.config['direct_guides'] = {self.source.state_id: str(self.xml)}
        self.window.open_direct_playlist(self.source)
        self.settle()

    def settle(self):
        # One can begin the other: a new name opens the list again.
        self.until(lambda: self.window._channel_fetch is None and not self.features.workers.waiting
                   and not self.features._visible_timer.isActive(), 'work')

    def until(self, predicate, what):
        _wait_until(self.app, predicate, what, timeout=15)

    def names(self):
        model = self.window.channel_model
        return [model.channel_at(row).name for row in range(model.rowCount()) if model.channel_at(row)]

    def channel(self, row):
        return self.window.channel_model.channel_at(row)


@pytest.fixture
def tv(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    yield tv
    tv.close()
    assert not tv.server_calls


def test_favorites_are_kept_across_refresh_and_restart(tv):
    tv.add(guide=False)
    for row in (3, 1):
        tv.features.toggle_favorite(tv.channel(row))
    tv.settle()
    combo = tv.window.tag_combo
    assert [combo.itemText(n) for n in range(5)] == ['Favorites (2)', 'Recents', 'All channels', 'Even (3)', 'Odd (2)']
    combo.setCurrentIndex(0)
    tv.until(lambda: tv.names() == ['TV B', 'TV D'], 'favorites')
    tv.features.toggle_favorite(tv.channel(0))
    tv.until(lambda: tv.names() == ['TV D'], 'one favorite less')
    tv.write(*'XEDCBA')
    tv.window.fetch_channels(keep_place=True)
    tv.settle()
    tv.until(lambda: tv.names() == ['TV D'], 'favorites after a refresh')
    tv.close()
    tv.open()
    tv.settle()
    assert tv.window.tag_combo.currentText() == 'Favorites (1)'
    tv.until(lambda: tv.names() == ['TV D'], 'favorites after a restart')
    # Another playlist with the same channels has its own.
    tv.window.open_direct_playlist(PlaylistSource('Other', str(tv.file), 'direct'))
    tv.settle()
    assert tv.window.tag_combo.itemText(0) == 'Favorites (0)' and len(tv.names()) == 6


def test_a_channel_that_is_gone_waits_for_the_users_choice(tv):
    tv.add(guide=False)
    tv.features.toggle_favorite(tv.channel(0))
    tv.settle()
    tv.write(*'BC')
    tv.window.fetch_channels(keep_place=True)
    tv.settle()
    assert any('is gone from this playlist' in text for text in tv.shown)
    assert tv.features.favorite_keys() == ()
    tv.features.show_saved()
    dialog = tv.features._dialogs['saved']
    assert dialog.list.item(0).text() == 'TV A — no longer in the playlist'
    tv.window.channel_list.setCurrentCell(1, tv.ui.COL_NAME)
    dialog._sync()
    assert dialog.replace_btn.text() == '&Replace With TV C' and not dialog.accept_btn.isEnabled()
    dialog.replace_btn.click()
    tv.settle()
    item, = tv.features.saved.values()
    assert (item.name, item.state, item.favorite) == ('TV C', '', True)
    assert dialog.list.item(0).text() == 'TV C — favorite'
    dialog.remove_btn.click()
    tv.settle()
    assert not tv.features.saved and dialog.list.count() == 0


def test_the_playlists_guide_in_the_list_and_the_guide_window(tv):
    tv.window.channel_options['two_line'] = True
    tv.add()
    tv.until(lambda: tv.window._now_next, 'programmes')
    now = {tv.channel(row).name: tv.window._now_next.get(tv.channel(row).uuid) for row in range(5)}
    assert now['TV A'].now.title == 'a0' and now['TV A'].next.title == 'a1' and now['TV E'] is None
    tv.window.show_guide(tv.channel(1))
    tv.until(lambda: getattr(tv.window, '_guide', None) is not None and tv.window.guide_is_shown(), 'guide')
    guide = tv.window._guide
    assert [channel.name for channel in guide.grid.channels] == ['TV A', 'TV B', 'TV C']
    tv.until(lambda: guide.grid.current_event() is not None, 'programmes in the guide')
    assert guide.grid.current_event().title == 'b0' and guide.title_label.text() == 'b0'
    assert not guide.series_btn.isVisible()
    # The guide follows the group shown in the main window.
    tv.window.tag_combo.setCurrentIndex(4)
    tv.until(lambda: [channel.name for channel in guide.grid.channels] == ['TV B'], 'the group')
    guide.find_box.setText('b3')
    tv.until(lambda: len(guide.results.results) == 1, 'search')
    assert guide.results.results[0][1].title == 'b3'


def test_planning_from_the_guide(tv):
    tv.add()
    tv.window.show_guide(tv.channel(0))
    tv.until(lambda: getattr(tv.window, '_guide', None) is not None
             and tv.window._guide.grid.current_event() is not None, 'guide')
    guide = tv.window._guide
    channel = guide.grid.current_channel()
    later = next(event for event in guide.grid.data.events(channel.uuid) if event.title == 'a2')
    guide.toggle_recording(channel, later)
    tv.settle()
    item, = tv.features.recordings.items
    assert (item.title, item.channel_name, item.state, item.stop - item.start) == ('a2', 'TV A', SCHEDULED, 3600)
    assert guide._state(later) == 'scheduled'
    assert (item.early, item.late) == tuple(tv.window.recording_padding()) == (2, 5)
    assert [guide._state(event) for event in guide.grid.data.events(channel.uuid)].count('scheduled') == 1
    assert tv.window.sleep_inhibitor is not None
    guide.toggle_recording(channel, later)
    tv.settle()
    assert not tv.features.recordings.items and guide._state(later) == ''


def test_choosing_a_guide_for_a_channel(tv):
    tv.window.channel_options['two_line'] = True
    tv.add()
    tv.features.choose_guide(tv.channel(4))
    dialog = tv.features._dialogs['station']
    tv.settle()
    assert dialog.list.count() == 3 and not dialog.own_btn.isEnabled()
    dialog.search.setText('station c')
    tv.until(lambda: dialog.list.count() == 1, 'search')
    dialog.list.itemActivated.emit(dialog.list.item(0))
    tv.settle()
    uuid = tv.channel(4).uuid
    tv.until(lambda: uuid in tv.window._now_next, 'programmes')
    assert tv.window._now_next[uuid].now.title == 'c0'


class Recorder:
    is_running = True
    started_at = stall_count = 0

    def start(self, url, path, extra_options=(), headers=None):
        self.url, self.file_path = url, path
        with open(path, 'wb') as out:
            out.write(b'x')

    def stop(self):
        self.is_running = False

    def status(self):
        return type('Status', (), {'size': 1, 'running': self.is_running, 'stderr': ''})()


def test_a_playlist_offers_no_recording_on_a_server(tv, monkeypatch):
    tv.add(guide=False)
    window, bar = tv.window, tv.window.controls_bar
    window._sync_record_controls()
    window._fill_playback_menu(window.playback_menu)
    for menu in (window.playback_menu, window._video_context_menu(), bar.record_menu):
        shown = [action.text().split('\t')[0].replace('&', '') for action in menu.actions() if action.isVisible()]
        assert len([text for text in shown if text.startswith('Record')]) == 1, shown
        assert not any('erver' in text for text in shown) and 'Record' not in shown, shown
    # With one kind there is nothing to choose, so the button starts it.
    recorded = []
    monkeypatch.setattr(window, 'start_local_recording', lambda channel=None: recorded.append(channel))
    monkeypatch.setattr(window, 'start_recording', lambda *_args: recorded.append('server'))
    bar.record_btn.click()
    assert len(recorded) == 1 and recorded != ['server'] and not bar.record_menu.isVisible()
    assert 'Shift' in bar.record_btn.toolTip() or '\u21e7' in bar.record_btn.toolTip()


def test_recording_now_stops_from_tasks_and_survives_a_change_of_playlist(tv):
    recorders = []
    tv.window.new_local_recorder = lambda: recorders.append(Recorder()) or recorders[-1]
    tv.window.config['local_recording_dir'] = str(tv.folder)
    tv.add(guide=False)
    tv.features.record(tv.channel(0), 'Film', tv.now, tv.now + 3600)
    tv.until(lambda: recorders, 'the recorder')
    tv.settle()
    assert recorders[0].url == 'https://t.invalid/A'
    job, = tv.window.local_jobs
    assert tv.window.local_recording_running() and job.end == tv.now + 3600
    tv.window.open_direct_playlist(PlaylistSource('Other', str(tv.file), 'direct'))
    tv.settle()
    item, = tv.features.recordings.items
    assert item.state == RECORDING and recorders[0].is_running
    tv.window.stop_local_recording(job)
    tv.settle()
    item, = tv.features.recordings.items
    assert item.state == DONE and not recorders[0].is_running and len(recorders) == 1
    tv.window.local_jobs.clear()


def test_the_streams_a_provider_allows(tv, monkeypatch):
    recorders, asked = [], []
    tv.window.new_local_recorder = lambda: recorders.append(Recorder()) or recorders[-1]
    tv.window.config['local_recording_dir'] = str(tv.folder)
    tv.source.max_streams = 1
    tv.add(guide=False)
    tv.window.play_channel_by_data(tv.channel(1))
    tv.until(lambda: not tv.window._server_calls, 'playback')
    assert tv.features.host.direct_playback(tv.source.state_id) == 1
    tv.features.record(tv.channel(0), 'Film', tv.now, tv.now + 3600)
    tv.until(lambda: recorders, 'the recorder')
    tv.settle()
    assert tv.window._playback_channel is None
    tv.window.play_channel_by_data(tv.channel(1))
    assert tv.window._playback_channel is None and 'one stream at a time' in tv.shown[-1]
    monkeypatch.setattr('tvhplayer.direct_features.QMessageBox.question',
                        lambda *args: asked.append(args[2]) or tv.ui.QMessageBox.StandardButton.No)
    tv.features.record(tv.channel(2), 'News', tv.now + 60, tv.now + 120)
    assert 'Film is recorded at the same time' in asked[0] and len(tv.features.recordings.items) == 1


def test_settings_and_removal(tv, manager, monkeypatch):
    tv.add()
    tv.features.record(tv.channel(0), 'Film', tv.now + 3000, tv.now + 3600)
    tv.features.toggle_favorite(tv.channel(1))
    tv.settle()

    page = manager().direct_page
    page.page_title.clicked.emit()
    page.header.title_edit.setText('  My   TV ')
    page.header.title_edit.ended.emit(True)
    page.update_combo.setCurrentIndex(page.update_combo.findData('daily'))
    page.streams_input.setValue(2)
    # The guide has a window of its own, where its address is.
    tv.features.set_own_address(tv.window._direct_source(), '')
    tv.settle()
    saved = json.loads(json.dumps(tv.window.config['direct_playlists'][0]))
    assert (saved['name'], saved['update_every'], saved['max_streams']) == ('My TV', 'daily', 2)
    assert tv.window.server_combo.currentText() == 'My TV'
    assert not tv.window.config['direct_guides'] and saved['last_updated']
    dialog = manager()
    dialog.direct_page.ask_remove()
    assert 'planned recordings are cancelled' in dialog.direct_page.confirm.findChild(tv.ui.QLabel).text()
    dialog.direct_page.confirm.confirmed.emit()
    tv.settle()
    assert tv.file.exists()
    assert not tv.features.library.recordings() and not tv.features.library.channels(tv.source.state_id)
    assert tv.features.epg.source(tv.source.state_id).info() is None


def test_a_due_playlist_is_read_again_and_a_failure_keeps_it(tv):
    tv.source.update_every = '6h'
    tv.add(guide=False)
    tv.window.update_direct_when_due()
    assert tv.window._channel_fetch is None
    tv.write(*'ABCDEF')
    source = tv.window._direct_source()
    source.last_updated -= 7 * 3600
    tv.window.update_direct_when_due()
    tv.settle()
    assert tv.window.channel_model.rowCount() == 6 and source.last_updated > tv.now - 60
    tv.file.unlink()
    source.last_updated -= 7 * 3600
    tv.window._playlist_retry.clear()
    tv.window.update_direct_when_due()
    tv.settle()
    assert tv.window.channel_model.rowCount() == 6
    tv.window.update_direct_when_due()
    assert tv.window._channel_fetch is None


def test_quitting_mentions_planned_recordings(tv, monkeypatch):
    tv.add(guide=False)
    tv.features.record(tv.channel(0), 'Film', tv.now + 3000, tv.now + 3600)
    tv.settle()
    asked = []
    monkeypatch.setattr(tv.ui.QMessageBox, 'question',
                        lambda *args: asked.append(args[2]) or tv.ui.QMessageBox.StandardButton.No)
    assert not tv.window._confirm_quit()
    assert 'Film' in asked[0] and 'built-in server' not in asked[0]
    monkeypatch.setattr(tv.window, '_confirm_quit', lambda: True)


def test_renaming_and_renumbering(tv, monkeypatch):
    tv.window.channel_options['two_line'] = True
    tv.add()
    tv.features.toggle_favorite(tv.channel(1))
    tv.features.record(tv.channel(1), 'Film', tv.now + 3000, tv.now + 3600)
    tv.settle()
    tv.window.play_channel_by_data(tv.channel(1))
    tv.until(lambda: not tv.window._server_calls, 'playback')
    tv.file.unlink()  # Nothing of this reads the playlist again.
    channel = tv.channel(1)
    monkeypatch.setattr(tv.ui.QInputDialog, 'getText', lambda *args, **kwargs: (' Aardvark ', True))
    tv.window._ask_channel_name(channel)
    tv.settle()
    monkeypatch.setattr(tv.ui.QInputDialog, 'getText', lambda *args, **kwargs: ('12.1', True))
    tv.window._ask_channel_number(tv.channel(1))
    tv.settle()
    changed = tv.channel(1)
    assert (changed.name, changed.number, changed.number_minor) == ('Aardvark', 12, 1)
    assert changed.uuid == channel.uuid and tv.features.is_favorite(changed)
    assert tv.window.channel_model.is_playing(changed) and tv.window._session is not None
    assert tv.features.recordings.items[0].channel_name == 'Aardvark'
    tv.until(lambda: tv.window._now_next.get(changed.uuid), 'its guide')
    tv.window.search_box.setText('aard')
    tv.until(lambda: tv.names() == ['Aardvark'], 'search')
    tv.window.search_box.clear()
    tv.features.show_saved()
    assert 'renamed from TV B' in tv.features._dialogs['saved'].list.item(0).text()
    tv.features.use_providers(changed)
    tv.settle()
    assert tv.channel(1).name == 'TV B' and tv.channel(1).number == 0
    # A name that cannot be used changes nothing.
    warned = []
    monkeypatch.setattr(tv.ui.QMessageBox, 'warning', lambda *args: warned.append(args[2]))
    monkeypatch.setattr(tv.ui.QInputDialog, 'getText', lambda *args, **kwargs: ('twelve', True))
    tv.window._ask_channel_number(tv.channel(1))
    assert warned and not any(tv.features.own(tv.channel(1)))


def test_moving_the_guide_of_a_channel(tv):
    tv.window.channel_options['two_line'] = True
    tv.add()
    uuid = tv.channel(0).uuid
    tv.until(lambda: uuid in tv.window._now_next, 'programmes')

    def dialog():
        tv.features.choose_guide(tv.channel(0))
        opened = tv.features._dialogs['station']
        tv.settle()
        return opened

    chooser = dialog()
    assert (chooser.shift_spin.value(), chooser.status.text()) == (0, 'Now: Station a')
    assert not chooser.ok_btn.isEnabled() and not chooser.own_btn.isEnabled()
    chooser.shift_spin.setValue(120)
    assert chooser.ok_btn.isEnabled()
    chooser._save()
    tv.settle()
    # Two hours later, the first programme of the guide has yet to begin.
    tv.until(lambda: tv.window._now_next[uuid].now is None, 'the moved guide')
    assert tv.window._now_next[uuid].next.title == 'a-1'
    tv.window.show_guide(tv.channel(0))
    tv.until(lambda: getattr(tv.window, '_guide', None) is not None and tv.window.guide_is_shown(), 'guide')
    grid = tv.window._guide.grid
    tv.until(lambda: any(event.title == 'a1' for event in grid.data.events(uuid)), 'the guide window')
    moved = next(event for event in grid.data.events(uuid) if event.title == 'a1')
    assert abs(moved.start - (tv.now + 3600 - 1800 + 7200)) <= 1
    # A recording follows the times shown.
    tv.window._guide.toggle_recording(tv.channel(0), moved)
    tv.settle()
    assert tv.features.recordings.items[0].start == moved.start
    chooser = dialog()
    assert chooser.shift_spin.value() == 120 and chooser.own_btn.isEnabled()
    # Another station begins without the shift of the last one.
    chooser.list.setCurrentRow(1)
    assert chooser.shift_spin.value() == 0
    chooser._reset()
    tv.settle()
    assert not tv.features.shifts() and not tv.features.assigned()
    tv.until(lambda: tv.window._now_next[uuid].now and tv.window._now_next[uuid].now.title == 'a0', 'its own guide')


def test_playlist_settings_without_an_imported_playlist(tv):
    """Settings offers these in every build, also in one that has no servers."""
    assert tv.window.check_playlist_channels() == [] and tv.window.playlist_checks() == []
    tv.window.set_hides_dead_channels(False)
    tv.window.set_hides_dead_channels(True)
    assert tv.window._playlist_jobs == []


@pytest.fixture
def manager(tv, monkeypatch):
    """TV Sources as the main window opens it, without waiting for someone to close it."""
    from tvhplayer import sources_panel
    dialogs = []

    class Dialog(tv.ui.TvSourcesDialog):
        def exec(self):
            dialogs.append(self)
            self.show()

        def deleteLater(self):
            pass

    monkeypatch.setattr(tv.ui, 'TvSourcesDialog', Dialog)
    if tvheadend.PRESENT:
        monkeypatch.setattr(tv.ui.ConnectionTest, 'start', lambda _test: None)
        monkeypatch.setattr(server_sources.SourcesPanel, 'read_server', lambda _panel: None)

    def open_it(**options):
        tv.window.manage_sources(**options)
        tv.settle()
        return dialogs[-1]

    yield open_it
    for dialog in dialogs:
        dialog.done(0)


def lines(dialog):
    from tvhplayer.two_line_list import STATUS_ROLE
    rows = dialog.server_list
    return [(rows.item(row).text(), rows.item(row).data(STATUS_ROLE)) for row in range(rows.count())]


def second(tv, name='Other', names='XY'):
    path = tv.folder / f'{name}.m3u'
    path.write_text('#EXTM3U\n' + ''.join(f'#EXTINF:-1,{n}\nhttps://o.invalid/{n}\n' for n in names))
    source = PlaylistSource(name, str(path), 'direct')
    tv.window.open_direct_playlist(source)
    tv.settle()
    return source


def remote(tv, *names):
    shown = tv.window._direct_source()
    tv.window.servers = [{'name': name, 'url': f'http://{name.lower()}.invalid:9981', 'protocol': 'http'} for name in names]
    tv.window._fill_source_picker('direct:' + shown.state_id if shown else '')


@pytest.mark.servers
def test_the_window_lists_servers_and_direct_playlists(tv, manager):
    tv.add(guide=False)
    second(tv)
    remote(tv, 'Remote')
    dialog = manager()
    assert dialog.windowTitle() == 'TV Sources'
    # It opens at the one being watched from.
    assert dialog.server_list.currentItem().text() == 'Other' and dialog.direct_page.page_title.text() == 'Other'
    tv.until(lambda: all('channels' in words for _name, words in lines(dialog)[1:]), 'lists')
    (server, _words), (home, first), (other, last) = lines(dialog)
    assert (server, home, other) == ('Remote', 'Home', 'Other')
    # Short enough to be read whole; the page says when.
    assert (first, last) == ('5 channels', '2 channels')
    assert dialog.direct_page.state_label.text().startswith('Updated today at')
    dialog.server_list.setCurrentRow(0)
    assert dialog.pages.currentWidget() is dialog.server_page and dialog.server_title.text() == 'Remote'
    assert dialog.parts.currentWidget() is dialog.networks and dialog.networks.panel._server['name'] == 'Remote'
    assert dialog.address_row.description.text() == 'http://remote.invalid:9981'
    dialog.edit_btn.click()
    assert dialog.parts.currentWidget() is dialog.connection_page and dialog.url_input.text() == 'http://remote.invalid:9981'
    dialog.server_list.setCurrentRow(1)
    page = dialog.direct_page
    assert page.isVisible() and page.page_title.text() == 'Home' and page.type_label.text() == 'Playlist'
    assert page.refresh_btn.isVisible() and not page.stop_btn.isVisible()
    # Those of another playlist are matched with the channels in the main window.
    assert not page.saved_btn.isEnabled()
    # Kept, but not offered.
    assert page.saved_row.isHidden()


@pytest.mark.servers
def test_the_list_says_what_type_each_source_is(tv, manager):
    from PyQt6.QtCore import Qt
    from tvhplayer.sources_panel import KIND_ROLE, TYPE_ROLE
    remote(tv, 'Remote')
    tv.window._direct_sources = [PlaylistSource(name, f'http://x.invalid/{name}', 'direct', source_type=kind)
                                 for name, kind in (('Home', 'm3u'), ('Account', 'xc'), ('Portal', 'stalker'))]
    dialog = manager()
    rows = [dialog.server_list.item(row) for row in range(4)]
    assert [(row.text(), row.data(TYPE_ROLE), row.data(KIND_ROLE)) for row in rows] == [
        ('Remote', 'TVHeadend', 'server'), ('Home', 'Playlist', 'playlist'),
        ('Account', 'Xtream Codes', 'playlist'), ('Portal', 'Stalker portal', 'playlist')]
    # It is written in the row, not only there for who points at it.
    line, _end = dialog.server_list.itemDelegate()._parts(dialog.server_list.model().index(2, 0))
    assert line.startswith('Xtream Codes · ')
    assert all(row.data(TYPE_ROLE) in row.data(Qt.ItemDataRole.AccessibleTextRole) for row in rows)
    tv.server_calls.clear()


@pytest.mark.servers
def test_the_source_menu_says_what_type_each_source_is(tv):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QPalette
    remote(tv, 'Remote')
    tv.window._direct_sources = [PlaylistSource(name, f'http://x.invalid/{name}', 'direct', source_type=kind)
                                 for name, kind in (('Home', 'm3u'), ('Account', 'xc'), ('Portal', 'stalker'))]
    tv.window._fill_source_picker(account_key(tv.window.servers[0]))
    combo = tv.window.server_combo
    assert [combo.itemText(row) for row in range(4)] == ['Remote', 'Home', 'Account', 'Portal']
    said = [combo.itemData(row, Qt.ItemDataRole.AccessibleTextRole) for row in range(4)]
    assert said == ['Remote, TVHeadend', 'Home, Playlist', 'Account, Xtream Codes', 'Portal, Stalker portal']
    assert not any(combo.itemIcon(row).isNull() for row in range(4))
    assert [combo.itemData(row, combo.ICON_NAME) for row in range(4)] == ['server'] + ['playlist'] * 3
    # The icons follow the colors of the window.
    before = combo.itemIcon(1).pixmap(16, 16).toImage()
    palette = combo.palette()
    palette.setColor(QPalette.ColorRole.Text, QColor('#ff0000'))
    combo.setPalette(palette)
    assert combo.itemIcon(1).pixmap(16, 16).toImage() != before
    combo.showPopup()
    combo.hidePopup()
    tv.window.direct_source_edited(tv.window._direct_sources[0])
    assert combo.itemText(1) == 'Home' and combo.count() == 4


@pytest.mark.servers
def test_a_playlist_cannot_be_reached_past_unsaved_changes(tv, manager, monkeypatch):
    tv.add(guide=False)
    remote(tv, 'Remote')
    dialog = manager(server=tv.window.servers[0])
    dialog.edit_btn.click()
    dialog.name_input.setText('Changed')
    answers = [tv.ui.QMessageBox.StandardButton.Cancel, tv.ui.QMessageBox.StandardButton.Save]
    monkeypatch.setattr(tv.ui.QMessageBox, 'exec', lambda _box: answers.pop(0))
    dialog.server_list.setCurrentRow(1)
    assert dialog.server_list.currentRow() == 0 and dialog.name_input.text() == 'Changed'
    dialog.server_list.setCurrentRow(1)
    assert dialog.direct_page.isVisible() and tv.window.servers[0]['name'] == 'Changed'
    # What is watched did not change with the servers.
    assert tv.window._direct_source() is tv.source


@pytest.mark.servers
def test_a_new_server_has_no_networks_until_it_is_saved(tv, manager):
    tv.add(guide=False)
    remote(tv, 'Remote')
    dialog = manager()
    dialog.add_server()
    # Before the playlists, as in the picker.
    assert [name for name, _words in lines(dialog)] == ['Remote', 'New server', 'Home']
    assert dialog.parts.currentWidget() is dialog.connection_page
    dialog.cancel_edit()
    assert [name for name, _words in lines(dialog)] == ['Remote', 'Home'] and dialog.direct_page.isVisible()
    dialog.add_server()
    dialog.url_input.setText('http://new.invalid:9981')
    dialog.save_btn.click()
    assert dialog.parts.currentWidget() is dialog.networks
    assert dialog.networks.panel._server['url'] == 'http://new.invalid:9981'
    assert [server['name'] for server in tv.window.servers] == ['Remote', 'New server']
    assert tv.window._direct_source() is tv.source


@pytest.mark.servers
def test_what_is_added_from_the_window_is_shown_in_it(tv, manager, monkeypatch):
    tv.add(guide=False)
    remote(tv, 'Remote')
    dialog = manager()
    path = tv.folder / 'New.m3u'
    path.write_text('#EXTM3U\n#EXTINF:-1,N\nhttps://o.invalid/N\n')

    def playlist(window):
        window.next()
        window.form.location_input.setText(str(path))
        window.next()
        tv.until(lambda: window.page is window.channels_page, 'the channels')
        window.next()

    monkeypatch.setattr(tv.ui.AddSourceDialog, 'exec', playlist)
    dialog.add_btn.click()
    tv.settle()
    assert [name for name, _words in lines(dialog)] == ['Remote', 'Home', 'New']
    assert dialog.direct_page.page_title.text() == 'New' and tv.names() == ['N']

    def server(window):
        window.source_page.server_radio.click()
        window.next()

    monkeypatch.setattr(tv.ui.AddSourceDialog, 'exec', server)
    dialog.add_btn.click()
    assert dialog.server_list.currentItem().text() == 'New server' and dialog.parts.currentWidget() is dialog.connection_page
    dialog.cancel_edit()


def test_a_server_is_added_from_the_file_menu(tv, manager):
    tv.add(guide=False)
    tv.window.show_add_source()
    wizard = tv.window._add_source
    wizard.source_page.server_radio.click()
    opened = []
    real = tv.window.manage_sources
    tv.window.manage_sources = lambda **options: opened.append(options) or real(**options)
    wizard.next()
    tv.until(lambda: opened, 'TV Sources')
    assert opened == [{'add_server': True}] and tv.window._add_source is None


@pytest.mark.servers
def test_the_status_of_a_server_that_is_not_watched(tv, manager, monkeypatch):
    import threading
    tv.add(guide=False)
    remote(tv, 'Remote', 'Second')
    release, asked, closed = threading.Event(), [], threading.Event()

    class Backend:
        def __init__(self, server):
            self.server = tv.ui.ServerConfig.from_dict(server) if hasattr(tv.ui, 'ServerConfig') else Config(server)

        def ask(self):
            asked.append(self.server.to_dict()['name'])
            release.wait(10)
            raise OSError('gone')

        get_server_info = get_inputs = get_connections = get_subscriptions = ask

        def close(self):
            closed.set()

    class Config:
        def __init__(self, server):
            self.to_dict = lambda: dict(server)

    set_backend(monkeypatch, tv.ui, Backend)
    windows = []

    def use(status):
        windows.append(status)
        tv.until(lambda: asked, 'the question')
        # The Close button, while the server has not answered.
        status.accept()

    monkeypatch.setattr(tv.ui.ServerStatusDialog, 'exec', use)
    dialog = manager()
    dialog.server_list.setCurrentRow(1)
    assert dialog.status_action.isEnabled()
    dialog.status_action.trigger()
    assert asked == ['Second'] and not windows[0].update_timer.isActive()
    assert not closed.wait(0.05)
    release.set()
    tv.until(closed.is_set, 'the end of its connection')
    dialog.add_server()
    assert not dialog.status_action.isEnabled()
    dialog.cancel_edit()


def test_the_logo_is_seen_on_a_selected_row(tv):
    from tvhplayer.source_widgets import LOGO_BLUE, SOURCE_ICONS
    assert LOGO_BLUE in (tv.window.icons_dir / SOURCE_ICONS['server']).read_text()


@pytest.mark.servers
def test_a_server_and_a_playlist_have_the_same_kind_of_page(tv, manager):
    tv.add(guide=False)
    remote(tv, 'Remote', 'Second')
    dialog = manager(server=tv.window.servers[1])
    # Tall enough for all rows of either page: one that scrolls gives its width to the scroll bar.
    dialog.resize(dialog.width(), 1400)
    tv.app.processEvents()
    page = dialog.direct_page
    assert type(dialog.header) is type(page.header) and dialog.header.isVisible()
    assert (dialog.header.title.text(), dialog.header.type_label.text(), dialog.header.state_label.text()) == (
        'Second', 'TVHeadend', 'Connecting…')
    assert dialog.header.mapTo(dialog, dialog.header.rect().topLeft()).x() == dialog.remove_btn.mapTo(
        dialog, dialog.remove_btn.rect().topLeft()).x()
    place = dialog.header.geometry().size(), dialog.header.mapTo(dialog, dialog.header.rect().topLeft())
    dialog.server_list.setCurrentRow(2)
    tv.app.processEvents()
    assert (page.header.geometry().size(), page.header.mapTo(dialog, page.header.rect().topLeft())) == place


@pytest.mark.servers
def test_the_built_in_server_has_one_button_to_start_it(tv, manager, monkeypatch):
    from PyQt6.QtCore import QObject, pyqtSignal

    class Supervisor(QObject):
        status_changed = pyqtSignal(str)
        status, http_port, available, startup_warnings = 'stopped', 1, True, []

        def is_running(self):
            return False

    monkeypatch.setattr(tv.window, 'builtin', Supervisor())
    tv.window.servers = [{'name': 'Built-in Server', 'url': '', 'builtin': True, 'protocol': 'htsp'}]
    tv.window._fill_source_picker(account_key(tv.window.servers[0]))
    dialog = manager()
    panel = dialog.networks.panel
    assert panel.note_btn.isVisible() and dialog.run_btn.isHidden() and dialog.remove_btn.isHidden()
    # One that failed can be started from the top, also when the app itself had started it.
    for status in ('starting', 'failed'):
        tv.window.builtin.status = status
        tv.window.builtin.status_changed.emit(status)
        tv.app.processEvents()
    assert dialog.run_btn.isVisible() and dialog.run_btn.text() == 'S&tart Server'
    dialog.done(0)
    monkeypatch.undo()
    tv.server_calls.clear()


@pytest.mark.servers
def test_servers_say_how_many_channels_they_have(tv, manager, monkeypatch):
    import threading
    remote(tv, 'Remote', 'Second')
    tests, asked, closed = [], [], []
    counts = {'Remote': [42, 43], 'Second': [OSError('gone')]}
    hold = threading.Event()
    hold.set()

    class Backend:
        def __init__(self, server):
            self.server = server

        def channel_count(self):
            assert threading.current_thread() is not threading.main_thread()
            asked.append((self.server['name'], self.server['protocol']))
            answer = counts[self.server['name']].pop(0)
            hold.wait(10)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def channels_on_now(self):
            return 30

        def close(self):
            closed.append(self.server['name'])

    set_backend(monkeypatch, tv.ui, Backend)
    monkeypatch.setattr(tv.ui.ConnectionTest, 'start', lambda test: tests.append(test))
    dialog = manager()
    assert not asked and lines(dialog)[0] == ('Remote', 'Connecting…')
    for test in list(tests):
        test.done.emit(test._token, True, 5, '')
    tv.until(lambda: len(closed) == 2, 'the answers')
    tv.until(lambda: lines(dialog)[0][1] == '42 channels', 'the count')
    assert dialog.header.state_label.text() == '42 channels, connected'
    assert dialog.guide_row.isVisible() and dialog.networks.panel.fill_check.isVisible()
    assert dialog.guide_row.description.text() == '12 of 42 channels have no programs on the server'
    # One that does not say is connected all the same.
    assert lines(dialog)[1][1] == 'Connected' and ('Remote', 'http') in asked
    # A scan or an import changed them. Of two answers the last one counts.
    hold.clear()
    counts['Remote'].append(44)
    dialog.networks.panel.networks_read.emit()
    tv.until(lambda: len(asked) == 3, 'the second question')
    dialog.networks.panel.networks_read.emit()
    tv.until(lambda: len(asked) == 4, 'the third question')
    hold.set()
    tv.until(lambda: lines(dialog)[0][1] == '44 channels', 'the new count')
    tv.until(lambda: len(closed) == 4, 'the connections')
    # An answer that comes after the window is closed changes nothing.
    hold.clear()
    counts['Remote'].append(50)
    dialog.networks.panel.networks_read.emit()
    tv.until(lambda: len(asked) == 5, 'the last question')
    dialog.done(0)
    hold.set()
    tv.until(lambda: len(closed) == 5, 'its end')
    tv.app.processEvents()
    assert lines(dialog)[0][1] == '44 channels'


@pytest.mark.servers
def test_leaving_the_connection_of_a_server(tv, manager, monkeypatch):
    remote(tv, 'Remote')
    dialog = manager()
    dialog.edit_btn.click()
    dialog.back_btn.click()
    assert dialog.parts.currentWidget() is dialog.networks
    dialog.edit_btn.click()
    dialog.name_input.setText('Changed')
    dialog.cancel_btn.click()
    assert dialog.parts.currentWidget() is dialog.networks and dialog.server_title.text() == 'Remote'
    dialog.edit_btn.click()
    dialog.name_input.setText('Changed')
    answers = [tv.ui.QMessageBox.StandardButton.Cancel, tv.ui.QMessageBox.StandardButton.Save]
    monkeypatch.setattr(tv.ui.QMessageBox, 'exec', lambda _box: answers.pop(0))
    dialog.back_btn.click()
    assert dialog.parts.currentWidget() is dialog.connection_page and dialog.name_input.text() == 'Changed'
    dialog.back_btn.click()
    assert dialog.parts.currentWidget() is dialog.networks and dialog.server_title.text() == 'Changed'
    # Back from one that was never saved leaves nothing behind.
    answers.append(tv.ui.QMessageBox.StandardButton.Discard)
    dialog.add_server()
    dialog.back_btn.click()
    assert [name for name, _words in lines(dialog)] == ['Changed'] and dialog.parts.currentWidget() is dialog.networks
    tv.settle()
    tv.server_calls.clear()


@pytest.mark.servers
def test_languages_set_at_the_networks_are_not_undone_by_save(tv, manager):
    remote(tv, 'Remote')
    dialog = manager()
    tv.window.set_server_language(tv.window.servers[0], 'audio_language', 'fr')
    dialog.networks.languages_changed.emit()
    assert not dialog._is_dirty()
    dialog.name_input.setText('Changed')
    dialog.save_edit()
    assert (tv.window.servers[0]['name'], tv.window.servers[0]['audio_language']) == ('Changed', 'fr')
    # With nothing else to watch, the server was opened.
    tv.settle()
    tv.server_calls.clear()


@pytest.mark.servers
def test_the_window_waits_for_a_job_on_a_server(tv, manager, monkeypatch):
    remote(tv, 'Remote', 'Second')
    dialog = manager()
    busy = [True]
    monkeypatch.setattr(dialog.networks.panel, 'is_running', lambda: busy[0])
    dialog.networks.busy_changed.emit()
    assert not dialog.server_list.isEnabled() and not dialog.add_btn.isEnabled() and not dialog.edit_btn.isEnabled()
    busy[0] = False
    dialog.networks.busy_changed.emit()
    assert dialog.server_list.isEnabled() and dialog.add_btn.isEnabled() and dialog.edit_btn.isEnabled()


@pytest.mark.servers
def test_networks_of_a_removed_server_stay_listed_until_they_are_gone(tv, manager, monkeypatch):
    from tvhplayer.core.saved_servers import server_key
    tv.add(guide=False)
    remote(tv, 'Remote', 'Gone')
    left = PlaylistSource('Old', 'http://x.invalid/old.m3u', server_key(tv.window.servers[1]))
    tv.window.store_playlist_source(left.to_dict())
    dialog = manager()
    assert [name for name, _words in lines(dialog)] == ['Remote', 'Gone', 'Home']
    dialog.server_list.setCurrentRow(1)
    dialog.remove_btn.click()
    assert dialog.confirm.isVisible() and len(lines(dialog)) == 3
    dialog.confirm.remove_btn.click()
    assert [name for name, _words in lines(dialog)] == ['Remote', 'Home', 'Removed servers']
    dialog.done(0)
    dialog = manager(source=left)
    assert dialog.server_list.currentItem().text() == 'Removed servers' and dialog.server_title.text() == 'Removed servers'
    assert dialog.networks.panel.page_title.text() == 'Old'
    assert dialog.connection_group.isHidden() and dialog.remove_btn.isHidden()
    dialog.networks.panel.remove_btn.click()
    assert [name for name, _words in lines(dialog)] == ['Remote', 'Home'] and dialog.direct_page.isVisible()


def test_a_playlist_that_is_not_shown_is_updated_and_removed(tv, manager, monkeypatch):
    tv.add(guide=False)
    source = second(tv)
    tv.window.server_combo.setCurrentIndex(len(tv.window.servers))
    tv.settle()
    dialog = manager()
    page = dialog.direct_page
    (tv.folder / 'Other.m3u').write_text('#EXTM3U\n#EXTINF:-1,Z\nhttps://o.invalid/Z\n')
    dialog.server_list.setCurrentRow(1)
    page.refresh_btn.click()
    assert tv.features.updating(source) and page.stop_btn.isVisible()
    tv.settle()
    tv.until(lambda: lines(dialog)[1][1] == '1 channel', 'the update')
    assert page.state_label.text().startswith('Updated today at') and page.channels_row.description.text() == '1 channel'
    assert tv.window._direct_source().name == 'Home' and len(tv.names()) == 5
    # One that fails says why and keeps the list.
    (tv.folder / 'Other.m3u').unlink()
    page.refresh_btn.click()
    tv.until(lambda: page.page_status.text(), 'the reason')
    assert 'playlist file' in page.page_status.text()
    tv.until(lambda: lines(dialog)[1][1] == '1 channel', 'its list')
    dialog.remove_server()
    page.confirm.confirmed.emit()
    tv.settle()
    assert [name for name, _words in lines(dialog)] == ['Home'] and len(tv.names()) == 5
    assert page.page_title.text() == 'Home'
    assert [item['name'] for item in tv.window.config['direct_playlists']] == ['Home']
    assert tv.window.server_combo.currentText() == 'Home'
    # The one shown.
    page.ask_remove()
    page.confirm.confirmed.emit()
    tv.settle()
    assert not tv.window.direct_sources() and dialog.empty_page.isVisible()
    assert tv.window.channel_model.rowCount() == 0


def choose(tv, page, *unticked):
    """Open Select Channels, leave out those named and save."""
    tv.until(lambda: page.choose_btn.isEnabled(), 'the summary')
    page.choose_btn.click()
    tv.until(lambda: page.step is not None, 'the channels')
    chooser = page.step.chooser
    keys = {channel.name: channel.key for channel in chooser.plans}
    left = {keys[name] for name in unticked}
    model = chooser.model
    for group, rows in enumerate(model._members):
        for value in (0, 1):
            model._set_rows(group, [row for row in rows if (model._plans[row].key not in left) == bool(value)], value)
    page.step.save_btn.click()
    tv.settle()
    tv.until(lambda: page._choosing is None, 'the choice')
    tv.settle()


def test_channels_of_a_playlist_are_selected(tv, manager):
    tv.add(guide=False)
    tv.features.toggle_favorite(tv.channel(0))
    tv.settle()
    dialog = manager()
    page = dialog.direct_page
    tv.until(lambda: page.channels_row.description.text() == '5 channels', 'the count')
    # A, C and E are Even; B and D are Odd.
    choose(tv, page, 'TV A', 'TV B', 'TV D')
    assert tv.names() == ['TV C', 'TV E'] and page.step is None and page.stack.currentWidget() is page._page
    tv.until(lambda: page.channels_row.description.text() == '2 of 5 channels selected', 'the new count')
    tv.until(lambda: lines(dialog)[0][1].startswith('2 channels'), 'the line in the list')
    combo = tv.window.tag_combo
    # A group without any is not offered. A favorite is one the user chose by itself, so it stays there.
    assert [combo.itemText(n) for n in range(combo.count())] == ['Favorites (1)', 'Recents', 'All channels', 'Even (2)']
    combo.setCurrentIndex(3)
    tv.until(lambda: tv.names() == ['TV C', 'TV E'], 'the group')
    combo.setCurrentIndex(0)
    tv.until(lambda: tv.names() == ['TV A'], 'the favorite')
    combo.setCurrentIndex(2)
    tv.until(lambda: len(tv.names()) == 2, 'all')
    # A new channel of a kept group and a new group appear; one of a group left out does not.
    tv.file.write_text(tv.file.read_text() + ''.join(
        f'#EXTINF:-1 tvg-id="{name}" group-title="{group}",TV {name}\nhttps://t.invalid/{name}\n'
        for name, group in (('F', 'Even'), ('G', 'Odd'), ('H', 'New'))))
    page.refresh_btn.click()
    tv.settle()
    tv.until(lambda: tv.names() == ['TV C', 'TV E', 'TV F', 'TV H'], 'the refresh')
    dialog.done(0)
    tv.close()
    tv.open()
    tv.settle()
    tv.until(lambda: tv.names() == ['TV C', 'TV E', 'TV F', 'TV H'], 'the choice after a restart')


def test_all_channels_can_be_selected_again(tv, manager):
    tv.add(guide=False)
    page = manager().direct_page
    choose(tv, page, 'TV A', 'TV B', 'TV D')
    assert len(tv.names()) == 2
    choose(tv, page)
    tv.until(lambda: page.channels_row.description.text() == '5 channels', 'the count')
    assert tv.names() == ['TV A', 'TV B', 'TV C', 'TV D', 'TV E']


def test_leaving_the_choice_of_channels_changes_nothing(tv, manager):
    tv.add(guide=False)
    second(tv)
    dialog = manager()
    page = dialog.direct_page
    for leave in ('back', 'cancel', 'another', 'late', 'close'):
        dialog.server_list.setCurrentRow(1)
        tv.until(lambda: page.choose_btn.isEnabled(), 'the summary')
        page.choose_btn.click()
        assert not page.choose_btn.isEnabled()
        if leave == 'late':
            # The list comes when another source is shown.
            dialog.server_list.setCurrentRow(0)
            tv.settle()
            assert page.step is None and page.page_title.text() == 'Home'
            continue
        if leave == 'close':
            dialog.done(0)
            tv.settle()
            assert page.step is None
            break
        tv.until(lambda: page.step is not None, 'the channels')
        page.step.chooser.none_btn.click()
        assert not page.step.save_btn.isEnabled()
        page.step.chooser.model.set_all(tv.ui.Qt.CheckState.Checked)
        {'back': page.back_btn.click, 'cancel': page.step.cancel_btn.click,
         'another': lambda: dialog.server_list.setCurrentRow(0)}[leave]()
        tv.settle()
        assert page.step is None and page.stack.currentWidget() is page._page
    assert tv.names() == ['X', 'Y'] and not tv.features.library.choice(tv.window.direct_sources()[1].state_id).channels


def test_channels_are_selected_for_a_playlist_that_is_not_watched(tv, manager):
    tv.add(guide=False)
    source = second(tv)
    tv.window.server_combo.setCurrentIndex(0)
    tv.settle()
    dialog = manager()
    dialog.server_list.setCurrentRow(1)
    choose(tv, dialog.direct_page, 'X')
    tv.until(lambda: lines(dialog)[1][1] == '1 channel', 'the count')
    assert len(tv.names()) == 5
    dialog.done(0)
    tv.window.server_combo.setCurrentIndex(1)
    tv.settle()
    assert tv.names() == ['Y']
    # What was chosen goes with the playlist.
    tv.window.remove_direct_source(source)
    tv.settle()
    choice = tv.features.library.choice(source.state_id)
    assert not choice.groups and not choice.channels


def test_stopping_an_update(tv, manager, monkeypatch):
    import threading
    tv.add(guide=False)
    panel = manager().direct_page
    waiting = threading.Event()

    def slow(_source, _part, cancelled, _portals=None):
        while not cancelled():
            waiting.wait(0.01)
        from tvhplayer.core.errors import PlaylistError
        raise PlaylistError('Stopped.')

    monkeypatch.setattr('tvhplayer.core.direct_playlist.fetch_source', slow)
    panel.refresh_btn.click()
    panel.stop_btn.click()
    tv.settle()
    tv.until(lambda: panel.refresh_btn.isVisible(), 'the end')
    assert not panel.page_status.text() and len(tv.names()) == 5


def test_editing_where_a_playlist_is_read_from(tv, manager, monkeypatch):
    tv.add(guide=False)
    tv.features.toggle_favorite(tv.channel(0))
    tv.settle()
    panel = manager().direct_page
    moved = tv.folder / 'moved.m3u'
    moved.write_text(tv.file.read_text() + '#EXTINF:-1 tvg-id="F",TV F\nhttps://t.invalid/F\n')

    state_id = tv.source.state_id
    panel.edit_btn.click()
    form = panel.editor.form
    assert panel.address_row.isHidden() and not form.kinds_row.isVisible() and form.location_input.text() == str(tv.file)
    form.location_input.setText('')
    panel.editor.save_btn.click()
    assert panel.editor is not None and 'address' in form.status_label.text()
    form.location_input.setText(str(moved))
    assert not form.name_input.isVisible()
    panel.editor.save_btn.click()
    assert panel.editor is None and not panel.address_row.isHidden()
    tv.settle()
    assert len(tv.names()) == 6 and panel.page_title.text() == 'Home'
    source, = tv.window.direct_sources()
    # The same playlist to the user: its favorites stay.
    assert source.state_id == state_id and tv.features.is_favorite(tv.channel(0))
    assert tv.window.config['direct_playlists'][0]['location'] == str(moved)


def test_an_account_that_ended_is_named(tv, manager):
    tv.add(guide=False)
    panel = manager().direct_page
    panel._found[tv.source.state_id] = {'channels': 5, 'expires': time.time() - 90000}
    assert 'xpired' in panel.state(tv.window.direct_sources()[0])[1]


DEEP = 315


@pytest.fixture
def long_list(tv):
    """More channels than the list loads at once, with one far down playing from the guide."""
    names = [f'Chan{n}' for n in range(1, 401)]
    tv.write_long = lambda names: tv.file.write_text('#EXTM3U\n' + ''.join(
        f'#EXTINF:-1 tvg-id="{name}" group-title="{"Odd" if int(name[4:]) % 2 else "Even"}",{name}\nhttps://t.invalid/{name}\n'
        for name in names))
    tv.write_long(names)
    tv.xml.write_text('<tv>' + ''.join(
        f'<channel id="{name}"><display-name>{name}</display-name></channel>' + ''.join(
            tv.programme(name, hour, 'Hot Bench' if (name, hour) == (f'Chan{DEEP}', 0) else f'{name} {hour}')
            for hour in range(-1, 6)) for name in ('Chan1', f'Chan{DEEP}')) + '</tv>')
    played = []
    tv.player.play = lambda url, headers=None: played.append(url)
    tv.add()
    window = tv.window
    window.show_guide(tv.channel(0))
    tv.until(lambda: getattr(window, '_guide', None) is not None
             and window._guide.grid.current_event() is not None, 'guide')
    guide = window._guide
    guide.find_box.setText('Hot Bench')
    tv.until(lambda: len(guide.results.results) == 1, 'search')
    guide.grid.activated.emit(*guide.results.results[0][:2])
    tv.until(lambda: bool(played), 'playback')
    assert window._playing_channel().name == f'Chan{DEEP}'
    assert window.channel_model.find_row(lambda channel: channel.name == f'Chan{DEEP}') < 0
    return tv


def jumped(tv):
    channel = tv.window.channel_from_row(tv.window.channel_list.currentRow())
    return tv.window._jump is None and channel is not None and channel.name == f'Chan{DEEP}'


def test_jump_to_a_channel_played_from_the_guide(long_list):
    tv = long_list
    for _ in range(3):
        tv.window.go_to_playing_action.trigger()
    tv.until(lambda: jumped(tv), 'jump')
    assert tv.window.channel_list.currentRow() == DEEP - 1
    assert tv.shown[-1] == f'Showing Chan{DEEP} in the channel list'
    assert not any('is not in the channel list' in text for text in tv.shown)


@pytest.mark.parametrize('column, descending', [('COL_NAME', False), ('COL_NAME', True), ('COL_NUMBER', True)])
def test_jump_in_a_sorted_list(long_list, column, descending):
    from PyQt6.QtCore import Qt
    order = Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder
    long_list.window.channel_model.sort(getattr(channel_view, column), order)
    long_list.window.go_to_playing_action.trigger()
    long_list.until(lambda: jumped(long_list), 'jump')


def test_jump_clears_only_what_hides_the_channel(long_list):
    tv, window = long_list, long_list.window
    odd, even = (next(row for row in range(window.tag_combo.count()) if window.tag_combo.itemText(row).startswith(name))
                 for name in ('Odd', 'Even'))
    # It is in this group and answers this search.
    window.tag_combo.setCurrentIndex(odd)
    window.search_box.setText('chan3')
    window.go_to_playing_action.trigger()
    tv.until(lambda: jumped(tv), 'jump with both')
    assert (window.search_box.text(), window.tag_combo.currentIndex()) == ('chan3', odd)
    window.search_box.setText('chan1')
    window.go_to_playing_action.trigger()
    tv.until(lambda: jumped(tv), 'jump without the search')
    assert (window.search_box.text(), window.tag_combo.currentIndex()) == ('', odd)
    window.search_box.setText('chan1')
    window.tag_combo.setCurrentIndex(even)
    window.go_to_playing_action.trigger()
    tv.until(lambda: jumped(tv), 'jump without both')
    assert (window.search_box.text(), window.tag_combo.currentIndex()) == ('', window.tag_combo.findData(''))


def test_jump_to_a_channel_the_playlist_lost(long_list):
    tv = long_list
    tv.write_long([f'Chan{n}' for n in range(1, 401) if n != DEEP])
    tv.window.fetch_channels(keep_place=True)
    tv.settle()
    assert tv.window.channel_model.rowCount() == 399
    tv.window.go_to_playing_action.trigger()
    tv.until(lambda: tv.shown[-1] == f'Chan{DEEP} is not in the channel list', 'answer')
    assert tv.window._jump is None


def step_to(tv, step, name):
    before = tv.window._playback_channel
    tv.window.play_adjacent_channel(step)
    tv.until(lambda: tv.window._playback_channel is not before, 'switch')
    assert tv.window._playback_channel.name == name


@pytest.mark.parametrize('selected', [-1, 9])
def test_next_and_previous_of_a_channel_played_from_the_guide(long_list, selected):
    table, model = long_list.window.channel_list, long_list.window.channel_model
    table.setCurrentIndex(model.index(selected, 1))
    playing = long_list.window._playback_channel
    step_to(long_list, 1, f'Chan{DEEP + 1}')
    long_list.window.play_channel_by_data(playing)
    # As at first: only the start of the list is loaded.
    long_list.window._fill_channel_rows()
    table.setCurrentIndex(model.index(selected, 1))
    step_to(long_list, -1, f'Chan{DEEP - 1}')


def test_next_follows_the_order_and_the_group_shown(long_list):
    from PyQt6.QtCore import Qt
    window = long_list.window
    playing = window._playback_channel
    window.channel_model.sort(long_list.ui.COL_NAME, Qt.SortOrder.DescendingOrder)
    long_list.until(lambda: window.channel_model.rowCount() == 400, 'order')
    step_to(long_list, 1, f'Chan{DEEP - 1}')
    window.channel_model.sort(-1)
    window.play_channel_by_data(playing)
    window.tag_combo.setCurrentIndex(next(
        row for row in range(window.tag_combo.count()) if window.tag_combo.itemText(row).startswith('Odd')))
    long_list.until(lambda: window.channel_model.rowCount() == 200, 'group')
    step_to(long_list, 1, f'Chan{DEEP + 2}')


def test_next_counts_from_the_selection_when_a_search_hides_the_channel(long_list):
    window = long_list.window
    window.search_box.setText('chan1')
    long_list.until(lambda: window.channel_model.rowCount() == 111, 'search')
    window.channel_list.setCurrentIndex(window.channel_model.index(1, 1))
    step_to(long_list, 1, 'Chan11')
    assert window.search_box.text() == 'chan1'


@pytest.mark.servers
def test_the_status_bar_warns_of_a_subscription_that_ends(tv, manager, monkeypatch):
    from tvhplayer.core.playlist import AccountInfo
    tv.add(guide=False)
    source = second(tv, 'Account')
    remote(tv, 'Remote')
    assert tv.window.playlist_warning.isHidden()
    # The provider says it with the channel list, also of a playlist that is not watched.
    tv.features._take_account(source, {'expires': str(time.time() + 86400 * 2.5)})
    assert tv.window.playlist_warning.text() == 'Account expires in 2 days' and not tv.window.playlist_warning.isHidden()
    dialog = manager()
    dialog.done(0)
    tv.window.server_combo.setCurrentIndex(1)
    tv.settle()
    tv.window.playlist_warning.click()
    from PyQt6.QtWidgets import QApplication
    dialog = next(item for item in QApplication.topLevelWidgets()
                  if isinstance(item, tv.ui.TvSourcesDialog) and item.isVisible())
    assert dialog.server_list.currentItem().text() == 'Account'
    tv.until(lambda: 'xpires in 2 days' in dialog.direct_page.state_label.text(), 'its page')
    dialog.done(0)
    # It was renewed: a later answer of the provider counts, and an older list does not undo it.
    key = tv.ui.saved_source_key(source.to_dict())
    tv.window._account_answered(key, source.location, AccountInfo(expires=time.time() + 86400 * 300, status='active'))
    assert tv.window.playlist_warning.isHidden()
    tv.features._take_account(source, {'expires': str(time.time() - 5)})
    assert tv.window.playlist_warning.isHidden()
    saved = next(item for item in tv.window.config['direct_playlists'] if item['name'] == 'Account')
    assert saved['expires'] > time.time() + 86400 * 200 and saved['account_status'] == 'active'
    source.take_account(AccountInfo(expires=time.time() - 5, status='expired'), time.time())
    tv.window.direct_account_changed()
    assert not tv.window.playlist_warning.isHidden()
    tv.window.remove_direct_source(source)
    assert tv.window.playlist_warning.isHidden()
    tv.settle()


def test_a_playlist_has_languages_of_its_own(tv, manager, monkeypatch):
    tv.add(guide=False)
    source = second(tv)
    window = tv.window
    window.config.update(audio_language='de', subtitle_language='off')
    chosen = []
    monkeypatch.setattr(tv.player, 'set_languages', lambda *codes: chosen.append(codes), raising=False)

    page = manager().direct_page
    assert [combo.currentText() for combo in (page.languages.audio_combo, page.languages.subtitles_combo)] == ['Default'] * 2
    page.languages.audio_combo.setCurrentText('French')
    assert window.config['playlist_languages'] == {source.state_id: {'audio_language': 'fr'}}
    # Settings changes the other playlist only.
    window.config['audio_language'] = 'it'
    window.play_channel_by_data(tv.channel(0))
    tv.until(lambda: chosen, 'playback')
    assert chosen[-1] == ('fr', 'off')
    menu = tv.ui.QMenu()
    window._fill_playback_menu(menu)
    assert any(action.text() == 'Lan&guages for Other…' for action in menu.actions())
    chosen.clear()
    window.server_combo.setCurrentIndex(0)
    tv.settle()
    window.play_channel_by_data(tv.channel(0))
    tv.until(lambda: chosen, 'playback of the other')
    assert chosen[-1] == ('it', 'off')
    window.remove_direct_source(source)
    tv.settle()
    assert window.config['playlist_languages'] == {}


def test_playlists_that_are_not_watched_are_updated_when_due(tv, monkeypatch):
    tv.add(guide=False)
    others = [second(tv, name) for name in ('One', 'Two', 'Never')]
    tv.window.server_combo.setCurrentIndex(0)
    tv.settle()
    for source in others[:2]:
        source.update_every = 'daily'
    read = []
    real = tv.features.update_source
    monkeypatch.setattr(tv.features, 'update_source', lambda source, done: read.append(source.name) or real(source, done))
    tv.features._every_minute()
    assert not read
    for source in others:
        source.last_updated -= 25 * 3600
    old = others[1].last_updated
    (tv.folder / 'One.m3u').write_text('#EXTM3U\n#EXTINF:-1,Z\nhttps://o.invalid/Z\n')
    (tv.folder / 'Two.m3u').unlink()
    # One after the other, and nothing twice.
    tv.features._every_minute()
    tv.features._every_minute()
    assert read == ['One']
    tv.settle()
    tv.features._every_minute()
    tv.settle()
    assert read == ['One', 'Two'] and time.time() - others[0].last_updated < 60 and others[1].last_updated == old
    # One that failed is not asked again at once. What is watched did not change.
    tv.features._every_minute()
    assert read == ['One', 'Two'] and tv.window._direct_source().name == 'Home' and len(tv.names()) == 5
    tv.window.server_combo.setCurrentIndex(1)
    tv.settle()
    assert tv.names() == ['Z']
    tv.window.server_combo.setCurrentIndex(2)
    tv.settle()
    assert tv.names() == ['X', 'Y']
    # Also with a server, or nothing, chosen.
    tv.window._direct_source().last_updated -= 25 * 3600
    tv.window._playlist_retry.clear()
    tv.window._fill_source_picker('')
    tv.window._source_changed()
    tv.features._every_minute()
    assert read[2:] == ['Two']
    tv.settle()


MIXED = """#EXTM3U
#EXTINF:-1 group-title="A",One
https://m.invalid/1
#EXTINF:-1 group-title="A",Multicast
udp://@239.0.0.1:1234
#EXTINF:-1 group-title="B",Two
http://m.invalid/2
#EXTINF:-1 group-title="B",Camera
rtsp://m.invalid/3
"""


def adding(tv, path):
    tv.window.show_add_source()
    wizard = tv.window._add_source
    wizard.next()
    wizard.form.location_input.setText(str(path))
    wizard.next()
    return wizard


def test_channels_are_picked_while_a_playlist_is_added(tv, manager):
    path = tv.folder / 'Mixed.m3u'
    path.write_text(MIXED)
    wizard = adding(tv, path)
    assert wizard.page is wizard.wait_page and not tv.window.direct_sources()
    tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
    page = wizard.channels_page
    # All are ticked. Those that need a server are not among them, and it is said.
    assert page.chooser.model.checked_total == 2 and not page.skipped_row.isHidden()
    assert page.skipped_label.text() == '2 channels are of a kind TVHplayer cannot play without a server.'
    page.chooser.none_btn.click()
    assert not wizard.next_btn.isEnabled()
    page.chooser.search_input.setText('One')
    tv.until(lambda: page.chooser.model.needle == 'one', 'the search')
    page.chooser.all_btn.click()
    wizard.next()
    tv.settle()
    tv.until(lambda: tv.names() == ['One'], 'the channel list')
    assert wizard.closed and [source.name for source in tv.window.direct_sources()] == ['Mixed'] and not tv.features._prepared
    # The page of the playlist says the same, and names them.
    page = manager().direct_page
    tv.until(lambda: page.channels_row.description.text() == '1 of 2 channels selected', 'the count')
    assert page.skipped_row.isVisible() and page.skipped_row.description.text().startswith('2 channels are of a kind')


def test_the_details_name_the_channels_that_cannot_be_played(tv, manager, monkeypatch):
    path = tv.folder / 'Mixed.m3u'
    path.write_text(MIXED)
    tv.window.open_direct_playlist(PlaylistSource('Mixed', str(path), 'direct'))
    tv.settle()
    shown = []
    monkeypatch.setattr('tvhplayer.direct_source_page.show_skipped', lambda _parent, entries, more: shown.append((
        [entry.name for entry in entries], more, entries[0].reason)))
    page = manager().direct_page
    tv.until(lambda: page.skipped_row.isVisible(), 'the line')
    page.skipped_btn.click()
    [(names, more, reason)] = shown
    assert (names, more) == (['Multicast', 'Camera'], 0) and 'TVHeadend server' in reason
    # When the provider changes them, the line goes.
    path.write_text('#EXTM3U\n#EXTINF:-1,One\nhttps://m.invalid/1\n')
    page.refresh_btn.click()
    tv.settle()
    tv.until(lambda: page.skipped_row.isHidden(), 'no line')


def test_a_playlist_that_is_not_added_after_all_leaves_nothing(tv, monkeypatch):
    import threading
    path = tv.folder / 'Mixed.m3u'
    path.write_text(MIXED)
    wizard = adding(tv, path)
    tv.until(lambda: wizard.page is wizard.channels_page, 'the channels')
    before = wizard._prepared.source
    wizard.back()
    assert wizard.page is wizard.iptv_page and wizard._prepared is None
    tv.settle()
    from contextlib import closing
    from tvhplayer.core.iptv_catalog import Catalog

    def saved(source):
        with closing(Catalog(tv.features.directory, source)) as db:
            return db.info()

    assert saved(before) is None and not tv.window.direct_sources()
    # One that cannot be read says so, and can be tried again.
    path.unlink()
    wizard.next()
    tv.until(lambda: wizard.page is wizard.failed_page, 'the reason')
    assert 'playlist file' in wizard.failed_page.message.text()
    path.write_text('#EXTM3U\n#EXTINF:-1,Multicast\nudp://@239.0.0.1:1234\n')
    wizard.next()
    tv.until(lambda: wizard.page is wizard.failed_page and 'TVHeadend server' in wizard.failed_page.message.text(), 'only others')
    # Closed while it is read, the late answer changes nothing.
    path.write_text(MIXED)
    release, begun = threading.Event(), threading.Event()
    from tvhplayer.core import direct_playlist
    real = direct_playlist.fetch_source

    def slow(*args):
        begun.set()
        release.wait(10)
        return real(*args)

    monkeypatch.setattr(direct_playlist, 'fetch_source', slow)
    wizard.next()
    tv.until(begun.is_set, 'the download')
    source = wizard._prepared.source
    wizard.reject()
    assert wizard.closed
    release.set()
    tv.settle()
    assert not tv.window.direct_sources() and not tv.features._prepared and saved(source) is None


def test_what_is_changed_in_an_address_is_not_lost(tv, manager, monkeypatch):
    tv.add(guide=False)
    second(tv)
    dialog = manager()
    page = dialog.direct_page
    asked = []
    button = tv.ui.QMessageBox.StandardButton
    answers = [button.Cancel, button.Discard, button.Save, button.Save]
    monkeypatch.setattr(tv.ui.QMessageBox, 'exec', lambda box: asked.append(box.text()) or answers.pop(0))
    # Nothing was changed, so nothing is asked.
    page.edit()
    dialog.server_list.setCurrentRow(0)
    assert not asked and page.editor is None and page.page_title.text() == 'Home'
    dialog.server_list.setCurrentRow(1)
    page.edit()
    page.edit()
    assert page._editor_box.count() == 1
    page.editor.form.location_input.setText('typed')
    dialog.server_list.setCurrentRow(0)
    assert asked == ['Save the changes to Other?'] and dialog.server_list.currentRow() == 1
    assert page.editor.form.location_input.text() == 'typed'
    dialog.server_list.setCurrentRow(0)
    assert page.page_title.text() == 'Home' and lines(dialog)[1][0] == 'Other'
    dialog.server_list.setCurrentRow(1)
    page.edit()
    # One that cannot be kept stays open.
    page.editor.form.location_input.setText('')
    dialog.reject()
    assert dialog.isVisible() and page.editor is not None
    moved = tv.folder / 'moved.m3u'
    moved.write_text((tv.folder / 'Other.m3u').read_text())
    page.editor.form.location_input.setText(str(moved))
    dialog.reject()
    assert not dialog.isVisible() and tv.window.direct_sources()[1].location == str(moved) and not answers
    tv.settle()


def test_a_playlist_that_is_not_watched_is_read_from_its_new_address(tv, manager):
    tv.add(guide=False)
    source = second(tv)
    tv.window.server_combo.setCurrentIndex(0)
    tv.settle()
    dialog = manager()
    dialog.server_list.setCurrentRow(1)
    page = dialog.direct_page
    moved = tv.folder / 'moved.m3u'
    moved.write_text('#EXTM3U\n#EXTINF:-1,Z\nhttps://o.invalid/Z\n')
    page.edit()
    page.editor.form.location_input.setText(str(moved))
    page.editor.save_btn.click()
    assert tv.features.updating(source)
    tv.settle()
    tv.until(lambda: lines(dialog)[1][1] == '1 channel', 'its new channels')
    # One that does not work says so. The channels of the old address are not taken for its own.
    page.edit()
    page.editor.form.location_input.setText(str(tv.folder / 'gone.m3u'))
    page.editor.save_btn.click()
    tv.until(lambda: page.page_status.text(), 'the reason')
    tv.until(lambda: lines(dialog)[1][1] == 'No channels yet', 'the list')
    assert tv.window._direct_source().name == 'Home' and len(tv.names()) == 5


def rename(header, name, keep=True):
    header.title.clicked.emit()
    header.title_edit.setText(name)
    header.title_edit.ended.emit(keep)


@pytest.mark.servers
def test_playlists_and_servers_are_renamed_by_their_title(tv, manager):
    tv.add(guide=False)
    second(tv)
    remote(tv, 'Remote')
    dialog = manager()
    page = dialog.direct_page
    rename(page.header, 'Films')
    assert page.page_title.text() == lines(dialog)[2][0] == 'Films' and tv.window.server_combo.itemText(2) == 'Films'
    for name, keep in (('Series', False), ('  ', True)):
        rename(page.header, name, keep)
        assert page.page_title.text() == 'Films' and not page.page_status.text()
    rename(page.header, 'Home')
    assert page.page_title.text() == 'Films' and 'already called Home' in page.page_status.text()
    # Not while its address is being changed.
    page.edit()
    assert 'rename' not in page.page_title.toolTip()
    page.close_editor()
    assert 'rename' in page.page_title.toolTip()
    dialog.server_list.setCurrentRow(0)
    rename(dialog.header, 'Attic')
    assert dialog.server_title.text() == lines(dialog)[0][0] == tv.window.servers[0]['name'] == 'Attic'
    assert not dialog._is_dirty() and dialog.name_input.text() == 'Attic'
    assert tv.window._direct_source().name == 'Films'


@pytest.mark.servers
def test_the_page_says_why_a_server_does_not_answer(tv, manager, monkeypatch):
    remote(tv, 'Remote', 'Second')
    tests = []
    monkeypatch.setattr(tv.ui, 'SHOW_TEST_MS', 0)
    dialog = manager()
    monkeypatch.setattr(tv.ui.ConnectionTest, 'start', lambda test: tests.append(test))
    monkeypatch.setattr(dialog, '_count_channels', lambda _server: None)
    dialog.test_results.clear()
    for server in dialog.servers:
        dialog._test_server(server)
    panel = dialog.networks.panel
    panel._server_read(None, 'The server cannot be reached.')
    # Until the connection says more, the list says it.
    assert dialog.notice.isHidden() and panel.note_btn.isVisible() and panel.add_btn.isHidden()
    tests[0].done.emit(tests[0]._token, False, 5, 'Nothing answers there.')
    assert dialog.notice.isVisible() and dialog.notice.text.text() == 'Nothing answers there.'
    # Said once, with one button.
    assert panel.note_btn.isHidden() and dialog.guide_row.isHidden()
    dialog.retry_btn.click()
    dialog.retry_btn.click()
    assert len(tests) == 3 and dialog.notice.isVisible() and not dialog.retry_btn.isEnabled()
    # What is said of one server is not shown for another.
    dialog.server_list.setCurrentRow(1)
    assert dialog.notice.isHidden()
    dialog.server_list.setCurrentRow(0)
    tests[2].done.emit(tests[2]._token, True, 5, '')
    tv.app.processEvents()
    tv.until(lambda: dialog.notice.isHidden(), 'the connection')
    assert dialog.retry_btn.isEnabled() and dialog.guide_row.isVisible()
    # One that came late changes nothing.
    dialog.done(0)
    tests[1].done.emit(tests[1]._token, False, 5, 'Late.')
    assert dialog.notice.isHidden()
    tv.settle()
    tv.server_calls.clear()


def account(tv, manager, kind='xc', **known):
    from tvhplayer.source_form import portal_location, xtream_playlist_url
    location = xtream_playlist_url('http://x.invalid:8080', 'alex', 'secret') if kind == 'xc' else \
        portal_location('http://p.invalid/c/', '00:1A:79:12:34:56', '', '', '', '', '')
    source = PlaylistSource('Account', location, 'direct', source_type=kind)
    source.account_checked = time.time()
    for key, value in known.items():
        setattr(source, key, value)
    tv.window._direct_sources = [source]
    tv.window._fill_source_picker('')
    page = manager().direct_page
    page.window().show()
    return source, page


@pytest.mark.parametrize('kind, field, typed, words', [
    ('xc', 'password_input', '', 'Enter the password'), ('xc', 'username_input', '', 'Enter the user name'),
    ('xc', 'location_input', '', 'Enter the server address'), ('stalker', 'mac_input', '00:1A', 'Enter the MAC address'),
    ('xc', 'headers_input', '{', 'Write the other headers')])
def test_what_is_wrong_is_said_under_its_field(tv, manager, kind, field, typed, words):
    from PyQt6.QtGui import QPalette
    source, page = account(tv, manager, kind)
    before = source.location
    page.edit()
    form = page.editor.form
    field = getattr(form, field)
    field.setText(typed)
    page.editor.save_btn.click()
    tv.app.processEvents()
    label = form.status_label
    ink = label.palette().color(QPalette.ColorRole.WindowText)
    assert label.isVisible() and label.text().startswith(words) and ink.red() > ink.blue() + 50
    assert label.parentWidget() is field.parentWidget() and field.property('wrong')
    gap = label.mapTo(form, label.rect().topLeft()).y() - field.mapTo(form, field.rect().bottomLeft()).y()
    assert 0 < gap < 20
    # It stays readable when the window turns dark.
    dark = QPalette(form.palette())
    dark.setColor(QPalette.ColorRole.Window, tv.ui.QColor('#202326'))
    form.setPalette(dark)
    assert label.palette().color(QPalette.ColorRole.WindowText).lightness() > 150
    form.setPalette(QPalette())
    # It goes once that field is changed, and not for another one.
    form.name_input.textEdited.emit('x')
    assert label.isVisible()
    field.textEdited.emit('x')
    assert label.isHidden() and not field.property('wrong') and source.location == before
    # What is no mistake in a field stands at the end, as other words do.
    form.say('Reading…')
    assert label.parentWidget() is form
    assert label.palette().color(QPalette.ColorRole.WindowText) == form.palette().color(QPalette.ColorRole.WindowText)


def test_a_password_is_shown_only_when_asked(tv, manager):
    _source, page = account(tv, manager)
    page.edit()
    form = page.editor.form
    hidden, plain = form.password_input.EchoMode.Password, form.password_input.EchoMode.Normal
    assert form.password_input.echoMode() == hidden and form.reveal_btn.accessibleName() == 'Show password'
    width = form.reveal_btn.width()
    form.reveal_btn.click()
    tv.app.processEvents()
    assert form.password_input.echoMode() == plain and form.reveal_btn.text() == 'Hide' and form.reveal_btn.width() == width
    form.reveal_btn.click()
    assert form.password_input.echoMode() == hidden and not page.has_changes()
    form.reveal_btn.click()
    page.close_editor()
    page.edit()
    assert page.editor.form.password_input.echoMode() == hidden


def test_the_page_says_until_when_a_subscription_runs(tv, manager):
    source, page = account(tv, manager, expires=time.time() + 86400 * 200, account_status='active')
    badge, words = page.badge, page.address_row.description
    assert badge.isVisible() and badge.words.text().startswith('Expires on 20') and 'secret' not in words.text()
    assert badge.accessibleName().startswith('Subscription active. Expires on 20')
    # The top says it when it needs attention; not twice.
    source.expires = time.time() + 86400 * 2.5
    page._found[source.state_id] = {'channels': 5, 'all': 5}
    page._sync()
    assert badge.isHidden() and page.state_label.text() == 'Expires in 2 days'
    source.expires = 0.0
    page._sync()
    assert badge.isVisible() and badge.words.text() == 'Does not expire'
    source.expires, source.account_status = 0.0, ''
    page._sync()
    assert badge.isHidden()


def test_a_common_header_is_added_to_those_typed(tv, manager):
    source, page = account(tv, manager)
    page.edit()
    form = page.editor.form
    form.more_btn.setChecked(True)
    add = {action.text().split('\t')[0]: action for action in form.headers_btn.menu().actions()}
    assert list(add) == ['Referer', 'Origin', 'Cookie', 'Authorization']
    add['Referer'].trigger()
    assert form.headers_input.text() == '{"Referer":"https://example.com/"}'
    # Its value can be typed over at once.
    assert form.headers_input.selectedText() == 'https://example.com/'
    form.headers_input.setText('{"referer":"https://mine.example/"}')
    add['Cookie'].trigger()
    assert form.headers_input.text() == '{"referer":"https://mine.example/","Cookie":"name=value"}'
    assert form.headers_input.selectedText() == 'name=value'
    # What is there already keeps its value, however it is written.
    add['Referer'].trigger()
    assert form.headers_input.text().count('eferer') == 1 and form.headers_input.selectedText() == 'https://mine.example/'
    # What cannot be read is not lost.
    for broken in ('{"Referer":', '["a"]', '{"Origin":{"a":1}}', '{"Origin":5}'):
        form.headers_input.setText(broken)
        add['Origin'].trigger()
        assert form.headers_input.text() == broken and form.status_label.text().startswith('Write the other headers')
    form.headers_input.setText('')
    add['Origin'].trigger()
    assert form.status_label.isHidden() and page.has_changes()
    page.editor.save_btn.click()
    assert source.request_headers == {'Origin': 'https://example.com'}
    tv.settle()


def test_the_user_agent_is_chosen_by_name(tv, manager):
    from tvhplayer.source_form import USER_AGENTS
    source, page = account(tv, manager)
    source.request_headers = {'User-Agent': 'Old App'}
    page.edit()
    form = page.editor.form
    combo = form.user_agent_combo
    assert [combo.itemText(n) for n in range(combo.count())] == ['Default', 'VLC', 'Kodi', 'Firefox', 'Chrome', 'Custom…']
    # One that is on no list is kept as it was typed.
    assert combo.currentText() == 'Custom…' and form.user_agent_input.text() == 'Old App' and form.more_btn.isChecked()
    assert form.user_agent_input.isVisible() and not page.has_changes()
    combo.setCurrentText('Kodi')
    assert form.user_agent_input.isHidden() and page.has_changes()
    page.editor.save_btn.click()
    assert source.request_headers == {'User-Agent': dict(USER_AGENTS)['Kodi']}
    page.edit()
    form = page.editor.form
    assert form.user_agent_combo.currentText() == 'Kodi'
    form.user_agent_combo.setCurrentText('Default')
    page.editor.save_btn.click()
    assert source.request_headers == {}
    tv.settle()


@pytest.mark.servers
def test_renaming_a_server_does_not_lose_what_was_typed_in_its_connection(tv, manager, monkeypatch):
    remote(tv, 'Remote')
    dialog = manager()
    dialog.edit_btn.click()
    dialog.username_input.setText('alex')
    # Delete shows the page of the server to ask there; the fields are as they were.
    dialog.remove_server()
    dialog.confirm.keep_btn.click()
    assert dialog._is_dirty() and dialog.header.isVisible()
    # An address that is not finished yet stands in the way of nothing.
    dialog.url_input.setText('http://')
    monkeypatch.setattr(tv.ui.QMessageBox, 'exec', lambda _box: pytest.fail('asked'))
    rename(dialog.header, 'Attic')
    assert dialog.server_title.text() == tv.window.servers[0]['name'] == dialog.name_input.text() == 'Attic'
    assert (tv.window.servers[0].get('username') or '', tv.window.servers[0]['url']) == ('', 'http://remote.invalid:9981')
    assert (dialog.username_input.text(), dialog.url_input.text()) == ('alex', 'http://') and dialog._is_dirty()
    dialog.url_input.setText('http://remote.invalid:9981')
    assert dialog.save_edit()
    assert (tv.window.servers[0]['name'], tv.window.servers[0]['username']) == ('Attic', 'alex')
    tv.settle()
    tv.server_calls.clear()


@pytest.mark.servers
def test_the_password_of_the_next_server_is_not_shown(tv, manager):
    remote(tv, 'Remote', 'Second')
    for server in tv.window.servers:
        server['password'] = f"secret of {server['name']}"
    dialog = manager()
    field = dialog.password_input
    hidden = field.EchoMode.Password
    dialog.edit_btn.click()
    dialog.reveal_btn.click()
    assert field.echoMode() == field.EchoMode.Normal
    # Typing leaves it as it is.
    dialog.username_input.setText('alex')
    assert field.echoMode() == field.EchoMode.Normal
    dialog.cancel_edit()
    assert field.echoMode() == hidden
    dialog.reveal_btn.click()
    dialog.server_list.setCurrentRow(1)
    assert field.text() == 'secret of Second' and field.echoMode() == hidden and dialog.reveal_btn.text() == 'Show'
    dialog.reveal_btn.click()
    dialog.add_server()
    assert field.echoMode() == hidden
    dialog.cancel_edit()
    tv.settle()
    tv.server_calls.clear()


def test_recent_channels_are_a_group_of_each_playlist(tv):
    tv.add(guide=False)
    window, combo = tv.window, tv.window.tag_combo
    combo.setCurrentIndex(combo.findData('recents'))
    tv.until(lambda: window.channel_model.rowCount() == 0, 'none watched yet')
    combo.setCurrentIndex(combo.findData(''))
    tv.until(lambda: len(tv.names()) == 5, 'all')
    watched = tv.channel(3), tv.channel(1)
    for channel in watched:
        window._remember_channel(channel)
    combo.setCurrentIndex(combo.findData('recents'))
    tv.until(lambda: tv.names() == ['TV B', 'TV D'], 'the two watched')
    tv.close()
    tv.open()
    tv.settle()
    assert tv.window.tag_combo.currentData() == 'recents'
    tv.until(lambda: tv.names() == ['TV B', 'TV D'], 'kept over a restart')


def test_a_playlist_is_searched_by_the_programmes_on_now_and_next(tv):
    tv.add()
    window = tv.window
    tv.until(lambda: len(window._now_next) >= 3, 'programmes')
    # b0 is on now, b1 next and b3 later; TV B is found by its name too, but listed once.
    window.search_box.setText('b0')
    tv.until(lambda: tv.names() == ['TV B'], 'on now')
    window.search_box.setText('B1')
    tv.until(lambda: tv.names() == ['TV B'], 'on next')
    window.search_box.setText('b3')
    tv.until(lambda: window.channel_model.rowCount() == 0, 'only later')
    window.search_box.setText('tv b')
    tv.until(lambda: tv.names() == ['TV B'], 'its name')
    # Within a group, and with the names in another order.
    combo = window.tag_combo
    combo.setCurrentIndex(next(row for row in range(combo.count()) if combo.itemText(row).startswith('Even')))
    window.search_box.setText('b0')
    tv.until(lambda: window.channel_model.rowCount() == 0, 'another group')
    window.search_box.setText('c0')
    tv.until(lambda: tv.names() == ['TV C'], 'its own group')
    # A guide that cannot be read leaves the search by name.
    def broken(*_args, **_kwargs):
        raise OSError('disk')
    tv.monkeypatch.setattr(tv.features.guide, 'showing', broken)
    combo.setCurrentIndex(combo.findData(''))
    window.search_box.setText('tv a')
    tv.until(lambda: tv.names() == ['TV A'], 'without the guide')


@pytest.mark.parametrize('detached', [False, True])
def test_the_menu_of_a_playlists_channel(tv, monkeypatch, detached):
    """There is no server then, which the menu once asked about: it never opened."""
    menus = []
    monkeypatch.setattr(tv.ui.QMenu, 'exec', lambda menu, *_args: menus.append(
        [action.text().replace('&', '').split('\t')[0] for action in menu.actions() if action.text()]))
    tv.add()
    window = tv.window
    window.channel_options['table'] = False
    window._apply_channel_row_style()
    window.resize(1180, 680)
    window.show()
    if detached:
        window.detach_player()
    tv.app.processEvents()
    assert window.current_server() is None
    view = window.channel_views.currentWidget()
    assert view is (window.channel_grid if detached else window.channel_list)
    window.show_channel_context_menu(view.visualRect(view.model().index(1, tv.ui.COL_NAME)).center())
    # With the keyboard, for the selected channel.
    window.channel_list.setCurrentCell(2, tv.ui.COL_NAME)
    window.show_channel_context_menu(None)
    assert len(menus) == 2
    for menu in menus:
        assert menu[0] == 'Play' and 'Add to Favorites' in menu and menu.count('Choose Guide…') == 1


def test_removing_a_playlist_removes_what_was_watched_of_it(tv):
    from tvhplayer.core.media_catalog import MOVIES, MediaItem
    from tvhplayer.core.playlist import MOVIE

    tv.add(guide=False)
    state, source = tv.features.media_state, tv.source.state_id
    kept = MediaItem('f' * 32, MOVIES, 'r', MOVIE, '02' * 32, '', 'Of another source')
    item = MediaItem(source, MOVIES, 'r', MOVIE, '01' * 32, '', 'One')
    assert state.save(item, 10, 100, 1, 1) and state.save(kept, 10, 100, 1, 1)
    staged = state.stage(source, [], [('Movies', MOVIE)])
    state.settle(source, staged.id, staged.id)
    tv.features.remove_source(tv.source)
    tv.settle()
    assert state.get(source, MOVIE, item.key) is None and not state.committed(source)
    # A position that was still on its way when the playlist was removed.
    assert not state.save(item, 20, 100, 2, 1) and state.get(source, MOVIE, item.key) is None
    assert state.get('f' * 32, MOVIE, kept.key).position == 10
