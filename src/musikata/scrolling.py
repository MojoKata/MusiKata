"""Smooth scrolling by the wheel (R6.13): every scrolling list, grid, page, panel and dialog glides
to where the wheel sends it, as a browser does, and goes further when the wheel turns quickly.

Each notch of a wheel moves a target; the view glides there, easing out, in GLIDE_MS. A notch that
comes mid-glide moves the target on from where it was going, so the motion stays one; notches that
come close together (a run, as Firefox counts them) each move it further, up to BOOST_MOST times a
notch's step. The target stays within the view's bounds. A touchpad or another precise device (a
pixel delta with a scroll phase, as macOS trackpads send) is already smooth: the content moves by
its pixels at once. Reduce motion on (R18.5) makes each move at once, without the glide.

The rule is plain functions over a `Glide` and a clock's time: from a notch's time and delta to
the target (`ticked`), and the glide's place at a time (`place_at`), tested with a fake clock. The
bridge (`Scrolling`, one a window, given to QML by the Settings bridge as `scrolling`) holds the
clock and the switches; SmoothWheel.qml feeds it each wheel event and each frame and sets where
the view is. A view keeps its glide as a plain map, so nothing is made per view in Python.

Off (the shared setting `appearance.smooth_scrolling`, on by default), SmoothWheel is disabled and
each view scrolls as it did before: Qt's own handling, and Folders' own steps (FoldersView.qml).
All the numbers are here, for the owner to tune."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtQuick import QQuickItem

# ---------- the numbers (R6.13), each with where it came from ----------

# One notch of a wheel, in Qt's angleDelta: 15 degrees in eighths of a degree (QWheelEvent). A
# high-resolution wheel sends parts of one, each counted as its part.
NOTCH = 120
# Pixels one notch moves: Chrome's, 100 px for the three lines a notch scrolls (Chromium,
# ui/events/blink/web_input_event_builders_win.cc: kScrollbarPixelsPerLine = 100.0f / 3.0f, "the
# default scroll amount is three lines per wheel tick").
STEP = 100.0
# How long a glide takes, in milliseconds, easing out: #155's 120 ms, within Firefox's 50 to 200 ms
# for the wheel (modules/libpref/init/StaticPrefList.yaml:
# general.smoothScroll.mouseWheel.durationMinMS 50, durationMaxMS 200) and Chrome's 6 to 12
# frames at 60 Hz, 100 to 200 ms (cc/animation/scroll_offset_animation_curve.cc:
# kInverseDeltaMinDuration 6.0, kInverseDeltaMaxDuration 12.0, kDurationDivisor 60.0).
GLIDE_MS = 120.0
# Notches closer than this are one run, which speeds up: Firefox's scroll series
# (StaticPrefList.yaml: mousewheel.scroll_series_timeout 80; dom/events/WheelHandlingHelper.cpp
# counts the series and starts again when a wheel event comes later than that). A part of a notch
# from a high-resolution wheel must come within its part of this, so a wheel turned slowly in
# small steps is no run.
SERIES_MS = 80.0
# The notch of a run from which each moves further: Firefox's mousewheel.acceleration.start
# (StaticPrefList.yaml; its default, -1, leaves Firefox's speed-up off). Ours: the third notch in
# quick succession, so a notch or two moved on purpose stays a step each.
BOOST_START = 3
# How much further: a notch of a run moves count × BOOST_FACTOR / 10 steps, Firefox's rule
# (layout/generic/ScrollAnimationPhysics.h, ComputeAcceleratedWheelDelta: delta × counter ×
# factor / 10; mousewheel.acceleration.factor, default 10). Ours is half Firefox's, as its
# counter is notches here, not events.
BOOST_FACTOR = 5
# At most this many steps a notch, however quick the run (ours: Firefox's speed-up has no
# ceiling, and a long list would run away).
BOOST_MOST = 4.0
# A view moved more than this from where the glide last put it was moved by something else (a
# key, the scroll bar, a drag, the list itself): the glide stops and leaves it there.
MOVED_BY_OTHER = 0.5

# QWheelEvent's scroll phases as QML gives them (Qt.ScrollPhase): NoScrollPhase is a wheel's
SCROLL_PHASES = (1, 2, 3, 4)  # ScrollBegin, ScrollUpdate, ScrollEnd, ScrollMomentum


@dataclass(frozen=True)
class Glide:
    """A view's glide and its run of notches: from `start` to `target`, begun at `began` (ms of
    the clock) for `length` ms (0: no glide under way); `shown`, where it last put the view; the
    run's notches so far (`count`), when its last came (`last`, None: none yet) and its way
    (`sign`, -1 down the list, +1 up, 0 none)."""

    start: float = 0.0
    target: float = 0.0
    began: float = 0.0
    length: float = 0.0
    shown: float = 0.0
    count: float = 0.0
    last: float | None = None
    sign: int = 0


@dataclass(frozen=True)
class Bounds:
    """How far a view's content can go: its contentY from `low` (the top) to `high`."""

    low: float
    high: float

    def held(self, y: float) -> float:
        return max(self.low, min(self.high, y))


