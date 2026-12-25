"""The toolbar's button for recordings, and the popup it opens."""

import time

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

try:
    from .a11y import describe
    from .player_bar import DOT_SVG, svg_icon
    from .recording_tasks import CONVERTING, FAILED, NEXT, RECORDING, key_text
    from .ui_theme import RoundPopup
except ImportError:
    from a11y import describe
    from player_bar import DOT_SVG, svg_icon
    from recording_tasks import CONVERTING, FAILED, NEXT, RECORDING, key_text
    from ui_theme import RoundPopup

_LINE = ('<svg viewBox="0 0 16 16" fill="none" stroke="{c}" stroke-width="%s" stroke-linecap="round" '
         'stroke-linejoin="round"><path d="%s"/></svg>')
RING_SVG = '<svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.7" fill="none" stroke="{c}" stroke-width="2"/></svg>'
WARN_SVG = _LINE % ('1.7', 'M8 2.2l6 11H2zM8 6.5v3M8 11.5v.01')
# What stands before a row of each part: the picture, and its color on light and on dark.
ICONS = {
    FAILED: (_LINE % ('2', 'M4 4l8 8M12 4l-8 8'), '#a3281b', '#ff9a8c'),
    RECORDING: (DOT_SVG, '#dc2626', '#f87171'),
    CONVERTING: (_LINE % ('1.5', 'M3 6.5h9M9.5 4L12 6.5M13 10H4M6.5 12.5L4 10'), '#45484b', '#c9ccd0'),
    NEXT: ('<svg viewBox="0 0 16 16" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round">'
           '<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.2 1.6"/></svg>', '#1d4ed8', '#93b4ff'),
}
PARTS = ((FAILED, "Failed", "Dismiss"), (RECORDING, "Recording now", "Stop"),
         (CONVERTING, "Converting", "Cancel"), (NEXT, "Next", "Cancel"))


def _dark(widget):
    return widget.palette().color(QPalette.ColorRole.Window).lightness() < 128


class TaskRow(QWidget):
    """One recording or conversion with its button."""

    def __init__(self, state, word, act, parent=None):
        super().__init__(parent)
        self._act, self.task, self._word = act, None, word
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(8)
        icon = QLabel()
        markup, light, dark = ICONS[state]
        icon.setPixmap(svg_icon(markup, dark if parent is not None and _dark(parent) else light, 14).pixmap(QSize(14, 14)))
        icon.setFixedWidth(16)
        row.addWidget(icon)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title, self.line = QLabel(), QLabel()
        font = self.title.font()
        font.setWeight(font.Weight.DemiBold)
        self.title.setFont(font)
        self.line.setObjectName('rowDesc')
        for label in (self.title, self.line):
            # Titles come from guides and servers. A long one must not widen the popup.
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            texts.addWidget(label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.setProperty('low', state == RECORDING)
        texts.addWidget(self.bar)
        row.addLayout(texts, 1)
        self.button = QPushButton(word)
        self.button.setAutoDefault(False)
        self.button.clicked.connect(lambda: self._act(self.task))
        row.addWidget(self.button)

    def show_task(self, task, usable):
        self.task = task
        for label, text in ((self.title, task.title), (self.line, task.line)):
            if label.text() != text:
                label.setText(text)
                label.setToolTip(text)
        self.bar.setVisible(task.progress is not None)
        self.bar.setValue(round(1000 * (task.progress or 0)))
        describe(self.button, f"{self._word} {task.title}")
        self.button.setEnabled(usable)


class RecordingsPopup(RoundPopup):
    """A click elsewhere or Escape closes it, as with a menu. It follows the tasks while it is open."""

    WIDTH = 340
    show_all = pyqtSignal()

    def __init__(self, tasks, parent):
        super().__init__(parent)
        self.tasks = tasks
        self.setObjectName('recordingsPopup')
        self.setAccessibleName("Recordings under way")
        self.setFixedWidth(self.WIDTH)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 6, 12, 10)
        self._layout.setSpacing(0)
        self.rows, self._shown = {}, None
        self._body = QVBoxLayout()
        self._body.setSpacing(0)
        self._layout.addLayout(self._body)
        self.all_btn = QPushButton("Show All Recordings")
        self.all_btn.setAutoDefault(False)
        self.all_btn.setToolTip("Lists them beside the player")
        self.all_btn.clicked.connect(lambda: (self.hide(), self.show_all.emit()))
        rule = QFrame()
        rule.setObjectName('rowSeparator')
        rule.setFixedHeight(1)
        self._layout.addSpacing(8)
        self._layout.addWidget(rule)
        self._layout.addSpacing(10)
        self._layout.addWidget(self.all_btn)
        self.closed_at = 0.0
        tasks.changed.connect(self.refresh)

    def refresh(self):
        if not self.isVisible():
            return
        parts = [(state, title, word, self.tasks.in_state(state)) for state, title, word in PARTS]
        shown = [(state, task.key) for state, _title, _word, found in parts for task in found], self.tasks.error
        if shown != self._shown:
            self._shown = shown
            self._build(parts)
        for state, _title, _word, found in parts:
            for task in found:
                self.rows[state, task.key].show_task(task, state == FAILED or self.tasks.can_stop(task))

    def _build(self, parts):
        focused = next((key for key, row in self.rows.items() if row.button is self.focusWidget()), None)
        while self._body.count():
            widget = self._body.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.rows = {}
        for state, title, word, found in parts:
            if found:
                self._body.addWidget(self._heading(title))
            elif state == RECORDING:
                self._body.addWidget(self._note(self.tasks.error or "Nothing is recording."))
            for task in found:
                row = TaskRow(state, word, self.tasks.dismiss if state == FAILED else self.tasks.stop, self)
                self.rows[state, task.key] = row
                self._body.addWidget(row)
        if focused in self.rows:
            self.rows[focused].button.setFocus()
        elif focused is not None:
            # Its row is gone: the keyboard stays in the popup.
            self.all_btn.setFocus()
        self._layout.activate()
        self.adjustSize()

    def _heading(self, text):
        label = QLabel(text)
        label.setStyleSheet('font-size: 12px; font-weight: 600; color: palette(placeholder-text);')
        label.setContentsMargins(0, 6, 0, 0)
        return label

    def _note(self, text):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setContentsMargins(0, 6, 0, 6)
        return label

    def open_at(self, button, above=False):
        """Right under a button, or over it in fullscreen, where the bar is at the bottom."""
        self.show()
        self._shown = None
        self.refresh()
        y = -self.height() - 6 if above else button.height() + 6
        self.move(button.mapToGlobal(QPoint(button.width() - self.width(), y)))

    def hideEvent(self, event):
        super().hideEvent(event)
        self.closed_at = time.monotonic()


