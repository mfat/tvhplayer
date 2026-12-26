"""The row over the player: the sidebar's button, what is on, messages, and how well it comes in."""

import time

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStyle, QStyleOptionToolButton, QStylePainter, QToolButton,
    QVBoxLayout, QWidget,
)

try:
    from .a11y import describe
    from .player_bar import IconToolButton
    from .ui_theme import RoundPopup
except ImportError:
    from a11y import describe
    from player_bar import IconToolButton
    from ui_theme import RoundPopup

# How long a message takes the place of what is playing.
MESSAGE_MS = 6000
BAR_GOOD, BAR_WEAK = '#2e8b57', '#b45309'


class NoticeButton(QToolButton):
    """A message to click on, cut short when there is no room for it."""

    def minimumSizeHint(self):
        return QSize(min(48, super().sizeHint().width()), super().minimumSizeHint().height())

    def paintEvent(self, _event):
        painter, option = QStylePainter(self), QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = option.fontMetrics.elidedText(option.text, Qt.TextElideMode.ElideRight, max(self.width() - 14, 0))
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)


class NowPlaying(QWidget):
    """The channel in bold, then its programme and until when, on one line."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name, self.details = '', ''
        self._ink = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.show_playing('', '')

    def show_playing(self, name, details):
        name, details = (name, details) if name else ('', 'Nothing playing')
        if (name, details) == (self.name, self.details):
            return
        self.name, self.details = name, details
        text = ' · '.join(part for part in (name, details) if part)
        describe(self, text)
        self.setToolTip(text if name else '')
        self.update()

    def on_dark(self):
        """For the bar over the picture, which is dark in every theme."""
        self._ink = QColor('#ededed')

    def minimumSizeHint(self):
        return QSize(40, self.fontMetrics().height())

    def sizeHint(self):
        return QSize(200, self.fontMetrics().height())

    def paintEvent(self, _event):
        painter, box = QPainter(self), self.rect().adjusted(6, 0, -6, 0)
        painter.setPen(self._ink or self.palette().color(QPalette.ColorRole.WindowText))
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if self.name:
            bold = self.font()
            bold.setWeight(bold.Weight.DemiBold)
            painter.setFont(bold)
            metrics = QFontMetrics(bold)
            painter.drawText(box, align, metrics.elidedText(self.name, Qt.TextElideMode.ElideRight, box.width()))
            box.setLeft(box.left() + metrics.horizontalAdvance(self.name))
            painter.setFont(self.font())
        if box.width() > 20 and self.details:
            text = f' · {self.details}' if self.name else self.details
            painter.drawText(box, align, self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, box.width()))


class QualityPopup(RoundPopup):
    """The readings behind the meter. A click elsewhere or Escape closes it, as with a menu."""

    WIDTH = 250

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('qualityPopup')
        self.setMinimumWidth(self.WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        self.title = QLabel()
        font = self.title.font()
        font.setWeight(font.Weight.DemiBold)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(0, 1)
        layout.addLayout(self.grid)
        self.rows = []
        for row in range(3):
            name, value = QLabel(), QLabel()
            name.setObjectName('rowDesc')
            value.setFont(font)
            for label in (name, value):
                # A tuner's name comes from the server.
                label.setTextFormat(Qt.TextFormat.PlainText)
            self.grid.addWidget(name, row, 0)
            self.grid.addWidget(value, row, 1, Qt.AlignmentFlag.AlignRight)
            self.rows.append((name, value))
        self.advice = QLabel()
        self.advice.setWordWrap(True)
        layout.addWidget(self.advice)
        self.closed_at = 0.0

    def show_quality(self, quality):
        self.title.setText(quality.title)
        for index, (name, value) in enumerate(self.rows):
            row = quality.rows[index] if index < len(quality.rows) else ('', '')
            name.setText(row[0])
            value.setText(row[1])
            name.setVisible(bool(row[0]))
            value.setVisible(bool(row[0]))
        self.advice.setText(quality.advice)
        self.advice.setVisible(bool(quality.advice))
        describe(self, quality.title, '. '.join([*(f'{name}: {value}' for name, value in quality.rows),
                                                 *filter(None, [quality.advice])]))
        self.adjustSize()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.closed_at = time.monotonic()


class QualityMeter(QToolButton):
    """Four bars and a number; hidden while nothing is known."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.quality = None
        self.popup = QualityPopup(self)
        self.clicked.connect(self._open)
        self.hide()

    def show_quality(self, quality):
        if quality == self.quality:
            return
        self.quality = quality
        self.setVisible(quality is not None)
        if quality is None:
            self.popup.hide()
            return
        words = f'{quality.title}, {quality.text}'
        describe(self, words)
        self.setToolTip(words)
        self.popup.show_quality(quality)
        self.updateGeometry()
        self.update()

    def _open(self):
        # The press that closed the popup is also a click on the button.
        if self.quality is None or time.monotonic() - self.popup.closed_at < 0.2:
            return
        self.popup.show_quality(self.quality)
        corner = self.mapToGlobal(QPoint(self.width() - self.popup.width(), self.height() + 6))
        self.popup.move(corner)
        self.popup.show()

    def sizeHint(self):
        text = self.quality.text if self.quality is not None else ''
        return QSize(self.fontMetrics().horizontalAdvance(text) + 17 + 7 + 20, 31)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):
        painter, option = QStylePainter(self), QStyleOptionToolButton()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        if self.quality is None:
            return
        ink = self.palette().color(QPalette.ColorRole.ButtonText)
        off = QColor(ink)
        off.setAlpha(50)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        top = (self.height() - 16) / 2
        for bar in range(4):
            lit = bar < self.quality.bars
            painter.setBrush(QColor(BAR_WEAK if self.quality.weak else BAR_GOOD) if lit else off)
            height = 4 + 3 * bar
            painter.drawRoundedRect(QRectF(11 + 4 * bar, top + 15 - height, 3, height), 0.5, 0.5)
        painter.setPen(ink)
        painter.drawText(self.rect().adjusted(34, 0, -10, 0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.quality.text)


class GridCells(QWidget):
    """Three by three squares. The pointer or the arrow keys choose how many of them become panes."""

    SIDES, CELL, SPACE = 3, 34, 5
    picked = pyqtSignal(int, int)
    pointed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.most, self.at = self.SIDES ** 2, (1, 1)
        self.setFixedSize(*[self.SIDES * self.CELL + (self.SIDES - 1) * self.SPACE] * 2)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def allowed(self, rows, columns):
        return rows * columns <= self.most

    def point(self, rows, columns):
        rows, columns = (max(1, min(self.SIDES, side)) for side in (rows, columns))
        if self.allowed(rows, columns) and (rows, columns) != self.at:
            self.at = rows, columns
            self.update()
            self.pointed.emit()

    def _cell(self, position):
        step = self.CELL + self.SPACE
        return int(position.y()) // step + 1, int(position.x()) // step + 1

    def mouseMoveEvent(self, event):
        self.point(*self._cell(event.position()))

    def mouseReleaseEvent(self, event):
        cell = self._cell(event.position())
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()) and self.allowed(*cell):
            self.point(*cell)
            self.picked.emit(*self.at)

    def keyPressEvent(self, event):
        rows, columns = self.at
        key = event.key()
        step = {Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0), Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1)}.get(key)
        if step is not None:
            self.point(rows + step[0], columns + step[1])
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picked.emit(*self.at)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink, chosen = palette.color(QPalette.ColorRole.Text), palette.color(QPalette.ColorRole.Highlight)
        for row in range(self.SIDES):
            for column in range(self.SIDES):
                on = row < self.at[0] and column < self.at[1]
                edge = QColor(chosen if on else ink)
                if not on:
                    edge.setAlpha(110 if self.allowed(row + 1, column + 1) else 35)
                fill = QColor(chosen)
                fill.setAlpha(90 if on else 0)
                painter.setPen(QPen(edge, 1.5))
                painter.setBrush(fill)
                step = self.CELL + self.SPACE
                painter.drawRoundedRect(QRectF(column * step + 1, row * step + 1, self.CELL - 2, self.CELL - 2), 4, 4)


