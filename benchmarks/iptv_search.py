"""Compare SQLite search layouts in isolation on identical live channel names.

Run python -m benchmarks.iptv_search 60000. No network, app startup or third-party
dependencies. The document layout approximates IPTVnator cb9293dd8's indexed
path, excluding playlist joins, visibility and ranking. It is a control, not
an end-to-end measurement of IPTVnator.
"""

import json
import random
import sqlite3
import sys
from contextlib import closing
from tempfile import TemporaryDirectory

from .iptv_catalog import Catalog, PlaylistSource, entries, measure


def compare(root, count):
    source = PlaylistSource('Benchmark', 'sample', 'direct')
    with closing(Catalog(root, source)) as db:
        rev = db.replace(entries(count))
        if not db.info()[2]:
            raise RuntimeError('This comparison requires FTS5 with trigram support.')
        control = root + '/documents.sqlite3'
        with closing(sqlite3.connect(control)) as docs:
            docs.execute("""CREATE VIRTUAL TABLE documents USING fts5(
                name, alias, category, payload UNINDEXED, tokenize='trigram')""")
            docs.executemany('INSERT INTO documents VALUES(?,?,?,?)',
                             ((e.name.casefold(), '', e.groups[0].casefold(), json.dumps(vars(e), ensure_ascii=False))
                              for e in entries(count)))
            docs.commit()
            rng = random.Random(42)
            probes = [f'{rng.randrange(count):07d}' for _ in range(100)]

            def document(term):
                return [json.loads(row[0])['name'] for row in docs.execute(
                    'SELECT payload FROM documents WHERE documents MATCH ? ORDER BY rowid LIMIT 100',
                    ('"' + term + '"',))]

            def native(term):
                return [channel.name for _, channel in db.page(rev, text=term)]

            for label, terms in [('unique', probes), ('common', ['news', 'sport', 'ورزش'] * 34)]:
                for term in set(terms):
                    assert native(term) == document(term)
                print(f'{label} probes, {count:,} entries')
                measure('document FTS', document, terms)
                measure('catalog FTS', native, terms)


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        compare(directory, int(sys.argv[1]) if len(sys.argv) > 1 else 60000)
