"""The Sync group's grid in Needs attention (R20.23, L40-attention-sync): what each of sync's
listings (musikata_core.sync.listings) says as a row, as plain data and text, tested without a
window. The page's model (musikata.attention) lists the rows and the chip's menu of kinds.

- **The listings** (`listed`): those the folder's side of sync holds (`replica.Shown`): the ones
  kept, the many deletes held, the names some computer can't make, the changes that couldn't be
  applied and the songs only this computer holds, each once. The card's count is how many.
- **A row** (`row_of`): the song (its title and artist, as the index has them; a file the index
  lacks by its name), the problem in words ("Year changed on two computers", "Year changed on 3
  computers"), and a pill per computer involved, in the cluster's order, each in its color
  (R20.12). A listing over many songs, or about no song, is named by its words alone ("Laptop
  removed 1,204 songs") or by what it is about: a playlist, a folder, a setting, a computer.
- **The kinds** (`KINDS`, `kind_of`): Changed, Two files, Moved, Trashed and edited, Missing,
  Removed, Differs, Couldn't apply and Can't be named.
- **Two libraries compared** (R20.22): "Title differs between Desktop and Laptop", and one row over
  them all, the grid's first: "Desktop and Laptop differ · 214 songs".
- **The order**: the latest change first, those with no time (a name, a song only here) last.

`page` reads the songs' names from the index a few hundred at a time and makes every row, so a
group of thousands is made off the GUI thread; the page then only filters it."""

from __future__ import annotations

import posixpath
import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from musikata_core.sync import apply, dismissals, listings, merge, replica
from musikata_core.sync import log as logs
from musikata_core.sync.listings import Listing

from .history import LABELS as FIELDS
from .models import plural

ALL = "all"
CHANGED, FILES, MOVED, TRASHED, MISSING, REMOVED, DIFFERS, APPLY, NAMED = (
    "changed", "files", "moved", "trashed", "missing", "removed", "differs", "apply", "named"
)  # fmt: skip
KINDS = {
    ALL: "All", CHANGED: "Changed", FILES: "Two files", MOVED: "Moved",
    TRASHED: "Trashed and edited", MISSING: "Missing", REMOVED: "Removed", DIFFERS: "Differs",
    APPLY: "Couldn't apply", NAMED: "Can't be named",
}  # fmt: skip
_KIND_OF = {
    merge.FILES: FILES, merge.PLACE: MOVED, merge.TRASH: TRASHED, merge.MISSING: MISSING,
    apply.DELETES: REMOVED, listings.ALONE: DIFFERS, listings.APPLY: APPLY, listings.NAMED: NAMED,
}  # fmt: skip
# what a change made apart from a trash is called in a "Moved to trash on Desktop, …" row
_DONE = {logs.MOVE: "moved", logs.REPLACE: "replaced", logs.FILE: "added"}
_BESIDE = {
    merge.SETTING: "Setting", merge.EXCLUDED: "Skipped folder", merge.DISMISSED: "Ignored problem",
    merge.RULE: "Rule", merge.COLOR: "Color", merge.LIST: "Playlist",
}  # fmt: skip
UNKNOWN = "Another computer"  # a computer whose name isn't known, on its pill
CHUNK = 500  # the paths asked of the index at a time


@dataclass(frozen=True)
class Who:
    """A computer of the cluster: its name, its color's place in the palette, its order, and
    whether it is this one."""

    name: str
    color: int = 0
    order: int = 0
    this: bool = False


@dataclass(frozen=True)
class Song:
    """What a row reads of a song: its id in the index, title and artist, and its album's id."""

    id: int
    title: str
    artist: str
    album: int | None = None


@dataclass(frozen=True)
class Row:
    """A row of the grid: its listing's id and kind, its title and artist ("" where it has none),
    the problem in words, its pills (name and color), when its latest change was made, the ids of
    its songs the index holds, and what a search looks through, a text a song."""

    id: str
    kind: str
    title: str
    artist: str
    problem: str
    pills: tuple[tuple[str, int], ...] = ()
    time: int = 0
    songs: tuple[int, ...] = ()
    words: tuple[str, ...] = ()
    over: bool = False  # the row over every other that differs between two computers (R20.22)

    @property
    def whole(self) -> bool:
        """Whether its words alone say it, with no song before them: Laptop removed 1,204
        songs."""
        return not self.title

    @property
    def text(self) -> str:
        """The whole row in words: what a screen reader says."""
        name = " · ".join(t for t in (self.title, self.artist) if t)
        return ": ".join(t for t in (name, self.problem) if t)


@dataclass(frozen=True)
class Page:
    """Every row, in order, the songs they are about, and where each is: its path and its
    album's id (the marks', R2.8.2)."""

    rows: tuple[Row, ...] = ()
    songs: frozenset[int] = field(default_factory=frozenset)
    places: Mapping[int, tuple[str, int | None]] = field(default_factory=dict)

    def about(self) -> dict[int, list[Row]]:
        """Each song's rows."""
        out: dict[int, list[Row]] = {}
        for r in self.rows:
            for song in r.songs if not r.over else ():  # its songs' own rows say it
                out.setdefault(song, []).append(r)
        return out


