"""Which channels of a playlist have a TV guide, and what can be done for the others.

``GuideDialog`` is the same for the channels of a server.
"""

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListView, QProgressBar, QPushButton,
    QStyledItemDelegate, QVBoxLayout,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain
    from .direct_dialogs import ChooseStationDialog
    from .guide_dialogs import AddGuideDialog, GuidedChannel, _ChannelModel, guide_line
    from .two_line_list import TwoLineDelegate
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain
    from direct_dialogs import ChooseStationDialog
    from guide_dialogs import AddGuideDialog, GuidedChannel, _ChannelModel, guide_line
    from two_line_list import TwoLineDelegate

POLL_MS = 500


class PlaylistGuideDialog(QDialog):
    """The channels of ``source`` without a guide. ``features`` is the main window's ``direct``."""

    MISSING, ALL = 0, 1

    def __init__(self, features, source, parent=None):
        super().__init__(parent)
        self._features, self._source = features, source
        self._guide = features.guide_of(source)
        self._closed = False
        # The last question asked for the channels; older answers do not count.
        self._asked = None
        self._channels, self._names = [], {}
        self._provided = None
        # Whether an update ran since this opened, so that what is still missing was looked for.
        self._looked = False
        self._problem = ''
        self._busy = False
        title = f'Program Guide for {source.name}'
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.setMinimumSize(520, 520)
        self.resize(640, 620)
        layout = QVBoxLayout(self)
        self.count_label = QLabel('Reading the channels…')
        font = self.count_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.count_label.setFont(font)
        self.count_label.setWordWrap(True)
        self.update_btn = QPushButton('&Update Now')
        explain(self.update_btn, 'Get the latest programs, and look for guides again')
        row = QHBoxLayout()
        row.addWidget(self.count_label, 1)
        row.addWidget(self.update_btn)
        layout.addLayout(row)

        self.from_label = QLabel('')
        self.from_label.setWordWrap(True)
        self.another_btn = QPushButton('Use A&nother Guide…')
        explain(self.another_btn, 'Use a guide from a web address or a file for this source')
        self.provider_btn = QPushButton("Use the &Provider's Guide")
        explain(self.provider_btn, 'Go back to the guide that comes with this source')
        row = QHBoxLayout()
        row.addWidget(self.from_label, 1)
        row.addWidget(self.provider_btn)
        row.addWidget(self.another_btn)
        layout.addLayout(row)

        row = QHBoxLayout()
        self.show_combo = QComboBox()
        self.show_combo.addItems(['Channels without a guide', 'All channels'])
        describe(self.show_combo, 'Show')
        row.addWidget(buddy_label('Sh&ow:', self.show_combo))
        row.addWidget(self.show_combo)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText('Search')
        self.filter_edit.setClearButtonEnabled(True)
        describe(self.filter_edit, 'Search the channels')
        row.addWidget(self.filter_edit, 1)
        layout.addLayout(row)
        self.model = _ChannelModel(self)
        self.channel_list = QListView()
        self.channel_list.setModel(self.model)
        self._one_line, self._two_lines = QStyledItemDelegate(self), TwoLineDelegate(self)
        self.channel_list.setUniformItemSizes(True)
        self.channel_list.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        describe(self.channel_list, 'Channels')
        layout.addWidget(self.channel_list, 1)
        self.choose_btn = QPushButton('Manuall&y Select Guide…')
        explain(self.choose_btn, 'Pick the program guide for the selected channel')
        row = QHBoxLayout()
        row.addWidget(self.choose_btn)
        row.addStretch(1)
        layout.addLayout(row)
        self.find_check = QCheckBox('&Find guides for my channels automatically')
        explain(self.find_check, 'Looks for free guides on the internet')
        self.find_check.setChecked(features.host.finds_guides())
        self.online_btn = QPushButton('&Online Guides…')
        explain(self.online_btn, 'See which guides are used, and choose where they may come from')
        self.online_btn.clicked.connect(self._show_online)
        row = QHBoxLayout()
        row.addWidget(self.find_check, 1)
        row.addWidget(self.online_btn)
        layout.addLayout(row)
        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 0)
        describe(self.progress_bar, 'Progress')
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._fill)
        self.filter_edit.textChanged.connect(lambda _text: self._filter_timer.start())
        self.show_combo.currentIndexChanged.connect(lambda _index: self._fill())
        self.channel_list.selectionModel().currentChanged.connect(lambda *_args: self._sync())
        self.channel_list.doubleClicked.connect(lambda _index: self._choose())
        self.choose_btn.clicked.connect(self._choose)
        self.update_btn.clicked.connect(self.update_guide)
        self.another_btn.clicked.connect(self._use_another)
        self.provider_btn.clicked.connect(lambda: self._use_address(''))
        self.find_check.toggled.connect(self._find_toggled)
        # An update may run already, or be started by the main window.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow)
        self._timer.start(POLL_MS)
        self._read(first=True)
        self._follow()

    # What is shown

    def _read(self, first=False):
        asked = self._asked = object()

        def known(state, problem):
            if self._closed or self._asked is not asked:
                return
            if problem:
                self._say(problem)
                return
            self._channels = [GuidedChannel(key, name) for key, name, _station in state.channels]
            self._provided = state.location
            self._names = {key: station for key, _name, station in state.channels if station is not None}
            total, have = len(self._channels), len(self._names)
            announce_label(self.count_label, guide_line(total, have) + '.')
            if total and have == total and self.show_combo.currentIndex() == self.MISSING:
                self.show_combo.setCurrentIndex(self.ALL)
            self._fill()
            if first and state.never_read and total and have < total and self._features.can_find(self._source, state):
                self.update_guide()
            else:
                self._advise()

        self._features.guide_state(self._source, known)

    def _advise(self):
        """What can be done about the channels without a guide."""
        self.from_label.setText(self._features.guide_words(self._source, self._provided))
        self.provider_btn.setVisible(bool(self._features.own_address(self._source)))
        if self._busy:
            return
        if self._problem:
            self._say(self._problem)
        elif len(self._names) == len(self._channels):
            self._say('')
        elif not self.find_check.isChecked():
            self._say('Let TVHplayer find free guides above, or choose one for a channel yourself.')
        elif self._looked:
            self._say('No free guide was found for these channels. Choose one yourself, or use another guide.')
        else:
            self._say('Click Update Now to fetch missing guides. Or use manual matching.')

    def _say(self, text):
        if self.status_label.text() != text:
            announce_label(self.status_label, text)

    def _fill(self):
        current = self._current()
        needle = self.filter_edit.text().strip().casefold()
        missing_only = self.show_combo.currentIndex() == self.MISSING
        shown = [channel for channel in self._channels
                 if not (missing_only and channel.uuid in self._names) and (not needle or needle in channel.name.casefold())]
        self.channel_list.setItemDelegate(self._one_line if missing_only else self._two_lines)
        self.model.show(shown, self._names)
        if shown:
            row = next((row for row, channel in enumerate(shown) if current and channel.uuid == current.uuid), 0)
            self.channel_list.setCurrentIndex(self.model.index(row))
        self._sync()

    def _current(self):
        index = self.channel_list.currentIndex()
        return self.model.channels[index.row()] if index.isValid() else None

    def _sync(self):
        self.choose_btn.setEnabled(self._current() is not None)
        # The search can be turned off while it runs, which ends it.
        for button in (self.update_btn, self.another_btn, self.provider_btn):
            button.setEnabled(not self._busy)

    def _follow(self):
        busy = self._features.guide_updating(self._source)
        doing = self._features.guide_doing(self._source)
        if busy and doing is not None:
            self._say(f'{doing[0]} This can take several minutes.')
        if busy == self._busy:
            return
        self._busy = busy
        self.progress_bar.setVisible(busy)
        if busy:
            self._say('Getting the program guide. This can take several minutes.')
        else:
            self._read()
        self._sync()

    # What can be done

    def _show_online(self):
        self._features.host.show_online_guides(self._source, self)
        # Guides may be used no longer.
        self._follow()
        self._read()

    def update_guide(self):
        def updated(problem):
            if self._closed:
                return
            self._looked = not problem
            self._problem = f'The program guide could not be updated. {problem}' if problem else ''
            self._follow()
            self._read()

        self._problem = ''
        self._features.update_guide(self._source, updated)
        self._follow()

    def _choose(self):
        channel = self._current()
        if channel is None:
            return

        def found(listed, problem):
            if self._closed:
                return
            if listed is None:
                self._say(problem or 'The playlist changed meanwhile.')
                self._read()
                return
            dialog = ChooseStationDialog(self._guide, listed, self)
            dialog.exec()
            dialog.deleteLater()

        self._guide.changed = self._read
        self._guide.find_channel(channel.uuid, found)

    def _use_another(self):
        dialog = AddGuideDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.location:
            self._use_address(dialog.location)
        dialog.deleteLater()

    def _use_address(self, location):
        self._features.set_own_address(self._source, location)
        self.update_guide()

    def _find_toggled(self, on):
        self._features.set_finds(self._source, on)
        self.update_guide()

    def done(self, result):
        self._closed = True
        self._asked = None
        self._guide.changed = None
        self._timer.stop()
        self._filter_timer.stop()
        super().done(result)
