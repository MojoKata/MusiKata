"""Pairing (A8.8, R20.10, R20.11): commit then reveal, the three words, each side's steps, the
outcome table and the requests' rules, as plain functions and state machines with no socket or
thread; the clock and the random bytes are passed in. The session (`session`) hands a `pair`
connection to a `Pairing` once the caller's key is proved, and the app binds its panel and its
request to the Pairing's state.

    p = Pairing(me, clock, facts=lambda: mine, records=lambda: held, requests=requests)
    session = Session(Role.CALLER, me, ..., why=PAIR, other_key=key, pairing=p)
    p.words                      # ("maple", "drift", "onion") once both numbers are revealed
    p.pair(); session.tick()     # Pair pressed: `confirm` goes at the session's next tick
    p.stage, p.outcome, p.ending, p.records    # what the panel shows; the records to keep

**The steps,** each side's, as A8.8 numbers them:

1. Each sends `commit`: its display name, all the other learns of it before the words are confirmed
   (R20.10), and SHA-256 of `musikata-pair-commit-1`, its 32 random bytes, its own public key and
   the other's. It reveals nothing until it holds the other's commit.
2. Each then sends `reveal`, its number, and checks the other's against its commit (in constant
   time): a mismatch ends the pairing, "the words didn't match". A reveal before the commit, a
   second commit or reveal, and a reveal from another attempt (whose commit was of another number)
   are each refused.
3. The **words**: SHA-256 of `musikata-pair-words-1`, the caller's key, the listener's, the caller's
   number and the listener's; its first 8 bytes as a number, modulo 1,296³, written in base 1,296,
   each digit a word of EFF's short word list #1 (`eff_short_wordlist_1.txt`, beside this module).
   The keys are those proved (the listener's from TLS, the caller's from its proof), never a field
   of a message. **Pair** sends `confirm`; Cancel ends it.
4. Once both confirms crossed, each sends its **facts** (`Facts`): its computer id, library id,
   cluster, whether its folder is empty, the library's size, its disk's size and free space.
5. Both work out the **outcome** from the two (`outcome`, a plain function of them, the same on
   both sides) before anything is written; one that ends the pairing ends it on both.
6. **Joining:** the introducer signs the founding first when it founds, then the newcomer's
   introduction (for a member's id with a new key, `Records.rekeyed`: replacing its old key and
   removing it; none when the newcomer is already in, so pairing again adds nothing), keeps them
   (`records`: the edge writes them before it sends what that step gave), and sends `records`, every
   record it holds. The newcomer checks them: its own key in, under its own id, beside the
   introducer's, in a cluster of the library the outcome kept. It is then **paired**: it keeps them,
   signs its `name`, and sends it in `joined`, and the introducer is paired on `joined`. Until the
   newcomer holds its introduction nothing has changed on it.

The minute: from the pairing's start until both confirms cross, then again until it is paired; at
its end the request closes ("didn't answer"). Anything out of step or malformed ends the pairing.

**Requests** (`Requests`) are this computer's rules for the `pair` calls it answers: one at a time,
"busy" while this one's panel is on a pick or another request is open, Cancel ignoring that key for
30 minutes (in memory), a request closing after a minute, Find computers here replacing one from
elsewhere, and two computers pairing each other at once keeping the pairing whose caller has the
lower computer id (`session.kept`, ids compared exactly as written). **Find computers** lists
each key that answered once (`listed`), and **Pair again** calls the refused key where it was heard,
else the refusing host on this computer's port (`pair_again`).

The texts the panel (S09, S10) and the request (X09) show are plain functions below."""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from enum import Enum
from importlib import resources

from musikata_core.clock import Clock
from musikata_core.sync import cluster, keys, peers, room, session, wire
from musikata_core.sync.session import Me
from musikata_core.sync.wire import Message

COMMIT_CONTEXT = b"musikata-pair-commit-1"
WORDS_CONTEXT = b"musikata-pair-words-1"
NUMBER_BYTES = 32
WORD_LIST = "eff_short_wordlist_1.txt"
LIST_SIZE = 1296  # EFF's short word list #1: 6^4 words, one per roll of four dice
WORD_COUNT = 3
MINUTE = 60.0  # seconds a pairing waits on each half of it
QUESTION = 5 * 60.0  # and on the caller's Combine or Cancel, a question to read (R20.22)
IGNORE_FOR = 30 * 60.0  # seconds Cancel ignores the sender's key and its address
# after a request that ended before its words were confirmed, and not by the person here, every
# caller not a member is told "busy" for 10 seconds, doubling with each such end, up to 10 minutes
BACK_OFF_FIRST = 10.0
BACK_OFF_MOST = 600.0
# what a newcomer takes from its introducer in one pairing, at most: a cluster's records are tens
# or hundreds (a founding, an introduction and a name per computer, its removals)
MOST_RECORDS = 10_000
MOST_RECORD_BYTES = 8 << 20

# why a pairing ended: the reason its connection closes with, the same on both sides
PAIRED = "paired"
WORDS = "words didn't match"
CANCELED = "cancelled"  # sent as it always was, British: an older version knows no other
UNANSWERED = "unanswered"
BUSY = "busy"
CROSSED = "crossed"
ANOTHER_CLUSTER = "another cluster"
NO_ROOM = "no room"
UNKNOWN_SIZE = wire.MAX_FILE  # a library whose size can't be read: no disk has room for it
BAD_RECORDS = "bad records"
REMOVED = session.REMOVED  # the newcomer's key is one the introducer's records removed
THIS_COMPUTER = session.THIS_COMPUTER  # both sides said one computer id
NOT_PAIRED = "not paired"  # one cluster said, but a side's records don't hold the other in
NEW_KEY = session.NEW_KEY  # the newcomer's id held here with another key, and no one was asked
NOT_KEPT = "not kept"  # what this side was to keep couldn't be written: nothing of it said
# the folder to fill would be a second copy of a library another folder here holds (A2.9, R20.11)
HELD_HERE = "held here"


class Kind(Enum):
    """The outcome table's rows (A8.8), by what they do."""

    ALREADY = "paired already"  # both in one cluster: nothing written
    JOIN = "join"  # the introducer brings the newcomer in (founding first when it founds)
    REKEY = "re-key"  # the same, the newcomer's id kept with its new key: paired again in place
    NOT_PAIRED = NOT_PAIRED  # one cluster said, not held in: the records passed, then it ends
    ANOTHER_CLUSTER = ANOTHER_CLUSTER
    NO_ROOM = NO_ROOM
    THIS_COMPUTER = THIS_COMPUTER

    @property
    def ends(self) -> bool:
        return self not in (Kind.ALREADY, Kind.JOIN, Kind.REKEY)


