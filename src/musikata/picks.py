"""A view's selection of albums, artists or genres (R6.12.2, #155), as Folders selects its
folders (R2.9.6): a click selects one, Ctrl-click (Cmd on macOS) adds it or takes it away,
Shift-click takes the range from the one clicked before, and its checkbox adds it or takes it away;
the arrow keys move the current one across the grid's columns and select it, with Shift the range;
Ctrl+A selects every one listed and Esc clears the selection. A double click or Enter opens it
(`opened`). With Open on double-click off, a plain click opens it instead, and the checkbox,
Ctrl-click and Shift-click select (`opens_on_click`).

Each is held by its key (an album's or an artist's id, a genre's name), never its row, so the
selection stays with what was selected however the list is scrolled, paged or searched, and one
gone from the list leaves it (`keep`). What the selection stands for is the songs of what is
selected, in the list's order, each once: what the selection bar's Play plays and its Add to
playlist adds (R7.1, R8.5).

The list model that holds it gives it the list's keys in order (`keys`), each key's songs and name
(`songs`), the words it counts in ("album", "albums") and what to call when the rows' selected
state changes (`shown`); the logic is selection.Selection's, which the lists of songs use too."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Qt, Signal, Slot

from .narrow import grid_step
from .selection import NOT_MINE, Selection

ARROWS = {
    int(Qt.Key.Key_Left): "left",
    int(Qt.Key.Key_Right): "right",
    int(Qt.Key.Key_Up): "up",
    int(Qt.Key.Key_Down): "down",
}
SHIFT = int(Qt.KeyboardModifier.ShiftModifier.value)
CTRL = int(Qt.KeyboardModifier.ControlModifier.value)  # Cmd on macOS, as Qt maps it
OTHER = int(Qt.KeyboardModifier.AltModifier.value) | int(Qt.KeyboardModifier.MetaModifier.value)


def opens_on_click(double_click: bool, ctrl: bool, shift: bool) -> bool:
    """Whether a click on a folder, album, artist or genre opens it rather than selecting it
    (R6.12.2): only with Open on double-click off (`double_click` False), and neither Ctrl (Cmd)
    nor Shift held, which select either way."""
    return not double_click and not ctrl and not shift


def count_text(n: int, one: str, many: str) -> str:
    """The selection bar's count: 1 album, 2 albums, 1,200 artists."""
    return f"{n:,} {one if n == 1 else many}"


def bar_actions(many: str) -> list[dict[str, object]]:
    """The selection bar's actions after Play (SelectionBar's `laterActions`): Add to playlist,
    its menu of the playlists (R8.5), its tooltip saying what it adds."""
    tip = f"Add the {many} selected to a playlist"
    return [{
        "label": "Add to playlist", "icon": "playlist", "tip": tip, "key": "", "later": "",
        "action": "playlist",
    }]  # fmt: skip


def key_of(key: int, modifiers: int) -> tuple[str, bool]:
    """A key the grid was given, by the name `Picks.press` knows it by, and whether Shift was
    held: an arrow ("left", "right", "up", "down"), "all" for Ctrl+A (Cmd+A), "clear" for Esc;
    "" for any other, and for an arrow with Ctrl, Alt or Meta (Ctrl+Right is the next song,
    Alt+Left Back, R6.9)."""
    shift = bool(modifiers & SHIFT)
    if modifiers & OTHER:
        return "", shift
    if modifiers & CTRL:
        return ("all" if key == int(Qt.Key.Key_A) else ""), shift
    if key == int(Qt.Key.Key_Escape):
        return "clear", shift
    return ARROWS.get(key, ""), shift


