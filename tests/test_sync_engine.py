"""Sync's engine at its edges for pairing (src/musikata_core/sync/engine.py; A8.8, A8.9, R20.9 to
R20.12): first the plain functions the engine decides by, alone and fast (whose folder a
cluster.json is, where a copy stands, its facts, the deliveries owed and done, the notice's and the
questions' words, what the panel and the request show); then two and three engines in one process,
each on its own sync thread, over real TLS 1.3 on loopback on ports the system picks, their mDNS a
fake one: pairing by address and by instance through to joined with cluster.json written on both,
the empty folder taking the library id (and one not empty refused), Cancel, busy and the minute,
Pair again by key, unpairing while the other is away and its notice, Unpair this computer
delivered, a third computer let in by its introduction, a lone copy keeping its cluster, the
back-off, and a folder copied to a second place here not read as paired.

Why: pairing is where a computer gets the whole library; its logic is tested in `pairing` and
`cluster`, and these show the edges keep what it decides: nothing written before both pressed Pair,
the records on disk before they are sent, a removal delivered and its notice kept (testing.md,
"Shapes": `sync.net`, `sync.engine`, `sync.store`)."""

import contextlib
import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from waits import WAIT_S

from musikata_core.sync import cluster, engine, keys, lan, pairing, peers, session, store
from musikata_core.sync.engine import CANCEL, CLOSE, COMBINE, PAIR, Config, Engine, RootFolder

pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
slow = pytest.mark.slow

NAMES = ("Studio", "Laptop", "Media", "Other")
IDS = {n: f"{c * 8}-0000-4000-8000-000000000000" for n, c in zip(NAMES, "abcd", strict=True)}
KEYS = {n: keys.key_from_seed(bytes([i]) * 32) for i, n in enumerate(NAMES, 1)}
FPS = {n: keys.fingerprint(KEYS[n].public) for n in NAMES}
LIB = "7a1c0e1e-1111-4a4a-8888-000000000000"
T0 = 1_765_400_000_000  # Dec 10 2025, in ms


def chain(*who, founder="Studio", library=LIB):
    """Records: the founder's founding, then each other introduced by the founder."""
    records = cluster.Records.start(
        cluster.found(KEYS[founder], library, IDS[founder], founder, T0)
    )
    for i, n in enumerate(who, 1):
        intro = cluster.introduce(KEYS[founder], records.cluster, IDS[n], KEYS[n].public, n, T0 + i)
        records = records.add([intro]).records
    return records


# ---------- the plain functions, alone


def test_a_cluster_json_is_this_computers_only_for_the_folder_it_named_and_its_library():
    """A8.9, the S1 review's note: a folder copied to a second place here carries the same
    cluster.json, but this computer named only the first's index for that cluster."""
    r = chain("Laptop")
    assert engine.owns(r, {r.cluster: "idx"}, "idx", LIB)
    assert not engine.owns(r, {r.cluster: "idx"}, "the-copy", LIB)
    assert not engine.owns(r, {}, "idx", LIB)
    assert not engine.owns(r, {r.cluster: "idx"}, "idx", str(uuid.uuid4()))
    assert not engine.owns(None, {}, "idx", LIB)


def standings():
    two = chain("Laptop")
    removed = two.add([two.removal(KEYS["Studio"], FPS["Laptop"], T0 + 9)]).records
    left = two.add([two.removal(KEYS["Laptop"], FPS["Laptop"], T0 + 9)]).records
    new = keys.key_from_seed(bytes([77]) * 32)
    rekeyed = two.add(two.rekeyed(KEYS["Studio"], IDS["Laptop"], new.public, "Laptop", T0 + 9))
    return {
        "none": None,
        "alone": chain(),
        "two": two,
        "removed": removed,
        "left": left,
        "replaced": rekeyed.records,
    }


@pytest.mark.parametrize(
    "case, inside, paired, renew, cluster_, former, alone",
    [
        ("none", False, False, False, False, False, False),
        ("alone", False, False, False, False, False, False),  # Laptop isn't in Studio's alone
        ("two", True, True, False, True, False, False),
        ("removed", False, False, True, False, True, False),
        ("left", False, False, True, False, True, False),
        ("replaced", False, False, True, False, True, False),
    ],
)
def test_where_this_computer_stands_by_its_records(
    case, inside, paired, renew, cluster_, former, alone
):
    """R20.9's paired, A8.4's new key before pairing again, and A8.8's facts (`cluster`,
    `former`, `alone`), for Laptop's key by each set of records."""
    r = standings()[case]
    me, fp = IDS["Laptop"], FPS["Laptop"]
    assert engine.is_in(r, me, fp) is inside
    assert engine.is_paired(r, me, fp) is paired
    assert engine.needs_new_key(r, fp) is renew
    f = engine.facts_of(r, me, fp, LIB, True, 5, 100, 50)
    assert (f.cluster is not None) is cluster_ and (f.former is not None) is former
    assert f.alone is alone and (f.computer, f.library, f.empty) == (me, LIB, True)
    assert (f.size, f.disk, f.free) == (5, 100, 50)


def test_a_founder_alone_is_in_its_cluster_alone_and_not_paired():
    r = chain()
    f = engine.facts_of(r, IDS["Studio"], FPS["Studio"], LIB, False, 0, 1, 1)
    assert f.cluster == r.cluster and f.alone and f.former is None
    assert engine.is_in(r, IDS["Studio"], FPS["Studio"])
    assert not engine.is_paired(r, IDS["Studio"], FPS["Studio"])


def test_a_key_made_again_since_is_out_with_the_cluster_its_id_was_in():
    """A computer whose key was lost and made again: no record brings the new key, but its id is
    known, so its facts name the cluster it is out of."""
    r = chain("Laptop")
    new = keys.fingerprint(keys.key_from_seed(bytes([55]) * 32).public)
    f = engine.facts_of(r, IDS["Laptop"], new, LIB, False, 0, 1, 1)
    assert f.cluster is None and f.former == r.cluster
    assert not engine.needs_new_key(r, new)


def test_the_copies_are_listed_by_their_colors_order_this_computer_marked():
    r = chain("Laptop", "Media")
    got = engine.members_of(r, IDS["Laptop"].upper())
    assert [(m.name, m.order, m.this) for m in got] == [
        ("Studio", 0, False),
        ("Laptop", 1, True),
        ("Media", 2, False),
    ]
    assert engine.members_of(None, IDS["Laptop"]) == ()


def test_the_deliveries_owed_and_done_over_the_records_and_those_aside():
    """A8.9: a removal of another is owed to the removed computer's key until it holds it; this
    computer's own to every other member until one holds it; those aside count as any."""
    r = chain("Laptop", "Media")
    removal = r.removal(KEYS["Studio"], FPS["Laptop"], T0 + 9)
    r = r.add([removal]).records
    assert engine.owed_keys(r, (), IDS["Studio"], ()) == {FPS["Laptop"]}
    assert engine.owed_keys(r, (), IDS["Studio"], (removal.fingerprint,)) == frozenset()
    assert engine.owed_keys(r, (), IDS["Media"], ()) == frozenset()  # not its removal
    got = engine.now_delivered(r, (), IDS["Studio"], FPS["Laptop"], {removal.fingerprint})
    assert got == {removal.fingerprint}
    assert engine.now_delivered(r, (), IDS["Studio"], FPS["Media"], {removal.fingerprint}) == set()
    own = r.removal(KEYS["Media"], FPS["Media"], T0 + 10)
    left = (cluster.Aside(r.add([own]).records, FPS["Media"]),)
    assert engine.owed_keys(None, left, IDS["Media"], ()) == {FPS["Studio"]}
    got = engine.now_delivered(None, left, IDS["Media"], FPS["Studio"], {own.fingerprint})
    assert got == {own.fingerprint}
    # aside, only the removals this copy signed there count: not Studio's of Laptop
    assert engine.owed_keys(None, left, IDS["Studio"], ()) == frozenset()


