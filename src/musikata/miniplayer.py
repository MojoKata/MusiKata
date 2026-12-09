"""The mini player (R15), as QML sees it: a mode of MusiKata's one window (A1.8). In mini-player
mode the window's full-size content is hidden and MiniPlayer.qml's shown in its place, bound to the
same Player bridge and models, its twelve layouts (R15.3) each a component loaded into it; Full-size
mode turns it back.

Mini-player mode comes from the bar's pop-out button, ⋮ › Mini-player mode, F6 and Ctrl+Shift+M
(R15.1); Full-size mode from its menu, F6 and Ctrl+Shift+M again; Ctrl+F6 steps through full size
and the twelve layouts in turn, in its menu's order (`cycled`). Neither touches the player:
playback never stops. The window's × closes MusiKata in either mode, and MusiKata opens again in
the mode, and the layout, it closed in (`show`), each kept in the shared settings' `window` and
`mini_player` (A2.10).

Each mode has its own place (R15.2). Full size keeps its size and place as last left unmaximized,
and whether it was maximized (`full_place`); the mini mode a place per layout, of which only the
layout last shown gives its position: Ctrl+F6 opens the next one where that one was, at its own
size (`opening_place`, #148). The window's flags (`mode_flags`) and its size limits change with
the mode: frameless in the mini mode, with the full-size window's own otherwise
(titlebar.flags_for). Each mode has its own pin (#146): Stay on top (`on_top_in`), which keeps the
window above other windows, and All spaces, which puts it on every space (macOS) or desktop (Linux
on X11) through musikata.allspaces, where the platform Qt runs on can (`spaces_can`); both on in
the mini player and off at full size until switched. The pin steps through its four states on a
click (`pin_after`, `pin_state`), only off and on top where all spaces can't be set, and its tooltip
names the state (`pin_tip`). The mini player's pin is in its strip, its menu having each half as a
checkbox; full size's is in its title bar on every platform (`cycleFullPin`, #159). Each change to
the window is made with the GIL let go (musikata.windows, A1.3).

In the mini mode the window is its rounded card with a margin around it that holds the card's
shadow; a place is the card's, in the screen's pixels (`window_of`, `card_of`). It is moved by the
strip where × and the pin sit (`drag_strip`), once a press there is dragged past the platform's
distance, and resized from its edges, both by the system (`startSystemMove`, `startSystemResize`)
within its layout's limits (`Layout.least`, `Layout.most`); once it has stood still for SETTLE_MS it
snaps to the edges of the screen it is on (`snapped`), and its place is kept, per layout, with its
layout and its own pin, in the shared settings' `mini_player` (A2.10), written on the
thread that keeps the rest of them (Player.remember_mini). A place that is off every screen comes
back on (`on_screen`); a layout chosen takes its own kept size where the window is, keeping the
corner nearest its screen's (`switched`). Its menu's Move and Size move or resize it by the arrow
keys instead (R15.2, R18.2: what is done by dragging has another way), a step of STEP pixels or,
with Shift, FINE, snapping to its screen's edges as a drag does and held within its layout's limits
(`keyed`); Enter or Escape ends it.

Its right-click menus are windows of their own (a `Popup.Window`), which Qt sizes from their items
and the interface's scale doesn't reach, so their sizes are given at the scale (`menu_sizes`). Qt
holds such a window on the screen under its top left corner, the primary one when none is, so each
menu's place is worked out here, on the screen the window is on (`menu_place`), and each
tooltip's, which are windows of their own too (`menu_place`, `beside_place`).

Cover's and Analyzer's song and controls (R15.4) rest as Now Playing's 3D analyzer's do
(musikata.resting): shown on a mouse move over the window or a key press while the window is the
mini player, and for a moment when the song changes, only while it is active; at rest 2 seconds
after, unless a control or a menu holds them, and at once as the pointer leaves it or another
window becomes active; faded, at once with Reduce motion on.

What it says of the song (R15.3) is decided here: the line under the title, the Card's track line
and its artist, year and genre, the Remote's tooltip; with no song
playing it shows the last one, paused (R15.5), and play plays it again. The scroll wheel over it
changes the volume (`volume_after`, R15.4).

Its visuals (R15.5) are the full-size window's items (spectrumitem, analyzeritem, waveitem,
discitem, radialitem, cymaticitem), each stopping when it is hidden, its window minimized or
playback paused; `exposed` adds the window being covered, as far as Qt can tell: it follows the
window's expose events, which macOS sends when a window is wholly covered (by a full-screen window
among others); on X11, Wayland and Windows Qt reports a window hidden or minimized, never covered,
so there it draws on.

Everything decided is a plain function of plain data (docs/process/coding.md); the class is the
glue."""

from __future__ import annotations

import math
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QWindow

from musikata_core.settings import MINI_LAYOUT, MINI_LAYOUTS, Place
from musikata_core.settings import MiniPlayer as Kept
from musikata_core.settings import Window as KeptWindow

from . import allspaces, titlebar, windows
from .models import artist_text
from .nowplaying import SongInfo
from .resting import Rest
from .scaling import least_size

Rect = tuple[int, int, int, int]  # x, y, width, height
MARGIN = 14  # the window's room around its card for the card's shadow (R15.2)
SNAP = 16  # how near a screen's edge the card snaps to it, in pixels (R15.2)
GAP = 24  # a new or lost place's distance from its screen's corner
SHOWN = 40  # how much of the card a screen must show, each way, for its place to be on it
SETTLE_MS = 400  # how long the window stands still before it snaps and its place is kept
NOTCH = 120  # a wheel's notch, in Qt's eighths of a degree
VOLUME_STEP = 0.05  # the volume a notch changes (R15.4)
STEP, FINE = 10, 1  # what an arrow key moves or resizes it by, and with Shift (R15.2, R18.2)
KEYS = ("left", "right", "up", "down")
STRIP = 38  # the strip along the top that moves the window, in the card's pixels (R15.2, M03)
STRIP_END = 40  # its width at the right end of Strip's and Remote's one row
FULL_SIZE = (1280, 800)  # the full-size window's size until it has one of its own (Main.qml's)
FULL_LEAST = (960, 600)  # the smallest the full-size window can be (R6.1)
LARGEST = 16_777_215  # Qt's largest window size (QWINDOWSIZE_MAX): no limit
# its right-click menus' sizes at 100 % (M02): their width, a row's height, the layouts' heading's,
# the padding at their ends and sides, the texts' sizes, the marks', the corners' radius
MENU = {"width": 236, "sleepWidth": 210, "row": 30, "heading": 22, "pad": 8, "side": 14,
        "text": 13, "note": 11, "small": 10, "tip": 12, "mark": 13, "markX": 26, "radius": 10,
        "rowRadius": 7, "inset": 6}  # fmt: skip


@dataclass(frozen=True)
class Layout:
    """One of R15.3's layouts: its setting's name, the name the menu shows, its default size, the
    smallest and largest it can be resized to, whether its song and controls fade out at rest
    (Cover, Analyzer: R15.4), and its corners' radius (M01, M05)."""

    name: str
    title: str
    size: tuple[int, int]
    least: tuple[int, int]
    most: tuple[int, int]
    fades: bool = False
    radius: int = 14


