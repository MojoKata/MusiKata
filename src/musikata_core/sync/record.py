"""The song record (A8.12, R20.14, R20.18): what a music folder held when it last logged, the scan's
difference against it as the entries to log, the checks before logging, and the snapshot that fills
a copy from it. Plain data in and out: the scan's rows, the record's, a `log.Log`, messages as
dicts; the file is `store`'s, the whole hash of a song a passed-in function's (`whole`).

    found = from_file(data)                       # record.json as read (`store.load_record`)
    verdict = check(found.record, library=..., synced=..., heard=...)
    diff = difference(record.rows, scanned, held=..., made=..., whole=...)
    for change in diff.changes: log.make(computer, now, change.kind, change.description,
                                         change.changes, name=...)      # the logging edge's
    record = record.after(log, diff.rows)         # written with the entries it logged
    snap = snapshot(library, identity, base, bases(log), positions(log))  # the merge base
    messages = parts(snap)                        # each under a message's 1 MiB
    snap = Assembler().feed(m) ...                # the receiver's, part by part
    carry_on(log, snap.seen)                      # its logs begun at the base's positions
    if caught_up(log, snap.upto): p = plan(library_rows(merge.land(snap.base, kept)), mine)

**A row** is a file the scan doesn't skip, by its path: its size, its audio hash (a song's), its
whole hash (a file that isn't a song's always; a song's when it is known: a song's whole hash
changes with every tag written, so it is only kept while nothing changed it), its non-sound
fingerprint (None: not worked out yet, which is never a change), MusiKata's fields as the file
holds them (a rating written into it among them, a picture by its hash), when it was added (R8.9),
and for a playlist file its list (an ordinary one's lines, path and audio hash) or its rule (a
smart one's). A row is named, as A2.8 names a song, by its path and its **ident**: its audio hash,
or its whole hash when it isn't a song. A song whose read failed has no audio hash: it is a file
like any other, by its whole hash.

**The difference** (A8.12) between the record's rows and the scan's: a path gone whose ident turns
up at a new path is `move` (a song by its audio hash, any other file by its whole hash; several of
one ident paired by their own bytes first, whole hash else fingerprint and fields, then a path
another file now holds, then in order of path); a new path is `file`; gone for good, `missing`; the
same path with another ident, `replace`; a song whose fields changed, `tags` (only those fields, a
field gone as null), and one whose non-sound fingerprint changed while its fields didn't, `outside`;
moved and changed, a move and then the change at its new path. A playlist file that has once arrived
changes only by entries: an ordinary one's new list as `playlist`, a smart one's new rule as `rule`,
and the songs a smart one lists, which each copy works out and writes, never. Left out of it: what
R2.10.1's question names while it is open (`held`: nothing gone logged, the record keeps them); what
lies under a folder that can't be reached (`unreachable`: a link leading nowhere, a share not
mounted; the record keeps it); a folder excluded (`excluded`: the record forgets it, nothing logged,
as the exclusion travels apart); a folder included again (`included`: compared with another copy
instead, never logged over theirs); and the paths a batch record names (`made`: what the scan finds
there taken into the record when it is what the batch said it would hold, A8.13; anything else
logged against what it said). Paths are compared in NFC, the exact path first (A8.15: a scan reads
names as its filesystem keeps them). A folder in another case than the record holds it was renamed
by hand (the record holds each path as this disk last spelled it, A8.15): a move of each file in
it, as any folder's rename. A song read as unreadable where the record held it a song, and a file
whose whole hash or a new song's isn't known yet, waits: nothing is logged for it and the record
keeps what it held, so the next scan finds it again.

**The checks** (A8.12, R20.14): the difference is logged only once this copy has heard what a
member holds of the folder's log identity, and only when the record is there and of this library,
not of a newer format, this computer synced it last (its index keeps the identity, A2.9) or took it
over by the claim (A8.18), no member holds a later entry of that identity (behind: a backup
restored) nor another entry at its number (forked: a cloned computer, a copied folder run on two).
A record behind its own log (a crash before record.json was written) is brought up from the own
log's entries past it (`bring_up`), logging nothing again. Otherwise nothing is logged: a newer
format's waits for this MusiKata to be updated; the others (a `batch.json` left that can't be read
among them) take a fresh log identity (`fresh`) and are compared with another copy before logging
again; a fresh identity's comparison stays pending through the batches applied meanwhile.

**The snapshot** (A8.10): the sender's merge base, the library before the entries it still keeps
(its files with their whole hashes, and the values kept beside them), with how far it holds each
log (its chains' bases) and how far the sender had applied each, in `record` messages under 1 MiB
of one format and one id. The receiver gathers them (`Assembler`), takes the base as its own merge
base and its logs from those positions (`carry_on`), so the entries the sender keeps come by the
exchange and `merge.land(base, entries)` has the same inputs as on every copy; a receiver that
applied more of some log keeps it, its entries landing over the base. Once it has applied what
the sender had (`caught_up`), it plans what it holds against the library they land (`plan`): a
file it lacks is fetched by path and whole hash, logging nothing; one it holds alike agrees; one
that differs (in fields, in place, as another file at its path, or a name another file of the
library takes on a filesystem that sets case aside) is held for the comparison (`compare`);
and one only it holds is offered to the others, or, compared back in, listed on it alone
(R20.14). Nothing in a plan deletes or writes over a file."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from musikata_core.sync import log as logs
from musikata_core.sync import merge, wire
from musikata_core.sync.merge import canonical, name_key

FORMAT = 1
TYPE = "record"  # a snapshot's messages
PLAYLISTS = (".m3u", ".m3u8")  # the files whose changes are logged as their list or rule
SPLIT = 1 << 24  # bytes of changes one entry of a scan holds at most, well under MAX_ENTRY
_TOP = ("format", "library", "log", "n", "fingerprint", "computer", "seen", "shared", "compare")
_ROW = ("path", "size", "hash", "sha256", "nonsound", "fields", "added", "lines", "rule")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _size(value: Mapping[str, Any]) -> int:
    """Bytes of `value` as compact JSON, as a message or an entry carries it."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


