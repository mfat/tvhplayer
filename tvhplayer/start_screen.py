"""What the player shows while nothing plays: the last channel, shows to watch, or a recording to go on with."""

import time
from pathlib import Path

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCursor, QDesktopServices, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

try:
    from .a11y import describe, explain
    from .player_bar import svg_icon
except ImportError:
    from a11y import describe, explain
    from player_bar import svg_icon

# Smaller than this only the logo fits, as in the corner of the guide.
LEAST = QSize(330, 210)
WIDTH = 500
CROSS_SVG = ('<svg viewBox="0 0 12 12" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round">'
             '<path d="M2.5 2.5l7 7M9.5 2.5l-7 7"/></svg>')
PLAY_SVG = '<svg viewBox="0 0 24 24"><path d="M8 19V5l11 7z" fill="{c}"/></svg>'
STYLE = '''
#idle_splash { background-color: black; }
#idle_splash QLabel { color: #ededed; background: transparent; }
#idle_splash QLabel[soft="true"] { color: #a9adb1; font-size: 12px; }
#idle_splash QLabel[heading="true"] { color: #a9adb1; font-size: 12px; font-weight: 600; }
#idle_splash QLabel[bad="true"] { color: #ff9a8f; font-size: 12px; }
#idle_splash QLabel[name="true"] { font-size: 16px; font-weight: 600; }
#idle_splash QLabel[show="true"] { font-weight: 600; }
#idle_splash #card { background: #1d1f20; border-radius: 10px; }
#idle_splash QPushButton[main="true"] { background: #3584e4; color: #ffffff; border: 2px solid #3584e4; border-radius: 6px;
    font-weight: 600; padding: 0 16px; min-height: 30px; }
#idle_splash QPushButton[main="true"]:hover { background: #2a75d0; border-color: #2a75d0; }
#idle_splash QPushButton[other="true"] { background: transparent; color: #ededed; border: 1px solid #45484b; border-radius: 6px;
    padding: 0 14px; min-height: 32px; }
#idle_splash QPushButton[other="true"]:hover { background: #26292b; }
#idle_splash QPushButton[small="true"] { background: transparent; color: #ededed; border: 1px solid #45484b; border-radius: 4px;
    font-size: 12px; min-height: 26px; min-width: 98px; padding: 0; }
#idle_splash QPushButton[small="true"]:checked { background: #b5d1f4; color: #15396b; border-color: #b5d1f4; }
#idle_splash QPushButton[row="true"] { background: transparent; border: none; border-radius: 6px; }
#idle_splash QPushButton[row="true"]:hover { background: #1d1f20; }
#idle_splash QPushButton[drop="true"] { background: transparent; border: 2px solid transparent; border-radius: 4px; padding: 0; }
#idle_splash QPushButton[drop="true"]:hover { background: #45484b; }
#idle_splash QPushButton[link="true"] { background: transparent; border: none; color: #a9adb1; font-size: 12px;
    text-decoration: underline; padding: 2px 4px; }
#idle_splash QPushButton:focus { border: 2px solid #8db8ea; }
#idle_splash QProgressBar { background: #3d4144; border: none; border-radius: 2px; }
#idle_splash QProgressBar::chunk { background: #3584e4; border-radius: 2px; }
'''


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


def _button(text, kind, slot):
    button = QPushButton(text)
    button.setProperty(kind, True)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.clicked.connect(lambda _checked: slot())
    return button


