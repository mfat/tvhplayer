"""The page in TV Sources of a playlist, account or portal played directly.

What it says comes from the saved lists, so nothing here waits for a provider.
"""

import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

try:
    from .a11y import announce_label, describe
    from .add_source import clear_layout, page_area
    from .core.languages import SUBTITLES_OFF, language_name
    from .core.playlist import SkippedEntry
    from .core.playlist_sync import UPDATE_LABELS, account_state
    from .guide_dialogs import guide_line
    from .playlist_dialogs import channel_count, show_skipped, skipped_words
    from .playlist_guide import PlaylistGuideDialog
    from .settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from .source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ChooseStep, ConfirmBar, address_words, button_for, color_button,
    )
    from .sources_panel import (
        ACCOUNT_COLORS, IPTV_TYPES, KIND_WORDS, SourceHeader, _BackButton,
    )
except ImportError:
    from a11y import announce_label, describe
    from add_source import clear_layout, page_area
    from core.languages import SUBTITLES_OFF, language_name
    from core.playlist import SkippedEntry
    from core.playlist_sync import UPDATE_LABELS, account_state
    from guide_dialogs import guide_line
    from playlist_dialogs import channel_count, show_skipped, skipped_words
    from playlist_guide import PlaylistGuideDialog
    from settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ChooseStep, ConfirmBar, address_words, button_for, color_button,
    )
    from sources_panel import (
        ACCOUNT_COLORS, IPTV_TYPES, KIND_WORDS, SourceHeader, _BackButton,
    )

POLL_MS = 500
# The window for saved channels is not offered for now. All of it still works when this is True.
OFFERS_SAVED_CHANNELS = False


def _when(stamp):
    if not stamp:
        return ''
    day = time.strftime('%Y-%m-%d', time.localtime(stamp))
    clock = time.strftime('%H:%M', time.localtime(stamp))
    return f'today at {clock}' if day == time.strftime('%Y-%m-%d') else f'on {day}'


