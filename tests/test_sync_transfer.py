"""Moving files between copies (src/musikata_core/sync/transfer.py; A8.14, R20.15, R20.18,
R20.19): the waiting file's name and album order; a file offered at 59 and 61 seconds; the speed
limit's arithmetic; the messages in their shapes; two copies' exchanges over the wire's frames:
files of 0 bytes, 1 byte and many frames, a transfer broken at every frame and resumed, from an
offset past the file's end, after another file took its path, corrupt bytes, a sender's file
changing mid-send, two copies offering one hash, a hash held at another path, pause and resume
after a restart, room, pictures, the outside splice; the frames out with the log's; the edges on a
real disk (each kind of R2.2 spliced, a 4 GB sparse file); and the simulation fetching through the
transfer with breaks, crashes and restarts.

Why: a file is the one thing sync writes that a person can lose. Bytes placed unchecked, a waiting
file resumed from another file's bytes, or a limit that bursts after a pause would each do harm no
test of the parts alone shows; the owner's rule is every data pattern in fast tests, nothing placed
unchecked, nothing left behind (testing.md, "Shapes": `sync.transfer`)."""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import sys
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, root_json
from hypothesis import given
from hypothesis import strategies as st

from musikata_core import scanner
from musikata_core.sync import apply, merge, record, transfer, wire
from musikata_core.sync.transfer import (
    FILE,
    OUTSIDE,
    PICTURE,
    Ask,
    Bucket,
    Exchange,
    Fetched,
    Held,
    Ignored,
    Mismatch,
    Mux,
    NoRoom,
    Nothing,
    Part,
    Refused,
    Transfers,
    Unheld,
    Want,
)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
T0_MS = round(T0.timestamp() * 1000)
OLD = T0_MS - 10 * 60_000  # a file last changed ten minutes ago
A, B, C = "a" * 8 + "-0000-4000-8000-" + "a" * 12, "b" * 8 + "-0000-4000-8000-" + "b" * 12, "c"


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def body(n: int, seed: str = "x") -> bytes:
    block = hashlib.sha256(seed.encode()).digest()
    return (block * (n // 32 + 1))[:n]


def audio_of(data: bytes) -> tuple[int, int]:
    """Where a test file's audio is: between its first `<` and the `>` after it."""
    start = data.find(b"<")
    if start < 0:
        return 0, len(data)
    return start, data.index(b">", start) + 1


def audio_hash(data: bytes) -> str:
    """A test file's audio hash: its audio's SHA-256."""
    start, end = audio_of(data)
    return sha(data[start:end])


# ---------- the edges, in memory


class Files:
    """The receiver's waiting files in memory (`transfer.Files`); `own` the files at their places
    (the outside splice reads its audio), `fail` names what fails ("write")."""

    def __init__(self, own: dict[str, bytes] | None = None, *, size=10**12, free=10**12):
        self.waits: dict[tuple[bool, str], bytearray] = {}
        self.own = dict(own or {})
        self.blobs: dict[str, bytes] = {}
        self.size, self.free = size, free
        self.fail: set[str] = set()
        self.splices = 0
        self.bin: list[bytes] = []  # this copy's own trash: the files it moved there
        self.restored = 0

    def held(self, w):
        data = self.waits.get(w.key)
        return None if data is None else len(data)

    def write(self, w, at, chunk):
        data = self.waits.setdefault(w.key, bytearray())
        if len(data) < at or "write" in self.fail:
            return False
        before = len(data)
        data[at : at + len(chunk)] = chunk
        self.free -= len(data) - before
        return True

    def check(self, w):
        data = self.waits.get(w.key)
        return None if data is None else sha(bytes(data))

    def audio(self, w):
        data = self.waits.get(w.key)
        return None if data is None else audio_hash(bytes(data))

    def splice(self, w, start, end, size):
        own = self.own.get(w.path)
        if own is None:
            return False
        o_start, o_end = audio_of(own)
        if o_end - o_start != end - start:
            return False
        data = self.waits[w.key]
        self.waits[w.key] = bytearray(data[:start] + own[o_start:o_end] + data[start:])
        self.splices += 1
        return True

    def restore(self, w):
        for data in self.bin:
            if (audio_hash(data) == w.hash) if w.hash else (sha(data) == w.sha256):
                self.waits[w.key] = bytearray(data)
                self.restored += 1
                return True
        return False

    def drop(self, w):
        self.waits.pop(w.key, None)

    def done(self, w):
        if w.kind == PICTURE:
            self.blobs[w.sha256] = bytes(self.waits.pop(w.key))

    def listing(self):
        return sorted(self.waits)

    def space(self):
        return self.size, self.free

    def bytes_at(self, path):
        return bytes(self.waits[(False, path)])


class Source:
    """The sender's files in memory (`transfer.Source`): a path to its bytes and modification time
    (UTC ms); `corrupt` sends other bytes than the file holds; `pictures`, by hash."""

    def __init__(self, files: dict[str, tuple[bytes, int]] | None = None):
        self.files = dict(files or {})
        self.pictures: dict[str, bytes] = {}
        self.corrupt = False
        self.reads = 0
        self.on_read = None

    def put(self, path, data, mtime=OLD):
        self.files[path] = (data, mtime)

    def find(self, ask):
        if ask.kind == PICTURE:
            data = self.pictures.get(ask.sha256)
            return None if data is None else Held(ask.sha256, len(data), sha(data), data=data)
        if ask.hash:  # a song: by its audio
            paths = sorted(p for p, (d, _) in self.files.items() if audio_hash(d) == ask.hash)
        else:
            paths = sorted(p for p, (d, _) in self.files.items() if sha(d) == ask.sha256)
        paths.sort(key=lambda p: p != ask.path)
        if not paths:
            return None
        data, mtime = self.files[paths[0]]
        start, end = audio_of(data) if ask.kind == OUTSIDE else (0, len(data))
        return Held(paths[0], len(data), sha(data), mtime, start, end)

    def look(self, held):
        f = self.files.get(held.where)
        return None if f is None else (len(f[0]), f[1])

    def read(self, held, at, n):
        self.reads += 1
        if self.on_read is not None:
            self.on_read(self)
        f = self.files.get(held.where)
        if f is None:
            return None
        chunk = f[0][at : at + n]
        return bytes(255 - b for b in chunk) if self.corrupt else chunk


class Copy:
    """One copy: its clock, waiting files, files offered and transfers."""

    def __init__(self, name, clock, *, files=None, own=None, limit=None, part=7, span=21):
        self.name, self.clock = name, clock
        self.files = files if files is not None else Files(own)
        self.source = Source()
        self.bucket = Bucket(limit, clock.monotonic())
        self.t = Transfers(self.files, clock, self.bucket)
        self.part, self.span = part, span

    def restart(self):
        """Stopped and started again: its transfers made anew from its waiting files."""
        self.t = Transfers(self.files, self.clock, self.bucket, paused=self.t.paused)


class Net:
    """Two copies' exchanges joined through the wire's frames, in order; `cut` ends the
    connection before that many frames (counted both ways) are delivered."""

    def __init__(self, x: Copy, y: Copy, cut: int | None = None):
        self.copies = (x, y)
        self.ex = (
            Exchange(x.t, x.source, y.name, part=x.part, span=x.span),
            Exchange(y.t, y.source, x.name, part=y.part, span=y.span),
        )
        self.readers = (wire.Reader(), wire.Reader())
        self.queue: list[tuple[int, bytes]] = []
        self.frames = 0
        self.cut = cut
        self.events: tuple[list, list] = ([], [])
        self.sent: tuple[list, list] = ([], [])
        self.open = True

    def take(self, side, out):
        self.events[side].extend(out.events)
        for item in out.send:
            self.sent[side].append(item)
            frame = (
                wire.encode_data(item.chunk) if isinstance(item, wire.Data) else wire.encode(item)
            )
            self.queue.append((1 - side, frame))

    def pump(self):
        for side in (0, 1):
            if self.open:
                self.take(side, self.ex[side].pump())
        return self.run()

    def run(self, limit=100_000):
        for _ in range(limit):
            if not self.open or not self.queue:
                return self
            to, frame = self.queue.pop(0)
            if self.cut is not None and self.frames >= self.cut:
                self.end()
                return self
            self.frames += 1
            items = self.readers[to].feed(frame)
            assert not any(isinstance(i, wire.Broken) for i in items), items
            self.take(to, self.ex[to].receive(items))
        raise AssertionError("still exchanging")  # pragma: no cover

    def end(self):
        self.open = False
        self.queue.clear()
        for ex in self.ex:
            ex.end()

    def of(self, side, kind):
        return [e for e in self.events[side] if isinstance(e, kind)]


def want_file(path, data, kind=FILE, audio=None):
    return Want(kind, sha(data), path, len(data), audio)


def pair(**kw):
    clock = FakeClock(T0)
    return clock, Copy(A, clock, **kw), Copy(B, clock, **kw)


def fetch(x: Copy, y: Copy, wants, cut=None):
    """`x` wants `wants` of `y`: the events of `x`'s side once quiet."""
    x.t.want(wants)
    net = Net(x, y, cut).pump()
    return net


# ---------- names and order


@given(st.lists(st.text(st.characters(blacklist_characters="/\x00"), min_size=1), min_size=1))
def test_a_waiting_file_lies_beside_its_place_dotted_and_is_read_back(parts):
    path = "/".join(parts)
    waiting = transfer.waiting_path(path)
    folder, _, name = waiting.rpartition("/")
    assert folder == path.rpartition("/")[0]
    assert name.startswith(".") and name.endswith(scanner.WAITING)
    assert transfer.place_of(waiting) == path


@pytest.mark.parametrize(
    "name", ["x.flac", ".x.flac", "x.flac.musikata-sync", ".musikata-sync", "..musikata-sync"]
)
def test_a_name_that_isnt_a_waiting_files_has_no_place(name):
    for path in (name, f"A/B/{name}"):
        assert transfer.place_of(path) is None


@pytest.mark.parametrize(
    ("paths", "order"),
    [
        ([], []),
        (["A/1.flac"], ["A/1.flac"]),  # a folder of one song
        (["A/1.flac", "A/2.flac", "B/1.flac"], ["A/1.flac", "A/2.flac", "B/1.flac"]),
        # nested: a folder's own files stay together, its subfolder after, in the sender's order
        (
            ["A/0.flac", "A/B/x.flac", "A/y.flac", "root.m3u8", "Z/1.flac"],
            ["A/0.flac", "A/y.flac", "A/B/x.flac", "root.m3u8", "Z/1.flac"],
        ),
        # the sender's folder order, whatever it is, not the receiver's sort
        (["Zed/1.flac", "Abba/1.flac", "Zed/2.flac"], ["Zed/1.flac", "Zed/2.flac", "Abba/1.flac"]),
    ],
)
def test_albums_come_whole_in_the_senders_folder_order(paths, order):
    """Shapes: albums in the sender's order, a folder of one song, of none, nested."""
    assert transfer.album_order(paths) == order


def step(kind, path, f, now=None):
    return apply.Step(kind, path, (path, f.ident), file=f, now=now)


def test_the_batch_wants_its_places_and_outside_changes_album_by_album_and_its_pictures():
    cover, other = "c" * 64, "d" * 64
    f1 = merge.File("1" * 64, 10, "a" * 64)
    f2 = merge.File("2" * 64, 20, "b" * 64)
    f3 = merge.File("3" * 64, 30, None)
    mine = merge.File("4" * 64, 5, "e" * 64)
    tags_now = record.Row("B/t.flac", fields={"cover": cover, "title": "T"})
    steps = [
        step(apply.PLACE, "B/1.flac", f1),
        step(apply.OUTSIDE, "A/2.flac", f2),
        step(apply.PLACE, "B/cover.jpg", f3),
        step(apply.PLACE, "C/mine.flac", mine),  # this copy's own
        apply.Step(apply.TAGS, "B/t.flac", ("B/t.flac", "x"), now=tags_now),
        apply.Step(apply.TAGS, "B/u.flac", ("B/u.flac", "x"), now=record.Row("B/u.flac")),
        apply.Step(
            apply.TAGS,
            "B/v.flac",
            ("B/v.flac", "x"),
            now=record.Row("B/v.flac", fields={"cover": other}),
        ),  # fmt: skip
        apply.Step(apply.MOVE, "B/w.flac", ("B/w.flac", "x"), to="B/w2.flac"),
    ]
    wants = transfer.wants_of(steps, have={mine.sha256, other})
    assert wants == [
        Want(FILE, f1.sha256, "B/1.flac", 10, f1.hash),
        Want(FILE, f3.sha256, "B/cover.jpg", 30, None),
        Want(OUTSIDE, f2.sha256, "A/2.flac", 20, f2.hash),
        Want(PICTURE, cover),
    ]
    assert transfer.pictures_in({"cover": "C" * 64}) == set()  # not a hash as entries write them
    assert transfer.pictures_in({"cover": None, "title": "c" * 64}) == set()


# ---------- when a file is offered


@pytest.mark.parametrize(
    ("age_s", "watched_s", "offered"),
    [
        (59, 0, False),
        (61, 0, True),
        (60, 0, True),
        (-3600, 0, False),  # changed "in the future": a clock set back
        (-3600, 59, False),
        (-3600, 61, True),  # watched unchanged for a minute: offered all the same
        (59, 59.9, False),
    ],
)
def test_a_file_is_offered_once_it_has_stood_a_minute(age_s, watched_s, offered):
    """Shapes: a file last changed 59 and 61 seconds ago."""
    assert transfer.stood(T0_MS - age_s * 1000, T0_MS, watched_s) is offered


def test_a_file_last_changed_59_seconds_ago_is_asked_again_and_sent_at_61():
    clock, x, y = pair()
    data = body(40)
    y.source.put("A/1.flac", data, T0_MS - 59_000)
    net = fetch(x, y, [want_file("A/1.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.CHANGING]
    assert not net.of(0, Fetched)
    assert net.ex[0].deadline() == pytest.approx(clock.monotonic() + transfer.RETRY_S)
    clock.advance(seconds=2)
    net.pump()
    assert not net.of(0, Fetched)  # not yet asked again: its refusal holds a minute
    clock.advance(seconds=60)
    net.pump()
    assert net.of(0, Fetched) and x.files.bytes_at("A/1.flac") == data


def test_a_file_with_a_time_in_the_future_is_offered_once_watched_a_minute():
    clock, x, y = pair()
    data = body(10)
    y.source.put("A/1.flac", data, T0_MS + 3_600_000)
    net = fetch(x, y, [want_file("A/1.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.CHANGING]
    clock.advance(seconds=61)
    net.pump()
    assert net.of(0, Fetched)


# ---------- the speed limit


@pytest.mark.parametrize(
    ("mb", "rate"),
    [(None, None), (5, 5_000_000), (0.5, 500_000), (1e-9, 1), (100, 100_000_000)],
)
def test_the_speed_limit_is_off_or_megabytes_a_second(mb, rate):
    assert transfer.rate_of(mb) == rate


@pytest.mark.parametrize("bad", [0, -1, math.nan, math.inf, "5", True])
def test_a_speed_limit_that_isnt_a_number_above_0_is_refused(bad):
    with pytest.raises(ValueError):
        transfer.rate_of(bad)


MBs = 5_000_000


@pytest.mark.parametrize(
    ("rate", "moves", "wait"),
    [
        # Off: nothing ever waits
        (None, [("take", 0, 10**12)], 0.0),
        # 5 MB/s: a second's worth at start, then owed bytes wait their time
        (MBs, [("take", 0, MBs)], 0.0),
        (MBs, [("take", 0, MBs + MBs // 2)], 0.5),
        (MBs, [("take", 0, 2 * MBs), ("at", 1.0, 0)], 0.0),
        (MBs, [("take", 0, 3 * MBs), ("at", 1.0, 0)], 1.0),
        # after a pause of an hour: a second's worth, never an hour's
        (MBs, [("take", 0, MBs), ("at", 3600.0, 0), ("take", 3600.0, 2 * MBs)], 1.0),
        # the clock jumping ahead a day: the same
        (MBs, [("at", 86_400.0, 0), ("take", 86_400.0, 3 * MBs)], 2.0),
        # the clock going back: nothing added, and nothing added twice once it catches up
        (MBs, [("take", 10.0, 2 * MBs), ("at", 5.0, 0), ("at", 10.0, 0)], 1.0),
        # a limit below a frame: a whole frame goes while it holds any, and is owed
        (10, [("take", 0, 5)], 0.0),
        (10, [("take", 0, 5), ("take", 0, transfer.PART)], (transfer.PART - 5) / 10),
    ],
)
def test_the_bucket_arithmetic(rate, moves, wait):
    """Shapes: the speed limit off, at 5 MB/s, after a pause, the clock jumping."""
    b = Bucket(rate, 0.0)
    now = 0.0
    for move, at, n in moves:
        now = at
        if move == "take":
            b.take(n, at)
        else:
            b.wait(at)
    assert b.wait(now) == pytest.approx(wait)


def test_a_limit_changed_keeps_what_it_holds_within_the_new_capacity():
    b = Bucket(10 * MBs, 0.0)
    b.set(MBs, 0.0)
    assert b.tokens == MBs
    b.take(2 * MBs, 0.0)
    b.set(None, 0.0)
    assert b.wait(0.0) == 0.0
    b.set(MBs, 0.0)
    assert b.wait(0.0) == 0.0 and b.tokens == MBs  # turned on again: full, nothing owed


# ---------- the messages


def test_each_message_reads_back_as_written():
    h = "ab" * 32
    for m in (
        Ask(h, FILE, 0, 10, "A/1.flac"),
        Ask(h, PICTURE, 5, 5),
        Ask("", FILE, 0, 10, "A/1.flac", "cd" * 32),  # a song by its audio alone
        Ask(h, OUTSIDE, 0, 10, "A/1.flac", "cd" * 32),
        Part(h, FILE, 0, 10, 4, whole=h),
        Part(h, OUTSIDE, 3, 100, 2, 4, 96, "ef" * 32, "cd" * 32),
        Part("", FILE, 0, 10, 4, whole="ef" * 32, hash="cd" * 32),
        Part(h, PICTURE, 0, 0, 0, whole=h),
        Nothing(h, OUTSIDE, transfer.CHANGED),
        Nothing("", FILE, transfer.MISSING, "cd" * 32),
    ):
        frame = wire.encode(m.to_wire())
        (got,) = [i for i in wire.Reader().feed(frame) if isinstance(i, dict)]
        assert transfer.parse(got) == m


def test_offsets_and_sizes_past_4_gb_read_exactly():
    """Shapes: a file of 4 GB (offsets past 32 bits)."""
    h = "ab" * 32
    big = 4 * 1024**3 + 5
    p = Part(h, FILE, big - 3, big, 3, whole=h)
    assert transfer.parse(p.to_wire()) == p
    assert transfer.parse(Ask(h, FILE, big - 3, big).to_wire()).upto == big


H = "ab" * 32


@pytest.mark.parametrize(
    "m",
    [
        {"type": "nope"},
        {"type": "ask", "kind": "file", "at": 0, "upto": 1},  # no hash
        {"type": "ask", "sha256": "", "kind": "file", "at": 0, "upto": 1},
        {"type": "ask", "hash": H, "kind": "picture", "at": 0, "upto": 1},  # a picture's: whole
        {"type": "ask", "sha256": H, "hash": "x", "kind": "file", "at": 0, "upto": 1},
        {"type": "part", "sha256": H, "kind": "file", "at": 0, "size": 3, "data": 1},  # no whole
        {"type": "ask", "sha256": H.upper(), "kind": "file", "at": 0, "upto": 1},
        {"type": "ask", "sha256": H[:-2], "kind": "file", "at": 0, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "FILE", "at": 0, "upto": 1},
        {"type": "ask", "sha256": H, "kind": None, "at": 0, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": "0", "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": -1, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": 1.0, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": True, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": 2, "upto": 1},
        {"type": "ask", "sha256": H, "kind": "file", "at": 0},
        {"type": "ask", "sha256": H, "kind": "file", "at": 0, "upto": 1, "path": 3},
        {"type": "ask", "sha256": H, "kind": "file", "at": 0, "upto": 1, "path": "x" * 4097},
        {"type": "part", "sha256": H, "whole": H, "kind": "file", "at": 0, "size": 3, "data": 4},
        {"type": "part", "sha256": H, "whole": H, "kind": "file", "at": 2, "size": 3, "data": 2},
        {"type": "part", "sha256": H, "whole": H, "kind": "file", "at": 0, "size": 3},
        {"type": "part", "sha256": H, "whole": H, "kind": "outside", "at": 0, "size": 9, "data": 1},
        {
            "type": "part",
            "sha256": H,
            "kind": "outside",
            "at": 0,
            "size": 9,
            "data": 1,
            "start": 5,
            "end": 4,
        },  # fmt: skip
        {
            "type": "part",
            "sha256": H,
            "kind": "outside",
            "at": 0,
            "size": 9,
            "data": 1,
            "start": 1,
            "end": 10,
        },  # fmt: skip
        {
            "type": "part",
            "sha256": H,
            "kind": "outside",
            "at": 0,
            "size": 9,
            "data": 3,
            "start": 1,
            "end": 8,
        },  # past the 2 bytes outside the audio  # fmt: skip
        {"type": "none", "sha256": H, "kind": "file"},
        {"type": "none", "sha256": H, "kind": "file", "why": "MISSING"},
        {"type": "none", "sha256": H, "kind": "file", "why": 1},
    ],
)
def test_a_message_not_of_its_shape_is_refused(m):
    """Shapes: fields missing, of another type, out of range, in another case."""
    with pytest.raises(wire.MessageError):
        transfer.parse(m)


def test_fields_a_message_doesnt_know_are_ignored():
    m = Ask(H, FILE, 0, 4).to_wire() | {"newer": [1, 2], "path": ""}
    assert transfer.parse(m) == Ask(H, FILE, 0, 4)


# ---------- two copies


@pytest.mark.parametrize("n", [0, 1, 6, 7, 8, 20, 21, 22, 64, 200])
def test_files_of_0_1_and_many_bytes_move_whole_and_checked(n):
    """Shapes: files of 0 bytes, 1 byte, a part's edges and several asks."""
    clock, x, y = pair()
    data = body(n)
    y.source.put("A/x.bin", data)
    w = want_file("A/x.bin", data)
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)]
    assert x.files.bytes_at("A/x.bin") == data
    assert x.t.ready("A/x.bin", w.sha256) and not x.t.ready("A/x.bin", "0" * 64)
    assert not x.t.ready("A/other", w.sha256)
    assert x.t.left() == (0, 0)
    parts = [i for i in net.sent[1] if isinstance(i, dict) and i["type"] == "part"]
    assert sum(p["data"] for p in parts) == n  # each byte sent once
    assert all(p["data"] <= y.part for p in parts)
    assert net.ex[0].deadline() is None and net.ex[1].deadline() is None


TAGGED_V1 = b"tags one " + b"<" + body(50, "the audio") + b">" + b" end"
TAGGED_V2 = b"tags two, longer " + TAGGED_V1[9:-4] + b" end, edited"


def song_want(path, logged=TAGGED_V1, kind=FILE):
    """A song as the library names it: by the whole hash it was logged with (gone once a tag was
    written) and its audio hash."""
    return Want(kind, sha(logged), path, len(logged), audio_hash(logged))


def test_a_song_edited_since_it_was_logged_is_fetched_by_its_audio_and_its_declared_hash():
    """Decision 1 (Dec 12): no copy holds the whole hash a song was logged with once a tag was
    written; it is asked by its audio hash, the sender declares the whole hash of what it sends,
    and the receiver checks the bytes against that and their audio against the song's."""
    clock, x, y = pair()
    assert sha(TAGGED_V2) != sha(TAGGED_V1) and audio_hash(TAGGED_V2) == audio_hash(TAGGED_V1)
    y.source.put("Elsewhere/renamed.flac", TAGGED_V2)
    w = song_want("A/x.flac")
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.flac") == TAGGED_V2
    parts = [i for i in net.sent[1] if isinstance(i, dict) and i["type"] == "part"]
    assert {p["whole"] for p in parts} == {sha(TAGGED_V2)}
    asks = [i for i in net.sent[0] if isinstance(i, dict) and i["type"] == "ask"]
    assert {a["hash"] for a in asks} == {w.hash}
    assert x.t.ready("A/x.flac", w.sha256)


def test_a_song_whose_whole_hash_isnt_known_is_asked_by_its_audio_alone():
    clock, x, y = pair()
    y.source.put("A/x.flac", TAGGED_V2)
    w = Want(FILE, "", "A/x.flac", len(TAGGED_V1), audio_hash(TAGGED_V1))
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.flac") == TAGGED_V2
    assert x.t.ready("A/x.flac", "")


def test_a_songs_bytes_not_their_declared_hash_or_not_its_audio_are_never_placed():
    clock, x, y = pair()
    y.source.put("A/x.flac", TAGGED_V2)
    y.source.corrupt = True
    w = song_want("A/x.flac")
    net = fetch(x, y, [w])
    assert net.of(0, Mismatch) == [Mismatch(w, B)] and not x.t.ready("A/x.flac", w.sha256)
    # a sender that finds a file of the audio asked but sends another song's, hash and all
    clock, x, y = pair()
    other = b"tags <" + body(50, "another song") + b"> end"
    y.source.put("A/x.flac", other)
    y.source.find = lambda ask: Held("A/x.flac", len(other), sha(other), OLD, 0, len(other))
    net = fetch(x, y, [w])
    assert net.of(0, Mismatch) == [Mismatch(w, B)] and x.files.held(w) is None


def test_a_song_broken_off_and_resumed_from_a_copy_with_other_tags_starts_over():
    """The bytes held are another file's than the next copy declares: they go, and its file comes
    whole."""
    clock = FakeClock(T0)
    x, y, z = Copy(A, clock), Copy(B, clock), Copy(C, clock)
    y.source.put("A/x.flac", TAGGED_V1)
    z.source.put("A/x.flac", TAGGED_V2)
    w = song_want("A/x.flac")
    x.t.want([w])
    Net(x, y, cut=4).pump()
    assert 0 < (x.files.held(w) or 0) < len(TAGGED_V1)
    net = Net(x, z).pump()
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.flac") == TAGGED_V2
    # after a restart nothing says whose bytes are held: they resume, and the declared hash
    # catches them once whole
    clock = FakeClock(T0)
    x, y, z = Copy(A, clock), Copy(B, clock), Copy(C, clock)
    y.source.put("A/x.flac", TAGGED_V1)
    z.source.put("A/x.flac", TAGGED_V2)
    x.t.want([w])
    Net(x, y, cut=4).pump()
    x.restart()
    x.t.want([w])
    net = Net(x, z).pump()
    clock.advance(seconds=61)
    net.pump()
    assert x.files.bytes_at("A/x.flac") == TAGGED_V2 and x.t.ready("A/x.flac", w.sha256)


def test_a_song_resumed_whole_after_a_restart_is_checked_against_what_the_sender_declares():
    clock, x, y = pair()
    y.source.put("A/x.flac", TAGGED_V2)
    w = song_want("A/x.flac")
    x.files.waits[w.key] = bytearray(TAGGED_V2)
    assert x.t.want([w]) == []  # its whole hash isn't known here: the sender says it
    net = Net(x, y).pump()
    assert net.of(0, Fetched) == [Fetched(w)]
    assert not [i for i in net.sent[1] if isinstance(i, wire.Data)]


def test_a_songs_part_from_the_start_of_another_file_begins_it_again_from_there():
    clock, x, y = pair()
    w = song_want("A/x.flac")
    ex = claimed(x, y, w)
    v1 = Part(w.sha256, FILE, 0, len(TAGGED_V1), 3, whole=sha(TAGGED_V1), hash=w.hash)
    ex.receive([v1.to_wire(), wire.Data(TAGGED_V1[:3])])
    v2 = Part(w.sha256, FILE, 0, len(TAGGED_V2), 3, whole=sha(TAGGED_V2), hash=w.hash)
    ex.receive([v2.to_wire(), wire.Data(TAGGED_V2[:3])])
    assert x.files.bytes_at("A/x.flac") == TAGGED_V2[:3]
    assert x.t.fetches[w.key].declared == sha(TAGGED_V2)


def test_a_song_back_from_the_trash_is_restored_from_this_copys_own_trash_first():
    """Decision 2 (Dec 12): a song an edit made apart brings back from a trash every copy applied
    is taken from this copy's own trash first, by its hash (a song's by its audio: the winning
    fields are written as it is placed), nothing asked of any copy."""
    clock, x, y = pair()
    x.files.bin.append(TAGGED_V2)  # its tags then: not the whole hash the song was logged with
    w = song_want("A/x.flac")
    assert x.t.want([w]) == [Fetched(w)] and x.t.ready("A/x.flac", w.sha256)
    assert x.files.bytes_at("A/x.flac") == TAGGED_V2 and x.files.restored == 1
    net = Net(x, y).pump()
    assert not [i for i in net.sent[0] if isinstance(i, dict) and i["type"] == "ask"]
    cover = body(9, "cover")
    x.files.bin.append(cover)
    wc = want_file("A/cover.jpg", cover)
    assert x.t.want([w, wc]) == [Fetched(wc)]  # a file that isn't a song: by its whole hash


def test_a_trash_holding_other_bytes_restores_nothing_and_the_file_is_fetched():
    clock, x, y = pair()
    other = b"tags <" + body(50, "another song") + b"> end"
    x.files.bin.append(other)
    x.files.restore = lambda w: x.files.write(w, 0, other)  # a trash's file not the song's
    w = song_want("A/x.flac")
    assert x.t.want([w]) == [] and x.files.held(w) is None
    y.source.put("A/x.flac", TAGGED_V2)
    assert Net(x, y).pump().of(0, Fetched) == [Fetched(w)]


def test_a_file_no_copy_and_no_trash_holds_is_unheld_once_every_member_said_so():
    """Decision 2: no copy's folder or trash holds it (every member said missing): Unheld, which
    sets the song aside as Couldn't apply; said each time every member has said so since it was
    last asked anew."""
    clock = FakeClock(T0)
    x, y, z = Copy(A, clock), Copy(B, clock), Copy(C, clock)
    x.t.members = frozenset({B, C})
    w = song_want("A/x.flac")
    x.t.want([w])
    n1 = Net(x, y).pump()
    assert [e.why for e in n1.of(0, Refused)] == [transfer.MISSING] and not n1.of(0, Unheld)
    n2 = Net(x, z).pump()
    assert n2.of(0, Unheld) == [Unheld(w)]
    n2.end()
    assert Net(x, z).pump().of(0, Unheld) == [Unheld(w)]  # z asked anew, and said so again
    x.t.changed()  # every copy may hold it now: asked anew of each
    assert not Net(x, y).pump().of(0, Unheld)  # z not asked again yet


def test_a_copy_with_no_members_known_never_says_unheld():
    clock, x, y = pair()
    assert not fetch(x, y, [song_want("A/x.flac")]).of(0, Unheld)


def test_a_file_that_isnt_a_song_is_asked_and_checked_by_its_whole_hash_alone():
    clock, x, y = pair()
    data = body(30, "cover")
    y.source.put("A/cover.jpg", data)
    y.source.find = lambda ask: Held("A/cover.jpg", 30, sha(b"other"), OLD, 0, 30)
    net = fetch(x, y, [want_file("A/cover.jpg", data)])
    assert net.of(0, Mismatch) and not net.of(0, Fetched)  # a declared hash not its own


def test_a_file_asked_of_a_copy_holding_its_whole_hash_at_another_path():
    clock, x, y = pair()
    data = body(30)
    y.source.put("Elsewhere/renamed.flac", data)
    net = fetch(x, y, [want_file("A/x.flac", data)])
    assert net.of(0, Fetched) and x.files.bytes_at("A/x.flac") == data


def test_the_path_asked_is_served_first_of_several_holding_the_hash():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)
    y.source.put("0/first.flac", data)
    y.source.put("A/x.flac", data, mtime=T0_MS)  # changed just now: it isn't another's
    net = fetch(x, y, [want_file("A/x.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.CHANGING]


def total_frames(size, part=7):
    clock, x, y = pair(part=part)
    data = body(size)
    y.source.put("A/x.flac", data)
    return fetch(x, y, [want_file("A/x.flac", data)]).frames


@pytest.mark.parametrize("restart", [False, True])
def test_a_transfer_broken_at_every_frame_resumes_from_its_waiting_file(restart):
    """Shapes: a transfer broken at every frame and resumed; with a restart of the receiver too
    (a crash: its transfers made anew from the waiting files)."""
    size = 45
    data = body(size)
    w = want_file("A/x.flac", data)
    frames = total_frames(size)
    for cut in range(frames + 1):
        clock, x, y = pair()
        y.source.put("A/x.flac", data)
        net = fetch(x, y, [w], cut=cut)
        held = x.files.held(w) or 0
        assert data.startswith(x.files.bytes_at("A/x.flac") if held else b"")
        if restart:
            x.restart()
            x.t.want([w])
        net = Net(x, y).pump()
        assert x.files.bytes_at("A/x.flac") == data, cut
        assert x.t.ready("A/x.flac", w.sha256), cut
        sent = sum(len(i.chunk) for i in net.sent[1] if isinstance(i, wire.Data))
        assert sent == size - held or held == size, cut  # only what wasn't held came again


def test_a_waiting_file_past_the_files_end_starts_over():
    clock, x, y = pair()
    data = body(30)
    w = want_file("A/x.flac", data)
    x.files.waits[w.key] = bytearray(body(31, "other"))
    x.t.want([w])
    assert w.key not in x.files.waits  # removed: from the start
    net = Net(x, y)
    y.source.put("A/x.flac", data)
    net.pump()
    assert x.files.bytes_at("A/x.flac") == data


def test_a_waiting_file_already_whole_is_checked_at_once_and_one_not_its_hash_starts_over():
    clock, x, y = pair()
    data = body(30)
    w = want_file("A/x.flac", data)
    x.files.waits[w.key] = bytearray(data)
    assert x.t.want([w]) == [Fetched(w)] and x.t.ready("A/x.flac", w.sha256)
    x2 = Copy(A, clock)
    x2.files.waits[w.key] = bytearray(body(30, "other"))
    assert x2.t.want([w]) == [] and w.key not in x2.files.waits


def test_a_waiting_file_resumed_after_another_file_took_its_path_never_places_that_one():
    """Shapes: resumed after another file took its path: the wants change while it comes (the
    path now wants other bytes), and after a restart its bytes, another file's, start over once
    they don't check."""
    clock, x, y = pair()
    old, new = body(40, "old"), body(40, "new")
    y.source.put("A/x.flac", old)
    w_old = want_file("A/x.flac", old)
    net = fetch(x, y, [w_old], cut=4)
    assert 0 < x.files.held(w_old) < 40
    w_new = want_file("A/x.flac", new)
    x.t.want([w_new])  # the path's bytes now wanted are another file's: the old ones are moot
    assert x.files.held(w_new) is None
    y.source.files.clear()
    y.source.put("A/x.flac", new)
    net = Net(x, y).pump()
    assert x.files.bytes_at("A/x.flac") == new and net.of(0, Fetched) == [Fetched(w_new)]
    # after a restart nothing says what the waiting bytes were: they resume, fail the hash
    # check once whole, are removed, never placed, and come again whole
    clock, x, y = pair()
    y.source.put("A/x.flac", old)
    fetch(x, y, [w_old], cut=4)
    x.restart()
    x.t.want([w_new])
    y.source.files.clear()
    y.source.put("A/x.flac", new)
    net = Net(x, y).pump()
    assert [type(e) for e in net.of(0, Mismatch)] == [Mismatch]
    assert not x.t.ready("A/x.flac", w_new.sha256)
    clock.advance(seconds=61)
    net.pump()
    assert x.files.bytes_at("A/x.flac") == new and x.t.ready("A/x.flac", w_new.sha256)


def test_corrupt_bytes_are_never_placed_and_are_asked_again_of_another_copy_first():
    """Shapes: the whole hash wrong (asked again)."""
    clock = FakeClock(T0)
    x, bad, good = Copy(A, clock), Copy(B, clock), Copy(C, clock)
    data = body(30)
    bad.source.put("A/x.flac", data)
    bad.source.corrupt = True
    good.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    x.t.want([w])
    n1 = Net(x, bad).pump()
    assert n1.of(0, Mismatch) == [Mismatch(w, B)]
    assert x.files.held(w) is None and not x.t.ready("A/x.flac", w.sha256)
    n1.pump()  # not asked again of the copy that sent bytes that didn't check, for now
    assert len(n1.of(0, Mismatch)) == 1
    n2 = Net(x, good).pump()
    assert n2.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.flac") == data


def test_a_file_changing_on_the_sender_while_sent_fails_and_is_asked_again():
    """Shapes: a file changed on the sender while sent."""
    clock, x, y = pair()
    data = body(60)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)

    def touch(source):
        if source.reads == 2:  # changed mid-send: its time moves
            source.files["A/x.flac"] = (data, T0_MS - 1000)

    y.source.on_read = touch
    net = fetch(x, y, [w])
    assert [e.why for e in net.of(0, Refused)] == [transfer.CHANGED]
    assert x.files.held(w) is None  # the bytes of a file that has changed since: removed
    clock.advance(seconds=61)
    y.source.on_read = None
    net.pump()
    assert net.of(0, Fetched) and x.files.bytes_at("A/x.flac") == data


def test_a_file_changed_between_asks_drops_what_came_of_it():
    clock, x, y = pair()
    data = body(60)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    fetch(x, y, [w], cut=4)
    assert x.files.held(w)
    y.source.put("A/x.flac", data, T0_MS)  # touched since: it changed in the last minute
    net = Net(x, y).pump()
    assert [e.why for e in net.of(0, Refused)] == [transfer.CHANGING]
    assert x.files.held(w) is None


def test_two_copies_offering_one_hash_fetch_two_files_at_once_and_resume_from_either():
    """Shapes: two copies offering the same hash: each connection fetches its own file, and a
    file broken off one copy goes on from the other, the bytes being the hash's."""
    clock = FakeClock(T0)
    x, y, z = Copy(A, clock), Copy(B, clock), Copy(C, clock)
    one, two = body(40, "one"), body(40, "two")
    for c in (y, z):
        c.source.put("A/1.flac", one)
        c.source.put("A/2.flac", two)
    w1, w2 = want_file("A/1.flac", one), want_file("A/2.flac", two)
    x.t.want([w1, w2])
    ny, nz = Net(x, y, cut=5), Net(x, z)
    for side in (0, 1):
        ny.take(side, ny.ex[side].pump())
        nz.take(side, nz.ex[side].pump())
    assert ny.ex[0].fetch.want == w1 and nz.ex[0].fetch.want == w2
    ny.run()  # broken off
    assert 0 < (x.files.held(w1) or 0) < 40
    nz.run()
    nz.pump()  # the second connection goes on with the first file
    assert x.files.bytes_at("A/1.flac") == one and x.files.bytes_at("A/2.flac") == two
    assert {e.want for e in nz.of(0, Fetched)} == {w1, w2}


def test_a_copy_holding_no_file_of_the_hash_is_asked_again_once_its_log_or_the_wants_change():
    clock, x, y = pair()
    data = body(20)
    w = want_file("A/x.flac", data)
    net = fetch(x, y, [w])
    assert [e.why for e in net.of(0, Refused)] == [transfer.MISSING]
    assert net.ex[0].deadline() is None  # no time asks it again
    y.source.put("A/x.flac", data)
    clock.advance(seconds=600)
    net.pump()
    assert not net.of(0, Fetched)
    x.t.changed()
    net.pump()
    assert net.of(0, Fetched)


def test_a_new_connection_asks_a_copy_that_held_none_again():
    clock, x, y = pair()
    data = body(20)
    w = want_file("A/x.flac", data)
    fetch(x, y, [w]).end()
    y.source.put("A/x.flac", data)
    assert Net(x, y).pump().of(0, Fetched)


def test_pause_mid_file_keeps_the_waiting_file_and_resume_after_a_restart_finishes():
    """Shapes: Pause mid-file and Resume after a restart."""
    clock, x, y = pair()
    data = body(100)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    x.t.want([w])
    net = Net(x, y)
    for side in (0, 1):
        net.take(side, net.ex[side].pump())
    for _ in range(3):  # a few frames in
        to, frame = net.queue.pop(0)
        net.take(to, net.ex[to].receive(net.readers[to].feed(frame)))
    x.t.pause()
    assert net.ex[0].deadline() is None
    net.run()  # the parts on their way are written as they come; nothing more is asked
    held = x.files.held(w)
    assert 0 < held < 100 and not net.of(0, Fetched)
    net.pump()
    assert x.files.held(w) == held
    x.restart()  # a pause lasts across a restart
    assert x.t.paused
    x.t.want([w])
    net = Net(x, y).pump()
    assert x.files.held(w) == held and not net.of(0, Fetched)
    x.t.resume()
    net.pump()
    assert net.of(0, Fetched) and x.files.bytes_at("A/x.flac") == data
    sent = sum(len(i.chunk) for i in net.sent[1] if isinstance(i, wire.Data))
    assert sent == 100 - held


def test_a_paused_sender_answers_paused_and_is_asked_again_after_a_minute():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)
    y.t.pause()
    net = fetch(x, y, [want_file("A/x.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.PAUSED]
    y.t.resume()
    clock.advance(seconds=61)
    net.pump()
    assert net.of(0, Fetched)


def test_a_sender_paused_with_asks_held_answers_them_paused():
    clock, x, y = pair(limit=10)
    data = body(30)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    x.t.bucket = Bucket(None, 0.0)  # the asker is unlimited, the sender is held by its limit
    y.bucket.take(10**6, clock.monotonic())
    net = fetch(x, y, [w])
    assert net.ex[1].deadline() is not None
    y.t.pause()
    assert net.ex[1].deadline() == clock.monotonic()
    net.pump()
    assert transfer.PAUSED in [e.why for e in net.of(0, Refused)]


def test_room_short_asks_nothing_says_what_more_is_needed_and_carries_on_once_there_is():
    """Shapes (`sync.room`): a file exactly the room left, and a byte more; room freed while
    stopped."""
    clock = FakeClock(T0)
    gb = 1_000_000_000
    data = body(30)
    for free, short in ((5 * gb + 30, 0), (5 * gb + 29, 1)):
        x, y = Copy(A, clock, files=Files(size=2000 * gb, free=free)), Copy(B, clock)
        y.source.put("A/x.flac", data)
        w = want_file("A/x.flac", data)
        net = fetch(x, y, [w])
        if not short:
            assert net.of(0, Fetched)
            continue
        assert net.of(0, NoRoom) == [NoRoom(1)] and not net.of(0, Fetched)
        assert net.ex[0].deadline() == pytest.approx(clock.monotonic() + transfer.ROOM_S)
        x.files.free += 10
        net.pump()
        assert not net.of(0, Fetched)  # looked at again only after a minute
        clock.advance(seconds=61)
        net.pump()
        assert net.of(0, Fetched)


def test_room_short_counts_every_file_left():
    clock = FakeClock(T0)
    gb = 1_000_000_000
    x, y = Copy(A, clock, files=Files(size=2000 * gb, free=5 * gb + 50)), Copy(B, clock)
    ws = [want_file(f"A/{i}.flac", body(40, str(i))) for i in range(3)]
    for i, w in enumerate(ws):
        y.source.put(w.path, body(40, str(i)))
    net = fetch(x, y, ws)
    assert [e.want for e in net.of(0, Fetched)] == [ws[0]]
    assert net.of(0, NoRoom) == [NoRoom(70)]  # 80 bytes left, 10 above the floor once 40 came
    assert x.t.left() == (2, 80)


def test_pictures_come_by_hash_from_blobs_or_a_file_checked_against_their_name():
    """Shapes: pictures by hash, from a file and from `blobs/`, checked against their name."""
    clock, x, y = pair()
    jpeg, png = body(50, "jpeg"), body(9, "png")
    y.source.pictures[sha(jpeg)] = jpeg
    y.source.pictures[sha(png)] = png
    wants = [Want(PICTURE, sha(jpeg)), Want(PICTURE, sha(png))]
    net = fetch(x, y, wants)
    assert [e.want for e in net.of(0, Fetched)] == wants
    assert x.files.blobs == {sha(jpeg): jpeg, sha(png): png} and not x.files.waits
    assert transfer.moot_blobs([sha(png)], x.files.blobs) == [sha(jpeg)]
    assert x.t.want([]) == [] and x.files.blobs  # a picture fetched stays in blobs/


def test_a_picture_resumed_past_its_end_starts_over():
    clock, x, y = pair()
    jpeg = body(20, "jpeg")
    y.source.pictures[sha(jpeg)] = jpeg
    w = Want(PICTURE, sha(jpeg))
    x.files.waits[w.key] = bytearray(body(25, "longer"))
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.blobs[sha(jpeg)] == jpeg


def test_a_picture_resumed_whole_is_checked_once_its_size_is_known():
    clock, x, y = pair()
    jpeg = body(20, "jpeg")
    y.source.pictures[sha(jpeg)] = jpeg
    w = Want(PICTURE, sha(jpeg))
    x.files.waits[w.key] = bytearray(jpeg)
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)]
    assert not [i for i in net.sent[1] if isinstance(i, wire.Data)]


SONG = b"ID3-tags-v1" + b"<" + body(40, "audio") + b">" + b"tail-v1"


def outside_pair(receiver_song=SONG, sender_song=None):
    sender_song = sender_song or b"ID3-tags-v2-longer" + SONG[11:-7] + b"tail-v2!"
    clock = FakeClock(T0)
    x = Copy(A, clock, own={"A/x.mp3": receiver_song})
    y = Copy(B, clock)
    y.source.put("A/x.mp3", sender_song)
    return clock, x, y, sender_song


def test_an_outside_change_sends_only_the_bytes_outside_the_audio():
    """Shapes: a change outside MusiKata's fields with the receiver's audio the same (only the
    parts outside the audio frames)."""
    clock, x, y, new = outside_pair()
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.mp3") == new
    start, end = audio_of(new)
    sent = sum(len(i.chunk) for i in net.sent[1] if isinstance(i, wire.Data))
    assert sent == start + len(new) - end < len(new)
    assert x.files.splices == 1


def test_an_outside_change_broken_at_every_frame_resumes_and_splices_once():
    clock, x, y, new = outside_pair()
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    frames = fetch(x, y, [w]).frames
    for cut in range(frames + 1):
        clock, x, y, new = outside_pair()
        fetch(x, y, [w], cut=cut)
        x.restart()
        x.t.want([w])
        Net(x, y).pump()
        assert x.files.bytes_at("A/x.mp3") == new, cut


def test_an_outside_change_over_other_audio_comes_whole():
    """Shapes: the receiver's audio different (the whole file)."""
    other = b"ID3" + b"<" + body(39, "other audio") + b">" + b"t"
    clock, x, y, new = outside_pair(receiver_song=other)
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    net = fetch(x, y, [w])
    assert net.of(0, Mismatch) == [Mismatch(w, B, whole=True)]
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.mp3") == new


def test_an_outside_change_whose_audio_differs_inside_comes_whole_once_it_doesnt_check():
    """The audio hash reads only the audio's ends: same length, other bytes inside fail the
    whole hash, and the whole file comes."""
    inside = SONG.replace(SONG[30:34], b"!!!!")
    clock, x, y, new = outside_pair(receiver_song=inside)
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    net = fetch(x, y, [w])
    assert [m.whole for m in net.of(0, Mismatch)] == [True]
    assert x.files.bytes_at("A/x.mp3") == new


def test_an_outside_change_without_the_receivers_file_comes_whole():
    clock, x, y, new = outside_pair()
    x.files.own.clear()
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    assert fetch(x, y, [w]).of(0, Fetched) == [Fetched(w)]


def test_an_outside_ask_resumed_past_what_lies_outside_the_audio_starts_over():
    clock, x, y, new = outside_pair()
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    x.files.waits[w.key] = bytearray(len(new) - 5)  # more than the outside bytes, less than whole
    net = fetch(x, y, [w])
    assert net.of(0, Fetched) == [Fetched(w)] and x.files.bytes_at("A/x.mp3") == new


def test_a_write_that_fails_starts_the_file_over():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    x.files.fail.add("write")
    net = fetch(x, y, [w])
    assert net.of(0, transfer.Unwritten) == [transfer.Unwritten(w)]
    assert not net.of(0, Fetched) and x.files.held(w) in (None, 0)
    x.files.fail.clear()
    net.pump()
    assert not net.of(0, Fetched)  # asked again after a minute, of any copy
    assert net.ex[0].deadline() == pytest.approx(clock.monotonic() + transfer.RETRY_S)
    clock.advance(seconds=61)
    net.pump()
    assert net.of(0, Fetched)


def test_a_file_that_goes_while_sent_is_missing():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)

    def gone(source):
        if source.reads == 2:
            source.files.clear()

    y.source.on_read = gone
    net = fetch(x, y, [want_file("A/x.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.MISSING]


def test_a_file_unreadable_while_its_time_holds_is_missing():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)
    y.source.read = lambda held, at, n: None
    net = fetch(x, y, [want_file("A/x.flac", data)])
    assert [e.why for e in net.of(0, Refused)] == [transfer.MISSING]


def test_a_sender_with_another_size_for_the_hash_is_not_believed():
    clock, x, y = pair()
    data = body(30)
    w = Want(FILE, sha(data), "A/x.flac", 29)  # the receiver's want says another size
    y.source.put("A/x.flac", data)
    net = fetch(x, y, [w])
    assert net.of(0, Mismatch) == [Mismatch(w, B)] and not net.of(0, Fetched)


def test_wants_changed_mid_file_pass_the_rest_of_its_parts_by():
    clock, x, y = pair()
    data, other = body(60), body(10, "other")
    y.source.put("A/x.flac", data)
    y.source.put("A/y.flac", other)
    w, w2 = want_file("A/x.flac", data), want_file("A/y.flac", other)
    x.t.want([w])
    net = Net(x, y)
    for side in (0, 1):
        net.take(side, net.ex[side].pump())
    for _ in range(4):
        to, frame = net.queue.pop(0)
        net.take(to, net.ex[to].receive(net.readers[to].feed(frame)))
    x.t.want([w2])  # moot: its waiting file removed, what still comes passed by
    assert x.files.held(w) is None
    net.run()
    net.pump()
    assert x.files.held(w) is None and x.files.bytes_at("A/y.flac") == other


def claimed(x, y, w):
    """`x` fetching `w` of `y` on an exchange, its first ask said (nothing answered yet)."""
    x.t.want([w])
    ex = Exchange(x.t, x.source, B, part=x.part, span=x.span)
    out = ex.pump()
    assert out.send and ex.fetch is not None
    return ex


def test_parts_not_the_next_bytes_or_of_another_layout_are_passed_by():
    clock, x, y, new = outside_pair()
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    ex = claimed(x, y, w)
    start, end = audio_of(new)
    first = Part(w.sha256, OUTSIDE, 0, len(new), 2, start, end, sha(new), w.hash)
    ex.receive([first.to_wire(), wire.Data(new[:2])])
    assert x.files.held(w) == 2
    other = replace(first, at=2, start=start + 1, end=end + 1)  # another layout
    later = replace(first, at=5)  # not the next bytes
    empty = replace(first, at=2, data=0)  # nothing, not at the end
    ex.receive([other.to_wire(), wire.Data(b"zz"), later.to_wire(), wire.Data(b"zz"),
                empty.to_wire()])  # fmt: skip
    assert x.files.held(w) == 2 and ex.fetch is not None


def test_a_part_may_come_in_several_data_frames():
    clock, x, y = pair()
    data = body(10)
    w = want_file("A/x.flac", data)
    ex = claimed(x, y, w)
    part = Part(w.sha256, FILE, 0, 10, 6, whole=w.sha256)
    out = ex.receive([part.to_wire(), wire.Data(data[:2]), wire.Data(data[2:6])])
    assert x.files.held(w) == 6 and not out.events
    rest = Part(w.sha256, FILE, 6, 10, 4, whole=w.sha256)
    out = ex.receive([rest.to_wire(), wire.Data(data[6:])])
    assert out.events == [Fetched(w)]


def test_data_for_a_fetch_given_up_meanwhile_is_passed_by():
    clock, x, y = pair()
    data = body(10)
    w = want_file("A/x.flac", data)
    ex = claimed(x, y, w)
    ex.receive([Part(w.sha256, FILE, 0, 10, 4, whole=w.sha256).to_wire()])
    x.t.want([])  # moot between the part and its data
    ex.receive([wire.Data(data[:4])])
    assert x.files.held(w) is None


def test_a_sender_that_cant_read_what_lies_before_the_audio_says_its_missing():
    clock, x, y, new = outside_pair()
    real = y.source.read
    y.source.read = lambda held, at, n: None if at == 0 else real(held, at, n)
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), audio_hash(new))
    net = fetch(x, y, [w])
    assert [e.why for e in net.of(0, Refused)] == [transfer.MISSING]


def test_what_a_copy_watches_of_the_files_it_offers_stays_small():
    clock, x, y = pair()
    for i in range(4100):
        x.t.stood(Held(f"A/{i}.flac", i, "", T0_MS))
    assert len(x.t._watched) <= 4096


def test_wants_given_twice_or_unchanged_keep_their_fetch():
    clock, x, y = pair()
    data = body(30)
    w = want_file("A/x.flac", data)
    x.t.want([w, w])
    f = x.t.fetches[w.key]
    x.t.want([w])
    assert x.t.fetches[w.key] is f


def test_at_start_waiting_files_no_want_wants_are_removed():
    """Shapes: a waiting file left by a crash (kept when wanted), one no transfer wants
    (removed)."""
    clock = FakeClock(T0)
    x = Copy(A, clock)
    data = body(30)
    w = want_file("A/x.flac", data)
    x.files.waits[w.key] = bytearray(data[:10])
    x.files.waits[(False, "B/gone.flac")] = bytearray(b"old")
    x.files.waits[(True, "e" * 64)] = bytearray(b"pic")
    x.t.want([w])
    assert x.t.sweep() == [(False, "B/gone.flac"), (True, "e" * 64)]
    assert list(x.files.waits) == [w.key] and x.t.fetches[w.key].at == 10


def test_messages_not_of_their_shape_are_passed_by_with_their_data():
    clock, x, y = pair()
    ex = Exchange(x.t, x.source, B)
    out = ex.receive(
        [{"type": "part", "sha256": "nope", "data": 2}, wire.Data(b"zz"), {"type": "nope"}]
    )
    assert [type(e) for e in out.events] == [Ignored, Ignored]


def test_asks_past_what_a_sender_holds_at_once_are_passed_by():
    clock, x, y = pair()
    data = body(30)
    y.source.put("A/x.flac", data)
    y.bucket = y.t.bucket = Bucket(1, clock.monotonic())
    y.bucket.take(10**6, clock.monotonic())
    ex = Exchange(y.t, y.source, A)
    asks = [Ask(sha(data), FILE, i, i + 1).to_wire() for i in range(transfer.MAX_ASKS + 1)]
    out = ex.receive(asks)
    assert [type(e) for e in out.events] == [Ignored] and not out.send


def test_an_exchange_ended_does_nothing_more():
    clock, x, y = pair()
    ex = Exchange(x.t, x.source, B)
    ex.end()
    assert ex.receive([Ask(H, FILE, 0, 1).to_wire()]).send == []
    assert ex.pump().send == [] and ex.deadline() is None


def test_a_part_and_a_span_have_their_bounds():
    clock, x, y = pair()
    for part, span in ((0, 1), (transfer.PART + 1, 2 * transfer.PART), (8, 7)):
        with pytest.raises(ValueError):
            Exchange(x.t, x.source, B, part=part, span=span)


# ---------- the speed limit across a connection


def test_one_limit_over_what_a_copy_sends_and_receives():
    """Shapes: one speed limit over sending and receiving: each copy's bucket counts what it
    asks to receive and what it sends, so over a long transfer neither passes its rate."""
    clock = FakeClock(T0)
    rate = 1000
    x = Copy(A, clock, limit=rate, part=100, span=200)
    y = Copy(B, clock, limit=rate, part=100, span=200)
    data = body(20_000)
    y.source.put("A/x.flac", data)
    w = want_file("A/x.flac", data)
    x.t.want([w])
    net = Net(x, y)
    seconds = 0
    while not net.of(0, Fetched):
        net.pump()
        clock.advance(seconds=1)
        seconds += 1
        assert seconds < 100
    assert x.files.bytes_at("A/x.flac") == data
    # 20,000 bytes at 1,000 a second, a second's worth to start: about 19 seconds, never less
    assert 18 <= seconds <= 22


def test_both_ways_at_once_share_one_copys_limit():
    clock = FakeClock(T0)
    rate = 1000
    x = Copy(A, clock, limit=rate, part=100, span=200)
    y = Copy(B, clock, part=100, span=200)
    to_x, to_y = body(10_000, "to x"), body(10_000, "to y")
    y.source.put("A/x.flac", to_x)
    x.source.put("A/y.flac", to_y)
    x.t.want([want_file("A/x.flac", to_x)])
    y.t.want([want_file("A/y.flac", to_y)])
    net = Net(x, y)
    seconds = 0
    while len(net.of(0, Fetched)) + len(net.of(1, Fetched)) < 2:
        net.pump()
        clock.advance(seconds=1)
        seconds += 1
        assert seconds < 100
    assert seconds >= 18  # 20,000 bytes through x's one bucket, sent and received


# ---------- the frames out


def test_the_transfers_parts_wait_while_the_log_owes_an_entrys_data():
    """The wire takes a file's data frames only after their own message, no other file named
    between (A8.6): a part waits behind a large entry's frames the log is still streaming."""
    clock = FakeClock(T0)
    mux = Mux(Bucket(None, 0.0), clock)
    entry = {"type": "entry", "log": "l", "n": 1, "data": 6}
    part = [Part(H, FILE, 0, 4, 4, whole=H).to_wire(), wire.Data(b"abcd")]
    assert mux.log([entry, wire.Data(b"abc")]) == [entry, wire.Data(b"abc")]
    assert mux.transfer(part) == []  # the entry still owes 3 bytes
    assert mux.transfer([Nothing(H, FILE, "missing").to_wire()]) == []
    assert mux.log([wire.Data(b"def")]) == [wire.Data(b"def"), *part,
                                             Nothing(H, FILE, "missing").to_wire()]  # fmt: skip
    assert mux.transfer(part) == part
    assert mux.deadline() is None


def test_the_logs_data_frames_go_as_the_bucket_lets_them_and_those_received_count():
    """Shapes: one speed limit over files, pictures and large entries together."""
    clock = FakeClock(T0)
    b = Bucket(transfer.PART, clock.monotonic())
    mux = Mux(b, clock)
    frame = wire.Data(b"x" * transfer.PART)
    entry = {"type": "entry", "data": 3 * transfer.PART}
    # a second's worth goes, and a frame more, owed; the rest waits its time
    assert mux.log([entry, frame, frame, frame]) == [entry, frame, frame]
    assert mux.deadline() == pytest.approx(clock.monotonic() + 1.0)
    clock.advance(seconds=1)
    assert mux.pump() == [frame]
    mux.received(b"y" * transfer.PART)  # a large entry's frame came: it counts too
    assert mux.log([entry, frame]) == [entry]
    assert mux.deadline() == pytest.approx(clock.monotonic() + 2.0)
    clock.advance(seconds=1)
    assert mux.pump() == []
    clock.advance(seconds=1)
    assert mux.pump() == [frame] and mux.deadline() is None


# ---------- the edges on a real disk


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "Music"
    (r / ".musikata" / "sync").mkdir(parents=True)
    root_json(r)
    return str(r)


def test_disk_files_write_nothing_where_the_music_folder_isnt(tmp_path):
    root = tmp_path / "mount"
    root.mkdir()
    files = transfer.DiskFiles(str(root))
    want = transfer.Want(transfer.FILE, "a" * 64, "A/x.flac", 3, "b" * 64)
    assert not files.write(want, 0, b"abc") and os.listdir(root) == []


@pytest.mark.realdisk
def test_disk_files_write_resume_check_and_drop_beside_the_place(root):
    files = transfer.DiskFiles(root)
    data = body(20)
    w = want_file("Album/1.flac", data)
    assert files.held(w) is None and files.check(w) is None
    assert files.write(w, 0, data[:7]) and files.held(w) == 7
    assert not files.write(w, 9, data[9:])  # past what it holds
    assert files.write(w, 7, data[7:]) and files.check(w) == sha(data)
    assert os.path.isfile(os.path.join(root, "Album", ".1.flac.musikata-sync"))
    t = Transfers(files, FakeClock(T0))
    t.want([w])
    step_ = apply.Step(apply.PLACE, "Album/1.flac", ("Album/1.flac", "x"),
                       file=merge.File(sha(data), 20))  # fmt: skip
    assert files.waiting(step_, t) == os.path.join(root, "Album", ".1.flac.musikata-sync")
    assert files.waiting(apply.Step(apply.TAGS, "Album/1.flac", ("Album/1.flac", "x")), t) is None
    files.done(w)  # a file's waits for the batch to place it
    files.drop(w)
    files.drop(w)
    assert files.held(w) is None
    t.want([])
    assert files.waiting(step_, t) is None
    size, free = files.space()
    assert size >= free > 0


@pytest.mark.realdisk
def test_disk_files_read_a_waiting_songs_audio_hash_as_its_places_kind(root):
    files = transfer.DiskFiles(root)
    song = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 2]) + b"ab" + body(40)
    w = Want(FILE, "", "A/x.mp3", len(song), "a" * 64)
    assert files.audio(w) is None  # no waiting file
    files.write(w, 0, song)
    path = files.path(w)
    with open(path + ".copy.mp3", "wb") as f:
        f.write(song)
    assert files.audio(w) == scanner.audio_hash(path + ".copy.mp3", "mp3")


@pytest.mark.realdisk
def test_disk_files_list_waiting_files_and_skip_the_roots_own_folder(root):
    files = transfer.DiskFiles(root)
    for path in ("A/.1.flac.musikata-sync", ".top.mp3.musikata-sync", "A/B/.x.musikata-sync",
                 "A/1.flac", "A/.hidden", ".musikata/.x.flac.musikata-sync"):  # fmt: skip
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(b"x")
    pic = Want(PICTURE, "e" * 64)
    assert files.write(pic, 0, b"pic")
    blobs = transfer.blobs_dir(root)
    with open(os.path.join(blobs, "nothex" + scanner.WAITING), "wb") as f:
        f.write(b"x")
    assert files.listing() == [
        (False, "A/1.flac"),
        (False, "A/B/x"),
        (False, "top.mp3"),
        (True, "e" * 64),
    ]


@pytest.mark.realdisk
def test_disk_files_keep_pictures_in_blobs_named_by_their_hash(root):
    files = transfer.DiskFiles(root)
    jpeg = body(30, "jpeg")
    w = Want(PICTURE, sha(jpeg))
    assert files.blobs() == []
    files.write(w, 0, jpeg)
    files.done(w)
    assert files.blobs() == [sha(jpeg)]
    with open(os.path.join(transfer.blobs_dir(root), sha(jpeg)), "rb") as f:
        assert f.read() == jpeg
    files.remove_blobs([sha(jpeg), "f" * 64])
    assert files.blobs() == []
    shutil.rmtree(transfer.blobs_dir(root))
    assert files.blobs() == [] and not files.write(Want(PICTURE, "1" * 64), 3, b"x")


@pytest.mark.realdisk
def test_disk_files_that_cant_be_written_or_read_say_so(root, monkeypatch):
    files = transfer.DiskFiles(root)
    w = want_file("A/1.flac", b"abc")
    os.makedirs(os.path.join(root, "A", ".1.flac.musikata-sync"))  # a folder in its place
    assert not files.write(w, 0, b"abc")
    assert files.check(w) is None


def put(root, path, data):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(data)
    return full


@pytest.mark.realdisk
def test_disk_source_finds_a_file_by_whole_hash_the_path_asked_first(root):
    data = body(30)
    for p in ("B/copy.pdf", "A/x.pdf"):
        put(root, p, data)
    rows = {p: record.Row(p, 30, None, sha(data)) for p in ("B/copy.pdf", "A/x.pdf")}
    rows["Z/gone.pdf"] = record.Row("Z/gone.pdf", 30, None, sha(data))
    src = transfer.DiskSource(root, lambda: rows)
    held = src.find(Ask(sha(data), FILE, 0, 10, "A/x.pdf"))
    assert held is not None and held.where == "A/x.pdf" and held.size == 30
    assert held.sha256 == sha(data)
    assert src.find(Ask(sha(data), FILE, 0, 10, "Nowhere.pdf")).where == "A/x.pdf"
    assert src.read(held, 5, 4) == data[5:9]
    assert src.look(held) == (30, held.mtime_ms)
    assert src.find(Ask("f" * 64, FILE, 0, 1)) is None
    os.remove(os.path.join(root, "A/x.pdf"))
    assert src.look(held) is None and src.read(held, 0, 1) is None
    assert src.find(Ask(sha(data), FILE, 0, 1, "A/x.pdf")).where == "B/copy.pdf"
    put(root, "B/copy.pdf", b"changed since the record, the same size: not it")
    assert src.find(Ask(sha(data), FILE, 0, 1)) is None
    os.remove(os.path.join(root, "B/copy.pdf"))
    assert src.find(Ask(sha(data), FILE, 0, 1)) is None  # the record's rows, gone from the disk


@pytest.mark.realdisk
def test_disk_source_finds_a_song_by_its_audio_and_declares_its_whole_hash(root, monkeypatch):
    v1, v2 = TAGGED_V1, TAGGED_V2
    put(root, "A/x.flac", v2)
    put(root, "B/other.flac", v1)
    rows = {"A/x.flac": record.Row("A/x.flac", len(v2), "a" * 64, None),
            "B/other.flac": record.Row("B/other.flac", len(v1), "a" * 64, sha(v1))}  # fmt: skip
    src = transfer.DiskSource(root, lambda: rows)
    held = src.find(Ask(sha(v1), FILE, 0, 10, "A/x.flac", "a" * 64))
    assert held.where == "A/x.flac" and held.sha256 == sha(v2)  # the path asked, as it is now
    assert src.find(Ask("", FILE, 0, 10, "", "a" * 64)).where == "A/x.flac"
    outside = src.find(Ask("", OUTSIDE, 0, 10, "A/x.flac", "a" * 64))
    with open(os.path.join(root, "A/x.flac"), "rb") as f:  # where its audio is, by its kind
        assert (outside.start, outside.end) == scanner.audio_range(f, len(v2), "flac")
    hashed = []
    real = transfer._sha256
    monkeypatch.setattr(transfer, "_sha256", lambda p: hashed.append(p) or real(p))
    src.find(Ask("", FILE, 0, 10, "A/x.flac", "a" * 64))
    assert hashed == []  # worked out once while its size and time stay
    monkeypatch.setattr(transfer, "_sha256", lambda p: None)
    src._wholes.clear()
    assert src.find(Ask("", FILE, 0, 10, "A/x.flac", "a" * 64)) is None  # can't be read
    for i in range(4100):
        src._whole(f"x{i}", "", 0, 0) if False else src._wholes.setdefault((f"x{i}", 0, 0), "")
    monkeypatch.setattr(transfer, "_sha256", real)
    assert src.find(Ask("", FILE, 0, 10, "A/x.flac", "a" * 64)).sha256 == sha(v2)
    assert len(src._wholes) <= 4096


def binned(root, trash_dir, path, data, *, song=True):
    """A file moved to a trash by a batch here, its place in the trash kept (`apply.Folder`)."""
    place = put(trash_dir, os.path.basename(path), data)
    item = apply.Binned(path, place, len(data), "a" * 64 if song else None,
                        None if song else sha(data))  # fmt: skip
    assert apply.save_binned(root, [*apply.load_binned(root), item])
    return place


@pytest.mark.realdisk
def test_disk_files_restore_a_file_from_where_this_copy_put_it_in_the_trash(root, tmp_path):
    trash = str(tmp_path / "Trash")
    binned(root, trash, "A/x.flac", TAGGED_V2)
    cover = body(9, "cover")
    binned(root, trash, "A/cover.jpg", cover, song=False)
    files = transfer.DiskFiles(root)
    w = Want(FILE, sha(TAGGED_V1), "A/x.flac", len(TAGGED_V1), "a" * 64)
    assert files.restore(w) and files.check(w) == sha(TAGGED_V2)
    assert os.path.exists(os.path.join(trash, "x.flac"))  # copied: the trash keeps it
    assert files.restore(want_file("B/cover.jpg", cover))
    assert not files.restore(Want(FILE, "", "C/x.flac", 5, "b" * 64))
    assert not files.restore(want_file("C/y.jpg", b"other"))
    os.remove(os.path.join(trash, "cover.jpg"))  # emptied since
    assert not files.restore(want_file("D/cover.jpg", cover))


@pytest.mark.realdisk
def test_disk_source_serves_from_its_trash_by_hash_alone_when_its_folder_holds_none(root, tmp_path):
    """Decision 2: a copy whose trash still holds the file serves it, by its hash, nothing else."""
    trash = str(tmp_path / "Trash")
    place = binned(root, trash, "A/x.flac", TAGGED_V2)
    cover = body(9, "cover")
    binned(root, trash, "A/cover.jpg", cover, song=False)
    src = transfer.DiskSource(root, dict)
    held = src.find(Ask(sha(TAGGED_V1), FILE, 0, 10, "Other/path.flac", "a" * 64))
    assert held.where == place and held.trash and held.sha256 == sha(TAGGED_V2)
    assert src.read(held, 0, 4) == TAGGED_V2[:4] and src.look(held)[0] == len(TAGGED_V2)
    assert src.find(Ask(sha(cover), FILE, 0, 9)).sha256 == sha(cover)
    assert src.find(Ask(sha(b"x"), FILE, 0, 9)) is None
    assert src.find(Ask("", FILE, 0, 9, "A/x.flac", "b" * 64)) is None  # never by its path
    os.remove(place)
    assert src.find(Ask("", FILE, 0, 9, "", "a" * 64)) is None


@pytest.mark.realdisk
def test_a_trash_place_that_cant_be_read_or_isnt_its_hash_serves_and_restores_nothing(
    root, tmp_path
):
    trash = str(tmp_path / "Trash")
    os.makedirs(os.path.join(trash, "x.flac"))  # a folder where the trash put it
    apply.save_binned(root, [apply.Binned("A/x.flac", os.path.join(trash, "x.flac"), 3,
                                          "a" * 64)])  # fmt: skip
    files, src = transfer.DiskFiles(root), transfer.DiskSource(root, dict)
    assert not files.restore(Want(FILE, "", "A/x.flac", 3, "a" * 64))
    assert src.find(Ask("", OUTSIDE, 0, 3, "", "a" * 64)) is None
    cover = body(9, "cover")
    place = binned(root, trash, "A/cover.jpg", cover, song=False)
    put(trash, "cover.jpg", b"other bytes since")
    assert src.find(Ask(sha(cover), FILE, 0, 9)) is None and os.path.exists(place)
    song = binned(root, trash, "B/y.flac", TAGGED_V2)
    outside = src.find(Ask("", OUTSIDE, 0, 3, "", "a" * 64))
    assert outside.where == song and outside.end <= len(TAGGED_V2)


@pytest.mark.realdisk
def test_disk_source_pictures_from_blobs_checked_against_their_name_else_from_a_file(root):
    jpeg = body(30, "jpeg")
    blobs = transfer.blobs_dir(root)
    os.makedirs(blobs)
    with open(os.path.join(blobs, sha(jpeg)), "wb") as f:
        f.write(jpeg)
    with open(os.path.join(blobs, "f" * 64), "wb") as f:
        f.write(b"not the bytes its name says")
    from_files = {"f" * 64: body(3, "from a file")}
    src = transfer.DiskSource(root, dict, picture=from_files.get)
    held = src.find(Ask(sha(jpeg), PICTURE, 0, 30))
    assert held is not None and held.data == jpeg
    assert src.find(Ask("f" * 64, PICTURE, 0, 30)) is None  # neither checks against its name
    good = body(4, "good")
    from_files["e" * 64] = good
    assert src.find(Ask("e" * 64, PICTURE, 0, 30)) is None
    from_files[sha(good)] = good
    assert src.find(Ask(sha(good), PICTURE, 0, 30)).data == good
    assert transfer.DiskSource(root, dict).find(Ask("1" * 64, PICTURE, 0, 1)) is None


@pytest.mark.realdisk
def test_a_4_gb_sparse_file_is_offered_and_resumed_past_32_bits(root):
    """Shapes: a file of 4 GB (sparse): found with its size, read and written at offsets past 4
    GiB, its waiting file resumed there."""
    big = 4 * 1024**3 + 10
    full = os.path.join(root, "Big", "big.wav")
    os.makedirs(os.path.dirname(full))
    with open(full, "wb") as f:
        f.truncate(big - 4)
        f.seek(big - 4)
        f.write(b"tail")
    whole = "1" * 64
    src = transfer.DiskSource(root, lambda: {"Big/big.wav": record.Row("Big/big.wav", big, None,
                                                                       whole)})  # fmt: skip
    st = os.stat(full)
    src._wholes[("Big/big.wav", big, st.st_mtime_ns)] = whole  # not read whole in a unit test
    held = src.find(Ask(whole, FILE, big - 4, big, "Big/big.wav"))
    assert held.size == big and src.read(held, big - 4, 4) == b"tail"
    files = transfer.DiskFiles(root)
    w = Want(FILE, whole, "Big/big.wav", big)
    with open(files.path(w), "wb") as f:
        f.truncate(big - 4)
    t = Transfers(files, FakeClock(T0))
    t.want([w])
    assert t.fetches[w.key].at == big - 4 and t.left() == (1, 4)  # resumed there
    assert files.write(w, big - 4, b"tail") and files.held(w) == big


@pytest.mark.realdisk
def test_a_splice_on_disk_writes_the_senders_outside_bytes_around_this_copys_audio(root):
    own = (
        b"ID3\x04\x00\x00"
        + bytes([0, 0, 0, 2])
        + b"ab"
        + b"\xff\xfb"
        + body(40)
        + b"TAG"
        + (b"\0" * 125)
    )
    new_head = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 5]) + b"abcde"
    new = new_head + own[12:]
    path = os.path.join(root, "A", "x.mp3")
    os.makedirs(os.path.dirname(path))
    with open(path, "wb") as f:
        f.write(own)
    files = transfer.DiskFiles(root)
    w = Want(OUTSIDE, sha(new), "A/x.mp3", len(new), "a" * 64)
    with open(new_path := os.path.join(root, "new.mp3"), "wb") as f:
        f.write(new)
    with open(new_path, "rb") as f:
        start, end = scanner.audio_range(f, len(new), "mp3")
    files.write(w, 0, new[:start] + new[end:])
    assert files.splice(w, start, end, len(new)) and files.check(w) == sha(new)
    assert not files.splice(w, start, end + 1, len(new) + 1)  # its audio another length
    os.remove(path)
    assert not files.splice(w, start, end, len(new))  # no file of its own
    assert not os.path.exists(files.path(w) + ".musikata-tmp")


@pytest.mark.realdisk
def test_a_splice_cut_short_is_refused_and_leaves_no_temporary_file(root):
    own = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 2]) + b"ab" + body(40)
    path = os.path.join(root, "x.mp3")
    with open(path, "wb") as f:
        f.write(own)
    files = transfer.DiskFiles(root)
    w = Want(OUTSIDE, "1" * 64, "x.mp3", len(own), "a" * 64)
    files.write(w, 0, b"ID3")  # fewer bytes than the sender's head says
    assert not files.splice(w, 12, 52, 52)
    assert not os.path.exists(files.path(w) + ".musikata-tmp")


@pytest.fixture(scope="module")
def encoded(tmp_path_factory):
    d = tmp_path_factory.mktemp("kinds")
    out = {}
    for kind, (ext, *_rest) in demo.KINDS.items():
        out[kind] = str(d / f"{kind}.{ext}")
        demo.encode(out[kind], kind, 0.3, 330)
    return out


@pytest.mark.realdisk
@pytest.mark.parametrize("kind", list(demo.KINDS))
def test_each_kind_spliced_on_disk_is_the_senders_file_byte_for_byte(encoded, tmp_path, kind):
    """Shapes: a change outside MusiKata's fields, in each kind of R2.2: the sender's file
    retagged (its outside bytes another length), the receiver's the same audio, the splice the
    sender's file exactly, from only its bytes outside the audio."""
    ext = encoded[kind].rsplit(".", 1)[1]
    root = str(tmp_path / "Music")
    rel = f"A/x.{ext}"
    mine, theirs = os.path.join(root, rel), str(tmp_path / f"theirs.{ext}")
    os.makedirs(os.path.dirname(mine))
    root_json(root)
    shutil.copyfile(encoded[kind], mine)
    shutil.copyfile(encoded[kind], theirs)
    song = {"title": "Signal Fires", "artist": "Lumen Drift", "year": 2019, "genre": ["Rock"]}
    demo.tag(theirs, demo.Song(theirs, kind, song, cover=(11, 64)))
    with open(theirs, "rb") as f:
        new = f.read()
    k = transfer.kind_of(rel)
    with open(theirs, "rb") as f:
        start, end = scanner.audio_range(f, len(new), k)
    assert scanner.audio_hash(theirs, k) == scanner.audio_hash(mine, k)
    files = transfer.DiskFiles(root)
    w = Want(OUTSIDE, sha(new), rel, len(new), scanner.audio_hash(mine, k))
    files.write(w, 0, new[:start] + new[end:])
    assert files.splice(w, start, end, len(new))
    assert files.check(w) == sha(new)


@pytest.mark.realdisk
def test_a_song_kind_is_read_from_its_extension():
    assert transfer.kind_of("A/x.FLAC") == "flac" and transfer.kind_of("A/x.oga") == "vorbis"
    assert transfer.kind_of("A/cover.jpg") == "other" and transfer.kind_of("x") == "other"


@pytest.mark.realdisk
def test_two_copies_on_real_disks_move_a_file_and_its_outside_change(tmp_path):
    clock = FakeClock(T0)
    roots = [str(tmp_path / n) for n in ("x", "y")]
    for r in roots:
        root_json(r)
    data = body(1000)
    with open(os.path.join(roots[1], "song.flac"), "wb") as f:
        f.write(data)
    os.utime(os.path.join(roots[1], "song.flac"), (OLD / 1000, OLD / 1000))
    rows = {"song.flac": record.Row("song.flac", 1000, None, sha(data))}
    x = Copy(A, clock, files=transfer.DiskFiles(roots[0]), part=100, span=300)
    y = Copy(B, clock, files=transfer.DiskFiles(roots[1]), part=100, span=300)
    y.source = transfer.DiskSource(roots[1], lambda: rows)
    w = want_file("song.flac", data)
    net = fetch(x, y, [w], cut=5)
    net = Net(x, y).pump()
    assert net.of(0, Fetched) == [Fetched(w)]
    with open(os.path.join(roots[0], ".song.flac.musikata-sync"), "rb") as f:
        assert f.read() == data
    apply.rename_new(os.path.join(roots[0], ".song.flac.musikata-sync"),
                     os.path.join(roots[0], "song.flac"))  # fmt: skip
    assert x.t.want([]) == [] and sorted(os.listdir(roots[0])) == [".musikata", "song.flac"]


# ---------- the simulation


def fill_sim(seed, *, drop=0.0, crash=0.0, copies=3, limit=None):
    from syncsim import PATHS, Sim, song_file

    sim = Sim(copies, seed=seed, skew_ms=60_000, transfer=True, drop=drop, crash=crash,
              limit=limit)  # fmt: skip
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    base = merge.Library(
        {
            PATHS[0]: song_file("a" * 20, year=1),
            PATHS[1]: song_file("b" * 13, year=2),
            "Other/x.flac": song_file("x" * 30),
            "Other/cover.jpg": merge.File(sha(b"cover"), 17),
        }
    )
    newcomer = copies - 1
    sim.start(base, empty=(newcomer,))
    sim.cut(newcomer)
    sim.connect_all()
    sim.run()
    return sim, newcomer


def disks(sim):
    return [{p: f.sha256 for p, f in c.disk.files.items()} for c in sim.copies]


def settled(sim):
    """Every copy ends with the files its landing says (but those no copy holds), the same on
    every copy, none placed unchecked, none lost, no waiting file left behind."""

    def held(files):  # a song's whole hash changes with each tag written: by its audio
        return {p: (f.hash or f.sha256, merge.canonical(f.fields), f.nonsound if f.hash is None
                    else None) for p, f in files.items()}  # fmt: skip

    for c in sim.copies:
        landed = c.outcome.library if c.outcome is not None else c.base or sim.base
        d, o = held(c.disk.files), held(landed.files)
        assert d == o, sim.log
        assert c.disk.unchecked == [] and c.disk.refused == 0
        assert c.lost == [] and c.impossible == []
    views = [held(c.disk.files) for c in sim.copies]
    assert all(v == views[0] for v in views), sim.log
    assert sim.waiting() == {}


@pytest.mark.parametrize("seed", range(8))
def test_the_simulation_fills_a_newcomer_through_the_transfer_with_breaks_and_crashes(seed):
    """The simulation: a newcomer kept apart while the others change, filled from a copy's
    snapshot through the transfer (parts of a few bytes, connections dropped at any frame,
    batches crashing, the newcomer restarting mid-fill): every copy ends with the same files,
    nothing placed unchecked, no waiting file left behind."""
    sim, n = fill_sim(seed, drop=0.02, crash=0.2)
    sim.random_changes(10, copies=[0, 1])
    sim.heal(without=(n,))
    sim.fill(n, 1)
    for _ in range(3):
        sim.connect_all()
        sim.run(until=sim.now + sim.rng.randint(1, 40))
        sim.restart(n)
    sim.heal()
    settled(sim)
    c = sim.copies[n]
    assert c.disk.files  # it filled
    fetched = {e.want.path for _, e in c.moved if isinstance(e, Fetched)}
    assert fetched >= {p for p, f in c.disk.files.items() if f.sha256 not in c.disk.local}


def faulty(copies, seed):
    """The merge's property scenario with every file fetched through the transfer."""
    from syncsim import PATHS, Sim, song_file

    sim = Sim(copies, seed=seed, duplicate=0.2, skew_ms=299_000, transfer=True,
              drop=0.02 * (seed % 2), crash=0.1)  # fmt: skip
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    base = {PATHS[0]: song_file("a" * 30, year=1), PATHS[1]: song_file("b" * 17, year=2)}
    sim.start(merge.Library(base))
    sim.connect_all()
    sim.run()
    for _ in range(4):
        sim.random_changes(4)
        if sim.rng.random() < 0.5:
            sim.cut(sim.rng.randrange(copies))
        if sim.rng.random() < 0.5:
            sim.join(sim.rng.randrange(copies))
        if sim.rng.random() < 0.5:
            sim.restart(sim.rng.randrange(copies))
        sim.connect_all()
    return sim


# a song an edit made apart brings back after every copy moved it to its trash (the seeds since
# copies save through the journal, #179 S8: none of four copies up to 600 does)
FROM_THE_TRASH = [(2, 67), (3, 59), (3, 131)]


@pytest.mark.parametrize(
    ("copies", "seed"), [(c, s) for c in (2, 3, 4) for s in range(4)] + FROM_THE_TRASH
)
def test_copies_changing_apart_move_their_files_through_the_transfer_on_a_faulty_network(
    copies, seed
):
    """The merge's property scenario (changes of every kind on every copy, copies cut off and
    joined, connections dropped at any frame, entries delivered twice, batches crashing) with
    every file fetched through the transfer and copies restarting: every copy's folder is what
    its landing says, the same everywhere, nothing lost or placed unchecked, no waiting file
    left (a song back from every copy's trash restored from each one's own, decision 2)."""
    sim = faulty(copies, seed)
    sim.heal()
    settled(sim)


@pytest.mark.parametrize(("copies", "seed"), FROM_THE_TRASH)
def test_a_song_back_from_trashes_that_hold_it_no_more_is_listed_couldnt_apply(copies, seed):
    """Decision 2: no copy's folder nor any trash holds the song an edit brought back (every
    trash emptied): each copy sets it aside as Couldn't apply, listed at once, nothing else
    held back, nothing lost or placed unchecked, no waiting file left."""
    from syncsim import Sim

    sim = faulty(copies, seed)
    for c in sim.copies:
        c.disk.emptied = True
    sim.heal()
    aside = {c.n: {k[0] for k, ch in c.set_aside.changes.items() if ch.reason == "unheld"}
             for c in sim.copies}  # fmt: skip
    assert all(aside.values()) and len(set(map(frozenset, aside.values()))) == 1
    (path,) = aside[0]
    for c in sim.copies:
        assert path not in c.disk.files and path in c.outcome.library.files
        assert [ch.path for ch in c.set_aside.listed(c.clock.ms())] == [path]
        assert c.disk.unchecked == [] and c.lost == []
    assert sim.waiting() == {}
    assert isinstance(sim, Sim)


def test_a_fill_comes_album_by_album_in_the_senders_folder_order():
    """R20.18: the newcomer's files come a whole album at a time, in the sender's folder order."""
    from syncsim import Sim, song_file

    sim = Sim(2, seed=3, skew_ms=0, transfer=True)
    sim.found(0)
    sim.pair(0, 1)
    paths = ["Zed/1.flac", "Zed/2.flac", "Abba/1.flac", "Abba/2.flac", "Abba/Live/1.flac",
             "Mid/1.flac"]  # fmt: skip
    base = merge.Library({p: song_file(p * 3) for p in paths})
    sim.start(base, empty=(1,))
    sim.cut(1)
    sim.fill(1, 0)
    sim.heal()
    settled(sim)
    placed = [p for kind, p in sim.copies[1].disk.order if kind == "place"]
    assert placed == transfer.album_order(sorted(paths))
    assert placed[:2] == ["Abba/1.flac", "Abba/2.flac"]


def test_the_simulation_pauses_mid_fill_and_resumes_after_a_restart():
    sim, n = fill_sim(4)
    sim.fill(n, 0)
    sim.connect_all()
    sim.run(until=sim.now + 30)
    sim.pause(n)
    sim.run(until=sim.now + 600)
    placed = dict(sim.copies[n].disk.files)
    assert len(placed) < 4
    sim.restart(n)
    sim.connect_all()
    sim.run(until=sim.now + 600)
    assert sim.copies[n].disk.files == placed and sim.copies[n].paused
    sim.resume(n)
    sim.heal()
    settled(sim)


def test_the_simulation_under_a_speed_limit_takes_its_time():
    """One speed limit: a fill of 80 bytes at 10 bytes a second takes some seconds."""
    sim, n = fill_sim(5, limit=10)
    start = sim.now
    sim.fill(n, 0)
    sim.heal()
    settled(sim)
    assert sim.now - start >= 6_000
