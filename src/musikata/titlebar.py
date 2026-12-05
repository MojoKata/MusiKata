"""The window's own header (R6.4): on Linux and Windows the main window, and the first start's, draw
their own title bar; on macOS the system's buttons sit at the left of the sidebar.

On Linux and Windows the window is frameless (`flags_for`). The header row is its title bar:
dragging its empty space, or the sidebar's top, moves the window once past the drag distance, and a
double click there maximizes or restores it (`WindowDrag.qml`, `moved_enough`, `maximize_action`);
minimize, maximize or restore, and close sit at the window's top right, at the header's right end
(`WindowButtons.qml`). Full size's pin (R15.2, #159) leads that row on every platform: on macOS,
whose own buttons are at the window's left, it sits there alone. The window is resized from its
edges and corners (`edge_at`), seen by a filter on the window's own input before its items see it,
so the margins are the window's pixels whatever the interface's scale (R18.3: `scaling.Zoom` scales
the content, not the window). As the
pointer comes onto an edge, the items under it are told it has left them, so nothing stays
highlighted where a press resizes; past the edge they are hovered again as before. The system does
the move and the resize (`startSystemMove`, `startSystemResize`, as for the mini player, R15.2), so
its snapping to the screen's edges and halves, and Wayland's rule that only the compositor moves a
window, are kept.

On macOS the window keeps its native frame and buttons, with Qt's own flags of Qt 6.9 and later:
`ExpandedClientAreaHint` (the content under the title bar: AppKit's full-size content view) and
`NoTitleBarBackgroundHint` (the title bar transparent), so the traffic lights sit over the sidebar's
top, which leaves room for them (`system_room`, from the window's safe area); the title's text,
which Qt leaves shown, is hidden (`hide_title`), as it would sit over the header. The flags are
Qt's public API, in the Qt MusiKata pins, and need nothing joined to what it carries (R1.2.2). A
double click on the header does what System Settings' "Double-click a window's title bar to" says,
as on the system's own title bars (`double_click_action`): fill the screen's free area, zoom,
minimize or nothing. Its value is read from the user's defaults at each double click, so a change
is followed at once (`read_double_click`); missing, it is the system's own default
(`macos_double_click`).

What the buttons and the double click do goes through `WindowActions`, the edge to the window
itself: tests give a fake. Closing does what the window's own close does (the close event, and
MusiKata quits as its last window closes); each goes through `musikata.windows`, with the GIL let
go (A1.3).

Everything decided is a plain function of plain data (docs/process/coding.md); the class is the
glue."""

from __future__ import annotations

import functools
import logging
import math
import sys
from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QMargins,
    QObject,
    QPointF,
    QRect,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QCursor, QEnterEvent, QGuiApplication, QMouseEvent, QWindow
from PySide6.QtQuick import QQuickWindow

from . import windows
from .scaling import scale_of

log = logging.getLogger(__name__)

EDGE = 6  # how near a window's edge it is resized from, in the window's pixels
CORNER = 16  # how far along an edge from a corner it is resized both ways, in the window's pixels
BUTTONS_ROOM = 32  # the room the row of buttons at the top right takes, in the content's
TITLE_BAR = 28  # macOS's title bar, when the window's safe area doesn't say
TRAFFIC_LIGHTS = 78  # the room macOS's three buttons take from the window's left, in its pixels
FILL_SLACK = 2  # how far a window's frame may be from the screen's free area and still fill it

# the values of macOS's "Double-click a window's title bar to" (AppleActionOnDoubleClick)
DOUBLE_CLICKS = ("Fill", "Maximize", "Minimize", "None")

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


def double_click_action(platform: str, setting: str, state: str, filled: bool) -> str:
    """What a double click on the header does to a window in `state` (`state_of`): on Linux and
    Windows `maximize_action`'s. On macOS what its `setting` says (`macos_double_click`): "fill"
    the screen's free area, or "unfill" a window that `filled` it, back to where it was; maximize
    or restore (macOS's zoom); "minimize"; or "" for nothing, as in full screen, where the system
    keeps the title bar."""
    if draws_own_header(platform):
        return maximize_action(state)
    if state == "fullscreen":
        return ""
    if setting == "Fill":
        return "unfill" if filled else "fill"
    if setting == "Maximize":
        return maximize_action(state)
    if setting == "Minimize":
        return "minimize"
    return ""


