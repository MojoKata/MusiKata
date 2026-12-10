"""Whether the keyboard is the input in use (src/musikata/lastinput.py; R18.2, R6.9): a key, or one
a shortcut takes, makes it so; a mouse button or a touch makes it not; the rest of the events
change nothing and all go on as they came. One filter serves the whole app; it also keeps the item
the focus last reached by Tab, which a click or the window made active again lets go.

Why: a focus ring left round whatever was last clicked is noise to a mouse user, and a ring that
doesn't show after Tab leaves a keyboard user lost; MusiKata's own items ring only while the keys
are in use. The controls that rest stay up for a focus Tab gave, never one a click left behind
(#146)."""

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent, QWindow
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import lastinput
from musikata.lastinput import (
    LastInput,
    activates,
    by_tab,
    edits,
    keyboard_after,
    menu_key,
    star_for,
)
from musikata.ratings import new_rating

T = QEvent.Type


@pytest.mark.parametrize(
    ("before", "event", "after"),
    [
        (False, T.KeyPress, True),
        (False, T.ShortcutOverride, True),  # a key a shortcut takes (Space, Ctrl+→)
        (True, T.MouseButtonPress, False),
        (True, T.MouseButtonDblClick, False),
        (True, T.TouchBegin, False),
        (True, T.TabletPress, False),
        (True, T.KeyRelease, True),  # neither: as it was
        (False, T.MouseMove, False),
        (True, T.Wheel, True),
        (True, T.Paint, True),
    ],
)
def test_a_key_makes_the_keyboard_the_input_and_a_press_of_a_pointer_doesnt(before, event, after):
    assert keyboard_after(before, event) is after


def key(kind=T.KeyPress):
    return QKeyEvent(kind, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)


