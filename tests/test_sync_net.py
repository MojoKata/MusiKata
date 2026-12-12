"""Sync's network edge and its first engine (src/musikata_core/sync/net.py, engine.py; A8.5, A8.6,
R20.3, R20.4).

First the edge's plain parts, alone and fast: its bookkeeping of sockets (the Ledger) tabled by
direction, stage and cap; the order addresses are tried in; what an added address and an instance
name may be. Then the edge on a loop of its own (`Net`, no engine): listening and stopping in every
interleaving, announcements in the order asked, the queue's cap on a fake transport and a real one.
Then two engines in one process, each on its own sync thread, over real TLS on loopback on ports
the system picks, the mDNS behind a fake network: connecting, strangers, refusals, the caps against
real sockets (strangers that finish TLS and say nothing, calls to a listener that never answers),
a copy restarting, the network changing, every failure of what the engine is given (the finder,
the app's callbacks, the key's certificate, a tick) kept in its State and the thread alive, quit
never held up, calls after close. Last, python-zeroconf itself on loopback.

Why: this is the one place sync's logic meets sockets, and a mistake here is invisible to every
test of the logic: a port left open with sync off, sockets held until the app can't open a file,
an announcement that names the computer, a caller that holds a connection forever, a copy that
never reconnects, a sync thread dead with nothing said (testing.md, "Shapes": `sync.net`)."""

import asyncio
import errno
import ipaddress
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from waits import WAIT_S

from musikata_core.sync import engine, firewall, keys, lan, net, peers, session, store, wire
from musikata_core.sync.engine import Config, Engine
from musikata_core.sync.net import Ledger, Stage, Way
from musikata_core.sync.peers import Announce, Listen, Presence, StopListening, Unannounce

# a socket's deallocator complaining (a transport left half made) fails the test it happens in
pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
slow = pytest.mark.slow  # threads, sockets and TLS handshakes: tens of milliseconds each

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


def wait_until(condition, timeout=WAIT_S):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return condition()


# ---------- the bookkeeping, alone

IN_STAGES = (Stage.TLS, Stage.GREETING, Stage.PROVED, Stage.CLOSING)
OUT_STAGES = (Stage.OPENING, Stage.TLS, Stage.GREETING, Stage.PROVED, Stage.CLOSING)


@pytest.mark.parametrize("way, stages", [(Way.IN, IN_STAGES), (Way.OUT, OUT_STAGES)])
@pytest.mark.parametrize("most", [0, 1, 3, 8])
def test_each_stage_counts_against_its_ways_cap_but_proved(way, stages, most):
    """Every stage but proved counts, closing ones until gone; the other way's never do."""
    for stage in stages:
        led = Ledger(most_in=most, most_out=most)
        other = Way.OUT if way is Way.IN else Way.IN
        for i in range(most):
            led.add(("other", i), other, Stage.GREETING, float(i))
        evicted = [led.add(i, way, Stage.TLS if way is Way.IN else Stage.OPENING, float(i))
                   for i in range(most)]  # fmt: skip
        assert evicted == [[]] * most
        for i in range(most):
            led.move(i, stage)
        counted = most if stage is not Stage.PROVED else 0
        assert led.unproved(way) == counted
        assert led.room(way) == (counted < most)
        assert led.unproved(other) == most  # never the other way's


@pytest.mark.parametrize("most", [1, 2, 8])
@pytest.mark.parametrize("stage", [Stage.TLS, Stage.GREETING, Stage.CLOSING])
def test_an_incoming_one_past_the_cap_closes_the_oldest_unproved(most, stage):
    led = Ledger(most_in=most)
    for i in range(most):
        assert led.add(i, Way.IN, Stage.TLS, float(i)) == []
        led.move(i, stage)
    assert led.add("new", Way.IN, Stage.TLS, float(most)) == [0]
    led.gone(0)
    assert led.add("newer", Way.IN, Stage.TLS, float(most + 1)) == [1 if most > 1 else "new"]


def test_proved_incoming_ones_are_never_closed_for_the_cap_and_the_newest_goes_when_alone():
    led = Ledger(most_in=2)
    for i in range(5):
        led.add(i, Way.IN, Stage.TLS, float(i))
        led.move(i, Stage.PROVED)
    assert led.add("a", Way.IN, Stage.TLS, 10.0) == []
    assert led.add("b", Way.IN, Stage.TLS, 11.0) == []
    assert led.add("c", Way.IN, Stage.TLS, 12.0) == ["a"]


def test_outgoing_ones_never_close_others_they_wait_for_room():
    led = Ledger(most_out=3)
    for i in range(5):
        assert led.add(i, Way.OUT, Stage.OPENING, float(i)) == []
    assert led.unproved(Way.OUT) == 5 and not led.room(Way.OUT)
    assert led.over(Way.OUT) == [0, 1]


def test_closing_stays_closing_until_gone_and_gone_is_gone():
    led = Ledger(most_in=1)
    led.add("a", Way.IN, Stage.TLS, 0.0)
    led.move("a", Stage.CLOSING)
    led.move("a", Stage.PROVED)  # a late step can't make a closing one proved again
    assert led.stage("a") is Stage.CLOSING and led.unproved(Way.IN) == 1 and "a" in led
    led.gone("a")
    led.gone("a")
    assert led.stage("a") is None and len(led) == 0 and led.room(Way.IN)
    led.move("nothing", Stage.PROVED)  # an unknown one: nothing


def test_ties_in_age_close_in_the_order_held():
    led = Ledger(most_in=2)
    for k in "abc":
        evicted = led.add(k, Way.IN, Stage.TLS, 1.0)
    assert evicted == ["a"]


# ---------- the plain parts


NETS = [ipaddress.ip_network("192.168.1.0/24"), ipaddress.ip_network("fd00:1::/64")]


@pytest.mark.parametrize(
    "given, want",
    [
        (["8.8.8.8", "10.0.0.5", "192.168.1.20"], ["192.168.1.20", "10.0.0.5", "8.8.8.8"]),
        (["172.17.0.1", "192.168.1.20", "100.101.102.103"],
         ["192.168.1.20", "172.17.0.1", "100.101.102.103"]),
        (["fe80::1", "fe80::1%eth0", "169.254.3.4", "fd00:1::5"], ["fd00:1::5", "fe80::1%eth0"]),
        (["fd12::9", "2001:db8::1", "fd00:1::2"], ["fd00:1::2", "fd12::9", "2001:db8::1"]),
        (["10.0.0.1", "10.0.0.2", "10.0.0.1"], ["10.0.0.1", "10.0.0.2"]),
        (["not an address", "", "192.168.1.300", 7, "10.0.0.1"], ["10.0.0.1"]),
        (["127.0.0.1"], ["127.0.0.1"]),
        ([], []),
    ],
    ids=["own net first", "a docker bridge", "link-local", "ipv6", "twice", "not addresses",
         "loopback", "none"],
)  # fmt: skip
def test_addresses_are_tried_own_network_then_private_then_the_rest(given, want):
    assert net.order_addresses(given, NETS) == want


def test_an_address_found_to_be_this_computer_is_tried_last():
    found = ["192.168.1.20", "10.0.0.5", "8.8.8.8"]
    assert net.order_addresses(found, NETS, mine={"192.168.1.20"}) == [
        "10.0.0.5",
        "8.8.8.8",
        "192.168.1.20",
    ]


@pytest.mark.parametrize(
    "host, port, ok",
    [
        ("192.168.1.20", 22718, True),
        ("studio.local", 1, True),
        ("fe80::1%eth0", 65535, True),
        ("[::1]", 22718, True),
        ("192.168.1.20", 0, False),
        ("192.168.1.20", 70000, False),
        ("192.168.1.20", -1, False),
        ("192.168.1.20", True, False),
        ("192.168.1.20", "22718", False),
        ("", 22718, False),
        ("bad host", 22718, False),
        ("bad\x00host", 22718, False),
        ("a" * 254, 22718, False),
        (None, 22718, False),
    ],
)
def test_an_address_added_is_refused_unless_it_can_be_one(host, port, ok):
    assert (net.address_problem(host, port) == "") is ok


