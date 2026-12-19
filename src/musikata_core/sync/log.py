"""The sync log (A8.10, R20.13): its entries, each log identity's chain of them, what a copy holds,
what it sends another for the other's `have`, forks, entries of a newer format held, the drop rule,
and entries past a message streamed in data frames. Plain data in and out, no file, network or
clock: the files are `store`'s (behind Keeper), the connection `session`'s, the time passed in.

    entry = log.make(computer, now_ms, "tags", "Year on 1 song", changes)   # this copy's next
    keeper.keep(entry); log.add(entry, now_ms); log.mark_applied(entry.log, entry.n)
    exchange = Exchange(log, keeper, clock, other)   # one per ready `sync` connection
    out = exchange.start()                           # `have`, whole
    out = exchange.receive(items)                    # the session's LogReceived items of one step
    out = exchange.pump()                            # the log grew elsewhere: tell and send
    log.drops(members, now_ms) / log.drop(identity, upto)

**An entry** is a JSON object whose bytes are its **canonical** JSON: no space outside strings,
text as itself (not `\\u` escapes but those JSON needs), numbers as Python writes them, its fields
in the order written (A8.10's example's); its bytes are those of `json.dumps(obj,
ensure_ascii=False, separators=(",", ":"))`, so an entry carried whole inside a message comes out
the same bytes, and its **fingerprint**, their SHA-256, is the same on every copy. That form is
fixed for every format, a newer one's included: an entry carried whole is made again from its
parsed JSON (`from_object`), so one written otherwise would change its bytes on the way. Bytes that
aren't canonical aren't an entry. Entries aren't signed: A8.10 has a fingerprint vouch for its log
up to it (`prev`), and only a proved member's connection carries them (A8.6). Every format reads
the envelope, `format`, `log` (a UUID in lower case), `n` (from 1), `prev` (the fingerprint of the
entry before it, `NONE` for the first) and `kind`, and a cluster's entry's `record` (A8.9: carried
unchanged, applied by every version); the rest (`computer`, `name` in an entry that places a file,
`time`, `seen`, `description`, `changes`) only up to this format. Fields and kinds this version
doesn't know are kept: the bytes are kept and passed on as they came.

**A chain** per log identity: its entries numbered from one, each `prev` the fingerprint of the one
before. A copy holds a prefix of it from its **base** (0, or the last entry dropped, or where a
snapshot started it) to its highest. An entry offered (`check`) is NEW (the next, its `prev` right),
a DUPLICATE (held, the same bytes: passed by), OLD (dropped here already: passed by), a GAP (past
the next: it waits, and comes again), or a FORK (another entry at a number held, or a `prev` that
isn't the entry before: two folders writing one identity), whose chain here is kept and the other
refused (`forks`). An entry of a newer format is held, and neither it nor any later entry of its log
is applied (`applicable`); a cluster's entry is applied all the same (its `record`, which `cluster`
checks). This copy makes an entry of its own log only while it holds all it made of it
(`own_cut`): one whose latest files were lost waits for the others to send them back.

**Across restarts** (`restore`): a log is held from the base its marks name, or, when the entry
after it isn't there but a later one is and this copy applied everything before that one (marks
lost, or saved before a drop), from that entry, its `prev` the base. An entry the marks don't cover
is marked ahead from its `time` against when its file was written.

**The exchange** (one per connection): each side says `have` whole once ready (what it holds of each
log and has applied), then for the logs that change as it stores and applies entries, with `got`,
what it received that counts: entry bytes, and each `have` that lists logs (`wire.Have.counted`, a
bound on its bytes). Each sends, once it has the other's whole `have`, the entries the other lacks,
oldest first per log; entries and `have`s alike (the whole one's parts included) go at most WINDOW
past what the other said it got, so what waits to be sent stays within A8.6's 4 MiB, and what waits
to be said is said, its latest, as the other says it got more. A `have` that says only `got` isn't
counted and is never held back, so neither side waits on the other's word. A `have` whose
fingerprint differs from this copy's at that `n` is a fork; one that applied less than the first
entry kept here is **too far behind** (TooFar: it is compared back in, A8.12, and sent the log again
once a later `have` says it caught up past that entry), and one whose `first` is past what this copy
holds and applied says this copy is (Behind). A copy that applied more of a log than it holds (its
files lost) takes it again from the other's first entry kept. An entry whose message would pass 1
MiB is sent named, its bytes in data frames from where the receiver's waiting file stops (`have`'s
`waiting`: those of entries it can take next), which the receiver writes as they come when its log
can take the entry next (`Log.takes`; else they are passed by) and checks against the fingerprint
once whole. An entry the other sent that can't be kept here (not stored, its waiting file not
written, its bytes not its fingerprint) closes the connection (Broken): the other has moved past it,
and the next connection sends it again. A held entry this side can't send (its file can't be read,
its bytes aren't its fingerprint, or it is past MAX_ENTRY, which `make` refuses) stops its log on
this connection, said (Stuck).

**Dropping** (A8.10): an entry is stable when every member but this copy has said it has applied it
(in a `have`'s `applied`, or in an entry it made, by its `seen`) at a moment after which this copy
has applied everything that member then had, of the same chains (its **witness**: the fingerprint a
`have` gives of its highest, an entry its own, matching this copy's); anything still to come was
made after it. Holding isn't having applied: a member holding an entry of a newer format, or
applying behind storing, makes its next change without it. A log forked here is never stable. Stable
entries are dropped, and so is an entry stored here a year ago or more (by this copy's clock, never
earlier than the store before it: `stored`, kept beside the log) that a member has said it holds,
but never one this copy hasn't applied (its change would be lost); always a prefix of a log, so the
chain stays whole. An entry whose `time` is more than 5 minutes past this copy's clock when it is
stored is marked **ahead**."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from musikata_core.clock import Clock
from musikata_core.sync import keys, wire
from musikata_core.sync.wire import Data, Message

FORMAT = 1  # the entries this version writes and reads whole
NONE = "0" * 64  # the `prev` of a log's first entry
MAX_N = wire.MAX_N
MAX_ENTRY = wire.MAX_ENTRY
INLINE_MAX = wire.MAX_JSON - len(b'{"type":"entry","entry":}')  # an entry carried whole at most
WINDOW = 2 << 20  # entry bytes sent past what the other said it got
HAVE_CHUNK = 2000  # logs one `have` lists (wire takes up to 4,096)
AHEAD_MS = 5 * 60 * 1000  # an entry this far past the receiver's clock is marked ahead
YEAR_MS = 365 * 24 * 60 * 60 * 1000
DAY_MS = 24 * 60 * 60 * 1000  # entries stored in one day share a mark of when
MAX_WITNESSES = 64  # each member's witnesses not yet satisfied, kept
MAX_KIND = 64
MAX_NAME = 255  # bytes of UTF-8: a display name, as the cluster's records cut it
MAX_TIME = 32535215999999  # 3000-12-31 23:59:59.999 UTC, as the cluster's records allow

# the kinds of A8.10, spelled as every log already written has them (`colour`, British)
TAGS, FILE, REPLACE, OUTSIDE, MOVE, TRASH, MISSING = (
    "tags", "file", "replace", "outside", "move", "trash", "missing"
)  # fmt: skip
EXCLUDE, INCLUDE, RATING, DISMISS, RESTORE, SETTINGS = (
    "exclude", "include", "rating", "dismiss", "restore", "settings"
)  # fmt: skip
PLAYLIST, RULE, ALLOW, COLOR, DIFFERS, SETTLE, UNSETTLE = (
    "playlist", "rule", "allow", "colour", "differs", "settle", "unsettle"
)  # fmt: skip
FOUNDING, INTRODUCTION, REMOVAL, NAME = keys.FOUNDING, keys.INTRODUCTION, keys.REMOVAL, keys.NAME
CLUSTER_KINDS = frozenset({FOUNDING, INTRODUCTION, REMOVAL, NAME})  # each carries a `record`
PLACING = frozenset({FILE, REPLACE, MOVE})  # each carries its author's display name
KINDS = frozenset(
    {TAGS, FILE, REPLACE, OUTSIDE, MOVE, TRASH, MISSING, EXCLUDE, INCLUDE, RATING, DISMISS}
    | {RESTORE, SETTINGS, PLAYLIST, RULE, ALLOW, COLOR, DIFFERS, SETTLE, UNSETTLE}
    | CLUSTER_KINDS
)

# what `check` says of an entry offered
NEW, DUPLICATE, OLD, GAP, FORK = "new", "duplicate", "old", "gap", "fork"

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_LOWER64 = re.compile(r"[0-9a-f]{64}")  # an entry's `prev`: one entry, one byte form
_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.([0-9]{3})Z"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class EntryError(ValueError):
    """Bytes that aren't an entry: not canonical JSON, or a field missing, of another type or out of
    range. The text says why."""


class OwnLogCut(ValueError):
    """This copy's own log is held to less than it made (its files lost or broken since): its next
    entry would fork the log the others hold. It waits until the others send the rest back
    (`Log.own_cut`)."""


# ---------- an entry


def canonical(obj: Mapping[str, Any]) -> bytes:
    """An entry's bytes: its JSON as `wire` writes a message's, so a message carries it whole."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def iso(ms: int) -> str:
    """A time in UTC milliseconds as an entry writes it: `2026-12-10T20:45:12.120Z`."""
    t = _EPOCH + timedelta(milliseconds=ms)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ms % 1000:03d}Z"


