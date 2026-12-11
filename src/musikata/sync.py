"""Sync, the app's side (A8.19, R20.1, R20.3 to R20.7, R20.12, R13.12): the bridge between the sync
engine (`musikata_core.sync.engine`, on a thread of its own) and the Settings › Sync page and the
music folder's card.

What the page and the card show are plain functions of the engine's `State` and the settings
(`page_of`, `card_of` and the texts they are made of), tested for every state without Qt; what a
typed name, port or address may be are plain functions too (`name_problem`, `port_of_text`,
`address_of`). `Sync` is the bridge: it holds the settings, makes and starts the engine the first
time sync is turned on with a music folder open (R13.1: none before), hands it each change from
the page, and takes each State the engine makes on its thread onto the GUI thread through a queued
signal (A1.3). "Never reached" cleared by the engine is kept (`on_reached`), and the network's
changes reach it (`network_changed`, from `QNetworkInformation` in `app`).

- **A root that can't be written doesn't sync** (R20.1): the page says "Music root is readonly",
  Find computers and Add by address wait, and the engine is kept off; the card shows no icon.
- **Find computers** (R20.10, A8.5) turns sync on when it is off, then lists what each MusiKata
  heard answers, by name and address, none "Paired" until #177 pairs; on a network the system
  calls Public, it says pairing works only by address there (#178's walk thru of Dec 11, item 3).
- **The list of copies** is the cluster's (#177): empty until then, and the page then shows nothing
  of it (no heading, no line). Each copy's colour, and this computer's, are drawn from a fixed
  palette in turn (Theme.qml's `computers`), this computer first, until the cluster keeps them
  (A8.19, #177).
- **Refused** (A8.6, #178's walk thru of Dec 11, item 1): a line per key refused, with Explain and
  Dismiss, and Pair again for a new key, which waits for pairing (#177): shown disabled, its
  tooltip saying so. "Explaining · 8 min left" takes Explain's place while it lasts.
- **Pause sync and the speed limit** (R20.19) are #179's: left out of the page until then.
- **The card's sync icon** (R20.7, L39-sync-card) shows once the library is paired, and only then
  (#177 pairs it): its tooltip is the state's; the green line runs only while songs move (#179)."""

from __future__ import annotations

import logging
import math
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, tzinfo
from typing import Any, Protocol

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication

from musikata_core import settings
from musikata_core.clock import Clock, SystemClock
from musikata_core.sync import engine, firewall, peers, session, wire
from musikata_core.sync.peers import Presence, Try

log = logging.getLogger(__name__)

READ_ONLY = "Music root is readonly"  # R20.1, R13.12
MISSING = "The music folder isn't there, so it can't sync"  # R2.10
FIND_PUBLIC = "On a public network, pairing works only by address."  # A8.5
LOOKING = "Looking for computers"
NONE_FOUND = "No other computer found yet"
OFF_LINE = "Sync is off"  # the address line while sync is off: nothing listens
PAIR_LATER = "Pairing comes in a later version"  # Pair again and Unpair until #177
UNPAIR_NOTE = "Unpairing doesn't take the music off that computer."  # R20.12
NAME_TIP = "This computer's name, as your other computers show it"
COLOUR_TIP = "Colour in Sync's listings"  # S08
EXPLAIN_TIP = "Tell that computer why for the next 10 minutes"  # S06
DISMISS_TIP = "Take this line off; a later try lists it again"
FIND_TIP = "List the computers on this network that sync can reach"
ADD_TIP = "Reach a computer by its address and port, over a VPN or another network"
NO_FIND_OFF = "Turns sync on, then lists the computers on this network that sync can reach"
SAY_PUBLIC = "This network is marked Public, so other computers can't find this one."
FULLY_SYNCED = "Fully synced"  # R20.7
NONE_REACHABLE = "No other computer reachable"  # R20.7
CARD_OFF = "Sync is off"


