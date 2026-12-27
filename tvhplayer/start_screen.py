"""What the player shows while nothing plays: the last channel, shows to watch, or a recording to go on with."""

import re
import time
from pathlib import Path

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QMenu, QProgressBar, QPushButton, QSizePolicy, QStyle, QVBoxLayout, QWidget,
)

try:
    from .a11y import describe, explain
    from .core.backdrops import BLACK, LOOKS, ON_BLACK, ON_COLOR, ON_DARK, ON_LIGHT, STILL
    from .core.suggestions import starts_parts
    from .player_bar import svg_icon
    from .start_backgrounds import paint_large, picture_colors
except ImportError:
    from a11y import describe, explain
    from core.backdrops import BLACK, LOOKS, ON_BLACK, ON_COLOR, ON_DARK, ON_LIGHT, STILL
    from core.suggestions import starts_parts
    from player_bar import svg_icon
    from start_backgrounds import paint_large, picture_colors

# Smaller than this only the logo fits, as in the corner of the guide.
LEAST = QSize(330, 210)
WIDTH = 640
# Narrower than this a show's row has no logo and no reason, and the shows that are on stand under each other.
COMPACT_WIDTH = 500
# The background moves this often, and only while it is seen.
MOTION_MS = 50
SLOWEST_MOTION_MS = 200
CROSS_SVG = ('<svg viewBox="0 0 12 12" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round">'
             '<path d="M2.5 2.5l7 7M9.5 2.5l-7 7"/></svg>')
PLAY_SVG = '<svg viewBox="0 0 24 24"><path d="M8 19V5l11 7z" fill="{c}"/></svg>'
BELL_SVG = ('<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">'
            '<path d="M6 17V11a6 6 0 0 1 12 0v6l1.5 1.6H4.5zM10 21h4"/></svg>')
BELL_ON_SVG = ('<svg viewBox="0 0 24 24" fill="{c}"><path d="M12 22a2.2 2.2 0 0 0 2.2-2.2H9.8A2.2 2.2 0 0 0 12 22zm7-5.2V11'
               'a7 7 0 0 0-5.5-6.8V3.5a1.5 1.5 0 0 0-3 0v.7A7 7 0 0 0 5 11v5.8l-1.8 1.8v.9h17.6v-.9z"/></svg>')
SLIDERS_SVG = ('<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round">'
               '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>')
# The player's own black would hide the background behind every part of this screen, so the first rule lifts it.
# What stands over a background: on black as it always was, lighter cards over a picture, white words on a
# strong color, and dark words on a light one.
_DARK = dict(text='#ededed', soft='#a9adb1', onbg='#a9adb1', card='#1d1f20', card_hover='#26292b', edge='transparent',
             chip='#2c3033', track='#3d4144', line='#2c3033', outline='#45484b', hover='#26292b', drop_hover='#45484b',
             pill='#b5d1f4', pill_edge='#3a4a5e', warm='#f5c26b', bad='#ff9a8f', mono='#c9cdd1', focus='#8db8ea')
