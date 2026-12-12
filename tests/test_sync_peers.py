"""Each copy's state and the port's (src/musikata_core/sync/peers.py; A8.6, R20.3, R20.4, R20.12):
the port's states and a target's, each against every event, as tables tested whole; the tries'
waits to their cap and back; several copies at once; two copies calling each other at once, both
sides choosing the same connection; sleeps and network changes, and clocks going back; clocks off
at and around 5 minutes either way; "Last seen" across days, years, zones and locales; a newer log
format, a new key, a firewall that may be blocking; this computer's address line; and random runs
of every call, whose invariants always hold.

Why: this is what the Sync page says of each copy and what keeps copies connecting on their own.
A copy that is never tried again, a port moved without asking, two connections kept to one copy
or a copy dropped by both sides, or a line that says Online for a copy long gone, is sync quietly
stopped (testing.md, "Shapes": `sync.peers`)."""

import locale
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from musikata_core.sync import peers, session
from musikata_core.sync.peers import (
    BLOCKED_AFTER,
    EXPLAIN_FOR,
    NETWORK,
    OTHER_KEPT,
    PORT,
    REFUSALS,
    SLEPT,
    STALE,
    SYNC_OFF,
    UNPAIRED,
    Address,
    Announce,
    Connect,
    Drop,
    Instance,
    Listen,
    Peers,
    Port,
    PortState,
    Presence,
    SaveReached,
    StopListening,
    Try,
    Unannounce,
    address_line,
    best_address,
    clock_off_text,
    last_seen_text,
    new_key_text,
    newer_format_text,
    off_by_text,
    port_text,
    refused_text,
    slept,
    wait_after,
)
from musikata_core.sync.session import ClockCompared, Closed, Greeted, Ready

T0 = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
ME = "b2b2b2b2-0000-4000-8000-000000000002"
LAPTOP = "a1a1a1a1-0000-4000-8000-000000000001"  # lower than ME
DESKTOP = "c3c3c3c3-0000-4000-8000-000000000003"  # higher than ME
MEDIA = "d4d4d4d4-0000-4000-8000-000000000004"
MEMBERS = {LAPTOP: "Laptop", DESKTOP: "Desktop", MEDIA: "Media-PC"}
INSTANCE = "0123456789abcdef"  # this computer's own announcement
HOST = Address("192.168.1.37", PORT)
KEY = b"\x07" * 32
CHICAGO = ZoneInfo("America/Chicago")
KIRITIMATI = ZoneInfo("Pacific/Kiritimati")  # UTC+14
MINUTE = 60_000  # ms


class Clock:
    """A computer's clocks: `advance` moves both; `sleep` only the UTC one (a monotonic clock that
    stops while the computer sleeps, as on Linux and macOS); `stall` only the monotonic one (one
    that runs on, as Windows' can); `set_back` the UTC one alone, backwards."""

    def __init__(self):
        self.mono = 1000.0
        self.wall = T0

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.mono += seconds
        self.wall += timedelta(seconds=seconds)

    def sleep(self, seconds):
        self.wall += timedelta(seconds=seconds)

    def stall(self, seconds):
        self.advance(seconds)  # both ran on, and no call came between

    def set_back(self, seconds):
        self.wall -= timedelta(seconds=seconds)


def make(clock=None, members=MEMBERS, me=ME, **kw):
    clock = clock or Clock()
    kw.setdefault("instance", INSTANCE)
    return Peers(me, members, clock, **kw), clock


def started(**kw):
    """Sync on, the port open and announced."""
    p, clock = make(**kw)
    p.turn_on()
    p.bound(p.snapshot().port.number)
    return p, clock


def ready(computer, log_format=1):
    return Ready(computer, KEY, 1, log_format)


def closed(
    reason=session.LOST, *, by_other=False, computer=None, heard=0.0, detail="", fingerprint=None
):
    return Closed(reason, by_other, detail, computer, heard, fingerprint)


def connects(acts):
    return [a for a in acts if isinstance(a, Connect)]


def drops(acts):
    return [a for a in acts if isinstance(a, Drop)]


def call(p, target, conn, computer, log_format=1):
    """A try of `target` that connects and is ready as `computer`; the actions of each step."""
    if isinstance(target, Address):
        (c,) = connects(p.add_address(target.host, target.port))
    else:
        (c,) = connects(p.heard(target.name))
    acts = p.opened(c.attempt, conn)
    return acts + p.event(conn, ready(computer, log_format))


def run(p, clock, seconds, step=None):
    """Time passing as the engine ticks it, at each deadline (or every `step`): the actions, each
    with the time from the start it came at."""
    out, t = [], 0.0
    while True:
        d = p.deadline
        wait = step if step is not None else (d - clock.monotonic() if d is not None else 5.0)
        wait = max(wait, 0.0)
        if t + wait > seconds + 1e-9:
            clock.advance(seconds - t)
            return out
        clock.advance(wait)
        t += wait
        out += [(round(t, 3), a) for a in p.tick()]


def copy(p, computer):
    return next(c for c in p.snapshot().copies if c.computer == computer)


def target(p, t):
    return next((s for s in p.snapshot().targets if s.target == t), None)


# ---------- the port: every state against every event


def _port_in(state):
    p, clock = make()
    if state != "off":
        p.turn_on()
    if state == "listening":
        p.bound(PORT)
    elif state == "in use":
        p.bind_failed(True)
    elif state == "refused":
        p.bind_failed(False, "permission denied")
    return p, clock


def _port_event(p, clock, event):
    if event == "turn on":
        return p.turn_on()
    if event == "turn off":
        return p.turn_off()
    if event == "bound":
        return p.bound(PORT)
    if event == "in use":
        return p.bind_failed(True)
    if event == "refused":
        return p.bind_failed(False, "permission denied")
    if event == "port changed":
        return p.set_port(40000)
    assert event == "a minute"
    return [a for _, a in run(p, clock, 60.0)]


L, LQ, SL, UN, AN = Listen(PORT), Listen(40000), StopListening(), Unannounce(), Announce
# (state, event): (the state after, the actions)
PORT_TABLE = {
    ("off", "turn on"): ("opening", [L]),
    ("off", "turn off"): ("off", []),
    ("off", "bound"): ("off", []),
    ("off", "in use"): ("off", []),
    ("off", "refused"): ("off", []),
    ("off", "port changed"): ("off", []),
    ("off", "a minute"): ("off", []),
    ("opening", "turn on"): ("opening", []),
    ("opening", "turn off"): ("off", [SL]),
    ("opening", "bound"): ("listening", [AN(PORT, INSTANCE)]),
    ("opening", "in use"): ("in use", []),
    ("opening", "refused"): ("refused", []),
    ("opening", "port changed"): ("opening", [SL, LQ]),
    ("opening", "a minute"): ("opening", []),
    ("listening", "turn on"): ("listening", []),
    ("listening", "turn off"): ("off", [UN, SL]),
    ("listening", "bound"): ("listening", []),
    ("listening", "in use"): ("listening", []),
    ("listening", "refused"): ("listening", []),
    ("listening", "port changed"): ("opening", [UN, SL, LQ]),
    ("listening", "a minute"): ("listening", []),
    ("in use", "turn on"): ("in use", []),
    ("in use", "turn off"): ("off", []),
    ("in use", "bound"): ("in use", []),
    ("in use", "in use"): ("in use", []),
    ("in use", "refused"): ("in use", []),
    ("in use", "port changed"): ("opening", [LQ]),
    ("in use", "a minute"): ("opening", [L]),
    ("refused", "turn on"): ("refused", []),
    ("refused", "turn off"): ("off", []),
    ("refused", "bound"): ("refused", []),
    ("refused", "in use"): ("refused", []),
    ("refused", "refused"): ("refused", []),
    ("refused", "port changed"): ("opening", [LQ]),
    ("refused", "a minute"): ("opening", [L]),
}
PORT_STATES = ("off", "opening", "listening", "in use", "refused")
PORT_EVENTS = ("turn on", "turn off", "bound", "in use", "refused", "port changed", "a minute")


def test_the_port_table_covers_every_state_and_event():
    assert set(PORT_TABLE) == {(s, e) for s in PORT_STATES for e in PORT_EVENTS}


@pytest.mark.parametrize(("state", "event"), list(PORT_TABLE))
def test_the_port_moves_as_its_table_says(state, event):
    p, clock = _port_in(state)
    assert p.snapshot().port.state.value == state
    acts = _port_event(p, clock, event)
    after, want = PORT_TABLE[state, event]
    assert (p.snapshot().port.state.value, acts) == (after, want)


def test_a_port_in_use_is_tried_again_each_minute_and_never_another_port():
    p, clock = make()
    p.turn_on()
    p.bind_failed(True)
    assert port_text(p.snapshot().port) == "Port 22718 is in use by another app"
    tries = []
    for _ in range(60):  # an hour
        acts = [a for _, a in run(p, clock, 60.0)]
        tries += acts
        p.bind_failed(True)
    assert tries == [Listen(PORT)] * 60
    assert p.snapshot().port == Port(PortState.IN_USE, PORT)


def test_a_port_in_use_is_not_tried_before_its_minute():
    p, clock = make()
    p.turn_on()
    p.bind_failed(True)
    assert run(p, clock, 59.9) == []
    assert p.deadline == pytest.approx(clock.monotonic() + 0.1)


def test_a_port_freed_is_listened_on_and_announced_at_its_next_try():
    p, clock = make()
    p.turn_on()
    p.bind_failed(True)
    assert [a for _, a in run(p, clock, 60.0)] == [Listen(PORT)]
    assert p.bound(PORT) == [Announce(PORT, INSTANCE)]
    assert p.snapshot().port == Port(PortState.LISTENING, PORT)
    assert port_text(p.snapshot().port) == ""