def listed(folder: replica.Shown | None, this: str = "") -> list[Listing]:
    """The listings the folder holds, each once; `this`, this computer's id."""
    if folder is None:
        return []
    out = {x.id: x for x in (*folder.kept, *folder.holds, *folder.unnamed)}
    out |= {x.id: x for x in listings.failing(folder.listed)}
    out |= {x.id: x for x in listings.alone([(p, None) for p in folder.alone], this)}
    return [*listings.pairings(out.values()), *out.values()]


def kind_of(x: Listing) -> str:
    """The kind a listing is under in the chip's menu: a tag, a rating and a value kept beside
    the files are Changed; of two libraries compared, each Differs (R20.22)."""
    if x.field == listings.PAIRING or listings.differs(x):
        return DIFFERS
    return _KIND_OF.get(x.field, CHANGED)


def on_computers(n: int) -> str:
    """on two computers; on 3 computers."""
    return "on two computers" if n == 2 else f"on {n:,} computers"


@cache
def _settings() -> dict[str, str]:
    """Each of the music folder's settings' name in Settings, by its path in settings.json."""
    from . import preferences  # here: it reads the page this module's rows are in

    return {r["key"]: r["name"] for group, *_ in preferences.GROUPS
            for r in preferences.rows_of(group, preferences.State())
            if r["file"] == preferences.ROOT}  # fmt: skip


def _name(computer: str, who: Mapping[str, Who]) -> str:
    known = who.get(computer.lower())
    return known.name if known is not None else UNKNOWN.lower()


