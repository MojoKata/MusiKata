"""Sync, the app's side (A8.19, R20.1, R20.3 to R20.12, R13.12): the bridge between the sync
engine (`musikata_core.sync.engine`, on a thread of its own) and the Settings › Sync page, the
pairing panel, the request, the questions Unpair asks, and the music folder's card.

What the page, the dialogs and the card show are plain functions of the engine's `State` and the
settings (`page_of`, `panel_of`, `card_of` and the texts they are made of), tested for every state
without Qt; what a typed name, port or address may be are plain functions too (`name_problem`,
`port_of_text`, `address_of`). `Sync` is the bridge: it holds the settings, makes and starts the
engine on the music folder (`engine_maker`: its index's key as the app found it, A2.9) the first
time sync is turned on, or at once when the folder holds a cluster (`held`: it was paired, so the
card, the copies and the notice show even while sync is off), hands it each change from the page,
and takes each State the engine makes on its thread onto the GUI thread through a queued signal
(A1.3). "Never reached" cleared by the engine is kept (`on_reached`), and the network's changes
reach it (`network_changed`, from `QNetworkInformation` in `app`).

- **A root that can't be written doesn't sync** (R20.1): the page says "Music root is readonly",
  Find computers and Add by address wait, and the engine is kept off; the card shows no icon.
- **Find computers** (R20.10, A8.5, A8.8) turns sync on when it is off, then lists what each
  MusiKata heard answers, by name and address, and each address added, "Paired" or "Added" a pill
  at its right; a row picked opens the pairing panel on it (`pick`). Add by address… asks the
  address added its name as Find computers does, so it is listed with those found. On a network
  the system calls Public, it says pairing works only by address there (#178's walk thru of
  Dec 11, item 3).
- **The pairing panel** (S09, S10) and **the request** (X09) are the engine's `pairing` and
  `request`, each a dialog (`panelShown`, `requestShown`): the words, the wait, Paired with its
  room line, or why it ended; Pair, Cancel, and Done or Close. A request coming up says so
  (`requested`), and the app opens the window over it (R20.10, #177's decision 12). Cancel is the
  request's default button.
- **The list of copies** is the cluster's (R20.12): the members but this computer, by their order,
  each its color from a fixed palette by that order (Theme.qml's `computers`, A8.19), its state
  from the peers' snapshot, and Unpair, which asks first (`questionShown`, S12, Cancel the
  default); a copy that refused this computer as having a new key offers Pair (S08). **Unpair this
  computer** is a row after Name and port while the library is paired, and asks first too.
- **The notice** (S11): why this copy is out (unpaired by another, left, or stranded), in the
  list's place, until its × closes it.
- **Refused** (A8.6, #178's walk thru of Dec 11, item 1): a line per key refused, with Explain and
  Dismiss, and Pair again for a new key, which pairs with it again in place. "Explaining · 8 min
  left" takes Explain's place while it lasts.
- **Sending and receiving and the speed limit** (R20.19, S06): Pause sync / Resume, also the
  tray's (R20.8), and Off or a number of MB/s, kept in the shared settings and given to the engine;
  **Sync here** in a folder another sharer syncs (R20.20), in their place.
- **The card's sync icon** (R20.7, L39-sync-card) shows once the library is paired, and only then:
  its tooltip is the folder's state in words (`doing_of`), then what needs a look and the linked
  folders away; its green line runs only while songs move, as long as they have got (`Peak`).
- **Each copy's color** (R20.12) is the one a `colour` entry set, else its order's; a color
  picked is logged as such an entry through the journal, which reaches every copy.
- **The folder's side** is told of each scan of the app's that ended, the song that stopped
  playing, and Retry (A8.17), and Change history is given the cluster's names (X11).
- **A folder given another library id** by pairing (R20.11: an empty folder takes the other's)
  has its index under the new id from then on (A2.9): once the panel and the request are closed,
  the app opens the root again, under that id (`indexMoved`)."""

from __future__ import annotations

import logging
import math
import os
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, tzinfo
from typing import Any, Protocol

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication

from musikata_core import settings
from musikata_core.clock import Clock, SystemClock
from musikata_core.sync import (
    engine,
    firewall,
    journal,
    pairing,
    peers,
    replica,
    session,
    store,
    wire,
)
from musikata_core.sync import log as logs
from musikata_core.sync.listings import Listing
from musikata_core.sync.peers import Presence, Try
from musikata_core.sync.record import Row

from . import models, syncrows

log = logging.getLogger(__name__)

READ_ONLY = "Music root is readonly"  # R20.1, R13.12
MISSING = "The music folder isn't there, so it can't sync"  # R2.10
FIND_PUBLIC = "On a public network, pairing works only by address."  # A8.5
LOOKING = "Looking for computers"
NONE_FOUND = "No other computer found yet"
OFF_LINE = "Sync is off"  # the address line while sync is off: nothing listens
UNPAIR_NOTE = "Unpairing doesn't take the music off that computer."  # R20.12
NAME_TIP = "This computer's name, as your other computers show it"
COLOR_TIP = "Color in Sync's listings"  # S08
EXPLAIN_TIP = "Tell that computer why for the next 10 minutes"  # S06
DISMISS_TIP = "Take this line off; a later try lists it again"
FIND_TIP = "List the computers on this network that sync can reach"
ADD_TIP = "Reach a computer by its address and port, over a VPN or another network"
NO_FIND_OFF = "Turns sync on, then lists the computers on this network that sync can reach"
SAY_PUBLIC = "This network is marked Public, so other computers can't find this one."
FULLY_SYNCED = "Fully synced"  # R20.7
NONE_REACHABLE = "No other computer reachable"  # R20.7
CARD_OFF = "Sync is off"
PAIRED_TIP = "Already one of this library's computers"
ADDED_TIP = "An address added by hand"
LEAVE_LINE = "Take it out of this library's sync on every copy. The music stays here."  # S06
UNPAIR_TIP = "Take this computer out of sync on every copy; it asks first"
LEAVE_TIP = "Take this computer out of sync on every copy; it asks first"
PAIR_TIP = "Pair with this computer again, under its new key"
PICK_TIP = "Pair with this computer"
CLOSE_TIP = "Close"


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


