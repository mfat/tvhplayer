"""The movies and series of a source, in the source's own channel cache. No Qt or network access.

Two sections, each replaced as a whole and read a page at a time. Movies are a
flat list. Series are shows, each with seasons of episodes, and episodes that no
show could be found for. The tables of channels know nothing of these, so a
program from before they were added reads the same file as it always did.

A playlist's sections belong to the channel list they were read with: after any
other list is saved, by this program or an older one, they are not shown. An
account's sections are fetched by themselves and have revisions of their own.
"""

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from . import series
from .playlist import EPISODE, MOVIE, _icon

FORMAT = 1
# Sections.
MOVIES, SERIES = 'movie', 'series'
SECTIONS = (MOVIES, SERIES)
# What an item is. Only movies and episodes play.
SHOW = 'show'
PAGE_SIZE = 100
# An episode without a show has this parent, which no item is.
LOOSE = 0
# A cursor past every show, for the episodes without one that follow them in a search.
_AFTER_SHOWS = 1 << 40

# States of a section.
READY, EMPTY, NEVER, STALE, OFF, UNSUPPORTED = 'ready', 'empty', 'never read', 'stale', 'off', 'unsupported'

_TABLES = (
    '''CREATE TABLE IF NOT EXISTS media_section(
        kind TEXT PRIMARY KEY, format INTEGER, revision TEXT, live TEXT, account TEXT,
        items INTEGER, playable INTEGER, loose INTEGER, refreshed INTEGER, indexed INTEGER, rules TEXT)''',
    '''CREATE TABLE IF NOT EXISTS media_item(
        id INTEGER PRIMARY KEY, section TEXT NOT NULL, kind TEXT NOT NULL, identity BLOB NOT NULL,
        scope TEXT NOT NULL, parent INTEGER, name TEXT NOT NULL, title TEXT NOT NULL, folded TEXT NOT NULL,
        year INTEGER NOT NULL, season INTEGER, episode INTEGER, art TEXT NOT NULL, runtime INTEGER NOT NULL,
        position INTEGER NOT NULL, extra TEXT NOT NULL)''',
    'CREATE TABLE IF NOT EXISTS media_stream(id INTEGER PRIMARY KEY, address TEXT, headers TEXT)',
    '''CREATE TABLE IF NOT EXISTS media_group(
        id INTEGER PRIMARY KEY, section TEXT, name TEXT, size INTEGER, UNIQUE(section,name))''',
    '''CREATE TABLE IF NOT EXISTS media_member(
        grp INTEGER, rank INTEGER, item INTEGER, PRIMARY KEY(grp,rank)) WITHOUT ROWID''',
)
_INDEXES = (
    'CREATE INDEX IF NOT EXISTS media_listed ON media_item(section,kind,position)',
    'CREATE INDEX IF NOT EXISTS media_identity ON media_item(identity)',
    'CREATE INDEX IF NOT EXISTS media_children ON media_item(parent,season,episode,position)',
)
_ALL = ('media_member', 'media_group', 'media_stream', 'media_item', 'media_section',
        'media_search_movie', 'media_search_series')
_FIELDS = 'i.kind,i.identity,i.scope,i.name,i.title,i.year,i.season,i.episode,i.art,i.runtime,i.parent'


@dataclass(frozen=True)
class MediaItem:
    """A movie, show or episode as listed. ``key`` is kept with what the user watched; the rest can change."""

    source_id: str
    section: str
    revision: str
    kind: str
    key: str
    # Tells the accounts of one source apart, '' where the address names none.
    scope: str
    # As the provider wrote it.
    name: str
    # An episode's own title, without its show and numbers, or ''.
    title: str = ''
    year: int = 0
    season: Optional[int] = None
    episode: Optional[int] = None
    art: str = ''
    runtime: int = 0
    # The key of an episode's show, or ''.
    show: str = ''
    # In a search: the key of the first episode of this show that was found, when its own name was not.
    hit: str = ''

    @property
    def plays(self):
        return self.kind in (MOVIE, EPISODE)


