"""The scan's progress in the root's card (R2.3): a thin bar under the card's text while a scan
reads files, and in the card's tooltip the rate and the time left, for a person timing a first
scan.

- **When the bar shows** (`bar`): through the whole of a first scan (the library empty when it
  started), as a moving stripe while the walk still counts the files (`of` 0: no count yet, so no
  fill to show, and a still empty track would read as a bar stuck at 0), then filling `done / of`;
  for a rescan only once it has more files to read than one batch of the scanner's (`MANY`), so a
  rescan that reads nothing, or a few files read in one go, shows only the dot turning.
- **The estimate** (`estimate`): the rate over the reports of the last WINDOW seconds, up to the
  time it is asked at, so a pause slows it and a change of pace (a folder of large files, a share
  over the network) shows within the window; and the time left at that rate. None until the
  reading has gone on SETTLE seconds and two reports are in: the first report comes after the
  first batch, whose time holds the worker processes' start, and a rate taken from a second or two
  jumps about more than it tells.
- **Its words** (`rate_text`, `left_text`, `detail`, `card_tip`): "120 songs a second · about 4
  minutes left", rounded so they don't flicker.
- **The pace** (`due_in`, `ScanProgress`): the card is updated at most every EVERY seconds however
  fast the scan reports: the first report at once, a later one held until its turn (the newest
  held wins), and once a second while the scan reads so a pause shows in the time left.

`ScanProgress` gives them to QML (the library's `progress`); the reports and the clock reach it
through `Library`, which owns it."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Qt, QTimer, Signal

from musikata_core.clock import Clock

EVERY = 0.25  # seconds between two updates of the card, at the least: four a second at the most
TICK = 1.0  # seconds between two estimates while no report comes (a pause)
WINDOW = 30.0  # seconds of reports the rate is measured over
SETTLE = 5.0  # seconds of reading, from the first report, before the rate and time left show
MANY = 200  # files a rescan reads, at the most, without its bar: the scanner's one batch (A2.2)


def scanning_text(done: int, of: int) -> str:
    """The root card's line while a scan runs (R2.3)."""
    return f"Scanning… {done:,} of {of:,}" if of else "Scanning…"


def bar(on: bool, first: bool, of: int, many: int = MANY) -> str:
    """The card's bar: "" (none), "counting" (the walk still counting, a moving stripe) or
    "reading" (filling). `on`: a scan of the root runs; `first`: the library was empty when it
    started; `of`: the files it reads, 0 until the first report."""
    if not on:
        return ""
    if of == 0:
        return "counting" if first else ""
    return "reading" if first or of > many else ""


def fraction(done: int, of: int) -> float:
    """The bar's fill: `done` of `of`, 0 to 1; 0 for none to read."""
    if of <= 0:
        return 0.0
    return min(1.0, max(0.0, done / of))


@dataclass(frozen=True)
class Estimate:
    """Songs read a second, and seconds left at that rate (0 once all are read)."""

    rate: float
    left: float


def estimate(
    reports: Sequence[tuple[float, int]],
    of: int,
    now: float,
    window: float = WINDOW,
    settle: float = SETTLE,
) -> Estimate | None:
    """The rate and time left of a scan reading `of` files, from its `reports` (each the
    monotonic time it came and the files read by then, in order) at `now`. The rate runs from the
    last report at least `window` seconds old (the first, early on; the one before the last, in a
    pause longer than the window) to `now`, so a pause slows it as it lasts. None until `settle`
    seconds have passed since the first report and a second report has come, or when nothing was
    read in that span (0 of 0 included)."""
    if of <= 0 or len(reports) < 2 or now - reports[0][0] < settle:
        return None
    base = reports[0]
    for report in reports[:-1]:  # the last is the span's end, never its start
        if report[0] > now - window:
            break
        base = report
    done = reports[-1][1]
    if now <= base[0] or done <= base[1]:
        return None
    rate = (done - base[1]) / (now - base[0])
    return Estimate(rate, max(0, of - done) / rate)


def rate_text(rate: float) -> str:
    """Songs a second as the tooltip says them: whole from 10, to a tenth under it."""
    shown = f"{rate:,.0f}" if rate >= 9.95 else f"{rate:.1f}".removesuffix(".0")
    return f"{shown} song{'' if shown == '1' else 's'} a second"


def left_text(seconds: float) -> str:
    """The time left as the tooltip says it, rounded so it doesn't flicker: a few seconds, then
    by fives of seconds, by minutes, and over an hour by hours and tens of minutes."""
    if seconds < 10:
        return "a few seconds left"
    if seconds < 57.5:
        return f"about {5 * round(seconds / 5)} seconds left"
    if seconds < 59.5 * 60:
        minutes = max(1, round(seconds / 60))
        return f"about {minutes} minute{'' if minutes == 1 else 's'} left"
    tens = round(seconds / 600)
    hours, rest = divmod(tens, 6)
    said = f"about {hours} hour{'' if hours == 1 else 's'}"
    return said + (f" {rest * 10} minutes left" if rest else " left")


def detail(found: Estimate | None) -> str:
    """The tooltip's line under the card's while a scan reads: "" until there is an estimate."""
    if found is None:
        return ""
    if found.left <= 0:
        return f"{rate_text(found.rate)} · finishing"
    return f"{rate_text(found.rate)} · {left_text(found.left)}"


