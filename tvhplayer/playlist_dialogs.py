"""Import an M3U playlist into a Tvheadend server.

The user picks a playlist and a server. Every technical choice is made by
``core.playlist`` and ``core.playlist_sync``; this module runs them off the
UI thread and reports the outcome in plain words.
"""

from __future__ import annotations

import json
import time

from PyQt6.QtCore import QAbstractItemModel, QEvent, QModelIndex, QObject, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

try:
    from .a11y import announce_label, buddy_label, describe, set_item_access
    from .two_line_list import STATUS_ROLE, TwoLineDelegate, status_dot
    from .core.playlist import (
        AccountError,
        load_playlist, load_xtream, plan_channels, playlist_commands, playlist_name,
        read_account, xtream_account, xtream_guide_url, xtream_playlist_url,
    )
    from .core.playlist_sync import (
        NETWORK_GONE,
        UPDATE_LABELS,
        UPDATE_SETTINGS,
        PlaylistSource,
        SyncResult,
        account_state,
        check_message,
        choose_channels,
        chosen_plans,
        error_message,
        ffmpeg_for_server,
        find_source,
        health_counts,
        normalize_request_headers,
        plan_group,
        remove_playlist,
        rename_playlist,
        result_message,
        same_source,
        server_key,
        show_all_channels,
        sync_playlist,
        update_provider,
        unique_name,
        wait_for_checks,
    )
    from .core.errors import PlaylistError, TvhError
    from .core.tvh_admin import TvhAdmin
    from .core.stalker import clean_mac, load_portal, portal_account, portal_location, portal_name
    from .core.xmltv import is_local_server, load_guide
except ImportError:
    from a11y import announce_label, buddy_label, describe, set_item_access
    from two_line_list import STATUS_ROLE, TwoLineDelegate, status_dot
    from core.playlist import (
        AccountError,
        load_playlist, load_xtream, plan_channels, playlist_commands, playlist_name,
        read_account, xtream_account, xtream_guide_url, xtream_playlist_url,
    )
    from core.playlist_sync import (
        NETWORK_GONE,
        UPDATE_LABELS,
        UPDATE_SETTINGS,
        PlaylistSource,
        SyncResult,
        account_state,
        check_message,
        choose_channels,
        chosen_plans,
        error_message,
        ffmpeg_for_server,
        find_source,
        health_counts,
        normalize_request_headers,
        plan_group,
        remove_playlist,
        rename_playlist,
        result_message,
        same_source,
        server_key,
        show_all_channels,
        sync_playlist,
        unique_name,
        update_provider,
        wait_for_checks,
    )
    from core.errors import PlaylistError, TvhError
    from core.tvh_admin import TvhAdmin
    from core.stalker import clean_mac, load_portal, portal_account, portal_location, portal_name
    from core.xmltv import is_local_server, load_guide


class _Task(QThread):
    """Run ``fn(task)`` on a worker thread."""

    progress = pyqtSignal(int, int)
    status = pyqtSignal(str)
    checkpoint = pyqtSignal(object)
    channels_changed = pyqtSignal()
    channels_added = pyqtSignal()
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.succeeded.emit(self._fn(self))
        except Exception as exc:  # reported to the user by the job
            self.failed.emit(exc)


PORTAL_NEEDS_BUILTIN = 'Channels from a Stalker portal can only be added to the built-in server.'
BUSY = 'This playlist is being updated. Try again in a moment.'
NONE_CHOSEN = 'None of the channels you chose are in this playlist any more. Use Choose Channels to pick others.'
NO_GROUP = 'No group'
BUSY_POLL_MS = 1000
# Agents of common players, for providers that serve only known apps.
USER_AGENT_PRESETS = (
    'VLC/3.0.21 LibVLC/3.0.21',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0.0.0 Safari/537.36',
)
# How often a running stream test saves the verdicts it has so far.
VERDICT_SAVE_SECONDS = 30
REMOVED_SERVERS = 'Removed servers'
# Dots beside the playlists, as beside the servers in Server Management.
OK_COLOR, BUSY_COLOR, IDLE_COLOR = '#16a34a', '#2563eb', '#9ca3af'
ACCOUNT_COLORS = {'ended': '#dc2626', 'blocked': '#dc2626', 'soon': '#d97706'}
NOT_CHECKED = 'The channels have not been checked yet.'


def _playlists(count):
    return '1 playlist' if count == 1 else f'{count} playlists'


def update_label(every):
    return next((label for value, label, _words in UPDATE_LABELS if value == every), 'Never')


def _uncapital(words):
    return words[:1].lower() + words[1:]


def _sentence(words):
    return words[:1].upper() + words[1:]


def health_text(source, compact=False):
    counts = health_counts(source)
    total = sum(counts.values())
    if not total:
        return NOT_CHECKED
    parts = []
    for key, label in (
        ('working', 'working'), ('failed', 'not working'), ('untested', 'not checked yet'),
        ('checking', 'being checked'),
    ):
        if counts[key]:
            parts.append(f'{counts[key]} {label}')
    text = ', '.join(parts)
    if not compact and source.last_checked:
        text += f". Last check: {time.strftime('%Y-%m-%d %H:%M', time.localtime(source.last_checked))}"
    return text


def health_details(source):
    """The channels that need attention as text, grouped by what is wrong; '' when none does."""
    groups = {'failed': [], 'untested': [], 'checking': []}
    for item in source.health.values():
        if item.get('status') in groups:
            groups[item['status']].append(item)
    sections = []
    for status, title in (('failed', 'Not working'), ('untested', 'Not checked yet'), ('checking', 'Being checked')):
        items = sorted(groups[status], key=lambda item: str(item.get('name') or '').casefold())
        if not items:
            continue
        lines = [f'{title} ({len(items)})']
        for item in items:
            checked = _checked_time(item.get('checked')) if status == 'failed' else ''
            lines.append(f"    {item.get('name') or '(no name)'}" + (f' — checked {checked}' if checked else ''))
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


def _checked_time(seconds):
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(seconds)) if seconds else ''
    except (OverflowError, OSError, TypeError, ValueError):
        return ''


def waits_for_server(name):
    return f'Saved. The channels take the changes once {name} can be reached.'


