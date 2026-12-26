"""Playlists imported into a TVHeadend server: the job that writes, checks and removes one."""

from __future__ import annotations
import time
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget

try:
    from .a11y import describe, explain
    from .source_form import SourceForm
    from .core.playlist import AccountError, load_playlist, load_xtream, read_account, xtream_guide_url
    from .core.tvheadend import (
        check_message, error_message, ffmpeg_for_server, health_counts, NETWORK_GONE, plan_channels, playlist_commands,
        remove_playlist, rename_playlist, result_message, show_all_channels, sync_playlist, SyncResult, TvhAdmin,
        update_provider, wait_for_checks,
    )
    from .core.playlist_source import JobAction, PlaylistSource, chosen_plans
    from .core.errors import PlaylistError, TvhError
    from .core.stalker import load_portal
    from .core.xmltv import is_local_server, load_guide
    from .playlist_dialogs import BUSY, _Task, show_skipped, waits_for_server
except ImportError:
    from a11y import describe, explain
    from source_form import SourceForm
    from core.playlist import AccountError, load_playlist, load_xtream, read_account, xtream_guide_url
    from core.tvheadend import (
        check_message, error_message, ffmpeg_for_server, health_counts, NETWORK_GONE, plan_channels, playlist_commands,
        remove_playlist, rename_playlist, result_message, show_all_channels, sync_playlist, SyncResult, TvhAdmin,
        update_provider, wait_for_checks,
    )
    from core.playlist_source import JobAction, PlaylistSource, chosen_plans
    from core.errors import PlaylistError, TvhError
    from core.stalker import load_portal
    from core.xmltv import is_local_server, load_guide
    from playlist_dialogs import BUSY, _Task, show_skipped, waits_for_server


PORTAL_NOT_REACHED = 'The built-in server is not ready for Stalker portals. Restart TVHplayer and try again.'
PORTAL_NEEDS_BUILTIN = 'Channels from a Stalker portal can only be added to the built-in server.'
NONE_CHOSEN = 'None of the channels you selected are in this playlist any more. Use Select Channels to pick others.'
# How often a running stream test saves the verdicts it has so far.
VERDICT_SAVE_SECONDS = 30
NOT_CHECKED = 'The channels have not been checked yet.'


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


