"""The scan (A2.2, R2.3): walk the root, compare each audio file's size and modification time with
its row, read the changed and new ones on the worker processes in batches, write each batch in one
transaction, with its rows of the search index (A2.5), and remove what's gone, unless it reappears
elsewhere with the same audio hash, which is a move: its row keeps its id and the plays that hang
on it. The playlists the walk finds are read when new or changed, and those gone taken out
(playlists.refresh, R8.1.2).

Sync carries every file the scan doesn't skip (R20.15), so the walk yields them all, songs and
not: each other file is kept in the index by its whole hash (`file`), hashed on the workers when new
or changed, and each song with its non-sound fingerprint (A8.12): what the song record (A8.12)
compares to tell a change outside MusiKata's fields from none.

A partial scan (A2.4) does the same for the folders a watched change named (`Scope`): each named
folder's own files, and the folders new under it, walked whole; the folders already known (walked
before, and watched) are passed by, as their own watches report their changes. A move still has
two ends when only one is in the scope: a new file takes the row of a song with its hash whose file
is gone from wherever it was, and a song whose file went takes the row of a copy of it made while
watching (a move by copying, then removing: `copied`).

What a scan doesn't do (R2.10): take a root that isn't there for a root whose songs were all
removed, or a folder joined by a link that leads nowhere (R2.3.2) for one whose songs were; their
rows stay as they were, and the result says so. And a scan that finds more than a quarter of the
library's songs gone, and more than 20, holds their removal (`Result.held`) until the user answers
(R2.10.1), since a folder renamed or a share half mounted looks the same as songs deleted; `remove`
takes them out then. Fewer are taken out without asking."""

from __future__ import annotations

import functools
import hashlib
import itertools
import logging
import os
import sqlite3
import stat
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Executor
from dataclasses import dataclass, field, replace
from typing import Any, BinaryIO, Literal

from . import (
    albums,
    art,
    attention,
    db,
    duplicates,
    encodings,
    folders,
    misnamed,
    playlists,
    ratings,
    rootfiles,
    search,
    sortnames,
    unreadable,
)
from .clock import Clock, SystemClock
from .rootfiles import path_under as path_under  # A2.8's naming, here as ever
from .tags import EXTENSIONS, AudioInfo, TagReadError, Tags, Written, is_leftover
from .tags.compose import OWN_INFO
from .tags.read import open_song, others_of, read_whole
from .tags.safe import TMP, remove_stale

log = logging.getLogger(__name__)
BATCH = 200  # files read and written at a time (A2.2)
HASHED = 64 * 1024  # bytes of audio at each end the audio hash reads (A2.3)
IGNORE = ".musikataignore"  # a folder holding one is skipped (R2.3.1)
OWN = ".musikata"  # the root's own folder (R2.3.1, A2.8)
WAITING = ".musikata-sync"  # a transfer's waiting file's suffix (A8.14)
LOST_FOUND = "lost+found"  # a file system's own folder at a drive's top (ext4's, and others')
ASK_OVER = 20  # more songs gone than this, and over a quarter, wait on the user (R2.10.1)
NOT_SCORED = "?"  # a Read whose text's encoding wasn't scored on the worker
# told of each folder a walk lists: its path under the root, its real path, its modification time
Reached = Callable[[str, str, int], None]


@dataclass(frozen=True)
class Seen:
    """A file the walk found: its path under the root (with /), size and modification time, and
    whether it is a song (R2.2's kinds, by its extension) or another file the scan doesn't skip (a
    cover, a cue sheet, a playlist, a booklet: R20.15)."""

    path: str
    size: int
    mtime_ns: int
    song: bool = True


@dataclass
class Plan:
    """What a scan does: the files to read, and the rows whose file wasn't seen."""

    read: list[Seen] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Read:
    """A file read on a worker: its tags and audio, or why it couldn't be; and its embedded cover
    as the index keeps it (attention.cover_of: its hash and size; None: none), unless it isn't
    known (`cover_known` False: a save that didn't change it, whose row keeps what it has); and
    the encoding its Latin-1 text reads far better in (encodings.flag, A3.6), scored on the worker
    as it is read (NOT_SCORED: not yet, scored as it is written). A read that failed has its
    `error`, exact, and its `cause` in words' terms (unreadable.CAUSES, R2.8), or
    misnamed.CAUSE for a file whose first bytes are another kind than its name says, which isn't
    read as that kind (R2.3); `head_kind`, the kind its first bytes say (misnamed.found_of; None:
    not looked at, so the row keeps what it has); and its non-sound fingerprint (`nonsound`, A8.12;
    None: not worked out, as for a file MusiKata wrote itself, which the next scan works out)."""

    seen: Seen
    tags: Tags | None = None
    info: AudioInfo | None = None
    audio_hash: str | None = None
    error: str | None = None
    cover: tuple[str, int | None, int | None] | None = None
    cover_known: bool = True
    encoding: str | None = NOT_SCORED
    cause: str | None = None
    head_kind: str | None = None
    nonsound: str | None = None


@dataclass(frozen=True)
class Scope:
    """A partial scan's folders (A2.4): those named (paths under the root, "" for the root), and
    the folders known, walked before and watched, each with its real path. A known folder under a
    named one is passed by unless it is named too; one that isn't there any more is gone."""

    folders: frozenset[str]
    known: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Tree:
    """What a walk went through: each folder it walked (its path under the root, and its real
    path), the known folders it passed by, the real paths walked, so that a link leading back
    to one is skipped (R2.3.2), and the links to folders that can't be reached (R2.10)."""

    folders: dict[str, str] = field(default_factory=dict)
    passed: set[str] = field(default_factory=set)
    reals: set[str] = field(default_factory=set)
    unreachable: set[str] = field(default_factory=set)  # links leading nowhere (R2.10)
    links: set[str] = field(default_factory=set)  # the linked folders reached (R2.3.2)


@dataclass
class Result:
    """What a scan did, in counts, and for watching (A2.4): the folders it walked (path under the
    root -> real path), the known ones it found gone, the files it read, and the copies made while
    watching that a later scan may find were moves (audio hash -> path). And what it left alone
    (R2.10): `missing`, the root wasn't there, so nothing changed; `unreachable`, the links (paths
    under the root) to folders that couldn't be reached, whose songs stay; `held`, the songs gone
    whose removal waits on the user (R2.10.1), of the `songs` the library had."""

    added: int = 0
    changed: int = 0
    moved: int = 0
    removed: int = 0
    unreadable: int = 0
    unchanged: int = 0
    folders: dict[str, str] = field(default_factory=dict, repr=False)
    gone_folders: set[str] = field(default_factory=set, repr=False)
    read: list[Seen] = field(default_factory=list, repr=False)
    copied: dict[str, str] = field(default_factory=dict, repr=False)
    missing: bool = False
    unreachable: set[str] = field(default_factory=set)
    held: list[str] = field(default_factory=list, repr=False)
    songs: int = 0
    playlists: int = 0  # the playlists read, new or changed (R8.1.2)
    hashed: int = 0  # the files that aren't songs hashed, new or changed (R20.15, A8.12)
    fingerprinted: int = 0  # the songs whose non-sound fingerprint was worked out apart (A8.12)


# ---------- walking ----------


def _hidden(entry: os.DirEntry[str]) -> bool:
    """Hidden: a leading "." on Linux and macOS, the hidden attribute on Windows (R2.3.1)."""
    if entry.name.startswith("."):
        return True
    return _hidden_attribute(entry.stat(follow_symlinks=False))


def _hidden_attribute(st: os.stat_result) -> bool:
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def _link(path: str) -> bool:
    """A symbolic link, or a Windows junction (R2.3.2)."""
    return os.path.islink(path) or bool(getattr(os.path, "isjunction", bool)(path))


def own(name: str, folder: str) -> bool:
    """Whether a file or folder named `name`, in `folder` (a path under the root, "" the root),
    is MusiKata's or sync's own, never the library's, by its name alone, whatever the system hides
    (R2.3.1, R20.15): the root's .musikata (A2.8), a safe write's copy (`*.musikata-tmp`, A3.4),
    a transfer's waiting file (`*.musikata-sync`, A8.14), and the root's `lost+found`, its file
    system's own (fragments a disk check found, never music)."""
    if name.endswith((TMP, WAITING)):
        return True
    return not folder and name in (OWN, LOST_FOUND)


def is_link(path: str) -> bool:
    """Whether `path` (a system path) is a link joining a folder (R2.3.2)."""
    return _link(path)