def to_send_text(n: int) -> str:
    """How far behind a copy is (R20.12, S06): what it lacks of this copy's log, "12 changes to
    send" ("" when nothing)."""
    if n <= 0:
        return ""
    return f"{n:,} change to send" if n == 1 else f"{n:,} changes to send"


def copy_line(
    copy: peers.Copy,
    now: datetime,
    color: int,
    zone: tzinfo | None = None,
    *,
    far: bool = False,
    to_send: int = 0,
) -> dict[str, Any]:
    """A copy's line (R20.12, S06, S08): its name, Online or "Last seen Dec 9", how far behind it
    is (`behind`, quiet: "12 changes to send", known while it is connected), what needs a look
    (`detail`, amber with the warning glyph: a new key, a refusal, a newer version, too far behind
    and compared back in (`far`, R20.14), its clock off, a firewall maybe blocking it, the first
    that holds) and a quiet hint after it (`hint`: where to see why it refused), its color's place
    in the palette, and whether it offers Pair (`pair`: it refused this computer, explaining that it
    knows it by another key, S08)."""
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
    elif far:
        detail = FAR_TEXT
    elif copy.clock_off and copy.offset_ms is not None:
        detail = peers.clock_off_text(copy.name, copy.offset_ms)
    elif copy.blocked:
        detail = firewall.copy_blocking_text()
    return {
        "computer": copy.computer,
        "name": copy.name,
        "status": status,
        "behind": "" if far else to_send_text(to_send),
        "detail": detail,
        "hint": hint,
        "warn": detail != "",
        "online": copy.presence is Presence.ONLINE,
        "color": color,
        "key": "",
        "pair": copy.refused == session.NEW_KEY,
    }


def member_line(
    member: engine.Member,
    copy: peers.Copy | None,
    now: datetime,
    zone: tzinfo | None = None,
    *,
    line: replica.Line | None = None,
    color: str = "",
) -> dict[str, Any]:
    """A member of the cluster as the list of copies shows it (R20.12): its line as the peers'
    snapshot has it (`copy_line`; "Not seen yet" before any), named as the records name it, how
    far behind it is and whether it is too far behind, as the folder's side has it (`line`), its
    color (the one set, else its order's, A8.19: `color_place`), and its key, which Pair on the
    line is given (S08)."""
    if copy is None:
        copy = peers.Copy(
            member.computer, member.name, Presence.AWAY, None, None, None,
            False, False, False, False, False, None,
        )  # fmt: skip
    far = line is not None and line.far
    to_send = line.to_send if line is not None and line.connected else 0
    shown = copy_line(replace(copy, name=member.name), now, color_place(color, member.order),
                      zone, far=far, to_send=to_send)  # fmt: skip
    return {**shown, "computer": member.computer, "key": member.key}


def copies_of(
    state: engine.State | None, now: datetime, zone: tzinfo | None = None
) -> tuple[list[dict[str, Any]], int]:
    """The list of copies (R20.12) and this computer's color: the cluster's other members by
    their order while this copy is paired, none while it isn't (the notice takes the list's place,
    S11); without a cluster of its own (an engine given a fixed one), the peers' copies, colored
    after this computer's."""
    snap = state.peers if state is not None else None
    standing = state.cluster if state is not None else None
    if standing is None:
        copies = snap.copies if snap is not None else ()
        return [copy_line(c, now, i + 1, zone) for i, c in enumerate(copies)], 0
    me = next((m for m in standing.members if m.this), None)
    colors = {c.lower(): v for c, v in (state.colors if state is not None else ())}
    mine = color_place(colors.get(me.computer.lower(), ""), me.order) if me is not None else 0
    if not standing.paired:
        return [], mine
    by_id = {c.computer.lower(): c for c in (snap.copies if snap is not None else ())}
    folder = state.folder if state is not None else None
    sides = {x.computer.lower(): x for x in (folder.lines if folder is not None else ())}
    lines = [
        member_line(
            m,
            by_id.get(m.computer.lower()),
            now,
            zone,
            line=sides.get(m.computer.lower()),
            color=colors.get(m.computer.lower(), ""),
        )  # fmt: skip
        for m in standing.members
        if not m.this
    ]
    return lines, mine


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


# ---------- the pairing panel and the request (S09, S10, X09) ----------


REACHING = "Reaching {name}"  # the panel before the words come
EXCHANGING = "Pairing with {name}"  # both pressed Pair: the facts and the records under way

CLOSED_PANEL: dict[str, Any] = {
    "open": False, "calling": True, "title": "", "who": "", "name": "", "address": "",
    "detail": "", "clash": "", "words": "", "wordsLine": "", "status": "", "line": "",
    "lineDetail": "", "pill": "", "pair": False, "cancel": False, "close": "", "serial": 0,
    "from": "",
}  # fmt: skip


def panel_of(shown: engine.Shown | None) -> dict[str, Any]:
    """The pairing panel (`shown.calling`, S09, S10) or the request (X09) as QML shows it, from
    what the engine shows of the pairing: its title, the computer and its address, the request's
    line under its question and its name-clash warning, the words and the line under them while
    they are compared, and a status (`reaching`, `waiting`, `asking`, `paired` or `ended`) with its
    line and what follows; its buttons: Pair while the words are compared, Combine while it asks to
    (S13), Cancel until it is over, then Done once paired or Close once it ended. A pairing over
    with nothing to say is closed (a side
    that never pressed Pair closes without a word, R20.10)."""
    if shown is None or (shown.over and not shown.lines):
        return dict(CLOSED_PANEL)
    name, stage = shown.name, shown.stage
    lines = (*shown.lines, "", "")
    status, line, after = "", "", ""
    if stage == pairing.Stage.COMMITTING.value:
        status, line = "reaching", REACHING.format(name=name)
    elif stage == pairing.Stage.WAITING.value:
        status, line = "waiting", pairing.waiting_text(name)
    elif stage == pairing.Stage.EXCHANGING.value:
        status, line = "waiting", lines[0] or EXCHANGING.format(name=name)
    elif stage == pairing.Stage.ASKING.value:
        status, line, after = "asking", lines[0], lines[1]
    elif stage == pairing.Stage.PAIRED.value:
        status, line, after = "paired", lines[0], lines[1]
    elif stage == pairing.Stage.ENDED.value:
        status, line, after = "ended", lines[0], lines[1]
    comparing = stage in (pairing.Stage.WORDS.value, pairing.Stage.WAITING.value)
    asking = not shown.calling and not shown.over
    return {
        "open": True,
        "calling": shown.calling,
        "title": shown.title,
        "who": f"{name} · {shown.address}" if shown.address and shown.address != name else name,
        "name": name,
        "address": shown.address,
        "detail": pairing.request_text(shown.again) if asking else "",
        "clash": pairing.clash_text(name) if asking and shown.clash else "",
        "words": pairing.words_text(shown.words) if comparing and shown.words else "",
        "wordsLine": (pairing.check_text(name) if shown.calling else pairing.shows_text(name))
        if comparing
        else "",
        "status": status,
        "line": line,
        "lineDetail": after,
        "pill": pairing.PAIRED_PILL if status == "paired" else "",
        "pair": stage == pairing.Stage.WORDS.value,
        "combine": status == "asking",
        "cancel": not shown.over,
        "close": "Done" if status == "paired" else "Close" if status == "ended" else "",
        "serial": shown.serial,  # what its buttons name: a press for another is let go
        # the request's address, on its own line under its question (X09)
        "from": pairing.request_from(shown.address) if not shown.calling and shown.address else "",
    }