class RecordError(ValueError):
    """A record, a row or a snapshot's message that isn't one."""


# ---------- a row and the record


@dataclass(frozen=True)
class Row:
    """A file as the scan finds it and the record keeps it (the module's "A row")."""

    path: str
    size: int = 0
    hash: str | None = None  # the audio hash: a song's
    sha256: str | None = None  # the whole hash: a file's that isn't a song; a song's when known
    nonsound: str | None = None  # a song's; None: not worked out yet
    fields: Mapping[str, Any] = field(default_factory=dict)
    added: int | None = None  # UTC ms
    lines: tuple[tuple[str, str | None], ...] | None = None  # an ordinary playlist's
    rule: Any = None  # a smart playlist's

    @property
    def song(self) -> bool:
        return self.hash is not None

    @property
    def ident(self) -> str | None:
        """What an entry names it by beside its path: its audio hash, else its whole hash (None
        while not known)."""
        return self.hash or self.sha256

    @property
    def key(self) -> tuple[bool, str | None]:
        """Its ident and whether that is an audio hash: a song and a file of the same bytes are
        never one."""
        return self.song, self.ident

    @property
    def playlist(self) -> bool:
        """Whether its changes are logged as its list or rule: a playlist file read as one."""
        return (
            not self.song
            and self.path.lower().endswith(PLAYLISTS)
            and (self.lines is not None or self.rule is not None)
        )

    def same_as(self, other: Row) -> bool:
        """Whether two rows hold the same: ident, fields and non-sound fingerprint (one not worked
        out yet is no difference)."""
        return (
            self.key == other.key
            and _set_fields(self.fields) == _set_fields(other.fields)
            and (None in (self.nonsound, other.nonsound) or self.nonsound == other.nonsound)
        )

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"path": self.path, "size": self.size}
        for name in ("hash", "sha256", "nonsound"):
            if getattr(self, name) is not None:
                out[name] = getattr(self, name)
        if self.fields:
            out["fields"] = dict(self.fields)
        if self.added is not None:
            out["added"] = logs.iso(self.added)
        if self.lines is not None:
            out["lines"] = [list(x) for x in self.lines]
        if self.rule is not None:
            out["rule"] = self.rule
        return out


def _set_fields(fields: Mapping[str, Any]) -> str:
    """Fields in one form, a field null the same as one absent (no value either way)."""
    return canonical({k: v for k, v in fields.items() if v is not None})


def _hex(v: object, name: str) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or not _HEX64.fullmatch(v.lower()):
        raise RecordError(f"{name} isn't 32 bytes in hexadecimal")
    return v.lower()


def row_of(v: object) -> Row:
    """A row as read from record.json or a snapshot's message; RecordError when it isn't one."""
    if not isinstance(v, dict):
        raise RecordError("a row isn't an object")
    path, size = v.get("path"), v.get("size", 0)
    if not isinstance(path, str):
        raise RecordError("a row's path isn't text")
    if (why := merge.path_wrong(path)) is not None:  # a path, not display text: any name a
        raise RecordError(f"{path!r:.80} {why}")  # filesystem holds, control characters too
    if type(size) is not int or not 0 <= size <= wire.MAX_FILE:
        raise RecordError(f"{path!r:.80}: size isn't a number of bytes")
    h, sha, nonsound = _hex(v.get("hash"), "hash"), _hex(v.get("sha256"), "sha256"), None
    if h is not None:
        nonsound = _hex(v.get("nonsound"), "nonsound")
    if h is None and sha is None:
        raise RecordError(f"{path!r:.80} has neither an audio hash nor a whole hash")
    fields = v.get("fields", {})
    if not isinstance(fields, dict):
        raise RecordError(f"{path!r:.80}: fields isn't an object")
    added = v.get("added")
    try:
        at = None if added is None else logs._ms(added)
    except logs.EntryError:
        raise RecordError(f"{path!r:.80}: added isn't a time") from None
    lines = v.get("lines")
    if lines is not None:
        if not isinstance(lines, list) or not all(
            isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
            and (x[1] is None or isinstance(x[1], str)) for x in lines
        ):  # fmt: skip
            raise RecordError(f"{path!r:.80}: lines isn't a list of paths and hashes")
        lines = tuple((x[0], x[1]) for x in lines)
    return Row(path, size, h, sha, nonsound, fields, at, lines, v.get("rule"))


@dataclass(frozen=True)
class Record:
    """`record.json` (A8.12): the library, the folder's log identity, its entry counter (the
    highest of its own log logged) and that entry's fingerprint, the computer that wrote it, what
    it had seen of each log (`n` applied and that entry's fingerprint, its own log among them), how
    far it has logged each sharer's file (A8.18), the rows by path, whether it waits on a
    comparison (a fresh identity's, logging nothing until compared), and the fields a later
    version added, kept."""

    library: str
    log: str
    computer: str
    n: int = 0
    fingerprint: str = logs.NONE
    seen: Mapping[str, tuple[int, str]] = field(default_factory=dict)
    shared: Mapping[str, int] = field(default_factory=dict)
    rows: Mapping[str, Row] = field(default_factory=dict)
    compare: bool = False
    extra: Mapping[str, Any] = field(default_factory=dict)
    unread: tuple[Any, ...] = ()  # rows a later version wrote this one can't read: kept as they are

    def after(self, log: logs.Log, rows: Mapping[str, Row], computer: str | None = None) -> Record:
        """The record once what it differed in is logged (or a batch applied): its rows, and its
        counter and positions as `log` holds them now. A comparison it waits on still waits: only
        the comparison's end clears it (`compared`)."""
        own = log.own
        n = log.highest(own)
        fp = log.fingerprint_at(own, n) or logs.NONE
        return replace(
            self,
            log=own,
            computer=computer or self.computer,
            n=n,
            fingerprint=fp,
            seen=positions(log),
            rows=dict(sorted(rows.items())),
        )

    def compared(self) -> Record:
        """The record once the comparison it waited on is done: the scan logs again."""
        return replace(self, compare=False)

    def to_file(self) -> dict[str, Any]:
        out: dict[str, Any] = {"format": FORMAT, "library": self.library, "log": self.log}
        out |= {"n": self.n, "fingerprint": self.fingerprint, "computer": self.computer}
        out["seen"] = {k: {"n": n, "fingerprint": fp} for k, (n, fp) in sorted(self.seen.items())}
        if self.shared:
            out["shared"] = dict(sorted(self.shared.items()))
        if self.compare:
            out["compare"] = True
        out["songs"] = [self.rows[p].to_json() for p in sorted(self.rows)] + list(self.unread)
        return out | {k: v for k, v in self.extra.items() if k not in out}


