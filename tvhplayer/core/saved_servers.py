"""Which saved server is which. No Qt imports, and no connection to any.

The settings keep servers, and what belongs to them, also where the code that
talks to one is not loaded.
"""

from __future__ import annotations

BUILTIN_SERVER_KEY = 'builtin'
# How settings name a playlist or account this app reads itself. It is not an address.
DIRECT_PREFIX = 'direct:'


def server_key(server) -> str:
    """How a playlist source names its server: ``builtin`` or the server URL."""
    if server.get('builtin'):
        return BUILTIN_SERVER_KEY
    return (server.get('url') or '').strip().rstrip('/')


def account_key(server) -> str:
    """How channels, playback and history name the saved server they belong to.

    Two entries at one address have different logins and may see different
    channels, so this is the entry's own ID. ``server_key`` is for what belongs
    to the server itself, whoever logs in: its playlists, tuners and guides.
    """
    if not server.get('builtin') and server.get('id'):
        return f"server:{server['id']}"
    return server_key(server)


def login_key(server):
    """``account_key`` with the address and login used now, which an edit of the entry changes. Not for saving."""
    if server.get('builtin'):
        return BUILTIN_SERVER_KEY
    return (account_key(server), *(server.get(name) or '' for name in ('url', 'username', 'password', 'protocol', 'htsp_port')))


def find_server(servers, server):
    """The place of ``server`` in ``servers``, or None.

    Its ID says which it is. Without one, an entry with the same login is
    taken, or the only entry at its address: never one login of several.
    """
    if server is None:
        return None
    if server.get('id') and not server.get('builtin'):
        for index, entry in enumerate(servers):
            if entry.get('id') == server['id']:
                return index
    login = ('username', 'password', 'protocol', 'htsp_port')
    same = [index for index, entry in enumerate(servers) if server_key(entry) == server_key(server)
            and not (entry.get('id') and server.get('id') and not server.get('builtin'))]
    for fields in (('name', *login), login):
        for index in same:
            if all((servers[index].get(name) or '') == (server.get(name) or '') for name in fields):
                return index
    return same[0] if len(same) == 1 else None


def is_builtin_server(server) -> bool:
    return bool(server and server.get('builtin'))


def without_builtin_secrets(servers):
    """Server dicts for the app config file. The built-in login stays in its superuser file."""
    cleaned = []
    for server in servers or []:
        if is_builtin_server(server):
            server = dict(server)
            server['username'] = ''
            server['password'] = ''
        cleaned.append(server)
    return cleaned


def set_aside(saved, usable):
    """``[(place, entry)]`` of the ``saved`` servers this computer or build cannot use now."""
    names = {account_key(server) for server in usable}
    return [(place, dict(server)) for place, server in enumerate(saved or []) if account_key(server) not in names]


def with_set_aside(servers, aside):
    """``servers`` with those set aside in their places again, for the settings.

    They come back when the part of the app that uses them does.
    """
    servers = list(servers or [])
    names = {account_key(server) for server in servers}
    for place, server in aside:
        if account_key(server) not in names:
            servers.insert(min(place, len(servers)), dict(server))
    return servers
