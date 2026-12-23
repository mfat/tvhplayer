"""Looks up names through Windows for the server's container. No Qt imports.

On Windows 10, WSLc cannot do it. A name server that is also the network's
gateway, such as a home router or a VPN, is not asked by WSL: it calls the
Windows function DnsQueryRaw instead, which Windows 10 does not have, and the
container is told that the server failed.

So a small relay in the container listens where its resolver asks first,
127.0.0.1:53. It passes each question to the app through the pipes of
``wslc exec -i``, and the app asks Windows, as any other program would: the
hosts file, a VPN that was connected later and Windows' own cache all count.
No port is published. The container's other name servers stay behind this one,
for when the relay does not run.

The relay is written in Perl because the server's image already has it. It
ends with ``wslc exec``.
"""

from __future__ import annotations

import logging
import queue
import socket
import struct
import subprocess
import threading
import time

from .dns_errors import NO_ADDRESS_CODES, NO_NAME_CODES, REPEAT_SECONDS, reason_words, report

log = logging.getLogger('tvhplayer.dns')

RELAY_ADDRESS = '127.0.0.1'
RELAY_PORT = 53
# Windows may take several seconds over one name; the others do not wait for it.
WORKERS = 16
MOST_WAITING = 256
MOST_REPLIES = 1024
RETRY_SECONDS = 1
LONGEST_RETRY_SECONDS = 30
TTL = 5
# Longer than Windows takes over any name.
FORGET_SECONDS = 60
# Windows keeps the real lifetimes. This only spares it the repeats of one
# program that tries again: about a name that does not exist, Windows may need
# 12 s, and a resolver asks twice in that time.
KEEP_SECONDS = 10
MOST_KEPT = 512

FORMAT_ERROR, SERVER_FAILURE, NO_SUCH_NAME, NOT_IMPLEMENTED = 1, 2, 3, 4
_TYPES = {1: socket.AF_INET, 28: socket.AF_INET6}
_LARGEST_ANSWER = 512
_FRAME = struct.Struct('>IH')

_RELAY = r'''
use strict; use warnings;
use IO::Socket::INET; use IO::Select;
$SIG{PIPE} = 'IGNORE';
binmode STDIN; binmode STDOUT;
my $names = IO::Socket::INET->new(LocalAddr => '@ADDRESS@', LocalPort => @PORT@, Proto => 'udp') || exit 3;
# Who asked, by a number that is not used again while the answer is awaited.
# The app may leave a question unanswered, so old ones are forgotten.
my ($tag, $in, $swept, %from) = (0, '', time);
my $both = IO::Select->new($names, \*STDIN);
while (1) {
    for my $one ($both->can_read) {
        if ($one == $names) {
            my $who = $names->recv(my $question, 4096);
            next if !defined $who || !length $question;
            if (time - $swept >= 10) {
                $swept = time;
                delete @from{grep { $swept - $from{$_}[1] > @FORGET@ } keys %from};
            }
            next if keys %from >= 65536;
            do { $tag = ($tag + 1) & 0xFFFFFFFF } while exists $from{$tag};
            $from{$tag} = [$who, time];
            my $frame = pack('Nn', $tag, length $question) . $question;
            while (length $frame) {
                my $sent = syswrite(STDOUT, $frame);
                exit 0 if !defined $sent;
                substr($frame, 0, $sent, '');
            }
            next;
        }
        sysread(STDIN, $in, 65536, length $in) or exit 0;
        while (length $in >= 6) {
            my ($number, $size) = unpack('Nn', $in);
            last if length $in < 6 + $size;
            my $answer = substr($in, 6, $size);
            substr($in, 0, 6 + $size, '');
            my $asked = delete $from{$number};
            $names->send($answer, 0, $asked->[0]) if $asked;
        }
    }
}
__END__
'''


def relay_script(address=RELAY_ADDRESS, port=RELAY_PORT):
    text = _RELAY.lstrip()
    for name, value in (('ADDRESS', address), ('PORT', port), ('FORGET', FORGET_SECONDS)):
        text = text.replace(f'@{name}@', str(value))
    return text


