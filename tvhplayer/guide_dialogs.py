"""TV guides for servers on this computer: which channels have one, choosing one, and the guides in use.

The work is done by ``core.guide_feeds`` and ``core.guide_update`` on worker
threads; these windows show it in plain words.
"""

from __future__ import annotations

import os
import time

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStyledItemDelegate,
    QVBoxLayout,
)

try:
    from .a11y import announce_label, buddy_label, describe, explain, set_item_access
    from .core.errors import TvhError
    from .core.guide_feeds import UPDATE_HOURS, GuideError, build_index, guide_name, is_web_address
    from .core.guide_match import Choice, assign, channel_country, clean_name, id_country
    from .core.guide_update import server_channels
    from .core.guide_process import run_guide_update
    from .core.playlist_sync import error_message
    from .core.tvh_admin import TvhAdmin
    from .playlist_dialogs import _Task
    from .two_line_list import STATUS_ROLE, TwoLineDelegate
except ImportError:
    from a11y import announce_label, buddy_label, describe, explain, set_item_access
    from core.errors import TvhError
    from core.guide_feeds import UPDATE_HOURS, GuideError, build_index, guide_name, is_web_address
    from core.guide_match import Choice, assign, channel_country, clean_name, id_country
    from core.guide_update import server_channels
    from core.guide_process import run_guide_update
    from core.playlist_sync import error_message
    from core.tvh_admin import TvhAdmin
    from playlist_dialogs import _Task
    from two_line_list import STATUS_ROLE, TwoLineDelegate

HOURS_LABELS = {6: 'Every 6 hours', 12: 'Every 12 hours', 24: 'Every day', 168: 'Every week', 0: 'Only when asked'}

# Workers of closed dialogs, kept until they return: Qt must not destroy a running thread.
_LEFT_RUNNING = set()


def _let_finish(task):
    """Leave a closed dialog's worker to finish by itself, its answer unused.

    Closing waited for the server to answer, up to 15 seconds, with the
    whole app frozen.
    """
    if task is None or not task.isRunning():
        return
    for signal in (task.status, task.progress, task.succeeded, task.failed):
        try:
            signal.disconnect()
        except TypeError:
            pass
    task.setParent(None)
    _LEFT_RUNNING.add(task)


    def gone():
        # Finished is sent just before the thread ends; the wait is a moment at most.
        task.wait()
        _LEFT_RUNNING.discard(task)

    task.finished.connect(gone)


def _ago(stamp, now=None):
    seconds = max(0, (time.time() if now is None else now) - stamp)
    if seconds < 90:
        return 'just now'
    if seconds < 5400:
        return f'{round(seconds / 60)} minutes ago'
    if seconds < 36 * 3600:
        hours = round(seconds / 3600)
        return '1 hour ago' if hours == 1 else f'{hours} hours ago'
    days = round(seconds / 86400)
    return '1 day ago' if days == 1 else f'{days} days ago'


def source_state(source, summary, now=None):
    """One line about a guide source: what it holds and when it was updated."""
    if summary is None:
        if source.error:
            return f'Not loaded: {source.error}'
        return 'Not loaded yet'
    count = len(summary.channels)
    text = f'{count:,} channel{"s" if count != 1 else ""}'
    if source.updated:
        text += f', updated {_ago(source.updated, now)}'
    if source.error:
        text += f'. Last update failed: {source.error}'
    if summary.no_zone:
        text += '. Its times have no time zone, so they may be off by hours'
    return text




