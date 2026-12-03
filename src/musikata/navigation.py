"""Back and Forward, as in a browser (R6.11): the window's one history of the places opened in it,
kept while MusiKata runs and never saved, its last MOST steps.

A step is a place (`Place`): a view of the sidebar or a playlist, an album's, artist's or genre's
page, the folder open in Folders, the search filtering it, and whether Now Playing is open over it.
Each place shown is a step (`History.arrive`), but for one that is the step shown already (a sort,
a mode, the same view asked for again). A search is one step however many letters it takes: its
first change of the text adds the step and the rest change that step in place while the user is
still typing it (`typing`: the search box kept the focus since), and emptied again it is gone, the
place before it shown once more. Closing Now Playing goes back a step, to the place it was opened
over. A place opened after going back drops the steps after it.

Each step keeps how its place was left (`Kept`): the view's scroll and current row, which QML
tells as the view is left (`Navigation.saving`, `keep`), and its lists' selections, which their
models give (`Library.kept_selection`). Going back or forward shows the place again
(`Library.go_to`, Now Playing opened or closed), its selections given back and its scroll and
current row taken by the view once its rows have come (`restoring`, `take`; KeepPlace.qml).

Its inputs (`Navigation`): the mouse's Back and Forward buttons and, on macOS, the trackpad's swipe,
seen by a filter on the window before its items (`watch`); Alt+Left / Alt+Right, with Cmd+[ /
Cmd+] on macOS (Qt's Ctrl+[ there), Main.qml's shortcuts, left to a text box that has the focus;
and the keyboard's own Back and Forward keys (OWN_KEYS), which a text box has no use for.
None acts while a dialog is open over the window or in the mini player (Main.qml's `modal`).
Everything but the bridge is plain data and plain functions."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QEvent, QObject, Qt, Signal, Slot
from PySide6.QtGui import QMouseEvent, QNativeGestureEvent

MOST = 50  # the steps kept (R6.11)

# A trackpad's swipe as Qt gives it on macOS (Cocoa's swipeWithEvent:, a SwipeNativeGesture): its
# angle, 180 a swipe to the left (Cocoa's deltaX of 1, which a browser takes as Back), 0 to the
# right
SWIPE_BACK, SWIPE_FORWARD = 180.0, 0.0


@dataclass(frozen=True)
class Place:
    """Where the window is: the view open (Library's `view`), its page's id (an album's or
    artist's, a genre's name, a playlist's; -1 for a view), its search, the folder open when it is
    Folders, whether Now Playing is open over it, and the way back of its page (Library's trail of
    where the page was opened from)."""

    view: str
    page: int | str = -1
    search: str = ""
    folder: str = ""
    now: bool = False
    trail: tuple[tuple[str, int | str, str], ...] = ()

    def but_search(self, other: Place) -> bool:
        """Whether `other` is this place with another search, and nothing else changed."""
        return self.search != other.search and replace(self, search=other.search) == other


@dataclass(frozen=True)
class Kept:
    """How a place was left: the view's scroll from its top and its current row (-1 for none),
    and its lists' selections, each as its model kept it."""

    scroll: float = 0.0
    current: int = -1
    selection: tuple[Any, ...] = ()


@dataclass
class Step:
    """A step of the history: its place, and how it was last left."""

    place: Place
    kept: Kept = field(default_factory=Kept)


class History:
    """The steps, the one shown (`at`), at most `most` of them."""

    def __init__(self, first: Place, most: int = MOST) -> None:
        self.steps = [Step(first)]
        self.at = 0
        self.most = most

    @property
    def current(self) -> Step:
        return self.steps[self.at]

    def can_back(self) -> bool:
        return self.at > 0

    def can_forward(self) -> bool:
        return self.at < len(self.steps) - 1

    def visit(self, place: Place) -> bool:
        """`place` opened: a step after the one shown, the steps after that dropped, the oldest
        dropped past `most`. False, and nothing changed, when it is the place shown already."""
        if place == self.current.place:
            return False
        del self.steps[self.at + 1 :]
        self.steps.append(Step(place))
        if len(self.steps) > self.most:
            del self.steps[: len(self.steps) - self.most]
        self.at = len(self.steps) - 1
        return True

    def arrive(self, place: Place, typing: bool = False) -> bool:
        """`place` shown, by whatever opened it. The place shown already changes nothing; Now
        Playing closed over the place before it goes back a step to it; another search of the
        place shown is a step of its own, or, while `typing` (the user typing on in the search
        box), the step shown changed in place (`retype`); any other place is a step (`visit`).
        Returns whether the step shown is now a search the user is typing on."""
        shown = self.current.place
        if place == shown:
            return typing
        closed = shown.now and not place.now
        if closed and self.can_back() and self.steps[self.at - 1].place == place:
            self.at -= 1
            return False
        if shown.but_search(place):
            if typing:
                return self.retype(place)
            self.visit(place)
            return True
        self.visit(place)
        return False

    def retype(self, place: Place) -> bool:
        """The search shown typed on: its step changed in place, the steps after it dropped. Typed
        back to the step before it (emptied, as a rule), the step is gone and that one shown, and
        what is typed next is another search: False."""
        del self.steps[self.at + 1 :]
        if self.can_back() and self.steps[self.at - 1].place == place:
            del self.steps[self.at]
            self.at -= 1
            return False
        self.steps[self.at] = Step(place, self.current.kept)
        return True

    def keep(self, kept: Kept) -> None:
        """How the place shown is being left."""
        self.current.kept = kept

    def settle(self, place: Place) -> None:
        """The step shown is `place` after all: a page gone back to that is no longer there opens
        the view it belonged to instead."""
        self.current.place = place

    def back(self) -> Step | None:
        """The step before, now shown; None at the first."""
        if not self.can_back():
            return None
        self.at -= 1
        return self.current

    def forward(self) -> Step | None:
        """The step after, now shown; None at the last."""
        if not self.can_forward():
            return None
        self.at += 1
        return self.current


def keys(mac: bool) -> tuple[list[str], list[str]]:
    """Back's and Forward's keys as a Shortcut names them: Alt+Left and Alt+Right, and on macOS
    Cmd+[ and Cmd+] too (Qt's Ctrl is Cmd there)."""
    if mac:
        return ["Alt+Left", "Ctrl+["], ["Alt+Right", "Ctrl+]"]
    return ["Alt+Left"], ["Alt+Right"]


# the keyboard's own Back and Forward keys (Qt's Key_Back and Key_Forward), which some Linux setups
# send for the mouse's side buttons: no text box gives them a meaning, so they act in one too
OWN_KEYS = ("Back", "Forward")


def button_step(button: int) -> int:
    """-1 for the mouse's Back button, 1 for its Forward button, 0 for any other."""
    if button == int(Qt.MouseButton.BackButton.value):
        return -1
    if button == int(Qt.MouseButton.ForwardButton.value):
        return 1
    return 0


def swipe_step(angle: float) -> int:
    """-1 for a trackpad's swipe that goes back (SWIPE_BACK), 1 for one forward, 0 for an up or
    down one."""
    if angle == SWIPE_BACK:
        return -1
    if angle == SWIPE_FORWARD:
        return 1
    return 0


BUTTON_EVENTS = frozenset(
    {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
     QEvent.Type.MouseButtonDblClick}
)  # fmt: skip


class Navigation(QObject):
    """The window's history as QML and the window's input see it: `back` and `forward`, the keys,
    the mouse's buttons and the swipe, and the view's scroll and current row told and taken back.
    `library` is the Library bridge, `now` Now Playing's."""

    saving = Signal()  # the view open is being left: it says how (`keep`)
    restoring = Signal()  # a step gone back or forward to: its view takes how it was left (`take`)
    changed = Signal()  # whether there is a step before and after

    def __init__(
        self,
        library: Any,
        now: Any,
        mac: bool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._library, self._now = library, now
        self._history = History(self._place())
        self._typing = False  # the step shown is a search the user is typing on
        self._applying = False  # a step gone back or forward to is being shown
        self._told = Kept()  # what the view said as it was left
        self._pending: Kept | None = None  # what the view gone back or forward to takes
        self._back_keys, self._forward_keys = keys(sys.platform == "darwin" if mac is None else mac)
        self._window: Any = None
        library.leaving.connect(self._save)
        library.viewChanged.connect(self._moved)
        library.searchChanged.connect(self._moved)
        now.changed.connect(self._now_changed)

    def _place(self) -> Place:
        shown: Place = self._library.place()
        return replace(shown, now=bool(self._now.property("opened")))

    @property
    def history(self) -> History:
        return self._history

    # ---------- the steps ----------

    def _save(self) -> None:
        """The place shown is being left: how, kept in its step."""
        if self._applying:
            return
        self._told = Kept()
        self.saving.emit()
        told = self._told
        self._history.keep(Kept(told.scroll, told.current, self._library.kept_selection()))

    def _moved(self) -> None:
        if self._applying:
            return
        self._typing = self._history.arrive(self._place(), self._typing)
        self.changed.emit()

    def _now_changed(self) -> None:
        """Now Playing opened (a step over the view, which stays as it was under it) or closed."""
        if self._applying:
            return
        if self._now.property("opened") and not self._history.current.place.now:
            self._save()
        self._moved()

    @Slot()
    def back(self) -> None:
        """The step before (R6.11), as it was left."""
        self._step(-1)

    @Slot()
    def forward(self) -> None:
        """The step after, as it was left."""
        self._step(1)

    def _step(self, by: int) -> None:
        if not (self._history.can_back() if by < 0 else self._history.can_forward()):
            return
        self._save()
        step = self._history.back() if by < 0 else self._history.forward()
        if step is None:
            return
        self._typing = False
        self._pending = step.kept
        self._applying = True
        try:
            self._library.go_to(step.place)
            if step.place.now:
                self._now.open()
            else:
                self._now.close()
            self._library.restore_selection(step.kept.selection)
        finally:
            self._applying = False
        self._history.settle(self._place())
        self.restoring.emit()
        self._pending = None  # what no view took: none of them keeps a place
        self.changed.emit()

    @Slot()
    def searchLeft(self) -> None:  # noqa: N802
        """The search box lost the focus: the next search typed is another step."""
        self._typing = False

    # ---------- what the view tells and takes (KeepPlace.qml) ----------

    @Slot(float, int)
    def keep(self, scroll: float, current: int) -> None:
        """The view being left: its scroll from its top, and its current row (-1 for none)."""
        self._told = Kept(max(0.0, scroll), current)

    @Slot(result="QVariantMap")
    def take(self) -> dict[str, Any]:
        """For the view a step went back or forward to, once: its scroll and current row; {}
        for none."""
        if self._pending is None:
            return {}
        kept, self._pending = self._pending, None
        return {"scroll": kept.scroll, "current": kept.current}

    # ---------- the mouse's buttons and the swipe ----------

    def watch(self, window: Any) -> None:
        """Sees `window`'s mouse buttons and swipes before its items do, and its focus leaving
        the search box, from now on (until `unwatch`)."""
        self._window = window
        window.installEventFilter(self)
        window.activeFocusItemChanged.connect(self.searchLeft)

    def unwatch(self) -> None:
        if self._window is not None:
            self._window.removeEventFilter(self)
            self._window.activeFocusItemChanged.disconnect(self.searchLeft)
            self._window = None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        """The mouse's Back and Forward buttons (pressed, released and double-clicked: none of
        them reaches an item), and a trackpad's swipe to the left or right; not while a dialog is
        open over the window or it is the mini player."""
        kind = event.type()
        by = 0
        if kind in BUTTON_EVENTS and isinstance(event, QMouseEvent):
            by = button_step(int(event.button().value))
            if by and kind != QEvent.Type.MouseButtonPress:
                return True
        elif (
            kind == QEvent.Type.NativeGesture
            and isinstance(event, QNativeGestureEvent)
            and event.gestureType() == Qt.NativeGestureType.SwipeNativeGesture
        ):
            by = swipe_step(event.value())
        if not by:
            return False
        if not watched.property("modal"):
            self._step(by)
        return True

    backKeys = QtProperty(list, lambda self: self._back_keys, constant=True)  # noqa: N815
    forwardKeys = QtProperty(list, lambda self: self._forward_keys, constant=True)  # noqa: N815
    # the keyboard's own Back and Forward keys (OWN_KEYS), which act in a text box too
    backKey = QtProperty(str, lambda self: OWN_KEYS[0], constant=True)  # noqa: N815
    forwardKey = QtProperty(str, lambda self: OWN_KEYS[1], constant=True)  # noqa: N815
    canBack = QtProperty(bool, lambda self: self._history.can_back(), notify=changed)  # noqa: N815
    canForward = QtProperty(  # noqa: N815
        bool, lambda self: self._history.can_forward(), notify=changed
    )
