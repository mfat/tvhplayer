import os
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import tvhplayer.guide_dialogs as dialogs  # noqa: E402
from tvhplayer.core.guide_feeds import GuideCache, GuideSource, format_time  # noqa: E402
from tvhplayer.core.guide_match import Choice  # noqa: E402
from tvhplayer import two_line_list
from builds import optional, patch_all
server_guide_dialogs = optional('server_guide_dialogs')

BUILTIN = {'name': 'Built-in Server', 'url': 'http://127.0.0.1:20000', 'builtin': True}


class FakeAdmin:
    channels = []
    tags = []

    def __init__(self, _server):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass

    def list_all_muxes(self, fields=None):
        return [{'uuid': f'm-{row["uuid"]}', 'iptv_epgid': row.get('epg', '')} for row in self.channels]

    def list_services_all(self, fields=None):
        return [{'uuid': f's-{row["uuid"]}', 'multiplex_uuid': f'm-{row["uuid"]}'} for row in self.channels]

    def list_channel_tags(self):
        return getattr(self, 'tags', [])

    def list_channels(self, fields=None):
        return [{'uuid': row['uuid'], 'name': row['name'], 'services': [f's-{row["uuid"]}'],
                 'tags': row.get('tags', [])} for row in self.channels]


class FakeJob:
    def __init__(self):
        from PyQt6.QtCore import QObject, pyqtSignal

        class Signals(QObject):
            status = pyqtSignal(str)
            progress = pyqtSignal(int, int)
            finished = pyqtSignal(object)
            failed = pyqtSignal(str)

        self._signals = Signals()
        self.status = self._signals.status
        self.progress = self._signals.progress
        self.finished = self._signals.finished
        self.failed = self._signals.failed
        self.message = 'TV guide loaded for 1 of 2 channels.'

    def is_running(self):
        return True


class FakeHost:
    def __init__(self, tmp_path):
        self.cache = GuideCache(tmp_path / 'cache')
        self.sources = []
        self.choices = {}
        self.updates = []

    finds = True

    def finds_guides(self):
        return self.finds

    def set_finds_guides(self, on):
        self.finds = on

    def guide_servers(self):
        return [BUILTIN]

    def guide_cache(self):
        return self.cache

    def guide_sources(self, _server):
        return [GuideSource.from_dict(source.to_dict()) for source in self.sources]

    def add_guide_sources(self, _server, entries):
        for location, name in entries:
            self.sources.append(GuideSource(location, 'builtin', name=name))

    def store_guide_source(self, changed):
        self.sources = [changed if source.location == changed.location else source for source in self.sources]

    def remove_guide_source(self, gone, by_user=False):
        self.by_user = by_user
        self.sources = [source for source in self.sources if source.location != gone.location]

    def guide_choices(self, _server):
        return dict(self.choices)

    def set_guide_choices(self, _server, changes):
        self.saves = getattr(self, 'saves', 0) + 1
        for uuid, choice in changes.items():
            if choice is None:
                self.choices.pop(uuid, None)
            else:
                self.choices[uuid] = choice

    def guide_job(self, _server):
        return None

    def update_guide(self, server, force=False):
        self.updates.append(force)
        self.job = FakeJob()
        return self.job

    def ensure_server_ready(self, server, on_ready, _on_failed):
        on_ready(server)


@pytest.fixture
def app(monkeypatch):
    patch_all(monkeypatch, 'TvhAdmin', FakeAdmin)
    return QApplication.instance() or QApplication([])