def bounds(origin: float, top: float, bottom: float, content: float, height: float) -> Bounds:
    """A Flickable's bounds from its originY, top and bottom margins, contentHeight and height,
    as Qt's own wheel keeps to them: a view whose content fits has none to move in."""
    low = origin - top
    return Bounds(low, max(low, content + origin + bottom - height))


def overflows(content: float, top: float, bottom: float, height: float) -> bool:
    """Whether a view's content is taller than the view, so there is anything to scroll: one that
    fits leaves the wheel to the view it is in, as Qt's own handling does."""
    return content + top + bottom > height + MOVED_BY_OTHER


def eased(t: float) -> float:
    """How far along its way a glide is at `t`, 0 to 1 of its time: easing out, quick at first
    and settling (a cubic; Firefox's wheel glides ease out too)."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def gliding(glide: Glide, now: float) -> bool:
    """Whether `glide` is still under way at `now`."""
    return glide.length > 0 and now < glide.began + glide.length


def destination(glide: Glide, now: float, current: float) -> float:
    """Where the view at `current` is going: the glide's target while it is under way, else
    `current` (also when something else moved the view since the glide last put it)."""
    going = gliding(glide, now) and abs(current - glide.shown) <= MOVED_BY_OTHER
    return glide.target if going else current


def place_at(glide: Glide, now: float) -> float:
    """Where `glide` puts the view at `now`: on its way, eased, and at its target once done."""
    if not gliding(glide, now):
        return glide.target
    return glide.start + (glide.target - glide.start) * eased((now - glide.began) / glide.length)


def boost(count: float) -> float:
    """How many steps a notch moves as the `count`th of a run: one until BOOST_START, then
    count × BOOST_FACTOR / 10, at most BOOST_MOST."""
    if count < BOOST_START:
        return 1.0
    return max(1.0, min(BOOST_MOST, count * BOOST_FACTOR / 10))


def run_of(glide: Glide, now: float, angle: float) -> tuple[float, float]:
    """A wheel's `angle` (Qt's angleDelta.y) at `now`: how far it moves the target (contentY's
    change: a turn up, positive, moves it up the list) and the run's count with it. It joins the
    run when it comes within its part of SERIES_MS of the last and the same way; else a run
    starts with it."""
    notches = angle / NOTCH
    part = abs(notches)
    sign = 1 if notches > 0 else -1
    quick = (glide.last is not None and sign == glide.sign
             and now - glide.last <= SERIES_MS * min(1.0, part))  # fmt: skip
    count = (glide.count if quick else 0.0) + part
    return -notches * STEP * boost(count), count


def ticked(glide: Glide, now: float, angle: float, current: float, room: Bounds,
           instant: bool = False) -> Glide:  # fmt: skip
    """The glide after a wheel's notch (or part of one, `angle`) at `now`, the view at `current`:
    its target moved on from where it was going (mid-glide) or from `current`, held in `room`, and
    a glide begun from `current` to it, GLIDE_MS long; with Reduce motion on (`instant`) none, the
    view put there at once. A move by something else since (`current` not where the glide last
    put it) ends the old glide first."""
    if angle == 0:
        return glide
    move, count = run_of(glide, now, angle)
    target = room.held(destination(glide, now, current) + move)
    sign = 1 if angle > 0 else -1
    length = 0.0 if instant or target == current else GLIDE_MS
    shown = target if length == 0 else current
    return Glide(current, target, now, length, shown, count, now, sign)


def passed(now: float, pixels: float, current: float, room: Bounds) -> Glide:
    """The glide after a touchpad's or another precise device's `pixels` (Qt's pixelDelta.y) at
    `now`: the view moved by them at once, held in `room`, with no glide and no speed-up (the
    device is smooth already); a glide under way ends there."""
    target = room.held(current - pixels)
    return Glide(target, target, now, 0.0, target)


def precise(pixels: float, phase: int) -> bool:
    """Whether a wheel event is a touchpad's or another precise device's: pixels with a scroll
    phase, as macOS trackpads send. A wheel mouse on macOS sends pixels too, with no phase, and
    glides."""
    return pixels != 0 and phase in SCROLL_PHASES


def frame(glide: Glide, now: float, current: float) -> tuple[Glide, float | None, bool]:
    """A frame of `glide` at `now`, the view at `current`: the glide as it stands, where to put the
    view (None: leave it) and whether it goes on. A view moved by something else since the glide
    last put it is left where that put it, and the glide ends."""
    if abs(current - glide.shown) > MOVED_BY_OTHER:
        return replace(glide, length=0.0, target=current, shown=current), None, False
    y = place_at(glide, now)
    return replace(glide, shown=y), y, gliding(glide, now)


def glide_of(given: Mapping[str, Any]) -> Glide:
    """A Glide from the plain map QML keeps (an empty one: none yet)."""
    names = {f.name for f in fields(Glide)}
    kept: dict[str, Any] = {}
    for k, v in given.items():
        if k == "last":
            kept[k] = None if v is None else float(v)
        elif k == "sign":
            kept[k] = int(v)
        elif k in names:
            kept[k] = float(v)
    return Glide(**kept)


def instant_of(motion: str) -> bool:
    """Whether Reduce motion (R18.5) makes the wheel's moves instant: on. Match system, the
    default, glides: the system's own setting isn't read yet (#123), as playingcovers.only_line
    has it."""
    return motion == "on"


class Scrolling(QObject):
    """What SmoothWheel.qml asks (R6.13): whether smooth scrolling is `on` (the shared setting,
    given by the Settings bridge as it changes), whether Reduce motion makes it `instant`, and
    the glide after a wheel event (`tick`) and at a frame (`at`), each a map QML keeps for its
    view. `clock` gives seconds (time.monotonic's)."""

    changed = Signal()

    def __init__(
        self,
        on: bool = True,
        motion: str = "system",
        clock: Callable[[], float] = time.monotonic,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._on, self._motion, self._clock = on, motion, clock

    def set_on(self, on: bool) -> None:
        """Smooth scrolling switched (the shared setting): each view at once."""
        if on != self._on:
            self._on = on
            self.changed.emit()

    def set_motion(self, motion: str) -> None:
        """Reduce motion changed (R13.8, R18.5): the glides instant or not, at once."""
        was, self._motion = instant_of(self._motion), motion
        if instant_of(motion) != was:
            self.changed.emit()

    def _now(self) -> float:
        return self._clock() * 1000.0

    @Slot("QVariantMap", "QVariantMap", "QVariantMap", result="QVariantMap")
    def tick(self, glide: dict[str, Any], event: dict[str, Any],
             view: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
        """A wheel event over a view: `event` its `angle` (angleDelta.y), `pixels`
        (pixelDelta.y) and `phase`; `view` its `y` (contentY), `origin`, `top`, `bottom`,
        `content` (contentHeight) and `height`. The glide as it stands, with `y`, where to put
        the view now (None: leave it), `running`, whether frames follow, and `onward`, whether the
        event did nothing here though it had a way to go (the view at its end that way), for the
        view this one is in to take."""
        now, old = self._now(), glide_of(glide)
        current = float(view["y"])
        room = bounds(float(view["origin"]), float(view["top"]), float(view["bottom"]),
                      float(view["content"]), float(view["height"]))  # fmt: skip
        angle, pixels = float(event["angle"]), float(event["pixels"])
        if precise(pixels, int(event["phase"])):
            new = passed(now, pixels, current, room)
            y: float | None = new.target if new.target != current else None
            return {**asdict(new), "y": y, "running": False, "onward": y is None}
        if angle == 0:
            return {**asdict(old), "y": None, "running": gliding(old, now), "onward": False}
        new = ticked(old, now, angle, current, room, instant_of(self._motion))
        going = gliding(new, now)
        y = None if going or new.target == current else new.target
        return {**asdict(new), "y": y, "running": going,
                "onward": new.target == destination(old, now, current)}  # fmt: skip

    @Slot("QVariantMap", float, result="QVariantMap")
    def at(self, glide: dict[str, Any], current: float) -> dict[str, Any]:
        """A frame of a view's glide, the view at `current` (contentY): the glide as it stands,
        with `y`, where to put the view (None: leave it), and `running`, whether frames go on."""
        new, y, going = frame(glide_of(glide), self._now(), float(current))
        return {**asdict(new), "y": y, "running": going}

    @Slot(float, float, float, float, result=bool)
    def scrolls(self, content: float, top: float, bottom: float, height: float) -> bool:
        """Whether a view has anything to scroll (`overflows`): one that fits leaves the wheel
        to the view it is in."""
        return overflows(content, top, bottom, height)

    @Slot(QQuickItem, QQuickItem)
    def under(self, item: QQuickItem, content: QQuickItem) -> None:
        """A SmoothWheel moved onto its view (`item`) put under the view's `content` (its
        contentItem): the content's own wheel users come first, the SmoothWheel before the
        view's own wheel. QML can't reorder an item's children."""
        if item.parentItem() is not None and item.parentItem() == content.parentItem():
            item.stackBefore(content)

    on = QtProperty(bool, lambda self: self._on, notify=changed)
    instant = QtProperty(bool, lambda self: instant_of(self._motion), notify=changed)
