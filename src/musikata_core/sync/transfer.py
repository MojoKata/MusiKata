"""Moving files between copies (A8.14, R20.15, R20.18, R20.19): what a copy asks for and of whom,
what it offers, the waiting files, resuming, the hash check, the outside splice, album order, the
one speed limit, pause, and room. The logic is plain data and a clock, behind two interfaces: the
receiver's waiting files (`Files`) and the sender's files (`Source`); `DiskFiles` and `DiskSource`
are those on a real disk, the thin edge.

    transfers = Transfers(DiskFiles(root), clock, Bucket(rate_of(5)))   # one per copy
    transfers.want(wants_of(plan.steps))   # what the batch waits for, in album order
    transfers.sweep()                      # at start: waiting files no want wants removed
    ex = Exchange(transfers, DiskSource(root, rows), other)   # one per ready `sync` connection
    out = ex.receive(items)                # the session's Received items of one step
    out = ex.pump()                        # time passed, wants changed, resumed: ask and send
    ex.deadline()                          # when to pump next (None: when something changes)
    mux = Mux(bucket, clock); mux.log(items) / mux.transfer(out.send) / mux.pump()

**What is wanted.** A batch's `place` step (a new file, a replacement, a snapshot's file) and its
`outside` step (a change outside MusiKata's fields) wait for bytes (A8.13); each is a Want: where
it goes, the whole hash it must have (SHA-256 of the whole file, A8.10) and its size; a picture an
entry names by hash (A8.10) is a Want of the hash alone. They are asked album by album: the files
of a folder together, the folders in the order the sender's library lists them (`album_order`), so
an empty folder fills playable from its first album (R20.18). `want` is given the whole list after
each batch: a fetch no longer wanted, or wanted with another hash at its path (another file took
its path), is moot, and its waiting file removed; at start (`sweep`) so is every waiting file no
want wants (a crash's, an entry dropped since).

**The waiting file.** What has come of a file waits beside its place as `.<name>.musikata-sync`
(`waiting_path`), which the scan skips (R2.3.1); a picture's in `.musikata/sync/blobs/` as
`<sha256>.musikata-sync`, moved to `blobs/<sha256>` once checked. A transfer resumes from the
waiting file's length; one longer than the file (an offset past its end) starts over, and one
already whole is checked at once. Once whole, the waiting file is hashed: its hash the wanted one,
it is fetched (`Fetched`) and the batch moves it into place by a rename that never replaces
(`apply.rename_new`); otherwise (`Mismatch`) it is removed, never placed, and asked again, of
another copy first.

**Asking** (the receiver): each connection fetches one file at a time, the next wanted that no
other connection is fetching and this one's copy hasn't refused lately, never one of the next album
while a file of an earlier one is under way (the copy's connections share an album, so it comes
whole before the next; a fetch freed, by `FREED`'s events, the driver pumps the copy's other
connections, which may take it): `ask` for a span of it (SPAN bytes, AHEAD spans ahead of what has
come), a song by its audio hash (its whole hash changes with every tag written, so any file of that
audio serves), any other file by its whole hash, its path a hint; the sender answers each span with
`part` messages, each naming the bytes of one data frame after it (so a connection carries the
log's large entries between them, and a pause ends a transfer at its next frame) and declaring the
whole hash of the file they are of (`whole`: the bytes held are of one declared file, and once
whole are checked against it, a song's audio against the song's, the batch then writing the song's
fields into it), or `none` with why: it holds no file of that hash (MISSING), the file changed in
the last minute (CHANGING) or while sent (CHANGED), it is paused (PAUSED), or an ask past the
file's end (PAST: the waiting file starts over). A copy that said none is asked again after
RETRY_S, or, for MISSING, once its log or the wants change (`Transfers.changed`) or a connection to
it is made again; the bytes a copy sent of a file that changed since are removed. Any copy holding
a file of the hash serves it, at the path asked or another; two copies offering one hash are asked
one after the other, and a fetch broken off resumes from any of them, the bytes being the hash's.

**Offering** (the sender): a file is found by its whole hash (`Source.find`), offered once it has
stood unchanged (size and modification time) for a minute (`stood`: its modification time a
minute past by this copy's clock, or watched unchanged for a minute by the monotonic clock, so a
time in the future or a clock set back never holds it forever), and checked again before each
part: changed while sent, it fails (`none` CHANGED) and is asked again.

**The outside splice** (A8.14): for an `outside` change the receiver asks only the bytes outside
the sender's audio frames (`kind` OUTSIDE: the bytes before the audio, then those after, one run);
each part says where the sender's audio starts and ends and its whole size; once all have come the
receiver writes them around its own audio (`Files.splice`: its audio the length the sender's is)
and checks the result's whole hash. A splice that can't be made or doesn't check fetches the whole
file instead.

**The speed limit** (R20.19): Off, or a number of MB/s, one token bucket per copy (`Bucket`, on the
monotonic clock) over everything sent and received: the receiver takes a span's bytes when it asks
it, the sender a part's when it sends it, and the connection's frames out (`Mux`) a large entry's
data frames as they go and those received as they come. It holds a second's worth at most, so a
pause or a jump of the clock never lets a burst through, and a clock that went back adds nothing.

**Pause** (R20.19): a paused copy asks for nothing and answers asks `none` PAUSED; parts already
on their way are written as they come, and the waiting files stay for Resume, a restart included.

**Room** (A8.16): before a file is asked its bytes must fit above the floor (`room.fits`), else
nothing more is asked (`NoRoom`, with what the files left need more) and the room is looked at
again each minute (ROOM_S).

**The frames out** (`Mux`): a file's data frames follow the message naming them, with no other
file named between (A8.6); the log streams a large entry's frames across its pumps, so the
transfer's parts wait while the log owes data, and the log's data frames wait on the bucket."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import math
import os
import re
import shutil
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar, Protocol

from musikata_core import scanner
from musikata_core.clock import Clock
from musikata_core.sync import apply, room, store, wire
from musikata_core.sync.record import Row
from musikata_core.sync.wire import Data, Message, MessageError
from musikata_core.tags import EXTENSIONS

log = logging.getLogger(__name__)

STAND_MS = 60_000  # a file is offered once it has stood unchanged this long
RETRY_S = 60.0  # a copy that said none is asked again after this
ROOM_S = 60.0  # the room is looked at again this often while short
PART = wire.MAX_DATA  # bytes one part carries: one data frame
SPAN = 4 * PART  # bytes one ask asks for
AHEAD = 2  # spans asked ahead of what has come
MAX_ASKS = 2 * AHEAD  # asks a sender holds from one connection; more are passed by
MB = 1_000_000  # a megabyte of the speed limit, as the root card counts (A8.16)
WAITING = scanner.WAITING  # a waiting file's suffix

# what is wanted, and what an ask asks for
FILE, OUTSIDE, PICTURE = "file", "outside", "picture"
KINDS = (FILE, OUTSIDE, PICTURE)
# the transfer's messages, which the session passes up (`session.Session(passes=TYPES)`)
ASK, PART_TYPE, NONE = "ask", "part", "none"
TYPES = frozenset({ASK, PART_TYPE, NONE})
# why a sender said none
MISSING, CHANGING, CHANGED, PAUSED, PAST = "missing", "changing", "changed", "paused", "past"
WHYS = (MISSING, CHANGING, CHANGED, PAUSED, PAST)
PICTURE_FIELDS = ("cover",)  # the fields an entry names a picture in, by its hash (A8.10)

_HEX64 = re.compile(r"[0-9a-f]{64}")
_MAX_PATH = 4096  # a path an ask names, in characters


# ---------- names


def waiting_path(path: str) -> str:
    """Where a file's bytes wait beside its place: `.<name>.musikata-sync` in its folder."""
    folder, _, name = path.rpartition("/")
    return f"{folder}/.{name}{WAITING}" if folder else f".{name}{WAITING}"


