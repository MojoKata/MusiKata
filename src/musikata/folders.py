"""The Folders view (R2.9, A2.7), as QML sees it: `FolderModel`, the one list every mode binds to
(the open folder's subfolders, then its own audio files; or, while a search filters it, the
folders and files beneath it that match, R2.9.2), with the selection (R2.9.6); and `FolderView`,
the open folder: where it is (the crumbs, the title, the count, R2.9.1), going up (back is the
window's history's, musikata.navigation), the view mode (R2.9.4), the strip heading a folder that
holds songs
(R2.9.7), and Play. The mode is the QML delegate, not another model, so switching modes keeps
the selection and the place (A2.7).

Where Folders was left (the open folder and the mode) is a `Remembered`, which the app keeps in the
root's index between runs (app.remembered_in).

What every text says, and what a click does, is decided here (docs/process/coding.md: QML only lays
out and binds); a song to play goes out by the `play` signal, which the app connects to the
Player."""

from __future__ import annotations

import dataclasses
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QModelIndex, QObject, QPersistentModelIndex, Qt, Signal, Slot

from musikata_core import folders as index_folders
from musikata_core import patterns
from musikata_core.tags.tools import text_of

from .covers import mosaic_id, song_cover
from .history import LABELS
from .listgroups import disc_sections, firsts, pinned_heading, spans
from .models import (
    ADD_TO_PLAYLIST,
    COVERS,
    EDIT_TAGS,
    INFER,
    ORGANIZE,
    PAGE,
    PagedModel,
    Searcher,
    cover_url,
    disc_tags,
    format_text,
    plural,
    size_text,
    time_text,
    title_of,
)
from .picks import opens_on_click

ROOT_TITLE = "Your music folders"  # the title at the root, whose own name is never shown (R2.9.1)
SEARCH_HINT = "Search folders"
CRUMB = " › "  # between the folders of a path shown under the open folder
# the view modes (R2.9.4), in the header's switch: its name, label and icon
MODES = [
    {"mode": "large", "label": "Large images", "icon": "large"},
    {"mode": "small", "label": "Small images", "icon": "small"},
    {"mode": "cards", "label": "Cards", "icon": "cards"},
    {"mode": "list", "label": "List", "icon": "list"},
]
DEFAULT_MODE = "small"
# the selection bar's actions (R2.9.6) after Play, each an icon alone: Add to playlist (R8), Edit
# tags (R4.2), Infer… (R3.1) and Album art… (R5.2), by their `action`, Album art… only when the
# songs are one album (`selection_actions`), and Organize… (R12.2), as models.SONG_LATER has them;
# the right-click menu holds Play next, Add to queue (R7.2), Add to playlist, Edit tags, Infer…,
# Album art… (when the row's songs are one album), Organize… and Show in folder, and dragging
# (R6.10) comes whole with its own (`writes`: it changes the root's files, disabled while the root
# is read-only, R1.5.2)
EDIT = EDIT_TAGS
ART: dict[str, object] = {
    "label": "Album art…",
    "icon": "image",
    "tip": "Change the album's cover and its other pictures",
    "key": "",
    "later": "",
    "action": "art",
    "writes": True,
}
LATER: list[dict[str, object]] = [ADD_TO_PLAYLIST, EDIT, INFER, ORGANIZE]
# and a chip's one word (R3.9, R2.9.5, R2.9.7), its tooltip saying the rest
WORDS = {patterns.MATCH: "Match", patterns.FIX: "Fixable", patterns.BARE: "Untagged"}
# how a song's tag differs from its path, said of the field (a chip's tooltip, R3.9)
CHIP_HOW = {"missing": "{} missing", "case": "{} case differs", "differs": "{} differs"}


@dataclass
class Remembered:
    """Where Folders was left (R2.9.1): the open folder (its path under the root) and the view
    mode, which it opens with next time; `keep`, given, keeps them between runs (the root's
    index: musikata_core.folders.set_remembered), called as either changes."""

    folder: str = ""
    mode: str = DEFAULT_MODE
    keep: Callable[[str, str], object] | None = dataclasses.field(
        default=None, compare=False, repr=False
    )

    def changed(self) -> None:
        if self.keep is not None:
            self.keep(self.folder, self.mode)


# ---------- what the texts say ----------


def folder_line(folders: int, songs: int) -> str:
    """A folder's counts (R2.9.1, R2.9.4): 2 folders · 21 songs; 10 songs when it holds no
    folder."""
    return " · ".join(([plural(folders, "folder")] if folders else []) + [plural(songs, "song")])


def found_line(folders: int, files: int) -> str:
    """What a search found beneath the open folder (R2.9.2): 2 folders · 5 songs found."""
    parts = ([plural(folders, "folder")] if folders else []) + (
        [plural(files, "song")] if files or not folders else []
    )
    return " · ".join(parts) + " found"


def selection_text(folders: int, files: int, songs: int) -> str:
    """The selection bar's count (R2.9.6): 2 folders · 21 songs; a folder and a file selected
    together: 1 folder · 1 file · 11 songs; files alone: 2 songs."""
    if not folders:
        return plural(songs, "song")
    parts = [plural(folders, "folder")] + ([plural(files, "file")] if files else [])
    return " · ".join([*parts, plural(songs, "song")])


def selection_actions(one_album: bool) -> list[dict[str, object]]:
    """The selection bar's actions after Play (R2.9.6), in its order: Album art among them when
    the songs selected are one album."""
    if not one_album:
        return LATER
    return [*LATER[:-1], ART, LATER[-1]]


def strip_shown(songs_here: int, searching: bool) -> bool:
    """Whether a strip heads the open folder (R2.9.7, #148): it holds songs of its own, with
    subfolders or none, and no search lists what is beneath it instead."""
    return songs_here > 0 and not searching


def kicker_text(folders: int, beneath: int, here: int, size: str, kind: str) -> str:
    """The line over the strip's name (R2.9.7, L08, L27): Folder · 9 songs · 312 MB · FLAC for a
    folder of songs; Folder · 3 folders · 31 songs · 3 here for one of folders and songs."""
    if folders:
        parts = ["Folder", plural(folders, "folder"), plural(beneath, "song"), f"{here:,} here"]
    else:
        parts = ["Folder", plural(here, "song"), size, kind]
    return " · ".join(p for p in parts if p)


