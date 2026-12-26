"""Worker-only, per-source SQLite channel cache. No Qt or network access."""

import copy
import hashlib
import json
import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

from . import media_catalog
from .errors import PlaylistError
from .models import Channel
from .playlist import EPISODE, LIVE, MOVIE, STOPPED, _channel_number, _icon, xtream_identity, xtream_live_prefix
from .playlist_source import normalize_request_headers, valid_state_id
from .stalker import PORTAL_LINK, made_up_guide_id, portal_identity

PAGE_SIZE = 100
SCHEMA = 1
XC_SCHEMA = 2  # stream.address holds the encoded provider ID and extension.
_XC_FILENAME = re.compile(r'([A-Za-z0-9_.~%-]+)\.[A-Za-z0-9]+')
# The provider's name and number of a channel the user gave others.
_ORIGINAL = 'CREATE TABLE IF NOT EXISTS original(id INTEGER PRIMARY KEY, name TEXT, number TEXT, folded TEXT)'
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
    _ORIGINAL,
)
# How long a writer waits for a worker that is being stopped.
LOCK_SECONDS = 15


# Channels the user left out, by row, and the choice they come from.
_HIDDEN = ('CREATE TABLE IF NOT EXISTS hidden(channel INTEGER PRIMARY KEY)',
           'CREATE TABLE IF NOT EXISTS hidden_for(choice BLOB)')
_SHOWN = 'c.id NOT IN (SELECT channel FROM hidden)'


# How many of the entries that cannot be played are kept by name.
SKIPPED_NAMES = 200
NOT_PLAYED = 'TVHplayer cannot play this kind of stream by itself. A TVHeadend server may be able to.'
TURNED_OFF = ('This playlist has only movies and series, and they are turned off for this source. '
              'Turn them on in the settings of the source to watch them.')


def why_not_played(address):
    """Why an entry of a playlist cannot be played without a server, or ''. Only streams over HTTP can."""
    try:
        parts = urlsplit(address or '')
        if parts.scheme in ('http', 'https') and parts.hostname:
            return ''
        scheme = parts.scheme
    except ValueError:
        scheme = ''
    return NOT_PLAYED if scheme and scheme != 'file' and '://' in address else 'It has no stream address.'


def fold(text):
    return unicodedata.normalize('NFC', text.casefold())


def fingerprint(source, version=SCHEMA):
    data = [version, source.source_type, source.location, source.request_headers]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()


class StaleCatalog(PlaylistError):
    """The selected revision has been replaced or the source has changed."""


class SectionLost(PlaylistError):
    """A refresh would leave a part of the source empty that had something. The saved list was kept.

    ``before`` and ``after`` are ``(channels, movies, episodes)``. Passing ``revision`` back
    as what the user accepts replaces the list, if it is still the one they were shown.
    """

    # Its numbers are kept when it is raised in another process.
    carried = True

    def __init__(self, before, after, revision, what=''):
        # ``what`` names what is gone where it is not one of the three, as an account's series.
        super().__init__(f'The provider no longer lists its {what}. The list saved before was kept.' if what
                         else lost_message(before, after))
        self.before, self.after, self.revision, self.what = tuple(before), tuple(after), revision, what

    def __reduce__(self):
        return type(self), (self.before, self.after, self.revision, self.what)


def _counted(number, one, many):
    return f'1 {one}' if number == 1 else f'{number:,} {many}'


def lost_message(before, after):
    names = (('channel', 'channels'), ('movie', 'movies'), ('episode', 'episodes'))
    gone = [_counted(was, *name) for was, now, name in zip(before, after, names) if was and not now]
    what = ' and '.join([', '.join(gone[:-1]), gone[-1]] if len(gone) > 1 else gone)
    return f'The playlist no longer lists its {what}. The list saved before was kept.'


def _check(cancelled):
    if cancelled():
        raise PlaylistError(STOPPED)


class ListedChannel:
    """One channel to choose from. ``name`` is the user's, ``folded`` the provider's; ``groups`` has its first."""

    __slots__ = ('key', 'name', 'groups', 'folded', 'guide', 'hidden')

    def __init__(self, key, name, groups, folded, guide, hidden):
        self.key, self.name, self.groups = key, name, groups
        self.folded, self.guide, self.hidden = folded, guide, hidden

    @property
    def alike(self):
        return self.folded, self.guide, self.groups[0] if self.groups else ''


