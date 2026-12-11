"""The local network as sync sees it (src/musikata_core/sync/lan.py; A8.5, owner's decisions of
Dec 11): which addresses the announcement carries, for every kind of interface and address and
every default route; the default route read from Linux's /proc tables and macOS's `route`; and
whether the network is Public, from Windows' connection profiles and Linux's firewalld zone, in
every shape their tools answer in, failing included.

Why: the announcement goes to everyone on the network. An address of a VPN, a container's bridge
or a carrier's range in it tells strangers where this computer is elsewhere, and an announcement
on a network the system calls Public is one the person said not to trust (testing.md, "Shapes":
`sync.lan`)."""

import itertools

import pytest

from musikata_core.sync import lan
from musikata_core.sync.lan import Interface, Verdict

WIFI = Interface("wlan0", ("192.168.1.20", "fe80::1%wlan0", "fd12:3456::20", "2001:db8::20"), 3)
ETH = Interface("eth0", ("10.0.0.5", "172.16.4.4"), 2)
DOCKER = Interface("docker0", ("172.17.0.1",), 4)
BRIDGE = Interface("br-1a2b3c", ("172.18.0.1",), 5)
VIRBR = Interface("virbr0", ("192.168.122.1",), 6)
WSL = Interface("{GUID-1}", ("172.20.0.1",), 7, "vEthernet (WSL)")
TUN = Interface("tun0", ("10.8.0.2",), 8)
WG = Interface("wg0", ("10.9.0.2",), 9)
UTUN = Interface("utun3", ("fd00:aaaa::3",), 10)
TAILSCALE = Interface("tailscale0", ("100.101.102.103", "fd7a:115c:a1e0::1"), 11)
CGNAT = Interface("wwan0", ("100.64.3.4",), 12)
LO = Interface("lo", ("127.0.0.1", "::1"), 1)
PUBLIC_V4 = Interface("enp1s0", ("203.0.113.9",), 13)
LINK_LOCAL = Interface("eth1", ("169.254.7.7", "fe80::9"), 14)
WINDOWS = Interface("{GUID-2}", ("192.168.1.40",), 15, "Wi-Fi")
ALL = [WIFI, ETH, DOCKER, BRIDGE, VIRBR, WSL, TUN, WG, UTUN, TAILSCALE, CGNAT, LO, PUBLIC_V4,
       LINK_LOCAL, WINDOWS]  # fmt: skip


@pytest.mark.parametrize(
    "routed, want",
    [
        ({"wlan0"}, ["192.168.1.20", "fd12:3456::20"]),
        ({"eth0"}, ["10.0.0.5", "172.16.4.4"]),
        ({"wlan0", "eth0"}, ["192.168.1.20", "fd12:3456::20", "10.0.0.5", "172.16.4.4"]),
        ({15}, ["192.168.1.40"]),  # Windows: by index
        ({"docker0"}, []),
        ({"br-1a2b3c"}, []),
        ({"virbr0"}, []),
        ({7}, []),  # vEthernet (WSL), by its friendly name
        ({"tun0"}, []),  # a full-tunnel VPN given the default route
        ({"wg0"}, []),
        ({"utun3"}, []),
        ({"tailscale0"}, []),
        ({"wwan0"}, []),  # a carrier's range (CGNAT) is no private one
        ({"lo"}, []),
        ({"enp1s0"}, []),  # a public address
        ({"eth1"}, []),  # link-local alone
        (set(), []),  # no default route: nothing
    ],
)
def test_only_local_addresses_on_the_default_routes_interfaces_are_announced(routed, want):
    assert lan.announced(ALL, routed) == want


def test_an_address_on_two_interfaces_is_announced_once_without_its_scope():
    a = Interface("eth0", ("192.168.1.20", "fd00::1%eth0"))
    b = Interface("eth1", ("192.168.1.20",))
    assert lan.announced([a, b], {"eth0", "eth1"}) == ["192.168.1.20", "fd00::1"]


def test_any_interfaces_and_routes_give_only_local_addresses_of_routed_real_interfaces():
    """Every subset of the interfaces above, each routed or not: never an address but a private
    or unique local one, never one of an interface not routed or virtual."""
    for n in range(4):
        for routed in itertools.combinations([i.name for i in ALL] + [15, 7], n):
            got = lan.announced(ALL, set(routed))
            assert all(lan.local(a) for a in got)
            owners = [i for i in ALL if i.name in routed or i.index in routed]
            assert all(any(a in i.addresses for i in owners if not lan.virtual(i)) for a in got)


@pytest.mark.parametrize(
    "address, is_local",
    [("10.1.2.3", True), ("172.31.255.255", True), ("172.32.0.1", False), ("192.168.0.1", True),
     ("100.64.0.1", False), ("169.254.1.1", False), ("127.0.0.1", False), ("8.8.8.8", False),
     ("fd00::1", True), ("fdff:ffff::1%en0", True), ("fc00::1", False), ("fe80::1", False),
     ("::1", False), ("2001:db8::1", False), ("not an address", False), ("", False)],
)  # fmt: skip
def test_local_is_a_private_ipv4_or_a_unique_local_ipv6(address, is_local):
    assert lan.local(address) is is_local