@dataclass(frozen=True)
class Section:
    state: str = NEVER
    revision: str = ''
    # Movies, or shows.
    items: int = 0
    # Movies, or episodes.
    playable: int = 0
    # Episodes without a show.
    loose: int = 0
    refreshed: int = 0
    # An account's series: a show's episodes are asked for when it is opened, so ``playable`` counts shows.
    lazy: bool = False

    @property
    def shown(self):
        return self.state == READY


@dataclass(frozen=True)
class MediaSummary:
    """What a source has beside its channels, as last saved. Read without asking the provider."""

    movies: Section = Section()
    series: Section = Section()

    def section(self, kind):
        return self.movies if kind == MOVIES else self.series

    @property
    def any(self):
        return self.movies.shown or self.series.shown

    @property
    def playable(self):
        return (self.movies.playable if self.movies.shown else 0) + (self.series.playable if self.series.shown else 0)


def fold(text):
    return series.show_key(text)


@dataclass
class MediaImport:
    """How one reading of a playlist tells its movies and episodes. Goes to the process that reads."""

    # The sections the user has not turned off. What belongs to another is left out, and counted.
    sections: tuple = SECTIONS
    # The user's corrections: by the digest of an entry's address, and by the name of a group.
    entries: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    rules_id: str = ''
    # The saved revision the user agreed to replace although a part of it becomes empty.
    accept: str = ''
    # Entries whose groups were corrected to different kinds. They stay what their address says.
    undecided: int = 0

    @classmethod
    def of(cls, source, rules=None, accept=''):
        wanted = tuple(section for section, on in ((MOVIES, source.movies), (SERIES, source.series)) if on)
        if rules is None:
            return cls(wanted, accept=accept)
        # A set without corrections has an id too: read with it, the list says that the corrections were taken back.
        return cls(wanted, dict(rules.entries), dict(rules.groups), rules.id, accept)

    def wants(self, kind):
        return (MOVIES if kind == MOVIE else SERIES) in self.sections

    def kind(self, entry):
        """A correction of the entry itself, else one of its groups, else what its address says."""
        if self.entries:
            kind = self.entries.get(locator_key(entry.url))
            if kind:
                return kind
        if self.groups:
            kinds = {self.groups[group] for group in entry.groups if group in self.groups}
            if len(kinds) == 1:
                return kinds.pop()
            if kinds:
                self.undecided += 1
        return entry.kind


_SCOPES = {}


def provider_scope(address):
    """``(scope, provider id)`` of an account's movie or episode address, or ``('', '')``.

    The scope names the server and user, never the password, so that a changed password
    keeps what was watched. The id is the file's name without its ending.
    """
    # Hundreds of thousands in one list: the address is cut by hand, and checked as a whole only if that fails.
    scheme, colon, rest = address.partition('://')
    netloc, slash, path = rest.partition('/')
    if not colon or not slash or not netloc:
        return '', ''
    for mark in '?#':
        if mark in path:
            path = path.split(mark, 1)[0]
    parts = path.split('/')
    if len(parts) != 4 or parts[0] not in ('movie', 'series') or not all(parts) or '?' in netloc or '#' in netloc:
        return '', ''
    user, leaf = parts[1], parts[3]
    stem = leaf.rsplit('.', 1)[0] if '.' in leaf else leaf
    if not stem:
        return '', ''
    account = (scheme.lower(), netloc.lower(), user)
    scope = _SCOPES.get(account)
    if scope is None:
        if len(_SCOPES) > 1000:
            _SCOPES.clear()
        scope = _SCOPES[account] = hashlib.sha256(json.dumps(account).encode()).hexdigest()[:32]
    return scope, stem


def locator_key(address):
    """What a correction of one entry is kept under: the exact address, as a digest."""
    return hashlib.sha256(address.encode()).hexdigest()


def identity_of(kind, address):
    """``(identity, scope)`` of a playlist's movie or episode.

    An account's own number where the address has one, else the whole address. Never a title.
    """
    scope, stem = provider_scope(address)
    if stem:
        return hashlib.sha256(f'{kind}\0id\0{scope}\0{stem}'.encode()).digest(), scope
    return hashlib.sha256(f'{kind}\0at\0{address}'.encode()).digest(), ''


