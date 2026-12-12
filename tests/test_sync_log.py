"""The sync log (src/musikata_core/sync/log.py; A8.10, R20.13): entries made and read, their
canonical bytes and fingerprint against fixed vectors; each log identity's chain (numbered from 1, a
gap, a number twice with the same and other bytes, a bad `prev`); `have`s equal, ahead, behind, of a
log the other never heard of, a fingerprint that differs, in upper case; entries of a newer format
held with every later one of their log while the cluster's records in them are applied; kinds and
fields it doesn't know kept byte for byte and passed on; the drop rule's every case; too far behind;
entries marked ahead; entries past a message streamed at 1 MiB, a byte either side and far past it,
cut at every frame and resumed, a wrong fingerprint; exchanges over the wire's bytes and over two
sessions piped in memory, with the window that keeps what waits to be sent under 4 MiB; Hypothesis
over any delivery order, duplication and drop, and forks always caught; three and more copies in the
simulation (tests/syncsim.py), a middle copy relaying; and 100,000 entries exchanged (a speed test).

Why: the log is what every change rides on between copies. An entry lost, taken twice, taken out of
its chain, or dropped before every copy has it is a change that never lands or lands wrong, on one
copy only; and two folders writing one log identity must be caught, not merged (testing.md,
"Shapes": `sync.log`; A8.20)."""

import hashlib
import itertools
import json
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from syncsim import MemoryKeeper, Sim, computer_id, log_id

from musikata_core.sync import cluster, keys, session, wire
from musikata_core.sync import log as logs
from musikata_core.sync.log import (
    AHEAD_MS,
    DUPLICATE,
    FORK,
    GAP,
    INLINE_MAX,
    NEW,
    NONE,
    OLD,
    WINDOW,
    YEAR_MS,
    Behind,
    EntryError,
    Exchange,
    Forked,
    Log,
    Refused,
    Stored,
    TooFar,
)

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
NOW = round(T0.timestamp() * 1000)
DAY = 24 * 60 * 60 * 1000
A, B, C = log_id(1), log_id(2), log_id(3)
PC1, PC2, PC3 = computer_id(1), computer_id(2), computer_id(3)
MIB = 1 << 20


class Clock:
    def __init__(self, ms=NOW):
        self.ms = ms

    def now(self):
        return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=self.ms)

    def monotonic(self):
        return self.ms / 1000


class Copy:
    """A copy's log, its files in memory, and its clock."""

    def __init__(self, own, computer=PC1, ms=NOW):
        self.log, self.keeper, self.clock, self.computer = (
            Log(own),
            MemoryKeeper(),
            Clock(ms),
            computer,
        )

    def write(self, count=1, kind="tags", pad=0, **fields):
        made = []
        for _ in range(count):
            n = self.log.highest(self.log.own) + 1
            changes = [
                {"path": f"Artist/Album/{n:02d} Song.flac", "hash": "ab" * 32, "pad": "x" * pad}
            ]
            if kind in logs.PLACING:
                fields.setdefault("name", "Desktop")
            e = self.log.make(self.computer, self.clock.ms, kind, f"entry {n}", changes, **fields)
            self.hold([e])
            made.append(e)
        return made

    def hold(self, entries, applied=True):
        for e in entries:
            assert self.log.check(e) == NEW, (e.log, e.n)
            assert self.keeper.keep(e)
            self.log.add(e, self.clock.ms)
            if applied:
                for n in self.log.applicable(e.log):
                    self.log.mark_applied(e.log, n)
        return self

    def exchange(self, other):
        return Exchange(self.log, self.keeper, self.clock, other.computer)


def chain(identity, count, computer=PC1, kind="tags", start=(0, NONE), **fields):
    """`count` entries of one log, in order, from a base."""
    copy = Copy(identity, computer)
    if start[0]:
        copy.log.begin(identity, *start)
    return copy.write(count, kind, **fields)


def wire_items(frames, reader):
    """What a session passes up of frames: each message read as its kind, data as it is."""
    data = b"".join(
        wire.encode_data(m.chunk) if isinstance(m, wire.Data) else wire.encode(m) for m in frames
    )
    return [item if isinstance(item, wire.Data) else wire.parse(item) for item in reader.feed(data)]


class Pipe:
    """Two copies' exchanges over the wire's bytes, both ways, a round at a time: what each said
    in one round is read by the other in the next. `queued` is the most bytes one side gave at
    once (what the edge holds for the other, A8.6's 4 MiB). A side's Broken closes the connection,
    as the engine does: nothing more is read either way (`closed`)."""

    def __init__(self, a, b):
        self.copies = (a, b)
        self.ex = (a.exchange(b), b.exchange(a))
        self.readers = (wire.Reader(), wire.Reader())
        self.events = ([], [])
        self.queued = 0
        self.rounds = 0
        self.frames = [[], []]  # what each side read, round by round
        self.closed = False

    def start(self):
        self.pending = [self._out(0, self.ex[0].start()), self._out(1, self.ex[1].start())]
        return self

    def _out(self, side, out):
        self.events[side].extend(out.events)
        if any(isinstance(e, logs.Broken) for e in out.events):
            self.closed = True
        if any(isinstance(e, Stored) for e in out.events):  # applied at once, and said
            log = self.copies[side].log
            for identity in list(log.chains):
                for n in log.applicable(identity):
                    log.mark_applied(identity, n)
            out.send += self.ex[side].pump().send
        size = sum(
            len(m.chunk) if isinstance(m, wire.Data) else len(wire.encode(m)) for m in out.send
        )
        self.queued = max(self.queued, size)
        return out.send

    def run(self, cut=lambda side, items: False, rounds=100_000):
        """Rounds until neither side says anything; `cut(side, items)` true ends the connection
        before `side` reads them."""
        for _ in range(rounds):
            if self.closed or not any(self.pending):
                return self
            to_b, to_a = self.pending
            items = [wire_items(to_a, self.readers[0]), wire_items(to_b, self.readers[1])]
            for side in (0, 1):
                if items[side] and cut(side, items[side]):
                    self.pending = [[], []]
                    return self
            self.frames[0].append(items[0])
            self.frames[1].append(items[1])
            self.pending = [
                self._out(0, self.ex[0].receive(items[0])) if items[0] else [],
                self._out(1, self.ex[1].receive(items[1])) if items[1] else [],
            ]
            self.rounds += 1
        raise AssertionError("still exchanging")  # pragma: no cover

    def of(self, side, kind):
        return [e for e in self.events[side] if isinstance(e, kind)]


def forked(common, count, identity=C, computer=PC3, **kw):
    """Another folder's chain of one log identity: `common` and then `count` of its own."""
    return common + Copy(identity, computer).hold(common).write(count, **kw)


def exchanged(a, b, **kw):
    return Pipe(a, b).start().run(**kw)


def held(copy):
    return set(copy.log.held())


# ---------- an entry


def a8_10_example():
    text = (ROOT / "docs/architecture/A8-sync/A8.10-log.md").read_text()
    return json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))


def test_a8_10s_example_is_an_entry_its_bytes_canonical_and_its_fingerprint_fixed():
    """A vector: the example's canonical bytes and their SHA-256, so any change to how an entry's
    bytes are written fails here."""
    example = a8_10_example()
    data = logs.canonical(example)
    entry = logs.read(data)
    assert data.startswith(b'{"format":1,"log":"0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f","n":1205,')
    assert b'"seen":{"0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f":1204,' in data and b": " not in data
    assert entry.fingerprint == hashlib.sha256(data).hexdigest()
    assert entry.fingerprint == "aa282b44a911e305d1d8f9444db4abc2ed8dc15185e02fc4a1584d0878710f8a"
    assert len(data) == 645
    assert (entry.format, entry.log, entry.n, entry.kind) == (1, example["log"], 1205, "tags")
    assert entry.prev == example["prev"] and entry.computer == example["computer"]
    assert entry.time == round(
        datetime(2026, 12, 10, 20, 45, 12, 120000, tzinfo=UTC).timestamp() * 1000
    )
    assert entry.seen == example["seen"] and entry.readable and entry.known
    assert logs.from_object(json.loads(data)) == entry


def test_an_entrys_bytes_are_fixed_text_as_itself():
    """A vector of the bytes themselves: any change to their layout fails here."""
    change = {"path": "Café/01 ü.flac", "hash": "ab" * 32}
    e = logs.make(A, 1, NONE, PC1, 0, {}, "trash", "Moved to trash: 1 song", [change])
    assert (
        e.data
        == (
            '{"format":1,"log":"00000001-1111-4000-8000-000000000001","n":1,"prev":"' + NONE + '",'
            '"computer":"00000001-0000-4000-8000-000000000001","time":"1970-01-01T00:00:00.000Z",'
            '"seen":{},"kind":"trash","description":"Moved to trash: 1 song",'
            '"changes":[{"path":"Café/01 ü.flac","hash":"' + "ab" * 32 + '"}]}'
        ).encode()
    )
    assert e.fingerprint == "6fb268dfecb69a73f4d8fcfdc9f4dec11d1a3d16fe918a8a85aaedbd64b6aed0"


def test_an_entry_made_is_written_in_a8_10s_order_and_reads_back_the_same():
    e = logs.make(
        A,
        1,
        NONE,
        PC1,
        NOW,
        {B: 3, A: 0},
        "file",
        "Added 1 song",
        [{"path": "a.flac"}],
        name="Desktop",
        extra={"later": [1]},
    )
    assert list(json.loads(e.data)) == [
        "format", "log", "n", "prev", "computer", "name", "time", "seen", "kind", "description",
        "changes", "later",
    ]  # fmt: skip
    assert json.loads(e.data)["seen"] == {A: 0, B: 3}
    assert e.data == logs.canonical(json.loads(e.data))
    assert json.loads(e.data)["time"] == "2026-12-11T15:00:00.000Z"
    assert logs.read(e.data) == e and hash(logs.read(e.data)) == hash(e) and e != e.data


