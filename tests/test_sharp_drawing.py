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


def _softness(image, width):
    """How many pixels along the middle are neither the dot nor what is behind it."""
    row = [image.pixelColor(x, image.height() // 2) for x in range(width)]
    return sum(1 for c in row if c.red() not in range(0, 6) and c.red() not in range(250, 256))


@pytest.mark.parametrize('scale', SCALES)
def test_dots_are_as_sharp_as_the_screen(qapp, scale):
    from PyQt6.QtWidgets import QWidget
    from tvhplayer.two_line_list import StatusDot, dot_icon

    dot = StatusDot('#000000')
    dot.resize(10, 14)
    image = _screen(10, 14, scale)
    dot.render(image, flags=QWidget.RenderFlag.DrawChildren)
    # At most one blended pixel on each side.
    assert _softness(image, image.width()) <= 2
    assert image.pixelColor(image.width() // 2, image.height() // 2).red() == 0

    image = _screen(12, 12, scale)
    painter = QPainter(image)
    dot_icon('#000000', size=12).paint(painter, QRect(0, 0, 12, 12))
    painter.end()
    assert _softness(image, image.width()) <= 2


def test_a_dot_changes_color_and_keeps_its_size(qapp):
    from tvhplayer.two_line_list import StatusDot

    dot = StatusDot()
    assert (dot.sizeHint().width(), dot.sizeHint().height()) == (10, 10)
    dot.resize(10, 10)
    dot.grab()  # Before it has a color there is nothing to draw.
    for color in ('#ff0000', '#ff0000', '#0000ff'):
        dot.set_color(color)
        assert dot.grab().toImage().pixelColor(5, 5) == QColor(color)


def test_the_window_frame_is_drawn_again_for_a_screen_of_another_density(qapp):
    from PyQt6.QtCore import QMargins, QObject
    from PyQt6.QtWidgets import QWidget
    from tvhplayer import window_frame

    class Window(QWidget):
        density = 1.0
        frame = None

        def devicePixelRatioF(self):
            return self.density

        def paintEvent(self, _event):
            self.frame._paint()

    base = next(c for c in vars(window_frame).values() if isinstance(c, type) and '_render' in vars(c))

    class Frame(base):
        renders = 0

        def __init__(self, window):
            QObject.__init__(self)
            self.window, self.margins = window, QMargins(20, 20, 20, 20)
            self._shadow_key = self._shadow = None

        def _bare(self):
            return False

        def _render(self, *args):
            self.renders += 1
            return super()._render(*args)

    window = Window()
    window.resize(200, 120)
    window.frame = frame = Frame(window)
    for density, renders in ((1.0, 1), (1.0, 1), (2.0, 2), (2.0, 2), (1.5, 3)):
        window.density = density
        window.grab()
        assert frame._shadow.devicePixelRatio() == density
        assert frame.renders == renders
