"""Sync's network edge and its first engine (src/musikata_core/sync/net.py, engine.py; A8.5, A8.6,
R20.3, R20.4): two engines in one process, each on its own sync thread, over real TLS on loopback on
ports the system picks, the mDNS behind a fake network; then each edge case alone: a stranger, a
caller that never speaks, a TLS handshake cut short, the caps, a port in use, a copy restarting,
mDNS that can't start, sync off, a key that can't be used, the firewall's question; and the real
python-zeroconf announcing, browsing and taking back on loopback.

Why: this is the one place sync's logic meets sockets, and a mistake here is invisible to every
test of the logic: a port left open with sync off, an announcement that names the computer, a
caller that holds a connection forever, a copy that never reconnects (testing.md, "Shapes":
`sync.net`)."""

import asyncio
import errno
import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from waits import WAIT_S

from musikata_core.sync import engine, firewall, keys, net, peers, session, store
from musikata_core.sync.engine import Config, Engine
from musikata_core.sync.peers import Presence

pytestmark = pytest.mark.slow  # threads, sockets and TLS handshakes: tens of milliseconds each

LIBRARY = "7a1c0e1e-1111-4a4a-8888-000000000000"
IDS = {n: f"{n.lower():0<8}-0000-4000-8000-000000000000" for n in ("Studio", "Laptop", "Stranger")}
KEYS = {n: keys.key_from_seed(bytes([i]) * 32) for i, n in enumerate(IDS, 1)}
NAMES = {IDS[n]: n for n in IDS}


def members(*who):
    return session.Cluster(LIBRARY, {IDS[n]: keys.fingerprint(KEYS[n].public) for n in who})


PAIRED = members("Studio", "Laptop")


class ShiftClock:
    """The real clock, moved on by a test (both clocks together, so no sleep is seen)."""

    def __init__(self):
        self.offset = 0.0

    def now(self):
        return datetime.now(UTC) + timedelta(seconds=self.offset)

    def monotonic(self):
        return time.monotonic() + self.offset


class Mdns:
    """A fake network's mDNS: what one finder announces, every started finder hears, on its own
    engine's loop."""

    def __init__(self):
        self.finders = []
        self.announced = {}  # instance: port

    def tell(self, what, instance):
        for f in list(self.finders):
            f.loop.call_soon_threadsafe(f.callbacks[what], instance)


class FakeFinder:
    def __init__(self, mdns, fail=None):
        self.mdns, self.fail = mdns, fail
        self.calls = []
        self.mine = None

    async def start(self, heard, gone):
        self.calls.append("start")
        if self.fail:
            raise OSError(errno.EADDRINUSE, self.fail)
        self.loop, self.callbacks = asyncio.get_running_loop(), {"heard": heard, "gone": gone}
        self.mdns.finders.append(self)
        for instance in self.mdns.announced:
            heard(instance)

    async def announce(self, port, instance):
        self.calls.append(("announce", port, instance))
        self.mine = instance
        self.mdns.announced[instance] = port
        self.mdns.tell("heard", instance)

    async def unannounce(self):
        self.calls.append("unannounce")
        if self.mine is not None:
            self.mdns.announced.pop(self.mine, None)
            self.mdns.tell("gone", self.mine)
            self.mine = None

    async def resolve(self, instance):
        port = self.mdns.announced.get(instance)
        return None if port is None else ("127.0.0.1", port)

    async def stop(self):
        self.calls.append("stop")
        await self.unannounce()
        if self in self.mdns.finders:
            self.mdns.finders.remove(self)


def wait_until(condition, timeout=WAIT_S):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return condition()


@pytest.fixture
def make(tmp_path):
    """Engines made for a test, each closed at its end."""
    made = []

    def make_engine(who, cluster=PAIRED, config=None, finder=None, clock=None, **kw):
        folder = tmp_path / who / str(len(made))
        store.load_key(str(folder), new_key=lambda: KEYS[who])
        kw.setdefault("ask_firewall", lambda: "inactive\ninactive\n")
        e = Engine(
            str(folder),
            IDS[who],
            config or Config(on=True, port=0, name=who),
            cluster,
            NAMES,
            clock=clock or ShiftClock(),
            finder=finder,
            host="127.0.0.1",
            addresses=lambda: ["127.0.0.1"],
            **kw,
        )
        made.append(e)
        e.start()
        return e

    yield make_engine
    for e in made:
        e.close()


