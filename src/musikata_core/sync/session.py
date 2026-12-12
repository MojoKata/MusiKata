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
   pairing (A8.8), behind the Pairing interface; its messages (of the types it names, `records`
   among them) go to it, and only in this step, and the connection closes when its request ends
   (unanswered for a minute, refused, cancelled, paired); however it closes, the pairing is told.
5. Once welcomed, both are ready: the log's messages (`have` and `entry`, read as their kinds and
   malformed closing the connection, A8.10) go up as LogReceived, an entry past a message with its
   data frames, and the messages of the types `passes` names (the transfer's) and their files'
   data as Received; the layer above sends its own once ready (`send`, `send_data`). The listener
   asks the caller's clock at once (until it is answered the offset is unknown: no ClockCompared
   yet, and `peers` waits); each side asks again 10 minutes after its last comparison or its last
   ask, an ask never answered being asked again. Further apart than 5 minutes, the copy's sync
   pauses (`peers`), the connection kept.

The cluster's records (A8.9), when the session is given them (`records`, a `cluster.Records`; its
`Cluster` is then theirs): the caller's proof carries those that vouch for its key (its
introduction, back to the founding), and the listener checks them against its own and lets a key
they make a member's in; a refusal of a key the records remove carries, in its `bye`, the removals
naming it and the records that make their removers known, which the other checks as any record.
Once ready, each side says `records` with the fingerprints it holds, and answers the other's with
the records it lacks, and with its own `records` again when the other's lists some it lacks (so a
side that grew asks the other for what it has); records that check are kept and said (Learned), a
copy they take out (the other, or this one) ends the connection, and `theirs` is what the other is
known to hold. `hold` gives a session the copy's records as they grow
through other connections, and says `records` again to the other.

Until the other has proved itself (ready, or pairing) the session is strict: only the next step's
message is taken (and a `bye`); anything else, a ping or a type it doesn't know included, closes
the connection, and the greeting must be done 90 seconds after it started, whatever arrives. Once
proved: a `ping` after 30 seconds of saying nothing; any bytes arriving count as hearing from it,
and 90 seconds of hearing nothing closes the connection; a type no one here knows is answered
`unknown` (once ready) and passed by, with any data it names. A message out of its step, malformed,
or a broken stream closes the connection with a `bye` saying why: its reason, then ": " and a
detail where there is one. Once closed, nothing more is read. Nothing runs before `start`."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cached_property
from typing import TYPE_CHECKING, Any, Protocol

from musikata_core.clock import Clock
from musikata_core.sync import keys, wire
from musikata_core.sync.wire import Data, Message

if TYPE_CHECKING:  # cluster imports session, for its Cluster
    from musikata_core.sync import cluster as cluster_

PROTOCOL_VERSIONS = (1,)
LOG_FORMAT = 1
PING_AFTER = 30.0  # seconds of saying nothing before a ping
SILENT_FOR = 90.0  # seconds of hearing nothing before the connection ends
# seconds a caller that refused a removed key, handing it the removals, waits for its bye saying
# what it holds now (A8.9): the removals are delivered once it says so, never on TLS's goodbye
ANSWER_FOR = 10.0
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
        if self.computer != self.computer.lower():  # compared as written: A2.8 writes lower case
            raise ValueError(f"this computer's id is written in lower case: {self.computer!r}")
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
        """Whether this key was removed from the cluster (a set lookup, in either case)."""
        return isinstance(fingerprint, str) and fingerprint.lower() in self._removed

    @cached_property
    def _removed(self) -> frozenset[str]:
        return frozenset(f.lower() for f in self.removed)


