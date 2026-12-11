"""Each copy's state as the Sync page shows it, and the port's (A8.6, R20.3, R20.4, R20.12): a
state machine with no socket, thread or clock of its own, like `session`. The edge (`sync.net`)
tells it what happened, as plain calls; each call gives the actions to take, and `snapshot` gives
what the app shows. The clock is passed in.

    peers = Peers(me, members, clock, port=22718, instance="3f9a…")
    act(peers.turn_on())                 # Listen(22718)
    act(peers.bound(22718))              # Announce(22718, "3f9a…")
    act(peers.heard("5b1c…"))            # Connect(Instance("5b1c…")), at once
    act(peers.opened(target, conn))      # the connection's session starts
    act(peers.event(conn, ready))        # a session's events, as they come
    act(peers.tick())                    # at peers.deadline: the tries due, a sleep seen

What it keeps:

- **The port:** off; opening (asked to listen); listening, and announced; in use by another app, or
  refused for another reason, tried again on the same port every minute and never on another
  (R20.4). Turning sync off closes it and takes the announcement back.
- **Targets,** what it connects to: an instance heard announcing (A8.5), and an address added. A
  target is tried at once, then after 5 seconds, doubling to 5 minutes, while it can't be reached
  and its copy isn't online by another connection. One that turns out to be this computer, or a
  computer not of the cluster, isn't tried again; an instance gone isn't either.
- **Copies,** the cluster's other members: Online while a connection to it is ready, else "Last
  seen" at the last thing heard from it; connecting or reconnecting (and in how long) on the target
  it was last reached on; its clock's offset and whether it is off (further apart than 5 minutes:
  its sync pauses, as it waits until the first comparison); a newer log format (R20.13); a new key
  (R20.12); and whether a firewall may be blocking it (its target failing three tries in a row).
- **Two connections to one copy:** the one the lower computer id made is kept (`session.kept`, ids
  compared exactly as written), so both sides drop the same one.
- **A sleep or a network change:** the monotonic clock jumping past a tick by 30 seconds or more,
  or the UTC clock running that far ahead of it (some systems' monotonic clock stops while they
  sleep), or the network's change fed in: every connection is dropped and every target tried again
  at once.
- **Never reached:** this computer's flag from the shared settings, cleared by the first connection
  accepted (A8.7), with an action to save it.

The texts the Sync page builds its lines from are plain functions below: "Last seen Dec 9", "3 hours
off", "Port 22718 is in use by another app", "This computer: 192.168.1.20:22718"."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from enum import Enum

from musikata_core.clock import Clock
from musikata_core.sync import session
from musikata_core.sync.session import ClockCompared, Closed, Event, Ready

PORT = 22718  # sync's port, TCP (A8.6)
FIRST_WAIT = 5.0  # seconds before a target is tried again after its first failure
MOST_WAIT = 300.0  # the wait doubles up to 5 minutes
PORT_RETRY = 60.0  # seconds between tries of a port in use, the same port
TICK = 5.0  # the longest `deadline` lets pass while sync is on
SLEEP_GAP = 30.0  # a gap past a tick this long means the computer slept
BLOCKED_AFTER = 3  # failures in a row before a firewall may be blocking a copy

# why peers drops a connection
SYNC_OFF = "sync off"
OTHER_KEPT = "the other connection kept"
SLEPT = "slept"
NETWORK = "network changed"
UNPAIRED = "unpaired"
STALE = "tried again"  # a connection asked for before its target was tried again

_NOT_OURS = frozenset({session.NOT_IN_CLUSTER, session.REMOVED, session.ANOTHER_LIBRARY})


# ---------- targets and actions


@dataclass(frozen=True)
class Instance:
    """A MusiKata heard announcing on the local network, by its instance name (A8.5)."""

    name: str


@dataclass(frozen=True)
class Address:
    """An address added (Add by address…, A8.5)."""

    host: str
    port: int


Target = Instance | Address


@dataclass(frozen=True)
class Listen:
    port: int


@dataclass(frozen=True)
class StopListening:
    pass


@dataclass(frozen=True)
class Announce:
    port: int
    instance: str


@dataclass(frozen=True)
class Unannounce:
    pass


@dataclass(frozen=True)
class Connect:
    """Call this target with a `sync` session; the edge answers `opened` or `failed` with the
    attempt's number."""

    attempt: int
    target: Target