class CheckResultsDialog(QDialog):
    """What the last stream check of a playlist found."""

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f'Check Results: {source.name}')
        layout = QVBoxLayout(self)
        self.summary = QLabel(health_text(source))
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        details = health_details(source)
        self.details = QPlainTextEdit(details)
        self.details.setReadOnly(True)
        self.details.setTabChangesFocus(True)
        self.details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        describe(self.details, 'Channels that need attention')
        self.details.setVisible(bool(details))
        layout.addWidget(self.details, 1)
        if details:
            self.resize(520, 420)
        elif not health_counts(source)['failed']:
            layout.addWidget(QLabel('No channel needs attention.'))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PlaylistJob(QObject):
    """Read a playlist and write its channels to one server, or remove them.

    ``host`` is the main window. It starts the built-in server when needed,
    saves the playlist source, reloads its channel list while channels change,
    and makes sure one playlist is updated by one job at a time.
    ``ask_commands(count, server_name)`` decides whether programs named in the
    playlist may run; without it the saved choice is used.
    ``choose(plans, source)`` lets the user choose the channels to add and
    returns False to stop; without it the saved choice is used.

    ``action`` is SYNC (import or refresh), REMOVE, CHECK (test every
    stream now), SHOW (show every channel again), or SAVE (give the
    channels the source's new headers or password without reading the
    playlist; ``source.applied`` is what the server still has).
    ``replaces`` is the saved source a SYNC takes the place of when its
    address or account changed. It is replaced once the playlist has been
    read from the new address, so an address that does not work changes nothing.
    Refreshing or moving an existing playlist updates it without testing every stream;
    use CHECK to test its addresses separately. First imports and explicit checks
    both wait for the server's stream test and save its verdicts, which the
    channel list marks; channels that fail are hidden too while the host
    hides them.

    ``checking`` is emitted once the channels and guide are written and only
    the server's stream test is left, which can take hours.
    """

    SYNC, REMOVE, CHECK, SHOW, SAVE = 'add', 'remove', 'check', 'show', 'update'

    status = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    checking = pyqtSignal()
    finished = pyqtSignal(str, object)
    failed = pyqtSignal(str)

    def __init__(
        self, host, source, server, first_import=False, ask_commands=None, choose=None, action=SYNC, parent=None,
        replaces=None,
    ):
        super().__init__(parent)
        self._replaces = replaces
        self._check_streams = action == self.CHECK
        self._host = host
        self.source = source
        self.server = server
        self._first_import = first_import
        self._ask_commands = ask_commands
        self._choose = choose
        self.action = action
        self._task = None
        self._playlist = None
        self._plans = []
        self._skipped = []
        self.result = None
        self._busy = False
        self._checking = False
        self._cancelled = False
        # The settings this job gives the server; an edit made meanwhile is sent after it.
        self._sending = None
        # How far the work has got, for whoever looks: no window need be open.
        self.done = self.total = 0
        self.progress.connect(self._count)

    def _claimed(self):
        # Until it is replaced, the saved source is the one other jobs know.
        return self._replaces if self._replaces is not None else self.source

    def start(self):
        if not self._host.claim_playlist(self._claimed()):
            self.failed.emit(BUSY)
            return
        self._busy = True
        self._host.ensure_server_ready(self.server, self._server_ready, self._stop_with)

    def cancel(self):
        self._cancelled = True

    def shutdown(self, timeout_ms):
        """Cancel and wait for the worker, so Qt never destroys it while it runs."""
        self._cancelled = True
        task = self._task
        if task is not None and task.isRunning():
            return task.wait(timeout_ms)
        return True

    def _count(self, done, total):
        self.done, self.total = done, total

    def activity(self):
        """What it does now in a few words, with how far it has got once known."""
        if self.action == self.REMOVE:
            return 'removing…'
        word = 'checking' if self.action == self.CHECK or self._checking else 'updating'
        if not self.is_running():
            return f'waiting to be {"checked" if word == "checking" else "updated"}'
        if self.total <= 0:
            return f'{word}…'
        return f'{word} {self.done:,} of {self.total:,} ({min(self.done * 100 // self.total, 100)}%)'

    def is_running(self):
        return self._busy

    def is_writing(self):
        """Busy with more than the server's stream test."""
        return self._busy and not self._checking

    def is_checking(self):
        """Only the server's stream test is left, which can go on without a window."""
        return self._busy and self._checking

    def dispose(self):
        """Delete the job, which has ended, once its workers have returned."""
        # Each worker ends right after its last signal, so this waits a moment at most.
        for task in self.findChildren(_Task):
            task.wait()
        self.deleteLater()

    def detach(self):
        """Drop every window's connection, for the host to take the job over."""
        for signal in (self.status, self.progress, self.checking, self.finished, self.failed):
            try:
                signal.disconnect()
            except TypeError:
                pass

    def _hides_failed(self):
        return self._host.hides_dead_channels()

    def _release(self):
        self._busy = False
        self._host.release_playlist(self._claimed())

    def _stop_with(self, message):
        self._release()
        self.failed.emit(message)

    def _server_ready(self, server):
        self.server = server
        self._sending = self.source.server_settings()
        # Stream checks run only when explicitly requested.
        self._check_streams = self.action == self.CHECK
        if self._cancelled:
            self._stop_with('Import stopped.')
            return
        if self.action == self.REMOVE:
            self.status.emit('Removing channels…')
            self._run(self._delete, self._deleted)
            return
        if self.action == self.CHECK:
            self.status.emit('Starting the check…')
            self._run(self._start_check, self._synced)
            return
        if self.action == self.SHOW:
            self.status.emit('Showing channels…')
            self._run(self._show_all, self._shown)
            return
        if self.action == self.SAVE:
            self.status.emit('Saving…')
            self._run(self._save, self._saved)
            return
        self.status.emit('Reading the playlist…')
        if self.source.source_type == 'stalker':
            self._read_portal()
            return
        location = self.source.location
        loader = load_xtream if self.source.source_type == 'xc' else load_playlist
        headers = self.source.request_headers

        def read(_task):
            try:
                playlist = loader(location, cancelled=lambda: self._cancelled, headers=headers)
            except AccountError:
                raise
            except PlaylistError:
                # Many providers only answer an ended account with an error.
                account = None if self._cancelled else read_account(location, headers)
                if account is not None and (account.ended() or account.blocked()):
                    raise AccountError(account) from None
                raise
            if playlist.account is None:
                playlist.account = read_account(location, headers)
            return playlist

        self._run(read, self._loaded)

    def _read_portal(self):
        if not self.server.get('builtin') or not self._host.supports_portals():
            self._stop_with(PORTAL_NEEDS_BUILTIN)
            return
        try:
            helper = self._host.portal_helper()
        except OSError as exc:
            self._failed(exc)
            return
        # The helper's own session: a second sign-in would end the first, and what plays on it.
        portal, state_id = helper.portal(self.source.location), self.source.state_id
        self._run(lambda _task: load_portal(
            portal, lambda cmd: helper.address(state_id, cmd), state_id, cancelled=lambda: self._cancelled,
        ), self._loaded)

    def _loaded(self, playlist):
        self._playlist = playlist
        if playlist.account is not None:
            self.source.take_account(playlist.account, time.time())
        if self._cancelled:
            self._stop_with('Import stopped.')
            return
        if self._replaces is not None:
            # The new address works: the saved source takes it, and the job holds it under its new name.
            old, self._replaces = self._replaces, None
            self._host.store_playlist_source(self.source.to_dict(), replaces=old.to_dict())
            self._host.release_playlist(old)
            self._host.claim_playlist(self.source)
        commands = playlist_commands(playlist)
        if commands and not self.source.allow_commands and self._ask_commands is not None:
            self.source.allow_commands = bool(self._ask_commands(len(commands), self.server.get('name', '')))
        self._run(self._plan, self._planned)

    def _plan(self, _task):
        source = self.source
        return plan_channels(self._playlist, ffmpeg_for_server(self.server), source.name, source.allow_commands)

    def _planned(self, planned):
        self._plans, self._skipped = planned
        if self._cancelled:
            self._stop_with('Import stopped.')
            return
        if self._choose is not None and self._plans and not self._choose(self._plans, self.source):
            self._stop_with('Nothing was changed.')
            return
        self.status.emit('Adding channels…' if self._first_import else 'Updating channels…')
        self._run(self._sync, self._synced)

    def _sync(self, task):
        source = self.source
        plans, skipped = chosen_plans(source, self._plans), self._skipped
        if self._plans and not plans:
            raise PlaylistError(NONE_CHOSEN)
        # When the account cannot be asked, the limit found last time stays.
        account = self._playlist.account
        connections = self._playlist.max_connections or (account.max_connections if account is not None else 0)
        if connections:
            source.max_streams = connections
        with TvhAdmin(self.server) as admin:
            if self._renamed() and source.network_uuid and admin.network_exists(source.network_uuid):
                rename_playlist(admin, source)
            result = sync_playlist(
                admin,
                source,
                plans,
                skipped,
                progress=task.progress.emit,
                cancelled=lambda: self._cancelled,
                checkpoint=lambda: task.checkpoint.emit(source.to_dict()),
                check=self._check_streams,
                hide=self._hides_failed(),
            )
            result.films = self._playlist.films
            # Removed duplicates and newly hidden channels are already gone from the server.
            task.channels_added.emit()
            # A server on this computer takes the guide with the other guide sources.
            if self._playlist.guide_url and not result.cancelled and not is_local_server(self.server):
                task.status.emit('Loading the program guide…')
                try:
                    load_guide(admin, self.server, self._playlist.guide_url, result.added > 0)
                except (PlaylistError, TvhError):
                    # The channels are in; only the guide is missing.
                    result.guide_failed = True
            return result

    def _renamed(self):
        applied = self.source.applied
        return applied is not None and applied['name'] != self.source.name

    def _synced(self, result):
        self.result = result
        if self.action == self.SYNC and not result.cancelled:
            self.source.last_updated = time.time()
            self.source.mark_applied(self._sending)
        self._host.store_playlist_source(self.source.to_dict())
        if self.action == self.SYNC and not result.cancelled:
            guide_url = self._playlist.guide_url if self._playlist is not None else ''
            self._host.after_playlist_sync(self.server, self.source, guide_url, result)
        if result.cancelled or not self._check_streams:
            self._checked(result)
            return
        self._checking = True
        self.checking.emit()
        self.status.emit('Checking channels…')
        self._run(lambda task: self._check(task, result), self._checked)

    def _check(self, task, result):
        saved = [time.monotonic()]

        def verdicts():
            # Save what the test found so far, for the channel list's marks;
            # a long test is saved now and then rather than on every poll.
            if time.monotonic() - saved[0] >= VERDICT_SAVE_SECONDS:
                saved[0] = time.monotonic()
                task.checkpoint.emit(self.source.to_dict())

        with TvhAdmin(self.server) as admin:
            wait_for_checks(
                admin,
                self.source,
                result,
                progress=task.progress.emit,
                cancelled=lambda: self._cancelled,
                changed=task.channels_changed.emit,
                hide=self._hides_failed,
                verdicts=verdicts,
            )
        task.checkpoint.emit(self.source.to_dict())
        return result

    def _checked(self, result):
        self._release()
        if self.action == self.CHECK:
            message = check_message(self.source.name, result)
        else:
            message = result_message(self.source.name, result, self._first_import)
            if not self._check_streams and not result.cancelled and not self._first_import:
                message += (
                    ' Stream checks were skipped. To test the channels, choose '
                    'Settings → Channels → Check channels now.'
                )
        self.finished.emit(message, result.skipped)

    def _start_check(self, _task):
        with TvhAdmin(self.server) as admin:
            admin.check_admin()
            if not admin.network_exists(self.source.network_uuid):
                raise PlaylistError(NETWORK_GONE)
            # The server declines to scan the muxes of a switched-off network.
            admin.update_network(self.source.network_uuid, {'enabled': True})
            admin.scan_network(self.source.network_uuid)
        return SyncResult()

    def _show_all(self, task):
        with TvhAdmin(self.server) as admin:
            admin.check_admin()
            shown = show_all_channels(admin, self.source)
        if shown:
            task.channels_changed.emit()
        return shown

    def _shown(self, _shown):
        self._release()
        self.finished.emit(f'Every channel from {self.source.name} is shown.', [])

    def _save(self, task):
        # A copy: the window may take another edit meanwhile.
        source = PlaylistSource.from_dict(dict(self.source.to_dict(), **self._sending))
        previous = source.applied or self._sending
        with TvhAdmin(self.server) as admin:
            if previous['name'] != source.name:
                rename_playlist(admin, source)
            changed = update_provider(admin, source, previous['request_headers'], previous['location'])
            guide_url = xtream_guide_url(source.location) if source.source_type == 'xc' else ''
            if guide_url and guide_url != xtream_guide_url(previous['location']) and not is_local_server(self.server):
                # The server's guide grabber has the old password in its address.
                admin.use_url_grabber(guide_url)
        if changed:
            task.channels_changed.emit()
        return changed, guide_url

    def _saved(self, saved):
        changed, guide_url = saved
        previous = self.source.applied or self._sending
        self.source.mark_applied(self._sending)
        self._host.store_playlist_source(self.source.to_dict())
        if guide_url and guide_url != xtream_guide_url(previous['location']):
            self._host.after_playlist_sync(self.server, self.source, guide_url, SyncResult())
        self._release()
        if changed:
            channels = '1 channel' if changed == 1 else f'{changed} channels'
            message = (
                f'Saved. {channels} from {self.source.name} will use the new settings. To test them now, '
                'choose Settings → Channels → Check channels now.'
            )
        else:
            message = 'Saved.'
        self.finished.emit(message, [])

    def _delete(self, _task):
        with TvhAdmin(self.server) as admin:
            admin.check_admin()
            remove_playlist(admin, self.source)

    def _deleted(self, _result):
        self._host.forget_playlist_source(self.source.to_dict())
        self._release()
        self.finished.emit(f'Removed the channels from {self.source.name}.', [])

    def _run(self, fn, on_success):
        if self._cancelled:
            self._stop_with('Import stopped.')
            return
        task = _Task(fn, self)
        task.progress.connect(self.progress.emit)
        task.status.connect(self.status.emit)
        task.checkpoint.connect(self._store_checkpoint)
        task.channels_changed.connect(lambda: self._host.playlist_channels_changed(self.server))
        task.channels_added.connect(lambda: self._host.playlist_channels_changed(self.server, added=True))
        task.succeeded.connect(on_success)
        task.failed.connect(self._failed)
        self._task = task
        task.start()

    def _store_checkpoint(self, data):
        # Written by the worker a moment ago; what the user edited since then stays.
        self._host.store_playlist_source(dict(
            data, **self.source.current_fields(),
        ))

    def _failed(self, exc):
        if isinstance(exc, AccountError) and self._replaces is None and not self._first_import:
            self.source.take_account(exc.account, time.time())
            self._host.store_playlist_source(self.source.to_dict())
        self._stop_with(error_message(exc, self.server.get('name', 'the server'), self.action))