class Pairing(Protocol):
    """The pairing's steps (A8.8, `pairing`'s), which the session hands a `pair` connection to once
    the caller's key is proved: the other's key (TLS's, or the caller's proof's) and its id when it
    said one (the caller's). It gives the messages to send; once its request is over (unanswered
    for a minute, refused, cancelled, or paired) `ended` says why, and the session closes with that
    reason. Its own timer (the minute) is its `deadline`, on the session's clock; the session's
    tick calls its tick. What is done to it from outside (Pair or Cancel pressed) is followed by a
    session tick, which sends what it then has to say and closes if it ended; its bye carries the
    pairing's `farewell`, the records it hands the other as it ends (a removal of the other's key,
    A8.9). However a `pair` connection closes (the other's bye, the connection lost, a step out of
    turn, a refusal), `closed` tells it why, whether the other said so, and the records the
    other's bye carried."""

    types: frozenset[str]  # the types of message it takes

    @property
    def ended(self) -> str | None: ...

    @property
    def farewell(self) -> tuple[Message, ...]: ...

    @property
    def deadline(self) -> float | None: ...

    def begin(
        self, calling: bool, own: keys.Key, other: bytes, computer: str | None
    ) -> list[Message]: ...

    def receive(self, message: Message) -> list[Message]: ...

    def tick(self) -> list[Message]: ...

    def closed(self, reason: str, by_other: bool, records: tuple[Message, ...] = ()) -> None: ...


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
class LogReceived:
    """One of the log's messages (`have`, `entry`, A8.10), read as its kind, or a part of the
    entry past a message it named: taken only once ready, and passed up to the log's exchange."""

    item: wire.Have | wire.Entry | Data


@dataclass(frozen=True)
class NotUnderstood:
    """The other answered "unknown" to a message of this type."""

    type: str


@dataclass(frozen=True)
class Learned:
    """Records of the cluster the other passed that checked and this side didn't hold (A8.9), and
    those refused with why; the session holds them from now on (`Session.records`), and the copy
    keeps them."""

    kept: tuple[Any, ...]  # cluster.Record
    refused: tuple[Any, ...] = ()  # cluster.Refused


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
    handed: tuple[str, ...] = ()  # the records its refusal carried, by fingerprint (A8.9)


Event = (
    Greeted
    | Named
    | PairingBegun
    | Ready
    | ClockCompared
    | Received
    | LogReceived
    | NotUnderstood
    | Learned
    | Closed
)


@dataclass
class Step:
    """What one call gives: the messages to send, in order, and what happened."""

    send: list[Message | Data] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    def bytes(self) -> bytes:
        return b"".join(
            wire.encode_data(m.chunk) if isinstance(m, Data) else wire.encode(m) for m in self.send
        )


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