@dataclass(frozen=True)
class Choice:
    """What the user left out of a source: whole groups by name, '' for channels without one, and channels.

    A channel is ``(key, folded name, guide id, group, alone)``. When its key is
    gone, as with addresses that change every day, it is known by the rest, but
    only if no channel that was kept had the same (``alone``).
    """

    groups: tuple = ()
    channels: tuple = ()

    @classmethod
    def of(cls, listed, kept, before=None):
        """The choice of who keeps the keys ``kept`` of ``listed``.

        What ``before`` left out and is not listed now stays left out, for when it comes back.
        """
        kept = set(kept)
        used, keys, alike, seen, present = set(), set(), set(), set(), set()
        for channel in listed:
            seen.add(channel.alike)
            keys.add(channel.key)
            present.add(channel.alike[2])
            if channel.key in kept:
                used.add(channel.alike[2])
                alike.add(channel.alike)
        groups = present - used
        channels = [(channel.key, *channel.alike, channel.alike not in alike) for channel in listed
                    if channel.key not in kept and channel.alike[2] in used]
        if before is not None:
            groups |= set(before.groups) - present
            channels += [item for item in before.channels if item[0] not in keys and item[1:4] not in seen]
        return cls(tuple(sorted(groups)), tuple(sorted(channels)))