# ---------- the texts, plain functions of the engine's State ----------


def host_of(address: str) -> str:
    """The host of an address as the edge says it ("192.168.1.52:51234", "[fd12::5]:22718"),
    without its port or brackets; "" for none."""
    if address.startswith("["):
        return address[1:].split("]", 1)[0]
    if address.count(":") == 1:
        return address.split(":", 1)[0]
    return address


def address_text(host: str, port: int) -> str:
    """An address as typed on another computer: "10.0.0.5:22718", "[fd12::5]:22718"."""
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _clock_text(when: datetime) -> str:
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def tries_text(attempts: int, at: datetime, now: datetime, zone: tzinfo | None = None) -> str:
    """A refusal's tries and its latest, in this computer's zone: "3 tries, last 10:42 AM" today,
    "1 try, last Dec 9" another day (another year's with its year)."""
    local, today = at.astimezone(zone), now.astimezone(zone)
    if local.date() == today.date():
        last = _clock_text(local)
    else:
        last = f"{_MONTHS[local.month - 1]} {local.day}"
        if local.year != today.year:
            last += f", {local.year}"
    return f"{attempts} {'try' if attempts == 1 else 'tries'}, last {last}"


def explaining_text(seconds: float) -> str:
    """Explain's time left, in whole minutes rounded up: "Explaining · 8 min left"."""
    return f"Explaining · {max(1, math.ceil(seconds / 60))} min left"


def refusal_text(refusal: peers.Refusal, names: Mapping[str, str]) -> str:
    """A refused key's line (A8.6, S06): where it came from, as whom, and why, in words: "A computer
    at 192.168.1.41 tried to connect as Laptop, with a new key"."""
    host = host_of(refusal.address)
    who = f"A computer at {host}" if host else "A computer"
    name = names.get(refusal.computer or "", "")
    reason = refusal.reason
    if reason == session.NEW_KEY and name:
        return f"{who} tried to connect as {name}, with a new key"
    if reason == session.REMOVED:
        if name:
            return f"{who} tried to connect as {name}, which was unpaired"
        return f"{who} that was unpaired tried to connect"
    if reason == session.NOT_IN_CLUSTER:
        return f"{who} that isn't paired with this library tried to connect"
    if reason == session.ANOTHER_LIBRARY:
        return f"{who} tried to connect with another library"
    if reason == session.THIS_COMPUTER:
        return f"{who} tried to connect with this computer's own key"
    if reason == session.NEW_KEY:
        return f"{who} tried to connect with a new key"
    return f"{who} tried to connect, but its key didn't check out"


def refusal_line(
    refusal: peers.Refusal, names: Mapping[str, str], now: datetime, zone: tzinfo | None = None
) -> dict[str, Any]:
    """A refused key as the page lists it: its line, its tries, Explain's time left ("" when not
    explaining), whether Explain can be pressed (a key it can tell: a proof that didn't check out
    named none), and whether Pair again shows (a new key only)."""
    return {
        "key": refusal.key,
        "fingerprint": refusal.fingerprint or "",
        "text": refusal_text(refusal, names),
        "tries": tries_text(refusal.attempts, refusal.at, now, zone),
        "explaining": (
            explaining_text(refusal.explained_for) if refusal.explained_for is not None else ""
        ),
        "canExplain": refusal.fingerprint is not None,
        "pairAgain": refusal.reason == session.NEW_KEY,
    }


def refused_hint(name: str) -> str:
    """The refused computer's unexplained line's hint (#178's walk thru of Dec 11, item 1)."""
    return f"Look at {name}'s Sync page to see why"


