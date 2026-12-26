"""Online guides: what the user allows, the window for it, the log, and names of channels that guides write in another way."""

import os
import time

import pytest
from PyQt6.QtWidgets import QMessageBox

from tests.test_direct_window import tv  # noqa: F401
from tests.test_online_guide import FILE, NOW, SITE, World, world  # noqa: F401
from tvhplayer.core import guide_feeds
from tvhplayer.core.config import _normalize
from tvhplayer.core.guide_match import GuideChannel, GuideIndex, ServerChannel, assign, channel_country
from tvhplayer.core.guide_policy import (
    ALL_SERVICES, MOST_LOG_BYTES, GuideLog, GuidePolicy, clean_policy, guide_country, read_log, remove_leftovers, service_of,
)
from tvhplayer.core.iptv_catalog import CatalogChannels
from tvhplayer.online_guides import OnlineGuidesDialog, country_name

ES = 'https://iptv-epg.org/files/epg-es.xml.gz'
GB = 'https://iptv-epg.org/files/epg-gb.xml.gz'
US = 'https://epgshare01.online/epgshare01/epg_ripper_US_LOCALS1.xml.gz'


# Names

def _guide(ident, name):
    return GuideChannel('g', ident, (name,), 5, 9)


@pytest.mark.parametrize('name, ident, called', [
    ('UK: VIP FILM 4', 'Film4.uk', 'Film 4'), ('ES: La Septima', 'LaSeptima.es', 'La Séptima'),
    ('PT: CANCAO NOVA', 'CN.pt', 'Canção Nova'), ('MEX: Azteca Uno HD', 'AztecaUno.mx', 'Azteca Uno'),
    ('SWE: TV4', 'TV4.se', 'TV4'), ('RUS: Матч ТВ', 'Match.ru', 'Матч ТВ'),
    ('USA: ABC WEST PALM BEACH WPBF', 'ABC.WPBF.us', 'US - ABC WPBF West Palm Beach FL'),
])
def test_names_that_guides_write_in_another_way(name, ident, called):
    channel = ServerChannel('a', name)
    assert assign([channel], GuideIndex([_guide(ident, called)], ['g']), {})['a'].channel.id == ident


def test_a_call_sign_needs_its_network_and_one_country():
    index = GuideIndex([_guide('ABC.WPBF.us', 'US - ABC WPBF West Palm Beach FL'), _guide('NBC.KCNC.us', 'NBC KCNC')], ['g'])
    names = ['USA: NBC WPBF', 'USA: WPBF', 'CA: ABC WPBF Palm', 'USA: ABC WEST PALM BEACH', 'USA: ABC WPBF KCNC']
    assert assign([ServerChannel(str(n), name) for n, name in enumerate(names)], index, {}) == {}


def test_arabic_channels_are_not_from_argentina():
    assert channel_country(ServerChannel('a', 'AR: MBC 1', groups=('ARAB | MBC',))) == ''
    assert channel_country(ServerChannel('a', 'AR: Telefe', groups=('LATINO | ARGENTINA',))) == 'ar'
    assert channel_country(ServerChannel('a', 'ARG: Telefe')) == 'ar' and channel_country(ServerChannel('a', 'EX-YU: RTS 1')) == ''


# Reading a guide file fast

def _file(tmp_path, text, name='g.xml'):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return str(path)


TRICKY = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE tv SYSTEM "x.dtd">\n<tv a="b">'
          '<channel id=\'A&amp;E.us\'><display-name lang="en">A&amp;E</display-name><display-name>A&amp;E</display-name>'
          '<display-name>Arts</display-name></channel><channel id="empty"/>'
          '<programme start="20261226010000 +0100" stop="20261226020000 +0100" channel="A&amp;E.us"><title>One</title></programme>'
          '<programme channel="A&amp;E.us" stop=\'20261226013000 +0000\' start="20261226010000 +0000"><title>&lt;x&gt;</title></programme>'
          '<programme start="202612260300" channel="other"><title>No zone</title></programme>'
          '<programme start="soon" channel="other"/><programme start="20261226040000"/></tv>')


