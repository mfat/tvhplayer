import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _png():
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PyQt6.QtGui import QPixmap

    image = QPixmap(80, 40)
    image.fill(Qt.GlobalColor.blue)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(data)


def test_logo_loader_fetches_once_caches_on_disk_and_skips_failures(tmp_path):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    from tvhplayer.channel_view import LOGO_SIZE, LogoLoader, logo_pixmap

    app = QApplication.instance() or QApplication([])
    png = _png()
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.path, self.headers.get('Authorization')))
            if self.path == '/imagecache/1':
                self.send_response(200)
                self.send_header('Content-Length', str(len(png)))
                self.end_headers()
                self.wfile.write(png)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    box = {'url': base, 'username': 'u', 'password': 'p'}
    loader = LogoLoader(cache_dir=tmp_path)
    got = []
    loader.loaded.connect(lambda reference, data: got.append((reference, data)))
    try:
        loader.request(box, 'imagecache/1', f'{base}/imagecache/1')
        loader.request(box, 'imagecache/1', f'{base}/imagecache/1')
        loader.request(box, 'imagecache/2', f'{base}/imagecache/2')
        deadline = time.monotonic() + 5
        while (not got or len(hits) < 2) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert [reference for reference, _image in got] == ['imagecache/1']
        assert got[0][1].size() == LOGO_SIZE
        assert sorted(path for path, _auth in hits) == ['/imagecache/1', '/imagecache/2']
        assert all(auth and auth.startswith('Basic ') for _path, auth in hits)
        assert loader.cached(base, 'imagecache/1') == png
        assert loader.cached(base, 'imagecache/2') is None

        # A failed logo is not asked for again until forget().
        loader.request(box, 'imagecache/2', f'{base}/imagecache/2')
        time.sleep(0.2)
        assert len(hits) == 2
        loader.forget()
        loader.request(box, 'imagecache/2', f'{base}/imagecache/2')
        deadline = time.monotonic() + 5
        while len(hits) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(hits) == 3

        # The next request is read from the disk cache, not the server.
        got.clear()
        loader.forget()
        loader.request(box, 'imagecache/1', '')
        deadline = time.monotonic() + 5
        while not got and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert [reference for reference, _image in got] == ['imagecache/1']
        assert len(hits) == 3

        # An address given as a function is found only for a logo not cached,
        # on the loader's thread: over HTSP finding it can mean logging in.
        asked = []

        def address(path):
            def find():
                asked.append((path, threading.current_thread() is threading.main_thread()))
                return f'{base}/{path}'
            return find

        got.clear()
        loader.forget()
        loader.request(box, 'imagecache/1', address('imagecache/1'))
        loader.request(box, 'imagecache/3', address('imagecache/3'))
        loader.request(box, 'imagecache/4', lambda: 'imagecache/4')
        loader.request(box, 'imagecache/5', lambda: (_ for _ in ()).throw(OSError('no server')))
        deadline = time.monotonic() + 5
        while (not got or len(hits) < 4 or len(asked) < 1) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert [reference for reference, _image in got] == ['imagecache/1']
        assert asked == [('imagecache/3', False)]
        # Not an http address, or none at all: nothing is fetched.
        assert [path for path, _auth in hits][3:] == ['/imagecache/3']

        pixmap = logo_pixmap(png)
        assert pixmap.size() == LOGO_SIZE
        assert logo_pixmap(b'not an image') is None
    finally:
        loader.shutdown()
        server.shutdown()


def _model(channels):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    from tvhplayer.channel_view import ChannelTableModel, ChannelTableView

    app = QApplication.instance() or QApplication([])
    model = ChannelTableModel()
    view = ChannelTableView()
    view.setModel(model)
    model.set_channels(channels)
    return app, model, view


def test_tab_leaves_the_channel_list():
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    from tvhplayer.core.models import Channel

    app, model, view = _model([Channel(uuid=f'c{n}', name=f'Channel {n}', number=n) for n in range(1, 4)])
    window = QWidget()
    before, after = QPushButton('Before'), QPushButton('After')
    layout = QVBoxLayout(window)
    for widget in (before, view, after):
        layout.addWidget(widget)
    window.show()
    window.activateWindow()
    QTest.qWaitForWindowActive(window)
    view.setFocus()
    view.setCurrentIndex(model.index(0, 0))

    QTest.keyClick(view, Qt.Key.Key_Tab)
    assert app.focusWidget() is after
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert app.focusWidget() is before
    window.close()


