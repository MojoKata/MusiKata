"""Every key MusiKata answers, in one place (R6.9): the rows of the Keyboard shortcuts sheet (F1,
⋮ › Keyboard shortcuts, X08-keyboard-shortcuts) and of `docs/keyboard-shortcuts.md`'s "MusiKata's
keys" both come from `GROUPS`, so the two never drift: the sheet shows them, and a test checks that
the page's tables are `table`'s of them, row for row.

Each row says its action in the page's words (`action`), shortened where the sheet has less room
(`short`), and its keys on Linux and Windows (`keys`) and on macOS (`mac`), in words (Ctrl, Alt,
Cmd, Shift, never glyphs), several joined by " / " (one each way), " or ", ", " or " to " (a range).
The sheet draws each key as a keycap and each joining word between them (`caps`), the platform's
keys (`mac` on macOS). A group can carry a line of its own under its heading (`aside`, "a band's
handle focused") and a sentence before its rows (`note`, the mini player's).

`Sheet` is the sheet as QML sees it: `open`, `close` and `toggle` (F1), and its two `columns` of
groups; the keys the ⋮ menu shows beside its entries (`menuKeys`, X07: F5, F6, Ctrl+, F1,
Ctrl+Q), and the keys a control's tooltip names after what a click does (`tipKeys`, R6.12: "Next
(Ctrl+Right)"), from the same rows. Everything else is plain data and plain functions."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot


@dataclass(frozen=True)
class Row:
    """One action and its keys."""

    action: str  # the page's words
    keys: str  # on Linux and Windows
    mac: str = ""  # on macOS; "" for the same keys
    short: str = ""  # the sheet's words where they are shorter; "" for the page's

    @property
    def on_mac(self) -> str:
        return self.mac or self.keys

    @property
    def sheet(self) -> str:
        return self.short or self.action


@dataclass(frozen=True)
class Group:
    """A heading of the page and the sheet, and its rows."""

    title: str
    column: int  # the sheet's: 0 the left, 1 the right
    rows: tuple[Row, ...]
    aside: str = ""  # beside the sheet's heading
    note: str = ""  # a sentence before its rows, on Linux and Windows
    mac_note: str = ""  # the same on macOS; "" for the same


GROUPS: tuple[Group, ...] = (
    Group(
        "Playing",
        0,
        (
            Row("Play or pause", "Space"),
            Row("Next song / previous song", "Ctrl+Right / Ctrl+Left", "Cmd+Right / Cmd+Left"),
            Row("Seek 5 seconds forward / back", "Right / Left"),
            Row("Play the selection", "Enter", "Return"),
        ),
    ),
    Group(
        "Library and lists",
        0,
        (
            Row("Search the library", "/ or F3 or Ctrl+F", "/ or F3 or Cmd+F"),
            Row("Show the playing song in its list", "Ctrl+L", "Cmd+L"),
            Row("Move in a list or grid", "Arrow keys, Home, End"),
            Row("Move a page up / down", "Page Up / Page Down"),
            Row("Add to the selection as you move", "Shift+arrow keys"),
            Row("Select every row", "Ctrl+A", "Cmd+A"),
            Row("Clear the selection, or close what is open", "Esc"),
            Row(
                "Open the selected album, artist, genre or folder",
                "Enter or Space",
                "Return or Space",
            ),
            Row("Open a row's menu", "Menu key or Shift+F10", "Shift+F10"),
            Row(
                "Go back / forward, as in a browser",
                "Alt+Left / Alt+Right or Back / Forward",
                "Cmd+[ / Cmd+] or Alt+Left / Alt+Right",
                "Back / forward",
            ),
            Row("Go up a folder (Folders)", "Alt+Up or Backspace", "Cmd+Up or Delete"),
            Row("Edit tags", "F2 or Ctrl+E", "F2 or Cmd+E"),
            Row(
                "Problems of the selected song, open or closed",
                "Ctrl+I or F4",
                "Cmd+I or F4",
                "Problems of the song",
            ),
            Row("Rate the selection 1 to 5 stars", "Ctrl+1 to Ctrl+5", "Cmd+1 to Cmd+5"),
            Row("Clear the selection's rating", "Ctrl+Backspace", "Cmd+Delete"),
            Row("New playlist", "Ctrl+N", "Cmd+N"),
            Row(
                "Move the selected songs up / down in a playlist",
                "Ctrl+Shift+Up / Ctrl+Shift+Down",
                "Cmd+Shift+Up / Cmd+Shift+Down",
                "Move songs up / down in a playlist",
            ),
            Row(
                "Remove from a playlist; in the library, move to the trash after asking",
                "Delete",
                "Fn+Delete",
                "Remove from a playlist, or move to the trash",
            ),
            Row("Rescan library", "F5"),
            Row("Undo", "Ctrl+Z", "Cmd+Z"),
        ),
    ),
    Group(
        "The window",
        1,
        (
            Row("Settings", "Ctrl+,", "Cmd+,"),
            Row("Keyboard shortcuts", "F1"),
            Row("Quit MusiKata", "Ctrl+Q", "Cmd+Q"),
            Row("Close Now Playing", "Esc"),
            Row("Mini-player mode or full size", "F6 or Ctrl+Shift+M", "F6 or Shift+Cmd+M"),
            Row(
                "Step through full size and the seven mini-player layouts",
                "Ctrl+F6",
                "Cmd+F6",
                "Step through full size and the seven layouts",
            ),
            Row("Full screen", "F11", "Ctrl+Cmd+F"),
            Row("Minimize", "Ctrl+M", "Cmd+M"),
            Row("Larger / smaller text and interface", "Ctrl++ / Ctrl+-", "Cmd++ / Cmd+-"),
            Row("Text size back to 100 %", "Ctrl+0", "Cmd+0"),
            Row("Move between controls", "Tab / Shift+Tab"),
        ),
    ),
    Group(
        "In the mini player",
        1,
        (
            Row("Choose a layout", "1 to 7"),
            Row(
                "Open its menu (as its ⋮ button and a right-click do)",
                "Menu key or Shift+F10",
                "Shift+F10",
                "Open its menu",
            ),  # fmt: skip
            Row(
                "After its menu's Move or Size: move or resize it",
                "Arrow keys or Shift+arrow keys",
                short="Move or resize, from its menu",
            ),  # fmt: skip
            Row("End moving or resizing", "Enter or Esc", "Return or Esc"),
        ),
        note="Space, Right / Left and Ctrl+Right / Ctrl+Left work as in the window, and the scroll "
        "wheel over it changes the volume.",
        mac_note="Space, Right / Left and Cmd+Right / Cmd+Left work as in the window, and the "
        "scroll wheel over it changes the volume.",
    ),
    Group(
        "In the equalizer's curve",
        1,
        (
            Row("Move between bands", "Tab"),
            Row("Its frequency down / up, a twelfth of an octave", "Left / Right"),
            Row("Its gain up / down, half a dB", "Up / Down"),
            Row("Wider / narrower (its Q)", "Page Down / Page Up"),
            Row("Its gain back to 0 dB", "Home"),
            Row("Add a band in the widest gap", "Insert"),
            Row("Remove the band", "Delete or Backspace", "Delete or Fn+Delete"),
        ),
        aside="a band's handle focused",
    ),
)

# what joins two keys: one each way, either, a list, a range; never the "," of Ctrl+,
JOINS = re.compile(r" (/|or|to) |(?<!\+), ")


def caps(keys: str) -> list[dict[str, Any]]:
    """`keys` as the sheet draws them: each key a keycap ({"key": True, "text": "Ctrl+F"}), each
    joining word between them as it is ({"key": False, "text": "or"}); "," for a list."""
    out: list[dict[str, Any]] = []
    at = 0
    for join in JOINS.finditer(keys):
        out.append({"key": True, "text": keys[at : join.start()]})
        out.append({"key": False, "text": join.group(1) or ","})
        at = join.end()
    out.append({"key": True, "text": keys[at:]})
    return out


def table(group: Group) -> str:
    """The page's table of `group`'s rows, as `docs/keyboard-shortcuts.md` holds it."""
    lines = ["| Action | Linux and Windows | macOS |", "|---|---|---|"]
    lines += [f"| {r.action} | {r.keys} | {r.on_mac} |" for r in group.rows]
    return "\n".join(lines)


# the menu entries that show their keys at their right end (R6.6, X07), by the row they are: the
# ⋮ menu's, and a list's right-click menu's Edit tags, Problems, Remove from playlist and Move to
# trash
MENU_ROWS = {
    "rescan": "Rescan library",
    "mini": "Mini-player mode or full size",
    "settings": "Settings",
    "shortcuts": "Keyboard shortcuts",
    "quit": "Quit MusiKata",
    "edit": "Edit tags",
    "problems": "Problems of the selected song, open or closed",
    "remove": "Remove from a playlist; in the library, move to the trash after asking",
}


def menu_keys(mac: bool) -> dict[str, str]:
    """The key each of the ⋮ menu's entries shows (MENU_ROWS): its row's first, the platform's
    ("F6" of "F6 or Ctrl+Shift+M"; "Cmd+Q" on macOS)."""
    rows = {r.action: r for g in GROUPS for r in g.rows}
    return {
        name: caps(rows[action].on_mac if mac else rows[action].keys)[0]["text"]
        for name, action in MENU_ROWS.items()
    }


# the controls whose tooltips name their key (R6.12), by the row they are and which of its keys:
# "Next song / previous song" gives next its first, Ctrl+Right, and previous its second
TIP_ROWS = {
    "play": ("Play or pause", 0),
    "playSelection": ("Play the selection", 0),
    "edit": ("Edit tags", 0),
    "remove": ("Remove from a playlist; in the library, move to the trash after asking", 0),
    "next": ("Next song / previous song", 0),
    "previous": ("Next song / previous song", 1),
    "search": ("Search the library", 0),
    "close": ("Clear the selection, or close what is open", 0),
    "newPlaylist": ("New playlist", 0),
    "mini": ("Mini-player mode or full size", 0),
    "quit": ("Quit MusiKata", 0),
    "problems": ("Problems of the selected song, open or closed", 0),
}


def tip_keys(mac: bool) -> dict[str, str]:
    """The key each control of TIP_ROWS names in its tooltip: its row's key at its place among the
    row's keys, the platform's ("Cmd+Left" for previous on macOS)."""
    rows = {r.action: r for g in GROUPS for r in g.rows}
    out = {}
    for name, (action, at) in TIP_ROWS.items():
        row = rows[action]
        out[name] = [c["text"] for c in caps(row.on_mac if mac else row.keys) if c["key"]][at]
    return out


def sheet_columns(mac: bool) -> list[list[dict[str, Any]]]:
    """The sheet's two columns of groups, each {"title", "aside", "note", "rows"}, a row
    {"text", "caps"}, with the platform's keys (`mac`: macOS's)."""
    columns: list[list[dict[str, Any]]] = [[], []]
    for g in GROUPS:
        columns[g.column].append(
            {
                "title": g.title,
                "aside": g.aside,
                "note": (g.mac_note or g.note) if mac else g.note,
                "rows": [
                    {"text": r.sheet, "caps": caps(r.on_mac if mac else r.keys)} for r in g.rows
                ],  # fmt: skip
            }
        )
    return columns


class Sheet(QObject):
    """The Keyboard shortcuts sheet (X08): F1 and ⋮ › Keyboard shortcuts open it; Close, ×,
    Escape, F1 again and a click beside it close it."""

    changed = Signal()

    def __init__(self, mac: bool | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._open = False
        mac = sys.platform == "darwin" if mac is None else mac
        self._columns, self._menu_keys = sheet_columns(mac), menu_keys(mac)
        self._tip_keys = tip_keys(mac)

    @Slot()
    def open(self) -> None:
        if not self._open:
            self._open = True
            self.changed.emit()

    @Slot()
    def close(self) -> None:
        if self._open:
            self._open = False
            self.changed.emit()

    @Slot()
    def toggle(self) -> None:
        """F1: opens it, or closes it when it is open."""
        if self._open:
            self.close()
        else:
            self.open()

    def go(self, step: dict[str, Any]) -> None:
        """The tour's step (A1.6): open on X08, closed elsewhere."""
        if step.get("shortcuts"):
            self.open()
        else:
            self.close()

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    columns = QtProperty(list, lambda self: self._columns, constant=True)
    # the ⋮ menu's keys (menu_keys)
    menuKeys = QtProperty(dict, lambda self: self._menu_keys, constant=True)  # noqa: N815
    # the keys the controls' tooltips name (tip_keys)
    tipKeys = QtProperty(dict, lambda self: self._tip_keys, constant=True)  # noqa: N815