def _ms(text: object) -> int:
    if not isinstance(text, str) or not (m := _TIME.fullmatch(text)):
        raise EntryError("time isn't a time as 2026-12-10T20:45:12.120Z")
    year, month, day, hour, minute, second, milli = (int(g) for g in m.groups())
    try:
        t = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError:
        raise EntryError(f"time isn't a date: {text}") from None
    ms = (t - _EPOCH) // timedelta(milliseconds=1) + milli
    if not 0 <= ms <= MAX_TIME:
        raise EntryError("time before 1970 or after 3000")
    return ms


def _twice(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise EntryError("a field twice")
    return out


def _not_json(name: str) -> float:
    raise EntryError(f"{name} isn't JSON")


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise EntryError(f"{text} is out of range")
    return value


@dataclass(frozen=True, eq=False)
class Entry:
    """An entry: its bytes, and what every version reads of it (the envelope; a cluster's entry's
    record) and what this one reads of a format it knows (None for a newer one's)."""

    data: bytes
    obj: Mapping[str, Any] = field(repr=False)
    format: int
    log: str
    n: int
    prev: str
    kind: str
    fingerprint: str
    computer: str | None = None
    time: int | None = None
    seen: Mapping[str, int] | None = None
    record: Mapping[str, Any] | None = None

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Entry) and other.data == self.data

    def __hash__(self) -> int:
        return hash(self.data)

    @property
    def readable(self) -> bool:
        """Whether this version reads it whole (its format, or an older one), and may apply it."""
        return self.format <= FORMAT

    @property
    def known(self) -> bool:
        """Whether this version knows its kind (one it doesn't is kept, and passed by)."""
        return self.kind in KINDS


def read(data: bytes) -> Entry:
    """Bytes as an entry; EntryError when they aren't one."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise EntryError("not UTF-8") from None
    if wire.depth(text) > wire.MAX_DEPTH - 1:  # carried inside a message, one deeper
        raise EntryError(f"nested past {wire.MAX_DEPTH - 1}")
    try:
        obj = json.loads(
            text, object_pairs_hook=_twice, parse_constant=_not_json, parse_float=_finite
        )
    except EntryError:
        raise
    except ValueError:
        raise EntryError("not JSON") from None
    if not isinstance(obj, dict):
        raise EntryError("not a JSON object")
    try:
        same = canonical(obj) == data
    except UnicodeEncodeError:  # a lone surrogate escaped: no text UTF-8 can carry
        raise EntryError("not UTF-8") from None
    if not same:
        raise EntryError("not canonical JSON (spaces, escapes or numbers written otherwise)")
    return _entry(obj, data)


def from_object(obj: Mapping[str, Any]) -> Entry:
    """An entry a message carried whole (`wire` read its JSON); EntryError when it isn't one."""
    try:
        data = canonical(obj)
    except (ValueError, UnicodeEncodeError) as e:  # pragma: no cover - wire read it as JSON
        raise EntryError(f"not JSON: {e}") from None
    if wire.depth(data.decode()) > wire.MAX_DEPTH - 1:  # pragma: no cover - inside a message
        raise EntryError(f"nested past {wire.MAX_DEPTH - 1}")
    return _entry(obj, data)


def _int(obj: Mapping[str, Any], name: str, low: int, high: int = MAX_N) -> int:
    value = obj.get(name)
    if type(value) is not int or not low <= value <= high:
        raise EntryError(f"{name} isn't a number from {low} to {high}")
    return value


