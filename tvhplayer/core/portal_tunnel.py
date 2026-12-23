"""Lets the server in the Windows container reach the portal helper in the app. No Qt imports.

A program in the container cannot open a connection to this computer without
a firewall rule or a newer WSL, but this computer can open one to a published
port of the container, as it does for the server's own ports. So the app keeps a
few connections open to a small relay in the container. The relay listens
where the channels point, 127.0.0.1:CHANNEL_PORT in the container, and joins
each channel that is opened to one of the waiting connections. The helper then
answers on it as if ffmpeg had connected to it directly.

The relay is written in Perl because the server's image already has it
(perl-base is part of every Debian). It is sent through ``wslc exec -i`` and
ends with it.
"""

from __future__ import annotations

import logging
import secrets
import socket
import subprocess
import threading

log = logging.getLogger('tvhplayer.portal')

# In the container. Channels on the server hold CHANNEL_PORT, so it never changes.
RELAY_PORT = 9983
CHANNEL_PORT = 9984
# Connections kept waiting for a channel. One that is taken is replaced at once.
WAITING = 4
ANSWER_TIMEOUT = 5
RETRY_SECONDS = 1
LONGEST_RETRY_SECONDS = 30

_RELAY = r'''
use strict; use warnings;
use IO::Socket::INET; use IO::Select; use Errno qw(EAGAIN EWOULDBLOCK EINTR);
$SIG{PIPE} = 'IGNORE';
my $token = "@TOKEN@\n";
sub listener {
    return IO::Socket::INET->new(LocalAddr => $_[0], LocalPort => $_[1], Proto => 'tcp',
                                 Listen => 64, ReuseAddr => 1, Blocking => 0) || exit 3;
}
my $app = listener('@RELAY_HOST@', @RELAY_PORT@);
my $channels = listener('127.0.0.1', @CHANNEL_PORT@);
my (%all, @idle, @waiting);
sub drop {
    my ($c) = @_;
    delete $all{$c->{fd}};
    @idle = grep { $_ != $c } @idle;
    @waiting = grep { $_ != $c } @waiting;
    close $c->{sock};
    my $peer = delete $c->{peer} or return;
    delete $peer->{peer};
    # What is left for the other side is still sent.
    if (length $peer->{out}) { $peer->{last} = 1 } else { drop($peer) }
}
sub add {
    my ($listener, $kind) = @_;
    my $sock = $listener->accept or return;
    $sock->blocking(0);
    my $c = { sock => $sock, fd => fileno($sock), kind => $kind, in => '', out => '' };
    $all{$c->{fd}} = $c;
    push @waiting, $c if $kind eq 'channel';
}
sub incoming {
    my ($c) = @_;
    my $got = sysread($c->{sock}, my $data, 65536);
    if (!defined $got) { drop($c) unless $!{EAGAIN} || $!{EWOULDBLOCK} || $!{EINTR}; return }
    if (!$got) { drop($c); return }
    if ($c->{peer}) { $c->{peer}{out} .= $data; return }
    # The app says who it is once, then waits without a word.
    $c->{in} .= $data;
    if ($c->{kind} eq 'new' && $c->{in} eq $token) {
        $c->{kind} = 'app'; $c->{out} = "ok\n"; push @idle, $c;
    } elsif ($c->{kind} eq 'app' || index($token, $c->{in}) != 0) { drop($c) }
}
sub outgoing {
    my ($c) = @_;
    my $sent = syswrite($c->{sock}, $c->{out});
    if (!defined $sent) { drop($c) unless $!{EAGAIN} || $!{EWOULDBLOCK} || $!{EINTR}; return }
    substr($c->{out}, 0, $sent, '');
    drop($c) if $c->{last} && !length $c->{out};
}
while (1) {
    while (@idle && @waiting) {
        my ($one, $two) = (shift @idle, shift @waiting);
        $one->{peer} = $two; $two->{peer} = $one;
    }
    my $read = IO::Select->new($app, $channels, \*STDIN);
    my $write = IO::Select->new;
    for my $c (values %all) {
        $write->add($c->{sock}) if length $c->{out};
        # A side is read only when the other has taken everything so far.
        next if $c->{last} || ($c->{peer} ? length $c->{peer}{out} : $c->{kind} eq 'channel');
        $read->add($c->{sock});
    }
    my ($r, $w) = IO::Select->select($read, $write, undef, undef);
    for my $sock (@{$w || []}) {
        my $c = defined fileno($sock) ? $all{fileno $sock} : undef;
        outgoing($c) if $c && $c->{sock} == $sock;
    }
    for my $sock (@{$r || []}) {
        if ($sock == \*STDIN) { sysread(STDIN, my $rest, 4096) or exit 0; next }
        if ($sock == $app) { add($app, 'new'); next }
        if ($sock == $channels) { add($channels, 'channel'); next }
        my $c = defined fileno($sock) ? $all{fileno $sock} : undef;
        incoming($c) if $c && $c->{sock} == $sock;
    }
}
__END__
'''


