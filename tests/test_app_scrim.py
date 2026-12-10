"""What the pointer does over a dialog stays there (R6.12.2, #163): PointerStop.qml, and Scrim.qml
made of it, in a window of their own over rows that would take a click, a double click, any button,
the wheel and the pointer passing over; the dialog's own controls on the scrim still taking theirs.
Every dialog dims the window with that one scrim, and Now Playing and Up next stop the pointer
with PointerStop.

Why: a press that a dialog's control lets go on (a TapHandler's) reached the TapHandlers under the
Equalizer's scrim, a MouseArea, and a double click on its preset picker played the song row behind
it (#163). The scrims of TapHandler alone stopped nothing at all."""

import os
import re

import pytest
import tree
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from waits import WAIT

LEFT, RIGHT, MIDDLE = (
    Qt.MouseButton.LeftButton,
    Qt.MouseButton.RightButton,
    Qt.MouseButton.MiddleButton,
)
NONE = Qt.KeyboardModifier(0)

SCENE = """
import QtQuick
import QtQuick.Controls.Basic
import "."
Window {
    id: w
    width: 400; height: 400
    property bool open: true
    // what reached the rows behind, and what the dialog's own controls and the scrim took
    property var behind: []
    property var took: []
    property int besides: 0
    ListView {
        objectName: "rows"
        anchors.fill: parent
        model: 40
        delegate: Rectangle {
            width: 400; height: 30
            HoverHandler { onHoveredChanged: if (hovered) w.behind.push("hover") }
            TapHandler {
                onPressedChanged: if (pressed) w.behind.push("press")
                onDoubleTapped: w.behind.push("double")
            }
            TapHandler {
                acceptedButtons: Qt.RightButton | Qt.MiddleButton
                onTapped: w.behind.push("other button")
            }
        }
    }
    Scrim {
        visible: w.open
        card: card
        onBeside: w.besides++
    }
    Rectangle {  // the dialog, its controls as the Equalizer's are made
        id: card
        visible: w.open
        x: 50; y: 50; width: 300; height: 200
        TapHandler { }  // a click on it stays in it, as the cards say
        Rectangle {
            objectName: "picker"
            x: 10; y: 10; width: 120; height: 30
            TapHandler {
                onTapped: w.took.push("picker")
                onDoubleTapped: w.took.push("picker twice")
            }
        }
        MouseArea {
            objectName: "graph"
            x: 150; y: 10; width: 140; height: 80
            onClicked: w.took.push("graph")
            onDoubleClicked: w.took.push("graph twice")
        }
        Rectangle {
            objectName: "handle"
            x: 10; y: 60; width: 120; height: 30
            DragHandler { target: null; onActiveChanged: if (!active) w.took.push("dragged") }
        }
        ListView {
            objectName: "list"
            x: 10; y: 100; width: 280; height: 90
            clip: true
            model: 40
            delegate: Item { width: 280; height: 20 }
        }
    }
}
"""


@pytest.fixture
def scene(qapp, qtbot):
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(SCENE.encode(), QUrl.fromLocalFile(os.path.join(tree.QML, "ScrimTest.qml")))
    w = component.create()
    assert w is not None, component.errorString()
    w.show()
    qtbot.waitExposed(w, timeout=WAIT)
    yield w
    w.close()
    w.deleteLater()
    engine.deleteLater()


def item(w, name):
    found = w.findChild(QQuickItem, name)
    assert found is not None, name
    return found


def at(w, name, x=None, y=None):
    it = item(w, name)
    return it.mapToScene(QPointF(it.width() / 2 if x is None else x,
                                 it.height() / 2 if y is None else y)).toPoint()  # fmt: skip


def listed(w, name):
    value = w.property(name)
    return list(value.toVariant() if hasattr(value, "toVariant") else value)


def wheel(w, at):
    p = QPointF(at)
    event = QWheelEvent(p, w.mapToGlobal(p), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                        NONE, Qt.ScrollPhase.NoScrollPhase, False)  # fmt: skip
    QGuiApplication.sendEvent(w, event)


BESIDE = QPoint(20, 380)


