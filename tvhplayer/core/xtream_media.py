"""The movies and series of an Xtream Codes account. No Qt imports.

Each section is asked for by itself, saved to a file first, and then written into the
account's channel cache as a whole, with a revision of its own. Reading the channels
again leaves them alone, and one that fails leaves the other and the channels as they were.

The list of series has no episodes. A show's episodes are asked for the first time it is
opened and kept until the section is read again.

docs/xtream-movies-and-series.md says what the server sends. Nothing here guesses a file
ending or an address: an entry without the parts of its address is left out and counted.
"""

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional
from urllib.parse import quote

import requests

from . import series
from .errors import PlaylistError
from .iptv_catalog import SectionLost, StaleCatalog, _XC_FILENAME, _check
from .media_catalog import MOVIES, SERIES, MediaWriter, fold, new_revision
from .playlist import (
    AccountInfo, _category_names, _saved, _xtream_json, _xtream_login, iter_json_array, xtream_account,
)
from .playlist_source import normalize_request_headers
from .proxy import configure_session

SECTIONS = (MOVIES, SERIES)
_ACTIONS = {MOVIES: ('get_vod_categories', 'get_vod_streams'), SERIES: ('get_series_categories', 'get_series')}
# The folder of a title's address on the server.
_FOLDER = {MOVIES: 'movie', SERIES: 'series'}
_ENDING = re.compile(r'[A-Za-z0-9]{1,8}')
_DETAIL = 'CREATE TABLE IF NOT EXISTS media_detail(item INTEGER PRIMARY KEY, revision TEXT, at INTEGER)'
# One request for a show's episodes at a time, however many ask.
_asking: Dict[tuple, threading.Lock] = {}
_asking_guard = threading.Lock()


