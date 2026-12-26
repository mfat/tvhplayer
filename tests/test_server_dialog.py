import os
import sys
import time

import pytest
from builds import optional, set_backend
from tvhplayer import server_ui

connection_problem, = optional('server_jobs', 'connection_problem')

_app = None


@pytest.fixture
def ui(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.modules.pop('tvhplayer.tvhplayer', None)
    import tvhplayer.tvhplayer as module
    from PyQt6.QtWidgets import QApplication

    global _app
    _app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(module.QMessageBox, 'warning', lambda *a, **k: None)
    class Backend:
        def ping(self):
            pass

        def close(self):
            pass

    set_backend(monkeypatch, module, lambda server: Backend())
    return module


def _answer(monkeypatch, ui, *names):
    """Answer the questions asked, in order, by the name of the button."""
    answers, asked = list(names), []

    def answer(box):
        asked.append(box.text())
        return ui.QMessageBox.StandardButton[answers.pop(0)]

    monkeypatch.setattr(ui.QMessageBox, 'exec', answer)
    return asked


def _editing(ui, *servers):
    dialog = ui.TvSourcesDialog()
    dialog.load_servers(list(servers) or [_remote()])
    dialog.edit_server()
    return dialog


def _remote(name='UK', url='http://192.168.1.20:9981', **extra):
    server = {'name': name, 'url': url, 'username': '', 'password': '', 'protocol': 'http', 'htsp_port': 9982}
    server.update(extra)
    return server


def _status(ui, dialog):
    """How the selected server is, as the list says."""
    return dialog.server_list.currentItem().data(ui.SERVER_STATUS_ROLE)


def _wait(condition, timeout=3.0):
    from PyQt6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_address_check_messages(ui):
    check = ui.validate_server_url
    assert check('') == "Enter the server address"
    assert check('192.168.1.20:9981') == ""
    assert check('myserver') == ""
    assert check('ftp://myserver') == "Use http:// or https://"
    assert check('http://host:99999') == "Port must be between 1 and 65535"
    assert check('http://host:abc') == "Invalid port number"
    assert check('http://:9981') == "Enter a host name or IP address"
    assert check('http://192.168.1:9981') == "Invalid IP address format"
    assert check('http://192.168.1.300:9981') == "IP numbers must be between 0 and 255"
    assert check('https://tvh.example.net:9981/tvh') == ""
    assert check('http://127.0.0.1:9981') == ""


def test_an_edit_is_a_draft_until_saved(ui):
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote(username='tv')])
    saved = []
    dialog.applied.connect(saved.append)
    # The fields are there at once, with nothing to save yet.
    assert dialog.username_input.text() == 'tv'
    assert not dialog.save_btn.isEnabled() and dialog.cancel_btn.isHidden()
    dialog.name_input.setText('Home')
    assert dialog.save_btn.isEnabled() and not dialog.cancel_btn.isHidden()
    assert dialog.servers[0]['name'] == 'UK' and dialog.server_list.item(0).text() == 'UK'

    dialog.protocol_combo.setCurrentIndex(dialog.protocol_combo.findData('htsp'))
    assert not dialog.htsp_port_input.isHidden()
    dialog.protocol_combo.setCurrentIndex(dialog.protocol_combo.findData('http'))
    assert dialog.htsp_port_input.isHidden()

    dialog.save_btn.click()
    assert not dialog.save_btn.isEnabled() and dialog.cancel_btn.isHidden()
    assert saved[0][0]['name'] == dialog.servers[0]['name'] == dialog.server_list.item(0).text() == 'Home'
    # Changed back to what it was, there is nothing to save.
    dialog.name_input.setText('Changed')
    dialog.name_input.setText('Home')
    assert not dialog.save_btn.isEnabled()
    dialog.name_input.returnPressed.emit()
    dialog.reject()
    assert len(saved) == 1


def test_cancel_forgets_the_edit(ui):
    dialog = _editing(ui)
    saved = []
    dialog.applied.connect(saved.append)
    dialog.url_input.setText('ftp://invalid')
    dialog.cancel_btn.click()
    assert dialog.servers == [_remote()] and not saved
    assert dialog.url_input.text() == _remote()['url'] and dialog.cancel_btn.isHidden()
    dialog.reject()
    assert dialog.result() == ui.QDialog.DialogCode.Rejected


