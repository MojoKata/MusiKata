"""The window's own header (R6.4): on Linux and Windows the main window, and the first start's, draw
their own title bar; on macOS the system's buttons sit at the left of the sidebar.

On Linux and Windows the window is frameless (`flags_for`). The header row is its title bar:
dragging its empty space, or the sidebar's top, moves the window once past the drag distance, and a
double click there maximizes or restores it (`WindowDrag.qml`, `moved_enough`, `maximize_action`);
minimize, maximize or restore, and close sit at the window's top right, at the header's right end
(`WindowButtons.qml`). The window is resized from its edges and corners (`edge_at`), seen by a
filter on the window's own input before its items see it, so the margins are the window's pixels
whatever the interface's scale (R18.3: `scaling.Zoom` scales the content, not the window). The
system does the move and the resize (`startSystemMove`, `startSystemResize`, as for the mini
player, R15.2), so its snapping to the screen's edges and halves, and Wayland's rule that only the
compositor moves a window, are kept.

On macOS the window keeps its native frame and buttons, with Qt's own flags of Qt 6.9 and later:
`ExpandedClientAreaHint` (the content under the title bar: AppKit's full-size content view) and
`NoTitleBarBackgroundHint` (the title bar transparent), so the traffic lights sit over the sidebar's
top, which leaves room for them (`system_room`, from the window's safe area); the title's text,
which Qt leaves shown, is hidden (`hide_title`), as it would sit over the header. The flags are
Qt's public API, in the Qt MusiKata pins, and need nothing joined to what it carries (R1.2.2).

What the buttons do goes through `WindowActions`, the edge to the window itself: tests give a
fake. Closing does what the window's own close does (the close event, and MusiKata quits as its
last window closes); each goes through `musikata.windows`, with the GIL let go (A1.3).

Everything decided is a plain function of plain data (docs/process/coding.md); the class is the
glue."""

from __future__ import annotations

import logging
import math
import sys
from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent, QWindow
from PySide6.QtQuick import QQuickWindow

from . import windows

log = logging.getLogger(__name__)

EDGE = 6  # how near a window's edge it is resized from, in the window's pixels
CORNER = 16  # how far along an edge from a corner it is resized both ways, in the window's pixels
BUTTONS_ROOM = 32  # the room the window's own buttons take at the top right, in the content's
TITLE_BAR = 28  # macOS's title bar, when the window's safe area doesn't say
TRAFFIC_LIGHTS = 78  # the room macOS's three buttons take from the window's left, in its pixels

# each edge's (or corner's) Qt edges, and the pointer's shape over it
EDGES = {
    "left": Qt.Edge.LeftEdge,
    "right": Qt.Edge.RightEdge,
    "top": Qt.Edge.TopEdge,
    "bottom": Qt.Edge.BottomEdge,
    "top-left": Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
    "top-right": Qt.Edge.TopEdge | Qt.Edge.RightEdge,
    "bottom-left": Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
    "bottom-right": Qt.Edge.BottomEdge | Qt.Edge.RightEdge,
}
CURSORS = {
    "left": Qt.CursorShape.SizeHorCursor,
    "right": Qt.CursorShape.SizeHorCursor,
    "top": Qt.CursorShape.SizeVerCursor,
    "bottom": Qt.CursorShape.SizeVerCursor,
    "top-left": Qt.CursorShape.SizeFDiagCursor,
    "bottom-right": Qt.CursorShape.SizeFDiagCursor,
    "top-right": Qt.CursorShape.SizeBDiagCursor,
    "bottom-left": Qt.CursorShape.SizeBDiagCursor,
}
STATES = {
    QWindow.Visibility.Maximized: "maximized",
    QWindow.Visibility.FullScreen: "fullscreen",
    QWindow.Visibility.Minimized: "minimized",
}


def draws_own_header(platform: str) -> bool:
    """Whether the window draws its own header and buttons (`platform` as `sys.platform` names
    it): on Linux and Windows, and anywhere else but macOS, whose own buttons are kept."""
    return platform != "darwin"


def flags_for(platform: str) -> Qt.WindowType:
    """The main window's flags: frameless where it draws its own header; on macOS the content
    under a transparent title bar, the system's buttons kept."""
    if draws_own_header(platform):
        return Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
    return (
        Qt.WindowType.Window
        | Qt.WindowType.ExpandedClientAreaHint
        | Qt.WindowType.NoTitleBarBackgroundHint
    )


