"""Opt-in Windows backend. All WSLc and HTTP work runs off the Qt thread."""
from __future__ import annotations

import csv
import io
import json
import os
import logging
import re
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import QObject, QLockFile, pyqtSignal

try:
    from .core.builtin_server import (ensure_superuser, initial_ports, serverinfo_ok,
                                     apply_builtin_defaults, apply_hdhomerun_transport,
                                     set_padding, pick_port_pair, use_guest_ffmpeg, defaults_verdict, htsp_ready)
    from .core.windows_backend_paths import bind_mount
    from .core.container_dns import RELAY_ADDRESS, ContainerDns
    from .core.dns_errors import report_server_line
    from .core.logs import sanitize, SERVER_LOGGER
    from .core.portal_tunnel import CHANNEL_PORT, PortalTunnel
    from .core.stalker_helper import PortalHelper
    from .core.hdhomerun import probe_host_device, pick_udp_base, plan_transport
    from .core.windows_wslc import (WslcRuntimeAdapter, WslcError, WslcPrerequisiteError,
                                    image_absent, port_conflict)
except ImportError:  # PyInstaller/source script imports
    from core.builtin_server import (ensure_superuser, initial_ports, serverinfo_ok,
                                    apply_builtin_defaults, apply_hdhomerun_transport,
                                    set_padding, pick_port_pair, use_guest_ffmpeg, defaults_verdict, htsp_ready)
    from core.windows_backend_paths import bind_mount
    from core.container_dns import RELAY_ADDRESS, ContainerDns
    from core.dns_errors import report_server_line
    from core.logs import sanitize, SERVER_LOGGER
    from core.portal_tunnel import CHANNEL_PORT, PortalTunnel
    from core.stalker_helper import PortalHelper
    from core.hdhomerun import probe_host_device, pick_udp_base, plan_transport
    from core.windows_wslc import (WslcRuntimeAdapter, WslcError, WslcPrerequisiteError,
                                   image_absent, port_conflict)


GUEST_FFMPEG_MIGRATION = 1
_NATIVE_STAGE_MARK = 'main: startup '


def tcp_accepts(port, timeout=0.05):
    """Whether a loopback TCP handshake completes. This is not an API reply."""
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout):
            return True
    except OSError:
        return False


def native_startup_observations(text):
    """Stage timings from an opt-in ``--trace main`` log, in log order.

    Enter/leave traces and ordinary info lines are not stages. The returned
    text starts at the stage name, for example ``mpegts_init: 1935 ms``.
    """
    found = []
    for line in (text or '').splitlines():
        index = line.find(_NATIVE_STAGE_MARK)
        if index == -1:
            continue
        stage = line[index + len(_NATIVE_STAGE_MARK):].strip()
        if ' ms' not in stage:
            continue
        found.append(stage)
    return found


def _private_acl(sddl, sid, expected_sddl=None):
    """Accept only a protected DACL granting inheritable full access to us/SYSTEM."""
    match = re.fullmatch(r'D:P(?:AI|AR)*((?:\([^()]*\))+)', sddl)
    expected = expected_sddl or f'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})'
    expected_match = re.fullmatch(r'D:P(?:AI|AR)*((?:\([^()]*\))+)', expected)
    return bool(match and expected_match and
                sorted(re.findall(r'\(([^()]*)\)', match[1])) ==
                sorted(re.findall(r'\(([^()]*)\)', expected_match[1])))