def copy_line(
    copy: peers.Copy, now: datetime, colour: int, zone: tzinfo | None = None
) -> dict[str, Any]:
    """A copy's line (R20.12, S06, S08): its name, Online or "Last seen Dec 9", what needs a look
    (`detail`, amber with the warning glyph: a new key, a refusal, a newer version, its clock off,
    a firewall maybe blocking it, the first that holds) and a quiet hint after it (`hint`: where
    to see why it refused), and its colour's place in the palette."""
    status = "Online" if copy.presence is Presence.ONLINE else peers.last_seen_text(
        copy.last_seen, now, zone)  # fmt: skip
    detail = hint = ""
    if copy.new_key:
        detail = peers.new_key_text(copy.name)
    elif copy.refused is not None:
        detail = peers.refused_text(copy.name, copy.refused)
        hint = "" if copy.refused else refused_hint(copy.name)
    elif copy.newer_format:
        detail = peers.newer_format_text(copy.name)
    elif copy.clock_off and copy.offset_ms is not None:
        detail = peers.clock_off_text(copy.name, copy.offset_ms)
    elif copy.blocked:
        detail = firewall.copy_blocking_text()
    return {
        "computer": copy.computer,
        "name": copy.name,
        "status": status,
        "detail": detail,
        "hint": hint,
        "warn": detail != "",
        "online": copy.presence is Presence.ONLINE,
        "colour": colour,
    }


def target_text(target: peers.TargetState) -> str:
    """How an address added stands, in a few words."""
    if target.refused is not None:
        return "Refused this computer"
    if target.state is Try.REACHED:
        return "Connected"
    if target.state is Try.MINE:
        return "This computer"
    if target.state is Try.NOT_OURS:
        return "Not paired with this library"
    if target.state is Try.TRYING:
        return "Connecting"
    if target.failures:
        return "Can't be reached; tried again on its own"
    return ""


def name_problem(text: str) -> str:
    """Why `text` can't be this computer's display name (R20.6), or ""."""
    name = wire.clean(text, wire.MAX_NAME).strip()
    if not name:
        return "Type a name for this computer, such as Studio-PC"
    if len(text.strip()) > 63:
        return "At most 63 characters"
    return ""


def port_of_text(text: object) -> int | str:
    """The port typed (R20.4), or why it can't be one."""
    words = str(text).strip()
    if not words.isdigit() or not 1 <= int(words) <= 65535:
        return "A port from 1 to 65535, such as 22718"
    return int(words)


def address_of(text: str, default_port: int) -> tuple[str, int] | str:
    """Add by address…'s host and port from what was typed (R20.3): "192.168.1.37",
    "192.168.1.37:22718", "desktop.lan:22719", "[fd12::5]:22718" or a bare IPv6 address, the port
    `default_port` when none is given; or why it can't be one (A8.5's refusal, in words)."""
    words = text.strip()
    host, port = words, str(default_port)
    if words.startswith("["):
        inside, _, rest = words[1:].partition("]")
        if rest and not rest.startswith(":"):
            return "An address and port, such as [fd12::5]:22718"
        host, port = inside, rest[1:] if rest else port
    elif words.count(":") == 1:
        host, port = words.split(":")
    if not host:
        return "A host name or an address, such as 192.168.1.37 or desktop.lan:22718"
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        return "A port from 1 to 65535, such as 22718"
    from musikata_core.sync.net import address_problem  # the engine's own rule (A8.5)

    if address_problem(host, int(port)):
        return "A host name or an address, without spaces, such as desktop.lan"
    return host, int(port)


# ---------- the page and the card ----------


@dataclass(frozen=True)
class Shown:
    """What the page is made from beside the engine's State: the settings, this computer's name,
    whether the root can be written (`blocked`: why not, "" when it can), the platform, and the
    names of the computers the cluster knows (#177)."""

    config: settings.Sync
    name: str
    blocked: str = ""
    platform: str = sys.platform
    names: Mapping[str, str] | None = None
    typed: Mapping[str, str] | None = None  # what was typed that isn't a value yet, and why
    adding: bool = False  # Add by address…'s field open


