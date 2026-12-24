"""The programme guide of a direct source: an XMLTV file kept in SQLite. No Qt imports.

It belongs to one source and is replaced whole. Programmes are found by guide
channel and time, so the guide window reads only the hours and channels it
shows. A server's guide has nothing to do with this one.

Channels the source's own guide says nothing about can take one of the free
guides on the internet, found as for the built-in server and from the same
downloads. Only the names of countries are looked up there, never channels.
"""

import hashlib
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import requests

from .catalog_import import run_process
from .channel_info import NowNext, channel_key
from .errors import PlaylistError
from .guide_feeds import (
    PORTAL_GUIDE, GuideCache, GuideError, GuideSource, _copy, _download, _elements, build_index, is_web_address,
    open_guide, parse_time, summarize, wanted_programmes,
)
from .guide_match import ServerChannel, assign
from .guide_update import GuideSearch, refresh_sources, search_guides
from .iptv_catalog import Catalog, StaleCatalog, fold
from .models import EpgEvent
from .stalker import made_up_guide_id

SCHEMA = 3
# How long a guide is used before it is read again, and sooner when the provider's failed.
GUIDE_SECONDS = 12 * 3600
FAILED_SECONDS = 3600
# How long a country without other guides is not looked at again.
SEARCH_SECONDS = 7 * 24 * 3600
# Channels the countries and guides are chosen by.
SAMPLE = 20000
# Programmes kept: from yesterday, for as long as the guide window goes.
KEEP_BEFORE = 24 * 3600
KEEP_AFTER = 14 * 24 * 3600
# A programme without an end lasts until the next one, but no longer than this.
LONGEST = 4 * 3600
# Rows in the guide window. More could not be found by scrolling.
MAX_CHANNELS = 500
NO_PROGRAMMES = 'The guide has no programmes for the coming days.'
_TABLES = (
    'CREATE TABLE IF NOT EXISTS meta(location TEXT, revision TEXT, updated INTEGER)',
    'CREATE TABLE IF NOT EXISTS station(id INTEGER PRIMARY KEY, key TEXT UNIQUE, name TEXT, folded TEXT)',
    '''CREATE TABLE IF NOT EXISTS programme(
        id INTEGER PRIMARY KEY, station INTEGER, start INTEGER, stop INTEGER,
        title TEXT, subtitle TEXT, description TEXT)''',
    # Channels that take an online guide, by their key in the catalog.
    # ``shift`` is the minutes its programmes come later, as on a "+1" channel.
    'CREATE TABLE IF NOT EXISTS link(channel BLOB PRIMARY KEY, station TEXT, shift INTEGER)',
    # Online guides in use, and every channel they have, to choose from.
    'CREATE TABLE IF NOT EXISTS feed(key TEXT PRIMARY KEY, location TEXT, name TEXT)',
    'CREATE TABLE IF NOT EXISTS offer(key TEXT PRIMARY KEY, id TEXT, name TEXT, folded TEXT)',
    'CREATE TABLE IF NOT EXISTS country(code TEXT PRIMARY KEY, searched INTEGER)',
)
_NAMES = ('meta', 'station', 'programme', 'link', 'feed', 'offer', 'country')
_INSERT = 'INSERT INTO programme(station,start,stop,title,subtitle,description) VALUES(?,?,?,?,?,?)'


def station_key(guide_id):
    """Playlists and guides rarely agree on capitals. SQLite's lower() does the same."""
    return ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in str(guide_id or '').strip())


def _text(element, tag):
    found = element.find(tag)
    return (found.text or '').strip() if found is not None else ''


def _programme(element, now):
    """(start, stop, title, subtitle, description), or None when it is not to be kept."""
    start = parse_time(element.get('start') or '')[0]
    stop = parse_time(element.get('stop') or '')[0]
    if start is None or start > now + KEEP_AFTER or (stop or start + LONGEST) < now - KEEP_BEFORE:
        return None
    if stop is not None and stop <= start:
        return None
    return start, stop, _text(element, 'title'), _text(element, 'sub-title'), _text(element, 'desc')


def feed_key(location):
    return hashlib.sha256(location.encode()).hexdigest()[:12]


def online_key(location, guide_id):
    """The station of an online guide. No provider's guide id has this form."""
    return f'{feed_key(location)}|{station_key(guide_id)}'