# ---------- the default route

ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0
wlan0\t0001A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0
docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
"""
_Z = "0" * 32
IPV6_ROUTE = "".join(
    f"{dest} {plen} {_Z} 00 {hop} {metric} 00000001 00000000 {flags} {dev}\n"
    for dest, plen, hop, metric, flags, dev in (
        (_Z, "00", "fe80" + "0" * 27 + "1", "00000400", "00000003", "eth0"),
        ("fe80" + "0" * 28, "40", _Z, "00000100", "00000001", "wlan0"),
        (_Z, "00", _Z, "ffffffff", "00200200", "lo"),
    )
)


@pytest.mark.parametrize(
    "route, ipv6, want",
    [
        (ROUTE, IPV6_ROUTE, {"wlan0", "eth0"}),
        (ROUTE, None, {"wlan0"}),
        (None, IPV6_ROUTE, {"eth0"}),
        (ROUTE.splitlines()[0], "", set()),  # a header alone: no default route
        ("", "", set()),
        (None, None, set()),
        ("Iface\tDestination\nwlan0\t00000000\n", "00 00 eth0\n", set()),  # cut short
        ("Iface\nlo\t00000000\t0\t0\t0\t0\t0\t00000000\n", "", set()),
        ("garbage\n\x00\xff\n", "garbage", set()),
    ],
)
def test_linux_default_routes_are_read_from_proc_in_every_shape(route, ipv6, want):
    assert lan.linux_routes(route, ipv6) == want


@pytest.mark.parametrize(
    "output, want",
    [
        ("   route to: default\ndestination: default\n       mask: default\n    gateway: "
         "192.168.1.1\n  interface: en0\n      flags: <UP,GATEWAY,DONE,STATIC>\n", {"en0"}),
        ("route: writing to routing socket: not in table\n", set()),
        ("  interface: \n", set()),
        ("", set()),
        (None, set()),
    ],
)  # fmt: skip
def test_macos_default_route_is_its_interface_line(output, want):
    assert lan.macos_route(output) == want


# ---------- a Public network


@pytest.mark.parametrize(
    "output, routed, public",
    [
        ("12 Public\n", [12], True),
        ("12 Private\n", [12], False),
        ("12 DomainAuthenticated\n", [12], False),
        ("12 Private\r\n7 Public\r\n", [12], False),  # the default route's connection decides
        ("12 Private\n7 Public\n", [7], True),
        ("12 Private\n7 Public\n", [], True),  # its own unknown: any Public counts
        ("12 Private\n7 Public\n", [99], True),
        ("12 Private\n", [99], False),
        ("12 Something\n", [12], None),
        ("", [12], None),
        (None, [12], None),
        ("Get-NetConnectionProfile : not recognized\n", [12], None),
        ("12 PUBLIC\n", ["12"], True),
    ],
)
def test_windows_public_is_the_default_routes_connection_category(output, routed, public):
    verdict = lan.windows_public(output, routed)
    assert verdict.public is public
    assert (
        verdict.reason
        == {
            True: "Windows has this network marked Public",
            False: "Windows has this network marked Private",
            None: lan.UNKNOWN.reason,
        }[public]
    )


@pytest.mark.parametrize(
    "zone, public",
    [("public", True), ("Public\n", True), ("home", False), ("FedoraWorkstation", False),
     ("trusted", False), ("", None), ("  ", None), (None, None), ("no zone\n", None),
     ("public\nhome", None)],
)  # fmt: skip
def test_linux_public_is_firewalld_s_public_zone(zone, public):
    assert lan.linux_public(zone).public is public


@pytest.mark.parametrize(
    "output, device, connection",
    [
        ("wlan0:Home Wi-Fi\neth0:--\nlo:lo\n", "wlan0", "Home Wi-Fi"),
        ("wlan0:Home Wi-Fi\neth0:--\n", "eth0", None),
        ("wlan0:Caf\\:e Wi-Fi\n", "wlan0", "Caf:e Wi-Fi"),
        ("wlan0:\n", "wlan0", None),
        ("", "wlan0", None),
        (None, "wlan0", None),
        ("wlan0 Home\n", "wlan0", None),
    ],
)
def test_networkmanagers_connection_on_a_device(output, device, connection):
    assert lan.nmcli_connection(output, device) == connection


@pytest.mark.parametrize(
    "platform, answers, public",
    [
        ("win32", {"profiles": "3 Public\n", "routed": "3"}, True),
        ("win32", {"profiles": "3 Private\n", "routed": "3,4"}, False),
        ("win32", {"profiles": None, "routed": ""}, None),
        ("win32", {}, None),
        ("linux", {"zone": "public"}, True),
        ("linux", {"zone": "home"}, False),
        ("linux", {"zone": None}, None),
        ("linux", {}, None),
        ("darwin", {"zone": "public", "profiles": "3 Public"}, None),
        ("freebsd14", {}, None),
    ],
)
def test_each_platform_answers_public_private_or_unknown(platform, answers, public):
    assert lan.is_public(platform, answers).public is public


def test_unknown_says_why():
    assert Verdict(None, "the system doesn't say whether this network is Public") == lan.UNKNOWN
