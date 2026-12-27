import pytest
import os
import time
import types


def _app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _wait(app, condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return condition()


class _Backend:
    def __init__(self, events):
        self.events = events
        self.queries = []
        self.calls = []

    def query_epg(self, query):
        self.queries.append(query)
        return [
            event for event in self.events
            if event.stop > query.ends_after and event.start < query.starts_before
        ]

    def create_dvr_entry_by_event(self, event_id):
        self.calls.append(('create', event_id))
        return 'new'

    def cancel_dvr_entry(self, entry):
        self.calls.append(('cancel', entry.uuid))

    def stop_dvr_entry(self, entry):
        self.calls.append(('stop', entry.uuid))

    def create_autorec_by_series(self, event_id):
        self.calls.append(('series', event_id))
        return 'rule'

    def close(self):
        pass


class _Host:
    def __init__(self, channels, tags, backend):
        self._channels = channels
        self._channel_tags = tags
        self.channel_options = {'logos': True, 'hide_disabled': True, 'tag_filter': False, 'tag': ''}
        self._dvr_entries = None
        self.backend = backend
        self.config = {}
        self.played = []
        self.refreshed = 0
        self.statusbar = types.SimpleNamespace(messages=[])
        self.statusbar.showMessage = self.statusbar.messages.append

    def current_server(self):
        return {'name': 'box', 'url': 'http://127.0.0.1:9981'}

    def _server_requests_ready(self):
        return True

    def server_recordings_ready(self):
        return True

    def _logo_for(self, reference, backend):
        return None

    def _playing_channel(self):
        return self.played[-1] if self.played else None

    def get_backend(self):
        return self.backend

    def run_dvr_change(self, change, on_done):
        # The window runs it in the background; here at once.
        try:
            result = change(self.backend)
        except Exception as e:
            on_done(None, e)
        else:
            on_done(result, None)

    def _refresh_tasks(self):
        self.refreshed += 1

    def play_channel_by_data(self, channel):
        self.played.append(channel)

    def show_channel_epg(self, channel):
        pass

    def save_config(self):
        pass


def _key(widget, key, text='', modifiers=None):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtWidgets import QApplication

    event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers or Qt.KeyboardModifier.NoModifier, text)
    QApplication.sendEvent(widget, event)