def _and(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def computers_of(x: Listing, who: Mapping[str, Who]) -> list[str]:
    """The computers a listing involves, in the cluster's order: those that set its values, or
    the one it is about."""
    ids = {c.lower() for r in x.rows for c in r.computers}
    last = len(who)
    return sorted(ids, key=lambda c: (who[c].order if c in who else last, c))


def _trashed(x: Listing, who: Mapping[str, Who]) -> str:
    """Moved to trash on Desktop, edited on Laptop."""
    done: dict[str, set[str]] = {}
    for r in x.rows:
        word = "" if r.value == merge.TRASH else _DONE.get(str(r.value), "edited")
        done.setdefault(word, set()).update(c.lower() for c in r.computers)
    order = computers_of(x, who)
    names = {w: [_name(c, who) for c in order if c in cs] for w, cs in done.items()}
    first = [f"Moved to trash on {_and(names.pop(''))}"] if names.get("") else ["Moved to trash"]
    return ", ".join(first + [f"{w} on {_and(ns)}" for w, ns in sorted(names.items()) if ns])


def problem_of(x: Listing, who: Mapping[str, Who]) -> str:
    """The problem in words, without its song; a listing over many songs says how many."""
    kind, n = kind_of(x), len(x.songs)
    ids = computers_of(x, who)
    names = [_name(c, who) for c in ids]
    name = names[0] if names else UNKNOWN.lower()
    first = UNKNOWN if name == UNKNOWN.lower() else name
    if kind == REMOVED:
        return f"{first} removed {plural(n, 'song')}"
    if kind == MISSING:
        return f"Missing on {name}" if n == 1 else f"{first} is missing {plural(n, 'song')}"
    if kind == NAMED:
        said = f"Can't be named on {name}"
        return said if n == 1 else f"{said}: {plural(n, 'song')}"
    if kind == APPLY:
        return "A change couldn't be applied"
    if x.field == listings.ALONE:
        return "Only on this computer"
    if x.field == listings.PAIRING:
        return f"{_and(names)} differ · {plural(n, 'song')}"
    if kind == DIFFERS:
        what = "File" if x.field == merge.OUTSIDE and _no_song(x) else (
            "Place" if x.field == merge.PLACE else label_of(x))  # fmt: skip
        verb = "differ" if what.endswith("tags") else "differs"
        return f"{what} {verb} between {_and(names)}"
    if kind == FILES:
        files = len(x.rows)
        return "Two files for one song" if files <= 2 else f"{files:,} files for one song"
    if kind == TRASHED:
        return _trashed(x, who)
    said = "Moved" if kind == MOVED else f"{label_of(x)} changed"
    if x.ahead:
        return f"{said} while {name}'s clock was ahead"
    return f"{said} {on_computers(len(ids))}" if len(ids) > 1 else f"{said} on {name}"


def label_of(x: Listing) -> str:
    """What a listing's value is: Year, Playlist, Setting."""
    return _BESIDE.get(x.field) or _field(x.field)


def _field(name: str) -> str:
    """A tag's name as Change history says it; another program's tags, and one this version
    doesn't know, in plain words."""
    return "Other tags" if name == merge.OUTSIDE else FIELDS.get(name, name.capitalize())


def _no_song(x: Listing) -> bool:
    """Whether a file that differs isn't a song: its two values are whole hashes alone."""
    return all(isinstance(r.value, list | tuple) and r.value[1:2] in ([None], (None,))
               for r in x.rows)  # fmt: skip


def _about(x: Listing, songs: Mapping[str, Song], who: Mapping[str, Who]) -> tuple[str, str]:
    """What a row names before its problem: its song's title and artist, what a value beside the
    files is of, or nothing where its words say it all."""
    if x.field in _BESIDE:
        key = x.key or ""
        if x.field == merge.SETTING:
            return _settings().get(key, key), ""
        if x.field == merge.COLOR:
            return _name(key, who), ""
        if x.field == merge.DISMISSED:  # (`page`: by its song's hash)
            s = songs.get(key)
            if s is not None:
                return s.title, s.artist
            n = dismissals.read_key(key)
            return (posixpath.basename(n.about) if n is not None else ""), ""
        name = posixpath.basename(key)
        return (name if x.field == merge.EXCLUDED else posixpath.splitext(name)[0]), ""
    if len(x.songs) == 1:
        path = x.songs[0][0]
        s = songs.get(path)
        return (s.title, s.artist) if s is not None else (_file_name(path), "")
    if not x.songs or kind_of(x) in (REMOVED, MISSING, NAMED) or (x.field == listings.PAIRING):
        return "", ""
    return plural(len(x.songs), "song"), ""  # one field set by the same saves on several


def _file_name(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]


def row_of(x: Listing, songs: Mapping[str, Song], who: Mapping[str, Who]) -> Row:
    title, artist = _about(x, songs, who)
    known = [who.get(c, Who(UNKNOWN)) for c in computers_of(x, who)]
    found = [songs[p] for p, _ in x.songs if p in songs]
    words = []
    for p, _ in x.songs:
        s = songs.get(p)
        words.append(" ".join((s.title, s.artist) if s is not None else (_file_name(p),)))
    return Row(
        x.id, kind_of(x), title, artist, problem_of(x, who),
        tuple((w.name, w.color) for w in known),
        max((r.time or 0 for r in x.rows), default=0),
        tuple(s.id for s in found),
        tuple(words) or (title,),
        x.field == listings.PAIRING,
    )  # fmt: skip


def songs_at(c: sqlite3.Connection, paths: Iterable[str]) -> dict[str, Song]:
    """The songs the index holds at `paths`, by path; one with no title by its file's name."""
    wanted = sorted(set(paths))
    out: dict[str, Song] = {}
    for at in range(0, len(wanted), CHUNK):
        part = wanted[at : at + CHUNK]
        marks = ",".join("?" * len(part))
        for path, i, title, artist, album in c.execute(
            f"SELECT path, id, title, artist, album_id FROM song WHERE path IN ({marks})", part
        ):
            out[path] = Song(i, title or _file_name(path), artist or "", album)
    return out


def page(c: sqlite3.Connection, found: Collection[Listing], who: Mapping[str, Who]) -> Page:
    """Every listing as its row, the latest change first."""
    songs = songs_at(c, (p for x in found for p, _ in x.songs))
    for x in found:
        n = dismissals.read_key(x.key or "") if x.field == merge.DISMISSED else None
        if n is not None and n.hash is not None and x.key is not None:
            r = c.execute("SELECT path FROM song WHERE audio_hash = ? ORDER BY path LIMIT 1",
                          (n.hash,)).fetchone()  # fmt: skip
            if r is not None:
                songs |= {x.key: songs_at(c, [str(r[0])])[str(r[0])]}
    rows = sorted((row_of(x, songs, who) for x in found),
                  key=lambda r: (not r.over, -r.time, r.id))  # fmt: skip
    about = {i for r in rows for i in r.songs}
    places = {s.id: (path, s.album) for path, s in songs.items() if s.id in about}
    return Page(tuple(rows), frozenset(i for r in rows for i in r.songs), places)


def counts(rows: Iterable[Row]) -> dict[str, int]:
    """How many rows each kind has, and All."""
    out = dict.fromkeys(KINDS, 0)
    for r in rows:
        out[ALL] += 1
        out[r.kind] += 1
    return out


def menu_of(n: Mapping[str, int], chosen: str) -> dict[str, dict[str, Any]]:
    """The chip's menu, each kind of KINDS by its name: its count, whether it is listed (All, and
    a kind that has a row), and the one chosen checked."""
    return {k: {"label": label, "count": f"{n.get(k, 0):,}", "checked": k == chosen,
                "listed": k == ALL or n.get(k, 0) > 0}
            for k, label in KINDS.items()}  # fmt: skip


def left_text(left: int, of: int) -> str:
    """How many rows a search or a kind leaves: 24 of 1,214."""
    return f"{left:,} of {of:,}"
