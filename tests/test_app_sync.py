"""Sync, the app's side (src/musikata/sync.py, SyncPage.qml, the card's icon in Sidebar.qml; A8.19,
R20.1, R20.3 to R20.7, R20.12, R13.12, R2.1.1, S06-settings-sync, S08-sync-refused,
L39-sync-card): the texts of the page and the card as plain functions of the engine's State, for
every state they draw; what may be typed as a name, a port and an address; the bridge over a fake
engine, its States handed from another thread onto the GUI thread; and the page and the card in
the window, in each state the mockups draw and the empty and failing ones.

Why: the engine's every state reaches the user only through these words; a state drawn wrong (a
refusal with no way to explain it, a port in use never said, the readonly root still syncing, a
State touched from the sync thread) is invisible to every test of the engine."""

from __future__ import annotations

import os
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest
import tree
from fakes import FakeClock, FakeEngine, FakeJournal, fill
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from waits import WAIT, WAIT_S

from musikata import app, layout, tour
from musikata import sync as sync_app
from musikata.sync import (
    Shown,
    Sync,
    address_of,
    card_of,
    copy_line,
    host_of,
    name_problem,
    page_of,
    port_of_text,
    refusal_line,
    refusal_text,
    target_text,
    tries_text,
)
from musikata_core import settings
from musikata_core.sync import engine, firewall, pairing, peers, session
from musikata_core.sync.peers import (
    Address,
    Copy,
    Instance,
    Port,
    PortState,
    Presence,
    Refusal,
    Snapshot,
    TargetState,
    Try,
)

NOW = datetime(2026, 12, 11, 16, 50, tzinfo=UTC)
ZONE = timezone(timedelta(hours=-6))  # Chicago in December: 10:50 AM
LAPTOP, DESKTOP, KITCHEN = "laptop00-0000-4000-8000-000000000000", "desktop0-0000", "kitchen0"
LISTENING = Port(PortState.LISTENING, 22718)


def snap(on=True, port=LISTENING, never=False, copies=(), targets=(), refusals=(), public=None):
    return Snapshot(
        on,
        port,
        "This computer: 192.168.1.20:22718",
        never,
        tuple(copies),
        tuple(targets),
        tuple(refusals),
        public,
        on,
    )


def state(snapshot=None, **fields):
    return engine.State(snapshot if snapshot is not None else snap(), port=22718, **fields)


def a_copy(name="Laptop", presence=Presence.AWAY, seen=NOW - timedelta(days=1), **fields):
    values = dict(
        computer=name.lower(),
        name=name,
        presence=presence,
        last_seen=seen,
        retry_in=None,
        offset_ms=None,
        clock_off=False,
        clock_ok=False,
        newer_format=False,
        new_key=False,
        blocked=False,
        refused=None,
    )
    values.update(fields)
    return Copy(**values)


def a_refusal(
    reason,
    computer=None,
    address="192.168.1.41:51234",
    fingerprint="ab" * 32,
    attempts=3,
    at=NOW - timedelta(minutes=8),
    explained_for=None,
):
    key = fingerprint or f"address:{address}"
    return Refusal(key, reason, address, computer, fingerprint, at, attempts, explained_for)


def member(name, order, this=False):
    return engine.Member(name.lower(), name, order, this, f"{order + 1:02x}" * 32)


def standing(paired=True, me="Studio-PC", others=("Desktop", "Laptop", "Media-PC")):
    """The cluster as the engine shows it: this computer founded it, the others introduced after,
    in order."""
    names = (me, *others)
    return engine.Standing(paired, tuple(member(n, i, n == me) for i, n in enumerate(names)))


def shown(**fields):
    values = dict(
        config=settings.Sync(on=True, never_reached=False), name="Studio-PC", platform="linux"
    )
    values.update(fields)
    return Shown(**values)


# ---------- the texts ----------


@pytest.mark.parametrize(
    "address, host",
    [
        ("192.168.1.52:51234", "192.168.1.52"),
        ("[fd12::5]:22718", "fd12::5"),
        ("", ""),
        ("desktop.lan:22718", "desktop.lan"),
        ("fe80::1%eth0", "fe80::1%eth0"),
        ("1.2.3.4", "1.2.3.4"),
    ],
)
def test_a_refusals_host_is_its_address_without_the_port_or_brackets(address, host):
    assert host_of(address) == host


def test_tries_say_how_many_and_the_last_by_the_time_today_or_the_day_else():
    """S06: "3 tries, last 10:42 AM"; a day before, its date; a year before, with its year."""
    assert tries_text(3, NOW - timedelta(minutes=8), NOW, ZONE) == "3 tries, last 10:42 AM"
    assert tries_text(1, NOW - timedelta(days=2), NOW, ZONE) == "1 try, last Dec 9"
    assert tries_text(2, NOW - timedelta(days=400), NOW, ZONE) == "2 tries, last Nov 6, 2025"
    assert tries_text(2, datetime(2026, 12, 11, 5, 5, tzinfo=UTC), NOW, ZONE).endswith("Dec 10")


@pytest.mark.parametrize(
    "seconds, words",
    [(600, "10"), (480, "8"), (479, "8"), (61, "2"), (60, "1"), (0.5, "1"), (0, "1")],
)
def test_explaining_says_the_minutes_left_rounded_up(seconds, words):
    assert sync_app.explaining_text(seconds) == f"Explaining · {words} min left"


NAMES = {LAPTOP: "Laptop", KITCHEN: "Kitchen-PC"}


@pytest.mark.parametrize(
    "reason, computer, address, words",
    [
        (
            session.REMOVED,
            KITCHEN,
            "192.168.1.52:51234",
            "A computer at 192.168.1.52 tried to connect as Kitchen-PC, which was unpaired",
        ),
        (
            session.NEW_KEY,
            LAPTOP,
            "192.168.1.41:51234",
            "A computer at 192.168.1.41 tried to connect as Laptop, with a new key",
        ),
        (
            session.REMOVED,
            "gone",
            "10.0.0.9:1",
            "A computer at 10.0.0.9 that was unpaired tried to connect",
        ),
        (
            session.NEW_KEY,
            "gone",
            "10.0.0.9:1",
            "A computer at 10.0.0.9 tried to connect with a new key",
        ),
        (
            session.NOT_IN_CLUSTER,
            None,
            "10.0.0.9:1",
            "A computer at 10.0.0.9 that isn't paired with this library tried to connect",
        ),
        (
            session.ANOTHER_LIBRARY,
            None,
            "[fd12::5]:1",
            "A computer at fd12::5 tried to connect with another library",
        ),
        (
            session.THIS_COMPUTER,
            None,
            "10.0.0.9:1",
            "A computer at 10.0.0.9 tried to connect with this computer's own key",
        ),
        (
            session.BAD_PROOF,
            None,
            "10.0.0.9:1",
            "A computer at 10.0.0.9 tried to connect, but its key didn't check out",
        ),
        (session.BAD_PROOF, None, "", "A computer tried to connect, but its key didn't check out"),
        (
            "a reason a newer version has",
            None,
            "10.0.0.9:1",
            "A computer at 10.0.0.9 tried to connect, but its key didn't check out",
        ),
    ],
)
def test_each_refusal_reason_is_said_in_words_naming_the_computer_where_known(
    reason, computer, address, words
):
    """A8.6, S06: each reason a key is refused for, by the name the cluster knows its id by."""
    assert refusal_text(a_refusal(reason, computer, address), NAMES) == words


def test_a_refusals_line_offers_explain_for_a_key_pair_again_for_a_new_one_and_its_time_left():
    """#178's walk thru of Dec 11, item 1: Pair again before Explain for a new key only; Explain
    for any key it can tell (a proof that didn't check out named none); Explaining's minutes left
    in its place while it lasts."""
    new = refusal_line(a_refusal(session.NEW_KEY, LAPTOP), NAMES, NOW, ZONE)
    assert new == {
        "key": "ab" * 32,
        "fingerprint": "ab" * 32,
        "text": "A computer at 192.168.1.41 tried to connect as Laptop, with a new key",
        "tries": "3 tries, last 10:42 AM",
        "explaining": "",
        "canExplain": True,
        "pairAgain": True,
    }
    unpaired = refusal_line(
        a_refusal(
            session.REMOVED,
            KITCHEN,
            "192.168.1.52:5",
            attempts=2,
            at=NOW - timedelta(minutes=6),
            explained_for=479.0,
        ),
        NAMES,
        NOW,
        ZONE,
    )
    assert unpaired["explaining"] == "Explaining · 8 min left" and not unpaired["pairAgain"]
    assert unpaired["tries"] == "2 tries, last 10:44 AM"
    bad = refusal_line(a_refusal(session.BAD_PROOF, fingerprint=None), NAMES, NOW, ZONE)
    assert not bad["canExplain"] and bad["key"] == "address:192.168.1.41:51234"
    assert bad["fingerprint"] == ""


@pytest.mark.parametrize(
    "fields, status, detail, hint",
    [
        ({}, "Last seen yesterday", "", ""),
        ({"presence": Presence.ONLINE}, "Online", "", ""),
        ({"seen": None}, "Not seen yet", "", ""),
        ({"seen": NOW - timedelta(days=2)}, "Last seen Dec 9", "", ""),
        ({"new_key": True}, "Last seen yesterday", "Laptop has a new key. Pair it again.", ""),
        (
            {"refused": ""},
            "Last seen yesterday",
            "Laptop refused this computer",
            "Look at Laptop's Sync page to see why",
        ),
        (
            {"refused": session.NEW_KEY},
            "Last seen yesterday",
            "Laptop refused this computer: it knows this computer by another key. Pair it again.",
            "",
        ),
        (
            {"newer_format": True},
            "Last seen yesterday",
            "Laptop has a newer version. Update here to keep syncing.",
            "",
        ),
        (
            {"presence": Presence.ONLINE, "clock_off": True, "offset_ms": 3 * 3600_000},
            "Online",
            "Laptop's clock is 3 hours off",
            "",
        ),
        (
            {"blocked": True},
            "Last seen yesterday",
            "Can't connect: a firewall there may be blocking it",
            "",
        ),
        (
            {"new_key": True, "blocked": True, "newer_format": True},
            "Last seen yesterday",
            "Laptop has a new key. Pair it again.",
            "",
        ),
        (
            {"newer_format": True, "clock_off": True, "offset_ms": 1},
            "Last seen yesterday",
            "Laptop has a newer version. Update here to keep syncing.",
            "",
        ),
    ],
)
def test_a_copys_line_says_its_state_and_the_first_thing_that_needs_a_look(
    fields, status, detail, hint
):
    """R20.12, R20.4, R20.5, R20.13, S06, S08 and its approved hint (#178's walk thru of Dec 11,
    item 1): Online or "Last seen", then the first of a new key, a refusal (the reason when
    explained, else where to look), a newer version, the clock off and a firewall."""
    seen = fields.pop("seen", NOW - timedelta(days=1))
    line = copy_line(a_copy(seen=seen, **fields), NOW, 2, ZONE)
    assert (line["status"], line["detail"], line["hint"]) == (status, detail, hint)
    assert line["warn"] == bool(detail) and line["color"] == 2
    assert line["online"] == (fields.get("presence") is Presence.ONLINE)


