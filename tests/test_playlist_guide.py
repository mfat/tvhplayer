"""The TV guide of a playlist on its page in TV Sources: how many channels have none, and what is done about it."""

import threading
import time

import pytest

from tests.test_direct_window import Window, manager, remote, second  # noqa: F401 - a fixture
from tests.test_online_guide import UK, Sites
from tvhplayer import playlist_guide


@pytest.fixture
def tv(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    yield tv
    tv.close()
    assert not tv.server_calls


@pytest.fixture
def guides(tv, monkeypatch):
    """The window with the channels without a guide, without waiting for someone to close it."""
    opened = []

    def use(dialog):
        opened.append(dialog)
        dialog.show()
        return dialog.DialogCode.Rejected

    monkeypatch.setattr(playlist_guide.PlaylistGuideDialog, 'exec', use)
    monkeypatch.setattr(playlist_guide.PlaylistGuideDialog, 'deleteLater', lambda _dialog: None)
    yield opened
    for dialog in opened:
        dialog.done(0)


def missing(dialog):
    return [channel.name for channel in dialog.model.channels]


def test_the_line_says_how_many_have_no_guide_and_offers_to_find_them(tv, manager, guides):
    tv.add()
    page = manager().direct_page
    # The guide has a, b and c; the playlist has A to E.
    tv.until(lambda: page.guide_row.description.text() == '2 of 5 channels have no program guide', 'the line')
    assert page.guide_btn.text() == 'Find &Guides…'
    page.guide_btn.click()
    [dialog] = guides
    tv.until(lambda: missing(dialog) == ['TV D', 'TV E'], 'the channels')
    assert dialog.count_label.text() == '2 of 5 channels have no program guide.'
    assert 'find free guides above' in dialog.status_label.text()
    dialog.show_combo.setCurrentIndex(dialog.ALL)
    assert len(missing(dialog)) == 5
    dialog.filter_edit.setText('d')
    tv.until(lambda: missing(dialog) == ['TV D'], 'the search')
    dialog.filter_edit.clear()
    dialog.show_combo.setCurrentIndex(dialog.MISSING)
    tv.until(lambda: missing(dialog) == ['TV D', 'TV E'], 'the channels again')

    # One is chosen by hand.
    def pick(chooser):
        assert chooser.channel.name == 'TV D' and not chooser.own_btn.isEnabled()
        tv.until(lambda: chooser.list.count() == 3, 'the stations')
        chooser._save_station(chooser.list.item(0))

    playlist_guide.ChooseStationDialog.exec, real = pick, playlist_guide.ChooseStationDialog.exec
    try:
        dialog._choose()
        tv.until(lambda: missing(dialog) == ['TV E'], 'one less')
    finally:
        playlist_guide.ChooseStationDialog.exec = real
    assert dialog.count_label.text() == '1 of 5 channels has no program guide.'
    # As when the window is closed.
    page._read_guide()
    tv.until(lambda: page.guide_row.description.text().startswith('1 of 5'), 'the line')
    # The channel list knows at once.
    tv.until(lambda: tv.features.assigned(), 'the choice in the main window')


def test_free_guides_are_found_for_a_playlist_that_is_not_watched(tv, manager, guides, monkeypatch):
    sites = Sites(monkeypatch)
    sites.now = tv.now
    tv.add(guide=False)
    path = tv.folder / 'UK.m3u'
    path.write_text('#EXTM3U\n' + ''.join(f'#EXTINF:-1 group-title="UK",{name}\nhttps://o.invalid/{n}\n'
                                          for n, (name, _on) in enumerate(UK)))
    from tvhplayer.core.playlist_source import PlaylistSource
    source = PlaylistSource('UK', str(path), 'direct')
    tv.window.open_direct_playlist(source)
    tv.settle()
    tv.window.server_combo.setCurrentIndex(0)
    tv.settle()
    dialog = manager()
    dialog.server_list.setCurrentRow(1)
    page = dialog.direct_page
    tv.until(lambda: page.guide_row.description.text() == '4 of 4 channels have no program guide', 'the line')
    assert not sites.asked
    page.guide_btn.click()
    [guide] = guides
    tv.until(lambda: len(missing(guide)) == 4, 'the channels')
    guide.find_check.click()
    assert tv.features.guide_updating(source) or tv.features.workers.waiting
    tv.until(lambda: missing(guide) == ['UK: Nothing Known'], 'the guides')
    tv.until(lambda: 'No free guide was found' in guide.status_label.text(), 'what to do next')
    tv.until(lambda: page.guide_row.description.text() == '1 of 4 channels has no program guide', 'the line')
    assert tv.window._direct_source().name == 'Home'
    # Turned off, what came from the internet goes.
    guide.find_check.click()
    tv.until(lambda: len(missing(guide)) == 4 and not tv.features.guide_updating(source), 'none again')


def test_another_guide_can_be_used_and_the_providers_again(tv, manager, guides):
    tv.add(guide=False)
    page = manager().direct_page
    tv.until(lambda: page.guide_row.description.text().startswith('5 of 5'), 'the line')
    page.guide_btn.click()
    [dialog] = guides
    tv.until(lambda: len(missing(dialog)) == 5, 'the channels')
    assert dialog.provider_btn.isHidden()
    dialog._use_address(str(tv.xml))
    tv.until(lambda: missing(dialog) == ['TV D', 'TV E'], 'the guide')
    assert dialog.provider_btn.isVisible() and 'of your own' in dialog.from_label.text()
    dialog._use_address(str(tv.folder / 'gone.xml'))
    tv.until(lambda: 'could not be updated' in dialog.status_label.text(), 'the reason')
    assert tv.window.config['direct_guides'] == {tv.source.state_id: str(tv.folder / 'gone.xml')}
    dialog._use_address('')
    assert not tv.window.config['direct_guides']
    # It has none of its own, and what the other one said goes too.
    tv.until(lambda: len(missing(dialog)) == 5, 'no guide')


def test_closing_while_a_guide_is_read(tv, manager, guides, monkeypatch):
    tv.add()
    page = manager().direct_page
    tv.until(lambda: page.guide_row.description.text().startswith('2 of 5'), 'the line')
    release, begun = threading.Event(), threading.Event()
    real = tv.features.epg.source('0' * 32).__class__.refresh

    def slow(guide, *args, **options):
        begun.set()
        release.wait(10)
        return real(guide, *args, **options)

    monkeypatch.setattr('tvhplayer.core.epg.SourceGuide.refresh', slow)
    page.guide_btn.click()
    [dialog] = guides
    tv.until(lambda: len(missing(dialog)) == 2, 'the channels')
    dialog.update_guide()
    tv.until(begun.is_set, 'the update')
    tv.until(lambda: not dialog.update_btn.isEnabled(), 'the busy window')
    # Asked twice, it is read once.
    dialog.update_guide()
    dialog.done(0)
    release.set()
    tv.until(lambda: not tv.features.guide_updating(tv.source) and not tv.features.workers.waiting, 'the end')
    tv.until(lambda: page.guide_row.description.text().startswith('2 of 5'), 'the line after it')
    assert not tv.features._guide_waiting


def test_channels_left_out_are_not_counted(tv, manager):
    from tests.test_direct_window import choose
    tv.add()
    page = manager().direct_page
    tv.until(lambda: page.guide_row.description.text().startswith('2 of 5'), 'the line')
    choose(tv, page, 'TV D', 'TV E')
    tv.until(lambda: page.guide_row.description.text() == 'All channels have a program guide', 'the line without them')
    assert page.guide_btn.text() == 'Program &Guide Settings…'


def test_the_window_says_where_the_guide_comes_from(tv, manager, guides):
    tv.add(guide=False)
    page = manager().direct_page
    page.guide_btn.click()
    tv.until(lambda: guides[-1].from_label.text() == 'Your IPTV provider has no program guide.', 'without one')
    tv.file.write_text(tv.file.read_text().replace('#EXTM3U', '#EXTM3U x-tvg-url="http://127.0.0.1:1/guide.xml"', 1))
    page.refresh_btn.click()
    tv.settle()
    page.guide_btn.click()
    tv.until(lambda: guides[-1].from_label.text() == 'Program guide comes from your IPTV provider.', 'its own')


def test_the_window_says_what_can_be_done_about_missing_guides(tv, manager, guides):
    tv.add()
    page = manager().direct_page
    page.guide_btn.click()
    dialog = guides[-1]
    tv.until(lambda: 'find free guides above' in dialog.status_label.text(), 'the search is off')
    tv.window.config['find_guides'] = True
    page.guide_btn.click()
    dialog = guides[-1]
    tv.until(lambda: dialog.status_label.text() == 'Click Update Now to fetch missing guides. Or use manual matching.', 'the advice')


def test_a_list_saved_before_the_guide_was_noted_does_not_say_there_is_none(tv):
    source = tv.source
    assert tv.window.direct.guide_words(source, None) == 'This source uses the guide of its provider, if there is one.'
    assert tv.window.direct.guide_words(source, '') == 'Your IPTV provider has no program guide.'
    assert tv.window.direct.guide_words(source, 'http://g.invalid/x') == 'Program guide comes from your IPTV provider.'


@pytest.mark.parametrize('watched', [True, False])
def test_the_search_for_guides_is_turned_off_while_it_runs(tv, manager, guides, monkeypatch, watched):
    from tvhplayer.core.epg import SourceGuide
    tv.add(guide=False)
    source = tv.window._direct_source()
    if not watched:
        second(tv)
    running, stopped, asked = threading.Event(), [], []

    def refresh(_guide, _location, _headers, cancelled, **options):
        asked.append(bool(options['online']))
        if options['online']:
            running.set()
            deadline = time.monotonic() + 10
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.01)
            stopped.append(cancelled())
            raise OSError('stopped')

    monkeypatch.setattr(SourceGuide, 'refresh', refresh)
    tv.window.config['find_guides'] = True
    page = manager(playlist=source).direct_page
    page.guide_btn.click()
    dialog = guides[-1]
    # A list never looked for is looked for when the window opens.
    tv.until(running.is_set, 'the search')
    tv.until(lambda: dialog._busy, 'the window follows')
    assert dialog.find_check.isEnabled() and not dialog.update_btn.isEnabled()
    dialog.find_check.click()
    tv.until(lambda: stopped, 'its end')
    tv.until(lambda: not tv.features.guide_updating(source) and not dialog._busy, 'what follows')
    tv.settle()
    assert stopped == [True] and not tv.window.finds_guides() and asked.count(True) == 1
    assert 'could not be updated' not in dialog.status_label.text() and dialog.update_btn.isEnabled()
