"""Names across filesystems (A8.15, R20.17): what a folder allows, the strictest rule over every
copy, the key two paths are one name under, the clashes and their listings, Rename everywhere,
and the probe, on a filesystem in memory of each kind and on this computer's own."""

import dataclasses
import errno
import itertools
import os
import sys
import unicodedata

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from syncsim import PATHS as SIM_PATHS
from syncsim import Sim, case_blind, computer_id, digest, log_id, song_file

from musikata_core.sync import listings, merge, names
from musikata_core.sync import log as logs
from musikata_core.sync.names import (
    CASE,
    CHARACTER,
    DEVICE,
    INVALID,
    LINUX,
    LONG,
    MACOS,
    PATH,
    STRICTEST,
    TRAILING,
    WINDOWS_NTFS,
    Rule,
)

T = 1_765_000_000_000
NFD = "Cafe\u0301"  # Café as macOS's HFS+ names it
NFC = "Caf\u00e9"
APFS = Rule(case=False, name_bytes=255, forms=True)  # macOS's default: keeps forms, opens either
EXFAT = Rule(case=False, chars=frozenset(names.WINDOWS), controls=True, trailing=True,
             name_units=255)  # fmt: skip
LINUX_CASEFOLD = Rule(case=False, name_bytes=255)  # ext4 with casefold folders
KINDS = {"linux": LINUX, "macos": MACOS, "apfs": APFS, "windows": WINDOWS_NTFS, "exfat": EXFAT}


# ---------- a path under the root


@pytest.mark.parametrize(
    "path",
    ["", "/abs.flac", "a//b.flac", "a/./b.flac", "a/../b.flac", "..", "a/", "C:/x.flac",
     "c:x.flac", "a\\b.flac", "a\0b.flac", ".musikata/x", ".MusiKata/x", ".musikata. /x",
     ".musikata"],
)  # fmt: skip
def test_a_path_not_under_the_root_on_some_system_is_a_problem(path):
    """A8.15: `..`, absolute, a drive, a backslash, a NUL and the root's `.musikata` in any case
    and with Windows' dropped dots and spaces: never a path under the root, for the merge and the
    plan alike."""
    assert names.problem(path) is not None
    with pytest.raises(merge._Bad):
        merge._path({"path": path}, "path")


@pytest.mark.parametrize(
    "path", ["a.flac", "AC:DC/x.flac", "CON/x.flac", "x./y .flac", ".musikata2/x", "a/.musikata"]
)
def test_a_path_any_system_could_hold_is_one_whatever_a_copy_refuses(path):
    """Characters, device names and trailing dots are the rule's to refuse, per cluster: a path
    under the root still, which the merge lands."""
    assert names.problem(path) is None
    assert merge._path({"path": path}, "path") == path


# ---------- what one folder refuses


WINDOWS_TABLE = [
    *((f"a{c}b.flac", CHARACTER) for c in '\\:*?"<>|' if c != "\\"),
    *((f"a{chr(c)}b.flac", CHARACTER) for c in (1, 9, 10, 27, 31)),
    ("a\x7fb.flac", None),
    *((n, DEVICE) for n in ("CON", "con", "aux.mp3", "COM1", "nul.txt", "LPT9", "Con .flac",
                            "prn.tar.gz", "COM\u00b9")),
    *((n, None) for n in ("CONSOLE", "COM10", "LPT0", "nul_.txt", "xcon", "AUXILIARY.mp3")),
    *((n, TRAILING) for n in ("x.", "x ", "x. ", "Folder./y.flac", "Folder /y.flac", "...")),
    *((n, None) for n in (" x", ".x", "x.y", "a b.flac")),
]  # fmt: skip


@pytest.mark.parametrize(("path", "why"), WINDOWS_TABLE)
def test_windows_refuses_its_marks_control_characters_devices_and_trailing_dots(path, why):
    """R20.17, R12.1.1: Windows' refused characters and control characters, device names against
    names that only start so (CONSOLE, COM10), trailing dots and spaces in any part; Linux takes
    them all."""
    assert WINDOWS_NTFS.refuses(path) == why
    assert LINUX.refuses(path) is None


@pytest.mark.parametrize(
    ("rule", "part", "why"),
    [
        (LINUX, "a" * 255, None), (LINUX, "a" * 256, LONG),
        (LINUX, "\u4e2d" * 85, None), (LINUX, "\u4e2d" * 86, LONG),  # three bytes each
        (LINUX, "\U0001d11e" * 63, None), (LINUX, "\U0001d11e" * 64, LONG),  # four bytes each
        (WINDOWS_NTFS, "\u4e2d" * 255, None), (WINDOWS_NTFS, "\u4e2d" * 256, LONG),
        (WINDOWS_NTFS, "\U0001d11e" * 127, None), (WINDOWS_NTFS, "\U0001d11e" * 128, LONG),
        (MACOS, "\u00e9" * 255, LONG), (MACOS, "\u00e9" * 127, None),  # NFD: two units each
        (LINUX, "\u00e9" * 127, None), (Rule(nfd_bytes=255), "\u00e9" * 127, LONG),
    ],
)  # fmt: skip
def test_names_of_255_bytes_with_three_and_four_byte_characters(rule, part, why):
    """R20.17: a name's length in UTF-8 bytes (Linux's, APFS's) or UTF-16 units (NTFS's, HFS+'s),
    measured as the folder keeps it (NFD's longer)."""
    assert rule.refuses(f"Folder/{part}") == why


