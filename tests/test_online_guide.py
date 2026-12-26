"""Free guides from the internet for direct playlists. The sites are stand-ins."""

import gzip
import os
import time
from contextlib import closing

import pytest

from tests.test_direct_window import Window
from tests.test_epg import HOUR, programme
from tvhplayer.core import epg, guide_feeds, guide_update, worker_process
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.epg import GUIDE_SECONDS, Epg
from tvhplayer.core.epg import full_key as online_key
from tvhplayer.core.iptv_catalog import Catalog, CatalogChannels
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource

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
        monkeypatch.setattr(epg, '_download', self.download)
        # When a file was downloaded, as a test sees it, however long the tests before it took.
        self.clock = None
        real = guide_feeds.GuideCache.refresh

        def refresh(cache, location, *args, **options):
            summary = real(cache, location, *args, **options)
            if self.clock is not None:
                os.utime(cache.file(location), (self.clock, self.clock))
            return summary

        monkeypatch.setattr(guide_feeds.GuideCache, 'refresh', refresh)
        # In a process of its own the stand-ins would not be there.
        monkeypatch.setattr(epg, 'run_process',
                            lambda task, args, cancelled, progress, _failed: task(*args, cancelled, progress))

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
        self.guide = Epg(folder / 'epg.sqlite3').source(self.source.state_id)
        with self.open() as db:
            self.revision = db.replace([PlaylistEntry(name, f'https://t.invalid/{n}', groups=['UK'],
                                                      attrs={'tvg-id': ident}) for n, (name, ident) in enumerate(channels)])
            self.channels = [channel for _, channel in db.page(self.revision)]

    def open(self):
        return closing(Catalog(self.folder / 'iptv', self.source))

    def refresh(self, location='', now=NOW, assigned=()):
        self.sites.clock = now
        return self.guide.refresh(location, now=now, online={
            'channels': CatalogChannels(self.folder / 'iptv', self.source), 'cache': str(self.folder / 'cache'),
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


def test_countries_searched_under_the_old_rules_are_looked_at_again(world, monkeypatch):
    from tvhplayer.core import epg_update
    monkeypatch.setattr(epg_update, 'SEARCHED_SINCE', int(NOW) + 100)
    world.refresh()
    world.sites.asked.clear()
    world.refresh(now=NOW + 200)
    assert SITE in world.sites.asked
    # Once is enough.
    world.sites.asked.clear()
    world.refresh(now=NOW + 300)
    assert SITE not in world.sites.asked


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


def test_a_file_of_another_version_is_made_anew(world):
    import sqlite3
    world.refresh()
    with closing(sqlite3.connect(world.guide.epg.path)) as db:
        db.execute('PRAGMA user_version=99')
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
    guide = Epg(tmp_path / 'epg.sqlite3').source(source.state_id)
    assert epg.run_process is worker_process.run_process
    guide.refresh(str(path), now=NOW, online={'channels': CatalogChannels(tmp_path / 'iptv', source),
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
        source = tv.window._direct_source()

        def update(address, finds):
            tv.features.set_own_address(source, address)
            if finds != tv.window.finds_guides():
                tv.features.set_finds(source, finds)
            tv.features.update_guide(source, lambda _problem: None)

        update(str(tv.xml), False)
        tv.until(lambda: not tv.features.guide.stations('casablanca') and
                 tv.features.guide.stations('station a'), 'only the chosen guide')
        assert not tv.window.finds_guides() and not tv.features.guide.stations('film4')

        update('', True)
        tv.until(lambda: tv.features.guide.stations('casablanca') or tv.features.guide.stations('film4'), 'online again')
        # A playlist with no guide of its own is left without any.
        update('', False)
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


class TwoPlaylists:
    """Another source beside the world's, in the same file of guides."""

    def __init__(self, world, channels):
        self.source = PlaylistSource('Other', 'y.m3u', 'direct')
        with closing(Catalog(world.folder / 'iptv', self.source)) as db:
            revision = db.replace([PlaylistEntry(name, f'https://o.invalid/{n}', groups=['UK'], attrs={'tvg-id': ident})
                                   for n, (name, ident) in enumerate(channels)])
            self.channels = [channel for _, channel in db.page(revision)]
        self.guide, self.world = world.guide.epg.source(self.source.state_id), world

    def refresh(self, location='', now=NOW):
        self.guide.refresh(location, now=now, online={
            'channels': CatalogChannels(self.world.folder / 'iptv', self.source),
            'cache': str(self.world.folder / 'cache'), 'assigned': []})

    def titles(self):
        found = self.guide.now_next(self.guide.wanted(self.channels), NOW)
        return sorted(entry.now.title for entry in found.values() if entry.now)


def count(world, table):
    with world.guide.epg.reading() as db:
        return db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]


def test_playlists_share_a_guide(world):
    world.refresh()
    before = count(world, 'programme')
    other = TwoPlaylists(world, [('UK: Film4', ''), ('UK: Dave', '')])
    world.sites.asked.clear()
    other.refresh(now=NOW + 60)
    # The guide the first one found serves the second: nothing downloaded, only the new station added.
    assert FILE not in world.sites.asked and count(world, 'feed') == 1
    assert other.titles() == ['Casablanca', 'Taskmaster'] and count(world, 'programme') == before + 2
    assert len(world.on_now()) == 3
    # An update of one keeps what the other needs.
    world.refresh(now=NOW + GUIDE_SECONDS + 60)
    assert other.titles() == ['Casablanca', 'Taskmaster']
    world.guide.erase()
    assert world.on_now() == {} and world.guide.info() is None and other.titles() == ['Casablanca', 'Taskmaster']
    other.guide.erase()
    assert not any(count(world, table) for table in epg.NAMES)


def test_playlists_keep_their_own_guides_apart(world):
    """The same guide id may be another station at another provider."""
    other = TwoPlaylists(world, [('Mine', 'x.uk')])
    other_file = world.folder / 'other.xml'
    other_file.write_text(f'<tv>{programme("x.uk", NOW - HOUR, NOW + HOUR, "Theirs")}</tv>')
    world.refresh(world.own(programme('x.uk', NOW - HOUR, NOW + HOUR, 'Ours')))
    other.refresh(str(other_file))
    assert world.on_now()['UK: Nothing Known'] == 'Ours' and other.titles() == ['Theirs']
    # A new address drops the old guide, and only that one.
    path = world.folder / 'new.xml'
    path.write_text(f'<tv>{programme("x.uk", NOW - HOUR, NOW + HOUR, "New")}</tv>')
    world.refresh(str(path), now=NOW + 60)
    assert world.on_now()['UK: Nothing Known'] == 'New' and other.titles() == ['Theirs']


def events(world, channel, hours=200, **choices):
    found = world.guide.events(world.guide.wanted([channel], **choices), NOW, NOW + hours * HOUR)
    return [(event.title, (event.start - NOW) // HOUR) for event in found]


@pytest.fixture
def long_guide(monkeypatch):
    """The online guide goes on for four days."""
    def download(self, location, out, *_args):
        self.asked.append(location)
        if location != FILE:
            raise guide_feeds.GuideError(guide_feeds.DOWNLOAD_FAILED)
        out.write(gzip.compress(('<tv>' + ''.join(
            f'<channel id="{ident}"><display-name>{ident[:-3].replace(".", " ")}</display-name></channel>'
            for ident in self.stations) + ''.join(
            programme(ident, NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f'Online {hour}')
            for ident in self.stations for hour in range(96)) + '</tv>').encode()))

    monkeypatch.setattr(Sites, 'download', download)


def own_hours(world, ident, hours):
    return ''.join(programme(ident, NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f'Own {hour}') for hour in range(hours))


def test_a_guide_that_ends_early_is_carried_on(long_guide, tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, [*UK, ('UK: Dave', '')])
    world.refresh(world.own(own_hours(world, 'channel4.uk', 10)))
    found = events(world, world.channels[1])
    assert found == [(f'Own {hour}', hour) for hour in range(10)] + [(f'Online {hour}', hour) for hour in range(10, 96)]
    assert len({event.event_id for event in world.guide.events(
        world.guide.wanted(world.channels), NOW, NOW + 200 * HOUR)}) == 86 + 10 + 3 * 96
    # The change of guide is found as next, in the search and in the guide window.
    late = world.guide.now_next(world.guide.wanted([world.channels[1]]), NOW + 9 * HOUR + 60)
    entry, = late.values()
    assert (entry.now.title, entry.next.title) == ('Own 9', 'Online 10')
    wanted = world.guide.wanted([world.channels[1]])
    assert [event.title for event in world.guide.search(wanted, 'online 1', NOW, limit=3)] == [
        'Online 10', 'Online 11', 'Online 12']


def test_a_guide_that_goes_on_long_enough_is_left_alone(long_guide, tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, [*UK, ('UK: Dave', '')])
    world.refresh(world.own(own_hours(world, 'channel4.uk', 80)))
    assert events(world, world.channels[1])[-1] == ('Own 79', 79)


def test_the_users_choices_are_not_carried_on_with_another(long_guide, tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, [*UK, ('UK: Dave', '')])
    world.refresh(world.own(own_hours(world, 'channel4.uk', 10), own_hours(world, 'mine', 5)))
    channel = world.channels[1]
    key = channel.uuid.partition('-')[2]
    assert events(world, channel, assigned={key: 'mine'}) == [(f'Own {hour}', hour) for hour in range(5)]
    # Moving the times moves its own guide, and the next still begins where that ends.
    moved = events(world, channel, shifts={key: 120})
    assert moved[:2] == [('Own 0', 2), ('Own 1', 3)] and ('Own 9', 11) in moved and moved[10] == ('Online 12', 12)


def test_what_a_provider_said_last_holds_while_it_cannot_be_reached(world):
    location = world.own(programme('channel4.uk', NOW - HOUR, NOW + 5 * HOUR, 'Own'))
    world.refresh(location)
    (world.folder / 'own.xml').unlink()
    world.refresh(location, now=NOW + 60)
    assert world.on_now()['UK: Channel 4'] == 'Own'


def test_the_old_files_are_removed(tmp_path):
    for name in ('a-guide.sqlite3', 'a-guide.sqlite3-wal', 'a.sqlite3', 'library.sqlite3'):
        (tmp_path / name).write_text('x')
    epg.remove_old_files(tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ['a.sqlite3', 'library.sqlite3']