@pytest.mark.parametrize(
    "name, instance",
    [
        ("0123456789abcdef._musikata._tcp.local.", "0123456789abcdef"),
        ("0123456789ABCDEF._musikata._tcp.local.", None),
        ("0123456789abcde._musikata._tcp.local.", None),
        ("0123456789abcdef0._musikata._tcp.local.", None),
        ("Studio PC._musikata._tcp.local.", None),
        ("Studio‮PC._musikata._tcp.local.", None),
        ("a.b.c._musikata._tcp.local.", None),
        ("tab\there._musikata._tcp.local.", None),
        ("x._http._tcp.local.", None),
        ("._musikata._tcp.local.", None),
        (None, None),
    ],
)
def test_only_what_musikata_announces_is_read_as_an_instance(name, instance):
    assert net.instance_of(name) == instance


def test_the_instance_name_is_16_random_hex_digits_new_each_time():
    names = {net.instance_name() for _ in range(50)}
    assert len(names) == 50
    assert all(net.instance_of(f"{n}.{net.SERVICE}") == n for n in names)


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


def test_this_computers_addresses_and_networks_are_its_interfaces():
    found = net.own_addresses()
    assert "127.0.0.1" in found and len(found) == len(set(found))
    assert ipaddress.ip_address("127.0.0.1") in net.own_networks()[0].supernet(0) or any(
        ipaddress.ip_address("127.0.0.1") in n for n in net.own_networks()
    )