@dataclass(frozen=True)
class Drop:
    """Close this connection (its session's `close`, with the reason)."""

    conn: object
    reason: str


@dataclass(frozen=True)
class SaveReached:
    """This computer was reached: clear "never reached" in the shared settings (A8.7)."""


Action = Listen | StopListening | Announce | Unannounce | Connect | Drop | SaveReached


# ---------- states


class PortState(Enum):
    OFF = "off"
    OPENING = "opening"
    LISTENING = "listening"
    IN_USE = "in use"
    REFUSED = "refused"


class Try(Enum):
    """Where a target stands."""

    DUE = "due"  # to be tried at its time
    TRYING = "trying"  # a connection asked for, not yet ready
    REACHED = "reached"  # its connection is ready
    MINE = "this computer"
    NOT_OURS = "not ours"  # a computer not of the cluster, or of another library


class Presence(Enum):
    """A copy's line: online, a connection to it under way, a try to come, or nothing to try."""

    ONLINE = "online"
    CONNECTING = "connecting"
    RECONNECTING = "reconnecting"
    AWAY = "away"


@dataclass(frozen=True)
class Port:
    state: PortState
    number: int
    detail: str = ""  # why it was refused, as the system said


@dataclass(frozen=True)
class TargetState:
    target: Target
    state: Try
    computer: str | None  # the copy it was last reached as
    failures: int
    retry_in: float | None  # seconds until its next try, when one is due
    blocked: bool


@dataclass(frozen=True)
class Copy:
    computer: str
    name: str
    presence: Presence
    last_seen: datetime | None  # UTC; None while never seen
    retry_in: float | None  # seconds until the next try, reconnecting
    offset_ms: int | None  # its clock less this one's, while online and compared
    clock_off: bool  # compared, and further apart than 5 minutes: its line says so
    clock_ok: bool  # online and compared within 5 minutes: until then its sync waits (A8.6)
    newer_format: bool
    new_key: bool
    blocked: bool  # a firewall may be blocking it


@dataclass(frozen=True)
class Snapshot:
    on: bool
    port: Port
    address: str  # "This computer: 192.168.1.20:22718"
    never_reached: bool
    copies: tuple[Copy, ...]  # the cluster's other members, by name
    targets: tuple[TargetState, ...]

    @property
    def any_online(self) -> bool:
        return any(c.presence is Presence.ONLINE for c in self.copies)


# ---------- pure functions


def wait_after(failures: int) -> float:
    """Seconds before the next try after this many failures in a row: none before the first try,
    then 5 seconds, doubling to 5 minutes."""
    if failures <= 0:
        return 0.0
    return min(FIRST_WAIT * 2.0 ** min(failures - 1, 16), MOST_WAIT)


def slept(mono_gap: float, wall_gap: float) -> bool:
    """Whether a gap between two looks at the clocks means the computer slept: the monotonic clock
    jumped, or the UTC clock ran ahead of it (a monotonic clock that stops while asleep). A UTC
    clock set back is no sleep."""
    return mono_gap - TICK >= SLEEP_GAP or wall_gap - mono_gap >= SLEEP_GAP


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _clock_text(when: datetime) -> str:
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


