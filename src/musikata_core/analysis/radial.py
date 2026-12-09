"""The radial analyzers (R11.5 to R11.5.2, A5.7): the spectrum of what is playing now round a ring
in the middle of the view. Each band (A5.2) is a ray out from just beyond the ring, low to high
clockwise from the top as the mini player's Disc's rays are, as long as its level, in its colour
along the gradient at RAY_ALPHA; a smooth curve runs through the rays' tips (Catmull-Rom through
their distances from the centre, sampled), each stretch coloured from one ray's colour to the
next's; a faint glow fills the room between the ring and the curve; and the ring's middle glows,
the brighter the louder the music. The ring itself moves in one of four ways (`KINDS`): breath (one
circle whose size follows the loudness, two fading echoes of the sizes just before), wave (even
ripples round it over a fainter second wave of fewer ripples, both turning slowly, taller the
louder), scope (the last SCOPE_SECONDS of the samples, mirrored left to right, wrapped round it)
and ripple (rings born at the centre on a bass onset, `Onsets`, each growing out to the rays and
fading over RIPPLE_LIFE).

The loudness (`loudness`) is the RMS of the newest LOUD_SIZE samples in dB below full scale, its
LOUD_RANGE_DB under full scale mapped to 0 to 1, followed (`Follower`) rising fast (ATTACK) and
falling slowly (FALL a second), as the bands rise at once and fall at a set rate (A5.2), so the
ring doesn't jitter.

Everything is plain NumPy over a `Layout` (`place`: the ring's radius from the window, R11.5.1,
the rays' reach from the view's size): `parts` gives what a frame draws, `vertices` makes it the
triangles of the scene graph's one geometry node, coloured per vertex (A5.3); the view paints the
same parts where Qt Quick renders in software. `Motion` keeps what moves from frame to frame: the
loudness and its echoes, the waves' turn, the scope's samples, the ripples. The lengths are the
mockup sketch's (drafts/170/sheet.py), drawn round a ring of DESIGN pixels' radius, scaled with
the ring."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from .spectrum import HIGH, LOW, mono

KINDS = ("breath", "wave", "scope", "ripple")  # R11.5.2's four rings
# no ring and no middle glow: the rays round Radial cymatic's sand plate, which takes the ring's
# place (R15.3, cymaticitem.py)
PLATE = "plate"
RING_SHARE = 0.2  # R11.5.1: the ring is a fifth of the window's shorter side across
DESIGN = 80.0  # the sketch's ring radius: every length below is at it
GAP = 14.0  # the rays start this far beyond the ring
EDGE_SHARE = 0.06  # a full band's ray ends this share of the view's shorter side from its edge
EDGE_LEAST = 12.0  # and at least this many pixels from it
STUB = 3.0  # a ray's length with nothing heard
RAY_WIDTH = 2.2
RAY_ROOM = 0.45  # a ray is at most this share of the room between two rays' starts
RAY_ALPHA = 0.75  # R11.5: the rays at 75 %, under a full-bright curve
CURVE_WIDTH = 2.6
SAMPLES = 384  # the curve's points round the whole circle, about
GLOW_IN, GLOW_OUT = 0.13, 0.03  # the faint glow between the ring and the curve, at each end
MIDDLE = 0.95  # the middle's glow reaches this share of the ring's radius
MIDDLE_QUIET, MIDDLE_LOUD = 0.12, 0.55  # its brightness in silence and at full loudness
STEPS = 128  # the steps round a whole circle of a ring
SCALE_LEAST, SCALE_MOST = 0.4, 2.0  # the sketch's lengths scaled at least and at most

# breath: the ring's radius from the loudness, and its two echoes, ECHO seconds apart
BREATH_QUIET, BREATH_SPAN = 0.72, 0.26  # shares of the ring's radius
RING_WIDTH = 3.0
ECHO = 0.12
ECHO_ALPHAS = (0.5, 0.25)
ECHO_WIDTH = 1.5
# wave: ripples round the ring, a fainter second wave of fewer under it, both turning slowly
WAVE = (8, 0.86, 0.015, 0.085, 0.25)  # ripples, radius, height quiet, more loud, turn (rad/s)
UNDER = (5, 0.84, 0.01, 0.06, -0.15)
UNDER_ALPHA, UNDER_WIDTH = 0.45, 1.5
# scope: the last few hundredths of a second, wrapped round the right half and mirrored
SCOPE_SECONDS = 0.04
SCOPE_POINTS = 240  # a half's
SCOPE_RADIUS, SCOPE_HEIGHT, SCOPE_GAIN = 0.8, 0.15, 1.8
SCOPE_WIDTH = 2.2
# ripple: rings born at the centre on a bass onset, growing out to the rays and fading
RIPPLE_LIFE = 1.0  # seconds
RIPPLE_FROM = 0.08  # a ring's radius at its birth, a share of the ring's
RIPPLE_ALPHA, RIPPLE_WIDTH = 0.9, 2.0
# the loudness
LOUD_SIZE = 2048  # samples
LOUD_RANGE_DB = 42.0
ATTACK = 0.05  # seconds: how fast the followed loudness rises to a louder one
FALL = 0.8  # a second: how fast it falls
# the bass onsets (R11.5.2): the bands under BASS_HZ rising ABOVE over their average of the last
# WINDOW seconds, at least FLOOR, at most one every LEAST seconds
BASS_HZ = 150.0
WINDOW = 1.0
ABOVE = 0.1  # 6 dB, as the bands' levels have 60 dB from 0 to 1 (A5.2)
FLOOR = 0.15
LEAST = 0.25

Rgb = tuple[int, int, int]
Points = NDArray[np.float32]  # (n, 2) rows of x, y


@dataclass(frozen=True)
class Layout:
    """Where a frame is drawn: the centre (`cx`, `cy`), the ring's `radius`, where the rays start
    (`start`) and how much a full band adds to a ray's `stub` (`reach`), and `k`, the sketch's
    lengths scaled to this ring."""

    cx: float
    cy: float
    radius: float
    start: float
    stub: float
    reach: float
    k: float


def place(width: float, height: float, across: float, edge: float | None = None) -> Layout:
    """The layout of a view `width` × `height` whose ring is `across` pixels across (R11.5.1: a
    fifth of the window's shorter side), centred in it, a full band's ray ending `edge` pixels from
    its nearer edge (by default EDGE_SHARE of its shorter side, EDGE_LEAST at least)."""
    radius = max(0.0, across / 2)
    k = min(SCALE_MOST, max(SCALE_LEAST, radius / DESIGN))
    side = max(0.0, min(width, height))
    margin = edge if edge is not None else max(EDGE_LEAST, EDGE_SHARE * side)
    start = radius + GAP * k
    stub = STUB * k
    reach = max(0.0, side / 2 - margin - start - stub)
    return Layout(width / 2, height / 2, radius, start, stub, reach, k)


def ring_across(width: float, height: float) -> float:
    """The ring's size across for a window `width` × `height` (R11.5.1): 160 at 1280 × 800."""
    return RING_SHARE * max(0.0, min(width, height))


def angles(count: int) -> NDArray[np.float64]:
    """Each of `count` rays' angle (radians, clockwise from the right as the screen's y grows
    down): the first at the top, the rest clockwise, evenly, as the Disc's (R15.3)."""
    return (-math.pi / 2 + np.arange(count) * (2 * math.pi / count)).astype(np.float64)


def band_places(count: int) -> NDArray[np.float32]:
    """Each band's place along the gradient (0 to 1), low to high, evenly spaced (as the bars'
    colours are, spectrumitem.bar_colours)."""
    if count < 2:
        return np.zeros(count, np.float32)
    return np.linspace(0.0, 1.0, count, dtype=np.float32)


def round_places(count: int) -> NDArray[np.float32]:
    """The gradient's place at each of `count` points round a ring from the top clockwise,
    mirrored: cyan at the top, the gradient's end at the foot, the two sides alike, so it has no
    seam."""
    share = np.arange(count, dtype=np.float32) / max(1, count)
    places: NDArray[np.float32] = (2 * np.minimum(share, 1 - share)).astype(np.float32)
    return places


def lengths(levels: NDArray[np.float32], lay: Layout) -> NDArray[np.float32]:
    """Each ray's end, out from the centre: its stub and its level's share of the reach."""
    level = np.clip(np.asarray(levels, np.float32), 0.0, 1.0)
    out: NDArray[np.float32] = (lay.start + lay.stub + level * lay.reach).astype(np.float32)
    return out


def rays(levels: NDArray[np.float32], lay: Layout) -> NDArray[np.float32]:
    """Each band's ray as a line (x0, y0, x1, y1), from just beyond the ring out to its end."""
    count = len(levels)
    if not count:
        return np.zeros((0, 4), np.float32)
    a = angles(count)
    cos, sin = np.cos(a), np.sin(a)
    end = lengths(levels, lay)
    return np.stack(
        [
            lay.cx + lay.start * cos,
            lay.cy + lay.start * sin,
            lay.cx + end * cos,
            lay.cy + end * sin,
        ],
        axis=1,
    ).astype(np.float32)


def ray_width(count: int, lay: Layout) -> float:
    """A ray's width: RAY_WIDTH at the sketch's size, narrower when the rays are close."""
    if count < 1:
        return 0.0
    return float(min(RAY_WIDTH * lay.k, RAY_ROOM * 2 * math.pi * lay.start / count))


def per_stretch(count: int) -> int:
    """The curve's points between two rays' tips: about SAMPLES round the whole circle."""
    return max(2, math.ceil(SAMPLES / max(1, count)))


def curve(levels: NDArray[np.float32], lay: Layout) -> tuple[Points, NDArray[np.float32]]:
    """The closed smooth curve through the rays' tips (R11.5): their distances from the centre
    joined by a Catmull-Rom spline, `per_stretch` points from each tip towards the next, never
    inside the rays' starts; and each point's place along the gradient, from one ray's to the
    next's (from the highest back to the lowest on the last stretch)."""
    count = len(levels)
    if not count:
        return np.zeros((0, 2), np.float32), np.zeros(0, np.float32)
    ends = lengths(levels, lay).astype(np.float64)
    sub = per_stretch(count)
    u = np.arange(sub, dtype=np.float64) / sub
    p0, p1 = np.roll(ends, 1)[:, None], ends[:, None]
    p2, p3 = np.roll(ends, -1)[:, None], np.roll(ends, -2)[:, None]
    r = 0.5 * (
        2 * p1
        + (p2 - p0) * u
        + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u**2
        + (3 * p1 - p0 - 3 * p2 + p3) * u**3
    )
    r = np.maximum(r, lay.start).reshape(-1)
    a = (angles(count)[:, None] + u * (2 * math.pi / count)).reshape(-1)
    points = np.stack([lay.cx + r * np.cos(a), lay.cy + r * np.sin(a)], axis=1)
    places = band_places(count).astype(np.float64)
    following = np.roll(places, -1)
    along = (places[:, None] + (following - places)[:, None] * u).reshape(-1)
    return points.astype(np.float32), along.astype(np.float32)


def circle(lay: Layout, radius: NDArray[np.float64] | float, count: int = STEPS) -> Points:
    """A closed ring of `count` points round the centre from the top clockwise, each at its
    `radius` (one for all, or one each)."""
    a = angles(count)
    r = np.broadcast_to(np.asarray(radius, np.float64), a.shape)
    return np.stack([lay.cx + r * np.cos(a), lay.cy + r * np.sin(a)], axis=1).astype(np.float32)


@dataclass(frozen=True)
class Stroke:
    """A closed line round the centre: its points, each one's place along the gradient, its
    alpha and its width."""

    points: Points
    places: NDArray[np.float32]
    alpha: float
    width: float


def ring_stroke(lay: Layout, radius: NDArray[np.float64] | float, alpha: float, width: float,
                count: int = STEPS) -> Stroke:  # fmt: skip
    """A ring as a stroke, coloured round it as `round_places` says."""
    return Stroke(circle(lay, radius, count), round_places(count), alpha, width)


# ---------- the loudness ----------


def loudness(samples: NDArray[np.float32] | None) -> float:
    """How loud the newest LOUD_SIZE `samples` (frames × channels, or one channel) are: their RMS
    in dB below full scale, LOUD_RANGE_DB under it mapped to 0 to 1; 0 for none."""
    if samples is None or not len(samples):
        return 0.0
    tail = mono(np.asarray(samples, np.float32))[-LOUD_SIZE:]
    rms = float(np.sqrt(np.mean(np.square(tail, dtype=np.float64))))
    db = 20 * math.log10(max(rms, 1e-9))
    return min(1.0, max(0.0, (db + LOUD_RANGE_DB) / LOUD_RANGE_DB))


class Follower:
    """The loudness drawn: rising to a louder one fast (most of the way in ATTACK seconds) and
    falling to a quieter one at FALL a second."""

    def __init__(self, attack: float = ATTACK, fall: float = FALL) -> None:
        self.attack, self.fall = attack, fall
        self.value = 0.0

    def follow(self, found: float, seconds: float) -> float:
        """The value after a frame `seconds` long that found `found`."""
        seconds = max(0.0, seconds)
        if found > self.value:
            share = 1.0 if self.attack <= 0 else min(1.0, seconds / self.attack)
            self.value += (found - self.value) * share
        else:
            self.value = max(found, self.value - self.fall * seconds)
        return self.value


# ---------- the bass onsets (radial ripple) ----------


def bass(levels: NDArray[np.float32]) -> float:
    """The low bands' level: the mean of the bands under BASS_HZ (the lowest one at least), the
    bands spaced logarithmically from LOW to HIGH (A5.2)."""
    count = len(levels)
    if not count:
        return 0.0
    under = math.ceil(count * math.log(BASS_HZ / LOW) / math.log(HIGH / LOW))
    return float(np.mean(np.asarray(levels[: max(1, under)], np.float32)))


class Onsets:
    """Radial ripple's beats (R11.5.2): fed the low bands' level and the time each frame, it says
    a ring starts when the level rises ABOVE over its average of the last WINDOW seconds, is FLOOR
    at least, and the last ring started LEAST seconds ago or more. Music with no clear beat stays
    near its average and starts few or none."""

    def __init__(self) -> None:
        self._seen: deque[tuple[float, float]] = deque()
        self._last = -math.inf

    def feed(self, level: float, now: float) -> bool:
        """Whether a ring starts at `now` (seconds), the low bands at `level`."""
        while self._seen and self._seen[0][0] < now - WINDOW:
            self._seen.popleft()
        average = sum(v for _, v in self._seen) / len(self._seen) if self._seen else level
        self._seen.append((now, level))
        if level >= FLOOR and level - average >= ABOVE and now - self._last >= LEAST:
            self._last = now
            return True
        return False


# ---------- what moves from frame to frame ----------


def scope_wave(samples: NDArray[np.float32] | None, rate: int) -> NDArray[np.float32]:
    """The last SCOPE_SECONDS of `samples` at `rate` Hz, mixed to mono, oldest first, as
    SCOPE_POINTS values (linearly resampled); none for no samples."""
    if samples is None or not len(samples) or rate <= 0:
        return np.zeros(0, np.float32)
    tail = mono(np.asarray(samples, np.float32))[-max(2, round(SCOPE_SECONDS * rate)) :]
    at = np.linspace(0.0, len(tail) - 1, SCOPE_POINTS)
    return np.interp(at, np.arange(len(tail)), tail).astype(np.float32)


def generated_wave() -> NDArray[np.float32]:
    """A scope's wave as the sketch draws one, for the tour (A1.6): a few sines together."""
    t = np.linspace(0.0, math.pi, SCOPE_POINTS)
    wave = 0.55 * np.sin(7 * t) + 0.3 * np.sin(19 * t + 1) + 0.15 * np.sin(41 * t + 2)
    out: NDArray[np.float32] = (wave / SCOPE_GAIN).astype(np.float32)
    return out


class Motion:
    """What moves a radial analyzer's ring from frame to frame (R11.5.2): the loudness followed
    and its last moments (breath's echoes), the time (the waves' turn), the scope's last samples,
    and radial ripple's onsets and the rings they started. `kind` is which ring is drawn."""

    def __init__(self, kind: str = "breath") -> None:
        self.kind = kind if kind in (*KINDS, PLATE) else KINDS[0]
        self.time = 0.0
        self.follower = Follower()
        self._past: deque[tuple[float, float]] = deque()
        self.wave = np.zeros(0, np.float32)
        self.onsets = Onsets()
        self.ripples: list[float] = []  # when each ring started

    @property
    def loud(self) -> float:
        return self.follower.value

    def advance(self, levels: NDArray[np.float32], samples: NDArray[np.float32] | None,
                rate: int, seconds: float) -> None:  # fmt: skip
        """A frame `seconds` after the last: the bands at `levels`, `samples` heard (frames ×
        channels) at `rate` Hz, or None for silence."""
        self.time += max(0.0, seconds)
        self.follower.follow(loudness(samples), seconds)
        self._past.append((self.time, self.loud))
        while len(self._past) > 2 and self._past[1][0] <= self.time - 2 * ECHO - 0.1:
            self._past.popleft()
        if samples is not None and len(samples):
            self.wave = scope_wave(samples, rate)
        if self.onsets.feed(bass(levels), self.time):
            self.ripples.append(self.time)
        self.ripples = [t for t in self.ripples if self.time - t < RIPPLE_LIFE]

    def echo(self, ago: float) -> float:
        """The loudness drawn `ago` seconds before now (the oldest kept, when it goes back less)."""
        when = self.time - ago
        found = self._past[0][1] if self._past else self.loud
        for t, v in self._past:
            if t > when:
                break
            found = v
        return found

    def hold(self) -> None:
        """A still moment as the sketch draws it, for the tour (A1.6): its screens are paused, so
        nothing is heard."""
        self.time = 10.0
        self.follower.value = 0.85
        self._past = deque([(self.time - 2 * ECHO, 0.3), (self.time - ECHO, 0.6),
                            (self.time, 0.85)])  # fmt: skip
        self.wave = generated_wave()
        self.ripples = [self.time - share * RIPPLE_LIFE for share in (0.15, 0.45, 0.8)]

    def strokes(self, lay: Layout) -> list[Stroke]:
        """The ring drawn now, as the strokes of its kind, back to front."""
        r, k = lay.radius, lay.k
        if self.kind == "breath":
            out = [
                ring_stroke(lay, r * (BREATH_QUIET + BREATH_SPAN * self.echo(ECHO * (i + 1))),
                            alpha, ECHO_WIDTH * k)
                for i, alpha in reversed(list(enumerate(ECHO_ALPHAS)))
            ]  # fmt: skip
            out.append(ring_stroke(lay, r * (BREATH_QUIET + BREATH_SPAN * self.loud), 1.0,
                                   RING_WIDTH * k))  # fmt: skip
            return out
        if self.kind == "wave":
            a = angles(STEPS * 2) + math.pi / 2  # from the top
            out = []
            for (ripples, at, quiet, more, turn), alpha, width in (
                (UNDER, UNDER_ALPHA, UNDER_WIDTH),
                (WAVE, 1.0, RING_WIDTH),
            ):
                height = quiet + more * self.loud
                radius = r * (at + height * np.cos(ripples * (a - turn * self.time)))
                out.append(ring_stroke(lay, radius, alpha, width * k, STEPS * 2))
            return out
        if self.kind == "scope":
            return [scope_stroke(lay, self.wave)]
        if self.kind == PLATE:
            return []
        return [
            ring_stroke(lay, r * RIPPLE_FROM + (lay.start - r * RIPPLE_FROM) * (1 - (1 - age) ** 2),
                        RIPPLE_ALPHA * (1 - age), RIPPLE_WIDTH * k)
            for age in sorted((min(1.0, (self.time - t) / RIPPLE_LIFE) for t in self.ripples),
                              reverse=True)
        ]  # fmt: skip


def scope_stroke(lay: Layout, wave: NDArray[np.float32]) -> Stroke:
    """Radial scope's ring (R11.5.2): `wave` wrapped round the right half from the top down and
    mirrored onto the left, pinched to the ring at the top and the foot so the halves meet; a
    plain ring with no wave."""
    count = 2 * SCOPE_POINTS
    share = np.arange(count, dtype=np.float64) / count
    mirrored = 1 - np.abs(2 * share - 1)  # 0 at the top, 1 at the foot, the same both sides
    if len(wave) >= 2:
        value = np.interp(mirrored * (len(wave) - 1), np.arange(len(wave)), wave)
    else:
        value = np.zeros(count)
    pinch = np.sin(math.pi * mirrored) ** 0.3
    height = np.clip(value * SCOPE_GAIN, -1.0, 1.0) * pinch
    radius = lay.radius * (SCOPE_RADIUS + SCOPE_HEIGHT * height)
    return ring_stroke(lay, radius, 1.0, SCOPE_WIDTH * lay.k, count)


# ---------- a frame ----------


@dataclass(frozen=True)
class Parts:
    """What a frame draws, back to front: the middle's glow (`middle`, its brightness), the
    faint glow out to the curve, the rays and their places along the gradient, the curve and its
    places, and the ring's strokes."""

    lay: Layout
    middle: float
    rays: NDArray[np.float32]
    ray_places: NDArray[np.float32]
    ray_width: float
    curve: Points
    curve_places: NDArray[np.float32]
    strokes: list[Stroke] = field(default_factory=list)


def parts(levels: NDArray[np.float32], motion: Motion, lay: Layout) -> Parts:
    """A frame of the bands at `levels` round the ring `motion` moves, laid out as `lay`."""
    points, places = curve(levels, lay)
    middle = MIDDLE_QUIET + (MIDDLE_LOUD - MIDDLE_QUIET) * motion.loud
    if motion.kind == PLATE:  # the plate's own disc is its middle
        middle = 0.0
    return Parts(lay, middle, rays(levels, lay), band_places(len(levels)),
                 ray_width(len(levels), lay), points, places, motion.strokes(lay))  # fmt: skip


def segments(lines: NDArray[np.float32], width: float) -> Points:
    """Lines `width` wide as triangles: six points a line; a line of no length makes six points
    on its start, drawing nothing, so each line keeps its six."""
    if not len(lines):
        return np.zeros((0, 2), np.float32)
    d = lines[:, 2:4] - lines[:, 0:2]
    length = np.hypot(d[:, 0], d[:, 1])
    normal = np.zeros_like(d)
    some = length > 0
    normal[some] = np.stack([-d[some, 1], d[some, 0]], axis=1) / length[some, None] * (width / 2)
    a, b = lines[:, 0:2] - normal, lines[:, 0:2] + normal
    c, e = lines[:, 2:4] - normal, lines[:, 2:4] + normal
    return np.stack([a, b, c, b, e, c], axis=1).reshape(-1, 2).astype(np.float32)


def ribbon(points: Points, width: float) -> tuple[Points, NDArray[np.intp]]:
    """A closed line through `points`, `width` wide, as triangles (the scene graph draws lines a
    pixel wide at most): each point moved out and in along its normal, the two sides joined by
    two triangles a stretch, six points a stretch; and the point each triangle's corner is of,
    for its colour."""
    count = len(points)
    if count < 2 or width <= 0:
        return np.zeros((0, 2), np.float32), np.zeros(0, np.intp)
    p = points.astype(np.float64)
    tangent = np.roll(p, -1, axis=0) - np.roll(p, 1, axis=0)
    norm = np.hypot(tangent[:, 0], tangent[:, 1])
    norm[norm == 0] = 1.0
    normal = np.stack([-tangent[:, 1], tangent[:, 0]], axis=1) / norm[:, None] * (width / 2)
    inner, outer = p - normal, p + normal
    i = np.arange(count)
    j = np.roll(i, -1)
    corners = np.stack([i, i, j, i, j, j], axis=1).reshape(-1)
    sides = np.stack([inner[i], outer[i], inner[j], outer[i], outer[j], inner[j]], axis=1)
    return sides.reshape(-1, 2).astype(np.float32), corners.astype(np.intp)


def colours(places: NDArray[np.float32], alpha: NDArray[np.float32] | float,
            stops: Sequence[Rgb]) -> NDArray[np.uint8]:  # fmt: skip
    """RGBA bytes at each place (0 to 1) along the gradient of `stops`, evenly spaced, each at
    its `alpha` (0 to 1): straight, not premultiplied."""
    count = len(places)
    out = np.empty((count, 4), np.uint8)
    if not count:
        return out
    rgb = np.array(list(stops) or [(255, 255, 255)], np.float64)
    if len(rgb) == 1:
        rgb = np.concatenate([rgb, rgb])
    at = np.clip(np.asarray(places, np.float64), 0.0, 1.0)
    where = np.linspace(0.0, 1.0, len(rgb))
    for c in range(3):
        out[:, c] = np.round(np.interp(at, where, rgb[:, c]))
    a = np.broadcast_to(np.clip(np.asarray(alpha, np.float64), 0.0, 1.0), (count,))
    out[:, 3] = np.round(a * 255)
    return out


def middle_glow(lay: Layout, brightness: float, stops: Sequence[Rgb],
                count: int = STEPS // 2) -> tuple[Points, NDArray[np.uint8]]:  # fmt: skip
    """The middle's glow as triangles: the gradient's middle colour at `brightness` at the
    centre, its start at half of that halfway out, nothing at MIDDLE of the ring's radius."""
    inner = circle(lay, lay.radius * MIDDLE * 0.5, count)
    outer = circle(lay, lay.radius * MIDDLE, count)
    centre = np.array([[lay.cx, lay.cy]], np.float32)
    i = np.arange(count)
    j = np.roll(i, -1)
    fan = np.stack([np.repeat(centre, count, axis=0), inner[i], inner[j]], axis=1).reshape(-1, 2)
    ring = np.stack([inner[i], outer[i], inner[j], outer[i], outer[j], inner[j]], axis=1)
    xy = np.concatenate([fan, ring.reshape(-1, 2)]).astype(np.float32)
    mid, start = (
        colours(np.array([0.5], np.float32), brightness, stops)[0],
        colours(np.array([0.0], np.float32), brightness * 0.5, stops)[0],
    )
    gone = start.copy()
    gone[3] = 0
    fan_rgba = np.tile(np.stack([mid, start, start]), (count, 1))
    ring_rgba = np.tile(np.stack([start, gone, start, gone, gone, start]), (count, 1))
    return xy, np.concatenate([fan_rgba, ring_rgba])


def between(lay: Layout, points: Points, places: NDArray[np.float32],
            stops: Sequence[Rgb]) -> tuple[Points, NDArray[np.uint8]]:  # fmt: skip
    """The faint glow filling the room between the ring and the curve (R11.5): two triangles
    from each of the curve's stretches in to the ring, GLOW_IN at the ring fading to GLOW_OUT at
    the curve, each in its place's colour."""
    count = len(points)
    if count < 2:
        return np.zeros((0, 2), np.float32), np.zeros((0, 4), np.uint8)
    p = points.astype(np.float64)
    a = np.arctan2(p[:, 1] - lay.cy, p[:, 0] - lay.cx)
    inner = np.stack([lay.cx + lay.radius * np.cos(a), lay.cy + lay.radius * np.sin(a)], axis=1)
    i = np.arange(count)
    j = np.roll(i, -1)
    xy = np.stack([inner[i], p[i], inner[j], p[i], p[j], inner[j]], axis=1).reshape(-1, 2)
    corner = np.stack([i, i, j, i, j, j], axis=1).reshape(-1)
    outside = np.tile(np.array([0, 1, 0, 1, 1, 0], bool), count)
    alpha = np.where(outside, GLOW_OUT, GLOW_IN).astype(np.float32)
    return xy.astype(np.float32), colours(places[corner], alpha, stops)


def vertices(frame: Parts, stops: Sequence[Rgb]) -> tuple[Points, NDArray[np.uint8]]:
    """The frame as triangles, back to front, and each corner's colour (straight RGBA): the
    middle's glow, the glow out to the curve, the rays at RAY_ALPHA, the curve full bright, then
    the ring's strokes."""
    pieces = [middle_glow(frame.lay, frame.middle, stops),
              between(frame.lay, frame.curve, frame.curve_places, stops)]  # fmt: skip
    ray_xy = segments(frame.rays, frame.ray_width)
    pieces.append((ray_xy, colours(np.repeat(frame.ray_places, 6), RAY_ALPHA, stops)))
    curve_xy, corner = ribbon(frame.curve, CURVE_WIDTH * frame.lay.k)
    pieces.append((curve_xy, colours(frame.curve_places[corner], 1.0, stops)))
    for stroke in frame.strokes:
        xy, corner = ribbon(stroke.points, stroke.width)
        pieces.append((xy, colours(stroke.places[corner], stroke.alpha, stops)))
    return (
        np.concatenate([xy for xy, _ in pieces]).astype(np.float32),
        np.concatenate([rgba for _, rgba in pieces]),
    )