def start(library: str, identity: str, computer: str, rows: Iterable[Row]) -> Record:
    """The first record of a folder whose content is the library before its log (the copy that
    founds the cluster): its rows as scanned, nothing logged for them."""
    return Record(library, identity, computer, rows={r.path: r for r in rows})


def fresh(library: str, identity: str, computer: str) -> Record:
    """The record of a folder given a fresh log identity (the checks failed): no rows, waiting on
    a comparison with another copy before anything is logged."""
    return Record(library, identity, computer, compare=True)


def positions(log: logs.Log) -> dict[str, tuple[int, str]]:
    """How far `log` has applied each log identity, with the fingerprint of that entry: what a
    record's `seen` and a snapshot carry. A log whose entry there isn't known here is left out."""
    out = {}
    for identity, n in sorted(log.applied.items()):
        fp = log.fingerprint_at(identity, n) if n else None
        if fp is not None:
            out[identity] = (n, fp)
    return out


@dataclass(frozen=True)
class Found:
    """record.json as read: the record (None when it isn't one), and what was wrong with it."""

    record: Record | None
    problems: tuple[str, ...] = ()


def _seen_of(v: object, what: str) -> dict[str, tuple[int, str]]:
    if not isinstance(v, dict):
        raise RecordError(f"{what} isn't an object")
    out = {}
    for k, x in v.items():
        if (
            not _UUID.fullmatch(k)
            or not isinstance(x, dict)
            or type(x.get("n")) is not int
            or not 1 <= x["n"] <= logs.MAX_N
        ):
            raise RecordError(f"{what}: {k!r:.60} isn't a log identity and how far it was seen")
        fp = _hex(x.get("fingerprint"), f"{what}'s fingerprint")
        if fp is None:
            raise RecordError(f"{what}: {k!r:.60} has no fingerprint")
        out[k] = (x["n"], fp)
    return out


def _uuid(data: Mapping[str, Any], name: str) -> str:
    v = data.get(name)
    if not isinstance(v, str) or not _UUID.fullmatch(v):
        raise RecordError(f"{name} isn't a UUID in lower case")
    return v


def from_file(data: Mapping[str, Any] | None) -> Found:
    """record.json's content as `store.read_json` gave it (None: missing, or not a JSON object);
    a record whose envelope isn't one is no record (it takes a fresh identity, as a missing one
    does); a row that isn't one is dropped and said (the next scan finds its file new, and the
    comparison settles it); fields a later version added are kept."""
    if data is None:
        return Found(None)
    try:
        library, identity, computer = (_uuid(data, k) for k in ("library", "log", "computer"))
        n = data.get("n")
        if type(n) is not int or not 0 <= n <= logs.MAX_N:
            raise RecordError("n isn't the folder's entry counter")
        fp = _hex(data.get("fingerprint"), "fingerprint") or logs.NONE
        seen = _seen_of(data.get("seen", {}), "seen")
        shared = data.get("shared", {})
        if not isinstance(shared, dict) or not all(
            _UUID.fullmatch(k) and type(v) is int and v >= 0 for k, v in shared.items()
        ):
            raise RecordError("shared isn't each sharer's id to a number")
        songs = data.get("songs", [])
        if not isinstance(songs, list):
            raise RecordError("songs isn't a list")
    except RecordError as e:
        return Found(None, (f"it isn't a song record ({e}): the folder is compared again",))
    rows, problems, unread = {}, [], []
    for v in songs:
        try:
            r = row_of(v)
        except RecordError as e:
            problems.append(f"a row kept unread: {e}")
            unread.append(v)
            continue
        if r.path in rows:
            problems.append(f"{r.path!r:.80} twice: the first kept")
            continue
        rows[r.path] = r
    extra = {k: v for k, v in data.items() if k not in (*_TOP, "songs")}
    compare = data.get("compare") is True
    record = Record(
        library, identity, computer, n, fp, seen, dict(shared), rows, compare, extra, tuple(unread)
    )
    return Found(record, tuple(problems))


# ---------- the checks


LOG = "log"  # log the difference
WAIT = "wait"  # no member's word on this identity yet, or a newer format's record: nothing logged
COMPARE = "compare"  # a fresh identity waiting on its comparison: nothing logged
FRESH = "fresh"  # take a fresh identity (`fresh`), then compare: nothing logged
# why a folder takes a fresh identity, or waits
UP = "up"  # behind its own log (a crash before record.json was written): brought up (`bring_up`)
MISSING, OTHER, NEVER, BEHIND, FORKED, NEWER, UNHEARD, CUT, LOST = (
    "missing", "other", "never", "behind", "forked", "newer", "unheard", "cut", "lost"
)  # fmt: skip
WHY = {
    MISSING: "its song record is missing or can't be read",
    OTHER: "its song record is another library's",
    NEVER: "this computer never synced this folder",
    BEHIND: "its song record is behind the other computers (restored from a backup?)",
    FORKED: "its song record is also another computer's (a cloned computer, a copied folder?)",
    NEWER: "its song record is from a newer MusiKata: update here",
    UNHEARD: "no other computer reached yet",
    CUT: "a batch sync was applying was cut short, and its record can't be read",
    LOST: "its song record is behind this folder's own log, whose entries since are gone",
}


@dataclass(frozen=True)
class Verdict:
    """What the checks say: LOG, UP, WAIT, COMPARE or FRESH, and why (a key of WHY, "" for LOG
    and UP)."""

    what: str
    why: str = ""


