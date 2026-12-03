"""Whether the keyboard is the input in use (src/musikata/lastinput.py; R18.2, R6.9): a key, or one
a shortcut takes, makes it so; a mouse button or a touch makes it not; the rest of the events
change nothing and all go on as they came. One filter serves the whole app.

Why: a focus ring left round whatever was last clicked is noise to a mouse user, and a ring that
doesn't show after Tab leaves a keyboard user lost; MusiKata's own items ring only while the keys
are in use."""

import pytest
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWindow
from PySide6.QtQml import QQmlComponent, QQmlEngine

from musikata import lastinput
from musikata.lastinput import LastInput, activates, edits, keyboard_after, menu_key, star_for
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
    with qtbot.waitSignal(seen.keyboardChanged):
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
