"""The recordings of the shown source, beside the player: a list with a filter, a search and what can be done with one."""

import os

from PyQt6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QMenu, QMessageBox, QProgressBar,
    QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

try:
    from . import ui_theme
    from .a11y import describe
    from .channel_view import CARD_GAP, RECORDING_COLOR, SideBySide
    from .core import recording_rows as rows
    from .file_manager import show_in_file_manager
    from .player_bar import svg_icon
    from .sidebar import GroupDelegate, GroupList
    from .two_line_list import on_enter
except ImportError:
    import ui_theme
    from a11y import describe
    from channel_view import CARD_GAP, RECORDING_COLOR, SideBySide
    from core import recording_rows as rows
    from file_manager import show_in_file_manager
    from player_bar import svg_icon
    from sidebar import GroupDelegate, GroupList
    from two_line_list import on_enter

REFRESH_MS = 5000
# The disk is asked once for so many refreshes.
DISK_EVERY = 6
_LINE = '<svg viewBox="0 0 16 16" fill="none" stroke="{c}" stroke-width="%s" stroke-linecap="round" stroke-linejoin="round">%s</svg>'
STATE_ICONS = {
    rows.RECORDING: ('<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="5" fill="{c}"/></svg>', RECORDING_COLOR, '#f87171'),
    rows.PLANNED: (_LINE % ('1.7', '<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.2 1.6"/>'), '#1d4ed8', '#93b4ff'),
    rows.RECORDED: (_LINE % ('2.2', '<path d="M3 8.5l3.2 3.2L13 4.5"/>'), '#166534', '#6ee7a0'),
    rows.FAILED: (_LINE % ('2.2', '<path d="M4 4l8 8M12 4l-8 8"/>'), '#a3281b', '#ff9a8c'),
}
ROW_ROLE = Qt.ItemDataRole.UserRole + 1


class RecordingModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == ROW_ROLE:
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            return row.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            now = rows.now()
            return ', '.join(part for part in (row.title, row.channel, row.state, row.when(now), row.note(now)) if part)
        if role == Qt.ItemDataRole.ToolTipRole:
            now = rows.now()
            return '\n'.join(part for part in (row.title, row.channel, row.when(now), row.note(now)) if part)
        return None

    def show(self, new):
        """True when the rows are others than before, so that a selection has to be found again."""
        same = [row.key for row in new] == [row.key for row in self.rows]
        if not same:
            self.beginResetModel()
            self.rows = new
            self.endResetModel()
            return True
        self.rows = new
        if new:
            # Only those on screen are drawn again, with the minutes that are left by now.
            self.dataChanged.emit(self.index(0), self.index(len(new) - 1))
        return False


