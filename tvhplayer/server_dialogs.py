"""What the window shows of a TVHeadend server: its status, its log and what is in the way of a recording."""

import time
import threading
import traceback
from datetime import datetime
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QListWidget, QPlainTextEdit, QPushButton, QTabWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout,
)
from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QTextCursor

try:
    from .calls import ServerCall
    from .core.tvheadend import ServerLogFeed, create_backend
    from .core.logs import SERVER_LOG, log_dir
    from .core.dns_errors import report_server_line
    from .core.errors import TvhAuthError
    from .core.models import PROTOCOL_HTSP, PROTOCOL_HTTP
    from .core.playback_status import find_subscription, find_tuner, receiving, signal_report, starting_caption
    from .a11y import describe, prefers_high_contrast, quality_colors, quality_phrase, set_item_access
except ImportError:
    from calls import ServerCall
    from core.tvheadend import ServerLogFeed, create_backend
    from core.logs import SERVER_LOG, log_dir
    from core.dns_errors import report_server_line
    from core.errors import TvhAuthError
    from core.models import PROTOCOL_HTSP, PROTOCOL_HTTP
    from core.playback_status import find_subscription, find_tuner, receiving, signal_report, starting_caption
    from a11y import describe, prefers_high_contrast, quality_colors, quality_phrase, set_item_access


class StartWatch(QObject):
    """Follow the server's status for a channel that is starting, off the UI thread.

    It uses its own backend connection, so it never shares one with the window.
    """

    caption = pyqtSignal(str)
    # Tuner reception as (level, words); empty when the source gives no reading, as IPTV does.
    signal = pyqtSignal(str, str)
    give_up = pyqtSignal()
    # The last it does: nothing of it runs any more, so it can be deleted.
    finished = pyqtSignal()

    def __init__(self, server, channel_name, parent=None):
        super().__init__(parent)
        self._server = dict(server)
        self._name = channel_name
        # Which start it follows, as (play generation, channel), set by the window.
        self.start_of = None
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, name='start-watch', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stopped.set()

    def _run(self):
        backend = None
        started = time.monotonic()
        retried = False
        last = None
        last_signal = None
        try:
            backend = create_backend(self._server)
            while not self._stopped.is_set():
                try:
                    subscription = find_subscription(backend.get_subscriptions(), self._name)
                except Exception:
                    subscription = None
                report = None
                if subscription is not None and not receiving(subscription):
                    try:
                        report = signal_report(find_tuner(subscription, backend.get_inputs()))
                    except Exception:
                        report = None
                retried = retried or (subscription is not None and subscription.state == 'Bad')
                text, done = starting_caption(subscription, time.monotonic() - started, retried)
                if self._stopped.is_set():
                    break
                if text != last:
                    last = text
                    self.caption.emit(text)
                if report != last_signal:
                    last_signal = report
                    self.signal.emit(*(report or ('', '')))
                if done:
                    self.give_up.emit()
                    break
                self._stopped.wait(1.0)
        except Exception as exc:
            print(f"Debug: Start status unavailable: {exc}")
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
            try:
                self.finished.emit()
            except RuntimeError:
                # The window closed meanwhile.
                pass


class ServerLogWatch(QObject):
    """Read a remote server's live log off the UI thread."""

    lines = pyqtSignal(list)
    # Text for the note above the log; empty when there is nothing to say.
    note = pyqtSignal(str)

    RETRY_SECONDS = 5

    def __init__(self, server):
        super().__init__()
        self._server = dict(server)
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, name='server-log', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stopped.set()

    def _run(self):
        feed = None
        try:
            feed = ServerLogFeed(self._server)
            failing = False
            while not self._stopped.is_set():
                try:
                    poll = feed.poll()
                except TvhAuthError:
                    if self._stopped.is_set():
                        break
                    self.note.emit(
                        "The server did not accept this sign-in. "
                        "Check the username and password in the server settings."
                    )
                    break
                except Exception as exc:
                    if self._stopped.is_set():
                        break
                    if not failing:
                        print(f"Debug: Server log unavailable: {exc}")
                    failing = True
                    self.note.emit("Cannot reach the server. Trying again every few seconds.")
                    self._stopped.wait(self.RETRY_SECONDS)
                    continue
                if self._stopped.is_set():
                    break
                if poll.admin is False:
                    self.note.emit(
                        "This account is not an administrator on the server, and "
                        "Tvheadend only sends its log to administrators. "
                        "Sign in with an admin account in the server settings to see it."
                    )
                    break
                if poll.admin or failing:
                    failing = False
                    self.note.emit("")
                if poll.lines:
                    for line in poll.lines:
                        report_server_line(line)
                    self.lines.emit(poll.lines)
        except Exception as exc:
            if not self._stopped.is_set():
                self.note.emit(f"Cannot show this server's log: {exc}")
        finally:
            if feed is not None:
                feed.close()


