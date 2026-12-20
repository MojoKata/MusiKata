"""Applying a batch (A8.13, R20.16): what the entries landed by `merge` make of this music folder,
as steps of file operations; the many-deletes hold; the checks before each step; the batch record
written first; crash recovery at the next start. The plan and the run are plain logic over the
record's rows, the merge's outcome and a `Disk` (the folder as an interface); `Folder` is that
interface on a real disk, the thin edge.

    p = plan(record.rows, outcome, aside=kept, retry=kept.due(SCAN), settled=..., away=...)
    ran = run(p, Folder(root, ...), record.rows, kept, library=..., computer=..., now=...)
    record = record.after(log, ran.rows); store.save_record(...); disk.drop_batch()
    rows = recover(batch_of(doc), record.rows, disk.look)        # at start, a batch.json left

**The plan** (`plan`) is the difference between what the folder holds (the record's rows: a file
per path, A8.12) and the library the entries make (`merge.Outcome`): each row is found in the
library by the names its file was known by (`Outcome.names`), the likeliest first when several
are (added when it was, at its path, of its bytes), else by its audio (at a name only an earlier
batch gave it here, or a cycle's half-way name); a row whose song went to the trash, by a trash or
as a replacement's old file, is trashed; a library file no row is is placed from fetched bytes;
and a row neither is stays as it is (`stray`: nothing is ever deleted that no rule sent to the
trash). Each file's steps: `trash` (its old file, when its audio was replaced),
`move`, `place` (the new file), `outside` (a change outside MusiKata's fields: the fetched bytes
outside the audio, A8.14) and `tags`. They are made in an order that frees each path before a file
goes to it, whatever log the entries came from: every trash first, then the moves (each after the
move that frees its path; a cycle, a swap, broken by moving one file to a free name `… (moving)`
first), then what is placed and rewritten, then the tags. The entries themselves are applied in
log order per log (`merge.ready`); the plan is only what they make of the folder.

**Waiting.** A song set aside (`aside`, A8.17), or held by a first pairing's listing, has every
step wait behind it (`waiting`), never passed by, unless it is tried again now (`retry`); the rest
flow on. A song this copy's own scans found missing (`away`) isn't fetched back. A song moved or
placed at a name some copy can't make under the cluster's strictest rule (`names.clashes`: a
character, a device name, a trailing dot or space, a length, or one name with another but for
case) waits the same, written on no copy, and the plan says which (`unnamed`) for its listing.

**Spelled otherwise** (A8.15, decision 3 of Dec 12): under a rule that sets case aside, each
folder of the record's rows the disk spells otherwise than the library (`names.spellings`: its
earliest file's spelling) gets a `folder` step, after the batch's other steps, parents first.
Where the disk holds both spellings as one folder (`Disk.respell`) it is renamed in case only,
through a half-way name where the filesystem needs it (`… .musikata-case`), never over another
folder, and the record's rows under it take the new spelling; where they are two folders (a disk
that tells case apart) the step does nothing, and the files move as any move. The record holds
each path as the disk spells it (a file moved or placed into a folder spelled otherwise, as the
disk holds it: `Disk.spelling`), so a scan finding a folder in another case than the record knows
it was renamed by hand and logs it, a move of its files every copy takes (the library's spelling
then the new one); the folder step renames only a folder the disk still spells as the record does,
and stops the run for a scan at one renamed since.

**Many deletes** (R20.16): the files one computer's entries would send to the trash here (each
`trash`, a `replace`'s old file, an Undo's trashes, which are trashes as any), counted on this copy
over what it still has to make, past LIMIT songs, are held (`held`): one listing per computer
(`Hold.listing`, "Laptop removed 1,204 songs"), not made until settled. A `settle` of it
(`settled`) names the computer's delete entries and chooses `trash` (they are made) or `keep`
(they stay here, `kept`, every song those entries trash, on every copy, those that arrive later
included; the copy that chose it sends its songs back to the others as new files, `send_back`, and
each other copy those it kept that the settle didn't name, `Plan.send`). Each copy counts its
own, so the listing shows where they pass LIMIT, and the choice reaches the others as any change
does.

**The run** (`run`), each step in turn: `root.json` is read and must hold the paired library (else
nothing more is written: an empty mount point is never filled, R2.10), the claim must be this
computer's (A8.18); before the first step the batch record, `batch.json`, names every step, what
its path held and what it will hold; a file placed needs its bytes fetched and room (`room.fits`:
else the run stops and says how much more is needed); a file changed must still be what the record
says (else the run stops, for a scan first: an edit made here meanwhile is logged, never written
over); a file's new path must be free by its name key under the cluster's strictest rule (A8.15,
`names`: NFC, case set aside unless every copy tells it apart), the file itself aside (a rename of
case only): taken by a file the record doesn't hold there, the run stops for a
scan (the two files at one path are then the merge's, renamed as A8.11 says); by one that is
still to leave, the step waits; by one that stays, the song is set aside (a name this folder can't
hold). A rename never replaces a file (`rename_new`). A step that fails is set aside with why
(`aside.reason_of`) and its song's later steps wait; one that finds its path taken at the last
moment stops the run for a scan; a full disk stops it for room.

**Crash recovery** (`recover`): a crash leaves `batch.json`. At the next start, before any scan,
each of its steps is looked at on the disk: done when its path (a move's new path) holds what it
was to hold or what a later step of the same file made of it, a trash when nothing is there or
what a later step put there; a move's old name left beside it, the same file, is removed. The
record takes each step done as sync's, and keeps any path holding something else for the scan to
log; the batch is then planned again, and each step done is no longer in it. An entry applied
twice is passed by (the merge lands a set). No step is half made: each is one rename, one trash
or one safe write (a move across drives: a copy checked and renamed in, then the original
removed)."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import filecmp
import heapq
import logging
import os
import re
import shutil
import sys
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from musikata_core import roots, scanner
from musikata_core.sync import aside as asides
from musikata_core.sync import listings, merge, names, record, store
from musikata_core.sync import log as logs
from musikata_core.sync.merge import Item, Ref, canonical, name_key, nfc
from musikata_core.sync.record import Row

log = logging.getLogger(__name__)
_HEX64 = re.compile(r"[0-9a-f]{64}")

FORMAT = 1  # batch.json's
BATCH_FILE = "batch.json"
LIMIT = 20  # one computer's deletes waiting here past this many songs are held
DELETES = "deletes"  # the many-deletes listing's field, and its settle's
TRASH_IT, KEEP = "trash", "keep"  # a many-deletes settle's values
MOVING = "moving"  # a cycle's half-way name: `… (moving).flac`

# the steps' kinds
TRASH, MOVE, PLACE, OUTSIDE, TAGS = "trash", "move", "place", "outside", "tags"
FOLDER = "folder"  # a folder spelled otherwise renamed to the library's spelling, case only
KINDS = (TRASH, MOVE, PLACE, OUTSIDE, TAGS, FOLDER)  # their order in a plan
CASE_HALF = ".{}.musikata-case"  # a folder's half-way name, where case only takes two renames
# why a run stopped
ROOT = "root"  # root.json isn't the paired library's: nothing more written
CLAIM = "claim"  # another computer holds the shared folder's claim
UNRECORDED = "unrecorded"  # batch.json couldn't be written: nothing written
ROOM = "room"  # not enough room for a file: carries on once there is
RESCAN = "rescan"  # a file isn't what the record says, or a path was taken: scan first
LINK_MARK = ".musikata-link"  # in each linked folder: the library it belongs to (R20.16)

Song = tuple[str, str]  # a path and its hash, as the record names a file


# ---------- the plan


@dataclass(frozen=True)
class Step:
    """One file operation: its kind, where it acts (`path`: the file's path here; a place's,
    where it goes) and the song it is of (`song`: its name here, path and hash; a new file's,
    where it goes); a move's new path (`to`); what the path held before (`was`, the record's row)
    and holds after (`now`, at `to` for a move; none for a trash); the library's file a place or
    an outside change fetches (`file`, by its whole hash); and for a trash, the entry that sent
    it (`by`) and the song as the library had it (`trashed`, the hold's)."""

    kind: str
    path: str
    song: Song
    to: str | None = None
    was: Row | None = None
    now: Row | None = None
    file: merge.File | None = None
    by: Item | None = None
    trashed: Song | None = None

    @property
    def dest(self) -> str:
        """The path it puts a file at (a move's and a place's), else its own."""
        return self.to if self.to is not None else self.path

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "path": self.path}
        if self.to is not None:
            out["to"] = self.to
        if self.was is not None:
            out["was"] = self.was.to_json()
        if self.now is not None:
            out["now"] = self.now.to_json()
        return out


