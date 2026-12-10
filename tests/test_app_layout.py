"""The layout check (src/musikata/layout.py; A1.6, R18.3): a text past the card or control it sits
in is found, one inside isn't, and a clip above the card doesn't excuse it (a card scrolled out of
view is still judged); a text its card, its cell or itself clips is cut off, while a list scrolling
it out of sight isn't, but one that only scrolls down cuts what runs past its side; two texts drawn
over each other overlap, unless an opaque card drawn later hides one, or they are one text drawn
twice, or one is drawn in no colour; inside an open popup as anywhere else. The tests walk the tree
with tests/tree.py."""

import pytest
import tree
from PySide6.QtCore import QRectF, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from waits import WAIT

from musikata import layout

QML = """
import QtQuick
import QtQuick.Controls.Basic
Window {
    width: 400; height: 300
    Rectangle {
        objectName: "card"; x: 10; y: 10; width: 120; height: 40; color: "#171a21"
        Text { objectName: "long"; text: "%(long)s"; font.pixelSize: 13 }
        Text {
            y: 20; width: 120; elide: Text.ElideRight; font.pixelSize: 13
            text: "elided, however long it runs"
        }
        Text { text: "   "; width: 900 }
        Text { visible: false; text: "hidden, so not judged at all"; width: 900 }
    }
    Rectangle {
        x: 10; y: 100; width: 120; height: 40; color: "#00000000"     // not filled: not a box
        Text { x: 395; text: "past the window"; font.pixelSize: 13 }
    }
    Item {
        x: 10; y: 160; width: 100; height: 40; clip: true
        Rectangle { width: 100; height: 40; color: "#171a21"
            Text { x: 60; text: "past its card, a clip above it hiding it"; font.pixelSize: 13 }
        }
    }
    Rectangle {
        x: 10; y: 220; width: 100; height: 40; color: "#171a21"; clip: true
        Text { x: 60; text: "clipped by its own card: cut off"; font.pixelSize: 13 }
    }
    Control {
        x: 200; y: 220; width: 60; height: 30
        background: Rectangle { objectName: "chip"; color: "#1e222b" }
        contentItem: Text { text: "%(button)s"; font.pixelSize: 13 }
    }
}
"""


@pytest.fixture
def engine():
    e = QQmlEngine()
    yield e
    e.deleteLater()


HELD = []  # each window's component: one collected takes its window with it


def window(engine, long="fits", button="OK"):
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData((QML % {"long": long, "button": button}).encode(), QUrl())
    w = c.create()
    assert w is not None, c.errorString()
    w.show()
    return w


def test_texts_inside_their_boxes_pass_and_those_past_them_or_cut_off_say_how_far(engine, qtbot):
    w = window(engine)
    qtbot.waitExposed(w, timeout=WAIT)
    found = layout.faults(w)
    assert [f["text"] for f in found] == [
        "past the window", "past its card, a clip above it hiding it",
        "clipped by its own card: cut off",
    ]  # fmt: skip
    assert "runs past the window: right by" in found[0]["line"]
    assert "runs past QQuickRectangle: right by" in found[1]["line"]
    assert "is cut off by QQuickRectangle: right by" in found[2]["line"]
    w.close()


def test_a_long_text_in_a_card_and_in_a_controls_background_is_found(engine, qtbot):
    w = window(engine, long="a title much longer than its card can hold", button="Save to 4 files")
    qtbot.waitExposed(w, timeout=WAIT)
    found = {f["text"]: f["line"] for f in layout.faults(w)}
    assert "runs past card: right by" in found["a title much longer than its card can hold"]
    assert "runs past chip: right by" in found["Save to 4 files"]
    w.close()


def test_filled_means_a_visible_rectangle_with_size_and_colour():
    assert not layout._filled(None) and not layout._filled("not an item")


