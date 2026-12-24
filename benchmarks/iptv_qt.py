"""Offline Qt responsiveness probe. Run python -m benchmarks.iptv_qt [rows] [--xc]."""

import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from tvhplayer.channel_view import ChannelTableModel, ChannelTableView
from tvhplayer.core.direct_playlist import DirectPlaylist
from tvhplayer.core.playlist import xtream_playlist_url
from tvhplayer.core.playlist_sync import PlaylistSource


def xc_rows(count):
    for i in range(count):
        guide = (f'unique-{i}', '', f'shared-{i//4}', f'shared-{i//4}')[i % 4]
        yield dict(name=f'TV {i:07d}', stream_id=i+1, epg_channel_id=guide, num=str(i),
                   category_id=str(i % 1024))


def source_fixture(root, count, xc):
    if xc:
        url = xtream_playlist_url('https://test.invalid', 'demo', 'fixture')
        return PlaylistSource('Demo', url, 'direct', source_type='xc')
    path = root / 'synthetic.m3u'
    with path.open('w', encoding='utf-8') as f:
        for i in range(count):
            if not i:
                f.write('#EXTM3U\n')
            f.write(f'#EXTINF:-1 group-title="G{i % 1024}" tvg-chno="{i}",TV {i:07d}\nhttps://test.invalid/{i}\n')
    return PlaylistSource('Demo', str(path), 'direct')


def measure(root, count, xc=False):
    source = source_fixture(root, count, xc)
    # Time processing of a decoded provider response, excluding fixture generation.
    if xc:
        categories = [dict(category_id=str(i), category_name=f'G{i}') for i in range(1024)]
        replies = [{'user_info': {'auth': 1}}, categories, list(xc_rows(count))]
    app = QApplication.instance() or QApplication([])
    view = ChannelTableView()
    model = ChannelTableModel()
    view.setModel(model)
    view.show()
    playlist = DirectPlaylist(root, source, True)
    first = []
    errors = []

    def load():
        try:
            if xc:
                with patch('tvhplayer.core.playlist._xtream_json', side_effect=replies):
                    first.extend(playlist.get_channels())
            else:
                first.extend(playlist.get_channels())
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=load)
    samples = []
    timer = QTimer()
    timer.timeout.connect(lambda: samples.append(time.perf_counter()))
    timer.start(10)
    start = time.perf_counter()
    worker.start()
    try:
        while worker.is_alive():
            app.processEvents()
            time.sleep(.001)
        if errors:
            raise errors[0]
        print(f'Import {count:,} {source.source_type.upper()} rows: {time.perf_counter()-start:.2f}s')
        model.set_catalog(playlist, first, '', None)
        assert model.rowCount() == count
        for text in ('T', 'TV', 'TV 0', f'TV {count-1:07d}'):
            model.filter_catalog(text, None)
        started = time.perf_counter()
        while model.rowCount() != 1:
            if time.perf_counter() - started > 10:
                raise TimeoutError('search')
            app.processEvents()
            time.sleep(.001)
        assert model.channel_at(0).name == f'TV {count-1:07d}'
        print(f'Burst to latest result: {(time.perf_counter()-started)*1000:.2f} ms')
        gaps = sorted(1000*(b-a) for a, b in zip(samples, samples[1:]))
        print(f'10 ms timer, {len(gaps)} gaps: p95 {gaps[int(.95*len(gaps))]:.2f} max {max(gaps):.2f} ms')
    finally:
        timer.stop()
        playlist.close()
        model.set_channels([])
        view.close()
        app.processEvents()


if __name__ == '__main__':
    args = [arg for arg in sys.argv[1:] if arg != '--xc']
    with TemporaryDirectory() as directory:
        measure(Path(directory), int(args[0]) if args else 60000, '--xc' in sys.argv)
