"""The window's own header (R6.4, musikata.titlebar): on Linux and Windows the window is frameless
and draws its own buttons, minimize, maximize or restore, and close, each calling its window action
and reached by the keyboard; its header's empty space moves it once dragged and a double click there
maximizes or restores it; its edges and corners resize it, within margins of the window's own
pixels at any text size (R18.3), and nothing under an edge stays hovered while the pointer is on
it. On macOS the system's buttons are kept, over the sidebar's top, which leaves them room, and a
double click on the header does what the system's setting for its own title bars says.

Why: a frameless window has nothing of the system's to move, resize, minimize or close it; each of
those is MusiKata's own, and a window that can't be moved or closed is broken for everyone. The
system still does the move and the resize (startSystemMove, startSystemResize), so its snapping
stays; what a person sees doing it on a real desktop is tier 3's."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QEvent,
    QMargins,
    QObject,
    QPoint,
    QPointF,
    QRect,
    Qt,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QAccessible, QEnterEvent, QWindow
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, lastinput, layout, scaling, titlebar, windows

W = Qt.WindowType
LEFT = Qt.MouseButton.LeftButton
PLAIN = Qt.KeyboardModifier.NoModifier


@pytest.mark.parametrize(
    ("platform", "own"), [("linux", True), ("win32", True), ("darwin", False), ("freebsd", True)]
)
def test_the_window_draws_its_own_header_on_linux_and_windows_and_keeps_macos_own(platform, own):
    assert titlebar.draws_own_header(platform) is own
    flags = titlebar.flags_for(platform)
    assert bool(flags & W.FramelessWindowHint) is own
    assert bool(flags & W.ExpandedClientAreaHint) is not own  # macOS: under its title bar
    assert bool(flags & W.NoTitleBarBackgroundHint) is not own
    assert flags & W.Window


@pytest.mark.parametrize(
    ("x", "y", "edge"),
    [
        (3, 300, "left"),
        (797, 300, "right"),
        (400, 2, "top"),
        (400, 598, "bottom"),
        (0, 0, "top-left"),
        (12, 3, "top-left"),  # along the top, near the corner: both ways
        (3, 12, "top-left"),
        (798, 10, "top-right"),
        (2, 590, "bottom-left"),
        (790, 597, "bottom-right"),
        (799, 599, "bottom-right"),
        (6, 300, ""),  # just past the margin
        (400, 300, ""),
        (-1, 300, ""),  # outside
        (800, 300, ""),
        (400, 600, ""),
    ],
)
def test_a_point_within_the_margin_of_an_edge_or_corner_resizes_from_it(x, y, edge):
    assert titlebar.edge_at(x, y, 800, 600) == edge


@pytest.mark.parametrize("state", ["maximized", "fullscreen", "minimized"])
def test_a_window_the_system_sizes_has_no_edges(state):
    assert titlebar.edge_at(2, 300, 800, 600, state) == ""
    assert titlebar.edge_at(2, 300, 800, 600, "windowed") == "left"


def test_every_edge_has_its_qt_edges_and_pointer():
    assert set(titlebar.EDGES) == set(titlebar.CURSORS)
    assert titlebar.EDGES["top-right"] == Qt.Edge.TopEdge | Qt.Edge.RightEdge
    assert titlebar.CURSORS["top-right"] == Qt.CursorShape.SizeBDiagCursor


@pytest.mark.parametrize(
    ("state", "action"),
    [("windowed", "maximize"), ("maximized", "restore"), ("fullscreen", "restore"),
     ("minimized", "maximize")],
)  # fmt: skip
def test_the_maximize_button_and_a_double_click_maximize_or_restore(state, action):
    assert titlebar.maximize_action(state) == action


@pytest.mark.parametrize(
    ("setting", "state", "filled", "action"),
    [
        ("Fill", "windowed", False, "fill"),  # the screen's free area, not full screen
        ("Fill", "maximized", False, "fill"),
        ("Fill", "windowed", True, "unfill"),  # filled: back to where it was
        ("Fill", "maximized", True, "unfill"),
        ("Maximize", "windowed", False, "maximize"),  # macOS's zoom
        ("Maximize", "maximized", False, "restore"),
        ("Maximize", "windowed", True, "maximize"),
        ("Minimize", "windowed", False, "minimize"),
        ("Minimize", "maximized", True, "minimize"),
        ("None", "windowed", False, ""),
        ("None", "maximized", True, ""),
        ("Fill", "fullscreen", True, ""),  # full screen: the system's own
        ("Maximize", "fullscreen", False, ""),
        ("Minimize", "fullscreen", False, ""),
    ],
)
def test_on_macos_a_double_click_does_what_the_systems_setting_says(setting, state, filled, action):
    assert titlebar.double_click_action("darwin", setting, state, filled) == action


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize("setting", ["Fill", "Maximize", "Minimize", "None"])
def test_on_linux_and_windows_a_double_click_maximizes_or_restores_whatever_macos_says(
    platform, setting
):
    for state in ("windowed", "maximized", "fullscreen"):
        expected = titlebar.maximize_action(state)
        assert titlebar.double_click_action(platform, setting, state, True) == expected
        assert titlebar.double_click_action(platform, setting, state, False) == expected


@pytest.mark.parametrize(
    ("value", "version", "setting"),
    [
        ("Fill", "15.1", "Fill"),
        ("Maximize", "15.1", "Maximize"),
        ("Minimize", "14.7", "Minimize"),
        ("None", "26.0", "None"),
        ("Fill", "14.7", "Fill"),  # as written, whatever the version
        (None, "15.0", "Fill"),  # missing: the system's own default, Fill from macOS 15
        (None, "26.1", "Fill"),
        (None, "14.7.1", "Maximize"),  # and Zoom before it
        ("Zoom", "14.7", "Maximize"),  # unknown: the default too
        ("", "15.2", "Fill"),
        ("fill", "14.0", "Maximize"),  # macOS writes it capitalized; anything else is unknown
        (None, "", "Fill"),  # no version read: the newest system's
        (None, "fifteen", "Fill"),
    ],
)
def test_the_macos_setting_read_is_its_value_or_else_the_systems_default(value, version, setting):
    assert titlebar.macos_double_click(value, version) == setting


def test_filling_takes_the_screens_free_area_inside_the_windows_frame():
    free = QRect(0, 25, 1440, 850)  # under the menu bar, beside the Dock
    assert titlebar.filled_geometry(free, QMargins(0, 0, 0, 0)) == free
    assert titlebar.filled_geometry(free, QMargins(1, 28, 1, 1)) == QRect(1, 53, 1438, 821)
    assert titlebar.fills(QRect(0, 25, 1440, 850), free)
    assert titlebar.fills(QRect(1, 25, 1439, 851), free)  # a pixel off: the system's rounding
    assert not titlebar.fills(QRect(0, 25, 1200, 850), free)
    assert not titlebar.fills(QRect(100, 125, 1440, 850), free)


def test_a_press_moves_the_window_only_once_dragged_past_the_platforms_distance():
    assert not titlebar.moved_enough(0, 0, 10)
    assert not titlebar.moved_enough(6, 7, 10)
    assert titlebar.moved_enough(6, 8, 10)
    assert titlebar.moved_enough(-10, 0, 10)


def test_macos_leaves_room_for_its_buttons_and_nothing_else_does():
    assert titlebar.system_room("linux", 0, 1.0) == (0, 0)
    assert titlebar.system_room("win32", 28, 1.5) == (0, 0)
    assert titlebar.system_room("darwin", 32, 1.0) == (32, titlebar.TRAFFIC_LIGHTS)
    assert titlebar.system_room("darwin", 0, 1.0) == (titlebar.TITLE_BAR, titlebar.TRAFFIC_LIGHTS)
    # in the content's pixels: the system's buttons don't grow with Text size (R18.3)
    top, left = titlebar.system_room("darwin", 30, 1.5)
    assert (top, left) == (pytest.approx(20), pytest.approx(titlebar.TRAFFIC_LIGHTS / 1.5))
    assert titlebar.system_room("darwin", 30, 0) == (30, titlebar.TRAFFIC_LIGHTS)


class Actions:
    """The window's actions, written down rather than done (no real minimize in a test)."""

    def __init__(self, window):
        self.window, self.done = window, []

    def minimize(self):
        self.done.append("minimize")

    def maximize(self):
        self.done.append("maximize")

    def restore(self):
        self.done.append("restore")

    def full_screen(self):
        self.done.append("full screen")

    def close(self):
        self.done.append("close")

    def start_move(self):
        self.done.append("move")

    def start_resize(self, edges):
        self.done.append(edges)

    def set_geometry(self, rect):
        self.done.append(("geometry", rect))