def test_a_cluster_record_rides_in_an_entry_of_its_kind_unchanged():
    key = keys.key_from_seed(b"\x01" * 32)
    founding = cluster.found(key, A, PC1, "Desktop", NOW)
    e = logs.make(A, 1, NONE, PC1, NOW, {}, "founding", "Founded", record=founding.to_json())
    assert e.record == founding.to_json() and logs.records_of([e]) == [founding.to_json()]
    assert cluster.parse(e.record).fingerprint == founding.fingerprint


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"", "not JSON"),
        (b"\xff", "not UTF-8"),
        (b'"x"', "not a JSON object"),
        (b"[1]", "not a JSON object"),
        (b"{", "not JSON"),
        (b'{"format":1,"format":1}', "a field twice"),
        (b'{"format":NaN}', "NaN isn't JSON"),
        (b'{"format":1e999}', "out of range"),
        (b'{"a":"\\ud800"}', "not UTF-8"),
        (b'{"format": 1}', "not canonical"),
        (b'{"format":1}\n', "not canonical"),
        (b'{"a":"\\u00e9"}', "not canonical"),
        (b'{"a":1.50}', "not canonical"),
        (b"\xef\xbb\xbf{}", "not JSON"),
        (b'{"a":' + b"[" * 31 + b"]" * 31 + b"}", "nested past 31"),
    ],
)
def test_bytes_that_arent_canonical_json_objects_arent_entries(data, why):
    """Shapes: an entry's file not UTF-8, not JSON, not canonical (a space, a line end, an escape
    or a number written otherwise), a BOM, a field twice, NaN, nested past what a message
    carries."""
    with pytest.raises(EntryError, match=re.escape(why)):
        logs.read(data)


def good():
    return json.loads(chain(A, 2)[1].data)


WRONG = [
    ("format", [None, "1", 0, 1.0, True]),
    ("log", [None, "0B6FD2A4-7C1E-4F3B-9E8D-2A1C5B7D9E0F", "x", 1]),
    ("n", [None, 0, -1, "2", 2.0, logs.MAX_N + 1]),
    ("prev", [None, NONE, "ab" * 31, "zz" * 32, "AB" * 32, 1]),
    ("kind", [None, "", "k" * 65, "a‮b", 1]),
    ("computer", [None, "B2C4E6A8-1D3F-4A5B-8C7D-9E0F1A2B3C4D", "Desktop"]),
    (
        "time",
        [
            None,
            "2026-12-11T15:00:00Z",
            "2026-02-30T00:00:00.000Z",
            "3001-01-01T00:00:00.000Z",
            1765400000000,
        ],
    ),
    ("seen", [None, [], {A: -1}, {A: "1"}, {"x": 1}, {A: True}]),
    ("description", [None, 1, []]),
    ("changes", [None, {}, "x"]),
    ("name", [None, "", "n" * 256, "a\nb"]),
]


@pytest.mark.parametrize(("field", "value"), [(f, v) for f, vs in WRONG for v in vs])
def test_a_field_missing_of_another_type_or_out_of_range_isnt_an_entry(field, value):
    """Shapes: each field missing (`null`), of another type, out of range, in upper case."""
    obj = good()
    obj[field] = value
    with pytest.raises(EntryError, match=field if field != "prev" or value != NONE else "prev"):
        logs.read(logs.canonical(obj))
    del obj[field]
    if field != "name":  # only an entry that places a file must name its author
        with pytest.raises(EntryError, match=field):
            logs.read(logs.canonical(obj))


def test_a_placing_entry_names_its_author_and_the_first_entrys_prev_is_all_zeros():
    first = good() | {"n": 1, "prev": "ab" * 32}
    with pytest.raises(EntryError, match="all zeros"):
        logs.read(logs.canonical(first))
    with pytest.raises(EntryError, match="name"):
        logs.read(logs.canonical(good() | {"kind": "move"}))
    assert logs.read(logs.canonical(good() | {"kind": "move", "name": "Laptop"})).kind == "move"
    with pytest.raises(EntryError, match="record"):
        logs.read(logs.canonical(good() | {"kind": "removal"}))
    with pytest.raises(EntryError, match="record"):
        logs.read(logs.canonical(good() | {"kind": "removal", "record": {"kind": "name"}}))


def test_a_newer_format_is_read_for_its_envelope_and_cluster_record_alone():
    """Shapes: entries of a newer `format`: what every version reads of them (A8.9, A8.10)."""
    newer = {"format": 2, "log": A, "n": 3, "prev": "cd" * 32, "kind": "tags", "everything": "new"}
    e = logs.read(logs.canonical(newer))
    assert (e.format, e.n, e.readable, e.computer, e.time, e.seen) == (
        2,
        3,
        False,
        None,
        None,
        None,
    )
    removal = {
        "format": 9,
        "log": A,
        "n": 3,
        "prev": "cd" * 32,
        "kind": "removal",
        "record": {"kind": "removal", "x": 1},
    }
    assert logs.read(logs.canonical(removal)).record == {"kind": "removal", "x": 1}
    for broken in ({**newer, "n": 0}, {**newer, "kind": ""}, {**removal, "record": None}):
        with pytest.raises(EntryError):
            logs.read(logs.canonical(broken))


def test_kinds_and_fields_it_doesnt_know_are_kept_byte_for_byte():
    """Shapes: a kind and fields this version doesn't know: the bytes are the entry."""
    obj = good() | {"kind": "lyrics-v2", "zz": {"new": [1, "é", None]}, "changes": [{"x": 1.5}]}
    data = logs.canonical(obj)
    e = logs.read(data)
    assert e.data == data and not e.known and e.readable
    assert logs.from_object(json.loads(data)).data == data


def test_a_prev_in_upper_case_isnt_an_entry():
    """Shapes: a `prev` in upper case (review finding 11: it was read as the same fingerprint, so
    one entry had two byte forms, two fingerprints, and both were NEW after the entry before)."""
    first, second = chain(A, 2)
    obj = json.loads(second.data) | {"prev": first.fingerprint.upper()}
    with pytest.raises(EntryError, match="prev isn't 32 bytes in hexadecimal, in lower case"):
        logs.read(logs.canonical(obj))
    with pytest.raises(EntryError, match="lower case"):
        logs.from_object(obj)
    assert Copy(B).hold([first]).log.check(second) == NEW


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("Den\u200e PC", "Den PC"),  # a bidi mark
        ("Tab\there", "Tabhere"),
        ("x" * 300, "x" * logs.MAX_NAME),
        ("é" * 200, "é" * 127),  # cut at a character's end: 254 bytes
        ("  ", "  "),
    ],
)
def test_a_display_name_is_cleaned_before_its_entry_is_made(name, kept):
    """Review finding 11: `make` raised on a display name with a bidi mark or past 255 bytes, and
    the save's entry was lost (s12_misc.py 6). It cleans the name: its control and bidi characters
    out, cut to 255 bytes at a character's end."""
    log = Log(A)
    e = log.make(PC1, NOW, "file", "a song added", [], name=name)
    assert e.obj["name"] == kept and len(kept.encode()) <= logs.MAX_NAME
    with pytest.raises(EntryError, match="name"):  # nothing left of it
        log.make(PC1, NOW, "file", "a song added", [], name="\u202e\n")


# ---------- the chain


def test_entries_are_numbered_from_1_each_prev_the_one_before():
    made = chain(A, 3)
    assert [e.n for e in made] == [1, 2, 3]
    assert [e.prev for e in made] == [NONE, made[0].fingerprint, made[1].fingerprint]
    assert [e.seen[A] for e in made] == [0, 1, 2]


def test_what_an_entry_offered_is_to_a_copy():
    """Shapes: entries numbered from 1, a gap (it waits), a number twice with the same bytes
    (passed by) and other bytes (a fork); a `prev` that isn't the entry before; one dropped here
    already; a log first seen past its first entry."""
    ours = chain(A, 4)
    theirs = chain(A, 4, computer=PC2)  # another folder writing the same identity
    copy = Copy(B).hold(ours[:2])
    wrong_prev = logs.read(logs.canonical(json.loads(ours[2].data) | {"prev": "ab" * 32}))
    assert [copy.log.check(e) for e in ours] == [DUPLICATE, DUPLICATE, NEW, GAP]
    assert [copy.log.check(e) for e in theirs[:3]] == [FORK, FORK, FORK]
    assert copy.log.check(wrong_prev) == FORK
    assert Copy(B).log.check(ours[1]) == GAP
    copy.log.drop(A, 2)
    assert [copy.log.check(e) for e in ours] == [OLD, DUPLICATE, NEW, GAP]
    assert copy.log.check(theirs[1]) == FORK  # the base's own fingerprint is kept
    with pytest.raises(ValueError, match="isn't the next"):
        copy.log.add(ours[3], NOW)


def test_a_log_begun_from_a_snapshot_takes_entries_after_its_start():
    """Decision 2: a snapshot says how far its sender had seen each log; the log is held from
    there."""
    made = chain(A, 5)
    copy = Copy(B)
    copy.log.begin(A, 3, made[2].fingerprint.upper())
    assert copy.log.applied[A] == 3 and copy.log.check(made[3]) == NEW
    assert copy.log.have() == [wire.Held(A, 3, made[2].fingerprint, 4, 3)]
    copy.hold(made[3:])
    assert copy.log.have() == [wire.Held(A, 5, made[4].fingerprint, 4, 5)]
    with pytest.raises(ValueError, match="held already"):
        copy.log.begin(A, 9, NONE)
    with pytest.raises(ValueError, match="isn't an entry's number"):
        copy.log.begin(C, 0, NONE)


