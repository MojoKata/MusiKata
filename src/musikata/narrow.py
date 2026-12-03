"""What the main window shows when it is narrow or short (R6.3, R6.4, R18.3): at a large text size
the interface lays out in the window's size over the scale (`scaling.Zoom`), 853 by 533 at 150 % of
1280 by 800, and these decide what gives way, each a plain function of plain sizes:

- **the sidebar** narrows to its icons by itself while the width the interface lays out in is under
  COLLAPSE_BELOW, and opens again once there is room (`collapsed`). Its (<) button on the split line
  goes against that: the person's choice holds while the width stays on the side of COLLAPSE_BELOW
  it was made on, and the automatic choice resumes once the width crosses it (`after_width`,
  `pressed`). It isn't kept across restarts;
- **the root's card** at the sidebar's foot takes one line, the folder, its path and its dot, while
  the sidebar is short, its second line in its tooltip (`card_lines`);
- **a table** keeps every column at any width: once a column of text would be narrower than its
  least, its rows are laid out wider than the table and scroll across, its leading columns (the
  checkbox, the number, the title) pinned at the left as a spreadsheet freezes its first columns
  (`columns`, TABLES);
- **a view's title and count** share the header's room: the count goes first, into the title's
  tooltip, and only then is the title elided (`header`);
- **a grid** of tiles keeps its tiles' one size and wraps: as many to a row as fit, the room left
  over at the row's end, as a file manager lays out its icons (`grid`, GRIDS, #148); its arrow keys
  step across the columns it has (`grid_step`).

`Narrow` gives them to QML (the library's `narrow`) and follows the window's width for the
sidebar."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtQuick import QQuickWindow

# The width the interface lays out in (the window's over the scale) under which the sidebar narrows
# to its icons. At 1,000 the open sidebar (SIDEBAR) leaves the view 768, the least at which Albums'
# header, the fullest of the views' (its title and count, the search box, the view switch, the
# sort and ⋮), still holds its search box whole (it turns into its icon under 978, R6.4); under it
# the 168 px the icons give back go to the view. 1280 at 125 % (1,024) stays open; at 150 % (853)
# narrows. Songs' table, wider, scrolls across from 1,092 with the sidebar open (TABLES["songs"]).
COLLAPSE_BELOW = 1000
SIDEBAR, ICONS = 232, 64  # the sidebar's width open, and narrowed to its icons (R6.3)
# The sidebar's height under which the root's card takes one line: above a card of two lines its
# list then has less room than the library's six views, the Playlists heading and two playlists
# take (56 + 293 + 2 × 36 + 10 + the card's 76), so the card gives back its second line's 22.
SHORT_BELOW = 510


# ---------- the sidebar (R6.3) ----------


@dataclass(frozen=True)
class Choice:
    """The person's press of the (<) or (>) button: collapsed or open, and whether the width was
    under COLLAPSE_BELOW when it was pressed."""

    collapsed: bool
    narrow: bool


def collapsed(width: float, choice: Choice | None, below: float = COLLAPSE_BELOW) -> bool:
    """Whether the sidebar shows only its icons at `width` (the interface's own): the person's
    `choice` while the width is on the side of `below` it was made on, otherwise narrowed under
    `below` and open from it."""
    narrow = width < below
    if choice is not None and choice.narrow == narrow:
        return choice.collapsed
    return narrow


def after_width(
    width: float, choice: Choice | None, below: float = COLLAPSE_BELOW
) -> Choice | None:
    """The person's choice once the width is `width`: kept while it stays on the side of `below`
    it was made on, let go of (None) once it crosses, so the automatic choice resumes and holds
    when the width comes back."""
    if choice is None or choice.narrow != (width < below):
        return None
    return choice


def pressed(width: float, choice: Choice | None, below: float = COLLAPSE_BELOW) -> Choice:
    """The button pressed at `width`: the other of what the sidebar shows now."""
    return Choice(not collapsed(width, choice, below), width < below)


def card_lines(height: float, below: float = SHORT_BELOW) -> int:
    """The root's card's lines in a sidebar `height` tall: one (the folder, its path, its dot) when
    it is short, two (its songs, albums and size under them) otherwise."""
    return 1 if height < below else 2


# ---------- the tables (R18.3) ----------


@dataclass(frozen=True)
class Column:
    """A table's column: a fixed `width`, or a `share` of what the fixed ones leave with the
    `least` it may be; the room before it when not the table's `gap`; `absent` for a place kept
    for a column a table hasn't (its index the same as its siblings')."""

    width: float = 0
    share: float = 0
    least: float = 0
    gap: float | None = None
    absent: bool = False


@dataclass(frozen=True)
class Table:
    """A table's columns, the room before the first (a checkbox's) and after the last, the room
    between two, how many lead it pinned at the left as the rest scroll across, and the least the
    last of those (the title) is squeezed to in a table too narrow for them."""

    columns: tuple[Column, ...]
    lead: float
    end: float
    gap: float = 16
    pinned: int = 2
    squeezed: float = 48  # the least its last pinned column (the title) gives way to


TITLE = 160  # a title's least width: about 22 characters of 13-pixel text
PINNED_MOST = 0.6  # of a table that scrolls, what its pinned columns may take: the title gives way
TEXT = 90  # an artist's or an album's
SHORT = 70  # a genre's
TABLES = {
    # Songs (R2.6, L03): its checkbox, then #, title, artist, album, genre, year, rating, plays,
    # time
    "songs": Table(
        (
            Column(28),
            Column(share=0.31, least=TITLE),
            Column(share=0.22, least=TEXT),
            Column(share=0.27, least=TEXT),
            Column(share=0.20, least=SHORT),
            Column(44),
            Column(70),
            Column(48),
            Column(44),
        ),
        lead=12 + 20 + 8,
        end=12,
    ),
    # an album's page (L02): #, title, (none), rating, plays, time
    "album": Table(
        (
            Column(28),
            Column(share=1, least=TITLE),
            Column(absent=True),
            Column(90),
            Column(56),
            Column(56),
        ),
        lead=12,
        end=12,
    ),
    # an artist's and a genre's songs (L11, G01's pages): #, title, album, rating, plays, time
    "songsOf": Table(
        (
            Column(28),
            Column(share=0.55, least=TITLE),
            Column(share=0.45, least=TEXT),
            Column(90),
            Column(56),
            Column(56),
        ),
        lead=12,
        end=12,
    ),
    # a playlist's page (P01): its drag handle, #, title with its cover, album, genre, rating, time
    "playlist": Table(
        (
            Column(16),
            Column(24, gap=8),
            Column(share=0.42, least=44 + 120),
            Column(share=0.33, least=TEXT),
            Column(share=0.25, least=SHORT),
            Column(90),
            Column(48),
        ),
        lead=12,
        end=12,
        pinned=3,
        squeezed=44 + 48,
    ),
    # Folders' List (L07): its checkbox, name, artist, album (or folder), year, rating, time
    "folderList": Table(
        (
            Column(22),
            Column(share=0.46, least=TITLE),
            Column(share=0.27, least=TEXT),
            Column(share=0.27, least=TEXT),
            Column(44),
            Column(70),
            Column(52),
        ),
        lead=12,
        end=12,
        squeezed=72 + 48,
    ),
    # the files under the folders of the image modes (L05): file, title, album, rating, time, from
    # path
    "folderFiles": Table(
        (
            Column(share=0.42, least=TITLE - 20),
            Column(share=0.30, least=TEXT + 20),
            Column(share=0.28, least=TEXT),
            Column(70),
            Column(44),
            Column(170),
        ),
        lead=12,
        end=12,
    ),
    # a folder of songs (L08): file, title, artist, genre, year, from path
    "folderSongs": Table(
        (
            Column(share=0.32, least=TITLE - 20),
            Column(share=0.28, least=TEXT + 20),
            Column(share=0.22, least=TEXT),
            Column(share=0.18, least=SHORT),
            Column(44),
            Column(170),
        ),
        lead=12,
        end=12,
    ),
}


def shared(table: Table, free: float) -> list[float]:
    """What each of `table`'s columns takes of `free`, the room its fixed ones leave: its share,
    but never under its least, the others sharing what those at their least leave (0 for a fixed
    or absent column)."""
    taken = [0.0] * len(table.columns)
    sharing = [i for i, c in enumerate(table.columns) if c.share > 0 and not c.absent]
    room = free
    while sharing:
        shares = sum(table.columns[i].share for i in sharing)
        thin = [
            i for i in sharing if table.columns[i].share / shares * room < table.columns[i].least
        ]
        if not thin:
            for i in sharing:
                taken[i] = table.columns[i].share / shares * room
            break
        for i in thin:
            taken[i] = table.columns[i].least
            room -= table.columns[i].least
            sharing.remove(i)
    return taken


def columns(table: Table, width: float) -> dict[str, Any]:
    """A `table` laid out in `width`: `columns`, [x, width] of each column (an absent one [x, 0]);
    `width`, the rows' own, the table's or more once the shared columns couldn't all have their
    least; `pinned`, where the columns that scroll across start (the pinned ones end there);
    `scrolls`, whether the rows are wider than the table."""
    shown = [c for c in table.columns if not c.absent]
    gaps = sum(table.gap if c.gap is None else c.gap for c in shown[1:])
    fixed = table.lead + table.end + gaps + sum(c.width for c in shown)
    total = max(width, fixed + sum(c.least for c in shown if c.share > 0))
    taken = shared(table, max(0.0, total - fixed))
    out: list[list[float]] = []
    x = table.lead
    first = True
    for c, share in zip(table.columns, taken, strict=True):
        if c.absent:
            out.append([x, 0.0])
            continue
        if not first:
            x += table.gap if c.gap is None else c.gap
        first = False
        w = c.width + share
        out.append([x, w])
        x += w
    pinned = table.lead
    if table.pinned > 0:
        at, w = out[table.pinned - 1]
        pinned = at + w + table.gap / 2
        # in a table too narrow for its pinned columns, the last of them (the title) gives way,
        # down to its least squeezed, so they leave room for the rest to scroll through
        excess = pinned - width * PINNED_MOST
        if total > width and excess > 0 and table.columns[table.pinned - 1].share > 0:
            less = min(excess, max(0.0, w - table.squeezed))
            out[table.pinned - 1][1] = w - less
            for column in out[table.pinned :]:
                column[0] -= less
            pinned, total = pinned - less, total - less
    return {"columns": out, "width": total, "pinned": pinned, "scrolls": total > width + 0.5}


# ---------- the grids (#148) ----------


@dataclass(frozen=True)
class Grid:
    """A grid's one tile size: its `width` and `height` (the name and line under a cover counted
    in), and the room `across` and `down` between two tiles."""

    width: float
    height: float
    across: float
    down: float


# Every grid the Finder way (#148, R2.9.4): each kind its one tile size, which the Text size scales
# with the rest of the interface (scaling.Zoom, R13.8); as many tiles to a row as fit the grid's
# width, the room left over at the row's end, never stretching them. The sizes are those the
# stretching grids had at their least: Albums' and Artists' covers and Folders' Small images 150
# (R2.6, R2.9.4), Large images 220, a card 300 by 96 (R9.1), a genre's tile 220 by 112.
GRIDS = {
    "small": Grid(150, 150 + 56, 18, 22),  # Folders' Small images, Albums and Artists (L01, L04)
    "large": Grid(220, 220 + 60, 24, 22),  # Folders' Large images (L05)
    "cards": Grid(300, 96, 16, 16),  # Folders' Cards (L06)
    "genres": Grid(220, 112, 16, 16),  # Genres (G01)
}


def grid_columns(grid: Grid, width: float) -> int:
    """How many of `grid`'s tiles a row `width` wide holds: each with the room after it, at least
    one."""
    return max(1, int(width // (grid.width + grid.across)))


def grid(grid_: Grid, width: float) -> dict[str, Any]:
    """`grid_` laid out in `width`: its `columns`, each cell's `cellWidth` and `cellHeight` (a tile
    and the room after it), and the tile's `tileWidth` and `tileHeight`; the cells from the left,
    the room they leave at the row's end."""
    return {
        "columns": grid_columns(grid_, width),
        "cellWidth": grid_.width + grid_.across,
        "cellHeight": grid_.height + grid_.down,
        "tileWidth": grid_.width,
        "tileHeight": grid_.height,
    }