def test_port_0_announces_the_port_the_system_chose():
    p, _ = make(port=0)
    assert p.turn_on() == [Listen(0)]
    assert p.bound(54321) == [Announce(54321, INSTANCE)]


@pytest.mark.parametrize("when", ["off", "opening", "listening"])
@pytest.mark.parametrize("public", [True, False, None])
def test_a_public_network_is_never_announced_on_and_the_rest_is(when, public):
    """A8.5 (owner's decision, Dec 11): where the system calls the network Public, this computer
    isn't announced; known not to be, or unknown, it is. Told at any point of turning on."""
    p, _ = make(port=0)
    if when != "off":
        p.turn_on()
    if when == "listening":
        assert p.bound(54321) == [Announce(54321, INSTANCE)]
    acts = p.set_public(public)
    if when == "listening" and public is True:
        assert acts == [Unannounce()] and not p.snapshot().announced
    else:
        assert acts == []
    if when == "off":
        p.turn_on()
    if when != "listening":
        assert p.bound(54321) == ([] if public is True else [Announce(54321, INSTANCE)])
    assert p.snapshot().public is public
    assert p.snapshot().announced is (public is not True)


def test_a_network_no_longer_public_is_announced_again_and_a_moved_port_stays_quiet():
    p, _ = make(port=0)
    p.turn_on()
    p.bound(54321)
    assert p.set_public(True) == [Unannounce()]
    assert p.set_public(True) == []
    assert p.set_port(22719) == [StopListening(), Listen(22719)]  # nothing to take back
    assert p.bound(22719) == []
    assert p.set_public(None) == [Announce(22719, INSTANCE)]
    assert p.set_public(False) == []
    assert p.turn_off() == [Unannounce(), StopListening()]
    assert p.set_public(False) == []  # off: nothing announced


@pytest.mark.parametrize("bad", [-1, 65536, 100000])
def test_a_port_out_of_range_is_refused(bad):
    p, _ = make()
    with pytest.raises(ValueError, match="not a port"):
        p.set_port(bad)


def test_the_same_port_set_again_changes_nothing():
    p, _ = started()
    assert p.set_port(PORT) == []
    assert p.snapshot().port.state is PortState.LISTENING


@pytest.mark.parametrize(
    ("port", "text"),
    [
        (Port(PortState.OFF, PORT), ""),
        (Port(PortState.OPENING, PORT), ""),
        (Port(PortState.LISTENING, PORT), ""),
        (Port(PortState.IN_USE, PORT), "Port 22718 is in use by another app"),
        (Port(PortState.IN_USE, 40000), "Port 40000 is in use by another app"),
        (
            Port(PortState.REFUSED, 80, "permission denied"),
            "Port 80 can't be opened: permission denied",
        ),
        (Port(PortState.REFUSED, 80), "Port 80 can't be opened"),
    ],
)
def test_the_ports_line_says_in_use_or_refused_and_nothing_else(port, text):
    assert port_text(port) == text


def test_a_refusal_keeps_what_the_system_said_and_an_in_use_says_nothing_more():
    p, _ = make()
    p.turn_on()
    p.bind_failed(False, "Cannot assign requested address")
    assert p.snapshot().port == Port(PortState.REFUSED, PORT, "Cannot assign requested address")
    p.set_port(40000)
    p.bind_failed(True, "Address already in use")
    assert p.snapshot().port == Port(PortState.IN_USE, 40000)


def test_nothing_listens_or_announces_until_sync_is_on_and_turning_off_takes_both_back():
    p, clock = make()
    assert p.deadline is None
    assert [a for _, a in run(p, clock, 600.0, step=5.0)] == []
    assert p.heard("feedfacefeedface") == []
    assert p.turn_on() == [Listen(PORT)]
    assert p.bound(PORT) == [Announce(PORT, INSTANCE)]
    assert p.turn_off() == [Unannounce(), StopListening()]
    assert p.snapshot().port.state is PortState.OFF and not p.snapshot().on


# ---------- this computer's address


@pytest.mark.parametrize(
    ("addresses", "line"),
    [
        (["192.168.1.20"], "This computer: 192.168.1.20:22718"),
        (["127.0.0.1", "192.168.1.20"], "This computer: 192.168.1.20:22718"),
        (["203.0.113.9", "10.0.0.5"], "This computer: 10.0.0.5:22718"),  # private first
        (["10.0.0.5", "192.168.1.20"], "This computer: 10.0.0.5:22718"),  # the first of equals
        (["172.16.4.2", "100.64.1.1"], "This computer: 172.16.4.2:22718"),
        (["203.0.113.9"], "This computer: 203.0.113.9:22718"),
        (["fe80::1", "fd12:3456::7"], "This computer: [fd12:3456::7]:22718"),
        (["2001:db8::5", "fd12:3456::7"], "This computer: [fd12:3456::7]:22718"),
        (["2606:4700::1111"], "This computer: [2606:4700::1111]:22718"),
        (["2606:4700::1111", "203.0.113.9"], "This computer: 203.0.113.9:22718"),  # IPv4 first
        (["fe80::1", "169.254.3.3", "::1", "127.0.0.1"], "This computer: no network"),
        (["0.0.0.0", "224.0.0.251", "::"], "This computer: no network"),
        (
            ["", "not an address", "192.168.1.300", " 192.168.1.20 "],
            "This computer: 192.168.1.20:22718",
        ),
        ([], "This computer: no network"),
    ],
)
def test_the_address_line_shows_the_address_to_type_on_another_computer(addresses, line):
    assert address_line(addresses, PORT) == line


def test_the_address_line_follows_the_addresses_fed_in_and_the_port():
    p, _ = started()
    assert p.snapshot().address == "This computer: no network"
    p.addresses(["127.0.0.1", "192.168.1.20"])
    assert p.snapshot().address == "This computer: 192.168.1.20:22718"
    p.set_port(40000)
    assert p.snapshot().address == "This computer: 192.168.1.20:40000"
    p.addresses(["10.8.0.2", "192.168.1.20"])  # a VPN's, then the home network's
    assert p.snapshot().address == "This computer: 10.8.0.2:40000"
    assert best_address(["::1"]) is None


# ---------- tries: their waits


def test_the_waits_start_at_5_seconds_and_double_to_5_minutes():
    assert [wait_after(n) for n in range(10)] == [0, 5, 10, 20, 40, 80, 160, 300, 300, 300]
    assert wait_after(-1) == 0 and wait_after(10**6) == 300


@pytest.mark.parametrize("kind", ["address", "instance"])
def test_a_target_that_cant_be_reached_is_tried_at_once_then_at_each_wait(kind):
    p, clock = started()
    if kind == "address":
        first = p.add_address(HOST.host, HOST.port)
    else:
        first = p.heard("5b1c5b1c5b1c5b1c")
    (c,) = connects(first)
    start, times = clock.monotonic(), [0.0]
    while len(times) < 11:
        p.failed(c.attempt)
        while not (got := connects(p.tick())):
            clock.advance(0.5)
        (c,) = got
        times.append(clock.monotonic() - start)
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert gaps == [5, 10, 20, 40, 80, 160, 300, 300, 300, 300]


def next_try(p, clock):
    """Time passing as the engine ticks it, at each deadline, to the next try."""
    while not (got := connects(p.tick())):
        clock.advance(p.deadline - clock.monotonic())
    (c,) = got
    return c


def _fail_n(p, clock, n, host=HOST):
    (c,) = connects(p.add_address(host.host, host.port))
    for i in range(n):
        p.failed(c.attempt)
        if i < n - 1:
            c = next_try(p, clock)
    return c


def test_a_target_reached_starts_its_waits_over():
    p, clock = started()
    _fail_n(p, clock, 6)
    assert target(p, HOST).failures == 6
    c = next_try(p, clock)
    p.opened(c.attempt, "c1")
    p.event("c1", ready(LAPTOP))
    assert target(p, HOST).state is Try.REACHED and target(p, HOST).failures == 0
    p.event("c1", closed(heard=clock.monotonic()))
    assert target(p, HOST).retry_in == 5.0
    clock.advance(5.0)
    (c,) = connects(p.tick())
    p.failed(c.attempt)
    assert target(p, HOST).retry_in == 5.0  # one failure since: the first wait again


def test_waits_are_kept_by_the_monotonic_clock_not_the_utc_one():
    p, clock = started()
    c = _fail_n(p, clock, 1)
    assert c.attempt == 1
    clock.set_back(3600)  # the UTC clock set back an hour: no sleep, no try
    assert connects(p.tick()) == []
    clock.advance(4.9)
    assert connects(p.tick()) == []
    clock.advance(0.1)
    assert len(connects(p.tick())) == 1


def test_a_failure_of_a_try_no_longer_under_way_is_passed_by():
    p, clock = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.failed(c.attempt)
    p.failed(c.attempt)  # twice
    p.failed(99)  # never asked
    assert target(p, HOST).failures == 1


# ---------- a target: every state against every event

TARGET_STATES = ("due", "trying", "opened", "reached", "this computer", "not ours")
TARGET_EVENTS = (
    "its time",
    "failed",
    "opened",
    "ready",
    "lost",
    "is this computer",
    "not in cluster",
    "refused by the other",
    "not accepted",
    "network changed",
    "slept",
    "sync off",
    "removed",
)


def _target_in(state):
    p, clock = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    if state == "due":
        p.failed(c.attempt)
    if state in ("opened", "reached", "this computer", "not ours"):
        p.opened(c.attempt, "c1")
    if state == "reached":
        p.event("c1", ready(LAPTOP))
    if state == "this computer":
        p.event("c1", closed(session.THIS_COMPUTER))
    if state == "not ours":
        p.event("c1", closed(session.NOT_IN_CLUSTER))
    return p, clock, c.attempt