@pytest.mark.servers
def test_guide_window_reads_spans_moves_by_keyboard_and_records(monkeypatch):
    app = _app()
    from PyQt6.QtCore import Qt

    import tvhplayer.guide_view as guide_view
    from tvhplayer.core.guide_grid import SPAN_SECONDS, slot_start
    from tvhplayer.core.models import Channel, ChannelTag, DvrEntry, EpgEvent

    origin = slot_start(int(time.time()))
    alpha = Channel(uuid='a', name='Alpha', number=1)
    bravo = Channel(uuid='b', name='Bravo', number=2)
    charlie = Channel(uuid='c', name='Charlie', number=3, tag_ids=['news'])
    hidden = Channel(uuid='d', name='Disabled', number=4, enabled=False)
    events = [
        EpgEvent(start=origin - 600, stop=origin + 3600, title='Morning', channel_uuid='a', event_id=1),
        EpgEvent(start=origin + 3600, stop=origin + 7200, title='Midday', channel_uuid='a', event_id=2,
                 serieslink_uri='crid://series', description='A long chat.'),
        EpgEvent(start=origin - 600, stop=origin + 7200, title='Bravo Show', channel_uuid='b', event_id=3),
    ]
    backend = _Backend(events)
    monkeypatch.setattr(guide_view, 'create_backend', lambda server: backend)
    host = _Host([alpha, bravo, charlie, hidden], [ChannelTag(uuid='news', name='News')], backend)

    window = guide_view.GuidePane(host)
    grid = window.grid
    try:
        window.show_channel(alpha)
        assert _wait(app, lambda: origin in grid.data.loaded)
        first = backend.queries[0]
        assert (first.ends_after, first.starts_before) == (origin, origin + SPAN_SECONDS)
        # Disabled channels stay out, as in the channel list.
        assert [channel.name for channel in grid.channels] == ['Alpha', 'Bravo', 'Charlie']
        assert grid.current_event().title == 'Morning'
        assert window.title_label.text() == 'Morning'
        assert window.timing_label.text().startswith('On now')
        assert window.tag_combo.isVisibleTo(window)
        assert window.tag_combo.itemText(1) == 'News (1)'
        assert grid.accessibleName().startswith('Morning, Alpha, On now')
        grid.grab()

        _key(grid, Qt.Key.Key_Right)
        assert grid.current_event().title == 'Midday'
        assert window.description_text.toPlainText() == 'A long chat.'
        assert window.series_btn.isEnabled()
        _key(grid, Qt.Key.Key_Down)
        assert grid.current_channel().name == 'Bravo'
        assert grid.current_event().title == 'Bravo Show'
        _key(grid, Qt.Key.Key_Down)
        assert grid.current_event() is None
        assert window.title_label.text() == 'No program information'
        assert not window.record_btn.isEnabled()
        _key(grid, Qt.Key.Key_Up)
        _key(grid, Qt.Key.Key_Up)
        # Up and down keep the time of the programme left behind.
        assert grid.current_event().title == 'Midday'

        _key(grid, Qt.Key.Key_R, modifiers=Qt.KeyboardModifier.ControlModifier)
        assert backend.calls == [('create', 2)]
        assert window.record_btn.text() == '&Cancel Recording'
        assert host.refreshed == 1
        assert 'Recording scheduled' in window.timing_label.text()

        entry = DvrEntry(uuid='dvr-2', title='Midday', channel_name='Alpha', start=origin + 3600,
                         duration=3600, sched_status='scheduled', raw={'broadcast': 2})
        window.recordings_changed([entry])
        assert window.record_btn.text() == '&Cancel Recording'
        _key(grid, Qt.Key.Key_R, modifiers=Qt.KeyboardModifier.ControlModifier)
        assert backend.calls[-1] == ('cancel', 'dvr-2')
        assert window.record_btn.text() == 'Re&cord'

        window.series_btn.click()
        assert backend.calls[-1] == ('series', 2)

        _key(grid, Qt.Key.Key_Return)
        assert host.played == [alpha]
        grid.grab()

        window.find_box.setText('char')
        assert [channel.name for channel in grid.channels] == ['Charlie']
        # No channel is called that; the programmes found may be on any of them.
        window.find_box.setText('zzz')
        assert len(grid.channels) == 3
        window.find_box.clear()
        assert len(grid.channels) == 3

        grid.setFocus()
        _key(grid, Qt.Key.Key_B, 'b')
        assert grid.current_channel().name == 'Bravo'
        _key(grid, Qt.Key.Key_Home)
        assert grid.current_event().title == 'Bravo Show'

        window.tag_combo.setCurrentIndex(1)
        assert [channel.name for channel in grid.channels] == ['Charlie']

        window.close()
    finally:
        window.shutdown()
        window.deleteLater()
        app.processEvents()


def test_guide_window_reports_a_failed_read_until_reload(monkeypatch):
    app = _app()
    import tvhplayer.guide_view as guide_view
    from tvhplayer.core.models import Channel

    class _Broken(_Backend):
        def query_epg(self, query):
            raise RuntimeError('server said no')

    backend = _Broken([])
    monkeypatch.setattr(guide_view, 'create_backend', lambda server: backend)
    host = _Host([Channel(uuid='a', name='Alpha', number=1)], [], backend)
    window = guide_view.GuidePane(host)
    try:
        window.show_channel(None)
        assert _wait(app, lambda: window._error)
        assert 'server said no' in window.status_label.text()
        assert 'server said no' in host.statusbar.messages[-1]
        window.grid.grab()

        backend.events = []
        monkeypatch.setattr(guide_view, 'create_backend', lambda server: _Backend([]))
        window.reload()
        assert not window._error
        assert _wait(app, lambda: window.grid.data.loaded)
        assert window.title_label.text() == 'No program information'
    finally:
        window.shutdown()
        window.deleteLater()
        app.processEvents()


