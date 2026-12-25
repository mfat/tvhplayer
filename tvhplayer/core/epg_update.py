"""Read guides into the ``Epg`` file and find stations for channels. No Qt imports.

It runs in a process of its own. Everything slow, downloads and reading XMLTV,
is done before the file is locked, into tables only this process sees.

A source's own guide comes first. A channel it says nothing about takes a free
guide from the internet, and a channel whose guide ends within days goes on
with another. They are found by country: no channel is ever looked up there.
"""

import os
import time
import uuid
from contextlib import closing

from .epg import (
    FAILED_SECONDS, GUIDE_SECONDS, KEEP_AFTER, KEEP_BEFORE, connect, feed_key, full_key, station_key, tidy,
)
from .errors import PlaylistError
from .guide_feeds import (
    GuideCache, GuideError, GuideSource, _elements, build_index, open_guide, parse_time, wanted_programmes,
)
from .guide_match import GuideIndex, ServerChannel, assign
from .guide_policy import GuideLog, GuidePolicy, remove_leftovers
from .guide_update import GuideSearch, refresh_sources, search_guides
from .iptv_catalog import fold

# A programme without an end lasts until the next one, but no longer than this.
LONGEST = 4 * 3600
# A guide that ends sooner than this is carried on with another, which has to go on for so much longer.
EXTEND_WITHIN = 3 * 24 * 3600
EXTEND_BY = 3600
# How long a country without other guides is not looked at again.
SEARCH_SECONDS = 7 * 24 * 3600
# Before 26 December 2026 the guides of smaller countries were turned down: those are looked at again.
SEARCHED_SINCE = 1798236759
# Channels the countries and guides are chosen by.
SAMPLE = 20000
NO_PROGRAMMES = 'The guide has no programmes for the coming days.'
STOPPED = 'Stopped.'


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


class _Fresh:
    """Stations and programmes just read, in temporary tables until they are published."""

    def __init__(self, db, now, cancelled, progress):
        self.db, self.now, self._cancelled, self._progress = db, now, cancelled, progress
        self._numbers, self._names, self._rows, self._count = {}, {}, [], 0
        db.execute('PRAGMA temp_store=FILE')
        db.execute('CREATE TEMP TABLE fresh_station(id INTEGER PRIMARY KEY, key TEXT, feed TEXT, name TEXT, last INTEGER)')
        db.execute('''CREATE TEMP TABLE fresh(id INTEGER PRIMARY KEY, station INTEGER, start INTEGER, stop INTEGER,
                                              title TEXT, subtitle TEXT, description TEXT)''')

    # ``feed`` is the key of the guide that is read.

    def station(self, feed, guide_id, name=''):
        key = f'{feed}|{station_key(guide_id)}'
        if key not in self._numbers:
            self._numbers[key] = len(self._numbers) + 1
            self._names[key] = name or guide_id
        elif name and self._names[key] == guide_id:
            self._names[key] = name
        return self._numbers[key]

    def programme(self, station, element):
        row = _programme(element, self.now)
        if row is None:
            return
        self._rows.append((station, *row))
        if len(self._rows) == 1000:
            self._write()
            if self._cancelled():
                raise PlaylistError(STOPPED)
            self._progress(self._count)

    def _write(self):
        self.db.executemany('INSERT INTO temp.fresh(station,start,stop,title,subtitle,description) VALUES(?,?,?,?,?,?)',
                            self._rows)
        self._count += len(self._rows)
        self._rows.clear()

    def read_all(self, path, feed):
        """A whole guide file."""
        with open_guide(path) as handle:
            for number, element in enumerate(_elements(handle)):
                if not number % 1000 and self._cancelled():
                    raise PlaylistError(STOPPED)
                guide_id = (element.get('id' if element.tag == 'channel' else 'channel') or '').strip()
                if not guide_id:
                    continue
                if element.tag == 'channel':
                    self.station(feed, guide_id, _text(element, 'display-name'))
                else:
                    self.programme(self.station(feed, guide_id), element)

    def read_some(self, path, feed, names):
        """The stations in ``names``, ``{guide id: name}``, of a large file."""
        for element in wanted_programmes(path, names, self._cancelled):
            guide_id = element.get('channel')
            self.programme(self.station(feed, guide_id, names[guide_id]), element)

    def settle(self, feed):
        """End what has no end and drop copies. Returns ``{guide id: when its programmes end}`` for a guide."""
        self._write()
        db, prefix = self.db, feed + '|'
        db.executemany('INSERT OR REPLACE INTO temp.fresh_station VALUES(?,?,?,?,0)', (
            (number, key, key[:12], self._names[key]) for key, number in self._numbers.items()))
        db.execute('CREATE INDEX IF NOT EXISTS temp.fresh_time ON fresh(station,start)')
        # A guide put together from several has some programmes twice.
        db.execute('DELETE FROM temp.fresh WHERE id NOT IN (SELECT min(id) FROM temp.fresh GROUP BY station,start)')
        db.execute("""UPDATE temp.fresh SET stop=min(start+?, coalesce(
            (SELECT min(n.start) FROM temp.fresh n WHERE n.station=fresh.station AND n.start>fresh.start),
            start+?)) WHERE stop IS NULL""", (LONGEST, LONGEST))
        # Guides name many channels they have nothing on.
        db.execute("""UPDATE temp.fresh_station SET last=coalesce(
            (SELECT max(stop) FROM temp.fresh p WHERE p.station=fresh_station.id),0)""")
        return {key[13:]: last for key, last in db.execute(
            'SELECT key,last FROM temp.fresh_station WHERE last AND substr(key,1,13)=?', (prefix,))}

    def publish(self):
        """Into the file, in the caller's transaction."""
        db = self.db
        rows = db.execute('SELECT key,feed,name,last FROM temp.fresh_station WHERE last').fetchall()
        db.executemany('INSERT OR IGNORE INTO station(key,feed,name,folded,last) VALUES(?,?,?,?,?)',
                       ((key, feed, name, fold(name), last) for key, feed, name, last in rows))
        db.execute("""INSERT INTO programme(station,start,stop,title,subtitle,description)
                      SELECT s.id,p.start,p.stop,p.title,p.subtitle,p.description FROM temp.fresh_station f
                      CROSS JOIN station s ON s.key=f.key CROSS JOIN temp.fresh p ON p.station=f.id
                      ORDER BY s.id,p.start""")