class GuideJob(QObject):
    """Update one server's guides and load them into it, off the UI thread.

    ``host`` is the main window. It starts the built-in server when needed
    and saves the sources' new state when the job ends.
    """

    status = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, host, server, force=False, parent=None):
        super().__init__(parent)
        self._host = host
        self.server = server
        self.force = force
        self._task = None
        self._busy = False
        self._cancelled = False
        self.message = ''
        self.ok = False
        self.report = None

    def start(self):
        self._busy = True
        self.status.emit('Starting…')
        self._host.ensure_server_ready(self.server, self._ready, self._stop_with)

    def is_running(self):
        return self._busy

    def cancel(self):
        self._cancelled = True

    def shutdown(self, timeout_ms):
        self._cancelled = True
        task = self._task
        if task is not None and task.isRunning():
            return task.wait(timeout_ms)
        return True

    def _stop_with(self, message):
        self._busy = False
        self.message = message
        self.failed.emit(message)

    def _ready(self, server):
        self.server = server
        if self._cancelled:
            self._stop_with('Stopped.')
            return
        sources = self._host.guide_sources(server)
        choices = self._host.guide_choices(server)
        cache = self._host.guide_cache()
        force = self.force
        worker_server = dict(server)
        builtin = getattr(self._host, 'builtin', None)
        if server.get('builtin') and getattr(builtin, 'uses_wslc', False):
            identity = getattr(builtin, 'guide_container', None)
            if not identity:
                self._stop_with('The built-in server stopped before the guide could be loaded.')
                return
            worker_server['_guide_container'] = identity

        search = self._host.guide_search(server, force)

        def work(task):
            report = run_guide_update(
                worker_server, cache, sources, choices, force,
                status=task.status.emit, progress=task.progress.emit,
                cancelled=lambda: self._cancelled, search=search,
            )
            return report, sources

        task = _Task(work, self)
        task.status.connect(self.status.emit)
        task.progress.connect(self.progress.emit)
        task.succeeded.connect(self._done)
        task.failed.connect(lambda exc: self._failed(exc, sources))
        self._task = task
        task.start()

    def _done(self, result):
        report, sources = result
        self._host.store_guide_states(sources)
        self._host.guide_search_done(self.server, report)
        self._busy = False
        self.ok = True
        self.report = report
        self.message = report.message()
        self.finished.emit(report)

    def _failed(self, exc, sources):
        self._host.store_guide_states(sources)
        if isinstance(exc, GuideError):
            message = f'The TV guide could not be loaded. {exc}'
        elif isinstance(exc, TvhError):
            message = error_message(exc, self.server.get('name', 'the server'), 'load the guide for')
        else:
            message = f'The TV guide could not be loaded: {exc}'
        self._stop_with(message)


class _Loader:
    """Reads a server's channels and their guides off the UI thread, for a dialog that may close meanwhile."""

    def __init__(self, dialog, host, done, failed, finish=lambda channels, index: (channels, index)):
        self._dialog, self._host, self._done, self._failed = dialog, host, done, failed
        self._finish = finish
        self._task = None
        self._closed = False
        self._run = 0

    def start(self, server):
        self._run += 1
        run = self._run
        _let_finish(self._task)
        self._task = None
        self._host.ensure_server_ready(
            server, lambda ready: self._ready(run, ready),
            lambda message: None if self._closed or run != self._run else self._failed(message))

    def _ready(self, run, server):
        if self._closed or run != self._run:
            return
        cache, sources = self._host.guide_cache(), self._host.guide_sources(server)

        def work(_task):
            with TvhAdmin(server) as admin:
                channels = server_channels(admin)
            channels.sort(key=lambda channel: channel.name.casefold())
            return self._finish(channels, build_index(cache, sources))

        task = _Task(work, self._dialog)
        task.succeeded.connect(self._done)
        task.failed.connect(lambda _exc: self._failed('Could not read the channels. Try again in a moment.'))
        self._task = task
        task.start()

    def close(self):
        self._closed = True
        _let_finish(self._task)
        self._task = None


def channel_guides(channels, index, choices):
    """``{uuid: guide}`` of the channels that have one."""
    guides = {uuid: found.channel.name for uuid, found in assign(channels, index, choices).items()}
    for channel in channels:
        if channel.broadcast and channel.uuid not in guides:
            guides[channel.uuid] = 'Guide from the broadcast'
    return guides


class ChannelGuides:
    """Reads which of a server's channels have a guide, for a line in a window: ``done(channels, guides)``.

    Matching the names of tens of thousands of channels takes a while, so it is done off the UI thread too.
    """

    def __init__(self, dialog, host, done, failed):
        self._host, self._server = host, None
        self._loader = _Loader(dialog, host, lambda result: done(*result), failed, self._match)

    def start(self, server):
        self._server = server
        self._choices = self._host.guide_choices(server)
        self._loader.start(server)

    def _match(self, channels, index):
        return channels, channel_guides(channels, index, self._choices)

    def close(self):
        self._loader.close()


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