@dataclass(frozen=True)
class Hold:
    """One computer's deletes held here (R20.16): its steps, the songs as the library had them,
    the entries that sent them, and the latest of their times."""

    computer: str
    songs: tuple[Song, ...]
    steps: tuple[Step, ...]
    entries: tuple[Ref, ...]
    time: int | None

    @property
    def listing(self) -> listings.Listing:
        """Its listing ("Laptop removed 1,204 songs"): one row, the trash not landed here."""
        lid = listings.listing_id(DELETES, self.computer, self.entries)
        row = listings.Row(TRASH_IT, (self.computer,), self.entries, self.time, self.songs, False)
        return listings.Listing(lid, DELETES, (row,), self.songs, self.computer)


@dataclass(frozen=True)
class Plan:
    """A batch's steps to make now, in order; those waiting behind a song set aside or one no
    name can be made for; the deletes held; the songs a `keep` settled (they stay); the files to
    fetch (path and the library's file); the rows no library file is (left as they are); the
    library's paths some copy can't make, with why (`names.clashes`); and the rule they are by."""

    steps: tuple[Step, ...] = ()
    waiting: tuple[Step, ...] = ()
    held: tuple[Hold, ...] = ()
    kept: tuple[Song, ...] = ()
    send: tuple[Song, ...] = ()  # kept, but no `keep` named it: this copy sends it back too
    fetch: tuple[tuple[str, merge.File], ...] = ()
    stray: tuple[Row, ...] = ()
    unnamed: tuple[tuple[str, str], ...] = ()
    rule: names.Rule = names.STRICTEST

    @property
    def songs(self) -> frozenset[Song]:
        """The songs it still has steps for, made now or waiting (`aside.moot`'s)."""
        return frozenset(s.song for s in (*self.steps, *self.waiting))


def row_of(path: str, f: merge.File) -> Row:
    """A library file as the record's row at `path` (a whole hash "" isn't known: a song's, which
    a tag written since changed)."""
    return Row(path, f.size, f.hash, f.sha256 or None, f.nonsound, dict(f.fields), f.added or None)


def _key(f: merge.File) -> tuple[bool, str]:
    return f.hash is not None, f.ident


