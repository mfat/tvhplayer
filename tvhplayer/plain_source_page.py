"""The page in TV Sources of a source whose kind has none of its own: its name, Edit and Remove."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

try:
    from .source_pages import OK_COLOR, ConfirmBar, button_for, danger_button
    from .sources_panel import SourceHeader
except ImportError:
    from source_pages import OK_COLOR, ConfirmBar, button_for, danger_button
    from sources_panel import SourceHeader


class PlainSourcePage(QWidget):
    edited = pyqtSignal()
    # The user agreed to it.
    removed = pyqtSignal()

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self._source = None
        layout = QVBoxLayout(self)
        self.header = SourceHeader(folder)
        layout.addWidget(self.header)
        row = QHBoxLayout()
        self.edit_btn = button_for('&Edit…', 'Change where this source is read from', self.edited.emit, 'Edit source')
        row.addWidget(self.edit_btn)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        self.remove_btn = button_for('&Remove Source…', 'Take this source and its channels off your list', self.ask_remove, 'Remove source')
        danger_button(self.remove_btn)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self.removed)
        layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.confirm)

    def show_source(self, source):
        """Show a ``SavedSource``, or nothing."""
        self._source = source
        self.confirm.dismiss()
        if source is None:
            return
        icon, kind = source.provider.label(source.entry)
        self.header.set_icon(icon, kind)
        self.header.show_state(source.info.name, kind, OK_COLOR, source.provider.ready(source.entry))

    def ask_remove(self):
        self.confirm.ask(f'Remove {self._source.info.name} from TVHplayer?')
