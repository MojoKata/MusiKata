"""The firewall help (A8.7, R20.5): its text from the platform, the firewalls found and the port, as
plain functions; MusiKata never changes a firewall itself. The edge asks `systemctl` (`QUERY`) on
Linux and passes what it printed to `found`; nothing here runs it.

    services = found(output)             # frozenset({"ufw"}), from "active\\ninactive\\n"
    h = help_for("linux", services, 22718)
    h.text                               # "ufw is on here. If your other computers can't …"
    h.commands                           # ("sudo ufw allow 22718/tcp && sudo ufw allow 5353/udp",)

Linux names its firewall's command, to copy (ufw's, firewalld's, each when both are on), or the
two ports to open when neither is; Windows names the two ports and adds that a home network marked
Public should be made Private; macOS's firewall allows apps, not ports, so it says where to allow
this one. Other systems name the ports."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

LINUX, WINDOWS, MACOS = "linux", "win32", "darwin"  # as sys.platform says them
UFW, FIREWALLD = "ufw", "firewalld"
SERVICES = (UFW, FIREWALLD)
QUERY = ("systemctl", "is-active", *SERVICES)  # prints a line per service, in this order
MDNS_PORT = 5353  # UDP
_ACTIVE = frozenset({"active", "reloading"})

FIRST_ON = (
    "Your system may ask whether MusiKata can accept connections. Allow it on private networks so "
    "your other computers can reach this one."
)  # R20.5's line before sync is first turned on
PUBLIC_NOTE = (
    "If your home network is marked Public, change it to Private in Windows' network settings."
)
_REACH = "If your other computers can't reach this one"


@dataclass(frozen=True)
class Help:
    """The help's words, the commands to copy (each in a box of its own), and Windows' note."""

    text: str
    commands: tuple[str, ...] = ()
    note: str = ""


def found(output: str | None) -> frozenset[str]:
    """The firewalls active, from what `QUERY` printed: a line per service, in `SERVICES`' order,
    "active" (or "reloading") for one that is on. None (systemctl missing, or it couldn't run),
    lines missing, blank or of other words, and a service another answer names, count as off."""
    if not isinstance(output, str):
        return frozenset()
    lines = [line.strip().lower() for line in output.splitlines()]
    return frozenset(s for s, answer in zip(SERVICES, lines, strict=False) if answer in _ACTIVE)


def command(service: str, port: int) -> str:
    """The command that opens sync's port and mDNS's in this firewall (A8.7)."""
    if service == UFW:
        return f"sudo ufw allow {port}/tcp && sudo ufw allow {MDNS_PORT}/udp"
    if service == FIREWALLD:
        return (
            f"sudo firewall-cmd --permanent --add-port={port}/tcp --add-service=mdns"
            " && sudo firewall-cmd --reload"
        )
    raise ValueError(f"no command for {service!r}")


def ports_text(port: int) -> str:
    """The two ports by name: "TCP port 22718 and UDP port 5353 (mDNS)"."""
    return f"TCP port {port} and UDP port {MDNS_PORT} (mDNS)"


def help_for(platform: str, services: Collection[str], port: int) -> Help:
    """The help for this platform (`sys.platform`), the firewalls found on Linux and the port."""
    if platform.startswith(LINUX):
        on = [s for s in SERVICES if s in services]
        if on:
            names = " and ".join(on)
            verb = "is" if len(on) == 1 else "are"
            each = "" if len(on) == 1 else " in each"
            text = f"{names} {verb} on here. {_REACH}, open sync's port and mDNS's{each}:"
            return Help(text, tuple(command(s, port) for s in on))
    if platform == MACOS:
        return Help(
            f"{_REACH}, allow incoming connections for this app in System Settings › Network ›"
            " Firewall › Options."
        )
    text = f"{_REACH}, allow {ports_text(port)} in your firewall."
    return Help(text, note=PUBLIC_NOTE if platform == WINDOWS else "")


def blocking_text(port: int) -> str:
    """The Sync page's line while this computer has never been reached (R20.5)."""
    return (
        "No other computer has reached this one yet. A firewall may be blocking "
        f"{ports_text(port)}."
    )


def copy_blocking_text() -> str:
    """A paired copy's line when it can't be connected to (R20.5): the firewall is its."""
    return "Can't connect: a firewall there may be blocking it"
