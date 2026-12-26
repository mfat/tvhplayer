"""What plays keeps to its own source while another one is browsed: when it starts again, and on a television."""

import json
import types

import pytest

from builds import needs_servers

needs_servers()

from tests import test_server_accounts as accounts
from tests.test_pyqt6_ui import _CastClient, _FakePlayer
from tvhplayer.core.chromecast import CastDevice
from tvhplayer.core.models import Channel
from tvhplayer.core.saved_servers import account_key
from tvhplayer.core.playlist_source import PlaylistSource


class Player(_FakePlayer):
    """``log`` has the languages and addresses it was given, in order."""

    def __init__(self):
        super().__init__()
        self.log = []

    def set_languages(self, audio, subtitles):
        self.log.append((audio, subtitles))

    def play(self, url, headers=None, start=0):
        self.log.append(url)
        self._playing = True

    def detach(self):
        pass

    def close(self):
        pass


class Relay:
    def inspect(self):
        return 'video/mp4'

    def close(self):
        pass


class Window(accounts.Window):
    """The servers First and Second, whose channels have the same ID, and the playlists A and B."""

    def __init__(self, monkeypatch, tmp_path):
        monkeypatch.setattr('tvhplayer.core.chromecast._pychromecast', types.SimpleNamespace())
        monkeypatch.setattr(accounts.Backend, 'get_channels',
                            lambda self: [Channel(uuid='same', name=f'{self.login} only', number=1)])
        super().__init__(monkeypatch, tmp_path, ('First', 'Second'))
        monkeypatch.setattr('tvhplayer.core.tvheadend.create_backend', self.server.open)
        window, manager = self.window, self.window.cast_manager
        window.config['find_guides'] = False
        window._confirm_quit = lambda: True
        self.player = self.fresh(self.player)
        monkeypatch.setattr(window, '_new_player', Player)
        # The television: work for its threads waits until ``work``, and what it is told to load is in ``loaded``.
        self.queue, self.loaded = [], []
        monkeypatch.setattr(manager, '_submit', lambda function, *args, worker=None: self.queue.append((function, args)))
        monkeypatch.setattr(manager, '_relay_factory', self.relay)
        self.sources = {}
        for name in 'AB':
            path = tmp_path / f'{name}.m3u'
            path.write_text(f'#EXTM3U\n#EXTINF:-1,{name} one\nhttps://{name}.invalid/1\n#EXTINF:-1,{name} two\nhttps://{name}.invalid/2\n')
            self.sources[name] = PlaylistSource(name, str(path), 'direct')
            window.open_direct_playlist(self.sources[name])
            self.settle()

    @staticmethod
    def fresh(player):
        """The first player, made by _make_player, records as the others do."""
        player.__class__, player.log = Player, []
        return player

    @staticmethod
    def relay(url, _host, headers=None):
        relay = Relay()
        relay.url = 'relay:' + url
        return relay

    def settle(self):
        self.until(lambda: self.window._channel_fetch is None and not self.window.direct.workers.waiting, 'the channel list')

    def key(self, name):
        return self.window.playlists.info(self.sources[name]).key if name in self.sources else account_key(self.entry(name))

    def browse(self, name):
        if name in self.sources:
            row = len(self.window.servers) + self.window._direct_sources.index(self.sources[name])
        else:
            row = self.row(name)
        self.window.server_combo.setCurrentIndex(row)
        self.settle()
        assert self.window._channels_server == self.key(name)

    def watch(self, name, row=0):
        """Browse ``name`` and play a channel of it in the selected pane."""
        self.browse(name)
        player = self.window.player
        player.log.clear()
        self.window.play_channel_by_data(self.window.channel_model.channel_at(row))
        self.until(lambda: len(player.log) == 2, 'the channel')
        player._events.handlers['playing'](None)
        assert self.window._playback_active
        return self.window.split.selected

    def ends(self, pane):
        """The stream ends by itself, and the wait before it is started again is over."""
        pane.player.log.clear()
        pane.player._playing = False
        pane.player._events.handlers['ended'](None)
        assert pane.retry.isActive()
        pane.retry.stop()
        pane.retry.timeout.emit()

    def connect(self):
        manager = self.window.cast_manager
        status = types.SimpleNamespace(volume_level=0.4, volume_muted=False)
        self.queue.clear()
        manager._connected(manager._connection, _CastClient(status), CastDevice('t', 'Living room', '', '192.0.2.50'))

    def asked(self):
        """What the television was asked for: ``(server or None, title)``."""
        found = []
        for function, args in self.queue:
            if function.__name__ == '_prepare_channel':
                found.append((args[4]['name'], args[5].name))
            elif function.__name__ == '_prepare_stream':
                found.append((None, args[5]))
        return found

    def work(self):
        while self.queue:
            function, args = self.queue.pop(0)
            if function.__name__ == '_send_load':
                self.loaded.append(args[3])
            elif function.__name__.startswith('_prepare'):
                function(*args)
            self.app.processEvents()

    def add_pane(self):
        split = self.window.split
        split._forget_grid()
        pane = split._open()
        split.select(pane)
        return pane


