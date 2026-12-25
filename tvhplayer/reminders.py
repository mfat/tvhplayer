"""Tells of programs that are about to begin, in the window and on the desktop."""

import os
import sys
import time
from dataclasses import asdict

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

try:
    from .core.reminders import AHEAD_SECONDS, Reminder, clean_reminders, due, follow_guide, words
except ImportError:
    from core.reminders import AHEAD_SECONDS, Reminder, clean_reminders, due, follow_guide, words

# The computer may have slept: the clock is looked at again at least this often.
LOOK_MS = 30000


def notify(title, text, tray=None):
    """Show a notification of the desktop. Never waits for it, and it may have none."""
    if sys.platform.startswith('linux'):
        try:
            from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        except ImportError:
            return
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return
        if os.path.exists('/.flatpak-info'):
            message = QDBusMessage.createMethodCall(
                'org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop',
                'org.freedesktop.portal.Notification', 'AddNotification')
            message.setArguments(['reminder', {'title': title, 'body': text}])
            bus.asyncCall(message, 3000)
            return
        from PyQt6.QtCore import QMetaType, QVariant
        from PyQt6.QtDBus import QDBusArgument

        # The types the call has to have: no earlier notification to replace, and no buttons.
        replaces = QVariant(0)
        replaces.convert(QMetaType(QMetaType.Type.UInt.value))
        message = QDBusMessage.createMethodCall(
            'org.freedesktop.Notifications', '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'Notify')
        message.setArguments(['TVHplayer', replaces, 'io.github.mfat.tvhplayer', title, text,
                              QDBusArgument([], QMetaType.Type.QStringList.value),
                              {'desktop-entry': 'io.github.mfat.tvhplayer'}, -1])
        return bus.asyncCall(message, 3000)
    if tray is not None:
        tray.showMessage(title, text)


class Reminders(QObject):
    """``host`` is the main window. Its config keeps the reminders, so they outlast the app."""

    changed = pyqtSignal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        # Told of, and not yet clicked or over: the last one shows.
        self.told = []
        self._tray = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.look)
        # Once the window is there.
        self._timer.start(2000)

    def _kept(self):
        return [Reminder(**item) for item in self.host.config['reminders']]

    def _keep(self, items):
        saved = clean_reminders([asdict(item) for item in items])
        if saved != self.host.config['reminders']:
            self.host.config['reminders'] = saved
            self.host.save_config()
            self.changed.emit()

    def has(self, source, channel, title, start):
        return any(item.is_for(source, channel, title, start) for item in self._kept())

    def toggle(self, source, channel, name, title, start, stop):
        items = self._kept()
        rest = [item for item in items if not item.is_for(source, channel, title, start)]
        if len(rest) == len(items):
            rest.append(Reminder(source, channel, name, title, int(start), int(stop or 0)))
        self._keep(rest)
        self.look()

    def guide_changed(self, source, now_next):
        items = self._kept()
        if items:
            self._keep(follow_guide(items, source, now_next, time.time()))

    def look(self):
        """Tell of what is about to begin, and wait for the next."""
        if self.host._closing:
            return
        now = time.time()
        tell, keep = due(self._kept(), now)
        self._keep(keep)
        for item in tell:
            self.told.append(item)
            self._tell(item, now)
        over = [item for item in self.told if (item.stop or item.start + 3600) <= now]
        if tell or over:
            self.told = [item for item in self.told if item not in over]
            self.changed.emit()
        wait = min([LOOK_MS] + [int((item.start - AHEAD_SECONDS - now) * 1000) + 200 for item in keep])
        self._timer.start(max(500, wait))

    def _tell(self, item, now):
        text = words(item, now)
        self.host.statusbar.showMessage(text)
        self.host._show_on_picture(text)
        if QApplication.activeWindow() is None:
            if not sys.platform.startswith('linux') and self._tray is None and QSystemTrayIcon.isSystemTrayAvailable():
                self._tray = self.host.background.tray or QSystemTrayIcon(self.host.windowIcon(), self)
                self._tray.show()
            notify(item.title, text, self._tray)

    def notice(self):
        """``(words, reminder)`` for the button over the player, or None."""
        if not self.told:
            return None
        item = self.told[-1]
        return words(item, time.time()), item

    def take(self, item):
        self.told = [other for other in self.told if other != item]
        self.changed.emit()

    def stop(self):
        self._timer.stop()
        if self._tray is not None and self._tray is not self.host.background.tray:
            self._tray.hide()