def place_of(path: str) -> str | None:
    """The place a waiting file's bytes are for; None when it isn't a waiting file's name."""
    folder, _, name = path.rpartition("/")
    if not (name.startswith(".") and name.endswith(WAITING)) or len(name) <= len(WAITING) + 1:
        return None
    place = name[1 : -len(WAITING)]
    return f"{folder}/{place}" if folder else place


def album_order(paths: Iterable[str]) -> list[str]:
    """The paths album by album: each folder's files together, the folders in the order their
    first file comes (the sender's library's order), the files of each in the order they come."""
    folders: dict[str, list[str]] = {}
    for p in paths:
        folders.setdefault(p.rpartition("/")[0], []).append(p)
    return [p for ps in folders.values() for p in ps]


def stood(mtime_ms: int, now_ms: int, watched_s: float) -> bool:
    """Whether a file may be offered: last changed a minute ago or more by the sender's clock, or
    watched unchanged for a minute (a time in the future, a clock set back)."""
    return now_ms - mtime_ms >= STAND_MS or watched_s * 1000 >= STAND_MS


def pictures_in(fields: Mapping[str, Any]) -> set[str]:
    """The pictures fields name by hash (A8.10): a cover's SHA-256."""
    out = set()
    for name in PICTURE_FIELDS:
        v = fields.get(name)
        if isinstance(v, str) and _HEX64.fullmatch(v):
            out.add(v)
    return out


def moot_blobs(named: Collection[str], held: Iterable[str]) -> list[str]:
    """The pictures kept in `blobs/` that no entry kept and no listing names any more (A8.14)."""
    return sorted(set(held) - set(named))


# ---------- the speed limit


def rate_of(mb_per_s: float | None) -> int | None:
    """The speed limit's setting (Off: None, or MB/s) in bytes a second. ValueError for a limit
    that isn't a number above 0."""
    if mb_per_s is None:
        return None
    if isinstance(mb_per_s, bool) or not isinstance(mb_per_s, int | float):
        raise ValueError(f"a speed limit is Off or a number of MB/s: {mb_per_s!r}")
    if not math.isfinite(mb_per_s) or mb_per_s <= 0:
        raise ValueError(f"a speed limit is above 0 MB/s: {mb_per_s!r}")
    return max(1, round(mb_per_s * MB))


class Bucket:
    """One token bucket of `rate` bytes a second (None: Off), holding a second's worth at most, on
    the monotonic clock: `wait` says how long until it may take more (0 while it holds any),
    `take` takes bytes, owing what it hasn't (a frame larger than a second's worth goes whole, and
    the next wait is longer)."""

    def __init__(self, rate: int | None = None, now: float = 0.0) -> None:
        self.rate = rate
        self.tokens = float(self.capacity)
        self.at = now

    @property
    def capacity(self) -> int:
        return 0 if self.rate is None else self.rate

    def set(self, rate: int | None, now: float) -> None:
        """The limit changed: what it holds kept, within the new capacity; turned on, full."""
        self._fill(now)
        was, self.rate = self.rate, rate
        self.tokens = float(self.capacity) if was is None else min(self.tokens, self.capacity)
        self.at = max(self.at, now)

    def _fill(self, now: float) -> None:
        if self.rate is None:
            return
        if now > self.at:
            self.tokens = min(float(self.capacity), self.tokens + (now - self.at) * self.rate)
            self.at = now

    def wait(self, now: float) -> float:
        """Seconds until it may take more: 0 while it holds any (or Off)."""
        if self.rate is None:
            return 0.0
        self._fill(now)
        return max(0.0, -self.tokens / self.rate)

    def take(self, n: int, now: float) -> None:
        if self.rate is None:
            return
        self._fill(now)
        self.tokens -= n


# ---------- the messages


def _hash(m: Message, name: str) -> str:
    v = m.get(name)
    if not isinstance(v, str) or not _HEX64.fullmatch(v):
        raise MessageError(f"{m['type']}: {name} not a SHA-256 in lower-case hexadecimal")
    return v


def _maybe_hash(m: Message, name: str) -> str:
    """A SHA-256 that may be absent or blank ("": not known)."""
    return _hash(m, name) if m.get(name, "") != "" else ""


def _count(m: Message, name: str, default: int | None = None) -> int:
    v = m.get(name, default)
    if type(v) is not int or not 0 <= v <= wire.MAX_FILE:
        raise MessageError(f"{m['type']}: {name} not a number from 0 to {wire.MAX_FILE}")
    return v


def _kind(m: Message) -> str:
    v = m.get("kind")
    if v not in KINDS:
        raise MessageError(f"{m['type']}: kind not one of {', '.join(KINDS)}")
    return str(v)


@dataclass(frozen=True)
class Ask:
    """The receiver asks bytes `at` to `upto` of a file: a song's by its audio `hash` (any file of
    that audio serves; `sha256`, the whole hash it was logged with, "" when not known), any other
    file's by its whole hash `sha256`; `path`, where it is wanted, a hint. Of the whole file
    (FILE), of the bytes outside its audio (OUTSIDE), or of a picture by its hash alone
    (PICTURE)."""

    type: ClassVar[str] = ASK
    sha256: str
    kind: str
    at: int
    upto: int
    path: str = ""
    hash: str = ""

    @classmethod
    def parse(cls, m: Message) -> Ask:
        sha, audio, kind = _maybe_hash(m, "sha256"), _maybe_hash(m, "hash"), _kind(m)
        at, upto = _count(m, "at"), _count(m, "upto")
        if not (audio and kind != PICTURE) and not sha:
            raise MessageError("ask: neither a song's audio hash nor a whole hash")
        if upto < at:
            raise MessageError("ask: upto before at")
        path = m.get("path", "")
        if not isinstance(path, str) or len(path) > _MAX_PATH:
            raise MessageError("ask: path not text")
        return cls(sha, kind, at, upto, path, audio)

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "sha256": self.sha256, "kind": self.kind}
        out |= {"at": self.at, "upto": self.upto}
        out |= {"path": self.path} if self.path else {}
        return out | ({"hash": self.hash} if self.hash else {})