class _Online:
    """The free guides for the channels of a source."""

    def __init__(self, db, source, options, now, own, cancelled, progress=lambda _state: None, log=lambda _text: None):
        self.cache = GuideCache(options['cache'])
        self._progress, self._log = progress, log
        # Its address, when the user asked for one guide to be read again.
        self._renew = options.get('renew') or ''
        policy = options.get('policy') or GuidePolicy()
        freed = remove_leftovers(options['cache'])
        if freed:
            log(f'Deleted {freed / 1e6:,.0f} MB of unfinished downloads')
        self.sources, self.searched = [], {}
        # (channel, rank, station key, minutes later)
        self.bindings = []
        self.index = GuideIndex()
        self._now, self._own, self._cancelled = now, own, cancelled
        self._others = {}
        channels = options['channels']
        sample = []
        for batch in channels.lists():
            sample += [self._channel(item) for item in batch if self._own_end(item) <= now]
            if len(sample) >= SAMPLE:
                break
        # Guides found for one source are there for all.
        self.sources = [GuideSource(location, 'shared', name=name) for location, name in
                        db.execute('SELECT location,name FROM feed WHERE online ORDER BY location') if policy.allows(location)]
        self._refresh(self.sources)
        recent = {code: when for code, when in db.execute(
            'SELECT code,searched FROM country WHERE source=?', (source,)) if 0 <= now - when < SEARCH_SECONDS
                  and (when >= SEARCHED_SINCE or now < SEARCHED_SINCE)}
        self.index = build_index(self.cache, self.sources)
        found, searched = search_guides(
            self.cache, {'url': 'shared'}, self.sources, sample, assign(sample, self.index, {}), {},
            GuideSearch(tuple(recent), policy.removed, policy.services, policy.countries),
            lambda text: progress((text, 0, 0)), cancelled, log=log)
        self.searched = {**recent, **dict.fromkeys(searched, int(now))}
        if found:
            self._refresh(found)
            self.sources += found
            self.index = build_index(self.cache, self.sources)
        progress(('Matching channels…', 0, 0))
        for batch in channels.lists():
            if cancelled():
                raise PlaylistError(STOPPED)
            self._bind(batch)

    def _own_end(self, item):
        return self._own.get(station_key(item[2]), 0)

    @staticmethod
    def _channel(item):
        key, name, _own_id, public_id, group = item
        return ServerChannel(key.hex(), name, groups=(group,) if group else (), epg_ids=(public_id,) if public_id else ())

    def _bind(self, batch):
        ends = {item[0].hex(): self._own_end(item) for item in batch}
        channels = [self._channel(item) for item in batch]
        used = {}
        for key, match in assign([item for item in channels if ends[item.uuid] <= self._now], self.index, {}).items():
            if match.channel.programmes:
                self._add(key, 0, match)
                ends[key], used[key] = match.channel.last_stop + 60 * match.shift, match.channel.source
        # Channels by the online guide they have, since another has to go on after it.
        short = {}
        for item in channels:
            if self._now < ends[item.uuid] < self._now + EXTEND_WITHIN:
                short.setdefault(used.get(item.uuid), []).append(item)
        for location, group in short.items():
            for key, match in assign(group, self._without(location), {}).items():
                if match.channel.last_stop + 60 * match.shift >= ends[key] + EXTEND_BY:
                    self._add(key, 1, match)

    def _add(self, key, rank, match):
        self.bindings.append((bytes.fromhex(key), rank, full_key(match.channel.source, match.channel.id), match.shift))

    def _without(self, location):
        if location is None:
            return self.index
        if location not in self._others:
            self._others[location] = GuideIndex([item for item in self.index.channels if item.source != location],
                                                [item for item in self.index.order if item != location])
        return self._others[location]

    def _refresh(self, sources):
        """Download what is old. The built-in server uses the same copies, so its downloads count too."""
        for source in sources:
            source.updated = 0 if source.location == self._renew else self.version(source.location)
        doing = ['']

        def status(text):
            doing[0] = text
            self._progress((text, 0, 0))

        failed = refresh_sources(self.cache, sources, status=status, cancelled=self._cancelled, now=self._now,
                                 progress=lambda done, total: self._progress((doing[0], done, total)))
        for name, problem in failed.items():
            self._log(f'{name}: {problem}')

    def version(self, location):
        try:
            return os.path.getmtime(self.cache.file(location))
        except OSError:
            return 0