class ShowRow(QPushButton):
    """A show with its channel. The whole row plays it, or a button at its end does something else with it."""

    def __init__(self, watch=None, remind=None, drop=None):
        super().__init__()
        self.setProperty('row', True)
        self.setAutoDefault(False)
        self.setMinimumHeight(48)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 4, 12, 4)
        row.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title, self.line, self.when = _label(kind='show'), _label(kind='soft'), QLabel()
        texts.addWidget(self.title)
        texts.addWidget(self.line)
        row.addLayout(texts, 1)
        row.addWidget(self.when)
        for label in (self.title, self.line, self.when):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.remind_btn = None
        if remind is not None:
            self.remind_btn = _button('Remind Me', 'small', remind)
            self.remind_btn.setCheckable(True)
            row.addWidget(self.remind_btn)
        if watch is not None:
            play = QLabel()
            play.setPixmap(svg_icon(PLAY_SVG, '#ededed', 16).pixmap(QSize(16, 16)))
            play.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            row.addWidget(play)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.clicked.connect(lambda _checked: watch())
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.drop_btn = None
        if drop is not None:
            self.drop_btn = _button('', 'drop', drop)
            self.drop_btn.setIcon(svg_icon(CROSS_SVG, '#a9adb1', 12))
            self.drop_btn.setFixedSize(26, 26)
            self.drop_btn.setToolTip("Don't show this")
            row.addWidget(self.drop_btn)

    def sizeHint(self):
        return QSize(200, 48)

    def show_when(self, words, bright=False):
        if self.when.text() != words:
            self.when.setText(words)
            self.when.setProperty('soft', not bright)
            self.when.style().unpolish(self.when)
            self.when.style().polish(self.when)

    def show_reminder(self, on, title):
        if self.remind_btn is not None:
            self.remind_btn.setChecked(on)
            self.remind_btn.setText('Reminder On' if on else 'Remind Me')
            describe(self.remind_btn, f"{'Reminder on for' if on else 'Remind me about'} {title}")


