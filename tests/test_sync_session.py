"""One sync connection's steps (src/musikata_core/sync/session.py; A8.6, R20.3, R20.4): two
sessions wired to each other in memory, each with a clock of its own, for every purpose, every way
two computers can stand to each other, every pair of versions and clocks near and past 5 minutes
apart; the caller's proof against a machine in the middle, a replay and the wrong context; what an
unpaired caller is told (nothing of the library); messages out of order, unknown and malformed; the
heartbeat and the clocks over time, jumps included; a connection cut at every step; and one whole
session over real TLS 1.3 between two keys.

Why: the session decides who a computer is before anything of the library is said or changed. A
step taken out of turn, a proof that passes where it shouldn't, or a library id said to a stranger
is a hole no later slice can close (testing.md, "Shapes": `sync.session`)."""

import contextlib
import itertools
import ssl
from collections import deque
from datetime import UTC, datetime, timedelta

import nacl.signing
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from test_sync_keys import calling, listening

from musikata_core.sync import keys, session, wire
from musikata_core.sync.session import (
    ANOTHER_LIBRARY,
    BAD_PROOF,
    BROKEN,
    DONE,
    LOST,
    MALFORMED,
    NAME,
    NEW_KEY,
    NEWER,
    NO_COMMON,
    NOT_ACCEPTED,
    NOT_IN_CLUSTER,
    OLDER,
    OUT_OF_STEP,
    PAIR,
    REMOVED,
    SYNC,
    THIS_COMPUTER,
    TIMED_OUT,
    UNKNOWN_PURPOSE,
    ClockCompared,
    Closed,
    Cluster,
    Greeted,
    LogReceived,
    Me,
    Named,
    NotUnderstood,
    PairingBegun,
    Ready,
    Received,
    Role,
    Session,
    Standing,
)

T0 = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
CALLER_KEY = keys.key_from_seed(b"\x01" * 32)
LISTENER_KEY = keys.key_from_seed(b"\x02" * 32)
NEW_CALLER_KEY = keys.key_from_seed(b"\x03" * 32)
NEW_LISTENER_KEY = keys.key_from_seed(b"\x04" * 32)
STRANGER_KEY = keys.key_from_seed(b"\x05" * 32)
THIRD_KEY = keys.key_from_seed(b"\x06" * 32)
CALLER_ID = "a1a1a1a1-0000-4000-8000-000000000001"
LISTENER_ID = "b2b2b2b2-0000-4000-8000-000000000002"
THIRD_ID = "c3c3c3c3-0000-4000-8000-000000000003"
LIBRARY = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
OTHER_LIBRARY = "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c"
NONCE = bytes(range(32))
PASSES = frozenset({"offer"})
MINUTE = 60_000  # ms


def fp(key: keys.Key) -> str:
    return keys.fingerprint(key.public)


class Clock:
    """A computer's clock: monotonic seconds, and a UTC time that can be set apart from the
    others' (skew) and jump on its own."""

    def __init__(self, skew_ms: int = 0):
        self.mono = 1000.0
        self.wall = T0 + timedelta(milliseconds=skew_ms)

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, seconds: float):
        self.mono += seconds
        self.wall += timedelta(seconds=seconds)

    def jump(self, ms: int):
        self.wall += timedelta(milliseconds=ms)


class FakePairing:
    """A8.8 stands behind this (#177): it says a commit when begun; its request ends unanswered a
    minute after (on the clock it is given), when a message asks it to ("words didn't match"), or
    when cancelled; a `confirm` answers it (no minute after that)."""

    types = frozenset({"commit", "reveal", "confirm"})

    def __init__(self, clock=None):
        self.clock, self.begun, self.got = clock, [], []
        self.ended, self.since, self.answered = None, None, False

    @property
    def deadline(self):
        if self.since is None or self.answered or self.ended:
            return None
        return self.since + 60.0

    def begin(self, calling, own, other, computer):
        self.begun.append((calling, own.public, other))
        self.computer = computer
        self.since = self.clock.monotonic() if self.clock else None
        return [{"type": "commit", "calling": calling}]

    def receive(self, message):
        self.got.append(message)
        self.answered = self.answered or message["type"] == "confirm"
        if message.get("end"):
            self.ended = "words didn't match"
            return [{"type": "reveal"}]
        return []

    def tick(self):
        if self.deadline is not None and self.clock.monotonic() >= self.deadline:
            self.ended = "unanswered"
        return []

    def cancel(self):
        self.ended = "cancelled"

    farewell = ()

    def closed(self, reason, by_other, records=()):
        self.told = (reason, by_other)


def members(*pairs, library=LIBRARY, removed=()):
    return Cluster(library, dict(pairs), frozenset(fp(k) for k in removed))


PAIRED = members((CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)))


class Link:
    """A caller and a listener wired to each other in memory: what one sends is fed to the other,
    each one-way trip moving both clocks on by its time."""

    def __init__(
        self,
        why=SYNC,
        caller_cluster=PAIRED,
        listener_cluster=PAIRED,
        caller_versions=(1,),
        listener_versions=(1,),
        skew_ms=0,
        trip=(0.0, 0.0),
        caller_key=CALLER_KEY,
        listener_key=LISTENER_KEY,
        nonce=NONCE,
    ):
        self.clocks = {"caller": Clock(), "listener": Clock(skew_ms)}
        self.pairing = {side: FakePairing(clock) for side, clock in self.clocks.items()}
        self.trip = trip
        self.sides = {
            "caller": Session(
                Role.CALLER,
                Me(CALLER_ID, "Laptop", caller_key, caller_versions),
                caller_cluster,
                self.clocks["caller"],
                why=why,
                other_key=listener_key.public,
                pairing=self.pairing["caller"],
                passes=PASSES,
            ),
            "listener": Session(
                Role.LISTENER,
                Me(LISTENER_ID, "Studio-PC", listener_key, listener_versions),
                listener_cluster,
                self.clocks["listener"],
                nonce=nonce,
                pairing=self.pairing["listener"],
                passes=PASSES,
            ),
        }
        self.events = {"caller": [], "listener": []}
        self.sent = {"caller": [], "listener": []}
        self.queue = deque()
        self.delivered = []  # (to, bytes), in order

    @property
    def caller(self):
        return self.sides["caller"]

    @property
    def listener(self):
        return self.sides["listener"]

    def out(self, side, step):
        self.events[side] += step.events
        self.sent[side] += step.send
        if step.send:
            self.queue.append(("listener" if side == "caller" else "caller", step.bytes()))

    def start(self):
        self.out("listener", self.listener.start())
        self.out("caller", self.caller.start())
        return self.run()

    def run(self, drop=lambda n: False):
        while self.queue:
            to, data = self.queue.popleft()
            self.advance_clocks(self.trip[0] if to == "listener" else self.trip[1])
            if drop(len(self.delivered)):
                self.delivered.append((to, b""))
                continue
            self.delivered.append((to, data))
            self.out(to, self.sides[to].receive(data))
        return self

    def advance_clocks(self, seconds):
        for clock in self.clocks.values():
            clock.advance(seconds)

    def wait(self, seconds, step=1.0):
        """Time passing in steps, each side ticked and what they say delivered."""
        for _ in range(round(seconds / step)):
            self.advance_clocks(step)
            for side in ("caller", "listener"):
                self.out(side, self.sides[side].tick())
            self.run()
        return self

    def outcome(self, side):
        events = self.events[side]
        if any(isinstance(e, Named) for e in events):
            return ("named", next(e.name for e in events if isinstance(e, Named)))
        closed = [e for e in events if isinstance(e, Closed)]
        if closed:
            return ("told" if closed[-1].by_other else "closed", closed[-1].reason)
        if any(isinstance(e, PairingBegun) for e in events):
            return ("pairing",)
        if any(isinstance(e, Ready) for e in events):
            ready = next(e for e in events if isinstance(e, Ready))
            clock = [e for e in events if isinstance(e, ClockCompared)][-1]
            return ("ready", ready.version, clock.off)
        return ("waiting",)


def of(events, kind):
    return [e for e in events if isinstance(e, kind)]


# ---------- every combination

VERSIONS = {
    "same": ((1,), (1,)),
    "overlapping": ((1, 2), (2, 3)),
    "caller older": ((1,), (2, 3)),
    "caller newer": ((3, 4), (1, 2)),
    "interleaved": ((1, 3), (2, 4)),
}
# how the two stand to each other: (the caller's cluster, the listener's, the caller's key, the
# listener's key), and what the caller and the listener make of the other for `sync`
RELATIONS = {
    "paired": (PAIRED, PAIRED, CALLER_KEY, LISTENER_KEY),
    "unpaired": (
        members((CALLER_ID, fp(CALLER_KEY)), (THIRD_ID, fp(THIRD_KEY)), library=OTHER_LIBRARY),
        members((LISTENER_ID, fp(LISTENER_KEY))),
        CALLER_KEY,
        LISTENER_KEY,
    ),
    "unpaired, nothing": (Cluster(), Cluster(), CALLER_KEY, LISTENER_KEY),
    "the caller's new key": (PAIRED, PAIRED, NEW_CALLER_KEY, LISTENER_KEY),
    "the listener's new key": (PAIRED, PAIRED, CALLER_KEY, NEW_LISTENER_KEY),
    "the caller removed": (
        PAIRED,
        members((LISTENER_ID, fp(LISTENER_KEY)), removed=[CALLER_KEY]),
        CALLER_KEY,
        LISTENER_KEY,
    ),
    "the listener removed": (
        members((CALLER_ID, fp(CALLER_KEY)), removed=[LISTENER_KEY]),
        PAIRED,
        CALLER_KEY,
        LISTENER_KEY,
    ),
    "the caller not yet joined there": (
        PAIRED,
        members((LISTENER_ID, fp(LISTENER_KEY)), (THIRD_ID, fp(THIRD_KEY))),
        CALLER_KEY,
        LISTENER_KEY,
    ),
    "another library there": (
        PAIRED,
        members(
            (CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)), library=OTHER_LIBRARY
        ),
        CALLER_KEY,
        LISTENER_KEY,
    ),
    "the caller's key under another id": (
        PAIRED,
        members((THIRD_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY))),
        CALLER_KEY,
        LISTENER_KEY,
    ),
}
# for `sync`: the caller's own verdict on the listener's key (None: a member's, so it proves), and
# the listener's on the caller's proof (None: welcomed)
VERDICTS = {
    "paired": (None, None),
    "unpaired": (NOT_IN_CLUSTER, None),
    "unpaired, nothing": (NOT_IN_CLUSTER, None),
    "the caller's new key": (None, NEW_KEY),
    "the listener's new key": (NOT_IN_CLUSTER, None),  # the side it calls sees it, not the caller
    "the caller removed": (None, REMOVED),
    "the listener removed": (REMOVED, None),
    "the caller not yet joined there": (None, NOT_IN_CLUSTER),
    "another library there": (None, ANOTHER_LIBRARY),
    "the caller's key under another id": (None, NOT_IN_CLUSTER),
}
SKEWS = [
    0,
    299_000,
    -299_000,
    300_000,
    -300_000,
    300_001,
    -300_001,
    301_000,
    -301_000,
    3 * 3600_000,
]


