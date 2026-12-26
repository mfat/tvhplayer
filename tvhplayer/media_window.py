"""What ties the Movies and Series views to the main window: which of them the selected source has,
playing from them, the offer of the next episode, opening a title in another program, and a refresh
that would lose a whole part.
"""

import dataclasses
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
)

try:
    from .calls import ServerCall
    from .core import external_player
    from .core.artwork import ArtCache, ArtLoader
    from .core.iptv_catalog import SectionLost
    from .core.media_catalog import NEVER, READY, STALE
    from .core.source_session import Capability
    from .a11y import explain
    from .media_view import episode_place, joined, length_text
    from .sidebar import MEDIA_VIEWS, VIEW_CHANNELS
except ImportError:
    from calls import ServerCall
    from core import external_player
    from core.artwork import ArtCache, ArtLoader
    from core.iptv_catalog import SectionLost
    from core.media_catalog import NEVER, READY, STALE
    from core.source_session import Capability
    from a11y import explain
    from media_view import episode_place, joined, length_text
    from sidebar import MEDIA_VIEWS, VIEW_CHANNELS

CHOOSE_PLAYER = "Choose a Player"


class NextEpisodeCard(QFrame):
    """Over the picture, once an episode has ended: the one that follows, to play or to dismiss. Nothing starts by itself."""

    def __init__(self, host):
        super().__init__(host.player_container)
        self.setObjectName('nextEpisode')
        self.setStyleSheet('#nextEpisode { background: #1d1f20; border-radius: 10px; } '
                           '#nextEpisode QLabel { color: #ededed; } #nextEpisode QLabel[soft="true"] { color: #a9adb1; }')
        self.setAccessibleName('Next episode')
        self._item = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(2)
        head = QLabel('Next episode')
        head.setProperty('soft', True)
        self.title = QLabel()
        bold = self.title.font()
        bold.setBold(True)
        if bold.pointSizeF() > 0:
            bold.setPointSizeF(bold.pointSizeF() * 1.2)
        self.title.setFont(bold)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.line = QLabel()
        self.line.setProperty('soft', True)
        self.line.setTextFormat(Qt.TextFormat.PlainText)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 10, 0, 0)
        buttons.setSpacing(8)
        self.play_btn = QPushButton('Play next episode')
        self.play_btn.setProperty('primary', True)
        self.dismiss_btn = QPushButton('Dismiss')
        self.dismiss_btn.clicked.connect(self.hide)
        explain(self.play_btn, 'Start the next episode now')
        explain(self.dismiss_btn, 'Close this and play nothing')
        buttons.addWidget(self.play_btn)
        buttons.addWidget(self.dismiss_btn)
        buttons.addStretch(1)
        for widget in (head, self.title, self.line):
            layout.addWidget(widget)
        layout.addLayout(buttons)
        self.setFixedWidth(350)
        self.hide()
        host.player_container.installEventFilter(self)

    def offer(self, item, show_name=''):
        self._item = item
        self.title.setText(item.title or item.name)
        self.line.setText(joined(show_name, episode_place(item), length_text(item.runtime)))
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self.play_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def item(self):
        return self._item

    def place(self):
        room = self.parentWidget().rect()
        self.move(max(room.right() - self.width() - 26, 0), max(room.bottom() - self.height() - 26, 0))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self.place()
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)


class LossDialog(QDialog):
    """A refresh would remove a whole part of a source. The saved list was kept; the user says whether to replace it."""

    def __init__(self, lost, parent=None):
        super().__init__(parent)
        missing = [name for name, was, now in zip(('Channels', 'Movies', 'Series'), lost.before, lost.after) if was and not now]
        if lost.what:
            title = 'Movies are missing' if 'movie' in lost.what else 'Series are missing'
        else:
            title = (' and '.join(missing).capitalize() if missing else 'A part') + ' are missing'
        self.setWindowTitle(title)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        words = QLabel(str(lost))
        words.setWordWrap(True)
        words.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(words)
        if not lost.what:
            table = QGridLayout()
            table.setHorizontalSpacing(24)
            table.setVerticalSpacing(6)
            for column, head in enumerate(('Saved before', 'Playlist now'), 1):
                label = QLabel(head)
                label.setEnabled(False)
                table.addWidget(label, 0, column, Qt.AlignmentFlag.AlignRight)
            for row, (name, was, now) in enumerate(zip(('Channels', 'Movies', 'Episodes'), lost.before, lost.after), 1):
                table.addWidget(QLabel(name), row, 0)
                for column, number in ((1, was), (2, now)):
                    cell = QLabel(f'{number:,}')
                    if column == 2 and was and not now:
                        font = cell.font()
                        font.setBold(True)
                        cell.setFont(font)
                    table.addWidget(cell, row, column, Qt.AlignmentFlag.AlignRight)
            table.setColumnStretch(0, 1)
            layout.addLayout(table)
        buttons = QDialogButtonBox()
        self.replace_btn = buttons.addButton('Replace Anyway', QDialogButtonBox.ButtonRole.DestructiveRole)
        self.keep_btn = buttons.addButton('Keep Saved List', QDialogButtonBox.ButtonRole.RejectRole)
        self.keep_btn.setDefault(True)
        self.keep_btn.setProperty('primary', True)
        explain(self.replace_btn, 'Save the new list, without what is missing')
        explain(self.keep_btn, 'Leave the saved list as it is')
        self.replace_btn.clicked.connect(self.accept)
        self.keep_btn.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self.setMinimumWidth(460)


