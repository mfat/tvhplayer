"""Offline Qt responsiveness probe. Run python -m benchmarks.iptv_qt [rows]."""

import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from tvhplayer.channel_view import ChannelTableModel, ChannelTableView
from tvhplayer.core.direct_playlist import DirectPlaylist
from tvhplayer.core.playlist_sync import PlaylistSource


def measure(root, count):
    path = root / 'synthetic.m3u'
    with path.open('w', encoding='utf-8') as f:
        for i in range(count):
            if not i:
                f.write('#EXTM3U\n')
            f.write(f'#EXTINF:-1 group-title="G{i % 1024}" tvg-chno="{i}",TV {i:07d}\nhttps://test.invalid/{i}\n')
    app = QApplication.instance() or QApplication([])
    view = ChannelTableView()
    model = ChannelTableModel()
    view.setModel(model)
    view.show()
    source = PlaylistSource('Demo', str(path), 'direct')
    playlist = DirectPlaylist(root, source, True)
    first = []
    errors = []

    def load():
        try:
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
        print(f'Import {count:,} M3U rows: {time.perf_counter()-start:.2f}s')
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
    with TemporaryDirectory() as directory:
        measure(Path(directory), int(sys.argv[1]) if len(sys.argv) > 1 else 60000)