LAYERS = """
import QtQuick
Window {
    width: 600; height: 400
    Rectangle {
        objectName: "card"; x: 10; y: 10; width: 300; height: 60; color: "#171a21"
        Text { text: "Signal Fires"; font.pixelSize: 13 }
        Text { x: 40; text: "%(over)s"; font.pixelSize: 13 }
        Text { y: 30; text: "Twice"; font.pixelSize: 13 }
        Text { y: 30; text: "Twice"; font.pixelSize: 13 }
        Text { y: 30; x: 10; text: "unseen, in no colour"; color: "transparent" }
    }
    Text { x: 10; y: 100; text: "under the dialog"; font.pixelSize: 13 }
    Rectangle {  // a dialog's card, drawn after the text under it, opaque
        objectName: "dialog"; x: 0; y: 90; width: 300; height: 40; color: "#1e222b"
    }
    Text { x: 20; y: 104; text: "the dialog's own"; font.pixelSize: 13 }
    Rectangle {  // a see-through card hides nothing
        x: 0; y: 150; width: 300; height: 40; color: "#801e222b"
        Text { x: 10; y: 4; text: "seen through"; font.pixelSize: 13 }
    }
    Text { x: 20; y: 158; text: "behind it"; font.pixelSize: 13 }
    ListView {  // rows scrolled out of a list aren't cut, but a row's text past its side is
        objectName: "rows"; x: 320; y: 10; width: 120; height: 50; clip: true
        model: 4
        delegate: Text {
            required property int index
            height: 20; font.pixelSize: 13
            text: index === 0 ? "a row far too long for its list" : "row " + index
        }
    }
}
"""


def layered(engine, over="Fires"):
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData((LAYERS % {"over": over}).encode(), QUrl())
    w = c.create()
    assert w is not None, c.errorString()
    w.show()
    return w


def test_two_texts_drawn_over_each_other_overlap_unless_a_card_hides_one(engine, qtbot):
    w = layered(engine, over="over the title")
    qtbot.waitExposed(w, timeout=WAIT)
    lines = [f["line"] for f in layout.faults(w)]
    assert "'Signal Fires' overlaps 'over the title'" in lines
    assert "'seen through' overlaps 'behind it'" in lines
    # the dialog's card hides the text under it; one text drawn twice shows once; a text in no
    # colour shows nothing; and the rows scrolled out of the list are hidden, not cut
    assert not any("under the dialog" in line or "Twice" in line or "unseen" in line
                   or "row 3" in line for line in lines)  # fmt: skip
    cut = [line for line in lines if "is cut off by rows" in line]
    assert cut == [cut[0]] and cut[0].startswith("'a row far too long for its list'")
    w.close()


def test_texts_apart_overlap_nothing(engine, qtbot):
    w = layered(engine, over="")
    qtbot.waitExposed(w, timeout=WAIT)
    lines = [f["line"] for f in layout.faults(w)]
    assert not any(line.startswith("'Signal Fires'") for line in lines)
    assert tree.one(w.contentItem(), "dialog").isVisible()
    w.close()


def test_overlapping_finds_each_pair_that_meets_by_more_than_the_slack():
    rects = [QRectF(0, 0, 50, 20), QRectF(100, 0, 50, 20), QRectF(45, 0, 30, 20),
             QRectF(49, 0, 10, 20), QRectF(0, 19, 50, 20)]  # fmt: skip
    # 0 and 2 meet by 5 px; 0 and 3, 1 px; 0 and 4, 1 px down; 2 and 3, 10 px
    assert layout.overlapping(rects, 2) == [(0, 2), (2, 3)]
    assert layout.overlapping(rects, 2, lambda i, j: (i, j) == (0, 2)) == [(2, 3)]
    assert layout.overlapping([], 2) == [] and layout.overlapping(rects[:1], 2) == []


def test_a_lists_row_let_go_of_but_not_yet_gone_isnt_an_overlap(engine, qtbot):
    """As a list is read again, a row it let go of can stay a moment where a new one is laid
    out; a list never lays two rows at one place, so their texts aren't judged against each
    other (X03's day headings, seen once)."""
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData(b"""
import QtQuick
Window {
    width: 300; height: 200
    ListView {
        objectName: "rows"; width: 300; height: 200
        model: ["Wednesday", "Tuesday"]
        delegate: Text { required property string modelData; height: 30; text: modelData }
    }
}
""", QUrl())  # fmt: skip
    w = c.create()
    w.show()
    qtbot.waitExposed(w, timeout=WAIT)
    rows = tree.one(w.contentItem(), "rows").property("contentItem").childItems()
    assert layout.faults(w) == []
    second = next(r for r in rows if r.property("text") == "Tuesday")
    second.setY(next(r for r in rows if r.property("text") == "Wednesday").y())
    assert layout.faults(w) == []
    second.setY(10)  # laid over it, not at its place: an overlap
    assert [f["line"] for f in layout.faults(w)] == ["'Wednesday' overlaps 'Tuesday'"]
    w.close()


