"""What the user did with movies and episodes: how far each was watched, and corrections to what a playlist's
entries are. No Qt imports.

A file of its own beside the saved channels, so that an older program still opens those, and a
position saved every few seconds never waits for a recording that is being written down.
Nothing in it can play anything: no address and no header is kept, only keys and titles.

Every call opens the file for itself, so calls may come from any thread.
"""

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .errors import PlaylistError
from .media_catalog import EPISODE, MOVIE, fold

SCHEMA = 1
FILE = 'iptv-media-state.sqlite3'
NEWER = 'What you watched was saved by a newer TVHplayer and cannot be read by this one.'
SAVE_FAILED = 'What you watched could not be saved.'
LIVE = 'live'
# A title left in its first seconds is not worth going on with.
MIN_RESUME = 10.0
# How long after a source was removed what still arrives for it is refused. Its id may be used again later.
GONE_SECONDS = 600
KINDS = (LIVE, MOVIE, EPISODE)
_TABLES = (
    '''CREATE TABLE progress(
        source TEXT NOT NULL, kind TEXT NOT NULL, identity BLOB NOT NULL, scope TEXT NOT NULL,
        position REAL NOT NULL, duration REAL NOT NULL, watched INTEGER NOT NULL, updated REAL NOT NULL,
        generation INTEGER NOT NULL, sequence INTEGER NOT NULL,
        name TEXT NOT NULL, folded TEXT NOT NULL, year INTEGER NOT NULL, season INTEGER, episode INTEGER,
        show BLOB NOT NULL, PRIMARY KEY(source,kind,identity)) WITHOUT ROWID''',
    'CREATE INDEX progress_recent ON progress(source,updated)',
    'CREATE TABLE rule_set(id TEXT PRIMARY KEY, source TEXT NOT NULL, made REAL NOT NULL, rules TEXT NOT NULL)',
    'CREATE TABLE source_rules(source TEXT PRIMARY KEY, pending TEXT, committed TEXT)',
    # Sources that were removed. A position that arrives late for one is not written.
    'CREATE TABLE gone(source TEXT PRIMARY KEY, at REAL NOT NULL)',
)
_WORD = re.compile(r'\w{3,}')
_CREATING = threading.Lock()


@dataclass(frozen=True)
class Progress:
    source: str
    kind: str
    key: str
    position: float
    duration: float
    watched: bool
    updated: float
    name: str
    year: int = 0
    season: Optional[int] = None
    episode: Optional[int] = None
    # The key of an episode's show, or ''.
    show: str = ''
    scope: str = ''

    @property
    def resumes(self):
        return not self.watched and self.position >= MIN_RESUME


@dataclass(frozen=True)
class Rules:
    """Corrections of one source. ``entries`` are by the digest of an entry's address, ``groups`` by name;
    each names LIVE, MOVIE or EPISODE."""

    id: str = ''
    entries: tuple = ()
    groups: tuple = ()

    def __bool__(self):
        return bool(self.entries or self.groups)


def same_title(saved: Progress, item) -> bool:
    """Whether ``item``, which has the saved key, is still what was watched.

    A provider gives the number of a title it removed to a new one. A changed account, other
    episode numbers or another year say so. A title alone may be corrected by the provider,
    so only one that shares no word with the old one does.
    """
    if saved.kind != item.kind or saved.scope != item.scope:
        return False
    if saved.kind == EPISODE and None not in (saved.season, saved.episode, item.season, item.episode) \
            and (saved.season, saved.episode) != (item.season, item.episode):
        return False
    if saved.year and item.year and saved.year != item.year:
        return False
    before, now = fold(saved.name), fold(item.name)
    if before == now or not before or not now:
        return True
    words = set(_WORD.findall(before))
    return not words or bool(words & set(_WORD.findall(now)))