def _text(obj: Mapping[str, Any], name: str, most: int) -> str:
    value = obj.get(name)
    if not isinstance(value, str) or not value or len(value.encode()) > most:
        raise EntryError(f"{name} isn't text of 1 to {most} bytes")
    if wire.clean(value, len(value)) != value:
        raise EntryError(f"{name} holds a control or bidi character")
    return value


def _uuid(obj: Mapping[str, Any], name: str) -> str:
    value = obj.get(name)
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise EntryError(f"{name} isn't a UUID in lower case")
    return value


def _fp(obj: Mapping[str, Any], name: str) -> str:
    """A fingerprint in lower case only: in upper case the same entry would have other bytes, and
    another fingerprint (a fork, once both travel)."""
    value = obj.get(name)
    if not isinstance(value, str) or not _LOWER64.fullmatch(value):
        raise EntryError(f"{name} isn't 32 bytes in hexadecimal, in lower case")
    return value


def _entry(obj: Mapping[str, Any], data: bytes) -> Entry:
    fmt = _int(obj, "format", 1)
    log, n, prev = _uuid(obj, "log"), _int(obj, "n", 1), _fp(obj, "prev")
    if (n == 1) != (prev == NONE):
        raise EntryError("prev is all zeros for the first entry, and only for it")
    kind = _text(obj, "kind", MAX_KIND)
    record = None
    if kind in CLUSTER_KINDS:  # read by every version (A8.9)
        record = obj.get("record")
        if not isinstance(record, dict) or record.get("kind") != kind:
            raise EntryError(f"a {kind} entry's record isn't a {kind} record")
    out = Entry(data, obj, fmt, log, n, prev, kind, fingerprint(data), record=record)
    if fmt > FORMAT:
        return out
    computer, time = _uuid(obj, "computer"), _ms(obj.get("time"))
    seen = obj.get("seen")
    if not isinstance(seen, dict) or not all(
        _UUID.fullmatch(k) and type(v) is int and 0 <= v <= MAX_N for k, v in seen.items()
    ):
        raise EntryError("seen isn't each log's identity to a number")
    if not isinstance(obj.get("description"), str):
        raise EntryError("description isn't text")
    if not isinstance(obj.get("changes"), list):
        raise EntryError("changes isn't a list")
    if kind in PLACING or "name" in obj:
        _text(obj, "name", MAX_NAME)
    return Entry(data, obj, fmt, log, n, prev, kind, out.fingerprint, computer, time, seen, record)