def _until(app, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _guide_file(tmp_path):
    now = int(time.time())
    channels = [('BBCOne.uk', 'BBC One'), ('E4.uk', 'E4'), ('Dave.uk', 'Dave')]
    parts = ['<tv>']
    for channel_id, name in channels:
        parts.append(f'<channel id="{channel_id}"><display-name>{name}</display-name></channel>')
        parts.append(f'<programme start="{format_time(now)}" stop="{format_time(now + 3600)}" '
                     f'channel="{channel_id}"><title>On now</title></programme>')
    parts.append('</tv>')
    path = tmp_path / 'guide.xml'
    path.write_text(''.join(parts))
    return str(path)


def _host(tmp_path, channels):
    host = FakeHost(tmp_path)
    location = _guide_file(tmp_path)
    host.cache.refresh(location)
    host.sources = [GuideSource(location, 'builtin', name='Mine', updated=time.time() - 7200)]
    FakeAdmin.channels = channels
    FakeAdmin.tags = [{'uuid': 'uk', 'name': 'UK ✨ TV'}]
    return host, location


CHANNELS = [
    {'uuid': 'c1', 'name': 'BBC ONE HD', 'tags': ['uk']},
    {'uuid': 'c2', 'name': 'E4 Extra', 'tags': ['uk']},
    {'uuid': 'c3', 'name': 'Something else'},
]


def _shown(dialog):
    model = dialog.model
    return [f'{model.data(index)}\n{model.data(index, two_line_list.STATUS_ROLE)}'
            for index in (model.index(row) for row in range(model.rowCount()))]


@pytest.mark.servers
def test_the_window_lists_channels_without_a_guide(app, tmp_path):
    host, _location = _host(tmp_path, CHANNELS)
    dialog = server_guide_dialogs.GuideDialog(host)
    assert _until(app, lambda: dialog.model.rowCount())
    assert dialog.count_label.text() == '2 of 3 channels have no program guide.'
    assert _shown(dialog) == ['E4 Extra\nNo guide', 'Something else\nNo guide']
    dialog.show_combo.setCurrentIndex(dialog.ALL)
    assert _shown(dialog)[0] == 'BBC ONE HD\nBBC One'
    dialog.filter_edit.setText('some')
    dialog._fill()
    assert _shown(dialog) == ['Something else\nNo guide']
    dialog.update_btn.click()
    assert host.updates == [True] and not dialog.update_btn.isEnabled()
    host.job.status.emit('Downloading Mine…')
    assert dialog.status_label.text() == 'Downloading Mine…'
    # Channels that came in meanwhile are shown when the update ends.
    FakeAdmin.channels = CHANNELS[:1]
    host.job.is_running = lambda: False
    host.job.finished.emit(None)
    assert dialog.status_label.text() == 'TV guide loaded for 1 of 2 channels.'
    assert _until(app, lambda: dialog.count_label.text() == 'The channel has a program guide.')
    dialog.find_check.click()
    assert host.finds is False
    dialog.done(0)


@pytest.mark.servers
def test_without_channels_or_a_server(app, tmp_path):
    host, _location = _host(tmp_path, [])
    dialog = server_guide_dialogs.GuideDialog(host)
    assert _until(app, lambda: 'no channels yet' in dialog.count_label.text())
    assert not dialog.choose_btn.isEnabled()
    dialog.done(0)
    host.guide_servers = lambda: []
    dialog = server_guide_dialogs.GuideDialog(host)
    assert _until(app, lambda: 'needs a server' in dialog.count_label.text())
    assert not dialog.update_btn.isEnabled()
    dialog.done(0)


def _text(item):
    return f'{item.text()}\n{item.data(two_line_list.STATUS_ROLE)}'


def _rows(dialog):
    return [_text(dialog.guide_list.item(row)) for row in range(dialog.guide_list.count())]


@pytest.mark.servers
def test_choosing_a_guide_for_one_channel(app, tmp_path):
    host, location = _host(tmp_path, CHANNELS)
    dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'c3', 'Something else')
    assert _until(app, lambda: dialog.guide_list.count())
    assert _rows(dialog) == ['Choose for me\nNo guide found', 'No guide\nLeave this channel without programs']
    dialog.search_edit.setText('dave')
    dialog._fill()
    assert _rows(dialog)[2:] == ['Dave\nMine']
    dialog.guide_list.setCurrentRow(2)
    dialog.shift_spin.setValue(-30)
    dialog.accept()
    assert dialog.changed and host.choices == {'c3': Choice(location, 'Dave.uk', -30)}

    # The choice is shown again, and can be taken back.
    dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'c3', 'Something else')
    assert _until(app, lambda: dialog.guide_list.count())
    assert _text(dialog.guide_list.currentItem()) == 'Dave\nMine' and dialog.shift_spin.value() == -30
    dialog.accept()
    assert not dialog.changed
    for row, choices in ((1, {'c3': Choice()}), (0, {})):
        dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'c3', 'Something else')
        assert _until(app, lambda: dialog.guide_list.count())
        dialog.guide_list.setCurrentRow(row)
        dialog.accept()
        assert host.choices == choices