def test_a_lookup_that_never_answers_gives_nothing_and_holds_nothing(monkeypatch):
    real = socket.getaddrinfo
    release = threading.Event()

    def stuck(host, *a, **k):
        if host == "stuck.example":
            release.wait(WAIT_S)
            return []
        return real(host, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", stuck)

    async def run():
        start = time.monotonic()
        assert await net.lookup("stuck.example", 1, timeout=0.2) == []
        assert time.monotonic() - start < 5
        assert await net.lookup("127.0.0.1", 80)
        assert await net.lookup("bad\x00host", 80) == []

    asyncio.run(run())  # returns: the stuck thread is a daemon, nothing waits on it
    release.set()


# ---------- the local network, as the system has it


class Tools:
    """System tools' answers by command, a missing one None; each command asked kept."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, command, timeout):
        self.asked.append(command)
        assert timeout <= net.ASK_S
        for prefix, answer in self.answers.items():
            if tuple(command[: len(prefix)]) == prefix:
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        return None


def test_linux_default_route_is_read_from_proc(monkeypatch):
    files = {
        "/proc/net/route": "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\n",
        "/proc/net/ipv6_route": None,
    }
    monkeypatch.setattr(net, "_read", files.get)
    assert net.default_route("linux") == {"wlan0"}
    assert net._read("/no/such/file") is None


def test_macos_default_route_asks_route_both_ways():
    tools = Tools({("route", "-n", "get", "default"): "  interface: en0\n",
                   ("route", "-n", "get", "-inet6"): "  interface: en1\n"})  # fmt: skip
    assert net.default_route("darwin", tools) == {"en0", "en1"}
    assert net.default_route("darwin", Tools({})) == set()
    assert net.default_route("freebsd14", tools) == set()


def test_announced_addresses_join_the_interfaces_and_the_default_route(monkeypatch):
    found = [lan.Interface("wlan0", ("192.168.1.20",)), lan.Interface("docker0", ("172.17.0.1",))]
    monkeypatch.setattr(net, "interfaces", lambda: found)
    monkeypatch.setattr(net, "default_route", lambda platform, run: {"wlan0", "docker0"})
    assert net.announced_addresses("linux") == ["192.168.1.20"]

    def broken():
        raise OSError(19, "No such device")

    monkeypatch.setattr(net, "interfaces", broken)
    assert net.announced_addresses("linux") == []  # never fatal: nothing announced


def test_this_computers_interfaces_are_ifaddrs():
    found = net.interfaces()
    assert any("127.0.0.1" in i.addresses for i in found)
    assert all(isinstance(i, lan.Interface) for i in found)


PROFILES = ("powershell", "-NoProfile")


@pytest.mark.parametrize(
    "platform, answers, public",
    [
        ("win32", {PROFILES: "12 Public\r\n"}, True),
        ("win32", {PROFILES: "12 Private\r\n"}, False),
        ("win32", {PROFILES: None}, None),  # PowerShell missing, failing or late
        ("win32", {PROFILES: OSError(2, "No such file")}, None),
        ("linux", {("nmcli", "-t"): "wlan0:Home\n", ("nmcli", "-g"): "public\n"}, True),
        ("linux", {("nmcli", "-t"): "wlan0:Home\n", ("nmcli", "-g"): "home\n"}, False),
        (
            "linux",
            {("nmcli", "-t"): "wlan0:Home\n", ("nmcli", "-g"): "\n", ("firewall-cmd",): "public\n"},
            True,
        ),  # fmt: skip
        ("linux", {("nmcli", "-t"): None, ("firewall-cmd",): "FedoraWorkstation\n"}, False),
        ("linux", {("nmcli", "-t"): None, ("firewall-cmd",): None}, None),  # neither there
        ("linux", {}, None),
        ("darwin", {PROFILES: "12 Public\r\n"}, None),
    ],
)
def test_whether_the_network_is_public_is_asked_of_each_systems_tools(
    monkeypatch, platform, answers, public
):
    monkeypatch.setattr(net, "default_route", lambda platform, run: {"wlan0"} if
                        platform.startswith("linux") else {12})  # fmt: skip
    tools = Tools(answers)
    assert net.ask_public(platform, tools).public is public
    if platform == "darwin":
        assert tools.asked == []  # macOS has no such category: nothing asked


def test_whether_public_with_no_default_route_is_unknown_and_a_failure_too(monkeypatch):
    monkeypatch.setattr(net, "default_route", lambda platform, run: set())
    assert net.ask_public("linux", Tools({("firewall-cmd",): "public"})) == lan.UNKNOWN

    def broken(platform, run):
        raise RuntimeError("a bug")

    monkeypatch.setattr(net, "default_route", broken)
    assert net.ask_public("win32", Tools({})) == lan.UNKNOWN


@pytest.mark.skipif(sys.platform == "win32", reason="the tools are POSIX sh's")
def test_a_system_tool_missing_failing_or_late_answers_none():
    assert net.run(["/no/such/tool"], 1.0) is None
    assert net.run(["sh", "-c", "exit 3"], 1.0) is None
    assert net.run(["sh", "-c", "sleep 5"], 0.1) is None
    assert net.run(["sh", "-c", "echo public"], 1.0) == "public\n"


class Zeroconf:
    """python-zeroconf's AsyncZeroconf as the finder uses it, its calls kept."""

    def __init__(self):
        self.calls = []

    async def async_register_service(self, info):
        self.calls.append(("register", tuple(info.parsed_addresses())))

    async def async_unregister_service(self, info):
        self.calls.append(("unregister",))

    async def async_update_service(self, info):
        self.calls.append(("update", tuple(info.parsed_addresses())))

    async def async_update_interfaces(self):
        self.calls.append(("interfaces",))


def test_the_announcement_carries_the_addresses_now_and_none_means_not_announced():
    """Re-evaluated at each network change: no local address on the default route, the
    announcement is taken back until there is one again."""
    addresses = ["192.168.1.20"]

    async def run():
        finder = net.ZeroconfFinder(addresses=lambda: list(addresses))
        zc = finder._zc = Zeroconf()
        await finder.announce(22718, "a" * 16)
        addresses[:] = ["192.168.1.20", "fd12::20"]
        await finder.refresh()
        addresses[:] = []
        await finder.refresh()
        await finder.refresh()
        addresses[:] = ["10.0.0.5"]
        await finder.refresh()
        await finder.unannounce()
        addresses[:] = []
        await finder.announce(22718, "a" * 16)  # nothing to announce: nothing registered
        return zc.calls

    assert asyncio.run(run()) == [
        ("register", ("192.168.1.20",)),
        ("interfaces",), ("update", ("192.168.1.20", "fd12::20")),
        ("interfaces",), ("unregister",),
        ("interfaces",),
        ("interfaces",), ("register", ("10.0.0.5",)),
        ("unregister",),
    ]  # fmt: skip


# ---------- the edge on a loop of its own


class FakeFinder:
    """mDNS as a list of calls; `heard`, `gone` to call back; resolving from a table."""

    def __init__(self, table=None, fail=None):
        self.calls, self.table, self.fail = [], dict(table or {}), dict(fail or {})

    async def _call(self, what, *args):
        self.calls.append((what, *args))
        if what in self.fail:
            raise self.fail[what]

    async def start(self, heard, gone):
        self.heard, self.gone = heard, gone
        await self._call("start")

    async def announce(self, port, instance):
        await asyncio.sleep(0)  # a real announcement takes its time
        await self._call("announce", port, instance)

    async def unannounce(self):
        await self._call("unannounce")

    async def resolve(self, instance):
        await self._call("resolve", instance)
        return list(self.table.get(instance, []))

    async def refresh(self):
        await self._call("refresh")

    async def stop(self):
        await self._call("stop")


def edge(clock=None, finder=None, **kw):
    clock = clock or ShiftClock()
    p = peers.Peers(IDS["Studio"], {IDS["Laptop"]: "Laptop"}, clock, port=0, instance="a" * 16)
    me = session.Me(IDS["Studio"], "Studio", KEYS["Studio"])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(_cert_file())
    return net.Net(me, PAIRED, p, clock, ctx, finder, host="127.0.0.1", **kw), p


_CERT = {}


def _cert_file():
    if "path" not in _CERT:
        import tempfile

        folder = tempfile.mkdtemp()
        path = f"{folder}/cert.pem"
        with open(path, "wb") as f:
            f.write(keys.certificate_pem(KEYS["Studio"]) + keys.private_pem(KEYS["Studio"]))
        _CERT["path"] = path
    return _CERT["path"]


def held_port():
    """A port no one listens on, kept bound (so no one else takes it) until closed."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    return s, s.getsockname()[1]


def refused(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=WAIT_S).close()
    except OSError:
        return True
    return False


def recording(loop):
    """The servers the loop makes, kept to look at (no port is guessed at, so none is raced)."""
    made, real = [], loop.create_server

    async def create_server(*a, **k):
        server = await real(*a, **k)
        made.append(server)
        return server

    loop.create_server = create_server
    return made


def left_open(servers):
    return [s for s in servers if s.is_serving() or s.sockets]


@pytest.mark.parametrize("turns", range(9))
def test_listening_stopped_at_any_turn_after_asked_leaves_no_port_open(turns):
    """create_server has turns of its own; StopListening at any of them closes what it made."""

    async def run():
        made = recording(asyncio.get_running_loop())
        n, p = edge()
        n.act([Listen(0)])
        for _ in range(turns):
            await asyncio.sleep(0)
        n.act([StopListening()])
        for _ in range(5):
            await asyncio.sleep(0)
        assert n.port is None and n._server is None
        assert left_open(made) == []
        await n.close()

    asyncio.run(run())


def test_listening_asked_twice_keeps_the_last_alone():
    async def run():
        made = recording(asyncio.get_running_loop())
        n, p = edge()
        n.act([Listen(0)])
        await asyncio.sleep(0)
        n.act([Listen(0)])
        for _ in range(20):
            await asyncio.sleep(0)
        assert n.port is not None and left_open(made) == [n._server]
        await n.close()
        assert left_open(made) == []

    asyncio.run(run())


def test_announcements_are_made_and_taken_back_in_the_order_asked():
    async def run():
        finder = FakeFinder()
        n, p = edge(finder=finder)
        await n.start_finding()
        n.act([Announce(1, "a" * 16), Unannounce(), Announce(2, "a" * 16), Unannounce(),
               Announce(3, "a" * 16)])  # fmt: skip
        for _ in range(20):
            await asyncio.sleep(0)
        assert finder.calls[1:] == [("announce", 1, "a" * 16), ("unannounce",),
                                    ("announce", 2, "a" * 16), ("unannounce",),
                                    ("announce", 3, "a" * 16)]  # fmt: skip
        n.network_changed()
        for _ in range(5):
            await asyncio.sleep(0)
        assert finder.calls[-1] == ("refresh",)
        await n.close()
        assert finder.calls[-1] == ("stop",)

    asyncio.run(run())


@pytest.mark.parametrize("what", ["start", "announce", "unannounce", "refresh"])
@pytest.mark.parametrize("error", [OSError(errno.EADDRINUSE, "in use"), RuntimeError("bug")])
def test_mdns_failing_anywhere_is_said_and_never_stops_the_edge(what, error):
    async def run():
        finder = FakeFinder(fail={what: error})
        n, p = edge(finder=finder)
        await n.start_finding()
        n.act([Announce(1, "a" * 16), Unannounce()])
        n.network_changed()
        for _ in range(20):
            await asyncio.sleep(0)
        assert n.mdns_error == ("in use" if isinstance(error, OSError) else "bug")
        n.tick()  # the edge goes on
        await n.close()

    asyncio.run(run())


def test_names_heard_that_musikata_doesnt_announce_are_passed_by():
    async def run():
        finder = FakeFinder()
        n, p = edge(finder=finder)
        p.turn_on()
        await n.start_finding()
        for name in ("Studio PC", "0123456789ABCDEF", "x" * 63, "0123456789abcdef"):
            finder.heard(name)
            finder.gone("zz")
        targets = [t.target for t in p.snapshot().targets]
        assert targets == [peers.Instance("0123456789abcdef")]
        await n.close()

    asyncio.run(run())


class Transport(asyncio.Transport):
    """A transport whose other side never reads: what is written stays queued."""

    def __init__(self):
        super().__init__()
        self.buffered, self.aborted, self.closing, self.sent = 0, False, False, []

    def get_write_buffer_size(self):
        return self.buffered

    def write(self, data):
        self.sent.append(data)
        self.buffered += len(data)

    def abort(self):
        self.aborted = self.closing = True

    def close(self):
        self.closing = True

    def is_closing(self):
        return self.closing

    def get_extra_info(self, name, default=None):
        return default


@pytest.mark.parametrize("cap, cut", [(100, True), (10_000, False)])
def test_replies_queued_past_the_cap_abort_the_connection_without_another_word(cap, cut):
    """A8.6, "At the edge": the other doesn't read; what this side would send piles up."""

    async def run():
        events = []
        n, p = edge(queue_cap=cap, on_event=lambda lk, ev: events.append(ev))
        link = net.Link(n, False, "127.0.0.1:1", n.clock.monotonic())
        link.transport = Transport()
        n.links.add(link)
        n.ledger.add(link, Way.IN, Stage.GREETING, link.started)
        link.session = session.Session(
            session.Role.LISTENER, n.me, PAIRED, n.clock, nonce=bytes(32)
        )
        n._handle(link, link.session.start())
        laptop = session.Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
        caller = session.Session(
            session.Role.CALLER, laptop, PAIRED, n.clock, why=session.SYNC,
            other_key=KEYS["Studio"].public,
        )  # fmt: skip
        n._handle(link, link.session.receive(caller.start().bytes()))  # its hello: 150 bytes
        return link, events

    link, events = asyncio.run(run())
    closes = [e.reason for e in events if isinstance(e, session.Closed)]
    assert link.transport.aborted is cut and link.closed is cut
    assert closes == ([net.TOO_MUCH] if cut else [])
    assert b"bye" not in b"".join(link.transport.sent)


def test_what_tls_hands_up_before_the_session_is_kept_for_it():
    """TLS 1.3's caller sends its hello with its last flight: the listener's TLS may hand it up
    before the listener's session is made. It is fed to the session once made, never dropped; more
    than a greeting's worth closes the connection."""

    async def run(early):
        n, p = edge()
        link = net.Link(n, False, "127.0.0.1:1", n.clock.monotonic())
        link.transport = Transport()
        n.links.add(link)
        n.ledger.add(link, Way.IN, Stage.TLS, link.started)
        n._received(link, early)
        if link.closed:
            return link, None
        link.session = session.Session(
            session.Role.LISTENER, n.me, PAIRED, n.clock, nonce=bytes(32)
        )
        n._begin(link)
        return link, b"".join(link.transport.sent)

    laptop = session.Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
    hello = session.Session(session.Role.CALLER, laptop, PAIRED, ShiftClock(), why=session.SYNC,
                            other_key=KEYS["Studio"].public).start().bytes()  # fmt: skip
    link, sent = asyncio.run(run(hello))
    assert b'"hello"' in sent and not link.closed  # answered: the hello wasn't lost
    link, sent = asyncio.run(run(b"x" * (wire.MAX_JSON + wire.HEADER_BYTES + 1)))
    assert link.closed and link.transport.aborted


# ---------- two engines


class Mdns:
    """A fake network's mDNS: what one finder announces, every started finder hears, on its own
    engine's loop."""

    def __init__(self):
        self.finders = []
        self.announced = {}  # instance: (host, port)

    def tell(self, what, instance):
        for f in list(self.finders):
            f.loop.call_soon_threadsafe(f.callbacks[what], instance)


class NetFinder:
    def __init__(self, mdns, host="127.0.0.1", fail=None, extra=()):
        self.mdns, self.host, self.fail, self.extra = mdns, host, fail, list(extra)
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
        self.mdns.announced[instance] = [*self.extra, (self.host, port)]
        self.mdns.tell("heard", instance)

    async def unannounce(self):
        self.calls.append("unannounce")
        if self.mine is not None:
            self.mdns.announced.pop(self.mine, None)
            self.mdns.tell("gone", self.mine)
            self.mine = None

    async def resolve(self, instance):
        return list(self.mdns.announced.get(instance, []))

    async def refresh(self):
        self.calls.append("refresh")

    async def stop(self):
        self.calls.append("stop")
        await self.unannounce()
        if self in self.mdns.finders:
            self.mdns.finders.remove(self)


@pytest.fixture
def make(tmp_path):
    """Engines made for a test, each closed at its end."""
    made = []

    def make_engine(who, cluster=PAIRED, config=None, finder=None, clock=None, **kw):
        folder = tmp_path / who / str(len(made))
        store.load_key(str(folder), new_key=lambda: KEYS[who])
        kw.setdefault("ask_firewall", lambda: "inactive\ninactive\n")
        kw.setdefault("ask_public", lambda: lan.UNKNOWN)
        kw.setdefault("host", "127.0.0.1")
        e = Engine(
            str(folder),
            IDS[who],
            config or Config(on=True, port=0, name=who),
            cluster,
            NAMES,
            clock=clock or ShiftClock(),
            finder=finder,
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


def links(e):
    return e.call(lambda: len(e.net.links))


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


def closed_by_other(sock, timeout=WAIT_S):
    """Whether the other side closed this socket: EOF, or a reset."""
    try:
        sock.settimeout(timeout)
        while True:
            data = sock.recv(65536)
            if not data:
                return True
    except TimeoutError:
        return False
    except ConnectionResetError, ssl.SSLError, OSError:
        return True


@slow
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
    [link] = studio.call(lambda: list(studio.net.links))
    assert link.proved and link.session.ready and link.session.version == 1
    assert link.session.other == IDS["Laptop"]
    [mine] = laptop.call(lambda: list(laptop.net.links))
    assert mine.transport.get_extra_info("ssl_object").version() == "TLSv1.3"
    assert studio.call(lambda: studio.net.ledger.stage(link)) is Stage.PROVED


@slow
def test_copies_hear_each_others_announcements_and_connect_on_their_own(make):
    """R20.3, A8.5: paired copies browse, connect to each instance heard, and know each other by
    their keys once connected; this computer's own announcement is passed by."""
    mdns = Mdns()
    studio = make("Studio", finder=NetFinder(mdns), instance=lambda: "0" * 16)
    laptop = make("Laptop", finder=NetFinder(mdns), instance=lambda: "1" * 16)
    assert wait_until(lambda: online(laptop, "Studio") and online(studio, "Laptop"))
    targets = {t.target for t in studio.state().peers.targets}
    assert peers.Instance("0" * 16) not in targets  # its own
    assert set(mdns.announced) == {"0" * 16, "1" * 16}
    assert mdns.announced["0" * 16] == [("127.0.0.1", port_of(studio))]


@slow
@pytest.mark.skipif(sys.platform == "darwin", reason="macOS's loopback is 127.0.0.1 alone")
def test_every_address_an_instance_gives_is_tried_until_one_answers(make):
    """An instance resolved to several addresses: those that refuse or aren't MusiKata are passed
    by, and the one that answers is connected to."""
    mdns = Mdns()
    s, dead = held_port()  # bound, not listening: refused
    other = socket.create_server(("127.0.0.3", 0))  # listening, never TLS: times out
    try:
        studio = make("Studio", finder=NetFinder(mdns), instance=lambda: "0" * 16)
        port = port_of(studio)
        laptop = make(
            "Laptop", finder=NetFinder(mdns), instance=lambda: "1" * 16,
            config=Config(on=True, port=0, name="Laptop"),
            net_options={"handshake_s": 0.3, "connect_s": 0.3},
        )  # fmt: skip
        mdns.announced["0" * 16] = [("127.0.0.2", other.getsockname()[1]), ("127.0.0.1", port)]
        laptop.network_changed()  # tried again at once, with the new addresses
        assert wait_until(lambda: online(laptop, "Studio"))
    finally:
        s.close()
        other.close()


@slow
@pytest.mark.skipif(sys.platform == "darwin", reason="macOS's loopback is 127.0.0.1 alone")
def test_an_address_that_is_this_computer_is_passed_by_while_others_remain(make):
    """A VPN or a container's bridge gives two computers one address: the instance isn't taken
    for this computer's while another address answers as the copy; once the network changes,
    the address is tried again."""
    mdns = Mdns()
    laptop_box = socket.create_server(("127.0.0.2", 0))
    port = laptop_box.getsockname()[1]
    laptop_box.close()
    laptop = make("Laptop", host="127.0.0.2", config=Config(on=True, port=port, name="Laptop"))
    assert port_of(laptop) == port
    studio = make("Studio", finder=NetFinder(mdns), instance=lambda: "0" * 16,
                  config=Config(on=True, port=port, name="Studio"))  # fmt: skip
    if studio.state().peers.port.state is peers.PortState.IN_USE:
        pytest.skip("another program took the port on 127.0.0.1 meanwhile")
    assert port_of(studio) == port
    mdns.announced["1" * 16] = [("127.0.0.1", port), ("127.0.0.2", port)]  # its own first
    studio.call(lambda: mdns.finders[0].callbacks["heard"]("1" * 16))
    assert wait_until(lambda: online(studio, "Laptop"))
    target = next(t for t in studio.state().peers.targets if t.target == peers.Instance("1" * 16))
    assert target.state is peers.Try.REACHED
    assert studio.call(lambda: set(studio.net.mine)) == {"127.0.0.1"}
    studio.network_changed()
    assert wait_until(lambda: studio.call(lambda: set(studio.net.mine)) == set())
    assert wait_until(lambda: "refresh" in mdns.finders[0].calls)
    # an instance whose every address is this computer is this computer's, as before
    mdns.announced["2" * 16] = [("127.0.0.1", port)]
    studio.call(lambda: mdns.finders[0].callbacks["heard"]("2" * 16))
    mine = lambda: [t.state for t in studio.state().peers.targets if t.target.name == "2" * 16]  # noqa: E731
    assert wait_until(lambda: mine() == [peers.Try.MINE])


@slow
def test_sync_off_closes_the_port_takes_the_announcement_back_and_ends_each_connection(make):
    """R20.4: nothing listens or announces until sync is on, and turning it off closes the port
    and stops the announcement; connections still in TLS are let go at once too."""
    mdns = Mdns()
    finder = NetFinder(mdns)
    studio = make("Studio", finder=finder, config=Config(on=False, port=0, name="Studio"))
    assert studio.state().port is None and finder.calls == [] and not mdns.announced
    studio.set_on(True)
    port = port_of(studio)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(studio, "Laptop"))
    waiting = [raw_tls(port, handshake=False) for _ in range(3)]  # in TLS, never finishing
    assert wait_until(lambda: links(studio) == 4)
    studio.set_on(False)
    assert wait_until(lambda: not mdns.announced and studio.state().port is None)
    assert wait_until(lambda: not online(laptop, "Studio"))
    assert all(closed_by_other(s, timeout=5) for s in waiting)
    assert wait_until(lambda: links(studio) == 0)
    assert "stop" in finder.calls and not studio.state().peers.on
    assert refused(port)
    for s in waiting:
        s.close()


@slow
def test_a_port_changed_while_on_moves_the_listener_and_the_announcement(make):
    """R20.4: the Sync page changes the port; the old one closes, the new one is announced."""
    mdns = Mdns()
    studio = make("Studio", finder=NetFinder(mdns), instance=lambda: "0" * 16)
    old = port_of(studio)
    assert wait_until(lambda: mdns.announced.get("0" * 16) == [("127.0.0.1", old)])
    for _ in range(5):  # a port free now may be taken by the time it is bound: another, then
        s, new = held_port()
        s.close()
        studio.set_port(new)
        assert wait_until(lambda new=new: studio.state().peers.port.number == new)
        assert wait_until(lambda: studio.state().peers.port.state is not peers.PortState.OPENING)
        if studio.state().port == new:
            break
    assert wait_until(lambda: mdns.announced.get("0" * 16) == [("127.0.0.1", new)])
    assert refused(old)
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", new)) == "Studio"


@slow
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
    while again.state().peers.port.state is not peers.PortState.LISTENING:
        advance(again, peers.PORT_RETRY)  # the port still held a moment: its minute's retry
        wait_until(lambda: again.state().port == port, timeout=1)
    waited = 0.0
    while not online(laptop, "Studio") and waited < 3 * peers.MOST_WAIT:
        advance(laptop, 5.0)
        waited += 5.0
        wait_until(lambda: online(laptop, "Studio"), timeout=0.2)
    assert wait_until(lambda: online(laptop, "Studio") and online(again, "Laptop"))


@slow
def test_a_network_change_connects_again_at_once(make):
    """R20.4: a laptop that changes network connects again on its own."""
    mdns = Mdns()
    studio = make("Studio")
    finder = NetFinder(mdns)
    laptop = make("Laptop", finder=finder)
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(laptop, "Studio"))
    [first] = laptop.call(lambda: list(laptop.net.links))
    laptop.network_changed()
    assert wait_until(lambda: first.closed)
    assert wait_until(lambda: online(laptop, "Studio") and online(studio, "Laptop"))
    assert wait_until(lambda: "refresh" in finder.calls)  # mDNS made anew on the interfaces now


