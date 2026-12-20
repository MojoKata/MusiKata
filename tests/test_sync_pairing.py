"""Pairing (src/musikata_core/sync/pairing.py; A8.8, R20.10, R20.11): the words from fixed keys
and numbers, every word reachable, the list itself; commit then reveal, against every message out
of step, malformed, replayed, and a machine in the middle whatever numbers it picks; each side's
steps with Pair pressed on one side, the other, both at once, Cancel, the minute; the outcome
table, row by row and every pair of standings by every pair of folders; the connection cut at
every step; this computer's requests (busy, Cancel's 30 minutes, the minute, Find computers,
crossing pairings); the texts the panel and the request show; and two sessions piped through a
whole pairing per outcome.

Why: pairing is where a stranger becomes a member. A word made from a field the other chose, a
reveal taken before its commit, or a record written before both pressed Pair would let a machine in
the middle in, or change a computer that only said no (testing.md, "Shapes": `sync.pairing`)."""

import hashlib
import itertools
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from musikata_core.sync import cluster, keys, pairing, room, session, wire
from musikata_core.sync.pairing import (
    BUSY,
    CANCELED,
    CROSSED,
    INSTEAD,
    PAIRED,
    SHOW,
    UNANSWERED,
    WORDS,
    Ending,
    Facts,
    Kind,
    Outcome,
    Pairing,
    Requests,
    Stage,
    outcome,
)
from musikata_core.sync.session import Closed, Me, PairingBegun, Role, Session

T0 = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
A_KEY = keys.key_from_seed(b"\x01" * 32)  # the caller's (Laptop)
B_KEY = keys.key_from_seed(b"\x02" * 32)  # the listener's (Desktop)
M_KEY = keys.key_from_seed(b"\x0d" * 32)  # a machine in the middle's
C_KEY = keys.key_from_seed(b"\x03" * 32)
A_ID = "a1a1a1a1-0000-4000-8000-000000000001"
B_ID = "b2b2b2b2-0000-4000-8000-000000000002"
C_ID = "c3c3c3c3-0000-4000-8000-000000000003"
M_ID = "d4d4d4d4-0000-4000-8000-000000000004"
LIB_A = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
LIB_B = "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c"
GB = room.GB
TB = 1000 * GB
NA, NB = b"\x11" * 32, b"\x22" * 32
UNWRITTEN = "Nothing was written."
SIZES = "212 GB needed, 180 GB free"
NOTHING = "Nothing changed."
CLUSTERS = pairing.ANOTHER_CLUSTER
WORD_LIST_SHA256 = "8f5ca830b8bffb6fe39c9736c024a00a6a6411adb3f83a9be8bfeeb6e067ae69"


def fp(key):
    return keys.fingerprint(key.public)


class Clock:
    def __init__(self):
        self.mono, self.wall = 1000.0, T0

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.mono += seconds
        self.wall += timedelta(seconds=seconds)


def facts(computer, library=LIB_A, cluster=None, empty=False, size=212 * GB, disk=2 * TB,
          free=TB, former=None, alone=False, songs=0):  # fmt: skip
    return Facts(computer, library, cluster, empty, size, disk, free, former, alone=alone,
                 songs=songs)  # fmt: skip


def numbers(*values):
    """random() giving these numbers in turn."""
    it = iter(values)
    return lambda n: next(it)


# ---------- the word list, commit and the words


def test_the_list_is_effs_short_list_1_its_1296_words_distinct():
    """Shapes: the list 1,296 distinct words, the file as the EFF publishes it (its SHA-256, line
    ends aside: a checkout may write CRLF)."""
    data = (pairing.resources.files("musikata_core.sync") / pairing.WORD_LIST).read_bytes()
    assert hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() == WORD_LIST_SHA256
    listed = pairing.word_list()
    assert len(listed) == len(set(listed)) == 1296
    assert listed[:3] == ("acid", "acorn", "acre") and listed[-1] == "zoom"
    assert all(w == w.strip() and w.replace("-", "").isalpha() for w in listed)  # yo-yo


