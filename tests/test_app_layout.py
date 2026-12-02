"""The layout check (src/musikata/layout.py; A1.6, R18.3): a text past the card or control it sits
in is found, one inside isn't, and a clip above the card doesn't excuse it (a card scrolled out of
view is still judged); a text its card, its cell or itself clips is cut off, while a list scrolling
it out of sight isn't, but one that only scrolls down cuts what runs past its side; two texts drawn
over each other overlap, unless an opaque card drawn later hides one, or they are one text drawn
twice, or one is drawn in no colour. The tests walk the tree with tests/tree.py."""

import pytest
import tree
from PySide6.QtCore import QRectF, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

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
    qtbot.waitExposed(w)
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
    qtbot.waitExposed(w)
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
    qtbot.waitExposed(w)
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
    qtbot.waitExposed(w)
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
    qtbot.waitExposed(w)
    rows = tree.one(w.contentItem(), "rows").property("contentItem").childItems()
    assert layout.faults(w) == []
    second = next(r for r in rows if r.property("text") == "Tuesday")
    second.setY(next(r for r in rows if r.property("text") == "Wednesday").y())
    assert layout.faults(w) == []
    second.setY(10)  # laid over it, not at its place: an overlap
    assert [f["line"] for f in layout.faults(w)] == ["'Wednesday' overlaps 'Tuesday'"]
    w.close()