# ---------- strangers and refusals


@slow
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


@slow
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


@slow
def test_a_name_asked_where_no_musikata_listens_is_none(make):
    studio = make("Studio")
    s, port = held_port()
    try:
        assert studio.wait(lambda: studio.net.ask_name("127.0.0.1", port)) is None
        assert studio.wait(lambda: studio.net.ask_name("bad host", port)) is None
    finally:
        s.close()


@slow
def test_a_listener_whose_certificate_isnt_musikatas_fails_the_try(make, tmp_path):
    """A8.4: a certificate of another layout is refused before anything is said."""
    other = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    rsa = tmp_path / "rsa.pem"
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


@slow
def test_a_display_name_with_nothing_to_show_is_said_as_musikata(make):
    studio = make("Studio", config=Config(on=True, port=0, name="‮\x00 "))
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", port_of(studio))) == "MusiKata"


# ---------- the edge's own cases, with real sockets


@slow
def test_a_caller_that_never_speaks_is_closed_at_the_greetings_90_seconds(make):
    studio = make("Studio")
    tls = raw_tls(port_of(studio))
    started = lambda: [lk.session is not None for lk in studio.net.links]  # noqa: E731
    assert wait_until(lambda: studio.call(started) == [True])  # TLS done: the greeting's clock
    advance(studio, 85)
    assert links(studio) == 1
    advance(studio, 10)
    assert closed_by_other(tls)
    assert wait_until(lambda: links(studio) == 0)
    tls.close()


