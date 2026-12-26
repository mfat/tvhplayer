"""The command Tvheadend runs for each channel of a playlist. No Qt imports.

Every imported channel is received through an ffmpeg command, so its stream
always carries program 1 and reconnects when the source drops. See
docs/proposals/playlist-import.md. Playing a playlist without a server needs
none of this; ``playlist`` reads it for both.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .ffmpeg_starter import is_hls, probe_options
from .playlist import Playlist, PlaylistEntry, SkippedEntry, _channel_number, _header_name, _icon
from .recorder import track_options

# Tvheadend's spawn_parse_args keeps at most 63 arguments.
MAX_PIPE_ARGS = 63
_SPAWN_ESCAPES = {'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t'}
# Read ordinary text in spans instead of visiting every character in Python.
# Only a literal space separates spawn arguments; tabs and newlines are text.
_SPAWN_PART = re.compile(r'''\\[\s\S]?|[^ \\"']+|[ "']''')
_QUOTE_ESCAPES = {'\\': '\\\\', '"': '\\"', '\b': '\\b', '\f': '\\f', '\n': '\\n', '\r': '\\r', '\t': '\\t'}
# A big playlist quotes a few hundred thousand arguments; these do it in C.
_NEEDS_QUOTE = re.compile('[ "\'\\\\\b\f\n\r\t]')
_QUOTE_TABLE = str.maketrans(_QUOTE_ESCAPES)


@dataclass
class ChannelPlan:
    """One mux to write. ``key`` matches the same entry on the next refresh."""

    key: str
    name: str
    url: str
    number: str = ''
    icon: str = ''
    epg_id: str = ''
    groups: List[str] = field(default_factory=list)


def playlist_commands(playlist: Playlist) -> List[PlaylistEntry]:
    """Entries that would run a program from the playlist other than ffmpeg."""
    return [
        entry for entry in playlist.entries
        if entry.url.startswith('pipe://') and ffmpeg_input(entry.url[7:]) is None
    ]


def plan_channels(
    playlist: Playlist,
    ffmpeg: str,
    provider: str = '',
    allow_commands: bool = False,
) -> Tuple[List[ChannelPlan], List[SkippedEntry]]:
    """Turn entries into mux plans. ``ffmpeg`` is the path on the server."""
    plans = []
    skipped = []
    for entry in playlist.entries:
        url, reason = _stream_command(entry, ffmpeg, provider, allow_commands)
        if not url:
            skipped.append(SkippedEntry(entry.name, reason))
            continue
        portal_id = entry.attrs.get('portal-id', '')
        plans.append(ChannelPlan(
            # A portal's own number for the channel outlasts a new name.
            key=f'portal:{portal_id}' if portal_id else '',
            name=entry.name,
            url=url,
            number=_channel_number(entry.attrs),
            icon=_icon(entry.attrs),
            epg_id=entry.attrs.get('tvg-id', '').strip(),
            groups=list(entry.groups),
        ))
    _assign_keys(plans)
    return plans, skipped


def ffmpeg_command(ffmpeg: str, url: str, headers=None, name: str = '', provider: str = '') -> str:
    """A ``pipe://`` command that remuxes ``url`` to MPEG-TS with program 1."""
    args = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', *probe_options(url)]
    web = url.split(':', 1)[0].lower() in ('http', 'https')
    if web:
        args += [
            '-reconnect', '1',
            '-reconnect_streamed', '1',
            '-reconnect_on_network_error', '1',
            '-reconnect_delay_max', '5',
        ]
        args += _header_args(headers)
    args += ['-i', url]
    if web and not _reads_hls(url):
        # On its own ffmpeg keeps one sound track, so a channel lost its other
        # languages (#100). An HLS list of qualities has the same sound once per
        # quality, and a multicast may hold several channels: ffmpeg picks there.
        args += track_options(subtitles=True)
    args += ['-c', 'copy']
    args += _output_args(name, provider)
    return 'pipe://' + ' '.join(_quote(arg) for arg in args)


def _reads_hls(url: str) -> bool:
    try:
        return is_hls(url)
    except ValueError:
        return False


def shell_command(ffmpeg: str, command_args: List[str], name: str = '', provider: str = '') -> str:
    """Run a playlist's own program and remux its output with ffmpeg."""
    remux = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', 'pipe:0', '-c', 'copy']
    remux += _output_args(name, provider)
    script = f'{shlex.join(command_args)} | {shlex.join(remux)}'
    return 'pipe://' + ' '.join(_quote(arg) for arg in ['/bin/sh', '-c', script])