def test_long_description_is_scrollable_without_refresh_jumping(monkeypatch):
    """Keep every line available and do not reset a user's reading position."""
    app = _app()
    import tvhplayer.guide_view as guide_view
    from tvhplayer.core.models import Channel, EpgEvent

    now = int(time.time())
    channel = Channel(uuid='earth', name='Earth HD', number=17)
    long_description = 'Documentary exploring wildlife across the Arctic. ' * 70
    event = EpgEvent(
        start=now - 120, stop=now + 3600, title='Arctic wildlife',
        channel_uuid='earth', event_id=42, description=long_description,
    )
    backend = _Backend([event])
    monkeypatch.setattr(guide_view, 'create_backend', lambda server: backend)
    window = guide_view.GuidePane(_Host([channel], [], backend))
    try:
        window.show()
        window.show_channel(channel)
        assert _wait(app, lambda: window.description_text.toPlainText() == long_description)
        assert window.description_text.isReadOnly()
        scrollbar = window.description_text.verticalScrollBar()
        assert scrollbar.maximum() > 0
        scrollbar.setValue(scrollbar.maximum())
        bottom = scrollbar.value()
        window._on_tick()
        assert window.description_text.toPlainText() == long_description
        assert scrollbar.value() == bottom
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()


class _Searchable(_Backend):
    """Answers searches as the server does, by title and people, and can be held up."""

    def __init__(self, events):
        super().__init__(events)
        import threading

        self.gate = threading.Event()
        self.gate.set()
        self.fail = False

    def query_epg(self, query):
        import re

        if query.fulltext is None and query.content_type is None and query.limit != 201:
            return super().query_epg(query)
        self.queries.append(query)
        self.gate.wait(5)
        if self.fail:
            raise OSError('down')
        return [event for event in self.events
                if (not query.title or re.search(query.title, f'{event.title} {event.description}', re.I))
                and event.stop > query.ends_after
                and (query.starts_before is None or event.start < query.starts_before)][:query.limit]

    def searches(self):
        return [query for query in self.queries if query.limit == 201]


def _search_window(monkeypatch, events, tags=()):
    import tvhplayer.guide_view as guide_view
    from tvhplayer.core.models import Channel

    backend = _Searchable(events)
    monkeypatch.setattr(guide_view, 'create_backend', lambda server: backend)
    channels = [Channel(uuid='a', name='Alpha', number=1), Channel(uuid='b', name='Bravo', number=2),
                Channel(uuid='off', name='Disabled', number=4, enabled=False)]
    window = guide_view.GuidePane(_Host(channels, list(tags), backend))
    return window, backend


def _titles(window):
    return [event.title for _channel, event in window.results.results]


@pytest.mark.servers
def test_programmes_are_found_and_shown_in_the_guide(monkeypatch):
    app = _app()
    from tvhplayer.core.guide_grid import slot_start
    from tvhplayer.core.models import EpgEvent

    origin = slot_start(int(time.time()))
    events = [
        EpgEvent(start=origin, stop=origin + 3600, title='News', channel_uuid='a', event_id=1),
        EpgEvent(start=origin + 90000, stop=origin + 93600, title='Who? (Live)', channel_uuid='b', event_id=2),
        EpgEvent(start=origin + 7200, stop=origin + 9000, title='Quiz', description='With Who? (Live) fans',
                 channel_uuid='a', event_id=3),
        EpgEvent(start=origin, stop=origin + 3600, title='Who? (Live)', channel_uuid='off', event_id=4),
    ]
    window, backend = _search_window(monkeypatch, events)
    try:
        window.show_channel()
        assert not window.results_panel.isVisibleTo(window)
        window.find_box.setText('who? (live)')
        assert _wait(app, lambda: window.results.results)
        # Soonest first; nothing from a channel that is not shown.
        assert _titles(window) == ['Quiz', 'Who? (Live)']
        assert window.results_label.text() == '2 programs'
        window.results_list.setCurrentIndex(window.results.index(1))
        assert window.grid.current_channel().name == 'Bravo'
        assert _wait(app, lambda: window.grid.current_event() is not None)
        assert window.title_label.text() == 'Who? (Live)' and window.record_btn.isEnabled()
        # A result on a channel the text had filtered out brings the channels back.
        window.find_box.setText('alpha')
        assert [channel.name for channel in window.grid.channels] == ['Alpha']
        window.find_box.clear()
        assert not window.results_panel.isVisibleTo(window) and len(window.grid.channels) == 2
    finally:
        window.shutdown()
        window.close()