def full_path(root: str, rel: str) -> str:
    """A path under the root (with /, "" for the root itself) as the system's path."""
    return os.path.join(root, *rel.split("/")) if rel else root


def walk(
    root: str,
    skip: Iterable[str] = (),
    images: dict[str, list[art.Image]] | None = None,
    *,
    start: str = "",
    known: Collection[str] = (),
    tree: Tree | None = None,
    reached: Reached | None = None,
    now: float | None = None,
    cues: dict[str, list[art.Image]] | None = None,
    lists: dict[str, list[playlists.Found]] | None = None,
) -> Iterator[Seen]:
    """Every file under root the scan doesn't skip (R2.3.1, R20.15): the songs (R2.2's kinds,
    `Seen.song`) and every other file, skipping hidden files and folders, folders holding
    .musikataignore, the folders the settings skip (paths under the root), and MusiKata's and
    sync's own files by their names, whatever the system hides (`own`): the root's .musikata, a
    safe write's copy, a transfer's waiting file, and the root's own `lost+found`. The copies a
    safe write left behind (A3.4; tags.is_leftover) are removed when they were last touched long
    enough before `now`, a time (none: kept). Links are followed like folders; one leading back
    to a folder already walked is skipped, and the log says so (R2.3.2), and one that leads
    nowhere, named as anything but a song, is a folder that can't be reached (R2.10). `images`, when
    given, gets each folder walked (with no images: an empty list) and its images (R5.1's kinds),
    for its albums' covers; `cues`, likewise, its `.cue` sheets, for an album in one file (A2.6),
    and `lists` its playlists (R8.1.2); each is yielded too, as a file that isn't a song.

    A partial scan (A2.4) walks from `start`, a folder under the root, and passes by the folders
    `known` under it; `tree`, when given, gets the folders walked and passed, and its real paths
    count as walked already. `reached`, when given, is told of each folder as it is listed: its
    path under the root, its real path, and its modification time just before (for watching it,
    A2.4)."""
    skipped = {s.strip("/") for s in skip}
    tree = tree if tree is not None else Tree()

    def go(folder: str, rel: str) -> Iterator[Seen]:
        real = os.path.realpath(folder)
        if real in tree.reals:
            log.info("skipped %s: it leads back to %s, already walked", rel or ".", real)
            return
        tree.reals.add(real)
        try:
            listed = os.stat(folder).st_mtime_ns
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError as e:
            if rel and _link(folder):  # a share behind a link, gone to sleep (R2.10)
                tree.unreachable.add(rel)
                log.warning("the linked folder %s can't be reached: %s; its songs are kept", rel, e)
            else:
                log.warning("couldn't read %s: %s", rel or ".", e)
            return
        if any(entry.name == IGNORE for entry in entries):
            return
        if rel and _link(folder):
            tree.links.add(rel)
        tree.folders[rel] = real
        if reached is not None:
            reached(rel, real, listed)
        if images is not None:
            images.setdefault(rel, [])
        if cues is not None:
            cues.setdefault(rel, [])
        if lists is not None:
            lists.setdefault(rel, [])
        for entry in entries:
            path = f"{rel}/{entry.name}" if rel else entry.name
            if now is not None and is_leftover(entry.name) and not entry.is_dir():
                remove_stale(entry.path, now)
                continue
            try:
                # its stat can find it gone since the listing, as a file can go at any time
                if own(entry.name, rel) or _hidden(entry) or path in skipped:
                    continue
                if entry.is_dir():  # follows links (R2.3.2)
                    if path in known:
                        tree.passed.add(path)
                    else:
                        yield from go(entry.path, path)
                    continue
                song = os.path.splitext(entry.name)[1].lower() in EXTENSIONS
                if not song and _link(entry.path) and not os.path.exists(entry.path):
                    # a link to a folder whose drive isn't there: its songs are kept (R2.10)
                    tree.unreachable.add(path)
                    log.warning("the linked folder %s can't be reached; its songs are kept", path)
                    continue
                st = entry.stat()
                if not song:
                    _aside(entry.name, st, images, cues, lists, rel)
                yield Seen(path, st.st_size, st.st_mtime_ns, song)
            except OSError as err:
                log.warning("couldn't read %s: %s", path, err)

    yield from go(full_path(root, start), start)


@dataclass(frozen=True)
class Listed:
    """A folder under the root as `listing` finds it: its path under the root ("" the root itself,
    with /), whether it is hidden, its files (each name with whether it is hidden), and whether it
    couldn't be read (what it holds unknown)."""

    folder: str
    hidden: bool = False
    files: tuple[tuple[str, bool], ...] = ()
    unreadable: bool = False


def listing(root: str, skip: Iterable[str]) -> Iterator[Listed]:
    """Every folder under the root the walk enters, each before the folders in it, lazily, with
    its files: pruned exactly where `walk` passes by (hidden folders, the folders the settings
    skip, and below a folder holding .musikataignore, which is listed with it), links followed as
    the walk follows them, one leading back to a folder already entered passed by, so the walk
    and the listing pass by the same links. A folder whose entries couldn't all be looked at is
    unreadable, what it holds unknown. What counts is `holds_nothing`'s to say, given the same
    `skip`: a listing not pruned by it passes by other links than the walk does."""
    skipped = {s.strip("/") for s in skip}
    reals: set[str] = set()

    def go(folder: str, rel: str) -> Iterator[Listed]:
        real = os.path.realpath(folder)
        if real in reals:
            return
        reals.add(real)  # as the walk adds it, before it looks inside
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            yield Listed(rel, unreadable=True)
            return
        files: list[tuple[str, bool]] = []
        folders: list[tuple[str, str]] = []
        unreadable = False
        for entry in entries:
            path = f"{rel}/{entry.name}" if rel else entry.name
            try:
                seen = _hidden(entry)
                if entry.is_dir():  # follows links (R2.3.2)
                    if not seen and path not in skipped:
                        folders.append((entry.path, path))
                else:
                    files.append((entry.name, seen))
            except OSError:  # gone, or a link that can't be looked at now: may hold anything
                unreadable = True
        yield Listed(rel, False, tuple(files), unreadable)
        if any(entry.name == IGNORE for entry in entries):
            return
        for path, under in folders:
            yield from go(path, under)

    yield from go(root, "")


def holds_nothing(listed: Iterable[Listed], skip: Iterable[str] = ()) -> bool:
    """Whether a root is empty (R20.11, A8.8): it holds no file the scan wouldn't skip (R2.3.1),
    by a listing whose folders come before the folders in them: none that `walk` would yield.
    Skipped: hidden files and folders, a folder holding .musikataignore, the folders (and files)
    the settings skip, MusiKata's and sync's own (`own`: the root's .musikata, a safe write's
    copy, a transfer's waiting file, the root's own `lost+found`, a drive's, its file system's
    own, never music: a new drive's, which only the system may read, would make it never empty),
    and whatever is in those. Any other folder that couldn't be read may hold anything: not
    empty."""
    skipped_paths = {s.strip("/") for s in skip}
    skipped: set[str] = set()
    for f in listed:
        parent = f.folder.rpartition("/")[0] if "/" in f.folder else ("" if f.folder else None)
        names = {name for name, _ in f.files}
        if (
            (parent is not None and parent in skipped)
            or f.hidden
            or (parent is not None and own(f.folder.rpartition("/")[2], parent))
            or f.folder in skipped_paths
            or IGNORE in names
        ):
            skipped.add(f.folder)
            continue
        if f.unreadable or any(
            not hidden and not own(n, f.folder) and _join(f.folder, n) not in skipped_paths
            for n, hidden in f.files
        ):
            return False
    return True


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def outside(root: str, folder: str, skip: Iterable[str] = ()) -> bool:
    """Whether a folder under the root is out of the library now: not there, or it or a folder
    above it hidden, skipped by the settings, MusiKata's or sync's own (`own`) or holding
    .musikataignore (R2.3.1)."""
    skipped = {s.strip("/") for s in skip}
    if not os.path.isdir(root) or os.path.exists(os.path.join(root, IGNORE)):
        return True
    parts = folder.split("/") if folder else []
    for n, name in enumerate(parts):
        path = full_path(root, "/".join(parts[: n + 1]))
        if name.startswith(".") or "/".join(parts[: n + 1]) in skipped:
            return True
        if own(name, "/".join(parts[:n])):
            return True
        try:
            if _hidden_attribute(os.stat(path, follow_symlinks=False)):
                return True  # pragma: no cover - Windows' hidden attribute: tier 3 (R2.3.1)
        except OSError:
            return True  # not there
        if not os.path.isdir(path) or os.path.exists(os.path.join(path, IGNORE)):
            return True
    return False


