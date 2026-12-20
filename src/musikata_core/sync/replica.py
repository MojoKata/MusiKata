"""One copy of a library in sync (A8.1, A8.2's `replica`, #179's engine slice): every mechanism of
`musikata_core.sync` joined for one music folder, as plain logic with no socket, thread or file of
its own. It holds the folder's log, its song record, its merge base, its changes set aside and its
transfers; it is told what each connection carried and what the folder's scan found, and it says
what to send on each connection, which connection to close, and which batch to make of the folder.
`engine` runs it on the sync thread, a batch and a scan on a thread of their own; the simulation
(`tests/syncsim.py`) and the tests drive it directly, with fakes for the disk.

    r = Replica(library, computer, log=log, keeper=keeper, record=rec, base=base, clock=clock,
                disk=disk, files=files, source=source, save_record=..., save_base=..., ...)
    out = r.connect(link, other)                # a `sync` connection ready: `have`, asks
    out = r.receive(link, item)                 # what it carried, item by item
    out = r.closed(link) / r.pump()             # it ended; the log grew, time passed
    job = r.batch()                             # what the entries make of the folder, or None: or
    begun = r.begin(); job = r.planned(begun, begun.work())     # in three, `work` on a thread
    out = r.ran(job, job.run(disk, ...))        # run on a thread; then the record kept
    out = r.scanned(Scan(started, rows, ...))   # the scan's rows: logged, or a fill begun
    r.shown()                                   # what the app shows (`Shown`, plain data)

Each `Out` names, per connection (any hashable the caller knows it by), the frames to send in order,
and the connections to close (`Broken`: the other moved past an entry this copy couldn't keep).

**The log** (A8.10): each ready connection runs a `log.Exchange` and a `transfer.Exchange`, their
frames out through one `transfer.Mux` (a large entry's data between the transfer's parts); an entry
stored through one connection is told to the others (`pump`). A log's `TooFar` marks the other's
line "too far behind"; a `Behind` has this copy compared back in (a snapshot asked, below).

**Applying** (A8.13): the entries this copy may apply (`merge.ready`, a save's parts together,
`journal.complete`) land over the merge base (`merge.land`), and the plan (`apply.plan`, the
cluster's strictest rule from every member's `allow`, the many-deletes holds and their settles,
this copy's own `missing` not fetched back) is the batch. The entries count as applied once the
batch ran, so what this copy says it has seen is what its folder holds. The run's rows are taken
into the record but where a save changed a path while it ran (`rows_merged`); the changes set
aside are kept (`aside.json`); what the batch still waits for is handed to the transfers, and a
file fetched whole makes the next batch. A batch that made a file change writes Change history's
"From Laptop: …" (`journal.received_entry`). **The values kept beside the files** (a setting, an
exclusion, an ordinary playlist's list, a smart one's rule, a computer's color) are written into
this copy's own stores by the batch (`Values`), never logged again; the record keeps those
written (`values` in record.json), so a crash between writes them again, and only what changed
since is written. Dismissals are the app's to match to what it lists (`Shown.dismissals`,
`dismissals_taken`; `sync.dismissals`), marked in the same `values` once taken.

**The scan** (A8.12): a scan begun before the record was last written is dropped (`record.stale`)
and done again; then `record.check`: UP brings the record up from the own log's entries; LOG logs
the difference (each sharer's saves first, `claim.log_saves`, their paths taken as made) and
writes "Found on Desktop: …"; FRESH takes a fresh log identity and is compared back in; WAIT waits
for a member's word. A copy with no record yet takes its first: the founder's folder is the
library before the log (its merge base, each file's whole hash worked out by the scan), any other
copy's is what it holds before its fill.

**The snapshot** (A8.10, A8.12): a copy with no merge base (a newcomer), or compared back in, asks
one connection for a snapshot (`{"type": "snapshot", "part": i}`, one part at a time, so what
waits to be sent stays small); the other answers each part with its `record` message, or `none`
while it has no base yet, and is asked again after ASK_AGAIN_S. The base taken, the logs carried
on from its positions (`record.carry_on`), the entries come by the exchange; once caught up
(`record.caught_up`), what the folder holds is planned against the library (`record.plan`): what
differs held for the comparison (`aside.LISTING`), what only it holds left as it is, and the plan
handed to `on_plan`, and the comparison logged (`_compared`). Nothing is deleted or written over.

**What the app shows** (A8.19, R20.6, R20.7): `shown()` gives each copy's line (connected,
syncing, what it lacks of this copy's log, too far behind, a newer format, compared back in) and
the folder's (fetching from whom with what is left, paused, short of room, filling, the latest
batch's words, the counts set aside and waiting, the holds, the linked folders away), each a plain
value the Qt side words."""

from __future__ import annotations

import logging
import uuid
from collections import deque
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from musikata_core import history
from musikata_core.clock import Clock
from musikata_core.sync import (
    apply,
    claim,
    compare,
    journal,
    listings,
    merge,
    names,
    record,
    transfer,
    wire,
)
from musikata_core.sync import aside as asides
from musikata_core.sync import log as logs
from musikata_core.sync.record import Row

log = logging.getLogger(__name__)

ASK = "snapshot"  # a snapshot's part asked (the receiver's), or none to give (the sender's)
TYPES = transfer.TYPES | {record.TYPE, ASK}  # what a session passes up beside the log
ASK_AGAIN_S = 30.0  # a copy that had no snapshot to give is asked again after this
RAISED = "raised"  # why the latest batch stopped: its run raised (`Replica.failed`)
REBASE_S = 600.0  # a founder with no base asks members this long before it makes one again
PART_S = 120.0  # a snapshot's part asked must come by then, else another copy is asked
EVENTS = 1_000  # the latest events kept (`Replica.events`)
PARSED = 20_000  # entries kept parsed at most (`Replica.entry`): read again past it
STUCK_S = 600.0  # a fill with nothing more to come waits this long before a new snapshot
BASE_FORMAT = 1  # base.json's
FILL, BACK = "fill", "back"  # why a snapshot is wanted: a first fill, or compared back in
VALUES = "values"  # record.json's field: the values this copy's stores were last given
VALUED = "valued"  # record.json's field: this copy's own log, its values counted to here
WRITTEN = frozenset({merge.SETTING, merge.EXCLUDED, merge.RULE, merge.COLOR, merge.LIST})

Item = wire.Message | wire.Data
Link = Hashable


# ---------- plain functions


@dataclass(frozen=True)
class Base:
    """The merge base (A8.10): the library before the entries this copy keeps, and how far it
    holds each log (each chain's base, `n` and fingerprint); and, while a fill from it is under
    way, how far its sender had applied each log, kept so a restart still plans the fill."""

    library: merge.Library
    seen: Mapping[str, tuple[int, str]] = field(default_factory=dict)
    # a fill from it under way (H1 of the S9 review): how far its sender had applied each log,
    # and whether it is a copy compared back in; None once the fill's plan is made
    fill: Mapping[str, tuple[int, str]] | None = None
    back: bool = False
    by: str = ""  # the computer whose snapshot it is: what the comparison names (R20.22)


def starting(scan: Scan) -> dict[tuple[str, str], Any]:
    """The values a library starts with beside its files: its first computer's settings, which a
    folder that joins takes (R20.22), each change since an entry of the log."""
    return {(merge.SETTING, k): v for k, v in sorted(scan.settings.items())}


def library_of(
    rows: Mapping[str, Row], values: Mapping[tuple[str, str], Any] = {}
) -> merge.Library:
    """Rows (each with its whole hash) as the library `merge.land` takes, as a snapshot's base."""
    return record.Snapshot("", "", {}, rows, values).base


def base_to_file(library: str, base: Base) -> dict[str, Any]:
    """base.json (`sync-base.v1.schema.json`): the library id, how far the base holds each log,
    its files as the record's rows and its values (scope, key, value)."""
    rows = record.library_rows(base.library)
    seen = {k: {"n": n, "fingerprint": fp} for k, (n, fp) in sorted(base.seen.items())}
    values = [[sc, k, v] for (sc, k), v in sorted(base.library.values.items())]
    out = {"format": BASE_FORMAT, "library": library, "seen": seen,
           "songs": [rows[p].to_json() for p in rows], "values": values}  # fmt: skip
    if base.fill is not None:
        upto = {k: {"n": n, "fingerprint": fp} for k, (n, fp) in sorted(base.fill.items())}
        out["fill"] = {"upto": upto, "back": base.back, "by": base.by}
    return out


def fill_of(data: object) -> tuple[dict[str, tuple[int, str]] | None, bool]:
    """base.json's `fill` as read: None when there is none; a fill whose positions can't be
    read plans at once (nothing is written over: the plan is the comparison's)."""
    if not isinstance(data, dict):
        return None, False
    upto = {}
    found = data.get("upto")
    for k, v in found.items() if isinstance(found, dict) else ():
        if (
            isinstance(v, dict)
            and type(v.get("n")) is int
            and isinstance(v.get("fingerprint"), str)
        ):
            upto[k] = (v["n"], v["fingerprint"])
    return upto, data.get("back") is True


def base_from_file(data: Mapping[str, Any] | None, library: str) -> Base | None:
    """base.json as read; None when it is missing, another library's or not a base (the copy
    then takes a snapshot again, A8.10)."""
    if data is None or data.get("library") != library:
        return None
    try:
        message = {"type": record.TYPE, "format": BASE_FORMAT, "id": "0" * 64, "part": 0,
                   "parts": 1, "library": library, "log": library, "seen": data.get("seen", {}),
                   "songs": data.get("songs", []), "values": data.get("values", [])}  # fmt: skip
        snap = record.Assembler().feed(message)
    except record.RecordError as e:
        log.warning("base.json isn't a merge base (%s): a snapshot is taken again", e)
        return None
    assert snap is not None
    fill, back = fill_of(data.get("fill"))
    found = data.get("fill")
    by = found.get("by") if isinstance(found, dict) else None
    return Base(snap.base, dict(snap.seen), fill, back, by if isinstance(by, str) else "")