_START, _HELLO, _NAME, _PROOF, _WELCOME, _PAIRING, _READY, _CLOSED, _ANSWER = range(9)
_UP, _LOG = "up", "log"  # where a named file's data goes: the layer above, or the log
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
        records: cluster_.Records | None = None,
        aside: Iterable[cluster_.Aside] = (),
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
        self.records = records
        # the clusters this copy left, kept only to hand the removals it signed there to the
        # computers they remove (A8.9)
        self.aside = tuple(aside)
        if records is not None:
            self.cluster = records.to_session()
        # the records the other is known to hold: those it said it has, sent or carried in its bye;
        # never those only sent to it, which a connection cut may lose
        self.theirs: frozenset[str] = frozenset()
        self._said_have: frozenset[str] | None = None  # what it held when it last said `records`
        self._their_have: set[str] = set()  # the other's `records`, while more follow
        self._sent: set[str] = set()  # the records sent it on this connection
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
        self._data_to: str | None = None  # where the data of the file last named goes: _UP, _LOG
        # a refusal that handed a removed key its removals, said once its bye answers (_ANSWER)
        self._refused: Closed | None = None
        self._answer_by = 0.0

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
    def pairing(self) -> bool:
        """Whether the connection is handed to its pairing: proved only as holding a key, so the
        edge counts it against its cap all the same, never closing it for room (A8.6)."""
        return self._step == _PAIRING

    @property
    def deadline(self) -> float | None:
        """When `tick` is next wanted, on the monotonic clock; None before start and once closed.
        A tick at this time always does something (tick compares against these same sums)."""
        if self._step in (_START, _CLOSED):
            return None
        if self._step == _ANSWER:
            return self._answer_by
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
        if self._step == _ANSWER:
            self._answered(step)
        elif not self.closed:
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
        if self._step == _ANSWER:
            if now >= self._answer_by:  # never answered: not known to hold them
                self._answered(step)
            return step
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

    def send_data(self, chunk: bytes) -> Step:
        """A data frame of the file the layer above's last message named, once ready. ValueError
        before, or for a frame wire can't make: MusiKata's own mistake."""
        if not self.ready:
            raise ValueError("a connection sends the layer above's data only once ready")
        wire.encode_data(chunk)  # its size checked now, not when the edge writes it
        step = Step()
        self._send(step, Data(chunk))
        return step

    def close(self, reason: str) -> Step:
        """This side ends the connection (sync turned off, the other connection kept)."""
        step = Step()
        if self._step == _ANSWER:
            self._answered(step)
        elif not self.closed:
            self._close(step, reason)
        return step

    # ----- what came in

    def _item(self, step: Step, item: Message | Data | wire.Broken) -> None:
        if isinstance(item, wire.Broken):
            self._close(step, BROKEN, item.reason)
        elif isinstance(item, Data):
            if self._step not in _PROVED:
                self._close(step, OUT_OF_STEP, "data")
            elif self._data_to == _UP:
                step.events.append(Received(item))
            elif self._data_to == _LOG:
                step.events.append(LogReceived(item))
        else:
            if "data" in item:  # a file named: its data goes where this message goes
                self._data_to = None
            self._message(step, item)

    def _message(self, step: Step, message: Message) -> None:
        try:
            kind = wire.parse(message)
        except wire.MessageError as e:
            if self._step == _ANSWER:
                self._answered(step)
            else:
                self._close(step, MALFORMED, str(e))
            return
        if self._step == _ANSWER:  # the removed key's bye: the removals it holds now, or nothing
            if isinstance(kind, wire.Bye) and kind.records:
                self.theirs |= self._held_of(kind.records)
            self._answered(step)
            return
        if isinstance(kind, wire.Bye):
            if kind.records and self.records is not None:
                # before the other proved itself, a bye's records are taken only as removals
                proved = self._step in _PROVED
                added = (self.records.add if proved else self.records.add_removals)(kind.records)
                self.theirs |= added.seen  # the other holds what it carried
                if added.kept or added.refused:
                    self._learned(step, added)
            reason, _, detail = kind.reason.partition(": ")
            if (
                self.why == SYNC and kind.records and self._own_removed()
            ):  # refused, handed its removals: it says it holds them now (A8.9)
                assert self.records is not None
                held = tuple(r.to_json() for r in self.records.removal_proof(self._own))
                said = _fitted(wire.Bye(f"{REMOVED}: {THIS_COMPUTER}", held))
                self._send(step, said.to_wire())
            self._close(step, reason, detail, by_other=True, say=False, records=kind.records)
        elif self._step == _PAIRING and message["type"] in self._pairing_types:
            assert self._pairing is not None  # its messages, `records` too, are the pairing's
            self._from_pairing(step, self._pairing.receive(message))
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
        elif isinstance(kind, wire.Records) and at == _READY:
            self._records(step, kind)
        elif isinstance(kind, wire.Have | wire.Entry) and at == _READY:
            step.events.append(LogReceived(kind))
            if isinstance(kind, wire.Entry) and kind.entry is None:
                self._data_to = _LOG
        else:
            return False
        return True

    @property
    def _pairing_types(self) -> frozenset[str]:
        return frozenset() if self._pairing is None else self._pairing.types

    def _other_type(self, step: Step, message: Message) -> None:
        """A type no kind of the session's has: the pairing's (out of its step: the pairing takes
        its own while pairing), the layer above's, or unknown."""
        type_ = message["type"]
        if type_ in self._pairing_types:
            self._close(step, OUT_OF_STEP, type_)
        elif type_ in self._passes:
            if self._step != _READY:
                self._close(step, OUT_OF_STEP, type_)
                return
            step.events.append(Received(message))
            if "data" in message:
                self._data_to = _UP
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
                fp = keys.fingerprint(self.other_key)
                removed = self.cluster.has_removed(fp) or self._aside_removed(fp)
                self._refuse(step, REMOVED if removed else NOT_IN_CLUSTER, None, self.other_key)
                return
            carried: tuple[Any, ...] = ()
            if self.records is not None:  # its vouching records, and its own removals, if any
                carried = self.records.vouching(self._own)
                carried += self.records.own_removals(self.me.computer)
            self._prove(step, self.cluster.library, hello.nonce, carried)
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

    def _prove(self, step: Step, library: str, nonce: bytes, records: Iterable[Any] = ()) -> None:
        assert self.other_key is not None
        signature = keys.sign(
            self.me.key, keys.PROOF, proof_message(self.other_key, library, nonce)
        )
        vouching = tuple({r.fingerprint: r.to_json() for r in records}.values())
        proof = wire.Proof(self.me.computer, library, self.me.key.public, signature, vouching)
        self._send(step, _fitted(proof).to_wire())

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
        fingerprint = keys.fingerprint(proof.key)
        taken: tuple[Any, ...] = ()
        shown = self.records
        if proof.records and self.records is not None:
            taken, shown = self._vouched(step, proof.computer, fingerprint, proof.records)
        standing = self.cluster.standing(proof.computer, fingerprint)
        if standing is Standing.STRANGER and self._aside_removed(fingerprint):
            standing = Standing.REMOVED  # removed in the cluster this copy left: told so
        if standing is not Standing.MEMBER:
            reason = {Standing.NEW_KEY: NEW_KEY, Standing.REMOVED: REMOVED}
            why = reason.get(standing, NOT_IN_CLUSTER)
            self._refuse(step, why, proof.computer, proof.key, taken, shown)
            return
        self.other = proof.computer
        self._send(step, wire.Welcome(self.me.computer, self.cluster.library).to_wire())
        self._ready(step)
        self._ask_clock(step)

    def _vouched(
        self, step: Step, computer: str, fingerprint: str, carried: tuple[Message, ...]
    ) -> tuple[tuple[Any, ...], cluster_.Records]:
        """The records a caller's proof carries, checked against this side's: all kept when the
        key they vouch for is then a member's; otherwise its removals alone, taken on their
        signatures whoever carries them, even on a call refused (A8.9). Gives the removals among
        them now held, which a refusal carries back so the caller knows they were delivered, and
        this side's records with all those that checked, which say why a key they bring is out
        (a newcomer's introduction this side hadn't, void here)."""
        assert self.records is not None
        whole = self.records.add(carried, extra=False)  # outside a ready connection
        added = whole
        cluster = whole.records.to_session()
        if not (whole.kept and cluster.standing(computer, fingerprint) is Standing.MEMBER):
            added = self.records.add_removals(carried)
        if self.records.work_out().is_in(self._own) and not added.records.work_out().is_in(
            self._own
        ):  # a proof's records never take this side out: they come in a `records`, once ready
            return (), self.records
        if added.kept:
            self._learned(step, added)
        held = added.records.held
        taken = tuple(held[fp] for fp in sorted(added.seen) if held[fp].kind == keys.REMOVAL)
        return taken, whole.records.merge(added.records)

    def _learned(self, step: Step, added: cluster_.Added) -> None:
        self.records = added.records
        self.cluster = added.records.to_session()
        step.events.append(Learned(added.kept, added.refused))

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
        self._say_have(step)

    # ----- the cluster's records, once ready (A8.9)

    @property
    def _own(self) -> str:
        return keys.fingerprint(self.me.key.public)

    def _own_removed(self) -> bool:
        """Whether this copy's records remove its own key."""
        return self.records is not None and self._own in self.records.work_out().removed

    def _say_have(self, step: Step) -> None:
        """`records` with the fingerprints held, in messages of HAVE_CHUNK each, all but the last
        saying more follow."""
        if self.records is not None:
            have = sorted(self.records.fingerprints)
            self._said_have = self.records.fingerprints
            for at in range(0, len(have), HAVE_CHUNK):
                part = tuple(have[at : at + HAVE_CHUNK])
                more = at + HAVE_CHUNK < len(have)
                self._send(step, wire.Records(have=part, more=more).to_wire())

    def _records(self, step: Step, message: wire.Records) -> None:
        if self.records is None:  # a copy that keeps none: as a type it doesn't know
            self._send(step, wire.Unknown(message.type).to_wire())
            return
        if message.records:
            added = self.records.add(message.records)
            self.theirs |= added.seen
            if added.kept or added.refused:
                self._learned(step, added)
            if self._still_in(step):
                return
            if self.records.fingerprints != self._said_have:  # grown: say so; the other goes on
                self._say_have(step)
        if message.have is not None:
            self._their_have |= {h.lower() for h in message.have}
            if message.more:
                return
            have, self._their_have = frozenset(self._their_have), set()
            self.theirs |= have
            self._send_lacking(step, have)  # never answered with `records` again: this side said
            # what it holds when ready and each time it changed, so the other has it already

    def _send_lacking(self, step: Step, have: frozenset[str]) -> None:
        """The records the other lacks, one message at a time: the first not yet sent on this
        connection; the other's next `records`, once it has taken them, brings the next, so what
        waits to be sent stays within A8.6's 4 MiB."""
        assert self.records is not None
        lacking = [r for r in self.records.lacking(have) if r.fingerprint not in self._sent]
        for chunk in chunks(lacking)[:1]:
            self._send(step, wire.Records(records=chunk).to_wire())
            self._sent |= {r.fingerprint for r in lacking[: len(chunk)]}

    def _still_in(self, step: Step) -> bool:
        """After records came in: the connection ends when they take either side out. True when
        it ended."""
        assert self.other is not None and self.other_key is not None
        if self.cluster.member_of(self._own) != self.me.computer:
            self._close(step, REMOVED, THIS_COMPUTER)
            return True
        standing = self.cluster.standing(self.other, keys.fingerprint(self.other_key))
        if standing is not Standing.MEMBER:
            reason = REMOVED if standing is Standing.REMOVED else NOT_IN_CLUSTER
            self._refuse(step, reason, self.other, self.other_key)
            return True
        return False

    def hold(self, records: cluster_.Records) -> Step:
        """The copy's records as they stand now (grown through another connection, or made here):
        the session checks keys against them from now on; once ready, it says `records` again and
        sends the other what it lacks of them, as far as the other said what it holds, and ends
        when they take either side out."""
        step = Step()
        if self.closed:
            return step
        self.records = records
        self.cluster = records.to_session()
        if self.ready and records.fingerprints != self._said_have and not self._still_in(step):
            self._say_have(step)
            self._send_lacking(step, self.theirs)  # what it grew by, to the other, which said
        return step

    def _begin_pairing(self, step: Step, computer: str | None) -> None:
        assert self._pairing is not None and self.other_key is not None
        self._step = _PAIRING
        self.other = computer
        step.events.append(PairingBegun(self.other_key, computer))
        calling = self.role is Role.CALLER
        begun = self._pairing.begin(calling, self.me.key, self.other_key, computer)
        self._from_pairing(step, begun)

    def _from_pairing(self, step: Step, messages: list[Message]) -> None:
        """The pairing's messages sent; once its request is over, the connection closes with it."""
        assert self._pairing is not None
        for message in messages:
            self._send(step, message)
        if self._pairing.ended is not None:
            self._close(step, self._pairing.ended, records=self._pairing.farewell)

    def _clock_reply(self, step: Step, reply: wire.ClockReply) -> None:
        now = self.clock.monotonic()
        self.offset_ms = clock_offset(reply.time, now - self._asks.popleft(), self._utc())
        self._compared = now
        step.events.append(ClockCompared(self.offset_ms, clock_off(self.offset_ms)))

    def _ask_clock(self, step: Step) -> None:
        self._asks.append(self.clock.monotonic())
        self._send(step, wire.Clock().to_wire())

    # ----- what goes out

    def _send(self, step: Step, message: Message | Data) -> None:
        step.send.append(message)
        self._said = self.clock.monotonic()

    def _refuse(
        self,
        step: Step,
        reason: str,
        computer: str | None,
        key: bytes | None,
        taken: tuple[Any, ...] = (),
        shown: cluster_.Records | None = None,
    ) -> None:
        """A proof, or the other's key, refused: the other is told only NOT_ACCEPTED, unless its
        key is one Explain was pressed for (A8.6). A key the records put out (removed, or its
        introductions void) is handed the records that do (`removal_proof`), and removals taken
        from its proof go back with them; this side's Closed keeps the precise reason, the id
        claimed, the key's fingerprint and the records its bye carried. `shown`, the records the
        proof is drawn from: this side's, with those the caller's proof carried that check."""
        fingerprint = None if key is None else keys.fingerprint(key)
        explained = fingerprint is not None and any(
            keys.same_fingerprint(fingerprint, f) for f in self._explain
        )
        proof: dict[str, Any] = {}
        shown = shown or self.records
        if reason in (REMOVED, NOT_IN_CLUSTER) and fingerprint and shown is not None:
            proof = {r.fingerprint: r for r in shown.removal_proof(fingerprint)}
            if computer is not None:  # the id it proved a key for: its keys' removals
                for r in shown.removals_of_id(computer):
                    proof.setdefault(r.fingerprint, r)
        if reason in (REMOVED, NOT_IN_CLUSTER) and fingerprint:
            for a in self.aside:  # the removals this copy signed in a cluster it left
                for r in a.proof(fingerprint, computer):
                    proof.setdefault(r.fingerprint, r)
        for record in taken:
            proof.setdefault(record.fingerprint, record)
        reason_said = f"{NOT_ACCEPTED}: {reason}" if explained else NOT_ACCEPTED
        bye = _fitted(wire.Bye(reason_said, tuple(r.to_json() for r in proof.values())))
        self._send(step, bye.to_wire())
        self._tell_pairing(reason, False)
        handed = tuple(proof)[: len(bye.records)]
        closed = Closed(reason, False, "", computer, self._heard, fingerprint, handed)
        if self.why == SYNC and reason == REMOVED and handed:
            # its bye said, the connection kept a while for the other's, which says what it holds
            self._step, self._refused = _ANSWER, closed
            self._answer_by = self.clock.monotonic() + ANSWER_FOR
            return
        self._step = _CLOSED
        step.events.append(closed)

    def _held_of(self, records: tuple[Message, ...]) -> frozenset[str]:
        """Of the removals the refusal handed, those the removed key's bye says it holds (by
        fingerprint; in whichever cluster they are, this one or one this copy left)."""
        from musikata_core.sync import cluster as clusters  # it imports this module

        assert self._refused is not None
        said = set()
        for record in records:
            try:
                said.add(clusters.parse(record).fingerprint)
            except clusters.RecordError:
                continue
        return frozenset(said) & frozenset(self._refused.handed)

    def _answered(self, step: Step) -> None:
        """The refusal waiting for the removed key's bye said, whatever came (`_ANSWER`)."""
        assert self._refused is not None
        self._step = _CLOSED
        step.events.append(self._refused)

    def _aside_removed(self, fingerprint: str) -> bool:
        """Whether a removal this copy signed in a cluster it left removes this key."""
        return any(a.removes(fingerprint) for a in self.aside)

    def _close(
        self,
        step: Step,
        reason: str,
        detail: str = "",
        *,
        by_other: bool = False,
        say: bool = True,
        computer: str | None = None,
        records: tuple[Message, ...] = (),
    ) -> None:
        """Closing: a bye said (with `records`, its pairing's farewell, when this side ends it), or
        the other's read (with the records it carried, which its pairing is told of)."""
        if say:
            said = wire.Bye(f"{reason}: {detail}" if detail else reason, records)
            self._send(step, _fitted(said).to_wire())
        self._tell_pairing(reason, by_other, () if say else records)
        self._step = _CLOSED
        who = computer if computer is not None else self.other
        step.events.append(Closed(reason, by_other, detail, who, self._heard))

    def _tell_pairing(self, reason: str, by_other: bool, records: tuple[Message, ...] = ()) -> None:
        """A `pair` connection closing tells its pairing why, whatever closed it."""
        if self._pairing is not None and self.why == PAIR:
            self._pairing.closed(reason, by_other, records)

    def _utc(self) -> int:
        return round(self.clock.now().timestamp() * 1000)