class Catalog:
    """Create and close on the same worker. Each read holds one short snapshot."""

    def __init__(self, directory, source):
        if not valid_state_id(source.state_id) or len(source.state_id) != 32:
            raise ValueError('Invalid source ID')
        self.source_id = source.state_id
        self.xc = source.source_type == 'xc'
        self.portal = source.source_type == 'stalker'
        if self.portal:
            self.account = json.dumps(portal_identity(source.location)).encode() + b'\0'
        self.version = XC_SCHEMA if self.xc else SCHEMA
        self.fingerprint = fingerprint(source, self.version)
        if self.xc:
            self.location = source.location
            self.legacy_fingerprint = fingerprint(source)
            self.account = json.dumps(xtream_identity(source.location)).encode() + b'\0'
            self.headers = normalize_request_headers(source.request_headers)
        # Tells accounts apart whatever their password; '' for a playlist, which names none.
        self.provider = hashlib.sha256(self.account).hexdigest()[:32] if self.xc or self.portal else ''
        root = Path(directory)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / (source.state_id + '.sqlite3')
        self.db = sqlite3.connect(self.path, timeout=1, isolation_level=None)
        # Its movies and series.
        self.media = media_catalog.MediaReader(self)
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
            for table in ('legacy_selection', 'search', 'member', 'category', 'stream', 'channel', 'detail', 'original',
                          'hidden', 'hidden_for', 'meta'):
                self.db.execute('DROP TABLE IF EXISTS ' + table)
            media_catalog.drop(self.db)
            self.db.execute('PRAGMA user_version=0')
        self.db.execute('VACUUM')
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

    def _reset(self):
        db = self.db
        for statement in _TABLES:
            db.execute(statement)
        for table in ('meta', 'channel', 'stream', 'category', 'member', 'detail', 'original'):
            db.execute('DELETE FROM ' + table)
        db.execute('DROP INDEX IF EXISTS channel_identity')
        for table in ('search', 'hidden', 'hidden_for'):
            db.execute('DROP TABLE IF EXISTS ' + table)
        if not self.xc:
            # A playlist's movies and series are read with its channels. An account's are fetched apart.
            media_catalog.drop(db)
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

    def _counts(self):
        """``(revision, (channels, movies, episodes))`` of what is saved, or None when nothing is."""
        info = self.info()
        if not info:
            return None
        rows = self.media._rows()
        return info[0], (info[1], rows.get(media_catalog.MOVIES, (0, 0, 0))[2],
                         rows.get(media_catalog.SERIES, (0, 0, 0))[2])

    def replace(self, entries, cancelled=lambda: False, progress=None, last_key=None, details=dict, media=None):
        """Publish all playable entries together. Progress counts staged entries.

        With ``media``, a ``MediaImport``, the movies and episodes among the entries are saved as
        such, a list of only those is a list, and one that empties a part which had something
        raises ``SectionLost`` unless ``media.accept`` names the saved revision.
        """
        with self._transaction(cancelled, write=True):
            before = self._counts() if media is not None else None
            if self.xc:
                self._save_legacy_selection(last_key)
            indexed = self._reset()
            writer = None
            if media is not None and not self.xc and not self.portal:
                writer = media_catalog.MediaWriter(self.db, media.sections, lambda: _check(cancelled))
            groups = {}
            size = 0
            skipped, reasons = 0, []
            # Movies or episodes of a part the user turned off.
            left_out = 0
            iterator = iter(entries)
            while True:
                _check(cancelled)
                batch = list(islice(iterator, 1000))
                if not batch:
                    break
                rows, streams, members = [], [], []
                for entry in batch:
                    if writer is not None:
                        kind = media.kind(entry)
                        if kind != LIVE:
                            # What the reader took for an account's movie or episode has a path it has looked at.
                            known = entry.kind != LIVE and entry.url.startswith(('http://', 'https://'))
                            reason = '' if known else why_not_played(entry.url)
                            if reason:
                                skipped += 1
                                if len(reasons) < SKIPPED_NAMES:
                                    reasons.append((entry.name, reason))
                            elif media.wants(kind):
                                headers = normalize_request_headers(entry.headers) if entry.headers else None
                                writer.add_entry(entry, kind, json.dumps(headers) if headers else '')
                            else:
                                left_out += 1
                            continue
                    guide = entry.attrs.get('tvg-id', '').strip()
                    if self.xc:
                        identity = self._xc_identity(entry.url)
                        headers = None  # These belong to the account.
                    else:
                        reason = '' if self.portal and entry.url.startswith(PORTAL_LINK) else why_not_played(entry.url)
                        if reason:
                            skipped += 1
                            if len(reasons) < SKIPPED_NAMES:
                                reasons.append((entry.name, reason))
                            continue
                        if self.portal:
                            # The portal's number for the channel, as an Xtream account's stream ID.
                            number = entry.attrs.get('portal-id') or entry.url
                            identity = hashlib.sha256(self.account + number.encode()).digest()
                        else:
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
                    progress(size + (writer.playable if writer else 0))
            # An account may have movies and series only: they are asked for apart from its channels.
            if not size and not (writer and writer.playable) and not (media is not None and self.xc):
                raise PlaylistError(TURNED_OFF if left_out else
                                    'TVHplayer cannot play any of these channels by itself. A TVHeadend server may be able to.'
                                    if skipped else 'This playlist has no channels.')
            self.db.executemany('INSERT INTO category VALUES(?,?,?)',
                                ((key, name, count) for name, (key, count) in groups.items()))
            self._index_identities(cancelled)
            if indexed:
                self.db.execute('INSERT INTO search(rowid,folded,number) SELECT id,folded,number FROM channel')
            revision = uuid.uuid4().hex
            self.db.execute('INSERT INTO meta VALUES(?,?,?,?)', (revision, self.fingerprint, size, indexed))
            if media is not None:
                # Where movies and series are not read here, only the channels can be lost.
                after = (size, writer.movies, writer.episodes) if writer is not None else (size, *before[1][1:]) \
                    if before else (size, 0, 0)
                # A part the user turned off is left out on purpose, and is not lost.
                asked = (True, writer is None or media.wants(MOVIE), writer is None or media.wants(EPISODE))
                if before and before[0] != media.accept and any(
                        was and not now and wanted for was, now, wanted in zip(before[1], after, asked)):
                    raise SectionLost(before[1], after, before[0])
            if writer is not None:
                writer.publish(revision, live=revision, rules=media.rules_id)
            # ``details`` may know of movies and episodes that were not read at all.
            said = dict(dict(skipped=skipped, skipped_names=json.dumps(reasons) if reasons else '',
                             left_out=left_out, undecided=media.undecided if media is not None else 0), **details())
            # That there is no guide is kept too: without the line nobody knows, as in a list saved before this was.
            self.db.executemany('INSERT INTO detail VALUES(?,?)',
                                [(k, str(v or '')) for k, v in said.items() if v or k == 'guide'])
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

    def skipped(self):
        """``(how many entries cannot be played, [(name, why)] of the first)``."""
        said = self.details()
        return int(said.get('skipped') or 0), [tuple(item) for item in json.loads(said.get('skipped_names') or '[]')]

    def _revision(self, revision):
        info = self.info()
        if not info or info[0] != revision:
            raise StaleCatalog('Playlist changed. Reload the channels.')
        return info

    def _hides(self):
        return bool(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='hidden'").fetchone()
                    and self.db.execute('SELECT 1 FROM hidden LIMIT 1').fetchone())

    def shown_size(self, revision):
        """How many channels are listed without those left out."""
        with self._transaction(lambda: False):
            size = self._revision(revision)[1]
            return size - self.db.execute('SELECT count(*) FROM hidden').fetchone()[0] if self._hides() else size

    def groups(self, revision):
        """``(id, name, channels)`` of each group that has any to show."""
        with self._transaction(lambda: False):
            self._revision(revision)
            groups = self.db.execute('SELECT id,name,size FROM category ORDER BY id').fetchall()
            if not self._hides():
                return groups
            less = dict(self.db.execute("""SELECT category,count(*) FROM member
                                           WHERE channel IN (SELECT channel FROM hidden) GROUP BY category"""))
        return [(key, name, size - less.get(key, 0)) for key, name, size in groups if size > less.get(key, 0)]

    def page(self, revision, after=0, group=None, text='', cancelled=lambda: False, selected=False):
        """Return (cursor, channel) pairs. Unfiltered cursors are one-based ranks."""
        with self._transaction(cancelled):
            _, _, indexed = self._revision(revision)
            fields = 'c.identity,c.name,c.number,c.logo,c.guide_id'
            query = fold(text.replace('\x00', ''))
            params = []
            hides = not selected and self._hides()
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
            if hides:
                sql += ' AND ' + _SHOWN
            rows = self.db.execute(sql + f' ORDER BY {order} LIMIT {PAGE_SIZE}', params).fetchall()
        return [(rank, self._channel(*row)) for rank, *row in rows]

    def _channel(self, key, name, number, logo, guide):
        return Channel.from_raw({'uuid': self.source_id + '-' + key.hex(), 'name': name,
                                 'number': number, 'icon': logo, 'tvg-id': guide})

    def channel(self, revision, uuid):
        """One channel by its key, or None when the list has it no more."""
        with self._transaction(lambda: False):
            self._revision(revision)
            row = self.db.execute('SELECT identity,name,number,logo,guide_id FROM channel WHERE identity=?',
                                  (self._key(uuid) or b'',)).fetchone()
        return self._channel(*row) if row else None

    def _first_groups(self):
        # Members are kept by group: finding those of each batch would read them all each time.
        self.db.execute('DROP TABLE IF EXISTS temp.first_group')
        self.db.execute('CREATE TEMP TABLE first_group(channel INTEGER PRIMARY KEY, category INTEGER)')
        self.db.execute('INSERT INTO first_group SELECT channel,min(category) FROM member GROUP BY channel')

    def listing(self, revision, cancelled=lambda: False):
        """Every channel as a ``ListedChannel``, also those left out."""
        with self._transaction(cancelled):
            self._revision(revision)
            self._first_groups()
            table, _name, _number, folded = self._provided()
            left = 'c.id IN (SELECT channel FROM hidden)' if self._hides() else '0'
            groups = {key: [name] for key, name in self.db.execute('SELECT id,name FROM category')}
            return [ListedChannel(key.hex(), name, groups.get(group, []), known, guide, bool(hidden))
                    for key, name, group, known, guide, hidden in self.db.execute(
                        f"""SELECT c.identity,c.name,(SELECT category FROM temp.first_group WHERE channel=c.id),
                                   {folded},c.guide_id,{left} FROM {table} ORDER BY c.id""")]

    def hide(self, revision, choice, cancelled=lambda: False):
        """Leave out what the user did not choose. Nothing is written when the list has this choice already."""
        db = self.db
        mark = hashlib.sha256(json.dumps([choice.groups, choice.channels]).encode()).digest() \
            if choice.groups or choice.channels else b''
        made = db.execute("SELECT 1 FROM sqlite_master WHERE name='hidden_for'").fetchone()
        row = db.execute('SELECT choice FROM hidden_for').fetchone() if made else None
        if mark == (row[0] if row else b''):
            return
        with self._transaction(cancelled, write=True):
            self._revision(revision)
            for statement in _HIDDEN:
                db.execute(statement)
            db.execute('DELETE FROM hidden')
            db.execute('DELETE FROM hidden_for')
            if mark:
                self._first_groups()
                db.execute('CREATE TEMP TABLE left_groups(name TEXT PRIMARY KEY)')
                db.execute('''CREATE TEMP TABLE left_out(identity BLOB PRIMARY KEY, folded TEXT, guide TEXT,
                                                         name TEXT, alone INTEGER)''')
                db.executemany('INSERT INTO left_groups VALUES(?)', [(name,) for name in choice.groups])
                db.executemany('INSERT INTO left_out VALUES(?,?,?,?,?)',
                               [(bytes.fromhex(key), *rest) for key, *rest in choice.channels])
                group = "coalesce((SELECT g.name FROM temp.first_group f JOIN category g ON g.id=f.category WHERE f.channel=c.id),'')"
                db.execute(f'INSERT INTO hidden SELECT c.id FROM channel c WHERE {group} IN (SELECT name FROM temp.left_groups)')
                db.execute('''INSERT OR IGNORE INTO hidden SELECT c.id FROM temp.left_out l
                              CROSS JOIN channel c ON c.identity=l.identity''')
                db.execute('''CREATE TEMP TABLE left_names(folded TEXT, guide TEXT, name TEXT,
                                                           PRIMARY KEY(folded,guide,name)) WITHOUT ROWID''')
                db.execute('''INSERT OR IGNORE INTO left_names SELECT folded,guide,name FROM temp.left_out
                              WHERE alone AND identity NOT IN (SELECT identity FROM channel)''')
                table, _name, _number, folded = self._provided()
                db.execute(f'''INSERT OR IGNORE INTO hidden SELECT c.id FROM {table} CROSS JOIN temp.left_names n
                               ON n.folded={folded} AND n.guide=c.guide_id AND n.name={group}''')
                for name in ('left_groups', 'left_out', 'left_names'):
                    db.execute('DROP TABLE temp.' + name)
            db.execute('INSERT INTO hidden_for VALUES(?)', (mark,))

    def all_channels(self, revision, batch=10000):
        """Lists of (key, name, guide id, first group), without one long transaction."""
        after = 0
        while True:
            with self._transaction(lambda: False):
                self._revision(revision)
                if not after:
                    self._first_groups()
                rows = self.db.execute("""SELECT c.id,c.identity,c.name,c.guide_id FROM channel c
                                          WHERE c.id>? ORDER BY c.id LIMIT ?""", (after, batch)).fetchall()
                if not rows:
                    return
                groups = dict(self.db.execute("""SELECT f.channel,g.name FROM temp.first_group f
                    CROSS JOIN category g ON g.id=f.category WHERE f.channel>? AND f.channel<=?""", (after, rows[-1][0])))
            after = rows[-1][0]
            yield [(key, name, guide, groups.get(row, '')) for row, key, name, guide in rows]

    def with_guide(self, revision, guide, own, group, assigned, anchor, limit, stations=None):
        """The first ``limit`` channels of a group with a station in the ``Epg`` file, and ``anchor`` if it is one.

        ``own`` is the key of this source's own guide there. With ``stations`` only those count.
        """
        db = self.db
        db.execute('ATTACH ? AS guide', (str(guide),))
        try:
            with self._transaction(lambda: False):
                self._revision(revision)
                db.execute('CREATE TEMP TABLE assigned(identity BLOB PRIMARY KEY)')
                db.executemany('INSERT OR IGNORE INTO assigned VALUES(?)', [(bytes.fromhex(key),) for key in assigned])
                known, bound = 'guide.station', ''
                if stations is not None:
                    db.execute('CREATE TEMP TABLE only_station(key TEXT PRIMARY KEY)')
                    db.executemany('INSERT OR IGNORE INTO only_station VALUES(?)', [(key,) for key in stations])
                    known, bound = 'temp.only_station', ' AND station IN (SELECT key FROM temp.only_station)'
                params = []
                table = 'channel c WHERE'
                if isinstance(group, tuple):
                    db.execute('CREATE TEMP TABLE listed(identity BLOB PRIMARY KEY)')
                    db.executemany('INSERT OR IGNORE INTO listed VALUES(?)', [(bytes.fromhex(key),) for key in group])
                    table = 'temp.listed t CROSS JOIN channel c ON c.identity=t.identity WHERE'
                elif group:
                    table = 'member m CROSS JOIN channel c ON c.id=m.channel WHERE m.category=? AND'
                    params.append(group)
                sql = f"""SELECT c.id,c.identity,c.name,c.number,c.logo,c.guide_id FROM {table}
                          (? || '|' || lower(c.guide_id) IN (SELECT key FROM {known})
                           OR c.identity IN (SELECT identity FROM temp.assigned)
                           OR c.identity IN (SELECT channel FROM guide.binding WHERE source=?{bound}))"""
                params.extend((own, self.source_id))
                if not isinstance(group, tuple) and self._hides():
                    sql += ' AND ' + _SHOWN
                rows = db.execute(sql + ' ORDER BY c.id LIMIT ?', (*params, limit)).fetchall()
                key = self._key(anchor) if anchor else None
                if key and all(row[1] != key for row in rows):
                    found = db.execute(sql + ' AND c.identity=?', (*params, key)).fetchall()
                    rows = sorted(rows[:limit - len(found)] + found)
                db.execute('DROP TABLE temp.assigned')
                db.execute('DROP TABLE IF EXISTS temp.listed')
                db.execute('DROP TABLE IF EXISTS temp.only_station')
        finally:
            db.execute('DETACH guide')
        return [self._channel(*row[1:]) for row in rows]

    def guides(self, revision, path, own, assigned, now):
        """``(key, name, station's name or None)`` for each channel shown: what it takes from the ``Epg`` file at ``path``.

        Only a station with programmes still to come counts. ``own`` is the key
        of this source's own guide there and ``assigned`` the full key of the
        station the user picked, by channel key. Without a file none has any.
        """
        db = self.db
        if path is None:
            with self._transaction(lambda: False):
                self._revision(revision)
                shown = ' WHERE ' + _SHOWN if self._hides() else ''
                return [(key.hex(), name, None) for key, name in
                        db.execute(f'SELECT c.identity,c.name FROM channel c{shown} ORDER BY c.id')]
        db.execute('ATTACH ? AS guide', (str(path),))
        try:
            with self._transaction(lambda: False):
                self._revision(revision)
                db.execute('CREATE TEMP TABLE picked(identity BLOB PRIMARY KEY, station TEXT)')
                db.executemany('INSERT INTO picked VALUES(?,?)',
                               [(bytes.fromhex(key), station) for key, station in assigned.items()])
                shown = ' WHERE ' + _SHOWN if self._hides() else ''
                named = "SELECT CASE s.name WHEN '' THEN substr(s.key,14) ELSE s.name END FROM"
                rows = db.execute(f"""SELECT c.identity,c.name,CASE WHEN p.station IS NOT NULL THEN
                        ({named} guide.station s WHERE s.key=p.station AND s.last>:now)
                    ELSE coalesce(
                        ({named} guide.station s WHERE :own<>'' AND c.guide_id<>'' AND s.last>:now
                         AND s.key=:own || '|' || lower(c.guide_id)),
                        ({named} guide.binding b CROSS JOIN guide.station s ON s.key=b.station
                         WHERE b.source=:source AND b.channel=c.identity AND s.last>:now ORDER BY b.rank LIMIT 1)) END
                    FROM channel c LEFT JOIN temp.picked p ON p.identity=c.identity{shown} ORDER BY c.id""",
                                  {'now': int(now), 'own': own, 'source': self.source_id}).fetchall()
                db.execute('DROP TABLE temp.picked')
        finally:
            db.execute('DETACH guide')
        return [(key.hex(), name, station) for key, name, station in rows]

    def _key(self, uuid):
        source, _, key = str(uuid).partition('-')
        if source != self.source_id:
            return None
        try:
            return bytes.fromhex(key)
        except ValueError:
            return None

    def customize(self, revision, wanted):
        """Show the user's names and numbers, ``{key: (name, number)}`` with '' for the provider's own.

        They are written into the list, so that searching and sorting use them,
        and are gone with it; the library keeps them. Nothing is written when
        the list has them already.
        """
        db = self.db
        wanted = {bytes.fromhex(key): custom for key, custom in wanted.items()}
        try:
            custom = db.execute("""SELECT c.identity,c.name,c.number,o.name,o.number
                                   FROM original o JOIN channel c ON c.id=o.id""").fetchall()
        except sqlite3.OperationalError:
            # A list from before channels could be renamed.
            custom = []
        now = {key: (name, number) for key, name, number, _name, _number in custom}
        own = {key: (name, number) for key, _name, _number, name, number in custom}
        if now.keys() == wanted.keys() and all(
                now[key] == (name or own[key][0], number or own[key][1]) for key, (name, number) in wanted.items()):
            return
        with self._transaction(lambda: False, write=True):
            _, _, indexed = self._revision(revision)
            db.execute(_ORIGINAL)

            def change(row, old, new):
                """``old`` and ``new`` are (name, number, folded)."""
                if indexed:
                    # The index keeps no text, so it has to be told what to forget.
                    db.execute("INSERT INTO search(search,rowid,folded,number) VALUES('delete',?,?,?)",
                               (row, old[2], old[1]))
                    db.execute('INSERT INTO search(rowid,folded,number) VALUES(?,?,?)', (row, new[2], new[1]))
                db.execute('UPDATE channel SET name=?,number=?,folded=? WHERE id=?', (*new, row))

            for row, *texts in db.execute("""SELECT c.id,c.name,c.number,c.folded,o.name,o.number,o.folded
                                             FROM original o JOIN channel c ON c.id=o.id""").fetchall():
                change(row, texts[:3], texts[3:])
            db.execute('DELETE FROM original')
            for key, (name, number) in wanted.items():
                found = db.execute('SELECT id,name,number,folded FROM channel WHERE identity=?', (key,)).fetchone()
                if found is None:
                    continue
                row, *old = found
                name = name or old[0]
                db.execute('INSERT INTO original VALUES(?,?,?,?)', (row, *old))
                change(row, old, (name, number or old[1], fold(name)))

    def check(self, revision):
        """Raise ``StaleCatalog`` when the list is another by now."""
        self._revision(revision)

    def _provided(self):
        """``(tables, name, number, folded name)`` in SQL, as the provider has them and not the user."""
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='original'").fetchone():
            return 'channel c', 'c.name', 'c.number', 'c.folded'
        return ('channel c LEFT JOIN original o ON o.id=c.id',
                *(f'coalesce(o.{field},c.{field})' for field in ('name', 'number', 'folded')))

    def twins(self, channel):
        """How many others have the name and guide id of a listed channel, or None when it is not listed so any more."""
        with self._transaction(lambda: False):
            if self.info() is None:
                return None
            table, name, _number, folded = self._provided()
            row = self.db.execute(f'SELECT {name},c.name,{folded},c.guide_id FROM {table} WHERE c.identity=?',
                                  (self._key(channel.uuid) or b'',)).fetchone()
            if row is None or channel.name not in row[:2] or ((channel.raw or {}).get('tvg-id') or '') != row[3]:
                return None
            return self.db.execute(f'SELECT count(*) FROM {table} WHERE {folded}=? AND c.guide_id=?',
                                   row[2:]).fetchone()[0] - 1

    def match(self, revision, saved, cancelled=lambda: False):
        """Look up the user's saved channels. ``{id: (key, name, number, guide id, twins, same)}``.

        A channel keeps its key while its provider keeps the id. ``same`` is
        False when neither the name nor the guide id is what it was: the id was
        given to another channel. Names are the provider's, not the user's own.
        One whose id is gone is found again only by name and guide id together,
        only when nothing else had or has both, and only in the same account.
        ``twins`` is how many others have the name and guide id it has now.
        """
        db = self.db
        with self._transaction(cancelled):
            self._revision(revision)
            table, name, number, folded = self._provided()
            fields = f'c.identity,{name},{number},c.guide_id,{folded}'
            db.execute('CREATE TEMP TABLE wanted(id INTEGER PRIMARY KEY, key BLOB)')
            db.execute('CREATE TEMP TABLE alike(id INTEGER PRIMARY KEY, folded TEXT, guide TEXT, UNIQUE(folded,guide))')
            try:
                db.executemany('INSERT INTO wanted VALUES(?,?)', [(item.id, bytes.fromhex(item.key)) for item in saved])
                found = {row[0]: row[1:] for row in db.execute(
                    f'SELECT w.id,{fields} FROM wanted w CROSS JOIN {table} WHERE c.identity=w.key')}
                db.executemany('INSERT OR IGNORE INTO alike(folded,guide) VALUES(?,?)', {
                    *((fold(item.name), item.guide_id) for item in saved), *((row[4], row[3]) for row in found.values())})
                # One pass over the list for them all. Only counted: a list can have a name thousands of times.
                alike = {row[:2]: row[2:] for row in db.execute(
                    f"""SELECT a.folded,a.guide,n.size,n.row FROM (
                            SELECT a.id,count(*) AS size,min(c.id) AS row FROM {table} CROSS JOIN temp.alike a
                            WHERE a.folded={folded} AND a.guide=c.guide_id GROUP BY a.id) n
                        CROSS JOIN temp.alike a ON a.id=n.id""")}
                for item in saved:
                    # By the name alone it would be a guess in an account, whose channels have ids.
                    if item.id in found or item.twins or (self.provider and not item.guide_id) or (
                            item.account != self.provider):
                        continue
                    size, row = alike.get((fold(item.name), item.guide_id), (0, None))
                    if size == 1:
                        found[item.id] = db.execute(f'SELECT {fields} FROM {table} WHERE c.id=?', (row,)).fetchone()
            finally:
                # Stopped, the transaction takes them along.
                db.set_progress_handler(None, 0)
                db.execute('DROP TABLE wanted')
                db.execute('DROP TABLE alike')
        result = {}
        for item in saved:
            row = found.get(item.id)
            if row is None:
                continue
            key, name, number, guide, folded = row
            same_name = folded == fold(item.name)
            # A repeated id says nothing by itself: only the name tells its channels apart.
            same = same_name or (
                len(key) == 32 and bool(guide) and guide == item.guide_id
                and not (self.portal and made_up_guide_id(guide)))
            result[item.id] = key.hex(), name, number, guide, alike[folded, guide][0] - 1, same
        return result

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

    def find(self, revision, uuid, group=None, selected=False, cancelled=lambda: False):
        """The row of a channel in the list that ``page`` reads with the same arguments.

        None when the playlist does not have it, -1 when only the filter leaves it out.
        """
        with self._transaction(cancelled):
            self._revision(revision)
            row = self.db.execute('SELECT id FROM channel WHERE identity=?', (self._key(uuid) or b'',)).fetchone()
            if row is None:
                return None
            if selected:
                row = self.db.execute('SELECT rank FROM temp.selection WHERE channel=?', row).fetchone()
            elif group is not None:
                row = self.db.execute('SELECT rank FROM member WHERE category=? AND channel=?',
                                      (group, *row)).fetchone()
            return row[0] - 1 if row else -1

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

    def select(self, revision, text, group, order, descending, cancelled, also=()):
        """Materialize only integer positions for a custom filter or sort, on this reader.

        ``also`` has the keys of channels that ``text`` finds by what they show.
        """
        with self._transaction(cancelled):
            _, _, indexed = self._revision(revision)
            params = []
            sql = 'SELECT c.id FROM channel c'
            # A favorite is one the user chose by itself, so it stays among the favorites.
            hides = not isinstance(group, tuple) and self._hides()
            if isinstance(group, tuple):
                # The keys of chosen channels.
                self.db.execute('DROP TABLE IF EXISTS temp.chosen')
                self.db.execute('CREATE TEMP TABLE chosen(identity BLOB PRIMARY KEY)')
                self.db.executemany('INSERT OR IGNORE INTO chosen VALUES(?)', [(bytes.fromhex(key),) for key in group])
                sql = 'SELECT c.id FROM temp.chosen t CROSS JOIN channel c ON c.identity=t.identity WHERE 1'
                group = True
            elif group:
                sql = 'SELECT c.id FROM member m CROSS JOIN channel c ON c.id=m.channel WHERE m.category=?'
                params.append(group)
            query = fold(text.replace('\x00', ''))
            searches = bool(query and indexed and len(query) >= 3 and not group and not also)
            if hides and not searches:
                sql += (' AND ' if group else ' WHERE ') + _SHOWN
                group = True
            if query:
                if searches:
                    sql = 'SELECT rowid AS id FROM search WHERE search MATCH ?'
                    if hides:
                        sql += ' AND rowid NOT IN (SELECT channel FROM hidden)'
                    params.append('"' + query.replace('"', '""') + '"')
                    if order:
                        sql = 'SELECT c.id FROM (' + sql + ') s JOIN channel c ON c.id=s.id'
                else:
                    self.db.execute('DROP TABLE IF EXISTS temp.also')
                    self.db.execute('CREATE TEMP TABLE also(identity BLOB PRIMARY KEY)')
                    self.db.executemany('INSERT OR IGNORE INTO also VALUES(?)', [(bytes.fromhex(key),) for key in also])
                    sql += (' AND ' if group else ' WHERE ') + (
                        '(instr(c.folded,?) OR instr(c.number,?) OR c.identity IN (SELECT identity FROM temp.also))')
                    params.extend((query, query))
            fields = {'name': ['folded'], 'number': ['CAST(number AS INTEGER)',
                      "CAST(CASE WHEN instr(number,'.') THEN substr(number,instr(number,'.')+1) END AS INTEGER)"]}
            direction = ' DESC' if descending else ' ASC'
            # Both the hits of a search and the channels they are joined with have an id.
            position = 'c.id' if ' channel c' in sql else 'id'
            sql += ' ORDER BY ' + ','.join(f + direction for f in fields.get(order, []) + [position])
            self.db.execute('DROP TABLE IF EXISTS temp.selection')
            self.db.execute('CREATE TEMP TABLE selection(rank INTEGER PRIMARY KEY, channel INTEGER)')
            self.db.execute('INSERT INTO selection(channel) ' + sql, params)
            return self.db.execute('SELECT changes()').fetchone()[0]


class CatalogChannels:
    """A source's channels for the guide, read in another process from the saved list."""

    def __init__(self, directory, source):
        # The settings can be edited before the other process has begun.
        self.directory, self.source = str(directory), copy.deepcopy(source)

    def lists(self):
        """Lists of (key, name, id in its own guide, id others may know, group).

        Finding guides takes a minute and a playlist is often updated just after
        it was opened. When that happens the new list is given from its start:
        channels keep their keys, so what came of the old one still holds.
        """
        portal = self.source.source_type == 'stalker'
        with closing(Catalog(self.directory, self.source)) as catalog:
            while True:
                info = catalog.info()
                if info is None:
                    return
                try:
                    for batch in catalog.all_channels(info[0]):
                        yield [(key, name, guide, '' if portal and made_up_guide_id(guide) else guide, group)
                               for key, name, guide, group in batch]
                    return
                except StaleCatalog:
                    continue
