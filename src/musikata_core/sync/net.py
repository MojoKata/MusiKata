"""Sync's network edge (A8.1, A8.5, A8.6): the sockets, TLS and the mDNS announcement, on the sync
thread's asyncio loop. It decides nothing about copies: each connection's steps are its
`session`'s, and every copy's and the port's are `peers`'; this module feeds them what happened and
carries out what they say. What it does keep is its own bookkeeping of sockets (`Ledger`), so no
caller, stranger or announcement can make it hold more than a few.

    net = Net(me, cluster, peers, clock, server_context(folder, key), finder, host="")
    net.act(peers.turn_on())             # Listen: the port bound, then Announce: on mDNS
    net.tick()                           # what is due now, for peers, each session, each socket
    await net.run_timer()                # ticks at the earliest deadline, woken by any change
    name = await net.ask_name(host, port)  # Find computers' question: a display name, or None
    await net.close()

**Listening.** The port is bound as `peers` asks (`Listen`; port 0 in tests, the system's choice
passed back), on every address, or on `host` alone; binding refused says in use or why, and `peers`
waits a minute before trying the same port again (R20.4). A connection accepted reads nothing until
its TLS handshake starts (a ClientHello read before then would be lost to it), and has
`handshake_s` to finish it: TLS 1.3 alone, the listener presenting its certificate and asking for
none, as the caller proves its key inside the connection (A8.6). A listener session is then made,
with 32 random bytes from `os.urandom` and the keys Explain was pressed for, and `peers` is told.

**Calling.** `Connect` resolves its target to every address it has (an instance heard, by mDNS; an
address added, by the system's resolver on a thread of its own, so a resolver that never answers
holds nothing) and orders them (`order_addresses`): this computer's own networks first, then private
ranges, then the rest, link-local ones only with their interface. Each is tried in turn, with TLS
1.3, the listener's key taken from its certificate (`keys.peer_public_key`; anything but MusiKata's
layout is passed by). An address that turns out to be this computer (its own key: a VPN or a
container's bridge gives two computers one address) is passed by while others remain, and kept
aside until the network changes. The first that answers gets a `sync` caller session; none, and the
try is `peers.failed`, which waits before the next.

**The caps** (A8.6, "At the edge"), kept by the Ledger, a plain class tested alone:

- at most MOST_UNPROVED (8) incoming connections whose other side hasn't proved itself (in TLS, in
  the greeting, or closing and not yet gone), the oldest closed (aborted) beyond that;
- at most MOST_CALLS (3) outgoing ones under way (resolving, connecting, TLS, greeting, closing):
  more wait their turn, so instances heard can't open sockets by the hundred; this computer's own
  calls and Find computers' questions count here, never against the incoming 8;
- a connection whose replies queue past QUEUE_CAP bytes (the other doesn't read) is aborted without
  another word.

A connection closes gracefully when its session has a last word to say (its `bye`, the name),
with SHUTDOWN_S for TLS to say goodbye, and is aborted otherwise; either way it counts until its
socket is gone, and one still there SHUTDOWN_S after it closed is aborted.

**Timers.** `tick` runs each session's and `peers`' tick whose deadline has come, and lets go of
sockets past their goodbye; `run_timer` waits for the earliest deadline, any change waking it, and
carries on whatever one tick raises (logged, and kept as `error`).

**mDNS** is behind `Finder` (`ZeroconfFinder`, python-zeroconf, A8.3): the announcement of A8.5,
`_musikata._tcp.local.` under a random instance name, the port, an empty TXT record and nothing
else, made at `Announce` and taken back (a goodbye) at `Unannounce`, one after another in the order
asked; browsing, whose instances heard and gone go to `peers` (only names MusiKata announces, 16
hexadecimal digits: anything else is another program's or a forgery, and passed by); resolving an
instance to every address it gives; and, when the network changes, its interfaces looked at again
and the announcement made anew. mDNS that can't start (UDP 5353 refused) is said (`mdns_error`),
and addresses added still work."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import ipaddress
import logging
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Coroutine, Hashable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from musikata_core.clock import Clock
from musikata_core.sync import cluster as records_
from musikata_core.sync import keys, lan, peers, session, store, wire
from musikata_core.sync.peers import (
    Action,
    Address,
    Announce,
    Connect,
    Drop,
    Listen,
    Peers,
    SaveReached,
    StopListening,
    Unannounce,
)
from musikata_core.sync.session import Cluster, Me, Named, Role, Session, Step

log = logging.getLogger(__name__)

SERVICE = "_musikata._tcp.local."  # A8.5
HANDSHAKE_S = 15.0  # a TLS handshake not done by then is dropped
CONNECT_S = 15.0  # an address that hasn't connected by then is passed by
RESOLVE_S = 3.0  # a name or an instance that doesn't give its addresses by then: none
SHUTDOWN_S = 2.0  # TLS's goodbye; a socket still there this long after closing is aborted
QUEUE_CAP = 4 << 20  # bytes queued to one connection before it is closed (A8.6, "At the edge")
MOST_UNPROVED = 8  # incoming connections held at once whose other side hasn't proved itself
MOST_CALLS = 3  # outgoing connections under way at once
WINDOWS_IN_USE = 10048  # WSAEADDRINUSE
_INSTANCE = re.compile(r"[0-9a-f]{16}")
_HOST = re.compile(r"[A-Za-z0-9._:%\[\]-]+")

# why the edge closes a connection
TOO_MUCH = "too much queued"
CROWDED = "too many unproved connections"
STOPPED = "sync stopped"
UNKEPT = "not kept"  # what a pairing was to keep here couldn't be written: nothing sent of it


# ---------- plain parts


def own_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """The networks this computer's interfaces are on now (address and prefix)."""
    import ifaddr

    found: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            address = ip.ip if isinstance(ip.ip, str) else ip.ip[0]
            with contextlib.suppress(ValueError):
                net = ipaddress.ip_network(f"{address.split('%')[0]}/{ip.network_prefix}", False)
                if net not in found:
                    found.append(net)
    return found


def own_addresses() -> list[str]:
    """This computer's addresses, as its network interfaces have them now (IPv6 ones without their
    scope), for the Sync page's address line and the announcement's records."""
    import ifaddr

    found: list[str] = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            address = ip.ip if isinstance(ip.ip, str) else ip.ip[0]
            if address not in found:
                found.append(address)
    return found


# ---------- the local network, as the system has it (lan's plain functions decide)

Run = Callable[[list[str], float], str | None]
ASK_S = 3.0  # seconds a system tool has to answer about the network