PALETTES = {
    ON_BLACK: _DARK,
    ON_DARK: dict(_DARK, card='rgba(14, 16, 19, 173)', card_hover='rgba(34, 37, 42, 200)', edge='rgba(255, 255, 255, 18)',
                  chip='rgba(255, 255, 255, 23)', track='rgba(255, 255, 255, 41)', line='rgba(255, 255, 255, 20)',
                  hover='rgba(255, 255, 255, 18)', drop_hover='rgba(255, 255, 255, 36)'),
    ON_COLOR: dict(_DARK, onbg='#ffffff', card='rgba(12, 14, 18, 194)', card_hover='rgba(30, 33, 38, 210)',
                   edge='rgba(255, 255, 255, 26)', chip='rgba(255, 255, 255, 26)', track='rgba(255, 255, 255, 46)',
                   line='rgba(255, 255, 255, 22)', hover='rgba(255, 255, 255, 22)', drop_hover='rgba(255, 255, 255, 40)',
                   focus='#ffffff'),
    ON_LIGHT: dict(text='#1b1d1f', soft='#4b5158', onbg='#4b5158', card='rgba(255, 255, 255, 219)',
                   card_hover='rgba(255, 255, 255, 245)', edge='rgba(0, 0, 0, 15)', chip='rgba(0, 0, 0, 18)',
                   track='rgba(0, 0, 0, 36)', line='rgba(0, 0, 0, 20)', outline='#b4bbc3', hover='rgba(0, 0, 0, 13)',
                   drop_hover='rgba(0, 0, 0, 26)', pill='#1a4f9c', pill_edge='#9dbbe3', warm='#a85a00', bad='#b3261e',
                   mono='#3d4248', focus='#1c5fb8'),
}
STYLE = '''
#idle_splash QWidget { background: transparent; }
#idle_splash QLabel { color: %(text)s; background: transparent; }
#idle_splash QLabel[soft="true"] { color: %(soft)s; font-size: 12px; }
#idle_splash QLabel[heading="true"] { color: %(onbg)s; font-size: 12px; font-weight: 600; }
#idle_splash QLabel[caption="true"] { color: %(soft)s; font-size: 12px; font-weight: 600; }
#idle_splash QLabel[bad="true"] { color: %(bad)s; font-size: 12px; font-weight: 600; }
#idle_splash QLabel[name="true"] { font-size: 18px; font-weight: 600; }
#idle_splash QLabel[show="true"] { font-weight: 600; }
#idle_splash QLabel[tile_title="true"] { font-size: 15px; font-weight: 600; }
#idle_splash QLabel[clock="true"] { font-size: 15px; font-weight: 600; }
#idle_splash QLabel[warm="true"] { color: %(warm)s; font-size: 12px; font-weight: 600; }
#idle_splash QLabel[pill="true"] { color: %(pill)s; border: 1px solid %(pill_edge)s; border-radius: 9px; padding: 1px 8px;
    font-size: 11px; font-weight: 500; }
#idle_splash QLabel[play_mark="true"] { border: 1px solid %(outline)s; border-radius: 16px; }
#idle_splash #card { background: %(card)s; border: 1px solid %(edge)s; border-radius: 12px; }
#idle_splash #list { background: %(card)s; border: 1px solid %(edge)s; border-radius: 10px; }
#idle_splash #divider { background: %(line)s; border: none; }
#idle_splash QPushButton[main="true"] { background: #3584e4; color: #ffffff; border: 2px solid #3584e4; border-radius: 6px;
    font-weight: 600; padding: 0 16px; min-height: 30px; }
#idle_splash QPushButton[main="true"]:hover { background: #2a75d0; border-color: #2a75d0; }
#idle_splash QPushButton[other="true"] { background: transparent; color: %(text)s; border: 1px solid %(outline)s; border-radius: 6px;
    padding: 0 14px; min-height: 32px; }
#idle_splash QPushButton[other="true"]:hover { background: %(hover)s; }
#idle_splash QPushButton[small="true"] { background: transparent; color: %(text)s; border: 1px solid %(outline)s;
    border-radius: 14px; font-size: 12px; min-height: 26px; min-width: 104px; padding: 0 6px; }
#idle_splash QPushButton[small="true"]:checked { background: #b5d1f4; color: #15396b; border-color: #b5d1f4; font-weight: 600; }
#idle_splash QPushButton[tile="true"] { background: %(card)s; border: 1px solid %(edge)s; border-radius: 10px; }
#idle_splash QPushButton[tile="true"]:hover { background: %(card_hover)s; }
#idle_splash QPushButton[row="true"] { background: transparent; border: none; border-radius: 8px; }
#idle_splash QPushButton[row="true"]:hover { background: %(hover)s; }
#idle_splash QPushButton[drop="true"] { background: transparent; border: 2px solid transparent; border-radius: 4px; padding: 0; }
#idle_splash QPushButton[drop="true"]:hover { background: %(drop_hover)s; }
#idle_splash QPushButton[link="true"] { background: transparent; border: none; color: %(onbg)s; font-size: 12px;
    text-decoration: underline; padding: 2px 4px; }
#idle_splash QPushButton[quiet="true"] { background: transparent; border: 2px solid transparent; border-radius: 6px; color: %(onbg)s;
    font-size: 12px; min-height: 24px; padding: 0 8px; }
#idle_splash QPushButton[quiet="true"]:hover { background: %(hover)s; }
#idle_splash QPushButton:focus { border: 2px solid %(focus)s; }
#idle_splash QProgressBar { background: %(track)s; border: none; border-radius: 2px; }
#idle_splash QProgressBar::chunk { background: #3584e4; border-radius: 2px; }
'''
# Said after a channel's name, and nothing of its own.
QUALITY_WORDS = frozenset(('hd', 'sd', 'uhd', 'fhd', '4k', '8k', 'hevc', 'h265', 'hdr'))


def initials(name):
    """Up to three letters that stand for a channel without a logo: BBC, C4, SS."""
    words = [word for word in re.findall(r'[^\W_]+', str(name or ''))]
    named = [word for word in words if word.casefold() not in QUALITY_WORDS] or words
    if not named:
        return ''
    first = named[0]
    if len(first) <= 3 and (first.isupper() or any(letter.isdigit() for letter in first)):
        return first.upper()
    number = re.match(r'\d+', first)
    if number:
        # 3sat, 5STAR, 13th Street.
        return number.group()[:3] if len(number.group()) > 1 else first[:2].upper()
    # A number says more than a second word: Channel 4, Film4.
    digits = next((re.search(r'\d+', word).group() for word in named if re.search(r'\d', word)), '')
    if digits:
        return (first[0] + digits[:2]).upper()
    return (first[0] + (named[1][0] if len(named) > 1 else '')).upper()


