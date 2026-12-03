"""Controls that rest, as a video player's do: the mini player's Cover and Analyzer (R15.4) and Now
Playing's 3D analyzer (R11.4.2) show their song and controls on a mouse move over the window or a
key press, seen by a filter on the window's input (`Rest.watch`), and for a moment when the song
changes, all only while the window is active and a modifier key alone not counted (`stirs`); they
go to rest HOLD seconds after, unless a control under the pointer or given the keyboard's focus by
Tab, or an open menu, holds them (`controls_shown`); they go to rest at once, every hold let go,
when the pointer leaves the window (not into a menu of its own) or the window stops being active
(`rests_at_once`, #146); they fade as `fade_ms` says, at once with Reduce motion on (R18.5).

Everything decided is a plain function of plain data (docs/process/coding.md); `Rest` is the glue,
one for each place that rests, given its clock, Reduce motion, and whether its rest applies now
(`listening`: the window is the mini player, or Now Playing shows the 3D analyzer)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QKeyEvent, QWindow

HOLD = 2.0  # seconds the song and controls stay after the mouse stops (R15.4, R11.4.2)
FADE = (200, 400)  # their fade in and out, in milliseconds
K = Qt.Key
# keys that only modify another: pressed alone (Cmd as Cmd+Tab begins), they show nothing (#146);
# Qt names macOS's Cmd Control and its Control Meta
MODIFIERS = frozenset(
    int(k) for k in (K.Key_Shift, K.Key_Control, K.Key_Meta, K.Key_Alt, K.Key_AltGr,
                     K.Key_Super_L, K.Key_Super_R, K.Key_Hyper_L, K.Key_Hyper_R)
)  # fmt: skip


def controls_shown(now: float, stirred: float | None, held: bool, active: bool = True) -> bool:
    """Whether the song and controls show: only while the window is `active`; then while `held`
    (the pointer over a control, a menu open, a control the keyboard's Tab gave the focus), and
    for HOLD seconds after the last mouse move or key press over the window, or the song's change,
    at `stirred` (None: none yet, or let go); at rest otherwise."""
    return active and (held or (stirred is not None and 0 <= now - stirred < HOLD))


def stirs(active: bool, key: int | None = None) -> bool:
    """Whether a mouse move or the song's change (`key` None), or a key pressed (`key`), shows
    them: only while the window is active (a move over it while another app is, a song changing
    while it plays in the background, never does), and never a modifier key alone."""
    return active and key not in MODIFIERS


def rests_at_once(left: bool, active: bool, menu_open: bool) -> bool:
    """Whether they go to rest at once, every hold let go, with the pointer just having `left` the
    window (else the window's being active changed) and `active` the window's state: when the
    pointer leaves it, unless into a menu of its own (`menu_open`), and when another app or
    window becomes the active one. Becoming active again is no stir: that shows nothing."""
    return (left and not menu_open) or (not left and not active)


def left_s(now: float, stirred: float | None) -> float:
    """The seconds left before the last stir's HOLD is up, at `now`: 0 when it is (or there was
    none). The rest's timer is a coarse one, which may fire a moment before its time (up to 5% of
    it, as Qt allows); what is left then is waited out, not taken as at rest never coming."""
    if stirred is None or not 0 <= now - stirred < HOLD:
        return 0.0
    return HOLD - (now - stirred)


def fade_ms(motion: str) -> tuple[int, int]:
    """Their fade in and out: FADE, or at once with Reduce motion on (R18.5). Match system, the
    default, fades: the system's own setting isn't read yet (#123)."""
    return (0, 0) if motion == "on" else FADE


def _always() -> bool:
    return True


def _app() -> QGuiApplication:
    app = QGuiApplication.instance()
    assert isinstance(app, QGuiApplication), "no application yet"
    return app


class Rest(QObject):
    """One place's rest: `shown` whether its song and controls show (`controls_shown`), `fade`
    their fade in and out (`fade_ms`), `changed` when either does. `stir` and `hold` are what
    stirs and holds them; the window `watch`ed stirs them on a mouse move or key press while
    `listening()` says its rest applies."""

    changed = Signal()

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        motion: str = "system",
        listening: Callable[[], bool] = _always,
        parent: QObject | None = None,
        active: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.clock, self._motion, self._listening = clock, motion, listening
        # tests give their own; asked through `_active`, never kept as its bound method, which
        # would hold the Rest in a cycle of its own (`_active`)
        self._given_active = active
        self._still = False  # the tour's: no fade, so each screen is taken as it rests
        self._forced = False  # the tour's: shown, as the mockups under the pointer draw them
        self._stirred: float | None = None  # the last mouse move, key press or song change
        self._holds = 0  # the controls under the pointer or tabbed to, panels open over it
        self._menus = 0  # its menus open
        self._let_go = False  # left, or another window active: no hold counts until a stir
        self._shown = False
        self._timer = QTimer(self)  # when they go to rest
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._rested)
        # the pointer's leaving, looked at once what it set off is done: a menu's window showing
        # can take the pointer from the window just before the menu says it opened
        self._leaving = QTimer(self)
        self._leaving.setSingleShot(True)
        self._leaving.setInterval(0)
        self._leaving.timeout.connect(self._left)
        self._window: QWindow | None = None

    # ---------- the window's input ----------

    def watch(self, window: QWindow) -> None:
        """The window whose mouse moves and key presses stir it, the pointer's leaving it and its
        being active or not rest it."""
        self._window = window
        window.installEventFilter(self)
        # the app's focus window changing, not the window's activeChanged: that went unsaid, in
        # the tests, as another window became active after a menu of its own had been open
        _app().focusWindowChanged.connect(self._activity)

    def unwatch(self) -> None:
        """The window going: let go of, with `listening`, which holds its owner (A1.3: nothing
        left in a cycle at the window's close)."""
        self._timer.stop()
        self._leaving.stop()
        self._listening = _always
        window, self._window = self._window, None
        if window is not None:
            window.removeEventFilter(self)
            _app().focusWindowChanged.disconnect(self._activity)

    def _active(self) -> bool:
        """The window watched is the active one, or a menu of its own is (none: as if); or what
        the `active` given says. A Rest is in no cycle of its own, so one let go of goes at once,
        on the thread that lets it go: one left to the collector, its timer running, could be
        freed on another thread, which can't stop the timer, and the timer then fires into freed
        memory on this one (tier 1's segfault in #147; A1.3)."""
        if self._given_active is not None:
            return self._given_active()
        return self._window is None or self._window.isActive()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is not self._window:
            return False
        kind = event.type()
        if kind == QEvent.Type.Leave:
            self._leaving.start()
        elif kind == QEvent.Type.Enter:
            self._leaving.stop()  # back before it was looked at
        elif kind in (QEvent.Type.MouseMove, QEvent.Type.KeyPress) and self._listening():
            key = event.key() if isinstance(event, QKeyEvent) else None
            if stirs(self._active(), key):
                self.stir()
        return False

    @Slot()
    def _left(self) -> None:
        """The pointer left the window: at rest at once, unless into a menu of its own."""
        if rests_at_once(True, self._active(), self._menus > 0):
            self.rest()

    @Slot()
    def _activity(self) -> None:
        """The window became active or stopped being: at rest at once as it stops; as it becomes
        active, as it was (at rest, since nothing stirred it while it wasn't)."""
        if rests_at_once(False, self._active(), False):
            self.rest()
        else:
            self.update()

    # ---------- what stirs and holds it ----------

    def stir(self) -> None:
        """A mouse move or key press over the window, or the song's change: shown, and to rest
        HOLD seconds on; nothing while the window isn't active (`stirs`)."""
        if not stirs(self._active()):
            return
        self._stirred, self._let_go = self.clock(), False
        self._timer.start(round(HOLD * 1000))
        self.update()

    @Slot(bool)
    def hold(self, on: bool) -> None:
        """A control under the pointer or given the focus by Tab, or a panel open over it (`on`),
        or no longer: they keep the song and controls shown."""
        was = self._holds + self._menus
        self._holds = max(0, self._holds + (1 if on else -1))
        self._held_until(was)

    @Slot(bool)
    def menu(self, on: bool) -> None:
        """A menu of its own open (`on`), or closed: it keeps them shown, and the pointer going
        into it (a window of its own) isn't its leaving the window."""
        was = self._holds + self._menus
        self._menus = max(0, self._menus + (1 if on else -1))
        self._held_until(was)

    def _held_until(self, was: int) -> None:
        if was > 0 and self._holds + self._menus == 0 and not self._let_go:
            self._stirred = self.clock()  # the rest's two seconds from here
            self._timer.start(round(HOLD * 1000))
        self.update()

    def release(self) -> None:
        """What held it is gone (another layout, the window's other mode): held by nothing."""
        self._holds = 0

    def rest(self) -> None:
        """At rest at once (`rests_at_once`): every hold let go, until a mouse move or key press
        stirs it again (what still holds then holds again), nothing stirred since."""
        self._let_go, self._stirred = True, None
        self._timer.stop()
        self.update()

    @Slot()
    def _rested(self) -> None:
        """The timer's time is up: at rest, or, fired a moment early (`left_s`), on for the rest of
        HOLD."""
        left = left_s(self.clock(), self._stirred)
        if left > 0:
            self._timer.start(max(1, math.ceil(left * 1000)))
        self.update()

    @Slot()
    def update(self) -> None:
        """Shown or at rest, as `controls_shown` says now."""
        held = self._holds + self._menus > 0 and not self._let_go
        shown = self._forced or controls_shown(self.clock(), self._stirred, held, self._active())
        if shown != self._shown:
            self._shown = shown
            self.changed.emit()

    # ---------- how it fades ----------

    def set_motion(self, motion: str) -> None:
        """Reduce motion changed in Settings (R13.8, R18.5): their fades at once or not."""
        if motion != self._motion:
            self._motion = motion
            self.changed.emit()

    def still(self, shown: bool) -> None:
        """A tour's screen (A1.6): no fades, and shown or at rest as `shown` says, whatever
        stirred it before."""
        self._still, self._forced, self._stirred = True, shown, None
        self._timer.stop()
        self.update()
        self.changed.emit()

    @property
    def shown(self) -> bool:
        return self._shown

    @property
    def holds(self) -> int:
        """What holds them now: controls, panels and menus, none once let go."""
        return 0 if self._let_go else self._holds + self._menus

    @property
    def fade(self) -> list[int]:
        """Their fade in and out, in milliseconds."""
        return [0, 0] if self._still else list(fade_ms(self._motion))

    @property
    def resting_in(self) -> QTimer:
        """The timer that sends them to rest (tests fire it)."""
        return self._timer