@dataclass(frozen=True)
class Part:
    """`data` bytes from `at` of what an ask asked (its `sha256`, `hash` and `kind` said again;
    an OUTSIDE ask's bytes counted outside the audio), in the data frames after it; the whole
    hash of the file they are of, as the sender declares it (`whole`), its size, and for OUTSIDE
    where its audio starts and ends."""

    type: ClassVar[str] = PART_TYPE
    sha256: str
    kind: str
    at: int
    size: int
    data: int
    start: int = 0
    end: int = 0
    whole: str = ""
    hash: str = ""

    @property
    def total(self) -> int:
        """The bytes the ask's kind has in all: the file's, or those outside its audio."""
        return self.start + self.size - self.end if self.kind == OUTSIDE else self.size

    @classmethod
    def parse(cls, m: Message) -> Part:
        sha, audio, kind = _maybe_hash(m, "sha256"), _maybe_hash(m, "hash"), _kind(m)
        at, size, data = _count(m, "at"), _count(m, "size"), _count(m, "data")
        start, end = (_count(m, "start"), _count(m, "end")) if kind == OUTSIDE else (0, 0)
        if not start <= end <= size:
            raise MessageError("part: the audio not inside the file")
        part = cls(sha, kind, at, size, data, start, end, _hash(m, "whole"), audio)
        if at + data > part.total:
            raise MessageError("part: past the file's end")
        return part

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "sha256": self.sha256, "kind": self.kind}
        out |= {"hash": self.hash} if self.hash else {}
        out |= {"at": self.at, "size": self.size, "whole": self.whole}
        if self.kind == OUTSIDE:
            out |= {"start": self.start, "end": self.end}
        return out | {"data": self.data}


@dataclass(frozen=True)
class Nothing:
    """The sender can't send what an ask asked (its `sha256`, `kind` and `hash` said again), and
    why (WHYS)."""

    type: ClassVar[str] = NONE
    sha256: str
    kind: str
    why: str
    hash: str = ""

    @classmethod
    def parse(cls, m: Message) -> Nothing:
        why = m.get("why")
        if why not in WHYS:
            raise MessageError(f"none: why not one of {', '.join(WHYS)}")
        return cls(_maybe_hash(m, "sha256"), _kind(m), str(why), _maybe_hash(m, "hash"))

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "sha256": self.sha256, "kind": self.kind}
        return out | {"why": self.why} | ({"hash": self.hash} if self.hash else {})


def parse(m: Message) -> Ask | Part | Nothing:
    """A transfer message as its kind; MessageError when its fields aren't what it needs."""
    kinds: dict[str, type[Ask] | type[Part] | type[Nothing]] = {
        ASK: Ask,
        PART_TYPE: Part,
        NONE: Nothing,
    }
    if m.get("type") not in kinds:
        raise MessageError(f"not a transfer message: {m.get('type')!r:.40}")
    return kinds[m["type"]].parse(m)


# ---------- what a copy wants


@dataclass(frozen=True)
class Want:
    """Bytes a batch waits for: a file to place at `path` (FILE), the change outside MusiKata's
    fields of the file at `path`, whose audio `hash` it keeps (OUTSIDE), or a picture by its hash
    alone (PICTURE, of unknown size); `sha256`, its whole hash as logged ("" when not known),
    `size`, its bytes as logged, and a song's audio `hash`, by which it is asked: a song's whole
    hash changes with every tag written, so the bytes are checked against the hash the sender
    declares and their audio against the song's, and the batch writes the song's fields into it
    (decision of Dec 12)."""

    kind: str
    sha256: str
    path: str = ""
    size: int = 0
    hash: str | None = None

    @property
    def song(self) -> bool:
        """Asked by its audio hash: a song's file, or its change outside MusiKata's fields."""
        return self.hash is not None and self.kind != PICTURE

    @property
    def key(self) -> tuple[bool, str]:
        """Its waiting file: a picture's by its hash, any other's by its place."""
        return (True, self.sha256) if self.kind == PICTURE else (False, self.path)


def wants_of(steps: Iterable[apply.Step], have: Collection[str] = ()) -> list[Want]:
    """The bytes a batch's steps wait for, album by album: each `place` step's file and each
    `outside` step's (a step whose file is `have`, this copy's own, wants none), then the pictures
    its `tags` steps name that aren't `have` (in `blobs/` already)."""
    files: dict[str, Want] = {}
    pictures: dict[str, Want] = {}
    for s in steps:
        if s.kind in (apply.PLACE, apply.OUTSIDE) and s.file is not None:
            if s.file.sha256 in have:
                continue
            kind = FILE if s.kind == apply.PLACE else OUTSIDE
            files[s.dest] = Want(kind, s.file.sha256, s.dest, s.file.size, s.file.hash)
        elif s.kind == apply.TAGS and s.now is not None:
            for sha in sorted(pictures_in(s.now.fields) - set(have)):
                pictures.setdefault(sha, Want(PICTURE, sha))
    return [files[p] for p in album_order(files)] + list(pictures.values())


# ---------- the edges' interfaces


class Files(Protocol):
    """The receiver's waiting files (`DiskFiles` on a real disk; a dict in the tests)."""

    def held(self, want: Want) -> int | None:
        """The bytes its waiting file holds; None when there is none."""

    def write(self, want: Want, at: int, chunk: bytes) -> bool:
        """`chunk` written at `at` of its waiting file, made when missing; False when it can't be
        (it holds fewer than `at` bytes, or the write failed)."""

    def check(self, want: Want) -> str | None:
        """The whole hash of its waiting file; None when it can't be read."""

    def audio(self, want: Want) -> str | None:
        """The audio hash of its waiting file, read as the kind its place's name says (A2.3);
        None when it can't be read."""

    def splice(self, want: Want, start: int, end: int, size: int) -> bool:
        """The waiting file's bytes, those outside the sender's audio (`start` to `end` of
        `size`), made the whole file around this copy's own audio (the file at `want.path`):
        False when it can't be (no file, or its audio another length)."""

    def restore(self, want: Want) -> bool:
        """A file this copy moved to its own trash, of the want's hash (a song's audio hash, any
        other file's whole hash), copied from where the trash put it into its waiting file;
        False when its trash holds none."""

    def drop(self, want: Want) -> None:
        """Its waiting file removed, if there."""

    def done(self, want: Want) -> None:
        """Its waiting file checked: a picture's moved into `blobs/`."""

    def listing(self) -> list[tuple[bool, str]]:
        """Every waiting file there, by its key (`Want.key`)."""

    def space(self) -> tuple[int, int]:
        """The disk's size and its free space, in bytes."""