@pytest.mark.parametrize(
    "fields, words",
    [
        ({"state": Try.DUE, "failures": 0}, ""),
        ({"state": Try.DUE, "failures": 2}, "Can't be reached; tried again on its own"),
        ({"state": Try.TRYING}, "Connecting"),
        ({"state": Try.REACHED}, "Connected"),
        ({"state": Try.MINE}, "This computer"),
        ({"state": Try.NOT_OURS}, "Not paired with this library"),
        ({"state": Try.DUE, "refused": ""}, "Refused this computer"),
    ],
)
def test_an_address_added_says_how_it_stands(fields, words):
    values = dict(
        target=Address("10.0.0.5", 22718),
        state=Try.DUE,
        computer=None,
        failures=0,
        retry_in=None,
        blocked=False,
        refused=None,
    )
    values.update(fields)
    assert target_text(TargetState(**values)) == words


@pytest.mark.parametrize(
    "text, problem",
    [
        ("Studio-PC", ""),
        ("  Laptop ", ""),
        ("", "Type a name"),
        ("   ", "Type a name"),
        ("\x00\x01", "Type a name"),
        ("x" * 63, ""),
        ("x" * 64, "At most 63"),
    ],
)
def test_a_name_has_something_to_show_and_63_characters_at_most(text, problem):
    found = name_problem(text)
    assert found.startswith(problem) if problem else found == ""


@pytest.mark.parametrize(
    "text, want",
    [
        ("22718", 22718),
        (" 1 ", 1),
        ("65535", 65535),
        ("0", None),
        ("65536", None),
        ("", None),
        ("22 718", None),
        ("-1", None),
        ("2e4", None),
        (22719, 22719),
    ],
)
def test_a_port_typed_is_a_whole_number_from_1_to_65535(text, want):
    got = port_of_text(text)
    assert got == want if want is not None else got == "A port from 1 to 65535, such as 22718"


@pytest.mark.parametrize(
    "text, want",
    [
        ("192.168.1.37", ("192.168.1.37", 22718)),
        (" 192.168.1.37:22719 ", ("192.168.1.37", 22719)),
        ("desktop.lan:1", ("desktop.lan", 1)),
        ("desktop", ("desktop", 22718)),
        ("[fd12::5]:22720", ("fd12::5", 22720)),
        ("[fd12::5]", ("fd12::5", 22718)),
        ("fd12::5", ("fd12::5", 22718)),
        ("fe80::1%eth0", ("fe80::1%eth0", 22718)),
        ("", "A host name"),
        (":22718", "A host name"),
        ("[]:1", "A host name"),
        ("[fd12::5]x", "An address and port"),
        ("desktop:0", "A port from"),
        ("desktop:65536", "A port from"),
        ("desktop:port", "A port from"),
        ("desktop:", "A port from"),
        ("my desktop", "A host name or an address, without spaces"),
        ("desk\x07top", "A host name or an address, without spaces"),
        ("x" * 254, "A host name or an address, without spaces"),
    ],
)
def test_add_by_address_takes_a_host_and_its_port_or_says_why_not(text, want):
    """R20.3, A8.5: a host, a host and port, an IPv6 address bare or in brackets; one that can't
    be an address is refused when added, saying why."""
    got = address_of(text, 22718)
    assert got == want if isinstance(want, tuple) else got.startswith(want)


# ---------- the page ----------


def test_the_page_before_sync_has_run_says_it_is_off_with_the_first_line_and_the_ports():
    """R20.5, R20.6: before sync is first turned on the line about the system's question shows
    under Sync; nothing listens (the address line says it is off); the firewall help names the
    ports until the firewalls are looked for; nothing is listed."""
    page = page_of(None, shown(config=settings.Sync()), NOW, ZONE)
    assert page["on"] is False and page["canSync"] and page["blocked"] == ""
    assert page["firstLine"] == firewall.FIRST_ON
    assert page["address"] == "Sync is off" and page["portProblem"] == ""
    assert page["name"] == "Studio-PC" and page["port"] == "22718" and page["color"] == 0
    assert page["firewallText"] == firewall.help_for("linux", (), 22718).text
    assert page["commands"] == [] and page["blocking"] == "" and page["public"] == ""
    assert page["found"] == [] and page["findStatus"] == "" and page["copies"] == []
    assert page["refusals"] == [] and page["unpairNote"] == "" and page["problems"] == []
    assert page["findEnabled"] and page["findTip"] == sync_app.NO_FIND_OFF
    reached = page_of(None, shown(config=settings.Sync(never_reached=False)), NOW, ZONE)
    assert reached["firstLine"] == ""  # reached once: the system's question was answered


def test_the_page_while_on_shows_the_address_the_firewalls_command_and_never_reached():
    """R20.4, R20.5, S06: the address to type on another computer, ufw's command to copy, and
    while never reached, that a firewall may be blocking both ports."""
    help_ = firewall.help_for("linux", {"ufw"}, 22718)
    page = page_of(state(snap(never=True), firewall=help_), shown(), NOW, ZONE)
    assert page["on"] and page["address"] == "This computer: 192.168.1.20:22718"
    assert page["firstLine"] == "" and page["findTip"] == sync_app.FIND_TIP
    assert page["commands"] == ["sudo ufw allow 22718/tcp && sudo ufw allow 5353/udp"]
    assert page["firewallText"].startswith("ufw is on here.")
    assert page["blocking"] == firewall.blocking_text(22718)
    windows = page_of(state(firewall=firewall.help_for("win32", (), 22718)), shown(), NOW, ZONE)
    assert windows["firewallNote"] == firewall.PUBLIC_NOTE and windows["blocking"] == ""


def test_a_port_in_use_is_said_and_offered_to_change():
    """R20.4: "Port 22718 is in use by another app"; another refusal says what the system said."""
    page = page_of(state(snap(port=Port(PortState.IN_USE, 22718))), shown(), NOW, ZONE)
    assert page["portProblem"] == "Port 22718 is in use by another app"
    refused = page_of(
        state(snap(port=Port(PortState.REFUSED, 80, "Permission denied"))), shown(), NOW, ZONE
    )
    assert refused["portProblem"] == "Port 80 can't be opened: Permission denied"


def test_a_root_that_cant_be_written_says_so_and_find_and_add_wait():
    """R20.1, R13.12: "Music root is readonly", Find computers and Add by address… disabled, and
    sync off whatever the setting says."""
    page = page_of(state(), shown(blocked=sync_app.READ_ONLY), NOW, ZONE)
    assert page["blocked"] == "Music root is readonly"
    assert not page["findEnabled"] and not page["addEnabled"] and not page["canSync"]
    assert page["on"] is False and page["firstLine"] == "" and page["address"] == "Sync is off"
    assert sync_app.blocked_text(False, True) == sync_app.READ_ONLY
    assert sync_app.blocked_text(True, True) == sync_app.MISSING
    assert sync_app.blocked_text(False, False) == ""


def test_find_computers_lists_each_answer_by_name_and_address_and_says_when_none_came():
    """R20.10, A8.5: "Desktop · 192.168.1.37", those of this library's cluster "Paired"; while
    questions are under way and nothing answered, it is looking; none, no other computer found
    yet; a Public network says pairing works only by address there."""
    found = (
        engine.Found("Desktop", "192.168.1.37", key="d1" * 32),
        engine.Found("Media-PC", "fd12::7", paired=True, key="e1" * 32, pill="Paired"),
        engine.Found("Office-PC", "10.8.0.6:22718", key="f1" * 32, pill="Added"),
    )
    page = page_of(state(finding=True, found=found), shown(), NOW, ZONE)
    assert [(f["text"], f["pill"], f["key"]) for f in page["found"]] == [
        ("Desktop · 192.168.1.37", "", "d1" * 32),
        ("Media-PC · fd12::7", "Paired", "e1" * 32),
        ("Office-PC · 10.8.0.6:22718", "Added", "f1" * 32),
    ]
    assert [f["pillTip"] for f in page["found"]] == [
        "",
        "Already one of this library's computers",
        "An address added by hand",
    ]
    assert page["finding"] and page["findStatus"] == "" and page["findPublic"] == ""
    looking = page_of(state(finding=True, asking=2), shown(), NOW, ZONE)
    assert looking["findStatus"] == "Looking for computers"
    none = page_of(state(finding=True), shown(), NOW, ZONE)
    assert none["findStatus"] == "No other computer found yet"
    public = page_of(
        state(
            snap(public=True),
            finding=True,
            network_public=True,
            public_reason="Windows has this network marked Public",
        ),
        shown(platform="win32"),
        NOW,
        ZONE,
    )
    assert public["findPublic"] == "On a public network, pairing works only by address."
    assert public["public"] == (
        "This network is marked Public, so other computers can't find this one. Change it to "
        "Private in Windows' network settings."
    )
    stopped = page_of(state(found=found), shown(), NOW, ZONE)  # not finding: nothing listed
    assert stopped["found"] == [] and not stopped["finding"]


