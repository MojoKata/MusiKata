"""A sync problem's panel (R20.23, L40-attention-sync, L42-sync-panels), docked where the Problems
panel and Edit tags open, one of the three at a time: what each of sync's listings offers to choose
from, as plain data and text, and the choice made.

- **The choices** (`choices_of`): a conflict's distinct values, a row each, drawn as what each is
  (`draws`: text, stars, a cover, a place, a file, a trash), with a pill per computer that set it;
  the value from before the changes has no row, but for an entry stamped ahead, whose replaced
  value is the other choice (R20.13). The **pin** is on this computer's own, **held** on the value
  the files have now, which the panel opens checked. They are in order: the pin's, the one held,
  then the latest first. A listing that isn't a conflict has its own choices: Move to trash or Keep
  them, Send back, Send to every computer, Retry, Rename everywhere.
- **Files at one path** have a checkbox each: those left unchecked go to every computer's trash.
- **What it says** (`described`): the choice's entry in Change history ("Kept 2018 for Year of
  Small Hours")."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import posixpath
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import history, scanner
from musikata_core import smart as core
from musikata_core.sync import apply, aside, choices, folder, listings, merge, names
from musikata_core.sync.listings import Listing, Song
from musikata_core.sync.merge import canonical
from musikata_core.tags import Batch, Job, Outcome, Written, compose
from musikata_core.tags.read import pictures as read_pictures

from . import syncrows
from .history import ChangeHistory
from .models import KINDS, cover_url, plural, size_text, time_text
from .smart import reading_text
from .syncrows import APPLY, DIFFERS, FILES, MISSING, MOVED, NAMED, REMOVED, TRASHED, Who, kind_of

log = logging.getLogger(__name__)

TEXT, STARS, COVER, PLACE, FILE, TRASH = "text", "stars", "cover", "place", "file", "trash"
RETRY, RENAME = "retry", "rename"
NONE = "None"  # a tag with nothing in it
NAMED_SONGS = 3  # the songs a row or a head names before "and 9 more"
WHY_NOT = {
    aside.IN_USE: "the file is open in another program",
    aside.READ_ONLY: "the file is read-only here",
    aside.NO_TRASH: "its drive has no trash",
    aside.NAME: "its name can't be used here",
    aside.UNHELD: "no computer has the file any more",
}
WHY_NAME = {
    names.CASE: "another name differs from it only in upper and lower case",
    names.CHARACTER: "it holds a character not allowed there",
    names.DEVICE: "it is a name Windows keeps for itself",
    names.TRAILING: "a part of it ends in a space or a period",
    names.LONG: "a part of it is too long",
    names.PATH: "the whole path is too long",
}


@dataclass(frozen=True)
class Choice:
    """A row of the panel: the value it settles the listing by, how it is drawn, its text and the
    line under it, the computers' pills, whether this computer set it (`pin`) and the files have it
    now (`held`), its stars, and its file's or place's path."""

    value: Any
    draws: str
    text: str
    line: str = ""
    pills: tuple[tuple[str, int], ...] = ()
    pin: bool = False
    held: bool = False
    stars: int = 0
    path: str = ""
    time: int = 0


def some(titles: Sequence[str], n: int | None = None) -> str:
    """Signal Fires, Neap Tide, Tidewater and 9 more."""
    n = len(titles) if n is None else n
    shown = list(titles[:NAMED_SONGS])
    if n > len(shown):
        return f"{', '.join(shown)} and {n - len(shown):,} more"
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def value_text(field: str, value: Any) -> str:
    """A value in words: a tag's as Edit tags shows it, a switch On or Off, a value beside the
    files as what it does."""
    if field == merge.EXCLUDED:
        return "Skipped" if value else "Not skipped"
    if field == merge.DISMISSED:
        return "Ignored" if value else "Not ignored"
    if field == merge.COLOR:
        return str(value).title() if value else NONE
    if field == merge.RULE:
        return _rule(value)
    if field == merge.OUTSIDE:
        return "The file as it was left"
    if isinstance(value, bool):
        yes, no = ("On", "Off") if field == merge.SETTING else ("Yes", "No")
        return yes if value else no
    if value is None or value in ("", [], {}):
        return "Default" if field == merge.SETTING else NONE
    if isinstance(value, list | tuple):
        return ", ".join(str(v) for v in value)
    if isinstance(value, Mapping):
        return plural(len(value), "value")
    return str(value).strip().partition("\n")[0]


def _rule(value: Any) -> str:
    if value is None:
        return "No rule"
    try:
        return reading_text(core.read_rule(json.dumps(value)))
    except TypeError, ValueError:
        return "A rule this version can't read"


def list_lines(rows: Sequence[listings.Row], titles: Mapping[str, str]) -> list[str]:
    """What tells each of a playlist's lists from the others: Adds Undertow and Low Tide Lights;
    Leaves out Signal Fires; In another order."""
    lists = [[str(line[0]) for line in r.value if isinstance(line, list | tuple) and line]
             if isinstance(r.value, list | tuple) else [] for r in rows]  # fmt: skip
    out = []
    for i, mine in enumerate(lists):
        others = [set(x) for k, x in enumerate(lists) if k != i]
        adds = [p for p in dict.fromkeys(mine) if any(p not in o for o in others)]
        lacks = [p for p in dict.fromkeys(q for x in lists for q in x) if p not in set(mine)]
        said = [f"{word} {some([titles.get(p) or _stem(p) for p in ps])}"
                for word, ps in (("Adds", adds), ("Leaves out", lacks)) if ps]  # fmt: skip
        out.append(" · ".join(said) or "In another order")
    return out


def _stem(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]


def _folder(path: str) -> str:
    folder = posixpath.dirname(path)
    return f"{folder}/" if folder else "The music folder"


def _pills(computers: Iterable[str], who: Mapping[str, Who]) -> tuple[tuple[str, int], ...]:
    known = [who.get(c, Who(syncrows.UNKNOWN, 0, len(who))) for c in sorted(computers)]
    return tuple((w.name, w.color) for w in sorted(known, key=lambda w: w.order))


def values_of(x: Listing, who: Mapping[str, Who], titles: Mapping[str, str]) -> list[Choice]:
    """A conflict's choices, a row a distinct value (`Choice`), in the panel's order."""
    rows: dict[str, listings.Row] = {}
    for r in x.rows:
        if not r.computers and not x.ahead:
            continue  # the value from before the changes (R20.23)
        was = rows.get(canonical(r.value))
        rows[canonical(r.value)] = r if was is None else replace(
            was, computers=tuple(sorted({*was.computers, *r.computers})),
            time=max(was.time or 0, r.time or 0), landed=was.landed or r.landed,
            songs=tuple(sorted({*was.songs, *r.songs}, key=lambda s: (s[0], s[1] or ""))),
        )  # fmt: skip
    found = list(rows.values())
    this = next((i for i, w in who.items() if w.this), "")
    lists = list_lines(found, titles) if x.field == merge.LIST else []
    out = []
    for i, r in enumerate(found):
        computers = {c.lower() for c in r.computers}
        c = _drawn(x, r)
        line = lists[i] if lists else c.line
        if len(x.songs) > 1 and not line:
            line = f"{plural(len(r.songs), 'song')}: " + some(
                [titles.get(p) or _stem(p) for p, _ in r.songs[:NAMED_SONGS]], len(r.songs)
            )
        if not computers:
            line = "What it was before"
        out.append(replace(c, line=line, pills=_pills(computers, who), pin=this in computers,
                           held=r.landed or x.field == merge.FILES, time=r.time or 0))  # fmt: skip
    return sorted(out, key=lambda c: (not c.pin, not c.held, -c.time, c.text))


def _drawn(x: Listing, r: listings.Row) -> Choice:
    v = r.value
    if x.field == merge.RATING:
        stars = v if isinstance(v, int) else 0
        return Choice(v, STARS, plural(stars, "star") if stars else "No stars", stars=stars)
    if x.field == "cover":
        return Choice(v, COVER, "" if v else "No cover")
    if x.field == merge.PLACE:
        return Choice(v, PLACE, _folder(str(v)), posixpath.basename(str(v)), path=str(v))
    if x.field == merge.FILES:
        path = str(v.get("path", "")) if isinstance(v, Mapping) else ""
        return Choice(v, FILE, posixpath.basename(path), path=path)
    if x.field == merge.TRASH:
        if v == merge.TRASH:
            return Choice(v, TRASH, "Moved to trash")
        path = x.songs[0][0] if x.songs else ""
        return Choice(v, FILE, posixpath.basename(path), path=path)
    if x.field == merge.LIST:
        return Choice(v, TEXT, plural(len(v) if isinstance(v, list | tuple) else 0, "song"))
    return Choice(v, TEXT, value_text(x.field, v))


def choices_of(
    x: Listing,
    who: Mapping[str, Who],
    titles: Mapping[str, str] | None = None,
    renamed: Mapping[str, str] | None = None,
) -> list[Choice]:
    """Every choice a listing's panel offers; `titles`, its songs' by path; `renamed`, the names
    Rename everywhere gives (R20.17)."""
    kind, computers = kind_of(x), syncrows.computers_of(x, who)
    name = who[computers[0]].name if computers and computers[0] in who else "that computer"
    if kind == REMOVED:
        return [
            Choice(apply.TRASH_IT, TEXT, "Move to trash", f"Here too, as on {name}"),
            Choice(apply.KEEP, TEXT, "Keep them", "Sends them back to every computer"),
        ]
    if kind == MISSING:
        return [Choice(listings.TRASH, TEXT, "Move to trash on every computer"),
                Choice(listings.SEND, TEXT, f"Send back to {name}")]  # fmt: skip
    if x.field == listings.ALONE:
        return [Choice(listings.SEND, TEXT, "Send to every computer"),
                Choice(listings.TRASH, TEXT, "Move to trash", "Here only")]  # fmt: skip
    if x.field == listings.PAIRING:
        rows = [(r, who.get(r.value, Who(syncrows.UNKNOWN, 0, len(who)))) for r in x.rows]
        found = [Choice(r.value, TEXT, f"{w.name}'s", "For every song still listed",
                        ((w.name, w.color),), w.this) for r, w in rows]  # fmt: skip
        return sorted(found, key=lambda c: (not c.pin, c.text))
    if kind == APPLY:
        return [Choice(RETRY, TEXT, "Retry", "Tried again after each scan and at each start too")]
    if kind == NAMED:
        new = [posixpath.basename(to) for to in (renamed or {}).values()]
        line = f"As “{new[0]}”, on every computer" if len(new) == 1 else "On every computer"
        return [Choice(RENAME, TEXT, "Rename everywhere", line)]
    return values_of(x, who, titles or {})


def several(x: Listing) -> bool:
    """Whether more than one row can be chosen: files at one path, a checkbox each."""
    return x.field == merge.FILES


def opened_with(x: Listing, choices: Sequence[Choice]) -> frozenset[int]:
    """The rows checked as the panel opens: the value every computer holds; every file at one
    path; none where no value is held."""
    held = [i for i, c in enumerate(choices) if c.held]
    return frozenset(held if several(x) else held[:1])


def chosen_value(x: Listing, choices: Sequence[Choice], checked: Iterable[int]) -> Any:
    """What the rows checked settle the listing by."""
    picked = [choices[i].value for i in sorted(checked)]
    return picked if several(x) else picked[0]


def heading_of(x: Listing, who: Mapping[str, Who]) -> str:
    """The problem, with why where there is one to say: Couldn't apply a change: the file is
    read-only here; Can't be named on Laptop: it holds a character not allowed there."""
    said, kind = syncrows.problem_of(x, who), kind_of(x)
    value = x.rows[0].value if x.rows else None
    if kind == APPLY:
        reason = value if isinstance(value, Mapping) else {}
        why = WHY_NOT.get(str(reason.get("reason")), str(reason.get("detail") or ""))
        return f"{said}: {why}" if why else said
    if kind == NAMED and len(x.songs) == 1 and (why := WHY_NAME.get(str(value), "")):
        return f"{said}: {why}"
    return said