# ---------- Unpair's questions (S12) and the notice (S11) ----------


def asked(question: str) -> tuple[str, str]:
    """A question as its dialog shows it: its title, up to its question mark, and what follows
    ("Unpair Laptop?", "It takes Laptop out of sync on every copy. The music stays on Laptop.")."""
    title, mark, rest = question.partition("? ")
    return (title + mark.strip(), rest) if mark else (question, "")


def unpair_asked(standing: engine.Standing | None, computer: str) -> dict[str, Any] | None:
    """The question Unpair on a copy's line asks first (R20.12, S12), or None for a computer the
    cluster doesn't hold."""
    member = next(
        (m for m in (standing.members if standing is not None else ()) if m.computer == computer),
        None,
    )
    if member is None or member.this:
        return None
    title, detail = asked(engine.unpair_question(member.name))
    return {"open": True, "title": title, "detail": detail, "computer": member.computer}


def leave_asked(standing: engine.Standing | None) -> dict[str, Any] | None:
    """The question Unpair this computer asks first, naming the others by their order (R20.12,
    S12); None while this copy isn't paired."""
    if standing is None or not standing.paired:
        return None
    others = [m.name for m in standing.members if not m.this]
    title, detail = asked(engine.leave_question(others))
    return {"open": True, "title": title, "detail": detail, "computer": ""}


CLOSED_QUESTION: dict[str, Any] = {"open": False, "title": "", "detail": "", "computer": ""}


def notice_of(state: engine.State | None) -> dict[str, Any]:
    """Why this copy is out (R20.12, S11), in the list's place until its × closes it: its line,
    as a heading (S11 draws it without the sentence's full stop), and what follows."""
    n = state.notice if state is not None else None
    if n is None or n.closed:
        return {"shown": False, "line": "", "detail": ""}
    return {"shown": True, "line": n.line.rstrip("."), "detail": n.detail}


def found_rows(state: engine.State | None) -> list[dict[str, Any]]:
    """Find computers' rows (R20.10, A8.8, S06): each answer by name and address, each ready to
    pick (its key, what the pick pairs with), "Paired" or "Added" a pill at its right."""
    if state is None or not state.finding:
        return []
    return [
        {
            "name": f.name,
            "address": f.address,
            "text": f"{f.name} · {f.address}",
            "paired": f.paired,
            "pill": f.pill,
            "pillTip": PAIRED_TIP if f.pill == pairing.PAIRED_PILL else ADDED_TIP if f.pill else "",
            "key": f.key,
        }
        for f in state.found
    ]


# ---------- the page and the card ----------


@dataclass(frozen=True)
class Peak:
    """The most files seen left to receive, and the most changes seen left to send, since songs
    began moving: the "of 8,310" of the card's tooltip and the progress line's whole (R20.7,
    R20.18), as the engine says only what is left. Each starts again once its count is 0."""

    files: int = 0
    sends: int = 0


NO_PEAK = Peak()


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
    peak: Peak = NO_PEAK  # the most seen left to receive and to send since songs began moving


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
    found = found_rows(state)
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
    copies, color = copies_of(state, now, zone)
    paired = state is not None and state.cluster is not None and state.cluster.paired
    card = card_of(state, paired, on, shown.blocked, shown.peak)
    members = state.cluster.members if state is not None and state.cluster is not None else ()
    me = next((m for m in members if m.this), None) if paired else None
    notice = notice_of(state)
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
        "color": color,
        "computer": me.computer if me is not None else "",
        "paired": paired,
        "leave": paired and can,
        "leaveLine": LEAVE_LINE if paired and can else "",
        "notice": notice,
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
        "unpairNote": UNPAIR_NOTE if copies and not notice["shown"] else "",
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
        "palette": [n.title() for n in COLORS],  # the picker's colors, each named (S06)
        "sending": sending_row(state, c, paired and can, card),
        "limit": limit_row(
            c, typed, paired and can and not (state is not None and state.claimed_by)
        ),
        "shared": shared_row(state if paired and can else None),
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


# ---------- syncing, on the card and the page (#179's S10: R20.7, R20.12, R20.19, R20.20)

# the palette of computers' colors, by name as a `colour` entry carries it (A8.19), in
# Theme.qml's `computers` order: the first six each member's default in turn, by its order
COLORS = ("teal", "blue", "amber", "purple", "pink", "lime", "silver", "tan")
FAR_TEXT = "Too far behind: comparing it with this copy"  # R20.14, S06
PAUSED = "Paused"  # R20.19
PAUSED_LINE = "Resume carries on where it stopped."  # S06, after "Paused."
PAUSE_TIP = "Stop sending and receiving until Resume, across restarts"
RESUME_TIP = "Carry on sending and receiving where it stopped"
LIMIT_TIP = "Off, or how many MB/s this computer sends and receives, together"
LIMIT_UNITS = ("Off", "MB/s")  # the speed limit's menu (S06)
LIMIT_DEFAULT = 5.0  # MB/s, when MB/s is chosen with no number typed before
SHARED_TIP = "Sync this folder from this computer now; {name} stops before its next batch"
SHARED_LINE = "This computer sends and receives nothing itself."  # R20.20, S06's inset
# R20.20: the sharer whose claim it is can't be reached, so it can't be asked whether it syncs the
# folder still: the row's words, the card's, and the message, once
AWAY_LEAD = "{name} can't be reached."
AWAY_LINE = "It was syncing this folder. If it no longer does, sync here."
AWAY_CARD = "{name}, which syncs this folder, can't be reached"
AWAY_SAID = "{name} was syncing this folder and can't be reached. To sync it here: Settings › Sync"
TOOK_SAID = "{name} no longer syncs this folder: this computer does now"
FILLING = "Receiving the library's song list"  # a fill before its first file (R20.18)
BACK_IN = "Comparing this library with the other computers"  # compared back in (R20.14)
RAISED = "Stopped: changes couldn't be applied. They're tried again at the next scan."
UNKNOWN = "another computer"


