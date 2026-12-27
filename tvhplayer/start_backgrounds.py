"""Paints the backgrounds of the start screen, and offers them in Settings.

Each is drawn for a moment in time, in seconds, so that the screen decides when
it moves. Nothing here keeps a timer. The soft ones are drawn small and
enlarged, which costs a fraction of drawing them at the size of the window.
"""

import math
import random

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import QButtonGroup, QSizePolicy, QToolButton, QWidget

try:
    from .a11y import describe
    from .core.backdrops import BACKDROPS, BLACK, RANDOM
    from .player_bar import svg_icon
    from .settings_widgets import FlowLayout
except ImportError:
    from a11y import describe
    from core.backdrops import BACKDROPS, BLACK, RANDOM
    from player_bar import svg_icon
    from settings_widgets import FlowLayout

# The size the backgrounds were designed at; they stretch to the room there is.
DESIGN = QSize(1040, 800)
# A soft background is drawn at this fraction of its size.
SOFT_SCALE = 8
# More pixels than this, and a background is drawn at half its size.
LARGE_PIXELS = 2560 * 1200
WAVE_STEPS = 64
THUMB_SIZE = QSize(104, 65)
SHUFFLE_SVG = ('<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
               '<path d="M3 7h3.5c2 0 3.2 1 4.3 2.6l2.4 4.8C14.3 16 15.5 17 17.5 17H21M3 17h3.5c1.4 0 2.4-.5 3.2-1.4'
               'M21 7h-3.5c-1.4 0-2.4.5-3.2 1.4M18.5 4.5L21 7l-2.5 2.5M18.5 14.5L21 17l-2.5 2.5"/></svg>')
# The colors of From the picture until a picture gives its own.
PICTURE_COLORS = ('#1c7a74', '#1f55a0', '#9a6a2c', '#274a8a')


def _rgba(red, green, blue, alpha):
    return QColor(red, green, blue, round(alpha * 255))


def _ground(painter, rect, stops, across=0.3):
    """From the top left to the bottom, leaning ``across`` of the width."""
    gradient = QLinearGradient(rect.topLeft(), QPointF(rect.left() + rect.width() * across, rect.bottom()))
    for place, color in stops:
        gradient.setColorAt(place, QColor(color))
    painter.fillRect(rect, QBrush(gradient))


def _wave(rect, base, first, second, phase1, phase2, shift):
    """Points of a line across the room, one wavelength wide, moved by ``shift`` wavelengths."""
    scale = rect.height() / DESIGN.height()
    points = []
    for step in range(WAVE_STEPS + 1):
        place = step / WAVE_STEPS
        turn = 2 * math.pi * (place + shift)
        height = base + first * math.sin(turn + phase1) + second * math.sin(2 * turn + phase2)
        points.append(QPointF(rect.left() + place * rect.width(), rect.top() + height * scale))
    return points


def _ribbon(painter, rect, seconds, base, thick, sizes, phases, fill, edge, period, way=1):
    shift = way * seconds / period
    top = _wave(rect, base, sizes[0], sizes[1], phases[0], phases[1], shift)
    bottom = _wave(rect, base + thick, sizes[2], sizes[3], phases[2], phases[3], shift)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawPolygon(QPolygonF(top + bottom[::-1]))
    if edge is not None:
        painter.setPen(QPen(edge, 1.5))
        painter.drawPolyline(QPolygonF(top))


def _hill(painter, rect, seconds, base, sizes, phases, fill, period, way=1, edge=None):
    top = _wave(rect, base, sizes[0], sizes[1], phases[0], phases[1], way * seconds / period)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawPolygon(QPolygonF(top + [rect.bottomRight(), rect.bottomLeft()]))
    if edge is not None:
        painter.setPen(QPen(edge, 1.5))
        painter.drawPolyline(QPolygonF(top))


def _glow(painter, center, radius, color, strength=1.0):
    """A soft round light that fades to nothing at its edge."""
    gradient = QRadialGradient(center, radius)
    for place, share in ((0.0, 1.0), (0.45, 0.6), (0.8, 0.15), (1.0, 0.0)):
        shade = QColor(color)
        shade.setAlphaF(shade.alphaF() * share * strength)
        gradient.setColorAt(place, shade)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawEllipse(center, radius, radius)


def _sway(seconds, period, delay=0.0):
    """Between 0 and 1 and back, slowly at both ends."""
    return 0.5 - 0.5 * math.cos(math.pi * (seconds + delay) / period)