ZONE = timezone(timedelta(hours=-6))


@pytest.mark.parametrize(
    "kind, line, detail",
    [
        (cluster.REMOVED, "Studio unpaired this computer on Dec 11.",
         "It no longer syncs with the others. The music stays here; Find computers pairs it "
         "again."),
        (cluster.LEFT, "This computer left sync on Dec 11.",
         "The music stays here; Find computers pairs it again."),
        (cluster.VOID, "Laptop was unpaired before its pairing of this computer reached Studio.",
         "Find computers pairs it again."),
    ],
)  # fmt: skip
def test_the_notices_words_with_the_date_on_this_computers_calendar(kind, line, detail):
    """R20.12, S11: Dec 12 at 01:00 UTC is Dec 11 in Chicago's winter."""
    when = int(datetime(2026, 12, 12, 1, 0, tzinfo=UTC).timestamp() * 1000)
    n = cluster.Notice(kind, "Studio", when, "ab" * 32, "Laptop")
    assert engine.notice_texts(n, ZONE) == (line, detail)


@pytest.mark.parametrize("zone", [timezone(timedelta(hours=9)), ZONE, UTC, None])
def test_a_notices_date_the_system_cant_show_is_left_out(zone):
    """The review of S3, finding 2: a removal dated at the calendar's end overflows the date east
    of UTC (and on Windows at any date past its own end); the notice says it without the date."""
    n = cluster.Notice(cluster.REMOVED, "Studio", 253402300799999, "ab" * 32)
    line, _ = engine.notice_texts(n, zone)
    assert line in ("Studio unpaired this computer.", "Studio unpaired this computer on Dec 31.")
    if zone == timezone(timedelta(hours=9)):
        assert line == "Studio unpaired this computer."
    left = cluster.Notice(cluster.LEFT, "Studio", 253402300799999, "ab" * 32)
    assert engine.notice_texts(left, timezone(timedelta(hours=9)))[0] == "This computer left sync."


def test_the_unpair_questions_name_the_computers():
    """R20.12, S12."""
    assert engine.unpair_question("Laptop") == (
        "Unpair Laptop? It takes Laptop out of sync on every copy. The music stays on Laptop."
    )
    assert engine.leave_question(["Desktop"]) == (
        "Unpair this computer? It stops syncing with Desktop. The music stays here."
    )
    assert engine.leave_question(["Desktop", "Studio-PC", "Media-PC"]) == (
        "Unpair this computer? It stops syncing with Desktop, Studio-PC and Media-PC. The music"
        " stays here."
    )


class StepClock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def now(self):
        return datetime(2026, 12, 11, tzinfo=UTC) + timedelta(seconds=self.t)


def piped(listener_view=None, again=None):
    """A caller's and a listener's Pairing, begun on each other, their commits and reveals
    crossed: both at the words."""
    clock = StepClock()
    me_a = session.Me(IDS["Studio"], "Studio", KEYS["Studio"])
    me_b = session.Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
    facts_a = pairing.Facts(IDS["Studio"], LIB, None, False, 10, 10**12, 10**12)
    facts_b = pairing.Facts(IDS["Laptop"], str(uuid.uuid4()), None, True, 0, 10**12, 10**12)
    a = pairing.Pairing(me_a, clock, lambda: facts_a, again=again)
    b = pairing.Pairing(
        me_b, clock, lambda: facts_b, lambda: listener_view,
        requests=pairing.Requests(IDS["Laptop"], clock), address="10.0.0.5:5000",
    )  # fmt: skip
    out_a = a.begin(True, KEYS["Studio"], KEYS["Laptop"].public, None)
    out_b = b.begin(False, KEYS["Laptop"], KEYS["Studio"].public, IDS["Studio"])
    for _ in range(4):
        out_a, out_b = (
            [m for x in out_b for m in a.receive(x)],
            [m for x in out_a for m in b.receive(x)],
        )
    return a, b, clock


def test_the_panel_and_the_request_show_the_words_and_their_lines():
    """S09, X09: the words on both; the panel's line asks to check them, the request's says what
    pairing gives and that the other shows them."""
    a, b, _ = piped()
    panel = engine.shown(a, True, "10.0.0.6")
    request = engine.shown(b, False, "10.0.0.5")
    assert panel.words == request.words and len(panel.words) == 3
    assert panel.title == "Pair with Laptop" and panel.stage == "words" and not panel.over
    assert panel.lines == (
        "Check that Laptop shows the same three words, then press Pair on both.",
    )
    assert request.title == "Pair with 'Studio'?" and request.address == "10.0.0.5"
    assert request.lines == (
        "It gets your whole library and can change it on every computer.",
        "Studio shows the same three words",
    )
    a.pair()
    assert engine.shown(a, True, "x").lines == ("Waiting for Laptop to press Pair",)


def test_the_request_asks_about_a_name_clash_and_a_new_key():
    """X09: a paired copy with the caller's name, and a member's id with a new key."""
    other = keys.key_from_seed(bytes([66]) * 32)
    r = cluster.Records.start(cluster.found(KEYS["Laptop"], LIB, IDS["Laptop"], "Laptop", T0))
    r = r.add([cluster.introduce(KEYS["Laptop"], r.cluster, IDS["Media"], other.public, "STUDIO",
                                 T0 + 1)]).records  # fmt: skip
    _, b, _ = piped(r)
    said = engine.shown(b, False, "10.0.0.5", view=r.work_out())
    assert said.clash and said.lines[-1] == (
        "You already have a computer named Studio. Is this a new one?"
    )
    r2 = r.add([cluster.introduce(KEYS["Laptop"], r.cluster, IDS["Studio"], other.public,
                                  "Studio", T0 + 2)]).records  # fmt: skip
    _, b2, _ = piped(r2)
    said = engine.shown(b2, False, "10.0.0.5", view=r2.work_out())
    assert said.again and said.title == "Pair 'Studio' again?"
    assert said.lines[0] == "It has a new key."


def test_an_ended_pairing_shows_why_or_nothing_and_a_name_before_its_commit():
    a, b, clock = piped()
    b.cancel()
    assert engine.shown(b, False, "x").over and engine.shown(b, False, "x").lines == ()
    a.closed(pairing.CANCELED, True)
    assert engine.shown(a, True, "x").lines == ("Laptop canceled", "Nothing changed.")
    fresh = pairing.Pairing(session.Me(IDS["Studio"], "Studio", KEYS["Studio"]), clock,
                            lambda: None)  # fmt: skip
    assert engine.shown(fresh, True, "10.0.0.9", "Desk").name == "Desk"
    assert engine.shown(fresh, True, "10.0.0.9").name == "10.0.0.9"
    fresh.drop(session.LOST)
    assert engine.shown(fresh, True, "x", "Desk").lines == (
        "Couldn't reach Desk.",
        "Press Find computers there.",
    )