def disc_like(name: str, title: str) -> Layout:
    """The Disc, and the radial layouts laid out as it is (R15.3, M05, M06): its sizes and
    corners."""
    return Layout(name, title, (264, 320), (264, 320), (420, 510), radius=22)


LAYOUTS = (
    Layout("analyzer", "Analyzer", (496, 170), (360, 140), (1000, 420), fades=True),
    Layout("card", "Card", (300, 512), (300, 460), (420, 660), radius=18),
    Layout("cover", "Cover", (300, 300), (200, 200), (640, 640), fades=True, radius=16),
    Layout("details", "Details", (300, 240), (300, 240), (520, 280), radius=18),
    disc_like("disc", "Disc"),
    disc_like("radial_breath", "Radial breath"),
    disc_like("radial_cymatic", "Radial cymatic"),
    disc_like("radial_ripple", "Radial ripple"),
    disc_like("radial_scope", "Radial scope"),
    disc_like("radial_wave", "Radial wave"),
    Layout("remote", "Remote", (346, 76), (346, 76), (500, 76)),
    Layout("strip", "Strip", (576, 76), (480, 76), (1000, 76)),
)
# the settings' names, in R15.3's order: its titles' alphabetical order, as its menu lists them
assert tuple(lay.name for lay in LAYOUTS) == MINI_LAYOUTS
assert [lay.title for lay in LAYOUTS] == sorted(lay.title for lay in LAYOUTS)


def layout_named(name: str) -> Layout:
    """The layout of that name; the default (Card) for a name it doesn't have."""
    for lay in LAYOUTS:
        if lay.name == name:
            return lay
    return layout_named(MINI_LAYOUT)


def scaled(layout: Layout, scale: float) -> Layout:
    """The layout at the interface's scale (R18.3, `scaling.Zoom`): its sizes in the window's
    pixels, its corners' radius as QML draws it, in its own."""
    if scale == 1:
        return layout

    def times(size: tuple[int, int]) -> tuple[int, int]:
        return round(size[0] * scale), round(size[1] * scale)

    return replace(
        layout, size=times(layout.size), least=times(layout.least), most=times(layout.most)
    )


def fitted(layout: Layout, width: int, height: int) -> tuple[int, int]:
    """A size held within the layout's limits."""
    return (
        max(layout.least[0], min(layout.most[0], width)),
        max(layout.least[1], min(layout.most[1], height)),
    )


def window_of(card: Rect, margin: int = MARGIN) -> Rect:
    """The window around a card: the card with the shadow's `margin` (MARGIN, at the interface's
    scale) on every side."""
    x, y, w, h = card
    return x - margin, y - margin, w + 2 * margin, h + 2 * margin


def card_of(window: Rect, margin: int = MARGIN) -> Rect:
    """The card inside a window (`window_of` undone)."""
    x, y, w, h = window
    return x + margin, y + margin, w - 2 * margin, h - 2 * margin


def overlap(a: Rect, b: Rect) -> tuple[int, int]:
    """How much of `a` and `b` overlap, across and down (0 when they don't)."""
    across = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    down = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, across), max(0, down)


def area_of(card: Rect, areas: Sequence[Rect]) -> Rect:
    """The screen area (of `areas`, the primary first) that shows most of the card; the one
    nearest it when none does."""
    if not areas:
        return card
    shown = [overlap(card, a) for a in areas]
    best = max(range(len(areas)), key=lambda i: shown[i][0] * shown[i][1])
    if shown[best][0] * shown[best][1] > 0:
        return areas[best]
    cx, cy = card[0] + card[2] / 2, card[1] + card[3] / 2

    def distance(a: Rect) -> float:
        dx = max(a[0] - cx, 0, cx - (a[0] + a[2]))
        dy = max(a[1] - cy, 0, cy - (a[1] + a[3]))
        return dx * dx + dy * dy

    return min(areas, key=distance)


def inside(card: Rect, area: Rect) -> Rect:
    """The card moved the least that puts it wholly inside the area; one larger than it, at its
    top left."""
    x, y, w, h = card
    x = max(area[0], min(x, area[0] + area[2] - w))
    y = max(area[1], min(y, area[1] + area[3] - h))
    return x, y, w, h


def corner(size: tuple[int, int], area: Rect) -> Rect:
    """A card of `size` GAP in from the bottom right corner of the area, as M02 shows it, and
    wholly inside it."""
    w, h = size
    return inside((area[0] + area[2] - GAP - w, area[1] + area[3] - GAP - h, w, h), area)


def default_place(layout: Layout, area: Rect) -> Rect:
    """A layout's place when it has none kept: at its default size, in the area's (the primary
    screen's) bottom right corner (`corner`)."""
    return corner(layout.size, area)


def on_screen(card: Rect, areas: Sequence[Rect]) -> Rect:
    """The card where it is, when a screen shows SHOWN pixels of it each way (all of it, when it
    is smaller); otherwise (a screen unplugged, a resolution changed, a hand edit) in the primary
    screen's corner (`corner`), keeping its size."""
    for area in areas:
        across, down = overlap(card, area)
        if across >= min(SHOWN, card[2]) and down >= min(SHOWN, card[3]):
            return card
    return corner((card[2], card[3]), areas[0]) if areas else card


def snapped(card: Rect, areas: Sequence[Rect], distance: int = SNAP) -> Rect:
    """The card snapped to the edges of the screen it is on (R15.2): an edge within `distance`
    of the area's same edge is moved onto it, the left before the right and the top before the
    bottom."""
    if not areas:
        return card
    ax, ay, aw, ah = area_of(card, areas)
    x, y, w, h = card
    if abs(x - ax) <= distance:
        x = ax
    elif abs(ax + aw - (x + w)) <= distance:
        x = ax + aw - w
    if abs(y - ay) <= distance:
        y = ay
    elif abs(ay + ah - (y + h)) <= distance:
        y = ay + ah - h
    return x, y, w, h


def switched(card: Rect, size: tuple[int, int], areas: Sequence[Rect]) -> Rect:
    """Where a layout chosen goes: at `size`, where the card was, keeping the corner of it nearest
    its screen's same corner (a card snapped to the bottom right stays there as it grows), and
    wholly on that screen."""
    x, y, w, h = card
    nw, nh = size
    area = area_of(card, areas) if areas else card
    left, right = x - area[0], area[0] + area[2] - (x + w)
    top, bottom = y - area[1], area[1] + area[3] - (y + h)
    nx = x + w - nw if right < left else x
    ny = y + h - nh if bottom < top else y
    return inside((nx, ny, nw, nh), area) if areas else (nx, ny, nw, nh)


def place_for(layout: Layout, kept: Mapping[str, Place], areas: Sequence[Rect]) -> Rect:
    """Where a layout opens: its kept place, its size held within its limits, back on a screen
    when it is off every one (`on_screen`); its default place when none is kept."""
    if layout.name in kept:
        x, y, w, h = kept[layout.name]
        w, h = fitted(layout, w, h)
        return on_screen((x, y, w, h), areas)
    return default_place(layout, areas[0]) if areas else (0, 0, *layout.size)