_ROOM = wire.ROOM  # what a message's records may take, its other fields aside
HAVE_CHUNK = 12_000  # fingerprints in one `records` (67 bytes each in JSON: about 800 KB)


def _size(record: Message) -> int:
    return len(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()) + 1


def _fitted[M: (wire.Proof, wire.Bye)](message: M) -> M:
    """A proof or a bye whose records would take it past a message's 1 MiB keeps those that fit,
    the first first (the founding and the introductions come before what they sign)."""
    kept, used = [], 0
    for r in message.records:
        used += _size(r)
        if used > _ROOM:
            break
        kept.append(r)
    return message if len(kept) == len(message.records) else replace(message, records=tuple(kept))


def chunks(records: Iterable[Any]) -> list[tuple[Message, ...]]:
    """Records to send, as `records` messages of at most 1 MiB each, in their order; one that
    could never fit (a removal listing tens of thousands of introductions) is passed by."""
    out: list[tuple[Message, ...]] = []
    chunk: list[Message] = []
    used = 0
    for r in records:
        obj = r.to_json()
        size = _size(obj)
        if size > _ROOM:
            continue
        if used + size > _ROOM:
            out.append(tuple(chunk))
            chunk, used = [], 0
        chunk.append(obj)
        used += size
    if chunk:
        out.append(tuple(chunk))
    return out