def test_a_pairing_whose_keeping_failed_says_it_couldnt_pair_and_nothing_changed():
    a, b, _ = piped()
    a.unkept("disk full")
    assert a.ending.reason == pairing.NOT_KEPT and a.ending.detail == "disk full"
    assert engine.shown(a, True, "x").lines == ("Couldn't pair with Laptop.", "Nothing changed.")
    a.unkept("again")  # once ended, nothing more
    assert a.ending.detail == "disk full"


# ---------- engines over real TLS on loopback


class ShiftClock:
    """The real clock, moved on by a test (both clocks together, so no sleep is seen)."""

    def __init__(self):
        self.offset = 0.0

    def now(self):
        return datetime.now(UTC) + timedelta(seconds=self.offset)

    def monotonic(self):
        return time.monotonic() + self.offset


def wait_until(condition, timeout=WAIT_S):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return condition()


class Folder(RootFolder):
    """A real music folder, its disk's room set by the test."""

    room = (2_000_000_000_000, 1_000_000_000_000)

    def disk(self):
        return self.room


def music(tmp_path, who, library=None, songs=(), place="music"):
    root = tmp_path / who / place
    (root / ".musikata").mkdir(parents=True)
    library = library or str(uuid.uuid4())
    (root / ".musikata" / "root.json").write_text(json.dumps({"format": 1, "id": library}))
    for song in songs:
        (root / song).write_bytes(b"song")
    return Folder(str(root), str(tmp_path / who / "roots"))


@pytest.fixture
def make(tmp_path):
    """Engines made for a test, each on a music folder of its own, each closed at its end."""
    made = []

    def make_engine(who, folder=None, *, settings=None, **kw):
        settings = settings or (tmp_path / who / "settings")
        if not (settings / store.KEY_FILE).exists():
            store.load_key(str(settings), new_key=lambda: KEYS[who])
        kw.setdefault("ask_firewall", lambda: "inactive\ninactive\n")
        kw.setdefault("ask_public", lambda: lan.UNKNOWN)
        kw.setdefault("host", "127.0.0.1")
        kw.setdefault("clock", ShiftClock())
        kw.setdefault("zone", UTC)
        e = Engine(
            str(settings), IDS[who], Config(on=True, port=0, name=who),
            root=folder if folder is not None else music(tmp_path, who),
            addresses=lambda: ["127.0.0.1"], **kw,
        )  # fmt: skip
        made.append(e)
        e.start()
        # on once sync is on (`start` returns before): a press or a call before is refused, and
        # a refused call is tried again only after seconds of real time
        assert wait_until(lambda: e.state().peers.on)
        return e

    yield make_engine
    for e in made:
        e.close()


def port_of(e):
    """The port `e` listens on, once it takes calls: bound, and sync on in peers (a call that
    comes before is dropped, SYNC_OFF, and the caller tries again only after 5 seconds of real
    time, then 10, then 20: on a busy machine past the tests' ceiling)."""
    assert wait_until(lambda: e.state().port is not None and e.state().peers.on)
    return e.state().port


def found(a, b_name):
    """Find computers pressed on `a` until `b_name`'s key is listed."""
    a.find(True)
    assert wait_until(lambda: any(f.key == FPS[b_name] for f in a.state().found))
    return next(f for f in a.state().found if f.key == FPS[b_name])


def stage(e):
    """The panel's stage, "" while there is none yet."""
    return e.state().pairing.stage if e.state().pairing is not None else ""


def titled(e, title):
    """Whether the panel shown is titled `title` (a pairing's own, not one before it)."""
    shown = e.state().pairing
    return shown is not None and shown.title == title


def words_on_both(a, b):
    assert wait_until(lambda: (a.state().pairing or engine.Shown(True, "", "", "")).words != ())
    assert wait_until(lambda: b.state().request is not None and b.state().request.words != ())
    assert a.state().pairing.words == b.state().request.words


def paired(a, b):
    """The panel on `a`, the request on `b`, both pressed: both paired."""
    words_on_both(a, b)
    a.answer(PAIR)
    b.answer(PAIR)
    assert wait_until(lambda: a.state().pairing.stage == "paired")
    assert wait_until(lambda: b.state().request.stage == "paired")


def pair_by_address(a, b, a_name, b_name, combine=False):
    a.add_address("127.0.0.1", port_of(b))
    found(a, b_name)
    a.pair(FPS[b_name])
    if combine:  # two libraries (R20.22): the one that asked, asked in turn
        words_on_both(a, b)
        a.answer(PAIR)
        b.answer(PAIR)
        assert wait_until(lambda: stage(a) == "asking")
        a.answer(COMBINE)
        assert wait_until(lambda: stage(a) == "paired")
        return
    paired(a, b)


def on_disk(e):
    return store.load_cluster(e._root.root).kept


@slow
def test_what_the_state_shows_failing_neither_freezes_nor_ends_sync(make, monkeypatch):
    """The review of S3, finding 2: what the dialogs and the notice show raising, at start and
    after, leaves them out and says so; the sync thread runs on and each change is shown."""
    monkeypatch.setattr(Engine, "_shown", lambda self: 1 / 0)
    laptop = make("Laptop")
    assert wait_until(lambda: laptop.state().port is not None)
    assert "ZeroDivisionError" in laptop.state().error and laptop.state().notice is None
    assert laptop._thread is not None and laptop._thread.is_alive()
    laptop.find(True)
    assert wait_until(lambda: laptop.state().finding)
    monkeypatch.undo()
    laptop.find(False)
    assert wait_until(lambda: not laptop.state().finding and laptop.state().cluster is None)