def test_paths_past_windows_260_are_refused_on_the_copy_whose_root_leaves_less():
    """R20.17: a whole path past `path_units` (Windows' 260 less its root's own path)."""
    rule = Rule(path_units=200)
    assert rule.refuses("a/" * 99 + "bb") is None
    assert rule.refuses("a/" * 99 + "bbb") == PATH
    assert Rule(path_units=9).refuses(f"x/{NFD}abc") is None  # as written: NFC
    assert Rule(path_units=8).refuses(f"x/{NFD}abc") == PATH


def test_the_key_folds_case_unless_every_copy_tells_it_apart_and_is_always_one_form():
    assert LINUX.key("ABBA/x.flac") != LINUX.key("Abba/x.flac")
    assert STRICTEST.key("ABBA/x.flac") == STRICTEST.key("Abba/x.flac")
    assert LINUX.key(NFD) == LINUX.key(NFC) == NFC
    assert LINUX.held(NFD) != LINUX.held(NFC)  # two files on ext4
    assert MACOS.held(NFD) == MACOS.held(NFC) and APFS.held(NFD) == APFS.held(NFC)
    assert MACOS.stored(NFC) == NFD and APFS.stored(NFD) == NFD and LINUX.stored(NFD) == NFD
    assert Rule(form="NFC").stored(NFD) == NFC


@given(st.text(max_size=40))
@example("\u0130")
@example("\u00df")
@example("\u01c5")
@example("\u0345")
def test_the_strictest_key_is_merges_name_key(path):
    """The plan's key and the merge's agree under the fixed rule: one key for any name."""
    assert STRICTEST.key(path) == merge.name_key(path)


# ---------- the strictest rule, a table over every set of filesystems


@pytest.mark.parametrize(
    "kinds",
    [c for n in range(1, len(KINDS) + 1) for c in itertools.combinations(sorted(KINDS), n)],
)
def test_the_strictest_rule_over_any_set_of_filesystems(kinds):
    """A8.15: case set aside if any sets it aside, every refused character, devices and trailing
    dots if any refuses them, the shortest lengths, NFD measured if any keeps it; a path any of
    them refuses refused, one all take taken."""
    rules = [KINDS[k] for k in kinds]
    out = names.strictest(rules)
    assert out.case == all(r.case for r in rules)
    assert out.chars == frozenset().union(*(r.chars for r in rules))
    assert out.devices == any(r.devices for r in rules)
    assert out.trailing == any(r.trailing for r in rules)
    assert out.name_bytes == min((r.name_bytes for r in rules if r.name_bytes), default=None)
    assert out.name_units == min((r.name_units for r in rules if r.name_units), default=None)
    assert out.nfd_units == min((r.nfd_units for r in rules if r.nfd_units), default=None)
    assert out.form == ("NFD" if "macos" in kinds else "")
    for path in [
        "Abba/x.flac",
        "AC:DC/x.flac",
        "CON.flac",
        "x./y",
        "\u00e9" * 127,
        "a" * 256,
        "\u00e9" * 128,
        "\u4e2d" * 86,
    ]:
        assert (out.refuses(path) is None) == all(r.refuses(path) is None for r in rules)


def test_the_strictest_of_none_allows_all_and_of_one_is_itself():
    assert names.strictest([]) == Rule()
    for rule in KINDS.values():
        assert names.strictest([rule]) == rule
    assert names.strictest([STRICTEST, LINUX]) == STRICTEST


# ---------- names, a property: never two files a copy holds apart as one, every name valid


NAME_CHARS = st.sampled_from(
    list("abAB.-_ ") + list(names.WINDOWS.replace("\\", "")) + ["\x01", "\u00e9", "\u00c9",
    "e\u0301", "\u00df", "\u4e2d", "\U0001d11e", "\u0131", "I"]
)  # fmt: skip
PARTS = (
    st.lists(NAME_CHARS, min_size=1, max_size=12)
    .map("".join)
    .filter(lambda p: p not in (".", ".."))
)
PATHS = st.lists(PARTS, min_size=1, max_size=3).map("/".join)
RULES = st.builds(
    Rule,
    case=st.booleans(),
    chars=st.frozensets(st.sampled_from(names.WINDOWS)),
    controls=st.booleans(),
    devices=st.booleans(),
    trailing=st.booleans(),
    name_bytes=st.none() | st.integers(16, 255),
    name_units=st.none() | st.integers(16, 255),
    nfd_bytes=st.none() | st.integers(16, 255),
    nfd_units=st.none() | st.integers(16, 255),
    path_units=st.none() | st.integers(40, 300),
    form=st.sampled_from(["", "NFC", "NFD"]),
    forms=st.booleans(),
)


