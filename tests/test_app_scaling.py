"""The interface's size (src/musikata/scaling.py; R18.3, R13.8): Settings' Text size times the
system's text size, held within 90 % to 150 %; what of the system's text size Qt doesn't follow
(Windows' Text size, GNOME's on Wayland), read and bounded; fractional display scaling passed
through as it is; and each window's content scaled in one place, laid out for the room it has, its
overlay of popups kept where its content is, at once on a change and on a resize.

Why: R18.3 asks for the whole interface to grow, not only its text, at once and without a restart;
a window laid out for its unscaled size would draw past its edges, and popups placed for it would
open off the window."""

import re

import pytest
import tree
from PySide6.QtCore import SLOT, QMetaObject, QPoint, Qt, QUrl
from PySide6.QtDBus import QDBusMessage, QDBusVariant
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import portal, scaling

QML = b"""
import QtQuick
import QtQuick.Controls.Basic
Window {
    width: 600; height: 400
    Item {  // what the window shows, filling its content from its corner, as Main.qml's do
        objectName: "page"
        anchors.fill: parent
        Item {
            objectName: "probe"
            // the overlay where popups are drawn, made as a popup's would be
            readonly property rect overlay: Qt.rect(Overlay.overlay.x, Overlay.overlay.y,
                                                    Overlay.overlay.width, Overlay.overlay.height)
        }
        Rectangle { objectName: "corner"; anchors.right: parent.right; anchors.bottom: parent.bottom
                    width: 20; height: 20; color: "red" }
    }
}
"""

# a window of cells the pointer hovers and clicks: 12 cells of 100 x 100 in the content's pixels,
# 4 a row, each its hover handler, its mouse area hovered and clicked, a button and a menu
POINTED = b"""
import QtQuick
import QtQuick.Controls.Basic
Window {
    width: 1000; height: 800  // room for the menu at 200 %: 500 x 400 of the content's pixels
    property string last: ""  // what was clicked last
    // what is hovered now, as the cells, the button and the menu's items say it
    readonly property string hovering: hovered()
    function hovered() {
        const out = []
        for (let i = 0; i < cells.count; i++) {
            const cell = cells.itemAt(i)
            if (cell === null) continue
            if (cell.handled) out.push("hover " + i)
            if (cell.contains) out.push("area " + i)
        }
        if (button.hovered) out.push("button")
        for (let j = 0; j < menu.count; j++)
            if (menu.itemAt(j).hovered) out.push("item " + j)
        return out.join(", ")
    }
    function openMenu() { menu.popup(Qt.point(100, 300)) }
    Item {
        anchors.fill: parent
        Repeater {
            id: cells
            model: 12
            Rectangle {
                required property int index
                readonly property bool handled: hover.hovered
                readonly property bool contains: area.containsMouse
                x: index % 4 * 100; y: Math.floor(index / 4) * 100; width: 100; height: 100
                HoverHandler { id: hover }
                MouseArea { id: area; anchors.fill: parent; hoverEnabled: true
                            onClicked: last = "click " + parent.index }
            }
        }
        Button { id: button; x: 0; y: 300; width: 100; height: 40; hoverEnabled: true }
        Menu {
            id: menu
            MenuItem { text: "a"; hoverEnabled: true }
            MenuItem { text: "b"; hoverEnabled: true; onTriggered: last = "chose b" }
        }
    }
}
"""


def test_the_scale_is_the_text_size_held_within_80_to_200_times_the_systems():
    assert scaling.factor(100) == 1.0 and scaling.factor(150) == 1.5 and scaling.factor(80) == 0.8
    assert (
        scaling.factor(200) == 2.0 and scaling.factor(175) == 1.75 and scaling.factor(125) == 1.25
    )
    assert scaling.factor(250) == 2.0 and scaling.factor(50) == 0.8  # a hand edit, bounded
    assert scaling.factor(120, 1.25) == 1.5 and scaling.factor(100, 2.25) == 2.25