def test_passing_through_an_address_without_a_port_is_no_change(ui):
    dialog = _editing(ui, _remote(url='http://tvh.example'))
    dialog.url_input.editingFinished.emit()
    assert dialog.url_input.text() == 'http://tvh.example:9981' and not dialog.save_btn.isEnabled()
    dialog.reject()


@pytest.mark.servers
@pytest.mark.parametrize('leave', ['close', 'other server'])
def test_leaving_an_edit_asks_about_it(ui, monkeypatch, leave):
    dialog = _editing(ui, _remote(), _remote('B', 'http://other:9981'))
    dialog.show()
    saved = []
    dialog.applied.connect(saved.append)

    def go():
        dialog.reject() if leave == 'close' else dialog.server_list.setCurrentRow(1)

    dialog.name_input.setText('Home')
    asked = _answer(monkeypatch, ui, 'Cancel', 'Save')
    go()
    # Stayed, with the edit as it was.
    assert dialog.isVisible() and dialog.server_list.currentRow() == 0 and dialog.name_input.text() == 'Home'
    assert not saved
    go()
    assert asked == ['Save the changes to Home?'] * 2
    assert [server['name'] for server in saved[0]] == ['Home', 'B']
    if leave == 'close':
        assert not dialog.isVisible()
    else:
        assert dialog.server_list.currentRow() == 1 and dialog.name_input.text() == 'B'
        dialog.server_list.setCurrentRow(0)
        dialog.edit_server()
        dialog.name_input.setText('Unsaved')
        _answer(monkeypatch, ui, 'Discard')
        go()
        assert dialog.servers[0]['name'] == 'Home' and len(saved) == 1
        dialog.reject()


def test_an_invalid_edit_is_not_saved_on_the_way_to_another_server(ui, monkeypatch):
    dialog = _editing(ui, _remote(), _remote('B', 'http://other:9981'))
    dialog.url_input.setText('ftp://invalid')
    _answer(monkeypatch, ui, 'Save')
    dialog.server_list.setCurrentRow(1)
    assert dialog.server_list.currentRow() == 0 and dialog.url_input.text() == 'ftp://invalid'
    dialog.cancel_edit()
    dialog.reject()


@pytest.mark.servers
def test_portless_address_is_normalized_on_edit_and_save(ui):
    dialog = _editing(ui, _remote(url='http://tvh.example/tvh'))
    dialog.url_input.editingFinished.emit()
    assert dialog.url_input.text() == 'http://tvh.example:9981/tvh'
    dialog.url_input.setText('http://other.example')
    assert dialog.save_edit()
    assert dialog.servers[0]['url'] == 'http://other.example:9981'
    dialog.reject()


@pytest.mark.servers
@pytest.mark.parametrize('address, expected', [
    ('myserver', 'http://myserver:9981'),
    ('127.0.0.1', 'http://127.0.0.1:9981'),
    ('myserver:8080/tvh', 'http://myserver:8080/tvh'),
    ('  myserver  ', 'http://myserver:9981'),
    ('https://myserver', 'https://myserver'),
    ('http://[::1]:9981', 'http://[::1]:9981'),
    ('[::1]', 'http://[::1]:9981'),
    ('https://[2001:db8::1]/tvh', 'https://[2001:db8::1]/tvh'),
])
def test_scheme_is_normalized_on_focus_loss_and_apply(ui, address, expected):
    dialog = _editing(ui)
    dialog.url_input.setText(address)
    dialog.url_input.editingFinished.emit()
    assert dialog.url_input.text() == expected
    dialog.url_input.setText(address)
    assert dialog.save_edit()
    assert dialog.servers[0]['url'] == expected
    dialog.reject()


