"""On a source's page: whether its movies and its series are shown, and a correction for a group of a playlist
that was sorted into the wrong part."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

try:
    from .a11y import describe, explain
    from .playlist_dialogs import counted
    from .settings_widgets import SettingRow, ToggleSwitch
except ImportError:
    from a11y import describe, explain
    from playlist_dialogs import counted
    from settings_widgets import SettingRow, ToggleSwitch

# What a group can be treated as: the words, and what is kept. None is what the playlist says itself.
KINDS = (('Automatic', None), ('Channels', 'live'), ('Movies', 'movie'), ('Series', 'episode'))
NOT_SHOWN = 'Not shown'


def affected_words(found, to):
    """What applying a correction does, for the line over Apply."""
    parts = [counted(number, one, many) for number, one, many in (
        (found.channels, 'channel', 'channels'), (found.movies, 'movie', 'movies'), (found.shows, 'show', 'shows'),
        (found.episodes, 'episode', 'episodes')) if number]
    what = ', '.join(parts[:-1]) + (' and ' if len(parts) > 1 else '') + parts[-1] if parts else 'Nothing'
    verb = 'is' if len(parts) == 1 and parts[0].startswith('1 ') else 'are'
    return f'{what} {verb} sorted as the playlist says' if to is None else f'{what} will be listed under {to}'


def choice_words(found):
    """What of the user's own is among them and will wait for a new choice, or ''."""
    parts = [counted(number, one, many) for number, one, many in (
        (found.favorites, 'favorite', 'favorites'), (found.recordings, 'planned recording', 'planned recordings')) if number]
    if not parts:
        return ''
    return ' and '.join(parts) + (' is' if len(parts) == 1 and parts[0].startswith('1 ') else ' are') + \
        ' among them and will wait for you to choose a channel again'