@dataclass
class SectionFile:
    """One section's list as the server sent it, on disk, with the names of its categories."""

    section: str
    path: str
    categories: Dict[str, str] = field(default_factory=dict)
    account: Optional[AccountInfo] = None
    # Tells which login it was asked with. A list of another login is not saved.
    provider: str = ''

    def close(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass


def _api(source):
    base, username, password = xtream_account(source.location)
    if not base or not username or not password:
        raise PlaylistError('Enter a valid Xtream Codes server, username, and password.')
    return f'{base}/player_api.php', {'username': username, 'password': password}


def _session(source, url):
    session = requests.Session()
    configure_session(session, url)
    session.headers.update(dict(source.request_headers or {}))
    return session


def fetch_section(source, section, part, provider, cancelled) -> SectionFile:
    """Ask the account for one section. A refused, ended or blocked account fails as it does for channels."""
    url, auth = _api(source)
    categories_action, list_action = _ACTIONS[section]
    with _session(source, url) as session:
        info = _xtream_login(session, url, auth, cancelled)
        categories = _category_names(_xtream_json(session, url, dict(auth, action=categories_action), cancelled))
        saved = _saved(session, url, dict(auth, action=list_action), part, cancelled)
    return SectionFile(section, saved.path, categories, info, provider)


def _text(value):
    return str(value).strip() if value not in (None, '') else ''


def _picture(value):
    text = _text(value)
    return text if text.startswith(('http://', 'https://')) else ''


def _filename(number, ending):
    """``<number>.<ending>`` as it stands in the address, or '' when either part is missing or odd."""
    ending = _text(ending)
    if not _text(number) or not _ENDING.fullmatch(ending):
        return ''
    name = f'{quote(_text(number), safe="")}.{ending}'
    return name if _XC_FILENAME.fullmatch(name) else ''


def _year(row, name):
    released = _text(row.get('releaseDate') or row.get('releasedate') or row.get('release_date'))
    if len(released) >= 4 and released[:4].isdigit() and 1880 <= int(released[:4]) <= 2200:
        return int(released[:4])
    return series.year_of(name)


def _identity(kind, account, number):
    return hashlib.sha256(f'{kind}\0xc\0'.encode() + account + _text(number).encode()).digest()


def save_section(catalog, fetched, cancelled=lambda: False, progress=None, accept=''):
    """Write a fetched section in place of the saved one. Returns ``(revision, left out)``.

    One that comes back empty where there were titles is refused with ``SectionLost``,
    unless ``accept`` names the revision that is saved.
    """
    section = fetched.section
    if not catalog.xc or fetched.provider != catalog.provider:
        raise StaleCatalog('The account has changed. Read its list again.')
    account, scope = catalog.account, catalog.provider
    skipped = 0
    with catalog._transaction(cancelled, write=True):
        before = catalog.media._rows().get(section)
        writer = MediaWriter(catalog.db, (section,), lambda: _check(cancelled))
        catalog.db.execute(_DETAIL)
        for row in iter_json_array(fetched.path, cancelled):
            if not isinstance(row, dict):
                skipped += 1
                continue
            group = fetched.categories.get(_text(row.get('category_id')), '')
            groups = [group] if group else []
            if section == MOVIES:
                number = row.get('stream_id')
                name = _text(row.get('name')) or _text(number)
                filename = _filename(number, row.get('container_extension'))
                if not filename:
                    skipped += 1
                    continue
                writer.movie(_identity('movie', account, number), scope, name, filename, '', groups,
                             year=_year(row, name), art=_picture(row.get('stream_icon')),
                             extra={'rating': row.get('rating_5based') or 0} if row.get('rating_5based') else None)
            else:
                number = _text(row.get('series_id'))
                if not number:
                    skipped += 1
                    continue
                name = _text(row.get('name')) or number
                extra = {'id': number}
                for key, said in (('plot', 'plot'), ('genre', 'genre'), ('cast', 'cast'), ('director', 'director'),
                                  ('released', 'releaseDate')):
                    if _text(row.get(said)):
                        extra[key] = _text(row.get(said))[:4000]
                writer.show(number, _identity('show', account, number), name, groups, year=_year(row, name),
                            art=_picture(row.get('cover')), extra=extra)
            if progress and not (writer.movies + writer.shows) % 1000:
                progress(writer.movies + writer.shows)
        count = writer.movies if section == MOVIES else writer.shows
        if before and before[1] and not count and accept != before[0]:
            what = f'{before[1]:,} ' + (('movie' if before[1] == 1 else 'movies') if section == MOVIES
                                         else 'series')
            raise SectionLost((0, 0, 0), (0, 0, 0), before[0], what)
        revision = new_revision()
        writer.publish(revision, account=scope, lazy=section == SERIES)
        # Episodes fetched for the list of before belong to it.
        catalog.db.execute('DELETE FROM media_detail WHERE item NOT IN (SELECT id FROM media_item)')
    return revision, skipped


def _season(text):
    try:
        number = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= series.MAX_SEASON else None


def _episodes(reply):
    """``(season, episode row)`` of each episode in a ``get_series_info`` reply, in the order sent."""
    listed = reply.get('episodes') if isinstance(reply, dict) else None
    if isinstance(listed, dict):
        seasons = listed.items()
    elif isinstance(listed, list):
        # Some servers send a list of seasons in place of an object.
        seasons = ((None, season) for season in listed)
    else:
        return
    for key, rows in seasons:
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict):
                season = _season(key) if key is not None else None
                yield (season if season is not None else _season(row.get('season'))), row


def _number(value, most):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= most else None


def has_episodes(catalog, revision, show):
    """Whether the episodes of the show with this key were fetched for the saved list."""
    with catalog._transaction(lambda: False):
        catalog.media._section(SERIES, revision)
        if not catalog.db.execute("SELECT 1 FROM sqlite_master WHERE name='media_detail'").fetchone():
            return False
        try:
            key = bytes.fromhex(show)
        except ValueError:
            return False
        return bool(catalog.db.execute("""SELECT 1 FROM media_item i JOIN media_detail d ON d.item=i.id
                                          WHERE i.identity=? AND i.kind='show' AND d.revision=?""",
                                       (key, revision)).fetchone())