def macos_double_click(value: str | None, version: str) -> str:
    """The setting a double click on macOS follows, one of DOUBLE_CLICKS: the user's `value` of
    AppleActionOnDoubleClick, or, when it is missing or one this doesn't know, the system's own
    default on macOS `version` ("15.1"): Fill from macOS 15, when the setting gained it, Maximize
    (Zoom) before; Fill when the version can't be read, as the newest system's."""
    if value in DOUBLE_CLICKS:
        return value
    major = version.split(".")[0]
    return "Maximize" if major.isdigit() and int(major) < 15 else "Fill"


def filled_geometry(free: QRect, margins: QMargins) -> QRect:
    """The window's geometry (inside its frame, whose `margins` are given) when its frame fills
    the screen's `free` area, under the menu bar and beside the Dock."""
    return free.marginsRemoved(margins)


def fills(frame: QRect, free: QRect) -> bool:
    """Whether a window's `frame` fills the screen's `free` area, within FILL_SLACK of each side
    for the system's rounding."""
    sides = (
        (frame.left(), free.left()),
        (frame.top(), free.top()),
        (frame.right(), free.right()),
        (frame.bottom(), free.bottom()),
    )
    return all(abs(a - b) <= FILL_SLACK for a, b in sides)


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


def full_screen_key(platform: str) -> str:
    """Full screen's key (R6.9) as Qt names it: F11, and on macOS Ctrl+Cmd+F, the system's own
    (Qt's Ctrl is Cmd there, and its Meta the Control key)."""
    return "Ctrl+Meta+F" if platform == "darwin" else "F11"


def full_screen_action(state: str, before: str) -> str:
    """What full screen's key does to a window in `state` (`state_of`): fills the screen
    ("full"), or from full screen goes back to how it was before (`before`: "maximized", else
    "restore")."""
    if state != "fullscreen":
        return "full"
    return "maximize" if before == "maximized" else "restore"


def state_of(window: QWindow) -> str:
    """The window's state as `edge_at` and `maximize_action` take it."""
    return STATES.get(window.visibility(), "windowed")


class Actions(Protocol):
    """What the title bar does to its window: the real one's (`WindowActions`), or a test's."""

    def minimize(self) -> None: ...
    def maximize(self) -> None: ...
    def restore(self) -> None: ...
    def full_screen(self) -> None: ...
    def close(self) -> None: ...
    def start_move(self) -> None: ...
    def start_resize(self, edges: Qt.Edge) -> None: ...
    def set_geometry(self, rect: QRect) -> None: ...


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

    def full_screen(self) -> None:
        windows.show_as(self._window, QWindow.Visibility.FullScreen)

    def close(self) -> None:
        windows.close(self._window)  # as its ×: the close event, the quit as the last one closes

    def start_move(self) -> None:
        if not self._window.startSystemMove():
            log.info("the system didn't move the window")

    def start_resize(self, edges: Qt.Edge) -> None:
        if not self._window.startSystemResize(edges):
            log.info("the system didn't resize the window")

    def set_geometry(self, rect: QRect) -> None:
        windows.set_geometry(self._window, rect)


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