STEPS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


def grid_step(current: int, key: str, columns: int, count: int) -> int:
    """The tile an arrow key makes current in a grid of `count` tiles, `columns` to a row (R6.9):
    ← and → the one before and after, ↑ and ↓ the one above and below, from the first when none
    is; the last when ↓ has no tile below but a line after it, and the same when it has nothing
    further; -1 when the grid is empty."""
    if count <= 0:
        return -1
    if current < 0:
        return 0
    across, down = STEPS[key]
    if across:
        return max(0, min(count - 1, current + across))
    target = current + down * max(1, columns)
    if target < 0:
        return current
    if target >= count:
        # a shorter last line: the last tile, when it is on a line further down
        last = count - 1
        return last if last // max(1, columns) > current // max(1, columns) else current
    return target


# ---------- the header (R6.4) ----------


def header(
    title: float, count: float, room: float, gap: float = 14, least: float = 40
) -> dict[str, Any]:
    """How a view's `title` and its `count` (their whole widths) share the header's `room`: both
    whole when they fit; otherwise the count goes first, into the title's tooltip, and the title
    is elided only when it alone doesn't fit. `title` is the title's width, `count` whether the
    count shows, `tip` whether the title's tooltip says what it hides (the count, or the title
    cut short); a title narrower than `least` isn't shown."""
    if title + gap + count <= room:
        return {"title": title, "count": True, "tip": False, "shown": title > 0}
    width = max(0.0, min(title, room))
    return {"title": width, "count": False, "tip": count > 0 or width < title,
            "shown": width >= least or (width > 0 and width == title)}  # fmt: skip