class MediaState:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _open(self, write=False):
        try:
            db = self._connect()
            try:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        except (sqlite3.Error, OSError) as error:
            print(f'Debug: Watched titles: {type(error).__name__}')
            raise PlaylistError(SAVE_FAILED) from error

    def _connect(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        for attempt in range(2):
            db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
            try:
                version = db.execute('PRAGMA user_version').fetchone()[0]
                if version > SCHEMA:
                    raise PlaylistError(NEWER)
                if version < SCHEMA:
                    self._create(db)
                db.execute('PRAGMA synchronous=NORMAL')
                return db
            except BaseException as error:
                db.close()
                broken = isinstance(error, sqlite3.DatabaseError) and any(
                    words in str(error) for words in ('not a database', 'malformed'))
                if not broken or attempt:
                    raise
                # What was watched is not worth refusing to play for: start again beside the broken file.
                os.replace(self.path, self.path.with_name(self.path.name + '.broken'))
        raise AssertionError('unreachable')

    @staticmethod
    def _gone(db, source):
        db.execute('DELETE FROM gone WHERE at<?', (time.time() - GONE_SECONDS,))
        return bool(db.execute('SELECT 1 FROM gone WHERE source=?', (source,)).fetchone())

    @staticmethod
    def _create(db):
        """Make the tables of a new file. Several threads may open it for the first time at once.

        Changing how the file is written needs it alone, and SQLite does not wait for that
        as it waits for a lock: it is tried again here, one thread of this program at a time.
        """
        until = time.monotonic() + 10
        with _CREATING:
            while True:
                try:
                    db.execute('PRAGMA journal_mode=WAL')
                    db.execute('BEGIN IMMEDIATE')
                    break
                except sqlite3.OperationalError as error:
                    if 'locked' not in str(error) or time.monotonic() >= until:
                        raise
                    time.sleep(0.02)
            # Another thread, or another program, may have been first.
            if not db.execute('PRAGMA user_version').fetchone()[0]:
                for statement in _TABLES:
                    db.execute(statement)
                db.execute(f'PRAGMA user_version={SCHEMA}')
            db.commit()

    # ---- how far titles were watched

    @staticmethod
    def _progress(row):
        (source, kind, identity, scope, position, duration, watched, updated, _generation, _sequence,
         name, _folded, year, season, episode, show) = row
        return Progress(source, kind, identity.hex(), position, duration, bool(watched), updated, name, year,
                        season, episode, show.hex(), scope)

    def save(self, item, position, duration, generation, sequence, watched=False, now=None):
        """Keep where ``item`` is. Whether it was written.

        ``generation`` grows with every start of a title and ``sequence`` within one, so that a
        position on its way while the title ended, or while a later start began, changes nothing.
        """
        with self._open(write=True) as db:
            if self._gone(db, item.source_id):
                return False
            identity = bytes.fromhex(item.key)
            row = db.execute('SELECT generation,sequence FROM progress WHERE source=? AND kind=? AND identity=?',
                             (item.source_id, item.kind, identity)).fetchone()
            if row and (row[0], row[1]) >= (generation, sequence):
                return False
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                item.source_id, item.kind, identity, item.scope, 0.0 if watched else max(float(position), 0.0),
                max(float(duration or 0), 0.0), int(watched), time.time() if now is None else now, generation, sequence,
                item.name, fold(item.name), item.year, item.season, item.episode,
                bytes.fromhex(item.show) if item.show else b''))
            return True

    def set_watched(self, item, watched, now=None):
        """The user's own word, which a position still on its way does not undo."""
        with self._open() as db:
            row = db.execute('SELECT max(generation) FROM progress WHERE source=?', (item.source_id,)).fetchone()
        generation = max(row[0] or 0, time.time_ns()) + 1
        return self.save(item, 0, 0, generation, 0, watched=watched, now=now)

    def get(self, source, kind, key):
        with self._open() as db:
            row = db.execute('SELECT * FROM progress WHERE source=? AND kind=? AND identity=?',
                             (source, kind, bytes.fromhex(key))).fetchone()
        return self._progress(row) if row else None

    def many(self, source, items):
        """``{key: Progress}`` of those of a page that have any."""
        found = {}
        with self._open() as db:
            for item in items:
                row = db.execute('SELECT * FROM progress WHERE source=? AND kind=? AND identity=?',
                                 (source, item.kind, bytes.fromhex(item.key))).fetchone()
                if row:
                    found[item.key] = self._progress(row)
        return found

    def recent(self, source, limit=50):
        """The latest of each movie and of each show, newest first.

        A movie only while it can be gone on with. A show's latest episode also when it was
        finished: whoever asks knows which episode follows.
        """
        with self._open() as db:
            rows = db.execute('''SELECT * FROM progress p WHERE source=? AND (
                    (kind='movie' AND watched=0 AND position>=?)
                    OR (kind='episode' AND (show=x'' AND watched=0 AND position>=? OR show<>x'' AND updated=(
                        SELECT max(updated) FROM progress WHERE source=p.source AND kind='episode' AND show=p.show))))
                ORDER BY updated DESC LIMIT ?''', (source, MIN_RESUME, MIN_RESUME, limit)).fetchall()
        return [self._progress(row) for row in rows]

    def relink(self, saved: Progress, item):
        """The user says ``item`` is what ``saved`` was: its position moves to the new key."""
        with self._open(write=True) as db:
            db.execute('DELETE FROM progress WHERE source=? AND kind=? AND identity=?',
                       (saved.source, saved.kind, bytes.fromhex(saved.key)))
        return self.save(item, saved.position, saved.duration, time.time_ns(), 0, watched=saved.watched)

    def forget(self, source):
        """Remove everything kept of a source that was removed, and refuse what still arrives for it."""
        with self._open(write=True) as db:
            db.execute('PRAGMA secure_delete=ON')
            for table in ('progress', 'rule_set', 'source_rules'):
                db.execute(f'DELETE FROM {table} WHERE source=?', (source,))
            db.execute('INSERT OR REPLACE INTO gone VALUES(?,?)', (source, time.time()))

    # ---- corrections

    @staticmethod
    def _rules(db, number):
        row = db.execute('SELECT rules FROM rule_set WHERE id=?', (number or '',)).fetchone()
        if not row:
            return Rules()
        said = json.loads(row[0])
        return Rules(number, tuple(map(tuple, said.get('entries', ()))), tuple(map(tuple, said.get('groups', ()))))

    def stage(self, source, entries, groups):
        """Write down a new set of corrections, which is never changed, as the one to be read with next.

        Nothing uses it before a list read with it has been saved and ``settle`` has seen that.
        """
        for _key, kind in (*entries, *groups):
            if kind not in KINDS:
                raise ValueError('Unknown kind')
        number = uuid.uuid4().hex
        said = json.dumps({'entries': sorted(entries), 'groups': sorted(groups)})
        with self._open(write=True) as db:
            if self._gone(db, source):
                raise PlaylistError(SAVE_FAILED)
            db.execute('INSERT INTO rule_set VALUES(?,?,?,?)', (number, source, time.time(), said))
            db.execute('INSERT OR IGNORE INTO source_rules VALUES(?,NULL,NULL)', (source,))
            db.execute('UPDATE source_rules SET pending=? WHERE source=?', (number, source))
        return self.rules(number)

    def rules(self, number):
        with self._open() as db:
            return self._rules(db, number)

    def committed(self, source):
        """The corrections the saved list was read with."""
        with self._open() as db:
            row = db.execute('SELECT committed FROM source_rules WHERE source=?', (source,)).fetchone()
            return self._rules(db, row[0] if row else '')

    def pending(self, source):
        with self._open() as db:
            row = db.execute('SELECT pending FROM source_rules WHERE source=?', (source,)).fetchone()
            return self._rules(db, row[0] if row else '')

    def settle(self, source, saved_with, staged=''):
        """Make the corrections agree with the saved list, which was read with those of id ``saved_with``.

        The set the list was saved with is the one in use from now, whatever was staged: the
        list is what the user sees. ``staged`` is the set a reading that just ended was given;
        if the list was not saved with it, reading failed, and it is dropped. A set staged by
        a reading that is still going on stays.
        """
        with self._open(write=True) as db:
            row = db.execute('SELECT pending,committed FROM source_rules WHERE source=?', (source,)).fetchone()
            if not row:
                return
            pending, committed = row
            if saved_with and db.execute('SELECT 1 FROM rule_set WHERE id=? AND source=?',
                                         (saved_with, source)).fetchone():
                committed = saved_with
            if pending in (saved_with, staged):
                pending = None
            db.execute('UPDATE source_rules SET pending=?, committed=? WHERE source=?', (pending, committed, source))
            db.execute('DELETE FROM rule_set WHERE source=? AND id IS NOT ? AND id IS NOT ?',
                       (source, committed, pending))
