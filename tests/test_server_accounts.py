"""Two saved logins at one server address are two sources, in the settings and in the real window."""

import json
import sys
import threading
import time

import pytest

from builds import needs_servers

needs_servers()

from tests.test_pyqt6_ui import _make_player, _wait_until
from tvhplayer.core.config import ConfigStore, _normalize
from tvhplayer.core.errors import TvhAuthError
from tvhplayer.core.models import Channel, ServerConfig, with_server_ids
from tvhplayer.core.playlist_sync import SyncResult
from tvhplayer.core.saved_servers import account_key, find_server, login_key, server_key
from tvhplayer.core.playlist_source import PlaylistSource
from builds import set_backend

URL = 'http://192.0.2.9:9981'


def entry(name, username, **more):
    return {'name': name, 'url': URL, 'username': username, 'password': 'p', 'protocol': 'http', 'htsp_port': 9982, **more}


# The settings

def test_a_server_keeps_its_id_through_edits_and_restarts(tmp_path):
    path = tmp_path / 'tvhplayer.conf'
    path.write_text(json.dumps({'servers': [entry('First', 'one'), entry('Second', 'two')]}))
    store = ConfigStore(path)
    first, second = (server['id'] for server in store.servers)
    assert first and second and first != second
    store.servers = [{**store.servers[1], 'name': 'Renamed', 'username': 'x'}, store.servers[0]]
    store.save()
    assert [server['id'] for server in ConfigStore(path).servers] == [second, first]


def test_ids_are_unique_and_the_built_in_server_has_none():
    same = entry('Copy', 'one', id='abc')
    servers = with_server_ids([same, dict(same), {'name': 'Built-in', 'builtin': True}])
    assert servers[0]['id'] == 'abc' and servers[1]['id'] not in ('', 'abc') and 'id' not in servers[2]
    assert account_key(servers[2]) == 'builtin'
    assert ServerConfig.from_dict(entry('Bad', 'one', id=['x'])).id == ''


def test_keys_tell_accounts_apart_but_not_the_server():
    one, two = with_server_ids([entry('First', 'one'), entry('Second', 'two')])
    assert account_key(one) != account_key(two) and server_key(one) == server_key(two) == URL
    edited = {**one, 'username': 'three'}
    assert account_key(edited) == account_key(one) and login_key(edited) != login_key(one)
    # Never a login or password in what is saved.
    assert 'one' not in account_key({**one, 'id': 'abc'})


def test_a_server_is_found_by_its_id_and_never_guessed():
    servers = with_server_ids([entry('First', 'one'), entry('Second', 'two')])
    assert find_server(servers, {**servers[1], 'name': 'New', 'username': 'x'}) == 1
    assert find_server(servers, entry('Other', 'two')) == 1
    assert find_server(servers, entry('Other', 'nobody')) is None
    assert find_server(servers[:1], entry('Other', 'nobody')) == 0
    assert find_server(servers[:1], servers[1]) is None


def saved(*servers):
    return {
        'servers': list(servers),
        'last_channel': {'server': URL, 'key': 'c', 'name': 'C'},
        'recent_channels': {URL: ['c'], 'direct:x': ['d']},
        'stream_profiles': {URL: 'pass'}, 'cast_profiles': {URL: 'webm'},
        'cast_auto_profiles': {f'2|tv|{URL}': 'webm'},
        'recording_positions': {f'{URL}|rec': [90, 900], 'file|/a.ts': [90, 900]},
        'reminders': [{'source': URL, 'channel': 'c', 'name': 'C', 'title': 'T', 'start': 5, 'stop': 6}],
        'tuners_seen': {URL: ['t']}, 'source_places': {URL: {'n': 'Place'}},
    }


FIELDS = ('last_channel', 'recent_channels', 'stream_profiles', 'cast_profiles', 'cast_auto_profiles',
          'recording_positions', 'reminders', 'tuners_seen', 'source_places')


def test_older_settings_move_to_the_only_entry_at_their_address():
    config = _normalize(saved(entry('First', 'one')))
    key = account_key(config['servers'][0])
    assert key.startswith('server:')
    assert config['last_channel'] == {'server': key, 'key': 'c', 'name': 'C'}
    assert config['recent_channels'] == {key: ['c'], 'direct:x': ['d']}
    assert config['stream_profiles'] == {key: 'pass'} and config['cast_profiles'] == {key: 'webm'}
    assert config['cast_auto_profiles'] == {f'2|tv|{key}': 'webm'}
    assert config['recording_positions'] == {f'{key}|rec': [90, 900], 'file|/a.ts': [90, 900]}
    assert config['reminders'][0]['source'] == key
    # These are the server's own, whoever logs in.
    assert config['tuners_seen'] == {URL: ['t']} and config['source_places'] == {URL: {'n': 'Place'}}
    assert {name: _normalize(config)[name] for name in ('servers', *FIELDS)} == {
        name: config[name] for name in ('servers', *FIELDS)}