def test_the_fast_reading_finds_what_the_slow_one_does(tmp_path):
    path = _file(tmp_path, TRICKY)
    assert guide_feeds.summarize(path).to_dict() == guide_feeds._summarize_slowly(path).to_dict()
    found = guide_feeds.summarize(path)
    assert found.channels['A&E.us']['names'] == ['A&E', 'Arts'] and (found.programmes, found.no_zone) == (3, 1)


@pytest.mark.parametrize('size', [64, 97, 200, 333])
def test_tags_that_are_cut_where_a_part_ends(tmp_path, monkeypatch, size):
    many = TRICKY.replace('</tv>', ''.join(
        f'<channel id="c{n}"><display-name>Channel {n}</display-name></channel>'
        f'<programme start="2026122601{n % 60:02d}00 +0000" stop="20261226020000 +0000" channel="c{n}"><title>T</title></programme>'
        for n in range(80)) + '</tv>')
    path = _file(tmp_path, many)
    monkeypatch.setattr(guide_feeds, '_CHUNK', size)
    assert guide_feeds.summarize(path).to_dict() == guide_feeds._summarize_slowly(path).to_dict()


@pytest.mark.parametrize('text', [TRICKY[:-5], '<html></html>', '', TRICKY[:500]])
def test_a_file_that_is_cut_short_is_no_guide(tmp_path, text):
    with pytest.raises(guide_feeds.GuideError):
        guide_feeds.summarize(_file(tmp_path, text))


# What is allowed

def test_guides_by_service_and_country():
    assert [service_of(address) for address in (ES, US, 'https://mine/g.xml', '')] == ['iptv-epg', 'epgshare01', '', '']
    assert [guide_country(address) for address in (ES, GB, US, 'https://mine/g.xml')] == ['es', 'uk', 'us', '']
    policy = GuidePolicy(('iptv-epg',), (GB,), ('fr',))
    assert [policy.allows(address) for address in (ES, GB, US, 'https://mine/g.xml')] == [True, False, False, True]


def test_what_was_changed_by_hand_in_the_settings():
    assert clean_policy(None) == {'services': list(ALL_SERVICES), 'removed': [], 'countries': []}
    assert clean_policy({'services': ['x', 'iptv-epg'], 'removed': 'no', 'countries': ['es', 'ES', 5, 'long']}) == {
        'services': ['iptv-epg'], 'removed': [], 'countries': ['es']}
    assert _normalize({'online_guides': {'services': []}})['online_guides']['services'] == []


def _refresh(world, policy, now=NOW, **more):  # noqa: F811
    world.sites.clock = now
    return world.guide.refresh('', now=now, log=str(world.folder / 'log' / 'guides.log'), name='Mine', online={
        'channels': CatalogChannels(world.folder / 'iptv', world.source), 'cache': str(world.folder / 'cache'),
        'assigned': [], 'policy': policy, **more})


def test_a_service_that_is_off_is_not_asked(world):  # noqa: F811
    _refresh(world, GuidePolicy(('iptv-epg',)))
    assert SITE not in world.sites.asked and world.on_now() == {}
    world.guide.epg.search_again()
    _refresh(world, GuidePolicy(), NOW + 60)
    assert SITE in world.sites.asked and len(world.on_now()) == 3
    # Turned off later, its guides go, and with none at all nothing is asked.
    world.sites.asked.clear()
    _refresh(world, GuidePolicy(()), NOW + 120)
    assert world.sites.asked == [] and world.on_now() == {}


def test_a_removed_guide_and_a_country_stay_away(world):  # noqa: F811
    _refresh(world, GuidePolicy())
    epg = world.guide.epg
    assert [(name, count) for _address, name, _when, count in epg.online()[0]] == [('epgshare01 UK1', 3)] and epg.online()[1] == ['uk']
    policy = GuidePolicy(ALL_SERVICES, (FILE,))
    epg.drop_online(lambda address: not policy.allows(address))
    epg.search_again()
    assert epg.online() == ([], []) and world.on_now() == {}
    _refresh(world, policy, NOW + 60)
    assert world.on_now() == {}
    world.sites.asked.clear()
    epg.search_again()
    _refresh(world, GuidePolicy(ALL_SERVICES, (), ('uk',)), NOW + 120)
    assert world.sites.asked == [] and world.on_now() == {}