def expected(why, relation, versions, skew):
    caller_v, listener_v = VERSIONS[versions]
    mine, theirs = (
        session.common_version(caller_v, listener_v),
        session.common_version(listener_v, caller_v),
    )
    if isinstance(mine, str):
        return ("closed", mine), ("closed", theirs)
    if why == NAME:
        return ("named", "Studio-PC"), ("closed", DONE)
    if why == PAIR:
        return ("pairing",), ("pairing",)
    by_caller, by_listener = VERDICTS[relation]
    if by_caller:  # each side keeps the precise reason; the other is told only "not accepted"
        return ("closed", by_caller), ("told", NOT_ACCEPTED)
    if by_listener:
        return ("told", NOT_ACCEPTED), ("closed", by_listener)
    off = abs(skew) > 5 * MINUTE
    return ("ready", mine, off), ("ready", mine, off)


def link_for(why, relation, versions, skew=0):
    caller_cluster, listener_cluster, caller_key, listener_key = RELATIONS[relation]
    caller_v, listener_v = VERSIONS[versions]
    return Link(
        why, caller_cluster, listener_cluster, caller_v, listener_v, skew, (0.0, 0.0),
        caller_key, listener_key,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("why", "relation"), list(itertools.product(PURPOSES := (NAME, PAIR, SYNC), RELATIONS))
)
def test_every_purpose_standing_versions_and_clock_ends_as_a8_6_says(why, relation):
    """Shapes: each purpose × the listener's key the one expected, a member's, a removed one, a
    stranger's, a known id's new key × versions shared, none shared, one newer × clocks equal, 4:59
    and 5:01 apart either way, exactly 5:00, a millisecond past it, and hours apart."""
    for versions, skew in itertools.product(VERSIONS, SKEWS):
        link = link_for(why, relation, versions, skew).start()
        got = link.outcome("caller"), link.outcome("listener")
        assert got == expected(why, relation, versions, skew), (versions, skew)
        if got[0][0] == "ready":
            (caller_clock,) = of(link.events["caller"], ClockCompared)
            (listener_clock,) = of(link.events["listener"], ClockCompared)
            assert (caller_clock.offset_ms, listener_clock.offset_ms) == (skew, -skew)
            assert link.caller.other == LISTENER_ID and link.listener.other == CALLER_ID


@pytest.mark.parametrize(("why", "relation"), list(itertools.product(PURPOSES, RELATIONS)))
def test_an_unpaired_caller_is_told_nothing_of_the_library_or_the_listener(why, relation):
    """R20.3, A8.6: every message a listener sends a caller it hasn't welcomed is its hello (the
    versions, the log format, the time, the nonce), its name for `name`, the pairing's for `pair`,
    `unknown`, `clock-reply` never, and `bye`: never the library id, its own id, or a key."""
    secrets = [LIBRARY, OTHER_LIBRARY, LISTENER_ID, THIRD_ID]
    secrets += [fp(k) for k in (CALLER_KEY, LISTENER_KEY, THIRD_KEY)]
    secrets += [k.public.hex() for k in (LISTENER_KEY, THIRD_KEY)]
    for versions in VERSIONS:
        link = link_for(why, relation, versions)
        link.start()
        link.queue.append(("listener", wire.encode({"type": "offer", "library": LIBRARY})))
        link.queue.append(("listener", wire.encode({"type": "what's new"})))
        link.run()
        if any(isinstance(e, Ready) for e in link.events["listener"]):
            continue
        said = link.sent["listener"]
        assert {m["type"] for m in said} <= {"hello", "name", "bye", "unknown", "commit"}, said
        for message in said:
            if message["type"] == "hello":
                assert set(message) == {"type", "versions", "log_format", "time", "nonce"}
            text = repr(message).lower()
            assert not any(s.lower() in text for s in secrets), message


@pytest.mark.parametrize("relation", RELATIONS)
def test_a_caller_says_the_library_id_only_to_a_members_key_and_never_to_pair(relation):
    """A8.6: the library id is said only after the listener's key has been checked: never in a
    caller's hello, never to a stranger's key, never for `pair` or `name`."""
    for why in PURPOSES:
        link = link_for(why, relation, "same").start()
        member = link.caller.cluster.member_of(keys.fingerprint(link.caller.other_key))
        for message in link.sent["caller"]:
            told = LIBRARY in repr(message) or OTHER_LIBRARY in repr(message)
            assert not told or (why == SYNC and member and message["type"] == "proof"), message
        assert set(link.sent["caller"][0]) == {"type", "versions", "log_format", "time", "why"}


# ---------- the proof


def drive(listener, *messages):
    """Messages fed to a listener one by one; what it sent and what happened."""
    sent, events = [], []
    for m in messages:
        step = listener.receive(wire.encode(m) if isinstance(m, dict) else m)
        sent += step.send
        events += step.events
    return sent, events


def a_listener(cluster=PAIRED, nonce=NONCE, key=LISTENER_KEY, clock=None, pairing=None):
    clock = clock or Clock()
    s = Session(
        Role.LISTENER,
        Me(LISTENER_ID, "Studio-PC", key),
        cluster,
        clock,
        nonce=nonce,
        pairing=pairing or FakePairing(clock),
        passes=PASSES,
    )
    s.start()
    return s


def a_caller(why=SYNC, cluster=PAIRED, other=LISTENER_KEY, clock=None, key=CALLER_KEY):
    clock = clock or Clock()
    return Session(
        Role.CALLER,
        Me(CALLER_ID, "Laptop", key),
        cluster,
        clock,
        why=why,
        other_key=other.public,
        pairing=FakePairing(clock),
        passes=PASSES,
    )


HELLO_SYNC = wire.Hello((1,), 1, 0, why=SYNC).to_wire()
HELLO_PAIR = wire.Hello((1,), 1, 0, why=PAIR).to_wire()


def proof(
    key=CALLER_KEY,
    listener=LISTENER_KEY,
    library=LIBRARY,
    nonce=NONCE,
    computer=CALLER_ID,
    claimed_library=None,
    claimed_key=None,
    sign=None,
):
    message = session.proof_message(listener.public, library, nonce)
    signature = sign(key, message) if sign else keys.sign(key, keys.PROOF, message)
    claimed = claimed_key or key
    return wire.Proof(
        computer, library if claimed_library is None else claimed_library, claimed.public, signature
    ).to_wire()


def test_a_proof_signs_the_listeners_fingerprint_the_library_and_the_nonce_after_its_context():
    """A8.6: what the caller's proof signs, byte for byte."""
    signed = session.proof_message(LISTENER_KEY.public, LIBRARY, NONCE)
    assert signed == bytes.fromhex(fp(LISTENER_KEY)) + LIBRARY.encode() + NONCE
    link = Link().start()
    sent = next(m for m in link.sent["caller"] if m["type"] == "proof")
    sig = bytes.fromhex(sent["signature"])
    assert keys.verify(CALLER_KEY.public, keys.PROOF, signed, sig)
    assert sent == proof()


def test_the_proof_checks_out_and_the_member_is_welcomed():
    listener = a_listener()
    sent, events = drive(listener, HELLO_SYNC)
    assert not listener.proved  # the edge caps such connections (A8.6, "At the edge")
    more, events = drive(listener, proof())
    sent += more
    assert listener.proved
    assert [m["type"] for m in sent] == ["hello", "welcome", "clock"]
    assert sent[1] == {"type": "welcome", "computer": LISTENER_ID, "library": LIBRARY}
    assert of(events, Ready) == [Ready(CALLER_ID, CALLER_KEY.public, 1, 1)]


BAD_PROOFS = {
    "over another nonce": proof(nonce=bytes(32)),
    "over another listener's fingerprint": proof(listener=THIRD_KEY),
    "over another library's id": proof(library=OTHER_LIBRARY, claimed_library=LIBRARY),
    "by another key than it names": proof(key=STRANGER_KEY, claimed_key=CALLER_KEY),
    "without the context": proof(sign=lambda k, m: nacl.signing.SigningKey(k.seed).sign(m)[:64]),
    "with an introduction's context": proof(sign=lambda k, m: keys.sign(k, "introduction", m)),
    "with a removal's context": proof(sign=lambda k, m: keys.sign(k, "removal", m)),
    "its signature flipped": {**proof(), "signature": "00" + proof()["signature"][2:]},
}


@pytest.mark.parametrize("bad", BAD_PROOFS)
def test_a_proof_that_doesnt_check_out_is_refused_before_anything_is_said(bad):
    """Shapes: the caller's proof over another nonce, another listener's fingerprint, another
    library's id, by another key; signed without the context or with another kind's (A8.4)."""
    listener = a_listener()
    sent, events = drive(listener, HELLO_SYNC, BAD_PROOFS[bad])
    assert [m["type"] for m in sent] == ["hello", "bye"]
    assert sent[1] == {"type": "bye", "reason": NOT_ACCEPTED}
    (closed,) = of(events, Closed)
    assert (closed.reason, closed.computer, closed.fingerprint) == (BAD_PROOF, None, None)
    assert not of(events, Ready) and listener.closed and listener.other is None


def test_a_proof_naming_another_library_is_refused_as_another_library():
    """Shapes: another library open on the listener (or asked by the caller)."""
    _, events = drive(a_listener(), HELLO_SYNC, proof(library=OTHER_LIBRARY))
    assert of(events, Closed)[0].reason == ANOTHER_LIBRARY


def test_a_proof_replayed_from_an_earlier_connection_fails():
    """Shapes: a proof replayed from an earlier connection: each listener's nonce is new."""
    first = Link(nonce=bytes([7]) * 32).start()
    recorded = next(m for m in first.sent["caller"] if m["type"] == "proof")
    assert first.outcome("listener")[0] == "ready"
    _, events = drive(a_listener(nonce=bytes([8]) * 32), HELLO_SYNC, recorded)
    assert of(events, Closed)[0].reason == BAD_PROOF