QML = b"""
import QtQuick
import "."
Window {
    id: win
    required property var bar
    required property var input
    property var mini: null
    width: 800
    height: 500
    Binding { target: Theme; property: "keys"; value: win.input }
    Binding { target: Theme; property: "keyboard"; value: win.input.keyboard }
    WindowDrag { objectName: "drag"; width: win.contentItem.width; height: 64; bar: win.bar }
    Rectangle {  // a control in the header: a drag from it never moves the window
        objectName: "control"
        x: 200; y: 14; width: 40; height: 36
        property int taps: 0
        TapHandler { onTapped: parent.taps++ }
    }
    Rectangle {  // at the window's left edge: hovered, then not as the pointer reaches the edge
        objectName: "hoverable"
        x: 0; y: 100; width: 100; height: 100
        property bool hovered: hover.hovered
        HoverHandler { id: hover }
    }
    WindowButtons {
        objectName: "buttons"
        anchors { top: parent.top; right: parent.right; topMargin: 8; rightMargin: 5 }
        bar: win.bar
        mini: win.mini
    }
}
"""


@pytest.fixture
def made(qapp):
    """A window of WindowDrag and WindowButtons over a TitleBar of `platform`, its actions a
    test's."""
    kept = []

    def make(platform="linux", setting="Maximize", mini=None):
        engine = QQmlEngine()
        c = QQmlComponent(engine)
        c.setData(QML, QUrl.fromLocalFile(app.QML))
        actions = {}

        def actions_of(window):
            actions["it"] = Actions(window)
            return actions["it"]

        bar = titlebar.TitleBar(platform, actions_of, lambda: setting)
        props = {"bar": bar, "input": lastinput.installed()}
        if mini is not None:
            props["mini"] = mini
        window = c.createWithInitialProperties(props)
        assert window is not None, c.errorString()
        bar.attach(window)
        lastinput.installed().watch(window)
        window.show()
        QTest.qWaitForWindowExposed(window)
        kept.append((engine, c, window, bar))
        return window, bar, actions["it"]

    yield make
    for engine, _, window, bar in kept:
        bar.detach()
        windows.close(window)
        engine.deleteLater()