def note_of(x: Listing) -> str:
    """What else the panel says under its choices."""
    if x.field == listings.ALONE:
        return (
            "This folder was compared with the others again. They don't have this song, and "
            "may have moved it to the trash."
        )
    if several(x):
        return "A file left unchecked goes to the trash on every computer."
    if x.field == listings.PAIRING:
        return (f"Either settles the {plural(len(x.songs), 'song')} still listed, every field "
                "that differs.")  # fmt: skip
    return ""


def later_of(x: Listing, checked: Iterable[int]) -> str:
    """Why Apply waits, or "": nothing chosen yet."""
    if list(checked):
        return ""
    return "Keep at least one file" if several(x) else "Choose one first"


def described(x: Listing, choice: Choice, kept: int, title: str, who: Mapping[str, Who]) -> str:
    """The choice in Change history: Kept 2018 for Year of Small Hours."""
    kind, n = kind_of(x), len(x.songs)
    what = title or plural(n, "song")
    computers = syncrows.computers_of(x, who)
    name = who[computers[0]].name if computers and computers[0] in who else "another computer"
    if x.field == listings.PAIRING:
        return f"Kept {choice.text} for {plural(n, 'song')} that differed"
    if kind == REMOVED:
        songs = plural(n, "song")
        return (f"Kept {songs} {name} removed" if choice.value == apply.KEEP
                else f"Moved {songs} {name} removed to the trash")  # fmt: skip
    if kind == MISSING:
        return (f"Sent {what} back to {name}" if choice.value == listings.SEND
                else f"Moved {what} to the trash on every computer")  # fmt: skip
    if kind == DIFFERS and x.field == listings.ALONE:
        return (f"Sent {what} to every computer" if choice.value == listings.SEND
                else f"Moved {what} to the trash")  # fmt: skip
    if kind == NAMED:
        return f"Renamed {what} for {name}"
    if kind == FILES:
        return f"Kept {plural(kept, 'file')} for {what}"
    if kind == TRASHED:
        return (f"Moved {what} to the trash on every computer" if choice.draws == TRASH
                else f"Kept {what}")  # fmt: skip
    if kind == MOVED or x.field == merge.PLACE:
        return f"Kept {what} in {choice.text}"
    label = syncrows.label_of(x)
    if choice.draws == COVER:
        return f"Kept a cover for {what}" if choice.value else f"Kept no cover for {what}"
    return f"Kept {choice.text} for {label} of {what}"


