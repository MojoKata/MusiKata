"""Sync's engine, a first cut (A8.1, A8.19): the edges and the logic joined on the sync thread, for
the app. It runs one asyncio loop on a thread of its own ("sync"); everything the logic and `net`
hold lives there, and every call from another thread is passed to it. What the app shows comes out
as a State, made after each change and handed to `on_state` (on the sync thread: the app queues it
to its GUI thread), and kept for `state()`.

    engine = Engine(folder, computer_id, Config(on=True, name="Studio-PC"), cluster, names)
    engine.start()                       # the thread; the key read or made (store)
    engine.set_on(False); engine.set_port(22719); engine.add_address("10.0.0.5", 22718)
    engine.state()                       # State: peers' snapshot, the key's and mDNS's errors, …
    engine.close()                       # sync off: the port closed, the announcement taken back

What it joins, and what is still to come:

- **The app's settings,** passed in as a Config (sync on or off, the port, this computer's display
  name, the addresses added, "never reached"); the Sync page that changes them, and the shared
  settings' fields that keep them, are the app's side (A8.19, a later slice). "Never reached"
  cleared is handed back to be saved (`on_reached`).
- **The key** from the shared settings folder (`store.load_key`): made when missing, made private,
  set aside when broken; when it can't be used, sync stays off and the State says why.
- **The cluster** (A8.9's, from its file when that is built) passed in, with the members' names.
- **The firewall help** (A8.7): on Linux `systemctl is-active ufw firewalld` is asked when sync
  turns on, under a timeout, and `firewall` makes the help from what it said.
- **The network** (`net`), `peers` and the sessions; this computer's addresses from its interfaces,
  looked at when sync turns on and when the network changes (`network_changed`, from the app's
  QNetworkInformation).

No log, merge or transfer yet: those come with their mechanisms (#178's later slices)."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass, replace
from typing import Any, TypeVar

from musikata_core.clock import Clock, SystemClock
from musikata_core.sync import firewall, keys, net, peers, store
from musikata_core.sync.session import Cluster, Me

log = logging.getLogger(__name__)

SYSTEMCTL_S = 5.0  # seconds systemctl has to answer before the help names the ports alone
STOP_S = 10.0  # seconds the thread has to close everything when the engine closes
T = TypeVar("T")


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
    can't ("": it can; Add by address works either way), and the firewall help."""

    peers: peers.Snapshot
    port: int | None = None
    key_error: str = ""
    mdns_error: str = ""
    firewall: firewall.Help | None = None
    fingerprint: str = ""  # this computer's key's, once read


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


