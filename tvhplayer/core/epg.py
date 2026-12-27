"""TV guides, apart from where channels come from. No Qt imports.

A guide tells what is on a station, whoever sends it. ``Epg`` is one file with
every guide this app reads, each kept once:

    feed      a guide: a provider's own, or a free one from the internet
    station   a channel of a guide, with its programmes
    binding   which stations a source's channel takes when its own guide has
              nothing, or ends early: found by ``epg_update``
    source    whose own guide a feed is, and when it was last read

A source is known here by an id and its channels by a key, a name and a guide
id. Sources share guides, never channels. What the user chose is not here but
with the user's other choices: this file can be thrown away and made again.

A channel takes its own guide's station, then those bound to it. Each goes on
where the one before it ends, so two guides are never mixed at one time.
TVHeadend keeps its own guide, which is not in this file.
"""

import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

import requests

from .channel_info import NowNext, channel_key
from .errors import PlaylistError
from .guide_feeds import PORTAL_GUIDE, GuideError, _copy, _download, is_web_address
from .iptv_catalog import fold
from .models import EpgEvent
from .worker_process import run_process

SCHEMA = 1
# How long a guide is used before it is read again, and sooner when the provider's failed.
GUIDE_SECONDS = 12 * 3600
FAILED_SECONDS = 3600
# Programmes kept: from yesterday, for as long as the guide window goes.
KEEP_BEFORE = 24 * 3600
KEEP_AFTER = 14 * 24 * 3600
# Rows in the guide window. More could not be found by scrolling.
MAX_CHANNELS = 500
# The next guide may begin a little before the last one ends.
SEAM = 5 * 60
FAILED = 'The TV guide could not be read.'

# The same titles are looked through again with every letter typed.
_folded = lru_cache(maxsize=65536)(fold)
NAMES = ('source', 'feed', 'station', 'programme', 'binding', 'chosen', 'offer', 'country')
TABLES = (
    'CREATE TABLE source(id TEXT PRIMARY KEY, feed TEXT, location TEXT, revision TEXT, updated INTEGER)',
    # ``version``: the date of the download the stations are from.
    'CREATE TABLE feed(key TEXT PRIMARY KEY, location TEXT, name TEXT, version REAL, online INTEGER)',
    # ``key`` is the feed's and the station's id; ``last`` is when its programmes end.
    '''CREATE TABLE station(id INTEGER PRIMARY KEY, key TEXT UNIQUE, feed TEXT, name TEXT, folded TEXT,
                            last INTEGER)''',
    'CREATE INDEX station_feed ON station(feed)',
    '''CREATE TABLE programme(id INTEGER PRIMARY KEY, station INTEGER, start INTEGER, stop INTEGER,
                              title TEXT, subtitle TEXT, description TEXT)''',
    'CREATE INDEX programme_time ON programme(station,start)',
    # ``rank`` 0 comes first. ``shift`` is the minutes programmes come later, as on a "+1" channel.
    '''CREATE TABLE binding(source TEXT, channel BLOB, rank INTEGER, station TEXT, shift INTEGER,
                            PRIMARY KEY(source,channel,rank)) WITHOUT ROWID''',
    # Stations the user picked, which are kept though nothing is bound to them.
    'CREATE TABLE chosen(source TEXT, station TEXT, PRIMARY KEY(source,station)) WITHOUT ROWID',
    # Every channel of the online guides in use, to pick from.
    'CREATE TABLE offer(key TEXT PRIMARY KEY, feed TEXT, id TEXT, name TEXT, folded TEXT)',
    # Where other guides were looked for, for which source.
    'CREATE TABLE country(source TEXT, code TEXT, searched INTEGER, PRIMARY KEY(source,code)) WITHOUT ROWID',
)


def station_key(guide_id):
    """Playlists and guides rarely agree on capitals. SQLite's lower() does the same."""
    return ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in str(guide_id or '').strip())


def feed_key(location, headers=None):
    """What a guide is known by. ``headers`` can hold a login or a region, by which one address gives different guides."""
    if not location:
        return ''
    asked = location + ('\0' + json.dumps(sorted(dict(headers).items())) if headers else '')
    return hashlib.sha256(asked.encode()).hexdigest()[:12]


def full_key(location, guide_id):
    """A station among all guides. The user's choices hold it, so its form cannot change."""
    return f'{feed_key(location)}|{station_key(guide_id)}'