class GridPicker(RoundPopup):
    """How many panes the player has, and how they lie."""

    chosen = pyqtSignal(int, int)
    fit = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('gridPicker')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        self.words = QLabel()
        self.words.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.words)
        self.cells = GridCells()
        self.cells.pointed.connect(self._say)
        self.cells.picked.connect(self._picked)
        layout.addWidget(self.cells, 0, Qt.AlignmentFlag.AlignHCenter)
        self.fit_btn = QPushButton("Arrange Automatically")
        self.fit_btn.setAutoDefault(False)
        self.fit_btn.setToolTip("Makes the pictures as large as the window allows")
        self.fit_btn.clicked.connect(lambda: (self.hide(), self.fit.emit()))
        layout.addWidget(self.fit_btn)
        self.closed_at = 0.0

    def offer(self, most, count, grid):
        """``most`` panes can be had, and there are ``count`` now, in a chosen ``grid`` or by themselves."""
        self.cells.most = max(most, count)
        # The first that has as many panes, side by side rather than one over the other.
        shapes = [(rows, columns) for rows in range(1, 4) for columns in range(1, 4)]
        self.cells.at = grid or next((shape for shape in shapes if shape[0] * shape[1] >= count and self.cells.allowed(*shape)), (1, 1))
        self.fit_btn.setVisible(grid is not None)
        self._say()
        self.adjustSize()

    def _say(self):
        rows, columns = self.cells.at
        words = "One picture" if rows * columns == 1 else f"{columns} across, {rows} down"
        self.words.setText(words)
        describe(self.cells, f"Panes: {words}", "Use the arrow keys to choose, and Enter to set.")

    def _picked(self, rows, columns):
        self.hide()
        self.chosen.emit(rows, columns)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.closed_at = time.monotonic()