class _Online:
    """The free guides for the channels a source's own guide leaves out."""

    def __init__(self, options, now, covered, cancelled):
        self.cache = GuideCache(options['cache'])
        self.sources = []
        self.searched = {}
        # {channel key: (station key, shift)}
        self.links = {}
        # {location: {guide id: name}} to read programmes for.
        self.wanted = {}
        self.index = None
        chosen = set(options['assigned'])
        with closing(Catalog(options['directory'], options['source'])) as catalog:
            if catalog.info() is None:
                return
            sample = []
            for batch in self._channels(catalog):
                sample += self._without(batch, covered)
                if len(sample) >= SAMPLE:
                    break
            self.sources = [GuideSource(location, 'direct', name=name) for location, name in options['feeds']]
            self._refresh(self.sources, now, cancelled)
            recent = {code: when for code, when in options['countries'].items() if 0 <= now - when < SEARCH_SECONDS}
            self.index = build_index(self.cache, self.sources)
            assigned = assign(sample, self.index, {})
            found, searched = search_guides(
                self.cache, {'url': 'direct'}, self.sources, sample, assigned, {},
                GuideSearch(tuple(recent)), lambda _text: None, cancelled)
            self.searched = {**recent, **dict.fromkeys(searched, int(now))}
            if found:
                self._refresh(found, now, cancelled)
                self.sources += found
            self.index = build_index(self.cache, self.sources)
            for batch in self._channels(catalog):
                if cancelled():
                    raise PlaylistError('Stopped.')
                for channel, match in assign(self._without(batch, covered), self.index, {}).items():
                    if match.channel.programmes:
                        self.links[bytes.fromhex(channel)] = (
                            online_key(match.channel.source, match.channel.id), match.shift)
                        self.wanted.setdefault(match.channel.source, {})[match.channel.id] = match.channel.name
        for guide in self.index.channels:
            if online_key(guide.source, guide.id) in chosen:
                self.wanted.setdefault(guide.source, {})[guide.id] = guide.name

    @staticmethod
    def _channels(catalog):
        """The channels in lists. When the playlist is read again meanwhile, the new list from its start.

        This takes a minute and a playlist is often updated just after it was
        opened. Channels keep their keys, so what the old list gave still holds.
        """
        while True:
            info = catalog.info()
            if info is None:
                return
            try:
                yield from catalog.all_channels(info[0])
                return
            except StaleCatalog:
                continue

    def _refresh(self, sources, now, cancelled):
        """Download what is old. The built-in server uses the same copies, so its downloads count too."""
        for source in sources:
            try:
                source.updated = os.path.getmtime(self.cache.file(source.location))
            except OSError:
                pass
        refresh_sources(self.cache, sources, cancelled=cancelled, now=now)

    @staticmethod
    def _without(batch, covered):
        return [ServerChannel(key.hex(), name, groups=(group,) if group else (),
                              epg_ids=() if not guide or made_up_guide_id(guide) else (guide,))
                for key, name, guide, group in batch if station_key(guide) not in covered]


def _covered(download, now, cancelled):
    """The stations a guide has something to come for."""
    channels = summarize(download, cancelled).channels
    return {station_key(ident) for ident, info in channels.items() if info['last'] > now}