@pytest.mark.parametrize('address', ['myserver?x=1', 'http://host#frag', 'host?', 'host#'])
def test_query_and_fragment_are_rejected_without_rewriting(ui, address):
    dialog = _editing(ui)
    dialog.url_input.setText(address)
    dialog.url_input.editingFinished.emit()
    assert dialog.url_input.text() == address
    assert not dialog.test_btn.isEnabled()
    assert not dialog.save_edit()
    assert 'query or fragment' in dialog.url_hint.text()


@pytest.mark.servers
def test_bad_address_is_flagged_and_not_saved(ui):
    dialog = _editing(ui)
    dialog.url_input.setText('ftp://192.168.1.20:9981')
    assert dialog.url_hint.text() == "Use http:// or https://"
    assert not dialog.test_btn.isEnabled()
    assert not dialog.open_web_action.isEnabled()
    dialog.save_btn.click()
    assert dialog.cancel_btn.isVisibleTo(dialog) and dialog.servers == [_remote()]
    dialog.url_input.setText('http://192.168.1.21:9981')
    assert dialog.url_hint.text() == '' and dialog.test_btn.isEnabled()
    dialog.save_btn.click()
    assert dialog.servers[0]['url'] == 'http://192.168.1.21:9981'
    dialog.reject()


@pytest.mark.servers
def test_add_duplicate_and_remove(ui, monkeypatch):
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote('A'), _remote('B')])
    saved = []
    dialog.applied.connect(lambda servers: saved.append([server['name'] for server in servers]))

    dialog.add_server()
    assert dialog.server_list.currentRow() == 2
    assert dialog.name_input.selectedText() == 'New server'
    assert dialog.protocol_combo.currentData() == 'htsp'
    # An empty address is not called wrong yet.
    assert _status(ui, dialog) == "Not set up yet" and dialog.url_hint.text() == ''
    dialog.cancel_btn.click()
    assert dialog.server_list.count() == len(dialog.servers) == 2 and not saved
    dialog.add_server()
    dialog.url_input.setText('new.local')
    dialog.save_btn.click()
    assert saved == [['A', 'B', 'New server']] and dialog.servers[2]['url'] == 'http://new.local:9981'

    dialog.server_list.setCurrentRow(0)
    dialog.duplicate_server()
    assert dialog.server_list.currentRow() == 1 and dialog.name_input.text() == 'A (copy)'
    assert len(saved) == 1
    dialog.save_btn.click()
    assert saved[-1] == ['A', 'A (copy)', 'B', 'New server']
    assert dialog.servers[1] is not dialog.servers[0]

    dialog.server_list.setCurrentRow(3)
    dialog.remove_server()
    assert dialog.confirm.findChild(ui.QLabel).text() == 'Remove New server from TVHplayer? The server itself is not changed.'
    dialog.confirm.keep_btn.click()
    assert len(dialog.servers) == 4 and dialog.confirm.isHidden()
    # The question is not answered for another server.
    dialog.remove_server()
    dialog.server_list.setCurrentRow(2)
    assert dialog.confirm.isHidden()
    dialog.server_list.setCurrentRow(3)
    dialog.remove_server()
    dialog.confirm.remove_btn.click()
    assert saved[-1] == ['A', 'A (copy)', 'B'] and dialog.server_list.currentRow() == 2
    dialog.server_list.setCurrentRow(0)
    dialog.remove_server()
    dialog.confirm.remove_btn.click()
    assert dialog.server_list.currentRow() == 0 and dialog.name_input.text() == 'A (copy)'
    dialog.reject()