def name_of(item):
    return QAccessible.queryAccessibleInterface(item).text(QAccessible.Text.Name)


def centre(item):
    return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()


def test_on_linux_the_window_is_frameless_with_its_three_buttons_each_named(made, qtbot):
    window, bar, _ = made("linux")
    assert window.flags() & W.FramelessWindowHint
    assert bar.property("own") and bar.property("room") == titlebar.BUTTONS_ROOM
    buttons = tree.one(window.contentItem(), "buttons")
    assert buttons.isVisible()
    names = [name_of(tree.one(buttons, n)) for n in
             ("minimizeWindow", "maximizeWindow", "closeWindow")]  # fmt: skip
    assert names == ["Minimize", "Maximize", "Close"]
    # at the window's top right corner, left to right
    close = tree.one(buttons, "closeWindow")
    right = close.mapToScene(QPointF(close.width(), 0))
    assert right.x() == pytest.approx(window.width() - 5)
    assert (bar.property("systemTop"), bar.property("systemLeft")) == (0, 0)


def test_on_macos_the_systems_buttons_are_kept_and_none_of_its_own_drawn(made, qtbot):
    window, bar, _ = made("darwin")
    assert not window.flags() & W.FramelessWindowHint
    assert window.flags() & W.ExpandedClientAreaHint
    assert not bar.property("own")
    assert bar.property("room") == titlebar.BUTTONS_ROOM  # full size's pin's row (#159)
    assert not tree.one(window.contentItem(), "buttons").isVisible()
    assert bar.property("systemTop") >= titlebar.TITLE_BAR  # room above the sidebar's top
    assert bar.property("systemLeft") == titlebar.TRAFFIC_LIGHTS


