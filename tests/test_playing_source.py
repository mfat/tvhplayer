"""What plays keeps to its own source while another one is browsed: when it starts again, and on a television."""

import json
import types

import pytest

from tests import test_server_accounts as accounts
from tests.test_pyqt6_ui import _CastClient, _FakePlayer
from tvhplayer.core.chromecast import CastDevice
from tvhplayer.core.models import Channel
from tvhplayer.core.playlist_sync import PlaylistSource, account_key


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
        monkeypatch.setattr('tvhplayer.core.backend.create_backend', self.server.open)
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
        return self.window._source_info(self.sources[name]).key if name in self.sources else account_key(self.entry(name))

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