class Stage(Enum):
    """Where a pairing is, as its panel or request shows it."""

    COMMITTING = "committing"  # begun: names and commits, then the numbers
    WORDS = "words"  # the words shown; neither Pair yet, or only the other's
    WAITING = "waiting"  # Pair pressed here: "Waiting for Desktop to press Pair"
    EXCHANGING = "exchanging"  # both confirmed: the facts, the outcome, the records
    ASKING = "asking"  # the caller's: the two libraries made one? (Combine, Cancel, R20.22)
    PAIRED = "paired"
    ENDED = "ended"


@dataclass(frozen=True)
class Facts:
    """What a side says of its copy once both pressed Pair (A8.8): its computer id; its library id;
    the cluster it is paired in (its key a member, with another: None when it isn't); the cluster
    whose records it holds and is out of (its key removed or replaced: None when none); whether its
    folder is empty (no file the scan wouldn't skip, R2.3.1); the library's size; its disk's size
    and free space, in bytes; whether its records hold the other's proved key in (`holds`: the
    pairing says it, not the app); and whether no other member is in its cluster (`alone`). A
    copy's cluster is the one whose records hold its own key in, alone in it or not: a copy left
    alone keeps it, and the removals it owes (A8.9). And how many songs the library holds
    (`songs`, what combining two says)."""

    computer: str
    library: str
    cluster: str | None
    empty: bool
    size: int
    disk: int
    free: int
    former: str | None = None
    holds: bool = False
    alone: bool = False
    songs: int = 0

    def to_wire(self) -> Message:
        return wire.Facts(
            self.computer, self.library, self.cluster, self.former,
            self.empty, self.size, self.disk, self.free, self.holds, self.alone, self.songs,
        ).to_wire()  # fmt: skip

    @classmethod
    def from_wire(cls, f: wire.Facts) -> Facts:
        return cls(
            f.computer, f.library, f.cluster, f.empty, f.size, f.disk, f.free, f.former, f.holds,
            f.alone, f.songs,
        )  # fmt: skip


@dataclass(frozen=True)
class Outcome:
    """What the two facts come to (A8.8's table): the row, which side introduces (True: the
    caller; None when nothing is written), whether it founds the cluster first, whether the
    newcomer's folder fills (empty: it takes the library id, the room checked), the library kept,
    and the room: the size the newcomer needs and its free space (for an empty newcomer)."""

    kind: Kind
    caller_introduces: bool | None = None
    founds: bool = False
    fills: bool = False
    library: str = ""
    needed: int = 0
    free: int = 0
    combines: bool = False  # the newcomer's folder holds another library: the two made one

    @property
    def takes(self) -> bool:
        """Whether the newcomer's folder takes the library id: an empty one, or one combining."""
        return self.fills or self.combines


def outcome(caller: Facts, listener: Facts) -> Outcome:
    """A8.8's table, a plain function of the caller's facts and the listener's, so both sides work
    out the same: a copy in a cluster, even alone in it, keeps its library and introduces the
    other (a copy alone in its cluster joining one with others in, both alone the caller's); one
    cluster is
    paired already when each side's records hold the other in, else it ends once the records that
    put a side out are passed; two clusters end it; neither in one, the copy holding a library
    founds (the caller when both hold one, or when both are empty) and the other joins; a folder
    holding another library combines the two, the caller asked first (R20.22); an empty newcomer
    without room ends it."""
    if caller.computer == listener.computer:
        return Outcome(Kind.THIS_COMPUTER)
    both = caller.cluster is not None and listener.cluster is not None
    if both and caller.cluster == listener.cluster:
        held = caller.holds and listener.holds  # paired already only as both sides' records say
        return Outcome(Kind.ALREADY if held else Kind.NOT_PAIRED)
    if both and not (caller.alone or listener.alone):
        return Outcome(Kind.ANOTHER_CLUSTER)
    founds = caller.cluster is None and listener.cluster is None
    if both:  # a copy alone in its cluster joins the other's (the caller's, both alone)
        calling = listener.alone
    elif not founds:
        calling = caller.cluster is not None
    elif caller.empty != listener.empty:
        calling = listener.empty  # the one holding a library founds
    else:
        calling = True  # both empty, or both holding a library: the caller's kept
    introducer, newcomer = (caller, listener) if calling else (listener, caller)
    if newcomer.empty and not room.fits(introducer.size, newcomer.disk, newcomer.free):
        return Outcome(Kind.NO_ROOM, calling, needed=introducer.size, free=newcomer.free)
    again = not founds and newcomer.former is not None and newcomer.former == introducer.cluster
    return Outcome(
        Kind.REKEY if again else Kind.JOIN,
        calling,
        founds,
        newcomer.empty,
        introducer.library,
        introducer.size if newcomer.empty else 0,
        newcomer.free if newcomer.empty else 0,
        combines=not newcomer.empty and newcomer.library != introducer.library,
    )


# ---------- commit, reveal and the words


@functools.cache
def word_list() -> tuple[str, ...]:
    """EFF's short word list #1 (CC BY 3.0 US), as the EFF publishes it: a line per word, its dice
    roll, a tab, the word. Read once, when first wanted."""
    text = resources.files(__package__).joinpath(WORD_LIST).read_text("utf-8")
    words = tuple(line.split("\t")[-1].strip() for line in text.splitlines() if line.strip())
    if len(words) != LIST_SIZE or len(set(words)) != LIST_SIZE:  # pragma: no cover - a broken build
        raise RuntimeError(f"{WORD_LIST}: not {LIST_SIZE} distinct words")
    return words


def commitment(number: bytes, own: bytes, other: bytes) -> bytes:
    """A side's commit: SHA-256 of the context, its number, its own public key and the other's."""
    return hashlib.sha256(COMMIT_CONTEXT + number + own + other).digest()