@pytest.mark.servers
def test_the_chooser_offers_similar_names_and_an_hour_later(app, tmp_path):
    host, location = _host(tmp_path, [{'uuid': 'c1', 'name': 'E4 +1'}])
    dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'c1', 'E4 +1')
    assert _until(app, lambda: dialog.guide_list.count() == 3)
    dialog.guide_list.setCurrentRow(2)
    assert dialog.shift_spin.value() == 60
    dialog.accept()
    assert host.choices == {'c1': Choice(location, 'E4.uk', 60)}


@pytest.mark.servers
def test_a_channel_that_is_gone(app, tmp_path):
    host, _location = _host(tmp_path, CHANNELS)
    dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'gone', 'Gone')
    assert _until(app, lambda: 'no longer' in dialog.status_label.text())
    dialog.accept()
    assert host.choices == {} and not dialog.changed
    dialog.done(0)


@pytest.mark.servers
def test_my_guides_lists_changes_and_removes(app, tmp_path, monkeypatch):
    host, _location = _host(tmp_path, [])
    host.sources.append(GuideSource('https://example.invalid/g.xml', 'builtin', error='Could not download the guide.'))
    dialog = server_guide_dialogs.MyGuidesDialog(host, BUILTIN)
    assert [_text(dialog.source_list.item(row)) for row in range(2)] == [
        'Mine\n3 channels, updated 2 hours ago', 'example.invalid: g\nNot loaded: Could not download the guide.']
    dialog.hours_combo.setCurrentIndex(dialog.hours_combo.findData(0))
    dialog.hours_combo.activated.emit(dialog.hours_combo.currentIndex())
    assert host.sources[0].hours == 0 and not dialog.changed
    monkeypatch.setattr(QMessageBox, 'question', lambda *_args: QMessageBox.StandardButton.Yes)
    dialog.source_list.setCurrentRow(1)
    dialog.remove_btn.click()
    assert [source.label() for source in host.sources] == ['Mine']
    assert host.by_user and dialog.changed
    dialog.done(0)


@pytest.mark.alone
@pytest.mark.servers
def test_a_very_long_channel_list_stays_quick(app, tmp_path):
    host, _location = _host(tmp_path, [{'uuid': str(at), 'name': f'Channel {at}'} for at in range(30_000)])
    dialog = server_guide_dialogs.GuideDialog(host)
    assert _until(app, lambda: dialog.model.rowCount() == 30_000, 30)
    begun = time.monotonic()
    dialog.filter_edit.setText('99')
    dialog._fill()
    assert time.monotonic() - begun < 0.2
    dialog.done(0)


def test_add_guide_checks_files(app, tmp_path):
    dialog = dialogs.AddGuideDialog()
    dialog.edit.setText(str(tmp_path / 'missing.xml'))
    dialog._accept()
    assert dialog.error_label.text() == 'There is no file there.'
    dialog.edit.setText(' https://example.com/g.xml.gz ')
    dialog._accept()
    assert dialog.location == 'https://example.com/g.xml.gz'


@pytest.mark.alone
@pytest.mark.servers
@pytest.mark.parametrize('which', ['window', 'chooser'])
def test_closing_while_the_server_answers_does_not_wait_for_it(app, tmp_path, monkeypatch, which):
    # Closing waited for the server's answer, up to 15 seconds, with the whole app frozen.
    import threading

    gate = threading.Event()
    asked = threading.Event()

    class SlowAdmin(FakeAdmin):
        def list_channel_tags(self):
            return getattr(self, 'tags', [])

        def list_channels(self, fields=None):
            asked.set()
            gate.wait(5)
            return super().list_channels(fields)

    patch_all(monkeypatch, 'TvhAdmin', SlowAdmin)
    FakeAdmin.channels = [{'uuid': 'c1', 'name': 'BBC One', 'epg': 'BBCOne.uk'}]
    host = FakeHost(tmp_path)
    if which == 'window':
        dialog = server_guide_dialogs.GuideDialog(host)
    else:
        dialog = server_guide_dialogs.ChooseGuideDialog(host, BUILTIN, 'c1', 'BBC One')
    assert _until(app, asked.is_set)
    task = dialog._loader._task
    try:
        started = time.monotonic()
        dialog.reject()
        assert time.monotonic() - started < 0.3
    finally:
        gate.set()
    # The late answer goes nowhere, and the worker is not destroyed while it runs.
    del dialog
    assert _until(app, lambda: task.isFinished())
    app.processEvents()