def check(
    record: Record | None,
    *,
    library: str,
    synced: str | None,
    heard: Mapping[int, str] | None,
    claimed: bool = False,
    newer: bool = False,
    forked: bool = False,
    mine: Callable[[int], str | None] | None = None,
    own: tuple[int, int] | None = None,
    cut: bool = False,
) -> Verdict:
    """Whether a scan's difference may be logged (A8.12's checks). `record` as read (None: missing
    or not a record), `library` the paired one, `synced` the log identity this computer's index
    keeps for the folder (A2.9; None: never synced here), `heard` the fingerprints members have
    given of entries of the record's identity, by `n` (their highest and any other they showed;
    None before any member's word), `claimed` the folder taken over by its claim (A8.18), `newer`
    record.json of a newer format (read, never written), `forked` this copy's log found a fork
    of that identity, `mine` this copy's fingerprint of an entry of it by `n` (its chain), `own`
    the first and last number this copy holds of its own log (its base + 1 and its highest), and
    `cut` a `batch.json` left at start that can't be read (a crash mid-batch whose steps can't be
    told: what it half made must not be logged as this computer's). A record behind its own log
    (a crash between logging and writing record.json) is UP: brought up from the own log's entries
    past it (`bring_up`), never logged again; FRESH when those entries are gone."""
    if newer:
        return Verdict(WAIT, NEWER)
    if record is None:
        return Verdict(FRESH, MISSING)
    if record.library != library:
        return Verdict(FRESH, OTHER)
    if record.log != synced and not claimed:
        return Verdict(FRESH, NEVER)
    if cut:
        return Verdict(FRESH, CUT)
    if record.compare:
        return Verdict(COMPARE)
    if own is not None and own[1] > record.n:
        if own[0] > record.n + 1:
            return Verdict(FRESH, LOST)
        ours = logs.NONE if not record.n else mine(record.n) if mine is not None else None
        if ours != record.fingerprint:
            return Verdict(FRESH, FORKED if ours is not None else LOST)
        return Verdict(UP)
    if heard is None:
        return Verdict(WAIT, UNHEARD)
    if any(n > record.n for n in heard):
        return Verdict(FRESH, BEHIND)
    for n, fp in heard.items():
        ours = record.fingerprint if n == record.n else mine(n) if mine is not None else None
        forked = forked or (ours is not None and fp != ours)
    if forked:
        return Verdict(FRESH, FORKED)
    return Verdict(LOG)


def bring_up(record: Record, entries: Sequence[logs.Entry]) -> Record:
    """`record` brought up from its own log's entries past its counter (`entries`, in order: a
    scan's or a save's, logged before a crash kept record.json from being written): each change
    taken into the rows as the folder already holds it, nothing logged again, its counter and
    fingerprint the last entry's. Changes of kinds that don't touch a file are passed by."""
    rows = dict(record.rows)
    last = None
    for e in entries:
        if e.log != record.log or not e.readable:
            continue
        last = e
        for c in e.obj.get("changes") or ():
            if isinstance(c, dict):
                _take(rows, e.kind, c)
    if last is None:
        return record
    seen = dict(record.seen) | {record.log: (last.n, last.fingerprint)}
    return replace(
        record, n=last.n, fingerprint=last.fingerprint, seen=seen, rows=dict(sorted(rows.items()))
    )


def _take(rows: dict[str, Row], kind: str, c: Mapping[str, Any]) -> None:
    """One change of this folder's own entry taken into the rows; one not of a row's shape (from
    an entry this copy logged, so it never is) passed by."""
    try:
        if kind in (logs.FILE, logs.REPLACE):
            new = dict(c["new"]) | {"path": c["path"]} if kind == logs.REPLACE else dict(c)
            r = row_of(new)
            rows[r.path] = r
        elif kind == logs.MOVE and c.get("from") in rows:
            rows[c["to"]] = replace(rows.pop(c["from"]), path=c["to"])
        elif kind == logs.MISSING:
            rows.pop(str(c.get("path")), None)
        elif c.get("path") in rows:
            r = rows[c["path"]]
            if kind == logs.TAGS:
                fields = dict(r.fields) | dict(c["fields"])
                fields = {k: v for k, v in fields.items() if v is not None}
                rows[r.path] = replace(r, fields=fields, sha256=None if r.song else r.sha256)
            elif kind == logs.OUTSIDE:
                rows[r.path] = replace(r, sha256=c["sha256"], nonsound=c.get("nonsound"))
            elif kind == logs.PLAYLIST:
                rows[r.path] = replace(r, lines=tuple((x[0], x[1]) for x in c["lines"]))
            elif kind == logs.RULE:
                rows[r.path] = replace(r, rule=c.get("rule"))
    except KeyError, TypeError, RecordError:
        return


# ---------- the difference


@dataclass(frozen=True)
class Change:
    """One entry to log: its kind, its description for the list of copies, its changes."""

    kind: str
    description: str
    changes: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class Difference:
    """The scan's difference: the entries to log, in order; the record's rows once they are
    logged; the paths that wait (nothing logged, the record as it was); and those under a folder
    included again, to compare."""

    changes: tuple[Change, ...]
    rows: dict[str, Row]
    waiting: tuple[str, ...] = ()
    compare: tuple[str, ...] = ()


def under(path: str, folders: Collection[str]) -> bool:
    """Whether `path` is one of `folders` or below one ("" the whole root), each in NFC."""
    return within(folders)(path)


def within(folders: Collection[str]) -> Callable[[str], bool]:
    """`under` for many paths: each path's folders looked up, never every folder walked (2,000
    excluded folders were 15 s over 50,000 songs)."""
    keys = {merge.nfc(f).rstrip("/") for f in folders}
    if "" in keys:
        return lambda path: True
    if not keys:
        return lambda path: False

    def test(path: str) -> bool:
        parts = merge.nfc(path).split("/")
        return any("/".join(parts[:i]) in keys for i in range(1, len(parts) + 1))

    return test


def stale(scan_started: int, record_written: int) -> bool:
    """Whether a scan began before the record was last written (UTC ms): a batch closed while
    it ran, so the files it read before the batch would read as changes undoing what sync
    applied. The logging edge (#179's S8, the scan's logging; S9, the engine's batches) drops
    such a scan and scans again, before `difference`."""
    return scan_started < record_written


