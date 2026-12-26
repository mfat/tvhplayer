"""Run with python -m benchmarks.iptv_catalog [sizes...]. Synthetic data only."""

import random
import sys
import time
from contextlib import closing
from statistics import median
from tempfile import TemporaryDirectory

from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource


def entries(count):
    for i in range(count):
        yield PlaylistEntry(f'News {i:07d} — ورزش' if i % 7 else f'Sport {i:07d}',
                            f'https://example.invalid/live/{i}?token=sample',
                            groups=[f'Group {i % 1024}', f'Region {i % 13}'],
                            attrs={'tvg-id': str(i if i % 503 else 0), 'tvg-chno': str(i + 1)})


def measure(label, fn, samples):
    times = []
    for value in samples:
        start = time.perf_counter()
        fn(value)
        times.append((time.perf_counter() - start) * 1000)
    print(f'  {label:24} median {median(times):8.2f} p95 {sorted(times)[int(.95*len(times))]:8.2f} ms')


def benchmark(directory, count):
    source = PlaylistSource('Bench', 'test.m3u', 'direct')
    start = time.perf_counter()
    with closing(Catalog(directory, source)) as catalog:
        revision = catalog.replace(entries(count))
        indexed = catalog.info()[2]
    print(f'{count:,} channels, FTS={indexed}, import {time.perf_counter()-start:.2f}s, '
          f'{catalog.path.stat().st_size / 2**20:.1f} MiB')
    rng = random.Random(42)

    def reopen(_):
        with closing(Catalog(directory, source)) as db:
            assert len(db.page(db.info()[0])) == 100

    measure('reopen + first page', reopen, range(30))
    with closing(Catalog(directory, source)) as db:
        measure('random 100', lambda n: db.page(revision, n), [rng.randrange(count-100) for _ in range(100)])
        measure('sparse group', lambda g: db.page(revision, group=g), range(1, 101))
        measure('common first 100', lambda q: db.page(revision, text=q), ['NEWS', 'ورزش', 'sport'] * 20)
        samples = [f'{rng.randrange(count):07d}' for _ in range(25)]
        measure('selective search', lambda q: db.page(revision, text=q), samples)
        # An algorithm comparison with a resident list, not another app's runtime.
        names = [row.name for row in entries(count)]
        measure('resident name scan', lambda q: [n for n in names if q in n.lower()], samples)


if __name__ == '__main__':
    for size in map(int, sys.argv[1:] or (60000, 400000, 1000000)):
        with TemporaryDirectory() as directory:
            benchmark(directory, size)