def _variants(path):
    return {path, path.upper(), path.lower(), path.casefold(), path.title(),
            unicodedata.normalize("NFD", path), unicodedata.normalize("NFC", path)}  # fmt: skip


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(RULES, min_size=1, max_size=4), PATHS)
def test_a_name_key_never_splits_what_a_copy_holds_as_one_file(rules, path):
    """Any members and any name: two names one copy holds as one file (case or form) have one key
    under the strictest rule, so no write ever lands on a file a copy holds under another
    name."""
    rule = names.strictest(rules)
    for other in _variants(path):
        if any(r.held(path) == r.held(other) for r in rules):
            assert rule.key(path) == rule.key(other)


@given(st.lists(RULES, min_size=1, max_size=4), PATHS, PATHS)
def test_a_name_key_never_joins_what_every_copy_keeps_apart(rules, a, b):
    """And two names every copy keeps apart (other than in Unicode form, always one name) have two
    keys: case twins live side by side when every copy tells them apart."""
    rule = names.strictest(rules)
    if names.nfc(a) != names.nfc(b) and all(r.held(a) != r.held(b) for r in rules):
        assert rule.key(a) != rule.key(b) or not all(r.case for r in rules)


@given(st.lists(RULES, min_size=1, max_size=4), PATHS)
def test_every_name_the_strictest_rule_takes_every_copy_can_make(rules, path):
    rule = names.strictest(rules)
    if rule.refuses(path) is None:
        assert all(r.refuses(path) is None for r in rules)


# ---------- `allow` entries and each member's rule


def allow(log, n, computer, time, *changes):
    prev = logs.NONE if n == 1 else "0" * 63 + "1"
    return logs.make(log, n, prev, computer, T + time, {}, logs.ALLOW, "Folder allows", changes)


A, B, C = computer_id(1), computer_id(2), computer_id(3)


def test_an_allow_change_round_trips_each_filesystem():
    for rule in (*KINDS.values(), Rule(path_units=180), Rule(form="NFC")):
        assert names.rule_from(names.allow_change(rule)) == rule


@pytest.mark.parametrize(
    "change",
    [None, [], "x", {"folder": 3}, {"case": "yes"}, {"name_bytes": 0}, {"name_bytes": True},
     {"name_units": 70_000}, {"path_units": "260"}, {"chars": 7}],
)  # fmt: skip
def test_an_allow_change_not_of_its_shape_is_none(change):
    assert names.rule_from(change) is None


def test_what_an_allow_change_doesnt_say_is_read_as_the_strictest():
    """A field missing (an older or broken writer), or a form this version doesn't know: never
    taken as allowed."""
    assert names.rule_from({}) == STRICTEST
    said = {"case": True, "form": "NFKC", "name_units": 100, "extra": 1}
    assert names.rule_from(said) == dataclasses.replace(
        STRICTEST, case=True, name_units=None, nfd_units=100
    )  # a folder keeping NFD measures in NFD
    assert names.rule_from(said | {"form": ""}) == dataclasses.replace(
        STRICTEST, case=True, name_units=100, nfd_units=None, form=""
    )


def test_each_members_latest_allow_counts_and_a_member_with_none_is_the_strictest():
    """A8.15: each member's latest `allow` (by time), its folders' strictest; a member with none
    yet counts as STRICTEST, so a write waits for its word; another computer's passed by."""
    entries = [
        allow(log_id(1), 1, A, 10, names.allow_change(WINDOWS_NTFS)),
        allow(log_id(1), 2, A, 20, names.allow_change(LINUX)),  # A's latest: Linux now
        allow(log_id(2), 1, B, 5, names.allow_change(MACOS)),
        allow(log_id(4), 1, computer_id(4), 5, names.allow_change(WINDOWS_NTFS)),  # not a member
        allow(log_id(2), 2, B, 1, names.allow_change(LINUX)),  # older than B's other
    ]
    rules = names.member_rules(reversed(entries), {A, B, C})
    assert rules == {A: LINUX, B: MACOS, C: STRICTEST}
    assert names.rule_of(entries, {A, B}) == names.strictest([LINUX, MACOS])
    assert names.rule_of(entries, {A}, own=EXFAT) == names.strictest([LINUX, EXFAT])