def make(
    log: str,
    n: int,
    prev: str,
    computer: str,
    time: int,
    seen: Mapping[str, int],
    kind: str,
    description: str,
    changes: Iterable[Any] = (),
    *,
    name: str | None = None,
    record: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> Entry:
    """An entry, its fields in A8.10's order (`name` for one that places a file, `record` for a
    cluster's, and `extra`, fields a later version adds, last). EntryError when it isn't one, or
    when its bytes are past MAX_ENTRY, which no copy could take: the writer splits such a save.
    `name`, this computer's display name, is cleaned first (`clean_name`): a save is never lost for
    its author's name."""
    obj: dict[str, Any] = {"format": FORMAT, "log": log, "n": n, "prev": prev}
    obj["computer"] = computer
    if name is not None:
        obj["name"] = clean_name(name)
    obj |= {"time": iso(time), "seen": dict(sorted(seen.items())), "kind": kind}
    obj |= {"description": description, "changes": list(changes)}
    if record is not None:
        obj["record"] = dict(record)
    obj |= dict(extra or {})
    data = canonical(obj)
    if len(data) > MAX_ENTRY:
        raise EntryError(
            f"{len(data)} bytes, past {MAX_ENTRY}: the writer splits a save this large (A8.10)"
        )
    return read(data)


def clean_name(name: str) -> str:
    """A display name as an entry carries it: its control and bidi characters taken out, cut to
    MAX_NAME bytes of UTF-8 at a character's end. A name nothing is left of stays empty, and `make`
    refuses it (the session refuses a blank display name before any is used)."""
    return wire.clean(name, len(name)).encode()[:MAX_NAME].decode(errors="ignore")


def records_of(entries: Iterable[Entry]) -> list[Mapping[str, Any]]:
    """The cluster's records the entries carry, whatever their format, for `cluster.Records.add`
    (A8.9: read and applied by every version, even while the log's other entries wait)."""
    return [e.record for e in entries if e.record is not None]


# ---------- what a copy holds


@dataclass
class Chain:
    """What a copy holds of one log identity: the entries from `base + 1` to `highest` (their
    fingerprints, in order), the base's fingerprint, the first one of a newer format, when each
    run of them was stored here (`[first, last, from_ms, to_ms]`, a run a day at most), and those
    marked ahead."""

    identity: str
    base: int = 0
    base_fp: str = NONE
    fps: list[str] = field(default_factory=list)
    newer: int | None = None
    stored: list[list[int]] = field(default_factory=list)
    ahead: set[int] = field(default_factory=set)

    @property
    def highest(self) -> int:
        return self.base + len(self.fps)

    def fingerprint_at(self, n: int) -> str | None:
        """The fingerprint of entry `n`, held or the base; None for one not held."""
        if n == self.base:
            return self.base_fp
        if self.base < n <= self.highest:
            return self.fps[n - self.base - 1]
        return None

    def stored_at(self, n: int) -> int | None:
        """When entry `n` was stored here at the latest (its run's last store), or None."""
        return next((r[3] for r in self.stored if r[0] <= n <= r[1]), None)

    def _store(self, n: int, ms: int) -> None:
        """Entry `n` stored at `ms`, never earlier than the run before it: a clock set back can't
        age an entry toward the year rule."""
        last = self.stored[-1] if self.stored else None
        if last is not None:
            ms = max(ms, last[3])
        if last is not None and last[1] == n - 1 and ms - last[2] < DAY_MS:
            last[1], last[3] = n, ms
        else:
            self.stored.append([n, n, ms, ms])

    def _rebase(self, n: int, fp: str) -> None:
        """Held from `n` on, its fingerprint `fp`, what was held below passed by."""
        self.base, self.base_fp, self.fps = n, fp, []
        self.newer, self.stored, self.ahead = None, [], set()


@dataclass(frozen=True)
class Fork:
    """Two folders writing one log identity (A8.10): where it was found, and from whom."""

    log: str
    n: int
    other: str  # the computer whose entry or `have` showed it


@dataclass(frozen=True)
class Added:
    """An entry taken: whether it was marked ahead."""

    entry: Entry
    ahead: bool = False


@dataclass
class _Witness:
    """What a member had applied of each log when it said so, and where it said it, its chain's
    fingerprint at an `n` (a `have`'s highest, an entry's own), which this copy's must match."""

    applied: dict[str, int]
    chains: dict[str, tuple[int, str]]


@dataclass
class _Witnesses:
    """One member's witnesses not yet satisfied; `covered`, each log's highest of those this copy
    has applied everything of, on the same chain; `said`, each log's highest `n` it said it holds
    (the year rule drops nothing no member holds)."""

    covered: dict[str, int] = field(default_factory=dict)
    waiting: list[_Witness] = field(default_factory=list)
    said: dict[str, int] = field(default_factory=dict)


class Log:
    """What this copy holds of every log, what it has applied, its forks and its witnesses. `own`
    is this folder's log identity, whose entries this copy makes."""

    def __init__(self, own: str) -> None:
        self.own = own
        self.chains: dict[str, Chain] = {}
        self.applied: dict[str, int] = {}
        self.forks: dict[str, Fork] = {}
        self._witnesses: dict[str, _Witnesses] = {}

    # ----- reading

    def chain(self, identity: str) -> Chain:
        return self.chains.get(identity) or Chain(identity)

    def highest(self, identity: str) -> int:
        return self.chain(identity).highest

    def fingerprint_at(self, identity: str, n: int) -> str | None:
        return self.chain(identity).fingerprint_at(n)

    def have(self) -> list[wire.Held]:
        """What this copy holds and has applied of each log, in order of identity: what `have`
        says."""
        out = []
        for identity in sorted(self.chains):  # each held from 1 on at least (`begin`, `add`)
            c = self.chains[identity]
            first = c.base + 1 if c.base else None
            fp = c.fps[-1] if c.fps else c.base_fp
            applied = self.applied.get(identity, 0)
            out.append(wire.Held(identity, c.highest, fp, first, applied))
        return out

    def held(self) -> Iterator[tuple[str, int, str]]:
        """Every entry held: its log, number and fingerprint."""
        for identity, c in self.chains.items():
            for i, fp in enumerate(c.fps):
                yield identity, c.base + 1 + i, fp

    # ----- taking

    def check(self, entry: Entry) -> str:
        """What `entry` is to this copy: NEW, DUPLICATE, OLD, GAP or FORK. One past the next of a
        log this copy has applied up to the one before it is NEW: the files of entries it applied
        were lost, and the log is held again from it (`add`)."""
        c = self.chain(entry.log)
        held = c.fingerprint_at(entry.n)
        if entry.n < c.base:
            return OLD
        if held is not None:
            return DUPLICATE if held == entry.fingerprint else FORK
        if entry.n > c.highest + 1:
            return NEW if self._lost(c, entry.n) else GAP
        return NEW if entry.prev == c.fingerprint_at(c.highest) else FORK

    def takes(self, identity: str, n: int) -> bool:
        """Whether an entry numbered `n` of a log can be NEW here (`check`, before its bytes are
        read): the next, or past it following what this copy applied."""
        c = self.chain(identity)
        return n == c.highest + 1 or self._lost(c, n)

    def _lost(self, c: Chain, n: int) -> bool:
        """Whether entry `n` follows what this copy applied though it holds less of it."""
        return c.highest < n - 1 <= self.applied.get(c.identity, 0)

    def add(self, entry: Entry, stored_ms: int) -> Added:
        """A NEW entry (`check`) taken, stored here at `stored_ms` by this copy's clock: marked
        ahead when its time is more than 5 minutes past it; its author's witness kept."""
        c = self.chains.setdefault(entry.log, Chain(entry.log))
        if self._lost(c, entry.n):
            c._rebase(entry.n - 1, entry.prev)
        if entry.n != c.highest + 1:
            raise ValueError(f"{entry.log} {entry.n} isn't the next of {c.highest}")
        c.fps.append(entry.fingerprint)
        c._store(entry.n, stored_ms)
        if not entry.readable and c.newer is None:
            c.newer = entry.n
        ahead = entry.time is not None and entry.time - stored_ms > AHEAD_MS
        if ahead:
            c.ahead.add(entry.n)
        if entry.computer is not None and entry.seen is not None:
            seen = dict(entry.seen)
            seen[entry.log] = max(seen.get(entry.log, 0), entry.n)
            self.witness(entry.computer, seen, {entry.log: (entry.n, entry.fingerprint)})
        return Added(entry, ahead)

    def fork(self, identity: str, n: int, other: str) -> Fork:
        """A fork found: the first one kept for its log."""
        return self.forks.setdefault(identity, Fork(identity, n, other))

    def begin(self, identity: str, n: int, fp: str) -> None:
        """A log held from `n` on, its fingerprint `fp` (a snapshot's start, A8.10), when this copy
        holds none of it yet."""
        if self.highest(identity) or n < 1:
            raise ValueError(f"{identity} is held already, or {n} isn't an entry's number")
        self.chains[identity] = Chain(identity, n, fp.lower())
        self.applied[identity] = max(self.applied.get(identity, 0), n)

    # ----- making this copy's own

    def seen(self) -> dict[str, int]:
        """What this copy has applied of each log: an entry's `seen`."""
        return {k: v for k, v in self.applied.items() if v}

    def own_cut(self) -> bool:
        """Whether this copy holds less of its own log than it made (applied): its files of the
        latest were lost or broken, and the others may hold them. It makes nothing until they are
        sent back, or its next entry would fork the log (A8.12 says when the folder takes a fresh
        log identity instead)."""
        return self.highest(self.own) < self.applied.get(self.own, 0)

    def make(
        self,
        computer: str,
        time: int,
        kind: str,
        description: str,
        changes: Iterable[Any] = (),
        **fields: Any,
    ) -> Entry:
        """This copy's next entry, in its own log, `seen` what it has applied. OwnLogCut while it
        holds less of its own log than it made (`own_cut`)."""
        if self.own_cut():
            made = self.applied[self.own]
            raise OwnLogCut(f"{self.own} is held to {self.highest(self.own)} of {made} made here")
        c = self.chain(self.own)
        prev = c.fingerprint_at(c.highest)
        assert prev is not None
        seen = self.seen() | {self.own: c.highest}
        return make(
            self.own,
            c.highest + 1,
            prev,
            computer,
            time,
            seen,
            kind,
            description,
            changes,
            **fields,
        )

    # ----- applying

    def applicable(self, identity: str) -> range:
        """The entries of a log this copy may apply next, in order: those after the last applied,
        up to the first of a newer format."""
        c = self.chain(identity)
        last = c.highest if c.newer is None else c.newer - 1
        return range(max(self.applied.get(identity, 0), c.base) + 1, last + 1)

    def mark_applied(self, identity: str, n: int) -> None:
        self.applied[identity] = max(self.applied.get(identity, 0), n)

    def newer(self) -> dict[str, int]:
        """The logs held at a newer format, each at its first such entry: that computer's
        changes wait ("Desktop has a newer version", R20.13)."""
        return {k: c.newer for k, c in self.chains.items() if c.newer is not None}

    # ----- dropping

    def witness(
        self,
        member: str,
        applied: Mapping[str, int],
        chains: Mapping[str, tuple[int, str]] | None = None,
    ) -> None:
        """A member said what it has applied of each log (in a `have`, or by an entry's `seen`)
        and, where it can, its chain's fingerprint at an `n` (`chains`): a witness for the drop
        rule. A log forked here is left out."""
        w = self._witnesses.setdefault(member, _Witnesses())
        chains = {k: v for k, v in (chains or {}).items() if k not in self.forks}
        applied = {k: v for k, v in applied.items() if v and k not in self.forks}
        for k, n in [*applied.items(), *((k, n) for k, (n, _) in chains.items())]:
            w.said[k] = max(w.said.get(k, 0), n)
        w.waiting.append(_Witness(applied, chains))
        if len(w.waiting) > MAX_WITNESSES:  # the oldest, satisfied first, kept, and the latest
            del w.waiting[-2]

    def said(self, member: str, identity: str) -> int:
        """The most a member has said it applied of a log (its witnesses), 0 when nothing."""
        w = self._witnesses.get(member)
        return w.said.get(identity, 0) if w is not None else 0

    def _satisfied(self, witness: _Witness) -> bool:
        """Whether this copy has applied all the witness says, on the same chains: a log forked
        here left out, a fingerprint at an `n` dropped here taken as it is."""
        for k, v in witness.applied.items():
            if k in self.forks:
                continue
            if self.applied.get(k, 0) < v:
                return False
            if k not in witness.chains:
                continue
            n, fp = witness.chains[k]
            c = self.chain(k)
            if n >= c.base and c.fingerprint_at(n) != fp:  # another chain, or not held yet
                return False
        return True

    def _fold(self, w: _Witnesses) -> None:
        """The witnesses this copy has now applied everything of, folded into `covered`."""
        waiting = []
        for witness in w.waiting:
            if self._satisfied(witness):
                for k, v in witness.applied.items():
                    w.covered[k] = max(w.covered.get(k, 0), v)
            else:
                waiting.append(witness)
        w.waiting = waiting

    def stable(self, members: Iterable[str]) -> dict[str, int]:
        """Each log's highest entry that is stable: every member (but this copy) has said it has
        applied it, at a moment after which this copy has applied all that member then had, on
        the same chains. A log forked here is never stable."""
        covered = []
        for m in members:
            w = self._witnesses.setdefault(m, _Witnesses())
            self._fold(w)
            covered.append(w.covered)
        out = {}
        for identity in self.chains:
            if identity in self.forks:
                continue
            upto = min(self.applied.get(identity, 0), self.highest(identity))
            out[identity] = min([upto, *(c.get(identity, 0) for c in covered)])
        return out

    def drops(self, members: Iterable[str], now_ms: int) -> dict[str, int]:
        """For each log with entries to drop, the last of them: stable, or stored here a year ago
        or more and said held by a member; never one not applied, always from the first held.
        `members` are every member but this copy, never none (every entry would be stable)."""
        members = list(members)
        if not members:
            raise ValueError("no members to drop against: every entry would be stable")
        stable = self.stable(members)
        said = [self._witnesses[m].said for m in members]
        out = {}
        for identity, c in self.chains.items():
            old = c.base
            for first, last, _, to_ms in c.stored:
                if first != old + 1 or now_ms - to_ms < YEAR_MS:
                    break
                old = last
            if identity in self.forks:
                old = c.base
            old = min(old, max(s.get(identity, 0) for s in said))
            year = max(stable.get(identity, 0), old)
            upto = min(self.applied.get(identity, 0), c.highest, year)
            if upto > c.base:
                out[identity] = upto
        return out

    def drop(self, identity: str, upto: int) -> None:
        """The entries of a log up to `upto` dropped: its base moves there."""
        c = self.chains[identity]
        if not c.base < upto <= c.highest:
            raise ValueError(f"{identity}: {upto} isn't past {c.base} and held")
        fp = c.fingerprint_at(upto)
        assert fp is not None
        del c.fps[: upto - c.base]
        c.base, c.base_fp = upto, fp
        c.stored = [[max(r[0], upto + 1), *r[1:]] for r in c.stored if r[1] > upto]
        c.ahead = {n for n in c.ahead if n > upto}


def restore(
    own: str,
    entries: Mapping[str, Iterable[Entry]],
    marks: Mapping[str, Marks],
    applied: Mapping[str, int],
    now_ms: int,
    written: Mapping[tuple[str, int], int] | None = None,
) -> tuple[Log, list[str]]:
    """A copy's log from what its files hold: each log's entries (in any order), its marks (base,
    when stored, ahead), what it has applied, and when each entry's file was written by this
    copy's clock (`written`, as far as it is known). A log is held from its base to the first entry
    missing, broken or not following: those after it come again from the others. When the entry
    after the marks' base isn't there but a later one is, and this copy applied everything before
    that one (the marks lost, cut short or saved before a drop, or the files of applied entries
    lost), the log is held from that entry, its `prev` the base. An entry the marks don't cover (a
    crash before they were saved) is marked stored now, and ahead when its `time` is past when its
    file was written by more than AHEAD_MS. Gives what was passed by and why."""
    log = Log(own)
    problems = []
    for identity in sorted(set(entries) | set(marks)):
        mark = marks.get(identity, Marks())
        found = sorted(entries.get(identity, ()), key=lambda e: e.n)
        above = [e for e in found if e.n > mark.base]
        base, base_fp = mark.base, mark.base_fp
        if above and above[0].n > base + 1 and applied.get(identity, 0) >= above[0].n - 1:
            base, base_fp = above[0].n - 1, above[0].prev
            problems.append(
                f"{identity}: entries {mark.base + 1} to {base} aren't here: held from "
                f"{base + 1}, as applied"
            )
        c = log.chains[identity] = Chain(identity, base, base_fp)
        times = {}
        for e in found:
            verdict = log.check(e)
            if verdict == NEW:
                c.fps.append(e.fingerprint)
                times[e.n] = e.time
                if not e.readable and c.newer is None:
                    c.newer = e.n
                continue
            if verdict in (GAP, FORK):
                why = "doesn't follow the entry before it" if verdict == FORK else "isn't next"
                problems.append(f"{identity} {e.n} {why}: it and those after come again")
                break
        held = range(c.base + 1, c.highest + 1)
        c.stored = [r for r in mark.stored if r[0] in held and r[1] in held]
        known = {n for r in c.stored for n in range(r[0], r[1] + 1)}
        c.ahead = {n for n in mark.ahead if n in held}
        for n in held:  # a store not marked (a crash before the marks were written): now
            if n in known:
                continue
            c._store(n, now_ms)
            at = min(now_ms, (written or {}).get((identity, n), now_ms))
            t = times[n]
            if t is not None and t - at > AHEAD_MS:
                c.ahead.add(n)
        c.stored.sort()
        if not c.highest and not c.base:
            del log.chains[identity]
    log.applied = {k: v for k, v in applied.items() if v}
    return log, problems


@dataclass(frozen=True)
class Marks:
    """What is kept beside a log (A8.10), never in its entries: the base (the last entry dropped,
    or a snapshot's start) and its fingerprint, when each run of entries was stored here, and the
    entries marked ahead."""

    base: int = 0
    base_fp: str = NONE
    stored: tuple[list[int], ...] = ()
    ahead: frozenset[int] = frozenset()

    @classmethod
    def of(cls, chain: Chain) -> Marks:
        return cls(
            chain.base, chain.base_fp, tuple(list(r) for r in chain.stored), frozenset(chain.ahead)
        )

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.base:
            out["base"] = {"n": self.base, "fingerprint": self.base_fp}
        out["stored"] = [list(r) for r in self.stored]
        out["ahead"] = sorted(self.ahead)
        return out

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> tuple[Marks, list[str]]:
        """Marks as read in their shapes: what isn't what it should be dropped and said."""
        problems = []
        base, base_fp = 0, NONE
        b = data.get("base")
        if b is not None:
            if (
                isinstance(b, dict)
                and type(b.get("n")) is int
                and 0 < b["n"] <= MAX_N
                and isinstance(b.get("fingerprint"), str)
                and _HEX64.fullmatch(b["fingerprint"])
            ):
                base, base_fp = b["n"], b["fingerprint"].lower()
            else:
                problems.append("its base isn't a number and a fingerprint: held from 1")
        stored = []
        for r in data.get("stored", []) if isinstance(data.get("stored"), list) else ():
            if (
                isinstance(r, list)
                and len(r) == 4
                and all(type(v) is int and v >= 0 for v in r)
                and r[0] <= r[1]
            ):
                stored.append(list(r))
            else:
                problems.append(f"a run of stores that isn't one: {r!r:.60}")
        ahead = data.get("ahead", [])
        if not isinstance(ahead, list):
            ahead = []
        marked = frozenset(n for n in ahead if type(n) is int and n > 0)
        return cls(base, base_fp, tuple(stored), marked), problems


# ---------- the exchange


class Keeper(Protocol):
    """Where a copy's entries are kept (`store`'s files; a dict in the tests): `keep` writes one
    whole (False when it can't); `size` and `read` give a held one's size and bytes, from `at`,
    `size` of them or all (None when it can't be read); `waiting` lists the entries past a
    message partly come (what a `have` says, to be resumed), `write_waiting` writes the bytes of
    one at `at` in its waiting file (False when they can't be: the file holds fewer than `at`, or
    a write failed), `finish_waiting` gives its bytes whole once the last came (None when they
    can't be read), and `drop_waiting` removes it."""

    def keep(self, entry: Entry) -> bool: ...
    def size(self, identity: str, n: int) -> int | None: ...
    def read(self, identity: str, n: int, at: int = 0, size: int | None = None) -> bytes | None: ...
    def waiting(self) -> list[wire.Waiting]: ...
    def write_waiting(self, identity: str, n: int, fp: str, at: int, chunk: bytes) -> bool: ...
    def finish_waiting(self, identity: str, n: int, fp: str) -> bytes | None: ...
    def drop_waiting(self, identity: str, n: int, fp: str) -> None: ...


@dataclass(frozen=True)
class Stored:
    """An entry new to this copy, kept: apply it (its cluster record whatever its format) and
    tell the other connections (`pump`)."""

    entry: Entry
    ahead: bool = False


@dataclass(frozen=True)
class Forked:
    """A fork found with the other: its log is neither sent nor taken on this connection."""

    log: str
    n: int


@dataclass(frozen=True)
class TooFar:
    """The other is too far behind this copy on a log (below the first entry kept here): it is
    compared back in (A8.12)."""

    log: str
    n: int  # what it holds


@dataclass(frozen=True)
class Behind:
    """This copy is too far behind the other on a log: the other's first entry is past it."""

    log: str
    first: int


@dataclass(frozen=True)
class Stuck:
    """A held entry this side can't send (its file can't be read, its bytes aren't its fingerprint,
    or it is past MAX_ENTRY): its log goes no further to the other on this connection, the next
    one tries again."""

    log: str
    n: int
    reason: str


@dataclass(frozen=True)
class Refused:
    """An entry the other sent that isn't kept, and why."""

    reason: str
    log: str = ""
    n: int = 0


@dataclass(frozen=True)
class Broken:
    """This side can't go on: whoever runs the exchange closes the connection (the engine; in the
    tests the simulation and the pipes), and the copies connect again after A8.6's wait, the next
    `have` saying what this copy holds. A held entry past a message can't be read halfway, or an
    entry the other sent couldn't be kept here (NOT_STORED, NOT_WRITTEN, NOT_ITS_FINGERPRINT, said
    in a Refused before it): the other has moved past it, and every later entry of its log would
    be passed by as a gap for the connection's life."""

    reason: str


Event = Stored | Forked | TooFar | Behind | Stuck | Refused | Broken

# why an entry is refused
MALFORMED = "not an entry"
NOT_ITS_FINGERPRINT = "its bytes aren't its fingerprint"
NOT_NAMED = "not the entry its message named"
NOT_STORED = "couldn't be stored"
NOT_WRITTEN = "its waiting file couldn't be written"
# why a held entry can't be sent
UNREADABLE = "its file can't be read"
TOO_BIG = f"past {MAX_ENTRY} bytes"


@dataclass
class Out:
    """What the exchange gives: the messages and data frames to send, in order, and what
    happened."""

    send: list[Message | Data] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)


