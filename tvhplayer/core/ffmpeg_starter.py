"""A stand-in for ffmpeg that the built-in server runs for playlist channels. No Qt imports.

Most HLS addresses name a list of qualities. Before it sends anything, ffmpeg
opens every quality on the list and reads a piece of video from each. On a
slow site that takes longer than the server waits for a stream (the network's
max_timeout), and the channel fails although a player that opens one quality
plays it. The stand-in reads the list first and gives ffmpeg only the best
quality, the one ffmpeg would have played.

The installed script is this file run by the app's Python, so it uses the
standard library only. Anything unexpected passes ffmpeg its arguments unchanged.

It also gives channels imported before SHORT_PROBE existed that short look at
the stream, so they start as fast as newly imported ones, and HLS channels
imported with the short look the longer one they need.
"""

import os
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

FETCH_TIMEOUT = 8
MAX_LIST_BYTES = 1024 * 1024
# What ffmpeg itself sends when the playlist names no user agent.
DEFAULT_USER_AGENT = 'Lavf/60.16.100'

# How much of a stream ffmpeg reads before it sends anything: 1 s or 1 MB,
# instead of its own 5 s or 5 MB. Six channels of one provider sent their first
# data after 1.3-4.2 s instead of 3.3-6.2 s, with the same picture and sound found.
SHORT_PROBE = ['-analyzeduration', '1000000', '-probesize', '1000000']
# HLS comes in segments, and a segment may hold over a second of picture before
# its first sound. With the short look ffmpeg then sent no sound at all (#97:
# 1.5 s missed it, 2 s found it). Segments download faster than they play, so
# the longer look costs less than it would on a continuous stream.
HLS_PROBE = ['-analyzeduration', '3000000', '-probesize', '5000000']

# The file beside the installed script with the quality chosen in Settings: "min",
# or the most bits per second. Without it the best one is played.
LIMIT_NAME = 'bitrate'
_SOUND_CODECS = ('mp4a', 'ac-3', 'ec-3', 'mp3', 'opus', 'flac')

_ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def best_variant(text, base_url, limit=None):
    """Address of the highest-bandwidth quality in a master playlist, or None.

    ``limit`` is the most bits per second, or 'min' for the lowest quality.
    Where every quality needs more than that, it is the lowest one, as in mpv.

    None as well when that quality takes its sound or picture from a separate
    rendition, which ffmpeg would also have to open.
    """
    lines = [line.strip() for line in text.lstrip('﻿').splitlines()]
    if not lines or not lines[0].startswith('#EXTM3U'):
        return None
    renditions = set()
    variants = []
    pending = None
    for line in lines:
        if line.startswith('#EXT-X-MEDIA:'):
            attrs = _attributes(line)
            if attrs.get('TYPE') in ('AUDIO', 'VIDEO') and attrs.get('URI'):
                renditions.add((attrs['TYPE'], attrs.get('GROUP-ID', '')))
        elif line.startswith('#EXT-X-STREAM-INF:'):
            pending = _attributes(line)
        elif line and not line.startswith('#') and pending is not None:
            variants.append((pending, line))
            pending = None
    if not variants:
        return None

    def bandwidth(variant):
        return _number(variant[0].get('BANDWIDTH'))

    if limit is None:
        attrs, uri = max(variants, key=bandwidth)
    else:
        # The lowest quality may have sound only.
        seen = [variant for variant in variants if not _only_sound(variant[0])] or variants
        fits = [] if limit == 'min' else [variant for variant in seen if bandwidth(variant) <= limit]
        attrs, uri = max(fits, key=bandwidth) if fits else min(seen, key=bandwidth)
    if any((kind, attrs[kind]) in renditions for kind in ('AUDIO', 'VIDEO') if kind in attrs):
        return None
    url = urljoin(base_url, uri)
    return url if url.split(':', 1)[0].lower() in ('http', 'https') else None


def request_headers(options):
    """The HTTP headers ffmpeg would send, from the options before ``-i``."""
    headers = {'User-Agent': DEFAULT_USER_AGENT}
    for index, option in enumerate(options[:-1]):
        value = options[index + 1]
        if option == '-headers':
            for line in re.split(r'\r\n|\r|\n', value):
                key, sep, val = line.partition(':')
                if sep and key.strip() and val.strip():
                    headers[key.strip()] = val.strip()
        elif option in ('-user_agent', '-user-agent'):
            headers['User-Agent'] = value
        elif option == '-referer':
            headers['Referer'] = value
    return headers


def fetch_list(url, headers, timeout=FETCH_TIMEOUT):
    """``(text, address after redirects)`` of an M3U playlist, or None for anything else."""
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        # Segments would need the cookies ffmpeg keeps from the list.
        if response.headers.get_all('Set-Cookie'):
            return None
        head = response.read(16)
        if not head.lstrip(b'\xef\xbb\xbf').startswith(b'#EXTM3U'):
            return None
        body = head + response.read(MAX_LIST_BYTES)
        if len(body) > MAX_LIST_BYTES:
            return None
        return body.decode('utf-8', errors='replace'), response.geturl()


