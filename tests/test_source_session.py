import threading
from contextlib import nullcontext

import pytest

from builds import optional
from tvhplayer.core.errors import PlaylistError, TvhConnectionError
from tvhplayer.core.iptv_catalog import PAGE_SIZE
from tvhplayer.core.models import Channel, ChannelTag
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import (
    Capability, CatalogSnapshot, ServerSnapshot, SourceClosed, SourceSession, Stream,
)
from tvhplayer.core.direct_session import DirectSession, direct_info, direct_key

create_backend, = optional('core.backend', 'create_backend')
ServerSession, server_info = optional('core.server_session', 'ServerSession', 'server_info')

CHANNEL = Channel(uuid='one', name='One')


class Backend:
    def __init__(self, **answers):
        self.answers = answers
        self.closes = 0
        self.asked = []

    def _answer(self, name, default):
        self.asked.append(name)
        answer = self.answers.get(name, default)
        if isinstance(answer, Exception):
            raise answer
        return answer() if callable(answer) else answer

    def get_channels(self):
        return self._answer('channels', [CHANNEL])

    def list_channel_tags(self):
        return self._answer('tags', [ChannelTag('a', 'News'), ChannelTag('b', 'Off', enabled=False)])

    def list_channel_services(self):
        return self._answer('services', [{'uuid': 's'}])

    def stream_url(self, channel, profile=None):
        self.asked.append(profile)
        return self._answer('url', f'http://tv.invalid/{channel.uuid}')

    def close(self):
        self.closes += 1


class HugeSession(SourceSession):
    """A backend that is neither TVHeadend nor a playlist: one page, nothing else."""

    def __init__(self):
        super().__init__()
        self.asked, self.release = threading.Event(), threading.Event()

    def load(self, progress=None):
        self._check()
        first = [Channel(uuid=f'huge-{n}', name=f'TV {n}') for n in range(PAGE_SIZE)]
        return CatalogSnapshot('huge', 'r1', 50_000_000, first, lambda: nullcontext(self))

    def page(self, revision, after=0, **_query):
        return [(after + n + 1, Channel(uuid=f'huge-{after + n}', name=f'TV {after + n}'))
                for n in range(PAGE_SIZE)]

    def resolve(self, channel, profile=None):
        self.asked.set()
        assert self.release.wait(5)
        self._check()
        return Stream('https://huge.invalid/' + channel.uuid, {'X-Token': 'secret'})


@pytest.fixture
def playlist(tmp_path):
    path = tmp_path / 'tv.m3u'
    path.write_text('#EXTM3U\n#EXTINF:-1 group-title="News",One\n#EXTVLCOPT:http-user-agent=Box\n'
                    'https://test.invalid/user/secret/1\n')
    return PlaylistSource('Home', str(path), 'direct')


@pytest.fixture
def no_server(monkeypatch):
    def refuse(*_args):
        raise AssertionError('opened a TVHeadend connection')

    if ServerSession is None:
        return
    monkeypatch.setattr('tvhplayer.core.server_session.create_backend', refuse)
    monkeypatch.setattr('tvhplayer.core.http_backend.HttpBackend.__init__', refuse)
    monkeypatch.setattr('tvhplayer.core.htsp_backend.HtspBackend.__init__', refuse)


@pytest.mark.servers
def test_server_session_loads_and_resolves():
    backend = Backend()
    session = ServerSession({'url': 'http://tv.invalid'}, lambda server: backend, services=True)
    loaded = session.load()
    assert isinstance(loaded, ServerSnapshot)
    assert loaded.channels == [CHANNEL]
    assert [tag.name for tag in loaded.tags] == ['News']
    assert loaded.services == [{'uuid': 's'}]
    assert session.resolve(CHANNEL, '').url == 'http://tv.invalid/one'
    assert backend.asked[-2] is None
    session.close()
    session.close()
    assert backend.closes == 1
    with pytest.raises(SourceClosed):
        session.resolve(CHANNEL)


@pytest.mark.servers
def test_server_session_without_optional_answers():
    backend = Backend(tags=TvhConnectionError('no'), services=TvhConnectionError('no'))
    loaded = ServerSession({}, lambda server: backend, services=True).load()
    assert (loaded.channels, loaded.tags, loaded.services) == ([CHANNEL], [], [])
    backend = Backend()
    ServerSession({}, lambda server: backend).load()
    assert 'services' not in backend.asked


@pytest.mark.servers
def test_server_timeout_is_reported_not_treated_as_closed():
    session = ServerSession({}, lambda server: Backend(channels=TvhConnectionError('timed out')))
    with pytest.raises(TvhConnectionError, match='timed out'):
        session.load()