def _target_event(p, clock, attempt, event):
    if event == "its time":
        clock.advance(5.0)
        return p.tick()
    if event == "failed":
        return p.failed(attempt)
    if event == "opened":
        return p.opened(attempt, "c2")
    if event == "ready":
        return p.event("c1", ready(LAPTOP))
    if event == "lost":
        return p.event("c1", closed(session.LOST))
    if event == "is this computer":
        return p.event("c1", closed(session.THIS_COMPUTER))
    if event == "not in cluster":
        return p.event("c1", closed(session.NOT_IN_CLUSTER))
    if event == "not accepted":
        return p.event("c1", closed(session.NOT_ACCEPTED, by_other=True))
    if event == "refused by the other":
        return p.event("c1", closed(session.NOT_IN_CLUSTER, by_other=True))
    if event == "network changed":
        return p.network_changed()
    if event == "slept":
        clock.sleep(3600)
        return p.tick()
    if event == "sync off":
        return p.turn_off()
    assert event == "removed"
    return p.remove_address(HOST.host, HOST.port)


C, DS, DN, DT, DO = (
    "connect",
    ("drop", STALE),
    ("drop", NETWORK),
    ("drop", SLEPT),
    ("drop", SYNC_OFF),
)
_still = {e: None for e in TARGET_EVENTS}  # None: the state it was in, no action
# what each (state, event) leads to: the state after (None, gone) and what is done
TARGET_TABLE = {
    "due": {
        **_still,
        "its time": ("trying", [C]),
        "opened": ("due", [("drop", STALE)]),
        "network changed": ("trying", [C]),
        "slept": ("trying", [C]),
        "removed": (None, []),
    },
    "trying": {
        **_still,
        "failed": ("due", []),
        "opened": ("opened", []),
        "network changed": ("trying", [C]),
        "slept": ("trying", [C]),
        "sync off": ("due", []),
        "removed": (None, []),
    },
    "opened": {
        **_still,
        "opened": ("opened", [DS]),
        "ready": ("reached", []),
        "lost": ("due", []),
        "is this computer": ("this computer", []),
        "not in cluster": ("not ours", []),
        "refused by the other": ("due", []),
        "not accepted": ("due", []),
        "network changed": ("trying", [DN, C]),
        "slept": ("trying", [DT, C]),
        "sync off": ("due", [DO]),
        "removed": (None, []),
    },
    "reached": {
        **_still,
        "opened": ("reached", [DS]),
        "lost": ("due", []),
        "is this computer": ("due", []),
        "not in cluster": ("due", []),
        "refused by the other": ("due", []),
        "not accepted": ("due", []),
        "network changed": ("trying", [DN, C]),
        "slept": ("trying", [DT, C]),
        "sync off": ("due", [DO]),
        "removed": (None, []),
    },
    "this computer": {
        **_still,
        "opened": ("this computer", [DS]),
        "sync off": ("due", []),  # sync turned on again starts over
        "network changed": ("trying", [C]),  # its address may be another's now
        "removed": (None, []),
    },
    "not ours": {
        **_still,
        "opened": ("not ours", [DS]),
        "sync off": ("due", []),
        "removed": (None, []),
    },
}
_STATE = {
    Try.DUE: "due",
    Try.REACHED: "reached",
    Try.MINE: "this computer",
    Try.NOT_OURS: "not ours",
}


def _named(p, t):
    s = target(p, t)
    if s is None:
        return None
    if s.state is Try.TRYING:
        return "opened" if p._targets[t].conn is not None else "trying"
    return _STATE[s.state]


def _acts(acts):
    out = []
    for a in acts:
        if isinstance(a, Connect):
            out.append(C)
        elif isinstance(a, Drop):
            out.append(("drop", a.reason))
    return out


def test_the_target_table_covers_every_state_and_event():
    assert set(TARGET_TABLE) == set(TARGET_STATES)
    assert all(set(row) == set(TARGET_EVENTS) for row in TARGET_TABLE.values())


@pytest.mark.parametrize("state", TARGET_STATES)
@pytest.mark.parametrize("event", TARGET_EVENTS)
def test_a_target_moves_as_its_table_says(state, event):
    p, clock, attempt = _target_in(state)
    assert _named(p, HOST) == state
    acts = _target_event(p, clock, attempt, event)
    want = TARGET_TABLE[state][event] or (state, [])
    assert (_named(p, HOST), _acts(acts)) == want


def test_a_target_found_to_be_this_computer_or_not_ours_is_never_tried_again():
    for reason, state in ((session.THIS_COMPUTER, Try.MINE), (session.REMOVED, Try.NOT_OURS)):
        p, clock = started()
        (c,) = connects(p.add_address(HOST.host, HOST.port))
        p.opened(c.attempt, "c1")
        p.event("c1", closed(reason))
        assert target(p, HOST).state is state
        assert [a for _, a in run(p, clock, 3600.0)] == []
        assert p.add_address(HOST.host, HOST.port) == []  # added again: known


@pytest.mark.parametrize(
    "reason",
    [session.LOST, session.TIMED_OUT, session.BROKEN, session.MALFORMED, session.OUT_OF_STEP,
     session.OLDER, session.NO_COMMON, session.BAD_PROOF, session.NEWER, session.DONE],
)  # fmt: skip
def test_a_try_closed_before_ready_for_any_other_reason_waits_its_turn(reason):
    p, clock = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "c1")
    p.event("c1", closed(reason))
    assert target(p, HOST).state is Try.DUE and target(p, HOST).retry_in == 5.0


# ---------- instances heard