def _set_private_acl(folder, sid):
    """Replace the folder DACL with exactly the two inheritable full-control ACEs.

    ``icacls /grant:r`` only replaces grants for the identities named on the
    command line, so an older explicit ACE for another account can survive.
    Building the DACL here makes the result exact, and the caller re-reads it.
    """
    import ctypes
    from ctypes import wintypes
    sddl = f'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})'
    descriptor = ctypes.c_void_p()
    kernel = None
    try:
        security = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        security.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        security.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL),
        ]
        security.GetSecurityDescriptorDacl.restype = wintypes.BOOL
        security.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ]
        security.SetNamedSecurityInfoW.restype = wintypes.DWORD
        if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl, 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError()
        present = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        defaulted = wintypes.BOOL()
        if not security.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)):
            raise ctypes.WinError()
        if not present.value or not dacl.value:
            raise WslcError('Could not build the backend settings permissions.')
        # DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION
        code = security.SetNamedSecurityInfoW(str(folder), 1, 4 | 0x80000000,
                                              None, None, dacl, None)
        if code:
            raise ctypes.WinError(code)
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        raise WslcError(f'Could not secure the backend settings folder: {exc}') from exc
    finally:
        if descriptor.value and kernel is not None:
            kernel.LocalFree(descriptor)


def _folder_is_private(folder, sid):
    """Read the current Windows ACL; a marker or an mtime cannot prove protection."""
    import ctypes
    from ctypes import wintypes
    descriptor = ctypes.c_void_p()
    text = wintypes.LPWSTR()
    expected_descriptor = ctypes.c_void_p()
    expected_text = wintypes.LPWSTR()
    try:
        security = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        security.GetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
                                                  *([ctypes.POINTER(ctypes.c_void_p)] * 5)]
        security.GetNamedSecurityInfoW.restype = wintypes.DWORD
        security.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD),
        ]
        security.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
        security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        security.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        if security.GetNamedSecurityInfoW(str(folder), 1, 4, None, None, None, None, ctypes.byref(descriptor)):
            return False
        try:
            if not security.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                    descriptor, 1, 4, ctypes.byref(text), None):
                return False
            try:
                # Windows can serialize account SIDs as aliases (e.g. LA for
                # the local Administrator). Canonicalize the expected ACL with
                # the same API, preserving exact identities and permissions.
                expected = f'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})'
                try:
                    if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                            expected, 1, ctypes.byref(expected_descriptor), None):
                        return False
                    if not security.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                            expected_descriptor, 1, 4, ctypes.byref(expected_text), None):
                        return False
                    return _private_acl(text.value, sid, expected_text.value)
                finally:
                    if expected_text:
                        kernel.LocalFree(ctypes.cast(expected_text, ctypes.c_void_p))
                    if expected_descriptor.value:
                        kernel.LocalFree(expected_descriptor)
            finally:
                kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))
        finally:
            kernel.LocalFree(descriptor)
    except (AttributeError, OSError, ValueError):
        return False