def user_default(key: str) -> str | None:  # pragma: no cover - macOS only, shown in tier 3
    """The text the user's defaults hold for `key`, the global domain's included (NSUserDefaults'
    `stringForKey:`), through the Objective-C runtime as `hide_title` goes; None when there is
    none, it isn't text, or it can't be read (logged)."""
    import ctypes
    import ctypes.util

    if sys.platform != "darwin":
        return None
    try:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("Foundation") or "Foundation")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        id_, sel = ctypes.c_void_p, objc.sel_registerName
        get = ctypes.CFUNCTYPE(id_, id_, id_)(send)
        get_for = ctypes.CFUNCTYPE(id_, id_, id_, id_)(send)
        from_text = ctypes.CFUNCTYPE(id_, id_, id_, ctypes.c_char_p)(send)
        text_of = ctypes.CFUNCTYPE(ctypes.c_char_p, id_, id_)(send)
        defaults = get(objc.objc_getClass(b"NSUserDefaults"), sel(b"standardUserDefaults"))
        name = from_text(
            objc.objc_getClass(b"NSString"), sel(b"stringWithUTF8String:"), key.encode()
        )
        if not defaults or not name:
            log.info("the user's defaults couldn't be read for %s", key)
            return None
        value = get_for(defaults, sel(b"stringForKey:"), name)
        text = text_of(value, sel(b"UTF8String")) if value else None
    except OSError, AttributeError, ValueError, ctypes.ArgumentError:
        log.info("the user's defaults couldn't be read for %s", key, exc_info=True)
        return None
    return text.decode("utf-8", "replace") if text else None


@functools.cache
def macos_version() -> str:  # pragma: no cover - macOS only, shown in tier 3
    """macOS's version ("15.1"), read once: "" elsewhere."""
    import platform

    return platform.mac_ver()[0]


def read_double_click() -> str:  # pragma: no cover - macOS only, shown in tier 3
    """What macOS's "Double-click a window's title bar to" says now (`macos_double_click`)."""
    value = user_default("AppleActionOnDoubleClick")
    setting = macos_double_click(value, macos_version())
    log.debug("a double click on the title bar: %s (AppleActionOnDoubleClick %r)", setting, value)
    return setting