def test_older_settings_of_a_shared_address_are_kept_and_given_to_nobody():
    before = saved(entry('First', 'one'), entry('Second', 'two'))
    config = _normalize(before)
    assert {name: config[name] for name in FIELDS} == {name: before[name] for name in FIELDS}
    # Nor to the one that is left later.
    config['servers'].pop(0)
    assert _normalize(config)['stream_profiles'] == {URL: 'pass'}


# The window

class Server:
    """Each login has one channel. ``refused`` logins fail, those in ``held`` wait for the gate."""

    def __init__(self):
        self.refused, self.held, self.gate, self.asked = set(), set(), threading.Event(), []

    def open(self, server, *_args):
        return Backend(self, ServerConfig.from_dict(server).username)


class Backend:
    def __init__(self, server, login):
        self.server, self.login = server, login

    def get_channels(self):
        if self.login in self.server.held:
            self.server.gate.wait(10)
        if self.login in self.server.refused:
            raise RuntimeError('login refused')
        return [Channel(uuid=f'{self.login}-1', name=f'{self.login} only', number=1)]

    def list_channel_tags(self):
        return []

    list_channel_services = list_channel_tags

    def stream_url(self, channel, profile=None):
        self.server.asked.append((self.login, channel.name, profile))
        return f'http://192.0.2.9/{self.login}'

    def close(self):
        pass

    def __getattr__(self, name):
        if name.startswith('_') or name in ('synced_dvr_entries', 'take_channel_changes', 'metadata_disconnected', 'channel_snapshot'):
            raise AttributeError(name)

        def refuse(*_args, **_kwargs):
            raise RuntimeError(f'no {name} here')

        return refuse


class Window:
    def __init__(self, monkeypatch, tmp_path, names):
        self.server = Server()

        def prepare(ui):
            set_backend(monkeypatch, ui, self.server.open)
            # The tasks open a connection of their own. Never to the made-up address, which a network may accept and never answer.
            monkeypatch.setattr(sys.modules[ui.RecordingTasks.__module__], 'create_backend', self.server.open)
            monkeypatch.setattr(ui.ServerLogWatch, 'start', lambda self: None)
            # Nor may the look at its tuners, which the clean-up after each test would wait for.
            monkeypatch.setattr('tvhplayer.server_jobs.TunerUseFetch.start', lambda self: None)
            # The connection a channel is started again over takes the default.
            start = ui.ServerSession.__init__
            monkeypatch.setattr(start, '__defaults__', tuple(
                self.server.open if callable(value) else value for value in start.__defaults__))

        self.app, self.ui, self.window, self.player = _make_player(monkeypatch, tmp_path, prepare)
        self.said = []
        self.window.statusbar.showMessage = lambda text, *_args: self.said.append(text)
        logins = {'First': 'one', 'Second': 'two'}
        self.window._apply_servers([entry(name, logins[name]) for name in names])
        self.choose('First')

    def row(self, name):
        return next(row for row, server in enumerate(self.window.servers) if server['name'] == name)

    def entry(self, name):
        return self.window.servers[self.row(name)]

    def choose(self, name, wait=True):
        self.window.server_combo.setCurrentIndex(self.row(name))
        if wait:
            self.settle()

    def settle(self):
        self.app.processEvents()
        self.until(lambda: self.window._channel_fetch is None, 'the channel list')

    def until(self, done, what):
        _wait_until(self.app, done, what, timeout=10)

    def names(self):
        shown = self.window.channel_model
        rows = [shown.channel_at(row) for row in range(shown.rowCount())]
        assert [row.name for row in rows if row] == [channel.name for channel in self.window._channels]
        return [channel.name for channel in self.window._channels]

    def play(self):
        self.server.asked.clear()
        self.window.play_channel_by_data(self.window._channels[0])
        self.until(lambda: self.server.asked, 'asking for the stream')
        return self.server.asked[-1]

    def edit(self, which, **changes):
        servers = [dict(server) for server in self.window.servers]
        servers[self.row(which)].update(changes)
        self.window._apply_servers(servers)

    def close(self):
        self.server.gate.set()
        self.window._confirm_quit = lambda: True
        # Ends the watch of a channel that never starts, which the clean-up after each test would wait for.
        self.window.stop_playback()
        self.window.close()
        self.app.processEvents()