def protect_config(folder):
    """Windows chmod does not protect secrets: restrict the dedicated config tree."""
    folder.mkdir(parents=True, exist_ok=True)
    kwargs = dict(capture_output=True, text=True, timeout=10,
                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
    result = subprocess.run(['whoami.exe', '/user', '/fo', 'csv', '/nh'], **kwargs)
    sid = next(csv.reader(io.StringIO(result.stdout)))[1]
    if not sid.startswith('S-1-'):
        raise WslcError('Could not identify the Windows account for backend permissions.')
    if _folder_is_private(folder, sid):
        return
    _set_private_acl(folder, sid)
    # Never continue with an ACL we cannot prove; the folder holds credentials.
    if not _folder_is_private(folder, sid):
        raise WslcError('Could not secure the backend settings folder.')


def write_record(path, data):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(data), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class WslcBuiltinSupervisor(QObject):
    status_changed = pyqtSignal(str)
    ready = pyqtSignal(int, int)
    failed = pyqtSignal(str)
    log_output = pyqtSignal(str)
    setup_progress = pyqtSignal(str)
    recordings_dir_changed = pyqtSignal()
    # Pending shut_down() calls complete only after owned-container cleanup.
    shutdown_finished = pyqtSignal()
    _phase = pyqtSignal(str)
    _completed = pyqtSignal(str)
    _started = pyqtSignal()

    available = True
    can_install = True
    uses_wslc = True

    def __init__(self, config_dir, backend_dir, http_port=0, htsp_port=0, parent=None,
                 runtime=None):
        super().__init__(parent)
        self.config_dir = Path(config_dir)
        self.backend_dir = Path(backend_dir)
        self.runtime = runtime or WslcRuntimeAdapter()
        self.http_port, self.htsp_port = http_port, htsp_port
        self.guide_container = None
        # Gives the channels of Stalker portals lasting addresses while the server runs.
        self.portals = PortalHelper(channel_port=CHANNEL_PORT)
        self.portal_port = 0
        self._tunnel = None
        self._names = None
        self.username = self.password = ''
        self.recordings_dir = ''
        self.padding = None
        # Extra DNS address, or '' when the setting is off. Read on the backend thread at launch.
        self.extra_dns = ''
        self._status = 'stopped'
        self._thread = None
        self._cancel = threading.Event()
        self.runtime.cancel = self._cancel
        self._closing = False
        self._log = []
        self._lock = None
        self.hdhomerun_transport = None
        self.setup_issue = None
        self.last_error = ''
        self.startup_warnings = []
        self.applied_recordings_dir = None
        self.runtime.progress = self._progress
        try:
            from .core.windows_prerequisites import pending_setup
        except ImportError:
            from core.windows_prerequisites import pending_setup
        saved_setup = pending_setup(self.config_dir) or {}
        self.disabled = saved_setup.get('stage') == 'disabled'
        self.setup_checks = saved_setup.get('checks') or []
        self._phase.connect(self._set_status)
        self._completed.connect(self._finish)
        self._started.connect(self._on_ready)
        self.log_output.connect(self._append_log)

    @property
    def status(self):
        return self._status

    @property
    def needs_setup(self):
        return not (self.backend_dir / 'manifest.json').is_file()

    def is_running(self):
        return self._status == 'running' and not self._cancel.is_set()

    def log_text(self):
        return ''.join(self._log)

    def _append_log(self, text):
        self._log = (self._log + [text])[-400:]

    def _emit_log(self, text):
        if self.password:
            text = text.replace(self.password, '<redacted>')
        text = sanitize(text)
        logger = logging.getLogger(SERVER_LOGGER)
        for line in text.splitlines():
            if line.strip():
                logger.info(line)
                report_server_line(line)
        self.log_output.emit(text)

    def _set_status(self, status):
        if self._closing or self._cancel.is_set():
            return
        self._status = status
        self.status_changed.emit(status)

    def _progress(self, message):
        # The channel list spinner stays on one caption. These steps are the
        # status bar text and the program log.
        logging.getLogger(__name__).info('Built-in startup: %s', message)
        self.setup_progress.emit(message)

    def start(self):
        if self.disabled or self._closing or self._thread is not None:
            return
        self.setup_issue = None
        self.last_error = ''
        self.startup_warnings = []
        self.setup_checks = []
        self.runtime.setup_checks = []
        try:
            self.config_dir.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._finish(f'Could not create the backend settings folder: {exc}')
            return
        self._lock = QLockFile(str(self.config_dir.parent / 'wslc.lock'))
        if not self._lock.tryLock(0):
            self._status = 'failed'
            self.status_changed.emit('failed')
            message = ('Could not write the backend lock file. Check the settings-folder permissions.'
                       if self._lock.error() == QLockFile.LockError.PermissionError
                       else 'Another TVHplayer is using the built-in backend.')
            self.last_error = message
            self.failed.emit(message)
            return
        if self.portals.has_accounts:
            try:
                self.start_portals()
            except OSError as exc:
                # Only portal channels need it.
                logging.getLogger(__name__).warning('Portal channels are not available: %s', exc)
        self._cancel.clear()
        self._set_status('starting')
        self._thread = threading.Thread(target=self._run, name='tvhplayer-wslc', daemon=True)
        self._thread.start()

    def start_portals(self):
        """The portal helper, and its way in from the container when that runs. Returns at once."""
        self.portal_port = self.portals.start(self.portal_port)
        tunnel = self._tunnel
        if tunnel is not None:
            tunnel.start()
        return self.portals

    def _open_tunnel(self, name, port):
        self._tunnel = PortalTunnel(self.portals, self.runtime.relay_command(name), port)
        # Without a portal it waits for start_portals().
        if self.portals.running:
            self._tunnel.start()

    def enable_and_check(self):
        """Explicit user action after changing firmware or choosing to retry setup."""
        try:
            from .core.windows_prerequisites import save_setup
        except ImportError:
            from core.windows_prerequisites import save_setup
        save_setup(self.config_dir, 'check_required', 'check')
        self.disabled = False
        self.start()

    def _run(self):
        startup_started = time.monotonic()
        owner = uuid.uuid4().hex
        name = 'tvhplayer-' + owner
        launched = False
        error = ''
        record = self.config_dir / 'wslc-owner.json'
        try:
            try:
                from .core.windows_prerequisites import restart_still_required, pending_setup
            except ImportError:
                from core.windows_prerequisites import restart_still_required, pending_setup
            if restart_still_required(self.config_dir):
                raise WslcPrerequisiteError(
                    'Restart Windows to finish built-in server setup, even if no reboot prompt appeared. '
                    'Save your work, use Start > Power > Restart, then reopen TVHplayer. '
                    'Restarting only the app does not complete setup.', 'reboot')
            self._progress('Checking Windows support…')
            self.runtime.established = ((self.config_dir / '.tvhplayer-runtime.json').is_file()
                                        and not pending_setup(self.config_dir))
            self._startup_step('Windows support', self.runtime.check)
            self._startup_step('WSL session', self.runtime.name_localhost)
            if self._cancel.is_set():
                return
            self._progress('Protecting server settings…')
            self._startup_step('Protect settings', protect_config, self.config_dir)
            # QLockFile ensures no second UI is using this config. A stale record
            # identifies only our previous randomly named, labelled container.
            if record.exists():
                previous = json.loads(record.read_text(encoding='utf-8'))
                self.runtime.stop_owned(previous['name'], previous['owner'])
                record.unlink()
            self._phase.emit('installing')
            state_path = self.config_dir / '.tvhplayer-runtime.json'
            previous_state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
            trusted_image = previous_state.get('image') if isinstance(previous_state, dict) else None
            image = None
            recordings = transport = dns_servers = None
            for image_attempt in range(2):
                image = self._startup_step(
                    'Server image', self.runtime.provision, self.backend_dir,
                    trusted_image=trusted_image if image_attempt == 0 else None)
                if self._cancel.is_set():
                    return
                if image_attempt == 0:
                    self.username, self.password = ensure_superuser(self.config_dir)
                try:
                    self._progress('Preparing server storage…')
                    self._startup_step('Server storage', self.runtime.prepare_config, image, self.config_dir)
                    if self._cancel.is_set():
                        return
                    if previous_state.get('image') and previous_state['image'] != image:
                        self._progress('Backing up server settings…')
                        snapshot = self.runtime.backup_config(upgrade=True)
                        self._emit_log(f'Backing up backend settings to {snapshot}\n')
                    recordings = Path(self.recordings_dir) if self.recordings_dir else self.config_dir.parent / 'Recordings'
                    bind_mount(str(recordings), '/recordings')
                    recordings.mkdir(parents=True, exist_ok=True)
                    self.http_port, self.htsp_port = initial_ports(self.http_port, self.htsp_port)
                    transport = self._startup_step('Tuner networking', self._plan_hdhomerun_transport)
                    self._phase.emit('starting')
                    self._progress('Starting the server…')
                    if self._cancel.is_set():
                        return
                    # Read once, before any container exists, so a discovery failure
                    # does not leave a container behind and retries keep the same list.
                    extra_dns = self.extra_dns
                    dns_servers = self._startup_step('DNS discovery', self._dns_servers, extra_dns)
                    if self._cancel.is_set():
                        return
                    for attempt in range(3):
                        ports = (self.http_port, self.htsp_port)
                        # Published every time: a portal may be added while the server runs.
                        ports += pick_port_pair(avoid=ports)[:1]
                        udp_ports = self._udp_specs(transport)
                        self.runtime.configure_hdhomerun(transport)
                        write_record(record, {'name': name, 'owner': owner})
                        # Mark before launch: if the CLI times out, the container may exist.
                        launched = True
                        try:
                            self._startup_step('Container launch', self.runtime.launch,
                                               image, name, owner, self.config_dir, recordings, ports, udp_ports,
                                               dns_servers=dns_servers)
                            break
                        except WslcError as exc:
                            # A skipped inspect can be stale. Let the outer attempt
                            # import the bundle instead of burning the port retries.
                            if (image_attempt == 0 and getattr(self.runtime, 'skipped_image_inspect', False)
                                    and image_absent(exc, image)):
                                raise
                            if attempt == 2 or not port_conflict(exc) or self._cancel.is_set():
                                raise
                            self.runtime.stop_owned(name, owner)
                            launched = False
                            record.unlink(missing_ok=True)
                            self.http_port, self.htsp_port = pick_port_pair(avoid=ports)
                            transport = self._replan_hdhomerun_transport(transport)
                            owner = uuid.uuid4().hex
                            name = 'tvhplayer-' + owner
                            self._emit_log('Server ports were in use; retrying with different ports.\n')
                    break
                except WslcError as exc:
                    if (image_attempt or not getattr(self.runtime, 'skipped_image_inspect', False)
                            or not image_absent(exc, image) or self._cancel.is_set()):
                        raise
                    logging.getLogger(__name__).info(
                        'Built-in startup: recorded image was missing; importing the offline bundle')
                    if launched:
                        try:
                            self.runtime.stop_owned(name, owner)
                        except WslcError:
                            pass
                        record.unlink(missing_ok=True)
                        launched = False
                    self._phase.emit('installing')
            launch_returned = time.monotonic()
            self._answer_names(name, dns_servers)
            self._open_tunnel(name, ports[2])
            readiness_started = launch_returned
            deadline = readiness_started + 60
            self._progress('Waiting for Tvheadend to finish starting…')
            verify_index = 0
            http_answered = htsp_accepted = False
            http_port_seen = htsp_port_seen = False
            while not self._cancel.is_set():
                verify_index += 1
                verify_started = time.monotonic()
                self.runtime.verify_running(name, owner, ports, udp_ports)
                logging.getLogger(__name__).info(
                    'Built-in startup: verify_running %d took %.3fs',
                    verify_index, time.monotonic() - verify_started)
                if not http_port_seen and tcp_accepts(self.http_port):
                    http_port_seen = True
                    logging.getLogger(__name__).info(
                        'Built-in startup: HTTP port first accepted %.3fs after container launch',
                        time.monotonic() - launch_returned)
                if not htsp_port_seen and tcp_accepts(self.htsp_port):
                    htsp_port_seen = True
                    logging.getLogger(__name__).info(
                        'Built-in startup: HTSP port first accepted %.3fs after container launch',
                        time.monotonic() - launch_returned)
                info_started = time.monotonic()
                http_ok = serverinfo_ok(self.http_port, username=self.username, password=self.password)
                logging.getLogger(__name__).info(
                    'Built-in startup: HTTP serverinfo check %d %s in %.3fs',
                    verify_index, 'answered' if http_ok else 'not ready',
                    time.monotonic() - info_started)
                if http_ok and not http_answered:
                    http_answered = True
                    logging.getLogger(__name__).info(
                        'Built-in startup: HTTP serverinfo first answered %.3fs after container launch',
                        time.monotonic() - launch_returned)
                if http_ok:
                    # Port accept is not an HTSP hello. The socket opens before
                    # inputs finish loading; the hello below is measured once
                    # the HTTP API has answered and does not decide readiness.
                    port_started = time.monotonic()
                    htsp_ok = htsp_ready(self.htsp_port, connect=socket.create_connection)
                    logging.getLogger(__name__).info(
                        'Built-in startup: HTSP port check %d %s in %.3fs',
                        verify_index, 'accepted' if htsp_ok else 'not ready',
                        time.monotonic() - port_started)
                    if not htsp_ok:
                        if time.monotonic() >= deadline:
                            raise WslcError('The server HTSP connection did not answer in time.')
                        self._cancel.wait(.5)
                        continue
                    if not htsp_accepted:
                        htsp_accepted = True
                        self._measure_htsp_hello(launch_returned)
                    self._progress('Applying server settings…')
                    logging.getLogger(__name__).info('Built-in startup: Connection readiness took %.3fs',
                                                     time.monotonic() - readiness_started)
                    self._record_native_startup(name, owner)
                    failures = self._startup_step('Server settings', apply_builtin_defaults,
                                                  self.http_port, self.username, self.password,
                                                  '/recordings', self.padding)
                    if transport is not None and not apply_hdhomerun_transport(
                            self.http_port, transport.local_ip, transport.base_port,
                            self.username, self.password):
                        failures.append('HDHomeRun stream address')
                    fatal, self.startup_warnings = defaults_verdict(failures)
                    if fatal:
                        raise WslcError('Could not configure backend: ' + ', '.join(fatal))
                    self.applied_recordings_dir = str(recordings) if 'recordings folder' not in failures else None
                    if self.startup_warnings:
                        self._emit_log('Some preferences could not be applied: ' + ', '.join(self.startup_warnings) + '\n')
                    if transport is not None:
                        self._emit_log(
                            f'HDHomeRun streaming configured: udp://{transport.local_ip}:'
                            f'{transport.base_port}-{transport.ports[-1]} for '
                            f'{transport.tuner_count} tuner(s).\n')
                    generation = self.runtime.config_generation
                    if (previous_state.get('guest_ffmpeg') != GUEST_FFMPEG_MIGRATION
                            or previous_state.get('config_generation') != generation
                            or previous_state.get('image') != image):
                        self._progress('Updating playlist commands…')
                        migrated = self._startup_step('Playlist migration', use_guest_ffmpeg,
                                                      self.http_port, self.username, self.password, self._cancel)
                        if migrated < 0:
                            if self._cancel.is_set():
                                return
                            raise WslcError('Could not migrate playlist commands to Linux FFmpeg.')
                    if self._cancel.is_set():
                        return
                    write_record(state_path, {'schema': 1, 'image': image,
                                             'guest_ffmpeg': GUEST_FFMPEG_MIGRATION,
                                             'config_generation': generation})
                    (self.config_dir.parent / 'wslc-setup.json').unlink(missing_ok=True)
                    self.guide_container = (name, owner)
                    logging.getLogger(__name__).info('Built-in startup completed in %.3fs',
                                                     time.monotonic() - startup_started)
                    logging.getLogger(__name__).info(
                        'Built-in startup: UI marked the server ready %.3fs after container launch',
                        time.monotonic() - launch_returned)
                    self._started.emit()
                    break
                if time.monotonic() > deadline:
                    raise WslcError('Built-in TVHeadend did not become ready within 60 seconds.')
                self._cancel.wait(.5)
            previous_log = ''
            while not self._cancel.wait(2):
                current_log = self.runtime.monitor_owned(name, owner, ports, udp_ports)
                if current_log != previous_log:
                    delta = current_log[len(previous_log):] if current_log.startswith(previous_log) else current_log
                    self._emit_log(delta + '\n')
                    previous_log = current_log
        except Exception as exc:
            error = '' if self._cancel.is_set() else str(exc)
            try:
                from .core.windows_prerequisites import failed_checks
            except ImportError:
                from core.windows_prerequisites import failed_checks
            action = getattr(exc, 'action', 'diagnose')
            if action == 'diagnose' and any(word in str(exc).lower() for word in
                                            ('offline backend', 'offline archive', 'checksum', 'bundle')):
                action = 'image'
            self.setup_checks = failed_checks(getattr(self.runtime, 'setup_checks', []), action)
            if isinstance(exc, WslcPrerequisiteError):
                self.setup_issue = exc
                if exc.action == 'bios':
                    self.disabled = True
                try:
                    from .core.windows_prerequisites import pending_setup, save_setup
                except ImportError:
                    from core.windows_prerequisites import pending_setup, save_setup
                try:
                    if self.disabled:
                        save_setup(self.config_dir, 'disabled', exc.action, self.setup_checks)
                    elif exc.action != 'download' and not pending_setup(self.config_dir):
                        save_setup(self.config_dir, 'check_required', exc.action)
                except OSError:
                    logging.getLogger(__name__).exception('Could not save built-in server setup progress')
            if launched and not self._cancel.is_set():
                try:
                    self._emit_log(self.runtime.logs_owned(name, owner) + '\n')
                except Exception:
                    pass
        finally:
            self.guide_container = None
            tunnel, self._tunnel = self._tunnel, None
            if tunnel is not None:
                tunnel.stop()
            names, self._names = self._names, None
            if names is not None:
                names.stop()
            if launched:
                try:
                    self.runtime.stop_owned(name, owner)
                    record.unlink(missing_ok=True)
                    # Settings live in a persistent Linux volume. Exporting
                    # them here held every stop/quit open for a large archive
                    # transfer. Required pre-upgrade backups happen above.
                except Exception as exc:
                    error = (error + '\n' if error else '') + f'Backend cleanup failed ({name}): {exc}'
            self._completed.emit(error)

    def _measure_htsp_hello(self, launch_returned):
        """Time one HTSP hello after the HTTP API has answered.

        A refused or timed-out hello is recorded and does not fail startup.
        The readiness decision remains the HTTP API plus a listening HTSP port.
        """
        started = time.monotonic()
        try:
            try:
                from .core.htsp_connection import HtspConnection
            except ImportError:
                from core.htsp_connection import HtspConnection
            connection = HtspConnection('127.0.0.1', self.htsp_port, timeout=2)
            try:
                connection.connect()
                connection.hello()
            finally:
                connection.close()
        except Exception as exc:
            logging.getLogger(__name__).info(
                'Built-in startup: HTSP hello did not answer in %.3fs: %s',
                time.monotonic() - started, exc)
            return
        logging.getLogger(__name__).info(
            'Built-in startup: HTSP hello answered in %.3fs (%.3fs after container launch)',
            time.monotonic() - started, time.monotonic() - launch_returned)

    def _record_native_startup(self, name, owner):
        """Copy opt-in native stage lines into the app log once the server answers.

        This read is outside the readiness measurement. It does not run on a
        normal launch, and a log failure must not fail startup.
        """
        if os.environ.get('TVHPLAYER_TRACE_STARTUP') != '1':
            return
        try:
            text = self.runtime.logs_owned(name, owner, tail=1000)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                'Built-in startup: native stage trace was not read: %s', exc)
            return
        for stage in native_startup_observations(text):
            logging.getLogger(__name__).info('Built-in startup: %s', stage)

    def _startup_step(self, label, operation, *args, **kwargs):
        started = time.monotonic()
        try:
            return operation(*args, **kwargs)
        finally:
            logging.getLogger(__name__).info('Built-in startup: %s took %.3fs',
                                             label, time.monotonic() - started)

    def _dns_servers(self, address):
        """Full ``--dns`` list for the container, or none to keep WSL's own.

        Windows is asked first, through core/container_dns.py, or right after
        the server the user added. The servers WSL would have given are kept
        for when that does not run. Discovery stays on this thread. If it
        fails, a server the user added is not used alone, and that is reported.
        """
        address = (address or '').strip()
        self._progress('Reading Windows DNS servers…')
        try:
            from .core.windows_dns import DnsDiscoveryError, container_dns_servers, discover_windows_dns
        except ImportError:
            from core.windows_dns import DnsDiscoveryError, container_dns_servers, discover_windows_dns
        try:
            return tuple(container_dns_servers(discover_windows_dns(), RELAY_ADDRESS, address))
        except DnsDiscoveryError as exc:
            if address:
                raise WslcError(str(exc)) from exc
            logging.getLogger(__name__).warning(
                'DNS error: the DNS servers of Windows could not be read, so the built-in server looks up names '
                'through WSL. On Windows 10 that can fail with a VPN on. %s', exc)
            return ()

    def _answer_names(self, name, dns_servers):
        if RELAY_ADDRESS in dns_servers:
            self._names = ContainerDns(self.runtime.relay_command(name))
            self._names.start()

    @staticmethod
    def _udp_specs(transport):
        return tuple((transport.local_ip, port) for port in transport.ports) if transport else ()

    def _plan_hdhomerun_transport(self):
        """Pick the LAN address and UDP range HDHomeRun will stream to.

        Use the configured device's current route and a short unicast probe.
        Without a saved device, check ambiguous routes before publishing.
        Absence of a tuner must not prevent IPTV, recordings or guide access.
        """
        # The address lives in the Linux volume, so reading it starts a
        # container. That is not the network check.
        self._progress('Reading tuner settings…')
        address = self.runtime.hdhomerun_device()
        self._progress('Checking tuner networking…')
        try:
            device = probe_host_device(address, cancel=self._cancel) if address else None
            if self._cancel.is_set():
                return None
            transport = plan_transport([device] if device else [], device_ip=address,
                                       cancel=self._cancel, discover_route=not address)
        except Exception as exc:
            self._emit_log(f'HDHomeRun streaming could not be configured: {exc}\n')
            transport = None
        if transport is None:
            self._emit_log('No Windows LAN address is available; HDHomeRun streaming is disabled.\n')
        else:
            self._emit_log(transport.describe() + '.\n')
        self.hdhomerun_transport = transport
        return transport

    def _replan_hdhomerun_transport(self, transport):
        if transport is None:
            return None
        try:
            base = pick_udp_base(transport.tuner_count, avoid=transport.ports,
                                 local_ip=transport.local_ip)
        except RuntimeError as exc:
            self._emit_log(f'{exc}; HDHomeRun streaming is disabled.\n')
            self.hdhomerun_transport = None
            return None
        updated = transport.with_base_port(base)
        self.hdhomerun_transport = updated
        self._emit_log(
            f'HDHomeRun stream ports were in use; using {updated.local_ip}:{updated.base_port}.\n')
        return updated

    def _on_ready(self):
        if self._cancel.is_set() or self._closing:
            return
        self._set_status('running')
        try:
            (self.config_dir.parent / 'wslc-setup.json').unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).exception('Could not clear completed setup progress')
        self.ready.emit(self.http_port, self.htsp_port)

    def _finish(self, error):
        self.last_error = error
        self._thread = None
        self.portals.stop()
        if self._lock:
            self._lock.unlock()
        if error:
            self._emit_log(error + '\n')
        self._status = 'failed' if error else 'stopped'
        self.status_changed.emit(self._status)
        if error and not self._closing:
            self.failed.emit(error)
        if self._closing:
            self.shutdown_finished.emit()

    def stop(self):
        self._cancel.set()
        if self._thread:
            self._status = 'stopping'
            self.status_changed.emit('stopping')
        else:
            self._status = 'stopped'
            self.status_changed.emit('stopped')

    def shut_down(self):
        """Cancel permanently without waiting on the Qt thread.

        Return True if already finished. Otherwise the owner must retain this
        QObject and keep the event loop alive until shutdown_finished arrives.
        The worker's finally block stops the owned container. Its persistent
        settings volume and existing backups are retained.
        """
        if self._closing:
            return self._thread is None
        self._closing = True
        self.stop()
        return self._thread is None

    def set_recordings_dir(self, folder):
        if self._thread is not None and folder != self.recordings_dir:
            self._emit_log('Stop the built-in server before changing its recordings folder.\n')
            return False
        if folder:
            try:
                bind_mount(folder, '/recordings')
            except ValueError:
                return False
        self.recordings_dir = folder or ''
        return True

    def set_padding(self, padding):
        self.padding = tuple(padding)
        if not self.is_running():
            return True
        return set_padding(self.http_port, self.padding, self.username, self.password)