def page_of(
    state: engine.State | None, shown: Shown, now: datetime, zone: tzinfo | None = None
) -> dict[str, Any]:
    """The Sync page as QML shows it (R20.6's order, S06), from the engine's State (None while
    sync hasn't run in this session) and what the page is made from."""
    c = shown.config
    names = dict(shown.names or {})
    typed = dict(shown.typed or {})
    can = not shown.blocked
    on = c.on and can
    snap = state.peers if state is not None else None
    running = on and snap is not None and snap.on
    port_line = peers.port_text(snap.port) if running and snap is not None else ""
    found = [
        {"name": f.name, "address": host_of(f.address), "paired": f.paired,
         "text": f"{f.name} · {host_of(f.address)}"}
        for f in (state.found if state is not None and state.finding else ())
    ]  # fmt: skip
    finding = state is not None and state.finding and running
    public = state is not None and state.network_public is True and running
    status = ""
    if finding and not found:
        status = LOOKING if state is not None and state.asking else NONE_FOUND
    targets = {t.target: t for t in (snap.targets if snap is not None else ())}
    bad = {(h, p): why for h, p, why in (state.bad_addresses if state is not None else ())}
    addresses = []
    for i, (host, port) in enumerate(c.addresses):
        target = targets.get(peers.Address(host, port))
        why = bad.get((host, port), "")
        words = why or (target_text(target) if target is not None and running else "")
        addresses.append({"index": i, "text": address_text(host, port), "status": words,
                          "warn": bool(why)})  # fmt: skip
    copies = [
        copy_line(copy, now, i + 1, zone) for i, copy in enumerate(snap.copies if snap else ())
    ]
    refusals = [refusal_line(r, names, now, zone) for r in (snap.refusals if snap else ())]
    help_ = state.firewall if state is not None and state.firewall is not None else None
    if help_ is None:  # sync not on yet: the ports by name, the firewalls found once it is
        help_ = firewall.help_for(shown.platform, (), c.port)
    problems = []
    if state is not None:
        if state.key_error:
            problems.append(f"Sync can't run: {state.key_error}")
        if state.mdns_error and running:
            problems.append(
                f"Other computers can't be found on this network ({state.mdns_error}); Add by "
                "address works without it."
            )
        if state.error:
            problems.append(f"Something went wrong: {state.error}")
    return {
        "on": on,
        "canSync": can,
        "blocked": shown.blocked,
        "firstLine": firewall.FIRST_ON if not on and c.never_reached and can else "",
        "name": typed.get("name", shown.name),
        "nameError": typed.get("nameError", ""),
        "port": typed.get("port", str(c.port)),
        "portError": typed.get("portError", ""),
        "address": (snap.address if running and snap is not None else OFF_LINE),
        "portProblem": port_line,
        "colour": 0,
        "findEnabled": can,
        "findTip": FIND_TIP if on else NO_FIND_OFF,
        "finding": finding,
        "found": found,
        "findStatus": status,
        "findPublic": FIND_PUBLIC if finding and public else "",
        "addEnabled": can,
        "adding": shown.adding,
        "addError": typed.get("addError", ""),
        "addText": typed.get("add", ""),
        "addresses": addresses,
        "copies": copies,
        "unpairNote": UNPAIR_NOTE if copies else "",
        "refusals": refusals,
        "firewallText": help_.text,
        "commands": list(help_.commands),
        "firewallNote": help_.note,
        "blocking": (
            firewall.blocking_text(c.port)
            if running and snap is not None and snap.never_reached
            else ""
        ),  # fmt: skip
        "public": (
            public_text(state.public_reason, shown.platform) if public and state is not None else ""
        ),  # fmt: skip
        "problems": problems,
    }


