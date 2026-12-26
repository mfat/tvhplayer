"""Reminders: when they are told, where they are kept, and what a click on one does."""

import time
from types import SimpleNamespace

import pytest

from tests.test_direct_window import tv  # noqa: F401
from tests.test_start_screen import _entry, _watched, server  # noqa: F401
from tvhplayer import reminders as reminders_module
from tvhplayer.core.channel_info import NowNext, channel_key
from tvhplayer.core.models import EpgEvent
from tvhplayer.core.reminders import Reminder, clean_reminders, due, follow_guide, words

NOW = 1_800_000_000


def _item(start, stop=0, title='Match', source='tv'):
    return Reminder(source, 'sport', 'Sport', title, start, stop)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    sent = []
    monkeypatch.setattr(reminders_module, 'notify', lambda title, text, tray=None: sent.append((title, text)))
    return sent


def test_when_they_are_told():
    soon, begun, later, over, past = (_item(NOW + 50), _item(NOW - 100, NOW + 900), _item(NOW + 61),
                                      _item(NOW - 600, NOW - 1), _item(NOW - 2000))
    assert due([soon, begun, later, over, past], NOW) == ([soon, begun], [later])
    assert words(soon, NOW) == 'Match starts in a minute on Sport' and words(begun, NOW) == 'Match is on now on Sport'


def test_they_move_with_the_guide():
    item, other = _item(NOW + 3600, NOW + 7200), _item(NOW + 3600, source='else')
    later = {'sport': NowNext(None, EpgEvent(start=NOW + 4500, stop=NOW + 8000, title='Match'))}
    moved = follow_guide([item, other], 'tv', later, NOW)
    assert (moved[0].start, moved[0].stop) == (NOW + 4500, NOW + 8000) and moved[1] == other
    far = {'sport': NowNext(None, EpgEvent(start=NOW + 90000, stop=NOW + 95000, title='Match'))}
    assert follow_guide([item], 'tv', far, NOW) == [item] and follow_guide([item], 'tv', {}, NOW) == [item]


def test_what_was_changed_by_hand_in_the_settings():
    good = {'source': 'a', 'channel': 'b', 'name': 'B', 'title': 'T', 'start': 5, 'stop': 9}
    assert clean_reminders([good, dict(good, start='x'), dict(good, title=''), 7, dict(good, stop=True)]) == [good]
    assert clean_reminders('no') == [] and len(clean_reminders([dict(good, start=n) for n in range(300)])) == 100


def test_the_button_on_the_start_screen(server):  # noqa: F811
    _watched(server, 'news')
    row = next(row for row, show, remind in server.screen._rows if remind and show.title == 'New Film')
    assert row.remind_btn.text() == 'Remind Me' and row.remind_btn.accessibleName() == 'Remind me about New Film'
    row.remind_btn.click()
    row = next(row for row, show, _remind in server.screen._rows if show.title == 'New Film')
    assert row.remind_btn.text() == 'Reminder On' and row.remind_btn.isChecked()
    saved, = server.window.config['reminders']
    assert (saved['source'], saved['channel'], saved['title']) == ('tv', 'film', 'New Film') and server.played == []
    row.remind_btn.click()
    assert server.window.config['reminders'] == []


def test_it_is_told_once_and_a_click_plays_it(server, quiet, monkeypatch):  # noqa: F811
    window, now = server.window, int(time.time())
    monkeypatch.setattr(reminders_module.QApplication, 'activeWindow', lambda: None)
    window.reminders.toggle('tv', 'film', 'Film', 'New Film', now + 30, now + 2000)
    assert window.reminder_notice.isVisible() and window.reminder_notice.text() == 'New Film starts in a minute on Film'
    assert quiet == [('New Film', 'New Film starts in a minute on Film')] and window.config['reminders'] == []
    window.reminders.look()
    assert len(quiet) == 1
    window.reminder_notice.click()
    assert [channel.name for channel in server.played] == ['Film'] and not window.reminder_notice.isVisible()


def test_no_notification_while_the_window_is_in_use(server, quiet, monkeypatch):  # noqa: F811
    monkeypatch.setattr(reminders_module.QApplication, 'activeWindow', lambda: server.window)
    now = int(time.time())
    server.window.reminders.toggle('tv', 'film', 'Film', 'New Film', now + 30, now + 2000)
    assert quiet == [] and server.window.reminder_notice.isVisible()


def test_one_that_is_over_goes_away_by_itself(server, monkeypatch):  # noqa: F811
    window, now = server.window, time.time()
    window.reminders.toggle('tv', 'film', 'Film', 'New Film', int(now) + 30, int(now) + 100)
    monkeypatch.setattr(reminders_module.time, 'time', lambda: now + 200)
    window.reminders.look()
    assert window.reminders.told == [] and not window.reminder_notice.isVisible()


def test_a_channel_of_another_source(server):  # noqa: F811
    window = server.window
    window.watch_on('gone', 'x', 'Old One')
    assert window.status_label.text() == 'The source of Old One is no longer among your TV sources.'
    window.watch_on('tv', 'gone', 'Old One')
    assert window.status_label.text() == 'Old One is no longer in the channel list.' and server.played == []
    # Asked for, and then another source was opened by hand.
    window._watch_on_load = 'other', 'film', 'Film'
    window._watch_loaded()
    assert server.played == [] and window._watch_on_load is None


def test_a_channel_of_a_playlist_that_is_not_shown(tv, monkeypatch):  # noqa: F811
    from tvhplayer.core.playlist_source import PlaylistSource
    tv.add(guide=False)
    source, key = tv.window._channels_server, channel_key(tv.channel(2))
    tv.window.open_direct_playlist(PlaylistSource('Other', str(tv.file), 'direct'))
    tv.settle()
    played = []
    monkeypatch.setattr(tv.window, 'play_channel_by_data', lambda channel: played.append(channel.name))
    tv.window.watch_on(source, key, 'TV C')
    tv.until(lambda: played, 'the channel')
    assert played == ['TV C'] and tv.window._channels_server == source