@pytest.mark.servers
def test_server_connection_that_opens_after_close_is_closed():
    backend = Backend()

    def opening(_server):
        session.close()
        return backend

    session = ServerSession({}, opening)
    with pytest.raises(SourceClosed):
        session.load()
    assert backend.closes == 1 and session.backend is None and not backend.asked


@pytest.mark.servers
def test_server_session_closed_while_channels_arrive():
    backend = Backend(channels=lambda: session.close() or [CHANNEL])
    session = ServerSession({}, lambda server: backend)
    with pytest.raises(SourceClosed):
        session.load()
    assert backend.closes == 1 and 'tags' not in backend.asked


@pytest.mark.servers
def test_detached_backend_outlives_its_session():
    backend = Backend()
    session = ServerSession({}, lambda server: backend)
    session.load()
    assert session.detach() is backend
    session.close()
    assert backend.closes == 0


def test_direct_session_needs_no_server(tmp_path, playlist, no_server):
    session = DirectSession(tmp_path / 'iptv', playlist)
    messages = []
    loaded = session.load(messages.append)
    channel, = loaded.first
    assert (loaded.size, channel.name, loaded.counts) == (1, 'One', {1: 1})
    assert loaded.group_ids == {'News': 1} and loaded.tags[0].name == 'News'
    assert loaded.owns(channel) and not loaded.owns(CHANNEL)
    with loaded.open() as reader:
        assert reader.page(loaded.revision)[0][1] == channel
    stream = session.resolve(channel)
    assert stream == Stream('https://test.invalid/user/secret/1', {'User-Agent': 'Box'})
    for shown in (stream, loaded, channel, direct_info(playlist), *messages):
        assert 'secret' not in repr(shown)
    session.close()
    session.close()
    with pytest.raises(SourceClosed):
        session.resolve(channel)
    with pytest.raises(SourceClosed):
        session.load()


def test_direct_session_closed_during_import_keeps_the_last_list(tmp_path, playlist, monkeypatch):
    first = DirectSession(tmp_path / 'iptv', playlist).load()
    session = DirectSession(tmp_path / 'iptv', playlist, refresh=True)

    def entries(_source, _saved, _playlist, cancelled):
        session.close()
        assert cancelled()
        yield

    monkeypatch.setattr('tvhplayer.core.catalog_import.read_source', entries)
    with pytest.raises(SourceClosed):
        session.load()
    again = DirectSession(tmp_path / 'iptv', playlist).load()
    assert (again.revision, again.first) == (first.revision, first.first)


def test_direct_session_failure_is_shown(tmp_path):
    missing = PlaylistSource('Gone', str(tmp_path / 'gone.m3u'), 'direct')
    with pytest.raises(PlaylistError):
        DirectSession(tmp_path / 'iptv', missing).load()


@pytest.mark.servers
def test_a_direct_playlist_never_reaches_the_server_factory(playlist):
    with pytest.raises(ValueError):
        create_backend({'url': direct_key(playlist)})


@pytest.mark.servers
def test_capabilities_are_known_before_opening(playlist):
    server = server_info({'name': 'Home', 'url': 'http://tv.invalid/'})
    # Everything but movies and series, which a server leaves out of a playlist it imports.
    assert server.key == 'http://tv.invalid'
    assert [item for item in Capability if not server.supports(item)] == [Capability.ON_DEMAND]
    direct = direct_info(playlist)
    assert direct.key == 'direct:' + playlist.state_id
    assert direct.capabilities == {Capability.GUIDE, Capability.LOCAL_RECORDING, Capability.CAST, Capability.ON_DEMAND}


def test_third_backend_is_read_by_the_page_and_drops_a_late_address(no_server):
    session = HugeSession()
    loaded = session.load()
    assert loaded.size == 50_000_000 and len(loaded.first) == PAGE_SIZE
    with loaded.open() as reader:
        assert len(reader.page(loaded.revision, 49_000_000)) == PAGE_SIZE
    results = []

    def resolve():
        try:
            results.append(session.resolve(loaded.first[0]))
        except SourceClosed as error:
            results.append(error)

    worker = threading.Thread(target=resolve)
    worker.start()
    assert session.asked.wait(5)
    session.close()
    session.release.set()
    worker.join(5)
    assert not worker.is_alive() and isinstance(results[0], SourceClosed)


def test_a_first_page_is_bounded():
    with pytest.raises(ValueError):
        CatalogSnapshot('huge', 'r1', 200, [CHANNEL] * (PAGE_SIZE + 1), lambda: None)