def drop(db):
    """Remove every table of movies and series. Inside the caller's transaction."""
    for table in _ALL:
        db.execute('DROP TABLE IF EXISTS ' + table)


def _create(db):
    for statement in _TABLES:
        db.execute(statement)


def _search_table(db, section):
    """Whether searching it is indexed. A build of SQLite without the index searches line by line."""
    db.execute(f'DROP TABLE IF EXISTS media_search_{section}')
    try:
        db.execute(f"""CREATE VIRTUAL TABLE media_search_{section} USING fts5(
            folded, content='', tokenize='trigram case_sensitive 1')""")
    except sqlite3.OperationalError as error:
        if not any(reason in str(error) for reason in ('no such module', 'no such tokenizer', 'tokenizer constructor')):
            raise
        return False
    return True


class MediaWriter:
    """Stages the sections it is given, inside the caller's write transaction, and publishes them together.

    ``sections`` are replaced as a whole; another section's rows stay as they are.
    """

    def __init__(self, db, sections=SECTIONS, check=lambda: None):
        self.db, self.sections, self._check = db, tuple(sections), check
        _create(db)
        for section in self.sections:
            self._clear(section)
        self._next = (db.execute('SELECT max(id) FROM media_item').fetchone()[0] or 0) + 1
        self._next_group = (db.execute('SELECT max(id) FROM media_group').fetchone()[0] or 0) + 1
        self._items, self._streams, self._members = [], [], []
        self._groups, self._shows = {}, {}
        self._position = {MOVIE: 0, SHOW: 0, EPISODE: 0}
        self.movies = self.shows = self.episodes = self.loose = 0
        db.execute('DROP TABLE IF EXISTS temp.media_stage')
        db.execute('''CREATE TEMP TABLE media_stage(
            n INTEGER PRIMARY KEY, grp INTEGER, item INTEGER, UNIQUE(grp,item))''')

    def _clear(self, section):
        db = self.db
        mine = 'SELECT id FROM media_item WHERE section=?'
        db.execute(f'DELETE FROM media_stream WHERE id IN ({mine})', (section,))
        db.execute('DELETE FROM media_member WHERE grp IN (SELECT id FROM media_group WHERE section=?)', (section,))
        db.execute('DELETE FROM media_group WHERE section=?', (section,))
        db.execute('DELETE FROM media_item WHERE section=?', (section,))
        db.execute('DELETE FROM media_section WHERE kind=?', (section,))
        db.execute(f'DROP TABLE IF EXISTS media_search_{section}')

    def _id(self):
        self._next += 1
        return self._next - 1

    def _join(self, section, item, groups):
        for name in dict.fromkeys(groups):
            group = self._groups.get((section, name))
            if group is None:
                group = self._groups[(section, name)] = self._next_group
                self._next_group += 1
            self._members.append((group, item))

    def _row(self, section, kind, identity, scope, parent, name, title, year, season, episode, art, runtime, extra):
        item = self._id()
        self._position[kind] += 1
        # An episode of a show is found by its own title. Its name only repeats the show's, which is found itself.
        folded = (fold(title) if title else '') if kind == EPISODE and parent else fold(title or name)
        self._items.append((item, section, kind, identity, scope, parent, name, title, folded,
                            year, season, episode, art, runtime, self._position[kind],
                            json.dumps(extra, separators=(',', ':')) if extra else ''))
        if len(self._items) >= 1000:
            self.flush()
        return item

    def movie(self, identity, scope, name, address, headers='', groups=(), year=0, art='', runtime=0, extra=None):
        item = self._row(MOVIES, MOVIE, identity, scope, None, name, '', year or series.year_of(name), None, None,
                         art, runtime, extra)
        self._streams.append((item, address, headers))
        self._join(MOVIES, item, groups)
        self.movies += 1

    def show(self, key, identity, name, groups=(), year=0, art='', extra=None):
        """The row of a show, made the first time ``key`` is seen. Groups add up over its episodes."""
        item = self._shows.get(key)
        if item is None:
            item = self._shows[key] = self._row(SERIES, SHOW, identity, '', None, name, '',
                                                year or series.year_of(name), None, None, art, 0, extra)
            self.shows += 1
        self._join(SERIES, item, groups)
        return item

    def episode(self, identity, scope, show, name, address, headers='', title='', season=None, number=None,
                art='', runtime=0, groups=(), extra=None):
        """``show`` is what ``show()`` returned, or None for an episode that stays by itself."""
        item = self._row(SERIES, EPISODE, identity, scope, LOOSE if show is None else show, name, title, 0,
                         season, number, art, runtime, extra)
        self._streams.append((item, address, headers))
        if show is None:
            self._join(SERIES, item, groups)
            self.loose += 1
        self.episodes += 1

    def add_entry(self, entry, kind, headers=''):
        """A playlist's entry. An episode joins the show its name gives, if it gives one."""
        identity, scope = identity_of(kind, entry.url)
        art = _icon(entry.attrs)
        if kind == MOVIE:
            self.movie(identity, scope, entry.name, entry.url, headers, entry.groups, art=art, runtime=entry.duration)
            return
        read = series.read_episode(entry.name)
        if read is None:
            self.episode(identity, scope, None, entry.name, entry.url, headers, art=art, runtime=entry.duration,
                         groups=entry.groups)
            return
        show = self.show(read.key, hashlib.sha256(f'show\0name\0{read.key}'.encode()).digest(), read.show,
                         entry.groups, art=art)
        self.episode(identity, scope, show, entry.name, entry.url, headers, read.title, read.season, read.episode,
                     art, entry.duration)

    def flush(self):
        db = self.db
        db.executemany('INSERT INTO media_item VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', self._items)
        db.executemany('INSERT INTO media_stream VALUES(?,?,?)', self._streams)
        db.executemany('INSERT OR IGNORE INTO media_stage(grp,item) VALUES(?,?)', self._members)
        self._items, self._streams, self._members = [], [], []

    @property
    def playable(self):
        return self.movies + self.episodes

    def publish(self, revision, live='', account='', rules='', lazy=False):
        """Finish the staged sections under ``revision``. Nothing is visible before the caller commits.

        ``lazy`` says that the episodes of the shows are not listed yet.
        """
        db = self.db
        self.flush()
        for statement in _INDEXES:
            db.execute(statement)
        self._separate_copies()
        db.executemany('INSERT INTO media_group VALUES(?,?,?,0)',
                       [(group, section, name) for (section, name), group in self._groups.items()])
        db.execute('''INSERT INTO media_member
                      SELECT grp, row_number() OVER (PARTITION BY grp ORDER BY n), item FROM temp.media_stage''')
        db.execute('''UPDATE media_group SET size=(SELECT count(*) FROM media_member WHERE grp=media_group.id)
                      WHERE id IN (SELECT DISTINCT grp FROM temp.media_stage)''')
        db.execute('DROP TABLE temp.media_stage')
        now = int(time.time())
        for section in self.sections:
            self._check()
            indexed = _search_table(db, section)
            if indexed:
                db.execute(f'INSERT INTO media_search_{section}(rowid,folded) '
                           "SELECT id,folded FROM media_item WHERE section=? AND folded<>''", (section,))
            items, playable, loose = ((self.movies, self.movies, 0) if section == MOVIES
                                      else (self.shows, self.shows, -1) if lazy
                                      else (self.shows, self.episodes, self.loose))
            db.execute('INSERT INTO media_section VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (section, FORMAT, revision, live, account, items, playable, loose, now, int(indexed), rules))

    def _separate_copies(self):
        """Give entries with one identity each its own, by address and then by order, as channels are."""
        db = self.db
        marks = ','.join('?' * len(self.sections))
        db.execute(f"""CREATE TEMP TABLE media_repeated AS SELECT identity FROM media_item
                       WHERE section IN ({marks}) AND kind<>'show' GROUP BY identity HAVING count(*)>1""", self.sections)
        db.execute("""CREATE TEMP TABLE media_copies AS SELECT i.id,i.identity,s.address
            FROM temp.media_repeated r CROSS JOIN media_item i ON r.identity=i.identity
            CROSS JOIN media_stream s ON i.id=s.id ORDER BY i.identity,s.address,i.id""")
        copies = db.execute('SELECT id,identity,address FROM temp.media_copies ORDER BY rowid')
        previous, occurrence = None, 0
        while True:
            self._check()
            batch = copies.fetchmany(1000)
            if not batch:
                break
            updates = []
            for row, identity, address in batch:
                same = (identity, address)
                occurrence = occurrence + 1 if previous == same else 1
                previous = same
                updates.append((identity + hashlib.sha256(address.encode()).digest() + occurrence.to_bytes(8, 'big'), row))
            db.executemany('UPDATE media_item SET identity=? WHERE id=?', updates)
        db.execute('DROP TABLE temp.media_copies')
        db.execute('DROP TABLE temp.media_repeated')


def new_revision():
    return uuid.uuid4().hex


class MediaReader:
    """Reads the sections through a ``Catalog``, each call in one short snapshot of its own."""

    def __init__(self, catalog):
        self._catalog = catalog
        self.db = catalog.db
        self.source_id = catalog.source_id

    def _has_tables(self):
        return bool(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='media_section'").fetchone())

    def _rows(self):
        """The saved sections that belong to what the source is now, by kind."""
        if not self._has_tables():
            return {}
        info = self._catalog.info()
        live = info[0] if info else ''
        found = {}
        for kind, version, revision, of_live, account, items, playable, loose, refreshed, indexed, rules in \
                self.db.execute('SELECT * FROM media_section'):
            # A playlist's sections came with one channel list. An account's are its own.
            current = of_live == live if of_live else account == self._catalog.provider and bool(account)
            if version == FORMAT and current:
                found[kind] = (revision, items, playable, loose, refreshed, indexed, rules)
        return found

    def summary(self, wanted=SECTIONS, supported=True):
        """``wanted`` are the sections the user has not turned off."""
        with self._catalog._transaction(lambda: False):
            rows = self._rows()
            stale = self._has_tables() and {row[0] for row in self.db.execute('SELECT kind FROM media_section')}

        def section(kind):
            if not supported:
                return Section(UNSUPPORTED)
            if kind not in wanted:
                return Section(OFF)
            row = rows.get(kind)
            if row is None:
                return Section(STALE if stale and kind in stale else NEVER)
            revision, items, playable, loose, refreshed, _indexed, _rules = row
            return Section(READY if playable else EMPTY, revision, items, playable, max(loose, 0), refreshed, loose < 0)

        return MediaSummary(section(MOVIES), section(SERIES))

    def rules(self):
        """The id of the corrections the saved sections were read with, or ''."""
        with self._catalog._transaction(lambda: False):
            return next((row[6] for row in self._rows().values() if row[6]), '')

    def _section(self, section, revision):
        from .iptv_catalog import StaleCatalog

        row = self._rows().get(section)
        if row is None or row[0] != revision:
            raise StaleCatalog('Playlist changed. Reload the list.')
        return row

    def _item(self, section, revision, kind, identity, scope, name, title, year, season, episode, art, runtime,
              parent, hit=None):
        show = ''
        if kind == EPISODE and parent:
            row = self.db.execute('SELECT identity FROM media_item WHERE id=?', (parent,)).fetchone()
            show = row[0].hex() if row else ''
        return MediaItem(self.source_id, section, revision, kind, identity.hex(), scope, name, title, year, season,
                         episode, art, runtime, show, hit.hex() if hit else '')

    def groups(self, section, revision):
        """``(id, name, how many)`` of each category of a section."""
        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            return self.db.execute('SELECT id,name,size FROM media_group WHERE section=? AND size>0 ORDER BY id',
                                   (section,)).fetchall()

    def page(self, section, revision, after=0, group=None, text='', cancelled=lambda: False):
        """``(cursor, item)`` pairs after ``after``: movies, or shows and then episodes without one.

        Without a search or a group the cursor is the position in the list, so any page is found at once.
        """
        with self._catalog._transaction(cancelled):
            indexed = self._section(section, revision)[5]
            query = fold(text.replace('\x00', ''))
            top = MOVIE if section == MOVIES else SHOW
            if section == SERIES and query:
                rows = self._found_shows(revision, query, group, after, indexed)
                return [(cursor, self._item(section, revision, *row, hit=None if own else hit))
                        for cursor, hit, own, *row in rows]
            params = []
            if group is not None:
                sql = f'''SELECT m.rank,{_FIELDS} FROM media_member m CROSS JOIN media_item i ON i.id=m.item
                          WHERE m.grp=? AND m.rank>?'''
                params += [group, after]
                order = 'm.rank'
                if query:
                    sql += ' AND instr(i.folded,?)'
                    params.append(query)
            elif query and indexed and len(query) >= 3:
                sql = f'''SELECT i.position,{_FIELDS} FROM media_search_{section} s
                          CROSS JOIN media_item i ON i.id=s.rowid
                          WHERE media_search_{section} MATCH ? AND i.position>?'''
                params += ['"' + query.replace('"', '""') + '"', after]
                order = 's.rowid'
            else:
                sql = f'SELECT i.position,{_FIELDS} FROM media_item i WHERE i.section=? AND i.kind=? AND i.position>?'
                params += [section, top, after]
                order = 'i.position'
                if query:
                    sql += ' AND instr(i.folded,?)'
                    params.append(query)
            rows = self.db.execute(sql + f' ORDER BY {order} LIMIT {PAGE_SIZE}', params).fetchall()
            return [(cursor, self._item(section, revision, *row)) for cursor, *row in rows]

    def _found_shows(self, revision, query, group, after, indexed):
        """One row for each show whose name, or an episode of which, has the text; then lone episodes."""
        params = []
        if indexed and len(query) >= 3:
            found = 'SELECT rowid AS id FROM media_search_series WHERE media_search_series MATCH ?'
            params.append('"' + query.replace('"', '""') + '"')
        else:
            found = "SELECT id FROM media_item WHERE section='series' AND folded<>'' AND instr(folded,?)"
            params.append(query)
        # An episode stands for its show; a show or a lone episode for itself.
        inner = f'''SELECT i.id AS top,
                           CASE WHEN i.kind='show' THEN i.position ELSE i.position+{_AFTER_SHOWS} END AS place,
                           min(CASE WHEN f.id<>i.id THEN f.id END) AS hit, max(f.id=i.id) AS own
                    FROM ({found}) h CROSS JOIN media_item f ON f.id=h.id
                    CROSS JOIN media_item i
                      ON i.id=CASE WHEN f.kind='episode' AND f.parent>0 THEN f.parent ELSE f.id END'''
        if group is not None:
            inner += ' CROSS JOIN media_member m ON m.grp=? AND m.item=i.id'
            params.append(group)
        inner += f' GROUP BY i.id HAVING place>? ORDER BY place LIMIT {PAGE_SIZE}'
        params.append(after)
        sql = f'''SELECT g.place, (SELECT identity FROM media_item WHERE id=g.hit), g.own, {_FIELDS}
                  FROM ({inner}) g CROSS JOIN media_item i ON i.id=g.top ORDER BY g.place'''
        return self.db.execute(sql, params).fetchall()

    def seasons(self, section, revision, show):
        """``(season, episodes)`` of a show by its key: numbered seasons, then 0 for specials, then None for the rest."""
        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            parent = self._parent(show)
            if parent is None:
                return []
            rows = self.db.execute('SELECT season,count(*) FROM media_item WHERE parent=? GROUP BY season',
                                   (parent,)).fetchall()
        return sorted(rows, key=lambda row: (row[0] is None, row[0] == 0, row[0] or 0))

    def _parent(self, show):
        if not show:
            return LOOSE
        try:
            row = self.db.execute("SELECT id FROM media_item WHERE identity=? AND kind='show'",
                                  (bytes.fromhex(show),)).fetchone()
        except ValueError:
            return None
        return row[0] if row else None

    def episodes(self, section, revision, show, season=None, after=0, cancelled=lambda: False):
        """``(cursor, episode)`` pairs of one season in order of number, or of ``show=''``: those without a show."""
        with self._catalog._transaction(cancelled):
            self._section(section, revision)
            parent = self._parent(show)
            if parent is None:
                return []
            rows = self.db.execute(
                f'''SELECT {_FIELDS} FROM media_item i WHERE i.parent=? AND i.season IS ?
                    ORDER BY i.episode IS NULL, i.episode, i.position LIMIT {PAGE_SIZE} OFFSET ?''',
                (parent, season, after)).fetchall()
            return [(after + number, self._item(section, revision, *row)) for number, row in enumerate(rows, 1)]

    def item(self, section, revision, key):
        """One item by its key in the list of now, or None."""
        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            try:
                row = self.db.execute(f'SELECT {_FIELDS} FROM media_item i WHERE i.identity=? AND i.section=?',
                                      (bytes.fromhex(key), section)).fetchone()
            except ValueError:
                return None
            return self._item(section, revision, *row) if row else None

    def details(self, section, revision, key):
        """What else the provider said of an item, by name: a plot, a genre. Empty where it said nothing."""
        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            try:
                row = self.db.execute('SELECT extra FROM media_item WHERE identity=? AND section=?',
                                      (bytes.fromhex(key), section)).fetchone()
            except ValueError:
                row = None
        said = json.loads(row[0]) if row and row[0] else {}
        # The provider's own number of a title is nobody else's business.
        return {name: value for name, value in said.items() if name != 'id'}

    def after(self, section, revision, key):
        """The episode that follows ``key`` in its show, or None when that is not certain.

        Certain means: this episode and the next number are each listed once, in a season that is known.
        """
        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            try:
                row = self.db.execute("""SELECT parent,season,episode FROM media_item
                                         WHERE identity=? AND kind='episode'""", (bytes.fromhex(key),)).fetchone()
            except ValueError:
                return None
            if not row or not row[0] or row[1] is None or row[2] is None:
                return None
            parent, season, number = row
            count = 'SELECT count(*) FROM media_item WHERE parent=? AND season IS ? AND episode IS ?'
            if self.db.execute(count, (parent, season, number)).fetchone()[0] != 1:
                return None
            target = (season, number + 1)
            if self.db.execute(count, (parent, *target)).fetchone()[0] == 0:
                # The first of the next season follows the last of this one, if this one has no gap at its end.
                later = self.db.execute("""SELECT 1 FROM media_item WHERE parent=? AND season IS ?
                                           AND (episode IS NULL OR episode>?)""", (parent, season, number)).fetchone()
                first = self.db.execute('SELECT min(episode) FROM media_item WHERE parent=? AND season IS ?',
                                        (parent, season + 1)).fetchone()[0]
                if later or season == 0 or first != 1:
                    return None
                target = (season + 1, 1)
            if self.db.execute(count, (parent, *target)).fetchone()[0] != 1:
                return None
            found = self.db.execute(f'SELECT {_FIELDS} FROM media_item i WHERE i.parent=? AND i.season IS ? '
                                    'AND i.episode IS ?', (parent, *target)).fetchone()
            return self._item(section, revision, *found)

    def stream(self, section, revision, key):
        """``(address, headers)`` of a movie or episode as saved. The caller knows what an account's address means."""
        from .iptv_catalog import StaleCatalog

        with self._catalog._transaction(lambda: False):
            self._section(section, revision)
            try:
                row = self.db.execute("""SELECT s.address,s.headers FROM media_item i JOIN media_stream s USING(id)
                                         WHERE i.identity=? AND i.section=?""", (bytes.fromhex(key), section)).fetchone()
            except ValueError:
                row = None
            if not row:
                raise StaleCatalog('This title has been removed.')
            return row[0], json.loads(row[1]) if row[1] else {}