def _same_form(record: Mapping[str, Row], scanned: Mapping[str, Row]) -> dict[str, Row]:
    """The record's rows, each the scan finds under another Unicode form of its path (and not
    under its own) taken under the scan's spelling: the same file, as its filesystem keeps it."""
    out = dict(record)
    spare: dict[str, str] = {}
    for p in sorted(record, reverse=True):
        if p not in scanned:
            spare[merge.nfc(p)] = p
    for p in sorted(scanned):
        q = spare.pop(merge.nfc(p), None) if p not in out else None
        if q is not None:
            out[p] = replace(out.pop(q), path=p)
    return out


def _alike(a: Row, b: Row) -> bool:
    """Whether two rows of one ident are the same bytes: their whole hashes when both are known,
    else their non-sound fingerprints and fields."""
    if a.sha256 is not None and b.sha256 is not None:
        return a.sha256 == b.sha256
    return (
        a.nonsound is not None
        and a.nonsound == b.nonsound
        and canonical(dict(a.fields)) == canonical(dict(b.fields))
    )


def _sync_made(said: Row, found: Row) -> bool:
    """Whether the scan finds at a batch's path what the batch said it would hold (A8.13): its
    ident and whole hash when it said one, its fields, its non-sound fingerprint when known."""
    return said.same_as(found) and (said.sha256 is None or found.sha256 in (None, said.sha256))


def _kept(before: Row, now: Row) -> bool:
    """Whether the file at a path is still the one the record held there: the same ident, the same
    bytes (a file read as a song since, or a song that couldn't be read now), or a playlist that
    has arrived, which changes only by entries."""
    return (
        before.key == now.key
        or (before.sha256 is not None and before.sha256 == now.sha256)
        or (before.playlist and not now.song and now.path.lower().endswith(PLAYLISTS))
    )


def _named(r: Row) -> dict[str, Any]:
    return {"path": r.path, "hash": r.ident}


def _new(r: Row) -> dict[str, Any]:
    """A new file's change (`file`, and `replace`'s `new`)."""
    out: dict[str, Any] = {"path": r.path, "sha256": r.sha256, "size": r.size}
    if r.hash is not None:
        out["hash"] = r.hash
    if r.fields:
        out["fields"] = dict(r.fields)
    if r.nonsound is not None:
        out["nonsound"] = r.nonsound
    if r.added is not None:
        out["added"] = logs.iso(r.added)
    return out


