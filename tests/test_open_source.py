from tvhplayer.core.open_source import OpenSource
from tvhplayer.core.source_session import SourceSession


class ServerSession(SourceSession):
    """As a server's: the connection is in it, and closed with it."""

    def __init__(self, _server, backend):
        super().__init__()
        self.backend = backend

    def load(self, progress=None):
        raise NotImplementedError

    resolve = load

    def close(self):
        super().close()
        backend, self.backend = self.backend, None
        if backend is not None:
            backend.close()


class Backend:
    def __init__(self, error=None):
        self.closes, self.error = 0, error

    def close(self):
        self.closes += 1
        if self.error:
            raise self.error


def test_what_was_open_is_closed_once_when_another_takes_its_place():
    first, second, owner = Backend(), Backend(), OpenSource()
    session = ServerSession({}, backend=first)
    owner.adopt(session, 'one')
    assert owner.backend is first and owner.name == 'one'
    # The same load told twice.
    owner.adopt(session, 'one')
    assert first.closes == 0
    owner.adopt(ServerSession({}, backend=second), 'two')
    assert first.closes == 1 and session.closed and owner.backend is second
    owner.close()
    owner.close()
    assert (first.closes, second.closes) == (1, 1)
    assert owner.session is owner.backend is owner.name is None


def test_a_broken_connection_does_not_keep_the_next_source_from_opening():
    broken, owner = Backend(OSError('gone')), OpenSource()
    owner.adopt(ServerSession({}, backend=broken), 'one')
    following = ServerSession({}, backend=Backend())
    owner.adopt(following, 'two')
    assert owner.session is following and broken.closes == 1
