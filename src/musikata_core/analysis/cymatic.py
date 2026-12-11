"""Cymatic (R11.6 to R11.6.4, A5.8): sand on a round plate shaken by the music, gathering on the
lines of the plate's figure that stay still, as on a Chladni plate; and the mini player's Radial
cymatic, the same sand on a small plate with its rim (R15.3).

The figure (R11.6.1) is one of twelve, one a pitch class (`FIGURES`, the simplest at C), each two
of a round plate's modes mixed: J_n(k r) cos(n θ), n lines through the middle and the m-th ring,
`k` a little under J_n's m-th zero so the rim moves, as a free plate's does. The strongest pitch
class picks it: each frame the spectrum's 4,096 samples (A5.2) are taken through the FFT, each
bin's energy between PITCH_LOW and PITCH_HIGH gathered into the pitch class its frequency is
nearest (`chroma`), and the class with CLEAR of the energy or more leads (`leading`); none leads
in silence, noise or drums. A class must lead HOLD seconds before the figure changes (`Leader`),
and with none leading the last figure holds. With Cycle pattern checked (R11.6.5) the figures take
turns instead (`Cycle`): C up to B and back down, each held for the interval chosen, counting only
the frames' time, so the count stops while nothing is drawn and a new song resets nothing.

A figure's still lines are where its motion `z` is zero. The sand (`Sand`) slides down `z²`
towards them and hops at random, harder where the plate moves more: the draft's model
(drafts/172/plate.py), run as many small steps a second (STEPS), each frame as many as its time
holds, so it is the same at 30 frames a second as at 60. How hard it hops follows the loudness
(R11.6.2, `shaking`: tight, fine lines quiet, a loose cloud loud), a bass onset (radial's
`Onsets`) kicks it for a moment, and a share of grains (LOOSE) hop three times as hard, so even
settled the lines stay sandy, with strays. A new figure moves no grain: the sand slides from the
old lines to the new.

Now Playing's plate has no rim (`open_field`): the figure, UNIT_SHARE of the window's shorter side
in radius, in the middle of the view, its modes carried on out to the window's edges, the outer
rings evened up (Bessel waves fade as 1/sqrt(r)). The sand lives in a box the window's size round
the view's centre (`place`), so as the now-playing bar slides away at rest (R11.4.2) the view
grows over sand already there, and the grains are as many as the window's area asks at the sand's
density (`grain_count`, R11.6.3), MOST at most. The mini player's plate (`disc_field`) is a disc
with its rim, its sand DISC_GRAINS grains, shaken TIGHTER.

Each figure's field is worked out once for a size (`Fields`), on a grid GRID_STEP of the plate's
radius apart (DISC_GRID across a disc), and each grain reads the grid cell it is in. `vertices`
makes a frame the triangles of the scene graph's one geometry node, each grain a small square in
its colour, coloured by its angle round the centre, mirrored, cyan at the top to pink at the foot
(as the radial analyzers' rings, radial.round_places), behind them the plate's glow; `splat` puts
the grains into an image's pixels, for Qt Quick's software renderer. Plain NumPy, no Qt."""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

import numpy as np
from numpy.typing import NDArray

from .radial import Follower, Onsets, Rgb, bass, colours, loudness
from .spectrum import SIZE, magnitudes, mono

