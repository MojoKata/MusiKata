"""The tests' walk over a window's items (tests/tree.py): it finds the items under the window's
content, the shown one when several share a name, and never enters the overlay a popup is drawn in.

Why: a test that reaches a popup's items from Python makes a later test crash about half the time
(testing.md, "What tier 1 covers"), and slice 9.5's own walker reached one without meaning to.
Every test file's walker is tree.walk, so this is where that hazard is kept out."""

import pytest
import tree
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

QML = """
import QtQuick
import QtQuick.Controls.Basic
Window {
    width: 300; height: 200
    readonly property bool popupOpen: pop.opened
    Item {
        objectName: "outer"
        Rectangle { objectName: "twice"; visible: false }
        Rectangle { objectName: "twice"; width: 10; height: 10 }
        Rectangle { objectName: "hidden"; visible: false }
    }
    Popup {
        id: pop
        width: 100; height: 50
        contentItem: Rectangle { objectName: "inPopup" }
    }
    Component.onCompleted: pop.open()
}
"""


@pytest.fixture
def window(qapp, qtbot):
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(QML.encode(), QUrl())
    w = component.create()
    assert isinstance(w, QQuickWindow), component.errorString()
    w.show()
    qtbot.waitExposed(w)
    qtbot.waitUntil(lambda: w.property("popupOpen") is True, timeout=10_000)
    yield w
    w.close()
    engine.deleteLater()


def test_the_walk_finds_items_by_name_the_shown_one_first_and_never_enters_the_overlay(window):
    content = window.contentItem()
    assert [i.objectName() for i in tree.walk(content)][:4] == ["", "outer", "twice", "twice"]
    assert len(tree.named(content, "twice")) == 2
    assert len(tree.named(content, "twice", visible=True)) == 1
    assert tree.one(content, "twice").isVisible()
    assert tree.one(content, "hidden").objectName() == "hidden"  # none shown: the one there is
    assert tree.named(content, "hidden", visible=True) == []
    # the popup is open, in the overlay under the content item, and the walk passes it by
    assert any(c.inherits("QQuickOverlay") for c in content.childItems())
    assert not any(i.inherits("QQuickOverlay") for i in tree.walk(content))
    assert tree.named(content, "inPopup") == []
    with pytest.raises(AssertionError):
        tree.one(content, "inPopup")