def test_a_log_restored_past_its_marks_is_held_from_its_lowest_entry():
    """Review finding 2: marks missing or saved before a drop held nothing of a log whose files
    start past them. Held from the lowest entry when everything before it was applied here."""
    made = chain(A, 6)
    log, problems = logs.restore(B, {A: made[3:]}, {}, {A: 6}, NOW)
    c = log.chains[A]
    assert (c.base, c.base_fp, c.highest) == (3, made[2].fingerprint, 6) and len(problems) == 1
    log, _ = logs.restore(B, {A: made[3:]}, {A: logs.Marks(1, made[0].fingerprint)}, {A: 6}, NOW)
    assert log.chains[A].base == 3
    log, problems = logs.restore(B, {A: made[3:]}, {}, {A: 2}, NOW)  # 3 not applied: comes again
    assert A not in log.chains and problems == [f"{A} 4 isn't next: it and those after come again"]


def test_the_own_log_held_to_less_than_it_made_makes_nothing_until_it_is_whole():
    """Review findings 2 and 3: an own log whose latest files were lost began again at its
    highest held (at 1 when none was), forking the log the others hold. It makes nothing until
    what it made is held again."""
    made = chain(A, 3)
    log, _ = logs.restore(A, {A: made[:2]}, {}, {A: 3}, NOW)
    assert log.own_cut()
    with pytest.raises(logs.OwnLogCut, match="held to 2 of 3"):
        log.make(PC1, NOW, "tags", "next")
    empty, _ = logs.restore(A, {}, {}, {A: 3}, NOW)
    with pytest.raises(logs.OwnLogCut, match="held to 0 of 3"):
        empty.make(PC1, NOW, "tags", "next")
    log.add(made[2], NOW)
    assert not log.own_cut() and log.make(PC1, NOW, "tags", "next").n == 4


def test_what_this_copy_has_seen_goes_in_its_next_entry():
    copy = Copy(A).hold(chain(B, 3, computer=PC2))
    (e,) = copy.write()
    assert e.seen == {A: 0, B: 3}
    assert copy.log.seen() == {A: 1, B: 3}


# ---------- newer formats, unknown kinds and the cluster's entries


def newer(identity, n, prev, kind="tags", **more):
    return logs.read(
        logs.canonical({"format": 2, "log": identity, "n": n, "prev": prev, "kind": kind, **more})
    )


def test_an_entry_of_a_newer_format_is_held_with_every_later_one_of_its_log_unapplied():
    """Shapes: entries of a newer `format` (held with every later one of their log, R20.13's
    "Desktop has a newer version")."""
    made = chain(A, 2)
    third = newer(A, 3, made[1].fingerprint)
    fourth = logs.make(A, 4, third.fingerprint, PC1, NOW, {}, "tags", "", [])
    copy = Copy(B).hold(made + [third, fourth])
    assert copy.log.highest(A) == 4 and copy.log.applied[A] == 2
    assert list(copy.log.applicable(A)) == [] and copy.log.newer() == {A: 3}
    other = Copy(C).hold(chain(C, 1))
    assert other.log.newer() == {} and list(Copy(C).log.applicable(C)) == []


def test_joins_and_removals_in_a_log_held_at_a_newer_format_are_applied_all_the_same():
    """Shapes: newer formats with their joins and removals applied (A8.9: the cluster's entries are
    read by every version)."""
    k1, k2, k3 = (keys.key_from_seed(bytes([i]) * 32) for i in (1, 2, 3))
    founding = cluster.found(k1, A, PC1, "Desktop", NOW)
    records = cluster.Records.start(founding)
    intro2 = cluster.introduce(k1, records.cluster, PC2, k2.public, "Laptop", NOW + 1)
    intro3 = cluster.introduce(k1, records.cluster, PC3, k3.public, "Studio", NOW + 2)
    removal = (
        cluster.Records.start(founding)
        .add([intro2])
        .records.removal(k1, keys.fingerprint(k2.public), NOW + 3)
    )
    first = newer(A, 1, NONE, "tags")
    entries = [first]
    for record in (intro2, intro3, removal):
        entries.append(
            newer(
                A, len(entries) + 1, entries[-1].fingerprint, record.kind, record=record.to_json()
            )
        )
    copy = Copy(B).hold(entries)
    assert list(copy.log.applicable(A)) == []
    added = records.add(logs.records_of(entries))
    view = added.records.work_out()
    assert {m.computer for m in view.members} == {PC1, PC3}
    assert keys.fingerprint(k2.public) in view.removed


def test_an_unknown_kind_is_kept_and_passed_on_byte_for_byte_through_a_middle_copy():
    """Shapes: kinds and fields it doesn't know (kept byte for byte and passed on)."""
    a, b, c = Copy(A, PC1), Copy(B, PC2), Copy(C, PC3)
    (odd,) = a.write(kind="hologram", extra={"zz": {"é": [1.25, None]}})
    exchanged(a, b)
    exchanged(b, c)
    assert c.keeper.entries[A, 1] == odd.data
    assert held(a) == held(b) == held(c)


# ---------- have, and what is sent for it


def test_haves_equal_ahead_and_behind_send_only_what_the_other_lacks():
    """Shapes: `have`s equal, ahead and behind per log, and naming a log the other never heard
    of."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    shared = chain(C, 4, computer=PC3)
    a.hold(shared[:4]).write(3)
    b.hold(shared[:2]).write(2)
    pipe = exchanged(a, b)
    assert held(a) == held(b) and len(held(a)) == 9
    sent_by_a = [i.entry["n"] for r in pipe.frames[1] for i in r if isinstance(i, wire.Entry)]
    sent_by_b = [
        (i.entry["log"], i.entry["n"])
        for r in pipe.frames[0]
        for i in r
        if isinstance(i, wire.Entry)
    ]
    assert sorted(sent_by_a) == [1, 2, 3, 3, 4]  # A's own 1 to 3, and C's 3 and 4
    assert sent_by_b == [(B, 1), (B, 2)]
    again = exchanged(a, b)  # equal: nothing but the haves
    assert not [
        i for r in again.frames[0] + again.frames[1] for i in r if isinstance(i, wire.Entry)
    ]


def test_a_have_says_each_log_first_kept_and_upper_case_fingerprints_read_the_same():
    copy = Copy(A).hold(chain(B, 3, computer=PC2))
    copy.write(2)
    copy.log.drop(B, 1)
    assert [h.to_wire() for h in copy.log.have()] == [
        {"log": A, "n": 2, "fingerprint": copy.log.fingerprint_at(A, 2), "applied": 2},
        {"log": B, "n": 3, "fingerprint": copy.log.fingerprint_at(B, 3), "first": 2, "applied": 3},
    ]
    upper = {
        "type": "have",
        "logs": [{"log": B, "n": 3, "fingerprint": copy.log.fingerprint_at(B, 3).upper()}],
    }
    ex = Exchange(copy.log, copy.keeper, copy.clock, PC2)
    ex.start()
    out = ex.receive([wire.parse(upper)])
    assert not [e for e in out.events if isinstance(e, Forked)] and ex.their[B][
        1
    ] == copy.log.fingerprint_at(B, 3)


def test_a_have_whose_fingerprint_differs_is_a_fork_caught_on_both_sides():
    """Shapes: a fingerprint that differs (a fork)."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    common = chain(C, 1, computer=PC3)
    a.hold(forked(common, 2))
    b.hold(forked(common, 2, kind="trash"))
    pipe = exchanged(a, b)
    assert pipe.of(0, Forked) == [Forked(C, 3)] and pipe.of(1, Forked) == [Forked(C, 3)]
    assert a.log.forks[C] == logs.Fork(C, 3, PC2) and b.log.forks[C].other == PC1
    assert a.log.highest(C) == b.log.highest(C) == 3  # each keeps the chain it has


def test_a_fork_past_the_others_highest_is_caught_by_its_entry():
    a, b = Copy(A, PC1), Copy(B, PC2)
    common = chain(C, 1, computer=PC3)
    a.hold(forked(common, 1))
    b.hold(forked(common, 2, kind="move", name="Den"))
    pipe = exchanged(a, b)
    # b finds it by a's have (2 differs), and shows a the entry after it, whose prev isn't a's 2
    assert pipe.of(0, Forked) == [Forked(C, 3)] and pipe.of(1, Forked) == [Forked(C, 2)]
    assert a.log.highest(C) == 2


def test_a_log_forked_with_the_other_is_said_once_and_its_entries_passed_by():
    common = chain(C, 1, computer=PC3)
    mine, theirs = forked(common, 2), forked(common, 2, kind="trash")
    a = Copy(A, PC1).hold(mine)
    ex = a.exchange(Copy(B, PC2))
    ex.start()
    have = wire.Have((wire.Held(C, 3, theirs[2].fingerprint),))
    assert ex.receive([have]).events == [Forked(C, 3)]
    out = ex.receive([have, wire.Entry(json.loads(theirs[1].data))])
    assert out.events == [] and a.log.highest(C) == 3 and a.log.forks == {C: logs.Fork(C, 3, PC2)}