# ---------- the panel in the window ----------


@dataclass(frozen=True)
class Head:
    """What the panel's head says: the song's title, artist and file, or what a listing with none
    or many is about; its cover, or an icon in its place."""

    title: str
    line: str = ""
    file: str = ""
    cover: str = ""
    icon: str = "song"


class Files:
    """What the panel reads of its songs: their rows in the index (on the window's thread, a few),
    and pictures by their hash (on its own)."""

    def __init__(self, root: str, read: Callable[[], sqlite3.Connection]) -> None:
        self.root, self._read = root, read

    def rows(self, paths: Iterable[str]) -> dict[str, dict[str, Any]]:
        c, out = self._read(), {}
        wanted = list(dict.fromkeys(paths))
        for at in range(0, len(wanted), syncrows.CHUNK):
            part = wanted[at : at + syncrows.CHUNK]
            for r in c.execute(
                "SELECT song.path, song.id, song.title, song.artist, song.album, album.thumb,"
                " song.length, song.kind, song.size FROM song LEFT JOIN album"
                f" ON album.id = song.album_id WHERE song.path IN ({','.join('?' * len(part))})",
                part,
            ):
                out[str(r[0])] = dict(zip(("path", "id", "title", "artist", "album", "thumb",
                                           "length", "kind", "size"), r, strict=True))  # fmt: skip
        return out

    def where(self, path: str, hash_: str | None) -> str | None:
        """Where a song is now: at its path when that is still the song, else where its hash is;
        None when it isn't here."""
        if hash_ is None:
            return path if os.path.isfile(scanner.full_path(self.root, path)) else None
        found = history.finder(self._read())(hash_)
        return path if path in found else next(iter(found), None)

    def picture(self, sha: str, songs: Sequence[Song] = ()) -> bytes | None:
        """A picture by its hash: from sync's, from the old covers the history keeps, or from a
        song of the listing that has it now."""
        data = folder.picture_of(self.root, sha)
        if data is not None:
            return data
        try:
            with open(history.image_path(history.folder_of(self.root), sha), "rb") as f:
                return f.read()
        except OSError:
            pass
        for path, _ in songs[:1]:
            try:
                for p in read_pictures(scanner.full_path(self.root, path)):
                    if hashlib.sha256(p.data).hexdigest() == sha:
                        return p.data
            except Exception:  # noqa: BLE001  (a file that can't be read: no thumbnail)
                log.info("no cover could be read from %s", path)
        return None