def run(command: list[str], timeout: float = ASK_S) -> str | None:
    """A system tool's output, or None when it is missing, fails or is late (never a window on
    Windows)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False,
            creationflags=flags,
        )  # fmt: skip
    except OSError, subprocess.SubprocessError, ValueError:
        return None
    return done.stdout if done.returncode == 0 else None


def interfaces() -> list[lan.Interface]:
    """This computer's interfaces and their addresses now (ifaddr), IPv6 ones with their scope."""
    import ifaddr

    found = []
    for adapter in ifaddr.get_adapters():
        addresses = []
        for ip in adapter.ips:
            a = ip.ip if isinstance(ip.ip, str) else ip.ip[0]
            if a not in addresses:
                addresses.append(a)
        found.append(
            lan.Interface(adapter.name, tuple(addresses), adapter.index, adapter.nice_name)
        )
    return found


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def default_route(platform: str = sys.platform, run: Run = run) -> set[str | int]:
    """The interfaces that carry the default route: Linux's /proc tables (by name), macOS's
    `route -n get default` (by name), Windows' GetBestInterface towards a public address (by
    index; no packet is sent). Nothing when the system can't say."""
    if platform.startswith("linux"):
        return set(lan.linux_routes(_read("/proc/net/route"), _read("/proc/net/ipv6_route")))
    if platform == "darwin":
        v4 = lan.macos_route(run(["route", "-n", "get", "default"], ASK_S))
        v6 = lan.macos_route(run(["route", "-n", "get", "-inet6", "default"], ASK_S))
        return set(v4 | v6)
    if platform == "win32":
        return _windows_route()
    return set()


def _windows_route() -> set[str | int]:  # pragma: no cover - Windows' own, measured there
    import ctypes

    index = ctypes.c_ulong(0)
    towards = int.from_bytes(socket.inet_aton("1.1.1.1"), "little")  # an IPAddr: network order
    try:
        windll = ctypes.windll  # type: ignore[attr-defined]
        if windll.iphlpapi.GetBestInterface(ctypes.c_ulong(towards), ctypes.byref(index)) != 0:
            return set()
    except AttributeError, OSError:
        return set()
    return {int(index.value)}


def announced_addresses(platform: str = sys.platform, run: Run = run) -> list[str]:
    """What the announcement carries now (`lan.announced`), from the interfaces and the default
    route as the system has them."""
    try:
        return lan.announced(interfaces(), default_route(platform, run))
    except Exception:
        log.exception("this computer's addresses couldn't be found")
        return []


_PROFILES = (
    'Get-NetConnectionProfile | ForEach-Object { "$($_.InterfaceIndex) $($_.NetworkCategory)" }'
)


def ask_public(platform: str = sys.platform, run: Run = run) -> lan.Verdict:
    """Whether the system calls this network Public (`lan.is_public`): Windows' connection
    profiles from PowerShell; Linux's firewalld zone of the default route's device, from
    NetworkManager, else firewalld; macOS, unknown. Each tool under ASK_S; missing or failing,
    unknown."""
    try:
        if platform == "win32":
            routed = ",".join(str(r) for r in default_route(platform, run))
            profiles = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PROFILES],
                           ASK_S)  # fmt: skip
            return lan.is_public(platform, {"profiles": profiles, "routed": routed})
        if platform.startswith("linux"):
            for device in sorted(str(d) for d in default_route(platform, run)):
                return lan.is_public(platform, {"zone": _linux_zone(device, run)})
        return lan.UNKNOWN
    except Exception:
        log.exception("whether this network is Public couldn't be found")
        return lan.UNKNOWN


def _linux_zone(device: str, run: Run) -> str | None:
    devices = run(["nmcli", "-t", "-f", "DEVICE,CONNECTION", "device"], ASK_S)
    connection = lan.nmcli_connection(devices, device)
    if connection is not None:
        zone = run(
            ["nmcli", "-g", "connection.zone", "connection", "show", "id", connection], ASK_S
        )
        if zone is not None and zone.strip():
            return zone.strip()
    zone = run(["firewall-cmd", f"--get-zone-of-interface={device}"], ASK_S)
    return zone.strip() if zone is not None else None


_PRIVATE = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


def order_addresses(
    addresses: Iterable[str],
    networks: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
    mine: Iterable[str] = (),
) -> list[str]:
    """The addresses a copy gave, in the order to try them: those on this computer's own
    networks, then private ranges (RFC 1918, IPv6's unique local), then the rest; the first given
    among equals. Not addresses, the same twice, and link-local ones without their interface
    (`fe80::1`, and IPv4's 169.254/16, which has none) are left out; those found to be this
    computer (`mine`) come last."""
    nets, kept, seen = list(networks), set(mine), set()
    ranked: list[tuple[int, int, str]] = []
    for i, address in enumerate(addresses):
        if not isinstance(address, str) or address in seen:
            continue
        seen.add(address)
        bare, scoped = address.split("%")[0], "%" in address
        try:
            ip = ipaddress.ip_address(bare)
        except ValueError:
            continue
        if ip.is_link_local and not (scoped and ip.version == 6):
            continue
        if any(ip in n for n in nets if n.version == ip.version):
            rank = 0
        elif any(ip in n for n in _PRIVATE if n.version == ip.version):
            rank = 1
        else:
            rank = 2
        ranked.append((rank + (3 if address in kept else 0), i, address))
    return [a for _, _, a in sorted(ranked)]


def address_problem(host: object, port: object) -> str:
    """Why an address added can't be tried ("" when it can): a host empty, too long or holding what
    no host name or address holds (spaces, control characters), a port not a whole number from 1 to
    65535."""
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        return f"the port isn't one from 1 to 65535: {port!r}"
    if not isinstance(host, str) or not host or len(host) > 253 or not _HOST.fullmatch(host):
        return f"not a host name or an address: {host!r}"
    return ""


def instance_name() -> str:
    """A new random instance name for the announcement: 16 hexadecimal digits (A8.5)."""
    return secrets.token_hex(8)


def instance_of(name: str) -> str | None:
    """The instance name in a service's full name (`3f9a….` + SERVICE), when it is one MusiKata
    announces (16 lower-case hexadecimal digits); None for another service's or another name."""
    if not isinstance(name, str) or not name.endswith("." + SERVICE):
        return None
    instance = name[: -len(SERVICE) - 1]
    return instance if _INSTANCE.fullmatch(instance) else None


def in_use(error: OSError) -> bool:
    """Whether binding failed because another program holds the port (R20.4), on any system."""
    return error.errno in (errno.EADDRINUSE, WINDOWS_IN_USE) or (
        getattr(error, "winerror", None) == WINDOWS_IN_USE
    )