def test_a_copy_too_far_behind_is_told_by_both_sides():
    """Shapes: a copy too far behind (its `have` below the first entry kept)."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    a.write(6)
    b.hold(chain(A, 6)[:2])
    a.log.drop(A, 4)
    pipe = exchanged(a, b)
    assert pipe.of(0, TooFar) == [TooFar(A, 2)] and pipe.of(1, Behind) == [Behind(A, 5)]
    assert b.log.highest(A) == 2
    fresh = Copy(C, PC3)  # never heard of the log: below its first entry too
    pipe = exchanged(a, fresh)
    assert pipe.of(0, TooFar) == [TooFar(A, 0)] and pipe.of(1, Behind) == [Behind(A, 5)]


def test_a_copy_too_far_behind_that_catches_up_elsewhere_is_sent_the_rest():
    """Review finding 10: too far behind was decided once per connection; a copy that caught up
    through another connection meanwhile was never sent the entries after on this one
    (s12_misc.py 2). Its `have` past the first entry kept clears it."""
    a, b, c = Copy(A, PC1), Copy(B, PC2), Copy(C, PC3)
    made = c.write(6)
    a.hold(made)
    b.hold(made[:2])
    a.log.drop(C, 4)
    pipe = Pipe(a, b).start().run()
    assert pipe.of(0, TooFar) == [TooFar(C, 2)] and pipe.of(1, Behind) == [Behind(C, 5)]
    b.hold(made[2:])  # from c, through another connection
    a.hold(c.write(2))
    pipe.pending = [pipe._out(0, pipe.ex[0].pump()), pipe._out(1, pipe.ex[1].pump())]
    pipe.run()
    assert b.log.highest(C) == 8 and pipe.of(0, TooFar) == [TooFar(C, 2)]


def test_a_copy_that_lost_the_files_of_entries_it_applied_isnt_too_far_behind():
    """Shapes: a copy whose files of entries it applied were lost (it holds less of a log than it
    applied), the other having dropped them: not too far behind, it holds the log again from the
    other's first entry kept (review finding 11: too far judged by what is applied)."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    made = a.write(6)
    b.hold(made[:2])
    b.log.mark_applied(A, 6)  # it applied 3 to 6, their files since lost
    a.log.drop(A, 5)
    pipe = exchanged(a, b)
    assert not pipe.of(0, TooFar) and not pipe.of(1, Behind)
    assert b.log.chain(A).base == 5 and held(b) == {(A, 6, made[5].fingerprint)}
    a.write(1)
    exchanged(a, b)
    assert b.log.highest(A) == 7
    assert b.log.check(chain(B, 3, computer=PC2)[2]) == GAP  # applied none of it: a gap


def test_a_have_said_in_parts_is_taken_once_whole():
    many = Copy(A, PC1)
    for i in range(logs.HAVE_CHUNK + 5):
        many.log.begin(f"{i:08x}-2222-4000-8000-{i:012x}", 1, "ab" * 32)
    other = Copy(B, PC2)
    pipe = exchanged(many, other)
    first = pipe.frames[1][0]
    assert [len(h.logs) for h in first] == [logs.HAVE_CHUNK, 5] and first[0].more
    assert len(pipe.ex[1].their) == logs.HAVE_CHUNK + 5 and pipe.ex[1].heard


# ---------- the drop rule


def exchanged_three():
    """Copies of A, B and C, each with entries of its own, all exchanged with each other."""
    copies = [Copy(A, PC1), Copy(B, PC2), Copy(C, PC3)]
    for c in copies:
        c.write(3)
    for x, y in itertools.combinations(copies, 2):
        exchanged(x, y)
    return copies


def test_an_entry_every_member_has_is_dropped():
    """Shapes: the drop rule: an entry every member has (by `have`)."""
    a, b, c = exchanged_three()
    for x, y in itertools.combinations((a, b, c), 2):
        exchanged(x, y)
    assert a.log.drops({PC2, PC3}, NOW) == {A: 3, B: 3, C: 3}
    for identity, upto in a.log.drops({PC2, PC3}, NOW).items():
        a.log.drop(identity, upto)
    assert a.log.have() == [wire.Held(i, 3, a.log.fingerprint_at(i, 3), 4, 3) for i in (A, B, C)]
    assert not list(a.log.held())