@dataclass(frozen=True)
class Held:
    """A file the sender found for an ask: where (its path, or a blob's name), its size, its
    whole hash (what the sender declares), its modification time (UTC ms), where its audio starts
    and ends (an OUTSIDE ask's), and a picture's bytes when taken from a file."""

    where: str
    size: int
    sha256: str = ""
    mtime_ms: int = 0
    start: int = 0
    end: int = 0
    data: bytes | None = None
    trash: bool = False  # in this copy's trash: `where` is where the trash put it


class Source(Protocol):
    """The sender's files (`DiskSource` on a real disk)."""

    def find(self, ask: Ask) -> Held | None:
        """A file of the ask's audio hash (a song's) or whole hash (any other's), at its path
        first, else any, else one this copy moved to its trash (by its hash alone), with its whole
        hash worked out; or None."""

    def look(self, held: Held) -> tuple[int, int] | None:
        """Its size and modification time now; None when it is gone."""

    def read(self, held: Held, at: int, n: int) -> bytes | None:
        """`n` bytes of it from `at`; None when it can't be read."""


# ---------- what happened


@dataclass(frozen=True)
class Fetched:
    """A want's waiting file is whole and checked: the batch may place it."""

    want: Want


@dataclass(frozen=True)
class Mismatch:
    """A want's bytes, once whole, weren't its hash (or an outside splice couldn't be made): they
    were removed, never placed, and it is asked again."""

    want: Want
    other: str
    whole: bool = False  # an outside splice that failed: the whole file is asked now


@dataclass(frozen=True)
class Refused:
    """A copy said none to a want, and why."""

    want: Want
    other: str
    why: str


@dataclass(frozen=True)
class Unwritten:
    """A want's waiting file couldn't be written: it starts over, asked again after RETRY_S."""

    want: Want


@dataclass(frozen=True)
class NoRoom:
    """Nothing more is asked: the next file doesn't fit above the floor; `needed`, the bytes
    more the files left need (A8.16)."""

    needed: int


@dataclass(frozen=True)
class Unheld:
    """Every member has said it holds no file of a want's hash, in its folder or its trash, and
    this copy's own trash holds none: its song is set aside, Couldn't apply (A8.17)."""

    want: Want


@dataclass(frozen=True)
class Ignored:
    """A transfer message that isn't one (passed by, with any data it named)."""

    reason: str


Event = Fetched | Mismatch | Refused | Unwritten | NoRoom | Unheld | Ignored
FREED = (Mismatch, Refused, Unwritten)  # a fetch freed: the copy's other connections may take it


@dataclass
class Out:
    """What an exchange gives: the messages and data frames to send, in order, and what
    happened."""

    send: list[Message | Data] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)


# ---------- the receiver's side, one per copy


@dataclass(eq=False)
class Fetch:
    """One want on its way: the bytes held (an OUTSIDE fetch's, outside the audio), those it has in
    all once known, the sender's audio range (OUTSIDE), what is asked, which connection fetches it
    and from whom the bytes held came, and the copies not to ask before a time."""

    want: Want
    at: int = 0
    total: int | None = None
    start: int = 0
    end: int = 0
    size: int = 0  # the sender's whole size (OUTSIDE)
    asked: int = 0
    asked_any: bool = False
    by: str | None = None
    source: str | None = None
    done: bool = False
    gone: bool = False
    whole: bool = False  # an OUTSIDE want fetched whole
    declared: str | None = None  # the whole hash the sender of the bytes held declared
    later: dict[str, float] = field(default_factory=dict)
    until: float = 0.0  # its waiting file couldn't be written: not asked of any copy before

    @property
    def kind(self) -> str:
        """What its asks ask for."""
        return FILE if self.whole else self.want.kind

    def restart(self) -> None:
        """Its bytes gone: from the start again."""
        self.at = self.asked = self.start = self.end = self.size = 0
        self.asked_any = False
        self.source = self.declared = None
        self.total = self.want.size if self.kind == FILE and not self.want.song else None