def song_line(time: str, where: str) -> str:
    """A song's line under its name on a tile or card (R2.9.4, #148): its time; while a search
    lists it, where it is first (Remixes › Glass · 4:12)."""
    return f"{where} · {time}" if where else time


def strip_says(selected: int) -> dict[str, str]:
    """What the strip's Play and ⋮ say of what they act on (R2.9.7, #143, L19): with songs
    selected, Play's tooltip "Play 3 selected" and each ⋮ entry's "(3 selected)"; nothing when
    they act on the whole folder."""
    if not selected:
        return {"tip": "", "note": ""}
    return {"tip": f"Play {selected} selected", "note": f"({selected} selected)"}


def where_text(path: str, folder: str) -> str:
    """Where a match is under the open folder (R2.9.2): the folders between, as Remixes › Glass
    Harbor; "" for one in the open folder itself."""
    parent = path.rpartition("/")[0]
    under = parent[len(folder) + 1 :] if folder else parent
    return CRUMB.join(under.split("/")) if under else ""


def picture_url(thumb: str | None, mosaic: str | None) -> str:
    """What a folder's cover shows (R5.8): its own cover; else one picture whole, or the mosaic
    the cover provider draws; "" for none (the dashed No art tile)."""
    if thumb:
        return cover_url(thumb)
    pieces = (mosaic or "").split()
    if len(pieces) == 1:
        return cover_url(pieces[0])
    return COVERS + mosaic_id(pieces) if pieces else ""


def fold_crumbs(widths: Sequence[float], room: float, ellipsis: float, gap: float) -> int:
    """How many crumbs after the first become … so the crumbs fit `room` (R2.9.1): none when all
    fit, else the fewest from the second on; at most all but the first and last. `widths` are the
    crumbs', `ellipsis` the …'s, `gap` what each separator takes."""
    n = len(widths)
    if sum(widths) + gap * max(0, n - 1) <= room or n <= 2:
        return 0
    for hidden in range(1, n - 1):
        if widths[0] + ellipsis + sum(widths[1 + hidden :]) + gap * (n - hidden) <= room:
            return hidden
    return n - 2


def odd_ones(values: Sequence[object]) -> list[bool]:
    """Which values differ from the rest of a folder's (R2.9.7): those present that aren't its
    most common value, when they don't all agree."""
    counted = Counter(v for v in values if v not in (None, ""))
    if len(counted) < 2:
        return [False] * len(values)
    top = max(counted.values())
    common = next(v for v in values if v not in (None, "") and counted[v] == top)
    return [v not in (None, "") and v != common for v in values]


MOSAIC_LINE = "A mosaic of the covers beneath it"


def art_line(image: str | None, embedded: int, songs: int, mosaic: bool = False) -> str:
    """Where the art of a folder that holds songs comes from (R2.9.7): Cover from folder.jpg, not
    embedded; a folder of folders whose picture is the mosaic of those beneath it says so."""
    if mosaic:
        return MOSAIC_LINE
    name = image.rpartition("/")[2] if image else ""
    if name and not embedded:
        return f"Cover from {name}, not embedded"
    if name:
        return f"Cover from {name}, embedded in {embedded} of {songs}"
    if embedded:
        return f"Cover embedded in {embedded} of {songs}"
    return "No cover"


def art_chip(image: str | None, embedded: int, songs: int, mosaic: bool = False) -> dict[str, str]:
    """The art chip of a folder that holds songs (R2.9.7), its word, tone and tooltip: Embedded in
    every file, Partial, Folder (an image in the folder alone) or Missing; Mosaic for a folder of
    folders whose picture is the mosaic of those beneath it (L27)."""
    if mosaic:
        return {
            "text": "Mosaic",
            "tone": "info",
            "tip": f"No cover of its own: {MOSAIC_LINE.lower()}",
        }
    if embedded:
        tip = f"Art embedded in {embedded:,} of {_files(songs)}"
        if embedded == songs:
            return {"text": "Embedded", "tone": "ok", "tip": tip}
        return {"text": "Partial", "tone": "warn", "tip": tip}
    if image:
        name = image.rpartition("/")[2]
        return {"text": "Folder", "tone": "info", "tip": f"Art in {name} only, not embedded"}
    return {"text": "Missing", "tone": "warn", "tip": "No art, embedded or in the folder"}


# ---------- tags match path (R3.9) ----------


def field_label(field: str) -> str:
    """A field as a chip names it: Artist, Album artist, Track, Genre."""
    return LABELS.get(field, field)


def difference_tip(d: patterns.Difference) -> str:
    """A line of a file's chip's tooltip (R3.9): Genre differs: the path says Ambient, the tags
    Electronic; Year missing: the path says 2022; the tags' part left out where the index
    doesn't know it."""
    says = f"the path says {d.value}"
    if d.how != "missing" and d.old:
        says += f", the tags {d.old}"
    return f"{CHIP_HOW.get(d.how, '{} differs').format(field_label(d.field))}: {says}"


def file_chip(state: int | None, diffs: Sequence[patterns.Difference]) -> dict[str, str]:
    """A file's path-match chip (R3.9, L05, L08), its word, tone and tooltip: Match; Fixable,
    its tooltip a line for each tag that differs (`difference_tip`); Untagged; none ({}) when no
    pattern fits it."""
    if state is None:
        return {}
    lines = [difference_tip(d) for d in diffs]
    if state == patterns.BARE:
        return {"text": WORDS[state], "tone": "err", "tip": "\n".join(["No tags at all", *lines])}
    if state == patterns.MATCH or not diffs:
        return {"text": WORDS[patterns.MATCH], "tone": "ok", "tip": "Its tags match its path"}
    return {"text": WORDS[patterns.FIX], "tone": "warn", "tip": "\n".join(lines)}


def folder_chip(state: int | None, fix: int) -> dict[str, str]:
    """A folder's state chip on cards and in List (R2.9.5, L06), its word, tone and tooltip:
    Fixable (3 files can be fixed from the path) or Untagged; none ({}) when its files all
    match."""
    if state == patterns.BARE:
        tip = f"Some files have no tags; {_files(fix)} to fix from the path in all"
        return {"text": WORDS[state], "tone": "err", "tip": tip}
    if state == patterns.FIX and fix:
        tip = f"{_files(fix)} can be fixed from the path"
        return {"text": WORDS[state], "tone": "warn", "tip": tip}
    return {}


