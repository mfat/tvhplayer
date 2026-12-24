"""One source's work never ends up in another's list, choices, guide or recordings."""

import threading
from contextlib import closing
from types import SimpleNamespace

import pytest

from tvhplayer.core import direct_playlist
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.library import MISSING, OK, Library
from tvhplayer.core.playlist import PlaylistEntry, xtream_playlist_url
from tvhplayer.core.playlist_sync import PlaylistSource
from tvhplayer.core.source_session import DirectSession, SourceClosed
from tvhplayer.direct_recordings import NeedsChoice, open_stream


def in_thread(work):
    result = {}

    def run():
        try:
            result['value'] = work()
        except Exception as error:
            result['error'] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def finish():
        thread.join(20)
        assert not thread.is_alive()
        return result

    return finish


# An edit while a playlist is read

def playlist(folder, name):
    path = folder / f'{name}.m3u'
    path.write_text(f'#EXTM3U\n#EXTINF:-1 tvg-id="{name}",{name}\nhttps://t.invalid/{name}\n')
    return str(path)


@pytest.mark.parametrize('in_process', [False, True])
def test_an_edit_during_a_refresh_does_not_publish_the_old_list_as_the_new(tmp_path, monkeypatch, in_process):
    from tvhplayer.core import catalog_import
    monkeypatch.setattr(catalog_import, 'PROCESS_BYTES', 0 if in_process else 1 << 40)
    source = PlaylistSource('S', playlist(tmp_path, 'A'), 'direct')
    fetched, go_on, real = threading.Event(), threading.Event(), direct_playlist.fetch_source

    def fetch(*args):
        saved = real(*args)
        fetched.set()
        assert go_on.wait(20)
        return saved

    monkeypatch.setattr(direct_playlist, 'fetch_source', fetch)
    finish = in_thread(DirectSession(tmp_path / 'c', source, refresh=True).load)
    assert fetched.wait(20)
    source.location = playlist(tmp_path, 'B')
    go_on.set()
    assert 'error' not in finish()
    monkeypatch.setattr(direct_playlist, 'fetch_source', real)
    session = DirectSession(tmp_path / 'c', source)
    channel, = session.load().first
    assert (channel.name, session.resolve(channel).url) == ('B', 'https://t.invalid/B')


def test_a_superseded_refresh_leaves_the_newer_list(tmp_path, monkeypatch):
    source = PlaylistSource('S', playlist(tmp_path, 'A'), 'direct')
    fetched, go_on, real = threading.Event(), threading.Event(), direct_playlist.fetch_source

    def fetch(*args):
        saved = real(*args)
        if args[0].location.endswith('A.m3u'):
            fetched.set()
            assert go_on.wait(20)
        return saved

    monkeypatch.setattr(direct_playlist, 'fetch_source', fetch)
    old = DirectSession(tmp_path / 'c', source, refresh=True)
    finish = in_thread(old.load)
    assert fetched.wait(20)
    source.location = playlist(tmp_path, 'B')
    old.close()
    revision = DirectSession(tmp_path / 'c', source, refresh=True).load().revision
    go_on.set()
    assert isinstance(finish()['error'], SourceClosed)
    again = DirectSession(tmp_path / 'c', source).load()
    assert (again.revision, again.first[0].name) == (revision, 'B')


# Saved channels and recordings

class Account:
    """An Xtream account's list, beside the user's choices, saved as the app does it."""

    def __init__(self, folder, library=None, user='u', server='t'):
        self.folder, self.library = folder, library or Library(folder / 'library.sqlite3')
        self.source = PlaylistSource('S', '', 'direct', source_type='xc')
        self.login(server, user, 'p')

    def login(self, server, user, password):
        self.source.location = xtream_playlist_url(f'https://{server}.invalid', user, password)

    def open(self):
        return closing(Catalog(self.folder, self.source))

    def replace(self, *channels):
        with self.open() as db:
            self.revision = db.replace([PlaylistEntry(name, f'{number}.ts', attrs={'tvg-id': guide})
                                        for number, name, guide in channels])
            self.channels = [channel for _, channel in db.page(self.revision)]

    def read(self, *channels):
        self.replace(*channels)
        self.reconcile()

    def reconcile(self):
        with self.open() as db:
            self.library.reconcile(self.source.state_id, db, self.revision)

    def record(self, index=0):
        return self.library.add_recording(self.source.state_id, self.channels[index], 'Film', 0, 1, catalog=self.open)

    @property
    def saved(self):
        return self.library.channels(self.source.state_id)

    def address(self, recording):
        return open_stream(self.folder, self.library, self.source, recording.channel)[1].url


