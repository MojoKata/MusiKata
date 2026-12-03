"""Controls that rest, as a video player's do: the mini player's Cover and Analyzer (R15.4) and Now
Playing's 3D analyzer (R11.4.2) show their song and controls on a mouse move over the window or a
key press, seen by a filter on the window's input (`Rest.watch`), and for a moment when the song
changes; they go to rest HOLD seconds after, unless a control under the pointer or with the
keyboard's focus, or an open menu, holds them (`controls_shown`); they fade as `fade_ms` says, at
once with Reduce motion on (R18.5).

Everything decided is a plain function of plain data (docs/process/coding.md); `Rest` is the glue,
one for each place that rests, given its clock, Reduce motion, and whether its rest applies now
(`listening`: the window is the mini player, or Now Playing shows the 3D analyzer)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QWindow

HOLD = 2.0  # seconds the song and controls stay after the mouse stops (R15.4, R11.4.2)
FADE = (200, 400)  # their fade in and out, in milliseconds


def controls_shown(now: float, stirred: float | None, held: bool) -> bool:
    """Whether the song and controls show: while `held` (the pointer over a control, a menu open,
    a control with the keyboard's focus), and for HOLD seconds after the last mouse move or key
    press over the window, or the song's change, at `stirred` (None: none yet); at rest
    otherwise."""
    return held or (stirred is not None and 0 <= now - stirred < HOLD)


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
    ) -> None:
        super().__init__(parent)
        self.clock, self._motion, self._listening = clock, motion, listening
        self._still = False  # the tour's: no fade, so each screen is taken as it rests
        self._forced = False  # the tour's: shown, as the mockups under the pointer draw them
        self._stirred: float | None = None  # the last mouse move, key press or song change
        self._holds = 0  # the controls under the pointer, focused or with a menu open
        self._shown = False
        self._timer = QTimer(self)  # when they go to rest
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._rested)
        self._window: QWindow | None = None

    # ---------- the window's input ----------

    def watch(self, window: QWindow) -> None:
        """The window whose mouse moves and key presses stir it."""
        self._window = window
        window.installEventFilter(self)

    def unwatch(self) -> None:
        """The window going: let go of, with `listening`, which holds its owner (A1.3: nothing
        left in a cycle at the window's close)."""
        self._timer.stop()
        self._listening = _always
        window, self._window = self._window, None
        if window is not None:
            window.removeEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            watched is self._window
            and event.type() in (QEvent.Type.MouseMove, QEvent.Type.KeyPress)
            and self._listening()
        ):
            self.stir()
        return False

    # ---------- what stirs and holds it ----------

    def stir(self) -> None:
        """A mouse move or key press over the window, or the song's change: shown, and to rest
        HOLD seconds on."""
        self._stirred = self.clock()
        self._timer.start(round(HOLD * 1000))
        self.update()

    @Slot(bool)
    def hold(self, on: bool) -> None:
        """A control under the pointer or with the keyboard's focus, or a menu open (`on`), or no
        longer: they keep the song and controls shown."""
        was = self._holds
        self._holds = max(0, self._holds + (1 if on else -1))
        if was == 1 and self._holds == 0:  # the rest's two seconds from here
            self._stirred = self.clock()
            self._timer.start(round(HOLD * 1000))
        self.update()

    def release(self) -> None:
        """What held it is gone (another layout, the window's other mode): held by nothing."""
        self._holds = 0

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
        shown = self._forced or controls_shown(self.clock(), self._stirred, self._holds > 0)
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
        return self._holds

    @property
    def fade(self) -> list[int]:
        """Their fade in and out, in milliseconds."""
        return [0, 0] if self._still else list(fade_ms(self._motion))

    @property
    def resting_in(self) -> QTimer:
        """The timer that sends them to rest (tests fire it)."""
        return self._timer