class Transfers:
    """A copy's transfers (the module's docstring): what it wants and their fetches in order,
    pause, the bucket, and what it watches of the files it offers."""

    def __init__(
        self, files: Files, clock: Clock, bucket: Bucket | None = None, *, paused: bool = False
    ) -> None:
        self.files, self.clock = files, clock
        self.bucket = bucket if bucket is not None else Bucket(None, clock.monotonic())
        self.paused = paused
        self.fetches: dict[tuple[bool, str], Fetch] = {}
        self.members: frozenset[str] = frozenset()  # the other copies: all said none, Unheld
        self.short = 0  # bytes more the files left need, while short of room
        self.room_at = 0.0  # when the room is looked at again
        self._watched: dict[tuple[str, int, int], float] = {}

    def now(self) -> float:
        return self.clock.monotonic()

    def now_ms(self) -> int:
        return round(self.clock.now().timestamp() * 1000)

    def want(self, wants: Sequence[Want]) -> list[Event]:
        """What the batch now waits for, in order: a fetch no longer wanted, or wanted with another
        hash, is moot (its waiting file removed); a new one resumes from its waiting file (one
        longer than the file starts over, one whole is checked now)."""
        events: list[Event] = []
        new: dict[tuple[bool, str], Fetch] = {}
        for w in wants:
            if w.key in new:
                continue
            old = self.fetches.pop(w.key, None)
            if old is not None and old.want == w:
                new[w.key] = old
                continue
            if old is not None:
                self._moot(old)
            f = new[w.key] = Fetch(w)
            f.restart()
            held = self.files.held(w)
            if held is None and w.kind == FILE and self._restored(w):
                f.done, f.at = True, self.files.held(w) or 0
                events.append(Fetched(w))
                continue
            if held is None:
                continue
            if f.total is not None and held == w.size and self.files.check(w) == w.sha256:
                f.done, f.at = True, held
                events.append(Fetched(w))
            elif f.total is None or held < w.size:  # a song's, a picture's: the sender says
                f.at = held
            else:  # past the file's end, or whole and not its hash: starts over
                self.files.drop(w)
        for f in self.fetches.values():
            self._moot(f)
        self.fetches = new
        return events

    def _restored(self, w: Want) -> bool:
        """`w` taken from this copy's own trash, its hash checked (decision 2 of Dec 12)."""
        if not self.files.restore(w):
            return False
        if (self.files.audio(w) == w.hash) if w.song else (self.files.check(w) == w.sha256):
            return True
        self.files.drop(w)
        return False

    def _moot(self, f: Fetch) -> None:
        f.gone = True
        if not f.done or f.want.kind != PICTURE:
            self.files.drop(f.want)

    def sweep(self) -> list[tuple[bool, str]]:
        """At start: the waiting files no want wants, removed."""
        out = []
        for key in self.files.listing():
            if key not in self.fetches:
                is_picture, name = key
                w = Want(PICTURE, name) if is_picture else Want(FILE, "", name)
                self.files.drop(w)
                out.append(key)
        return out

    def ready(self, path: str, sha256: str) -> bool:
        """Whether the bytes of the file of `sha256` to go at `path` wait whole and checked."""
        f = self.fetches.get((False, path))
        return f is not None and f.done and f.want.sha256 == sha256

    def left(self) -> tuple[int, int]:
        """The files still to come and their bytes (the card's counts, R20.7)."""
        rest = [f for f in self.fetches.values() if not f.done]
        return len(rest), sum(max(0, f.want.size - f.at) for f in rest)

    def changed(self) -> None:
        """The log grew or the wants changed: copies that held no file of a hash may now."""
        for f in self.fetches.values():
            for other, t in list(f.later.items()):
                if t == math.inf:
                    del f.later[other]

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def stood(self, held: Held) -> bool:
        """Whether a file found may be offered (`stood`), watched from the first ask that found
        it at this size and time."""
        key = (held.where, held.size, held.mtime_ms)
        first = self._watched.setdefault(key, self.now())
        if len(self._watched) > 4096:  # what it watches stays small
            self._watched = {key: first}
        return stood(held.mtime_ms, self.now_ms(), self.now() - first)

    def next_for(self, other: str) -> tuple[Fetch | None, float | None]:
        """The next fetch a connection to `other` takes, or when one may be: the first wanted,
        in order, that no connection fetches and `other` hasn't refused lately; never one of a
        later album while a file of an earlier one is under way on another connection (albums
        come whole, one at a time), so it then waits for that one."""
        now = self.now()
        busy: str | None = None
        soonest = math.inf
        for f in self.fetches.values():
            if f.done:
                continue
            album = f.want.path.rpartition("/")[0] if f.want.kind != PICTURE else None
            if f.by is not None:
                busy = album if busy is None else busy
                continue
            if busy is not None and album != busy:
                break
            later = max(f.later.get(other, 0.0), f.until)
            if later <= now:
                return f, now
            soonest = min(soonest, later)
        return None, (soonest if math.isfinite(soonest) else None)

    def room_short(self, f: Fetch) -> int:
        """Bytes more `f` needs to fit above the floor (0: it fits); while short, every file left
        counted, and the room looked at again after ROOM_S."""
        if self.short and self.now() < self.room_at:
            return self.short
        size, free = self.files.space()
        need = max(0, f.want.size - (f.at if f.kind == FILE else 0))
        if room.fits(need, size, free):
            self.short = 0
            return 0
        rest = sum(max(0, f.want.size - (f.at if f.kind == FILE else 0))
                   for f in self.fetches.values() if not f.done)  # fmt: skip
        self.short = max(1, room.short_by(rest, size, free))
        self.room_at = self.now() + ROOM_S
        return self.short


# ---------- one connection's side, both ways


@dataclass
class _Sending:
    ask: Ask
    held: Held | None = None
    at: int = 0