def press():
    return QMouseEvent(
        T.MouseButtonPress, QPointF(1, 1), QPointF(1, 1), Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip


def test_the_filter_says_when_the_input_changes_and_lets_every_event_through(qtbot):
    seen = LastInput()
    changes = []
    seen.keyboardChanged.connect(lambda: changes.append(seen.property("keyboard")))
    watched = QObject()
    assert seen.property("keyboard") is False
    assert seen.eventFilter(watched, key()) is False
    assert seen.eventFilter(watched, key()) is False  # still the keyboard: no change said
    assert seen.eventFilter(watched, QEvent(T.Paint)) is False
    assert seen.eventFilter(watched, press()) is False
    assert changes == [True, False]


def test_one_filter_serves_the_whole_app_and_hears_its_windows_keys_and_clicks(qapp, qtbot):
    seen = lastinput.installed(qapp)
    assert lastinput.installed() is seen and seen.parent() is qapp
    target = QWindow()
    seen.watch(target)
    qapp.sendEvent(target, press())
    assert seen.property("keyboard") is False
    with qtbot.waitSignal(seen.keyboardChanged, timeout=WAIT):
        qapp.sendEvent(target, key())
    assert seen.property("keyboard") is True
    qapp.sendEvent(target, press())
    assert seen.property("keyboard") is False


K, M = Qt.Key, Qt.KeyboardModifier


@pytest.mark.parametrize(
    ("key", "modifiers", "presses", "menu"),
    [
        (K.Key_Space, M.NoModifier, True, False),
        (K.Key_Return, M.NoModifier, True, False),
        (K.Key_Enter, M.KeypadModifier, True, False),  # the keypad's
        (K.Key_Space, M.ControlModifier, False, False),  # another key's
        (K.Key_Return, M.ShiftModifier, False, False),
        (K.Key_A, M.NoModifier, False, False),
        (K.Key_Menu, M.NoModifier, False, True),
        (K.Key_F10, M.ShiftModifier, False, True),
        (K.Key_F10, M.NoModifier, False, False),
        (K.Key_F10, M.ShiftModifier | M.ControlModifier, False, False),
        (K.Key_Menu, M.AltModifier, False, False),
    ],
)
def test_the_keys_that_press_a_button_and_open_a_right_click_menu(key, modifiers, presses, menu):
    k, m = int(key.value), int(modifiers.value)
    assert activates(k, m) is presses and menu_key(k, m) is menu
    seen = LastInput()
    assert seen.activates(k, m) is presses and seen.menuKey(k, m) is menu


@pytest.mark.parametrize(
    ("rating", "key", "star"),
    [
        (3, K.Key_Right, 4),
        (3, K.Key_Up, 4),
        (5, K.Key_Right, 0),
        (0, K.Key_Right, 1),
        (3, K.Key_Left, 2),
        (3, K.Key_Down, 2),
        (1, K.Key_Left, 1),
        (0, K.Key_Left, 0),
        (3, K.Key_A, 0),
    ],
)
def test_an_arrow_key_clicks_the_star_that_moves_the_rating_one(rating, key, star):
    """R18.2: the arrow keys set a rating; the star clicked goes through ratings.new_rating, so
    the one shown, clicked from 1, clears it."""
    assert star_for(rating, int(key.value)) == star == LastInput().starFor(rating, int(key.value))
    if star:
        assert new_rating(star, rating) == (rating + 1 if key in (K.Key_Right, K.Key_Up)
                                           else rating - 1)  # fmt: skip


BOXES = b"""
import QtQuick
import QtQuick.Controls.Basic
Item {
    TextInput { objectName: "input" }
    TextField { objectName: "field" }
    TextArea { objectName: "area" }
    TextEdit { objectName: "shown"; readOnly: true }
    TextField { objectName: "fixed"; readOnly: true }
    Text { objectName: "label" }
    Rectangle { objectName: "row" }
}
"""


def test_a_text_box_that_edits_is_told_apart_from_a_read_only_one_and_the_rest(qapp):
    """R10.2, R6.9: Ctrl+Backspace (⌘⌫) clears the selection's rating unless a text box that can
    be typed into has the focus, its deleting before the cursor its own."""
    engine = QQmlEngine()
    c = QQmlComponent(engine)
    c.setData(BOXES, QUrl())
    top = c.create()
    assert top is not None, c.errorString()
    found = {o.objectName(): o for o in top.findChildren(QObject) if o.objectName()}
    seen = LastInput()
    for name, typed in (("input", True), ("field", True), ("area", True), ("shown", False),
                        ("fixed", False), ("label", False), ("row", False)):  # fmt: skip
        assert edits(found[name]) is typed and seen.edits(found[name]) is typed, name
    assert edits(None) is False and edits(top) is False
    top.deleteLater()
    engine.deleteLater()


@pytest.mark.parametrize(
    ("key", "modifiers", "tabs"),
    [
        (K.Key_Tab, M.NoModifier, True),
        (K.Key_Backtab, M.ShiftModifier, True),  # Shift+Tab
        (K.Key_Tab, M.ShiftModifier, True),
        (K.Key_Tab, M.ControlModifier, False),  # Ctrl+Tab: another key's
        (K.Key_Tab, M.AltModifier, False),
        (K.Key_Tab, M.MetaModifier, False),
        (K.Key_Space, M.NoModifier, False),
        (K.Key_Right, M.NoModifier, False),
    ],
)
def test_tab_and_shift_tab_move_the_focus_and_tab_with_ctrl_alt_or_meta_doesnt(
    key, modifiers, tabs
):
    assert by_tab(int(key), int(modifiers.value)) is tabs


TABBED = b"""
import QtQuick
Window {
    width: 200; height: 60
    Row {
        Rectangle { objectName: "a"; width: 50; height: 50; activeFocusOnTab: true; focus: true }
        Rectangle {
            objectName: "b"; width: 50; height: 50; activeFocusOnTab: true
            TapHandler { onTapped: parent.forceActiveFocus() }  // as a slider takes it on a click
        }
    }
}
"""


def test_the_item_tab_gave_the_focus_is_kept_until_a_click_or_coming_back_moves_it(qapp, qtbot):
    engine = QQmlEngine()
    c = QQmlComponent(engine)
    c.setData(TABBED, QUrl())
    window = c.create()
    assert window is not None, c.errorString()
    found = {o.objectName(): o for o in window.findChildren(QObject) if o.objectName()}
    seen = LastInput()
    seen.watch(window)
    window.show()
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    assert seen.property("tabbed") is None  # focused as it loaded
    QTest.keyClick(window, Qt.Key.Key_Tab)
    assert window.activeFocusItem() is found["b"] and seen.property("tabbed") is found["b"]
    QTest.keyClick(window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)  # back
    assert seen.property("tabbed") is found["a"]
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), QPoint(75, 25))
    assert window.activeFocusItem() is found["b"] and seen.property("tabbed") is None  # a click's
    QTest.keyClick(window, Qt.Key.Key_Tab)
    assert seen.property("tabbed") is found["a"]
    other = QWindow()
    other.resize(50, 50)
    other.show()
    other.requestActivate()  # another window active: the focus gone from it
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is other, timeout=WAIT)
    assert seen.property("tabbed") is None
    window.requestActivate()  # back: its focus back, but not by Tab
    qtbot.waitUntil(lambda: window.activeFocusItem() is found["a"], timeout=WAIT)
    assert seen.property("tabbed") is None
    QTest.keyClick(window, Qt.Key.Key_Tab)
    gone = found["b"]
    assert seen.property("tabbed") is gone
    gone.deleteLater()  # the item tabbed to deleted: none
    qtbot.waitUntil(lambda: seen.property("tabbed") is None, timeout=WAIT)
    other.close()
    window.close()
    window.deleteLater()
    engine.deleteLater()
