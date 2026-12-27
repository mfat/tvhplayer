"""Name lookups for the server's container. The relay runs here, not in a container."""

import functools
import io
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

import pytest

from builds import needs_builtin

needs_builtin()

from tvhplayer.core.container_dns import MOST_WAITING, WORKERS, ContainerDns, answer, relay_script

needs_perl = pytest.mark.skipif(sys.platform == 'win32' or not shutil.which('perl'), reason='the relay runs on Linux')
FRAME = struct.Struct('>IH')
A, PTR, AAAA = 1, 12, 28


def ask(name='tv.example', kind=A, number=7, flags=0x0100, extra=b''):
    labels = b''.join(bytes([len(label)]) + label.encode() for label in name.split('.'))
    return struct.pack('>6H', number, flags, 1, 0, 0, 1 if extra else 0) + labels + b'\0' + struct.pack('>HH', kind, 1) + extra


def found(*addresses):
    def lookup(name, port, family, kind):
        return [(family, kind, 0, '', (address, 0)) for address in addresses]
    return lookup


def fails(number):
    def lookup(*_args):
        raise socket.gaierror(number, 'no')
    return lookup


def read(reply):
    number, flags, questions, answers, authority, additional = struct.unpack_from('>6H', reply)
    assert flags & 0x8080 == 0x8080 and (authority, additional) == (0, 0)
    return number, flags & 15, answers


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_an_address_is_answered_with_the_question_it_belongs_to():
    asked = []

    def lookup(name, port, family, kind):
        asked.append((name, family))
        return found('10.0.0.1', '10.0.0.1', '10.0.0.2')(name, port, family, kind)

    query = ask(extra=b'\0' + struct.pack('>HHIH', 41, 1232, 0, 0))
    reply = answer(query, lookup)
    assert asked == [(b'tv.example', socket.AF_INET)]
    assert read(reply) == (7, 0, 2)
    question = ask()[12:]
    assert reply[12:12 + len(question)] == question
    records = reply[12 + len(question):]
    assert [records[at + 12:at + 16] for at in (0, 16)] == [b'\x0a\0\0\1', b'\x0a\0\0\2']
    assert len(records) == 32


def test_an_ipv6_address_loses_its_zone():
    reply = answer(ask(kind=AAAA), found('fe80::1%12'))
    assert read(reply) == (7, 0, 1)
    assert reply.endswith(socket.inet_pton(socket.AF_INET6, 'fe80::1'))


@pytest.mark.parametrize('error,code', [
    (11001, 3), (socket.EAI_NONAME, 3),  # No such name: the container asks no one else.
    (11004, 0),                          # The name has no address of this kind.
    (11002, 2), (socket.EAI_AGAIN, 2),   # Windows could not tell: the next server may.
])
def test_windows_errors_become_what_a_resolver_understands(error, code):
    assert read(answer(ask(), fails(error))) == (7, code, 0)


def test_other_kinds_of_question_go_to_the_next_server():
    assert read(answer(ask(kind=PTR), pytest.fail)) == (7, 4, 0)
    assert read(answer(ask(flags=0x2900), pytest.fail)) == (7, 4, 0)


@pytest.mark.parametrize('query', [
    ask()[:-3], ask()[:14], ask()[:12] + b'\xc0\x0c' + b'\0\1\0\1', ask('a b.example'), ask('10%1'),
    struct.pack('>6H', 7, 0x100, 2, 0, 0, 0) + ask()[12:], struct.pack('>6H', 7, 0x100, 1, 0, 0, 0) + b'\0\0\1\0\1',
])
def test_a_damaged_question_never_reaches_windows(query):
    assert read(answer(query, pytest.fail)) == (7, 1, 0)


def test_what_is_not_a_question_is_ignored():
    assert answer(b'short', pytest.fail) is None
    assert answer(ask(flags=0x8180), pytest.fail) is None


def test_a_long_answer_fits_one_packet():
    many = [f'10.0.{high}.{low}' for high in range(4) for low in range(200)]
    for name in ('tv.example', '.'.join(['a' * 60] * 4)):
        reply = answer(ask(name), found(*many))
        assert 480 < len(reply) <= 512
        assert read(reply)[2] == (len(reply) - len(ask(name))) // 16