def test_the_public_line_says_why_on_each_system():
    """A8.5, #178's walk thru of Dec 11, item 3: on Linux, the firewalld zone; unknown says
    nothing."""
    linux = page_of(
        state(network_public=True, public_reason="this network is in firewalld's public zone"),
        shown(),
        NOW,
        ZONE,
    )
    assert linux["public"] == (
        "This network is marked Public, so other computers can't find this "
        "one. (This network is in firewalld's public zone.)"
    )
    assert sync_app.public_text("", "darwin") == sync_app.SAY_PUBLIC
    for unknown in (None, False):
        assert page_of(state(network_public=unknown), shown(), NOW, ZONE)["public"] == ""


def test_the_addresses_added_say_how_they_stand_and_those_refused_why():
    """R20.3, A8.5: each address added in the order added, as typed on another computer, with
    how it stands; one that can't be an address lists why."""
    config = settings.Sync(
        on=True, addresses=(("10.0.0.5", 22718), ("fd12::5", 22719), ("bad host", 1))
    )
    targets = [TargetState(Address("10.0.0.5", 22718), Try.REACHED, LAPTOP, 0, None, False, None)]
    page = page_of(
        state(snap(targets=targets), bad_addresses=(("bad host", 1, "not a host"),)),
        shown(config=config),
        NOW,
        ZONE,
    )
    assert [(a["text"], a["status"], a["warn"]) for a in page["addresses"]] == [
        ("10.0.0.5:22718", "Connected", False),
        ("[fd12::5]:22719", "", False),
        ("bad host:1", "not a host", True),
    ]
    off = page_of(state(snap(on=False, targets=targets)), shown(config=config), NOW, ZONE)
    assert off["addresses"][0]["status"] == ""  # sync off: nothing tried


def test_the_copies_are_listed_with_their_colors_and_the_unpairing_note_only_when_any():
    """R20.12, S06: a line per copy, in the order peers gives (by name), each its color after
    this computer's, and the note on unpairing under them; none (until #177 pairs), no list."""
    copies = [
        a_copy("Desktop", seen=NOW - timedelta(days=2)),
        a_copy("Laptop", new_key=True),
        a_copy("Media-PC", Presence.ONLINE, clock_off=True, offset_ms=-3 * 3600_000),
    ]
    page = page_of(state(snap(copies=copies)), shown(), NOW, ZONE)
    assert [(c["name"], c["status"], c["detail"], c["color"]) for c in page["copies"]] == [
        ("Desktop", "Last seen Dec 9", "", 1),
        ("Laptop", "Last seen yesterday", "Laptop has a new key. Pair it again.", 2),
        ("Media-PC", "Online", "Media-PC's clock is 3 hours off", 3),
    ]
    assert page["unpairNote"] == "Unpairing doesn't take the music off that computer."


def test_the_refused_lines_are_the_latest_first_as_peers_gives_them():
    refusals = [
        a_refusal(session.REMOVED, KITCHEN, "192.168.1.52:1", attempts=2, explained_for=480.0),
        a_refusal(session.NEW_KEY, LAPTOP, fingerprint="cd" * 32),
    ]
    page = page_of(state(snap(refusals=refusals)), shown(names=NAMES), NOW, ZONE)
    assert [r["text"] for r in page["refusals"]] == [
        "A computer at 192.168.1.52 tried to connect as Kitchen-PC, which was unpaired",
        "A computer at 192.168.1.41 tried to connect as Laptop, with a new key",
    ]
    assert [r["explaining"] for r in page["refusals"]] == ["Explaining · 8 min left", ""]


def test_what_keeps_sync_from_running_or_went_wrong_is_said():
    """A8.19: the key that can't be used, mDNS that can't start (Add by address works without
    it), and the latest thing that went wrong on the sync thread."""
    page = page_of(
        state(
            key_error="the key file is a folder",
            mdns_error="Address in use",
            error="in a tick: RuntimeError: x",
        ),
        shown(),
        NOW,
        ZONE,
    )
    assert page["problems"] == [
        "Sync can't run: the key file is a folder",
        "Other computers can't be found on this network (Address in use); Add by address works "
        "without it.",
        "Something went wrong: in a tick: RuntimeError: x",
    ]


def test_what_was_typed_and_isnt_a_value_yet_stays_with_why():
    typed = {
        "name": "",
        "nameError": "x",
        "port": "99999",
        "portError": "y",
        "add": "a b",
        "addError": "z",
    }
    page = page_of(None, shown(typed=typed, adding=True), NOW, ZONE)
    assert (page["port"], page["portError"], page["addText"], page["addError"]) == (
        "99999",
        "y",
        "a b",
        "z",
    )
    assert page["adding"] and page["nameError"] == "x"


# ---------- the card ----------


def test_the_cards_icon_shows_only_once_paired_and_never_on_a_root_that_cant_be_written():
    """R2.1.1, R20.7, R20.1: until #177 pairs the library, never; then always, its tooltip the
    state before the folder syncs: off, nobody reachable, fully synced, or a copy's newer
    version; the green line only while songs move (the folder's states:
    test_app_sync_showing.py)."""
    online = state(snap(copies=[a_copy(presence=Presence.ONLINE)]))
    assert card_of(online, False, True, "") == {
        "shown": False,
        "tip": "",
        "tone": "",
        "moving": False,
        "progress": 0.0,
    }
    assert not card_of(online, True, True, sync_app.READ_ONLY)["shown"]
    assert card_of(online, True, True, "") == {
        "shown": True,
        "tip": "Fully synced",
        "tone": "",
        "moving": False,
        "progress": 0.0,
    }
    assert card_of(online, True, False, "")["tip"] == "Sync is off"
    assert card_of(None, True, True, "")["tone"] == "faint"
    alone = card_of(state(snap(copies=[a_copy()])), True, True, "")
    assert (alone["tip"], alone["tone"]) == ("No other computer reachable", "faint")
    newer = card_of(
        state(snap(copies=[a_copy(presence=Presence.ONLINE, newer_format=True)])), True, True, ""
    )
    assert (newer["tip"], newer["tone"]) == (
        "Laptop has a newer version. Update here to keep syncing.",
        "warn",
    )


# ---------- pairing (S09, S10, X09) ----------

WORDS = ("maple", "drift", "onion")


def panel(stage, calling=True, lines=(), **fields):
    """The panel (`calling`) or the request as the engine shows it, on Desktop at 192.168.1.37."""
    title = (
        pairing.panel_title("Desktop")
        if calling
        else pairing.request_title("Desktop", fields.get("again", False))
    )
    over = stage in ("paired", "ended")
    values = dict(words=WORDS if stage in ("words", "waiting") else (), title=title, over=over)
    values.update(fields)
    return engine.Shown(calling, "Desktop", "192.168.1.37", stage, lines=tuple(lines), **values)


@pytest.mark.parametrize(
    ("given", "want"),
    [
        (  # S09: the words, Cancel and Pair
            panel("words", lines=[pairing.check_text("Desktop")]),
            dict(title="Pair with Desktop", who="Desktop · 192.168.1.37", status="",
                 words="maple · drift · onion",
                 wordsLine=pairing.check_text("Desktop"),
                 pair=True, cancel=True, close="", detail="", clash="", pill=""),
        ),
        (  # S09: Pair pressed here
            panel("waiting", lines=[pairing.waiting_text("Desktop")]),
            dict(status="waiting", line="Waiting for Desktop to press Pair", lineDetail="",
                 words="maple · drift · onion", pair=False, cancel=True, close=""),
        ),
        (  # before the words: reaching the other
            panel("committing"),
            dict(status="reaching", line="Reaching Desktop", words="", pair=False, cancel=True),
        ),
        (  # both pressed: the facts and records under way
            panel("exchanging"),
            dict(status="waiting", line="Pairing with Desktop", words="", pair=False, cancel=True),
        ),
        (  # S09: paired, the room line on the computer filled
            panel("paired", lines=["Paired with Desktop: 212 GB needed, 640 GB free",
                                   pairing.ARRIVES]),
            dict(status="paired", line="Paired with Desktop: 212 GB needed, 640 GB free",
                 lineDetail="The library arrives an album at a time.", pill="Paired",
                 pair=False, cancel=False, close="Done", words=""),
        ),
        (  # paired, on the computer whose library is kept: no room line
            panel("paired", lines=["Paired with Desktop"]),
            dict(status="paired", line="Paired with Desktop", lineDetail="", close="Done"),
        ),
        (  # X09: the request, Pair and Cancel
            panel("words", False, [pairing.request_text(), pairing.shows_text("Desktop")]),
            dict(title="Pair with 'Desktop'?", calling=False, **{"from": "From 192.168.1.37"},
                 detail="It gets your whole library and can change it on every computer.",
                 words="maple · drift · onion", wordsLine="Desktop shows the same three words",
                 clash="", pair=True, cancel=True),
        ),
        (  # X09: a paired copy of that name already
            panel("words", False, [pairing.request_text(), pairing.shows_text("Desktop")],
                  clash=True),
            dict(clash="You already have a computer named Desktop. Is this a new one?",
                 pair=True),
        ),
        (  # X09: a computer the cluster knows by another key
            panel("words", False, [pairing.request_text(True)], again=True),
            dict(title="Pair 'Desktop' again?", detail="It has a new key.",
                 pair=True),
        ),
        (  # the request, Pair pressed here
            panel("waiting", False, [pairing.waiting_text("Desktop")]),
            dict(status="waiting", line="Waiting for Desktop to press Pair", pair=False,
                 detail="It gets your whole library and can change it on every computer."),
        ),
        (  # the request, paired: Done
            panel("paired", False, ["Paired with Desktop"]),
            dict(status="paired", close="Done", detail="", cancel=False),
        ),
    ],
)  # fmt: skip
def test_the_panel_and_the_request_show_each_stage_and_its_buttons(given, want):
    """R20.10, R20.11, S09, X09: the words while they are compared, Pair until it is pressed,
    Cancel until it is over, then Done; the request's question, its line and its warnings."""
    got = sync_app.panel_of(given)
    assert got["open"]
    assert {k: got[k] for k in want} == want


