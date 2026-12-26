"""The page in TV Sources of a playlist, account or portal played directly.

What it says comes from the saved lists, so nothing here waits for a provider.
"""

import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QLabel, QSpinBox, QVBoxLayout, QWidget

try:
    from .a11y import announce_label, describe, explain
    from .source_widgets import clear_layout, page_area
    from .core.direct_session import direct_info as source_info
    from .core.playlist import SkippedEntry
    from .core.source_session import Capability
    from .source_content import ContentRows
    from .core.playlist_source import account_state, unique_name
    from .direct_dialogs import PlaylistEditor
    from .guide_dialogs import guide_line
    from .playlist_dialogs import channel_count, show_skipped, skipped_words
    from .playlist_guide import PlaylistGuideDialog
    from .settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from .source_form import fill_updates
    from .source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ChooseStep, ConfirmBar, SubscriptionBadge, WheelGuard, address_words, bring_into_view, button_for, danger_button,
        set_words,
    )
    from .sources_panel import ACCOUNT_COLORS, KIND_WORDS, LanguageChoices, SourceHeader, _BackButton
    from .source_providers import IPTV_TYPES
except ImportError:
    from a11y import announce_label, describe, explain
    from source_widgets import clear_layout, page_area
    from core.direct_session import direct_info as source_info
    from core.playlist import SkippedEntry
    from core.source_session import Capability
    from source_content import ContentRows
    from core.playlist_source import account_state, unique_name
    from direct_dialogs import PlaylistEditor
    from guide_dialogs import guide_line
    from playlist_dialogs import channel_count, show_skipped, skipped_words
    from playlist_guide import PlaylistGuideDialog
    from settings_widgets import SettingRow, SettingsGroup, SlidingStack
    from source_form import fill_updates
    from source_pages import (
        BUSY_COLOR, IDLE_COLOR, OK_COLOR, ChooseStep, ConfirmBar, SubscriptionBadge, WheelGuard, address_words, bring_into_view, button_for, danger_button,
        set_words,
    )
    from sources_panel import ACCOUNT_COLORS, KIND_WORDS, LanguageChoices, SourceHeader, _BackButton
    from source_providers import IPTV_TYPES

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
        # The form for its address, while it is open.
        self.editor = None
        self._wheel = WheelGuard(self)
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
        head.rename_started.connect(lambda: self._say(''))
        head.renamed.connect(self._rename)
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
        danger_button(self.remove_btn)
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

    def state(self, source, in_list=False):
        """``(color, words)`` for the line under a playlist's name. ``in_list`` is short: how many channels, or what is wrong."""
        busy = self._features.updating(source)
        if busy:
            return BUSY_COLOR, busy
        found = self._found.get(source.state_id)
        if found is None:
            return IDLE_COLOR, 'Reading…'
        state, words = self._account(source, found)
        count = channel_count(found['channels']) if found['channels'] else ''
        if state in ACCOUNT_COLORS:
            return ACCOUNT_COLORS[state], words[:1].upper() + words[1:]
        if not count:
            return IDLE_COLOR, 'No channels yet'
        when = _when(source.last_updated)
        return OK_COLOR, count if in_list or not when else f'Updated {when}'

    @staticmethod
    def _account(source, found):
        return account_state(vars(source) if source.account_checked else {'expires': found.get('expires')}, time.time())

    def _show_address(self):
        """The address or account, and that its subscription runs; the top of the page says when that needs attention."""
        self.badge.show_account(self._account(self._opened, self._found.get(self._opened.state_id) or {}))
        set_words(self.address_row, self._address)

    def _sync(self):
        self.states_changed.emit()
        source = self._opened
        if source is None:
            return
        color, words = self.state(source)
        busy = bool(self._features.updating(source))
        self.header.show_state(source.name, IPTV_TYPES.get(source.source_type, 'IPTV'), color, words,
                               can_rename=self.editor is None)
        self.refresh_btn.setVisible(not busy)
        self.stop_btn.setVisible(busy)
        self._show_address()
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
            'No channels yet' if not every else channel_count(every) if shown == every else f'{shown:,} of {channel_count(every)} selected')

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
            text = 'Getting the program guide…'
        elif self._guide_line is None:
            text = 'Reading…'
        else:
            missing, total = self._guide_line
            text = guide_line(total, total - missing)
        self.guide_row.description.setText(text)
        solve = not self._guiding and bool(self._guide_line) and self._guide_line[0] > 0
        self.guide_btn.setText('Find &Guides…' if solve else 'Program &Guide Settings…')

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
        self.header.show_edit(False)
        self.editor = None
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
        title, self._address = address_words(source)
        self.edit_btn = button_for('&Edit…', 'Change its address or login', self.edit)
        self.address_row = SettingRow(title, ' ', self.edit_btn)
        self.address_row.description.setTextFormat(Qt.TextFormat.PlainText)
        self.badge = SubscriptionBadge()
        self.address_row.add_below(self.badge)
        self._show_address()
        self.editor_box = QWidget()
        self._editor_box = QVBoxLayout(self.editor_box)
        self._editor_box.setContentsMargins(16, 14, 16, 14)
        self.editor_box.hide()
        # The form takes the place of the address.
        place = QWidget()
        both = QVBoxLayout(place)
        both.setContentsMargins(0, 0, 0, 0)
        both.addWidget(self.address_row)
        both.addWidget(self.editor_box)
        group.add_row(place)
        self.choose_btn = button_for('Se&lect Channels…', 'Pick which channels you want in your list', self._choose)
        self.channels_row = group.add_row(SettingRow('Channels', ' ', self.choose_btn))
        self.skipped_btn = button_for('&Details…', 'See which channels were left out, and why', self._show_skipped)
        self.skipped_row = group.add_row(SettingRow('Not played', ' ', self.skipped_btn))
        self._group = group
        self.content = None
        if source_info(source).supports(Capability.ON_DEMAND):
            # Whether its movies and its series are shown, and a correction for a group in the wrong part.
            self.content = ContentRows(self._features, source, self)
            for row in self.content.rows():
                group.add_row(row)
            group.set_row_visible(self.content.correct_row, source.source_type == 'm3u')
            self.content.switched.connect(self._switch_content)
            self.content.corrected.connect(lambda problem, source=source: self._updated(source, problem))
            self.content.read()
        self.guide_btn = button_for('Program &Guide Settings…', 'See which channels have no program guide, and choose one for them',
                                    self._guide_settings, 'Program guide settings')
        self.guide_row = group.add_row(SettingRow('Program guide', 'Reading…', self.guide_btn))
        self.languages = LanguageChoices(self._host)
        self.languages.show_source(self._host.playlist_languages(source))
        group.add_row(SettingRow('Languages', '', self.languages))
        self.update_combo = QComboBox()
        fill_updates(self.update_combo, self._host.playlist_updates())
        self.update_combo.setCurrentIndex(max(self.update_combo.findData(source.update_every), 0))
        describe(self.update_combo, 'Update automatically', 'Adds new channels and removes those that are gone')
        self.update_combo.currentIndexChanged.connect(
            lambda _index: self._keep('update_every', self.update_combo.currentData()))
        group.add_row(SettingRow('Update automatically', 'Adds new channels and removes those that are gone', self.update_combo))
        self.streams_input = None
        if source.source_type == 'm3u':
            self.streams_input = QSpinBox()
            self.streams_input.setRange(0, 99)
            self.streams_input.setSpecialValueText('No limit known')
            self.streams_input.setValue(source.max_streams)
            # Not at every digit of a number that is typed.
            self.streams_input.setKeyboardTracking(False)
            explain(self.streams_input, 'How many channels your provider lets you open at once', 'Streams limit')
            self.streams_input.valueChanged.connect(lambda value: self._keep('max_streams', value))
            group.add_row(SettingRow('Streams limit', 'How many your provider allows', self.streams_input))
        elif source.max_streams:
            # An account says so itself.
            group.add_row(SettingRow('Streams limit', str(source.max_streams), None))
        shown = self._host._direct_source() is source
        self.saved_btn = button_for('&Open…', 'Your favorites, and channels that changed or are gone' if shown
                                    else 'Choose this source in the Source menu first', self._show_saved, 'Saved channels')
        # They are matched with the channel selected in the main window.
        self.saved_btn.setEnabled(shown)
        self.saved_row = group.add_row(SettingRow('Saved channels', '', self.saved_btn))
        group.set_row_visible(self.saved_row, OFFERS_SAVED_CHANNELS)
        self._body.addWidget(group)
        self._wheel.guard(group)

    def _show_skipped(self):
        count, named = (self._found.get(self._opened.state_id) or {}).get('skipped', (0, []))
        show_skipped(self.window(), [SkippedEntry(*item) for item in named], count - len(named))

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
                if self.content is not None:
                    self.content.read()
            self._follow()
        except RuntimeError:
            pass

    def _switch_content(self, name, on):
        """Movies or Series was turned on or off: the source is read again, which lists or leaves them out."""
        self._keep(name, on)
        self._refresh()

    def _keep(self, key, value):
        """One of the settings of the page, taken at once."""
        setattr(self._opened, key, value)
        self._host.direct_source_edited(self._opened)

    def _rename(self, name):
        source = self._opened
        if source is None or name in ('', source.name):
            return
        others = [item for item in self._host.direct_sources() if item is not source]
        if unique_name(others, name, source.server) != name:
            self._say(f'Another playlist is already called {name}.')
            return
        self._keep('name', name)
        self._sync()

    # Its address ------------------------------------------------------------

    def edit(self):
        if self.editor is not None:
            return
        self._say('')
        self.editor = PlaylistEditor(self._host, self._opened)
        self.editor.saved.connect(self._edited)
        self.editor.closed.connect(self.close_editor)
        self._editor_box.addWidget(self.editor)
        self._show_editor(True)
        self.editor.form.location_input.setFocus()
        bring_into_view(self.editor_box)

    def _show_editor(self, on):
        self.editor_box.setVisible(on)
        self.address_row.setVisible(not on)
        self._sync()

    def close_editor(self):
        """Leave the fields without keeping what was changed."""
        if self.editor is None:
            return
        self.editor = None
        clear_layout(self._editor_box)
        self._show_editor(False)
        self.edit_btn.setFocus()

    def has_changes(self):
        return self.editor is not None and self.editor.is_changed()

    def _edited(self, new):
        source = self._opened
        self.editor = None
        moved = self._features.save_edit(source, new)
        self._stamps.pop(source.state_id, None)
        self._fill_page()
        if moved and not self._features.updating(source):
            # The main window reads only the one it shows.
            self._refresh()
        self._follow()
        self.edit_btn.setFocus()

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