@slow
def test_pairing_by_address_founds_joins_and_writes_cluster_json_on_both(make, tmp_path):
    """R20.10, R20.11, A8.8: an address added is asked its name and listed "Added"; the words
    match on both; the copy holding a library founds and the empty one joins, taking its library
    id (root.json rewritten, its index moved, A2.9); cluster.json and the folders file written on
    both, and the two connect as copies."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop_folder = music(tmp_path, "Laptop")
    (tmp_path / "Laptop" / "roots" / laptop_folder.index()).mkdir(parents=True)
    laptop = make("Laptop", laptop_folder)
    studio.add_address("127.0.0.1", port_of(laptop))
    row = found(studio, "Laptop")
    assert (row.name, row.pill, row.paired) == ("Laptop", pairing.ADDED_PILL, False)
    studio.pair(FPS["Laptop"])
    paired(studio, laptop)
    assert studio.state().pairing.lines[0] == "Paired with Laptop"
    assert laptop.state().request.over
    assert laptop_folder.library() == LIB  # the empty folder took the library id
    assert (tmp_path / "Laptop" / "roots" / LIB / "index.json").is_file()  # recorded under it
    for e in (studio, laptop):
        kept = on_disk(e)
        assert kept.records.library == LIB
        assert {m.computer for m in kept.records.work_out().members} == {
            IDS["Studio"],
            IDS["Laptop"],
        }
        assert store.load_folders(e.folder) == {kept.records.cluster: LIB}
        assert wait_until(lambda e=e: e.state().cluster is not None and e.state().cluster.paired)
    assert on_disk(studio).records.fingerprints == on_disk(laptop).records.fingerprints
    copies = lambda e: {c.computer: c.presence for c in e.state().peers.copies}  # noqa: E731
    assert wait_until(lambda: copies(studio).get(IDS["Laptop"]) is peers.Presence.ONLINE)
    assert wait_until(lambda: copies(laptop).get(IDS["Studio"]) is peers.Presence.ONLINE)
    names = {m.name for m in laptop.state().cluster.members}
    assert names == {"Studio", "Laptop"}


@slow
def test_pairing_by_instance_heard_on_a_fake_mdns(make, tmp_path):
    """A8.5, A8.8: Find computers asks each instance heard; the one picked is paired with."""
    from test_sync_net import Mdns, NetFinder

    mdns = Mdns()
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]), finder=NetFinder(mdns),
                  instance=lambda: "0" * 16)  # fmt: skip
    laptop = make("Laptop", finder=NetFinder(mdns), instance=lambda: "1" * 16)
    row = found(studio, "Laptop")
    assert row.pill == "" and row.name == "Laptop"
    studio.pair(FPS["Laptop"])
    paired(studio, laptop)
    assert wait_until(lambda: laptop.state().cluster is not None and laptop.state().cluster.paired)


@slow
def test_a_folder_not_empty_at_that_moment_is_refused_and_nothing_written(make, tmp_path):
    """R20.11: empty when the facts were gathered, a file there by the time it would take the
    id: nothing is written on the newcomer, and its panel says it couldn't pair."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    folder = music(tmp_path, "Laptop")
    laptop = make("Laptop", folder)
    real = folder.empty
    asked = []

    def empty():
        asked.append(1)
        if len(asked) > 1:
            (tmp_path / "Laptop" / "music" / "new.mp3").write_bytes(b"x")
        return real()

    folder.empty = empty
    laptop.add_address("127.0.0.1", port_of(studio))
    found(laptop, "Studio")
    laptop.pair(FPS["Studio"])
    words_on_both(laptop, studio)
    laptop.answer(PAIR)
    studio.answer(PAIR)
    assert wait_until(lambda: stage(laptop) == "ended")
    assert laptop.state().pairing.lines == ("Couldn't pair with Studio.", "Nothing changed.")
    assert folder.library() != LIB
    assert not store.cluster_path(folder.root).endswith("x") and on_disk(laptop).records is None
    assert store.load_folders(laptop.folder) == {}


@slow
def test_a_pairing_keeps_the_marks_another_musikata_wrote_since_this_one_read_them(make, tmp_path):
    """The review of S3, finding 12: sync-folders.json was written from the marks read at start,
    losing a mark another MusiKata (its own data folder) wrote meanwhile, whose folder then read
    unpaired; the marks are read again as the pairing writes its own."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    other = "cd" * 32
    assert store.save_folders(laptop.folder, {other: "another-index"})  # after Laptop read them
    pair_by_address(studio, laptop, "Studio", "Laptop")
    marks = store.load_folders(laptop.folder)
    assert marks[other] == "another-index" and on_disk(laptop).records.cluster in marks


@slow
def test_pair_again_leaves_find_off_and_a_pick_no_longer_found_is_named_still(make, tmp_path):
    """The review of S3, finding 13: Pair again turned Find computers on for its search and left
    it on; a pick no longer among the answers had no name ("Couldn't reach ."): named as the
    cluster holds it, else "that computer"."""
    studio, laptop = two_paired(make, tmp_path)
    assert wait_until(lambda: not studio.state().finding)
    studio.pair("ee" * 32, again=True)  # a key heard nowhere: the search ends at once
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.call(lambda: not studio._finding) and wait_until(
        lambda: not studio.state().finding
    )
    assert studio.state().pairing.lines[0] == "Couldn't reach that computer."
    studio.answer(CLOSE)
    assert wait_until(lambda: studio.state().pairing is None)  # the closed panel let go of
    laptop.close()
    studio.pair(FPS["Laptop"])  # a member, not among the answers now
    assert wait_until(lambda: titled(studio, "Pair with Laptop") and stage(studio) == "ended")


@slow
def test_a_pair_pressed_again_while_the_first_searches_takes_its_place(make, monkeypatch):
    """The review of S3, finding 13: two presses, the first still searching for Pair again's
    computer, each made a panel, the first's pairing left open with none showing it."""
    studio = make("Studio", None)
    found_none = []

    async def newer_pressed(self, fp):  # a later press comes while this one searches
        self._pairs += 1
        found_none.append(fp)

    monkeypatch.setattr(Engine, "_heard_by", newer_pressed)
    studio.pair("ee" * 32, again=True)
    assert wait_until(lambda: found_none == ["ee" * 32])
    time.sleep(0.2)  # nothing to wait for: no panel may come of the first press
    assert studio.state().pairing is None


@slow
def test_a_removal_the_records_cant_keep_is_said_not_made(make, tmp_path, monkeypatch):
    """The review of S3, finding 13: Unpair whose removal the records refuse (their caps) went on
    as if it were kept."""
    studio, laptop = two_paired(make, tmp_path)
    real = cluster.Records.add

    def refusing(self, items, **kw):
        added = real(self, items, **kw)
        if any(getattr(r, "kind", "") == "removal" for r in items):
            return cluster.Added(self)
        return added

    monkeypatch.setattr(cluster.Records, "add", refusing)
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: "couldn't be kept" in studio.state().error)
    assert studio.state().cluster.owed == 0 and not on_disk(studio).records.work_out().removals


@slow
def test_pair_pressed_while_sync_is_off_calls_no_one_and_off_lets_finds_list_go(make, tmp_path):
    """The review of S3, finding 8: a line listed before sync was turned off, picked after,
    called out all the same; now it says sync is off, and turning off empties Find's list."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.set_on(False)
    assert wait_until(lambda: studio.state().port is None and studio.state().found == ())
    studio.pair(FPS["Laptop"])
    assert wait_until(lambda: "sync is off" in studio.state().error)
    assert studio.state().pairing is None
    time.sleep(0.3)  # nothing to wait for: no request may come
    assert laptop.state().request is None


@slow
def test_a_press_names_the_pairing_it_was_for_and_one_for_another_does_nothing(make, tmp_path):
    """The review of S3, finding 6: each pairing shown has its serial; Pair or Close naming one
    no longer shown (a request cut and another in its place) does nothing, and the one shown
    is pressed by its own."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    panel, request = studio.state().pairing.serial, laptop.state().request.serial
    assert panel > 0 and request > 0 and panel != request
    laptop.answer(PAIR, request + 1000)
    laptop.answer(CLOSE, request + 1000)
    studio.answer(PAIR, panel)
    assert wait_until(lambda: stage(studio) == "waiting")
    assert laptop.state().request is not None and laptop.state().request.stage == "words"
    laptop.answer(PAIR, request)
    assert wait_until(lambda: laptop.state().request.stage == "paired")