class StartScreen(QWidget):
    """``host`` is the main window. Its ``start_state()`` says what there is to offer; this only shows it.

    While a Chromecast plays, and where there is no room, it is the logo alone.
    """

    LOGO_SIZE = 240
    LOGO_SMALLEST = 48
    asked = pyqtSignal(str)

    def __init__(self, host, logo_path, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName('idle_splash')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(STYLE + ('#idle_splash #idle_logo { border-image: url("%s") 0 0 0 0 stretch stretch; }'
                                    '#idle_splash #idle_cast_caption { font-size: 11pt; }' % Path(logo_path).as_posix()))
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
        self._column.setSpacing(16)
        middle = QHBoxLayout()
        middle.addStretch(1)
        middle.addWidget(self.offer, 100)
        middle.addStretch(1)
        layout.addLayout(middle)
        layout.addStretch(1)
        self.offer.hide()
        self._state, self._shape, self._parts, self._rows = None, None, [], []
        self.card_widgets = {}
        # Counts down what begins soon, and only while it can be seen.
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self.refresh)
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

    def _fit_parts(self):
        """Leave out the last parts until the rest fits: the way to watch comes first."""
        room = self.height() - 32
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
            self._fit_parts()

    def showEvent(self, event):
        super().showEvent(event)
        self._clock.start()
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._clock.stop()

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
        self.logo.setVisible(state is None)
        self.offer.setVisible(state is not None)
        self._state = state
        if state is None:
            return
        shape = state.shape()
        if shape != self._shape:
            self._shape = shape
            self._build(state)
        self._update(state)

    def _clear(self):
        while self._column.count():
            widget = self._column.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._parts, self._rows, self.card_widgets = [], [], {}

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
            section = QWidget()
            column = QVBoxLayout(section)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            heading = _label(title, 'heading')
            heading.setContentsMargins(12, 0, 12, 0)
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
            for show in shows:
                # One that is on can be watched, and one to come can only be waited for.
                remind = state.is_ahead(show)
                row = ShowRow(None if remind else lambda show=show: self.host.watch_suggested(show),
                              (lambda show=show: self.host.toggle_reminder(show)) if remind and state.reminds else None,
                              lambda show=show: self._ask_to_drop(show))
                describe(row.drop_btn, f"Don't show {show.title}")
                row.title.setText(show.title)
                row.line.setText(show.line)
                self._rows.append((row, show, remind))
                column.addWidget(row)
            self._add(section)
        if state.settings:
            link = _button('Suggestion Settings…', 'link', self.host.show_suggestion_settings)
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 8, 0)
            line.addStretch(1)
            if state.sections:
                clear = _button('Clear Suggestions', 'link', self.host.dismiss_all)
                clear.setToolTip("Others appear when they are about to begin")
                line.addWidget(clear)
            line.addWidget(link)
            self._add(holder)
        self._fit_parts()
        if had_focus and 'main' in self.card_widgets:
            self.card_widgets['main'].setFocus()

    def _ask_to_drop(self, show):
        """Only this time, or for good. The row may be gone by the time that is chosen, so the menu is not the row's.

        It is the window's: here it would take on the black behind the picture, under words in the theme's color.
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
        frame = QFrame()
        frame.setObjectName('card')
        column = QVBoxLayout(frame)
        column.setContentsMargins(16, 14, 16, 14)
        column.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(14)
        picture = QLabel()
        picture.setFixedSize(144, 81)
        picture.setScaledContents(True)
        picture.hide()
        row.addWidget(picture)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        caption, name, line = _label(kind='bad' if card.bad else 'soft'), _label(kind='name'), _label()
        for label in (caption, name, line):
            texts.addWidget(label)
        row.addLayout(texts, 1)
        main = _button('', 'main', lambda: self._state.card.act())
        row.addWidget(main)
        column.addLayout(row)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        column.addWidget(bar)
        about = _label(kind='soft', wrap=True)
        about.setMaximumHeight(about.fontMetrics().lineSpacing() * 3)
        column.addWidget(about)
        other = _button('Start Over', 'other', lambda: self._state.card.over())
        over = QHBoxLayout()
        over.addStretch(1)
        over.addWidget(other)
        column.addLayout(over)
        self.card_widgets = dict(picture=picture, caption=caption, name=name, line=line, main=main, bar=bar, about=about, other=other)
        return frame

    def _update(self, state):
        card, widgets = state.card, self.card_widgets
        if card is not None:
            for key, text in (('caption', card.caption), ('name', card.name), ('line', card.line), ('about', card.about)):
                if widgets[key].text() != text:
                    widgets[key].setText(text)
                    widgets[key].setToolTip(text if key != 'caption' else '')
                widgets[key].setVisible(bool(text))
            if widgets['main'].text() != card.word:
                widgets['main'].setText(card.word)
                describe(widgets['main'], f'{card.word} {card.name}')
            widgets['bar'].setVisible(card.progress is not None)
            widgets['bar'].setValue(round(1000 * (card.progress or 0)))
            widgets['other'].setVisible(card.over is not None)
            pixmap = card.picture
            widgets['picture'].setVisible(isinstance(pixmap, QPixmap) and not pixmap.isNull())
            if isinstance(pixmap, QPixmap) and not pixmap.isNull() and widgets['picture'].property('key') != pixmap.cacheKey():
                widgets['picture'].setProperty('key', pixmap.cacheKey())
                # A poster is upright.
                height, widest = (144, 256) if card.middle else (81, 144)
                widgets['picture'].setFixedSize(min(widest, max(40, round(height * pixmap.width() / pixmap.height()))), height)
                widgets['picture'].setPixmap(pixmap)
        for row, show, remind in self._rows:
            words, bright = state.when(show, remind)
            row.show_when(words, bright)
            describe(row, f'{show.title}, {show.line}, {words}')
            if remind and state.reminds:
                row.show_reminder(self.host.has_reminder(show), show.title)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._shape = None
            self.refresh()


class Card:
    """The one thing to do first."""

    def __init__(self, caption, name, line, word, act, about='', picture=None, bad=False, progress=None, over=None, middle=False):
        self.caption, self.name, self.line, self.word, self.act = caption, name, line, word, act
        self.about, self.picture, self.bad, self.progress, self.over = about, picture, bad, progress, over
        self.middle = middle


class Words:
    def __init__(self, title, text, button='', act=None, hint=''):
        self.title, self.text, self.button, self.act, self.hint = title, text, button, act, hint


class StartState:
    """What the window offers now. ``when`` gives the words at the end of a show's row."""

    def __init__(self, card=None, words=None, sections=(), settings=False, reminds=False, when=None, credits=None):
        self.card, self.words, self.sections, self.settings, self.reminds = card, words, list(sections), settings, reminds
        # Who is to be named beside a section: ``{its title: (words, address)}``.
        self.credits = credits or {}
        self.when = when or (lambda show, remind: ('', False))
        self.now = time.time()

    def shape(self):
        """The same as long as only times and texts of the same shows change."""
        return (self.card is not None and (self.card.bad, self.card.middle), self.card is None and (self.words.title, self.words.button),
                tuple((title, tuple((show.title, show.line, show.start, self.is_ahead(show)) for show in shows))
                      for title, shows in self.sections), self.settings, self.reminds, tuple(self.credits.items()))

    def is_ahead(self, show):
        return show.start > self.now