def relay_script(token, relay_port=RELAY_PORT, channel_port=CHANNEL_PORT, relay_host='0.0.0.0'):
    text = _RELAY.lstrip()
    for name, value in (('TOKEN', token), ('RELAY_HOST', relay_host), ('RELAY_PORT', relay_port),
                        ('CHANNEL_PORT', channel_port)):
        text = text.replace(f'@{name}@', str(value))
    return text


class PortalTunnel:
    """The app's side, for one container.

    ``start`` and ``stop`` return at once and may be called from any thread,
    any number of times. A stopped tunnel does not start again.
    """

    def __init__(self, helper, command, port, *, script=relay_script, popen=subprocess.Popen):
        self._helper = helper
        self._command = list(command)
        self._port = int(port)
        # Another program on this computer could connect to the published port.
        self._token = secrets.token_hex(16)
        self._script = script(self._token)
        self._popen = popen
        self._lock = threading.Lock()
        self._started = False
        self._stopping = threading.Event()

    def start(self) -> None:
        with self._lock:
            if self._started or self._stopping.is_set():
                return
            self._started = True
        threading.Thread(target=self._keep_relay, name='portal-relay', daemon=True).start()
        for _ in range(WAITING):
            threading.Thread(target=self._wait_for_channels, name='portal-tunnel', daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._stopping.set()
            self._helper.reached.clear()

    def _keep_relay(self) -> None:
        delay = RETRY_SECONDS
        while not self._stopping.is_set():
            try:
                self._run_relay()
            except OSError as exc:
                log.warning('The relay for portal channels could not be started: %s', type(exc).__name__)
            if self._stopping.wait(delay):
                return
            delay = min(delay * 2, LONGEST_RETRY_SECONDS)

    def _run_relay(self) -> None:
        process = self._popen(self._command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            process.stdin.write(self._script.encode('ascii'))
            # Left open: the relay ends when it closes.
            process.stdin.flush()
            while not self._stopping.wait(0.2):
                code = process.poll()
                if code is not None:
                    log.warning('The relay for portal channels ended with code %s', code)
                    return
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def _wait_for_channels(self) -> None:
        while not self._stopping.is_set():
            sock = None
            try:
                sock = socket.create_connection(('127.0.0.1', self._port), ANSWER_TIMEOUT)
                taken = self._introduce(sock) and self._taken(sock)
            except OSError:
                taken = False
            if taken:
                self._helper.answer(sock)
                continue
            if sock is not None:
                sock.close()
            self._stopping.wait(RETRY_SECONDS)

    def _introduce(self, sock) -> bool:
        """The published port may accept before the relay runs, so only its reply counts."""
        sock.sendall(self._token.encode('ascii') + b'\n')
        reply = b''
        while len(reply) < 3:
            data = sock.recv(3 - len(reply))
            if not data:
                break
            reply += data
        with self._lock:
            if reply != b'ok\n' or self._stopping.is_set():
                return False
            self._helper.reached.set()
        return True

    def _taken(self, sock) -> bool:
        """Wait until a channel's request arrives, and leave it to be read."""
        sock.settimeout(1)
        while not self._stopping.is_set():
            try:
                if not sock.recv(1, socket.MSG_PEEK):
                    break
            except socket.timeout:
                continue
            except OSError:
                break
            sock.settimeout(None)
            return True
        self._helper.reached.clear()
        return False