@pytest.mark.slow
def test_a_click_a_double_click_or_another_button_on_a_dialog_or_beside_it_reaches_nothing_behind(
    scene, qtbot
):
    """The bug (#163): the picker's TapHandler let its press go on, past the scrim, to the rows."""
    for place in (at(scene, "picker"), at(scene, "graph"), BESIDE):
        QTest.mouseClick(scene, LEFT, NONE, place)
        QTest.mouseDClick(scene, LEFT, NONE, place)
        QTest.mouseClick(scene, RIGHT, NONE, place)
        QTest.mouseClick(scene, MIDDLE, NONE, place)
    qtbot.wait(300)  # nothing is to happen behind: a short wait, then a look
    assert listed(scene, "behind") == []


@pytest.mark.slow
def test_the_wheel_and_the_pointer_passing_over_reach_nothing_behind(scene, qtbot):
    rows = item(scene, "rows")
    QTest.mouseMove(scene, BESIDE)
    QTest.mouseMove(scene, at(scene, "picker"))
    for place in (BESIDE, at(scene, "picker"), at(scene, "graph")):
        wheel(scene, place)
    qtbot.wait(300)
    assert listed(scene, "behind") == [] and rows.property("contentY") == 0


@pytest.mark.slow
def test_the_dialogs_own_taps_double_clicks_drags_and_lists_still_take_the_pointer(scene, qtbot):
    QTest.mouseClick(scene, LEFT, NONE, at(scene, "picker"))
    QTest.mouseDClick(scene, LEFT, NONE, at(scene, "picker"))
    QTest.mouseDClick(scene, LEFT, NONE, at(scene, "graph"))
    start = at(scene, "handle", 10)
    QTest.mousePress(scene, LEFT, NONE, start)
    for step in range(1, 9):
        QTest.mouseMove(scene, start + QPoint(step * 10, 0))
    QTest.mouseRelease(scene, LEFT, NONE, start + QPoint(80, 0))
    qtbot.waitUntil(lambda: "dragged" in listed(scene, "took"), timeout=WAIT)
    took = listed(scene, "took")
    assert took.count("picker") == 3 and "picker twice" in took
    assert "graph" in took and "graph twice" in took
    wheel(scene, at(scene, "list"))
    qtbot.waitUntil(lambda: item(scene, "list").property("contentY") > 0, timeout=WAIT)
    assert listed(scene, "behind") == []


@pytest.mark.slow
def test_a_click_beside_the_dialog_is_beside_and_one_on_it_is_not(scene, qtbot):
    """For the dialogs a click beside closes (Settings, About, Keyboard shortcuts)."""
    QTest.mouseClick(scene, LEFT, NONE, at(scene, "picker"))
    QTest.mouseClick(scene, LEFT, NONE, at(scene, "graph"))
    QTest.mouseClick(scene, LEFT, NONE, at(scene, "list"))
    qtbot.wait(300)
    assert scene.property("besides") == 0
    QTest.mouseClick(scene, LEFT, NONE, BESIDE)
    qtbot.waitUntil(lambda: scene.property("besides") == 1, timeout=WAIT)


@pytest.mark.slow
def test_with_the_dialog_closed_the_rows_take_the_pointer_again(scene, qtbot):
    scene.setProperty("open", False)
    QTest.mouseDClick(scene, LEFT, NONE, BESIDE)
    qtbot.waitUntil(lambda: "double" in listed(scene, "behind"), timeout=WAIT)


def qml(name):
    with open(os.path.join(tree.QML, name)) as f:
        return f.read()


def test_every_dialog_dims_the_window_with_the_one_scrim():
    """A scrim of its own, a TapHandler or a MouseArea, is how #163 came: each misses a press."""
    files = sorted(n for n in os.listdir(tree.QML) if n.endswith(".qml"))
    own = [n for n in files if n != "Scrim.qml" and "Theme.scrim" in qml(n)]
    assert own == []
    users = [n for n in files if re.search(r"^\s*Scrim \{", qml(n), re.M)]
    assert len(users) >= 22 and "EqualizerPanel.qml" in users and "SettingsDialog.qml" in users


def test_now_playing_and_up_next_stop_the_pointer_over_the_view_behind():
    for name in ("NowPlayingView.qml", "UpNext.qml"):
        assert re.search(r"^    PointerStop \{", qml(name), re.M), name