def port_of(e):
    assert wait_until(lambda: e.state().port is not None)
    return e.state().port


def copy(e, who):
    return next(c for c in e.state().peers.copies if c.computer == IDS[who])


def online(e, who):
    return copy(e, who).presence is Presence.ONLINE


def advance(e, seconds):
    """The engine's clock moved on by steps under a sleep's gap, each tick run on its thread."""
    while seconds > 0:
        step = min(seconds, 20.0)
        e.clock.offset += step
        e.call(e.net.tick)
        seconds -= step


def raw_tls(port, *, handshake=True):
    """A TCP connection to the port, through TLS when asked, that says nothing of its own."""
    s = socket.create_connection(("127.0.0.1", port), timeout=WAIT_S)
    if not handshake:
        return s
    return net.client_context().wrap_socket(s, server_hostname=None)


def closed_by_other(sock):
    """Whether the other side closed this socket: EOF, or a reset."""
    try:
        sock.settimeout(WAIT_S)
        while True:
            data = sock.recv(65536)
            if not data:
                return True
    except ConnectionResetError, ssl.SSLError, OSError:
        return True


# ---------- two copies


def test_two_copies_connect_over_tls_13_and_run_a_session_to_ready(make):
    """R20.4: every connection is TLS, each side's key checked against the fingerprint kept for
    it; an address added is tried at once (R20.3); the first connection accepted clears "never
    reached", handed to be saved (A8.7)."""
    reached = threading.Event()
    studio = make("Studio", on_reached=reached.set)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(laptop, "Studio") and online(studio, "Laptop"))
    assert reached.wait(WAIT_S)
    assert not studio.state().peers.never_reached
    assert studio.state().fingerprint == keys.fingerprint(KEYS["Studio"].public)
    links = studio.call(lambda: list(studio.net.links))
    [link] = links
    assert link.proved and link.session.ready and link.session.version == 1
    assert link.session.other == IDS["Laptop"]
    [mine] = laptop.call(lambda: list(laptop.net.links))
    assert mine.writer.get_extra_info("ssl_object").version() == "TLSv1.3"


def test_copies_hear_each_others_announcements_and_connect_on_their_own(make):
    """R20.3, A8.5: paired copies browse, connect to each instance heard, and know each other by
    their keys once connected; this computer's own announcement is passed by."""
    mdns = Mdns()
    studio = make("Studio", finder=FakeFinder(mdns), instance=lambda: "0" * 16)
    laptop = make("Laptop", finder=FakeFinder(mdns), instance=lambda: "1" * 16)
    assert wait_until(lambda: online(laptop, "Studio") and online(studio, "Laptop"))
    targets = {t.target for t in studio.state().peers.targets}
    assert peers.Instance("0" * 16) not in targets  # its own
    assert set(mdns.announced) == {"0" * 16, "1" * 16}
    assert mdns.announced["0" * 16] == port_of(studio)


def test_sync_off_closes_the_port_takes_the_announcement_back_and_ends_each_connection(make):
    """R20.4: nothing listens or announces until sync is on, and turning it off closes the port
    and stops the announcement."""
    mdns = Mdns()
    finder = FakeFinder(mdns)
    studio = make("Studio", finder=finder, config=Config(on=False, port=0, name="Studio"))
    assert studio.state().port is None and finder.calls == [] and not mdns.announced
    studio.set_on(True)
    port = port_of(studio)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(studio, "Laptop"))
    studio.set_on(False)
    assert wait_until(lambda: not mdns.announced and studio.state().port is None)
    assert wait_until(lambda: not online(laptop, "Studio"))
    assert "stop" in finder.calls and not studio.state().peers.on
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=WAIT_S).close()


def test_a_port_changed_while_on_moves_the_listener_and_the_announcement(make):
    """R20.4: the Sync page changes the port; the old one closes, the new one is announced."""
    mdns = Mdns()
    studio = make("Studio", finder=FakeFinder(mdns), instance=lambda: "0" * 16)
    old = port_of(studio)
    assert wait_until(lambda: mdns.announced.get("0" * 16) == old)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        new = s.getsockname()[1]
    studio.set_port(new)
    assert wait_until(lambda: studio.state().port == new and mdns.announced.get("0" * 16) == new)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", old), timeout=WAIT_S).close()
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", new)) == "Studio"


