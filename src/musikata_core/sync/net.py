"""Sync's network edge (A8.1, A8.5, A8.6): the sockets, TLS and the mDNS announcement, on the sync
thread's asyncio loop. It decides nothing: each connection's steps are its `session`'s, and every
copy's and the port's are `peers`'; this module feeds them what happened and carries out what they
say.

    net = Net(me, cluster, peers, clock, server_context(folder, key), finder, host="")
    net.act(peers.turn_on())             # Listen: the port bound, then Announce: on mDNS
    net.tick()                           # what is due now, for peers and each session
    await net.run_timer()                # ticks at the earliest deadline, woken by any change
    name = await net.ask_name(host, port)  # Find computers' question: a display name, or None
    await net.close()

**Listening.** The port is bound as `peers` asks (`Listen`; port 0 in tests, the system's choice
passed back), on every address, or on `host` alone; binding refused says in use or why, and `peers`
waits a minute before trying the same port again (R20.4). A connection accepted is plain TCP until
its TLS handshake ends, under HANDSHAKE_S: the listener presents its certificate (TLS 1.3 alone) and
asks for none, as the caller proves its key inside the connection (A8.6). A listener session is
then made, with 32 random bytes from `os.urandom` and the keys Explain was pressed for
(`peers.explaining()`), and `peers` is told (`accepted`).

**Calling.** `Connect` resolves an instance heard to its host and port (an address added is one
already), connects with TLS 1.3, takes the listener's key from its certificate
(`keys.peer_public_key`: anything but MusiKata's layout fails the try) and starts a `sync` caller
session, which checks that key against the cluster. A try that can't connect, times out, or gets
no MusiKata certificate is `peers.failed`, which waits before the next.

**Each connection** reads in chunks and feeds the bytes to its session; what a step sends is
written, its events go to `peers` (and to `on_event`), and `peers`' actions are carried out. When
the session closes, its `bye` is written and the connection closed. **At the edge** (A8.6): a
connection whose replies queue past QUEUE_CAP bytes (the other doesn't read) is closed without
another word, and at most MOST_UNPROVED connections whose other side hasn't proved itself (TLS
under way, or the greeting) are held at once, the oldest closed beyond that.

**Timers.** `tick` runs each session's and `peers`' tick whose deadline has come; `run_timer` waits
for the earliest deadline, and any change wakes it to look again. Tests move the clock and call
`tick` themselves.

**mDNS** is behind `Finder` (`ZeroconfFinder`, python-zeroconf, A8.3): the announcement of A8.5,
`_musikata._tcp.local.` under a random instance name, the port, an empty TXT record and nothing
else, made at `Announce` and taken back (a goodbye) at `Unannounce`; browsing, whose instances heard
and gone go to `peers` (`heard`, `gone`; this computer's own passed by there); and resolving an
instance to connect to. mDNS that can't start (UDP 5353 refused) is said (`mdns_error`), and
addresses added still work."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import ipaddress
import logging
import os
import secrets
import ssl
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

from musikata_core.clock import Clock
from musikata_core.sync import keys, peers, session, store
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
CONNECT_S = 15.0  # a try that hasn't connected by then fails
RESOLVE_S = 3.0  # an instance heard that doesn't say its address by then: the try fails
READ_BYTES = 1 << 16
QUEUE_CAP = 4 << 20  # bytes queued to one connection before it is closed (A8.6, "At the edge")
MOST_UNPROVED = 8  # connections held at once whose other side hasn't proved itself
WINDOWS_IN_USE = 10048  # WSAEADDRINUSE

# why the edge closes a connection
TOO_MUCH = "too much queued"
CROWDED = "too many unproved connections"
STOPPED = "sync stopped"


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


def instance_name() -> str:
    """A new random instance name for the announcement: 16 hexadecimal digits (A8.5)."""
    return secrets.token_hex(8)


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


def crowded[T](started: list[tuple[float, T]], most: int) -> list[T]:
    """The connections to close so at most `most` unproved ones are held: the oldest, by when each
    started (ties in the order given)."""
    if len(started) <= most:
        return []
    order = sorted(range(len(started)), key=lambda i: (started[i][0], i))
    return [started[i][1] for i in order[: len(started) - most]]


# ---------- mDNS


class Finder(Protocol):
    """mDNS for the edge (A8.5): started while sync is on, its instances heard and gone passed to
    the two callbacks, on the loop's thread."""

    async def start(self, heard: Callable[[str], None], gone: Callable[[str], None]) -> None: ...

    async def announce(self, port: int, instance: str) -> None: ...

    async def unannounce(self) -> None: ...

    async def resolve(self, instance: str) -> tuple[str, int] | None: ...

    async def stop(self) -> None: ...