@pytest.mark.parametrize("why", [SYNC, PAIR])
def test_a_machine_in_the_middle_relaying_the_proof_to_another_listener_fails(why):
    """A8.6: the caller reaches the middle (its key, in TLS), which calls the real listener and
    relays everything both ways; the proof is over the middle's fingerprint, and the real listener
    refuses it, whatever the middle is to the caller (a member's key, a stranger's to pair)."""
    middle_key = THIRD_KEY
    cluster = members(
        (CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)), (THIRD_ID, fp(THIRD_KEY))
    )
    caller = a_caller(why, cluster, other=middle_key)
    listener = a_listener(cluster)
    to_listener = caller.start().bytes()
    to_caller = listener.receive(to_listener).bytes()  # the listener's hello, its nonce
    step = caller.receive(to_caller)
    assert any(m["type"] == "proof" for m in step.send)
    relayed = listener.receive(step.bytes())
    assert of(relayed.events, Closed)[0].reason == BAD_PROOF
    assert not of(relayed.events, Ready) and not of(relayed.events, PairingBegun)


@pytest.mark.parametrize("why", [SYNC, PAIR])
@pytest.mark.parametrize(
    ("key", "computer", "reason"),
    [
        (LISTENER_KEY, LISTENER_ID, THIS_COMPUTER),
        (LISTENER_KEY, CALLER_ID, THIS_COMPUTER),
        (STRANGER_KEY, LISTENER_ID, NOT_IN_CLUSTER),
        (CALLER_KEY, LISTENER_ID, NOT_IN_CLUSTER),  # a member's key claiming the listener's id
    ],
)
def test_a_proof_claiming_the_listeners_own_key_or_id_is_refused_never_naming_it(
    why, key, computer, reason
):
    """A8.5: an instance that turns out to be this computer is dropped; one claiming its id with
    another key is refused, and never named (no "Studio-PC has a new key" on its own line)."""
    library = LIBRARY if why == SYNC else ""
    hello = HELLO_SYNC if why == SYNC else HELLO_PAIR
    sent, events = drive(a_listener(), hello, proof(key=key, computer=computer, library=library))
    (closed,) = of(events, Closed)
    assert (closed.reason, closed.computer, closed.fingerprint) == (reason, None, fp(key))
    assert sent[-1] == {"type": "bye", "reason": NOT_ACCEPTED}
    assert not of(events, PairingBegun)


def test_the_signature_is_checked_before_anything_the_proof_claims():
    """A garbage signature is a bad proof whatever it claims: the library, this computer's key or
    id, a member's id; a paired and an unpaired listener answer alike."""
    garbage = bytes(64)
    claims = [
        proof(sign=lambda k, m: garbage),
        proof(sign=lambda k, m: garbage, library="not this library"),
        proof(sign=lambda k, m: garbage, library=""),
        proof(sign=lambda k, m: garbage, key=LISTENER_KEY),
        proof(sign=lambda k, m: garbage, computer=LISTENER_ID),
        proof(sign=lambda k, m: garbage, key=STRANGER_KEY, computer=CALLER_ID),
    ]
    for cluster in (PAIRED, Cluster()):
        for claim in claims:
            sent, events = drive(a_listener(cluster), HELLO_SYNC, claim)
            assert sent[-1] == {"type": "bye", "reason": NOT_ACCEPTED}, claim
            assert of(events, Closed)[0].reason == BAD_PROOF
            assert of(events, Closed)[0].computer is None


def test_a_caller_given_its_own_key_as_the_listeners_is_this_computer():
    caller = a_caller(other=CALLER_KEY)
    caller.start()
    step = caller.receive(wire.encode(wire.Hello((1,), 1, 0, nonce=NONCE).to_wire()))
    assert of(step.events, Closed)[0].reason == THIS_COMPUTER
    assert [m["type"] for m in step.send] == ["bye"]


def test_a_welcome_from_another_id_than_the_keys_or_for_another_library_is_refused():
    for welcome, reason in (
        (wire.Welcome(THIRD_ID, LIBRARY), NOT_IN_CLUSTER),
        (wire.Welcome(LISTENER_ID, OTHER_LIBRARY), ANOTHER_LIBRARY),
    ):
        caller = a_caller()
        caller.start()
        caller.receive(wire.encode(wire.Hello((1,), 1, 0, nonce=NONCE).to_wire()))
        step = caller.receive(wire.encode(welcome.to_wire()))
        assert of(step.events, Closed)[0].reason == reason
        assert not of(step.events, Ready)


@pytest.mark.parametrize(
    ("computer", "fingerprint", "standing"),
    [
        (CALLER_ID, fp(CALLER_KEY), Standing.MEMBER),
        (CALLER_ID, fp(CALLER_KEY).upper(), Standing.MEMBER),
        (CALLER_ID, fp(NEW_CALLER_KEY), Standing.NEW_KEY),
        (CALLER_ID, fp(STRANGER_KEY), Standing.NEW_KEY),
        (THIRD_ID, fp(STRANGER_KEY), Standing.STRANGER),
        (THIRD_ID, fp(CALLER_KEY), Standing.STRANGER),  # a member's key under another id
        (CALLER_ID, fp(LISTENER_KEY), Standing.STRANGER),  # another member's key, this id
        (THIRD_ID, fp(THIRD_KEY), Standing.REMOVED),
        (CALLER_ID, fp(THIRD_KEY), Standing.REMOVED),
    ],
)
def test_a_key_stands_as_member_new_key_removed_or_stranger(computer, fingerprint, standing):
    cluster = members(
        (CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)), removed=[THIRD_KEY]
    )
    assert cluster.standing(computer, fingerprint) is standing


def test_a_member_whose_key_was_removed_is_no_member():
    cluster = members((CALLER_ID, fp(CALLER_KEY)), removed=[CALLER_KEY])
    assert cluster.member_of(fp(CALLER_KEY)) is None
    assert cluster.standing(CALLER_ID, fp(CALLER_KEY)) is Standing.REMOVED
    assert cluster.has_removed(fp(CALLER_KEY).upper())


def test_a_known_id_with_a_new_key_is_refused_naming_the_computer():
    """R20.12: "Laptop has a new key": the Closed event names the id the line is for."""
    link = link_for(SYNC, "the caller's new key", "same").start()
    (closed,) = of(link.events["listener"], Closed)
    assert (closed.reason, closed.computer) == (NEW_KEY, CALLER_ID)
    assert closed.fingerprint == fp(NEW_CALLER_KEY)  # for Explain, and Pair again
    assert link.sent["listener"][-1] == {"type": "bye", "reason": NOT_ACCEPTED}
    (told,) = of(link.events["caller"], Closed)
    assert (told.reason, told.by_other) == (NOT_ACCEPTED, True)


# ---------- name and pair


def test_name_gives_the_display_name_and_both_close():
    """R20.3: Find computers asks a copy its display name, and gets nothing more."""
    link = link_for(NAME, "unpaired, nothing", "same").start()
    assert [m["type"] for m in link.sent["listener"]] == ["hello", "name", "bye"]
    assert of(link.events["caller"], Named) == [Named("Studio-PC")]
    assert link.caller.closed and link.listener.closed
    assert [m["type"] for m in link.sent["caller"]] == ["hello", "bye"]


def test_pair_proves_the_callers_key_over_no_library_and_hands_both_to_the_pairing():
    """A8.8: B has A's key from A's proof, A has B's from TLS; the pairing's messages reach it."""
    link = link_for(PAIR, "unpaired", "same").start()
    assert link.caller.proved and link.listener.proved  # pairing: proved, as ready is
    sent = next(m for m in link.sent["caller"] if m["type"] == "proof")
    assert sent["library"] == ""
    assert link.pairing["caller"].begun == [(True, CALLER_KEY.public, LISTENER_KEY.public)]
    assert link.pairing["listener"].begun == [(False, LISTENER_KEY.public, CALLER_KEY.public)]
    assert of(link.events["listener"], PairingBegun) == [PairingBegun(CALLER_KEY.public, CALLER_ID)]
    assert of(link.events["caller"], PairingBegun) == [PairingBegun(LISTENER_KEY.public, None)]
    # each side's commit reached the other's pairing
    assert link.pairing["listener"].got == [{"type": "commit", "calling": True}]
    assert link.pairing["caller"].got == [{"type": "commit", "calling": False}]
    link.queue.append(("listener", wire.encode({"type": "confirm", "end": True})))
    link.run()
    assert link.sent["listener"][-2:] == [
        {"type": "reveal"},
        {"type": "bye", "reason": "words didn't match"},
    ]
    assert link.outcome("listener") == ("closed", "words didn't match")
    assert link.outcome("caller") == ("told", "words didn't match")
    # each pairing is told how its connection closed, and was given the caller's id when said
    assert link.pairing["listener"].told == ("words didn't match", False)
    assert link.pairing["caller"].told == ("words didn't match", True)
    assert (link.pairing["listener"].computer, link.pairing["caller"].computer) == (CALLER_ID, None)


def test_pairings_messages_outside_pairing_are_out_of_step_and_its_steps_need_a_pairing():
    _, events = drive(a_listener(), HELLO_SYNC, {"type": "commit"})
    assert of(events, Closed)[0].reason == OUT_OF_STEP
    with pytest.raises(ValueError, match="a caller asking to pair needs a pairing"):
        Session(
            Role.CALLER, Me(CALLER_ID, "L", CALLER_KEY), PAIRED, Clock(), why=PAIR,
            other_key=LISTENER_KEY.public,
        )  # fmt: skip
    # a listener with no pairing (sync on, but not pairing: a later slice decides when) says so
    listener = Session(
        Role.LISTENER, Me(LISTENER_ID, "S", LISTENER_KEY), PAIRED, Clock(), nonce=NONCE
    )
    listener.start()
    sent, events = drive(listener, HELLO_PAIR)
    assert [m["type"] for m in sent] == ["hello", "bye"]
    assert of(events, Closed)[0].reason == session.NOT_PAIRING


def test_an_unknown_purpose_is_answered_with_hello_then_refused():
    """Shapes: a purpose it doesn't know (a newer MusiKata's)."""
    sent, events = drive(a_listener(), wire.Hello((1,), 1, 0, why="mirror").to_wire())
    assert [m["type"] for m in sent] == ["hello", "bye"]
    assert sent[1]["reason"] == f"{UNKNOWN_PURPOSE}: mirror"
    assert of(events, Closed)[0].reason == UNKNOWN_PURPOSE