@pytest.fixture
def tv(monkeypatch, tmp_path):
    tv = Window(monkeypatch, tmp_path)
    yield tv
    tv.close()


# A live channel that is started again


def speak(tv, name, audio=None, subtitles=None):
    window = tv.window
    server = window.playlist_languages(tv.sources[name]) if name in tv.sources else tv.entry(name)
    window.set_server_language(server, 'audio_language', audio)
    window.set_server_language(server, 'subtitle_language', subtitles)


@pytest.mark.parametrize('behind', [False, True])
@pytest.mark.parametrize('plays, browsed', [('A', 'A'), ('A', 'B'), ('A', 'First'), ('First', 'A'), ('First', 'Second')])
def test_a_channel_starts_again_in_its_own_languages(tv, plays, browsed, behind):
    speak(tv, plays, 'es', 'fr')
    if browsed != plays:
        speak(tv, browsed, 'de', 'off')
    pane = tv.watch(plays)
    first = list(pane.player.log)
    assert first[0] == ('es', 'fr')
    if behind:
        tv.add_pane()
    tv.browse(browsed)
    tv.ends(pane)
    tv.until(lambda: pane.player.log, 'the channel again')
    assert pane.player.log == first


def test_languages_that_a_source_leaves_open_are_those_in_settings(tv):
    tv.window.config.update(audio_language='it', subtitle_language='en')
    speak(tv, 'A', subtitles='fr')
    speak(tv, 'B', 'de', 'off')
    pane = tv.watch('A')
    tv.browse('B')
    tv.ends(pane)
    tv.until(lambda: pane.player.log, 'the channel again')
    assert pane.player.log[0] == ('it', 'fr')


@pytest.fixture
def held(tv, monkeypatch):
    """The answers of ``ask_address`` wait for the test."""
    answers = []
    ask = tv.window.ask_address
    monkeypatch.setattr(tv.window, 'ask_address', lambda key, channel, answered: ask(
        key, channel, lambda *answer: answers.append(lambda: answered(*answer))))
    return answers


@pytest.mark.parametrize('behind', [False, True])
def test_another_source_chosen_while_it_is_asked_changes_nothing(tv, held, behind):
    speak(tv, 'A', 'es', 'fr')
    speak(tv, 'B', 'de', 'off')
    pane = tv.watch('A')
    if behind:
        tv.add_pane()
    tv.ends(pane)
    tv.until(lambda: held, 'the answer')
    tv.browse('B')
    held.pop()()
    assert pane.player.log == [('es', 'fr'), 'https://A.invalid/1']


@pytest.mark.parametrize('behind', [False, True])
def test_a_source_removed_while_it_is_asked_does_not_play(tv, held, behind):
    pane = tv.watch('A')
    if behind:
        tv.add_pane()
    tv.browse('B')
    tv.ends(pane)
    tv.until(lambda: held, 'the answer')
    tv.window.remove_direct_source(tv.sources['A'])
    held.pop()()
    assert pane.player.log == [] and not pane.retry.isActive() and not tv.window.split.is_busy(pane)


def test_the_first_address_for_a_pane_left_meanwhile_has_its_own_languages(tv):
    speak(tv, 'A', 'es', 'fr')
    speak(tv, 'B', 'de', 'off')
    tv.browse('A')
    window = tv.window
    pane = window.split.selected
    window._resolve_stream = lambda channel, profile: None
    window.play_channel_by_data(window.channel_model.channel_at(0))
    tv.add_pane()
    tv.browse('B')
    window.split.play_behind(pane, 'https://A.invalid/1')
    assert pane.player.log == [('es', 'fr'), 'https://A.invalid/1']


# A television


@pytest.mark.parametrize('plays, browsed, address', [
    ('A', 'A', 'https://A.invalid/1'), ('A', 'B', 'https://A.invalid/1'), ('A', 'First', 'https://A.invalid/1'),
    ('First', 'First', 'http://192.0.2.9/one'), ('First', 'A', 'http://192.0.2.9/one'), ('First', 'Second', 'http://192.0.2.9/one'),
])
def test_the_television_gets_the_channel_that_plays_from_its_own_source(tv, plays, browsed, address):
    window = tv.window
    window.config['cast_profiles'] = {tv.key('First'): 'low', tv.key('Second'): 'high'}
    tv.watch(browsed)
    tv.watch(plays)
    name = window._playback_channel.name
    tv.browse(browsed)
    recent = json.dumps(window.config['recent_channels'])
    tv.server.asked.clear()
    tv.connect()
    server = plays if plays == 'First' else None
    assert tv.asked() == [(server, name)]
    assert not tv.player.is_playing() and window._awaiting_playback and window._playback_server == tv.key(plays)
    tv.work()
    assert tv.loaded == ['relay:' + address]
    assert tv.server.asked == ([('one', name, 'low')] if server else [])
    # The list stays where it was, and so does what was watched there.
    assert window._channels_server == tv.key(browsed) and json.dumps(window.config['recent_channels']) == recent
    assert window.config['last_channel']['server'] == tv.key(plays) and window.config['last_channel']['name'] == name