def test_one_guide_is_read_again(world):  # noqa: F811
    _refresh(world, GuidePolicy())
    world.sites.asked.clear()
    _refresh(world, GuidePolicy(), NOW + 60)
    assert world.sites.asked == []
    _refresh(world, GuidePolicy(), NOW + 120, renew=FILE)
    assert world.sites.asked == [FILE]


# The log

def test_the_log_says_what_was_done(world):  # noqa: F811
    _refresh(world, GuidePolicy())
    text = read_log(world.folder / 'log' / 'guides.log')
    for words in ('Update of the guide for Mine', 'The provider names no guide', 'in UK', 'epgshare01 UK1: has 3 of them, used',
                  '3 channels have an online guide, from 1 guides', 'Finished in'):
        assert words in text


def test_a_long_log_loses_its_older_half(tmp_path):
    path = tmp_path / 'g.log'
    path.write_text(''.join(f'line {n}\n' for n in range(80000)))
    log = GuideLog(path)
    log.begin()
    log('last')
    text = read_log(path, MOST_LOG_BYTES)
    assert path.stat().st_size < MOST_LOG_BYTES * 0.6 and text.startswith('line ') and text.endswith('last\n')
    assert read_log(tmp_path / 'none') == ''
    GuideLog('')('nothing happens')


def test_a_shortened_log_keeps_one_kind_of_line_ending(tmp_path):
    """On Windows each shortening added one more carriage return to every line."""
    path = tmp_path / 'g.log'
    path.write_bytes(b''.join(b'line %d\r\r\n' % n for n in range(80000)))
    log = GuideLog(path)
    log.begin()
    log('last')
    assert b'\r' not in path.read_bytes()
    assert '\r' not in read_log(path) and read_log(path).endswith('last\n')


def test_only_old_leftovers_are_deleted(tmp_path):
    now = time.time()
    for name, age in (('download-a.part', 7), ('download-b.part', 0), ('server-c.xml', 30), ('d.guide', 99), ('e.json.part', 9), ('my.xml', 99)):
        (tmp_path / name).write_bytes(b'x' * 10)
        os.utime(tmp_path / name, (now - age * 3600,) * 2)
    assert remove_leftovers(tmp_path, now) == 30
    assert sorted(path.name for path in tmp_path.iterdir()) == ['d.guide', 'download-b.part', 'my.xml']


# The window

@pytest.fixture
def shown(tv, monkeypatch):  # noqa: F811
    tv.finds = True
    tv.window.config['find_guides'] = True
    monkeypatch.setattr(tv.features, '_refresh_guide', lambda force=False: None)
    tv.add(guide=False)
    epg = tv.features.epg
    monkeypatch.setattr(epg, 'online', lambda: ([(ES, 'iptv-epg.org ES', NOW, 149), (US, 'epgshare01 US_LOCALS1', NOW, 1034)], ['es', 'us', 'uk']))
    dropped = []
    monkeypatch.setattr(epg, 'drop_online', lambda unwanted: dropped.append([address for address in (ES, US) if unwanted(address)]))
    monkeypatch.setattr(epg, 'search_again', lambda: dropped.append('again'))
    dialog = OnlineGuidesDialog(tv.features, tv.window._direct_source(), tv.window)
    dialog.show()
    tv.until(lambda: dialog.guide_list.topLevelItemCount() == 2, 'the guides')
    yield tv, dialog, dropped
    dialog.done(0)


def test_the_window_lists_what_is_used(shown):
    _tv, dialog, _dropped = shown
    rows = [[dialog.guide_list.topLevelItem(n).text(column) for column in range(3)] for n in range(2)]
    # The one that most channels use is first: by number, not by text.
    assert rows == [[country_name('us'), 'epgshare01 US_LOCALS1', '1,034'], [country_name('es'), 'iptv-epg.org ES', '149']]
    assert dialog.guides_label.text() == 'Guides in use: 2, for 1,183 channels'
    assert {chip.text() for chip in dialog.country_chips.chips} == {country_name(code) for code in ('es', 'us', 'uk')}
    assert not dialog.remove_btn.isEnabled() and not dialog.restore_btn.isVisible() and not dialog.progress_bar.isVisible()


