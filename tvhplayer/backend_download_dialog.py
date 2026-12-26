"""Asks whether to download the Windows built-in server, and shows how far that is."""

import threading
import time

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QVBoxLayout

try:
    from .a11y import announce_label, describe
    from .core.backend_download import Cancelled, DownloadError, fetch_image
    from .core.windows_prerequisites import prerequisite_issue, probe_windows
    from .windows_setup_checks import HELP
except ImportError:
    from a11y import announce_label, describe
    from core.backend_download import Cancelled, DownloadError, fetch_image
    from core.windows_prerequisites import prerequisite_issue, probe_windows
    from windows_setup_checks import HELP

# So often is told how far it is.
TOLD_SECONDS = 0.2
# Downloads whose threads may not have ended. Such a thread can still be sending its last
# signal when the window is gone, so what sends it must outlive both, and end on this thread.
_kept = []


def megabytes(size):
    return f'{max(1, round(size / 1e6)):,} MB'


class ImageDownload(QObject):
    """One download on a thread of its own. ``ended`` has the reason when there is no image, and is not sent once cancelled."""

    progress = pyqtSignal(str, float, float)
    ended = pyqtSignal(str)

    def __init__(self, root, packaged):
        super().__init__()
        self._root, self._packaged = root, packaged
        self._cancel = threading.Event()
        self._told = 0.0
        self._thread = threading.Thread(target=self._run, name='backend-download', daemon=True)

    def start(self):
        _kept[:] = [job for job in _kept if job.is_running()] + [self]
        self._thread.start()

    def cancel(self):
        self._cancel.set()

    def is_running(self):
        return self._thread.is_alive()

    def _tell(self, stage, done, total):
        now = time.monotonic()
        if done >= total or now - self._told >= TOLD_SECONDS:
            self._told = now
            self._emit(self.progress, stage, float(done), float(total))

    def _emit(self, signal, *args):
        if self._cancel.is_set():
            return
        signal.emit(*args)

    def _run(self):
        error = ''
        try:
            # A computer that cannot run it need not download it.
            issue = prerequisite_issue(probe_windows())
            if issue is not None and issue[1] == 'bios':
                raise DownloadError(f"This computer cannot run it yet. {HELP['bios']}")
            fetch_image(self._root, self._packaged, self._tell, self._cancel.is_set)
        except Cancelled:
            return
        except DownloadError as reason:
            error = str(reason)
        except Exception as reason:
            print(f'Debug: Could not download the built-in server: {type(reason).__name__}: {reason}')
            error = 'The built-in server could not be downloaded. Try again.'
        self._emit(self.ended, error)


class BackendDownloadDialog(QDialog):
    """Accepted once the server is on this computer. Closing it ends the download."""

    WIDTH = 440

    def __init__(self, offer, root, packaged, parent=None, update=False):
        super().__init__(parent)
        self._root, self._packaged = root, packaged
        self.job = None
        title = 'Update the built-in server' if update else 'Download the built-in server'
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        # As high as its words need, also once there is more to say.
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        layout.setSpacing(12)
        self.heading = QLabel(title)
        font = self.heading.font()
        font.setBold(True)
        self.heading.setFont(font)
        layout.addWidget(self.heading)
        use = ('This version of TVHplayer needs a newer one. Your channels and settings stay.' if update
               else 'It runs on this computer, for a TV tuner and for recordings on a schedule. Playlists work without it.')
        words = QLabel(f'{use}\n\nThe download is {megabytes(offer.size)}, and takes {megabytes(offer.unpacked)} on the disk.'
                       + ('' if update else ' It also needs WSL, a free part of Windows from Microsoft.'))
        words.setWordWrap(True)
        words.setFixedWidth(self.WIDTH)
        words.setMinimumHeight(words.heightForWidth(self.WIDTH))
        layout.addWidget(words)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.hide()
        layout.addWidget(self.bar)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setFixedWidth(self.WIDTH)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.hide()
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start_btn = self.buttons.addButton('&Download', QDialogButtonBox.ButtonRole.ActionRole)
        self.start_btn.setProperty('primary', True)
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self.start)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _say(self, text):
        self.status.setVisible(bool(text))
        self.status.setMinimumHeight(0)
        self.status.setText(text)
        self.status.setMinimumHeight(self.status.heightForWidth(self.WIDTH))
        announce_label(self.status, text)

    def start(self):
        if self.job is not None:
            return
        self.start_btn.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        self._say('Checking this computer…')
        self.job = job = ImageDownload(self._root, self._packaged)
        job.progress.connect(lambda *how: self._show(job, *how))
        job.ended.connect(lambda error: self._ended(job, error))
        job.start()

    def _show(self, job, stage, done, total):
        if job is not self.job:
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total))
        text = (f'Downloaded {megabytes(done)} of {megabytes(total)}' if stage == 'download' else 'Unpacking…')
        describe(self.bar, text)
        if self.status.text() != text:
            # Not announced: it changes several times a second.
            self.status.setText(text)

    def _ended(self, job, error):
        if job is not self.job:
            return
        self.job = None
        if not error:
            self.accept()
            return
        self.bar.hide()
        self._say(error)
        self.start_btn.setText('&Try Again')
        self.start_btn.setEnabled(True)
        self.start_btn.setFocus()

    def done(self, result):
        job, self.job = self.job, None
        if job is not None:
            # Its thread ends by itself. What it has so far stays for another time.
            job.cancel()
        super().done(result)