def test_a_twin_that_goes_right_after_saving_is_not_taken(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'), (2, 'One', 'a'))
    recording = world.record()
    world.read((2, 'One', 'a'))
    assert world.saved[0].state == MISSING
    with pytest.raises(NeedsChoice):
        world.address(recording)


def test_that_there_was_a_twin_is_not_forgotten(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'), (2, 'One', 'a'))
    recording = world.record()
    world.read((1, 'One', 'a'))
    assert world.address(recording).endswith('/1.ts')
    world.read((2, 'One', 'a'))
    with pytest.raises(NeedsChoice):
        world.address(recording)
    # Until the user says which it is.
    world.library.replace(world.saved[0].id, world.channels[0], world.open)
    world.reconcile()
    recording, = world.library.recordings()
    assert world.address(recording).endswith('/2.ts')
    world.read((3, 'One', 'a'))
    assert world.address(recording).endswith('/3.ts')


def test_a_new_name_shared_with_another_channel_counts_at_once(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'))
    world.record()
    world.read((1, 'Two', 'a'), (2, 'Two', 'a'))
    world.read((2, 'Two', 'a'))
    assert world.saved[0].state == MISSING


def test_another_account_does_not_inherit_a_recording(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'))
    recording = world.record()
    world.login('t', 'u', 'new password')
    world.read((1, 'One', 'a'))
    assert '/new' in world.address(recording) and world.address(recording).endswith('/1.ts')
    for server, user in (('other', 'u'), ('t', 'someone')):
        world.login(server, user, 'p')
        world.read((1, 'One', 'a'))
        assert world.saved[0].state == MISSING
        with pytest.raises(NeedsChoice):
            world.address(recording)
    world.login('t', 'u', 'p')
    world.read((1, 'One', 'a'))
    assert world.saved[0].state == OK and world.address(recording).endswith('/1.ts')


def test_a_channel_saved_while_the_list_changes_is_not_guessed(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'), (2, 'One', 'a'))
    old = world.channels
    world.replace((2, 'One', 'a'))
    world.channels = old
    recording = world.record()
    world.reconcile()
    with pytest.raises(NeedsChoice):
        world.address(recording)


class Paused:
    """A catalog whose matching is followed by something else."""

    def __init__(self, catalog, then):
        self.catalog, self.then = catalog, then

    def __getattr__(self, name):
        return getattr(self.catalog, name)

    def match(self, *args):
        found = self.catalog.match(*args)
        then, self.then = self.then, lambda: None
        then()
        return found


def test_a_late_match_does_not_touch_another_sources_channel(tmp_path):
    first = Account(tmp_path)
    second = Account(tmp_path, first.library, user='other')
    first.read((1, 'First', 'a'))
    second.read((5, 'Second', 'b'))
    first.library.set_favorite(first.source.state_id, first.channels[0], True, first.open)

    def swap():
        first.library.set_favorite(first.source.state_id, first.channels[0], False, first.open)
        second.library.set_favorite(second.source.state_id, second.channels[0], True, second.open)

    for channels in ([(1, 'First', 'a')], [(1, 'Shopping', 'z')], [(9, 'Else', 'z')]):
        second.library.forget(second.source.state_id)
        first.replace((1, 'First', 'a'))
        first.library.set_favorite(first.source.state_id, first.channels[0], True, first.open)
        old, = first.saved
        first_channels = first.channels
        first.replace(*channels)
        first.channels = first_channels
        with first.open() as db:
            first.library.reconcile(first.source.state_id, Paused(db, swap), first.revision)
        item, = second.saved
        # The very number is used again; without that this proves nothing.
        assert item.id == old.id
        assert (item.name, item.state, item.uuid) == ('Second', OK, second.channels[0].uuid)


def test_what_the_user_chose_during_a_refresh_stands(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'))
    world.record()
    world.replace((1, 'Shopping', 'z'))
    item, = world.saved
    with world.open() as db:
        world.library.reconcile(world.source.state_id, Paused(
            db, lambda: world.library.replace(item.id, world.channels[0], world.open)), world.revision)
    item, = world.saved
    assert (item.name, item.state) == ('Shopping', OK)


def test_a_match_with_a_replaced_list_is_dropped(tmp_path):
    world = Account(tmp_path)
    world.read((1, 'One', 'a'))
    world.record()
    world.replace((2, 'Two', 'b'))
    with world.open() as db, pytest.raises(PlaylistError):
        world.library.reconcile(world.source.state_id, Paused(db, lambda: world.read((1, 'One', 'a'))), world.revision)
    assert world.saved[0].state == OK


def test_matching_many_copies_keeps_one_row_for_each(tmp_path):
    world = Account(tmp_path)
    world.replace(*((n, 'Same', 'a') for n in range(1, 2001)))
    saved = [SimpleNamespace(id=n, key=channel.uuid.partition('-')[2], name='Same', guide_id='a', twins=0, account='')
             for n, channel in enumerate(world.channels)]
    fetched = 0

    def count(_cursor, row):
        nonlocal fetched
        fetched += 1
        return row

    with world.open() as db:
        db.db.row_factory = count
        found = db.match(world.revision, saved)
        assert len(found) == len(saved) and {row[4] for row in found.values()} == {1999}
        assert fetched <= 3 * len(saved)
        with pytest.raises(PlaylistError):
            db.match(world.revision, saved, lambda: True)


# Reading a list for the guide

def test_the_first_groups_are_looked_up_once(tmp_path):
    source = PlaylistSource('S', 'x.m3u', 'direct')
    with closing(Catalog(tmp_path, source)) as db:
        def steps(size):
            revision = db.replace([PlaylistEntry(f'TV {n}', f'https://t.invalid/{n}', groups=[f'G{n % 10}', 'All'])
                                   for n in range(size)])
            count = 0

            def tick():
                nonlocal count
                count += 1

            real = db.db.set_progress_handler
            db.db = Counting(db.db, tick)
            rows = [row for batch in db.all_channels(revision, 100) for row in batch]
            db.db = db.db.db
            real(None, 0)
            # The group that came first in the list, not in the channel's own line.
            assert [row[3] for row in rows[:12]] == ['G0', *['All'] * 9, 'G0', 'All'] and len(rows) == size
            return count

        small, large = steps(1000), steps(4000)
        assert large < 6 * small


class Counting:
    """A connection that counts work in place of looking for a cancel."""

    def __init__(self, db, tick):
        self.db = db
        db.set_progress_handler(tick, 100)

    def __getattr__(self, name):
        return getattr(self.db, name)

    def set_progress_handler(self, *_args):
        pass


# In the window

@pytest.fixture
def tv(monkeypatch, tmp_path):
    from tests.test_direct_window import Window
    tv = Window(monkeypatch, tmp_path)
    yield tv
    tv.close()


def test_editing_a_playlist_that_is_being_updated_reads_the_new_address(tv, monkeypatch):
    tv.add(guide=False)
    source = PlaylistSource('Other', playlist(tv.folder, 'A'), 'direct')
    tv.window.open_direct_playlist(source)
    tv.settle()
    tv.window.server_combo.setCurrentIndex(len(tv.window.servers))
    tv.settle()
    fetched, go_on, real = threading.Event(), threading.Event(), direct_playlist.fetch_source

    def fetch(*args):
        saved = real(*args)
        if args[0].location.endswith('A.m3u'):
            fetched.set()
            assert go_on.wait(20)
        return saved

    monkeypatch.setattr(direct_playlist, 'fetch_source', fetch)
    source = tv.window.direct_sources()[1]
    before, answers = source.last_updated, []
    tv.features.update_source(source, answers.append)
    assert fetched.wait(20)
    moved = playlist(tv.folder, 'B')

    def edit(dialog):
        dialog.source_form.location_input.setText(moved)
        return dialog.DialogCode.Accepted

    monkeypatch.setattr('tvhplayer.direct_features.PlaylistSettingsDialog.exec', edit)
    assert tv.features.show_settings(source)
    tv.until(lambda: answers, 'the list from the new address')
    assert source.last_updated > before
    go_on.set()
    tv.settle()
    assert answers == [''] and not tv.features.updating(source)
    channel, = DirectSession(tv.features.directory, source).load().first
    assert channel.name == 'B' and len(tv.names()) == 5


def test_choices_made_in_the_window_know_of_twins(tv):
    line = '#EXTINF:-1 tvg-id="{0}",Same\nhttps://t.invalid/{1}\n'
    tv.file.write_text('#EXTM3U\n' + line.format('', 1) + line.format('', 2) + line.format('x', 3))
    tv.add(guide=False)
    tv.features.toggle_favorite(tv.channel(0))
    tv.features.set_guide(tv.channel(2), 'a')
    tv.settle()
    assert sorted((item.guide, item.twins) for item in tv.features.library.channels(tv.source.state_id)) == [
        ('', 1), ('a', 0)]
    tv.features.record(tv.channel(1), 'Film', tv.now + 9000, tv.now + 9900)
    tv.settle()
    assert [item.twins for item in tv.features.library.channels(tv.source.state_id)] == [1, 0, 1]
