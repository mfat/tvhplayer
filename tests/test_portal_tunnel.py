"""The way from the server's container to the portal helper. The relay runs here, not in a container."""

import functools
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest
import requests

from builds import needs_builtin

needs_builtin()

from tests.fake_portal import MAC, VIDEO, FakePortal
from tvhplayer.core.portal_tunnel import CHANNEL_PORT, WAITING, PortalTunnel, relay_script
from tvhplayer.core.stalker import portal_location
from tvhplayer.core.stalker_helper import PortalHelper

pytestmark = pytest.mark.alone

STATE = 'a' * 32
needs_perl = pytest.mark.skipif(sys.platform == 'win32' or not shutil.which('perl'), reason='the relay runs on Linux')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


class Way:
    """A portal, the helper, the tunnel and the relay."""

    def __init__(self, **options):
        self.portal = FakePortal(**options)
        self.relay_port, self.channel_port = free_port(), free_port()
        self.helper = PortalHelper(channel_port=self.channel_port)
        self.helper.set_accounts([{
            'source_type': 'stalker', 'state_id': STATE, 'location': portal_location(self.portal.address, MAC)}])
        self.helper.start()
        self.relays = []
        self.tunnel = self.new_tunnel()

    def new_tunnel(self):
        script = functools.partial(relay_script, relay_port=self.relay_port, channel_port=self.channel_port,
                                   relay_host='127.0.0.1')

        def popen(*args, **kwargs):
            self.relays.append(subprocess.Popen(*args, **kwargs))
            return self.relays[-1]

        return PortalTunnel(self.helper, ['perl', '-'], self.relay_port, script=script, popen=popen)

    def reached(self, timeout=10):
        return self.helper.wait_reached(lambda: False, timeout)

    def address(self, number=1):
        return self.helper.address(STATE, f'ffrt http://localhost/ch/{number}%3A2')

    def close(self):
        self.tunnel.stop()
        self.helper.stop()
        self.portal.close()
        for relay in self.relays:
            relay.wait(timeout=5)


@pytest.fixture
def way():
    made = []

    def make(**options):
        made.append(Way(**options))
        return made[-1]

    yield make
    for one in made:
        one.close()


def test_channels_hold_the_port_of_the_relay():
    helper = PortalHelper(channel_port=CHANNEL_PORT)
    helper.start()
    try:
        assert helper.port != CHANNEL_PORT
        assert helper.address(STATE, 'x').startswith(f'http://127.0.0.1:{CHANNEL_PORT}/portal/{STATE}/')
    finally:
        helper.stop()


def test_without_a_tunnel_there_is_nothing_to_wait_for():
    assert PortalHelper().wait_reached(lambda: False, 0)


def test_waiting_for_the_tunnel_ends_when_cancelled_or_late():
    helper = PortalHelper(channel_port=CHANNEL_PORT)
    assert not helper.wait_reached(lambda: True, 60)
    assert not helper.wait_reached(lambda: False, 0)


@needs_perl
def test_a_channel_is_answered_through_the_relay(way):
    one = way()
    one.tunnel.start()
    one.tunnel.start()
    assert one.reached()
    assert len(one.relays) == 1
    reply = requests.get(one.address(), timeout=10)
    assert reply.content == VIDEO


@needs_perl
def test_more_channels_than_waiting_connections_open_at_once(way):
    one = way()
    one.tunnel.start()
    assert one.reached()
    replies = []

    def read():
        reply = requests.get(one.address(), timeout=20, allow_redirects=False)
        replies.append(reply.status_code)

    threads = [threading.Thread(target=read) for _ in range(WAITING * 4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(replies) == WAITING * 4 and set(replies) <= {200, 302}


@needs_perl
def test_large_answers_arrive_whole_at_a_slow_reader(way):
    one = way(video=bytes(range(256)) * 80_000)
    one.tunnel.start()
    assert one.reached()
    with requests.get(one.address(), timeout=10, stream=True) as reply:
        time.sleep(0.5)
        assert reply.content == one.portal.options['video']


@needs_perl
def test_a_relay_that_ends_is_started_again(way):
    one = way()
    one.tunnel.start()
    assert one.reached()
    one.relays[0].kill()
    wait_for(lambda: len(one.relays) == 2)
    wait_for(lambda: requests_ok(one))


def requests_ok(one):
    try:
        return requests.get(one.address(), timeout=5).content == VIDEO
    except requests.RequestException:
        return False


@needs_perl
def test_the_relay_ends_with_the_tunnel_and_does_not_come_back(way):
    one = way()
    one.tunnel.start()
    assert one.reached()
    one.tunnel.stop()
    assert one.relays[0].wait(timeout=5) == 0
    assert not one.helper.reached.is_set()
    one.tunnel.start()
    time.sleep(0.3)
    assert len(one.relays) == 1


@needs_perl
def test_another_program_cannot_take_the_channels(way):
    one = way()
    one.tunnel.start()
    assert one.reached()
    with socket.create_connection(('127.0.0.1', one.relay_port), 5) as stranger:
        stranger.sendall(b'0' * 32 + b'\n')
        try:
            assert stranger.recv(10) == b''
        except ConnectionResetError:
            pass
    assert requests.get(one.address(), timeout=10).content == VIDEO


def test_a_port_that_accepts_without_a_relay_does_not_count():
    """WSL accepts on a published port before anything listens in the container."""
    helper = PortalHelper(channel_port=CHANNEL_PORT)
    with socket.create_server(('127.0.0.1', 0)) as server:
        closing = threading.Event()

        def accept():
            while not closing.is_set():
                try:
                    server.accept()[0].close()
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()

        def missing(*_args, **_kwargs):
            raise FileNotFoundError

        tunnel = PortalTunnel(helper, ['wslc'], server.getsockname()[1], popen=missing)
        tunnel.start()
        assert not helper.wait_reached(lambda: False, 0.5)
        tunnel.stop()
        closing.set()


def test_the_app_answers_on_the_connection_it_opened():
    """The app's side alone, so that it is tested on Windows too."""
    portal = FakePortal()
    helper = PortalHelper(channel_port=CHANNEL_PORT)
    helper.set_accounts([{
        'source_type': 'stalker', 'state_id': STATE, 'location': portal_location(portal.address, MAC)}])
    helper.start()

    def missing(*_args, **_kwargs):
        raise FileNotFoundError

    with socket.create_server(('127.0.0.1', 0)) as relay:
        relay.settimeout(10)
        tunnel = PortalTunnel(helper, ['wslc'], relay.getsockname()[1], popen=missing)
        tunnel.start()
        try:
            conn = relay.accept()[0]
            with conn:
                conn.settimeout(10)
                assert len(conn.recv(100)) == 33
                conn.sendall(b'ok\n')
                assert helper.wait_reached(lambda: False, 5)
                # It waits longer than one look at the connection takes.
                time.sleep(1.2)
                path = helper.address(STATE, 'ffrt http://localhost/ch/1%3A2').split(str(CHANNEL_PORT), 1)[1]
                conn.sendall(f'GET {path} HTTP/1.0\r\n\r\n'.encode())
                answer = b''
                while data := conn.recv(65536):
                    answer += data
            assert answer.startswith(b'HTTP/1.0 200') and answer.endswith(VIDEO)
        finally:
            tunnel.stop()
            helper.stop()
            portal.close()