def last_seen_text(when: datetime | None, now: datetime, zone: tzinfo | None = None) -> str:
    """A copy not online, by the day it was last seen in this computer's zone (`zone`; None, the
    system's): today's time ("Last seen 2:45 PM"), "Last seen yesterday", a day of this year ("Last
    seen Dec 9"), of another ("Last seen Dec 9, 2025"); "Not seen yet" when never. The month's names
    are English whatever the system's locale, as the rest of the app's text is."""
    if when is None:
        return "Not seen yet"
    local, today = when.astimezone(zone), now.astimezone(zone)
    if local.date() == today.date():
        return f"Last seen {_clock_text(local)}"
    if local.date() == (today - timedelta(days=1)).date():
        return "Last seen yesterday"
    day = f"{_MONTHS[local.month - 1]} {local.day}"
    return f"Last seen {day}" if local.year == today.year else f"Last seen {day}, {local.year}"


def off_by_text(offset_ms: int) -> str:
    """How far apart two clocks are, either way, rounded: minutes under an hour, hours under two
    days, else days ("3 hours off")."""
    minutes = round(abs(offset_ms) / 60_000)
    if minutes < 60:
        n, unit = minutes, "minute"
    elif minutes < 48 * 60:
        n, unit = round(minutes / 60), "hour"
    else:
        n, unit = round(minutes / 1440), "day"
    return f"{n} {unit}{'' if n == 1 else 's'} off"


def clock_off_text(name: str, offset_ms: int) -> str:
    """A copy's line when its clock is off (R20.4): "Laptop's clock is 3 hours off"."""
    return f"{name}'s clock is {off_by_text(offset_ms)}"


def newer_format_text(name: str) -> str:
    """A copy writing a newer log format (R20.13): its line, and the card's tooltip (R20.7)."""
    return f"{name} has a newer version. Update here to keep syncing."


def new_key_text(name: str) -> str:
    """A known computer with a new key (R20.12)."""
    return f"{name} has a new key. Pair it again."


def port_text(port: Port) -> str:
    """The port's line on the Sync page when it can't be opened (R20.4), else ""."""
    if port.state is PortState.IN_USE:
        return f"Port {port.number} is in use by another app"
    if port.state is PortState.REFUSED:
        why = f": {port.detail}" if port.detail else ""
        return f"Port {port.number} can't be opened{why}"
    return ""