@dataclass
class _Stream:
    log: str
    n: int
    fp: str
    size: int
    at: int
    write: bool = True


def _now_ms(clock: Clock) -> int:
    return round(clock.now().timestamp() * 1000)


class Exchange:
    """The log's side of one ready `sync` connection, sans-IO: fed the session's LogReceived items
    and told when the log grew, it gives what to send and what happened. `other` is the computer
    the connection is with."""

    def __init__(
        self, log: Log, keeper: Keeper, clock: Clock, other: str, *, window: int = WINDOW
    ) -> None:
        self.log, self.keeper, self.clock, self.other = log, keeper, clock, other
        self.window = window
        self.heard = False  # the other's whole `have` came
        self.their: dict[str, tuple[int, str]] = {}
        self.their_applied: dict[str, int | None] = {}  # None: an older copy's, which says none
        self.forked: set[str] = set()  # logs forked with the other: neither sent nor taken
        self._parts: list[wire.Held] = []  # the other's whole `have`, while more follow
        self._resume: dict[tuple[str, int, str], int] = {}  # its waiting files
        self._next: dict[str, int] = {}  # each log's next entry to send
        self._sent = self._acked = self._got = self._said_got = 0
        self._said: dict[str, wire.Held] | None = None  # what this side last said of each log
        self._starting: list[tuple[tuple[wire.Held, ...], tuple[wire.Waiting, ...]]] = []
        self._far: set[str] = set()  # logs the other is too far behind on, said
        self._behind: set[str] = set()  # logs this copy is too far behind on, said
        self._stuck: set[str] = set()  # logs whose next entry can't be read here
        self._shown: set[str] = set()  # logs forked whose entry showing it was sent
        self._out: _Stream | None = None
        self._in: _Stream | None = None
        self.broken = False  # Broken said: nothing more is taken or said

    @property
    def unacked(self) -> int:
        """What was sent and counts in the window (entry bytes, and `have`s that list logs:
        `wire.Have.counted`) that the other hasn't said it got."""
        return self._sent - self._acked

    def start(self) -> Out:
        """The connection is ready: this side's whole `have`, and its waiting files of entries
        it can take next (`Log.takes`: others wait until they can, and hide none of these). Its
        parts go while under the window, the rest as the other says it got them."""
        out = Out()
        held = self.log.have()
        self._said = {h.log: h for h in held}
        waiting = [w for w in self.keeper.waiting() if self.log.takes(w.log, w.n)]
        waiting = waiting[: wire.MAX_WAITING]
        chunks = [held[i : i + HAVE_CHUNK] for i in range(0, len(held), HAVE_CHUNK)] or [[]]
        self._starting = [(tuple(part), ()) for part in chunks]
        self._starting[-1] = (self._starting[-1][0], tuple(waiting))
        self._starts(out)
        return out

    def receive(self, items: Iterable[wire.Have | wire.Entry | Data]) -> Out:
        """The log's items of one session step, in order; then what that lets this side say and
        send."""
        out = Out()
        for item in items:
            if self.broken:
                break
            if isinstance(item, wire.Have):
                self._have(out, item)
            elif isinstance(item, wire.Entry):
                self._entry(out, item)
            else:
                self._data(out, item)
        self._pump(out)
        return out

    def pump(self) -> Out:
        """The log grew (entries stored through another connection, or made here) or more of it
        was applied: tell the other, and send what it lacks."""
        out = Out()
        self._pump(out)
        return out

    # ----- what came in

    def _have(self, out: Out, have: wire.Have) -> None:
        self._acked = max(self._acked, min(have.got, self._sent))
        self._got += have.counted
        if not self.heard:
            self._parts += have.logs
            self._resume |= {(w.log, w.n, w.fingerprint): w.at for w in have.waiting}
            if have.more:
                return
            self.heard = True
            logs, self._parts = self._parts, []
        else:
            logs = list(have.logs)
        for h in logs:
            self.their[h.log] = (h.n, h.fingerprint)
            self.their_applied[h.log] = h.applied
            if max(h.n, h.applied or 0) >= self.log.chain(h.log).base:  # caught up elsewhere
                self._far.discard(h.log)
            mine = self.log.fingerprint_at(h.log, h.n)
            if mine is not None and mine != h.fingerprint:
                self._fork(out, h.log, h.n)
            had = max(self.log.highest(h.log), self.log.applied.get(h.log, 0))
            if h.first is not None and h.first > had + 1 and h.log not in self._behind:
                self._behind.add(h.log)
                out.events.append(Behind(h.log, h.first))
        applied = {k: v for k, v in self.their_applied.items() if v is not None}
        if len(applied) == len(self.their):  # an older copy's `have` witnesses nothing
            self.log.witness(self.other, applied, self.their)

    def _fork(self, out: Out, identity: str, n: int) -> None:
        if identity in self.forked:
            return
        self.forked.add(identity)
        self.log.fork(identity, n, self.other)
        out.events.append(Forked(identity, n))

    def _entry(self, out: Out, message: wire.Entry) -> None:
        if message.entry is not None:
            try:
                entry = from_object(message.entry)
            except EntryError as e:
                self._got += len(canonical(message.entry))
                out.events.append(Refused(f"{MALFORMED}: {e}"))
                return
            self._got += len(entry.data)
            self._take(out, entry)
            return
        held = self.log.fingerprint_at(message.log, message.n)
        s = _Stream(message.log, message.n, message.fingerprint, message.size, message.at)
        s.write = self.log.takes(s.log, s.n) and s.log not in self.forked  # else passed by
        if held is not None and held != message.fingerprint:
            self._fork(out, message.log, message.n)
        self._in = s
        if s.at == s.size:
            self._finish(out)

    def _data(self, out: Out, data: Data) -> None:
        s = self._in
        if s is None:  # the session passes data only after the entry naming it
            return
        self._got += len(data.chunk)
        if s.write and not self.log.takes(s.log, s.n):
            s.write = False  # come meanwhile through another connection: the rest passed by
        if s.write and not self.keeper.write_waiting(s.log, s.n, s.fp, s.at, data.chunk):
            self._in = None
            self._refuse(out, NOT_WRITTEN, s.log, s.n)
            return
        s.at += len(data.chunk)
        if s.at >= s.size:
            self._finish(out)

    def _finish(self, out: Out) -> None:
        s = self._in
        assert s is not None
        self._in = None
        if not s.write:
            return
        data = self.keeper.finish_waiting(s.log, s.n, s.fp)
        if data is None or fingerprint(data) != s.fp:
            self.keeper.drop_waiting(s.log, s.n, s.fp)
            self._refuse(out, NOT_ITS_FINGERPRINT, s.log, s.n)
            return
        try:
            entry = read(data)
        except EntryError as e:
            self.keeper.drop_waiting(s.log, s.n, s.fp)
            out.events.append(Refused(f"{MALFORMED}: {e}", s.log, s.n))
            return
        if (entry.log, entry.n) != (s.log, s.n):
            out.events.append(Refused(NOT_NAMED, s.log, s.n))
        else:
            self._take(out, entry)
        self.keeper.drop_waiting(s.log, s.n, s.fp)

    def _take(self, out: Out, entry: Entry) -> None:
        if entry.log in self.forked:
            return
        verdict = self.log.check(entry)
        if verdict == FORK:
            self._fork(out, entry.log, entry.n)
        if verdict != NEW:
            return
        if not self.keeper.keep(entry):
            self._refuse(out, NOT_STORED, entry.log, entry.n)
            return
        added = self.log.add(entry, _now_ms(self.clock))
        out.events.append(Stored(entry, added.ahead))

    def _refuse(self, out: Out, reason: str, identity: str, n: int) -> None:
        """An entry the other sent couldn't be kept here: said, and the connection closed (Broken),
        or the other, which has moved past it, would send every later one of its log for nothing."""
        out.events.append(Refused(reason, identity, n))
        self._break(out, f"{identity} {n} {reason}")

    def _break(self, out: Out, reason: str) -> None:
        self.broken = True
        self._out = None
        self._said = None  # nothing more is said: the connection closes
        out.events.append(Broken(reason))

    # ----- what goes out

    def _pump(self, out: Out) -> None:
        if self._said is None:  # not started, or broken
            return
        self._starts(out)
        self._say(out)
        if self.heard and not self._starting:
            self._send(out)

    def _have_out(self, out: Out, have: wire.Have) -> None:
        out.send.append(have.to_wire())
        self._sent += have.counted
        self._said_got = self._got

    def _starts(self, out: Out) -> None:
        """The whole `have`'s parts not yet said, while under the window."""
        while self._starting and self.unacked < self.window:
            logs, waiting = self._starting.pop(0)
            self._have_out(out, wire.Have(logs, waiting, self._got, bool(self._starting)))

    def _say(self, out: Out) -> None:
        """`have` for the logs held or applied further since this side last said, while under the
        window (what waits is said once the other says it got more, the latest then); and what it
        got, whatever the window, uncounted, so neither side waits on the other's word."""
        assert self._said is not None
        said = self._said
        changed = [] if self._starting else [h for h in self.log.have() if said.get(h.log) != h]
        for i in range(0, len(changed), HAVE_CHUNK):
            if self.unacked >= self.window:
                break
            part = changed[i : i + HAVE_CHUNK]
            self._have_out(out, wire.Have(tuple(part), (), self._got))
            self._said |= {h.log: h for h in part}
        if self._got != self._said_got:  # `more` while the whole `have` isn't said yet
            self._have_out(out, wire.Have((), (), self._got, bool(self._starting)))

    def _send(self, out: Out) -> None:
        """The entries the other lacks, while what it hasn't said it got is under the window."""
        while self.unacked < self.window:
            if self._out is not None:
                if not self._frame(out):
                    return
                continue
            pick = self._pick(out)
            if pick is None:
                return
            identity, n = pick
            self._next[identity] = n + 1
            fp = self.log.fingerprint_at(identity, n)
            size = self.keeper.size(identity, n)
            if size is None or size > MAX_ENTRY:
                self._stick(out, identity, n, UNREADABLE if size is None else TOO_BIG)
                continue
            if size > INLINE_MAX:
                at = self._resume.pop((identity, n, fp or ""), 0)
                self._out = _Stream(identity, n, fp or "", size, min(at, size))
                named = wire.Entry(None, identity, n, fp or "", size, self._out.at)
                out.send.append(named.to_wire())
                if self._out.at == size:
                    self._out = None
                continue
            data = self.keeper.read(identity, n)
            if data is None or fingerprint(data) != fp:
                self._stick(out, identity, n, UNREADABLE if data is None else NOT_ITS_FINGERPRINT)
                continue
            out.send.append(wire.Entry(json.loads(data)).to_wire())
            self._sent += len(data)

    def _stick(self, out: Out, identity: str, n: int, reason: str) -> None:
        self._stuck.add(identity)
        out.events.append(Stuck(identity, n, reason))

    def _frame(self, out: Out) -> bool:
        """The next data frame of the entry being streamed; False when it can't be read."""
        s = self._out
        assert s is not None
        size = min(wire.MAX_DATA, s.size - s.at)
        chunk = self.keeper.read(s.log, s.n, s.at, size)
        if chunk is None or len(chunk) != size:
            self._break(out, f"{s.log} {s.n} can't be read past {s.at} bytes")
            return False
        out.send.append(Data(chunk))
        self._sent += size
        s.at += size
        if s.at == s.size:
            self._out = None
        return True

    def _pick(self, out: Out) -> tuple[str, int] | None:
        """The next entry to send: the first log, by identity, the other lacks entries of; of a
        log forked with the other, the one after its highest, once, which shows it the fork
        (its `prev` isn't the other's) when it has seen none."""
        for identity in sorted(self.log.chains):
            if identity in self._stuck or identity in self._far or identity in self._shown:
                continue
            c = self.log.chains[identity]
            their = self.their.get(identity, (0, NONE))[0]
            if identity in self.forked:  # the entry after the other's highest shows it the fork
                self._shown.add(identity)
                if c.base < their + 1 <= c.highest:
                    return identity, their + 1
                continue
            n = max(self._next.get(identity, 0), their + 1)
            if n > c.highest:
                continue
            if n <= c.base:  # too far behind, unless it applied what was dropped (its files lost)
                if (self.their_applied.get(identity) or 0) < c.base:
                    if self.log.said(self.other, identity) >= c.base:
                        continue  # a `have` older than what it has said since: its next will do
                    self._far.add(identity)
                    out.events.append(TooFar(identity, their))
                    continue
                n = c.base + 1  # it holds the log again from there (`Log.check`)
            return identity, n
        return None