# ---------- for QML ----------


class Narrow(QObject):
    """The decisions above for QML (the library's `narrow`): the sidebar's `collapsed`, its
    `sideWidth`, and its button (`press`); a table's columns (`columns`), the header's title and
    count (`header`) and the root's card's lines (`cardLines`). `watch` follows a window's
    content, whose width is the interface's own (scaling.Zoom). While `holdOpen` (a playlist's
    name edited in the sidebar, R8.3), the sidebar stays open whatever the width says."""

    changed = Signal()

    def __init__(self, below: float = COLLAPSE_BELOW, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._below = below
        self._width = float(below)  # until a window is watched: open
        self._choice: Choice | None = None
        self._hold = False
        self._shown_narrowed = False  # a tour's L17
        self._watched: list[QQuickWindow] = []

    def watch(self, window: QQuickWindow) -> None:
        """Follows the width `window` lays its content out in, now and as it changes."""
        self._watched.append(window)
        window.contentItem().widthChanged.connect(self._content_resized)
        self.lay_out(window.contentItem().width())

    def unwatch(self) -> None:
        """Lets go of the windows, which are closing."""
        for window in self._watched:
            window.contentItem().widthChanged.disconnect(self._content_resized)
        self._watched = []

    def _content_resized(self) -> None:
        if self._watched:
            self.lay_out(self._watched[0].contentItem().width())

    def lay_out(self, width: float) -> None:
        """The interface's width is now `width`: the sidebar narrowed or opened as it says."""
        before = self._collapsed()
        self._width = float(width)
        self._choice = after_width(self._width, self._choice, self._below)
        if self._collapsed() != before:
            self.changed.emit()

    def _collapsed(self) -> bool:
        if self._hold:
            return False
        return self._shown_narrowed or collapsed(self._width, self._choice, self._below)

    def _set_hold(self, hold: bool) -> None:
        if bool(hold) != self._hold:
            self._hold = bool(hold)
            self.changed.emit()

    @Slot()
    def press(self) -> None:
        """The (<) or (>) button: the sidebar the other way, until the width crosses
        COLLAPSE_BELOW."""
        self._choice = pressed(self._width, self._choice, self._below)
        self.changed.emit()

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"sidebar": "icons"} holds the sidebar narrowed to its icons at
        every size the screen is taken at (L17); any other lets the width decide."""
        before = self._collapsed()
        self._shown_narrowed = step.get("sidebar") == "icons"
        if self._collapsed() != before:
            self.changed.emit()

    @Slot(str, float, result="QVariantMap")
    def columns(self, name: str, width: float) -> dict[str, Any]:
        """The table `name`'s (TABLES) layout in `width` (`columns`)."""
        return columns(TABLES[name], width)

    @Slot(str, float, result="QVariantMap")
    def grid(self, name: str, width: float) -> dict[str, Any]:
        """The grid `name`'s (GRIDS) layout in `width` (`grid`)."""
        return grid(GRIDS[name], width)

    @Slot(int, str, int, int, result=int)
    def gridStep(self, current: int, key: str, columns: int, count: int) -> int:  # noqa: N802
        """The tile an arrow key makes current (`grid_step`)."""
        return grid_step(current, key, columns, count)

    @Slot(float, float, float, result="QVariantMap")
    def header(self, title: float, count: float, room: float) -> dict[str, Any]:
        """A title and count in the header's room (`header`)."""
        return header(title, count, room)

    @Slot(float, result=int)
    def cardLines(self, height: float) -> int:  # noqa: N802
        """The root's card's lines in a sidebar `height` tall (`card_lines`)."""
        return card_lines(height)

    def _get_side_width(self) -> int:
        return ICONS if self._collapsed() else SIDEBAR

    collapsed = QtProperty(bool, _collapsed, notify=changed)
    holdOpen = QtProperty(bool, lambda self: self._hold, _set_hold, notify=changed)
    sideWidth = QtProperty(int, _get_side_width, notify=changed)