def connect(path):
    """Open the file for writing, made anew when it is of another version."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=NORMAL')
        if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
                for name in NAMES:
                    db.execute('DROP TABLE IF EXISTS ' + name)
                for statement in TABLES:
                    db.execute(statement)
                db.execute(f'PRAGMA user_version={SCHEMA}')
            db.execute('COMMIT')
        return db
    except BaseException:
        db.close()
        raise


def tidy(db):
    """Drop what no source uses any more. Inside the caller's transaction."""
    db.execute("""DELETE FROM feed WHERE NOT online AND key NOT IN (SELECT feed FROM source) OR online AND key NOT IN
                  (SELECT substr(station,1,12) FROM binding UNION SELECT substr(station,1,12) FROM chosen)""")
    db.execute("""DELETE FROM station WHERE feed NOT IN (SELECT key FROM feed)
                  OR feed IN (SELECT key FROM feed WHERE online)
                  AND key NOT IN (SELECT station FROM binding UNION SELECT station FROM chosen)""")
    db.execute('DELETE FROM programme WHERE station NOT IN (SELECT id FROM station)')
    db.execute('DELETE FROM offer WHERE feed NOT IN (SELECT key FROM feed)')
    db.execute('DELETE FROM binding WHERE station NOT IN (SELECT key FROM station)')