def test_a_linked_folder_on_another_filesystem_makes_its_copys_rule_stricter():
    """R20.17: a copy's `allow` names its root and each linked folder; the copy's rule is their
    strictest (an exFAT drive linked into an ext4 root sets case aside for the cluster)."""
    e = allow(log_id(1), 1, A, 0, names.allow_change(LINUX), names.allow_change(EXFAT, "Archive"))
    assert names.member_rules([e], {A}) == {A: names.strictest([LINUX, EXFAT])}
    assert not names.rule_of([e], {A}).case


def test_an_allow_entry_with_no_change_of_its_shape_is_passed_by():
    entries = [
        allow(log_id(1), 1, A, 0, names.allow_change(LINUX)),
        allow(log_id(1), 2, A, 10, {"case": "maybe"}),
    ]
    assert names.member_rules(entries, {A}) == {A: LINUX}


# ---------- clashes and their listings


def files_of(*paths):
    return {p: i for i, p in enumerate(paths)}


def test_case_twins_live_side_by_side_only_when_every_copy_tells_them_apart():
    """R20.17: `ABBA/` and `Abba/` in one cluster of folders that tell case apart and folders that
    don't: side by side under the first, the later spelling clashing under the second; the same
    for two files one but for case."""
    files = files_of("ABBA/a.flac", "Abba/b.flac", "x/One.flac", "x/ONE.flac")
    assert names.clashes(files, names.strictest([LINUX, LINUX])) == {}
    assert names.clashes(files, names.strictest([LINUX, MACOS])) == {
        "Abba/b.flac": CASE, "x/ONE.flac": CASE,
    }  # fmt: skip


def test_the_earliest_file_keeps_its_folders_spelling_whatever_the_paths_order():
    files = {"abba/z.flac": 1, "ABBA/a.flac": 9, "Abba/q/r.flac": 5}
    assert names.clashes(files, MACOS) == {"ABBA/a.flac": CASE, "Abba/q/r.flac": CASE}


def test_a_file_and_a_folder_of_one_name_clash():
    files = files_of("Live", "live/x.flac", "Studio/x.flac", "STUDIO", "Studio")
    assert names.clashes(files, MACOS) == {"live/x.flac": CASE, "STUDIO": CASE, "Studio": CASE}
    assert names.clashes(files, LINUX) == {"Studio": CASE}  # a file where a folder is


def test_names_in_nfc_and_nfd_on_one_copy_are_one_name_on_every_copy():
    """R20.17: paths are compared in one form; a copy holding one in each (Linux, names from a
    Mac) has the later clash, whatever the cluster."""
    files = {f"{NFC}/a.flac": 1, f"{NFD}/b.flac": 2, f"{NFD}/a.flac": 3}
    assert names.clashes(files, LINUX) == {f"{NFD}/a.flac": CASE}


def test_a_name_the_rule_refuses_clashes_with_why_and_one_not_a_path_is_invalid():
    files = files_of("AC:DC/x.flac", "CON.flac", "x./y.flac", "a" * 256, "../x", "ok.flac")
    assert names.clashes(files, names.strictest([LINUX, WINDOWS_NTFS])) == {
        "AC:DC/x.flac": CHARACTER, "CON.flac": DEVICE, "x./y.flac": TRAILING,
        "a" * 256: LONG, "../x": INVALID,
    }  # fmt: skip
    assert names.clashes(files, LINUX) == {"a" * 256: LONG, "../x": INVALID}


def test_blame_names_the_copies_that_cant_make_each_name():
    rules = {A: LINUX, B: MACOS, C: WINDOWS_NTFS}
    assert names.blame("Abba/x", CASE, rules) == (B, C)
    assert names.blame("AC:DC/x", CHARACTER, rules) == (C,)
    assert names.blame("../x", INVALID, rules) == (A, B, C)


def test_a_stricter_copy_joining_has_its_clashes_listed_at_once():
    """R20.17: two Linux copies hold `AC:DC/` and case twins; a Windows copy's `allow` landing
    lists them at once, "Can't be named on" it, a row per reason; renamed, the listing goes."""
    entries = [allow(log_id(1), 1, A, 0, names.allow_change(LINUX)),
               allow(log_id(2), 1, B, 0, names.allow_change(LINUX))]  # fmt: skip
    files = files_of("Abba/x.flac", "AC:DC/y.flac", "ABBA/z.flac")
    idents = {p: f"{i:064x}" for i, p in enumerate(files)}
    rule = names.rule_of(entries, {A, B})
    assert names.clashes(files, rule) == {}
    joined = [*entries, allow(log_id(3), 1, C, 0, names.allow_change(WINDOWS_NTFS))]
    rules = names.member_rules(joined, {A, B, C})
    clashed = names.clashes(files, names.strictest(rules.values()))
    assert clashed == {"AC:DC/y.flac": CHARACTER, "ABBA/z.flac": CASE}
    who = {p: names.blame(p, why, rules) for p, why in clashed.items()}
    (listing,) = listings.unnamed(clashed, idents, who)
    assert listing.field == listings.NAMED and listing.key == C
    assert [(r.value, r.songs) for r in listing.rows] == [
        (CASE, (("ABBA/z.flac", idents["ABBA/z.flac"]),)),
        (CHARACTER, (("AC:DC/y.flac", idents["AC:DC/y.flac"]),)),
    ]
    assert len(listing.songs) == 2 and not any(r.landed for r in listing.rows)
    again = listings.unnamed(dict(reversed(clashed.items())), idents, who)
    assert again == [listing]  # the same id on every copy
    kept = listings.with_unnamed([listing], [])
    assert kept == []
    other = listings.Listing("f" * 64, "year", ())
    assert listings.with_unnamed([listing, other], again) == sorted(
        [other, listing], key=lambda x: x.id
    )
    doc = listings.to_file([listing], {})
    assert listings.from_file(doc).listings == (listing,)