def update_source(path, job, cancelled, progress):
    """Bring one source's guide up to date. ``job`` is made by ``SourceGuide.refresh``."""
    source, location, now, problem = job['source'], job['location'], job['now'], job['problem']
    options, own = job['online'], job['own']
    log = GuideLog(job.get('log', ''))
    log.begin()
    began = time.monotonic()
    log(f"Update of the guide for {job.get('name') or 'a playlist'}")
    if problem:
        log(f"The provider's guide: {problem}")
    elif not location:
        log('The provider names no guide')
    with closing(connect(path)) as db:
        fresh = _Fresh(db, now, cancelled, lambda count: progress(('Reading programs…', 0, 0)))
        ends = {}
        if job['download']:
            try:
                fresh.read_all(job['download'], own)
                ends = fresh.settle(own)
            except GuideError as error:
                if cancelled():
                    raise PlaylistError(STOPPED) from error
                problem = str(error)
                # Half a guide is none.
                db.execute('DROP TABLE temp.fresh')
                db.execute('DROP TABLE temp.fresh_station')
                fresh = _Fresh(db, now, cancelled, lambda count: progress(('Reading programs…', 0, 0)))
                log(f"The provider's guide: {problem}")
        read = bool(ends)
        if job['download']:
            log(f"The provider's guide has programs for {len(ends):,} channels")
        if not read:
            if options is None:
                raise PlaylistError(problem or NO_PROGRAMMES)
            # What it said last time still holds for as long as it goes.
            ends = {key[13:]: last for key, last in db.execute(
                'SELECT key,last FROM station WHERE feed=? AND last>?', (own, now))} if own else {}
        online = _Online(db, source, options, now, ends, cancelled, progress, log) if options is not None else None
        picked = [key for key in options['assigned'] if '|' in key] if options is not None else []
        versions, renewed = {}, []
        if online is not None:
            renewed = _read_online(db, source, online, picked, fresh, versions)
        fresh.settle(own)
        if cancelled():
            raise PlaylistError(STOPPED)
        db.execute('BEGIN IMMEDIATE')
        try:
            for table in ('binding', 'chosen', 'country'):
                db.execute(f'DELETE FROM {table} WHERE source=?', (source,))
            if own:
                db.execute("INSERT OR IGNORE INTO feed VALUES(?,?,'',0,0)", (own, location))
            for key in [own] * read + renewed:
                db.execute('DELETE FROM programme WHERE station IN (SELECT id FROM station WHERE feed=?)', (key,))
                db.execute('DELETE FROM station WHERE feed=?', (key,))
            fresh.publish()
            if online is not None:
                db.executemany('INSERT INTO binding VALUES(?,?,?,?,?)', ((source, *item) for item in online.bindings))
                db.executemany('INSERT OR IGNORE INTO chosen VALUES(?,?)', ((source, key) for key in picked))
                db.executemany('INSERT INTO country VALUES(?,?,?)', (
                    (source, code, when) for code, when in online.searched.items()))
                db.executemany('INSERT OR REPLACE INTO feed VALUES(?,?,?,?,1)', (
                    (feed_key(item.location), item.location, item.name, versions[item.location])
                    for item in online.sources if item.location in versions))
                db.executemany('DELETE FROM offer WHERE feed=?', ((key,) for key in renewed))
                db.executemany('INSERT OR IGNORE INTO offer VALUES(?,?,?,?,?)', (
                    (full_key(item.source, item.id), feed_key(item.source), item.id, item.name, fold(item.name))
                    for item in online.index.channels if item.programmes))
            db.execute('INSERT OR REPLACE INTO source VALUES(?,?,?,?,?)', (
                source, own, location, uuid.uuid4().hex, now - (GUIDE_SECONDS - FAILED_SECONDS if problem else 0)))
            tidy(db)
            db.execute('COMMIT')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
        if online is not None:
            log(f'{len({item[0] for item in online.bindings}):,} channels have an online guide, from {len(online.sources)} guides')
        log(f'Finished in {time.monotonic() - began:.0f} s')