def opening_place(
    layout: Layout, last: str, kept: Mapping[str, Place], areas: Sequence[Rect]
) -> Rect:
    """Where the mini player opens at `layout` when `last` is the layout it last showed (R15.2:
    it keeps one position, and a size per layout): the last one's place, back on a screen when it
    is off every one, taking the layout's own kept size, or its default, as a layout chosen does
    (`switched`); `place_for` when it is the same layout or the last one has no place kept."""
    if last == layout.name or last not in kept:
        return place_for(layout, kept, areas)
    x, y, w, h = kept[last]
    own = kept.get(layout.name)
    size = fitted(layout, own[2], own[3]) if own is not None else layout.size
    return switched(on_screen((x, y, w, h), areas), size, areas)


def mode_flags(mini: bool, platform: str, on_top: bool) -> Qt.WindowType:
    """The window's flags in a mode (R15.2): frameless in the mini mode, the full-size window's own
    otherwise (`titlebar.flags_for`); kept above other windows while `on_top`, that mode's own Stay
    on top (`on_top_in`), is on."""
    flags = (
        Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        if mini
        else titlebar.flags_for(platform)
    )
    return flags | Qt.WindowType.WindowStaysOnTopHint if on_top else flags


def on_top_in(mini: bool, mini_on_top: bool, full_on_top: bool) -> bool:
    """The Stay on top a mode takes (R15.2): each mode keeps its own, the mini player's and full
    size's. All spaces is taken the same way."""
    return mini_on_top if mini else full_on_top


def spaces_can(platform_name: str) -> bool:
    """Whether a window can be put on every space or desktop (R15.2) on the platform Qt names
    (QGuiApplication.platformName): macOS ("cocoa") and Linux on X11 ("xcb"); not Windows, Linux
    on Wayland, whose compositors give an app no way, or Qt's offscreen platform."""
    return platform_name in ("cocoa", "xcb")


def spaces_word(platform_name: str) -> str:
    """What the platform calls the screens a window can be on all of (R15.2): Linux's desktops,
    macOS's spaces (the word used where neither can)."""
    return "desktops" if platform_name == "xcb" else "spaces"


PIN_STATES = ("off", "top", "top_spaces", "spaces")  # the pin's, in the order a click steps (M04)
PIN_ICONS = {"off": "pin", "top": "pinTop", "top_spaces": "pinTopSpaces", "spaces": "pinSpaces"}


def pin_state(on_top: bool, all_spaces: bool, can: bool) -> str:
    """The pin's state (R15.2, M04), one of PIN_STATES, from a mode's Stay on top and All spaces;
    All spaces counted only where it `can` be set (`spaces_can`)."""
    spaces = all_spaces and can
    if on_top:
        return "top_spaces" if spaces else "top"
    return "spaces" if spaces else "off"


def pin_after(on_top: bool, all_spaces: bool, can: bool) -> tuple[bool, bool]:
    """Stay on top and All spaces after a click on the pin (R15.2): off, on top, on top and all
    spaces, all spaces, off again; where all spaces can't be set, off and on top in turn, All
    spaces left as it is (the shared settings may be another computer's too)."""
    if not can:
        return not on_top, all_spaces
    following = PIN_STATES[(PIN_STATES.index(pin_state(on_top, all_spaces, can)) + 1) % 4]
    return following in ("top", "top_spaces"), following in ("top_spaces", "spaces")


def pin_tip(state: str, word: str) -> str:
    """The pin's tooltip, naming its `state` (R15.2, M04) in the platform's `word`
    (`spaces_word`): "Pin: on top, all spaces"."""
    return {
        "off": "Pin: off",
        "top": "Pin: on top",
        "top_spaces": f"Pin: on top, all {word}",
        "spaces": f"Pin: all {word}",
    }[state]


def full_place(kept: Place | None, areas: Sequence[Rect]) -> Rect:
    """Where the full-size window goes (R15.2): its kept place, back on a screen when it is off
    every one (`on_screen`); with none kept, FULL_SIZE (held within the primary screen) in the
    middle of the primary screen."""
    if kept is not None:
        return on_screen(kept, areas)
    if not areas:
        return (0, 0, *FULL_SIZE)
    ax, ay, aw, ah = areas[0]
    w, h = min(FULL_SIZE[0], aw), min(FULL_SIZE[1], ah)
    return ax + (aw - w) // 2, ay + (ah - h) // 2, w, h


def cycled(mini: bool, layout: str) -> tuple[bool, str]:
    """Where Ctrl+F6 goes from the window's mode and the mini player's layout (R15.1): full size to
    the first layout, each layout to the next in its menu's order, the last back to full size (its
    layout kept)."""
    if not mini:
        return True, LAYOUTS[0].name
    following = LAYOUTS.index(layout_named(layout)) + 1
    if following >= len(LAYOUTS):
        return False, layout
    return True, LAYOUTS[following].name


def drag_strip(layout: str, width: float, height: float) -> Rect:
    """Where a press and drag moves the window, in the card's pixels (R15.2, M03): the strip
    where × and the pin sit, along the top, or at the right end of Strip's and Remote's one row.
    Everywhere else a press is the control's or the picture's own."""
    if layout in ("strip", "remote"):
        return round(width) - STRIP_END, 0, STRIP_END, round(height)
    return 0, 0, round(width), STRIP


def progress_path(width: float, height: float, radius: float, thick: float, share: float) -> str:
    """The progress line along the foot of a card `width` × `height` with corners of `radius`
    (R15.3): the band `thick` high along its foot, from its left to `share` (0 to 1) of its width,
    inside its rounded corners, as an SVG path; "" when none of it shows."""
    r = max(0.0, min(radius, width / 2, height / 2))
    to = width * max(0.0, min(1.0, share))

    def foot(x: float) -> float:  # the card's lower edge at x, round its corners
        corner = r - x if x < r else x - (width - r) if x > width - r else 0.0
        return height - r + math.sqrt(max(0.0, r * r - corner * corner)) if corner > 0 else height

    top = height - thick
    inset = r - math.sqrt(max(0.0, r * r - (r - thick) ** 2)) if r > thick else 0.0
    lo, hi = inset, min(to, width - inset)
    if hi <= lo or thick <= 0:
        return ""
    steps = [lo, *(x for x in (r * k / 8 for k in range(9)) if lo < x < hi)]
    steps += [x for x in (width - r + r * k / 8 for k in range(9)) if lo < x < hi]
    steps.append(hi)
    points = [(lo, top), (hi, top)] + [(x, foot(x)) for x in sorted(set(steps), reverse=True)]
    return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in points) + "Z"


def menu_sizes(scale: float) -> dict[str, float]:
    """The right-click menus' sizes (MENU) at the interface's scale (`scaling.Zoom`, R18.3): they
    are windows of their own, which the scale of the mini player's content doesn't reach."""
    return {name: size * scale for name, size in MENU.items()}


