from contextlib import closing

import pytest

from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.library import CHANGED, DONE, MISSING, OK, SCHEDULED, Library
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.playlist import xtream_playlist_url


class World:
    """One source's list, read again and again, beside the user's choices."""

    def __init__(self, folder, kind='xc'):
        location = xtream_playlist_url('https://t.invalid', 'u', 'p') if kind == 'xc' else 'x.m3u'
        self.source = PlaylistSource('S', location, 'direct', source_type=kind)
        self.folder = folder
        self.library = Library(folder / 'library.sqlite3')

    def read(self, *channels):
        """``(id, name, guide id)`` of each channel."""
        entries = [PlaylistEntry(name, f'{number}.ts' if self.source.source_type == 'xc' else number,
                                 attrs={'tvg-id': guide}) for number, name, guide in channels]
        with closing(Catalog(self.folder, self.source)) as db:
            revision = db.replace(entries)
            self.library.reconcile(self.source.state_id, db, revision)
            self.channels = [channel for _, channel in db.page(revision)]
        return self.channels

    def favorite(self, index=0, on=True):
        self.library.set_favorite(self.source.state_id, self.channels[index], on, self.open)

    def open(self):
        return closing(Catalog(self.folder, self.source))

    @property
    def saved(self):
        return self.library.channels(self.source.state_id)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_only_chosen_channels_are_kept(world):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    assert world.saved == []
    world.favorite(1)
    item, = world.saved
    assert (item.name, item.favorite, item.uuid) == ('Two', True, world.channels[1].uuid)
    world.favorite(1, on=False)
    assert world.saved == []


@pytest.mark.parametrize('after,state,name', [
    ([(9, 'New', ''), (1, 'One', 'a')], OK, 'One'),        # moved
    ([(1, 'One HD', 'a')], OK, 'One HD'),                  # renamed, same guide
    ([(1, 'One', 'z')], OK, 'One'),                        # another guide, same name
    ([(1, 'Shopping', 'z')], CHANGED, 'One'),              # the id was given to another channel
    ([(1, 'Shopping', '')], CHANGED, 'One'),
    ([(2, 'Two', 'b')], MISSING, 'One'),                   # gone
    ([(7, 'One', 'a')], OK, 'One'),                        # a new id, clearly the same channel
    ([(7, 'One', '')], MISSING, 'One'),                    # only the name is the same
    ([(7, 'One', 'a'), (8, 'One', 'a')], MISSING, 'One'),  # which of the two?
    ([(1, 'One', 'a'), (1, 'Other', 'a')], OK, 'One'),     # the id is now used twice; the name tells
])
def test_a_refresh_never_swaps_a_channel(world, after, state, name):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    world.favorite()
    world.read(*after)
    item, = world.saved
    assert (item.state, item.name, item.favorite) == (state, name, True)
    if state == OK:
        assert item.uuid in [channel.uuid for channel in world.channels if channel.name == name]


def test_one_of_two_alike_does_not_take_the_others_place(world):
    world.read((1, 'One', 'a'), (2, 'One', 'a'))
    world.favorite()
    world.read((1, 'One', 'a'), (2, 'One', 'a'))
    world.read((2, 'One', 'a'))
    assert world.saved[0].state == MISSING


def test_rotating_addresses_and_repeated_ids_in_an_m3u(tmp_path):
    world = World(tmp_path, 'm3u')
    world.read(('https://t.invalid/1?token=a', 'One', ''), ('https://t.invalid/2?token=a', 'Two', 'dup'),
               ('https://t.invalid/3?token=a', 'Three', 'dup'))
    for index in range(3):
        world.favorite(index)
    names = [item.name for item in world.saved]
    world.read(('https://t.invalid/3?token=b', 'Three', 'dup'), ('https://t.invalid/1?token=b', 'One', ''),
               ('https://t.invalid/2?token=b', 'Two', 'dup'))
    assert [item.name for item in world.saved] == names and not any(item.state for item in world.saved)
    assert {item.uuid: item.name for item in world.saved} == {ch.uuid: ch.name for ch in world.channels}


def test_missing_channels_come_back_and_can_be_resolved(world):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    source = world.source.state_id
    world.favorite()
    world.library.set_guide(source, world.channels[0], 'other', world.open)
    recording = world.library.add_recording(source, world.channels[0], 'Film', 100, 200, catalog=world.open)
    world.read((2, 'Two', 'b'))
    assert world.saved[0].state == MISSING
    assert world.library.recordings()[0].channel_state == MISSING
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    assert world.saved[0].state == OK
    world.read((2, 'Two', 'b'))
    world.library.replace(world.saved[0].id, world.channels[0], world.open)
    item, = world.saved
    assert (item.name, item.state, item.favorite, item.guide) == ('Two', OK, True, 'other')
    moved, = world.library.recordings()
    assert (moved.id, moved.channel_name, moved.channel_uuid) == (recording.id, 'Two', world.channels[0].uuid)


