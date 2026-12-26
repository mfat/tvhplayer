"""What the main window does for the built-in server: start, setup, download, name servers and log.

A part of ``MainWindow``, in a file of its own so that a build can leave it out.
"""

from PyQt6.QtWidgets import QDialog, QApplication
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
import time

try:
    from .core.tvheadend import create_backend
    from .server_ui import BuiltinLogDialog
    from .local_server import (
        builtin_config_dir, create_supervisor, windows_backend_dir, windows_backend_offer, windows_download_root,
        windows_image_dir,
    )
    from .core.saved_servers import apply_builtin_endpoint, find_builtin_server
    from .core.models import PROTOCOL_HTTP
    from .core.saved_servers import is_builtin_server
except ImportError:
    from core.tvheadend import create_backend
    from server_ui import BuiltinLogDialog
    from local_server import (
        builtin_config_dir, create_supervisor, windows_backend_dir, windows_backend_offer, windows_download_root,
        windows_image_dir,
    )
    from core.saved_servers import apply_builtin_endpoint, find_builtin_server
    from core.models import PROTOCOL_HTTP
    from core.saved_servers import is_builtin_server


class BuiltinWindow:
    def _read_builtin_entries(self, server):
        """Runs on the fetch thread."""
        backend = None
        entries = None
        try:
            # Over HTTP: an HTSP connection first sends every channel, which
            # took the app most of a second for 50000 channels, every 30 seconds.
            backend = create_backend(dict(server, protocol=PROTOCOL_HTTP))
            entries = backend.list_dvr_entries()
        except Exception as exc:
            print(f"Debug: Could not read the built-in server's recordings: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
        try:
            self._builtin_entries_read.emit(entries)
        except RuntimeError:
            pass

    def _on_builtin_entries_read(self, entries):
        self._builtin_entries_fetching = False
        if entries is not None:
            self._builtin_entries = list(entries)
        self._sync_awake()

    def _builtin_shutdown_finished(self):
        print(f'Debug: Shutdown: built-in backend took '
              f'{time.monotonic() - self._shutdown_backend_started_at:.3f}s')
        self.builtin.shutdown_finished.disconnect(self._builtin_shutdown_finished)
        self._finish_close_resources()
        self.close()
        self._quit_after_close()

    def _builtin_credentials(self):
        supervisor = getattr(self, 'builtin', None)
        if supervisor is None:
            return '', ''
        return supervisor.username, supervisor.password

    def _on_builtin_ready(self, http_port, htsp_port):
        self.servers = apply_builtin_endpoint(
            self.servers, http_port, htsp_port, *self._builtin_credentials()
        )
        self.config['builtin_http_port'] = http_port
        self.config['builtin_htsp_port'] = htsp_port
        # Setup is over; should the server need it again, that is news.
        self.config['setup_window_shown'] = 0
        self.config['portal_port'] = getattr(self.builtin, 'portal_port', 0) or self.config['portal_port']
        # Only the built-in server's connection is out of date. Another server's
        # holds its channel list: dropped, the next request opened a new one
        # whose fresh start emptied the list, and nothing loaded it again.
        if is_builtin_server(self.current_server()):
            self.close_backend()
            self.fetch_channels()
        self._load_guides_after_start(find_builtin_server(self.servers))
        if (self.builtin is not None and hasattr(self.builtin, 'applied_recordings_dir')
                and self.builtin.recordings_dir
                and self.builtin.applied_recordings_dir != self.builtin.recordings_dir):
            self.statusbar.showMessage(
                'The built-in server is available, but its recordings folder could not be applied. '
                'Check the folder in Settings before recording.'
            )

    def _on_builtin_failed(self, message):
        print(f"Debug: Built-in server failed: {message}")
        if self.background.hidden:
            self.background.show_window()
        if getattr(self.builtin, 'disabled', False):
            self.config['builtin_autostart'] = False
            self.save_config()
        windows_problem = hasattr(self.builtin, 'setup_checks')
        issue = getattr(self.builtin, 'setup_issue', None)
        step = self._builtin_setup_step(issue.action) if issue is not None else None
        self.statusbar.showMessage(step[0] if step else
                                   'The built-in server needs attention.' if windows_problem else message)
        if is_builtin_server(self.current_server()) and not self._channels:
            if windows_problem:
                self._show_builtin_problem()
            else:
                self._show_channel_state(message, retry=True)
        if (getattr(self.builtin, 'setup_issue', None) is not None
                and self.builtin.setup_issue.action != 'download'
                and not getattr(self.builtin, 'disabled', False) and is_builtin_server(self.current_server())):
            self._offer_windows_backend_setup()

    def _create_builtin(self):
        self.builtin = create_supervisor(
            self._builtin_binary,
            builtin_config_dir(self.config_dir),
            self.config['builtin_http_port'],
            self.config['builtin_htsp_port'],
        )
        folder = self.local_recording_dir()
        if self.can_record_in(folder):
            self.builtin.recordings_dir = folder
        self.builtin.padding = self.recording_padding()
        if hasattr(self.builtin, 'portals'):
            self.builtin.portal_port = self.config['portal_port']
            self.builtin.portals.set_accounts(self.config.get('playlists'))
        if getattr(self.builtin, 'uses_wslc', False):
            self.builtin.extra_dns = (
                self.config['wslc_extra_dns_address'] if self.config['wslc_extra_dns'] else '')
        self.builtin.ready.connect(self._on_builtin_ready)
        self.builtin.failed.connect(self._on_builtin_failed)
        self.builtin.status_changed.connect(self._on_builtin_phase, Qt.ConnectionType.QueuedConnection)
        if hasattr(self.builtin, 'setup_progress'):
            self.builtin.setup_progress.connect(self._on_builtin_progress)

    def builtin_offer(self):
        """What there is to download for a built-in server that the user does not have, or None."""
        return windows_backend_offer() if self.builtin is None else None

    def show_backend_download(self):
        """Ask whether to download the built-in server, or a newer one for this version."""
        dialog = self._backend_download
        if dialog is None:
            offer = windows_backend_offer()
            if offer is None:
                return None
            try:
                from .local_server import BackendDownloadDialog
            except ImportError:
                from local_server import BackendDownloadDialog
            dialog = self._backend_download = BackendDownloadDialog(
                offer, windows_download_root(), windows_backend_dir(), self, update=self.builtin is not None)
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            dialog.finished.connect(self._backend_download_closed)
        dialog.show()
        dialog.raise_()
        return dialog

    def _backend_download_closed(self, result):
        dialog, self._backend_download = self._backend_download, None
        dialog.deleteLater()
        if result != QDialog.DialogCode.Accepted or self._closing:
            return
        if self.builtin is not None:
            self.builtin.backend_dir = windows_image_dir()
            if is_builtin_server(self.current_server()):
                self.fetch_channels()
            else:
                self.builtin.start()
            return
        self._create_builtin()
        self._apply_servers(self.servers)
        # Shown, it is started, and says what Windows still needs for it.
        self.server_combo.setCurrentIndex(self.servers.index(find_builtin_server(self.servers)))

    def _offer_windows_backend_setup(self, restarted=0):
        """Open the setup window without being asked: once, and once more after the restart an install needs.

        The channel list and Add Source show the same step with a button, so a
        window that was closed does not come back until it is asked for.
        """
        shown = self.config.get('setup_window_shown') or 0
        if shown and (not restarted or restarted == shown):
            return
        self.config['setup_window_shown'] = restarted or 1
        self.save_config()
        self.show_windows_backend_setup()

    @staticmethod
    def _builtin_setup_step(action):
        try:
            from .local_server import setup_step
        except ImportError:
            from local_server import setup_step
        return setup_step(action)

    def _show_builtin_problem(self):
        try:
            from .local_server import failed_checks
        except ImportError:
            from local_server import failed_checks
        issue = getattr(self.builtin, 'setup_issue', None)
        action = issue.action if issue else ('bios' if getattr(self.builtin, 'disabled', False) else 'diagnose')
        rows = getattr(self.builtin, 'setup_checks', []) or failed_checks([], action)
        try:
            from .local_server import problem_summary
        except ImportError:
            from local_server import problem_summary
        diagnostic = getattr(self.builtin, 'last_error', '')
        summary = problem_summary(diagnostic) if diagnostic and action == 'diagnose' else 'The built-in server needs attention'
        step = self._builtin_setup_step(action) if issue else None
        if step:
            summary = '\n\n'.join(step)
        self._show_channel_state(summary,
                                 retry=not getattr(self.builtin, 'disabled', False))
        self.channel_state.checklist.set_checks(rows, setup=action if step else None)
        self.channel_state.checklist.set_diagnostics(getattr(self.builtin, 'last_error', ''))
        self.channel_state.checklist.show()

    def _on_builtin_progress(self, message):
        if is_builtin_server(self.current_server()) and not self._channels:
            self._show_channel_state('Loading channels', busy=True)
            self.statusbar.showMessage(message)

    def _fix_builtin_setup(self, action):
        if action == 'download':
            self.show_backend_download()
            return
        dialog = self.show_windows_backend_setup()
        if action in ('install', 'update', 'repair'):
            dialog._fix(action)

    def _on_builtin_phase(self, phase):
        if (self.builtin is not None and self.builtin.status == phase
                and phase in ('stopped', 'failed') and self.background.hidden):
            self.background.show_window()
        if self.builtin is None or self.builtin.status != phase or not is_builtin_server(self.current_server()):
            return
        if phase == 'installing':
            if not self._channels:
                self._show_channel_state('Loading channels', busy=True)
        elif phase == 'stopping':
            self._show_channel_state('Stopping the built-in server…', busy=True)
        elif phase == 'stopped':
            self._show_channel_state('The built-in server is stopped.', retry=True)
            self.statusbar.showMessage('The built-in server is stopped.')

    def _resume_windows_backend_setup(self):
        if self.background.hidden:
            self.background.deferred_backend_setup = True
            return
        if getattr(self.builtin, 'disabled', False):
            return
        try:
            from .local_server import pending_setup, restart_still_required
        except ImportError:
            from local_server import pending_setup, restart_still_required
        # An unfinished setup is remembered. Someone who uses another server was
        # asked to install WSL at every start, with no way to say no.
        if not is_builtin_server(self.current_server()) and not self.config.get('builtin_autostart'):
            return
        pending = None if self.builtin.is_running() else pending_setup(self.builtin.config_dir)
        if pending:
            restarted = (pending.get('stage') == 'restart_required'
                         and not restart_still_required(self.builtin.config_dir))
            self._offer_windows_backend_setup((pending.get('boot_time') or 1) if restarted else 0)
            self.builtin.start()

    def show_windows_backend_setup(self, parent=None):
        issue = getattr(self.builtin, 'setup_issue', None)
        if issue is not None and issue.action == 'download' and self.show_backend_download() is not None:
            return self._backend_download
        parent = parent or QApplication.activeModalWidget() or self
        if getattr(self, '_windows_setup_dialog', None) is not None:
            if parent is not None and self._windows_setup_dialog.parentWidget() is not parent:
                dialog = self._windows_setup_dialog
                dialog.setParent(parent, dialog.windowFlags())
                dialog.show()
            self._windows_setup_dialog.raise_()
            return self._windows_setup_dialog
        try:
            from .local_server import WindowsBackendSetup
        except ImportError:
            from local_server import WindowsBackendSetup
        dialog = WindowsBackendSetup(self.builtin, parent or self)
        self._windows_setup_dialog = dialog
        def closed(_result):
            self._windows_setup_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(closed)
        dialog.show()
        return dialog

    def _set_builtin_autostart(self, checked):
        self.config['builtin_autostart'] = bool(checked)
        self.save_config()

    def open_builtin_web(self):
        supervisor = getattr(self, 'builtin', None)
        if supervisor is None or not supervisor.is_running():
            self.statusbar.showMessage("The built-in server is not running.")
            return
        # Access control is off (--noacl); the loopback URL needs no login.
        QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{supervisor.http_port}/"))

    def _offer_channel_setup(self):
        if self._closing:
            return
        if self.background.hidden:
            self.background.deferred_setup = True
            return
        if (is_builtin_server(self.current_server()) and not self._channels
                and not self.config.get('setup_dismissed')):
            self.show_add_source(automatic=True)

    def extra_dns_enabled(self):
        return bool(self.config.get('wslc_extra_dns'))

    def extra_dns_address(self):
        return self.config.get('wslc_extra_dns_address') or ''

    def set_extra_dns(self, enabled, address):
        """Save an extra WSLc DNS server. It is used the next time the server starts."""
        try:
            from .local_server import canonical_dns_address, DnsAddressError
        except ImportError:
            from local_server import canonical_dns_address, DnsAddressError
        enabled = bool(enabled)
        text = '' if address is None else str(address)
        if enabled:
            stored = canonical_dns_address(text)
        else:
            try:
                stored = canonical_dns_address(text) if text.strip() else self.extra_dns_address()
            except DnsAddressError:
                stored = self.extra_dns_address()
        self.config['wslc_extra_dns'] = bool(enabled and stored)
        if stored:
            self.config['wslc_extra_dns_address'] = stored
        elif not enabled:
            self.config['wslc_extra_dns_address'] = ''
        self.save_config()
        if getattr(self.builtin, 'uses_wslc', False):
            self.builtin.extra_dns = stored if self.config['wslc_extra_dns'] else ''
        return self.config['wslc_extra_dns']

    def portal_helper(self):
        """The helper that gives portal channels their addresses, started."""
        helper = self.builtin.start_portals()
        self.config['portal_port'] = helper.port
        return helper

    def show_builtin_log(self, *, dialog_parent=None):
        supervisor = getattr(self, 'builtin', None)
        dialog = BuiltinLogDialog(supervisor, dialog_parent if dialog_parent is not None else self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.exec()
        dialog.deleteLater()