def picture_shown(data: bytes | None) -> tuple[str, str]:
    """A picture's address for the window and its size in words: 1200 × 1200 · JPEG."""
    if data is None:
        return "", "Its picture hasn't arrived yet"
    mime = compose.image_mime(data)
    w, h, _ = compose.image_size(data)
    said = mime.rpartition("/")[2].upper()
    return (f"data:{mime};base64,{base64.b64encode(data).decode()}",
            f"{w:,} × {h:,} · {said}" if w and h else said)  # fmt: skip


def file_line(row: Mapping[str, Any] | None, value: Any) -> str:
    """A file's facts: 5:09 · FLAC · 30.1 MB; its size alone when it isn't here."""
    if row is None:
        size = value.get("size") if isinstance(value, Mapping) else None
        return size_text(size) if isinstance(size, int) else "Not on this computer"
    parts = [time_text(row["length"]) if row["length"] else "",
             KINDS.get(str(row["kind"]), str(row["kind"] or "").upper()),
             size_text(int(row["size"] or 0))]  # fmt: skip
    return " · ".join(t for t in parts if t)


def head_of(x: Listing, rows: Mapping[str, Mapping[str, Any]], who: Mapping[str, Who]) -> Head:
    songs = {p: syncrows.Song(r["id"], r["title"] or _stem(p), r["artist"] or "")
             for p, r in rows.items()}  # fmt: skip
    shown = syncrows.row_of(x, songs, who)
    if not x.songs:
        icon = {merge.LIST: "playlist", merge.RULE: "playlist", merge.EXCLUDED: "folder",
                merge.COLOR: "computer"}.get(x.field, "gear")  # fmt: skip
        return Head(shown.title or shown.problem, syncrows.label_of(x), x.key or "", icon=icon)
    path = x.songs[0][0]
    row = rows.get(path)
    if len(x.songs) == 1:
        cover = cover_url(row["thumb"]) if row is not None else ""
        return Head(shown.title, shown.artist, posixpath.basename(path), cover)
    titles = [songs[p].title if p in songs else _stem(p) for p, _ in x.songs[:NAMED_SONGS]]
    albums = {(r["album"], r["artist"]) for r in rows.values()} if len(rows) == len(x.songs) else ()
    if len(albums) == 1 and row is not None and row["album"]:
        return Head(str(row["album"]), f"{row['artist'] or ''} · {plural(len(x.songs), 'song')}",
                    some(titles, len(x.songs)), cover_url(row["thumb"]))  # fmt: skip
    return Head(shown.title or shown.problem, "", some(titles, len(x.songs)), icon="computer")


