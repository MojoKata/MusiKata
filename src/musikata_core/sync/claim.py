"""A shared folder's claim (A8.18, R20.20): which of the computers sharing a music folder syncs it,
and the saves the others make there, which the claimer logs as theirs. The claim's logic is plain
(`look`, over what `claim.json` holds and what its holder answered);
`.musikata/sync/claim.json` and `.musikata/sync/shared/<computer id>.json` are read and written by
the thin edge below, through `store`.

    found = read_claim(root)                       # Found: the claim, or why there is none
    what = look(found, me, members, answer)        # MINE, THEIRS or TAKE
    if what == TAKE: held = take(root, me)         # written and read back: its id, or ""
    ask(found.claim.id) -> the holder's connection # THEIRS, not answered yet: is it synced there?
    answered(message)                              # its Answer, for the next look
    holds(root, me)                                # apply's `claimed`, before each batch and step
    release(root, me, held)                        # the library closed: the claim removed

    saves = save(root, me, kind, time, description, changes)     # a sharer's save, once it ends
    entries, record = log_saves(log, record, computer, read_saves(root, computer))
    drop_logged(root, me, record)                  # the sharer: those the record says are logged

**The claim** is `claim.json`: the claiming computer's id and the claim's own, a new one each time
it is taken. It is written as the library opens and removed as it closes, and not touched between
(a folder a cloud service carries would send it again each time). So a claim found may be left from
a crash, a power cut, or a drive pulled out, and its holder is asked: `ask` goes to it on its sync
connection and it answers whether it syncs the folder under that claim now. The claim's id is what
tells this folder from another copy of the library the holder may have opened since. **Yes**: its
(THEIRS). **No**: taken (TAKE). **No answer** (it can't be reached): left as it is, however long
(THEIRS), no clock ever taking it; **Sync here** takes it at once (`force`). A claim this computer
wrote itself, before a crash, is its still, under the same id. One missing (the folder never synced,
or let go of) or naming a computer outside the cluster, which can't be asked, is taken at once; one
empty or broken names nobody to ask, and is taken once a second look finds it so still (a tool
half-way through writing it gets the time to finish). Taking is writing the file whole
(`os.replace`) and reading it back (`take`); the claimer reads it before each batch and each step
(`holds`, apply's `claimed`), and one that finds another's id stops before it writes. Two taking at
once end with whichever wrote last: each reads the other's id back, or its own. The record, the log
identity and the folder's sync files are the folder's, so the taker carries on the log (`handed`:
the record now this computer's, A8.12's checks passing it as synced here).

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
import logging
import os
import re
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from musikata_core.sync import log as logs
from musikata_core.sync import record as records
from musikata_core.sync import store

log = logging.getLogger(__name__)

FORMAT = 1  # claim.json's and each sharer's file's
CLAIM_FILE = "claim.json"
SHARED_DIR = "shared"
LOOK_EVERY = 60.0  # seconds: the claim read again, by its holder and by a sharer
AWAY_AFTER = 30.0  # seconds without its holder's connection before it is said to be away
COUNTER_MAX = 2**53 - 1  # as JSON's numbers hold whole numbers exactly

# what a look says
MINE = "mine"  # this computer holds it: sync
THEIRS = "theirs"  # another holds it: sync nothing, write saves to its own file
TAKE = "take"  # take it now

# why there is no claim
MISSING = store.MISSING  # no claim.json: the folder never synced
BROKEN = store.BROKEN  # empty, cut short, not JSON, or not a claim's shape

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True)
class Claim:
    """What `claim.json` holds: the claiming computer and the claim's own id ("": none, in a file
    an early build wrote)."""

    computer: str
    id: str

    def to_file(self) -> dict[str, Any]:
        return {"format": FORMAT, "computer": self.computer, "id": self.id}


@dataclass(frozen=True)
class Found:
    """`claim.json` as read: the claim, or None and why (MISSING, BROKEN)."""

    claim: Claim | None
    state: str = store.OK


def claim_of(data: Mapping[str, Any] | None) -> Claim | None:
    """A claim from `claim.json`'s object; None when it isn't of a claim's shape."""
    if data is None:
        return None
    computer, own = data.get("computer"), data.get("id", "")
    if not isinstance(computer, str) or not _ID.fullmatch(computer):
        return None
    if not isinstance(own, str) or (own and not _ID.fullmatch(own)):
        return None
    return Claim(computer, own)


@dataclass(frozen=True)
class Answer:
    """What a claim's holder said of it: the claim's id, and whether it syncs the folder under it
    now."""

    id: str
    syncing: bool


def look(
    found: Found, me: str, members: Collection[str], answer: Answer | None = None, *,
    again: bool = False, force: bool = False,
) -> str:  # fmt: skip
    """What this computer (`me`, of the cluster's `members`) does with the claim it just read
    (`found`): MINE, THEIRS or TAKE (the module's "The claim"). `answer`, its holder's latest, of
    this claim or an earlier one; `again`, the look before found it broken too; `force`, Sync
    here."""
    claim = found.claim
    if claim is not None and claim.computer == me:
        return MINE
    if force or found.state == MISSING:
        return TAKE
    if claim is None:
        return TAKE if again else THEIRS
    if claim.computer not in members:
        return TAKE
    said_no = answer is not None and answer.id == claim.id and not answer.syncing
    return TAKE if said_no else THEIRS


# ---------- the question and its answer, on the holder's `sync` connection

ASK, SAID = "claim", "claim_held"
TYPES = frozenset({ASK, SAID})  # what a session passes up to the engine for the claim


def ask(claim_id: str) -> dict[str, Any]:
    """The question to a claim's holder: does it sync the folder under this claim now?"""
    return {"type": ASK, "id": claim_id}


def said(claim_id: str, syncing: bool) -> dict[str, Any]:
    """The holder's answer."""
    return {"type": SAID, "id": claim_id, "syncing": syncing}


def asked(message: Mapping[str, Any]) -> str | None:
    """The claim a question is of; None when it isn't of its shape."""
    own = message.get("id")
    return own if isinstance(own, str) and (not own or _ID.fullmatch(own)) else None


def answered(message: Mapping[str, Any]) -> Answer | None:
    """The holder's answer as read; None when it isn't of its shape."""
    own, syncing = asked(message), message.get("syncing")
    return Answer(own, syncing) if own is not None and isinstance(syncing, bool) else None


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


def take(root: str, me: str, claim_id: str = "") -> str:
    """The claim written as this computer's, under `claim_id` (none: a new one), and read back:
    its id when this computer holds it, "" when it couldn't be written or another wrote last."""
    wanted = Claim(me, claim_id or str(uuid.uuid4()))
    if not store.write_json(claim_path(root), wanted.to_file(), FORMAT):
        return ""
    return wanted.id if read_claim(root).claim == wanted else ""


def release(root: str, me: str, claim_id: str) -> bool:
    """The claim this computer holds as `claim_id` removed, the library closing; another's, taken
    since, is left. Whether it is gone, or another's."""
    if read_claim(root).claim != Claim(me, claim_id):
        return True
    try:
        os.remove(claim_path(root))
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("the folder's claim couldn't be removed: %s", e)
        return False
    return True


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