def _names(model):
    return [model.channel_at(row).name for row in range(model.rowCount())]


def test_channel_model_sorts_filters_and_keeps_the_current_channel():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NAME, COL_NUMBER
    from tvhplayer.core.models import Channel

    channels = [
        Channel(uuid='a', name='bbc one', number=1),
        Channel(uuid='b', name='Arte', number=12),
        Channel(uuid='c', name='BBC Two', number=2),
    ]
    app, model, view = _model(channels)
    assert _names(model) == ['bbc one', 'Arte', 'BBC Two']
    view.setCurrentCell(2, COL_NAME)

    model.sort(COL_NAME, Qt.SortOrder.AscendingOrder)
    assert _names(model) == ['Arte', 'bbc one', 'BBC Two']
    assert view.currentRow() == 2
    model.sort(COL_NUMBER, Qt.SortOrder.DescendingOrder)
    assert _names(model) == ['Arte', 'BBC Two', 'bbc one']
    assert view.currentRow() == 1

    # Name or number, any case; the current channel follows its new row.
    model.set_filter('BBC')
    assert _names(model) == ['BBC Two', 'bbc one']
    assert view.currentRow() == 0
    model.set_filter('12')
    assert _names(model) == ['Arte']
    assert view.currentRow() == -1
    model.set_filter('', members={'a', 'b'})
    assert _names(model) == ['Arte', 'bbc one']
    model.set_filter('')
    assert model.rowCount() == 3
    assert model.find_row(lambda channel: channel.uuid == 'c') == 1

    # Type-ahead in the name column.
    match = model.match(model.index(0, COL_NAME), Qt.ItemDataRole.DisplayRole, 'bb')
    assert [index.row() for index in match] == [1]
    view.close()


def test_channel_model_marks_playing_and_recording_rows_once():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NAME, COL_STATUS
    from tvhplayer.core.models import Channel

    news = Channel(uuid='news', name='News', number=1)
    sport = Channel(uuid='sport', name='Sport', number=2)
    app, model, view = _model([news, sport])
    model.describe = lambda channel, playing, recording: f'{channel.name} {playing} {recording}'
    changes = []
    model.dataChanged.connect(lambda *args: changes.append(args))
    model.set_marks(sport, {'news'})
    assert model.index(1, COL_STATUS).data() == 'Playing'
    assert model.index(0, COL_STATUS).data() == 'Recording'
    # Rows keep the style's colors; the Status column and the descriptions say what is on.
    assert model.index(1, COL_NAME).data(Qt.ItemDataRole.BackgroundRole) is None
    assert model.index(1, COL_NAME).data(Qt.ItemDataRole.ForegroundRole) is None
    assert model.index(1, COL_NAME).data(Qt.ItemDataRole.AccessibleDescriptionRole) == 'Sport True False'
    assert model.index(1, COL_STATUS).data(Qt.ItemDataRole.AccessibleDescriptionRole) == 'Sport: playing'
    count = len(changes)
    assert count > 0
    model.set_marks(Channel(uuid='sport', name='Sport', number=2), {'news'})
    assert len(changes) == count
    model.set_marks(None, set())
    assert model.index(1, COL_STATUS).data() == ''
    view.close()


def test_channels_that_failed_the_servers_test_are_marked():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NAME, COL_STATUS, FAILED_ROLE, NOT_WORKING, NOT_WORKING_TIP
    from tvhplayer.core.models import Channel

    news = Channel(uuid='news', name='News', number=1)
    sport = Channel(uuid='sport', name='Sport', number=2)
    app, model, view = _model([news, sport])
    model.describe = lambda channel, playing, recording: channel.name
    model.set_failed({'sport'})
    assert model.index(1, COL_STATUS).data() == NOT_WORKING
    assert model.index(0, COL_STATUS).data() == ''
    assert model.index(1, COL_NAME).data(FAILED_ROLE) is True
    assert model.index(0, COL_NAME).data(FAILED_ROLE) is False
    assert model.index(1, COL_NAME).data(Qt.ItemDataRole.ToolTipRole) == NOT_WORKING_TIP
    assert model.index(1, COL_NAME).data(Qt.ItemDataRole.AccessibleDescriptionRole) == f'Sport {NOT_WORKING_TIP}'
    assert model.index(1, COL_STATUS).data(Qt.ItemDataRole.AccessibleDescriptionRole) == 'Sport: not working'
    from tvhplayer.channel_view import ChannelDelegate
    view.setItemDelegate(ChannelDelegate(view))
    view.resize(400, 200)
    view.grab()  # paints the faded row without errors
    model.set_marks(sport, set())
    assert model.index(1, COL_STATUS).data() == f'Playing, {NOT_WORKING}'
    model.set_failed(set())
    assert model.index(1, COL_STATUS).data() == 'Playing'
    view.close()