def match_chip(states: Sequence[int | None]) -> dict[str, str]:
    """A folder of songs' or an album's chip (R2.9.7, L02, L08), its word, tone and tooltip:
    Match when every file's tags match its path, Fixable when some can be fixed, Untagged when
    one has no tags, the tooltip saying how many match (Tags match path for 7 of 9 files); none
    ({}) when no pattern fits any."""
    known = [s for s in states if s is not None]
    if not known:
        return {}
    matched = sum(s == patterns.MATCH for s in known)
    tip = f"Tags match path for {matched:,} of {_files(len(states))}"
    if matched == len(states):
        return {"text": WORDS[patterns.MATCH], "tone": "ok", "tip": tip}
    bare = known.count(patterns.BARE)
    if bare:
        tip += f"; {bare:,} {'has' if bare == 1 else 'have'} no tags"
        return {"text": WORDS[patterns.BARE], "tone": "err", "tip": tip}
    return {"text": WORDS[patterns.FIX], "tone": "warn", "tip": tip}


def _files(n: int) -> str:
    return plural(n, "file")


def _says(field: str, value: str) -> str:
    """What the path says of a field, in words: the album is from 2022; the artist is Lumen
    Drift."""
    if field == "year":
        return f"the album is from {value}"
    noun = {"genres": "genre", "albumartist": "album artist"}.get(field, field)
    return f"the {noun} is {value}"


def _how_text(field: str, how: str, values: Sequence[str], n: int, said: bool = False) -> str:
    """What n files do with a field: have no year; spell the artist in lower case; have another
    genre. `said`: the field the sentence has named already, spelled "it"."""
    noun = {"genres": "genre", "albumartist": "album artist", "track": "track number",
            "disc": "disc number", "tracktotal": "track total"}.get(field, field)  # fmt: skip
    has = "has" if n == 1 else "have"
    if how == "missing":
        return f"{has} no {noun}"
    if how == "case":
        spells = "spells" if n == 1 else "spell"
        it = "it" if said else f"the {noun}"
        if all(v.islower() for v in values):
            return f"{spells} {it} in lower case"
        if all(v.isupper() for v in values):
            return f"{spells} {it} in capitals"
        return f"{spells} {it} in another case"
    return f"{has} another {noun}"


def path_line(rows: Sequence[tuple[Sequence[patterns.Difference], dict[str, str]]]) -> str:
    """The strip's line when files differ from their path (R2.9.7, L08): what the path says, then
    how many files differ and how: "The path says the album is from 2022, but 1 file has no year
    and 1 spells the artist in lower case." Each row is a file's differences and its tags'
    values (as the preview shows them), by field; "" when none differs."""
    groups: dict[tuple[str, str], list[str]] = {}
    said: dict[str, set[str]] = {}
    for diffs, tagged in rows:
        for d in diffs:
            groups.setdefault((d.field, d.how), []).append(tagged.get(d.field, ""))
            said.setdefault(d.field, set()).add(d.value)
    if not groups:
        return ""
    first = next(iter(groups))[0]
    claimed = len(said[first]) == 1 and first not in ("title", "track", "disc")
    parts = []
    for n, ((field, how), olds) in enumerate(groups.items()):
        count = _files(len(olds)) if n == 0 else f"{len(olds):,}"
        it = claimed and field == first
        parts.append(f"{count} {_how_text(field, how, olds, len(olds), it)}")
    claim = (
        f"The path says {_says(first, next(iter(said[first])))}, but "
        if claimed
        else "The tags differ from the path: "
    )
    return claim + and_text(parts) + "."


def and_text(parts: Sequence[str]) -> str:
    """Parts in a sentence: A; A and B; A, B and C."""
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


# ---------- the model ----------

# a folder's row and a song's, as one list's columns: the kind (0 folder, 1 file), its id, its key
# in the list (even for a folder, odd for a file), its name's sort key and path, then what it shows
FOLDER_COLUMNS = (
    "0 AS kind, id AS rid, id * 2 AS k, name_key AS nk, path, name, folders,"
    " songs_beneath AS songs, length, artist, album, year, thumb, mosaic, NULL AS title,"
    " NULL AS track, NULL AS rating, NULL AS genre, path_state AS state, path_fix AS fix,"
    " NULL AS has_cover, NULL AS size, NULL AS mtime_ns, NULL AS disc,"
    " CASE WHEN folder.songs > 0 THEN folder.year END AS dated"
)
# a file's thumb is its album's cover when that is embedded, which its own embedded cover shows as
# (covers.song_cover)
FILE_COLUMNS = (
    "1, id, id * 2 + 1, name_key, path, NULL, NULL, NULL, length, artist, album, year,"
    " (SELECT thumb FROM album WHERE album.id = song.album_id AND cover_kind = 'embedded'),"
    " NULL, title, track, rating,"
    " (SELECT group_concat(genre, '; ' ORDER BY position) FROM song_genre WHERE song_id = song.id),"
    " path_state, path_diff, has_cover, size, mtime_ns, disc, NULL"
)
# folders, those holding songs of their own by the year those share, the rest after, then by name;
# then files by disc and track, those without one after, then by name (R2.9.2, #165); a search's
# folders and files, each by name
ORDER = "kind, dated IS NULL, dated, disc IS NULL, disc, track IS NULL, track, nk, path"
SEARCH_ORDER = "kind, nk, path"