# ---------- versions


@pytest.mark.parametrize(
    ("mine", "theirs", "result"),
    [
        ((1,), (1,), 1),
        ((1, 2), (2, 3), 2),
        ((1, 2, 3), (3, 2, 1), 3),
        ((1, 5), (1, 3, 5), 5),
        ((1,), (2, 3), NEWER),
        ((2, 3), (1,), OLDER),
        ((1, 3), (2,), NO_COMMON),
        ((2,), (1, 3), NO_COMMON),
        ((1,), (1, 1, 1), 1),
    ],
)
def test_the_highest_version_both_speak_is_used_or_why_none_is(mine, theirs, result):
    assert session.common_version(mine, theirs) == result


def test_versions_and_the_log_format_are_said_whatever_comes_of_them():
    """R20.4, R20.13: each side states the log format it writes; peers can say "Update MusiKata
    here…" from the other's versions, even when none is shared."""
    link = Link(caller_versions=(1,), listener_versions=(2, 3)).start()
    assert of(link.events["caller"], Greeted) == [Greeted((2, 3), 1)]
    assert of(link.events["listener"], Greeted) == [Greeted((1,), 1)]
    assert link.outcome("caller") == ("closed", NEWER)
    assert link.sent["listener"][-1] == {"type": "bye", "reason": f"{OLDER}: 1"}


def test_a_hello_with_fields_it_doesnt_know_and_a_newer_log_format_is_read():
    """Shapes: `hello` with fields it doesn't know."""
    hello = {**HELLO_SYNC, "log_format": 7, "features": ["x"], "versions": [1, 9]}
    listener = a_listener()
    sent, events = drive(listener, hello, proof())
    assert of(events, Greeted) == [Greeted((1, 9), 7)]
    assert of(events, Ready)[0].log_format == 7
    assert listener.version == 1


# ---------- out of step, unknown, malformed


@pytest.mark.parametrize(
    ("side", "before", "message"),
    [
        ("listener", [], proof()),  # a proof before hello
        ("listener", [], {"type": "offer"}),
        ("listener", [], {"type": "clock"}),
        (
            "listener",
            [HELLO_SYNC],
            {"type": "offer"},
        ),  # a message of the layer above before the proof
        ("listener", [HELLO_SYNC], HELLO_SYNC),  # hello twice
        ("listener", [HELLO_SYNC], {"type": "welcome", "computer": "x", "library": "y"}),
        ("listener", [HELLO_SYNC], {"type": "name", "name": "x"}),
        ("listener", [HELLO_SYNC], {"type": "clock-reply", "time": 0}),
        ("listener", [HELLO_SYNC, proof()], proof()),  # a proof twice
        (
            "listener",
            [HELLO_SYNC, proof(), {"type": "clock-reply", "time": 0}],
            {"type": "clock-reply", "time": 0},
        ),
        ("listener", [HELLO_PAIR, proof(library="")], {"type": "offer"}),
        ("listener", [HELLO_PAIR], {"type": "commit"}),  # pairing before the proof
        ("caller", [], {"type": "welcome", "computer": LISTENER_ID, "library": LIBRARY}),
        ("caller", [], proof()),
        ("caller", [], {"type": "name", "name": "x"}),
        ("caller", [], {"type": "offer"}),
    ],
)
def test_a_message_out_of_its_step_closes_the_connection(side, before, message):
    """Shapes: messages out of order (a proof before hello, a have before the proof), and every
    kind at a step or side that never takes it."""
    if side == "listener":
        s = a_listener()
        drive(s, *before)
        sent, events = drive(s, message)
    else:
        s = a_caller()
        s.start()
        step = s.receive(wire.encode(message))
        sent, events = step.send, step.events
    assert of(events, Closed)[0].reason == OUT_OF_STEP
    assert sent[-1] == {"type": "bye", "reason": f"{OUT_OF_STEP}: {message['type']}"}
    assert s.closed


def test_a_clock_reply_after_it_was_answered_is_out_of_step():
    link = Link().start()
    step = link.listener.receive(wire.encode({"type": "clock-reply", "time": 0}))
    assert of(step.events, Closed)[0].reason == OUT_OF_STEP


@pytest.mark.parametrize("at", ["before hello", "after hello", "pairing", "ready"])
def test_a_type_no_one_knows_is_answered_once_ready_and_closes_before(at):
    """Shapes: an unknown `type` (A8.6): once ready answered "unknown" and passed by with its data,
    the connection going on; before (pairing too) strict: it closes the connection, unanswered."""
    listener = a_listener()
    if at == "after hello":
        drive(listener, HELLO_SYNC)
    elif at == "pairing":
        drive(listener, HELLO_PAIR, proof(library=""))
    elif at == "ready":
        drive(listener, HELLO_SYNC, proof())
    file = wire.encode_file({"type": "thumbnail", "of": "x"}, b"\x00" * 10)
    step = listener.receive(b"".join(file) + wire.encode({"type": "HELLO"}))
    if at == "ready":
        assert step.send == [
            {"type": "unknown", "of": "thumbnail"},
            {"type": "unknown", "of": "HELLO"},
        ]
        assert not step.events and not listener.closed
    else:
        assert step.send == [{"type": "bye", "reason": f"{OUT_OF_STEP}: thumbnail"}]
        assert of(step.events, Closed)[0].reason == OUT_OF_STEP


def test_unknown_answered_by_the_other_is_said_once_ready_and_never_answered():
    listener = ready_link().listener
    step = listener.receive(wire.encode({"type": "unknown", "of": "offer"}))
    assert step.send == [] and step.events == [NotUnderstood("offer")]
    sent, events = drive(a_listener(), {"type": "unknown", "of": "offer"})  # strict before
    assert of(events, Closed)[0].reason == OUT_OF_STEP


@pytest.mark.parametrize(
    "message",
    [
        {"type": "hello", "versions": "1", "log_format": 1, "time": 0, "why": SYNC},
        {"type": "hello", "versions": [1], "log_format": 1, "time": 0},  # a caller's, no why
        {"type": "proof", "computer": CALLER_ID},
        {"type": "bye"},
        {"type": "clock-reply", "time": "now"},
    ],
)
def test_a_known_message_with_fields_it_cant_use_is_malformed(message):
    s = a_listener()
    if message["type"] in ("proof", "clock-reply"):
        drive(s, HELLO_SYNC)
    sent, events = drive(s, message)
    assert of(events, Closed)[0].reason == MALFORMED
    assert sent[-1]["type"] == "bye" and sent[-1]["reason"].startswith(f"{MALFORMED}: ")


def test_a_listeners_hello_without_its_nonce_is_malformed():
    caller = a_caller()
    caller.start()
    step = caller.receive(wire.encode(wire.Hello((1,), 1, 0).to_wire()))
    assert of(step.events, Closed)[0] == Closed(MALFORMED, False, "hello: no nonce", None, 1000.0)


def test_a_broken_stream_closes_saying_why_and_a_bye_is_the_others_reason():
    listener = a_listener()
    sent, events = drive(listener, (wire.MAX_JSON + 1).to_bytes(4, "big") + b"\x01")
    assert of(events, Closed) == [Closed(BROKEN, False, "too long", None, 1000.0)]
    assert sent == [{"type": "bye", "reason": f"{BROKEN}: too long"}]
    _, events = drive(a_listener(), {"type": "bye", "reason": "sync turned off"})
    assert of(events, Closed) == [Closed("sync turned off", True, "", None, 1000.0)]


@given(st.binary(max_size=300))
def test_any_bytes_fed_to_a_listener_never_raise_and_never_tell_the_library(data):
    """Shapes: anything at all from a caller (a property): it never raises, and what is sent back
    never names the library, the listener's id or its members."""
    listener = a_listener()
    step = listener.receive(data)
    text = repr(step.send)
    assert LIBRARY not in text and LISTENER_ID not in text and CALLER_ID not in text


WELL_FORMED = st.one_of(
    st.sampled_from(
        [
            HELLO_SYNC,
            HELLO_PAIR,
            {"type": "ping"},
            {"type": "clock"},
            {"type": "offer"},
            {"type": "welcome", "computer": CALLER_ID, "library": LIBRARY},
            {"type": "name", "name": "x"},
            {"type": "clock-reply", "time": 5},
            {"type": "unknown", "of": "y"},
            {"type": "commit"},
            {**HELLO_SYNC, "why": "mirror"},
            {"type": "hello", "versions": [9], "log_format": 1, "time": 0, "why": "sync"},
            proof(computer=LISTENER_ID),
            proof(library=OTHER_LIBRARY),
        ]
    ),  # fmt: skip
    st.fixed_dictionaries(
        {"type": st.sampled_from(["hello", "proof", "welcome", "bye", "x", "clock-reply"])},
        optional={
            k: st.one_of(st.text(max_size=8), st.integers(-2, 2**40), st.none(), st.booleans())
            for k in (
                "versions",
                "log_format",
                "time",
                "why",
                "nonce",
                "computer",
                "library",
                "key",
                "signature",
                "reason",
                "data",
            )
        },  # fmt: skip
    ),
)