def test_opening_checks_all_valid_remote_servers_once(ui, monkeypatch):
    from PyQt6.QtCore import QObject, pyqtSignal

    started = []

    class Test(QObject):
        done = pyqtSignal(int, bool, int, str)

        def __init__(self, server, token):
            super().__init__()
            self.server, self.token = dict(server), token

        def start(self):
            started.append(self)

    monkeypatch.setattr(ui, 'ConnectionTest', Test)
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([
        _remote('A'), _remote('B'), _remote('Local', builtin=True),
        _remote('Invalid', 'ftp://host'),
    ])
    dialog.show()
    assert [test.server['name'] for test in started] == ['A', 'B']
    assert dialog.server_list.currentRow() == 0
    assert dialog.server_list.item(1).data(ui.SERVER_STATUS_ROLE) == 'Connecting…'
    dialog.test_connection()
    assert len(started) == 2
    started[0].done.emit(started[0].token, True, 10, '')
    started[1].done.emit(started[1].token, False, 10, 'unreachable')
    assert dialog.server_list.item(0).data(ui.SERVER_STATUS_ROLE) == 'Connected'
    assert dialog.server_list.item(1).data(ui.SERVER_STATUS_ROLE) == 'Cannot be reached'
    dialog.hide()
    dialog.show()
    assert len(started) == 2
    dialog.edit_server()
    dialog.test_connection()
    assert len(started) == 3
    # For what the fields said before they changed.
    dialog.username_input.setText('Edited')
    started[2].done.emit(started[2].token, True, 10, '')
    assert dialog.test_label.text() == ''
    dialog.cancel_edit()
    dialog.reject()


@pytest.mark.servers
def test_a_server_that_cannot_be_reached_opens_for_editing(ui, monkeypatch):
    class Backend:
        def __init__(self, server):
            self.server = server

        def ping(self):
            if 'bad' in self.server['url']:
                raise ConnectionError('connection timed out')

        def close(self):
            pass

    set_backend(monkeypatch, ui, Backend)
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote(), _remote('Cabin', 'http://bad.local:9981')])
    assert _status(ui, dialog) == "Not checked"
    dialog.test_btn.click()
    assert _wait(lambda: dialog.test_label.text().startswith("Connected in "))
    # The fields say what is saved, so it is known of the server in the list too.
    assert dialog.server_list.item(0).data(ui.SERVER_STATUS_ROLE) == 'Connected'

    dialog.server_list.setCurrentRow(1)
    dialog.test_btn.click()
    assert _wait(lambda: _status(ui, dialog) == "Cannot be reached")
    assert dialog.cancel_btn.isHidden()
    assert dialog.problem_label.text().startswith('Nothing answers at this address.')
    assert 'timed out' not in dialog.problem_label.text()
    assert dialog.save_btn.text().replace('&', '') == 'Save and Connect' and dialog.save_btn.isEnabled()
    # Nothing was changed, so nothing is asked.
    dialog.server_list.setCurrentRow(0)
    dialog.server_list.setCurrentRow(1)
    assert _status(ui, dialog) == "Cannot be reached"

    # The right address connects.
    dialog.url_input.setText('http://good.local:9981')
    assert dialog.test_label.text() == '' and dialog.problem_label.text() == ''
    dialog.save_btn.click()
    assert _wait(lambda: _status(ui, dialog) == "Connected")
    assert dialog.save_btn.text().replace('&', '') == 'Save' and not dialog.save_btn.isEnabled()
    dialog.reject()


@pytest.mark.servers
def test_a_test_the_user_asks_for_shows_that_it_ran(ui, monkeypatch):
    # A near server answered so fast that the button seemed to do nothing.
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote()])
    dialog.show()
    assert _wait(lambda: _status(ui, dialog) == 'Connected')
    dialog.test_btn.click()
    started = time.monotonic()
    assert dialog.test_label.text() == 'Connecting…' and not dialog.test_btn.isEnabled()
    assert _wait(lambda: dialog.test_label.text().startswith('Connected in '))
    assert time.monotonic() - started >= ui.SHOW_TEST_MS / 1000 - 0.05
    assert dialog.test_btn.isEnabled()
    assert dialog.server_list.item(0).data(ui.SERVER_STATUS_ROLE) == 'Connected'
    # Closed before the answer is shown, it is dropped.
    dialog.test_btn.click()
    dialog.reject()
    _wait(lambda: False, timeout=ui.SHOW_TEST_MS / 1000 + 0.2)
    assert dialog.test_label.text() == 'Connecting…'


@pytest.mark.servers
def test_connection_problems_in_plain_words(ui):
    from tvhplayer.core.errors import TvhAuthError, TvhConnectionError, TvhProtocolError

    assert 'username and password' in connection_problem(TvhAuthError('HTTP 401'))
    for error in (TvhConnectionError('x'), OSError('x'), TimeoutError('x')):
        assert connection_problem(error).startswith('Nothing answers')
    assert 'could not be understood' in connection_problem(TvhProtocolError('bad json'))