@pytest.fixture(params=[('First', 'Second'), ('Second', 'First')], ids=['first on top', 'second on top'])
def tv(monkeypatch, tmp_path, request):
    tv = Window(monkeypatch, tmp_path, request.param)
    yield tv
    tv.close()


def test_a_failed_switch_shows_nothing_of_the_other_account(tv):
    assert tv.names() == ['one only']
    tv.server.refused = {'two'}
    tv.choose('Second')
    assert tv.names() == [] and tv.said[-1] == 'Could not connect to Second'


def test_a_switch_shows_nothing_of_the_other_account_while_it_loads(tv):
    tv.server.held = {'two'}
    tv.choose('Second', wait=False)
    tv.app.processEvents()
    assert tv.names() == []
    # Back before it answered: the late answer changes nothing.
    tv.choose('First')
    tv.server.gate.set()
    tv.settle()
    assert tv.names() == ['one only'] and tv.window._channels_server == account_key(tv.entry('First'))


def test_a_failed_refresh_keeps_the_list_of_the_same_account(tv):
    tv.server.refused = {'one'}
    tv.window.fetch_channels(keep_place=True)
    tv.settle()
    assert tv.names() == ['one only'] and tv.said[-1].startswith('Could not refresh channels from First')


@pytest.mark.parametrize('name, login', [('First', 'one'), ('Second', 'two')])
def test_a_channel_starts_again_with_its_own_login(tv, name, login):
    tv.choose(name)
    assert tv.play()[0] == login
    source, channel = tv.window._playback_server, tv.window._playback_channel
    tv.choose('Second' if name == 'First' else 'First')
    tv.server.asked.clear()
    answers = []
    assert tv.window.ask_address(source, channel, lambda *answer: answers.append(answer))
    tv.until(lambda: answers, 'the address')
    assert [asked[0] for asked in tv.server.asked] == [login] and answers[0][1] is None


def test_the_address_alone_starts_nothing(tv):
    assert not tv.window.ask_address(URL, tv.window._channels[0], lambda *_answer: None)
    tv.window.watch_on(URL, 'one-1', 'one only')
    assert tv.window.current_server()['name'] == 'First' and tv.said[-1] == 'More than one TV source could have one only. Choose one first.'
    assert tv.window._playback_channel is None


def test_back_to_live_goes_to_the_account_of_the_channel(tv):
    tv.choose('Second')
    tv.play()
    tv.window.stop_playback()
    tv.choose('First')
    tv.server.asked.clear()
    tv.window.back_to_live()
    tv.until(lambda: tv.server.asked, 'the channel')
    assert tv.window.current_server()['name'] == 'Second' and tv.server.asked[-1][:2] == ('two', 'two only')


def test_profiles_and_recents_are_the_accounts_own(tv):
    tv.window._set_stream_profile('stream_profiles', 'low')
    assert tv.play() == ('one', 'one only', 'low')
    tv.choose('Second')
    assert tv.window._recent_keys() == [] and tv.play()[2] is None
    assert tv.window._recent_keys() == ['two-1']


def test_a_changed_login_that_fails_leaves_nothing_of_the_old_one(tv):
    before = tv.entry('First')['id']
    tv.server.refused = {'three'}
    tv.edit('First', username='three')
    tv.settle()
    assert tv.entry('First')['id'] == before and tv.window.current_server()['name'] == 'First'
    assert tv.names() == [] and tv.said[-1] == 'Could not connect to First'


def test_a_late_answer_for_the_old_login_is_not_used(tv):
    window = tv.window
    tv.server.held = {'one'}
    window.fetch_channels(keep_place=True)
    old = window._connection_name(tv.entry('First'))
    tv.edit('First', username='three')
    window._on_stream_profiles(old, ['old'], '')
    window._on_tuner_use(old, 'old')
    tv.server.gate.set()
    tv.settle()
    new = window._connection_name(tv.entry('First'))
    assert tv.names() == ['three only'] and new != old
    assert new not in window._stream_profiles_cache and new not in window._tuner_use


def test_a_rename_or_another_order_loads_nothing_again(tv):
    fetched = []
    tv.window.fetch_channels = lambda *_args, **_kwargs: fetched.append(1)
    tv.edit('First', name='Living room')
    tv.window._apply_servers(tv.window.servers[::-1])
    assert tv.window.current_server()['name'] == 'Living room' and not fetched and tv.names() == ['one only']


