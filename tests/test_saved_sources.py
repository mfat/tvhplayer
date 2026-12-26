"""Which source is chosen, and what the settings keep of those that cannot be used now (#113)."""

import json

import pytest

from tvhplayer.core import config as config_module
from tvhplayer.core.config import ConfigStore
from tvhplayer.core.saved_servers import account_key, set_aside, with_set_aside
from tests.test_pyqt6_ui import _make_player

ATTIC, NAS = {'name': 'Attic', 'url': 'http://nas.invalid:9981', 'id': 'a' * 32}, {
    'name': 'NAS', 'url': 'http://nas.invalid:9981', 'username': 'me', 'password': 'pw', 'id': 'b' * 32}
BUILTIN = {'name': 'Built-in Server', 'builtin': True, 'url': '', 'audio_language': 'fa'}
LIST = {'name': 'Home', 'location': '/tmp/home.m3u', 'state_id': 'c' * 32}


def write(tmp_path, **settings):
    path = tmp_path / 'tvhplayer.conf'
    path.write_text(json.dumps(settings), encoding='utf-8')
    return path


def saved(tmp_path):
    return json.loads((tmp_path / 'tvhplayer.conf').read_text(encoding='utf-8'))


@pytest.mark.parametrize('settings, key', (
    ({'last_server': 1}, 'server:' + 'b' * 32),
    ({'last_server': 2}, 'builtin'),
    ({'last_server': -1, 'last_direct': 'c' * 32}, 'direct:' + 'c' * 32),
    ({'last_server': 9}, ''),
    ({'last_server': 'x'}, 'server:' + 'a' * 32),
    ({'last_server': -1}, ''),
    ({'last_server': -1, 'selected_source': 'server:gone'}, ''),
    ({'last_server': -1, 'selected_source': 'aerial:roof'}, 'aerial:roof'),
    ({'last_server': -1, 'selected_source': 3}, ''),
))
def test_an_earlier_choice_gets_the_name_of_its_source(tmp_path, settings, key):
    path = write(tmp_path, servers=[ATTIC, NAS, BUILTIN], direct_playlists=[LIST], **settings)
    store = ConfigStore(path)
    assert store.data['selected_source'] == key
    store.save()
    assert ConfigStore(path).data['selected_source'] == key


def test_an_earlier_version_used_in_between_is_believed(tmp_path):
    path = write(tmp_path, servers=[ATTIC, NAS], last_server=1, settings_version=2, selected_source='server:' + 'a' * 32)
    assert ConfigStore(path).data['selected_source'] == 'server:' + 'b' * 32


def test_the_earlier_settings_are_kept_once(tmp_path):
    path = write(tmp_path, servers=[NAS], last_server=0)
    before = path.read_text(encoding='utf-8')
    copy = tmp_path / 'tvhplayer.conf.v1'
    store = ConfigStore(path)
    assert not copy.exists(), 'reading changes nothing'
    store.save()
    store.data['volume'] = 7
    store.save()
    assert copy.read_text(encoding='utf-8') == before
    # Put back and migrated again, it gives the same, and the copy stays.
    path.write_text(before, encoding='utf-8')
    again = ConfigStore(path)
    again.save()
    assert again.data['selected_source'] == 'server:' + 'b' * 32
    assert copy.read_text(encoding='utf-8') == before


def test_an_interrupted_migration_leaves_the_settings_and_is_tried_again(tmp_path, monkeypatch):
    path = write(tmp_path, servers=[NAS], last_server=0)
    before = path.read_text(encoding='utf-8')
    real = config_module._write_file

    def full(target, text):
        raise OSError(28, 'No space left on device')

    store = ConfigStore(path)
    monkeypatch.setattr(config_module, '_write_file', full)
    with pytest.raises(OSError):
        store.save()
    assert path.read_text(encoding='utf-8') == before and not (tmp_path / 'tvhplayer.conf.v1').exists()
    monkeypatch.setattr(config_module, '_write_file', real)
    store.save()
    assert (tmp_path / 'tvhplayer.conf.v1').read_text(encoding='utf-8') == before
    assert saved(tmp_path)['settings_version'] == config_module.SETTINGS_VERSION


def test_a_copied_playlist_gets_its_own_id(tmp_path):
    path = write(tmp_path, direct_playlists=[LIST, dict(LIST, name='Copy'), 'broken', {'name': 'None', 'location': 'x'}])
    first, copy, none = ConfigStore(path).data['direct_playlists']
    assert first['state_id'] == LIST['state_id']
    assert len({first['state_id'], copy['state_id'], none['state_id']}) == 3


def test_servers_set_aside_come_back_in_their_places():
    everything = [ATTIC, BUILTIN, NAS]
    aside = set_aside(everything, [ATTIC, NAS])
    assert with_set_aside([ATTIC, NAS], aside) == everything
    # Edited meanwhile: one removed, one renamed.
    assert [server['name'] for server in with_set_aside([dict(NAS, name='Box')], aside)] == ['Box', 'Built-in Server']
    assert with_set_aside(everything, aside) == everything
    assert with_set_aside([], set_aside(everything, [])) == everything


@pytest.mark.servers
@pytest.mark.parametrize('chosen, shown', ((0, None), (2, 'NAS')))
def test_the_built_in_server_outlives_a_run_without_it(monkeypatch, tmp_path, chosen, shown):
    """Its languages, and that it was chosen, were lost by the first save."""
    write(tmp_path, servers=[BUILTIN, ATTIC, NAS], last_server=chosen,
          playlists=[{'name': 'TV', 'location': '/tmp/tv.m3u', 'server': 'builtin', 'state_id': 'd' * 32}])

    def prepare(ui):
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)
        monkeypatch.setattr(ui.ChannelFetch, 'start', lambda self: None)

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        assert [server['name'] for server in window.servers] == ['Attic', 'NAS']
        assert (window.current_server() or {}).get('name') == shown
        window.save_config()
        window._apply_servers([dict(server, name='Loft') if server['name'] == 'Attic' else server for server in window.servers])
        assert [server['name'] for server in window.servers] == ['Loft', 'NAS']
        window.config_store.flush(5)
        settings = saved(tmp_path)
        assert [server['name'] for server in settings['servers']] == ['Built-in Server', 'Loft', 'NAS']
        assert settings['servers'][0]['audio_language'] == 'fa'
        assert settings['playlists'][0]['server'] == 'builtin'
        if shown:
            assert settings['selected_source'] == account_key(NAS) and settings['last_server'] == 2
    finally:
        window.close()
        app.processEvents()


@pytest.mark.servers
def test_the_choice_waits_for_its_server_until_another_is_made(monkeypatch, tmp_path):
    write(tmp_path, servers=[BUILTIN, NAS], last_server=0)

    def prepare(ui):
        monkeypatch.setattr(ui, 'platform_supports_builtin', lambda: False)
        monkeypatch.setattr(ui.ChannelFetch, 'start', lambda self: None)

    app, _ui, window, _player = _make_player(monkeypatch, tmp_path, prepare)
    try:
        window.save_config()
        assert window.config['selected_source'] == 'builtin' and window.config['last_server'] == 0
        window.server_combo.setCurrentIndex(0)
        assert window.config['selected_source'] == account_key(NAS) and window.config['last_server'] == 1
    finally:
        window.close()
        app.processEvents()