class Exchange:
    """The transfer's side of one ready `sync` connection, sans-IO: what this copy asks of the
    other and sends it. `other` is the computer the connection is with; `part` and `span` are the
    sizes of a part and an ask (smaller in the simulation, so a file is many frames)."""

    def __init__(
        self,
        transfers: Transfers,
        source: Source,
        other: str,
        *,
        part: int = PART,
        span: int = SPAN,
    ) -> None:
        if not 0 < part <= PART or span < part:
            raise ValueError("a part is 1 byte to a data frame, a span at least a part")
        self.t, self.source, self.other = transfers, source, other
        self.part, self.span = part, span
        self.fetch: Fetch | None = None
        self._part: Part | None = None  # the part whose data comes next
        self._owed = 0  # its bytes still to come
        self._asks: deque[_Sending] = deque()
        self.ended = False
        for f in transfers.fetches.values():  # connected again: it may hold them now
            if f.later.get(other) == math.inf:
                del f.later[other]

    # ----- in

    def receive(self, items: Iterable[Message | Data]) -> Out:
        """The transfer's items of one session step, in order; then what that lets it ask and
        send."""
        out = Out()
        for item in items:
            if self.ended:
                break
            if isinstance(item, Data):
                self._data(out, item.chunk)
                continue
            self._part, self._owed = None, 0  # a message after a part's data: its data is in
            try:
                m = parse(item)
            except MessageError as e:
                out.events.append(Ignored(str(e)))
                continue
            if isinstance(m, Ask):
                self._asked(out, m)
            elif isinstance(m, Part):
                self._parted(out, m)
            else:
                self._nothing(out, m)
        self._pump(out)
        return out

    def pump(self) -> Out:
        """Time passed, the wants changed, a pause or the limit changed: ask and send."""
        out = Out()
        self._pump(out)
        return out

    def end(self) -> None:
        """The connection ended: its fetch freed for another (its waiting file kept), what it
        was asked forgotten."""
        self.ended = True
        if self.fetch is not None and self.fetch.by == self.other:
            self.fetch.by = None
        self.fetch = None
        self._asks.clear()

    def deadline(self) -> float | None:
        """When to pump next (monotonic seconds): the bucket's next room while there is something
        to ask or send, a refusal's end, the room's next look; None: only once something changes."""
        if self.ended:
            return None
        t = self.t
        now = t.now()
        times = []
        if not t.paused:
            wait = t.bucket.wait(now)
            if self._asks or (self.fetch is not None and self._may_ask(self.fetch)):
                times.append(now + wait)
            if self.fetch is None and t.short and now < t.room_at:
                times.append(t.room_at)
            elif self.fetch is None and (at := t.next_for(self.other)[1]) is not None:
                times.append(max(at, now + wait))
        elif self._asks:
            times.append(now)
        return min(times) if times else None

    # ----- the sender's side

    def _asked(self, out: Out, ask: Ask) -> None:
        if self.t.paused:
            out.send.append(Nothing(ask.sha256, ask.kind, PAUSED).to_wire())
        elif len(self._asks) < MAX_ASKS:
            self._asks.append(_Sending(ask, at=ask.at))
        else:
            out.events.append(Ignored("too many asks at once"))

    def _serve(self, out: Out) -> None:
        t = self.t
        while self._asks:
            s = self._asks[0]
            a = s.ask
            if t.paused:
                out.send.append(Nothing(a.sha256, a.kind, PAUSED, a.hash).to_wire())
                self._asks.popleft()
                continue
            if t.bucket.wait(t.now()) > 0:
                return
            if s.held is None:
                why = self._find(s)
                if why is not None:
                    out.send.append(Nothing(a.sha256, a.kind, why, a.hash).to_wire())
                    self._asks.popleft()
                    continue
            assert s.held is not None
            h = s.held
            part = Part(a.sha256, a.kind, s.at, h.size, 0, h.start, h.end, h.sha256, a.hash)
            upto = min(a.upto, part.total)
            n = min(self.part, upto - s.at)
            if n <= 0:  # an ask of nothing (an empty file), or at the end: said as such
                out.send.append(part.to_wire())
                self._asks.popleft()
                continue
            if h.data is None and self.source.look(h) != (h.size, h.mtime_ms):
                out.send.append(Nothing(a.sha256, a.kind, CHANGED, a.hash).to_wire())
                self._asks.popleft()
                continue
            chunk = self._read(h, a.kind, s.at, n)
            if chunk is None or len(chunk) != n:
                out.send.append(Nothing(a.sha256, a.kind, MISSING, a.hash).to_wire())
                self._asks.popleft()
                continue
            out.send += [replace(part, data=n).to_wire(), Data(chunk)]
            t.bucket.take(n, t.now())
            s.at += n
            if s.at >= upto:
                self._asks.popleft()

    def _find(self, s: _Sending) -> str | None:
        """The ask's file found (`s.held`), or why it can't be sent."""
        a = s.ask
        held = self.source.find(a)
        if held is None:
            return MISSING
        if a.kind != PICTURE and not self.t.stood(held):
            return CHANGING
        total = held.start + held.size - held.end if a.kind == OUTSIDE else held.size
        if a.at > total:
            return PAST
        s.held = held
        return None

    def _read(self, h: Held, kind: str, at: int, n: int) -> bytes | None:
        """`n` bytes from `at` of the file, or of its bytes outside the audio (OUTSIDE)."""
        if h.data is not None:
            return h.data[at : at + n]
        if kind != OUTSIDE:
            return self.source.read(h, at, n)
        head = b""
        if at < h.start:
            got = self.source.read(h, at, min(n, h.start - at))
            if got is None:
                return None
            head, at, n = got, at + len(got), n - len(got)
        if not n:
            return head
        tail = self.source.read(h, h.end + (at - h.start), n)
        return None if tail is None else head + tail

    # ----- the receiver's side

    def _ours(self, sha256: str, audio: str, kind: str) -> Fetch | None:
        f = self.fetch
        if f is None or f.gone or f.by != self.other or not _of(f, sha256, audio, kind):
            return None
        return f

    def _parted(self, out: Out, p: Part) -> None:
        f = self._ours(p.sha256, p.hash, p.kind)
        if f is None:
            return  # a fetch given up, or another's: its data passed by
        if not f.want.song and (p.whole != f.want.sha256 or f.total not in (None, p.size)):
            self._mismatch(out, f)  # a file that isn't a song is its whole hash, or nothing
            return
        if f.declared is not None and p.whole != f.declared:  # another file than the bytes held
            self.t.files.drop(f.want)  # (a copy whose tags differ): they go, and it comes whole
            f.restart()
            if p.at:
                return
        f.declared = p.whole
        if f.total is None:
            f.total, f.start, f.end, f.size = p.total, p.start, p.end, p.size
        elif (f.total, f.start, f.end) != (p.total, p.start, p.end):
            return  # another layout than the bytes held: passed by
        if p.at != f.at:
            return  # not the next bytes: an ask from before the waiting file started over
        if p.data:
            self._part, self._owed = p, p.data
        elif f.at >= f.total:
            self._complete(out, f)

    def _data(self, out: Out, chunk: bytes) -> None:
        p, f = self._part, self.fetch
        if p is None:
            return
        self._owed -= len(chunk)
        if self._owed <= 0:
            self._part = None
        if f is None or f.gone or not _of(f, p.sha256, p.hash, p.kind) or f.declared != p.whole:
            return
        if not self.t.files.write(f.want, f.at, chunk):
            log.warning("%s's waiting file couldn't be written: it starts over", f.want.path)
            self.t.files.drop(f.want)
            f.restart()
            f.until = self.t.now() + RETRY_S
            out.events.append(Unwritten(f.want))
            self._free(f)
            return
        f.at += len(chunk)
        f.source = self.other
        assert f.total is not None
        if f.at >= f.total:
            self._part = None
            self._complete(out, f)

    def _complete(self, out: Out, f: Fetch) -> None:
        w, files = f.want, self.t.files
        if f.total == 0:
            files.write(w, 0, b"")
        if f.kind == OUTSIDE and not files.splice(w, f.start, f.end, f.size):
            self._mismatch(out, f)
            return
        if files.check(w) != f.declared or (w.song and files.audio(w) != w.hash):
            self._mismatch(out, f)  # not the bytes declared, or not the song's audio
            return
        files.done(w)
        f.done, f.by = True, None
        self.fetch = None
        out.events.append(Fetched(w))

    def _mismatch(self, out: Out, f: Fetch) -> None:
        """Bytes that didn't check: removed, never placed, asked again (of another copy first);
        an outside splice that failed asks the whole file."""
        self.t.files.drop(f.want)
        splice = f.kind == OUTSIDE
        if splice:
            f.whole = True
        else:
            f.later[self.other] = self.t.now() + RETRY_S
        f.restart()
        out.events.append(Mismatch(f.want, self.other, splice))
        self._free(f)

    def _nothing(self, out: Out, n: Nothing) -> None:
        f = self._ours(n.sha256, n.hash, n.kind)
        if f is None:
            return
        if n.why == PAST:  # what is held runs past the sender's file: from the start
            self.t.files.drop(f.want)
            f.restart()
            return
        if n.why in (CHANGED, CHANGING) and f.at and f.source == self.other:
            self.t.files.drop(f.want)  # bytes of a file that has changed since
            f.restart()
        f.later[self.other] = math.inf if n.why == MISSING else self.t.now() + RETRY_S
        out.events.append(Refused(f.want, self.other, n.why))
        members = self.t.members
        if f.kind == FILE and members and all(f.later.get(m) == math.inf for m in members):
            out.events.append(Unheld(f.want))  # no folder nor trash anywhere holds it
        self._free(f)

    def _free(self, f: Fetch) -> None:
        """This connection's fetch given up (its bytes kept unless said otherwise)."""
        f.by = None
        self.fetch = None
        self._part = None

    def _may_ask(self, f: Fetch) -> bool:
        if not f.asked_any:
            return True
        if f.total is None:
            return False  # the first part tells how much there is
        return f.asked < f.total and f.asked - f.at < AHEAD * self.span

    def _ask(self, out: Out) -> None:
        t = self.t
        if t.paused:
            return
        if self.fetch is not None and (self.fetch.gone or self.fetch.done):
            self.fetch = None
        if self.fetch is None:
            f = t.next_for(self.other)[0]
            if f is None:
                return
            short = t.room_short(f)
            if short:
                out.events.append(NoRoom(short))
                return
            self.fetch, f.by = f, self.other
            f.asked, f.asked_any = f.at, False  # asked afresh: what an earlier one asked is moot
        f = self.fetch
        while self._may_ask(f):
            if t.bucket.wait(t.now()) > 0:
                return
            upto = f.asked + self.span
            if f.total is not None:
                upto = min(upto, f.total)
            audio = (f.want.hash or "") if f.want.song else ""
            ask = Ask(f.want.sha256, f.kind, f.asked, upto, f.want.path, audio)
            out.send.append(ask.to_wire())
            t.bucket.take(upto - f.asked, t.now())
            f.asked, f.asked_any = upto, True

    def _pump(self, out: Out) -> None:
        if self.ended:
            return
        self._serve(out)
        self._ask(out)


