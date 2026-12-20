"""A deterministic simulation of several copies of one library (A8.20): each copy the real
`musikata_core.sync` logic (its key, its cluster's records, a `session.Session` per connection), its
own fake clock, set off from the others; and a fake network between them that delays and reorders
what it carries, duplicates `records` messages, drops connections and cuts copies off and joins them
again. One seed drives all of it, so a failure is replayed from its seed.

    sim = Sim(3, seed=7)
    sim.found(0)                       # copy 0 founds the cluster
    sim.pair(0, 1)                     # 0 introduces 1, which takes 0's records (A8.8's end)
    sim.remove(0, 1); sim.rename(2, "Studio"); sim.leave(2)
    sim.cut(0); sim.connect_all(); sim.run()
    sim.random_steps(40)               # the seed's own scenario: these and faults, interleaved
    sim.heal()                         # every copy joined, no faults, until nothing changes
    sim.verdict()                      # the records' cluster, who is in it, who is stranded

It carries the cluster's records (#177, S1): introducing, removing, renaming and leaving on any
copy, and the records passed when copies connect (A8.9). A copy is paired either by being handed
its introducer's records with its introduction, as A8.8's last step leaves it (`pair`), or by a
whole pairing over the network (`pair_live`, #177 S2): the newcomer calls with `pair`, both sides'
`pairing.Pairing` press Pair once they show the words, and each keeps the records its pairing
ends with.

It carries the log (#179, S1): each copy holds a `log.Log` of abstract entries in a MemoryKeeper,
makes entries in its own log (`write`, one past a message's 1 MiB with `big`), and runs an
`log.Exchange` on each connection once ready, every entry it stores passed on to its other
connections (a copy between two others relays), applied at once unless held at a newer format; the
exchange's Broken closes its connection, as the engine does.

It carries a folder per copy (#179, S2), once `start` gives the library every copy begins from: each
copy's folder is an in-memory model (path to whole hash, audio hash, fields, non-sound
fingerprint, `merge.File`) with the values kept beside the files, and a trash of its own. A copy
makes changes as entries from what its folder holds (`edit`, `rate`, `move`, `trash`, `add`,
`replace`, `outside`, `value`, `playlist`, or the seed's own, `random_changes`), applies an entry
once every entry it had seen is applied (`merge.ready`), and whatever it applies, its own or what
arrives, lands through `merge.land` over every entry it has applied; a file
gone from its folder goes into its trash when the merge says a rule sent it there, and is counted
`lost` when not (each file found again by path and whole hash, two copies of one file two), and
each file in a folder checked to hold a whole hash some file of its audio was made with
(`impossible` when not).

It applies through the plan (#179, S5): each copy's folder is a disk in memory (`FakeDisk`, an
`apply.Disk`), and what the entries land is made of it by `apply.plan` and `apply.run`, step by
step, a step that fails set aside (`aside`); with `crash` set, a copy crashes before any step (or
between saving its record and removing `batch.json`) and starts again from its files: the record
as last saved, `batch.json` read back (`apply.recover`), and the batch planned again.

It carries the song record (#179, S4): each copy's record (`record.Record`) is what its folder held
when it last logged, brought up to date with every batch it lands (A8.13). A copy's scan finds its
folder changed outside MusiKata (`scan`, given the folder as it now is on its disk): the difference
against its record is logged as entries, landed as any, and the record taken from it; a file it
logs `missing` stays in the library (it isn't a delete) and is kept `away` from its own disk and
record. A newcomer with an empty folder fills from another copy's snapshot (`fill`): the sender's
record in `record` messages framed as the wire frames them, the plan's files fetched as its own
base, and its log carried on from the snapshot's positions, so the entries after come as any.

It moves files through the transfer (#179, S6), with `transfer` set: each file's bytes made from its
hashes (`bytes_of`: the bytes before and after its audio from its whole hash, its audio from its
audio hash), a copy's own new files its own (`FakeDisk.local`), every other's fetched through a
`transfer.Exchange` on each connection into its disk's waiting files (`FakeFiles`, from
`FakeSource`s) in parts of a few bytes, so a break falls at any frame, and placed only once
checked (`FakeDisk.unchecked` counts any that wasn't); a copy restarts (`restart`) from its waiting
files, pauses and resumes, and the network's ticks pump each connection at its deadline.

It saves through the journal (#179, S8): a copy's own change (`edit`, `move`, `add`, …) is written
to its disk first, as MusiKata's save writes it (`_save`), then logged through `sync.journal`'s
Journal, which makes the entry and brings the copy's record up with it, so its next batch has
nothing to make of it and no scan logs it again (`saves` counts them). A change no save could make
(a move or a new file onto a name a file holds, a change to a file still being fetched) is logged
as it came and landed as any entry, as the seed's two files at one path need; and a receiver lands
a save in parts only once it holds them all (`journal.complete`).

**The network.** A connection is a pair of sessions, caller and listener, wired through the network:
each frame is delivered after its own delay, so frames of different connections cross, while one
connection's keep their order (TCP's). TCP loses nothing silently, so a drop is the connection cut
(both sessions told it ended, what was in flight lost); a `records` frame, or an `entry` carried
whole, may be delivered twice, as a retrying copy would send it. A copy cut off reaches no one
until joined again."""

from __future__ import annotations

import dataclasses
import errno
import hashlib
import heapq
import json
import os
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from musikata_core.sync import (
    apply,
    cluster,
    journal,
    keys,
    listings,
    merge,
    names,
    pairing,
    record,
    session,
    transfer,
    wire,
)
from musikata_core.sync import aside as asides
from musikata_core.sync import log as logs
from musikata_core.sync.session import (
    Closed,
    Learned,
    LogReceived,
    Me,
    Ready,
    Received,
    Role,
    Session,
)

T0 = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
LIBRARY = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
GB = 1_000_000_000
NAMES = ("Desktop", "Laptop", "Studio-PC", "Media-PC", "Den", "Attic", "Garage", "Office")


PATHS = tuple(
    f"{a}/{t}.flac" for a in ("Lumen Drift", "Marrow Oak") for t in ("Tidewater", "Kindling")
)
TWIN = "Lumen Drift/tidewater.flac"  # PATHS[0] but for case: a name the strictest rule makes one


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def song_file(content: str, added: int = 0, **fields: object) -> merge.File:
    """A song whose audio is `content`: its hashes made from it, its fields given."""
    return merge.File(
        digest(content + " whole"), len(content), digest(content), fields, None, added
    )


def rows_of(library: merge.Library | dict[str, merge.File]) -> list[tuple[str, record.Row]]:
    """A folder model's files as the scan's rows."""
    files = library.files if isinstance(library, merge.Library) else library
    return [
        (p, record.Row(p, f.size, f.hash, f.sha256, f.nonsound, f.fields, f.added or None))
        for p, f in sorted(files.items())
    ]


def _found(
    path: str,
    f: merge.File,
    after: list[tuple[str, merge.File]],
    ruled: list[tuple[str, merge.Trashed]],
) -> str | None:
    """Where a file a folder held is after a landing, found by path and whole hash: "here" (the
    same path and bytes, the same bytes elsewhere, or changed in place by an entry, its origin the
    same) or "trash" (a rule sent it there, by path and bytes, else its origin); None: lost. The
    match is taken out of its list, so two copies of one file are two."""
    tests: list[Callable[[str, merge.File], bool]] = [
        lambda p, g: (p, g.sha256) == (path, f.sha256),
        lambda p, g: g.sha256 == f.sha256,
        lambda p, g: g.origin == f.origin,
    ]
    for test in tests:
        for where, pool in (("here", after), ("trash", ruled)):
            for i, (p, g) in enumerate(pool):
                if test(p, g):
                    del pool[i]
                    return where
    return None


def _printed(f: merge.File) -> merge.File:
    """A song with its non-sound fingerprint, worked out from its bytes when not given."""
    if f.hash is None or f.nonsound is not None:
        return f
    return dataclasses.replace(f, nonsound=digest(f"{f.sha256} other frames"))


def file_of(r: record.Row) -> merge.File:
    """A row as the folder model's file; a song's whole hash "" when the row doesn't know it (a
    tag written since: it is fetched by its audio, decision of Dec 12), its origin its audio."""
    if r.sha256 is None:
        assert r.hash is not None
        return merge.File("", r.size, r.hash, dict(r.fields), r.nonsound, r.added or 0, r.hash)
    return merge.File(r.sha256, r.size, r.hash, dict(r.fields), r.nonsound, r.added or 0)


