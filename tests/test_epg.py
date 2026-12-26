import gzip
import threading
import time
from contextlib import closing

import pytest

from tvhplayer.core.epg import Epg
from tvhplayer.core.epg_update import LONGEST
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource

NOW = 1_800_000_000
HOUR = 3600


def stamp(when, zone='+0000', shift=0):
    return time.strftime('%Y%m%d%H%M%S', time.gmtime(when + shift)) + (f' {zone}' if zone else '')


def programme(channel, start, stop=None, title='Film', zone='+0000', shift=0, more=''):
    end = f' stop="{stamp(stop, zone, shift)}"' if stop else ''
    return f'<programme channel="{channel}" start="{stamp(start, zone, shift)}"{end}><title>{title}</title>{more}</programme>'


class Guide:
    def __init__(self, folder, channels):
        self.source = PlaylistSource('S', 'x.m3u', 'direct')
        self.folder, self.file = folder, folder / 'guide.xml'
        self.guide = Epg(folder / 'epg.sqlite3').source(self.source.state_id)
        with self.open() as db:
            self.revision = db.replace([PlaylistEntry(name, f'https://t.invalid/{n}', groups=[group],
                                                      attrs={'tvg-id': guide_id})
                                        for n, (name, guide_id, group) in enumerate(channels)])
            self.channels = [channel for _, channel in db.page(self.revision)]

    def open(self):
        return closing(Catalog(self.folder / 'iptv', self.source))

    def load(self, *items, **options):
        self.file.write_text('<?xml version="1.0"?><tv>' + ''.join(items) + '</tv>', encoding='utf-8')
        self.guide.refresh(str(self.file), now=NOW, **options)

    def titles(self, start, stop, channels=None, assigned=None):
        return [(event.channel_name, event.title) for event in
                self.guide.events(self.guide.wanted(channels or self.channels, assigned), start, stop)]


@pytest.fixture
def world(tmp_path):
    return Guide(tmp_path, [('One', 'One.uk', 'A'), ('One +1', 'one.UK', 'B'), ('Two', 'two', 'B'), ('None', '', 'A')])


def test_programmes_are_found_by_channel_and_time(world):
    world.load('<channel id="ONE.UK"><display-name>BBC One</display-name></channel>',
               '<channel id="empty"><display-name>Empty</display-name></channel>',
               programme('one.uk', NOW, NOW + HOUR, 'First', more='<sub-title>Part 1</sub-title><desc>Söme</desc>'),
               programme('one.uk', NOW + HOUR, NOW + 2 * HOUR, 'Second'),
               programme('two', NOW, NOW + 3 * HOUR, 'Long'),
               programme('two', NOW - 60 * HOUR, NOW - 59 * HOUR, 'Old'),
               programme('two', NOW + 60 * 24 * HOUR, NOW + 61 * 24 * HOUR, 'Far'))
    assert world.titles(NOW, NOW + HOUR) == [('One', 'First'), ('One +1', 'First'), ('Two', 'Long')]
    assert world.titles(NOW + HOUR, NOW + 2 * HOUR) == [('Two', 'Long'), ('One', 'Second'), ('One +1', 'Second')]
    events = world.guide.events(world.guide.wanted(world.channels), NOW, NOW + 9 * HOUR)
    assert len({event.event_id for event in events}) == len(events) == 5
    assert (events[0].subtitle, events[0].description) == ('Part 1', 'Söme')
    # Channels without programmes are of no use.
    assert world.guide.stations() == [('one.uk', 'BBC One'), ('two', 'two')]
    assert world.guide.stations('bbc') == [('one.uk', 'BBC One')]


@pytest.mark.parametrize('zone,shift', [('+0330', 12600), ('-0500', -18000), ('', 0), ('+05:45', 20700)])
def test_time_zones(world, zone, shift):
    world.load(programme('two', NOW, NOW + HOUR, zone=zone, shift=shift))
    event, = world.guide.events(world.guide.wanted(world.channels), NOW, NOW + HOUR)
    assert (event.start, event.stop) == (NOW, NOW + HOUR)


def test_missing_and_wrong_times_and_copies(world):
    world.load(programme('two', NOW, None, 'No end'), programme('two', NOW + HOUR, None, 'Last'),
               programme('two', NOW + HOUR, NOW + 2 * HOUR, 'Copy'),
               programme('two', NOW + 5 * HOUR, NOW + 4 * HOUR, 'Backwards'),
               '<programme channel="two" start="soon"><title>x</title></programme>',
               '<programme start="20270101000000"><title>x</title></programme>')
    events = world.guide.events(world.guide.wanted(world.channels), NOW - HOUR, NOW + 20 * HOUR)
    assert [(e.title, e.start - NOW, e.stop - NOW) for e in events] == [
        ('No end', 0, HOUR), ('Last', HOUR, HOUR + LONGEST)]


def test_now_and_next(world):
    world.load(programme('one.uk', NOW - HOUR, NOW + 10, 'Now'), programme('one.uk', NOW + 10, NOW + HOUR, 'Next'),
               programme('one.uk', NOW + HOUR, NOW + 2 * HOUR, 'Later'), programme('two', NOW + 99, NOW + 199, 'Soon'))
    found = world.guide.now_next(world.guide.wanted(world.channels), NOW)
    assert {key: (entry.now and entry.now.title, entry.next and entry.next.title) for key, entry in found.items()} == {
        world.channels[0].uuid: ('Now', 'Next'), world.channels[1].uuid: ('Now', 'Next'),
        world.channels[2].uuid: (None, 'Soon')}