def edge_at(
    x: float,
    y: float,
    width: float,
    height: float,
    state: str = "windowed",
    margin: float = EDGE,
    corner: float = CORNER,
) -> str:
    """The edge or corner a point of a window `width` by `height` resizes it from ("left",
    "top-right", …), or "" for none: within `margin` of an edge, a corner within `corner` of it
    along either edge; none outside the window, nor while it is maximized, full screen or
    minimized (`state`), when the system decides its size."""
    if state != "windowed" or not (0 <= x < width and 0 <= y < height):
        return ""
    left, right = x < margin, x >= width - margin
    top, bottom = y < margin, y >= height - margin
    near_left, near_right = x < corner, x >= width - corner
    near_top, near_bottom = y < corner, y >= height - corner
    if (top and near_left) or (left and near_top):
        return "top-left"
    if (top and near_right) or (right and near_top):
        return "top-right"
    if (bottom and near_left) or (left and near_bottom):
        return "bottom-left"
    if (bottom and near_right) or (right and near_bottom):
        return "bottom-right"
    if left:
        return "left"
    if right:
        return "right"
    if top:
        return "top"
    if bottom:
        return "bottom"
    return ""


def maximize_action(state: str) -> str:
    """What the maximize button and a double click on the header do: "restore" a window that is
    maximized or full screen, "maximize" any other."""
    return "restore" if state in ("maximized", "fullscreen") else "maximize"


def moved_enough(dx: float, dy: float, distance: float) -> bool:
    """Whether a press dragged `dx`, `dy` from where it began has gone far enough to move the
    window (the platform's drag distance), so that a click or a double click doesn't."""
    return math.hypot(dx, dy) >= distance


def system_room(platform: str, safe_top: float, scale: float) -> tuple[float, float]:
    """The room the system's own buttons take at the window's top left, in the content's pixels
    at the interface's `scale`: above the sidebar's top, and beside Now Playing's way back. On
    macOS, the title bar's height (the window's safe area at its top, `safe_top`, in the window's
    pixels; TITLE_BAR when it says none) and the traffic lights' width; none elsewhere."""
    if draws_own_header(platform):
        return 0.0, 0.0
    top = safe_top if safe_top > 0 else TITLE_BAR
    scale = scale if scale > 0 else 1.0
    return top / scale, TRAFFIC_LIGHTS / scale


def state_of(window: QWindow) -> str:
    """The window's state as `edge_at` and `maximize_action` take it."""
    return STATES.get(window.visibility(), "windowed")


class Actions(Protocol):
    """What the title bar does to its window: the real one's (`WindowActions`), or a test's."""

    def minimize(self) -> None: ...
    def maximize(self) -> None: ...
    def restore(self) -> None: ...
    def close(self) -> None: ...
    def start_move(self) -> None: ...
    def start_resize(self, edges: Qt.Edge) -> None: ...


class WindowActions:
    """The window's own actions, through `musikata.windows` where Qt can wait on the render
    thread (A1.3)."""

    def __init__(self, window: QWindow) -> None:
        self._window = window

    def minimize(self) -> None:
        windows.show_as(self._window, QWindow.Visibility.Minimized)

    def maximize(self) -> None:
        windows.show_as(self._window, QWindow.Visibility.Maximized)

    def restore(self) -> None:
        windows.show_as(self._window, QWindow.Visibility.Windowed)

    def close(self) -> None:
        windows.close(self._window)  # as its ×: the close event, the quit as the last one closes

    def start_move(self) -> None:
        if not self._window.startSystemMove():
            log.info("the system didn't move the window")

    def start_resize(self, edges: Qt.Edge) -> None:
        if not self._window.startSystemResize(edges):
            log.info("the system didn't resize the window")


def hide_title(window: QWindow) -> None:  # pragma: no cover - macOS only, shown in tier 3
    """Hides the title's text of `window`'s NSWindow (`titleVisibility`), which Qt leaves shown
    over a full-size content view, through the Objective-C runtime: Qt has no flag for it."""
    import ctypes
    import ctypes.util

    if sys.platform != "darwin":
        return
    try:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(send)
        set_long = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(send)
        view = ctypes.c_void_p(int(window.winId()))  # an NSView on macOS
        ns_window = get(view, objc.sel_registerName(b"window"))
        if ns_window:
            set_long(ns_window, objc.sel_registerName(b"setTitleVisibility:"), 1)  # hidden
    except OSError, AttributeError, ValueError:
        log.info("the window's title couldn't be hidden", exc_info=True)