def import_guide(path, download, location, now, online, cancelled, progress):
    """Read a downloaded guide, or none, into the file at ``path``, and online ones where it says nothing.

    It runs in a process of its own. ``online`` is None or what ``_Online`` needs.
    """
    problem = online['problem'] if online is not None else ''
    covered = set()
    if download:
        try:
            covered = _covered(download, now, cancelled)
        except GuideError as error:
            if online is None or cancelled():
                raise
            download, problem = '', str(error)
    extra = _Online(online, now, covered, cancelled) if online is not None else None
    with closing(sqlite3.connect(path, timeout=10, isolation_level=None)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=NORMAL')
        db.execute('BEGIN IMMEDIATE')
        try:
            before = 0
            if db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA:
                before = db.execute('SELECT count(*) FROM programme WHERE stop>?', (now,)).fetchone()[0]
            for table in _NAMES:
                db.execute('DROP TABLE IF EXISTS ' + table)
            for statement in _TABLES:
                db.execute(statement)
            stations, rows, count = {}, [], 0

            def station(key, name, plain):
                if key not in stations:
                    stations[key] = [len(stations) + 1, name or plain]
                elif name and stations[key][1] == plain:
                    stations[key][1] = name
                return stations[key][0]

            def keep(number, programme):
                nonlocal count
                rows.append((number, *programme))
                if len(rows) == 1000:
                    count += len(rows)
                    db.executemany(_INSERT, rows)
                    rows.clear()
                    progress(count)

            if download:
                with open_guide(download) as handle:
                    for number, element in enumerate(_elements(handle)):
                        if not number % 1000 and cancelled():
                            raise PlaylistError('Stopped.')
                        guide_id = (element.get('id' if element.tag == 'channel' else 'channel') or '').strip()
                        if not guide_id:
                            continue
                        if element.tag == 'channel':
                            station(station_key(guide_id), _text(element, 'display-name'), guide_id)
                            continue
                        programme = _programme(element, now)
                        if programme is not None:
                            keep(station(station_key(guide_id), '', guide_id), programme)
            if extra is not None:
                for place, wanted in extra.wanted.items():
                    for element in wanted_programmes(extra.cache.file(place), wanted, cancelled):
                        programme = _programme(element, now)
                        if programme is not None:
                            ident = element.get('channel')
                            keep(station(online_key(place, ident), wanted[ident], ident), programme)
                db.executemany('INSERT INTO link VALUES(?,?,?)', ((key, *link) for key, link in extra.links.items()))
                db.executemany('INSERT INTO feed VALUES(?,?,?)',
                               [(feed_key(item.location), item.location, item.name) for item in extra.sources])
                db.executemany('INSERT INTO country VALUES(?,?)', extra.searched.items())
                if extra.index is not None:
                    db.executemany('INSERT OR IGNORE INTO offer VALUES(?,?,?,?)', (
                        (online_key(guide.source, guide.id), guide.id, guide.name, fold(guide.name))
                        for guide in extra.index.channels if guide.programmes))
            db.executemany(_INSERT, rows)
            count += len(rows)
            if not count and (extra is None or before):
                raise PlaylistError(problem or NO_PROGRAMMES)
            db.executemany('INSERT INTO station VALUES(?,?,?,?)',
                           ((number, key, name, fold(name)) for key, (number, name) in stations.items()))
            # A guide put together from several has some programmes twice.
            db.execute('CREATE INDEX programme_time ON programme(station,start)')
            db.execute('DELETE FROM programme WHERE id NOT IN (SELECT min(id) FROM programme GROUP BY station,start)')
            _end_programmes(db)
            # Guides name many channels they have nothing on.
            db.execute('DELETE FROM station WHERE id NOT IN (SELECT station FROM programme)')
            db.execute('DELETE FROM link WHERE station NOT IN (SELECT key FROM station)')
            if cancelled():
                raise PlaylistError('Stopped.')
            db.execute('INSERT INTO meta VALUES(?,?,?)', (
                location, uuid.uuid4().hex, int(now) - (GUIDE_SECONDS - FAILED_SECONDS if problem else 0)))
            db.execute(f'PRAGMA user_version={SCHEMA}')
            db.execute('COMMIT')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise


def _end_programmes(db):
    """One without an end lasts until the next."""
    db.execute("""UPDATE programme SET stop=min(start+?, coalesce(
        (SELECT min(n.start) FROM programme n WHERE n.station=programme.station AND n.start>programme.start),
        start+?)) WHERE stop IS NULL""", (LONGEST, LONGEST))


def import_station(path, cache, key, now, cancelled, progress):
    """Add one channel of an online guide that nothing took so far."""
    with closing(sqlite3.connect(path, timeout=10, isolation_level=None)) as db:
        found = db.execute("""SELECT f.location,o.id,o.name FROM offer o JOIN feed f ON f.key=substr(o.key,1,12)
                              WHERE o.key=? AND o.key NOT IN (SELECT key FROM station)""", (key,)).fetchone()
        if found is None:
            return
        location, ident, name = found
        try:
            rows = [_programme(element, now) for element in
                    wanted_programmes(GuideCache(cache).file(location), {ident}, cancelled)]
        except OSError as error:
            raise PlaylistError(NO_PROGRAMMES) from error
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO station(key,name,folded) VALUES(?,?,?)', (key, name, fold(name)))
        number = db.execute('SELECT id FROM station WHERE key=?', (key,)).fetchone()[0]
        db.executemany(_INSERT, {row[0]: (number, *row) for row in rows if row}.values())
        _end_programmes(db)
        db.execute('COMMIT')


class Wanted(dict):
    """``{station key: [channel, …]}``, and in ``shifts`` the seconds by channel uuid that programmes come later."""

    shifts = {}


class NativeGuide:
    """The guide of one source. Any worker may call it; each call opens the file itself."""

    def __init__(self, directory, source_id):
        self.source_id = source_id
        self.path = Path(directory) / f'{source_id}-guide.sqlite3'

    @contextmanager
    def _open(self):
        """A read-only snapshot, or None when there is no guide yet."""
        if not self.path.exists():
            yield None
            return
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
                yield None
                return
            db.execute('BEGIN')
            yield db
            db.rollback()

    def refresh(self, location, headers=None, cancelled=lambda: False, progress=lambda count: None, now=None,
                portal_guide=None, online=None):
        """Download the guide and replace this one. The last good guide stays when that fails.

        ``portal_guide(state_id, out, cancelled)`` writes the guide of a portal.
        ``online`` looks for free guides where the source's own, which may be
        '', has nothing: a dict of the catalog's ``directory``, the ``source``,
        the ``cache`` folder of downloads and the ``assigned`` station keys.
        Returns why the source's own guide could not be had, or ''.
        """
        now = now or time.time()
        if online is not None:
            online = {**online, **self._online_state(), 'problem': ''}
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = self.path.parent / f'{self.source_id}-{uuid.uuid4().hex}.part'
        problem = ''
        try:
            try:
                if location:
                    self._fetch(location, part, headers, cancelled, portal_guide)
            except GuideError as error:
                if online is None or cancelled():
                    raise
                problem = online['problem'] = str(error)
                part.unlink(missing_ok=True)
            run_process(import_guide_file, (
                str(self.path), str(part) if part.exists() else '', location, now, online), cancelled, progress)
            return problem
        except GuideError as error:
            raise PlaylistError(str(error)) from error
        finally:
            part.unlink(missing_ok=True)

    @staticmethod
    def _fetch(location, part, headers, cancelled, portal_guide):
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as out:
            if location.startswith(PORTAL_GUIDE) and portal_guide is not None:
                portal_guide(location[len(PORTAL_GUIDE):], out, cancelled)
            elif is_web_address(location):
                with requests.Session() as session:
                    session.headers.update(dict(headers or {}))
                    _download(location, out, lambda *_: None, cancelled, session)
            else:
                _copy(location, out)

    def _online_state(self):
        with self._open() as db:
            if db is None:
                return {'feeds': [], 'countries': {}}
            return {'feeds': db.execute('SELECT location,name FROM feed').fetchall(),
                    'countries': dict(db.execute('SELECT code,searched FROM country'))}

    def add_station(self, key, cache, cancelled=lambda: False, now=None):
        """Make sure a channel chosen from ``stations`` has its programmes here."""
        if '|' in key:
            run_process(import_station, (str(self.path), str(cache), key, now or time.time()),
                        cancelled, lambda _count: None)

    def info(self):
        """``(location, revision, updated)``, or None."""
        with self._open() as db:
            return db and db.execute('SELECT location,revision,updated FROM meta').fetchone()

    def erase(self):
        """Empty the file. Deleting it would break whoever is reading it."""
        if not self.path.exists():
            return
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            for table in _NAMES:
                db.execute('DROP TABLE IF EXISTS ' + table)
            db.execute('PRAGMA user_version=0')
            db.execute('COMMIT')
            try:
                db.execute('VACUUM')
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            except sqlite3.OperationalError:
                # Being read: the space is used again by the next guide.
                pass

    def stations(self, text='', limit=100):
        """``(key, name)`` of the guide's channels with ``text`` in the name or id."""
        with self._open() as db:
            if db is None:
                return []
            return db.execute("""SELECT key,name FROM (SELECT key,name,folded FROM station UNION
                                                      SELECT key,name,folded FROM offer)
                                 WHERE instr(folded,?) OR instr(key,?) GROUP BY key
                                 ORDER BY folded LIMIT ?""", (fold(text), station_key(text), limit)).fetchall()

    def wanted(self, channels, assigned=None, shifts=None):
        """What the queries below are asked for: the station of each channel, online guides included.

        ``assigned`` and ``shifts``, in minutes, are the user's own choices by channel key.
        """
        channels = list(channels)
        assigned, shifts = assigned or {}, shifts or {}
        links, moved = {}, {}
        with self._open() as db:
            if db is not None:
                for start in range(0, len(channels), 500):
                    keys = [bytes.fromhex(channel.uuid.partition('-')[2]) for channel in channels[start:start + 500]]
                    for key, station, shift in db.execute(
                            f"SELECT channel,station,shift FROM link WHERE channel IN ({','.join('?' * len(keys))})",
                            keys):
                        links[key.hex()] = station
                        if key.hex() not in assigned:
                            moved[key.hex()] = shift
        moved.update(shifts)
        result = Wanted(by_station(channels, {**links, **assigned}))
        result.shifts = {channel.uuid: 60 * moved[key] for channel in channels
                         if moved.get(key := channel.uuid.partition('-')[2])}
        return result

    def current(self, channel, assigned=None, shifts=None):
        """``(name of the station a channel takes, minutes of shift)`` for the window that changes them."""
        wanted = self.wanted([channel], assigned, shifts)
        with self._open() as db:
            key = next(iter(wanted), '')
            row = db.execute('SELECT name FROM station WHERE key=?', (key,)).fetchone() if db else None
        return row[0] if row else '', wanted.shifts.get(channel.uuid, 0) // 60

    def channels(self, open_catalog, revision, group=None, assigned=None, anchor='', limit=MAX_CHANNELS):
        """The first channels of a group that have a guide, in the list's order, and ``anchor`` among them.

        ``assigned`` is ``{channel key: station key}`` where the user chose a guide.
        """
        assigned = assigned or {}
        if not self.info():
            return []
        with open_catalog() as catalog:
            return catalog.with_guide(revision, self.path, group, assigned, anchor, limit)

    def _events(self, db, wanted, start, stop, extra='', params=(), limit=100000):
        """``wanted`` comes from the method of that name. Channels that share a guide each get their own events."""
        shifts = getattr(wanted, 'shifts', {})
        earliest, latest = min(shifts.values(), default=0), max(shifts.values(), default=0)
        db.execute('CREATE TEMP TABLE IF NOT EXISTS wanted(key TEXT PRIMARY KEY)')
        db.execute('DELETE FROM temp.wanted')
        db.executemany('INSERT INTO temp.wanted VALUES(?)', [(key,) for key in wanted])
        # No programme is longer than a day, so older rows are not looked at.
        rows = db.execute(f"""SELECT s.key,p.id,p.start,p.stop,p.title,p.subtitle,p.description
            FROM temp.wanted w CROSS JOIN station s ON s.key=w.key CROSS JOIN programme p ON p.station=s.id
            WHERE p.start>? AND p.start<? AND p.stop>? {extra} ORDER BY p.start LIMIT ?""",
                          (start - 24 * 3600 - max(latest, 0), stop - min(earliest, 0), start - max(latest, 0),
                           *params, limit)).fetchall()
        found = [EpgEvent(start=begin + shift, stop=end + shift, title=title, subtitle=subtitle, description=description,
                         channel_uuid=channel.uuid, channel_name=channel.name,
                         # Unlike a server's, it is only for telling events apart in one window.
                         event_id=number * MAX_CHANNELS + place)
                for key, number, begin, end, title, subtitle, description in rows
                for place, channel in enumerate(wanted[key][:MAX_CHANNELS])
                for shift in (shifts.get(channel.uuid, 0),) if begin + shift < stop and end + shift > start]
        return sorted(found, key=lambda event: event.start)[:limit] if shifts else found

    def events(self, wanted, start, stop):
        with self._open() as db:
            return self._events(db, wanted, start, stop) if db else []

    def search(self, wanted, text, start, stop=None, limit=200):
        words = fold(text)
        with self._open() as db:
            if db is None:
                return []
            db.create_function('fold', 1, lambda value: fold(value or ''), deterministic=True)
            return self._events(
                db, wanted, start, stop or start + KEEP_AFTER,
                'AND (instr(fold(p.title),?) OR instr(fold(p.subtitle),?) OR instr(fold(p.description),?))',
                (words, words, words), limit)

    def now_next(self, wanted, now=None):
        """``{channel key: NowNext}``, as the channel list shows them."""
        now = int(now or time.time())
        result = {}
        by_uuid = {channel.uuid: channel for channels in wanted.values() for channel in channels}
        for event in self.events(wanted, now, now + 12 * 3600):
            entry = result.setdefault(channel_key(by_uuid[event.channel_uuid]), NowNext())
            if event.start <= now and entry.now is None:
                entry.now = event
            elif event.start > now and entry.next is None:
                entry.next = event
        return result


def import_guide_file(path, download, location, now, online, cancelled, progress):
    try:
        import_guide(path, download, location, now, online, cancelled, progress)
    except GuideError as error:
        raise PlaylistError(str(error)) from error


def by_station(channels, assigned=None):
    """``{station key: [channel, …]}`` for the queries above. Channels without a guide are left out."""
    wanted = {}
    for channel in channels:
        key = (assigned or {}).get(channel.uuid.partition('-')[2]) or station_key((channel.raw or {}).get('tvg-id'))
        if key:
            wanted.setdefault(key, []).append(channel)
    return wanted