def server_context(folder: str, key: keys.Key) -> ssl.SSLContext:
    """The listener's TLS: 1.3 alone, presenting the key's certificate (loaded through `store`'s
    short-lived file), asking for no client certificate (A8.6)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_NONE
    store.load_identity(ctx, folder, key)
    return ctx


def client_context() -> ssl.SSLContext:
    """The caller's TLS: 1.3 alone, no certificate authority nor name checked (CERT_NONE): the key
    in the certificate is checked against the cluster by the session (A8.6)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


# ---------- the bookkeeping


class Way(Enum):
    IN = "in"  # accepted
    OUT = "out"  # called: a copy, or Find computers' question


class Stage(Enum):
    OPENING = "opening"  # an outgoing call resolving and connecting
    TLS = "tls"  # the TLS handshake
    GREETING = "greeting"  # TLS done, the other not yet proved
    PROVED = "proved"  # the other proved itself as a member: ready
    PAIRING = "pairing"  # handed to a pairing: counted, never closed for room
    CLOSING = "closing"  # closed, its socket not yet gone


@dataclass
class _Entry:
    way: Way
    stage: Stage
    started: float


class Ledger[K: Hashable]:
    """Every socket the edge holds, by the way it was made and its stage, and the caps: incoming
    ones not proved (closing ones counted until gone) at most `most_in`, the oldest closed beyond
    that; outgoing ones not proved at most `most_out`, a call waiting its turn beyond that. A
    pairing's connection counts as one not proved (its key proves no membership) but is never the
    one closed for room: a computer holds one request and one call back at a time (A8.8), the rest
    answered "busy" and closed at once, so they stay few."""

    def __init__(self, most_in: int = MOST_UNPROVED, most_out: int = MOST_CALLS) -> None:
        self.most = {Way.IN: most_in, Way.OUT: most_out}
        self._entries: dict[K, _Entry] = {}

    def __contains__(self, key: K) -> bool:
        return key in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def stage(self, key: K) -> Stage | None:
        e = self._entries.get(key)
        return e.stage if e is not None else None

    def add(self, key: K, way: Way, stage: Stage, started: float) -> list[K]:
        """A socket held; the incoming ones to close now so the cap holds (it among them, when
        it is the oldest)."""
        self._entries[key] = _Entry(way, stage, started)
        return self.over(way) if way is Way.IN else []

    def move(self, key: K, stage: Stage) -> None:
        """A socket's next stage; once closing, it stays closing until gone."""
        e = self._entries.get(key)
        if e is not None and e.stage is not Stage.CLOSING:
            e.stage = stage

    def gone(self, key: K) -> None:
        self._entries.pop(key, None)

    def unproved(self, way: Way) -> int:
        """The sockets of this way that count against its cap: every stage but proved."""
        return sum(
            1 for e in self._entries.values() if e.way is way and e.stage is not Stage.PROVED
        )

    def room(self, way: Way) -> bool:
        """Whether one more of this way may start."""
        return self.unproved(way) < self.most[way]

    def over(self, way: Way) -> list[K]:
        """The oldest counted sockets of this way beyond its cap, to close (closing ones too: a
        goodbye cut short is the price of holding the cap); a pairing's never."""
        counted = [(e.started, i, k, e.stage is Stage.PAIRING)
                   for i, (k, e) in enumerate(self._entries.items())
                   if e.way is way and e.stage is not Stage.PROVED]  # fmt: skip
        extra = len(counted) - self.most[way]
        if extra <= 0:
            return []
        return [k for _, _, k, pairing in sorted(counted) if not pairing][:extra]


# ---------- mDNS


class Finder(Protocol):
    """mDNS for the edge (A8.5): started while sync is on, its instances heard and gone passed to
    the two callbacks, on the loop's thread."""

    async def start(self, heard: Callable[[str], None], gone: Callable[[str], None]) -> None: ...

    async def announce(self, port: int, instance: str) -> None: ...

    async def unannounce(self) -> None: ...

    async def resolve(self, instance: str) -> list[tuple[str, int]]: ...

    async def refresh(self) -> None: ...

    async def stop(self) -> None: ...


class ZeroconfFinder:
    """mDNS by python-zeroconf: `interfaces` all of this computer's (None) or those addresses
    alone (tests: loopback); `addresses` this computer's, which the announcement's records give
    (None: those of `interfaces`, or the local ones of the default route's interfaces, looked at
    again at each announcement and network change: `announced_addresses`)."""

    def __init__(
        self,
        interfaces: list[str] | None = None,
        addresses: Callable[[], list[str]] | None = None,
    ) -> None:
        self.interfaces = interfaces
        self._addresses = addresses
        self._zc: Any = None
        self._browser: Any = None
        self._info: Any = None
        self._announced: tuple[int, str] | None = None

    async def start(self, heard: Callable[[str], None], gone: Callable[[str], None]) -> None:
        from zeroconf import IPVersion, ServiceStateChange
        from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

        if self._zc is not None:
            return
        v4 = self.interfaces is not None and all(":" not in i for i in self.interfaces)
        self._zc = AsyncZeroconf(
            interfaces=self.interfaces if self.interfaces is not None else _all(),
            ip_version=IPVersion.V4Only if v4 else None,
        )

        def changed(zeroconf: object, service_type: str, name: str, state_change: object) -> None:
            instance = instance_of(name)
            if instance is None:
                return
            if state_change is ServiceStateChange.Removed:
                gone(instance)
            else:
                heard(instance)

        self._browser = AsyncServiceBrowser(self._zc.zeroconf, SERVICE, handlers=[changed])

    def _info_for(self, port: int, instance: str) -> Any:
        from zeroconf.asyncio import AsyncServiceInfo

        return AsyncServiceInfo(
            SERVICE,
            f"{instance}.{SERVICE}",
            port=port,
            properties={},
            server=f"{instance}.local.",
            parsed_addresses=self._own_addresses(),
        )

    async def announce(self, port: int, instance: str) -> None:
        """Announced on this port, under this name, with this computer's local addresses; with
        none (no private address on the default route), kept to be announced once there are."""
        if self._zc is None:
            return
        await self.unannounce()
        self._announced = (port, instance)
        info = self._info_for(port, instance)
        if info.parsed_addresses():
            self._info = info
            await self._zc.async_register_service(info)

    def _own_addresses(self) -> list[str]:
        if self._addresses is not None:
            return self._addresses()
        if self.interfaces is not None:
            return list(self.interfaces)
        return announced_addresses()

    async def unannounce(self) -> None:
        info, self._info, self._announced = self._info, None, None
        if info is not None and self._zc is not None:
            await self._zc.async_unregister_service(info)

    async def resolve(self, instance: str) -> list[tuple[str, int]]:
        from zeroconf.asyncio import AsyncServiceInfo

        if self._zc is None or not _INSTANCE.fullmatch(instance):
            return []
        info = AsyncServiceInfo(SERVICE, f"{instance}.{SERVICE}")
        if not await info.async_request(self._zc.zeroconf, int(RESOLVE_S * 1000)):
            return []
        if info.port is None:
            return []
        return [(host, info.port) for host in info.parsed_scoped_addresses()]

    async def refresh(self) -> None:
        """The network changed: the interfaces looked at again, the announcement made anew with
        this computer's addresses now."""
        if self._zc is None:
            return
        await self._zc.async_update_interfaces()
        if self._announced is None:
            return
        port, instance = self._announced
        info = self._info_for(port, instance)
        if self._info is not None and info.parsed_addresses():
            self._info = info
            await self._zc.async_update_service(info)
        elif self._info is not None:  # no local address left: taken back until there is one
            old, self._info = self._info, None
            await self._zc.async_unregister_service(old)
        elif info.parsed_addresses():
            self._info = info
            await self._zc.async_register_service(info)

    async def stop(self) -> None:
        zc, self._zc = self._zc, None
        if zc is None:
            return
        with contextlib.suppress(Exception):
            if self._browser is not None:
                await self._browser.async_cancel()
        self._browser = None
        info, self._info, self._announced = self._info, None, None
        if info is not None:
            with contextlib.suppress(Exception):
                await zc.async_unregister_service(info)
        await zc.async_close()