def ffmpeg_input(command: str) -> Optional[Tuple[str, Dict[str, str]]]:
    """Input address and headers of a ``pipe://`` ffmpeg command, or None.

    ``command`` is the text after ``pipe://``. Commands with more than one
    input, or that read from stdin, are not ffmpeg wrappers this app can rebuild.
    """
    args = tvh_split(command)
    if not args or posixpath.basename(args[0]) != 'ffmpeg':
        return None
    inputs = [index for index, arg in enumerate(args) if arg == '-i']
    if len(inputs) != 1 or inputs[0] + 1 >= len(args):
        return None
    url = args[inputs[0] + 1]
    if '://' not in url:
        return None
    headers = {}
    options = args[1:inputs[0]]
    for index, option in enumerate(options[:-1]):
        value = options[index + 1]
        if option == '-headers':
            for line in re.split(r'\r\n|\r|\n', value):
                key, sep, val = line.partition(':')
                if sep and key.strip() and val.strip():
                    headers[_header_name(key.strip())] = val.strip()
        elif option in ('-user_agent', '-user-agent'):
            headers['User-Agent'] = value
        elif option == '-referer':
            headers['Referer'] = value
    return url, headers


def tvh_split(command: str) -> List[str]:
    """Split a pipe command the way Tvheadend's ``spawn_parse_args`` does."""
    args = []
    parts = []
    quote = None
    for match in _SPAWN_PART.finditer(command or ''):
        part = match.group()
        if part.startswith('\\'):
            if len(part) > 1:
                parts.append(_SPAWN_ESCAPES.get(part[1], part[1]))
        elif part in ('"', "'"):
            if quote is None:
                quote = part
            elif quote == part:
                quote = None
            else:
                parts.append(part)
        elif part == ' ' and quote is None:
            if parts:
                args.append(''.join(parts))
                if len(args) == MAX_PIPE_ARGS:
                    return args
                parts.clear()
        else:
            parts.append(part)
    if parts:
        args.append(''.join(parts))
    return args


def _stream_command(entry, ffmpeg, provider, allow_commands):
    url = entry.url
    scheme = url.split(':', 1)[0].lower() if '://' in url else ''
    if scheme == 'pipe':
        wrapped = ffmpeg_input(url[7:])
        if wrapped is not None:
            inner_url, inner_headers = wrapped
            headers = dict(inner_headers)
            headers.update(entry.headers)
            return ffmpeg_command(ffmpeg, inner_url, headers, entry.name, provider), ''
        if not allow_commands:
            return '', 'It runs a program from the playlist.'
        args = tvh_split(url[7:])
        if not args:
            return '', 'It has no stream address.'
        return shell_command(ffmpeg, args, entry.name, provider), ''
    if scheme == 'file':
        return '', 'It is a file on another computer.'
    if not scheme:
        return '', 'It has no stream address.'
    return ffmpeg_command(ffmpeg, url, entry.headers, entry.name, provider), ''


def _header_args(headers):
    headers = dict(headers or {})
    args = []
    agent = headers.pop('User-Agent', '')
    if agent:
        args += ['-user_agent', agent]
    if headers:
        args += ['-headers', ''.join(f'{key}: {value}\r\n' for key, value in headers.items())]
    return args


def _output_args(name, provider):
    args = []
    if name:
        args += ['-metadata', f'service_name={name}']
    if provider:
        args += ['-metadata', f'service_provider={provider}']
    return args + ['-mpegts_service_id', '1', '-f', 'mpegts', '-mpegts_flags', 'resend_headers', 'pipe:1']


def _quote(arg: str) -> str:
    if arg and not _NEEDS_QUOTE.search(arg):
        return arg
    return '"' + arg.translate(_QUOTE_TABLE) + '"'


def _assign_keys(plans: List[ChannelPlan]) -> None:
    """Prefer a unique ``tvg-id``; otherwise the name, numbered when repeated."""
    id_counts: Dict[str, int] = {}
    for plan in plans:
        if plan.epg_id:
            id_counts[plan.epg_id] = id_counts.get(plan.epg_id, 0) + 1
    seen: Dict[str, int] = {}
    for plan in plans:
        if plan.key:
            continue
        if plan.epg_id and id_counts[plan.epg_id] == 1:
            base = f'id:{plan.epg_id}'
        else:
            base = f'name:{plan.name}'
        seen[base] = seen.get(base, 0) + 1
        plan.key = base if seen[base] == 1 else f'{base} #{seen[base]}'