@slow
def test_a_cluster_json_that_cant_be_written_leaves_the_folders_id_and_marks_as_they_were(
    make, tmp_path, monkeypatch
):
    """A8.8 (the review of S3, finding 5): the newcomer's records and its mark are written
    before its empty folder takes the id; cluster.json failing, the id isn't taken, its index
    stays, and the mark written before it is put back: "Nothing changed." holds."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    folder = music(tmp_path, "Laptop")
    was = folder.library()
    (tmp_path / "Laptop" / "roots" / was).mkdir(parents=True)
    laptop = make("Laptop", folder)
    real = store.write_json

    def failing(path, data, current):
        if path.endswith("cluster.json") and os.sep + "Laptop" + os.sep in path:
            return False
        return real(path, data, current)

    monkeypatch.setattr(store, "write_json", failing)
    laptop.add_address("127.0.0.1", port_of(studio))
    found(laptop, "Studio")
    laptop.pair(FPS["Studio"])
    words_on_both(laptop, studio)
    laptop.answer(PAIR)
    studio.answer(PAIR)
    assert wait_until(lambda: stage(laptop) == "ended")
    assert laptop.state().pairing.lines == ("Couldn't pair with Studio.", "Nothing changed.")
    assert folder.library() == was and (tmp_path / "Laptop" / "roots" / was).is_dir()
    assert store.load_folders(laptop.folder) == {} and on_disk(laptop).records is None
    assert not os.path.exists(store.folders_path(laptop.folder))  # there was none: none put back


@slow
@pytest.mark.parametrize("choice", [COMBINE, CANCEL])
def test_two_libraries_are_made_one_only_once_the_computer_that_asked_combines(
    make, tmp_path, choice
):
    """R20.22, S13: Studio asked; Laptop waits, and learns of it as it is paired, its folder
    taking Studio's library id, or canceled, nothing written on either."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop", music(tmp_path, "Laptop", songs=["b.mp3"]))
    was = laptop._root.library()
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    studio.answer(PAIR)
    laptop.answer(PAIR)
    assert wait_until(lambda: stage(studio) == "asking")
    assert studio.state().pairing.lines[0] == "Laptop's library and this one will become one"
    assert wait_until(lambda: laptop.state().request.lines == (
        "Waiting for Studio to combine the two libraries",))  # fmt: skip
    assert on_disk(studio).records is None and on_disk(laptop).records is None
    studio.answer(choice)
    if choice == CANCEL:
        assert wait_until(lambda: laptop.state().request.lines[:1] == ("Studio canceled",))
        assert laptop._root.library() == was != LIB and on_disk(laptop).records is None
        return
    assert wait_until(lambda: stage(studio) == "paired")
    assert wait_until(lambda: laptop.state().request.stage == "paired")
    assert studio.state().pairing.lines[1].startswith("Comparing ")
    assert laptop._root.library() == LIB and on_disk(laptop).records is not None


@slow
def test_cancel_on_the_request_ends_both_and_ignores_the_caller(make, tmp_path):
    """R20.10: Cancel ends the pairing on both ("Studio canceled"), and that caller's next
    request is answered busy for 30 minutes."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    laptop.answer(CANCEL)
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines == ("Laptop canceled", "Nothing changed.")
    laptop.answer(CLOSE)
    assert wait_until(lambda: laptop.state().request is None)
    studio.answer(CLOSE)
    assert wait_until(lambda: studio.state().pairing is None)
    studio.pair(FPS["Laptop"])
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines == (
        "Laptop is busy.",
        "Press Find computers there and pick this computer.",
    )
    assert laptop.state().request is None


@slow
def test_a_request_open_answers_another_caller_busy(make, tmp_path):
    """R20.10: one request at a time."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    media = make("Media")
    for e in (studio, media):
        e.add_address("127.0.0.1", port_of(laptop))
        found(e, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    media.pair(FPS["Laptop"])
    assert wait_until(lambda: stage(media) == "ended")
    assert media.state().pairing.lines[0] == "Laptop is busy."
    assert laptop.state().request.name == "Studio"


def advance(e, seconds):
    while seconds > 0:
        step = min(seconds, 20.0)
        e.clock.offset += step
        e.call(e.net.tick)
        seconds -= step


@slow
def test_a_request_unanswered_for_a_minute_closes_and_the_panel_says_so(make, tmp_path):
    """R20.10: "Laptop didn't answer"; the side that never pressed Pair closes without a word."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    studio.answer(PAIR)
    advance(laptop, 61)
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines == ("Laptop didn't answer", "Nothing changed.")
    assert wait_until(lambda: laptop.state().request is None)


def advancing(condition, *engines):
    """Waits for the condition, moving the engines' clocks 5 seconds on whenever it isn't so yet
    after a moment: the retries peers waits for come at once (no test waits on real time)."""
    end = time.monotonic() + WAIT_S
    while time.monotonic() < end:
        if wait_until(condition, 0.2):
            return True
        for e in engines:
            advance(e, 5.0)
    return condition()


def two_paired(make, tmp_path, **laptop_kw):
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop", **laptop_kw)
    pair_by_address(studio, laptop, "Studio", "Laptop")
    studio.answer(CLOSE)
    laptop.answer(CLOSE)
    # let go of on both before a test pairs again: a wait on the next pairing's stage or words
    # would otherwise pass at once on this one's, still shown
    assert wait_until(lambda: studio.state().pairing is None and laptop.state().request is None)
    studio.find(False)
    return studio, laptop


@slow
def test_a_second_folder_paired_with_a_library_another_folder_here_holds_ends_and_keeps_its_id(
    make, tmp_path
):
    """A2.9, R20.11 (the review of S3, finding 4): Laptop's folder A holds Studio's library; an
    empty folder B on Laptop would be its second copy there: the pairing ends, B saying another
    folder here syncs Studio's library, and B keeps its id and index, nothing written."""
    from musikata_core import roots

    base = str(tmp_path / "Laptop" / "roots")

    def opened(place):
        folder = tmp_path / "Laptop" / place
        (folder / ".musikata").mkdir(parents=True, exist_ok=True)
        return RootFolder(
            str(folder), base, index=roots.find_index(str(folder), base, ShiftClock()).key
        )

    a = opened("A")
    studio, laptop = two_paired(make, tmp_path, folder=a)
    assert a.library() == LIB and roots.held_elsewhere(str(tmp_path / "Laptop" / "B"), LIB, base)
    laptop.close()
    b = opened("B")
    was = b.library()
    laptop_b = make("Laptop", b)
    at = port_of(laptop_b)
    studio.add_address("127.0.0.1", at)
    studio.find(True)
    assert wait_until(
        lambda: any(
            f.key == FPS["Laptop"] and f.address.endswith(f":{at}") for f in studio.state().found
        )
    )
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop_b)
    studio.answer(PAIR)
    laptop_b.answer(PAIR)
    assert wait_until(lambda: laptop_b.state().request.stage == "ended")
    assert laptop_b.state().request.lines == (
        "Another folder on this computer syncs Studio's library.",
        "Pairing a second copy of it comes in a later version. Nothing changed.",
    )
    assert b.library() == was and b.index() != LIB and on_disk(laptop_b).records is None
    assert wait_until(lambda: stage(studio) == "ended")


@slow
def test_unpair_this_computer_is_delivered_and_the_notice_says_it_left(make, tmp_path):
    """R20.12, A8.9: Laptop's removal of itself is held by Studio, which drops it; Laptop owes
    nothing more, stops calling, and says it left until its × is pressed."""
    studio, laptop = two_paired(make, tmp_path)
    laptop.unpair_self()
    assert wait_until(lambda: laptop.state().notice is not None)
    assert laptop.state().notice.kind == cluster.LEFT
    assert laptop.state().notice.line.startswith("This computer left sync on ")
    assert advancing(lambda: not studio.state().cluster.paired, studio, laptop)
    assert advancing(lambda: laptop.state().cluster.owed == 0, studio, laptop)
    assert not laptop.state().cluster.paired and laptop.state().peers.copies == ()
    laptop.close_notice()
    assert wait_until(lambda: laptop.state().notice.closed)
    assert on_disk(laptop).closed


