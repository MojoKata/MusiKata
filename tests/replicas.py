"""Copies driven through the engine's pure core (`sync.replica`, A8.20): each copy a Replica over
the simulation's fakes (its folder a `syncsim.FakeDisk`, its waiting files and its offers on it, its
log in a `MemoryKeeper`), and a network between them that carries every frame through the wire's
framing and hands each to the replica as a session would (the log's `have` and `entry` read as
their kinds, a data frame to the stream its message named), one connection's frames in order and
the connections' interleaved as one seed says. A copy's own changes are made on its disk and
found by its scan, as a change made outside MusiKata is; its batches run as the engine runs them,
at once, or crashing at a step and recovered from `batch.json` at its next start.

    w = World(3, seed=7)
    w.found(0, {"a.flac": song_file("a")})   # copy 0 founds the library: its folder the base
    w.empty(1); w.connect(0, 1); w.settle()  # copy 1 fills from 0's snapshot
    w.edit(1, "a.flac", year=2001); w.scan(1); w.settle()
    assert w.disk(0) == w.disk(1)"""

from __future__ import annotations

import dataclasses
import random
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from syncsim import (
    LIBRARY,
    T0,
    Crash,
    FakeDisk,
    FakeFiles,
    FakeSource,
    MemoryKeeper,
    computer_id,
    digest,
    log_id,
    rows_of,
)
from syncsim import (
    song_file as song_file_of,
)

from musikata_core.sync import apply, merge, record, replica, wire
from musikata_core.sync import log as logs

NAMES = ("Desktop", "Laptop", "Studio-PC", "Media-PC", "Den")


class Clock:
    def __init__(self) -> None:
        self.ms = 0

    def now(self):  # type: ignore[no-untyped-def]
        return T0 + timedelta(milliseconds=self.ms)

    def monotonic(self) -> float:
        return self.ms / 1000


@dataclass
class Copy:
    n: int
    replica: replica.Replica
    disk: FakeDisk
    keeper: MemoryKeeper
    values: dict[tuple[str, str], Any] = field(default_factory=dict)  # its own stores
    history: list[Any] = field(default_factory=list)
    plans: list[record.Plan] = field(default_factory=list)
    saved: dict[str, Any] = field(default_factory=dict)  # record, base, aside as last kept
    crash: int | None = None  # the next batch crashes before this many operations
    ignored: set[str] = field(default_factory=set)  # its folders holding a .musikataignore

    @property
    def computer(self) -> str:
        return computer_id(self.n)


@dataclass(eq=False)
class Conn:
    a: int
    b: int
    open: bool = True
    to_log: dict[int, bool] = field(default_factory=dict)  # each receiver's data stream
    readers: dict[int, wire.Reader] = field(default_factory=dict)  # each receiver's


