"""The tests' walk over a window's items (tests/tree.py): it finds the items under the window's
content, the shown one when several share a name, and never enters the overlay a popup is drawn in;
and no item it meets is one PySide takes for another type.

Why: a test that reaches a popup's items from Python makes a later test crash about half the time
(testing.md, "What tier 1 covers"), and slice 9.5's own walker reached one without meaning to.
Every test file's walker is tree.walk, so this is where that hazard is kept out. An inline
component named as a type PySide knows crashed the walk (`test_no_inline_component_...`). Nor is a
property named as a signal handler is (`onTint`), whose value QML can drop without a word (#148)."""

import os
import re
import subprocess
import sys

import pytest
import tree
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from waits import WAIT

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
    qtbot.waitExposed(w, timeout=WAIT)
    qtbot.waitUntil(lambda: w.property("popupOpen") is True, timeout=WAIT)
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


def test_a_popups_items_are_read_from_their_qml_source_each_to_the_next_item():
    text = (
        'Menu {\n    MenuItem { objectName: "play"; onTriggered: menu.play() }\n'
        '    MenuItem {\n        objectName: "addTo-" + name\n        text: name\n    }\n}\n'
    )
    play = tree.qml_item(text, "play")
    assert play.startswith('objectName: "play"; onTriggered: menu.play() }') and "name" not in play
    built = tree.qml_item(text, "addTo-")
    assert built.startswith('objectName: "addTo-" + name') and "text: name" in built
    with pytest.raises(ValueError):
        tree.qml_item(text, "pla")  # a whole name, or the literal start of one built
    assert 'objectName: "moreMenu"' in tree.qml("ViewHeader.qml")


# PySide gives a QML item to Python (tree.walk's childItems, layout.faults, the tour's walk) as the
# type of the first class up its meta-object chain that Shiboken has a converter for, passing by
# QML's own (`AlbumRow_QMLTYPE_12`, QQmlPrivate's). An inline component's class is its bare name:
# `component Action: Rectangle` is `Action`. Shiboken's converters are named after every class
# and enum it has made, an enum also by its bare name, and it makes a module's classes as they
# are first asked for. Once QtGui had made QInputMethod (the About tests' engine, deleted, sent the
# window's filter a child's removal), SelectionBar's `Action` was taken for the enum
# QInputMethod.Action, Shiboken read an object type's data past the end of that enum's type and
# jumped there: tier 1 segfaulted in Folders' tree walk (CI, slice 11.7, 2 runs of 2). So no inline
# component is named as anything Shiboken can convert, with every class of every PySide module
# MusiKata and its tests import made, which is what a long run comes to.
CONVERTERS = """
import importlib, sys
from shiboken6 import Shiboken
for name in sys.argv[1:]:
    module = importlib.import_module("PySide6." + name)
    for attr in dir(module):
        getattr(module, attr)  # made as it is asked for, its enums with it
Shiboken.dumpConverters()  # every converter's names, to stderr
"""
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def _sources(*folders):
    for folder in folders:
        for at, _dirs, files in os.walk(os.path.join(ROOT, folder)):
            yield from (os.path.join(at, f) for f in files if f.endswith((".py", ".qml")))


@pytest.mark.slow
def test_no_inline_component_is_named_as_a_type_pyside_converts():
    modules, components = set(), {}
    for path in _sources("src", "tests"):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if path.endswith(".py"):
            modules |= set(re.findall(r"\bPySide6\.(Qt\w+)", text))
        else:
            for name in re.findall(r"^\s*component\s+(\w+)\s*:", text, re.MULTILINE):
                components.setdefault(name, os.path.basename(path))
    assert {"QtCore", "QtGui", "QtQuick"} <= modules and len(components) > 10
    done = subprocess.run([sys.executable, "-c", CONVERTERS, *sorted(modules)],
                          env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr
    converted = set(re.findall(r'"([^"]+)"', done.stderr))
    assert "QInputMethod::Action" in converted and "Action" in converted
    assert {n: f for n, f in components.items() if n in converted} == {}


def test_no_qml_property_is_named_as_a_signal_handler():
    """coding.md, QML: `property color onTint: Theme.accentHi` beside a property `tint` was never
    given its value, and the mini player's pin drew black (#148)."""
    found = {}
    for path in _sources("src"):
        if path.endswith(".qml"):
            with open(path, encoding="utf-8") as f:
                for name in re.findall(r"\bproperty\s+[\w<>.]+\s+(on[A-Z]\w*)", f.read()):
                    found.setdefault(os.path.basename(path), []).append(name)
    assert found == {}