def _color(text):
    """A color of the palettes above, which the style sheet writes as rgba(...)."""
    found = re.fullmatch(r'rgba\((\d+), (\d+), (\d+), (\d+)\)', text)
    return QColor(*map(int, found.groups())) if found else QColor(text)


def _label(text='', kind='', wrap=False):
    label = QLabel(text)
    # Names and titles come from guides and servers.
    label.setTextFormat(Qt.TextFormat.PlainText)
    if kind:
        label.setProperty(kind, True)
    if wrap:
        label.setWordWrap(True)
    else:
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def _short(kind):
    """A short label that keeps its width: a time, a reason."""
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty(kind, True)
    return label


def _button(text, kind, slot):
    button = QPushButton(text)
    button.setProperty(kind, True)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.clicked.connect(lambda _checked: slot())
    return button


def _restyle(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class LogoBox(QWidget):
    """A channel's logo, or its initials where it has none. The same size either way, so that rows stay level."""

    def __init__(self, size, palette):
        super().__init__()
        self.setFixedSize(size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._chip, self._ink = _color(palette['chip']), _color(palette['mono'])
        self._pixmap, self._key, self.letters = None, None, ''

    def show_logo(self, pixmap, letters):
        here = isinstance(pixmap, QPixmap) and not pixmap.isNull()
        key = pixmap.cacheKey() if here else None
        if key != self._key or letters != self.letters:
            self._pixmap, self._key, self.letters = pixmap if here else None, key, letters
            self.update()

    def has_logo(self):
        return self._pixmap is not None

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._chip)
        painter.drawRoundedRect(QRectF(self.rect()), 4, 4)
        if self._pixmap is not None:
            room = self.rect().adjusted(3, 3, -3, -3)
            size = self._pixmap.size() / self._pixmap.devicePixelRatio()
            size.scale(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(QRectF(room).center())
            painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
            return
        font = QFont(self.font())
        font.setPixelSize(12 if len(self.letters) < 3 else 10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(self._ink)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.letters)


class ShowRow(QPushButton):
    """A show with its channel. The whole of it plays the show, or a button at its end does something else with it.

    One that is on is a ``tile`` with how far it is; one to come is a line of a list, with when it begins.
    """

    def __init__(self, palette, tile=False, watch=None, remind=None, drop=None):
        super().__init__()
        self.tile, self._palette, self._with_logo = tile, palette, True
        self.setProperty('tile' if tile else 'row', True)
        self.setAutoDefault(False)
        self.title = _label(kind='tile_title' if tile else 'show')
        self.line, self.when = _label(kind='soft'), _short('soft')
        self.why = _short('pill')
        self.clock = _short('clock')
        self.logo = LogoBox(QSize(36, 24) if tile else QSize(44, 30), palette)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.remind_btn = self.drop_btn = self.play = None
        if remind is not None:
            self.remind_btn = _button('Remind Me', 'small', remind)
            self.remind_btn.setCheckable(True)
            self.remind_btn.setIconSize(QSize(14, 14))
        if drop is not None:
            self.drop_btn = _button('', 'drop', drop)
            self.drop_btn.setIcon(svg_icon(CROSS_SVG, palette['soft'], 12))
            self.drop_btn.setFixedSize(26, 26)
            self.drop_btn.setToolTip("Don't show this")
        if watch is not None:
            self.play = QLabel()
            self.play.setPixmap(svg_icon(PLAY_SVG, palette['text'], 16).pixmap(QSize(16, 16)))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.clicked.connect(lambda _checked: watch())
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        (self._lay_tile if tile else self._lay_row)()
        for label in (self.title, self.line, self.when, self.why, self.clock, self.bar, self.play):
            if label is not None:
                label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._has_bar = False
        self.bar.hide()

    def _lay_tile(self):
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 10, 12, 12)
        column.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.logo)
        top.addWidget(self.line, 1)
        top.addWidget(self.why, 0, Qt.AlignmentFlag.AlignVCenter)
        if self.drop_btn is not None:
            top.addWidget(self.drop_btn)
        column.addLayout(top)
        column.addWidget(self.title)
        column.addStretch(1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 4, 0)
        bottom.setSpacing(12)
        bottom.addWidget(self.bar, 1)
        bottom.addWidget(self.when)
        bottom.addStretch(0)
        if self.play is not None:
            self.play.setProperty('play_mark', True)
            self.play.setFixedSize(32, 32)
            self.play.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bottom.addWidget(self.play)
        column.addLayout(bottom)
        self.clock.setParent(self)
        self.clock.hide()

    def _lay_row(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 12, 6)
        row.setSpacing(14)
        times = QVBoxLayout()
        times.setSpacing(0)
        times.addWidget(self.clock)
        times.addWidget(self.when)
        self.clock.setMinimumWidth(62)
        row.addLayout(times)
        row.addWidget(self.logo)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(self.title)
        texts.addWidget(self.line)
        row.addLayout(texts, 1)
        row.addWidget(self.why, 0, Qt.AlignmentFlag.AlignVCenter)
        if self.remind_btn is not None:
            row.addWidget(self.remind_btn)
        if self.play is not None:
            row.addWidget(self.play)
        if self.drop_btn is not None:
            row.addWidget(self.drop_btn)
        self.bar.setParent(self)

    def sizeHint(self):
        return QSize(200, self._height())

    def minimumSizeHint(self):
        # A button asks for the room of its own words, of which this has none.
        return QSize(super().minimumSizeHint().width(), self._height())

    def _height(self):
        """More than usual where the letters are large."""
        needs = self.layout().totalMinimumSize().height() if self.layout() is not None else 0
        return max(104 if self.tile else 54, needs)

    def set_compact(self, compact):
        """With little room across, a line keeps when, what and its buttons."""
        if not self.tile:
            self.logo.setVisible(not compact and self._with_logo)
            self.why.setVisible(not compact and bool(self.why.text()))

    def show_show(self, show):
        self.title.setText(show.title)
        why, where = getattr(show, 'why', ''), getattr(show, 'where', '')
        # Where it is on stands under the title, and why it is here beside it.
        self.line.setText(where if where else show.line)
        self.why.setText(why)
        self.why.setVisible(bool(why))
        self._with_logo = show.channel is not None
        self.logo.setVisible(self._with_logo)

    def show_when(self, words, bright=False):
        if self.when.text() != words:
            self.when.setText(words)
        if bool(self.when.property('warm')) != bright:
            self.when.setProperty('soft', not bright)
            self.when.setProperty('warm', bright)
            _restyle(self.when)

    def show_progress(self, share):
        """How far a show that is on has come, or nothing where that is not known."""
        here = self.tile and share is not None
        if here != self._has_bar:
            self._has_bar = here
            self.bar.setVisible(here)
        if here:
            self.bar.setValue(round(1000 * min(1.0, max(0.0, share))))

    def show_reminder(self, on, title):
        if self.remind_btn is not None:
            self.remind_btn.setChecked(on)
            self.remind_btn.setText('Reminder On' if on else 'Remind Me')
            self.remind_btn.setIcon(svg_icon(BELL_ON_SVG, '#15396b', 14) if on else svg_icon(BELL_SVG, self._palette['text'], 14))
            describe(self.remind_btn, f"{'Reminder on for' if on else 'Remind me about'} {title}")