def test_channel_model_handles_a_very_large_list_quickly():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NAME
    from tvhplayer.core.models import Channel

    channels = [Channel(uuid=f'c{n}', name=f'Channel {n:06d}', number=n + 1) for n in range(400_000)]
    app, model, view = _model([])
    view.setCurrentCell(0, COL_NAME)
    started = time.monotonic()
    model.set_channels(channels)
    model.set_filter('channel 399')
    assert model.rowCount() == 1000
    model.set_filter('')
    model.sort(COL_NAME, Qt.SortOrder.DescendingOrder)
    assert model.channel_at(0).name == 'Channel 399999'
    # An item per cell took tens of seconds for this many channels.
    assert time.monotonic() - started < 5
    view.close()


def test_no_epg_is_displayed_only_after_successful_now_next_fetch():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NEXT, COL_NOW
    from tvhplayer.core.channel_info import NowNext
    from tvhplayer.core.models import Channel, EpgEvent

    _app, model, view = _model([Channel(uuid='missing', name='No guide', number=12)])
    now = model.index(0, COL_NOW)
    following = model.index(0, COL_NEXT)

    # A request in flight must not be mistaken for missing guide data.
    assert now.data() == ''
    model.set_programmes({}, True, fetched=True)
    assert now.data() == 'No EPG'
    assert following.data() == ''
    assert now.data(Qt.ItemDataRole.ToolTipRole) == 'No EPG available for this channel'
    assert now.data(Qt.ItemDataRole.AccessibleTextRole) == 'No EPG available for this channel'

    # The server may know the next event but have no current programme.
    future = EpgEvent(start=200, stop=300, title='Next', channel_uuid='missing')
    model.set_programmes({'missing': NowNext(None, future)}, True, fetched=True)
    assert now.data() == 'No EPG'

    # A previously known programme is NOT missing EPG merely because its
    # stop time passed locally; the next event must remain accessible.
    expired = EpgEvent(start=100, stop=101, title='Finished', channel_uuid='missing')
    model.set_programmes({'missing': NowNext(expired, future)}, True, fetched=True)
    assert now.data() == ''
    assert now.data(Qt.ItemDataRole.ToolTipRole) is None
    assert following.data() != ''

    # A failed subsequent fetch must not be reported as a missing guide.
    model.set_programmes({}, True, fetched=False)
    assert now.data() == ''
    view.close()


def test_rows_arriving_in_any_order_take_their_final_places():
    import random

    from tvhplayer.channel_view import COL_NAME
    from tvhplayer.core.channel_info import channel_sort_key
    from tvhplayer.core.channel_info import channel_key
    from tvhplayer.core.models import Channel

    rng = random.Random(3)
    channels = [Channel(uuid=f'u{i}', name=f'Ch {rng.randrange(50)}', number=rng.choice([0, rng.randrange(1, 300)]))
                for i in range(2000)]
    arrival = channels[:]
    rng.shuffle(arrival)
    app, model, view = _model([])
    for start in range(0, len(arrival), 300):
        model.update_channels({channel_key(c): c for c in arrival[start:start + 300]})
        shown = [model.channel_at(row) for row in range(model.rowCount())]
        # Every batch shows the channels so far in the order the finished list has.
        assert [channel_sort_key(c) for c in shown] == sorted(channel_sort_key(c) for c in shown)
    # As the backend's finished list: arrival order, sorted (ties keep arrival order).
    final = sorted(arrival, key=channel_sort_key)
    assert [model.channel_at(row).uuid for row in range(model.rowCount())] == [c.uuid for c in final]

    # A renumbered channel moves to its new place; a removed one leaves.
    moved = Channel(uuid=final[0].uuid, name=final[0].name, number=10_000)
    model.update_channels({channel_key(final[0]): moved, channel_key(final[1]): None})
    assert model.rowCount() == len(channels) - 1
    assert model.channel_at(model.rowCount() - 1).uuid == moved.uuid or \
        channel_sort_key(model.channel_at(model.rowCount() - 1)) >= channel_sort_key(moved)
    assert model.row_of_key(channel_key(final[1])) == -1
    assert model.channel_at(model.row_of_key(channel_key(moved))).number == 10_000
    view.close()


