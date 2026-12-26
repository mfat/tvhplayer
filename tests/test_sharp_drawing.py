"""What the app draws itself is sharp at every screen scale (#107)."""

import pytest
from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

SCALES = (1, 1.25, 1.5, 1.75, 2, 3)


def _screen(width, height, scale):
    image = QImage(round(width * scale), round(height * scale), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(scale)
    image.fill(QColor('white'))
    return image


def _runs(values):
    """The lengths of the runs of dark pixels, and whether any pixel is a blend.

    Smooth drawing is one or two in 255 off a full pixel.
    """
    values = [0 if value < 4 else 255 if value > 251 else value for value in values]
    runs, length = [], 0
    for value in [*values, 255]:
        if value < 255:
            length += 1
        elif length:
            runs.append(length)
            length = 0
    return runs, any(value not in (0, 255) for value in values)


@pytest.mark.parametrize('scale', SCALES)
@pytest.mark.parametrize('smooth', (False, True))
def test_lines_are_equally_thick_wherever_they_are(qapp, scale, smooth):
    from tvhplayer import ui_theme

    for upright in (False, True):
        image = _screen(100, 100, scale)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, smooth)
        # As a child widget's painter starts: at its place in the window.
        painter.translate(3, 3)
        for i in range(9):
            place = QRect(i * 9, 0, 1, 90) if upright else QRect(0, i * 9, 90, 1)
            ui_theme.hairline(painter, place, QColor('black'))
        painter.end()
        middle = image.width() // 2
        values = [(image.pixelColor(i, middle) if upright else image.pixelColor(middle, i)).red()
                  for i in range(image.width())]
        runs, blurred = _runs(values)
        assert runs == [int(scale)] * 9 and not blurred


@pytest.mark.parametrize('scale', SCALES)
def test_straight_edges_of_a_box_are_not_blurred(qapp, scale):
    from tvhplayer import ui_theme

    for left in range(4, 9):
        for size in range(30, 34):
            image = _screen(50, 50, scale)
            painter = QPainter(image)
            ui_theme._box(painter, QRect(left, left, size, size), 4, None, QColor('black'))
            painter.end()
            middle = round((left + size / 2) * scale)
            for values in ([image.pixelColor(i, middle).red() for i in range(image.width())],
                           [image.pixelColor(middle, i).red() for i in range(image.height())]):
                runs, blurred = _runs(values)
                assert runs == [int(scale)] * 2 and not blurred


def test_what_moves_is_drawn_between_pixels(qapp):
    from tvhplayer import ui_theme

    image = _screen(40, 10, 1.5)
    painter = QPainter(image)
    ui_theme._box(painter, QRectF(4.5, 0, 20, 10), 0, QColor('black'))
    painter.end()
    assert 0 < image.pixelColor(6, 7).red() < 255
