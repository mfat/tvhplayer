"""Following the desktop's light or dark preference with any mix of Qt and PyQt6."""

import types

import pytest

from tvhplayer import system_color_scheme as desktop


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class MismatchedHints:
    """PyQt6 6.4 on Qt 6.5 or later (#105)."""

    @property
    def colorSchemeChanged(self):
        raise TypeError("C++ type 'Qt::ColorScheme' is not supported as a signal argument type")


@pytest.fixture
def portal(monkeypatch):
    from PyQt6 import QtDBus

    watcher = types.SimpleNamespace(callbacks=[], on_setting_changed=None)
    bus = types.SimpleNamespace(isConnected=lambda: True, connect=lambda *_args: True)
    monkeypatch.setattr(QtDBus, 'QDBusConnection', types.SimpleNamespace(sessionBus=lambda: bus))
    monkeypatch.setattr(desktop, '_make_portal_watcher', lambda: watcher)
    monkeypatch.setattr(desktop, '_portal_watcher', None)
    monkeypatch.setattr(desktop, '_portal_cache', None)
    return watcher


@pytest.mark.parametrize('hints', [MismatchedHints(), object()], ids=['unsupported signal', 'no signal'])
def test_the_portal_is_followed_where_qts_signal_cannot_be_used(portal, hints):
    def callback():
        pass

    desktop.watch(types.SimpleNamespace(styleHints=lambda: hints), callback)
    assert portal.callbacks == [callback]


def test_qts_signal_is_followed_where_it_works(portal):
    signal = Signal()
    calls = []
    hints = types.SimpleNamespace(colorSchemeChanged=signal)
    desktop.watch(types.SimpleNamespace(styleHints=lambda: hints), lambda: calls.append(True))
    signal.slots[0]('dark')
    assert calls == [True]
    assert len(portal.callbacks) == 1
