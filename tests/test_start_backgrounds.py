"""The backgrounds of the start screen, the logos on it, and how it makes do with little room."""

import random
import statistics
import time

import pytest
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap

from tests.test_pyqt6_ui import _settle
from tests.test_start_screen import _watched, server  # noqa: F401
from tvhplayer import start_backgrounds
from tvhplayer.core.backdrops import BLACK, KEYS, LOOKS, ON_LIGHT, RANDOM, STILL, TITLES, clean_backdrop, pick
from tvhplayer.core.config import _normalize
from tvhplayer.core.suggestions import starts_parts
from tvhplayer.start_backgrounds import PAINTERS, paint_backdrop, picture_colors, thumbnail
from tvhplayer.start_screen import COMPACT_WIDTH, MOTION_MS, PALETTES, SLOWEST_MOTION_MS, initials

NOW = 1_800_000_000


def _painted(key, seconds=0.0, size=QSize(320, 240), colors=None):
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor('#ff00ff'))
    painter = QPainter(image)
    paint_backdrop(painter, key, QRectF(0, 0, size.width(), size.height()), seconds, colors)
    painter.end()
    return image


def _shades(image):
    return {image.pixelColor(x, y).name() for x in range(0, image.width(), 16) for y in range(0, image.height(), 16)}


# By name

def test_every_background_has_a_name_a_painter_and_a_look():
    assert KEYS[0] == BLACK and len(KEYS) == len(set(KEYS)) == 13
    assert set(PAINTERS) == set(KEYS) - {BLACK}
    assert all(TITLES[key] and LOOKS[key] in PALETTES for key in KEYS)
    assert [key for key in KEYS if LOOKS[key] == ON_LIGHT] == ['daylight', 'meadow', 'blossom']


def test_a_saved_background_that_is_unknown_or_damaged_is_a_random_one():
    assert clean_backdrop('sunset') == 'sunset' and clean_backdrop(RANDOM) == RANDOM and clean_backdrop(BLACK) == BLACK
    for damaged in (None, 7, '', 'Sunset', ['flow'], 'a background of a later version'):
        assert clean_backdrop(damaged) == RANDOM
    config = _normalize({'start_background': 'nothing', 'start_background_moves': 'yes'})
    assert config['start_background'] == RANDOM and config['start_background_moves'] is True
    assert _normalize({})['start_background'] == RANDOM and _normalize({})['start_background_moves'] is True
    assert _normalize({'start_background': 'rings', 'start_background_moves': False})['start_background_moves'] is False


def test_random_is_any_but_black_and_a_chosen_one_is_itself():
    seen = {pick(RANDOM, random.Random(seed)) for seed in range(300)}
    assert seen == set(KEYS) - {BLACK}
    assert pick('meadow') == 'meadow' and pick(BLACK) == BLACK and pick('gone') == BLACK


def test_when_a_show_begins_is_said_in_parts():
    clock = time.strftime('%H:%M', time.localtime(NOW + 252))
    assert starts_parts(NOW + 252, NOW) == (clock, 'in 4:12', True)
    assert starts_parts(NOW, NOW)[1:] == ('now', True) and starts_parts(NOW - 30, NOW)[1:] == ('now', True)
    assert starts_parts(NOW + 900, NOW)[1:] == ('in 15 min', False) and starts_parts(NOW + 1741, NOW)[1:] == ('in 30 min', False)
    assert starts_parts(NOW + 7199, NOW)[1:] == ('in 2 h 00 min', False) and starts_parts(NOW + 3660, NOW)[1:] == ('in 1 h 01 min', False)


# Painted

@pytest.mark.parametrize('key', sorted(PAINTERS))
def test_each_background_fills_its_room_and_moves_only_if_it_is_one_that_moves(qapp, key):
    first, later = _painted(key, 3.0), _painted(key, 11.0)
    # Nothing of what was there before is left, and it is more than one color.
    assert '#ff00ff' not in _shades(first) and len(_shades(first)) > 3
    assert (first == later) is (key in STILL)
    # The same moment is the same picture: nothing in it is left to chance.
    assert _painted(key, 3.0) == first


