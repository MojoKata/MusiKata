"""The window on every space or desktop (R15.2, the pin's All spaces), which Qt has no setting
for, set on the system's own window: on macOS the NSWindow's collection behaviour "can join all
spaces" (`behaviour_with`), through the Objective-C runtime; on Linux under X11 the window asks
its window manager to be sticky and on every desktop (`_NET_WM_STATE_STICKY`, `_NET_WM_DESKTOP`
0xFFFFFFFF, the EWMH's), through Qt's own xcb connection. Windows and Wayland have no supported
way (`miniplayer.spaces_can`): there it does nothing.

`apply` is called with the window's flags (a change of them can make the system's window anew)
and as it is shown. What is decided is a plain function of plain data; the calls into the system
are thin and are seen working in tier 3. A failure is logged and never raised: the window works
on, on the one space it is on."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import struct
from collections.abc import Sequence
from typing import Any

from PySide6.QtGui import QGuiApplication, QWindow

log = logging.getLogger(__name__)

# NSWindowCollectionBehavior's (AppKit): on every space, and the one it can't be together with
CAN_JOIN_ALL_SPACES = 1 << 0
MOVE_TO_ACTIVE_SPACE = 1 << 1

ALL_DESKTOPS = 0xFFFFFFFF  # _NET_WM_DESKTOP's "on every desktop"
CARDINAL = 6  # XCB_ATOM_CARDINAL, the type of a desktop's number
CLIENT_MESSAGE = 33  # XCB_CLIENT_MESSAGE
# what the root window's manager listens for: SubstructureRedirect | SubstructureNotify
TO_MANAGER = (1 << 20) | (1 << 19)
NET_WM_STATE_REMOVE, NET_WM_STATE_ADD = 0, 1
FROM_APP = 1  # the EWMH's source indication: a normal application


def behaviour_with(behaviour: int, on: bool) -> int:
    """An NSWindow's collection behaviour with "can join all spaces" set (and "move to the active
    space", which can't be set with it, cleared) or cleared, its other bits kept."""
    if on:
        return (behaviour | CAN_JOIN_ALL_SPACES) & ~MOVE_TO_ACTIVE_SPACE
    return behaviour & ~CAN_JOIN_ALL_SPACES


def client_message(window: int, kind: int, data: Sequence[int]) -> bytes:
    """An X11 client message of 32-bit `data` (up to five) about `window`, of the type `kind` (an
    atom), as xcb sends it: 32 bytes."""
    words = [*data, 0, 0, 0, 0, 0][:5]
    return struct.pack("=BBHII5I", CLIENT_MESSAGE, 32, 0, window, kind, *words)


def sticky_messages(window: int, on: bool, atoms: dict[str, int], current: int) -> list[bytes]:
    """What asks a window manager to put `window` on every desktop, or back on the `current` one,
    as client messages for the root window: _NET_WM_STATE's sticky added or removed, and
    _NET_WM_DESKTOP."""
    state = NET_WM_STATE_ADD if on else NET_WM_STATE_REMOVE
    sticky = atoms["_NET_WM_STATE_STICKY"]
    return [
        client_message(window, atoms["_NET_WM_STATE"], [state, sticky, 0, FROM_APP]),
        client_message(
            window, atoms["_NET_WM_DESKTOP"], [ALL_DESKTOPS if on else current, FROM_APP]
        ),
    ]


def apply(window: QWindow, on: bool) -> None:
    """`window` on every space or desktop, or not, where the system can (macOS, Linux on X11);
    nothing elsewhere, or while it isn't shown (it is asked again as it shows, once the system's
    window is made)."""
    name = QGuiApplication.platformName()
    if name not in ("cocoa", "xcb") or not window.isVisible():
        return
    try:
        if name == "cocoa":
            _mac(int(window.winId()), on)
        elif name == "xcb":
            _x11(int(window.winId()), on)
    except Exception:  # the window works on, on its one space
        log.warning("couldn't put the window %s every space", "on" if on else "off", exc_info=True)


# ---------- macOS ----------


def _mac(view: int, on: bool) -> None:
    """The NSWindow of the NSView `view` (QWindow.winId's) on every space, or not."""
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = objc.objc_msgSend

    def sel(name: str) -> int:
        return int(objc.sel_registerName(name.encode()))

    def call(restype: Any, *argtypes: Any) -> Any:
        # objc_msgSend is called through the exact prototype of each method (arm64 needs it)
        return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(
            ctypes.cast(send, ctypes.c_void_p).value or 0
        )

    ns_window = call(ctypes.c_void_p)(view, sel("window"))
    if not ns_window:
        return  # not on screen yet: it is applied again as it shows
    behaviour = call(ctypes.c_ulong)(ns_window, sel("collectionBehavior"))
    call(None, ctypes.c_ulong)(
        ns_window, sel("setCollectionBehavior:"), behaviour_with(behaviour, on)
    )


# ---------- Linux on X11 ----------


class _Cookie(ctypes.Structure):
    _fields_ = [("sequence", ctypes.c_uint)]