@pytest.mark.parametrize(
    ("size", "step", "to"),
    [
        (80, 1, 90),
        (90, 1, 100),
        (100, 1, 110),
        (110, 1, 125),
        (125, 1, 150),
        (150, 1, 175),
        (175, 1, 200),
        (200, 1, 200),  # held at its most
        (200, -1, 175),
        (150, -1, 125),
        (125, -1, 110),
        (100, -1, 90),
        (80, -1, 80),  # held at its least
        (130, 0, 100),  # Ctrl+0
        (80, 0, 100),
        (120, 1, 125),  # an older MusiKata's size between steps: to the step beside it
        (120, -1, 110),
        (140, 1, 150),
        (140, -1, 125),
        (250, -1, 175),  # a hand edit past the range: from where it is held
        (40, 1, 90),
    ],
)
def test_a_zoom_key_steps_the_text_size_through_its_steps_and_ctrl_0_resets_it(size, step, to):
    """R13.8, R18.3: Ctrl++ and Ctrl+− step Text size through 80, 90, 100, 110, 125, 150, 175 and
    200, held at either end; Ctrl+0 sets it back to 100."""
    assert scaling.stepped(size, step) == to


def test_a_zoom_key_keeps_the_size_it_chose_and_says_it_and_at_a_limit_only_says_it(qapp):
    """R13.8, R18.3: the size a zoom key chooses is kept as Settings keeps it (`keep`, the app's)
    and said ("Text size 120 %"); at a limit, or Ctrl+0 at 100, nothing is kept, the size only
    said again. Alone, a Zoom only sets it."""
    alone = scaling.Zoom(100)
    alone.step(1)
    assert alone.text_size == 110 and alone.factor == 1.1
    zoom, kept, said = scaling.Zoom(175), [], []
    zoom.keep = lambda size: (kept.append(size), zoom.set_text_size(size))
    zoom.say = said.append
    zoom.step(1)
    zoom.step(1)
    zoom.step(0)
    zoom.step(0)
    zoom.step(-1)
    assert kept == [200, 100, 90] and zoom.factor == 0.9
    assert said == ["Text size 200 %", "Text size 200 %", "Text size 100 %", "Text size 100 %",
                    "Text size 90 %"]  # fmt: skip
    assert scaling.size_text(120) == "Text size 120 %"


@pytest.mark.parametrize(
    ("platform", "windows", "gnome", "text"),
    [
        ("windows", 125, None, 1.25),  # Settings › Accessibility › Text size
        ("windows", None, None, 1.0),  # never set
        ("windows", 400, None, 1.0),  # out of its bounds
        ("windows", True, None, 1.0),  # not a number
        ("wayland", None, 1.5, 1.5),  # GNOME's text-scaling-factor
        ("wayland", None, 1, 1.0),
        ("wayland", None, 0.1, 1.0),
        ("wayland", None, "1.5", 1.0),
        ("xcb", 150, 1.5, 1.0),  # X11: Qt follows it through the font DPI
        ("cocoa", 150, 1.5, 1.0),  # macOS has no text size of its own
    ],
)
def test_the_systems_text_size_is_read_where_qt_doesnt_follow_it(platform, windows, gnome, text):
    assert scaling.system_text_of(platform, windows=windows, gnome=gnome) == text


def test_gnomes_text_size_is_none_when_no_portal_answers():
    def no_bus(namespace, key):
        raise RuntimeError("no session bus")

    assert scaling.gnome_text_scale(no_bus) is None
    assert scaling.gnome_text_scale(lambda namespace, key: 1.25) == 1.25


