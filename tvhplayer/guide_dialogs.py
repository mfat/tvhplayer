"""TV guides for servers on this computer: which channels have one, choosing one, and the guides in use.

The work is done by ``core.guide_feeds`` and ``core.guide_update`` on worker
threads; these windows show it in plain words.
"""

from __future__ import annotations

import os

from PyQt6.QtCore import QAbstractListModel, QModelIndex, Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain
    from .core.guide_feeds import is_web_address
    from .two_line_list import STATUS_ROLE
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain
    from core.guide_feeds import is_web_address
    from two_line_list import STATUS_ROLE


def guide_line(total, have):
    """How many channels have no guide, for the line that says so."""
    missing = total - have
    if not total:
        return 'No channels yet'
    if not missing:
        return 'All channels have a program guide' if total > 1 else 'The channel has a program guide'
    return f'{missing:,} of {total:,} channels {"has" if missing == 1 else "have"} no program guide'


class GuidedChannel:
    """One row of ``_ChannelModel``: a list can have tens of thousands."""

    __slots__ = ('uuid', 'name')

    def __init__(self, uuid, name):
        self.uuid, self.name = uuid, name


class _ChannelModel(QAbstractListModel):
    """Channels with the guide each one uses. No item objects: a server can have tens of thousands."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.channels = []
        self._guides = {}

    def show(self, channels, guides):
        self.beginResetModel()
        self.channels, self._guides = channels, guides
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.channels)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        channel = self.channels[index.row()]
        guide = self._guides.get(channel.uuid, 'No guide')
        if role == Qt.ItemDataRole.DisplayRole:
            return channel.name
        if role == STATUS_ROLE:
            return guide
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f'{channel.name}. {guide}'
        return None


class AddGuideDialog(QDialog):
    """Ask for a guide's web address or file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.location = ''
        self.setWindowTitle('Add Guide')
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('https://… or a file on this computer')
        describe(self.edit, 'Guide address or file',
                 'The web address of an XMLTV guide, packed or not, or a guide file on this computer.')
        layout.addWidget(buddy_label('&Web address or file of an XMLTV guide:', self.edit))
        row = QHBoxLayout()
        row.addWidget(self.edit, 1)
        browse = QPushButton('&Browse…')
        explain(browse, 'Choose a guide file on this computer', 'Browse')
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.error_label = QLabel('')
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('&Add')
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, 'Guide File', '', 'XMLTV guides (*.xml *.gz *.xz);;All files (*)')
        if path:
            self.edit.setText(path)

    def _accept(self):
        text = self.edit.text().strip()
        if not text:
            announce_label(self.error_label, 'Enter a web address or pick a file.')
            return
        if not is_web_address(text):
            text = os.path.abspath(os.path.expanduser(text))
            if not os.path.isfile(text):
                announce_label(self.error_label, 'There is no file there.')
                return
        self.location = text
        self.accept()
