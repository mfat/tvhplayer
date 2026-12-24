"""Favourites, guide and recordings of direct playlists in the real window."""

import json
import time

import pytest

from tests.test_pyqt6_ui import _make_player, _wait_until
from tvhplayer.core.library import DONE, MISSING, RECORDING, SCHEDULED
from tvhplayer.core.native_guide import NativeGuide
from tvhplayer.core.playlist_sync import PlaylistSource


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
            self.monkeypatch.setattr(ui, 'create_backend', lambda *args: self.server_calls.append(args))

        self.app, self.ui, self.window, self.player = _make_player(self.monkeypatch, self.folder, prepare)
        self.features = self.window.direct
        self.window.channel_options['tag_filter'] = True
        # Never the guide sites themselves; the tests of online guides bring their own.
        self.window.config['find_guides'] = self.finds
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
    assert [combo.itemText(n) for n in range(4)] == ['All channels', 'Favorites (2)', 'Even (3)', 'Odd (2)']
    combo.setCurrentIndex(1)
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
    assert tv.window.tag_combo.itemText(1) == 'Favorites (0)' and len(tv.names()) == 6


def test_a_channel_that_is_gone_waits_for_the_users_choice(tv):
    tv.add(guide=False)
    tv.features.toggle_favorite(tv.channel(0))
    tv.settle()
    tv.write(*'BC')
    tv.window.fetch_channels(keep_place=True)
    tv.settle()
    assert any('needs your attention' in text for text in tv.shown)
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
    tv.until(lambda: getattr(tv.window, '_guide', None) is not None and tv.window._guide.isVisible(), 'guide')
    guide = tv.window._guide
    assert [channel.name for channel in guide.grid.channels] == ['TV A', 'TV B', 'TV C']
    tv.until(lambda: guide.grid.current_event() is not None, 'programmes in the guide')
    assert guide.grid.current_event().title == 'b0' and guide.title_label.text() == 'b0'
    assert not guide.series_btn.isVisible()
    # The guide follows the group shown in the main window.
    tv.window.tag_combo.setCurrentIndex(3)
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


def test_settings_and_removal(tv, monkeypatch):
    tv.add()
    tv.features.record(tv.channel(0), 'Film', tv.now + 3000, tv.now + 3600)
    tv.features.toggle_favorite(tv.channel(1))
    tv.settle()

    def edit(dialog):
        dialog.name_input.setText('  My   TV ')
        dialog.guide_input.setText('')
        dialog.update_combo.setCurrentIndex(dialog.update_combo.findData('daily'))
        dialog.streams_input.setValue(2)
        assert not dialog.find_check.isChecked()
        return dialog.DialogCode.Accepted

    monkeypatch.setattr('tvhplayer.direct_features.PlaylistSettingsDialog.exec', edit)
    tv.window.direct_settings_action.trigger()
    tv.settle()
    saved = json.loads(json.dumps(tv.window.config['direct_playlists'][0]))
    assert (saved['name'], saved['update_every'], saved['max_streams']) == ('My TV', 'daily', 2)
    assert tv.window.server_combo.currentText() == 'My TV (direct)'
    assert not tv.window.config['direct_guides'] and saved['last_updated']
    questions = []
    monkeypatch.setattr(tv.ui.QMessageBox, 'question',
                        lambda *args: questions.append(args[2]) or tv.ui.QMessageBox.StandardButton.Yes)
    tv.window.remove_direct_action.trigger()
    tv.settle()
    assert 'planned recordings are cancelled' in questions[0] and tv.file.exists()
    assert not tv.features.library.recordings() and not tv.features.library.channels(tv.source.state_id)
    assert NativeGuide(tv.features.directory, tv.source.state_id).info() is None
    assert not tv.window.saved_channels_action.isVisible() or tv.window.saved_channels_action not in \
        tv.window._file_menu.actions()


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


def test_the_list_of_recordings(tv):
    tv.add(guide=False)
    tv.window.dvr_status_action.trigger()
    dialog = tv.features._dialogs['recordings']
    tv.features.record(tv.channel(0), 'Film', tv.now + 3000, tv.now + 3600)
    tv.settle()
    assert dialog.list.count() == 1 and 'planned' in dialog.list.item(0).text()
    dialog.list.setCurrentRow(0)
    assert dialog.stop_btn.isEnabled() and not dialog.remove_btn.isEnabled() and not dialog.show_btn.isEnabled()
    dialog.stop_btn.click()
    tv.settle()
    assert dialog.list.count() == 0 and not dialog.stop_btn.isEnabled()
    assert MISSING not in [item.state for item in tv.features.saved.values()]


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
    tv.until(lambda: getattr(tv.window, '_guide', None) is not None and tv.window._guide.isVisible(), 'guide')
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