def test_a_copy_that_restarts_is_reconnected_to_on_its_own(make):
    """R20.4: a copy gone is last seen, tried again after 5 seconds, and online once it is back."""
    studio = make("Studio")
    port = port_of(studio)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(laptop, "Studio"))
    studio.close()
    assert wait_until(lambda: copy(laptop, "Studio").presence is not Presence.ONLINE)
    assert copy(laptop, "Studio").last_seen is not None
    again = make("Studio", config=Config(on=True, port=port, name="Studio"))
    assert port_of(again) == port
    assert wait_until(lambda: laptop.call(lambda: laptop.net.deadline()) is not None)
    deadline = 0.0
    while not online(laptop, "Studio") and deadline < 3 * peers.MOST_WAIT:
        advance(laptop, 5.0)
        deadline += 5.0
        wait_until(lambda: online(laptop, "Studio"), timeout=0.2)
    assert wait_until(lambda: online(laptop, "Studio") and online(again, "Laptop"))


# ---------- strangers and refusals


def test_a_stranger_gets_the_display_name_and_nothing_more(make):
    """R20.3: a copy gives an unpaired caller its display name and nothing more; its sync call is
    refused, told only "not accepted", and listed on the refusing side by its key (A8.6)."""
    studio = make("Studio")
    port = port_of(studio)
    stranger = make("Stranger", cluster=members("Studio", "Stranger"))
    assert stranger.wait(lambda: stranger.net.ask_name("127.0.0.1", port)) == "Studio"
    stranger.add_address("127.0.0.1", port)
    assert wait_until(lambda: studio.state().peers.refusals)
    [refusal] = studio.state().peers.refusals
    assert refusal.reason == session.NOT_IN_CLUSTER
    assert refusal.fingerprint == keys.fingerprint(KEYS["Stranger"].public)
    assert refusal.computer == IDS["Stranger"]
    target = peers.Address("127.0.0.1", port)
    told = lambda: [t.refused for t in stranger.state().peers.targets if t.target == target]  # noqa: E731
    assert wait_until(lambda: told() == [""])  # "not accepted", the reason not explained
    assert studio.state().peers.copies[0].presence is not Presence.ONLINE


def test_explain_tells_that_key_the_reason_and_dismiss_takes_its_line_off(make):
    """A8.6: Explain pressed for a refused key tells it the precise reason on its next attempts;
    Dismiss takes the line off."""
    studio = make("Studio")
    port = port_of(studio)
    stranger = make("Stranger", cluster=members("Studio", "Stranger"))
    stranger.add_address("127.0.0.1", port)
    assert wait_until(lambda: studio.state().peers.refusals)
    fingerprint = keys.fingerprint(KEYS["Stranger"].public)
    studio.explain(fingerprint)
    target = peers.Address("127.0.0.1", port)
    told = lambda: [t.refused for t in stranger.state().peers.targets if t.target == target]  # noqa: E731
    for _ in range(20):
        advance(stranger, 5.0)
        if wait_until(lambda: told() == [session.NOT_IN_CLUSTER], timeout=0.3):
            break
    assert told() == [session.NOT_IN_CLUSTER]
    stranger.remove_address("127.0.0.1", port)
    assert wait_until(lambda: not stranger.state().peers.targets)
    studio.dismiss(fingerprint)
    assert wait_until(lambda: not studio.state().peers.refusals)


def test_a_network_change_connects_again_at_once(make):
    """R20.4: a laptop that changes network connects again on its own."""
    studio = make("Studio")
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(laptop, "Studio"))
    [first] = laptop.call(lambda: list(laptop.net.links))
    laptop.network_changed()
    assert wait_until(lambda: first.closed)
    assert wait_until(lambda: online(laptop, "Studio") and online(studio, "Laptop"))


def test_a_display_name_with_nothing_to_show_is_said_as_musikata(make):
    studio = make("Studio", config=Config(on=True, port=0, name="\u202e\x00 "))
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", port_of(studio))) == "MusiKata"


def test_a_name_asked_of_no_musikata_is_none(make):
    studio = make("Studio")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert studio.wait(lambda: studio.net.ask_name("127.0.0.1", free)) is None


