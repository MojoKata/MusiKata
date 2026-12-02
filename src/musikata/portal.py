"""The desktop portal's settings on Linux (org.freedesktop.portal.Settings): one setting read over
the session bus with QtDBus, as MPRIS talks to the desktop (A4.5), for what a desktop says that Qt
doesn't follow itself: GNOME's text size on Wayland (R18.3, `scaling.system_text`). Linux only, as
QtDBus is carried there alone (packaging/qt-modules.txt).

The read waits at most `TIMEOUT` milliseconds, once, as the window is made: a desktop with no portal
answers at once with an error, and one whose portal hangs costs that much once."""

from __future__ import annotations

from typing import Any

from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage

TIMEOUT = 500  # ms
SERVICE, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.Settings"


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