class DirectSourcePage(QWidget):
    """The page of a source played directly. ``host`` is the main window; ``host.direct`` does the work."""

    # What ``state`` says of a source may be new.
    states_changed = pyqtSignal()
    edited = pyqtSignal()
    removed = pyqtSignal(str)

    def __init__(self, host, close, parent=None):
        super().__init__(parent)
        self._host, self._close = host, close
        self._features = host.direct
        # {state id: what its saved list says}, and when the list read for it was new.
        self._found, self._stamps = {}, {}
        self._opened = None
        # (channels without a guide, all) of the source shown, the last question for it, and whether it is being updated.
        self._guide_line, self._guide_asked, self._guiding = None, None, False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # The page, and in its place the choice of channels.
        self.stack = SlidingStack()
        layout.addWidget(self.stack)
        self._page = self._make_page()
        self.stack.addWidget(self._page)
        self._step_view = QWidget()
        view = QVBoxLayout(self._step_view)
        view.setContentsMargins(0, 0, 4, 0)
        view.setSpacing(14)
        self.back_btn = _BackButton(self._close_step)
        view.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._step_box = QVBoxLayout()
        view.addLayout(self._step_box, 1)
        self.stack.addWidget(self._step_view)
        self.step = None
        # The list being read to choose from, or the choice being saved.
        self._choosing = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow)
        self._features.guide_ended.connect(self._guide_ended)

    def _make_page(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)
        head = self.header = SourceHeader(getattr(self._host, 'icons_dir', ''))
        self.page_title, self.type_label, self.state_label = head.title, head.type_label, head.state_label
        self.refresh_btn = button_for('&Refresh', 'Get the latest channels from your provider', self._refresh)
        self.stop_btn = button_for('S&top', 'Stop the update', lambda: self._features.stop_update(self._opened))
        head.add_buttons(self.refresh_btn, self.stop_btn)
        layout.addWidget(head)
        self.page_status = QLabel('')
        self.page_status.setWordWrap(True)
        layout.addWidget(self.page_status)
        self._body = QVBoxLayout()
        self._body.setSpacing(14)
        layout.addLayout(self._body)
        layout.addStretch(1)
        self.remove_btn = button_for('Re&move Source', 'Remove this source from TVHplayer', self.ask_remove)
        color_button(self.remove_btn)
        layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.confirm = ConfirmBar(self.remove_btn)
        self.confirm.confirmed.connect(self._remove)
        layout.addWidget(self.confirm)
        return page_area(body)

    # What is shown ----------------------------------------------------------

    def start(self):
        """The window is open: read what the saved lists say, and follow updates."""
        self._timer.start(POLL_MS)
        self.read_all()

    _closed = False

    def stop(self):
        if not self._closed:
            self._features.guide_ended.disconnect(self._guide_ended)
        self._closed = True
        self._choosing = None
        self._timer.stop()

    def read_all(self):
        for source in self._host.direct_sources():
            self._read(source)

    def _read(self, source):
        self._stamps[source.state_id] = source.last_updated
        self._features.summary(source, lambda found, state_id=source.state_id: self._known(state_id, found))

    def _known(self, state_id, found):
        try:
            self._found[state_id] = found
            self._sync()
            if self._opened is not None and self._opened.state_id == state_id:
                # Another list has other channels.
                self._read_guide()
        except RuntimeError:
            # The window was closed meanwhile.
            pass

    def state(self, source):
        """``(color, words)`` for the line under a playlist's name."""
        busy = self._features.updating(source)
        if busy:
            return BUSY_COLOR, busy
        found = self._found.get(source.state_id)
        if found is None:
            return IDLE_COLOR, 'Reading…'
        account = vars(source) if source.account_checked else {'expires': found.get('expires')}
        state, words = account_state(account, time.time())
        count = channel_count(found['channels']) if found['channels'] else ''
        if state in ACCOUNT_COLORS:
            words = words[:1].upper() + words[1:]
            return ACCOUNT_COLORS[state], f'{count}. {words}' if count else words
        if not count:
            return IDLE_COLOR, 'No channels yet'
        when = _when(source.last_updated)
        return OK_COLOR, f'{count}, updated {when}' if when else count

    def _sync(self):
        self.states_changed.emit()
        source = self._opened
        if source is None:
            return
        color, words = self.state(source)
        busy = bool(self._features.updating(source))
        self.header.show_state(source.name, IPTV_TYPES.get(source.source_type, 'IPTV'), color, words)
        self.refresh_btn.setVisible(not busy)
        self.stop_btn.setVisible(busy)
        guiding = self._features.guide_updating(source)
        self._guiding = guiding
        self._show_guide_line()
        found = self._found.get(source.state_id) or {}
        shown, every = found.get('channels', 0), found.get('all', 0)
        skipped = found.get('skipped', (0, []))[0]
        self._group.set_row_visible(self.skipped_row, bool(skipped))
        self.skipped_row.description.setText(skipped_words(skipped))
        self.choose_btn.setEnabled(bool(every) and not busy and self._choosing is None)
        self.channels_row.description.setText(
            'No channels yet' if not every else f'All {every:,}' if shown == every else f'{shown:,} of {every:,} selected')

    def _guide_ended(self, state_id):
        if not self._closed and self._opened is not None and self._opened.state_id == state_id:
            self._read_guide()

    def _read_guide(self):
        """Count the channels without a guide, for the line that says so."""
        source, asked = self._opened, object()
        self._guide_asked = asked

        def known(state, problem):
            if self._closed or self._guide_asked is not asked:
                return
            self._guide_line = None if problem else state.line()
            self._show_guide_line()

        self._features.guide_state(source, known)

    def _show_guide_line(self):
        if self._guiding:
            text = 'Getting the TV guide…'
        elif self._guide_line is None:
            text = 'Reading…'
        else:
            missing, total = self._guide_line
            text = guide_line(total, total - missing)
        self.guide_row.description.setText(text)
        solve = not self._guiding and bool(self._guide_line) and self._guide_line[0] > 0
        self.guide_btn.setText('Find &Guides…' if solve else 'TV &Guide Settings…')

    def _guide_settings(self):
        source = self._opened
        dialog = PlaylistGuideDialog(self._features, source, self.window())
        dialog.exec()
        dialog.deleteLater()
        if self._opened is source:
            self._read_guide()

    def _follow(self):
        """An update ended, started or got further; the main window can start one too."""
        for source in self._host.direct_sources():
            # One can also have ended since the last look.
            if not self._features.updating(source) and self._stamps.get(source.state_id) != source.last_updated:
                self._read(source)
        self._sync()

    def _say(self, text):
        self.page_status.setVisible(bool(text))
        announce_label(self.page_status, text)

    def show_source(self, source):
        """Show the page of ``source``."""
        if source is self._opened:
            return
        self._opened = source
        self._guide_line, self._guide_asked, self._guiding = None, None, False
        self._choosing = None
        self._drop_step()
        self.stack.setCurrentWidget(self._page)
        self._say('')
        self.confirm.dismiss()
        clear_layout(self._body)
        if source is None:
            return
        self.header.set_icon('playlist', KIND_WORDS['playlist'])
        self._fill_page()
        self._read_guide()
        self._sync()

    def _fill_page(self):
        source = self._opened
        clear_layout(self._body)
        group = SettingsGroup('')
        title, words = address_words(source)
        edit = QPushButton('&Edit…')
        edit.setAutoDefault(False)
        describe(edit, f'Edit {source.name}', 'Change its name, address, account, updates or TV guide.')
        edit.clicked.connect(self._edit)
        group.add_row(SettingRow(title, words, edit))
        self.choose_btn = button_for('Se&lect Channels…', 'Pick which channels you want in your list', self._choose)
        self.channels_row = group.add_row(SettingRow('Channels', ' ', self.choose_btn))
        every = source.update_every or self._host.playlist_updates()
        label = next((label for value, label, _words in UPDATE_LABELS if value == every), 'Never')
        group.add_row(SettingRow('Updated automatically', label, None))
        self.skipped_btn = button_for('&Details…', 'See which channels were left out, and why', self._show_skipped)
        self.skipped_row = group.add_row(SettingRow('Not played', ' ', self.skipped_btn))
        self._group = group
        self.guide_btn = button_for('TV &Guide Settings…', 'See which channels have no TV guide, and choose one for them',
                                    self._guide_settings, 'TV guide settings')
        self.guide_row = group.add_row(SettingRow('TV guide', 'Reading…', self.guide_btn))
        if source.max_streams:
            group.add_row(SettingRow('Streams at a time', str(source.max_streams), None))
        self.languages_btn = button_for('A&udio/Subtitle settings', 'Set preferred language for audio/subtitle for all its channels',
                                        self._choose_languages)
        self.languages_row = group.add_row(SettingRow('Languages', self._languages_words(source), self.languages_btn))
        shown = self._host._direct_source() is source
        self.saved_btn = button_for('&Open…', 'Your favorites, and channels that changed or are gone' if shown
                                    else 'Choose this source in the Source menu first', self._show_saved, 'Saved channels')
        # They are matched with the channel selected in the main window.
        self.saved_btn.setEnabled(shown)
        self.saved_row = group.add_row(SettingRow('Saved channels', '', self.saved_btn))
        group.set_row_visible(self.saved_row, OFFERS_SAVED_CHANNELS)
        self._body.addWidget(group)

    def _languages_words(self, source):
        chosen = self._host.playlist_languages(source)
        words = []
        for key, kind in (('audio_language', 'sound'), ('subtitle_language', 'subtitles')):
            code = chosen.get(key)
            if code is not None:
                name = 'off' if code == SUBTITLES_OFF else language_name(code) or 'automatic'
                words.append(f'{kind}: {name}')
        return ', '.join(words)[:1].upper() + ', '.join(words)[1:] if words else 'As in Settings'

    def _show_skipped(self):
        count, named = (self._found.get(self._opened.state_id) or {}).get('skipped', (0, []))
        show_skipped(self.window(), [SkippedEntry(*item) for item in named], count - len(named))

    def _choose_languages(self):
        source = self._opened
        self._host.show_server_languages(self._host.playlist_languages(source))
        self.languages_row.description.setText(self._languages_words(source))

    # What can be done -------------------------------------------------------

    def _refresh(self):
        source = self._opened
        self._say('')
        self._features.update_source(source, lambda problem: self._updated(source, problem))
        self._sync()

    def _updated(self, source, problem):
        try:
            if self._opened is source:
                self._say(problem)
            self._follow()
        except RuntimeError:
            pass

    def _edit(self):
        source = self._opened
        if self._features.show_settings(source, self.window()):
            self._stamps.pop(source.state_id, None)
            self._fill_page()
            self._follow()
            self.edited.emit()

    # Which channels are listed ----------------------------------------------

    def _choose(self):
        source, asked = self._opened, object()
        self._choosing = asked
        self._say('Reading the channels…')
        self._sync()

        def read(listed, problem):
            if self._choosing is not asked:
                # Another source was selected, or the window is closed.
                return
            self._choosing = None
            self._say(problem)
            if listed and not problem:
                self._show_step(source, listed)
            self._sync()

        self._features.list_channels(source, read)

    def _show_step(self, source, listed):
        step = self.step = ChooseStep(listed, source, chosen={channel.key for channel in listed if not channel.hidden})
        step.answered.connect(lambda save: self._answered(source, listed, step, save))
        self._step_box.addWidget(step)
        self.back_btn.set_place(source.name)
        self.stack.slide_to(self._step_view)
        step.chooser.search_input.setFocus()

    def _answered(self, source, listed, step, save):
        if step is not self.step:
            return
        kept = step.chooser.chosen_keys() if save else None
        self._close_step()
        if kept is None:
            return
        asked = self._choosing = object()

        def saved(problem):
            if self._closed:
                return
            if self._choosing is asked:
                self._choosing = None
                self._say(problem)
            self._read(source)

        self._sync()
        self._features.choose_channels(source, listed, kept, saved)

    def _close_step(self):
        self.stack.slide_to(self._page, back=True)
        self._drop_step()
        self.choose_btn.setFocus()

    def _drop_step(self):
        self.step = None
        clear_layout(self._step_box)

    def take_focus(self):
        (self.stop_btn if self.refresh_btn.isHidden() else self.refresh_btn).setFocus()

    def _show_saved(self):
        # It works beside the main window, whose selected channel can replace one that is gone.
        self._close()
        self._features.show_saved()

    def ask_remove(self):
        source = self._opened
        text = f'Remove {source.name} from TVHplayer? A playlist file is kept.'
        if self._features.recordings.pending(source.state_id):
            text += ' Its planned recordings are cancelled. What was recorded is kept.'
        self.confirm.ask(text)

    def _remove(self):
        source = self._opened
        self._opened = None
        self._host.remove_direct_source(source)
        self.removed.emit(source.name)