def test_a_duplicate_is_another_account(tv, monkeypatch):
    monkeypatch.setattr(tv.ui.TvSourcesDialog, '_test_server', lambda *_args, **_kwargs: None)
    dialog = tv.ui.TvSourcesDialog(tv.window)
    dialog.load_servers(tv.window.servers)
    dialog.applied.connect(tv.window._apply_servers)
    dialog.select_server(tv.entry('First'))
    dialog.duplicate_server()
    dialog.save_edit()
    ids = [server['id'] for server in tv.window.servers if not server.get('builtin')]
    assert len(set(ids)) == len(ids) == 3
    # Saving again keeps them, and the one in use stays in use.
    dialog._emit()
    assert [server['id'] for server in tv.window.servers if not server.get('builtin')] == ids
    assert tv.window.current_server()['name'] == 'First' and tv.names() == ['one only']
    dialog.close()
    dialog.deleteLater()


# Playlists imported to a server with several logins

def playlist(**more):
    return PlaylistSource('Sport', 'http://192.0.2.7/a.m3u', URL, network_uuid='net', update_every='6h',
                          last_updated=time.time() - 7 * 3600, **more)


def test_a_playlist_keeps_its_login_when_another_is_added(tmp_path):
    path = tmp_path / 'tvhplayer.conf'
    path.write_text(json.dumps({'servers': [entry('First', 'one')], 'playlists': [playlist().to_dict()]}))
    store = ConfigStore(path)
    first = store.servers[0]['id']
    assert store.data['playlists'][0]['login'] == first
    store.servers = with_server_ids([entry('Second', 'two'), *store.servers])
    store.save()
    assert ConfigStore(path).data['playlists'][0]['login'] == first


def test_a_playlist_of_a_shared_address_is_not_given_a_login():
    config = _normalize({'servers': [entry('First', 'one'), entry('Second', 'two')], 'playlists': [playlist().to_dict()]})
    assert config['playlists'][0]['login'] == ''


class Admin:
    """A server that only lets the login ``two`` change anything."""

    asked = []

    def __init__(self, server):
        self.login = server['username']

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        pass


@pytest.fixture
def updates(tv, monkeypatch):
    from tvhplayer.core.playlist import Playlist

    Admin.asked = []

    def sync(admin, _source, *_args, **_kwargs):
        Admin.asked.append(admin.login)
        if admin.login != 'two':
            raise TvhAuthError('not allowed')
        return SyncResult()

    module = sys.modules[tv.ui.PlaylistJob.__module__]
    monkeypatch.setattr(module, 'TvhAdmin', Admin)
    monkeypatch.setattr(module, 'sync_playlist', sync)
    monkeypatch.setattr(module, 'load_playlist', lambda *_args, **_kwargs: Playlist([]))
    monkeypatch.setattr(tv.window, 'after_playlist_sync', lambda *_args: None)
    tv.window._playlist_update_timer.stop()

    def update():
        tv.window._update_due_playlist()
        tv.until(lambda: not tv.window._playlist_jobs, 'the update')
        return Admin.asked

    return update


def test_an_automatic_update_uses_the_login_of_the_playlist(tv, updates):
    second = tv.entry('Second')['id']
    tv.window.store_playlist_source(playlist(login=second).to_dict())
    # Whatever is shown, and whichever is listed first.
    assert tv.window.current_server()['name'] == 'First'
    assert updates() == ['two']
    saved, = tv.window.playlist_sources()
    assert saved.login == second and time.time() - saved.last_updated < 60


def test_an_automatic_update_finds_the_login_that_may_and_remembers_it(tv, updates):
    tv.window.store_playlist_source(playlist().to_dict())
    asked = list(updates())
    if asked == ['one']:
        # Not an hour later.
        asked = list(updates())
    assert asked[-1] == 'two' and len(asked) <= 2
    assert tv.window.playlist_sources()[0].login == tv.entry('Second')['id']


def test_logins_that_all_fail_are_not_tried_again_at_once(tv, updates):
    tv.edit('Second', username='three')
    tv.window.store_playlist_source(playlist().to_dict())
    for _turn in range(4):
        updates()
    assert sorted(Admin.asked) == ['one', 'three']
    assert tv.window.playlist_sources()[0].login == ''


def test_a_known_login_that_fails_is_not_swapped_for_another(tv, updates):
    first = tv.entry('First')['id']
    tv.window.store_playlist_source(playlist(login=first).to_dict())
    updates()
    updates()
    assert Admin.asked == ['one'] and tv.window.playlist_sources()[0].login == first


def test_a_playlist_whose_login_was_removed_uses_the_one_left(tv):
    source = playlist(login='gone')
    tv.window._apply_servers([server for server in tv.window.servers if server['name'] != 'First'])
    tv.settle()
    assert tv.window.server_for_playlist(source)['name'] == 'Second'
    tv.window._apply_servers([])
    assert tv.window.server_for_playlist(source) is None