class Pin(QObject):
    """Full size's pin as musikata.miniplayer.MiniPlayer gives it: its state, icon and tooltip,
    and a click stepping it."""

    changed = Signal()
    STATES = ("off", "top", "top_spaces", "spaces")
    TIPS = {"off": "Pin: off", "top": "Pin: on top", "top_spaces": "Pin: on top, all spaces",
            "spaces": "Pin: all spaces"}  # fmt: skip

    def __init__(self):
        super().__init__()
        self.state = "off"

    @Slot()
    def cycleFullPin(self):  # noqa: N802
        self.state = self.STATES[(self.STATES.index(self.state) + 1) % 4]
        self.changed.emit()

    fullPin = Property(str, lambda self: self.state, notify=changed)
    fullPinIcon = Property(str, lambda self: "pin" if self.state == "off" else "pinTop",
                           notify=changed)  # fmt: skip
    fullPinTip = Property(str, lambda self: self.TIPS[self.state], notify=changed)


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_full_sizes_pin_sits_in_the_title_bar_on_every_platform_and_steps_on_a_click(
    made, qtbot, platform
):
    """#159: left of the window's own buttons on Linux and Windows; on macOS, whose own buttons
    are at the window's left, alone at the top right. Named by its tooltip, which names its
    state; a click, Enter or Space steps it."""
    pin = Pin()
    window, bar, actions = made(platform, mini=pin)
    buttons = tree.one(window.contentItem(), "buttons")
    button = tree.one(buttons, "fullPin")
    assert buttons.isVisible() and button.isVisible() and name_of(button) == "Pin: off"
    right = buttons.mapToScene(QPointF(buttons.width(), 0)).x()
    assert right == pytest.approx(window.width() - 5)  # the row at the top right corner
    own = [tree.one(buttons, n) for n in ("minimizeWindow", "maximizeWindow", "closeWindow")]
    if platform == "linux":
        assert all(b.isVisible() for b in own)
        assert button.mapToScene(QPointF(0, 0)).x() < own[0].mapToScene(QPointF(0, 0)).x()
    else:
        assert not any(b.isVisible() for b in own)  # the system's own, at the left
        assert button.mapToScene(QPointF(button.width(), 0)).x() == pytest.approx(right)
    QTest.mouseClick(window, LEFT, PLAIN, centre(button))
    assert pin.state == "top" and name_of(button) == "Pin: on top"
    assert actions.done == []
    window.requestActivate()
    for _ in range(10):
        QTest.keyClick(window, Qt.Key.Key_Tab)
        if window.activeFocusItem() is button:
            break
    assert window.activeFocusItem() is button
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert pin.state == "top_spaces"


def test_without_a_mini_player_the_row_is_the_windows_own_alone(made, qtbot):
    """The first start's window has no player, so no pin; on macOS no row at all."""
    window, _, _ = made("linux")
    buttons = tree.one(window.contentItem(), "buttons")
    assert not tree.one(buttons, "fullPin").isVisible()
    mac, _, _ = made("darwin")
    assert not tree.one(mac.contentItem(), "buttons").isVisible()


def test_each_button_calls_its_window_action(made, qtbot):
    window, bar, actions = made()
    buttons = tree.one(window.contentItem(), "buttons")
    for name in ("minimizeWindow", "maximizeWindow", "closeWindow"):
        QTest.mouseClick(window, LEFT, PLAIN, centre(tree.one(buttons, name)))
    assert actions.done == ["minimize", "maximize", "close"]


def test_maximized_its_button_restores_and_says_so(made, qtbot):
    window, bar, actions = made()
    maximize = tree.one(window.contentItem(), "maximizeWindow")
    windows.show_as(window, QWindow.Visibility.Maximized)  # the system maximized it
    qtbot.waitUntil(lambda: bar.property("maximized"), timeout=WAIT)
    assert name_of(maximize) == "Restore"
    QTest.mouseClick(window, LEFT, PLAIN, centre(maximize))
    assert actions.done == ["restore"]
    # no edges while maximized: a press at the left edge goes on to the window
    QTest.mousePress(window, LEFT, PLAIN, QPoint(2, 300))
    QTest.mouseRelease(window, LEFT, PLAIN, QPoint(2, 300))
    assert actions.done == ["restore"]
    windows.show_as(window, QWindow.Visibility.Windowed)
    qtbot.waitUntil(lambda: not bar.property("maximized"), timeout=WAIT)
    assert name_of(maximize) == "Maximize"