def _stream(seed: str, n: int) -> bytes:
    block = hashlib.sha256(seed.encode()).digest()
    return (block * (n // len(block) + 1))[:n]


def layout(size: int) -> tuple[int, int]:
    """Where a simulated file of `size` bytes holds its audio: after 4 bytes, before the last 4."""
    head = min(4, size)
    return head, size - min(4, size - head)


MADE: dict[bytes, tuple[str, str | None]] = {}  # each simulated file's bytes: its two hashes


def bytes_of(sha256: str, audio: str | None, size: int) -> bytes:
    """A simulated file's bytes: those before and after its audio made from its whole hash, its
    audio from its audio hash (two files of one audio share it), `size` of them in all; kept in
    MADE, so the bytes give their hashes back (a fake SHA-256 and audio hash)."""
    start, end = layout(size)
    data = (
        _stream(sha256, start)
        + _stream(audio or sha256, end - start)
        + _stream(sha256 + " tail", size - end)
    )
    MADE.setdefault(data, (sha256, audio))
    return data


def hashes_of(data: bytes) -> tuple[str, str | None]:
    """The whole and audio hashes of bytes made by `bytes_of` (others: their SHA-256, no audio)."""
    return MADE.get(data, (hashlib.sha256(data).hexdigest(), None))


def file_bytes(f: merge.File) -> bytes:
    return bytes_of(f.sha256, f.hash, f.size)


class Crash(BaseException):
    """A copy stopping dead mid-batch: nothing after it runs."""


class FakeDisk:
    """A music folder in memory as `apply.run` writes it (`apply.Disk`): its files (a path to a
    `merge.File`), its trash, `root.json`'s id, the claim, its room, and `batch.json`; `fail`
    makes an operation on a path raise, `unfetched` the places whose bytes aren't here yet, and
    `crash_at` stops it dead (`Crash`) before that many operations are done (`ops`, the batch
    record's write the first). A rename never replaces a file: one to a name a file holds (by
    its name key, the file itself aside) raises FileExistsError and is counted (`refused`).

    With `traits` (`names.Rule`, #179's S7) it is a filesystem of that kind: a path names the file
    it holds under the same `held` name (case or Unicode form set aside as it sets them aside), a
    name is kept in its form (`stored`: macOS's NFD) and a new one goes into the folder already
    there under another case, and a name it refuses is refused (EINVAL, counted in `bad_names`:
    never, as the plan writes only what every copy can make). Without, it is the disk #207's
    tests were written for: exact paths, a name taken by its name key. A folder is renamed in
    case only (`respell`, decision 3 of Dec 12) where the traits set case aside, in one rename,
    or with `case_direct` false through a half-way name (each rename an operation), never over
    another folder; `mend` finishes one a crash cut short."""

    def __init__(
        self,
        files: dict[str, merge.File] | None = None,
        library: str = LIBRARY,
        traits: names.Rule | None = None,
    ):
        self.traits = traits
        self.bad_names = 0
        self.files: dict[str, merge.File] = {}
        for path, f in (files or {}).items():
            self.files[self._spelled(path)] = f
        self.trashed: list[tuple[str, merge.File]] = []
        self.root_id: str | None = library
        self.claim = True
        self.size, self.free = 2000 * GB, 1000 * GB
        self.batch: dict[str, object] | None = None
        self.fail: dict[tuple[str, str], OSError] = {}
        self.unfetched: set[str] = set()
        self.crash_at: int | None = None
        self.ops = 0
        self.refused = 0
        self.order: list[tuple[str, str]] = []  # each operation, as made
        # the transfer's (#179, S6), with `transfer` set: the waiting files, the whole hashes made
        # here, each file's modification time, whether a file's waiting bytes are fetched and
        # checked (the copy's `Transfers.ready`), and the files placed unchecked (never)
        self.transfer = False
        self.waits: dict[str, bytearray] = {}
        self.local: set[str] = set()
        self.mtime: dict[str, int] = {}
        self.now_ms: Callable[[], int] = lambda: 0
        self.ready: Callable[[str, str], bool] = lambda path, sha: False
        self.unchecked: list[str] = []
        self.emptied = False  # its trash emptied: it restores and serves nothing from there
        self.away_links: set[str] = set()  # linked folders not reached
        self.case_direct = True  # a rename of case only made in one rename

    def _op(self, kind: str, path: str) -> None:
        if self.crash_at is not None and self.ops >= self.crash_at:
            raise Crash(f"crashed before {kind} {path}")
        if (kind, path) in self.fail:
            raise self.fail[kind, path]
        self.ops += 1
        self.order.append((kind, path))

    def _free(self, path: str, but: str | None = None) -> None:
        t = self.traits
        if t is not None and (names.problem(path) is not None or t.refuses(path) is not None):
            self.bad_names += 1
            raise OSError(errno.EINVAL, "a name this filesystem refuses", path)
        if t is None:
            taken = any(merge.name_key(q) == merge.name_key(path) for q in self.files if q != but)
        else:
            taken = any(t.held(q) == t.held(path) for q in self.files if q != but)
        if taken:
            self.refused += 1
            raise FileExistsError(errno.EEXIST, "a file is there", path)

    def _at(self, path: str) -> str:
        """The name the disk holds `path`'s file under (`path` itself when it holds none)."""
        t = self.traits
        if t is None or path in self.files:
            return path
        return next((q for q in self.files if t.held(q) == t.held(path)), path)

    def _spelled(self, path: str) -> str:
        """`path` as this disk names a new file there: each folder as the disk already spells it
        (a folder that sets case aside keeps the first spelling), in the form the disk keeps."""
        t = self.traits
        if t is None:
            return path
        parts = path.split("/")
        folders = {t.held(f): f for q in self.files for f in _folders_of(q)}
        out: list[str] = []
        for part in parts[:-1]:
            at = "/".join([*out, part])
            out = folders.get(t.held(at), at).split("/")
        return t.stored("/".join([*out, parts[-1]]))

    def library(self) -> str | None:
        return self.root_id

    def claimed(self) -> bool:
        return self.claim

    def space(self) -> tuple[int, int]:
        return self.size, self.free

    def look(self, path: str) -> record.Row | None:
        f = self.files.get(self._at(path))
        return None if f is None else apply.row_of(path, f)

    def matches(self, path: str, row: record.Row) -> bool:
        found = self.look(path)
        return found is not None and found.same_as(row)

    def named(self, path: str) -> list[str]:
        return sorted(q for q in self.files if merge.name_key(q) == merge.name_key(path))

    def same(self, path: str, other: str) -> bool:
        """With `traits`, two names of one file there (case or Unicode form set aside)."""
        return path == other or (self.traits is not None and self._at(path) == self._at(other))

    def away(self, path: str) -> str | None:
        return next((f for f in sorted(self.away_links) if path.startswith(f + "/")), None)

    def fetched(self, step: apply.Step) -> bool:
        if step.dest in self.unfetched:
            return False
        if not self.transfer:
            return True
        assert step.file is not None
        return step.file.sha256 in self.local or self.ready(step.dest, step.file.sha256)

    def _take(self, step: apply.Step) -> str:
        """A place's or a rewrite's bytes: this copy's own, or its waiting file, checked (a song's
        by its audio, any other file's by its whole hash); the whole hash of what it puts."""
        assert step.file is not None
        if not self.transfer:
            return step.file.sha256
        data = self.waits.pop(step.dest, None)
        self.mtime[step.dest] = self.now_ms()
        if step.file.sha256 in self.local:
            return step.file.sha256
        whole, audio = hashes_of(bytes(data or b""))
        song = step.file.hash is not None
        if data is None or (audio != step.file.hash if song else whole != step.file.sha256):
            self.unchecked.append(step.dest)
        return whole

    def save_batch(self, doc: object) -> bool:
        self._op("batch", "")
        self.batch = json.loads(json.dumps(doc))  # as written and read back
        return True

    def drop_batch(self) -> None:
        self.batch = None

    def trash(self, path: str) -> None:
        self._op("trash", path)
        at = self._at(path)
        if at not in self.files:
            raise FileNotFoundError(errno.ENOENT, "not there", path)
        self.trashed.append((at, self.files.pop(at)))

    def move(self, path: str, to: str) -> None:
        self._op("move", path)
        at = self._at(path)
        self._free(to, but=at)
        new = self._spelled(to)  # into its folder as the disk spells it, the file itself there
        f = self.files.pop(at)
        self.files[new] = f
        if at in self.mtime:
            self.mtime[new] = self.mtime.pop(at)

    def place(self, step: apply.Step) -> None:
        self._op("place", step.path)
        self._free(step.path)
        assert step.file is not None
        whole = self._take(step)  # a song's fields written into it after: its whole hash anew
        self.files[self._spelled(step.path)] = self._tagged(
            dataclasses.replace(step.file, sha256=whole)
        )
        self.free -= step.file.size

    def rewrite(self, step: apply.Step) -> None:
        self._op("outside", step.path)
        assert step.file is not None
        whole = self._take(step)
        at = self._at(step.path)
        f = self.files[at]
        self.files[at] = self._tagged(
            dataclasses.replace(f, sha256=whole, nonsound=step.file.nonsound)
        )

    def _folders(self) -> dict[str, str]:
        """Each folder the disk holds, by the name it holds it under (`held`)."""
        assert self.traits is not None
        return {self.traits.held(f): f for q in self.files for f in _folders_of(q)}

    def _renamed(self, at: str, to: str) -> None:
        if any(q == to or q.startswith(to + "/") for q in self.files):
            self.refused += 1
            raise FileExistsError(errno.EEXIST, "a folder is there", to)
        for q in [q for q in self.files if q.startswith(at + "/")]:
            new = to + q[len(at) :]
            self.files[new] = self.files.pop(q)
            if q in self.mtime:
                self.mtime[new] = self.mtime.pop(q)

    def respell(self, path: str, to: str) -> bool:
        t = self.traits
        if t is None or t.case:
            return False  # two spellings, two folders
        at = self._folders().get(t.held(path))
        if at is None:
            return False
        parent, _, old = at.rpartition("/")
        name = t.stored(to.rpartition("/")[2])
        new = f"{parent}/{name}" if parent else name
        if at == new:
            return True
        self._op("folder", path)
        if not self.case_direct:
            half = apply.CASE_HALF.format(old)
            half = f"{parent}/{half}" if parent else half
            if t.held(half) in self._folders():
                self.refused += 1
                raise FileExistsError(errno.EEXIST, "a folder is there", half)
            self._renamed(at, half)
            self._op("folder", half)
            at = half
        self._renamed(at, new)
        return True

    def spelling(self, path: str) -> str | None:
        """`path` as this disk holds it (a file's, or a folder's), None when nothing is there."""
        t = self.traits
        if t is None:
            there = path in self.files or any(q.startswith(path + "/") for q in self.files)
            return path if there else None
        at = self._at(path)
        return at if at in self.files else self._folders().get(t.held(path))

    def mend(self, path: str, to: str) -> str | None:
        t = self.traits
        if t is None or t.case:
            return None
        folders = self._folders()
        up, _, old = path.rpartition("/")
        parent = folders.get(t.held(up), up) if up else ""
        half = apply.CASE_HALF.format(old)
        half = f"{parent}/{half}" if parent else half
        name = t.stored(to.rpartition("/")[2])
        new = f"{parent}/{name}" if parent else name
        if half in folders.values() and t.held(new) not in folders:
            self._renamed(half, new)
        now = self._folders().get(t.held(new))  # as the disk spells it now: by hand, maybe
        if now is None:
            return None
        return f"{up}/{now.rpartition('/')[2]}" if up else now

    def write_tags(self, path: str, fields: dict[str, object]) -> None:
        self._op("tags", path)
        at = self._at(path)
        self.files[at] = self._tagged(dataclasses.replace(self.files[at], fields=dict(fields)))
        if self.transfer:
            self.mtime[path] = self.now_ms()

    def _tagged(self, f: merge.File) -> merge.File:
        """With the transfer, a song's whole hash as its fields written into it make it: a tag
        written changes a file's bytes, so no copy holds the whole hash it was logged with."""
        if not self.transfer or f.hash is None or not f.fields:
            return f
        return dataclasses.replace(f, sha256=digest(f"{f.hash} {merge.canonical(dict(f.fields))}"))


def case_blind(folder: str | os.PathLike[str]) -> bool:
    """Whether the disk `folder` is on sets case aside (APFS and NTFS as most hold them, exFAT):
    a file made there found under its name in another case. The real-disk tests (`realdisk`) of
    what only such a disk shows run for real where it does (CI's macOS runner) and are skipped
    elsewhere."""
    probe = os.path.join(folder, ".Case-Probe")
    with open(probe, "w"):
        pass
    try:
        return os.path.exists(os.path.join(folder, ".case-probe"))
    finally:
        os.remove(probe)


def forms_one(folder: str | os.PathLike[str]) -> bool:
    """Whether the disk `folder` is on opens a name in NFC and in NFD as one file (APFS, HFS+)."""
    probe = os.path.join(folder, ".form-probe-\u00e9")
    with open(probe, "w"):
        pass
    try:
        return os.path.exists(os.path.join(folder, ".form-probe-e\u0301"))
    finally:
        os.remove(probe)


def _folders_of(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


class FakeFiles:
    """A copy's waiting files on its FakeDisk (`transfer.Files`): its whole hash is the want's when
    its bytes are the want's file's (`bytes_of`), and the splice writes the bytes outside the
    sender's audio around the disk's own file's audio."""

    def __init__(self, disk: FakeDisk) -> None:
        self.disk = disk
        self.blobs: dict[str, bytearray] = {}

    def _of(self, w: transfer.Want) -> dict[str, bytearray]:
        return self.blobs if w.kind == transfer.PICTURE else self.disk.waits

    def _name(self, w: transfer.Want) -> str:
        return w.sha256 if w.kind == transfer.PICTURE else w.path

    def held(self, w: transfer.Want) -> int | None:
        data = self._of(w).get(self._name(w))
        return None if data is None else len(data)

    def write(self, w: transfer.Want, at: int, chunk: bytes) -> bool:
        data = self._of(w).setdefault(self._name(w), bytearray())
        if len(data) < at:
            return False
        data[at : at + len(chunk)] = chunk
        return True

    def check(self, w: transfer.Want) -> str | None:
        data = self._of(w).get(self._name(w))
        return None if data is None else hashes_of(bytes(data))[0]

    def audio(self, w: transfer.Want) -> str | None:
        data = self._of(w).get(self._name(w))
        return None if data is None else hashes_of(bytes(data))[1]

    def splice(self, w: transfer.Want, start: int, end: int, size: int) -> bool:
        own = self.disk.files.get(w.path)
        if own is None:
            return False
        o_start, o_end = layout(own.size)
        if o_end - o_start != end - start:
            return False
        data = self.disk.waits[w.path]
        audio = file_bytes(own)[o_start:o_end]
        self.disk.waits[w.path] = bytearray(data[:start] + audio + data[start:])
        return True

    def restore(self, w: transfer.Want) -> bool:
        """A file of the want's hash from this copy's own trash (where it put it: its list)."""
        if self.disk.emptied:
            return False
        for _, f in self.disk.trashed:
            if (f.hash == w.hash) if w.song else (f.hash is None and f.sha256 == w.sha256):
                self.disk.waits[w.path] = bytearray(file_bytes(f))
                return True
        return False

    def drop(self, w: transfer.Want) -> None:
        self._of(w).pop(self._name(w), None)

    def done(self, w: transfer.Want) -> None:
        pass

    def listing(self) -> list[tuple[bool, str]]:
        return sorted([(False, p) for p in self.disk.waits] + [(True, s) for s in self.blobs])

    def space(self) -> tuple[int, int]:
        return self.disk.size, self.disk.free


class FakeSource:
    """A copy's files on its FakeDisk as the transfer offers them (`transfer.Source`)."""

    def __init__(self, disk: FakeDisk) -> None:
        self.disk = disk

    def find(self, ask: transfer.Ask) -> transfer.Held | None:
        files = self.disk.files
        if ask.hash:  # a song: any file of its audio
            paths = sorted(p for p, f in files.items() if f.hash == ask.hash)
        else:
            paths = sorted(p for p, f in files.items() if f.hash is None and f.sha256 == ask.sha256)
        paths.sort(key=lambda p: p != ask.path)
        for p in paths:
            f = files[p]
            start, end = layout(f.size)
            return transfer.Held(p, f.size, f.sha256, self.disk.mtime.get(p, 0), start, end)
        for i, (_, f) in enumerate([] if self.disk.emptied else self.disk.trashed):
            if (f.hash == ask.hash) if ask.hash else (f.hash is None and f.sha256 == ask.sha256):
                start, end = layout(f.size)  # its trash serves it, by its hash alone
                return transfer.Held(f"{i}", f.size, f.sha256, 0, start, end, trash=True)
        return None

    def _file(self, held: transfer.Held) -> merge.File | None:
        if held.trash:
            return self.disk.trashed[int(held.where)][1]
        return self.disk.files.get(held.where)

    def look(self, held: transfer.Held) -> tuple[int, int] | None:
        f = self._file(held)
        return (
            None if f is None else (f.size, 0 if held.trash else self.disk.mtime.get(held.where, 0))
        )

    def read(self, held: transfer.Held, at: int, n: int) -> bytes | None:
        f = self._file(held)
        return None if f is None else file_bytes(f)[at : at + n]


def computer_id(n: int) -> str:
    return f"{n:08x}-0000-4000-8000-{n:012x}"


def log_id(n: int) -> str:
    """Copy `n`'s folder's log identity."""
    return f"{n:08x}-1111-4000-8000-{n:012x}"


class MemoryKeeper:
    """A copy's log files in memory (`log.Keeper`): each entry's bytes, and the waiting files of
    entries past a message. `fail` names what fails: "keep", "read", "write"."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, int], bytes] = {}
        self.waits: dict[tuple[str, int, str], bytearray] = {}
        self.fail: set[str] = set()
        self.marks: dict[str, logs.Marks] = {}

    def save_marks(self, chain: logs.Chain) -> bool:
        if "marks" in self.fail:
            return False
        self.marks[chain.identity] = logs.Marks.of(chain)
        return True

    def drop(self, chain: logs.Chain) -> bool:
        """`store.LogFiles.drop`: the marks saved, then the entries at or below the base gone;
        "crash marks" in `fail` stops it before the marks, "drop" between the two (crashes)."""
        if "crash marks" in self.fail:
            raise Crash("before the marks")
        if not self.save_marks(chain):
            return False
        if "drop" in self.fail:
            raise Crash("between the marks and the files")
        for k in [k for k in self.entries if k[0] == chain.identity and k[1] <= chain.base]:
            del self.entries[k]
        return True

    def keep(self, entry: logs.Entry) -> bool:
        if "keep" in self.fail:
            return False
        self.entries[entry.log, entry.n] = entry.data
        return True

    def size(self, identity: str, n: int) -> int | None:
        data = self.entries.get((identity, n))
        return None if data is None else len(data)

    def read(self, identity: str, n: int, at: int = 0, size: int | None = None) -> bytes | None:
        data = self.entries.get((identity, n))
        if data is None or "read" in self.fail:
            return None
        return data[at:] if size is None else data[at : at + size]

    def waiting(self) -> list[wire.Waiting]:
        return [wire.Waiting(k[0], k[1], k[2], len(v)) for k, v in sorted(self.waits.items())]

    def write_waiting(self, identity: str, n: int, fp: str, at: int, chunk: bytes) -> bool:
        held = self.waits.setdefault((identity, n, fp), bytearray())
        if len(held) < at or "write" in self.fail:
            return False
        held[at : at + len(chunk)] = chunk
        return True

    def finish_waiting(self, identity: str, n: int, fp: str) -> bytes | None:
        held = self.waits.get((identity, n, fp))
        return None if held is None else bytes(held)

    def drop_waiting(self, identity: str, n: int, fp: str) -> None:
        self.waits.pop((identity, n, fp), None)


def _type(frame: bytes) -> str:
    """A frame's message type ("" for a data frame)."""
    first = wire.read_all(frame)[0]
    return first.get("type", "") if isinstance(first, dict) else ""


class Clock:
    """A copy's clock: the simulation's time, its wall clock set off by `skew_ms`."""

    def __init__(self, sim: Sim, skew_ms: int):
        self.sim, self.skew_ms = sim, skew_ms

    def now(self) -> datetime:
        return T0 + timedelta(milliseconds=self.sim.now + self.skew_ms)

    def monotonic(self) -> float:
        return self.sim.now / 1000

    def ms(self) -> int:
        return round(self.now().timestamp() * 1000)


@dataclass
class Copy:
    """One computer's copy: its id, key, name, records and clock."""

    n: int
    key: keys.Key
    clock: Clock
    name: str
    records: cluster.Records | None = None
    rekeys: int = 0
    delivered: set[str] = field(default_factory=set)  # the removals it made, delivered
    aside: tuple[cluster.Aside, ...] = ()  # clusters it left, kept for the removals it made
    log: logs.Log = field(default_factory=lambda: logs.Log(""))
    keeper: MemoryKeeper = field(default_factory=MemoryKeeper)
    events: list[tuple[int, object]] = field(default_factory=list)  # the log's, by the other copy
    folder: merge.Library = field(default_factory=merge.Library)  # once `Sim.start` gave it
    trash: list[merge.File] = field(default_factory=list)
    lost: list[merge.File] = field(default_factory=list)  # gone from the folder, not by a rule
    impossible: list[tuple[str, merge.File]] = field(
        default_factory=list
    )  # one audio's whole hash on another's
    outcome: merge.Outcome | None = None
    parsed: dict[tuple[str, int], logs.Entry] = field(default_factory=dict)
    record: record.Record | None = None  # the song record, once `Sim.start` gave a library
    base: merge.Library | None = None  # its own base: what a snapshot filled it with
    disk: FakeDisk = field(default_factory=FakeDisk)  # its folder on its disk
    set_aside: asides.Aside = field(default_factory=asides.Aside)  # aside.json
    ran: list[apply.Ran] = field(default_factory=list)  # each batch's run, its restarts included
    held: tuple[apply.Hold, ...] = ()  # the many deletes its latest plan held
    retry: frozenset[tuple[str, str]] = frozenset()  # songs set aside its next batch tries again
    since: dict[str, int] = field(default_factory=dict)  # each log's position its snapshot holds
    transfers: transfer.Transfers | None = None  # with the sim's `transfer`: its fetches
    paused: bool = False  # Pause sync, kept across restarts
    wants: list[transfer.Want] = field(default_factory=list)  # what its latest batch waits for
    moved: list[object] = field(default_factory=list)  # the transfer's events, by the other copy
    filling: record.Snapshot | None = None  # a snapshot taken, its plan waiting on the entries
    fill_plan: record.Plan | None = None  # the plan once they came
    back_in: bool = False  # compared back in: what only it holds is listed on it alone
    apart: dict[str, merge.File] = field(default_factory=dict)  # held for the comparison, or
    # only here: its own files a fill found otherwise or alone, kept where they are and counted
    # with the sim's `traits` (#179, S7): its folder's filesystem, the rule its latest plan was by
    # and the names that plan found some copy can't make
    traits: names.Rule | None = None
    rule: names.Rule = names.STRICTEST
    unnamed: dict[str, str] = field(default_factory=dict)

    @property
    def computer(self) -> str:
        return computer_id(self.n)

    @property
    def fp(self) -> str:
        return keys.fingerprint(self.key.public)

    def view(self) -> cluster.Cluster | None:
        return None if self.records is None else self.records.work_out()

    @property
    def inside(self) -> bool:
        view = self.view()
        m = None if view is None else view.member(self.computer)
        return m is not None and m.fingerprint == self.fp


@dataclass
class Link:
    """A connection: the caller's and the listener's sessions, by copy."""

    caller: int
    listener: int
    sessions: dict[int, Session]
    last: dict[int, int] = field(default_factory=dict)  # each way's last delivery time (its order)
    open: bool = True
    bye: dict[int, int] = field(default_factory=dict)  # each side's bye, by its frame's number
    handed: dict[int, tuple[str, ...]] = field(default_factory=dict)  # the records each bye carried
    pairings: dict[int, pairing.Pairing] = field(default_factory=dict)  # a `pair` connection's
    kept: dict[int, set[int]] = field(default_factory=dict)  # each side's pairing records kept
    cut: str = ""  # a type of message the connection is cut before delivering
    exchanges: dict[int, logs.Exchange] = field(default_factory=dict)  # each side's, once ready
    tex: dict[int, transfer.Exchange] = field(default_factory=dict)  # the transfer's, once ready
    mux: dict[int, transfer.Mux] = field(default_factory=dict)  # each side's frames out
    ticks: dict[int, int] = field(default_factory=dict)  # each side's next tick, when one waits


@dataclass(frozen=True)
class Verdict:
    """The simulation's outcome, copy by copy: each one's members (None before it is paired), which
    hold themselves in, and for each pair that holds each other members (each the other's id with
    its key now) whether they agree."""

    views: dict[int, tuple[tuple[str, str, str], ...] | None]
    inside: frozenset[int]
    mutual: frozenset[tuple[int, int]]  # pairs inside that each hold the other a member
    untold: frozenset[tuple[int, int]]  # (r, m): r inside, m a member to r, m's records remove r
    stranded: frozenset[int]  # inside its own view, a member to none of the copies it holds in

    @property
    def agreed(self) -> bool:
        return all(self.views[a] == self.views[b] for a, b in self.mutual)


@dataclass(frozen=True)
class Gaps:
    """What `Sim.gaps` found: none of it, once every removal is delivered (A8.9)."""

    stranded: frozenset[int]
    unheard: tuple[tuple[int, int], ...]  # (remover, removed)
    unhanded: tuple[int, ...]  # copies whose self-removal no other holds
    untold: tuple[tuple[int, int], ...]  # copies that removed each other, a notice missing

    def __bool__(self) -> bool:
        return bool(self.stranded or self.unheard or self.unhanded or self.untold)


def members_of(view: cluster.Cluster | None) -> tuple[tuple[str, str, str], ...] | None:
    return (
        None if view is None else tuple((m.computer, m.fingerprint, m.name) for m in view.members)
    )


class Sim:
    """N copies and the network between them, driven by one seed."""

    def __init__(
        self,
        n: int,
        seed: int = 0,
        *,
        delay_ms: tuple[int, int] = (1, 40),
        drop: float = 0.0,
        duplicate: float = 0.0,
        skew_ms: int = 299_000,
        crash: float = 0.0,
        transfer: bool = False,
        part: int = 3,
        span: int = 7,
        limit: int | None = None,
        traits: list[names.Rule] | None = None,
        through: bool = True,
    ):
        self.rng = random.Random(seed)
        self.now = 0
        self.delay_ms, self.drop, self.duplicate = delay_ms, drop, duplicate
        self.copies = [
            Copy(
                i,
                keys.key_from_seed(self.rng.randbytes(32)),
                Clock(self, self.rng.randint(-skew_ms, skew_ms)),
                NAMES[i % len(NAMES)],
            )
            for i in range(n)
        ]
        for c in self.copies:
            c.log = logs.Log(log_id(c.n))
            c.traits = traits[c.n % len(traits)] if traits else None
        self.links: list[Link] = []
        self.cut_off: set[int] = set()
        self.queue: list[tuple[int, int, int, Link, int, bytes]] = []  # at, seq, ...
        self.seq = 0
        self.log: list[str] = []
        self.made: list[tuple[int, cluster.Removal, int]] = []  # who removed what, of whom
        self.last: tuple[pairing.Pairing, pairing.Pairing] | None = None  # pair_live's last two
        self.base: merge.Library | None = None  # the library every copy's folder starts from
        self.wholes: dict[str, str | None] = {}  # each whole hash made, to its audio hash
        self.crash = crash  # how likely a batch is to crash at a step of the seed's choosing
        self.crashes = 0
        self.scanning: set[int] = set()
        # a copy's own changes saved as MusiKata saves: written, then logged through the journal
        # (#179, S8); off, logged alone and written as any entry lands (#179 S2's model)
        self.through, self.saves = through, 0
        self.transfer, self.part, self.span, self.limit = transfer, part, span, limit
        self.restarts = 0
        if transfer:
            for c in self.copies:
                self._transfers(c)

    # ----- what copies do

    def found(self, i: int) -> None:
        c = self.copies[i]
        founding = cluster.found(c.key, LIBRARY, c.computer, c.name, c.clock.ms())
        c.records = cluster.Records.start(founding)
        self.log.append(f"{i} founds")

    def pair(self, i: int, j: int) -> bool:
        """`i` introduces `j`, and `j` takes `i`'s records and signs its name, as pairing ends
        (A8.8). Two copies of one cluster pass each other their records first (A8.8's "paired
        already"); a copy those records remove or replace makes a new key before it is introduced
        (A8.9), and a member's id with another key is paired again in place, its old key removed.
        False when `i` isn't in, or `j` is."""
        a, b = self.copies[i], self.copies[j]
        if i == j or not a.inside or a.records is None:
            return False
        if b.records is not None and b.records.cluster == a.records.cluster:
            a.records = b.records = a.records.merge(b.records)
            self._held(i)
            self._held(j)
            if b.inside:
                return False
            view = a.records.work_out()
            if b.fp in view.removed or b.fp in view.replaced:
                self.rekey(j)
        held = a.records.work_out().member(b.computer)
        if held is not None and held.fingerprint != b.fp:  # paired again in place (R20.12)
            made = a.records.rekeyed(a.key, b.computer, b.key.public, b.name, a.clock.ms())
            self.made.append((i, made[1], j))
            self.log.append(f"{i} re-keys {j}")
        else:
            made = (
                cluster.introduce(
                    a.key, a.records.cluster, b.computer, b.key.public, b.name, a.clock.ms()
                ),
            )
        a.records = a.records.add(made).records
        b.records = a.records.add(
            [cluster.rename(b.key, a.records.cluster, b.name, b.clock.ms())]
        ).records
        a.records = b.records
        self._held(i)
        self._held(j)
        self.log.append(f"{i} pairs {j}")
        return True

    def pair_live(
        self, i: int, j: int, *, empty: bool = True, library: str | None = None, cut: str = ""
    ) -> bool:
        """`j` pairs with `i` over the network: `j` calls with `pair`, both press Pair once the
        words show (A8.8). `j`'s folder is empty, or holds `library` (this library's by default):
        its facts say the cluster it is paired in, or the one whose records it holds but is out
        of (a key replaced or removed: paired again in place). The introducer keeps its records
        as soon as it signs them, before they reach the other; the newcomer once it holds its
        introduction; a side handed a removal of its own key keeps it. True when both ended
        paired; a connection cut on the way leaves `j` as it was (`cut`: cut as the first message
        of that type is about to be delivered). `last` is the two pairings."""
        a, b = self.copies[i], self.copies[j]
        if i == j or i in self.cut_off or j in self.cut_off:
            return False
        (a_in, a_alone), (b_in, b_alone) = self._paired_in(a), self._paired_in(b)
        mine = pairing.Facts(
            a.computer, LIBRARY, a_in, False, 100 * GB, 2000 * GB, 1000 * GB, alone=a_alone
        )
        former = b.records.cluster if b.records is not None and b_in is None else None
        held = library or (LIBRARY if b.records is not None or not empty else computer_id(1000 + j))
        size = 0 if empty else 50 * GB
        theirs = pairing.Facts(
            b.computer, held, b_in, empty, size, 2000 * GB, 1000 * GB, former, alone=b_alone
        )
        pa = pairing.Pairing(
            Me(a.computer, a.name, a.key), a.clock, lambda: mine,
            lambda: a.records if a_in else None, random=self.rng.randbytes,
        )  # fmt: skip
        pb = pairing.Pairing(
            Me(b.computer, b.name, b.key), b.clock, lambda: theirs, lambda: b.records,
            random=self.rng.randbytes,
        )  # fmt: skip
        caller = Session(
            Role.CALLER, Me(b.computer, b.name, b.key), session.Cluster(), b.clock,
            why=session.PAIR, other_key=a.key.public, pairing=pb,
        )  # fmt: skip
        listener = Session(
            Role.LISTENER, Me(a.computer, a.name, a.key), session.Cluster(), a.clock,
            nonce=self.rng.randbytes(32), pairing=pa,
        )  # fmt: skip
        link = Link(j, i, {j: caller, i: listener}, pairings={j: pb, i: pa}, cut=cut)
        self.links.append(link)
        self._step(link, i, listener.start())
        self._step(link, j, caller.start())
        self.run()
        if link.open:  # pragma: no cover - a pairing always ends: paired, or its connection cut
            self._end(link)
        done = pa.stage is pb.stage is pairing.Stage.PAIRED
        self.last = (pa, pb)
        self.log.append(f"{j} pairs with {i} live: {pa.ended}, {pb.ended}")
        return done

    @staticmethod
    def _paired_in(c: Copy) -> tuple[str | None, bool]:
        """The cluster a copy's facts say (the one its own key is in, alone or not: a copy left
        alone keeps it, A8.8), and whether it is alone in it."""
        view = c.view()
        if view is None or not c.inside:
            return None, False
        return view.cluster, len(view.members) == 1

    def _pairing_step(self, link: Link, side: int) -> None:
        """A `pair` connection's side: Pair pressed once the words show (they match: no one is in
        the middle here); the records its pairing has to keep kept at once, in the step that
        made them (the introducer's before they are delivered to the other, A8.8 step 6), and a
        removal of its own key the other's bye handed it."""
        p = link.pairings[side]
        if p.stage is pairing.Stage.WORDS and not p.pressed:
            p.pair()
            self._step(link, side, link.sessions[side].tick())
        if p.stage is pairing.Stage.ASKING:  # two libraries: Combine pressed (R20.22)
            p.combine()
            self._step(link, side, link.sessions[side].tick())
        for records in (p.records, p.learned):
            if records is not None and id(records) not in link.kept.setdefault(side, set()):
                link.kept[side].add(id(records))
                self._keep(side, records)
        if p.aside is not None and id(p.aside) not in link.kept[side]:  # a cluster it left
            link.kept[side].add(id(p.aside))
            c = self.copies[side]
            c.aside = cluster.keep_aside(c.aside, p.aside, c.computer, c.delivered)

    def _keep(self, i: int, records: cluster.Records) -> None:
        c = self.copies[i]
        same = c.records is not None and c.records.cluster == records.cluster
        c.records = c.records.merge(records) if same and c.records else records
        self._held(i)

    def rekey(self, j: int) -> None:
        c = self.copies[j]
        c.rekeys += 1
        c.key = keys.key_from_seed(self.rng.randbytes(32))
        for link in self._links_of(j):
            self._end(link)
        self.log.append(f"{j} makes a new key")

    def remove(self, i: int, j: int) -> bool:
        """`i` unpairs `j` (its key as `i` holds it); False when `i` isn't in or lacks `j`."""
        a = self.copies[i]
        if i == j or not a.inside or a.records is None:
            return False
        held = a.records.work_out().member(self.copies[j].computer)
        if held is None:
            return False
        removal = a.records.removal(a.key, held.fingerprint, a.clock.ms())
        a.records = a.records.add([removal]).records
        self.made.append((i, removal, j))
        self._held(i)
        self.log.append(f"{i} removes {j}")
        return True

    def leave(self, i: int) -> bool:
        """Unpair this computer on `i`: a removal of its own key, handed to the others."""
        a = self.copies[i]
        if not a.inside or a.records is None:
            return False
        removal = a.records.removal(a.key, a.fp, a.clock.ms())
        a.records = a.records.add([removal]).records
        self.made.append((i, removal, i))
        self._held(i)
        self.log.append(f"{i} leaves")
        return True

    def rename(self, i: int, name: str) -> bool:
        a = self.copies[i]
        if not a.inside or a.records is None:
            return False
        a.name = name
        a.records = a.records.add(
            [cluster.rename(a.key, a.records.cluster, name, a.clock.ms())]
        ).records
        self._held(i)
        self.log.append(f"{i} renames {name}")
        return True

    # ----- the log

    def write(self, i: int, kind: str = logs.TAGS, *, big: int = 0, **fields: object) -> logs.Entry:
        """Copy `i` logs a change in its own log (whatever its sync state: R20.13), `big` bytes of
        padding in its changes; it is stored, applied, and passed on to its open connections."""
        c = self.copies[i]
        changes = [{"path": f"song {c.log.highest(c.log.own) + 1}.flac", "pad": "x" * big}]
        name = {"name": c.name} if kind in logs.PLACING else {}
        entry = c.log.make(c.computer, c.clock.ms(), kind, "a change", changes, **name, **fields)
        return self._made(i, entry)

    def _made(self, i: int, entry: logs.Entry) -> logs.Entry:
        c = self.copies[i]
        assert c.keeper.keep(entry)
        c.log.add(entry, c.clock.ms())
        c.log.mark_applied(entry.log, entry.n)
        return self._logged(i, entry)

    def _logged(self, i: int, entry: logs.Entry) -> logs.Entry:
        """An entry copy `i` made, kept and applied: landed (a scan's once all are logged) and
        passed on."""
        for x in entry.obj["changes"]:  # each whole hash the entry names, with its audio
            new = x.get("new", x) if entry.kind == logs.REPLACE else x
            if entry.kind in (logs.FILE, logs.REPLACE, logs.OUTSIDE) and "sha256" in new:
                self.wholes.setdefault(new["sha256"], new.get("hash"))
        self.log.append(f"{i} writes {entry.n} ({entry.kind})")
        if i not in self.scanning:  # a scan's entries land together, once all are logged
            self._land(i)
        self._log_grew(i)
        return entry

    def _apply(self, i: int) -> None:
        """What copy `i` can apply, applied: with folders, each entry once every entry it had
        seen is (`merge.ready`), and its folder landed again."""
        c = self.copies[i]
        if self.base is None:
            for identity in list(c.log.chains):
                ready = c.log.applicable(identity)
                if ready:
                    c.log.mark_applied(identity, ready[-1])
            return
        held = [self._entry(i, k, n) for k in c.log.chains for n in c.log.applicable(k)]
        held = journal.complete(held)  # a save in parts lands as one (A8.10)
        floor = {k: chain.base for k, chain in c.log.chains.items()}
        for identity, n in merge.ready(c.log.applied, held, floor).items():
            c.log.mark_applied(identity, n)
        self._land(i)

    def _entry(self, i: int, identity: str, n: int) -> logs.Entry:
        c = self.copies[i]
        e = c.parsed.get((identity, n))
        if e is None:
            e = c.parsed[identity, n] = logs.read(c.keeper.entries[identity, n])
        return e

    # ----- the folders

    def start(self, base: merge.Library, empty: tuple[int, ...] = ()) -> None:
        """Every copy's folder begins as `base` (what pairing and a first fill leave), but those
        in `empty`, newcomers whose folders are empty until they `fill`."""
        base = merge.Library(
            {p: _printed(f) for p, f in base.files.items()}, base.values
        )  # every song's fingerprint worked out, as the scan's backfill does (A8.12)
        self.base = base
        self.wholes |= {f.sha256: f.hash for f in base.files.values()}
        for c in self.copies:
            mine = merge.Library() if c.n in empty else base
            c.folder, c.trash, c.lost, c.outcome = mine, [], [], None
            c.disk, c.set_aside = FakeDisk(dict(mine.files), traits=c.traits), asides.Aside()
            if self.transfer:
                self._transfers(c)
            c.record = record.start(LIBRARY, c.log.own, c.computer, [r for _, r in rows_of(mine)])
            c.base, c.since = (mine if c.n in empty else None), {}

    def applied(self, i: int) -> list[logs.Entry]:
        """The entries copy `i` has applied."""
        c = self.copies[i]
        out = []
        for identity, chain in c.log.chains.items():
            first = max(chain.base, c.since.get(identity, 0)) + 1  # a snapshot holds those before
            for n in range(first, min(c.log.applied.get(identity, 0), chain.highest) + 1):
                out.append(self._entry(i, identity, n))
        return out

    def ahead(self, i: int) -> set[tuple[str, int]]:
        c = self.copies[i]
        return {(k, n) for k, chain in c.log.chains.items() for n in chain.ahead}

    def _land(self, i: int) -> None:
        """Copy `i`'s folder made what the entries it has applied land, through the plan and its
        steps (crashing and starting again as `crash` says): a file gone from its disk only into
        its trash, by a rule the merge says (else counted lost), one back from it taken out."""
        if self.base is None:
            return
        c = self.copies[i]
        out = merge.land(c.base or self.base, self.applied(i), self.ahead(i))
        if c.filling is not None and not self._planned(i, out):
            return  # its folder waits for the entries its snapshot's sender kept
        before = sorted(c.disk.files.items())
        trashed = len(c.disk.trashed)
        self._make(i, out)
        again = self._want(i)
        after = list(c.disk.files.items())
        binned = list(c.disk.trashed[trashed:])
        for path, f in before:  # each file found again, once: on its disk or in its trash
            if _found(path, f, after, binned) is None:
                c.lost.append(f)
        ruled = [(t.path, t) for t in out.trashed]
        for path, f in c.disk.trashed[trashed:]:  # and in its trash only by a rule
            if _found(path, f, [], ruled) is None:
                c.lost.append(f)
            c.trash.append(f)
        now = {f.origin for f in out.library.files.values()}
        c.trash = [f for f in c.trash if f.origin not in now]
        for path, f in out.library.files.items():  # a whole hash is one audio's: no file made up
            if self.wholes.get(f.sha256, f.hash) != f.hash:
                c.impossible.append((path, f))
        c.folder, c.outcome = (
            merge.Library(dict(sorted(c.disk.files.items())), out.library.values),
            out,
        )
        if again:  # waiting files found whole: placed now
            self._land(i)

    def _make(self, i: int, out: merge.Outcome, restarts: int = 8) -> None:
        """What `out` lands made of copy `i`'s disk (A8.13): planned from its record, run, the
        record and aside.json saved, batch.json removed; crashing at a step of the seed's choosing
        when `crash` says, then starting again from its files."""
        c = self.copies[i]
        assert c.record is not None
        applied = self.applied(i)
        settled = apply.settled(applied)
        away = listings.away(listings.missing(applied, (), out.names), c.computer)
        if c.traits is not None:  # the cluster's strictest rule, by every member's `allow`
            view = c.view()
            members = {m.computer for m in view.members} if view is not None else {
                x.computer for x in self.copies
            }  # fmt: skip
            c.rule = names.rule_of(applied, members, own=c.traits)
        for _ in range(restarts):
            p = apply.plan(c.record.rows, out, aside=c.set_aside, retry=c.retry, settled=settled,
                           away=away, mine=c.computer, rule=c.rule)  # fmt: skip
            c.held, c.unnamed = p.held, dict(p.unnamed)
            crash = self.crash and p.steps and self.rng.random() < self.crash
            c.disk.ops, c.disk.crash_at = (
                0,
                (self.rng.randint(0, len(p.steps) + 1) if crash else None),
            )
            try:
                ran = apply.run(p, c.disk, c.record.rows, c.set_aside, library=LIBRARY,
                                computer=c.computer, now=c.clock.ms())  # fmt: skip
                c.ran.append(ran)
                c.record = c.record.after(c.log, ran.rows)
                if ran.stopped is None:  # the record kept, never read back from the disk: what
                    one = c.disk.traits.held if c.disk.traits is not None else (lambda q: q)
                    assert {one(q) for q in c.record.rows} == {one(q) for q in c.disk.files}, (
                        "the record isn't the disk"  # by its traits, each name as it holds it
                    )
                c.set_aside = ran.aside.moot(p.songs)
                if c.disk.crash_at == len(p.steps) + 1:
                    raise Crash("between the record saved and batch.json removed")
                c.disk.drop_batch()
                c.retry = frozenset()
                if self.transfer:  # what the batch still waits for: fetched by the transfer
                    done = {id(s) for s in ran.done}
                    c.wants = transfer.wants_of(
                        [s for s in p.steps if id(s) not in done], have=c.disk.local
                    )
                return
            except Crash as e:
                self.crashes += 1
                self.log.append(f"{i} crashes: {e}")
                c.disk.crash_at = None
                if c.disk.batch is not None:  # the next start: batch.json read back
                    rows = apply.recover(apply.batch_of(c.disk.batch), c.record.rows, c.disk.look,
                                         respelled=c.disk.mend,
                                         spelling=c.disk.spelling)  # fmt: skip
                    one = c.disk.traits.held if c.disk.traits is not None else (lambda q: q)
                    assert {one(q) for q in rows} == {one(q) for q in c.disk.files}, (
                        "the recovered record isn't the disk"
                    )
                    c.record = dataclasses.replace(c.record, rows=rows)
                    c.disk.drop_batch()
        raise AssertionError(f"copy {i} crashed {restarts} times in a row")  # pragma: no cover

    def change(self, i: int, kind: str, changes: list[dict[str, object]]) -> logs.Entry:
        """Copy `i` makes a change of `kind` and lands it: as MusiKata saves (#179, S8), written
        to its disk first (`_save`), then logged through the journal, which brings its record up
        with it, so its next plan has nothing to make of it; a scan's (its disk changed already,
        its record taken from the difference) logged as found."""
        c = self.copies[i]
        if (self.through and self.base is not None and c.record is not None
                and i not in self.scanning and self._saveable(c, kind, changes)):  # fmt: skip
            return self._saved(i, kind, changes)
        name = {"name": c.name} if kind in logs.PLACING else {}
        entry = c.log.make(c.computer, c.clock.ms(), kind, f"a {kind}", changes, **name)
        return self._made(i, entry)

    def _saved(self, i: int, kind: str, changes: list[dict[str, object]]) -> logs.Entry:
        c = self.copies[i]
        assert c.record is not None
        self._save(c, kind, changes)
        j = journal.Journal(now_ms=c.clock.ms, name=lambda: c.name)
        j.attach(c.log, c.keeper, c.computer, record=c.record, look=c.disk.look)
        got = j.log([journal.Wrote(kind, x) for x in changes])
        assert got.entries and not got.stopped, got.stopped
        c.record = j.record
        (entry,) = got.entries
        self.saves += 1
        return self._logged(i, entry)

    @staticmethod
    def _saveable(c: Copy, kind: str, changes: list[dict[str, object]]) -> bool:
        """Whether MusiKata's own save could make the change on copy `c`'s disk: never a move or
        a new file onto a name a file holds (R12.4), nor a change to a file its disk doesn't hold
        yet. One it couldn't (the seed's two files at one path, a change to a file still being
        fetched) is logged as it came, as a change another way would be, and landed as any."""
        files = c.disk.files

        def taken(path: str, but: str | None = None) -> bool:
            return any(merge.name_key(q) == merge.name_key(path) for q in files if q != but)

        for x in changes:
            path = str(x.get("path", ""))
            if kind == logs.MOVE and (
                x["from"] not in files or taken(str(x["to"]), str(x["from"]))
            ):
                return False
            if kind == logs.FILE and taken(path):
                return False
            if kind in (logs.TAGS, logs.TRASH, logs.REPLACE, logs.OUTSIDE) and path not in files:
                return False
        return True

    def _save(self, c: Copy, kind: str, changes: list[dict[str, object]]) -> None:
        """What MusiKata's save writes of a change on copy `c`'s disk before it is logged: fields
        (a field cleared gone), a move, a trash (into its trash), a new file, replaced audio (the
        old file to its trash) and a change outside MusiKata's fields; a rating, a playlist's list
        and the values kept beside the files are no file of the folder."""
        files, at = c.disk.files, c.clock.ms()
        for x in changes:
            path = str(x.get("path", ""))
            if kind == logs.TAGS and path in files:
                fields = {**files[path].fields, **dict(x["fields"])}  # type: ignore[arg-type]
                files[path] = dataclasses.replace(
                    files[path], fields={k: v for k, v in fields.items() if v is not None}
                )
            elif kind == logs.MOVE and x["from"] in files:  # into a folder as the disk spells it
                to = c.disk._spelled(str(x["to"]))
                files[to] = files.pop(str(x["from"]))
            elif kind == logs.TRASH and path in files:
                gone = files.pop(path)
                c.disk.trashed.append((path, gone))
                c.trash.append(gone)
            elif kind == logs.FILE:
                files[c.disk._spelled(path)] = self._file(x, at)
            elif kind == logs.REPLACE and path in files:
                old = files.pop(path)
                c.disk.trashed.append((path, old))
                c.trash.append(old)
                files[path] = self._file(x["new"], at)  # type: ignore[arg-type]
            elif kind == logs.OUTSIDE and path in files:
                files[path] = dataclasses.replace(
                    files[path], sha256=str(x["sha256"]), nonsound=x.get("nonsound")
                )  # type: ignore[arg-type]

    @staticmethod
    def _file(x: dict[str, object], at: int) -> merge.File:
        fields = {k: v for k, v in dict(x.get("fields") or {}).items() if v is not None}  # type: ignore[call-overload]
        return merge.File(
            str(x["sha256"]),
            int(x["size"]),
            x.get("hash"),
            fields,  # type: ignore[arg-type,call-overload]
            x.get("nonsound"),
            at,
        )  # type: ignore[arg-type]

    def _song(self, i: int, path: str) -> dict[str, object]:
        f = self.copies[i].folder.files[path]
        return {"path": path, "hash": f.ident}

    def edit(self, i: int, path: str, **fields: object) -> logs.Entry:
        return self.change(i, logs.TAGS, [self._song(i, path) | {"fields": fields}])

    def rate(self, i: int, path: str, stars: int) -> logs.Entry:
        return self.change(i, logs.RATING, [self._song(i, path) | {"stars": stars}])

    def move(self, i: int, path: str, to: str) -> logs.Entry:
        song = self._song(i, path)
        return self.change(i, logs.MOVE, [{"from": path, "to": to, "hash": song["hash"]}])

    def organize(self, i: int, moves: dict[str, str]) -> list[logs.Entry]:
        """Copy `i` moves files as Organize does (R12), one save: written to its disk, then logged
        through the journal with the dismissals its moves carry along (`journal.followed`,
        decision 6 of Dec 12: each about a folder left with no song, restored there and dismissed
        where its songs went), the copy's own dismissals those its values hold."""
        c = self.copies[i]
        assert c.record is not None
        wrote = [journal.Wrote(logs.MOVE, {"from": p, "to": to, "hash": self._song(i, p)["hash"]})
                 for p, to in moves.items()]  # fmt: skip
        self._save(c, logs.MOVE, [dict(w.change) for w in wrote])

        def standing(key: str) -> bool:
            return c.folder.values.get((merge.DISMISSED, key)) is True

        wrote += journal.followed(wrote, c.record.rows, standing)
        j = journal.Journal(now_ms=c.clock.ms, name=lambda: c.name)
        j.attach(c.log, c.keeper, c.computer, record=c.record, look=c.disk.look)
        got = j.log(wrote)
        assert got.entries and not got.stopped, got.stopped
        c.record = j.record
        self.saves += 1
        return [self._logged(i, e) for e in got.entries]

    def trash(self, i: int, path: str) -> logs.Entry:
        return self.change(i, logs.TRASH, [self._song(i, path)])

    def add(
        self, i: int, path: str, content: str, *, other: bool = False, **fields: object
    ) -> logs.Entry:
        """Copy `i` adds a song whose audio is `content`; `other`, a file of that audio with
        other bytes (another rip's tags, a copy edited elsewhere)."""
        f = song_file(content, **fields)
        sha = digest(f"{content} other whole") if other else f.sha256
        self.copies[i].disk.local.add(sha)  # its own file: its bytes are here
        change = {"path": path, "sha256": sha, "size": f.size, "hash": f.hash}
        change["nonsound"] = digest(f"{sha} other frames")
        return self.change(i, logs.FILE, [change | {"fields": fields}])

    def replace(self, i: int, path: str, content: str, **fields: object) -> logs.Entry:
        f = song_file(content, **fields)
        self.copies[i].disk.local.add(f.sha256)
        new = {"sha256": f.sha256, "size": f.size, "hash": f.hash, "fields": fields}
        new["nonsound"] = digest(f"{f.sha256} other frames")
        return self.change(i, logs.REPLACE, [self._song(i, path) | {"new": new}])

    def outside(self, i: int, path: str, what: str) -> logs.Entry:
        """A change outside MusiKata's fields; to a file that isn't a song, a change in place,
        which the scan logs as `replace` (R20.15), never `outside`."""
        whole = digest(f"{self._song(i, path)['hash']} {what} whole")  # one audio's
        self.copies[i].disk.local.add(whole)
        f = self.copies[i].folder.files[path]
        if f.hash is None:
            new = {"sha256": whole, "size": f.size}
            return self.change(i, logs.REPLACE, [self._song(i, path) | {"new": new}])
        change = {"sha256": whole, "nonsound": digest(what)}
        return self.change(i, logs.OUTSIDE, [self._song(i, path) | change])

    def value(self, i: int, kind: str, key: str, value: object = None) -> logs.Entry:
        """A setting (`settings`), an exclusion and its inclusion, a dismissal and its restore."""
        change: dict[str, object] = {"setting": key, "value": value}
        if kind in (logs.EXCLUDE, logs.INCLUDE):
            change = {"path": key}
        elif kind in (logs.DISMISS, logs.RESTORE):
            change = {"key": key}
        return self.change(i, kind, [change])

    def allow(self, i: int) -> logs.Entry:
        """Copy `i` logs what its folder allows (`allow`, A8.15), as its probe found it."""
        c = self.copies[i]
        assert c.traits is not None
        return self.change(i, logs.ALLOW, [names.allow_change(c.traits)])

    def rename_everywhere(self, i: int) -> logs.Entry | None:
        """Copy `i` presses Rename everywhere on the names its latest plan found some copy can't
        make (R20.17): one `move` entry renaming each, as any rename that syncs."""
        c = self.copies[i]
        assert c.outcome is not None
        files = c.outcome.library.files
        renamed = names.renames({p: f.added for p, f in files.items()}, c.unnamed, c.rule)
        if not renamed:
            return None
        idents = {p: files[p].ident for p in renamed}
        return self.change(i, logs.MOVE, names.rename_changes(renamed, idents))

    def playlist(self, i: int, path: str, songs: list[str]) -> logs.Entry:
        files = self.copies[i].folder.files
        lines = [[p, files[p].ident if p in files else None] for p in songs]
        return self.change(i, logs.PLAYLIST, [{"path": path, "lines": lines}])

    # ----- the record: scans and snapshots

    def retry(self, i: int, why: str, paths: tuple[str, ...] = ()) -> None:
        """Copy `i` tries its songs set aside again (`aside.due`: at start, after a scan, on Retry,
        as a song stops playing), its folder landed again."""
        c = self.copies[i]
        c.retry = c.set_aside.due(why, paths)
        self._land(i)

    def disk(self, i: int) -> merge.Library:
        """What copy `i`'s disk holds."""
        c = self.copies[i]
        return merge.Library(dict(sorted(c.disk.files.items())), c.folder.values)

    def scan(self, i: int, files: dict[str, merge.File], **kw: object) -> record.Difference:
        """Copy `i`'s scan finds its disk holding `files` (changed outside MusiKata): the difference
        against its record logged, entry by entry (`kw` as `record.difference` takes them), and the
        record taken from it."""
        c = self.copies[i]
        assert c.record is not None
        diff = record.difference(
            c.record.rows, dict(rows_of(files)), whole=lambda p: files[p].sha256, **kw
        )  # type: ignore[arg-type]
        c.disk.files = dict(files)
        c.record = dataclasses.replace(c.record, rows=diff.rows)  # taken with what it logs
        self.scanning.add(i)
        try:
            for change in diff.changes:
                self.change(i, change.kind, [dict(x) for x in change.changes])
        finally:
            self.scanning.discard(i)
        self._land(i)
        c.record = c.record.after(c.log, diff.rows)
        self.log.append(f"{i} scans: {len(diff.changes)} entries")
        return diff

    def merge_base(self, j: int) -> tuple[merge.Library, dict[str, tuple[int, str]]]:
        """Copy `j`'s merge base (the library before the entries it keeps) and how far it holds
        each log: the simulation drops no entry, so it is what started it (the founding library,
        or the snapshot it filled from) and that snapshot's positions."""
        c = self.copies[j]
        assert self.base is not None
        seen = {}
        for k, n in c.since.items():
            fp = c.log.fingerprint_at(k, n)
            assert fp is not None
            seen[k] = (n, fp)
        return c.base or self.base, seen

    def fill(self, i: int, j: int, *, back_in: bool = False) -> record.Snapshot:
        """Newcomer `i` fills from copy `j`'s snapshot (A8.10): `j`'s merge base sent in `record`
        messages through the wire's frames and gathered, its log carried on from the base's
        positions, nothing logged; the entries `j` keeps then come by the exchange, and once `i`
        has applied what `j` had (`record.caught_up`), what it holds is planned against the
        library they land (`fill_plan`): what it lacks fetched, what agrees kept, what differs
        held where it is (its changes waiting behind the comparison) and what only it holds left
        as it is, both counted (`apart`)."""
        src, c = self.copies[j], self.copies[i]
        assert c.record is not None
        base, seen = self.merge_base(j)
        snap = record.snapshot(LIBRARY, src.log.own, base, seen, record.positions(src.log))
        reader, gather = wire.Reader(), record.Assembler()
        got = None
        for message in record.parts(snap):
            for item in reader.feed(wire.encode(message)):
                assert isinstance(item, dict)
                got = gather.feed(item)
        assert got == snap
        c.base = snap.base
        assert record.carry_on(c.log, snap.seen) == []
        c.since = {k: n for k, (n, _) in snap.seen.items()}
        c.filling, c.back_in = snap, back_in
        self.log.append(f"{i} fills from {j}: a base of {len(snap.rows)} files")
        self._apply(i)
        return snap

    def _planned(self, i: int, out: merge.Outcome) -> bool:
        """Copy `i`, filling, plans what it holds against `out` once it has caught up with its
        snapshot's sender; False while it waits."""
        c = self.copies[i]
        assert c.filling is not None and c.record is not None
        if not record.caught_up(c.log, c.filling.upto):
            return False
        mine = dict(rows_of(self.disk(i)))
        p = record.plan(record.library_rows(out.library), mine, back_in=c.back_in)
        for h in p.held:  # held for the comparison: its changes wait behind it (A8.12, A8.17)
            if h.mine is not None:
                c.set_aside = c.set_aside.hold(
                    (h.mine.path, h.mine.ident or ""), "first pairing", c.clock.ms()
                )
                c.apart[h.mine.path] = c.disk.files[h.mine.path]
        for r in p.here:  # only here: offered, or listed on it alone; it stays as it is
            c.apart[r.path] = c.disk.files[r.path]
        c.record = c.record.after(c.log, mine)  # every file it holds, its own kept where it is
        c.fill_plan, c.filling = p, None
        self.log.append(f"{i} planned its fill: {len(p.fetch)} to fetch")
        return True

    def random_changes(self, count: int, copies: list[int] | None = None) -> None:
        """The seed's changes: `count` of them, each on a copy (of `copies`) from what its folder
        holds, time passing and the network delivering between them."""
        rng = self.rng
        for _ in range(count):
            i = rng.choice(copies if copies is not None else range(len(self.copies)))
            files = sorted(self.copies[i].folder.files)
            roll = rng.random()
            if not files or roll < 0.1:  # at a name one with another but for case, of an audio
                # another file holds with other bytes, now and then
                path = rng.choice((*PATHS, TWIN))
                other = rng.random() < 0.3
                self.add(i, path, f"new {rng.randrange(4)}", other=other, year=rng.randrange(3))
            elif roll < 0.35:
                field_ = rng.choice(("year", "genre", "title"))
                self.edit(i, rng.choice(files), **{field_: rng.randrange(4)})
            elif roll < 0.45:
                self.rate(i, rng.choice(files), rng.randrange(6))
            elif roll < 0.6:
                self.move(i, rng.choice(files), rng.choice(PATHS))
            elif roll < 0.7:
                self.trash(i, rng.choice(files))
            elif roll < 0.76:
                path = rng.choice(files)  # another rip of that file, one of three
                origin = self.copies[i].folder.files[path].origin
                self.replace(i, path, f"rip {origin} {rng.randrange(3)}")
            elif roll < 0.82:
                self.outside(i, rng.choice(files), f"gain {rng.randrange(3)}")
            elif roll < 0.9:
                self.playlist(i, "Road Trip.m3u8", rng.sample(files, min(len(files), 3)))
            else:
                self.value(i, logs.SETTINGS, "tags.history_days", rng.choice((30, 90)))
            self.run(until=self.now + rng.randint(0, 30))

    def _log_grew(self, i: int, but: Link | None = None) -> None:
        """Copy `i`'s log grew: each of its other connections told, and sent what it lacks."""
        for link in self._links_of(i):
            if link is not but and i in link.exchanges:
                self._log_out(link, i, link.exchanges[i].pump())

    def _log_out(self, link: Link, side: int, out: logs.Out) -> None:
        """What an exchange gave: its events kept (an entry stored applied and passed on), what it
        says sent through its session while the connection is ready."""
        c, s = self.copies[side], link.sessions[side]
        other = link.listener if side == link.caller else link.caller
        grew = broken = False
        for event in out.events:
            c.events.append((other, event))
            grew = grew or isinstance(event, logs.Stored)
            broken = broken or isinstance(event, logs.Broken)
        if grew:
            self._apply(side)
        if broken:  # closed, as the engine closes it: the copies connect again later
            self._step(link, side, s.close(session.BROKEN))
        sent = [] if broken else out.send
        self._send_items(link, side, link.mux[side].log(sent) if side in link.mux else sent)
        if grew:
            self._log_grew(side, but=link)

    def _send_items(self, link: Link, side: int, items: list[wire.Message | wire.Data]) -> None:
        """Messages and data frames of the layer above sent through the side's session, while it
        is ready; and the side's next tick, when its transfer waits on time."""
        s = link.sessions[side]
        for item in items:
            if not s.ready:
                break
            sent = s.send_data(item.chunk) if isinstance(item, wire.Data) else s.send(item)
            for message in sent.send:
                self._send(link, side, message)
        if side in link.tex:
            self._tick(link, side)

    # ----- the transfer (#179, S6)

    def _transfers(self, c: Copy) -> None:
        """Copy `c`'s transfers made anew over its disk's waiting files (at start, or a restart),
        paused as it was."""
        c.disk.transfer, c.disk.now_ms = True, c.clock.ms
        bucket = transfer.Bucket(self.limit, c.clock.monotonic())
        c.transfers = transfer.Transfers(FakeFiles(c.disk), c.clock, bucket, paused=c.paused)
        c.disk.ready = c.transfers.ready

    def _want(self, i: int) -> bool:
        """What copy `i`'s batch waits for handed to its transfers, and its connections pumped:
        whether some waiting file was whole already (the batch is made again)."""
        c = self.copies[i]
        if not self.transfer:
            return False
        assert c.transfers is not None
        view = c.view()
        if view is not None:  # the other members: when all say none, its bytes are nowhere
            c.transfers.members = frozenset(
                m.computer for m in view.members if m.computer != c.computer
            )
        events = c.transfers.want(c.wants)
        c.moved += [(None, e) for e in events]
        for other in self.copies:
            if other.transfers is not None:
                other.transfers.changed()  # a copy that held no file of a hash may now
        self._tx_pump(i)
        return any(isinstance(e, transfer.Fetched) for e in events)

    def _tx_pump(self, i: int) -> None:
        for link in self._links_of(i):
            if i in link.tex:
                self._send_items(link, i, link.mux[i].pump())
                self._tx_out(link, i, link.tex[i].pump())

    def _tx_out(self, link: Link, side: int, out: transfer.Out) -> None:
        """What a transfer exchange gave: its events kept, a file fetched placed by the batch, what
        it says sent through the frames out."""
        c = self.copies[side]
        other = link.listener if side == link.caller else link.caller
        c.moved += [(other, e) for e in out.events]
        self._send_items(link, side, link.mux[side].transfer(out.send))
        unheld = [e.want for e in out.events if isinstance(e, transfer.Unheld)]
        for w in unheld:  # no folder nor trash anywhere holds it: Couldn't apply (decision 2)
            why = "no copy holds it, nor any trash"
            c.set_aside = c.set_aside.put((w.path, w.hash or w.sha256), asides.UNHELD, why,
                                          c.clock.ms())  # fmt: skip
            self.log.append(f"{side} can't apply {w.path}: {why}")
        if unheld or any(isinstance(e, transfer.Fetched) for e in out.events):
            self.log.append(f"{side} fetched {len(out.events)} from {other}")
            self._land(side)
        elif any(isinstance(e, transfer.FREED) for e in out.events):
            for other_link in self._links_of(side):  # the fetch freed: another may take it
                if other_link is not link and side in other_link.tex:
                    self._tx_out(other_link, side, other_link.tex[side].pump())

    def _tick(self, link: Link, side: int) -> None:
        """The side's next tick queued at its transfer's deadline, unless one comes sooner."""
        times = [d for d in (link.tex[side].deadline(), link.mux[side].deadline()) if d is not None]
        if not times or not link.open:
            return
        at = max(self.now + 1, -(-round(min(times) * 1_000_000) // 1000))
        if link.ticks.get(side, at + 1) <= at:
            return
        link.ticks[side] = at
        self.seq += 1
        heapq.heappush(self.queue, (at, self.seq, side, link, side, b""))

    def restart(self, i: int) -> None:
        """Copy `i` stops and starts again: its connections dropped, its transfers made anew from
        its disk's waiting files, a pause kept."""
        c = self.copies[i]
        for link in self._links_of(i):
            self._end(link)
        self._transfers(c)
        assert c.transfers is not None
        c.moved.append((None, ("swept", c.transfers.want(c.wants), c.transfers.sweep())))
        self.restarts += 1
        self.log.append(f"{i} restarts")
        self._land(i)

    def pause(self, i: int) -> None:
        c = self.copies[i]
        c.paused = True
        assert c.transfers is not None
        c.transfers.pause()
        self._tx_pump(i)

    def resume(self, i: int) -> None:
        c = self.copies[i]
        c.paused = False
        assert c.transfers is not None
        c.transfers.resume()
        self._tx_pump(i)

    def waiting(self) -> dict[int, list[str]]:
        """Each copy's waiting files left."""
        return {c.n: sorted(c.disk.waits) for c in self.copies if c.disk.waits}

    def held(self, i: int) -> frozenset[tuple[str, int, str]]:
        """Every entry copy `i` holds: its log, number and fingerprint."""
        return frozenset(self.copies[i].log.held())

    def log_events(self, i: int, kind: type) -> list[object]:
        return [e for _, e in self.copies[i].events if isinstance(e, kind)]

    # ----- the network

    def cut(self, i: int) -> None:
        """Copy `i` cut off: its connections dropped, and none made until it is joined again."""
        self.cut_off.add(i)
        for link in self._links_of(i):
            self._end(link)

    def join(self, i: int) -> None:
        self.cut_off.discard(i)

    def connect_all(self) -> None:
        """Every copy calls each copy it holds a member while it is in, and, in or out, each
        computer it still has a removal to deliver to (`cluster.deliveries`), unless its own call
        to it is open (the other's call to it may be: both call, as two computers do, and a call
        the other refuses doesn't stand in for this one's)."""
        for c in self.copies:
            if c.n in self.cut_off or c.records is None:
                continue
            computers = [m.computer for m in c.records.work_out().members] if c.inside else []
            owed = cluster.deliveries(c.records, c.computer, c.delivered)
            for a in c.aside:
                owed += a.owed(c.computer, c.delivered)
            computers += [d.computer for d in owed]
            for computer in dict.fromkeys(computers):
                j = next((d.n for d in self.copies if d.computer == computer), None)
                if j is None or j == c.n or j in self.cut_off:
                    continue
                mine = [link for link in self.links if (link.caller, link.listener) == (c.n, j)]
                if any(link.open for link in mine):
                    continue
                self._call(c.n, j)

    def _call(self, i: int, j: int) -> None:
        a, b = self.copies[i], self.copies[j]
        me_a, me_b = Me(a.computer, a.name, a.key), Me(b.computer, b.name, b.key)
        caller = Session(
            Role.CALLER,
            me_a,
            session.Cluster(),
            a.clock,
            why=session.SYNC,
            other_key=b.key.public,
            records=a.records,
            aside=a.aside,
            passes=transfer.TYPES if self.transfer else frozenset(),
        )
        listener = Session(
            Role.LISTENER,
            me_b,
            session.Cluster(),
            b.clock,
            nonce=self.rng.randbytes(32),
            records=b.records,
            aside=b.aside,
            passes=transfer.TYPES if self.transfer else frozenset(),
        )
        link = Link(i, j, {i: caller, j: listener})
        self.links.append(link)
        self._step(link, j, listener.start())
        self._step(link, i, caller.start())

    def _links_of(self, i: int) -> list[Link]:
        return [link for link in self.links if link.open and i in link.sessions]

    def _step(self, link: Link, side: int, step: session.Step) -> None:
        """What a session gave: its events handled, its messages sent to the other side."""
        for message in step.send:
            self._send(link, side, message)
        items: list[wire.Have | wire.Entry | wire.Data] = []
        moved: list[wire.Message | wire.Data] = []
        for event in step.events:
            if isinstance(event, Ready):
                c = self.copies[side]
                if self.transfer:
                    assert c.transfers is not None
                    link.mux[side] = transfer.Mux(c.transfers.bucket, c.clock)
                    link.tex[side] = transfer.Exchange(
                        c.transfers, FakeSource(c.disk), event.computer, part=self.part,
                        span=self.span,
                    )  # fmt: skip
                ex = link.exchanges[side] = logs.Exchange(c.log, c.keeper, c.clock, event.computer)
                self._log_out(link, side, ex.start())
                if side in link.tex:
                    self._tx_out(link, side, link.tex[side].pump())
            elif isinstance(event, LogReceived):
                items.append(event.item)
                if isinstance(event.item, wire.Data) and side in link.mux:
                    link.mux[side].received(event.item.chunk)
            elif isinstance(event, Received):
                moved.append(event.item)
            elif isinstance(event, Learned):
                self._learned(side, link.sessions[side])
            elif isinstance(event, Closed):
                link.handed[side] = event.handed
                self._closed(link, side)
        if items and side in link.exchanges:
            self._log_out(link, side, link.exchanges[side].receive(items))
        if moved and side in link.tex:
            self._tx_out(link, side, link.tex[side].receive(moved))
        if side in link.pairings:
            self._pairing_step(link, side)

    def _send(self, link: Link, side: int, message: wire.Message | wire.Data) -> None:
        to = link.listener if side == link.caller else link.caller
        if isinstance(message, wire.Data):
            frame, again = wire.encode_data(message.chunk), False
        else:
            frame = wire.encode(message)
            again = message["type"] == "records" or (
                message["type"] == "entry" and "data" not in message
            )
        times = 2 if again and self.rng.random() < self.duplicate else 1
        for _ in range(times):
            at = max(self.now + self.rng.randint(*self.delay_ms), link.last.get(to, 0))
            link.last[to] = at
            self.seq += 1
            if isinstance(message, dict) and message["type"] == "bye":
                link.bye[side] = self.seq
            heapq.heappush(self.queue, (at, self.seq, to, link, side, frame))

    def _closed(self, link: Link, side: int) -> None:
        """A session closed: the connection goes once what it said last is delivered (the other
        side's bye is read before the end); the other told it ended."""
        link.open = False
        self._tx_ended(link)

    def _tx_ended(self, link: Link) -> None:
        """A connection ended: its transfers' fetches freed for the copies' other connections."""
        for side, ex in list(link.tex.items()):
            if not ex.ended:
                ex.end()
                self._tx_pump(side)

    def _end(self, link: Link) -> None:
        """The connection cut: both sessions told, what was in flight lost."""
        if not link.open:
            return
        link.open = False
        for side, s in link.sessions.items():
            self._step(link, side, s.end())
        self._tx_ended(link)

    def _learned(self, i: int, s: Session) -> None:
        c = self.copies[i]
        assert s.records is not None and c.records is not None
        c.records = c.records.merge(s.records)
        self._held(i)

    def _held(self, i: int) -> None:
        """A copy's records grew: each of its open sessions holds them, and says so."""
        c = self.copies[i]
        assert c.records is not None
        for link in self._links_of(i):
            self._step(link, i, link.sessions[i].hold(c.records))

    def run(self, until: int | None = None, steps: int = 200_000) -> None:
        """Frames delivered in time order, until none is left (or the time `until`)."""
        for _ in range(steps):
            if not self.queue or (until is not None and self.queue[0][0] > until):
                break
            at, seq, to, link, side, frame = heapq.heappop(self.queue)
            self.now = max(self.now, at)
            s = link.sessions[to]
            if s.closed:
                continue
            if not frame:  # a tick: the side's transfer pumped at its deadline
                if link.ticks.get(to) == at:
                    del link.ticks[to]
                if link.open and to in link.tex:
                    self._send_items(link, to, link.mux[to].pump())
                    self._tx_out(link, to, link.tex[to].pump())
                continue
            if self.drop and self.rng.random() < self.drop:
                self._end(link)
                continue
            if link.cut == "cut":  # cut: nothing after reaches either side
                continue
            if link.cut and _type(frame) == link.cut:
                link.cut, link.open = "cut", False
                for side_, s_ in link.sessions.items():
                    self._step(link, side_, s_.end())
                continue
            self._step(link, to, s.receive(frame))
            self._delivered(to, s)
        else:  # pragma: no cover - only a runaway exchange gets here
            raise AssertionError(f"still exchanging after {steps} deliveries: {self.log[-5:]}")
        if until is not None:
            self.now = max(self.now, until)

    def _delivered(
        self, i: int, s: Session | None, holds: tuple[str, ...] = (), key: str = ""
    ) -> None:
        """What copy `i` now knows the other holds (a session's `theirs`, or what its refusal
        carried once read) marks the removals it made delivered (`cluster.delivered`)."""
        c = self.copies[i]
        if c.records is None:
            return
        if s is not None:
            if s.other_key is None or not s.theirs:
                return
            holds, key = tuple(s.theirs), keys.fingerprint(s.other_key)
        c.delivered |= cluster.delivered(c.records, c.computer, key, holds)
        for a in c.aside:
            c.delivered |= a.delivered(c.computer, key, holds)
        c.aside = cluster.keep_aside(c.aside, None, c.computer, c.delivered)  # delivered: dropped

    # ----- scenarios

    def random_steps(self, count: int) -> None:
        """The seed's scenario: `count` steps, each a change on a copy, a fault, or time passing."""
        if all(c.records is None for c in self.copies):
            self.found(0)
        for _ in range(count):
            roll = self.rng.random()
            i, j = self.rng.randrange(len(self.copies)), self.rng.randrange(len(self.copies))
            if roll < 0.25:
                self.pair(i, j)
            elif roll < 0.33:
                self.remove(i, j)
            elif roll < 0.37:
                self.leave(i)
            elif roll < 0.45:
                self.rename(i, self.rng.choice(NAMES) + str(self.rng.randrange(10)))
            elif roll < 0.47:
                self.rekey(i)  # its key lost while its settings stay: paired again in place
            elif roll < 0.55:
                self.cut(i)
            elif roll < 0.65:
                self.join(i)
            elif roll < 0.85:
                self.connect_all()
            self.run(until=self.now + self.rng.randint(0, 60))

    def heal(self, rounds: int = 16, without: tuple[int, ...] = ()) -> None:
        """Every copy joined (but those `without`, left cut off), faults off, and copies
        connecting until neither a record nor a mark of delivery moves for two rounds (a call
        blocked by the other's, open in its place, is made in the next)."""
        self.cut_off.intersection_update(without)
        self.drop = self.duplicate = 0.0
        self.run()
        quiet = 0
        for _ in range(rounds):
            before = self._state()
            self.connect_all()
            self.run()
            quiet = quiet + 1 if self._state() == before else 0
            if quiet == 2:
                return
        raise AssertionError(f"records still moving after {rounds} rounds: {self.log}")

    def _state(self) -> list[tuple[frozenset[str] | None, frozenset[str], int]]:
        return [
            (
                None if c.records is None else c.records.fingerprints,
                frozenset(c.delivered),
                sum(len(ch.fps) for ch in c.log.chains.values()),
            )
            for c in self.copies
        ]

    def holds_in(self, a: int, b: int) -> bool:
        """Whether copy `a` holds copy `b` a member: `b`'s id with the key `b` has now."""
        view = self.copies[a].view()
        m = None if view is None else view.member(self.copies[b].computer)
        return m is not None and m.fingerprint == self.copies[b].fp

    def gaps(self) -> Gaps:
        """What the copies were left not knowing, after `heal`: newcomers stranded, removals of
        another the removed computer (still on the key removed) lacks, self-removals no other copy
        holds though a copy it holds in is there to take them, and two copies that removed each
        other apart without both their notices."""
        n = range(len(self.copies))
        unheard, unhanded = [], []
        made_by: dict[tuple[int, int], cluster.Removal] = {}
        for maker, r, target in self.made:
            copy = self.copies[target]
            if target != maker:
                made_by[maker, target] = r
                if copy.fp == r.removed and r.fingerprint not in copy.records:
                    unheard.append((maker, target))
            elif any(self.holds_in(maker, k) for k in n if k != maker) and not any(
                r.fingerprint in (self.copies[k].records or ()) for k in n if k != maker
            ):
                unhanded.append(maker)
        untold = []
        for a, b in made_by:
            if a < b and (b, a) in made_by:
                ca, cb = self.copies[a], self.copies[b]
                current = made_by[a, b].removed == cb.fp and made_by[b, a].removed == ca.fp
                told = [c.view().notice(c.fp) is not None for c in (ca, cb)]
                if current and not all(told):
                    untold.append((a, b))
        return Gaps(self.verdict().stranded, tuple(unheard), tuple(unhanded), tuple(untold))

    def verdict(self) -> Verdict:
        n = range(len(self.copies))
        inside = frozenset(i for i in n if self.copies[i].inside)
        mutual = frozenset(
            (a, b)
            for a in inside
            for b in inside
            if a < b and self.holds_in(a, b) and self.holds_in(b, a)
        )
        untold = frozenset(
            (r, m)
            for r in inside
            for m in n
            if m != r
            and self.holds_in(r, m)
            and (view := self.copies[m].view()) is not None
            and self.copies[r].fp in view.removed
        )
        stranded = frozenset(
            r
            for r in inside
            if any(self.holds_in(r, m) for m in n if m != r)
            and not any(self.holds_in(m, r) for m in inside if m != r)
        )
        return Verdict(
            {c.n: members_of(c.view()) for c in self.copies}, inside, mutual, untold, stranded
        )