@slow
def test_unpairing_a_computer_away_tells_it_when_it_comes_back(make, tmp_path):
    """R20.12: Studio unpairs Laptop while Laptop is off; when Laptop is on again, the copy that
    removed it calls it until it holds the removal; Laptop shows "Studio unpaired this computer",
    and Studio marks it delivered."""
    studio, laptop = two_paired(make, tmp_path)
    laptop.set_on(False)
    assert wait_until(lambda: not studio.state().peers.any_online)
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: studio.state().cluster.owed == 1)
    assert [c.computer for c in studio.state().peers.copies] == []
    laptop.set_on(True)
    studio.call(lambda: None)
    studio.remove_address("127.0.0.1", 0)
    studio.add_address("127.0.0.1", port_of(laptop))
    assert advancing(lambda: laptop.state().notice is not None, studio, laptop)
    assert laptop.state().notice.kind == cluster.REMOVED
    assert laptop.state().notice.line.startswith("Studio unpaired this computer on ")
    assert wait_until(lambda: studio.state().cluster.owed == 0)
    assert on_disk(studio).delivered


@slow
def test_a_removal_isnt_delivered_by_tls_goodbye_alone_only_once_its_key_says_it_holds_it(
    make, tmp_path
):
    """A8.9 (the review of S3, finding 7): Laptop, removed while away and holding itself in,
    calls and closes as its proof goes out, never reading Studio's refusal: Studio doesn't count
    the removal delivered (it did on TLS's goodbye); once Laptop runs again, Studio's call hands
    it the removal and Laptop's bye says it holds it, and only then is it delivered."""
    import asyncio

    from musikata_core.sync import net
    from musikata_core.sync.session import Me, Role, Session

    studio, laptop = two_paired(make, tmp_path)
    held = on_disk(laptop).records
    folder = laptop._root
    laptop.close()
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: studio.state().cluster.owed == 1)
    port = port_of(studio)

    class Clock:
        def now(self):
            return datetime.now(UTC)

        def monotonic(self):
            return time.monotonic()

    async def quits_as_it_proves():
        ctx = net.client_context()
        r, w = await asyncio.open_connection("127.0.0.1", port, ssl=ctx, server_hostname="")
        other = keys.peer_public_key(w.get_extra_info("ssl_object").getpeercert(True))
        me = Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
        s = Session(Role.CALLER, me, held.to_session(), Clock(), why=session.SYNC,
                    other_key=other, records=held)  # fmt: skip
        w.write(s.start().bytes())
        w.write(s.receive(await r.read(65536)).bytes())  # Studio's hello: the proof goes out
        w.close()  # quits: TLS's goodbye, nothing more read
        with contextlib.suppress(Exception):
            await w.wait_closed()
        return s

    s = asyncio.run(quits_as_it_proves())
    assert not s.closed and not s.records.work_out().removals
    time.sleep(0.5)  # nothing to wait for: the delivery must not come
    assert studio.state().cluster.owed == 1
    laptop2 = make("Laptop", folder)
    studio.add_address("127.0.0.1", port_of(laptop2))
    assert wait_until(lambda: laptop2.state().notice is not None)
    assert wait_until(lambda: studio.state().cluster.owed == 0)


@slow
def test_a_lost_folders_file_is_written_again_from_the_cluster_json_that_holds_this_computer(
    make, tmp_path
):
    """The review of S3, finding 3 (option A): sync-folders.json lost, Studio read its folder as
    unpaired, founded anew over its cluster.json and never told Laptop. A cluster.json holding
    this computer's id in under its key, of the folder's library, whose cluster no mark names, is
    this folder's: the mark is written again, and the removal owed is still delivered."""
    studio_folder = music(tmp_path, "Studio", LIB, ["a.mp3"])
    studio = make("Studio", studio_folder)
    laptop = make("Laptop")
    pair_by_address(studio, laptop, "Studio", "Laptop")
    studio.answer(CLOSE)
    laptop.answer(CLOSE)
    laptop_root = laptop._root
    laptop.close()
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: studio.state().cluster.owed == 1)
    c1 = on_disk(studio).records.cluster
    studio.close()
    os.remove(store.folders_path(str(tmp_path / "Studio" / "settings")))
    studio2 = make("Studio", studio_folder, settings=tmp_path / "Studio" / "settings")
    assert wait_until(lambda: studio2.state().cluster is not None)
    assert studio2.state().cluster.owed == 1 and on_disk(studio2).records.cluster == c1
    assert store.load_folders(str(tmp_path / "Studio" / "settings")) == {c1: studio_folder.index()}
    laptop2 = make("Laptop", laptop_root, settings=tmp_path / "Laptop" / "settings")
    studio2.add_address("127.0.0.1", port_of(laptop2))
    assert wait_until(lambda: laptop2.state().notice is not None)
    assert wait_until(lambda: studio2.state().cluster.owed == 0)


