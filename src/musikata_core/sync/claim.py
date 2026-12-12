"""A shared folder's claim (A8.18, R20.20): which of the computers sharing a music folder syncs it,
and the saves the others make there, which the claimer logs as theirs. The claim's logic is plain
(`look`, over what `claim.json` holds, this computer's own monotonic clock and what it saw last);
`.musikata/sync/claim.json` and `.musikata/sync/shared/<computer id>.json` are read and written by
the thin edge below, through `store`.

    found = read_claim(root)                       # Found: the claim, or why there is none
    watch, what = look(watch, found, me, members, now=monotonic())
    if what == MINE: renew(root, me, found)        # each minute: its counter raised
    if what == TAKE: take(root, me, found)         # written and read back: held or not
    holds(root, me)                                # apply's `claimed`, before each batch and step

    saves = save(root, me, kind, time, description, changes)     # a sharer's save, once it ends
    entries, record = log_saves(log, record, computer, read_saves(root, computer))
    drop_logged(root, me, record)                  # the sharer: those the record says are logged

**The claim** is `claim.json`: the claiming computer's id and a counter it raises each minute
(`renew`). A sharer reads it each minute (`look`) and remembers what it saw and since when by its
own monotonic clock (`Watch`); the counter still for TAKE_AFTER (10 minutes) there, the sharer may
take it. No time is written, so no two computers' clocks are ever compared, and the claimer's may
be anything. **Sync from this computer** takes it at once (`force`). A claim that is missing (the
folder never synced) or names a computer outside the cluster is taken at once; one empty or broken
is a claim that doesn't move (taken after TAKE_AFTER: a tool half-way through writing it gets the
time to finish). Taking is writing the file whole (`os.replace`) and reading it back (`take`); the
claimer reads it before each batch and each step (`holds`, apply's `claimed`), and one that finds
another's id stops before it writes. Two taking at once end with whichever wrote last: each reads
the other's id back, or its own. The record, the log identity and the folder's sync files are the
folder's, so the taker carries on the log (`handed`: the record now this computer's, A8.12's
checks passing it as synced here).

**The other sharer** syncs nothing itself. It writes each save, once it ends, as an entry of its
own file, `shared/<computer id>.json` (`save`): A8.10's `kind`, `time`, `description` and
`changes`, and a placing kind's `name`, numbered on from the file's highest `n`, which a drop never
lowers; whatever its history setting says (R13.3). The claimer reads each sharer's file before each
scan (`read_saves`) and logs each save it hasn't (`log_saves`) as that computer's entry, its time
the sharer's, so its Move to trash is a `trash`, never a `missing`; the record keeps how far it has
logged each sharer's file (`Record.shared`), and the scan takes the paths those saves touched as
made (`touched`), logging nothing of them again. The sharer drops the saves the record says are
logged (`drop_logged`), and one that takes the claim logs what is left in its own file first. A
save not of its shape, or of a kind only the cluster's own entries carry, is passed by and said."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from musikata_core.sync import log as logs
from musikata_core.sync import record as records
from musikata_core.sync import store

FORMAT = 1  # claim.json's and each sharer's file's
CLAIM_FILE = "claim.json"
SHARED_DIR = "shared"
TAKE_AFTER = 600.0  # seconds on the taker's monotonic clock: a claim not renewed, taken
RENEW_EVERY = 60.0  # seconds: the claimer raises its counter, a sharer reads the claim
COUNTER_MAX = 2**53 - 1  # as JSON's numbers hold whole numbers exactly

# what a look says
MINE = "mine"  # this computer holds it: renew it, sync
THEIRS = "theirs"  # another holds it: sync nothing, write saves to its own file
TAKE = "take"  # take it now

# why there is no claim
MISSING = store.MISSING  # no claim.json: the folder never synced
BROKEN = store.BROKEN  # empty, cut short, not JSON, or not a claim's shape

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True)
class Claim:
    """What `claim.json` holds: the claiming computer and its counter."""

    computer: str
    counter: int

    def to_file(self) -> dict[str, Any]:
        return {"format": FORMAT, "computer": self.computer, "counter": self.counter}


@dataclass(frozen=True)
class Found:
    """`claim.json` as read: the claim, or None and why (MISSING, BROKEN)."""

    claim: Claim | None
    state: str = store.OK


def claim_of(data: Mapping[str, Any] | None) -> Claim | None:
    """A claim from `claim.json`'s object; None when it isn't of a claim's shape."""
    if data is None:
        return None
    computer, counter = data.get("computer"), data.get("counter")
    if not isinstance(computer, str) or not _ID.fullmatch(computer):
        return None
    if not isinstance(counter, int) or isinstance(counter, bool) or not 0 <= counter <= COUNTER_MAX:
        return None
    return Claim(computer, counter)


@dataclass(frozen=True)
class Watch:
    """What a sharer saw of the claim (its computer and counter; None: none, or broken), and when
    it first saw it so, on its own monotonic clock (None before its first look)."""

    seen: tuple[str, int] | None = None
    since: float | None = None