def test_what_is_turned_off_goes_and_is_saved(shown):
    tv, dialog, dropped = shown  # noqa: F811
    dialog.service_switches['epgshare01'].click()
    tv.until(lambda: dropped, 'the change')
    assert dropped == [[US]] and tv.window.config['online_guides']['services'] == ['iptv-epg']
    dialog.service_switches['epgshare01'].click()
    tv.until(lambda: 'again' in dropped, 'the change')
    tv.settle()
    dropped.clear()
    next(chip for chip in dialog.country_chips.chips if chip.text() == country_name('es')).click()
    tv.until(lambda: dropped, 'the country')
    assert dropped == [[ES]] and tv.window.config['online_guides']['countries'] == ['es']


def test_a_guide_is_removed_and_allowed_again(shown, monkeypatch):
    tv, dialog, dropped = shown  # noqa: F811
    monkeypatch.setattr(QMessageBox, 'question', lambda *_args: QMessageBox.StandardButton.No)
    dialog.guide_list.setCurrentItem(dialog.guide_list.topLevelItem(1))
    dialog.remove_btn.click()
    assert tv.window.config['online_guides']['removed'] == []
    monkeypatch.setattr(QMessageBox, 'question', lambda *_args: QMessageBox.StandardButton.Yes)
    dialog.remove_btn.click()
    tv.until(lambda: dropped, 'the change')
    assert tv.window.config['online_guides']['removed'] == [ES] and dropped[0] == [ES] and dialog.restore_btn.isVisible()
    dialog.restore_btn.click()
    assert tv.window.config['online_guides']['removed'] == [] and not dialog.restore_btn.isVisible()
    tv.settle()


def test_an_update_is_followed_and_stopped(shown, monkeypatch):
    tv, dialog, _dropped = shown  # noqa: F811
    running, stopped = [True], []
    monkeypatch.setattr(tv.features, 'guide_updating', lambda _source: running[0])
    monkeypatch.setattr(tv.features, 'guide_doing', lambda _source: ('Downloading iptv-epg.org US…', 50_000_000, 200_000_000))
    monkeypatch.setattr(tv.features, 'stop_guide', lambda _source: (stopped.append(1), running.__setitem__(0, False)))
    dialog._follow()
    assert dialog.status_label.text() == 'Downloading iptv-epg.org US… 50 of 200 MB' and dialog.progress_bar.value() == 250
    assert dialog.stop_btn.isVisible() and not dialog.update_btn.isEnabled() and not dialog.country_chips.isEnabled()
    dialog.stop_btn.click()
    assert stopped and not dialog.stop_btn.isVisible() and dialog.update_btn.isEnabled()
    tv.settle()


def test_the_log_is_shown_when_asked_for(shown):
    tv, dialog, _dropped = shown  # noqa: F811
    assert not dialog.log_view.isVisible() and not dialog.copy_btn.isVisible()
    tv.features.guide_log = str(tv.folder / 'guides.log')
    dialog.log_btn.click()
    tv.until(lambda: dialog.log_view.toPlainText() == 'No guide was updated yet.', 'the empty log')
    GuideLog(tv.features.guide_log)('Something happened')
    dialog._stamp = None
    dialog._follow()
    tv.until(lambda: 'Something happened' in dialog.log_view.toPlainText(), 'the log')
    dialog.copy_btn.click()
    assert 'Something happened' in tv.app.clipboard().text()
    dialog.log_btn.click()
    assert not dialog.log_view.isVisible()


def test_from_settings_without_a_playlist(tv):  # noqa: F811
    dialog = OnlineGuidesDialog(tv.features, None, tv.window)
    dialog.show()
    tv.settle()
    assert not dialog.update_btn.isEnabled() and dialog.guides_label.text() == 'No online guides are in use'
    dialog.done(0)