class BuiltinLogDialog(QDialog):
    """Retained built-in log followed by live process output."""

    def __init__(self, supervisor, parent=None):
        super().__init__(parent)
        self._supervisor = supervisor
        self.setWindowTitle("Built-in server log")
        layout = QVBoxLayout(self)
        where = QLabel(f"The full log is saved in {log_dir() / SERVER_LOG}")
        where.setWordWrap(True)
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(where)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setPlaceholderText("No log yet.")
        describe(self.view, "Built-in server log", "Live log messages, newest at the bottom")
        layout.addWidget(self.view)
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        self.resize(640, 360)
        if supervisor is not None:
            self.add_output(supervisor.log_text())
            supervisor.log_output.connect(self.add_output)
            self.finished.connect(self._stop_updates)

    def add_output(self, text):
        bar = self.view.verticalScrollBar()
        position = bar.value()
        at_end = position == bar.maximum()
        previous_blocks = self.view.document().blockCount()
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        if at_end:
            bar.setValue(bar.maximum())
        else:
            removed = max(0, previous_blocks + text.count('\n') - self.view.document().blockCount())
            bar.setValue(max(0, position - removed))

    def _stop_updates(self):
        if self._supervisor is not None:
            self._supervisor.log_output.disconnect(self.add_output)
            self._supervisor = None


