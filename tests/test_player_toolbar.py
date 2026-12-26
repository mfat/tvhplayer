"""The row over the player: what is on, messages, the sidebar's button and the quality meter."""

import time
from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from test_pyqt6_ui import _make_player, _settle

from tvhplayer.core.channel_info import NowNext, channel_key
from tvhplayer.core.models import EpgEvent, InputStatus, SubscriptionStatus
from tvhplayer.core.stream_quality import SLOW_SECONDS, StreamStats, StreamWatch, parse_stats, server_quality, tuner_quality


def test_the_players_answer_may_miss_anything():
    assert parse_stats('525000\n3.1\n2\n1\nno') == StreamStats(525000, 3.1, 3, False)
    assert parse_stats('\n\n\n\n') == parse_stats('') == parse_stats(None) == StreamStats()
    assert parse_stats('10\nnan?\n\n4\nyes') == StreamStats(10, None, 4, True)


def test_a_stream_is_slow_only_after_the_picture_had_to_wait():
    watch = StreamWatch()
    assert watch.judge(StreamStats(), 0) is None
    # Little data and a short buffer are normal for a radio channel.
    quality = watch.judge(StreamStats(16000, 0.2, 0), 1)
    assert not quality.weak and quality.bars == 4 and quality.text == '0.1 Mb/s' and not quality.advice
    quality = watch.judge(StreamStats(16000, 0.0, 0, True), 3)
    assert quality.weak and quality.title == 'Slow stream' and quality.bars == 1 and quality.advice
    assert watch.judge(StreamStats(16000, 1.0, 0), 3 + SLOW_SECONDS - 1).weak
    assert not watch.judge(StreamStats(16000, 1.0, 0), 3 + SLOW_SECONDS).weak


def _tuner(**values):
    return InputStatus(name='Sony CXD2880 #0', stream='490MHz in Berlin', **values)


def test_a_tuners_reading_becomes_words():
    good = tuner_quality(_tuner(signal=53740, signal_scale=1, snr=24100, snr_scale=2, bps=9))
    assert (good.title, good.text, good.bars, good.weak) == ('Good signal', '82%', 4, False)
    assert good.rows == (('Strength', '82% · Good'), ('Quality', '24.1 dB · Good'), ('Tuner', 'Sony CXD2880 #0'))
    weak = tuner_quality(_tuner(signal=20000, signal_scale=1, snr=5000, snr_scale=2, bps=9))
    assert weak.weak and weak.bars == 1 and 'antenna' in weak.advice
    assert tuner_quality(_tuner(signal=0, signal_scale=1, snr=0, snr_scale=2)).title == 'No signal'
    # IPTV has no reading, and a channel nobody watches no tuner.
    assert tuner_quality(_tuner()) is None and tuner_quality(None) is None
    backend = SimpleNamespace(get_subscriptions=lambda: [], get_inputs=lambda: pytest.fail('not needed'))
    assert server_quality(backend, 'News') is None


def _window(monkeypatch, tmp_path):
    app, ui, window, player = _make_player(monkeypatch, tmp_path)
    channel = ui.Channel(uuid='a', name='City News', number=1)
    other = ui.Channel(uuid='b', name='Sports', number=2)
    window._channels, window._channels_server, window._playback_server = [channel, other], 'server', 'server'
    window._fill_channel_rows()
    window.show()
    _settle(app)
    return app, ui, window, player, channel, other


def _play(window, channel):
    window._play_generation += 1
    window._playback_channel, window._playback_active = channel, True
    window._mark_playing_channel()


def test_the_title_says_what_is_on_and_until_when(monkeypatch, tmp_path):
    app, _ui, window, _player, channel, _other = _window(monkeypatch, tmp_path)
    try:
        now, bar = int(time.time()), window.player_toolbar.now
        assert bar.accessibleName() == 'Nothing playing'
        _play(window, channel)
        assert bar.accessibleName() == 'City News'
        stop = now + 900
        window._now_next = {channel_key(channel): NowNext(EpgEvent(start=now - 9, stop=stop, title='Evening Report'), None)}
        window._update_programme_cells()
        words = f"City News · Evening Report · until {time.strftime('%H:%M', time.localtime(stop))}"
        assert bar.accessibleName() == words
        # Another source is listed: its programmes are not those of the channel on.
        window._now_next, window._channels_server = {}, 'other'
        window._update_programme_cells()
        assert bar.accessibleName() == words
        window._playing_event = channel_key(channel), EpgEvent(start=now - 99, stop=now - 1, title='Over')
        window._sync_toolbar()
        assert bar.accessibleName() == 'City News'
        window._playback_active, window._playback_channel = False, None
        window._mark_playing_channel()
        assert bar.accessibleName() == 'Nothing playing' and not window._quality_timer.isActive()
    finally:
        window.close()
        app.processEvents()