def color_place(color: str, order: int) -> int:
    """A computer's color's place in the palette (R20.12, A8.19): the one set by its `colour`
    entry (`COLORS`' name), else its order's default, the first six in turn; a name this version
    doesn't know (a later version's color) is read as the default."""
    if color in COLORS:
        return COLORS.index(color)
    return order % 6


def names_of(state: engine.State | None) -> dict[str, str]:
    """The computers' display names by id, in lower case: the cluster's members, then the copies
    heard of (A8.9)."""
    out: dict[str, str] = {}
    if state is None:
        return out
    for c in state.peers.copies:
        out[c.computer.lower()] = c.name
    for m in state.cluster.members if state.cluster is not None else ():
        out[m.computer.lower()] = m.name
    return out


def look_count(folder: replica.Shown | None) -> int:
    """What needs a look in Sync's listings (R20.7, R20.23): the listings waiting for a choice,
    the many-deletes holds and the names some copy can't make, each once, the changes listed as
    Couldn't apply, and the songs only this copy holds once compared back in (R20.14: "Only on
    this computer", a row each)."""
    return len(syncrows.listed(folder))


def who_of(state: engine.State | None) -> dict[str, syncrows.Who]:
    """The computers by id, in lower case, as the Sync group's pills show them (R20.23): each
    member's name, its color (the one set, else its order's) and its place in the cluster; those
    heard of that are no member by their name."""
    out = {i: syncrows.Who(name, 0, len(names)) for names in (names_of(state),)
           for i, name in names.items()}  # fmt: skip
    if state is None or state.cluster is None:
        return out
    colors = {c.lower(): v for c, v in state.colors}
    for m in state.cluster.members:
        i = m.computer.lower()
        out[i] = syncrows.Who(m.name, color_place(colors.get(i, ""), m.order), m.order, m.this)
    return out


def sends_of(folder: replica.Shown | None) -> int:
    """The changes this copy's connected copies still lack of its log (R20.12)."""
    if folder is None:
        return 0
    return sum(x.to_send for x in folder.lines if x.connected)


def peak_after(peak: Peak, folder: replica.Shown | None) -> Peak:
    """`peak` after the folder's side changed (`Peak`)."""
    files = folder.files_left if folder is not None else 0
    sends = sends_of(folder)
    return Peak(max(peak.files, files) if files else 0, max(peak.sends, sends) if sends else 0)


def _names(ids: Iterable[str], names: Mapping[str, str]) -> str:
    """Computers named in a sentence: "Laptop", "Laptop and Desktop", "A, B and C"."""
    found = [names.get(i.lower(), UNKNOWN) for i in ids]
    found = list(dict.fromkeys(found))
    if len(found) < 2:
        return found[0] if found else UNKNOWN
    return f"{', '.join(found[:-1])} and {found[-1]}"


def receiving_text(folder: replica.Shown, names: Mapping[str, str], peak: Peak) -> str:
    """ "Receiving from Desktop: 1,204 of 8,310 songs · 41 GB to go" (R20.7): the files come, of
    the most seen left since they began (`Peak`), and their bytes left."""
    whole = max(peak.files, folder.files_left)
    done = whole - folder.files_left
    who = _names(folder.receiving, names) if folder.receiving else UNKNOWN
    noun = "song" if whole == 1 else "songs"
    return (f"Receiving from {who}: {done:,} of {whole:,} {noun} · "
            f"{models.size_text(folder.bytes_left)} to go")  # fmt: skip


def sending_text(folder: replica.Shown, names: Mapping[str, str]) -> str:
    """ "Sending to Laptop: 12 changes" (R20.7): the copies connected that lack this copy's
    changes, and how many; while a copy's own count isn't heard yet, "Catching up with Laptop"."""
    lacking = [x for x in folder.lines if x.connected and x.to_send]
    if lacking:
        n = sum(x.to_send for x in lacking)
        noun = "change" if n == 1 else "changes"
        return f"Sending to {_names([x.computer for x in lacking], names)}: {n:,} {noun}"
    busy = [x.computer for x in folder.lines if x.connected and (x.syncing or x.sending)]
    return f"Catching up with {_names(busy, names)}"


def doing_of(state: engine.State, names: Mapping[str, str], peak: Peak) -> tuple[str, str, bool]:
    """The folder's state in words (R20.7, L39-sync-card), its tone (faint while it rests or
    another syncs; warn for what needs this computer: room, a newer version) and whether songs
    move (the progress line), from the engine's `doing` (`replica.folder_state`)."""
    folder, doing = state.folder, state.doing
    if folder is None or not doing:
        return "", "", False
    if doing == replica.CLAIMED:
        name = names.get(state.claimed_by.lower(), UNKNOWN)
        if state.claim_away:
            return AWAY_CARD.format(name=name), "warn", False
        return f"Synced by {name}", "faint", False
    if doing == replica.PAUSED:
        return PAUSED, "faint", False
    if doing == replica.ROOM:
        more = models.size_text(folder.room_short)
        return f"Stopped: disk nearly full. {more} more needed.", "warn", False
    if doing == replica.NEWER:
        return peers.newer_format_text(_names(folder.newer, names)), "warn", False
    if folder.stopped == replica.RAISED:  # the latest batch's run raised (A8.13)
        return RAISED, "warn", False
    if doing in (replica.FILLING, replica.BACK_IN, replica.RECEIVING):
        if folder.files_left:
            return receiving_text(folder, names, peak), "", True
        return (FILLING, "", True) if doing == replica.FILLING else (BACK_IN, "", False)
    if doing == replica.SENDING:
        return sending_text(folder, names), "", True
    if doing == replica.ALONE:
        return NONE_REACHABLE, "faint", False
    return FULLY_SYNCED, "", False


