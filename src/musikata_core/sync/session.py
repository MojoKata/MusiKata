"""One sync connection's steps (A8.6), as a state machine with no socket, thread or clock of its own
("sans-IO", A8.1): the edge feeds it the bytes TLS gave and calls `tick` when its deadline comes;
each call gives a Step, the messages to send and what happened (events). The clock is passed in.

    session = Session(Role.CALLER, me, cluster, clock, why=SYNC, other_key=listener_key)
    step = session.start()               # the caller's hello
    send(step.bytes()); handle(step.events)
    step = session.receive(read())       # messages in, in any chunking
    step = session.tick()                # at session.deadline: pings, the clock, silence

The steps, the listener's side and the caller's:

1. The caller says `hello` (the protocol versions it speaks, the log format it writes, its UTC
   time, and why it called: `name`, `pair` or `sync`); the listener answers with its own, which
   adds 32 random bytes (its nonce, passed in). The highest version both speak is used; none, and
   both close. The caller takes the listener's clock from the round trip: its time less half the
   trip.
2. `name`: the listener sends its display name and closes. Nothing else is said.
3. `sync`: the caller checks the listener's key (from TLS, passed in) against the cluster, and
   only when it is a member's sends its proof: its id, the library id, its public key, and its
   signature as `keys.PROOF` over the listener's fingerprint, the library id and the nonce. The
   listener checks the signature first, and only then what the proof claims: this computer's own
   key, "this computer"; its own id, "not in the cluster" (never naming it); another library,
   "another library"; then the key against the cluster: a member's, and it answers `welcome` with
   its own id; a known id with another key, "new key"; a removed key, "removed"; else "not in the
   cluster". Computer and library ids are compared exactly as written (A2.8: lower-case UUIDs).
   Whatever the reason, the caller is told only "not accepted" (a `bye`), unless its key is one
   Explain was pressed for, which is told the reason too; the listener's Closed keeps it, with the
   id claimed and the key's fingerprint. A caller refusing the listener's key says the same.
4. `pair`: the caller proves its key over no library (""), and both hand the connection to the
   pairing (A8.8), behind the Pairing interface; its messages go to it, and only in this step, and
   the connection closes when its request ends (unanswered for a minute, refused, cancelled).
5. Once welcomed, both are ready: the messages of the types `passes` names (the log's, the
   transfer's) and their files' data go up as events. The listener asks the caller's clock at
   once (until it is answered the offset is unknown: no ClockCompared yet, and `peers` waits); each
   side asks again 10 minutes after its last comparison or its last ask, an ask never answered
   being asked again. Further apart than 5 minutes, the copy's sync pauses (`peers`), the
   connection kept.

Until the other has proved itself (ready, or pairing) the session is strict: only the next step's
message is taken (and a `bye`); anything else, a ping or a type it doesn't know included, closes
the connection, and the greeting must be done 90 seconds after it started, whatever arrives. Once
proved: a `ping` after 30 seconds of saying nothing; any bytes arriving count as hearing from it,
and 90 seconds of hearing nothing closes the connection; a type no one here knows is answered
`unknown` (once ready) and passed by, with any data it names. A message out of its step, malformed,
or a broken stream closes the connection with a `bye` saying why: its reason, then ": " and a
detail where there is one. Once closed, nothing more is read. Nothing runs before `start`."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from musikata_core.clock import Clock
from musikata_core.sync import keys, wire
from musikata_core.sync.wire import Data, Message

PROTOCOL_VERSIONS = (1,)
LOG_FORMAT = 1
PING_AFTER = 30.0  # seconds of saying nothing before a ping
SILENT_FOR = 90.0  # seconds of hearing nothing before the connection ends
CLOCK_EVERY = 600.0  # seconds between comparisons of the clocks
CLOCK_OFF_MS = 5 * 60 * 1000  # further apart than this, sync with that copy pauses

NAME, PAIR, SYNC = "name", "pair", "sync"
PURPOSES = (NAME, PAIR, SYNC)

# why a connection closed: a bye's reason, and a Closed event's
DONE = "done"
TIMED_OUT = "timed out"
LOST = "connection lost"
BROKEN = "broken"
MALFORMED = "malformed"
OUT_OF_STEP = "out of step"
NEWER = "newer version"  # the other speaks only versions newer than any here
OLDER = "older version"
NO_COMMON = "no common version"
UNKNOWN_PURPOSE = "unknown purpose"
THIS_COMPUTER = "this computer"
NOT_IN_CLUSTER = "not in the cluster"
REMOVED = "removed"
NEW_KEY = "new key"
ANOTHER_LIBRARY = "another library"
BAD_PROOF = "bad proof"
NOT_ACCEPTED = "not accepted"  # what a caller is told of any failed proof, unless explained
NOT_PAIRING = "not pairing"  # a listener given no pairing asked to pair


class Role(Enum):
    CALLER = "caller"
    LISTENER = "listener"


class Standing(Enum):
    MEMBER = "member"
    NEW_KEY = "new key"  # a member's id with another key
    REMOVED = "removed"
    STRANGER = "stranger"


@dataclass(frozen=True)
class Me:
    """This computer, as a connection needs it."""

    computer: str
    name: str
    key: keys.Key
    versions: tuple[int, ...] = PROTOCOL_VERSIONS
    log_format: int = LOG_FORMAT

    def __post_init__(self) -> None:
        if not wire.clean(self.name, wire.MAX_NAME).strip():
            raise ValueError(f"a display name with something to show: {self.name!r}")


@dataclass(frozen=True)
class Cluster:
    """What a key is checked against (A8.9, `cluster`'s to work out): this copy's library id (""
    when it isn't paired), each member's computer id and fingerprint, and every fingerprint
    removed."""

    library: str = ""
    members: Mapping[str, str] = field(default_factory=dict)
    removed: frozenset[str] = frozenset()

    def member_of(self, fingerprint: str) -> str | None:
        """The id of the member whose key this is, if one's is and it wasn't removed."""
        if self.has_removed(fingerprint):
            return None
        return next(
            (c for c, f in self.members.items() if keys.same_fingerprint(f, fingerprint)), None
        )

    def standing(self, computer: str, fingerprint: str) -> Standing:
        """Where a computer proving this key stands: a member under its own id, a member's id with
        another key, a removed key, or a stranger (a member's key under another id included)."""
        if self.has_removed(fingerprint):
            return Standing.REMOVED
        if self.member_of(fingerprint) == computer:
            return Standing.MEMBER
        if computer in self.members and self.member_of(fingerprint) is None:
            return Standing.NEW_KEY
        return Standing.STRANGER

    def has_removed(self, fingerprint: str) -> bool:
        """Whether this key was removed from the cluster."""
        return any(keys.same_fingerprint(f, fingerprint) for f in self.removed)


class Pairing(Protocol):
    """The pairing's steps (A8.8, `pairing`'s), which the session hands a `pair` connection to once
    the caller's key is proved. It gives the messages to send; once its request is over (unanswered
    for a minute, refused, cancelled, or paired) `ended` says why, and the session closes with that
    reason. Its own timer (the minute) is its `deadline`, on the session's clock; the session's
    tick calls its tick. What is done to it from outside (Pair or Cancel pressed) is followed by a
    session tick, which sends what it then has to say and closes if it ended."""

    types: frozenset[str]  # the types of message it takes

    @property
    def ended(self) -> str | None: ...

    @property
    def deadline(self) -> float | None: ...

    def begin(self, calling: bool, own: keys.Key, other: bytes) -> list[Message]: ...

    def receive(self, message: Message) -> list[Message]: ...

    def tick(self) -> list[Message]: ...


# ---------- events


@dataclass(frozen=True)
class Greeted:
    """The other's hello: the versions it speaks and the log format it writes (R20.13)."""

    versions: tuple[int, ...]
    log_format: int


@dataclass(frozen=True)
class Named:
    """The listener's display name, what `name` asked."""

    name: str


@dataclass(frozen=True)
class PairingBegun:
    """A `pair` connection handed to the pairing: the other's public key, and its id when it said
    one (the caller's)."""

    key: bytes
    computer: str | None


@dataclass(frozen=True)
class Ready:
    """A member, its key checked both ways: who it is, and the version and log format spoken."""

    computer: str
    key: bytes
    version: int
    log_format: int


@dataclass(frozen=True)
class ClockCompared:
    """The other's clock less this one's, in milliseconds; `off` when sync with it pauses."""

    offset_ms: int
    off: bool


@dataclass(frozen=True)
class Received:
    """A message for the layer above (a type `passes` names), or a part of the file it named."""

    item: Message | Data


@dataclass(frozen=True)
class NotUnderstood:
    """The other answered "unknown" to a message of this type."""

    type: str


@dataclass(frozen=True)
class Closed:
    """The connection is over: why (the precise reason, whatever the other was told), said by which
    side, with what detail, the other's id when it said one (never this computer's), when it was
    last heard (the monotonic clock: "Last seen"), and the key refused, for the Sync page's listing
    and its Explain."""

    reason: str
    by_other: bool = False
    detail: str = ""
    computer: str | None = None
    heard: float = 0.0
    fingerprint: str | None = None  # the other's key, when a proof or its key was refused


Event = Greeted | Named | PairingBegun | Ready | ClockCompared | Received | NotUnderstood | Closed


@dataclass
class Step:
    """What one call gives: the messages to send, in order, and what happened."""

    send: list[Message] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    def bytes(self) -> bytes:
        return b"".join(wire.encode(m) for m in self.send)


# ---------- pure functions


def common_version(mine: tuple[int, ...], theirs: tuple[int, ...]) -> int | str:
    """The highest version both speak, or why there is none: NEWER when every one of theirs is
    newer than all of mine, OLDER when older, else NO_COMMON."""
    both = set(mine) & set(theirs)
    if both:
        return max(both)
    if min(theirs) > max(mine):
        return NEWER
    return OLDER if max(theirs) < min(mine) else NO_COMMON


def proof_message(listener_key: bytes, library: str, nonce: bytes) -> bytes:
    """What the caller's proof signs after its context: the listener's fingerprint (32 bytes), the
    library id (UTF-8) and the nonce (32 bytes); the two of fixed length keep it unambiguous."""
    return bytes.fromhex(keys.fingerprint(listener_key)) + library.encode() + nonce


def clock_offset(their_time_ms: int, trip: float, my_time_ms: int) -> int:
    """The other's clock less this one's, in milliseconds, from an answer received at `my_time_ms`
    after a round trip of `trip` seconds: the answer was made about half the trip ago (A8.6)."""
    return round(their_time_ms + trip * 500 - my_time_ms)


def clock_off(offset_ms: int) -> bool:
    """Whether two clocks are further apart than 5 minutes, either way."""
    return abs(offset_ms) > CLOCK_OFF_MS


def kept(own: str, other: str, own_called: bool) -> bool:
    """Two copies that called each other at once keep the connection the lower computer id made
    (A8.6): whether this side keeps the one it called (`own_called`) or the one it answered. Ids
    are compared exactly as written, as everywhere (A2.8 writes them as lower-case UUIDs), so both
    sides choose the same."""
    caller = own if own_called else other
    return caller == min(own, other)


# ---------- the session

_START, _HELLO, _NAME, _PROOF, _WELCOME, _PAIRING, _READY, _CLOSED = range(8)
_GREETING = (_HELLO, _NAME, _PROOF, _WELCOME)  # the steps before ready or pairing (a role's own)
_PROVED = (_PAIRING, _READY)  # the other has proved itself: any bytes from it count as heard


class Session:
    """One connection, either side of it. The caller is given why it called and the listener's key
    as TLS showed it; the listener, its 32 random bytes, and the fingerprints of the keys whose
    refusals are explained (Explain pressed on the Sync page; their 10 minutes are the caller of
    the session's to keep). A `pair` connection needs a Pairing."""

    def __init__(
        self,
        role: Role,
        me: Me,
        cluster: Cluster,
        clock: Clock,
        *,
        why: str | None = None,
        other_key: bytes | None = None,
        nonce: bytes | None = None,
        pairing: Pairing | None = None,
        passes: frozenset[str] = frozenset(),
        explain: frozenset[str] = frozenset(),
    ) -> None:
        if role is Role.CALLER and (not why or other_key is None or len(other_key) != 32):
            raise ValueError("a caller is given why it calls and the listener's 32-byte key")
        if role is Role.CALLER and why not in PURPOSES:
            raise ValueError(f"a caller calls for {', '.join(PURPOSES)}, not {why!r}")
        if role is Role.CALLER and why == PAIR and pairing is None:
            raise ValueError("a caller asking to pair needs a pairing")
        if role is Role.LISTENER and (nonce is None or len(nonce) != 32):
            raise ValueError("a listener is given 32 random bytes")
        self.role, self.me, self.cluster, self.clock = role, me, cluster, clock
        self.why = why
        self.other_key = other_key
        self.other: str | None = None  # the other's computer id, once said
        self.version: int | None = None
        self.log_format: int | None = None  # the other's
        self.offset_ms: int | None = None
        self._nonce = nonce
        self._pairing = pairing
        self._passes = passes
        self._explain = explain  # fingerprints a refusal is explained to (Explain, A8.6)
        self._reader = wire.Reader()
        self._step = _START
        now = clock.monotonic()
        self._heard = self._said = self._started = now
        self._hello_at = now
        self._compared: float | None = None  # when the clocks were last compared
        self._asks: deque[float] = deque()  # when the clock was asked, each answer still to come
        self._data_up = False  # whether the data of the file last named goes up, or is passed by

    @property
    def closed(self) -> bool:
        return self._step == _CLOSED

    @property
    def ready(self) -> bool:
        return self._step == _READY

    @property
    def proved(self) -> bool:
        """Whether the other has proved itself (ready, or pairing): until then the edge counts the
        connection among the unproved it caps (A8.6, "At the edge")."""
        return self._step in _PROVED

    @property
    def deadline(self) -> float | None:
        """When `tick` is next wanted, on the monotonic clock; None before start and once closed.
        A tick at this time always does something (tick compares against these same sums)."""
        if self._step in (_START, _CLOSED):
            return None
        times = [self._silent_at()]
        times += [
            t for t in (self._greeting_at(), self._clock_at(), self._ping_at()) if t is not None
        ]
        if self._step == _PAIRING:
            assert self._pairing is not None
            times += [t for t in (self._pairing.deadline,) if t is not None]
        return min(times)

    def _silent_at(self) -> float:
        return self._heard + SILENT_FOR

    def _ping_at(self) -> float | None:
        """Pings only once the other has proved itself: before, the greeting's 90 s alone apply."""
        return self._said + PING_AFTER if self._step in _PROVED else None

    def _greeting_at(self) -> float | None:
        return self._started + SILENT_FOR if self._step in _GREETING else None

    def _clock_at(self) -> float | None:
        """When the clock is next asked: 10 minutes after the last comparison or the last ask,
        whichever came later, an ask never answered being asked again."""
        if not self.ready:
            return None
        asked = self._asks[-1] if self._asks else None
        return max(t for t in (asked, self._compared) if t is not None) + CLOCK_EVERY

    # ----- what the edge calls

    def start(self) -> Step:
        """The connection is up (TLS done): every timer starts now; the caller says hello, the
        listener waits for it."""
        step = Step()
        if self._step != _START:
            return step
        self._step = _HELLO
        now = self.clock.monotonic()
        self._heard = self._said = self._started = self._hello_at = now
        if self.role is Role.CALLER:
            hello = wire.Hello(self.me.versions, self.me.log_format, self._utc(), why=self.why)
            self._send(step, hello.to_wire())
        return step

    def receive(self, data: bytes) -> Step:
        """Bytes read from the connection, in any chunking; once closed, nothing is read or kept.
        Once the other has proved itself any bytes count as hearing from it, a frame not yet whole
        too (a slow file never times out); before, only whole messages are heard, and they never
        stretch the greeting's 90 seconds."""
        step = Step()
        if self.closed:
            return step
        now = self.clock.monotonic()
        if data and self._step in _PROVED:
            self._heard = now
        for item in self._reader.feed(data):
            if self.closed:
                break
            self._heard = now
            self._item(step, item)
        return step

    def end(self) -> Step:
        """The connection ended under it (the other closed, or the network went)."""
        step = Step()
        if not self.closed:
            broken = self._reader.end()
            if broken is None:
                self._close(step, LOST, say=False)
            else:
                self._close(step, BROKEN, broken.reason, say=False)
        return step

    def tick(self) -> Step:
        """Time passed: the connection closed after 90 seconds of silence, the clocks compared
        every 10 minutes, a ping after 30 seconds of saying nothing."""
        step = Step()
        if self._step in (_START, _CLOSED):
            return step
        now = self.clock.monotonic()
        greeting, clock, ping = self._greeting_at(), self._clock_at(), self._ping_at()
        if greeting is not None and now >= greeting:  # before the proof, its 90 s alone count
            self._close(step, TIMED_OUT, "greeting")
            return step
        if now >= self._silent_at():
            self._close(step, TIMED_OUT)
            return step
        if self._step == _PAIRING:
            assert self._pairing is not None
            self._from_pairing(step, self._pairing.tick())
            if self.closed:
                return step
        if clock is not None and now >= clock:
            self._ask_clock(step)
        if ping is not None and now >= ping:
            self._send(step, wire.Ping().to_wire())
        return step

    def send(self, message: Message) -> Step:
        """A message of the layer above, once ready. ValueError before: MusiKata's own mistake."""
        if not self.ready:
            raise ValueError("a connection sends the layer above's messages only once ready")
        step = Step()
        self._send(step, message)
        return step

    def close(self, reason: str) -> Step:
        """This side ends the connection (sync turned off, the other connection kept)."""
        step = Step()
        if not self.closed:
            self._close(step, reason)
        return step

    # ----- what came in

    def _item(self, step: Step, item: Message | Data | wire.Broken) -> None:
        if isinstance(item, wire.Broken):
            self._close(step, BROKEN, item.reason)
        elif isinstance(item, Data):
            if self._step not in _PROVED:
                self._close(step, OUT_OF_STEP, "data")
            elif self._data_up:
                step.events.append(Received(item))
        else:
            if "data" in item:  # a file named: its data goes where this message goes
                self._data_up = False
            self._message(step, item)

    def _message(self, step: Step, message: Message) -> None:
        try:
            kind = wire.parse(message)
        except wire.MessageError as e:
            self._close(step, MALFORMED, str(e))
            return
        if isinstance(kind, wire.Bye):
            reason, _, detail = kind.reason.partition(": ")
            self._close(step, reason, detail, by_other=True, say=False)
        elif isinstance(kind, wire.Unrecognized):
            self._other_type(step, message)
        elif self._step not in _PROVED and isinstance(kind, wire.Ping | wire.Unknown):
            self._close(step, OUT_OF_STEP, kind.type)  # strict until proved: the next step only
        elif isinstance(kind, wire.Ping):
            pass
        elif isinstance(kind, wire.Unknown):
            step.events.append(NotUnderstood(kind.of))
        elif not self._known(step, kind):
            self._close(step, OUT_OF_STEP, kind.type)

    def _known(self, step: Step, kind: wire.Kind) -> bool:
        """A kind of the session's, handled when this side takes it at this step."""
        caller, at = self.role is Role.CALLER, self._step
        if isinstance(kind, wire.Hello) and at == _HELLO:
            (self._caller_hello if caller else self._listener_hello)(step, kind)
        elif isinstance(kind, wire.Name) and at == _NAME:
            step.events.append(Named(kind.name))
            self._close(step, DONE)
        elif isinstance(kind, wire.Welcome) and at == _WELCOME:
            self._welcome(step, kind)
        elif isinstance(kind, wire.Proof) and at == _PROOF:
            self._proof(step, kind)
        elif isinstance(kind, wire.Clock) and at == _READY:
            self._send(step, wire.ClockReply(self._utc()).to_wire())
        elif isinstance(kind, wire.ClockReply) and at == _READY and self._asks:
            self._clock_reply(step, kind)
        else:
            return False
        return True

    def _other_type(self, step: Step, message: Message) -> None:
        """A type no kind of the session's has: the pairing's, the layer above's, or unknown."""
        type_ = message["type"]
        if self._pairing is not None and type_ in self._pairing.types:
            if self._step != _PAIRING:
                self._close(step, OUT_OF_STEP, type_)
                return
            self._from_pairing(step, self._pairing.receive(message))
        elif type_ in self._passes:
            if self._step != _READY:
                self._close(step, OUT_OF_STEP, type_)
                return
            step.events.append(Received(message))
            self._data_up = self._data_up or "data" in message
        elif self._step != _READY:  # unknown answers only once ready: strict until then
            self._close(step, OUT_OF_STEP, type_)
        else:
            self._send(step, wire.Unknown(type_).to_wire())

    def _caller_hello(self, step: Step, hello: wire.Hello) -> None:
        if hello.nonce is None:
            self._close(step, MALFORMED, "hello: no nonce")
            return
        now = self.clock.monotonic()
        self.offset_ms = clock_offset(hello.time, now - self._hello_at, self._utc())
        self._compared = now
        if not self._greeted(step, hello):
            return
        assert self.other_key is not None
        if self.other_key == self.me.key.public:
            self._refuse(step, THIS_COMPUTER, None, self.other_key)
        elif self.why == NAME:
            self._step = _NAME
        elif self.why == PAIR:
            self._prove(step, "", hello.nonce)
            self._begin_pairing(step, None)
        else:
            member = self.cluster.member_of(keys.fingerprint(self.other_key))
            if member is None:
                removed = self.cluster.has_removed(keys.fingerprint(self.other_key))
                self._refuse(step, REMOVED if removed else NOT_IN_CLUSTER, None, self.other_key)
                return
            self._prove(step, self.cluster.library, hello.nonce)
            self._step = _WELCOME

    def _listener_hello(self, step: Step, hello: wire.Hello) -> None:
        if hello.why is None:
            self._close(step, MALFORMED, "hello: no why")
            return
        self.why = hello.why
        mine = wire.Hello(self.me.versions, self.me.log_format, self._utc(), nonce=self._nonce)
        self._send(step, mine.to_wire())
        if not self._greeted(step, hello):
            return
        if hello.why not in PURPOSES:
            self._close(step, UNKNOWN_PURPOSE, hello.why)
        elif hello.why == PAIR and self._pairing is None:
            self._close(step, NOT_PAIRING)
        elif hello.why == NAME:
            self._send(step, wire.Name(self.me.name).to_wire())
            self._close(step, DONE)
        else:
            self._step = _PROOF

    def _greeted(self, step: Step, hello: wire.Hello) -> bool:
        """The other's hello read: the version both speak, or the connection closed for none."""
        step.events.append(Greeted(hello.versions, hello.log_format))
        self.log_format = hello.log_format
        version = common_version(self.me.versions, hello.versions)
        if isinstance(version, str):
            self._close(step, version, ", ".join(map(str, hello.versions)))
            return False
        self.version = version
        return True

    def _prove(self, step: Step, library: str, nonce: bytes) -> None:
        assert self.other_key is not None
        signature = keys.sign(
            self.me.key, keys.PROOF, proof_message(self.other_key, library, nonce)
        )
        proof = wire.Proof(self.me.computer, library, self.me.key.public, signature)
        self._send(step, proof.to_wire())

    def _proof(self, step: Step, proof: wire.Proof) -> None:
        assert self._nonce is not None
        signed = proof_message(self.me.key.public, proof.library, self._nonce)
        if not keys.verify(proof.key, keys.PROOF, signed, proof.signature):
            self._refuse(step, BAD_PROOF, None, None)  # nothing it claims is proved: none named
            return
        # proved: the key is the caller's own; only now is anything said of what it claims
        if proof.key == self.me.key.public:
            self._refuse(step, THIS_COMPUTER, None, proof.key)
            return
        if proof.computer == self.me.computer:  # never named: it isn't the computer it claims
            self._refuse(step, NOT_IN_CLUSTER, None, proof.key)
            return
        if proof.library != ("" if self.why == PAIR else self.cluster.library):
            self._refuse(step, ANOTHER_LIBRARY, proof.computer, proof.key)
            return
        self.other_key = proof.key
        if self.why == PAIR:
            self._begin_pairing(step, proof.computer)
            return
        standing = self.cluster.standing(proof.computer, keys.fingerprint(proof.key))
        if standing is not Standing.MEMBER:
            reason = {Standing.NEW_KEY: NEW_KEY, Standing.REMOVED: REMOVED}
            self._refuse(step, reason.get(standing, NOT_IN_CLUSTER), proof.computer, proof.key)
            return
        self.other = proof.computer
        self._send(step, wire.Welcome(self.me.computer, self.cluster.library).to_wire())
        self._ready(step)
        self._ask_clock(step)

    def _welcome(self, step: Step, welcome: wire.Welcome) -> None:
        assert self.other_key is not None and self.offset_ms is not None
        if welcome.computer != self.cluster.member_of(keys.fingerprint(self.other_key)):
            self._refuse(step, NOT_IN_CLUSTER, welcome.computer, self.other_key)
            return
        if welcome.library != self.cluster.library:
            self._refuse(step, ANOTHER_LIBRARY, welcome.computer, self.other_key)
            return
        self.other = welcome.computer
        self._ready(step)
        step.events.append(ClockCompared(self.offset_ms, clock_off(self.offset_ms)))

    def _ready(self, step: Step) -> None:
        assert self.other is not None and self.other_key is not None
        assert self.version is not None
        self._step = _READY
        assert self.log_format is not None
        step.events.append(Ready(self.other, self.other_key, self.version, self.log_format))

    def _begin_pairing(self, step: Step, computer: str | None) -> None:
        assert self._pairing is not None and self.other_key is not None
        self._step = _PAIRING
        self.other = computer
        step.events.append(PairingBegun(self.other_key, computer))
        calling = self.role is Role.CALLER
        self._from_pairing(step, self._pairing.begin(calling, self.me.key, self.other_key))

    def _from_pairing(self, step: Step, messages: list[Message]) -> None:
        """The pairing's messages sent; once its request is over, the connection closes with it."""
        assert self._pairing is not None
        for message in messages:
            self._send(step, message)
        if self._pairing.ended is not None:
            self._close(step, self._pairing.ended)

    def _clock_reply(self, step: Step, reply: wire.ClockReply) -> None:
        now = self.clock.monotonic()
        self.offset_ms = clock_offset(reply.time, now - self._asks.popleft(), self._utc())
        self._compared = now
        step.events.append(ClockCompared(self.offset_ms, clock_off(self.offset_ms)))

    def _ask_clock(self, step: Step) -> None:
        self._asks.append(self.clock.monotonic())
        self._send(step, wire.Clock().to_wire())

    # ----- what goes out

    def _send(self, step: Step, message: Message) -> None:
        step.send.append(message)
        self._said = self.clock.monotonic()

    def _refuse(self, step: Step, reason: str, computer: str | None, key: bytes | None) -> None:
        """A proof, or the other's key, refused: the other is told only NOT_ACCEPTED, unless its
        key is one Explain was pressed for (A8.6); this side's Closed keeps the precise reason, the
        id claimed and the key's fingerprint."""
        fingerprint = None if key is None else keys.fingerprint(key)
        explained = fingerprint is not None and any(
            keys.same_fingerprint(fingerprint, f) for f in self._explain
        )
        self._send(
            step, wire.Bye(f"{NOT_ACCEPTED}: {reason}" if explained else NOT_ACCEPTED).to_wire()
        )
        self._step = _CLOSED
        step.events.append(Closed(reason, False, "", computer, self._heard, fingerprint))

    def _close(
        self,
        step: Step,
        reason: str,
        detail: str = "",
        *,
        by_other: bool = False,
        say: bool = True,
        computer: str | None = None,
    ) -> None:
        if say:
            self._send(step, wire.Bye(f"{reason}: {detail}" if detail else reason).to_wire())
        self._step = _CLOSED
        who = computer if computer is not None else self.other
        step.events.append(Closed(reason, by_other, detail, who, self._heard))

    def _utc(self) -> int:
        return round(self.clock.now().timestamp() * 1000)