def test_a_message_takes_the_place_of_the_title_for_a_while(monkeypatch, tmp_path):
    app, _ui, window, *_ = _window(monkeypatch, tmp_path)
    try:
        bar = window.player_toolbar
        bar._message_over()
        assert bar.now.isVisible() and not bar.status_label.isVisible()
        window.statusbar.showMessage('Muted')
        assert bar.status_label.isVisible() and bar.status_label.text() == 'Muted' and not bar.now.isVisible()
        assert bar._message_timer.isActive() and not window.statusbar.isVisible()
        width = window.minimumSizeHint().width()
        window.statusbar.showMessage('A long message ' * 40)
        _settle(app)
        assert window.minimumSizeHint().width() == width
        bar._message_timer.timeout.emit()
        assert bar.now.isVisible() and not bar.status_label.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_the_sidebar_hides_and_stays_hidden(monkeypatch, tmp_path):
    app, _ui, window, _player, channel, _other = _window(monkeypatch, tmp_path)
    window.player_toolbar.sidebar_btn.click()
    assert not window.left_pane.isVisible() and not window.view_rail.isVisible()
    window.toggle_fullscreen()
    assert not window.player_toolbar.isVisible()
    window.toggle_fullscreen()
    assert window.player_toolbar.isVisible() and not window.left_pane.isVisible()
    window.close()
    app.processEvents()
    app, _ui, window, _player, channel, _other = _window(monkeypatch, tmp_path)
    try:
        assert not window.left_pane.isVisible() and not window.player_toolbar.sidebar_btn.isChecked()
        # What is looked for in the list brings it back.
        window._focus_search()
        assert window.left_pane.isVisible() and window.search_box.isVisible()
        window.player_toolbar.sidebar_btn.click()
        window.show_channel_in_list(channel)
        assert window.left_pane.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_the_meter_follows_one_stream_and_drops_late_answers(monkeypatch, tmp_path):
    app, _ui, window, player, channel, other = _window(monkeypatch, tmp_path)
    try:
        requests, calls = [], []
        player.stream_stats = lambda: requests.append(Future()) or requests[-1]
        monkeypatch.setattr(window, '_server_requests_ready', lambda: True)
        monkeypatch.setattr(window, 'call_server', lambda request, done, _server=None: calls.append(done) or object())
        meter = window.player_toolbar.meter
        _play(window, channel)
        assert window._quality_timer.isActive() and meter.isHidden()
        window._read_quality()
        window._read_quality()
        # An unanswered question is not asked again at every tick.
        assert len(requests) == 1 and len(calls) == 1
        requests[0].set_result('525000\n3.1\n0\n0\nno')
        window._read_quality()
        assert meter.isVisible() and meter.quality.text == '4.2 Mb/s' and len(requests) == 2
        late_stats, late_tuner = requests[-1], calls[-1]
        _play(window, other)
        assert meter.isHidden()
        late_stats.set_result('1\n1\n0\n0\nyes')
        late_tuner(tuner_quality(_tuner(signal=1, signal_scale=1, snr=1, snr_scale=1)), None)
        window._read_quality()
        assert meter.isHidden() and window._tuner_quality is None
        # The tuner's own reading comes first once there is one.
        calls[-1](tuner_quality(_tuner(signal=53740, signal_scale=1, snr=24100, snr_scale=2, bps=9)), None)
        requests[-1].set_result('525000\n3.1\n0\n0\nno')
        window._read_quality()
        assert meter.quality.title == 'Good signal'
        meter.click()
        assert meter.popup.isVisible() and 'Sony' in meter.popup.accessibleDescription()
        window._playback_active, window._playback_channel = False, None
        window._mark_playing_channel()
        assert meter.isHidden() and not meter.popup.isVisible() and not window._quality_timer.isActive()
    finally:
        window.close()
        app.processEvents()


def test_a_server_that_does_not_tell_is_left_alone(monkeypatch, tmp_path):
    app, _ui, window, player, channel, _other = _window(monkeypatch, tmp_path)
    try:
        calls = []
        player.stream_stats = lambda: (_ for _ in ()).throw(RuntimeError('closing'))
        monkeypatch.setattr(window, '_server_requests_ready', lambda: True)
        monkeypatch.setattr(window, 'call_server', lambda request, done, _server=None: calls.append(done) or object())
        _play(window, channel)
        window._read_quality()
        calls[0](None, PermissionError('no admin rights'))
        window._tuner_asked = time.monotonic() - 60
        window._read_quality()
        assert len(calls) == 1 and window.player_toolbar.meter.isHidden()
    finally:
        window.close()
        app.processEvents()