def _all() -> Any:
    from zeroconf import InterfaceChoice

    return InterfaceChoice.All


# ---------- name lookups that never hold the loop or the quit


async def lookup(host: str, port: int, timeout: float = RESOLVE_S) -> list[tuple[Any, ...]]:
    """The system's addresses for a host (getaddrinfo, TCP), on a daemon thread of its own: a
    resolver that never answers holds no executor and no quit; [] when none comes in time."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[list[tuple[Any, ...]]] = loop.create_future()

    def ask() -> None:
        try:
            found: list[tuple[Any, ...]] = list(
                socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            )
        except OSError, UnicodeError, ValueError:
            found = []
        with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
            loop.call_soon_threadsafe(lambda: _settle(done, found))

    threading.Thread(target=ask, name="sync lookup", daemon=True).start()
    try:
        return await asyncio.wait_for(asyncio.shield(done), timeout)
    except TimeoutError:
        return []


# ---------- connections


@dataclass(frozen=True)
class Answered:
    """What Find computers' question was answered (A8.5): the display name, the address that
    answered ("host:port") and its key's fingerprint."""

    name: str
    address: str
    fingerprint: str


class _Door:
    """Whether a server's connections are still taken: shut when its port closes."""

    def __init__(self) -> None:
        self.open = True


class Link(asyncio.Protocol):
    """One connection, as asyncio's protocol: which way it was made, from or to where, when it
    started (the monotonic clock), its transport and its session once TLS is done. `peers`
    knows it as its conn."""

    def __init__(
        self, net: Net, calling: bool, address: str, started: float, own: bool = False
    ) -> None:
        self.net, self.calling, self.address, self.started = net, calling, address, started
        self.own = own  # the edge's own question (ask_name): no copy's, peers never told
        self.session: Session | None = None
        self.transport: asyncio.Transport | None = None
        self.closed = False  # closing or gone: nothing more read or written
        self.closed_at: float | None = None
        self.gone = False
        self.named: list[str] = []
        self.answer: asyncio.Future[str | None] | None = None  # ask_name's, once it is told
        self.early = bytearray()  # what TLS handed up before the session was made
        self.pairing: session.Pairing | None = None  # its session's, should it pair
        self.aborted = False  # closed without TLS's goodbye
        self.lost_with: Exception | None = None  # what ended the socket (None: closed cleanly)

    @property
    def graceful(self) -> bool:
        """Closed with TLS's goodbye said and heard: the other read what this side said last (a
        bye carrying a removal, A8.9)."""
        return self.gone and not self.aborted and self.lost_with is None

    @property
    def proved(self) -> bool:
        return self.session is not None and self.session.proved

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.Transport)
        if self.transport is None and not self.calling:
            transport.pause_reading()  # plain TCP: nothing read until TLS starts
        self.transport = transport
        if self.closed:  # closed before it was made (the cap): gone at once
            transport.abort()

    def data_received(self, data: bytes) -> None:
        self.net._received(self, data)

    def eof_received(self) -> bool | None:
        return None  # the transport closes

    def connection_lost(self, exc: Exception | None) -> None:
        self.lost_with = exc
        self.net._lost(self)

    def __repr__(self) -> str:
        way = "to" if self.calling else "from"
        return f"<Link {way} {self.address}>"


class _Probe(asyncio.Protocol):
    """A call's try at one address, until its key is known: then the link takes the transport
    over; a try passed by is aborted without the link knowing."""


Work = Callable[[Link], Coroutine[Any, Any, Any]]