def progress_of(state: engine.State | None, peak: Peak) -> float:
    """How far the songs moving have got, 0 to 1, for the progress line's length (R20.7, R20.18):
    the files received of the most seen left, else the changes sent of the most seen left."""
    folder = state.folder if state is not None else None
    if folder is None:
        return 0.0
    if folder.files_left:
        whole = max(peak.files, folder.files_left)
        return (whole - folder.files_left) / whole
    sends = sends_of(folder)
    if sends:
        whole = max(peak.sends, sends)
        return (whole - sends) / whole
    return 0.0


def away_text(away: Sequence[str]) -> str:
    """The linked folders whose drive is away (R20.16), their changes waiting: "1 linked folder
    away"."""
    n = len(away)
    if not n:
        return ""
    return "1 linked folder away" if n == 1 else f"{n:,} linked folders away"


def card_of(
    state: engine.State | None, paired: bool, on: bool, blocked: str, peak: Peak = NO_PEAK
) -> dict[str, Any]:
    """The card's sync icon (R20.7, L39-sync-card): shown once the library is paired, and never on
    a root that can't be written (R20.1); its tooltip the state (the folder's, `doing_of`, once it
    syncs, the latest batch's run that raised among them; "Sync is off"; "Desktop has a newer
    version. Update here to keep syncing."; "No other computer reachable"; "Fully synced"), then
    what needs a look ("· 3 to look at") and the linked folders away; its tone (faint while it
    rests, amber for what needs this computer), and the green line, which runs only while songs
    are sent or received, as long as they have got (`progress`)."""
    if not paired or blocked:
        return {"shown": False, "tip": "", "tone": "", "moving": False, "progress": 0.0}
    snap = state.peers if state is not None else None
    moving, progress = False, 0.0
    if not on or snap is None or not snap.on or state is None:
        tip, tone = CARD_OFF, "faint"
    else:
        tip, tone, moving = doing_of(state, names_of(state), peak)
        if moving:
            progress = progress_of(state, peak)
        if not tip:
            newer = next((c for c in snap.copies if c.newer_format), None)
            if newer is not None:
                tip, tone = peers.newer_format_text(newer.name), "warn"
            elif not snap.any_online:
                tip, tone = NONE_REACHABLE, "faint"
            else:
                tip, tone = FULLY_SYNCED, ""
    folder = state.folder if state is not None else None
    more = [f"{n:,} to look at" for n in (look_count(folder),) if n]
    more += [t for t in (away_text(folder.away if folder is not None else ()),) if t]
    return {"shown": True, "tip": " · ".join([tip, *more]), "tone": tone, "moving": moving,
            "progress": progress}  # fmt: skip


def limit_of_text(text: object) -> float | str:
    """The speed limit typed (R20.19): a number of MB/s above 0, at most 100,000 ("5", "2.5",
    "2,5"), or why it can't be one."""
    words = str(text).strip().replace(",", ".")
    try:
        n = float(words)
    except ValueError:
        n = math.nan
    if not math.isfinite(n) or not 0 < n <= settings.MOST_LIMIT:
        return "A number of MB/s above 0, such as 5"
    return n


def limit_text(limit: float | None) -> str:
    """A limit as its field shows it: "5", "2.5"; "" for Off."""
    if limit is None:
        return ""
    return f"{limit:g}"


def sending_row(
    state: engine.State | None, config: settings.Sync, paired: bool, card: Mapping[str, Any]
) -> dict[str, Any]:
    """Sending and receiving (R20.19, S06), while the library is paired and this computer syncs
    the folder (another sharer's claim: the shared folder's row instead, R20.20): paused, "Paused."
    in amber and "Resume carries on where it stopped." with Resume; else what the card says, with
    Pause sync; the linked folders away, each named (R20.16)."""
    folder = state.folder if state is not None else None
    away = [f"{p} is away: its changes wait until its drive is back." for p in
            (folder.away if folder is not None else ())]  # fmt: skip
    if config.paused:
        lead, line, button, tip = f"{PAUSED}.", PAUSED_LINE, "Resume", RESUME_TIP
    else:
        words = str(card.get("tip", "")) if card.get("shown") else ""
        lead, line, button, tip = "", words.split(" · ")[0], "Pause sync", PAUSE_TIP
    shown = paired and not (state is not None and state.claimed_by)
    return {"shown": shown, "paused": config.paused, "lead": lead, "line": line,
            "button": button, "tip": tip, "away": away}  # fmt: skip


def limit_row(config: settings.Sync, typed: Mapping[str, str], paired: bool) -> dict[str, Any]:
    """The speed limit (R20.19, S06): Off or MB/s in its menu, and the number in a field beside
    it, what was typed shown with why it can't be one; shown with Sending and receiving."""
    unit = LIMIT_UNITS[0] if config.limit is None else LIMIT_UNITS[1]
    return {"shown": paired, "units": list(LIMIT_UNITS), "unit": unit, "off": config.limit is None,
            "text": typed.get("limit", limit_text(config.limit)),
            "error": typed.get("limitError", ""), "tip": LIMIT_TIP}  # fmt: skip


def shared_row(state: engine.State | None) -> dict[str, Any]:
    """A shared folder another sharer syncs (R20.20, S06's inset): "Synced by Studio-PC." and
    what that means, with Sync here, which takes the claim at once; or that the other can't be
    reached, and what to do about it."""
    claimed = state.claimed_by if state is not None else ""
    if not claimed or state is None:
        return {"shown": False, "lead": "", "line": "", "tip": ""}
    name = names_of(state).get(claimed.lower(), UNKNOWN)
    lead, line = f"Synced by {name}.", SHARED_LINE
    if state.claim_away:
        lead, line = AWAY_LEAD.format(name=name), AWAY_LINE
    return {"shown": True, "lead": lead, "line": line,
            "tip": SHARED_TIP.format(name=name)}  # fmt: skip