class World:
    """Copies and the network between them, driven by one seed."""

    def __init__(self, n: int, seed: int = 0, *, part: int = 5, span: int = 11) -> None:
        self.rng = random.Random(seed)
        self.clock = Clock()
        self.copies: list[Copy | None] = [None] * n
        self.part, self.span = part, span
        self.conns: list[Conn] = []
        self.queue: deque[tuple[Conn, int, bytes]] = deque()
        self.batches = 0
        self.meanwhile = seed % 4  # frames delivered while a batch is worked out
        self.crashes = 0

    # ----- copies

    def _make(self, n: int, files: dict[str, merge.File], founder: bool) -> Copy:
        disk, keeper = FakeDisk(dict(files)), MemoryKeeper()
        disk.transfer, disk.now_ms = True, lambda: self.clock.ms + T0_MS
        disk.local = {f.sha256 for f in files.values()}
        c = Copy(n, None, disk, keeper)  # type: ignore[arg-type]
        r = replica.Replica(
            LIBRARY,
            computer_id(n),
            log_=logs.Log(log_id(n)),
            keeper=keeper,
            clock=self.clock,
            disk=disk,
            files=FakeFiles(disk),
            source=FakeSource(disk),
            founder=founder,
            part=self.part,
            span=self.span,
            name=lambda: NAMES[n],
            names_=lambda: {computer_id(i): NAMES[i] for i in range(len(self.copies))},
            members=lambda: [computer_id(i) for i in range(len(self.copies)) if i != n],
            save_record=lambda rec: self._saved(c, "record", rec),
            save_base=lambda b: self._saved(c, "base", b),
            save_aside=lambda a: self._saved(c, "aside", a),
            drop_batch=disk.drop_batch,
            synced=lambda: c.saved.get("synced"),
            keep_synced=lambda identity: self._saved(c, "synced", identity),
            history_=c.history.append,
            on_plan=c.plans.append,
            new_identity=lambda: f"{n:08x}-2222-4000-8000-{self.rng.getrandbits(48):012x}",
            drop_log=keeper.drop,
            save_marks=keeper.save_marks,
        )
        disk.ready = r.transfers.ready
        c.replica = r
        self.copies[n] = c
        return c

    @staticmethod
    def _saved(c: Copy, what: str, value: Any) -> bool:
        c.saved[what] = value
        return True

    def copy(self, i: int) -> Copy:
        c = self.copies[i]
        assert c is not None
        return c

    def found(
        self, i: int, files: dict[str, merge.File], settings: dict[str, Any] | None = None
    ) -> Copy:
        """Copy `i` founds the library: its folder, scanned, with its settings, is the merge
        base."""
        c = self._make(i, files, True)
        c.values |= {(merge.SETTING, k): v for k, v in (settings or {}).items()}
        self.scan(i)
        return c

    def empty(self, i: int, files: dict[str, merge.File] | None = None) -> Copy:
        """Copy `i` joins with a folder holding `files` (none: empty): it fills from a snapshot."""
        c = self._make(i, files or {}, False)
        self.scan(i)
        return c

    def restart(self, i: int) -> Copy:
        """Copy `i` stops dead and starts again from its files: its record, base, aside and log as
        kept, `batch.json` recovered; its connections dropped."""
        old = self.copy(i)
        for conn in self.conns:
            if conn.open and i in (conn.a, conn.b):
                self.cut(conn)
        applied = (
            {k: n for k, (n, _) in old.saved["record"].seen.items()}
            if "record" in old.saved
            else {}
        )
        rec = old.saved.get("record")
        own = rec.log if rec is not None else log_id(i)
        found = logs.restore(
            own, _chains(old.keeper), old.keeper.marks, applied, self.clock.ms + T0_MS, {}
        )
        r = old.replica
        new = replica.Replica(
            LIBRARY,
            old.computer,
            log_=found[0],
            keeper=old.keeper,
            clock=self.clock,
            disk=old.disk,
            files=FakeFiles(old.disk),
            source=FakeSource(old.disk),
            record_=rec,
            base=old.saved.get("base"),
            aside=old.saved.get("aside"),
            founder=r.founder,
            part=self.part,
            span=self.span,
            name=r.name,
            names_=r.names,
            members=r.members,
            save_record=r.save_record_,
            save_base=r.save_base,
            save_aside=r.save_aside,
            drop_batch=old.disk.drop_batch,
            synced=r.synced,
            keep_synced=r.keep_synced,
            history_=r.history,
            on_plan=r.on_plan,
            new_identity=r.new_identity,
            drop_log=old.keeper.drop,
            save_marks=old.keeper.save_marks,
        )
        old.disk.ready = new.transfers.ready
        new.kept = old.replica.kept  # listings.json, written before what it says is dropped
        old.replica = new
        new.recover(
            old.disk.batch, old.disk.look, respelled=old.disk.mend, spelling=old.disk.spelling
        )
        return old

    def drop(self, *copies: int) -> None:
        """Copies (every one, by default) run the drop rule as the engine does each minute, their
        marks kept first; a crash mid-drop (`Crash`) restarts the copy."""
        for i in copies or range(len(self.copies)):
            c = self.copies[i]
            if c is None:
                continue
            c.replica.keep_marks()
            try:
                out = c.replica.drop()
            except Crash:
                self.crashes += 1
                self.restart(i)
                continue
            self._take(i, out)

    # ----- changes made on a copy's disk, then found by its scan

    def edit(self, i: int, path: str, **fields: object) -> None:
        d = self.copy(i).disk
        f = d.files[path]
        new = {k: v for k, v in {**f.fields, **fields}.items() if v is not None}
        d.files[path] = dataclasses.replace(f, fields=new, sha256=digest(f"{f.sha256} {new}"))
        d.local.add(d.files[path].sha256)

    def other_frames(self, i: int, path: str, what: str) -> None:
        """Another program's frames changed in a song on copy `i` (ReplayGain, its own): its
        fingerprint and its whole hash, its fields as they were (A8.12)."""
        d = self.copy(i).disk
        f = d.files[path]
        d.files[path] = dataclasses.replace(
            f, nonsound=digest(f"{what} other frames"), sha256=digest(f"{f.sha256} {what}")
        )
        d.local.add(d.files[path].sha256)

    def move(self, i: int, path: str, to: str) -> None:
        d = self.copy(i).disk
        d.files[to] = d.files.pop(path)

    def trash(self, i: int, path: str) -> None:
        d = self.copy(i).disk
        d.trashed.append((path, d.files.pop(path)))

    def to_trash(self, i: int, path: str) -> None:
        """Move to trash on copy `i`, as MusiKata saves it: the file to its trash, then a `trash`
        entry logged and the record brought up with it (the journal's way)."""
        c = self.copy(i)
        r = c.replica
        if r.record is None or path not in r.record.rows:
            return  # a file its scan hasn't logged yet (no member heard): Move to trash waits
        f = c.disk.files[path]
        self.trash(i, path)
        e = r.log.make(
            c.computer,
            self.clock.ms + T0_MS,
            logs.TRASH,
            "a trash",
            [{"path": path, "hash": f.hash}],
        )
        assert r._kept(e) and r.record is not None
        rows = {p: x for p, x in r.record.rows.items() if p != path}
        r.keep_record(r.record.after(r.log, rows))
        r.due = True  # its batch made, as the engine's `_grew` makes it after a save
        self._take(i, r.pump())

    def add(self, i: int, path: str, f: merge.File) -> None:
        d = self.copy(i).disk
        d.files[path] = f
        d.local.add(f.sha256)

    def scan(self, i: int) -> None:
        """Copy `i`'s scan: every file but those under a folder holding a .musikataignore,
        which it names as excluded (`scanner.walk`, `scanner.ignored_folders`, as the engine's)."""
        c = self.copy(i)
        inside = record.within(c.ignored)
        rows = {p: r for p, r in rows_of(c.disk.files) if not inside(p)}
        self.clock.ms += 1
        started = self.clock.ms + T0_MS
        self.clock.ms += 1
        own = {k: v for (scope, k), v in c.values.items() if scope == merge.SETTING}
        scan = replica.Scan(started, rows, excluded=sorted(c.ignored),
                            whole=lambda p: c.disk.files[p].sha256,
                            settings=own if c.replica.founding else {})  # fmt: skip
        self._take(i, c.replica.scanned(scan))

    def says(self, i: int, kind: str, *changes: dict[str, Any], **more: Any) -> Any:
        """Copy `i` logs an entry that writes nothing of its folder here (a choice, say); it."""
        c = self.copy(i)
        r = c.replica
        e = r.log.make(c.computer, self.clock.ms + T0_MS, kind, "said", list(changes), **more)
        assert r._kept(e)
        r.due = True
        self._take(i, r.pump())
        return e

    def value(self, i: int, kind: str, change: dict[str, Any]) -> None:
        """Copy `i` logs a value kept beside the files (a setting, an exclusion, a color, a
        playlist's list), as its journal would, and writes it into its own store."""
        c = self.copy(i)
        r = c.replica
        e = r.log.make(c.computer, self.clock.ms + T0_MS, kind, "a value", [change])
        assert r._kept(e)
        if kind == logs.PLAYLIST:
            c.values[merge.LIST, change["path"]] = change["lines"]
        else:
            scope, field_, value_of = merge._VALUES[kind]
            _write(c, scope, change[field_], value_of(change))
        if kind == logs.EXCLUDE:  # the journal forgets the folder's rows (`rows_after`)
            assert r.record is not None
            inside = record.within([change["path"]])
            rows = {p: x for p, x in r.record.rows.items() if not inside(p)}
            r.keep_record(r.record.after(r.log, rows))
        self._take(i, r.pump())
        r.due = True

    # ----- the network

    def connect(self, a: int, b: int) -> Conn:
        conn = Conn(a, b)
        self.conns.append(conn)
        for me, other in ((a, b), (b, a)):
            out = self.copy(me).replica.connect(conn, self.copy(other).computer)
            self._take(me, out)
        return conn

    def connect_all(self) -> None:
        live = [i for i, c in enumerate(self.copies) if c is not None]
        for x in live:
            for y in live:
                if x < y and not any(c.open and {c.a, c.b} == {x, y} for c in self.conns):
                    self.connect(x, y)

    def cut(self, conn: Conn) -> None:
        if not conn.open:
            return
        conn.open = False
        self.queue = deque(q for q in self.queue if q[0] is not conn)
        for me in (conn.a, conn.b):
            c = self.copies[me]
            if c is not None:
                self._take(me, c.replica.closed(conn))

    def _take(self, me: int, out: replica.Out) -> None:
        for conn, items in out.send.items():
            assert isinstance(conn, Conn)
            if not conn.open:
                continue
            to = conn.b if me == conn.a else conn.a
            for item in items:
                frame = (
                    wire.encode_data(item.chunk)
                    if isinstance(item, wire.Data)
                    else wire.encode(item)
                )
                self.queue.append((conn, to, frame))
        for conn in out.close:
            assert isinstance(conn, Conn)
            self.cut(conn)
        if out.scan:
            self.scan(me)

    def _deliver(self) -> bool:
        if not self.queue:
            return False
        # one connection's frames in order (TCP), the connections' interleaved by the seed
        heads: dict[int, int] = {}
        for k, (conn, to, _) in enumerate(self.queue):
            heads.setdefault(id(conn) * 2 + to, k)
        k = self.rng.choice(sorted(heads.values()))
        conn, to, frame = self.queue[k]
        del self.queue[k]
        c = self.copies[to]
        if c is None or not conn.open:
            return True
        (item,) = conn.readers.setdefault(to, wire.Reader()).feed(frame)
        assert not isinstance(item, wire.Broken), item
        logged = conn.to_log.get(to, False)
        if isinstance(item, dict):
            if "data" in item:
                conn.to_log[to] = item.get("type") == "entry"
            kind = wire.parse(item)
            if isinstance(kind, wire.Have | wire.Entry):
                if isinstance(kind, wire.Entry) and kind.entry is None:
                    conn.to_log[to] = True
                self._take(to, c.replica.receive(conn, kind, True))
                return True
            logged = False
        self._take(to, c.replica.receive(conn, item, logged))
        return True

    def _batches(self) -> bool:
        did = False
        for i, c in enumerate(self.copies):
            if c is None:
                continue
            begun = c.replica.begin()
            if begun is None:
                continue
            worked = begun.work()  # on the folder's thread: what comes meanwhile lands after it
            for _ in range(self.meanwhile):
                self._deliver()
            job = c.replica.planned(begun, worked)
            did = True
            self.batches += 1
            c.disk.ops, c.disk.crash_at = 0, c.crash
            try:
                done = job.run(
                    c.disk,
                    lambda scope, key, value, c=c: _write(c, scope, key, value),
                    c.disk.look,
                    whole=lambda p, c=c: c.disk.files[p].sha256,
                )
            except Crash:
                self.crashes += 1
                c.disk.crash_at = c.crash = None
                self.restart(i)
                continue
            self._take(i, c.replica.ran(job, done))
        return did

    def step(self, frames: int) -> None:
        """Up to `frames` frames delivered, batches made as they fall due."""
        for _ in range(frames):
            if not (self._deliver() or self._batches()):
                return

    def random(self, count: int) -> None:
        """The seed's own scenario on copies already filled: edits, moves, new files, Move to
        trash, each found by a scan, connections cut and made again, crashes mid-batch, and the
        network delivering a few frames between."""
        rng = self.rng
        for k in range(count):
            i = rng.randrange(len(self.copies))
            c = self.copy(i)
            files = sorted(c.disk.files)
            what = rng.choice(
                ["edit", "edit", "move", "add", "trash", "cut", "join", "crash", "value", "drop"]
            )
            if what == "edit" and files:
                self.edit(i, rng.choice(files), year=rng.randrange(1990, 2000))
                self.scan(i)
            elif what == "move" and files:
                to = f"Moved {k}/{rng.choice(files).rpartition('/')[2]}"
                if to not in c.disk.files:
                    self.move(i, rng.choice(files), to)
                    self.scan(i)
            elif what == "add":
                self.add(i, f"New/{k} {i}.flac", song(f"new {k} {i}"))
                self.scan(i)
            elif what == "trash" and files:
                self.to_trash(i, rng.choice(files))
            elif what == "cut":
                live = [x for x in self.conns if x.open]
                if live:
                    self.cut(rng.choice(live))
            elif what == "join":
                self.connect_all()
            elif what == "crash":
                c.crash = rng.randrange(0, 4)
            elif what == "drop":  # the minute's drop rule, now and then a crash mid-drop
                if rng.random() < 0.2:
                    c.keeper.fail.add(rng.choice(["crash marks", "drop"]))
                self.drop(i)
                c.keeper.fail -= {"crash marks", "drop"}
            elif what == "value":  # a setting or an exclusion, as a copy's journal logs them
                if rng.random() < 0.5:
                    self.value(
                        i,
                        "settings",
                        {"setting": "tags.history_days", "value": rng.randrange(1, 9)},
                    )
                else:
                    kind = rng.choice(["exclude", "include"])
                    self.value(i, kind, {"path": "Live"})
            self.clock.ms += rng.randrange(1, 2000)
            self.step(rng.randrange(0, 40))

    def heal(self) -> None:
        """Every copy joined, nothing crashing, each scanned, until nothing changes."""
        for c in self.copies:
            if c is not None:
                c.crash = None
        self.connect_all()
        self.settle()
        for i in range(len(self.copies)):
            self.scan(i)
        self.settle()

    def settle(self, steps: int = 200_000) -> None:
        """Delivers, batches and pumps until nothing is left to do, time moving on while files wait
        to stand a minute or the transfers wait on their clock."""
        idle = 0
        for _ in range(steps):
            if self._deliver() or self._batches():
                idle = 0
                continue
            due = [c for c in self.copies if c is not None and c.replica.deadline() is not None]
            if due:
                self.clock.ms = max(
                    self.clock.ms + 1, round(1000 * min(c.replica.deadline() for c in due))
                )  # type: ignore[type-var]
            elif idle < 3 and any(
                c is not None and (c.replica.transfers.left()[0] or c.replica.want)
                for c in self.copies
            ):
                self.clock.ms += 61_000  # a file stands a minute before it is offered
                idle += 1
            else:
                return
            for i, c in enumerate(self.copies):
                if c is not None:
                    self._take(i, c.replica.pump())
        raise AssertionError("the world didn't settle")

    # ----- what each copy holds

    def disk(self, i: int) -> dict[str, tuple[str | None, dict[str, Any]]]:
        """Copy `i`'s folder: each path's audio hash (a file's whole hash) and fields."""
        return {
            p: (f.hash or f.sha256, dict(f.fields))
            for p, f in sorted(self.copy(i).disk.files.items())
        }