def test_a_paired_copy_heard_is_connected_to_at_once():
    p, _ = started()
    (c,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    assert c.target == Instance("5b1c5b1c5b1c5b1c")
    assert p.opened(c.attempt, "c1") == []
    assert p.event("c1", ready(LAPTOP)) == []
    assert copy(p, LAPTOP).presence is Presence.ONLINE


def test_a_target_found_to_be_this_computer_is_tried_again_after_a_network_change():
    """Its address may be another's on the next network (a VPN, a container's bridge)."""
    p, clock = started()
    (c,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    p.opened(c.attempt, "c1")
    p.event("c1", closed(session.THIS_COMPUTER))
    assert target(p, Instance("5b1c5b1c5b1c5b1c")).state is Try.MINE
    assert [x.target for x in connects(p.network_changed())] == [Instance("5b1c5b1c5b1c5b1c")]
    assert p.addresses(["10.0.0.2"]) == []  # nothing else brings it back
    p2, _ = started()
    (c,) = connects(p2.heard("5b1c5b1c5b1c5b1c"))
    p2.opened(c.attempt, "c1")
    p2.event("c1", closed(session.REMOVED))
    assert connects(p2.network_changed()) == []  # not ours stays not ours


def test_at_most_64_instances_heard_are_kept_the_oldest_unpaired_forgotten_first():
    """A stranger announcing instances by the thousand keeps no more than 64 targets; a copy's
    target, and one being tried or connected, is kept over a stranger's."""
    p, clock = started()
    names = [f"{i:016x}" for i in range(peers.MOST_HEARD + 40)]
    (first,) = connects(p.heard(names[0]))
    p.opened(first.attempt, "c1")
    p.event("c1", ready(LAPTOP))  # the first heard is a copy, connected
    for n in names[1:]:
        acts = p.heard(n)
        for c in connects(acts):
            p.failed(c.attempt)  # nothing answers: waiting their turn
    kept = [t.target.name for t in p.snapshot().targets if isinstance(t.target, Instance)]
    assert len(kept) == peers.MOST_HEARD
    assert names[0] in kept  # the copy's
    assert kept[1:] == names[-(peers.MOST_HEARD - 1) :]  # the newest strangers


def test_when_every_instance_kept_is_a_copys_the_newest_heard_is_forgotten():
    p, clock = started()
    for i in range(peers.MOST_HEARD):
        (c,) = connects(p.heard(f"{i:016x}"))
        p.opened(c.attempt, f"c{i}")  # each being tried
    assert connects(p.heard("f" * 16)) == []
    kept = [t.target.name for t in p.snapshot().targets if isinstance(t.target, Instance)]
    assert len(kept) == peers.MOST_HEARD and "f" * 16 not in kept


def test_this_computers_own_announcement_heard_is_passed_by():
    p, clock = started()
    assert p.heard(INSTANCE) == []
    assert target(p, Instance(INSTANCE)) is None
    assert [a for _, a in run(p, clock, 600.0)] == []


def test_an_instance_heard_twice_is_tried_once():
    p, _ = started()
    assert len(connects(p.heard("5b1c5b1c5b1c5b1c"))) == 1
    assert p.heard("5b1c5b1c5b1c5b1c") == []


def test_a_copy_heard_gone_and_heard_again_is_tried_at_once_each_time_heard():
    p, clock = started()
    (c,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    p.failed(c.attempt)
    assert p.gone("5b1c5b1c5b1c5b1c") == []
    assert [a for _, a in run(p, clock, 600.0)] == []  # gone: not tried
    p.failed(c.attempt)  # a late answer for a target gone
    (c2,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    assert c2.attempt > c.attempt and target(p, c2.target).failures == 0


def test_a_connection_outlasts_its_instance_gone():
    p, clock = started()
    call(p, Instance("5b1c5b1c5b1c5b1c"), "c1", LAPTOP)
    p.gone("5b1c5b1c5b1c5b1c")
    assert copy(p, LAPTOP).presence is Presence.ONLINE
    p.event("c1", closed(heard=clock.monotonic()))
    assert copy(p, LAPTOP).presence is Presence.AWAY  # nothing left to try
    assert [a for _, a in run(p, clock, 600.0)] == []


def test_instances_heard_are_forgotten_when_sync_turns_off_and_addresses_kept():
    p, clock = started()
    connects(p.heard("5b1c5b1c5b1c5b1c"))
    connects(p.add_address(HOST.host, HOST.port))
    p.turn_off()
    assert [s.target for s in p.snapshot().targets] == [HOST]
    assert p.deadline is None
    assert p.add_address("10.8.0.3", PORT) == []  # added while off: tried once on
    acts = p.turn_on()
    assert [a.target for a in connects(acts)] == [HOST, Address("10.8.0.3", PORT)]


def test_an_address_removed_is_tried_no_more():
    p, clock = started()
    _fail_n(p, clock, 1)
    p.remove_address(HOST.host, HOST.port)
    p.remove_address(HOST.host, HOST.port)  # twice
    assert [a for _, a in run(p, clock, 600.0)] == []


def test_a_connection_asked_before_sync_turned_off_is_dropped_when_it_opens():
    p, _ = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.turn_off()
    assert p.opened(c.attempt, "c1") == [Drop("c1", SYNC_OFF)]
    assert p.accepted("c2") == [Drop("c2", SYNC_OFF)]


# ---------- copies: online, last seen


def test_a_copy_is_online_while_its_connection_is_ready_and_last_seen_at_the_last_thing_heard():
    p, clock = started()
    assert copy(p, LAPTOP).presence is Presence.AWAY and copy(p, LAPTOP).last_seen is None
    call(p, HOST, "c1", LAPTOP)
    assert copy(p, LAPTOP).presence is Presence.ONLINE
    run(p, clock, 3600.0)
    heard = clock.monotonic()
    run(p, clock, 90.0)
    p.event("c1", closed(session.TIMED_OUT, heard=heard))
    line = copy(p, LAPTOP)
    assert line.last_seen == clock.now() - timedelta(seconds=90)
    assert (line.presence, line.retry_in) == (Presence.RECONNECTING, 5.0)
    clock.advance(5.0)
    p.tick()
    assert copy(p, LAPTOP).presence is Presence.CONNECTING


def test_a_copys_events_before_ready_or_of_a_connection_unknown_are_passed_by():
    p, _ = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "c1")
    assert p.event("c1", ClockCompared(10 * MINUTE, True)) == []
    assert p.event("c1", Greeted((1,), 9)) == []
    assert p.event("nope", ready(LAPTOP)) == []
    assert p.event("nope", closed()) == []
    p.event("c1", ready(LAPTOP))
    line = copy(p, LAPTOP)
    assert (line.offset_ms, line.clock_off, line.newer_format) == (None, False, False)


def test_several_copies_at_once_each_its_own_line_in_name_order():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    call(p, Instance("aaaa"), "c2", MEDIA)
    p.accepted("in1")
    p.event("in1", ready(DESKTOP))
    p.event("c2", ClockCompared(-3 * 3600 * 1000, True))
    snap = p.snapshot()
    assert [(c.name, c.presence) for c in snap.copies] == [
        ("Desktop", Presence.ONLINE),
        ("Laptop", Presence.ONLINE),
        ("Media-PC", Presence.ONLINE),
    ]
    assert snap.any_online
    assert [c.clock_off for c in snap.copies] == [False, False, True]
    p.event("in1", closed(heard=clock.monotonic()))
    p.event("c1", closed(session.LOST, heard=clock.monotonic()))
    snap = p.snapshot()
    assert [c.presence for c in snap.copies] == [
        Presence.AWAY,  # it called in: nothing here to try
        Presence.RECONNECTING,
        Presence.ONLINE,
    ]
    p.event("c2", closed(heard=clock.monotonic()))
    assert not p.snapshot().any_online


def test_the_members_names_follow_the_cluster_and_an_unpaired_copy_is_dropped():
    p, _ = started()
    call(p, HOST, "c1", LAPTOP)
    p.accepted("in1")
    p.event("in1", ready(DESKTOP))
    acts = p.set_members({LAPTOP: "Old laptop", DESKTOP: "Desktop", ME: "Studio-PC"})
    assert acts == []
    assert [c.name for c in p.snapshot().copies] == ["Desktop", "Old laptop"]
    acts = p.set_members({LAPTOP: "Old laptop"})
    assert acts == [Drop("in1", UNPAIRED)]
    assert [c.name for c in p.snapshot().copies] == ["Old laptop"]


def test_a_computer_ready_before_its_join_reached_peers_has_no_line_until_it_does():
    p, _ = started(members={})
    p.accepted("in1")
    p.event("in1", ready(LAPTOP, log_format=2))
    assert p.snapshot().copies == ()
    p.set_members({LAPTOP: "Laptop"})
    line = copy(p, LAPTOP)
    assert (line.presence, line.newer_format) == (Presence.ONLINE, False)  # told at its next


def test_a_member_whose_connection_is_dropped_by_unpairing_is_not_tried_by_its_target():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    assert p.set_members({DESKTOP: "Desktop"}) == [Drop("c1", UNPAIRED)]
    assert target(p, HOST).state is Try.DUE  # an address the person added: still tried


# ---------- Last seen, as the app shows dates

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)  # 9:00 AM in Chicago


@pytest.mark.parametrize(
    ("seen", "zone", "text"),
    [
        (NOW - timedelta(minutes=1), CHICAGO, "Last seen 8:59 AM"),
        (NOW - timedelta(minutes=1), UTC, "Last seen 2:59 PM"),
        (NOW, CHICAGO, "Last seen 9:00 AM"),
        (datetime(2026, 12, 11, 6, 0, tzinfo=UTC), CHICAGO, "Last seen 12:00 AM"),  # midnight
        (datetime(2026, 12, 10, 18, 0, tzinfo=UTC), CHICAGO, "Last seen yesterday"),  # noon
        (datetime(2026, 12, 11, 5, 59, tzinfo=UTC), CHICAGO, "Last seen yesterday"),  # 11:59 PM
        (datetime(2026, 12, 10, 6, 0, tzinfo=UTC), CHICAGO, "Last seen yesterday"),
        (datetime(2026, 12, 10, 5, 59, tzinfo=UTC), CHICAGO, "Last seen Dec 9"),
        (datetime(2026, 12, 9, 20, 0, tzinfo=UTC), CHICAGO, "Last seen Dec 9"),
        (datetime(2026, 1, 1, 6, 0, tzinfo=UTC), CHICAGO, "Last seen Jan 1"),
        (datetime(2026, 1, 1, 5, 0, tzinfo=UTC), CHICAGO, "Last seen Dec 31, 2025"),
        (NOW - timedelta(days=365), CHICAGO, "Last seen Dec 11, 2025"),
        (NOW - timedelta(days=3650), CHICAGO, "Last seen Dec 13, 2016"),
        (NOW + timedelta(days=1), CHICAGO, "Last seen Dec 12"),  # the clock was set back since
        (NOW + timedelta(days=30), CHICAGO, "Last seen Jan 10, 2027"),
        # a time seen in UTC as today is yesterday in Chicago, and in Kiritimati (UTC+14)
        (datetime(2026, 12, 11, 3, 0, tzinfo=UTC), UTC, "Last seen 3:00 AM"),
        (datetime(2026, 12, 11, 3, 0, tzinfo=UTC), CHICAGO, "Last seen yesterday"),
        (datetime(2026, 12, 11, 3, 0, tzinfo=UTC), KIRITIMATI, "Last seen yesterday"),
        (datetime(2026, 12, 11, 3, 0, tzinfo=UTC), ZoneInfo("Etc/GMT+12"), "Last seen yesterday"),
        (None, CHICAGO, "Not seen yet"),
    ],
)  # fmt: skip
def test_last_seen_is_a_time_today_yesterday_or_a_date_with_its_year_when_another(seen, zone, text):
    assert last_seen_text(seen, NOW, zone) == text


@pytest.mark.parametrize(
    ("now", "seen", "text"),
    [
        # New Year's in Chicago: 12:30 AM on Jan 1
        (datetime(2027, 1, 1, 6, 30, tzinfo=UTC), datetime(2027, 1, 1, 5, 50, tzinfo=UTC),
         "Last seen yesterday"),
        (datetime(2027, 1, 1, 6, 30, tzinfo=UTC), datetime(2026, 12, 31, 5, 0, tzinfo=UTC),
         "Last seen Dec 30, 2026"),
        # the days daylight saving time starts and ends (23 and 25 hours long)
        (datetime(2026, 3, 9, 5, 30, tzinfo=UTC), datetime(2026, 3, 8, 6, 0, tzinfo=UTC),
         "Last seen yesterday"),
        (datetime(2026, 3, 9, 5, 30, tzinfo=UTC), datetime(2026, 3, 8, 5, 59, tzinfo=UTC),
         "Last seen Mar 7"),
        (datetime(2026, 11, 2, 6, 30, tzinfo=UTC), datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
         "Last seen yesterday"),
        (datetime(2026, 11, 2, 6, 30, tzinfo=UTC), datetime(2026, 11, 1, 4, 59, tzinfo=UTC),
         "Last seen Oct 31"),
        # Feb 29 of a leap year, a year on
        (datetime(2029, 3, 1, 18, 0, tzinfo=UTC), datetime(2028, 2, 29, 18, 0, tzinfo=UTC),
         "Last seen Feb 29, 2028"),
    ],
)  # fmt: skip
def test_last_seen_across_new_year_and_daylight_saving(now, seen, text):
    assert last_seen_text(seen, now, CHICAGO) == text


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def test_every_month_has_its_short_name():
    end = datetime(2026, 12, 31, tzinfo=UTC)
    names = [
        last_seen_text(datetime(2026, m, 15, 18, 0, tzinfo=UTC), end, UTC) for m in range(1, 13)
    ]
    assert names == [f"Last seen {m} 15" for m in MONTHS]


def test_last_seen_is_english_whatever_the_systems_time_locale():
    """Qt sets the C library's locale from the system's at start (on Unix), and strftime's month
    names would follow it: the names are MusiKata's own."""
    seen = datetime(2026, 5, 2, 18, 0, tzinfo=UTC)
    before = locale.setlocale(locale.LC_TIME)
    tried = []
    try:
        for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "ja_JP.UTF-8", "tr_TR.UTF-8", "C.UTF-8", "C"):
            try:
                locale.setlocale(locale.LC_TIME, name)
            except locale.Error:
                continue
            tried.append(name)
            assert last_seen_text(seen, NOW, UTC) == "Last seen May 2"
            assert last_seen_text(NOW - timedelta(hours=2), NOW, UTC) == "Last seen 1:00 PM"
    finally:
        locale.setlocale(locale.LC_TIME, before)
    assert tried


def test_a_zone_of_none_is_the_systems():
    seen = NOW - timedelta(minutes=1)
    assert last_seen_text(seen, NOW) == last_seen_text(seen, NOW, seen.astimezone().tzinfo)


# ---------- clocks


@pytest.mark.parametrize(
    ("offset_ms", "off"),
    [
        (0, False),
        (4 * MINUTE + 59_000, False),
        (5 * MINUTE, False),
        (5 * MINUTE + 1, True),
        (5 * MINUTE + 1000, True),
        (3 * 3600 * 1000, True),
    ],
)
@pytest.mark.parametrize("sign", [1, -1])
def test_a_copys_clock_is_off_past_5_minutes_either_way(offset_ms, off, sign):
    p, _ = started()
    call(p, HOST, "c1", LAPTOP)
    p.event("c1", ClockCompared(sign * offset_ms, session.clock_off(sign * offset_ms)))
    line = copy(p, LAPTOP)
    assert (line.offset_ms, line.clock_off, line.clock_ok) == (sign * offset_ms, off, not off)


def test_a_copys_clock_waits_until_its_first_comparison():
    """Until its first comparison a copy's clock is unknown, and its sync waits as for a clock
    off (A8.6): ready is not enough."""
    p, clock = started()
    assert not copy(p, LAPTOP).clock_ok  # away
    call(p, HOST, "c1", LAPTOP)
    line = copy(p, LAPTOP)
    assert (line.presence, line.offset_ms, line.clock_off, line.clock_ok) == (
        Presence.ONLINE,
        None,
        False,
        False,
    )
    p.event("c1", ClockCompared(5 * MINUTE, False))
    assert copy(p, LAPTOP).clock_ok
    p.event("c1", ClockCompared(-5 * MINUTE - 1, True))
    line = copy(p, LAPTOP)
    assert (line.clock_off, line.clock_ok) == (True, False)
    p.event("c1", ClockCompared(0, False))
    p.event("c1", closed(heard=clock.monotonic()))
    p.accepted("in1")
    p.event("in1", ready(LAPTOP))  # connected again: unknown again until compared
    assert not copy(p, LAPTOP).clock_ok
    p.event("in1", ClockCompared(-4 * MINUTE, False))
    assert copy(p, LAPTOP).clock_ok


def test_a_clock_off_and_back_and_forgotten_once_offline():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    p.event("c1", ClockCompared(3 * 3600 * 1000, True))
    assert copy(p, LAPTOP).clock_off
    p.event("c1", ClockCompared(1000, False))
    assert not copy(p, LAPTOP).clock_off
    p.event("c1", ClockCompared(-6 * MINUTE, True))
    p.event("c1", closed(heard=clock.monotonic()))
    line = copy(p, LAPTOP)
    assert (line.offset_ms, line.clock_off) == (None, False)


@pytest.mark.parametrize(
    ("offset_ms", "text"),
    [
        (4 * MINUTE + 59_000, "5 minutes off"),
        (5 * MINUTE, "5 minutes off"),
        (5 * MINUTE + 1, "5 minutes off"),
        (5 * MINUTE + 1000, "5 minutes off"),
        (-5 * MINUTE - 1000, "5 minutes off"),
        (MINUTE, "1 minute off"),
        (59 * MINUTE + 29_000, "59 minutes off"),
        (59 * MINUTE + 31_000, "1 hour off"),
        (-90 * MINUTE, "2 hours off"),  # rounded half to even: 1.5 is 2
        (3 * 3600 * 1000, "3 hours off"),
        (-3 * 3600 * 1000, "3 hours off"),
        (47 * 3600 * 1000 + 29 * MINUTE, "47 hours off"),
        (48 * 3600 * 1000, "2 days off"),
        (-400 * 86_400_000, "400 days off"),
        (86_400_000 * 36_500, "36500 days off"),
    ],
)
def test_how_far_off_a_clock_is_in_minutes_hours_or_days(offset_ms, text):
    assert off_by_text(offset_ms) == text


def test_a_copys_clock_line_names_it():
    assert clock_off_text("Media-PC", 3 * 3600 * 1000) == "Media-PC's clock is 3 hours off"
    assert clock_off_text("Laptop", -6 * MINUTE) == "Laptop's clock is 6 minutes off"


# ---------- a newer log format, a new key


def test_a_copy_writing_a_newer_log_format_says_update_here_until_it_doesnt():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP, log_format=2)
    assert copy(p, LAPTOP).newer_format
    assert newer_format_text("Laptop") == "Laptop has a newer version. Update here to keep syncing."
    p.event("c1", closed(heard=clock.monotonic()))
    assert copy(p, LAPTOP).newer_format  # kept while away
    p.accepted("in1")
    p.event("in1", ready(LAPTOP, log_format=1))
    assert not copy(p, LAPTOP).newer_format