def menu_button(menu, icons_dir):
    """A button for the app's menu, at the end of a view's top row. F10 opens it, as it does a menu bar."""
    button = IconToolButton(icons_dir / 'menu.svg', 18)
    button.fill_when_on()
    button.setCheckable(True)
    describe(button, "Menu", "Opens the menu. Keyboard: F10.")
    button.setToolTip("Menu (F10)")
    button.setShortcut("F10")
    button.menu_closed = 0.0

    def opened():
        # The press that closed the menu is also a click on the button.
        if time.monotonic() - button.menu_closed < 0.2:
            button.setChecked(False)
            return
        button.setChecked(True)
        menu.popup(button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height() + 6)))

    def closed():
        button.menu_closed = time.monotonic()
        button.setChecked(False)

    button.clicked.connect(opened)
    menu.aboutToHide.connect(closed)
    return button


class PlayerToolbar(QWidget):
    """``status_label`` holds the app's last message, shown for a while over what is playing."""

    def __init__(self, icons_dir, parent=None):
        super().__init__(parent)
        self.setAccessibleName("Player toolbar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(6)
        self.sidebar_btn = IconToolButton(icons_dir / 'sidebar.svg', 18)
        self.sidebar_btn.setCheckable(True)
        self.sidebar_btn.setChecked(True)
        self.sidebar_btn.fill_when_on()
        describe(self.sidebar_btn, "Channel sidebar", "Shows or hides the channel list.")
        self.sidebar_btn.setToolTip("Show or hide the channel sidebar")
        layout.addWidget(self.sidebar_btn)
        self.now = NowPlaying()
        layout.addWidget(self.now, 1)
        self.status_label = QLabel("Ready")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(40)
        self.status_label.setIndent(6)
        describe(self.status_label, description="Application status")
        self.status_label.hide()
        layout.addWidget(self.status_label, 1)
        self.put_back_btn = QPushButton("Put Player Back")
        self.put_back_btn.setToolTip("Shows it in this window again")
        self.put_back_btn.hide()
        layout.addWidget(self.put_back_btn)
        self.notices = QHBoxLayout()
        self.notices.setSpacing(6)
        layout.addLayout(self.notices)
        self.meter = QualityMeter()
        layout.addWidget(self.meter)
        self.split_btn = IconToolButton(icons_dir / 'split.svg', 18)
        describe(self.split_btn, "Split player", "Plays another channel beside this one.")
        self.grid_btn = IconToolButton(icons_dir / 'chevron_down.svg', 12)
        self.grid_btn.setFixedWidth(24)
        describe(self.grid_btn, "Number of panes", "Chooses how many channels play at once and how they lie.")
        self.grid_btn.setToolTip("Choose how many panes")
        self.grid_picker = GridPicker(self)
        self.show_split_room(True, '')
        both = QHBoxLayout()
        both.setSpacing(2)
        both.addWidget(self.split_btn)
        both.addWidget(self.grid_btn)
        layout.addLayout(both)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.setInterval(MESSAGE_MS)
        self._message_timer.timeout.connect(self._message_over)

    def add_menu(self, menu, icons_dir):
        self.menu_btn = menu_button(menu, icons_dir)
        self.layout().addWidget(self.menu_btn)

    def show_side_words(self, recordings):
        name, listed = ("Recordings sidebar", "list of recordings") if recordings else ("Channel sidebar", "channel list")
        describe(self.sidebar_btn, name, f"Shows or hides the {listed}.")
        self.sidebar_btn.setToolTip("Show or hide the list of recordings" if recordings else "Show or hide the channel sidebar")

    def open_grid(self, most, count, grid):
        picker = self.grid_picker
        # The press that closed it is also a click on the button.
        if time.monotonic() - picker.closed_at < 0.2:
            return
        picker.offer(most, count, grid)
        picker.move(self.grid_btn.mapToGlobal(QPoint(self.grid_btn.width() - picker.width(), self.grid_btn.height() + 6)))
        picker.show()
        picker.cells.setFocus(Qt.FocusReason.PopupFocusReason)

    def show_split_room(self, room, why, grid=True):
        self.grid_btn.setEnabled(grid)
        if self.split_btn.isEnabled() != room or self.split_btn.toolTip() != (why or "Add a player pane"):
            self.split_btn.setEnabled(room)
            self.split_btn.setToolTip(why or "Add a player pane")

    def lie_beside_the_list(self, on):
        """Over the lists while the player is in a window of its own: there is no sidebar to hide then."""
        self.sidebar_btn.setVisible(not on)
        self.put_back_btn.setVisible(on)
        self.layout().setContentsMargins(6 if on else 0, 0, 0, 0 if on else 8)

    def message_shown(self):
        """``status_label`` has a new message."""
        shown = bool(self.status_label.text())
        self.now.setVisible(not shown)
        self.status_label.setVisible(shown)
        if shown:
            self._message_timer.start()
        else:
            self._message_timer.stop()

    def _message_over(self):
        self.status_label.hide()
        self.now.show()