def test_a_listener_whose_certificate_isnt_musikatas_fails_the_try(make, tmp_path):
    """A8.4: a certificate of another layout is refused before anything is said."""
    other = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    rsa = tmp_path / "rsa.pem"
    import subprocess

    made = subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=x",
         "-keyout", str(rsa), "-out", str(rsa), "-days", "1"],
        capture_output=True,
    )  # fmt: skip
    if made.returncode != 0:
        pytest.skip("no openssl to make another program's certificate")
    other.load_cert_chain(str(rsa))
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]

    def serve():
        conn, _ = server.accept()
        with other.wrap_socket(conn, server_side=True) as tls:
            closed_by_other(tls)

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", port)) is None
    t.join(WAIT_S)
    server.close()


# ---------- the edge's own cases


def test_a_caller_that_never_speaks_is_closed_at_the_greetings_90_seconds(make):
    studio = make("Studio")
    tls = raw_tls(port_of(studio))
    started = lambda: [lk.session is not None for lk in studio.net.links]  # noqa: E731
    assert wait_until(lambda: studio.call(started) == [True])  # TLS done: the greeting's clock
    advance(studio, 85)
    assert studio.call(lambda: len(studio.net.links)) == 1
    advance(studio, 10)
    assert closed_by_other(tls)
    assert wait_until(lambda: studio.call(lambda: len(studio.net.links)) == 0)
    tls.close()


def test_a_tls_handshake_cut_short_is_let_go_and_the_port_still_answers(make):
    studio = make("Studio")
    port = port_of(studio)
    s = raw_tls(port, handshake=False)
    s.sendall(b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03")  # a ClientHello's start
    s.close()
    s = raw_tls(port, handshake=False)
    s.sendall(b"GET / HTTP/1.1\r\n\r\n")  # not TLS at all
    assert closed_by_other(s)
    s.close()
    assert wait_until(lambda: studio.call(lambda: len(studio.net.links)) == 0)
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", port)) == "Studio"


def test_the_ninth_unproved_connection_closes_the_oldest(make):
    """A8.6, "At the edge": at most 8 connections whose other side hasn't proved itself, in TLS
    or in the greeting; the oldest closed beyond that, the rest held."""
    studio = make("Studio")
    port = port_of(studio)
    held = [raw_tls(port, handshake=i % 2 == 0) for i in range(8)]
    assert wait_until(lambda: studio.call(lambda: len(studio.net.links)) == 8)
    ninth = raw_tls(port)
    assert closed_by_other(held[0])
    assert wait_until(lambda: studio.call(lambda: len(studio.net.links)) == 8)
    ninth.sendall(b"")  # still open
    for s in [*held, ninth]:
        s.close()


def test_proved_connections_dont_count_against_the_cap(make):
    studio = make("Studio")
    port = port_of(studio)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(studio, "Laptop"))
    held = [raw_tls(port) for _ in range(8)]
    assert wait_until(lambda: studio.call(lambda: len(studio.net.links)) == 9)
    assert online(studio, "Laptop")
    for s in held:
        s.close()


def test_a_port_in_use_is_said_and_never_moved(make):
    """R20.4: "Port 22718 is in use by another app"; MusiKata never moves to another port."""
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        studio = make("Studio", config=Config(on=True, port=port, name="Studio"))
        assert wait_until(lambda: studio.state().peers.port.state is peers.PortState.IN_USE)
        assert studio.state().port is None
        assert peers.port_text(studio.state().peers.port) == f"Port {port} is in use by another app"