def unreachable_link(root: str, folder: str) -> str | None:
    """The link at or above `folder` (a path under the root) that leads nowhere, if there is one
    (R2.10): the folder it joins (R2.3.2) can't be reached."""
    parts = folder.split("/") if folder else []
    for n in range(len(parts)):
        path = "/".join(parts[: n + 1])
        full = full_path(root, path)
        if _link(full) and not os.path.exists(full):
            return path
    return None


def under(path: str, folders: Collection[str]) -> bool:
    """Whether `path` (under the root) is in one of `folders` or beneath it."""
    return any(path == f or path.startswith(f + "/") for f in folders)


def _aside(
    name: str,
    st: os.stat_result,
    images: dict[str, list[art.Image]] | None,
    cues: dict[str, list[art.Image]] | None,
    lists: dict[str, list[playlists.Found]] | None,
    folder: str,
) -> None:
    """A file that isn't a song noted in its folder's list beside the walk, when it is one of
    theirs and that list is kept: an image (R5.1), a cue sheet (A2.6), a playlist (R8.1.2)."""
    if art.is_image(name):
        if images is not None:
            images[folder].append(art.Image(name, st.st_size, st.st_mtime_ns))
    elif name.lower().endswith(attention.CUE):
        if cues is not None:
            cues[folder].append(art.Image(name, st.st_size, st.st_mtime_ns))
    elif playlists.kind_of(name) is not None and lists is not None:
        lists[folder].append(playlists.Found(name, st.st_size, st.st_mtime_ns))


def walk_scope(
    root: str,
    scope: Scope,
    skip: Iterable[str] = (),
    images: dict[str, list[art.Image]] | None = None,
    tree: Tree | None = None,
    reached: Reached | None = None,
    now: float | None = None,
    cues: dict[str, list[art.Image]] | None = None,
    lists: dict[str, list[playlists.Found]] | None = None,
) -> Iterator[Seen]:
    """The files a partial scan sees (A2.4), songs and not, as `walk` yields them: each named
    folder's own files and those of the folders new under it, each named folder walked once,
    whether named or found new under another. A named folder out of the library now (`outside`)
    is walked not at all. `reached`, `now`, `cues` and `lists`: as for `walk`."""
    tree = tree if tree is not None else Tree()
    named = sorted(scope.folders)
    # the known folders count as walked (R2.3.2), but for the named ones, walked again here
    tree.reals |= set(scope.known.values()) - {os.path.realpath(full_path(root, f)) for f in named}
    for folder in named:
        link = unreachable_link(root, folder)
        if link is not None:  # behind a link that leads nowhere now: its songs are kept (R2.10)
            tree.unreachable.add(link)
            continue
        if folder in tree.folders or outside(root, folder, skip):
            continue
        yield from walk(
            root, skip, images, start=folder, known=scope.known, tree=tree, reached=reached,
            now=now, cues=cues, lists=lists,
        )  # fmt: skip
    tree.passed -= set(tree.folders)


def in_scope(folder: str, scope: Scope, tree: Tree) -> bool:
    """Whether a partial scan answers for what is in `folder`: a folder it walked, or one under a
    named folder that no known folder it passed by holds (a folder gone, or out of the library)."""
    if folder in tree.folders:
        return True
    while True:
        if folder in scope.folders:
            return True
        if folder in tree.passed or not folder:
            return False
        folder = folder.rpartition("/")[0]


def plan(
    seen: Iterable[Seen],
    indexed: Mapping[str, tuple[int, int]],
    expected: Mapping[str, tuple[int, int]] | None = None,
    failed: Collection[str] = (),
) -> Plan:
    """The files whose size or modification time differ from their row, or that have none, and
    the rows no file was seen for (R2.3: an unchanged file costs one stat). A file `expected` with
    that size and modification time (MusiKata's own write, A2.4) isn't read: the write updates its
    row itself. A file whose row is `failed` (it couldn't be read) is read again whatever its size
    and time: what failed it, a permission or a drive, is often fixed outside the file (R2.3)."""
    p = Plan()
    found: set[str] = set()
    expected = expected or {}
    for s in seen:
        found.add(s.path)
        now = (s.size, s.mtime_ns)
        if s.path in failed or (indexed.get(s.path) != now and expected.get(s.path) != now):
            p.read.append(s)
    p.gone = sorted(set(indexed) - found)
    return p


# ---------- the audio hash (A2.3) ----------


def audio_range(f: BinaryIO, size: int, kind: str) -> tuple[int, int]:
    """Where a file's audio is, without its tag blocks: (start, end) in bytes. Retagging a file
    doesn't move what's between them, so the hash of A2.3 stays the same."""
    head = f.read(min(size, 1 << 16))
    start, end = 0, size
    if kind == "mp3":
        if head[:3] == b"ID3" and len(head) >= 10:
            start = 10 + _synchsafe(head[6:10]) + (10 if head[5] & 0x10 else 0)
        f.seek(max(0, size - 128))
        if f.read(3) == b"TAG":
            end = size - 128
        f.seek(max(0, end - 32))
        footer = f.read(32)
        if footer[:8] == b"APETAGEX":
            end -= int.from_bytes(footer[12:16], "little") + (32 if footer[23] & 0x80 else 0)
    elif kind == "flac":
        start = _flac_audio(f)
    elif kind in ("aac", "alac", "m4a"):
        start, end = _chunk(f, size, b"mdat", "mp4", at=0)
    elif kind == "wav":
        start, end = _chunk(f, size, b"data", "riff", at=12)
    elif kind == "aiff":
        start, end = _chunk(f, size, b"SSND", "iff", at=12)
    elif kind in ("vorbis", "opus"):
        start = _ogg_audio(f, size)
    return min(start, size), max(min(end, size), min(start, size))


def _synchsafe(b: bytes) -> int:
    return (b[0] & 127) << 21 | (b[1] & 127) << 14 | (b[2] & 127) << 7 | (b[3] & 127)


def _flac_audio(f: BinaryIO) -> int:
    f.seek(4)
    pos = 4
    while True:
        h = f.read(4)
        if len(h) < 4:
            return pos
        pos += 4 + int.from_bytes(h[1:4], "big")
        if h[0] & 0x80:  # the last metadata block
            return pos
        f.seek(pos)


def _chunk(f: BinaryIO, size: int, cid: bytes, layout: str, at: int) -> tuple[int, int]:
    """The body of the first top-level chunk named cid, from byte `at`. `layout` is "mp4" (a
    big-endian size counting its header, then the name; 1 means a 64-bit size follows), "riff"
    (the name, then a little-endian size of the body, padded to even) or "iff" (the same,
    big-endian: AIFF)."""
    pos = at
    while pos + 8 <= size:
        f.seek(pos)
        h = f.read(8)
        if len(h) < 8:
            break
        if layout == "mp4":
            name, n, head = h[4:8], int.from_bytes(h[:4], "big"), 8
            if n == 1:
                n, head = int.from_bytes(f.read(8), "big"), 16
            if name == cid:
                return pos + head, min(size, pos + n)
            if n < head:
                break
            pos += n
        else:
            order: Literal["big", "little"] = "little" if layout == "riff" else "big"
            name, n = h[:4], int.from_bytes(h[4:8], order)
            if name == cid:
                return pos + 8, min(size, pos + 8 + n)
            pos += 8 + n + (n & 1)
    return 0, size


def _ogg_audio(f: BinaryIO, size: int) -> int:
    """The first Ogg page whose granule position isn't 0: the header pages, where the comments
    are, all have 0."""
    pos = 0
    while pos + 27 <= size:
        f.seek(pos)
        h = f.read(27)
        if h[:4] != b"OggS" or len(h) < 27:
            break
        segments = f.read(h[26])
        if int.from_bytes(h[6:14], "little") not in (0, (1 << 64) - 1):
            return pos
        pos += 27 + h[26] + sum(segments)
    return 0


def _audio_digest(f: BinaryIO, start: int, end: int) -> str:
    h = hashlib.sha256((end - start).to_bytes(8, "little"))
    f.seek(start)
    h.update(f.read(min(HASHED, end - start)))
    if end - start > HASHED:
        f.seek(max(start + HASHED, end - HASHED))
        h.update(f.read(end - max(start + HASHED, end - HASHED)))
    return h.hexdigest()


CHUNK = 1 << 20  # bytes read at a time to hash a file's whole, or what isn't its sound