def menu_place(
    anchor: Rect,
    size: tuple[int, int],
    area: Rect,
    gap: int,
    above: bool = True,
    right: bool = True,
) -> tuple[int, int]:
    """Where a menu of `size` opens by `anchor` (what opened it: ⋮, or the pointer as a box of no
    size), both in the screens' pixels, wholly on `area`, the screen the window is on (R15.4):
    `gap` above it (below, when not `above`), its right end at the anchor's (its left at the
    anchor's left, when not `right`); at the other side or end where that doesn't fit and the
    other does, and held on the area where neither does. Qt places a menu that is a window of its
    own on the screen under its top left corner, the primary one when none is, so its place is
    given whole."""
    ax, ay, aw, ah = anchor
    w, h = size
    left, top, width, height = area

    def fits(start: int, length: int, lo: int, room: int) -> bool:
        return lo <= start and start + length <= lo + room

    ends = (ax + aw - w, ax) if right else (ax, ax + aw - w)
    x = next((e for e in ends if fits(e, w, left, width)), ends[0])
    sides = (ay - gap - h, ay + ah + gap) if above else (ay + ah + gap, ay - gap - h)
    y = next((t for t in sides if fits(t, h, top, height)), sides[0])
    x, y, _, _ = inside((x, y, w, h), area)
    return x, y


def beside_place(anchor: Rect, size: tuple[int, int], area: Rect, gap: int) -> tuple[int, int]:
    """Where a tooltip of `size` shows beside `anchor` (the Remote's, naming its song: M02), both
    in the screens' pixels, wholly on `area`, the screen the window is on: `gap` left of it, its
    top at the anchor's; right of it where there is no room at the left and there is at the right;
    held on the area where neither fits."""
    ax, ay, aw, _ = anchor
    w, h = size
    left = ax - gap - w
    x = left if left >= area[0] or ax + aw + gap + w > area[0] + area[2] else ax + aw + gap
    x, y, _, _ = inside((x, ay, w, h), area)
    return x, y


def keyed(
    card: Rect,
    mode: str,
    key: str,
    fine: bool,
    layout: Layout,
    areas: Sequence[Rect],
    distance: int = SNAP,
) -> Rect:
    """The card after an arrow key (`key`: left, right, up or down) while its menu's Move or Size
    (`mode`: "move", "size") is on (R15.2, R18.2): moved, or its right or bottom edge moved,
    STEP pixels (FINE when `fine`, Shift held), held within the `layout`'s limits. An edge moving
    towards its screen's same edge snaps onto it within `distance`, as a drag's does (`snapped`);
    one on it already goes past at the next key, onto a screen beside."""
    x, y, w, h = card
    step = FINE if fine else STEP
    dx = {"left": -step, "right": step}.get(key, 0)
    dy = {"up": -step, "down": step}.get(key, 0)
    area = area_of(card, areas) if areas else None
    if mode == "move":
        nx, ny = x + dx, y + dy
        if area is not None:
            ax, ay, aw, ah = area
            if dx < 0 and x != ax and abs(nx - ax) <= distance:
                nx = ax
            elif dx > 0 and x + w != ax + aw and abs(ax + aw - (nx + w)) <= distance:
                nx = ax + aw - w
            if dy < 0 and y != ay and abs(ny - ay) <= distance:
                ny = ay
            elif dy > 0 and y + h != ay + ah and abs(ay + ah - (ny + h)) <= distance:
                ny = ay + ah - h
        return nx, ny, w, h
    if mode != "size":
        return card
    nw, nh = w + dx, h + dy
    if area is not None:
        ax, ay, aw, ah = area
        if dx > 0 and x + w != ax + aw and abs(ax + aw - (x + nw)) <= distance:
            nw = ax + aw - x
        if dy > 0 and y + h != ay + ah and abs(ay + ah - (y + nh)) <= distance:
            nh = ay + ah - y
    return (x, y, *fitted(layout, nw, nh))


def volume_after(volume: float, delta: int) -> float:
    """The volume after the wheel turned `delta` eighths of a degree (Qt's angleDelta): up a
    VOLUME_STEP a notch, away from the user, and down towards them; held from 0 to 1."""
    return max(0.0, min(1.0, round(volume + delta / NOTCH * VOLUME_STEP, 4)))


def menu_layouts(current: str) -> list[dict[str, Any]]:
    """The right-click menu's layouts (M02), by name in R15.3's order: each its name, title, and
    whether it is the current one, checked."""
    return [
        {"name": lay.name, "title": lay.title, "checked": lay.name == current} for lay in LAYOUTS
    ]


def song_line(artist: str, album: str) -> str:
    """The line under the title (M01): Lumen Drift · Glass Harbor, each part when known."""
    return " · ".join(p for p in (artist, album) if p)


def tooltip_text(title: str, artist: str) -> str:
    """The Remote's tooltip, the song it doesn't name (M02): Signal Fires — Lumen Drift."""
    return " — ".join(p for p in (title, artist) if p)


def kicker_text(track: int | None, total: int | None, album: str) -> str:
    """The Card's line over the title (M01): Track 4 of 10 · Glass Harbor, each part when
    known."""
    where = ""
    if track:
        where = f"Track {track} of {total}" if total else f"Track {track}"
    return " · ".join(p for p in (where, album) if p)


def details_line(artist: str, year: int | None, genres: Sequence[str]) -> str:
    """The Card's line under the title (M01): Lumen Drift · 2019 · Electronic."""
    return " · ".join(p for p in (artist, str(year) if year else "", ", ".join(genres)) if p)


def card_words(c: sqlite3.Connection, song: int) -> dict[str, str]:
    """What the Card and Details say of the song with id `song` beyond the bar's words: the line
    over the title and the one under it; {} when the index no longer has it."""
    row = c.execute(
        "SELECT track, tracktotal, album, artist, year FROM song WHERE id = ?", (song,)
    ).fetchone()
    if row is None:
        return {}
    track, total, album, artist, year = row
    genres = [g for (g,) in c.execute(
        "SELECT genre FROM song_genre WHERE song_id = ? ORDER BY position", (song,)
    )]  # fmt: skip
    return {
        "kicker": kicker_text(track, total, album or ""),
        "details": details_line(artist_text(artist), year, genres),
    }


def screen_areas() -> list[Rect]:
    """Each screen's available area (the taskbars and panels left out), the primary first."""
    primary = QGuiApplication.primaryScreen()
    screens = QGuiApplication.screens()
    ordered = [primary, *(s for s in screens if s is not primary)] if primary else screens
    return [_rect(s.availableGeometry()) for s in ordered]


def _rect(r: QRect) -> Rect:
    return r.x(), r.y(), r.width(), r.height()