class Epg:
    """The file of guides. Any worker may use it; each call opens it."""

    def __init__(self, path):
        self.path = Path(path)

    def source(self, source_id, key=None):
        """``key`` gives a channel's key, as hexadecimal, where that is not the end of its uuid."""
        return SourceGuide(self, source_id, key or (lambda channel: channel.uuid.partition('-')[2]))

    def online(self):
        """``([(address, name, when read, channels that use it)], codes of the countries looked at)``, of every source."""
        with self.reading() as db:
            if db is None:
                return [], []
            used = dict(db.execute('''SELECT substr(station,1,12),count(*) FROM
                (SELECT DISTINCT source,channel,station FROM binding) GROUP BY 1'''))
            feeds = [(location, name, version, used.get(key, 0)) for key, location, name, version in db.execute(
                'SELECT key,location,name,version FROM feed WHERE online ORDER BY name')]
            return feeds, [code for code, in db.execute('SELECT DISTINCT code FROM country ORDER BY code')]

    def drop_online(self, unwanted):
        """Stop using the online guides whose address is ``unwanted(address)``, for every source."""
        if not self.path.exists():
            return
        with closing(connect(self.path)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                for key, location in db.execute('SELECT key,location FROM feed WHERE online').fetchall():
                    if unwanted(location):
                        db.execute('DELETE FROM binding WHERE substr(station,1,12)=?', (key,))
                        db.execute('DELETE FROM chosen WHERE substr(station,1,12)=?', (key,))
                tidy(db)
                db.execute('COMMIT')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise

    def search_again(self):
        """Look at every country again with the next update, as more may be found now."""
        if self.path.exists():
            with closing(connect(self.path)) as db:
                db.execute('DELETE FROM country')

    @contextmanager
    def reading(self):
        """A snapshot, or None when there is nothing yet."""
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


class Wanted:
    """The stations some channels take: ``{station's number: [(channel, seconds later, not before), …]}``.

    Numbers hold only until a guide is read again, so programmes are asked for
    with new ones, from what is kept here of the question.
    """

    def __init__(self, channels=(), assigned=None, shifts=None):
        self.channels, self.assigned, self.shifts = channels, assigned or {}, shifts or {}
        # Which state of the file the numbers are of, and the same question with newer ones.
        self.state, self.newer = None, None
        self.stations = {}
        # {channel uuid: (name of its first station, seconds later)}
        self.first = {}

    def add(self, number, channel, shift, since):
        self.stations.setdefault(number, []).append((channel, shift, since))


class SourceGuide:
    """The guide of one source's channels, whichever guides it is made of."""

    def __init__(self, epg, source_id, key):
        self.epg, self.source_id, self._key = epg, source_id, key

    def info(self):
        """``(location, revision, updated)``, or None when it was never read."""
        with self.epg.reading() as db:
            return db and db.execute('SELECT location,revision,updated FROM source WHERE id=?',
                                     (self.source_id,)).fetchone()

    def is_fresh(self, location, headers=None, now=None):
        """Whether the guide from there, asked for with these headers, need not be read again."""
        with self.epg.reading() as db:
            row = db and db.execute('SELECT location,feed,updated FROM source WHERE id=?', (self.source_id,)).fetchone()
        return bool(row and row[:2] == (location, feed_key(location, headers))
                    and 0 <= (now or time.time()) - row[2] < GUIDE_SECONDS)

    def _own(self, db):
        row = db.execute('SELECT feed FROM source WHERE id=?', (self.source_id,)).fetchone()
        return row[0] if row else ''

    # Updating

    def refresh(self, location, headers=None, cancelled=lambda: False, progress=lambda count: None, now=None,
                portal_guide=None, online=None, log='', name=''):
        """Read the source's own guide again, and online ones for what it lacks. What there was stays on failure.

        ``location`` is '' for a source without one. ``portal_guide(state_id,
        out, cancelled)`` writes a portal's. ``online`` is None, or a dict of
        ``channels``, which gives the source's channels in the other process,
        the ``cache`` folder of downloads and the ``assigned`` station keys.
        Returns why the source's own guide could not be had, or ''.
        """
        from .epg_update import update_source

        folder = self.epg.path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = folder / f'guide-{uuid.uuid4().hex}.part'
        problem = ''
        try:
            try:
                if location:
                    progress(("Downloading the provider's guide…", 0, 0))
                    self._fetch(location, part, headers, cancelled, portal_guide)
            except GuideError as error:
                if online is None or cancelled():
                    raise PlaylistError(str(error)) from error
                problem = str(error)
                part.unlink(missing_ok=True)
            run_process(update_source, (str(self.epg.path), {
                'source': self.source_id, 'location': location, 'own': feed_key(location, headers), 'download': str(part) if part.exists() else '',
                'log': log, 'name': name, 'problem': problem, 'now': int(now or time.time()), 'online': online,
            }), cancelled, progress, FAILED)
            return problem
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

    def add_station(self, key, cache, cancelled=lambda: False, now=None):
        """Make sure a station picked from ``stations`` has its programmes here."""
        from .epg_update import add_station

        if '|' in key:
            run_process(add_station, (str(self.epg.path), self.source_id, key, str(cache), int(now or time.time())),
                        cancelled, lambda _count: None, FAILED)

    def erase(self):
        """Forget the source. Guides that others use stay."""
        if not self.epg.path.exists():
            return
        with closing(connect(self.epg.path)) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM source WHERE id=?', (self.source_id,))
            for table in ('binding', 'chosen', 'country'):
                db.execute(f'DELETE FROM {table} WHERE source=?', (self.source_id,))
            tidy(db)
            db.execute('COMMIT')

    # Asking

    def stations(self, text='', limit=100):
        """``(key, name)`` of the stations with ``text`` in the name or id, for picking one."""
        with self.epg.reading() as db:
            if db is None:
                return []
            own = self._own(db)
            rows = db.execute("""SELECT key,name FROM (SELECT key,name,folded FROM station WHERE feed=?
                                                       UNION SELECT key,name,folded FROM offer)
                                 WHERE instr(folded,?) OR instr(substr(key,14),?) GROUP BY key
                                 ORDER BY folded LIMIT ?""", (own, fold(text), station_key(text), limit)).fetchall()
        # One of its own guide is known by the plain id, which outlasts a new address.
        return [(key[13:] if key[:12] == own else key, name) for key, name in rows]

    def wanted(self, channels, assigned=None, shifts=None):
        """What the queries below are asked for.

        ``assigned``, station keys, and ``shifts``, in minutes, are the user's
        own choices by channel key. A station the user picked is taken alone.
        """
        result = Wanted([channel for channel in channels if self._key(channel)], assigned, shifts)
        with self.epg.reading() as db:
            return self._resolve(db, result) if db else result

    def _resolve(self, db, wanted):
        """``wanted`` with the stations there are in this snapshot."""
        result, own = Wanted(wanted.channels, wanted.assigned, wanted.shifts), self._own(db)
        result.state = self._state(db)
        for start in range(0, len(result.channels), 250):
            self._bind(db, own, result.channels[start:start + 250], result.assigned, result.shifts, result)
        return result

    @staticmethod
    def _state(db):
        """Another value after any guide was read or dropped, or a station added."""
        return db.execute('SELECT (SELECT group_concat(revision) FROM source),(SELECT max(id) FROM station)').fetchone()

    def _bind(self, db, own, channels, assigned, shifts, result):
        keys = [self._key(channel) for channel in channels]
        marks = ','.join('?' * len(keys))
        bound = {}
        for channel, station, shift in db.execute(
                f"""SELECT channel,station,shift FROM binding WHERE source=? AND channel IN ({marks})
                    ORDER BY channel,rank""", (self.source_id, *map(bytes.fromhex, keys))):
            bound.setdefault(channel.hex(), []).append((station, shift))
        chains = []
        for key, channel in zip(keys, channels):
            picked = assigned.get(key)
            if picked:
                chains.append([(picked if '|' in picked else f'{own}|{picked}', 0)])
            else:
                guide_id = station_key((channel.raw or {}).get('tvg-id'))
                chains.append([(f'{own}|{guide_id}', 0)] * bool(own and guide_id) + bound.get(key, []))
        names = sorted({station for chain in chains for station, _shift in chain})
        found = {row[0]: row[1:] for start in range(0, len(names), 500) for row in db.execute(
            f"SELECT key,id,last,name FROM station WHERE key IN ({','.join('?' * len(names[start:start + 500]))})",
            names[start:start + 500])}
        for key, channel, chain in zip(keys, channels, chains):
            since = None
            for station, shift in chain:
                if station not in found:
                    continue
                number, last, name = found[station]
                if since is None:
                    shift = shifts.get(key, shift)
                    result.first[channel.uuid] = name, 60 * shift
                result.add(number, channel, 60 * shift, since)
                since = max(since or 0, last + 60 * shift)

    def current(self, channel, assigned=None, shifts=None):
        """``(name of the station a channel takes, minutes later)`` for the window that changes them."""
        name, shift = self.wanted([channel], assigned, shifts).first.get(channel.uuid, ('', 0))
        return name, shift // 60

    def channels(self, open_catalog, revision, group=None, assigned=None, anchor='', limit=MAX_CHANNELS):
        """The first channels of a group that have a guide, in the list's order, and ``anchor`` among them."""
        with self.epg.reading() as db:
            if db is None or self.info() is None:
                return []
            own = self._own(db)
        with open_catalog() as catalog:
            return catalog.with_guide(revision, self.epg.path, own, group, assigned or {}, anchor, limit)

    def coverage(self, open_catalog, revision, assigned=None, now=None):
        """``(key, name, station's name or None)`` for each channel the source shows, None where there is no guide."""
        with self.epg.reading() as db:
            own = self._own(db) if db else None
        picked = {key: station if '|' in station else f'{own}|{station}' for key, station in (assigned or {}).items()}
        with open_catalog() as catalog:
            return catalog.guides(revision, None if own is None else self.epg.path, own, picked, now or time.time())

    def _events(self, db, wanted, start, stop, extra='', params=(), limit=100000):
        question, wanted = wanted, wanted.newer or wanted
        if wanted.state != self._state(db):
            wanted = question.newer = self._resolve(db, question)
        shifts = [shift for places in wanted.stations.values() for _channel, shift, _since in places]
        latest, earliest = max([0, *shifts]), min([0, *shifts])
        # What a guide has before its turn is left out here, so that the limit counts only what is shown.
        db.execute('CREATE TEMP TABLE IF NOT EXISTS wanted(id INTEGER PRIMARY KEY, since INTEGER)')
        db.execute('DELETE FROM temp.wanted')
        db.executemany('INSERT INTO temp.wanted VALUES(?,?)', [
            (number, min(0 if since is None else since - SEAM - shift for _channel, shift, since in places))
            for number, places in wanted.stations.items()])
        # No programme is longer than a day, so older rows are not looked at.
        rows = db.execute(f"""SELECT p.station,p.id,p.start,p.stop,p.title,p.subtitle,p.description
            FROM temp.wanted w CROSS JOIN programme p ON p.station=w.id
            WHERE p.start>? AND p.start<? AND p.stop>? AND p.start>=w.since {extra} ORDER BY p.start LIMIT ?""",
                          (start - 24 * 3600 - latest, stop - earliest, start - latest, *params, limit)).fetchall()
        found = [EpgEvent(start=begin + shift, stop=end + shift, title=title, subtitle=subtitle,
                          description=description, channel_uuid=channel.uuid, channel_name=channel.name,
                          # Unlike a server's, it is only for telling events apart in one window.
                          event_id=number * MAX_CHANNELS + place)
                 for station, number, begin, end, title, subtitle, description in rows
                 for place, (channel, shift, since) in enumerate(wanted.stations[station][:MAX_CHANNELS])
                 if begin + shift < stop and end + shift > start
                 and (since is None or begin + shift >= since - SEAM)]
        found.sort(key=lambda event: event.start)
        return found[:limit]

    def events(self, wanted, start, stop):
        with self.epg.reading() as db:
            return self._events(db, wanted, start, stop) if db else []

    def search(self, wanted, text, start, stop=None, limit=200):
        words = fold(text)
        with self.epg.reading() as db:
            if db is None:
                return []
            db.create_function('fold', 1, lambda value: fold(value or ''), deterministic=True)
            return self._events(
                db, wanted, start, stop or start + KEEP_AFTER,
                'AND (instr(fold(p.title),?) OR instr(fold(p.subtitle),?) OR instr(fold(p.description),?))',
                (words, words, words), limit)

    def showing(self, open_catalog, revision, text, assigned=None, shifts=None, cancelled=lambda: False, now=None,
                limit=MAX_CHANNELS):
        """The keys of the channels with a programme called ``text`` on now or next."""
        now, words = int(now or time.time()), fold(text)
        with self.epg.reading() as db:
            if db is None:
                return []
            own = self._own(db)
            db.create_function('called', 1, lambda title: words in _folded(title or ''))
            db.set_progress_handler(lambda: int(cancelled()), 5000)
            # Half a day around now, as a channel can show its guide some hours later.
            stations = {row[0] for row in db.execute(
                '''SELECT DISTINCT s.key FROM station s CROSS JOIN programme p ON p.station=s.id
                   WHERE p.start>? AND p.start<? AND called(p.title)''', (now - 12 * 3600, now + 12 * 3600))}
            db.set_progress_handler(None, 0)
        if not stations:
            return []
        picked = {key: station for key, station in (assigned or {}).items()
                  if (station if '|' in station else f'{own}|{station}') in stations}
        with open_catalog() as catalog:
            channels = catalog.with_guide(revision, self.epg.path, own, None, picked, '', limit, stations)
        found = self.now_next(self.wanted(channels, assigned, shifts), now)
        return [self._key(channel) for channel in channels
                if (entry := found.get(channel_key(channel))) is not None
                and any(event is not None and words in fold(event.title) for event in (entry.now, entry.next))]

    def speaking_of(self, open_catalog, revision, patterns, start, stop, assigned=None, shifts=None, cancelled=lambda: False,
                    limit=2000, columns=('title', 'subtitle', 'description')):
        """The programmes of all channels between ``start`` and ``stop`` that have one of ``patterns``, as for LIKE.

        SQL does the looking, without a call into Python for each of the day's programmes.
        """
        said = ' OR '.join(f'p.{column} LIKE ?' for _pattern in patterns for column in columns)
        values = tuple(pattern for pattern in patterns for _ in columns)
        if not patterns:
            return []
        with self.epg.reading() as db:
            if db is None:
                return []
            own = self._own(db)
            db.set_progress_handler(lambda: int(cancelled()), 5000)
            # Half a day more, as a channel can show its guide some hours later.
            stations = {row[0] for row in db.execute(
                f'''SELECT DISTINCT s.key FROM station s CROSS JOIN programme p ON p.station=s.id
                    WHERE p.start>? AND p.start<? AND ({said})''', (start - 36 * 3600, stop + 12 * 3600, *values))}
            db.set_progress_handler(None, 0)
        if not stations:
            return []
        picked = {key: station for key, station in (assigned or {}).items()
                  if (station if '|' in station else f'{own}|{station}') in stations}
        with open_catalog() as catalog:
            channels = catalog.with_guide(revision, self.epg.path, own, None, picked, '', MAX_CHANNELS, stations)
        wanted = self.wanted(channels, assigned, shifts)
        with self.epg.reading() as db:
            return self._events(db, wanted, start, stop, f'AND ({said})', values, limit) if db else []

    def now_next(self, wanted, now=None):
        """``{channel key: NowNext}``, as the channel list shows them."""
        now = int(now or time.time())
        result = {}
        keys = {channel.uuid: channel_key(channel) for channel in wanted.channels}
        for event in self.events(wanted, now, now + 12 * 3600):
            entry = result.setdefault(keys[event.channel_uuid], NowNext())
            if event.start <= now and entry.now is None:
                entry.now = event
            elif event.start > now and entry.next is None:
                entry.next = event
        return result


def remove_old_files(directory):
    """Each playlist had a guide file of its own until 25 December 2026. They were only copies."""
    for path in Path(directory).glob('*-guide.sqlite3*'):
        try:
            path.unlink()
        except OSError:
            pass