def _chunks(f: BinaryIO, start: int, end: int) -> Iterator[bytes]:
    """The bytes from `start` to `end`, a chunk at a time."""
    f.seek(start)
    left = end - start
    while left > 0:
        chunk = f.read(min(left, CHUNK))
        if not chunk:
            return
        yield chunk
        left -= len(chunk)


def _nonsound_digest(f: BinaryIO, size: int, start: int, end: int) -> str:
    h = hashlib.sha256(start.to_bytes(8, "little"))
    for chunk in itertools.chain(_chunks(f, 0, start), _chunks(f, end, size)):
        h.update(chunk)
    return h.hexdigest()


def audio_hash(path: str, kind: str) -> str:
    """A2.3's hash: the first and last 64 KB of the audio, and its length, so retagging a file
    doesn't change it and two copies of a song match."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        start, end = audio_range(f, size, kind)
        return _audio_digest(f, start, end)


NONSOUND = b"musikata nonsound 2\n"  # the fingerprint's form (A8.12): MusiKata's fields left out
PADDING = frozenset({b"free", b"skip", b"wide", b"JUNK", b"junk", b"PAD ", b"pad ", b"FLLR"})
_MP4_BOXES = frozenset({b"moov", b"trak", b"mdia", b"minf", b"stbl", b"dinf", b"edts", b"udta",
                        b"mvex", b"moof", b"traf"})  # fmt: skip


def nonsound(path: str, kind: str) -> str:
    """The non-sound fingerprint (A8.12) of the song at `path`, read as `kind`, from one opening
    of it (`song_hashes`)."""
    return hashes(path, kind)[1]


def hashes(path: str, kind: str) -> tuple[str, str]:
    """A song's audio hash (A2.3) and non-sound fingerprint (A8.12), from one opening of it: its
    tags read through it (`others_of`), then its bytes (`song_hashes`)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        try:
            k, found = open_song(path, _name_of(path, kind), f)
            others: Sequence[tuple[str, str]] | None = others_of(k, found, f)
        except TagReadError, ValueError:
            others = None
        return song_hashes(f, size, kind, others)


def _name_of(path: str, kind: str) -> str:
    """A name whose extension says `kind` (a misnamed file is read as the kind it is)."""
    ext = {"vorbis": ".ogg", "aac": ".m4a", "alac": ".m4a", "aiff": ".aiff"}.get(kind, f".{kind}")
    return path if EXTENSIONS.get(os.path.splitext(path)[1].lower()) == kind else path + ext


def song_hashes(
    f: BinaryIO, size: int, kind: str, others: Sequence[tuple[str, str]] | None
) -> tuple[str, str]:
    """A song's audio hash (A2.3) and its non-sound fingerprint (A8.12), from the file open as
    `f` (`size` bytes, read as `kind`) and what its tags hold that isn't MusiKata's (`others`,
    tags.read.others_of; None: its tags couldn't be read). The fingerprint covers what MusiKata
    doesn't manage: those others, then each part of the file outside both its tag blocks and
    its audio (`outside_parts`), each with its length; so an edit of MusiKata's fields by any
    program, a tag block grown or its padding changed, leaves it as it was, and another
    program's frame or the file's other blocks change it. A file whose tags or blocks can't be
    read is fingerprinted by its bytes outside the audio (`raw_nonsound`)."""
    f.seek(0)
    start, end = audio_range(f, size, kind)
    audio = _audio_digest(f, start, end)
    parts = outside_parts(f, size, kind) if others is not None else None
    if others is None or parts is None:
        return audio, _nonsound_digest(f, size, start, end)
    h = hashlib.sha256(NONSOUND)
    for key, value in others:
        for text in (key, value):
            data = text.encode("utf-8")
            h.update(len(data).to_bytes(8, "little") + data)
    h.update(b"\xff" * 8)  # the others end; the file's parts follow
    for part in parts:
        h.update(len(part).to_bytes(8, "little") + part)
    return audio, h.hexdigest()


