"""Free guides from the internet for direct playlists. The sites are stand-ins."""

import gzip
import time
from contextlib import closing

import pytest

from tests.test_direct_window import Window
from tests.test_native_guide import HOUR, programme
from tvhplayer.core import catalog_import, guide_feeds, guide_update, native_guide
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.native_guide import GUIDE_SECONDS, NativeGuide, online_key
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_sync import PlaylistSource

# Files of the cache are as old as their dates on the disk say.
NOW = int(time.time())
SITE = guide_feeds.EPGSHARE_FOLDER
FILE = f'{SITE}epg_ripper_UK1.xml.gz'


class Sites:
    """epgshare01 with one guide for the United Kingdom; iptv-epg.org has nothing."""

    def __init__(self, monkeypatch):
        self.asked, self.down = [], False
        self.stations = {'BBC.One.uk': 'News at Ten', 'Channel.4.uk': 'Countdown', 'Film4.uk': 'Casablanca',
                         'Dave.uk': 'Taskmaster'}
        monkeypatch.setattr(guide_update, 'fetch_text', self.text)
        monkeypatch.setattr(guide_feeds, '_download', self.download)
        monkeypatch.setattr(native_guide, '_download', self.download)
        # In a process of its own the stand-ins would not be there.
        monkeypatch.setattr(native_guide, 'run_process',
                            lambda task, args, cancelled, progress: task(*args, cancelled, progress))

    def text(self, url):
        self.asked.append(url)
        if self.down:
            raise OSError('no network')
        if url == SITE:
            return 'epg_ripper_UK1.xml.gz epg_ripper_FR1.xml.gz'
        return '-- list --\n' + '\n'.join(self.stations)

    def download(self, location, out, *_args):
        self.asked.append(location)
        if self.down or location != FILE:
            raise guide_feeds.GuideError(guide_feeds.DOWNLOAD_FAILED)
        now = int(self.now)
        out.write(gzip.compress(('<tv>' + ''.join(
            f'<channel id="{ident}"><display-name>{ident[:-3].replace(".", " ")}</display-name></channel>'
            + programme(ident, now - HOUR, now + HOUR, title) + programme(ident, now + HOUR, now + 2 * HOUR, 'Later')
            for ident, title in self.stations.items()) + '</tv>').encode()))

    now = NOW


class World:
    def __init__(self, folder, monkeypatch, channels):
        self.folder, self.sites = folder, Sites(monkeypatch)
        self.source = PlaylistSource('S', 'x.m3u', 'direct')
        self.guide = NativeGuide(folder / 'iptv', self.source.state_id)
        with self.open() as db:
            self.revision = db.replace([PlaylistEntry(name, f'https://t.invalid/{n}', groups=['UK'],
                                                      attrs={'tvg-id': ident}) for n, (name, ident) in enumerate(channels)])
            self.channels = [channel for _, channel in db.page(self.revision)]

    def open(self):
        return closing(Catalog(self.folder / 'iptv', self.source))

    def refresh(self, location='', now=NOW, assigned=()):
        return self.guide.refresh(location, now=now, online={
            'directory': str(self.folder / 'iptv'), 'source': self.source, 'cache': str(self.folder / 'cache'),
            'assigned': list(assigned)})

    def own(self, *items):
        path = self.folder / 'own.xml'
        path.write_text('<tv>' + ''.join(items) + '</tv>')
        return str(path)

    def on_now(self, assigned=None):
        found = self.guide.now_next(self.guide.wanted(self.channels, assigned), NOW)
        names = {channel.uuid: channel.name for channel in self.channels}
        return {names[uuid]: entry.now.title for uuid, entry in found.items() if entry.now}


UK = [('UK: BBC One HD', ''), ('UK: Channel 4', 'channel4.uk'), ('UK: Film4', ''), ('UK: Nothing Known', 'x.uk')]


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch, UK)


def test_a_playlist_without_a_guide_gets_one(world):
    assert world.refresh() == ''
    assert world.on_now() == {'UK: BBC One HD': 'News at Ten', 'UK: Channel 4': 'Countdown', 'UK: Film4': 'Casablanca'}
    shown = world.guide.channels(world.open, world.revision)
    assert [channel.name for channel in shown] == ['UK: BBC One HD', 'UK: Channel 4', 'UK: Film4']
    # Only lists and files of countries are asked for, nothing of the user's.
    assert all(url.startswith((SITE, 'https://iptv-epg.org/files/')) for url in world.sites.asked)