def test_a_copy_speaking_only_newer_versions_says_update_here_too():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    p.event("c1", closed(heard=clock.monotonic()))
    clock.advance(5.0)
    (c,) = connects(p.tick())
    p.opened(c.attempt, "c2")
    p.event("c2", closed(session.NEWER))  # it was updated, and speaks only a newer protocol
    assert copy(p, LAPTOP).newer_format
    assert target(p, HOST).retry_in == 5.0


def test_an_older_log_format_is_no_matter():
    p, _ = started(log_format=3)
    call(p, HOST, "c1", LAPTOP, log_format=2)
    assert not copy(p, LAPTOP).newer_format


def test_a_known_computer_with_a_new_key_says_so_until_it_connects_again():
    p, _ = started()
    p.accepted("in1")
    p.event("in1", closed(session.NEW_KEY, computer=LAPTOP))
    assert copy(p, LAPTOP).new_key
    assert new_key_text("Laptop") == "Laptop has a new key. Pair it again."
    p.accepted("in2")
    p.event("in2", closed(session.NEW_KEY, computer="e5e5e5e5-not-a-member"))
    assert [c.new_key for c in p.snapshot().copies] == [False, True, False]
    p.accepted("in3")
    p.event("in3", ready(LAPTOP))  # paired again: the key replaced in place
    assert not copy(p, LAPTOP).new_key


# ---------- never reached, and a firewall that may be blocking


def test_the_first_connection_accepted_clears_never_reached_and_saves_it_once():
    p, _ = started()
    assert p.snapshot().never_reached
    assert p.accepted("in1") == [SaveReached()]
    assert not p.snapshot().never_reached
    assert p.accepted("in2") == []


def test_a_computer_reached_before_says_nothing_to_save():
    p, _ = started(never_reached=False)
    assert p.accepted("in1") == []


def test_a_copy_that_cant_be_connected_to_may_be_blocked_by_a_firewall():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    p.event("c1", closed(heard=clock.monotonic()))
    for n in range(1, BLOCKED_AFTER + 1):
        clock.advance(target(p, HOST).retry_in)
        (c,) = connects(p.tick())
        assert not copy(p, LAPTOP).blocked
        p.failed(c.attempt)
        assert copy(p, LAPTOP).blocked == (n >= BLOCKED_AFTER)
        assert target(p, HOST).blocked == (n >= BLOCKED_AFTER)
    clock.advance(target(p, HOST).retry_in)
    (c,) = connects(p.tick())
    assert copy(p, LAPTOP).blocked  # still, while tried again
    p.opened(c.attempt, "c2")
    p.event("c2", ready(LAPTOP))
    assert not copy(p, LAPTOP).blocked