def test_a_programme_change_redraws_its_row_without_moving_any():
    # Tvheadend sends a channel update whenever a channel's programme
    # changes; with many channels that is a steady stream. It must not sort
    # and filter the whole list again.
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NAME, COL_NUMBER
    from tvhplayer.core.channel_info import channel_key
    from tvhplayer.core.models import Channel

    channels = [Channel(uuid=f'u{i}', name=f'Ch {i}', number=i, htsp_id=i, raw={'eventId': i})
                for i in range(1, 6)]
    app, model, view = _model(channels)
    layouts, changed = [], []
    model.layoutChanged.connect(lambda *a: layouts.append(1))
    model.dataChanged.connect(lambda first, last, roles: changed.append((first.row(), last.row())))
    view.setCurrentIndex(model.index(3, COL_NAME))

    update = Channel(uuid='u2', name='Ch 2', number=2, htsp_id=2, raw={'eventId': 99})
    model.update_channels({channel_key(update): update})
    assert layouts == []
    assert changed == [(1, 1)]
    assert model.channel_at(1) is update
    assert view.currentIndex().row() == 3

    # Sorted by a column: a change that keeps the channel's value there stays in place too.
    model.sort(COL_NUMBER, Qt.SortOrder.DescendingOrder)
    layouts.clear()
    changed.clear()
    update = Channel(uuid='u2', name='Ch 2', number=2, htsp_id=2, raw={'eventId': 100})
    model.update_channels({channel_key(update): update})
    assert layouts == [] and changed == [(3, 3)]

    # A rename still moves the row.
    model.sort(-1)
    layouts.clear()
    renamed = Channel(uuid='u2', name='Ch 2', number=9, htsp_id=2)
    model.update_channels({channel_key(renamed): renamed})
    assert layouts == [1]
    assert [model.channel_at(row).number for row in range(5)] == [1, 3, 4, 5, 9]

    # A channel the search leaves out changes without a row to redraw.
    model.set_filter('ch 1')
    layouts.clear()
    changed.clear()
    update = Channel(uuid='u3', name='Ch 3', number=3, htsp_id=3, raw={'eventId': 7})
    model.update_channels({channel_key(update): update})
    assert layouts == [] and changed == []
    assert model.rowCount() == 1
    model.set_filter('')
    assert model.channel_at(model.row_of_key('u3')) is update
    view.close()


def test_number_column_shows_and_sorts_subchannels():
    from PyQt6.QtCore import Qt

    from tvhplayer.channel_view import COL_NUMBER
    from tvhplayer.core.models import Channel

    channels = [
        Channel(uuid='a', name='B', number=2, number_minor=2),
        Channel(uuid='b', name='A', number=2, number_minor=1),
        Channel(uuid='c', name='C', number=3),
    ]
    app, model, view = _model(channels)
    model.sort(COL_NUMBER, Qt.SortOrder.AscendingOrder)
    assert _names(model) == ['A', 'B', 'C']
    shown = [model.data(model.index(row, COL_NUMBER)) for row in range(3)]
    assert [str(value) for value in shown] == ['2.1', '2.2', '3']
    model.sort(COL_NUMBER, Qt.SortOrder.DescendingOrder)
    assert _names(model) == ['C', 'B', 'A']
    model.set_filter('2.2')
    assert _names(model) == ['B']


def test_programme_import_batch_sends_one_change_notification():
    from tvhplayer.core.channel_info import channel_key
    from tvhplayer.core.models import Channel

    channels = [Channel(uuid=f'u{i}', name=f'Channel {i}', number=i, raw={'eventId': i})
                for i in range(2_000)]
    app, model, view = _model(channels)
    changed, layouts = [], []
    model.dataChanged.connect(lambda first, last, roles: changed.append((first.row(), last.row())))
    model.layoutChanged.connect(lambda: layouts.append(True))
    updates = {channel_key(ch): Channel(uuid=ch.uuid, name=ch.name, number=ch.number,
                                       raw={'eventId': ch.number + 10_000}) for ch in channels}
    model.update_channels(updates)
    assert changed == [(0, 1_999)]
    assert layouts == []
    assert all(model.channel_at(i).raw['eventId'] == i + 10_000 for i in range(2_000))
    view.close()