def rows_merged(
    before: Mapping[str, Row], ran: Mapping[str, Row], now: Mapping[str, Row]
) -> dict[str, Row]:
    """The record's rows once a batch ran: the run's (`ran`, from the rows it was planned from,
    `before`), but where a save changed a path meanwhile (`now` differs from `before` there), the
    save's: what the save wrote is in the folder, and the run's check stopped short of it."""
    out = dict(ran)
    for p in set(before) | set(now):
        if before.get(p) != now.get(p):
            if p in now:
                out[p] = now[p]
            else:
                out.pop(p, None)
    return dict(sorted(out.items()))


def written_values(rec: record.Record | None) -> dict[tuple[str, str], Any]:
    """The values this copy's stores were last given (record.json's `values`)."""
    found = rec.extra.get(VALUES) if rec is not None else None
    out: dict[tuple[str, str], Any] = {}
    for v in found if isinstance(found, list) else ():
        if isinstance(v, list) and len(v) == 3 and isinstance(v[0], str) and isinstance(v[1], str):
            out[v[0], v[1]] = v[2]
    return out


def with_values(rec: record.Record, values: Mapping[tuple[str, str], Any]) -> record.Record:
    kept = [[sc, k, v] for (sc, k), v in sorted(values.items())]
    return replace(rec, extra={**rec.extra, VALUES: kept})


def own_values(
    entries: Iterable[logs.Entry], identity: str, after: int
) -> tuple[dict[tuple[str, str], Any], int]:
    """The values this copy's own saves put in its stores (its log's entries past `after`, in
    order: a setting, an exclusion, a rule, a color, a list), and the last of its entries seen:
    its stores hold them, whatever lands, until a batch writes another."""
    out: dict[tuple[str, str], Any] = {}
    last = after
    for e in entries:
        if e.log != identity or e.n <= after:
            continue
        last = max(last, e.n)
        for c in e.obj.get("changes") or () if e.readable else ():
            if not isinstance(c, dict):
                continue
            if e.kind == logs.PLAYLIST and isinstance(c.get("path"), str):
                out[merge.LIST, merge.nfc(c["path"])] = c.get("lines")
            elif e.kind in merge._VALUES:
                scope, field_, value_of = merge._VALUES[e.kind]
                if isinstance(c.get(field_), str):
                    out[scope, merge.nfc(c[field_])] = value_of(c)
    return out, last


def values_due(
    landed: Mapping[tuple[str, str], Any], written: Mapping[tuple[str, str], Any]
) -> dict[tuple[str, str], Any]:
    """The values to write into this copy's stores: each landed value of a scope sync writes
    (`WRITTEN`) that differs from what they were last given; a value no longer landed (none of its
    entries kept) is left as it is."""
    return _due(landed, written, WRITTEN)


def dismissals_due(
    landed: Mapping[tuple[str, str], Any], written: Mapping[tuple[str, str], Any]
) -> tuple[tuple[str, bool], ...]:
    """The landed dismissals (True) and restorals this copy hasn't taken, by key: the app's."""
    return tuple((k, v is True) for (_, k), v in _due(landed, written, {merge.DISMISSED}).items())


def _due(
    landed: Mapping[tuple[str, str], Any],
    written: Mapping[tuple[str, str], Any],
    scopes: Collection[str],
) -> dict[tuple[str, str], Any]:
    out = {}
    for key, value in sorted(landed.items()):
        if key[0] in scopes and (key not in written or merge.canonical(written[key])
                                  != merge.canonical(value)):  # fmt: skip
            out[key] = value
    return out


def heard_of(
    theirs: Iterable[Mapping[str, tuple[int, str]]], identity: str
) -> dict[int, str] | None:
    """What members have said of a log identity (record.check's `heard`): each `have`'s highest
    entry of it, by `n`; None before any member's whole `have`."""
    out: dict[int, str] | None = None
    for t in theirs:
        out = out if out is not None else {}
        if identity in t:
            n, fp = t[identity]
            out[n] = fp
    return out


def to_send(mine: logs.Log, theirs: Mapping[str, tuple[int, str]]) -> int:
    """How many entries of this copy's own log the other lacks ("12 changes to send", R20.6)."""
    have = theirs.get(mine.own, (0, ""))[0]
    return max(0, mine.highest(mine.own) - have)


CHANGED = "it changed since the record: the scan logs that first"


def playlist_unfit(path: str, row: Row | None, look: Callable[[str], Row | None] | None) -> str:
    """Why a playlist's list or rule isn't written into the file at `path` now ("" when it may
    be): only a playlist's name (L4 of the S9 review: never a song's), only a file the record
    holds that isn't a song, and only while the file is as the record has it (H3: changed outside
    since, `CHANGED`, the scan logs that first, so no line of it is lost unseen); a name with
    nothing there is made."""
    if not path.lower().endswith(record.PLAYLISTS):
        return "not a playlist's name"
    if row is not None and row.song:
        return "a song is there"
    now = look(path) if look is not None else row
    if row is None and now is None:
        return ""  # none there yet: the list or rule makes it
    if row is None or now is None or now.song or (None not in (now.sha256, row.sha256)
                                                  and now.sha256 != row.sha256):  # fmt: skip
        return CHANGED
    return ""


def excluded_of(library: merge.Library) -> list[str]:
    """The folders excluded (R2.11.1) as the entries land them."""
    return sorted(k for (scope, k), v in library.values.items() if scope == merge.EXCLUDED and v)


def closed(
    upto: Mapping[str, int],
    floor: Mapping[str, int],
    entry: Callable[[str, int], logs.Entry],
    highest: Mapping[str, int] | None = None,
) -> dict[str, int]:
    """How far each log may be dropped (`upto`, `log.drops`') cut so the merge base can move
    over it (A8.11's before and after): what is dropped holds everything each of its entries had
    seen past the base (`floor`, each log's position in it), and every entry kept after it (up
    to each log's `highest` held) had seen all of it. Stability says nothing still to come is
    concurrent with a dropped entry, but an entry held already may be (a tag edit made apart
    from a trash): landed over a base holding the trash, it would find no song, where landed
    with it the edit keeps the song. Such an entry holds the drop back until it, too, drops."""
    out = {k: n for k, n in upto.items() if n > floor.get(k, 0)}
    moved = True
    while moved:
        moved = False
        for k in sorted(out):  # its past dropped too
            for n in range(floor.get(k, 0) + 1, out[k] + 1):
                seen = entry(k, n).seen or {}
                if any(m > max(out.get(o, 0), floor.get(o, 0)) for o, m in seen.items()
                       if o != k):  # fmt: skip
                    out[k], moved = n - 1, True
                    break
        for j, top in sorted((highest or {}).items()):  # what is kept saw all of it
            for n in range(max(out.get(j, 0), floor.get(j, 0)) + 1, top + 1):
                seen = entry(j, n).seen or {}
                for k in sorted(out):
                    if k != j and seen.get(k, 0) < out[k]:
                        out[k], moved = max(seen.get(k, 0), floor.get(k, 0)), True
        out = {k: n for k, n in out.items() if n > floor.get(k, 0)}
    return out


# ---------- what the app shows


@dataclass(frozen=True)
class Line:
    """A copy's line (R20.6, A8.19): its id, whether a connection to it is ready, whether this
    copy is still exchanging with it (`syncing`: its `have` not heard, or entries still to send or
    files coming from it), the entries of this copy's log it lacks, whether it is too far behind
    (compared back in), whether it writes a newer log format, and whether files come from it."""

    computer: str
    connected: bool = False
    syncing: bool = False
    to_send: int = 0
    far: bool = False
    newer: bool = False
    sending: bool = False


@dataclass(frozen=True)
class Shown:
    """The folder's side of sync, for the app (A8.19): each copy's line; the files still to fetch
    and their bytes (`transfer.Transfers.left`), from whom; paused; the room short by (bytes, 0
    when it fits); filling or compared back in (FILL, BACK, ""); the latest batch's words; why the
    latest batch stopped (`apply`'s ROOT, CLAIM, ROOM, RESCAN, or RAISED, or ""); the songs set
    aside, those listed (failing a day, or Couldn't apply), the steps waiting, the deletes held
    (each its listing), the linked folders away, the names some copy can't make, the files only
    this copy holds after its fill (`alone`), the listings kept, and the logs held at a newer
    format."""

    lines: tuple[Line, ...] = ()
    files_left: int = 0
    bytes_left: int = 0
    receiving: tuple[str, ...] = ()
    paused: bool = False
    room_short: int = 0
    snapshot: str = ""
    last: str = ""
    stopped: str = ""
    aside: int = 0
    listed: tuple[asides.Change, ...] = ()
    waiting: int = 0
    holds: tuple[listings.Listing, ...] = ()
    away: tuple[str, ...] = ()
    unnamed: tuple[listings.Listing, ...] = ()
    alone: tuple[str, ...] = ()
    kept: tuple[listings.Listing, ...] = ()
    newer: tuple[str, ...] = ()
    dismissals: tuple[tuple[str, bool], ...] = ()  # landed, not taken here yet (R20.24)


# a copy's state on its line, and the folder's on the card (A8.19, R20.6, R20.7)
SYNCED, SYNCING, PAUSED, AWAY, FAR, NEWER = "synced", "syncing", "paused", "away", "far", "newer"
CLAIMED, ROOM, FILLING, BACK_IN, RECEIVING, SENDING, ALONE = (
    "claimed", "room", "filling", "back in", "receiving", "sending", "alone"
)  # fmt: skip


def copy_state(
    line: Line | None, *, online: bool, paused: bool = False, clock_off: bool = False,
    newer: bool = False,
) -> str:  # fmt: skip
    """A copy's state, what its line says first (R20.6): it writes a newer log format (NEWER),
    it is too far behind and compared back in (FAR), not reached (AWAY), its sync paused, here
    or as its clock is off (PAUSED), still exchanging (SYNCING), else SYNCED."""
    if newer or (line is not None and line.newer):
        return NEWER
    if line is not None and line.far:
        return FAR
    if not online or line is None or not line.connected:
        return AWAY
    if paused or clock_off:
        return PAUSED
    return SYNCING if line.syncing else SYNCED


