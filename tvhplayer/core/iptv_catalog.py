"""Worker-only, per-source SQLite channel cache. No Qt or network access."""

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

from .errors import PlaylistError
from .models import Channel
from .playlist import STOPPED, _channel_number, _icon, xtream_identity, xtream_live_prefix
from .playlist_sync import normalize_request_headers, valid_state_id

PAGE_SIZE = 100
SCHEMA = 1
XC_SCHEMA = 2  # stream.address holds the encoded provider ID and extension.
_XC_FILENAME = re.compile(r'([A-Za-z0-9_.~%-]+)\.[A-Za-z0-9]+')
_TABLES = (
    'CREATE TABLE IF NOT EXISTS meta(revision TEXT, fingerprint BLOB, size INTEGER, indexed INTEGER)',
    '''CREATE TABLE IF NOT EXISTS channel(
        id INTEGER PRIMARY KEY, identity BLOB NOT NULL, name TEXT NOT NULL,
        number TEXT NOT NULL, logo TEXT NOT NULL, guide_id TEXT NOT NULL, folded TEXT NOT NULL)''',
    'CREATE TABLE IF NOT EXISTS stream(id INTEGER PRIMARY KEY, address TEXT, headers TEXT)',
    'CREATE TABLE IF NOT EXISTS category(id INTEGER PRIMARY KEY, name TEXT UNIQUE, size INTEGER)',
    '''CREATE TABLE IF NOT EXISTS member(
        category INTEGER, rank INTEGER, channel INTEGER, PRIMARY KEY(category,rank)
    ) WITHOUT ROWID''',
    # What the provider said beside the channels: guide address, streams at once.
    'CREATE TABLE IF NOT EXISTS detail(name TEXT PRIMARY KEY, value TEXT)',
)
# How long a writer waits for a worker that is being stopped.
LOCK_SECONDS = 15


def fold(text):
    return unicodedata.normalize('NFC', text.casefold())


def fingerprint(source, version=SCHEMA):
    data = [version, source.source_type, source.location, source.request_headers]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()


class StaleCatalog(PlaylistError):
    """The selected revision has been replaced or the source has changed."""


def _check(cancelled):
    if cancelled():
        raise PlaylistError(STOPPED)