def public_text(reason: str, platform: str = sys.platform) -> str:
    """Why this computer isn't announced on a Public network (A8.5, #178's walk thru of Dec 11,
    item 3), and what to do: on Windows, change it to Private in its network settings; on Linux,
    the firewalld zone named."""
    if platform == firewall.WINDOWS:
        return f"{SAY_PUBLIC} Change it to Private in Windows' network settings."
    if reason:
        return f"{SAY_PUBLIC} ({reason[0].upper()}{reason[1:]}.)"
    return SAY_PUBLIC


def card_of(state: engine.State | None, paired: bool, on: bool, blocked: str) -> dict[str, Any]:
    """The card's sync icon (R20.7, L39-sync-card): shown once the library is paired, and never on
    a root that can't be written (R20.1); its tooltip the state ("Fully synced", "No other
    computer reachable", "Desktop has a newer version. Update here to keep syncing.", "Sync is
    off"), its tone (faint while off, amber for what needs updating) and the green line, which
    runs only while songs move (#179: never yet)."""
    if not paired or blocked:
        return {"shown": False, "tip": "", "tone": "", "moving": False}
    snap = state.peers if state is not None else None
    if not on or snap is None or not snap.on:
        return {"shown": True, "tip": CARD_OFF, "tone": "faint", "moving": False}
    newer = next((c for c in snap.copies if c.newer_format), None)
    if newer is not None:
        tip, tone = peers.newer_format_text(newer.name), "warn"
    elif not snap.any_online:
        tip, tone = NONE_REACHABLE, "faint"
    else:
        tip, tone = FULLY_SYNCED, ""
    return {"shown": True, "tip": tip, "tone": tone, "moving": False}


def tray_state(card: Mapping[str, Any], folder: str) -> str:
    """What the tray or menu bar icon's tooltip says of MusiKata when no song plays (R20.8): the
    card's sync state once the icon shows on the card (R20.7), else the music folder."""
    return str(card.get("tip", "")) if card.get("shown") else folder


# ---------- the bridge ----------


class EngineLike(Protocol):
    """What the bridge asks of the engine (`engine.Engine`; a test's fake)."""

    def start(self) -> None: ...

    def close(self) -> None: ...

    def set_on(self, on: bool) -> None: ...

    def set_port(self, port: int) -> None: ...

    def set_name(self, name: str) -> None: ...

    def add_address(self, host: str, port: int) -> None: ...

    def remove_address(self, host: str, port: int) -> None: ...

    def network_changed(self) -> None: ...

    def explain(self, fingerprint: str) -> None: ...

    def dismiss(self, key: str) -> None: ...

    def find(self, on: bool) -> None: ...


# makes the engine: its config, then where its States and "reached" go (on the sync thread)
MakeEngine = Callable[
    [engine.Config, Callable[[engine.State], None], Callable[[], None]], EngineLike
]


