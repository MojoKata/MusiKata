"""Sync's engine, a first cut (A8.1, A8.19): the edges and the logic joined on the sync thread, for
the app. It runs one asyncio loop on a thread of its own ("sync"); everything the logic and `net`
hold lives there, and every call from another thread is passed to it. What the app shows comes out
as a State, made after each change and handed to `on_state` (on the sync thread: the app queues it
to its GUI thread), and kept for `state()`.

    engine = Engine(folder, computer_id, Config(on=True, name="Studio-PC"), cluster, names)
    engine.start()                       # the thread; the key read or made (store)
    engine.set_on(False); engine.set_port(22719); engine.add_address("10.0.0.5", 22718)
    engine.find(True)                    # Find computers: each instance heard asked its name
    engine.state()                       # State: peers' snapshot, what can't be used and why, …
    engine.close()                       # sync off: the port closed, the announcement taken back

What it joins, and what is still to come:

- **The app's settings,** passed in as a Config (sync on or off, the port, this computer's display
  name, the addresses added, "never reached"); the Sync page that changes them, and the shared
  settings' fields that keep them, are the app's side (A8.19, a later slice). "Never reached"
  cleared is handed back to be saved (`on_reached`). An address added that can't be one (a port
  out of range, a host with spaces) is refused when added, and the State lists it with why.
- **The key** from the shared settings folder (`store.load_key`): made when missing, made private,
  set aside when broken; when it can't be used, or its certificate can't be loaded into TLS, sync
  stays off and the State says why.
- **The cluster** (A8.9): with a music folder (`root`, a Folder), its `cluster.json` read at start
  through `store` and written after each change: a pairing's records, those another copy passed,
  a removal made here, a mark of delivery, the notice closed. Its records are this copy's only
  while `sync-folders.json`, beside the key, names this folder's index for that cluster and the
  folder holds that library (`owns`): a folder copied to a second place here isn't paired.
  Without a folder, a fixed cluster is passed in, with the members' names (tests of the edge).
- **Pairing** (A8.8): `pair` calls a computer Find computers listed (or, again, one refused as
  having a new key), and the panel follows it (`State.pairing`); a computer's `pair` call is
  answered by a listener Pairing with this computer's Requests, shown as `State.request`;
  `answer` presses Pair or Cancel, or closes. What the pairing keeps is written before the step
  that sends it (the introducer's records, the newcomer's `joined`), an empty folder taking the
  library id first (`Folder.adopt`); a computer whose records put its key out makes a new key
  before it pairs again (`store.renew_key`). The facts are gathered when wanted (`facts_of`).
- **Unpairing and delivering** (A8.9): `unpair` and `unpair_self` sign a removal; this copy calls
  whom `cluster.deliveries` says until the removal is held (peers' owed keys), and stops calling
  the others once it is out, showing the notice (`State.notice`) until closed.
- **The firewall help** (A8.7): on Linux `systemctl is-active ufw firewalld` is asked once sync is
  on, on a thread of its own under a timeout, and `firewall` makes the help from what it said.
- **The network** (`net`), `peers` and the sessions; this computer's addresses from its interfaces,
  looked at when sync turns on and when the network changes (`network_changed`, from the app's
  QNetworkInformation), which also makes the mDNS announcement anew.
- **Find computers** (A8.5, R20.10): while `find(True)` holds, each instance heard, then and later,
  is asked its display name once (`net.ask`), and the answers are the State's `found`, by name and
  address, those whose key is a member's marked paired; this computer's own never listed.
- **A Public network** (`lan`, A8.5): whether the system calls it Public is asked as sync turns on
  and again when the network changes, on a daemon thread; while it is, this computer isn't
  announced, and the State says so and why (`network_public`, `public_reason`).

**Never stuck, never dead.** `start` returns once the key is read and the edge made, before sync
turns on. Whatever raises on the sync thread (the edge's making, turning on, a tick, a task) is
logged, kept in the State's `error`, and the thread goes on; the timer, should it end, is started
again. `close` waits a few seconds at most: name lookups and systemctl run on daemon threads, and
nothing at quit waits on them. Once closed, the app's calls do nothing, and `start` again is
refused (a new Engine is made instead).

No log, merge or transfer yet: those come with their mechanisms (#179)."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Collection, Coroutine, Iterable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, tzinfo
from typing import Any, Protocol

from musikata_core import db, roots, scanner
from musikata_core.clock import Clock, SystemClock
from musikata_core.sync import (
    apply,
    claim,
    firewall,
    keys,
    lan,
    listings,
    merge,
    names,
    net,
    pairing,
    peers,
    record,
    replica,
    session,
    store,
    transfer,
)
from musikata_core.sync import aside as asides
from musikata_core.sync import cluster as clusters
from musikata_core.sync import folder as folders
from musikata_core.sync import journal as journals
from musikata_core.sync import log as logs
from musikata_core.sync.record import Row
from musikata_core.sync.session import Cluster, Me

log = logging.getLogger(__name__)

SYSTEMCTL_S = 5.0  # seconds systemctl has to answer before the help names the ports alone
STOP_S = 3.0  # seconds the thread has to close everything when the engine closes
DROP_EVERY = 3600.0  # seconds: whatever the log may drop is dropped this often
DROP_MANY = 500  # and, each minute, this many entries or more
CALL_S = 30.0  # seconds a test's `call` waits for the sync thread
TIMER_RESTARTS = 10  # the timer started again this many times at most, then the error stands
AGAIN_S = 10.0  # seconds Pair again waits for the computers heard to give their names
PAIR, CANCEL, CLOSE = "pair", "cancel", "close"  # what `answer` is given
COMBINE = "combine"


@dataclass(frozen=True)
class Config:
    """The app's settings of sync (R20.6): on or off, the port, this computer's display name, the
    addresses added (host and port), and A8.7's "never reached" flag."""

    on: bool = False
    port: int = peers.PORT
    name: str = "MusiKata"
    addresses: tuple[tuple[str, int], ...] = ()
    never_reached: bool = True
    paused: bool = False  # Pause sync (R20.19)
    limit: float | None = None  # the speed limit in MB/s; None: Off


@dataclass(frozen=True)
class State:
    """What the app shows of sync (A8.19): peers' snapshot (the port, the address line, the
    copies, the refusals), the port bound, why the key can't be used ("" when it can), why mDNS
    can't ("": it can; Add by address works either way), the firewall help, this computer's key's
    fingerprint, what else went wrong (`error`, the latest), and the addresses added that were
    refused, each with why."""

    peers: peers.Snapshot
    port: int | None = None
    key_error: str = ""
    mdns_error: str = ""
    firewall: firewall.Help | None = None
    fingerprint: str = ""
    error: str = ""
    bad_addresses: tuple[tuple[str, int, str], ...] = ()
    network_public: bool | None = None  # the system calls this network Public: not announced
    public_reason: str = ""  # why, for the Sync page ("Windows has this network marked Public")
    finding: bool = False  # Find computers pressed, until it is let go of (or sync turns off)
    found: tuple[Found, ...] = ()  # what Find computers was answered, in the order answered
    asking: int = 0  # Find computers' questions under way
    pairing: Shown | None = None  # the pairing panel (S09, S10), while it is open
    request: Shown | None = None  # a request from another computer (X09), while it is open
    cluster: Standing | None = None  # this copy's cluster, when it holds one's records
    notice: Notice | None = None  # why this copy is out (S11), until closed
    index: str = ""  # the key of the music folder's index (A2.9): another once it took an id
    folder: replica.Shown | None = None  # the folder's side of sync, once it is in its cluster
    colors: tuple[tuple[str, str], ...] = ()  # each member's color set, by computer (A8.19)
    claimed_by: str = ""  # another sharer syncs this folder (A8.18): "Synced by Studio-PC"
    claim_away: bool = False  # and it can't be reached to ask: Sync here, if it no longer does
    took_from: str = ""  # the sharer whose claim was taken, as it said it syncs this no longer
    copies: tuple[tuple[str, str], ...] = ()  # each member's state (`replica.copy_state`)
    doing: str = ""  # the folder's state (`replica.folder_state`), "" until it syncs
    left: tuple[listings.Listing, ...] = ()  # out of the cluster, what still waits for a choice


@dataclass(frozen=True)
class Found:
    """A line of Find computers' list (A8.5, A8.8, R20.10): its display name, its address as the
    list shows it, whether its key is a member's of this library's cluster, the key's fingerprint
    (what `pair` is given), and its pill ("Paired", "Added" or "")."""

    name: str
    address: str
    paired: bool = False
    key: str = ""
    pill: str = ""


@dataclass(frozen=True)
class Shown:
    """The pairing panel or the request, as a plain function of its Pairing (`shown`): whether this
    computer called (the panel), the other's name and address, the stage, the words, whether it
    asks "It has a new key" and "Is this a new one?", its title and its lines now, and whether it
    is over (Done or Close)."""

    calling: bool
    name: str
    address: str
    stage: str
    words: tuple[str, ...] = ()
    again: bool = False
    clash: bool = False
    title: str = ""
    lines: tuple[str, ...] = ()
    over: bool = False
    serial: int = 0  # which pairing this is, as `answer` names it: each shown gets its own


@dataclass(frozen=True)
class Member:
    """A line of the list of copies (R20.12): the computer's id and name, its order (its default
    color's place, A8.19), whether it is this computer, and its key's fingerprint (what Pair on
    its line is given, S08)."""

    computer: str
    name: str
    order: int
    this: bool = False
    key: str = ""


@dataclass(frozen=True)
class Standing:
    """This copy's cluster: whether it is paired (R20.9), its members by order, how many removals
    it still has to deliver, and why its file can't be written ("" when it can)."""

    paired: bool
    members: tuple[Member, ...] = ()
    owed: int = 0
    problem: str = ""


@dataclass(frozen=True)
class Notice:
    """Why this copy is out (R20.12, S11): its kind (`cluster.REMOVED`, `LEFT`, `VOID`), its line
    and what follows, and whether its × was pressed."""

    kind: str
    line: str
    detail: str
    closed: bool = False


def systemctl(timeout: float = SYSTEMCTL_S) -> str | None:
    """What `systemctl is-active ufw firewalld` printed (firewall.QUERY), or None when it couldn't
    run or didn't answer in time; it answers non-zero when a service is off, which is no failure."""
    try:
        done = subprocess.run(
            firewall.QUERY, capture_output=True, text=True, timeout=timeout, check=False
        )
    except OSError, subprocess.SubprocessError:
        return None
    return done.stdout