def instance_of(name: str) -> str | None:
    """The instance name in a service's full name (`3f9a….` + SERVICE), or None for another
    service's."""
    if not name.endswith("." + SERVICE):
        return None
    return name[: -len(SERVICE) - 1] or None


class ZeroconfFinder:
    """mDNS by python-zeroconf: `interfaces` all of this computer's (None) or those addresses
    alone (tests: loopback); `addresses` this computer's, which the announcement's records give
    (None: those of `interfaces`, or every IPv4 address)."""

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

    async def announce(self, port: int, instance: str) -> None:
        from zeroconf.asyncio import AsyncServiceInfo

        if self._zc is None:
            return
        await self.unannounce()
        self._info = AsyncServiceInfo(
            SERVICE,
            f"{instance}.{SERVICE}",
            port=port,
            properties={},
            server=f"{instance}.local.",
            parsed_addresses=self._own_addresses(),
        )
        await self._zc.async_register_service(self._info)

    def _own_addresses(self) -> list[str]:
        if self._addresses is not None:
            return self._addresses()
        if self.interfaces is not None:
            return list(self.interfaces)
        return [a for a in own_addresses() if not ipaddress.ip_address(a.split("%")[0]).is_loopback]

    async def unannounce(self) -> None:
        info, self._info = self._info, None
        if info is not None and self._zc is not None:
            await self._zc.async_unregister_service(info)

    async def resolve(self, instance: str) -> tuple[str, int] | None:
        from zeroconf.asyncio import AsyncServiceInfo

        if self._zc is None:
            return None
        info = AsyncServiceInfo(SERVICE, f"{instance}.{SERVICE}")
        if not await info.async_request(self._zc.zeroconf, int(RESOLVE_S * 1000)):
            return None
        hosts = info.parsed_scoped_addresses()
        if not hosts or info.port is None:
            return None
        return hosts[0], info.port

    async def stop(self) -> None:
        zc, self._zc = self._zc, None
        if zc is None:
            return
        with contextlib.suppress(Exception):
            if self._browser is not None:
                await self._browser.async_cancel()
        self._browser = None
        await self.unannounce_with(zc)
        await zc.async_close()

    async def unannounce_with(self, zc: Any) -> None:
        info, self._info = self._info, None
        if info is not None:
            with contextlib.suppress(Exception):
                await zc.async_unregister_service(info)


def _all() -> Any:
    from zeroconf import InterfaceChoice

    return InterfaceChoice.All


# ---------- connections


class _Paused(asyncio.StreamReaderProtocol):
    """A connection accepted reads nothing until its TLS starts: a ClientHello read before then
    would go to the plain stream, and the handshake would wait for it in vain."""

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.ReadTransport)
        transport.pause_reading()
        super().connection_made(transport)


class Link:
    """One connection: which way it was made, from or to where, when it started (the monotonic
    clock), its session once TLS is done. `peers` knows it as its conn."""

    def __init__(self, calling: bool, address: str, started: float, own: bool = False) -> None:
        self.calling, self.address, self.started = calling, address, started
        self.own = own  # the edge's own question (ask_name): no copy's, peers never told
        self.session: Session | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.closed = False

    @property
    def proved(self) -> bool:
        return self.session is not None and self.session.proved

    def __repr__(self) -> str:
        way = "to" if self.calling else "from"
        return f"<Link {way} {self.address}>"