@pytest.mark.parametrize('text', ['', '<html>', '<tv></tv>', '<tv><programme channel="two" start="2027'])
def test_a_bad_guide_keeps_the_last_one(world, text):
    world.load(programme('two', NOW, NOW + HOUR))
    info = world.guide.info()
    world.file.write_text(text)
    with pytest.raises(PlaylistError):
        world.guide.refresh(str(world.file), now=NOW)
    assert world.guide.info() == info
    assert world.titles(NOW, NOW + HOUR) == [('Two', 'Film')]
    assert not list(world.folder.glob('*.part'))


def test_a_packed_guide_and_a_cancelled_refresh(world):
    world.file.write_bytes(gzip.compress(f'<tv>{programme("two", NOW, NOW + HOUR)}</tv>'.encode()))
    world.guide.refresh(str(world.file), now=NOW)
    info = world.guide.info()
    stop = threading.Event()
    stop.set()
    with pytest.raises(PlaylistError):
        world.guide.refresh(str(world.file), cancelled=stop.is_set, now=NOW)
    assert world.guide.info() == info


def test_the_guide_window_gets_a_bounded_list(world):
    assert world.guide.channels(world.open, world.revision) == []
    world.load(programme('one.uk', NOW, NOW + HOUR), programme('two', NOW, NOW + HOUR))

    def names(**options):
        return [channel.name for channel in world.guide.channels(world.open, world.revision, **options)]

    assert names() == ['One', 'One +1', 'Two']
    assert names(group=2) == ['One +1', 'Two']
    assert names(limit=2) == ['One', 'One +1']
    two, none = world.channels[2].uuid, world.channels[3].uuid
    assert names(limit=2, anchor=two) == ['One', 'Two']
    assert names(anchor=none) == ['One', 'One +1', 'Two']
    key = none.partition('-')[2]
    assert names(assigned={key: 'two'}, group=1) == ['One', 'None']
    assert names(group=(key, two.partition('-')[2])) == ['Two']
    assert world.titles(NOW, NOW + HOUR, [world.channels[3]], {key: 'two'}) == [('None', 'Film')]


def test_search(world):
    world.load(programme('two', NOW, NOW + HOUR, 'Fußball', more='<desc>Bayern</desc>'),
               programme('two', NOW + HOUR, NOW + 2 * HOUR, 'News'))
    def found(text, **options):
        return [event.title for event in world.guide.search(world.guide.wanted(world.channels), text, NOW, **options)]
    assert found('FUSSBALL') == found('bayern') == ['Fußball']
    assert found('') == ['Fußball', 'News'] and found('', limit=1) == ['Fußball']
    assert found('news', stop=NOW + HOUR) == []


def test_removing_the_guide(world):
    world.guide.erase()
    world.load(programme('two', NOW, NOW + HOUR))
    world.guide.erase()
    assert world.guide.info() is None and world.guide.stations() == []
    assert world.titles(NOW, NOW + HOUR) == []


def test_removing_the_guide_while_it_is_read(world):
    world.load(programme('two', NOW, NOW + HOUR))
    with world.guide.epg.reading() as db:
        assert db.execute('SELECT count(*) FROM programme').fetchone() == (1,)
        world.guide.erase()
        # The reader keeps what it began with.
        assert db.execute('SELECT count(*) FROM programme').fetchone() == (1,)
    assert world.guide.info() is None
    world.load(programme('two', NOW, NOW + HOUR, 'Again'))
    assert world.titles(NOW, NOW + HOUR) == [('Two', 'Again')]


@pytest.mark.parametrize('minutes', [60, -90, 1440, -1440])
def test_a_channels_programmes_can_be_moved(world, minutes):
    world.load(*(programme('one.uk', NOW + h * HOUR, NOW + (h + 1) * HOUR, f'Show {h}') for h in range(-30, 30)))
    moved = world.channels[1]
    wanted = world.guide.wanted(world.channels, shifts={moved.uuid.partition('-')[2]: minutes})
    events = world.guide.events(wanted, NOW, NOW + 6 * HOUR)
    assert [e.start for e in events] == sorted(e.start for e in events)
    # The other channel of the same station stays where it is.
    assert [e.title for e in events if e.channel_uuid == world.channels[0].uuid] == [f'Show {h}' for h in range(6)]
    mine = [e for e in events if e.channel_uuid == moved.uuid]
    assert all(e.start == NOW + int(e.title[5:]) * HOUR + minutes * 60 and e.stop - e.start == HOUR for e in mine)
    # Every hour asked for is filled, and nothing beyond.
    assert mine[0].start <= NOW < mine[0].stop and mine[-1].start < NOW + 6 * HOUR <= mine[-1].stop
    assert len({e.event_id for e in events}) == len(events)
    now = world.guide.now_next(wanted, NOW + 60)[moved.uuid]
    assert now.now.start <= NOW + 60 < now.now.stop == now.next.start
    found = world.guide.search(wanted, 'show 7', NOW)
    assert {e.start for e in found} == {NOW + 7 * HOUR, NOW + 7 * HOUR + minutes * 60} - ({NOW - 17 * HOUR})
    assert world.guide.current(moved, shifts={moved.uuid.partition('-')[2]: minutes}) == ('one.uk', minutes)