# R11.6.1: the twelve figures, C first: (n, m, weight, phase) a mode
Mode = tuple[int, int, float, float]
FIGURES: tuple[tuple[Mode, ...], ...] = (
    ((0, 2, 1.0, 0.0), (4, 1, 0.8, 0.0)),  # C
    ((3, 1, 1.0, 0.0), (0, 2, 0.6, 0.0)),  # C♯
    ((4, 1, 1.0, 0.0), (1, 2, 0.5, 0.2)),  # D
    ((2, 2, 1.0, 0.0), (5, 1, 0.8, 0.0)),  # D♯
    ((2, 1, 1.0, 0.0), (6, 1, 0.6, 0.0)),  # E
    ((6, 1, 1.0, 0.0), (2, 2, 0.6, 0.0)),  # F
    ((3, 2, 1.0, 0.0), (7, 1, 0.7, 0.0)),  # F♯
    ((0, 3, 1.0, 0.0), (6, 1, 0.9, 0.0)),  # G
    ((1, 3, 1.0, 0.0), (9, 1, 0.6, 0.0)),  # G♯
    ((5, 2, 1.0, 0.0), (1, 3, 0.6, 0.0)),  # A
    ((6, 2, 1.0, 0.0), (2, 3, 0.7, 0.0)),  # A♯
    ((3, 3, 1.0, 0.0), (7, 2, 0.8, 0.0)),  # B
)
NOTES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
FREE = 0.96  # k a little under the zero: the rim moves (a free plate)
ZERO_SCAN = 0.05  # the steps J_n's zeros are looked for between
PROFILE_STEP = (
    0.004  # a mode's values out from the centre, this far apart (its waves are 0.4 or more)
)
EVEN_FROM = 0.6  # the rimless field's outer rings evened up from this radius out
# the pitch classes (R11.6.1)
PITCH_LOW, PITCH_HIGH = 60.0, 4000.0  # Hz: the bins gathered
PITCH_FLOOR = 1e-6  # the energy under which nothing leads (about 60 dB under full scale)
CLEAR = 0.16  # the leader's share of the energy, at least (an even spread is 1/12)
HOLD = 0.25  # seconds a new class leads before the figure changes
CYCLE = 15.0  # R11.6.5: the seconds each figure holds with Cycle pattern checked, by default
ROUND = 22  # its changes a round: C up to B and back down to C
# where it is drawn
UNIT_SHARE = 0.375  # R11.6: the figure's radius, a share of the window's shorter side
GRID_STEP = 0.01  # the rimless field's grid, in the plate's radius
BOX_STEP = 0.25  # the rimless field's box rounded up to this, in the plate's radius
DISC_GRID = 241  # the disc's field, its cells across
DISC_EDGE = 0.99  # the disc's grains stay inside this share of its radius
KEPT_FIELDS = 3  # the fields kept for a size: the figure, and the last few
# the sand (R11.6.2, R11.6.3)
SANDS = ("fine", "medium", "coarse")
SAND = "medium"
DENSITY = {"fine": 0.085, "medium": 0.053, "coarse": 0.03}  # grains a square pixel
GRAIN = {"fine": 1.2, "medium": 1.5, "coarse": 2.0}  # a grain's side, in pixels
GRAINS = ((0.75, 0.55), (1.0, 0.9), (1.35, 0.8))  # each kind's size and brightness, mixed
MOST = 120_000  # grains at most: what a frame can move and draw in its time (A5.8)
DISC_GRAINS = 2000  # the mini player's plate
DISC_GRAIN = 0.8  # its grain's side, in its pixels
STEPS = 60.0  # the sand's steps a second
SLIDE = 0.004  # how far a step slides a grain down the plate's motion
PULL = 0.004  # and how far more towards a line where the plate moves
STILL = 0.02  # the motion under which a grain is on a line, and isn't pulled
HOP_FLOOR = 0.8  # a grain's hop where the plate is still, against 1 more where it moves most
LOOSE = 0.15  # the share of grains that hop three times as hard
LOOSE_HOP = 3.0
QUIET_HOP, LOUD_HOP = 0.005, 0.015  # a step's hop in silence and at full loudness (R11.6.2)
TIGHTER = 0.75  # the mini player's sand hops this share as hard (R15.3)
KICK = 1.5  # a bass onset's kick: the hop this share harder, fading
KICK_FADE = 0.15  # seconds the kick takes to fade to a third
CHANGE_KICK = 0.5  # a new figure shakes the sand a little off its old lines
# placing grains on lines at once (a new size, the tour): near a line most, some anywhere
NEAR = 0.07  # how near a line, in the field's motion
STRAYS = 0.12  # the share placed anywhere
SETTLE = 40  # the steps a placing is shaken by, so it looks as settled sand does
HEARD = (1.0, 0.15)  # the tour's moment of music heard (N20): its loudness, and a beat's kick
# the plate's glow, behind the sand
GLOW = 0.09  # its alpha at the centre (the gradient's middle colour)
GLOW_REACH = 0.75  # its radius, a share of the view's height (Now Playing's)
DISC_GLOW = (0.10, 0.05, 0.03)  # the disc's at its centre, at 0.7 of it, at its rim
DISC_GLOW_AT = 0.7
RIM_ALPHA, RIM_WIDTH = 0.07, 1.0
STEPS_ROUND = 64  # the glows' steps round a circle
SHADES = 64  # the grains' colours, from the top to the foot

Points = NDArray[np.float32]


# ---------- the pitch classes (R11.6.1) ----------