async def on_daemon[T](fn: Callable[[], T], timeout: float) -> T | None:
    """`fn` run on a daemon thread of its own, its result awaited under `timeout` (None after it,
    or when it raised): nothing at quit waits on it, as it would on an executor's thread."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[T | None] = loop.create_future()

    def run() -> None:
        try:
            value: T | None = fn()
        except Exception:
            log.exception("sync's question on a thread failed")
            value = None
        with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
            loop.call_soon_threadsafe(lambda: _settle(done, value))

    threading.Thread(target=run, name="sync question", daemon=True).start()
    try:
        return await asyncio.wait_for(asyncio.shield(done), timeout)
    except TimeoutError:
        return None


# ---------- the music folder, as pairing needs it (a thin edge, passed in)


class Folder(Protocol):
    """The music folder sync keeps (A8.8): where it is, its library id (root.json's), the key of
    its index (A2.9), whether it is empty (no file the scan wouldn't skip), the library's size,
    its disk's size and free space, and the other's library id taken (only while empty)."""

    root: str

    def library(self) -> str: ...

    def index(self) -> str: ...

    def empty(self) -> bool: ...

    def size(self) -> int | None: ...

    def songs(self) -> int: ...

    def disk(self) -> tuple[int, int]: ...

    def adopt(self, library: str, combining: bool = False) -> bool: ...

    def held_elsewhere(self, library: str) -> bool: ...


class RootFolder:
    """A Folder on the disk: root.json and the index under `roots_base` (`roots`; `index` its key
    as `roots.find_index` found it, else the root's id), the scan's skip rules
    (`scanner.holds_nothing`, with the folders the settings skip), the index's songs for the size,
    and the system's disk usage. `scanned` says whether the app's first scan of the root has
    ended: until it has (a folder just chosen at the first start, R2.1), the index holds only what
    the scan has read so far, so the size is the songs the scan's own walk finds instead."""

    def __init__(
        self,
        root: str,
        roots_base: str,
        caches_base: str | None = None,
        skip: Iterable[str] = (),
        index: str | None = None,
        scanned: Callable[[], bool] | None = None,
    ) -> None:
        self.root, self.roots_base, self.caches_base = root, roots_base, caches_base
        self.skip = tuple(skip)
        self._index = index
        self.scanned = scanned

    def library(self) -> str:
        return roots.root_id(self.root) or ""

    def index(self) -> str:
        if self._index is not None:
            return self._index
        return roots.root_id(self.root) or roots.path_key(self.root)

    def empty(self) -> bool:
        """No file the scan wouldn't skip, and no song the index still lists (a folder whose
        songs went since its last scan, or that can't be listed as it was, isn't taken as new)."""
        if not scanner.holds_nothing(scanner.listing(self.root, self.skip), self.skip):
            return False
        return not self._lists_songs()

    def _lists_songs(self) -> bool:
        """Whether the index lists a song; True when it is there but can't be read."""
        path = os.path.join(self.roots_base, self.index(), "musikata.db")
        if not os.path.exists(path):
            return False
        try:
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                return c.execute("SELECT 1 FROM song LIMIT 1").fetchone() is not None
            finally:
                c.close()
        except sqlite3.Error as e:
            log.warning("whether %s lists songs couldn't be read: %s", path, e)
            return True

    def size(self) -> int | None:
        """The songs' bytes as the index lists them, or, while the first scan hasn't ended, as
        the scan's walk finds them (R2.2's kinds, R2.3.1's skips); 0 with no index yet, None when
        the index is there but can't be read."""
        if self.scanned is not None and not self.scanned():
            return sum(seen.size for seen in scanner.walk(self.root, self.skip) if seen.song)
        path = os.path.join(self.roots_base, self.index(), "musikata.db")
        if not os.path.exists(path):
            return 0
        try:
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                (total,) = c.execute("SELECT coalesce(SUM(size), 0) FROM song").fetchone()
            finally:
                c.close()
        except sqlite3.Error as e:
            log.warning("the library's size couldn't be read from %s: %s", path, e)
            return None
        return int(total)

    def songs(self) -> int:
        """How many songs the library holds, counted as `size` is; 0 when it can't be read."""
        if self.scanned is not None and not self.scanned():
            return sum(1 for seen in scanner.walk(self.root, self.skip) if seen.song)
        path = os.path.join(self.roots_base, self.index(), "musikata.db")
        if not os.path.exists(path):
            return 0
        try:
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                (n,) = c.execute("SELECT COUNT(*) FROM song").fetchone()
            finally:
                c.close()
        except sqlite3.Error as e:
            log.warning("the library's songs couldn't be counted from %s: %s", path, e)
            return 0
        return int(n)

    def disk(self) -> tuple[int, int]:
        usage = shutil.disk_usage(self.root)
        return usage.total, usage.free

    def held_elsewhere(self, library: str) -> bool:
        """Whether another folder on this computer holds `library` (`roots.held_elsewhere`)."""
        return roots.held_elsewhere(self.root, library, self.roots_base) is not None

    def adopt(self, library: str, combining: bool = False) -> bool:
        """The library id taken (`roots.adopt`), by an empty folder, or one whose library is made
        one with the other (`combining`, R20.22); the index is kept under it from now on."""
        if not roots.adopt(
            self.root, library, self.roots_base, (lambda: True) if combining else self.empty
        ):
            return False
        self._index = library
        return True


# ---------- plain functions of the records, for the edge


def owns(
    records: clusters.Records | None, marks: Mapping[str, str], index: str, library: str
) -> bool:
    """Whether a folder's cluster.json is this computer's to act on (A8.9): this computer named the
    folder's index (A2.9) as the one it pairs that cluster in (`sync-folders.json`), and the
    folder holds the cluster's library. A copy of the folder elsewhere on this computer has
    another index, so it isn't paired by the cluster.json it carries."""
    return (
        records is not None and marks.get(records.cluster) == index and records.library == library
    )


def is_in(records: clusters.Records | None, computer: str, fingerprint: str) -> bool:
    """Whether this computer is a member under this key."""
    if records is None:
        return False
    me = records.work_out().member(computer)
    return me is not None and keys.same_fingerprint(me.fingerprint, fingerprint)


def is_paired(records: clusters.Records | None, computer: str, fingerprint: str) -> bool:
    """R20.9's paired, for the folder this computer owns: its id a member under its key now, with
    at least one other."""
    if records is None or not is_in(records, computer, fingerprint):
        return False
    return len(records.work_out().members) >= 2


def needs_new_key(records: clusters.Records | None, fingerprint: str) -> bool:
    """Whether the records remove or replace this key: the computer makes a new one before it
    pairs again (A8.4, A8.9)."""
    if records is None:
        return False
    c, fp = records.work_out(), fingerprint.lower()
    return fp in c.removed or fp in c.replaced


def facts_of(
    records: clusters.Records | None,
    computer: str,
    fingerprint: str,
    library: str,
    empty: bool,
    size: int,
    disk: int,
    free: int,
    songs: int = 0,
) -> pairing.Facts:
    """This copy's facts for a pairing (A8.8): its cluster when its records hold it in under this
    key (alone in it or not), else the cluster whose records name its id but leave it out (removed,
    replaced, or a key made new since); the folder and the room as given."""
    if records is None:
        return pairing.Facts(computer, library, None, empty, size, disk, free, songs=songs)
    c = records.work_out()
    inside = is_in(records, computer, fingerprint)
    named = computer.lower() in c.computer_of.values()
    return pairing.Facts(
        computer, library, c.cluster if inside else None, empty, size, disk, free,
        None if inside or not named else c.cluster, alone=inside and len(c.members) == 1,
        songs=songs,
    )  # fmt: skip


def members_of(records: clusters.Records | None, computer: str) -> tuple[Member, ...]:
    """The list of copies (R20.12), by order (the default colors' order, A8.19)."""
    if records is None:
        return ()
    found = sorted(records.work_out().members, key=lambda m: (m.order, m.computer))
    return tuple(
        Member(m.computer, m.name, m.order, m.computer == computer.lower(), m.fingerprint)
        for m in found
    )


def owed_keys(
    records: clusters.Records | None,
    aside: Iterable[clusters.Aside],
    computer: str,
    delivered: Iterable[str],
) -> frozenset[str]:
    """The keys this copy still calls to deliver the removals it made (`cluster.deliveries` over
    its records, and over each cluster it left, those it signed there)."""
    done = tuple(delivered)
    out: set[str] = set()
    if records is not None:
        out |= {d.key for d in clusters.deliveries(records, computer, done)}
    for a in aside:
        out |= {d.key for d in a.owed(computer, done)}
    return frozenset(out)


def now_delivered(
    records: clusters.Records | None,
    aside: Iterable[clusters.Aside],
    computer: str,
    key: str,
    holds: Iterable[str],
) -> frozenset[str]:
    """Of the removals this copy made (in its records, and those it signed in each cluster it
    left), those the computer with `key` is now known to hold."""
    held, out = tuple(holds), frozenset[str]()
    if records is not None:
        out |= clusters.delivered(records, computer, key, held)
    for a in aside:
        out |= a.delivered(computer, key, held)
    return out


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_AGAIN = "Find computers pairs it again."


def notice_texts(n: clusters.Notice, zone: tzinfo | None = None) -> tuple[str, str]:
    """The notice's line and what follows (R20.12, S11), its date on this computer's calendar
    (`zone`; None, the system's); a date the system can't show is left out."""
    try:
        when = datetime.fromtimestamp(n.time / 1000, UTC).astimezone(zone)
        on = f" on {_MONTHS[when.month - 1]} {when.day}"
    except (OverflowError, OSError, ValueError) as e:
        log.warning("a notice's date, %s, can't be shown here: %s", n.time, e)
        on = ""
    if n.kind == clusters.LEFT:
        return f"This computer left sync{on}.", f"The music stays here; {_AGAIN}"
    if n.kind == clusters.VOID:
        line = f"{n.introducer} was unpaired before its pairing of this computer reached {n.by}."
        return line, _AGAIN
    line = f"{n.by} unpaired this computer{on}."
    return line, f"It no longer syncs with the others. The music stays here; {_AGAIN}"


def unpair_question(name: str) -> str:
    """Each copy line's Unpair asks first (R20.12, S12)."""
    return f"Unpair {name}? It takes {name} out of sync on every copy. The music stays on {name}."


def leave_question(names: Iterable[str]) -> str:
    """Unpair this computer asks first, naming the others (R20.12, S12)."""
    listed = list(names)
    said = listed[0] if len(listed) == 1 else f"{', '.join(listed[:-1])} and {listed[-1]}"
    return f"Unpair this computer? It stops syncing with {said}. The music stays here."


def shown(
    p: pairing.Pairing,
    calling: bool,
    address: str,
    name: str = "",
    view: clusters.Cluster | None = None,
    serial: int = 0,
) -> Shown:
    """What the panel (`calling`) or the request shows of a pairing (S09, S10, X09): the other's
    name (from its commit, else `name`, what Find computers or the refusal said), its address, the
    stage, the words, the request's new-key and name-clash questions, the title and the lines now
    (the words' line, the wait, paired with its room line, or why it ended), and whether it is
    over."""
    who = p.other_name or name or address
    again = not calling and p.again is not None
    clash = (
        not calling
        and bool(p.other_name)
        and pairing.name_clash(p.other_name, view, p.other_computer or "")
    )
    title = pairing.panel_title(who) if calling else pairing.request_title(who, again)
    lines: tuple[str, ...] = ()
    over = p.stage in (pairing.Stage.PAIRED, pairing.Stage.ENDED)
    if p.stage is pairing.Stage.PAIRED:
        lines = tuple(t for t in pairing.paired_text(who, p) if t)
    elif p.stage is pairing.Stage.ENDED and p.ending is not None:
        said = pairing.ended_text(p.ending, who)
        lines = tuple(t for t in said if t) if said is not None else ()
    elif p.stage is pairing.Stage.WAITING:
        lines = (pairing.waiting_text(who),)
    elif p.stage is pairing.Stage.ASKING:
        lines = pairing.combine_text(who, *p.songs)
    elif p.waits_to_combine:
        lines = (pairing.combining_text(who),)
    elif p.stage is pairing.Stage.WORDS:
        lines = (pairing.check_text(who) if calling else pairing.shows_text(who),)
        if not calling:
            lines = (pairing.request_text(again), *lines)
            if clash:
                lines = (*lines, pairing.clash_text(who))
    words = tuple(p.words) if p.words is not None else ()
    return Shown(
        calling, who, address, p.stage.value, words, again, clash, title, lines, over, serial
    )


_SERIALS = itertools.count(1)  # each pairing shown, numbered: a press names the one it was for


def _pairing_of(link: net.Link) -> pairing.Pairing | None:
    p = link.pairing
    return p if isinstance(p, pairing.Pairing) else None


@dataclass
class _Open:
    """A pairing this computer shows: the Pairing, its connection once made, the name and address
    to show until the other's commit, and the cluster's view to check names against."""

    p: pairing.Pairing
    calling: bool
    name: str = ""
    address: str = ""
    link: net.Link | None = None
    kept: frozenset[str] = field(default_factory=frozenset)  # the records it kept, last
    serial: int = field(default_factory=lambda: next(_SERIALS))  # what `answer` names it by


class Engine:
    """Sync for one computer: its id, the shared settings folder its key is kept in (`folder`),
    the app's settings, the cluster and the members' names. `finder` is the mDNS (None: none, as
    in tests that add addresses), `host` the address to listen on ("": every one). The rest are
    the outside world, passed in: the clock, this computer's addresses, systemctl, the platform;
    `net_options` go to the edge as they are (tests shorten its timeouts)."""

    def __init__(
        self,
        folder: str,
        computer: str,
        config: Config,
        cluster: Cluster | None = None,
        names: Mapping[str, str] | None = None,
        *,
        root: Folder | None = None,
        zone: tzinfo | None = None,
        new_key: Callable[[], keys.Key] = keys.new_key,
        random: Callable[[int], bytes] = os.urandom,
        clock: Clock | None = None,
        finder: net.Finder | None = None,
        host: str = "",
        on_state: Callable[[State], None] = lambda state: None,
        on_reached: Callable[[], None] = lambda: None,
        addresses: Callable[[], list[str]] = net.own_addresses,
        ask_firewall: Callable[[], str | None] = systemctl,
        platform: str = sys.platform,
        instance: Callable[[], str] = net.instance_name,
        ask_public: Callable[[], lan.Verdict] | None = None,
        net_options: Mapping[str, Any] | None = None,
        journal: journals.Journal | None = None,
        trash: Callable[[str], bool | str | None] = lambda full: None,
        write_tags: Callable[[str, Mapping[str, Any]], None] | None = None,
        look: Callable[[str], Row | None] | None = None,
        sizes: tuple[int, int] = (transfer.PART, transfer.SPAN),
        history_on: Callable[[], bool] = lambda: True,
        on_plan: Callable[[record.Plan], object] = lambda plan: None,
        index: db.Index | None = None,
        held: Callable[[], Collection[str]] = tuple,
    ) -> None:
        self.folder, self.computer, self.config = folder, computer, config
        # the music folder in sync: the app's journal, the trash, the tags' writer (A3.4's), the
        # scan's read of a file (tests pass fakes), the transfer's sizes, whether the history
        # is kept, and a fill's plan's taker
        self.journal, self._trash, self._write_tags, self._look = journal, trash, write_tags, look
        self._sizes, self._history_on, self.on_plan = sizes, history_on, on_plan
        self._index = index  # the app's index of the root: sync's scan keeps its reads there
        self._held = held  # the songs R2.10.1's question holds (the app's): logged as nothing
        self.replica: replica.Replica | None = None
        self._left: tuple[listings.Listing, ...] = ()  # (`_leave_folder`)
        self._rlock: threading.RLock = journal.lock if journal is not None else threading.RLock()
        self._worker: ThreadPoolExecutor | None = None
        self._job = ""  # the folder's job under way: "probe", "scan", "batch"
        self._probe_wanted = self._scan_wanted = self._force = False
        self._reader: folders.Reader | None = None
        self._disk: apply.Folder | None = None
        self._record_state = store.MISSING
        self._aside_file: store.AsideFile | None = None
        self._listings_file: store.ListingsFile | None = None
        self._kept_listings: tuple[Any, ...] = ()
        self._fill_plan: record.Plan | None = None
        # the shared folder's claim (A8.18): this computer's, by its id; the one another holds,
        # what its holder said of it, since when its holder has had no connection here (None: it
        # has one), whether that has been long enough to say; and whose it was when taken
        self._claim_id = ""
        self._claim_at = self._drop_at = 0.0
        self._claimed_by = self._took_from = ""
        self._claim_answer: claim.Answer | None = None
        self._claim_broken = self._claim_away = False
        self._alone_since: float | None = None
        self._sync_links: dict[str, net.Link] = {}  # each member's ready `sync` connection
        self._wake_r: asyncio.Event | None = None
        self._folder_timer: asyncio.Task[None] | None = None
        self.cluster, self.names = cluster or Cluster(), dict(names or {})
        self._root, self._zone, self._new_key, self._random = root, zone, new_key, random
        self.clock = clock if clock is not None else SystemClock()
        self.finder, self.host = finder, host
        self.on_state, self.on_reached = on_state, on_reached
        self._addresses, self._ask_firewall, self.platform = addresses, ask_firewall, platform
        self._instance = instance
        self._ask_public = ask_public or (lambda: net.ask_public(platform))
        self._public = lan.UNKNOWN
        self._net_options = dict(net_options or {})
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._closed = False
        self._lock = threading.Lock()
        self._state = State(self._empty())
        self.net: net.Net | None = None
        self.peers: peers.Peers | None = None
        self._help: firewall.Help | None = None
        self._services: frozenset[str] = frozenset()
        self._key_error = ""
        self._error = ""
        self._bad: dict[tuple[str, int], str] = {}
        self._fingerprint = ""
        self._publishing = False
        self._tasks: set[asyncio.Task[Any]] = set()
        self._timer: asyncio.Task[None] | None = None
        self._restarts = 0
        self._finding = False
        self._asked: set[str] = set()  # the instances Find computers has asked, while finding
        self._answers: dict[str, pairing.Answer] = {}  # Find computers' answers, by what was asked
        self._asking = 0
        self._pairs = 0  # Pair presses: a later one takes the place of one still searching
        # the cluster (A8.9): cluster.json as read and kept, its records (None when this copy
        # holds none of its own) and those kept aside, and which folder pairs each cluster here
        self._file = store.ClusterFile(clusters.Kept(None), store.MISSING)
        self._kept = clusters.Kept(None)
        self.records: clusters.Records | None = None
        self.aside: tuple[clusters.Aside, ...] = ()
        self._marks: dict[str, str] = {}
        self._problem = ""  # why cluster.json or the folders file couldn't be written
        self._foreign = (
            False  # the folder's cluster.json isn't this copy's: set aside before a write
        )
        self._key: keys.Key | None = None
        self.requests = pairing.Requests(computer, self.clock)
        self._panel: _Open | None = None  # the pairing panel's
        self._request: _Open | None = None  # a request from another computer
        self._spreading = False

    def _empty(self) -> peers.Snapshot:
        return peers.Peers(self.computer, {}, self.clock, port=self.config.port).snapshot()

    # ----- the thread

    def start(self) -> None:
        """The sync thread started, the key read and the edge made; returns then, sync turning on
        after it if the settings say so. RuntimeError once closed: a new Engine is made."""
        if self._closed:
            raise RuntimeError("this sync engine was closed: make a new one")
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._main, name="sync", daemon=True)
        self._thread.start()
        self._ready.wait()

    def _main(self) -> None:
        try:
            asyncio.run(self._run())
        except BaseException as e:  # the loop itself: said, and start never left waiting
            log.exception("sync's thread ended")
            self._error = f"sync stopped: {type(e).__name__}: {e}"
            self._ready.set()

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        try:
            self._begin()
        except Exception as e:
            self._failed("starting sync", e)
        if self.net is not None:
            self._watch_timer()
            if self.config.on:
                self._spawn(self._turn_on())
        try:
            self._publish()
        except Exception as e:
            self._failed("showing sync's state", e)
        self._ready.set()
        await self._stop.wait()
        try:
            await asyncio.wait_for(self._end(), STOP_S - 1)
        except Exception as e:
            log.warning("sync didn't stop cleanly: %s", e)
        for t in [*self._tasks, self._timer]:
            if t is not None:
                t.cancel()
        if self.net is not None:
            await self.net.drain()  # whatever the end got to, no socket is left open

    async def _end(self) -> None:
        self._close_folder()
        if self.net is not None and self.peers is not None:
            self.net.act(self.peers.turn_off())
            await self.net.close()

    def _begin(self) -> None:
        """The key, the peers and the edge, made on the sync thread."""
        try:
            found = store.load_key(self.folder)
        except store.KeyStoreError as e:
            self._key_error = str(e)
            log.warning("sync can't run: %s", e)
            return
        self._fingerprint = keys.fingerprint(found.key.public)
        self._key = found.key
        if self._root is not None:
            self._load_cluster()
            if self._out():
                self._leave_folder()
        try:
            server = net.server_context(self.folder, found.key)
        except (OSError, ValueError) as e:  # ssl.SSLError is an OSError
            self._key_error = f"the key's certificate couldn't be loaded: {e}"
            log.warning("sync can't run: %s", self._key_error)
            return
        try:
            me = Me(self.computer, self.config.name, found.key)
        except ValueError:  # a name with nothing to show once cleaned: the app's own
            me = Me(self.computer, Config.name, found.key)
        self.peers = peers.Peers(
            self.computer,
            self._members(),
            self.clock,
            port=self.config.port,
            instance=self._instance(),
            never_reached=self.config.never_reached,
        )
        self.net = net.Net(
            me,
            self.cluster,
            self.peers,
            self.clock,
            server,
            self.finder,
            host=self.host,
            on_change=self._changed,
            on_reached=self.on_reached,
            on_error=self._edge_failed,
            on_event=self._event,
            pairing_for=self._pairing_for,
            may_send=self._may_send,
            passes=replica.TYPES | claim.TYPES,
            **self._net_options,
        )
        self.net.records, self.net.aside = self.records, self.aside
        self.peers.set_owed(self._owed(), self._out())
        for host, port in self.config.addresses:
            self._add(host, port)
        self._open_folder()

    def _members(self) -> dict[str, str]:
        if self.records is not None:
            if self._out():
                return {}
            c = self.records.work_out()
            return {m.computer: m.name for m in c.members if m.computer != self.computer}
        return {c: self.names.get(c, c) for c in self.cluster.members if c != self.computer}

    def _member_keys(self) -> frozenset[str]:
        """The other members' keys, by fingerprint (none while out)."""
        if self.records is None or self._out():
            return frozenset()
        c = self.records.work_out()
        return frozenset(m.fingerprint for m in c.members if m.computer != self.computer)

    def _out(self) -> bool:
        """This copy holds its cluster's records and isn't in it (removed, left, or stranded)."""
        return self.records is not None and not is_in(self.records, self.computer, self._fp)

    @property
    def _fp(self) -> str:
        return self._fingerprint

    def _owed(self) -> frozenset[str]:
        return owed_keys(self.records, self.aside, self.computer, self._kept.delivered)

    def _failed(self, what: str, e: BaseException) -> None:
        self._error = f"{what}: {type(e).__name__}: {e}"
        log.error("sync failed %s", what, exc_info=e)
        self._changed()

    def _edge_failed(self, error: str) -> None:
        self._error = error
        self._changed()

    def _spawn(self, work: Coroutine[Any, Any, Any], what: str = "in a task") -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)

        def done(t: asyncio.Task[Any]) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                self._failed(what, t.exception() or RuntimeError())

        task.add_done_callback(done)

    def _watch_timer(self) -> None:
        """The edge's timer, started again should it end (up to TIMER_RESTARTS times)."""
        assert self.net is not None
        self._timer = asyncio.get_running_loop().create_task(self.net.run_timer())

        def ended(t: asyncio.Task[None]) -> None:
            if t.cancelled() or self._closed:
                return
            self._failed("in the timer", t.exception() or RuntimeError("the timer ended"))
            if self._restarts < TIMER_RESTARTS:
                self._restarts += 1
                self._watch_timer()

        self._timer.add_done_callback(ended)

    def close(self) -> None:
        """Sync turned off and the thread ended: the port closed, connections told, the
        announcement taken back; a few seconds at most. Closing again does nothing."""
        loop, thread, stop = self._loop, self._thread, self._stop
        self._closed = True
        if loop is None or thread is None or stop is None:
            return
        with contextlib.suppress(RuntimeError):  # its loop is gone already
            loop.call_soon_threadsafe(stop.set)
        thread.join(STOP_S)
        self._thread = None

    def call[T](self, fn: Callable[[], T]) -> T:
        """`fn` run on the sync thread, its result returned (or its exception raised) here (for
        tests: the app uses the calls below). RuntimeError when the engine isn't running."""
        loop = self._loop
        if loop is None or self._closed:
            raise RuntimeError("the engine isn't running")
        done: Future[T] = Future()

        def run() -> None:
            try:
                done.set_result(fn())
            except BaseException as e:  # handed to the caller
                done.set_exception(e)

        loop.call_soon_threadsafe(run)
        return done.result(CALL_S)

    def wait(self, work: Callable[[], Any]) -> Any:
        """A coroutine made by `work` run on the sync thread, its result returned here."""
        loop = self._loop
        if loop is None or self._closed:
            raise RuntimeError("the engine isn't running")
        return asyncio.run_coroutine_threadsafe(work(), loop).result(CALL_S)

    def _later(self, fn: Callable[[], object]) -> None:
        """`fn` run on the sync thread soon; nothing once closed."""
        loop = self._loop
        if loop is None or self._closed:
            return

        def run() -> None:
            try:
                fn()
            except Exception as e:
                self._failed("doing what the app asked", e)

        with contextlib.suppress(RuntimeError):  # its loop closed meanwhile
            loop.call_soon_threadsafe(run)

    # ----- what the app calls (any thread)

    def state(self) -> State:
        with self._lock:
            return self._state

    def set_on(self, on: bool) -> None:
        """Sync turned on or off (R20.4): listening, announcing and connecting, or none of it."""
        self.config = replace(self.config, on=on)
        self._later(lambda: self._spawn(self._turn_on() if on else self._turn_off()))

    def set_port(self, port: int) -> None:
        """The port changed (R20.4): while on, the old one closed and the new one opened; the
        firewall help names it."""
        self.config = replace(self.config, port=port)

        def change() -> None:
            if self._help is not None:
                self._help = firewall.help_for(self.platform, self._services, port)
            self._act(lambda p: p.set_port(port))

        self._later(change)

    def set_name(self, name: str) -> None:
        """This computer's display name changed (R20.6): what a caller asking it is told from now
        on; one with nothing to show once cleaned is left as it was."""
        self.config = replace(self.config, name=name)

        def change() -> None:
            if self.net is not None:
                with contextlib.suppress(ValueError):
                    self.net.me = replace(self.net.me, name=name)

        self._later(change)

    def add_address(self, host: str, port: int) -> None:
        """Add by address… (R20.3): tried at once while sync is on, and again while it can't be
        reached; refused, with why, when it can't be an address."""
        self._later(lambda: self._add(host, port))

    def _add(self, host: str, port: int) -> None:
        problem = net.address_problem(host, port)
        if problem:
            self._bad[(str(host), port if isinstance(port, int) else 0)] = problem
            log.warning("an address added can't be tried: %s", problem)
            self._changed()
            return
        self._act(lambda p: p.add_address(host, port))

    def remove_address(self, host: str, port: int) -> None:
        def change() -> None:
            self._bad.pop((host, port), None)
            self._act(lambda p: p.remove_address(host, port))
            self._changed()

        self._later(change)

    def set_cluster(self, cluster: Cluster, names: Mapping[str, str]) -> None:
        """The cluster changed (a pairing, a removal: A8.9): new connections are checked against
        it, and a copy no longer in it loses its line and its connections."""
        names = dict(names)

        def change() -> None:
            self.cluster, self.names = cluster, names
            if self.net is not None:
                self.net.cluster = cluster
            self._act(lambda p: p.set_members(self._members(), self._member_keys()))

        self._later(change)

    def network_changed(self) -> None:
        """The network changed (the app's QNetworkInformation): addresses looked at again, mDNS
        made anew on the interfaces now, every copy connected again at once."""

        def change() -> None:
            if self.net is not None:
                self.net.network_changed()
            self._act(lambda p: p.addresses(self._addresses()))
            self._act(lambda p: p.network_changed())
            if self.peers is not None and self.peers.on:
                self._spawn(self._check_public(), "asking whether the network is Public")

        self._later(change)

    def find(self, on: bool) -> None:
        """Find computers (A8.5, R20.10): while on, every instance heard, now and from now on, is
        asked its display name once, and what answers is listed in the State (`found`); pressed
        again, the list starts over. Off (the page left, or sync turned off), nothing more is
        asked."""

        def change() -> None:
            self._finding = on
            self._asked.clear()
            if on:
                self._answers.clear()
                self._drop_request(self.requests.find())  # replaces one from elsewhere (A8.8)
            self._changed()

        self._later(change)

    def _ask_heard(self) -> None:
        """While finding, each instance heard and each address added not yet asked is asked (on
        the sync thread)."""
        if not self._finding or self.peers is None or self.net is None or not self.peers.on:
            return
        asked: list[tuple[str, peers.Target]] = [
            (i, peers.Instance(i)) for i in self.peers.instances
        ]
        added = [t.target for t in self.peers.snapshot().targets]
        asked += [(f"address:{a.host}:{a.port}", a) for a in added if isinstance(a, peers.Address)]
        for tag, target in asked:
            if tag not in self._asked:
                self._asked.add(tag)
                self._asking += 1  # under way from now: Pair again waits for it
                self._spawn(self._ask(tag, target), "asking a computer its name")

    async def _ask(self, tag: str, target: peers.Target) -> None:
        assert self.net is not None
        try:
            answered = await self.net.ask(target)
        finally:
            self._asking -= 1
        mine = answered is not None and keys.same_fingerprint(answered.fingerprint, self._fp)
        if answered is not None and self._finding and tag in self._asked and not mine:
            host, _, port = answered.address.rpartition(":")
            added = isinstance(target, peers.Address)
            self._answers[tag] = pairing.Answer(
                answered.name, host, int(port), answered.fingerprint, added
            )
        self._changed()

    def _found(self) -> tuple[Found, ...]:
        rows = pairing.listed(self._answers.values(), self.cluster.members.values())
        return tuple(
            Found(r.name, r.address, r.pill == pairing.PAIRED_PILL, r.answer.key, r.pill)
            for r in rows
        )

    def explain(self, fingerprint: str) -> None:
        self._later(lambda: self._act(lambda p: p.explain(fingerprint)))

    def dismiss(self, key: str) -> None:
        self._later(lambda: self._act(lambda p: p.dismiss(key)))

    # ----- on the sync thread

    def _act(self, change: Callable[[peers.Peers], list[peers.Action]]) -> None:
        if self.peers is None or self.net is None:
            return
        self.net.act(change(self.peers))

    async def _turn_on(self) -> None:
        if self.peers is None or self.net is None:
            return
        self.peers.addresses(self._addresses())
        await self.net.start_finding()
        self.net.act(self.peers.turn_on())
        self.net.heard_held()  # what mDNS heard as it started, before sync was on in peers
        self._help = firewall.help_for(self.platform, self._services, self.config.port)
        self._changed()
        if self.platform.startswith(firewall.LINUX):
            self._spawn(self._firewall(), "asking about the firewall")
        self._spawn(self._check_public(), "asking whether the network is Public")

    async def _check_public(self) -> None:
        """The system asked, on a daemon thread, whether this network is Public; peers announces
        or not by its answer (A8.5)."""
        verdict = await on_daemon(self._ask_public, net.ASK_S * 3 + 1)
        self._public = verdict if isinstance(verdict, lan.Verdict) else lan.UNKNOWN
        self._act(lambda p: p.set_public(self._public.public))
        self._changed()

    async def _firewall(self) -> None:
        """systemctl asked on a daemon thread; its answer, when it comes, makes the help."""
        output = await on_daemon(self._ask_firewall, SYSTEMCTL_S + 1)
        self._services = firewall.found(output)
        self._help = firewall.help_for(self.platform, self._services, self.config.port)
        self._changed()

    async def _turn_off(self) -> None:
        if self.peers is None or self.net is None:
            return
        self.net.act(self.peers.turn_off())
        self.net.stop_calls()
        await self.net.stop_finding()
        self._finding = False
        self._asked.clear()
        self._answers.clear()  # what was found then: picked while off, it called out anyway
        self._changed()

    # ----- pairing, unpairing and the notice (the app's calls, any thread)

    def pair(self, key: str, again: bool = False) -> None:
        """Pair pressed on a line of Find computers (its key's fingerprint, `Found.key`), or Pair
        again on a refusal's line (its key, `again`: found among the computers heard by its key,
        else the host it called from on this computer's port, R20.12). The panel follows it in
        `State.pairing`; one open before is canceled."""
        self._later(lambda: self._spawn(self._pair(key, again), "pairing"))

    def answer(self, choice: str, serial: int | None = None) -> None:
        """The panel's or the request's buttons: PAIR (the words compared), COMBINE
        (the two libraries made one, R20.22), CANCEL, or CLOSE (Done
        or Close: the pairing canceled if not over, and let go of), for the pairing shown as
        `serial` (`Shown.serial`): a press for one no longer shown (a request cut, another in its
        place) does nothing. None: whichever is shown, the panel first (tests)."""
        self._later(lambda: self._answer(choice, serial))

    def unpair(self, computer: str) -> None:
        """Unpair on a copy's line (R20.12): a removal of its key, signed here, kept and passed on;
        this copy calls the removed computer until it holds it."""
        self._later(lambda: self._unpair(computer))

    def unpair_self(self) -> None:
        """Unpair this computer (R20.12): a removal of this computer's own key; its calls carry it
        until another copy holds it, and the notice says it left."""
        self._later(lambda: self._unpair(self.computer))

    def close_notice(self) -> None:
        """The notice's × (R20.12): closed, and kept closed across restarts."""

        def close() -> None:
            if self._kept.notice is not None and not self._kept.closed:
                self._kept = replace(self._kept, closed=True)
                self._save()

        self._later(close)

    # ----- the cluster, on the sync thread

    def _load_cluster(self) -> None:
        """cluster.json read; its records this copy's only when it owns them (`owns`). One that
        holds this computer's id in under its key, of this folder's library, whose cluster no mark
        names (sync-folders.json lost, or older than the pairing), is this folder's: its mark is
        written again (a copy of the folder elsewhere is told apart by the mark naming its index).
        One that isn't this copy's own is set aside before this copy writes one (`_foreign`), the
        fields it doesn't know carried over."""
        root = self._root
        assert root is not None
        self._file = store.load_cluster(root.root)
        self._marks = store.load_folders(self.folder)
        kept = self._file.kept
        self._foreign = False
        if kept.records is not None and not owns(
            kept.records, self._marks, root.index(), root.library()
        ):
            if self._recovered(kept.records, root):
                log.info("%s: its cluster.json holds this computer in; its mark written again",
                         root.root)  # fmt: skip
            else:
                log.info(
                    "%s: its cluster.json isn't this computer's own; not paired here", root.root
                )
                kept, self._foreign = clusters.Kept(None, unknown=kept.unknown), True
        self._kept = kept
        self._take_records()
        self._check_out()

    def _recovered(self, records: clusters.Records, root: Folder) -> bool:
        """Whether a cluster.json no mark names is this folder's (finding 3 of S3's review): this
        computer's id in under its key, the folder's library, and no mark naming the cluster;
        then the mark is written again."""
        if records.cluster in self._marks or records.library != root.library():
            return False
        if not self._fingerprint or not is_in(records, self.computer, self._fp):
            return False
        marks = {**store.load_folders(self.folder), records.cluster: root.index()}
        if not store.save_folders(self.folder, marks):
            self._problem = "sync-folders.json couldn't be written"
            return False
        self._marks = marks
        return True

    def _take_records(self) -> None:
        self.records, self.aside = self._kept.records, self._kept.aside
        if self.records is not None:
            self.cluster = self.records.to_session()
            self.names = {m.computer: m.name for m in self.records.work_out().members}
        elif self._root is not None:
            self.cluster, self.names = Cluster(), {}

    def _check_out(self) -> None:
        """Once this copy is out, the removal its notice is about kept in cluster.json (shown
        until its × is pressed, R20.12)."""
        if not self._out():
            return
        assert self.records is not None
        n = self.records.work_out().notice(self._fp, self.computer)
        if n is not None and self._kept.notice != n.removal:
            self._kept = replace(self._kept, notice=n.removal, closed=False)
            self._save()

    def _save(self) -> bool:
        root = self._root
        if root is None or self._kept.records is None:
            return True
        why = store.save_cluster(root.root, self._kept, self._file.state)
        self._problem = why
        if why:
            log.warning("sync's cluster couldn't be kept: %s", why)
        else:
            self._file = store.ClusterFile(self._kept, store.OK)
        self._changed()
        return not why

    def _records_changed(self, saved: bool = False) -> None:
        """The records changed (taken from another copy, a removal made here, a pairing, a mark
        of delivery): kept, and every part told: the sessions (gossip, soon), peers' members and
        the deliveries still owed."""
        self._take_records()
        self._check_out()
        if not saved:
            self._save()
        if self.net is not None:
            self.net.cluster, self.net.aside = self.cluster, self.aside
            self.net.records = self.records
        self._act(lambda p: p.set_members(self._members(), self._member_keys()))
        self._act(lambda p: p.set_owed(self._owed(), self._out()))
        if not self._spreading and self._loop is not None:
            self._spreading = True
            self._loop.call_soon(self._spread)
        if self._out():
            self._leave_folder()
        elif self.net is not None:
            self._open_folder()
        self._changed()

    def _spread(self) -> None:
        """Every open session given the records as they stand (A8.9's gossip)."""
        self._spreading = False
        if self.net is not None and self.records is not None:
            self.net.hold(self.records)

    def _event(self, link: net.Link, ev: session.Event) -> None:
        """A session's event, after peers had it: records learned kept, a pairing begun shown, a
        connection's end counted for the deliveries."""
        s = link.session
        if isinstance(ev, session.Ready):  # a member's `sync` connection: the folder's exchanges
            newer = ev.log_format > session.LOG_FORMAT
            self._call(lambda r: r.connect(link, ev.computer.lower(), newer))
            self._sync_links[ev.computer.lower()] = link
            self._ask_holder(ev.computer.lower())
        elif isinstance(ev, session.LogReceived):
            self._call(lambda r: r.receive(link, ev.item, True))
        elif isinstance(ev, session.Received):
            if isinstance(ev.item, dict) and ev.item["type"] in claim.TYPES:
                self._claim_said(link, ev.item)
            else:
                self._call(lambda r: r.receive(link, ev.item, False))
        elif isinstance(ev, session.Closed):
            if self.replica is not None:
                self._call(lambda r: r.closed(link))
            self._holder_gone(link)
        if isinstance(ev, session.PairingBegun):
            self._begun(link)
        elif isinstance(ev, session.Learned) and s is not None and s.records is not None:
            mine = self.records
            if mine is not None and s.records.cluster == mine.cluster:
                merged = mine.merge(s.records)
                if merged.fingerprints != mine.fingerprints:
                    self._kept = replace(self._kept, records=merged)
                    self._records_changed()
        elif isinstance(ev, session.Closed) and s is not None:
            if s.why == session.PAIR:
                self._pairing_closed(link)
            elif s.other_key is not None:  # delivered once that key says it holds them (A8.9)
                self._delivered(keys.fingerprint(s.other_key), s.theirs)
            else:  # a caller refused before its proof: whoever it is, it holds what it carried
                self._carried_back(s.theirs)

    def _carried_back(self, holds: Iterable[str]) -> None:
        """A caller that refused this copy before proving itself carried back removals in its
        `bye`: a removal of this computer by itself among them is held by another copy (only one
        that holds it can carry it), so Unpair this computer is delivered (A8.9)."""
        if self.records is None:
            return
        c, held = self.records.work_out(), {h.lower() for h in holds}
        own = frozenset(
            r.fingerprint
            for r in c.removals
            if r.fingerprint in held
            and r.remover == r.removed
            and c.computer_of.get(r.remover) == self.computer.lower()
        )
        if own - self._kept.delivered:
            self._kept = replace(self._kept, delivered=self._kept.delivered | own)
            self._records_changed()

    def _delivered(self, fp: str, holds: Iterable[str]) -> None:
        done = now_delivered(self.records, self.aside, self.computer, fp, holds)
        if done - self._kept.delivered and self._kept.records is not None:
            delivered = self._kept.delivered | done
            aside = clusters.keep_aside(self._kept.aside, None, self.computer, delivered)
            self._kept = replace(self._kept, delivered=delivered, aside=aside)
            self._records_changed()

    def _unpair(self, computer: str) -> None:
        if self.records is None or self._key is None or self._out():
            self._error = "this copy isn't paired: there is no one to unpair"
            self._changed()
            return
        member = self.records.work_out().member(computer)
        if member is None:
            self._error = f"{computer} isn't in this library's cluster"
            self._changed()
            return
        removal = self.records.removal(self._key, member.fingerprint, self._now_ms())
        added = self.records.add([removal])
        if not added.kept:  # past what the records keep (their caps): not made, said so
            why = added.refused[0].reason if added.refused else "it isn't kept"
            self._error = f"the removal of {member.name} couldn't be kept: {why}"
            self._changed()
            return
        self._kept = replace(self._kept, records=added.records)
        self._records_changed()

    def _now_ms(self) -> int:
        return round(self.clock.now().timestamp() * 1000)

    # ----- the music folder in sync (#179's engine slice), on the sync thread

    def _open_folder(self) -> None:
        """The folder's replica made once this copy is in its cluster (at start, or as a pairing
        ends): its sync files read, the journal attached, `batch.json` recovered, the claim looked
        at, then the probe and a scan."""
        root, records = self._root, self.records
        if (
            self.replica is not None
            or not isinstance(root, RootFolder)
            or records is None
            or not is_in(records, self.computer, self._fp)
            or self._loop is None
        ):
            return
        library = root.library()
        if not library:
            return
        found = folders.load(root.root, library, self._now_ms(), self._identity)
        reads = folders.Reads(self._index) if self._index is not None else None
        reader = self._reader = folders.Reader(root.root, self._look, reads=reads)
        files = transfer.DiskFiles(root.root)
        self._record_state, self._aside_file = found.record_file.state, found.aside_file
        self._listings_file = store.load_listings(root.root)
        writer = self._write_tags or folders.tag_writer(root.root, lambda: logs.iso(self._now_ms()))
        disk = self._disk = apply.Folder(
            root.root, read=reader.full, trash=self._trash, write_tags=writer,
            waiting=lambda s: files.waiting(s, r.transfers), claimed=self._holds,
        )  # fmt: skip
        source = transfer.DiskSource(
            root.root, lambda: r.record.rows if r.record is not None else {},
            lambda sha: folders.picture_of(root.root, sha),
        )  # fmt: skip
        index_dir = os.path.join(root.roots_base, root.index())
        part, span = self._sizes
        keeper = store.LogFiles(root.root)
        r = replica.Replica(
            library, self.computer.lower(), log_=found.log, keeper=keeper,
            clock=self.clock, disk=disk, files=files, source=source, record_=found.record,
            base=found.base, aside=found.aside,
            founder=records.founding.computer == self.computer.lower(),
            limit=transfer.rate_of(self.config.limit), paused=self.config.paused, part=part,
            span=span, name=lambda: self.config.name, names_=self._member_names,
            members=lambda: tuple(self._member_names()),
            save_record=self._save_record,
            save_base=lambda b: folders.save_base(root.root, library, b),
            save_aside=self._save_aside, drop_batch=disk.drop_batch,
            synced=lambda: roots.synced_log(index_dir),
            keep_synced=lambda identity: roots.keep_synced_log(index_dir, identity),
            history_=lambda e: journals.keep_history(root.root, e, self._history_on()),
            blobs=files.blobs, on_plan=self._on_plan, new_identity=self._identity,
            drop_log=keeper.drop, save_marks=keeper.save_marks,
        )  # fmt: skip
        r.kept = self._listings_file.kept.listings
        self._kept_listings = r.kept
        self.replica = r
        if self.journal is not None:
            me = self.computer.lower()
            self.journal.attach(
                r.log, r.keeper, me, record=r.record, save_record=self._journal_saved,
                look=self._saved_look, grew=lambda: self._later(self._grew),
                sharing=lambda: r.theirs,
                share=lambda p, name: claim.save(root.root, me, p.kind, self._now_ms(),
                                                 p.description, p.changes, name),
                whole=lambda p: _whole(root.root, p),
            )  # fmt: skip
        with self._rlock:
            r.recover(found.batch, reader, disk.leftover, disk.away, disk.mend, disk.spelling,
                      folders.Values(root.root).holds)  # fmt: skip
        self._look_at_claim()
        self._wake_r = asyncio.Event()
        self._folder_timer = self._loop.create_task(self._tick_folder())
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="sync folder")
        self._probe_wanted = self._scan_wanted = True
        self._kick()
        log.info("sync: %s opened, its log %s", root.root, r.log.own)

    @staticmethod
    def _identity() -> str:
        return str(uuid.uuid4())

    def _member_names(self) -> dict[str, str]:
        if self.records is None:
            return {}
        c = self.records.work_out()
        return {m.computer: m.name for m in c.members if m.computer != self.computer.lower()}

    def _holds(self) -> bool:
        """apply's `claimed`: this computer holds the folder's claim (A8.18), read each time."""
        root = self._root
        return isinstance(root, RootFolder) and claim.holds(root.root, self.computer.lower())

    def _save_record(self, rec: record.Record) -> bool:
        root = self._root
        assert isinstance(root, RootFolder)
        why = store.save_record(root.root, rec, self._record_state)
        if self.journal is not None:  # the journal's next save starts from it, written or not
            self.journal.taken(rec)
        if why:
            log.warning("sync: %s", why)
            return False
        self._record_state = store.OK
        return True

    def _save_aside(self, kept: asides.Aside) -> bool:
        root = self._root
        assert isinstance(root, RootFolder) and self._aside_file is not None
        why = store.save_aside(root.root, self._aside_file, kept)
        if why:
            log.warning("sync: %s", why)
            return False
        self._aside_file = replace(self._aside_file, kept=kept, state=store.OK)
        return True

    def _saved_look(self, path: str) -> Row | None:
        """The journal's read of a file a save wrote (on its thread, holding the lock): as the
        scan reads it (A8.12)."""
        reader = self._reader
        if reader is None:
            return None
        reader.wrote([path])  # a save wrote it: read whole again (L2 of the S9 review)
        return reader(path)

    def _journal_saved(self, rec: record.Record) -> None:
        """A save logged through the journal (on its thread, holding the lock): the record it
        brought up kept as this copy's."""
        r = self.replica
        if r is not None:
            r.keep_record(rec, defer=True)  # written with the next batch or minute (M7)

    def _on_plan(self, plan: record.Plan) -> None:
        """A fill's plan (A8.12), kept for the State's counts."""
        self._fill_plan = plan
        try:
            self.on_plan(plan)
        except Exception:
            log.exception("the fill's plan couldn't be handed to the comparison")

    def _call(self, fn: Callable[[replica.Replica], replica.Out]) -> None:
        """`fn` given the replica under the journal's lock, what it says carried out."""
        r = self.replica
        if r is None:
            return
        with self._rlock:
            out = fn(r)
        self._carry(out)

    def _carry(self, out: replica.Out) -> None:
        if self.net is not None:
            for link, items in out.send.items():
                assert isinstance(link, net.Link)
                self.net.send(link, items)
            for link in out.close:
                assert isinstance(link, net.Link)
                self.net.end(link, session.BROKEN)
        if out.scan:
            self._scan_wanted = True
        if out.batch or out.scan:
            self._kick()
        if self._wake_r is not None:
            self._wake_r.set()
        self._changed()

    def _pump(self) -> None:
        self._call(lambda r: r.pump())

    def _grew(self) -> None:
        """A save logged (the journal's `grew`): told to every copy, and its own batch made (the
        values it set written as any batch writes them)."""

        def grew(r: replica.Replica) -> replica.Out:
            r.due = True
            out = r.pump()
            out.batch = True
            return out

        self._call(grew)

    def _kick(self) -> None:
        """The folder's next job, when none runs: the probe, a scan, else a batch (A8.1: one at a
        time, on a thread of their own)."""
        r, root = self.replica, self._root
        if r is None or self._job or self._closed or not isinstance(root, RootFolder):
            return
        if self._probe_wanted:
            self._probe_wanted = False
            self._job = "probe"
            where = names.probe_dir(root.root)
            self._spawn(
                self._folder_job(lambda: names.probe(names.RealFs(where, root.root)), self._probed),
                "probing the music folder's names",
            )
        elif self._scan_wanted:
            self._scan_wanted = False
            founding = r.founding
            assert self._reader is not None
            reader: folders.Reader = self._reader
            others = tuple(self._member_names())
            self._job = "scan"
            self._spawn(self._folder_job(
                lambda: _scan(root, reader, founding, others, self._now_ms, self._held),
                self._scanned,
            ), "scanning the music folder")  # fmt: skip
        else:
            with self._rlock:
                begun = r.begin()
            if begun is None:
                return
            disk, values = self._disk, folders.Values(root.root)
            assert disk is not None and self._reader is not None
            looker: folders.Reader = self._reader
            made: list[replica.Batch] = []

            def work() -> replica.Done:
                """Worked out with no lock held (M7 of the S9 review: a save, or a message, never
                waits for it), then run."""
                worked = begun.work()
                with self._rlock:
                    made.append(r.planned(begun, worked))
                return made[0].run(disk, values.write, looker, looker.wrote,
                                   lambda p: _whole(root.root, p))  # fmt: skip

            self._job = "batch"
            self._spawn(self._folder_job(
                work,
                lambda done: self._ran(made[0], done),
                lambda: self._call(lambda r: r.failed(made[0] if made else None)),
            ), "applying a batch")  # fmt: skip

    async def _folder_job(
        self,
        work: Callable[[], Any],
        then: Callable[[Any], None],
        failed: Callable[[], None] = lambda: None,
    ) -> None:
        """`work` on the folder's thread, then `then` with what it gave; a `work` that raises is
        said, and `failed` told (a batch's: the replica plans again later, M3 of the S9
        review), never leaving the folder's jobs stuck."""
        assert self._loop is not None and self._worker is not None
        try:
            try:
                done = await self._loop.run_in_executor(self._worker, work)
            except Exception as e:
                self._failed("in the folder's job", e)
                if not self._closed:
                    failed()
                return
            if not self._closed:
                then(done)
        finally:
            self._job = ""
            if not self._closed:
                self._kick()

    def _probed(self, rule: names.Rule | None) -> None:
        if rule is not None:
            self._call(lambda r: r.allow(rule))

    def _scanned(self, scan: replica.Scan) -> None:
        root = self._root
        assert isinstance(root, RootFolder)
        whole = lambda p: _whole(root.root, p)  # noqa: E731
        self._call(lambda r: r.scanned(replace(scan, whole=whole)))

    def _ran(self, job: replica.Batch, done: replica.Done) -> None:
        self._call(lambda r: r.ran(job, done))
        self._colors()

    def _colors(self) -> None:
        """The members' colors the batches wrote (record.json's values), kept with the cluster
        in cluster.json (A8.19), each member's by its key."""
        r, records = self.replica, self.records
        if r is None or records is None:
            return
        view = records.work_out()
        wanted = dict(self._kept.member_unknown)
        for (scope, key), value in replica.written_values(r.record).items():
            m = view.member(key) if scope == merge.COLOR else None
            if m is not None and wanted.get(m.fingerprint, {}).get("colour") != value:
                wanted[m.fingerprint] = {**wanted.get(m.fingerprint, {}), "colour": value}
        if wanted != dict(self._kept.member_unknown):
            self._kept = replace(self._kept, member_unknown=wanted)
            self._save()
            self._changed()

    def _color_of(self) -> tuple[tuple[str, str], ...]:
        if self.records is None:
            return ()
        view = self.records.work_out()
        out = []
        for m in view.members:
            c = self._kept.member_unknown.get(m.fingerprint, {}).get("colour")
            if isinstance(c, str):
                out.append((m.computer, c))
        return tuple(out)

    async def _tick_folder(self) -> None:
        """The replica's deadlines (the transfers' asks, the speed limit), the claim looked at and
        listings.json kept at most once a minute, the log's marks and its drop each minute."""
        while not self._closed:
            r = self.replica
            d = r.deadline() if r is not None else None
            now = self.clock.monotonic()
            wait = 1.0 if d is None else max(0.0, min(1.0, d - now))
            assert self._wake_r is not None
            self._wake_r.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake_r.wait(), wait)
            try:
                if r is not None and d is not None and self.clock.monotonic() >= d:
                    self._pump()
                self._say_away()
                if self.clock.monotonic() >= self._claim_at:
                    self._look_at_claim()
                    self._keep_listings()
                    self._drop()
            except Exception as e:
                self._failed("in the folder's timer", e)

    def _look_at_claim(self) -> None:
        """The shared folder's claim read and acted on (A8.18): at the folder's opening, each
        minute, once its holder answers or its connection ends, and on Sync here. This computer's
        own, or taken, the folder is synced here; else it is another's, and its holder is asked."""
        r, root = self.replica, self._root
        if r is None or not isinstance(root, RootFolder):
            return
        self._claim_at = self.clock.monotonic() + claim.LOOK_EVERY
        if root.library() != r.library:  # a drive away: nothing read there, nor made in its place
            return
        me = self.computer.lower()
        found = claim.read_claim(root.root)
        theirs = found.claim.computer if found.claim is not None else ""
        what = claim.look(found, me, {*self._member_names(), me}, self._claim_answer,
                          again=self._claim_broken, force=self._force)  # fmt: skip
        self._claim_broken = found.state == claim.BROKEN
        asked, self._force, was = not self._force, False, r.theirs
        if what == claim.MINE and found.claim is not None:
            self._claim_id = found.claim.id or claim.take(root.root, me)  # its own, after a crash
        elif what == claim.TAKE and (held := claim.take(root.root, me, self._claim_id)):
            with self._rlock:
                if r.record is not None and r.record.computer != me:
                    r.keep_record(claim.handed(r.record, me))
                    r.keep_synced(r.record.log)
                r.claimed = True
            what, self._claim_id = claim.MINE, held
            if asked and theirs in self._member_names():
                self._took_from = theirs
                log.info("sync: %s syncs this folder no longer: taken", theirs)
        r.theirs = what != claim.MINE
        if r.theirs:
            self._claim_id = self._took_from = ""
            if theirs != self._claimed_by:
                self._alone_since = None
            self._claimed_by = theirs
            self._ask_holder(theirs)
        else:
            self._claimed_by, self._claim_answer = "", None
            self._claim_away, self._alone_since = False, None
        if was and not r.theirs:
            self._scan_wanted = r.due = True
            self._kick()
        self._changed()

    def _ask_holder(self, computer: str) -> None:
        """The holder of the folder's claim asked whether it syncs the folder under it, over its
        connection, when `computer` is it and it hasn't answered for this claim."""
        root = self._root
        if not computer or computer != self._claimed_by or not isinstance(root, RootFolder):
            return
        found, link = claim.read_claim(root.root).claim, self._sync_links.get(computer)
        if found is None or found.computer != computer or link is None or self.net is None:
            return
        if self._claim_answer is None or self._claim_answer.id != found.id:
            self.net.send(link, [claim.ask(found.id)])

    def _claim_said(self, link: net.Link, message: Mapping[str, Any]) -> None:
        """A question of this computer's claim answered, or the holder's answer taken."""
        assert self.net is not None
        if message["type"] == claim.ASK:
            own = claim.asked(message)
            if own is None:
                self.net.end(link, session.BROKEN)
                return
            self.net.send(link, [claim.said(own, self._syncs_under(own))])
            return
        answer = claim.answered(message)
        if answer is None:
            self.net.end(link, session.BROKEN)
        elif self._claimed_by and self._sync_links.get(self._claimed_by) is link:
            self._claim_answer, self._claim_away, self._alone_since = answer, False, None
            self._look_at_claim()

    def _syncs_under(self, own: str) -> bool:
        """Whether this computer syncs its folder under the claim `own` now: its folder there (a
        drive pulled out may be in the computer that asks) and its claim.json that claim."""
        r, root = self.replica, self._root
        if not own or own != self._claim_id or r is None or r.theirs:
            return False
        assert isinstance(root, RootFolder)
        return claim.read_claim(root.root).claim == claim.Claim(self.computer.lower(), own)

    def _holder_gone(self, link: net.Link) -> None:
        """A connection ended: the claim's holder's, its answer holds no longer, and the claim is
        looked at now (it let go of it, when its library closed)."""
        gone = [c for c, other in self._sync_links.items() if other is link]
        for c in gone:
            del self._sync_links[c]
        if self._claimed_by in gone:
            self._claim_answer = None
            self._look_at_claim()

    def _say_away(self) -> None:
        """The claim's holder without a connection here for AWAY_AFTER: said (R20.20); the claim
        is left as it is."""
        away = False
        if self._claimed_by and self._claim_answer is None:
            now = self.clock.monotonic()
            if self._alone_since is None:
                self._alone_since = now
            away = now - self._alone_since >= claim.AWAY_AFTER
        if away != self._claim_away:
            self._claim_away = away
            self._changed()

    def _drop(self) -> None:
        """Each minute: the log's marks kept where they changed, and the drop rule run, the merge
        base moved forward over what it drops (A8.10, decision 3 of Dec 12): DROP_MANY entries at
        least, or once an hour any (M7 of the S9 review: each drop writes the base whole)."""
        now = self.clock.monotonic()
        hourly = now >= self._drop_at
        if hourly:
            self._drop_at = now + DROP_EVERY

        def drop(r: replica.Replica) -> replica.Out:
            r.keep_marks()
            if r.unwritten and r.write_record():  # record.json written at last: batches go on
                r.due = True
            return r.drop(1 if hourly else DROP_MANY)

        self._call(drop)

    def _keep_listings(self) -> None:
        """listings.json written when the listings changed, at most once a minute (A8.11)."""
        r, root = self.replica, self._root
        if r is None or not isinstance(root, RootFolder) or self._listings_file is None:
            return
        if r.kept == self._kept_listings:
            return
        why = store.save_listings(root.root, self._listings_file, list(r.kept))
        if why:
            log.warning("sync: %s", why)
            return
        self._kept_listings = r.kept
        self._listings_file = store.load_listings(root.root)

    def _leave_folder(self) -> None:
        """This copy out of its cluster (R20.12): its side of the folder closed, so that nothing
        more is logged, scanned for sync or applied, and the listings still waiting for a choice
        kept and shown (`State.left`), as listings.json has them after a restart."""
        root = self._root
        if not isinstance(root, RootFolder):
            return
        if self.replica is not None:
            self._keep_listings()
            self._close_folder()
            self.replica, self._worker, self._folder_timer = None, None, None
            self._claimed_by, self._claim_away = "", False
            self._listings_file = None
        if self._listings_file is None:
            self._listings_file = store.load_listings(root.root)
            self._left = self._listings_file.kept.listings

    def settle_left(self, listing: str) -> None:
        """A choice made once out of the cluster, which changed this folder alone (R20.12): its
        listing taken off listings.json. Any thread."""

        def go() -> None:
            root, found = self._root, self._listings_file
            if not self._out() or found is None or not isinstance(root, RootFolder):
                return
            left = tuple(x for x in self._left if x.id != listing)
            why = store.save_listings(root.root, found, list(left))
            if why:
                log.warning("sync: %s", why)
                return
            self._left, self._listings_file = left, store.load_listings(root.root)
            self._changed()

        self._later(go)

    def _close_folder(self) -> None:
        r = self.replica
        if r is not None:
            with self._rlock:
                r.write_record()  # a save's record, kept for the minute, written now
        if self.journal is not None:
            self.journal.detach()
        if self._folder_timer is not None:
            self._folder_timer.cancel()
        # the claim let go of (A8.18): a batch still running stops before its next step
        if self._claim_id and isinstance(self._root, RootFolder):
            claim.release(self._root.root, self.computer.lower(), self._claim_id)
            self._claim_id = ""
        if self._worker is not None:
            self._worker.shutdown(wait=False, cancel_futures=True)

    # ----- what the app calls for the folder (any thread)

    def scan(self) -> None:
        """The app's scan of the folder ended (or a change was seen): sync scans it too."""

        def go() -> None:
            self._scan_wanted = True
            self._kick()

        self._later(go)

    def retry(self, paths: Iterable[str] = ()) -> None:
        """Retry (R20.23): the songs set aside tried again, those at `paths` (none: all)."""
        paths = tuple(paths)

        def go() -> None:
            with self._rlock:
                if self.replica is not None:
                    self.replica.retry_now(asides.RETRY, paths)
            self._kick()

        self._later(go)

    def holds(self, songs: Iterable[tuple[str, str | None]]) -> list[Row]:
        """Those of `songs` (path and hash) this copy holds, as its record has them, each with its
        whole hash: what Keep them sends back, and Send to every computer (R20.16, R20.14). Any
        thread but the sync thread: their files are read."""
        with self._rlock:
            r = self.replica
            rows = dict(r.record.rows) if r is not None and r.record is not None else {}
        wanted = {h for _, h in songs if h is not None}
        root = self._root.root if isinstance(self._root, RootFolder) else ""
        found = [x for x in rows.values() if x.ident in wanted]
        return [x if x.sha256 else replace(x, sha256=_whole(root, x.path)) for x in found]

    def renames(self, paths: Iterable[str]) -> tuple[dict[str, str], dict[str, str]]:
        """Rename everywhere (R20.17): each of `paths` to the name every copy can make, and the
        hash of each, from the library as the latest batch worked it out."""
        with self._rlock:
            return self.replica.renames(paths) if self.replica is not None else ({}, {})

    def took(self, taken: Mapping[str, bool]) -> None:
        """The dismissals Needs attention has taken (R20.24, `State.folder.dismissals`)."""

        def go() -> None:
            with self._rlock:
                if self.replica is not None:
                    self.replica.dismissals_taken(taken)
            self._changed()

        self._later(go)

    def stopped_playing(self, path: str) -> None:
        """A song stopped playing (A8.17): its changes set aside tried again."""

        def go() -> None:
            with self._rlock:
                if self.replica is not None:
                    self.replica.retry_now(asides.STOPPED, (path,))
            self._kick()

        self._later(go)

    def set_paused(self, paused: bool) -> None:
        """Pause sync and Resume (R20.19): nothing asked, asks answered `none`; files kept."""
        self.config = replace(self.config, paused=paused)
        self._later(lambda: self._call(lambda r: r.set_paused(paused)))

    def set_limit(self, mb_per_s: float | None) -> None:
        """The speed limit (R20.19): Off (None), or MB/s, over everything sent and received."""
        self.config = replace(self.config, limit=mb_per_s)
        self._later(lambda: self._call(lambda r: r.set_limit(transfer.rate_of(mb_per_s))))

    def sync_from_here(self) -> None:
        """Sync from this computer (A8.18): the shared folder's claim taken at once."""

        def go() -> None:
            self._force = True
            self._look_at_claim()

        self._later(go)

    # ----- pairing, on the sync thread

    def _can_pair(self) -> str:
        """Why this copy can't pair now ("" when it can): no music folder, no key, sync off, or
        a cluster.json it may not write."""
        if self._root is None:
            return "no music folder is open"
        if self._key is None or self.net is None:
            return self._key_error or "sync isn't running"
        if self.peers is None or not self.peers.on:
            return "sync is off"
        if not self._file.writable:
            return self._file.detail or "cluster.json can't be written"
        return ""

    def _pairing_for(self, address: str) -> pairing.Pairing | None:
        """A listener's Pairing for a call from `address`, with this computer's Requests; None
        (the call refused, "not pairing") while this copy can't pair."""
        if self._can_pair() or self.net is None:
            return None
        return pairing.Pairing(
            self.net.me, self.clock, self._facts, lambda: self.records,
            requests=self.requests, address=address, random=self._random,
        )  # fmt: skip

    def _facts(self) -> pairing.Facts:
        """This copy's facts, gathered when both confirmed (A8.8); what can't be asked is said
        so that it pairs nothing wrongly: not empty, no room, a size that can't be read."""
        root = self._root
        assert root is not None
        try:
            empty = root.empty()
        except OSError as e:
            log.warning("whether %s is empty couldn't be told: %s", root.root, e)
            empty = False
        try:
            disk, free = root.disk()
        except OSError as e:
            log.warning("%s's free space couldn't be asked: %s", root.root, e)
            disk, free = 0, 0
        size = root.size()
        if size is None:  # said as too large for any disk: an empty newcomer won't take it
            size = pairing.UNKNOWN_SIZE
        return facts_of(
            self.records, self.computer, self._fp, root.library(), empty, size, disk, free,
            root.songs(),
        )  # fmt: skip

    def _begun(self, link: net.Link) -> None:
        """A `pair` connection handed to its pairing: the panel's own call, a request shown, or
        the picked computer's call back kept in the panel's place (its own call dropped)."""
        p = _pairing_of(link)
        if p is None:
            return
        self._act(lambda q: q.forget(link))
        if link.calling:
            if self._panel is not None and self._panel.p is p:
                self._panel.link = link
        elif p.ended is None and p.shown and p.instead and self._panel is not None:
            own = self._panel
            own.p.drop(pairing.CROSSED)
            self._poke(own)
            self._panel = _Open(p, True, own.name, own.address, link)
        elif p.ended is None and p.shown:
            self._request = _Open(p, False, "", pairing.host_of(link.address), link)
        self._changed()

    def _drop_request(self, dropped: pairing.Request | None) -> None:
        """A request from elsewhere replaced (Find computers, or a pick here): its pairing ends,
        its caller told "busy"."""
        if dropped is not None and self._request is not None:
            self._request.p.drop(pairing.BUSY)
            self._poke(self._request)
            self._request = None

    def _poke(self, o: _Open) -> None:
        if o.link is not None and self.net is not None:
            self.net.poke(o.link)

    def _answer(self, choice: str, serial: int | None = None) -> None:
        if serial is None:
            o = self._panel if self._panel is not None else self._request
        else:
            o = next((x for x in (self._panel, self._request) if x and x.serial == serial), None)
        if o is None:
            return
        if choice == PAIR:
            o.p.pair()
        elif choice == COMBINE:
            o.p.combine()
        elif choice in (CANCEL, CLOSE):
            o.p.cancel()
        self._poke(o)
        if choice == CLOSE:
            if o is self._panel:
                self._panel = None
                self.requests.pick(None)
            else:
                self._request = None
        self._changed()

    async def _pair(self, key: str, again: bool) -> None:
        why = self._can_pair()
        if why:
            self._error = f"pairing can't start: {why}"
            self._changed()
            return
        assert self.net is not None
        self._renew_if_out()  # Pair pressed: a key put out is made new now (decision 4, A8.4)
        self._pairs += 1
        mine = self._pairs  # a later Pair, pressed while this one searched, takes its place
        fp = key.lower()
        if self._panel is not None:
            self._answer(CLOSE)
        self.requests.reset()  # Pair pressed here starts the back-off over (A8.8)
        name, address, computer = "", "", None
        target: tuple[str, int] | None = None
        if again:
            refusal = next((r for r in self._refusals() if r.fingerprint == fp), None)
            computer = refusal.computer if refusal is not None else None
            name = self.names.get(computer or "", "") or (computer or "")
            heard = await self._heard_by(fp)
            if mine != self._pairs:
                return
            if heard is not None:
                target = (heard.host, heard.port)
            elif refusal is not None and refusal.address:
                target = (pairing.host_of(refusal.address), self.net.port or self.config.port)
        else:
            heard = next((a for a in self._answers.values() if a.key.lower() == fp), None)
            if heard is not None:
                name, target = heard.name, (heard.host, heard.port)
                address = pairing.Answer(
                    heard.name, heard.host, heard.port, fp, heard.added
                ).address
        if not name:  # no longer among those found: named by its key if the cluster knows it
            view = self.records.work_out() if self.records is not None else None
            held = view.member_by_key(fp) if view is not None else None
            name = held.name if held is not None else pairing.UNNAMED
        if self._panel is not None:
            self._answer(CLOSE)
        p = pairing.Pairing(
            self.net.me, self.clock, self._facts, lambda: self.records,
            again=computer, random=self._random,
        )  # fmt: skip
        self._panel = _Open(p, True, name, address)
        self._drop_request(self.requests.pick(fp))
        if target is None:
            p.drop(session.LOST)  # "Couldn't reach Laptop. Press Find computers there."
        else:
            self.net.pair(target, p, fp, lambda: self._unreached(p))
        self._changed()

    def _refusals(self) -> tuple[peers.Refusal, ...]:
        return self.peers.snapshot().refusals if self.peers is not None else ()

    async def _heard_by(self, fp: str) -> pairing.Answer | None:
        """Pair again's search (A8.8): the computers heard asked their names, as Find computers
        asks them, until the refused key answers or every one has, AGAIN_S at most; Find computers
        left as it was (off, it is turned off again once the search ends)."""
        was = self._finding
        if not was:
            self._finding = True
            self._asked.clear()
            self._answers.clear()
        self._ask_heard()
        end = self.clock.monotonic() + AGAIN_S
        try:
            while True:
                found = next((a for a in self._answers.values() if a.key.lower() == fp), None)
                if found is not None or self._asking == 0 or self.clock.monotonic() >= end:
                    return found
                await asyncio.sleep(0.05)
        finally:
            if not was:
                self._finding = False
                self._asked.clear()
                self._changed()

    def _unreached(self, p: pairing.Pairing) -> None:
        p.drop(session.LOST)
        self._changed()

    def _renew_if_out(self) -> None:
        """A new key before pairing again, when this computer's records remove or replace its key
        (A8.4, A8.9): the old one set aside, the edge's identity changed."""
        if self._key is None or self.net is None or not needs_new_key(self.records, self._fp):
            return
        try:
            found = store.renew_key(self.folder, self._key, new_key=self._new_key)
            server = net.server_context(self.folder, found.key)
        except (store.KeyStoreError, OSError, ValueError) as e:
            self._key_error = f"a new key couldn't be made: {e}"
            log.warning("sync: %s", self._key_error)
            return
        self._key, self._fingerprint = found.key, keys.fingerprint(found.key.public)
        self.net.set_identity(replace(self.net.me, key=found.key), server)
        self._act(lambda q: q.set_owed(self._owed(), self._out()))
        self._changed()

    def _may_send(self, link: net.Link) -> bool:
        p = _pairing_of(link)
        return p is None or self._keep(p)

    def _keep(self, p: pairing.Pairing) -> bool:
        """What a pairing holds, kept before the step that says it (A8.8): the introducer's records
        before it sends them, the newcomer's before its `joined`. An empty folder, or one
        combining, takes the library id last, once its records and its mark are written, and those
        are put back as they were when it can't (the folder no longer empty), so a pairing that
        ends changes nothing. False, the pairing ended (`unkept`), when it can't be kept."""
        held, root = p.records, self._root
        if held is None or root is None:
            return True
        fills = ""
        if p.introducing:
            mine = self.records
            new = mine.merge(held) if mine is not None and mine.cluster == held.cluster else held
        elif p.stage is pairing.Stage.PAIRED and p.outcome is not None:
            if p.outcome.takes and root.held_elsewhere(p.outcome.library):
                p.unkept("another folder here holds that library", pairing.HELD_HERE)
                return False
            fills = (
                p.outcome.library if p.outcome.takes and p.outcome.library != root.library() else ""
            )
            new = held
        else:
            return True
        # the cluster it leaves (joining another, or founding anew out of its old one) kept aside
        # for the removals it signed there, until delivered (A8.9)
        aside = clusters.keep_aside(self._kept.aside, p.aside, self.computer, self._kept.delivered)
        if (
            not fills
            and self._kept.records is not None
            and new.fingerprints == self._kept.records.fingerprints
        ):
            return True
        before = (self._marks, self._kept, self._file)
        marks_path, cluster_path = store.folders_path(self.folder), store.cluster_path(root.root)
        marks_bytes, cluster_bytes = store.read_bytes(marks_path), store.read_bytes(cluster_path)
        # the marks as the file has them now (another MusiKata may have paired a folder since this
        # one read them), with this cluster's: its index's key once the id is taken
        on_disk = store.load_folders(self.folder)
        marks = {**on_disk, new.cluster: fills or root.index()}
        if marks != on_disk and not store.save_folders(self.folder, marks):
            p.unkept("sync-folders.json couldn't be written")
            self._problem = "sync-folders.json couldn't be written"
            return False
        self._marks = marks
        kept = replace(self._kept, records=new, notice=None, closed=False, aside=aside)
        why = problem = store.set_aside_cluster(root.root) if self._foreign else ""
        why = problem = why or store.save_cluster(root.root, kept, self._file.state)
        combining = p.outcome is not None and p.outcome.combines
        if not why and fills and not root.adopt(fills, combining):  # the id taken last
            why = "this folder isn't empty now"
        if why:
            # put back as they were, so a pairing that ends changes nothing (A8.8)
            if not store.put_back(marks_path, marks_bytes):
                log.warning("sync-folders.json couldn't be put back as it was")
            if not store.put_back(cluster_path, cluster_bytes):
                log.warning("cluster.json couldn't be put back as it was")
            self._marks, self._kept, self._file = before
            p.unkept(why)
            self._problem = problem
            return False
        self._file, self._kept, self._problem = store.ClusterFile(kept, store.OK), kept, ""
        self._foreign = False
        self._records_changed(saved=True)
        return True

    def _pairing_closed(self, link: net.Link) -> None:
        """A pairing's connection closed: what it learned of this computer's key kept (A8.9)."""
        p = _pairing_of(link)
        if p is None:
            return
        self._keep(p)
        learned, mine = p.learned, self.records
        if learned is not None and mine is not None and learned.cluster == mine.cluster:
            merged = mine.merge(learned)
            if merged.fingerprints != mine.fingerprints:
                self._kept = replace(self._kept, records=merged)
                self._records_changed()
        if self._request is not None and self._request.p is p and not self._request.p.pressed:
            said = shown(p, False, self._request.address)
            if not said.lines:  # never answered here: its dialog closes without a word
                self._request = None
        if self._panel is not None and self._panel.p is p and p.stage is pairing.Stage.ENDED:
            said = shown(p, True, self._panel.address, self._panel.name)
            if not said.lines:  # a side that never pressed Pair closes without a word (R20.10)
                self._panel = None
                self.requests.pick(None)
        self._changed()

    def _shown(self) -> tuple[Shown | None, Shown | None, Standing | None, Notice | None]:
        """The panel, the request, the cluster and the notice, for the State."""
        view = self.records.work_out() if self.records is not None else None
        panel = request = None
        if self._panel is not None:
            o = self._panel
            panel = shown(o.p, True, o.address, o.name, view, o.serial)
        if self._request is not None:
            o = self._request
            request = shown(o.p, False, o.address, o.name, view, o.serial)
        standing = None
        if self.records is not None or self._problem:
            standing = Standing(
                is_paired(self.records, self.computer, self._fp),
                members_of(self.records, self.computer),
                len(self._owed()),
                self._problem,
            )
        notice = None
        if self._out() and self._kept.notice is not None:
            assert self.records is not None
            n = self.records.work_out().notice(self._fp, self.computer)
            if n is not None:
                line, detail = notice_texts(n, self._zone)
                notice = Notice(n.kind, line, detail, self._kept.closed)
        return panel, request, standing, notice

    def _changed(self) -> None:
        """A change: one State made for every change made by the time the loop gets to it."""
        if self._loop is None:
            return
        self._ask_heard()
        if self._publishing:
            return
        self._publishing = True
        self._loop.call_soon(self._publish)

    def _folder_shown(self) -> replica.Shown | None:
        r = self.replica
        if r is None:
            return None
        try:
            with self._rlock:
                return r.shown()
        except Exception as e:
            log.exception("sync's folder couldn't be shown")
            self._error = f"showing the folder: {type(e).__name__}: {e}"
            return None

    def _publish(self) -> None:
        self._publishing = False
        try:
            snapshot = self.peers.snapshot() if self.peers is not None else self._empty()
        except Exception as e:
            log.exception("sync's snapshot failed")
            self._error = f"the snapshot: {type(e).__name__}: {e}"
            snapshot = self._empty()
        try:
            shown = self._shown()
        except Exception as e:  # the dialogs and the notice left out; the rest still shown
            log.exception("sync's pairing and notice couldn't be shown")
            self._error = f"showing the pairing: {type(e).__name__}: {e}"
            shown = (None, None, None, None)
        edge = self.net
        folder_shown = self._folder_shown()
        state = State(
            snapshot,
            edge.port if edge is not None else None,
            self._key_error,
            edge.mdns_error if edge is not None else "",
            self._help,
            self._fingerprint,
            self._error,
            tuple((h, p, why) for (h, p), why in self._bad.items()),
            self._public.public,
            self._public.reason,
            self._finding,
            self._found(),
            self._asking,
            *shown,
            self._root.index() if self._root is not None else "",
            folder_shown,
            self._color_of(),
            self._claimed_by,
            self._claim_away,
            self._took_from,
            *states_of(folder_shown, snapshot, self._claimed_by, self.config.paused),
            self._left if self._out() else (),
        )
        with self._lock:
            self._state = state
        try:
            self.on_state(state)
        except Exception:  # the app's own; sync carries on
            log.exception("sync's state couldn't be handed to the app")