class RecordingDelegate(QStyledItemDelegate):
    """A card as in the channel list: title and when, then the state, the channel and what there is to say."""

    ICON = 13

    def __init__(self, parent=None):
        super().__init__(parent)
        self._icons = {}

    def sizeHint(self, option, index):
        return QSize(0, option.fontMetrics.lineSpacing() * 2 + 14 + CARD_GAP)

    def _icon(self, state, dark):
        icon = self._icons.get((state, dark))
        if icon is None:
            markup, light_color, dark_color = STATE_ICONS[state]
            icon = self._icons[state, dark] = svg_icon(markup, dark_color if dark else light_color, self.ICON)
        return icon

    def paint(self, painter, option, index):
        row = index.data(ROW_ROLE)
        if row is None:
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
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

        inside = card.toRect().adjusted(10, 0, -10, 0)
        bold, small = QFont(opt.font), QFont(opt.font)
        bold.setWeight(QFont.Weight.DemiBold)
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.88)
        else:
            small.setPixelSize(max(1, round(small.pixelSize() * 0.88)))
        line = QFontMetrics(opt.font).lineSpacing()
        done = (rows.now() - row.start) / (row.stop - row.start) if row.state == rows.RECORDING and row.stop > row.start > 0 else None
        top = inside.top() + (inside.height() - 2 * line - (6 if done is not None else 0)) // 2
        metrics, now = QFontMetrics(small), rows.now()
        for number, (left, right, font) in enumerate(((row.title, row.when(now), bold), (row.channel, row.note(now), opt.font))):
            area = QRect(inside.left(), top + number * line, inside.width(), line)
            width = min(metrics.horizontalAdvance(right) + 1, inside.width() * 62 // 100)
            painter.setFont(small)
            painter.setPen(faint)
            painter.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             metrics.elidedText(right, Qt.TextElideMode.ElideRight, width))
            if number:
                self._icon(row.state, fill.lightness() < 128).paint(
                    painter, QRect(area.left(), area.top() + (line - self.ICON) // 2, self.ICON, self.ICON))
                area.setLeft(area.left() + self.ICON + 6)
            area.setRight(inside.right() - (width + 12 if right else 0))
            painter.setFont(font)
            painter.setPen(ink)
            painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetrics(font).elidedText(left, Qt.TextElideMode.ElideRight, max(area.width(), 0)))
        if done is not None:
            bar = QRect(inside.left(), top + 2 * line + 3, inside.width(), 3)
            track = QColor(ink)
            track.setAlpha(34)
            painter.fillRect(bar, track)
            bar.setWidth(round(bar.width() * min(max(done, 0), 1)))
            painter.fillRect(bar, QColor(RECORDING_COLOR))
        painter.restore()


class RecordingsPane(QWidget):
    """``host`` is the main window, whose source is shown and which stops, cancels and converts.

    A server's recordings are those the window has already read, so this asks
    it for nothing but the space on its disk. Files are looked at off the UI
    thread, one look at a time, and an answer for another source is dropped.
    """

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.setAccessibleName("Recordings")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        side = QFrame()
        side.setObjectName('channelGroups')
        side.setFixedWidth(max(GroupList.WIDTH, self.fontMetrics().averageCharWidth() * 14))
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 4)
        self.states = QListWidget()
        self.states.setObjectName('recordingStates')
        self.states.setFrameShape(QFrame.Shape.NoFrame)
        self.states.setItemDelegate(GroupDelegate(self.states))
        self.states.addItems(['All', *rows.STATES])
        self.states.setCurrentRow(0)
        describe(self.states, "Show", "Show only recordings that are in one state.")
        self.states.currentRowChanged.connect(lambda _row: self._show_rows())
        side_layout.addWidget(self.states, 1)
        self.disk_box = QWidget()
        disk_layout = QVBoxLayout(self.disk_box)
        disk_layout.setContentsMargins(10, 4, 10, 4)
        disk_layout.setSpacing(3)
        self.disk_place, self.disk_free, self.disk_total = QLabel(), QLabel(), QLabel()
        for label in (self.disk_place, self.disk_total):
            label.setObjectName('rowDesc')
        for label in (self.disk_place, self.disk_free, self.disk_total):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(1)
        self.disk_bar = QProgressBar()
        self.disk_bar.setRange(0, 1000)
        self.disk_bar.setTextVisible(False)
        self.disk_bar.setFixedHeight(6)
        for widget in (self.disk_place, self.disk_bar, self.disk_free, self.disk_total):
            disk_layout.addWidget(widget)
        self.disk_box.hide()
        side_layout.addWidget(self.disk_box)
        layout.addWidget(side)

        column = QVBoxLayout()
        column.setSpacing(6)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Title or channel")
        self.search_box.setClearButtonEnabled(True)
        describe(self.search_box, "Search recordings", "Escape closes the search.")
        self.search_box.textChanged.connect(lambda _text: self._show_rows())
        self.search_box.installEventFilter(self)
        self.search_box.hide()
        column.addWidget(self.search_box)
        self.model = RecordingModel(self)
        self.list = QListView()
        self.list.setModel(self.model)
        self.list.setItemDelegate(RecordingDelegate(self.list))
        self.list.setUniformItemSizes(True)
        self.list.setProperty('cards', True)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.viewport().setBackgroundRole(QPalette.ColorRole.Window)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._show_menu)
        self.list.selectionModel().currentChanged.connect(lambda *_: (self._sync(), self.host.start.refresh()))
        self._one_column = self.list.itemDelegate()
        self._side_by_side = SideBySide(
            self.list, self._one_column, lambda: self._one_column.sizeHint(self._view_option(), None).height())
        self.list.viewport().installEventFilter(self)
        self.list.doubleClicked.connect(lambda _index: self.play_selected())
        on_enter(self.list, self.play_selected)
        describe(self.list, "List of recordings", "Enter plays a finished recording.")
        self.empty = QLabel("No recordings here.")
        self.empty.setObjectName('footerNote')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.empty.setContentsMargins(2, 8, 2, 8)
        self.empty.setWordWrap(True)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list)
        self.stack.addWidget(self.empty)
        column.addWidget(self.stack, 1)
        self.note = QLabel("Planned recordings are made while TVHplayer is open and the computer is awake.")
        self.note.setObjectName('rowDesc')
        self.note.setWordWrap(True)
        column.addWidget(self.note)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.play_btn = QPushButton("&Play")
        self.play_btn.clicked.connect(self.play_selected)
        self.stop_btn = QPushButton("&Stop")
        self.stop_btn.clicked.connect(self.stop_selected)
        self.cancel_btn = QPushButton("&Cancel Recording")
        self.cancel_btn.clicked.connect(self.stop_selected)
        self.show_btn = QPushButton("Show &File")
        self.show_btn.clicked.connect(self.show_file)
        self.remove_btn = QPushButton("&Remove From List")
        self.remove_btn.clicked.connect(self.remove_selected)
        for button, tip in (
            (self.play_btn, "Plays it here. A double click does too"),
            (self.stop_btn, "Stops recording and keeps what was recorded"),
            (self.cancel_btn, "It will not be recorded"),
            (self.show_btn, "Opens the folder it is in"),
            (self.remove_btn, "The recorded file is kept"),
        ):
            button.setToolTip(tip)
            button.hide()
            buttons.addWidget(button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        layout.addLayout(column, 1)

        self._all = []
        self._sizes = {}
        self._space = None
        self._looking = False
        self._looks = 0
        self._source_key = None
        self._changing = False
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)

    def _view_option(self):
        option = QStyleOptionViewItem()
        self.list.initViewItemOption(option)
        return option

    def spread(self, on):
        """Cards side by side, for when the list has the whole window."""
        self.list.setFlow(QListView.Flow.LeftToRight if on else QListView.Flow.TopToBottom)
        self.list.setWrapping(on)
        self.list.setResizeMode(QListView.ResizeMode.Adjust if on else QListView.ResizeMode.Fixed)
        self.list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn if on else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setItemDelegate(self._side_by_side if on else self._one_column)
        self._side_by_side.fit(self.list)

    # What is shown

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()
        self._looks = 0
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def refresh(self):
        """Make the rows again from what the window knows. Nothing to do while they are not shown."""
        if not self.isVisible() or getattr(self.host, '_closing', False):
            return
        key = self.host.recordings_source()
        if key != self._source_key:
            self._source_key = key
            self._space, self._looks = None, 0
        items = self.host.playlist_recordings()
        jobs = self.host.hand_made_recordings()
        found = rows.job_rows(jobs, self._sizes) + rows.copy_rows(self.host.converted_copies(), self._sizes)
        if items is None:
            found += rows.server_rows(self.host.server_recordings(), self.host.recording_size)
        else:
            found += rows.playlist_rows(items, self._sizes)
        self._all = rows.in_order(found)
        self.note.setVisible(items is not None)
        self._show_rows()
        self._look([row.path for row in self._all if row.path] + [
            getattr(job.recorder, 'file_path', None) or '' for job in jobs])

    def _look(self, paths):
        if self._looking:
            return
        ask_disk = self._looks % DISK_EVERY == 0
        self._looks += 1
        # A finished file keeps its size.
        growing = {row.path for row in self._all if row.state == rows.RECORDING}
        paths = [path for path in dict.fromkeys(paths) if path and (path in growing or self._sizes.get(path) is None)]
        if not paths and not ask_disk:
            return
        self._looking, key = True, self._source_key

        def looked(result, error):
            self._looking = False
            if error is None and result is not None:
                sizes, space = result
                changed = any(self._sizes.get(path) != size for path, size in sizes.items())
                self._sizes.update(sizes)
                if key == self._source_key:
                    if ask_disk:
                        self._space = space
                    self._show_disk()
                if changed:
                    self.refresh()

        try:
            self.host.look_at_recordings(paths, looked)
        except Exception as error:
            print(f"Debug: Could not look at the recordings: {error}")
            self._looking = False

    def _show_disk(self):
        disk = rows.disk(self.host.recordings_place(), self._space, self.host.low_space_gb())
        self.disk_box.setVisible(disk is not None)
        if disk is None:
            return
        self.disk_place.setText(disk.place)
        self.disk_place.setToolTip(disk.place)
        self.disk_bar.setProperty('low', disk.low)
        self.disk_bar.setValue(round(1000 * disk.used))
        self.disk_bar.update()
        self.disk_free.setText(disk.free_words())
        self.disk_total.setText(disk.total_words())
        font = self.disk_free.font()
        font.setWeight(QFont.Weight.DemiBold)
        self.disk_free.setFont(font)
        palette = QPalette(self.disk_place.palette())
        if disk.low:
            dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
            palette.setColor(QPalette.ColorRole.WindowText, QColor(STATE_ICONS[rows.FAILED][2 if dark else 1]))
        else:
            palette.setColor(QPalette.ColorRole.WindowText, self.palette().color(QPalette.ColorRole.WindowText))
        self.disk_free.setPalette(palette)
        describe(self.disk_bar, f"{disk.place}: {disk.free_words()} {disk.total_words()}")

    def _show_rows(self):
        current = self.current()
        state = rows.STATES[self.states.currentRow() - 1] if self.states.currentRow() > 0 else ''
        shown = rows.matching(self._all, state, self.search_box.text())
        scroll = self.list.verticalScrollBar().value()
        if self.model.show(shown) and current is not None:
            place = next((number for number, row in enumerate(shown) if row.key == current.key), None)
            if place is not None:
                self.list.setCurrentIndex(self.model.index(place))
            self.list.verticalScrollBar().setValue(scroll)
        self.stack.setCurrentWidget(self.list if shown else self.empty)
        self._sync()

    def current(self):
        return self.list.currentIndex().data(ROW_ROLE)

    # Search

    def is_searching(self):
        return not self.search_box.isHidden()

    def show_search(self, on):
        self.search_box.setVisible(on)
        if on:
            self.search_box.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.search_box.clear()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and watched is self.search_box and event.key() == Qt.Key.Key_Escape:
            self.host.search_btn.setChecked(False)
            self.list.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        # A pane that Python frees loses its attributes before its widgets go, which still send events.
        shown = getattr(self, 'list', None)
        if event.type() == QEvent.Type.Resize and shown is not None and shown.isWrapping() and watched is shown.viewport():
            self._side_by_side.fit(shown)
        return super().eventFilter(watched, event)

    # What can be done with one

    def can_play(self, row):
        # A server says itself when a file is gone.
        return (row is not None and row.state == rows.RECORDED
                and (row.key[0] == 'server' or self._sizes.get(row.path) is not None))

    def play_selected(self):
        row = self.current()
        if self.can_play(row):
            self.host.play_recording(row)

    def _can(self, row):
        """``(stop, cancel, show, remove)``."""
        if row is None:
            return False, False, False, False
        kind, busy = row.key[0], self._changing
        file = bool(row.path) and self._sizes.get(row.path) is not None
        return (row.state == rows.RECORDING and not busy, row.state == rows.PLANNED and not busy,
                file and row.state != rows.PLANNED, kind == 'playlist' and row.state in (rows.RECORDED, rows.FAILED))

    def _sync(self):
        row = self.current()
        possible = self._can(row)
        self.play_btn.setVisible(self.can_play(row))
        for button, on in zip((self.stop_btn, self.cancel_btn, self.show_btn, self.remove_btn), possible):
            button.setVisible(on)
        if row is not None:
            describe(self.stop_btn, "Stop", f"Stop recording {row.title} and keep what was recorded.")
            describe(self.cancel_btn, "Cancel recording", f"{row.title} will not be recorded.")

    def _show_menu(self, position):
        index = self.list.indexAt(position)
        if not index.isValid():
            return
        self.list.setCurrentIndex(index)
        row = self.current()
        menu = QMenu(self)
        menu.setAccessibleName("Recording actions")
        if self.can_play(row):
            menu.addAction("Play").triggered.connect(self.play_selected)
        for label, slot, on in zip(("Stop", "Cancel Recording", "Show File", "Remove From List"),
                                   (self.stop_selected, self.stop_selected, self.show_file, self.remove_selected),
                                   self._can(row)):
            if on:
                menu.addAction(label).triggered.connect(slot)
        if row.state == rows.RECORDED and row.key[0] != 'copy' and self._sizes.get(row.path) is not None:
            menu.addAction("Convert for Editing").triggered.connect(lambda: self.host.convert_for_editing(row.path))
        if row.channel and row.key[0] != 'copy':
            menu.addAction("Go to Channel").triggered.connect(lambda: self.host.show_recordings_channel(row))
        if not menu.isEmpty():
            menu.exec(self.list.viewport().mapToGlobal(position))

    def stop_selected(self):
        """Stop a recording that runs, or cancel a planned one."""
        row = self.current()
        stop, cancel, _show, _remove = self._can(row)
        if not (stop or cancel):
            return
        kind = row.key[0]
        if kind == 'job':
            self.host.stop_local_recording(row.source)
        elif kind == 'playlist':
            self.host.direct.recordings.cancel(row.source.id)
        else:
            self._change_on_server(row, stop)
            return
        self.refresh()

    def _change_on_server(self, row, stop):
        """The server answers later: stopping can take it seconds while it writes the file out."""
        entry = row.source

        def done(_result, error):
            self._changing = False
            if error is not None:
                QMessageBox.warning(self, "Recordings", f"{row.title} could not be {'stopped' if stop else 'cancelled'}: {error}")
            else:
                self.host.statusbar.showMessage(
                    f"Stopped recording {row.title}. The recorded file is kept." if stop else f"Cancelled {row.title}.")
            self._sync()
            self.host._refresh_tasks()

        self._changing = True
        self._sync()
        try:
            self.host.run_dvr_change(
                (lambda backend: backend.stop_dvr_entry(entry)) if stop else (lambda backend: backend.cancel_dvr_entry(entry)),
                done)
        except Exception as error:
            done(None, error)

    def show_file(self):
        row = self.current()
        if row is None or not self._can(row)[2]:
            return
        if not show_in_file_manager(row.path):
            self.host.statusbar.showMessage(f"{os.path.basename(row.path)} could not be shown.")

    def remove_selected(self):
        row = self.current()
        if row is not None and self._can(row)[3]:
            self.host.direct.recordings.remove(row.source.id)
