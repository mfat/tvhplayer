"""A refresh from serialized provider replies, as the app does it.

Run python -m benchmarks.iptv_import [streams]. A local server in another
process sends the JSON, so download, decoding, indexing and the commit are all
measured, with the event loop's timer running beside them.
"""

import json
import multiprocessing
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from tvhplayer.channel_view import ChannelTableModel, ChannelTableView
from tvhplayer.core.playlist import xtream_playlist_url
from tvhplayer.core.playlist_source import PlaylistSource
from tvhplayer.core.source_session import SourceClosed
from tvhplayer.core.direct_session import DirectSession


def serve(pipe, count):
    streams = json.dumps([dict(
        num=i, name=f'TV {i:07d}', stream_type='live', stream_id=i + 1, stream_icon=f'https://test.invalid/{i}.png',
        epg_channel_id=('', f'unique-{i}', 'shared')[i % 3], added='1700000000', category_id=str(i % 1024),
        custom_sid='', tv_archive=0, direct_source='', tv_archive_duration=0) for i in range(count)]).encode()
    groups = json.dumps([dict(category_id=str(i), category_name=f'G{i}', parent_id=0) for i in range(1024)]).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = (streams if 'live_streams' in self.path else groups if 'categories' in self.path
                    else b'{"user_info":{"auth":1}}')
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    pipe.send((server.server_port, len(streams)))
    server.serve_forever()


def memory(process):
    """This process, and the import's when there is one."""
    children = 0
    # Not psutil's children(): it reads every process on the computer, on this thread.
    for child in multiprocessing.active_children():
        if child.name == 'playlist-import':
            try:
                children = psutil.Process(child.pid).memory_info().rss
            except (psutil.Error, ValueError):
                pass
    return process.memory_info().rss, children


def measure(root, source, app, cancel_after=None):
    session = DirectSession(root, source, True)
    done, stages, ticks, peak = [], {}, [], [0, 0, 0]
    start = time.perf_counter()

    def progress(message):
        stages.setdefault(message.split()[0], time.perf_counter() - start)

    def load():
        try:
            done.append(session.load(progress))
        except SourceClosed as error:
            done.append(error)

    view, model = ChannelTableView(), ChannelTableModel()
    view.setModel(model)
    view.show()
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start(10)
    worker = threading.Thread(target=load)
    worker.start()
    process, sampled, cancelled = psutil.Process(), 0, None
    while worker.is_alive():
        app.processEvents()
        now = time.perf_counter()
        if cancel_after and cancelled is None and now - start > cancel_after:
            session.close()
            cancelled = now
        if now - sampled > 0.25:
            files = sum(item.stat().st_size for item in Path(root).glob('*') if item.exists())
            peak = [max(pair) for pair in zip(peak, (*memory(process), files))]
            sampled = now
        time.sleep(.001)
    timer.stop()
    if cancelled:
        print(f'  cancelled after {cancel_after:.0f} s: stopped in {1000 * (time.perf_counter() - cancelled):.0f} ms')
    else:
        imported = time.perf_counter()
        model.set_catalog(done[0], '', None)
        app.processEvents()
        gaps = sorted(1000 * (b - a) for a, b in zip(ticks, ticks[1:]))
        print(f'  total {imported - start:.2f} s, first paint {1000 * (time.perf_counter() - imported):.1f} ms, '
              + ', '.join(f'{name.lower()} at {at:.2f} s' for name, at in stages.items()))
        print(f'  timer p95 {gaps[int(.95 * len(gaps))]:.1f} ms, longest {gaps[-1]:.1f} ms')
        print('  peak memory: app {:.0f} MiB, import process {:.0f} MiB; files {:.0f} MiB'.format(
            *(value / 2 ** 20 for value in peak)))
        again = time.perf_counter()
        reopened = DirectSession(root, source)
        assert reopened.load().size == done[0].size
        reopened.close()
        print(f'  reopen {1000 * (time.perf_counter() - again):.1f} ms')
    model.set_channels([])
    view.close()
    session.close()


if __name__ == '__main__':
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 400_000
    context = multiprocessing.get_context('spawn')
    ours, theirs = context.Pipe()
    server = context.Process(target=serve, args=(theirs, count), daemon=True)
    server.start()
    port, size = ours.recv()
    print(f'{count:,} streams, {size / 2 ** 20:.0f} MiB of JSON')
    app = QApplication([])
    try:
        with TemporaryDirectory() as root:
            source = PlaylistSource('X', xtream_playlist_url(f'http://127.0.0.1:{port}', 'demo', 'fixture'),
                                    'direct', source_type='xc')
            measure(root, source, app)
            measure(root, source, app, cancel_after=3)
    finally:
        server.terminate()