def test_a_changed_channel_is_kept_only_on_request(world):
    world.read((1, 'One', 'a'))
    world.favorite()
    world.read((1, 'Shopping', 'z'))
    world.read((1, 'Shopping', 'z'))
    item, = world.saved
    assert (item.state, item.name) == (CHANGED, 'One')
    world.library.replace(item.id, world.channels[0], world.open)
    world.read((1, 'Shopping', 'z'))
    item, = world.saved
    assert (item.state, item.name) == (OK, 'Shopping')


def test_sources_do_not_share_choices(tmp_path):
    first, second = World(tmp_path), World(tmp_path)
    for world in (first, second):
        world.read((1, 'One', 'a'))
    first.favorite()
    assert second.saved == [] and first.channels[0].uuid != second.channels[0].uuid
    with pytest.raises(PlaylistError):
        second.library.set_favorite(second.source.state_id, first.channels[0], True, second.open)
    second.favorite()
    first.library.forget(first.source.state_id)
    assert first.saved == [] and len(second.saved) == 1


def test_rebuilding_the_list_keeps_the_choices(world):
    world.read((1, 'One', 'a'))
    world.favorite()
    before = world.saved
    with closing(Catalog(world.folder, world.source)) as db:
        db.erase()
    world.read((1, 'One', 'a'))
    assert world.saved == before


def test_recordings_are_listed_updated_and_removed(world):
    world.read((1, 'One', 'a'))
    source = world.source.state_id
    late = world.library.add_recording(source, world.channels[0], 'Late', 300, 400, catalog=world.open)
    early = world.library.add_recording(source, world.channels[0], 'Early', 100, 200, catalog=world.open)
    assert [item.title for item in world.library.recordings()] == ['Early', 'Late']
    assert early.state == SCHEDULED and early.channel_name == 'One'
    world.library.update_recording(early.id, state=DONE, file='/x.ts')
    assert [item.id for item in world.library.recordings((SCHEDULED,))] == [late.id]
    world.library.remove_recording(late.id)
    assert len(world.saved) == 1
    world.library.remove_recording(early.id)
    assert world.saved == []


def test_a_damaged_file_is_set_aside_and_a_newer_one_left_alone(tmp_path):
    path = tmp_path / 'library.sqlite3'
    path.write_bytes(b'not a database' * 100)
    assert Library(path).channels('x') == []
    kept, = tmp_path.glob('library.sqlite3.broken-*')
    assert kept.read_bytes().startswith(b'not a database')
    import sqlite3
    with closing(sqlite3.connect(path)) as db:
        db.execute('PRAGMA user_version=99')
    with pytest.raises(PlaylistError, match='newer'):
        Library(path).channels('x')
    assert len(list(tmp_path.glob('*.broken-*'))) == 1


def test_favourites_can_be_listed_searched_and_sorted(world):
    world.read(*((n, f'TV {n}', '') for n in range(1, 500)))
    keys = tuple(world.channels[n].uuid.partition('-')[2] for n in (50, 3, 7))
    with closing(Catalog(world.folder, world.source)) as db:
        revision = db.info()[0]
        def names(text='', order=None, descending=False, group=keys):
            db.select(revision, text, group, order, descending, lambda: False)
            return [channel.name for _, channel in db.page(revision, selected=True)]
        assert names() == ['TV 4', 'TV 8', 'TV 51']
        assert names(order='name', descending=True) == ['TV 8', 'TV 51', 'TV 4']
        assert names('tv 5') == ['TV 51']
        assert names(group=()) == []


def test_a_file_from_the_first_version_is_brought_up_to_date(world):
    import sqlite3

    world.read((1, 'One', 'a'))
    source = world.source.state_id
    world.library.add_recording(source, world.channels[0], 'Old', 100, 200, catalog=world.open)
    with closing(sqlite3.connect(world.library.path)) as db:
        db.execute('ALTER TABLE recording DROP COLUMN early')
        db.execute('ALTER TABLE recording DROP COLUMN late')
        db.execute('ALTER TABLE channel DROP COLUMN own_name')
        db.execute('ALTER TABLE channel DROP COLUMN guide_shift')
        db.execute('ALTER TABLE channel DROP COLUMN account')
        db.execute('ALTER TABLE channel DROP COLUMN own_number')
        db.execute('PRAGMA user_version=1')
        db.commit()
    old, = world.library.recordings()
    assert (old.title, old.begins, old.ends) == ('Old', 100, 200)
    new = world.library.add_recording(source, world.channels[0], 'New', 1000, 2000, 1, 2, catalog=world.open)
    assert (new.begins, new.ends) == (940, 2120)


def names(world, **query):
    with closing(Catalog(world.folder, world.source)) as db:
        return [(channel.name, channel.number) for _, channel in db.page(db.info()[0], **query)]


