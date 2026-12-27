"""The Movies and the Series of a source, beside the player: categories, a list read a page at a time,
what is selected, and for a show its seasons and episodes.

Nothing here waits for a file or a provider on the UI thread. Every question goes to a
session of the source on a worker; an answer for a list, a search or a source that was
left meanwhile is dropped.
"""

from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImageReader, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu,
    QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QToolButton, QVBoxLayout, QWidget,
)

try:
    from . import ui_theme
    from .a11y import describe, explain
    from .channel_view import CARD_GAP
    from .core.iptv_catalog import SectionLost
    from .core.media_catalog import EMPTY, MOVIES, NEVER, READY, SERIES, SHOW, STALE
    from .core.media_continue import continue_watching
    from .core.playlist import EPISODE, MOVIE
    from .sidebar import GroupDelegate, GroupEdge, GroupList, SideList
    from .two_line_list import on_enter
    from .workers import Workers
except ImportError:
    import ui_theme
    from a11y import describe, explain
    from channel_view import CARD_GAP
    from core.iptv_catalog import SectionLost
    from core.media_catalog import EMPTY, MOVIES, NEVER, READY, SERIES, SHOW, STALE
    from core.media_continue import continue_watching
    from core.playlist import EPISODE, MOVIE
    from sidebar import GroupDelegate, GroupEdge, GroupList, SideList
    from two_line_list import on_enter
    from workers import Workers

PAGE = 100
# Pages of a list kept while it is scrolled; the others are read again when they come back into view.
PAGES_KEPT = 12
# Thumbnails kept as pictures.
THUMBS_KEPT = 400
# The longest side a poster is decoded to, and the largest picture that is decoded at all.
POSTER_SIDE, POSTER_MOST = 512, 6000
# Narrower than this the list is text only and the categories are a drop-down.
NARROW = 340
CATEGORIES = 140
ROW_ROLE = Qt.ItemDataRole.UserRole + 1
CONTINUE, ALL = 'continue', 'all'
LOOSE = 'Episodes without a show'
WORDS = {MOVIES: ('Movies', 'movies', 'Movie', 'All movies', 'No movies found.'),
         SERIES: ('Series', 'series', 'Show or episode', 'All series', 'No series found.')}


def length_text(seconds):
    """``1 h 48 min`` or ``46 min``, or '' where the length is not known."""
    minutes = round((seconds or 0) / 60)
    if minutes <= 0:
        return ''
    hours, minutes = divmod(minutes, 60)
    return (f'{hours} h' + (f' {minutes} min' if minutes else '')) if hours else f'{minutes} min'


def clock_text(seconds):
    """``24:12`` or ``1:02:07``."""
    seconds = int(max(seconds or 0, 0))
    hours, rest = divmod(seconds, 3600)
    return f'{hours}:{rest // 60:02d}:{rest % 60:02d}' if hours else f'{rest // 60}:{rest % 60:02d}'


def season_name(season):
    return 'Other episodes' if season is None else 'Specials' if season == 0 else f'Season {season}'


def episode_place(item):
    """``Season 2, episode 4``, with what of it is known."""
    if item.season is None:
        return ''
    name = season_name(item.season)
    return f'{name}, episode {item.episode}' if item.episode is not None else name


def joined(*parts):
    return ' · '.join(str(part) for part in parts if part)


class Row:
    """One line of a list: an item, how far it was watched, and for a show found by an episode, that episode."""

    __slots__ = ('item', 'progress', 'hit', 'resume', 'loose')

    def __init__(self, item=None, progress=None, hit=None, resume=None, loose=0):
        self.item, self.progress, self.hit, self.resume, self.loose = item, progress, hit, resume, loose

    @property
    def position(self):
        if self.resume is not None:
            return self.resume.position
        return self.progress.position if self.progress is not None and self.progress.resumes else 0.0

    @property
    def duration(self):
        if self.resume is not None and self.resume.duration:
            return self.resume.duration
        if self.progress is not None and self.progress.duration:
            return self.progress.duration
        return float(self.item.runtime or 0) if self.item is not None else 0.0

    @property
    def watched(self):
        return self.progress is not None and self.progress.watched and self.resume is None

    @property
    def title(self):
        if self.item is None:
            return LOOSE
        item = self.item
        return item.title if item.kind == EPISODE and item.title else item.name

    def line(self):
        if self.item is None:
            return '1 episode' if self.loose == 1 else f'{self.loose:,} episodes'
        item = self.item
        if item.kind == EPISODE:
            return joined(episode_place(item), length_text(self.duration))
        return joined(item.year or '', length_text(self.duration) if item.kind == MOVIE else '')