def with_best_variant(args, fetch=fetch_list, limit=None):
    """ffmpeg arguments with an HLS list of qualities replaced by the best one."""
    inputs = [index for index, arg in enumerate(args) if arg == '-i']
    if len(inputs) != 1 or inputs[0] + 1 >= len(args):
        return args
    position = inputs[0] + 1
    url = args[position]
    if url.split(':', 1)[0].lower() not in ('http', 'https'):
        return args
    fetched = fetch(url, request_headers(args[:inputs[0]]))
    if not fetched:
        return args
    variant = best_variant(*fetched, limit)
    if not variant:
        return args
    return args[:position] + [variant] + args[position + 1:]


def is_hls(url):
    """True when the address names an HLS playlist."""
    return urlsplit(url).path.lower().endswith('.m3u8')


def is_portal_channel(url):
    """True for core/stalker_helper.py's addresses, which may lead to any kind of stream."""
    parts = urlsplit(url)
    return parts.hostname == '127.0.0.1' and parts.path.startswith('/portal/')


def probe_options(url):
    """How long ffmpeg looks at ``url`` before it sends anything."""
    try:
        return list(HLS_PROBE if is_hls(url) or is_portal_channel(url) else SHORT_PROBE)
    except ValueError:
        return list(SHORT_PROBE)


def with_short_probe(args):
    """ffmpeg arguments with ``probe_options``, unless the command sets its own or reads no address."""
    inputs = [index for index, arg in enumerate(args) if arg == '-i']
    if len(inputs) != 1 or inputs[0] + 1 >= len(args) or '://' not in args[inputs[0] + 1]:
        return args
    probe = probe_options(args[inputs[0] + 1])
    for at in range(inputs[0]):
        # What the app itself wrote for every channel before HLS_PROBE existed.
        if args[at:at + len(SHORT_PROBE)] == SHORT_PROBE:
            return args[:at] + probe + args[at + len(SHORT_PROBE):]
    if any(option in args for option in ('-analyzeduration', '-probesize')):
        return args
    return args[:inputs[0]] + probe + args[inputs[0]:]


def main(ffmpeg, args):
    try:
        args = with_best_variant(args, limit=read_limit(Path(__file__).with_name(LIMIT_NAME)))
    except Exception:
        pass
    args = with_short_probe(args)
    os.execv(ffmpeg, [ffmpeg] + args)


def read_limit(path):
    """What ``best_variant`` takes as ``limit``. None when nothing usable was chosen."""
    try:
        text = Path(path).read_text(encoding='utf-8').strip()
    except (OSError, ValueError):
        return None
    if text == 'min':
        return text
    return _number(text) or None


def save_limit(bitrate, path=None):
    """Keep the quality chosen in Settings for the installed script. It is read each time a channel starts."""
    path = Path(path) if path else starter_path().with_name(LIMIT_NAME)
    try:
        if bitrate == 'max':
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f'.{path.name}.new')
        temporary.write_text(str(bitrate), encoding='utf-8')
        os.replace(temporary, path)
    except OSError as error:
        print(f'Debug: Could not save the quality for the built-in server: {error}')


def starter_path():
    xdg = os.environ.get('XDG_DATA_HOME')
    base = Path(xdg) if xdg else Path.home() / '.local' / 'share'
    # Named ffmpeg, so the app still reads the channel's command as an ffmpeg one.
    return base / 'tvhplayer' / 'bin' / 'ffmpeg'


def install_starter(ffmpeg, path=None, python=None):
    """Write the stand-in for ``ffmpeg`` and return its path, or None when it cannot run.

    A frozen build has no Python to run it. A shebang cannot hold a space.
    """
    python = sys.executable if python is None else python
    if getattr(sys, 'frozen', False) or not python or any(char.isspace() for char in python):
        return None
    path = Path(path) if path else starter_path()
    try:
        source = Path(__file__).read_text(encoding='utf-8')
        text = (
            f'#!{python} -I\n{source}\n\n'
            f"if __name__ == '__main__':\n    main({str(ffmpeg)!r}, sys.argv[1:])\n"
        )
        if not path.is_file() or path.read_text(encoding='utf-8') != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f'.{path.name}.new')
            temporary.write_text(text, encoding='utf-8')
            os.chmod(temporary, 0o755)
            os.replace(temporary, path)
    except OSError:
        return None
    return str(path)


def _attributes(line):
    attrs = {}
    for match in _ATTRIBUTE.finditer(line.partition(':')[2]):
        attrs[match.group(1)] = match.group(2).strip('"')
    return attrs


def _only_sound(attrs):
    codecs = [codec.strip().lower() for codec in attrs.get('CODECS', '').split(',') if codec.strip()]
    return bool(codecs) and 'RESOLUTION' not in attrs and all(codec.startswith(_SOUND_CODECS) for codec in codecs)


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