class PlaylistJob(QObject):
    """Read a playlist and write its channels to one server, or remove them.

    ``host`` is the main window. It starts the built-in server when needed,
    saves the playlist source, reloads its channel list while channels change,
    and makes sure one playlist is updated by one job at a time.
    ``ask_commands(count, server_name)`` decides whether programs named in the
    playlist may run; without it the saved choice is used.
    ``choose(plans, source)`` lets the user choose the channels to add and
    returns False to stop; without it the saved choice is used. It may return
    ``LATER`` and give the answer with ``answer_choice`` once the user is done.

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

    SYNC, REMOVE, CHECK, SHOW, SAVE = JobAction.SYNC, JobAction.REMOVE, JobAction.CHECK, JobAction.SHOW, JobAction.SAVE
    LATER = object()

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
        # What stopped it, and whether it had begun to change the server by then.
        self.error = None
        self.wrote = False
        self._choosing = False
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
        # Nothing runs while the user chooses, so nothing would notice.
        self.answer_choice(False)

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

        def read(_task):
            playlist = load_portal(
                portal, lambda cmd: helper.address(state_id, cmd), state_id, cancelled=lambda: self._cancelled)
            if not helper.wait_reached(lambda: self._cancelled) and not self._cancelled:
                raise PlaylistError(PORTAL_NOT_REACHED)
            return playlist

        self._run(read, self._loaded)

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
        if self._choose is not None and self._plans:
            answer = self._choose(self._plans, self.source)
            if answer is self.LATER:
                self._choosing = True
                return
            if not answer:
                self._stop_with('Nothing was changed.')
                return
        self._add()

    def answer_choice(self, go_on):
        """The user chose the channels, or with False wants none of it."""
        if not self._choosing:
            return
        self._choosing = False
        if not go_on or self._cancelled:
            self._stop_with('Nothing was changed.')
            return
        self._add()

    def _add(self):
        self.wrote = True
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
        if not result.cancelled:
            # This login may change the server: automatic updates use it too.
            self.source.login = self.server.get('id') or ''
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
        self.source.login = self.server.get('id') or ''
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
        self.error = exc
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


def save_edit(host, existing, source, server):
    """Keep an edit now, whatever the server or an update is doing; its channels follow.

    Returns what to tell, and the job that gives it to the server, if any.
    """
    name = server.get('name', 'the server')
    job = host.save_playlist_settings(existing, source, server)
    if source.applied is None or not source.network_uuid:
        return 'Saved.', job
    if job is None:
        return waits_for_server(name), job
    if job.is_running():
        return f'Saved. Updating the channels on {name}…', job
    return 'Saved. The channels take the changes when the current update ends.', job


class SourceEditor(QWidget):
    """Change a saved IPTV source, on its page in TV Sources.

    A change of name or account is saved at once and given to the server
    afterwards. A new address is read first, and replaces the old one only
    when it works.
    """

    # The edit was kept: see ``saved_message``, ``saved_job`` and ``saved_source``.
    saved = pyqtSignal()
    # Nothing more to do here.
    closed = pyqtSignal()
    running_changed = pyqtSignal()

    def __init__(self, host, source, server=None, parent=None):
        super().__init__(parent)
        self._host = host
        self._job = None
        self._skipped = []
        self._step_text = ''
        # After Save: what to tell, the source as it is now, and the job still giving the server the edit, if any.
        self.saved_message = ''
        self.saved_source = None
        self.saved_job = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.form = SourceForm(host, source, server=server, parent=self)
        layout.addWidget(self.form)
        self.status_label = self.form.status_label
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        describe(self.progress_bar, 'Progress')
        layout.addWidget(self.progress_bar)
        self.details_btn = QPushButton('D&etails')
        explain(self.details_btn, 'See which channels were not added, and why')
        self.details_btn.hide()
        self.close_btn = QPushButton('Cancel')
        self.save_btn = QPushButton('&Save')
        self.save_btn.setProperty('primary', True)
        row = QHBoxLayout()
        row.addWidget(self.form.more_btn)
        row.addWidget(self.details_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        row.addWidget(self.save_btn)
        layout.addLayout(row)
        for button in (self.details_btn, self.close_btn, self.save_btn):
            button.setAutoDefault(False)
        self.save_btn.clicked.connect(self._start)
        self.details_btn.clicked.connect(lambda: show_skipped(self.window(), self._skipped))
        self.close_btn.clicked.connect(self.cancel)
        for field in self.form.findChildren(QLineEdit):
            field.returnPressed.connect(self.save_btn.click)

    def is_running(self):
        return self._job is not None and self._job.is_running()

    def _set_running(self, running):
        self.form.setEnabled(not running)
        self.form.more_btn.setEnabled(not running)
        self.save_btn.setEnabled(not running)
        self.progress_bar.setVisible(running)

    def _start(self):
        request = self.form.read()
        if request is None:
            return
        if not request.moved:
            self._save_edit(request)
            return
        self.details_btn.hide()
        self.progress_bar.setRange(0, 0)
        self._set_running(True)
        self._job = PlaylistJob(
            self._host, request.source, request.server, replaces=request.existing,
            ask_commands=lambda count, name: ask_to_run_commands(self.window(), count, name), parent=self,
        )
        self._job.status.connect(self._step)
        self._job.progress.connect(self._progress)
        self._job.finished.connect(self._finished)
        self._job.failed.connect(self._failed)
        self._job.start()
        self.running_changed.emit()

    def _save_edit(self, request):
        message, self.saved_job = save_edit(self._host, request.existing, request.source, request.server)
        self._close_saved(message, request.source)

    def _close_saved(self, message, source):
        """Done: the page says what comes of it."""
        self.form.say(message)
        self.saved_message, self.saved_source = message, source
        self.saved.emit()
        self.closed.emit()

    def _step(self, message):
        self._step_text = message
        self.progress_bar.setRange(0, 0)
        self.form.say(message)

    def _progress(self, done, total):
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(done)
        self.status_label.setText(f'{self._step_text} {done} of {total}')

    def _finished(self, message, skipped):
        self._set_running(False)
        self.form.say(message)
        self._skipped = list(skipped)
        self.details_btn.setVisible(bool(self._skipped))
        self._host.playlist_imported(self._job.server)
        self.running_changed.emit()
        if not self._skipped and not self._job.result.cancelled:
            # A new address was read and works.
            self._close_saved(message, self._job.source)
            return
        # It is the source now all the same; the form stays for what there is to see.
        self.close_btn.setText('Close')
        self.saved_message, self.saved_source = message, self._job.source
        self.saved.emit()

    def _failed(self, message):
        self._set_running(False)
        self.form.say(message, failed=True)
        self.running_changed.emit()

    def cancel(self):
        """Close the editor. One that reads a new address is told to stop first."""
        if self.is_running():
            self._job.cancel()
            self.form.say('Stopping…')
            return
        self.closed.emit()