def test_fractional_display_scaling_is_passed_through_as_it_is():
    scaling.follow_display_scaling()
    assert (
        QGuiApplication.highDpiScaleFactorRoundingPolicy()
        == Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


@pytest.mark.parametrize(
    ("scale", "least"),
    [(0.8, (960, 600)), (1.0, (960, 600)), (1.5, (960, 600)), (1.75, (1120, 700)),
     (2.0, (1280, 800)), (2.5, (1600, 1000))],
)  # fmt: skip
def test_above_150_the_windows_smallest_size_grows_with_the_scale(scale, least):
    """R18.3: never less room for the content than at 150 % (640 x 400 of its pixels)."""
    assert scaling.least_size((960, 600), scale) == least
    w, h = scaling.content_size(*scaling.least_size((960, 600), scale), scale)
    assert w >= 640 - 1 and h >= 400 - 1


def test_a_window_lays_its_content_out_in_its_size_divided_by_the_scale():
    assert scaling.content_size(1280, 800, 1.5) == (1280 / 1.5, 800 / 1.5)
    assert scaling.content_size(1280, 800, 1.0) == (1280, 800)


@pytest.fixture
def window(qapp):
    engine = QQmlEngine()
    c = QQmlComponent(engine)
    c.setData(QML, QUrl())
    w = c.create()
    assert w is not None, c.errorString()
    w.show()
    yield w
    w.close()
    engine.deleteLater()


def test_a_window_is_scaled_at_once_and_follows_its_resizes(window, qtbot):
    qtbot.waitExposed(window, timeout=WAIT)
    zoom = scaling.Zoom(100)
    zoom.attach(window)
    root, page = window.contentItem(), tree.one(window.contentItem(), "page")
    assert scaling.scale_of(window) == 1 and (root.width(), root.height()) == (600, 400)
    with qtbot.waitSignal(zoom.scaleChanged, timeout=WAIT):
        zoom.set_text_size(150)
    assert zoom.factor == 1.5 and zoom.property("scale") == 1.5 and zoom.text_size == 150
    assert scaling.scale_of(window) == 1.5 and (root.width(), root.height()) == (400, 400 / 1.5)
    # the items it holds scaled from its corner, never the root itself (the pointer's, #143)
    assert root.scale() == 1 and page.scale() == 1.5
    corner = tree.one(root, "corner")  # its right edge still at the window's
    assert corner.mapRectToScene(corner.boundingRect()).right() == pytest.approx(600)
    window.setWidth(900)
    qtbot.waitUntil(lambda: root.width() == 600, timeout=WAIT)
    assert scaling.ratio_of(window) == pytest.approx(window.effectiveDevicePixelRatio() * 1.5)
    zoom.set_text_size(150)  # no change: nothing redone
    zoom.set_system(1.0)
    assert page.scale() == 1.5
    zoom.detach()
    zoom.set_text_size(100)  # let go of: the window stays as it was
    assert page.scale() == 1.5 and scaling.ratio_of(None) == 1.0


def test_the_popups_overlay_stays_at_the_contents_corner(window, qtbot):
    """Qt centres the overlay on the window's size, which a scaled content no longer has: popups
    would open off the window."""
    qtbot.waitExposed(window, timeout=WAIT)
    zoom = scaling.Zoom(150)
    zoom.attach(window)
    probe = tree.one(window.contentItem(), "probe")
    assert probe.property("overlay").getRect() == (0, 0, 400, pytest.approx(400 / 1.5))
    window.setHeight(500)  # Qt places it again as the window resizes
    qtbot.waitUntil(lambda: window.contentItem().height() == pytest.approx(500 / 1.5), timeout=WAIT)
    assert probe.property("overlay").getRect() == (0, 0, 400, pytest.approx(500 / 1.5))
    zoom.detach()


@pytest.mark.parametrize("text_size", [80, 150, 200])
def test_what_the_pointer_hovers_and_clicks_is_what_is_drawn_under_it(qapp, qtbot, text_size):
    """#143: at 150 % what reacted to the pointer lay below and to the right of it. A move and a
    click at a known place in the window reach the cell drawn there, its hover handler and its
    mouse area, a button's hover and a menu's item, at 80 %, 150 % and 200 %."""
    engine = QQmlEngine()
    c = QQmlComponent(engine)
    c.setData(POINTED, QUrl())
    window = c.create()
    assert window is not None, c.errorString()
    zoom = scaling.Zoom(text_size)
    zoom.attach(window)
    window.show()
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=WAIT)
    scale = text_size / 100

    def at(x, y):  # a point of the content, in the window's pixels
        return QPoint(round(x * scale), round(y * scale))

    def hovered():
        return window.property("hovering")

    try:
        for cell, (x, y) in ((5, (150, 150)), (1, (170, 60)), (6, (260, 130)), (0, (20, 20))):
            QTest.mouseMove(window, at(x, y))
            qtbot.waitUntil(lambda c=cell: hovered() == f"hover {c}, area {c}", timeout=WAIT)
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(x, y))
            assert window.property("last") == f"click {cell}"
        QTest.mouseMove(window, at(50, 320))
        qtbot.waitUntil(lambda: hovered() == "button", timeout=WAIT)
        QMetaObject.invokeMethod(window, "openMenu")
        QTest.mouseMove(window, at(130, 300 + 40 + 20))  # the second item, 40 high
        qtbot.waitUntil(lambda: hovered() == "item 1", timeout=WAIT)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(130, 360))
        qtbot.waitUntil(lambda: window.property("last") == "chose b", timeout=WAIT)
    finally:
        zoom.detach()
        window.close()
        engine.deleteLater()