class GuideDialog(QDialog):
    """Which channels have a TV guide, and a way to choose one for those that do not."""

    MISSING, ALL = 0, 1

    def __init__(self, host, parent=None, server=None):
        super().__init__(parent)
        self._host = host
        self._job = None
        self._channels = []
        self._index = None
        self._guides = {}
        self._servers = [server] if server is not None else list(host.guide_servers())
        self._loader = _Loader(self, host, self._loaded, self._status)
        title = f"Program Guide for {server.get('name') or 'the Server'}" if server is not None else 'Program Guide Settings'
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumSize(520, 520)
        self.resize(640, 620)
        self.setAccessibleName(title)
        layout = QVBoxLayout(self)

        self.server_combo = QComboBox()
        for item in self._servers:
            self.server_combo.addItem(item.get('name', ''))
        describe(self.server_combo, 'Server')
        server_label = buddy_label('&Server:', self.server_combo)
        server_row = QHBoxLayout()
        server_row.addWidget(server_label)
        server_row.addWidget(self.server_combo, 1)
        layout.addLayout(server_row)
        for widget in (server_label, self.server_combo):
            widget.setVisible(len(self._servers) > 1)

        self.count_label = QLabel('Reading the channels…')
        font = self.count_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.count_label.setFont(font)
        self.count_label.setWordWrap(True)
        self.sources_btn = QPushButton('&My Guides…')
        self.update_btn = QPushButton('&Update Now')
        explain(self.sources_btn, 'See the guides in use, add your own or remove one')
        explain(self.update_btn, 'Get the latest programs')
        top = QHBoxLayout()
        top.addWidget(self.count_label, 1)
        top.addWidget(self.sources_btn)
        top.addWidget(self.update_btn)
        layout.addLayout(top)

        filters = QHBoxLayout()
        self.show_combo = QComboBox()
        self.show_combo.addItems(['Channels without a guide', 'All channels'])
        describe(self.show_combo, 'Show')
        filters.addWidget(buddy_label('Sh&ow:', self.show_combo))
        filters.addWidget(self.show_combo)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText('Search')
        self.filter_edit.setClearButtonEnabled(True)
        describe(self.filter_edit, 'Search the channels')
        filters.addWidget(self.filter_edit, 1)
        layout.addLayout(filters)

        self.model = _ChannelModel(self)
        self.channel_list = QListView()
        self.channel_list.setModel(self.model)
        # A list of channels without a guide need not say so on every row.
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
        self.find_check.setChecked(host.finds_guides())
        layout.addWidget(self.find_check)

        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        describe(self.progress_bar, 'Progress')
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        self.server_combo.currentIndexChanged.connect(lambda _i: self._server_chosen())
        self.show_combo.currentIndexChanged.connect(lambda _i: self._fill())
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._fill)
        self.filter_edit.textChanged.connect(lambda _t: self._filter_timer.start())
        self.channel_list.selectionModel().currentChanged.connect(lambda *_a: self._sync())
        self.channel_list.doubleClicked.connect(lambda _i: self._choose())
        self.choose_btn.clicked.connect(self._choose)
        self.find_check.toggled.connect(self._find_toggled)
        self.update_btn.clicked.connect(lambda: self._update(force=True))
        self.sources_btn.clicked.connect(self._sources)
        self._sync()
        QTimer.singleShot(0, self._server_chosen)

    def _server(self):
        index = self.server_combo.currentIndex()
        return self._servers[index] if 0 <= index < len(self._servers) else None

    def _server_chosen(self):
        self._unfollow()
        self._channels, self._index, self._guides = [], None, {}
        self.model.show([], {})
        self._status('')
        server = self._server()
        if server is None:
            self.count_label.setText('A program guide needs a server on this computer.')
            self._sync()
            return
        self.count_label.setText('Reading the channels…')
        self._sync()
        job = self._host.guide_job(server)
        if job is not None:
            self._follow(job)
        self._loader.start(server)

    def _loaded(self, result):
        self._channels, self._index = result
        self._assign()

    def _assign(self):
        choices = self._host.guide_choices(self._server())
        self._guides = channel_guides(self._channels, self._index, choices)
        total, have = len(self._channels), len(self._guides)
        text = guide_line(total, have) + '.' if total else 'This server has no channels yet.'
        announce_label(self.count_label, text)
        if total and have == total and self.show_combo.currentIndex() == self.MISSING:
            self.show_combo.setCurrentIndex(self.ALL)
        self._fill()

    def _fill(self):
        current = self._current()
        needle = self.filter_edit.text().strip().casefold()
        missing_only = self.show_combo.currentIndex() == self.MISSING
        shown = [channel for channel in self._channels
                 if not (missing_only and channel.uuid in self._guides)
                 and (not needle or needle in channel.name.casefold())]
        self.channel_list.setItemDelegate(self._one_line if missing_only else self._two_lines)
        self.model.show(shown, self._guides)
        if shown:
            row = next((row for row, channel in enumerate(shown) if current and channel.uuid == current.uuid), 0)
            self.channel_list.setCurrentIndex(self.model.index(row))
        self._sync()

    def _current(self):
        index = self.channel_list.currentIndex()
        return self.model.channels[index.row()] if index.isValid() else None

    def _sync(self):
        busy = self._job is not None and self._job.is_running()
        ready = self._server() is not None
        self.choose_btn.setEnabled(ready and self._current() is not None)
        self.update_btn.setEnabled(ready and not busy)
        self.sources_btn.setEnabled(ready and not busy)

    def _choose(self):
        channel = self._current()
        if channel is None or self._index is None:
            return
        dialog = ChooseGuideDialog(self._host, self._server(), channel.uuid, channel.name, self,
                                   loaded=(self._channels, self._index))
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.changed:
            self._assign()
            self._update(force=False)

    def _find_toggled(self, on):
        self._host.set_finds_guides(on)
        if on:
            self._update(force=False)

    def _sources(self):
        dialog = MyGuidesDialog(self._host, self._server(), self)
        dialog.exec()
        if dialog.changed:
            self._update(force=False)

    def _update(self, force):
        server = self._server()
        if server is not None:
            self._follow(self._host.update_guide(server, force=force))

    def _follow(self, job):
        self._unfollow()
        self._job = job
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        job.status.connect(self._job_status)
        job.progress.connect(self._progress)
        job.finished.connect(self._job_ended)
        job.failed.connect(self._job_ended)
        self._sync()

    def _unfollow(self):
        job, self._job = self._job, None
        self.progress_bar.hide()
        if job is not None:
            for signal in (job.status, job.progress, job.finished, job.failed):
                try:
                    signal.disconnect(self._job_status if signal is job.status else
                                      self._progress if signal is job.progress else self._job_ended)
                except (TypeError, RuntimeError):
                    pass

    def _status(self, text):
        announce_label(self.status_label, text)

    def _job_status(self, text):
        self._status(text)
        self.progress_bar.setRange(0, 0)

    def _progress(self, done, total):
        if total:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(done, total))

    def _job_ended(self, _result):
        job = self._job
        self._unfollow()
        self._status(job.message if job is not None else '')
        self._sync()
        if self._server() is not None:
            # New guides, and new channels, may have come in.
            self._loader.start(self._server())

    def done(self, result):
        self._unfollow()
        self._filter_timer.stop()
        self._loader.close()
        super().done(result)


