"""A row of two or more choices side by side, one of them on: which page of a window is shown."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget


class SwitchRow(QWidget):
    """``pages`` are ``(key, text)``. ``chosen`` says which one the user picked."""

    chosen = pyqtSignal(str)

    def __init__(self, pages, name, parent=None):
        super().__init__(parent)
        self.setAccessibleName(name)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.buttons = {}
        # One at a time, and the arrow keys go from one to the next.
        self._group = QButtonGroup(self)
        layout.addStretch(1)
        for key, text in pages:
            button = self.buttons[key] = QPushButton(text)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setMinimumWidth(130)
            button.toggled.connect(lambda on, button=button: self._show_on(button, on))
            button.clicked.connect(lambda _checked, key=key: self.chosen.emit(key))
            self._group.addButton(button)
            layout.addWidget(button)
        layout.addStretch(1)

    @staticmethod
    def _show_on(button, on):
        # The look of a window's main button, which stands out in every theme.
        button.setProperty('primary', on)
        button.update()

    def current(self):
        return next((key for key, button in self.buttons.items() if button.isChecked()), '')

    def set_current(self, key):
        self.buttons[key].setChecked(True)