class ContentRows(QWidget):
    """Rows for a ``SettingsGroup``: Movies, Series, and for a playlist Correct a group.

    ``features`` is the window's ``DirectFeatures``; it reads the saved list and reads the source again.
    """

    # A switch was turned: its name ('movies' or 'series') and whether it is on.
    switched = pyqtSignal(str, bool)
    # A correction was applied; what went wrong, or ''.
    corrected = pyqtSignal(str)

    def __init__(self, features, source, parent=None):
        super().__init__(parent)
        self._features, self._source = features, source
        self._content = None
        self._previewed = 0
        self.movies_switch, self.series_switch = ToggleSwitch('Movies'), ToggleSwitch('Series')
        self.movies_row = SettingRow('Movies', ' ', self.movies_switch)
        self.series_row = SettingRow('Series', ' ', self.series_switch)
        for name, switch in (('movies', self.movies_switch), ('series', self.series_switch)):
            switch.setChecked(getattr(source, name))
            switch.toggled.connect(lambda on, name=name: self.switched.emit(name, on))
        explain(self.movies_switch, 'Show the movies of this source', 'Movies')
        explain(self.series_switch, 'Show the series of this source', 'Series')
        # A playlist only: an account says itself what is a movie.
        self.group_combo, self.kind_combo = QComboBox(), QComboBox()
        describe(self.group_combo, 'Group', 'The group to correct')
        describe(self.kind_combo, 'Treat as', 'What the entries of the group are')
        for words, _kind in KINDS:
            self.kind_combo.addItem(words)
        controls = QWidget()
        line = QHBoxLayout(controls)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        line.addWidget(self.group_combo)
        line.addWidget(QLabel('Treat as:'))
        line.addWidget(self.kind_combo)
        self.correct_row = SettingRow('Correct a group', 'For a group that was sorted into the wrong part', controls)
        self.preview = QFrame()
        self.preview.setFrameShape(QFrame.Shape.StyledPanel)
        box = QHBoxLayout(self.preview)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(16)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.change_label = QLabel('')
        bold = self.change_label.font()
        bold.setBold(True)
        self.change_label.setFont(bold)
        self.change_label.setWordWrap(True)
        self.titles_label = QLabel('')
        self.titles_label.setWordWrap(True)
        self.titles_label.setTextFormat(Qt.TextFormat.PlainText)
        self.titles_label.setEnabled(False)
        self.own_label = QLabel('')
        self.own_label.setWordWrap(True)
        for label in (self.change_label, self.titles_label, self.own_label):
            words.addWidget(label)
        box.addLayout(words, 1)
        self.cancel_btn = QPushButton('Cancel')
        self.apply_btn = QPushButton('Apply')
        self.apply_btn.setProperty('primary', True)
        explain(self.cancel_btn, 'Leave the group as it is')
        explain(self.apply_btn, 'Read the playlist again with this correction')
        for button in (self.cancel_btn, self.apply_btn):
            button.setAutoDefault(False)
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.preview.hide()
        self.correct_row.add_below(self.preview)
        self.group_combo.activated.connect(lambda _row: self._group_chosen())
        self.kind_combo.activated.connect(lambda _row: self._look())
        self.cancel_btn.clicked.connect(self._group_chosen)
        self.apply_btn.clicked.connect(self._apply)
        self.correct_row.setVisible(source.source_type == 'm3u')

    def rows(self):
        return self.movies_row, self.series_row, self.correct_row

    def read(self):
        """Read what the saved list has, off this thread."""
        self._features.content(self._source, self._show)

    def _show(self, content):
        try:
            self._content = content
            media = content['media'] if content else None
            for row, switch, section, one, many in (
                    (self.movies_row, self.movies_switch, media.movies if media else None, 'movie', 'movies'),
                    (self.series_row, self.series_switch, media.series if media else None, 'series', 'series')):
                if not switch.isChecked():
                    words = NOT_SHOWN
                elif section is None or not section.shown:
                    words = f'No {many} yet'
                elif many == 'series' and not section.lazy and section.items:
                    words = f"{section.items:,} series · {counted(section.playable, 'episode', 'episodes')}"
                elif many == 'series' and not section.lazy:
                    words = counted(section.playable, 'episode', 'episodes')
                else:
                    words = f'{section.items:,} {many}' if section.items != 1 else f'1 {one}'
                row.description.setText(words)
                row.description.show()
            groups = content['groups'] if content else []
            chosen = self.group_combo.currentText()
            self.group_combo.blockSignals(True)
            self.group_combo.clear()
            self.group_combo.addItems(groups)
            if chosen in groups:
                self.group_combo.setCurrentText(chosen)
            self.group_combo.blockSignals(False)
            self.group_combo.setEnabled(bool(groups))
            self.kind_combo.setEnabled(bool(groups))
            self._group_chosen()
        except RuntimeError:
            # The page was closed meanwhile.
            pass

    def _group_chosen(self):
        """Show what the group is treated as now, and no change."""
        rules = self._content['rules'] if self._content else {}
        kind = rules.get(self.group_combo.currentText())
        self.kind_combo.setCurrentIndex(next(number for number, (_words, key) in enumerate(KINDS) if key == kind))
        self._previewed += 1
        self.preview.hide()

    def _look(self):
        """Another kind was chosen: say what applying it would do."""
        group = self.group_combo.currentText()
        words, kind = KINDS[self.kind_combo.currentIndex()]
        now = (self._content['rules'] if self._content else {}).get(group)
        self._previewed += 1
        asked = self._previewed
        if not group or kind == now:
            self.preview.hide()
            return

        def found(result, problem):
            try:
                if asked != self._previewed:
                    return
                if result is None:
                    self.change_label.setText(problem or 'The playlist has to be read again first.')
                    self.titles_label.setText('')
                    self.own_label.setText('')
                    self.apply_btn.setEnabled(False)
                else:
                    self.change_label.setText(affected_words(result, None if kind is None else words))
                    more = result.channels + result.movies + result.shows + result.episodes - len(result.titles)
                    self.titles_label.setText(', '.join(result.titles) + (f' and {more:,} more' if more > 0 else ''))
                    self.own_label.setText(choice_words(result) if kind != 'live' else '')
                    self.apply_btn.setEnabled(result.any)
                self.titles_label.setVisible(bool(self.titles_label.text()))
                self.own_label.setVisible(bool(self.own_label.text()))
                self.preview.show()
            except RuntimeError:
                pass

        self._features.group_preview(self._source, group, found)

    def _apply(self):
        group, (_words, kind) = self.group_combo.currentText(), KINDS[self.kind_combo.currentIndex()]
        self.preview.hide()
        self._features.correct_group(self._source, group, kind, lambda problem: self._applied(problem))

    def _applied(self, problem):
        try:
            self.corrected.emit(problem)
            self.read()
        except RuntimeError:
            pass
