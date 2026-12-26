"""A large XMLTV guide beside a large list. Run python -m benchmarks.epg [channels] [stations]."""

import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tvhplayer.core.epg import Epg
from tvhplayer.core.iptv_catalog import Catalog
from tvhplayer.core.library import Library
from tvhplayer.core.playlist import PlaylistEntry
from tvhplayer.core.playlist_source import PlaylistSource


def timed(label, work, runs=20):
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        result = work()
        samples.append(1000 * (time.perf_counter() - start))
    print(f'  {label}: median {sorted(samples)[runs // 2]:.1f} ms, worst {max(samples):.1f} ms')
    return result


if __name__ == '__main__':
    channels = int(sys.argv[1]) if len(sys.argv) > 1 else 400_000
    stations = int(sys.argv[2]) if len(sys.argv) > 2 else 4_000
    now = int(time.time()) // 3600 * 3600
    with TemporaryDirectory() as root:
        source = PlaylistSource('S', 'x.m3u', 'direct')
        xml = Path(root) / 'guide.xml'
        with xml.open('w') as out:
            out.write('<tv>')
            for station in range(stations):
                for slot in range(100):
                    start, stop = (time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(now + (slot + n) * 3600))
                                   for n in (0, 1))
                    out.write(f'<programme channel="id{station}" start="{start}" stop="{stop}"><title>Show {slot}'
                              f'</title><desc>{"words " * 20}</desc></programme>')
            out.write('</tv>')
        with closing(Catalog(root, source)) as db:
            revision = db.replace(PlaylistEntry(f'TV {n}', f'https://t.invalid/{n}', groups=[f'G{n % 500}'],
                                                attrs={'tvg-id': f'ID{n}' if n % 7 else ''}) for n in range(channels))
            page = [channel for _, channel in db.page(revision, after=1000)]
        library = Library(Path(root) / 'library.sqlite3')
        for channel in page[:50]:
            library.set_favorite(source.state_id, channel, True, lambda: closing(Catalog(root, source)))
        print(f'{channels:,} channels, {stations * 100:,} programmes, {xml.stat().st_size / 2 ** 20:.0f} MiB of XML')
        guide = Epg(Path(root) / 'epg.sqlite3').source(source.state_id)
        start = time.perf_counter()
        guide.refresh(str(xml))
        print(f'  import {time.perf_counter() - start:.1f} s, {guide.epg.path.stat().st_size / 2 ** 20:.0f} MiB')

        def opened():
            return closing(Catalog(root, source))

        shown = timed('channels of the guide window', lambda: guide.channels(opened, revision), 5)
        timed('channels of a group', lambda: guide.channels(opened, revision, 17), 5)
        timed(f'six hours for {len(shown)} channels', lambda: guide.events(guide.wanted(shown), now, now + 6 * 3600))
        timed('now and next for 100 channels', lambda: guide.now_next(guide.wanted(page)))
        timed('search', lambda: guide.search(guide.wanted(shown), 'show 57', now), 5)
        with opened() as db:
            timed('finding 50 saved channels again',
                  lambda: library.reconcile(source.state_id, db, revision), 5)
