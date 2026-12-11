"""The firewall help (src/musikata_core/sync/firewall.py; A8.7, R20.5): its words and commands for
every platform and every set of firewalls found, at the default port and a changed one, each case
written out whole; what `systemctl is-active` prints, read in every shape it comes in.

Why: the help is what a person copies into a terminal as root. A wrong port, a firewall named that
isn't there, or a command for the wrong one opens the wrong hole or none, and sync then fails with
nothing to say why (testing.md, "Shapes": `sync.firewall`)."""

import itertools

import pytest

from musikata_core.sync import firewall
from musikata_core.sync.firewall import (
    FIREWALLD,
    FIRST_ON,
    LINUX,
    MACOS,
    PUBLIC_NOTE,
    QUERY,
    UFW,
    WINDOWS,
    Help,
    blocking_text,
    command,
    copy_blocking_text,
    found,
    help_for,
)

UFW_CMD = "sudo ufw allow 22718/tcp && sudo ufw allow 5353/udp"
FIREWALLD_CMD = (
    "sudo firewall-cmd --permanent --add-port=22718/tcp --add-service=mdns"
    " && sudo firewall-cmd --reload"
)
REACH = "If your other computers can't reach this one"
PORTS = f"{REACH}, allow TCP port 22718 and UDP port 5353 (mDNS) in your firewall."
MAC = (
    f"{REACH}, allow incoming connections for this app in System Settings › Network › Firewall ›"
    " Options."
)

SERVICE_SETS = (frozenset(), frozenset({UFW}), frozenset({FIREWALLD}), frozenset({UFW, FIREWALLD}))

# every platform × every set of firewalls found, at the default port: the help written out whole
EXPECTED = {
    (LINUX, frozenset()): Help(PORTS),
    (LINUX, frozenset({UFW})): Help(
        f"ufw is on here. {REACH}, open sync's port and mDNS's:", (UFW_CMD,)
    ),
    (LINUX, frozenset({FIREWALLD})): Help(
        f"firewalld is on here. {REACH}, open sync's port and mDNS's:", (FIREWALLD_CMD,)
    ),
    (LINUX, frozenset({UFW, FIREWALLD})): Help(
        f"ufw and firewalld are on here. {REACH}, open sync's port and mDNS's in each:",
        (UFW_CMD, FIREWALLD_CMD),
    ),
    **{(WINDOWS, s): Help(PORTS, note=PUBLIC_NOTE) for s in SERVICE_SETS},
    **{(MACOS, s): Help(MAC) for s in SERVICE_SETS},
    **{("freebsd14", s): Help(PORTS) for s in SERVICE_SETS},
}


@pytest.mark.parametrize(("platform", "services"), list(EXPECTED))
def test_every_platform_and_firewalls_found_give_their_help_at_the_default_port(platform, services):
    assert help_for(platform, services, 22718) == EXPECTED[platform, services]


@pytest.mark.parametrize(("platform", "services"), list(EXPECTED))
@pytest.mark.parametrize("port", [1024, 40000, 49151, 65535])
def test_a_changed_port_is_named_in_place_of_the_default_and_mdns_stays_5353(
    platform, services, port
):
    want = EXPECTED[platform, services]
    got = help_for(platform, services, port)
    swap = str(port)
    assert got == Help(
        want.text.replace("22718", swap),
        tuple(c.replace("22718", swap) for c in want.commands),
        want.note,
    )
    assert "22718" not in got.text + "".join(got.commands)
    assert all("5353/udp" in c or "mdns" in c for c in got.commands)


def test_the_windows_note_says_public_to_private_and_only_windows_has_it():
    assert PUBLIC_NOTE == (
        "If your home network is marked Public, change it to Private in Windows' network settings."
    )
    notes = {p: help_for(p, frozenset(), 22718).note for p in (LINUX, WINDOWS, MACOS, "freebsd")}
    assert notes == {LINUX: "", WINDOWS: PUBLIC_NOTE, MACOS: "", "freebsd": ""}


def test_each_firewalls_command_is_a8_7s_and_any_other_has_none():
    assert command(UFW, 22718) == UFW_CMD
    assert command(FIREWALLD, 22718) == FIREWALLD_CMD
    with pytest.raises(ValueError, match="iptables"):
        command("iptables", 22718)


def test_the_line_before_sync_is_first_turned_on_is_r20_5s():
    assert FIRST_ON == (
        "Your system may ask whether to allow incoming connections. Allow them on private networks"
        " so your other computers can reach this one."
    )


@pytest.mark.parametrize("port", [22718, 40000])
def test_never_reached_says_a_firewall_may_be_blocking_both_ports(port):
    assert blocking_text(port) == (
        "No other computer has reached this one yet. A firewall may be blocking "
        f"TCP port {port} and UDP port 5353 (mDNS)."
    )


def test_a_copy_that_cant_connect_says_its_firewall_may_be_blocking_it():
    assert copy_blocking_text() == "Can't connect: a firewall there may be blocking it"


def test_the_query_is_systemctl_is_active_for_ufw_then_firewalld():
    assert QUERY == ("systemctl", "is-active", "ufw", "firewalld")


ANSWERS = ("active", "inactive", "failed", "activating", "deactivating", "reloading", "unknown", "")


@pytest.mark.parametrize(("ufw", "firewalld"), list(itertools.product(ANSWERS, ANSWERS)))
def test_every_pair_of_systemctl_answers_finds_the_active_ones(ufw, firewalld):
    on = {"active", "reloading"}
    want = {s for s, a in ((UFW, ufw), (FIREWALLD, firewalld)) if a in on}
    assert found(f"{ufw}\n{firewalld}\n") == want


@pytest.mark.parametrize(
    ("output", "want"),
    [
        (None, set()),  # systemctl missing, or it couldn't run
        ("", set()),  # a system not booted with systemd prints nothing
        ("active\n", {UFW}),  # cut short: firewalld's line missing
        ("\nactive\n", {FIREWALLD}),
        ("active", {UFW}),  # no line end
        ("active\r\nactive\r\n", {UFW, FIREWALLD}),  # CRLF
        ("  Active \n ACTIVE\n", {UFW, FIREWALLD}),  # spaces and case
        ("active\nactive\nactive\n", {UFW, FIREWALLD}),  # a line more
        ("inactive\nactive\n", {FIREWALLD}),
        ("activeish\nnot active\n", set()),
        (b"active\n", set()),  # not text
        (0, set()),
    ],
)
def test_systemctls_output_in_every_shape_it_comes_in(output, want):
    assert found(output) == want


@pytest.mark.parametrize("output", ["active\ninactive\n", "inactive\nactive\n", "active\nactive"])
def test_whats_found_reaches_the_help_whole(output):
    services = found(output)
    h = help_for(LINUX, services, 22718)
    assert h == EXPECTED[LINUX, services]
    assert len(h.commands) == len(services)


def test_the_help_only_says_what_to_do_and_runs_nothing():
    """MusiKata never changes the firewall itself (R20.5): the module has nothing that could."""
    assert not {"subprocess", "os", "shutil", "ctypes"} & set(vars(firewall))
    assert all(isinstance(c, str) for c in help_for(LINUX, {UFW, FIREWALLD}, 22718).commands)