class ChooseGuideDialog(QDialog):
    """Pick where one channel's programmes come from."""

    AUTOMATIC, NO_GUIDE = 'automatic', 'none'

    def __init__(self, host, server, uuid, name, parent=None, loaded=None):
        super().__init__(parent)
        self._host = host
        self._server = server
        self._uuid = uuid
        self._channel = self._index = None
        self.changed = False
        self.setWindowTitle(f'Guide for {name}')
        self.setMinimumSize(420, 440)
        self.setAccessibleName(f'Guide for {name}')
        layout = QVBoxLayout(self)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(buddy_label('&Search the guides:', self.search_edit))
        layout.addWidget(self.search_edit)
        self.guide_list = QListWidget()
        self.guide_list.setItemDelegate(TwoLineDelegate(self.guide_list))
        describe(self.guide_list, 'Guides')
        layout.addWidget(self.guide_list, 1)
        self.shift_spin = QSpinBox()
        self.shift_spin.setRange(-1440, 1440)
        self.shift_spin.setSingleStep(15)
        self.shift_spin.setSuffix(' min')
        describe(self.shift_spin, 'Show programs later by', 'Use this when the guide\'s times are wrong for the channel.')
        row = QHBoxLayout()
        row.addWidget(buddy_label('Show programs &later by:', self.shift_spin))
        row.addWidget(self.shift_spin)
        row.addStretch(1)
        layout.addLayout(row)
        self.status_label = QLabel('Reading the guides…')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = box.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText('&Use This Guide')
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._fill)
        self.search_edit.textChanged.connect(lambda _t: self._timer.start())
        self.guide_list.currentRowChanged.connect(lambda _r: self._sync())
        self.guide_list.itemDoubleClicked.connect(lambda _item: self.accept())
        self._loader = _Loader(self, host, self._loaded, self._failed)
        self._sync()
        if loaded is not None:
            self._loaded(loaded)
        else:
            QTimer.singleShot(0, lambda: self._loader.start(server))

    def _failed(self, message):
        announce_label(self.status_label, message)

    def _loaded(self, result):
        channels, self._index = result
        self._channel = next((channel for channel in channels if channel.uuid == self._uuid), None)
        if self._channel is None:
            self._failed('This channel is no longer on the server.')
            return
        self.status_label.setText('')
        self._choice = self._host.guide_choices(self._server).get(self._uuid)
        self.shift_spin.setValue(self._choice.shift if self._choice is not None else 0)
        # Its bare name finds the regional versions too, such as "ITV1 London" for "ITV HD".
        self.search_edit.setText(clean_name(self._channel.name)[0])
        self._timer.stop()
        self._fill()
        self.guide_list.setFocus()

    def _add(self, title, detail, data, shift=0):
        item = QListWidgetItem(title)
        item.setData(STATUS_ROLE, detail)
        item.setData(Qt.ItemDataRole.UserRole, (data, shift))
        set_item_access(item, f'{title}. {detail}' if detail else title)
        self.guide_list.addItem(item)

    def _fill(self):
        if self._channel is None:
            return
        chosen = self.guide_list.currentItem()
        chosen = chosen.data(Qt.ItemDataRole.UserRole)[0] if chosen is not None else self._saved()
        labels = {source.location: source.label() for source in self._host.guide_sources(self._server)}
        self.guide_list.clear()
        automatic = assign([self._channel], self._index, {}).get(self._uuid)
        self._add('Choose for me', automatic.channel.name if automatic is not None else 'No guide found',
                  self.AUTOMATIC, automatic.shift if automatic is not None else 0)
        self._add('No guide', 'Leave this channel without programs', self.NO_GUIDE)
        region = channel_country(self._channel)
        text = self.search_edit.text().strip()
        found = {}
        own = clean_name(self._channel.name)[0]
        if not text or text.casefold() == own:
            for suggestion in self._index.suggest(self._channel, region):
                found[suggestion.channel.source, suggestion.channel.id] = suggestion.channel, suggestion.shift
        # The country's own guides first; one without programs is no use.
        matches = sorted(self._index.search(text, 400), key=lambda guide: id_country(guide.id) != region)
        for guide in matches:
            found.setdefault((guide.source, guide.id), (guide, 0))
        if isinstance(chosen, tuple) and chosen not in found:
            guide = self._index.find(*chosen)
            if guide is not None:
                found[chosen] = guide, self.shift_spin.value()
        for key, (guide, shift) in list(found.items())[:200]:
            if guide.programmes or key == chosen:
                self._add(guide.name, labels.get(guide.source, guide_name(guide.source)), key, shift)
        rows = [self.guide_list.item(row).data(Qt.ItemDataRole.UserRole)[0] for row in range(self.guide_list.count())]
        self.guide_list.setCurrentRow(rows.index(chosen) if chosen in rows else 0)

    def _saved(self):
        if self._choice is None:
            return self.AUTOMATIC
        return (self._choice.source, self._choice.id) if self._choice.id else self.NO_GUIDE

    def _sync(self):
        item = self.guide_list.currentItem()
        self.ok_btn.setEnabled(item is not None)
        data, shift = item.data(Qt.ItemDataRole.UserRole) if item is not None else (None, 0)
        self.shift_spin.setEnabled(isinstance(data, tuple))
        if item is not None and self._channel is not None:
            saved = self._choice is not None and data == self._saved()
            self.shift_spin.setValue(self._choice.shift if saved else shift)

    def accept(self):
        item = self.guide_list.currentItem()
        if item is None or self._channel is None:
            return
        data, _shift = item.data(Qt.ItemDataRole.UserRole)
        if data == self.AUTOMATIC:
            choice = None
        elif data == self.NO_GUIDE:
            choice = Choice()
        else:
            choice = Choice(*data, self.shift_spin.value())
        if choice != self._choice:
            self._host.set_guide_choices(self._server, {self._uuid: choice})
            self.changed = True
        super().accept()

    def done(self, result):
        self._timer.stop()
        self._loader.close()
        super().done(result)