@pytest.mark.servers
@pytest.mark.parametrize('http_error', [None, 'TLS handshake failed'])
def test_htsp_connection_requires_working_http_endpoint(ui, monkeypatch, http_error):
    checked, closed, results = [], [], []

    class Backend:
        def __init__(self, server):
            self.server = server

        def ping(self):
            checked.append(dict(self.server))
            if self.server['protocol'] == 'http':
                assert closed == ['htsp']
            if self.server['protocol'] == 'http' and http_error:
                raise ConnectionError(http_error)

        def close(self):
            closed.append(self.server['protocol'])

    set_backend(monkeypatch, ui, Backend)
    server = _remote(url='https://127.0.0.1:9981', protocol='htsp')
    test = ui.ConnectionTest(server, 1)
    test.done.connect(lambda *result: results.append(result))
    test._run()
    assert [entry['protocol'] for entry in checked] == ['htsp', 'http']
    assert all(entry['url'] == server['url'] for entry in checked)
    assert sorted(closed) == ['htsp', 'http']
    assert server['protocol'] == 'htsp'
    assert results[0][1] is True
    if http_error:
        assert results[0][3].startswith('Live TV works') and http_error not in results[0][3]
        dialog = ui.TvSourcesDialog()
        dialog.load_servers([server])
        dialog.test_results[id(dialog.servers[0])] = {
            'phase': 'done', 'ok': True, 'ms': 10, 'error': results[0][3],
        }
        dialog._refresh_selected()
        assert _status(ui, dialog) == dialog.test_label.text() == 'Partly connected'
        assert dialog.problem_label.text().startswith('Live TV works')


@pytest.mark.servers
@pytest.mark.parametrize('change, reloads, selected', [
    ('rename_other', 0, 0), ('rename_active', 0, 0),
    ('remove_other', 0, 0), ('move_active', 0, 1),
    ('change_active', 1, 0), ('autostart', 0, 0),
])
def test_apply_persists_and_only_reloads_changed_active_connection(ui, monkeypatch, change, reloads, selected):
    from types import SimpleNamespace
    from PyQt6.QtWidgets import QWidget, QComboBox

    class Window(QWidget):
        current_server = ui.MainWindow.current_server
        _apply_servers = ui.MainWindow._apply_servers
        _usable_servers = staticmethod(ui.MainWindow._usable_servers)
        _direct_source = ui.MainWindow._direct_source
        _shown_key = ui.MainWindow._shown_key
        _read_here = ui.MainWindow._read_here
        selected_source = ui.MainWindow.selected_source
        _chosen_of = ui.MainWindow._chosen_of
        _chosen_source = ui.MainWindow._chosen_source
        _fill_source_picker = ui.MainWindow._fill_source_picker
        _direct_sources = _servers_aside = ()

        def __init__(self):
            super().__init__()
            self.servers = [{**_remote('A'), 'id': 'a'}, {**_remote('B', 'http://other:9981'), 'id': 'b'}]
            self._connection_changes = {}
            self.server_combo = ui.ServerPicker()
            self.server_combo.addItems(['A', 'B'])
            self.builtin = None
            self.sources = ui.SourceRegistry()
            self.sources.register(ui.ServerProvider(lambda: self.servers, None))
            self.config = {'builtin_http_port': 9981, 'builtin_htsp_port': 9982, 'builtin_autostart': True}
            self.config_store = SimpleNamespace(servers=self.servers)
            self.saved = []
            self.closed = self.fetched = 0

        def _builtin_credentials(self):
            return ('', '')

        def save_config(self):
            self.saved.append((dict(self.config), [dict(s) for s in self.servers]))

        def close_backend(self):
            self.closed += 1

        def fetch_channels(self):
            self.fetched += 1

        def _clear_channels(self):
            self.cleared = True

        def _source_changed(self):
            assert self.cleared
            self.close_backend()
            self.fetch_channels()

    class Dialog(ui.TvSourcesDialog):
        def exec(self):
            if change == 'rename_other':
                self.servers[1]['name'] = 'Renamed'
            elif change == 'rename_active':
                self.servers[0]['name'] = 'Renamed'
            elif change == 'remove_other':
                self.servers.pop()
            elif change == 'move_active':
                self.servers.reverse()
            elif change == 'change_active':
                self.servers[0]['url'] = 'http://new:9981'
            else:
                self.parent().config['builtin_autostart'] = False
            self.applied.emit(self.servers)
            return self.DialogCode.Rejected

    monkeypatch.setattr(ui, 'TvSourcesDialog', Dialog)
    window = Window()
    ui.MainWindow.manage_sources(window)
    assert len(window.saved) == 1
    assert window.closed == window.fetched == reloads
    assert window.server_combo.currentIndex() == selected
    if change == 'autostart':
        assert window.saved[0][0]['builtin_autostart'] is False


