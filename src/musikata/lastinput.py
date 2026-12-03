"""Whether the keyboard is the input in use (R18.2): MusiKata's own focusable items, its rows,
chips and buttons, ring their focus only while it is, so a click never leaves a ring behind and
Tab always shows where it went (Controls' own controls do the same with `visualFocus`; a text
field's focus is always shown, by its border).

One filter for the whole app (`installed`) watches each of its windows (`watch`: the main window, in
either of its modes, and the first start's) and sees their input before their items do: a key
pressed (or one an item takes before the window's shortcuts, offered as a ShortcutOverride) says the
keyboard is in use; a mouse button pressed or a touch begun says it isn't. QML reads `keyboard`
once, as `Theme.keyboard` (Main.qml, FirstRun.qml), and every ring binds it.

It watches the windows rather than the application object: a filter on the application is given
every event of every object, those sent to an object as it is being deleted among them, and
PySide, making the watched object's Python wrapper for the call, crashes on one (seen, as a view
was changed). A window outlives every event sent to it, and its input reaches it first.

It also keeps the item the focus last reached by Tab or Shift+Tab (`tabbed`, None once the focus
moves any other way: a click, the window made active again): the controls that rest
(musikata.resting) stay up for a focus the keyboard gave, never for one a click left behind
(#146).

Which keys do what to MusiKata's own items is decided here too, for QML to ask (`activates`, the
keys that press a button; `menu_key`, the keys that open a right-click menu; `star_for`, the star
an arrow key clicks in a row of stars, R18.2's "the arrow keys to set a rating"; `edits`, whether
what has the focus is a text box that edits, whose keys a window's shortcut leaves to it).

The filter's work is one comparison per event, the rest let through untouched."""

from __future__ import annotations

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal, Slot
from PySide6.QtGui import QKeyEvent
from PySide6.QtQuick import QQuickWindow

KEYS = frozenset({QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride})
POINTERS = frozenset(
    {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.TouchBegin,
     QEvent.Type.TabletPress}
)  # fmt: skip


SHIFT = int(Qt.KeyboardModifier.ShiftModifier.value)
KEYPAD = int(Qt.KeyboardModifier.KeypadModifier.value)
MENU_SEQUENCES = ("Menu", "Shift+F10")  # `menu_key`'s, as a window's shortcuts name them
PRESSES = frozenset({int(Qt.Key.Key_Space), int(Qt.Key.Key_Return), int(Qt.Key.Key_Enter)})
TABS = frozenset({int(Qt.Key.Key_Tab), int(Qt.Key.Key_Backtab)})


def activates(key: int, modifiers: int) -> bool:
    """Whether a key presses a button, ticks a box or chooses an option: Space, Return or Enter,
    alone (the keypad's Enter included); with Ctrl, Alt or Shift it is another key's."""
    return key in PRESSES and not (modifiers & ~KEYPAD)


def by_tab(key: int, modifiers: int) -> bool:
    """Whether a key press moves the focus as Tab does: Tab, or Shift+Tab (Backtab); with Ctrl,
    Alt or Meta it is another key's (Ctrl+Tab, Cmd+Tab)."""
    return key in TABS and not (modifiers & ~(SHIFT | KEYPAD))


def menu_key(key: int, modifiers: int) -> bool:
    """Whether a key opens the right-click menu of what has the focus: the Menu key, or Shift+F10,
    as on Windows and in GTK and KDE."""
    if key == int(Qt.Key.Key_Menu):
        return not (modifiers & ~KEYPAD)
    return key == int(Qt.Key.Key_F10) and (modifiers & ~KEYPAD) == SHIFT


def star_for(rating: int, key: int) -> int:
    """The star an arrow key clicks in a row of stars showing `rating` (0 to 5), so that the
    rating goes up or down one (ratings.new_rating: a click on the star shown clears it): → or ↑
    the next star, ← or ↓ the one before, or the one shown, to clear it from 1; 0 for none to
    click, at 5 going up, at none going down, or for another key."""
    up = key in (int(Qt.Key.Key_Right), int(Qt.Key.Key_Up))
    down = key in (int(Qt.Key.Key_Left), int(Qt.Key.Key_Down))
    if up:
        return rating + 1 if rating < 5 else 0
    if down:
        return max(1, rating - 1) if rating > 0 else 0
    return 0