# ---------- Rename everywhere


def test_rename_everywhere_cleans_with_r12_1_1s_replacements_and_joins_the_folder_spelled():
    files = files_of("Abba/a.flac", "AC:DC/Back?.flac", "ABBA/b.flac", "x./CON.flac", "y/z ")
    rule = names.strictest([LINUX, WINDOWS_NTFS])
    clashed = names.clashes(files, rule)
    assert names.renames(files, clashed, rule) == {
        "AC:DC/Back?.flac": "AC_DC/Back_.flac",
        "ABBA/b.flac": "Abba/b.flac",
        "x./CON.flac": "x/CON_.flac",
        "y/z ": "y/z",
    }  # fmt: skip


def test_rename_everywhere_numbers_a_name_taken_and_cuts_one_too_long():
    rule = names.strictest([LINUX, MACOS])
    files = files_of("a/x.flac", "a/X.flac", "a/x 2.flac", "B/" + "\u00e9" * 200 + ".flac", "b")
    clashed = names.clashes(files, rule)
    assert set(clashed) == {"a/X.flac", "B/" + "\u00e9" * 200 + ".flac"}
    out = names.renames(files, clashed, rule)
    assert out["a/X.flac"] == "a/X 3.flac"
    long = out["B/" + "\u00e9" * 200 + ".flac"]
    assert long.startswith("B 2/") and rule.refuses(long) is None  # "b" is a file: "B 2"
    assert names.rename_changes(out, {p: "h" for p in out}) == [
        {"from": p, "to": out[p], "hash": "h"} for p in sorted(out)
    ]


def test_rename_everywhere_takes_an_extension_past_16_characters_as_the_names():
    """As the merge's rename does: a number goes before an extension, and at the end of a name
    whose "extension" is past 16 characters."""
    long = "x.a-very-long-extension-indeed"
    files = {long: 0, long.upper(): 1, "y.flac": 2, "Y.flac": 3}
    out = names.renames(files, names.clashes(files, MACOS), MACOS)
    assert out == {long.upper(): long.upper() + " 2", "Y.flac": "Y 2.flac"}


def test_rename_everywhere_moves_a_file_up_when_its_folders_leave_no_room():
    rule = Rule(path_units=30)
    files = {"f" * 20 + "/" + "g" * 20 + "/x.flac": 0}
    out = names.renames(files, names.clashes(files, rule), rule)
    assert rule.refuses(out["f" * 20 + "/" + "g" * 20 + "/x.flac"]) is None
    tiny = Rule(path_units=2)
    assert names.renames({"abc.flac": 0}, ["abc.flac"], tiny) == {}  # no name fits


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(RULES, min_size=1, max_size=3), st.dictionaries(PATHS, st.integers(0, 9), max_size=8)
)
def test_rename_everywheres_names_are_unique_and_every_copy_can_make_them(rules, files):
    """R20.17, a property: whatever the members and the library, the renamed paths are refused by
    no copy, and every name kept and renamed is one key: no clash is left."""
    rule = names.strictest(rules)
    clashed = names.clashes(files, rule)
    out = names.renames(files, clashed, rule)
    if not all(names.problem(p) is None for p in files) or rule.path_units:
        clashed = {p: w for p, w in clashed.items() if p in out}  # one too deep for any name
    after = {out.get(p, p): t for p, t in files.items() if p not in clashed or p in out}
    assert names.clashes(after, rule) == {}
    assert all(names.problem(q) is None and rule.refuses(q) is None for q in out.values())


# ---------- the probe, on filesystems in memory


class Crash(BaseException):
    pass