class SyncPanel(QObject):
    """The sync panel as the window sees it: `model`, Needs attention's page, whose grid's row
    selected it shows while open; `sync`, the engine's side (`holds`, `renames`, `retry`);
    `changes`, the Change history its choices are kept in; `write` and `trash`, a save's; `others`,
    the panels docked in the same place (Edit tags, Problems); `saved`, the files a choice wrote,
    `moved`, when it moved or trashed some."""

    changed = Signal()
    _loaded = Signal(int, object)
    _done = Signal(object, object)

    def __init__(
        self,
        root: str,
        model: Any,
        read: Callable[[], sqlite3.Connection],
        sync: Any,
        changes: ChangeHistory,
        write: Callable[[Job], Any],
        trash: Callable[[str], Any],
        *,
        others: Sequence[Any] = (),
        library: Any = None,
        saved: Callable[[Sequence[Any]], object] = lambda w: None,
        moved: Callable[[], object] = lambda: None,
        available: Callable[[], bool] = lambda: True,
        executor: Executor | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._model, self._sync, self._changes = root, model, sync, changes
        self._write, self._trash, self._others = write, trash, list(others)
        self._library, self._saved, self._moved = library, saved, moved
        self._available, self._executor = available, executor
        self._files = Files(root, read)
        self._open = False
        self._apart = False  # opened from a song's card, not following the grid (`settle`)
        self._listing: Listing | None = None
        self._who: Mapping[str, Who] = {}
        self._rows: dict[str, dict[str, Any]] = {}
        self._head = Head("")
        self._choices: list[Choice] = []
        self._checked: frozenset[int] = frozenset()
        self._pictures: dict[str, tuple[str, str]] = {}
        self._renamed: tuple[dict[str, str], dict[str, str]] = ({}, {})
        self._ticket = 0
        self._batch: Batch[Any] | None = None
        self._closed = False
        self._was = [bool(o.property("opened")) for o in self._others]
        self._loaded.connect(self._on_loaded)
        self._done.connect(self._on_done)
        model.syncOpened.connect(self.open)
        model.selectionChanged.connect(self._follow)
        model.countChanged.connect(self._refresh)
        for o in self._others:
            o.changed.connect(self._on_other)
        if library is not None:
            library.viewChanged.connect(self._on_view)

    # ---------- opening and closing ----------

    @Slot(str)
    def open(self, listing: str) -> None:
        """A row of the grid clicked: its panel, in the place of the one open there."""
        self._apart = False
        self._open_on(listing)

    @Slot(str)
    def settle(self, listing: str) -> None:
        """Settle… on a song's card (R2.8.1): that problem's panel, in whichever view is open.
        Once settled it shows the song's next one, and closes after the last."""
        self._apart = True
        self._open_on(listing)

    def _open_on(self, listing: str) -> None:
        x = self._model.listing_of(listing)
        if x is None:
            return
        for o in self._others:
            if o.property("opened"):
                o.hide()  # Edit tags asking first when changes wait
        self._open = True
        self._show(x)

    @Slot()
    def hide(self) -> None:
        """× or Esc."""
        if self._open:
            self._open, self._listing = False, None
            self.changed.emit()

    def _on_other(self) -> None:
        """Edit tags or Problems opened: this panel gives it the place."""
        now = [bool(o.property("opened")) for o in self._others]
        if any(n and not w for n, w in zip(now, self._was, strict=True)):
            self.hide()
        self._was = now

    def _on_view(self) -> None:
        self.hide()  # the grid's, or a card's of the view left

    def _follow(self) -> None:
        """The grid's selection moved: its problem shown; none selected, the panel closed."""
        if not self._open or self._apart or self._batch is not None:
            return
        at = self._model.sync_selected()
        if self._listing is not None and at == self._listing.id:
            return
        x = self._model.listing_of(at) if at else None
        if x is None:
            self.hide()
        else:
            self._show(x)

    def _refresh(self) -> None:
        """The listings changed: the one shown as it is now, what is checked kept when it offers
        the same."""
        if not self._open or self._listing is None or self._batch is not None:
            return
        x = self._model.listing_of(self._listing.id)
        if x is None and self._apart:
            self.hide()  # settled on another computer
        elif x is not None and (x != self._listing or self._model.computers() != self._who):
            self._show(x)
        else:
            self.changed.emit()  # its Also: links

    # ---------- what it shows ----------

    def _show(self, x: Listing) -> None:
        same = self._listing is not None and self._listing.id == x.id
        before = ([c.value for c in self._choices], self._checked)
        self._listing, self._who = x, self._model.computers()
        paths = [p for p, _ in x.songs]
        for r in x.rows:
            if x.field == merge.FILES and isinstance(r.value, Mapping):
                paths.append(str(r.value.get("path", "")))
            if x.field == merge.LIST and isinstance(r.value, list | tuple):
                paths += [str(v[0]) for v in r.value if isinstance(v, list | tuple) and v]
        self._rows = self._files.rows(paths)
        self._head = head_of(x, self._rows, self._who)
        if not same:
            self._pictures, self._renamed = {}, ({}, {})
        self._choose_from(x)
        kept = same and [c.value for c in self._choices] == before[0]
        self._checked = before[1] if kept else opened_with(x, self._choices)
        self._load(x)
        self.changed.emit()

    def _choose_from(self, x: Listing) -> None:
        titles = {p: r["title"] or _stem(p) for p, r in self._rows.items()}
        self._choices = choices_of(x, self._who, titles, self._renamed[0])

    def _load(self, x: Listing) -> None:
        """What takes a file's reading or the whole library: the covers, the new names."""
        wanted = [str(c.value) for c in self._choices if c.draws == COVER and c.value]
        if not wanted and kind_of(x) != NAMED:
            return
        self._ticket += 1
        ticket, sync, files = self._ticket, self._sync, self._files

        def work() -> None:
            shown = {sha: picture_shown(files.picture(sha, x.songs)) for sha in wanted}
            names_ = sync.renames([p for p, _ in x.songs]) if kind_of(x) == NAMED else ({}, {})
            self._loaded.emit(ticket, (shown, names_))

        self._submit(work)

    @Slot(int, object)
    def _on_loaded(self, ticket: int, found: Any) -> None:
        if ticket != self._ticket or self._listing is None:
            return
        self._pictures, self._renamed = found
        self._choose_from(self._listing)
        self.changed.emit()

    def _submit(self, job: Callable[[], None]) -> None:
        if self._closed:
            return
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="sync panel")

        def guarded() -> None:
            try:
                job()
            except Exception:
                log.exception("the sync panel's work failed")

        self._executor.submit(guarded)

    def rows(self) -> list[dict[str, Any]]:
        """The panel's choices as it draws them."""
        out = []
        for i, c in enumerate(self._choices):
            row = self._rows.get(c.path)
            cover, line = "", c.line
            if c.draws == COVER and c.value:
                cover, line = self._pictures.get(str(c.value), ("", ""))
            elif c.draws == FILE:
                line = file_line(row, c.value)
            out.append({
                "draws": c.draws, "text": c.text, "line": line, "stars": c.stars, "cover": cover,
                "pills": [{"name": n, "color": color} for n, color in c.pills], "pin": c.pin,
                "checked": i in self._checked, "path": c.path,
                "song": row["id"] if row is not None and c.draws == FILE else -1,
            })  # fmt: skip
        return out

    def also(self) -> list[dict[str, str]]:
        """The song's other problems, each a link: Genre changed on two computers."""
        x = self._listing
        if x is None or len(x.songs) != 1:
            return []
        return [{"id": i, "text": text} for i, text in self._model.also_about(x.songs[0], x.id)]

    def songs(self) -> list[str]:
        """The songs of a listing over many, by title (R20.16)."""
        x = self._listing
        if x is None or len(x.songs) < 2 or kind_of(x) not in (REMOVED, MISSING, NAMED, DIFFERS):
            return []
        out = []
        for p, _ in x.songs:
            r = self._rows.get(p)
            out.append(" · ".join(t for t in (r["title"] or _stem(p), r["artist"]) if t)
                       if r is not None else _stem(p))  # fmt: skip
        return out

    # ---------- the choice ----------

    @Slot(int)
    def check(self, i: int) -> None:
        """A row clicked: it alone, or a file's checkbox."""
        x = self._listing
        if x is None or self._batch is not None or not 0 <= i < len(self._choices):
            return
        self._checked = self._checked ^ {i} if several(x) else frozenset({i})
        self.changed.emit()

    @Slot(str)
    def show(self, listing: str) -> None:
        """An "Also:" link: that problem's row selected, its panel here."""
        if self._apart:
            self.settle(listing)
        else:
            self._model.select_sync(listing)

    @Slot(int)
    def goTo(self, i: int) -> None:  # noqa: N802
        """A place's folder, a link: Folders on it (R6.11: Back returns)."""
        path = self._choices[i].path if 0 <= i < len(self._choices) else ""
        if path and self._library is not None:
            self._library.showFolder(posixpath.dirname(path))

    def later(self) -> str:
        """Why Apply waits, or ""."""
        x = self._listing
        if x is None:
            return ""
        if self._batch is not None:
            return "A choice is being saved"
        waits = later_of(x, self._checked)
        if (not waits and kind_of(x) != APPLY and not self._sync.left()
                and not self._changes.journal_on()):  # fmt: skip
            return "Sync isn't running here yet"
        return waits

    @Slot()
    def apply(self) -> None:
        """Apply: the problem settled by what is checked, and the next row of the grid selected."""
        x = self._listing
        if x is None or self.later() or not self._available():
            return
        choice = self._choices[min(self._checked)]
        said = described(x, choice, len(self._checked), self._title(x), self._who)
        if kind_of(x) == APPLY:
            self._sync.retry([p for p, _ in x.songs])
            self._changes.say("Trying again")
            self._next(x)
            return
        value = chosen_value(x, self._choices, self._checked)
        record = self._changes.recording()
        batch = self._batch_of(x, value, record, said)
        self._batch = batch
        self.changed.emit()

        def work() -> None:
            try:
                out: Outcome[Any] = batch.run()
            except Exception as e:  # noqa: BLE001  (said to the person, and logged)
                log.exception("a choice on a sync problem failed")
                out = Outcome(refused=f"It wasn't settled: {e}")
            self._done.emit(out, (x, said))

        self._submit(work)

    def _title(self, x: Listing) -> str:
        return self._head.title if len(x.songs) <= 1 or self._head.cover else ""

    def _batch_of(self, x: Listing, value: Any, record: Any, said: str) -> Batch[Any]:
        root, sync = self._root, self._sync
        if x.field == listings.ALONE:
            song = x.songs[0]
            return choices.only_here(
                song, value, root, lambda: next(iter(sync.holds([song])), None),
                record=record, described=said, trash=self._trash,
            )  # fmt: skip
        if x.field == listings.PAIRING:
            return choices.choose_all(
                self._under(x, value), root, self._files.where, self._write, record=record,
                described=said, trash=self._trash,
                picture=lambda sha: self._files.picture(sha, x.songs),
            )  # fmt: skip
        if kind_of(x) == NAMED:
            renamed, idents = self._renamed
            return choices.rename(renamed, idents, root, record=record, described=said)
        return choices.choose(
            x, value, root, self._files.where, self._write, record=record, described=said,
            picture=lambda sha: self._files.picture(sha, x.songs), trash=self._trash,
            kept_here=lambda: sync.holds(x.songs),
        )  # fmt: skip

    def _under(self, x: Listing, computer: str = "") -> list[tuple[Listing, Any]]:
        """The listings a pairing's row stands over, each with `computer`'s value of it."""
        pair = {r.value for r in x.rows}
        out = []
        for y in self._model.listed():
            if listings.differs(y) and {c for r in y.rows for c in r.computers} == pair:
                out.append((y, next((r.value for r in y.rows if computer in r.computers), None)))
        return out

    @Slot(object, object)
    def _on_done(self, out: Outcome[Any], made: tuple[Listing, str]) -> None:
        self._batch = None
        x, said = made
        if self._closed:
            return
        self._changes.after_save(out, "" if out.refused else said)
        if out.refused:
            self.changed.emit()
            return
        if self._sync.left():  # out of sync: this folder alone, the listing's end (R20.12)
            self._sync.settle_left(x.id)
        wrote = [w for w in out.saved if isinstance(w, Written)]
        if wrote:
            self._saved(wrote)
        if len(wrote) < len(out.saved):
            self._moved()
        self._next(x)

    def _next(self, x: Listing) -> None:
        """The next row of the grid selected, then the one settled gone from it (the selection
        gone with it would close the panel); a card's, the song's next problem."""
        if self._apart:
            also = self.also() if kind_of(x) != APPLY else []
            if kind_of(x) != APPLY:
                self._model.settled(x.id)
            if also:
                self.settle(also[0]["id"])
            else:
                self.hide()
            return
        under = [y.id for y, _ in self._under(x)] if x.field == listings.PAIRING else []
        after = (self._model.next_sync_but({x.id, *under}) if under
                 else self._model.next_sync(x.id))  # fmt: skip
        self._model.select_sync(after)
        if kind_of(x) != APPLY:
            self._model.settled(x.id, *under)
        if not after:
            self.hide()
        self.changed.emit()

    def close(self) -> None:
        """For closing the window (A1.3): a choice being saved is waited for."""
        self._closed, self._open = True, False
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._others, self._library = [], None
        self._saved, self._moved = lambda w: None, lambda: None

    def _shown(self, what: Callable[[Listing], Any], none: Any) -> Any:
        return what(self._listing) if self._listing is not None else none

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    title = QtProperty(str, lambda self: self._head.title, notify=changed)
    line = QtProperty(str, lambda self: self._head.line, notify=changed)
    file = QtProperty(str, lambda self: self._head.file, notify=changed)
    cover = QtProperty(str, lambda self: self._head.cover, notify=changed)
    icon = QtProperty(str, lambda self: self._head.icon, notify=changed)
    heading = QtProperty(
        str, lambda self: self._shown(lambda x: heading_of(x, self._who), ""), notify=changed
    )
    note = QtProperty(str, lambda self: self._shown(note_of, ""), notify=changed)
    several = QtProperty(bool, lambda self: self._shown(several, False), notify=changed)
    choices = QtProperty(list, rows, notify=changed)
    alsoLinks = QtProperty(list, also, notify=changed)  # noqa: N815
    songNames = QtProperty(list, songs, notify=changed)  # noqa: N815
    applyLater = QtProperty(str, later, notify=changed)  # noqa: N815