class MyGuidesDialog(QDialog):
    """The guides in use, to add one of the user's own or remove one."""

    def __init__(self, host, server, parent=None):
        super().__init__(parent)
        self._host = host
        self._server = server
        self.changed = False
        self.setWindowTitle('My Guides')
        self.setMinimumSize(480, 380)
        self.setAccessibleName('My Guides')
        layout = QVBoxLayout(self)
        self.source_list = QListWidget()
        self.source_list.setItemDelegate(TwoLineDelegate(self.source_list))
        describe(self.source_list, 'Guides')
        layout.addWidget(self.source_list, 1)
        row = QHBoxLayout()
        self.hours_combo = QComboBox()
        for hours in UPDATE_HOURS:
            self.hours_combo.addItem(HOURS_LABELS[hours], hours)
        describe(self.hours_combo, 'Update the selected guide')
        row.addWidget(buddy_label('U&pdate:', self.hours_combo))
        row.addWidget(self.hours_combo)
        row.addStretch(1)
        layout.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.add_btn = box.addButton('&Add…', QDialogButtonBox.ButtonRole.ActionRole)
        self.remove_btn = box.addButton('&Remove', QDialogButtonBox.ButtonRole.ActionRole)
        explain(self.add_btn, 'Add a guide from a web address or a file')
        explain(self.remove_btn, 'Stop using the selected guide')
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.source_list.currentRowChanged.connect(lambda _r: self._sync())
        self.hours_combo.activated.connect(self._hours_chosen)
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        self._show()

    def _show(self):
        row = self.source_list.currentRow()
        self.source_list.clear()
        cache = self._host.guide_cache()
        self._sources = self._host.guide_sources(self._server)
        for source in self._sources:
            state = source_state(source, cache.summary(source.location))
            item = QListWidgetItem(source.label())
            item.setData(STATUS_ROLE, state)
            set_item_access(item, f'{source.label()}. {state}', source.shown_location())
            item.setToolTip(source.shown_location())
            self.source_list.addItem(item)
        if self._sources:
            self.source_list.setCurrentRow(min(max(row, 0), len(self._sources) - 1))
        self._sync()

    def _selected(self):
        row = self.source_list.currentRow()
        return self._sources[row] if 0 <= row < len(self._sources) else None

    def _sync(self):
        source = self._selected()
        self.remove_btn.setEnabled(source is not None)
        self.hours_combo.setEnabled(source is not None)
        if source is not None:
            index = self.hours_combo.findData(source.hours)
            if index < 0:
                self.hours_combo.addItem(f'Every {source.hours} hours', source.hours)
                index = self.hours_combo.count() - 1
            self.hours_combo.setCurrentIndex(index)

    def _hours_chosen(self, _index):
        source = self._selected()
        if source is not None:
            source.hours = self.hours_combo.currentData()
            self._host.store_guide_source(source)

    def _add(self):
        dialog = AddGuideDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.location:
            self._host.add_guide_sources(self._server, [(dialog.location, guide_name(dialog.location))])
            self.changed = True
            self._show()

    def _remove(self):
        source = self._selected()
        if source is None:
            return
        answer = QMessageBox.question(
            self, 'Remove Guide?', f'Stop using {source.label()}? Channels that use it lose their programs.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._host.remove_guide_source(source, by_user=True)
            self.changed = True
            self._show()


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
