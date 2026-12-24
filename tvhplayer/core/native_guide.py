"""The programme guide of a direct source: an XMLTV file kept in SQLite. No Qt imports.

It belongs to one source and is replaced whole. Programmes are found by guide
channel and time, so the guide window reads only the hours and channels it
shows. A server's guide has nothing to do with this one.
"""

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
from .guide_feeds import PORTAL_GUIDE, GuideError, _copy, _download, _elements, is_web_address, open_guide, parse_time
from .iptv_catalog import fold
from .models import EpgEvent

SCHEMA = 1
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
)


def station_key(guide_id):
    """Playlists and guides rarely agree on capitals. SQLite's lower() does the same."""
    return ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in str(guide_id or '').strip())


def _text(element, tag):
    found = element.find(tag)
    return (found.text or '').strip() if found is not None else ''


def import_guide(path, download, location, now, cancelled, progress):
    """Read a downloaded guide into the file at ``path``. It runs in a process of its own."""
    with closing(sqlite3.connect(path, timeout=10, isolation_level=None)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=NORMAL')
        db.execute('BEGIN IMMEDIATE')
        try:
            for table in ('meta', 'station', 'programme'):
                db.execute('DROP TABLE IF EXISTS ' + table)
            for statement in _TABLES:
                db.execute(statement)
            stations, rows, count = {}, [], 0

            def station(guide_id, name=''):
                key = station_key(guide_id)
                if key not in stations:
                    stations[key] = [len(stations) + 1, name or guide_id.strip()]
                elif name and stations[key][1] == guide_id.strip():
                    stations[key][1] = name
                return stations[key][0]

            with open_guide(download) as handle:
                for number, element in enumerate(_elements(handle)):
                    if not number % 1000 and cancelled():
                        raise PlaylistError('Stopped.')
                    guide_id = element.get('id' if element.tag == 'channel' else 'channel') or ''
                    if not guide_id.strip():
                        continue
                    if element.tag == 'channel':
                        station(guide_id, _text(element, 'display-name'))
                        continue
                    start = parse_time(element.get('start') or '')[0]
                    stop = parse_time(element.get('stop') or '')[0]
                    if start is None or start > now + KEEP_AFTER or (stop or start + LONGEST) < now - KEEP_BEFORE:
                        continue
                    if stop is not None and stop <= start:
                        continue
                    rows.append((station(guide_id), start, stop, _text(element, 'title'),
                                 _text(element, 'sub-title'), _text(element, 'desc')))
                    if len(rows) == 1000:
                        count += len(rows)
                        db.executemany('INSERT INTO programme(station,start,stop,title,subtitle,description) '
                                       'VALUES(?,?,?,?,?,?)', rows)
                        rows.clear()
                        progress(count)
            db.executemany('INSERT INTO programme(station,start,stop,title,subtitle,description) '
                           'VALUES(?,?,?,?,?,?)', rows)
            if not count + len(rows):
                raise PlaylistError(NO_PROGRAMMES)
            db.executemany('INSERT INTO station VALUES(?,?,?,?)',
                           ((number, key, name, fold(name)) for key, (number, name) in stations.items()))
            # A guide put together from several has some programmes twice.
            db.execute('CREATE INDEX programme_time ON programme(station,start)')
            db.execute('DELETE FROM programme WHERE id NOT IN (SELECT min(id) FROM programme GROUP BY station,start)')
            db.execute("""UPDATE programme SET stop=min(start+?, coalesce(
                (SELECT min(n.start) FROM programme n WHERE n.station=programme.station AND n.start>programme.start),
                start+?)) WHERE stop IS NULL""", (LONGEST, LONGEST))
            # Guides name many channels they have nothing on.
            db.execute('DELETE FROM station WHERE id NOT IN (SELECT station FROM programme)')
            if cancelled():
                raise PlaylistError('Stopped.')
            db.execute('INSERT INTO meta VALUES(?,?,?)', (location, uuid.uuid4().hex, int(now)))
            db.execute(f'PRAGMA user_version={SCHEMA}')
            db.execute('COMMIT')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise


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
                portal_guide=None):
        """Download the guide and replace this one. The last good guide stays when that fails.

        ``portal_guide(state_id, out, cancelled)`` writes the guide of a portal.
        """
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = self.path.parent / f'{self.source_id}-{uuid.uuid4().hex}.part'
        try:
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as out:
                if location.startswith(PORTAL_GUIDE) and portal_guide is not None:
                    portal_guide(location[len(PORTAL_GUIDE):], out, cancelled)
                elif is_web_address(location):
                    with requests.Session() as session:
                        session.headers.update(dict(headers or {}))
                        _download(location, out, lambda *_: None, cancelled, session)
                else:
                    _copy(location, out)
            run_process(import_guide_file, (str(self.path), str(part), location, now or time.time()),
                        cancelled, progress)
        except GuideError as error:
            raise PlaylistError(str(error)) from error
        finally:
            part.unlink(missing_ok=True)

    def info(self):
        """``(location, revision, updated)``, or None."""
        with self._open() as db:
            return db and db.execute('SELECT location,revision,updated FROM meta').fetchone()

    def erase(self):
        for suffix in ('', '-wal', '-shm'):
            path = self.path.with_name(self.path.name + suffix)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # Windows, while it is being read. Empty it instead.
                with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
                    for table in ('meta', 'station', 'programme'):
                        db.execute('DROP TABLE IF EXISTS ' + table)
                    db.execute('PRAGMA user_version=0')
                return

    def stations(self, text='', limit=100):
        """``(key, name)`` of the guide's channels with ``text`` in the name or id."""
        with self._open() as db:
            if db is None:
                return []
            return db.execute("""SELECT key,name FROM station WHERE instr(folded,?) OR instr(key,?)
                                 ORDER BY folded LIMIT ?""", (fold(text), station_key(text), limit)).fetchall()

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
        """``wanted`` is ``{station key: [channel, …]}``. Channels that share a guide each get their own events."""
        db.execute('CREATE TEMP TABLE IF NOT EXISTS wanted(key TEXT PRIMARY KEY)')
        db.execute('DELETE FROM temp.wanted')
        db.executemany('INSERT INTO temp.wanted VALUES(?)', [(key,) for key in wanted])
        # No programme is longer than a day, so older rows are not looked at.
        rows = db.execute(f"""SELECT s.key,p.id,p.start,p.stop,p.title,p.subtitle,p.description
            FROM temp.wanted w CROSS JOIN station s ON s.key=w.key CROSS JOIN programme p ON p.station=s.id
            WHERE p.start>? AND p.start<? AND p.stop>? {extra} ORDER BY p.start LIMIT ?""",
                          (start - 24 * 3600, stop, start, *params, limit)).fetchall()
        return [EpgEvent(start=begin, stop=end, title=title, subtitle=subtitle, description=description,
                         channel_uuid=channel.uuid, channel_name=channel.name,
                         # Unlike a server's, it is only for telling events apart in one window.
                         event_id=number * MAX_CHANNELS + place)
                for key, number, begin, end, title, subtitle, description in rows
                for place, channel in enumerate(wanted[key][:MAX_CHANNELS])]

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


def import_guide_file(path, download, location, now, cancelled, progress):
    try:
        import_guide(path, download, location, now, cancelled, progress)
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