def folder_state(shown: Shown, *, claimed_by: str = "", reachable: bool = True) -> str:
    """The folder's state, what the card says (A8.19): another sharer syncs it (CLAIMED),
    paused, stopped short of room (ROOM), holding a newer format's entries (NEWER), filling or
    compared back in, receiving files, sending (a copy lacks entries or is fetching), no copy
    reachable (ALONE), else SYNCED."""
    if claimed_by:
        return CLAIMED
    if shown.paused:
        return PAUSED
    if shown.room_short:
        return ROOM
    if shown.newer:
        return NEWER
    if shown.snapshot:
        return FILLING if shown.snapshot == FILL else BACK_IN
    if shown.files_left:
        return RECEIVING
    if any(x.to_send or x.sending or x.syncing for x in shown.lines if x.connected):
        return SENDING
    if not reachable or not any(x.connected for x in shown.lines):
        return ALONE
    return SYNCED


# ---------- the replica's own data


@dataclass
class Out:
    """What a call gives: the frames to send per connection, in order; the connections to close;
    and whether a batch or a scan is now due."""

    send: dict[Link, list[Item]] = field(default_factory=dict)
    close: list[Link] = field(default_factory=list)
    batch: bool = False
    scan: bool = False

    def add(self, link: Link, items: Sequence[Item]) -> None:
        if items:
            self.send.setdefault(link, []).extend(items)

    def take(self, other: Out) -> None:
        for k, v in other.send.items():
            self.add(k, v)
        self.close += [c for c in other.close if c not in self.close]
        self.batch = self.batch or other.batch
        self.scan = self.scan or other.scan


@dataclass(eq=False)
class _Link:
    other: str
    exchange: logs.Exchange
    tex: transfer.Exchange
    mux: transfer.Mux
    newer: bool = False
    gather: record.Assembler | None = None  # a snapshot asked of it, its parts so far
    gather_at: float = 0.0  # the part asked must come by then, else another copy is asked (M6)
    again_at: float = 0.0  # it had none to give: not asked again before
    snap: list[wire.Message] | None = None  # the snapshot it asked of this copy
    far: set[str] = field(default_factory=set)
    closed: bool = False


@dataclass(frozen=True)
class Scan:
    """What a scan found (A8.12): when it began (UTC ms, `record.stale`), every file it doesn't skip
    as the record's rows, the paths R2.10.1's question holds, the folders it couldn't reach, those
    excluded and included again, each sharer's saves (`claim.read_saves`, by its computer), a
    song's whole hash when its row hasn't it, and the root's settings as it founds a library."""

    started: int
    rows: Mapping[str, Row]
    held: Collection[str] = ()
    unreachable: Collection[str] = ()
    excluded: Collection[str] = ()
    included: Collection[str] = ()
    saves: Mapping[str, claim.Saves] = field(default_factory=dict)
    whole: Callable[[str], str | None] | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)  # the root's, as it founds


@dataclass(frozen=True)
class Done:
    """What a batch's run did (`Batch.run`): the run, the values written, and the rows of the
    files writing them changed (a playlist's), read again."""

    ran: apply.Ran
    values: Mapping[tuple[str, str], Any] = field(default_factory=dict)
    rows: Mapping[str, Row | None] = field(default_factory=dict)
    rescan: bool = False  # a playlist changed since the record: scanned before it is written
    sent: Sequence[Row] = ()  # the files a Keep them left unnamed: this copy sends them back too
    compared: compare.Made | None = None  # what a fill's comparison logs (`Batch.comparing`)


ValueWriter = Callable[[str, str, Any], "Sequence[str] | None"]


@dataclass(frozen=True)
class Worked:
    """What a batch's entries make of the folder (`Begun.work`): the library they land, the rows
    the plan is over, and the plan."""

    outcome: merge.Outcome
    rows: Mapping[str, Row]
    plan: apply.Plan
    missing: Sequence[listings.Listing] = ()  # the songs missing on a computer (R20.15)


@dataclass(frozen=True)
class Begun:
    """A batch begun (`Replica.begin`): all it is worked out from, as it was then and never
    changed since, so `work`, two seconds at 50,000 songs, needs no lock and runs off the sync
    thread (M7 of the S9 review). `landed` is a fill's, landed already."""

    base: merge.Library
    entries: Sequence[logs.Entry]
    ahead: Collection[tuple[str, int]]
    applied: Mapping[str, int]
    record: record.Record
    aside: asides.Aside
    retry: Collection[Any]
    rule: names.Rule
    computer: str
    senders: tuple[str, ...]
    scanned: frozenset[str]
    landed: merge.Outcome | None = None
    kept: Sequence[listings.Listing] = ()  # the listings kept, a missing song's among them

    def work(self) -> Worked:
        """The entries landed over the base, and the steps that take the folder there."""
        out = self.landed or merge.land(self.base, self.entries, self.ahead)
        rows, planned = self.record.rows, out
        # a playlist its list or rule keeps (M2 of the S9 review): its store rewrites its file,
        # whose bytes the library doesn't follow, so at its path it is the library's file
        kept = {k for (scope, k) in out.library.values if scope in (merge.LIST, merge.RULE)}
        same = {p for p in kept if p in rows and p in out.library.files and not rows[p].song}
        if same:
            rows = {p: r for p, r in rows.items() if p not in same}
            files = {p: f for p, f in out.library.files.items() if p not in same}
            planned = replace(out, library=replace(out.library, files=files))
        excluded = excluded_of(out.library)
        if excluded:  # an exclusion travels (R2.11.1): what lies under it is left out here
            inside = record.within(excluded)
            rows = {p: r for p, r in rows.items() if not inside(p)}
            files = {p: f for p, f in planned.library.files.items() if not inside(p)}
            trashed = tuple(t for t in out.trashed if not inside(t.path))
            planned = replace(planned, library=replace(out.library, files=files), trashed=trashed)
        missing = listings.missing(self.entries, self.kept, out.names)
        p = apply.plan(rows, planned, aside=self.aside, retry=self.retry,
                       settled=apply.settled(self.entries),
                       away=listings.away(missing, self.computer),
                       mine=self.computer, rule=self.rule)  # fmt: skip
        return Worked(out, rows, p, missing)


@dataclass(frozen=True)
class Batch:
    """A batch to make (A8.13): its plan, the record's rows it was planned from, the changes set
    aside then, how far each log is applied once it ran, the computers whose entries it lands,
    the values to write, when it was made (UTC ms), the library the entries land, and the
    paths a scan looked at since a run stopped there."""

    plan: apply.Plan
    rows: Mapping[str, Row]
    aside: asides.Aside
    applied: Mapping[str, int]
    senders: tuple[str, ...]
    values: Mapping[tuple[str, str], Any]
    now: int
    library: str
    computer: str
    outcome: merge.Outcome
    scanned: frozenset[str] = frozenset()
    written: Mapping[tuple[str, str], Any] = field(default_factory=dict)  # the stores before
    upto: int = 0  # this copy's own log, its values counted to here
    recorded: Mapping[str, Row] = field(default_factory=dict)  # the record's rows, all of them
    retry: frozenset[Any] = frozenset()  # the changes set aside it tries again
    comparing: Comparing | None = None  # a fill's plan, whose comparison is still to log

    def run(
        self,
        disk: apply.Disk,
        write: ValueWriter = lambda scope, key, value: (),
        look: Callable[[str], Row | None] | None = None,
        wrote: Callable[[Iterable[str]], object] = lambda paths: None,
        whole: Callable[[str], str | None] = lambda path: None,
    ) -> Done:
        """Its steps made on `disk` (`apply.run`), then each value written (`write`: the paths of
        the files it changed, None when it couldn't be: tried again next batch) and those files
        read again (`look`, told first that they were written, `wrote`), with the files a Keep them
        kept here unnamed, each with its whole hash (`whole`). Run off the sync thread."""
        ran = apply.run(self.plan, disk, self.rows, self.aside, library=self.library,
                        computer=self.computer, now=self.now, scanned=self.scanned)  # fmt: skip
        values: dict[tuple[str, str], Any] = {}
        touched = [s.dest for s in ran.done if s.kind != apply.TRASH]
        rescan = False
        if ran.stopped not in (apply.ROOT, apply.CLAIM):
            due = []
            for (scope, key), value in self.values.items():
                if scope in (merge.LIST, merge.RULE):  # a playlist's file, only as recorded
                    why = playlist_unfit(key, ran.rows.get(key, self.recorded.get(key)), look)
                    if why:
                        log.warning("%s's %s isn't written now: %s", key, scope, why)
                        rescan = rescan or why == CHANGED
                        continue
                due.append((scope, key, value))
            files = [v for v in due if v[0] in (merge.LIST, merge.RULE)]
            # the playlists named in batch.json before the first is written, so a crash before the
            # record leaves them known as sync's (M2 of the S9 review)
            if files and not disk.save_batch(
                apply.batch_doc(ran.done, self.computer, self.now, files)
            ):
                log.warning("batch.json couldn't be written: no playlist is written now")
                due = [v for v in due if v not in files]
            for scope, key, value in due:
                try:
                    paths = write(scope, key, value)
                except Exception as e:  # a store refusing a value (a newer one's shape): next batch
                    log.warning("%s %s couldn't be written: %s", scope, key, e)
                    paths = None
                if paths is not None:
                    values[scope, key] = value
                    touched += paths
        # each file it wrote read again (`wrote`: the reader lets go of its last read first, L2)
        wrote(touched)
        rows = {p: look(p) for p in touched} if look is not None else {}
        send = [ran.rows[p] for p in sorted(ran.rows) if (p, ran.rows[p].ident) in self.plan.send]
        sent = [r if r.sha256 else replace(r, sha256=whole(r.path)) for r in send]
        c = self.comparing
        made = None
        if c is not None and ran.stopped not in (apply.ROOT, apply.CLAIM):
            made = compare.logged(c.plan, whole, c.other, c.back_in, c.lists)
        return Done(ran, values, rows, rescan, tuple(r for r in sent if r.sha256), made)


@dataclass(frozen=True)
class Comparing:
    """A fill's plan (`record.plan`) whose comparison is to be logged (A8.12): the computer whose
    snapshot it was, whether this copy is compared back in, and the library's playlists."""

    plan: record.Plan
    other: str
    back_in: bool
    lists: Mapping[str, Any]


