"""Details of the design that are seen and not used: corners, colors and places."""

import time

import pytest
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QLabel, QWidget

from tests.test_direct_window import tv  # noqa: F401
from tests.test_play_recording import world  # noqa: F401
from tests.test_pyqt6_ui import _settle
from tests.test_start_screen import _watched, server  # noqa: F401
from tvhplayer.core.models import DvrEntry
from tvhplayer.round_corners import RADIUS, RoundCorners


def _pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y)


def test_the_player_has_round_corners_but_not_in_fullscreen_or_elsewhere(server):  # noqa: F811
    window, app = server.window, server.app
    pane, box = window.right_pane, window.player_container.geometry().united(window.controls_bar.geometry())
    corners = window._corners.corners
    assert all(corner.isVisible() for corner in corners)
    assert [corner.pos() for corner in corners] == [
        QPoint(box.left(), box.top()), QPoint(box.right() + 1 - RADIUS, box.top()),
        QPoint(box.left(), box.bottom() + 1 - RADIUS), QPoint(box.right() + 1 - RADIUS, box.bottom() + 1 - RADIUS)]
    behind = window.palette().color(QPalette.ColorRole.Window)
    assert _pixel(pane, box.left(), box.top()) == behind and _pixel(pane, box.left() + RADIUS + 2, box.top() + 1).lightness() < 40
    # They follow a new size, and are over whatever the player shows.
    window.resize(1300, 760)
    _settle(app)
    assert corners[3].geometry().bottomRight() == window.controls_bar.geometry().bottomRight()
    window.toggle_fullscreen()
    _settle(app)
    assert not any(corner.isVisible() for corner in corners)
    window.toggle_fullscreen()
    _settle(app)
    assert all(corner.isVisible() for corner in corners)
    window.detach_player()
    _settle(app)
    assert not any(corner.isVisibleTo(pane) for corner in corners)
    window.attach_player()
    window._guide_pane()
    window.show_view(server.ui.VIEW_GUIDE)
    _settle(app)
    assert all(corner.isVisible() for corner in window.mini_player._round.corners)


def test_corners_take_no_clicks(server):  # noqa: F811
    holder = QWidget()
    part = QWidget(holder)
    part.resize(50, 50)
    round_corners = RoundCorners(holder, (part,), lambda: QColor('red'))
    round_corners.place()
    assert holder.childAt(1, 1) is part


def test_one_pane_has_no_edge_behind_the_picture(server):  # noqa: F811
    split = server.window.split
    assert '#000000' in split.panes[0].styleSheet()


def test_what_is_on_has_a_mark_to_play_it(server):  # noqa: F811
    _watched(server, 'news', 'kids')
    marks = [any(not label.pixmap().isNull() for label in row.findChildren(QLabel)) for row, _show, _ahead in server.screen._rows]
    assert marks == [True, True, False, False]


def test_a_recording_to_resume_stands_in_the_middle(world):  # noqa: F811
    window, screen = world.window, world.window.idle_splash
    row = next(row for row in world.pane.model.rows if row.title == 'Film')
    window.config['recording_positions'][window.recording_key(row)] = [754, 2700]
    world.pane.list.setCurrentIndex(world.pane.model.index(world.pane.model.rows.index(row)))
    window.start.refresh()
    _settle(world.app)
    widgets = screen.card_widgets
    middle = lambda widget: widget.mapTo(screen, widget.rect().center()).x()
    assert abs(middle(widgets['name']) - screen.width() // 2) <= 2 and abs(middle(widgets['bar']) - screen.width() // 2) <= 2
    assert widgets['main'].y() == widgets['other'].y() and widgets['other'].x() > widgets['main'].geometry().right()
    # Its own picture, when the server has one, and none in its place.
    assert not widgets['picture'].isVisible() and not world.calls
    row.source.raw = {'image': 'imagecache/5'}
    window.start.refresh()
    assert len(world.calls) == 1


def test_a_running_recording_shows_how_far_it_is(world):  # noqa: F811
    now = int(time.time())
    world.window._dvr_entries = [DvrEntry(uuid='on', title='On', channel_name='City', start=now - 1350, duration=2700, sched_status='recording')]
    world.pane.refresh()
    _settle(world.app)
    listed = world.pane.list
    image, place = listed.viewport().grab().toImage(), listed.visualRect(listed.model().index(0, 0))
    red = {x for y in range(place.top(), place.bottom()) for x in range(place.left() + 30, place.right())
           if image.pixelColor(x, y).name() == '#dc2626'}
    assert red and 0.4 < (max(red) - place.left()) / place.width() < 0.6


def test_live_has_a_red_dot(server):  # noqa: F811
    from tvhplayer.core.player import Timeshift
    bar = server.window.controls_bar
    fields = Timeshift._fields
    bar.set_playing(True)
    bar.set_timeshift(Timeshift(**{name: {'paused': False, 'behind': 0.0}.get(name, 600.0) for name in fields}))
    from PyQt6.QtGui import QIcon
    dot = bar.live_btn.icon().pixmap(8, 8, QIcon.Mode.Disabled).toImage().pixelColor(4, 4)
    assert dot.red() > 200 and dot.green() < 110


def test_a_mistake_in_one_kind_of_source_is_not_shown_for_another(tv):  # noqa: F811
    from PyQt6.QtWidgets import QRadioButton
    dialog = tv.ui.AddSourceDialog(tv.window, None)
    dialog.show()
    press = lambda word: next(button for button in dialog.findChildren(QWidget) if hasattr(button, 'click') and button.isVisible()
                              and button.text().replace('&', '').startswith(word)).click()
    press('Next')
    press('Next')
    wrong = lambda: [label.text() for label in dialog.findChildren(QLabel) if label.isVisible() and label.text().startswith('Enter ')]
    assert wrong() == ['Enter a web address or choose a file.']
    next(radio for radio in dialog.findChildren(QRadioButton) if 'Xtream' in radio.text().replace('&', '')).click()
    assert wrong() == []
    dialog.close()