def test_connection_key_accepts_builtin_without_address(ui):
    builtin = {'name': 'Built-in', 'url': '', 'builtin': True, 'protocol': 'htsp'}
    assert ui.server_connection_key(builtin)[0] == ''
    assert ui.server_connection_key(_remote(url='http://tvh.example'))[0] == 'http://tvh.example:9981'


def test_normalizing_address_keeps_connection_result(ui):
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote(url='http://tvh.example')])
    result = {'phase': 'done', 'ok': True, 'ms': 10, 'error': ''}
    dialog.test_results[id(dialog.servers[0])] = result
    dialog.edit_server()
    dialog.url_input.editingFinished.emit()
    assert dialog.url_input.text() == 'http://tvh.example:9981'
    assert dialog.test_label.text() == 'Connected in 10 ms'
    dialog.url_input.setText('http://tvh.example:80')
    assert dialog.test_label.text() == ''


def test_name_edit_keeps_connection_result(ui):
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote()])
    result = {'phase': 'done', 'ok': True, 'ms': 10, 'error': ''}
    dialog.test_results[id(dialog.servers[0])] = result
    dialog.edit_server()
    dialog.name_input.setText('Renamed')
    assert dialog.test_label.text() == 'Connected in 10 ms'
    assert dialog.save_edit() and _status(ui, dialog) == 'Connected'
    assert dialog.test_results[id(dialog.servers[0])] is result


@pytest.mark.parametrize('url, expected', [
    ('myserver', 'http://myserver:9981'),
    ('http://myserver', 'http://myserver:9981'),
    ('http://myserver:80', 'http://myserver:80'),
    ('https://[::1]/tvh', 'https://[::1]/tvh'),
])
def test_open_web_normalizes_without_requiring_save(ui, monkeypatch, url, expected):
    opened = []
    monkeypatch.setattr(ui.QDesktopServices, 'openUrl', lambda value: opened.append(value.toString()))
    dialog = ui.TvSourcesDialog()
    dialog.load_servers([_remote(url=url)])
    dialog._open_web()
    assert opened == [expected]


@pytest.mark.builtin
@pytest.mark.parametrize('builtin', [False, True])
def test_log_viewer_is_modal_child_of_server_management(ui, monkeypatch, builtin):
    from PyQt6.QtWidgets import QWidget

    class Window(QWidget):
        builtin = None
        show_builtin_log = ui.MainWindow.show_builtin_log
        show_server_log = ui.MainWindow.show_server_log

    class RemoteLog(ui.QDialog):
        def __init__(self, server, parent):
            super().__init__(parent)

    # Exercise the real opening methods without starting a remote log watcher.
    monkeypatch.setattr(ui, 'ServerLogDialog', RemoteLog)
    opened = []

    def inspect_exec(viewer):
        opened.append((viewer.parentWidget(), viewer.windowModality()))
        return ui.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.QDialog, 'exec', inspect_exec)
    window = Window()
    dialog = ui.TvSourcesDialog(window)
    dialog.load_servers([_remote(builtin=builtin)])
    dialog._show_log()
    assert opened == [(dialog, ui.Qt.WindowModality.WindowModal)]