class FakeFs:
    """A probe's folder on a filesystem of `rule`'s behaviour, as each system answers: Windows'
    `a:b` a stream of `a`, a trailing dot or space dropped, a device name opened as the device,
    a backslash a folder that isn't there; lengths refused as too long."""

    def __init__(self, rule, root_units=20, *, writable=True, crash_at=None, left=()):
        self.rule, self.root_units, self.writable = rule, root_units, writable
        self.files = {rule.held(n): n for n in left}
        self.crash_at, self.made, self.gone, self.dead = crash_at, 0, False, False

    def clear(self):
        if not self.writable:
            raise PermissionError(errno.EACCES, "read-only")
        self.files = {}

    def create(self, name):
        if self.crash_at is not None and self.made >= self.crash_at:
            self.dead = True  # stopped dead: nothing after runs, its files stay
            raise Crash
        self.made += 1
        r = self.rule
        if not self.writable:
            raise PermissionError(errno.EACCES, "read-only")
        if "\\" in r.chars and "\\" in name:
            raise FileNotFoundError(errno.ENOENT, "no folder")
        if ":" in r.chars and ":" in name:
            name = name.split(":")[0]  # a stream of the file before it
        elif any(c in r.chars for c in name) or (
            r.controls and any(c in names.CONTROLS for c in name)
        ):
            raise OSError(errno.EINVAL, "invalid")
        if r.trailing:
            name = name.rstrip(" .")
        if r.devices and names.device(name):
            return  # the device opened: nothing made
        if r._part(name) == LONG:
            raise OSError(errno.ENAMETOOLONG, "too long")
        stored = r.stored(name)
        if r.held(stored) in self.files:
            raise FileExistsError(errno.EEXIST, "there")
        self.files[r.held(stored)] = stored

    def listed(self):
        return list(self.files.values())

    def exists(self, name):
        return self.rule.held(name) in self.files

    def deep(self, units):
        return self.rule.path_units is None or units - self.root_units <= self.rule.path_units

    def done(self):
        if self.dead:
            return
        self.gone = True
        if not self.writable:
            raise PermissionError(errno.EACCES, "read-only")
        self.files = {}


@pytest.mark.parametrize("kind", [*sorted(KINDS), "unlimited"])
def test_the_probe_finds_what_each_filesystem_allows(kind):
    """R20.17: case, the form kept, refused characters, devices, trailing dots and spaces, the
    longest name in bytes or UTF-16 units: each read back as the filesystem names what it
    wrote, its files gone after."""
    truth = KINDS.get(kind, Rule())  # one past the longest name the probe tries: no limit
    fs = FakeFs(truth)
    assert names.probe(fs) == truth
    assert fs.files == {} and fs.gone


def test_the_probe_finds_windows_260_from_its_roots_own_path():
    truth = dataclasses.replace(WINDOWS_NTFS, path_units=names.MAX_PATH - 1 - 40)
    assert names.probe(FakeFs(truth, root_units=40)) == truth


def test_a_probe_that_cant_write_tells_nothing():
    fs = FakeFs(LINUX, writable=False)
    assert names.probe(fs) is None and fs.gone


def test_a_probe_stopped_halfway_leaves_its_files_for_the_next_which_removes_them():
    fs = FakeFs(WINDOWS_NTFS, crash_at=12)
    with pytest.raises(Crash):
        names.probe(fs)
    assert fs.files  # left by the crash
    fs.crash_at, fs.dead = None, False  # started again
    assert names.probe(fs) == WINDOWS_NTFS and fs.files == {}
    left = FakeFs(LINUX, left=["probe", "PROBE", "nnn"])
    assert names.probe(left) == LINUX


def test_a_probe_whose_files_cant_be_removed_after_still_answers():
    fs = FakeFs(LINUX)

    def done():
        raise OSError(errno.EBUSY, "busy")

    fs.done = done
    assert names.probe(fs) == LINUX


# ---------- the probe on this computer's disk


@pytest.mark.realdisk
def test_the_probe_on_this_computers_disk_writes_in_its_own_folder_and_removes_it(tmp_path):
    root = str(tmp_path)
    where = names.probe_dir(root)
    assert where == os.path.join(root, ".musikata", "sync", "probe")
    os.makedirs(where)
    with open(os.path.join(where, "left by a crash"), "w") as f:
        f.write("x")
    os.makedirs(os.path.join(where, "dd", "ee"))
    found = names.probe(names.RealFs(where, root))
    assert not os.path.exists(where) and os.listdir(os.path.join(root, ".musikata", "sync")) == []
    if sys.platform.startswith("linux"):
        assert found == LINUX
    assert found is not None and found.refuses("Abba/x.flac") is None
    assert found.case is not case_blind(root)  # what a disk that sets case aside shows


@pytest.mark.realdisk
def test_a_linked_folders_probe_is_hidden_in_it(tmp_path):
    root = str(tmp_path)
    where = names.probe_dir(root, "Archive/Old")
    assert where == os.path.join(root, "Archive", "Old", ".musikata-probe")
    os.makedirs(os.path.join(root, "Archive", "Old"))
    assert names.probe(names.RealFs(where, root)) is not None
    assert os.listdir(os.path.join(root, "Archive", "Old")) == []