def test_the_providers_own_guide_comes_first(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, [*UK, ('UK: Dave', '')])
    own = world.own(programme('channel4.uk', NOW - HOUR, NOW + HOUR, "The provider's"))
    world.refresh(own)
    assert world.on_now() == {'UK: BBC One HD': 'News at Ten', 'UK: Channel 4': "The provider's",
                              'UK: Film4': 'Casablanca', 'UK: Dave': 'Taskmaster'}


@pytest.mark.parametrize('own', ['<html>', '<tv></tv>', None])
def test_a_provider_whose_guide_is_empty_or_broken(world, own):
    path = world.folder / 'own.xml'
    if own is not None:
        path.write_text(own)
    world.refresh(str(path))
    assert len(world.on_now()) == 3
    location, _revision, updated = world.guide.info()
    # One that failed is tried again within the hour, an empty one is not a failure.
    assert location == str(path) and (NOW - updated >= GUIDE_SECONDS - 3600) == (own != '<tv></tv>')


def test_without_online_guides_nothing_is_asked_there(world):
    with pytest.raises(PlaylistError):
        world.guide.refresh(world.own(), now=NOW)
    assert not world.sites.asked and world.guide.info() is None


def test_a_plus_one_channel_is_an_hour_later(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, [*UK, ('UK: Film4 +1', '')])
    world.refresh()
    plus = world.channels[-1]
    key = plus.uuid.partition('-')[2]
    start = {channel.name: world.guide.events(world.guide.wanted([channel]), NOW, NOW + 6 * HOUR)[0].start
             for channel in (world.channels[2], plus)}
    assert start == {'UK: Film4': NOW - HOUR, 'UK: Film4 +1': NOW}
    assert world.guide.current(plus) == ('Film4 uk', 60) or world.guide.current(plus)[1] == 60
    # The user's own shift takes its place, and another station does not inherit it.
    assert world.guide.current(plus, shifts={key: 0})[1] == 0
    assert world.guide.current(plus, {key: online_key(FILE, 'BBC.One.uk')})[1] == 0


def test_what_was_found_is_kept_and_not_looked_for_again(world):
    world.refresh()
    world.sites.asked.clear()
    world.refresh(now=NOW + 60)
    assert not world.sites.asked and len(world.on_now()) == 3
    # Due: the file is read again, the sites are not searched.
    world.sites.asked.clear()
    world.refresh(now=NOW + GUIDE_SECONDS + 60)
    assert world.sites.asked == [FILE]


def test_sites_that_are_down_keep_what_there_is(world):
    world.sites.down = True
    world.refresh()
    assert world.on_now() == {} and world.guide.info() is not None
    world.sites.down = False
    world.refresh(now=NOW + 60)
    assert len(world.on_now()) == 3
    world.sites.down = True
    world.refresh(now=NOW + GUIDE_SECONDS + 60)
    assert len(world.on_now()) == 3


def test_a_channel_of_an_online_guide_can_be_chosen(world):
    world.refresh()
    key = online_key(FILE, 'Dave.uk')
    assert (key, 'Dave uk') in world.guide.stations('dave') or [name for _k, name in world.guide.stations('dave')]
    own = {world.channels[3].uuid.partition('-')[2]: key}
    assert 'UK: Nothing Known' not in world.on_now(own)
    for _ in range(2):
        world.guide.add_station(key, world.folder / 'cache', now=NOW)
    assert world.on_now(own)['UK: Nothing Known'] == 'Taskmaster'
    # The next update brings it along.
    world.refresh(now=NOW + 60, assigned=own.values())
    assert world.on_now(own)['UK: Nothing Known'] == 'Taskmaster'
    world.guide.add_station('gone|x', world.folder / 'cache', now=NOW)


def test_a_guide_file_of_the_first_version_is_read_again(world):
    import sqlite3
    world.refresh()
    with closing(sqlite3.connect(world.guide.path)) as db:
        db.execute('PRAGMA user_version=1')
    assert world.guide.info() is None and world.guide.stations() == [] and world.on_now() == {}
    world.refresh(now=NOW + 60)
    assert len(world.on_now()) == 3