def claim_said(before: engine.State | None, state: engine.State, told: str) -> tuple[str, str]:
    """What is said of a shared folder's claim as `state` follows `before` (R20.20), "" for nothing,
    and the sharer now told of as away (`told`, the one before): that it can't be reached, once
    while its claim stands, however often its connection comes and goes; and that this computer
    took the claim over, as the other said it syncs the folder no longer."""
    names = names_of(state)
    took = state.took_from
    if took and (before is None or before.took_from != took):
        return TOOK_SAID.format(name=names.get(took.lower(), UNKNOWN)), ""
    if not state.claimed_by:
        return "", ""
    if state.claim_away and told != state.claimed_by:
        name = names.get(state.claimed_by.lower(), UNKNOWN)
        return AWAY_SAID.format(name=name), state.claimed_by
    return "", told if told == state.claimed_by else ""


def stopped_playing(before: str, now: str) -> str:
    """The song that stopped playing when the one playing became `now` ("" for none): `before`,
    when it was one and isn't the same (A8.17: its changes set aside tried again)."""
    return before if before and before != now else ""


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

    def pair(self, key: str, again: bool = False) -> None: ...

    def answer(self, choice: str, serial: int | None = None) -> None: ...

    def unpair(self, computer: str) -> None: ...

    def unpair_self(self) -> None: ...

    def close_notice(self) -> None: ...

    def scan(self) -> None: ...

    def retry(self, paths: Iterable[str] = ()) -> None: ...

    def settle_left(self, listing: str) -> None: ...

    def took(self, taken: Mapping[str, bool]) -> None: ...

    def holds(self, songs: Iterable[tuple[str, str | None]]) -> list[Row]: ...

    def renames(self, paths: Iterable[str]) -> tuple[dict[str, str], dict[str, str]]: ...

    def stopped_playing(self, path: str) -> None: ...

    def set_paused(self, paused: bool) -> None: ...

    def set_limit(self, mb_per_s: float | None) -> None: ...

    def sync_from_here(self) -> None: ...


# makes the engine: its config, then where its States and "reached" go (on the sync thread)
MakeEngine = Callable[
    [engine.Config, Callable[[engine.State], None], Callable[[], None]], EngineLike
]


def _closed(*_: object) -> EngineLike:
    raise RuntimeError("sync is closed: no engine is made")