@pytest.mark.realdisk
def test_the_real_folder_answers_each_question(tmp_path):
    fs = names.RealFs(str(tmp_path / "p"), str(tmp_path))
    assert fs.root_units == len(str(tmp_path)) + 1
    fs.clear()
    fs.create("a")
    with pytest.raises(FileExistsError):
        fs.create("a")
    assert fs.listed() == ["a"] and fs.exists("a") and not fs.exists("b")
    assert fs.deep(300)
    assert not fs.deep(5000)  # past Linux's PATH_MAX, or any system's longest path
    fs.done()
    fs.done()  # gone already: nothing to do
    assert not os.path.exists(tmp_path / "p")


# ---------- the simulation, its copies on filesystems of every kind


ODD = {  # names some copy can't make, each added by a copy that can
    "AC:DC/Back In Black.flac": CHARACTER,
    "CON.flac": DEVICE,
    "Trailing./Embers.flac": TRAILING,
    "lumen drift/Embers.flac": CASE,  # the base holds `Lumen Drift/`
}


def a_mixed_sim(copies, seed, **kw):
    """Copies on Linux, macOS (case set aside, names kept in NFD), Windows and Linux again, paired,
    each logging what its folder allows once it starts."""
    sim = Sim(copies, seed=seed, duplicate=0.2, skew_ms=60_000, traits=[LINUX, MACOS, WINDOWS_NTFS],
              **kw)  # fmt: skip
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    sim.start(merge.Library({SIM_PATHS[0]: song_file("a", year=1),
                            SIM_PATHS[1]: song_file("b", year=2)}))  # fmt: skip
    sim.connect_all()
    for i in range(copies):
        sim.allow(i)
    sim.run()
    return sim


def scan_add(sim, i, path, content):
    """Copy `i`'s person puts a file at `path`, and its scan logs it, its non-sound fingerprint
    worked out (a change outside MusiKata's fields waits for it, A8.13)."""
    files = dict(sim.copies[i].disk.files)
    files[path] = dataclasses.replace(song_file(content), nonsound=digest(f"{content} outside"))
    sim.scan(i, files)


def held_on(c):
    """What copy `c`'s disk holds, by the name it holds each under (`held`: a folder that sets
    case aside holds `lumen drift/x` and `Lumen Drift/x` as one, A8.15's "keys the same")."""
    return {c.traits.held(p): (f.ident, f.sha256, merge.canonical(dict(f.fields)))
            for p, f in c.disk.files.items()}  # fmt: skip


def in_library(c, but=()):
    return {c.traits.held(p): (f.ident, f.sha256, merge.canonical(dict(f.fields)))
            for p, f in c.outcome.library.files.items() if p not in but}  # fmt: skip


@pytest.mark.parametrize("copies", [3, 4])
@pytest.mark.parametrize("seed", range(10))
def test_copies_on_every_kind_of_filesystem_end_the_same_and_overwrite_nothing(copies, seed):
    """A8.20 with mixed filesystems: names one copy can make and another can't (Windows' marks, a
    device name, a trailing dot, a folder spelled in another case) and one in NFD from the Mac,
    among the seed's changes on every copy, cut off and joined, crashing a third of the time: no
    copy is ever asked to make a name it refuses or one it holds as another file's, nothing is
    lost, no copy holds a song the library doesn't (but a replaced one waiting with its new
    file), and the names some copy can't make are the same on every copy (each written only
    where it was made, a song moved to one waiting where it was, its later changes behind it);
    Rename everywhere on one copy, and every copy holds the library, the same files."""
    sim = a_mixed_sim(copies, seed, crash=0.33)
    for k, path in enumerate(ODD):
        scan_add(sim, 3 % copies if copies > 3 else 0, path, f"odd {k}")
    sim.add(1, "Cafe\u0301 Noir/Ame\u0301lie.flac", "amelie")  # as the Mac names it
    for _ in range(3):
        sim.random_changes(4)
        if sim.rng.random() < 0.5:
            sim.cut(sim.rng.randrange(copies))
        if sim.rng.random() < 0.5:
            sim.join(sim.rng.randrange(copies))
        sim.connect_all()
    sim.heal()
    for _ in range(2):  # every copy's latest plan by the rule every `allow` makes
        for i in range(copies):
            sim.retry(i, "start")
    first = sim.copies[0]
    rule = names.strictest([LINUX, MACOS, WINDOWS_NTFS])
    for c in sim.copies:
        assert c.outcome.library == first.outcome.library, sim.log
        assert c.rule == rule and c.unnamed == first.unnamed, sim.log
        assert c.lost == [] and c.impossible == [], sim.log
        assert c.disk.bad_names == 0 and c.disk.refused == 0, sim.log
        ruled = {t.ident for t in c.outcome.trashed}  # a replaced file waiting with its new one
        assert {v[0] for v in held_on(c).values()} <= {v[0] for v in in_library(c).values()} | ruled
    assert set(first.unnamed.values()) <= set(ODD.values())
    library = first.outcome.library.files
    rules = {c.computer: c.traits for c in sim.copies}
    who = {p: names.blame(p, why, rules) for p, why in first.unnamed.items()}
    found = listings.unnamed(first.unnamed, {p: library[p].ident for p in first.unnamed}, who)
    assert all(computer_id(2) in x.key or x.key != computer_id(0) for x in found)

    sim.rename_everywhere(0)
    sim.heal()
    for i in range(copies):
        sim.retry(i, "start")
    for c in sim.copies:
        assert c.outcome.library == first.outcome.library and c.unnamed == {}, sim.log
        assert c.lost == [] and c.disk.bad_names == 0 and c.disk.refused == 0, sim.log
        assert held_on(c) == in_library(c), sim.log
        assert c.disk.batch is None
        # each name as the library spells it, a folder's case too (decision 3 = B)
        named = c.outcome.library.files
        assert sorted(merge.nfc(p) for p in c.disk.files) == sorted(named), sim.log