def _soft(painter, rect, draw):
    """Draw small, with ``draw(painter, rect)``, and enlarge: what is soft loses nothing by it."""
    size = QSize(max(8, round(rect.width() / SOFT_SCALE)), max(8, round(rect.height() / SOFT_SCALE)))
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    small = QPainter(image)
    small.setRenderHint(QPainter.RenderHint.Antialiasing)
    small.scale(size.width() / rect.width(), size.height() / rect.height())
    small.translate(-rect.left(), -rect.top())
    draw(small, rect)
    small.end()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(rect, image)
    painter.restore()


def _spots(seed, count, sizes):
    """Where things float, the same on every run: ``(x, y, size, pick, period, delay)`` in shares of the room."""
    chooser = random.Random(seed)
    return [(chooser.uniform(-0.02, 0.98), chooser.uniform(0.02, 0.96), chooser.choice(sizes), chooser.random(),
             chooser.uniform(18, 44), chooser.uniform(0, 30)) for _ in range(count)]


DRIFT_SPOTS = _spots(7, 26, (6, 8, 10, 14, 20, 28, 44, 64))
BLOSSOM_SPOTS = _spots(11, 16, (50, 70, 90, 130, 180, 240))
BLOSSOM_COLORS = (_rgba(244, 114, 182, 0.22), _rgba(167, 139, 250, 0.20), _rgba(251, 146, 60, 0.18), _rgba(255, 255, 255, 0.65))


# The backgrounds

def _flow(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#0a1430'), (0.55, '#0f1b46'), (1, '#1b1650')))
    _ribbon(painter, rect, seconds, 250, 220, (70, 26, 90, 20), (0.3, 1.9, 1.1, 0.4), _rgba(96, 150, 255, 0.10), _rgba(190, 215, 255, 0.20), 110)
    _ribbon(painter, rect, seconds, 380, 170, (90, 18, 60, 30), (2.4, 0.2, 3.0, 2.2), _rgba(140, 120, 255, 0.09), _rgba(205, 195, 255, 0.16), 150, -1)
    _ribbon(painter, rect, seconds, 500, 200, (60, 34, 80, 16), (4.1, 3.3, 5.0, 1.0), _rgba(80, 200, 230, 0.07), _rgba(180, 235, 250, 0.16), 85)
    _ribbon(painter, rect, seconds, 610, 150, (80, 22, 50, 26), (5.3, 4.4, 0.2, 5.1), _rgba(96, 150, 255, 0.08), _rgba(190, 215, 255, 0.12), 190, -1)


def _picture(painter, rect, seconds, colors):
    colors = colors or [QColor(color) for color in PICTURE_COLORS]
    painter.fillRect(rect, QColor('#0b0d10'))
    places = ((0.17, 0.2, 0.42, 44), (0.8, 0.12, 0.40, 58), (0.88, 0.88, 0.36, 50), (0.13, 0.9, 0.34, 66))

    def draw(small, room):
        for (x, y, size, period), color in zip(places, colors):
            moved = _sway(seconds, period)
            center = QPointF(room.left() + (x + 0.08 * moved) * room.width(), room.top() + (y + 0.07 * moved) * room.height())
            shade = QColor(color)
            shade.setAlphaF(0.62)
            _glow(small, center, size * room.width(), shade)

    _soft(painter, rect, draw)


def _rings(painter, rect, _seconds, _colors):
    painter.fillRect(rect, QColor('#111315'))
    _soft(painter, rect, lambda small, room: _glow(
        small, QPointF(room.left() + 0.88 * room.width(), room.top() - 0.05 * room.height()), 0.55 * room.width(), _rgba(53, 132, 228, 0.34)))
    scale = rect.height() / DESIGN.height()
    center = QPointF(rect.left() - 80 * scale, rect.bottom() + 80 * scale)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(_rgba(255, 255, 255, 0.05), 1))
    reach = math.hypot(rect.width(), rect.height()) + 160 * scale
    radius = 120 * scale
    while radius < reach:
        painter.drawEllipse(center, radius, radius)
        radius += 56 * scale