ENDINGS = [
    (pairing.Ending(pairing.WORDS), "The words didn't match",
     "Nothing changed. Pair again for new words."),
    (pairing.Ending(pairing.CANCELED, by_other=True), "Desktop canceled", "Nothing changed."),
    (pairing.Ending(pairing.UNANSWERED, pressed=True), "Desktop didn't answer", "Nothing changed."),
    (pairing.Ending(pairing.BUSY, by_other=True), "Desktop is busy.",
     "Press Find computers there and pick this computer."),
    (pairing.Ending(session.LOST), "Couldn't reach Desktop.", "Press Find computers there."),
    (pairing.Ending(pairing.NO_ROOM, filled_here=True, needed=212 * 10**9, free=180 * 10**9),
     "212 GB needed, 180 GB free",
     "There isn't room here for Desktop's library. Nothing was written."),
    (pairing.Ending(pairing.UNANSWERED, pressed=True, they_pressed=True, asked=True),
     "Combine wasn't answered", "Nothing changed."),
    (pairing.Ending(pairing.UNANSWERED, calling=False, pressed=True, they_pressed=True, asked=True),
     "Desktop didn't answer", "Nothing changed."),
    (pairing.Ending(pairing.ANOTHER_CLUSTER), "This folder's library syncs with other computers.",
     "Unpair it there first."),
    (pairing.Ending(pairing.ANOTHER_CLUSTER, calling=False),
     "Desktop's library syncs with other computers.", ""),
    (pairing.Ending(pairing.NOT_KEPT), "Couldn't pair with Desktop.", "Nothing changed."),
]  # fmt: skip


@pytest.mark.parametrize(("ending", "line", "detail"), ENDINGS)
def test_each_ending_says_why_in_amber_with_close(ending, line, detail):
    """R20.10, R20.11, S10: each ending's line and what follows, Close its only button."""
    said = pairing.ended_text(ending, "Desktop")
    got = sync_app.panel_of(panel("ended", ending.calling, [t for t in said or () if t]))
    assert (got["status"], got["line"], got["lineDetail"]) == ("ended", line, detail)
    assert (got["close"], got["cancel"], got["pair"], got["words"]) == ("Close", False, False, "")


def test_a_pairing_over_with_nothing_to_say_and_none_are_closed():
    """R20.10: a side that never pressed Pair closes without a word."""
    assert not sync_app.panel_of(None)["open"]
    assert not sync_app.panel_of(panel("ended"))["open"]
    assert sync_app.panel_of(panel("ended")) == sync_app.CLOSED_PANEL


# ---------- the copies, the notice and Unpair's questions (S06, S11, S12) ----------


def test_the_copies_are_the_clusters_members_by_order_with_their_colors_and_state():
    """R20.12, A8.19, S06: the members but this computer, by their order, each its color by that
    order (this computer's its own), its state from the peers' snapshot, "Not seen yet" before
    any; its key for Pair, offered on a copy that refused this computer as having a new key
    (S08)."""
    copies = [
        a_copy("Laptop", new_key=True, computer="laptop"),
        a_copy("Desktop", seen=NOW - timedelta(days=2), computer="desktop"),
        a_copy("Media-PC", refused=session.NEW_KEY, computer="media-pc"),
    ]
    others = ("Studio-PC", "Desktop", "Media-PC", "Den-PC")
    given = state(snap(copies=copies), cluster=standing(me="Laptop", others=others))
    page = page_of(given, shown(), NOW, ZONE)
    assert [(c["name"], c["color"], c["status"], c["pair"]) for c in page["copies"]] == [
        ("Studio-PC", 1, "Not seen yet", False),
        ("Desktop", 2, "Last seen Dec 9", False),
        ("Media-PC", 3, "Last seen yesterday", True),
        ("Den-PC", 4, "Not seen yet", False),
    ]
    assert page["copies"][2]["detail"] == (
        "Media-PC refused this computer: it knows this computer by another key. Pair it again."
    )
    assert page["copies"][2]["key"] == "04" * 32 and page["copies"][0]["computer"] == "studio-pc"
    assert page["color"] == 0 and page["paired"] and page["leave"]
    assert page["leaveLine"] == (
        "Take it out of this library's sync on every copy. The music stays here."
    )
    assert page["unpairNote"] == "Unpairing doesn't take the music off that computer."


def test_a_copy_not_paired_lists_no_copies_and_offers_no_unpair_this_computer():
    """R20.6, R20.12: Unpair this computer only while paired; no list once out, the notice in its
    place (S11), this computer keeping its color."""
    given = state(snap(copies=[a_copy("Desktop")]), cluster=standing(False, me="Laptop"))
    page = page_of(given, shown(), NOW, ZONE)
    assert page["copies"] == [] and not page["paired"] and not page["leave"]
    assert page["leaveLine"] == "" and page["unpairNote"] == "" and page["color"] == 0
    blocked = page_of(state(cluster=standing()), shown(blocked=sync_app.READ_ONLY), NOW, ZONE)
    assert blocked["paired"] and not blocked["leave"]  # R20.1: nothing can be done there


@pytest.mark.parametrize(
    ("notice", "line", "detail"),
    [
        (engine.Notice("removed", "Desktop unpaired this computer on Dec 11.",
                       "It no longer syncs with the others. The music stays here; Find computers "
                       "pairs it again."),
         "Desktop unpaired this computer on Dec 11",
         "It no longer syncs with the others. The music stays here; Find computers pairs it "
         "again."),
        (engine.Notice("left", "This computer left sync on Dec 11.",
                       "The music stays here; Find computers pairs it again."),
         "This computer left sync on Dec 11",
         "The music stays here; Find computers pairs it again."),
        (engine.Notice("void", "Laptop was unpaired before its pairing of this computer reached "
                       "Studio-PC.", "Find computers pairs it again."),
         "Laptop was unpaired before its pairing of this computer reached Studio-PC",
         "Find computers pairs it again."),
    ],
)  # fmt: skip
def test_the_notice_takes_the_lists_place_until_its_x_closes_it(notice, line, detail):
    """R20.12, S11: each notice as its heading and what follows; closed, gone."""
    page = page_of(state(cluster=standing(False), notice=notice), shown(), NOW, ZONE)
    assert page["notice"] == {"shown": True, "line": line, "detail": detail}
    assert page["copies"] == []
    closed = page_of(state(notice=replace(notice, closed=True)), shown(), NOW, ZONE)
    assert closed["notice"]["shown"] is False


def test_unpairs_questions_name_the_computers_and_ask_nothing_of_a_stranger():
    """R20.12, S12: a copy's line's question names it; Unpair this computer's names the others by
    their order; none for a computer not in the cluster, this computer's own line, or a copy not
    paired."""
    cluster = standing(me="Laptop", others=("Desktop", "Studio-PC", "Media-PC"))
    assert sync_app.unpair_asked(cluster, "media-pc") == {
        "open": True,
        "title": "Unpair Media-PC?",
        "detail": "It takes Media-PC out of sync on every copy. The music stays on Media-PC.",
        "computer": "media-pc",
    }
    assert sync_app.leave_asked(cluster) == {
        "open": True,
        "title": "Unpair this computer?",
        "detail": "It stops syncing with Desktop, Studio-PC and Media-PC. The music stays here.",
        "computer": "",
    }
    assert sync_app.unpair_asked(cluster, "kitchen") is None
    assert sync_app.unpair_asked(cluster, "laptop") is None
    assert sync_app.unpair_asked(None, "desktop") is None
    assert sync_app.leave_asked(standing(False)) is None and sync_app.leave_asked(None) is None
    assert sync_app.asked("No question here") == ("No question here", "")


def test_the_cards_icon_follows_the_cluster_paired_and_goes_once_out(bridge):
    """R20.7, R20.12, S11: the icon once the engine says the library is paired; gone once this
    computer is out."""
    bridge.setOn(True)
    bridge._take(state(cluster=standing()))
    assert bridge.property("cardShown")["shown"]
    bridge._take(state(cluster=standing(False)))
    assert not bridge.property("cardShown")["shown"]
    bridge._take(state())
    assert not bridge.property("cardShown")["shown"]


# ---------- the bridge, over a fake engine ----------


class FakeSyncEngine:
    """The engine as the bridge sees it: what it was asked, in order."""

    def __init__(self, config, on_state, on_reached):
        self.config, self.on_state, self.on_reached = config, on_state, on_reached
        self.calls = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.calls.append((name, *args))


class Maker:
    def __init__(self):
        self.made = []

    def __call__(self, config, on_state, on_reached):
        e = FakeSyncEngine(config, on_state, on_reached)
        self.made.append(e)
        return e


@pytest.fixture
def bridge(qapp):
    maker, kept, names = Maker(), [], []
    b = Sync(
        settings.Sync(port=22719, addresses=(("10.0.0.5", 22718),)),
        "Studio-PC",
        maker,
        kept.append,
        names.append,
        clock=FakeClock(NOW),
        platform="linux",
    )
    b.maker, b.kept, b.names = maker, kept, names
    yield b
    b.close()


def test_no_engine_is_made_until_sync_is_turned_on_then_it_has_the_settings(bridge):
    """A8.19, R20.4: nothing runs while sync is off; turned on, the engine is made with the
    settings (on, the port, the name, the addresses, never reached) and started; off again, it
    is turned off and its finding let go of."""
    assert bridge.maker.made == [] and not bridge.property("pageShown")["on"]
    bridge.setOn(True)
    [made] = bridge.maker.made
    assert made.config == engine.Config(True, 22719, "Studio-PC", (("10.0.0.5", 22718),), True)
    assert made.calls == [("start",)] and bridge.kept == [{"on": True}]
    bridge.setOn(False)
    assert made.calls[1:] == [("set_on", False), ("find", False)]
    bridge.setOn(True)
    assert made.calls[-1] == ("set_on", True) and len(bridge.maker.made) == 1


def test_an_engine_is_made_at_once_when_sync_was_left_on(qapp):
    maker = Maker()
    b = Sync(settings.Sync(on=True), "Laptop", maker)
    try:
        assert [e.calls for e in maker.made] == [[("start",)]]
    finally:
        b.close()
    assert maker.made[0].calls[-1] == ("close",)


