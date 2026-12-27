"""Over the picture while a channel gathers what it starts with: how far it is, and a way to start sooner."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QProgressBar, QPushButton, QVBoxLayout

try:
    from .a11y import announce, describe
except ImportError:
    from a11y import announce, describe

WIDTH = 280


class BufferingCard(QFrame):
    play_now = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            'BufferingCard { background: #1d1f20; border: 1px solid #45484b; border-radius: 8px; }'
            ' QLabel { color: #ededed; background: transparent; }'
            ' QProgressBar { background: #45484b; border: 0; border-radius: 3px; }'
            ' QProgressBar::chunk { background: #ededed; border-radius: 3px; }'
            ' QPushButton { background: #2b2d2e; color: #ededed; border: 1px solid #5d6166; border-radius: 6px; padding: 5px 14px; }'
            ' QPushButton:hover { background: #45484b; } QPushButton:focus { border-color: #8db8ea; }')
        self.words = QLabel(self)
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.words.setWordWrap(True)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.button = QPushButton('Play Now', self)
        self.button.setAutoDefault(False)
        self.button.setToolTip('Starts without waiting for the rest')
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.play_now)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        layout.addWidget(self.words)
        layout.addWidget(self.bar)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        describe(self.bar, 'Buffering')
        self.hide()

    def show_state(self, state, picture):
        """``picture`` is where the channel's picture is, in the parent."""
        self.words.setText(f'Buffering… {int(state.seconds)} of {state.target:g} seconds')
        self.bar.setValue(round(100 * state.seconds / state.target))
        width = max(1, min(WIDTH, picture.width() - 16))
        height = self.heightForWidth(width) if self.hasHeightForWidth() else self.sizeHint().height()
        self.setGeometry(picture.center().x() - width // 2, picture.center().y() - height // 2, width, height)
        if self.isHidden():
            self.show()
            # Said once: a reader would otherwise count along.
            announce(self, 'Buffering')
        self.raise_()