def words_of(n: int) -> tuple[str, str, str]:
    """The three words a number from 0 to 1,296³ - 1 is written as: its digits in base 1,296, the
    most significant first, each a word of the list."""
    if not 0 <= n < LIST_SIZE**WORD_COUNT:
        raise ValueError(f"a number from 0 to {LIST_SIZE**WORD_COUNT - 1}: {n}")
    listed = word_list()
    return listed[n // LIST_SIZE**2], listed[n // LIST_SIZE % LIST_SIZE], listed[n % LIST_SIZE]


def words(
    caller: bytes, listener: bytes, caller_number: bytes, listener_number: bytes
) -> tuple[str, str, str]:
    """The three words both sides show: SHA-256 of the context, the caller's public key, the
    listener's, the caller's number and the listener's; its first 8 bytes as a number modulo
    1,296³, written by `words_of`."""
    digest = hashlib.sha256(
        WORDS_CONTEXT + caller + listener + caller_number + listener_number
    ).digest()
    return words_of(int.from_bytes(digest[:8], "big") % LIST_SIZE**WORD_COUNT)


# the reasons of the pairing's own a bye may give, beside the session's (lost, malformed, …)
_SAID = frozenset(
    {PAIRED, WORDS, CANCELED, UNANSWERED, BUSY, CROSSED, ANOTHER_CLUSTER,
     NO_ROOM, BAD_RECORDS, REMOVED, THIS_COMPUTER, NOT_PAIRED, NEW_KEY}
)  # fmt: skip


# ---------- one pairing, either side


def out_proof(records: cluster.Records, fingerprint: str) -> tuple[cluster.Record, ...]:
    """The records that show a key is out (A8.9): for a removed key, its removals with what makes
    their removers known (`removal_proof`); for a key an introduction replaced, that introduction
    after the records that vouch for its newcomer."""
    fp = fingerprint.lower()
    proof = records.removal_proof(fp)
    if proof:
        return proof
    replacing = sorted(
        (r for r in records if isinstance(r, cluster.Introduction) and r.replaces == fp),
        key=lambda r: (r.time, r.fingerprint),
    )
    out: dict[str, cluster.Record] = {}
    for intro in replacing:
        for r in (*records.vouching(intro.newcomer), intro):
            out.setdefault(r.fingerprint, r)
    return tuple(out.values())


@dataclass(frozen=True)
class Ending:
    """Why a pairing ended, as its panel or request says it: the reason, whether the other said so,
    and what the texts need: whether this side called, whether this folder was the one to fill
    (the room's line), the sizes, and whether the other had pressed Pair (the minute's)."""

    reason: str
    by_other: bool = False
    calling: bool = True
    filled_here: bool = False
    needed: int = 0
    free: int = 0
    pressed: bool = False
    they_pressed: bool = False
    detail: str = ""
    held_there: bool = True  # the other's records hold this computer in (its facts said so)
    held_here: bool = True  # this computer's records hold the other in
    kept: bool = False  # this side (the introducer) kept the other's introduction
    asked: bool = False  # while the caller was asked to combine the two libraries (R20.22)


class Pairing:
    """One pairing, the caller's or the listener's (the session says which at `begin`), as the
    session's `Pairing` interface wants it. `facts` and `records` are asked when wanted: this
    copy's facts once both confirmed, and its cluster's records (None when it holds none). A
    listener's is given the computer's `requests`, which may answer the call "busy" or "crossed",
    and the address it called from; `again`, the computer the user pressed Pair again for (a
    caller's); `random` gives the 32 random bytes (os.urandom)."""

    types = frozenset(wire.PAIRING_KINDS)

    def __init__(
        self,
        me: Me,
        clock: Clock,
        facts: Callable[[], Facts],
        records: Callable[[], cluster.Records | None] = lambda: None,
        *,
        requests: Requests | None = None,
        address: str = "",
        again: str | None = None,
        random: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.me, self.clock = me, clock
        # the id of the computer the user agreed to pair again with a new key (R20.12): Pair again
        # on its line (the caller's), or the request that asked "It has a new key" (the listener's)
        self.again = again
        self.asked_name = ""  # the member a re-key replaces, named as this copy's records hold it
        self._facts, self._records, self._random = facts, records, random
        self.requests, self.address = requests, address
        self.stage = Stage.COMMITTING
        self.calling = True
        self.other_key = b""
        self.other_computer: str | None = None  # the caller's, from its proof (the listener's)
        self.other_name = ""  # from its commit
        self.words: tuple[str, str, str] | None = None
        self.pressed = False  # Pair pressed here
        self.they_pressed = False  # the other's confirm came
        self.mine: Facts | None = None
        self.theirs: Facts | None = None
        self.outcome: Outcome | None = None
        self.records: cluster.Records | None = (
            None  # what to keep: the introducer's, then the newcomer's
        )
        self.ending: Ending | None = None
        # records the other's bye handed this side that it keeps: the removal of its own key, or
        # the introduction that replaced it, added to its own records of that cluster (A8.9)
        self.learned: cluster.Records | None = None
        # the cluster this copy leaves (alone in it, it joins another; out of it, it founds anew),
        # kept aside only to hand out the removals it signed there (`cluster.keep_aside`, A8.9)
        self.aside: cluster.Aside | None = None
        self.farewell: tuple[Message, ...] = ()  # what this side's bye hands the other
        self.shown = False  # a request this computer's Requests let through
        self.instead = False  # kept in the place of this computer's own call to it (crossing)
        self._own: keys.Key | None = None
        self._number = b""
        self._their_commit: bytes | None = None
        self._their_number: bytes | None = None
        # the newcomer's: the records taken so far (once their founding came), those not yet
        # checkable (before the founding, or signed by a key not yet brought), and how many and
        # how many bytes came, which MOST_RECORDS and MOST_RECORD_BYTES bound
        self._held: cluster.Records | None = None
        self._pending: list[object] = []
        self._came = self._came_bytes = 0
        self._since: float | None = None  # when the current minute started
        self._out: list[Message] = []
        self._combined = False  # Combine pressed on the caller

    # ----- the session's interface

    @property
    def ended(self) -> str | None:
        if self.stage is Stage.PAIRED:
            return PAIRED
        return None if self.ending is None else self.ending.reason

    @property
    def deadline(self) -> float | None:
        if self._since is None or self.stage in (Stage.PAIRED, Stage.ENDED):
            return None
        return self._since + (QUESTION if self._asks and not self._combined else MINUTE)

    @property
    def songs(self) -> tuple[int, int]:
        """How many songs this library holds and the other, as the facts said (0 before)."""
        return (0 if self.mine is None else self.mine.songs,
                0 if self.theirs is None else self.theirs.songs)  # fmt: skip

    @property
    def waits_to_combine(self) -> bool:
        """Whether the other side is asked, this one waiting (its request says so)."""
        return self._asks and not self._combined and not self.calling and self.ended is None

    @property
    def _asks(self) -> bool:
        """Whether the two libraries are made one, which the caller is asked first."""
        return self.outcome is not None and self.outcome.combines

    def begin(
        self, calling: bool, own: keys.Key, other: bytes, computer: str | None
    ) -> list[Message]:
        if self._own is not None:
            raise ValueError("a pairing is begun once, on one connection")
        self.calling, self._own, self.other_key = calling, own, bytes(other)
        self.other_computer = computer
        self._since = self.clock.monotonic()
        held = self._records()
        view = None if held is None else held.work_out()
        if not calling and self.requests is not None:
            member = view is not None and view.is_in(keys.fingerprint(other))
            fp = keys.fingerprint(other)
            answer = self.requests.ask(fp, computer or "", self.address, member)
            if answer in (BUSY, CROSSED):
                self._end(answer)
                return []
            self.shown, self.instead = True, answer == INSTEAD
        asked = not calling and not self.instead  # a request shown; a call kept in the panel's
        # place keeps the `again` it was built with (none, or Pair again's pick)
        if asked and computer and new_key(view, computer, keys.fingerprint(other)):
            self.again = computer  # the request asks "Pair 'Laptop' again …? It has a new key."
        self.asked_name = ""
        if self.again is not None and view is not None:
            held_as = view.member(self.again)
            self.asked_name = "" if held_as is None else held_as.name
        self._number = self._random(NUMBER_BYTES)
        if len(self._number) != NUMBER_BYTES:
            raise ValueError(f"a pairing's number is {NUMBER_BYTES} random bytes")
        made = commitment(self._number, own.public, self.other_key)
        return [wire.Commit(self.me.name, made).to_wire()]

    def receive(self, message: Message) -> list[Message]:
        if self.stage in (Stage.PAIRED, Stage.ENDED) or self._own is None:
            return []
        try:
            kind = wire.parse_pairing(message)
        except wire.MessageError as e:
            self._end(session.MALFORMED, detail=str(e))
            return []
        out, self._out = self._out, []  # what Pair queued goes first, in its order
        if isinstance(kind, wire.Commit):
            handled = self._commit(kind, out)
        elif isinstance(kind, wire.Reveal):
            handled = self._reveal(kind)
        elif isinstance(kind, wire.Confirm):
            handled = self._confirm(out)
        elif isinstance(kind, wire.Facts):
            handled = self._their_facts(kind, out)
        elif isinstance(kind, wire.Combine):
            handled = self._combine(out)
        elif isinstance(kind, wire.Records):
            handled = self._records_in(kind, out)
        else:
            handled = self._joined(kind)
        if not handled:
            self._end(session.OUT_OF_STEP, detail=kind.type)
        return out

    def tick(self) -> list[Message]:
        out, self._out = self._out, []
        deadline = self.deadline
        if deadline is not None and self.clock.monotonic() >= deadline:
            if self.stage is not Stage.EXCHANGING or (self._asks and not self._combined):
                self._end(UNANSWERED)
            else:  # the facts or the records never came, or never let this side in
                self._end(BAD_RECORDS if self._came else session.TIMED_OUT, detail="minute")
        return out

    def closed(self, reason: str, by_other: bool, records: tuple[Message, ...] = ()) -> None:
        """The connection closed (the session tells it): the pairing ends with that reason, unless
        it ended or was paired already. Records the other's bye carried that put this computer's
        key out of a cluster it holds records of are kept (`learned`): a removal is taken whoever
        carries it (A8.9)."""
        if self.stage in (Stage.PAIRED, Stage.ENDED):
            return
        detail = ""
        if by_other and reason in _SAID and reason not in self._sayable():
            reason, detail = session.OUT_OF_STEP, f"bye: {reason}"  # not the other's to say now
        if by_other and records and reason == REMOVED:
            self._learn(records)
        self._end(reason, by_other, detail)

    def _sayable(self) -> frozenset[str]:
        """The reasons of the pairing's own the other may give in its bye at this step: until both
        confirmed, the words not matching, Cancel, the minute, a crossing dropped, and to the
        caller "busy" (a request ignored, or replaced by Find computers there); after, Cancel, the
        introducer's refusals (to the newcomer) and the newcomer's of the records (to the
        introducer). Never an outcome's (each side works it out itself) nor "paired"."""
        if self.stage in (Stage.EXCHANGING, Stage.ASKING):
            said = {CANCELED}
            if self._asks and not self._combined:
                said.add(UNANSWERED)
            if self.outcome is not None and self.outcome.caller_introduces is not None:
                said |= {BAD_RECORDS} if self.introducing else {REMOVED, NEW_KEY}
            return frozenset(said)
        said = {WORDS, CANCELED, UNANSWERED, CROSSED}
        if self.calling:
            said.add(BUSY)
        return frozenset(said)

    def _learn(self, items: tuple[Message, ...]) -> None:
        own, mine = self._records(), self._own
        if own is None or mine is None:
            return
        added = own.add(items)
        view, fp = added.records.work_out(), keys.fingerprint(mine.public)
        if added.kept and (fp in view.removed or fp in view.replaced):
            self.learned = added.records

    # ----- what the user does

    def pair(self) -> None:
        """Pair pressed, the words compared: `confirm` goes at the session's next tick."""
        if self.stage is not Stage.WORDS or self.pressed:
            return
        self.pressed = True
        if self.requests is not None:
            self.requests.reset()  # the person here pressed Pair
        self._out.append(wire.Confirm().to_wire())
        if self.they_pressed:
            self._both_pressed(self._out)
        else:
            self.stage = Stage.WAITING

    def combine(self) -> None:
        """Combine pressed (R20.22): `combine` goes at the session's next tick, with this side's
        records when it introduces, and the joining goes on."""
        if self.stage is not Stage.ASKING or self.outcome is None:
            return
        self._out.append(wire.Combine().to_wire())
        self._go_on(self._out)

    def _go_on(self, out: list[Message]) -> None:
        assert self.outcome is not None
        self._combined, self.stage = True, Stage.EXCHANGING
        self._since = self.clock.monotonic()
        if self.introducing:
            self._introduce(self.outcome, out)

    def _combine(self, out: list[Message]) -> bool:
        if self.calling or not self._asks or self._combined:
            return False
        if self.stage is not Stage.EXCHANGING:
            return False
        self._go_on(out)
        return True

    def cancel(self) -> None:
        """Cancel pressed on the panel or the request; a request's ignores the caller's key for
        30 minutes (Requests)."""
        if self.stage in (Stage.PAIRED, Stage.ENDED):
            return
        if self.shown and not self.instead and self.requests is not None:
            # a request's Cancel ignores its caller; the panel's, on a crossing kept in its
            # place, is this computer's own pairing with the computer its user picked
            self.requests.cancel(keys.fingerprint(self.other_key), self.address)
        self._end(CANCELED)

    def unkept(self, detail: str = "", reason: str = NOT_KEPT) -> None:
        """What this side was to keep (the introducer's records before it sends them, the
        newcomer's before its `joined`) couldn't be written: the pairing ends here, whatever stage
        it reached, and the edge says none of what that step gave ("Couldn't pair with Desktop.
        Nothing changed."); or, HELD_HERE, the folder to fill would be a second copy of a library
        another folder on this computer holds, which is said so."""
        if self.stage is not Stage.ENDED:
            self.records = self.aside = None  # nothing of it kept: "Nothing changed."
            self._end(reason, detail=detail)

    def drop(self, reason: str) -> None:
        """Ended from outside, never shown here: CROSSED (the other pairing of two crossing kept),
        BUSY (a request from elsewhere replaced by Find computers here)."""
        if self.stage not in (Stage.PAIRED, Stage.ENDED):
            self._end(reason)

    # ----- the steps

    def _commit(self, commit: wire.Commit, out: list[Message]) -> bool:
        if self._their_commit is not None:
            return False
        assert self._own is not None
        name = cluster.cut_name(commit.name)  # as an introduction would carry it
        if not name.strip():
            self._end(session.MALFORMED, detail="commit: a name blank once cut")
            return True
        self._their_commit, self.other_name = commit.commit, name
        out.append(wire.Reveal(self._number).to_wire())
        return True

    def _reveal(self, reveal: wire.Reveal) -> bool:
        if self._their_commit is None or self._their_number is not None:
            return False
        assert self._own is not None
        expected = commitment(reveal.number, self.other_key, self._own.public)
        if not hmac.compare_digest(expected, self._their_commit):
            self._end(WORDS)
            return True
        self._their_number = reveal.number
        mine, theirs = self._own.public, self.other_key
        if self.calling:
            self.words = words(mine, theirs, self._number, reveal.number)
        else:
            self.words = words(theirs, mine, reveal.number, self._number)
        self.stage = Stage.WORDS
        return True

    def _confirm(self, out: list[Message]) -> bool:
        if self.words is None or self.they_pressed:
            return False
        self.they_pressed = True
        if self.pressed:
            self._both_pressed(out)
        return True

    def _both_pressed(self, out: list[Message]) -> None:
        """Both confirms crossed: this side's facts go, and a new minute starts for the rest."""
        self.stage = Stage.EXCHANGING
        self._since = self.clock.monotonic()
        self.mine = replace(self._facts(), holds=self._holds_other())
        out.append(self.mine.to_wire())
        if self.theirs is not None:  # pragma: no cover - the other's facts follow its confirm
            self._decide(out)

    def _holds_other(self) -> bool:
        """Whether this copy's records hold the other's proved key in."""
        held = self._records()
        return held is not None and held.work_out().is_in(keys.fingerprint(self.other_key))

    def _their_facts(self, facts: wire.Facts, out: list[Message]) -> bool:
        if self.stage is not Stage.EXCHANGING or self.theirs is not None:
            return False
        theirs = Facts.from_wire(facts)
        if self.other_computer is not None and theirs.computer != self.other_computer:
            self._end(session.MALFORMED, detail="facts: another computer than its proof's")
            return True
        self.theirs = theirs
        self._decide(out)
        return True

    def _decide(self, out: list[Message]) -> None:
        assert self.mine is not None and self.theirs is not None
        caller, listener = (self.mine, self.theirs) if self.calling else (self.theirs, self.mine)
        self.outcome = result = outcome(caller, listener)
        if result.kind is Kind.NOT_PAIRED:  # each side hands what puts the other out, then ends
            held = self._records()
            proof = () if held is None else out_proof(held, keys.fingerprint(self.other_key))
            fitted = session.chunks(proof)[:1] or [()]
            out.append(wire.Records(records=fitted[0]).to_wire())
        elif result.kind.ends:
            self._end(result.kind.value)
        elif result.kind is Kind.ALREADY:
            self._paired()
        elif result.combines:  # nothing written until the caller says so
            self._since = self.clock.monotonic()
            if self.calling:
                self.stage = Stage.ASKING
        elif result.caller_introduces == self.calling:
            self._introduce(result, out)

    @property
    def introducing(self) -> bool:
        o = self.outcome
        return (
            o is not None
            and o.caller_introduces is not None
            and (o.caller_introduces == self.calling)
        )

    def _now_ms(self) -> int:
        return round(self.clock.now().timestamp() * 1000)

    def _introduce(self, result: Outcome, out: list[Message]) -> None:
        """The introducer's step: founding first when it founds, then the newcomer's introduction
        unless the records hold it in already; every record sent. What the records refuse to sign
        (an id or a name that isn't one) ends the pairing as malformed, never raising."""
        try:
            self._sign_in(result, out)
        except ValueError as e:  # cluster.RecordError among them
            self._end(session.MALFORMED, detail=f"introduction: {e}")

    def _sign_in(self, result: Outcome, out: list[Message]) -> None:
        assert self._own is not None and self.theirs is not None and self.mine is not None
        now = self._now_ms()
        held = None if result.founds else self._records()
        old = self._records() if result.founds else None
        if old is not None:  # out of its old cluster, founding anew: the old one kept aside
            self.aside = self._set_aside(old)
        if held is None:
            founding = cluster.found(
                self._own, self.mine.library, self.me.computer, self.me.name, now
            )
            held = cluster.Records.start(founding)
        view = held.work_out()
        newcomer = keys.fingerprint(self.other_key)
        if newcomer in view.removed or newcomer in view.replaced:
            # never brought in again: its bye hands it what put it out, and it pairs again under
            # a new key (A8.4, A8.9)
            self.farewell = tuple(r.to_json() for r in out_proof(held, newcomer))
            self._end(REMOVED)
            return
        member = view.member(self.theirs.computer)
        by_key = view.member_by_key(newcomer)
        if by_key is not None and by_key.computer != self.theirs.computer:
            self._end(session.MALFORMED, detail="a member's key under another id")
            return
        if member is not None and member.fingerprint != newcomer and self.again != member.computer:
            self._end(NEW_KEY)  # a member's id under another key: only when the user was asked
            return
        computer, name = self.theirs.computer, self.other_name
        if member is None:
            intro = cluster.introduce(self._own, held.cluster, computer, self.other_key, name, now)
            held = held.add([intro]).records
        elif member.fingerprint != newcomer:  # paired again in place: the old key also removed
            held = held.add(held.rekeyed(self._own, computer, self.other_key, name, now)).records
        self.records = held
        for chunk in session.chunks(held):
            out.append(wire.Records(records=chunk).to_wire())

    def _records_in(self, message: wire.Records, out: list[Message]) -> bool:
        if self.stage is not Stage.EXCHANGING or self.outcome is None or self.introducing:
            return False
        if self._asks and not self._combined:
            return False  # nothing is taken before the caller combined
        if self.outcome.kind is Kind.NOT_PAIRED:  # the other's proof read: a removal is taken
            self._learn(message.records)
            self._end(NOT_PAIRED)
            return True
        assert self._own is not None and self.theirs is not None
        self._came += len(message.records)
        self._came_bytes += sum(len(json.dumps(r, separators=(",", ":"))) for r in message.records)
        if self._came > MOST_RECORDS or self._came_bytes > MOST_RECORD_BYTES:
            self._end(BAD_RECORDS, detail="too many records")
            return True
        items = [*self._pending, *message.records]
        if self._held is None:
            taken = cluster.take(items, self.theirs.cluster)  # None: it founded, its one founding
            if taken is None:
                self._pending = items
                return True  # its founding not yet among them: more may come
            added = taken
        else:
            added = self._held.add(items)  # only what is new is read and checked
        self._held = records = added.records
        self._pending = [r.record for r in added.refused if r.reason == cluster.UNKNOWN_SIGNER]
        view = records.work_out()
        me = view.member(self.me.computer)
        own = keys.fingerprint(self._own.public)
        if records.library != self.outcome.library:
            self._end(BAD_RECORDS, detail="another library")
            return True
        if me is None or me.fingerprint != own or not view.is_in(keys.fingerprint(self.other_key)):
            return True  # its introduction not yet among them: more may come
        old = self._records()
        if old is not None and old.cluster == records.cluster:
            records = records.merge(old)
        elif old is not None:
            self.aside = self._set_aside(old)
        name = cluster.rename(self._own, records.cluster, self.me.name, self._now_ms())
        self.records = records.add([name]).records
        self._paired()
        out.append(wire.Joined(name.to_json()).to_wire())
        return True

    def _joined(self, joined: wire.Joined) -> bool:
        if self.stage is not Stage.EXCHANGING or not self.introducing or self.records is None:
            return False
        added = self.records.add([joined.name])
        signed = [r for r in added.kept if isinstance(r, cluster.Name)]
        if signed and signed[0].signer == keys.fingerprint(self.other_key):
            self.records = added.records
        self._paired()
        return True

    def _set_aside(self, old: cluster.Records) -> cluster.Aside:
        assert self._own is not None
        own = keys.fingerprint(self._own.public)
        return cluster.Aside(old, cluster.aside_key(old, self.me.computer, own))

    def _paired(self) -> None:
        self.stage = Stage.PAIRED
        if self.requests is not None:
            self.requests.reset()  # a pairing completed
        self._release()

    def _release(self) -> None:
        if self.shown and self.requests is not None:
            self.requests.ended(keys.fingerprint(self.other_key))

    def _end(self, reason: str, by_other: bool = False, detail: str = "") -> None:
        o = self.outcome
        filled_here = (
            o is not None
            and o.caller_introduces is not None
            and (o.caller_introduces != self.calling)
        )
        self.ending = Ending(
            reason,
            by_other,
            self.calling,
            filled_here,
            0 if o is None else o.needed,
            0 if o is None else o.free,
            self.pressed,
            self.they_pressed,
            detail,
            self.theirs is None or self.theirs.holds,
            self.mine is None or self.mine.holds,
            self.introducing and self.records is not None,
            self._asks and not self._combined,
        )
        before, self.stage = self.stage, Stage.ENDED
        # a request ended before its words were confirmed, not by the person here: back off
        ours = not by_other and reason in (CANCELED, BUSY, CROSSED, NOT_KEPT)
        if self.shown and before is not Stage.EXCHANGING and not ours and self.requests:
            self.requests.aborted()
        self._release()

    # ----- what the panel shows

    @property
    def fills_here(self) -> bool:
        """Whether this folder is the one filled (the room line beside "Paired")."""
        o = self.outcome
        return (
            o is not None
            and o.fills
            and o.caller_introduces is not None
            and (o.caller_introduces != self.calling)
        )


# ---------- this computer's requests


SHOW, INSTEAD = "show", "instead"  # Requests.ask's answers, beside BUSY and CROSSED


@dataclass(frozen=True)
class Request:
    """A request open on this computer: the caller's key, its id, its address and since when."""

    fingerprint: str
    computer: str
    address: str
    since: float


class Requests:
    """This computer's rules for the `pair` calls it answers (A8.8), on its monotonic clock. The app
    tells it when its panel is on a pick (`pick`); each listening pairing asks it (`ask`) once the
    caller's key is proved, and tells it when its request ends or is canceled: the one request
    is held until its pairing ends (its own minutes close it)."""

    def __init__(self, computer: str, clock: Clock) -> None:
        self.computer, self.clock = computer, clock
        self.open: Request | None = None
        self.picked: str | None = None  # the key this computer's panel is pairing with
        self._instead = False  # a call back from the picked key kept in its place, this pick
        self._ignored: dict[str, float] = {}  # fingerprint or host: until, on the monotonic clock
        self._aborted = 0  # requests ended early since the last reset
        self._busy_until: float | None = None  # unknown callers told "busy" until then

    def pick(self, fingerprint: str | None) -> Request | None:
        """This computer's panel opened on a computer (its key as TLS showed it), or closed. A
        pick drops a request open from elsewhere, as Find computers does: it is returned for the
        app to drop (its caller told BUSY)."""
        self.picked = None if fingerprint is None else fingerprint.lower()
        self._instead = False
        if fingerprint is None:
            return None
        dropped, self.open = self.open, None
        return dropped

    def ignoring(self, fingerprint: str, address: str = "") -> bool:
        """Whether Cancel ignores this key, or this caller's address (its host, the port aside),
        now: for 30 minutes after it was pressed."""
        now = self.clock.monotonic()
        return any(
            k in self._ignored and now < self._ignored[k]
            for k in (fingerprint.lower(), host_of(address))
            if k
        )

    def aborted(self) -> None:
        """A request ended before its words were confirmed, and not by the person here (dropped,
        cut, timed out, malformed, out of step): unknown callers are told "busy" for the next
        `back_off` of the requests so ended since the last reset."""
        self._aborted += 1
        self._busy_until = self.clock.monotonic() + back_off(self._aborted)

    def reset(self) -> None:
        """A pairing completed, or the person here pressed Find computers or Pair: no back-off."""
        self._aborted, self._busy_until = 0, None

    def backing_off(self) -> bool:
        """Whether a caller not a member is told "busy" now."""
        return self._busy_until is not None and self.clock.monotonic() < self._busy_until

    def ask(self, fingerprint: str, computer: str, address: str, member: bool = False) -> str:
        """A `pair` call proved: SHOW it (the request dialog), INSTEAD (this computer was calling
        that one and its call loses the crossing: this one is kept in the panel's place, the app
        dropping its own as CROSSED; once a pick: another call back is BUSY), CROSSED (this
        computer's own call to it is kept) or BUSY (its key or address ignored after Cancel, a
        caller not a `member` while backing off, a request open until its pairing ends, its
        minutes included, the panel on another pick)."""
        fp = fingerprint.lower()
        if self.picked is not None and self.picked == fp:  # the computer the person picked here:
            # before any ignore or back-off, so picking it always gets through
            if session.kept(self.computer, computer, own_called=True):
                return CROSSED
            if self._instead:
                return BUSY
            self._instead = True
            self.open = Request(fp, computer, address, self.clock.monotonic())
            return INSTEAD
        if self.ignoring(fp, address) or (not member and self.backing_off()):
            return BUSY
        if self.picked is not None or self.open is not None:
            return BUSY
        self.open = Request(fp, computer, address, self.clock.monotonic())
        return SHOW

    def ended(self, fingerprint: str) -> None:
        """A request's pairing ended (or was paired): another may come."""
        if self.open is not None and self.open.fingerprint == fingerprint.lower():
            self.open = None

    def cancel(self, fingerprint: str, address: str = "") -> None:
        """Cancel pressed on a request: that key and the caller's address are ignored for 30
        minutes, kept in memory only."""
        fp, now = fingerprint.lower(), self.clock.monotonic()
        self._ignored = {k: t for k, t in self._ignored.items() if now < t}
        for k in (fp, host_of(address)):
            if k:
                self._ignored[k] = now + IGNORE_FOR
        self.ended(fp)

    def find(self) -> Request | None:
        """Find computers pressed here: the request open from elsewhere, which the app drops (its
        caller told BUSY), or None; the back-off reset, and every key and address Cancel ignores
        forgotten: the person here is choosing whom to pair with."""
        dropped, self.open = self.open, None
        self.reset()
        self._ignored = {}
        return dropped


def back_off(aborted: int) -> float:
    """How long unknown callers are told "busy" after the `aborted`-th request since the last
    reset ended early: 10 seconds, doubling each time, at most 10 minutes; none before any."""
    if aborted < 1:
        return 0.0
    return float(min(BACK_OFF_FIRST * 2 ** min(aborted - 1, 32), BACK_OFF_MOST))


def host_of(address: str) -> str:
    """A caller's address as Cancel ignores it: its host, without a port ("192.168.1.41:51234",
    "[fe80::1]:51234" and "fe80::1" give the host; "" stays "")."""
    if address.startswith("["):
        return address[1:].partition("]")[0].lower()
    if address.count(":") == 1:
        return address.partition(":")[0].lower()
    return address.lower()


# ---------- what Find computers lists, and Pair again


@dataclass(frozen=True)
class Answer:
    """An answer to Find computers' question (A8.6's `name`): the computer's display name, the host
    and port it answered at, the fingerprint of the key TLS showed, and whether it was an address
    added by hand (else an instance heard announcing, A8.5)."""

    name: str
    host: str
    port: int
    key: str
    added: bool = False

    @property
    def address(self) -> str:
        """As the list shows it: "192.168.1.37"; with its port for an address added, as typed
        ("10.8.0.6:22718"), and for an instance heard on another port than sync's own; an IPv6
        host in brackets before a port."""
        shown = self.added or self.port != peers.PORT
        return address_text(self.host, self.port if shown else None)


@dataclass(frozen=True)
class Row:
    """A line of Find computers' list: the name, the address and the pill ("Paired", "Added" or
    none); `answer` is what a pick pairs with."""

    name: str
    address: str
    pill: str
    answer: Answer


PAIRED_PILL, ADDED_PILL = "Paired", "Added"


def address_text(host: str, port: int | None = None) -> str:
    """A host as the list writes it, an IPv6 one in brackets when a port follows."""
    if port is None:
        return host
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def listed(answers: Iterable[Answer], paired: Iterable[str]) -> tuple[Row, ...]:
    """Find computers' list (A8.8): every answer, one line per key (the first heard, at the
    address it was heard at, before an address added that the same key answered), in the order
    they came; "Paired" for a key of this library's cluster (`paired`, its members' fingerprints),
    else "Added" for a key that answered an address added."""
    members = {f.lower() for f in paired}
    by_key: dict[str, list[Answer]] = {}
    for a in answers:
        by_key.setdefault(a.key.lower(), []).append(a)
    rows = []
    for key, group in by_key.items():
        shown = next((a for a in group if not a.added), group[0])
        added = any(a.added for a in group)
        pill = PAIRED_PILL if key in members else ADDED_PILL if added else ""
        rows.append(Row(shown.name, shown.address, pill, shown))
    return tuple(rows)


def pair_again(refused: str, heard: Iterable[Answer], host: str, port: int) -> tuple[str, int]:
    """Where Pair again calls (A8.8, R20.12) for a key refused as new: the instance heard whose
    key is the refused one, else the host the refusal came from on this computer's own port (the
    refusal's own port was the caller's outgoing one). The call pairs only with that key; when it
    isn't reached, or another key answers, the line says `unreached_text`."""
    for a in heard:
        if keys.same_fingerprint(a.key, refused):
            return a.host, a.port
    return host, port


def unreached_text(name: str) -> str:
    """Pair again when the computer couldn't be reached (R20.12)."""
    return f"Couldn't reach {name}. Press Find computers there."


# ---------- what the request says of who asks (X09)


def name_clash(name: str, view: cluster.Cluster | None, computer: str) -> bool:
    """Whether a copy of the cluster other than the caller's own id already has its display name,
    case aside: the request then asks "You already have a computer named Desktop. Is this a new
    one?" (R20.10)."""
    if view is None:
        return False
    folded = name.casefold()
    return any(m.name.casefold() == folded for m in view.members if m.computer != computer)


def new_key(view: cluster.Cluster | None, computer: str, fingerprint: str) -> bool:
    """Whether the cluster holds the caller's id with another key, the caller's key no member's:
    the request asks "Pair 'Laptop' again at 192.168.1.41? It has a new key." (R20.12), naming the
    member as the records hold it (`Pairing.asked_name`). A member's own key under another
    member's id is never asked about: the pairing ends."""
    member = None if view is None else view.member(computer)
    if member is None or view is None or view.is_in(fingerprint):
        return False
    return not keys.same_fingerprint(member.fingerprint, fingerprint)


# ---------- the texts (S09, S10, X09)


def words_text(shown: Iterable[str]) -> str:
    """The three words as both computers show them: "maple · drift · onion"."""
    return " · ".join(shown)


def check_text(name: str) -> str:
    """The panel's line under the words (S09)."""
    return f"Check that {name} shows the same three words, then press Pair on both."


def shows_text(name: str) -> str:
    """The request's line under the words (X09)."""
    return f"{name} shows the same three words"


def panel_title(name: str) -> str:
    return f"Pair with {name}"


def waiting_text(name: str) -> str:
    """Pair pressed here, the other's not yet (S09)."""
    return f"Waiting for {name} to press Pair"


ARRIVES = "The library arrives an album at a time."
UNNAMED = "that computer"  # one picked that no answer or record names any more


def paired_text(name: str, p: Pairing | None = None) -> tuple[str, str]:
    """The panel once paired (S09): "Paired with Desktop", with the room line when this folder is
    the one filled ("Paired with Desktop: 212 GB needed, 640 GB free"), and what follows."""
    o = None if p is None else p.outcome
    if p is not None and o is not None and o.combines:
        return f"Paired with {name}", comparing_text(*p.songs)
    if p is None or o is None or not p.fills_here:
        return f"Paired with {name}", ""
    return f"Paired with {name}: {room.needed_text(o.needed, o.free)}", ARRIVES


def _songs(n: int) -> str:
    return "1 song" if n == 1 else f"{n:,} songs"


def comparing_text(here: int, there: int) -> str:
    """What follows "Paired with Desktop" once the two libraries are made one (S13)."""
    return (
        f"Comparing {_songs(here)} here with {there:,} there. Songs that differ are listed in "
        "Needs attention."
    )


def combine_text(name: str, here: int, there: int) -> tuple[str, str]:
    """R20.22's question on the computer that asked (S13): its line and what follows, with how
    many songs each library holds."""
    return f"{name}'s library and this one will become one", (
        f"{_songs(here)} here, {there:,} there. Songs on one side go to the other; songs that "
        "differ are listed to settle."
    )


def combining_text(name: str) -> str:
    """The other computer's request while the one that asked is asked to combine (R20.22)."""
    return f"Waiting for {name} to combine the two libraries"


def request_title(name: str, again: bool = False) -> str:
    """The request's question (X09): "Pair with 'Desktop'?", or for a computer the cluster knows
    by another key, "Pair 'Laptop' again?"; the name quoted, as the other computer says it, and
    its address on a line of its own (`request_from`), where no name can pass for it."""
    return f"Pair '{name}' again?" if again else f"Pair with '{name}'?"


def request_from(address: str) -> str:
    """The request's address line, under its question (X09): "From 192.168.1.37"."""
    return f"From {address}"


def request_text(again: bool = False) -> str:
    """The line under the request's question (X09)."""
    return (
        "It has a new key."
        if again
        else ("It gets your whole library and can change it on every computer.")
    )


def clash_text(name: str) -> str:
    """The request's warning when a paired copy has the caller's name already (X09)."""
    return f"You already have a computer named {name}. Is this a new one?"


_NOTHING = "Nothing changed."
_UNREACHED = frozenset({session.LOST, session.BROKEN, session.TIMED_OUT})


def ended_text(e: Ending, name: str) -> tuple[str, str] | None:
    """What the panel or the request says once the pairing ended (S10): its line and what follows;
    None when it shows nothing (crossed; paired; this side never answered: its request closes).
    Once the introducer kept the other's introduction, the other is in its records, and the line
    says so rather than that nothing changed (A8.8, step 6)."""
    said = _ended_text(e, name)
    if said is None or not e.kept:
        return said
    return said[0], f"{name} is listed here as paired; pairing again finishes it."


def _ended_text(e: Ending, name: str) -> tuple[str, str] | None:
    reason = e.reason
    if reason in (PAIRED, CROSSED):
        return None
    if reason == WORDS:
        return "The words didn't match", "Nothing changed. Pair again for new words."
    if reason == CANCELED:
        return (f"{name} canceled", _NOTHING) if e.by_other else None
    if reason == UNANSWERED and e.asked:  # Combine or Cancel, left unanswered on the caller
        return ("Combine wasn't answered", _NOTHING) if e.calling else (
            f"{name} didn't answer", _NOTHING)  # fmt: skip
    if reason == UNANSWERED:  # the side that never pressed Pair just closes
        unpressed_request = not e.calling and not e.pressed
        return None if e.they_pressed or unpressed_request else (f"{name} didn't answer", _NOTHING)
    if reason == BUSY:
        return (
            (f"{name} is busy.", "Press Find computers there and pick this computer.")
            if e.by_other
            else None
        )
    if reason == NO_ROOM and e.needed >= UNKNOWN_SIZE:
        if e.filled_here:
            return f"The size of {name}'s library couldn't be read.", "Nothing was written."
        return "This library's size couldn't be read.", "Nothing was written."
    if reason == NO_ROOM:
        sizes = room.needed_text(e.needed, e.free)
        if e.filled_here:
            return sizes, f"There isn't room here for {name}'s library. Nothing was written."
        return sizes, f"There isn't room on {name} for this library. Nothing was written."
    if reason == ANOTHER_CLUSTER:
        if e.calling:
            return "This folder's library syncs with other computers.", "Unpair it there first."
        return f"{name}'s library syncs with other computers.", ""
    if reason == NOT_PAIRED:
        if e.held_here:  # held here, not there: the other's records put this computer out
            return f"{name} unpaired this computer.", "Find computers pairs it again."
        return f"{name} isn't paired here.", _NOTHING
    if reason == REMOVED:
        if e.by_other:
            return f"{name} unpaired this computer.", "Find computers pairs it again."
        return f"{name} was unpaired here.", _NOTHING
    if reason == NEW_KEY:
        if e.by_other:
            return f"{name} knows this computer by another key.", _NOTHING
        return peers.new_key_text(name), _NOTHING
    if reason == HELD_HERE:
        return f"Another folder on this computer syncs {name}'s library.", (
            "Pairing a second copy of it comes in a later version. Nothing changed."
        )
    if reason in _UNREACHED:
        return f"Couldn't reach {name}.", "Press Find computers there."
    return f"Couldn't pair with {name}.", _NOTHING
