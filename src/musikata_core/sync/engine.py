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
- **The cluster** (A8.9's, from its file when that is built) passed in, with the members' names.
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

No log, merge or transfer yet: those come with their mechanisms (#178's later slices)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import subprocess
import sys
import threading
from collections.abc import Callable, Coroutine, Mapping
from concurrent.futures import Future
from dataclasses import dataclass, replace
from typing import Any

from musikata_core.clock import Clock, SystemClock
from musikata_core.sync import firewall, keys, lan, net, peers, store
from musikata_core.sync.session import Cluster, Me

log = logging.getLogger(__name__)

SYSTEMCTL_S = 5.0  # seconds systemctl has to answer before the help names the ports alone
STOP_S = 3.0  # seconds the thread has to close everything when the engine closes
CALL_S = 30.0  # seconds a test's `call` waits for the sync thread
TIMER_RESTARTS = 10  # the timer started again this many times at most, then the error stands


@dataclass(frozen=True)
class Config:
    """The app's settings of sync (R20.6): on or off, the port, this computer's display name, the
    addresses added (host and port), and A8.7's "never reached" flag."""

    on: bool = False
    port: int = peers.PORT
    name: str = "MusiKata"
    addresses: tuple[tuple[str, int], ...] = ()
    never_reached: bool = True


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


@dataclass(frozen=True)
class Found:
    """A MusiKata Find computers heard and asked (A8.5, R20.10): its display name, the address it
    answered on ("host:port"), and whether its key is a member's of this library's cluster."""

    name: str
    address: str
    paired: bool = False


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
        cluster: Cluster,
        names: Mapping[str, str],
        *,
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
    ) -> None:
        self.folder, self.computer, self.config = folder, computer, config
        self.cluster, self.names = cluster, dict(names)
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
        self._found: dict[str, Found] = {}
        self._asking = 0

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
        self._publish()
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
            **self._net_options,
        )
        for host, port in self.config.addresses:
            self._add(host, port)

    def _members(self) -> dict[str, str]:
        return {c: self.names.get(c, c) for c in self.cluster.members if c != self.computer}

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
            self._act(lambda p: p.set_members(self._members()))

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
                self._found.clear()
            self._changed()

        self._later(change)

    def _ask_heard(self) -> None:
        """While finding, each instance heard not yet asked is asked (on the sync thread)."""
        if not self._finding or self.peers is None or self.net is None or not self.peers.on:
            return
        for instance in self.peers.instances:
            if instance not in self._asked:
                self._asked.add(instance)
                self._spawn(self._ask(instance), "asking a computer its name")

    async def _ask(self, instance: str) -> None:
        assert self.net is not None
        self._asking += 1
        try:
            answered = await self.net.ask(peers.Instance(instance))
        finally:
            self._asking -= 1
        mine = answered is not None and keys.same_fingerprint(
            answered.fingerprint, self._fingerprint
        )
        if answered is not None and self._finding and instance in self._asked and not mine:
            paired = self.cluster.member_of(answered.fingerprint) is not None
            self._found[instance] = Found(answered.name, answered.address, paired)
        self._changed()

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
        self._changed()

    def _changed(self) -> None:
        """A change: one State made for every change made by the time the loop gets to it."""
        if self._loop is None:
            return
        self._ask_heard()
        if self._publishing:
            return
        self._publishing = True
        self._loop.call_soon(self._publish)

    def _publish(self) -> None:
        self._publishing = False
        try:
            snapshot = self.peers.snapshot() if self.peers is not None else self._empty()
        except Exception as e:
            log.exception("sync's snapshot failed")
            self._error = f"the snapshot: {type(e).__name__}: {e}"
            snapshot = self._empty()
        edge = self.net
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
            tuple(self._found.values()),
            self._asking,
        )
        with self._lock:
            self._state = state
        try:
            self.on_state(state)
        except Exception:  # the app's own; sync carries on
            log.exception("sync's state couldn't be handed to the app")


def _settle[T](future: asyncio.Future[T], value: T) -> None:
    if not future.done():
        future.set_result(value)
