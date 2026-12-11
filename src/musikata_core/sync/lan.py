"""The local network as sync sees it (A8.5): which of this computer's addresses the announcement
carries, and whether the network is one the system calls Public. Plain functions over what the
edge gathered (`net`: the interfaces and their addresses, which ones carry the default route, what
the system said of the network), so every case is tested without a network.

    chosen = announced(interfaces, routed)   # ["192.168.1.20", "fd12::5"]
    routed = linux_routes(proc_route, proc_ipv6_route)   # {"wlan0"}
    public = windows_public(output, routed_index)        # Verdict(True, "…")

**What is announced** (owner's decision, Dec 11): only addresses on the local network, private
IPv4 (10/8, 172.16/12, 192.168/16) and IPv6's unique local ones (fd00::/8), on the interfaces that
carry the default route; never link-local, never an interface without the default route (a
container's or a VM's bridge, a second network card), never a VPN's or a carrier's range
(100.64/10, which is neither private range), and never an interface named as a bridge, a tunnel or
a VPN is (docker0, br-…, virbr…, vEthernet (…), veth…, vmnet…, vboxnet…, tun…, tap…, wg…, utun…,
ppp…, tailscale…, zt…), even one a full-tunnel VPN gave the default route. A copy over a VPN is
reached with Add by address.

**The default route** comes from the system: Linux's `/proc/net/route` and `/proc/net/ipv6_route`
(the routes to 0.0.0.0/0 and ::/0, by interface name); macOS's `route -n get default` (and
`-inet6`), its `interface:` line; Windows' `GetBestInterface` towards a public address (no packet
is sent), an interface index matched to the adapter's.

**A Public network** (owner's decision, Dec 11): where the system says the network is Public, this
computer doesn't announce itself (it still browses: finding others from here harms nothing).
Windows: the network category of the default route's connection, from PowerShell's
`Get-NetConnectionProfile` (one line per connection: its interface index and its category); its
profile Public is Public, Private or DomainAuthenticated isn't; no profile for that interface, any
connected one's Public counts. Linux: the firewalld zone of the default route's device, as
NetworkManager's connection names it (`connection.zone`), or, when it names none, as firewalld
says (`firewall-cmd --get-zone-of-interface`): "public" is Public, another zone isn't, nothing
known is unknown. macOS has no such category: unknown, and announcing goes on as decided above.
An unknown answer never stops the announcement."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

_PRIVATE = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fd00::/8")
)
_VIRTUAL = re.compile(
    r"(?i)^(docker|br-|virbr|vethernet|veth|vmnet|vboxnet|lxcbr|lxdbr|cni|flannel|podman|tun|tap|"
    r"wg|utun|ppp|tailscale|zt|ipsec|gpd|vpn)"
)


@dataclass(frozen=True)
class Interface:
    """A network interface as the edge found it: its name (Windows' friendly name beside it), its
    index, and its addresses (IPv6 ones may carry their scope, `%eth0`)."""

    name: str
    addresses: tuple[str, ...]
    index: int | None = None
    nice_name: str = ""


def virtual(interface: Interface) -> bool:
    """Whether its name is a bridge's, a tunnel's or a VPN's."""
    return any(_VIRTUAL.match(n) for n in (interface.name, interface.nice_name) if n)


def local(address: str) -> bool:
    """Whether an address is on a local network as the announcement means it: a private IPv4
    address or an IPv6 unique local one; never link-local, loopback or anything else."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    return any(ip in n for n in _PRIVATE if n.version == ip.version)


def announced(interfaces: Iterable[Interface], routed: Iterable[str | int]) -> list[str]:
    """The addresses the announcement carries: the local ones (`local`) of the interfaces that
    carry the default route (`routed`: their names or indexes) and aren't bridges, tunnels or VPNs,
    each once, in the order found."""
    keys = set(routed)
    out: list[str] = []
    for i in interfaces:
        if i.name not in keys and (i.index is None or i.index not in keys):
            continue
        if virtual(i):
            continue
        for a in i.addresses:
            bare = a.split("%")[0]
            if local(bare) and bare not in out:
                out.append(bare)
    return out


# ---------- the default route


def linux_routes(route: str | None, ipv6_route: str | None) -> set[str]:
    """The interfaces of Linux's default routes: `/proc/net/route`'s lines whose destination and
    mask are 0 (a header first), and `/proc/net/ipv6_route`'s whose destination is :: with a
    prefix of 0 (the interface last). Anything else, cut short or missing, gives nothing."""
    found: set[str] = set()
    for line in (route or "").splitlines()[1:]:
        f = line.split()
        if len(f) >= 8 and f[1] == "00000000" and f[7] == "00000000" and f[0] != "lo":
            found.add(f[0])
    for line in (ipv6_route or "").splitlines():
        f = line.split()
        if len(f) == 10 and f[0] == "0" * 32 and f[1] == "00" and f[9] != "lo":
            found.add(f[9])
    return found


def macos_route(output: str | None) -> set[str]:
    """The interface of `route -n get default`'s answer (its `interface: en0` line)."""
    for line in (output or "").splitlines():
        key, _, value = line.strip().partition(":")
        if key.strip() == "interface" and value.strip():
            return {value.strip()}
    return set()


# ---------- a Public network


@dataclass(frozen=True)
class Verdict:
    """Whether the network is Public: True, False, or None when the system didn't say; and why,
    for the Sync page and the log."""

    public: bool | None
    reason: str = ""


UNKNOWN = Verdict(None, "the system doesn't say whether this network is Public")


def windows_public(output: str | None, routed: Iterable[int | str] = ()) -> Verdict:
    """From `Get-NetConnectionProfile`'s lines, "<interface index> <category>": the default
    route's connection's category, else Public when any connection is."""
    profiles: dict[str, str] = {}
    for line in (output or "").splitlines():
        f = line.split()
        if len(f) == 2:
            profiles[f[0]] = f[1].lower()
    if not profiles:
        return UNKNOWN
    keys = {str(r) for r in routed}
    chosen = [c for i, c in profiles.items() if i in keys] or list(profiles.values())
    if "public" in chosen:
        return Verdict(True, "Windows has this network marked Public")
    if all(c in ("private", "domainauthenticated") for c in chosen):
        return Verdict(False, "Windows has this network marked Private")
    return UNKNOWN


def linux_public(zone: str | None) -> Verdict:
    """From the firewalld zone of the default route's device (NetworkManager's, or firewalld's
    own answer): "public" is Public, another zone isn't, none is unknown."""
    z = (zone or "").strip().lower()
    if not z or "\n" in z or " " in z:
        return UNKNOWN
    if z == "public":
        return Verdict(True, "this network is in firewalld's public zone")
    return Verdict(False, f"this network is in firewalld's {z} zone")


def nmcli_connection(output: str | None, device: str) -> str | None:
    """The connection NetworkManager has on a device, from `nmcli -t -f DEVICE,CONNECTION device`'s
    lines ("wlan0:Home Wi-Fi", colons in a name escaped as `\\:`); None when it has none."""
    for line in (output or "").splitlines():
        parts = re.split(r"(?<!\\):", line.strip(), maxsplit=1)
        if len(parts) == 2 and parts[0] == device and parts[1] not in ("", "--"):
            return parts[1].replace("\\:", ":")
    return None


def is_public(platform: str, answers: Mapping[str, str | None]) -> Verdict:
    """The verdict for this platform (`sys.platform`) from what the edge asked: Windows' profiles
    (`profiles`, `routed`), Linux's zone (`zone`); macOS and others, unknown."""
    if platform == "win32":
        routed = [r for r in (answers.get("routed") or "").split(",") if r]
        return windows_public(answers.get("profiles"), routed)
    if platform.startswith("linux"):
        return linux_public(answers.get("zone"))
    return UNKNOWN