# a slow runner took 1.5 s over one example of eleven optional fields (run 48825798565): the
# health check measures the runner, not the property
@settings(suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(st.lists(WELL_FORMED, max_size=8))
def test_any_well_formed_frames_fed_to_a_listener_never_raise_or_tell_the_library(messages):
    """The same, with whole frames of the kinds it knows and fields of any value (a property),
    so the session's steps, not only the reader, are what is tried."""
    listener = a_listener()
    stream = b""
    for m in messages:
        try:
            stream += wire.encode(m)
        except ValueError:  # a data that isn't a size: the reader's own test has those
            continue
    step = listener.receive(stream)
    text = repr(step.send)
    assert LIBRARY not in text and LISTENER_ID not in text and THIRD_ID not in text
    assert {m["type"] for m in step.send} <= {"hello", "bye", "unknown", "commit"}


@given(st.lists(st.sampled_from([HELLO_SYNC, HELLO_PAIR, proof(), proof(library=""),
                                 {"type": "offer"}, {"type": "ping"}, {"type": "clock"},
                                 {"type": "commit"}, {"type": "x"}]), max_size=6))  # fmt: skip
def test_any_order_of_messages_welcomes_only_a_hello_then_a_good_proof(messages):
    """Messages in any order (a property): a listener is ready only after hello then the proof,
    and says the library only once ready."""
    listener = a_listener()
    sent, events = drive(listener, *messages)
    if of(events, Ready):
        spoken = [m for m in messages if m["type"] not in ("ping", "x")]
        assert spoken[:2] == [HELLO_SYNC, proof()]
    else:
        assert LIBRARY not in repr(sent)


# ---------- time: the heartbeat and the clocks


def ready_link(**kwargs):
    link = Link(**kwargs).start()
    assert link.outcome("caller")[0] == link.outcome("listener")[0] == "ready"
    return link


def test_a_ping_goes_after_30_seconds_of_saying_nothing():
    """Shapes: heartbeats on time; A8.6."""
    caller = ready_link().caller
    said = caller.clock.monotonic()
    caller.clock.advance(29.999)
    assert caller.tick().send == []
    assert caller.deadline == pytest.approx(said + 30)
    caller.clock.advance(0.001)
    assert caller.tick().send == [{"type": "ping"}]
    assert caller.tick().send == []
    assert caller.deadline == pytest.approx(caller.clock.monotonic() + 30)


def test_heard_pings_keep_a_connection_open_for_hours():
    link = ready_link().wait(3 * 3600, step=7.0)
    assert not link.caller.closed and not link.listener.closed
    assert {m["type"] for m in link.sent["caller"][5:]} == {"ping", "clock", "clock-reply"}


@pytest.mark.parametrize(
    ("silent", "closed"), [(89.0, False), (89.999, False), (90.0, True), (91.0, True)]
)
def test_90_seconds_of_silence_ends_the_connection_last_heard_then(silent, closed):
    """Shapes: 89 and 91 seconds of silence; R20.4's "Last seen" is the last thing heard."""
    caller = ready_link().caller
    heard = caller.clock.monotonic()
    caller.clock.advance(silent)
    step = caller.tick()
    assert caller.closed is closed
    if closed:
        assert of(step.events, Closed) == [Closed(TIMED_OUT, False, "", LISTENER_ID, heard)]
        assert step.send == [{"type": "bye", "reason": TIMED_OUT}]


@pytest.mark.parametrize("gap", [95.0, 3600.0, 3 * 86400.0])
def test_a_tick_long_after_the_last_closes_for_silence_with_no_ping_first(gap):
    """Shapes: a gap in the monotonic clock (Windows' runs while the computer sleeps): the next
    tick closes the connection, once, with nothing else said."""
    link = ready_link()
    link.advance_clocks(gap)
    step = link.caller.tick()
    assert [m["type"] for m in step.send] == ["bye"]
    assert of(step.events, Closed)[0].reason == TIMED_OUT
    assert link.caller.tick().send == [] and link.caller.deadline is None


@pytest.mark.parametrize("gap", [95.0, 3600.0, 3 * 86400.0])
def test_a_sleep_the_monotonic_clock_doesnt_count_leaves_the_timers_where_they_were(gap):
    """Shapes: a sleep on Linux or macOS, whose monotonic clock stops in it: only the UTC clock
    moved, so the session's timers see no gap (`peers` sees the sleep, A8.6, and reconnects); the
    clock comparison isn't hurried by it either."""
    link = ready_link()
    caller = link.caller
    deadline = caller.deadline
    caller.clock.wall += timedelta(seconds=gap)
    assert caller.tick().send == [] and caller.deadline == deadline and not caller.closed


def test_a_gap_shorter_than_the_silence_sends_one_ping_not_one_per_30_seconds():
    caller = ready_link().caller
    caller.clock.advance(80)
    assert caller.tick().send == [{"type": "ping"}]
    caller.receive(wire.encode({"type": "ping"}))
    caller.clock.advance(80)
    assert [m["type"] for m in caller.tick().send] == ["ping"]


def stalled(at):
    """A session waiting at one step of the greeting, and the time it started."""
    if at == "listener waiting for hello":
        return a_listener()
    if at == "listener waiting for the proof":
        listener = a_listener()
        drive(listener, HELLO_SYNC)
        return listener
    caller = a_caller(NAME if at == "caller waiting for the name" else SYNC)
    caller.start()
    if at != "caller waiting for hello":
        caller.receive(wire.encode(wire.Hello((1,), 1, 0, nonce=NONCE).to_wire()))
    return caller


@pytest.mark.parametrize(
    "at",
    [
        "listener waiting for hello",
        "listener waiting for the proof",
        "caller waiting for hello",
        "caller waiting for the name",
        "caller waiting for the welcome",
    ],
)
def test_a_greeting_that_stalls_ends_after_90_seconds_though_bytes_come(at):
    """A dropped step can't hold a connection open: at each step of the greeting, bytes of a
    frame trickling in don't stretch its 90 seconds, and no ping is sent before the proof."""
    s = stalled(at)
    started = s.clock.monotonic()
    trickle = wire.encode({"type": "x", "pad": "x" * 100_000})
    for i in range(8):
        s.clock.advance(11)
        s.receive(trickle[i * 100 : (i + 1) * 100])
        assert s.tick().send == []
    assert not s.closed and s.deadline == started + 90
    s.clock.advance(2)
    step = s.tick()
    assert of(step.events, Closed)[0].reason == TIMED_OUT
    assert of(step.events, Closed)[0].detail == "greeting"
    assert of(step.events, Closed)[0].heard == started  # bytes of no whole message aren't heard


def test_pairing_waits_on_people_with_pings_past_the_greetings_90_seconds_once_answered():
    link = link_for(PAIR, "unpaired", "same").start()
    link.queue.append(("listener", wire.encode({"type": "confirm"})))
    link.queue.append(("caller", wire.encode({"type": "confirm"})))
    link.run()
    link.wait(300, step=10.0)
    assert link.outcome("caller") == link.outcome("listener") == ("pairing",)
    link.pairing["listener"].cancel()
    link.out("listener", link.listener.tick())
    link.run()
    assert link.outcome("listener") == ("closed", "cancelled")
    assert link.outcome("caller") == ("told", "cancelled")


def test_a_pairing_request_unanswered_for_a_minute_closes_the_connection():
    """A8.8: unanswered for a minute it closes; the pairing's own timer is part of the deadline."""
    link = link_for(PAIR, "unpaired", "same").start()
    begun = link.clocks["listener"].mono
    assert link.listener.deadline == begun + 30  # the ping first
    link.wait(59, step=1.0)
    assert link.outcome("listener") == ("pairing",)
    link.wait(1, step=1.0)
    assert link.outcome("listener") == ("closed", "unanswered")
    assert link.outcome("caller") == ("closed", "unanswered") or link.outcome("caller") == (
        "told",
        "unanswered",
    )


@pytest.mark.parametrize("trip", [(0.0, 0.0), (0.2, 0.2), (2.0, 2.0), (0.01, 3.0), (3.0, 0.01)])
@pytest.mark.parametrize("skew", [0, -4 * MINUTE, 7 * MINUTE])
def test_the_clock_offset_is_within_half_the_round_trips_lopsidedness(trip, skew):
    """Shapes: a long and a lopsided round trip: the other's time less half the trip is exact for
    an even one, and off by half the difference of its two ways for a lopsided one."""
    link = ready_link(skew_ms=skew, trip=trip)
    caller = of(link.events["caller"], ClockCompared)[-1].offset_ms
    listener = of(link.events["listener"], ClockCompared)[-1].offset_ms
    lopsided = (trip[0] - trip[1]) * 500
    assert caller == pytest.approx(skew + lopsided, abs=1)
    assert listener == pytest.approx(-skew - lopsided, abs=1)  # its trip runs the other way


def test_the_clocks_are_compared_again_every_10_minutes_and_a_jump_shows():
    """Shapes: a clock that jumps while connected: compared again, off, and back."""
    link = ready_link()
    link.wait(599, step=1.0)
    assert len(of(link.events["caller"], ClockCompared)) == 1
    link.wait(1, step=1.0)
    assert len(of(link.events["caller"], ClockCompared)) == 2
    link.clocks["listener"].jump(6 * MINUTE)
    link.wait(600, step=1.0)
    caller = of(link.events["caller"], ClockCompared)
    listener = of(link.events["listener"], ClockCompared)
    assert caller[-1] == ClockCompared(6 * MINUTE, True)
    assert listener[-1] == ClockCompared(-6 * MINUTE, True)
    assert not link.caller.closed  # paused, the connection kept
    link.clocks["listener"].jump(-6 * MINUTE)
    link.wait(600, step=1.0)
    assert of(link.events["caller"], ClockCompared)[-1] == ClockCompared(0, False)


@pytest.mark.parametrize(
    ("offset", "off"),
    [(0, False), (4 * MINUTE + 59_000, False), (5 * MINUTE, False), (5 * MINUTE + 1, True),
     (5 * MINUTE + 1000, True), (-5 * MINUTE, False), (-5 * MINUTE - 1, True)],
)  # fmt: skip
def test_clocks_further_apart_than_5_minutes_are_off(offset, off):
    assert session.clock_off(offset) is off


def test_the_offset_is_the_others_time_less_half_the_trip():
    assert session.clock_offset(10_000, 2.0, 9_000) == 2_000
    assert session.clock_offset(10_000, 0.0, 10_000) == 0
    assert session.clock_offset(0, 0.5, 1_000) == -750


def test_the_deadline_is_the_next_thing_due():
    link = ready_link()
    listener = link.listener
    now = listener.clock.monotonic()
    assert listener.deadline == pytest.approx(now + 30)
    listener.receive(wire.encode({"type": "clock"}))
    assert listener.deadline == pytest.approx(now + 30)  # its reply counts as saying something
    fresh = a_listener()  # before the proof, only the greeting's 90 s
    assert fresh.deadline == pytest.approx(fresh.clock.monotonic() + 90)


# ---------- a connection cut at every step


def test_a_connection_cut_after_any_delivery_closes_both_as_lost():
    """Shapes: a connection dropped at every step."""
    whole = Link().start()
    for n in range(len(whole.delivered) + 1):
        link = Link()
        link.out("listener", link.listener.start())
        link.out("caller", link.caller.start())
        link.run(drop=lambda i, n=n: i >= n)
        for side in ("caller", "listener"):
            if not link.sides[side].closed:
                assert of(link.sides[side].end().events, Closed)[0].reason == LOST, (n, side)
        assert link.caller.closed and link.listener.closed


def test_a_connection_cut_inside_a_frame_is_broken_cut_short():
    frame = wire.encode(HELLO_SYNC)
    for at in range(1, len(frame)):
        listener = a_listener()
        listener.receive(frame[:at])
        (closed,) = of(listener.end().events, Closed)
        assert (closed.reason, closed.detail) == (BROKEN, "cut short")


def test_a_message_dropped_at_any_step_ends_both_sides_in_90_seconds_or_less():
    whole = Link().start()
    for n in range(len(whole.delivered)):
        link = Link()
        link.out("listener", link.listener.start())
        link.out("caller", link.caller.start())
        link.run(drop=lambda i, n=n: i == n)
        link.wait(90, step=5.0)
        for side in ("caller", "listener"):
            ready = link.sides[side].ready
            assert link.sides[side].closed or ready, (n, side)


def test_once_closed_nothing_more_is_said_or_done():
    link = ready_link()
    step = link.caller.close("sync turned off")
    assert step.send == [{"type": "bye", "reason": "sync turned off"}]
    assert of(step.events, Closed)[0].reason == "sync turned off"
    caller = link.caller
    for later in (caller.receive(wire.encode({"type": "ping"})), caller.tick(), caller.end(),
                  caller.close("again"), caller.start()):  # fmt: skip
        assert later.send == [] and later.events == []
    assert caller.deadline is None


# ---------- ready


def test_once_ready_the_layer_aboves_messages_and_their_files_go_up_and_out():
    link = ready_link()
    content = b"x" * (wire.MAX_DATA + 3)
    stream = b"".join(wire.encode_file({"type": "offer", "n": 1}, content))
    step = link.listener.receive(stream)
    assert step.events == [
        Received({"type": "offer", "n": 1, "data": len(content)}),
        Received(wire.Data(content[: wire.MAX_DATA])),
        Received(wire.Data(content[wire.MAX_DATA :])),
    ]
    assert link.caller.send({"type": "offer", "n": 2}).send == [{"type": "offer", "n": 2}]
    # other messages between a file's data frames leave its data going up; an unknown one's doesn't
    frames = wire.encode_file({"type": "offer", "n": 3}, b"abcd")
    between = wire.encode({"type": "ping"}) + wire.encode({"type": "offer", "n": 4})
    step = link.listener.receive(frames[0] + between + frames[1])
    assert step.events[-1] == Received(wire.Data(b"abcd"))
    unknown = wire.encode_file({"type": "thumbnail"}, b"abcd")
    step = link.listener.receive(unknown[0] + between + unknown[1])
    assert [e.item["type"] for e in step.events] == ["offer"]
    with pytest.raises(ValueError, match="only once ready"):
        a_caller().send({"type": "offer"})


def test_once_ready_the_logs_messages_go_up_read_as_their_kinds_with_an_entrys_data():
    """A8.10: `have` and `entry` are the session's kinds, read and passed up only once ready; an
    entry past a message brings its data frames up with it, and other messages may come between
    them."""
    link = ready_link()
    log = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
    have = {"type": "have", "logs": [{"log": log, "n": 2, "fingerprint": "AB" * 32}], "got": 9}
    step = link.listener.receive(
        wire.encode(have) + wire.encode({"type": "entry", "entry": {"n": 1}})
    )
    assert step.events == [
        LogReceived(wire.Have((wire.Held(log, 2, "ab" * 32),), got=9)),
        LogReceived(wire.Entry({"n": 1})),
    ]
    named = {"type": "entry", "log": log, "n": 3, "fingerprint": "cd" * 32, "size": 6}
    frames = wire.encode_file(named, b"abcdef")
    between = wire.encode({"type": "offer"}) + wire.encode(have)
    step = link.listener.receive(frames[0] + between + frames[1])
    assert step.events == [
        LogReceived(wire.Entry(None, log, 3, "cd" * 32, 6)),
        Received({"type": "offer"}),
        LogReceived(wire.Have((wire.Held(log, 2, "ab" * 32),), got=9)),
        LogReceived(wire.Data(b"abcdef")),
    ]
    offered = wire.encode_file({"type": "offer"}, b"xy")  # the layer above's file, then the log's
    step = link.listener.receive(b"".join(offered) + b"".join(wire.encode_file(named, b"uvwxyz")))
    assert [type(e) for e in step.events] == [Received, Received, LogReceived, LogReceived]
    assert link.caller.send_data(b"\x00" * 5).send == [wire.Data(b"\x00" * 5)]
    assert link.caller.send_data(b"z").bytes() == wire.encode_data(b"z")
    with pytest.raises(ValueError, match="holds 1 to"):
        link.caller.send_data(b"")
    with pytest.raises(ValueError, match="only once ready"):
        a_caller().send_data(b"x")


@pytest.mark.parametrize(
    "message",
    [
        {"type": "have", "logs": "x"},
        {"type": "entry", "entry": 5},
        {"type": "entry", "log": "x", "n": 1, "fingerprint": "ab" * 32, "size": 1, "data": 1},
    ],
)
def test_a_logs_message_malformed_closes_the_connection(message):
    link = ready_link()
    step = link.listener.receive(wire.encode(message))
    assert of(step.events, Closed)[0].reason == MALFORMED and link.listener.closed


def test_a_session_is_given_what_its_side_needs():
    me = Me(CALLER_ID, "L", CALLER_KEY)
    for kwargs in (
        {},
        {"why": SYNC},
        {"other_key": LISTENER_KEY.public},
        {"why": SYNC, "other_key": b"x"},
    ):
        with pytest.raises(ValueError, match="a caller is given"):
            Session(Role.CALLER, me, PAIRED, Clock(), **kwargs)
    for nonce in (None, bytes(31)):
        with pytest.raises(ValueError, match="a listener is given 32 random bytes"):
            Session(Role.LISTENER, me, PAIRED, Clock(), nonce=nonce)


# ---------- two copies calling each other at once


@pytest.mark.parametrize(
    ("own", "other", "own_called", "keeps"),
    [
        ("a", "b", True, True),
        ("a", "b", False, False),
        ("b", "a", True, False),
        ("b", "a", False, True),
        ("A", "b", True, True),
        ("a", "B", False, True),  # exactly as written: "B" sorts before "a"
        ("B", "a", False, False),
        (CALLER_ID, LISTENER_ID, True, True),
    ],
)
def test_two_copies_calling_each_other_keep_the_lower_ids_connection(own, other, own_called, keeps):
    """A8.6: both sides choose the same connection, ids compared exactly as written."""
    assert session.kept(own, other, own_called) is keeps
    assert session.kept(other, own, not own_called) is keeps


# ---------- over real TLS


def test_a_whole_session_runs_over_tls_13_between_two_keys(tmp_path):
    """The caller's other_key is what TLS showed it (getpeercert), and the two sessions reach ready
    over a real TLS 1.3 connection, both ends in memory (ssl.MemoryBIO)."""
    l_in, l_out, c_in, c_out = (ssl.MemoryBIO() for _ in range(4))
    tls_listener = listening(LISTENER_KEY, tmp_path / "l").wrap_bio(l_in, l_out, server_side=True)
    tls_caller = calling().wrap_bio(c_in, c_out)

    def pump():
        l_in.write(c_out.read())
        c_in.write(l_out.read())

    for _ in range(10):
        for end in (tls_caller, tls_listener):
            with contextlib.suppress(ssl.SSLWantReadError):
                end.do_handshake()
            pump()
    assert tls_caller.version() == tls_listener.version() == "TLSv1.3"
    shown = keys.peer_public_key(tls_caller.getpeercert(binary_form=True))
    caller = Session(
        Role.CALLER, Me(CALLER_ID, "Laptop", CALLER_KEY), PAIRED, Clock(), why=SYNC, other_key=shown
    )
    listener = Session(
        Role.LISTENER, Me(LISTENER_ID, "Studio-PC", LISTENER_KEY), PAIRED, Clock(), nonce=NONCE
    )
    listener.start()
    events = {"caller": [], "listener": []}

    def read(end):
        out = b""
        while True:
            try:
                out += end.read(65536)
            except ssl.SSLWantReadError:
                return out

    tls_caller.write(caller.start().bytes())
    pump()
    for _ in range(5):
        step = listener.receive(read(tls_listener))
        events["listener"] += step.events
        if step.send:
            tls_listener.write(step.bytes())
        pump()
        step = caller.receive(read(tls_caller))
        events["caller"] += step.events
        if step.send:
            tls_caller.write(step.bytes())
        pump()
    assert of(events["caller"], Ready) == [Ready(LISTENER_ID, LISTENER_KEY.public, 1, 1)]
    assert of(events["listener"], Ready) == [Ready(CALLER_ID, CALLER_KEY.public, 1, 1)]
    assert len(of(events["listener"], ClockCompared)) == 1


# ---------- the review's cases: each step, each side


def test_a_welcome_naming_another_members_id_is_refused_naming_it():
    """The welcome's id must be the member whose key TLS showed, not any member's."""
    cluster = members(
        (CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)), (THIRD_ID, fp(THIRD_KEY))
    )
    caller = a_caller(cluster=cluster)
    caller.start()
    caller.receive(wire.encode(wire.Hello((1,), 1, 0, nonce=NONCE).to_wire()))
    step = caller.receive(wire.encode(wire.Welcome(THIRD_ID, LIBRARY).to_wire()))
    (closed,) = of(step.events, Closed)
    assert (closed.reason, closed.computer) == (NOT_IN_CLUSTER, THIRD_ID)