class Relay:
    """A process whose pipes the test holds."""

    def __init__(self):
        self.stdin = self
        self.stdout = self
        self.sent, self.ended = [], threading.Event()
        self.waiting, self.changed = io.BytesIO(), threading.Condition()

    def ask(self, tag, query):
        with self.changed:
            at = self.waiting.tell()
            self.waiting.seek(0, io.SEEK_END)
            self.waiting.write(FRAME.pack(tag, len(query)) + query)
            self.waiting.seek(at)
            self.changed.notify()

    def read(self, size):
        with self.changed:
            while True:
                data = self.waiting.read(size)
                if data or self.ended.is_set():
                    return data
                self.changed.wait(5)

    def write(self, data):
        if self.ended.is_set():
            raise BrokenPipeError
        self.sent.append(data)

    def flush(self):
        pass

    close = flush

    def kill(self):
        self.ended.set()
        with self.changed:
            self.changed.notify()

    def wait(self, timeout=None):
        return 0

    def answers(self):
        return {FRAME.unpack(data[:6])[0]: data[6:] for data in self.sent[1:]}


@pytest.fixture
def names():
    made, relays = [], []

    def make(lookup, popen=None):
        def start(*_args, **_kwargs):
            relays.append(Relay())
            return relays[-1]
        made.append(ContainerDns(['wslc'], popen=popen or start, lookup=lookup))
        return made[-1], relays

    yield make
    for one in made:
        one.stop()
    wait_for(lambda: not [t for t in threading.enumerate() if t.name.startswith('container-dns')])


def test_slow_names_do_not_hold_up_the_others(names):
    release = threading.Event()

    def lookup(name, *rest):
        if name.startswith(b'slow'):
            release.wait(10)
        return found('10.0.0.1')(name, *rest)

    one, relays = names(lookup)
    one.start()
    one.start()
    wait_for(lambda: relays)
    for tag in range(WORKERS - 1):
        relays[0].ask(tag, ask(f'slow{tag}.example'))
    relays[0].ask(99, ask('quick.example', number=5))
    wait_for(lambda: relays[0].answers())
    assert list(relays[0].answers()) == [99] and read(relays[0].answers()[99]) == (5, 0, 1)
    release.set()
    wait_for(lambda: len(relays[0].answers()) == WORKERS)
    assert len(relays) == 1


def test_a_burst_is_bounded_and_the_relay_goes_on(names):
    release = threading.Event()

    def lookup(*args):
        release.wait(10)
        return found('10.0.0.1')(*args)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    for tag in range(MOST_WAITING * 4):
        relays[0].ask(tag, ask(f'n{tag}.example'))
    wait_for(lambda: relays[0].waiting.tell() == len(relays[0].waiting.getvalue()))
    assert one._questions.qsize() <= MOST_WAITING
    release.set()
    wait_for(lambda: one._questions.empty())
    relays[0].ask(5000, ask())
    wait_for(lambda: 5000 in relays[0].answers())
    assert len(relays[0].answers()) <= MOST_WAITING + WORKERS + 1


@pytest.mark.parametrize('error', [None, 11001])
def test_repeated_questions_share_one_lookup_and_its_answer(names, error):
    release, asked = threading.Event(), []

    def lookup(*args):
        asked.append(args[0])
        release.wait(10)
        return (fails(error) if error else found('10.0.0.1'))(*args)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    for tag in range(MOST_WAITING * 2):
        relays[0].ask(tag, ask(number=tag))
    wait_for(lambda: relays[0].waiting.tell() == len(relays[0].waiting.getvalue()))
    release.set()
    wait_for(lambda: len(relays[0].answers()) >= MOST_WAITING - 1)
    relays[0].ask(9999, ask(number=9999))
    wait_for(lambda: 9999 in relays[0].answers())
    assert all(read(reply) == (tag, 3 if error else 0, 0 if error else 1) for tag, reply in relays[0].answers().items())
    assert asked == [b'tv.example']