class TitleBar(QObject):
    """The window's own header as QML binds it (`own`, `maximized`, the room the buttons take,
    the actions), for the window given to `attach`; `actions_of` makes its actions (tests give a
    fake), `platform` is `sys.platform`'s."""

    changed = Signal()  # maximized, the system's room

    def __init__(
        self,
        platform: str = sys.platform,
        actions_of: Callable[[QWindow], Actions] = WindowActions,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._platform, self._actions_of = platform, actions_of
        self._own = draws_own_header(platform)
        self._window: QWindow | None = None
        self._actions: Actions | None = None
        self._state = "windowed"
        self._room = (0.0, 0.0)
        self._cursor = False  # the pointer's shape set for an edge

    def attach(self, window: QWindow) -> None:
        """Gives `window` its flags (before it is shown), follows its state, and watches its input
        for its edges where it draws its own header."""
        self._window, self._actions = window, self._actions_of(window)
        window.setFlags(flags_for(self._platform))
        window.visibilityChanged.connect(self._follow)
        window.safeAreaMarginsChanged.connect(self._follow)
        if isinstance(window, QQuickWindow):  # the content's scale (R18.3)
            window.contentItem().scaleChanged.connect(self._follow)
        if self._own:
            window.installEventFilter(self)
        elif self._platform == "darwin":  # pragma: no cover - macOS only
            hide_title(window)
        self._follow()

    def detach(self) -> None:
        """Lets go of the window, which is closing."""
        window, self._window = self._window, None
        if window is None:
            return
        window.visibilityChanged.disconnect(self._follow)
        window.safeAreaMarginsChanged.disconnect(self._follow)
        if isinstance(window, QQuickWindow):
            window.contentItem().scaleChanged.disconnect(self._follow)
        if self._own:
            window.removeEventFilter(self)

    def _follow(self, *_: object) -> None:
        window = self._window
        if window is None:
            return
        scale = window.contentItem().scale() if isinstance(window, QQuickWindow) else 1.0
        room = system_room(self._platform, window.safeAreaMargins().top(), scale)
        state = state_of(window)
        if (state, room) != (self._state, self._room):
            self._state, self._room = state, room
            self.changed.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        """A press on an edge resizes the window, and the pointer shows it over one; the rest goes
        on to the window's items as it came."""
        if watched is not self._window or self._window is None:
            return False
        kind = event.type()
        if kind == QEvent.Type.Leave:
            self._show("")
            return False
        if kind not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            return False
        assert isinstance(event, QMouseEvent)
        edge = self._edge(event.position())
        if kind == QEvent.Type.MouseMove:
            if event.buttons() != Qt.MouseButton.NoButton:
                return False
            self._show(edge)
            return edge != ""  # the items under it keep their hover; the pointer stays ours
        if edge == "" or event.button() != Qt.MouseButton.LeftButton:
            return False
        assert self._actions is not None
        self._actions.start_resize(EDGES[edge])
        return True

    def _edge(self, at: QPointF) -> str:
        window = self._window
        assert window is not None
        return edge_at(at.x(), at.y(), window.width(), window.height(), state_of(window))

    def _show(self, edge: str) -> None:
        window = self._window
        assert window is not None
        if edge:
            window.setCursor(QCursor(CURSORS[edge]))
            self._cursor = True
        elif self._cursor:
            window.unsetCursor()
            self._cursor = False

    @property
    def edge_shown(self) -> bool:
        """Whether the pointer shows an edge's shape now."""
        return self._cursor

    # ---------- QML's ----------

    @Slot()
    def minimize(self) -> None:
        if self._actions is not None:
            self._actions.minimize()

    @Slot()
    def toggleMaximized(self) -> None:  # noqa: N802
        """The maximize button and a double click on the header (`maximize_action`)."""
        if self._actions is None or self._window is None:
            return
        if maximize_action(state_of(self._window)) == "restore":
            self._actions.restore()
        else:
            self._actions.maximize()

    @Slot()
    def close(self) -> None:
        if self._actions is not None:
            self._actions.close()

    @Slot(float, float, result=bool)
    def moves(self, dx: float, dy: float) -> bool:
        """Whether a press dragged this far moves the window (`moved_enough`)."""
        return moved_enough(dx, dy, QGuiApplication.styleHints().startDragDistance())

    @Slot()
    def move(self) -> None:
        """The header dragged: the system moves the window, snapping it as it does its own."""
        if self._actions is not None:
            self._actions.start_move()

    def _get_own(self) -> bool:
        return self._own

    def _get_maximized(self) -> bool:
        return self._state in ("maximized", "fullscreen")

    def _get_room(self) -> int:
        return BUTTONS_ROOM if self._own else 0

    def _get_system_top(self) -> float:
        return self._room[0]

    def _get_system_left(self) -> float:
        return self._room[1]

    own = QtProperty(bool, _get_own, constant=True)
    maximized = QtProperty(bool, _get_maximized, notify=changed)
    room = QtProperty(int, _get_room, constant=True)  # BUTTONS_ROOM where it draws its own
    systemTop = QtProperty(float, _get_system_top, notify=changed)  # macOS's title bar
    systemLeft = QtProperty(float, _get_system_left, notify=changed)  # macOS's traffic lights