def _of(f: Fetch, sha256: str, audio: str, kind: str) -> bool:
    """Whether a part or a none is of what fetch `f` asks."""
    return (sha256, audio, kind) == (
        f.want.sha256,
        (f.want.hash or "") if f.want.song else "",
        f.kind,
    )


# ---------- the frames out


class Mux:
    """One connection's frames out, the log's and the transfer's, in an order the wire takes: the
    log's large entry's data frames, which it streams across its pumps, go as the bucket lets
    them, and the transfer's parts (each a message and its data, whole) wait while the log owes
    data. `received` counts the log's data frames that came against the bucket."""

    def __init__(self, bucket: Bucket, clock: Clock) -> None:
        self.bucket, self.clock = bucket, clock
        self.owed = 0  # data the log's last named entry still owes
        self._log: deque[Message | Data] = deque()
        self._units: deque[list[Message | Data]] = deque()

    def log(self, items: Iterable[Message | Data]) -> list[Message | Data]:
        self._log.extend(items)
        return self.pump()

    def transfer(self, items: Iterable[Message | Data]) -> list[Message | Data]:
        unit: list[Message | Data] = []
        owed = 0
        for item in items:
            unit.append(item)
            if isinstance(item, Data):
                owed -= len(item.chunk)
            elif "data" in item:
                owed = item["data"]
            if owed <= 0:
                self._units.append(unit)
                unit, owed = [], 0
        if unit:  # pragma: no cover - the exchange gives each part whole
            self._units.append(unit)
        return self.pump()

    def received(self, chunk: bytes) -> None:
        """A data frame of the log's came: it counts against the one limit."""
        self.bucket.take(len(chunk), self.clock.monotonic())

    def pump(self) -> list[Message | Data]:
        out: list[Message | Data] = []
        now = self.clock.monotonic()
        while self._log:
            item = self._log[0]
            if isinstance(item, Data):
                if self.bucket.wait(now) > 0:
                    break
                self.bucket.take(len(item.chunk), now)
                self.owed -= len(item.chunk)
            elif "data" in item:
                self.owed = item["data"]
            out.append(self._log.popleft())
        while self._units and self.owed <= 0 and not self._log:
            out += self._units.popleft()
        return out

    def deadline(self) -> float | None:
        """When the log's next data frame may go; None when nothing waits on the bucket."""
        if self._log and isinstance(self._log[0], Data):
            now = self.clock.monotonic()
            return now + self.bucket.wait(now)
        return None


# ---------- the edges: the files on a real disk


def kind_of(path: str) -> str:
    """A song's kind by its extension (R2.2), for where its audio is; "other" for any other."""
    return EXTENSIONS.get(os.path.splitext(path)[1].lower(), "other")


def blobs_dir(root: str) -> str:
    """Where a root keeps the pictures entries name: `<root>/.musikata/sync/blobs`."""
    return os.path.join(store.sync_dir(root), "blobs")


