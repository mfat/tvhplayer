"""Bounded, shell-free WSLc CLI adapter. Never pulls an image or changes WSL settings."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .windows_backend_paths import bind_mount
from .backend_bundle import read_manifest, verify_bundle
from .container_dns import RELAY_ADDRESS
from .portal_tunnel import RELAY_PORT


# The server's HTTP and HTSP, and core/portal_tunnel.py's relay.
GUEST_PORTS = (9981, 9982, RELAY_PORT)

# WSLc's session has an empty hosts file, so Docker sends the name "localhost"
# to the DNS servers Windows gave the session, each time it starts a container.
# A VPN's server may be out of the session's reach: every start then waits 20 s.
# WSL 3.1.0 writes the entry itself (microsoft/WSL#42140); 3.0.5 does not.
NAME_LOCALHOST = (r"grep -Eq '^127\.0\.0\.1[[:space:]]([^#]*[[:space:]])?localhost([[:space:]]|$)' /etc/hosts "
                  "|| echo '127.0.0.1 localhost' >> /etc/hosts")


class WslcError(RuntimeError):
    pass


class WslcPrerequisiteError(WslcError):
    def __init__(self, message, action='install'):
        super().__init__(message)
        self.action = action


def find_wslc():
    # An installer may update the system PATH after this app was launched.
    # Search the official location too so "Check again" works without relaunch.
    for variable in ('ProgramW6432', 'ProgramFiles'):
        base = os.environ.get(variable)
        if base and (Path(base) / 'WSL/wslc.exe').is_file():
            return str(Path(base) / 'WSL/wslc.exe')
    return shutil.which('wslc.exe')


class WslcCommandError(WslcError):
    def __init__(self, command, code, output, stdout=''):
        self.code, self.output, self.stdout = code, output, stdout
        super().__init__(f'WSL container {command} failed: {output[-2000:]}')


def nothing_inspected(output):
    """Whether an ``inspect`` command found no object, in any Windows language.

    WSLc translates its "Object not found" message, but always prints the JSON
    array of what it found, so a missing object ends the output with ``[]``.
    Any other failure stops the command before the array is printed.
    """
    lines = (output or '').strip().splitlines()
    return bool(lines) and lines[-1].strip() == '[]'


def image_absent(error, image):
    """Whether WSLc rejected a command because this image id is not imported.

    Port conflicts and other launch failures mention neither this id nor the
    image-not-found code, so a skipped inspect is retried only for this case.
    """
    text = getattr(error, 'output', None)
    if text is None:
        text = str(error)
    if not image or image not in text:
        return False
    lower = text.lower()
    return ('wslc_e_image_not_found' in lower
            or f'no such image: {image}'.lower() in lower
            or f'object not found: {image}'.lower() in lower
            or 'unable to find image' in lower)


def object_missing(output, name):
    """Whether WSLc says ``name`` is already gone (old and current wording)."""
    text = (output or '').strip()
    if not text or not name:
        return False
    if text == f'Object not found: {name}':
        return True
    lower = text.lower()
    if f"container '{name.lower()}' not found" in lower:
        return True
    if 'wslc_e_container_not_found' in lower and name in text:
        return True
    return False


def port_conflict(error):
    # WSLc translates the message; the error code after it is always the same.
    message = str(error).lower()
    return any(text in message for text in ('wsaeaddrinuse', 'address already in use', 'only one usage of each socket',
                                             'port is already allocated', 'port is already in use'))


class WslcRuntimeAdapter:
    def __init__(self, executable=None, runner=None):
        self.executable = executable or find_wslc()
        self.runner = runner
        self.cancel = None
        self.config_storage = None
        self._prerequisite_state = {}
        self.setup_checks = []
        self.progress = None
        self.image_state = 'not_checked'
        self.archive_verified = False
        self.skipped_image_inspect = False
        self.established = False
        self._wslc_version = ()

    def _progress(self, message):
        if self.progress:
            self.progress(message)

    def command(self, *args, timeout=20, cancellable=True):
        if not self.executable:
            raise WslcPrerequisiteError('WSL Containers is missing. Install or update WSL to 2.9.3 or newer. Remote servers remain available.')
        try:
            argv = [self.executable, *map(str, args)]
            options = dict(encoding='utf-8', errors='replace',
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if self.runner is not None:
                result = self.runner(argv, capture_output=True, timeout=timeout, **options)
            else:
                if cancellable and self.cancel is not None and self.cancel.is_set():
                    raise WslcError('Backend operation cancelled.')
                with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:
                    deadline = time.monotonic() + timeout
                    while True:
                        cancelled = cancellable and self.cancel is not None and self.cancel.is_set()
                        if cancelled or time.monotonic() >= deadline:
                            process.kill()
                            process.communicate()
                            raise WslcError('Backend operation cancelled.' if cancelled else f'WSL container {args[0]} timed out.')
                        try:
                            stdout, stderr = process.communicate(timeout=.2)
                            result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
                            break
                        except subprocess.TimeoutExpired:
                            continue
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WslcError(f'WSL container command failed: {args[0]}: {exc}') from exc
        if result.returncode:
            output = result.stderr or result.stdout
            if any(marker in output.lower() for marker in (
                    'hcs_e_hyperv_not_installed', '0x80370102',
                    'virtualization is not enabled', 'virtualisation is not enabled')):
                if self._prerequisite_state.get('feature') == 1:
                    raise WslcPrerequisiteError(
                        'Virtual Machine Platform is enabled, but the Windows hypervisor could not start. '
                        'Restart Windows if you have not done so since setup. If the problem persists, '
                        'open WSL troubleshooting to check hypervisor startup, nested virtualization, '
                        'and system policy.\n\nDiagnostic details:\n' + output[-2000:], 'diagnose')
                raise WslcPrerequisiteError(
                    'Windows is not ready to run the built-in server.\n\n'
                    '1. Choose Enable Virtual Machine Platform below and accept the administrator prompt.\n'
                    '2. Restart Windows, then reopen TVHplayer.\n'
                    '3. If this message returns, enable Intel VT-x or AMD-V / SVM in your '
                    'computer\'s BIOS/UEFI settings. In Task Manager > Performance > CPU, '
                    'check that Virtualization says Enabled.\n\n'
                    'If Windows runs inside a virtual machine, its host must allow nested virtualization. '
                    'You can also connect to an existing TVheadend server.', 'repair')
            raise WslcCommandError(args[0], result.returncode, result.stderr or result.stdout, result.stdout)
        # WSLc preserves a container's stderr stream for `logs`.
        return (result.stdout + '\n' + result.stderr).strip() if args[0] == 'logs' else result.stdout.strip()

    def check(self):
        from .windows_prerequisites import probe_windows, prerequisite_issue, setup_checks
        self._wslc_version = ()
        if self.executable is None:
            self.executable = find_wslc()
        # Normal starts use the runtime itself. CIM diagnostics are relatively
        # expensive and are useful only when the runtime cannot answer. This
        # does not claim that virtualization works: launch/readiness still
        # establish that, and command() translates virtualization failures.
        self._prerequisite_state = {}
        version_error = None
        version = ''
        if self.established:
            try:
                version = self.command('version')
                match = re.search(r'(\d+)\.(\d+)\.(\d+)', version)
                parsed_version = tuple(map(int, match.groups())) if match else None
                if parsed_version and parsed_version >= (2, 9, 3):
                    self.command('info')
                    self._wslc_version = parsed_version
                    self.setup_checks = setup_checks({}, True, self._wslc_version)
                    return
            except WslcError as exc:
                if self.cancel is not None and self.cancel.is_set():
                    raise
                if not version:
                    version_error = exc
        issue = None
        if sys.platform == 'win32' and self.runner is None:
            self._prerequisite_state = probe_windows()
            issue = prerequisite_issue(self._prerequisite_state)
            if issue and issue[1] == 'repair' and not self.executable:
                issue = ('Install WSL to set up the built-in server. Setup enables the required '
                         'Windows features. Restart Windows when setup finishes, even if no reboot '
                         'prompt appears.', 'install')
        if not self.established:
            try:
                version = self.command('version')
            except WslcError as exc:
                version_error = exc
        match = re.search(r'(\d+)\.(\d+)\.(\d+)', version)
        parsed_version = tuple(map(int, match.groups())) if match else None
        self.setup_checks = setup_checks(self._prerequisite_state, bool(self.executable), parsed_version)
        if issue:
            raise WslcPrerequisiteError(*issue)
        if version_error:
            raise version_error
        if not parsed_version or parsed_version < (2, 9, 3):
            raise WslcPrerequisiteError('WSL 2.9.3 or newer is required. Update WSL and restart TVHplayer.', 'update')
        try:
            self.command('info')
        except WslcPrerequisiteError:
            raise
        except WslcError as exc:
            raise WslcPrerequisiteError(
                'WSL could not start. Open WSL troubleshooting for help checking the Windows '
                'hypervisor and system policy, or connect to an existing server.\n\n'
                f'Diagnostic details:\n{exc}', 'diagnose') from exc

        self._wslc_version = parsed_version

    def name_localhost(self):
        """Answer "localhost" inside WSLc's session, without its DNS servers.

        The entry lives in the session's memory: Windows' hosts file and WSL's
        settings are not touched, and a new session needs it again. A failure
        only leaves containers slower to start, so it does not stop the server.
        """
        if self._wslc_version >= (3, 1, 0):
            return
        try:
            self.command('system', 'session', 'run', '/bin/sh', '-c', NAME_LOCALHOST)
        except WslcPrerequisiteError:
            raise
        except WslcError as exc:
            if self.cancel is not None and self.cancel.is_set():
                raise
            logging.getLogger(__name__).warning('Built-in startup: could not name localhost in WSL: %s', exc)

    def provision(self, directory, trusted_image=None):
        self.image_state = 'not_checked'
        self.archive_verified = False
        self.skipped_image_inspect = False
        self._progress('Checking the server image…')
        directory = Path(directory)
        started = time.monotonic()
        try:
            read_started = time.monotonic()
            manifest = read_manifest(directory)
            image = manifest['image']
            self.image_state = 'available'
            logging.getLogger(__name__).info(
                'Built-in startup: image manifest read in %.3fs', time.monotonic() - read_started)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise WslcError(f'Install the matching offline backend bundle: {exc}') from exc
        # The last successful start already ran this image id. Inspecting it
        # again costs seconds and is not repeated later in the same attempt.
        # A deleted image fails the next image command and is imported then.
        if isinstance(trusted_image, str) and trusted_image == image:
            self.skipped_image_inspect = True
            self.image_state = 'installed'
            for row in self.setup_checks:
                if row['key'] == 'image':
                    row['status'] = 'passed'
            logging.getLogger(__name__).info(
                'Built-in startup: skipped image inspect; last start used this image (%.3fs)',
                time.monotonic() - started)
            return image
        # One inspect per startup. check() has already talked to WSLc when
        # established is set, so this cost is the image query itself. The
        # archive is hashed only when that image is absent.
        inspect_started = time.monotonic()
        present = self.has_image(image)
        logging.getLogger(__name__).info(
            'Built-in startup: image inspect %s in %.3fs (WSLc already checked: %s)',
            'hit' if present else 'miss', time.monotonic() - inspect_started, self.established)
        if not present:
            offered = (directory / 'download.json').is_file()
            if offered and not (directory / 'tvheadend.tar').is_file():
                raise WslcPrerequisiteError('The built-in server has to be downloaded for this version.', 'download')
            self._progress('Verifying the server files…')
            try:
                verify_bundle(directory, cancel=self.cancel)
                self.archive_verified = True
                self.image_state = 'verified'
            except (OSError, ValueError, KeyError, TypeError) as exc:
                if offered and not (self.cancel is not None and self.cancel.is_set()):
                    raise WslcPrerequisiteError(f'The downloaded server is damaged: {exc}', 'download') from exc
                raise WslcError(f'Install the matching offline backend bundle: {exc}') from exc
            logging.getLogger(__name__).info('Offline backend archive verified in %.1fs', time.monotonic() - started)
            loading = time.monotonic()
            self._progress('Importing the server image. This can take a few minutes…')
            self.command('load', '--input', directory / 'tvheadend.tar', timeout=300)
            logging.getLogger(__name__).info('Offline backend image imported in %.1fs', time.monotonic() - loading)
            if not self.has_image(image):
                raise WslcError('The offline archive did not provide the required backend image.')
        else:
            logging.getLogger(__name__).info('Reused offline backend image in %.1fs', time.monotonic() - started)
        self.image_state = 'installed'
        for row in self.setup_checks:
            if row['key'] == 'image':
                row['status'] = 'passed'
        return image

    def has_image(self, image):
        try:
            output = self.command('inspect', '--type', 'image', image)
        except WslcCommandError as exc:
            if nothing_inspected(exc.stdout) or exc.output.strip() == f'Object not found: {image}':
                return False
            raise
        # WSLc 3.x reports missing objects with exit status zero.
        if nothing_inspected(output) or output.strip() == f'Object not found: {image}':
            return False
        try:
            data = json.loads(output)
            if isinstance(data, list):
                if not data:
                    return False
                if len(data) != 1:
                    raise ValueError('Ambiguous image metadata')
                data = data[0]
            if data['Id'] != image or data['Architecture'] != 'amd64':
                raise ValueError('Unexpected image identity or architecture')
        except (ValueError, KeyError, TypeError) as exc:
            raise WslcError('Cannot verify the required x86-64 backend image.') from exc
        return True

    def prepare_config(self, image, config):
        from .windows_backend_storage import NativeConfigStorage
        self.config_storage = NativeConfigStorage(self, image, config)
        return self.config_storage.prepare()

    def backup_config(self, *, upgrade=False):
        return self.config_storage.backup(upgrade=upgrade)

    @property
    def config_generation(self):
        return self.config_storage.generation

    def hdhomerun_device(self):
        self._server_settings = self.config_storage.server_settings()
        return self._server_settings.get('hdhomerun_ip') or ''

    def configure_hdhomerun(self, transport):
        changes = transport.config() if transport else {'local_ip': '', 'local_port': 0}
        if any(self._server_settings.get(key) != value for key, value in changes.items()):
            self._progress('Saving tuner addresses…')
            self.config_storage.update_server_settings(dict(self._server_settings, **changes))

    def launch(self, image, name, owner, config, recordings, ports, udp_ports=(), dns_servers=()):
        if self.config_storage is None or not self.config_storage.volume:
            raise WslcError('Linux server settings have not been prepared.')
        from .windows_dns import DnsAddressError, canonical_dns_address
        # --dns replaces inherited resolvers, so the caller passes the full list.
        # An empty list keeps WSLc's own DNS and adds no flags.
        dns = []
        for address in dns_servers:
            try:
                dns.append(canonical_dns_address(address))
            except DnsAddressError as exc:
                raise WslcError(str(exc)) from exc
        args = ['run', '--detach', '--pull', 'never', '--name', name,
                '--label', f'tvhplayer.owner={owner}', '--stop-timeout', '5']
        for address in dns:
            args += ['--dns', address]
        if RELAY_ADDRESS in dns:
            # Windows adds its own suffixes to a short name. The container would
            # ask for every name that does not exist once more, with a suffix.
            args += ['--dns-search', '.']
        for host, guest in zip(ports, GUEST_PORTS):
            args += ['--publish', f'127.0.0.1:{int(host)}:{guest}/tcp']
        # HDHomeRun MPEG-TS return path: tuner n sends to local_port+n on the
        # Windows LAN address, and WSLc forwards the same guest UDP port.
        for host_ip, port in udp_ports:
            port = int(port)
            args += ['--publish', f'{host_ip}:{port}:{port}/udp']
        # No access control: the ports above are published on 127.0.0.1 only,
        # as on Linux, and verify_running checks that before the app uses them.
        args += ['--mount', f'type=volume,source={self.config_storage.volume},target=/config',
                 '--mount', bind_mount(str(recordings), '/recordings'), '--entrypoint', '/bin/sh']
        server_command = ('umask 077; exec /usr/libexec/tvhplayer/tvheadend -c /config/data -B '
                          '--bindaddr 0.0.0.0 --noacl --http_port 9981 --htsp_port 9982')
        if os.environ.get('TVHPLAYER_TRACE_STARTUP') == '1':
            # The pinned fork already measures its native loading stages.
            # Keep this opt-in: tracing adds logging and per-event EPG clocks.
            server_command += ' -d --trace main'
        self.command(*args, image, '-c', server_command, timeout=60)

    def inspect_owned(self, name, owner, cancellable=True, missing_ok=False):
        if not re.fullmatch(r'[0-9a-f]{32}', owner) or name != 'tvhplayer-' + owner:
            raise WslcError('Invalid TVHplayer container identity.')
        try:
            try:
                output = self.command('inspect', '--type', 'container', name,
                                      timeout=5, cancellable=cancellable)
            except WslcCommandError as exc:
                if missing_ok and (nothing_inspected(exc.stdout) or object_missing(exc.output, name)):
                    return None
                raise
            if missing_ok and (nothing_inspected(output) or object_missing(output, name)):
                return None
            data = json.loads(output)
            if isinstance(data, list):
                data = data[0]
            if data['Name'].lstrip('/') != name or data['Config']['Labels']['tvhplayer.owner'] != owner:
                raise ValueError('Container ownership mismatch')
            return data
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise WslcError('Cannot verify TVHplayer container ownership.') from exc

    def verify_running(self, name, owner, ports, udp_ports=()):
        data = self.inspect_owned(name, owner)
        if not data['State']['Running']:
            raise WslcError('The built-in container stopped before it was ready.')
        # WSLc 3.x uses top-level Ports; Docker-compatible versions may nest it.
        mappings = data.get('Ports', data.get('NetworkSettings', {}).get('Ports', {}))
        expected = {f'{guest}/tcp' for _host, guest in zip(ports, GUEST_PORTS)}
        for host_ip, port in udp_ports:
            expected.add(f'{int(port)}/udp')
        if set(mappings) != expected:
            raise WslcError('Unexpected backend port publication.')
        for host, guest in zip(ports, GUEST_PORTS):
            if mappings.get(f'{guest}/tcp') != [{'HostIp': '127.0.0.1', 'HostPort': str(host)}]:
                raise WslcError('Cannot verify loopback-only publication of the server ports.')
        for host_ip, port in udp_ports:
            port = int(port)
            published = mappings.get(f'{port}/udp')
            if published != [{'HostIp': str(host_ip), 'HostPort': str(port)}]:
                raise WslcError('Cannot verify the HDHomeRun stream port publication.')
            if host_ip in ('0.0.0.0', '::') or host_ip.startswith('127.'):
                raise WslcError('HDHomeRun stream ports must be published on one LAN address.')

    def relay_command(self, name):
        """Runs the Perl script it is given on its input, in the container."""
        return [self.executable, 'exec', '-i', name, 'perl', '-']

    def stop_owned(self, name, owner):
        data = self._cleanup_step('inspect', self.inspect_owned, name, owner,
                                  cancellable=False, missing_ok=True)
        if data is None:
            return False
        if data.get('State', {}).get('Running'):
            try:
                self._cleanup_step('stop', self.command, 'stop', '--time', '5', name,
                                   timeout=8, cancellable=False)
            except WslcCommandError as exc:
                # Stop can race with an exit that already deleted the container.
                if not object_missing(exc.output, name):
                    raise
                return True
        try:
            self._cleanup_step('remove', self.command, 'remove', name, timeout=5, cancellable=False)
        except WslcCommandError as exc:
            # WSLc may delete on stop, or another cleanup may win the race.
            if not object_missing(exc.output, name):
                raise
        return True

    def _cleanup_step(self, name, operation, *args, **kwargs):
        started = time.monotonic()
        try:
            return operation(*args, **kwargs)
        finally:
            logging.getLogger(__name__).info('Shutdown: WSLc %s took %.3fs', name, time.monotonic() - started)

    def logs_owned(self, name, owner, *, tail=200):
        # Startup tracing asks for a longer tail once. Steady monitoring stays short.
        tail = int(tail)
        if tail < 1 or tail > 1000:
            raise WslcError('Server log request is out of range.')
        self.inspect_owned(name, owner)
        return self.command('logs', '--tail', str(tail), name, timeout=5)

    def monitor_owned(self, name, owner, ports, udp_ports=()):
        """Verify ownership/running state/publication once before reading logs."""
        self.verify_running(name, owner, ports, udp_ports)
        return self.command('logs', '--tail', '200', name, timeout=5)