def test_a_failure_of_windows_is_not_kept_and_an_old_answer_expires(names, monkeypatch):
    asked = []

    def lookup(name, *rest):
        asked.append(name)
        return (fails(11002) if name == b'later.example' else found('10.0.0.1'))(name, *rest)

    monkeypatch.setattr('tvhplayer.core.container_dns.KEEP_SECONDS', 0)
    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    for tag, name in enumerate(('later.example', 'later.example', 'tv.example', 'tv.example')):
        relays[0].ask(tag, ask(name))
        wait_for(lambda: tag in relays[0].answers())
        if tag == 1:
            monkeypatch.setattr('tvhplayer.core.container_dns.KEEP_SECONDS', 60)
            assert not one._kept
        if tag == 2:
            one._kept = {key: (0, reply) for key, (_until, reply) in one._kept.items()}
    assert len(asked) == 4


def test_kept_answers_are_bounded(names, monkeypatch):
    monkeypatch.setattr('tvhplayer.core.container_dns.MOST_KEPT', 8)
    one, relays = names(found('10.0.0.1'))
    one.start()
    wait_for(lambda: relays)
    for tag in range(100):
        relays[0].ask(tag, ask(f'n{tag}.example'))
    wait_for(lambda: len(relays[0].answers()) == 100)
    assert len(one._kept) == 8


def test_stopping_ends_the_relay_and_drops_a_late_answer(names):
    entered, release = threading.Event(), threading.Event()

    def lookup(*args):
        entered.set()
        release.wait(10)
        return found('10.0.0.1')(*args)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    relays[0].ask(1, ask())
    assert entered.wait(5)
    started = time.monotonic()
    one.stop()
    one.stop()
    assert time.monotonic() - started < 1
    assert relays[0].ended.is_set()
    release.set()
    one.start()
    time.sleep(0.05)
    assert not relays[0].answers() and len(relays) == 1


def test_a_relay_that_ends_is_replaced_and_gets_no_old_answers(names, monkeypatch):
    monkeypatch.setattr('tvhplayer.core.container_dns.RETRY_SECONDS', 0.01)
    release = threading.Event()

    def lookup(name, *rest):
        if name.startswith(b'old'):
            release.wait(10)
        return found('10.0.0.1')(name, *rest)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    relays[0].ask(1, ask('old.example'))
    wait_for(lambda: one._questions.empty())
    relays[0].kill()
    wait_for(lambda: len(relays) == 2)
    relays[1].ask(2, ask('new.example'))
    wait_for(lambda: relays[1].answers())
    release.set()
    time.sleep(0.05)
    assert list(relays[1].answers()) == [2]


def test_a_relay_that_cannot_start_is_tried_again_and_names_are_not_logged(names, monkeypatch, caplog):
    monkeypatch.setattr('tvhplayer.core.container_dns.RETRY_SECONDS', 0.01)
    tries = []

    def missing(*_args, **_kwargs):
        tries.append(1)
        raise FileNotFoundError('secret.example')

    one, _relays = names(found(), missing)
    one.start()
    wait_for(lambda: len(tries) > 2)
    assert 'FileNotFoundError' in caplog.text and 'secret' not in caplog.text


def test_an_unexpected_failure_costs_one_answer_only(names):
    def lookup(name, *rest):
        if name.startswith(b'bad'):
            raise RuntimeError
        return found('10.0.0.1')(name, *rest)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    for tag in range(WORKERS * 2):
        relays[0].ask(tag, ask(f'bad{tag}.example'))
    relays[0].ask(99, ask())
    wait_for(lambda: 99 in relays[0].answers())


# Stands for the Perl relay when it is behind: it sends every question before it reads an answer.
_BUSY_RELAY = """
import struct, sys
query = bytes.fromhex(sys.argv[1])
for tag in range(20000):
    sys.stdout.buffer.write(struct.pack('>IH', tag, len(query)) + query)
sys.stdout.buffer.flush()
sys.stderr.write('sent')
sys.stderr.close()
while sys.stdin.buffer.read1(65536):
    pass
"""