class Sync(QObject):
    """The Sync page's, the pairing dialogs' and the card's bridge (A8.19). `config` is the shared
    settings' `sync` group as read, `name` this computer's display name, `make` makes the engine
    (the first time sync is on with this root open, or at once when the folder holds a cluster,
    `held`), `keep` keeps a change of the `sync` group's fields and `keep_name` the display name
    (each on the thread that keeps the shared settings, given by `app`), `blocked` why this root
    can't sync ("" when it can: R20.1), and `index` the key its index was opened under (A2.9),
    which a pairing that gives the folder another library id changes (`indexMoved`)."""

    changed = Signal()
    requested = Signal()  # a request came up (X09): the app opens the window over it
    membersChanged = Signal(object)  # noqa: N815  # the cluster's names by id, as they change
    said = Signal(str)  # a short message for the window (R6.7): of a shared folder's claim
    indexMoved = Signal()  # noqa: N815  # the folder took another library id: opened again
    grouped = Signal(object, object, bool)  # the Sync group's listings, as `group` has them
    dismissing = Signal(object)  # other copies' dismissals not taken here yet (R20.24), by key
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
        held: bool = False,
        index: str = "",
        parent: QObject | None = None,
        journal_: journal.Journal | None = None,
    ) -> None:
        super().__init__(parent)
        self._shown = Shown(config, name, blocked, platform)
        self._make, self._keep, self._keep_name = make, keep, keep_name
        self._clock = clock if clock is not None else SystemClock()
        self._held, self._index = held, index
        # the logging edge every save logs through (sync.journal, A8.10), which the engine attaches
        # to this folder's log while the library is paired (#179's engine slice)
        self.journal = journal_
        self._engine: EngineLike | None = None
        self._state: engine.State | None = None
        self._question: dict[str, Any] | None = None  # Unpair's, while it asks (S12)
        self._moved = False  # the index moved under another id, said once
        self._dismissing: dict[str, bool] = {}
        self._told = ""  # the sharer said to be away (`claim_said`)
        self._last_limit = config.limit or LIMIT_DEFAULT  # MB/s, for MB/s chosen again
        self._playing = ""  # the song playing, by its full path ("" for none)
        self._pinned = False  # the card's tooltip shown without the pointer (a tour's L39)
        self._closed = False
        self.changed.connect(self._regroup)
        self._arrived.connect(self._take, Qt.ConnectionType.QueuedConnection)
        self._reached.connect(self._was_reached, Qt.ConnectionType.QueuedConnection)
        if self._makes():
            self._start()

    # ---------- the engine

    def _runs(self) -> bool:
        return self._shown.config.on and not self._shown.blocked

    def _makes(self) -> bool:
        """Whether the engine is made now: sync on, or a cluster held (its copies, the card and
        the notice shown while sync is off), on a root that can be written."""
        return (self._shown.config.on or self._held) and not self._shown.blocked

    def _start(self) -> None:
        """The engine made and started, once (sync on or a cluster held, this root writable)."""
        if self._engine is not None or self._closed:
            return
        c, name = self._shown.config, self._shown.name
        made = self._make(
            engine.Config(c.on, c.port, name, c.addresses, c.never_reached, c.paused, c.limit),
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
        before = self._state
        self._state = state
        names = names_of(state)
        if names != names_of(before):
            self.membersChanged.emit(names)
        words, self._told = claim_said(before, state, self._told)
        if words:
            self.said.emit(words)
        peak = peak_after(self._shown.peak, state.folder)
        if peak != self._shown.peak:
            self._shown = replace(self._shown, peak=peak)
        if state.request is not None and (before is None or before.request is None):
            self.requested.emit()
        if self._question is not None and not (state.cluster and state.cluster.paired):
            self._question = None  # out meanwhile: nothing left to unpair
        self.changed.emit()
        moved = bool(state.index and self._index and state.index != self._index)
        if moved and not self._moved and state.pairing is None and state.request is None:
            self._moved = True
            log.info("the folder's index moved to %s: the root is opened again", state.index)
            self.indexMoved.emit()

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
        elif self._makes():
            self._start()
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
        self._make = _closed  # what it made the engine with let go of (A1.3: nothing kept past)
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
            if not (self._state is not None and self._state.finding):
                self.find()  # asked its name and listed with Find's (R20.10, #177 item 13)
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

    # ---------- pairing, unpairing and the notice

    @Slot(str)
    def pick(self, key: str) -> None:
        """A row of Find computers picked (R20.10): the pairing panel opens on it."""
        if self._engine is not None and key and not self._shown.blocked:
            self._engine.pair(key)

    @Slot(str)
    def pairAgain(self, key: str) -> None:  # noqa: N802
        """Pair again on a refused line (R20.12), or Pair on the line of a copy that refused this
        computer as having a new key (S08): that computer paired with again, by its key."""
        if self._engine is not None and key and not self._shown.blocked:
            self._engine.pair(key, True)

    @Slot(int)
    def pair(self, serial: int) -> None:
        """Pair pressed on the panel or the request showing the pairing `serial`
        (`panelShown.serial`): the words compared (R20.10)."""
        if self._engine is not None:
            self._engine.answer(engine.PAIR, serial)

    @Slot(int)
    def combine(self, serial: int) -> None:
        """Combine pressed on the panel of `serial` (R20.22, S13): the two libraries made one."""
        if self._engine is not None:
            self._engine.answer(engine.COMBINE, serial)

    @Slot(int)
    def cancel(self, serial: int) -> None:
        """Cancel on the panel or the request showing the pairing `serial` (R20.10), or Done or
        Close once it is over: the pairing canceled if it isn't over (a request's caller ignored
        for 30 minutes), and closed."""
        if self._engine is not None:
            self._engine.answer(engine.CLOSE, serial)

    @Slot(str)
    def askUnpair(self, computer: str) -> None:  # noqa: N802
        """Unpair on a copy's line: it asks first (R20.12, S12)."""
        self._question = unpair_asked(self._standing(), computer)
        self.changed.emit()

    @Slot()
    def askLeave(self) -> None:  # noqa: N802
        """Unpair this computer: it asks first (R20.12, S12)."""
        self._question = leave_asked(self._standing())
        self.changed.emit()

    @Slot(bool)
    def answerUnpair(self, yes: bool) -> None:  # noqa: N802
        """Unpair's question answered: Unpair (`yes`), or Cancel, its default."""
        question, self._question = self._question, None
        if yes and question is not None and self._engine is not None:
            if question["computer"]:
                self._engine.unpair(question["computer"])
            else:
                self._engine.unpair_self()
        self.changed.emit()

    @Slot()
    def closeNotice(self) -> None:  # noqa: N802
        """The notice's × (R20.12): closed, across restarts."""
        if self._engine is not None:
            self._engine.close_notice()

    # ---------- syncing: pause, the speed limit, the claim, the colors, the folder's calls

    @Slot(bool)
    def setPaused(self, paused: bool) -> None:  # noqa: N802
        """Pause sync / Resume (R20.19), on the page and the tray's menu (R20.8): kept, so a pause
        lasts across restarts, and given to the engine."""
        if paused == self._shown.config.paused:
            return
        self._set_config(paused=paused)
        if self._engine is not None:
            self._engine.set_paused(paused)
        self.changed.emit()

    @Slot(str)
    def setLimitUnit(self, unit: str) -> None:  # noqa: N802
        """The speed limit's menu (R20.19): Off, or MB/s at the number last typed (5 at first)."""
        if unit == LIMIT_UNITS[0]:
            self._typed(limit="", limitError="")
            self._limit(None)
        elif unit == LIMIT_UNITS[1] and self._shown.config.limit is None:
            typed = limit_of_text((self._shown.typed or {}).get("limit", ""))
            self._typed(limit="", limitError="")
            self._limit(typed if isinstance(typed, float) else self._last_limit)
        self.changed.emit()

    @Slot(str)
    def setLimit(self, text: str) -> None:  # noqa: N802
        """The speed limit's number, as typed (R20.19): MB/s, the menu set to MB/s; or why it
        can't be one, said under it."""
        limit = limit_of_text(text)
        if isinstance(limit, str):
            self._typed(limit=text, limitError=limit)
        else:
            self._typed(limit="", limitError="")
            self._limit(limit)
        self.changed.emit()

    def _limit(self, limit: float | None) -> None:
        if limit is not None:
            self._last_limit = limit
        if limit != self._shown.config.limit:
            self._set_config(limit=limit)
            if self._engine is not None:
                self._engine.set_limit(limit)

    @Slot()
    def syncFromHere(self) -> None:  # noqa: N802
        """Sync here (R20.20, A8.18): the shared folder's claim taken at once."""
        if self._engine is not None and not self._shown.blocked:
            self._engine.sync_from_here()

    @Slot(str, int)
    def setColor(self, computer: str, place: int) -> None:  # noqa: N802
        """A color picked in a swatch's picker (R20.12): a `colour` entry of the log naming the
        computer (A8.19), which reaches every copy; nothing while the library isn't paired, or
        for a place that isn't the palette's."""
        if not 0 <= place < len(COLORS) or not computer or self.journal is None:
            return
        standing = self._standing()
        if standing is None or not standing.paired:
            return
        wrote = journal.Wrote(logs.COLOR, {"computer": computer.lower(), "colour": COLORS[place]})
        done = self.journal.log([wrote])
        if done.stopped:
            log.warning("the color of %s wasn't logged: %s", computer, done.stopped)

    def scanned(self) -> None:
        """The app's scan of the folder ended (A8.19): sync scans it too."""
        if self._engine is not None:
            self._engine.scan()

    def playing(self, path: str) -> None:
        """The song playing now ("" for none): the one that stopped, its changes set aside tried
        again (A8.17, `stopped_playing`)."""
        stopped = stopped_playing(self._playing, path)
        self._playing = path
        if stopped and self._engine is not None:
            self._engine.stopped_playing(stopped)

    def retry(self, paths: Iterable[str] = ()) -> None:
        """Retry (R20.23): the changes set aside at `paths` (none: all) tried
        again."""
        if self._engine is not None:
            self._engine.retry(paths)

    def holds(self, songs: Iterable[tuple[str, str | None]]) -> list[Row]:
        """Those of `songs` this copy holds (`engine.Engine.holds`); off the window's thread."""
        return self._engine.holds(songs) if self._engine is not None else []

    def renames(self, paths: Iterable[str]) -> tuple[dict[str, str], dict[str, str]]:
        """Rename everywhere's names for `paths` (`engine.Engine.renames`)."""
        return self._engine.renames(paths) if self._engine is not None else ({}, {})

    def runs_paired(self) -> bool:
        """Whether sync runs in a paired library: the tray's Pause sync / Resume shows (R20.8)."""
        standing = self._standing()
        return self._runs() and standing is not None and standing.paired

    def _regroup(self) -> None:
        self.grouped.emit(*self.group())
        folder = self._state.folder if self._state is not None else None
        waiting = dict(folder.dismissals) if folder is not None else {}
        if waiting != self._dismissing:
            self._dismissing = waiting
            self.dismissing.emit(waiting)

    def took(self, taken: Mapping[str, bool]) -> None:
        """Needs attention has taken these dismissals (`engine.Engine.took`)."""
        if self._engine is not None:
            self._engine.took(taken)

    def group(self) -> tuple[list[Listing], dict[str, syncrows.Who], bool]:
        """What the Sync group in Needs attention shows (R20.23): the listings, the computers and
        whether the library is paired (`attention.AttentionModel.set_sync`)."""
        state, standing = self._state, self._standing()
        who = who_of(state)
        this = next((i for i, w in who.items() if w.this), "")
        found = syncrows.listed(state.folder if state is not None else None, this)
        if state is not None and state.left:
            found = list(state.left)
        return found, who, standing is not None and standing.paired

    def left(self) -> bool:
        """Whether this computer left sync with problems still to settle (R20.12): a choice then
        changes this folder alone, and is taken off the list by `settle_left`."""
        return self._state is not None and bool(self._state.left)

    def settle_left(self, listing: str) -> None:
        if self._engine is not None:
            self._engine.settle_left(listing)

    def member_names(self) -> dict[str, str]:
        """The cluster's computers' display names by id (Change history names them, A8.19)."""
        return names_of(self._state)

    def _standing(self) -> engine.Standing | None:
        return self._state.cluster if self._state is not None else None

    def go(
        self,
        state: engine.State | None,
        name: str = "",
        question: str = "",
        *,
        paused: bool = False,
        limit: float | None = None,
        peak: Peak = NO_PEAK,
        tip: bool = False,
    ) -> None:
        """A tour's step (A1.6): the page, the dialogs and the card drawn from `state`, a State
        the tour made as a mockup draws it (None: as before sync ran), for this computer named
        `name`, on a root that can be written (the tour's demo library is mounted read-only), and
        Unpair's question open on the copy `question` names ("this": Unpair this computer's),
        paused or not, at the speed limit `limit`, the songs moving of `peak`, the card's
        tooltip shown (`tip`, L39's, as the pointer on the icon shows it); nothing runs or is
        kept, and no engine is made."""
        on = state is not None and state.peers.on
        config = replace(self._shown.config, on=on, never_reached=False, paused=paused,
                         limit=limit)  # fmt: skip
        self._pinned = tip
        self._shown = replace(
            self._shown,
            config=config,
            name=name or self._shown.name,
            blocked="",
            adding=False,
            peak=peak,
            typed=None,
        )
        self._state = state
        self._question = None
        if question == "this":
            self._question = leave_asked(self._standing())
        elif question:
            self._question = unpair_asked(self._standing(), question)
        self.changed.emit()

    # ---------- what QML reads

    def page(self) -> dict[str, Any]:
        return page_of(self._state, self._shown, self._clock.now())

    def card(self) -> dict[str, Any]:
        standing = self._standing()
        paired = standing is not None and standing.paired
        card = card_of(self._state, paired, self._runs(), self._shown.blocked, self._shown.peak)
        return {**card, "pinned": self._pinned and card["shown"]}

    def panel(self) -> dict[str, Any]:
        return panel_of(self._state.pairing if self._state is not None else None)

    def request(self) -> dict[str, Any]:
        return panel_of(self._state.request if self._state is not None else None)

    def question(self) -> dict[str, Any]:
        return dict(self._question) if self._question is not None else dict(CLOSED_QUESTION)

    def _dialog_open(self) -> bool:
        return bool(self.panel()["open"] or self.request()["open"] or self._question is not None)

    def now(self) -> datetime:
        """The time on the bridge's clock, which the page's "Last seen" is told from."""
        return self._clock.now()

    @property
    def state(self) -> engine.State | None:
        return self._state

    @property
    def moved(self) -> bool:
        """Whether the folder took another library id, its index moved (`indexMoved` said)."""
        return self._moved

    @property
    def config(self) -> settings.Sync:
        return self._shown.config

    pageShown = QtProperty(dict, page, notify=changed)  # noqa: N815
    cardShown = QtProperty(dict, card, notify=changed)  # noqa: N815
    panelShown = QtProperty(dict, panel, notify=changed)  # noqa: N815
    requestShown = QtProperty(dict, request, notify=changed)  # noqa: N815
    questionShown = QtProperty(dict, question, notify=changed)  # noqa: N815
    dialogOpen = QtProperty(bool, _dialog_open, notify=changed)  # noqa: N815


def engine_maker(
    folder: str,
    computer: str,
    root: engine.Folder | None = None,
    finder: Callable[[], Any] | None = None,
    **folder_side: Any,
) -> MakeEngine:
    """The real engine's maker: the key in the shared settings folder (`folder`), this computer's
    id, the music folder it pairs and keeps the cluster of (`root`: `engine.RootFolder` over the
    index the app opened, A2.9), mDNS by python-zeroconf (A8.3; `finder` makes another), and what
    the folder's side is given (`folder_side`, A8.19: the app's `journal`, the `trash`, the batch
    writer's `write_tags`, `history_on`, a fill's plan's taker `on_plan`)."""

    def make(
        config: engine.Config,
        on_state: Callable[[engine.State], None],
        on_reached: Callable[[], None],
    ) -> EngineLike:
        from musikata_core.sync.net import ZeroconfFinder

        return engine.Engine(
            folder, computer, config, root=root,
            finder=finder() if finder is not None else ZeroconfFinder(),
            on_state=on_state, on_reached=on_reached, **folder_side,
        )  # fmt: skip

    return make


def holds_cluster(root: str) -> bool:
    """Whether the music folder holds a cluster (`.musikata/sync/cluster.json`): it was paired, so
    the engine is made at once to show its copies, the card's icon and the notice (one stat)."""
    return os.path.isfile(store.cluster_path(root))


def blocked_text(missing: bool, read_only: bool) -> str:
    """Why this root can't sync (R20.1, R2.10), or ""."""
    if missing:
        return MISSING
    return READ_ONLY if read_only else ""