@slow
def test_a_tls_handshake_never_finished_is_dropped_at_its_limit(make):
    """The handshake's 15 seconds, here 0.3: a caller that connects and never starts TLS."""
    studio = make("Studio", net_options={"handshake_s": 0.3})
    s = raw_tls(port_of(studio), handshake=False)
    assert closed_by_other(s, timeout=5)
    assert wait_until(lambda: links(studio) == 0)
    s.close()


@slow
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
    c12 = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c12.check_hostname, c12.verify_mode = False, ssl.CERT_NONE
    c12.maximum_version = ssl.TLSVersion.TLSv1_2
    with pytest.raises((ssl.SSLError, OSError)):  # TLS 1.2 alone: refused
        c12.wrap_socket(socket.create_connection(("127.0.0.1", port))).close()
    assert wait_until(lambda: links(studio) == 0)
    laptop = make("Laptop")
    assert laptop.wait(lambda: laptop.net.ask_name("127.0.0.1", port)) == "Studio"


@slow
@pytest.mark.parametrize("handshake", [False, True], ids=["in TLS", "in the greeting"])
def test_the_ninth_unproved_connection_closes_the_oldest(make, handshake):
    """A8.6, "At the edge": at most 8 connections whose other side hasn't proved itself, in TLS
    or in the greeting; the oldest closed beyond that, the rest held."""
    studio = make("Studio")
    port = port_of(studio)
    held = []
    for _ in range(8):
        held.append(raw_tls(port, handshake=handshake))
        n = len(held)
        assert wait_until(lambda n=n: links(studio) == n)
    ninth = raw_tls(port, handshake=handshake)
    assert closed_by_other(held[0])
    assert wait_until(lambda: links(studio) == 8)
    assert not closed_by_other(ninth, timeout=0.1)  # still held
    for s in [*held, ninth]:
        s.close()


@slow
def test_many_strangers_that_finish_tls_and_say_nothing_never_hold_more_than_8_sockets(make):
    """Each is closed in turn; closed ones are gone at once, never left to linger."""
    studio = make("Studio")
    port = port_of(studio)
    held, most = [], 0
    for _ in range(40):
        held.append(raw_tls(port))
        most = max(most, links(studio))
    assert most <= net.MOST_UNPROVED + 1  # the newest, a moment before the oldest goes
    assert wait_until(lambda: links(studio) == net.MOST_UNPROVED)
    assert sum(closed_by_other(s, timeout=0.05) for s in held) == 40 - net.MOST_UNPROVED
    for s in held:
        s.close()