def test_a_relay_that_is_not_reading_does_not_stop_the_app_reading(names, tmp_path):
    """Each side waited for the other to read, and no name was looked up again."""
    script = tmp_path / 'relay.py'
    script.write_text(_BUSY_RELAY, encoding='utf-8')
    started = []

    def popen(_command, **options):
        options['stderr'] = subprocess.PIPE
        started.append(subprocess.Popen([sys.executable, str(script), ask().hex()], **options))
        return started[-1]

    one, _relays = names(found('10.0.0.1'), popen)
    one.start()
    wait_for(lambda: started)
    sent = []
    # Just the word: Python leaves its stderr open until the relay ends, and it ends only once it is stopped.
    reader = threading.Thread(target=lambda: sent.append(started[0].stderr.read(4)), daemon=True)
    reader.start()
    reader.join(20)
    before_the_stop = list(sent)
    one.stop()
    reader.join(5)
    started[0].stderr.close()
    assert before_the_stop == [b'sent'], 'the app stopped reading the relay'


@pytest.mark.parametrize('kind, lines', [(A, 1), (AAAA, 0)])
def test_a_name_windows_cannot_find_is_logged_once(kind, lines, caplog):
    # A name without an IPv6 address is no error.
    for _ in range(3):
        assert read(answer(ask(kind=kind), fails(11002)))[1] == 2
    logged = [record.getMessage() for record in caplog.records]
    assert len(logged) == lines
    if lines:
        assert logged[0].startswith("DNS error: ") and "'tv.example' (no DNS server answered)" in logged[0]


def test_questions_that_are_dropped_are_logged_once(names, caplog):
    release = threading.Event()

    def lookup(*rest):
        release.wait(10)
        return found('10.0.0.1')(*rest)

    one, relays = names(lookup)
    one.start()
    wait_for(lambda: relays)
    for number in range(WORKERS + MOST_WAITING + 50):
        relays[0].ask(number, ask(f'n{number}.example', number=number))
    wait_for(lambda: 'asks for more names' in caplog.text)
    release.set()
    assert caplog.text.count('asks for more names') == 1


@needs_perl
def test_a_slow_name_keeps_its_number_while_many_others_are_answered():
    """The relay used a number again after 1,024 questions, and a slow name's answer went to another asker."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    release = threading.Event()

    def lookup(name, *rest):
        if name.startswith((b'slow', b'later')):
            release.wait(30)
        return found('10.0.0.1')(name, *rest)

    one = ContainerDns(['wslc'], script=functools.partial(relay_script, port=port),
                       popen=lambda _command, **options: subprocess.Popen(['perl', '-'], **options), lookup=lookup)
    one.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as slow, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as quick, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as later:
            quick.settimeout(0.5)

            def answered(number):
                try:
                    quick.sendto(ask(number=number), ('127.0.0.1', port))
                    return read(quick.recv(512))[0] == number
                except OSError:  # Not listening yet.
                    time.sleep(0.05)
                    return False

            wait_for(lambda: answered(1))
            slow.sendto(ask('slow.example', number=1), ('127.0.0.1', port))
            wait_for(lambda: any(b'slow' in question for question in list(one._askers)))
            for number in range(1023):
                assert answered(number)
            later.sendto(ask('later.example', number=2), ('127.0.0.1', port))
            wait_for(lambda: any(b'later' in question for question in list(one._askers)))
            release.set()
            for sock, number in ((slow, 1), (later, 2)):
                sock.settimeout(5)
                assert read(sock.recv(512))[0] == number
    finally:
        release.set()
        one.stop()


@needs_perl
def test_questions_reach_the_app_through_the_real_relay(names):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    processes = []

    def popen(_command, **options):
        processes.append(subprocess.Popen(['perl', '-'], **options))
        return processes[-1]

    one = ContainerDns(['wslc'], script=functools.partial(relay_script, port=port), popen=popen,
                       lookup=found('10.0.0.1'))
    one.start()
    try:
        socks = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(20)]
        waiting = dict(enumerate(socks))
        deadline = time.monotonic() + 10
        while waiting and time.monotonic() < deadline:
            for number, sock in list(waiting.items()):
                sock.settimeout(0.5)
                try:
                    sock.sendto(ask(f'n{number}.example', number=number), ('127.0.0.1', port))
                    reply = sock.recv(512)
                except OSError:  # Not listening yet.
                    time.sleep(0.05)
                    continue
                assert read(reply) == (number, 0, 1) and f'n{number}'.encode() in reply
                del waiting[number]
        assert not waiting
    finally:
        one.stop()
        for sock in socks:
            sock.close()
    assert processes[0].wait(5) is not None