def ask_to_run_commands(parent, count, server_name):
    programs = '1 program' if count == 1 else f'{count} programs'
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle('Run programs from this playlist?')
    box.setText(f'This playlist wants to run {programs} on {server_name}.')
    box.setInformativeText('Only allow this if you trust where the playlist came from.')
    allow = box.addButton('Allow', QMessageBox.ButtonRole.AcceptRole)
    skip = box.addButton('Skip Them', QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(skip)
    box.exec()
    return box.clickedButton() is allow


def ask_to_choose(parent, plans, source, accept_text='A&dd Channels'):
    """Let the user select the channels of ``source`` to add. False when cancelled."""
    dialog = ChooseChannelsDialog(plans, source, parent, accept_text)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    choose_channels(source, plans, dialog.chosen_keys())
    return True


class ChannelChoiceModel(QAbstractItemModel):
    """The playlist's channels under their groups, each with a check box.

    A playlist can list a hundred thousand channels. The model keeps the
    check marks in a list and counts them as they change, so a click or a
    search never walks every row through Qt.
    """

    _GROUP = 0

    def __init__(self, plans, chosen, parent=None):
        super().__init__(parent)
        self._plans = list(plans)
        self._names = [plan.name.casefold() for plan in self._plans]
        self._checked = bytearray(1 if plan.key in chosen else 0 for plan in self._plans)
        self.checked_total = sum(self._checked)
        members = {}
        for index, plan in enumerate(self._plans):
            members.setdefault(plan_group(plan), []).append(index)
        self._groups = list(members)
        self._group_keys = [group.casefold() for group in self._groups]
        self._members = [members[group] for group in self._groups]
        self._group_checked = [sum(self._checked[index] for index in rows) for rows in self._members]
        self.flat = len(self._groups) < 2
        self._shown_groups = list(range(len(self._groups)))
        self._shown = [list(rows) for rows in self._members]
        self.needle = ''

    def filter(self, text):
        """Show only channels whose name, or whose group's name, contains ``text``."""
        needle = text.strip().casefold()
        self.beginResetModel()
        self.needle = needle
        shown_groups, shown = [], []
        for group, rows in enumerate(self._members):
            if not needle or needle in self._group_keys[group]:
                kept = list(rows)
            else:
                kept = [index for index in rows if needle in self._names[index]]
            shown.append(kept)
            if kept or self.flat:
                shown_groups.append(group)
        self._shown_groups, self._shown = shown_groups, shown
        self.endResetModel()

    def set_all(self, state, shown_only=False):
        """Check or clear every channel, or only those the search shows."""
        value = 1 if state == Qt.CheckState.Checked else 0
        groups = self._shown_groups if shown_only else range(len(self._groups))
        for group in groups:
            rows = self._shown[group] if shown_only else self._members[group]
            self._set_rows(group, rows, value)
        self._changed_everything()

    def chosen_keys(self):
        return [plan.key for plan, checked in zip(self._plans, self._checked) if checked]

    def _set_rows(self, group, rows, value):
        checked = self._checked
        change = 0
        for index in rows:
            if checked[index] != value:
                checked[index] = value
                change += 1 if value else -1
        self._group_checked[group] += change
        self.checked_total += change

    def _changed_everything(self):
        if self.flat:
            rows = self.rowCount()
            if rows:
                self.dataChanged.emit(self.index(0, 0), self.index(rows - 1, 0), [Qt.ItemDataRole.CheckStateRole])
            return
        for row, group in enumerate(self._shown_groups):
            parent = self.index(row, 0)
            self.dataChanged.emit(parent, parent, [Qt.ItemDataRole.CheckStateRole])
            children = len(self._shown[group])
            if children:
                self.dataChanged.emit(
                    self.index(0, 0, parent), self.index(children - 1, 0, parent), [Qt.ItemDataRole.CheckStateRole]
                )

    # Rows: in a flat list, the channels; otherwise groups, each with its channels.
    # A channel's internal id is its group's place in the shown groups plus one.

    def _leaf(self, index):
        if self.flat:
            return self._shown[self._shown_groups[0]][index.row()] if self._shown_groups else None
        if index.internalId() == self._GROUP:
            return None
        group = self._shown_groups[index.internalId() - 1]
        return self._shown[group][index.row()]

    def _group_of(self, index):
        if self.flat:
            return self._shown_groups[0]
        if index.internalId() == self._GROUP:
            return self._shown_groups[index.row()]
        return self._shown_groups[index.internalId() - 1]

    def index(self, row, column=0, parent=QModelIndex()):
        if column != 0 or row < 0:
            return QModelIndex()
        if not parent.isValid():
            if row >= self.rowCount():
                return QModelIndex()
            return self.createIndex(row, 0, self._GROUP)
        if self.flat or parent.internalId() != self._GROUP:
            return QModelIndex()
        if row >= len(self._shown[self._shown_groups[parent.row()]]):
            return QModelIndex()
        return self.createIndex(row, 0, parent.row() + 1)

    def parent(self, index=QModelIndex()):
        if not index.isValid() or self.flat or index.internalId() == self._GROUP:
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, self._GROUP)

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            if self.flat:
                return len(self._shown[self._shown_groups[0]]) if self._shown_groups else 0
            return len(self._shown_groups)
        if self.flat or parent.internalId() != self._GROUP or parent.column() != 0:
            return 0
        return len(self._shown[self._shown_groups[parent.row()]])

    def columnCount(self, parent=QModelIndex()):
        return 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        leaf = self._leaf(index)
        if role == Qt.ItemDataRole.DisplayRole:
            if leaf is not None:
                return self._plans[leaf].name
            group = self._group_of(index)
            return f'{self._groups[group] or NO_GROUP} ({len(self._members[group])})'
        if role == Qt.ItemDataRole.CheckStateRole:
            if leaf is not None:
                return Qt.CheckState.Checked if self._checked[leaf] else Qt.CheckState.Unchecked
            group = self._group_of(index)
            count = self._group_checked[group]
            if count == 0:
                return Qt.CheckState.Unchecked
            if count == len(self._members[group]):
                return Qt.CheckState.Checked
            return Qt.CheckState.PartiallyChecked
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole:
            return False
        state = Qt.CheckState(value) if not isinstance(value, Qt.CheckState) else value
        checked = 1 if state == Qt.CheckState.Checked else 0
        group = self._group_of(index)
        leaf = self._leaf(index)
        if leaf is not None:
            self._set_rows(group, [leaf], checked)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            if not self.flat:
                parent = index.parent()
                self.dataChanged.emit(parent, parent, [Qt.ItemDataRole.CheckStateRole])
            return True
        # A group: all of its channels, as a check box with a tristate group does.
        self._set_rows(group, self._members[group], checked)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        children = self.rowCount(index)
        if children:
            self.dataChanged.emit(
                self.index(0, 0, index), self.index(children - 1, 0, index), [Qt.ItemDataRole.CheckStateRole]
            )
        return True