@slow
def test_a_closed_connection_that_never_says_goodbye_is_let_go_after_its_shutdown(make):
    """A `name` caller told the name, which never answers TLS's goodbye: the socket counts until
    gone, and is aborted 1 second past SHUTDOWN_S."""
    studio = make("Studio")
    tls = raw_tls(port_of(studio))
    me = session.Me(IDS["Stranger"], "Stranger", KEYS["Stranger"])
    key = keys.peer_public_key(tls.getpeercert(True))
    caller = session.Session(session.Role.CALLER, me, PAIRED, ShiftClock(), why=session.NAME,
                             other_key=key)  # fmt: skip
    tls.sendall(caller.start().bytes())
    tls.settimeout(WAIT_S)
    while not caller.closed:
        caller.receive(tls.recv(65536))  # the name and the bye; then it reads no more
    stages = lambda: studio.call(lambda: [studio.net.ledger.stage(lk) for lk in studio.net.links])  # noqa: E731
    if not wait_until(lambda: stages() == [Stage.CLOSING], timeout=1):
        assert stages() == []  # its goodbye came anyway: gone
    advance(studio, net.SHUTDOWN_S + 1)
    assert wait_until(lambda: links(studio) == 0)
    assert studio.call(lambda: len(studio.net.ledger)) == 0
    tls.close()


@slow
def test_proved_connections_and_this_computers_own_calls_dont_count_against_the_8(make):
    """A copy online, and questions this computer asks, while 8 strangers sit in their greeting:
    none of them is closed for it."""
    studio = make("Studio")
    port = port_of(studio)
    laptop = make("Laptop")
    lport = port_of(laptop)
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(studio, "Laptop"))
    held = [raw_tls(port) for _ in range(8)]
    assert wait_until(lambda: links(studio) == 9)
    for _ in range(3):
        assert studio.wait(lambda: studio.net.ask_name("127.0.0.1", lport)) == "Laptop"
    assert online(studio, "Laptop")
    assert not any(closed_by_other(s, timeout=0.05) for s in held)
    for s in held:
        s.close()


@slow
def test_calls_under_way_are_at_most_3_the_rest_wait_their_turn(make):
    """A stranger announcing instances by the dozen, each resolving to a listener that never
    answers TLS: this computer holds at most 3 calls at once, and gets to every one in turn."""
    tarpit = socket.create_server(("127.0.0.1", 0), backlog=128)
    accepted, stop = [], threading.Event()

    def accept():
        tarpit.settimeout(0.1)
        while not stop.is_set():
            try:
                accepted.append(tarpit.accept()[0])
            except TimeoutError:
                continue
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    mdns = Mdns()
    finder = NetFinder(mdns)
    studio = make("Studio", finder=finder, net_options={"handshake_s": 0.3})
    port_of(studio)
    most = 0
    try:
        names = [f"{i:016x}" for i in range(12)]
        for n in names:
            mdns.announced[n] = [("127.0.0.1", tarpit.getsockname()[1])]
        studio.call(lambda: [finder.callbacks["heard"](n) for n in names])
        end = time.monotonic() + WAIT_S
        while len(accepted) < len(names) and time.monotonic() < end:
            calls = studio.call(lambda: studio.net.ledger.unproved(Way.OUT))
            most = max(most, calls)
            time.sleep(0.01)
        assert len(accepted) >= len(names) and most <= net.MOST_CALLS
    finally:
        stop.set()
        tarpit.close()
        for s in accepted:
            s.close()


@slow
def test_replies_queued_past_the_cap_close_a_real_connection(make):
    """A paired copy proves itself, then sends message after message and never reads: what this
    side would answer piles up past the cap (64 KiB here), and the connection is closed."""
    studio = make("Studio", net_options={"queue_cap": 64 << 10})
    sock = socket.create_connection(("127.0.0.1", port_of(studio)))
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    tls = net.client_context().wrap_socket(sock)
    me = session.Me(IDS["Laptop"], "Laptop", KEYS["Laptop"])
    key = keys.peer_public_key(tls.getpeercert(True))
    caller = session.Session(session.Role.CALLER, me, PAIRED, ShiftClock(), why=session.SYNC,
                             other_key=key)  # fmt: skip
    tls.sendall(caller.start().bytes())
    tls.settimeout(WAIT_S)
    while not caller.ready:
        out = caller.receive(tls.recv(65536)).bytes()
        if out:
            tls.sendall(out)
    small = lambda: [  # noqa: E731  the listener's socket buffer small: the cap comes soon
        lk.transport.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        for lk in studio.net.links
    ]
    studio.call(small)
    batch = wire.encode({"type": "zz"}) * 512  # each answered "unknown", a longer reply
    cut = False
    end = time.monotonic() + WAIT_S
    try:
        while time.monotonic() < end and not cut:
            tls.sendall(batch)
            cut = studio.call(lambda: not studio.net.links)
    except OSError:
        cut = True
    assert cut or wait_until(lambda: links(studio) == 0)
    tls.close()


@slow
def test_a_port_in_use_is_said_and_never_moved(make):
    """R20.4: "Port 22718 is in use by another app"; MusiKata never moves to another port."""
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        studio = make("Studio", config=Config(on=True, port=port, name="Studio"))
        assert wait_until(lambda: studio.state().peers.port.state is peers.PortState.IN_USE)
        assert studio.state().port is None
        assert peers.port_text(studio.state().peers.port) == f"Port {port} is in use by another app"


# ---------- the engine: what it is given failing, and quitting


@slow
def test_mdns_that_cant_start_is_said_and_an_address_added_still_connects(make):
    """A8.5: mDNS's port refused; Add by address works without it (R20.3)."""
    studio = make("Studio", finder=NetFinder(Mdns(), fail="Address already in use"))
    assert wait_until(lambda: studio.state().mdns_error == "Address already in use")
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop"))


@slow
def test_a_finder_that_fails_to_resolve_fails_the_try_and_nothing_else(make):
    class Broken(NetFinder):
        async def resolve(self, instance):
            raise RuntimeError("zeroconf's own")

    mdns = Mdns()
    studio = make("Studio", finder=Broken(mdns))
    studio.call(lambda: studio.net.act(studio.net.peers.heard("5" * 16)))
    target = lambda: [t for t in studio.state().peers.targets if t.target.name == "5" * 16]  # noqa: E731
    assert wait_until(lambda: target() and target()[0].failures == 1)
    assert studio.state().error == ""


@slow
def test_on_reached_failing_is_said_and_the_connection_goes_on(make):
    def full():
        raise OSError(28, "No space left on device")

    studio = make("Studio", on_reached=full)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop") and online(laptop, "Studio"))
    assert "No space left on device" in studio.state().error


@slow
def test_on_state_failing_never_stops_sync(make):
    def broken(state):
        raise RuntimeError("the app's bug")

    studio = make("Studio", on_state=broken)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop"))


@slow
def test_a_key_that_cant_be_used_keeps_sync_off_and_says_why(tmp_path):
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
        e.network_changed()
        assert e.call(lambda: e.net) is None
        assert e._thread.is_alive()
    finally:
        e.close()


@slow
@pytest.mark.skipif(not hasattr(__import__("os"), "geteuid") or __import__("os").geteuid() == 0,
                    reason="POSIX, not root")  # fmt: skip
def test_a_certificate_that_cant_be_loaded_keeps_sync_off_and_says_why(tmp_path):
    """The key is there, but its certificate's file can't be made (the folder read-only)."""
    import os

    folder = tmp_path / "settings"
    store.load_key(str(folder), new_key=lambda: KEYS["Studio"])
    os.chmod(folder, 0o500)
    e = Engine(str(folder), IDS["Studio"], Config(on=True, port=0), PAIRED, NAMES, host="127.0.0.1")
    try:
        e.start()
        assert "certificate couldn't be loaded" in e.state().key_error
        assert e._thread.is_alive() and e.state().port is None
        e.set_on(True)
        e.add_address("10.0.0.5", 22718)
    finally:
        os.chmod(folder, 0o700)
        e.close()