def test_an_unknown_background_and_no_room_are_painted_without_harm(qapp):
    assert _shades(_painted('of a later version')) == {'#000000'}
    image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    for key in PAINTERS:
        paint_backdrop(painter, key, QRectF(0, 0, 0, 0), 5.0)
        paint_backdrop(painter, key, QRectF(0, 0, 3, 2), 5.0)
        paint_backdrop(painter, key, QRectF(0, 0, 4000, 30), 1e7)
    painter.end()


@pytest.mark.alone
def test_painting_a_frame_leaves_the_window_time(qapp):
    """Twenty times a second, so a frame may not take most of its 50 ms. Measured: under 5 ms each at this size."""
    size, worst = QSize(1280, 720), {}
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    for key in PAINTERS:
        taken = []
        for frame in range(7):
            painter = QPainter(image)
            started = time.perf_counter()
            paint_backdrop(painter, key, QRectF(0, 0, size.width(), size.height()), 2.5 * frame)
            taken.append(time.perf_counter() - started)
            painter.end()
        worst[key] = statistics.median(taken)
    assert max(worst.values()) < 0.025, worst


def test_the_colors_of_a_picture_are_dark_enough_for_light_words(qapp):
    assert picture_colors(None) is None and picture_colors(QPixmap()) is None
    image = QImage(288, 162, QImage.Format.Format_RGB32)
    image.fill(QColor('#ffffff'))
    painter = QPainter(image)
    painter.fillRect(0, 0, 144, 81, QColor('#ff2020'))
    painter.fillRect(144, 81, 144, 81, QColor('#000000'))
    painter.end()
    colors = picture_colors(QPixmap.fromImage(image))
    assert len(colors) == 4 and all(0.2 <= color.lightnessF() <= 0.43 for color in colors)
    # The red corner is still red.
    assert colors[0].red() > 2 * colors[0].blue()
    assert _painted('picture', 4.0, colors=colors) != _painted('picture', 4.0)


def test_small_pictures_for_settings(qapp):
    for key in (RANDOM, *KEYS):
        small = thumbnail(key, density=2.0)
        assert small.devicePixelRatio() == 2.0 and small.size() == start_backgrounds.THUMB_SIZE * 2
        # Round corners: nothing is drawn in the corner itself.
        assert small.toImage().pixelColor(0, 0).alpha() == 0


# Behind what is offered

def _choose(server, key, moves=True):
    server.window.config['start_background'], server.window.config['start_background_moves'] = key, moves
    server.window.start.choose_backdrop()
    _settle(server.app)


def test_the_chosen_background_is_behind_what_is_offered_and_black_behind_the_logo(server):
    _watched(server, 'news', 'kids')
    screen = server.screen
    # As it was before there were backgrounds.
    assert screen.shown_backdrop() == BLACK and not screen.is_moving()
    corner = lambda: screen.grab().toImage().pixelColor(3, 3)
    assert corner() == QColor('#000000')
    _choose(server, 'sunset')
    assert screen.shown_backdrop() == 'sunset' and corner() != QColor('#000000')
    # The parts of the screen do not cover it: beside the card it shows too.
    card = screen.card_widgets['main'].parentWidget()
    spot = card.mapTo(screen, card.rect().bottomLeft())
    assert screen.grab().toImage().pixelColor(spot.x() + 40, spot.y() + 8) != QColor('#000000')
    # The logo alone, where there is no room, stands on black as before.
    screen.resize(300, 180)
    assert screen.logo.isVisible() and screen.shown_backdrop() == BLACK and not screen.is_moving()
    assert corner() == QColor('#000000')


def test_words_are_dark_on_a_light_background_and_light_on_a_dark_one(server):
    _watched(server, 'news', 'kids')
    screen = server.screen
    shade = lambda widget: widget.palette().color(widget.foregroundRole()).lightness()
    _choose(server, 'daylight')
    row = screen._rows[0][0]
    assert shade(screen.card_widgets['title']) < 60 and shade(row.title) < 60
    _choose(server, 'aurora')
    row = screen._rows[0][0]
    assert shade(screen.card_widgets['title']) > 200 and shade(row.title) > 200
    # The shows are the same ones, whatever is behind them.
    assert [show.title for _row, show, _remind in screen._rows] == ['Match', 'Cartoon', 'New Film', 'Weather']