def edits(item: QObject | None) -> bool:
    """Whether `item`, what has the focus, is a text box that can be typed into (a TextInput,
    TextField, TextEdit or TextArea, not read-only): its editing keys are its own. A box claims
    most of them from the window's shortcuts itself (Ctrl+Z, Backspace, Delete, the arrows), but
    not Ctrl+Backspace (⌘⌫), its deleting before the cursor: a window's shortcut on it asks this
    first (R10.2's clearing of a rating)."""
    if item is None or not item.inherits("QQuickTextInput") and not item.inherits("QQuickTextEdit"):
        return False
    return not item.property("readOnly")


def keyboard_after(keyboard: bool, event: QEvent.Type) -> bool:
    """Whether the keyboard is the input in use after an event of type `event`, it being
    `keyboard` before: a key makes it so, a press of a pointer makes it not, anything else leaves
    it as it was."""
    if event in KEYS:
        return True
    if event in POINTERS:
        return False
    return keyboard


class LastInput(QObject):
    """`keyboard`: whether the last input was a key (`keyboard_after`), for QML's rings; `tabbed`:
    the item the focus last reached by Tab (`by_tab`), or None."""

    keyboardChanged = Signal()
    tabbedChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._keyboard = False
        self._tabbing = False  # a Tab pressed, its focus not moved yet
        self._tabbed: QObject | None = None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind in KEYS or kind in POINTERS:
            keyboard = keyboard_after(self._keyboard, kind)
            if keyboard != self._keyboard:
                self._keyboard = keyboard
                self.keyboardChanged.emit()
        if kind == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            self._tabbing = by_tab(event.key(), event.modifiers().value)
        elif kind in POINTERS or kind == QEvent.Type.KeyRelease:
            self._tabbing = False
        return False  # only watched: every event goes on as it came

    def watch(self, window: QObject) -> None:
        """Watches `window`'s input from now on (until it goes), and where its focus goes."""
        window.installEventFilter(self)
        if isinstance(window, QQuickWindow):
            window.activeFocusItemChanged.connect(self._focus_moved)

    @Slot()
    def _focus_moved(self) -> None:
        """A window's focus moved: by the Tab just pressed, or some other way."""
        window = self.sender()
        item = window.activeFocusItem() if isinstance(window, QQuickWindow) else None
        self._set_tabbed(item if self._tabbing else None)
        self._tabbing = False

    def _set_tabbed(self, item: QObject | None) -> None:
        if item is self._tabbed:
            return
        if self._tabbed is not None:
            self._tabbed.destroyed.disconnect(self._gone)
        self._tabbed = item
        if item is not None:
            item.destroyed.connect(self._gone)
        self.tabbedChanged.emit()

    @Slot()
    def _gone(self) -> None:
        """The item tabbed to deleted: none, so nothing reads it after."""
        self._tabbed = None
        self.tabbedChanged.emit()

    @Slot(int, int, result=bool)
    def activates(self, key: int, modifiers: int) -> bool:
        """QML's `activates`."""
        return activates(key, modifiers)

    @Slot(int, int, result=bool)
    def menuKey(self, key: int, modifiers: int) -> bool:  # noqa: N802
        """QML's `menu_key`."""
        return menu_key(key, modifiers)

    @Slot(int, int, result=int)
    def starFor(self, rating: int, key: int) -> int:  # noqa: N802
        """QML's `star_for`."""
        return star_for(rating, key)

    @Slot(QObject, result=bool)
    def edits(self, item: QObject | None) -> bool:
        """QML's `edits`."""
        return edits(item)

    def _get_keyboard(self) -> bool:
        return self._keyboard

    keyboard = QtProperty(bool, _get_keyboard, notify=keyboardChanged)
    tabbed = QtProperty(QObject, lambda self: self._tabbed, notify=tabbedChanged)
    menuSequences = QtProperty(list, lambda self: list(MENU_SEQUENCES), constant=True)


def installed(app: QCoreApplication | None = None) -> LastInput:
    """The app's one LastInput, made the first time it is asked for and kept by `app` (the running
    one by default) for as long as it runs; it watches the windows given to `watch`."""
    app = app if app is not None else QCoreApplication.instance()
    assert app is not None, "no application yet"
    found = app.findChild(LastInput, "lastInput")
    if isinstance(found, LastInput):
        return found
    made = LastInput(app)
    made.setObjectName("lastInput")
    return made