@pytest.mark.servers
def test_builtin_log_streams_preserves_scroll_and_stops_on_close(ui):
    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtWidgets import QApplication

    class Supervisor(QObject):
        log_output = pyqtSignal(str)

        def log_text(self):
            return ''.join(f'line {i}\n' for i in range(200)) + 'partial'

    supervisor = Supervisor()
    dialog = server_ui.BuiltinLogDialog(supervisor)
    dialog.show()
    QApplication.processEvents()
    supervisor.log_output.emit(' completed\n')
    assert dialog.view.toPlainText().endswith('partial completed\n')
    bar = dialog.view.verticalScrollBar()
    assert bar.value() == bar.maximum()
    bar.setValue(20)
    supervisor.log_output.emit('next line\n')
    assert bar.value() == 20
    bar.setValue(bar.maximum())
    supervisor.log_output.emit('last line\n')
    assert bar.value() == bar.maximum()
    dialog.close()
    contents = dialog.view.toPlainText()
    supervisor.log_output.emit('after closing\n')
    assert dialog.view.toPlainText() == contents


def test_builtin_server_page(ui):
    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtWidgets import QWidget

    class Supervisor(QObject):
        status_changed = pyqtSignal(str)

        def __init__(self):
            super().__init__()
            self.status = 'stopped'
            self.http_port = 9981

        def is_running(self):
            return self.status == 'running'

        def start(self):
            self.status = 'running'
            self.status_changed.emit('running')

        def stop(self):
            self.status = 'stopped'
            self.status_changed.emit('stopped')

    class Window(QWidget):
        def __init__(self):
            super().__init__()
            self.builtin = Supervisor()
            self.config = {'builtin_autostart': True}

        def _set_builtin_autostart(self, checked):
            self.config['builtin_autostart'] = checked

    window = Window()
    dialog = ui.TvSourcesDialog(window)
    # HTSP, as the app makes it: the port field was shown for it, squeezed behind the check box.
    builtin = {'name': 'Built-in server', 'url': 'http://127.0.0.1:9981', 'builtin': True, 'protocol': 'htsp'}
    dialog.load_servers([builtin, _remote(protocol='htsp')])
    shown = [field for field in (dialog.name_input, dialog.url_input, dialog.protocol_combo, dialog.htsp_port_input,
                                 dialog.port_label, dialog.username_input, dialog.password_input) if not field.isHidden()]
    assert shown == []
    dialog.server_list.setCurrentRow(1)
    assert not dialog.htsp_port_input.isHidden() and not dialog.port_label.isHidden()
    dialog.server_list.setCurrentRow(0)
    assert dialog.htsp_port_input.isHidden() and dialog.port_label.isHidden()
    assert not dialog.duplicate_action.isVisible() and dialog.remove_btn.isHidden()
    assert dialog.test_btn.isHidden() and not dialog.run_btn.isHidden()
    assert _status(ui, dialog) == "Stopped"
    assert not dialog.open_web_action.isEnabled()

    dialog.run_btn.click()
    assert _status(ui, dialog) == "Running"
    assert dialog.run_btn.text() == "S&top Server"
    assert dialog.open_web_action.isEnabled()
    assert dialog.server_list.item(0).data(ui.SERVER_STATUS_ROLE) == "Running"

    # Its one setting is a switch on the page, taken at once.
    assert dialog.autostart.isChecked() and not dialog.autostart_row.isHidden() and dialog.address_row.isHidden()
    applied = []
    dialog.applied.connect(applied.append)
    dialog.autostart.setChecked(False)
    assert window.config['builtin_autostart'] is False and not dialog._is_dirty() and applied == []
    dialog.server_list.setCurrentRow(1)
    assert dialog.autostart_row.isHidden() and not dialog.address_row.isHidden()
    dialog.server_list.setCurrentRow(0)
    assert not dialog.autostart.isChecked()
    dialog.autostart.setChecked(True)
    assert window.config['builtin_autostart'] is True

    dialog.remove_server()
    assert len(dialog.servers) == 2
    dialog.server_list.setCurrentRow(1)
    assert dialog.duplicate_action.isVisible() and dialog.run_btn.isHidden()
    dialog.reject()