@cache
def bin_classes(rate: int, size: int = SIZE) -> NDArray[np.intp]:
    """Each FFT bin's pitch class (0 C to 11 B) at `rate` Hz for `size` samples, the class whose
    frequency the bin's is nearest; -1 for a bin outside PITCH_LOW to PITCH_HIGH."""
    hz = np.arange(size // 2 + 1) * (rate / size)
    out = np.full(len(hz), -1, np.intp)
    inside = (hz >= PITCH_LOW) & (hz <= min(PITCH_HIGH, rate / 2))
    semitones = np.round(12 * np.log2(hz[inside] / 440.0)).astype(np.intp)
    out[inside] = (semitones + 9) % 12  # A is 9 semitones above C
    return out


def chroma(samples: NDArray[np.float32] | None, rate: int) -> NDArray[np.float64]:
    """The energy of the newest SIZE `samples` (frames × channels, or one channel) at `rate` Hz in
    each of the twelve pitch classes, C first: each FFT bin's (A5.2) squared magnitude added to
    its class's; zeros for none."""
    out = np.zeros(12, np.float64)
    if samples is None or not len(samples) or rate <= 0:
        return out
    tail = mono(np.asarray(samples, np.float32))[-SIZE:]
    if len(tail) < SIZE:
        tail = np.concatenate([np.zeros(SIZE - len(tail), np.float32), tail])
    energy = np.square(magnitudes(tail).astype(np.float64))
    classes = bin_classes(rate)
    inside = classes >= 0
    out += np.bincount(classes[inside], weights=energy[inside], minlength=12)[:12]
    return out


def leading(energies: NDArray[np.float64]) -> int | None:
    """The pitch class that leads `energies` (`chroma`'s): the strongest, when it holds CLEAR of
    their sum or more and the sum is PITCH_FLOOR or more; None when nothing has a clear pitch
    (silence, noise, drums)."""
    total = float(np.sum(energies))
    if total < PITCH_FLOOR:
        return None
    lead = int(np.argmax(energies))
    return lead if energies[lead] / total >= CLEAR else None


class Leader:
    """The figure drawn (R11.6.1): fed the class leading each frame and the frame's time, it moves
    to a new class once that class has led HOLD seconds without a break; a frame with no clear
    pitch, or the figure's own class leading, starts the count again, and the figure holds."""

    def __init__(self, figure: int = 0) -> None:
        self.figure = figure
        self._candidate: int | None = None
        self._held = 0.0

    def feed(self, found: int | None, seconds: float) -> int:
        """The figure after a frame `seconds` long in which `found` led (None: nothing did)."""
        if found is None or found == self.figure:
            self._candidate, self._held = None, 0.0
            return self.figure
        if found != self._candidate:
            self._candidate, self._held = found, 0.0
        self._held += max(0.0, seconds)
        if self._held >= HOLD - 1e-9:
            self.figure, self._candidate, self._held = found, None, 0.0
        return self.figure


class Cycle:
    """The figure drawn with Cycle pattern checked (R11.6.5): fed each frame's time, the figures
    take turns from C up to B, then back down to C, and up again, each held `interval` seconds;
    started at `figure`, going up (down from B), its first change `interval` seconds on. Only the
    time fed counts: the frames drawn, so nothing counts while it doesn't draw."""

    def __init__(self, figure: int = 0, interval: float = CYCLE) -> None:
        self.figure = figure % 12
        self.interval = interval if interval > 0 else CYCLE
        self._up = self.figure < 11
        self._held = 0.0

    def feed(self, seconds: float) -> int:
        """The figure after a frame `seconds` long."""
        self._held += max(0.0, seconds)
        turns = int((self._held + 1e-9) // self.interval)
        if turns:
            self._held = max(0.0, self._held - turns * self.interval)
            for _ in range(turns % ROUND):
                self._turn()
        return self.figure

    def _turn(self) -> None:
        if self._up and self.figure == 11:
            self._up = False
        elif not self._up and self.figure == 0:
            self._up = True
        self.figure += 1 if self._up else -1


# ---------- the figures' fields ----------

_ANGLES: list[NDArray[np.float64]] = []


def bessel(n: int, x: NDArray[np.float64] | float) -> NDArray[np.float64]:
    """Bessel's J_n at `x`, by its integral (1/π) ∫ cos(nτ − x sin τ) dτ over 0 to π, enough for
    a figure's few rings."""
    if not _ANGLES:
        _ANGLES.append(np.linspace(0.0, math.pi, 257))
    tau = _ANGLES[0]
    values = np.cos(n * tau - np.asarray(x, np.float64)[..., None] * np.sin(tau))
    out: NDArray[np.float64] = np.trapezoid(values, tau, axis=-1) / math.pi
    return out


@cache
def bessel_zero(n: int, m: int) -> float:
    """J_n's m-th zero past 0 (m from 1): found between ZERO_SCAN's points, then narrowed by
    bisection."""
    xs = np.arange(ZERO_SCAN, 40.0, ZERO_SCAN)
    j = bessel(n, xs)
    at = int(np.nonzero(np.sign(j[:-1]) != np.sign(j[1:]))[0][m - 1])
    lo, hi = float(xs[at]), float(xs[at + 1])
    low_sign = np.sign(bessel(n, lo))
    for _ in range(30):
        mid = (lo + hi) / 2
        if np.sign(bessel(n, mid)) == low_sign:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@cache
def profile(n: int, m: int, reach: int) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """A mode's J_n(k r) from the centre out to `reach` (in the plate's radius), PROFILE_STEP
    apart: the radii and the values."""
    rs = np.linspace(0.0, reach, max(2, math.ceil(reach / PROFILE_STEP) + 1))
    return rs, bessel(n, bessel_zero(n, m) * FREE * rs)


def motion(figure: int, xs: NDArray[np.float64], ys: NDArray[np.float64], rim: bool,
           reach: int) -> NDArray[np.float64]:  # fmt: skip
    """The plate's motion of `figure` at the points (`xs`, `ys`, in the plate's radius, y down),
    its modes summed: inside the rim when `rim` (past it, the rim's), carried on out otherwise;
    `reach` the farthest point's radius."""
    r = np.hypot(xs, ys)
    theta = np.arctan2(xs, -ys)  # from the top, clockwise
    z = np.zeros_like(r)
    for n, m, weight, phase in FIGURES[figure % 12]:
        rs, values = profile(n, m, reach)
        z += (
            weight
            * np.interp(np.minimum(r, 1.0) if rim else r, rs, values)
            * np.cos(n * theta + phase)
        )
    return z


@dataclass(frozen=True)
class Field:
    """A figure's motion on a grid over [-`half_x`, `half_x`] × [-`half_y`, `half_y`] (in the
    plate's radius, y down), `step` apart, `shape` its rows and columns: at each cell, row by row
    (`table`, three rows of every cell), the motion's size (0 to 1) and the slope of its square
    across and down, which the sand slides down."""

    figure: int
    half_x: float
    half_y: float
    step: float
    shape: tuple[int, int]
    table: NDArray[np.float32]  # (3, rows × columns)

    @property
    def amplitude(self) -> NDArray[np.float32]:
        """The motion's size at each cell, as rows and columns."""
        out: NDArray[np.float32] = self.table[0].reshape(self.shape)
        return out

    def cells(self, points: Points) -> NDArray[np.intp]:
        """The cell each of `points` (x, y rows) is in, as its place in `table`: the nearest
        grid point's, those outside the grid held to its edge."""
        rows, cols = self.shape
        scale = np.float32(1 / self.step)
        col = ((points[:, 0] + np.float32(self.half_x)) * scale + np.float32(0.5)).astype(np.intp)
        row = ((points[:, 1] + np.float32(self.half_y)) * scale + np.float32(0.5)).astype(np.intp)
        np.clip(col, 0, cols - 1, out=col)
        np.clip(row, 0, rows - 1, out=row)
        row *= cols
        row += col
        return row

    def at(self, points: Points) -> NDArray[np.float32]:
        """The motion's size and its square's slopes across and down under each of `points`:
        three rows, a column a point (`take`, many times quicker than indexing by an array)."""
        out: NDArray[np.float32] = self.table.take(self.cells(points), axis=1)
        return out


def _field(figure: int, half_x: float, half_y: float, step: float,
           z: NDArray[np.float64]) -> Field:  # fmt: skip
    peak = float(np.abs(z).max()) or 1.0
    z = z / peak
    slope_y, slope_x = np.gradient(z * z, step, step)
    table = np.stack([np.abs(z).ravel(), slope_x.ravel(), slope_y.ravel()])
    return Field(figure, half_x, half_y, step, (z.shape[0], z.shape[1]),
                 np.ascontiguousarray(table, np.float32))  # fmt: skip


def open_field(figure: int, half_x: float, half_y: float, step: float = GRID_STEP) -> Field:
    """`figure`'s field with no rim (R11.6) over a box `half_x` × `half_y` each way from the
    centre, its modes carried on out and multiplied by sqrt(r) from EVEN_FROM out, so the outer
    rings are as strong as the inner; the largest motion 1."""
    cols, rows = (round(2 * h / step) + 1 for h in (half_x, half_y))
    xs, ys = np.meshgrid(np.linspace(-half_x, half_x, cols), np.linspace(-half_y, half_y, rows))
    reach = math.ceil(math.hypot(half_x, half_y))
    z = motion(figure, xs, ys, False, reach) * np.sqrt(np.maximum(np.hypot(xs, ys), EVEN_FROM))
    return _field(figure, half_x, half_y, 2 * half_x / (cols - 1), z)


def disc_field(figure: int, cells: int = DISC_GRID) -> Field:
    """`figure`'s field on a plate with its rim (the mini player's, R15.3): over the disc's square,
    `cells` across, its largest motion inside the disc 1."""
    g = np.linspace(-1.0, 1.0, cells)
    xs, ys = np.meshgrid(g, g)
    z = motion(figure, xs, ys, True, 1)
    inside = np.hypot(xs, ys) <= 1.0
    z = z / (float(np.abs(z[inside]).max()) or 1.0)
    return _field(figure, 1.0, 1.0, 2.0 / (cells - 1), z)


class Fields:
    """The fields of the figures drawn, made when first wanted and the last KEPT_FIELDS kept, for
    one size: a rimless box (`box`, its halves rounded up to BOX_STEP so a few pixels' resize
    makes none anew) or the disc (`box` None)."""

    def __init__(self) -> None:
        self._box: tuple[float, float] | None = None
        self._disc = True
        self._kept: OrderedDict[int, Field] = OrderedDict()

    def of(self, figure: int, box: tuple[float, float] | None) -> Field:
        """`figure`'s field for the plate `box` (the sand's halves) or the disc (None)."""
        rounded = None
        if box is not None:  # never none across: an item not yet sized has a field to read
            rounded = tuple(max(1, math.ceil(h / BOX_STEP)) * BOX_STEP for h in box)
        if (rounded is None) != self._disc or rounded != self._box:
            self._kept.clear()
            self._box, self._disc = rounded, rounded is None  # type: ignore[assignment]
        if figure not in self._kept:
            if rounded is None:
                self._kept[figure] = disc_field(figure)
            else:
                self._kept[figure] = open_field(figure, rounded[0], rounded[1])
            while len(self._kept) > KEPT_FIELDS:
                self._kept.popitem(last=False)
        self._kept.move_to_end(figure)
        return self._kept[figure]


# ---------- where it is drawn ----------


@dataclass(frozen=True)
class Place:
    """Where the sand is drawn: the plate's centre (`cx`, `cy`) and its radius in pixels (`unit`),
    the box the sand lives in, each half in the plate's radius (`box`; None for the disc), the
    grains it holds, and a grain's side in pixels."""

    cx: float
    cy: float
    unit: float
    box: tuple[float, float] | None
    count: int
    grain: float


def grain_count(width: float, height: float, sand: str = SAND) -> int:
    """The grains a window `width` × `height` holds at `sand`'s density (R11.6.3), MOST at most:
    about 54,000 at Medium in 1280 × 800, 48,000 of them in the view over the bar."""
    density = DENSITY.get(sand, DENSITY[SAND])
    return min(MOST, max(0, int(density * max(0.0, width) * max(0.0, height))))


def place(view_width: float, view_height: float, window_width: float, window_height: float,
          sand: str = SAND) -> Place:  # fmt: skip
    """Now Playing's (R11.6): the plate in the view's middle, its radius UNIT_SHARE of the window's
    shorter side, the sand in a box the window's size round it (so the view grown at rest finds
    sand there, R11.4.2), as many grains as `grain_count` says, each `sand`'s size."""
    unit = max(1.0, UNIT_SHARE * min(window_width, window_height))
    box = (max(window_width, view_width) / 2 / unit, max(window_height, view_height) / 2 / unit)
    return Place(view_width / 2, view_height / 2, unit, box,
                 grain_count(window_width, window_height, sand),
                 GRAIN.get(sand, GRAIN[SAND]))  # fmt: skip


def disc_place(width: float, height: float) -> Place:
    """The mini player's plate (R15.3): a disc filling the item's square, DISC_GRAINS grains."""
    return Place(width / 2, height / 2, max(1.0, min(width, height) / 2), None, DISC_GRAINS,
                 DISC_GRAIN)  # fmt: skip


# ---------- the sand (R11.6.2) ----------


def shaking(loud: float, kick: float, rim: bool) -> float:
    """How hard a step hops the sand: from QUIET_HOP in silence to LOUD_HOP at full `loud`ness,
    KICK times `kick` (0 to 1) harder, TIGHTER for the mini player's plate (`rim`)."""
    hop = (QUIET_HOP + (LOUD_HOP - QUIET_HOP) * min(1.0, max(0.0, loud))) * (1 + KICK * kick)
    return hop * (TIGHTER if rim else 1.0)


class Sand:
    """The grains, their places in the plate's radius (x, y rows, y down), each one's kind (its
    size and brightness, GRAINS) and how hard it hops (LOOSE of them LOOSE_HOP times), on a plate
    `box` (None: the disc), shaken by `generator`."""

    def __init__(self, box: tuple[float, float] | None, generator: np.random.Generator) -> None:
        self.box = box
        self.random = generator
        self.points = np.zeros((0, 2), np.float32)
        self.kinds = np.zeros(0, np.intp)
        self.hops = np.zeros(0, np.float32)

    def __len__(self) -> int:
        return len(self.points)

    def anywhere(self, count: int) -> Points:
        """`count` places spread evenly over the plate."""
        if self.box is None:
            a = self.random.uniform(0.0, 2 * math.pi, count)
            r = np.sqrt(self.random.uniform(0.0, 1.0, count)) * DISC_EDGE
            return np.stack([r * np.sin(a), -r * np.cos(a)], axis=1).astype(np.float32)
        hx, hy = self.box
        xs, ys = self.random.uniform(-hx, hx, count), self.random.uniform(-hy, hy, count)
        return np.stack([xs, ys], axis=1).astype(np.float32)

    def near_lines(self, count: int, field: Field) -> Points:
        """`count` places as settled sand lies (`settle` shakes them after): most near the still
        lines of `field`, the nearer the likelier, STRAYS of them anywhere."""
        strays = round(count * STRAYS)
        found = [self.anywhere(strays)]
        wanted = count - strays
        while wanted > 0:
            tried = self.anywhere(max(1000, wanted * 8))
            amplitude = field.at(tried)[0]
            keep = self.random.random(len(tried)) < np.exp(-((amplitude / NEAR) ** 2))
            kept = tried[keep][:wanted]
            found.append(kept)
            wanted -= len(kept)
        return np.concatenate(found).astype(np.float32)

    def resize(self, count: int, box: tuple[float, float] | None, field: Field) -> None:
        """The sand made `count` grains on the plate `box`: the grains past the count let go (the
        last first), new ones placed near `field`'s lines, and those outside the box brought in."""
        self.box = box
        have = len(self.points)
        if count < have:
            self.points, self.kinds, self.hops = (
                self.points[:count],
                self.kinds[:count],
                self.hops[:count],
            )
        elif count > have:
            new = count - have
            self.points = np.concatenate([self.points, self.near_lines(new, field)])
            self.kinds = np.concatenate([self.kinds, np.arange(have, count) % len(GRAINS)])
            loose = np.where(self.random.random(new) < LOOSE, LOOSE_HOP, 1.0).astype(np.float32)
            self.hops = np.concatenate([self.hops, loose])
        self._keep_in()

    def _keep_in(self) -> None:
        """Grains off the plate brought back: into the disc along their radius, or mirrored back
        over the box's edge they crossed."""
        p = self.points
        if self.box is None:
            r = np.hypot(p[:, 0], p[:, 1])
            out = r > DISC_EDGE
            if out.any():
                p[out] *= (DISC_EDGE / r[out])[:, None]
            return
        for axis, half in enumerate(self.box):
            v = p[:, axis]
            np.copyto(v, 2 * half - v, where=v > half)
            np.copyto(v, -2 * half - v, where=v < -half)
            np.clip(v, -half, half, out=v)

    def step(self, field: Field, seconds: float, hop: float) -> None:
        """The sand shaken for `seconds`, at STEPS steps a second, each step hopping `hop`: each
        grain slides down the plate's motion squared and is pulled towards the nearest line where
        the plate moves, then hops at random as hard as the plate moves under it. A frame's steps
        are taken in at most two at a time, the slide scaled with them and the hop with their
        square root, so a frame's time, not its count, sets how far the sand goes."""
        steps = max(0.0, seconds) * STEPS
        if not len(self.points) or steps <= 0:
            return
        count = max(1, math.ceil(steps / 2))
        each = steps / count
        for _ in range(count):
            self._one(field, each, hop)
        self._keep_in()

    def _one(self, field: Field, steps: float, hop: float) -> None:
        x, y = self.points[:, 0], self.points[:, 1]
        amplitude, slope_x, slope_y = field.at(self.points)
        norm = np.hypot(slope_x, slope_y)
        norm += np.float32(1e-6)
        # down the slope: SLIDE a step where it is gentle, less where steep; PULL more off a line
        slide = np.float32(SLIDE * steps) / np.maximum(norm, np.float32(1.0))
        slide += (amplitude > STILL) * np.float32(PULL * steps) / norm
        slope_x *= slide
        slope_y *= slide
        x -= slope_x
        y -= slope_y
        size = amplitude + np.float32(HOP_FLOOR)
        size *= self.hops
        size *= np.float32(hop * math.sqrt(12 * steps))
        # each hop uniform with a normal's spread: many steps add up to a normal's, and it costs
        # a quarter as much to draw
        for v in (x, y):
            noise = self.random.random(len(v), np.float32)
            noise -= np.float32(0.5)
            noise *= size
            v += noise
        if self.box is None:  # the rim: kept in at each step, as nothing passes it
            self._keep_in()

    def settle(self, field: Field, steps: int, hop: float) -> None:
        """`steps` steps on `field`, as `step` takes them: the tour's still moment, a new size."""
        for _ in range(steps):
            self._one(field, 1.0, hop)
        self._keep_in()


class Plate:
    """What a Cymatic view keeps from frame to frame (R11.6): the figure (`Leader`, or `Cycle`
    while `cycle` isn't None, R11.6.5), the loudness followed (radial's `Follower`), the bass
    onsets and their kick, the fields (`Fields`) and the sand on them (`Sand`), on a plate with its
    rim (`rim`, the mini player's) or none."""

    def __init__(self, rim: bool = False, seed: int = 7) -> None:
        self.rim = rim
        self.leader = Leader()
        self.cycle: Cycle | None = None
        self.follower = Follower()
        self.onsets = Onsets()
        self.kick = 0.0
        self.time = 0.0
        self.fields = Fields()
        self.sand = Sand(None if rim else (1.0, 1.0), np.random.default_rng(seed))
        self.place: Place | None = None
        self._settled = False

    @property
    def figure(self) -> int:
        return self.cycle.figure if self.cycle is not None else self.leader.figure

    def set_cycle(self, on: bool, interval: float = CYCLE) -> None:
        """Cycle pattern checked or not (R11.6.5), each figure held `interval` seconds: checked,
        the cycle starts at the figure on screen (an interval already running keeps its count,
        each turn now `interval` long); unchecked, the music picks the figure again from the one
        on screen."""
        if on and self.cycle is None:
            self.cycle = Cycle(self.figure, interval)
        elif on and self.cycle is not None:
            self.cycle.interval = interval if interval > 0 else CYCLE
        elif not on and self.cycle is not None:
            self.leader = Leader(self.cycle.figure)
            self.cycle = None

    @property
    def loud(self) -> float:
        return self.follower.value

    def field(self) -> Field:
        """The figure's field at the plate's size."""
        return self.fields.of(self.figure, self.sand.box)

    def set_place(self, where: Place) -> None:
        """The plate laid out at a new size: its sand made as many grains as `where` holds, on a
        box of its size."""
        self.place = where
        self.sand.box = where.box
        self.sand.resize(where.count, where.box, self.field())
        if len(self.sand) and not self._settled:  # the first sand, shaken as settled sand looks
            self.sand.settle(self.field(), SETTLE, shaking(0.7, 0.0, self.rim))
            self._settled = True

    def advance(self, levels: NDArray[np.float32], samples: NDArray[np.float32] | None,
                rate: int, seconds: float) -> None:  # fmt: skip
        """A frame `seconds` after the last: the bands at `levels` (A5.2), `samples` heard (frames
        × channels) at `rate` Hz, or None for silence. The figure follows the leading pitch class,
        or the cycle (R11.6.5), the loudness and the kick move on, and the sand is shaken for the
        frame's time."""
        seconds = max(0.0, seconds)
        self.time += seconds
        before = self.figure
        if self.cycle is not None:
            self.cycle.feed(seconds)
        else:
            self.leader.feed(leading(chroma(samples, rate)), seconds)
        self.follower.follow(loudness(samples), seconds)
        self.kick *= math.exp(-seconds * math.log(3) / KICK_FADE)
        if self.onsets.feed(bass(levels), self.time):
            self.kick = 1.0
        if self.figure != before:
            self.kick = max(self.kick, CHANGE_KICK)
        if self.place is not None:
            self.sand.step(self.field(), seconds, shaking(self.loud, self.kick, self.rim))

    def hold(self, figure: int, loud: float = 0.7, kick: float = 0.0) -> None:
        """A still moment, for the tour (A1.6): the sand placed afresh on `figure`'s lines and
        settled at `loud`ness, as the mockups draw it (its screens are paused: nothing is heard),
        or shaken by `kick` too, as just after a beat (HEARD, N20's music heard); a cycle running
        starts again from it."""
        self.leader = Leader(figure % 12)
        if self.cycle is not None:
            self.cycle = Cycle(figure, self.cycle.interval)
        self.follower.value = loud
        self.kick = kick
        if self.place is not None:
            count = len(self.sand)
            self.sand.resize(0, self.sand.box, self.field())
            self.sand.resize(count, self.sand.box, self.field())
            self.sand.settle(self.field(), SETTLE * 2, shaking(loud, kick, self.rim))


# ---------- a frame ----------


VERTEX = np.dtype([("x", "<f4"), ("y", "<f4"), ("rgba", "u1", (4,))])  # the scene graph's


@cache
def _palette(stops: tuple[Rgb, ...]) -> NDArray[np.uint32]:
    """Every grain's colour, premultiplied RGBA bytes read as one number, SHADES from the top to
    the foot for each kind of GRAINS at its brightness: shade × kinds + kind."""
    rgb = colours(np.linspace(0.0, 1.0, SHADES).astype(np.float32), 1.0, stops)[:, :3]
    out = np.empty((SHADES, len(GRAINS), 4), np.uint8)
    for kind, (_, alpha) in enumerate(GRAINS):
        out[:, kind, :3] = np.round(rgb * alpha)
        out[:, kind, 3] = round(alpha * 255)
    flat: NDArray[np.uint32] = out.reshape(-1, 4).view(np.uint32).reshape(-1)
    return flat


def grain_colours(
    points: Points, kinds: NDArray[np.intp], stops: Sequence[Rgb]
) -> NDArray[np.uint32]:
    """Each grain's colour (premultiplied RGBA bytes, read as one number): its angle round the
    centre from the top, mirrored, so the top is the gradient's start and the foot its end down
    both sides (as radial.round_places), at its kind's brightness (GRAINS)."""
    if not len(points):
        return np.zeros(0, np.uint32)
    turn = np.abs(np.arctan2(points[:, 0], -points[:, 1]))
    turn *= np.float32(SHADES / math.pi)
    shade = np.minimum(turn.astype(np.intp), SHADES - 1)
    shade *= len(GRAINS)
    shade += kinds
    out: NDArray[np.uint32] = _palette(tuple(tuple(c) for c in stops))[shade]
    return out


def rgba_of(packed: NDArray[np.uint32]) -> NDArray[np.uint8]:
    """Colours read as one number each (`grain_colours`'s) as rows of their RGBA bytes."""
    out: NDArray[np.uint8] = np.ascontiguousarray(packed, np.uint32).view(np.uint8).reshape(-1, 4)
    return out


def grain_vertices(points: Points, kinds: NDArray[np.intp], where: Place,
                   stops: Sequence[Rgb]) -> NDArray[np.void]:  # fmt: skip
    """The grains as VERTEX rows, each a square two triangles (six rows) at the plate's centre
    and radius, its side its kind's share of the grain's, in its colour (premultiplied)."""
    count = len(points)
    if not count:
        return np.zeros(0, VERTEX)
    sizes = np.array([size / 2 for size, _ in GRAINS], np.float32) * np.float32(where.grain)
    half = sizes[kinds]
    x = points[:, 0] * np.float32(where.unit)
    x += np.float32(where.cx)
    y = points[:, 1] * np.float32(where.unit)
    y += np.float32(where.cy)
    left, right, top, foot = x - half, x + half, y - half, y + half
    words = np.empty((count, 6, 3), np.uint32)  # x and y as floats, then the colour
    xy = words.view(np.float32)
    for i, (xs, ys) in enumerate(((left, top), (right, top), (left, foot),
                                  (right, top), (right, foot), (left, foot))):  # fmt: skip
        xy[:, i, 0], xy[:, i, 1] = xs, ys
    words[:, :, 2] = grain_colours(points, kinds, stops)[:, None]
    out: NDArray[np.void] = words.reshape(-1).view(VERTEX)
    return out


def _round(cx: float, cy: float, radius: float, count: int = STEPS_ROUND) -> Points:
    a = np.arange(count) * (2 * math.pi / count)
    return np.stack([cx + radius * np.sin(a), cy - radius * np.cos(a)], axis=1).astype(np.float32)


def _rgba(rgb: Sequence[int], alpha: float) -> NDArray[np.uint8]:
    return np.array([*rgb[:3], round(min(1.0, max(0.0, alpha)) * 255)], np.uint8)


def _bands(cx: float, cy: float, radii: Sequence[float], rings: Sequence[NDArray[np.uint8]],
           ) -> tuple[Points, NDArray[np.uint8]]:  # fmt: skip
    """Triangles from the centre out through `radii` (the first 0), each ring's colour
    `rings[i]`, blended between: a fan, then a band of two triangles a step between each ring."""
    pieces: list[Points] = []
    tints: list[NDArray[np.uint8]] = []
    i = np.arange(STEPS_ROUND)
    j = np.roll(i, -1)
    centre = np.array([[cx, cy]], np.float32)
    for k in range(1, len(radii)):
        outer = _round(cx, cy, radii[k])
        if k == 1:
            pieces.append(np.stack([np.repeat(centre, STEPS_ROUND, 0), outer[i], outer[j]],
                                   axis=1).reshape(-1, 2))  # fmt: skip
            tints.append(np.tile(np.stack([rings[0], rings[1], rings[1]]), (STEPS_ROUND, 1)))
        else:
            inner = _round(cx, cy, radii[k - 1])
            pieces.append(np.stack([inner[i], outer[i], inner[j], outer[i], outer[j], inner[j]],
                                   axis=1).reshape(-1, 2))  # fmt: skip
            a, b = rings[k - 1], rings[k]
            tints.append(np.tile(np.stack([a, b, a, b, b, a]), (STEPS_ROUND, 1)))
    return np.concatenate(pieces).astype(np.float32), np.concatenate(tints)


def backdrop(
    where: Place, view_height: float, stops: Sequence[Rgb]
) -> tuple[Points, NDArray[np.uint8]]:
    """What is drawn behind the sand: for Now Playing's plate a soft glow in the gradient's
    middle colour, GLOW at the centre fading to nothing at GLOW_REACH of the view's height; for the
    disc its faint disc (DISC_GLOW, violet to cyan) and its thin rim (R15.3)."""
    rgb = colours(np.array([0.0, 0.5], np.float32), 1.0, stops)[:, :3]
    cyan, middle = rgb[0], rgb[1]
    if where.box is not None:
        reach = GLOW_REACH * view_height
        return _bands(where.cx, where.cy, (0.0, reach), (_rgba(middle, GLOW), _rgba(middle, 0.0)))
    r = where.unit
    xy, rgba = _bands(where.cx, where.cy, (0.0, r * DISC_GLOW_AT, r),
                      (_rgba(middle, DISC_GLOW[0]), _rgba(middle, DISC_GLOW[1]),
                       _rgba(cyan, DISC_GLOW[2])))  # fmt: skip
    inner, outer = (
        _round(where.cx, where.cy, r - RIM_WIDTH / 2),
        _round(where.cx, where.cy, r + RIM_WIDTH / 2),
    )
    i = np.arange(STEPS_ROUND)
    j = np.roll(i, -1)
    rim = np.stack([inner[i], outer[i], inner[j], outer[i], outer[j], inner[j]], axis=1)
    white = np.tile(_rgba((255, 255, 255), RIM_ALPHA), (6 * STEPS_ROUND, 1))
    return np.concatenate([xy, rim.reshape(-1, 2)]), np.concatenate([rgba, white])


def vertices(plate: Plate, view_height: float, stops: Sequence[Rgb]) -> NDArray[np.void]:
    """A frame as VERTEX rows, triangles back to front, premultiplied as the scene graph takes
    them: the plate's `backdrop`, then the grains (`grain_vertices`); none before the plate has a
    place."""
    if plate.place is None:
        return np.zeros(0, VERTEX)
    back_xy, back_rgba = backdrop(plate.place, view_height, stops)
    back = np.zeros(len(back_xy), VERTEX)
    back["x"], back["y"] = back_xy[:, 0], back_xy[:, 1]
    alpha = back_rgba[:, 3:4].astype(np.float32) / 255
    back["rgba"][:, :3] = np.round(back_rgba[:, :3] * alpha)
    back["rgba"][:, 3] = back_rgba[:, 3]
    grains = grain_vertices(plate.sand.points, plate.sand.kinds, plate.place, stops)
    return np.concatenate([back, grains])


def splat(plate: Plate, size: tuple[int, int], ratio: float,
          stops: Sequence[Rgb]) -> NDArray[np.uint8]:  # fmt: skip
    """The grains put into an image `size` (in the item's pixels) at the display's pixel `ratio`,
    premultiplied RGBA rows, for Qt Quick's software renderer: each grain a square of whole pixels
    its kind's size, in its colour, the later over the earlier; the rest transparent."""
    width, height = (max(1, math.ceil(v * ratio)) for v in size)
    image = np.zeros((height, width, 4), np.uint8)
    where = plate.place
    sand = plate.sand
    if where is None or not len(sand):
        return image
    packed = grain_colours(sand.points, sand.kinds, stops)
    pixels = image.view(np.uint32).reshape(height, width)
    sizes = np.array([s for s, _ in GRAINS], np.float32)[sand.kinds % len(GRAINS)]
    sides = np.maximum(1, np.rint(where.grain * sizes * ratio)).astype(np.intp)
    x = np.floor((where.cx + sand.points[:, 0] * where.unit) * ratio - sides / 2 + 0.5)
    y = np.floor((where.cy + sand.points[:, 1] * where.unit) * ratio - sides / 2 + 0.5)
    x, y = x.astype(np.intp), y.astype(np.intp)
    for dy in range(int(sides.max())):
        for dx in range(int(sides.max())):
            on = (dx < sides) & (dy < sides)
            px, py = x[on] + dx, y[on] + dy
            inside = (px >= 0) & (px < width) & (py >= 0) & (py < height)
            pixels[py[inside], px[inside]] = packed[on][inside]
    return image