class FolderModel(PagedModel):
    """The open folder's subfolders, then its files (R2.9.2); while a search filters it, the
    folders and files beneath it that match (R2.7), each with where it is. Each row's key is even
    for a folder and odd for a file. It holds the selection (R2.9.6), by key, so every mode shows
    the same one.

    In List (`show_discs`), its songs are grouped by disc as an album's page groups them (R2.6.3,
    listgroups.disc_sections): each row says which heading it is under ("Disc 1 of 2"; "" for a
    folder's row, every row in the image modes or a search's, and every song of a folder whose
    songs are on one disc) and whether it is the first under it."""

    roles = (
        "key", "kind", "path", "name", "line", "cover", "title", "track", "artist", "album",
        "genre", "year", "rating", "time", "third", "where", "odd", "playing", "selected",
        "dot", "pathChip", "problem", "mark", "dotTip", "dimmed", "section", "first",
    )  # fmt: skip
    key = "k"
    selectionChanged = Signal()

    def __init__(
        self,
        read: Callable[[], sqlite3.Connection],
        parent: QObject | None = None,
        searcher: Searcher | None = None,
    ) -> None:
        super().__init__(read, parent, searcher)
        self._folder = ""
        self._playing = ""
        self._selected: set[int] = set()
        self._anchor = -1
        self._restoring: tuple[frozenset[int], int] | None = None  # once the rows come
        self._common: dict[str, list[object]] = {}
        self._discs = False  # its songs grouped by disc: List's (R2.6.3)
        self._sections: list[str] = []  # each row's heading, for its rows found
        self._firsts: list[bool] = []
        self._groups: list[tuple[int, int, str]] = []
        self._heights: tuple[tuple[float, float], list[float]] = ((0.0, 0.0), [])

    def _query(self) -> tuple[str, str, str, tuple[Any, ...], str]:
        if self._query_of_search:
            fw, fp = index_folders.beneath("path", self._folder)
            sw, sp = index_folders.beneath("path", self._folder)
            table = (
                f"(SELECT {FOLDER_COLUMNS} FROM folder WHERE {fw}"
                f" UNION ALL SELECT {FILE_COLUMNS} FROM song WHERE {sw})"
            )
            return "*", table, "", (*fp, *sp), SEARCH_ORDER
        table = (
            f"(SELECT {FOLDER_COLUMNS} FROM folder WHERE parent = ?"
            f" UNION ALL SELECT {FILE_COLUMNS} FROM song WHERE folder = ?)"
        )
        return "*", table, "", (self._folder, self._folder), ORDER

    def _narrow(self, songs: str, params: tuple[Any, ...]) -> tuple[str, tuple[Any, ...]]:
        """A file the search finds, or a folder whose name holds its words (R2.9.2)."""
        named, named_params = index_folders.condition(self._query_of_search)
        return (
            f"((kind = 1 AND rid IN (SELECT song.id FROM song WHERE {songs}))"
            f" OR (kind = 0 AND rid IN (SELECT folder.id FROM folder WHERE {named})))",
            (*params, *named_params),
        )

    def _read_page(self, p: int) -> list[dict[str, Any] | None]:
        ids = (self._ids or [])[p * PAGE : (p + 1) * PAGE]
        c = self._read()
        rows: dict[int, dict[str, Any]] = {}
        for kind, table, cols in ((0, "folder", FOLDER_COLUMNS), (1, "song", FILE_COLUMNS)):
            wanted = [k // 2 for k in ids if k % 2 == kind]
            for i in range(0, len(wanted), 500):
                chunk = wanted[i : i + 500]
                marks = ", ".join("?" * len(chunk))
                for r in c.execute(f"SELECT {cols} FROM {table} WHERE id IN ({marks})", chunk):
                    rows[r[2]] = self._row(r)
        return [rows.get(k) for k in ids]  # None for a row gone since the search

    def _row(self, r: tuple[Any, ...]) -> dict[str, Any]:
        kind, rid, k, _nk, path, name, folders, songs, length, artist, album, year = r[:12]
        thumb, mosaic, title, track, rating, genre = r[12:18]
        state, more, has_cover, size, mtime_ns = r[18:23]  # the disc and year: the order's
        where = where_text(path, self._folder) if self._query_of_search else ""
        if kind == 0:
            line = folder_line(folders, songs)
            return {
                "key": k, "kind": "folder", "path": path, "name": name,
                "line": f"{where} · {line}" if where else line,
                "cover": picture_url(thumb, mosaic), "title": name, "track": "",
                "artist": artist or "", "album": album or "", "genre": "",
                "year": str(year) if year else "", "rating": 0, "time": time_text(length),
                "third": where if self._query_of_search else album or "", "where": where,
                "odd": [], "pathChip": folder_chip(state, more or 0),
            }  # fmt: skip
        shown = title_of(title, path)
        values = {"artist": artist, "genre": genre, "year": year}
        diffs = index_folders.diffs_of(more)
        return {
            "key": k, "kind": "file", "path": path, "name": index_folders.name_of(path),
            "line": song_line(time_text(length), where),
            "cover": song_cover(rid, path, size or 0, mtime_ns or 0, bool(has_cover), thumb),
            "title": shown, "track": str(track) if track else "", "artist": artist or "",
            "album": album or "", "genre": genre or "", "year": str(year) if year else "",
            "rating": rating or 0, "time": time_text(length),
            "third": where if self._query_of_search else album or "", "where": where,
            "odd": [] if self._query_of_search
            else [f for f, v in values.items() if v in self._common.get(f, [])],
            "pathChip": file_chip(state, diffs),
        }  # fmt: skip

    def _value(self, row: dict[str, Any], name: str) -> Any:
        if name == "playing":
            if row["kind"] == "folder":
                return self._playing.startswith(row["path"] + "/")
            return row["path"] == self._playing
        if name == "selected":
            return row["key"] in self._selected
        if name in ("dot", "dotTip"):  # every problem beneath a folder (R2.9.5, R2.8.2)
            if row["kind"] != "folder" or self.marks is None:
                return ""
            path = str(row["path"])
            return self.marks.dot(path) if name == "dot" else self.marks.dot_tip(path)
        if name in ("mark", "problem", "dimmed"):  # a song's (R2.8.2)
            song = int(row["key"]) // 2 if row["kind"] == "file" else None
            return self.mark_of(song, name)
        return row[name]

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = 0) -> Any:
        i = role - int(Qt.ItemDataRole.UserRole)
        if 0 <= i < len(self.roles) and self.roles[i] in ("section", "first"):
            return self.group_of(index.row())[self.roles[i] == "first"]
        return super().data(index, role)

    # ---------- its songs' discs (R2.6.3) ----------

    def show_discs(self, on: bool) -> None:
        """Its songs grouped by disc, or not: List's, not the image modes' (R2.6.3)."""
        if on != self._discs:
            self._discs = on
            self._find_sections()
            self._changed("section")
            self._changed("first")

    def _find_sections(self) -> None:
        """Each row's disc heading: none for a folder's row, nor while a search lists the rows by
        name (R2.9.2)."""
        ids = self._ids or []
        songs = [k // 2 for k in ids if k % 2]
        grouped = self._discs and not self._shown
        of_songs = iter(disc_sections(disc_tags(self._read(), songs)) if grouped else [])
        self._sections = [next(of_songs, "") if k % 2 else "" for k in ids]
        self._firsts, self._groups = firsts(self._sections), spans(self._sections)
        self._heights = ((0.0, 0.0), [])

    def group_of(self, row: int) -> tuple[str, bool]:
        """The heading row `row` is under ("" for none) and whether it is the first under it."""
        if 0 <= row < len(self._sections):
            return self._sections[row], self._firsts[row]
        return "", False

    @Slot(int, float, float, float, float, result="QVariantMap")
    def pinnedAt(  # noqa: N802
        self, top_row: int, into: float, folder_row: float, song_row: float, head: float
    ) -> dict[str, Any]:
        """The disc heading held at List's top (listgroups.pinned_heading), a folder's row
        `folder_row` high and a song's `song_row`: its words and its top edge in the list's view;
        no words while none is held."""
        sizes = (folder_row, song_row)
        if self._heights[0] != sizes:
            ids = self._ids or []
            self._heights = (sizes, [song_row if k % 2 else folder_row for k in ids])
        held = pinned_heading(self._groups, top_row, into, self._heights[1], head)
        return {"text": "", "count": "", "y": 0.0} if held is None else {
            "text": held[0], "count": "", "y": held[1]}  # fmt: skip

    # ---------- what it lists ----------

    def open(self, folder: str) -> None:
        """Lists `folder` (a path under the root, "" for the root) instead, with no search and
        nothing selected."""
        self._folder = folder
        self._selected.clear()
        self._anchor = -1
        self._restoring = None
        self._find_odd()
        if self.searching():
            self.set_search("")
        else:
            self.reload()
        self.selectionChanged.emit()

    def folder(self) -> str:
        return self._folder

    def set_search(self, text: str) -> None:
        self._selected.clear()
        self._anchor = -1
        super().set_search(text)
        self.selectionChanged.emit()

    def refresh(self) -> None:
        self._find_odd()
        super().refresh()
        self.selectionChanged.emit()  # what the selection stands for may have changed

    def _find_odd(self) -> None:
        """The values that differ from the rest among the open folder's own files (R2.9.7)."""
        rows = (
            self._read()
            .execute(
                "SELECT artist, (SELECT group_concat(genre, '; ' ORDER BY position) FROM song_genre"
                " WHERE song_id = song.id), year FROM song WHERE folder = ?",
                (self._folder,),
            )
            .fetchall()
        )
        self._common = {}
        for i, name in enumerate(("artist", "genre", "year")):
            values = [r[i] for r in rows]
            self._common[name] = [v for v, odd in zip(values, odd_ones(values), strict=True) if odd]

    def folder_rows(self) -> int:
        """How many of its rows are folders: they come first."""
        ids = self._ids or []  # none before its rows are first found
        return next((i for i, k in enumerate(ids) if k % 2), len(ids))

    def set_playing(self, path: str) -> None:
        """Marks the song at `path` and the folders holding it as playing ("": none)."""
        if path != self._playing:
            self._playing = path
            self._changed("playing")

    def source(self) -> str:
        """The open folder's name, where the queue says it plays from (R7.2)."""
        return index_folders.name_of(self._folder) if self._folder else ROOT_TITLE

    def queue_from(self, row: int) -> tuple[list[int], str]:
        """What a double click or a cover's play button on row `row` plays (R7.1): a file and the
        files after it in the list, or a folder's songs, from its first; and their name."""
        row_ = self.row(row)
        if row_ is None:
            return [], ""
        if row_["kind"] == "folder":
            return index_folders.songs_beneath(self._read(), row_["path"]), row_["name"]
        files = self.file_songs()
        song = int(row_["key"]) // 2
        return files[files.index(song) :] if song in files else [song], self.source()

    def beneath(self) -> list[int]:
        """Every song beneath the open folder, as Folders lists them (R7.1): what the strip's Play
        plays (R2.9.7)."""
        return index_folders.songs_beneath(self._read(), self._folder)

    def file_songs(self) -> list[int]:
        """The songs of its files, in the list's order: a folder of songs' every song."""
        return [k // 2 for k in (self._ids or []) if k % 2]

    def songs_at(self, row: int) -> list[int]:
        """The songs row `row` stands for (R7.2): a file's own, or those beneath a folder."""
        row_ = self.row(row)
        if row_ is None:
            return []
        if row_["kind"] == "folder":
            return index_folders.songs_beneath(self._read(), row_["path"])
        return [int(row_["key"]) // 2]

    def path_at(self, n: int) -> str | None:
        """Row n's folder or file, by its path under the root; None past the rows."""
        row_ = self.row(n)
        return None if row_ is None else str(row_["path"])

    def song_at(self, n: int) -> int | None:
        """A file's song, by id (its key is odd); None for a folder's row."""
        k = self._key_at(n)
        return k // 2 if k is not None and k % 2 else None

    def last_song(self) -> int | None:
        """The song the Problems panel shows of the selection (R2.8.1, L09): the file clicked
        last when it is selected, else the first file selected in the list's order; None when no
        file is."""
        k = self._key_at(self._anchor) if self._anchor >= 0 else None
        if k is not None and k % 2 and k in self._selected:
            return k // 2
        return next((k // 2 for k in (self._ids or []) if k % 2 and k in self._selected), None)

    def selected_count(self) -> int:
        """How many songs the selection stands for (a folder's every song beneath it)."""
        return len(self.selected_songs()) if self._selected else 0

    def select_file(self, path: str, song: int) -> None:
        """The file `song` at `path` alone selected, once its rows have come (the Problems panel's
        copies, R2.8.1; Review…'s folders, R2.12)."""
        self.restore_selection((frozenset({song * 2 + 1}), -1))

    def is_selected(self, n: int) -> bool:
        """Whether row n is selected."""
        return self._key_at(n) in self._selected

    def selected_songs(self) -> list[int]:
        """The songs the selection stands for, in the list's order, each once (R2.9.6): a
        folder's from its first, then the next row's."""
        c = self._read()
        out: dict[int, None] = {}
        for k in self._ids or []:
            if k not in self._selected:
                continue
            if k % 2:
                out[k // 2] = None
                continue
            r = c.execute("SELECT path FROM folder WHERE id = ?", (k // 2,)).fetchone()
            if r is not None:
                out.update(dict.fromkeys(index_folders.songs_beneath(c, r[0])))
        return list(out)

    # ---------- the selection (R2.9.6) ----------

    def _key_at(self, n: int) -> int | None:
        row = self.row(n)
        return None if row is None else int(row["key"])

    @Slot(int, bool, bool)
    def click(self, n: int, ctrl: bool, shift: bool) -> None:
        """A click on row n: it alone selected; with Ctrl (⌘), it added or taken away; with Shift,
        the rows from the last clicked to it."""
        k = self._key_at(n)
        if k is None:
            return
        if shift and self._anchor >= 0:
            low, high = sorted((self._anchor, n))
            keys = {self._key_at(i) for i in range(low, high + 1)}
            self._selected = (self._selected if ctrl else set()) | {
                x for x in keys if x is not None
            }
        elif ctrl:
            self._selected ^= {k}
            self._anchor = n
        else:
            self._selected = {k}
            self._anchor = n
        self._selection_changed()

    @Slot(int)
    def toggle(self, n: int) -> None:
        """Row n's checkbox: it added to the selection or taken away."""
        self.click(n, True, False)

    @Slot(list, bool)
    def selectRows(self, rows: list[int], add: bool) -> None:  # noqa: N802
        """The rows a drag box covers selected, added to those selected before when `add`."""
        keys = {self._key_at(int(n)) for n in rows}
        self._selected = (self._selected if add else set()) | {x for x in keys if x is not None}
        self._selection_changed()

    @Slot()
    def selectAll(self) -> None:  # noqa: N802
        self.selectRows(list(range(self.rowCount())), False)

    @Slot()
    def clearSelection(self) -> None:  # noqa: N802
        self._selected.clear()
        self._anchor = -1
        self._selection_changed()

    def _selection_changed(self) -> None:
        self._changed("selected")
        self.selectionChanged.emit()

    def kept_selection(self) -> tuple[frozenset[int], int]:
        """The rows selected, by key, and the row a Shift-click extends from: how the folder was
        left, for Back and Forward (R6.11)."""
        return frozenset(self._selected), self._anchor

    def restore_selection(self, kept: tuple[frozenset[int], int]) -> None:
        """The selection `kept_selection` gave, of the rows still listed, given back: once the
        rows have come, when they are still to come."""
        if self._pending:
            self._restoring = kept
            return
        self._restore(kept)
        self._selection_changed()

    def _restore(self, kept: tuple[frozenset[int], int]) -> None:
        selected, anchor = kept
        ids = self._ids or []
        self._selected = set(selected) & set(ids)
        self._anchor = anchor if anchor < len(ids) else -1

    def _rows_found(self) -> None:
        self._find_sections()
        if self._restoring is not None:
            self._restore(self._restoring)
            self._restoring = None
            self.selectionChanged.emit()

    @Slot(int, result=int)
    def albumAt(self, n: int) -> int:  # noqa: N802
        """The album the songs row `n` stands for are on, as its right-click menu's Album art opens
        it (R2.9.6): the selection's when the row is in it; -1 when they aren't one album."""
        if self.is_selected(n):
            return self.selected_album()
        row = self.row(n)
        if row is None:
            return -1
        folders, files = ([row["path"]], []) if row["kind"] == "folder" else ([], [row["path"]])
        found = index_folders.album_of(self._read(), folders, files)
        return -1 if found is None else found

    def selected_album(self) -> int:
        """The album the songs selected are all on (R2.9.6), by id; -1 when they aren't one."""
        folders, files = self.selected()
        found = index_folders.album_of(self._read(), folders, files)
        return -1 if found is None else found

    def selected(self) -> tuple[list[str], list[str]]:
        """The folders and files selected that are still there, each by its path, in the list's
        order."""
        c = self._read()
        place = {k: n for n, k in enumerate(self._ids or [])}
        out: tuple[list[str], list[str]] = ([], [])
        for kind, table in ((0, "folder"), (1, "song")):
            ids = [k // 2 for k in self._selected if k % 2 == kind]
            if ids:
                marks = ", ".join("?" * len(ids))
                found = c.execute(f"SELECT id, path FROM {table} WHERE id IN ({marks})", ids)
                at = sorted((place.get(i * 2 + kind, len(place)), p) for i, p in found)
                out[kind].extend(p for _n, p in at)
        return out

    def selection_state(self) -> str:
        """The List header's checkbox: "none", "some" or "all" selected."""
        if not self._selected:
            return "none"
        return "all" if len(self._selected) >= self.rowCount() else "some"


# ---------- the strip of a folder that holds songs ----------


class StripSongs(QObject):
    """What the strip's Play and ⋮ act on (R2.9.7, #143, #148): the songs selected, else every song
    beneath the folder, in the order Folders lists them. It is shaped as a list's selection is
    (`selected_songs`, `songs_at`, `path_at`, `selectionChanged`), so the slots that take a list's
    selection (Play next, Add to queue, Edit tags, Infer from path, Add to playlist, Organize
    files, Show in folder) take it too; `tip` and `note` say which (`strip_says`)."""

    selectionChanged = Signal()

    def __init__(self, model: FolderModel, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._model = model
        model.selectionChanged.connect(self.selectionChanged)

    def _selected(self) -> int:
        return len(self._model.selected_songs()) if self._model._selected else 0

    def selected_songs(self) -> list[int]:
        """The songs selected, else every song beneath the folder: its folders', then its own."""
        return self._model.selected_songs() or self._model.beneath()

    def songs_at(self, row: int) -> list[int]:
        """The same songs whatever the row (Play next and Add to queue ask by row)."""
        return self.selected_songs()

    def path_at(self, row: int) -> str:
        """Show in folder's: the first song selected, else the folder itself."""
        files = self._model.selected()[1]
        return files[0] if files else self._model.folder()

    @Slot(result=list)
    def songs(self) -> list[int]:
        """`selected_songs`, for QML (Album art's openSongs)."""
        return self.selected_songs()

    tip = QtProperty(str, lambda self: strip_says(self._selected())["tip"], notify=selectionChanged)
    note = QtProperty(
        str, lambda self: strip_says(self._selected())["note"], notify=selectionChanged
    )


# ---------- the open folder ----------


def _value(name: str, default: Any = "") -> Callable[[FolderView], Any]:
    """A property getter: the open folder's value of `name`, `default` when it has none."""
    return lambda view: view._values.get(name, default)


class FolderView(QObject):
    """The open folder (R2.9): where it is, its count, the mode, going up, the strip of a folder
    that holds songs, the selection's count, and Play. `play` asks for songs to be played, by their
    ids, with the name of where they're from (R7.1)."""

    changed = Signal()  # the folder, its counts and strip
    modeChanged = Signal()
    selectionChanged = Signal()
    opened = Signal()  # another folder opened: its search is gone
    leaving = Signal()  # another folder is about to open: the window's history keeps how (R6.11)
    menuShownChanged = Signal()
    play = Signal(object, str)  # songs to play, by id, the first first, and where they're from

    def __init__(
        self,
        read: Callable[[], sqlite3.Connection],
        remembered: Remembered | None = None,
        parent: QObject | None = None,
        searcher: Searcher | None = None,
        platform: str = sys.platform,
    ) -> None:
        super().__init__(parent)
        self._read = read
        self._remembered = remembered if remembered is not None else Remembered()
        self._model = FolderModel(read, self, searcher)
        self._strip = StripSongs(self._model, self)
        self._model.countChanged.connect(self.changed)
        self._model.selectionChanged.connect(self.selectionChanged)
        self._platform = platform
        self._menu_shown = ""
        self._values: dict[str, Any] = {}
        self._mode = (
            self._remembered.mode
            if self._remembered.mode in {m["mode"] for m in MODES}
            else DEFAULT_MODE
        )
        self._model.show_discs(self._mode == "list")  # List's disc headings (R2.6.3)
        self._model.open(self._there(self._remembered.folder))
        self._load()

    def _there(self, folder: str) -> str:
        """`folder` if it has a row, else the nearest folder above it that does ("" at last)."""
        c = self._read()
        for path in [folder, *index_folders.ancestors(folder)]:
            if not path or c.execute("SELECT 1 FROM folder WHERE path = ?", (path,)).fetchone():
                return path
        return ""

    def _load(self) -> None:
        """Reads the open folder's row and, for a folder that holds songs, its strip."""
        c = self._read()
        path = self._model.folder()
        r = c.execute(
            "SELECT folders, songs, songs_beneath, image, thumb, mosaic FROM folder WHERE path = ?",
            (path,),
        ).fetchone()
        folders, songs, beneath, image, thumb, mosaic = r if r else (0, 0, 0, None, None, None)
        values: dict[str, Any] = {
            "count": folder_line(folders, beneath) if r else "",
            "folders": folders,
            "songs": songs,
            "cover": picture_url(thumb, mosaic),
        }
        if songs:  # the strip heads a folder with songs of its own (R2.9.7, #148)
            size, embedded = c.execute(
                "SELECT coalesce(SUM(size), 0), coalesce(SUM(has_cover), 0) FROM song"
                " WHERE folder = ?",
                (path,),
            ).fetchone()
            groups = c.execute(
                "SELECT kind, sample_rate, CAST(avg(bitrate) AS INTEGER), COUNT(*) FROM song"
                " WHERE folder = ? GROUP BY kind, sample_rate",
                (path,),
            ).fetchall()
            values["kicker"] = kicker_text(
                folders, beneath, songs, size_text(size), format_text(groups)
            )
            # a folder of folders with no cover of its own shows the mosaic of those beneath it
            mosaic_only = bool(folders) and not thumb and bool(mosaic)
            values["artLine"] = art_line(image, embedded, songs, mosaic_only)
            states = c.execute("SELECT path_state FROM song WHERE folder = ?", (path,)).fetchall()
            matched = match_chip([r[0] for r in states])
            art = art_chip(image, embedded, songs, mosaic_only)
            values["chips"] = [art] + ([matched] if matched else [])
            values["pathLine"] = path_line(self._differing(c, path))
        self._values = values
        self.changed.emit()

    def _differing(
        self, c: sqlite3.Connection, folder: str
    ) -> list[tuple[tuple[patterns.Difference, ...], dict[str, str]]]:
        """A folder's songs that differ from their path (R3.9): how, and their tags' values."""
        out = []
        diffs = {
            str(p): index_folders.diffs_of(d)
            for p, d in c.execute(
                "SELECT path, path_diff FROM song WHERE folder = ? AND path_diff IS NOT NULL",
                (folder,),
            )
        }
        for _id, path, tags in index_folders.tags_in(c, folder):
            if diffs.get(path):
                out.append((diffs[path], {d.field: text_of(d.field, tags) for d in diffs[path]}))
        return out

    # ---------- going between folders (R2.9.1) ----------

    @Slot(str)
    def open(self, path: str) -> None:
        """Opens a folder (a path under the root, "" for the root): a step of the window's history
        (R6.11), which Back returns from (`go_to`)."""
        self.leaving.emit()
        self._show(self._there(path))

    def go_to(self, path: str) -> None:
        """The folder of a step of the window's history gone back or forward to, or the nearest
        above it still there; read again only when it isn't the one open."""
        path = self._there(path)
        if path != self._model.folder():
            self._show(path)

    def _show(self, path: str) -> None:
        self._model.open(path)
        if path != self._remembered.folder:
            self._remembered.folder = path
            self._remembered.changed()
        self._load()
        self.opened.emit()

    @Slot()
    def up(self) -> None:
        """The folder above the open one; nothing at the root."""
        above = index_folders.parent_of(self._model.folder())
        if above is not None:
            self.open(above)

    def reload(self) -> None:
        """After a scan: the rows read again where they are; a folder gone shows the nearest one
        above it still there."""
        there = self._there(self._model.folder())
        if there != self._model.folder():
            self._show(there)
            return
        self._model.refresh()
        self._load()

    # ---------- acting on rows (R2.9.2, R2.9.6) ----------

    @Slot(int, bool, bool, bool)
    def tap(self, n: int, ctrl: bool, shift: bool, double_click: bool) -> None:
        """A click on row n (R2.9.6, R6.12.2): a folder opens with Open on double-click off and
        neither Ctrl nor Shift held; else the row is selected as FolderModel.click says. A file
        is selected either way: it plays on a double click."""
        row = self._model.row(n)
        if (
            row is not None
            and row["kind"] == "folder"
            and opens_on_click(double_click, ctrl, shift)
        ):
            self.open(row["path"])
        else:
            self._model.click(n, ctrl, shift)

    @Slot(int)
    def activate(self, n: int) -> None:
        """Double-click or Enter on row n: a folder opens, a file plays, the files after it in
        the list its queue (R7.1)."""
        row = self._model.row(n)
        if row is None:
            return
        if row["kind"] == "folder":
            self.open(row["path"])
        else:
            self._play(*self._model.queue_from(n))

    @Slot(int)
    def playRow(self, n: int) -> None:  # noqa: N802
        """A cover's play button: a folder's songs from its first, or the file and those after
        it (R7.1)."""
        self._play(*self._model.queue_from(n))

    @Slot()
    def playSelection(self) -> None:  # noqa: N802
        """The selection bar's Play: the songs it stands for, in the list's order, from the first
        (R2.9.6, R7.1)."""
        self._play(self._model.selected_songs(), self._model.source())

    @Slot()
    def playStrip(self) -> None:  # noqa: N802
        """The strip's Play, and its menu's Play now (R2.9.7, #143): the songs selected, else every
        song beneath the folder, from the first (R7.1)."""
        self._play(self._strip.selected_songs(), self._model.source())

    def _play(self, songs: list[int], source: str) -> None:
        if songs:
            self.play.emit(songs, source)

    @Slot(str)
    def setMode(self, mode: str) -> None:  # noqa: N802
        """One of the four modes (R2.9.4), the same for every folder."""
        if mode not in {m["mode"] for m in MODES}:
            raise ValueError(f"no such mode: {mode}")
        if mode != self._remembered.mode:
            self._mode = self._remembered.mode = mode
            self._remembered.changed()
        self._model.show_discs(mode == "list")
        self.modeChanged.emit()

    @Slot(list, float, float, float, result=int)
    def foldCrumbs(self, widths: list[float], room: float, ellipsis: float, gap: float) -> int:  # noqa: N802
        return fold_crumbs([float(w) for w in widths], room, ellipsis, gap)

    def show_menu(self, which: str) -> None:
        """The tour's (A1.6, L19-folder-menus): the strip's menu drawn open, "play" or
        "more"; "" none."""
        if which != self._menu_shown:
            self._menu_shown = which
            self.menuShownChanged.emit()

    @Slot()
    def menuClosed(self) -> None:  # noqa: N802
        """The menu the tour opened was closed."""
        self.show_menu("")

    def select_paths(self, paths: Sequence[str]) -> None:
        """Selects the rows at these paths (the tour's steps)."""
        wanted = set(paths)
        rows = [n for n in range(self._model.rowCount()) if (self._model.row(n) or {}).get(
            "path") in wanted]  # fmt: skip
        self._model.selectRows(rows, False)

    # ---------- what QML reads ----------

    def _get_model(self) -> FolderModel:
        return self._model

    def _get_path(self) -> str:
        return self._model.folder()

    def _get_title(self) -> str:
        path = self._model.folder()
        return index_folders.name_of(path) if path else ROOT_TITLE

    def _get_crumbs(self) -> list[dict[str, str]]:
        """The open folder's path under the root, a crumb per folder (R2.9.1); none at the root,
        whose name is never shown."""
        path = self._model.folder()
        if not path:
            return []
        parts = path.split("/")
        return [{"name": p, "path": "/".join(parts[: i + 1])} for i, p in enumerate(parts)]

    def _get_count(self) -> str:
        m = self._model
        if m.filtered():
            rows = m.folder_rows()
            return found_line(rows, m.rowCount() - rows)
        return str(self._values.get("count", ""))

    def _get_strip_shown(self) -> bool:
        return strip_shown(int(self._values.get("songs") or 0), self._model.searching())

    def _get_third_label(self) -> str:
        return "FOLDER" if self._model.searching() else "ALBUM"

    def _get_selection_text(self) -> str:
        folders, files = self._model.selected()
        if not folders and not files:
            return ""
        songs = index_folders.count_songs(self._read(), folders, files)
        return selection_text(len(folders), len(files), songs)

    def _get_selection_count(self) -> int:
        return len(self._model._selected)

    def _get_selection_state(self) -> str:
        return self._model.selection_state()

    def _get_mode(self) -> str:
        return self._mode

    def _get_up_keys(self) -> list[str]:
        """Going up (R2.9.1): Alt+↑, ⌘↑ on macOS (Qt's Ctrl), and Backspace."""
        return ["Ctrl+Up" if self._platform == "darwin" else "Alt+Up", "Backspace"]

    def _get_folder_rows(self) -> int:
        return self._model.folder_rows()

    model = QtProperty(QObject, _get_model, constant=True)
    path = QtProperty(str, _get_path, notify=changed)
    title = QtProperty(str, _get_title, notify=changed)
    crumbs = QtProperty(list, _get_crumbs, notify=changed)
    rootTitle = QtProperty(str, lambda self: ROOT_TITLE, constant=True)  # the / crumb's name
    count = QtProperty(str, _get_count, notify=changed)  # 3 folders · 34 songs
    stripShown = QtProperty(bool, _get_strip_shown, notify=changed)  # R2.9.7: songs of its own
    thirdLabel = QtProperty(str, _get_third_label, notify=changed)
    folderRows = QtProperty(int, _get_folder_rows, notify=changed)
    cover = QtProperty(str, _value("cover"), notify=changed)
    kicker = QtProperty(str, _value("kicker"), notify=changed)  # Folder · 9 songs · 312 MB · FLAC
    artLine = QtProperty(str, _value("artLine"), notify=changed)
    chips = QtProperty(list, _value("chips", []), notify=changed)
    pathLine = QtProperty(str, _value("pathLine"), notify=changed)  # R2.9.7: how files differ
    strip = QtProperty(QObject, lambda self: self._strip, constant=True)  # what Play and ⋮ act on
    menuShown = QtProperty(str, lambda self: self._menu_shown, notify=menuShownChanged)
    laterActions = QtProperty(
        list,
        lambda self: selection_actions(self._model.selected_album() >= 0),
        notify=selectionChanged,
    )
    selectedAlbum = QtProperty(
        int, lambda self: self._model.selected_album(), notify=selectionChanged
    )  # -1: none
    selectionText = QtProperty(str, _get_selection_text, notify=selectionChanged)
    selectionCount = QtProperty(int, _get_selection_count, notify=selectionChanged)
    selectionState = QtProperty(str, _get_selection_state, notify=selectionChanged)
    mode = QtProperty(str, _get_mode, notify=modeChanged)
    upKeys = QtProperty(list, _get_up_keys, constant=True)