def raw_nonsound(path: str, kind: str) -> str:
    """The bytes before the audio, as an 8-byte little-endian count, then those bytes and the
    bytes after its end, hashed: the fingerprint of a song whose tags can't be read."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        start, end = audio_range(f, size, kind)
        return _nonsound_digest(f, size, start, end)


def outside_parts(f: BinaryIO, size: int, kind: str) -> list[bytes] | None:
    """The parts of a song's file outside both its tag blocks and its audio, in order, each as
    its kind's id then its body (A8.12); None when its layout can't be read. MP3: none (the
    ID3v2 tag with its padding, ID3v1 and APEv2 are tags, the rest audio). FLAC: each metadata
    block but the comments, pictures and padding. Ogg: each header packet but the comments'.
    MP4: each atom but the audio (`mdat`), padding and `udta`'s `meta` (the tags), a chunk
    offset table by its count alone (a tag grown moves the audio). WAV and AIFF: each chunk but
    the audio, the ID3 tag and padding; RIFF INFO's items but MusiKata's own."""
    from mutagen import MutagenError  # an Ogg page's own

    try:
        if kind == "flac":
            return _flac_parts(f, size)
        if kind in ("vorbis", "opus"):
            return _ogg_parts(f, size)
        if kind in ("aac", "alac", "m4a"):
            return _mp4_parts(f, 0, size, top=True)
        if kind in ("wav", "aiff"):
            return _riff_parts(f, size, kind)
    except (OSError, ValueError, EOFError, MutagenError) as e:
        log.debug("a file's layout couldn't be read: %s", e)
        return None
    return []


def _read_exact(f: BinaryIO, n: int) -> bytes:
    data = f.read(n)
    if len(data) < n:
        raise EOFError("cut short")
    return data


def _flac_parts(f: BinaryIO, size: int) -> list[bytes]:
    f.seek(0)
    if f.read(4) != b"fLaC":
        raise ValueError("not FLAC")
    out, pos = [], 4
    while pos + 4 <= size:
        f.seek(pos)
        h = _read_exact(f, 4)
        n = int.from_bytes(h[1:4], "big")
        kind = h[0] & 0x7F
        if kind not in (1, 4, 6):  # padding, the comments, a picture: the tags
            out.append(bytes([kind]) + _read_exact(f, n))
        pos += 4 + n
        if h[0] & 0x80:
            break
    return out


def _ogg_parts(f: BinaryIO, size: int) -> list[bytes]:
    from mutagen.ogg import OggPage

    f.seek(0)
    pages: list[Any] = []
    while f.tell() < size:
        page = OggPage(f)  # type: ignore[no-untyped-call]  # Mutagen's own, untyped
        if page.position not in (0, -1) and pages:
            break
        pages.append(page)
    packets: list[bytes] = OggPage.to_packets(pages, strict=False) if pages else []  # type: ignore[no-untyped-call]  # noqa: E501
    return [p for i, p in enumerate(packets) if i != 1]  # the second: the comments


def _mp4_parts(f: BinaryIO, at: int, end: int, top: bool = False, udta: bool = False
               ) -> list[bytes]:  # fmt: skip
    out, pos = [], at
    while pos + 8 <= end:
        f.seek(pos)
        h = _read_exact(f, 8)
        n, name, head = int.from_bytes(h[:4], "big"), h[4:8], 8
        if n == 1:
            n, head = int.from_bytes(_read_exact(f, 8), "big"), 16
        elif n == 0 and top:
            n = end - pos
        if n < head or pos + n > end:
            raise ValueError("an atom past its box")
        body = (pos + head, pos + n)
        if name in PADDING or (top and name == b"mdat") or (udta and name == b"meta"):
            pass
        elif name in _MP4_BOXES:
            out.append(b"[" + name)
            out += _mp4_parts(f, *body, udta=name == b"udta")
            out.append(b"]" + name)
        elif name in (b"stco", b"co64"):  # the chunks' offsets: where the audio is, not what
            f.seek(body[0] + 4)
            out.append(name + _read_exact(f, 4))
        else:
            f.seek(body[0])
            out.append(name + _read_exact(f, body[1] - body[0]))
        pos += n
    return out


def _riff_parts(f: BinaryIO, size: int, kind: str) -> list[bytes]:
    f.seek(0)
    head = _read_exact(f, 12)
    order: Literal["big", "little"] = "little" if kind == "wav" else "big"
    audio = b"data" if kind == "wav" else b"SSND"
    out, pos = [head[8:12]], 12
    while pos + 8 <= size:
        f.seek(pos)
        h = _read_exact(f, 8)
        cid, n = h[:4], int.from_bytes(h[4:8], order)
        body = _read_exact(f, min(n, size - pos - 8)) if cid != audio else b""
        if cid == audio or cid in PADDING or cid.lower() == b"id3 ":
            pass
        elif cid == b"LIST" and body[:4] == b"INFO":
            out += _info_parts(body)
        else:
            out.append(cid + body)
        pos += 8 + n + (n & 1)
    return out


def _info_parts(body: bytes) -> list[bytes]:
    """A RIFF INFO list's items but MusiKata's own (compose.OWN_INFO), each its id and text."""
    out, pos = [], 4
    while pos + 8 <= len(body):
        sid = body[pos : pos + 4]
        n = int.from_bytes(body[pos + 4 : pos + 8], "little")
        if sid.decode("latin-1") not in OWN_INFO:
            out.append(b"INFO" + sid + body[pos + 8 : pos + 8 + n].rstrip(b"\0"))
        pos += 8 + n + (n & 1)
    return out


def whole_hash(path: str) -> str:
    """SHA-256 of the whole file (A8.10's `sha256`): what names a file that isn't a song, and
    stands for its non-sound fingerprint too (A8.12)."""
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# ---------- reading and writing ----------


def read_one(root: str, seen: Seen) -> Read:
    """A worker's job (docs/process/coding.md, "Jobs are plain functions"): one file's tags, audio
    hash and non-sound fingerprint (A8.12), or why they couldn't be read. Its first bytes are
    looked at first (R2.3): a file whose bytes are another kind than its name says isn't read as
    that kind, which might "read" it wrongly, but kept as one to rename (`misread`)."""
    path = os.path.join(root, *seen.path.split("/"))
    head = unreadable.head_of(path)
    found = misnamed.found_of(head[0] if head is not None else None)
    if found is not None and misnamed.wrong(seen.path, found):
        return misread(seen, path, found)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:  # its tags, pictures and hashes from one opening (A8.12)
            whole = read_whole(fh, path)
            t, info = whole.tags, whole.info
            cover = attention.cover_of(whole.pictures) if t.has_cover else None
            digest, outside = song_hashes(fh, size, info.kind, whole.others)
        return Read(seen, t, info, digest, cover=cover, encoding=encodings.flag(t),
                    head_kind=found, nonsound=outside)  # fmt: skip
    except TagReadError as e:
        return Read(seen, error=str(e), cause=unreadable.why(e, path), head_kind=found)
    except OSError as e:
        return Read(seen, error=e.strerror or str(e), cause=unreadable.why(e, path),
                    head_kind=found)  # fmt: skip
    except Exception as e:  # noqa: BLE001  (a file no reader expected: listed, and the scan goes on)
        log.exception("reading %s", path)
        return Read(seen, error=f"{type(e).__name__}: {e}", cause=unreadable.OTHER,
                    head_kind=found)  # fmt: skip


def misread(seen: Seen, path: str, found: str) -> Read:
    """A file whose first bytes are the kind `found`, not the one its name says (R2.8's Wrong
    extension): not read, kept as a file to rename (misnamed.CAUSE) with its audio hash as that
    kind has it (A2.3), so a rename outside MusiKata is a move that keeps its row, and its
    non-sound fingerprint as that kind has it (A8.12)."""
    digest: str | None
    outside: str | None
    try:
        digest, outside = hashes(path, found)
    except OSError:
        digest = outside = None
    return Read(seen, audio_hash=digest, error=misnamed.error_of(seen.path, found),
                cause=misnamed.CAUSE, head_kind=found, nonsound=outside)  # fmt: skip


def read_again(root: str, index: db.Index, workers: Executor, path: str) -> Read | None:
    """The file at `path` (under the root) read again now, whatever its size and time (R2.8's
    Retry), on a worker, and its row written from what the read gave: a song like any other when
    it reads, its new error when not. A file that can't even be looked at keeps its row with that
    error, for the next scan to take out if it is gone (A2.2); a path with no row is left alone
    (None)."""
    full = full_path(root, path)
    try:
        st = os.stat(full)
    except OSError as e:
        error, cause = e.strerror or str(e), unreadable.why(e, full)
        log.warning("couldn't read %s again: %s", full, error)

        def failed(c: sqlite3.Connection) -> bool:
            done = c.execute("UPDATE song SET error = ?, error_cause = ? WHERE path = ?",
                             (error, cause, path))  # fmt: skip
            return done.rowcount > 0

        if not index.write(failed).result():
            return None
        return Read(Seen(path, 0, -1), error=error, cause=cause)
    r = workers.submit(read_one, root, Seen(path, st.st_size, st.st_mtime_ns)).result()
    if r.error is not None:  # read on a worker process, whose own log goes nowhere (R14.1)
        log.warning("couldn't read %s again: %s", full, r.error)

    def write(c: sqlite3.Connection) -> bool:
        if c.execute("SELECT 1 FROM song WHERE path = ?", (path,)).fetchone() is None:
            return False  # taken out meanwhile: the next scan finds it if it is there
        write_batch(c, [r], {})
        return True

    return r if index.write(write).result() else None


CHECKED = 1000  # songs whose first bytes one step of the background look reads (R2.3)


def check_heads(
    root: str,
    index: db.Index,
    workers: Callable[[], Executor],
    limit: int = CHECKED,
    head: Callable[[str], bytes | None] | None = None,
) -> tuple[int, int]:
    """One step of the background look at the songs an index had before it kept the kind their
    first bytes say (db's version 20, R2.3): up to `limit` of them looked at, their first bytes
    alone (misnamed.look; `head`, a stand-in for the reading of them), and the kinds kept; each
    whose bytes are another kind than its name says read again whole (`read_again`, on
    `workers()`, asked for only then), so it is kept as a file to rename (R2.8). How many were
    looked at (0: none is left) and how many of those were read again."""
    songs = misnamed.unchecked(index.read(), limit)
    if not songs:
        return 0, 0
    found = misnamed.look(root, songs) if head is None else misnamed.look(root, songs, head)
    index.write(lambda c: misnamed.keep_found(c, found)).result()
    wrong = misnamed.misnamed_paths(index.read(), found)
    for path in wrong:
        read_again(root, index, workers(), path)
    if wrong:
        log.info("%d files whose first bytes are another kind than their names say: %s",
                 len(wrong), ", ".join(wrong[:5]))  # fmt: skip
    return len(songs), len(wrong)


def _place(path: str) -> dict[str, object]:
    """A song's folder and its file name's sort key (R2.9.2), for the Folders view (A2.7)."""
    folder, _, name = path.rpartition("/")
    return {"folder": folder, "name_key": sortnames.key_of(name)}


def _values(r: Read) -> dict[str, object]:
    t = r.tags or Tags()
    i = r.info
    row: dict[str, object] = {
        "path": r.seen.path, "size": r.seen.size, "mtime_ns": r.seen.mtime_ns,
        "kind": i.kind if i else None, "length": i.length if i else None,
        "bitrate": i.bitrate if i else None, "sample_rate": i.sample_rate if i else None,
        "channels": i.channels if i else None, "bits": i.bits or None if i else None,
        "audio_hash": r.audio_hash, "nonsound": r.nonsound, "error": r.error,
        "error_cause": r.cause,
        **_place(r.seen.path),
    }  # fmt: skip
    row.update({name: getattr(t, name) for name in db.FIELDS})
    row["file_rating"] = t.rating  # the file's; the rating shown is ratings.py's to work out
    # Needs attention's (A2.6): the names, case and spacing aside, and the embedded cover
    row["artist_nk"] = attention.name_key(t.artist)
    row["albumartist_nk"] = attention.name_key(t.albumartist)
    row["album_nk"] = attention.album_pair(t.album, t.albumartist, t.artist)
    row["copy_key"] = duplicates.song_key(t.artist, t.title)  # likely copies' (R2.12)
    # text held as Latin-1, and the encoding that reads it far better (A3.6, R4.10)
    row["latin1"] = ",".join(t.latin1) or None
    row["encoding"] = encodings.flag(t) if r.encoding == NOT_SCORED else r.encoding
    if r.head_kind is not None:
        row["head_kind"] = r.head_kind
    if r.cover_known:
        key, width, height = r.cover if r.cover is not None else (None, None, None)
        row.update(cover_key=key, cover_width=width, cover_height=height)
    return row


def write_batch(
    c: sqlite3.Connection,
    batch: list[Read],
    moves: dict[str, str],
    images: Mapping[str, list[art.Image]] | None = None,
    added: float | None = None,
) -> Result:
    """One batch into the index, in the writer's transaction: each file's row added or replaced,
    or, for a new path whose audio hash a gone row has (`moves`: hash -> old path), that row moved
    here (A2.2, step 4); and the albums and artists those songs left or joined summarized again
    (R2.5), with `images`, each folder's images, for their covers, then the folders they left or
    joined and those above them (A2.7). A song new to the index is added (`song.added`, R8.9) at
    `added` (a scan's time), or at its file's modification time when that is None; a row kept,
    moved here included, keeps its own, and one that has none gets its file's."""
    res = Result()
    touched = albums.Touched()
    places: set[str] = set()
    written: list[int] = []
    for r in batch:
        values = _values(r)
        old = moves.pop(r.audio_hash, None) if r.audio_hash else None
        row = c.execute("SELECT id FROM song WHERE path = ?", (old or r.seen.path,)).fetchone()
        places.update(albums.folder_of(p) for p in (old or r.seen.path, r.seen.path))
        modified = r.seen.mtime_ns / 1e9
        if row:
            sets = ", ".join(f"{k} = :{k}" for k in values)
            c.execute(f"UPDATE song SET {sets}, added = coalesce(added, :added) WHERE id = :id",
                      {**values, "id": row[0], "added": modified})  # fmt: skip
            song_id = row[0]
            if old:
                rootfiles.moved(c, song_id)  # its plays go with it (A2.8)
                res.moved += 1
            else:
                res.changed += 1
        else:
            values["added"] = added if added is not None else modified
            cols = ", ".join(values)
            c.execute(
                f"INSERT INTO song ({cols}) VALUES ({', '.join(':' + k for k in values)})", values
            )
            song_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            res.added += 1
        res.unreadable += r.error is not None and r.cause != misnamed.CAUSE
        c.execute("DELETE FROM song_genre WHERE song_id = ?", (song_id,))
        for n, g in enumerate(r.tags.genres if r.tags else ()):
            c.execute("INSERT INTO song_genre VALUES (?, ?, ?)", (song_id, n, g))
        albums.place(c, song_id, touched)
        written.append(song_id)
    search.index_songs(c, written)
    rootfiles.link(c, written)  # plays waiting for these songs, by path or hash (A2.8)
    ratings.link(c, written)  # and ratings kept beside them (R10.3)
    albums.refresh(c, touched, images)
    places |= albums.folders_of(c, touched.albums)  # an album's cover changed through another
    folders.refresh(c, places, images)
    return res


def wrote(c: sqlite3.Connection, root: str, written: Iterable[Written]) -> Result:
    """In the writer's transaction: the rows of the songs MusiKata wrote itself (A2.4; tags.save),
    each updated from what its file was read back as, with the size and modification time the
    write left it with, so no scan reads it again (`plan`). A file outside the root is passed
    by, and the log says so. A song whose rating ratings.json keeps (R10.3) keeps its file's
    rating as it was: the rating it reads as is the one kept there (ratings.Writing). Its
    non-sound fingerprint is left to the next scan to work out (`fingerprint`): the write changed
    it, and it isn't read here."""
    batch = []
    rule = c.execute("SELECT everything FROM rating_rule").fetchone()
    write_ratings = not (rule and rule[0])
    for w in written:
        rel = path_under(root, w.path)
        if rel is None:
            log.warning("didn't index %s: it isn't under %s", w.path, root)
            continue
        t = w.tags
        if not ratings.in_file(w.info.kind, write_ratings):  # its rating is ratings.json's
            had = c.execute("SELECT file_rating FROM song WHERE path = ?", (rel,)).fetchone()
            t = replace(t, rating=had[0] if had is not None else None)
        # its cover as written, when the save changed it; else the row keeps the one it has
        changed = "cover" in w.changed
        cover = attention.cover_of([w.cover_after]) if changed and w.cover_after else None
        batch.append(Read(Seen(rel, w.size, w.mtime_ns), t, w.info, w.audio_hash, cover=cover,
                          cover_known=changed or not t.has_cover))  # fmt: skip
    return write_batch(c, batch, {})


# a song's row but its id and path: what a take-over (`take_over`) copies from the copy's row
ROW = ("size", "mtime_ns", "kind", "length", "bitrate", "sample_rate", "channels", "bits",
       "audio_hash", "error", "error_cause", *db.FIELDS, "file_rating", "artist_nk",
       "albumartist_nk", "album_nk", "cover_key", "cover_width", "cover_height", "cue", "copy_key",
       "latin1", "encoding", "head_kind", "nonsound")  # fmt: skip


def take_over(c: sqlite3.Connection, old: str, new: str, touched: albums.Touched) -> bool:
    """A move by copying, then removing (A2.2, A2.4): the row of the song at `old`, whose file
    went, becomes the song at `new`, a copy of it made while watching, which loses its own row; so
    the song keeps its id, and what hangs on it. False when either row isn't there."""
    keep = c.execute("SELECT id FROM song WHERE path = ?", (old,)).fetchone()
    copy = c.execute("SELECT id FROM song WHERE path = ?", (new,)).fetchone()
    if keep is None or copy is None:
        return False
    values = c.execute(f"SELECT {', '.join(ROW)} FROM song WHERE id = ?", copy).fetchone()
    genres = [g for (g,) in c.execute(
        "SELECT genre FROM song_genre WHERE song_id = ? ORDER BY position", copy
    )]  # fmt: skip
    albums.forget(c, [new], touched)
    c.execute("DELETE FROM song_fts WHERE rowid = ?", copy)
    c.execute("DELETE FROM song WHERE id = ?", copy)
    sets = ", ".join(f"{k} = ?" for k in ROW)
    place = _place(new)
    c.execute(
        f"UPDATE song SET path = ?, folder = ?, name_key = ?, {sets} WHERE id = ?",
        (new, place["folder"], place["name_key"], *values, keep[0]),
    )
    c.execute("DELETE FROM song_genre WHERE song_id = ?", keep)
    c.executemany(
        "INSERT INTO song_genre VALUES (?, ?, ?)", [(keep[0], n, g) for n, g in enumerate(genres)]
    )
    albums.place(c, keep[0], touched)
    search.index_songs(c, [keep[0]])
    rootfiles.moved(c, keep[0])
    ratings.link(c, [keep[0]])
    return True


def _rows(
    c: sqlite3.Connection, scope: Scope | None, tree: Tree
) -> list[tuple[str, int, int, str, bool]]:
    """(path, size, modification time, audio hash, whether its read failed) of the rows a scan
    answers for: all of them, or a partial scan's (`in_scope`)."""
    cols = "SELECT path, size, mtime_ns, audio_hash, error IS NOT NULL FROM song"
    if scope is None or "" in scope.folders:
        rows = c.execute(cols).fetchall()
    else:
        rows = []
        for f in sorted(scope.folders):  # by the path's index: f/ up to f0, "0" following "/"
            rows += c.execute(f"{cols} WHERE path >= ? AND path < ?", (f + "/", f + "0"))
    if scope is None:
        return rows
    return [r for r in rows if in_scope(r[0].rpartition("/")[0], scope, tree)]


def _elsewhere(
    c: sqlite3.Connection,
    root: str,
    batch: list[Read],
    indexed: Mapping[str, object],
    moves: dict[str, str],
) -> dict[str, str]:
    """For a partial scan's new files, the other end of a move outside its scope (A2.4): a song
    with the file's audio hash whose file is gone is a move, put in `moves`; one whose file is
    still there makes the new file a copy (audio hash -> its path), which this returns."""
    copies: dict[str, str] = {}
    for r in batch:
        h = r.audio_hash
        if not h or r.seen.path in indexed or h in moves:
            continue
        others = [p for (p,) in c.execute("SELECT path FROM song WHERE audio_hash = ?", (h,))]
        gone = next((p for p in others if not os.path.exists(full_path(root, p))), None)
        if gone is not None:
            moves[h] = gone
        elif others:
            copies[h] = r.seen.path
    return copies


def _remove(
    c: sqlite3.Connection,
    remove: list[str],
    taken: Mapping[str, str],
    images: Mapping[str, list[art.Image]] | None,
) -> int:
    """In the writer's transaction: the songs at `remove` taken out of the index, and those at
    `taken`'s keys taken over by the copies its values name (`take_over`); their albums, artists
    and folders summarized again (A2.7). The number taken out."""
    touched = albums.Touched()
    moved = sum(take_over(c, old, new, touched) for old, new in taken.items())
    albums.forget(c, remove, touched)
    search.forget(c, remove)
    c.executemany("DELETE FROM song WHERE path = ?", [(p,) for p in remove])
    rootfiles.link(c)  # the plays of a song gone may stand for a copy of it (A2.8)
    albums.refresh(c, touched, images)
    places = {albums.folder_of(p) for p in [*remove, *taken, *taken.values()]}
    places |= albums.folders_of(c, touched.albums)
    if images is not None:
        albums.refresh_folders(c, images)  # covers added or changed beside unchanged songs
        places |= set(folders.stale_images(c, images))
    folders.refresh(c, places, images)
    return moved


def remove(root: str, index: db.Index, paths: Collection[str]) -> int:
    """Takes the songs at `paths` out of the index, those whose file still isn't there: the songs
    a scan held (R2.10.1), once the user says Remove. A song whose file came back meanwhile stays,
    and with the root gone again, every one does. The number taken out."""
    if not os.path.isdir(root):
        log.warning("didn't take out the songs missing from %s: it isn't there", root)
        return 0
    gone = [p for p in paths if not os.path.exists(full_path(root, p))]

    def write(c: sqlite3.Connection) -> int:
        known = [p for p in gone if c.execute("SELECT 1 FROM song WHERE path = ?", (p,)).fetchone()]
        _remove(c, known, {}, None)
        return len(known)

    removed: int = index.write(write).result()
    log.info("took %d songs missing from %s out of the library", removed, root)
    return removed


def forget(index: db.Index, folder: str) -> int:
    """Takes the songs beneath `folder` (a path under the root) out of the index whether their
    files are there or not, with the folders' rows and the other files' (R20.15): a folder
    ignored (R2.11.1) leaves the library at once. The number of songs taken out."""

    def write(c: sqlite3.Connection) -> int:
        known = [p for (p,) in c.execute(
            "SELECT path FROM song WHERE path >= ? AND path < ?", (folder + "/", folder + "0")
        )]  # fmt: skip
        _remove(c, known, {}, None)
        c.execute("DELETE FROM file WHERE path >= ? AND path < ?", (folder + "/", folder + "0"))
        return len(known)

    taken: int = index.write(write).result()
    log.info("took the %d songs beneath %s, ignored, out of the library", taken, folder)
    return taken


def ignored_folders(root: str, skip: Iterable[str] = ()) -> list[str]:
    """The folders under the root a `.musikataignore` keeps out of the library (R2.11.1), with
    `/`, in order: what Settings lists beside the folders it skips (R13.2). Hidden folders, the
    root's `.musikata` and the folders `skip` names aren't looked in; a folder that can't be listed
    is passed by."""
    skipped, found, seen = set(skip), [], set()

    def look(folder: str, rel: str) -> None:
        real = os.path.realpath(folder)
        if real in seen:  # a link back to a folder looked in already (R2.3.2)
            return
        seen.add(real)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            return
        if rel and any(e.name == IGNORE for e in entries):
            found.append(rel)
            return
        for e in entries:
            sub = f"{rel}/{e.name}" if rel else e.name
            try:
                if _hidden(e) or sub in skipped:  # the root's .musikata is hidden too
                    continue
                if e.is_dir():
                    look(e.path, sub)
            except OSError:
                continue

    look(root, "")
    return found


def unignore(root: str, folder: str) -> bool:
    """Takes a folder's `.musikataignore` away (Settings' list, R13.2), so the next scan walks it
    again; whether it could be."""
    path = os.path.join(full_path(root, folder), IGNORE)
    try:
        os.remove(path)
    except FileNotFoundError:
        return True
    except OSError as e:
        log.warning("couldn't remove %s: %s", path, e)
        return False
    log.info("removed %s: %s is back in the library", path, folder)
    return True


def ignore(root: str, folder: str) -> str:
    """Ignore this folder (R2.11.1): the `.musikataignore` of R2.3.1 written in `folder` (a path
    under the root, never the root itself), empty, so every scan passes it by; its whole path.
    One there already is left as it is. Raises OSError when it can't be written."""
    if not folder:
        raise ValueError("the root itself can't be ignored")
    path = os.path.join(full_path(root, folder), IGNORE)
    with open(path, "a", encoding="utf-8"):
        pass
    log.info("wrote %s: %s is out of the library", path, folder)
    return path


# ---------- the files that aren't songs, and the songs' fingerprints (A8.12, R20.15) ----------


@dataclass(frozen=True)
class Hashed:
    """A file that isn't a song, hashed on a worker: its whole hash, or why it couldn't be."""

    seen: Seen
    sha256: str | None = None
    error: str | None = None


def hash_one(root: str, seen: Seen) -> Hashed:
    """A worker's job: the whole hash of one file that isn't a song (`whole_hash`)."""
    try:
        return Hashed(seen, whole_hash(full_path(root, seen.path)))
    except OSError as e:
        return Hashed(seen, error=e.strerror or str(e))


def fingerprint_one(root: str, path: str, kind: str) -> tuple[str, int, int, str] | None:
    """A worker's job: the non-sound fingerprint of the song at `path` (A8.12), read as `kind`,
    with the size and modification time its file had just before (path, size, time,
    fingerprint); None when it can't be read."""
    full = full_path(root, path)
    try:
        st = os.stat(full)
        return path, st.st_size, st.st_mtime_ns, nonsound(full, kind)
    except OSError as e:
        log.warning("couldn't work out what of %s isn't sound: %s", full, e)
        return None


def _file_rows(
    c: sqlite3.Connection, scope: Scope | None, tree: Tree
) -> list[tuple[str, int, int, bool]]:
    """(path, size, modification time, whether it has no whole hash) of the files that aren't
    songs a scan answers for: all of them, or a partial scan's (`in_scope`), as `_rows`."""
    cols = "SELECT path, size, mtime_ns, sha256 IS NULL FROM file"
    if scope is None or "" in scope.folders:
        rows = c.execute(cols).fetchall()
    else:
        rows = []
        for f in sorted(scope.folders):
            rows += c.execute(f"{cols} WHERE path >= ? AND path < ?", (f + "/", f + "0"))
    if scope is None:
        return rows
    return [r for r in rows if in_scope(r[0].rpartition("/")[0], scope, tree)]


def _write_files(c: sqlite3.Connection, batch: Iterable[Hashed]) -> None:
    c.executemany(
        "INSERT INTO file (path, size, mtime_ns, sha256) VALUES (?, ?, ?, ?) ON CONFLICT (path)"
        " DO UPDATE SET size = excluded.size, mtime_ns = excluded.mtime_ns,"
        " sha256 = excluded.sha256",
        [(h.seen.path, h.seen.size, h.seen.mtime_ns, h.sha256) for h in batch],
    )


def index_files(
    root: str,
    index: db.Index,
    workers: Executor,
    seen: Iterable[Seen],
    scope: Scope | None = None,
    tree: Tree | None = None,
    keep_gone: bool = False,
) -> tuple[int, int]:
    """The files that aren't songs into the index (`file`, A2.1), as the songs go: those whose size
    or modification time differ from their row, new ones and those that couldn't be hashed hashed
    whole on the workers, in batches, each written in one transaction (an unchanged file costs one
    stat), and the rows of those not seen taken out, but those beneath a link that leads nowhere
    (R2.10) and, with `keep_gone` (the root gone, or songs' removal waiting on the user, R2.10.1),
    every one. How many were hashed and how many taken out."""
    tree = tree if tree is not None else Tree()
    rows = _file_rows(index.read(), scope, tree)
    indexed = {p: (s, m) for p, s, m, _ in rows}
    work = plan([s for s in seen if not s.song], indexed, failed={p for p, *_, f in rows if f})
    for i in range(0, len(work.read), BATCH):
        part = work.read[i : i + BATCH]
        batch = list(workers.map(hash_one, [root] * len(part), part))
        for h in batch:
            if h.error is not None:
                log.warning("couldn't read %s: %s", full_path(root, h.seen.path), h.error)
        index.write(functools.partial(_write_files, batch=batch)).result()
    gone = [] if keep_gone else [p for p in work.gone if not under(p, tree.unreachable)]

    def remove(c: sqlite3.Connection) -> None:
        c.executemany("DELETE FROM file WHERE path = ?", [(p,) for p in gone])

    if gone:
        index.write(remove).result()
    return len(work.read), len(gone)


def fingerprint(root: str, index: db.Index, workers: Executor, seen: Iterable[Seen]) -> int:
    """The non-sound fingerprints (A8.12) the index lacks of the songs `seen` that read: those
    MusiKata wrote itself since (`wrote`), and every song of an index from before it kept them
    (db's version 21), worked out on the workers in batches. A fingerprint is kept only while the
    song's row has the size and modification time its file had when it was worked out, so a song
    changed meanwhile is left to the next scan. How many were kept."""
    songs = {s.path for s in seen if s.song}
    todo = [
        (p, k)
        for p, k in index.read().execute(
            "SELECT path, kind FROM song WHERE nonsound IS NULL AND error IS NULL"
        )
        if p in songs and k is not None
    ]
    kept = 0
    for i in range(0, len(todo), BATCH):
        part = todo[i : i + BATCH]
        paths, kinds = [p for p, _k in part], [k for _p, k in part]
        found = [f for f in workers.map(fingerprint_one, [root] * len(part), paths, kinds) if f]

        def write(c: sqlite3.Connection, b: list[tuple[str, int, int, str]] = found) -> int:
            done = 0
            for path, size, mtime_ns, digest in b:
                done += c.execute(
                    "UPDATE song SET nonsound = ? WHERE path = ? AND size = ? AND mtime_ns = ?"
                    " AND nonsound IS NULL",
                    (digest, path, size, mtime_ns),
                ).rowcount
            return done

        kept += index.write(write).result()
    return kept


def asks_first(gone: int, songs: int) -> bool:
    """Whether taking out `gone` songs of a library of `songs` waits on the user's answer
    (R2.10.1): when they are more than a quarter of it and more than ASK_OVER."""
    return gone > ASK_OVER and gone * 4 > songs


def scan(
    root: str,
    index: db.Index,
    workers: Executor,
    skip: Iterable[str] = (),
    progress: Callable[[int, int], None] | None = None,
    scope: Scope | None = None,
    expected: Mapping[str, tuple[int, int]] | None = None,
    copied: Mapping[str, str] | None = None,
    keep: Collection[str] = (),
    hold: bool = True,
    reached: Reached | None = None,
    clock: Clock | None = None,
) -> Result:
    """One scan of the root into its index (A2.2), or, given a `scope`, of the folders it names
    (A2.4): its songs, and every other file it doesn't skip by its whole hash (`index_files`,
    R20.15), with each song's non-sound fingerprint (A8.12; `fingerprint` for those the index
    lacks). progress(done, of) after each batch of songs, for the root's card (R2.3).
    `expected`: files MusiKata wrote itself, not read again (`plan`). `copied`: copies made while
    watching, by audio hash, which a song whose file went takes over (`take_over`); the result's
    are those still standing, with the new ones. `reached`: each folder as the walk lists it
    (`walk`), so that watching it starts then, not once the scan has ended (A2.4). The copies
    safe writes left behind (A3.4) are removed as the walk meets them, when last touched
    tags.safe.LEFTOVER seconds before `clock`'s time (the system's, unless given).

    A root that isn't there changes nothing (`Result.missing`), and the songs beneath a link that
    leads nowhere stay (`Result.unreachable`) (R2.10). When the songs gone are more than a quarter
    of the library's and more than ASK_OVER (`asks_first`), whichever scan finds them, a partial
    one included, none is taken out: they are `Result.held` for the user's answer (R2.10.1);
    `keep`, the songs the user said to keep, stay without being asked about again. `hold` False
    takes them out unasked: for a test whose subject is the removal itself."""
    c = index.read()
    images: dict[str, list[art.Image]] = {}
    tree = Tree()
    if not os.path.isdir(root):  # gone with its drive (R2.10): nothing is taken for removed
        log.warning("didn't scan %s: it isn't there", root)
        return Result(missing=True)
    clock = clock or SystemClock()
    now, started = clock.now().timestamp(), clock.monotonic()
    cues: dict[str, list[art.Image]] = {}
    lists: dict[str, list[playlists.Found]] = {}
    if scope is None:
        walked = list(walk(root, skip, images, tree=tree, reached=reached, now=now, cues=cues,
                           lists=lists))  # fmt: skip
    else:
        walked = list(walk_scope(root, scope, skip, images, tree, reached, now, cues, lists))
    seen = [s for s in walked if s.song]
    attention.measure(root, images, attention.known_sizes(c))  # the covers' sizes (R5.6)
    rows = _rows(c, scope, tree)
    indexed = {p: (s, m) for p, s, m, _h, _f in rows}
    hashes = {p: h for p, _s, _m, h, _f in rows if h is not None}
    work = plan(seen, indexed, expected, {p for p, _s, _m, _h, failed in rows if failed})
    kept = {p for p in work.gone if p in keep or under(p, tree.unreachable)}
    work.gone = [p for p in work.gone if p not in kept]
    moves = {hashes[p]: p for p in work.gone if p in hashes}
    total = Result(
        unchanged=len(indexed) - len(work.gone) - sum(s.path in indexed for s in work.read),
        folders=dict(tree.folders),
        read=list(work.read),
        unreachable=set(tree.unreachable),
    )
    copies = dict(copied or {})
    # songs new to the index were added now (R8.9); on a library's first scan, when its files were
    first = c.execute("SELECT 1 FROM song LIMIT 1").fetchone() is None
    when = None if first else now
    for i in range(0, len(work.read), BATCH):
        batch = list(
            workers.map(read_one, [root] * len(work.read[i : i + BATCH]), work.read[i : i + BATCH])
        )
        if scope is not None:
            copies.update(_elsewhere(c, root, batch, indexed, moves))
        for r in batch:  # read on a worker process, whose own log goes nowhere (R14.1)
            if r.error is not None:
                log.warning("couldn't read %s: %s", full_path(root, r.seen.path), r.error)

        def write(c: sqlite3.Connection, b: list[Read] = batch) -> Result:
            return write_batch(c, b, moves, images, when)

        res = index.write(write).result()
        for k in ("added", "changed", "moved", "unreadable"):
            setattr(total, k, getattr(total, k) + getattr(res, k))
        if progress:
            progress(min(i + BATCH, len(work.read)), len(work.read))
    # a gone row with a hash that a new file took is a move; every other gone row goes, those with
    # no hash (a file that couldn't be read) included, unless a copy made while watching takes it
    moved_from = {p for p in work.gone if p in hashes} - set(moves.values())
    left = [p for p in work.gone if p not in moved_from]
    gone = set(work.gone)
    taken = {
        p: copies[hashes[p]]
        for p in left
        if hashes.get(p) in copies
        and copies[hashes[p]] not in gone
        and os.path.exists(full_path(root, copies[hashes[p]]))
    }
    removing = [p for p in left if p not in taken]
    total.songs = c.execute("SELECT COUNT(*) FROM song").fetchone()[0]
    if not os.path.isdir(root):  # gone while it was walked: what wasn't seen isn't taken out
        log.warning("%s went while it was scanned: nothing is taken out", root)
        total.missing, removing, taken = True, [], {}
    elif hold and asks_first(len(removing), total.songs):
        log.warning(
            "%d of the %d songs in %s are gone: the user is asked before they are taken out",
            len(removing),
            total.songs,
            root,
        )
        total.held, removing = removing, []

    def delete(c: sqlite3.Connection) -> int:
        total.moved += _remove(c, removing, taken, images)
        return len(removing)

    total.removed = index.write(delete).result()
    # the songs a .cue sheet beside them names: an album in one file (A2.6)
    found = attention.cued_in(root, cues, (s.path for s in seen))
    index.write(lambda c: attention.set_cues(c, set(cues), found)).result()

    # the playlists under the root, those new or changed read (R8.1.2, R8.1.3)
    def answered(folder: str) -> bool:
        return scope is None or in_scope(folder, scope, tree)

    total.playlists = playlists.refresh(root, index, lists, answered)[0]
    # every other file the walk saw, by its whole hash, and the songs' fingerprints (A8.12)
    keep_gone = total.missing or bool(total.held)
    total.hashed = index_files(root, index, workers, walked, scope, tree, keep_gone)[0]
    total.fingerprinted = fingerprint(root, index, workers, seen)
    used = {hashes[p] for p in taken}
    total.copied = {h: p for h, p in copies.items() if h not in used and p not in gone}
    took = clock.monotonic() - started
    if scope is None:
        log.info("scanned %s in %.1f s: %s", root, took, total)
    else:
        total.gone_folders = {
            f for f in scope.known if f not in tree.folders and in_scope(f, scope, tree)
        }
        named = ", ".join(f or "." for f in sorted(scope.folders))
        log.info("rescanned %s in %s in %.1f s: %s", named, root, took, total)
    return total