def look(
    watch: Watch, found: Found, me: str, members: Collection[str], *, now: float,
    force: bool = False,
) -> tuple[Watch, str]:  # fmt: skip
    """What this computer (`me`, of the cluster's `members`) does with the claim it just read
    (`found`), at `now` on its own monotonic clock: MINE, THEIRS or TAKE (the module's "The
    claim"); `force`, Sync from this computer: TAKE. The watch kept for the next look."""
    claim = found.claim
    if claim is not None and claim.computer == me:
        return Watch(), MINE
    if force or found.state == MISSING or (claim is not None and claim.computer not in members):
        return Watch(), TAKE
    seen = (claim.computer, claim.counter) if claim is not None else None
    if watch.since is None or watch.seen != seen:
        return Watch(seen, now), THEIRS
    return watch, TAKE if now - watch.since >= TAKE_AFTER else THEIRS


def next_claim(me: str, found: Found) -> Claim:
    """What renewing or taking writes: this computer's id, the counter past the one read."""
    counter = found.claim.counter if found.claim is not None else 0
    return Claim(me, counter + 1 if counter < COUNTER_MAX else 0)


# ---------- the edge: claim.json


def claim_path(root: str) -> str:
    return os.path.join(store.sync_dir(root), CLAIM_FILE)


def read_claim(root: str) -> Found:
    """`claim.json` as it is now (`store.read_json`'s shapes): a claim, MISSING, or BROKEN (one
    that can't be read, isn't JSON or isn't a claim's shape)."""
    read = store.read_json(claim_path(root), FORMAT)
    if read.state == store.MISSING:
        return Found(None, MISSING)
    claim = claim_of(read.data)
    return Found(claim) if claim is not None else Found(None, BROKEN)


def renew(root: str, me: str, found: Found) -> bool:
    """The claim's counter raised (each minute, by its holder); False when it couldn't be."""
    return store.write_json(claim_path(root), next_claim(me, found).to_file(), FORMAT)


def take(root: str, me: str, found: Found) -> bool:
    """The claim written as this computer's and read back: whether this computer holds it (two
    taking at once: the last write holds it)."""
    if not store.write_json(claim_path(root), next_claim(me, found).to_file(), FORMAT):
        return False
    return holds(root, me)


def holds(root: str, me: str) -> bool:
    """Whether this computer holds the folder's claim now (read each time: apply's `claimed`)."""
    claim = read_claim(root).claim
    return claim is not None and claim.computer == me


def handed(record: records.Record, me: str) -> records.Record:
    """The folder's record, taken over with its claim: this computer's now, its log identity,
    counter and rows as they were, so its log carries on (A8.12's checks pass it as synced)."""
    return replace(record, computer=me)


# ---------- each sharer's saves: shared/<computer id>.json


@dataclass(frozen=True)
class Save:
    """A sharer's save: its number in the file, kind, time (UTC ms), description, changes and,
    for a kind that places a file, the display name its computer had."""

    n: int
    kind: str
    time: int
    description: str
    changes: tuple[Any, ...]
    name: str | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"n": self.n, "kind": self.kind, "time": logs.iso(self.time)}
        out |= {"description": self.description, "changes": list(self.changes)}
        if self.name is not None:
            out["name"] = self.name
        return out