def test_an_entry_a_member_lacks_is_kept():
    """Shapes: one a member lacks."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    a.write(3)
    exchanged(a, b)
    a.write(2)
    assert a.log.drops({PC2}, NOW) == {A: 3}
    assert a.log.drops({PC2, PC3}, NOW) == {}  # a member that said nothing yet


def test_an_entry_a_member_has_waits_until_this_copy_applied_what_that_member_had():
    """Shapes: one a member has though this copy hasn't applied what that member had made by
    then (a change of the member's still to come could be concurrent with it)."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    a.write(2)
    b.write(2)
    ex = Exchange(a.log, a.keeper, a.clock, PC2)
    ex.start()
    have = wire.Have(
        (
            wire.Held(A, 2, a.log.fingerprint_at(A, 2), applied=2),
            wire.Held(B, 2, b.log.fingerprint_at(B, 2), applied=2),
        )
    )
    ex.receive([have])
    assert a.log.drops({PC2}, NOW) == {}  # B's own 1 and 2 not yet here
    a.hold(chain(B, 2, computer=PC2))
    assert a.log.drops({PC2}, NOW) == {A: 2, B: 2}


def test_an_entry_a_member_made_says_by_its_seen_what_it_had():
    """Shapes: a member's `have` never heard, but an entry it made (relayed) seen."""
    a, b, c = Copy(A, PC1), Copy(B, PC2), Copy(C, PC3)
    a.write(2)
    exchanged(a, b)
    b.write(1)  # seen: A at 2
    exchanged(b, c)  # c never talks to a
    c.write(1)  # seen: A 2, B 1
    exchanged(c, b)
    exchanged(b, a)
    assert a.log.stable({PC2, PC3}) == {A: 2, B: 1, C: 1}  # C 1: Laptop said, Studio made it
    assert a.log.drops({PC2, PC3}, NOW) == {A: 2, B: 1, C: 1}
    a.write(1)
    assert a.log.stable({PC2, PC3})[A] == 2


def test_an_entry_not_applied_here_is_never_dropped():
    a = Copy(A, PC1)
    made = chain(B, 2, computer=PC2)
    a.hold(made, applied=False)
    a.log.witness(PC2, {B: 2})
    assert a.log.drops({PC2}, NOW + 2 * YEAR_MS) == {}


@pytest.mark.parametrize(
    ("stored_ago", "time_off", "dropped"),
    [
        (YEAR_MS, 0, True),
        (YEAR_MS - 1, 0, False),
        (YEAR_MS - 1, -YEAR_MS, False),  # its time a year before the receiver's clock: kept
        (YEAR_MS, +YEAR_MS, True),  # its time a year after: dropped by when it was stored
        (2 * YEAR_MS, 0, True),
    ],
)
def test_an_entry_stored_a_year_ago_is_dropped_whatever_its_time_says(
    stored_ago, time_off, dropped
):
    """Shapes: one older than a year; the year counted from when each entry was stored, the
    receiver's clock and an entry's `time` a year apart either way."""
    writer = Copy(B, PC2, ms=NOW - stored_ago + time_off)
    made = writer.write(2)
    a = Copy(A, PC1, ms=NOW - stored_ago)
    a.hold(made)
    assert a.log.chains[B].stored_at(1) == NOW - stored_ago and a.log.chains[B].stored_at(3) is None
    # PC3 said nothing yet: not stable; PC2 made them, so a member holds them
    assert a.log.drops({PC2, PC3}, NOW) == ({B: 2} if dropped else {})


def test_entries_stored_over_days_are_dropped_by_their_own_day():
    a = Copy(A, PC1)
    made = chain(B, 4, computer=PC2)
    for i, e in enumerate(made):
        a.clock.ms = NOW + i * DAY  # a day apart: a run each
        a.hold([e])
    assert [r[:2] for r in a.log.chains[B].stored] == [[1, 1], [2, 2], [3, 3], [4, 4]]
    assert a.log.drops({PC2}, NOW + YEAR_MS + DAY) == {B: 4}  # PC2 made them: it has them
    assert a.log.drops({PC2, PC3}, NOW + YEAR_MS + DAY) == {B: 2}  # PC3 said nothing: a year
    a.log.drop(B, 2)
    assert [r[:2] for r in a.log.chains[B].stored] == [[3, 3], [4, 4]]
    with pytest.raises(ValueError, match="isn't past"):
        a.log.drop(B, 2)


def test_a_member_that_says_so_often_keeps_its_first_witnesses_and_its_latest():
    a = Copy(A, PC1)
    a.hold(chain(B, 2, computer=PC2))
    for n in range(1, logs.MAX_WITNESSES + 20):
        a.log.witness(PC2, {B: 1, C: n})  # C: a log never here, so none is satisfied
    a.log.witness(PC2, {B: 2})
    assert a.log.stable({PC2}) == {B: 2}


def test_an_entry_a_member_holds_but_hasnt_applied_isnt_stable():
    """Shapes: one a member holds but hasn't applied (here of a newer format: its next entry, made
    without it, would be concurrent with it, review finding 1); a `have` from an older copy, which
    says nothing of what it applied, witnesses nothing."""
    desktop = Copy(A, PC1)
    (first,) = desktop.write(1)
    obj = json.loads(first.data) | {"format": 2, "n": 2, "prev": first.fingerprint}
    second = logs.read(logs.canonical(obj))
    desktop.hold([second], applied=False)
    desktop.log.mark_applied(A, 2)  # a newer version made it
    old, third = Copy(B, PC2), Copy(C, PC3)
    exchanged(desktop, old)
    exchanged(desktop, third)
    third.log.mark_applied(A, 2)  # a newer version too
    exchanged(old, third)
    exchanged(desktop, third)
    assert old.log.highest(A) == 2 and old.log.applied[A] == 1
    assert third.log.drops({PC1, PC2}, NOW) == {A: 1}
    assert old.write(1)[0].seen[A] == 1  # made without A 2, which third keeps
    older = Copy(B, PC2).hold([first])
    ex = older.exchange(third)
    ex.start()
    ex.receive([wire.Have((wire.Held(A, 1, first.fingerprint),))])  # no `applied`
    assert older.log.stable({PC3}) == {A: 0}
    ex.receive([wire.Have((wire.Held(A, 1, first.fingerprint, applied=1),))])
    assert older.log.stable({PC3}) == {A: 1}


@pytest.mark.parametrize(("mine", "theirs"), [(3, 3), (1, 3), (3, 1)])
def test_a_forked_log_is_never_stable_and_holds_no_other_back(mine, theirs):
    """Shapes: a forked log (two folders writing one identity from a common start: neither side
    drops what the other never had), whichever branch is longer, and the other logs stable all the
    same (review finding 5)."""
    common = chain(C, 2, computer=PC3)
    one, two = Copy(A, PC1).hold(common), Copy(B, PC2).hold(common)
    one.hold(forked(common, mine, computer=PC1)[2:])
    two.hold(forked(common, theirs, computer=PC2)[2:])
    one.write(2)
    exchanged(one, two)
    assert C in one.log.forks and C in two.log.forks
    assert one.log.drops({PC2}, NOW + 2 * YEAR_MS) == {A: 2}
    assert two.log.drops({PC1}, NOW + 2 * YEAR_MS) == {A: 2}


def test_a_members_witness_on_another_chain_is_never_folded():
    """Shapes: a member says it holds a log to 5 by a fingerprint of another chain than the 3 to 5
    this copy then gets from a third copy (a fork not seen yet): never stable against it."""
    common = chain(C, 2, computer=PC3)
    mine, theirs = forked(common, 3, computer=PC1)[2:], forked(common, 3, computer=PC2)[2:]
    for later, dropped in ((mine, {}), (theirs, {C: 5})):
        x = Copy(A, PC1).hold(common)
        ex = x.exchange(Copy(B, PC2))
        ex.start()
        ex.receive([wire.Have((wire.Held(C, 5, theirs[-1].fingerprint, applied=5),))])
        x.hold(later)
        assert x.log.drops({PC2}, NOW) == dropped


def test_a_witness_below_the_first_entry_kept_is_taken_as_it_is():
    a = Copy(A, PC1)
    made = a.write(4)
    a.log.witness(PC2, {A: 4}, {A: (4, made[3].fingerprint)})
    a.log.drop(A, 3)
    a.log.witness(PC3, {A: 2}, {A: (2, "ab" * 32)})  # dropped here: nothing to compare
    assert a.log.stable({PC2, PC3}) == {A: 2}


def test_a_store_is_never_stamped_earlier_than_the_one_before():
    """Shapes: the receiver's clock set back years between stores (review finding 7)."""
    a = Copy(A, PC1)
    made = chain(B, 3, computer=PC2)
    a.hold(made[:1])
    a.clock.ms = NOW - 3 * YEAR_MS
    a.hold(made[1:])
    assert a.log.chains[B].stored == [[1, 3, NOW, NOW]]


def test_entries_stored_while_the_clock_was_years_behind_wait_for_a_member_to_hold_them():
    """Shapes: entries stored while this copy's clock was 3 years behind, the clock right again:
    none dropped by the year rule before another member has said it holds them (review finding
    7)."""
    c = Copy(A, PC1, ms=NOW - 3 * YEAR_MS)
    made = c.write(3)
    assert c.log.drops({PC2}, NOW) == {}
    c.log.witness(PC2, {}, {A: (2, made[1].fingerprint)})  # holds A to 2, applied none of it
    assert c.log.drops({PC2}, NOW) == {A: 2}


def test_drops_with_no_member_is_refused():
    """Shapes: no members (every entry would be stable: refused, review finding 11)."""
    c = Copy(A, PC1)
    c.write(3)
    with pytest.raises(ValueError, match="no members"):
        c.log.drops([], NOW)
    with pytest.raises(ValueError, match="no members"):
        c.log.drops(iter(()), NOW)


def drop_run(seed, lag, steps=300):
    """Three or four copies writing, connecting, cutting, dropping and restarting (every witness
    forgotten) at random, applying at once or lagging behind storing; each entry a copy stores
    checked against those it dropped already. Gives each concurrent pair found, and the events no
    healthy cluster gives. The review's s13 simulation, its files in memory."""
    rng = __import__("random").Random(seed)
    count = 3 + seed % 2
    copies = [Copy(log_id(i + 1), computer_id(i + 1)) for i in range(count)]
    members = [c.computer for c in copies]
    made, links, bad, odd = {}, {}, [], []
    marks = [{} for _ in copies]
    dropped = [{} for _ in copies]

    def apply(i):
        log = copies[i].log
        for identity in list(log.chains):
            for n in log.applicable(identity):
                log.mark_applied(identity, n)
        tell(i)

    def tell(i, but=None):
        for key, link in list(links.items()):
            if i in key and link is not but:
                side = key.index(i)
                out(link, side, link["ex"][side].pump())

    def out(link, side, o):
        i = link["key"][side]
        stored = [e.entry for e in o.events if isinstance(e, Stored)]
        odd.extend(e for e in o.events if not isinstance(e, Stored))
        for f in stored:
            for other, upto in dropped[i].items():
                if other == f.log:
                    continue
                for k in range(f.seen.get(other, 0) + 1, upto + 1):
                    if made[other, k].seen.get(f.log, 0) < f.n:
                        bad.append((i, (other, k), (f.log, f.n)))
        link["q"][1 - side] += [m if isinstance(m, wire.Data) else wire.parse(m) for m in o.send]
        if stored:
            if lag:
                tell(i, but=link)
            else:
                apply(i)

    def connect(i, j):
        key = (min(i, j), max(i, j))
        if key in links:
            return
        x, y = copies[key[0]], copies[key[1]]
        link = links[key] = {"key": key, "q": [[], []], "ex": (x.exchange(y), y.exchange(x))}
        out(link, 0, link["ex"][0].start())
        out(link, 1, link["ex"][1].start())

    def write(i):
        x = copies[i]
        x.clock.ms += 1000
        (e,) = x.write(1)
        made[e.log, e.n] = e
        tell(i)

    def drop(i):
        x = copies[i]
        others = [m for m in members if m != x.computer]
        for identity, upto in x.log.drops(others, x.clock.ms).items():
            x.log.drop(identity, upto)
            marks[i][identity] = logs.Marks.of(x.log.chains[identity])
            for k in [k for k in x.keeper.entries if k[0] == identity and k[1] <= upto]:
                del x.keeper.entries[k]
            dropped[i][identity] = upto

    def crash(i):
        for key in [k for k in links if i in k]:
            del links[key]
        x = copies[i]
        entries = {}
        for identity, n in x.keeper.entries:
            entries.setdefault(identity, []).append(made[identity, n])
        x.log, _ = logs.restore(x.log.own, entries, marks[i], x.log.applied, x.clock.ms)

    def deliver(key, side, k):
        link = links[key]
        items, link["q"][side][:k] = link["q"][side][:k], []
        out(link, side, link["ex"][side].receive(items))

    for _ in range(steps):
        roll, i, j = rng.random(), rng.randrange(count), rng.randrange(count)
        if roll < 0.25:
            write(i)
        elif roll < 0.40 and i != j:
            connect(i, j)
        elif roll < 0.43:
            links.pop((min(i, j), max(i, j)), None)
        elif roll < 0.55 and lag:
            apply(i)
        elif roll < 0.70:
            drop(i)
        elif roll < 0.73:
            crash(i)
        elif busy := [(k, s) for k, link in links.items() for s in (0, 1) if link["q"][s]]:
            key, side = rng.choice(busy)
            deliver(key, side, rng.randint(1, 6))
    for key in list(links):  # healed: every pair connected until quiet, all applied
        del links[key]
    for i, j in itertools.combinations(range(count), 2):
        connect(i, j)
    while busy := [(k, s) for k, link in links.items() for s in (0, 1) if link["q"][s]]:
        deliver(*busy[0], 6)
    for i in range(count):
        apply(i)
    tops = [
        {k: (c.highest, c.fingerprint_at(c.highest)) for k, c in x.log.chains.items()}
        for x in copies
    ]
    return bad, odd, all(t == tops[0] for t in tops), sum(len(d) for d in dropped)


@pytest.mark.slow  # 300 steps of three or four copies a run: tens of milliseconds each
@settings(deadline=None)
@given(st.integers(0, 10**6), st.booleans())
@example(155014, True)  # a `have` in flight older than what its copy had said since: not too far
def test_no_entry_is_ever_stored_concurrent_with_one_dropped(seed, lag):
    """A8.11 leans on the drop rule: once an entry is stable nothing can arrive concurrent with it
    (review finding 1: a member that held an entry but hadn't applied it witnessed it). Copies
    healed after it hold the same chains, none too far behind, forked or refused."""
    bad, odd, same, _ = drop_run(seed, lag)
    assert not bad and not odd and same


# ---------- entries from a clock ahead


@pytest.mark.parametrize(
    ("ahead_ms", "marked"),
    [(AHEAD_MS - 1000, False), (AHEAD_MS, False), (AHEAD_MS + 1, False), (AHEAD_MS + 1000, True)],
)
def test_an_entry_more_than_5_minutes_ahead_of_the_receiver_is_marked(ahead_ms, marked):
    """Shapes: an entry 4:59 and 5:01 minutes ahead of the receiver (marked ahead past 5). Times
    are written to the millisecond: 5:00.001 is ahead by a millisecond."""
    (e,) = chain(B, 1, computer=PC2)
    copy = Copy(A, PC1, ms=e.time - ahead_ms)
    added = copy.log.add(e, copy.clock.ms)
    assert added.ahead == (ahead_ms > AHEAD_MS) or not marked
    assert (1 in copy.log.chains[B].ahead) == (ahead_ms > AHEAD_MS)


# ---------- streaming an entry past a message


def big(size, identity=A, n=1, prev=NONE, computer=PC1):
    """An entry of exactly `size` bytes."""
    base = logs.make(identity, n, prev, computer, NOW, {}, "tags", "a big save", [{"pad": ""}])
    pad = size - len(base.data)
    assert pad >= 0
    return logs.make(
        identity, n, prev, computer, NOW, {}, "tags", "a big save", [{"pad": "x" * pad}]
    )


@pytest.mark.parametrize(
    ("size", "streamed"),
    [
        (INLINE_MAX - 1, False),
        (INLINE_MAX, False),  # its message 1 MiB exactly
        (INLINE_MAX + 1, True),
        (MIB - 1, True),
        (MIB, True),
        (MIB + 1, True),
        (10 * MIB, True),
    ],
)
def test_an_entry_past_a_message_is_streamed_in_data_frames_and_checked(size, streamed):
    """Shapes: an entry of 1 MiB exactly and a byte past (sent in data frames), of 10 MiB; a
    message is 1 MiB at most, an entry's with its envelope (25 bytes)."""
    e = big(size)
    a, b = Copy(A, PC1).hold([e]), Copy(B, PC2)
    pipe = exchanged(a, b)
    assert b.keeper.entries[A, 1] == e.data and b.log.fingerprint_at(A, 1) == e.fingerprint
    frames = [i for r in pipe.frames[1] for i in r]
    datas = [i for i in frames if isinstance(i, wire.Data)]
    assert bool(datas) == streamed
    assert all(len(d.chunk) <= wire.MAX_DATA for d in datas)
    if not streamed:
        assert len(wire.encode({"type": "entry", "entry": json.loads(e.data)})) - 5 == size + 25
    assert pipe.queued <= 4 * MIB
    assert not b.keeper.waits  # the waiting file gone once stored


def test_a_streamed_entry_is_written_as_it_comes_never_held_whole():
    e = big(3 * MIB)
    a, b = Copy(A, PC1).hold([e]), Copy(B, PC2)
    writes = []
    real = b.keeper.write_waiting
    b.keeper.write_waiting = lambda *args: writes.append(len(args[-1])) or real(*args)
    exchanged(a, b)
    assert sum(writes) == len(e.data) and max(writes) == wire.MAX_DATA


@pytest.mark.parametrize("cut_at", range(12))  # its 12 frames of 256 KiB
def test_a_stream_broken_off_at_any_frame_resumes_from_the_bytes_held(cut_at):
    """Shapes: an entry past a message broken off at every frame and resumed; its waiting file
    left by a crash (what the next connection's `have` says it holds)."""
    e = big(3 * MIB)
    a, b = Copy(A, PC1).hold([e]), Copy(B, PC2)
    count = itertools.count()

    def cut(side, items):
        return side == 1 and any(isinstance(i, wire.Data) and next(count) == cut_at for i in items)

    exchanged(a, b, cut=cut)
    got = sum(len(v) for v in b.keeper.waits.values())
    assert b.log.highest(A) == 0
    pipe = exchanged(a, b)
    resumed = sum(len(i.chunk) for r in pipe.frames[1] for i in r if isinstance(i, wire.Data))
    assert resumed == len(e.data) - got
    assert b.keeper.entries[A, 1] == e.data and not b.keeper.waits


def test_a_stream_whose_bytes_arent_its_fingerprint_is_refused():
    """Shapes: its bytes not its fingerprint (refused)."""
    e = big(2 * MIB)
    b = Copy(B, PC2)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    named = wire.Entry(None, A, 1, "ab" * 32, len(e.data))
    parts = [wire.Data(e.data[i : i + wire.MAX_DATA]) for i in range(0, len(e.data), wire.MAX_DATA)]
    out = ex.receive([named, *parts])
    assert out.events[0] == Refused(logs.NOT_ITS_FINGERPRINT, A, 1)
    assert [type(e) for e in out.events] == [Refused, logs.Broken]  # the connection closes
    assert b.log.highest(A) == 0 and not b.keeper.waits


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"x" * (INLINE_MAX + 1), logs.MALFORMED),
        (None, logs.NOT_NAMED),
    ],
)
def test_a_stream_that_isnt_the_entry_it_named_is_refused(data, why):
    other = big(INLINE_MAX + 10, n=1)
    data = data or other.data
    b = Copy(B, PC2)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    named = wire.Entry(None, C, 1, logs.fingerprint(data), len(data))
    out = ex.receive([named, wire.Data(data[: wire.MAX_DATA]), wire.Data(data[wire.MAX_DATA :])])
    assert [type(e) for e in out.events] == [Refused] and out.events[0].reason.startswith(why)
    assert not b.keeper.waits and b.log.highest(C) == 0