def test_the_buttons_are_reached_by_tab_and_pressed_by_enter_and_space(made, qtbot):
    window, _, actions = made()
    window.requestActivate()
    reached = []
    for _ in range(10):
        QTest.keyClick(window, Qt.Key.Key_Tab)
        item = window.activeFocusItem()
        if item is not None and item.objectName() in ("minimizeWindow", "closeWindow"):
            reached.append(item.objectName())
            QTest.keyClick(window, Qt.Key.Key_Space if reached == ["minimizeWindow"]
                           else Qt.Key.Key_Return)  # fmt: skip
        if reached[-1:] == ["closeWindow"]:
            break
    assert reached == ["minimizeWindow", "closeWindow"]
    assert actions.done == ["minimize", "close"]


def test_the_headers_empty_space_moves_the_window_once_dragged_and_a_double_click_maximizes(
    made, qtbot
):
    window, _, actions = made()
    QTest.mouseClick(window, LEFT, PLAIN, QPoint(400, 30))  # a click alone: nothing
    assert actions.done == []
    QTest.mousePress(window, LEFT, PLAIN, QPoint(400, 30))
    for x in range(402, 440, 4):
        QTest.mouseMove(window, QPoint(x, 30))
    QTest.mouseRelease(window, LEFT, PLAIN, QPoint(440, 30))
    assert actions.done == ["move"]  # once, past the drag distance
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    assert actions.done == ["move", "maximize"]
    control = tree.one(window.contentItem(), "control")  # a control takes its own press
    QTest.mousePress(window, LEFT, PLAIN, QPoint(220, 30))
    for x in range(222, 300, 4):
        QTest.mouseMove(window, QPoint(x, 30))
    QTest.mouseRelease(window, LEFT, PLAIN, QPoint(300, 30))
    QTest.mouseClick(window, LEFT, PLAIN, QPoint(220, 30))
    assert actions.done == ["move", "maximize"] and control.property("taps") == 1


@pytest.mark.parametrize(
    ("setting", "done"),
    [("Maximize", ["maximize"]), ("Minimize", ["minimize"]), ("None", [])],
)
def test_on_macos_a_double_click_on_the_header_follows_the_systems_setting(
    made, qtbot, setting, done
):
    window, _, actions = made("darwin", setting)
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    assert actions.done == done


def test_on_macos_set_to_fill_a_double_click_fills_the_screen_and_another_puts_it_back(made, qtbot):
    window, _, actions = made("darwin", "Fill")
    before = window.geometry()
    free = window.screen().availableGeometry()
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    filled = titlebar.filled_geometry(free, window.frameMargins())
    assert actions.done == [("geometry", filled)]
    windows.set_geometry(window, filled)  # as the system does it
    qtbot.waitUntil(lambda: titlebar.fills(window.frameGeometry(), free), timeout=WAIT)
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    assert actions.done == [("geometry", filled), ("geometry", before)]
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))  # still filled, as it wasn't put back
    assert actions.done[-1] == "restore"  # nothing kept: the system's own fill undone


def test_on_linux_a_double_click_maximizes_or_restores_whatever_macos_would_say(made, qtbot):
    window, bar, actions = made("linux", "Minimize")
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    assert actions.done == ["maximize"]
    windows.show_as(window, QWindow.Visibility.Maximized)  # the system maximized it
    qtbot.waitUntil(lambda: bar.property("maximized"), timeout=WAIT)
    QTest.mouseDClick(window, LEFT, PLAIN, QPoint(500, 30))
    assert actions.done == ["maximize", "restore"]


def test_the_edge_tells_what_is_under_it_the_pointer_left_and_past_it_hover_comes_back(made, qtbot):
    """A press on the edge resizes the window, so nothing under it stays highlighted there."""
    window, bar, _ = made()
    item = tree.one(window.contentItem(), "hoverable")
    QTest.mouseMove(window, QPoint(50, 150))
    qtbot.waitUntil(lambda: item.property("hovered"), timeout=WAIT)
    QTest.mouseMove(window, QPoint(titlebar.EDGE - 2, 150))
    qtbot.waitUntil(lambda: not item.property("hovered"), timeout=WAIT)
    assert bar.edge_shown and window.cursor().shape() == Qt.CursorShape.SizeHorCursor
    QTest.mouseMove(window, QPoint(1, 160))  # along the edge: still nothing hovered
    assert not item.property("hovered")
    assert bar.edge_shown
    QTest.mouseMove(window, QPoint(50, 150))
    qtbot.waitUntil(lambda: item.property("hovered"), timeout=WAIT)
    assert not bar.edge_shown
    # the pointer leaves the window, then comes in at its edge: what is under it isn't hovered
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
    qtbot.waitUntil(lambda: not item.property("hovered"), timeout=WAIT)
    at = QPointF(2, 150)
    QCoreApplication.sendEvent(window, QEnterEvent(at, at, window.mapToGlobal(at)))
    assert not item.property("hovered")
    assert bar.edge_shown
    QTest.mouseMove(window, QPoint(60, 150))
    qtbot.waitUntil(lambda: item.property("hovered"), timeout=WAIT)