@pytest.mark.parametrize(
    ("hello", "library", "reason"),
    [
        (HELLO_PAIR, LIBRARY, ANOTHER_LIBRARY),  # pair proves over no library
        (HELLO_SYNC, LIBRARY.upper(), ANOTHER_LIBRARY),  # ids exactly as written
        (HELLO_SYNC, "", ANOTHER_LIBRARY),
    ],
)
def test_a_proof_over_a_library_not_this_steps_is_another_library(hello, library, reason):
    sent, events = drive(a_listener(), hello, proof(library=library))
    assert of(events, Closed)[0].reason == reason
    assert not of(events, PairingBegun) and not of(events, Ready)


def test_a_members_id_in_another_case_is_another_id():
    """Computer ids are compared exactly as written (A2.8 writes lower-case UUIDs), here as in
    `kept`: a member's id in capitals is no member's, and a member listed in capitals isn't the
    one its key proves in lower case."""
    _, events = drive(a_listener(), HELLO_SYNC, proof(computer=CALLER_ID.upper()))
    assert of(events, Closed)[0].reason == NOT_IN_CLUSTER
    upper = members((CALLER_ID.upper(), fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)))
    _, events = drive(a_listener(upper), HELLO_SYNC, proof())
    assert of(events, Closed)[0].reason == NOT_IN_CLUSTER