SHAPES = """
import QtQuick
import QtQuick.Shapes
Window {
    width: 200; height: 300; color: "black"
    Rectangle {  // the sidebar: its playlists scroll above the root's card, the bar under both
        width: 100; height: 240; color: "#111318"
        Rectangle { objectName: "shelf"; y: 234; width: 100; height: 6; color: "#252a35" }
        Flickable {
            objectName: "sideScroll"; y: 10; width: 100; height: 150; clip: true
            contentHeight: 300
            layer.enabled: %(layer)s
            Repeater {
                model: 7
                Item {  // an icon (Icon.qml): a Shape, named by its Item
                    required property int index
                    property string name: "playlist"
                    x: 40; y: 10 + index * 40; width: 20; height: 20
                    Shape {
                        width: 20; height: 20
                        ShapePath { strokeColor: "white"; PathLine { x: 20; y: 20 } }
                    }
                }
            }
        }
        Rectangle { objectName: "rootCard"; x: 10; y: 170; width: 80; height: 60; color: "#1e222b" }
    }
    Rectangle { objectName: "nowPlayingBar"; y: 240; width: 200; height: 60; color: "#171a21" }
}
"""


def shapes_window(engine, layer):
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData((SHAPES % {"layer": "true" if layer else "false"}).encode(), QUrl())
    w = c.create()
    assert w is not None, c.errorString()
    w.show()
    return w


def test_icons_the_software_renderer_draws_past_their_clip_are_found_unless_a_layer_cuts_them(
    engine, qtbot
):
    """R18.3, #143: Qt Quick's software renderer (the tour's) clips no Shape, so the sidebar's
    playlist icons scrolled past its foot were drawn under the root's card and the now-playing
    bar at 150 %, the last showing between them, and no text check saw it. An icon that shows
    past its clip is found, saying what it is drawn over and what cuts it off; one wholly under a
    card drawn after it shows nowhere; a layer, which cuts what is drawn in it to its size, leaves
    none; another renderer clips them itself."""
    w = shapes_window(engine, layer=False)
    qtbot.waitExposed(w, timeout=WAIT)
    w.grabWindow()
    assert layout.software(w)  # offscreen
    lines = [f["line"] for f in layout.faults(w)]
    assert lines == [
        "the playlist icon is drawn past sideScroll's clip: bottom by 80 px, over shelf, "
        "cut off by rootCard",
    ]
    assert layout.faults(w, soft=False) == []
    w.close()
    w = shapes_window(engine, layer=True)
    qtbot.waitExposed(w, timeout=WAIT)
    assert layout.faults(w) == []
    w.close()


ACROSS = """
import QtQuick
Window {
    width: 400; height: 200
    Rectangle {  // a table's row whose columns after the pinned one scroll across (Across.qml),
        // in what clips the row (a list) and the columns laid out past it
        width: 300; height: 30; color: "#171a21"; clip: true
        Text { width: 100; text: "pinned title"; font.pixelSize: 13 }
        Item {
            objectName: "across"; x: 110; width: 190; height: 30; clip: true
            readonly property bool scrollsAcross: %(across)s
            Item {
                x: -140; width: 600; height: 30
                Text { x: 120; width: 120; text: "an album half scrolled out"; font.pixelSize: 13 }
                Text { x: 450; width: 120; text: "out of view at the right"; font.pixelSize: 13 }
                Rectangle {  // a chip wholly out of view, its own background its box
                    x: 480; y: 4; width: 90; height: 22; color: "#1e222b"
                    Text { text: "Untagged"; font.pixelSize: 13 }
                }
            }
        }
    }
    Rectangle {
        y: 60; width: 300; height: 30; color: "#171a21"
        Item {  // a cell clipped short down, which scrolling across doesn't excuse
            x: 110; width: 190; height: 8; clip: true
            readonly property bool scrollsAcross: true
            Text { x: 20; text: "cut short down"; font.pixelSize: 13 }
        }
    }
}
"""