def test_logos_have_the_pixels_of_the_screen_they_are_for(qapp, tmp_path):
    """They were made for 100% and enlarged on any other screen (#107)."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QPixmap
    from tvhplayer.channel_view import LOGO_SIZE, LogoLoader, logo_image

    for density in (1.0, 1.25, 1.5, 2.0, 3.0):
        image = logo_image(_png(), density=density)
        assert image.size() == QSize(round(LOGO_SIZE.width() * density), round(LOGO_SIZE.height() * density))
        # As large in the list as ever.
        assert QPixmap.fromImage(image).deviceIndependentSize().toSize() == LOGO_SIZE
    assert logo_image(b'not an image', density=2.0) is None

    (tmp_path / 'logo.png').write_bytes(_png())
    loader = LogoLoader(cache_dir=tmp_path)
    got = []
    loader.loaded.connect(lambda reference, image: got.append(image.devicePixelRatio()))
    try:
        # The last is more than a list of thousands is given.
        for given, used in ((0.5, 1.0), (2.0, 2.0), (8.0, 3.0)):
            got.clear()
            loader.set_density(given)
            loader.request_file('picon:x', tmp_path / 'logo.png')
            deadline = time.monotonic() + 5
            while not got and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert got == [used]
    finally:
        loader.shutdown()


def _drawn_logo(ink, box=None):
    """PNG of thick strokes in ``ink``, see-through between them or on a filled ``box``."""
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QColor, QImage, QPainter

    image = QImage(280, 100, QImage.Format.Format_ARGB32)
    image.fill(QColor(box) if box else Qt.GlobalColor.transparent)
    painter = QPainter(image)
    for left in range(10, 270, 60):
        painter.fillRect(left, 10, 25, 80, QColor(ink))
    # A colored part, as the red dot of a white logo.
    painter.fillRect(225, 40, 20, 20, QColor('#d01030'))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(buffer.data())


def _most_contrast(logo, background):
    """How far the logo's clearest gray stands from ``background``, leaving out its colored part."""
    from PyQt6.QtGui import QColor, QImage, QPainter

    shown = QImage(logo.size(), QImage.Format.Format_RGB32)
    shown.fill(QColor(background))
    painter = QPainter(shown)
    logo = logo.copy()
    logo.setDevicePixelRatio(1)
    painter.drawImage(0, 0, logo)
    painter.end()
    base = QColor(background).lightness()
    colors = [shown.pixelColor(x, y) for y in range(shown.height()) for x in range(shown.width())]
    return max(abs(color.lightness() - base) for color in colors if color.saturation() < 40)


def test_white_and_black_logos_are_seen_on_a_background_of_their_own_color(qapp):
    """Of a white logo on a white row only the colored parts were seen."""
    from PyQt6.QtCore import QSize
    from tvhplayer.channel_view import LOGO_SIZE, logo_image

    for density in (1.0, 1.25, 2.0, 3.0):
        for ink, background in (('#ffffff', '#ffffff'), ('#f0f0f0', '#fafafa'),
                                ('#000000', '#1e1e1e'), ('#101010', '#000000')):
            logo = logo_image(_drawn_logo(ink), density=density)
            assert _most_contrast(logo, background) > 120, (ink, background, density)
            assert logo.size() == QSize(round(LOGO_SIZE.width() * density), round(LOGO_SIZE.height() * density))
            assert logo.devicePixelRatio() == density


def test_logos_seen_anywhere_are_left_as_they_are(qapp):
    from tvhplayer.channel_view import logo_image

    # A colored logo, and white or black on a box of its own.
    for ink, box in (('#2060c0', None), ('#ffffff', '#2060c0'), ('#000000', '#ffffff'), ('#ffffff', '#000000')):
        logo = logo_image(_drawn_logo(ink, box))
        gap = logo.pixelColor(11, 16)
        assert gap.alpha() == (255 if box else 0), (ink, box)
        assert logo.pixelColor(0, 0).alpha() == 0
        # Still as wide as there is room for.
        assert any(logo.pixelColor(x, 16).alpha() for x in ((0, 1, 2, 3) if box else (2, 3, 4)))


def test_an_empty_logo_gets_no_backing(qapp):
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QImage
    from tvhplayer.channel_view import logo_image

    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    logo = logo_image(bytes(buffer.data()))
    assert all(logo.pixelColor(x, y).alpha() == 0 for y in range(logo.height()) for x in range(logo.width()))