def test_states_from_the_sync_thread_reach_the_page_on_the_gui_thread(bridge, qtbot):
    """A8.19, A1.3: the engine hands each State on its own thread; the bridge takes it on the
    GUI thread, and the page and card show it."""
    bridge.setOn(True)
    made = bridge.maker.made[0]
    taken = []
    bridge.changed.connect(lambda: taken.append(threading.current_thread()))
    sent = state(snap(port=Port(PortState.IN_USE, 22719)))
    worker = threading.Thread(target=made.on_state, args=(sent,), name="sync")
    worker.start()
    worker.join(WAIT_S)
    qtbot.waitUntil(lambda: bridge.state is sent, timeout=WAIT)
    assert taken and all(t is threading.main_thread() for t in taken)
    assert bridge.property("pageShown")["portProblem"] == "Port 22719 is in use by another app"


def test_reached_from_the_sync_thread_is_kept_once(bridge, qtbot):
    """A8.7: the first connection accepted clears "never reached", kept in the shared settings."""
    bridge.setOn(True)
    made = bridge.maker.made[0]
    for _ in range(2):
        threading.Thread(target=made.on_reached).start()
    qtbot.waitUntil(lambda: not bridge.config.never_reached, timeout=WAIT)
    qtbot.wait(50)  # the second, queued too, changes nothing
    assert bridge.kept.count({"never_reached": False}) == 1


def test_a_name_and_a_port_typed_are_kept_and_given_to_the_engine_or_say_why_not(bridge):
    """R20.6, R20.4: a name with something to show, a port from 1 to 65535; otherwise the box
    keeps what was typed and says why, and nothing is kept."""
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.setName("  Studio ")
    bridge.setPort("22720")
    assert bridge.names == ["Studio"] and {"port": 22720} in bridge.kept
    assert ("set_name", "Studio") in made.calls and ("set_port", 22720) in made.calls
    bridge.setName(" ")
    bridge.setPort("70000")
    page = bridge.property("pageShown")
    assert page["nameError"].startswith("Type a name") and page["port"] == "70000"
    assert page["portError"] == "A port from 1 to 65535, such as 22718"
    assert bridge.names == ["Studio"] and bridge.config.port == 22720
    bridge.setPort("22720")  # the same port again: the error goes, nothing kept again
    assert bridge.property("pageShown")["portError"] == ""
    assert sum(1 for k in bridge.kept if "port" in k) == 1


def test_add_by_address_keeps_it_tries_it_and_remove_takes_it_off(bridge):
    """R20.3, A8.5: an address added is kept in the shared settings and given to the engine; one
    that can't be one, or one added already, is refused saying why; removed, taken off both."""
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.openAdd(True)
    assert bridge.property("pageShown")["adding"]
    bridge.addAddress("my desktop")
    assert bridge.property("pageShown")["addError"].startswith("A host name or an address")
    bridge.addAddress("10.0.0.5")  # the port this computer's, when none is typed
    assert ("add_address", "10.0.0.5", 22719) in made.calls
    # asked its name with Find's (R20.10, #177 item 13): Find computers pressed for it
    assert made.calls[-2:] == [("add_address", "10.0.0.5", 22719), ("find", True)]
    bridge._take(state(finding=True))
    bridge.addAddress("10.0.0.5:22718")
    assert bridge.property("pageShown")["addError"] == "10.0.0.5:22718 is added already"
    bridge.addAddress("[fd12::5]:22720")
    page = bridge.property("pageShown")
    assert not page["adding"] and page["addError"] == "" and page["addText"] == ""
    assert ("add_address", "fd12::5", 22720) in made.calls
    assert bridge.config.addresses[-1] == ("fd12::5", 22720)
    assert bridge.kept[-1]["addresses"][-1] == {"host": "fd12::5", "port": 22720}
    bridge.removeAddress(0)
    assert ("remove_address", "10.0.0.5", 22718) in made.calls
    assert bridge.config.addresses == (("10.0.0.5", 22719), ("fd12::5", 22720))
    bridge.removeAddress(99)  # nothing there: nothing done
    assert made.calls[-1] == ("remove_address", "10.0.0.5", 22718)


def test_find_computers_turns_sync_on_and_the_page_left_lets_it_go(bridge):
    """R20.10: Find computers turns sync on when it is off, then finds; the page left stops."""
    bridge.find()
    [made] = bridge.maker.made
    assert bridge.config.on and made.calls == [("start",), ("find", True)]
    bridge.stopFinding()
    assert made.calls[-1] == ("find", False)


def test_explain_and_dismiss_reach_the_engine(bridge):
    """A8.6: Explain by the key's fingerprint (none for a proof that didn't check out), Dismiss by
    the line's key."""
    bridge.explain("ab")  # no engine yet: nothing
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.explain("ab" * 32)
    bridge.explain("")
    bridge.dismiss("address:10.0.0.9:1")
    assert made.calls[1:] == [("explain", "ab" * 32), ("dismiss", "address:10.0.0.9:1")]


def test_a_root_found_read_only_stops_sync_and_back_writable_starts_it(qapp):
    """R20.1, R1.5.2: blocked, nothing runs nor can be turned on, and the card shows nothing;
    writable again, sync runs as its setting says."""
    maker = Maker()
    b = Sync(settings.Sync(on=True), "Studio-PC", maker, blocked=sync_app.READ_ONLY)
    try:
        b._take(state(cluster=standing()))  # paired, as a State from before said
        assert maker.made == [] and not b.property("cardShown")["shown"]
        b.setOn(False)
        b.find()
        b.addAddress("10.0.0.5")
        assert maker.made == [] and b.config.on and b.config.addresses == ()
        b.set_blocked("")
        [made] = maker.made
        assert made.calls == [("start",)] and b.property("cardShown")["shown"]
        b.set_blocked(sync_app.READ_ONLY)
        assert made.calls[-1] == ("set_on", False)
        b.set_blocked(sync_app.READ_ONLY)  # the same: nothing more
        assert made.calls[-1] == ("set_on", False) and len(made.calls) == 2
    finally:
        b.close()


def test_the_network_changed_reaches_the_engine_and_after_close_states_are_dropped(bridge, qtbot):
    bridge.network_changed()  # no engine: nothing
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.network_changed()
    assert made.calls[-1] == ("network_changed",)
    paired = state(cluster=standing())
    bridge._take(paired)
    assert bridge.property("cardShown")["shown"]
    bridge.close()
    assert made.calls[-1] == ("close",)
    made.on_state(state())
    qtbot.wait(50)  # queued, and dropped: the bridge is closed
    assert bridge.state is paired


def test_a_command_copied_is_on_the_clipboard(bridge):
    bridge.copy("sudo ufw allow 22718/tcp")
    assert QGuiApplication.clipboard().text() == "sudo ufw allow 22718/tcp"


def test_the_real_engine_is_made_with_the_key_folder_the_id_the_root_and_zeroconf(tmp_path):
    """A8.19: the engine on the music folder, its index's key as the app opened it (A2.9)."""
    root = engine.RootFolder(str(tmp_path / "Music"), str(tmp_path / "roots"), index="key-1")
    make = sync_app.engine_maker(str(tmp_path), "id-1", root)
    e = make(engine.Config(), lambda s: None, lambda: None)
    assert isinstance(e, engine.Engine) and e.folder == str(tmp_path) and e.computer == "id-1"
    assert type(e.finder).__name__ == "ZeroconfFinder" and e._root is root
    assert root.index() == "key-1"
    e.close()
    other = sync_app.engine_maker(str(tmp_path), "id-1", finder=lambda: None)
    assert other(engine.Config(), lambda s: None, lambda: None).finder is None


def test_a_folder_holding_a_cluster_makes_the_engine_at_once_while_sync_is_off(tmp_path, qapp):
    """R20.7, R20.12: a folder that was paired shows its card's icon, its copies and its notice
    while sync is off, so its engine is made at once (it listens only once sync is on)."""
    assert not sync_app.holds_cluster(str(tmp_path))
    (tmp_path / ".musikata" / "sync").mkdir(parents=True)
    (tmp_path / ".musikata" / "sync" / "cluster.json").write_text("{}")
    assert sync_app.holds_cluster(str(tmp_path))
    maker = Maker()
    b = Sync(settings.Sync(on=False), "Laptop", maker, held=True)
    try:
        [made] = maker.made
        assert made.config.on is False and made.calls == [("start",)]
        b._take(state(snap(on=False), cluster=standing()))
        card = b.property("cardShown")
        assert (card["shown"], card["tip"]) == (True, "Sync is off")
    finally:
        b.close()
    blocked = Sync(settings.Sync(), "Laptop", maker, blocked=sync_app.READ_ONLY, held=True)
    assert len(maker.made) == 1  # R20.1: never on a root that can't be written
    blocked.close()


def test_a_pick_pair_again_and_the_dialogs_buttons_reach_the_engine(bridge):
    """R20.10, R20.12: a row picked pairs with its key; Pair again with the refused key, again;
    the panel's and the request's Pair, and their Cancel, Done and Close (each closes it)."""
    bridge.pick("d1" * 32)  # no engine yet: nothing
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.pick("d1" * 32)
    bridge.pick("")
    bridge.pairAgain("cd" * 32)
    bridge.pair(7)
    bridge.cancel(8)
    assert made.calls[1:] == [
        ("pair", "d1" * 32),
        ("pair", "cd" * 32, True),
        ("answer", engine.PAIR, 7),  # each names the pairing its dialog shows
        ("answer", engine.CLOSE, 8),
    ]
    bridge.set_blocked(sync_app.READ_ONLY)  # R20.1: nothing paired from a readonly root
    bridge.pick("d1" * 32)
    bridge.pairAgain("cd" * 32)
    assert made.calls[-1] == ("set_on", False)


