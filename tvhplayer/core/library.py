"""What the user chose for direct sources: favourites, guides and recordings. No Qt imports.

A source's catalog is thrown away and built again; this file is not. It has a
row only for a channel the user did something with, and each belongs to one
source. After a refresh ``reconcile`` finds those channels in the new list. A
channel that is not certainly the same one is marked, never swapped.

Every method opens the file itself, so any worker may call it.
"""

import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .errors import PlaylistError
from .iptv_catalog import Choice, fold

SCHEMA = 6
# Times that channels are matched again because someone changed them meanwhile.
MATCH_TRIES = 5
OK, CHANGED, MISSING = '', 'changed', 'missing'
SCHEDULED, RECORDING, DONE, FAILED, MISSED = 'scheduled', 'recording', 'done', 'failed', 'missed'
PENDING = (SCHEDULED, RECORDING)
# Finished recordings kept in the list; the files are never touched.
KEEP_FINISHED = 200
SAVE_FAILED = 'Your changes could not be saved. Check that the disk is not full.'
NEWER = 'Your favorites and recordings are from a newer version of TVHplayer.'
_TABLES = (
    '''CREATE TABLE channel(
        id INTEGER PRIMARY KEY, source TEXT NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL,
        guide_id TEXT NOT NULL, number TEXT NOT NULL, twins INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT '', favorite INTEGER NOT NULL DEFAULT 0, guide TEXT NOT NULL DEFAULT '',
        UNIQUE(source,key))''',
    '''CREATE TABLE recording(
        id INTEGER PRIMARY KEY, source TEXT NOT NULL, channel INTEGER NOT NULL, title TEXT NOT NULL,
        start INTEGER NOT NULL, stop INTEGER NOT NULL, state TEXT NOT NULL,
        file TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '')''',
    'CREATE INDEX recording_state ON recording(state,start)',
)
# What each version added to the one before it. A new file goes through them all.
_ADDED = {
    # Minutes recorded before and after the programme.
    2: ('ALTER TABLE recording ADD COLUMN early INTEGER NOT NULL DEFAULT 0',
        'ALTER TABLE recording ADD COLUMN late INTEGER NOT NULL DEFAULT 0'),
    3: ("ALTER TABLE channel ADD COLUMN own_name TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE channel ADD COLUMN own_number TEXT NOT NULL DEFAULT ''"),
    4: ('ALTER TABLE channel ADD COLUMN guide_shift INTEGER',),
    # The provider's account the channel is from: ``Catalog.provider``.
    5: ("ALTER TABLE channel ADD COLUMN account TEXT NOT NULL DEFAULT ''",),
    # What the user left out of a source's list: ``Choice``.
    6: ('CREATE TABLE IF NOT EXISTS left_group(source TEXT, name TEXT, PRIMARY KEY(source,name)) WITHOUT ROWID',
        '''CREATE TABLE IF NOT EXISTS left_out(source TEXT, key TEXT, name TEXT, guide_id TEXT, category TEXT, alone INTEGER,
                                 PRIMARY KEY(source,key)) WITHOUT ROWID'''),
}


@dataclass(frozen=True)
class SavedChannel:
    """``key`` is the part of a channel's uuid after the source. 

    ``twins``: how many others had its name and guide id, at any time since the
    user chose it. With one, or when that is not known, a new id is not followed.
    """

    id: int
    source: str
    key: str
    name: str
    guide_id: str = ''
    number: str = ''
    twins: int = 0
    state: str = OK
    favorite: bool = False
    # Guide channel chosen by the user, in place of ``guide_id``.
    guide: str = ''
    # What the user calls it, or '' for the provider's ``name`` and ``number``.
    own_name: str = ''
    own_number: str = ''
    # Minutes the guide's programmes are shown later; None for what goes with the guide.
    guide_shift: Optional[int] = None
    # Its provider's account, or '' while that is not known.
    account: str = ''

    @property
    def shown_name(self):
        return self.own_name or self.name

    @property
    def uuid(self):
        return f'{self.source}-{self.key}'