class Replica:
    """One copy (the module's docstring). `library` and `computer` are the paired library's id and
    this computer's; `log`, `keeper`, `record` (None: none yet), `base` (None: none yet) and
    `aside` as read at start; `disk`, `files` and `source` the folder as `apply`, the transfers'
    waiting files and what this copy offers; the `save_*` callables keep its files (False: not
    kept, said); `founder` whether this computer founded the cluster (its folder is the library
    before the log); `name()` its display name, `names()` the members' by id, `members()` the
    other members' ids; `synced()` and `keep_synced(identity)` the log identity its index keeps
    (A2.9); `history(entry)` writes a Change history entry; `blobs()` the pictures held;
    `on_plan(plan)` a fill's plan; `grew()` the log grew here;
    `drop_log(chain)` removes a log's files below its base, its marks saved first, and
    `save_marks(chain)` keeps its marks (`store.LogFiles`')."""

    def __init__(
        self,
        library: str,
        computer: str,
        *,
        log_: logs.Log,
        keeper: logs.Keeper,
        clock: Clock,
        disk: apply.Disk,
        files: transfer.Files,
        source: transfer.Source,
        record_: record.Record | None = None,
        base: Base | None = None,
        aside: asides.Aside | None = None,
        founder: bool = False,
        rule: names.Rule | None = None,
        limit: int | None = None,
        paused: bool = False,
        part: int = transfer.PART,
        span: int = transfer.SPAN,
        name: Callable[[], str] = lambda: "",
        names_: Callable[[], Mapping[str, str]] = dict,
        members: Callable[[], Collection[str]] = tuple,
        save_record: Callable[[record.Record], bool] = lambda r: True,
        save_base: Callable[[Base], bool] = lambda b: True,
        save_aside: Callable[[asides.Aside], bool] = lambda a: True,
        drop_batch: Callable[[], object] = lambda: None,
        synced: Callable[[], str | None] = lambda: None,
        keep_synced: Callable[[str], object] = lambda identity: None,
        history_: Callable[[history.Entry], object] = lambda entry: None,
        blobs: Callable[[], Collection[str]] = tuple,
        on_plan: Callable[[record.Plan], object] = lambda plan: None,
        new_identity: Callable[[], str] = lambda: str(uuid.uuid4()),
        drop_log: Callable[[logs.Chain], bool] = lambda chain: True,
        save_marks: Callable[[logs.Chain], bool] = lambda chain: True,
    ) -> None:
        self.library, self.computer, self.clock = library, computer, clock
        self.log, self.keeper, self.record, self.base = log_, keeper, record_, base
        self.aside = aside or asides.Aside()
        self.disk, self.files, self.source = disk, files, source
        self.founder, self.rule = founder, rule
        self.part, self.span = part, span
        self.name, self.names, self.members = name, names_, members
        self.save_record_, self.save_base, self.save_aside = save_record, save_base, save_aside
        self.drop_batch, self.synced, self.keep_synced = drop_batch, synced, keep_synced
        self.history, self.blobs, self.on_plan = history_, blobs, on_plan
        self.new_identity = new_identity
        self.drop_log, self.save_marks = drop_log, save_marks
        self.marked: dict[str, logs.Marks] = {}  # each log's marks as last kept
        self.leftovers = False  # the files a crash left below each log's base: removed once
        self.clean = False  # the last batch left the folder as the entries landed: all done
        self.unwritten = False  # record.json not written by its last write: tried again
        self.planned_sign: tuple[Any, ...] | None = None  # what the last plan depended on
        self.ran_record: record.Record | None = None  # the record the last batch left
        self.fetched = 0  # files fetched whole so far: each may make a plan
        self.snap_made: tuple[Any, list[wire.Message]] | None = None  # the last snapshot made
        self.unbatched = False  # batch.json kept until the record of its batch is written
        self.rescan: set[str] = set()  # where a run stopped for a scan, until a scan has run
        self.looked: set[str] = set()  # where a scan has looked since: the next run's `scanned`
        self.bucket = transfer.Bucket(limit, clock.monotonic())
        self.transfers = transfer.Transfers(files, clock, self.bucket, paused=paused)
        self.links: dict[Link, _Link] = {}
        self.parsed: dict[tuple[str, int], logs.Entry] = {}
        # a snapshot wanted (FILL, BACK) and, once taken, its sender's positions to catch up with
        self.want = FILL if base is None and not founder else ""
        # a founder with its record and no base (base.json lost, M4 of the S9 review): compared
        # back in from a member's base, else, past REBASE_S, its base made again from its folder
        self.rebase_at: float | None = None
        # when a fill with nothing more to come has waited long enough, and whether the snapshot
        # wanted is the new one it then asked (`_unstick`)
        self.stuck_at: float | None = None
        self.refill = False
        if base is None and founder and record_ is not None:
            self.want, self.rebase_at = BACK, clock.monotonic() + REBASE_S
        self.filling: record.Snapshot | None = None
        self.back_in = self.rebase_at is not None
        if base is not None and base.fill is not None:  # a fill a restart cut short (H1)
            self.filling = record.Snapshot(library, "", base.seen, {}, upto=base.fill)
            self.back_in = base.back
        self.retry: frozenset[asides.Song] = self.aside.due(asides.START)
        self.due = True  # a batch to plan: at start, and after each change that lands something
        self.busy = False  # a batch planned and not yet ran
        self.written_ms = 0  # when the record was last written (UTC ms): `record.stale`
        self.wants: list[transfer.Want] = []
        self.swept = False
        self.outcome: merge.Outcome | None = None
        self.plan: apply.Plan | None = None
        self.last = ""
        self.stopped = ""
        self.away: tuple[str, ...] = ()
        self.alone: tuple[str, ...] = ()
        self.comparing: Comparing | None = None
        self.filled_by = ""  # the computer whose snapshot this folder is filled from
        self.kept: tuple[listings.Listing, ...] = ()
        self.unnamed: tuple[listings.Listing, ...] = ()
        self.dismissals: tuple[tuple[str, bool], ...] = ()
        self.taken_since: dict[tuple[str, str], Any] = {}  # (`dismissals_taken`, a batch running)
        # the log's and the transfer's, by the other: the latest only (L3 of the S9 review)
        self.events: deque[tuple[str, object]] = deque(maxlen=EVENTS)
        self.theirs = False  # another computer holds the shared folder's claim: nothing synced
        self.unheard = False  # a scan waited for a member's word: done again once one is heard
        self.cut = False  # a batch.json left that couldn't be read: a fresh identity (A8.12)
        self.claimed = False  # the folder taken over by its claim (A8.18): synced here from now on

    # ----- small helpers

    def now_ms(self) -> int:
        return round(self.clock.now().timestamp() * 1000)

    def entry(self, identity: str, n: int) -> logs.Entry:
        e = self.parsed.get((identity, n))
        if e is None:
            if len(self.parsed) >= PARSED:  # entries read are kept while few (L3)
                self.parsed.clear()
            data = self.keeper.read(identity, n)
            assert data is not None, f"{identity} {n} is held but can't be read"
            e = self.parsed[identity, n] = logs.read(data)
        return e

    def keep_record(self, rec: record.Record, defer: bool = False) -> None:
        """The record taken (a batch's, a scan's, or a save's through the journal) and kept; a
        development build's aliases of fingerprints (`nonsound`) dropped: the fingerprint leaves
        MusiKata's fields out, so a tag written never changes it (A8.12). `defer`: written
        later (`write_record`), with the next batch or minute."""
        rec = replace(rec, extra={k: v for k, v in rec.extra.items() if k != "nonsound"})
        self.record = rec
        self.written_ms = self.now_ms()
        if defer:  # a save's (M7 of the S9 review): written with the next batch or minute; a
            self.unwritten = True  # crash before is a record behind its own log, brought up
            return
        self.unwritten = not self.save_record_(rec)
        if self.unwritten:
            log.warning("record.json couldn't be written: batches wait until it is")

    def write_record(self) -> bool:
        """record.json written again where the last write failed (M5 of the S9 review), then a
        batch's batch.json, kept until then, let go of; whether the record is written."""
        if self.unwritten and self.record is not None:
            self.unwritten = not self.save_record_(self.record)
            if self.unwritten:
                log.warning("record.json couldn't be written: batches wait until it is")
            if not self.unwritten and self.unbatched:
                self.unbatched = False
                self.drop_batch()
        return not self.unwritten

    @property
    def founding(self) -> bool:
        """Whether the next scan founds the library (its rows' whole hashes wanted), or makes
        a founder's lost base again (`rebasing`)."""
        return (self.record is None and self.base is None and self.founder) or self.rebasing

    @property
    def rebasing(self) -> bool:
        """A founder with no base whose members gave none by REBASE_S: its next scan makes it."""
        return (self.rebase_at is not None and self.base is None
                and self.clock.monotonic() >= self.rebase_at)  # fmt: skip

    # ----- connections

    def connect(self, link: Link, other: str, newer: bool = False) -> Out:
        """A `sync` connection to `other` is ready (`newer`: it writes a newer log format)."""
        ex = logs.Exchange(self.log, self.keeper, self.clock, other)
        tex = transfer.Exchange(self.transfers, self.source, other, part=self.part, span=self.span)
        mux = transfer.Mux(self.bucket, self.clock)
        lk = self.links[link] = _Link(other, ex, tex, mux, newer)
        out = Out()
        self._log_out(out, link, lk, ex.start())
        self._ask(out)
        self._tx_out(out, link, lk, tex.pump())
        return out

    def closed(self, link: Link) -> Out:
        lk = self.links.pop(link, None)
        out = Out()
        if lk is None:
            return out
        lk.closed = True
        lk.tex.end()
        self._ask(out)  # a snapshot it was asked for: of another now
        for k, other in self.links.items():  # its fetch freed: another may take it
            self._tx_out(out, k, other, other.tex.pump())
        return out

    def receive(self, link: Link, item: wire.Have | wire.Entry | Item, logged: bool) -> Out:
        """One item a connection carried: one of the log's (`logged`: a `have`, an `entry`, or its
        data), else one of the layer above's (the transfer's, a snapshot's)."""
        out = Out()
        lk = self.links.get(link)
        if lk is not None:
            self._received(out, link, lk, item, logged)
            if self.filling is not None:
                self._unstick(self.clock.monotonic())
        return out

    def _received(
        self, out: Out, link: Link, lk: _Link, item: wire.Have | wire.Entry | Item, logged: bool
    ) -> None:
        if logged:
            if isinstance(item, wire.Data):
                lk.mux.received(item.chunk)
            self._log_out(out, link, lk, lk.exchange.receive([item]))  # type: ignore[list-item]
        elif isinstance(item, dict) and item.get("type") == ASK:
            self._asked(out, link, lk, item)
        elif isinstance(item, dict) and item.get("type") == record.TYPE:
            self._part(out, link, lk, item)
        else:
            self._tx_out(out, link, lk, lk.tex.receive([item]))  # type: ignore[list-item]

    def pump(self) -> Out:
        """The log grew here (a save, a scan), time passed, a pause or the limit changed: every
        connection told and pumped."""
        out = Out()
        now = self.clock.monotonic()
        for lk in self.links.values():  # a giver silent past PART_S: another asked (M6)
            if lk.gather is not None and now >= lk.gather_at:
                log.warning(
                    "a snapshot's part from %s didn't come: another copy is asked", lk.other
                )
                lk.gather, lk.again_at = None, now + ASK_AGAIN_S
        for link, lk in list(self.links.items()):
            self._log_out(out, link, lk, lk.exchange.pump())
            self._send(out, link, lk, lk.mux.pump())
            self._tx_out(out, link, lk, lk.tex.pump())
        self._unstick(now)
        self._ask(out)
        out.scan = out.scan or self.rebasing  # the founder's base made again by a scan
        return out

    def _unstick(self, now: float) -> None:
        """A fill that waits for entries no connected copy has (its snapshot's giver had applied
        them, then lost them: its folder put back from a backup, its log cut): once it has held
        all they hold for STUCK_S, a new snapshot is asked, whose giver holds what it names. The
        fill goes on until that comes, so nothing is planned over a folder not yet compared."""
        heard = [lk for lk in self.links.values() if not lk.closed and lk.exchange.heard]
        waits = self.filling is not None and not self.want and bool(heard) and not any(
            n > (self.log.chains[k].highest if k in self.log.chains else 0)
            for lk in heard for k, (n, _) in lk.exchange.their.items()
        )  # fmt: skip
        if not waits:
            self.stuck_at = None
        elif self.stuck_at is None:
            self.stuck_at = now + STUCK_S
        elif now >= self.stuck_at:
            log.warning("the fill waits for entries no copy has: a new snapshot is asked")
            self.stuck_at, self.refill = None, True
            self.want = BACK if self.back_in else FILL

    def deadline(self) -> float | None:
        """When to `pump` next (monotonic seconds); None until something changes."""
        times = []
        for lk in self.links.values():
            times += [t for t in (lk.tex.deadline(), lk.mux.deadline()) if t is not None]
            if self.want and lk.gather is None and lk.again_at > self.clock.monotonic():
                times.append(lk.again_at)
            if lk.gather is not None:
                times.append(lk.gather_at)
        if self.rebase_at is not None and self.base is None:
            times.append(self.rebase_at)
        if self.stuck_at is not None:
            times.append(self.stuck_at)
        return min(times) if times else None

    def _send(self, out: Out, link: Link, lk: _Link, items: Sequence[Item]) -> None:
        if not lk.closed:
            out.add(link, items)

    def _log_out(self, out: Out, link: Link, lk: _Link, got: logs.Out) -> None:
        if self.unheard and lk.exchange.heard:  # a member's word: the scan that waited, again
            self.unheard, out.scan = False, True
        grew = broken = False
        for ev in got.events:
            self.events.append((lk.other, ev))
            if isinstance(ev, logs.Stored):
                grew = True
            elif isinstance(ev, logs.Broken):
                broken = True
                log.warning("the connection to %s closes: %s", lk.other, ev.reason)
            elif isinstance(ev, logs.TooFar):
                lk.far.add(ev.log)
            elif isinstance(ev, logs.Behind) and not self.want:
                self.want, self.back_in = BACK, True  # too far behind: compared back in
            elif isinstance(ev, logs.Stuck | logs.Refused | logs.Forked):
                log.warning("sync with %s: %s", lk.other, ev)
        if broken:
            out.close.append(link)
            lk.closed = True
            return
        self._send(out, link, lk, lk.mux.log(got.send))
        if grew:
            out.batch = self.due = True
            self.transfers.changed()
            for k, other in self.links.items():
                if k != link and not other.closed:
                    self._log_out(out, k, other, other.exchange.pump())

    def _tx_out(self, out: Out, link: Link, lk: _Link, got: transfer.Out) -> None:
        freed = False
        for ev in got.events:
            self.events.append((lk.other, ev))
            if isinstance(ev, transfer.Fetched):
                self.fetched += 1
                out.batch = self.due = True
            elif isinstance(ev, transfer.Unheld):  # no folder nor trash holds it (A8.14)
                w = ev.want
                song = (w.path, w.hash or w.sha256)
                why = "no copy holds it, nor any trash"
                self.aside = self.aside.put(song, asides.UNHELD, why, self.now_ms())
                self.save_aside(self.aside)
            elif isinstance(ev, transfer.FREED):
                freed = True
        self._send(out, link, lk, lk.mux.transfer(got.send))
        if freed:
            for k, other in self.links.items():
                if k != link and not other.closed:
                    self._tx_out(out, k, other, other.tex.pump())

    # ----- the snapshot

    def _ask(self, out: Out) -> None:
        """A snapshot wanted and none under way: asked of the first connection that may have one."""
        if not self.want or any(lk.gather is not None for lk in self.links.values()):
            return
        now = self.clock.monotonic()
        for link, lk in self.links.items():
            if not lk.closed and lk.again_at <= now:
                lk.gather, lk.gather_at = record.Assembler(), now + PART_S
                self._send(out, link, lk, lk.mux.log([{"type": ASK, "part": 0}]))
                return

    def _asked(self, out: Out, link: Link, lk: _Link, m: Mapping[str, Any]) -> None:
        part = m.get("part")
        if "none" in m:  # the other has none to give yet: another, or it again later
            lk.gather, lk.again_at = None, self.clock.monotonic() + ASK_AGAIN_S
            self._ask(out)
            return
        if type(part) is not int or part < 0:
            return
        if part == 0 or lk.snap is None:  # one snapshot made per base, whoever asks (M6)
            lk.snap = self._snapshot()
        if lk.snap is None:
            why = "this copy has no merge base yet"
            self._send(out, link, lk, lk.mux.log([{"type": ASK, "none": why}]))
        elif part < len(lk.snap):
            self._send(out, link, lk, lk.mux.log([lk.snap[part]]))
            if part == len(lk.snap) - 1:  # its last part sent: its memory let go of
                lk.snap = self.snap_made = None

    def _snapshot(self) -> list[wire.Message] | None:
        if self.base is None or self.want:
            return None
        positions = record.positions(self.log)
        key = (id(self.base), tuple(sorted(positions.items())))
        if self.snap_made is not None and self.snap_made[0] == key:
            return self.snap_made[1]
        snap = record.snapshot(self.library, self.log.own, self.base.library, self.base.seen,
                               positions)  # fmt: skip
        try:
            parts = record.parts(snap)
        except record.RecordError as e:
            log.warning("a snapshot couldn't be made: %s", e)
            return None
        self.snap_made = (key, parts)
        return parts

    def _part(self, out: Out, link: Link, lk: _Link, m: Mapping[str, Any]) -> None:
        if lk.gather is None:
            return
        try:
            snap = lk.gather.feed(m)
        except record.RecordError as e:
            log.warning("a snapshot from %s refused: %s", lk.other, e)
            lk.gather, lk.again_at = None, self.clock.monotonic() + ASK_AGAIN_S
            self._ask(out)
            return
        if snap is None:
            part = m.get("part")
            nxt = part + 1 if isinstance(part, int) else 0
            lk.gather_at = self.clock.monotonic() + PART_S
            self._send(out, link, lk, lk.mux.log([{"type": ASK, "part": nxt}]))
            return
        lk.gather = None
        self.filled_by = lk.other
        self.took(snap)
        out.batch = True

    def took(self, snap: record.Snapshot) -> None:
        """A snapshot taken (A8.10): its base this copy's merge base, its logs carried on from
        there; the folder planned once the entries after it are applied."""
        if snap.library != self.library:
            log.warning("a snapshot of another library passed by")
            return
        self.base = Base(snap.base, dict(snap.seen), dict(snap.upto), self.back_in, self.filled_by)
        for problem in record.carry_on(self.log, snap.seen):
            log.warning("the snapshot: %s", problem)
        if not self.save_base(self.base):
            log.warning("base.json couldn't be written: a snapshot is taken again at the start")
        self.filling, self.want, self.due, self.refill = snap, "", True, False
        self.rebase_at = None
        self.parsed.clear()

    # ----- applying

    def applied_entries(self, applied: Mapping[str, int]) -> list[logs.Entry]:
        """The entries landed over the base, up to `applied` of each log."""
        out = []
        base = self.base.seen if self.base is not None else {}
        for identity, chain in sorted(self.log.chains.items()):
            first = max(chain.base, base.get(identity, (0, ""))[0]) + 1
            for n in range(first, min(applied.get(identity, 0), chain.highest) + 1):
                out.append(self.entry(identity, n))
        return out

    def ready(self) -> dict[str, int]:
        """How far each log may be applied now (`merge.ready`, a save's parts together)."""
        held = [self.entry(k, n) for k in self.log.chains for n in self.log.applicable(k)]
        held = journal.complete(held)
        base = self.base.seen if self.base is not None else {}
        floor = {k: max(c.base, base.get(k, (0, ""))[0]) for k, c in self.log.chains.items()}
        return merge.ready(self.log.applied, held, floor)

    def batch(self) -> Batch | None:
        """The next batch, worked out here and now (the engine takes the three steps apart)."""
        begun = self.begin()
        return self.planned(begun, begun.work()) if begun is not None else None

    def begin(self) -> Begun | None:
        """The next batch begun, when one is due and none runs: what it is worked out from (its
        `work` needs nothing of this copy's, so a save goes on meanwhile); None while there is
        nothing to do, no record or base yet, or a fill waits for the entries its snapshot's
        sender had applied."""
        if not self.due or self.busy or self.theirs or self.record is None or self.base is None:
            return None
        if not self.write_record():  # the last record not written: nothing more made (M5)
            return None
        self.due = False
        applied = self.ready()
        # nothing landed since a batch that left nothing undone, and nothing else a plan reads
        # changed: no plan (M7 of the S9 review: 2 s at 50,000 songs). A save's own entries
        # land too (a merge rule may act on them here: a renamed file's name back after a trash)
        sign = self._signature(applied)
        if (self.clean and self.filling is None and sign == self.planned_sign
                and self.record is self.ran_record):  # fmt: skip
            return None
        self.planned_sign = sign
        entries = self.applied_entries(applied)
        ahead = {(k, n) for k, c in self.log.chains.items() for n in c.ahead}
        landed = None
        if self.filling is not None:
            if not all(applied.get(k, 0) >= n for k, (n, _) in self.filling.upto.items()):
                for k, n in applied.items():  # the entries before the fill's end are applied
                    self.log.mark_applied(k, n)
                return None
            landed = merge.land(self.base.library, entries, ahead)
            self._planned(landed)  # the record and the changes set aside are its from here
        members = set(self.members()) | {self.computer}
        senders = sorted({e.computer for e in entries if e.computer and e.computer != self.computer
                          and self.log.applied.get(e.log, 0) < e.n})  # fmt: skip
        looked, self.looked, self.busy = frozenset(self.looked), set(), True
        return Begun(self.base.library, entries, ahead, applied, self.record, self.aside,
                     self.retry, names.rule_of(entries, members, own=self.rule), self.computer,
                     tuple(senders), looked, landed, self.kept)  # fmt: skip

    def planned(self, begun: Begun, worked: Worked) -> Batch:
        """The batch `begun`, worked out: to run. What was saved, received or set aside since it
        began is as what comes while it runs (`ran`)."""
        out, p, entries = worked.outcome, worked.plan, begun.entries
        found = begun.record.extra.get(VALUED)
        mine, upto = own_values(entries, self.log.own, found if isinstance(found, int) else 0)
        written = written_values(begun.record) | mine
        held = {c.path for c in begun.aside.changes.values() if c.reason == asides.LISTING}
        values = {
            k: v for k, v in values_due(out.library.values, written).items() if k[1] not in held
        }  # a playlist that differs waits for its choice (R20.22)
        self.outcome, self.plan = out, p
        self._listings(out, p, entries, worked.missing)
        return Batch(p, dict(worked.rows), begun.aside, begun.applied, begun.senders, values,
                     self.now_ms(), self.library, self.computer, out, scanned=begun.scanned,
                     written=written, upto=upto, recorded=begun.record.rows,
                     retry=frozenset(begun.retry), comparing=self.comparing)  # fmt: skip

    def _signature(self, applied: Mapping[str, int]) -> tuple[Any, ...]:
        """What a plan reads but the record (the one the last batch left, `ran_record`): the
        entries applied, the changes set aside and those to try again, the files fetched, the
        values written, where a scan looked, the names' rule and the members."""
        return (
            tuple(sorted(applied.items())),
            tuple(sorted((k, repr(v)) for k, v in self.aside.changes.items())),
            self.retry, self.fetched, merge.canonical(sorted(
                [list(k), v] for k, v in written_values(self.record).items())),
            frozenset(self.looked), self.rule, tuple(sorted(self.members())),
        )  # fmt: skip

    def _planned(self, out: merge.Outcome) -> None:
        """A fill caught up (A8.12): what the folder holds planned against the library; what
        differs held for the comparison, what only it holds left where it is."""
        assert self.filling is not None and self.record is not None
        mine = dict(self.record.rows)
        p = record.plan(record.library_rows(out.library), mine, back_in=self.back_in)
        now = self.now_ms()
        for h in p.held:
            if h.mine is not None:
                self.aside = self.aside.hold((h.mine.path, h.mine.ident or ""), "first pairing",
                                             now)  # fmt: skip
        if self.back_in:  # the others may have trashed them while it was away: listed (R20.14)
            mine_ = listings.alone([(r.path, r.ident) for r in p.here], self.computer)
            self.kept = tuple(sorted({x.id: x for x in (*self.kept, *mine_)}.values(),
                                     key=lambda x: x.id))  # fmt: skip
        self.alone = ()  # sent to every copy as new files (`_compared`)
        rec = self.record.after(self.log, mine)
        self.save_aside(self.aside)  # the holds first, then the record, then the fill done
        self.keep_record(rec.compared() if self.back_in else rec)
        assert self.base is not None
        lists = {k: v for (scope, k), v in out.library.values.items() if scope == merge.LIST}
        # logged by the batch that follows (it reads whole hashes); base.json says the fill is
        # under way until then, so a crash before makes the plan again
        assert self.base is not None
        other = self.base.by or min(self.members(), default=self.computer)
        self.comparing = Comparing(p, other, self.back_in, lists)
        self.filling, self.back_in = None, False
        if self.refill:  # what it waited for came after all: no new snapshot
            self.refill, self.want = False, ""
            for lk in self.links.values():
                lk.gather = None
        try:
            self.on_plan(p)
        except Exception:
            log.exception("a fill's plan couldn't be handed on")

    def _listings(
        self,
        out: merge.Outcome,
        p: apply.Plan,
        entries: Sequence[logs.Entry],
        missing: Sequence[listings.Listing],
    ) -> None:
        held = {(e.log, e.n) for e in entries}
        found = listings.worked_out(out.conflicts)
        closed = listings.closed(entries)  # a kept listing a choice of which landed
        # a song only here until it isn't: sent to every copy (the library's then), or gone
        strays = {(r.path, r.ident) for r in p.stray}
        kept = [x for x in self.kept if x.field != listings.MISSING
                and (x.field != listings.ALONE or set(x.songs) <= strays)]  # fmt: skip
        kept = [x for x in kept if not (listings.differs(x) and not x.entries <= held
                                        and listings.by_hand(x, entries))]  # fmt: skip
        self.kept = tuple(sorted([*listings.combine(kept, found, held, closed), *missing],
                                 key=lambda x: x.id))  # fmt: skip
        if p.unnamed:
            idents = {path: f.ident for path, f in out.library.files.items()}
            members = set(self.members()) | {self.computer}
            rules = names.member_rules(entries, members)
            who = {path: names.blame(path, why, rules) for path, why in p.unnamed}
            self.unnamed = tuple(listings.unnamed(dict(p.unnamed), idents, who))
        else:
            self.unnamed = ()

    def ran(self, job: Batch, done: Done) -> Out:
        """A batch's run kept (on the sync thread): its entries applied, the record and the
        changes set aside written, what it still waits for handed to the transfers, its
        Change history entry; batch.json removed last."""
        assert self.record is not None
        ran, out = done.ran, Out()
        self.busy = False
        before = {k: self.log.applied.get(k, 0) for k in job.applied}
        for k, n in job.applied.items():
            self.log.mark_applied(k, n)
        rows = rows_merged(job.rows, ran.rows, self.record.rows)
        for p, r in done.rows.items():
            if job.rows.get(p) != self.record.rows.get(p):
                continue  # a save wrote it meanwhile (L1 of the S9 review): the save's row stands
            if r is None:
                rows.pop(p, None)
            else:
                rows[p] = r
        rec = self.record.after(self.log, rows)
        written = dict(job.written) | dict(done.values) | self.taken_since
        self.taken_since = {}
        # this copy's own saves made while the batch ran (the run holds no lock): a value both
        # wrote is in the store as whichever wrote last, so it is written again next batch
        own = self.log.own
        first = max(job.upto, self.log.chain(own).base) + 1
        since, valued = own_values([self.entry(own, n) for n in range(
            first, self.log.highest(own) + 1)], own, job.upto)  # fmt: skip
        for key, value in since.items():
            if key in done.values:
                written.pop(key, None)
            else:
                written[key] = value
        rec = with_values(rec, written) if written or VALUES in rec.extra else rec
        self.keep_record(replace(rec, extra={**rec.extra, VALUED: valued}))
        self.ran_record = self.record
        self.dismissals = dismissals_due(job.outcome.library.values, written)
        added = {k: c for k, c in self.aside.changes.items() if k not in job.aside.changes}
        kept = ran.aside.moot(job.plan.songs)
        self.aside = replace(kept, changes={**kept.changes, **added})
        self.save_aside(self.aside)
        self.retry = self.retry - job.retry  # those asked for since it began: the next one's
        self.stopped, self.away = ran.stopped or "", ran.away
        if ran.stopped is None:
            if self.unwritten:  # its record not written: batch.json says what sync made
                self.unbatched = True
            else:
                self.drop_batch()
        if done.rescan:  # a playlist changed outside since the record: logged first
            out.scan = self.due = True
        if ran.stopped == apply.RESCAN:  # scanned, then told the next run (H2 of S9's review)
            self.rescan.add(ran.detail)
            out.scan = True
        if done.sent:
            self._send_back(done.sent, out)
        if done.compared is not None and job.comparing is self.comparing:
            self._compared(done.compared, out)
        # here, as the changes set aside are this batch's until now; and not by one planned before
        # the comparison was logged, whose listings aren't worked out yet
        if job.comparing is None and self.comparing is None:
            self._settle_held()
        done_ids = {id(s) for s in ran.done}
        left = [s for s in job.plan.steps if id(s) not in done_ids]
        pl = job.plan
        self.clean = (ran.stopped is None and not left and not ran.waiting
                      and not self.aside.changes
                      and not (pl.waiting or pl.held or pl.unnamed))  # fmt: skip
        self.wants = transfer.wants_of(left, have=self.blobs())
        self.transfers.members = frozenset(self.members())  # all say none: its bytes are nowhere
        if any(isinstance(e, transfer.Fetched) for e in self.transfers.want(self.wants)):
            self.fetched += 1
            out.batch = self.due = True
        if not self.swept:  # at start: waiting files no want wants removed
            self.swept = True
            self.transfers.sweep()
        if ran.done:
            names_ = self.names()
            entry = journal.received_entry(list(ran.done), job.senders, names_, self.computer,
                                           datetime.fromtimestamp(job.now / 1000, UTC))  # fmt: skip
            self.last = apply.describe(
                list(ran.done), [names_.get(c, "another computer") for c in job.senders]
            )
            if entry is not None:
                try:
                    self.history(entry)
                except OSError as e:
                    log.warning("the received batch's history entry couldn't be written: %s", e)
        if any(self.log.applied.get(k, 0) > before[k] for k in before):
            out.take(self.pump())
        if self.due:
            out.batch = True
        return out

    def _send_back(self, rows: Sequence[Row], out: Out) -> None:
        """The files another copy's Keep them kept here that it hadn't seen (they came after it),
        logged as files, as that copy logged those it named: back on every copy (R20.16)."""
        assert self.record is not None
        try:
            e = self.log.make(self.computer, self.now_ms(), logs.FILE, "Kept, and sent back",
                              apply.send_back(rows), name=self.name())  # fmt: skip
        except (logs.OwnLogCut, logs.EntryError) as err:
            log.warning("the files kept weren't sent back: %s", err)
            return
        if self._kept(e):
            self.keep_record(self.record.after(self.log, self.record.rows), defer=True)
            out.batch = self.due = True
            out.take(self.pump())

    def _compared(self, made: compare.Made, out: Out) -> None:
        """A fill's comparison logged (R20.22): what differs, then what only this copy holds and
        its song of two at one path, as new files; the fill then done."""
        assert self.record is not None and self.base is not None and self.comparing is not None
        n = len(made.differs)
        said = f"{n:,} {'song differs' if n == 1 else 'songs differ'} from the library's"
        sent = "Files of the folder paired"
        for kind, words, changes in (
            (logs.DIFFERS, said, made.differs), (logs.FILE, sent, made.files)
        ):  # fmt: skip
            for part in compare.split(changes):
                try:
                    e = self.log.make(self.computer, self.now_ms(), kind, words, part,
                                      name=self.name())  # fmt: skip
                except (logs.OwnLogCut, logs.EntryError) as err:
                    log.warning("the comparison isn't logged now: %s", err)
                    return  # tried again with the next batch, and at the next start
                if not self._kept(e):
                    return
        # a song of two at one path is the log's now, kept beside the other: no longer held
        both = {(h.mine.path, h.mine.ident or "") for h in self.comparing.plan.held
                if h.mine is not None and compare.both_songs(h)}  # fmt: skip
        self.aside = self.aside.cleared(both)
        self.save_aside(self.aside)
        self.keep_record(self.record.after(self.log, self.record.rows), defer=True)
        self.comparing = None
        self.base = replace(self.base, fill=None, back=False)
        if not self.save_base(self.base):
            log.warning("base.json couldn't be written: the fill's plan is made again at start")
        out.batch = self.due = True
        out.take(self.pump())

    def _settle_held(self) -> None:
        """The songs held by the comparison let go of once none of their listings waits (A8.12):
        their changes go on."""
        waiting = [x for x in self.kept if listings.differs(x)]
        hashes = {h for x in waiting for _, h in x.songs if h}
        paths = {p for x in waiting for p, _ in x.songs} | {x.key for x in waiting if x.key}
        done = {k for k, c in self.aside.changes.items() if c.reason == asides.LISTING
                and k[1] not in hashes and k[0] not in paths}  # fmt: skip
        if done:
            self.aside = self.aside.cleared(done)
            self.save_aside(self.aside)
            self.due = True

    def failed(self, job: Batch | None) -> Out:
        """A batch's run raised, or working it out did (`job` None) (M3 of the S9 review): nothing
        it did is taken, the record kept as it was, and the folder planned again at its next scan
        (`RAISED`, what the card says), never left waiting on a batch that will never end."""
        self.busy, self.clean, self.planned_sign = False, False, None
        self.stopped = RAISED
        steps = f"of {len(job.plan.steps)} steps" if job is not None else "being planned"
        log.warning("a batch %s raised: planned again at the next scan", steps)
        return Out()

    def recover(
        self,
        doc: Mapping[str, Any] | None,
        look: Callable[[str], Row | None],
        leftover: Callable[[str, str], None] | None = None,
        away: Callable[[str], str | None] | None = None,
        respelled: Callable[[str, str], str | None] | None = None,
        spelling: Callable[[str], str | None] | None = None,
        holds: Callable[[str, str, Any], bool] | None = None,
    ) -> bool:
        """At start, before any scan (A8.13): a `batch.json` a crash left (`doc`, as read) looked
        at on the disk (`apply.recover`), each step done taken into the record as sync's, then
        removed; the batch is planned again. One that can't be read is a cut (A8.12): False, the
        folder then takes a fresh identity at its next scan, its half-made writes never logged as
        this computer's."""
        if doc is None:
            return True
        try:
            found = apply.batch_of(doc)
        except apply.BatchError as e:
            log.warning("batch.json can't be read (%s): the folder is compared again", e)
            self.drop_batch()
            self.cut = True
            return False
        if self.record is not None:
            rows = apply.recover(found, self.record.rows, look, leftover, away, respelled,
                                 spelling, holds)  # fmt: skip
            self.keep_record(replace(self.record, rows=rows))
        self.drop_batch()
        self.due = True
        return True

    def retry_now(self, why: str, paths: Collection[str] = ()) -> None:
        """The songs set aside tried again (`aside.due`): after a scan, on Retry, as a song stops
        playing."""
        due = self.aside.due(why, paths)
        if due:
            self.retry, self.due = self.retry | due, True

    # ----- the scan

    def scanned(self, scan: Scan) -> Out:
        """A scan's rows (on the sync thread): a first record taken, or the checks then the
        difference logged (the module's "The scan")."""
        out = Out()
        if self.theirs:  # another sharer syncs this folder: it logs what changed (A8.18)
            return out
        if self.record is None:
            # (a founder with a base and no entry at all stopped between the two, at its first scan)
            synced = self.base is not None and (not self.founder or self.base.seen or any(
                c.highest for c in self.log.chains.values()))  # fmt: skip
            if synced and self.filling is None:  # its record lost: compared, never begun anew
                self._afresh(out, scan, record.MISSING)
                return out
            self._first(scan)
            out.batch = self.due = True
            return out
        if self.rebasing:
            self._rebase(scan)
        if record.stale(scan.started, self.written_ms):
            out.scan = True  # a batch closed while it ran: done again
            return out
        if self.outcome is not None:  # the exclusions landed, which the folder may lack yet
            landed = excluded_of(self.outcome.library)
            if not set(landed) <= set(scan.excluded):
                scan = replace(scan, excluded=sorted({*scan.excluded, *landed}))
        if self.stopped == RAISED:  # the last run raised: tried again
            self.due = True
        if self.rescan:  # a run stopped for this scan: the next one is told it looked there
            self.looked |= self.rescan
            self.rescan.clear()
            self.due = True
        verdict = self._check()
        if verdict.what == record.UP:  # behind its own log: brought up, nothing logged again
            own = self.log.own
            past = [self.entry(own, n) for n in range(self.record.n + 1,
                                                       self.log.highest(own) + 1)]  # fmt: skip
            self.keep_record(record.bring_up(self.record, past))
            verdict = self._check()
        self.unheard = verdict.what == record.WAIT and verdict.why == record.UNHEARD
        if verdict.what == record.LOG:
            self._log_scan(out, scan)
        elif verdict.what == record.FRESH:
            self._afresh(out, scan, verdict.why)
        elif verdict.what == record.COMPARE and not self.want and self.filling is None:
            self.keep_record(replace(self.record, rows=dict(scan.rows)))
            self.want, self.back_in = BACK, True
            out.take(self.pump())
        self.retry_now(asides.SCAN)
        out.batch = out.batch or self.due
        return out

    def _afresh(self, out: Out, scan: Scan, why: str) -> None:
        """A fresh log identity taken (A8.12's checks, `why`), and the folder compared back in."""
        log.warning("this folder takes a fresh log identity: %s", record.WHY.get(why))
        identity = self.new_identity()
        self.log.own = identity
        self.keep_synced(identity)
        # nothing logged until compared: its rows are what the comparison plans
        fresh = record.fresh(self.library, identity, self.computer)
        self.keep_record(replace(fresh, rows=dict(scan.rows)))
        self.cut = False
        self.want, self.back_in = BACK, True
        out.take(self.pump())

    def _first(self, scan: Scan) -> None:
        rows = dict(scan.rows)
        if self.founding:  # the library before the log: the merge base, each whole hash known
            whole = scan.whole or (lambda p: None)
            rows = {p: r if r.sha256 else replace(r, sha256=whole(p)) for p, r in rows.items()}
            rows = {p: r for p, r in rows.items() if r.sha256}
            self.base = Base(library_of(rows, starting(scan)), {})
            if not self.save_base(self.base):
                log.warning("base.json couldn't be written")
        self.keep_synced(self.log.own)
        rec = record.start(self.library, self.log.own, self.computer, rows.values())
        held = starting(scan) if self.base is not None and not self.log.applied else {}
        self.keep_record(with_values(rec, held) if held else rec)  # its own store's already

    def _rebase(self, scan: Scan) -> None:
        """A founder's lost base made again (M4, decided Dec 12): no member had one to give, so
        none holds one; its folder, as at its first paired scan, is the library before the
        entries it holds past what it applied (its positions), each file by its whole hash, and
        the others fill from it as any newcomer does, their folders compared."""
        whole = scan.whole or (lambda p: None)
        rows = {p: r if r.sha256 else replace(r, sha256=whole(p)) for p, r in scan.rows.items()}
        rows = {p: r for p, r in rows.items() if r.sha256}
        seen = {}
        for k, n in self.log.applied.items():
            fp = self.log.fingerprint_at(k, n)
            if n and fp is not None:
                seen[k] = (n, fp)
        self.base = Base(library_of(rows, starting(scan)), seen)
        if not self.save_base(self.base):
            log.warning("base.json couldn't be written")
        log.warning("no member had a merge base: this founder's folder is the base again")
        self.want, self.back_in, self.rebase_at, self.due = "", False, None, True

    def _check(self) -> record.Verdict:
        assert self.record is not None
        identity, own = self.record.log, self.log.own
        chain = self.log.chain(own)
        heard = heard_of((lk.exchange.their for lk in self.links.values()
                          if lk.exchange.heard), identity)  # fmt: skip
        forked = any(identity in lk.exchange.forked for lk in self.links.values())
        return record.check(
            self.record, library=self.library, synced=self.synced(), heard=heard,
            claimed=self.claimed, forked=forked, cut=self.cut,
            mine=lambda n: self.log.fingerprint_at(identity, n),
            own=(chain.base + 1, chain.highest) if chain.highest else None,
        )  # fmt: skip

    def _log_scan(self, out: Out, scan: Scan) -> None:
        assert self.record is not None
        rec = self.record
        made: dict[str, Row | None] = {}
        for computer, saves in sorted(scan.saves.items()):  # a sharer's saves: its own entries
            fresh = claim.unlogged(saves, rec.shared.get(computer, 0))
            _, rec = claim.log_saves(self.log, rec, computer, saves, self._took_entry)
            for p in claim.touched(fresh):
                made[p] = scan.rows.get(p)
        diff = record.difference(rec.rows, scan.rows, held=scan.held, unreachable=scan.unreachable,
                                 excluded=scan.excluded, included=scan.included, made=made,
                                 whole=scan.whole)  # fmt: skip
        logged: list[record.Change] = []
        for change in diff.changes:
            name = {"name": self.name()} if change.kind in logs.PLACING else {}
            try:
                e = self.log.make(self.computer, self.now_ms(), change.kind, change.description,
                                  [dict(x) for x in change.changes], **name)  # fmt: skip
            except (logs.OwnLogCut, logs.EntryError) as err:
                log.warning("a scan wasn't logged whole (%s): the next scan logs the rest", err)
                break
            if not self._kept(e):
                break
            logged.append(change)
        else:
            self.keep_record(rec.after(self.log, diff.rows))
            entry = journal.found_entry(rec.rows, logged, self.name(), self.computer,
                                        self.clock.now())  # fmt: skip
            if entry is not None:
                try:
                    self.history(entry)
                except OSError as e:
                    log.warning("the scan's history entry couldn't be written: %s", e)
        if logged or scan.saves:
            out.batch = self.due = True
            out.take(self.pump())

    def _took_entry(self, e: logs.Entry) -> None:
        self._kept(e)

    def _kept(self, e: logs.Entry) -> bool:
        if not self.keeper.keep(e):
            log.warning("entry %d of %s couldn't be kept", e.n, e.log)
            return False
        self.log.add(e, self.now_ms())
        self.log.mark_applied(e.log, e.n)
        return True

    def allow(self, rule: names.Rule) -> Out:
        """What the probe found this folder allows (A8.15): this copy's own rule from now on, and
        an `allow` entry logged when it isn't what this computer said last."""
        self.rule = rule
        held = [self.entry(k, n) for k, c in self.log.chains.items()
                for n in range(c.base + 1, c.highest + 1)]  # fmt: skip
        said = names.member_rules(held, {self.computer}).get(self.computer)
        out = Out()
        if said == rule:
            return out
        try:
            e = self.log.make(self.computer, self.now_ms(), logs.ALLOW, "Names this folder allows",
                              [names.allow_change(rule)])  # fmt: skip
        except (logs.OwnLogCut, logs.EntryError) as err:
            log.warning("what this folder allows wasn't logged: %s", err)
            return out
        if self._kept(e):
            out.batch = self.due = True
            out.take(self.pump())
        return out

    # ----- dropping entries (A8.10, decision 3 of Dec 12)

    def drop(self, least: int = 1) -> Out:
        """The drop rule run (`log.drops`: stable entries, and those stored here a year ago that
        a member holds, never one this copy hasn't applied), cut to a set the merge base can
        move over (`closed`), and the base moved forward over them, crash-safe: base.json
        written first (a crash after it leaves entries the base holds, never landed again: they
        are at or below its positions, and this drop, at the next start, takes their files),
        then each log's marks and its files below the new base (`drop_log`). Nothing is dropped
        while a batch is due or runs, while the last one left a step undone (waiting, set aside,
        held, a file to fetch: entries count as applied once their batch ran, and a step the
        base no longer plans would never be made), while a file the entries renamed beside
        another keeps its renamed name (its plain name's return needs them, A8.11), a snapshot is
        wanted or taken, or another sharer syncs the folder; nor with no other member (every
        entry would be stable); nor, with fewer than `least` to drop, at all: the base is landed
        and written whole each time, seconds at 50,000 songs. The others are told the log's new
        first entry (`have`)."""
        out = Out()
        if not self.leftovers:  # once a start: the files a crash left below each log's base
            self.leftovers = True
            for chain in self.log.chains.values():
                if chain.base and self.drop_log(chain):
                    self.marked[chain.identity] = logs.Marks.of(chain)
        if self.base is None:
            return out
        floor = {k: max(c.base, self.base.seen.get(k, (0, ""))[0])
                 for k, c in self.log.chains.items()}  # fmt: skip
        # a log the base passed that still holds what it passed (a crash between base.json and
        # the log's files): dropped to the base
        cut = {k: min(floor[k], c.highest) for k, c in self.log.chains.items()
               if c.base < min(floor[k], c.highest)}  # fmt: skip
        members = list(self.members())
        upto: dict[str, int] = {}
        if (members and not (self.busy or self.want or self.due or not self.clean
                             or self.filling is not None or self.theirs)):  # fmt: skip
            highest = {k: c.highest if c.newer is None else c.newer
                       for k, c in self.log.chains.items()}  # fmt: skip
            upto = closed(self.log.drops(members, self.now_ms()), floor, self.entry, highest)
            if sum(n - floor[k] for k, n in upto.items()) < least:
                upto = {}
        if upto:
            fold = [self.entry(k, n) for k in sorted(upto)
                    for n in range(floor[k] + 1, upto[k] + 1)]  # fmt: skip
            ahead = {(k, n) for k, c in self.log.chains.items() for n in c.ahead}
            landed = merge.land(self.base.library, fold, ahead)
            seen = dict(self.base.seen)
            for k, n in upto.items():
                fp = self.log.fingerprint_at(k, n)
                assert fp is not None
                seen[k] = (n, fp)
            base = Base(landed.library, seen)
            if landed.renamed:
                upto = {}
            elif self.save_base(base):
                self.base = base
            else:
                log.warning("base.json couldn't be written: no entry dropped")
                upto = {}
        dropping = cut | {k: max(n, cut.get(k, 0)) for k, n in upto.items()}
        for k, n in sorted(dropping.items()):
            self.log.drop(k, n)
            chain = self.log.chains[k]
            if self.drop_log(chain):
                self.marked[k] = logs.Marks.of(chain)
            else:
                log.warning("%s: the files of entries dropped stay until the next drop", k)
            self.parsed = {ref: e for ref, e in self.parsed.items() if ref[0] != k or ref[1] > n}
        if dropping:
            log.info("sync: entries dropped to %s, the merge base moved over them", dropping)
            out.take(self.pump())
        return out

    def keep_marks(self) -> None:
        """Each log's marks kept where they changed (when each run of entries was stored, those
        marked ahead, the base), so the year rule counts from the first store across restarts."""
        for k, chain in sorted(self.log.chains.items()):
            marks = logs.Marks.of(chain)
            if self.marked.get(k) != marks and self.save_marks(chain):
                self.marked[k] = marks

    # ----- pause, the limit

    def set_paused(self, paused: bool) -> Out:
        (self.transfers.pause if paused else self.transfers.resume)()
        return self.pump()

    def set_limit(self, rate: int | None) -> Out:
        self.bucket.set(rate, self.clock.monotonic())
        return self.pump()

    # ----- what the app shows

    def dismissals_taken(self, taken: Mapping[str, bool]) -> None:
        """Dismissals the app has taken (`dismissals`): marked so in the record at once (the
        journal's next save starts from it), so that each is taken once; those taken while a
        batch runs are marked again in its record (`ran`)."""
        if self.record is None:
            return
        marks = {(merge.DISMISSED, k): v for k, v in taken.items()}
        if self.busy:
            self.taken_since |= marks
        self.keep_record(with_values(self.record, written_values(self.record) | marks))
        self.dismissals = tuple((k, v) for k, v in self.dismissals if taken.get(k) is not v)

    def renames(self, paths: Iterable[str]) -> tuple[dict[str, str], dict[str, str]]:
        """`names.renames` of `paths` in the library as last worked out, and each one's hash."""
        if self.outcome is None or self.plan is None:
            return {}, {}
        files = self.outcome.library.files
        wanted = [p for p in paths if p in files]
        rule = self.plan.rule or self.rule
        if rule is None:
            return {}, {}
        renamed = names.renames({p: f.added for p, f in files.items()}, wanted, rule)
        idents = {p: files[p].ident for p in renamed}
        return renamed, {p: h for p, h in idents.items() if h is not None}

    def shown(self) -> Shown:
        lines = []
        newer_logs = self.log.newer()
        for lk in self.links.values():
            ex = lk.exchange
            fetching = lk.tex.fetch is not None
            lines.append(Line(lk.other, not lk.closed, not ex.heard or fetching
                              or to_send(self.log, ex.their) > 0, to_send(self.log, ex.their),
                              bool(lk.far), lk.newer, fetching))  # fmt: skip
        files, size = self.transfers.left()
        receiving = sorted({lk.other for lk in self.links.values() if lk.tex.fetch is not None})
        now = self.now_ms()
        p = self.plan
        newer = sorted({self.entry(k, n).computer or k for k, n in newer_logs.items()
                        if self.keeper.size(k, n) is not None})  # fmt: skip
        return Shown(
            tuple(sorted(lines, key=lambda x: x.computer)), files, size, tuple(receiving),
            self.transfers.paused, self.transfers.short,
            self.want or (FILL if self.filling is not None else ""), self.last, self.stopped,
            len(self.aside.changes), self.aside.listed(now), len(p.waiting) if p else 0,
            tuple(h.listing for h in p.held) if p else (), self.away, self.unnamed, self.alone,
            self.kept, tuple(newer), self.dismissals,
        )  # fmt: skip