class RecordingsButton(QPushButton):
    """A red dot with how many recordings run, or a ring when none does, and a sign after a failure not seen yet."""

    def __init__(self, tasks, popup, parent=None, above=False):
        super().__init__(parent)
        self.tasks, self.popup, self._above = tasks, popup, above
        self._seen, self._look = set(), None
        self.clicked.connect(self._open)
        tasks.changed.connect(self.refresh)
        self.refresh()

    def _failures(self):
        return {key_text(task.key) for task in self.tasks.in_state(FAILED)}

    def warns(self):
        return bool(self._failures() - self._seen)

    def refresh(self):
        if self.popup.isVisible():
            self._seen |= self._failures()
        running, warns = self.tasks.running(), self.warns()
        if (running, warns) == self._look:
            return
        self._look = running, warns
        self.updateGeometry()
        self.update()
        words = ("Nothing is recording" if not running else
                 "1 recording under way" if running == 1 else f"{running} recordings under way")
        if warns:
            words += f", {len(self._failures() - self._seen)} failed"
        describe(self, words, "Shows what records now and next.")
        self.setToolTip(words)

    def sizeHint(self):
        running, warns = self._look or (0, False)
        parts = [12] + ([self.fontMetrics().horizontalAdvance(str(running))] if running else []) + ([14] if warns else [])
        return QSize(max(38, sum(parts) + 6 * (len(parts) - 1) + 20), 31)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        super().paintEvent(event)
        running, warns = self._look or (0, False)
        ink, dark = self.palette().color(QPalette.ColorRole.ButtonText), self._above or _dark(self)
        if self._above:
            ink = QColor('#ededed')
        painter = QPainter(self)
        width = self.fontMetrics().horizontalAdvance(str(running)) if running else 0
        x = (self.width() - (self.sizeHint().width() - 20 if running or warns else 12)) // 2
        dot = svg_icon(DOT_SVG, ICONS[RECORDING][1], 12) if running else svg_icon(RING_SVG, ink.name(), 12)
        dot.paint(painter, QRect(x, (self.height() - 12) // 2, 12, 12))
        x += 18
        if running:
            painter.setPen(ink)
            painter.drawText(QRect(x, 0, width + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, str(running))
            x += width + 6
        if warns:
            svg_icon(WARN_SVG, ICONS[FAILED][2 if dark else 1], 14).paint(
                painter, QRect(x, (self.height() - 14) // 2, 14, 14))

    def _open(self):
        # The press that closed the popup is also a click on the button.
        if time.monotonic() - self.popup.closed_at < 0.2:
            return
        self.popup.open_at(self, self._above)
        self.refresh()