_HOME_V4 = tuple(
    ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
_ULA = ipaddress.IPv6Network("fc00::/7")


def _rank(address: str) -> tuple[int, ipaddress.IPv4Address | ipaddress.IPv6Address] | None:
    """How good an address is to type on another computer, lower first; None for one not worth
    showing (not an address, loopback, link-local, unspecified, multicast)."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return None
    if ip.version == 4:
        return (0 if any(ip in n for n in _HOME_V4) else 1), ip
    return (2 if ip in _ULA else 3), ip


def best_address(addresses: Iterable[str]) -> str | None:
    """The address to show of this computer's: a home network's IPv4 address first (RFC 1918's),
    then another IPv4 (a VPN's, a public one), a local IPv6 (a ULA) and another; the first given
    among equals."""
    ranked = [(r[0], i, r[1]) for i, a in enumerate(addresses) if (r := _rank(a)) is not None]
    return str(min(ranked)[2]) if ranked else None


def address_line(addresses: Iterable[str], port: int) -> str:
    """This computer's address, ready to type on another one (R20.4): "This computer:
    192.168.1.20:22718", an IPv6 address in brackets."""
    best = best_address(addresses)
    if best is None:
        return "This computer: no network"
    host = f"[{best}]" if ":" in best else best
    return f"This computer: {host}:{port}"


# ---------- the state machine


@dataclass
class _Target:
    state: Try = Try.DUE
    at: float = 0.0  # when due, on the monotonic clock
    failures: int = 0
    computer: str | None = None
    attempt: int = 0  # the try under way, while TRYING
    conn: object = None


@dataclass
class _Conn:
    calling: bool
    target: Target | None = None
    computer: str | None = None
    ready: bool = False


@dataclass
class _Copy:
    name: str
    last_seen: datetime | None = None
    offset_ms: int | None = None
    newer: bool = False
    new_key: bool = False


@dataclass
class _Port:
    state: PortState = PortState.OFF
    number: int = PORT
    detail: str = ""
    retry_at: float | None = None
    announced: bool = False
    listening: bool = False


class Peers:
    """This computer's view of the others, and of its port. `me` is this computer's id, `members`
    the cluster's other members (id to display name), `instance` the name it announces under (new at
    each start), `never_reached` the shared settings' flag."""

    def __init__(
        self,
        me: str,
        members: Mapping[str, str],
        clock: Clock,
        *,
        port: int = PORT,
        instance: str = "",
        never_reached: bool = True,
        log_format: int = session.LOG_FORMAT,
    ) -> None:
        self.me, self.clock, self.instance = me, clock, instance
        self.never_reached = never_reached
        self.log_format = log_format
        self.on = False
        self._port = _Port(number=port)
        self._addresses: tuple[str, ...] = ()
        self._copies: dict[str, _Copy] = {}
        self._targets: dict[Target, _Target] = {}
        self._conns: dict[object, _Conn] = {}
        self._attempts = 0
        self._mono = clock.monotonic()
        self._wall = clock.now()
        self.set_members(members)

    # ----- what the app and the edge call

    def turn_on(self) -> list[Action]:
        """Sync turned on: listen on the port, and try every address added at once."""
        acts = self._look()
        if self.on:
            return acts
        self.on = True
        self._listen(acts)
        now = self.clock.monotonic()
        for t in self._targets.values():
            t.state, t.at, t.failures, t.conn = Try.DUE, now, 0, None
        return acts + self._due()

    def turn_off(self) -> list[Action]:
        """Sync turned off: nothing listens or announces, every connection closes; the addresses
        added are kept, the instances heard forgotten (browsing stops)."""
        acts = self._look()
        if not self.on:
            return acts
        self.on = False
        self._close_port(acts)
        self._port.state, self._port.retry_at, self._port.detail = PortState.OFF, None, ""
        self._drop_all(acts, SYNC_OFF, self.clock.now())
        for target in [t for t in self._targets if isinstance(t, Instance)]:
            del self._targets[target]
        for t in self._targets.values():
            t.state, t.failures, t.conn = Try.DUE, 0, None
        return acts

    def set_port(self, port: int) -> list[Action]:
        """The port setting changed: while on, the old one closed and the new one opened."""
        if not 0 <= port <= 65535:
            raise ValueError(f"not a port: {port}")
        acts = self._look()
        if port == self._port.number:
            return acts
        self._port.number = port
        if self.on:
            self._close_port(acts)
            self._listen(acts)
        return acts

    def bound(self, port: int) -> list[Action]:
        """The edge listens on this port (the system's choice when 0 was asked): announce it."""
        acts = self._look()
        if self._port.state is not PortState.OPENING:
            return acts
        self._port.state, self._port.listening, self._port.detail = PortState.LISTENING, True, ""
        self._port.announced = True
        acts.append(Announce(port, self.instance))
        return acts

    def bind_failed(self, in_use: bool, detail: str = "") -> list[Action]:
        """The port couldn't be opened: in use by another app, or refused (`detail` says why). The
        same port is tried again each minute; another never is (R20.4)."""
        acts = self._look()
        if self._port.state is not PortState.OPENING:
            return acts
        self._port.state = PortState.IN_USE if in_use else PortState.REFUSED
        self._port.detail = "" if in_use else detail
        self._port.retry_at = self.clock.monotonic() + PORT_RETRY
        return acts

    def addresses(self, addresses: Iterable[str]) -> list[Action]:
        """This computer's network addresses, as the system lists them now."""
        self._addresses = tuple(addresses)
        return self._look()

    def set_members(self, members: Mapping[str, str]) -> list[Action]:
        """The cluster's other members changed (A8.9): names kept up to date; a computer no longer
        among them loses its line and its connections."""
        acts = self._look()
        for computer, name in members.items():
            if computer == self.me:
                continue
            self._copies.setdefault(computer, _Copy(name)).name = name
        for computer in [c for c in self._copies if c not in members]:
            del self._copies[computer]
            for conn in [k for k, c in self._conns.items() if c.computer == computer]:
                self._drop(acts, conn, UNPAIRED)
        return acts

    def heard(self, name: str) -> list[Action]:
        """An instance heard announcing (A8.5): tried at once. This computer's own is passed by."""
        acts = self._look()
        if not self.on or name == self.instance or Instance(name) in self._targets:
            return acts
        self._targets[Instance(name)] = _Target(at=self.clock.monotonic())
        return acts + self._due()

    def gone(self, name: str) -> list[Action]:
        """An instance no longer heard (its goodbye, or its time out): no more tries. A connection
        to it stays while it lasts."""
        acts = self._look()
        self._targets.pop(Instance(name), None)
        return acts

    def add_address(self, host: str, port: int) -> list[Action]:
        """An address added: tried at once while sync is on, and again while it can't be reached."""
        acts = self._look()
        target = Address(host, port)
        if target not in self._targets:
            self._targets[target] = _Target(at=self.clock.monotonic())
        return acts + self._due()

    def remove_address(self, host: str, port: int) -> list[Action]:
        acts = self._look()
        self._targets.pop(Address(host, port), None)
        return acts

    def opened(self, attempt: int, conn: object) -> list[Action]:
        """The connection asked for is up (TLS done): its session starts, its events to come. One
        asked before sync turned off, or before its target was tried again, is dropped."""
        acts = self._look()
        found = self._attempt(attempt)
        if found is None or not self.on:
            acts.append(Drop(conn, STALE if self.on else SYNC_OFF))
            return acts
        target, t = found
        t.conn = conn
        self._conns[conn] = _Conn(calling=True, target=target)
        return acts

    def failed(self, attempt: int) -> list[Action]:
        """The connection asked for couldn't be made (refused, timed out, TLS failed)."""
        acts = self._look()
        found = self._attempt(attempt)
        if found is not None:
            self._failure(found[1])
        return acts

    def accepted(self, conn: object) -> list[Action]:
        """A connection came in (TLS done): this computer can be reached."""
        acts = self._look()
        if not self.on:
            acts.append(Drop(conn, SYNC_OFF))
            return acts
        self._conns[conn] = _Conn(calling=False)
        if self.never_reached:
            self.never_reached = False
            acts.append(SaveReached())
        return acts

    def event(self, conn: object, ev: Event) -> list[Action]:
        """One of a connection's session events."""
        acts = self._look()
        c = self._conns.get(conn)
        if c is None:
            return acts
        if isinstance(ev, Ready):
            self._ready(acts, conn, c, ev)
        elif isinstance(ev, ClockCompared) and c.ready and c.computer in self._copies:
            self._copies[c.computer].offset_ms = ev.offset_ms
        elif isinstance(ev, Closed):
            self._closed(conn, c, ev)
        return acts

    def network_changed(self) -> list[Action]:
        """The network changed (the app's QNetworkInformation): connect again, at once."""
        acts = self._look()
        if self.on:
            self._again(acts, NETWORK, self.clock.now())
        return acts

    def tick(self) -> list[Action]:
        """Time passed: the tries due, the port tried again, a sleep seen."""
        acts = self._look()
        if not self.on:
            return acts
        now = self.clock.monotonic()
        if self._port.retry_at is not None and now >= self._port.retry_at:
            self._listen(acts)
        return acts + self._due()

    @property
    def deadline(self) -> float | None:
        """When `tick` is next wanted, on the monotonic clock; None while sync is off."""
        if not self.on:
            return None
        times = [self._mono + TICK]
        if self._port.retry_at is not None:
            times.append(self._port.retry_at)
        times += [t.at for target, t in self._targets.items() if self._tryable(t)]
        return min(times)

    def snapshot(self) -> Snapshot:
        """What the Sync page shows, now."""
        now = self.clock.monotonic()
        online = self._online()
        targets = tuple(self._target_state(k, t, now) for k, t in self._targets.items())
        copies = tuple(
            self._copy_state(computer, c, online, targets)
            for computer, c in sorted(self._copies.items(), key=lambda kv: kv[1].name.lower())
        )
        port = Port(self._port.state, self._port.number, self._port.detail)
        return Snapshot(
            self.on, port, address_line(self._addresses, self._port.number),
            self.never_reached, copies, targets,
        )  # fmt: skip

    # ----- the inside

    def _look(self) -> list[Action]:
        """Each call looks at the clocks first: a gap since the last look means the computer slept,
        and every connection is made again."""
        mono, wall = self.clock.monotonic(), self.clock.now()
        mono_gap, wall_gap = mono - self._mono, (wall - self._wall).total_seconds()
        before = self._wall
        self._mono, self._wall = mono, wall
        acts: list[Action] = []
        if self.on and slept(mono_gap, wall_gap):
            self._again(acts, SLEPT, before)
        return acts

    def _again(self, acts: list[Action], reason: str, seen: datetime) -> None:
        """Drop every connection (the copies last seen at `seen`) and try every target at once."""
        self._drop_all(acts, reason, seen)
        now = self.clock.monotonic()
        for t in self._targets.values():
            if t.state in (Try.DUE, Try.TRYING, Try.REACHED):
                t.state, t.at, t.failures, t.conn = Try.DUE, now, 0, None
        acts += self._due()

    def _listen(self, acts: list[Action]) -> None:
        self._port.state, self._port.retry_at = PortState.OPENING, None
        acts.append(Listen(self._port.number))

    def _close_port(self, acts: list[Action]) -> None:
        if self._port.announced:
            acts.append(Unannounce())
        if self._port.listening or self._port.state is PortState.OPENING:
            acts.append(StopListening())
        self._port.announced = self._port.listening = False

    def _drop_all(self, acts: list[Action], reason: str, seen: datetime) -> None:
        for computer in self._online():
            self._copies[computer].last_seen = seen
            self._copies[computer].offset_ms = None
        for conn in list(self._conns):
            self._drop(acts, conn, reason)

    def _drop(self, acts: list[Action], conn: object, reason: str) -> None:
        c = self._conns.pop(conn)
        acts.append(Drop(conn, reason))
        t = self._targets.get(c.target) if c.target is not None else None
        if t is not None and t.conn == conn:
            t.conn = None
            self._rest(t)

    def _due(self) -> list[Action]:
        if not self.on:
            return []
        now = self.clock.monotonic()
        acts: list[Action] = []
        for target, t in self._targets.items():
            if self._tryable(t) and t.at <= now:
                self._attempts += 1
                t.state, t.attempt, t.conn = Try.TRYING, self._attempts, None
                acts.append(Connect(self._attempts, target))
        return acts

    def _attempt(self, attempt: int) -> tuple[Target, _Target] | None:
        """The target of a try still under way and not yet connected."""
        return next(
            (
                (k, t)
                for k, t in self._targets.items()
                if t.state is Try.TRYING and t.attempt == attempt and t.conn is None
            ),
            None,
        )

    def _tryable(self, t: _Target) -> bool:
        """A target waiting its turn, whose copy isn't online by another connection."""
        return t.state is Try.DUE and t.computer not in self._online()

    def _failure(self, t: _Target) -> None:
        t.failures += 1
        t.conn = None
        t.state, t.at = Try.DUE, self.clock.monotonic() + wait_after(t.failures)

    def _rest(self, t: _Target) -> None:
        """A target's ready connection ended: tried again after the first wait, its count started
        over (and not while its copy is online by another connection)."""
        t.failures = 0
        t.state, t.at = Try.DUE, self.clock.monotonic() + FIRST_WAIT

    def _online(self) -> set[str]:
        return {c.computer for c in self._conns.values() if c.ready and c.computer is not None}

    def _ready(self, acts: list[Action], conn: object, c: _Conn, ev: Ready) -> None:
        computer = ev.computer
        for other, d in list(self._conns.items()):
            if other == conn or not d.ready or d.computer != computer:
                continue
            if d.calling != c.calling and session.kept(self.me, computer, c.calling):
                self._drop(acts, other, OTHER_KEPT)
            else:  # the other was the lower id's, or both came the same way: the first kept
                c.computer = computer
                self._mark(c, computer)
                self._drop(acts, conn, OTHER_KEPT)
                self._seen(computer, ev)
                return
        c.ready, c.computer = True, computer
        self._mark(c, computer)
        if c.target is not None and (t := self._targets.get(c.target)) is not None:
            t.state, t.failures = Try.REACHED, 0
        self._seen(computer, ev)

    def _mark(self, c: _Conn, computer: str) -> None:
        if c.target is not None and (t := self._targets.get(c.target)) is not None:
            t.computer = computer

    def _seen(self, computer: str, ev: Ready) -> None:
        copy = self._copies.get(computer)
        if copy is not None:
            copy.new_key = False
            copy.newer = ev.log_format > self.log_format

    def _closed(self, conn: object, c: _Conn, ev: Closed) -> None:
        del self._conns[conn]
        if ev.reason == session.NEW_KEY and ev.computer in self._copies:
            self._copies[ev.computer].new_key = True
        if c.ready and c.computer in self._copies and c.computer not in self._online():
            heard = self.clock.now() - timedelta(seconds=self.clock.monotonic() - ev.heard)
            self._copies[c.computer].last_seen = heard
            self._copies[c.computer].offset_ms = None
        t = self._targets.get(c.target) if c.target is not None else None
        if t is None or t.conn != conn:
            return
        t.conn = None
        if c.ready:
            self._rest(t)
        elif ev.reason == session.THIS_COMPUTER and not ev.by_other:
            t.state = Try.MINE
        elif ev.reason in _NOT_OURS and not ev.by_other:
            t.state = Try.NOT_OURS
        else:
            if ev.reason == session.NEWER and t.computer in self._copies:
                self._copies[t.computer].newer = True
            self._failure(t)

    def _target_state(self, target: Target, t: _Target, now: float) -> TargetState:
        retry = max(0.0, t.at - now) if t.state is Try.DUE and self.on else None
        return TargetState(target, t.state, t.computer, t.failures, retry, self._blocked(t))

    def _blocked(self, t: _Target) -> bool:
        return self.on and t.failures >= BLOCKED_AFTER and t.state in (Try.DUE, Try.TRYING)

    def _copy_state(
        self, computer: str, c: _Copy, online: set[str], targets: tuple[TargetState, ...]
    ) -> Copy:
        mine = [t for t in targets if t.computer == computer]
        if computer in online:
            presence, retry = Presence.ONLINE, None
        elif any(t.state is Try.TRYING for t in mine):
            presence, retry = Presence.CONNECTING, None
        elif due := [t.retry_in for t in mine if t.retry_in is not None]:
            presence, retry = Presence.RECONNECTING, min(due)
        else:
            presence, retry = Presence.AWAY, None
        offset = c.offset_ms if computer in online else None
        off = offset is not None and session.clock_off(offset)
        ok = offset is not None and not off
        blocked = computer not in online and any(t.blocked for t in mine)
        return Copy(
            computer, c.name, presence, c.last_seen, retry, offset, off, ok, c.newer, c.new_key,
            blocked,
        )  # fmt: skip