def test_an_instance_no_one_could_reach_is_blocked_with_no_copy_named():
    p, clock = started()
    (c,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    for _ in range(BLOCKED_AFTER):
        p.failed(c.attempt)
        clock.advance(target(p, c.target).retry_in)
        (c,) = connects(p.tick())
    s = target(p, c.target)
    assert s.blocked and s.computer is None
    assert not any(line.blocked for line in p.snapshot().copies)
    p.turn_off()
    assert p.snapshot().targets == ()


def test_nothing_is_blocked_or_reconnecting_while_sync_is_off():
    p, clock = started()
    _fail_n(p, clock, BLOCKED_AFTER + 1)
    p.turn_off()
    s = target(p, HOST)
    assert (s.blocked, s.retry_in) == (False, None)


# ---------- refusals: the listing, Explain, and a copy that refused this computer

FP = "ab" * 32
FP2 = "cd" * 32


def refused_in(p, conn, reason, *, computer=LAPTOP, fingerprint=FP, address="192.168.1.50:51000"):
    p.accepted(conn, address)
    return p.event(conn, closed(reason, computer=computer, fingerprint=fingerprint))


@pytest.mark.parametrize("reason", sorted(REFUSALS))
@pytest.mark.parametrize("computer", [LAPTOP, "e5e5e5e5-0000-4000-8000-000000000005", None])
def test_every_refusal_of_a_callers_proof_is_listed_with_its_precise_reason(reason, computer):
    p, clock = started()
    fingerprint = None if reason == session.BAD_PROOF else FP.upper()
    assert refused_in(p, "in1", reason, computer=computer, fingerprint=fingerprint) == []
    (r,) = p.snapshot().refusals
    key = FP if fingerprint else "address:192.168.1.50:51000"
    assert (r.key, r.reason, r.address, r.computer, r.fingerprint, r.at, r.attempts) == (
        key, reason, "192.168.1.50:51000", computer, fingerprint and FP, clock.now(), 1,
    )  # fmt: skip
    assert r.explained_for is None


@pytest.mark.parametrize(
    "ev",
    [
        closed(session.LOST),
        closed(session.TIMED_OUT),
        closed(session.MALFORMED),
        closed(session.OUT_OF_STEP),
        closed(session.NOT_ACCEPTED, by_other=True),
        closed(session.NOT_IN_CLUSTER, by_other=True, computer=LAPTOP),
        closed(session.DONE),
    ],
)
def test_a_connection_closed_for_anything_but_a_refusal_here_is_not_listed(ev):
    p, _ = started()
    p.accepted("in1", "10.0.0.9:50000")
    p.event("in1", ev)
    assert p.snapshot().refusals == ()


def test_a_ready_connection_closed_is_never_a_refusal():
    p, _ = started()
    p.accepted("in1", "10.0.0.9:50000")
    p.event("in1", ready(LAPTOP))
    p.event("in1", closed(session.NOT_IN_CLUSTER, computer=LAPTOP, fingerprint=FP))
    assert p.snapshot().refusals == ()


@pytest.mark.parametrize(
    ("reason", "computer", "listed"),
    [
        (session.NOT_IN_CLUSTER, None, False),  # a stranger heard announcing: any other library's
        (session.REMOVED, None, False),
        (session.THIS_COMPUTER, None, False),
        (session.NOT_IN_CLUSTER, LAPTOP, True),  # a welcome naming another id than its key's
        (session.ANOTHER_LIBRARY, LAPTOP, True),
    ],
)
def test_a_callers_own_refusal_is_listed_only_when_the_other_claimed_an_id(
    reason, computer, listed
):
    p, _ = started()
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "c1")
    p.event("c1", closed(reason, computer=computer, fingerprint=FP))
    got = [(r.reason, r.address, r.computer) for r in p.snapshot().refusals]
    assert got == ([(reason, "192.168.1.37:22718", computer)] if listed else [])


def test_an_instances_refusal_is_listed_by_its_name():
    p, _ = started()
    (c,) = connects(p.heard("5b1c5b1c5b1c5b1c"))
    p.opened(c.attempt, "c1")
    p.event("c1", closed(session.ANOTHER_LIBRARY, computer=DESKTOP, fingerprint=FP))
    assert p.snapshot().refusals[0].address == "5b1c5b1c5b1c5b1c"


def test_a_key_refused_again_is_one_line_its_latest_attempt_counted():
    p, clock = started()
    refused_in(p, "in1", session.NOT_IN_CLUSTER, fingerprint=FP)
    run(p, clock, 60.0)
    refused_in(p, "in2", session.REMOVED, computer=DESKTOP, fingerprint=FP.upper(),
               address="10.8.0.4:40000")  # fmt: skip
    run(p, clock, 60.0)
    refused_in(p, "in3", session.NEW_KEY, fingerprint=FP2)
    refused_in(p, "in4", session.BAD_PROOF, fingerprint=None, address="10.0.0.7:1")
    refused_in(p, "in5", session.BAD_PROOF, fingerprint=None, address="10.0.0.8:1")
    lines = p.snapshot().refusals
    assert [(r.key, r.attempts) for r in lines] == [
        (FP2, 1),
        ("address:10.0.0.7:1", 1),
        ("address:10.0.0.8:1", 1),
        (FP, 2),
    ]
    old = lines[-1]
    assert (old.reason, old.computer, old.address) == (session.REMOVED, DESKTOP, "10.8.0.4:40000")
    assert old.at == clock.now() - timedelta(seconds=60)


def test_dismiss_takes_a_line_off_and_ends_its_explain_and_a_later_attempt_lists_it_again():
    p, _ = started()
    refused_in(p, "in1", session.NOT_IN_CLUSTER)
    refused_in(p, "in2", session.NOT_IN_CLUSTER, fingerprint=FP2)
    p.explain(FP)
    p.explain(FP2)
    assert p.dismiss(FP) == []
    assert [r.key for r in p.snapshot().refusals] == [FP2]
    assert p.explaining() == {FP2}
    assert p.dismiss(FP) == [] and p.dismiss("address:nowhere") == []
    refused_in(p, "in3", session.NOT_IN_CLUSTER)
    assert {r.key: r.attempts for r in p.snapshot().refusals} == {FP: 1, FP2: 1}
    refused_in(p, "in4", session.BAD_PROOF, fingerprint=None, address="10.0.0.7:1")
    p.dismiss("address:10.0.0.7:1")
    assert {r.key for r in p.snapshot().refusals} == {FP, FP2}


def test_explain_lasts_10_minutes_on_the_monotonic_clock_and_again_when_pressed_again():
    p, clock = started()
    assert p.explaining() == frozenset()
    refused_in(p, "in1", session.NEW_KEY)
    p.explain(FP.upper())
    assert p.explaining() == {FP}
    assert p.snapshot().refusals[0].explained_for == EXPLAIN_FOR == 600.0
    run(p, clock, 599.0)
    assert p.explaining() == {FP}
    assert p.snapshot().refusals[0].explained_for == pytest.approx(1.0)
    p.explain(FP)  # pressed again: 10 more minutes
    run(p, clock, 599.9)
    assert p.explaining() == {FP}
    run(p, clock, 0.1)
    assert p.explaining() == frozenset()
    assert p.snapshot().refusals[0].explained_for is None


def test_explain_is_kept_by_the_monotonic_clock_not_the_utc_one():
    p, clock = started()
    p.explain(FP)
    clock.set_back(3600)
    assert p.explaining() == {FP}
    clock.sleep(7200)  # asleep: the monotonic clock stood still
    assert p.explaining() == {FP}


def test_an_explains_end_is_a_deadline():
    p, clock = started()
    run(p, clock, 2.0)
    p.explain(FP)
    run(p, clock, 599.0)
    assert p.deadline == clock.monotonic() + 1.0


def test_explain_needs_a_key():
    p, _ = started()
    with pytest.raises(ValueError, match="needs a key"):
        p.explain("")


def test_explain_works_with_sync_off_and_listings_outlast_it():
    p, _ = started()
    refused_in(p, "in1", session.REMOVED)
    p.turn_off()
    p.explain(FP)
    assert p.explaining() == {FP} and len(p.snapshot().refusals) == 1


def _refused_by_laptop(p, clock, detail=""):
    call(p, HOST, "c1", LAPTOP)
    p.event("c1", closed(heard=clock.monotonic()))
    c = next_try(p, clock)
    p.opened(c.attempt, "c2")
    p.event("c2", closed(session.NOT_ACCEPTED, by_other=True, detail=detail))


@pytest.mark.parametrize(
    "detail", ["", session.NOT_IN_CLUSTER, session.NEW_KEY, session.REMOVED, "something newer"]
)
def test_a_copy_that_refused_this_computer_says_so_with_the_reason_it_explained(detail):
    p, clock = started()
    _refused_by_laptop(p, clock, detail)
    line = copy(p, LAPTOP)
    assert (line.refused, line.presence) == (detail, Presence.RECONNECTING)
    assert target(p, HOST).refused == detail
    assert p.snapshot().refusals == ()  # its refusal, not this computer's


def test_a_refusing_copy_is_never_a_firewall_blocking_it_and_is_tried_again():
    p, clock = started()
    _refused_by_laptop(p, clock)
    for n in range(BLOCKED_AFTER + 2):
        c = next_try(p, clock)
        p.opened(c.attempt, f"r{n}")
        p.event(f"r{n}", closed(session.NOT_ACCEPTED, by_other=True))
        assert not copy(p, LAPTOP).blocked and copy(p, LAPTOP).refused == ""
    assert target(p, HOST).failures == BLOCKED_AFTER + 3
    c = next_try(p, clock)
    p.failed(c.attempt)  # now unreachable: no longer a refusal, maybe a firewall
    line = copy(p, LAPTOP)
    assert (line.refused, line.blocked) == (None, True)


def test_a_refusal_clears_once_the_copy_is_ready_again():
    p, clock = started()
    _refused_by_laptop(p, clock, session.NEW_KEY)
    c = next_try(p, clock)
    p.opened(c.attempt, "c3")
    assert copy(p, LAPTOP).refused == session.NEW_KEY  # connecting: still says it
    p.event("c3", ready(LAPTOP))
    assert copy(p, LAPTOP).refused is None and target(p, HOST).refused is None


def test_a_refusing_copy_online_by_another_connection_says_nothing_of_it():
    p, clock = started()
    _refused_by_laptop(p, clock)
    p.accepted("in1")
    p.event("in1", ready(LAPTOP))
    assert copy(p, LAPTOP).refused is None


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        ("", "Desktop refused this computer"),
        (session.NOT_IN_CLUSTER, "Desktop refused this computer: this computer isn't paired there"),
        (session.REMOVED, "Desktop refused this computer: this computer was unpaired"),
        (session.NEW_KEY,
         "Desktop refused this computer: it knows this computer by another key. Pair it again."),
        (session.ANOTHER_LIBRARY, "Desktop refused this computer: another library is open there"),
        (session.BAD_PROOF, "Desktop refused this computer: this computer's key didn't check out"),
        (session.THIS_COMPUTER, "Desktop refused this computer: this computer has the same key"),
        ("a newer reason", "Desktop refused this computer: a newer reason"),
    ],
)  # fmt: skip
def test_a_refusals_line_says_who_refused_and_why_when_explained(reason, text):
    assert refused_text("Desktop", reason) == text


# ---------- two copies calling each other at once