def test_the_queue_past_its_cap_closes_the_connection_without_another_word():
    """A8.6, "At the edge": the other doesn't read; what this side would send piles up."""

    class Transport:
        def __init__(self):
            self.buffered, self.aborted = 0, False

        def get_write_buffer_size(self):
            return self.buffered

        def abort(self):
            self.aborted = True

    class Writer:
        def __init__(self):
            self.transport, self.sent, self.closing = Transport(), [], False

        def is_closing(self):
            return self.closing or self.transport.aborted

        def write(self, data):
            self.sent.append(data)
            self.transport.buffered += len(data)

        def close(self):
            self.closing = True

    async def run(cap):
        clock = ShiftClock()
        p = peers.Peers(IDS["Studio"], {IDS["Laptop"]: "Laptop"}, clock)
        me = session.Me(IDS["Studio"], "Studio", KEYS["Studio"])
        events = []
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        edge = net.Net(
            me, PAIRED, p, clock, server, queue_cap=cap, on_event=lambda lk, ev: events.append(ev)
        )
        link = net.Link(False, "127.0.0.1:1", clock.monotonic())
        link.writer = Writer()
        link.session = session.Session(session.Role.LISTENER, me, PAIRED, clock, nonce=bytes(32))
        edge.links.add(link)
        edge._handle(link, link.session.start())
        laptop = session.Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
        caller = session.Session(
            session.Role.CALLER, laptop, PAIRED, clock, why=session.SYNC,
            other_key=KEYS["Studio"].public,
        )  # fmt: skip
        edge._handle(link, link.session.receive(caller.start().bytes()))  # its hello: 150 bytes
        return link, events

    link, events = asyncio.run(run(100))
    assert link.writer.transport.aborted and link.closed and link.session.closed
    [sent] = link.writer.sent
    assert b'"hello"' in sent and b"bye" not in sent  # nothing more said
    assert [e.reason for e in events if isinstance(e, session.Closed)] == [net.TOO_MUCH]
    link, events = asyncio.run(run(10_000))
    assert not link.writer.transport.aborted and not link.closed
    assert not [e for e in events if isinstance(e, session.Closed)]


# ---------- mDNS, the key, the firewall


def test_mdns_that_cant_start_is_said_and_an_address_added_still_connects(make):
    """A8.5: mDNS's port refused; Add by address works without it (R20.3)."""
    studio = make("Studio", finder=FakeFinder(Mdns(), fail="Address already in use"))
    assert wait_until(lambda: studio.state().mdns_error == "Address already in use")
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop"))


def test_a_key_that_cant_be_used_keeps_sync_off_and_says_why(make, tmp_path):
    folder = tmp_path / "broken"
    (folder / store.KEY_FILE).mkdir(parents=True)
    e = Engine(str(folder), IDS["Studio"], Config(on=True, port=0), PAIRED, NAMES, host="127.0.0.1")
    e.start()
    try:
        state = e.state()
        assert "a folder is where the key belongs" in state.key_error
        assert state.port is None and not state.peers.on
        e.set_on(True)
        e.add_address("127.0.0.1", 1)
        assert e.call(lambda: e.net) is None
    finally:
        e.close()


@pytest.mark.parametrize(
    "platform, answer, commands",
    [
        ("linux", "active\ninactive\n", ("sudo ufw allow 0/tcp && sudo ufw allow 5353/udp",)),
        ("linux", None, ()),
        ("win32", "never asked", ()),
    ],
)
def test_the_firewall_help_comes_from_what_systemctl_said(make, platform, answer, commands):
    """A8.7: on Linux `systemctl is-active ufw firewalld` is asked as sync turns on."""
    asked = []

    def ask():
        asked.append(1)
        return answer

    studio = make("Studio", ask_firewall=ask, platform=platform)
    assert wait_until(lambda: studio.state().firewall is not None)
    assert studio.state().firewall.commands == commands
    assert bool(asked) == (platform == "linux")
    studio.set_port(22719)
    if platform == "linux" and answer:
        assert wait_until(lambda: "22719/tcp" in studio.state().firewall.commands[0])


def test_systemctl_missing_failing_or_slow_answers_none(monkeypatch):
    import subprocess

    def missing(*a, **k):
        raise FileNotFoundError(2, "No such file or directory")

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(firewall.QUERY, 5)

    for fake in (missing, slow):
        monkeypatch.setattr(subprocess, "run", fake)
        assert engine.systemctl() is None
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3, "inactive\nactive\n")
    )
    assert engine.systemctl() == "inactive\nactive\n"


def test_the_state_reaches_the_app_after_each_change(make):
    seen = []
    studio = make("Studio", on_state=seen.append)
    port = port_of(studio)
    assert seen and seen[-1].port == port
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(
        lambda: any(c.presence is Presence.ONLINE for s in seen for c in s.peers.copies)
    )


def test_a_cluster_changed_drops_a_copy_no_longer_in_it(make):
    studio = make("Studio")
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop"))
    studio.set_cluster(members("Studio"), NAMES)
    assert wait_until(lambda: not studio.state().peers.copies)
    assert wait_until(lambda: not online(laptop, "Studio"))


# ---------- plain parts


def test_the_instance_name_is_16_random_hex_digits_new_each_time():
    names = {net.instance_name() for _ in range(50)}
    assert len(names) == 50
    assert all(len(n) == 16 and int(n, 16) >= 0 for n in names)