@slow
def test_a_cluster_json_not_this_copys_own_is_set_aside_before_a_pairing_writes(make, tmp_path):
    """The review of S3, finding 3: a folder whose cluster.json holds a cluster this computer
    isn't in (copied from another computer) is unpaired here; a pairing sets that file aside,
    never writing over it, and the fields it didn't know are carried over."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    pair_by_address(studio, laptop, "Studio", "Laptop")
    studio.close()
    laptop.close()
    copied = music(tmp_path, "Media", LIB, ["a.mp3"])  # Studio's folder copied to Media
    src = store.cluster_path(str(tmp_path / "Studio" / "music"))
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    data["later"] = {"kept": True}
    os.makedirs(os.path.dirname(store.cluster_path(copied.root)))
    with open(store.cluster_path(copied.root), "w", encoding="utf-8") as f:
        json.dump(data, f)
    media = make("Media", copied)
    assert wait_until(lambda: media.state().port is not None)
    assert media.state().cluster is None
    desk = make("Laptop", music(tmp_path, "Desk"), settings=tmp_path / "Desk" / "settings")
    pair_by_address(media, desk, "Media", "Laptop")
    aside = store.cluster_path(copied.root) + ".other"
    assert json.loads(Path(aside).read_text(encoding="utf-8"))["cluster"] == data["cluster"]
    now = json.loads(Path(store.cluster_path(copied.root)).read_text(encoding="utf-8"))
    assert now["cluster"] != data["cluster"] and now["later"] == {"kept": True}


@slow
def test_a_third_computer_is_let_in_by_its_introduction(make, tmp_path):
    """R20.9: Media paired by Laptop connects to Studio, which lets it in on the records its
    proof carries, and all three list the same copies."""
    studio, laptop = two_paired(make, tmp_path)
    media = make("Media")
    laptop.add_address("127.0.0.1", port_of(media))
    found(laptop, "Media")
    laptop.pair(FPS["Media"])
    paired(laptop, media)
    media.add_address("127.0.0.1", port_of(studio))
    members = lambda e: {m.computer for m in e.state().cluster.members}  # noqa: E731
    everyone = {IDS[n] for n in ("Studio", "Laptop", "Media")}
    for e in (studio, laptop, media):
        assert wait_until(lambda e=e: e.state().cluster is not None and members(e) == everyone)
    assert wait_until(lambda: any(
        c.computer == IDS["Media"] and c.presence is peers.Presence.ONLINE
        for c in studio.state().peers.copies
    ))  # fmt: skip


@slow
def test_a_lone_copy_keeps_its_cluster_when_it_pairs_again(make, tmp_path):
    """R20.11: Studio, alone after unpairing Laptop, brings Media into the cluster it has, so the
    removal it owes Laptop is still delivered."""
    studio, laptop = two_paired(make, tmp_path)
    before = on_disk(studio).records.cluster
    laptop.set_on(False)
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: studio.state().cluster.owed == 1)
    media = make("Media")
    studio.add_address("127.0.0.1", port_of(media))
    found(studio, "Media")
    studio.pair(FPS["Media"])
    paired(studio, media)
    assert on_disk(media).records.cluster == before == on_disk(studio).records.cluster
    assert studio.state().cluster.owed == 1


@slow
def test_pair_again_by_key_pairs_a_known_computer_with_a_new_key_in_place(make, tmp_path):
    """R20.12, A8.8: Laptop's key is lost and made again; Studio refuses it ("new key"); Pair
    again on its line finds it by its key and pairs it in place, its id kept."""
    studio, laptop = two_paired(make, tmp_path)
    settings = tmp_path / "Laptop" / "settings"
    laptop.close()
    (settings / store.KEY_FILE).unlink()
    new = keys.key_from_seed(bytes([99]) * 32)
    store.load_key(str(settings), new_key=lambda: new)
    laptop2 = make("Laptop", laptop._root, settings=settings)
    laptop2.add_address("127.0.0.1", port_of(studio))
    newfp = keys.fingerprint(new.public)
    refused = lambda: [r for r in studio.state().peers.refusals if r.fingerprint == newfp]  # noqa: E731
    assert wait_until(lambda: refused() and refused()[0].reason == session.NEW_KEY)
    FPS_backup = dict(FPS)
    try:
        FPS["Laptop"] = newfp
        studio.add_address("127.0.0.1", port_of(laptop2))
        studio.pair(newfp, again=True)
        words_on_both(studio, laptop2)
        assert laptop2.state().request.again is False  # it is the newcomer: Studio asked again
        studio.answer(PAIR)
        laptop2.answer(PAIR)
        assert wait_until(lambda: studio.state().pairing.stage == "paired")
    finally:
        FPS.clear()
        FPS.update(FPS_backup)
    member = on_disk(studio).records.work_out().member(IDS["Laptop"])
    assert member.fingerprint == newfp
    assert wait_until(
        lambda: laptop2.state().cluster is not None and laptop2.state().cluster.paired
    )


@slow
def test_a_request_cut_short_backs_off_unknown_callers_at_the_edge(make, tmp_path):
    """R20.10, A8.8: a request that ends before its words are confirmed, not by the person here
    (its caller gone), makes the next caller not a member hear "busy" for 10 seconds."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    media = make("Media")
    for e in (studio, media):
        e.add_address("127.0.0.1", port_of(laptop))
        found(e, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    studio.close()
    assert wait_until(lambda: laptop.state().request is None or laptop.state().request.over)
    assert laptop.call(lambda: laptop.requests.backing_off())
    media.pair(FPS["Laptop"])
    assert wait_until(lambda: stage(media) == "ended")
    assert media.state().pairing.lines[0] == "Laptop is busy."
    advance(laptop, 11)
    assert not laptop.call(lambda: laptop.requests.backing_off())


@slow
def test_a_copy_of_the_folder_elsewhere_here_isnt_paired(make, tmp_path):
    """A8.9, the S1 review's note: the paired folder copied whole to a second place on this
    computer carries cluster.json naming this computer and its key, but it isn't paired there."""
    import shutil

    studio, laptop = two_paired(make, tmp_path)
    original = laptop._root
    copy_root = tmp_path / "Laptop" / "copy"
    # sync's probe comes and goes while it is copied
    shutil.copytree(original.root, copy_root, ignore=shutil.ignore_patterns("probe"))
    laptop.close()
    # A2.9: a second copy keeps its id and gets an index of its own
    second = Folder(str(copy_root), str(tmp_path / "Laptop" / "roots"), index="its-own-index")
    copy = make("Laptop", second, settings=tmp_path / "Laptop" / "settings")
    assert wait_until(lambda: copy.state().port is not None)
    assert copy.state().cluster is None and copy.state().notice is None
    assert copy.call(lambda: copy.records) is None
    copy.close()
    back = make("Laptop", Folder(original.root, original.roots_base, index=LIB),
                settings=tmp_path / "Laptop" / "settings")  # fmt: skip
    assert wait_until(lambda: back.state().cluster is not None and back.state().cluster.paired)


@slow
def test_a_removed_computer_makes_a_new_key_before_it_pairs_again(make, tmp_path):
    """A8.4, A8.9, R20.9, decision 4: Laptop, unpaired by Studio and told, presses Find computers,
    which makes no key (the review of S3, finding 13: it made one); Pair on Studio's line sets its
    key aside as a removed key and makes a new one, under which it pairs again (its old removal
    never catching the new pairing)."""
    studio, laptop = two_paired(make, tmp_path)
    studio.unpair(IDS["Laptop"])
    assert advancing(lambda: laptop.state().notice is not None, studio, laptop)
    new = keys.key_from_seed(bytes([42]) * 32)
    laptop._new_key = lambda: new
    laptop.add_address("127.0.0.1", port_of(studio))
    found(laptop, "Studio")
    assert laptop.call(lambda: laptop.state().fingerprint) == FPS["Laptop"]  # Find: no new key
    laptop.pair(FPS["Studio"])
    newfp = keys.fingerprint(new.public)
    assert wait_until(lambda: laptop.state().fingerprint == newfp)
    aside = tmp_path / "Laptop" / "settings" / store.REMOVED_KEY.format(FPS["Laptop"][:16])
    assert keys.key_from_pem(aside.read_bytes()).public == KEYS["Laptop"].public
    words_on_both(laptop, studio)
    laptop.answer(PAIR)
    studio.answer(PAIR)
    assert wait_until(lambda: laptop.state().cluster is not None and laptop.state().cluster.paired)
    assert laptop.state().notice is None
    member = on_disk(studio).records.work_out().member(IDS["Laptop"])
    assert member.fingerprint == newfp


@slow
def test_the_picked_computers_call_back_takes_the_panels_place(make, tmp_path):
    """A8.8: Laptop's panel is on Studio when Studio's call comes: kept in the panel's place
    (Studio's id is the lower), Laptop's own call dropped, one pairing on both."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    laptop.call(lambda: laptop._answers.update(
        {"x": pairing.Answer("Studio", "127.0.0.1", 9, FPS["Studio"], True)}
    ))  # fmt: skip  # a stale answer: the panel's own call reaches no one
    laptop.pair(FPS["Studio"])
    assert wait_until(lambda: stage(laptop) == "ended")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    assert wait_until(lambda: stage(laptop) == "words" and stage(studio) == "words")
    assert laptop.state().pairing.words == studio.state().pairing.words
    assert laptop.state().request is None
    laptop.answer(PAIR)
    studio.answer(PAIR)
    assert wait_until(lambda: stage(laptop) == "paired" and stage(studio) == "paired")


@slow
def test_a_copy_whose_cluster_json_is_newer_doesnt_pair(make, tmp_path):
    """A2.10: a newer MusiKata's cluster.json is read, never written, so this copy can't keep a
    pairing: a call to pair is refused and its own Pair says why."""
    folder = music(tmp_path, "Laptop", songs=["b.mp3"])
    path = store.cluster_path(folder.root)
    (tmp_path / "Laptop" / "music" / ".musikata" / "sync").mkdir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 2, "records": []}, f)
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop", folder)
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines == ("Couldn't pair with Laptop.", "Nothing changed.")
    laptop.pair(FPS["Studio"])
    assert wait_until(lambda: "pairing can't start" in laptop.state().error)
    assert laptop.state().pairing is None


@slow
def test_a_folders_file_that_cant_be_written_keeps_nothing(make, tmp_path, monkeypatch):
    """A8.8: what the introducer keeps is written before it is sent; when it can't be, nothing
    is sent and its panel says it couldn't pair."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    monkeypatch.setattr(store, "save_folders", lambda folder, marks: False)
    pair_flow = (studio, laptop)
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    studio.pair(FPS["Laptop"])
    words_on_both(*pair_flow)
    studio.answer(PAIR)
    laptop.answer(PAIR)
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines == ("Couldn't pair with Laptop.", "Nothing changed.")
    assert studio.state().cluster.problem == "sync-folders.json couldn't be written"
    assert on_disk(studio).records is None and on_disk(laptop).records is None
    assert laptop._root.library() != LIB


@slow
def test_unpair_asked_of_a_copy_not_paired_or_a_stranger_says_why(make, tmp_path):
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: "isn't paired" in studio.state().error)
    studio2, laptop = two_paired(make, tmp_path / "two")
    studio2.unpair(IDS["Media"])
    assert wait_until(lambda: "isn't in this library's cluster" in studio2.state().error)