@dataclass(frozen=True)
class Saves:
    """A sharer's file: its computer, the highest number it has given (`n`), its saves not yet
    dropped, what in it wasn't of its shape (said, passed by), and its fields this version
    doesn't know (kept)."""

    computer: str
    n: int = 0
    saves: tuple[Save, ...] = ()
    problems: tuple[str, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def to_file(self) -> dict[str, Any]:
        out: dict[str, Any] = dict(self.extra)
        out |= {"format": FORMAT, "computer": self.computer, "n": self.n}
        out["saves"] = [s.to_json() for s in self.saves]
        return out


_TOP = ("format", "computer", "n", "saves")


def _save_of(v: object) -> Save:
    if not isinstance(v, dict):
        raise ValueError("it isn't an object")
    n, kind, changes = v.get("n"), v.get("kind"), v.get("changes")
    if not isinstance(n, int) or isinstance(n, bool) or not 0 < n <= COUNTER_MAX:
        raise ValueError("its n isn't a number")
    if not isinstance(kind, str) or not kind or len(kind) > logs.MAX_KIND:
        raise ValueError("its kind isn't one")
    if kind in logs.CLUSTER_KINDS:
        raise ValueError(f"a {kind} is the cluster's own")
    if not isinstance(changes, list):
        raise ValueError("its changes aren't a list")
    try:
        time = logs._ms(v.get("time"))
    except logs.EntryError:
        raise ValueError("its time isn't one") from None
    description, name = v.get("description", ""), v.get("name")
    if not isinstance(description, str):
        raise ValueError("its description isn't text")
    if name is not None and not isinstance(name, str):
        raise ValueError("its name isn't text")
    return Save(n, kind, time, description, tuple(changes), name)


def saves_of(data: Mapping[str, Any] | None, computer: str) -> Saves:
    """A sharer's file as read (None: none, or one that can't be read): each save of its shape in
    order of `n`, the others passed by and said, `n` never below a save's."""
    if data is None:
        return Saves(computer)
    n = data.get("n", 0)
    problems: list[str] = []
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= COUNTER_MAX:
        problems.append("its n isn't a number")
        n = 0
    raw = data.get("saves")
    if not isinstance(raw, list):
        problems.append("its saves aren't a list")
        raw = []
    out: dict[int, Save] = {}
    for i, v in enumerate(raw):
        try:
            s = _save_of(v)
        except ValueError as e:
            problems.append(f"save {i + 1}: {e}")
            continue
        if s.n in out:
            problems.append(f"save {i + 1}: its n is another's")
            continue
        out[s.n] = s
    saves = tuple(out[k] for k in sorted(out))
    extra = {k: v for k, v in data.items() if k not in _TOP}
    top = max([n, *(s.n for s in saves)])
    return Saves(computer, top, saves, tuple(problems), extra)


def saved(saves: Saves, kind: str, time: int, description: str, changes: Iterable[Any],
          name: str | None = None) -> Saves:  # fmt: skip
    """`saves` with one more, numbered past the highest given."""
    n = saves.n + 1
    s = Save(n, kind, time, description, tuple(changes), name)
    return replace(saves, n=n, saves=(*saves.saves, s))


def unlogged(saves: Saves, logged: int) -> tuple[Save, ...]:
    """The saves past `logged`, the number the record says the claimer logged to."""
    return tuple(s for s in saves.saves if s.n > logged)


def dropped(saves: Saves, logged: int) -> Saves:
    """`saves` without those the record says are logged; its `n` as it was."""
    return replace(saves, saves=unlogged(saves, logged))


def _parts(changes: Sequence[Any]) -> list[tuple[Any, ...]]:
    """`changes` in parts of at most records.SPLIT bytes each (one change a part at least)."""
    out: list[tuple[Any, ...]] = []
    part: list[Any] = []
    size = 0
    for c in changes:
        cost = len(json.dumps(c, ensure_ascii=False).encode()) + 1
        if part and size + cost > records.SPLIT:
            out.append(tuple(part))
            part, size = [], 0
        part.append(c)
        size += cost
    out.append(tuple(part))
    return out


def log_saves(
    log: logs.Log, record: records.Record, computer: str, saves: Saves,
    keep: Callable[[logs.Entry], None],
) -> tuple[list[logs.Entry], records.Record]:  # fmt: skip
    """Each save of `computer`'s file the record hasn't logged, made an entry of this copy's log
    as that computer's (its time and name its own; a save larger than an entry holds, in parts),
    each kept as it is made (`keep`: stored and added to `log`), and the record once they are:
    how far it has logged that file, for the caller to save. An entry that can't be made is
    passed by, as logged."""
    out: list[logs.Entry] = []
    logged = record.shared.get(computer, 0)
    for s in unlogged(saves, logged):
        name = s.name if s.kind in logs.PLACING else None
        for part in _parts(s.changes):
            try:
                entry = log.make(computer, s.time, s.kind, s.description, part, name=name)
            except logs.EntryError:
                continue
            keep(entry)
            out.append(entry)
        logged = s.n
    return out, replace(record, shared={**record.shared, computer: logged})


_PATHS = ("path", "from", "to")


def touched(saves: Iterable[Save]) -> set[str]:
    """The paths the saves changed (each change's `path`, `from` and `to`): the scan takes them as
    made, logging nothing of them again (`record.difference`'s `made`)."""
    return {
        c[k] for s in saves for c in s.changes if isinstance(c, dict)
        for k in _PATHS if isinstance(c.get(k), str)
    }  # fmt: skip


def shared_path(root: str, computer: str) -> str:
    return os.path.join(store.sync_dir(root), SHARED_DIR, f"{computer}.json")


def read_saves(root: str, computer: str) -> Saves:
    """`computer`'s file of saves in the folder (none: no saves)."""
    read = store.read_json(shared_path(root, computer), FORMAT)
    return saves_of(read.data, computer)


def save(root: str, me: str, kind: str, time: int, description: str, changes: Iterable[Any],
         name: str | None = None) -> bool:  # fmt: skip
    """A save this computer made while another holds the claim, written to its own file; False
    when it couldn't be (or the file is a newer version's, never written over)."""
    read = store.read_json(shared_path(root, me), FORMAT)
    if not read.writable:
        return False
    saves = saved(saves_of(read.data, me), kind, time, description, changes, name)
    return store.write_json(shared_path(root, me), saves.to_file(), FORMAT)


def drop_logged(root: str, me: str, record: records.Record) -> bool:
    """This computer's saves the folder's record says are logged, dropped from its file."""
    read = store.read_json(shared_path(root, me), FORMAT)
    if read.data is None or not read.writable:
        return read.state == store.MISSING
    saves = saves_of(read.data, me)
    left = dropped(saves, record.shared.get(me, 0))
    if left == saves:
        return True
    return store.write_json(shared_path(root, me), left.to_file(), FORMAT)