class Picks(QObject):
    """The selection of a list of albums, artists or genres, and what a click, a double click and
    the keys do to it. `keys` gives the list's keys in its order; `songs` a key's songs in the order
    they play and its name; `one` and `many` the words the bar counts in; `shown` is called when
    the rows' selected state changes, for the model to say so; `source`, where the queue says one
    key's songs come from when that isn't its name (an album's title alone, as its own Play
    says, where its name has its artist too)."""

    selectionChanged = Signal()
    opened = Signal(object)  # the key of the one to open: a double click, Enter, or a click (off)

    def __init__(
        self,
        keys: Callable[[], Sequence[Hashable]],
        songs: Callable[[Hashable], tuple[list[int], str]],
        one: str,
        many: str,
        shown: Callable[[], None] = lambda: None,
        parent: QObject | None = None,
        source: Callable[[Hashable], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._keys, self._songs, self._shown, self._source = keys, songs, shown, source
        self._one, self._many = one, many
        self._selection: Selection[Hashable] = Selection()

    # ---------- what QML asks ----------

    @Slot(int, bool, bool, bool)
    def tap(self, row: int, ctrl: bool, shift: bool, double_click: bool) -> None:
        """A click on row `row`: it opens with Open on double-click off and no Ctrl or Shift
        (`opens_on_click`); else it alone selected, with Ctrl added or taken away, with Shift the
        range from the anchor."""
        keys = self._keys()
        if not 0 <= row < len(keys):
            return
        if opens_on_click(double_click, ctrl, shift):
            self.opened.emit(keys[row])
        elif self._selection.click(keys, row, ctrl, shift):
            self._changed()

    @Slot(int)
    def activate(self, row: int) -> None:
        """A double click or Enter on row `row`: it opens."""
        keys = self._keys()
        if 0 <= row < len(keys):
            self.opened.emit(keys[row])

    @Slot(int)
    def toggle(self, row: int) -> None:
        """Row `row`'s checkbox: it added to the selection or taken away."""
        if self._selection.toggle(self._keys(), row):
            self._changed()

    @Slot(int, int, int, int, result=int)
    def press(self, key: int, modifiers: int, columns: int, current: int) -> int:
        """A key pressed while the grid has the focus, as Qt gives it (R6.9, R18.2), its current
        tile at row `current` (-1 for none): an arrow moves from it across `columns` to a line
        (narrow.grid_step) and selects the one it reaches alone, with Shift the range from the
        anchor; Ctrl+A selects every one listed; Esc clears the selection, and isn't the grid's
        while nothing is selected. Returns the row to make current and bring into view, -1 for
        none, or selection.NOT_MINE for a key the grid doesn't use, which goes on to the
        window."""
        name, shift = key_of(key, modifiers)
        keys = self._keys()
        if name == "all":
            self._selection.select_all(keys)
            self._changed()
            return -1
        if name == "clear":
            if not len(self._selection):
                return NOT_MINE
            self._selection.clear()
            self._changed()
            return -1
        if not name:
            return NOT_MINE
        row = grid_step(current, name, columns, len(keys))
        if row < 0:
            return -1
        if shift and self._selection.anchor not in keys:
            self._selection.anchor = keys[current if 0 <= current < len(keys) else row]
        self._selection.click(keys, row, shift=shift)
        self._changed()
        return row

    @Slot()
    def selectAll(self) -> None:  # noqa: N802
        self._selection.select_all(self._keys())
        self._changed()

    @Slot()
    def clearSelection(self) -> None:  # noqa: N802
        self._selection.clear()
        self._changed()

    # ---------- what the model and the bridges ask ----------

    def has(self, key: Hashable) -> bool:
        """Whether `key` is selected."""
        return key in self._selection

    def keep(self) -> None:
        """The list was read again (a search, a sort, a scan): what is still listed stays
        selected, and what is gone leaves the selection."""
        if self._selection.keep(self._keys()):
            self.selectionChanged.emit()

    def selected(self) -> list[Hashable]:
        """The keys selected, in the list's order."""
        return self._selection.chosen(self._keys())

    def selected_songs(self) -> list[int]:
        """The songs of what is selected, in the list's order and each one's own, each once (a
        song can be in two genres, or on an artist's album and by them)."""
        return self._of(self.selected())[0]

    def carried(self, key: Hashable) -> tuple[list[int], list[str]]:
        """What a drag of `key` carries (R6.10, #156), as Folders' drag does: the whole selection
        when `key` is in it, its songs as `selected_songs` and the names of what is selected in
        the list's order; else `key`'s own songs and name alone."""
        return self._of(self.selected() if key in self._selection else [key])

    def _of(self, keys: Sequence[Hashable]) -> tuple[list[int], list[str]]:
        """The songs of `keys`, each once in their order, and their names."""
        out: dict[int, None] = {}
        names = []
        for key in keys:
            songs, name = self._songs(key)
            out.update(dict.fromkeys(songs))
            names.append(name)
        return list(out), names

    def queue_from_selection(self) -> tuple[list[int], str]:
        """What the selection bar's Play plays (R7.1): the songs of what is selected, from the
        first, and where the queue says they come from: the one selected's name (`source`'s, an
        album's title alone, #156), or the count ("2 albums")."""
        chosen = self.selected()
        if len(chosen) == 1:
            songs, name = self._songs(chosen[0])
            return songs, name if self._source is None else self._source(chosen[0])
        return self.selected_songs(), self._get_text()

    def _changed(self) -> None:
        self._shown()
        self.selectionChanged.emit()

    def _get_count(self) -> int:
        return len(self._selection)

    def _get_text(self) -> str:
        return count_text(len(self._selection), self._one, self._many)

    count = QtProperty(int, _get_count, notify=selectionChanged)
    text = QtProperty(str, _get_text, notify=selectionChanged)  # 2 albums
    # the selection bar's (L01-albums): what its Play does, and its one action after Play, Add to
    # playlist, an icon alone (SelectionBar's laterActions, as models.ADD_TO_PLAYLIST's)
    playTip = QtProperty(str, lambda self: f"Play the {self._many} selected, from the first",
                         constant=True)  # fmt: skip
    actions = QtProperty(list, lambda self: bar_actions(self._many), constant=True)