def _sha256(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError as e:
        log.warning("couldn't read %s: %s", path, e)
        return None


def _copy(src: Any, dst: Any, n: int) -> None:
    while n > 0:
        chunk = src.read(min(n, scanner.CHUNK))
        if not chunk:
            raise OSError(f"cut short by {n} bytes")
        dst.write(chunk)
        n -= len(chunk)


def _binned_is(b: apply.Binned, audio: str | None, sha256: str) -> bool:
    """Whether a file in the trash is of a hash: a song's by its audio, any other's whole."""
    return b.hash == audio if audio else (b.hash is None and b.sha256 == sha256)


class DiskFiles:
    """The receiver's waiting files on a real disk (`Files`): beside each file's place, and in
    `blobs/` for pictures."""

    def __init__(self, root: str) -> None:
        self.root = root

    def path(self, want: Want) -> str:
        if want.kind == PICTURE:
            return os.path.join(blobs_dir(self.root), want.sha256 + WAITING)
        return scanner.full_path(self.root, waiting_path(want.path))

    def waiting(self, step: apply.Step, transfers: Transfers) -> str | None:
        """The full path of a batch step's fetched bytes, whole and checked (`apply.Folder`'s
        `waiting`); None while not."""
        if step.file is None or not transfers.ready(step.dest, step.file.sha256):
            return None
        return scanner.full_path(self.root, waiting_path(step.dest))

    def held(self, want: Want) -> int | None:
        try:
            return os.stat(self.path(want)).st_size
        except OSError:
            return None

    def write(self, want: Want, at: int, chunk: bytes) -> bool:
        path = self.path(want)
        if store.folder_gone(self.root):  # the drive away: nothing made in its place (R2.10)
            log.warning("couldn't write %s: its music folder isn't there", path)
            return False
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
            with os.fdopen(fd, "r+b") as f:
                if os.fstat(f.fileno()).st_size < at:
                    return False
                f.seek(at)
                f.write(chunk)
        except OSError as e:
            log.warning("couldn't write %s: %s", path, e)
            return False
        return True

    def check(self, want: Want) -> str | None:
        return _sha256(self.path(want))

    def audio(self, want: Want) -> str | None:
        try:
            return scanner.audio_hash(self.path(want), kind_of(want.path))
        except OSError as e:
            log.warning("couldn't read %s: %s", self.path(want), e)
            return None

    def splice(self, want: Want, start: int, end: int, size: int) -> bool:
        """The bytes outside the sender's audio, in the waiting file, written around this copy's
        own audio into a temporary file beside it, which then takes the waiting file's place."""
        waiting, own = self.path(want), scanner.full_path(self.root, want.path)
        tmp = waiting + ".musikata-tmp"
        try:
            with open(own, "rb") as o:
                o_size = os.fstat(o.fileno()).st_size
                o_start, o_end = scanner.audio_range(o, o_size, kind_of(want.path))
                if o_end - o_start != end - start:
                    return False
                with open(waiting, "rb") as w, open(tmp, "wb") as t:
                    _copy(w, t, start)
                    o.seek(o_start)
                    _copy(o, t, o_end - o_start)
                    _copy(w, t, size - end)
            os.replace(tmp, waiting)
        except OSError as e:
            log.warning("the outside change of %s couldn't be spliced: %s", want.path, e)
            with contextlib.suppress(OSError):
                os.remove(tmp)
            return False
        return True

    def restore(self, want: Want) -> bool:
        """The first file `trashed.json` keeps of the want's hash copied from the trash into its
        waiting file (copied: the trash keeps it, nothing lost); the caller checks its hash."""
        for b in apply.load_binned(self.root):
            if not _binned_is(b, want.hash if want.song else None, want.sha256):
                continue
            path = self.path(want)
            if store.folder_gone(self.root):
                return False
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.copyfile(b.trash, path)
            except OSError as e:
                log.warning("%s couldn't be taken from the trash: %s", want.path, e)
                continue
            return True
        return False

    def drop(self, want: Want) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.remove(self.path(want))

    def done(self, want: Want) -> None:
        if want.kind == PICTURE:
            os.replace(self.path(want), os.path.join(blobs_dir(self.root), want.sha256))

    def listing(self) -> list[tuple[bool, str]]:
        out: list[tuple[bool, str]] = []
        own = os.path.join(self.root, scanner.OWN)
        for folder, dirs, names in os.walk(self.root):
            if os.path.normcase(folder) == os.path.normcase(own):
                dirs.clear()
                continue
            rel = os.path.relpath(folder, self.root).replace(os.sep, "/")
            for name in names:
                place = place_of(name if rel == "." else f"{rel}/{name}")
                if place is not None:
                    out.append((False, place))
        with contextlib.suppress(OSError):
            for name in os.listdir(blobs_dir(self.root)):
                sha = name.removesuffix(WAITING)
                if name.endswith(WAITING) and _HEX64.fullmatch(sha):
                    out.append((True, sha))
        return sorted(out)

    def space(self) -> tuple[int, int]:
        usage = shutil.disk_usage(self.root)
        return usage.total, usage.free

    def blobs(self) -> list[str]:
        """The pictures kept in `blobs/`, by hash."""
        try:
            names = os.listdir(blobs_dir(self.root))
        except OSError:
            return []
        return sorted(n for n in names if _HEX64.fullmatch(n))

    def remove_blobs(self, shas: Iterable[str]) -> None:
        for sha in shas:
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(blobs_dir(self.root), sha))


class DiskSource:
    """The sender's files on a real disk (`Source`): a song by the audio hash its record row holds,
    any other file by its whole hash (`rows`: the record's, by path), its whole hash worked out
    as it is offered (kept while its size and time stay); a picture from `blobs/`, checked against
    its name, or from a file that holds it (`picture`, the tags' reader: its bytes, or None)."""

    def __init__(
        self,
        root: str,
        rows: Callable[[], Mapping[str, Row]],
        picture: Callable[[str], bytes | None] = lambda sha: None,
    ) -> None:
        self.root, self._rows, self._picture = root, rows, picture
        self._wholes: dict[tuple[str, int, int], str] = {}

    def find(self, ask: Ask) -> Held | None:
        if ask.kind == PICTURE:
            return self._find_picture(ask.sha256)
        rows = self._rows()
        if ask.hash:
            paths = sorted(p for p, r in rows.items() if r.hash == ask.hash)
        else:
            paths = sorted(p for p, r in rows.items() if r.hash is None and r.sha256 == ask.sha256)
        if ask.path in paths:
            paths.remove(ask.path)
            paths.insert(0, ask.path)
        for p in paths:
            full = scanner.full_path(self.root, p)
            try:
                st = os.stat(full)
                start, end = 0, st.st_size
                if ask.kind == OUTSIDE:
                    with open(full, "rb") as f:
                        start, end = scanner.audio_range(f, st.st_size, kind_of(p))
            except OSError:
                continue
            whole = self._whole(p, full, st.st_size, st.st_mtime_ns)
            if whole is None or (not ask.hash and whole != ask.sha256):
                continue  # unreadable, or changed since the record: not the file asked
            return Held(p, st.st_size, whole, st.st_mtime_ns // 1_000_000, start, end)
        return self._from_trash(ask)

    def _from_trash(self, ask: Ask) -> Held | None:
        """A file this copy moved to its trash, of the ask's hash alone (decision 2 of Dec 12)."""
        for b in apply.load_binned(self.root):
            if not _binned_is(b, ask.hash or None, ask.sha256):
                continue
            try:
                st = os.stat(b.trash)
                start, end = 0, st.st_size
                if ask.kind == OUTSIDE:
                    with open(b.trash, "rb") as f:
                        start, end = scanner.audio_range(f, st.st_size, kind_of(b.path))
            except OSError:
                continue
            whole = self._whole(b.trash, b.trash, st.st_size, st.st_mtime_ns)
            if whole is None or (not ask.hash and whole != ask.sha256):
                continue
            mtime = st.st_mtime_ns // 1_000_000
            return Held(b.trash, st.st_size, whole, mtime, start, end, trash=True)
        return None

    def _full(self, held: Held) -> str:
        return held.where if held.trash else scanner.full_path(self.root, held.where)

    def _whole(self, path: str, full: str, size: int, mtime_ns: int) -> str | None:
        key = (path, size, mtime_ns)
        if key not in self._wholes:
            whole = _sha256(full)
            if whole is None:
                return None
            if len(self._wholes) >= 4096:
                self._wholes.clear()
            self._wholes[key] = whole
        return self._wholes[key]

    def _find_picture(self, sha: str) -> Held | None:
        data = None
        with contextlib.suppress(OSError), open(os.path.join(blobs_dir(self.root), sha), "rb") as f:
            data = f.read()
        if data is None or hashlib.sha256(data).hexdigest() != sha:
            data = self._picture(sha)
        if data is None or hashlib.sha256(data).hexdigest() != sha:
            return None
        return Held(sha, len(data), sha, data=data)

    def look(self, held: Held) -> tuple[int, int] | None:
        try:
            st = os.stat(self._full(held))
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns // 1_000_000

    def read(self, held: Held, at: int, n: int) -> bytes | None:
        try:
            with open(self._full(held), "rb") as f:
                f.seek(at)
                return f.read(n)
        except OSError as e:
            log.warning("couldn't read %s: %s", held.where, e)
            return None