def states_of(
    shown: replica.Shown | None, snapshot: peers.Snapshot, claimed_by: str, paused: bool
) -> tuple[tuple[tuple[str, str], ...], str]:
    """Each member's state and the folder's, from the folder's side and peers' copies (A8.19)."""
    if shown is None:
        return (), ""
    lines = {x.computer: x for x in shown.lines}
    copies = tuple(
        (c.computer, replica.copy_state(
            lines.get(c.computer), online=c.presence is peers.Presence.ONLINE, paused=paused,
            clock_off=c.clock_off, newer=c.newer_format,
        ))
        for c in snapshot.copies
    )  # fmt: skip
    reachable = any(c.presence is peers.Presence.ONLINE for c in snapshot.copies)
    return copies, replica.folder_state(shown, claimed_by=claimed_by, reachable=reachable)


def _whole(root: str, path: str) -> str | None:
    """A file's whole hash (on the folder's thread), None when it can't be read."""
    try:
        return scanner.whole_hash(scanner.full_path(root, path))
    except OSError:
        return None


def _scan(
    root: RootFolder,
    read: Callable[[str], Row | None],
    founding: bool,
    others: Iterable[str],
    now_ms: Callable[[], int],
    held: Callable[[], Collection[str]] = tuple,
) -> replica.Scan:
    """Sync's scan of the folder, on the folder's thread (A8.12): when it began, every file the
    scan doesn't skip as rows (each song's whole hash worked out when it founds the library), the
    folders a .musikataignore keeps out (R2.11.1) and the links that lead nowhere (R2.10), whose
    songs it logs nothing of, the songs R2.10.1's question holds (`held`, the app's), and each
    sharer's saves (A8.18)."""
    started = now_ms()
    tree = scanner.Tree()
    rows = folders.scan_rows(root.root, root.skip, read, tree)
    if isinstance(read, folders.Reader):
        read.scanned(rows)  # its reads kept in the index, for a restart (A8.12)
    if founding:
        rows = {p: r if r.sha256 else replace(r, sha256=_whole(root.root, p))
                for p, r in rows.items()}  # fmt: skip
    saves = {}
    for c in others:
        if os.path.exists(claim.shared_path(root.root, c)):
            saves[c] = claim.read_saves(root.root, c)
    excluded = scanner.ignored_folders(root.root, root.skip)
    return replica.Scan(started, rows, held=tuple(held()), unreachable=sorted(tree.unreachable),
                        excluded=excluded, saves=saves,
                        settings=journals.settings_of(root.root) if founding else {})  # fmt: skip


def _settle[T](future: asyncio.Future[T], value: T) -> None:
    if not future.done():
        future.set_result(value)