class Sync(QObject):
    """The Sync page's and the card's bridge (A8.19). `config` is the shared settings' `sync`
    group as read, `name` this computer's display name, `make` makes the engine (the first time
    sync is on with this root open), `keep` keeps a change of the `sync` group's fields and
    `keep_name` the display name (each on the thread that keeps the shared settings, given by
    `app`), `blocked` why this root can't sync ("" when it can: R20.1). `paired` says whether the
    library is paired (#177: never yet)."""

    changed = Signal()
    _arrived = Signal(object)  # a State, from the sync thread
    _reached = Signal()  # "never reached" cleared, from the sync thread

    def __init__(
        self,
        config: settings.Sync,
        name: str,
        make: MakeEngine,
        keep: Callable[[Mapping[str, object]], object] = lambda _f: None,
        keep_name: Callable[[str], object] = lambda _n: None,
        blocked: str = "",
        clock: Clock | None = None,
        platform: str = sys.platform,
        paired: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._shown = Shown(config, name, blocked, platform)
        self._make, self._keep, self._keep_name = make, keep, keep_name
        self._clock = clock if clock is not None else SystemClock()
        self._paired = paired
        self._engine: EngineLike | None = None
        self._state: engine.State | None = None
        self._closed = False
        self._arrived.connect(self._take, Qt.ConnectionType.QueuedConnection)
        self._reached.connect(self._was_reached, Qt.ConnectionType.QueuedConnection)
        if self._runs():
            self._start()

    # ---------- the engine

    def _runs(self) -> bool:
        return self._shown.config.on and not self._shown.blocked

    def _start(self) -> None:
        """The engine made and started, once (sync on, this root writable)."""
        if self._engine is not None or self._closed:
            return
        c, name = self._shown.config, self._shown.name
        made = self._make(
            engine.Config(c.on, c.port, name, c.addresses, c.never_reached),
            self._arrived.emit,
            self._reached.emit,
        )
        self._engine = made
        try:
            made.start()
        except Exception:
            log.exception("sync couldn't start")

    def _take(self, state: engine.State) -> None:
        if self._closed:
            return
        self._state = state
        self.changed.emit()

    def _was_reached(self) -> None:
        if self._shown.config.never_reached:
            self._set_config(never_reached=False)
            self.changed.emit()

    def _set_config(self, **fields: object) -> None:
        self._shown = replace(self._shown, config=replace(self._shown.config, **fields))  # type: ignore[arg-type]
        kept = dict(fields)
        if "addresses" in kept:
            kept["addresses"] = [{"host": h, "port": p} for h, p in self._shown.config.addresses]
        self._keep(kept)

    def _typed(self, **fields: str) -> None:
        typed = {**(self._shown.typed or {}), **fields}
        self._shown = replace(self._shown, typed={k: v for k, v in typed.items() if v})

    def set_blocked(self, blocked: str) -> None:
        """Why this root can't sync now ("" when it can, R20.1): read-only found by a refused save
        stops sync at once."""
        if blocked == self._shown.blocked:
            return
        self._shown = replace(self._shown, blocked=blocked)
        if self._engine is not None:
            self._engine.set_on(self._runs())
        elif self._runs():
            self._start()
        self.changed.emit()

    def set_paired(self, paired: bool) -> None:
        if paired != self._paired:
            self._paired = paired
            self.changed.emit()

    @Slot()
    def network_changed(self) -> None:
        """The network changed (QNetworkInformation, A8.6): the engine reconnects at once."""
        if self._engine is not None:
            self._engine.network_changed()

    def close(self) -> None:
        """MusiKata closing: sync turned off, the port closed and the announcement taken back, a
        few seconds at most (A8.19)."""
        self._closed = True
        made, self._engine = self._engine, None
        if made is not None:
            made.close()

    # ---------- what the page does

    @Slot(bool)
    def setOn(self, on: bool) -> None:  # noqa: N802
        """The Sync switch (R20.6, R20.4)."""
        if self._shown.blocked:
            return
        self._set_config(on=on)
        if self._engine is None:
            if on:
                self._start()
        else:
            self._engine.set_on(on)
            if not on:
                self._engine.find(False)
        self.changed.emit()

    @Slot(str)
    def setName(self, text: str) -> None:  # noqa: N802
        """This computer's display name, as typed (R20.6)."""
        problem = name_problem(text)
        if problem:
            self._typed(name=text, nameError=problem)
        else:
            name = text.strip()
            self._typed(name="", nameError="")
            if name != self._shown.name:
                self._shown = replace(self._shown, name=name)
                self._keep_name(name)
                if self._engine is not None:
                    self._engine.set_name(name)
        self.changed.emit()

    @Slot(str)
    def setPort(self, text: str) -> None:  # noqa: N802
        """The port, as typed (R20.4): never moved on its own, only here."""
        port = port_of_text(text)
        if isinstance(port, str):
            self._typed(port=text, portError=port)
        else:
            self._typed(port="", portError="")
            if port != self._shown.config.port:
                self._set_config(port=port)
                if self._engine is not None:
                    self._engine.set_port(port)
        self.changed.emit()

    @Slot()
    def find(self) -> None:
        """Find computers (R20.10): sync turned on when it is off, then each MusiKata heard asked
        its name, until the page is left (`stopFinding`)."""
        if self._shown.blocked:
            return
        if not self._shown.config.on:
            self.setOn(True)
        if self._engine is not None:
            self._engine.find(True)
        self.changed.emit()

    @Slot()
    def stopFinding(self) -> None:  # noqa: N802
        if self._engine is not None:
            self._engine.find(False)

    @Slot(bool)
    def openAdd(self, opened: bool) -> None:  # noqa: N802
        """Add by address…'s field shown or put away."""
        self._shown = replace(self._shown, adding=opened and not self._shown.blocked)
        self._typed(add="", addError="")
        self.changed.emit()

    @Slot(str)
    def addAddress(self, text: str) -> None:  # noqa: N802
        """Add by address… (R20.3, A8.5): kept, and tried at once and again while it can't be
        reached; or why it can't be one said under the field."""
        if self._shown.blocked:
            return
        found = address_of(text, self._shown.config.port)
        if isinstance(found, str):
            self._typed(add=text, addError=found)
        elif found in self._shown.config.addresses:
            self._typed(add=text, addError=f"{address_text(*found)} is added already")
        else:
            self._set_config(addresses=(*self._shown.config.addresses, found))
            self._shown = replace(self._shown, adding=False)
            self._typed(add="", addError="")
            if self._engine is not None:
                self._engine.add_address(*found)
        self.changed.emit()

    @Slot(int)
    def removeAddress(self, index: int) -> None:  # noqa: N802
        added = self._shown.config.addresses
        if not 0 <= index < len(added):
            return
        host, port = added[index]
        self._set_config(addresses=added[:index] + added[index + 1 :])
        if self._engine is not None:
            self._engine.remove_address(host, port)
        self.changed.emit()

    @Slot(str)
    def explain(self, fingerprint: str) -> None:
        """Explain (A8.6): that key told the reason for the next 10 minutes."""
        if self._engine is not None and fingerprint:
            self._engine.explain(fingerprint)

    @Slot(str)
    def dismiss(self, key: str) -> None:
        if self._engine is not None:
            self._engine.dismiss(key)

    @Slot(str)
    def copy(self, text: str) -> None:
        """A firewall command copied (R20.5)."""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

    # ---------- what QML reads

    def page(self) -> dict[str, Any]:
        return page_of(self._state, self._shown, self._clock.now())

    def card(self) -> dict[str, Any]:
        return card_of(self._state, self._paired, self._runs(), self._shown.blocked)

    @property
    def state(self) -> engine.State | None:
        return self._state

    @property
    def config(self) -> settings.Sync:
        return self._shown.config

    pageShown = QtProperty(dict, page, notify=changed)  # noqa: N815
    cardShown = QtProperty(dict, card, notify=changed)  # noqa: N815


def engine_maker(
    folder: str,
    computer: str,
    cluster: session.Cluster | None = None,
    names: Mapping[str, str] | None = None,
) -> MakeEngine:
    """The real engine's maker: the key in the shared settings folder (`folder`), this computer's
    id, the cluster (#177: none yet) and its names, mDNS by python-zeroconf (A8.3)."""

    def make(
        config: engine.Config,
        on_state: Callable[[engine.State], None],
        on_reached: Callable[[], None],
    ) -> EngineLike:
        from musikata_core.sync.net import ZeroconfFinder

        return engine.Engine(
            folder, computer, config, cluster or session.Cluster(), names or {},
            finder=ZeroconfFinder(), on_state=on_state, on_reached=on_reached,
        )  # fmt: skip

    return make


def blocked_text(missing: bool, read_only: bool) -> str:
    """Why this root can't sync (R20.1, R2.10), or ""."""
    if missing:
        return MISSING
    return READ_ONLY if read_only else ""