def test_a_stream_of_an_entry_held_already_or_forked_is_passed_by():
    e = big(INLINE_MAX + 100)
    b = Copy(B, PC2).hold([e])
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    parts = [wire.Data(e.data[: wire.MAX_DATA]), wire.Data(e.data[wire.MAX_DATA :])]
    out = ex.receive([wire.Entry(None, A, 1, e.fingerprint, len(e.data)), *parts])
    assert out.events == [] and not b.keeper.waits
    out = ex.receive([wire.Entry(None, A, 1, "cd" * 32, len(e.data)), *parts])
    assert out.events == [Forked(A, 1)] and not b.keeper.waits


def test_a_stream_is_written_only_for_the_next_entry_of_its_log():
    """Review finding 8: a stream naming any log and number was written before anything was
    checked: an unknown log at n 10^9 left its bytes on disk for good, and entry 3 offered to a copy
    holding none was written whole, then passed by. It is written only for an entry its log can
    take next (`Log.takes`), the restarted chain of a copy that lost the files of entries it
    applied among them."""
    size = INLINE_MAX + 100
    e1 = big(size)
    e2 = big(size, n=2, prev=e1.fingerprint)
    e3 = big(size, n=3, prev=e2.fingerprint)

    def stream(copy, e, identity=A, n=None, fp=None, total=None):
        ex = copy.exchange(Copy(A, PC1))
        ex.start()
        named = wire.Entry(None, identity, n or e.n, fp or e.fingerprint, total or len(e.data))
        chunks = [e.data[i : i + wire.MAX_DATA] for i in range(0, len(e.data), wire.MAX_DATA)]
        return ex.receive([named, *map(wire.Data, chunks)])

    b = Copy(B, PC2)
    writes = []
    real = b.keeper.write_waiting
    b.keeper.write_waiting = lambda *args: writes.append(args[:2]) or real(*args)
    assert stream(b, e3).events == [] and b.log.highest(A) == 0
    assert stream(b, e1, C, 10**9, "ab" * 32, 1 << 26).events == []
    assert writes == [] and not b.keeper.waits
    b.log.applied[A] = 2  # applied 1 and 2, their files lost: 3 is taken, held from it
    assert stream(b, e3).events == [Stored(e3)] and not b.keeper.waits and writes
    assert (b.log.chains[A].base, b.log.highest(A)) == (2, 3)


def test_a_have_says_the_waiting_files_of_entries_next_here_first():
    """Review finding 8: `have` said the first 64 waiting files by log identity, so 64 stale ones
    hid the one an exchange could resume. It says those of entries this copy can take next."""
    e = big(INLINE_MAX + 100, identity=B)
    b = Copy(A, PC2)
    for k in range(70):
        b.keeper.waits[log_id(0), k + 2, f"{k:064x}"] = bytearray(b"stale")  # past the next
    b.keeper.waits[B, 1, e.fingerprint] = bytearray(e.data[:100])
    (have,) = b.exchange(Copy(B, PC1)).start().send
    assert [(w["log"], w["n"], w["at"]) for w in have["waiting"]] == [(B, 1, 100)]


def test_a_stream_already_whole_here_is_finished_without_data():
    e = big(INLINE_MAX + 100)
    b = Copy(B, PC2)
    b.keeper.waits[A, 1, e.fingerprint] = bytearray(e.data)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    out = ex.receive([wire.Entry(None, A, 1, e.fingerprint, len(e.data), len(e.data))])
    assert out.events == [Stored(e)] and not b.keeper.waits


def test_a_waiting_file_left_whole_by_a_crash_is_finished_with_no_data_sent():
    e = big(2 * MIB)
    a, b = Copy(A, PC1).hold([e]), Copy(B, PC2)
    b.keeper.waits[A, 1, e.fingerprint] = bytearray(e.data)
    pipe = exchanged(a, b)
    assert pipe.of(1, Stored) == [Stored(e)] and not b.keeper.waits
    assert not [i for r in pipe.frames[1] for i in r if isinstance(i, wire.Data)]


def test_a_stream_resumed_past_a_waiting_file_lost_starts_again():
    e = big(INLINE_MAX + 100)
    b = Copy(B, PC2)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    out = ex.receive(
        [wire.Entry(None, A, 1, e.fingerprint, len(e.data), 1000), wire.Data(e.data[1000:])]
    )
    assert out.events[0] == Refused(logs.NOT_WRITTEN, A, 1) and b.log.highest(A) == 0
    assert [type(e) for e in out.events] == [Refused, logs.Broken] and ex.pump().send == []