def card_tip(root: str, line: str, more: str, collapsed: bool, one_line: bool) -> str:
    """The root card's tooltip, and its bar's accessible description: what the card has no room
    for. Narrowed to its icons, its path and its line; on one line, its line; and while a scan
    has its rate and time left (`more`), those under the line, whatever the card's size. ""
    when the card shows all of it."""
    said = line + ("\n" + more if more else "")
    if collapsed:
        return root + "\n" + said
    return said if one_line or more else ""


def due_in(last: float | None, now: float, every: float = EVERY) -> float:
    """Seconds until the card may be updated again, its last update at `last` (None: never): 0
    when it may now."""
    if last is None:
        return 0.0
    return max(0.0, last + every - now)


class ScanProgress(QObject):
    """The card's progress while a scan of the root runs: `start`ed with the scan, given each of
    its reports, `end`ed with it. What the card shows (`shown`, `bar`, `value`, `detail`) changes
    at most every EVERY seconds by `clock`; a report held meanwhile is shown at its turn by a
    timer, which also estimates again each TICK while the scan reads."""

    changed = Signal()  # the bar or the tooltip's detail
    shownChanged = Signal()  # the files read and to read the card says (`shown`)

    def __init__(self, clock: Clock, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._clock = clock
        self._on = self._first = self._held = False
        self._shown = (0, 0)  # done, of: as the card says them
        self._held_report: tuple[int, int] | None = None  # a report waiting its turn
        self._reports: list[tuple[float, int]] = []
        self._last: float | None = None  # when the card was last updated
        self._estimate: Estimate | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.tick)

    @property
    def on(self) -> bool:
        """A scan of the root shows on the card (or the tour holds one, `go`)."""
        return self._on

    @property
    def shown(self) -> tuple[int, int]:
        """The files read and to read, as the card says them."""
        return self._shown

    @property
    def timer(self) -> QTimer:
        """What shows a held report at its turn, and estimates again in a pause (for a test)."""
        return self._timer

    def start(self, first: bool) -> None:
        """A scan of the root begins; `first`: the library has no songs yet."""
        self._timer.stop()
        self._on, self._first, self._held = True, first, False
        self._shown, self._held_report, self._reports = (0, 0), None, []
        self._last, self._estimate = None, None
        self.changed.emit()
        self.shownChanged.emit()

    def report(self, done: int, of: int) -> None:
        """The scan has read `done` of the `of` files it reads: shown now if the card's turn has
        come, else held for it."""
        if not self._on or self._held:
            return
        self._reports.append((self._clock.monotonic(), done))
        self._held_report = (done, of)
        if due_in(self._last, self._clock.monotonic()) == 0:
            self._show()
        else:
            self._arm()

    def end(self) -> None:
        """The scan ended: the bar goes, a report held is let go."""
        self._timer.stop()
        was = self._on
        self._on = self._held = False
        self._held_report, self._reports, self._estimate = None, [], None
        if was:
            self.changed.emit()
            self.shownChanged.emit()

    def tick(self) -> None:
        """The timer: a held report shown once its turn has come (by the clock, so a test's clock
        decides), or the estimate made again in a pause."""
        if not self._on or self._held:
            return
        if self._held_report is not None:
            if due_in(self._last, self._clock.monotonic()) == 0:
                self._show()
            else:
                self._arm()
            return
        self._estimate_again()
        self._arm()

    def go(self, scan: dict[str, Any] | None) -> None:
        """A tour's step (A1.6): {"done": 4800, "of": 12000, "rate": 120.0} holds the card as a
        first scan that far on, reading at that rate, as long as the step lasts; None lets it go."""
        if scan is None:
            if self._held:
                self.end()
            return
        self._timer.stop()
        done, of, rate = int(scan["done"]), int(scan["of"]), float(scan["rate"])
        self._on = self._first = self._held = True
        self._shown, self._held_report, self._reports = (done, of), None, []
        self._estimate = Estimate(rate, (of - done) / rate)
        self.changed.emit()
        self.shownChanged.emit()

    def _show(self) -> None:
        assert self._held_report is not None
        moved = self._held_report != self._shown
        self._shown, self._held_report = self._held_report, None
        self._last = self._clock.monotonic()
        self._estimate = estimate(self._reports, self._shown[1], self._last)
        self.changed.emit()
        if moved:
            self.shownChanged.emit()
        self._arm()

    def _estimate_again(self) -> None:
        found = estimate(self._reports, self._shown[1], self._clock.monotonic())
        if detail(found) != detail(self._estimate):
            self._estimate = found
            self.changed.emit()
        else:
            self._estimate = found

    def _arm(self) -> None:
        """The timer set for a held report's turn, or for the next estimate while reading."""
        if self._held_report is not None:
            wait = due_in(self._last, self._clock.monotonic())
        elif self._reports:
            wait = TICK
        else:
            return
        self._timer.start(math.ceil(wait * 1000))

    def _get_bar(self) -> str:
        return bar(self._on, self._first, self._shown[1])

    def _get_value(self) -> float:
        return fraction(*self._shown)

    def _get_detail(self) -> str:
        return detail(self._estimate) if self._on and self._shown[1] else ""

    bar = QtProperty(str, _get_bar, notify=changed)  # "", "counting" or "reading" (`bar`)
    value = QtProperty(float, _get_value, notify=changed)  # the bar's fill, 0 to 1
    detail = QtProperty(str, _get_detail, notify=changed)  # the rate and time left; "" for none