class MiniPlayer(QObject):
    """MusiKata's one window's mode, and the mini player as QML binds it (A1.8): whether the window
    is the mini player (`opened`), its layout and pin as `kept` (settings.MiniPlayer), kept again by
    `keep` (Player.remember_mini: on its thread); the mode it opens in, the full-size place and
    full size's own pin as `window_kept` (settings.Window), kept again by `keep_window`; and what it
    says of the song `player` (the Player bridge) shows, read through `read`. `attach` gives it the
    window; `areas` gives the screens' areas (`screen_areas`), `settle` the milliseconds the window
    stands still before its place is kept (and, in the mini mode, snapped). `qpa` is the platform
    Qt runs on (QGuiApplication.platformName's), which says whether All spaces can be set and in
    what words; `stick` puts a window on every space or not (allspaces.apply; tests give a fake)."""

    changed = Signal()  # the mode, the layout, either pin, exposed
    restChanged = Signal()  # Cover's and Analyzer's controls shown or at rest, and their fade:
    # apart from `changed`, whose `opened` Main.qml binds, so a hover or the focus never re-reads it
    songChanged = Signal()  # the song's words
    placeKept = Signal()  # the window's place snapped and kept: tests wait on it
    menuRequested = Signal()  # the tour opens its menu (M02), and the Menu key (R18.2)
    modeChanged = Signal(bool)  # the window turned into the mini player (True) or back

    def __init__(
        self,
        player: QObject,
        read: Callable[[], sqlite3.Connection] | None = None,
        kept: Kept | None = None,
        window_kept: KeptWindow | None = None,
        keep: Callable[..., object] | None = None,
        keep_window: Callable[..., object] | None = None,
        areas: Callable[[], list[Rect]] = screen_areas,
        settle: int = SETTLE_MS,
        platform: str = sys.platform,
        clock: Callable[[], float] = time.monotonic,
        motion: str = "system",
        qpa: str | None = None,
        stick: Callable[[QWindow, bool], object] = allspaces.apply,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        kept = kept if kept is not None else Kept()
        window_kept = window_kept if window_kept is not None else KeptWindow()
        self._player, self._read, self._keep, self._areas = player, read, keep, areas
        self._keep_window, self._platform = keep_window, platform
        self._layout = layout_named(kept.layout)
        self._scale = 1.0  # the interface's (R18.3): its sizes in the window's pixels
        self._on_top = kept.stay_on_top  # the mini player's Stay on top (R15.2)
        self._full_on_top = window_kept.stay_on_top  # full size's own
        self._spaces = kept.all_spaces  # the mini player's All spaces (R15.2)
        self._full_spaces = window_kept.all_spaces  # full size's own
        self._qpa = qpa if qpa is not None else QGuiApplication.platformName()
        self._stick = stick
        self._stuck = False  # the window put on every space, as last asked
        self._places: dict[str, Place] = dict(kept.places)
        self._opened = window_kept.mode == "mini"  # the window is the mini player
        self._full: Place | None = window_kept.place  # full size's place, unmaximized
        self._maximized = window_kept.maximized  # full size maximized
        self._exposed = False
        # Cover's and Analyzer's song and controls (R15.4), stirred only in the mini mode
        self.rest = Rest(clock, motion, listening=lambda: self._opened, parent=self)
        self.rest.changed.connect(self.restChanged)
        self.start_move: Callable[[], object] | None = None  # the drag strip's (tests give one)
        self._window: QWindow | None = None
        self._placing = False
        self._keying = ""  # its menu's Move or Size, on: "move", "size" (R15.2, R18.2)
        self._words: dict[str, Any] = {}
        self._last: dict[str, Any] = {}  # the song shown last, for when none is (R15.5)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(settle)
        self._timer.timeout.connect(self._settled)
        player.changed.connect(self._song_changed)  # type: ignore[attr-defined]

    # ---------- the window ----------

    def attach(self, window: QWindow) -> None:
        """MusiKata's window, once loaded and before it shows: its flags and limits for the mode
        it opens in, its moves, resizes and state followed, and its expose events watched."""
        self._window = window
        for signal in (window.xChanged, window.yChanged, window.widthChanged,
                       window.heightChanged):  # fmt: skip
            signal.connect(self._moved)
        window.visibilityChanged.connect(self._visibility)
        window.installEventFilter(self)
        self.rest.watch(window)
        self._frame(None)

    def detach(self) -> None:
        """The window going (a root opened in its place, MusiKata quitting): let go of, nothing
        changed in it."""
        self._timer.stop()
        self.rest.unwatch()
        window, self._window = self._window, None
        if window is not None:
            window.removeEventFilter(self)
            window.visibilityChanged.disconnect(self._visibility)
            for signal in (window.xChanged, window.yChanged, window.widthChanged,
                           window.heightChanged):  # fmt: skip
                signal.disconnect(self._moved)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is not self._window:
            return False
        kind = event.type()
        if kind in (QEvent.Type.Expose, QEvent.Type.Show, QEvent.Type.Hide,
                    QEvent.Type.WindowStateChange):  # fmt: skip
            self._update_exposed()
        return False

    def _update_exposed(self) -> None:
        w = self._window
        exposed = (
            self._opened
            and w is not None
            and w.isVisible()
            and w.isExposed()
            and w.visibility() != QWindow.Visibility.Minimized
        )
        if exposed != self._exposed:
            self._exposed = exposed
            self.changed.emit()

    def _frame(self, rect: Rect | None) -> None:
        """The window's flags and size limits for its mode, and its place `rect` (the window's,
        not the card's) when given: the limits let go of first, so the place is taken whole."""
        window = self._window
        if window is None:
            return
        flags = self._flags()
        if self._opened:
            limits = self._get_limits()
            least = limits["minimumWidth"], limits["minimumHeight"]
            most = limits["maximumWidth"], limits["maximumHeight"]
        else:
            least, most = least_size(FULL_LEAST, self._scale), (LARGEST, LARGEST)
        self._placing = True
        try:
            windows.set_limits(window, (0, 0), (LARGEST, LARGEST))
            if window.flags() != flags:
                windows.set_flags(window, flags)
            self._apply_spaces()  # a change of flags can make the system's window anew
            if rect is not None:
                windows.set_geometry(window, QRect(*rect))
            windows.set_limits(window, least, most)
        finally:
            self._placing = False

    def _place(self, card: Rect) -> None:
        """Puts the window around `card`, its moves not taken for the user's."""
        if self._window is None:
            return
        self._placing = True
        try:
            windows.set_geometry(self._window, QRect(*window_of(card, self._margin())))
        finally:
            self._placing = False

    def _card(self) -> Rect | None:
        if self._window is None:
            return None
        return card_of(_rect(self._window.geometry()), self._margin())

    def _lay(self) -> Layout:
        """The current layout at the interface's scale."""
        return scaled(self._layout, self._scale)

    def _margin(self) -> int:
        return round(MARGIN * self._scale)

    def set_scale(self, scale: float) -> None:
        """The interface's scale changed (Text size, R18.3): the mini player takes the new one at
        once, as large on the screen against its words as it was."""
        if scale == self._scale or scale <= 0:
            return
        card = self._card() if self._opened else None
        old, self._scale = self._scale, scale
        self.changed.emit()
        if card is None:  # full size: its smallest size grows above 150 % (R18.3)
            self._frame(None)
        else:
            ratio = scale / old
            w, h = fitted(self._lay(), round(card[2] * ratio), round(card[3] * ratio))
            areas = self._areas()
            moved = inside((card[0], card[1], w, h), area_of(card, areas)) if areas else (
                card[0], card[1], w, h)  # fmt: skip
            self._frame(window_of(moved, self._margin()))

    # ---------- the modes (R15.1) ----------

    def show(self) -> None:
        """Shows the window as MusiKata starts, in the mode it closed in: the mini player at its
        layout's place, or full size at its own, maximized when it was."""
        window = self._window
        if window is None:
            return
        if self._opened:
            self._song_changed()
            card = place_for(self._lay(), self._places, self._areas())
            self._frame(window_of(card, self._margin()))
            windows.show_as(window, QWindow.Visibility.Windowed)
        else:
            self._frame(full_place(self._full, self._areas()))
            shown = QWindow.Visibility.Maximized if self._maximized else QWindow.Visibility.Windowed
            windows.show_as(window, shown)
        self.modeChanged.emit(self._opened)

    @Slot()
    def open(self) -> None:
        """Mini-player mode (R15.1): the window turned into the current layout at its place, the
        full-size place and whether it was maximized kept for the way back; raised when it is the
        mini player already."""
        self._open(self._layout.name)

    def _open(self, last: str) -> None:
        """`open`, `last` the layout the mini player last showed: Ctrl+F6 opens the next one where
        that one was (`opening_place`)."""
        window = self._window
        if window is None:
            return
        if not self._opened:
            was = window.visibility()
            if was == QWindow.Visibility.Windowed:
                self._full, self._maximized = _rect(window.geometry()), False
            elif was in (QWindow.Visibility.Maximized, QWindow.Visibility.FullScreen):
                self._maximized = True
            self._timer.stop()
            self.rest.release()
            self._opened = True  # from here its moves and states are the mini player's
            if was != QWindow.Visibility.Windowed:
                windows.show_as(window, QWindow.Visibility.Windowed)
            self._song_changed()
            self.changed.emit()
            card = opening_place(self._lay(), last, self._places, self._areas())
            self._frame(window_of(card, self._margin()))
            self._update_exposed()
            self._remember_window(mode="mini", **self._full_fields())
            self.modeChanged.emit(True)
        window.raise_()
        window.requestActivate()

    @Slot()
    def full(self) -> None:
        """Full-size mode (R15.1): the window turned back, at its own place, maximized when it
        was; the mini player's place kept."""
        window = self._window
        if window is None or not self._opened:
            return
        self._timer.stop()
        self._keying = ""
        self._keep_place()
        self._opened = False
        self.changed.emit()
        self._frame(full_place(self._full, self._areas()))
        if self._maximized:
            windows.show_as(window, QWindow.Visibility.Maximized)
        self._update_exposed()
        self._remember_window(mode="full")
        self.modeChanged.emit(False)
        window.raise_()
        window.requestActivate()

    @Slot()
    def toggle(self) -> None:
        """F6 and Ctrl+Shift+M (R6.9): full size to the layout last used, and back."""
        if self._opened:
            self.full()
        else:
            self.open()

    @Slot()
    def cycle(self) -> None:
        """Ctrl+F6 (R6.9): full size, then each layout in turn, then full size again (`cycled`)."""
        mini, name = cycled(self._opened, self._layout.name)
        if not mini:
            self.full()
        elif self._opened:
            self.setLayout(name)
        else:
            last, self._layout = self._layout.name, layout_named(name)
            self._remember(layout=name)
            self._open(last)

    @Slot()
    def quit(self) -> None:
        """× (R15.1): MusiKata closes, as the full-size window's × closes it, in this mode; it
        opens in it again."""
        if self._window is not None:
            windows.close(self._window)

    def _full_fields(self) -> dict[str, object]:
        fields: dict[str, object] = {"maximized": self._maximized}
        if self._full is not None:
            x, y, w, h = self._full
            fields |= {"x": x, "y": y, "w": w, "h": h}
        return fields

    def _visibility(self, visibility: QWindow.Visibility) -> None:
        """The window shown: on every space again where its mode's All spaces is on (the system's
        window is made, or mapped, as it shows). The full-size window maximized or brought back by
        the user: kept (R15.2)."""
        if visibility != QWindow.Visibility.Hidden:
            self._apply_spaces()
        if self._opened or self._placing:
            return
        if visibility == QWindow.Visibility.Windowed:
            maximized = False
        elif visibility in (QWindow.Visibility.Maximized, QWindow.Visibility.FullScreen):
            maximized = True
        else:
            return
        if maximized != self._maximized:
            self._maximized = maximized
            self._remember_window(maximized=maximized)

    # ---------- the layout, Stay on top, the place (R15.2, R15.3) ----------

    @Slot(str)
    def setLayout(self, name: str) -> None:  # noqa: N802
        """A layout chosen from the menu: shown at its own kept size where the window is
        (`switched`), and kept."""
        if name not in MINI_LAYOUTS or name == self._layout.name:
            return
        self._keep_place()
        layout = layout_named(name)
        kept = self._places.get(name)
        lay = scaled(layout, self._scale)
        size = fitted(lay, kept[2], kept[3]) if kept is not None else lay.size
        card = self._card()
        self._layout = layout
        self.rest.release()  # what was under the pointer is the other layout's
        self.changed.emit()
        if self._opened and card is not None:
            self._frame(window_of(switched(card, size, self._areas()), self._margin()))
        self._remember(layout=name)
        if self._opened:
            self._keep_place()

    @Slot()
    def cyclePin(self) -> None:  # noqa: N802
        """A click on the pin (R15.2, M04): the mini player's Stay on top and All spaces to the
        pin's next state (`pin_after`), the window with them while it is the mini player, and each
        that changed kept."""
        on_top, spaces = pin_after(self._on_top, self._spaces, self.can_spaces)
        if on_top != self._on_top:
            self.toggleStayOnTop()
        if spaces != self._spaces:
            self.toggleAllSpaces()

    @Slot()
    def cycleFullPin(self) -> None:  # noqa: N802
        """A click on full size's pin, in its title bar (R15.2, #159): full size's own Stay on top
        and All spaces to the pin's next state (`pin_after`), the window with them while it is
        full size, and each that changed kept."""
        on_top, spaces = pin_after(self._full_on_top, self._full_spaces, self.can_spaces)
        if on_top != self._full_on_top:
            self.toggleFullStayOnTop()
        if spaces != self._full_spaces:
            self.toggleFullAllSpaces()

    @Slot()
    def toggleStayOnTop(self) -> None:  # noqa: N802
        """The mini player's menu's On top (R15.2), and the pin's half: the mini player's flipped,
        the window's flags with it while it is the mini player, and kept."""
        self._on_top = not self._on_top
        self.changed.emit()
        if self._opened:
            self._set_flags()
        self._remember(stay_on_top=self._on_top)

    @Slot()
    def toggleAllSpaces(self) -> None:  # noqa: N802
        """The mini player's menu's All spaces (R15.2), and the pin's other half: the mini
        player's flipped, the window with it while it is the mini player, and kept."""
        self._spaces = not self._spaces
        self.changed.emit()
        if self._opened:
            self._apply_spaces()
        self._remember(all_spaces=self._spaces)

    @Slot()
    def toggleFullStayOnTop(self) -> None:  # noqa: N802
        """Full size's pin's half (R15.2): its own On top flipped, the window's flags with it
        while it is full size, and kept in the shared settings' `window`."""
        self._full_on_top = not self._full_on_top
        self.changed.emit()
        if not self._opened:
            self._set_flags()
        self._remember_window(stay_on_top=self._full_on_top)

    @Slot()
    def toggleFullAllSpaces(self) -> None:  # noqa: N802
        """Full size's pin's other half (R15.2): its own All spaces flipped, the window with it
        while it is full size, and kept in the shared settings' `window`."""
        self._full_spaces = not self._full_spaces
        self.changed.emit()
        if not self._opened:
            self._apply_spaces()
        self._remember_window(all_spaces=self._full_spaces)

    @property
    def can_spaces(self) -> bool:
        """Whether All spaces can be set where MusiKata runs (`spaces_can`)."""
        return spaces_can(self._qpa)

    def _flags(self) -> Qt.WindowType:
        """The window's flags in its mode, with that mode's own Stay on top."""
        on_top = on_top_in(self._opened, self._on_top, self._full_on_top)
        return mode_flags(self._opened, self._platform, on_top)

    def _set_flags(self) -> None:
        if self._window is not None:
            windows.set_flags(self._window, self._flags())
            self._apply_spaces()

    def _apply_spaces(self) -> None:
        """The window on every space while its mode's All spaces is on, where it can be: asked
        again each time (the system's window may have been made anew), and taken back once when
        it goes off."""
        if self._window is None or not self.can_spaces:
            return
        on = on_top_in(self._opened, self._spaces, self._full_spaces)
        if on or self._stuck:
            self._stick(self._window, on)
            self._stuck = on

    def _moved(self) -> None:
        if not self._placing:
            self._timer.start()

    def _settled(self) -> None:
        """The window stood still: in the mini mode snapped to its screen's edges (R15.2), then
        kept; full size, its place kept while it isn't maximized."""
        window = self._window
        if window is None:
            return
        if not self._opened:
            if window.isVisible() and window.visibility() == QWindow.Visibility.Windowed:
                place = _rect(window.geometry())
                if place != self._full:
                    self._full = place
                    self._remember_window(**self._full_fields())
                self.placeKept.emit()
            return
        card = self._card()
        if card is None:
            return
        w, h = fitted(self._lay(), card[2], card[3])
        snap = snapped((card[0], card[1], w, h), self._areas())
        if snap != card:
            self._place(snap)
        self._keep_place()
        self.placeKept.emit()

    def _keep_place(self) -> None:
        """The current layout's place, as the window is now, kept when it changed."""
        card = self._card()
        if not self._opened or card is None or card[2] < 1 or card[3] < 1:
            return
        if self._places.get(self._layout.name) != card:
            self._places[self._layout.name] = card
            x, y, w, h = card
            self._remember(places={self._layout.name: {"x": x, "y": y, "w": w, "h": h}})

    def _remember(self, **fields: object) -> None:
        if self._keep is not None:
            self._keep(**fields)

    def _remember_window(self, **fields: object) -> None:
        if self._keep_window is not None:
            self._keep_window(**fields)

    # ---------- Move and Size, by the keys (R15.2, R18.2) ----------

    @Slot(str)
    def startKeys(self, mode: str) -> None:  # noqa: N802
        """Its menu's Move or Size (`mode`): the arrow keys move or resize it from now on."""
        if mode in ("move", "size") and self._opened:
            self._keying = mode
            self.changed.emit()

    @Slot(str, bool)
    def key(self, name: str, fine: bool) -> None:
        """An arrow key (left, right, up, down) while Move or Size is on (`keyed`)."""
        card = self._card()
        if not self._keying or card is None or name not in KEYS:
            return
        moved = keyed(card, self._keying, name, fine, self._lay(), self._areas())
        if moved != card:
            self._place(moved)

    @Slot()
    def endKeys(self) -> None:  # noqa: N802
        """Enter or Escape, or the window left: Move or Size ends, and its place is kept."""
        if not self._keying:
            return
        self._keying = ""
        self._keep_place()
        self.changed.emit()

    # ---------- the controls (R15.4) ----------

    @Slot(bool)
    def hold(self, on: bool) -> None:
        """A control under the pointer or given the focus by Tab (`on`), or no longer: Cover's and
        Analyzer's song and controls stay (`Rest.hold`)."""
        self.rest.hold(on)

    @Slot(bool)
    def menuHold(self, on: bool) -> None:  # noqa: N802
        """A menu of its own open (`on`), or closed: they stay (`Rest.menu`)."""
        self.rest.menu(on)

    def set_motion(self, motion: str) -> None:
        """Reduce motion changed in Settings (R13.8, R18.5): their fades at once or not."""
        self.rest.set_motion(motion)

    @Slot(float, float, result="QVariantMap")
    def dragStrip(self, width: float, height: float) -> dict[str, int]:  # noqa: N802
        """The current layout's drag strip in a card `width` × `height` (`drag_strip`)."""
        x, y, w, h = drag_strip(self._layout.name, width, height)
        return {"x": x, "y": y, "width": w, "height": h}

    @Slot(float, float, float, float, float, float, float, bool, bool, result="QVariantMap")
    def menuAt(  # noqa: N802
        self, x: float, y: float, width: float, height: float, menu_width: float,
        menu_height: float, gap: float, above: bool, right: bool,
    ) -> dict[str, int]:  # fmt: skip
        """Where a menu `menu_width` × `menu_height` opens by the box `x`, `y`, `width` ×
        `height` (all in the screens' pixels), on the screen the window is on (`menu_place`)."""
        anchor = (round(x), round(y), round(width), round(height))
        size = (math.ceil(menu_width), math.ceil(menu_height))
        at = menu_place(anchor, size, self._area_for(anchor), round(gap), above, right)
        return {"x": at[0], "y": at[1]}

    @Slot(float, float, float, float, float, float, float, bool, result="QVariantMap")
    def tipAt(  # noqa: N802
        self, x: float, y: float, width: float, height: float, tip_width: float,
        tip_height: float, gap: float, beside: bool,
    ) -> dict[str, int]:  # fmt: skip
        """Where a tooltip `tip_width` × `tip_height` shows by the box `x`, `y`, `width` ×
        `height` (all in the screens' pixels), on the screen the window is on: below it, right
        ends met, or above it (`menu_place`); `beside` it, left or right (`beside_place`)."""
        anchor = (round(x), round(y), round(width), round(height))
        size = (math.ceil(tip_width), math.ceil(tip_height))
        area = self._area_for(anchor)
        if beside:
            at = beside_place(anchor, size, area, round(gap))
        else:
            at = menu_place(anchor, size, area, round(gap), above=False)
        return {"x": at[0], "y": at[1]}

    def _area_for(self, anchor: Rect) -> Rect:
        """The screen the window is on (`area_of` its card), else the one `anchor` is on."""
        areas = self._areas()
        card = self._card()
        return area_of(card if card is not None else anchor, areas) if areas else anchor

    @Slot(float, float, result=bool)
    def moves(self, dx: float, dy: float) -> bool:
        """Whether a press on the drag strip dragged this far moves the window, so that a click on
        × or the pin doesn't (titlebar.moved_enough)."""
        return titlebar.moved_enough(dx, dy, QGuiApplication.styleHints().startDragDistance())

    @Slot()
    def move(self) -> None:
        """The drag strip dragged: the system moves the window, snapping it as it does its own."""
        if self.start_move is not None:
            self.start_move()
        elif self._window is not None:
            self._window.startSystemMove()

    @Slot(int)
    def wheel(self, delta: int) -> None:
        """The scroll wheel over it: the volume up or down (R15.4)."""
        volume = float(self._player.property("volume") or 0.0)
        self._player.setVolume(volume_after(volume, delta))  # type: ignore[attr-defined]

    @Slot(float, float, float, float, float, result=str)
    def progressPath(  # noqa: N802
        self, width: float, height: float, radius: float, thick: float, share: float
    ) -> str:
        """The progress line's outline (`progress_path`)."""
        return progress_path(width, height, radius, thick, share)

    @Slot()
    def playPause(self) -> None:  # noqa: N802
        """Play/pause: the player's; with no song shown, the last one played again (R15.5)."""
        if self._player.property("path") or "song" not in self._last:
            self._player.toggle()  # type: ignore[attr-defined]
            return
        play = getattr(self._player, "play_songs", None)
        if play is not None:
            play([self._last["song"]], self._last.get("album", ""))

    # ---------- the song (R15.3, R15.5) ----------

    def _song_changed(self) -> None:
        """The song shown changed: its words read again while open; with none, the last one's
        stay."""
        if not self._opened:
            return
        info: SongInfo | None = getattr(self._player, "shown", lambda: None)()
        song: int | None = getattr(self._player, "song_id", lambda: None)()
        if not self._player.property("path"):
            words = self._last
        else:
            title = str(self._player.property("title") or "")
            artist = info.artist if info is not None else ""
            album = info.album if info is not None else ""
            words = {
                "title": title,
                "line": song_line(artist_text(artist) if info is not None else "", album),
                "tooltip": tooltip_text(title, artist),
                "cover": info.cover if info is not None else "",
            }
            if song is not None and self._read is not None:
                words |= card_words(self._read(), song)
                words |= {"song": song, "album": album}
            self._last = words
        if words != self._words:
            if words.get("song") != self._words.get("song") and self._words:
                self.rest.stir()  # the new song's words shown for a moment (R15.4)
            self._words = words
            self.songChanged.emit()

    # ---------- the tour ----------

    def go(self, step: Mapping[str, Any]) -> None:
        """A tour's step (A1.6): {"mini": "strip"} turns the window into the mini player at that
        layout, its place the default one, nothing kept; "miniHover" shows Cover's controls as under
        the pointer, "miniMenu" opens its right-click menu (M02). It is full size otherwise.
        "spaces" names the platform its pin and menus are drawn as (QGuiApplication.platformName's:
        the mockups draw macOS's, X07 Linux's under X11), Qt's offscreen one having no all spaces;
        the window itself isn't asked onto every space by it."""
        if "spaces" in step:
            self._qpa = str(step["spaces"])
            self.changed.emit()
        name = step.get("mini")
        if name not in MINI_LAYOUTS:
            self.full()
            return
        keep, keep_window, self._keep, self._keep_window = self._keep, self._keep_window, None, None
        try:
            self._layout = layout_named(str(name))
            self._places.pop(self._layout.name, None)
            self.rest.still(bool(step.get("miniHover")))
            self.changed.emit()
            if self._opened:
                areas = self._areas()
                card = default_place(self._lay(), areas[0]) if areas else (0, 0, *self._lay().size)
                self._frame(window_of(card, self._margin()))
            self.open()
        finally:
            self._keep, self._keep_window = keep, keep_window
        if step.get("miniMenu"):
            self.menuRequested.emit()

    @property
    def window(self) -> QWindow | None:
        """The window, once attached (the tour takes its screens of it)."""
        return self._window

    # ---------- what QML reads ----------

    def _get_layouts(self) -> list[dict[str, Any]]:
        return menu_layouts(self._layout.name)

    def _get_limits(self) -> dict[str, int]:
        lay, margin = self._lay(), self._margin()
        return {
            "minimumWidth": lay.least[0] + 2 * margin,
            "minimumHeight": lay.least[1] + 2 * margin,
            "maximumWidth": lay.most[0] + 2 * margin,
            "maximumHeight": lay.most[1] + 2 * margin,
        }

    def _get_pin(self) -> str:
        return pin_state(self._on_top, self._spaces, self.can_spaces)

    def _get_full_pin(self) -> str:
        return pin_state(self._full_on_top, self._full_spaces, self.can_spaces)

    def _get_words(self) -> dict[str, Any]:
        return {k: v for k, v in self._words.items() if k not in ("song", "album")}

    opened = QtProperty(bool, lambda self: self._opened, notify=changed)
    layout = QtProperty(str, lambda self: self._layout.name, notify=changed)  # strip, cover, …
    layouts = QtProperty(list, _get_layouts, notify=changed)  # the menu's (M02)
    limits = QtProperty(dict, _get_limits, notify=changed)  # the window's, its margin included
    radius = QtProperty(int, lambda self: self._layout.radius, notify=changed)
    stayOnTop = QtProperty(bool, lambda self: self._on_top, notify=changed)  # the mini player's
    fullStayOnTop = QtProperty(bool, lambda self: self._full_on_top, notify=changed)  # full size's
    allSpaces = QtProperty(bool, lambda self: self._spaces, notify=changed)  # the mini player's
    fullAllSpaces = QtProperty(bool, lambda self: self._full_spaces, notify=changed)  # full size's
    canAllSpaces = QtProperty(bool, lambda self: self.can_spaces, notify=changed)  # the menus' row
    allSpacesText = QtProperty(  # the menus' row: All spaces, All desktops on Linux
        str, lambda self: f"All {spaces_word(self._qpa)}", notify=changed
    )
    # the mini player's pin's state (PIN_STATES), its icon and its tooltip (M04)
    pin = QtProperty(str, lambda self: self._get_pin(), notify=changed)
    pinIcon = QtProperty(str, lambda self: PIN_ICONS[self._get_pin()], notify=changed)
    pinTip = QtProperty(str, lambda self: pin_tip(self._get_pin(), spaces_word(self._qpa)),
                        notify=changed)  # fmt: skip
    # full size's, in its title bar (#159)
    fullPin = QtProperty(str, lambda self: self._get_full_pin(), notify=changed)
    fullPinIcon = QtProperty(str, lambda self: PIN_ICONS[self._get_full_pin()], notify=changed)
    fullPinTip = QtProperty(
        str, lambda self: pin_tip(self._get_full_pin(), spaces_word(self._qpa)), notify=changed
    )
    exposed = QtProperty(bool, lambda self: self._exposed, notify=changed)
    # Cover's and Analyzer's
    controls = QtProperty(bool, lambda self: self.rest.shown, notify=restChanged)
    fade = QtProperty(list, lambda self: self.rest.fade, notify=restChanged)  # in, out
    margin = QtProperty(int, lambda self: MARGIN, constant=True)
    scale = QtProperty(float, lambda self: self._scale, notify=changed)  # the interface's (R18.3)
    menu = QtProperty(dict, lambda self: menu_sizes(self._scale), notify=changed)  # its menus'
    keying = QtProperty(str, lambda self: self._keying, notify=changed)  # "", "move", "size"
    words = QtProperty(dict, _get_words, notify=songChanged)  # title, line, kicker, details, …
    hasSong = QtProperty(bool, lambda self: bool(self._words), notify=songChanged)