def at_step(side, step):
    """A session of `side` brought to `step`."""
    if side == "listener":
        s = a_listener()
        before = {
            "hello": [],
            "proof": [HELLO_SYNC],
            "pairing": [HELLO_PAIR, proof(library="")],
            "ready": [HELLO_SYNC, proof()],
        }[step]
        drive(s, *before)
        return s
    s = a_caller(PAIR if step == "pairing" else NAME if step == "name" else SYNC)
    s.start()
    if step != "hello":
        s.receive(wire.encode(wire.Hello((1,), 1, 0, nonce=NONCE).to_wire()))
    if step == "ready":
        s.receive(wire.encode(wire.Welcome(LISTENER_ID, LIBRARY).to_wire()))
    return s


EVERY_MESSAGE = {
    "hello": HELLO_SYNC,
    "proof": proof(),
    "welcome": {"type": "welcome", "computer": LISTENER_ID, "library": LIBRARY},
    "name": {"type": "name", "name": "Studio-PC"},
    "clock": {"type": "clock"},
    "clock-reply": {"type": "clock-reply", "time": 0},
    "offer": {"type": "offer"},
    "commit": {"type": "commit"},
    "have": {"type": "have", "logs": []},  # the log's (A8.10): taken only once ready
    "entry": {"type": "entry", "entry": {"format": 1}},
}
# what each side takes at each step; every other message closes it, out of step
TAKES = {
    ("listener", "hello"): {"hello"},
    ("listener", "proof"): {"proof"},
    ("listener", "pairing"): {"commit"},
    ("listener", "ready"): {"clock", "clock-reply", "offer", "have", "entry"},  # clock asked
    ("caller", "hello"): {"hello"},  # taken, then refused as malformed: a caller's has no nonce
    ("caller", "name"): {"name"},
    ("caller", "welcome"): {"welcome"},
    ("caller", "pairing"): {"commit"},
    ("caller", "ready"): {"clock", "offer", "have", "entry"},  # it asked no clock yet
}


@pytest.mark.parametrize(("side", "step"), list(TAKES))
@pytest.mark.parametrize("message", list(EVERY_MESSAGE))
def test_each_side_takes_only_its_steps_messages(side, step, message):
    """Shapes: messages out of order, on either side, at every step."""
    s = at_step(side, step)
    assert not s.closed
    result = s.receive(wire.encode(EVERY_MESSAGE[message]))
    refused = [e for e in result.events if isinstance(e, Closed)]
    if message in TAKES[(side, step)]:
        assert not refused or refused[0].reason != OUT_OF_STEP, result
    else:
        assert refused and refused[0].reason == OUT_OF_STEP, (side, step, message, result)
        assert result.send[-1] == {"type": "bye", "reason": f"{OUT_OF_STEP}: {message}"}


@pytest.mark.parametrize(("side", "step"), list(TAKES))
def test_an_unknown_type_is_answered_once_ready_and_closes_every_other_step_on_both_sides(
    side, step
):
    """The owner's rule (Dec 11): strict until proved; `unknown` answers only once ready."""
    s = at_step(side, step)
    file = wire.encode_file({"type": "thumbnail"}, b"\x00" * 10)
    result = s.receive(b"".join(file) + wire.encode({"type": "x\x1b[31m"}))
    if step == "ready":
        assert result.send == [
            {"type": "unknown", "of": "thumbnail"},
            {"type": "unknown", "of": "x[31m"},
        ]
        assert not result.events and not s.closed
    else:
        assert result.send == [{"type": "bye", "reason": f"{OUT_OF_STEP}: thumbnail"}]
        assert s.closed


@pytest.mark.parametrize(("side", "step"), [k for k in TAKES if k[1] not in ("pairing", "ready")])
@pytest.mark.parametrize("message", [{"type": "ping"}, {"type": "unknown", "of": "x"}])
def test_before_the_proof_a_ping_or_an_unknown_answer_closes_the_connection(side, step, message):
    s = at_step(side, step)
    result = s.receive(wire.encode(message))
    assert of(result.events, Closed)[0].reason == OUT_OF_STEP


@pytest.mark.parametrize(("side", "step"), list(TAKES))
def test_a_bye_closes_at_every_step_and_is_never_answered(side, step):
    s = at_step(side, step)
    result = s.receive(wire.encode({"type": "bye", "reason": "sync turned off"}))
    assert result.send == []
    assert of(result.events, Closed)[0].by_other


def test_the_pairings_end_closes_the_connection_after_what_it_said():
    class Ending(FakePairing):
        def receive(self, message):
            self.ended = "cancelled"
            return [{"type": "reveal"}]

    listener = a_listener(pairing=Ending())
    drive(listener, HELLO_PAIR, proof(library=""))
    sent, events = drive(listener, {"type": "commit"})
    assert sent == [{"type": "reveal"}, {"type": "bye", "reason": "cancelled"}]
    assert of(events, Closed)[0].reason == "cancelled"


def test_the_layer_above_sends_only_once_ready_not_while_pairing():
    with pytest.raises(ValueError, match="only once ready"):
        at_step("listener", "pairing").send({"type": "offer"})


def newer_listener():
    s = Session(
        Role.LISTENER, Me(LISTENER_ID, "S", LISTENER_KEY, (2, 3)), PAIRED, Clock(), nonce=NONCE
    )
    s.start()
    return s


@pytest.mark.parametrize(
    ("reason", "detail", "make"),
    [
        (
            MALFORMED,
            "hello: no why",
            lambda: drive(a_listener(), {k: v for k, v in HELLO_SYNC.items() if k != "why"}),
        ),
        (OUT_OF_STEP, "offer", lambda: drive(a_listener(), {"type": "offer"})),
        (BROKEN, "empty", lambda: drive(a_listener(), b"\x00\x00\x00\x00\x01")),
        (UNKNOWN_PURPOSE, "mirror", lambda: drive(a_listener(), {**HELLO_SYNC, "why": "mirror"})),
        (NEWER, "9", lambda: drive(a_listener(), {**HELLO_SYNC, "versions": [9]})),
        (OLDER, "1", lambda: drive(newer_listener(), HELLO_SYNC)),
    ],
)
def test_a_bye_with_a_detail_is_its_reasons_constant_on_the_other_side(reason, detail, make):
    """Closed.reason is one of the constants whichever side closed; the detail is apart."""
    sent, _ = make()
    caller = a_caller()
    caller.start()
    (closed,) = of(caller.receive(wire.encode(sent[-1])).events, Closed)
    assert (closed.reason, closed.detail, closed.by_other) == (reason, detail, True)


def test_a_closed_session_reads_nothing_more_and_keeps_nothing():
    """Messages that would act (a hello, a proof, a clock) after the close do nothing."""
    listener = a_listener()
    drive(listener, {"type": "bye", "reason": "done"})
    for later in (HELLO_SYNC, proof(), {"type": "clock"}, {"type": "x"}):
        step = listener.receive(wire.encode(later))
        assert step.send == [] and step.events == []
    listener.receive(b"\x00\x00")
    assert listener._reader.pending == 0
    sent, events = drive(listener, HELLO_SYNC)
    assert sent == events == []


def test_nothing_runs_before_start_and_start_sets_every_timer():
    """A session made long before its connection is up: no tick acts until start, and start
    times the silence, the ping, the greeting and the caller's round trip from then."""
    listener = Session(
        Role.LISTENER, Me(LISTENER_ID, "S", LISTENER_KEY), PAIRED, Clock(), nonce=NONCE
    )
    listener.clock.advance(95)
    assert listener.tick().send == [] and listener.deadline is None
    started = listener.clock.monotonic()
    listener.start()
    assert listener.deadline == started + 90
    listener.clock.advance(89)
    assert listener.tick().events == []
    caller = a_caller(clock=Clock(skew_ms=0))
    caller.clock.advance(100)
    caller.start()
    caller.clock.advance(0.2)
    caller.receive(wire.encode(wire.Hello((1,), 1, caller._utc(), nonce=NONCE).to_wire()))
    assert caller.offset_ms == 100  # half the 0.2 s trip, not half of 100 s


def test_a_caller_calls_only_for_a_purpose_there_is():
    for why in ("mirror", "Sync", "sync "):
        with pytest.raises(ValueError, match="a caller calls for name, pair, sync"):
            Session(
                Role.CALLER, Me(CALLER_ID, "L", CALLER_KEY), PAIRED, Clock(), why=why,
                other_key=LISTENER_KEY.public,
            )  # fmt: skip


def test_a_display_name_with_nothing_to_show_is_refused():
    for name in ("", "  ", "\x1b‮", "\n"):
        with pytest.raises(ValueError, match="a display name with something to show"):
            Me(LISTENER_ID, name, LISTENER_KEY)
    assert Me(LISTENER_ID, "Studio‮PC", LISTENER_KEY)  # cleaned when said


# ---------- the deadline's terms, and the clock asked again


def test_the_deadline_before_the_proof_is_the_greetings_end_whatever_arrives():
    listener = a_listener()
    drive(listener, HELLO_SYNC)
    started = listener._started
    big = wire.encode({"type": "proof", "pad": "x" * 100_000})
    listener.clock.advance(80)
    listener.receive(big[:1000])  # bytes of a frame not yet whole: no ping, no stretch
    assert listener.tick().send == []
    assert listener.deadline == started + 90


def test_the_deadline_is_the_silences_end_when_it_comes_first():
    caller = ready_link().caller
    heard = caller._heard
    caller.clock.advance(80)
    caller.send({"type": "offer"})
    assert caller.deadline == heard + 90


def test_the_deadline_is_the_clocks_next_ask_when_it_comes_first():
    link = ready_link()
    caller = link.caller
    compared = caller._compared
    caller.clock.advance(590)
    caller.receive(wire.encode({"type": "ping"}))
    caller.send({"type": "offer"})
    assert caller.deadline == compared + 600
    caller.clock.advance(10)
    assert caller.tick().send == [{"type": "clock"}]