@pytest.mark.parametrize(
    ("a_id", "b_id", "kept"),
    [
        (LAPTOP, ME, "a→b"),
        (ME, LAPTOP, "b→a"),
        # ids are compared exactly as written (A2.8 writes lower case): an id in capitals sorts
        # before every lower-case one, so both sides still choose the same
        (LAPTOP.upper(), ME, "a→b"),
        (ME.upper(), LAPTOP, "a→b"),
        (ME, LAPTOP.upper(), "b→a"),
    ],
)
@pytest.mark.parametrize(
    "order",
    [
        ("a out", "a in", "b out", "b in"),
        ("a in", "a out", "b in", "b out"),
        ("a out", "b out", "a in", "b in"),
        ("b in", "a in", "b out", "a out"),
    ],
)
def test_two_copies_calling_each_other_at_once_keep_the_same_connection(a_id, b_id, kept, order):
    """A calls B on "a→b" and B calls A on "b→a"; each side sees both ready, in any order, and
    both drop the one the higher id made."""
    a, _ = started(me=a_id, members={b_id: "B"})
    b, _ = started(me=b_id, members={a_id: "A"})
    (ca,) = connects(a.add_address("10.0.0.2", PORT))
    (cb,) = connects(b.add_address("10.0.0.1", PORT))
    a.opened(ca.attempt, "a→b")
    a.accepted("b→a")
    b.opened(cb.attempt, "b→a")
    b.accepted("a→b")
    dropped = {"a": [], "b": []}
    for step in order:
        side, way = step.split()
        p, other = (a, b_id) if side == "a" else (b, a_id)
        conn = (
            ("a→b" if way == "out" else "b→a")
            if side == "a"
            else ("b→a" if way == "out" else "a→b")
        )
        dropped[side] += [d.conn for d in drops(p.event(conn, ready(other)))]
    other_one = "b→a" if kept == "a→b" else "a→b"
    assert dropped == {"a": [other_one], "b": [other_one]}
    for p in (a, b):
        assert [c.presence for c in p.snapshot().copies] == [Presence.ONLINE]


def test_the_connection_dropped_for_the_other_says_so_and_its_target_waits_while_online():
    p, clock = started()  # ME is higher than LAPTOP: Laptop's call is kept
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "out")
    p.accepted("in")
    p.event("in", ready(LAPTOP))
    assert p.event("out", ready(LAPTOP)) == [Drop("out", OTHER_KEPT)]
    s = target(p, HOST)
    assert (s.state, s.computer) == (Try.DUE, LAPTOP)
    assert [a for _, a in run(p, clock, 600.0)] == []  # online by the other: not tried
    assert copy(p, LAPTOP).presence is Presence.ONLINE
    p.event("in", closed(heard=clock.monotonic()))
    assert copy(p, LAPTOP).presence is Presence.RECONNECTING
    assert len(connects([a for _, a in run(p, clock, 5.0)])) == 1


def test_a_higher_ids_call_already_kept_is_dropped_for_the_lower_ids():
    p, _ = started()  # ME is lower than DESKTOP: this side's call is kept
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.accepted("in")
    p.event("in", ready(DESKTOP))
    p.opened(c.attempt, "out")
    assert p.event("out", ready(DESKTOP)) == [Drop("in", OTHER_KEPT)]
    assert copy(p, DESKTOP).presence is Presence.ONLINE
    assert target(p, HOST).state is Try.REACHED


def test_two_connections_the_same_way_keep_the_first():
    p, _ = started()
    p.accepted("in1")
    p.accepted("in2")
    p.event("in1", ready(LAPTOP))
    assert p.event("in2", ready(LAPTOP)) == [Drop("in2", OTHER_KEPT)]
    a, b = connects(p.add_address(HOST.host, HOST.port) + p.heard("5b1c"))
    p.accepted("in3")
    p.event("in3", ready(DESKTOP))
    p.opened(a.attempt, "o1")
    p.opened(b.attempt, "o2")
    # both calls of this side, to Desktop (higher): the first ready is kept, the second dropped
    assert p.event("o1", ready(DESKTOP)) == [Drop("in3", OTHER_KEPT)]
    assert p.event("o2", ready(DESKTOP)) == [Drop("o2", OTHER_KEPT)]
    assert p.event("in2", closed()) == []  # already dropped: passed by


def test_a_dropped_connections_ready_still_tells_its_log_format():
    p, _ = started()
    p.accepted("in")
    p.event("in", ready(LAPTOP))
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "out")
    p.event("out", ready(LAPTOP, log_format=2))
    assert copy(p, LAPTOP).newer_format


# ---------- sleeps, network changes and clocks going back


@pytest.mark.parametrize(
    ("how", "seconds", "is_sleep"),
    [
        ("sleep", 29.9, False),  # the UTC clock ran ahead of a stopped monotonic one
        ("sleep", 30.0, True),
        ("sleep", 3 * 86_400, True),
        ("stall", 34.9, False),  # the monotonic clock ran on: a tick of 5 s, and 30 more
        ("stall", 35.0, True),
        ("stall", 3600, True),
        ("set back", 3600, False),  # the UTC clock set back: no sleep
        ("set back", 30, False),
    ],
)
def test_a_sleep_is_a_gap_past_a_tick_of_30_seconds_on_either_clock(how, seconds, is_sleep):
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    before = clock.now()
    {"sleep": clock.sleep, "stall": clock.stall, "set back": clock.set_back}[how](seconds)
    acts = p.tick()
    if is_sleep:
        assert acts == [Drop("c1", SLEPT), Connect(2, HOST)]
        assert copy(p, LAPTOP).last_seen == before
        assert copy(p, LAPTOP).presence is Presence.CONNECTING
    else:
        assert acts == []
        assert copy(p, LAPTOP).presence is Presence.ONLINE


@pytest.mark.parametrize(
    ("mono_gap", "wall_gap", "is_sleep"),
    [
        (5, 5, False),
        (34.9, 34.9, False),
        (35, 35, True),
        (0, 29.9, False),
        (0, 30, True),
        (10, 40, True),
        (10, -3600, False),
        (-1, -1, False),  # a monotonic clock going back (never, but no sleep)
        (40, -40, True),
    ],
)
def test_slept_reads_both_clocks(mono_gap, wall_gap, is_sleep):
    assert slept(mono_gap, wall_gap) is is_sleep


def test_a_sleep_seen_by_any_call_reconnects_everything_at_once():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    p.accepted("in1")
    p.event("in1", ready(DESKTOP))
    connects(p.heard("5b1c"))  # trying, never answered
    _fail_n(p, clock, 4, host=Address("10.8.0.3", PORT))
    clock.sleep(8 * 3600)
    acts = p.heard("6c2d")  # the first call after waking
    assert sorted(d.conn for d in drops(acts)) == ["c1", "in1"]
    assert {d.reason for d in drops(acts)} == {SLEPT}
    assert {c.target for c in connects(acts)} == {
        HOST,
        Instance("5b1c"),
        Address("10.8.0.3", PORT),
        Instance("6c2d"),
    }
    assert all(s.failures == 0 for s in p.snapshot().targets)


def test_a_network_change_reconnects_everything_at_once_last_seen_now():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    clock.advance(4.0)
    acts = p.network_changed()
    assert acts == [Drop("c1", NETWORK), Connect(2, HOST)]
    assert copy(p, LAPTOP).last_seen == clock.now()


def test_a_network_change_while_off_does_nothing():
    p, _ = make()
    assert p.network_changed() == []


def test_a_sleep_while_off_is_no_sleep_when_turned_on():
    p, clock = make()
    p.add_address(HOST.host, HOST.port)
    clock.sleep(3600)
    assert p.turn_on() == [Listen(PORT), Connect(1, HOST)]


def test_the_last_seen_is_by_the_monotonic_clock_when_the_utc_one_went_back():
    p, clock = started()
    call(p, HOST, "c1", LAPTOP)
    heard = clock.monotonic()
    clock.advance(20.0)
    clock.set_back(7200)
    p.event("c1", closed(session.TIMED_OUT, heard=heard))
    assert copy(p, LAPTOP).last_seen == clock.now() - timedelta(seconds=20)


# ---------- the deadline


def test_the_deadline_is_the_next_thing_due_and_at_most_a_tick_away():
    p, clock = started()
    now = clock.monotonic()
    assert p.deadline == now + 5.0
    p.bind_failed(True)  # not opening: passed by
    _fail_n(p, clock, 1)
    assert p.deadline == now + 5.0
    clock.advance(1.0)
    p.tick()
    assert p.deadline == now + 5.0  # the try, 4 s on; the tick 5 s on from now
    clock.advance(4.0)
    p.tick()
    assert p.deadline == clock.monotonic() + 5.0  # trying: only the tick


def test_the_ports_retry_is_a_deadline():
    p, clock = make()
    p.turn_on()
    clock.advance(1.0)
    p.bind_failed(True)
    assert p.deadline == clock.monotonic() + 5.0
    for _ in range(11):
        clock.advance(5.0)
        p.tick()
    clock.advance(4.0)
    p.tick()
    assert p.deadline == clock.monotonic() + 1.0


# ---------- any sequence of calls