class MediaRows(QAbstractListModel):
    """A list read a page at a time.

    A plain list or one category knows how long it is and reads whichever page comes into
    view. The hits of a search are read one page after another, as far as the list is scrolled.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pages = OrderedDict()
        self._asked = set()
        self._total = 0
        self._ranked = True
        self._more = False
        self._next = 0
        self._ask = None
        self._serial = 0
        # A fixed row after all others: the episodes without a show.
        self.tail = None

    def show(self, total, ask, ranked=True, tail=None):
        """``ask(serial, after, page)`` reads a page; its answer comes to ``take``."""
        self.beginResetModel()
        self._serial += 1
        self._pages.clear()
        self._asked.clear()
        self._total, self._ask, self._ranked, self.tail = (total if ranked else 0), ask, ranked, tail
        self._more, self._next = not ranked, 0
        self.endResetModel()
        if ask is not None and (not ranked or total):
            self._want(0)
        return self._serial

    def clear(self):
        self.show(0, None)

    @property
    def serial(self):
        return self._serial

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._total + (1 if self.tail is not None else 0)

    def row(self, number):
        if self.tail is not None and number == self._total:
            return self.tail
        page = self._pages.get(number // PAGE)
        if page is None:
            if self._ranked and 0 <= number < self._total:
                self._want(number // PAGE)
            return None
        self._pages.move_to_end(number // PAGE)
        place = number % PAGE
        return page[place] if place < len(page) else None

    def peek(self, number):
        """The row if its page is there, without asking for it: for whoever only measures."""
        if self.tail is not None and number == self._total:
            return self.tail
        page = self._pages.get(number // PAGE)
        place = number % PAGE
        return page[place] if page is not None and place < len(page) else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.row(index.row())
        if role == ROW_ROLE:
            return row
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return joined(row.title, row.line(), 'watched' if row.watched else '') if row is not None else ''
        return None

    def _want(self, page):
        if page in self._pages or page in self._asked or self._ask is None:
            return
        self._asked.add(page)
        self._ask(self._serial, page * PAGE if self._ranked else self._next, page)

    def canFetchMore(self, parent=QModelIndex()):
        return not parent.isValid() and not self._ranked and self._more and len(self._pages) not in self._asked

    def fetchMore(self, parent=QModelIndex()):
        if self.canFetchMore(parent):
            self._want(len(self._pages))

    def take(self, serial, page, rows, cursor=0):
        """A page that was read. Dropped when the list is another by now."""
        if serial != self._serial:
            return
        self._asked.discard(page)
        if self._ranked:
            self._pages[page] = rows
            while len(self._pages) > PAGES_KEPT:
                self._pages.popitem(last=False)
            first = page * PAGE
            if rows:
                self.dataChanged.emit(self.index(first), self.index(min(first + len(rows), self._total) - 1))
            return
        first = self._total
        self._more, self._next = len(rows) >= PAGE, cursor
        if rows:
            self.beginInsertRows(QModelIndex(), first, first + len(rows) - 1)
            self._pages[page] = rows
            self._total += len(rows)
            self.endInsertRows()

    def failed(self, serial, page):
        if serial == self._serial:
            self._asked.discard(page)
            self._more = False

    def refresh_progress(self, found):
        """``found(item) -> Progress or None`` for the rows that are loaded: what was watched has changed."""
        for page in self._pages.values():
            for row in page:
                if row.item is not None and row.resume is None:
                    row.progress = found(row.item)
        if self.rowCount():
            self.dataChanged.emit(self.index(0), self.index(self.rowCount() - 1))


class MediaDelegate(QStyledItemDelegate):
    """A card as in the channel list: a small poster, the title, a line under it, how far it was watched."""

    POSTER = QSize(34, 50)

    def __init__(self, pane, posters=True, numbered=False):
        super().__init__(pane)
        self._pane, self.posters, self.numbered = pane, posters, numbered

    def _tall(self, option):
        lines = option.fontMetrics.lineSpacing() * 2 + 16
        return max(lines, self.POSTER.height() + 12) if self.posters else lines

    def sizeHint(self, option, index):
        # Measuring a row must not read its page: a list is measured from its first row to its last.
        row = index.model().peek(index.row())
        extra = option.fontMetrics.lineSpacing() * 2 + 6 if row is not None and row.hit is not None else 0
        return QSize(0, self._tall(option) + extra + CARD_GAP)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        row = index.data(ROW_ROLE)
        palette, selected = opt.palette, bool(opt.state & QStyle.StateFlag.State_Selected)
        fill = palette.color(QPalette.ColorRole.Highlight if selected else QPalette.ColorRole.Base)
        ink = palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        if selected and ui_theme.is_active():
            fill = ui_theme.color('selected')
        faint, edge = QColor(ink), QColor(palette.color(QPalette.ColorRole.Text))
        faint.setAlphaF(ink.alphaF() * 0.8)
        edge.setAlpha(38)
        focused = selected and opt.state & QStyle.StateFlag.State_HasFocus
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5 - CARD_GAP)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight) if focused else edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(card, 6, 6)
        if row is None:
            # Its page is on the way.
            painter.restore()
            return
        inside = card.toRect().adjusted(6 if self.posters else 10, 0, -10, 0)
        tall = self._tall(opt)
        bold, small = QFont(opt.font), QFont(opt.font)
        bold.setWeight(QFont.Weight.DemiBold)
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.88)
        else:
            small.setPixelSize(max(1, round(small.pixelSize() * 0.88)))
        line = QFontMetrics(opt.font).lineSpacing()
        left = inside.left()
        if self.posters:
            place = QRect(left, inside.top() + (tall - self.POSTER.height()) // 2, self.POSTER.width(), self.POSTER.height())
            self._pane.draw_poster(painter, place, row, ink)
            left = place.right() + 11
        elif self.numbered and row.item is not None:
            width = QFontMetrics(opt.font).horizontalAdvance('000')
            painter.setFont(opt.font)
            painter.setPen(faint)
            number = '' if row.item.episode is None else str(row.item.episode)
            painter.drawText(QRect(left, inside.top(), width, tall), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, number)
            left += width + 6
        right = inside.right()
        if row.watched:
            self._tick(painter, QRect(right - 15, inside.top() + (tall - 16) // 2, 16, 16), ink)
            right -= 24
        elif row.item is not None and row.item.kind == SHOW or row.item is None:
            self._chevron(painter, QRect(right - 15, inside.top() + (tall - 16) // 2, 16, 16), faint)
            right -= 24
        part = row.position > 0 and row.duration > 0
        top = inside.top() + (tall - 2 * line - (7 if part else 0)) // 2
        width = max(right - left, 0)
        painter.setFont(bold)
        painter.setPen(ink)
        painter.drawText(QRect(left, top, width, line), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(bold).elidedText(row.title, Qt.TextElideMode.ElideRight, width))
        painter.setFont(small)
        painter.setPen(faint)
        painter.drawText(QRect(left, top + line, width, line), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(small).elidedText(
                             # In a season every row would say the same of where it is.
                             length_text(row.duration) if self.numbered else row.line(), Qt.TextElideMode.ElideRight, width))
        if part:
            bar = QRect(left, top + 2 * line + 4, width, 3)
            track = QColor(ink)
            track.setAlpha(34)
            painter.fillRect(bar, track)
            bar.setWidth(round(bar.width() * min(max(row.position / row.duration, 0), 1)))
            painter.fillRect(bar, palette.color(QPalette.ColorRole.Highlight) if not selected else ink)
        if row.hit is not None:
            # The episode whose title has what was searched for.
            under = inside.top() + tall
            painter.setPen(QPen(edge, 1))
            painter.drawLine(left, under, inside.right(), under)
            painter.setFont(opt.font)
            painter.setPen(ink)
            words = 'Episode: ' + (row.hit.title or row.hit.name)
            painter.drawText(QRect(left, under + 4, width, line), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetrics(opt.font).elidedText(words, Qt.TextElideMode.ElideRight, width))
            painter.setFont(small)
            painter.setPen(faint)
            painter.drawText(QRect(left, under + 4 + line, width, line), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             episode_place(row.hit))
        painter.restore()

    @staticmethod
    def _tick(painter, box, ink):
        painter.setPen(QPen(ink, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x, y = box.left(), box.top()
        painter.drawPolyline([QPoint(x + 3, y + 8), QPoint(x + 6, y + 11),
                              QPoint(x + 13, y + 4)])

    @staticmethod
    def _chevron(painter, box, ink):
        painter.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x, y = box.left(), box.top()
        painter.drawPolyline([QPoint(x + 6, y + 3), QPoint(x + 11, y + 8),
                              QPoint(x + 6, y + 13)])


class Details(QFrame):
    """What is selected: its title, a line of facts, what it is about, and the buttons that play it."""

    play = pyqtSignal(float)
    more = pyqtSignal(object)

    def __init__(self, pane, poster=True):
        super().__init__(pane)
        self.setObjectName('mediaDetails')
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._row, self._position = None, 0.0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)
        self.poster = QLabel()
        self.poster.setFixedSize(88, 132)
        self.poster.setScaledContents(True)
        self.poster.setAccessibleName('Poster')
        # A plain shape until the picture is there.
        self.poster.setStyleSheet('background: rgba(127, 127, 127, 40); border-radius: 4px;')
        self.poster.setVisible(poster)
        self._with_poster = poster
        layout.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        self.title = QLabel()
        heading = QFont(self.title.font())
        heading.setWeight(QFont.Weight.DemiBold)
        if heading.pointSizeF() > 0:
            heading.setPointSizeF(heading.pointSizeF() * 1.15)
        self.title.setFont(heading)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.line = QLabel()
        self.line.setTextFormat(Qt.TextFormat.PlainText)
        self.line.setEnabled(False)
        self.line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.about = QLabel()
        self.about.setTextFormat(Qt.TextFormat.PlainText)
        self.about.setWordWrap(True)
        self.about.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.about.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.about.setMinimumHeight(self.about.fontMetrics().lineSpacing() * 2)
        self.about.setMaximumHeight(self.about.fontMetrics().lineSpacing() * 4)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.resume_btn = QPushButton()
        self.resume_btn.setDefault(True)
        self.resume_btn.setProperty('primary', True)
        self.resume_btn.clicked.connect(lambda: self.play.emit(self._position))
        explain(self.resume_btn, 'Go on from where you left it', 'Resume')
        self.over_btn = QPushButton('Start over')
        self.over_btn.clicked.connect(lambda: self.play.emit(0.0))
        explain(self.over_btn, 'Play it from the beginning')
        self.play_btn = QPushButton('Play')
        self.play_btn.setProperty('primary', True)
        self.play_btn.clicked.connect(lambda: self.play.emit(0.0))
        explain(self.play_btn, 'Watch it in the player')
        self.more_btn = QToolButton()
        self.more_btn.setText('⋯')
        explain(self.more_btn, 'Open it in another player, or mark it as watched', 'More')
        self.more_btn.clicked.connect(lambda: self.more.emit(self.more_btn))
        for button in (self.resume_btn, self.over_btn, self.play_btn):
            buttons.addWidget(button)
        buttons.addWidget(self.more_btn)
        buttons.addStretch(1)
        text.addWidget(self.title)
        text.addWidget(self.line)
        text.addWidget(self.about, 1)
        text.addLayout(buttons)
        layout.addLayout(text, 1)
        self.hide()

    def narrow(self, on):
        self.poster.setVisible(self._with_poster and not on)

    def show_row(self, row, pixmap=None):
        self._row = row
        if row is None or row.item is None or not row.item.plays:
            self.hide()
            return
        item = row.item
        self.title.setText(row.title)
        self.line.setText(joined(episode_place(item) if item.kind == EPISODE else item.year or '', length_text(row.duration)))
        self.about.setText('')
        self._position = row.position
        resumes = row.position > 0
        self.resume_btn.setVisible(resumes)
        self.over_btn.setVisible(resumes)
        self.play_btn.setVisible(not resumes)
        if resumes:
            self.resume_btn.setText(f'Resume from {clock_text(row.position)}')
        self.set_poster(pixmap)
        self.show()

    def set_about(self, row, text):
        if row is self._row:
            self.about.setText(text or '')

    def set_poster(self, pixmap):
        if self._with_poster:
            self.poster.setPixmap(pixmap if pixmap is not None else QPixmap())

    @property
    def row(self):
        return self._row


class MediaPane(QWidget):
    """One section of the selected source. ``host`` is the main window."""

    # A movie or an episode to play, from so many seconds.
    play = pyqtSignal(object, float)
    # To open it in another program.
    external = pyqtSignal(object)
    # The source has to be read again before it shows movies and series.
    refresh_wanted = pyqtSignal()
    # A poster that was decoded on a worker: its address and the picture.
    _poster_ready = pyqtSignal(str, object)

    def __init__(self, host, section, parent=None):
        super().__init__(parent)
        self.host, self.section = host, section
        self.name, self.lower, self.hint, self.all_words, self.none_words = WORDS[section]
        self.workers = Workers(self)
        self._saved = self._summary = None
        self._revision = ''
        self._generation = 0
        self._category = ALL
        self._groups = []
        self._show = None
        self._thumbs = OrderedDict()
        self._tickets = {}
        self._narrow = False
        self._reading = False
        self._action = None
        self._poster_ready.connect(self._poster_decoded)
        self.setAccessibleName(self.name)
        self._build()

    # ---- what it is made of

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)

        # Not ready: being read, failed, or saved before there were movies.
        self.state_page = QWidget()
        state = QVBoxLayout(self.state_page)
        state.setContentsMargins(44, 0, 44, 60)
        state.setSpacing(10)
        state.addStretch(1)
        self.state_title = QLabel()
        heading = QFont(self.state_title.font())
        heading.setWeight(QFont.Weight.DemiBold)
        self.state_title.setFont(heading)
        self.state_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_bar = QProgressBar()
        self.state_bar.setRange(0, 0)
        self.state_bar.setTextVisible(False)
        self.state_bar.setFixedSize(220, 6)
        self.state_bar.setAccessibleName('Progress')
        self.state_words = QLabel()
        self.state_words.setWordWrap(True)
        self.state_words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_btn = QPushButton()
        self.state_btn.clicked.connect(self._state_action)
        state.addWidget(self.state_title)
        state.addWidget(self.state_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        state.addWidget(self.state_words)
        state.addWidget(self.state_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        state.addStretch(1)
        self.stack.addWidget(self.state_page)

        # The list, with its categories.
        self.list_page = QWidget()
        page = QVBoxLayout(self.list_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(6)
        self.category_combo = QComboBox()
        self.category_combo.setAccessibleName('Category')
        self.category_combo.activated.connect(lambda row: self._choose_category(self.category_combo.itemData(row)))
        self.category_combo.hide()
        page.addWidget(self.category_combo)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        self.categories = SideList(CATEGORIES)
        self.categories.setObjectName('channelGroups')
        self.categories.setItemDelegate(GroupDelegate(self.categories))
        self.categories.setUniformItemSizes(True)
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        describe(self.categories, 'Categories', f'Show only the {self.lower} of one category.')
        self.categories.currentItemChanged.connect(
            lambda item, _old: item is not None and self._choose_category(item.data(Qt.ItemDataRole.UserRole)))
        self.categories_edge = GroupEdge(self.categories, self.list_page, 'categories')
        middle.addWidget(self.categories)
        middle.addWidget(self.categories_edge)
        right = QVBoxLayout()
        right.setSpacing(6)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(self.hint)
        self.search_box.setClearButtonEnabled(True)
        describe(self.search_box, f'Search {self.lower}')
        self.search_box.hide()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._reload_list)
        self.search_box.textChanged.connect(lambda _text: self._search_timer.start())
        right.addWidget(self.search_box)
        self.rows = MediaRows(self)
        self.list = self._list_view(self.rows, MediaDelegate(self), self.name)
        self.list.selectionModel().currentChanged.connect(lambda index, _old: self._selected(index))
        self.list.doubleClicked.connect(self._activate)
        on_enter(self.list, lambda: self._activate(self.list.currentIndex()))
        self.none_label = QLabel(self.none_words)
        self.none_label.setEnabled(False)
        self.none_label.setContentsMargins(4, 8, 4, 8)
        self.none_label.hide()
        right.addWidget(self.none_label)
        right.addWidget(self.list, 1)
        middle.addLayout(right, 1)
        page.addLayout(middle, 1)
        self.details = Details(self, poster=True)
        self.details.play.connect(lambda start: self._play(self.details.row, start))
        self.details.more.connect(lambda button: self._menu(self.details.row, button.mapToGlobal(button.rect().bottomLeft())))
        page.addWidget(self.details)
        self.stack.addWidget(self.list_page)

        # A show that was opened.
        self.show_page = QWidget()
        show = QVBoxLayout(self.show_page)
        show.setContentsMargins(0, 0, 0, 0)
        show.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.back_btn = QPushButton('‹ Series')
        explain(self.back_btn, 'Back to the list of series', 'Back to Series')
        self.back_btn.clicked.connect(self.close_show)
        head.addWidget(self.back_btn)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.show_title = QLabel()
        self.show_title.setFont(heading)
        self.show_title.setTextFormat(Qt.TextFormat.PlainText)
        self.show_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.show_line = QLabel()
        self.show_line.setEnabled(False)
        names.addWidget(self.show_title)
        names.addWidget(self.show_line)
        head.addLayout(names, 1)
        show.addLayout(head)
        inner = QHBoxLayout()
        inner.setSpacing(0)
        self.seasons = SideList(CATEGORIES)
        self.seasons.setObjectName('channelGroups')
        self.seasons.setItemDelegate(GroupDelegate(self.seasons))
        describe(self.seasons, 'Seasons', 'Show the episodes of one season.')
        self.seasons.currentItemChanged.connect(lambda item, _old: item is not None and self._load_episodes())
        self.seasons_edge = GroupEdge(self.seasons, self.show_page, 'seasons')
        inner.addWidget(self.seasons)
        inner.addWidget(self.seasons_edge)
        for edge in (self.categories_edge, self.seasons_edge):
            edge.changed.connect(self.host.remember_category_width)
        self.choose_list_width(self.host.config['category_list_width'])
        # Wide categories do not hold the pane open: they give way in resizeEvent. The views share
        # a pane, and this leaves the channels room beside groups with long names.
        self.setMinimumWidth(GroupList.WIDEST + GroupEdge.WIDTH + GroupEdge.ROOM)
        side = QVBoxLayout()
        side.setSpacing(6)
        self.show_words = QLabel()
        self.show_words.setWordWrap(True)
        self.show_words.setEnabled(False)
        self.show_words.hide()
        self.retry_btn = QPushButton('Try Again')
        self.retry_btn.clicked.connect(lambda: self._open_show(self._show))
        explain(self.retry_btn, 'Ask for the episodes once more')
        self.retry_btn.hide()
        side.addWidget(self.show_words)
        side.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.episode_rows = MediaRows(self)
        self.episodes = self._list_view(self.episode_rows, MediaDelegate(self, posters=False, numbered=True), 'Episodes')
        self.episodes.setUniformItemSizes(True)
        self.episodes.selectionModel().currentChanged.connect(lambda index, _old: self._selected(index, True))
        self.episodes.doubleClicked.connect(self._activate)
        on_enter(self.episodes, lambda: self._activate(self.episodes.currentIndex()))
        side.addWidget(self.episodes, 1)
        inner.addLayout(side, 1)
        show.addLayout(inner, 1)
        self.episode_details = Details(self, poster=False)
        self.episode_details.play.connect(lambda start: self._play(self.episode_details.row, start))
        self.episode_details.more.connect(
            lambda button: self._menu(self.episode_details.row, button.mapToGlobal(button.rect().bottomLeft())))
        show.addWidget(self.episode_details)
        self.stack.addWidget(self.show_page)
        self._art_timer = QTimer(self)
        self._art_timer.setSingleShot(True)
        self._art_timer.setInterval(300)
        self._art_timer.timeout.connect(self._forget_unseen_posters)
        self.list.verticalScrollBar().valueChanged.connect(lambda _value: self._art_timer.start())

    def _list_view(self, model, delegate, name):
        view = QListView()
        view.setModel(model)
        view.setItemDelegate(delegate)
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # Tens of thousands of rows are laid out a part at a time: all at once kept the window waiting 0.3 s.
        view.setLayoutMode(QListView.LayoutMode.Batched)
        view.setBatchSize(500)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        view.customContextMenuRequested.connect(
            lambda at, view=view: self._menu(view.indexAt(at).data(ROW_ROLE), view.viewport().mapToGlobal(at)))
        describe(view, name)
        return view

    # ---- the source

    def set_source(self, saved, summary):
        """Show ``saved``'s section as ``summary`` says it is, or nothing with None. Called when a list was loaded."""
        key = saved.key if saved is not None else None
        section = summary.section(self.section) if summary is not None else None
        same = self._saved is not None and self._saved.key == key
        self._saved, self._summary = saved, section
        if saved is None or section is None:
            self._generation += 1
            self._revision = ''
            self._clear()
            return
        if same and section.state == READY and section.revision == self._revision:
            return
        self._generation += 1
        self._revision = section.revision
        self._show_state(section)

    def _clear(self):
        self.rows.clear()
        self.episode_rows.clear()
        self.details.show_row(None)
        self.episode_details.show_row(None)
        self._show = None
        self._drop_posters()

    def _show_state(self, section):
        self._clear()
        if section.state == READY:
            self.stack.setCurrentWidget(self.list_page)
            self._category = ALL
            self._load_categories()
            self._reload_list()
            return
        account = self._lists_apart()
        if section.state in (NEVER, STALE) and account:
            self._read()
        elif section.state in (NEVER, STALE):
            name = self._saved.info.name
            self._say(f'Refresh to find {"movies and series"}', f'{name} was saved before movies and series could be shown.',
                      'Refresh', self.refresh_wanted.emit)
        elif section.state == EMPTY:
            self._say(f'No {self.lower}', f'{self._saved.info.name} has no {self.lower}.')
        else:
            self._say(f'No {self.lower}', '')

    def _lists_apart(self):
        """Whether the source is asked for this section by itself: an account, not a playlist."""
        return getattr(self._saved.entry, 'source_type', '') == 'xc'

    def _say(self, title, words, button='', action=None, busy=False):
        self.state_title.setText(title)
        self.state_words.setText(words)
        self.state_words.setVisible(bool(words))
        self.state_bar.setVisible(busy)
        self.state_btn.setVisible(bool(button))
        self.state_btn.setText(button)
        explain(self.state_btn, 'Read the source again, which finds its movies and series' if button == 'Refresh'
                else 'Ask the provider once more', button or None)
        self._action = action
        self.stack.setCurrentWidget(self.state_page)

    def _state_action(self):
        if self._action is not None:
            self._action()

    def _ask(self, work, done):
        """``work(session)`` on a worker, ``done(result, error)`` here unless the source is another by then."""
        saved, generation = self._saved, self._generation
        if saved is None:
            return
        source = saved.apart()

        def run():
            session = source.open()
            try:
                return work(session)
            finally:
                session.close()

        def answered(result, error):
            if generation == self._generation:
                done(result, error)

        self.workers.apart(run, answered)

    def _read(self, accept=''):
        """Ask an account for this section, which was never read or belongs to another login."""
        if self._reading:
            return
        self._reading = True
        self._say(f'Reading {self.lower}…', 'A large source can take a while.', busy=True)
        section = self.section

        def done(summary, error):
            self._reading = False
            if isinstance(error, SectionLost):
                # It came back empty where there were titles: the user says whether that is so.
                self._show_state(self._summary)
                self.host.media_window.confirm_loss(error, lambda: self._read(error.revision))
                return
            if error is not None:
                self._say(f'Could not read the {self.lower}', str(error), 'Try Again', self._read)
                return
            self._summary = found = summary.section(section)
            self._revision = found.revision
            self.host.media_summary_changed(self._saved.key, summary)
            self._show_state(found) if found.state in (READY, EMPTY) else self._say(f'No {self.lower}', '')

        self._ask(lambda session: session.refresh_media(section, None, accept), done)

    def refresh(self):
        """Read an account's section again. A playlist's comes with its channels."""
        if self._saved is not None and self._lists_apart() and self._summary is not None:
            self._read()

    # ---- categories and the list

    def _load_categories(self):
        section, revision = self.section, self._revision

        def done(groups, error):
            self._groups = [] if error is not None else groups
            self._fill_categories()

        self._fill_categories()
        self._ask(lambda session: session.media_groups(section, revision), done)

    def _fill_categories(self):
        entries = [(CONTINUE, 'Continue watching'), (ALL, self.all_words)] + [(key, name) for key, name, _size in self._groups]
        for widget in (self.categories, self.category_combo):
            widget.blockSignals(True)
            widget.clear()
        for key, name in entries:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(name)
            self.categories.addItem(item)
            self.category_combo.addItem(name, key)
        place = next((number for number, (key, _name) in enumerate(entries) if key == self._category), 1)
        self.categories.setCurrentRow(place)
        self.category_combo.setCurrentIndex(place)
        for widget in (self.categories, self.category_combo):
            widget.blockSignals(False)

    def _choose_category(self, key):
        if key == self._category or key is None:
            return
        self._category = key
        for widget in (self.categories, self.category_combo):
            widget.blockSignals(True)
        place = self.category_combo.findData(key)
        self.categories.setCurrentRow(place)
        self.category_combo.setCurrentIndex(place)
        for widget in (self.categories, self.category_combo):
            widget.blockSignals(False)
        self._reload_list()

    def _reload_list(self):
        if self._saved is None or self._summary is None or self._summary.state != READY:
            return
        self.details.show_row(None)
        self.none_label.hide()
        text = self.search_box.text().strip() if not self.search_box.isHidden() else ''
        # All rows are as tall as the first, except where a search names an episode under its show.
        # Told so, the view measures one row and not a hundred thousand.
        self.list.setUniformItemSizes(not (text and self.section == SERIES))
        section = self._summary
        if self._category == CONTINUE:
            self.rows.show(0, self._ask_continue, ranked=False)
            return
        group = None if self._category == ALL else self._category
        if text:
            self.rows.show(0, lambda serial, after, page: self._ask_page(serial, after, page, group, text), ranked=False)
            return
        if group is None:
            total = section.items
            tail = Row(loose=section.loose) if self.section == SERIES and section.loose else None
        else:
            total, tail = next((size for key, _name, size in self._groups if key == group), 0), None
        self.rows.show(total, lambda serial, after, page: self._ask_page(serial, after, page, group, ''), tail=tail)
        self.none_label.setVisible(not total and tail is None)

    def _ask_page(self, serial, after, page, group, text):
        section, revision, state = self.section, self._revision, self.host.direct.media_state
        source_id = self._saved.entry.state_id

        def read(session):
            found = session.media_page(section, revision, after, group, text)
            items = [item for _cursor, item in found]
            watched = state.many(source_id, [item for item in items if item.plays])
            hits = {item.key: session.media_item(SERIES, item.hit) for item in items if item.hit}
            rows = [Row(item, watched.get(item.key), hits.get(item.key)) for item in items]
            return rows, (found[-1][0] if found else after)

        def done(result, error):
            if error is not None:
                self.rows.failed(serial, page)
                return
            rows, cursor = result
            self.rows.take(serial, page, rows, cursor)
            if serial == self.rows.serial and not self.rows.rowCount():
                self.none_label.show()

        self._ask(read, done)

    def _ask_continue(self, serial, _after, page):
        state, source_id, section = self.host.direct.media_state, self._saved.entry.state_id, self.section

        def read(session):
            found = continue_watching(session, state, source_id, limit=PAGE)
            mine = [entry for entry in found if (entry.item.kind == MOVIE) == (section == MOVIES)]
            return [Row(entry.item, None, None, entry) for entry in mine]

        def done(rows, error):
            if error is not None:
                self.rows.failed(serial, page)
                return
            # All of it is one page.
            self.rows.take(serial, page, rows[:PAGE - 1])
            if serial == self.rows.serial and not self.rows.rowCount():
                self.none_label.setText('Nothing to go on with.')
                self.none_label.show()

        self.none_label.setText(self.none_words)
        self._ask(read, done)

    def is_searching(self):
        return not self.search_box.isHidden()

    def show_search(self, on):
        if self.stack.currentWidget() is self.show_page and on:
            self.close_show()
        self.search_box.setVisible(on)
        if on:
            self.search_box.setFocus(Qt.FocusReason.OtherFocusReason)
            self.search_box.selectAll()
        elif self.search_box.text():
            self.search_box.clear()
        else:
            self._reload_list()

    # ---- what is selected

    def _selected(self, index, episode=False):
        row = index.data(ROW_ROLE) if index.isValid() else None
        details = self.episode_details if episode else self.details
        if row is None or row.item is None or not row.item.plays:
            details.show_row(None)
            return
        details.show_row(row, self._thumbs.get(row.item.art))
        item = row.item

        def done(said, error):
            if error is None:
                details.set_about(row, said.get('plot') or said.get('description') or '')

        self._ask(lambda session: session.media_details(item), done)

    def _activate(self, index):
        row = index.data(ROW_ROLE) if index.isValid() else None
        if row is None:
            return
        if row.item is None:
            self._open_show(None)
        elif row.item.kind == SHOW:
            self._open_show(row)
        else:
            self._play(row, row.position)

    def _play(self, row, start):
        if row is not None and row.item is not None and row.item.plays:
            self.play.emit(row.item, float(start or 0))

    def _menu(self, row, at):
        if row is None or row.item is None or not row.item.plays:
            return
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if row.position > 0:
            menu.addAction(f'Resume from {clock_text(row.position)}').triggered.connect(lambda: self._play(row, row.position))
            menu.addAction('Start Over').triggered.connect(lambda: self._play(row, 0))
        else:
            menu.addAction('Play').triggered.connect(lambda: self._play(row, 0))
        menu.addAction('Open in Another Player').triggered.connect(lambda: self.external.emit(row.item))
        if self.host.media_window.can_correct():
            # An entry of a playlist that was sorted into the wrong part.
            item, treat = row.item, menu.addMenu('Treat as')
            other = ('Movie', 'movie') if item.kind == EPISODE else ('Episode of a Series', 'episode')
            for words, kind in (('Channel', 'live'), other):
                treat.addAction(words).triggered.connect(
                    lambda _checked=False, kind=kind: self.host.media_window.treat_as(row.title, item.key, item.section, kind))
        menu.addSeparator()
        if row.watched:
            menu.addAction('Mark as Not Watched').triggered.connect(lambda: self._mark(row, False))
        else:
            menu.addAction('Mark as Watched').triggered.connect(lambda: self._mark(row, True))
        menu.popup(at)

    def _mark(self, row, watched):
        state, item = self.host.direct.media_state, row.item
        self.host.direct.workers.in_turn(lambda: state.set_watched(item, watched), lambda _result, _error: self.progress_changed())

    def progress_changed(self):
        """What was watched has changed: the rows in view say so, and Continue watching is read again."""
        if self._saved is None or self._summary is None or self._summary.state != READY:
            return
        if self._category == CONTINUE and self.stack.currentWidget() is self.list_page:
            self._reload_list()
            return
        state, source_id = self.host.direct.media_state, self._saved.entry.state_id
        for model, view in ((self.rows, self.list), (self.episode_rows, self.episodes)):
            items = [row.item for page in model._pages.values() for row in page if row.item is not None and row.item.plays]
            if not items:
                continue

            def done(found, error, model=model, view=view):
                if error is None:
                    model.refresh_progress(lambda item: found.get(item.key))
                    self._selected(view.currentIndex(), view is self.episodes)

            self._ask(lambda _session, items=items: state.many(source_id, items), done)

    # ---- a show

    def _open_show(self, row):
        """``row`` is a show's row, or None for the episodes without a show."""
        self._show = row
        self.episode_rows.clear()
        self.episode_details.show_row(None)
        self.seasons.blockSignals(True)
        self.seasons.clear()
        self.seasons.blockSignals(False)
        self.show_words.hide()
        self.retry_btn.hide()
        self.show_title.setText(row.title if row is not None else LOOSE)
        self.show_line.setText(str(row.item.year) if row is not None and row.item.year else '')
        self.seasons.setVisible(row is not None)
        self.seasons_edge.setVisible(row is not None)
        self.stack.setCurrentWidget(self.show_page)
        if row is None:
            self._load_episodes()
            return
        revision, key = self._revision, row.item.key
        self.show_words.setText('Reading episodes…')
        self.show_words.show()

        def done(seasons, error):
            if self._show is not row:
                return
            if error is not None:
                self.show_words.setText(str(error))
                self.retry_btn.show()
                return
            self.show_words.setVisible(not seasons)
            self.show_words.setText('This show has no episodes.')
            count = sum(1 for season, _size in seasons if season)
            self.show_line.setText(joined(row.item.year or '', f'{count} season' + ('' if count == 1 else 's') if count else ''))
            self.seasons.blockSignals(True)
            for season, _size in seasons:
                item = QListWidgetItem(season_name(season))
                item.setData(Qt.ItemDataRole.UserRole, -1 if season is None else season)
                self.seasons.addItem(item)
            self.seasons.blockSignals(False)
            if seasons:
                wanted = self._wanted_season(row, seasons)
                self.seasons.setCurrentRow(wanted)

        self._ask(lambda session: session.media_seasons(revision, key), done)

    @staticmethod
    def _wanted_season(row, seasons):
        """The season of the episode a search found, or of the one to go on with, else the first."""
        want = row.hit.season if row.hit is not None else None
        return next((number for number, (season, _size) in enumerate(seasons) if season == want and want is not None), 0)

    def _load_episodes(self):
        row, revision = self._show, self._revision
        key = row.item.key if row is not None else ''
        chosen = self.seasons.currentItem()
        season = None if chosen is None or chosen.data(Qt.ItemDataRole.UserRole) == -1 else chosen.data(Qt.ItemDataRole.UserRole)
        state, source_id = self.host.direct.media_state, self._saved.entry.state_id
        self.episode_details.show_row(None)

        def ask(serial, after, page):
            def read(session):
                found = session.media_episodes(revision, key, season, after)
                items = [item for _cursor, item in found]
                watched = state.many(source_id, items)
                return [Row(item, watched.get(item.key)) for item in items], (found[-1][0] if found else after)

            def done(result, error):
                if error is not None:
                    self.episode_rows.failed(serial, page)
                    return
                rows, cursor = result
                self.episode_rows.take(serial, page, rows, cursor)
                self._reveal(row)

            self._ask(read, done)

        self.episode_rows.show(0, ask, ranked=False)

    def _reveal(self, row):
        """Select the episode that a search found, once it is listed."""
        hit = row.hit if row is not None else None
        if hit is None or self.episodes.currentIndex().isValid():
            return
        for number in range(self.episode_rows.rowCount()):
            listed = self.episode_rows.row(number)
            if listed is not None and listed.item.key == hit.key:
                self.episodes.setCurrentIndex(self.episode_rows.index(number))
                self.episodes.scrollTo(self.episode_rows.index(number))
                return

    def close_show(self):
        """Back to the list, where it was."""
        self._show = None
        self.episode_rows.clear()
        self.stack.setCurrentWidget(self.list_page)
        self.list.setFocus(Qt.FocusReason.OtherFocusReason)

    def focus_list(self):
        target = self.episodes if self.stack.currentWidget() is self.show_page else self.list
        (target if self.stack.currentWidget() is not self.state_page else self).setFocus(Qt.FocusReason.OtherFocusReason)

    # ---- posters

    def draw_poster(self, painter, place, row, ink):
        """The poster of a row, or a plain shape until it is there. Asks for one that is not."""
        url = row.item.art if row.item is not None else ''
        pixmap = self._thumbs.get(url) if url else None
        if pixmap is not None:
            self._thumbs.move_to_end(url)
            painter.drawPixmap(place, pixmap)
            return
        shade = QColor(ink)
        shade.setAlpha(28)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shade)
        painter.drawRoundedRect(QRectF(place), 3, 3)
        if url and url not in self._tickets:
            loader = self.host.art_loader()
            if loader is not None:
                ticket = loader.ask(url, self._poster_fetched)
                if ticket is not None:
                    self._tickets[url] = ticket

    def _poster_fetched(self, url, path):
        """On a worker of the loader: decode it there, small, and hand the picture over."""
        image = None
        if path is not None:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and 0 < size.width() <= POSTER_MOST and 0 < size.height() <= POSTER_MOST:
                if max(size.width(), size.height()) > POSTER_SIDE:
                    reader.setScaledSize(size.scaled(POSTER_SIDE, POSTER_SIDE, Qt.AspectRatioMode.KeepAspectRatio))
                image = reader.read()
                if image.isNull():
                    image = None
        try:
            self._poster_ready.emit(url, image)
        except RuntimeError:
            # The window is gone.
            pass

    def _poster_decoded(self, url, image):
        self._tickets.pop(url, None)
        if image is None:
            return
        self._thumbs[url] = pixmap = QPixmap.fromImage(image)
        while len(self._thumbs) > THUMBS_KEPT:
            self._thumbs.popitem(last=False)
        self.list.viewport().update()
        row = self.details.row
        if row is not None and row.item is not None and row.item.art == url:
            self.details.set_poster(pixmap)

    def _visible_art(self):
        first, last = self.list.indexAt(self.list.viewport().rect().topLeft()), self.list.indexAt(self.list.viewport().rect().bottomLeft())
        if not first.isValid():
            return set()
        end = last.row() if last.isValid() else self.rows.rowCount() - 1
        found = set()
        for number in range(first.row(), end + 1):
            row = self.rows.row(number)
            if row is not None and row.item is not None and row.item.art:
                found.add(row.item.art)
        return found

    def _forget_unseen_posters(self):
        """Rows that scrolled away no longer wait for their posters."""
        loader = self.host.art_loader()
        if loader is None:
            return
        seen = self._visible_art()
        for url in [url for url in self._tickets if url not in seen]:
            loader.take_back(url, self._tickets.pop(url))

    def _drop_posters(self):
        loader = self.host.art_loader()
        for url, ticket in self._tickets.items():
            if loader is not None:
                loader.take_back(url, ticket)
        self._tickets.clear()
        self._thumbs.clear()

    # ---- its width

    def choose_list_width(self, width):
        """The categories and the seasons ``width`` wide, or with 0 as wide as they are by themselves."""
        self.categories.choose_width(width)
        self.seasons.choose_width(width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.categories.fit(self.width())
        self.seasons.fit(self.width())
        narrow = self.width() < NARROW
        if narrow != self._narrow:
            self._narrow = narrow
            self.categories.setVisible(not narrow)
            self.categories_edge.setVisible(not narrow)
            self.category_combo.setVisible(narrow)
            self.list.itemDelegate().posters = not narrow
            self.details.narrow(narrow)
            self.list.doItemsLayout()

    def shutdown(self):
        self._generation += 1
        self._drop_posters()
        self.workers.close(0)