@pytest.mark.parametrize("text_size", [100, 150])
def test_its_edges_resize_it_in_the_windows_pixels_and_the_buttons_scale(made, qtbot, text_size):
    """At 150 % the content and its buttons are half as large again; the edges stay 6 of the
    window's pixels, as the system's are (R18.3)."""
    window, bar, actions = made()
    zoom = scaling.Zoom(text_size)
    zoom.attach(window)
    try:
        close = tree.one(window.contentItem(), "closeWindow")
        drawn = close.mapRectToScene(close.boundingRect())
        assert drawn.width() == pytest.approx(34 * text_size / 100)  # the window's pixels
        QTest.mouseMove(window, QPoint(400, 300))
        QTest.mouseMove(window, QPoint(titlebar.EDGE - 1, 300))
        assert window.cursor().shape() == Qt.CursorShape.SizeHorCursor and bar.edge_shown
        QTest.mouseMove(window, QPoint(titlebar.EDGE, 300))  # past it: the window's own pointer
        assert not bar.edge_shown
        QTest.mousePress(window, LEFT, PLAIN, QPoint(titlebar.EDGE, 300))
        QTest.mouseRelease(window, LEFT, PLAIN, QPoint(titlebar.EDGE, 300))
        assert actions.done == []
        QTest.mousePress(window, LEFT, PLAIN, QPoint(titlebar.EDGE - 1, 300))
        QTest.mouseRelease(window, LEFT, PLAIN, QPoint(titlebar.EDGE - 1, 300))
        QTest.mousePress(window, LEFT, PLAIN, QPoint(window.width() - 2, window.height() - 2))
        QTest.mouseRelease(window, LEFT, PLAIN, QPoint(window.width() - 2, window.height() - 2))
        QTest.mousePress(window, Qt.MouseButton.RightButton, PLAIN, QPoint(2, 300))  # not left
        QTest.mouseRelease(window, Qt.MouseButton.RightButton, PLAIN, QPoint(2, 300))
        assert actions.done == [Qt.Edge.LeftEdge, Qt.Edge.BottomEdge | Qt.Edge.RightEdge]
        QTest.mouseMove(window, QPoint(2, 300))
        assert bar.edge_shown
        leave = QEvent(QEvent.Type.Leave)
        QCoreApplication.sendEvent(window, leave)  # the pointer gone: its shape let go of
        assert not bar.edge_shown
    finally:
        zoom.detach()


def test_a_window_let_go_of_takes_no_more_events(made, qtbot):
    window, bar, actions = made()
    bar.detach()
    bar.detach()  # twice: nothing to let go of
    QTest.mousePress(window, LEFT, PLAIN, QPoint(2, 300))
    QTest.mouseRelease(window, LEFT, PLAIN, QPoint(2, 300))
    assert actions.done == []
    assert not bar.eventFilter(window, QEvent(QEvent.Type.Leave))
    bar.attach(window)  # the fixture lets go of it


def test_with_no_window_the_buttons_do_nothing(qapp):
    bar = titlebar.TitleBar("linux", Actions)
    bar.minimize()
    bar.toggleMaximized()
    bar.doubleClick()
    bar.close()
    bar.move()
    assert not bar.property("maximized")
    assert bar.moves(0, 100) and not bar.moves(0, 0)