OPS = st.one_of(
    st.tuples(st.just("advance"), st.sampled_from([0.0, 1.0, 5.0, 60.0])),
    st.tuples(st.just("sleep"), st.sampled_from([10.0, 3600.0])),
    st.tuples(st.just("set back"), st.sampled_from([60.0, 3600.0])),
    st.tuples(st.just("on"), st.none()),
    st.tuples(st.just("off"), st.none()),
    st.tuples(st.just("bound"), st.none()),
    st.tuples(st.just("bind failed"), st.booleans()),
    st.tuples(st.just("port"), st.sampled_from([PORT, 40000])),
    st.tuples(st.just("heard"), st.sampled_from(["i1", "i2", INSTANCE])),
    st.tuples(st.just("gone"), st.sampled_from(["i1", "i2"])),
    st.tuples(st.just("add"), st.sampled_from(["10.0.0.1", "10.0.0.2"])),
    st.tuples(st.just("remove"), st.sampled_from(["10.0.0.1", "10.0.0.2"])),
    st.tuples(st.just("opened"), st.integers(1, 12)),
    st.tuples(st.just("failed"), st.integers(1, 12)),
    st.tuples(st.just("accepted"), st.integers(1, 3)),
    st.tuples(
        st.just("ready"),
        st.tuples(
            st.sampled_from(["o1", "o2", "o3", "in1", "in2", "in3"]),
            st.sampled_from([LAPTOP, DESKTOP, MEDIA]),
            st.sampled_from([1, 2]),
        ),
    ),  # fmt: skip
    st.tuples(
        st.just("closed"),
        st.tuples(
            st.sampled_from(["o1", "o2", "o3", "in1", "in2", "in3"]),
            st.sampled_from(
                [
                    session.LOST,
                    session.THIS_COMPUTER,
                    session.NOT_IN_CLUSTER,
                    session.NEW_KEY,
                    session.NEWER,
                ]
            ),
        ),
    ),  # fmt: skip
    st.tuples(
        st.just("clock"),
        st.tuples(st.sampled_from(["o1", "in1"]), st.integers(-10 * MINUTE, 10 * MINUTE)),
    ),
    st.tuples(st.just("network"), st.none()),
    st.tuples(st.just("explain"), st.sampled_from([FP, FP2])),
    st.tuples(st.just("dismiss"), st.sampled_from([FP, FP2, "address:"])),
    st.tuples(
        st.just("refused"),
        st.tuples(
            st.sampled_from(["in1", "in2", "o1"]),
            st.sampled_from(sorted(REFUSALS)),
            st.sampled_from([FP, FP2, None]),
            st.booleans(),
        ),
    ),  # fmt: skip
    st.tuples(st.just("tick"), st.none()),
    st.tuples(st.just("members"), st.booleans()),
)


@settings(deadline=None)
@given(st.lists(OPS, max_size=60))
def test_any_sequence_of_calls_keeps_one_connection_per_copy_and_tries_only_what_it_should(ops):
    p, clock = make()
    attempts: dict[int, object] = {}
    opened = 0
    live: set[object] = set()  # connections the edge holds
    for op, arg in ops:
        acts = []
        if op == "advance":
            clock.advance(arg)
        elif op == "sleep":
            clock.sleep(arg)
        elif op == "set back":
            clock.set_back(arg)
        elif op == "on":
            acts = p.turn_on()
        elif op == "off":
            acts = p.turn_off()
        elif op == "bound":
            acts = p.bound(p.snapshot().port.number)
        elif op == "bind failed":
            acts = p.bind_failed(arg)
        elif op == "port":
            acts = p.set_port(arg)
        elif op == "heard":
            acts = p.heard(arg)
        elif op == "gone":
            acts = p.gone(arg)
        elif op == "add":
            acts = p.add_address(arg, PORT)
        elif op == "remove":
            acts = p.remove_address(arg, PORT)
        elif op == "opened" and arg in attempts:
            opened += 1
            conn = f"o{opened}"
            live.add(conn)
            acts = p.opened(arg, conn)
        elif op == "failed":
            acts = p.failed(arg)
        elif op == "accepted":
            live.add(f"in{arg}")
            acts = p.accepted(f"in{arg}")
        elif op == "ready" and arg[0] in live:
            acts = p.event(arg[0], ready(arg[1], arg[2]))
        elif op == "closed" and arg[0] in live:
            live.discard(arg[0])
            acts = p.event(arg[0], closed(arg[1], computer=LAPTOP, heard=clock.monotonic()))
        elif op == "clock":
            acts = p.event(arg[0], ClockCompared(arg[1], session.clock_off(arg[1])))
        elif op == "network":
            acts = p.network_changed()
        elif op == "explain":
            acts = p.explain(arg)
        elif op == "dismiss":
            acts = p.dismiss(arg)
        elif op == "refused" and arg[0] in live:
            live.discard(arg[0])
            ev = closed(arg[1], by_other=arg[3], computer=LAPTOP, fingerprint=arg[2])
            acts = p.event(arg[0], ev)
        elif op == "tick":
            acts = p.tick()
        elif op == "members":
            acts = p.set_members(MEMBERS if arg else {DESKTOP: "Desktop"})
        snap = p.snapshot()
        for a in acts:
            if isinstance(a, Connect):
                assert snap.on and a.attempt not in attempts
                assert a.target != Instance(INSTANCE)
                attempts[a.attempt] = a.target
            elif isinstance(a, Drop):
                live.discard(a.conn)
            elif isinstance(a, Listen):
                assert a.port == snap.port.number
        # one ready connection per copy, and only while on
        ready_to = [c.computer for c in p._conns.values() if c.ready]
        assert len(ready_to) == len(set(ready_to))
        assert snap.on or not p._conns
        assert all(conn in live for conn in p._conns)
        if snap.on:
            assert p.deadline is not None and p.deadline <= clock.monotonic() + peers.TICK
        else:
            assert p.deadline is None and snap.port.state is PortState.OFF
        for line in snap.copies:
            assert (line.presence is Presence.ONLINE) == (line.computer in ready_to)
            assert line.offset_ms is None or line.presence is Presence.ONLINE
            assert not line.clock_ok or line.offset_ms is not None
        for s in snap.targets:
            assert s.retry_in is None or s.retry_in >= 0
            assert not (s.blocked and s.refused is not None)
        for r in snap.refusals:
            assert r.explained_for is None or 0 < r.explained_for <= EXPLAIN_FOR
            assert r.key == (r.fingerprint or f"address:{r.address}")
        assert p.explaining() <= {FP, FP2}


# ---------- deliveries, a copy out, and pairing's connections (#177's S3)

OWED = "ee" * 32
OTHER = "ff" * 32


def refused_by_us(p, reason, fp):
    (c,) = connects(p.add_address(HOST.host, HOST.port))
    p.opened(c.attempt, "c1", fp.upper())
    p.event("c1", closed(reason, fingerprint=fp))


@pytest.mark.parametrize("reason", [session.REMOVED, session.NOT_IN_CLUSTER])
def test_a_target_owed_a_removal_is_tried_again_until_delivered(reason):
    """A8.9: the computer a removal names is called until it holds it: refused here as not of
    the cluster, it waits its turn (5 s, doubling) instead of being passed by for good; once
    delivered, it is passed by."""
    p, clock = started()
    p.set_owed({OWED}, False)
    refused_by_us(p, reason, OWED)
    t = target(p, HOST)
    assert t.state is Try.DUE and t.failures == 1 and t.retry_in == 5.0
    clock.advance(5.0)
    assert len(connects(p.tick())) == 1
    p.opened(p._targets[HOST].attempt, "c2")
    p.event("c2", closed(reason, fingerprint=OWED))
    assert target(p, HOST).retry_in == 10.0
    p.set_owed(set(), False)  # delivered: passed by from now on, as not ours
    clock.advance(10.0)
    assert len(connects(p.tick())) == 1  # the cluster changed: tried once more
    p.opened(p._targets[HOST].attempt, "c3")
    p.event("c3", closed(reason, fingerprint=OWED))
    assert target(p, HOST).state is Try.NOT_OURS


def test_a_copy_out_calls_only_whom_it_owes_and_those_not_yet_known():
    """A8.9, R20.12: a copy whose key is out stops calling, but for the deliveries it owes; a
    target not yet known by a key is called once to learn whose it is."""
    p, clock = started()
    other = Address("10.0.0.9", PORT)
    owed = Address("10.0.0.8", PORT)
    fresh = Address("10.0.0.7", PORT)
    for i, (a, fp) in enumerate(((other, OTHER), (owed, OWED))):
        (c,) = connects(p.add_address(a.host, a.port))
        p.opened(c.attempt, f"k{i}", fp)
        p.event(f"k{i}", closed(session.LOST))
    p.set_owed({OWED}, True)
    assert p.out
    clock.advance(400.0)
    tried = {c.target for c in connects(p.tick() + p.add_address(fresh.host, fresh.port))}
    assert tried == {owed, fresh}


def test_the_cluster_changing_tries_again_what_was_passed_by_as_not_ours():
    """A8.9: a computer not of the cluster may be after a pairing or a record taken."""
    p, clock = started()
    refused_by_us(p, session.NOT_IN_CLUSTER, OTHER)
    assert target(p, HOST).state is Try.NOT_OURS
    assert (
        len(connects(p.set_members({**MEMBERS, "e5e5e5e5-0000-4000-8000-000000000005": "X"}))) == 1
    )


def test_a_change_that_leaves_the_members_and_their_keys_tries_nothing_again():
    """The review of S3, finding 11: every change of the records (a name, a delivery mark, a
    record learned) called each target passed by as not of the cluster again, at once; only the
    members or their keys changing does."""
    p, clock = started()
    refused_by_us(p, session.NOT_IN_CLUSTER, OTHER)
    renamed = {k: f"{v} 2" for k, v in MEMBERS.items()}
    for _ in range(5):
        assert connects(p.set_members(renamed)) == []
        assert target(p, HOST).state is Try.NOT_OURS
    assert len(connects(p.set_members(renamed, ["ab" * 32]))) == 1  # a member's key changed


def test_a_connection_handed_to_a_pairing_is_forgotten():
    """A8.8: a `pair` call is no copy's: its events are no longer peers'."""
    p, clock = started()
    p.accepted("in1", "10.0.0.5:5000")
    p.forget("in1")
    p.forget("in1")  # twice: nothing
    assert p.event("in1", closed(session.REMOVED, computer=LAPTOP, fingerprint=OTHER)) == []
    assert p.snapshot().refusals == ()


def test_owed_and_out_unchanged_change_nothing():
    p, clock = started()
    p.set_owed({OWED.upper()}, False)
    refused_by_us(p, session.REMOVED, OWED)
    before = target(p, HOST)
    p.set_owed({OWED}, False)
    assert target(p, HOST) == before
