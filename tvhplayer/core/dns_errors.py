"""Says plainly when something failed because a name could not be looked up. No Qt imports.

Each failure becomes one line in app.log that starts with ``DNS error:`` and
names the host. A server that scans channels repeats the same failure many
thousand times, so a host is written again only after REPEAT_SECONDS, with
how often it failed meanwhile.
"""

from __future__ import annotations

import logging
import re
import socket
import threading
import time
from typing import Optional

log = logging.getLogger('tvhplayer.dns')

REPEAT_SECONDS = 600
MOST_HOSTS = 256

NO_SUCH_NAME = 'no such name'
NO_ANSWER = 'no DNS server answered'

_WSAHOST_NOT_FOUND, _WSATRY_AGAIN, _WSANO_DATA = 11001, 11002, 11004
NO_NAME_CODES = {_WSAHOST_NOT_FOUND, socket.EAI_NONAME}
NO_ADDRESS_CODES = {_WSANO_DATA, getattr(socket, 'EAI_NODATA', _WSANO_DATA)} - NO_NAME_CODES
_NO_ANSWER_CODES = {_WSATRY_AGAIN, socket.EAI_AGAIN}

# What requests and urllib3 say about the host.
_HOST_IN_TEXT = re.compile(r"Failed to resolve '([^']+)'|\bhost='([^']+)'")
# ffmpeg's and Tvheadend's lines name the host. Elsewhere only the words of the C library show.
_SERVER_LINE = re.compile(r'(?:Failed to resolve hostname|getaddrinfo:) (\S+): (.+?)\s*$')
_SERVER_WORDS = re.compile(
    r'Temporary failure in name resolution|Name or service not known|No address associated with hostname|'
    r'Non-recoverable failure in name resolution|nodename nor servname provided, or not known|'
    r'Invalid or unresolved hostname')

_lock = threading.Lock()
_reported = {}


def reason_words(exc) -> str:
    """Python gives no words for these on Windows, only "getaddrinfo failed"."""
    if exc.errno in NO_NAME_CODES:
        return NO_SUCH_NAME
    if exc.errno in NO_ADDRESS_CODES:
        return 'the name has no address'
    if exc.errno in _NO_ANSWER_CODES:
        return NO_ANSWER
    return exc.strerror or f'error {exc.errno}'


def _find(exc):
    """The lookup failure inside ``exc``, however deep requests has put it."""
    waiting, seen = [exc], set()
    while waiting and len(seen) < 32:
        one = waiting.pop(0)
        if not isinstance(one, BaseException) or id(one) in seen:
            continue
        seen.add(id(one))
        if isinstance(one, socket.gaierror) or type(one).__name__ == 'NameResolutionError':
            return one
        waiting += [one.__cause__, one.__context__, getattr(one, 'reason', None), *one.args]
    return None


def report(who: str, host: str, reason: str, advice: str = '', logger=log) -> bool:
    """Write the failure, unless this host was written lately. Returns whether it was."""
    now = time.monotonic()
    key = who, host.casefold()
    with _lock:
        last, missed = _reported.get(key, (None, 0))
        if last is not None and now - last < REPEAT_SECONDS:
            _reported[key] = last, missed + 1
            return False
        _reported.pop(key, None)
        while len(_reported) >= MOST_HOSTS:
            _reported.pop(next(iter(_reported)))
        _reported[key] = now, 0
    again = f' It failed {missed} more times since the last report.' if missed else ''
    logger.warning("DNS error: %s could not find the address of '%s' (%s).%s%s",
                   who, host, reason, f' {advice}' if advice else '', again)
    return True


def dns_problem(exc, host: str = '') -> Optional[str]:
    """Words for the user when ``exc`` came from a failed name lookup on this computer, and None otherwise.

    The failure is also written to the log.
    """
    found = _find(exc)
    if found is None:
        return None
    match = _HOST_IN_TEXT.search(str(found)) or _HOST_IN_TEXT.search(str(exc))
    host = (match and (match.group(1) or match.group(2))) or host or 'the server'
    if not isinstance(found, socket.gaierror):
        found = next((one for one in (found.__cause__, found.__context__) if isinstance(one, socket.gaierror)), found)
    reason = reason_words(found) if isinstance(found, socket.gaierror) else 'the lookup failed'
    report('this computer', host, reason, 'Check the address, the internet connection, the VPN and the DNS settings.')
    return (f"DNS error: the address of '{host}' could not be found ({reason}). "
            'Check that it is spelled correctly, and check your internet connection, VPN and DNS settings.')


def server_dns_failure(line: str):
    """``(host, reason)`` when a line of the TV server's log is about a failed lookup, and None otherwise.

    The host is '' where the server does not name it.
    """
    match = _SERVER_LINE.search(line)
    if match:
        return match.groups()
    match = _SERVER_WORDS.search(line)
    return ('', match.group()) if match else None


def report_server_line(line: str):
    """The same, and write it to the log."""
    found = server_dns_failure(line)
    if found:
        report('the TV server', found[0] or 'a host it did not name', found[1],
               'Channels and guides that use this address do not work until it can be found.')
    return found


def server_problem(hosts) -> str:
    """Added to why a channel did not start, from the hosts the TV server could not find meanwhile.

    The server does not say which channel a lookup was for, so the words do not claim it.
    """
    named = [host for host in hosts if host]
    if not named:
        return 'The TV server reported a DNS error: it could not look up an address.'
    others = f' and {len(named) - 1} more' if len(named) > 1 else ''
    return f"The TV server reported a DNS error: it could not find the address of '{named[-1]}'{others}."