def test_unpair_asks_first_and_only_its_unpair_unpairs(bridge):
    """R20.12, S12: Unpair on a copy's line and Unpair this computer each ask first; Cancel, the
    default, does nothing; Unpair unpairs that computer, or this one; a question left open as this
    copy goes out closes."""
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge._take(state(cluster=standing()))
    assert not bridge.property("questionShown")["open"]
    bridge.askUnpair("laptop")
    question = bridge.property("questionShown")
    assert (question["title"], question["computer"]) == ("Unpair Laptop?", "laptop")
    assert bridge.property("dialogOpen")
    bridge.answerUnpair(False)
    assert not bridge.property("questionShown")["open"] and made.calls == [("start",)]
    bridge.askUnpair("laptop")
    bridge.answerUnpair(True)
    bridge.askLeave()
    assert bridge.property("questionShown")["title"] == "Unpair this computer?"
    bridge.answerUnpair(True)
    assert made.calls[1:] == [("unpair", "laptop"), ("unpair_self",)]
    bridge.askLeave()
    bridge._take(state(cluster=standing(False)))  # out meanwhile: nothing left to ask
    assert not bridge.property("questionShown")["open"]
    bridge.answerUnpair(True)
    assert made.calls[-1] == ("unpair_self",) and len(made.calls) == 3
    bridge.askUnpair("kitchen")  # not in the cluster: no question
    assert not bridge.property("questionShown")["open"]


def test_the_notices_x_reaches_the_engine(bridge):
    bridge.closeNotice()  # no engine: nothing
    bridge.setOn(True)
    bridge.closeNotice()
    assert bridge.maker.made[0].calls[-1] == ("close_notice",)


def test_a_request_coming_up_is_said_once_so_the_window_opens_over_it(bridge, qtbot):
    """R20.10, #177's decision 12: the window opens with the request on top; said as it comes,
    not again while it stays."""
    asked = []
    bridge.requested.connect(lambda: asked.append(1))
    bridge.setOn(True)
    request = panel("words", False, [pairing.request_text()])
    bridge._take(state(request=request))
    bridge._take(state(request=request))
    assert asked == [1] and bridge.property("requestShown")["open"]
    assert bridge.property("dialogOpen")
    bridge._take(state())
    bridge._take(state(request=request))
    assert asked == [1, 1]


def test_a_folder_given_another_id_is_opened_again_once_its_dialogs_are_closed(qapp):
    """R20.11, A2.9: an empty folder takes the other's library id and its index moves under it;
    the root is opened again over it once the panel and the request are closed, once."""
    maker = Maker()
    b = Sync(settings.Sync(on=True), "Laptop", maker, index="old-key")
    moved = []
    b.indexMoved.connect(lambda: moved.append(1))
    try:
        b._take(state(index="old-key"))
        b._take(state(index="new-key", pairing=panel("paired", lines=["Paired with Desktop"])))
        assert moved == []  # Done not pressed yet
        b._take(state(index="new-key"))
        b._take(state(index="new-key"))
        assert moved == [1]
    finally:
        b.close()
    unknown = Sync(settings.Sync(on=True), "Laptop", maker)  # no index given: nothing to compare
    unknown.indexMoved.connect(lambda: moved.append(2))
    unknown._take(state(index="new-key"))
    assert moved == [1]
    unknown.close()


# ---------- the page and the card in the window ----------


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(
        s.index,
        [
            {
                "path": "A/B/01 C.flac",
                "title": "C",
                "artist": "A",
                "album": "B",
                "track": 1,
                "length": 200.0,
            }
        ],
    )
    s.library.reload()
    s.window.show()
    s.sync._make = Maker()  # never the real network
    yield s
    s.close()


def find(shell, name):
    return tree.one(shell.window.contentItem(), name)


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)


def click(shell, item):
    pane = find(shell, "settingsRows")  # the item scrolled into the page's view first
    top = pane.mapToScene(QPointF(0, 0)).y()
    y = item.mapToScene(QPointF(0, 0)).y()
    if item.isVisible() and (y < top or y + item.height() > top + pane.height()):
        pane.setProperty("contentY", pane.property("contentY") + y - top - 20)
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def open_sync(shell, qtbot):
    shell.prefs.go({"settings": "sync"})
    settle(shell, qtbot)
    qtbot.waitUntil(
        lambda: bool(tree.named(shell.window.contentItem(), "syncSwitch")), timeout=WAIT
    )


S06_STATE = state(
    snap(
        copies=[
            a_copy("Desktop", seen=NOW - timedelta(days=2)),
            a_copy("Laptop", new_key=True),
            a_copy("Media-PC", Presence.ONLINE, clock_off=True, offset_ms=3 * 3600_000),
        ],
        refusals=[
            a_refusal(
                session.REMOVED,
                KITCHEN,
                "192.168.1.52:1",
                attempts=2,
                explained_for=480.0,
                fingerprint="ef" * 32,
            ),
            a_refusal(session.NEW_KEY, LAPTOP),
        ],
    ),
    firewall=firewall.help_for("linux", {"ufw"}, 22718),
)
S08_STATE = state(
    snap(
        copies=[a_copy("Desktop", refused=""), a_copy("Studio-PC", refused=""), a_copy("Media-PC")]
    )
)


FOUND = (
    engine.Found("Media-PC", "192.168.1.45", True, "e1" * 32, "Paired"),
    engine.Found("Den-PC", "192.168.1.60", False, "d1" * 32, ""),
    engine.Found("Office-PC", "10.8.0.6:22718", False, "f1" * 32, "Added"),
)
PAIRED_STATE = replace(S06_STATE, cluster=standing(), finding=True, found=FOUND)
ROOM = ["Paired with Desktop: 212 GB needed, 640 GB free", pairing.ARRIVES]


def ended(i):
    ending, line, detail = ENDINGS[i]
    return panel("ended", ending.calling, [t for t in (line, detail) if t])


LEFT = engine.Notice("left", "This computer left sync on Dec 11.", "The music stays here; Find "
                     "computers pairs it again.")  # fmt: skip
# the dialogs (S09, S10, X09, S12) and the paired page's states (S06, S11), each over the page
DIALOG_STATES = {
    "paired": (PAIRED_STATE, {}),
    "s09": (replace(PAIRED_STATE, pairing=panel("words", lines=["x"])), {}),
    "s09-waiting": (state(pairing=panel("waiting", lines=["x"])), {}),
    "s09-paired": (state(pairing=panel("paired", lines=ROOM)), {}),
    "s10-room": (state(pairing=ended(5)), {}),
    "s10-cluster": (state(pairing=ended(7)), {}),
    "s10-busy": (state(pairing=ended(3)), {}),
    "x09": (state(request=panel("words", False, ["x"], clash=True)), {}),
    "x09-again": (state(request=panel("words", False, ["x"], again=True)), {}),
    "x09-ended": (state(request=replace(ended(8), calling=False)), {}),
    "s11": (state(cluster=standing(False), notice=LEFT), {}),
    "s12": (PAIRED_STATE, {"question": sync_app.leave_asked(standing())}),
    "s12-copy": (PAIRED_STATE, {"question": sync_app.unpair_asked(standing(), "media-pc")}),
}


@pytest.mark.slow
def test_the_page_draws_each_state_of_the_mockups_and_the_empty_ones_without_a_fault(
    shell, qtbot, qtlog
):
    """S06, S08 and the page's other states, in both themes at the mockups' size and the design
    point (R6.2.1): off and never run; on with S06's copies and refusals; S08's refused lines;
    Find computers' answers on a Public network; read-only; paired, Find's rows with their pills,
    the copies with Unpair and Unpair this computer; the pairing panel at each stage and its
    longest endings (S09, S10), the request with its warnings (X09), the notice (S11) and Unpair's
    questions (S12): every text in its box, no QML warning."""
    open_sync(shell, qtbot)
    b = shell.sync
    states = {
        "off": (None, {}),
        "s06": (S06_STATE, {}),
        "s08": (S08_STATE, {}),
        "found": (
            state(
                snap(public=True),
                finding=True,
                network_public=True,
                found=(engine.Found("Desktop", "192.168.1.37:22718"),),
            ),
            {},
        ),
        "readonly": (S06_STATE, {"blocked": sync_app.READ_ONLY}),
        "failing": (
            state(
                snap(port=Port(PortState.IN_USE, 22718), never=True), key_error="no key", error="x"
            ),
            {"adding": True},
        ),
        **DIALOG_STATES,
    }
    for theme in ("dark", "light"):
        shell.prefs.setTheme(theme)
        for size in (tour.SHOT, tour.DESIGN):
            shell.window.resize(*size)
            qtbot.waitUntil(
                lambda s=size: (shell.window.width(), shell.window.height()) == s, timeout=WAIT
            )
            for name, (given, more) in states.items():
                more = dict(more)
                b._question = more.pop("question", None)
                b._shown = replace(
                    b._shown,
                    **{"blocked": "", "adding": False, **more},
                    config=settings.Sync(on=given is not None),
                )
                b._state = given
                b.changed.emit()
                settle(shell, qtbot)
                assert layout.faults(shell.window) == [], (theme, size, name)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_switch_find_add_explain_and_dismiss_clicked_do_what_they_say(shell, qtbot):
    """R20.6, R20.10, R20.3, A8.6: the page's controls, clicked, reach the bridge and the engine;
    S06's lines show what the State says."""
    open_sync(shell, qtbot)
    b = shell.sync
    click(shell, find(shell, "syncSwitch"))
    qtbot.waitUntil(lambda: b.config.on, timeout=WAIT)
    made = b._make.made[0]
    b._take(S06_STATE)
    settle(shell, qtbot)
    explain, dismiss = find(shell, "syncExplain_1"), find(shell, "syncDismiss_0")
    assert not find(shell, "syncExplain_0").isVisible()  # explaining: its time left instead
    click(shell, explain)
    click(shell, dismiss)
    assert ("explain", "ab" * 32) in made.calls and ("dismiss", "ef" * 32) in made.calls
    click(shell, find(shell, "syncFind"))
    qtbot.waitUntil(lambda: ("find", True) in made.calls, timeout=WAIT)
    click(shell, find(shell, "syncAdd"))
    qtbot.waitUntil(lambda: find(shell, "syncAddText").isVisible(), timeout=WAIT)
    box = find(shell, "syncAddText")
    qtbot.waitUntil(lambda: box.hasActiveFocus(), timeout=WAIT)
    box.setProperty("text", "192.168.1.37")
    QTest.keyClick(shell.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: ("add_address", "192.168.1.37", 22718) in made.calls, timeout=WAIT)
    settle(shell, qtbot)
    assert find(shell, "syncRemove_0").isVisible()
    click(shell, find(shell, "syncCopy_0"))
    assert QGuiApplication.clipboard().text() == S06_STATE.firewall.commands[0]
    shell.prefs.close()  # the page left: Find computers let go of
    qtbot.waitUntil(lambda: made.calls[-1] == ("find", False), timeout=WAIT)


