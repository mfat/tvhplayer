import pytest
from PyQt6.QtCore import QProcess

from tvhplayer.core.windows_wslc import WslcPrerequisiteError
from tvhplayer.core.windows_prerequisites import failed_checks, setup_checks
from tvhplayer.windows_backend_setup import WindowsBackendSetup
from tvhplayer.windows_setup_checks import SETUP_STEPS
from tvhplayer.wslc_builtin_supervisor import WslcBuiltinSupervisor


def _resume(host):
    from tvhplayer.tvhplayer import TVHeadendClient
    host.save_config = lambda: None
    host._offer_windows_backend_setup = lambda restarted=0: (
        TVHeadendClient._offer_windows_backend_setup(host, restarted))
    TVHeadendClient._resume_windows_backend_setup(host)


def test_success_without_reboot_prompt_still_requires_windows_restart(tmp_path, qapp):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('WSL missing', 'install')
    dialog = WindowsBackendSetup(supervisor)
    dialog._installed(0, QProcess.ExitStatus.NormalExit)
    assert 'even if Windows did not show a reboot prompt' in dialog.message.text()
    from tvhplayer.core.windows_prerequisites import pending_setup
    assert pending_setup(supervisor.config_dir)['stage'] == 'restart_required'
    assert dialog.install.isHidden()
    dialog.reject()


def test_unknown_state_requires_check_before_offering_install(tmp_path, qapp):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    dialog = WindowsBackendSetup(supervisor)
    assert dialog.install.isHidden()
    assert dialog.check.isEnabled()
    dialog.reject()


def test_bios_blocker_cannot_launch_installer_and_can_transition_to_repair(tmp_path, qapp, monkeypatch):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('Enable BIOS virtualization', 'bios')
    dialog = WindowsBackendSetup(supervisor)
    calls = []
    monkeypatch.setattr(QProcess, 'start', lambda *args: calls.append(args))
    dialog._install()
    assert calls == []
    assert dialog.install.isHidden()
    supervisor.setup_issue = WslcPrerequisiteError('Enable Virtual Machine Platform', 'repair')
    supervisor.failed.emit(str(supervisor.setup_issue))
    assert not dialog.install.isHidden()
    assert dialog.install.isEnabled()
    assert 'Virtual Machine Platform' in dialog.install.text()
    dialog.reject()


def test_update_success_rechecks_server_instead_of_declaring_setup_complete(tmp_path, qapp, monkeypatch):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('Old WSL', 'update')
    calls = []
    monkeypatch.setattr(supervisor, 'start', lambda: calls.append('check'))
    dialog = WindowsBackendSetup(supervisor)
    dialog._installed(0, QProcess.ExitStatus.NormalExit)
    assert calls == ['check']
    assert dialog.progress.isHidden() is False
    dialog.reject()