def test_a_clock_ask_never_answered_is_asked_again_every_10_minutes():
    """Until a first answer the listener's offset is unknown (no ClockCompared: peers waits); a
    late answer is matched to the ask it answers, oldest first."""
    listener = a_listener()
    sent, events = drive(listener, HELLO_SYNC, proof())
    assert sent[-1] == {"type": "clock"} and not of(events, ClockCompared)
    assert listener.offset_ms is None
    asks = []
    for _ in range(25):
        listener.clock.advance(60)
        listener.receive(wire.encode({"type": "ping"}))
        asks += [m for m in listener.tick().send if m["type"] == "clock"]
    assert len(asks) == 2 and not listener.closed  # at 10 and 20 minutes
    caller_time = listener._utc() + 7_000
    step = listener.receive(wire.encode({"type": "clock-reply", "time": caller_time}))
    (compared,) = of(step.events, ClockCompared)
    assert compared.offset_ms == 7_000 + 25 * 60 * 500  # half of the oldest ask's 25 minutes
    step = listener.receive(wire.encode({"type": "clock-reply", "time": listener._utc()}))
    assert of(step.events, ClockCompared)[0].offset_ms == 15 * 60 * 500
    step = listener.receive(wire.encode({"type": "clock-reply", "time": listener._utc()}))
    assert of(step.events, ClockCompared)[0].offset_ms == 5 * 60 * 500
    step = listener.receive(wire.encode({"type": "clock-reply", "time": 0}))
    assert of(step.events, Closed)[0].reason == OUT_OF_STEP


def test_a_tick_at_its_own_deadline_pings_whatever_the_start_time():
    """The review's probe: 234.43537133582825 + 30 - 234.43537133582825 is 29.99999999999997, so a
    tick comparing a difference did nothing at the deadline it gave."""
    for start in (234.43537133582825, 0.1, 1e9 + 0.3):
        clock = Clock()
        clock.mono = start
        caller = a_caller(clock=clock)
        caller.start()
        clock.mono = caller.deadline
        assert caller.tick().events, start  # before the proof: the greeting's end
        link = Link()
        for c in link.clocks.values():
            c.mono = start
        link.start()
        caller = link.caller
        link.clocks["caller"].mono = caller.deadline
        assert caller.tick().send == [{"type": "ping"}], start


@given(
    st.floats(0, 1e9, allow_nan=False),
    st.sampled_from([0.0, 0.1, 1.7, 29.999]),
    st.integers(5, 60),
)
@example(234.43537133582825, 0.0, 5)
def test_a_tick_at_the_deadline_always_acts(start, trip, steps):
    """`deadline` and `tick` use the same sums, so stepping a connection from deadline to deadline
    never stalls: at each (or later, when a slow trip made it late), the due side says something,
    closes, or its deadline moves on. Exactly at it too: start times whose sums round (a probe of
    the review's found tick doing nothing at its own deadline)."""
    link = Link(trip=(trip, trip))
    for clock in link.clocks.values():
        clock.mono = start
    link.start()
    for _ in range(steps):
        due = {side: s.deadline for side, s in link.sides.items() if s.deadline is not None}
        if not due:
            break
        side = min(due, key=due.get)
        gap = due[side] - link.clocks[side].mono  # below 0 when a slow trip made it late
        if gap > 0:
            link.advance_clocks(gap)
            link.clocks[side].mono = due[side]
        before = due[side]
        step = link.sides[side].tick()
        acted = step.send or step.events or link.sides[side].deadline != before
        assert acted, (side, before)
        link.out(side, step)
        link.run()


# ---------- the owner's rules of Dec 11: refusals, silence, strict until proved

REFUSALS = {
    NEW_KEY: (HELLO_SYNC, proof(key=NEW_CALLER_KEY), NEW_CALLER_KEY),
    REMOVED: (HELLO_SYNC, proof(key=THIRD_KEY, computer=THIRD_ID), THIRD_KEY),
    NOT_IN_CLUSTER: (HELLO_SYNC, proof(key=STRANGER_KEY, computer="x"), STRANGER_KEY),
    ANOTHER_LIBRARY: (HELLO_SYNC, proof(library=OTHER_LIBRARY), CALLER_KEY),
    THIS_COMPUTER: (HELLO_SYNC, proof(key=LISTENER_KEY), LISTENER_KEY),
}
REFUSING = members(
    (CALLER_ID, fp(CALLER_KEY)), (LISTENER_ID, fp(LISTENER_KEY)), removed=[THIRD_KEY]
)


@pytest.mark.parametrize("reason", list(REFUSALS))
def test_every_failed_proof_tells_the_caller_only_not_accepted(reason):
    """Decision 1: the caller learns only "not accepted"; the listener keeps the precise reason
    and the key's fingerprint, for its Sync page's listing and Explain."""
    hello, claim, key = REFUSALS[reason]
    sent, events = drive(a_listener(REFUSING), hello, claim)
    assert sent[-1] == {"type": "bye", "reason": NOT_ACCEPTED}
    (closed,) = of(events, Closed)
    assert (closed.reason, closed.fingerprint) == (reason, fp(key))
    caller = a_caller()
    caller.start()
    (told,) = of(caller.receive(wire.encode(sent[-1])).events, Closed)
    assert (told.reason, told.detail, told.by_other) == (NOT_ACCEPTED, "", True)


@pytest.mark.parametrize("reason", list(REFUSALS))
def test_a_key_explain_was_pressed_for_is_told_the_reason_and_no_other_key_is(reason):
    hello, claim, key = REFUSALS[reason]
    for allowed, told in (
        ({fp(key)}, f"{NOT_ACCEPTED}: {reason}"),
        ({fp(key).upper()}, f"{NOT_ACCEPTED}: {reason}"),
        ({fp(STRANGER_KEY if key != STRANGER_KEY else CALLER_KEY)}, NOT_ACCEPTED),
        (set(), NOT_ACCEPTED),
    ):
        listener = Session(
            Role.LISTENER,
            Me(LISTENER_ID, "Studio-PC", LISTENER_KEY),
            REFUSING,
            Clock(),
            nonce=NONCE,
            explain=frozenset(allowed),
        )
        listener.start()
        sent, events = drive(listener, hello, claim)
        assert sent[-1] == {"type": "bye", "reason": told}, allowed
        assert of(events, Closed)[0].reason == reason
    caller = a_caller()
    caller.start()
    (closed,) = of(caller.receive(wire.encode({"type": "bye", "reason": told})).events, Closed)
    assert closed.reason == NOT_ACCEPTED


def test_a_bad_signature_is_never_explained_its_key_being_unproved():
    listener = Session(
        Role.LISTENER, Me(LISTENER_ID, "S", LISTENER_KEY), PAIRED, Clock(), nonce=NONCE,
        explain=frozenset({fp(CALLER_KEY)}),
    )  # fmt: skip
    listener.start()
    sent, events = drive(listener, HELLO_SYNC, proof(sign=lambda k, m: bytes(64)))
    assert sent[-1] == {"type": "bye", "reason": NOT_ACCEPTED}
    assert of(events, Closed)[0].reason == BAD_PROOF


@pytest.mark.parametrize("relation", ["the listener removed", "unpaired", "the listener's new key"])
def test_a_caller_refusing_the_listeners_key_says_only_not_accepted_too(relation):
    link = link_for(SYNC, relation, "same").start()
    assert link.sent["caller"][-1] == {"type": "bye", "reason": NOT_ACCEPTED}
    (closed,) = of(link.events["caller"], Closed)
    assert closed.fingerprint == fp(RELATIONS[relation][3])


def trickle(session, data, per_second=1000):
    """`data` fed at `per_second` bytes a second, the session ticked each second."""
    steps = []
    for at in range(0, len(data), per_second):
        session.clock.advance(1.0)
        steps.append(session.receive(data[at : at + per_second]))
        steps.append(session.tick())
        if session.closed:
            break
    return steps


def test_once_proved_a_slow_file_never_times_out():
    """Decision 2: a 256 KiB data frame at 1 KB/s takes 4 minutes 22 s; every byte counts as
    hearing from the copy, so it stays open and the file goes up whole."""
    listener = ready_link().listener
    content = bytes(range(256)) * 1024
    stream = b"".join(wire.encode_file({"type": "offer"}, content))
    steps = trickle(listener, stream)
    assert len(steps) // 2 > 90 * 2 and not listener.closed
    got = [e.item for st in steps for e in st.events if isinstance(e, Received)]
    assert got[-1] == wire.Data(content)
    assert any(m["type"] == "ping" for st in steps for m in st.send)


def test_while_pairing_bytes_count_as_heard_too():
    listener = a_listener()
    drive(listener, HELLO_PAIR, proof(library=""), {"type": "confirm"})
    trickle(listener, wire.encode({"type": "commit", "pad": "x" * 150_000}))
    assert not listener.closed


def test_before_the_proof_a_slow_frame_closes_at_the_greetings_90_seconds():
    listener = a_listener()
    drive(listener, HELLO_SYNC)
    steps = trickle(listener, wire.encode({"type": "proof", "pad": "x" * 250_000}))
    assert listener.closed and len(steps) // 2 == 90
    assert of(steps[-1].events, Closed)[0].detail == "greeting"


def test_before_the_proof_file_data_closes_the_connection_even_after_a_message_naming_it():
    """Strict until proved: a hello naming data (a field it doesn't know) is read; its data not."""
    listener = a_listener()
    frames = wire.encode_file(HELLO_SYNC, b"abc")
    sent, events = drive(listener, b"".join(frames))
    assert [m["type"] for m in sent] == ["hello", "bye"]
    assert sent[-1] == {"type": "bye", "reason": f"{OUT_OF_STEP}: data"}


def test_the_deadline_is_the_pairings_minute_when_it_comes_first():
    listener = a_listener()
    drive(listener, HELLO_PAIR, proof(library=""))
    begun = listener.clock.monotonic()
    listener.clock.advance(50)
    listener.receive(wire.encode({"type": "commit"}))
    listener.tick()  # its ping at 50 s: the next at 80, the minute at 60
    assert listener.deadline == begun + 60
    listener.clock.advance(10)
    assert of(listener.tick().events, Closed)[0].reason == "unanswered"


def test_before_the_proof_the_greeting_ends_90_seconds_after_the_start_not_the_last_message():
    """A hello heard 10 s in: the greeting still ends at 90 s from the start, and the connection
    was last heard at that hello."""
    listener = a_listener()
    started = listener.clock.monotonic()
    listener.clock.advance(10)
    drive(listener, HELLO_SYNC)
    assert listener.deadline == started + 90
    listener.clock.advance(80)
    (closed,) = of(listener.tick().events, Closed)
    assert (closed.detail, closed.heard) == ("greeting", started + 10)