@pytest.mark.parametrize(
    "error, said",
    [
        (OSError(errno.EADDRINUSE, "Address already in use"), True),
        (OSError(net.WINDOWS_IN_USE, "Only one usage of each socket address"), True),
        (OSError(errno.EACCES, "Permission denied"), False),
        (OSError(errno.EADDRNOTAVAIL, "Cannot assign requested address"), False),
    ],
)
def test_in_use_is_told_apart_from_other_refusals_on_any_system(error, said):
    assert net.in_use(error) is said


def test_the_oldest_unproved_are_closed_beyond_the_cap():
    started = [(5.0, "e"), (1.0, "a"), (3.0, "c"), (1.0, "b")]
    assert net.crowded(started, 4) == []
    assert net.crowded(started, 2) == ["a", "b"]
    assert net.crowded(started, 0) == ["a", "b", "c", "e"]


@pytest.mark.parametrize(
    "name, instance",
    [
        ("0123456789abcdef._musikata._tcp.local.", "0123456789abcdef"),
        ("Studio PC._musikata._tcp.local.", "Studio PC"),
        ("x._http._tcp.local.", None),
        ("._musikata._tcp.local.", None),
    ],
)
def test_an_instance_is_read_from_a_full_service_name(name, instance):
    assert net.instance_of(name) == instance


def test_this_computers_addresses_are_its_interfaces():
    found = net.own_addresses()
    assert "127.0.0.1" in found and len(found) == len(set(found))


# ---------- python-zeroconf itself, on loopback


def test_zeroconf_announces_browses_resolves_and_takes_back_on_loopback():
    """A8.5: the announcement names nothing (an empty TXT record, a random host name), is heard
    and resolved to its port, and is taken back with a goodbye. Other test workers may announce
    on loopback too, so only this test's instance is looked at."""
    from zeroconf.asyncio import AsyncServiceInfo

    instance = net.instance_name()

    async def run():
        a, b = net.ZeroconfFinder(["127.0.0.1"]), net.ZeroconfFinder(["127.0.0.1"])
        heard, gone = asyncio.Event(), asyncio.Event()
        await a.start(lambda n: None, lambda n: None)
        await b.start(
            lambda n: heard.set() if n == instance else None,
            lambda n: gone.set() if n == instance else None,
        )
        try:
            await a.announce(4321, instance)
            await asyncio.wait_for(heard.wait(), WAIT_S)
            assert await b.resolve(instance) == ("127.0.0.1", 4321)
            info = AsyncServiceInfo(net.SERVICE, f"{instance}.{net.SERVICE}")
            assert await info.async_request(b._zc.zeroconf, 3000)
            assert info.server == f"{instance}.local."
            assert info.text in (b"", b"\x00")
            assert await b.resolve("f" * 16) is None
            await a.unannounce()
            await asyncio.wait_for(gone.wait(), WAIT_S)
        finally:
            await a.stop()
            await b.stop()
            await a.stop()
        assert await a.resolve(instance) is None

    asyncio.run(run())


def test_two_engines_find_each_other_by_real_mdns_on_loopback(tmp_path):
    """R20.3, A8.5: copies announcing on mDNS are heard, connected to and known by their keys.
    Keys and ids of this test alone: other workers' engines may be announcing on loopback too."""
    import uuid

    pair = {n: (str(uuid.uuid4()), keys.new_key()) for n in ("Studio", "Laptop")}
    cluster = session.Cluster(
        str(uuid.uuid4()), {c: keys.fingerprint(k.public) for c, k in pair.values()}
    )
    names = {c: n for n, (c, _) in pair.items()}
    engines = []
    try:
        for n, (c, k) in pair.items():
            folder = tmp_path / n
            store.load_key(str(folder), new_key=lambda k=k: k)
            e = Engine(
                str(folder), c, Config(on=True, port=0, name=n), cluster, names,
                finder=net.ZeroconfFinder(["127.0.0.1"]), host="127.0.0.1",
                addresses=lambda: ["127.0.0.1"], ask_firewall=lambda: None,
            )  # fmt: skip
            engines.append(e)
            e.start()

        def both_online():
            return all(
                any(cp.presence is Presence.ONLINE for cp in e.state().peers.copies)
                for e in engines
            )

        assert wait_until(both_online)
        assert all(not e.state().mdns_error for e in engines)
    finally:
        for e in engines:
            e.close()