@pytest.mark.slow
def test_a_readonly_root_says_so_and_find_and_add_do_nothing(shell, qtbot):
    """R20.1, R13.12: "Music root is readonly", Find computers disabled; the switch too."""
    shell.library.set_read_only(True)
    qtbot.waitUntil(
        lambda: shell.sync.property("pageShown")["blocked"] == sync_app.READ_ONLY, timeout=WAIT
    )
    open_sync(shell, qtbot)
    assert find(shell, "syncBlocked").isVisible()
    assert find(shell, "syncBlocked").property("text") == "Music root is readonly"
    assert find(shell, "syncFind").property("later") == "Music root is readonly"
    click(shell, find(shell, "syncFind"))
    click(shell, find(shell, "syncSwitch"))
    assert shell.sync._make.made == [] and not shell.sync.config.on


@pytest.mark.slow
def test_the_cards_icon_shows_once_paired_its_tooltip_the_state_and_a_click_opens_sync(
    shell, qtbot
):
    """R2.1.1, R20.7, L39-sync-card: no icon until the library is paired (#177); then the icon,
    left of the dot, its tooltip the state, and a click opens Settings › Sync."""
    settle(shell, qtbot)
    icon = find(shell, "rootSync")
    assert not icon.isVisible()
    b = shell.sync
    b.setOn(True)
    b._take(state(snap(copies=[a_copy(presence=Presence.ONLINE)]), cluster=standing()))
    qtbot.waitUntil(lambda: icon.isVisible(), timeout=WAIT)
    assert b.property("cardShown")["tip"] == "Fully synced"
    assert not find(shell, "rootSyncLine").isVisible()  # no songs move (#179)
    click(shell, icon)
    qtbot.waitUntil(lambda: shell.prefs.property("opened"), timeout=WAIT)
    assert shell.prefs.property("group") == "sync"


def test_find_computers_and_its_page_read_their_words_from_the_bridge():
    """QML only lays out: the page's texts are the bridge's (coding.md, "QML")."""
    page = tree.qml("SyncPage.qml")
    for word in (
        "page.shown.firstLine",
        "page.shown.portProblem",
        "page.shown.findPublic",
        "page.shown.findStatus",
        "page.shown.blocking",
        "page.shown.public",
        "page.shown.unpairNote",
        "page.shown.blocked",
    ):
        assert word in page, word
    assert 'qsTr("Color in Sync\'s listings")' in page
    assert 'qsTr("Tell that computer why for the next 10 minutes")' in page
    assert sync_app.COLOR_TIP == "Color in Sync's listings"
    assert sync_app.EXPLAIN_TIP == "Tell that computer why for the next 10 minutes"
    side = tree.qml("Sidebar.qml")
    assert "side.sync.cardShown" in side and "side.openSync()" in side
    main = tree.qml("Main.qml")
    assert 'win.settings.choose("sync"); win.settings.open()' in main


def test_the_sync_group_waits_for_a_music_folder_on_the_first_start():
    """R13.1: Sync says "Choose your music folder first", a cluster being one library (R20.9)."""
    from musikata import preferences

    first = preferences.State(shared=settings.shared_values(settings.Shared()), folder=False)
    assert preferences.waiting_of("sync", first) == "Choose your music folder first"
    assert preferences.file_of("sync", first) == ""
    assert preferences.file_of("sync", preferences.State()) == preferences.SHARED
    assert [g for g, _, _ in preferences.GROUPS][-1] == "sync"


def test_instances_heard_are_listed_for_find_computers_in_the_order_heard():
    p = peers.Peers("me", {}, FakeClock(NOW), instance="0" * 16)
    p.turn_on()
    for name in ("2" * 16, "1" * 16, "0" * 16):
        p.heard(name)
    p.add_address("10.0.0.5", 1)
    assert p.instances == ["2" * 16, "1" * 16]
    assert Instance("2" * 16) in {t.target for t in p.snapshot().targets}


def test_the_tray_icons_tooltip_is_the_cards_sync_state_once_it_shows_else_the_folder():
    """R20.8: the icon's tooltip, with no song playing, is the card's tooltip (R20.7) once the card
    shows the sync icon (#177 pairs the library), else the music folder."""
    assert sync_app.tray_state({"shown": True, "tip": "Fully synced"}, "~/Music") == "Fully synced"
    assert sync_app.tray_state({"shown": False, "tip": ""}, "~/Music") == "~/Music"
    assert sync_app.tray_state({}, "") == ""


@pytest.mark.slow
def test_the_pairing_controls_clicked_do_what_they_say_and_cancel_is_the_default(shell, qtbot):
    """R20.10, R20.12, S06, S09, S11, S12, X09: a row of Find computers clicked picks it; the
    panel's Pair and Cancel; the request's Enter is its Cancel, the default, and its Pair pairs;
    Unpair this computer and a copy's Unpair ask first, Enter canceling and Unpair unpairing;
    Pair again on a refused line; the notice's × closes it."""
    open_sync(shell, qtbot)
    b = shell.sync
    b.setOn(True)
    made = b._make.made[0]

    def take(given):
        b._take(given)
        settle(shell, qtbot)

    def done(call):
        qtbot.waitUntil(lambda: made.calls[-1] == call, timeout=WAIT)

    take(PAIRED_STATE)
    click(shell, find(shell, "syncFound_2"))
    done(("pair", "f1" * 32))
    click(shell, find(shell, "syncPairAgain_1"))
    done(("pair", "ab" * 32, True))
    take(replace(PAIRED_STATE, pairing=panel("words", lines=["x"], serial=4)))
    assert find(shell, "pairingPanel").isVisible()
    click(shell, find(shell, "pairingPair"))
    done(("answer", engine.PAIR, 4))  # the pairing it shows named
    click(shell, find(shell, "pairingCancel"))
    done(("answer", engine.CLOSE, 4))
    take(state(request=panel("words", False, ["x"], serial=5)))
    card = find(shell, "pairRequest")
    assert card.isVisible() and card.hasActiveFocus()
    n = len(made.calls)
    QTest.keyClick(shell.window, Qt.Key.Key_Return)  # Cancel, the default
    done(("answer", engine.CLOSE, 5))
    click(shell, find(shell, "requestPair"))
    done(("answer", engine.PAIR, 5))
    assert made.calls[n:] == [("answer", engine.CLOSE, 5), ("answer", engine.PAIR, 5)]
    take(PAIRED_STATE)
    assert not find(shell, "pairRequest").isVisible()
    click(shell, find(shell, "syncLeave"))
    qtbot.waitUntil(lambda: find(shell, "unpairQuestion").isVisible(), timeout=WAIT)
    assert find(shell, "unpairTitle").property("text") == "Unpair this computer?"
    QTest.keyClick(shell.window, Qt.Key.Key_Return)  # Cancel, the default
    qtbot.waitUntil(lambda: not find(shell, "unpairQuestion").isVisible(), timeout=WAIT)
    assert ("unpair_self",) not in made.calls
    click(shell, find(shell, "syncCopyUnpair_2"))
    qtbot.waitUntil(lambda: find(shell, "unpairQuestion").isVisible(), timeout=WAIT)
    assert find(shell, "unpairTitle").property("text") == "Unpair Media-PC?"
    click(shell, find(shell, "unpairYes"))
    done(("unpair", "media-pc"))
    take(state(cluster=standing(False), notice=LEFT))
    assert find(shell, "syncNoticeLine").property("text") == "This computer left sync on Dec 11"
    assert not find(shell, "leaveRow").isVisible()
    click(shell, find(shell, "syncNoticeClose"))
    done(("close_notice",))


# ---------- the session: the window over a request, and the root opened again ----------


@pytest.fixture
def running(tmp_path, qtbot):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), False, lambda: ThreadPoolExecutor(1))
    music = tmp_path / "Music"
    music.mkdir()
    s.start(str(music))
    s.show()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    yield s
    s.close()


@pytest.mark.slow
def test_a_request_opens_the_window_over_whatever_is_open(running, qtbot):
    """R20.10, #177's decision 12: released, the window is asked for as Open asks (`lifted`);
    the mini player goes to full size, where the request has its room."""
    lifted = []
    running.lifted.connect(lambda: lifted.append(1))
    shell = running.shell
    shell.mini.toggle()
    qtbot.waitUntil(lambda: shell.mini.property("opened"), timeout=WAIT)
    shell.sync.requested.emit()
    qtbot.waitUntil(lambda: not shell.mini.property("opened"), timeout=WAIT)
    assert lifted == []
    running.release()
    shell.sync.requested.emit()
    assert lifted == [1]


@pytest.mark.slow
def test_a_folder_given_another_id_opens_again_its_settings_at_sync(running, qtbot):
    """R20.11, A2.9: once the panel is closed, the root opens again in the window's place, over
    its index where it is now, and Settings, open at Sync, opens there again; released, it opens
    again as the window is made."""
    old = running.shell
    app.open_settings(old.prefs, "sync")
    old.sync.indexMoved.emit()
    qtbot.waitUntil(lambda: running.shell is not old, timeout=WAIT)
    new = running.shell
    assert new.prefs.property("opened") and new.prefs.property("group") == "sync"
    qtbot.waitUntil(lambda: not running.library.scanning, timeout=WAIT)
    running.release()
    new.sync.indexMoved.emit()
    qtbot.wait(20)
    assert running.shell is new  # no window: nothing yet
    running.reopen()
    assert running.shell is not new and running.window.isVisible()
    assert running.shell.prefs.property("group") == "sync"


# ---------- two bridges, each over a real engine, pairing on loopback ----------


