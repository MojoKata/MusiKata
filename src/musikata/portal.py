"""The desktop portal's settings on Linux (org.freedesktop.portal.Settings): one setting read over
the session bus with QtDBus, as MPRIS talks to the desktop (A4.5), and followed as it changes, for
what a desktop says that Qt doesn't follow itself: GNOME's text size on Wayland (R18.3,
`scaling.system_text`, `scaling.follow`). Linux only, as QtDBus is carried there alone
(packaging/qt-modules.txt).

The read waits at most `TIMEOUT` milliseconds, once, as the window is made: a desktop with no portal
answers at once with an error, and one whose portal hangs costs that much once. A change comes as
the portal's SettingChanged signal (namespace, key, value), heard by `Watch` on the GUI thread, as
QtDBus delivers a signal to the thread its receiver lives in."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import SLOT, QObject, Signal, Slot
from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage

TIMEOUT = 500  # ms
SERVICE, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.Settings"
CHANGED = "SettingChanged"


def read(namespace: str, key: str, bus: Any = None) -> object:
    """The value of `key` in `namespace` as the portal gives it (ReadOne, version 2 of the
    interface), or None when it doesn't answer, has no such key, or there is no session bus.
    `bus` is the session bus unless a test gives another."""
    bus = bus if bus is not None else QDBusConnection.sessionBus()
    ask = QDBusMessage.createMethodCall(SERVICE, PATH, INTERFACE, "ReadOne")
    ask.setArguments([namespace, key])
    reply = bus.call(ask, QDBus.CallMode.Block, TIMEOUT)
    if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
        return None
    value = reply.arguments()[0]
    return value.variant() if hasattr(value, "variant") else value


def value_of(arguments: list[Any], namespace: str, key: str) -> tuple[bool, object]:
    """Whether a SettingChanged's `arguments` (namespace, key, value) are about `key` in
    `namespace`, and its value, unwrapped from its variant: (False, None) for another setting's,
    or for arguments of another shape."""
    if len(arguments) != 3 or arguments[0] != namespace or arguments[1] != key:
        return False, None
    value = arguments[2]
    return True, value.variant() if hasattr(value, "variant") else value


class Watch(QObject):
    """One setting of the portal followed (SettingChanged): `changed` gives its new value, as
    `read` would (None for a variant that holds nothing). `bus` is the session bus unless a test
    gives another; `listening` says whether the bus took the connection."""

    changed = Signal(object)

    def __init__(
        self, namespace: str, key: str, bus: Any = None, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._namespace, self._key = namespace, key
        bus = bus if bus is not None else QDBusConnection.sessionBus()
        self.listening = bool(
            bus.connect(SERVICE, PATH, INTERFACE, CHANGED, self, SLOT("heard(QDBusMessage)"))
        )

    @Slot(QDBusMessage)
    def heard(self, message: QDBusMessage) -> None:
        """A SettingChanged: its value given when it is this watch's setting."""
        ours, value = value_of(list(message.arguments()), self._namespace, self._key)
        if ours:
            self.changed.emit(value)