class Engine:
    """Sync for one computer: its id, the shared settings folder its key is kept in (`folder`),
    the app's settings, the cluster and the members' names. `finder` is the mDNS (None: none, as
    in tests that add addresses), `host` the address to listen on ("": every one). The rest are
    the outside world, passed in: the clock, this computer's addresses, systemctl, the platform."""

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
    ) -> None:
        self.folder, self.computer, self.config = folder, computer, config
        self.cluster, self.names = cluster, dict(names)
        self.clock = clock if clock is not None else SystemClock()
        self.finder, self.host = finder, host
        self.on_state, self.on_reached = on_state, on_reached
        self._addresses, self._ask_firewall, self.platform = addresses, ask_firewall, platform
        self._instance = instance
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._lock = threading.Lock()
        self._state = State(self._empty())
        self.net: net.Net | None = None
        self.peers: peers.Peers | None = None
        self._help: firewall.Help | None = None
        self._services: frozenset[str] = frozenset()
        self._key_error = ""
        self._fingerprint = ""
        self._publishing = False

    def _empty(self) -> peers.Snapshot:
        return peers.Peers(self.computer, {}, self.clock, port=self.config.port).snapshot()

    # ----- the thread

    def start(self) -> None:
        """The sync thread started, the key read, and sync on if the settings say so; returns once
        it runs."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._main, name="sync", daemon=True)
        self._thread.start()
        self._ready.wait()

    def _main(self) -> None:
        asyncio.run(self._run())

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        timer: asyncio.Task[None] | None = None
        try:
            self._begin()
            if self.net is not None:
                timer = asyncio.get_running_loop().create_task(self.net.run_timer())
                if self.config.on:
                    await self._turn_on()
        finally:
            self._publish()
            self._ready.set()
        await self._stop.wait()
        if self.net is not None and self.peers is not None:
            self.net.act(self.peers.turn_off())
            await self.net.close()
        if timer is not None:
            timer.cancel()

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
            net.server_context(self.folder, found.key),
            self.finder,
            host=self.host,
            on_change=self._changed,
            on_reached=self.on_reached,
        )
        for host, port in self.config.addresses:
            self.peers.add_address(host, port)

    def _members(self) -> dict[str, str]:
        return {c: self.names.get(c, c) for c in self.cluster.members if c != self.computer}

    def close(self) -> None:
        """Sync turned off and the thread ended: the port closed, connections told, the
        announcement taken back."""
        loop, thread = self._loop, self._thread
        if loop is None or thread is None or self._stop is None:
            return
        stop = self._stop
        loop.call_soon_threadsafe(stop.set)
        thread.join(STOP_S)
        self._thread = None

    def call(self, fn: Callable[[], T]) -> T:
        """`fn` run on the sync thread, its result returned (or its exception raised) here."""
        loop = self._loop
        if loop is None:
            raise RuntimeError("the engine isn't running")
        done: Future[T] = Future()

        def run() -> None:
            try:
                done.set_result(fn())
            except BaseException as e:  # handed to the caller
                done.set_exception(e)

        loop.call_soon_threadsafe(run)
        return done.result(STOP_S * 3)

    def wait(self, work: Callable[[], Any]) -> Any:
        """A coroutine made by `work` run on the sync thread, its result returned here."""
        loop = self._loop
        if loop is None:
            raise RuntimeError("the engine isn't running")
        return asyncio.run_coroutine_threadsafe(work(), loop).result(STOP_S * 3)

    def _later(self, fn: Callable[[], object]) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(fn)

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

    def add_address(self, host: str, port: int) -> None:
        """Add by address… (R20.3): tried at once while sync is on, and again while it can't be
        reached."""
        self._later(lambda: self._act(lambda p: p.add_address(host, port)))

    def remove_address(self, host: str, port: int) -> None:
        self._later(lambda: self._act(lambda p: p.remove_address(host, port)))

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
        """The network changed (the app's QNetworkInformation): addresses looked at again, every
        copy connected again at once."""

        def change() -> None:
            self._act(lambda p: p.addresses(self._addresses()))
            self._act(lambda p: p.network_changed())

        self._later(change)

    def explain(self, fingerprint: str) -> None:
        self._later(lambda: self._act(lambda p: p.explain(fingerprint)))

    def dismiss(self, key: str) -> None:
        self._later(lambda: self._act(lambda p: p.dismiss(key)))

    # ----- on the sync thread

    def _spawn(self, work: Any) -> None:
        asyncio.get_running_loop().create_task(work)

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
        if self.platform.startswith(firewall.LINUX):
            output = await asyncio.get_running_loop().run_in_executor(None, self._ask_firewall)
            self._services = firewall.found(output)
        self._help = firewall.help_for(self.platform, self._services, self.config.port)
        self._changed()

    async def _turn_off(self) -> None:
        if self.peers is None or self.net is None:
            return
        self.net.act(self.peers.turn_off())
        await self.net.stop_finding()
        self._changed()

    def _changed(self) -> None:
        """A change: one State made for every change made by the time the loop gets to it."""
        if self._publishing or self._loop is None:
            return
        self._publishing = True
        self._loop.call_soon(self._publish)

    def _publish(self) -> None:
        self._publishing = False
        snapshot = self.peers.snapshot() if self.peers is not None else self._empty()
        state = State(
            snapshot,
            self.net.port if self.net is not None else None,
            self._key_error,
            self.net.mdns_error if self.net is not None else "",
            self._help,
            self._fingerprint,
        )
        with self._lock:
            self._state = state
        try:
            self.on_state(state)
        except Exception:  # the app's own; sync carries on
            log.exception("sync's state couldn't be handed to the app")