def _fields_changed(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    names = sorted(set(old) | set(new))
    return {k: new.get(k) for k in names if canonical(old.get(k)) != canonical(new.get(k))}


def _plural(n: int, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _describe(kind: str, changes: Sequence[Mapping[str, Any]]) -> str:
    n = len(changes)
    if kind == logs.TAGS:
        names = sorted({k for c in changes for k in c["fields"]})
        shown = ", ".join(x.capitalize() for x in names[:3]) + (" and more" if names[3:] else "")
        return f"{shown} on {_plural(n, 'song')}"
    verb = {
        logs.MOVE: "Moved", logs.FILE: "Added", logs.REPLACE: "Replaced",
        logs.OUTSIDE: "Changed outside MusiKata's fields", logs.MISSING: "Missing",
        logs.PLAYLIST: "List changed", logs.RULE: "Rule changed",
    }[kind]  # fmt: skip
    return f"{verb}: {_plural(n, 'file')}"


def _entries(kind: str, changes: list[dict[str, Any]]) -> list[Change]:
    """The changes of one kind as entries, each holding at most SPLIT bytes of them."""
    out: list[Change] = []
    part: list[dict[str, Any]] = []
    size = 0
    for c in changes:
        cost = _size(c) + 1
        if part and size + cost > SPLIT:
            out.append(Change(kind, _describe(kind, part), tuple(part)))
            part, size = [], 0
        part.append(c)
        size += cost
    if part:
        out.append(Change(kind, _describe(kind, part), tuple(part)))
    return out


ORDER = (
    logs.MOVE, logs.REPLACE, logs.OUTSIDE, logs.TAGS, logs.FILE, logs.PLAYLIST, logs.RULE,
    logs.MISSING,
)  # fmt: skip


def difference(
    record: Mapping[str, Row],
    scanned: Mapping[str, Row],
    *,
    held: Collection[str] = (),
    unreachable: Collection[str] = (),
    excluded: Collection[str] = (),
    included: Collection[str] = (),
    made: Mapping[str, Row | None] | None = None,
    whole: Callable[[str], str | None] | None = None,
) -> Difference:
    """The scan's difference against the record (the module's "The difference"): `record` and
    `scanned` rows by path; `held` the paths R2.10.1's open question names; `unreachable`,
    `excluded` and `included` folders; `made` what a batch record says each path it names holds
    once sync made it (a row, or None: nothing); `whole(path)` a song's whole hash (None while it
    can't be worked out), asked only for a new song's file or a change outside MusiKata's fields
    when its row doesn't hold it. Paths are compared in NFC, the exact path first: a record and a
    scan that spell one name in two forms (macOS keeps NFD) are one file, and two files of two
    forms (Linux keeps both) stay two; a folder in another case was renamed by hand (A8.15)."""
    nfc = merge.nfc
    made = {nfc(p): r for p, r in (made or {}).items()}
    held = {nfc(p) for p in held}
    is_excluded, is_unreachable = within(excluded), within(unreachable)
    is_included = within(included)
    record = _same_form(record, scanned)
    rows: dict[str, Row] = {}
    old: dict[str, Row] = {}  # the record's rows the difference looks at
    new: dict[str, Row] = {}  # the scan's
    compare, waiting = [], []
    away: dict[str, Row] = {}  # the record's rows under a folder that can't be reached
    for path, r in record.items():
        if is_excluded(path):
            continue  # forgotten: the exclusion travels apart
        if is_unreachable(path) or is_included(path):
            rows[path] = r
            if is_unreachable(path):
                away[path] = r
        elif nfc(path) not in made:
            old[path] = r
    for path in sorted(scanned):  # what sync made is the baseline at its paths, never the scan
        now = made.get(nfc(path))
        if now is not None and not is_excluded(path) and not is_unreachable(path):
            old[path] = replace(now, path=path)
    for path, r in scanned.items():
        if is_excluded(path) or is_unreachable(path):
            continue
        if is_included(path):
            compare.append(path)  # compared, never logged: the record holds it from now on
            rows[path] = r
        elif nfc(path) in made and path in old and _sync_made(old[path], r):
            rows[path] = r  # sync's own: taken, never logged
            del old[path]
        elif r.ident is None or (
            r.hash is None and path in old and old[path].song and r.sha256 != old[path].sha256
        ):
            waiting.append(path)  # not hashed yet, or a song that couldn't be read this time
            if path in old:
                rows[path] = old.pop(path)
        else:
            new[path] = r

    # what left a path and what came to one, matched by ident: moves
    left = sorted(p for p, r in old.items() if p not in new or not _kept(r, new[p]))
    came = sorted(p for p, r in new.items() if p not in old or not _kept(old[p], r))
    by_key: dict[tuple[bool, str | None], list[str]] = {}
    for p in came:
        by_key.setdefault(new[p].key, []).append(p)
    moves: list[tuple[str, str]] = []
    gone: list[str] = []
    # among files of one ident (an album's copy and a compilation's): the same bytes first (whole
    # hash, else fingerprint and fields), then a path another file now holds (else it would be a
    # `replace`, a trash everywhere), then in order of path
    paired: dict[str, str] = {}
    for p in left:
        targets = by_key.get(old[p].key, [])
        t = next((t for t in targets if _alike(old[p], new[t])), None)
        if t is not None:
            targets.remove(t)
            paired[p] = t
    for p in sorted(left, key=lambda p: (p not in new, p)):
        rest = by_key.get(old[p].key)
        if p not in paired and rest:
            paired[p] = rest.pop(0)
    for p in left:
        if p in paired:
            moves.append((p, paired[p]))
        else:
            gone.append(p)
    for p in sorted(away):  # moved out of a folder that can't be reached now: a move from there
        came_there = by_key.get(away[p].key)
        if came_there and away[p].ident is not None:
            to = came_there.pop(0)
            moves.append((p, to))
            old[p] = away[p]
            del rows[p]
    moved_to = {to: frm for frm, to in moves}
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in ORDER}

    def hashed(r: Row) -> Row | None:
        """`r` with its whole hash, worked out when it isn't held; None while it can't be."""
        if r.sha256 is not None:
            return r
        sha = whole(r.path) if whole is not None else None
        return None if sha is None else replace(r, sha256=sha)

    def changed(before: Row, now: Row) -> Row:
        """The changes of a file that kept its ident (`tags`, `outside`, `playlist`, `rule`),
        logged; the row the record keeps for it."""
        if before.song != now.song:  # the same bytes, read as a song once: still that song
            song = before if before.song else now
            return replace(song, path=now.path, sha256=now.sha256 or before.sha256)
        if before.playlist and not now.playlist:  # read as no playlist this time (cut short
            waiting.append(now.path)  # while written): it waits, as an unreadable song does
            return before
        if before.playlist or now.playlist:
            if canonical(before.rule) != canonical(now.rule):
                out[logs.RULE].append({"path": now.path, "rule": now.rule})
            if now.rule is None and now.lines is not None and before.lines != now.lines:
                lines = [list(x) for x in now.lines]
                out[logs.PLAYLIST].append({"path": now.path, "lines": lines})
            return now
        if not now.song:
            return now
        fields = _fields_changed(before.fields, now.fields)
        nonsound = now.nonsound if now.nonsound is not None else before.nonsound
        if fields:
            out[logs.TAGS].append(_named(now) | {"fields": fields})
        # the fingerprint leaves MusiKata's fields out: a change of it is another program's
        # frames, logged beside the fields' (a whole hash, which holds the fields, tells only
        # while they stay)
        outside = nonsound != before.nonsound and before.nonsound is not None
        if before.nonsound is None and None not in (before.sha256, now.sha256) and not fields:
            outside = before.sha256 != now.sha256  # no fingerprint yet: its bytes tell
        if outside:
            done = hashed(now)
            if done is None:
                waiting.append(now.path)
                return replace(now, nonsound=before.nonsound, sha256=None)
            out[logs.OUTSIDE].append(_named(now) | {"sha256": done.sha256, "nonsound": nonsound})
            return done
        return replace(now, nonsound=nonsound, sha256=now.sha256 or before.sha256)

    for frm, to in moves:
        out[logs.MOVE].append({"from": frm, "to": to, "hash": old[frm].ident})
    moved_from = {frm for frm, _ in moves}
    for path in sorted(new):
        r = new[path]
        if path in moved_to:
            rows[path] = changed(old[moved_to[path]], r)
        elif path in old and _kept(old[path], r):
            rows[path] = changed(old[path], r)
        elif path in old and path not in moved_from:  # another file at the path: replaced
            done = hashed(r)
            if done is None:
                waiting.append(path)
                rows[path] = old[path]
                continue
            out[logs.REPLACE].append(_named(old[path]) | {"new": _new(done)})
            rows[path] = done
        else:  # a new file, at a path free or left by a move
            done = hashed(r)
            if done is None:
                waiting.append(path)
                continue
            out[logs.FILE].append(_new(done))
            rows[path] = done
    unhashed = {(scanned[p].song, scanned[p].size) for p in waiting if p in scanned
                and scanned[p].ident is None}  # fmt: skip
    for path in gone:
        if path in new and path not in moved_to:
            continue  # replaced, above
        r = old[path]
        if merge.nfc(path) in held:
            rows[path] = r  # R2.10.1's question open: kept, nothing logged
            continue
        if (r.song, r.size) in unhashed or unreachable:  # moved where it can't be told yet: to
            rows[path] = r  # a file not hashed yet, or a folder that can't be reached; it waits
            waiting.append(path)
            continue
        out[logs.MISSING].append(_named(r) | {"size": r.size})
    changes = [c for kind in ORDER for c in _entries(kind, out[kind])]
    return Difference(tuple(changes), dict(sorted(rows.items())), tuple(sorted(waiting)),
                      tuple(sorted(compare)))  # fmt: skip


# ---------- the snapshot


@dataclass(frozen=True)
class Snapshot:
    """A snapshot (A8.10): the sender's library id and log identity; its **merge base**, the
    library before the entries it still keeps (`rows`, each file by its path with its whole hash,
    and `values`, those kept beside the files by scope and key); how far that base holds each log
    (`seen`: each chain's base, `n` and fingerprint, a log the base holds none of left out); how
    far the sender had applied each when it sent it (`upto`); and its id, the SHA-256 of all that,
    so the parts of two snapshots never mix."""

    library: str
    log: str
    seen: Mapping[str, tuple[int, str]]
    rows: Mapping[str, Row]
    values: Mapping[tuple[str, str], Any] = field(default_factory=dict)
    upto: Mapping[str, tuple[int, str]] = field(default_factory=dict)
    id: str = ""

    @property
    def base(self) -> merge.Library:
        """The merge base as `merge.land` takes it."""
        files = {
            p: merge.File(r.sha256 or "", r.size, r.hash, dict(r.fields), r.nonsound, r.added or 0)
            for p, r in sorted(self.rows.items())
        }  # fmt: skip
        return merge.Library(files, dict(self.values))


def library_rows(library: merge.Library) -> dict[str, Row]:
    """A library's files as rows, each with its whole hash: what a snapshot sends of its base,
    and what a receiver plans its own files against once it has landed the kept entries."""
    return {
        p: Row(p, f.size, f.hash, f.sha256, f.nonsound if f.hash else None, f.fields, f.added)
        for p, f in sorted(library.files.items())
    }  # fmt: skip


def _positions_json(seen: Mapping[str, tuple[int, str]]) -> dict[str, Any]:
    return {k: {"n": n, "fingerprint": fp} for k, (n, fp) in sorted(seen.items())}


def snapshot(
    library: str,
    identity: str,
    base: merge.Library,
    seen: Mapping[str, tuple[int, str]],
    upto: Mapping[str, tuple[int, str]],
) -> Snapshot:
    """The snapshot a copy sends (A8.10): its merge base `base` (the library before the entries
    it still keeps), `seen` how far that base holds each log (`bases`: its chains' bases), and
    `upto` how far it has applied each (`positions`)."""
    rows = library_rows(base)
    values = dict(sorted(base.values.items()))
    body = {
        "library": library,
        "log": identity,
        "seen": _positions_json(seen),
        "upto": _positions_json(upto),
        "songs": [rows[p].to_json() for p in rows],
        "values": [[sc, k, v] for (sc, k), v in values.items()],
    }
    sid = hashlib.sha256(canonical(body).encode()).hexdigest()
    return Snapshot(library, identity, dict(seen), rows, values, dict(upto), sid)


def bases(log: logs.Log) -> dict[str, tuple[int, str]]:
    """How far a copy's merge base holds each log: each chain's base (the last entry dropped, or
    where a snapshot began it) with its fingerprint, a log dropped none of left out."""
    return {k: (c.base, c.base_fp) for k, c in sorted(log.chains.items()) if c.base}


def parts(snap: Snapshot, room: int = wire.MAX_JSON) -> list[wire.Message]:
    """A snapshot as `record` messages, each at most `room` bytes of JSON (a message's 1 MiB):
    every one names the format, the snapshot's id, the library, the log identity and its place
    among them, the first how far the base holds each log and how far the sender had applied
    each, and each as many of the base's rows (`songs`) and values (`values`, each its scope, key
    and value) as fit. RecordError for one past what one message carries."""
    head: dict[str, Any] = {"type": TYPE, "format": FORMAT, "id": snap.id}
    head |= {"library": snap.library, "log": snap.log}
    first = head | {"seen": _positions_json(snap.seen), "upto": _positions_json(snap.upto)}
    most = {"part": logs.MAX_N, "parts": logs.MAX_N, "songs": [], "values": []}  # the widest
    groups: list[list[tuple[str, Any]]] = [[]]
    size = _size(first | most)
    items: list[tuple[str, Any, str]] = [
        ("songs", snap.rows[p].to_json(), p) for p in sorted(snap.rows)
    ]
    items += [("values", [sc, k, v], f"{sc} {k}") for (sc, k), v in sorted(snap.values.items())]
    for where, item, name in items:
        cost = _size({"x": item}) - _size({"x": None}) + 5  # the item, a comma, its share
        if groups[-1] and size + cost > room:
            groups.append([])
            size = _size(head | most)
        if size + cost > room:
            raise RecordError(f"{name!r:.80} is past what a message carries")
        groups[-1].append((where, item))
        size += cost
    k = len(groups)
    return [
        (first if i == 0 else head)
        | {"part": i, "parts": k}
        | {w: [x for where, x in g if where == w] for w in ("songs", "values")}
        for i, g in enumerate(groups)
    ]


MAX_PARTS = 16_384  # a snapshot's parts at most: 16 GiB of messages, far past any library's
MAX_ROWS = 4_000_000  # a snapshot's files at most (a library of 2 million songs, and as many more)


class Assembler:
    """A snapshot's messages gathered in order (a connection keeps it): `feed` gives the snapshot
    once the last part is in, None before; RecordError when a message isn't the next part of
    one snapshot (another id, library, log or count; a newer format's: update here), or holds a
    row without its whole hash, a path that isn't one under the root, or a value that isn't one
    (the snapshot is then refused whole)."""

    def __init__(self) -> None:
        self._head: tuple[str, str, int, str] | None = None
        self._seen: dict[str, tuple[int, str]] = {}
        self._upto: dict[str, tuple[int, str]] = {}
        self._rows: dict[str, Row] = {}
        self._values: dict[tuple[str, str], Any] = {}
        self._next = 0

    def feed(self, message: Mapping[str, Any]) -> Snapshot | None:
        part, count, form = message.get("part"), message.get("parts"), message.get("format")
        if (
            message.get("type") != TYPE
            or type(part) is not int
            or type(count) is not int
            or not 0 <= part < count
            or part != self._next
        ):
            raise RecordError(f"not part {self._next} of a snapshot")
        if count > MAX_PARTS:  # M6 of the S9 review: a snapshot past any library's size
            raise RecordError(f"a snapshot of {count} parts, past {MAX_PARTS}")
        if type(form) is not int or form < 1:
            raise RecordError("a snapshot's part has no format")
        if form > FORMAT:
            raise RecordError("a snapshot of a newer format: update MusiKata here")
        library, identity = _uuid(message, "library"), _uuid(message, "log")
        sid = _hex(message.get("id"), "id")
        if sid is None:
            raise RecordError("a snapshot's part has no id")
        if part == 0:
            self._head = (library, identity, count, sid)
            self._seen = _seen_of(message.get("seen", {}), "seen")
            self._upto = _seen_of(message.get("upto", {}), "upto")
        elif self._head != (library, identity, count, sid):
            raise RecordError("a part of another snapshot")
        songs, values = message.get("songs", []), message.get("values", [])
        if not isinstance(songs, list) or not isinstance(values, list):
            raise RecordError("songs or values isn't a list")
        for v in songs:
            r = row_of(v)
            if r.sha256 is None:
                raise RecordError(f"{r.path!r:.80} has no whole hash to fetch it by")
            if r.path in self._rows:
                raise RecordError(f"{r.path!r:.80} twice in one snapshot")
            if len(self._rows) >= MAX_ROWS:
                raise RecordError(f"a snapshot of more than {MAX_ROWS} files")
            self._rows[r.path] = r
        for v in values:
            if not (
                isinstance(v, list) and len(v) == 3 and v[0] in merge.SCOPES
                and isinstance(v[1], str)
            ):  # fmt: skip
                raise RecordError("a value isn't its scope, key and value")
            self._values[v[0], v[1]] = v[2]
        self._next += 1
        if self._next < count:
            return None
        return Snapshot(
            library, identity, self._seen, self._rows, self._values, self._upto, sid
        )  # fmt: skip


@dataclass(frozen=True)
class Held:
    """A file the snapshot and the receiver hold otherwise, held for the comparison (`compare`): the
    sender's row, the receiver's (None when the name clashes with another of the snapshot's), and
    how: "tags" (one path, one ident, other fields), "place" (one ident at two paths), "file"
    (two idents at one path) or "name" (two of the snapshot's paths one name where case is set
    aside)."""

    theirs: Row
    mine: Row | None
    how: str


@dataclass(frozen=True)
class Plan:
    """What a snapshot does on the receiver: the files to fetch (it lacks them; nothing logged),
    those that agree, those held for the comparison, and those only it holds (`here`: sent to the
    others by the comparison, or, compared back in, `alone`: listed on it alone, R20.14)."""

    fetch: tuple[Row, ...]
    agree: tuple[tuple[Row, Row], ...]
    held: tuple[Held, ...]
    here: tuple[Row, ...]
    back_in: bool = False

    @property
    def alone(self) -> tuple[Row, ...]:
        return self.here if self.back_in else ()


def plan(theirs: Mapping[str, Row], mine: Mapping[str, Row], *, back_in: bool = False) -> Plan:
    """The receiver's plan from a snapshot's rows (`theirs`) and its own (`mine`): matched by
    name (a path, its case and Unicode form set aside, A8.15), then by ident (a song by its audio
    hash, a file by its whole hash, several of one in order of path). Never a delete, never a
    fetch to a name the receiver holds or another fetch takes."""
    names = {name_key(p): p for p in sorted(mine, reverse=True)}
    idents: dict[tuple[bool, str | None], list[str]] = {}
    matched: set[str] = set()
    fetch, agree, held = [], [], []
    taken: set[str] = set()
    pending = []
    for p in sorted(theirs):
        t = theirs[p]
        key = name_key(p)
        m = p if p in mine and p not in matched else names.get(key)  # the exact path first
        if m is not None and m not in matched:
            matched.add(m)
            taken.add(key)
            if mine[m].same_as(t):
                agree.append((t, mine[m]))
            else:
                held.append(Held(t, mine[m], "tags" if mine[m].key == t.key else "file"))
        elif key in taken or m is not None:
            held.append(Held(t, None, "name"))
        else:
            taken.add(key)
            pending.append(t)
    for p in sorted(mine):
        if p not in matched:
            idents.setdefault(mine[p].key, []).append(p)
    for t in pending:
        others = idents.get(t.key)
        if others:
            m = others.pop(0)
            matched.add(m)
            held.append(Held(t, mine[m], "place"))
        else:
            fetch.append(t)
    here = tuple(mine[p] for p in sorted(mine) if p not in matched)
    return Plan(tuple(fetch), tuple(agree), tuple(held), here, back_in)


def carry_on(log: logs.Log, seen: Mapping[str, tuple[int, str]]) -> list[str]:
    """The receiver's log carried on from a snapshot's base (A8.10): a log it holds none of begun
    there (`log.begin`), one it holds counted applied up to there (the base holds those entries,
    and a receiver that applied more keeps it: its entries past the base land over it), so the
    entries the sender still keeps come by the exchange and land over the base as on the sender;
    its own log left as it is. Gives what couldn't be (a fingerprint that isn't the one held
    there: a fork; a log dropped here past the base: its entries between are gone), each said,
    that log left as it is."""
    problems = []
    for identity, (n, fp) in sorted(seen.items()):
        if identity == log.own:
            continue
        chain = log.chain(identity)
        if not chain.highest and not chain.base:
            log.begin(identity, n, fp)
            continue
        held = log.fingerprint_at(identity, n)
        if held is not None and held != fp:
            problems.append(f"{identity} {n}: the snapshot's isn't the entry held here")
            continue
        if chain.base > n:
            problems.append(f"{identity} {n}: dropped here past the snapshot's base")
            continue
        log.mark_applied(identity, n)
    return problems


def caught_up(log: logs.Log, upto: Mapping[str, tuple[int, str]]) -> bool:
    """Whether a receiver has applied as much of each log as the snapshot's sender had when it
    sent it (`Snapshot.upto`): only then is its library the sender's, or later, and planned."""
    return all(log.applied.get(k, 0) >= n for k, (n, _) in upto.items())