class ServerLogDialog(QDialog):
    """A remote server's live log, from when the window opens until it closes."""

    def __init__(self, server, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Server log: {server.get('name') or server.get('url')}")
        layout = QVBoxLayout(self)
        about = QLabel(
            "Messages appear here as the server logs them, starting when this window opened."
        )
        about.setWordWrap(True)
        layout.addWidget(about)
        self.note = QLabel("Connecting…")
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.note)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        describe(self.view, "Server log", "Log messages from the server, newest at the bottom")
        layout.addWidget(self.view)
        close_btn = QPushButton("&Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        self.resize(760, 420)

        self._watch = ServerLogWatch(server)
        self._watch.note.connect(self.show_note)
        self._watch.lines.connect(self.add_lines)
        self.finished.connect(self._stop_watch)
        self._watch.start()

    def show_note(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def add_lines(self, lines):
        bar = self.view.verticalScrollBar()
        at_end = bar.value() == bar.maximum()
        for line in lines:
            self.view.appendPlainText(line)
        if at_end:
            bar.setValue(bar.maximum())

    def _stop_watch(self):
        self._watch.stop()
        self._watch.note.disconnect(self.show_note)
        self._watch.lines.disconnect(self.add_lines)


class RecordingConflictDialog(QDialog):
    """Recordings that overlap on more muxes than the server has tuners; pick the one to keep."""

    def __init__(self, entries, tuners, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Not Enough Tuners")
        self.setAccessibleName("Not enough tuners")
        self.entries = list(entries)
        layout = QVBoxLayout(self)
        tuner_words = "1 tuner" if tuners == 1 else f"{tuners} tuners"
        intro = QLabel(
            f"These recordings overlap, and the server has only {tuner_words} for them. "
            "The server records the most important ones; the others will fail.\n\n"
            "Choose the recording that must not be missed:"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.list = QListWidget()
        self.list.setAccessibleName("Overlapping recordings")
        for entry in self.entries:
            start = datetime.fromtimestamp(entry.start)
            stop = datetime.fromtimestamp(entry.start + entry.duration)
            self.list.addItem(
                f"{entry.title} on {entry.channel_name}, {start:%a %H:%M}–{stop:%H:%M}"
            )
        self.list.setCurrentRow(0)
        intro.setBuddy(self.list)
        layout.addWidget(self.list)
        buttons = QDialogButtonBox()
        self.keep_button = buttons.addButton("&Record This One First", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("&Leave as Is", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self):
        row = self.list.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) else None


class ServerStatusDialog(QDialog):
    """What a server is doing. ``backend`` is a connection of its own, closed with the window."""

    _closed = False

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.server = backend.server.to_dict()
        self.parent = parent
        # One request to the server at a time, off the UI thread.
        self._fetching = False
        self._fetch_again = False
        self.setWindowTitle("Server Status")
        self.resize(800, 600)
        self.setup_ui()
        
        # Update timer
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_status)
        self.update_timer.start(5000)  # Update every 5 seconds
        
        # Initial update
        self.update_status()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        self.setAccessibleName("Server Status")
        self.setAccessibleDescription(
            "Active streams, signal quality, and server information. "
            "Signal quality is written as good, fair, weak, or poor."
        )
        
        # Create tab widget
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Server status categories")
        layout.addWidget(self.tabs)
        
        # Active streams/subscriptions tab
        self.subscriptions_table = QTableWidget()
        self.subscriptions_table.setTabKeyNavigation(False)
        self.subscriptions_table.setColumnCount(5)
        self.subscriptions_table.setHorizontalHeaderLabels([
            'Channel/Peer', 
            'User', 
            'Start Time', 
            'Duration',
            'Type/Status'
        ])
        fit_table_columns(self.subscriptions_table, (0, 4))
        describe(self.subscriptions_table, "Active streams", "Connections and subscriptions, with type or status in the last column.")
        self.tabs.addTab(self.subscriptions_table, "Active Streams")
        
        # Signal Status tab (new)
        self.signal_table = QTableWidget()
        self.signal_table.setTabKeyNavigation(False)
        self.signal_table.setColumnCount(5)
        self.signal_table.setHorizontalHeaderLabels([
            'Input', 
            'Signal Strength', 
            'SNR',
            'Stream',
            'Weight'
        ])
        fit_table_columns(self.signal_table, (0, 3))
        describe(
            self.signal_table,
            "Signal status",
            "Signal and SNR values include a quality word: good, fair, weak, or poor.",
        )
        self.tabs.addTab(self.signal_table, "Signal Status")
        
        # Server info tab
        self.info_text = QTextEdit()
        self.info_text.setReadOnly(True)
        describe(self.info_text, "Server information", "Name, address, protocol, and version.")
        self.tabs.addTab(self.info_text, "Server Info")
        
        # Close button
        close_btn = QPushButton("&Close")
        close_btn.setAutoDefault(True)
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
        
    @staticmethod
    def _ask_server(backend):
        """Everything the dialog shows, as ``{part: (result, error)}``; runs off the UI thread."""
        answers = {}
        for part, request in (
            ('info', backend.get_server_info),
            ('inputs', backend.get_inputs),
            ('connections', backend.get_connections),
            ('subscriptions', backend.get_subscriptions),
        ):
            try:
                answers[part] = (request(), None)
            except Exception as exc:
                answers[part] = (None, exc)
        return answers

    def update_status(self):
        """Ask the server for its status; the tabs fill when it answers.

        A slow server kept the whole app from answering while this dialog
        was open, on opening and on every refresh.
        """
        if self._fetching:
            self._fetch_again = True
            return
        self._fetching = True
        self._fetch_again = False
        call = ServerCall(self.backend, self._ask_server, self)
        call.done.connect(self._status_arrived)
        call.start()

    def _status_arrived(self, answers, error):
        self._fetching = False
        if self._closed:
            self._release()
            return
        if self._fetch_again:
            self.update_status()
            return
        if error is not None:
            print(f"Debug: Error in update_status: {error}")
            return
        self._show_status(answers)

    def _show_status(self, answers):
        def answer(part):
            result, error = answers[part]
            if error is not None:
                raise error
            return result

        try:
            # 1. Update Server Info Tab
            protocol = self.server.get('protocol', PROTOCOL_HTTP)
            server_info = "Server Information:\n\n"
            server_info += f"Name: {self.server.get('name', 'Unknown')}\n"
            server_info += f"URL: {self.server.get('url', 'Unknown')}\n"
            server_info += f"Protocol: {protocol.upper()}\n"
            if protocol == PROTOCOL_HTSP:
                server_info += f"HTSP port: {self.server.get('htsp_port', 9982)}\n"
            try:
                info = answer('info')
                server_info += f"\nServer Version: {info.version or 'Unknown'}\n"
                server_info += f"API Version: {info.api_version or 'Unknown'}\n"
                server_info += f"Server Name: {info.name or 'Unknown'}\n"
                if info.capabilities:
                    server_info += "\nCapabilities:\n"
                    for cap in info.capabilities:
                        server_info += f"- {cap}\n"
            except Exception as e:
                server_info += f"\nError fetching server info: {str(e)}\n"
            
            self.info_text.setText(server_info)

            # 2. Update Signal Status Tab
            try:
                inputs = answer('inputs') or []
                if inputs is not None:
                    
                    # Set up table with double the rows (signal and SNR on separate rows)
                    self.signal_table.setRowCount(len(inputs) * 2)
                    
                    for i, input in enumerate(inputs):
                        # Base row for this input (multiply by 2 since we're using 2 rows per input)
                        base_row = i * 2
                        
                        # Input name spans both rows
                        input_item = QTableWidgetItem(str(input.get('input', 'Unknown')))
                        self.signal_table.setItem(base_row, 0, input_item)
                        self.signal_table.setSpan(base_row, 0, 2, 1)  # Span 2 rows
                        
                        # Signal row
                        signal = input.get('signal')
                        signal_scale = input.get('signal_scale', 0)
                        if signal is not None and signal_scale > 0:
                            if signal_scale == 1:  # Relative (65535 = 100%)
                                signal_value = f"{(signal * 100 / 65535):.1f}%"
                            elif signal_scale == 2:  # Absolute (1000 = 1dB)
                                signal_value = f"{(signal / 1000):.1f} dB"
                            else:
                                signal_value = "N/A"
                        else:
                            signal_value = "N/A"
                        
                        signal_item = QTableWidgetItem(signal_value)
                        self.signal_table.setItem(base_row, 1, signal_item)
                        self.signal_table.setItem(base_row, 2, QTableWidgetItem("Signal"))
                        
                        # SNR row
                        snr = input.get('snr')
                        snr_scale = input.get('snr_scale', 0)
                        if snr is not None and snr_scale > 0:
                            if snr_scale == 1:  # Relative (65535 = 100%)
                                snr_value = f"{(snr * 100 / 65535):.1f}%"
                            elif snr_scale == 2:  # Absolute (1000 = 1dB)
                                snr_value = f"{(snr / 1000):.1f} dB"
                            else:
                                snr_value = "N/A"
                        else:
                            snr_value = "N/A"
                        
                        snr_item = QTableWidgetItem(snr_value)
                        self.signal_table.setItem(base_row + 1, 1, snr_item)
                        self.signal_table.setItem(base_row + 1, 2, QTableWidgetItem("SNR"))
                        
                        # Stream and Weight info (spans both rows)
                        self.signal_table.setItem(base_row, 3, QTableWidgetItem(str(input.get('stream', 'N/A'))))
                        self.signal_table.setItem(base_row, 4, QTableWidgetItem(str(input.get('weight', 'N/A'))))
                        self.signal_table.setSpan(base_row, 3, 2, 1)  # Span 2 rows for stream
                        self.signal_table.setSpan(base_row, 4, 2, 1)  # Span 2 rows for weight
                        
                        # Color coding for signal and SNR
                        self.color_code_cell(signal_item, signal, signal_scale, 'signal')
                        self.color_code_cell(snr_item, snr, snr_scale, 'snr')
            except Exception as e:
                print(f"Debug: Error updating signal status: {str(e)}")

            # 3. Update Active Streams Tab
            try:
                connections = answer('connections') or []
                subscriptions = answer('subscriptions') or []
                if connections is not None:
                    
                    # Calculate total rows needed (connections + subscriptions)
                    total_rows = len(connections) + len(subscriptions)
                    self.subscriptions_table.setRowCount(total_rows)
                    
                    # Add connections
                    row = 0
                    for conn in connections:
                        # Peer (IP address/hostname)
                        peer = conn.get('peer', 'Unknown')
                        self.subscriptions_table.setItem(row, 0, QTableWidgetItem(str(peer)))
                        self.subscriptions_table.setItem(row, 1, QTableWidgetItem(str(conn.get('user', 'N/A'))))
                        
                        # Start time
                        start = datetime.fromtimestamp(conn.get('started', 0)).strftime('%H:%M:%S')
                        self.subscriptions_table.setItem(row, 2, QTableWidgetItem(start))
                        
                        # Duration
                        duration = int(time.time() - conn.get('started', 0))
                        hours = duration // 3600
                        minutes = (duration % 3600) // 60
                        seconds = duration % 60
                        duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                        self.subscriptions_table.setItem(row, 3, QTableWidgetItem(duration_str))
                        
                        # Type/Status
                        self.subscriptions_table.setItem(row, 4, QTableWidgetItem("Connection"))
                        
                        row += 1
                    
                    # Add subscriptions
                    for sub in subscriptions:
                        # Channel/Service name
                        channel = sub.get('channel', 'Unknown')
                        if isinstance(channel, dict):
                            channel = channel.get('name', 'Unknown')
                        self.subscriptions_table.setItem(row, 0, QTableWidgetItem(str(channel)))
                        self.subscriptions_table.setItem(row, 1, QTableWidgetItem(str(sub.get('username', 'N/A'))))
                        
                        # Start time
                        start = datetime.fromtimestamp(sub.get('start', 0)).strftime('%H:%M:%S')
                        self.subscriptions_table.setItem(row, 2, QTableWidgetItem(start))
                        
                        # Duration
                        duration = int(time.time() - sub.get('start', 0))
                        hours = duration // 3600
                        minutes = (duration % 3600) // 60
                        seconds = duration % 60
                        duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                        self.subscriptions_table.setItem(row, 3, QTableWidgetItem(duration_str))
                        
                        # Type/Status
                        status = f"Subscription ({sub.get('state', 'Unknown')})"
                        self.subscriptions_table.setItem(row, 4, QTableWidgetItem(status))
                        
                        row += 1

            except Exception as e:
                print(f"Debug: Error fetching connections/subscriptions: {str(e)}")

        except Exception as e:
            print(f"Debug: Error in update_status: {str(e)}")
            print(f"Debug: Traceback: {traceback.format_exc()}")

    def color_code_cell(self, item, value, scale, type='signal'):
        """Color a signal cell and add a quality word so color is not the only cue."""
        if value is None or scale <= 0:
            return
        if scale == 1:
            quality = (value * 100 / 65535)
        elif type == 'signal':
            quality = min(100, max(0, (value / 1000 + 15) * 6.67))
        else:
            quality = min(100, max(0, (value / 1000 - 10) * 10))

        phrase = quality_phrase(quality)
        reading = f"{item.text()} ({phrase})"
        item.setText(reading)
        kind = "Signal" if type == "signal" else "SNR"
        set_item_access(item, reading, f"{kind} quality is {phrase}")
        if prefers_high_contrast():
            return
        background, foreground = quality_colors(quality)
        item.setBackground(background)
        item.setForeground(foreground)
    
    def done(self, result):
        # The Close button comes here too, and not to closeEvent.
        if not self._closed:
            self._closed = True
            self.update_timer.stop()
            if not self._fetching:
                self._release()
            # Otherwise when the answer is in: a request on a closed connection would open it again.
        super().done(result)

    def _release(self):
        # Not in the GUI thread: a connection can wait for the network when it ends.
        threading.Thread(target=self.backend.close, name='status-close', daemon=True).start()
        self.deleteLater()


def fit_table_columns(table, stretch_columns):
    """Size short columns to their text and give the leftover window width to stretch_columns."""
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    for column in stretch_columns:
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.TextElideMode.ElideRight)
    # Qt's headers cut a title that does not fit at both ends; shorten it with … instead.
    header.setTextElideMode(Qt.TextElideMode.ElideRight)