def test_it_moves_only_while_it_is_seen_and_wanted(server, monkeypatch):
    _watched(server, 'news')
    window, screen = server.window, server.screen
    _choose(server, 'flow')
    assert screen.is_moving()
    # Not while a channel plays.
    window._set_idle_splash(False)
    assert not screen.is_moving()
    window._set_idle_splash(True)
    assert screen.is_moving()
    # Not when it is turned off, and at once.
    window.set_start_background_moves(False)
    assert not screen.is_moving() and window.config['start_background_moves'] is False
    window.set_start_background_moves(True)
    assert screen.is_moving()
    # Not one in which nothing moves.
    for still in sorted(STILL):
        _choose(server, still)
        assert not screen.is_moving()
    # Not where the style has animations turned off.
    monkeypatch.setattr(screen, '_may_move', lambda: False)
    _choose(server, 'drift')
    assert screen.shown_backdrop() == 'drift' and not screen.is_moving()
    monkeypatch.setattr(screen, '_may_move', lambda: True)
    window.start.refresh()
    assert screen.is_moving()
    # Not while the window is minimized, also when an answer comes in meanwhile.
    window.showMinimized()
    _settle(server.app)
    window.start.refresh()
    assert not screen.is_moving()
    window.showNormal()
    _settle(server.app)
    assert screen.is_moving()
    # Not once the window is closed.
    window.close()
    assert not screen.is_moving()


def test_time_passes_only_while_it_moves_and_never_leaps(server, monkeypatch):
    _watched(server, 'news')
    screen = server.screen
    _choose(server, 'vivid_flow')
    screen._motion.stop()
    clock = [100.0]
    monkeypatch.setattr('tvhplayer.start_screen.time.monotonic', lambda: clock[0])
    screen._seconds, screen._moved_at = 0.0, 100.0
    clock[0] = 100.05
    screen._move()
    assert screen._seconds == pytest.approx(0.05)
    # The window was held up for a minute: the background goes on from where it was.
    clock[0] = 160.05
    screen._move()
    assert screen._seconds == pytest.approx(0.3)
    # A clock that was set back takes nothing away.
    clock[0] = 10.0
    screen._move()
    assert screen._seconds == pytest.approx(0.3)


def test_it_moves_less_often_where_painting_takes_long(server, monkeypatch):
    _watched(server, 'news')
    screen = server.screen
    _choose(server, 'flow')
    takes = [0.03]
    monkeypatch.setattr('tvhplayer.start_screen.paint_large', lambda *_args: time.sleep(takes[0]))
    for _ in range(12):
        screen.grab()
        screen._move()
    assert 100 <= screen._motion.interval() <= SLOWEST_MOTION_MS and screen.is_moving()
    # As often as before once there is time again.
    takes[0] = 0
    for _ in range(12):
        screen.grab()
        screen._move()
    assert screen._motion.interval() == MOTION_MS