@slow
def test_whatever_raises_while_starting_is_said_and_the_thread_lives(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("a bug while starting")

    folder = tmp_path / "s"
    store.load_key(str(folder), new_key=lambda: KEYS["Studio"])
    e = Engine(str(folder), IDS["Studio"], Config(on=True, port=0), PAIRED, NAMES, host="127.0.0.1")
    monkeypatch.setattr(net, "Net", boom)
    try:
        e.start()
        assert "a bug while starting" in e.state().error
        assert e._thread.is_alive()
    finally:
        e.close()


@slow
def test_turning_on_failing_and_a_tick_failing_are_said_and_ticks_go_on(make):
    def addresses():
        raise OSError(19, "No such device")

    studio = make("Studio", config=Config(on=False, port=0, name="Studio"))
    studio._addresses = addresses
    studio.set_on(True)
    assert wait_until(lambda: "No such device" in studio.state().error)
    studio._addresses = lambda: ["127.0.0.1"]
    studio.set_on(True)
    port = port_of(studio)
    ticks = []
    real = studio.net.tick

    def tick():
        ticks.append(1)
        if len(ticks) == 1:
            raise RuntimeError("a bug in a tick")
        real()

    studio.net.tick = tick
    studio.call(lambda: studio.net._wake.set())
    assert wait_until(lambda: "a bug in a tick" in studio.state().error)
    studio.clock.offset += peers.TICK + 1  # peers' tick due: the timer must come to it
    studio.call(lambda: studio.net._wake.set())
    assert wait_until(lambda: len(ticks) >= 2)
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port)
    assert wait_until(lambda: online(studio, "Laptop"))


@slow
def test_bad_addresses_are_refused_when_added_and_listed_with_why(make):
    """An address can't be one: refused at once, never tried, and listed for the Sync page."""
    laptop = make("Laptop", config=Config(
        on=True, port=0, name="Laptop", addresses=(("127.0.0.1", 70000), ("bad host\x00", 22718))
    ))  # fmt: skip
    laptop.add_address("", 22718)
    assert wait_until(lambda: len(laptop.state().bad_addresses) == 3)
    assert {(h, p) for h, p, _ in laptop.state().bad_addresses} == {
        ("127.0.0.1", 70000), ("bad host\x00", 22718), ("", 22718)
    }  # fmt: skip
    assert all(why for _, _, why in laptop.state().bad_addresses)
    assert laptop.state().peers.targets == ()
    laptop.remove_address("", 22718)
    assert wait_until(lambda: len(laptop.state().bad_addresses) == 2)


@slow
def test_quit_never_waits_on_a_name_lookup_or_the_firewalls_question(make, monkeypatch):
    real = socket.getaddrinfo
    release = threading.Event()

    def stuck(host, *a, **k):
        if host == "studio.example":
            release.wait(WAIT_S)
        return real(host, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", stuck)
    start = time.monotonic()
    laptop = make("Laptop", ask_firewall=lambda: release.wait(WAIT_S) and None, platform="linux")
    assert time.monotonic() - start < 2  # start() doesn't wait on systemctl
    laptop.add_address("studio.example", 22718)
    time.sleep(0.2)
    start = time.monotonic()
    laptop.close()
    assert time.monotonic() - start < engine.STOP_S + 1
    release.set()


@slow
def test_after_close_the_apps_calls_do_nothing_and_start_is_refused(make):
    studio = make("Studio")
    port_of(studio)
    studio.close()
    for call in (
        lambda: studio.set_on(True), lambda: studio.set_port(1), studio.network_changed,
        lambda: studio.add_address("10.0.0.5", 22718), lambda: studio.remove_address("x", 1),
        lambda: studio.set_cluster(PAIRED, NAMES), lambda: studio.explain("a" * 64),
        lambda: studio.dismiss("a" * 64), studio.close,
    ):  # fmt: skip
        call()
    assert studio.state().port is not None or studio.state().port is None  # still answers
    with pytest.raises(RuntimeError, match="was closed"):
        studio.start()
    with pytest.raises(RuntimeError, match="isn't running"):
        studio.call(lambda: None)


@slow
@pytest.mark.parametrize(
    "platform, answer, commands",
    [
        ("linux", "active\ninactive\n", ("sudo ufw allow 0/tcp && sudo ufw allow 5353/udp",)),
        ("linux", None, ()),
        ("win32", "never asked", ()),
    ],
)
def test_the_firewall_help_comes_from_what_systemctl_said(make, platform, answer, commands):
    """A8.7: on Linux `systemctl is-active ufw firewalld` is asked once sync is on."""
    asked = threading.Event()

    def ask():
        asked.set()
        return answer

    studio = make("Studio", ask_firewall=ask, platform=platform)
    assert wait_until(lambda: studio.state().firewall is not None)
    if platform == "linux":
        assert asked.wait(WAIT_S)
    assert wait_until(lambda: studio.state().firewall.commands == commands)
    assert asked.is_set() == (platform == "linux")
    studio.set_port(22719)
    if platform == "linux" and answer:
        assert wait_until(lambda: "22719/tcp" in studio.state().firewall.commands[0])


def test_systemctl_missing_failing_or_slow_answers_none(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError(2, "No such file or directory")

    def slow_(*a, **k):
        raise subprocess.TimeoutExpired(firewall.QUERY, 5)

    for fake in (missing, slow_):
        monkeypatch.setattr(subprocess, "run", fake)
        assert engine.systemctl() is None
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3, "inactive\nactive\n")
    )
    assert engine.systemctl() == "inactive\nactive\n"


def test_a_question_on_a_daemon_thread_answers_none_when_late_or_failing():
    async def run():
        assert await engine.on_daemon(lambda: 7, 1.0) == 7
        assert await engine.on_daemon(lambda: time.sleep(1) or 7, 0.05) is None
        assert await engine.on_daemon(lambda: 1 / 0, 1.0) is None

    asyncio.run(run())


@slow
def test_on_a_public_network_this_computer_isnt_announced_and_the_state_says_why(make):
    """A8.5 (owner's decision, Dec 11): Public, not announced (browsing goes on: it still finds
    and reaches the others); asked again when the network changes, and announced once it isn't."""
    mdns = Mdns()
    verdicts = [lan.Verdict(True, "Windows has this network marked Public")]
    finder = NetFinder(mdns)
    studio = make("Studio", finder=finder, instance=lambda: "0" * 16,
                  ask_public=lambda: verdicts[-1])  # fmt: skip
    assert wait_until(lambda: studio.state().network_public is True)
    assert studio.state().public_reason == "Windows has this network marked Public"
    assert wait_until(lambda: not studio.state().peers.announced and "0" * 16 not in mdns.announced)
    laptop = make("Laptop", finder=NetFinder(mdns), instance=lambda: "1" * 16)
    assert wait_until(lambda: online(studio, "Laptop"))  # it found the laptop all the same
    verdicts.append(lan.Verdict(False, "Windows has this network marked Private"))
    studio.network_changed()
    assert wait_until(lambda: studio.state().network_public is False)
    assert wait_until(lambda: "0" * 16 in mdns.announced and studio.state().peers.announced)
    verdicts.append(lan.UNKNOWN)
    studio.network_changed()
    assert wait_until(lambda: studio.state().network_public is None)
    assert studio.state().peers.announced  # unknown never stops the announcement
    assert laptop.state().network_public is None


@slow
def test_whether_public_raising_or_hanging_is_unknown(make):
    def broken():
        raise RuntimeError("a bug")

    studio = make("Studio", ask_public=broken)
    assert wait_until(lambda: studio.state().public_reason == lan.UNKNOWN.reason)
    assert studio.state().network_public is None


@slow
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