class Net:
    """The edge on the sync thread's loop, for one computer (`me`, its `cluster`) and its `peers`.
    `host` is the address to listen on ("": every one). `on_change` is called after each change
    peers' snapshot may show; `on_reached` when this computer was first reached (A8.7's flag to
    save); `on_event` with each session event, after peers has it; `on_error` with what went
    wrong inside it. `networks` gives this computer's networks, which addresses are ordered by.
    The timeouts are the module's unless given (tests shorten them)."""

    def __init__(
        self,
        me: Me,
        cluster: Cluster,
        peers_: Peers,
        clock: Clock,
        server: ssl.SSLContext,
        finder: Finder | None = None,
        *,
        host: str = "",
        on_change: Callable[[], None] = lambda: None,
        on_reached: Callable[[], None] = lambda: None,
        on_event: Callable[[Link, session.Event], None] = lambda link, ev: None,
        on_error: Callable[[str], None] = lambda error: None,
        on_gone: Callable[[Link], None] = lambda link: None,
        pairing_for: Callable[[str], session.Pairing | None] = lambda address: None,
        may_send: Callable[[Link], bool] = lambda link: True,
        networks: Callable[[], list[ipaddress.IPv4Network | ipaddress.IPv6Network]] = own_networks,
        passes: frozenset[str] = frozenset(),
        queue_cap: int = QUEUE_CAP,
        most_unproved: int = MOST_UNPROVED,
        most_calls: int = MOST_CALLS,
        handshake_s: float = HANDSHAKE_S,
        connect_s: float = CONNECT_S,
        resolve_s: float = RESOLVE_S,
        shutdown_s: float = SHUTDOWN_S,
        nonce: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.me, self.cluster, self.peers, self.clock = me, cluster, peers_, clock
        self.finder = finder
        self.host = host
        self.on_change, self.on_reached, self.on_event = on_change, on_reached, on_event
        self.on_error, self.on_gone = on_error, on_gone
        self.pairing_for, self.may_send = pairing_for, may_send
        # the cluster's records (A8.9) and those kept aside, given to every session made: None
        # while this copy holds none, its `cluster` alone then checking keys
        self.records: records_.Records | None = None
        self.aside: tuple[records_.Aside, ...] = ()
        self.networks = networks
        self.passes = passes
        self.queue_cap = queue_cap
        self.handshake_s, self.connect_s = handshake_s, connect_s
        self.resolve_s, self.shutdown_s = resolve_s, shutdown_s
        self._nonce = nonce
        self._server_ctx, self._client_ctx = server, client_context()
        self._server: asyncio.Server | None = None
        self._listening: asyncio.Task[None] | None = None
        self.port: int | None = None  # the port bound, once it is
        self.mdns_error = ""
        self.error = ""  # the last thing that went wrong inside the edge, for the Sync page
        self.ledger: Ledger[Link] = Ledger(most_unproved, most_calls)
        self.links: set[Link] = set()  # every socket held, until gone
        self.mine: set[str] = (
            set()
        )  # addresses found to be this computer's, until the network changes
        self._calls: deque[tuple[Work, Callable[[], None]]] = deque()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._wake = asyncio.Event()
        self._finding = False
        self._held: list[str] = []  # instances heard while finding, before peers is on
        self._ending = False  # closing for good: whatever is accepted now is let go
        self._servers: list[asyncio.Server] = []  # closed, their clients to abort at the end
        self._closing: set[asyncio.Task[None]] = set()  # servers being shut (never cancelled)
        self._door = _Door()
        self._mdns = asyncio.Lock()  # announcements made and taken back in the order asked

    # ----- peers' actions

    def act(self, actions: list[Action]) -> None:
        """Carry out what `peers` said, in order."""
        for a in actions:
            if isinstance(a, Listen):
                self._stop_listening()
                self._listening = self._spawn(self._listen(a.port))
            elif isinstance(a, StopListening):
                self._stop_listening()
            elif isinstance(a, Announce):
                self._spawn(self._mdns_do(_announcing(a.port, a.instance)))
            elif isinstance(a, Unannounce):
                self._spawn(self._mdns_do(_unannouncing))
            elif isinstance(a, Connect):
                self._connect(a)
            elif isinstance(a, Drop):
                link = a.conn
                if isinstance(link, Link) and link.session is not None:
                    self._handle(link, link.session.close(a.reason))
                elif isinstance(link, Link):
                    self._close(link, abort=True)
            elif isinstance(a, SaveReached):
                self._safely("saving that this computer was reached", self.on_reached)
        self._changed()

    def _safely(self, what: str, fn: Callable[[], object]) -> None:
        """The app's own callback, whose failure is logged and kept, never the edge's."""
        try:
            fn()
        except Exception as e:
            self._failed(what, e)

    def _failed(self, what: str, e: BaseException) -> None:
        self.error = f"{what}: {type(e).__name__}: {e}"
        log.error("sync's network edge failed %s", what, exc_info=e)
        with contextlib.suppress(Exception):
            self.on_error(self.error)

    def _changed(self) -> None:
        self._wake.set()
        try:
            self.on_change()
        except Exception as e:
            self._failed("telling the app", e)

    def _spawn(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self._failed("in a task", task.exception() or RuntimeError())
            self._changed()

    # ----- listening

    async def _listen(self, port: int) -> None:
        loop = asyncio.get_running_loop()
        door = _Door()
        try:
            server = await loop.create_server(
                lambda: self._incoming(door),
                self.host or None,
                port,
                start_serving=False,  # kept before anything can be cancelled, then served
            )
        except OSError as e:
            self.act(self.peers.bind_failed(in_use(e), "" if in_use(e) else (e.strerror or str(e))))
            return
        self._server, self._door = server, door
        await server.start_serving()
        self.port = server.sockets[0].getsockname()[1]
        self.act(self.peers.bound(self.port))

    def _stop_listening(self) -> None:
        """The port closed, and every connection accepted but not yet handed to `peers` (in TLS)
        let go at once."""
        if self._listening is not None and not self._listening.done():
            self._listening.cancel()
        self._listening = None
        if self._server is not None:
            self._door.open = False
            self._servers.append(self._server)
            shutting = asyncio.get_running_loop().create_task(self._shut(self._server))
            self._closing.add(shutting)
            shutting.add_done_callback(self._closing.discard)
            self._server = None
        self.port = None
        for link in [lk for lk in self.links if not lk.calling and lk.session is None]:
            self._close(link, abort=True)

    async def _shut(self, server: asyncio.Server) -> None:
        """A server closed in two steps: nothing more accepted at once, then closed a few turns
        later, once the connections accepted just before have been made (and let go: its door is
        shut). Closed at once, those would be made on a closed server, which asyncio can't do."""
        loop = asyncio.get_running_loop()
        try:
            for sock in server.sockets:
                loop.remove_reader(sock.fileno())
            for _ in range(3):
                await asyncio.sleep(0)
        except NotImplementedError:  # pragma: no cover - Windows' proactor: closed at once
            pass
        finally:
            server.close()
            server.abort_clients()

    def _incoming(self, door: _Door) -> Link:
        link = Link(self, False, "", self.clock.monotonic())
        if self._ending or not door.open:  # accepted as its port closes: let go once made
            link.closed = True
            return link
        self.links.add(link)
        for old in self.ledger.add(link, Way.IN, Stage.TLS, link.started):
            self._evict(old)
        if not link.closed:
            self._spawn(self._accepted(link))
        return link

    def _evict(self, link: Link) -> None:
        if link.session is not None and not link.session.closed:
            step = link.session.close(CROWDED)
            step.send.clear()
            self._handle(link, step, abort=True)
        self._close(link, abort=True)

    async def _accepted(self, link: Link) -> None:
        try:
            await asyncio.sleep(0)  # connection_made has run: the raw transport is the link's
        except asyncio.CancelledError:
            self._close(link, abort=True)
            raise
        raw = link.transport
        if raw is None or link.closed:
            self._close(link, abort=True)
            return
        where = raw.get_extra_info("peername")
        link.address = f"{where[0]}:{where[1]}" if isinstance(where, tuple) else ""
        loop = asyncio.get_running_loop()
        try:
            tls = await loop.start_tls(
                raw,
                link,
                self._server_ctx,
                server_side=True,
                ssl_handshake_timeout=self.handshake_s,
                ssl_shutdown_timeout=self.shutdown_s,
            )
        except OSError, ssl.SSLError, TimeoutError, RuntimeError:
            raw.abort()  # TLS never made: the socket is gone now, nothing to wait on
            self._lost(link)
            return
        except asyncio.CancelledError:
            raw.abort()
            self._lost(link)
            raise
        if tls is None or link.closed:
            if tls is not None:
                tls.abort()
            self._lost(link)
            return
        link.transport = tls
        self.ledger.move(link, Stage.GREETING)
        try:
            link.pairing = self.pairing_for(link.address)
        except Exception as e:
            self._failed("making a pairing for a call", e)
        link.session = Session(
            Role.LISTENER,
            self.me,
            self.cluster,
            self.clock,
            nonce=self._nonce(32),
            passes=self.passes,
            explain=self.peers.explaining(),
            pairing=link.pairing,
            records=self.records,
            aside=self.aside,
        )
        self.act(self.peers.accepted(link, link.address))
        if link.closed:
            return
        self._begin(link)

    # ----- calling

    def _connect(self, a: Connect) -> None:
        async def work(link: Link) -> None:
            await self._call(link, a.attempt, a.target)

        def refused() -> None:
            self.act(self.peers.failed(a.attempt))

        self._queue(work, refused)

    def _queue(self, work: Work, refused: Callable[[], None]) -> None:
        """An outgoing call, started when there is room for it (MOST_CALLS under way)."""
        self._calls.append((work, refused))
        self._room()

    def _room(self) -> None:
        while self._calls and self.ledger.room(Way.OUT):
            work, refused = self._calls.popleft()
            link = Link(self, True, "", self.clock.monotonic())
            self.links.add(link)
            self.ledger.add(link, Way.OUT, Stage.OPENING, link.started)
            self._spawn(self._run_call(link, work, refused))

    async def _run_call(self, link: Link, work: Work, refused: Callable[[], None]) -> None:
        try:
            await work(link)
        except asyncio.CancelledError:
            self._close(link, abort=True)
            raise
        except Exception as e:
            self._failed("in a call", e)
            self._close(link, abort=True)
            self._safely("a call that failed", refused)

    async def _call(self, link: Link, attempt: int, target: peers.Target) -> None:
        key = await self._open(link, target)
        if key is None:
            self._close(link, abort=True)
            self.act(self.peers.failed(attempt))
            return
        link.session = Session(
            Role.CALLER,
            self.me,
            self.cluster,
            self.clock,
            why=session.SYNC,
            other_key=key,
            passes=self.passes,
            records=self.records,
            aside=self.aside,
        )
        self.ledger.move(link, Stage.GREETING)
        self.act(self.peers.opened(attempt, link, keys.fingerprint(key)))
        if link.closed:
            return
        self._begin(link)

    async def _where(self, target: peers.Target | tuple[str, int]) -> list[tuple[str, int]]:
        """Every address the target gives, in the order to try them."""
        if isinstance(target, Address | tuple):
            host, port = (target.host, target.port) if isinstance(target, Address) else target
            if address_problem(host, port):
                return []
            found = [(host, port)]
        elif self.finder is None:
            return []
        else:
            try:
                found = await asyncio.wait_for(self.finder.resolve(target.name), self.resolve_s * 2)
            except TimeoutError:
                return []
            except Exception as e:  # zeroconf's own, of a name it won't take
                log.info("mDNS couldn't resolve %s: %s", target.name, e)
                return []
        try:
            nets = self.networks()
        except Exception:
            nets = []
        out: list[tuple[str, int]] = []
        by_host: dict[str, int] = {}
        for host, port in found:
            by_host.setdefault(host, port)
        numeric = [h for h in by_host if _is_ip(h)]
        for host in order_addresses(numeric, nets, self.mine):
            out.append((host, by_host[host]))
        out += [(h, by_host[h]) for h in by_host if not _is_ip(h)]  # names, resolved when tried
        return out

    async def _open(self, link: Link, target: peers.Target | tuple[str, int]) -> bytes | None:
        """A TLS connection to the target, on the first of its addresses that answers as MusiKata,
        and the listener's key from its certificate; None when there is none to be had. An address
        that is this computer is passed by while others remain."""
        tries = await self._where(target)
        for i, (host, port) in enumerate(tries):
            if link.closed:
                return None
            got = await self._try(link, host, port)
            if got is None:
                continue
            key, transport = got
            if link.closed or (key == self.me.key.public and i < len(tries) - 1):
                if not link.closed:
                    self.mine.add(host)
                transport.abort()
                continue
            transport.set_protocol(link)
            link.transport = transport
            link.address = f"{host}:{port}"
            return key
        return None

    async def _try(
        self, link: Link, host: str, port: int
    ) -> tuple[bytes, asyncio.Transport] | None:
        """One address: connected, TLS done, the key read; None when it isn't MusiKata there."""
        loop = asyncio.get_running_loop()
        for family, kind, proto, _, sockaddr in await lookup(host, port, self.resolve_s):
            if link.closed:
                return None
            sock = socket.socket(family, kind, proto)
            try:
                sock.setblocking(False)
                await asyncio.wait_for(loop.sock_connect(sock, sockaddr), self.connect_s)
                self.ledger.move(link, Stage.TLS)
                transport, _ = await asyncio.wait_for(
                    loop.create_connection(
                        _Probe,
                        sock=sock,
                        ssl=self._client_ctx,
                        server_hostname="",
                        ssl_handshake_timeout=self.handshake_s,
                        ssl_shutdown_timeout=self.shutdown_s,
                    ),
                    self.handshake_s + 1,
                )
            except OSError, ssl.SSLError, TimeoutError, ValueError:
                sock.close()
                continue
            except asyncio.CancelledError:
                sock.close()
                raise
            tls = transport.get_extra_info("ssl_object")
            try:
                key = keys.peer_public_key(tls.getpeercert(True) if tls is not None else None)
            except keys.CertificateError:
                transport.abort()
                continue
            return key, transport
        return None

    async def ask_name(self, host: str, port: int) -> str | None:
        """Find computers' question (A8.5, R20.3): the display name of the MusiKata at this address,
        or None when it can't be had. The connection is no copy's: peers isn't told; it waits its
        turn among the calls."""
        found = await self.ask(peers.Address(host, port))
        return found.name if found is not None else None

    async def ask(self, target: peers.Target) -> Answered | None:
        """Find computers' question of a target (an instance heard, resolved by mDNS, or an
        address): the display name it gives, where it answered and its key's fingerprint; None
        when none can be had."""
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[str | None] = loop.create_future()
        key: bytes | None = None
        where = ""

        async def work(link: Link) -> None:
            nonlocal key, where
            link.own = True
            key = await self._open(link, target)
            if key is None:
                self._close(link, abort=True)
                _settle(answer, None)
                return
            where = link.address
            link.session = Session(
                Role.CALLER, self.me, self.cluster, self.clock, why=session.NAME, other_key=key
            )
            self.ledger.move(link, Stage.GREETING)
            link.answer = answer
            self._begin(link)

        self._queue(work, lambda: _settle(answer, None))
        name = await answer
        if name is None or key is None:
            return None
        return Answered(name, where, keys.fingerprint(key))

    def pair(
        self,
        target: peers.Target | tuple[str, int],
        pairing: session.Pairing,
        expect: str | None = None,
        on_failed: Callable[[], None] = lambda: None,
    ) -> None:
        """A call to pair (A8.8) with an instance heard, an address, or Pair again's host and port:
        the first of its addresses that answers as MusiKata gets a `pair` caller session with this
        pairing, once its turn among the calls comes. With `expect`, a key's fingerprint, only
        that key is paired with (Pair again, R20.12): another answering is closed. `on_failed` when
        none answers. The connection is no copy's: peers isn't told."""

        async def work(link: Link) -> None:
            link.own = True
            key = await self._open(link, target)
            wrong = key is not None and expect is not None
            if key is None or (wrong and not keys.same_fingerprint(keys.fingerprint(key), expect)):
                self._close(link, abort=True)
                self._safely("a pairing's call that reached no one", on_failed)
                return
            if pairing.ended is not None:  # ended while the call was made (a crossing)
                self._close(link, abort=True)
                return
            link.pairing = pairing
            link.session = Session(
                Role.CALLER, self.me, self.cluster, self.clock, why=session.PAIR,
                other_key=key, pairing=pairing, records=self.records, aside=self.aside,
            )  # fmt: skip
            self.ledger.move(link, Stage.GREETING)
            self._begin(link)

        self._queue(work, on_failed)

    def set_identity(self, me: Me, server: ssl.SSLContext) -> None:
        """This computer's key made new (A8.4): sessions from now on, and connections accepted,
        use it; those open keep theirs."""
        self.me, self._server_ctx = me, server

    def poke(self, link: Link) -> None:
        """A session's tick now, out of turn: Pair or Cancel pressed on its pairing, which says
        what it then has to (A8.8), or closes."""
        if link.session is not None and not link.closed:
            self._handle(link, link.session.tick())

    def hold(self, records: records_.Records) -> None:
        """The copy's records grew (a pairing, a removal made here, another connection's): every
        session made from now on is given them, and every open one holds them, saying `records`
        again to a ready copy (A8.9)."""
        self.records = records
        self.cluster = records.to_session()
        for link in list(self.links):
            if link.session is not None and not link.session.closed and not link.closed:
                self._handle(link, link.session.hold(records))

    def send(self, link: Link, items: Iterable[wire.Message | wire.Data]) -> None:
        """The layer above's messages and data frames, in order, on a ready connection (the log's
        and the transfer's, A8.10, A8.14); nothing once it isn't ready."""
        s = link.session
        for item in items:
            if s is None or not s.ready or link.closed:
                return
            step = s.send_data(item.chunk) if isinstance(item, wire.Data) else s.send(item)
            self._handle(link, step)

    def end(self, link: Link, reason: str) -> None:
        """The layer above ends a connection (an entry it couldn't keep, A8.10): its `bye`."""
        if link.session is not None and not link.closed:
            self._handle(link, link.session.close(reason))

    # ----- each connection

    def _received(self, link: Link, data: bytes) -> None:
        if link.closed:
            return
        if link.session is None:  # TLS hands up what came with its last flight, before the
            link.early += data  # session is made: kept for it (a greeting's worth at most)
            if len(link.early) > wire.MAX_JSON + wire.HEADER_BYTES:
                self._close(link, abort=True)
            return
        self._handle(link, link.session.receive(data))

    def _begin(self, link: Link) -> None:
        """The session started, and fed what came before it."""
        assert link.session is not None
        self._handle(link, link.session.start())
        if link.early and not link.closed:
            early, link.early = bytes(link.early), bytearray()
            self._handle(link, link.session.receive(early))

    def _handle(self, link: Link, step: Step, abort: bool = False) -> None:
        """A session's step: what it sends written (unless the queue is past its cap), its events
        to peers and on, peers' actions carried out; the connection closed with its session."""
        t = link.transport
        if step.send and self._pairing_link(link) and not self._may(link):
            step.send.clear()  # what the pairing was to keep isn't kept here: none of it is said
            assert link.session is not None
            if link.session.closed:
                abort = True
            else:
                over = link.session.close(UNKEPT)
                step.send += over.send
                step.events += over.events
        if step.send and t is not None and not link.closed and not t.is_closing():
            t.write(step.bytes())
            if t.get_write_buffer_size() > self.queue_cap:
                assert link.session is not None
                over = link.session.close(TOO_MUCH)
                step.events += over.events
                abort = True
        if link.session is not None and link.session.pairing:
            self.ledger.move(link, Stage.PAIRING)
        elif link.proved:
            self.ledger.move(link, Stage.PROVED)
        for ev in step.events:
            if isinstance(ev, Named):
                link.named.append(ev.name)
            if not link.own:
                self.act(self.peers.event(link, ev))
            try:
                self.on_event(link, ev)
            except Exception as e:
                self._failed("telling the app of an event", e)
        if link.session is not None and link.session.closed:
            # its own last word said, or the other's bye read: TLS's goodbye answered, so the
            # other knows its bye was read (a removal it carried delivered, A8.9)
            heard = any(isinstance(ev, session.Closed) and ev.by_other for ev in step.events)
            self._close(link, abort=abort or not (step.send or heard))
        self._room()
        self._changed()

    def _pairing_link(self, link: Link) -> bool:
        s = link.session
        return link.pairing is not None and s is not None and s.why == session.PAIR

    def _may(self, link: Link) -> bool:
        """Whether the app's side kept what the pairing holds before its step is said."""
        try:
            return self.may_send(link)
        except Exception as e:
            self._failed("keeping what a pairing holds", e)
            return False

    def _close(self, link: Link, abort: bool) -> None:
        """The connection closed: gracefully when its last word is to be said (TLS's goodbye under
        shutdown_s), else aborted. It counts until its socket is gone."""
        link.aborted = link.aborted or abort
        if not link.closed:
            link.closed = True
            link.closed_at = self.clock.monotonic()
            self.ledger.move(link, Stage.CLOSING)
            self._answer(link)
            self._wake.set()  # its time to be let go is a deadline now
        t = link.transport
        if t is None:
            if link.calling and not link.gone:
                self._lost(link)  # a call that never connected: nothing to wait for
            return
        if abort:
            t.abort()
        elif not t.is_closing():
            t.close()

    @staticmethod
    def _answer(link: Link) -> None:
        if link.answer is not None and not link.answer.done():
            link.answer.set_result(link.named[0] if link.named else None)

    def _lost(self, link: Link) -> None:
        """The socket is gone: its session ends if it hadn't, and its room is free."""
        if link.gone:
            return
        if not link.closed:
            link.closed = True
            link.closed_at = self.clock.monotonic()
            self._answer(link)
        if link.session is not None and not link.session.closed:
            step = link.session.end()
            link.gone = True  # nothing more is written: the step's events alone
            self._handle(link, step)
        link.gone = True
        self.links.discard(link)
        self.ledger.gone(link)
        self._safely("a connection gone", lambda: self.on_gone(link))
        self._room()
        self._changed()

    # ----- time

    def deadline(self) -> float | None:
        """The earliest tick wanted, by peers, any session, or a socket past its goodbye."""
        times: list[float | None] = [self.peers.deadline]
        for lk in self.links:
            if lk.closed_at is not None:
                times.append(lk.closed_at + self.shutdown_s + 1)
            elif lk.session is not None:
                times.append(lk.session.deadline)
        due = [t for t in times if t is not None]
        return min(due) if due else None

    def tick(self) -> None:
        """Each session's and peers' tick whose deadline has come; a socket still there past its
        goodbye aborted and let go."""
        now = self.clock.monotonic()
        for link in list(self.links):
            if link.closed_at is not None:
                if now >= link.closed_at + self.shutdown_s + 1:
                    link.aborted = True
                    if link.transport is not None:
                        link.transport.abort()
                    self._lost(link)
                continue
            s = link.session
            if s is not None and s.deadline is not None and now >= s.deadline:
                self._handle(link, s.tick())
        due = self.peers.deadline
        if due is not None and now >= due:
            self.act(self.peers.tick())

    async def run_timer(self) -> None:
        """Ticks at the earliest deadline, looked at again after any change, until cancelled; what
        a tick raises is logged and kept, and the ticks go on."""
        while True:
            self._wake.clear()  # before the deadline is worked out: a change after it wakes
            try:
                due = self.deadline()
            except Exception as e:
                self._failed("working out the next tick", e)
                due = self.clock.monotonic() + 1.0
            wait = None if due is None else max(0.0, due - self.clock.monotonic())
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), wait)
            try:
                self.tick()
            except Exception as e:
                self._failed("in a tick", e)
                await asyncio.sleep(0.1)  # never a busy loop on a tick that keeps failing

    # ----- mDNS

    async def start_finding(self) -> None:
        """Browsing for copies, while sync is on; mDNS that can't start is said, never fatal."""
        if self.finder is None or self._finding:
            return
        self._finding = True
        try:
            await self.finder.start(self._heard, self._gone)
        except Exception as e:
            self.mdns_error = (e.strerror if isinstance(e, OSError) else None) or str(e)
            log.warning("mDNS can't be used: %s", self.mdns_error)
        else:
            self.mdns_error = ""
        self._changed()

    async def stop_finding(self) -> None:
        if self.finder is None or not self._finding:
            return
        self._finding = False
        self._held.clear()
        async with self._mdns:
            try:
                await self.finder.stop()
            except Exception as e:
                log.warning("mDNS didn't stop cleanly: %s", e)
        self._changed()

    def _heard(self, instance: str) -> None:
        """An instance heard: to peers, or, heard as mDNS starts and before sync is on in peers (a
        finder may report what it hears before its start returns), held until it is (`heard_held`),
        never dropped."""
        if not _INSTANCE.fullmatch(instance):
            return
        if self.peers.on:
            self.act(self.peers.heard(instance))
        elif self._finding and instance not in self._held and len(self._held) < peers.MOST_HEARD:
            self._held.append(instance)

    def _gone(self, instance: str) -> None:
        if _INSTANCE.fullmatch(instance):
            if instance in self._held:
                self._held.remove(instance)
            self.act(self.peers.gone(instance))

    def heard_held(self) -> None:
        """Sync on in peers: the instances heard as mDNS started given to it, in the order heard."""
        held, self._held = self._held, []
        if self.peers.on:
            for instance in held:
                self.act(self.peers.heard(instance))

    async def _mdns_do(self, call: Callable[[Finder], Coroutine[Any, Any, None]]) -> None:
        """An announcement made or taken back, after the ones asked before it."""
        async with self._mdns:
            if self.finder is None or not self._finding or self.mdns_error:
                return
            try:
                await call(self.finder)
            except Exception as e:
                self.mdns_error = (e.strerror if isinstance(e, OSError) else None) or str(e)
                log.warning("mDNS can't be used: %s", self.mdns_error)
                self._changed()

    def network_changed(self) -> None:
        """The network changed: the addresses found to be this computer forgotten, and mDNS's
        interfaces and announcement made anew."""
        self.mine.clear()
        if self._finding and not self.mdns_error:
            self._spawn(self._mdns_do(_refreshing))

    # ----- the end

    def stop_calls(self) -> None:
        """Sync turned off: the calls waiting their turn dropped, those under way cut."""
        self._calls.clear()
        for link in [lk for lk in self.links if lk.calling and lk.session is None]:
            self._close(link, abort=True)

    async def close(self) -> None:
        """Everything closed: the port, every connection (each told why, then aborted: nothing
        waits on a goodbye at quit), mDNS, the tasks."""
        self._ending = True
        self._stop_listening()
        self._calls.clear()
        for link in list(self.links):
            if link.session is not None and not link.session.closed:
                self._handle(link, link.session.close(STOPPED))
            else:
                self._close(link, abort=True)
        await self.stop_finding()  # meanwhile the byes go out; what is left is aborted below
        self.abort_all()
        tasks = [t for t in self._tasks if t is not asyncio.current_task()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.drain()
        for link in list(self.links):
            self._lost(link)

    async def drain(self) -> None:
        """Every socket aborted, and again for a few turns of the loop: a connection accepted
        just before the port closed is made a turn or two later, and its socket is closed only by
        the callbacks the abort schedules."""
        for _ in range(8):
            self.abort_all()
            await asyncio.sleep(0)
        await asyncio.gather(*self._closing, return_exceptions=True)
        self.abort_all()

    def abort_all(self) -> None:
        """Every socket aborted at once, whatever its stage: what quitting does last, so none is
        left for the garbage collector to find open."""
        self._ending = True
        if self._server is not None:
            self._stop_listening()
        for server in self._servers:  # every connection a server accepted, even one whose
            server.abort_clients()  # protocol hasn't heard of it yet
        for link in list(self.links):
            if link.transport is not None:
                link.transport.abort()


def _settle[T](future: asyncio.Future[T], value: T) -> None:
    if not future.done():
        future.set_result(value)


def _announcing(port: int, instance: str) -> Callable[[Finder], Coroutine[Any, Any, None]]:
    async def call(f: Finder) -> None:
        await f.announce(port, instance)

    return call


async def _unannouncing(f: Finder) -> None:
    await f.unannounce()


async def _refreshing(f: Finder) -> None:
    await f.refresh()


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return True