def test_data_with_no_entry_named_is_passed_by():
    b = Copy(B, PC2)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    assert ex.receive([wire.Data(b"x")]).events == []


def test_a_sender_resumes_where_the_receivers_waiting_file_stops_and_never_past_the_window():
    """The window: what the other hasn't said it got stays under 2 MiB, so with a message of the
    cluster's records beside it what waits to be sent stays within A8.6's 4 MiB."""
    entries = [big(3 * MIB)]
    for _ in range(40):
        entries.append(
            logs.make(
                A,
                len(entries) + 1,
                entries[-1].fingerprint,
                PC1,
                NOW,
                {},
                "tags",
                "",
                [{"pad": "y" * 200_000}],
            )
        )
    a, b = Copy(A, PC1).hold(entries), Copy(B, PC2)
    b.keeper.waits[A, 1, entries[0].fingerprint] = bytearray(entries[0].data[:MIB])
    pipe = Pipe(a, b).start()
    unacked = []
    real = pipe.ex[0].receive

    def watched(items):
        out = real(items)
        unacked.append(pipe.ex[0].unacked)
        return out

    pipe.ex[0].receive = watched
    pipe.run()
    assert held(a) == held(b)
    assert max(unacked) <= WINDOW + INLINE_MAX and pipe.queued <= 4 * MIB
    sent = sum(len(i.chunk) for r in pipe.frames[1] for i in r if isinstance(i, wire.Data))
    assert sent == 2 * MIB


def sent_bytes(out):
    return sum(len(m.chunk) if isinstance(m, wire.Data) else len(wire.encode(m)) for m in out.send)


def test_haves_count_in_the_window_so_a_copy_that_stops_reading_is_queued_no_more():
    """Review finding 9: `have`s weren't under the window. A middle copy relaying entries to one
    that had stopped reading queued a `have` per entry past the window's entries, 4 MiB after some
    11,000 (s6_queue.py 1). They count in it (`wire.Have.counted`, in `got` alike); what waits is
    said, its latest, once the other says it got more, and `got` alone is never held back."""
    m, x = Copy(B, PC2), Copy(C, PC3)
    to_x, from_y = m.exchange(x), m.exchange(Copy(A, PC1))
    to_x.window = 64 << 10
    from_y.start()
    queued = to_x.start().send + to_x.receive([wire.Have()]).send  # x heard, then stops reading
    entries = chain(A, 600, pad=200)
    for e in entries:
        from_y.receive([wire.Entry(json.loads(e.data))])
        m.log.mark_applied(A, e.n)
        queued += to_x.pump().send
    size = sum(len(wire.encode(q)) for q in queued)
    assert sum(len(e.data) for e in entries) > 4 * to_x.window
    assert size <= to_x.window + len(entries[0].data) + wire.HAVE_BYTES + wire.HELD_BYTES
    pipe = Pipe(m, x)  # x reads again: what was queued, then the rest
    pipe.ex = (to_x, pipe.ex[1])
    pipe.pending = [queued, pipe._out(1, pipe.ex[1].start())]
    pipe.run()
    assert x.log.highest(A) == 600 and pipe.ex[1].their[A] == (600, entries[-1].fingerprint)
    assert pipe.ex[1].their_applied[A] == 600


def test_the_whole_have_goes_in_parts_under_the_window():
    """Review finding 9: `start` gave every part of the whole `have` at once (30,000 logs: past
    4 MiB). Its parts go while under the window, the rest as the other says it got them, its own
    acknowledgments saying `more` until its whole `have` is said."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    for k in range(2100):
        a.log.begin(log_id(1000 + k), 5, "ab" * 32)
        b.log.begin(log_id(5000 + k), 5, "cd" * 32)
    a.write(2)
    pipe = Pipe(a, b)
    for ex in pipe.ex:
        ex.window = 256 << 10
    pipe.start()
    assert [len(m["logs"]) for m in pipe.pending[0]] == [logs.HAVE_CHUNK]
    assert [m.get("more") for m in pipe.pending[0]] == [True]
    pipe.run()
    assert len(pipe.ex[1].their) == 2101 and len(pipe.ex[0].their) == 2101
    assert b.log.highest(A) == 2 and pipe.ex[0].unacked == 0 == pipe.ex[1].unacked
    assert wire.Have().counted == 0 and wire.Have(got=5).counted == 0


def test_an_entry_that_cant_be_stored_or_read_is_said_and_the_rest_go_on():
    a, b = Copy(A, PC1), Copy(B, PC2)
    a.write(2)
    b.keeper.fail.add("keep")
    pipe = exchanged(a, b)
    assert pipe.of(1, Refused) == [Refused(logs.NOT_STORED, A, 1)] and pipe.closed
    b.keeper.fail.clear()
    a.keeper.fail.add("read")
    pipe = exchanged(a, b)
    assert b.log.highest(A) == 0  # stuck on this connection: nothing sent, said (finding 10)
    assert pipe.of(0, logs.Stuck) == [logs.Stuck(A, 1, logs.UNREADABLE)]
    a.keeper.fail.clear()
    del a.keeper.entries[A, 1]
    pipe = exchanged(a, b)
    assert b.log.highest(A) == 0 and pipe.of(0, logs.Stuck) == [logs.Stuck(A, 1, logs.UNREADABLE)]
    a.keeper.entries[A, 1] = b"{}"  # its bytes no longer its fingerprint
    pipe = exchanged(a, b)
    assert b.log.highest(A) == 0
    assert pipe.of(0, logs.Stuck) == [logs.Stuck(A, 1, logs.NOT_ITS_FINGERPRINT)]


def test_an_entry_past_max_entry_is_never_made_and_one_held_is_stuck_said(monkeypatch):
    """Review finding 6: an entry past 64 MiB (a save of about 400,000 songs) could be made and
    kept, and its named message closed every connection as malformed. `make` refuses it (the
    writer splits such a save, A8.10); one held all the same is never sent: its log is stuck,
    said, and the other logs go on."""
    a = Copy(A, PC1)
    (held_big,) = a.write(1, pad=3000)
    b_entries = chain(B, 2, computer=PC2)
    a.hold(b_entries)
    monkeypatch.setattr(logs, "MAX_ENTRY", 2000)
    with pytest.raises(EntryError, match="past 2000"):
        a.write(1, pad=3000)
    assert a.log.highest(A) == 1 and a.write(1, pad=100)
    other = Copy(C, PC3)
    pipe = exchanged(a, other)
    assert pipe.of(0, logs.Stuck) == [logs.Stuck(A, 1, logs.TOO_BIG)]
    assert other.log.highest(A) == 0 and other.log.highest(B) == 2 and len(held_big.data) > 2000


@pytest.mark.parametrize("fails", ["keep", "write", "fingerprint"])
def test_an_entry_that_cant_be_kept_closes_the_connection_and_the_next_brings_the_log(fails):
    """Review finding 4: an entry refused once (a full disk, a file a scanner held) stalled its log
    for the connection's life: the sender had moved past it, and every later entry was a gap,
    passed by. The receiver closes the connection (Broken, after the Refused), and the next one
    brings the whole log; a stream resumes from its waiting file."""
    size = 300 if fails == "keep" else INLINE_MAX + 100
    a, b = Copy(A, PC1), Copy(B, PC2)
    a.write(1, pad=size)
    a.write(4)
    count = itertools.count()
    if fails == "keep":
        real_keep = b.keeper.keep
        b.keeper.keep = lambda e: next(count) > 0 and real_keep(e)
    elif fails == "write":
        real_write = b.keeper.write_waiting
        b.keeper.write_waiting = lambda *args: next(count) != 1 and real_write(*args)
    else:
        real_finish = b.keeper.finish_waiting
        b.keeper.finish_waiting = lambda *args: b"x" if next(count) == 0 else real_finish(*args)
    why = {"keep": logs.NOT_STORED, "write": logs.NOT_WRITTEN}.get(fails, logs.NOT_ITS_FINGERPRINT)
    pipe = exchanged(a, b)
    assert pipe.closed and pipe.of(1, Refused) == [Refused(why, A, 1)]
    assert [type(e) for e in pipe.events[1]][-2:] == [Refused, logs.Broken]
    assert b.log.highest(A) == 0
    pipe = exchanged(a, b)
    assert not pipe.closed and b.log.highest(A) == 5 and held(a) <= held(b)
    assert not b.keeper.waits


def test_a_copy_whose_store_fails_once_closes_and_takes_the_log_on_the_next_connection():
    """Review finding 4, in the simulation (s5_refused_stall.py): one store failing on an open
    connection left the other copy 25 entries ahead for as long as it stayed up."""
    sim = paired(2)
    sim._call(0, 1)  # one connection
    sim.run()
    keeper = sim.copies[1].keeper
    real, count = keeper.keep, itertools.count()
    keeper.keep = lambda e: next(count) > 0 and real(e)
    for _ in range(5):
        sim.write(0)
    sim.run()
    refused = sim.log_events(1, Refused)
    assert [r.reason for r in refused] == [logs.NOT_STORED] and sim.log_events(1, logs.Broken)
    assert sim.held(0) != sim.held(1) and not sim._links_of(1)  # closed, not left stalled
    sim.heal()
    assert sim.held(0) == sim.held(1)


def test_a_big_entry_that_cant_be_read_halfway_breaks_the_connection():
    e = big(3 * MIB)
    a = Copy(A, PC1).hold([e])
    ex = a.exchange(Copy(B, PC2))
    ex.start()
    real = a.keeper.read
    a.keeper.read = lambda i, n, at=0, size=None: None if at else real(i, n, at, size)
    out = ex.receive([wire.Have()])
    assert [type(x) for x in out.events] == [logs.Broken]
    assert ex.pump().send == []  # nothing more is said


def test_an_entry_sent_whole_that_isnt_one_is_refused():
    b = Copy(B, PC2)
    ex = b.exchange(Copy(A, PC1))
    ex.start()
    out = ex.receive([wire.Entry({"format": 1})])
    assert [type(e) for e in out.events] == [Refused] and out.events[0].reason.startswith(
        logs.MALFORMED
    )
    assert out.send == [wire.Have(got=len(b'{"format":1}')).to_wire()]


def test_an_exchange_not_started_says_nothing():
    a = Copy(A, PC1)
    a.write(1)
    ex = a.exchange(Copy(B, PC2))
    assert ex.pump().send == [] and ex.receive([wire.Have()]).send == []


# ---------- properties


def three_logs(seed):
    """Entries of three logs, each its own chain, from one seed."""
    rng = __import__("random").Random(seed)
    out = []
    for identity, computer in ((A, PC1), (B, PC2), (C, PC3)):
        out += chain(identity, rng.randint(0, 6), computer=computer)
    return out


@settings(deadline=None)
@given(st.integers(0, 10**6), st.randoms(use_true_random=False), st.floats(0, 0.5))
def test_any_delivery_order_duplication_or_drop_leaves_the_same_held_set(seed, rng, lost):
    """The held set is a function of the entries, never of their order: entries delivered in any
    order, some twice, some lost (a gap waits, and what was lost comes again), end the same."""
    entries = three_logs(seed)
    copy = Copy(log_id(9), computer_id(9))
    pending = list(entries)
    for _ in range(100):
        if not pending:
            break
        batch = pending + rng.sample(pending, k=len(pending) // 2)
        rng.shuffle(batch)
        for e in batch:
            if rng.random() < lost:
                continue
            if copy.log.check(e) == NEW:
                copy.hold([e])
        pending = [e for e in entries if copy.log.fingerprint_at(e.log, e.n) is None]
    assert held(copy) == {(e.log, e.n, e.fingerprint) for e in entries}


@settings(deadline=None)
@given(st.integers(0, 4), st.integers(1, 4), st.integers(0, 4), st.randoms(use_true_random=False))
def test_a_fork_is_always_caught_and_one_chain_kept(shared, mine, theirs, rng):
    """Two folders writing one log identity: a copy hearing both, in any order, keeps one chain and
    finds the fork, unless one chain is the other's start (no fork)."""
    common = chain(A, shared, computer=PC1)
    one = Copy(A, PC1).hold(common)
    one.write(mine, kind="trash")
    two = Copy(A, PC2).hold(common)
    two.write(theirs, kind="move", name="Den")
    middle = Copy(B, PC3)
    order = [one, two] if rng.random() < 0.5 else [two, one]
    for c in order:
        exchanged(c, middle)
    exchanged(one, two)
    forked = theirs > 0
    assert (A in middle.log.forks) == forked and (A in one.log.forks) == forked
    kept = held(middle)
    assert kept in (
        {(A, n, fp) for _, n, fp in one.log.held()},
        {(A, n, fp) for _, n, fp in two.log.held()},
    )