class MediaWindow(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._art = None
        self._loss = None
        self._correcting = None
        self.card = None
        for pane in host.media_panes.values():
            pane.play.connect(self.play)
            pane.external.connect(self.open_elsewhere)
            pane.refresh_wanted.connect(lambda: host.fetch_channels(keep_place=True))
        host.media.finished.connect(self._finished)
        host.media.changed.connect(self.progress_changed)

    # ---- which views the selected source has

    @staticmethod
    def _has(section):
        """Whether a section gets a view: it has something, or can be read to find out."""
        return section is not None and section.state in (READY, NEVER, STALE)

    def source_loaded(self, fetch, reload):
        """A list of the source ``fetch`` was shown. ``reload`` is whether the same source was shown before."""
        host = self.host
        saved = host.sources.find(fetch.key)
        catalog = host._catalog
        has = catalog is not None and saved is not None and saved.info.supports(Capability.ON_DEMAND)
        summary = catalog.media if has else None
        available = self._apply(saved, summary)
        host.start.read_continued()
        if not reload:
            wanted = (host.config.get('media_views') or {}).get(fetch.key)
            if wanted in available:
                host.show_view(wanted)
            elif available and not host._channels:
                # Nothing to show under Channels: the first part that has something.
                host.show_view(available[0])
        elif getattr(fetch, 'refreshed', False) and getattr(saved.entry, 'source_type', '') == 'xc':
            # An account lists these apart from its channels: read them again as well.
            for view in available:
                host.media_panes[view].refresh()

    def source_cleared(self):
        self._apply(None, None)
        self.host.start.read_continued()

    def _apply(self, saved, summary):
        host, available = self.host, []
        for view, pane in host.media_panes.items():
            section = summary.section(pane.section) if summary is not None else None
            on = self._has(section)
            host.view_rail.set_available(view, on)
            pane.set_source(saved if on else None, summary if on else None)
            if on:
                available.append(view)
            elif host._view == view:
                host.show_view(VIEW_CHANNELS)
        # A source without channels has no program guide to open.
        only_media = bool(available) and summary is not None and summary.any and not host._channels
        host.guide_btn.setVisible(not only_media)
        if self.card is not None and saved is None:
            self.card.hide()
        return available

    def summary_changed(self, key, summary):
        """A view read its section from the provider: the list the window shows has it too."""
        host = self.host
        if key != host._channels_server or host._catalog is None:
            return
        host._catalog = dataclasses.replace(host._catalog, media=summary)
        self._apply(host.sources.find(key), summary)

    def view_shown(self, view):
        """Remember, for a source with movies or series, which of its parts was looked at last."""
        host = self.host
        key = host._channels_server
        if key is None or host._catalog is None or not (view == VIEW_CHANNELS or view in MEDIA_VIEWS):
            return
        if not any(not host.view_rail.buttons[name].isHidden() for name in MEDIA_VIEWS):
            return
        kept = host.config.setdefault('media_views', {})
        if kept.get(key) != view:
            kept[key] = view
            host.save_config()

    # ---- playing

    def play(self, item, start):
        if self.card is not None:
            self.card.hide()
        self.host.play_media(self.host._channels_server, item, start)

    def _finished(self, item, offer):
        """An episode ran to its end: offer the one that certainly follows."""
        host = self.host
        saved = host.sources.find(host.media.last_key) if host.media.last_key else None
        if not offer or saved is None:
            return
        source = saved.apart()

        def ask(_backend):
            session = source.open()
            try:
                following = session.media_next(item)
                show = session.media_item(item.section, item.show) if following is not None and item.show else None
                return following, show.name if show is not None else ''
            finally:
                session.close()

        job = ServerCall(None, ask, host)
        host._server_calls.add(job)

        def answered(result, error):
            host._server_calls.discard(job)
            job.deleteLater()
            # Something else was started meanwhile, or nothing follows for certain.
            if error is not None or result[0] is None or host._closing or host._playback_active or host._awaiting_playback:
                return
            following, show = result
            if self.card is None:
                self.card = NextEpisodeCard(host)
                self.card.play_btn.clicked.connect(lambda: self._play_next(saved.key))
            self.card.offer(following, show)

        job.done.connect(answered)
        job.start()

    def _play_next(self, key):
        item = self.card.item
        self.card.hide()
        if item is not None:
            self.host.play_media(key, item, 0.0)

    def progress_changed(self):
        """A place was written down: once it is on disk, the lists and the start screen show it."""
        host = self.host
        if host._closing:
            return

        def shown(_result=None, _error=None):
            for pane in host.media_panes.values():
                pane.progress_changed()
            host.start.read_continued()

        host.direct.workers.in_turn(lambda: None, shown)

    # ---- another program

    def open_elsewhere(self, item):
        """Open a movie or an episode in the program the user chose, or the first one found."""
        host = self.host
        key = host._channels_server
        saved = host.sources.find(key) if key is not None else None
        if saved is None:
            return
        source = saved.entry
        if getattr(source, 'max_streams', 0):
            used = host.direct.recordings.recording_count(source.state_id) + host.split.playing_from(key)
            if used >= source.max_streams:
                # The other program would be refused by the provider, or take the stream that plays here.
                host.statusbar.showMessage("The provider allows no more streams at once. Stop what plays here first.")
                return
        player = host.config.get('external_player') or next(iter(external_player.find_players()), '')
        if not player or not Path(player).exists():
            player = self.choose_player()
            if not player:
                return
        host.statusbar.showMessage(f"Opening {item.name}…")
        apart = saved.apart()

        def ask(_backend):
            session = apart.open()
            try:
                return session.resolve_media(item)
            finally:
                session.close()

        job = ServerCall(None, ask, host)
        host._server_calls.add(job)

        def answered(stream, error):
            host._server_calls.discard(job)
            job.deleteLater()
            if host._closing:
                return
            if error is not None:
                host.statusbar.showMessage(f"{item.name} could not be opened: {error}")
                return
            try:
                external_player.launch(player, stream.url, stream.headers, item.name)
            except OSError:
                host.statusbar.showMessage(external_player.NOT_STARTED)
                return
            host.statusbar.showMessage(f"{item.name} was opened in {Path(player).stem}.")

        job.done.connect(answered)
        job.start()

    def player_words(self):
        """Which program a title is opened in, for Settings: its name, never where it is."""
        chosen = self.host.config.get('external_player')
        if chosen and Path(chosen).exists():
            return Path(chosen).stem
        found = next(iter(external_player.find_players()), '')
        return f'{Path(found).stem}, found on this computer' if found else 'None chosen yet'

    def choose_player(self):
        """Ask which program to use and remember it. '' when the user gave up."""
        host = self.host
        path, _kind = QFileDialog.getOpenFileName(host, CHOOSE_PLAYER)
        if path:
            host.config['external_player'] = path
            host.save_config()
        return path

    # ---- one entry in the wrong part

    def can_correct(self):
        """Whether the selected source is a playlist, whose entries the user can move between its parts."""
        host = self.host
        source = host._direct_source()
        saved = host.sources.find(host._channels_server) if host._channels_server is not None else None
        return (source is not None and source.source_type == 'm3u' and saved is not None
                and saved.info.supports(Capability.ON_DEMAND))

    def treat_as(self, name, key, section, kind):
        """After asking: treat one entry of the playlist as a channel ('live'), a movie or an episode."""
        host, source = self.host, self.host._direct_source()
        if source is None:
            return
        words = {'live': 'a channel', 'movie': 'a movie', 'episode': 'an episode of a series'}[kind]
        box = QMessageBox(host)
        box.setWindowTitle('Correct an Entry')
        box.setText(f'Treat {name} as {words}?')
        box.setInformativeText('The playlist is read again, and it stays so when the playlist is updated.')
        yes = box.addButton('Treat as ' + words.split(' ', 1)[1].split(' of ')[0].capitalize(), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def answered(button):
            if button is not yes:
                return
            host.statusbar.showMessage(f'Reading {source.name} again…')
            host.direct.correct_entry(source, key, section, kind,
                                      lambda problem: problem and host.statusbar.showMessage(problem))

        box.buttonClicked.connect(answered)
        self._correcting = box
        box.open()

    # ---- a refresh that would lose a part

    def refresh_failed(self, fetch):
        """Whether the failure of ``fetch`` was shown here: a refresh that would empty a part asks the user."""
        lost = getattr(fetch, 'problem', None)
        if not isinstance(lost, SectionLost):
            return False
        source = self.host._direct_source()
        if source is None or self._loss is not None:
            return False
        self.confirm_loss(lost, lambda: (self.host.direct.agree(source, accept=lost.revision),
                                         self.host.fetch_channels(keep_place=True)))
        return True

    def confirm_loss(self, lost, replace):
        """Ask whether the saved list is replaced although a part becomes empty; ``replace()`` when it is."""
        self._loss = dialog = LossDialog(lost, self.host)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def closed(result):
            self._loss = None
            if result == QDialog.DialogCode.Accepted:
                replace()
            else:
                self.host.statusbar.showMessage("The saved list was kept.")

        dialog.finished.connect(closed)
        dialog.open()
        return dialog

    # ---- posters

    def art_loader(self):
        if self._art is None and not self.host._closing:
            self._art = ArtLoader(ArtCache(Path(self.host.config_dir) / 'iptv-art'))
        return self._art

    def shutdown(self):
        for pane in self.host.media_panes.values():
            pane.shutdown()
        if self.card is not None:
            self.card.hide()
        if self._art is not None:
            self._art.close()
            self._art = None