def _fields(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return canonical(dict(a)) == canonical(dict(b))


def _steps_of(r: Row, p: str, f: merge.File, trashed: Mapping[tuple[str, str], merge.Trashed]
              ) -> list[Step]:  # fmt: skip
    """The steps that take row `r` to the library's file `f` at `p`."""
    assert r.ident is not None
    song = (r.path, r.ident)
    if r.ident != f.ident:  # its audio replaced, or a file that isn't a song changed: the old
        old = trashed[nfc(r.path), r.ident]  # one to the trash (by the rule), the new one placed
        return [
            Step(TRASH, r.path, song, was=r, by=old.by, trashed=(old.path, old.ident)),
            Step(PLACE, p, song, now=row_of(p, f), file=f),
        ]
    out, cur = [], r  # at the row's own path while it stays: the name as the disk spells it
    if nfc(r.path) != p:
        cur = replace(r, path=p)
        out.append(Step(MOVE, r.path, song, to=p, was=r, now=cur))
    if r.song and None not in (f.nonsound, r.nonsound) and r.nonsound != f.nonsound:
        # (a row whose fingerprint the scan hasn't worked out yet can't be checked: its outside
        # change waits for it, as anything added outside the audio here since would be lost)
        whole = f.sha256 if _fields(cur.fields, f.fields) else None
        new = replace(cur, nonsound=f.nonsound, sha256=whole)
        out.append(Step(OUTSIDE, cur.path, song, was=cur, now=new, file=f))
        cur = new
    if not _fields(cur.fields, f.fields):
        new = replace(cur, fields=dict(f.fields), sha256=None if cur.song else cur.sha256)
        out.append(Step(TAGS, cur.path, song, was=cur, now=new))
    return out


def _its_bytes(r: Row, f: merge.File | None) -> bool:
    """Whether the file `f` is the row's own bytes (its whole hash known, and `f`'s or `f`'s
    first)."""
    return f is not None and r.sha256 is not None and r.sha256 in (f.sha256, f.origin)


def _one_file(r: Row, f: merge.File) -> bool:
    """Whether the row is the library's file `f`, by its bytes or by when it was added (files of
    one audio, each added by its own entry)."""
    return _its_bytes(r, f) or (r.added is not None and r.added == f.added)


def _likeness(r: Row, p: str, f: merge.File) -> tuple[bool, bool, bool, str, str]:
    """How unlike row `r` the library's file `f` at `p` is, least first: added when it was
    (files of one audio with other bytes, each placed by its own entry), at its path, of its
    bytes."""
    whole = r.sha256 is not None and r.sha256 in (f.sha256, f.origin)
    return ((r.added or 0) != f.added, p != nfc(r.path), not whole, p, r.path)


def _moves(moves: list[Step], rows: Iterable[str], taken: set[str]) -> list[Step]:
    """The moves in an order that frees each path before a file goes to it: each after the moves
    of the rows at its new path's name key; a cycle broken by moving one of its files to a free
    name (`… (moving)`, `… (moving 2)`) first, from which it goes on once its path is free."""
    at_key: dict[str, list[str]] = {}
    for path in rows:
        at_key.setdefault(name_key(path), []).append(path)
    cur = {m.path: m for m in moves}
    deps = {
        m.path: {o for o in at_key.get(name_key(m.dest), ()) if o != m.path and o in cur}
        for m in moves
    }
    users: dict[str, list[str]] = {}
    for x, ds in deps.items():
        for o in ds:
            users.setdefault(o, []).append(x)
    ready = [x for x, ds in deps.items() if not ds]
    heapq.heapify(ready)
    out: list[Step] = []
    left = set(cur)

    def freed(x: str) -> None:
        for u in users.get(x, ()):
            deps[u].discard(x)
            if not deps[u] and u in left:
                heapq.heappush(ready, u)

    while left:
        while ready:  # each pushed once, as its last blocker left
            x = heapq.heappop(ready)
            left.discard(x)
            out.append(cur[x])
            freed(x)
        if left:  # a cycle: its first file to a free name, its path freed
            x = min(left)
            m = cur[x]
            assert m.was is not None
            half = merge.renamed(x, MOVING, lambda k: k in taken)
            taken.add(name_key(half))
            out.append(Step(MOVE, x, m.song, to=half, was=m.was, now=replace(m.was, path=half)))
            cur[x] = replace(m, path=half, was=replace(m.was, path=half))
            freed(x)  # it goes on from there as the file at its new path leaves
    return out


def _respellings(rows: Iterable[str], spelled: Mapping[str, str], rule: names.Rule) -> list[Step]:
    """A folder step for each folder of `rows` the disk spells otherwise than the library
    (`spelled`, by the folder's key under `rule`): parents first, each step's path its folder
    as the disk spells it once its parents are renamed (the module's "Spelled otherwise")."""
    folders = {f for p in rows for f in _folders(nfc(p))}
    after: dict[str, str] = {}  # each folder as the disk spells it once renamed
    out: list[Step] = []
    for f in sorted(folders, key=lambda f: (f.count("/"), f)):
        parent, _, part = f.rpartition("/")
        cur = f"{after.get(parent, parent)}/{part}" if parent else part
        want = spelled.get(rule.key(f), cur)
        if want != cur and rule.key(want) == rule.key(cur):
            out.append(Step(FOLDER, cur, (cur, ""), to=want))
            cur = want
        after[f] = cur
    return out


def _folders(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def renamed_path(path: str, folder: str, to: str) -> str | None:
    """`path` once `folder` is renamed `to` (a spelling of it, case aside): the folder's part
    spelled anew, the rest as it was; None when it isn't under the folder."""
    n = folder.count("/") + 1
    parts = path.split("/")
    if len(parts) > n and [nfc(x) for x in parts[:n]] == folder.split("/"):
        return "/".join([*to.split("/"), *parts[n:]])
    return None


def renamed_rows(rows: Mapping[str, Row], folder: str, to: str) -> dict[str, Row]:
    """The record's rows once `folder` is renamed `to`: each row under it at its new path."""
    out: dict[str, Row] = {}
    for p, r in rows.items():
        q = renamed_path(p, folder, to)
        out[p if q is None else q] = r if q is None else replace(r, path=q)
    return dict(sorted(out.items()))


def plan(
    rows: Mapping[str, Row],
    out: merge.Outcome,
    *,
    aside: asides.Aside | None = None,
    retry: Collection[Song] = (),
    settled: Choices | None = None,
    away: Collection[tuple[str, str]] = (),
    mine: str | None = None,
    rule: names.Rule = names.STRICTEST,
) -> Plan:
    """The steps that take the folder the record's `rows` say it holds to the library `out` lands
    (the module's "The plan"): a song set aside in `aside` waiting unless in `retry`; each
    computer's deletes past LIMIT held unless `settled` (song as the library had it: `trash` or
    `keep`), never this computer's own (`mine`: made here already); the library's files named by a
    name in `away` (this copy's own `missing`) not fetched back; a song moved or placed at a name
    the cluster's strictest `rule` can't make (`names.clashes`) waiting, written nowhere."""
    aside = aside or asides.Aside()
    settled = settled or Choices()
    files = out.library.files
    index: dict[tuple[str, str], list[str]] = {}
    for p in sorted(out.names):
        for n in out.names[p]:
            index.setdefault(n, []).append(p)
    trashed: dict[tuple[str, str], merge.Trashed] = {}
    for t in out.trashed:
        for n in sorted(t.names | {(t.path, t.ident)}):
            trashed.setdefault(n, t)
    used: set[str] = set()
    pairs: list[tuple[Row, str]] = []
    gone: list[tuple[Row, merge.Trashed]] = []
    loose: list[Row] = []
    stray: list[Row] = []
    # each row's file by a name it was known by: itself (the likeliest first, whatever the rows'
    # order), else its replacement
    edges: list[tuple[bool, tuple[bool, bool, bool, str, str], Row, str]] = []
    for r in rows.values():
        if r.ident is None:
            stray.append(r)  # waiting on its hash (A8.12): left as it is
            continue
        name = (nfc(r.path), r.ident)
        cands = index.get(name, [])
        same = [p for p in cands if files[p].ident == r.ident]
        if not same and name not in trashed:
            continue
        binned_as = trashed.get(name)
        if (
            same
            and binned_as is not None
            and _one_file(r, binned_as)
            and not any(_one_file(r, files[p]) for p in same)
        ):
            continue  # it is the file that went to the trash: the one now known so is another
        for p in same or cands:
            edges.append((not same, _likeness(r, p, files[p]), r, p))
    paired: set[str] = set()
    for _, _, r, p in sorted(edges, key=lambda x: x[:2]):
        if r.path not in paired and p not in used:
            paired.add(r.path)
            used.add(p)
            pairs.append((r, p))
    for r in sorted(rows.values(), key=lambda r: r.path):
        if r.ident is None or r.path in paired:
            continue
        name = (nfc(r.path), r.ident)
        found = trashed.get(name)
        if found is not None and (r.sha256 is None or _its_bytes(r, found)):
            gone.append((r, found))
        else:  # (another file of that audio was known by its name: this one is found by its bytes)
            loose.append(r)
    free: dict[tuple[bool, str], list[str]] = {}
    for p in sorted(files):
        if p not in used:
            free.setdefault(_key(files[p]), []).append(p)
    binned: dict[tuple[bool, str], list[merge.Trashed]] = {}
    taken_by_name = {id(g) for _, g in gone}
    for t in out.trashed:
        if id(t) not in taken_by_name:
            binned.setdefault(_key(t), []).append(t)
    for r in loose:  # at a name no landing of these entries gave it (one an earlier batch made
        ps = free.get((r.song, r.ident or ""))  # here, or a cycle's half-way name): by its ident
        ts = binned.get((r.song, r.ident or ""))
        if ps:
            p = min(ps, key=lambda p: _likeness(r, p, files[p]))
            ps.remove(p)
            used.add(p)
            pairs.append((r, p))
        elif ts:  # the file a rule sent to the trash
            gone.append((r, ts.pop(0)))
        else:
            stray.append(r)
    away_paths = {p for n in away for p in index.get((nfc(n[0]), n[1]), ())}
    every: list[Step] = []
    for r, t in gone:
        song = (r.path, r.ident or "")
        every.append(Step(TRASH, r.path, song, was=r, by=t.by, trashed=(t.path, t.ident)))
    for r, p in pairs:
        every += _steps_of(r, p, files[p], trashed)
    for p in sorted(files):
        if p not in used and p not in away_paths:
            every.append(
                Step(PLACE, p, (p, files[p].ident), now=row_of(p, files[p]), file=files[p])
            )

    # a name some copy can't make (A8.15), new here: its song's steps wait, written nowhere (a
    # name this copy holds already, its audio replaced, is no new name)
    clashed = names.clashes({p: files[p].added for p in files}, rule)
    here = {nfc(p) for p in rows}
    unnamed = {s.song for s in every
               if s.kind in (MOVE, PLACE) and s.dest in clashed and s.dest not in here}  # fmt: skip
    later_named = [s for s in every if s.song in unnamed]
    every = [s for s in every if s.song not in unnamed]

    # many deletes: each computer's trashes past LIMIT songs held, unless settled
    held_songs: dict[Song, str] = {}  # a song held: by whose hold
    kept: list[Song] = []
    kept_steps: list[Step] = []
    counts: dict[str, set[Song]] = {}
    for s in every:
        if s.kind == TRASH and s.trashed is not None:
            choice = settled.of(s)
            if choice == KEEP:
                held_songs[s.song] = ""
                kept.append(s.trashed)
                kept_steps.append(s)
            elif choice != TRASH_IT and s.by is not None and s.by.computer != mine:
                counts.setdefault(s.by.computer, set()).add(s.trashed)
    holds: list[Hold] = []
    for computer in sorted(counts):
        if len(counts[computer]) > LIMIT:
            theirs = [s for s in every if s.kind == TRASH and s.by is not None
                      and s.by.computer == computer and s.trashed in counts[computer]]  # fmt: skip
            songs = {s.song for s in theirs}
            held_songs |= dict.fromkeys(songs, computer)
            by = [s.by for s in theirs if s.by is not None]
            holds.append(Hold(
                computer,
                tuple(sorted(counts[computer])),
                tuple(s for s in every if s.song in songs),
                tuple(sorted({b.ref for b in by})),
                max(b.time for b in by),
            ))  # fmt: skip
    every = [s for s in every if s.song not in held_songs]

    # waiting behind a song set aside, unless tried again now
    retry = frozenset(retry)
    waits = {
        k for k in aside.changes if k not in retry or aside.changes[k].reason == asides.LISTING
    }
    now = [s for s in every if s.song not in waits]
    later = [s for s in every if s.song in waits] + later_named

    # in order: trashes, moves (each once its path is free), places and rewrites, tags
    taken = {name_key(p) for p in rows} | {name_key(p) for p in files}
    ordered = sorted((s for s in now if s.kind == TRASH), key=lambda s: s.path)
    ordered += _moves([s for s in now if s.kind == MOVE], rows, taken)
    ordered += sorted((s for s in now if s.kind in (PLACE, OUTSIDE)), key=lambda s: s.path)
    ordered += sorted((s for s in now if s.kind == TAGS), key=lambda s: s.path)
    if not rule.case:  # last: each folder the disk spells otherwise, to the library's spelling
        spelled = names.spellings({p: files[p].added for p in files}, clashed, rule)
        ordered += _respellings(rows, spelled, rule)
    fetch = tuple((s.dest, s.file) for s in ordered if s.file is not None)
    send = tuple(sorted({s.song for s in kept_steps if s.trashed not in settled.named}))
    return Plan(tuple(ordered), tuple(later), tuple(holds), tuple(sorted(kept)), send, fetch,
                tuple(stray), tuple(clashed.items()), rule)  # fmt: skip


# ---------- what entries say to it


def _song_of(v: Any) -> Song | None:
    if isinstance(v, dict) and isinstance(v.get("path"), str) and isinstance(v.get("hash"), str):
        return (nfc(v["path"]), v["hash"].lower())
    return None


When = tuple[int, str, int]  # a settle's time, log identity and number: the latest wins


@dataclass(frozen=True)
class Choices:
    """The many-deletes settles applied (A8.13): each delete entry's latest choice (`entries`:
    the whole delete, every song it sends to the trash, those that arrive later included), each
    song's (`songs`: a settle that named only its songs, as older ones did), each with when it was
    made, and the songs a `keep` named (the choosing copy sends those back)."""

    entries: Mapping[Ref, tuple[When, str]] = field(default_factory=dict)
    songs: Mapping[Song, tuple[When, str]] = field(default_factory=dict)
    named: frozenset[Song] = frozenset()

    def of(self, s: Step) -> str | None:
        """A trash step's choice: the latest of its entry's and its song's."""
        found = [self.songs.get(s.trashed)] if s.trashed is not None else []
        if s.by is not None:
            found.append(self.entries.get(s.by.ref))
        chosen = [x for x in found if x is not None]
        return max(chosen)[1] if chosen else None


def settled(entries: Iterable[logs.Entry]) -> Choices:
    """The many-deletes settles among `entries` (`{"field": "deletes", "key": computer, "listing",
    "entries": [[log, n]], "songs": [{"path", "hash"}], "value": "trash" | "keep"}`, every
    listing's shape): the latest choice of each delete entry and of each song; a change not of
    that shape passed by."""
    by_entry: dict[Ref, tuple[When, str]] = {}
    by_song: dict[Song, tuple[When, str]] = {}
    named: set[Song] = set()
    for e in entries:
        if e.kind != logs.SETTLE or not e.readable or e.time is None:
            continue
        changes = e.obj.get("changes")
        for c in changes if isinstance(changes, list) else ():
            if not isinstance(c, dict) or c.get("field") != DELETES:
                continue
            value, songs, refs = c.get("value"), c.get("songs", []), c.get("entries", [])
            if value not in (TRASH_IT, KEEP) or not isinstance(songs, list):
                continue
            when = (e.time, e.log, e.n)
            for v in refs if isinstance(refs, list) else ():
                if (
                    isinstance(v, list)
                    and len(v) == 2
                    and isinstance(v[0], str)
                    and type(v[1]) is int
                ):
                    ref = (v[0].lower(), v[1])
                    by_entry[ref] = max(by_entry.get(ref, (when, value)), (when, value))
            for v in songs:
                song = _song_of(v)
                if song is not None:
                    by_song[song] = max(by_song.get(song, (when, value)), (when, value))
                    if value == KEEP:
                        named.add(song)
    return Choices(dict(sorted(by_entry.items())), dict(sorted(by_song.items())), frozenset(named))


def settle_change(hold: Hold, value: str) -> dict[str, Any]:
    """A many-deletes `settle`'s change, every listing's shape (`listings.settle_change`): the
    computer, its delete entries (the choice covers every song they send to the trash, on every
    copy, those that arrive later included), the hold's songs as this copy holds them, and the
    choice."""
    return listings.settle_change(hold.listing, value)


def away(entries: Iterable[logs.Entry], computer: str) -> frozenset[tuple[str, str]]:
    """The names (path, hash) of the files `computer`'s own scans logged `missing`: not fetched
    back to it (R20.15)."""
    out = set()
    for e in entries:
        if e.kind == logs.MISSING and e.readable and e.computer == computer:
            changes = e.obj.get("changes")
            for c in changes if isinstance(changes, list) else ():
                song = _song_of(c)
                if song is not None:
                    out.add(song)
    return frozenset(out)


def send_back(rows: Iterable[Row]) -> list[dict[str, Any]]:
    """`file` changes for the files a `keep` keeps here (each with its whole hash), which send
    them back to every copy that trashed them."""
    return [record._new(r) for r in sorted(rows, key=lambda r: r.path) if r.sha256 is not None]


def _plural(n: int, one: str) -> str:
    return f"{n:,} {one}" if n == 1 else f"{n:,} {one}s"


def describe(steps: Sequence[Step], names: Sequence[str]) -> str:
    """A received batch's change history entry (R20.16): "From Laptop: tags of 12 songs, 3 songs
    added", from the steps made and the names of the computers whose entries it applied."""
    of = {k: {s.song for s in steps if s.kind == k} for k in KINDS}
    counts = {k: len(songs) for k, songs in of.items()}
    replaced = of[TRASH] & of[PLACE]
    parts = []
    if of[TAGS] | of[OUTSIDE]:
        parts.append("tags of " + _plural(len(of[TAGS] | of[OUTSIDE]), "song"))
    if counts[PLACE] - len(replaced):
        parts.append(_plural(counts[PLACE] - len(replaced), "song") + " added")
    if replaced:
        parts.append(_plural(len(replaced), "song") + " replaced")
    if counts[MOVE]:
        parts.append(_plural(counts[MOVE], "song") + " moved")
    if counts[TRASH] - len(replaced):
        parts.append(_plural(counts[TRASH] - len(replaced), "song") + " moved to the trash")
    who = " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
    return f"From {who or 'another computer'}: {', '.join(parts) or 'nothing changed'}"


# ---------- the batch record (batch.json)


@dataclass(frozen=True)
class Batch:
    """batch.json: the computer that wrote it, when, its steps, and the playlists' values it was
    to write after them (scope, key, value)."""

    computer: str
    started: int
    steps: tuple[Step, ...]
    values: tuple[tuple[str, str, Any], ...] = ()


def batch_doc(
    steps: Sequence[Step], computer: str, now: int, values: Iterable[tuple[str, str, Any]] = ()
) -> dict[str, Any]:
    """batch.json's content, written before the first step, and again, with the `values`, before
    the first playlist is written."""
    out = {"format": FORMAT, "computer": computer, "started": logs.iso(now),
           "steps": [s.to_json() for s in steps]}  # fmt: skip
    listed = [list(v) for v in values]
    return out | {"values": listed} if listed else out


class BatchError(ValueError):
    """batch.json that isn't one."""


def batch_of(data: Mapping[str, Any]) -> Batch:
    """batch.json as read; BatchError when it isn't one (cut short, another program's): its
    steps can't be told, so the scan logs what is there."""
    steps = data.get("steps")
    computer = data.get("computer")
    if not isinstance(steps, list) or not isinstance(computer, str):
        raise BatchError("batch.json holds no steps")
    try:
        started = logs._ms(data.get("started"))
    except logs.EntryError:
        raise BatchError("batch.json's started isn't a time") from None
    out = []
    for v in steps:
        if (
            not isinstance(v, dict)
            or v.get("kind") not in KINDS
            or not isinstance(v.get("path"), str)
        ):  # noqa: E501
            raise BatchError("a step isn't one")
        to = v.get("to")
        if to is not None and not isinstance(to, str):
            raise BatchError("a step's to isn't a path")
        try:
            was = None if v.get("was") is None else record.row_of(v["was"])
            now = None if v.get("now") is None else record.row_of(v["now"])
        except record.RecordError as e:
            raise BatchError(f"a step's row isn't one: {e}") from None
        ref = was or now
        song = (ref.path, ref.ident or "") if ref is not None else (v["path"], "")
        out.append(Step(v["kind"], v["path"], song, to, was, now))
    values = data.get("values", [])
    if not isinstance(values, list):
        raise BatchError("batch.json's values aren't a list")
    kept = [(v[0], v[1], v[2]) for v in values if isinstance(v, list) and len(v) == 3
            and v[0] in (merge.LIST, merge.RULE) and isinstance(v[1], str)]  # fmt: skip
    return Batch(computer, started, tuple(out), tuple(kept))


def recover(
    batch: Batch,
    rows: Mapping[str, Row],
    look: Callable[[str], Row | None],
    leftover: Callable[[str, str], None] | None = None,
    away: Callable[[str], str | None] | None = None,
    respelled: Callable[[str, str], str | None] | None = None,
    spelling: Callable[[str], str | None] | None = None,
    holds: Callable[[str, str, Any], bool] | None = None,
) -> dict[str, Row]:
    """The record's rows once each step `batch` names that the disk shows done (`look(path)`:
    what a path holds now, None when nothing) is taken as sync's (the module's "Crash
    recovery"); a path holding anything else is left for the scan. A step is done when its path
    holds what it was to hold or what a later step of the same file made of it (a move then its
    tags: the move done too); a trash when nothing is there or a later step's file is. A move
    done whose old name is still there (a crash between a hard link and the old name's removal,
    or a copy across drives and the original's) has `leftover(old, new)` remove the old name when
    it is that file. A step in a linked folder not reached (`away`) is left as it was: its file
    can't be looked at, and a trash there read as made would bring the song back from the scan
    once the drive is back. A file the batch put where the disk spells a folder otherwise
    (`spelling(path)`) is recorded in the folder's spelling the record knew before the batch, as
    this disk last showed it, or as the disk spells it when the record knew no such folder. A
    folder step (`respelled(path, to)`: a rename through a half-way name a crash cut short
    finished, and how the disk spells the folder now, None where it holds the two as two folders)
    has the record's rows under it, the files the batch put there among them, take `to` or keep
    `path` as the disk spells it; a folder the disk spells any other way was renamed by hand since,
    which recovery leaves for the scan to log. A playlist whose file holds the list or rule the
    batch was to write (`holds(scope, key, value)`) was written: its row is taken as it is (M2 of
    the S9 review: else the next scan logged sync's own write as a file replaced)."""
    out = dict(rows)
    known = {nfc(f).casefold(): f for p in rows for f in _folders(p)}  # as this disk showed them

    def at(path: str) -> str:
        found = spelling(path) if spelling is not None else None
        if found is None or found == path:
            return path
        folder, _, name = found.rpartition("/")
        return f"{known.get(nfc(folder).casefold(), folder)}/{name}" if folder else name

    folders = [s for s in batch.steps if s.kind == FOLDER]
    batch = replace(batch, steps=tuple(s for s in batch.steps if s.kind != FOLDER))
    if away is not None:
        steps = tuple(
            s for s in batch.steps if away(s.path) is None and away(s.dest) is None
        )  # fmt: skip
        batch = replace(batch, steps=steps)
    later_at: dict[str, list[Row]] = {}  # each path: what the steps after put there, last first
    for i in range(len(batch.steps) - 1, -1, -1):
        s = batch.steps[i]
        if s.kind == TRASH:
            there = look(s.path)
            later = later_at.get(s.path, [])
            if there is None or any(there.same_as(n) for n in later):
                out.pop(s.path, None)
        later_at.setdefault(s.dest, [])
        if s.now is not None:
            later_at[s.dest] = [s.now, *later_at[s.dest]]
    made_of: dict[str, list[tuple[int, Row]]] = {}  # each path: the rewrites and tags made there
    for i, s in enumerate(batch.steps):
        if s.kind in (OUTSIDE, TAGS) and s.now is not None:
            made_of.setdefault(s.path, []).append((i, s.now))
    for i, s in enumerate(batch.steps):
        if s.kind == TRASH:
            continue
        assert s.now is not None
        there = look(s.dest)
        then = [s.now] + [n for j, n in made_of.get(s.dest, ()) if j > i]
        if there is None or not any(there.same_as(n) for n in then):
            continue
        held = out.get(s.path)
        if s.kind == MOVE and held is not None and s.was is not None and held.same_as(s.was):
            out.pop(s.path)
            if leftover is not None and look(s.path) is not None:
                leftover(s.path, s.dest)
        dest = at(s.dest) if s.kind in (MOVE, PLACE) else s.dest
        out[dest] = there if dest == s.dest else replace(there, path=dest)
    for s in folders:
        now = respelled(s.path, s.to) if respelled is not None and s.to is not None else None
        if now is not None and s.to is not None and nfc(now) in (s.to, s.path):
            out = renamed_rows(out, *((s.path, s.to) if nfc(now) == s.to else (s.to, s.path)))
    for scope, key, value in batch.values:
        row = look(key) if holds is not None and holds(scope, key, value) else None
        if row is not None:
            out[key] = row
    return dict(sorted(out.items()))


# ---------- the run


class Disk(Protocol):
    """The music folder as `run` writes it: paths under the root, with /."""

    def library(self) -> str | None:
        """The id in `root.json`; None when it is missing or can't be read."""

    def claimed(self) -> bool:
        """Whether this computer may write: the claim its own, or the folder not shared."""

    def space(self) -> tuple[int, int]:
        """The disk's size and its free space, in bytes."""

    def matches(self, path: str, row: Row) -> bool:
        """Whether the file at `path` still holds `row` (`Row.same_as`)."""

    def named(self, path: str) -> list[str]:
        """The paths in `path`'s folder of its name key (A8.15), itself among them if there."""

    def same(self, path: str, other: str) -> bool:
        """Whether two paths name one file (a name the disk spells another way, case aside)."""

    def away(self, path: str) -> str | None:
        """The linked folder `path` lies in that isn't reached (no mark of this library in it:
        its drive away, or an empty mount point), else None."""

    def fetched(self, step: Step) -> bool:
        """Whether the bytes a place or an outside change puts are here, whole."""

    def save_batch(self, doc: Mapping[str, Any]) -> bool: ...

    def trash(self, path: str) -> None:
        """The file to this computer's trash; `aside.CantTrash` when there is none."""

    def move(self, path: str, to: str) -> None:
        """Renamed, never over a file (FileExistsError)."""

    def place(self, step: Step) -> None:
        """The fetched bytes moved to `step.path`, never over a file (FileExistsError)."""

    def rewrite(self, step: Step) -> None:
        """The fetched bytes outside the audio written into the file at `step.path`."""

    def write_tags(self, path: str, fields: Mapping[str, Any]) -> None: ...

    def spelling(self, path: str) -> str | None:
        """`path` (a file's or a folder's) as the disk holds it, each part as it lists it: on a
        disk that sets case aside, in the case it keeps; None when nothing is there."""

    def respell(self, path: str, to: str) -> bool:
        """The folder at `path` renamed `to`, a spelling of the same name (case aside), when the
        disk holds the two as one folder: a rename of case only, through a half-way name where
        the filesystem needs it, never over another folder (FileExistsError); False, and nothing
        done, where they are two folders or none (a disk that tells case apart)."""


@dataclass(frozen=True)
class Ran:
    """What a run did: the record's rows after, the steps made, the songs set aside, why it
    stopped (None: every step was tried), with its path or what was wrong, and the bytes more
    needed (ROOM); and the steps not tried (behind a song set aside or waiting here, or waiting
    for their bytes or their path)."""

    rows: dict[str, Row]
    done: tuple[Step, ...]
    aside: asides.Aside
    stopped: str | None = None
    detail: str = ""
    needed: int = 0
    waiting: tuple[Step, ...] = ()
    away: tuple[str, ...] = ()  # the linked folders not reached, whose steps wait


def _spelled(s: Step, at: str) -> Step:
    """`s` with the path it puts its file at as the disk holds it (`at`)."""
    assert s.now is not None
    now = replace(s.now, path=at)
    return replace(s, to=at, now=now) if s.kind == MOVE else replace(s, path=at, now=now)


def _repathed(s: Step, at: Mapping[str, str]) -> Step:
    """A later step of a file this run put where the disk spells it otherwise (`at`): at that
    path."""
    q = at.get(s.path)
    if q is None:
        return s
    return replace(s, path=q, was=s.was and replace(s.was, path=q),
                   now=s.now and (s.now if s.kind == MOVE else replace(s.now, path=q)))  # fmt: skip


def _after(rows: dict[str, Row], s: Step) -> None:
    """The record's rows once `s` is made."""
    if s.kind == TRASH:
        rows.pop(s.path, None)
        return
    assert s.now is not None
    if s.kind == MOVE:
        rows.pop(s.path, None)
    rows[s.dest] = s.now


def run(
    p: Plan,
    disk: Disk,
    rows: Mapping[str, Row],
    aside: asides.Aside,
    *,
    library: str,
    computer: str,
    now: int,
    scanned: Collection[str] = (),
) -> Ran:
    """`p`'s steps made on `disk` (the module's "The run"), the record's `rows` and `aside` kept
    up with them; `scanned` the paths a scan has looked at since a run last stopped for one there,
    finding nothing to log (what stops a run there now sets its song aside instead: the scan can
    change nothing). The caller saves the record (and `aside.json`), then removes `batch.json`."""
    out = dict(rows)
    done: list[Step] = []
    blocked: set[Song] = set()
    waiting: list[Step] = []
    steps = list(p.steps)
    failed: dict[Song, tuple[str, str]] = {}  # set aside in this run: put once, at its end
    moved: dict[Song, Song] = {}  # a song moved in this run: its name now
    away: set[str] = set()
    looked = {name_key(x) for x in scanned}
    spelled_at: dict[str, str] = {}  # a path this run put a file at: as the disk spells it

    def kept() -> asides.Aside:
        return aside.put_all({moved.get(k, k): v for k, v in failed.items()}, now)

    def stop(i: int, why: str, detail: str = "") -> Ran:
        rest = (*waiting, *steps[i:])
        return Ran(out, tuple(done), kept(), why, detail, 0, rest, tuple(sorted(away)))

    def unsafe(i: int) -> Ran | None:
        if disk.library() != library:
            return stop(i, ROOT, "root.json isn't this library's")
        if not disk.claimed():
            return stop(i, CLAIM, "another computer syncs this folder")
        return None

    def put_aside(s: Step, reason: str, detail: str) -> None:
        blocked.add(s.song)
        failed[s.song] = (reason, detail)

    def unreached(s: Step) -> str | None:
        return disk.away(s.path) or (disk.away(s.dest) if s.dest != s.path else None)

    if not steps:
        return Ran(out, (), aside)
    if (no := unsafe(0)) is not None:
        return no
    # what can be made now: a linked folder not reached gets no step, and a file is placed only
    # from bytes here; batch.json names only those (it named every step of a fill of 50,000)
    held: dict[int, str | None] = {}
    for s in steps:
        link = unreached(s)
        if link is not None:
            away.add(link)
            held[id(s)] = link
        elif s.kind in (PLACE, OUTSIDE) and not disk.fetched(s):
            held[id(s)] = None
    recorded = [s for s in steps if id(s) not in held]
    if recorded and not disk.save_batch(batch_doc(recorded, computer, now)):
        return stop(0, UNRECORDED, "batch.json couldn't be written")
    key = p.rule.key  # one name under the cluster's rule (A8.15): as the disk spells it or not
    leaving = {key(s.path) for s in recorded if s.kind in (TRASH, MOVE)}
    for i, s in enumerate(steps):
        if s.song in blocked or id(s) in held:
            blocked.add(s.song)
            waiting.append(s)
            continue
        if i and (no := unsafe(i)) is not None:
            return no
        s = _repathed(s, spelled_at)
        if s.kind == FOLDER:  # case only; a disk that tells case apart has two folders: none
            assert s.to is not None
            there = disk.spelling(s.path)
            if there is None:
                continue  # nothing there any more
            if nfc(there) == s.to:
                out = renamed_rows(out, s.path, s.to)  # spelled so already
                continue
            if nfc(there) != s.path:  # renamed by hand since the record: the scan logs it
                if name_key(s.path) in looked:
                    waiting.append(s)
                    continue
                return stop(i, RESCAN, s.path)
            try:
                renamed = disk.respell(s.path, s.to)
            except OSError as e:  # a half-way name taken, or the folder in use: the next batch
                log.warning("%s couldn't be renamed %s: %s", s.path, s.to, e)
                out = renamed_rows(out, s.to, s.path)  # what went into it, as the disk spells it
                waiting.append(s)
                continue
            if renamed:
                out = renamed_rows(out, s.path, s.to)
                for k in list(aside.changes):  # a song set aside, named where it is now
                    if (q := renamed_path(k[0], s.path, s.to)) is not None:
                        aside = aside.rekey(k, (q, k[1]))
                done.append(s)
            continue
        if s.was is not None and not disk.matches(s.path, s.was):
            if name_key(s.path) in looked:  # a scan found nothing: it can't be told otherwise
                put_aside(s, asides.FAILED, "it isn't what the record says; a scan logged nothing")
                continue
            return stop(i, RESCAN, s.path)  # changed here since the record: scanned first
        if s.kind in (MOVE, PLACE):  # names compared by the rule's key: a disk spells them its way
            src = s.path if s.kind == MOVE else None
            others = [x for x in disk.named(s.dest) if key(x) == key(s.dest)
                      and (src is None or not disk.same(x, src))]  # fmt: skip
            known = {key(k) for k in out} if others else set()
            strange = [x for x in others if key(x) not in known]
            if strange and name_key(s.dest) in looked:  # a folder, a file the scan doesn't read
                put_aside(s, asides.NAME, f"{strange[0]} holds its name; the scan doesn't read it")
                continue
            if strange:
                return stop(i, RESCAN, s.dest)  # a file the record doesn't hold there
            if others:
                blocked.add(s.song)
                if any(key(x) in leaving for x in others):
                    waiting.append(s)  # still to leave: the next batch
                else:
                    put_aside(s, asides.NAME, f"{others[0]} holds its name in this folder")
                continue
        try:
            if s.kind == TRASH:
                disk.trash(s.path)
            elif s.kind == MOVE:
                disk.move(s.path, s.dest)
            elif s.kind == PLACE:
                disk.place(s)
            elif s.kind == OUTSIDE:
                disk.rewrite(s)
            else:
                assert s.now is not None
                disk.write_tags(s.path, s.now.fields)
        except FileExistsError, FileNotFoundError:
            if name_key(s.dest) in looked:
                put_aside(s, asides.NAME, f"{s.dest} was taken or gone at the last moment")
                continue
            return stop(i, RESCAN, s.dest)  # taken or gone at the last moment: never written over
        except OSError as e:
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                return stop(i, ROOM, s.dest)
            put_aside(s, *asides.reason_of(e))
            continue
        if s.kind in (MOVE, PLACE):  # recorded as the disk holds it: a folder it spells otherwise
            at = disk.spelling(s.dest)
            if at is not None and at != s.dest:
                spelled_at[s.dest] = at
                s = _spelled(s, at)
        _after(out, s)
        leaving.discard(key(s.path))
        done.append(s)
        if s.kind == MOVE:  # set aside later, it is named where it is now
            now_at = (s.dest, s.song[1])
            moved[s.song] = now_at
            aside = aside.rekey(s.song, now_at)
    made = {s.song for s in done} - blocked
    made |= {moved[x] for x in made if x in moved}
    return Ran(out, tuple(done), kept().cleared(made), None, "", 0, tuple(waiting),
               tuple(sorted(away)))  # fmt: skip


def mark_links(root: str, links: Iterable[str], library: str) -> list[str]:
    """Each linked folder the scan reached (`scanner.Tree.links`) marked as this library's: a
    hidden `.musikata-link` holding its id, written the first time it is reached (the scan's
    edge calls it after each scan). A linked folder without its mark later gets no step (R20.16):
    its drive away, the link leads to an empty mount point, and nothing is written under it. A
    mark written into an empty mount point the drive later covers fails toward doing nothing.
    Gives the folders marked now."""
    out = []
    for rel in sorted(links):
        folder = scanner.full_path(root, rel)
        mark = os.path.join(folder, LINK_MARK)
        if not os.path.isdir(folder) or os.path.lexists(mark):
            continue  # gone since the scan, or marked
        if store.write_json(mark, {"id": library}, FORMAT):
            out.append(rel)
    return out


# ---------- where the trash put each file a batch moved there (decision 2 of Dec 12)

BIN_FILE = "trashed.json"
BIN_FORMAT = 1


@dataclass(frozen=True)
class Binned:
    """A file a batch moved to this computer's trash: the path it had, where the trash put it
    (`trash`, a full path), its size, and its audio hash (a song's) or whole hash (any other
    file's), by which a song an edit brings back is restored from there (A8.14)."""

    path: str
    trash: str
    size: int
    hash: str | None = None
    sha256: str | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"path": self.path, "trash": self.trash, "size": self.size}
        if self.hash is not None:
            out["hash"] = self.hash
        if self.sha256 is not None:
            out["sha256"] = self.sha256
        return out


def binned_path(root: str) -> str:
    """`<root>/.musikata/sync/trashed.json`."""
    return os.path.join(store.sync_dir(root), BIN_FILE)


def _binned_one(v: Any) -> Binned | None:
    if not isinstance(v, dict):
        return None
    path, where, size = v.get("path"), v.get("trash"), v.get("size")
    h, sha = v.get("hash"), v.get("sha256")
    if not (isinstance(path, str) and path and isinstance(where, str) and where):
        return None
    if type(size) is not int or size < 0:
        return None
    if not all(x is None or (isinstance(x, str) and _HEX64.fullmatch(x)) for x in (h, sha)):
        return None
    return Binned(path, where, size, h, sha)


def load_binned(root: str) -> list[Binned]:
    """`trashed.json` read in its shapes: what isn't one of its entries passed by, and an entry
    whose file is no longer where the trash put it (the trash emptied since) dropped."""
    found = store.read_json(binned_path(root), BIN_FORMAT)
    files = (found.data or {}).get("files")
    if not isinstance(files, list):
        return []
    out = []
    for v in files:
        b = _binned_one(v)
        if b is not None and os.path.lexists(b.trash):
            out.append(b)
    return out


def save_binned(root: str, items: Sequence[Binned]) -> bool:
    return store.write_json(binned_path(root), {"files": [b.to_json() for b in items]}, BIN_FORMAT)


# ---------- the edge: a rename that never replaces, and the folder on a real disk


def _excl(platform: str = sys.platform, libc: Any = None) -> Callable[[bytes, bytes], int] | None:
    """The system's rename that refuses an existing target, as a function of two paths giving 0
    or -1 (errno set): Linux's `renameat2` with RENAME_NOREPLACE, macOS's `renamex_np` with
    RENAME_EXCL; None where there is neither (Windows' own rename refuses already)."""
    name = "renameat2" if platform.startswith("linux") else {"darwin": "renamex_np"}.get(platform)
    if name is None:
        return None
    if libc is None:
        try:
            libc = ctypes.CDLL(None, use_errno=True)
        except OSError:  # pragma: no cover - a system without a C library to load
            return None
    fn: Any = getattr(libc, name, None)
    if fn is None:
        return None
    if name == "renameat2":
        return lambda a, b: int(fn(-100, a, -100, b, 1))  # AT_FDCWD, RENAME_NOREPLACE
    return lambda a, b: int(fn(a, b, 4))  # RENAME_EXCL


_EXCL = _excl()
_NO_FLAG = (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP)
_NO_LINK = (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK)


def rename_new(src: str, dst: str, platform: str = sys.platform) -> None:
    """`src` renamed to `dst`, never over a file there: FileExistsError when one is (a rename of
    case only of the file itself goes on). Windows' rename refuses an existing target; elsewhere
    the system's exclusive rename, else a hard link then the old name removed, else (a
    filesystem with neither) a look then the rename."""
    try:
        _rename_new(src, dst, platform)
    except FileExistsError:
        try:
            itself = os.path.samefile(src, dst)
        except OSError:
            itself = False
        if not itself or name_key(src) != name_key(dst):
            raise  # another file, or the file's own hard link under another name
        os.rename(src, dst)  # a rename of case only, the file itself at the name


def _rename_new(src: str, dst: str, platform: str) -> None:
    if platform.startswith("win"):
        os.rename(src, dst)
        return
    excl = _EXCL
    if excl is not None:
        if excl(os.fsencode(src), os.fsencode(dst)) == 0:
            return
        err = ctypes.get_errno()
        if err not in _NO_FLAG:
            raise OSError(err, os.strerror(err), src, None, dst)
    try:
        os.link(src, dst, follow_symlinks=False)
    except OSError as e:
        if e.errno not in _NO_LINK or isinstance(e, FileExistsError):
            raise
        if os.path.lexists(dst):
            raise FileExistsError(errno.EEXIST, "a file is there", dst) from None
        os.rename(src, dst)
        return
    try:
        os.unlink(src)
    except OSError:  # the old name can't go (its folder read-only): the new one taken back
        os.unlink(dst)
        raise


def refused_here(path: str, platform: str = sys.platform) -> None:
    """OSError (EINVAL: set aside as a name) for a name Windows can't make, on Windows, whatever
    rule the plan was given: `a:b` would be a stream of `a`, `a.` the file `a`, `CON` the console
    (A8.15)."""
    if platform.startswith("win") and (why := names.WINDOWS_NTFS.refuses(path)) is not None:
        raise OSError(errno.EINVAL, f"a name Windows can't make ({why})", path)


class Folder:
    """The music folder on a real disk (`Disk`): `read(full path)` reads a file as the scan does
    (None when there is none), `trash(full path)` moves one to the system's trash (where it put
    it, `art.to_trash_at`, kept in `trashed.json`; or only whether it did, `art.to_trash`),
    `write_tags(full path, fields)` is the batch writer's (A3.4), `waiting(step)` the full path
    of the fetched bytes of a place or an outside change (A8.14, None while not fetched),
    `claimed()` the claim's (A8.18)."""

    def __init__(
        self,
        root: str,
        *,
        read: Callable[[str], Row | None],
        trash: Callable[[str], bool | str | None],
        write_tags: Callable[[str, Mapping[str, Any]], None],
        waiting: Callable[[Step], str | None],
        claimed: Callable[[], bool] = lambda: True,
    ) -> None:
        self.root = root
        self._read, self._trash, self._write_tags = read, trash, write_tags
        self._waiting, self._claimed = waiting, claimed
        self._listed: dict[str, list[str]] = {}  # each folder's names, this run's (`named`)
        self._dirs: dict[str, list[str]] = {}  # each folder's names by its full path (`spelling`)

    def full(self, path: str) -> str:
        """`path` on the disk: as given when it is there, else each part that is there in another
        Unicode form (a copy from a Mac keeps NFD) as the disk spells it."""
        exact = scanner.full_path(self.root, path)
        if os.path.lexists(exact):
            return exact
        return self._spelled(path.split("/"))

    def _spelled(self, parts: Sequence[str]) -> str:
        cur = self.root
        for part in parts:
            here = os.path.join(cur, part)
            if not os.path.lexists(here):
                try:
                    names = sorted(os.listdir(cur))
                except OSError:
                    names = []
                key = nfc(part)
                here = next((os.path.join(cur, n) for n in names if nfc(n) == key), here)
            cur = here
        return cur

    def folder_of(self, path: str) -> str:
        """The full path of `path`'s folder, each part that is there as the disk spells it (one
        part in another Unicode form is that folder, never a second one beside it), made as
        needed."""
        folder = self._spelled(path.split("/")[:-1])
        os.makedirs(folder, exist_ok=True)
        return folder

    @property
    def batch_path(self) -> str:
        return os.path.join(store.sync_dir(self.root), BATCH_FILE)

    def library(self) -> str | None:
        return roots.root_id(self.root)

    def claimed(self) -> bool:
        return self._claimed()

    def space(self) -> tuple[int, int]:
        usage = shutil.disk_usage(self.root)
        return usage.total, usage.free

    def look(self, path: str) -> Row | None:
        return self._read(self.full(path))

    def matches(self, path: str, row: Row) -> bool:
        found = self.look(path)
        return found is not None and found.same_as(row)

    def named(self, path: str) -> list[str]:
        """Each folder listed once a run (a flat folder of 50,000 was listed per step), again
        after a step changed it."""
        folder, _, name = path.rpartition("/")
        names = self._listed.get(folder)
        if names is None:
            try:
                names = self._listed[folder] = os.listdir(self.full(folder))
            except OSError:
                return []
        key = name_key(name)
        return sorted(f"{folder}/{n}" if folder else n for n in names if name_key(n) == key)

    def same(self, path: str, other: str) -> bool:
        if path == other:
            return True
        try:
            return os.path.samefile(self.full(path), self.full(other))
        except OSError:
            return False

    def away(self, path: str) -> str | None:
        parts = path.split("/")[:-1]
        library = None
        for n in range(1, len(parts) + 1):
            rel = "/".join(parts[:n])
            full = self.full(rel)
            if not scanner.is_link(full):
                continue
            library = library or self.library()
            found = store.read_json(os.path.join(full, LINK_MARK), FORMAT)
            data = found.data if isinstance(found.data, dict) else {}
            if library is None or data.get("id") != library:
                return rel
        return None

    def fetched(self, step: Step) -> bool:
        w = self._waiting(step)
        return w is not None and os.path.isfile(w)

    def save_batch(self, doc: Mapping[str, Any]) -> bool:
        self._listed.clear()  # a run begins: the folders listed again
        self._dirs.clear()
        return store.write_json(self.batch_path, doc, FORMAT)

    def _changed(self, *paths: str) -> None:
        for p in paths:
            self._listed.pop(p.rpartition("/")[0], None)

    def load_batch(self) -> Batch | None:
        """batch.json left by a crash; None when there is none or it can't be read as one."""
        found = store.read_json(self.batch_path, FORMAT)
        if found.data is None:
            return None
        try:
            return batch_of(found.data)
        except BatchError:
            return None

    def drop_batch(self) -> bool:
        return store.put_back(self.batch_path, None)

    def trash(self, path: str) -> None:
        """The file to the trash, and where the trash put it kept with its hashes (a song's audio
        hash, any other file's whole hash, worked out first when the scan's read hasn't it)."""
        full = self.full(path)
        if not os.path.lexists(full):
            raise FileNotFoundError(errno.ENOENT, "it isn't there any more", full)
        row = self._read(full)
        size = os.stat(full).st_size
        sha = None if row is None else row.sha256
        song = row is not None and row.hash is not None
        if not song and sha is None:
            with contextlib.suppress(OSError):
                sha = scanner.whole_hash(full)
        self._changed(path)
        where = self._trash(full)
        if not where:
            raise asides.CantTrash(errno.EIO, "it couldn't be moved to the trash", full)
        if isinstance(where, str):
            item = Binned(path, where, size, row.hash if row is not None else None, sha)
            if not save_binned(self.root, [*load_binned(self.root), item]):
                log.warning("where %s went in the trash couldn't be kept", path)

    def move(self, path: str, to: str) -> None:
        """Renamed, never over a file; across drives (a linked folder on another), copied beside
        its new name, checked, renamed into it, then the original removed."""
        refused_here(to)
        src, dst = self.full(path), os.path.join(self.folder_of(to), to.rpartition("/")[2])
        self._changed(path, to)
        try:
            rename_new(src, dst)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            self._across(src, dst)

    @staticmethod
    def _across(src: str, dst: str) -> None:
        folder, name = os.path.split(dst)
        half = os.path.join(folder, f".{name}.musikata-moving")
        shutil.copy2(src, half)
        try:
            if not filecmp.cmp(src, half, shallow=False):
                raise OSError(errno.EIO, "the copy isn't the file", dst)
            rename_new(half, dst)
        except BaseException:
            os.unlink(half)
            raise
        os.unlink(src)

    def leftover(self, path: str, to: str) -> None:
        """A move's old name still there once the move is made (recovery): removed when it is the
        file at its new name (a hard link) or a copy of it byte for byte (across drives)."""
        src, dst = self.full(path), self.full(to)
        try:
            one = os.path.samefile(src, dst) or filecmp.cmp(src, dst, shallow=False)
        except OSError:
            return
        if one:
            os.unlink(src)

    def place(self, step: Step) -> None:
        """The fetched bytes moved into place, never over a file; then the library's fields
        written where they hold others (a song fetched by its audio from a copy whose tags
        differ, or one back from a trash: A8.14)."""
        w = self._waiting(step)
        if w is None:
            raise FileNotFoundError(errno.ENOENT, "its bytes aren't here", step.path)
        refused_here(step.path)
        dst = os.path.join(self.folder_of(step.path), step.path.rpartition("/")[2])
        self._changed(step.path)
        rename_new(w, dst)
        self._fields(dst, step)

    def rewrite(self, step: Step) -> None:
        """The fetched file put in place of the one it changes outside MusiKata's fields: the same
        song, just checked against the record (as a save's safe write replaces its file); then the
        fields this copy holds for it written again where the sender's file holds others (edited
        here, unseen by the sender: A8.14), so the file holds what its row says."""
        w = self._waiting(step)
        if w is None:
            raise FileNotFoundError(errno.ENOENT, "its bytes aren't here", step.path)
        full = self.full(step.path)
        os.replace(w, full)
        self._fields(full, step)

    def _fields(self, full: str, step: Step) -> None:
        """The fields `step`'s row holds written into the file put at `full` where it holds
        others."""
        if step.now is None:
            return
        found = self._read(full)
        if found is None or canonical(dict(found.fields)) != canonical(dict(step.now.fields)):
            self._write_tags(full, step.now.fields)

    def write_tags(self, path: str, fields: Mapping[str, Any]) -> None:
        self._write_tags(self.full(path), fields)

    def respell(self, path: str, to: str) -> bool:
        """The folder renamed in case only where the disk holds both spellings as one folder (a
        filesystem that sets case aside); first in one rename, then, where the filesystem kept
        the old spelling, through a hidden half-way name beside it (`CASE_HALF`), each rename
        never over another folder."""
        src = self.full(path)
        parent, old = os.path.split(src)
        name = to.rpartition("/")[2]
        new = os.path.join(parent, name)
        try:
            if not os.path.isdir(src) or not os.path.samefile(src, new):
                return False  # two folders, or the new spelling none: case told apart here
        except OSError:
            return False
        self._listed.clear()
        self._dirs.clear()
        if nfc(old) == nfc(name):
            return True
        rename_new(src, new)  # a rename of case only of the folder itself
        if self._spelled_as(parent, name):
            return True
        half = os.path.join(parent, CASE_HALF.format(old))
        rename_new(src, half)  # the filesystem kept the old spelling: through a half-way name
        rename_new(half, new)
        return True

    @staticmethod
    def _spelled_as(parent: str, name: str) -> bool:
        try:
            return any(nfc(n) == nfc(name) for n in os.listdir(parent))
        except OSError:
            return False

    def mend(self, path: str, to: str) -> str | None:
        """At the next start (`recover`'s `respelled`): a folder rename a crash cut short between
        its two renames finished (the half-way name renamed `to`, nothing there under the new
        spelling); how the disk spells the folder now (`to`, `path`, or another case someone gave
        it by hand), where it holds the two as one folder; None where it doesn't (two folders, or
        none)."""
        folder, _, old = path.rpartition("/")
        parent = self.full(folder) if folder else self.root
        name = to.rpartition("/")[2]
        half, new = os.path.join(parent, CASE_HALF.format(old)), os.path.join(parent, name)
        if os.path.isdir(half) and not os.path.lexists(new):
            with contextlib.suppress(OSError):  # left for the scan, the plan tries again
                rename_new(half, new)
        self._listed.clear()
        src = os.path.join(parent, old)
        try:
            there = os.path.lexists(src)
            one = os.path.samefile(src, new) if there else os.path.isdir(new)
        except OSError:
            one = False
        if not one:
            return None
        try:
            listed = os.listdir(parent)
        except OSError:
            return None
        key = nfc(name).casefold()
        now = next((n for n in listed if n == name), None) or next(
            (n for n in listed if nfc(n).casefold() == key), name
        )
        return f"{folder}/{now}" if folder else now

    def spelling(self, path: str) -> str | None:
        """`path` as the disk holds it: each part there as given found in the listing of its
        folder, in the case and form the disk keeps it; a part not there as given, in another
        Unicode form (`full`); None when nothing is there. The folders above the last part come
        from a listing kept for the run (each folder listed once, again at the next run and after
        a folder step); a folder's own name is read afresh, so the folder step's guard sees a
        rename by hand made since; a file's own name is as given (it was just written so)."""
        cur, out = self.root, list[str]()
        parts = path.split("/")
        for i, part in enumerate(parts):
            here = os.path.join(cur, part)
            if not os.path.lexists(here):
                here = self._spelled([*out, part])
                if not os.path.lexists(here):
                    return None
                part = os.path.basename(here)
            elif i < len(parts) - 1:
                part = self._listed_as(cur, part)
            elif os.path.isdir(here):  # the folder itself: afresh
                part = self._listed_as(cur, part, fresh=True)
            out.append(part)
            cur = os.path.join(cur, part)
        return "/".join(out)

    def _listed_as(self, folder: str, part: str, fresh: bool = False) -> str:
        """`part`, there in `folder`, as the folder lists it: from the listing kept, listed again
        when it lacks it (or at once, `fresh`)."""
        for again in (True,) if fresh else (False, True):
            names = None if again else self._dirs.get(folder)
            if names is None:
                try:
                    names = self._dirs[folder] = os.listdir(folder)
                except OSError:
                    return part
            if part in names:
                return part
            key = nfc(part).casefold()
            found = next((n for n in names if nfc(n).casefold() == key), None)
            if found is not None:
                return found
        return part