@pytest.mark.servers
def test_searching_by_time_type_and_group(monkeypatch):
    app = _app()
    from tvhplayer.core.guide_grid import TOMORROW, local_midnight
    from tvhplayer.core.models import ChannelTag

    window, backend = _search_window(monkeypatch, [], [ChannelTag(uuid='uk', name='UK', raw={})])
    try:
        window.show_channel()
        window.type_combo.setCurrentIndex(window.type_combo.findText('Sport'))
        assert _wait(app, lambda: window.results_label.text() == 'No programs found.')
        query = backend.searches()[-1]
        assert (query.title, query.fulltext, query.content_type, query.starts_before) == (None, None, 0x40, None)
        window.when_combo.setCurrentIndex(window.when_combo.findData(TOMORROW))
        assert _wait(app, lambda: len(backend.searches()) == 2)
        assert backend.searches()[-1].ends_after == local_midnight(local_midnight(int(time.time())) + 26 * 3600)
        index = window.tag_combo.findData('uk')
        if index >= 0:
            window.tag_combo.setCurrentIndex(index)
            assert _wait(app, lambda: len(backend.searches()) == 3)
            assert backend.searches()[-1].channel_tag.uuid == 'uk'
    finally:
        window.shutdown()
        window.close()


@pytest.mark.alone
@pytest.mark.servers
def test_a_late_answer_and_a_failure(monkeypatch):
    app = _app()
    from tvhplayer.core.models import EpgEvent

    now = int(time.time())
    events = [EpgEvent(start=now, stop=now + 3600, title=title, channel_uuid='a', event_id=at)
              for at, title in enumerate(('First', 'Second'))]
    window, backend = _search_window(monkeypatch, events)
    try:
        window.show_channel()
        assert _wait(app, lambda: window.grid.data.loaded)
        backend.gate.clear()
        window.find_box.setText('first')
        assert _wait(app, lambda: len(backend.searches()) == 1)
        assert window.results_label.text() == 'Searching…'
        window.find_box.setText('second')
        backend.gate.set()
        assert _wait(app, lambda: window.results.results)
        assert _titles(window) == ['Second']
        backend.fail = True
        window.find_box.setText('first')
        assert _wait(app, lambda: 'Could not search' in window.results_label.text())
        assert _titles(window) == []
        # Closed while the server answers.
        backend.fail = False
        backend.gate.clear()
        window.find_box.setText('second')
        assert _wait(app, lambda: len(backend.searches()) == 4)
        begun = time.monotonic()
        window.shutdown()
        assert time.monotonic() - begun < 0.2
        backend.gate.set()
        _wait(app, lambda: False, 0.2)
        assert _titles(window) == []
    finally:
        backend.gate.set()
        window.close()


def test_new_programmes_keep_the_place_in_the_guide(monkeypatch):
    app = _app()
    window, backend = _search_window(monkeypatch, [])
    try:
        window.show_channel()
        grid = window.grid
        grid.focus_channel(grid.channels[1], grid.origin + 86400)
        start, _end = grid.visible_span()
        assert _wait(app, lambda: grid.data.loaded)
        read = len(backend.queries)
        window.programmes_changed()
        assert grid.current_channel().name == 'Bravo' and grid.visible_span()[0] == start
        assert _wait(app, lambda: len(backend.queries) > read)
    finally:
        window.shutdown()
        window.close()
