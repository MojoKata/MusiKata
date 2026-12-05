"""Files whose bytes are another kind than their names say (R2.3, R2.8's Wrong extension): an
M4A named `.mp3`, a FLAC named `.m4a`. Every read looks at the file's first bytes
(unreadable.kind_of) before it trusts the extension: one whose bytes are another of R2.2's kinds
isn't read as the kind its name says, which may "read" it wrongly (MPEG frame sync found inside
an M4A), but kept as a file that needs renaming (`CAUSE`), with the kind found (`song.head_kind`).
The songs an index had before it kept that kind are looked at once, their first bytes alone
(`unchecked`, `look`, `keep_found`; scanner.check_heads runs it in the background).

Rename gives a file the extension of the kind its bytes say (`RIGHT`, `renamed`); a generic Ogg
stream (neither Vorbis nor Opus) has none, as MusiKata plays neither, and stays a file that
couldn't be read. A name already taken by another file in its folder, case and composition aside
as Windows' and macOS's file systems compare names, or by another file renamed before it, leaves
that file alone (`plan`), its row saying why (`taken_text`).

Plain functions over plain data, but `look`, which reads the files' first bytes, and the two that
read and write the index."""

from __future__ import annotations

import os
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from . import unreadable
from .tags import EXTENSIONS

CAUSE = "misnamed"  # song.error_cause of a file whose first bytes are another kind (R2.8)
NONE = ""  # song.head_kind of a file whose first bytes say none of R2.2's kinds
# the extension a file of each kind (unreadable.kind_of's names) is renamed to
RIGHT = {"mp3": ".mp3", "flac": ".flac", "m4a": ".m4a", "vorbis": ".ogg", "opus": ".opus",
         "wav": ".wav", "aiff": ".aiff"}  # fmt: skip
CHUNK = 500


def extension_of(path: str) -> str:
    """A path's extension as written: `.MP3`; "" for none."""
    return os.path.splitext(path.rpartition("/")[2])[1]


def named(path: str) -> str | None:
    """The kind a file's name says it is (tags.EXTENSIONS'); None for none of R2.2's."""
    return EXTENSIONS.get(extension_of(path).lower())


def found_of(head: bytes | None) -> str | None:
    """The kind a file's first bytes past any ID3v2 tag say (unreadable.kind_of), NONE for none
    of R2.2's; None when they couldn't be read."""
    if head is None:
        return None
    return unreadable.kind_of(head) or NONE


def wrong(path: str, found: str | None) -> bool:
    """Whether the file at `path`, whose first bytes say `found`, has the wrong extension: they
    say another kind MusiKata plays than its name does (a generic Ogg stream, or none, isn't)."""
    said = named(path)
    return found in RIGHT and said is not None and said != found


def renamed(path: str, found: str) -> str:
    """The path a file of the kind `found` is renamed to: its name with RIGHT's extension in
    place of its own (`Signal Fires.mp3` to `Signal Fires.m4a`)."""
    folder, slash, name = path.rpartition("/")
    return f"{folder}{slash}{os.path.splitext(name)[0]}{RIGHT[found]}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def line(path: str, found: str) -> str:
    """What a file with the wrong extension is, in a few words: An M4A file named .mp3."""
    return f"{_capital(unreadable.NAMES.get(found, 'a'))} file named {extension_of(path)}"


def error_of(path: str, found: str) -> str:
    """The exact error kept for a file with the wrong extension (`song.error`)."""
    return f"named {extension_of(path)}, but its first bytes are {unreadable.NAMES[found]} file's"


def taken_text(name: str) -> str:
    """Why a file isn't renamed: Signal Fires.m4a already exists."""
    return f"{name} already exists"


def _key(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def taken_by(new: str, there: Iterable[str], own: str = "") -> str:
    """The path of `there` (the files in the new name's folder) that `new` would land on, case
    and composition aside; "" for none. `own`, the file renamed, doesn't count."""
    want = _key(new)
    return next((p for p in there if p != own and _key(p) == want), "")


@dataclass(frozen=True)
class Rename:
    """A file to rename (R2.8): its song, its path now and the one it gets (paths under the root,
    with /); `taken`, the name of the file already there that leaves it alone ("": none)."""

    song: int
    old: str
    new: str
    taken: str = ""


def plan(
    files: Sequence[tuple[int, str, str]], exists: Callable[[str], str] = lambda _p: ""
) -> list[Rename]:
    """Rename for `files` (each a song, its path and the kind its bytes say), in that order: each
    to its kind's extension (`renamed`), unless `exists` (a path under the root: the name of the
    file there, "" for none) finds one there, or a file before it in the plan takes that name;
    those it can't rename (a generic Ogg, a kind it has already) left out."""
    out: list[Rename] = []
    claimed: set[str] = set()
    for song, path, found in files:
        if not wrong(path, found):
            continue
        new = renamed(path, found)
        there = exists(new)
        if not there and _key(new) in claimed:
            there = new.rpartition("/")[2]
        out.append(Rename(song, path, new, there))
        if not there:
            claimed.add(_key(new))
    return out


# ---------- the songs an index had before it kept the kind found ----------


def unchecked(c: sqlite3.Connection, limit: int) -> list[tuple[int, str]]:
    """Up to `limit` songs whose first bytes haven't been looked at (`song.head_kind` NULL), by
    id: each its id and path under the root."""
    return [
        (int(i), str(p))
        for i, p in c.execute(
            "SELECT id, path FROM song WHERE head_kind IS NULL ORDER BY id LIMIT ?", (limit,)
        )
    ]


def _head(path: str) -> bytes | None:
    found = unreadable.head_of(path)
    return found[0] if found is not None else None


def look(
    root: str, songs: Sequence[tuple[int, str]], head: Callable[[str], bytes | None] = _head
) -> dict[int, str]:
    """The kind each song's first bytes say (`found_of`), by id, read by `head` (a whole path:
    the bytes past an ID3v2 tag, None when they can't be read); one that can't be read gets NONE,
    so it isn't looked at again until it is read whole."""
    out: dict[int, str] = {}
    for song, path in songs:
        found = found_of(head(os.path.join(root, *path.split("/"))))
        out[song] = found if found is not None else NONE
    return out


def keep_found(c: sqlite3.Connection, found: Mapping[int, str]) -> int:
    """In the writer's transaction: each song's kind found, where it hasn't one yet (a read since
    has put its own); how many were kept."""
    return sum(
        c.execute(
            "UPDATE song SET head_kind = ? WHERE id = ? AND head_kind IS NULL", (kind, song)
        ).rowcount
        for song, kind in found.items()
    )


def misnamed_paths(c: sqlite3.Connection, songs: Iterable[int]) -> list[str]:
    """Of `songs`, the paths of those whose kind found says their extension is wrong and that
    were read as their name says (not yet kept as a file to rename): what is read again whole."""
    wanted = sorted(set(songs))
    out: list[str] = []
    for i in range(0, len(wanted), CHUNK):
        part = wanted[i : i + CHUNK]
        for path, kind in c.execute(
            f"SELECT path, head_kind FROM song WHERE id IN ({', '.join('?' * len(part))})"
            " AND error_cause IS NOT ?",
            (*part, CAUSE),
        ):
            if wrong(str(path), kind):
                out.append(str(path))
    return out