class Net:
    """The edge on the sync thread's loop, for one computer (`me`, its `cluster`) and its `peers`.
    `host` is the address to listen on ("": every one). `on_change` is called after each change
    peers' snapshot may show; `on_reached` when this computer was first reached (A8.7's flag to
    save); `on_event` with each session event, after peers has it."""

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
        passes: frozenset[str] = frozenset(),
        queue_cap: int = QUEUE_CAP,
        most_unproved: int = MOST_UNPROVED,
        nonce: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.me, self.cluster, self.peers, self.clock = me, cluster, peers_, clock
        self.finder = finder
        self.host = host
        self.on_change, self.on_reached, self.on_event = on_change, on_reached, on_event
        self.passes = passes
        self.queue_cap, self.most_unproved = queue_cap, most_unproved
        self._nonce = nonce
        self._server_ctx, self._client_ctx = server, client_context()
        self._server: asyncio.Server | None = None
        self._listening: asyncio.Task[None] | None = None
        self.port: int | None = None  # the port bound, once it is
        self.mdns_error = ""
        self.links: set[Link] = set()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._wake = asyncio.Event()
        self._finding = False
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
                self._spawn(self._announce(a.port, a.instance))
            elif isinstance(a, Unannounce):
                self._spawn(self._announce(None, ""))
            elif isinstance(a, Connect):
                self._spawn(self._call(a.attempt, a.target))
            elif isinstance(a, Drop):
                link = a.conn
                if isinstance(link, Link) and link.session is not None:
                    self._handle(link, link.session.close(a.reason))
                elif isinstance(link, Link):
                    self._shut(link)
            elif isinstance(a, SaveReached):
                self.on_reached()
        self._changed()

    def _changed(self) -> None:
        self._wake.set()
        self.on_change()

    def _spawn(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("sync's network edge failed", exc_info=task.exception())

    # ----- listening

    async def _listen(self, port: int) -> None:
        loop = asyncio.get_running_loop()
        try:
            server = await loop.create_server(
                lambda: _Paused(asyncio.StreamReader(), self._accepted), self.host or None, port
            )
        except OSError as e:
            self.act(self.peers.bind_failed(in_use(e), "" if in_use(e) else (e.strerror or str(e))))
            return
        self._server = server
        self.port = server.sockets[0].getsockname()[1]
        self.act(self.peers.bound(self.port))

    def _stop_listening(self) -> None:
        if self._listening is not None and not self._listening.done():
            self._listening.cancel()
        self._listening = None
        if self._server is not None:
            self._server.close()
            self._server = None
        self.port = None

    async def _accepted(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        where = writer.get_extra_info("peername")
        address = f"{where[0]}:{where[1]}" if isinstance(where, tuple) else ""
        link = Link(False, address, self.clock.monotonic())
        link.writer = writer
        self._hold(link)
        try:
            await writer.start_tls(self._server_ctx, ssl_handshake_timeout=HANDSHAKE_S)
        except OSError, ssl.SSLError, TimeoutError:
            self._shut(link)
            return
        except asyncio.CancelledError:
            self._shut(link)
            raise
        if link.closed:
            return
        link.session = Session(
            Role.LISTENER,
            self.me,
            self.cluster,
            self.clock,
            nonce=self._nonce(32),
            passes=self.passes,
            explain=self.peers.explaining(),
        )
        self.act(self.peers.accepted(link, address))
        if link.closed:
            return
        self._handle(link, link.session.start())
        await self._read(link, reader)

    # ----- calling

    async def _call(self, attempt: int, target: peers.Target) -> None:
        opened = await self._open(target)
        if opened is None:
            self.act(self.peers.failed(attempt))
            return
        reader, writer, key, address = opened
        link = Link(True, address, self.clock.monotonic())
        link.writer = writer
        link.session = Session(
            Role.CALLER,
            self.me,
            self.cluster,
            self.clock,
            why=session.SYNC,
            other_key=key,
            passes=self.passes,
        )
        self._hold(link)
        self.act(self.peers.opened(attempt, link))
        if link.closed:
            return
        self._handle(link, link.session.start())
        await self._read(link, reader)

    async def _where(self, target: peers.Target) -> tuple[str, int] | None:
        if isinstance(target, Address):
            return target.host, target.port
        if self.finder is None:
            return None
        try:
            return await asyncio.wait_for(self.finder.resolve(target.name), RESOLVE_S * 2)
        except OSError, TimeoutError:
            return None

    async def _open(
        self, target: peers.Target | tuple[str, int]
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, bytes, str] | None:
        """A TLS connection to the target and the listener's key from its certificate; None when
        there is none to be had."""
        where = target if isinstance(target, tuple) else await self._where(target)
        if where is None:
            return None
        host, port = where
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    host,
                    port,
                    ssl=self._client_ctx,
                    server_hostname="",
                    ssl_handshake_timeout=HANDSHAKE_S,
                ),
                CONNECT_S,
            )
        except OSError, ssl.SSLError, TimeoutError, ValueError:
            return None
        tls = writer.get_extra_info("ssl_object")
        try:
            key = keys.peer_public_key(tls.getpeercert(True) if tls is not None else None)
        except keys.CertificateError:
            writer.close()
            return None
        return reader, writer, key, f"{host}:{port}"

    async def ask_name(self, host: str, port: int) -> str | None:
        """Find computers' question (A8.5, R20.3): the display name of the MusiKata at this address,
        or None when it can't be had. The connection is no copy's: peers isn't told."""
        opened = await self._open((host, port))
        if opened is None:
            return None
        reader, writer, key, address = opened
        link = Link(True, address, self.clock.monotonic(), own=True)
        link.writer = writer
        named: list[str] = []
        link.session = Session(
            Role.CALLER, self.me, self.cluster, self.clock, why=session.NAME, other_key=key
        )
        self._hold(link)
        self._handle(link, link.session.start(), named)
        await self._read(link, reader, named)
        return named[0] if named else None

    # ----- each connection

    def _hold(self, link: Link) -> None:
        """A connection held, and the oldest unproved ones closed beyond the cap."""
        self.links.add(link)
        unproved = [(lk.started, lk) for lk in self.links if not lk.proved and not lk.closed]
        for old in crowded(unproved, self.most_unproved):
            if old.session is not None and not old.session.closed:
                step = old.session.close(CROWDED)
                step.send.clear()
                self._handle(old, step)
            self._shut(old)

    async def _read(
        self, link: Link, reader: asyncio.StreamReader, named: list[str] | None = None
    ) -> None:
        assert link.session is not None
        while not link.closed and not link.session.closed:
            try:
                data = await reader.read(READ_BYTES)
            except OSError, ssl.SSLError:
                data = b""
            if link.closed or link.session.closed:
                break
            if not data:
                self._handle(link, link.session.end(), named)
                break
            self._handle(link, link.session.receive(data), named)
        self._shut(link)

    def _handle(self, link: Link, step: Step, named: list[str] | None = None) -> None:
        """A session's step: what it sends written (unless the queue is past its cap), its events
        to peers and on, peers' actions carried out; the connection closed with its session."""
        writer = link.writer
        if step.send and writer is not None and not writer.is_closing():
            writer.write(step.bytes())
            if writer.transport.get_write_buffer_size() > self.queue_cap:
                assert link.session is not None
                over = link.session.close(TOO_MUCH)
                over.send.clear()
                step.events += over.events
                writer.transport.abort()
        for ev in step.events:
            if isinstance(ev, Named) and named is not None:
                named.append(ev.name)
            if not link.own:
                self.act(self.peers.event(link, ev))
            self.on_event(link, ev)
        if link.session is not None and link.session.closed:
            self._shut(link)
        self._changed()

    def _shut(self, link: Link) -> None:
        """The connection closed (its bye, if any, already written) and let go."""
        if link.writer is not None and not link.writer.is_closing():
            link.writer.close()
        if not link.closed:
            link.closed = True
            self.links.discard(link)
            if link.session is not None and not link.session.closed:
                self._handle(link, link.session.end())
            self._changed()

    # ----- time

    def deadline(self) -> float | None:
        """The earliest tick wanted, by peers or any session."""
        times = [lk.session.deadline for lk in self.links if lk.session is not None]
        times.append(self.peers.deadline)
        due = [t for t in times if t is not None]
        return min(due) if due else None

    def tick(self) -> None:
        """Each session's and peers' tick whose deadline has come."""
        now = self.clock.monotonic()
        for link in list(self.links):
            s = link.session
            if s is not None and s.deadline is not None and now >= s.deadline:
                self._handle(link, s.tick())
        due = self.peers.deadline
        if due is not None and now >= due:
            self.act(self.peers.tick())

    async def run_timer(self) -> None:
        """Ticks at the earliest deadline, looked at again after any change, until cancelled."""
        while True:
            due = self.deadline()
            wait = None if due is None else max(0.0, due - self.clock.monotonic())
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), wait)
            self.tick()

    # ----- mDNS

    async def start_finding(self) -> None:
        """Browsing for copies, while sync is on; mDNS that can't start is said, never fatal."""
        if self.finder is None or self._finding:
            return
        self._finding = True
        try:
            await self.finder.start(self._heard, self._gone)
        except OSError as e:
            self.mdns_error = e.strerror or str(e)
            log.warning("mDNS can't be used: %s", self.mdns_error)
        else:
            self.mdns_error = ""
        self._changed()

    async def stop_finding(self) -> None:
        if self.finder is None or not self._finding:
            return
        self._finding = False
        with contextlib.suppress(OSError):
            await self.finder.stop()
        self._changed()

    def _heard(self, instance: str) -> None:
        self.act(self.peers.heard(instance))

    def _gone(self, instance: str) -> None:
        self.act(self.peers.gone(instance))

    async def _announce(self, port: int | None, instance: str) -> None:
        """The announcement made on this port (None: taken back)."""
        async with self._mdns:
            if self.finder is None or not self._finding or self.mdns_error:
                return
            try:
                if port is None:
                    await self.finder.unannounce()
                else:
                    await self.finder.announce(port, instance)
            except OSError as e:
                self.mdns_error = e.strerror or str(e)
                log.warning("mDNS can't be used: %s", self.mdns_error)
                self._changed()

    # ----- the end

    async def close(self) -> None:
        """Everything closed: the port, every connection (each told why), mDNS, the tasks."""
        self._stop_listening()
        for link in list(self.links):
            if link.session is not None and not link.session.closed:
                self._handle(link, link.session.close(STOPPED))
            self._shut(link)
        await self.stop_finding()
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