class _AtomReply(ctypes.Structure):
    _fields_ = [
        ("response_type", ctypes.c_uint8), ("pad0", ctypes.c_uint8),
        ("sequence", ctypes.c_uint16), ("length", ctypes.c_uint32), ("atom", ctypes.c_uint32),
    ]  # fmt: skip


class _ScreenIterator(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("rem", ctypes.c_int), ("index", ctypes.c_int)]


def _x11(window: int, on: bool) -> None:
    """The X11 window `window` sticky on every desktop, or back on the current one: its desktop
    set on it, which the window manager reads as it maps it (a window just shown may not be mapped
    yet), and asked of the manager, which acts on a mapped window's asking."""
    app = QGuiApplication.instance()
    native = app.nativeInterface() if isinstance(app, QGuiApplication) else None
    connection = getattr(native, "connection", None)  # Qt's QX11Application's
    conn = int(connection()) if callable(connection) else 0
    if not conn:
        return
    xcb = ctypes.cdll.LoadLibrary(ctypes.util.find_library("xcb") or "libxcb.so.1")
    libc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("c") or "libc.so.6")
    xcb.xcb_intern_atom.restype = _Cookie
    xcb.xcb_intern_atom.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint8,
        ctypes.c_uint16,
        ctypes.c_char_p,
    ]
    xcb.xcb_intern_atom_reply.restype = ctypes.POINTER(_AtomReply)
    xcb.xcb_intern_atom_reply.argtypes = [ctypes.c_void_p, _Cookie, ctypes.c_void_p]
    names = ("_NET_WM_STATE", "_NET_WM_STATE_STICKY", "_NET_WM_DESKTOP", "_NET_CURRENT_DESKTOP")
    cookies = {n: xcb.xcb_intern_atom(conn, 0, len(n), n.encode()) for n in names}
    atoms: dict[str, int] = {}
    for n, cookie in cookies.items():
        reply = xcb.xcb_intern_atom_reply(conn, cookie, None)
        if not reply:
            return
        atoms[n] = reply.contents.atom
        libc.free(reply)
    xcb.xcb_get_setup.restype = ctypes.c_void_p
    xcb.xcb_get_setup.argtypes = [ctypes.c_void_p]
    xcb.xcb_setup_roots_iterator.restype = _ScreenIterator
    xcb.xcb_setup_roots_iterator.argtypes = [ctypes.c_void_p]
    screen = xcb.xcb_setup_roots_iterator(xcb.xcb_get_setup(conn)).data
    root = ctypes.c_uint32.from_address(screen).value  # xcb_screen_t's first field
    current = _current_desktop(xcb, libc, conn, root, atoms["_NET_CURRENT_DESKTOP"])
    xcb.xcb_change_property.restype = _Cookie
    xcb.xcb_change_property.argtypes = [
        ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_uint8, ctypes.c_uint32, ctypes.c_void_p,
    ]  # fmt: skip
    desktop = ctypes.c_uint32(ALL_DESKTOPS if on else current)
    xcb.xcb_change_property(conn, 0, window, atoms["_NET_WM_DESKTOP"], CARDINAL, 32, 1,
                            ctypes.byref(desktop))  # fmt: skip
    xcb.xcb_send_event.restype = _Cookie
    xcb.xcb_send_event.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32,
                                   ctypes.c_uint32, ctypes.c_char_p]  # fmt: skip
    for message in sticky_messages(window, on, atoms, current):
        xcb.xcb_send_event(conn, 0, root, TO_MANAGER, message)
    xcb.xcb_flush.argtypes = [ctypes.c_void_p]
    xcb.xcb_flush(conn)


class _PropertyReply(ctypes.Structure):
    _fields_ = [
        ("response_type", ctypes.c_uint8), ("format", ctypes.c_uint8),
        ("sequence", ctypes.c_uint16), ("length", ctypes.c_uint32), ("type", ctypes.c_uint32),
        ("bytes_after", ctypes.c_uint32), ("value_len", ctypes.c_uint32),
        ("pad0", ctypes.c_uint8 * 12),
    ]  # fmt: skip


def _current_desktop(xcb: ctypes.CDLL, libc: ctypes.CDLL, conn: int, root: int, atom: int) -> int:
    """The desktop now shown (the root's _NET_CURRENT_DESKTOP), 0 when the manager doesn't say."""
    xcb.xcb_get_property.restype = _Cookie
    xcb.xcb_get_property.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32,
                                     ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                     ctypes.c_uint32]  # fmt: skip
    xcb.xcb_get_property_reply.restype = ctypes.POINTER(_PropertyReply)
    xcb.xcb_get_property_reply.argtypes = [ctypes.c_void_p, _Cookie, ctypes.c_void_p]
    xcb.xcb_get_property_value.restype = ctypes.POINTER(ctypes.c_uint32)
    xcb.xcb_get_property_value.argtypes = [ctypes.POINTER(_PropertyReply)]
    reply = xcb.xcb_get_property_reply(
        conn, xcb.xcb_get_property(conn, 0, root, atom, CARDINAL, 0, 1), None
    )
    if not reply:
        return 0
    try:
        return int(xcb.xcb_get_property_value(reply)[0]) if reply.contents.value_len else 0
    finally:
        libc.free(reply)