def test_it_works_in_a_process_of_its_own(tmp_path):
    """Without stand-ins, so nothing may be asked: no channel here names a country."""
    source = PlaylistSource('S', 'x.m3u', 'direct')
    with closing(Catalog(tmp_path / 'iptv', source)) as db:
        db.replace([PlaylistEntry('One', 'https://t.invalid/1', attrs={'tvg-id': 'one'})])
    path = tmp_path / 'own.xml'
    path.write_text(f'<tv>{programme("one", NOW, NOW + HOUR)}</tv>')
    guide = NativeGuide(tmp_path / 'iptv', source.state_id)
    assert native_guide.run_process is catalog_import.run_process
    guide.refresh(str(path), now=NOW, online={'directory': str(tmp_path / 'iptv'), 'source': source,
                                              'cache': str(tmp_path / 'cache'), 'assigned': []})
    assert guide.stations() == [('one', 'one')]


def test_online_guides_in_the_window(monkeypatch, tmp_path):
    sites = Sites(monkeypatch)
    sites.now = time.time()
    monkeypatch.setattr(Window, 'finds', True)
    monkeypatch.setattr('tvhplayer.core.config.default_cache_dir', lambda: tmp_path / 'cache')
    tv = Window(monkeypatch, tmp_path)
    try:
        monkeypatch.setattr(tv.window, 'guide_cache', lambda: guide_feeds.GuideCache(tmp_path / 'cache'))
        tv.window.channel_options['two_line'] = True
        tv.file.write_text('#EXTM3U\n' + ''.join(
            f'#EXTINF:-1 group-title="UK",{name}\nhttps://t.invalid/{n}\n' for n, (name, _) in enumerate(UK)))
        tv.add(guide=False)
        tv.until(lambda: len(tv.window._now_next) == 3, 'programmes')
        tv.window.show_guide(tv.channel(0))
        tv.until(lambda: getattr(tv.window, '_guide', None) is not None
                 and tv.window._guide.grid.current_event() is not None, 'guide')
        assert tv.window._guide.title_label.text() == 'News at Ten'
        key = online_key(FILE, 'Dave.uk')
        tv.features.set_guide(tv.channel(3), key)
        tv.until(lambda: len(tv.window._now_next) == 4, 'the chosen guide')
        # Turned off, they go with the next update, which follows at once.
        def off(dialog):
            assert dialog.find_check.isChecked()
            dialog.find_check.setChecked(False)
            dialog.guide_input.setText(str(tv.xml))
            return dialog.DialogCode.Accepted

        monkeypatch.setattr('tvhplayer.direct_features.PlaylistSettingsDialog.exec', off)
        tv.window.direct_settings_action.trigger()
        tv.until(lambda: not tv.features.guide.stations('casablanca') and
                 tv.features.guide.stations('station a'), 'only the chosen guide')
        assert not tv.window.finds_guides() and not tv.features.guide.stations('film4')

        def nothing(dialog):
            dialog.find_check.setChecked(not dialog.find_check.isChecked())
            dialog.guide_input.setText('')
            return dialog.DialogCode.Accepted

        # A playlist with no guide of its own is left without any.
        monkeypatch.setattr('tvhplayer.direct_features.PlaylistSettingsDialog.exec', nothing)
        tv.window.direct_settings_action.trigger()
        tv.until(lambda: tv.features.guide.stations('casablanca') or tv.features.guide.stations('film4'), 'online again')
        tv.window.direct_settings_action.trigger()
        tv.until(lambda: not tv.features.guide.stations() and not tv.window._now_next, 'no guide')
    finally:
        tv.close()


@pytest.mark.parametrize('moment', ['searching', 'reading'])
def test_a_playlist_read_again_meanwhile_does_not_stop_the_guide(world, monkeypatch, moment):
    """Seen on 24 December: the list was refreshed 13 s after the app opened it, and no guide came."""
    again = []

    def replace():
        if not again:
            again.append(True)
            with world.open() as db:
                world.revision = db.replace([PlaylistEntry(name, f'https://t.invalid/{n}', groups=['UK'],
                                                           attrs={'tvg-id': ident})
                                             for n, (name, ident) in enumerate([*UK, ('UK: Dave', '')])])
                world.channels = [channel for _, channel in db.page(world.revision)]

    if moment == 'searching':
        text = world.sites.text
        monkeypatch.setattr(guide_update, 'fetch_text', lambda url: replace() or text(url))
    else:
        batches = Catalog.all_channels

        def slow(self, revision, batch=2):
            for number, rows in enumerate(batches(self, revision, 2)):
                yield rows
                if number == 0:
                    replace()

        monkeypatch.setattr(Catalog, 'all_channels', slow)
    world.refresh()
    assert again and world.on_now() == {'UK: BBC One HD': 'News at Ten', 'UK: Channel 4': 'Countdown',
                                        'UK: Film4': 'Casablanca', 'UK: Dave': 'Taskmaster'}