def test_the_real_actions_ask_the_window(qapp, qtbot):
    """`WindowActions` on a real (offscreen) window: the system can't move or resize one there,
    and says so; maximize and restore are the window's."""
    window = QWindow()
    window.resize(400, 300)
    window.show()
    QTest.qWaitForWindowExposed(window)
    acts = titlebar.WindowActions(window)
    acts.start_move()
    acts.start_resize(Qt.Edge.LeftEdge)
    acts.maximize()
    qtbot.waitUntil(lambda: titlebar.state_of(window) == "maximized", timeout=WAIT)
    acts.restore()
    qtbot.waitUntil(lambda: titlebar.state_of(window) == "windowed", timeout=WAIT)
    acts.set_geometry(QRect(20, 30, 300, 200))
    qtbot.waitUntil(lambda: window.geometry() == QRect(20, 30, 300, 200), timeout=WAIT)
    acts.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=WAIT)


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(s.index, [
        {"path": "Mara Okafor/Kindling/01 Ember.flac", "title": "Ember", "artist": "Mara Okafor",
         "album": "Kindling", "track": 1, "genres": ["Folk"], "length": 180.0},
    ])  # fmt: skip
    s.library.reload()
    s.window.show()
    QTest.qWaitForWindowExposed(s.window)
    yield s
    s.close()


def scene_rect(item):
    return item.mapRectToScene(item.boundingRect())


@pytest.mark.slow
@pytest.mark.parametrize("text_size", [100, 150])
def test_the_main_windows_buttons_sit_at_its_top_right_beside_the_header_and_over_the_panel(
    shell, qtbot, qtlog, text_size
):
    """R6.4 on Linux: the main window is frameless, its buttons at its top right corner, the
    header's ⋮ left of them; the docked panel's heading under them and Now Playing under them, as
    L03 and N03 draw them, and they under a dialog's scrim; the sidebar's top and the header's
    empty space move the window."""
    window, content = shell.window, shell.window.contentItem()
    assert window.flags() & W.FramelessWindowHint
    shell.zoom.set_text_size(text_size)
    scale = text_size / 100
    qtbot.waitUntil(lambda: scaling.scale_of(shell.window) == scale, timeout=WAIT)
    window.grabWindow()
    buttons = tree.one(content, "windowButtons")
    at = scene_rect(buttons)
    assert buttons.isVisible() and at.right() == pytest.approx(window.width() - 5 * scale)
    assert at.top() == pytest.approx(8 * scale)
    assert scene_rect(tree.one(content, "more")).right() < at.left()
    assert scene_rect(tree.one(content, "headerDrag")).top() == 0
    side = tree.one(content, "sideDrag")
    assert side.height() == tree.one(content, "sideScroll").y()
    shell.changes.show()  # Change history docked on the right: its heading under the buttons
    window.grabWindow()
    panel = tree.one(content, "historyPanel")
    qtbot.waitUntil(lambda: panel.isVisible(), timeout=WAIT)
    window.grabWindow()
    for name in ("historyHeading", "closeHistory"):
        assert scene_rect(tree.one(panel, name)).top() > at.bottom(), name
    more = scene_rect(tree.one(content, "more"))
    assert more.right() < scene_rect(panel).left()  # the header ends at the panel: no room kept
    shell.changes.hide()
    shell.now.open()  # Now Playing: the buttons over it, its top row the title bar
    now = tree.one(content, "nowPlaying")
    qtbot.waitUntil(lambda: now.isVisible(), timeout=WAIT)
    kids = tree.one(content, "fullSize").childItems()  # the full-size window's (R15.1)
    assert kids.index(buttons) > kids.index(now) and buttons.isVisible()
    # under the Equalizer panel's scrim and a dialog's, as N05 and T01 draw them
    for over in ("equalizer", "toolOverlay", "settingsOverlay"):
        assert kids.index(buttons) < kids.index(tree.one(content, over)), over
    assert tree.one(now, "nowDrag").isVisible()
    assert scene_rect(tree.one(now, "backToLibrary")).left() == pytest.approx(20 * scale)
    shell.now.close()
    assert layout.faults(window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_first_starts_window_draws_its_own_header_too(tmp_path, qtbot, qtlog):
    first = app.first_start({"HOME": str(tmp_path)})
    try:
        first.window.show()
        QTest.qWaitForWindowExposed(first.window)
        assert first.window.flags() & W.FramelessWindowHint
        content = first.window.contentItem()
        buttons = tree.one(content, "windowButtons")
        assert buttons.isVisible()
        assert scene_rect(buttons).right() == pytest.approx(first.window.width() - 5)
        assert tree.one(content, "firstDrag").isVisible()
        assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    finally:
        first.close()