@dataclass(frozen=True)
class Recording:
    id: int
    source: str
    channel: int
    title: str
    start: int
    stop: int
    state: str
    file: str = ''
    message: str = ''
    # From the channel's row.
    channel_name: str = ''
    channel_uuid: str = ''
    channel_state: str = OK
    # Minutes recorded beyond ``start`` and ``stop``, which stay the programme's own.
    early: int = 0
    late: int = 0

    @property
    def begins(self):
        return self.start - 60 * self.early

    @property
    def ends(self):
        return self.stop + 60 * self.late


_CHANNEL = 'id,source,key,name,guide_id,number,twins,state,favorite,guide,own_name,own_number,guide_shift,account'
_RECORDING = '''SELECT r.id,r.source,r.channel,r.title,r.start,r.stop,r.state,r.file,r.message,
                CASE WHEN c.own_name='' THEN c.name ELSE c.own_name END,c.source||'-'||c.key,c.state,r.early,r.late FROM recording r JOIN channel c ON c.id=r.channel'''


def _saved(row):
    return SavedChannel(*row[:8], favorite=bool(row[8]), guide=row[9], own_name=row[10], own_number=row[11],
                        guide_shift=row[12], account=row[13])


class Library:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _open(self):
        try:
            db = self._connect()
            try:
                db.execute('BEGIN IMMEDIATE')
                yield db
                db.commit()
            except BaseException:
                if db.in_transaction:
                    db.rollback()
                raise
            finally:
                db.close()
        except (sqlite3.Error, OSError) as error:
            print(f'Debug: Saved channels: {error}')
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
                    db.execute('BEGIN IMMEDIATE')
                    # Another worker may have been first.
                    version = db.execute('PRAGMA user_version').fetchone()[0]
                    for statement in _TABLES if not version else ():
                        db.execute(statement)
                    for number in range(max(version, 1) + 1, SCHEMA + 1):
                        for statement in _ADDED[number]:
                            db.execute(statement)
                    db.execute(f'PRAGMA user_version={SCHEMA}')
                    db.commit()
                return db
            except BaseException as error:
                db.close()
                broken = isinstance(error, sqlite3.DatabaseError) and any(
                    words in str(error) for words in ('not a database', 'malformed'))
                if not broken or attempt:
                    raise
            # Unreadable, but perhaps not to someone who knows how: keep it.
            os.replace(self.path, self.path.with_name(f'{self.path.name}.broken-{int(time.time())}'))

    # Channels

    def channels(self, source):
        with self._open() as db:
            return [_saved(row) for row in db.execute(
                f'SELECT {_CHANNEL} FROM channel WHERE source=? ORDER BY id', (source,))]

    @staticmethod
    def _known(channel, catalog):
        """``(twins, account)`` of a channel being saved. ``catalog`` opens the list it is from.

        Asked now, since the next list may lack what made it ambiguous. What
        cannot be told counts as ambiguous. A long list takes a moment, so this
        is not for inside a transaction.
        """
        try:
            with catalog() as reader:
                twins = reader.twins(channel)
                return (1, '') if twins is None else (twins, reader.provider)
        except (sqlite3.Error, OSError) as error:
            print(f'Debug: Saved channels: {error}')
            return 1, ''

    def _row(self, db, source, channel, known):
        """The row for a listed channel, made when it has none."""
        prefix, _, key = channel.uuid.partition('-')
        if prefix != source or not key:
            raise PlaylistError('Channel belongs to another source.')
        raw = channel.raw or {}
        db.execute('INSERT OR IGNORE INTO channel(source,key,name,guide_id,number,twins,account) '
                   'VALUES(?,?,?,?,?,?,?)',
                   (source, key, channel.name, raw.get('tvg-id') or '', str(raw.get('number') or ''), *known))
        return db.execute('SELECT id FROM channel WHERE source=? AND key=?', (source, key)).fetchone()[0]

    @staticmethod
    def _drop_unused(db, source):
        db.execute("""DELETE FROM channel WHERE source=? AND favorite=0 AND guide='' AND own_name='' AND own_number=''
                      AND guide_shift IS NULL
                      AND id NOT IN (SELECT channel FROM recording)""", (source,))

    # ``catalog`` opens the list the channel is from, as ``CatalogSnapshot.open`` does.

    def set_favorite(self, source, channel, on, catalog):
        known = self._known(channel, catalog)
        with self._open() as db:
            db.execute('UPDATE channel SET favorite=? WHERE id=?', (int(on), self._row(db, source, channel, known)))
            self._drop_unused(db, source)

    def set_guide(self, source, channel, guide, catalog, shift=None):
        """Use another guide channel, or '' for the playlist's own, its programmes ``shift`` minutes later."""
        known = self._known(channel, catalog)
        with self._open() as db:
            db.execute('UPDATE channel SET guide=?,guide_shift=? WHERE id=?',
                       (guide, shift, self._row(db, source, channel, known)))
            self._drop_unused(db, source)

    def set_name(self, source, channel, name, catalog):
        """Call a channel ``name``, or '' to go back to the provider's."""
        self._set_own(source, channel, 'own_name', name, catalog)

    def set_number(self, source, channel, number, catalog):
        self._set_own(source, channel, 'own_number', number, catalog)

    def _set_own(self, source, channel, column, value, catalog):
        known = self._known(channel, catalog)
        with self._open() as db:
            db.execute(f'UPDATE channel SET {column}=? WHERE id=?', (value, self._row(db, source, channel, known)))
            self._drop_unused(db, source)

    def replace(self, saved_id, channel, catalog):
        """The user chose what a channel is now, perhaps the one its id leads to.

        Its favourite, guide, own name and recordings go along.
        """
        known = self._known(channel, catalog)
        with self._open() as db:
            row = db.execute(f'SELECT {_CHANNEL} FROM channel WHERE id=?', (saved_id,)).fetchone()
            if row is None:
                return
            old = _saved(row)
            new = self._row(db, old.source, channel, known)
            db.execute('UPDATE channel SET twins=?,account=? WHERE id=?', (*known, new))
            if new == old.id:
                raw = channel.raw or {}
                db.execute('UPDATE channel SET state=?,name=?,guide_id=?,number=? WHERE id=?',
                           (OK, channel.name, raw.get('tvg-id') or '', str(raw.get('number') or ''), new))
                return
            kept = ','.join(f"{column}=CASE WHEN {column}='' THEN ? ELSE {column} END"
                            for column in ('guide', 'own_name', 'own_number'))
            db.execute(f'UPDATE channel SET favorite=max(favorite,?),guide_shift=coalesce(guide_shift,?),{kept} '
                       'WHERE id=?', (int(old.favorite), old.guide_shift, old.guide, old.own_name, old.own_number, new))
            db.execute('UPDATE recording SET channel=? WHERE channel=?', (new, old.id))
            db.execute('DELETE FROM channel WHERE id=?', (old.id,))

    def remove(self, saved_id):
        """Forget a channel and what was scheduled on it."""
        with self._open() as db:
            db.execute('DELETE FROM recording WHERE channel=?', (saved_id,))
            db.execute('DELETE FROM channel WHERE id=?', (saved_id,))

    def forget(self, source):
        with self._open() as db:
            db.execute('DELETE FROM recording WHERE source=?', (source,))
            for table in ('channel', 'left_group', 'left_out'):
                db.execute(f'DELETE FROM {table} WHERE source=?', (source,))

    # Which channels are listed

    def choice(self, source):
        """What the user left out of the source's list."""
        with self._open() as db:
            return Choice(
                tuple(row[0] for row in db.execute('SELECT name FROM left_group WHERE source=? ORDER BY name', (source,))),
                tuple((*row[:4], bool(row[4])) for row in db.execute(
                    'SELECT key,name,guide_id,category,alone FROM left_out WHERE source=? ORDER BY key', (source,))))

    def choose(self, source, listed, kept):
        """Keep only the keys ``kept`` of ``listed``, a ``Catalog.listing``. Returns the choice."""
        choice = Choice.of(listed, kept, self.choice(source))
        with self._open() as db:
            for table in ('left_group', 'left_out'):
                db.execute(f'DELETE FROM {table} WHERE source=?', (source,))
            db.executemany('INSERT INTO left_group VALUES(?,?)', [(source, name) for name in choice.groups])
            db.executemany('INSERT INTO left_out VALUES(?,?,?,?,?,?)', [(source, *item) for item in choice.channels])
        return choice

    def reconcile(self, source, catalog, revision, cancelled=lambda: False):
        """Find the saved channels in a list that was just read, and give it the user's names."""
        saved = left = self.channels(source)
        for _ in range(MATCH_TRIES):
            if not left:
                break
            # A long list takes a while, and the user may go on choosing meanwhile.
            left = self._settle(source, left, catalog, revision, catalog.match(revision, left, cancelled))
        catalog.customize(revision, {
            item.key: (item.own_name, item.own_number) for item in (self.channels(source) if saved else ())
            if not item.state and (item.own_name or item.own_number)})
        catalog.hide(revision, self.choice(source), cancelled)

    def _settle(self, source, saved, catalog, revision, found):
        """Write what was found. Returns the channels that are not what they were when they were looked for."""
        changed = []
        with self._open() as db:
            # Whoever reads a newer list writes after this, so what is right now stays right.
            catalog.check(revision)
            for item in saved:
                # Numbers are used again, perhaps by another source.
                row = db.execute(f'SELECT {_CHANNEL} FROM channel WHERE id=? AND source=?', (item.id, source)).fetchone()
                if row is None:
                    continue
                now = _saved(row)
                if any(getattr(now, name) != getattr(item, name)
                       for name in ('key', 'name', 'guide_id', 'twins', 'account', 'state')):
                    changed.append(now)
                    continue
                match = found.get(item.id)
                if match is None:
                    db.execute('UPDATE channel SET state=? WHERE id=?', (MISSING, item.id))
                    continue
                key, name, number, guide_id, twins, same = match
                if not same:
                    # The provider gave this id to what looks like another channel. The
                    # old name stays, so the user can tell what it was.
                    db.execute('UPDATE channel SET state=? WHERE id=?', (CHANGED, item.id))
                    continue
                if key != item.key and db.execute(
                        'SELECT 1 FROM channel WHERE source=? AND key=?', (source, key)).fetchone():
                    db.execute('UPDATE channel SET state=? WHERE id=?', (MISSING, item.id))
                    continue
                if (fold(name), guide_id) == (fold(item.name), item.guide_id):
                    # A twin that is gone may come back when this one is gone.
                    twins = max(twins, item.twins)
                db.execute('UPDATE channel SET key=?,name=?,number=?,guide_id=?,twins=?,account=?,state=? WHERE id=?',
                           (key, name, number, guide_id, twins, catalog.provider, OK, item.id))
        return changed

    # Recordings

    def recordings(self, states=()):
        where = f" WHERE r.state IN ({','.join('?' * len(states))})" if states else ''
        with self._open() as db:
            return [Recording(*row) for row in db.execute(f'{_RECORDING}{where} ORDER BY r.start,r.id', states)]

    def add_recording(self, source, channel, title, start, stop, early=0, late=0, *, catalog):
        known = self._known(channel, catalog)
        with self._open() as db:
            row = self._row(db, source, channel, known)
            number = db.execute('INSERT INTO recording(source,channel,title,start,stop,state,early,late) '
                                'VALUES(?,?,?,?,?,?,?,?)',
                                (source, row, title, int(start), int(stop), SCHEDULED, int(early), int(late))).lastrowid
            old = db.execute('SELECT id FROM recording WHERE state NOT IN (?,?) ORDER BY stop DESC LIMIT -1 OFFSET ?',
                             (*PENDING, KEEP_FINISHED)).fetchall()
            db.executemany('DELETE FROM recording WHERE id=?', old)
            return Recording(*db.execute(_RECORDING + ' WHERE r.id=?', (number,)).fetchone())

    def update_recording(self, number, **fields):
        assert set(fields) <= {'state', 'file', 'message', 'stop'}
        with self._open() as db:
            db.execute(f"UPDATE recording SET {','.join(name + '=?' for name in fields)} WHERE id=?",
                       (*fields.values(), number))

    def remove_recording(self, number):
        """Take it off the list. A recorded file stays."""
        with self._open() as db:
            row = db.execute('SELECT source FROM recording WHERE id=?', (number,)).fetchone()
            db.execute('DELETE FROM recording WHERE id=?', (number,))
            if row:
                self._drop_unused(db, row[0])