def fetch_episodes(source, catalog_of, revision, show, cancelled=lambda: False):
    """Ask the account for one show's episodes and keep them, unless they are kept already.

    ``catalog_of()`` opens the account's cache; it is closed here. Several callers at once
    make one request. The answer is dropped if the section was read again meanwhile.
    """
    mark = (source.state_id, show)
    with _asking_guard:
        lock = _asking.setdefault(mark, threading.Lock())
    try:
        with lock:
            with catalog_of() as catalog:
                if has_episodes(catalog, revision, show):
                    return
                with catalog._transaction(lambda: False):
                    row = catalog.db.execute("SELECT id,name,extra FROM media_item WHERE identity=? AND kind='show'",
                                             (bytes.fromhex(show),)).fetchone()
                if not row:
                    raise StaleCatalog('This show has been removed.')
                parent, show_name, extra = row
                number = json.loads(extra or '{}').get('id')
                if not number:
                    raise StaleCatalog('This show has been removed.')
            url, auth = _api(source)
            with _session(source, url) as session:
                reply = _xtream_json(session, url, dict(auth, action='get_series_info', series_id=number), cancelled)
            with catalog_of() as catalog:
                _save_episodes(catalog, revision, parent, show_name, reply, cancelled)
    finally:
        with _asking_guard:
            if not lock.locked():
                _asking.pop(mark, None)


def _save_episodes(catalog, revision, parent, show_name, reply, cancelled):
    account, scope = catalog.account, catalog.provider
    db = catalog.db
    with catalog._transaction(cancelled, write=True):
        # Dropped when the section was read again while the provider was asked.
        indexed = catalog.media._section(SERIES, revision)[5]
        if not db.execute("SELECT 1 FROM media_item WHERE id=? AND kind='show'", (parent,)).fetchone():
            raise StaleCatalog('This show has been removed.')
        db.execute(_DETAIL)
        db.execute('DELETE FROM media_stream WHERE id IN (SELECT id FROM media_item WHERE parent=?)', (parent,))
        db.execute('DELETE FROM media_item WHERE parent=?', (parent,))
        item = (db.execute('SELECT max(id) FROM media_item').fetchone()[0] or 0) + 1
        position = (db.execute("SELECT max(position) FROM media_item WHERE kind='episode'").fetchone()[0] or 0) + 1
        items, streams, found = [], [], []
        for season, row in _episodes(reply):
            _check(cancelled)
            filename = _filename(row.get('id'), row.get('container_extension'))
            if not filename:
                continue
            number = _number(row.get('episode_num'), series.MAX_EPISODE)
            said = _text(row.get('title'))
            read = series.read_episode(said) if said else None
            # The server names an episode "<show> - S01E02 - <title>". Its own title is what follows.
            title = read.title if read else said
            name = said or f'{show_name} S{season or 0:02d}E{number or 0:02d}'
            info = row.get('info') if isinstance(row.get('info'), dict) else {}
            runtime = _number(info.get('duration_secs'), 10 ** 7) or 0
            folded = fold(title) if title else ''
            items.append((item, SERIES, 'episode', _identity('episode', account, row.get('id')), scope, parent, name,
                          title, folded, 0, season, number, _picture(info.get('movie_image')), runtime, position, ''))
            streams.append((item, filename, ''))
            if folded:
                found.append((item, folded))
            item += 1
            position += 1
        db.executemany('INSERT INTO media_item VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', items)
        db.executemany('INSERT INTO media_stream VALUES(?,?,?)', streams)
        if indexed and found:
            db.executemany('INSERT INTO media_search_series(rowid,folded) VALUES(?,?)', found)
        db.execute('INSERT OR REPLACE INTO media_detail VALUES(?,?,?)', (parent, revision, int(time.time())))


def address(source, section, filename):
    """``(address, headers)`` of a movie or an episode, with the account's login of now."""
    base, username, password = xtream_account(source.location)
    if not base or not username or not password:
        raise PlaylistError('Enter a valid Xtream Codes server, username, and password.')
    if not _XC_FILENAME.fullmatch(filename or ''):
        raise PlaylistError('Invalid Xtream stream filename.')
    url = f'{base}/{_FOLDER[section]}/{quote(username, safe="")}/{quote(password, safe="")}/{filename}'
    return url, normalize_request_headers(source.request_headers)