def test_a_root_folders_size_is_its_songs_in_the_index_and_its_disks_room(tmp_path):
    import sqlite3

    folder = music(tmp_path, "Studio", LIB)
    plain = RootFolder(folder.root, folder.roots_base)
    assert plain.size() == 0  # no index yet
    index = tmp_path / "Studio" / "roots" / LIB
    index.mkdir(parents=True)
    c = sqlite3.connect(index / "musikata.db")
    c.execute("CREATE TABLE song (path TEXT, size INTEGER)")
    c.executemany("INSERT INTO song VALUES (?, ?)", [("a", 5), ("b", 7)])
    c.commit()
    c.close()
    assert plain.size() == 12
    total, free = plain.disk()
    assert total >= free > 0
    assert plain.index() == LIB and RootFolder(folder.root, "", index="k").index() == "k"
    assert not plain.empty()  # no file now, but its index lists songs


def test_a_root_whose_index_still_lists_songs_isnt_empty(tmp_path):
    """The review of S3, finding 1's guard: a folder holding nothing the scan counts now, whose
    index still lists songs (gone since its last scan, or behind a link that can't be listed as
    it was), isn't taken as new; an index that can't be read counts as listing them."""
    import sqlite3

    folder = music(tmp_path, "Studio", LIB)
    plain = RootFolder(folder.root, folder.roots_base)
    assert plain.empty()
    index = tmp_path / "Studio" / "roots" / LIB
    index.mkdir(parents=True)
    c = sqlite3.connect(index / "musikata.db")
    c.execute("CREATE TABLE song (path TEXT, size INTEGER)")
    c.commit()
    assert plain.empty()  # an index with no songs
    c.execute("INSERT INTO song VALUES ('Albums/a.flac', 5)")
    c.commit()
    c.close()
    assert not plain.empty()
    (index / "musikata.db").write_bytes(b"not a database")
    assert not plain.empty()
    assert plain.size() is None  # can't be read: not 0 (the review of S3, finding 9)


def test_a_root_folders_size_while_its_first_scan_runs_is_the_scans_walks(tmp_path):
    """R2.1, R20.11, A8.8: a folder chosen at the first start is paired while its first scan
    runs, the index holding only what it has read so far; until that scan ends, the size is the
    songs the scan's walk finds (R2.2's kinds, R2.3.1's skips), and after it, the index's."""
    folder = music(tmp_path, "Studio", LIB, ["a.mp3", "b.flac"])
    root = tmp_path / "Studio" / "music"
    (root / "notes.txt").write_bytes(b"not a song")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "c.mp3").write_bytes(b"hidden song")
    (root / "Skipped").mkdir()
    (root / "Skipped" / "d.mp3").write_bytes(b"a song skipped")
    done = []
    scanning = RootFolder(
        folder.root, folder.roots_base, skip=["Skipped"], scanned=lambda: bool(done)
    )
    assert scanning.size() == 8 and not scanning.empty()  # "song" twice; the index has none
    done.append(1)
    assert scanning.size() == 0  # the scan ended: the index's, which this test never filled


@slow
def test_a_pick_here_drops_a_request_open_from_elsewhere(make, tmp_path):
    """A8.8: Laptop shows Studio's request when its user picks Media: the request goes, Studio's
    panel saying Laptop is busy, and Laptop's own pairing goes on."""
    studio = make("Studio", music(tmp_path, "Studio", LIB, ["a.mp3"]))
    laptop = make("Laptop")
    media = make("Media")
    studio.add_address("127.0.0.1", port_of(laptop))
    found(studio, "Laptop")
    laptop.add_address("127.0.0.1", port_of(media))
    found(laptop, "Media")
    studio.pair(FPS["Laptop"])
    words_on_both(studio, laptop)
    laptop.pair(FPS["Media"])
    assert wait_until(lambda: stage(studio) == "ended")
    assert studio.state().pairing.lines[0] == "Laptop is busy."
    assert wait_until(lambda: laptop.state().request is None)
    assert wait_until(lambda: stage(laptop) == "words")


@slow
def test_a_lone_copy_joining_another_cluster_keeps_the_one_it_left_aside(make, tmp_path):
    """A8.9: Studio, alone after unpairing Laptop (away), joins Media's cluster with others in
    it; the cluster it left is kept aside under its key there, for the removal it still owes."""
    studio, laptop = two_paired(make, tmp_path)
    laptop.set_on(False)
    studio.unpair(IDS["Laptop"])
    assert wait_until(lambda: studio.state().cluster.owed == 1)
    left = on_disk(studio).records.cluster
    media = make("Media", music(tmp_path, "Media", LIB, ["m.mp3"]))
    other = make("Other")
    pair_by_address(media, other, "Media", "Other")
    media.answer(CLOSE)  # its panel let go of: a request may come
    assert wait_until(lambda: media.state().pairing is None)
    studio.add_address("127.0.0.1", port_of(media))
    found(studio, "Media")
    studio.pair(FPS["Media"])
    paired(studio, media)
    kept = on_disk(studio)
    assert kept.records.cluster != left
    assert [(a.records.cluster, a.key) for a in kept.aside] == [(left, FPS["Studio"])]
    assert studio.state().cluster.owed == 1