class StartScreen(QWidget):
    """``host`` is the main window. Its ``start_state()`` says what there is to offer; this only shows it.

    While a Chromecast plays, and where there is no room, it is the logo alone, on black.
    Behind what is offered is the background that ``host.backdrop()`` names.
    """

    LOGO_SIZE = 240
    LOGO_SMALLEST = 48
    asked = pyqtSignal(str)

    def __init__(self, host, logo_path, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName('idle_splash')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._logo_rule = ('#idle_splash #idle_logo { border-image: url("%s") 0 0 0 0 stretch stretch; }'
                           '#idle_splash #idle_cast_caption { font-size: 11pt; color: #ededed; }' % Path(logo_path).as_posix())
        self._backdrop, self._moves, self._look, self._palette = BLACK, False, None, PALETTES[ON_BLACK]
        self._restyle_for(ON_BLACK)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(12)
        layout.addStretch(1)
        self.logo = QLabel(self)
        self.logo.setObjectName('idle_logo')
        self.logo.setFixedSize(self.LOGO_SIZE, self.LOGO_SIZE)
        layout.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignHCenter)
        self.caption = QLabel(self)
        self.caption.setObjectName('idle_cast_caption')
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.caption.setWordWrap(True)
        self.caption.hide()
        layout.addWidget(self.caption)
        self.offer = QWidget()
        self.offer.setMaximumWidth(WIDTH)
        self._column = QVBoxLayout(self.offer)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(20)
        middle = QHBoxLayout()
        middle.addStretch(1)
        middle.addWidget(self.offer, 100)
        middle.addStretch(1)
        layout.addLayout(middle)
        layout.addStretch(1)
        self.offer.hide()
        self._state, self._shape, self._parts, self._rows = None, None, [], []
        self._grids, self._compact = [], False
        self.card_widgets = {}
        # Counts down what begins soon, and only while it can be seen.
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self.refresh)
        # Moves the background, by the time that passed while it was seen.
        self._motion = QTimer(self)
        self._motion.setInterval(MOTION_MS)
        self._motion.timeout.connect(self._move)
        self._seconds, self._moved_at = 0.0, None
        # What painting it takes, evened out over some frames.
        self._paint_seconds = 0.0
        self._colors, self._colors_of = None, None
        self.clear_caption()

    # While a TV plays

    def set_playing_on(self, name):
        text = f"Playing on {name}" if name else "Playing on Chromecast"
        self.caption.setText(text)
        self.caption.show()
        self._show_offer(None)
        self._fit_logo()
        describe(self, text, "The channel is playing on this Chromecast.")

    def clear_caption(self):
        self.caption.hide()
        self.caption.clear()
        describe(self, "Nothing playing", "Offers something to watch when nothing is playing")
        self.refresh()

    # The background

    def _restyle_for(self, look):
        if look != self._look:
            self._look, self._palette = look, PALETTES[look]
            self.setStyleSheet(STYLE % self._palette + self._logo_rule)
            # Its icons are of the color of its words.
            self._shape = None

    def shown_backdrop(self):
        """The background behind what is offered now. The logo alone stands on black."""
        return BLACK if self.offer.isHidden() else self._backdrop

    def is_moving(self):
        return self._motion.isActive()

    def _read_backdrop(self):
        chosen = getattr(self.host, 'backdrop', None)
        key, moves = chosen() if chosen is not None else (BLACK, False)
        if key not in LOOKS:
            key = BLACK
        if (key, moves) != (self._backdrop, self._moves):
            self._backdrop, self._moves = key, moves
            self.update()
        self._restyle_for(LOOKS[key])

    def _may_move(self):
        """Not where the style has animations turned off. Most of Qt's own do not look at what the system says."""
        return self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0

    def _run_motion(self):
        # The clock runs only while this is seen. A minimized window still counts as visible.
        wanted = (self._clock.isActive() and self.isVisible() and not self.offer.isHidden() and self._moves and self._backdrop not in STILL
                  and self._may_move())
        if wanted and not self._motion.isActive():
            self._moved_at = time.monotonic()
            self._motion.start()
        elif not wanted and self._motion.isActive():
            self._motion.stop()

    def _move(self):
        now = time.monotonic()
        # A window that was held up goes on from where it was, and does not leap.
        self._seconds += min(0.25, max(0.0, now - (self._moved_at or now)))
        self._moved_at = now
        # Where painting takes long, it moves less often, so that the window has most of the time for itself.
        pace = min(SLOWEST_MOTION_MS, max(MOTION_MS, round(4000 * self._paint_seconds)))
        if abs(pace - self._motion.interval()) > 0.2 * self._motion.interval() or pace == MOTION_MS != self._motion.interval():
            self._motion.setInterval(pace)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        key = self.shown_backdrop()
        if key == BLACK:
            painter.fillRect(self.rect(), Qt.GlobalColor.black)
        else:
            started = time.perf_counter()
            paint_large(painter, key, QRectF(self.rect()), self.devicePixelRatioF(), self._seconds, self._colors)
            self._paint_seconds += 0.3 * (time.perf_counter() - started - self._paint_seconds)

    # Room

    def _fit_logo(self):
        """The logo shrinks with a narrow or short player, down to a small icon."""
        margins = self.layout().contentsMargins()
        room_w = self.width() - margins.left() - margins.right()
        room_h = self.height() - margins.top() - margins.bottom()
        if not self.caption.isHidden():
            room_h -= self.caption.sizeHint().height() + self.layout().spacing()
        side = max(self.LOGO_SMALLEST, min(self.LOGO_SIZE, room_w, room_h))
        if side != self.logo.width():
            self.logo.setFixedSize(side, side)

    def _fit_width(self):
        """With little room across, the shows that are on stand under each other and the lines say less."""
        margins = self.layout().contentsMargins()
        compact = min(WIDTH, self.width() - margins.left() - margins.right()) < COMPACT_WIDTH
        for row, _show, _remind in self._rows:
            row.set_compact(compact)
        if compact != self._compact:
            self._compact = compact
            for grid, tiles in self._grids:
                self._place_tiles(grid, tiles)
            if self._state is not None and self.card_widgets:
                # The channel to go back to keeps its name and its button, without the picture and the description.
                self._update(self._state)

    def _place_tiles(self, grid, tiles):
        for tile in tiles:
            grid.removeWidget(tile)
        columns = 1 if self._compact or len(tiles) == 1 else 2
        for place, tile in enumerate(tiles):
            grid.addWidget(tile, place // columns, place % columns)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1 if columns == 2 else 0)
        # What it needs now is asked for at once, before the layouts have heard of it.
        if isinstance(grid.parent(), QLayout):
            grid.parent().invalidate()
        section = tiles[0].parentWidget() if tiles else None
        if section is not None:
            section.updateGeometry()

    def _fit_parts(self):
        """Leave out the last parts until the rest fits: the way to watch comes first."""
        room = self.height() - 32
        self._column.invalidate()
        for part in self._parts:
            part.show()
        for part in reversed(self._parts[1:]):
            if self._column.sizeHint().height() <= room:
                return
            part.hide()
            self._column.invalidate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_logo()
        self.refresh()
        if not self.offer.isHidden():
            self._fit_width()
            self._fit_parts()

    def showEvent(self, event):
        super().showEvent(event)
        self._clock.start()
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._clock.stop()
        self._motion.stop()

    def contextMenuEvent(self, event):
        self.host.show_video_context_menu(self.mapTo(self.parentWidget(), event.pos()))

    def mouseDoubleClickEvent(self, _event):
        self.host.toggle_fullscreen()

    def shows_problem(self):
        """Whether the channel that stopped is on the screen with its reason."""
        return self._state is not None and self._state.card is not None and self._state.card.bad and not self.offer.isHidden()

    # What is offered

    def refresh(self):
        if self.isHidden():
            return
        state = None
        if self.caption.isHidden() and self.width() >= LEAST.width() and self.height() >= LEAST.height():
            state = self.host.start_state()
        self._show_offer(state)

    def _show_offer(self, state):
        if (state is None) != self.offer.isHidden():
            # The logo alone stands on black.
            self.update()
        self.logo.setVisible(state is None)
        self.offer.setVisible(state is not None)
        self._state = state
        if state is not None:
            self._read_backdrop()
            shape = state.shape()
            if shape != self._shape:
                self._shape = shape
                self._build(state)
            self._update(state)
        self._run_motion()

    def _clear(self):
        while self._column.count():
            widget = self._column.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._parts, self._rows, self._grids, self.card_widgets = [], [], [], {}

    def _add(self, widget):
        self._column.addWidget(widget)
        self._parts.append(widget)

    def _build(self, state):
        focused = self.focusWidget()
        had_focus = focused is not None and self.isAncestorOf(focused) and focused.hasFocus()
        self._clear()
        if state.card is not None:
            self._add(self._recording(state.card) if state.card.middle else self._card(state.card))
        else:
            self._add(self._words(state.words))
        for title, shows in state.sections:
            self._add(self._section(state, title, shows))
        if state.settings:
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            line.addStretch(1)
            if state.sections:
                clear = _button('Clear Suggestions', 'quiet', self.host.dismiss_all)
                clear.setToolTip("Others appear when they are about to begin")
                line.addWidget(clear)
            link = _button('Suggestion Settings…', 'quiet', self.host.show_suggestion_settings)
            link.setIcon(svg_icon(SLIDERS_SVG, self._palette['onbg'], 14))
            link.setIconSize(QSize(14, 14))
            line.addWidget(link)
            self._add(holder)
        self._compact = None
        self._fit_width()
        self._fit_parts()
        if had_focus and 'main' in self.card_widgets:
            self.card_widgets['main'].setFocus()

    def _section(self, state, title, shows):
        """Its name, then the shows that are on side by side, or those to come as the lines of a list."""
        section = QWidget()
        column = QVBoxLayout(section)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        heading = _label(title, 'heading')
        heading.setContentsMargins(4, 0, 4, 0)
        if title in state.credits:
            words, address = state.credits[title]
            top = QHBoxLayout()
            top.setSpacing(8)
            top.addWidget(heading, 1)
            link = _button(words, 'link', lambda address=address: QDesktopServices.openUrl(QUrl(address)))
            describe(link, words, 'Opens the website')
            top.addWidget(link)
            column.addLayout(top)
        else:
            column.addWidget(heading)
        listed = any(state.is_ahead(show) for show in shows)
        rows = []
        for show in shows:
            # One that is on can be watched, and one to come can only be waited for.
            remind = state.is_ahead(show)
            row = ShowRow(self._palette, not listed, None if remind else lambda show=show: self.host.watch_suggested(show),
                          (lambda show=show: self.host.toggle_reminder(show)) if remind and state.reminds else None,
                          lambda show=show: self._ask_to_drop(show))
            describe(row.drop_btn, f"Don't show {show.title}")
            row.show_show(show)
            self._rows.append((row, show, remind))
            rows.append(row)
        if listed:
            frame = QFrame()
            frame.setObjectName('list')
            lines = QVBoxLayout(frame)
            lines.setContentsMargins(1, 4, 1, 4)
            lines.setSpacing(0)
            for place, row in enumerate(rows):
                if place:
                    divider = QFrame()
                    divider.setObjectName('divider')
                    divider.setFixedHeight(1)
                    holder = QHBoxLayout()
                    holder.setContentsMargins(16, 0, 16, 0)
                    holder.addWidget(divider)
                    lines.addLayout(holder)
                lines.addWidget(row)
            column.addWidget(frame)
        else:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(12)
            self._grids.append((grid, rows))
            self._place_tiles(grid, rows)
            column.addLayout(grid)
        return section

    def _ask_to_drop(self, show):
        """Only this time, or for good. The row may be gone by the time that is chosen, so the menu is not the row's.

        It is the window's: here it would take on the colors of this screen, under words in the theme's color.
        """
        menu = self.drop_menu = QMenu(self.window())
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction("Not This Time").triggered.connect(lambda: self.host.dismiss(show))
        menu.addAction("Don't Suggest This Show Again").triggered.connect(lambda: self.host.hide_show(show))
        button = next((row.drop_btn for row, shown, _remind in self._rows if shown is show), None)
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()) if button is not None else QCursor.pos())

    def _words(self, words):
        """A title with what to do, in the middle."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        title, text = _label(words.title, 'name', wrap=True), _label(words.text, wrap=True)
        for label in (title, text):
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(label)
        if self._look != ON_BLACK:
            # Its words stand on the background itself.
            for label in (title, text):
                label.setStyleSheet(f"color: {self._palette['onbg'] if self._look == ON_COLOR else self._palette['text']};")
        if words.button:
            column.addSpacing(8)
            self.card_widgets['main'] = _button(words.button, 'main', words.act)
            explain(self.card_widgets['main'], words.hint, words.button.rstrip('…'))
            column.addWidget(self.card_widgets['main'], 0, Qt.AlignmentFlag.AlignHCenter)
        return holder

    def _recording(self, card):
        """In the middle: the picture, what it is, how far it was watched, and the buttons."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        middle = Qt.AlignmentFlag.AlignHCenter
        picture, caption, about = QLabel(), _label(), _label()
        picture.setScaledContents(True)
        name, line = _label(kind='name', wrap=True), _label(kind='soft', wrap=True)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setTextVisible(False)
        bar.setFixedSize(240, 4)
        main = _button('', 'main', lambda: self._state.card.act())
        other = _button('Start Over', 'other', lambda: self._state.card.over())
        column.addWidget(picture, 0, middle)
        column.addSpacing(6)
        for label in (name, line):
            label.setAlignment(middle)
            column.addWidget(label)
        column.addSpacing(6)
        column.addWidget(bar, 0, middle)
        column.addSpacing(10)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        buttons.addWidget(main)
        buttons.addWidget(other)
        buttons.addStretch(1)
        column.addLayout(buttons)
        for unused in (caption, about):
            unused.setParent(holder)
            unused.hide()
        self.card_widgets = dict(picture=picture, caption=caption, name=name, line=line, main=main, bar=bar, about=about, other=other)
        return holder

    def _card(self, card):
        """The channel to go back to: its picture, what is on it and how far that is, and the button to watch.

        With a show's title, that leads and the channel's name stands small above it. ``line`` then says
        until when it runs, beside how far it is.
        """
        frame = QFrame()
        frame.setObjectName('card')
        row = QHBoxLayout(frame)
        row.setContentsMargins(16, 16, 16, 16)
        row.setSpacing(16)
        picture = QLabel()
        picture.setFixedSize(208, 117)
        picture.setScaledContents(True)
        picture.hide()
        row.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        logo = LogoBox(QSize(36, 24), self._palette)
        caption = _short('bad' if card.bad else 'caption')
        top.addWidget(logo)
        top.addWidget(caption)
        widgets = dict(picture=picture, caption=caption, logo=logo)
        line, about = _label(kind='soft' if card.title else ''), _label(kind='soft', wrap=True)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        if card.title:
            dot, name = _short('caption'), _label(kind='caption')
            dot.setText('·')
            top.addWidget(dot)
            top.addWidget(name, 1)
            widgets.update(name=name, title=_label(kind='name'))
            texts.addLayout(top)
            texts.addWidget(widgets['title'])
        else:
            top.addStretch(1)
            widgets['name'] = _label(kind='name')
            texts.addLayout(top)
            texts.addWidget(widgets['name'])
            texts.addWidget(line)
        small = QFont(about.font())
        small.setPixelSize(12)
        about.setMaximumHeight(QFontMetrics(small).lineSpacing() * 2)
        texts.addWidget(about)
        texts.addStretch(1)
        if card.title:
            # Until when stays as wide as its words, beside the bar.
            line.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            how_far = QHBoxLayout()
            how_far.setSpacing(12)
            how_far.addWidget(bar, 1)
            how_far.addWidget(line)
            texts.addSpacing(4)
            texts.addLayout(how_far)
        else:
            texts.addWidget(bar)
        row.addLayout(texts, 1)
        main = _button('', 'main', lambda: self._state.card.act())
        main.setIconSize(QSize(16, 16))
        other = _button('Start Over', 'other', lambda: self._state.card.over())
        buttons = QVBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        buttons.addWidget(main)
        buttons.addWidget(other)
        buttons.addStretch(1)
        row.addLayout(buttons)
        widgets.update(line=line, main=main, bar=bar, about=about, other=other)
        self.card_widgets = widgets
        return frame

    def _update(self, state):
        card, widgets = state.card, self.card_widgets
        if card is not None:
            texts = dict(caption=card.caption, name=card.name, title=card.title, about=card.about,
                         line=card.until if card.title else card.line)
            for key, text in texts.items():
                if key not in widgets:
                    continue
                if widgets[key].text() != text:
                    widgets[key].setText(text)
                    widgets[key].setToolTip(text if key != 'caption' else '')
                # With little room across, the description gives way.
                widgets[key].setVisible(bool(text) and not (key == 'about' and self._compact and not card.middle))
            if widgets['main'].text() != card.word:
                widgets['main'].setText(card.word)
                if card.word == 'Watch':
                    widgets['main'].setIcon(svg_icon(PLAY_SVG, '#ffffff', 16))
                describe(widgets['main'], f'{card.word} {card.name}')
            widgets['bar'].setVisible(card.progress is not None)
            widgets['bar'].setValue(round(1000 * (card.progress or 0)))
            widgets['other'].setVisible(card.over is not None)
            if 'logo' in widgets:
                widgets['logo'].setVisible(card.channel is not None)
                if card.channel is not None:
                    widgets['logo'].show_logo(state.logo(card.channel), initials(card.channel.name))
            pixmap = card.picture
            here = isinstance(pixmap, QPixmap) and not pixmap.isNull()
            widgets['picture'].setVisible(here and (card.middle or not self._compact))
            if here and widgets['picture'].property('key') != pixmap.cacheKey():
                widgets['picture'].setProperty('key', pixmap.cacheKey())
                # A poster is upright.
                height, widest = (144, 256) if card.middle else (117, 208)
                widgets['picture'].setFixedSize(min(widest, max(40, round(height * pixmap.width() / pixmap.height()))), height)
                widgets['picture'].setPixmap(pixmap)
            self._take_colors(pixmap if here else None)
        else:
            self._take_colors(None)
        now = time.time()
        for row, show, remind in self._rows:
            words, bright = state.when(show, remind)
            if remind and not row.tile:
                clock, until, close = starts_parts(show.start, now)
                row.clock.setText(clock)
                row.show_when(until, close)
            else:
                row.show_when(words, bright)
                row.show_progress(state.progress(show))
            describe(row, f'{show.title}, {show.line}, {words}')
            if show.channel is not None:
                row.logo.show_logo(state.logo(show.channel), initials(show.channel.name))
            if remind and state.reminds:
                row.show_reminder(self.host.has_reminder(show), show.title)

    def _take_colors(self, pixmap):
        """The colors of the picture, for the background that is made of them. Looked at once for each picture."""
        key = pixmap.cacheKey() if pixmap is not None else None
        if key != self._colors_of:
            self._colors_of, self._colors = key, picture_colors(pixmap)
            self.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._shape = None
            self.refresh()