def test_the_television_gets_it_while_another_list_still_loads(tv):
    tv.watch('First')
    tv.server.held = {'two'}
    tv.choose('Second', wait=False)
    tv.connect()
    assert tv.asked() == [('First', 'one only')]
    tv.server.gate.set()
    tv.settle()
    tv.work()
    assert tv.loaded == ['relay:http://192.0.2.9/one'] and tv.window._channels_server == tv.key('Second')


def test_the_television_gets_the_selected_pane(tv):
    first = tv.watch('A')
    tv.add_pane()
    tv.watch('First')
    tv.window.split.select(first)
    tv.browse('B')
    tv.connect()
    assert tv.window.split.panes == [first] and tv.asked() == [(None, 'A one')]


def test_a_channel_that_is_started_again_goes_to_the_television(tv, held):
    pane = tv.watch('A')
    tv.browse('B')
    tv.ends(pane)
    tv.until(lambda: held, 'the answer')
    tv.connect()
    held.pop()()
    assert pane.player.log == [] and tv.asked() == [(None, 'A one')]


def test_nothing_that_plays_leaves_the_television_waiting(tv):
    tv.browse('B')
    tv.connect()
    assert tv.asked() == [] and tv.said[-1] == 'Connected to Living room; the next channel will play there'


@pytest.mark.parametrize('plays, browsed', [('A', 'B'), ('A', 'First'), ('First', 'A'), ('First', 'Second')])
def test_a_removed_source_is_said_and_no_other_is_tried(tv, plays, browsed):
    window = tv.window
    tv.watch(plays)
    name = window._playback_channel.name
    tv.browse(browsed)
    if plays in tv.sources:
        window.remove_direct_source(tv.sources[plays])
    else:
        window._apply_servers([server for server in window.servers if server['name'] != plays])
    tv.settle()
    recent, last = json.dumps(window.config['recent_channels']), dict(window.config['last_channel'])
    tv.connect()
    assert tv.asked() == [] and tv.said[-1] == f'The source of {name} is no longer among your TV sources.'
    # The buttons are the television's now: nothing plays on here.
    assert not tv.player.is_playing() and not window._playback_active and not window._awaiting_playback
    assert json.dumps(window.config['recent_channels']) == recent and window.config['last_channel'] == last
    assert window._channels_server == tv.key(browsed)


def test_a_provider_without_a_free_stream_is_not_asked(tv):
    tv.sources['A'].max_streams = 1
    tv.watch('A')
    tv.browse('B')
    tv.window.direct.recordings.recording_count = lambda source: int(source == tv.sources['A'].state_id)
    tv.connect()
    assert tv.asked() == [] and tv.said[-1] == 'Your provider allows one stream at a time. A recording is using it.'
    assert not tv.player.is_playing()


def test_a_source_removed_before_its_address_is_known_is_not_read_again(tv):
    tv.watch('A')
    tv.browse('B')
    tv.connect()
    tv.window.remove_direct_source(tv.sources['A'])
    tv.settle()
    files = sorted(tv.window.direct.directory.iterdir())
    tv.work()
    assert tv.loaded == [] and sorted(tv.window.direct.directory.iterdir()) == files
    assert tv.said[-1] == 'Chromecast: Could not open this channel.' and not tv.window._awaiting_playback


@pytest.mark.parametrize('plays', ['A', 'First'])
@pytest.mark.parametrize('what', ['disconnect', 'stop', 'another', 'close'])
def test_what_is_done_meanwhile_ends_the_handoff(tv, plays, what):
    window = tv.window
    tv.watch(plays)
    tv.browse('B')
    tv.connect()
    assert len(tv.asked()) == 1
    if what == 'disconnect':
        window._disconnect_cast()
    elif what == 'stop':
        window.stop_playback()
    elif what == 'another':
        window.play_channel_by_data(window.channel_model.channel_at(1))
    else:
        window.cast_manager.close()
    tv.work()
    assert tv.loaded == (['relay:https://B.invalid/2'] if what == 'another' else [])


def test_an_address_for_this_computer_that_comes_late_is_not_played(tv):
    window = tv.window
    tv.browse('A')
    window.play_channel_by_data(window.channel_model.channel_at(0))
    asked = window._play_generation
    tv.connect()
    assert window.split.started_as(asked) is None and tv.asked() == [(None, 'A one')]
    tv.until(lambda: not window._server_calls, 'the late address')
    assert tv.player.log == [] and window._awaiting_playback