def _read_online(db, source, online, picked, fresh, versions):
    """Read the stations that any source needs and are not here from this download. Returns the feeds read whole."""
    needed = {station for _channel, _rank, station, _shift in online.bindings} | set(picked)
    needed.update(key for key, in db.execute(
        'SELECT station FROM binding WHERE source<>? UNION SELECT station FROM chosen WHERE source<>?', (source, source)))
    here = {key for key, in db.execute('SELECT s.key FROM station s JOIN feed f ON f.key=s.feed WHERE f.online')}
    stored = dict(db.execute('SELECT location,version FROM feed WHERE online'))
    by_feed = {}
    for item in online.index.channels:
        if item.programmes and full_key(item.source, item.id) in needed:
            by_feed.setdefault(item.source, {})[item.id] = item.name
    renewed = []
    for item in online.sources:
        version = online.version(item.location)
        if not version:
            continue
        names = by_feed.get(item.location, {})
        if stored.get(item.location) == version:
            names = {ident: name for ident, name in names.items() if full_key(item.location, ident) not in here}
        else:
            renewed.append(feed_key(item.location))
        versions[item.location] = version
        if names:
            fresh.read_some(online.cache.file(item.location), feed_key(item.location), names)
    return renewed


def add_station(path, source, key, cache, now, cancelled, progress):
    """Add one station of an online guide that nothing took so far."""
    with closing(connect(path)) as db:
        found = db.execute('SELECT f.location,o.id,o.name FROM offer o JOIN feed f ON f.key=o.feed WHERE o.key=?',
                           (key,)).fetchone()
        if found is None:
            return
        location, ident, name = found
        fresh = _Fresh(db, now, cancelled, progress)
        if not db.execute('SELECT 1 FROM station WHERE key=?', (key,)).fetchone():
            try:
                fresh.read_some(GuideCache(cache).file(location), feed_key(location), {ident: name})
            except (OSError, GuideError) as error:
                raise PlaylistError(NO_PROGRAMMES) from error
        fresh.settle(feed_key(location))
        db.execute('BEGIN IMMEDIATE')
        try:
            if not db.execute('SELECT 1 FROM station WHERE key=?', (key,)).fetchone():
                fresh.publish()
            db.execute('INSERT OR IGNORE INTO chosen VALUES(?,?)', (source, key))
            db.execute('COMMIT')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
