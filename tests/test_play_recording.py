"""Playing a finished recording: the bar, the way there and back, and answers that come too late."""

import time
from types import SimpleNamespace

import pytest
from test_pyqt6_ui import _make_player, _settle

from tvhplayer.core.models import DvrEntry
from tvhplayer.core.player import Position, Timeshift

BAR = ('back_btn', 'forward_btn', 'seek_slider', 'speed_btn', 'live_btn', 'prev_btn', 'record_btn', 'tracks_btn')


@pytest.fixture
def world(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    calls, now = [], int(time.time())
    window.current_server = lambda: {'name': 'tv', 'url': 'http://tv'}
    window._server_requests_ready = lambda: True
    window._dvr_entries = [
        DvrEntry(uuid='film', title='Film', channel_name='City', start=now - 86400, duration=2700, status='Completed OK'),
        DvrEntry(uuid='bad', title='Bad', channel_name='City', start=now - 95000, duration=2700, status='Missed', error='x')]
    monkeypatch.setattr(window, 'call_server', lambda request, done, _server=None: calls.append((request, done)))
    window.resize(1180, 680)
    window.show()
    window.show_dvr_status()
    calls.clear()
    _settle(app)
    player.urls = []
    monkeypatch.setattr(player, 'play', lambda url, headers=None: player.urls.append(url))
    yield SimpleNamespace(app=app, ui=ui, window=window, player=player, calls=calls, pane=window.recordings_pane)
    window.close()
    app.processEvents()


def _start(world):
    row = next(row for row in world.pane.model.rows if row.title == 'Film')
    world.window.play_recording(row)
    request, done = world.calls.pop()
    assert request(SimpleNamespace(recording_url=lambda entry: f'http://tv/dvrfile/{entry.uuid}')) == 'http://tv/dvrfile/film'
    done('http://tv/dvrfile/film', None)
    world.player.recorded = Position(False, 754.0, 2700.0)
    world.player._playing = True
    world.window._on_playback_started()
    return row


def _shown(bar):
    return [name for name in BAR if getattr(bar, name).isVisibleTo(bar)]


def test_a_recording_plays_with_its_own_controls(world):
    window, bar = world.window, world.window.controls_bar
    for title, on in (('Film', True), ('Bad', False)):
        place = next(n for n, row in enumerate(world.pane.model.rows) if row.title == title)
        world.pane.list.setCurrentIndex(world.pane.model.index(place))
        assert world.pane.play_btn.isVisibleTo(world.pane) is on
    _start(world)
    assert world.player.urls == ['http://tv/dvrfile/film']
    assert _shown(bar) == ['back_btn', 'forward_btn', 'seek_slider', 'speed_btn', 'tracks_btn']
    assert (bar.start_label.text(), bar.end_label.text()) == ('12:34', '45:00')
    assert (bar.seek_slider.value(), bar.seek_slider.maximum()) == (754, 2700)
    title = window.player_toolbar.now.accessibleName()
    assert title.startswith('Film · City · Yesterday') and window.windowTitle() == 'Film – TVHplayer'
    assert not window._quality_timer.isActive()

    bar.play_btn.click()
    assert world.player.recorded.paused and bar.play_btn.accessibleName() == 'Resume'
    bar.play_btn.click()
    assert not world.player.recorded.paused
    bar.back_btn.click()
    assert world.player.recorded.seconds == 744
    assert bar.forward_btn.accessibleName() == 'Forward 30 seconds'
    bar.forward_btn.click()
    assert world.player.recorded.seconds == 774
    bar.seek_slider.setValue(100)
    assert world.player.recorded.seconds == 100
    # Neither before its start nor quite to its end.
    window.seek_recording(-50)
    assert world.player.recorded.seconds == 0
    window.seek_recording(99999)
    assert world.player.recorded.seconds == 2699
    bar.speed_menu.actions()[3].trigger()
    assert world.player.speed == 2.0 and bar.speed_btn.text() == '2×'
    # The player cannot say for a moment: the bar stays.
    world.player.recorded = None
    window._sync_timeshift()
    assert bar.seek_slider.isVisibleTo(bar)


@pytest.mark.servers
def test_a_channel_after_a_recording_has_its_own_controls_again(world):
    window, bar = world.window, world.window.controls_bar
    _start(world)
    bar.speed_menu.actions()[3].trigger()
    channel = world.ui.Channel(uuid='a', name='Alpha', number=1)
    window._channels, window._channels_server = [channel], 'server'
    window.play_channel_by_data(channel)
    assert window._recording_on is None and not bar.seek_slider.isVisibleTo(bar)
    assert window.player_toolbar.now.name == 'Alpha'
    world.player.timeshift_state = Timeshift(False, 0.0, 60.0)
    window._on_playback_started()
    window._sync_timeshift()
    shown = _shown(bar)
    assert 'speed_btn' not in shown and {'live_btn', 'prev_btn', 'record_btn', 'seek_slider'} <= set(shown)
    assert bar.forward_btn.accessibleName() == 'Forward 10 seconds'
    window.stop_playback()
    _start(world)
    assert bar.speed_btn.text() == '1×'


def test_the_end_of_a_recording_stops_it(world):
    window = world.window
    _start(world)
    # The end of what played before it comes late, and is not its own.
    window._on_playback_stopped()
    assert window._recording_on is not None
    world.player._playing = False
    window._on_playback_stopped()
    assert window._recording_on is None and not window._playback_active
    assert window.status_label.text() == 'Film has ended'
    assert not window.controls_bar.seek_slider.isVisibleTo(window.controls_bar)


def test_an_address_that_comes_late_or_not_at_all(world):
    window = world.window
    row = world.pane.model.rows[0]
    window.play_recording(row)
    _request, done = world.calls.pop()
    window.stop_playback()
    done('http://tv/dvrfile/film', None)
    assert world.player.urls == [] and not window._awaiting_playback
    window.play_recording(row)
    _request, done = world.calls.pop()
    done(None, OSError('gone'))
    assert world.player.urls == [] and window._recording_on is None and not window._awaiting_playback
    # Pressed twice, the last one counts.
    window.play_recording(row)
    window.play_recording(row)
    first, second = world.calls
    first[1]('one', None)
    second[1]('two', None)
    assert world.player.urls == ['two']


def test_the_line_of_a_channel_is_its_program(world):
    bar, now = world.window.controls_bar, 1_800_000_000
    bar.set_playing(True)
    bar.set_program((now - 1200, now + 1500))
    bar.set_timeshift((False, 100, 600), now=now)
    clock = lambda when: time.strftime('%H:%M', time.localtime(when))
    assert (bar.start_label.text(), bar.end_label.text()) == (clock(now - 1200), clock(now + 1500))
    assert (bar.seek_slider.maximum(), bar.seek_slider.value()) == (2700, 1100)
    assert bar.seek_slider._ready == (600, 1200)
    asked = []
    bar.seek_requested.connect(asked.append)
    bar.seek_slider.setValue(0)
    bar.seek_slider.setValue(2700)
    bar.seek_slider.setValue(1000)
    # As far back as is buffered, live, and between them.
    assert asked == [600, 0, 200]
    # A program that is over no longer sets the line.
    bar.set_timeshift((False, 0, 600), now=now + 1600)
    assert bar.end_label.text() == clock(now + 1600)


def test_from_a_recording_back_to_the_channel_watched_last(world, monkeypatch):
    window, bar = world.window, world.window.controls_bar
    window.config['last_channel'] = {'server': 'tv', 'key': 'city', 'name': 'City'}
    _start(world)
    assert bar.back_live_btn.isVisibleTo(bar) and not bar.live_btn.isVisibleTo(bar)
    asked = []
    monkeypatch.setattr(window, 'watch_on', lambda *channel: asked.append(channel))
    bar.back_live_btn.click()
    assert asked == [('tv', 'city', 'City')]
    assert window.player_toolbar.sidebar_btn.accessibleName() == 'Recordings sidebar'
    window.show_view(world.ui.VIEW_CHANNELS)
    assert window.player_toolbar.sidebar_btn.accessibleName() == 'Channel sidebar'


@pytest.mark.servers
def test_the_corner_of_the_guide_names_the_recording_and_leads_back_to_it(world):
    window = world.window
    _start(world)
    assert not window.controls_bar.back_live_btn.isVisibleTo(window.controls_bar)
    window._guide_pane()
    window.show_view(world.ui.VIEW_GUIDE)
    window._sync_toolbar()
    assert window.mini_player.name.text() == 'Film'
    window.mini_player.open_btn.click()
    assert window._view == world.ui.VIEW_RECORDINGS
    window.show_view(world.ui.VIEW_GUIDE)
    window.mini_player.detach_btn.click()
    assert window.detached is not None and window.player_container.window() is window.detached
