"""What a correction of a playlist would change, before it is applied. No Qt imports.

A correction says that one entry, or every entry of a group, is a channel, a movie or an
episode whatever its address says (``media_state.Rules``). It comes into use when the
playlist is read again with it. This module looks at the saved list and says how many
entries a correction touches, names a few, and counts the user's own choices among them:
a favorite or a planned recording of a channel that stops being one waits for the user,
as one of a channel that left the playlist does, and is never moved to something else.
"""

from dataclasses import dataclass

from .media_catalog import MOVIES, SERIES, locator_key

# How many titles are named.
NAMED = 5


@dataclass(frozen=True)
class Affected:
    """What is in a group now. ``titles`` are the first few, channels first."""

    channels: int = 0
    movies: int = 0
    shows: int = 0
    # Episodes without a show.
    episodes: int = 0
    titles: tuple = ()
    # Of the channels: how many are favorites, and how many have a recording planned.
    favorites: int = 0
    recordings: int = 0

    @property
    def any(self):
        return bool(self.channels or self.movies or self.shows or self.episodes)


def affected_by_group(catalog, revision, name, favorites=(), recorded=()):
    """An ``Affected`` for the group ``name`` of the list saved as ``revision``.

    ``favorites`` and ``recorded`` are the keys of the user's favorite channels and of those
    with a planned recording, as hex text without the source.
    """
    db = catalog.db
    with catalog._transaction(lambda: False):
        catalog._revision(revision)
        titles, channels, own = [], 0, {'favorites': 0, 'recordings': 0}
        row = db.execute('SELECT id,size FROM category WHERE name=?', (name,)).fetchone()
        if row:
            category, channels = row
            titles += [title for (title,) in db.execute(
                '''SELECT c.name FROM member m CROSS JOIN channel c ON c.id=m.channel
                   WHERE m.category=? ORDER BY m.rank LIMIT ?''', (category, NAMED))]
            for kind, keys in (('favorites', favorites), ('recordings', recorded)):
                for key in set(keys):
                    try:
                        identity = bytes.fromhex(key)
                    except ValueError:
                        continue
                    own[kind] += bool(db.execute(
                        '''SELECT 1 FROM channel c WHERE c.identity=? AND EXISTS(
                               SELECT 1 FROM member m WHERE m.category=? AND m.channel=c.id)''',
                        (identity, category)).fetchone())
        counts = {'movie': 0, 'show': 0, 'episode': 0}
        if catalog.media._rows():
            for section in (MOVIES, SERIES):
                group = db.execute('SELECT id FROM media_group WHERE section=? AND name=?', (section, name)).fetchone()
                if not group:
                    continue
                for kind, count in db.execute('''SELECT i.kind,count(*) FROM media_member m CROSS JOIN media_item i
                                                 ON i.id=m.item WHERE m.grp=? GROUP BY i.kind''', group):
                    counts[kind] += count
                if len(titles) < NAMED:
                    titles += [title for (title,) in db.execute(
                        '''SELECT i.name FROM media_member m CROSS JOIN media_item i ON i.id=m.item
                           WHERE m.grp=? ORDER BY m.rank LIMIT ?''', (*group, NAMED - len(titles)))]
    return Affected(channels, counts['movie'], counts['show'], counts['episode'], tuple(titles),
                    own['favorites'], own['recordings'])


def entry_rule_key(catalog, revision, key, section=None):
    """What a correction of one entry is kept under, or '' when the entry is gone.

    ``key`` is a channel's key as hex without the source, or with ``section`` that of a movie or an episode.
    """
    db = catalog.db
    with catalog._transaction(lambda: False):
        try:
            identity = bytes.fromhex(key)
        except ValueError:
            return ''
        if section is None:
            catalog._revision(revision)
            row = db.execute('SELECT s.address FROM channel c JOIN stream s USING(id) WHERE c.identity=?',
                             (identity,)).fetchone()
        else:
            catalog.media._section(section, revision)
            row = db.execute('''SELECT s.address FROM media_item i JOIN media_stream s USING(id)
                                WHERE i.identity=? AND i.section=?''', (identity, section)).fetchone()
    return locator_key(row[0]) if row else ''