def test_own_names_and_numbers_outlast_a_refresh(world):
    feeds = [(1, 'One', 'a'), (2, 'Two', 'b'), (3, 'Three', 'c')]
    world.read(*feeds)
    source, library = world.source.state_id, world.library
    first, second, _third = world.channels
    library.set_name(source, first, 'Zebra', world.open)
    library.set_number(source, second, '7.2', world.open)
    for _ in range(2):
        world.read(*feeds)
        assert names(world) == [('Zebra', 0), ('Two', 7), ('Three', 0)]
        # Found by the new name and number, no longer by the old.
        assert names(world, text='zebra') == [('Zebra', 0)] and names(world, text='one') == []
        assert names(world, text='7.2') == [('Two', 7)]
        with closing(Catalog(world.folder, world.source)) as db:
            revision = db.info()[0]
            db.select(revision, '', None, 'name', False, lambda: False)
            assert [ch.name for _, ch in db.page(revision, selected=True)] == ['Three', 'Two', 'Zebra']
    assert [(item.name, item.own_name, item.shown_name) for item in world.saved] == [
        ('One', 'Zebra', 'Zebra'), ('Two', '', 'Two')]
    library.set_name(source, first, '', world.open)
    library.set_number(source, second, '', world.open)
    assert world.saved == []
    world.read(*feeds)
    assert names(world) == [('One', 0), ('Two', 0), ('Three', 0)]


def test_own_names_are_changed_in_the_list_without_reading_it_again(world):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    source, library, (first, second) = world.source.state_id, world.library, world.channels

    def reopen():
        with closing(Catalog(world.folder, world.source)) as db:
            library.reconcile(source, db, db.info()[0])
            return db.db.total_changes

    for name in ('Uno', 'Primero', 'Two', 'One'):
        library.set_name(source, first, name, world.open)
        reopen()
        # Only what the reopened list lacks is written.
        assert reopen() <= 2
        assert names(world, text=name.lower())[0][0] == name
    library.set_name(source, second, 'Dos', world.open)
    reopen()
    assert [name for name, _ in names(world)] == ['One', 'Dos']
    library.set_name(source, first, '', world.open)
    library.set_name(source, second, '', world.open)
    reopen()
    assert names(world) == [('One', 0), ('Two', 0)] and names(world, text='primero') == names(world, text='dos') == []


def test_an_own_name_does_not_decide_which_channel_it_is(world):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    source = world.source.state_id
    world.library.set_name(source, world.channels[0], 'Two', world.open)
    world.library.set_guide(source, world.channels[0], 'x', world.open)
    world.read((1, 'One', 'z'), (2, 'Two', 'b'))
    assert [(item.name, item.state) for item in world.saved] == [('One', OK)]
    # Its id now leads to another channel: the name is not put on that one.
    world.read((1, 'Shopping', 'q'), (2, 'Two', 'b'))
    assert world.saved[0].state == CHANGED and names(world) == [('Shopping', 0), ('Two', 0)]
    # The user says what it is now, and the name goes along.
    world.library.replace(world.saved[0].id, world.channels[1], world.open)
    world.read((1, 'Shopping', 'q'), (2, 'Zwei', 'b'))
    assert names(world) == [('Shopping', 0), ('Two', 0)] and world.saved[0].name == 'Zwei'


def test_own_names_are_shown_with_recordings(world):
    world.read((1, 'One', 'a'))
    source = world.source.state_id
    world.library.add_recording(source, world.channels[0], 'Film', 1, 2, catalog=world.open)
    world.library.set_name(source, world.channels[0], 'Mine', world.open)
    assert world.library.recordings()[0].channel_name == 'Mine'


def test_own_names_without_the_search_index(world, monkeypatch):
    world.read((1, 'One', 'a'))
    with closing(Catalog(world.folder, world.source)) as db:
        db.db.execute('UPDATE meta SET indexed=0')
        db.db.execute('DROP TABLE search')
        world.library.set_name(world.source.state_id, world.channels[0], 'Mine', world.open)
        world.library.reconcile(world.source.state_id, db, db.info()[0])
    assert names(world, text='mine') == [('Mine', 0)]


def test_a_shift_of_the_guide_is_kept(world):
    world.read((1, 'One', 'a'), (2, 'Two', 'b'))
    source, library = world.source.state_id, world.library
    library.set_guide(source, world.channels[0], '', world.open, 0)
    assert [(item.guide, item.guide_shift) for item in world.saved] == [('', 0)]
    library.set_guide(source, world.channels[0], '', world.open, -60)
    world.read((2, 'Two', 'b'))
    library.replace(world.saved[0].id, world.channels[0], world.open)
    assert [(item.name, item.guide_shift) for item in world.saved] == [('Two', -60)]
    library.set_guide(source, world.channels[0], '', world.open)
    assert world.saved == []