# Playlists this big filter as the user stops typing, not on every key.
FILTER_AT_ONCE = 5000
FILTER_DELAY_MS = 200


class ChooseChannelsDialog(QDialog):
    """The playlist's channels by group, each with a check box."""

    def __init__(self, plans, source, parent=None, accept_text='A&dd Channels'):
        super().__init__(parent)
        self.setWindowTitle('Choose Channels')
        self.setModal(True)
        self.resize(560, 600)
        self.setAccessibleName('Choose Channels')
        self.setAccessibleDescription(f'Choose the channels to add from {source.name}.')
        chosen = {plan.key for plan in chosen_plans(source, plans)}
        layout = QVBoxLayout(self)
        intro = QLabel('Select the groups and channels to import.')
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText('Channel or group name')
        self.search_input.setClearButtonEnabled(True)
        describe(self.search_input, description='Show only channels whose name or group contains this text.')
        layout.addWidget(buddy_label('&Search:', self.search_input))
        layout.addWidget(self.search_input)

        self.model = ChannelChoiceModel(plans, chosen, self)
        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setModel(self.model)
        if self.model.flat:
            self.tree.setRootIsDecorated(False)
        describe(self.tree, 'Channels', 'Channels of the playlist by group. Selected channels are imported.')
        layout.addWidget(buddy_label('&Channels:', self.tree))
        layout.addWidget(self.tree, 1)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DELAY_MS if len(plans) > FILTER_AT_ONCE else 0)
        self._filter_timer.timeout.connect(self._apply_filter)
        self.search_input.textChanged.connect(lambda _text: self._filter_timer.start())

        row = QHBoxLayout()
        self.all_btn = QPushButton('Select &All')
        self.none_btn = QPushButton('Select &None')
        describe(self.all_btn, 'Select all', 'Select every channel shown.')
        describe(self.none_btn, 'Select none', 'Clear every channel shown.')
        self.all_btn.clicked.connect(lambda: self._select_shown(Qt.CheckState.Checked))
        self.none_btn.clicked.connect(lambda: self._select_shown(Qt.CheckState.Unchecked))
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        row.addStretch(1)
        self.count_label = QLabel()
        row.addWidget(self.count_label)
        layout.addLayout(row)

        self.buttons = QDialogButtonBox()
        self.ok_btn = self.buttons.addButton(accept_text, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.model.dataChanged.connect(lambda *_args: self._count())
        self._count()

    def _apply_filter(self):
        self._filter_timer.stop()
        self.model.filter(self.search_input.text())
        if self.model.needle and not self.model.flat:
            self.tree.expandAll()

    def _select_shown(self, state):
        # A search still waiting to run decides what is shown.
        if self._filter_timer.isActive():
            self._apply_filter()
        self.model.set_all(state, shown_only=bool(self.search_input.text().strip()))
        self._count()

    def _count(self):
        selected = self.model.checked_total
        self.count_label.setText(f'{selected} of {len(self.model._plans)} selected')
        self.ok_btn.setEnabled(selected > 0)

    def chosen_keys(self):
        return self.model.chosen_keys()


def show_skipped(parent, skipped):
    lines = '\n'.join(f'{entry.name or "(no name)"}: {entry.reason}' for entry in skipped)
    box = QMessageBox(parent)
    box.setWindowTitle('Channels not added')
    box.setText('These playlist entries could not be added or are not working right now.')
    box.setDetailedText(lines)
    box.exec()


CHECK_HINT = 'Channels were imported successfully. You can close this window now; checking goes on in background.'


class ImportPlaylistDialog(QDialog):
    """One step: choose a playlist and a server, then Import."""

    def __init__(self, host, parent=None, server=None, source=None):
        super().__init__(parent)
        self._host = host
        self._server = server
        self._source = PlaylistSource.from_dict(source.to_dict()) if source is not None else None
        self._job = None
        self._skipped = []
        self._step_text = ''
        self._done_server = None
        # After Save: what to tell, and the job still giving the server the edit, if any.
        self.saved_message = ''
        self.saved_job = None
        self.setWindowTitle('Edit Source' if source is not None else 'Import Playlist')
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setAccessibleName('Import Playlist')
        self.setAccessibleDescription('Add TV channels from an M3U playlist to a server.')
        self._build()
        if self._source is not None:
            self._fill_source(self._source)
        self._setup_supervisor = getattr(host, 'builtin', None)
        if self._setup_supervisor is not None and hasattr(self._setup_supervisor, 'setup_issue'):
            self.server_combo.currentIndexChanged.connect(self._server_setup_state)
            self.server_combo.currentIndexChanged.connect(self._prepare_builtin)
            self._setup_supervisor.status_changed.connect(self._server_setup_state)
            self._setup_supervisor.ready.connect(self._server_setup_state)
            self._setup_supervisor.failed.connect(self._server_setup_state)
            self.finished.connect(self._detach_setup)
            self._server_setup_state()
            QTimer.singleShot(0, self._prepare_builtin)

    def _selected_windows_builtin(self):
        supervisor = getattr(self, '_setup_supervisor', None)
        index = self.server_combo.currentIndex()
        return (supervisor is not None and hasattr(supervisor, 'setup_issue') and
                0 <= index < len(self._targets) and self._targets[index].get('builtin'))

    def _server_setup_state(self, *_args):
        # An edit is kept without the server; a new address asks for it when saved.
        blocked = self._source is None and self._selected_windows_builtin() and not self._setup_supervisor.is_running()
        if self._job is None or not self._job.is_running():
            self.import_btn.setEnabled(not blocked)
        self.setup_btn.setVisible(bool(blocked))
        if blocked:
            self._set_status('Finish built-in server setup before importing a playlist. '
                             'You can choose another server to import there instead.')
        elif self._job is None and self._source is None:
            self._set_status('')

    def _prepare_builtin(self, *_args):
        if self._source is None and self._selected_windows_builtin() and not self._setup_supervisor.is_running():
            if self._setup_supervisor.status == 'stopped':
                self._setup_supervisor.start()

    def _open_server_setup(self):
        self._host.show_windows_backend_setup(parent=self)
        self._prepare_builtin()

    def _detach_setup(self, *_args):
        for signal in (self._setup_supervisor.status_changed, self._setup_supervisor.ready,
                       self._setup_supervisor.failed):
            try:
                signal.disconnect(self._server_setup_state)
            except (TypeError, RuntimeError):
                pass

    def event(self, event):
        # Qt sizes a window without asking wrapped text how tall it gets at the
        # window's width, so lines were squeezed and cut off. Grow to fit them.
        if event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self._fit_text)
        return super().event(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self._fit_text)

    def _fit_text(self):
        layout = self.layout()
        needed = layout.totalHeightForWidth(self.width()) if layout.hasHeightForWidth() else -1
        if needed <= 0:
            return
        self.setMinimumHeight(needed)
        if self.height() < needed:
            self.resize(self.width(), needed)

    def _build(self):
        layout = QVBoxLayout(self)
        intro = QLabel('Add TV channels from a playlist or your TV provider.')
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText('Taken from the playlist')
        layout.addWidget(buddy_label('&Name:', self.name_input))
        layout.addWidget(self.name_input)

        self.source_type_combo = QComboBox()
        self.source_type_combo.addItem('M3U playlist', 'm3u')
        self.source_type_combo.addItem('Xtream Codes', 'xc')
        if self._host.supports_portals() or (self._source is not None and self._source.source_type == 'stalker'):
            self.source_type_combo.addItem('Stalker portal', 'stalker')
        self.source_type_combo.currentIndexChanged.connect(self._source_type_changed)
        describe(self.source_type_combo, description='How channels are read from the provider.')
        layout.addWidget(buddy_label('Source &type:', self.source_type_combo))
        layout.addWidget(self.source_type_combo)

        self.location_input = QLineEdit()
        self.location_input.setPlaceholderText('https://example.com/channels.m3u')
        describe(self.location_input, description='Web address of an M3U playlist, or a playlist file.')
        self.browse_btn = QPushButton('&Browse…')
        self.browse_btn.clicked.connect(self._browse)
        describe(self.browse_btn, 'Browse', 'Choose a playlist file on this computer.')
        row = QHBoxLayout()
        row.addWidget(self.location_input, 1)
        row.addWidget(self.browse_btn)
        self.location_label = buddy_label('&Playlist:', self.location_input)
        layout.addWidget(self.location_label)
        layout.addLayout(row)

        self.mac_input = QLineEdit()
        self.mac_input.setPlaceholderText('00:1A:79:00:00:00')
        self.mac_label = buddy_label('M&AC address:', self.mac_input)
        layout.addWidget(self.mac_label)
        layout.addWidget(self.mac_input)

        self.username_input = QLineEdit()
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.username_label = buddy_label('User na&me:', self.username_input)
        self.password_label = buddy_label('Pass&word:', self.password_input)
        layout.addWidget(self.username_label)
        layout.addWidget(self.username_input)
        layout.addWidget(self.password_label)
        layout.addWidget(self.password_input)

        self.serial_input = QLineEdit()
        self.device_input = QLineEdit()
        self.device2_input = QLineEdit()
        self.device_note = QLabel(
            'Fill these in only if this account already uses them in another app. '
            'Some providers keep the first ones they get for good.'
        )
        self.device_note.setWordWrap(True)
        self._portal_widgets = [self.mac_label, self.mac_input, self.device_note]
        layout.addWidget(self.device_note)
        for text, field in (('Seria&l number:', self.serial_input), ('Device ID &1:', self.device_input),
                            ('Device ID &2:', self.device2_input)):
            field.setPlaceholderText('Optional')
            label = buddy_label(text, field)
            layout.addWidget(label)
            layout.addWidget(field)
            self._portal_widgets += [label, field]

        # Editable, with common players' agents for providers that accept only those.
        self.user_agent_combo = QComboBox()
        self.user_agent_combo.setEditable(True)
        self.user_agent_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.user_agent_combo.addItems(['', *USER_AGENT_PRESETS])
        self.user_agent_input = self.user_agent_combo.lineEdit()
        self.user_agent_input.setPlaceholderText('Optional provider user agent')
        describe(
            self.user_agent_combo,
            description='User-Agent sent to the provider and its streams. Type one or pick a common player.',
        )
        self.user_agent_label = buddy_label('User &agent:', self.user_agent_combo)
        layout.addWidget(self.user_agent_label)
        layout.addWidget(self.user_agent_combo)
        self.headers_input = QLineEdit()
        self.headers_input.setPlaceholderText('{"Referer":"https://example.com/"}')
        describe(self.headers_input, description='Optional HTTP headers as a JSON object.')
        self.headers_label = buddy_label('Other &headers:', self.headers_input)
        layout.addWidget(self.headers_label)
        layout.addWidget(self.headers_input)

        self.update_combo = QComboBox()
        self.update_combo.addItem(
            f'As in Settings ({_uncapital(update_label(self._host.playlist_updates()))})', UPDATE_SETTINGS)
        for value, label, _words in UPDATE_LABELS:
            self.update_combo.addItem(label, value)
        describe(self.update_combo, description='When the playlist is read again to add new channels and remove old ones.')
        layout.addWidget(buddy_label('Update a&utomatically:', self.update_combo))
        layout.addWidget(self.update_combo)

        self._targets = self._host.import_targets()
        self.server_combo = QComboBox()
        for server in self._targets:
            self.server_combo.addItem(server.get('name', ''))
        if self._server is not None:
            keys = [server_key(server) for server in self._targets]
            if server_key(self._server) in keys:
                self.server_combo.setCurrentIndex(keys.index(server_key(self._server)))
        describe(self.server_combo, description='The server that receives the channels.')
        server_label = buddy_label('Add channels &to:', self.server_combo)
        layout.addWidget(server_label)
        layout.addWidget(self.server_combo)
        if len(self._targets) < 2:
            server_label.hide()
            self.server_combo.hide()

        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.setup_btn = QPushButton('Set up the built-in server…')
        self.setup_btn.clicked.connect(self._open_server_setup)
        self.setup_btn.hide()
        layout.addWidget(self.setup_btn)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        describe(self.progress_bar, 'Import progress')
        layout.addWidget(self.progress_bar)
        self.hint_label = QLabel(CHECK_HINT)
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        layout.addWidget(self.hint_label)

        self.buttons = QDialogButtonBox()
        self.import_btn = self.buttons.addButton(
            '&Save' if self._source is not None else '&Import',
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.details_btn = self.buttons.addButton('&Details', QDialogButtonBox.ButtonRole.HelpRole)
        self.show_btn = self.buttons.addButton('&Show Channels', QDialogButtonBox.ButtonRole.ActionRole)
        self.close_btn = self.buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.details_btn.hide()
        self.show_btn.hide()
        self.import_btn.setDefault(True)
        self.import_btn.clicked.connect(self._start)
        self.details_btn.clicked.connect(lambda: show_skipped(self, self._skipped))
        self.show_btn.clicked.connect(self._show_channels)
        self.close_btn.clicked.connect(self.reject)
        layout.addWidget(self.buttons)
        self._source_type_changed()

    def _source_type_changed(self):
        kind = self.source_type_combo.currentData()
        portal = kind == 'stalker'
        label, example = {
            'xc': ('&Server:', 'https://provider.example:8080'),
            'stalker': ('&Portal address:', 'http://provider.example:8080/c/'),
        }.get(kind, ('&Playlist:', 'https://example.com/channels.m3u'))
        self.location_label.setText(label)
        self.location_input.setPlaceholderText(example)
        describe(self.location_input, description=(
            '' if kind != 'm3u' else 'Web address of an M3U playlist, or a playlist file.'))
        self.browse_btn.setVisible(kind == 'm3u')
        for widget in (self.username_label, self.username_input, self.password_label, self.password_input):
            widget.setVisible(kind != 'm3u')
        for field in (self.username_input, self.password_input):
            field.setPlaceholderText('Optional' if portal else '')
        for widget in self._portal_widgets:
            widget.setVisible(portal)
        for widget in (self.user_agent_label, self.user_agent_combo, self.headers_label, self.headers_input):
            widget.setVisible(not portal)

    def _fill_source(self, source):
        self.name_input.setText(source.name)
        self.update_combo.setCurrentIndex(max(self.update_combo.findData(source.update_every), 0))
        index = self.source_type_combo.findData(source.source_type)
        self.source_type_combo.setCurrentIndex(max(index, 0))
        if source.source_type == 'xc':
            base, username, password = xtream_account(source.location)
            self.location_input.setText(base)
            self.username_input.setText(username)
            self.password_input.setText(password)
        elif source.source_type == 'stalker':
            server, account = portal_account(source.location)
            self.location_input.setText(server)
            self.mac_input.setText(account['mac'])
            self.username_input.setText(account['login'])
            self.password_input.setText(account['password'])
            self.serial_input.setText(account['serial'])
            self.device_input.setText(account['device'])
            self.device2_input.setText(account['device2'])
        else:
            self.location_input.setText(source.location)
        headers = dict(source.request_headers)
        self.user_agent_input.setText(headers.pop('User-Agent', ''))
        self.headers_input.setText(json.dumps(headers, separators=(',', ':')) if headers else '')
        # Changing these means a new import: other channels, or another server.
        self.source_type_combo.setEnabled(False)
        self.server_combo.setEnabled(False)

    def _browse(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, 'Choose a Playlist', '', 'Playlists (*.m3u *.m3u8);;All files (*)'
        )
        if path:
            self.location_input.setText(path)

    def _set_status(self, message):
        announce_label(self.status_label, message)

    def _set_running(self, running):
        for widget in (
            self.name_input, self.update_combo, self.source_type_combo, self.location_input, self.browse_btn,
            self.username_input, self.password_input, self.user_agent_combo, self.headers_input,
            self.mac_input, self.serial_input, self.device_input, self.device2_input,
        ):
            widget.setEnabled(not running)
        if not running and self._source is not None:
            self.source_type_combo.setEnabled(False)
            self.server_combo.setEnabled(False)
        else:
            self.server_combo.setEnabled(not running)
        self.import_btn.setEnabled(not running)
        self.close_btn.setText('Cancel' if running else 'Close')
        self.progress_bar.setVisible(running)
        self.hint_label.hide()
        if not running and hasattr(self, '_setup_supervisor'):
            self._server_setup_state()

    def _start(self):
        if self._source is None and self._selected_windows_builtin() and not self._setup_supervisor.is_running():
            self._server_setup_state()
            return
        source_type = self.source_type_combo.currentData()
        location = self.location_input.text().strip()
        if source_type == 'xc':
            if not location or not self.username_input.text().strip() or not self.password_input.text():
                self._set_status('Enter the Xtream Codes server, username, and password.')
                return
            location = xtream_playlist_url(location, self.username_input.text(), self.password_input.text())
        if source_type == 'stalker' and location:
            if not clean_mac(self.mac_input.text()):
                self._set_status('Enter the MAC address your provider registered, such as 00:1A:79:00:00:00.')
                self.mac_input.setFocus()
                return
            location = portal_location(
                location, self.mac_input.text(), self.username_input.text(), self.password_input.text(),
                self.serial_input.text(), self.device_input.text(), self.device2_input.text(),
            )
        if not location:
            self._set_status('Enter the provider details.' if source_type != 'm3u' else 'Enter a playlist address or choose a file.')
            self.location_input.setFocus()
            return
        try:
            headers = json.loads(self.headers_input.text().strip() or '{}')
            headers = normalize_request_headers(headers, strict=True)
        except (ValueError, json.JSONDecodeError):
            self._set_status('Other headers must be a JSON object whose names and values are text.')
            self.headers_input.setFocus()
            return
        agent = self.user_agent_input.text().strip()
        if '\r' in agent or '\n' in agent:
            self._set_status('The user agent must be one line.')
            self.user_agent_input.setFocus()
            return
        if agent:
            headers['User-Agent'] = agent
        if source_type == 'stalker':
            headers = {}
        if not self._targets:
            self._set_status('Add a server first, then import the playlist.')
            return
        sources = self._host.playlist_sources()
        if self._source is not None:
            server = self._host.server_for_playlist(self._source)
            # The saved copy, which a refresh may have changed while this window was open.
            existing = next((item for item in sources if same_source(item, self._source)), self._source)
            if server is None:
                self._set_status('This playlist\'s server is no longer available.')
                return
        else:
            server = self._targets[max(self.server_combo.currentIndex(), 0)]
            if source_type == 'stalker' and not server.get('builtin'):
                self._set_status(PORTAL_NEEDS_BUILTIN)
                return
            existing = find_source(sources, location, server_key(server), source_type)
        key = server_key(server)
        if existing is not None:
            source = PlaylistSource.from_dict(existing.to_dict())
        else:
            source = PlaylistSource(unique_name(
                sources, portal_name(location) if source_type == 'stalker' else playlist_name(location), key,
            ), location, key)
        name = ' '.join(self.name_input.text().split())
        if name and name != source.name:
            others = [item for item in sources if existing is None or not same_source(item, existing)]
            if unique_name(others, name, key) != name:
                self._set_status(f'Another playlist on {server.get("name", "this server")} is already called {name}.')
                self.name_input.setFocus()
                return
        else:
            name = source.name
        update_every = self.update_combo.currentData()
        if self._source is None and existing is not None and not update_every:
            update_every = source.update_every
        source.source_type = source_type
        source.edit(name, location, normalize_request_headers(headers), update_every)
        # A new address or account is read from there; the channels stay and are updated.
        moved = self._source is not None and not same_source(existing, source)
        if moved:
            other = find_source(sources, location, key, source_type)
            if other is not None and not same_source(other, existing):
                self._set_status(f'{other.name} already reads from this address on {server.get("name", "this server")}.')
                self.location_input.setFocus()
                return
        if self._source is not None and not moved:
            self._save_edit(existing, source, server)
            return
        self.details_btn.hide()
        self.show_btn.hide()
        self.progress_bar.setRange(0, 0)
        self._set_running(True)
        self._job = PlaylistJob(
            self._host,
            source,
            server,
            replaces=existing if moved else None,
            first_import=existing is None,
            ask_commands=lambda count, name: ask_to_run_commands(self, count, name),
            choose=(lambda plans, chosen: ask_to_choose(self, plans, chosen)) if existing is None else None,
            parent=self,
        )
        self._job.status.connect(self._step)
        self._job.progress.connect(self._progress)
        self._job.checking.connect(self._checking)
        self._job.finished.connect(self._finished)
        self._job.failed.connect(self._failed)
        self._job.start()

    def _save_edit(self, existing, source, server):
        """Keep the edit now, whatever the server or an update is doing; its channels follow."""
        name = server.get('name', 'the server')
        job = self._host.save_playlist_settings(existing, source, server)
        if source.applied is None or not source.network_uuid:
            message = 'Saved.'
        elif job is None:
            message = waits_for_server(name)
        elif job.is_running():
            message = f'Saved. Updating the channels on {name}…'
        else:
            message = 'Saved. The channels take the changes when the current update ends.'
        self.saved_job = job
        self._close_saved(message)

    def _close_saved(self, message):
        """Done: the Playlists window, which opened this one, says what comes of it."""
        self._set_status(message)
        self.saved_message = message
        self.accept()

    def _step(self, message):
        self._step_text = message
        self.progress_bar.setRange(0, 0)
        self._set_status(message)

    def _progress(self, done, total):
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(done)
        self.status_label.setText(f'{self._step_text} {done} of {total}')

    def _checking(self):
        self.close_btn.setText('Close')
        self._show_check_hint()

    def _show_check_hint(self):
        self.hint_label.show()

    def _finished(self, message, skipped):
        self._set_running(False)
        self._set_status(message)
        self._skipped = list(skipped)
        self.details_btn.setVisible(bool(self._skipped))
        self._done_server = self._job.server
        self.show_btn.setVisible(not self._host.is_current_server(self._done_server))
        self._host.playlist_imported(self._done_server)
        self.close_btn.setFocus()
        if self._source is not None and not self._skipped and not self._job.result.cancelled:
            # A new address was read and works.
            self._close_saved(message)

    def _failed(self, message):
        self._set_running(False)
        self._set_status(message)

    def _show_channels(self):
        self._host.show_server(self._done_server)
        self.accept()

    def reject(self):
        if self._job is not None and self._job.is_checking():
            self._job.detach()
            self._host.keep_playlist_job(self._job)
            self._job = None
        elif self._job is not None and self._job.is_running():
            self._job.cancel()
            self._set_status('Stopping…')
            return
        super().reject()


class PlaylistsDialog(QDialog):
    """Servers on the left, the selected one's playlists on the right."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self._host = host
        self._job = None
        self._stopping = None
        # One entry per server row: the server, or None for playlists whose server was removed.
        self._servers = []
        self.setWindowTitle('Playlists')
        self.setModal(True)
        self.setMinimumSize(720, 420)
        self.setAccessibleName('Playlists')
        self.setAccessibleDescription(
            'Servers on the left, the playlists imported to the selected server on the right. '
            'Refresh or remove them.'
        )
        layout = QVBoxLayout(self)
        columns = QHBoxLayout()
        columns.setSpacing(12)
        layout.addLayout(columns, 1)

        left = QWidget()
        left.setFixedWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.server_list = QListWidget()
        self.server_list.setItemDelegate(TwoLineDelegate(self.server_list))
        describe(self.server_list, 'Servers', 'Choose a server to see the playlists imported to it.')
        left_layout.addWidget(buddy_label('&Servers:', self.server_list))
        left_layout.addWidget(self.server_list, 1)
        columns.addWidget(left)

        self.detail_panel = QFrame()
        self.detail_panel.setFrameShape(QFrame.Shape.StyledPanel)
        detail = QVBoxLayout(self.detail_panel)
        detail.setContentsMargins(16, 14, 16, 14)
        detail.setSpacing(10)
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(2)
        self.title_label = QLabel()
        title_font = QFont(self.title_label.font())
        title_font.setBold(True)
        if title_font.pointSizeF() > 0:
            title_font.setPointSizeF(title_font.pointSizeF() + 2)
        self.title_label.setFont(title_font)
        heading.addWidget(self.title_label)
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        heading.addWidget(self.count_label)
        header.addLayout(heading, 1)
        self.refresh_btn = QPushButton('&Refresh')
        self.choose_btn = QPushButton('&Choose Channels…')
        self.edit_btn = QPushButton('&Edit…')
        self.health_btn = QPushButton('Check Res&ults…')
        self.remove_btn = QPushButton('Re&move')
        describe(self.refresh_btn, 'Refresh', 'Read the playlist again and update its channels.')
        describe(self.choose_btn, 'Choose channels', 'Choose which channels of the playlist are added.')
        describe(self.edit_btn, 'Edit', 'Change the name, address, account, and automatic updates.')
        describe(self.health_btn, 'Check results', 'Show which channels did not work in the last check.')
        describe(self.remove_btn, 'Remove', 'Remove the playlist and its channels from the server.')
        self.refresh_btn.clicked.connect(lambda: self._run(remove=False))
        self.choose_btn.clicked.connect(lambda: self._run(remove=False, choose=True))
        self.edit_btn.clicked.connect(self._edit_source)
        self.health_btn.clicked.connect(self._show_health)
        self.remove_btn.clicked.connect(self._confirm_remove)
        detail.addLayout(header)
        # In a row of their own: beside the server's name they were squeezed and their text cut off.
        actions = QHBoxLayout()
        for button in (self.refresh_btn, self.choose_btn, self.edit_btn, self.health_btn, self.remove_btn):
            button.setMinimumWidth(button.sizeHint().width())
            actions.addWidget(button)
        actions.addStretch(1)
        detail.addLayout(actions)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        detail.addWidget(separator)

        self.playlist_list = QListWidget()
        self.playlist_list.setItemDelegate(TwoLineDelegate(self.playlist_list))
        self.playlist_list.setIconSize(QSize(10, 10))
        describe(self.playlist_list, 'Playlists', 'Playlists imported to the selected server.')
        self.playlist_label = buddy_label('&Playlists:', self.playlist_list)
        detail.addWidget(self.playlist_label)
        detail.addWidget(self.playlist_list, 1)
        self.empty_label = QLabel()
        self.empty_label.setWordWrap(True)
        detail.addWidget(self.empty_label)
        self.health_label = QLabel()
        self.health_label.setWordWrap(True)
        describe(self.health_label, 'Channel check')
        detail.addWidget(self.health_label)
        self.account_label = QLabel()
        self.account_label.setWordWrap(True)
        describe(self.account_label, 'Subscription')
        detail.addWidget(self.account_label)
        detail.addStretch(0)

        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        detail.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        describe(self.progress_bar, 'Progress')
        detail.addWidget(self.progress_bar)
        self.hint_label = QLabel(CHECK_HINT)
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        detail.addWidget(self.hint_label)

        footer = QHBoxLayout()
        self.import_btn = QPushButton('+ &Import Playlist…')
        describe(self.import_btn, 'Import playlist', 'Add channels from a playlist to the selected server.')
        self.import_btn.clicked.connect(self._import)
        footer.addWidget(self.import_btn)
        footer.addStretch(1)
        detail.addLayout(footer)
        columns.addWidget(self.detail_panel, 1)

        self.buttons = QDialogButtonBox()
        self.close_btn = self.buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.close_btn.clicked.connect(self.reject)
        layout.addWidget(self.buttons)

        # The fixed minimum above would let the row of buttons overlap; its width depends on the font.
        self.setMinimumWidth(max(self.minimumWidth(), layout.minimumSize().width()))
        self.resize(self.minimumWidth(), 560)

        self.server_list.currentRowChanged.connect(lambda _row: self._show_server())
        self.playlist_list.currentRowChanged.connect(lambda _row: self._sync_buttons())
        self.playlist_list.itemDoubleClicked.connect(lambda _item: self.edit_btn.click())
        self._load()
        # Updates started elsewhere (at startup, from Settings, or by an import
        # window that was closed) end on their own; follow them.
        self._busy_timer = QTimer(self)
        self._busy_timer.timeout.connect(self._follow_busy)
        self._busy_timer.start(BUSY_POLL_MS)

    def _load(self):
        """List the servers, keeping the selected one."""
        previous = self._selected_server_key()
        sources = self._host.playlist_sources()
        self._servers = list(self._host.import_targets())
        if any(self._host.server_for_playlist(source) is None for source in sources):
            self._servers.append(None)
        self.server_list.blockSignals(True)
        self.server_list.clear()
        row = -1
        for index, server in enumerate(self._servers):
            count = len(self._sources_for(server, sources))
            name = server.get('name', '') if server else REMOVED_SERVERS
            item = QListWidgetItem(name)
            item.setData(STATUS_ROLE, _playlists(count).capitalize() if count else 'No playlists')
            set_item_access(item, f'{name}, {_playlists(count)}')
            self.server_list.addItem(item)
            key = self._key(server)
            if key == previous or (previous is None and row < 0 and server and self._host.is_current_server(server)):
                row = index
        if row < 0 and self._servers:
            row = 0
        self.server_list.setCurrentRow(row)
        self.server_list.blockSignals(False)
        self._show_server()

    @staticmethod
    def _key(server):
        return server_key(server) if server is not None else ''

    def _selected_server_key(self):
        row = self.server_list.currentRow()
        return self._key(self._servers[row]) if 0 <= row < len(self._servers) else None

    def _selected_server(self):
        row = self.server_list.currentRow()
        return self._servers[row] if 0 <= row < len(self._servers) else None

    def _sources_for(self, server, sources=None):
        sources = self._host.playlist_sources() if sources is None else sources
        if server is None:
            return [source for source in sources if self._host.server_for_playlist(source) is None]
        key = server_key(server)
        return [source for source in sources if source.server == key]

    def _show_server(self):
        """Fill the right side with the selected server's playlists."""
        row = self.server_list.currentRow()
        server = self._selected_server()
        has_row = 0 <= row < len(self._servers)
        selected = self.playlist_list.currentRow()
        self.playlist_list.clear()
        sources = self._sources_for(server) if has_row else []
        for source in sources:
            item = QListWidgetItem()
            # The source itself, not a dict: reading a dict back copied its whole channel map, every second.
            item.setData(Qt.ItemDataRole.UserRole, source)
            self._show_state(item, source)
            self.playlist_list.addItem(item)
        if sources:
            self.playlist_list.setCurrentRow(min(max(selected, 0), len(sources) - 1))
        if not has_row:
            self.title_label.setText('No servers')
            self.count_label.setText('Add a server in Server Management first.')
        elif server is None:
            self.title_label.setText(REMOVED_SERVERS)
            self.count_label.setText('Their server is no longer in the list. Remove forgets them.')
        else:
            self.title_label.setText(server.get('name', ''))
            self.count_label.setText(_playlists(len(sources)).capitalize())
        empty = not sources
        self.playlist_label.setVisible(not empty)
        self.playlist_list.setVisible(not empty)
        self.empty_label.setText('No playlists yet. Use Import Playlist to add channels from one.')
        self.empty_label.setVisible(empty and server is not None and has_row)
        self._sync_buttons()

    def _state(self, source):
        """``(color, words)`` for the line under a playlist's name."""
        job = self._job
        if job is None or not job.is_running() or not same_source(job.source, source):
            job = self._host.playlist_job(source)
        if job is not None:
            return BUSY_COLOR, _sentence(job.activity())
        if self._host.is_playlist_busy(source):
            return BUSY_COLOR, 'Updating…'
        state, words = account_state(vars(source), time.time())
        if state in ACCOUNT_COLORS:
            return ACCOUNT_COLORS[state], _sentence(words)
        count = len(source.muxes)
        if not count:
            return IDLE_COLOR, 'No channels yet'
        channels = '1 channel' if count == 1 else f'{count:,} channels'
        every = source.update_every or self._host.playlist_updates()
        updates = next((words for value, _label, words in UPDATE_LABELS if value == every), '')
        return OK_COLOR, f'{channels}, {updates}' if updates else channels

    def _show_state(self, item, source):
        color, words = self._state(source)
        if item.data(STATUS_ROLE) == words and item.text() == source.name:
            return
        item.setText(source.name)
        item.setData(STATUS_ROLE, words)
        item.setIcon(QIcon(status_dot(color)))
        set_item_access(item, f'{source.name}, {words}')

    def _follow_busy(self):
        for row in range(self.playlist_list.count()):
            item = self.playlist_list.item(row)
            self._show_state(item, item.data(Qt.ItemDataRole.UserRole))
        self._sync_buttons()

    def _selected(self):
        item = self.playlist_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _sync_buttons(self):
        source = self._selected()
        running = (self._job is not None and self._job.is_running()) or self._stopping is not None
        busy = source is not None and self._host.is_playlist_busy(source)
        has_server = source is not None and self._host.server_for_playlist(source) is not None
        self.refresh_btn.setEnabled(not running and not busy and has_server)
        self.choose_btn.setEnabled(not running and not busy and has_server)
        self.edit_btn.setEnabled(not running and has_server)
        checked = source is not None and bool(source.health or source.health_totals)
        self.health_btn.setEnabled(not running and checked)
        self.health_btn.setToolTip(
            'Show which channels did not work in the last check' if checked or source is None
            else 'Nothing to show yet. Check the channels in Settings → Channels.')
        self.remove_btn.setEnabled(not running and source is not None)
        self.refresh_btn.setToolTip('This playlist is being updated.' if busy and not running else '')
        self.playlist_list.setEnabled(not running)
        self.server_list.setEnabled(not running)
        self.import_btn.setEnabled(not running and self._selected_server() is not None)
        # A removal is not a check: the health of channels on their way out would read as one.
        removing = self._stopping is not None or (
            running and self._job is not None and self._job.action == PlaylistJob.REMOVE
        )
        self.health_label.setText(f'Channel check: {health_text(source)}' if source is not None else '')
        self.health_label.setVisible(source is not None and not removing)
        words = account_state(vars(source), time.time())[1] if source is not None else ''
        self.account_label.setText(f'Subscription: {words}' if words else '')
        self.account_label.setVisible(bool(words) and not removing)

    def _show_health(self):
        source = self._selected()
        if source is None or not (source.health or source.health_totals):
            return
        CheckResultsDialog(source, self).exec()

    def _import(self):
        server = self._selected_server()
        if server is None:
            return
        ImportPlaylistDialog(self._host, self, server=server).exec()
        self._load()

    def _edit_source(self):
        source = self._selected()
        server = self._host.server_for_playlist(source) if source is not None else None
        if source is None or server is None:
            return
        editor = ImportPlaylistDialog(self._host, self, server=server, source=source)
        editor.exec()
        self._load()
        self._follow_edit(editor.saved_message, editor.saved_job, server)

    def _follow_edit(self, message, job, server):
        if not message:
            return
        announce_label(self.status_label, message)
        self._edited_server = server.get('name', 'the server')
        if job is not None and job.is_running():
            job.finished.connect(self._edit_sent)
            job.failed.connect(self._edit_waits)

    def _edit_sent(self, message, _skipped):
        announce_label(self.status_label, message)

    def _edit_waits(self, _message):
        announce_label(self.status_label, waits_for_server(self._edited_server))

    def _confirm_remove(self):
        source = self._selected()
        if source is None:
            return
        if self._host.server_for_playlist(source) is None:
            self._host.forget_playlist_source(source.to_dict())
            self._load()
            return
        busy = self._host.is_playlist_busy(source)
        question = (
            f'{source.name} is being updated. Stop the update and remove its channels?' if busy
            else f'Remove the channels from {source.name}?'
        )
        answer = QMessageBox.question(
            self,
            'Remove Playlist',
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.hint_label.hide()
        if not busy:
            self._run(remove=True)
            return
        job = self._host.stop_playlist_job(source)
        if job is None:
            announce_label(self.status_label, BUSY)
            return
        self._stopping = job
        announce_label(self.status_label, 'Stopping the update…')
        job.finished.connect(lambda *_args: self._stopped(source))
        job.failed.connect(lambda *_args: self._stopped(source))
        self._sync_buttons()

    def _stopped(self, source):
        if self._stopping is None:
            return
        self._stopping = None
        # The stopped job saved the playlist's latest state; remove that one.
        current = find_source(
            self._host.playlist_sources(), source.location, source.server, source.source_type
        )
        self._load()
        if current is not None:
            self._run(remove=True, source=current)

    def _run(self, remove, source=None, choose=False):
        source = source or self._selected()
        server = self._host.server_for_playlist(source) if source is not None else None
        if server is None:
            return
        action = PlaylistJob.REMOVE if remove else PlaylistJob.SYNC
        ask = (lambda plans, chosen: ask_to_choose(self, plans, chosen, '&Save')) if choose else None
        self._job = PlaylistJob(self._host, source, server, choose=ask, action=action, parent=self)
        self._job.status.connect(lambda message: announce_label(self.status_label, message))
        self._job.progress.connect(self._progress)
        self._job.checking.connect(self._show_check_hint)
        self._job.finished.connect(self._finished)
        self._job.failed.connect(self._failed)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self._job.start()
        self._sync_buttons()

    def _show_check_hint(self):
        self.hint_label.show()

    def _progress(self, done, total):
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(done)

    def _finished(self, message, _skipped):
        self.progress_bar.hide()
        self.hint_label.hide()
        announce_label(self.status_label, message)
        self._host.playlist_imported(self._job.server)
        self._load()

    def _failed(self, message):
        self.progress_bar.hide()
        self.hint_label.hide()
        announce_label(self.status_label, message)
        self._sync_buttons()

    def reject(self):
        if self._job is not None and self._job.is_checking():
            self._job.detach()
            self._host.keep_playlist_job(self._job)
            self._job = None
        elif self._job is not None and self._job.is_running():
            self._job.cancel()
            announce_label(self.status_label, 'Stopping…')
            return
        super().reject()