def test_reopening_app_resumes_saved_setup_even_without_autostart(tmp_path, qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    from tvhplayer.core.windows_prerequisites import save_setup
    calls = []
    supervisor = SimpleNamespace(config_dir=tmp_path / 'config', is_running=lambda: False,
                                 start=lambda: calls.append('verify_and_start'))
    host = SimpleNamespace(builtin=supervisor, background=SimpleNamespace(hidden=False),
                           current_server=lambda: {'builtin': True}, config={},
                           show_windows_backend_setup=lambda: calls.append('show_setup'))
    _resume(host)
    assert calls == []
    save_setup(supervisor.config_dir, 'restart_required', 'repair')
    _resume(host)
    assert calls == ['show_setup', 'verify_and_start']


def test_disabled_backend_never_resumes_setup_on_launch(tmp_path, qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    from tvhplayer.core.windows_prerequisites import save_setup
    calls = []
    supervisor = SimpleNamespace(config_dir=tmp_path / 'config', disabled=True,
                                 start=lambda: calls.append('start'))
    host = SimpleNamespace(builtin=supervisor, background=SimpleNamespace(hidden=False),
                           show_windows_backend_setup=lambda: calls.append('dialog'))
    save_setup(supervisor.config_dir, 'disabled', 'bios')
    _resume(host)
    assert calls == []


def test_unexpected_failure_preserves_summary_and_technical_diagnostic(tmp_path, qapp):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    dialog = WindowsBackendSetup(supervisor)
    supervisor.failed.emit('Could not secure the backend settings folder: Access denied')
    assert 'settings folder' in dialog.message.text()
    assert 'Access denied' in dialog.checklist.details_text.toPlainText()
    dialog.reject()


def test_channel_list_spinner_stays_on_loading_channels(qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    shown = []
    status = []
    host = SimpleNamespace(
        _channels=[],
        current_server=lambda: {'builtin': True, 'name': 'Built-in Server'},
        _show_channel_state=lambda text, busy=False, retry=False: shown.append((text, busy, retry)),
        statusbar=SimpleNamespace(showMessage=status.append),
        builtin=SimpleNamespace(status='installing'),
        background=SimpleNamespace(hidden=False),
    )
    TVHeadendClient._on_builtin_progress(host, 'Checking the server image…')
    TVHeadendClient._on_builtin_phase(host, 'installing')
    assert shown == [('Loading channels', True, False), ('Loading channels', True, False)]
    assert status == ['Checking the server image…']
    host._channels = [{'name': 'One'}]
    TVHeadendClient._on_builtin_progress(host, 'Applying server settings…')
    assert shown == [('Loading channels', True, False), ('Loading channels', True, False)]
    assert status == ['Checking the server image…']


def test_setup_progress_shows_specific_stage_without_marking_server_ready(tmp_path, qapp):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    dialog = WindowsBackendSetup(supervisor)
    supervisor.setup_progress.emit('Verifying the server files…')
    assert dialog.message.text() == 'Verifying the server files…'
    assert not dialog.progress.isHidden()
    assert dialog.checklist.isHidden()
    dialog.reject()


def test_login_launch_defers_pending_backend_setup_until_window_is_open(tmp_path, qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    from tvhplayer.core.windows_prerequisites import save_setup
    calls = []
    supervisor = SimpleNamespace(config_dir=tmp_path / 'config', is_running=lambda: False,
                                 start=lambda: calls.append('start'))
    background = SimpleNamespace(hidden=True, deferred_backend_setup=False)
    host = SimpleNamespace(builtin=supervisor, background=background,
                           current_server=lambda: {'builtin': True}, config={},
                           show_windows_backend_setup=lambda: calls.append('dialog'))
    save_setup(supervisor.config_dir, 'restart_required', 'repair')
    _resume(host)
    assert background.deferred_backend_setup
    assert not calls
    background.hidden = False
    _resume(host)
    assert calls == ['dialog', 'start']


def test_unfinished_setup_does_not_nag_someone_who_uses_another_server(tmp_path, qapp):
    # The setup window opened at every start, whichever server was selected (#101).
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    from tvhplayer.core.windows_prerequisites import save_setup
    calls = []
    supervisor = SimpleNamespace(config_dir=tmp_path / 'config', is_running=lambda: False,
                                 start=lambda: calls.append('start'))
    host = SimpleNamespace(builtin=supervisor, background=SimpleNamespace(hidden=False),
                           current_server=lambda: {'name': 'Remote', 'url': 'http://tv:9981'}, config={},
                           show_windows_backend_setup=lambda: calls.append('dialog'))
    save_setup(supervisor.config_dir, 'check_required', 'install')
    _resume(host)
    assert calls == []
    # Asked to start with the app, the built-in server is in use.
    host.config = {'builtin_autostart': True}
    _resume(host)
    assert calls == ['dialog', 'start']


def _shown_text(widget):
    from PyQt6.QtWidgets import QLabel, QPushButton
    return [child.text() for kind in (QLabel, QPushButton) for child in widget.findChildren(kind)
            if child.isVisibleTo(widget)]


@pytest.mark.parametrize('action, state, installed, version', [
    ('install', {'firmware': True, 'feature': 1}, False, None),
    # Installing WSL turns on the Windows feature too, so that is not a second step.
    ('install', {'hypervisor': True, 'firmware': False, 'feature': 2}, False, None),
    ('update', {'firmware': True, 'feature': 1}, True, (2, 1, 0)),
    ('repair', {'firmware': True, 'feature': 2}, True, (3, 0, 3)),
    ('reboot', {}, None, None),
])
def test_a_first_time_step_does_not_look_like_an_error(tmp_path, qapp, action, state, installed, version):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('WSL Containers is missing.', action)
    supervisor.setup_checks = failed_checks(setup_checks(state, installed, version), action)
    supervisor.last_error = str(supervisor.setup_issue)
    dialog = WindowsBackendSetup(supervisor)
    for _ in range(2):
        words = ' '.join(_shown_text(dialog))
        for alarming in ('needs attention', 'Fix the items', 'not checked', 'could not', 'Technical details'):
            assert alarming not in words
        assert dialog.heading.text() == SETUP_STEPS[action][0]
        assert len(dialog.checklist.labels) == 1
        assert next(iter(dialog.checklist.labels.values())).accessibleName().startswith('To do: ')
        assert (action in dialog.checklist.buttons) == (action != 'reboot')
        assert (dialog.install if action != 'reboot' else dialog.check).isDefault()
        # Checking again and finding the same is not an error either.
        supervisor.failed.emit(supervisor.last_error)
    dialog.reject()


def test_a_real_fault_after_a_setup_step_is_shown_as_one(tmp_path, qapp):
    supervisor = WslcBuiltinSupervisor(tmp_path / 'config', tmp_path / 'bundle')
    supervisor.setup_issue = WslcPrerequisiteError('WSL is missing', 'install')
    dialog = WindowsBackendSetup(supervisor)
    supervisor.setup_progress.emit('Checking Windows support…')
    assert dialog.heading.text() == 'Getting the built-in server ready'
    supervisor.setup_issue = WslcPrerequisiteError('WSL could not start', 'diagnose')
    supervisor.setup_checks = failed_checks(setup_checks({'feature': 1}, True, (3, 0, 3)), 'diagnose')
    supervisor.failed.emit('WSL could not start')
    assert dialog.heading.text() == 'The built-in server needs attention'
    assert 'Technical details' in _shown_text(dialog)
    assert 'server' in dialog.checklist.help_labels
    dialog.reject()


def test_channel_list_shows_the_setup_step_in_place_of_a_problem(tmp_path, qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import ChannelListState, TVHeadendClient
    state, status, opened = ChannelListState(), [], []
    issue = WslcPrerequisiteError('WSL Containers is missing.', 'install')
    host = SimpleNamespace(
        _channels=[], config={}, channel_state=state, background=SimpleNamespace(hidden=False),
        builtin=SimpleNamespace(setup_issue=issue, last_error=str(issue),
                                setup_checks=failed_checks(setup_checks({}, False), 'install')),
        current_server=lambda: {'builtin': True}, statusbar=SimpleNamespace(showMessage=status.append),
        _show_channel_state=state.show_state, _builtin_setup_step=TVHeadendClient._builtin_setup_step,
        _show_builtin_problem=lambda: TVHeadendClient._show_builtin_problem(host),
        save_config=lambda: None, show_windows_backend_setup=lambda: opened.append(True))
    host._offer_windows_backend_setup = lambda: TVHeadendClient._offer_windows_backend_setup(host)
    TVHeadendClient._on_builtin_failed(host, str(issue))
    assert status == ['Install WSL to use the built-in server']
    assert opened == [True]
    words = ' '.join(_shown_text(state))
    assert 'Install WSL to use the built-in server' in words
    assert 'attention' not in words and 'Technical details' not in words and 'not checked' not in words
    # A fault keeps its warning and its details.
    host.builtin.setup_issue = WslcPrerequisiteError('WSL could not start', 'diagnose')
    host.builtin.setup_checks = failed_checks(setup_checks({}, True, (3, 0, 3)), 'diagnose')
    TVHeadendClient._on_builtin_failed(host, 'WSL could not start')
    assert status[-1] == 'The built-in server needs attention.'
    assert 'Technical details' in _shown_text(state)


def _windows_host(tmp_path, config):
    """A window whose built-in server is selected and lacks WSL."""
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    opened, saved = [], []
    issue = WslcPrerequisiteError('WSL is missing', 'install')
    host = SimpleNamespace(
        _channels=[], config=config, background=SimpleNamespace(hidden=False),
        builtin=SimpleNamespace(setup_issue=issue, setup_checks=[], config_dir=tmp_path / 'config',
                                is_running=lambda: False, start=lambda: None),
        current_server=lambda: {'builtin': True}, statusbar=SimpleNamespace(showMessage=lambda _text: None),
        _builtin_setup_step=TVHeadendClient._builtin_setup_step, _show_builtin_problem=lambda: None,
        save_config=lambda: saved.append(dict(config)), show_windows_backend_setup=lambda: opened.append(True))
    host._offer_windows_backend_setup = lambda restarted=0: (
        TVHeadendClient._offer_windows_backend_setup(host, restarted))
    host.fail = lambda: TVHeadendClient._on_builtin_failed(host, str(issue))
    return host, opened, saved


def test_the_setup_window_opens_by_itself_only_once(tmp_path, qapp):
    from tvhplayer.core.windows_prerequisites import save_setup
    config = {}
    host, opened, saved = _windows_host(tmp_path, config)
    for _ in range(3):
        host.fail()
    assert opened == [True] and saved[-1]['setup_window_shown']
    # Nor at the next start of the app, though setup is unfinished.
    save_setup(host.builtin.config_dir, 'check_required', 'install')
    host, opened, _saved = _windows_host(tmp_path, dict(saved[-1]))
    _resume(host)
    host.fail()
    assert opened == []


def test_the_setup_window_returns_once_after_the_restart_it_asked_for(tmp_path, qapp, monkeypatch):
    from tvhplayer.core import windows_prerequisites as prerequisites
    boot = [1000.0]
    monkeypatch.setattr(prerequisites, 'windows_boot_time', lambda: boot[0])
    config = {'setup_window_shown': 1}
    host, opened, _saved = _windows_host(tmp_path, config)
    prerequisites.save_setup(host.builtin.config_dir, 'restart_required', 'install')
    # Only the app was restarted.
    _resume(host)
    assert opened == []
    boot[0] = 5000.0
    _resume(host)
    host.fail()
    _resume(host)
    assert opened == [True]
    # Another install and restart is another reason.
    prerequisites.save_setup(host.builtin.config_dir, 'restart_required', 'install')
    boot[0] = 9000.0
    _resume(host)
    assert opened == [True, True]


def test_a_server_that_worked_may_ask_for_setup_again(tmp_path, qapp):
    from types import SimpleNamespace
    from tvhplayer.tvhplayer import TVHeadendClient
    config = {'setup_window_shown': 1, 'portal_port': 0}
    host, opened, _saved = _windows_host(tmp_path, config)
    ready = SimpleNamespace(servers=[], config=config, builtin=None, _builtin_credentials=lambda: ('', ''),
                            current_server=lambda: {'name': 'Remote'}, _load_guides_after_start=lambda _server: None)
    TVHeadendClient._on_builtin_ready(ready, 9981, 9982)
    host.fail()
    assert opened == [True]