# ---------- two sessions piped in memory


def ready_sessions(clock_a, clock_b):
    ka, kb = keys.key_from_seed(b"\x0a" * 32), keys.key_from_seed(b"\x0b" * 32)
    members = session.Cluster(
        A, {PC1: keys.fingerprint(ka.public), PC2: keys.fingerprint(kb.public)}
    )
    caller = session.Session(
        session.Role.CALLER,
        session.Me(PC1, "Desktop", ka),
        members,
        clock_a,
        why=session.SYNC,
        other_key=kb.public,
    )
    listener = session.Session(
        session.Role.LISTENER, session.Me(PC2, "Laptop", kb), members, clock_b, nonce=bytes(32)
    )
    return caller, listener


def test_two_sessions_piped_in_memory_exchange_their_logs_a_big_entry_among_them():
    a, b = Copy(A, PC1), Copy(B, PC2, ms=NOW + 30_000)
    a.write(5)
    a.hold([big(2 * MIB, n=6, prev=a.log.fingerprint_at(A, 5))])
    b.write(3)
    sessions = ready_sessions(a.clock, b.clock)
    copies = (a, b)
    exchanges = [None, None]
    queue = []  # (to, bytes)

    def handle(side, step):
        if step.send:  # what the session said comes before what the log says after it
            queue.append((1 - side, step.bytes()))
        items = []
        for ev in step.events:
            if isinstance(ev, session.Ready):
                exchanges[side] = Exchange(
                    copies[side].log, copies[side].keeper, copies[side].clock, ev.computer
                )
                send(side, exchanges[side].start())
            elif isinstance(ev, session.LogReceived):
                items.append(ev.item)
        if items:
            send(side, exchanges[side].receive(items))

    def send(side, out):
        s = sessions[side]
        for m in out.send:
            handle(side, s.send_data(m.chunk) if isinstance(m, wire.Data) else s.send(m))
        if any(isinstance(e, logs.Broken) for e in out.events):  # as the engine closes on it
            handle(side, s.close(session.BROKEN))

    handle(1, sessions[1].start())
    handle(0, sessions[0].start())
    while queue:
        to, data = queue.pop(0)
        handle(to, sessions[to].receive(data))
    assert held(a) == held(b) and len(held(a)) == 9
    assert all(s.ready for s in sessions)
    assert b.keeper.entries[A, 6] == a.keeper.entries[A, 6]


# ---------- the simulation


def paired(n, seed=0, **kw):
    sim = Sim(n, seed=seed, **kw)
    sim.found(0)
    for j in range(1, n):
        sim.pair(0, j)
    return sim


def test_three_copies_with_the_middle_one_relaying():
    """Shapes: three copies with the middle one relaying (the first and the last never meet)."""
    sim = paired(3)
    sim.connect_all()
    sim.run()  # each holds the others' introductions
    for link in list(sim.links):
        sim._end(link)
    sim.write(0)
    sim.write(2)
    sim.write(0, big=2 * MIB)
    sim._call(0, 1)
    sim._call(1, 2)
    sim.run()
    assert sim.held(0) == sim.held(1) == sim.held(2) and len(sim.held(0)) == 3
    sim.write(2)  # while connected: relayed at once
    sim.run()
    assert sim.held(0) == sim.held(2) and len(sim.held(0)) == 4


def test_a_copy_offline_logs_as_ever_and_sends_once_back():
    """Shapes: a copy offline and back; sync off and paused (still logged, sent after)."""
    sim = paired(3, seed=4)
    sim.connect_all()
    sim.run()
    sim.cut(1)
    sim.write(1)
    sim.write(1, big=MIB)
    sim.write(0)
    sim.connect_all()
    sim.run()
    assert len(sim.held(1)) == 2 and len(sim.held(0)) == len(sim.held(2)) == 1
    sim.join(1)
    sim.heal()
    assert sim.held(0) == sim.held(1) == sim.held(2) and len(sim.held(0)) == 3


@pytest.mark.parametrize("seed", range(8))
def test_copies_on_a_faulty_network_all_hold_every_entry_once_healed(seed):
    """The simulation's own scenario per seed: entries written on every copy, big ones too, over
    a network that delays, reorders, duplicates entries and drops connections, copies cut off
    and joined; healed, every copy holds every entry, each chain whole, no fork."""
    sim = paired(4, seed=seed, drop=0.002, duplicate=0.2)
    rng = sim.rng
    written = 0
    for _ in range(30):
        roll = rng.random()
        i = rng.randrange(4)
        if roll < 0.4:
            sim.write(i, big=MIB if rng.random() < 0.1 else 0)
            written += 1
        elif roll < 0.5:
            sim.cut(i)
        elif roll < 0.6:
            sim.join(i)
        else:
            sim.connect_all()
        sim.run(until=sim.now + rng.randint(0, 50))
    sim.heal()
    assert all(sim.held(i) == sim.held(0) for i in range(4)) and len(sim.held(0)) == written
    assert not any(c.log.forks for c in sim.copies)
    for c in sim.copies:
        assert all(c.log.applied.get(k, 0) == ch.highest for k, ch in c.log.chains.items())


# ---------- speed


@pytest.mark.speed
def test_100_000_entries_are_exchanged_in_seconds():
    """100,000 entries exchanged over the wire's bytes between two copies, every one read,
    checked and kept: well under 30 seconds (about 5 here), generous for a busy machine."""
    a, b = Copy(A, PC1), Copy(B, PC2)
    prev, fps, keeper = NONE, [], a.keeper
    for n in range(1, 100_001):  # the sender's log as it would be loaded: bytes and fingerprints
        obj = {
            "format": 1,
            "log": A,
            "n": n,
            "prev": prev,
            "computer": PC1,
            "time": "2026-12-11T15:00:00.000Z",
            "seen": {A: n - 1},
            "kind": "tags",
            "description": "Year on 1 song",
            "changes": [
                {"path": f"Artist/Album/{n}.flac", "hash": "ab" * 32, "fields": {"year": 2019}}
            ],
        }
        data = logs.canonical(obj)
        prev = hashlib.sha256(data).hexdigest()
        keeper.entries[A, n] = data
        fps.append(prev)
    a.log.chains[A] = logs.Chain(A, fps=fps, stored=[[1, 100_000, NOW, NOW]])
    a.log.applied[A] = 100_000
    start = time.process_time()
    exchanged(a, b)
    took = time.process_time() - start
    assert b.log.highest(A) == 100_000 and b.log.fingerprint_at(A, 100_000) == prev
    assert took < 30, f"{took:.1f} s"