class TitleBar(QObject):
    """The window's own header as QML binds it (`own`, `maximized`, the room the buttons take,
    the actions), for the window given to `attach`; `actions_of` makes its actions (tests give a
    fake), `platform` is `sys.platform`'s, and `double_click_setting` says what macOS's setting
    for a double click on a title bar is (`read_double_click`)."""

    changed = Signal()  # maximized, the system's room

    def __init__(
        self,
        platform: str = sys.platform,
        actions_of: Callable[[QWindow], Actions] = WindowActions,
        double_click_setting: Callable[[], str] = read_double_click,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._platform, self._actions_of = platform, actions_of
        self._double_click_setting = double_click_setting
        self._unfilled: QRect | None = None  # where the window was before a double click filled it
        self._before_full = "windowed"  # the window's state before full screen's key
        self._clearing = False  # the window told the pointer has left its items
        self._own = draws_own_header(platform)
        self._window: QWindow | None = None
        self._actions: Actions | None = None
        self._state = "windowed"
        self._room = (0.0, 0.0)
        self._cursor = False  # the pointer's shape set for an edge
        self._mini = False  # the window is the mini player, which has edges of its own (R15.2)

    def attach(self, window: QWindow) -> None:
        """Gives `window` its flags (before it is shown), follows its state, and watches its input
        for its edges where it draws its own header."""
        self._window, self._actions = window, self._actions_of(window)
        window.setFlags(flags_for(self._platform))
        window.visibilityChanged.connect(self._follow)
        window.safeAreaMarginsChanged.connect(self._follow)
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
        if self._own:
            window.removeEventFilter(self)

    def rescaled(self, _scale: float = 0.0) -> None:
        """The interface's scale changed (scaling.Zoom's `scaled`): the room the system's
        buttons take, in the content's pixels, with it."""
        self._follow()

    def set_mini(self, mini: bool) -> None:
        """The window turned into the mini player (R15.1), which is resized from its own card's
        edges, or back to full size: its edges are this one's again, and on macOS the title, which
        a change of the window's flags shows again, is hidden."""
        self._mini = mini
        if mini and self._window is not None and self._cursor:
            self._show("")
        if not mini and self._window is not None and self._platform == "darwin":
            hide_title(self._window)  # pragma: no cover - macOS only

    def _follow(self, *_: object) -> None:
        window = self._window
        if window is None:
            return
        scale = scale_of(window) if isinstance(window, QQuickWindow) else 1.0
        room = system_room(self._platform, window.safeAreaMargins().top(), scale)
        state = state_of(window)
        if (state, room) != (self._state, self._room):
            self._state, self._room = state, room
            self.changed.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        """A press on an edge resizes the window, and the pointer shows it over one; the rest goes
        on to the window's items as it came."""
        if watched is not self._window or self._window is None or self._mini:
            return False
        kind = event.type()
        if kind == QEvent.Type.Leave:
            if not self._clearing:
                self._show("")
            return False
        if kind == QEvent.Type.Enter:  # the pointer coming in at an edge: nothing under it hovered
            assert isinstance(event, QEnterEvent)
            edge = self._edge(event.position())
            self._show(edge)
            return edge != ""
        if kind not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            return False
        assert isinstance(event, QMouseEvent)
        edge = self._edge(event.position())
        if kind == QEvent.Type.MouseMove:
            if event.buttons() != Qt.MouseButton.NoButton:
                return False
            if edge and not self._cursor:
                self._clear_hover()
            self._show(edge)
            return edge != ""  # the items under it see nothing of it; the pointer stays ours
        if edge == "" or event.button() != Qt.MouseButton.LeftButton:
            return False
        assert self._actions is not None
        self._actions.start_resize(EDGES[edge])
        return True

    def _clear_hover(self) -> None:
        """Tells the window's items the pointer has left them, as it comes onto an edge: the
        window's own Leave, which Qt Quick answers by ending every item's hover. Moves on the edge
        go no further, and the first past it hovers what is under it again."""
        window = self._window
        assert window is not None
        self._clearing = True
        try:
            QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
        finally:
            self._clearing = False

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
    def toggleFullScreen(self) -> None:  # noqa: N802
        """Full screen's key (R6.9, `full_screen_action`), in full size only: the mini player
        (R15) is never full screen."""
        window, actions = self._window, self._actions
        if actions is None or window is None or self._mini:
            return
        state = state_of(window)
        action = full_screen_action(state, self._before_full)
        if action == "full":
            self._before_full = state
            actions.full_screen()
        elif action == "maximize":
            actions.maximize()
        else:
            actions.restore()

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
    def doubleClick(self) -> None:  # noqa: N802
        """A double click on the header (`double_click_action`): on macOS what its setting says,
        elsewhere maximize or restore."""
        window, actions = self._window, self._actions
        if actions is None or window is None:
            return
        own = draws_own_header(self._platform)
        setting = "" if own else self._double_click_setting()  # macOS's alone
        free = window.screen().availableGeometry()
        filled = fills(window.frameGeometry(), free)
        action = double_click_action(self._platform, setting, state_of(window), filled)
        if action == "fill":
            self._unfilled = window.geometry()
            actions.set_geometry(filled_geometry(free, window.frameMargins()))
        elif action == "unfill" and self._unfilled is not None:
            actions.set_geometry(self._unfilled)
            self._unfilled = None
        elif action == "unfill":  # filled by the system (Window › Fill): its own way back
            actions.restore()
        elif action == "minimize":
            actions.minimize()
        elif action == "maximize":
            actions.maximize()
        elif action == "restore":
            actions.restore()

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
        return BUTTONS_ROOM  # full size's pin is in the row on every platform (#159)

    def _get_system_top(self) -> float:
        return self._room[0]

    def _get_system_left(self) -> float:
        return self._room[1]

    own = QtProperty(bool, _get_own, constant=True)
    fullScreenKey = QtProperty(  # noqa: N815  (QML's name)
        str, lambda self: full_screen_key(self._platform), constant=True
    )
    maximized = QtProperty(bool, _get_maximized, notify=changed)
    room = QtProperty(int, _get_room, constant=True)  # the row's, its own buttons or not
    systemTop = QtProperty(float, _get_system_top, notify=changed)  # macOS's title bar
    systemLeft = QtProperty(float, _get_system_left, notify=changed)  # macOS's traffic lights