class Card:
    """The one thing to do first.

    ``title`` is the show that is on the channel, with ``until`` when it runs. ``channel`` gives its logo.
    """

    def __init__(self, caption, name, line, word, act, about='', picture=None, bad=False, progress=None, over=None, middle=False,
                 title='', until='', channel=None):
        self.caption, self.name, self.line, self.word, self.act = caption, name, line, word, act
        self.about, self.picture, self.bad, self.progress, self.over = about, picture, bad, progress, over
        self.middle, self.title, self.until, self.channel = middle, title, until, channel


class Words:
    def __init__(self, title, text, button='', act=None, hint=''):
        self.title, self.text, self.button, self.act, self.hint = title, text, button, act, hint


class StartState:
    """What the window offers now. ``when`` gives the words at the end of a show's row.

    ``logo`` gives the picture of a channel's logo once it is here, and None until then or where there is none.
    """

    def __init__(self, card=None, words=None, sections=(), settings=False, reminds=False, when=None, credits=None, logo=None):
        self.card, self.words, self.sections, self.settings, self.reminds = card, words, list(sections), settings, reminds
        # Who is to be named beside a section: ``{its title: (words, address)}``.
        self.credits = credits or {}
        self.when = when or (lambda show, remind: ('', False))
        self.logo = logo or (lambda channel: None)
        self.now = time.time()

    def shape(self):
        """The same as long as only times and texts of the same shows change."""
        return (self.card is not None and (self.card.bad, self.card.middle, bool(self.card.title)),
                self.card is None and (self.words.title, self.words.button),
                tuple((title, tuple((show.title, show.line, show.start, self.is_ahead(show)) for show in shows))
                      for title, shows in self.sections), self.settings, self.reminds, tuple(self.credits.items()))

    def is_ahead(self, show):
        return show.start > self.now

    def progress(self, show):
        """The share of a show that is over, or of a movie that was watched. None where that is not known."""
        length = getattr(show, 'duration', 0)
        if length:
            return getattr(show, 'position', 0) / length
        if show.start and show.stop and show.stop > show.start:
            return (time.time() - show.start) / (show.stop - show.start)
        return None