def test_a_very_large_window_is_painted_at_half_the_size(qapp, monkeypatch):
    drawn, paint = [], start_backgrounds.paint_backdrop

    def painted(painter, *rest):
        drawn.append((painter.device().width(), painter.device().height()))
        paint(painter, *rest)

    monkeypatch.setattr(start_backgrounds, 'paint_backdrop', painted)
    # The same picture as one drawn in full, but for what enlarging softens.
    for size, density, expected in ((QSize(1920, 1080), 1.0, (1920, 1080)), (QSize(3840, 2160), 1.0, (1920, 1080)), (QSize(3840, 2160), 2.0, (1920, 1080))):
        image, whole = QImage(size, QImage.Format.Format_RGB32), QImage(size, QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(density)
        whole.setDevicePixelRatio(density)
        rect = QRectF(0, 0, size.width() / density, size.height() / density)
        for target, draw in ((image, lambda painter: start_backgrounds.paint_large(painter, 'sunset', rect, density, 4.0)),
                             (whole, lambda painter: paint(painter, 'sunset', rect, 4.0))):
            painter = QPainter(target)
            draw(painter)
            painter.end()
        assert drawn.pop() == expected and not drawn
        for x, y in ((40, 40), (size.width() // 2, size.height() - 40), (size.width() - 20, size.height() // 3)):
            one, other = image.pixelColor(x, y), whole.pixelColor(x, y)
            assert max(abs(one.red() - other.red()), abs(one.green() - other.green()), abs(one.blue() - other.blue())) <= 6


def test_a_random_background_stays_for_the_run_and_another_is_picked_when_asked(server, monkeypatch):
    window = server.window
    picks = iter(['meadow', 'prism', 'signal'])
    monkeypatch.setattr('tvhplayer.start_offers.pick', lambda choice: next(picks) if choice == RANDOM else choice)
    window.set_start_background(RANDOM)
    assert window.config['start_background'] == RANDOM
    assert [window.start.backdrop()[0] for _ in range(5)] == ['meadow'] * 5
    # The screen looks every second, and that picks nothing new.
    for _ in range(3):
        window.start.refresh()
    assert window.start.backdrop()[0] == 'meadow'
    window.set_start_background(RANDOM)
    assert window.start.backdrop()[0] == 'prism'
    window.set_start_background('rings')
    assert window.start.backdrop() == ('rings', True) and window.config['start_background'] == 'rings'
    window.set_start_background('of a later version')
    assert window.config['start_background'] == RANDOM and window.start.backdrop()[0] == 'signal'


# In Settings

def test_the_backgrounds_are_chosen_in_settings(server):
    _watched(server, 'news')
    window, screen = server.window, server.screen
    dialog = window.show_settings()
    dialog.show_page('Content')
    chooser = dialog.backdrop_chooser
    assert list(chooser.tiles) == [RANDOM, *KEYS] and [tile.text() for tile in chooser.tiles.values()][:3] == ['Random', 'Black', 'Flow']
    page = dialog.pages.currentWidget()
    assert page.isAncestorOf(chooser) and page.isAncestorOf(dialog.backdrop_moves_check)
    # As many side by side as there is room for: the page is never scrolled sideways for them.
    for size in ((1100, 800), (720, 520), (860, 640)):
        dialog.resize(*size)
        _settle(server.app)
        assert page.horizontalScrollBar().maximum() == 0, size
        assert all(chooser.rect().contains(tile.geometry()) for tile in chooser.tiles.values()), size
    # The window of these tests was started with black.
    assert chooser.chosen() == BLACK and [key for key, tile in chooser.tiles.items() if tile.isChecked()] == [BLACK]
    assert chooser.tiles['aurora'].accessibleName() == 'Aurora background' and not chooser.tiles['aurora'].icon().isNull()
    chooser.tiles['aurora'].click()
    assert window.config['start_background'] == 'aurora' and screen.shown_backdrop() == 'aurora'
    assert chooser.chosen() == 'aurora' and _normalize(dict(window.config))['start_background'] == 'aurora'
    # Only one is chosen, and choosing the same again changes nothing.
    chooser.tiles['aurora'].click()
    assert [key for key, tile in chooser.tiles.items() if tile.isChecked()] == ['aurora']
    chooser.tiles[RANDOM].click()
    assert window.config['start_background'] == RANDOM and screen.shown_backdrop() in set(KEYS) - {BLACK}
    assert dialog.backdrop_moves_check.isChecked()
    dialog.backdrop_moves_check.click()
    assert window.config['start_background_moves'] is False and not screen.is_moving()
    chooser.tiles[BLACK].click()
    assert screen.shown_backdrop() == BLACK and screen.grab().toImage().pixelColor(3, 3) == QColor('#000000')


def test_a_background_is_chosen_with_the_keyboard(server):
    from PyQt6.QtTest import QTest

    dialog = server.window.show_settings()
    dialog.show_page('Content')
    tile = dialog.backdrop_chooser.tiles['blossom']
    assert tile.focusPolicy() & Qt.FocusPolicy.TabFocus
    tile.setFocus()
    QTest.keyClick(tile, Qt.Key.Key_Space)
    assert server.window.config['start_background'] == 'blossom' and tile.isChecked()


# Logos

def test_initials_stand_for_a_channel_without_a_logo():
    assert [initials(name) for name in ('BBC One HD', 'Channel 4 HD', 'Film4', 'Sky Sports Main Event', 'News', 'ITV', 'E4')] == [
        'BBC', 'C4', 'F4', 'SS', 'N', 'ITV', 'E4']
    # A name that begins with a number keeps it once.
    assert [initials(name) for name in ('3sat', '3sat HD', '4Music', '5STAR', '13th Street', '360TuneBox', '24 Kitchen')] == [
        '3S', '3S', '4M', '5S', '13', '360', '24']
    assert initials('HD') == 'HD' and initials('5 USA') == '5' and initials('das erste') == 'DE'
    assert initials('') == initials(None) == initials(' -- ') == ''
    assert initials('Ελλάδα Ένα') == 'ΕΈ' and initials('شبکه سه') == 'شس' and len(initials('Channel 12345')) == 3


def _with_logos(server, monkeypatch, here=('sport',)):
    window, asked = server.window, []
    monkeypatch.setattr(window, 'channel_logo_reference', lambda channel: '' if channel.uuid == 'kids' else f'ref:{channel.uuid}')
    monkeypatch.setattr(window, '_logo_backend', object)
    monkeypatch.setattr(window, '_logo_for', lambda reference, backend: asked.append(reference))
    window.channel_options['logos'] = True
    for name in here:
        pixmap = QPixmap(56, 32)
        pixmap.fill(QColor('#22aa44'))
        window._logo_pixmaps[f'ref:{name}'] = pixmap
    return asked


def test_a_logo_is_shown_once_it_is_here_and_asked_for_once(server, monkeypatch):
    asked = _with_logos(server, monkeypatch)
    _watched(server, 'news', 'kids')
    window, screen = server.window, server.screen
    rows = {show.title: row for row, show, _remind in screen._rows}
    # Sport has its logo, Kids has none to ask for, and those of Film and News are on their way.
    assert rows['Match'].logo.has_logo() and not rows['Cartoon'].logo.has_logo() and rows['Cartoon'].logo.letters == 'K'
    assert not rows['New Film'].logo.has_logo() and rows['New Film'].logo.letters == 'F'
    assert sorted(asked) == ['ref:film', 'ref:news'] and not screen.card_widgets['logo'].has_logo()
    for _ in range(4):
        window.start.refresh()
    assert sorted(asked) == ['ref:film', 'ref:news']
    # It arrives, and the next look shows it, in the row and on the card, with nothing built anew.
    before = screen._rows[0][0]
    for name in ('film', 'news'):
        window._on_logo_loaded(f'ref:{name}', QImage(56, 32, QImage.Format.Format_ARGB32))
    window.start.refresh()
    assert rows['New Film'].logo.has_logo() and screen.card_widgets['logo'].has_logo() and screen._rows[0][0] is before
    # One that was dropped from memory is asked for again.
    del window._logo_pixmaps['ref:film']
    window.start.refresh()
    assert asked.count('ref:film') == 2 and not rows['New Film'].logo.has_logo()
    # The logo is drawn in its box, and the box is the same size with letters.
    assert rows['Match'].logo.size() == rows['Cartoon'].logo.size()
    assert rows['Match'].logo.grab().toImage().pixelColor(18, 12) == QColor('#22aa44')


@pytest.mark.parametrize('switched', [False, True], ids=['server not ready', 'source switched while it was queued'])
def test_a_logo_that_could_not_be_fetched_yet_is_asked_for_again(server, monkeypatch, switched):
    from types import SimpleNamespace

    window, fetched, queued = server.window, [], []
    loader = window.logo_loader
    backend = SimpleNamespace(image_url=lambda reference: f'http://tv.invalid/{reference}')
    ready = [backend if switched else None]
    monkeypatch.setattr(window, 'channel_logo_reference', lambda channel: f'imagecache/{channel.uuid}')
    monkeypatch.setattr(window, '_logo_backend', lambda: ready[0])
    monkeypatch.setattr(loader, 'cached', lambda *_args: None)
    monkeypatch.setattr(loader, '_fetch', lambda _server, url: fetched.append(url))
    # The loader's work is done here, when the test says so.
    monkeypatch.setattr(loader, '_pool', SimpleNamespace(submit=lambda *work: queued.append(work), shutdown=lambda **_how: None))

    def work():
        while queued:
            job, *args = queued.pop(0)
            job(*args)

    window.channel_options['logos'] = True
    _watched(server, 'news')
    if switched:
        # What waits is dropped with the source, which is then chosen again.
        queued.clear()
        loader.forget()
        window.start.forget_channels()
    work()
    assert fetched == []
    ready[0] = backend
    window.start.refresh()
    work()
    assert 'http://tv.invalid/imagecache/news' in fetched
    # One that the server does not have is not asked for every second.
    asked = len(fetched)
    for _ in range(3):
        window.start.refresh()
        work()
    assert len(fetched) == asked


def test_logos_that_are_turned_off_or_cannot_be_asked_for(server, monkeypatch):
    asked = _with_logos(server, monkeypatch)
    window, screen = server.window, server.screen
    window.channel_options['logos'] = False
    _watched(server, 'news', 'kids')
    assert asked == [] and not any(row.logo.has_logo() for row, _show, _remind in screen._rows)
    assert [row.logo.letters for row, _show, _remind in screen._rows] == ['S', 'K', 'F', 'N']

    def broken(reference, backend):
        asked.append(reference)
        raise OSError('the server is gone')

    monkeypatch.setattr(window, '_logo_for', broken)
    window.channel_options['logos'] = True
    window.start.refresh()
    window.start.refresh()
    # It is said once, and the screen stays as it was.
    assert sorted(asked) == ['ref:film', 'ref:news'] and screen._rows[0][0].logo.has_logo()
    assert [show.title for _row, show, _remind in screen._rows] == ['Match', 'Cartoon', 'New Film', 'Weather']


def test_a_channel_without_a_guide_leads_with_its_name(server):
    server.window._now_next = {}
    _watched(server, 'news')
    widgets = server.screen.card_widgets
    assert widgets['name'].text() == 'News' and 'title' not in widgets and not widgets['bar'].isVisible()
    assert not widgets['line'].isVisible() and widgets['logo'].letters == 'N'
    # One that stopped has its logo too, and its reason.
    server.window._playback_server = 'tv'
    server.window._show_playback_problem('News does not play right now.', server.window._channels[0])
    widgets = server.screen.card_widgets
    assert widgets['logo'].isVisible() and widgets['line'].text() == 'News does not play right now.' and widgets['line'].isVisible()


# Little room

def test_a_narrow_player_keeps_what_matters(server):
    _watched(server, 'news', 'kids')
    screen = server.screen
    event = server.window._now_next['news'].now
    event.description = 'The top stories.'
    server.window.start.refresh()
    screen.resize(900, 760)
    _settle(server.app)
    on, soon = screen._rows[0][0], screen._rows[2][0]
    other = screen._rows[1][0]
    assert on.y() == other.y() and other.x() > on.geometry().right()
    # Each has the height that what is in it needs.
    assert all(row.height() >= row.layout().totalMinimumSize().height() for row, _show, _remind in screen._rows)
    assert soon.logo.isVisible() and soon.why.isVisible() and screen.card_widgets['about'].isVisible()
    assert all(part.isVisible() for part in screen._parts)
    screen.resize(COMPACT_WIDTH - 60, 760)
    _settle(server.app)
    # Under each other, and a line says when, what and how to be reminded.
    assert other.y() > on.geometry().bottom() and other.x() == on.x()
    assert not soon.logo.isVisible() and not soon.why.isVisible() and soon.remind_btn.isVisible() and soon.clock.isVisible()
    assert not screen.card_widgets['about'].isVisible() and screen.card_widgets['main'].isVisible()
    # What stands under each other needs more height, and the last parts give way to it.
    screen.resize(COMPACT_WIDTH - 60, 430)
    _settle(server.app)
    assert screen.card_widgets['main'].isVisible() and not screen._parts[-1].isVisible()
    assert all(row.geometry().bottom() <= row.parentWidget().height() for row, _show, _remind in screen._rows if row.isVisible())
    screen.resize(900, 760)
    _settle(server.app)
    assert on.y() == other.y() and soon.logo.isVisible() and screen.card_widgets['about'].isVisible()
    assert all(part.isVisible() for part in screen._parts)