def _question(query):
    """The name, type and end of the only question in ``query``."""
    labels, at = [], 12
    while True:
        size = query[at]
        at += 1
        if not size:
            break
        label = query[at:at + size]
        # A pointer has no place in a question. The rest never names a host,
        # and Windows would read some of it as something else.
        if size > 63 or len(label) != size or not all(33 <= c < 127 and c not in b'.%:/' for c in label):
            raise ValueError('Not a host name')
        labels.append(label)
        at += size
    kind, group = struct.unpack_from('>HH', query, at)
    if not labels or group != 1:
        raise ValueError('Not a host name')
    return b'.'.join(labels), kind, at + 4


def _failed(name, family, reason):
    # Windows says "no such name" for the missing IPv6 address of a good name too.
    if family == socket.AF_INET:
        report('Windows, asked by the built-in server,', name.decode('ascii'), reason,
               'Check the address, the internet connection, the VPN and the DNS settings of Windows.')


def answer(query, lookup=socket.getaddrinfo):
    """The reply to one DNS question, or None for what is not a question."""
    if len(query) < 12:
        return None
    number, flags, questions = struct.unpack_from('>HHH', query)
    if flags & 0x8000:
        return None

    def reply(code, question=b'', records=()):
        # A response, with recursion as asked for and available.
        header = struct.pack('>6H', number, 0x8080 | flags & 0x7900 | code, 1 if question else 0, len(records), 0, 0)
        return header + question + b''.join(records)

    if flags & 0x7800:
        return reply(NOT_IMPLEMENTED)
    try:
        if questions != 1:
            raise ValueError('Not one question')
        name, kind, end = _question(query)
    except (ValueError, IndexError, struct.error):
        return reply(FORMAT_ERROR)
    question = query[12:end]
    family = _TYPES.get(kind)
    if family is None:
        return reply(NOT_IMPLEMENTED, question)
    try:
        found = lookup(name, None, family, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if exc.errno in NO_ADDRESS_CODES:
            return reply(0, question)
        _failed(name, family, reason_words(exc))
        return reply(NO_SUCH_NAME if exc.errno in NO_NAME_CODES else SERVER_FAILURE, question)
    except (OSError, UnicodeError) as exc:
        _failed(name, family, str(exc) or type(exc).__name__)
        return reply(SERVER_FAILURE, question)
    records = []
    for address in dict.fromkeys(entry[4][0].split('%')[0] for entry in found):
        data = socket.inet_pton(family, address)
        # 0xC00C points at the name in the question.
        records.append(struct.pack('>HHHIH', 0xC00C, kind, 1, TTL, len(data)) + data)
    room = (_LARGEST_ANSWER - 12 - len(question)) // len(records[0]) if records else 0
    return reply(0, question, records[:room])


class ContainerDns:
    """The app's side, for one container.

    ``start`` and ``stop`` return at once and may be called from any thread,
    any number of times. A stopped one does not start again. A lookup Windows
    has not finished by then is left to end by itself; its answer goes nowhere.
    """

    def __init__(self, command, *, script=relay_script, popen=subprocess.Popen, lookup=socket.getaddrinfo):
        self._command = list(command)
        self._script = script()
        self._popen = popen
        self._lookup = lookup
        self._questions = queue.Queue(MOST_WAITING)
        # Both by question, without its number: who waits for it, and the last replies.
        self._askers = {}
        self._kept = {}
        self._lock = threading.Lock()
        # The relay stops reading while it waits to be read, so the thread that
        # reads it must never wait to write to it.
        self._replies = queue.Queue(MOST_REPLIES)
        self._process = None
        self._started = False
        self._quiet_until = 0
        self._stopping = threading.Event()

    def start(self) -> None:
        with self._lock:
            if self._started or self._stopping.is_set():
                return
            self._started = True
        threading.Thread(target=self._keep_relay, name='container-dns', daemon=True).start()
        threading.Thread(target=self._send_replies, name='container-dns-replies', daemon=True).start()
        for _ in range(WORKERS):
            threading.Thread(target=self._look_up, name='container-dns-lookup', daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._stopping.set()
            process = self._process
        if process is not None:
            process.kill()
        # Wakes the threads that wait for something to do. The others see the event.
        for waiting, threads in ((self._questions, WORKERS), (self._replies, 1)):
            for _ in range(threads):
                try:
                    waiting.put_nowait(None)
                except queue.Full:
                    break

    def _keep_relay(self) -> None:
        delay = RETRY_SECONDS
        while not self._stopping.is_set():
            try:
                if self._run_relay():
                    delay = RETRY_SECONDS
            except OSError as exc:
                if not self._stopping.is_set():
                    log.warning('DNS error: the built-in server cannot ask Windows for names, because its '
                                'helper could not be used (%s). Trying again in %d s.', type(exc).__name__, delay)
            if self._stopping.wait(delay):
                return
            delay = min(delay * 2, LONGEST_RETRY_SECONDS)

    def _run_relay(self) -> bool:
        """Returns whether it asked anything before it ended."""
        process = self._popen(self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        asked = False
        try:
            with self._lock:
                self._process = process
                if self._stopping.is_set():
                    return False
            process.stdin.write(self._script.encode('ascii'))
            # Left open: the relay ends when it closes.
            process.stdin.flush()
            while True:
                head = process.stdout.read(_FRAME.size)
                if len(head) < _FRAME.size:
                    break
                tag, size = _FRAME.unpack(head)
                query = process.stdout.read(size)
                if len(query) < size:
                    break
                asked = True
                self._ask(process, tag, query)
            if not self._stopping.is_set():
                try:
                    code = process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    code = 'none'
                log.warning('DNS error: the helper that asks Windows for the names the built-in server needs '
                            'ended (code %s). It is started again.', code)
            return asked
        finally:
            with self._lock:
                self._process = None
            process.kill()
            process.wait()
            process.stdout.close()
            try:
                process.stdin.close()
            except OSError:
                pass

    def _ask(self, process, tag, query) -> None:
        number, question = query[:2], query[2:]
        with self._lock:
            until, reply = self._kept.get(question, (0, None))
            if time.monotonic() >= until:
                askers = self._askers.get(question)
                if askers is not None:
                    if len(askers) < MOST_WAITING:
                        askers.append((process, tag, number))
                    return
                try:
                    self._questions.put_nowait(question)
                except queue.Full:
                    # Unanswered, the container asks again or elsewhere.
                    self._too_many()
                    return
                self._askers[question] = [(process, tag, number)]
                return
        self._reply(process, tag, number + reply)

    def _look_up(self) -> None:
        while not self._stopping.is_set():
            question = self._questions.get()
            if question is None:
                return
            reply = None
            try:
                reply = answer(b'\0\0' + question, self._lookup)
            except Exception:
                log.exception('A name lookup for the built-in server failed')
            with self._lock:
                askers = self._askers.pop(question)
                if reply is not None and reply[3] & 15 in (0, NO_SUCH_NAME):
                    now = time.monotonic()
                    if len(self._kept) >= MOST_KEPT:
                        self._kept = {key: kept for key, kept in self._kept.items() if kept[0] > now}
                    if len(self._kept) < MOST_KEPT:
                        self._kept[question] = now + KEEP_SECONDS, reply[2:]
            if reply is not None:
                for process, tag, number in askers:
                    self._reply(process, tag, number + reply[2:])

    def _too_many(self) -> None:
        now = time.monotonic()
        if now >= self._quiet_until:
            self._quiet_until = now + REPEAT_SECONDS
            log.warning('DNS error: the built-in server asks for more names than Windows answers in time. '
                        'Some channels may not be found.')

    def _reply(self, process, tag, reply) -> None:
        try:
            self._replies.put_nowait((process, _FRAME.pack(tag, len(reply)) + reply))
        except queue.Full:
            self._too_many()

    def _send_replies(self) -> None:
        while not self._stopping.is_set():
            item = self._replies.get()
            if item is None:
                return
            process, frame = item
            # A relay that was replaced meanwhile has other questions under this number.
            if self._process is not process:
                continue
            try:
                process.stdin.write(frame)
                process.stdin.flush()
            except (OSError, ValueError):
                pass