@slow
def test_a_cluster_changed_drops_a_copy_no_longer_in_it(make):
    studio = make("Studio")
    laptop = make("Laptop")
    laptop.add_address("127.0.0.1", port_of(studio))
    assert wait_until(lambda: online(studio, "Laptop"))
    studio.set_cluster(members("Studio"), NAMES)
    assert wait_until(lambda: not studio.state().peers.copies)
    assert wait_until(lambda: not online(laptop, "Studio"))


@slow
def test_an_instance_heard_while_mdns_starts_is_kept_until_sync_is_on(make):
    """A8.5: a finder may report what it hears before its start returns (sync turning on, not yet
    on in peers); such an instance is kept and tried once sync is on, never dropped. Heard gone
    meanwhile, it is forgotten."""
    mdns = Mdns()
    alone = session.Cluster()
    laptop = make("Laptop", cluster=alone, finder=NetFinder(mdns), instance=lambda: "1" * 16)
    assert wait_until(lambda: "1" * 16 in mdns.announced)
    mdns.announced["4" * 16] = [("127.0.0.1", 9)]  # heard at start, gone before sync is on

    class Going(NetFinder):
        async def start(self, heard, gone):
            await super().start(heard, gone)  # heard "1…" and "4…" before returning
            gone("4" * 16)

    studio = make("Studio", cluster=alone, finder=Going(mdns), instance=lambda: "0" * 16)
    assert wait_until(lambda: studio.call(lambda: studio.peers.instances) == ["1" * 16])
    studio.find(True)
    assert wait_until(lambda: [f.name for f in studio.state().found] == ["Laptop"])
    assert port_of(laptop)


@slow
def test_find_computers_asks_each_instance_heard_its_name_now_and_as_more_are_heard(make):
    """A8.5, R20.3, R20.10: Find computers connects to each MusiKata heard and asks its display
    name, listing the answers by name and address (none of an unpaired library "Paired"); one
    heard while finding is asked too; this computer's own is never listed; pressed again, the
    list starts over; let go of, nothing more is asked."""
    mdns = Mdns()
    alone = session.Cluster()
    studio = make("Studio", cluster=alone, finder=NetFinder(mdns), instance=lambda: "0" * 16)
    laptop = make("Laptop", cluster=alone, finder=NetFinder(mdns), instance=lambda: "1" * 16)
    assert wait_until(lambda: "1" * 16 in mdns.announced and "0" * 16 in mdns.announced)
    studio.find(True)
    assert wait_until(lambda: [f.name for f in studio.state().found] == ["Laptop"])
    [found] = studio.state().found
    assert found.address == f"127.0.0.1:{port_of(laptop)}" and not found.paired
    assert studio.state().finding and studio.state().asking == 0
    stranger = make("Stranger", cluster=alone, finder=NetFinder(mdns), instance=lambda: "2" * 16)
    assert wait_until(lambda: {f.name for f in studio.state().found} == {"Laptop", "Stranger"})
    assert port_of(stranger)
    studio.find(True)  # again: the list starts over, and fills again
    assert wait_until(lambda: len(studio.state().found) == 2)
    studio.find(False)
    assert wait_until(lambda: not studio.state().finding)
    studio.find(True)
    studio.set_on(False)  # sync off lets go of finding
    assert wait_until(lambda: not studio.state().finding and not studio.state().peers.on)


@slow
def test_find_computers_marks_the_clusters_members_paired(make):
    """R20.10: what Find computers lists is marked "Paired" when its key is a member's of this
    library's cluster (#177 pairs them)."""
    mdns = Mdns()
    studio = make("Studio", finder=NetFinder(mdns), instance=lambda: "0" * 16)
    make("Laptop", finder=NetFinder(mdns), instance=lambda: "1" * 16)
    studio.find(True)
    assert wait_until(
        lambda: [(f.name, f.paired) for f in studio.state().found] == [("Laptop", True)]
    )


@slow
def test_an_instance_that_doesnt_answer_its_name_is_left_off_the_list(make):
    mdns = Mdns()
    s, dead = held_port()
    try:
        studio = make("Studio", cluster=session.Cluster(), finder=NetFinder(mdns))
        assert wait_until(lambda: studio.state().peers.on and mdns.finders)
        studio.find(True)
        mdns.announced["3" * 16] = [("127.0.0.1", dead)]
        mdns.tell("heard", "3" * 16)
        assert wait_until(lambda: studio.call(lambda: "3" * 16 in studio._asked))
        assert wait_until(lambda: studio.state().asking == 0)
        assert studio.state().found == ()
    finally:
        s.close()


# ---------- python-zeroconf itself, on loopback


@slow
def test_zeroconf_announces_browses_resolves_and_takes_back_on_loopback():
    """A8.5: the announcement names nothing (an empty TXT record, a random host name), is heard
    and resolved to every address it gives, made anew when the network changes, and taken back
    with a goodbye. Other test workers may announce on loopback too, so only this test's
    instance is looked at."""
    from zeroconf.asyncio import AsyncServiceInfo

    instance = net.instance_name()
    announced = ["127.0.0.1", "10.9.8.7"]

    async def run():
        a = net.ZeroconfFinder(["127.0.0.1"], addresses=lambda: list(announced))
        b = net.ZeroconfFinder(["127.0.0.1"])
        heard, gone = asyncio.Event(), asyncio.Event()
        await a.start(lambda n: None, lambda n: None)
        await b.start(
            lambda n: heard.set() if n == instance else None,
            lambda n: gone.set() if n == instance else None,
        )
        try:
            await a.announce(4321, instance)
            await asyncio.wait_for(heard.wait(), WAIT_S)
            assert sorted(await b.resolve(instance)) == [("10.9.8.7", 4321), ("127.0.0.1", 4321)]
            info = AsyncServiceInfo(net.SERVICE, f"{instance}.{net.SERVICE}")
            assert await info.async_request(b._zc.zeroconf, 3000)
            assert info.server == f"{instance}.local."
            assert info.text in (b"", b"\x00")
            assert await b.resolve("f" * 16) == []
            assert await b.resolve("not ours") == []
            announced[1] = "10.9.8.6"
            await a.refresh()
            await a.unannounce()
            await asyncio.wait_for(gone.wait(), WAIT_S)
        finally:
            await a.stop()
            await b.stop()
            await a.stop()
        assert await a.resolve(instance) == []
        await a.refresh()  # stopped: nothing

    asyncio.run(run())


@slow
def test_two_engines_find_each_other_by_real_mdns_on_loopback(tmp_path):
    """R20.3, A8.5: copies announcing on mDNS are heard, connected to and known by their keys.
    Keys and ids of this test alone: other workers' engines may be announcing on loopback too."""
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
                ask_public=lambda: lan.UNKNOWN,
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


# ---------- a pairing's connections against the caps (#177's S3)


@pytest.mark.parametrize("most", [1, 2, 8])
def test_a_pairing_counts_against_the_cap_but_is_never_the_one_closed(most):
    """A8.6: a pairing's connection is proved only as holding a key, so it counts as one not
    proved; a request and a call back at most are held at once (A8.8), and never closed for
    room: the oldest unproved other is."""
    led = Ledger(most_in=most)
    led.add("pairing", Way.IN, Stage.TLS, 0.0)
    led.move("pairing", Stage.PAIRING)
    assert led.unproved(Way.IN) == 1
    evicted = [k for i in range(most + 2) for k in led.add(i, Way.IN, Stage.TLS, float(i + 1))]
    assert "pairing" not in evicted and "pairing" in led
    assert led.unproved(Way.IN) - len(evicted) <= most
    alone = Ledger(most_in=1)
    for k in ("p1", "p2"):
        alone.add(k, Way.IN, Stage.TLS, 0.0)
        alone.move(k, Stage.PAIRING)
    assert alone.over(Way.IN) == [] and not alone.room(Way.IN)