def test_the_commit_and_the_words_from_fixed_keys_and_numbers():
    """Shapes: vectors, so any change to how they are made fails; each worked out again here from
    A8.8's words."""
    commit = pairing.commitment(NA, A_KEY.public, B_KEY.public)
    assert commit.hex() == "fb59f437b4d3dd4cc4240980be67a7a492b148616e65416f5d4dc0232d119ce5"
    assert (
        commit
        == hashlib.sha256(b"musikata-pair-commit-1" + NA + A_KEY.public + B_KEY.public).digest()
    )
    assert pairing.words(A_KEY.public, B_KEY.public, NA, NB) == ("ivy", "mate", "pull")
    assert pairing.words(A_KEY.public, B_KEY.public, bytes(32), bytes(32)) == (
        "skies",
        "swim",
        "shirt",
    )
    # the order is the caller's then the listener's: swapping them is other words
    assert pairing.words(B_KEY.public, A_KEY.public, NA, NB) == ("ebay", "snarl", "sheep")
    digest = hashlib.sha256(
        b"musikata-pair-words-1" + A_KEY.public + B_KEY.public + NA + NB
    ).digest()
    n = int.from_bytes(digest[:8], "big") % 1296**3
    listed = pairing.word_list()
    assert pairing.words(A_KEY.public, B_KEY.public, NA, NB) == (
        listed[n // 1296**2], listed[n // 1296 % 1296], listed[n % 1296]
    )  # fmt: skip


def test_every_word_is_reachable_in_every_place():
    """Shapes: every word of the list reachable, in each of the three places: the number's digits
    in base 1,296 cover the list, and the 8 bytes cover every number below 1,296³."""
    listed = pairing.word_list()
    for w in range(1296):
        assert pairing.words_of(w * (1296**2 + 1296 + 1)) == (listed[w],) * 3
    assert pairing.words_of(0) == ("acid",) * 3
    assert pairing.words_of(1296**3 - 1) == ("zoom",) * 3
    assert 2**64 > 1296**3
    for bad in (-1, 1296**3):
        with pytest.raises(ValueError):
            pairing.words_of(bad)


# ---------- two pairings wired to each other, no session


class Duo:
    """A caller's pairing and a listener's, each message handed to the other as it is said."""

    def __init__(
        self, a_facts=None, b_facts=None, a_records=None, b_records=None, a_numbers=(NA,),
        b_numbers=(NB,), requests=None, a_key=A_KEY, b_key=B_KEY,
    ):  # fmt: skip
        self.clock = {"a": Clock(), "b": Clock()}
        self.keys = {"a": a_key, "b": b_key}
        self.p = {
            "a": Pairing(
                Me(A_ID, "Laptop", a_key), self.clock["a"],
                lambda: a_facts or facts(A_ID, empty=True, size=0),
                lambda: a_records, random=numbers(*a_numbers),
            ),
            "b": Pairing(
                Me(B_ID, "Desktop", b_key), self.clock["b"],
                lambda: b_facts or facts(B_ID), lambda: b_records,
                requests=requests, address="192.168.1.41", random=numbers(*b_numbers),
            ),
        }  # fmt: skip
        self.said = {"a": [], "b": []}
        self.byes = set()
        self.cut = None  # a function of the message: True cuts the connection before it

    @property
    def a(self):
        return self.p["a"]

    @property
    def b(self):
        return self.p["b"]

    def begin(self):
        b_out = self.b.begin(False, self.keys["b"], self.keys["a"].public, A_ID)
        a_out = self.a.begin(True, self.keys["a"], self.keys["b"].public, None)
        self.deliver("a", a_out, also=("b", b_out))  # both commits on their way at once
        return self

    def deliver(self, side, messages, also=None):
        """What a side said, delivered in order each way (TCP's): once a side's pairing is over its
        bye follows what it said last, and it reads nothing more, as its session closes."""
        queue = [(side, m) for m in messages]
        self._bye(side, queue)
        if also is not None:
            queue += [(also[0], m) for m in also[1]]
            self._bye(also[0], queue)
        while queue:
            frm, m = queue.pop(0)
            to = "b" if frm == "a" else "a"
            if m is BYE:
                self.p[to].closed(self.p[frm].ended, True, self.p[frm].farewell)
                self._bye(to, queue)
                continue
            self.said[frm].append(m)
            if self.cut is not None and self.cut(m):
                self.cut = None
                queue.clear()
                for s in "ab":
                    self.p[s].closed(session.LOST, False)
                return
            if self.p[to].ended is not None:
                continue  # its session closed: nothing more is read
            queue += [(to, out) for out in self.p[to].receive(m)]
            self._bye(to, queue)

    def _bye(self, side, queue):
        if self.p[side].ended is not None and side not in self.byes:
            self.byes.add(side)
            queue.append((side, BYE))

    def press(self, side):
        self.p[side].pair()
        self.deliver(side, self.p[side].tick())
        return self

    def types(self, side):
        return [m["type"] for m in self.said[side]]


BYE = object()  # a side's last word: its session's bye


def test_both_sides_show_the_same_words_from_the_keys_proved_and_both_numbers():
    duo = Duo().begin()
    assert duo.a.stage is duo.b.stage is Stage.WORDS
    assert duo.a.words == duo.b.words == pairing.words(A_KEY.public, B_KEY.public, NA, NB)
    # names swapped first: nothing but the display name before the words (R20.10)
    assert duo.a.other_name == "Desktop" and duo.b.other_name == "Laptop"
    assert duo.types("a") == ["commit", "reveal"] and duo.types("b") == ["commit", "reveal"]
    said = repr(duo.said)
    assert LIB_A not in said and A_ID not in said and B_ID not in said


def test_pair_on_one_side_only_waits_and_on_both_pairs():
    """Shapes: Pair pressed on one side only (waiting; nothing said of the library), then both."""
    duo = Duo().begin().press("a")
    assert duo.a.stage is Stage.WAITING and duo.b.stage is Stage.WORDS and duo.b.they_pressed
    assert duo.types("a")[-1] == "confirm" and LIB_A not in repr(duo.said)
    duo.press("b")
    assert duo.a.stage is duo.b.stage is Stage.PAIRED
    assert duo.a.ended == duo.b.ended == PAIRED


@pytest.mark.parametrize("first", ["a", "b"])
def test_pair_pressed_on_both_at_once_crosses_cleanly(first):
    """Shapes: Pair pressed on both at once: each confirm queued before the other's arrives, its
    facts after its own confirm."""
    duo = Duo().begin()
    other = "b" if first == "a" else "a"
    duo.p[first].pair()
    duo.p[other].pair()  # both pressed before either tick sends its confirm
    duo.deliver(first, duo.p[first].tick())
    duo.deliver(other, duo.p[other].tick())
    assert duo.a.stage is duo.b.stage is Stage.PAIRED
    for side in "ab":
        types = duo.types(side)
        assert types.index("confirm") < types.index("facts")


def test_pair_pressed_twice_or_before_the_words_does_nothing():
    duo = Duo()
    duo.a.pair()  # not begun
    assert duo.a.tick() == []
    duo.begin()
    duo.a.pair()
    duo.a.pair()
    assert [m["type"] for m in duo.a.tick()] == ["confirm"]


def test_the_newcomer_takes_the_introducers_records_and_the_introducer_its_name():
    duo = Duo().begin().press("a").press("b")
    a, b = duo.a, duo.b
    assert a.outcome == Outcome(Kind.JOIN, False, True, True, LIB_A, 212 * GB, TB)
    assert b.records.fingerprints == a.records.fingerprints
    view = a.records.work_out()
    assert [(m.computer, m.name) for m in view.members] == [(B_ID, "Desktop"), (A_ID, "Laptop")]
    assert view.library == LIB_A and view.cluster == a.records.cluster
    assert {r.kind for r in a.records} == {"founding", "introduction", "name"}
    assert duo.types("b") == ["commit", "reveal", "confirm", "facts", "records"]
    assert duo.types("a") == ["commit", "reveal", "confirm", "facts", "joined"]
    assert a.fills_here and not b.fills_here


# ---------- the outcome table


def standing(which, side):
    """A side's cluster for a pair of standings."""
    return {
        "one": "c" * 64,
        "two": ("c" if side == "a" else "d") * 64,
        "caller": "c" * 64 if side == "a" else None,
        "listener": "c" * 64 if side == "b" else None,
        "neither": None,
    }[which]


FOLDERS = {"empty": (True, LIB_A), "this": (False, LIB_A), "another": (False, LIB_B)}


def expected(standings, a, b):
    """A8.8's table, row by row, as the requirement words it, over the two facts: the outcome's
    kind and who introduces ("a" the caller, "b" the listener)."""
    if standings == "one":
        return Kind.ALREADY, None
    if standings == "two":
        return Kind.ANOTHER_CLUSTER, None
    if standings in ("caller", "listener"):
        intro, newcomer = (a, b) if standings == "caller" else (b, a)
        side = "a" if standings == "caller" else "b"
        return Kind.JOIN, side
    # neither: the one holding a library founds; both empty, or one library on both, the caller
    if a.empty != b.empty:
        return Kind.JOIN, "b" if a.empty else "a"
    return Kind.JOIN, "a"


@pytest.mark.parametrize(
    ("standings", "fa", "fb"),
    list(itertools.product(["one", "two", "caller", "listener", "neither"], FOLDERS, FOLDERS)),
)
def test_every_pair_of_standings_by_every_pair_of_folders(standings, fa, fb):
    """Shapes: the facts, every pair of standings (both in one cluster, in two, one in a cluster
    and one in none, neither) by every pair of folders (empty, holding this library, holding
    another), each to its row of the table."""
    (ea, la), (eb, lb) = FOLDERS[fa], FOLDERS[fb]
    if fa == fb == "another":
        lb = "9" + LIB_B[1:]  # each holding a library of its own
    a = replace(facts(A_ID, la, standing(standings, "a"), ea), holds=True)
    b = replace(facts(B_ID, lb, standing(standings, "b"), eb), holds=True)
    got = outcome(a, b)
    kind, intro = expected(standings, a, b)
    assert got.kind is kind
    if intro is not None:
        assert got.caller_introduces is (intro == "a")
        assert got.founds is (standings == "neither")
        assert got.library == (la if intro == "a" else lb)
        assert got.fills is (eb if intro == "a" else ea)
        # a folder holding another library combines the two (R20.22), and takes the id as an
        # empty one does
        newcomer_empty, differ = (eb if intro == "a" else ea), la != lb
        assert got.combines is (differ and not newcomer_empty)
        assert got.takes is (newcomer_empty or differ)


def test_the_outcome_rows_named():
    """Shapes: each row of the table, named; both empty keeps the caller's library id."""
    c = "c" * 64
    # both empty, neither paired: the caller founds; its library kept; the room checked on B
    both = outcome(facts(A_ID, LIB_A, empty=True, size=0), facts(B_ID, LIB_B, empty=True, size=0))
    assert both == Outcome(Kind.JOIN, True, True, True, LIB_A, 0, TB)
    # a copy in a cluster keeps its library and introduces, even an empty one
    kept = outcome(facts(A_ID, LIB_A, empty=True, size=0), facts(B_ID, LIB_A, c))
    assert (kept.kind, kept.caller_introduces, kept.founds) == (Kind.JOIN, False, False)
    # re-key in place: the newcomer out of this very cluster (its id kept, a new key)
    again = outcome(facts(A_ID, LIB_A, former=c), facts(B_ID, LIB_A, c))
    assert (again.kind, again.caller_introduces, again.fills) == (Kind.REKEY, False, False)
    other = outcome(facts(A_ID, LIB_A, former="e" * 64), facts(B_ID, LIB_A, c))
    assert other.kind is Kind.JOIN
    # no room on the empty newcomer: both sizes
    full = outcome(facts(A_ID, LIB_A, c, size=212 * GB), facts(B_ID, empty=True, free=180 * GB))
    assert full == Outcome(Kind.NO_ROOM, True, needed=212 * GB, free=180 * GB)
    assert full.kind.ends and not Kind.JOIN.ends and not Kind.ALREADY.ends
    # one computer id on both sides: never paired with itself
    assert outcome(facts(A_ID), facts(A_ID)).kind is Kind.THIS_COMPUTER


@pytest.mark.parametrize(
    ("free", "fits"),
    [(212 * GB + 5 * GB, True), (212 * GB + 5 * GB + 1, True), (212 * GB + 5 * GB - 1, False)],
)
def test_the_room_at_a_byte_above_and_a_byte_below_the_floor(free, fits):
    """Shapes: the room at, a byte above and a byte below the floor (5 GB on a 2 TB disk)."""
    got = outcome(facts(A_ID, size=212 * GB), facts(B_ID, empty=True, disk=2 * TB, free=free))
    assert (got.kind is Kind.JOIN) is fits
    assert got.kind is (Kind.JOIN if fits else Kind.NO_ROOM)


# ---------- out of step, malformed, replayed


def test_a_reveal_not_matching_its_commit_ends_with_the_words_not_matching():
    duo = Duo()
    duo.b.begin(False, B_KEY, A_KEY.public, A_ID)
    duo.b.receive(
        wire.Commit("Laptop", pairing.commitment(NA, A_KEY.public, B_KEY.public)).to_wire()
    )
    duo.b.receive(wire.Reveal(b"\x12" * 32).to_wire())
    assert duo.b.ended == WORDS and duo.b.words is None
    assert pairing.ended_text(duo.b.ending, "Laptop") == (
        "The words didn't match", "Nothing changed. Pair again for new words.",
    )  # fmt: skip


def test_a_reveal_replayed_from_another_attempt_is_refused():
    """Shapes: each attempt uses new numbers, so a commit and reveal from an earlier attempt fail
    against this attempt's commit; and a commit copied from the other side (its keys the other
    way round) fails too."""
    first = Duo().begin()
    old_commit, old_reveal = first.said["a"][0], first.said["a"][1]
    second = Duo(a_numbers=(b"\x33" * 32,))
    second.b.begin(False, B_KEY, A_KEY.public, A_ID)
    second.b.receive(second.a.begin(True, A_KEY, B_KEY.public, None)[0])  # this attempt's commit
    assert second.b.receive(old_reveal) == [] and second.b.ended == WORDS
    # a commit copied back from the listener's own: its keys the other way round
    mirror = Duo()
    mirror.b.begin(False, B_KEY, A_KEY.public, A_ID)
    mine = pairing.commitment(NB, B_KEY.public, A_KEY.public)
    mirror.b.receive(wire.Commit("Laptop", mine).to_wire())
    mirror.b.receive(wire.Reveal(NB).to_wire())
    assert mirror.b.ended == WORDS
    assert old_commit["type"] == "commit"


STAGES = ["begun", "committed", "words", "waiting", "exchanging", "paired"]


def at_stage(stage, side="a"):
    """A duo whose side under test (the caller "a", or the listener "b") is at this stage, the
    other answering; at "exchanging" the other introduces, from a cluster, so the side under test
    waits for the other's facts, then its records."""
    duo = Duo()
    me, them = duo.p[side], duo.p["b" if side == "a" else "a"]
    calling = side == "a"
    own, other = (A_KEY, B_KEY) if calling else (B_KEY, A_KEY)
    if stage in ("begun", "committed"):
        me.begin(calling, own, other.public, None if calling else A_ID)
        if stage == "committed":
            me.receive(good("commit", side))
        return duo
    duo.begin()
    if stage in ("waiting", "exchanging"):
        them._facts = lambda: good_facts(side)  # it introduces, from a cluster
        me.pair()
        me.tick()
    if stage == "exchanging":
        me.receive(wire.Confirm().to_wire())
    elif stage == "paired":
        duo.press("a").press("b")
    return duo


def good_facts(side):
    """The other side's facts, in a cluster: it introduces the side under test."""
    return facts(B_ID if side == "a" else A_ID, LIB_A, "c" * 64)


def good(kind, side="a"):
    """A message of this kind as the other side would send it to the side under test."""
    name, number, key, own = (
        ("Desktop", NB, B_KEY, A_KEY) if side == "a" else ("Laptop", NA, A_KEY, B_KEY)
    )
    return {
        "commit": wire.Commit(name, pairing.commitment(number, key.public, own.public)).to_wire(),
        "reveal": wire.Reveal(number).to_wire(),
        "confirm": wire.Confirm().to_wire(),
        "facts": good_facts(side).to_wire(),
        "combine": wire.Combine().to_wire(),
        "records": wire.Records(records=()).to_wire(),
        "joined": {"type": "joined", "name": {}},
    }[kind]


# which of the listener's messages the caller takes at each stage: the rest are out of step
TAKEN = {
    "begun": {"commit"},
    "committed": {"reveal"},
    "words": {"confirm"},
    "waiting": {"confirm"},
    "exchanging": {"facts"},
    "paired": set(),
}


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize(
    ("stage", "kind"), list(itertools.product(STAGES, sorted(wire.PAIRING_KINDS)))
)
def test_every_message_at_every_step_and_twice(stage, kind, side):
    """Shapes: each of `commit`, `reveal`, `confirm`, `facts`, `records` and `joined` at every
    step on both sides, and twice: taken only at its own step, once; anything else ends the pairing
    out of step (a reveal before the commit, a commit twice, facts before both confirms, records
    sent to the introducer, joined to the newcomer), and nothing is written."""
    duo = at_stage(stage, side)
    me = duo.p[side]
    me.receive(good(kind, side))
    if stage == "paired":
        assert me.stage is Stage.PAIRED  # nothing more is read
        return
    if kind in TAKEN[stage]:
        assert me.ended != session.OUT_OF_STEP
        me.receive(good(kind, side))  # twice
    assert me.ended == session.OUT_OF_STEP, (stage, me.ending)
    assert me.records is None


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("reason", [CANCELED, session.LOST, "a reason from a newer version"])
def test_a_bye_at_every_step_on_both_sides_ends_it_and_writes_nothing(stage, side, reason):
    """Shapes: `bye` (the session's close, told to the pairing) at every step on both sides: the
    pairing ends with the other's reason, writing nothing; once paired, it stays paired."""
    duo = at_stage(stage, side)
    me = duo.p[side]
    me.closed(reason, True)
    if stage == "paired":
        assert me.ended == PAIRED
        return
    assert me.ending.reason == reason and me.ending.by_other and me.records is None
    assert me.deadline is None and me.tick() == [] and me.receive(good("commit", side)) == []


@pytest.mark.parametrize("kind", sorted(wire.PAIRING_KINDS))
@pytest.mark.parametrize("change", ["missing", "null", "other type", "unknown field"])
def test_a_field_missing_null_of_another_type_or_unknown(kind, change):
    """Shapes: a field missing, `null` or of another type ends the pairing malformed; a field it
    doesn't know is passed by."""
    message = dict(good(kind))
    fields = [k for k in message if k != "type"]
    taken_at = {"commit": "begun", "reveal": "committed", "confirm": "words"}
    duo = at_stage(taken_at.get(kind, "exchanging"))
    if change == "unknown field":
        message["newer"] = [1, {"x": None}]
    elif not fields:  # confirm has none: a field it doesn't know is all there is to change
        message["newer"] = None
    else:
        name = fields[0]
        if change == "missing":
            del message[name]
        else:
            message[name] = None if change == "null" else [message[name]]
    duo.a.receive(message)
    if change == "unknown field" or not fields:
        assert duo.a.ended != session.MALFORMED
    else:
        assert duo.a.ended == session.MALFORMED and duo.a.ending.detail


def test_facts_of_sizes_past_2_53_or_negative_or_another_computer_are_refused():
    """Shapes: sizes of 0, past 2^53 and negative (refused); facts naming another computer than
    the caller's proof."""
    assert wire.Facts.parse({**good("facts"), "size": 0}).size == 0
    for bad in (2**53 + 1, -1, 1.5, "1", True):
        with pytest.raises(wire.MessageError):
            wire.Facts.parse({**good("facts"), "size": bad})
    with pytest.raises(wire.MessageError):
        wire.Facts.parse({**good("facts"), "empty": 1})
    duo = Duo().begin().press("b")
    duo.b.pair()
    duo.b.tick()
    duo.b.receive(wire.Confirm().to_wire())
    duo.b.receive(facts(C_ID).to_wire())  # the caller proved A_ID
    assert duo.b.ended == session.MALFORMED and "another computer" in duo.b.ending.detail


def test_a_message_not_of_pairings_kinds_is_refused_by_parse_pairing():
    with pytest.raises(wire.MessageError):
        wire.parse_pairing({"type": "hello"})
    assert wire.parse_pairing(good("records")) == wire.Records(None, ())


@given(st.lists(st.sampled_from(sorted(wire.PAIRING_KINDS)), max_size=8), st.sampled_from(STAGES))
def test_any_sequence_of_messages_writes_nothing_but_by_the_steps_in_order(sequence, stage):
    """Shapes: any sequence of messages (a property): never a record kept but by a pairing's own
    steps in order; never an exception."""
    duo = at_stage(stage)
    for kind in sequence:
        duo.a.receive(good(kind))
    if stage != "paired":
        # the caller is the newcomer here: a record only once it is paired, and only then
        assert duo.a.records is None or duo.a.stage is Stage.PAIRED


# ---------- a machine in the middle


@given(st.binary(min_size=32, max_size=32), st.binary(min_size=32, max_size=32),
       st.binary(min_size=32, max_size=32), st.binary(min_size=32, max_size=32))  # fmt: skip
def test_a_machine_in_the_middle_gets_other_words_on_each_side(na, nb, m1, m2):
    """Shapes: a machine in the middle with keys of its own on both sides, whatever numbers it
    picks (a property): it must commit before it sees either number, so A's words (A's key and
    M's) and B's (M's and B's) differ, but by a chance of one in 2.2 billion."""
    a = Pairing(Me(A_ID, "Laptop", A_KEY), Clock(), lambda: facts(A_ID), random=numbers(na))
    b = Pairing(Me(B_ID, "Desktop", B_KEY), Clock(), lambda: facts(B_ID), random=numbers(nb))
    to_b = a.begin(True, A_KEY, M_KEY.public, None)[0]  # A called "B": TLS showed M's key
    to_a = b.begin(False, B_KEY, M_KEY.public, A_ID)[0]  # B was called by "A": M proved its key
    # M commits to each side first, as it must, then reads their reveals
    a.receive(wire.Commit("Desktop", pairing.commitment(m1, M_KEY.public, A_KEY.public)).to_wire())
    b.receive(wire.Commit("Laptop", pairing.commitment(m2, M_KEY.public, B_KEY.public)).to_wire())
    a.receive(wire.Reveal(m1).to_wire())
    b.receive(wire.Reveal(m2).to_wire())
    assert a.words == pairing.words(A_KEY.public, M_KEY.public, na, m1)
    assert b.words == pairing.words(M_KEY.public, B_KEY.public, m2, nb)
    assert a.words != b.words
    # and passing a side's own commit on to the other fails its reveal: the keys are in it
    c = Pairing(Me(B_ID, "Desktop", B_KEY), Clock(), lambda: facts(B_ID), random=numbers(nb))
    c.begin(False, B_KEY, A_KEY.public, A_ID)
    c.receive(to_b)  # A's commit was to M's key, not B's
    c.receive(wire.Reveal(na).to_wire())
    assert c.ended == WORDS
    assert to_a["type"] == "commit"


# ---------- the minute, Cancel, the connection cut


@pytest.mark.parametrize(("after", "ended"), [(59.0, None), (61.0, UNANSWERED)])
def test_a_request_unanswered_for_59_and_61_seconds(after, ended):
    """Shapes: a request unanswered for 59 seconds stays, for 61 it closes; the panel that pressed
    Pair says "Desktop didn't answer", the request that never pressed it just closes."""
    duo = Duo().begin().press("a")
    duo.clock["a"].advance(after)
    duo.clock["b"].advance(after)
    assert duo.a.deadline == 1060.0
    duo.deliver("a", duo.a.tick())
    assert duo.a.ended == ended
    if ended:
        assert duo.b.ending.by_other and duo.b.ending.reason == UNANSWERED
        assert pairing.ended_text(duo.a.ending, "Desktop") == (
            "Desktop didn't answer",
            "Nothing changed.",
        )
        assert pairing.ended_text(duo.b.ending, "Laptop") is None  # it was the one not answering


def test_the_exchange_has_its_own_minute():
    """After both confirmed, a new minute for the facts and the records: an introducer that never
    sends them ends it ("Couldn't reach"), one whose records never let this side in, as bad."""
    duo = at_stage("exchanging")
    duo.clock["a"].advance(59.0)
    duo.a.tick()
    assert duo.a.ended is None
    duo.clock["a"].advance(2.0)
    duo.a.tick()
    assert duo.a.ended == session.TIMED_OUT
    assert pairing.ended_text(duo.a.ending, "Desktop") == (
        "Couldn't reach Desktop.",
        "Press Find computers there.",
    )
    duo = at_stage("exchanging")
    duo.a.receive(good("facts"))
    duo.a.receive(wire.Records(records=({"kind": "founding"},)).to_wire())
    duo.clock["a"].advance(61.0)
    duo.a.tick()
    assert duo.a.ended == pairing.BAD_RECORDS


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize("stage", ["words", "waiting"])
def test_cancel_from_either_side_ends_both(side, stage):
    duo = Duo().begin()
    if stage == "waiting":
        duo.press("b" if side == "a" else "a")
    duo.p[side].cancel()
    other = "b" if side == "a" else "a"
    duo.p[other].closed(duo.p[side].ended, True)
    assert duo.p[side].ended == CANCELED and pairing.ended_text(duo.p[side].ending, "X") is None
    name = "Laptop" if other == "b" else "Desktop"
    assert pairing.ended_text(duo.p[other].ending, name) == (
        f"{name} canceled",
        "Nothing changed.",
    )
    duo.p[side].cancel()  # again: nothing
    assert duo.p[side].ended == CANCELED


def cut_at(n):
    """Cut the connection before the n-th message of the whole pairing is delivered."""
    count = iter(range(10**6))
    return lambda m: next(count) == n


@pytest.mark.parametrize("n", range(11))  # 10 messages in a whole pairing: 10 is none cut
def test_the_connection_cut_after_every_message(n):
    """Shapes: the connection cut after every message: nothing changed on the newcomer before it
    holds its introduction; the introducer keeping it; and pairing again after each cut (harmless:
    no record added twice)."""
    duo = Duo()
    duo.cut = cut_at(n)
    duo.begin()
    if duo.a.stage is Stage.WORDS:
        duo.press("a")
    if duo.b.stage is Stage.WORDS:
        duo.press("b")
    a, b = duo.a, duo.b
    if a.stage is not Stage.PAIRED:
        assert a.records is None  # the newcomer: nothing until it holds its introduction
        assert a.ending.reason == session.LOST
    kept = b.records  # the introducer keeps what it signed
    # pairing again: the introducer, now in its cluster, introduces from it
    again = Duo(
        a_facts=facts(A_ID, empty=True, size=0, cluster=None),
        b_facts=facts(B_ID, cluster=kept.cluster if kept else None),
        b_records=kept,
        a_records=a.records if a.stage is Stage.PAIRED else None,
        a_numbers=(b"\x44" * 32,), b_numbers=(b"\x55" * 32,),
    )  # fmt: skip
    if a.stage is Stage.PAIRED:
        again.p["a"]._facts = lambda: facts(A_ID, cluster=kept.cluster)
    again.begin().press("a").press("b")
    assert again.a.stage is again.b.stage is Stage.PAIRED
    if a.stage is Stage.PAIRED:  # done: the newcomer holds its introduction, `joined` cut or not
        assert n >= 9 and (b.stage is Stage.PAIRED) is (n == 10)
        assert b.records.work_out().member(A_ID).fingerprint == fp(A_KEY)  # kept either way
        assert again.a.outcome.kind is Kind.ALREADY and again.b.records is None  # nothing written
    elif kept is not None:
        intros = [r for r in again.b.records if r.kind == "introduction"]
        assert len(intros) == 1  # no record added twice
        assert again.b.records.work_out().member(A_ID).fingerprint == fp(A_KEY)


def test_a_newcomer_removed_by_the_introducers_records_is_refused_and_handed_the_removal():
    """A key the introducer's records removed is never introduced again (A8.9): it ends REMOVED,
    and its bye hands the newcomer the removals of its key, which it keeps when they tell it
    more than it held (decision 8: told then, not at its next sync call); it then pairs again
    under a new key (A8.4)."""
    t = 1_765_000_000_000
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    for computer, key, at in ((A_ID, A_KEY, 1), (C_ID, C_KEY, 2)):
        intro = cluster.introduce(B_KEY, records.cluster, computer, key.public, "X", t + at)
        records = records.add([intro]).records
    by_c = records.removal(C_KEY, fp(A_KEY), t + 3)  # Studio-PC unpaired Laptop; Laptop holds it
    theirs = records.add([by_c]).records
    by_b = theirs.removal(B_KEY, fp(A_KEY), t + 4)  # and Desktop did too, which Laptop never heard
    mine = theirs.add([by_b]).records
    duo = Duo(
        a_facts=facts(A_ID, former=records.cluster), a_records=theirs,
        b_facts=facts(B_ID, cluster=records.cluster), b_records=mine,
    )  # fmt: skip
    duo.begin().press("a").press("b")
    assert duo.b.ended == pairing.REMOVED and duo.b.records is None and duo.a.records is None
    handed = {r["signature"] for r in duo.b.farewell}
    assert {by_b.signature.hex(), by_c.signature.hex()} <= handed
    assert by_b.fingerprint in duo.a.learned and duo.a.learned.work_out().notice(fp(A_KEY))
    assert pairing.ended_text(duo.a.ending, "Desktop") == (
        "Desktop unpaired this computer.", "Find computers pairs it again.",
    )  # fmt: skip
    assert pairing.ended_text(duo.b.ending, "Laptop") == ("Laptop was unpaired here.", NOTHING)


def test_a_newcomer_under_a_key_its_cluster_replaced_is_refused_as_removed_is():
    """Review of S2, finding 3 (t03): a computer paired again under a key an introduction replaced
    (its old key file restored, or a thief's copy of it) would have put its good key out and let
    no one in; it ends as REMOVED does, handed the introduction that replaced it, and the good
    key stays in."""
    t = 1_765_000_000_000
    old, good_key = A_KEY, keys.key_from_seed(b"\x0b" * 32)
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    records = records.add(
        [cluster.introduce(B_KEY, records.cluster, A_ID, old.public, "Laptop", t + 1)]
    ).records
    replacing = cluster.introduce(
        B_KEY, records.cluster, A_ID, good_key.public, "Laptop", t + 2, fp(old)
    )
    records = records.add([replacing]).records
    before = records.work_out().member(A_ID).fingerprint
    duo = Duo(
        a_facts=facts(A_ID, former=records.cluster), a_records=records,
        b_facts=facts(B_ID, cluster=records.cluster), b_records=records,
    )  # fmt: skip
    duo.a.again = duo.b.again = A_ID  # even asked: a replaced key never comes back
    duo.begin().press("a").press("b")
    assert duo.b.ended == pairing.REMOVED and duo.b.records is None
    assert before == fp(good_key) and records.work_out().is_in(fp(good_key))
    assert replacing.signature.hex() in {r["signature"] for r in duo.b.farewell}
    assert duo.a.learned is None  # it held them already: nothing new to keep
    assert pairing.out_proof(records, fp(C_KEY)) == ()  # a key no record names: nothing to show


def test_a_known_computer_with_a_new_key_is_paired_again_in_place():
    """Shapes: a known computer with a new key paired again: its key replaced in place, its id
    (and so its plays and history) kept."""
    t = 1_765_000_000_000
    old = keys.key_from_seed(b"\x0a" * 32)
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    records = records.add(
        [cluster.introduce(B_KEY, records.cluster, A_ID, old.public, "Laptop", t + 1)]
    ).records
    duo = Duo(
        a_facts=facts(A_ID, LIB_A, former=records.cluster),
        b_facts=facts(B_ID, LIB_A, records.cluster), b_records=records, a_records=records,
    )  # fmt: skip
    duo.begin().press("a").press("b")
    assert duo.a.outcome.kind is Kind.REKEY
    view = duo.a.records.work_out()
    member = view.member(A_ID)
    assert member.fingerprint == fp(A_KEY) and fp(old) in view.replaced
    assert fp(old) in view.removed  # S1's `rekeyed`: the old key can bring no one in after
    assert [m.computer for m in view.members] == [B_ID, A_ID]
    assert pairing.new_key(records.work_out(), A_ID, fp(A_KEY))


def test_paired_already_writes_nothing():
    records = three()
    duo = Duo(
        a_facts=facts(A_ID, cluster=records.cluster), a_records=records,
        b_facts=facts(B_ID, cluster=records.cluster), b_records=records,
    ).begin()  # fmt: skip
    duo.press("a").press("b")
    assert duo.a.outcome.kind is Kind.ALREADY
    assert duo.a.stage is duo.b.stage is Stage.PAIRED
    assert duo.a.records is duo.b.records is None
    assert pairing.paired_text("Desktop", duo.a) == ("Paired with Desktop", "")


def test_one_cluster_is_paired_already_only_when_each_sides_records_hold_the_other_in():
    """Review of S2, finding 6 (t07 item 1): Studio-PC, unpaired by Laptop while away and never
    told, pairs again; and a stranger's fresh key says the cluster's id. Neither is "paired
    already": each side hands the proof that puts the other out, the removed computer keeps it
    and learns it was unpaired, and the pairing ends; nothing else is written."""
    records = three()
    removed = records.add([records.removal(A_KEY, fp(C_KEY), 1_765_000_000_009)]).records
    for key, theirs in ((C_KEY, records), (M_KEY, None)):
        duo = Duo(
            a_facts=facts(A_ID, cluster=records.cluster), a_records=removed,
            b_facts=facts(C_ID, cluster=records.cluster), b_records=theirs, b_key=key,
        )  # fmt: skip
        duo.begin().press("a").press("b")
        assert duo.a.outcome.kind is Kind.NOT_PAIRED
        assert duo.a.ended == duo.b.ended == pairing.NOT_PAIRED
        assert duo.a.records is duo.b.records is None and duo.a.learned is None
        assert pairing.ended_text(duo.a.ending, "Studio-PC") == (
            "Studio-PC isn't paired here.",
            NOTHING,
        )
        assert [m["type"] for m in duo.said["a"]][-1] == "records"
        if theirs is not None:  # the removed computer is told, and keeps the removal
            assert duo.b.learned.work_out().notice(fp(C_KEY)).kind == cluster.REMOVED
            assert pairing.ended_text(duo.b.ending, "Laptop") == (
                "Laptop unpaired this computer.", "Find computers pairs it again.",
            )  # fmt: skip


@pytest.mark.parametrize(
    ("a_facts", "b_facts", "reason", "a_text", "b_text"),
    [
        (
            facts(A_ID, cluster="c" * 64), facts(B_ID, cluster="d" * 64), pairing.ANOTHER_CLUSTER,
            ("This folder's library syncs with other computers.", "Unpair it there first."),
            ("Laptop's library syncs with other computers.", ""),
        ),
        (
            facts(A_ID, empty=True, free=180 * GB), facts(B_ID, size=212 * GB), pairing.NO_ROOM,
            (SIZES, f"There isn't room here for Desktop's library. {UNWRITTEN}"),
            (SIZES, f"There isn't room on Laptop for this library. {UNWRITTEN}"),
        ),
    ],
)  # fmt: skip
def test_an_outcome_that_ends_ends_on_both_each_saying_why(
    a_facts, b_facts, reason, a_text, b_text
):
    duo = Duo(a_facts=a_facts, b_facts=b_facts).begin().press("a").press("b")
    assert duo.a.ended == duo.b.ended == reason
    assert duo.a.records is duo.b.records is None
    assert pairing.ended_text(duo.a.ending, "Desktop") == a_text
    assert pairing.ended_text(duo.b.ending, "Laptop") == b_text


# ---------- requests


def a_requests(computer=B_ID):
    clock = Clock()
    return Requests(computer, clock), clock


def test_one_request_at_a_time_and_busy_while_this_computer_is_pairing():
    """Shapes: a request while another is open, or while this computer's panel is on a pick."""
    r, _ = a_requests()
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41") == SHOW
    assert r.ask(fp(C_KEY), C_ID, "192.168.1.50") == BUSY
    r.ended(fp(A_KEY))
    r.pick(fp(C_KEY))
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41") == BUSY
    r.pick(None)
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41") == SHOW


@pytest.mark.parametrize("after", [59.0, 61.0, 125.0])
def test_a_request_is_held_until_its_pairing_ends(after):
    """Review of S2, finding 8 (t05 item 3): the one request is held until its pairing ends, its
    own minutes (the words', then the exchange's) included, never by a minute of the Requests'
    own: a second caller is busy meanwhile, and shown once it ended."""
    r, clock = a_requests()
    r.ask(fp(A_KEY), A_ID, "a")
    clock.advance(after)
    assert r.ask(fp(C_KEY), C_ID, "c") == BUSY
    r.ended(fp(A_KEY))
    assert r.ask(fp(C_KEY), C_ID, "c") == SHOW


@pytest.mark.parametrize(("after", "ignored"), [(29 * 60 + 59.0, True), (30 * 60 + 1.0, False)])
def test_cancel_ignores_that_key_for_30_minutes_from_any_address(after, ignored):
    """Shapes: Cancel and its 30 minutes at 29:59 and 30:01 on this computer's clock, the same key
    from another address, and a restart (forgotten: kept in memory only)."""
    r, clock = a_requests()
    r.ask(fp(A_KEY), A_ID, "192.168.1.41")
    r.cancel(fp(A_KEY))
    assert r.open is None
    clock.advance(after)
    assert (r.ask(fp(A_KEY), A_ID, "10.0.0.9") == BUSY) is ignored  # another address
    assert r.ignoring(fp(A_KEY).upper()) is ignored
    restarted, _ = a_requests()
    assert restarted.ask(fp(A_KEY), A_ID, "192.168.1.41") == SHOW


def test_find_computers_here_replaces_a_request_from_elsewhere():
    r, _ = a_requests()
    assert r.find() is None
    r.ask(fp(A_KEY), A_ID, "192.168.1.41")
    dropped = r.find()
    assert dropped.fingerprint == fp(A_KEY) and r.open is None
    duo = Duo(requests=Requests(B_ID, Clock())).begin()
    assert duo.b.shown and duo.b.requests.open is not None
    duo.b.drop(BUSY)
    duo.a.closed(BUSY, True)
    assert duo.b.requests.open is None and pairing.ended_text(duo.b.ending, "Laptop") is None
    assert pairing.ended_text(duo.a.ending, "Desktop") == (
        "Desktop is busy.", "Press Find computers there and pick this computer.",
    )  # fmt: skip


@pytest.mark.parametrize("ids", [(A_ID, B_ID), (B_ID, A_ID)])
def test_two_computers_pairing_each_other_at_once_keep_the_lower_ids_call(ids):
    """Shapes: two computers pairing each other at once: the lower id's call kept on both sides
    (ids compared exactly as written), the other closed "crossed", which shows nothing."""
    x_id, y_id = ids
    x, _ = a_requests(x_id)
    y, _ = a_requests(y_id)
    x.pick(fp(B_KEY))  # x calls y (y's key B), y calls x (x's key A)
    y.pick(fp(A_KEY))
    at_x = x.ask(fp(B_KEY), y_id, "y")  # y's call reaches x
    at_y = y.ask(fp(A_KEY), x_id, "x")  # x's call reaches y
    lower_is_x = x_id < y_id
    assert at_x == (CROSSED if lower_is_x else INSTEAD)
    assert at_y == (INSTEAD if lower_is_x else CROSSED)
    # compared exactly as written: an upper-case id sorts before every lower-case one
    z, _ = a_requests(A_ID.upper())
    z.pick(fp(B_KEY))
    assert z.ask(fp(B_KEY), "0" + A_ID[1:], "w") == INSTEAD


def test_a_listener_answers_busy_and_crossed_without_a_commit():
    r = Requests(B_ID, Clock())
    r.ask(fp(C_KEY), C_ID, "c")
    duo = Duo(requests=r)
    assert duo.b.begin(False, B_KEY, A_KEY.public, A_ID) == []
    assert duo.b.ended == BUSY and not duo.b.shown
    duo.b.cancel()  # ended already: nothing
    r2 = Requests(A_ID, Clock())  # the lower id, calling B: its own call kept
    r2.pick(fp(B_KEY))
    p = Pairing(Me(A_ID, "Laptop", A_KEY), Clock(), lambda: facts(A_ID), requests=r2)
    assert p.begin(False, A_KEY, B_KEY.public, B_ID) == [] and p.ended == CROSSED
    assert pairing.ended_text(p.ending, "Desktop") is None


def test_a_request_canceled_is_ignored_and_paired_frees_the_next():
    r = Requests(B_ID, Clock())
    duo = Duo(requests=r).begin()
    duo.b.cancel()
    assert r.ignoring(fp(A_KEY)) and r.open is None
    r2 = Requests(B_ID, Clock())
    duo = Duo(requests=r2).begin().press("a").press("b")
    assert duo.b.stage is Stage.PAIRED and r2.open is None


def test_the_name_clash_line_compares_names_case_aside():
    """Shapes: a name a paired copy has, in another case; the caller's own id (paired again) not
    a clash."""
    t = 1_765_000_000_000
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    records = records.add(
        [cluster.introduce(B_KEY, records.cluster, C_ID, C_KEY.public, "Studio-PC", t + 1)]
    ).records
    view = records.work_out()
    assert pairing.name_clash("desktop", view, A_ID)
    assert pairing.name_clash("STUDIO-pc", view, A_ID)
    assert not pairing.name_clash("Studio-PC", view, C_ID)  # its own id: a new key, not a clash
    assert not pairing.name_clash("Laptop", view, A_ID)
    assert not pairing.name_clash("Desktop", None, A_ID)
    assert (
        pairing.clash_text("Desktop")
        == "You already have a computer named Desktop. Is this a new one?"
    )
    assert not pairing.new_key(view, A_ID, fp(A_KEY))  # not held at all
    assert not pairing.new_key(view, C_ID, fp(C_KEY))  # held with this key
    assert pairing.new_key(view, C_ID, fp(A_KEY))
    assert not pairing.new_key(None, C_ID, fp(A_KEY))


# ---------- the texts


def test_the_panels_and_the_requests_texts():
    """S09, X09: as the mockups word them, with the other computer's name and address."""
    assert pairing.words_text(("maple", "drift", "onion")) == "maple · drift · onion"
    assert pairing.panel_title("Desktop") == "Pair with Desktop"
    assert pairing.check_text("Desktop") == (
        "Check that Desktop shows the same three words, then press Pair on both."
    )
    assert pairing.waiting_text("Desktop") == "Waiting for Desktop to press Pair"
    assert pairing.shows_text("Desktop") == "Desktop shows the same three words"
    assert pairing.request_title("Desktop") == "Pair with 'Desktop'?"  # the name quoted
    assert pairing.request_from("192.168.1.37") == "From 192.168.1.37"  # on a line of its own
    assert (
        pairing.request_text() == "It gets your whole library and can change it on every computer."
    )
    assert pairing.request_title("Laptop", again=True) == "Pair 'Laptop' again?"
    assert pairing.request_text(again=True) == "It has a new key."
    assert pairing.paired_text("Desktop") == ("Paired with Desktop", "")


def test_the_room_line_shows_only_on_the_computer_filled():
    """Decision 5 (PR #194): the room line beside "Paired" on the computer filled alone."""
    duo = Duo(a_facts=facts(A_ID, empty=True, free=640 * GB + 1)).begin().press("a").press("b")
    assert pairing.paired_text("Desktop", duo.a) == (
        "Paired with Desktop: 212 GB needed, 640 GB free", pairing.ARRIVES,
    )  # fmt: skip
    assert pairing.paired_text("Laptop", duo.b) == ("Paired with Laptop", "")


@pytest.mark.parametrize(
    ("ending", "text"),
    [
        (Ending(PAIRED), None),
        (Ending(CROSSED, True), None),
        (Ending(BUSY, False), None),  # answered busy here: never shown
        (Ending(session.LOST), ("Couldn't reach Desktop.", "Press Find computers there.")),
        (Ending(session.BROKEN, True), ("Couldn't reach Desktop.", "Press Find computers there.")),
        (Ending(session.OUT_OF_STEP, True), ("Couldn't pair with Desktop.", "Nothing changed.")),
        (Ending(session.NOT_ACCEPTED, True), ("Couldn't pair with Desktop.", "Nothing changed.")),
        (Ending(UNANSWERED, calling=False, pressed=True), ("Desktop didn't answer", NOTHING)),
        (Ending(UNANSWERED, calling=True, they_pressed=True), None),
    ],
)  # fmt: skip
def test_every_ending_says_why_or_nothing(ending, text):
    assert pairing.ended_text(ending, "Desktop") == text


# ---------- two sessions piped through a whole pairing, for each outcome


class Pipe:
    """A caller's session and a listener's, each with its pairing, what one sends fed to the
    other until neither has anything to say."""

    def __init__(self, a_facts, b_facts, a_records=None, b_records=None, requests=None):
        self.clock = Clock()
        self.a = Pairing(Me(A_ID, "Laptop", A_KEY), self.clock, lambda: a_facts, lambda: a_records,
                         random=numbers(NA))  # fmt: skip
        self.b = Pairing(Me(B_ID, "Desktop", B_KEY), self.clock, lambda: b_facts, lambda: b_records,
                         requests=requests, address="192.168.1.41", random=numbers(NB))  # fmt: skip
        self.sa = Session(Role.CALLER, Me(A_ID, "Laptop", A_KEY), session.Cluster(), self.clock,
                          why=session.PAIR, other_key=B_KEY.public, pairing=self.a)  # fmt: skip
        self.sb = Session(Role.LISTENER, Me(B_ID, "Desktop", B_KEY), session.Cluster(), self.clock,
                          nonce=bytes(32), pairing=self.b)  # fmt: skip
        self.events = {"a": [], "b": []}
        self.sent = {"a": [], "b": []}

    def run(self, side, step):
        queue = [(side, step)]
        while queue:
            side, step = queue.pop(0)
            self.events[side] += step.events
            self.sent[side] += step.send
            if step.send:
                to = "b" if side == "a" else "a"
                queue.append((to, (self.sb if to == "b" else self.sa).receive(step.bytes())))
        return self

    def start(self):
        self.sb.start()
        return self.run("a", self.sa.start())

    def press(self, side):
        (self.a if side == "a" else self.b).pair()
        return self.run(side, (self.sa if side == "a" else self.sb).tick())

    def closed(self, side):
        return [e for e in self.events[side] if isinstance(e, Closed)]


@pytest.mark.parametrize(
    ("a_facts", "b_facts", "a_ended", "b_ended"),
    [
        (facts(A_ID, empty=True), facts(B_ID), PAIRED, PAIRED),  # B founds, A fills
        (facts(A_ID), facts(B_ID, empty=True), PAIRED, PAIRED),  # A founds
        (facts(A_ID, empty=True, size=0), facts(B_ID, LIB_B, empty=True, size=0), PAIRED, PAIRED),
        (facts(A_ID, cluster="c" * 64), facts(B_ID, cluster="c" * 64), "not paired", "not paired"),
        (facts(A_ID, cluster="c" * 64), facts(B_ID, cluster="d" * 64), CLUSTERS, CLUSTERS),
        (facts(A_ID, empty=True, free=10 * GB), facts(B_ID), "no room", "no room"),
    ],
)  # fmt: skip
def test_two_sessions_piped_through_a_whole_pairing(a_facts, b_facts, a_ended, b_ended):
    """Two sessions piped in memory through a whole pairing for each outcome: the session hands
    every pairing message, `records` included, to the pairing, and closes with its end."""
    pipe = Pipe(a_facts, b_facts).start()
    assert [e.computer for e in pipe.events["b"] if isinstance(e, PairingBegun)] == [A_ID]
    assert pipe.a.words == pipe.b.words
    pipe.press("a").press("b")
    assert pipe.a.ended == a_ended and pipe.b.ended == b_ended
    assert pipe.sa.closed and pipe.sb.closed
    assert pipe.closed("a")[0].reason == a_ended
    if a_ended == PAIRED and a_facts.cluster is None:
        assert pipe.a.records.fingerprints == pipe.b.records.fingerprints
        assert "records" in [m["type"] for m in pipe.sent["a"] + pipe.sent["b"]]


def test_a_pairing_message_before_the_pairing_or_on_a_sync_connection_is_out_of_step():
    pipe = Pipe(facts(A_ID), facts(B_ID))
    pipe.sb.start()
    step = pipe.sb.receive(wire.encode(good("commit")))
    assert [e.reason for e in step.events if isinstance(e, Closed)] == [session.OUT_OF_STEP]


def test_the_connection_lost_mid_pairing_tells_both_pairings():
    pipe = Pipe(facts(A_ID, empty=True), facts(B_ID)).start()
    pipe.run("a", pipe.sa.end())
    pipe.run("b", pipe.sb.end())
    assert pipe.a.ending.reason == session.LOST and pipe.b.ending.reason == session.LOST
    assert pipe.a.records is None


def test_the_listener_busy_closes_the_callers_panel_with_busy():
    r = Requests(B_ID, Clock())
    r.ask(fp(C_KEY), C_ID, "c")
    pipe = Pipe(facts(A_ID), facts(B_ID), requests=r).start()
    assert pipe.b.ended == BUSY and pipe.a.ending == Ending(BUSY, True, True)
    assert pairing.ended_text(pipe.a.ending, "Desktop") == (
        "Desktop is busy.", "Press Find computers there and pick this computer.",
    )  # fmt: skip


def test_a_cancel_reaches_the_other_through_the_sessions_tick():
    pipe = Pipe(facts(A_ID), facts(B_ID)).start()
    pipe.b.cancel()
    pipe.run("b", pipe.sb.tick())
    assert pipe.sent["b"][-1] == {"type": "bye", "reason": CANCELED}
    assert pipe.a.ending == Ending(CANCELED, True, True)


def test_the_minute_closes_the_session_through_its_tick():
    pipe = Pipe(facts(A_ID), facts(B_ID)).start()
    assert pipe.a.deadline == pipe.clock.monotonic() + 60
    pipe.clock.advance(31)  # a ping first, the connection kept
    pipe.run("a", pipe.sa.tick())
    pipe.run("b", pipe.sb.tick())
    assert pipe.a.ended is None and pipe.sa.deadline == pipe.a.deadline
    pipe.clock.advance(30)
    pipe.run("a", pipe.sa.tick())
    assert pipe.a.ended == UNANSWERED and pipe.b.ending.by_other


def test_the_facts_wire_form_reads_back():
    f = facts(A_ID, cluster="c" * 64, former="d" * 64)
    assert Facts.from_wire(wire.Facts.parse(f.to_wire())) == f
    g = facts(A_ID)
    assert "cluster" not in g.to_wire() and Facts.from_wire(wire.Facts.parse(g.to_wire())) == g
    assert wire.Joined.parse({"type": "joined", "name": {"a": 1}}).to_wire() == {
        "type": "joined", "name": {"a": 1},
    }  # fmt: skip
    with pytest.raises(wire.MessageError):
        wire.Joined.parse({"type": "joined", "name": "x"})
    with pytest.raises(ValueError, match="32 random bytes"):
        Pairing(Me(A_ID, "L", A_KEY), Clock(), lambda: facts(A_ID), random=lambda n: b"x").begin(
            True, A_KEY, B_KEY.public, None
        )
    p = Pairing(Me(A_ID, "L", A_KEY), Clock(), lambda: facts(A_ID), random=numbers(NA))
    p.begin(True, A_KEY, B_KEY.public, None)
    with pytest.raises(ValueError, match="begun once"):  # review of S2, finding 8 (t07 item 4)
        p.begin(True, A_KEY, M_KEY.public, None)
    assert p.other_key == B_KEY.public
    assert Pairing(Me(A_ID, "L", A_KEY), Clock(), lambda: facts(A_ID)).receive(good("commit")) == []


def introducer_records(library=LIB_A, newcomer=A_KEY, t=1_765_000_000_000):
    records = cluster.Records.start(cluster.found(B_KEY, library, B_ID, "Desktop", t))
    intro = cluster.introduce(B_KEY, records.cluster, A_ID, newcomer.public, "Laptop", t + 1)
    return records, intro


def newcomer_waiting(b_facts):
    """The caller as a newcomer, both confirms crossed and the facts read: records come next."""
    duo = at_stage("exchanging")
    duo.a.receive(b_facts.to_wire())
    assert duo.a.stage is Stage.EXCHANGING and not duo.a.introducing
    return duo.a


def test_records_in_two_messages_pair_once_the_introduction_is_held():
    """The records may come in several `records` messages (past 1 MiB): the newcomer is paired
    once those it holds let it in, not before."""
    records, intro = introducer_records()
    a = newcomer_waiting(facts(B_ID, LIB_A, records.cluster))
    assert a.receive(wire.Records(records=(records.founding.to_json(),)).to_wire()) == []
    assert a.stage is Stage.EXCHANGING and a.records is None
    out = a.receive(wire.Records(records=(intro.to_json(),)).to_wire())
    assert [m["type"] for m in out] == ["joined"] and a.stage is Stage.PAIRED
    assert a.receive(wire.Records(records=()).to_wire()) == []  # paired: nothing more read


def test_records_of_another_library_or_cluster_are_refused():
    """A newcomer takes records only of the library the outcome kept, in the cluster its
    introducer named; anything else is never kept."""
    records, intro = introducer_records(library=LIB_B)
    a = newcomer_waiting(facts(B_ID, LIB_A, records.cluster))
    a.receive(wire.Records(records=(records.founding.to_json(), intro.to_json())).to_wire())
    assert a.ended == pairing.BAD_RECORDS and a.records is None
    records, intro = introducer_records()
    a = newcomer_waiting(facts(B_ID, LIB_A, "e" * 64))  # its facts named another cluster
    a.receive(wire.Records(records=(records.founding.to_json(), intro.to_json())).to_wire())
    assert a.stage is Stage.EXCHANGING and a.records is None  # never let in: its minute ends it
    # an introduction of another key than this computer's never lets it in either
    records, intro = introducer_records(newcomer=C_KEY)
    a = newcomer_waiting(facts(B_ID, LIB_A, records.cluster))
    a.receive(wire.Records(records=(records.founding.to_json(), intro.to_json())).to_wire())
    assert a.stage is Stage.EXCHANGING and a.records is None


def test_joined_with_a_name_signed_by_another_key_is_paired_without_it():
    """The introducer is paired on `joined` (the newcomer holds its introduction); the name it
    carries is kept only when it is the newcomer's own `name` record."""
    duo = Duo().begin().press("a")
    duo.b.pair()
    out = duo.b.tick()
    for m in out:  # the listener's confirm and facts reach the caller: its facts, then records
        duo.a.receive(m)
    sent = duo.b.receive(facts(A_ID, empty=True, size=0).to_wire())
    assert [m["type"] for m in sent] == ["records"]
    held = duo.b.records
    forged = cluster.rename(C_KEY, held.cluster, "Laptop", 1_765_000_000_000)
    duo.b.receive(wire.Joined(forged.to_json()).to_wire())
    assert duo.b.stage is Stage.PAIRED and duo.b.records is held
    duo.b.drop(CROSSED)  # paired: nothing
    assert duo.b.ended == PAIRED


# ---------- what Find computers lists, and Pair again


def answer(name, host, key, port=22718, added=False):
    return pairing.Answer(name, host, port, fp(key), added)


def test_find_computers_lists_each_key_once_paired_and_added_marked():
    """Shapes: what Find computers lists: instances heard, an address added that answers
    ("Added"), doesn't answer (not listed: no answer came), or is heard too (listed once, at the
    address it was heard at); a paired key at two addresses (once, "Paired")."""
    answers = [
        answer("Desktop", "192.168.1.37", B_KEY),
        answer("Studio-PC", "192.168.1.20", C_KEY),
        answer("Media-PC", "10.8.0.6", M_KEY, added=True),
        answer("Studio-PC", "10.0.0.20", C_KEY, added=True),  # heard too: listed once, heard
        answer("Desktop", "fe80::1", B_KEY),  # a paired key at a second address
        answer("Laptop", "fe80::2", A_KEY, port=40000),  # heard on another port
    ]
    rows = pairing.listed(answers, [fp(B_KEY).upper()])
    assert [(r.name, r.address, r.pill) for r in rows] == [
        ("Desktop", "192.168.1.37", "Paired"),
        ("Studio-PC", "192.168.1.20", "Added"),
        ("Media-PC", "10.8.0.6:22718", "Added"),
        ("Laptop", "[fe80::2]:40000", ""),
    ]
    assert rows[1].answer.host == "192.168.1.20"
    assert pairing.listed([], []) == ()
    only_added = pairing.listed([answer("Den", "10.0.0.5", C_KEY, added=True)], [])
    assert [(r.address, r.pill) for r in only_added] == [("10.0.0.5:22718", "Added")]


def test_pair_again_finds_the_refused_key_heard_else_the_refused_host_on_this_port():
    """Shapes: Pair again: the refused key heard on another port, not heard (the refused host on
    this computer's port), neither ("Couldn't reach Laptop…")."""
    heard = [
        answer("Desktop", "192.168.1.37", B_KEY),
        answer("Laptop", "192.168.1.41", A_KEY, 40000),
    ]
    assert pairing.pair_again(fp(A_KEY).upper(), heard, "192.168.1.99", 22718) == (
        "192.168.1.41",
        40000,
    )
    assert pairing.pair_again(fp(C_KEY), heard, "192.168.1.99", 22718) == ("192.168.1.99", 22718)
    assert pairing.unreached_text("Laptop") == "Couldn't reach Laptop. Press Find computers there."
    assert pairing.address_text("fe80::1") == "fe80::1"


# ---------- what the other says of itself: checked before it is signed (review of S2, finding 2)


@pytest.mark.parametrize(
    "computer", ["not-a-uuid", B_ID.upper(), "", "b2b2b2b2-0000-4000-8000-00000000000"]
)
def test_facts_name_their_computer_by_a_lower_case_uuid_or_end_the_pairing(computer):
    """A listener saying an id that isn't a lower-case UUID (one in upper case passed "this
    computer" and was lower-cased by the introduction into the introducer's own) ends the pairing
    as malformed on the caller, never raising out of its session."""
    pipe = Pipe(facts(A_ID), facts(computer, empty=True, size=0)).start()
    pipe.press("a").press("b")  # never raises
    assert pipe.a.ended == session.MALFORMED and "UUID" in pipe.a.ending.detail
    assert pipe.a.records is None and pipe.sa.closed
    with pytest.raises(wire.MessageError, match="UUID in lower case"):
        wire.Facts.parse({**good("facts"), "library": LIB_A.upper()})


def test_a_name_blank_once_cut_to_255_bytes_ends_at_the_commit():
    """A name wire takes (something to show in 255 characters) that is blank once cut to the 255
    bytes a record carries: refused where the commit is read, before anything else."""
    blank = " " * 200 + "x"
    duo = Duo()
    duo.b.begin(False, B_KEY, A_KEY.public, A_ID)
    commit = pairing.commitment(NA, A_KEY.public, B_KEY.public)
    assert duo.b.receive(wire.Commit(blank, commit).to_wire()) == []
    assert duo.b.ended == session.MALFORMED and "blank" in duo.b.ending.detail
    long = "é" * 200  # 400 bytes: cut at a character's end, as the introduction will carry it
    duo = Duo()
    duo.b.begin(False, B_KEY, A_KEY.public, A_ID)
    duo.b.receive(wire.Commit(long, commit).to_wire())
    assert duo.b.other_name == "é" * 127


def test_what_the_records_refuse_to_sign_ends_the_pairing_as_malformed_never_raising():
    """The introducer's own facts naming a library that isn't an id: `found` refuses it, and the
    pairing ends as malformed on its side; nothing raises out of the session."""
    pipe = Pipe(facts(A_ID, empty=True, size=0), facts(B_ID, "not-a-library"))
    pipe.start().press("a").press("b")
    assert pipe.b.ended == session.MALFORMED and "introduction" in pipe.b.ending.detail
    assert pipe.b.records is None and pipe.a.records is None


def three(t=1_765_000_000_000):
    """Records of a cluster founded by A (Laptop) with B (Desktop) and C (Studio-PC)."""
    records = cluster.Records.start(cluster.found(A_KEY, LIB_A, A_ID, "Laptop", t))
    for computer, key, name, at in ((B_ID, B_KEY, "Desktop", 1), (C_ID, C_KEY, "Studio-PC", 2)):
        intro = cluster.introduce(A_KEY, records.cluster, computer, key.public, name, t + at)
        records = records.add([intro]).records
    return records


@pytest.mark.parametrize("asked", [False, True])
def test_a_members_id_under_another_key_is_paired_again_only_when_the_user_was_asked(asked):
    """A listener saying member C's id under its own key: the caller replaces C's key only when
    its user pressed Pair again on C's line ("It has a new key"); otherwise it ends, C's key in."""
    records = three()
    duo = Duo(
        a_facts=facts(A_ID, cluster=records.cluster), a_records=records,
        b_facts=facts(C_ID, empty=True, size=0), b_key=M_KEY,
    )  # fmt: skip
    duo.a.again = C_ID if asked else None
    duo.begin().press("a").press("b")
    if asked:
        view = duo.a.records.work_out()
        assert view.member(C_ID).fingerprint == fp(M_KEY) and fp(C_KEY) in view.replaced
        assert fp(C_KEY) in view.removed
        return
    assert duo.a.ended == pairing.NEW_KEY and duo.a.records is None
    assert pairing.ended_text(duo.a.ending, "Studio-PC") == (
        "Studio-PC has a new key. Pair it again.", NOTHING,
    )  # fmt: skip
    assert pairing.ended_text(duo.b.ending, "Laptop") == (
        "Laptop knows this computer by another key.", NOTHING,
    )  # fmt: skip


def test_a_request_asking_it_has_a_new_key_lets_the_listener_pair_it_again():
    """The listener's request asks "Pair 'Laptop' again …? It has a new key." when its records
    hold the caller's id with another key: that is the user asked."""
    records = three()
    p = Pairing(Me(B_ID, "Desktop", B_KEY), Clock(), lambda: facts(B_ID), lambda: records,
                random=numbers(NB))  # fmt: skip
    p.begin(False, B_KEY, M_KEY.public, C_ID)
    assert p.again == C_ID
    q = Pairing(Me(B_ID, "Desktop", B_KEY), Clock(), lambda: facts(B_ID), lambda: records,
                random=numbers(NB))  # fmt: skip
    q.begin(False, B_KEY, C_KEY.public, C_ID)
    assert q.again is None


def test_the_removal_travels_in_the_sessions_bye_and_reaches_the_newcomers_pairing():
    """Decision 8 over two sessions: the introducer's bye carries the removal (its pairing's
    farewell, fitted to a message), and the newcomer's session hands it to its pairing."""
    t = 1_765_000_000_000
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    records = records.add(
        [cluster.introduce(B_KEY, records.cluster, A_ID, A_KEY.public, "Laptop", t + 1)]
    ).records
    left = records.add([records.removal(A_KEY, fp(A_KEY), t + 2)]).records  # Laptop left
    removed = left.add([left.removal(B_KEY, fp(A_KEY), t + 3)]).records  # and Desktop removed it
    pipe = Pipe(facts(A_ID, former=records.cluster), facts(B_ID, cluster=records.cluster),
                a_records=left, b_records=removed)  # fmt: skip
    pipe.start().press("a").press("b")
    bye = pipe.sent["b"][-1]
    assert bye["type"] == "bye" and bye["reason"] == pairing.REMOVED and bye["records"]
    assert pipe.a.ending == Ending(pairing.REMOVED, True, True, True, 0, 0, True, True, "", False)
    assert pipe.a.learned is not None and pipe.a.learned.fingerprints == removed.fingerprints


def test_a_bye_keeps_only_records_that_put_this_computers_key_out_of_a_cluster_it_holds():
    """What the introducer's bye hands is kept only into this side's own records of that cluster,
    and only when it puts this computer's key out: a copy holding none keeps nothing (a stranger
    can't give it a cluster), nor records that leave it in; and only with "removed", the reason
    that hands them."""
    records = three()
    out = records.removal(B_KEY, fp(A_KEY), 1_765_000_000_100)  # Desktop unpaired Laptop
    other = records.removal(B_KEY, fp(C_KEY), 1_765_000_000_100)  # Studio-PC's, not Laptop's
    for held, handed, reason, expect in (
        (None, out, pairing.REMOVED, False),
        (records, out, pairing.REMOVED, True),
        (records, other, pairing.REMOVED, False),
        (records, out, pairing.NEW_KEY, False),
    ):
        a = newcomer_waiting(facts(B_ID, LIB_A, records.cluster))
        a._records = lambda h=held: h
        a.closed(reason, True, tuple(r.to_json() for r in (*records, handed)))
        assert (a.learned is not None) is expect and a.ended == reason


# ---------- what a newcomer takes (review of S2, finding 7)


def test_a_newcomer_takes_records_up_to_a_bound_and_ends_past_it():
    """t04: an introducer sending `records` without end (1 MiB of junk each) kept every one and
    read them all again on each; past MOST_RECORD_BYTES (or MOST_RECORDS) the pairing ends."""
    a = newcomer_waiting(facts(B_ID, LIB_A, "c" * 64))
    junk = wire.Records(records=tuple({"kind": "name", "pad": "x" * 1000} for _ in range(1000)))
    sent = 0
    while a.stage is Stage.EXCHANGING:
        a.receive(junk.to_wire())
        sent += 1
        assert sent <= pairing.MOST_RECORD_BYTES // 1_000_000 + 1
    assert a.ended == pairing.BAD_RECORDS and a.ending.detail == "too many records"
    many = newcomer_waiting(facts(B_ID, LIB_A, "c" * 64))
    many.receive(wire.Records(records=({},) * (pairing.MOST_RECORDS + 1)).to_wire())
    assert many.ended == pairing.BAD_RECORDS and many.records is None


def test_a_newcomer_adds_each_message_to_what_it_holds_without_reading_the_rest_again(monkeypatch):
    """The founding taken once; each later message's records added to the set held (with those
    whose signer hadn't come yet), never all of them read again."""
    t = 1_765_000_000_000
    records = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    founding = records.founding
    intro = cluster.introduce(B_KEY, records.cluster, A_ID, A_KEY.public, "Laptop", t + 1)
    later = cluster.introduce(B_KEY, records.cluster, C_ID, C_KEY.public, "Studio-PC", t + 2)
    by_c = [
        cluster.rename(C_KEY, records.cluster, f"S{i}", t + 3 + i).to_json() for i in range(300)
    ]
    takes, read = [], []
    take, add = cluster.take, cluster.Records.add
    monkeypatch.setattr(cluster, "take", lambda *a: takes.append(1) or take(*a))
    monkeypatch.setattr(
        cluster.Records,
        "add",
        lambda self, items: read.append(len(items := list(items))) or add(self, items),
    )
    a = newcomer_waiting(facts(B_ID, LIB_A, records.cluster))
    a.receive(wire.Records(records=tuple(by_c)).to_wire())  # before the founding: kept aside
    a.receive(wire.Records(records=(founding.to_json(),)).to_wire())
    assert len(takes) == 2 and len(a._pending) == 300  # their signer not brought yet
    a.receive(wire.Records(records=(later.to_json(),)).to_wire())  # brings Studio-PC's key
    assert a._pending == [] and len(a._held) == 302
    read.clear()
    out = a.receive(wire.Records(records=(intro.to_json(),)).to_wire())
    assert read[0] == 1 and len(takes) == 2  # only the new one read, none taken again
    assert [m["type"] for m in out] == ["joined"] and a.stage is Stage.PAIRED


# ---------- the requests and the byes (review of S2, finding 8)


def test_the_picked_computers_call_back_is_kept_in_the_panels_place_once():
    """t05 item 4: the key this computer's panel is on calling back, claiming the lower id, was
    kept (INSTEAD) as often as it called, each call revealing; once per pick now, then busy."""
    r, _ = a_requests("ffffffff-0000-4000-8000-000000000001")
    low = "00000000-0000-4000-8000-000000000000"
    r.pick(fp(M_KEY))
    answers = [r.ask(fp(M_KEY), low, "m") for _ in range(5)]
    assert answers == [INSTEAD, BUSY, BUSY, BUSY, BUSY]
    r.ended(fp(M_KEY))
    r.pick(fp(M_KEY))  # the panel opened on it again: a new pick
    assert r.ask(fp(M_KEY), low, "m") == INSTEAD


@pytest.mark.parametrize(
    ("reason", "believed"),
    [
        (WORDS, True), (CANCELED, True), (UNANSWERED, True), (CROSSED, True),
        (PAIRED, False), (pairing.NO_ROOM, False),
        (pairing.ANOTHER_CLUSTER, False), (BUSY, False), (pairing.REMOVED, False),
        (pairing.NOT_PAIRED, False), (pairing.BAD_RECORDS, False), (session.LOST, True),
    ],
)  # fmt: skip
def test_a_bye_is_believed_only_for_what_the_other_may_say_at_that_step(reason, believed):
    """t07 item 2: a caller's bye at the request, words shown, made it say "0 bytes needed, 0 bytes
    free", "another library", "paired"…; only what the other may say there is taken (the words,
    Cancel, the minute, a crossing; "busy" only to a caller); the rest is out of step."""
    duo = Duo(requests=Requests(B_ID, Clock())).begin()
    duo.b.closed(reason, True)
    assert duo.b.ended == (reason if believed else session.OUT_OF_STEP)
    if not believed:
        assert duo.b.ending.detail == f"bye: {reason}"
        assert pairing.ended_text(duo.b.ending, "Laptop") == ("Couldn't pair with Laptop.", NOTHING)
    caller = Duo().begin()
    caller.a.closed(BUSY, True)  # to the caller, "busy" is a request replaced or ignored
    assert caller.a.ended == BUSY


def test_after_both_confirmed_only_the_steps_refusals_are_believed():
    a = newcomer_waiting(facts(B_ID, LIB_A, "c" * 64))  # waiting for the introducer's records
    a.closed(pairing.BAD_RECORDS, True)  # the newcomer's refusal, not the introducer's
    assert a.ended == session.OUT_OF_STEP
    a = newcomer_waiting(facts(B_ID, LIB_A, "c" * 64))
    a.closed(pairing.NEW_KEY, True)
    assert a.ended == pairing.NEW_KEY
    exchanging = at_stage("exchanging")  # facts not read yet: no outcome to refuse by
    exchanging.a.closed(pairing.REMOVED, True)
    assert exchanging.a.ended == session.OUT_OF_STEP


def test_cancel_in_the_panel_on_a_crossing_kept_in_its_place_ignores_no_one():
    """t07 item 3: the panel on Desktop, Desktop's call crossing and kept in its place (INSTEAD);
    Cancel there is this computer's own pairing canceled, not a request from Desktop: Desktop's
    key isn't ignored for 30 minutes."""
    clock = Clock()
    r = Requests("ffffffff-0000-4000-8000-000000000001", clock)
    r.pick(fp(B_KEY))
    p = Pairing(Me(r.computer, "Laptop", A_KEY), clock, lambda: facts(r.computer), requests=r,
                random=numbers(NA))  # fmt: skip
    p.begin(False, A_KEY, B_KEY.public, B_ID)
    assert p.instead and p.shown
    p.cancel()
    assert not r.ignoring(fp(B_KEY)) and r.open is None and p.ended == CANCELED


def test_once_the_introducer_kept_the_introduction_its_ending_says_so():
    """t07 item 5: the newcomer cut the connection once it held the records; the introducer keeps
    the introduction (A8.8, step 6), so its line says the other is listed as paired, not that
    nothing changed."""
    duo = Duo()
    duo.cut = lambda m: m["type"] == "joined"
    duo.begin().press("a").press("b")
    assert duo.a.stage is Stage.PAIRED and duo.b.ending.kept
    assert pairing.ended_text(duo.b.ending, "Laptop") == (
        "Couldn't reach Laptop.", "Laptop is listed here as paired; pairing again finishes it.",
    )  # fmt: skip
    assert not duo.a.ending  # the newcomer was paired


# ---------- the back-off and Cancel's address (review of S2, findings 1 and 5; option A)


def test_the_back_off_is_10_seconds_doubling_to_10_minutes():
    assert [pairing.back_off(n) for n in range(9)] == [
        0.0, 10.0, 20.0, 40.0, 80.0, 160.0, 320.0, 600.0, 600.0,
    ]  # fmt: skip
    assert pairing.back_off(10_000) == 600.0


def strikes(r, clock, n):
    for _ in range(n):
        r.aborted()
    return clock.monotonic()


@pytest.mark.parametrize(("n", "wait"), [(1, 10.0), (2, 20.0), (3, 40.0), (7, 600.0), (12, 600.0)])
def test_unknown_callers_are_busy_until_the_back_off_ends_members_never(n, wait):
    """At its edges: busy a tenth of a second before the back-off ends, shown a tenth after; a
    member's key is never held back."""
    r, clock = a_requests()
    at = strikes(r, clock, n)
    clock.advance(wait - 0.1)
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41") == BUSY
    assert r.ask(fp(C_KEY), C_ID, "192.168.1.50", member=True) == SHOW
    r.ended(fp(C_KEY))
    clock.advance(0.2)
    assert clock.monotonic() == pytest.approx(at + wait + 0.1)
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41") == SHOW


@pytest.mark.parametrize("by", ["find", "pair pressed", "a pairing completed"])
def test_the_back_off_is_reset_by_the_person_here_or_a_pairing_completed(by):
    r, clock = a_requests()
    strikes(r, clock, 5)
    assert r.backing_off()
    if by == "find":
        r.find()
    elif by == "pair pressed":
        duo = Duo(requests=r).begin()
        assert duo.b.ended == BUSY  # an unknown caller is busy while backing off
        r.reset()
        duo = Duo(requests=r).begin()
        strikes(r, clock, 3)
        duo.b.pair()
    else:
        r.reset()
        duo = Duo(requests=r).begin()
        strikes(r, clock, 3)
        duo.press("a").press("b")
        assert duo.b.stage is Stage.PAIRED
    assert not r.backing_off()
    clock.advance(1)
    r.ended(fp(A_KEY))
    assert r.ask(fp(C_KEY), C_ID, "c") == SHOW


@pytest.mark.parametrize(
    ("ending", "counts"),
    [
        (lambda p: p.closed(session.LOST, False), True),  # dropped, cut
        (lambda p: p.closed(session.MALFORMED, False), True),
        (lambda p: p.closed(session.OUT_OF_STEP, True), True),
        (lambda p: p.closed(CANCELED, True), True),  # the other's Cancel: not the person here
        (lambda p: p.cancel(), False),  # the person here
        (lambda p: p.drop(BUSY), False),  # Find computers here
        (lambda p: p.drop(CROSSED), False),
    ],
)  # fmt: skip
def test_which_ends_of_a_request_back_off(ending, counts):
    r, clock = a_requests()
    duo = Duo(requests=r).begin()
    ending(duo.b)
    assert r.backing_off() is counts
    # once both confirmed, an end never backs off
    r2, _ = a_requests()
    late = Duo(requests=r2).begin().press("a")
    late.b.pair()
    late.b.tick()
    late.b.closed(session.LOST, False)
    assert not r2.backing_off()


def test_the_minute_unanswered_backs_off():
    r, clock = a_requests()
    duo = Duo(requests=r).begin()
    duo.clock["b"].advance(61)
    duo.b.tick()
    assert duo.b.ended == UNANSWERED and r.backing_off()


def test_a_machine_in_the_middle_gets_eleven_guesses_in_its_first_hour_then_six_an_hour():
    """t01: a caller that proves a fresh key, commits, reads the words from the listener's reveal
    and drops the connection got 6,000 requests shown (each a guess at the other side's words) as
    fast as it could call. Now each such end backs off: calling every second for two hours, it is
    shown 11 times in the first hour (at 0, 10, 30, 70, 150, 310, 630, 1230, 1830, 2430 and 3030
    s), then once every 10 minutes."""
    clock = Clock()
    r = Requests(B_ID, clock)
    shown_at = []
    for second in range(7200):
        key = M_KEY if second % 2 else C_KEY  # a key per call costs time, and changes nothing here
        p = Pairing(Me(B_ID, "Desktop", B_KEY), clock, lambda: facts(B_ID), requests=r,
                    random=numbers(NB))  # fmt: skip
        if p.begin(False, B_KEY, key.public, C_ID):  # shown: its commit, and soon its reveal
            shown_at.append(clock.monotonic() - 1000.0)
            p.closed(session.LOST, False)  # read the words, then gone
        clock.advance(1.0)
    first = [t for t in shown_at if t < 3600]
    assert first == [0, 10, 30, 70, 150, 310, 630, 1230, 1830, 2430, 3030]
    assert len(shown_at) - len(first) == 6


def test_cancel_ignores_the_callers_address_as_well_as_its_key():
    """t05 item 1: Cancel, then the same caller under a fresh key from the same address, at once:
    each was shown again (20 of 20); now its address is ignored too, its port aside, for 30
    minutes; another address isn't."""
    r, clock = a_requests()
    shown = 0
    for i in range(20):
        key = keys.key_from_seed(hashlib.sha256(b"k%d" % i).digest())
        answer = r.ask(fp(key), C_ID, f"192.168.1.66:{50000 + i}")
        if answer == SHOW:
            shown += 1
            r.cancel(fp(key), f"192.168.1.66:{50000 + i}")
    assert shown == 1
    assert r.ask(fp(M_KEY), C_ID, "192.168.1.67:50000") == SHOW
    r.ended(fp(M_KEY))
    clock.advance(30 * 60 + 1)
    assert r.ask(fp(A_KEY), C_ID, "192.168.1.66:50001") == SHOW
    assert [pairing.host_of(a) for a in ("[FE80::1]:5", "fe80::1", "h:5", "")] == [
        "fe80::1", "fe80::1", "h", "",
    ]  # fmt: skip


def test_a_caller_holding_the_slot_backs_off_and_find_computers_here_lets_the_owner_in():
    """t05 item 2: a caller renewing its request each minute held the one slot and the owner's
    own laptop was told busy 30 times of 30. Each request it lets time out now backs off every
    unknown caller, so it gets the slot ever more rarely; the owner's laptop, told "Desktop is
    busy. Press Find computers there and pick this computer.", gets in once Find computers is
    pressed on Desktop."""
    clock = Clock()
    r = Requests(B_ID, clock)
    held = []
    for minute in range(30):
        key = keys.key_from_seed(hashlib.sha256(b"x%d" % minute).digest())
        p = Pairing(Me(B_ID, "Desktop", B_KEY), clock, lambda: facts(B_ID), requests=r,
                    random=numbers(NB))  # fmt: skip
        if p.begin(False, B_KEY, key.public, C_ID):
            held.append(minute)
            clock.advance(61)
            p.tick()  # unanswered: closed, and backed off
        else:
            clock.advance(60)
    assert held == [0, 2, 4, 6, 9, 13, 20]  # each minute's call, as the back-off lets it in
    laptop = Duo(requests=r).begin()
    assert laptop.b.ended == BUSY and r.backing_off()
    assert pairing.ended_text(laptop.a.ending, "Desktop") == (
        "Desktop is busy.", "Press Find computers there and pick this computer.",
    )  # fmt: skip
    r.find()
    assert Duo(requests=r).begin().b.shown


# ---------- a copy alone in its cluster (review of S2, finding 4; option A)


@pytest.mark.parametrize(
    ("a_alone", "b_alone", "kind", "caller_introduces"),
    [
        (True, False, Kind.JOIN, False),  # the caller, alone, joins the listener's cluster
        (False, True, Kind.JOIN, True),  # the listener, alone, joins the caller's
        (True, True, Kind.JOIN, True),  # both alone: the caller's cluster kept
        (False, False, Kind.ANOTHER_CLUSTER, None),
    ],
)
def test_a_copy_alone_in_another_cluster_joins_the_others(
    a_alone, b_alone, kind, caller_introduces
):
    """Two clusters: a copy alone in its own (its key in, no other member) joins the other's, as
    a newcomer holding this library; two with others in each still end "another cluster"."""
    a = facts(A_ID, LIB_A, "c" * 64, alone=a_alone)
    b = facts(B_ID, LIB_A, "d" * 64, alone=b_alone)
    got = outcome(a, b)
    assert (got.kind, got.caller_introduces) == (kind, caller_introduces)
    if kind is Kind.JOIN:
        assert not got.founds and got.library == LIB_A
        other = facts(B_ID, LIB_B, "d" * 64, alone=b_alone)
        lone = outcome(replace(a, alone=True), replace(other, alone=False))
        assert lone.kind is Kind.JOIN and lone.combines  # alone, holding another library


@pytest.mark.parametrize("side", ["a", "b"])
def test_a_copy_left_alone_introduces_into_the_cluster_it_has(side):
    """A copy alone in its cluster is "in a cluster": paired with a copy in none it introduces
    into that cluster (never founding anew), on either side of the call."""
    records = cluster.Records.start(cluster.found(A_KEY, LIB_A, A_ID, "Laptop", 1_765_000_000_000))
    if side == "a":
        got = outcome(facts(A_ID, cluster=records.cluster, alone=True), facts(B_ID, empty=True))
        assert (got.kind, got.caller_introduces, got.founds) == (Kind.JOIN, True, False)
        return
    duo = Duo(
        a_facts=facts(A_ID, cluster=records.cluster, alone=True), a_records=records,
        b_facts=facts(B_ID, empty=True, size=0),
    )  # fmt: skip
    duo.begin().press("a").press("b")
    assert duo.b.stage is Stage.PAIRED and duo.b.records.cluster == records.cluster
    assert duo.a.records.founding == records.founding


def test_a_lone_newcomer_joining_another_cluster_keeps_its_old_one_aside():
    """The newcomer was alone in its cluster: it takes the other's, and its old records are kept
    aside (`aside`), only to hand out the removals it made there."""
    t = 1_765_000_000_000
    mine = cluster.Records.start(cluster.found(A_KEY, LIB_A, A_ID, "Laptop", t))
    mine = mine.add(
        [cluster.introduce(A_KEY, mine.cluster, C_ID, C_KEY.public, "C", t + 1)]
    ).records
    mine = mine.add([mine.removal(A_KEY, fp(C_KEY), t + 2)]).records  # alone now, owing it
    theirs = cluster.Records.start(cluster.found(B_KEY, LIB_A, B_ID, "Desktop", t))
    theirs = theirs.add(
        [cluster.introduce(B_KEY, theirs.cluster, M_ID, M_KEY.public, "M", t + 1)]
    ).records
    duo = Duo(
        a_facts=facts(A_ID, cluster=mine.cluster, alone=True), a_records=mine,
        b_facts=facts(B_ID, cluster=theirs.cluster), b_records=theirs,
    )  # fmt: skip
    duo.begin().press("a").press("b")
    assert duo.a.stage is Stage.PAIRED and duo.a.records.cluster == theirs.cluster
    assert duo.a.aside == cluster.Aside(mine, fp(A_KEY)) and duo.b.aside is None
    assert duo.a.aside.owed(A_ID, ())  # still owed, from aside


# ---------- the re-key question, asked only where it is asked (re-review of S2, finding 1)


def desktop_listening(records, requests=None, again=None):
    """Desktop (B, a member of `records`) answering a call, its Requests and `again` as given."""
    mine = facts(B_ID, cluster=records.cluster)
    return Pairing(Me(B_ID, "Desktop", B_KEY), Clock(), lambda: mine, lambda: records,
                   requests=requests, again=again, random=numbers(NB))  # fmt: skip


def answered(p, key, computer, name="Phone"):
    """A caller under `key`, saying `computer`, through Pair on both and its facts."""
    out = p.begin(False, B_KEY, key.public, computer)
    if p.ended:
        return out
    n = b"\x77" * 32
    p.receive(wire.Commit(name, pairing.commitment(n, key.public, B_KEY.public)).to_wire())
    p.receive(wire.Reveal(n).to_wire())
    p.pair()
    p.tick()
    p.receive(wire.Confirm().to_wire())
    return p.receive(facts(computer, empty=True, size=0).to_wire())


def test_a_request_asks_the_re_key_naming_the_member_as_the_records_hold_it():
    """b05 item 3: a key of its own under Laptop's id, its commit naming itself "Phone": the
    request asks "Pair 'Laptop' again …", the member as this copy's records name it."""
    records = three()
    p = desktop_listening(records, Requests(B_ID, Clock()))
    answered(p, M_KEY, A_ID, name="Phone")
    assert p.again == A_ID and p.asked_name == "Laptop" and p.other_name == "Phone"
    assert pairing.request_title(p.asked_name, again=True) == "Pair 'Laptop' again?"


@pytest.mark.parametrize("asked", [False, True])
def test_a_call_kept_in_the_panels_place_re_keys_only_what_pair_again_asked(asked):
    """b05 item 4: Desktop's panel on "Phone" (its key), Phone calls back under Laptop's lower id
    and is kept in the panel's place: no request asked "It has a new key", so Pair on both ends
    "new key" with Laptop's key in; a panel opened by Pair again on Laptop's line re-keys it."""
    records = three()
    r = Requests(B_ID, Clock())
    r.pick(fp(M_KEY))
    p = desktop_listening(records, r, again=A_ID if asked else None)
    answered(p, M_KEY, A_ID)
    assert p.instead
    if asked:
        assert p.records.work_out().member(A_ID).fingerprint == fp(M_KEY)
        return
    assert p.again is None and p.ended == pairing.NEW_KEY and p.records is None
    assert records.work_out().member(A_ID).fingerprint == fp(A_KEY)


@pytest.mark.parametrize("again", [None, A_ID])
def test_a_members_own_key_under_another_members_id_moves_no_one(again):
    """b05 item 5: Studio-PC's own key (C) calling under the founder Laptop's id (A): it is never
    asked about as a new key, and even with Pair again pressed on Laptop's line the pairing ends;
    no member moves."""
    records = three()
    p = desktop_listening(records, Requests(B_ID, Clock()), again=again)
    answered(p, C_KEY, A_ID)
    assert p.again == again and not pairing.new_key(records.work_out(), A_ID, fp(C_KEY))
    assert p.ended == session.MALFORMED and p.ending.detail == "a member's key under another id"
    assert p.records is None


# ---------- no lock-out of the computers the person picks (re-review of S2, finding 2)

LOW_ID = "00000000-0000-4000-8000-000000000001"  # a caller id lower than this computer's
HIGH_ID = "ffffffff-0000-4000-8000-000000000002"  # this computer's, above every caller's


@pytest.mark.parametrize("held", ["backing off", "key ignored", "address ignored", "nothing"])
def test_the_picked_computer_gets_through_whatever_is_ignored_or_held_back(held):
    """b02 items 2 and 4, b06 item 2: the key this computer's panel is on is asked about before
    Cancel's list and the back-off: its call crossing this computer's own is kept as the crossing
    rule says, never "busy"."""
    r, clock = a_requests(HIGH_ID)
    if held == "backing off":
        strikes(r, clock, 6)
    elif held == "key ignored":
        r.ask(fp(A_KEY), LOW_ID, "192.168.1.41:50000")
        r.cancel(fp(A_KEY), "192.168.1.41:50000")
    elif held == "address ignored":  # another key, from the laptop's address, canceled
        r.ask(fp(M_KEY), C_ID, "192.168.1.41:61234")
        r.cancel(fp(M_KEY), "192.168.1.41:61234")
    r.pick(fp(A_KEY))
    assert r.ask(fp(A_KEY), LOW_ID, "192.168.1.41:50001") == INSTEAD
    r2, clock2 = a_requests(LOW_ID)  # the lower id here: its own call is the one kept
    strikes(r2, clock2, 6)
    r2.pick(fp(A_KEY))
    assert r2.ask(fp(A_KEY), HIGH_ID, "a") == CROSSED


def test_find_computers_forgets_what_cancel_ignored():
    """b02 item 2: a request from the laptop's address under another key, canceled: the real
    laptop was busy for 30 minutes, even after Find computers; Find computers now forgets it."""
    r, clock = a_requests()
    r.ask(fp(M_KEY), C_ID, "192.168.1.41:61234")
    r.cancel(fp(M_KEY), "192.168.1.41:61234")
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41:50000") == BUSY
    r.find()
    assert not r.ignoring(fp(M_KEY), "192.168.1.41:1")
    assert r.ask(fp(A_KEY), A_ID, "192.168.1.41:50000") == SHOW


def test_a_pick_drops_a_request_open_from_elsewhere():
    """b02 item 5: a request open, then a pick (Pair again on a line, no Find first) and the
    picked key's call back: two were live at once. A pick drops the open one, as Find does."""
    r, _ = a_requests(HIGH_ID)
    assert r.ask(fp(C_KEY), C_ID, "c") == SHOW
    dropped = r.pick(fp(M_KEY))
    assert dropped.fingerprint == fp(C_KEY) and r.open is None
    assert r.ask(fp(M_KEY), LOW_ID, "m") == INSTEAD and r.open.fingerprint == fp(M_KEY)
    assert r.pick(None) is None and r.pick(fp(A_KEY)).fingerprint == fp(M_KEY)


@pytest.mark.parametrize("find", [True, False])
def test_a_flood_of_requests_never_keeps_out_computers_that_pick_each_other(find):
    """b02 items 1 and 1b: an attacker calling the moment the back-off lets it, holding the slot
    its minute, kept the owner's laptop busy 30 times of 30 (60 of 60 with no Find). The busy line
    now says to pick this computer there: the laptop, picked here, is never busy."""
    clock = Clock()
    r = Requests(HIGH_ID, clock)
    live, busy, through = None, 0, 0
    for minute in range(30):
        if find:
            r.find()
        r.pick(fp(A_KEY))  # the person picks the laptop here, as the busy line says there
        for second in range(60):
            if live is not None:
                live.tick()
                live = None if live.ended else live
            if live is None and not r.backing_off():
                key = keys.key_from_seed(hashlib.sha256(b"f%d.%d" % (minute, second)).digest())
                live = Pairing(Me(HIGH_ID, "Desktop", B_KEY), clock, lambda: facts(HIGH_ID),
                               requests=r, random=numbers(NB))  # fmt: skip
                if not live.begin(False, B_KEY, key.public, C_ID):
                    live = None
            if second == 30:
                laptop = Pairing(Me(HIGH_ID, "Desktop", B_KEY), clock, lambda: facts(HIGH_ID),
                                 requests=r, random=numbers(NB))  # fmt: skip
                laptop.begin(False, B_KEY, A_KEY.public, LOW_ID)
                busy += laptop.ended == BUSY
                through += laptop.instead
                laptop.closed(session.LOST, False)
            clock.advance(1.0)
        r.pick(None)
    assert busy == 0 and through == 30
    assert pairing.ended_text(Ending(BUSY, True), "Desktop") == (
        "Desktop is busy.", "Press Find computers there and pick this computer.",
    )  # fmt: skip


@pytest.mark.parametrize(("every", "shown"), [(3600, 11), (600, 6 * 6), (60, 3 * 60), (10, 360)])
def test_the_bound_is_per_start_over_as_r20_10_states_it(every, shown):
    """b06 item 1 (re-review of S2, finding 4): R20.10 states the bound per start-over: each
    Find computers pressed here lets in at most 3 guesses in its first minute, 6 in its first 10
    and 11 in its first hour. A caller dropping each request at once, calling every tenth of a
    second for an hour, while Find computers is pressed every `every` seconds."""
    clock = Clock()
    r = Requests(B_ID, clock)
    got = 0
    for tenth in range(36000):
        if tenth % (every * 10) == 0:
            r.find()
        fingerprint = hashlib.sha256(b"b%d" % tenth).hexdigest()  # a fresh key each call
        if r.ask(fingerprint, C_ID, "10.0.0.9:4000") == SHOW:  # shown: a guess, then dropped
            got += 1
            r.aborted()  # as the pairing tells it (test_which_ends_of_a_request_back_off)
            r.ended(fingerprint)
        clock.advance(0.1)
    assert got == shown


# ---------- the clusters kept aside (re-review of S2, findings 3 and 5)

T_ASIDE = 1_765_000_000_000
D_KEY, L_KEY, PHONE_KEY, PLANTED_KEY = (
    keys.key_from_seed(bytes([n]) * 32) for n in (40, 41, 42, 43)
)
D_ID, L_ID, PHONE_ID = A_ID, C_ID, M_ID


def desktop_c1(left=False):
    """C1: Desktop founded it with Laptop, then unpaired Laptop (and, `left`, itself)."""
    r = cluster.Records.start(cluster.found(D_KEY, LIB_A, D_ID, "Desktop", T_ASIDE))
    r = r.add([cluster.introduce(D_KEY, r.cluster, L_ID, L_KEY.public, "Laptop", T_ASIDE + 1)])
    r = r.records
    r = r.add([r.removal(D_KEY, fp(L_KEY), T_ASIDE + 2)]).records
    if left:
        r = r.add([r.removal(D_KEY, fp(D_KEY), T_ASIDE + 3)]).records
    return r


def test_keep_aside_one_per_cluster_while_a_removal_is_owed_at_most_eight():
    c1 = desktop_c1()
    a = cluster.Aside(c1, fp(D_KEY))
    (owed,) = a.owed(D_ID, ())
    assert owed.computer == L_ID
    assert cluster.keep_aside((a,), a, D_ID, ()) == (a,)  # one per cluster
    assert cluster.keep_aside((a,), None, D_ID, {owed.removal}) == ()  # delivered: dropped
    others = []
    for n in range(10):
        r = cluster.Records.start(cluster.found(D_KEY, LIB_A, D_ID, "Desktop", T_ASIDE + 10 + n))
        r = r.add([cluster.introduce(D_KEY, r.cluster, L_ID, L_KEY.public, "L", T_ASIDE + 30)])
        r = r.records
        others.append(cluster.Aside(r.add([r.removal(D_KEY, fp(L_KEY), T_ASIDE + 40)]).records,
                                    fp(D_KEY)))  # fmt: skip
    kept = cluster.keep_aside(others[:9], others[9], D_ID, ())
    assert kept == tuple(others[2:]) and len(kept) == cluster.MAX_ASIDE  # the oldest went first
    assert a.proof(fp(PHONE_KEY)) == () and a.removes(fp(L_KEY)) and not a.removes(fp(D_KEY))


def test_this_copys_key_in_a_cluster_it_leaves():
    """Its own key while that is in; else the key under its id that removed itself (it left, then
    made a new key); else its own key."""
    new = fp(B_KEY)
    assert cluster.aside_key(desktop_c1(), D_ID, fp(D_KEY)) == fp(D_KEY)
    assert cluster.aside_key(desktop_c1(left=True), D_ID, new) == fp(D_KEY)
    assert cluster.aside_key(desktop_c1(), L_ID, new) == new


def test_a_copy_out_of_its_cluster_founding_anew_keeps_the_old_one_aside():
    """b04 part D (finding 5a): Desktop unpaired Laptop, then left C1 itself, made a new key and
    paired Studio-PC as founder of a new cluster: nothing was kept aside, and Laptop was never
    told. The old cluster is kept aside, under the key Desktop signed with there."""
    c1 = desktop_c1(left=True)
    duo = Duo(
        a_facts=facts(D_ID, former=c1.cluster), a_records=c1,
        b_facts=facts(B_ID, empty=True, size=0), a_key=keys.key_from_seed(b"\x44" * 32),
    )  # fmt: skip
    duo.begin().press("a").press("b")
    assert duo.a.outcome.founds and duo.a.outcome.caller_introduces
    assert duo.a.records.cluster != c1.cluster
    assert duo.a.aside == cluster.Aside(c1, fp(D_KEY))
    assert [d.computer for d in duo.a.aside.owed(D_ID, ())] == [L_ID]


def listener_refusing(records, aside, caller_key, computer, library=LIB_A):
    """Desktop listening for `sync` with these records and asides; a caller's proof under
    `caller_key` and `computer`: Desktop's Closed and its bye."""
    s = Session(Role.LISTENER, Me(D_ID, "Desktop", D_KEY), session.Cluster(), Clock(),
                nonce=b"\x05" * 32, records=records, aside=aside)  # fmt: skip
    s.start()
    s.receive(wire.encode(wire.Hello((1,), 1, 0, why="sync").to_wire()))
    sig = keys.sign(
        caller_key, keys.PROOF, session.proof_message(D_KEY.public, library, b"\x05" * 32)
    )
    proof = wire.Proof(computer, library, caller_key.public, sig).to_wire()
    step = s.receive(wire.encode(proof))
    bye = next(m for m in step.send if m["type"] == "bye")
    if not s.closed:  # a removed key's: waiting for its bye (A8.9), which never comes here
        step = s.end()
    closed = next(e for e in step.events if isinstance(e, Closed))
    return closed, bye


def test_a_refusal_hands_a_key_under_the_removed_id_the_removal_kept_aside():
    """b04 part E (finding 5b): the laptop, unpaired from a cluster Desktop left, calls under a new
    key: refused, its bye carried the removal of its id when C1 was Desktop's own, nothing when
    C1 was aside. Now the aside's removals of that id go with it too."""
    y = cluster.Records.start(cluster.found(D_KEY, LIB_A, D_ID, "Desktop", T_ASIDE + 100))
    aside = (cluster.Aside(desktop_c1(), fp(D_KEY)),)
    new_laptop = keys.key_from_seed(b"\x45" * 32)
    closed, bye = listener_refusing(y, aside, new_laptop, L_ID)
    assert closed.reason == session.NOT_IN_CLUSTER
    kinds = [r["kind"] for r in bye["records"]]
    assert kinds[-1] == "removal" and bye["records"][-1]["computer"] == L_ID
    closed, bye = listener_refusing(y, aside, L_KEY, L_ID)  # its old key: removed, told so
    assert closed.reason == session.REMOVED and bye["records"][-1]["removed"] == fp(L_KEY)


def test_only_removals_this_copy_signed_in_a_cluster_it_left_are_handed_out():
    """b04 part B (finding 5c): a cluster that held, under Desktop's id, a key Desktop never had
    (planted by a hostile member) and a "removal" of the phone by it: once aside, deliveries
    listed calls to the phone, and Desktop refused the phone as removed. Only what Desktop's own
    key there signed counts."""
    r = cluster.Records.start(cluster.found(PLANTED_KEY, LIB_A, M_ID, "Studio", T_ASIDE))
    r = r.add([
        cluster.introduce(PLANTED_KEY, r.cluster, D_ID, D_KEY.public, "Desktop", T_ASIDE + 1),
        cluster.introduce(PLANTED_KEY, r.cluster, PHONE_ID, PHONE_KEY.public, "Phone", T_ASIDE + 2),
        cluster.introduce(PLANTED_KEY, r.cluster, D_ID, C_KEY.public, "Desktop", T_ASIDE + 3),
    ]).records  # fmt: skip
    r = r.add([cluster.remove(C_KEY, r.cluster, fp(PHONE_KEY), PHONE_ID, (), T_ASIDE + 4)]).records
    assert [d.computer for d in cluster.deliveries(r, D_ID, ())] == [PHONE_ID]  # any key, its id
    aside = (cluster.Aside(r, fp(D_KEY)),)
    assert aside[0].owed(D_ID, ()) == () and not aside[0].removes(fp(PHONE_KEY))
    y = cluster.Records.start(cluster.found(D_KEY, LIB_A, D_ID, "Desktop", T_ASIDE + 100))
    closed, bye = listener_refusing(y, aside, PHONE_KEY, PHONE_ID)
    assert closed.reason == session.NOT_IN_CLUSTER and "records" not in bye


def test_a_second_copy_here_says_so():
    """R20.11 (the review of S3, finding 4): the folder to fill would be a second copy of a
    library another folder on this computer holds."""
    e = pairing.Ending(pairing.HELD_HERE)
    assert pairing.ended_text(e, "Desktop") == (
        "Another folder on this computer syncs Desktop's library.",
        "Pairing a second copy of it comes in a later version. Nothing changed.",
    )


def test_a_library_whose_size_cant_be_read_isnt_taken_by_an_empty_folder():
    """The review of S3, finding 9: a size that can't be read was said as 0, and the room check
    passed; it is said as too large for any disk, and the pairing ends saying so on both."""
    o = outcome(facts(A_ID, LIB_A, size=pairing.UNKNOWN_SIZE), facts(B_ID, LIB_B, empty=True))
    assert o.kind is Kind.NO_ROOM and o.needed == pairing.UNKNOWN_SIZE
    here = pairing.Ending(pairing.NO_ROOM, filled_here=True, needed=pairing.UNKNOWN_SIZE)
    there = pairing.Ending(pairing.NO_ROOM, filled_here=False, needed=pairing.UNKNOWN_SIZE)
    assert pairing.ended_text(here, "Desktop") == (
        "The size of Desktop's library couldn't be read.",
        "Nothing was written.",
    )
    assert pairing.ended_text(there, "Laptop") == (
        "This library's size couldn't be read.",
        "Nothing was written.",
    )
    same = outcome(facts(A_ID, LIB_A, size=pairing.UNKNOWN_SIZE), facts(B_ID, LIB_A))
    assert same.kind is not Kind.NO_ROOM  # a copy of the library takes nothing in


# ---------- two libraries made one (R20.22, S13) ----------


def asking(**kw):
    """Both pressed Pair, Laptop (the caller) holding 1,020 songs of its own, Desktop 1,412."""
    kw.setdefault("a_facts", facts(A_ID, LIB_A, songs=1020))
    kw.setdefault("b_facts", facts(B_ID, LIB_B, songs=1412))
    return Duo(**kw).begin().press("a").press("b")


def test_only_the_computer_that_asked_is_asked_and_nothing_is_written_before():
    duo = asking()
    assert duo.a.stage is Stage.ASKING and duo.b.stage is Stage.EXCHANGING
    assert pairing.combine_text("Desktop", *duo.a.songs) == (
        "Desktop's library and this one will become one",
        "1,020 songs here, 1,412 there. Songs on one side go to the other; songs that differ are "
        "listed to settle.",
    )
    assert duo.b.waits_to_combine and not duo.a.waits_to_combine
    assert duo.a.records is duo.b.records is None
    assert "records" not in duo.types("a") + duo.types("b")


def test_combine_makes_them_one_under_the_askers_id_when_neither_is_paired():
    duo = asking()
    duo.a.combine()
    duo.deliver("a", duo.a.tick())
    assert duo.a.ended == duo.b.ended == PAIRED
    assert duo.b.outcome.library == LIB_A and duo.b.outcome.takes
    assert duo.a.records.fingerprints == duo.b.records.fingerprints
    assert pairing.paired_text("Desktop", duo.a) == (
        "Paired with Desktop",
        "Comparing 1,020 songs here with 1,412 there. Songs that differ are listed in Needs "
        "attention.",
    )
    assert pairing.paired_text("Laptop", duo.b)[1].startswith(
        "Comparing 1,412 songs here with 1,020"
    )
    duo.a.combine()  # pressed again: nothing
    assert duo.a.tick() == []


def test_combine_from_a_newcomer_waits_for_the_others_records():
    records = cluster.Records.start(cluster.found(B_KEY, LIB_B, B_ID, "Desktop", 1_765_000_000_000))
    duo = asking(b_facts=facts(B_ID, LIB_B, records.cluster, alone=True), b_records=records)
    assert duo.a.stage is Stage.ASKING and not duo.a.introducing
    duo.a.combine()
    duo.deliver("a", duo.a.tick())
    assert duo.a.ended == duo.b.ended == PAIRED and duo.a.outcome.library == LIB_B


def test_cancel_there_ends_it_on_both_with_nothing_written():
    duo = asking()
    duo.a.cancel()
    duo.b.closed(CANCELED, True)
    assert duo.a.records is duo.b.records is None
    assert pairing.ended_text(duo.b.ending, "Laptop") == ("Laptop canceled", NOTHING)


def test_the_question_has_five_minutes_and_says_so_on_both_when_left():
    duo = asking()
    duo.clock["a"].advance(61.0)
    assert duo.a.tick() == [] and duo.a.stage is Stage.ASKING  # past the other steps' minute
    duo.clock["a"].advance(240.0)
    duo.a.tick()
    duo.b.closed(UNANSWERED, True)
    assert pairing.ended_text(duo.a.ending, "Desktop") == ("Combine wasn't answered", NOTHING)
    assert pairing.ended_text(duo.b.ending, "Laptop") == ("Laptop didn't answer", NOTHING)


def test_records_or_a_combine_out_of_turn_end_it():
    duo = asking()
    records, _ = introducer_records()
    duo.b.receive(wire.Records(records=(records.founding.to_json(),)).to_wire())
    assert duo.b.ended == session.OUT_OF_STEP  # before the one who was asked said so
    duo = asking()
    duo.a.receive(wire.Combine().to_wire())  # the one asked is never told
    assert duo.a.ended == session.OUT_OF_STEP
    duo = Duo(a_facts=facts(A_ID, empty=True)).begin().press("a")
    duo.b.receive(wire.Combine().to_wire())  # nothing to combine
    assert duo.b.ended == session.OUT_OF_STEP