@pytest.mark.slow
def test_two_bridges_pair_their_engines_over_tls_on_loopback(tmp_path, qtbot):
    """R20.10, R20.11, R20.12, A8.19: what the page and the dialogs do reaches real engines, and
    what the engines do comes back: Studio adds Laptop's address and finds it "Added", picks it,
    Laptop's request comes up, both show the same words and press Pair; both are paired, the
    room line on Laptop, whose empty folder took Studio's library id and is opened again once its
    dialog is done; both cards show the icon, each lists the other, and Unpair this computer on
    Laptop leaves it out, its notice in the list's place."""
    from test_sync_engine import IDS, KEYS, LIB, ShiftClock, music

    from musikata_core.sync import lan, store

    def maker(who, folder):
        keys_at = tmp_path / who / "settings"
        store.load_key(str(keys_at), new_key=lambda: KEYS[who])

        def make(config, on_state, on_reached):
            return engine.Engine(
                str(keys_at), IDS[who], replace(config, port=0), root=folder, host="127.0.0.1",
                addresses=lambda: ["127.0.0.1"], ask_firewall=lambda: "inactive\ninactive\n",
                ask_public=lambda: lan.UNKNOWN, clock=ShiftClock(), zone=UTC,
                on_state=on_state, on_reached=on_reached,
            )  # fmt: skip

        return make

    folders = {
        "Studio": music(tmp_path, "Studio", LIB, ["a.mp3"]),
        "Laptop": music(tmp_path, "Laptop"),
    }
    bridges = {
        who: Sync(settings.Sync(on=True), who, maker(who, f), clock=FakeClock(NOW),
                  index=f.index(), platform="linux")
        for who, f in folders.items()
    }  # fmt: skip
    studio, laptop = bridges["Studio"], bridges["Laptop"]
    asked, moved = [], []
    laptop.requested.connect(lambda: asked.append(1))
    laptop.indexMoved.connect(lambda: moved.append(1))
    try:
        qtbot.waitUntil(lambda: laptop.state is not None and bool(laptop.state.port), timeout=WAIT)
        studio.addAddress(f"127.0.0.1:{laptop.state.port}")
        page = lambda: studio.property("pageShown")  # noqa: E731
        qtbot.waitUntil(lambda: [f["pill"] for f in page()["found"]] == ["Added"], timeout=WAIT)
        [row] = page()["found"]
        assert row["name"] == "Laptop"
        studio.pick(row["key"])
        words = lambda b, which: b.property(which)["words"]  # noqa: E731
        qtbot.waitUntil(lambda: words(laptop, "requestShown") != "", timeout=WAIT)
        qtbot.waitUntil(lambda: words(studio, "panelShown") != "", timeout=WAIT)
        assert words(studio, "panelShown") == words(laptop, "requestShown") and asked == [1]
        assert laptop.property("requestShown")["title"] == "Pair with 'Studio'?"
        assert laptop.property("requestShown")["from"].startswith("From 127.0.0.1")
        serial = lambda b, which: b.property(which)["serial"]  # noqa: E731
        assert serial(studio, "panelShown") > 0 and serial(laptop, "requestShown") > 0
        studio.pair(serial(studio, "panelShown"))
        laptop.pair(serial(laptop, "requestShown"))
        status = lambda b, which: b.property(which)["status"]  # noqa: E731
        qtbot.waitUntil(lambda: status(studio, "panelShown") == "paired", timeout=WAIT)
        qtbot.waitUntil(lambda: status(laptop, "requestShown") == "paired", timeout=WAIT)
        assert studio.property("panelShown")["line"] == "Paired with Laptop"
        filled = laptop.property("requestShown")
        assert filled["line"].startswith("Paired with Studio: ") and filled["close"] == "Done"
        assert moved == []  # its dialog still open
        studio.cancel(serial(studio, "panelShown"))
        laptop.cancel(serial(laptop, "requestShown"))
        qtbot.waitUntil(lambda: moved == [1], timeout=WAIT)
        assert folders["Laptop"].library() == LIB
        for b, other in ((studio, "Laptop"), (laptop, "Studio")):
            qtbot.waitUntil(lambda b=b: b.property("cardShown")["shown"], timeout=WAIT)
            assert [c["name"] for c in b.property("pageShown")["copies"]] == [other]
            # the dialogs' close is a state of its own: waited for, not read off the card's
            qtbot.waitUntil(
                lambda b=b: (
                    not b.property("panelShown")["open"] and not b.property("requestShown")["open"]
                ),
                timeout=WAIT,
            )
        laptop.askLeave()
        assert laptop.property("questionShown")["detail"].startswith("It stops syncing with Studio")
        laptop.answerUnpair(True)
        qtbot.waitUntil(lambda: laptop.property("pageShown")["notice"]["shown"], timeout=WAIT)
        assert laptop.property("pageShown")["copies"] == []
        assert not laptop.property("cardShown")["shown"]
    finally:
        for b in bridges.values():
            b.close()


def test_one_key_serves_every_library_each_folder_paired_apart(tmp_path):
    """R20.2, R20.9: the engine of each music folder (a USB drive's beside the home one) reads
    the one key in the shared settings folder, and keeps its own folder's cluster."""
    made = []
    for name in ("Music", "USB"):
        folder = engine.RootFolder(str(tmp_path / name), str(tmp_path / "roots"), index=name)
        (tmp_path / name).mkdir()
        e = sync_app.engine_maker(str(tmp_path / "settings"), "id-1", folder, lambda: None)(
            engine.Config(), lambda s: None, lambda: None
        )
        made.append(e)
        e.start()
    try:
        prints = {e.state().fingerprint for e in made}
        assert len(prints) == 1 and prints != {""}
        assert [e._root.index() for e in made] == ["Music", "USB"]
        assert [e.state().cluster for e in made] == [None, None]  # neither paired yet
    finally:
        for e in made:
            e.close()


def test_the_tours_sync_screens_draw_what_their_mockups_draw(bridge):
    """A1.6, S06, S09 to S12, X09: each Sync screen of the tour shown through the bridge as its
    mockup draws it, on a root that can be written, no engine made; any other screen as before
    sync ran."""
    bridge.set_blocked(sync_app.READ_ONLY)  # the tour's demo library, mounted read-only
    seen = {}
    for screen in ("S06", "S09", "S10", "S11", "S12", "X09"):
        bridge.go(*tour.sync_shown(screen, NOW), **tour.sync_going(screen))
        seen[screen] = (
            bridge.property("pageShown"),
            bridge.property("panelShown"),
            bridge.property("requestShown"),
            bridge.property("questionShown"),
        )
    page, _, _, _ = seen["S06"]
    assert page["name"] == "Studio-PC" and page["blocked"] == "" and page["leave"]
    assert [f["pill"] for f in page["found"]] == ["Paired", "", "Added"]
    assert [c["name"] for c in page["copies"]] == [
        "Desktop", "Laptop", "Media-PC", "Attic-PC", "Garage-PC"
    ]  # fmt: skip
    assert [r["pairAgain"] for r in page["refusals"]] == [False, True]
    assert seen["S09"][1]["words"] == "maple · drift · onion" and seen["S09"][1]["pair"]
    assert seen["S10"][1]["line"] == "The words didn't match"
    assert seen["S11"][0]["notice"]["line"].startswith("Desktop unpaired this computer on ")
    assert seen["S12"][3]["title"] == "Unpair this computer?"
    assert seen["X09"][2]["title"] == "Pair with 'Desktop'?"
    assert seen["X09"][2]["from"] == "From 192.168.1.37"
    assert bridge.property("cardShown")["shown"]  # X09: the library paired
    bridge.go(*tour.sync_shown(None, NOW))
    assert bridge.state is None and not bridge.property("cardShown")["shown"]
    assert bridge.maker.made == []


# ---------- the root's settings and an inclusion, logged for sync (A8.10, R20.13)


def test_the_root_s_settings_changed_are_logged_as_settings_entries_never_as_the_file(tmp_path):
    root = str(tmp_path)
    os.makedirs(os.path.join(root, ".musikata"))
    journal = FakeJournal()
    kept = app.keep_root_settings(root, "tags", {"history_days": 30}, journal)
    assert kept is not None and kept.tags.history_days == 30
    assert [dict(w.change) for w in journal.logged] == [
        {"setting": "tags.history_days", "value": 30}
    ]
    app.keep_root_settings(root, "tags", {"history_days": 30}, journal)  # the same: nothing
    assert len(journal.logged) == 1
    off = FakeJournal(logging=False)
    assert app.keep_root_settings(root, "tags", {"history_days": 7}, off) is not None
    assert app.keep_root_settings(root, "tags", {"history_days": 8}, None) is not None
    assert off.logged == []


def test_a_folder_let_back_in_is_logged_as_an_inclusion(tmp_path):
    root = str(tmp_path)
    os.makedirs(os.path.join(root, "Live"))
    open(os.path.join(root, "Live", ".musikataignore"), "w").close()
    journal = FakeJournal()
    assert app.unignored(root, "Live", journal)
    assert [(w.kind, dict(w.change)) for w in journal.logged] == [("include", {"path": "Live"})]
    os.makedirs(os.path.join(root, "Stuck", ".musikataignore"))  # can't be removed
    assert not app.unignored(root, "Stuck", journal)
    assert len(journal.logged) == 1
    open(os.path.join(root, "Live", ".musikataignore"), "w").close()
    assert app.unignored(root, "Live", None)


def test_two_libraries_are_asked_to_become_one_with_combine_and_cancel():
    """R20.22, S13: the computer that asked; the other's request says what it waits for."""
    asked = panel("asking", lines=("Desktop's library and this one will become one", "1,020 …"))
    got = sync_app.panel_of(asked)
    assert (got["status"], got["line"], got["lineDetail"]) == ("asking", *asked.lines)
    assert (got["combine"], got["cancel"], got["pair"], got["close"]) == (True, True, False, "")
    waits = sync_app.panel_of(panel("exchanging", False, ["Waiting for Desktop to combine them"]))
    assert waits["line"] == "Waiting for Desktop to combine them" and not waits["combine"]
    assert sync_app.panel_of(panel("exchanging"))["line"]  # the facts on their way


def test_combine_answers_the_pairing_shown(qapp):
    told = []
    made = types.SimpleNamespace(answer=lambda *a: told.append(a), start=lambda: None,
                                 close=lambda: None)  # fmt: skip
    sync = Sync(settings.Sync(on=True), "Laptop", lambda *a: made)
    sync.combine(7)
    assert told == [(engine.COMBINE, 7)]
    sync.close()