def test_the_windows_items_fill_their_content_from_its_corner():
    """Each item a window's content holds is scaled from the content's corner, so each must lie
    there: Main.qml's and FirstRun.qml's do (Shortcuts, Connections and Bindings aren't items)."""
    for name in ("Main.qml", "FirstRun.qml"):
        text = tree.qml(name)
        items = re.findall(r"(?m)^    ([A-Z]\w*) \{[ \t]*(?://[^\n]*)?\n(.*?)^    \}", text, re.S)
        drawn = [(kind, body) for kind, body in items
                 if kind not in ("Shortcut", "Connections", "Binding", "FolderDialog", "Repeater",
                                 "ZoomKeys")]  # fmt: skip
        assert drawn, name
        for kind, body in drawn:
            assert "anchors.fill: parent" in body, (name, kind)


class Bus:
    """A session bus answering as `answer` says: the value, or an error when it is None."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def call(self, ask, mode, timeout):
        self.asked.append((ask.service(), ask.path(), ask.interface(), ask.member(),
                           ask.arguments(), timeout))  # fmt: skip
        if self.answer is None:
            return ask.createErrorReply("org.freedesktop.DBus.Error.ServiceUnknown", "no portal")
        return ask.createReply(self.answer)


def test_the_portal_is_asked_for_one_setting_and_says_nothing_when_it_cant():
    bus = Bus(1.25)
    assert portal.read("org.gnome.desktop.interface", "text-scaling-factor", bus) == 1.25
    assert bus.asked == [(
        "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Settings", "ReadOne",
        ["org.gnome.desktop.interface", "text-scaling-factor"], portal.TIMEOUT,
    )]  # fmt: skip
    assert portal.read("org.gnome.desktop.interface", "text-scaling-factor", Bus(None)) is None
    assert scaling.gnome_text_scale(lambda n, k: portal.read(n, k, Bus(1.5))) == 1.5


class Signals:
    """A session bus whose signals a test sends: it keeps what connected to the portal's."""

    def __init__(self, takes=True):
        self.takes, self.connected = takes, []

    def connect(self, service, path, interface, name, receiver, slot):
        self.connected.append((service, path, interface, name, receiver, slot))
        return self.takes

    def send(self, *arguments):
        message = QDBusMessage.createSignal(portal.PATH, portal.INTERFACE, portal.CHANGED)
        message.setArguments(list(arguments))
        for *_, receiver, _slot in self.connected:
            receiver.heard(message)


TEXT = ("org.gnome.desktop.interface", "text-scaling-factor")


def test_the_portals_setting_changed_is_heard_for_its_one_setting():
    bus = Signals()
    watch = portal.Watch(*TEXT, bus=bus)
    assert watch.listening
    assert bus.connected == [(
        "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Settings", "SettingChanged", watch, SLOT("heard(QDBusMessage)"),
    )]  # fmt: skip
    heard = []
    watch.changed.connect(heard.append)
    bus.send(*TEXT, QDBusVariant(1.25))  # as the portal sends it: the value in a variant
    bus.send(*TEXT, 1.5)  # not wrapped
    bus.send("org.gnome.desktop.interface", "cursor-size", QDBusVariant(48))  # another key
    bus.send("org.gnome.desktop.a11y", "text-scaling-factor", QDBusVariant(2.0))  # namespace
    bus.send(*TEXT)  # short
    bus.send(*TEXT, QDBusVariant(1.0), "more")  # long
    assert heard == [1.25, 1.5]
    assert not portal.Watch(*TEXT, bus=Signals(takes=False)).listening  # no bus took it
    assert portal.value_of(["a", "b", QDBusVariant("x")], "a", "b") == (True, "x")


@pytest.mark.parametrize(
    ("said", "scale"),
    [
        (QDBusVariant(1.25), 1.25),  # GNOME's Large text
        (QDBusVariant(2), 2.0),  # a whole number
        (QDBusVariant(0.1), 1.0),  # under its bounds
        (QDBusVariant("1.5"), 1.0),  # as text
        (QDBusVariant(True), 1.0),  # a bool
    ],
)
def test_gnomes_text_size_is_followed_as_it_changes_and_rescales_at_once(qtbot, said, scale):
    """R18.3: on Wayland GNOME's text-scaling-factor is followed through the portal's
    SettingChanged, without a restart; its value taken as a read takes it."""
    bus = Signals()
    zoom = scaling.Zoom(100, 1.5)
    zoom.follow(portal.Watch(*TEXT, bus=bus, parent=zoom))
    # from 150 % (1.5 at start) to the new one
    with qtbot.waitSignal(zoom.scaleChanged, timeout=WAIT):
        bus.send(*TEXT, said)
    assert zoom.factor == scale
    zoom.detach()  # let go of: the portal no longer heard
    bus.send(*TEXT, QDBusVariant(1.75))
    assert zoom.factor == scale