T0_MS = round(T0.timestamp() * 1000)


def song(content: str, **fields: object) -> merge.File:
    """A song of 64 bytes or more (`syncsim.bytes_of` makes each file's bytes from its hashes:
    a shorter one's few bytes could be another's)."""
    return song_file_of(content.ljust(64, "."), **fields)


def _chains(keeper: MemoryKeeper) -> dict[str, list[logs.Entry]]:
    out: dict[str, list[logs.Entry]] = {}
    for (k, _), data in sorted(keeper.entries.items()):
        out.setdefault(k, []).append(logs.read(data))
    return out


def _write(c: Copy, scope: str, key: str, value: Any) -> list[str]:
    """A value written into copy `c`'s store, as `folder.Values` writes it: an exclusion is a
    .musikataignore made or taken away (`Copy.ignored`), which its scan then honors; a list or
    a rule rewrites its playlist's file (other bytes), named to be read again."""
    c.values[scope, key] = value
    if scope == merge.EXCLUDED:
        (c.ignored.add if value else c.ignored.discard)(key)
    if scope in (merge.LIST, merge.RULE) and key in c.disk.files:  # the playlist rewritten
        f = c.disk.files[key]
        sha = digest(f"{key} written {merge.canonical(value)}")
        c.disk.files[key] = dataclasses.replace(f, sha256=sha, size=f.size + 1)
        c.disk.local.add(sha)
        return [key]
    return []


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a == b


__all__ = ["World", "apply", "digest", "record"]