@pytest.mark.parametrize("seed", range(4))
def test_a_folder_spelled_otherwise_on_a_case_blind_copy_takes_the_librarys_spelling(seed):
    """Decision 3 = B in the simulation: the Linux copy adds `Marrow Oak/…`, and the Mac, cut off,
    `marrow oak/…` (a folder of its own, before it heard of the other). Joined, the library spells
    the folder as its earliest file does; the Mac places the other's file into its folder as the
    disk spells it and renames the folder to the library's spelling, its own file clashing until
    Rename everywhere, crashing a third of the time; then every copy holds the library's names,
    the folder's case too, and the Mac logged no move for the spelling."""
    sim = a_mixed_sim(3, seed, crash=0.33)
    sim.cut(1)
    for i, path, added in ((0, "Marrow Oak/Ember.flac", 1000), (1, "marrow oak/Kindle.flac", 2000)):
        files = dict(sim.copies[i].disk.files)
        made = song_file(path, added=added)
        files[path] = dataclasses.replace(made, nonsound=digest(f"{path} outside"))
        sim.scan(i, files)
    sim.join(1)
    sim.heal()
    for i in range(3):
        sim.retry(i, "start")
    mac = sim.copies[1]
    assert sorted(f for f in mac.disk.files if f.lower().startswith("marrow")) == [
        "Marrow Oak/Ember.flac",
        "Marrow Oak/Kindle.flac",
    ], sim.log
    assert mac.unnamed == {"marrow oak/Kindle.flac": names.CASE}, sim.log
    sim.rename_everywhere(0)
    sim.heal()
    for i in range(3):
        sim.retry(i, "start")
    library = sim.copies[0].outcome.library.files
    assert "Marrow Oak/Kindle.flac" in library
    for c in sim.copies:
        assert c.outcome.library.files == library and c.unnamed == {}, sim.log
        assert sorted(merge.nfc(p) for p in c.disk.files) == sorted(library), sim.log
        assert c.lost == [] and c.disk.refused == 0 and c.disk.bad_names == 0, sim.log
    own = [e for e in sim.applied(1) if e.computer == mac.computer and e.kind == logs.MOVE]
    assert own == []


@pytest.mark.parametrize("seed", range(4))
def test_a_folder_renamed_by_hand_in_case_only_on_a_case_blind_copy_is_taken_by_every_copy(seed):
    """Decision 3, its owner's follow-up (B): on the Mac, someone renames `Lumen Drift/` to
    `lumen drift/` by hand. Its scan finds the folder spelled otherwise than its record (the last
    spelling this disk showed): a move of each of its files, logged, so the library's spelling
    becomes the new one; every copy takes it (the Windows copy by a rename of case only, the Linux
    ones by moves), crashing a third of the time, and none renames it back."""
    sim = a_mixed_sim(4, seed, crash=0.33)
    mac = sim.copies[1]
    files = {p.replace("Lumen Drift/", "lumen drift/"): f for p, f in mac.disk.files.items()}
    sim.scan(1, files)
    sim.heal()
    for _ in range(2):
        for i in range(4):
            sim.retry(i, "start")
    library = sim.copies[0].outcome.library.files
    assert sorted(library) == sorted(
        p.replace("Lumen Drift/", "lumen drift/") for p in SIM_PATHS[:2]
    )
    for c in sim.copies:
        assert c.outcome.library.files == library and c.unnamed == {}, sim.log
        assert sorted(merge.nfc(p) for p in c.disk.files) == sorted(library), sim.log
        assert c.lost == [] and c.disk.refused == 0 and c.disk.bad_names == 0, sim.log
    logged = [e for e in sim.applied(0) if e.computer == mac.computer and e.kind == logs.MOVE]
    assert len(logged) == 1 and len(logged[0].obj["changes"]) == 2