def _drift(painter, rect, seconds, _colors):
    painter.fillRect(rect, QColor('#0c0f16'))
    _soft(painter, rect, lambda small, room: _glow(
        small, QPointF(room.center().x(), room.top() + 1.15 * room.height()), 0.62 * room.width(), _rgba(53, 132, 228, 0.42)))
    scale = rect.height() / DESIGN.height()
    for x, y, size, pick, period, delay in DRIFT_SPOTS:
        moved = _sway(seconds, period, delay)
        center = QPointF(rect.left() + x * rect.width() + 36 * scale * moved, rect.top() + y * rect.height() - 70 * scale * moved)
        if size < 12:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_rgba(150, 190, 255, 0.12 + 0.2 * pick))
            painter.drawEllipse(center, size * scale / 2, size * scale / 2)
        else:
            _glow(painter, center, size * scale * 0.7, _rgba(150, 190, 255, 0.10 + 0.14 * pick))


def _vivid_flow(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#1e40af'), (0.52, '#5b21b6'), (1, '#9d174d')))
    _ribbon(painter, rect, seconds, 230, 230, (70, 26, 90, 20), (0.3, 1.9, 1.1, 0.4), _rgba(56, 189, 248, 0.15), _rgba(255, 255, 255, 0.34), 100)
    _ribbon(painter, rect, seconds, 370, 180, (90, 18, 60, 30), (2.4, 0.2, 3.0, 2.2), _rgba(244, 114, 182, 0.15), _rgba(255, 255, 255, 0.26), 140, -1)
    _ribbon(painter, rect, seconds, 500, 200, (60, 34, 80, 16), (4.1, 3.3, 5.0, 1.0), _rgba(129, 140, 248, 0.16), _rgba(255, 255, 255, 0.26), 80)
    _ribbon(painter, rect, seconds, 620, 150, (80, 22, 50, 26), (5.3, 4.4, 0.2, 5.1), _rgba(251, 146, 60, 0.13), _rgba(255, 255, 255, 0.20), 180, -1)


def _sun(painter, rect, color, glow):
    scale = rect.height() / DESIGN.height()
    center = QPointF(rect.left() + 0.876 * rect.width(), rect.top() + 0.16 * rect.height())
    _glow(painter, center, 170 * scale, glow)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(center, 72 * scale, 72 * scale)


def _sunset(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#3b1a8f'), (0.45, '#7c1f8a'), (1, '#b0204f')), across=0)
    _sun(painter, rect, '#fbbf24', _rgba(251, 191, 36, 0.45))
    _hill(painter, rect, seconds, 470, (46, 18), (0.6, 2.0), _rgba(157, 23, 77, 0.75), 160)
    _hill(painter, rect, seconds, 575, (38, 22), (2.8, 0.7), _rgba(190, 24, 60, 0.80), 110, -1)
    _hill(painter, rect, seconds, 665, (30, 14), (4.4, 3.1), _rgba(194, 65, 12, 0.92), 75)
    _hill(painter, rect, seconds, 752, (20, 10), (1.5, 5.0), _rgba(234, 120, 20, 0.95), 50, -1)


def _aurora(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#053b3a'), (1, '#0b2350')), across=0)
    streaks = ((0.06, 0.11, '#10b981', -12, 34), (0.28, 0.10, '#22d3ee', 8, 46), (0.54, 0.13, '#34d399', -6, 40),
               (0.75, 0.10, '#a78bfa', 12, 52), (0.96, 0.12, '#2dd4bf', -10, 38))

    def draw(small, room):
        for x, width, color, lean, period in streaks:
            moved = _sway(seconds, period)
            small.save()
            small.translate(room.left() + (x + 0.08 * moved) * room.width(), room.center().y() + 0.04 * moved * room.height())
            small.rotate(lean)
            small.scale(1, 0.65 * room.height() / (width * room.width()))
            shade = QColor(color)
            shade.setAlphaF(0.5)
            _glow(small, QPointF(0, 0), width * room.width(), shade)
            small.restore()

    _soft(painter, rect, draw)


def _prism(painter, rect, seconds, _colors):
    painter.fillRect(rect, QColor('#1e3a8a'))
    scale = rect.height() / DESIGN.height()
    beams = ((-0.25, 300, '#2563eb', 0.85, 70), (0.04, 240, '#7c3aed', 0.70, 95), (0.29, 280, '#c026a8', 0.62, 60),
             (0.58, 220, '#d9480f', 0.60, 85), (0.81, 320, '#0e7490', 0.75, 110))
    painter.setPen(Qt.PenStyle.NoPen)
    for x, width, color, strength, period in beams:
        painter.save()
        painter.translate(rect.left() + x * rect.width() + (width / 2 + 120 * _sway(seconds, period)) * scale, rect.center().y())
        painter.rotate(28)
        shade = QColor(color)
        shade.setAlphaF(strength)
        painter.setBrush(shade)
        reach = rect.width() + rect.height()
        painter.drawRect(QRectF(-width * scale / 2, -reach, width * scale, 2 * reach))
        painter.restore()


def _signal(painter, rect, seconds, _colors):
    center = QPointF(rect.left() + 0.75 * rect.width(), rect.top() + 0.25 * rect.height())
    gradient = QRadialGradient(center, rect.width())
    for place, color in ((0, '#12978c'), (0.4, '#0f766e'), (1, '#0b4f6c')):
        gradient.setColorAt(place, QColor(color))
    painter.fillRect(rect, QBrush(gradient))
    # Each ring takes the place of the next one in nine seconds, so that they never end.
    scale, grown = rect.height() / DESIGN.height(), (seconds / 9.0) % 1.0
    reach = math.hypot(rect.width(), rect.height())
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for ring in range(14):
        radius = 60 * scale * 1.35 ** (ring + grown)
        if radius > reach:
            break
        # The one that begins fades in.
        strength = min(0.42, 0.14 + 0.03 * (ring + grown)) * (grown if ring == 0 else 1.0)
        painter.setPen(QPen(_rgba(255, 255, 255, strength), 1.5))
        painter.drawEllipse(center, radius, radius)


def _daylight(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#dcebfb'), (1, '#f7efe4')), across=0)
    white = _rgba(255, 255, 255, 0.95)
    _ribbon(painter, rect, seconds, 250, 230, (70, 26, 90, 20), (0.3, 1.9, 1.1, 0.4), _rgba(59, 130, 246, 0.16), white, 100)
    _ribbon(painter, rect, seconds, 400, 190, (90, 18, 60, 30), (2.4, 0.2, 3.0, 2.2), _rgba(236, 72, 153, 0.11), white, 140, -1)
    _ribbon(painter, rect, seconds, 540, 210, (60, 34, 80, 16), (4.1, 3.3, 5.0, 1.0), _rgba(245, 158, 11, 0.14), white, 80)


def _meadow(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#dff3ea'), (1, '#f7f4dc')), across=0)
    _sun(painter, rect, '#ffe9a3', _rgba(255, 233, 163, 0.7))
    white = _rgba(255, 255, 255, 0.95)
    _hill(painter, rect, seconds, 470, (46, 18), (0.6, 2.0), _rgba(52, 168, 120, 0.20), 160, edge=white)
    _hill(painter, rect, seconds, 575, (38, 22), (2.8, 0.7), _rgba(110, 190, 90, 0.22), 110, -1, edge=white)
    _hill(painter, rect, seconds, 670, (30, 14), (4.4, 3.1), _rgba(240, 200, 80, 0.28), 75, edge=white)


def _blossom(painter, rect, seconds, _colors):
    _ground(painter, rect, ((0, '#fde6ee'), (1, '#ece4fb')))
    scale = rect.height() / DESIGN.height()
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y, size, pick, period, delay in BLOSSOM_SPOTS:
        moved = _sway(seconds, period, delay)
        painter.setBrush(BLOSSOM_COLORS[int(pick * len(BLOSSOM_COLORS)) % len(BLOSSOM_COLORS)])
        painter.drawEllipse(QPointF(rect.left() + x * rect.width() + 40 * scale * moved,
                                    rect.top() + y * rect.height() - 60 * scale * moved), size * scale / 2, size * scale / 2)


PAINTERS = {
    'flow': _flow, 'picture': _picture, 'rings': _rings, 'drift': _drift, 'vivid_flow': _vivid_flow, 'sunset': _sunset,
    'aurora': _aurora, 'prism': _prism, 'signal': _signal, 'daylight': _daylight, 'meadow': _meadow, 'blossom': _blossom,
}


def paint_backdrop(painter, key, rect, seconds=0.0, colors=None):
    """Fill ``rect`` with the background ``key`` as it is ``seconds`` after it began. An unknown one is black."""
    rect = QRectF(rect)
    draw = PAINTERS.get(key)
    if draw is None or rect.width() < 1 or rect.height() < 1:
        painter.fillRect(rect, Qt.GlobalColor.black)
        return
    painter.save()
    # Within what is already cut out: the small pictures of Settings have round corners.
    painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw(painter, rect, seconds, colors)
    painter.restore()


def paint_large(painter, key, rect, density=1.0, seconds=0.0, colors=None):
    """As ``paint_backdrop``. In a very large window it is drawn at half the size and enlarged, which takes far less time."""
    rect = QRectF(rect)
    size = QSize(round(rect.width() * density / 2), round(rect.height() * density / 2))
    if 4 * size.width() * size.height() <= LARGE_PIXELS:
        paint_backdrop(painter, key, rect, seconds, colors)
        return
    image = QImage(size, QImage.Format.Format_RGB32)
    half = QPainter(image)
    half.scale(size.width() / rect.width(), size.height() / rect.height())
    half.translate(-rect.left(), -rect.top())
    paint_backdrop(half, key, rect, seconds, colors)
    half.end()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(rect, image)
    painter.restore()


def picture_colors(pixmap):
    """Four colors of a program's picture, one from each corner, dark enough to stand behind light words."""
    if pixmap is None or pixmap.isNull():
        return None
    small = pixmap.toImage().scaled(2, 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    colors = []
    for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)):
        color = small.pixelColor(x, y)
        hue, saturation, lightness, _alpha = color.getHslF()
        colors.append(QColor.fromHslF(max(hue, 0.0), min(1.0, saturation * 1.2 + 0.1), min(0.42, max(0.22, lightness))))
    return colors


def thumbnail(key, size=THUMB_SIZE, density=1.0, mark='#ededed'):
    """A small picture of a background for Settings, with round corners."""
    pixmap = QPixmap(round(size.width() * density), round(size.height() * density))
    pixmap.setDevicePixelRatio(density)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0, 0, size.width(), size.height())
    shape = QPainterPath()
    shape.addRoundedRect(rect, 6, 6)
    painter.setClipPath(shape)
    if key == RANDOM:
        painter.fillRect(rect, QColor('#2b2f33'))
        svg_icon(SHUFFLE_SVG, mark, 24).paint(painter, rect.toRect(), Qt.AlignmentFlag.AlignCenter)
    elif key == BLACK:
        painter.fillRect(rect, Qt.GlobalColor.black)
    else:
        paint_backdrop(painter, key, rect, 12.0)
    painter.setClipping(False)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(_rgba(128, 128, 128, 0.45), 1))
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
    painter.end()
    return pixmap


class BackdropChooser(QWidget):
    """The backgrounds as small pictures, one of them chosen. ``picked`` names the one that was clicked.

    As many side by side as the window has room for, so that a narrow one is not widened.
    """

    picked = pyqtSignal(str)

    def __init__(self, chosen, parent=None):
        super().__init__(parent)
        tiles = FlowLayout(6)
        tiles.setContentsMargins(0, 2, 0, 0)
        self.setLayout(tiles)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setStyleSheet(
            'QToolButton { border: 2px solid transparent; border-radius: 10px; padding: 4px 2px 2px 2px; background: transparent; }'
            'QToolButton:hover { background: rgba(128, 128, 128, 40); }'
            'QToolButton:checked { border-color: palette(highlight); font-weight: 600; }'
            'QToolButton:focus { border-color: palette(highlight); }')
        self._group = QButtonGroup(self)
        self.tiles = {}
        density = self.devicePixelRatioF()
        for key, title in [(RANDOM, 'Random'), *((key, title) for key, title, _look in BACKDROPS)]:
            tile = QToolButton()
            tile.setCheckable(True)
            tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            tile.setIcon(_icon(thumbnail(key, density=density)))
            tile.setIconSize(THUMB_SIZE)
            tile.setText(title)
            tile.setFixedWidth(THUMB_SIZE.width() + 16)
            tile.setChecked(key == chosen)
            describe(tile, f'{title} background',
                     'A different background each time TVHplayer starts' if key == RANDOM else 'Shown while nothing is playing')
            tile.clicked.connect(lambda _checked, key=key: self.picked.emit(key))
            self._group.addButton(tile)
            tiles.addWidget(tile)
            self.tiles[key] = tile

    def chosen(self):
        return next((key for key, tile in self.tiles.items() if tile.isChecked()), RANDOM)


def _icon(pixmap):
    from PyQt6.QtGui import QIcon

    icon = QIcon()
    # The same picture while it is chosen, pressed or without the window's focus.
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected, QIcon.Mode.Disabled):
        for state in (QIcon.State.Off, QIcon.State.On):
            icon.addPixmap(pixmap, mode, state)
    return icon