class Catalog:
    """Create and close on the same worker. Each read holds one short snapshot."""

    def __init__(self, directory, source):
        if not valid_state_id(source.state_id) or len(source.state_id) != 32:
            raise ValueError('Invalid source ID')
        self.source_id = source.state_id
        self.xc = source.source_type == 'xc'
        self.version = XC_SCHEMA if self.xc else SCHEMA
        self.fingerprint = fingerprint(source, self.version)
        if self.xc:
            self.location = source.location
            self.legacy_fingerprint = fingerprint(source)
            self.account = json.dumps(xtream_identity(source.location)).encode() + b'\0'
            self.headers = normalize_request_headers(source.request_headers)
        root = Path(directory)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / (source.state_id + '.sqlite3')
        self.db = sqlite3.connect(self.path, timeout=1, isolation_level=None)
        try:
            if self.db.execute('PRAGMA user_version').fetchone()[0] not in (0, SCHEMA, XC_SCHEMA):
                raise PlaylistError('Unsupported playlist cache version.')
            if self.db.execute('PRAGMA journal_mode=WAL').fetchone()[0] != 'wal':
                raise PlaylistError('Playlist cache needs a local disk.')
            self.db.execute('PRAGMA cache_size=-8192')
            self.db.execute('PRAGMA temp_store=FILE')
            # Safe with WAL: a power cut can lose the last import, never damage the list.
            self.db.execute('PRAGMA synchronous=NORMAL')
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()

    @contextmanager
    def _transaction(self, cancelled, write=False):
        _check(cancelled)
        if write:
            self._begin_writing(cancelled)
        else:
            self.db.execute('BEGIN')
        self.db.set_progress_handler(lambda: int(cancelled()), 5000)
        try:
            yield
            _check(cancelled)
            self.db.commit()
        except BaseException:
            self.db.set_progress_handler(None, 0)
            self.db.rollback()
            _check(cancelled)
            raise
        finally:
            self.db.set_progress_handler(None, 0)

    def _begin_writing(self, cancelled):
        """A superseded import holds the lock until it notices it was cancelled."""
        until = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                self.db.execute('BEGIN IMMEDIATE')
                return
            except sqlite3.OperationalError as error:
                if 'locked' not in str(error) or time.monotonic() >= until:
                    raise
            _check(cancelled)

    def erase(self):
        """Clear credentials without unlinking a file that a reader may still hold."""
        self.db.execute('PRAGMA secure_delete=ON')
        with self._transaction(lambda: False, write=True):
            for table in ('legacy_selection', 'search', 'member', 'category', 'stream', 'channel', 'detail', 'meta'):
                self.db.execute('DROP TABLE IF EXISTS ' + table)
            self.db.execute('PRAGMA user_version=0')
        self.db.execute('VACUUM')
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

    def _reset(self):
        db = self.db
        for statement in _TABLES:
            db.execute(statement)
        for table in ('meta', 'channel', 'stream', 'category', 'member', 'detail'):
            db.execute('DELETE FROM ' + table)
        db.execute('DROP INDEX IF EXISTS channel_identity')
        db.execute('DROP TABLE IF EXISTS search')
        try:
            db.execute("""CREATE VIRTUAL TABLE search USING fts5(
                folded, number, content='', tokenize='trigram case_sensitive 1')""")
        except sqlite3.OperationalError as exc:
            if not any(reason in str(exc) for reason in ('no such module', 'no such tokenizer', 'tokenizer constructor')):
                raise
            return False
        return True

    def _index_identities(self, cancelled):
        self.db.execute('CREATE INDEX channel_identity ON channel(identity)')
        # Expand only repeated IDs with a digest of the stream address.
        # The suffix distinguishes exact copies without an in-memory set.
        self.db.execute("""CREATE TEMP TABLE repeated AS
            SELECT identity FROM channel GROUP BY identity HAVING count(*) > 1""")
        self.db.execute("""CREATE TEMP TABLE copies AS SELECT c.id,c.identity,s.address
            FROM repeated r CROSS JOIN channel c ON r.identity=c.identity
            CROSS JOIN stream s ON c.id=s.id ORDER BY c.identity,s.address,c.id""")
        duplicates = self.db.execute('SELECT id,identity,address FROM copies ORDER BY rowid')
        previous = None
        occurrence = 0
        while True:
            _check(cancelled)
            batch = duplicates.fetchmany(1000)
            if not batch:
                break
            updates = []
            for row, identity, address in batch:
                item = (identity, address)
                occurrence = occurrence + 1 if previous == item else 1
                previous = item
                digest = hashlib.sha256(address.encode()).digest()
                updates.append((identity + digest + occurrence.to_bytes(8, 'big'), row))
            self.db.executemany('UPDATE channel SET identity=? WHERE id=?', updates)
        self.db.execute('DROP TABLE copies')
        self.db.execute('DROP TABLE repeated')

    def _xc_identity(self, filename):
        match = _XC_FILENAME.fullmatch(filename)
        if not match:
            raise PlaylistError('Invalid Xtream stream filename.')
        return hashlib.sha256(self.account + match[1].encode()).digest()

    def _save_legacy_selection(self, last_key):
        """Only the previously played channel has a durable key in v1."""
        self.db.execute('CREATE TABLE IF NOT EXISTS legacy_selection(old BLOB PRIMARY KEY, current BLOB)')
        if self.db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
            return
        self.db.execute('DELETE FROM legacy_selection')
        old = self._key(last_key)
        if not old:
            return
        row = self.db.execute("""SELECT address FROM channel JOIN stream USING(id)
                                 WHERE identity=?""", (old,)).fetchone()
        # A refresh can coincide with a password change. Require the same
        # base path and user, and ignore only the encoded password segment.
        prefix = xtream_live_prefix(self.location).rsplit('/', 2)[0] + '/'
        if not row or not row[0].startswith(prefix):
            return
        password, _, filename = row[0][len(prefix):].partition('/')
        if not password or not _XC_FILENAME.fullmatch(filename):
            return
        # V1 has no provider ID index. Check the one saved ID once, including
        # alternate extensions, before allowing it to follow a refresh.
        stem = row[0].rsplit('.', 1)[0] + '.'
        matches = self.db.execute("""SELECT 1 FROM stream WHERE substr(address,1,?)=?
                                     AND instr(substr(address,?),'.')=0 LIMIT 2""",
                                  (len(stem), stem, len(stem) + 1)).fetchall()
        if len(matches) == 1:
            self.db.execute('INSERT INTO legacy_selection VALUES(?,?)', (old, self._xc_identity(filename)))

    def upgrade_xc(self, last_key, cancelled, progress):
        """Upgrade a matching v1 catalog offline. Keep its ranks, groups and FTS."""
        if not self.xc or self.db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
            return
        with self._transaction(cancelled, write=True):
            if self.db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
                return
            if not self.db.execute('SELECT 1 FROM meta WHERE fingerprint=?',
                                   (self.legacy_fingerprint,)).fetchone():
                return
            prefix = xtream_live_prefix(self.location)
            self._save_legacy_selection(last_key)
            self.db.execute('DROP INDEX channel_identity')
            after = 0
            while True:
                _check(cancelled)
                batch = self.db.execute('SELECT id,address FROM stream WHERE id>? ORDER BY id LIMIT 1000',
                                        (after,)).fetchall()
                if not batch:
                    break
                addresses, keys = [], []
                for row, address in batch:
                    if not address.startswith(prefix):
                        raise PlaylistError('Unexpected Xtream account in cached playlist.')
                    filename = address[len(prefix):]
                    keys.append((self._xc_identity(filename), row))
                    addresses.append((filename, row))
                self.db.executemany('UPDATE channel SET identity=? WHERE id=?', keys)
                self.db.executemany("UPDATE stream SET address=?,headers='' WHERE id=?", addresses)
                after = batch[-1][0]
                progress(after)
            self._index_identities(cancelled)
            self.db.execute('UPDATE meta SET revision=?,fingerprint=?', (uuid.uuid4().hex, self.fingerprint))
            self.db.execute(f'PRAGMA user_version={XC_SCHEMA}')

    def replace(self, entries, cancelled=lambda: False, progress=None, last_key=None, details=dict):
        """Publish all playable entries together. Progress counts staged channels."""
        with self._transaction(cancelled, write=True):
            if self.xc:
                self._save_legacy_selection(last_key)
            indexed = self._reset()
            groups = {}
            size = 0
            iterator = iter(entries)
            while True:
                _check(cancelled)
                batch = list(islice(iterator, 1000))
                if not batch:
                    break
                rows, streams, members = [], [], []
                for entry in batch:
                    guide = entry.attrs.get('tvg-id', '').strip()
                    if self.xc:
                        identity = self._xc_identity(entry.url)
                        headers = None  # These belong to the account.
                    else:
                        try:
                            address = urlsplit(entry.url)
                            if address.scheme not in ('http', 'https') or not address.hostname:
                                continue
                        except ValueError:
                            continue
                        identity = hashlib.sha256((guide or entry.url).encode()).digest()
                        headers = normalize_request_headers(entry.headers)
                    size += 1
                    rows.append((size, identity, entry.name, _channel_number(entry.attrs),
                                 _icon(entry.attrs), guide, fold(entry.name)))
                    streams.append((size, entry.url, json.dumps(headers) if headers else ''))
                    for group in dict.fromkeys(entry.groups):
                        if group not in groups:
                            groups[group] = [len(groups) + 1, 0]
                        category = groups[group]
                        category[1] += 1
                        members.append((category[0], category[1], size))
                self.db.executemany('INSERT INTO channel VALUES(?,?,?,?,?,?,?)', rows)
                self.db.executemany('INSERT INTO stream VALUES(?,?,?)', streams)
                self.db.executemany('INSERT INTO member VALUES(?,?,?)', members)
                if progress:
                    progress(size)
            if not size:
                raise PlaylistError('This playlist has no playable HTTP or HTTPS channels.')
            self.db.executemany('INSERT INTO category VALUES(?,?,?)',
                                ((key, name, count) for name, (key, count) in groups.items()))
            self._index_identities(cancelled)
            if indexed:
                self.db.execute('INSERT INTO search(rowid,folded,number) SELECT id,folded,number FROM channel')
            revision = uuid.uuid4().hex
            self.db.execute('INSERT INTO meta VALUES(?,?,?,?)', (revision, self.fingerprint, size, indexed))
            self.db.executemany('INSERT INTO detail VALUES(?,?)', [(k, str(v)) for k, v in details().items() if v])
            self.db.execute(f'PRAGMA user_version={self.version}')
        return revision

    def info(self):
        if not self.db.execute('PRAGMA user_version').fetchone()[0]:
            return None
        return self.db.execute('SELECT revision,size,indexed FROM meta WHERE fingerprint=?',
                               (self.fingerprint,)).fetchone()

    def details(self):
        """What the provider said beside the channels. Empty for a list saved before this was kept."""
        try:
            return dict(self.db.execute('SELECT name,value FROM detail'))
        except sqlite3.OperationalError:
            return {}

    def _revision(self, revision):
        info = self.info()
        if not info or info[0] != revision:
            raise StaleCatalog('Playlist changed. Reload the channels.')
        return info

    def groups(self, revision):
        with self._transaction(lambda: False):
            self._revision(revision)
            return self.db.execute('SELECT id,name,size FROM category ORDER BY id').fetchall()

    def page(self, revision, after=0, group=None, text='', cancelled=lambda: False, selected=False):
        """Return (cursor, channel) pairs. Unfiltered cursors are one-based ranks."""
        with self._transaction(cancelled):
            _, _, indexed = self._revision(revision)
            fields = 'c.identity,c.name,c.number,c.logo,c.guide_id'
            query = fold(text.replace('\x00', ''))
            params = []
            if selected:
                sql = f"""SELECT m.rank,{fields} FROM temp.selection m CROSS JOIN channel c ON c.id=m.channel
                          WHERE m.rank>?"""
                params.append(after)
                order = 'm.rank'
            elif group is not None:
                sql = f'''SELECT m.rank,{fields} FROM member m CROSS JOIN channel c ON c.id=m.channel
                          WHERE m.category=? AND m.rank>?'''
                params.extend((group, after))
                order = 'm.rank'
            elif indexed and len(query) >= 3:
                sql = f'''SELECT s.rowid,{fields} FROM search s CROSS JOIN channel c ON c.id=s.rowid
                          WHERE search MATCH ? AND s.rowid>?'''
                params.extend(('"' + query.replace('"', '""') + '"', after))
                order = 's.rowid'
            else:
                sql = f'SELECT c.id,{fields} FROM channel c WHERE c.id>?'
                params.append(after)
                order = 'c.id'
            if query and (group is not None or not indexed or len(query) < 3):
                sql += ' AND (instr(c.folded,?) OR instr(c.number,?))'
                params.extend((query, query))
            rows = self.db.execute(sql + f' ORDER BY {order} LIMIT {PAGE_SIZE}', params).fetchall()
        return [(rank, Channel.from_raw({'uuid': self.source_id + '-' + key.hex(), 'name': name,
                                         'number': number, 'icon': logo, 'tvg-id': guide}))
                for rank, key, name, number, logo, guide in rows]

    def _key(self, uuid):
        source, _, key = str(uuid).partition('-')
        if source != self.source_id:
            return None
        try:
            return bytes.fromhex(key)
        except ValueError:
            return None

    def locate(self, revision, uuid):
        """Return the playlist position for a saved key without reading earlier pages."""
        identity = self._key(uuid)
        if not identity:
            return None
        with self._transaction(lambda: False):
            self._revision(revision)
            if self.xc:
                legacy = self.db.execute('SELECT current FROM legacy_selection WHERE old=?',
                                         (identity,)).fetchone()
                if legacy:
                    identity = legacy[0]
                # Occurrence numbers identify duplicates only within this revision.
                if len(identity) != 32:
                    return None
            row = self.db.execute('SELECT id FROM channel WHERE identity=?', (identity,)).fetchone()
            return row[0] - 1 if row else None

    def stream(self, revision, channel):
        with self._transaction(lambda: False):
            self._revision(revision)
            source, _, key = channel.uuid.partition('-')
            if source != self.source_id:
                raise StaleCatalog('Channel belongs to another source.')
            row = self.db.execute('''SELECT address, headers FROM channel JOIN stream USING(id)
                                     WHERE identity=?''', (bytes.fromhex(key),)).fetchone()
            if not row:
                raise StaleCatalog('Channel has been removed.')
            if self.xc:
                if not _XC_FILENAME.fullmatch(row[0]):
                    raise PlaylistError('Invalid Xtream stream filename.')
                return xtream_live_prefix(self.location) + row[0], self.headers.copy()
            return row[0], json.loads(row[1]) if row[1] else {}

    def select(self, revision, text, group, order, descending, cancelled):
        """Materialize only integer positions for a custom filter or sort, on this reader."""
        with self._transaction(cancelled):
            _, _, indexed = self._revision(revision)
            params = []
            sql = 'SELECT c.id FROM channel c'
            if group:
                sql = 'SELECT c.id FROM member m CROSS JOIN channel c ON c.id=m.channel WHERE m.category=?'
                params.append(group)
            query = fold(text.replace('\x00', ''))
            if query:
                if indexed and len(query) >= 3 and not group:
                    sql = 'SELECT rowid AS id FROM search WHERE search MATCH ?'
                    params.append('"' + query.replace('"', '""') + '"')
                    if order:
                        sql = 'SELECT c.id FROM (' + sql + ') s JOIN channel c ON c.id=s.id'
                else:
                    sql += (' AND ' if group else ' WHERE ') + '(instr(c.folded,?) OR instr(c.number,?))'
                    params.extend((query, query))
            fields = {'name': ['folded'], 'number': ['CAST(number AS INTEGER)',
                      "CAST(CASE WHEN instr(number,'.') THEN substr(number,instr(number,'.')+1) END AS INTEGER)"]}
            direction = ' DESC' if descending else ' ASC'
            sql += ' ORDER BY ' + ','.join(f + direction for f in fields.get(order, []) + ['id'])
            self.db.execute('DROP TABLE IF EXISTS temp.selection')
            self.db.execute('CREATE TEMP TABLE selection(rank INTEGER PRIMARY KEY, channel INTEGER)')
            self.db.execute('INSERT INTO selection(channel) ' + sql, params)
            return self.db.execute('SELECT changes()').fetchone()[0]