def test_a_tables_columns_scrolled_across_are_hidden_not_cut_but_a_cut_down_still_is(engine, qtbot):
    """R18.3: a narrow table's columns scroll across, those out of view at its left and right
    hidden as a list hides its rows; what scrolling across clips short down is still cut off."""
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData((ACROSS % {"across": "true"}).encode(), QUrl())
    w = c.create()
    w.show()
    qtbot.waitExposed(w, timeout=WAIT)
    assert [f["text"] for f in layout.faults(w)] == ["cut short down"]
    w.close()
    c = QQmlComponent(engine)
    HELD.append(c)
    c.setData((ACROSS % {"across": "false"}).encode(), QUrl())
    w = c.create()
    w.show()
    qtbot.waitExposed(w, timeout=WAIT)
    # without it, the half shown is cut off, and the chip its clip hides wholly too (its own
    # background its box); a text wholly hidden by what it is drawn in is never judged
    assert [f["text"] for f in layout.faults(w)] == [
        "an album half scrolled out", "Untagged", "cut short down",
    ]  # fmt: skip
    w.close()


# A window with its popups open, run in a process of its own: a test never reaches a Popup from
# Python (testing.md), and this one's walk does, as the tour's does. A popup is drawn in the
# window's QQuickOverlay, a child of its content item, so the check walks into it: a menu too
# narrow for its item, a tooltip's text past its box, and a popup's own text cut off by its clip.
POPUPS = """
import os
import sys
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from musikata import layout

app = QGuiApplication([])
engine = QQmlApplicationEngine()
engine.loadData(b'''
import QtQuick
import QtQuick.Controls.Basic
Window {
    width: 400; height: 400; visible: true
    Rectangle { anchors.fill: parent; color: "#0e1014" }
    Menu {
        id: menu; width: 100
        MenuItem { text: "An item elided, as Basic's menu items are, however long" }
        MenuItem { contentItem: Text { text: "A menu item cut off by the menu"; color: "white" } }
    }
    ToolTip {
        id: tip; x: 200; y: 300; width: 60; visible: true
        contentItem: Text { text: "A tooltip past its box"; color: "white" }
    }
    Popup {
        id: box; x: 200; y: 100; width: 120; height: 60; visible: true
        background: Rectangle { color: "#171a21" }
        Item {
            width: 60; height: 20; clip: true
            Text { text: "A popup text its clip cuts"; color: "white" }
        }
    }
    // each open once its enter transition has ended (Popup.opened)
    property bool shown: menu.opened && tip.opened && box.opened
    Component.onCompleted: menu.popup(10, 10)
}
''')
window = engine.rootObjects()[0]

def check():
    if not window.property("shown"):
        QTimer.singleShot(10, check)
        return
    for fault in layout.faults(window):
        print(fault["line"])
    sys.stdout.flush()
    os._exit(0)  # not Python's teardown of the windows: not what is checked

QTimer.singleShot(0, check)
app.exec()
"""


@pytest.mark.slow
def test_text_cut_off_or_past_its_box_inside_an_open_popup_is_found():
    import locks

    done = locks.run(POPUPS)
    assert done is not None and done.returncode == 0, done and done.stderr
    lines = done.stdout.splitlines()
    assert any("'A menu item cut off by the menu' is cut off" in x for x in lines), lines
    assert any("'A tooltip past its box' runs past" in x for x in lines), lines
    assert any("'A popup text its clip cuts' is cut off" in x for x in lines), lines
    assert not any("elided" in x for x in lines), lines


def test_where_texts_are_is_each_visible_texts_rect_and_changes_as_one_moves(engine, qtbot):
    """What the tour compares from one look to the next, to take a screen once it holds still."""
    w = layered(engine, over="")
    qtbot.waitExposed(w, timeout=WAIT)
    before = layout.where_texts_are(w)
    title = next(t for t in before if t[0] == "Signal Fires")
    assert len(title) == 5 and all(isinstance(n, int) for n in title[1:]) and title[3] > 0
    assert layout.where_texts_are(w) == before  # nothing moved
    item = next(i for i in tree.walk(w.contentItem()) if i.property("text") == "Signal Fires")
    item.setX(item.x() + 7)
    after = layout.where_texts_are(w)
    moved = next(t for t in after if t[0] == "Signal Fires")
    assert after != before and moved[1] == title[1] + 7
    w.close()
