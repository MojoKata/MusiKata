"""Names across filesystems (A8.15, R20.17): what each copy's folders allow, the strictest rule over
every copy of the cluster, the key under which two paths are one name, the names some copy can't
make (the clashes), Rename everywhere's names, and the probe that finds what a folder allows. Plain
logic over plain data; the probe works through a small interface (`Probed`), `RealFs` on a disk.

    rules = member_rules(entries, members)   # each member's latest `allow`, its folders' strictest
    rule = strictest([*rules.values(), own])  # what every copy can make
    rule.key("ABBA/x.flac")                   # NFC; case set aside unless every copy tells it apart
    rule.refuses("AC:DC/x.flac")              # CHARACTER, where some copy refuses `:`
    out = clashes({path: added}, rule)        # each name some copy can't make, and why
    new = renames({path: added}, out, rule)   # Rename everywhere: names every copy can make
    spelled = spellings({path: added}, out, rule)  # each folder's spelling, by its key
    found = probe(RealFs(folder, root))       # what a folder allows: an `allow` change

**A path under the root** (`problem`) on any system: parts between `/`, none empty, `.` or `..` (so
never absolute), no backslash, NUL or drive (`C:`), and not in the root's `.musikata` whatever its
case and trailing dots or spaces (Windows drops them). The merge passes by a change naming anything
else, and the plan writes nothing there; this one check is theirs alike.

**What a folder allows** (`Rule`): whether it tells case apart (`case`); which of Windows' marks
`\\ : * ? " < > |` it refuses (`chars`), and control characters (`controls`); whether it refuses
Windows' device names (`CON`, `aux.mp3`, `COM1`, `nul.txt`, `LPT9`, but not `CONSOLE` or `COM10`)
and a part ending in a dot or a space (`trailing`); its longest name in UTF-8 bytes (`name_bytes`,
Linux's and macOS's) or UTF-16 units (`name_units`, NTFS's and exFAT's), and its longest path under
the root in UTF-16 units (`path_units`, Windows' 260 less the root's own path); the Unicode form
it keeps names in (`form`: `NFD` macOS's HFS+, `NFC`, or "" as written) and whether NFC and NFD
name one file there (`forms`). `held` is the name under which it holds a path: two paths of one
`held` are one file there.

**The strictest rule** (`strictest`) over every folder of every member: case set aside if any sets
it aside, every refused character, devices and trailing dots and spaces if any refuses them, the
shortest lengths (a part measured in NFD for a folder keeping NFD, as written for the others), so
a name it takes every copy can make. A member whose `allow` hasn't arrived counts as `STRICTEST`,
the fixed rule that refuses all of these, so a write waits for its word rather than going where it
can't. `allow` entries carry each copy's folders (`allow_change`, the root's `folder` "" and each
linked folder's path), the latest per computer counting (`member_rules`), the members' alone.

**The key** (`Rule.key`): a path in NFC, folded by `str.casefold` when the rule sets case aside, as
`merge.name_key` is for the fixed rule: two paths of one key are one name. NFC and NFD are one name
under every rule, so the form is handled once, here.

**A clash** (`clashes`) is a library path the rule refuses (why: `CHARACTER`, `DEVICE`, `TRAILING`,
`LONG`, `PATH`, or `INVALID`), or one of a key another path or folder holds (`CASE`): the file added
first keeps the name, so a folder spelled two ways (`ABBA/` and `Abba/`) keeps the spelling of the
earliest file under it, and the other spelling's files clash. Every copy holds the same library, so
every copy works out the same clashes; a song clashing is written nowhere (its steps wait, A8.13)
and listed (`listings.unnamed`, "Can't be named on Laptop: 14 songs", `blame` saying which copies).
A stricter copy joining tightens the rule at once, and its clashes are listed as its `allow` lands.

**Rename everywhere** (`renames`): each clashing path made again with R12.1.1's replacements
(`patterns.clean_part`: refused characters to `_`, no dots or spaces at a part's ends, a device
name given a `_`), each folder taking the spelling the library already holds for its key, cut to the
rule's lengths, and ` 2`, ` 3` before the extension while its key is taken: a name every copy can
make, one key each. Logged as `move` entries (`rename_changes`), it reaches every copy as any move.

**The library's spelling** (`spellings`) of a folder is the spelling of the earliest added file
under it whose name no copy finds a clash with: one spelling for each key, as `clashes` keeps it,
and the one Rename everywhere puts a folder in. A copy whose disk sets case aside and holds the
folder spelled otherwise renames it to that spelling (`apply`'s folder step, A8.13): two copies
whose folders are spelled two ways each rename theirs to the library's, and nothing is logged; a
folder renamed by hand in case only is logged as a move of its files (A8.15), and that spelling
becomes the library's.

**The probe** (`probe`) writes in a folder of its own (`.musikata/sync/probe/`, or a hidden
`.musikata-probe/` in a linked folder, which the scan skips) and removes it after, and first what a
probe stopped by a crash left: `case` and `CASE` (case), `é` written in NFC and in NFD and read back
(the form kept, and whether either opens the other), each of Windows' marks and a control character
in a name, names ending in a dot and a space, `con` and `con.txt`, each taken only when the folder
lists it back under the name written (NTFS takes `a:b` as a stream of `a`, and `a.` as `a`), the
longest name of ASCII and one of three-byte characters (bytes or UTF-16 units), and a path past
Windows' 260. A folder it can't write in tells nothing (None): its last `allow` stands."""

from __future__ import annotations

import contextlib
import os
import posixpath
import re
import shutil
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from musikata_core import patterns
from musikata_core.sync import log as logs

WINDOWS = '\\:*?"<>|'  # the marks Windows refuses in a name, beside `/`
CONTROLS = frozenset(chr(c) for c in range(1, 32))  # and control characters (NUL never a name)
NAME_MAX = 255  # the longest name on every filesystem sync meets, in bytes or UTF-16 units
LENGTH_MAX = 65_535  # the most an `allow` may say of a length
MAX_PATH = 260  # Windows' longest full path, its NUL counted
PROBE_DIR = "probe"  # in the root's .musikata/sync/
LINKED_PROBE = ".musikata-probe"  # in a linked folder: hidden, so the scan skips it
LONGEST = 1024  # the longest name the probe tries

# why a name can't be made
INVALID = "invalid"  # not a path under the root on any system
CASE = "case"  # one name with another file's or folder's, but for case or Unicode form
CHARACTER = "character"
DEVICE = "device"
TRAILING = "trailing"
LONG = "long"  # a part past the longest name
PATH = "path"  # the whole path past the longest path

_DRIVE = re.compile(r"[A-Za-z]:")
_FORMS = ("", "NFC", "NFD")


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def problem(path: str) -> str | None:
    """Why `path` isn't a path under the root on any system (the module's "A path under the
    root"), or None when it is one: the one check of a path a change or a row may name, for the
    merge's changes (`merge.path_wrong`), the record's and a snapshot's rows and the plan."""
    if not path:
        return "it is empty"
    if "\0" in path:
        return "it holds a NUL"
    if "\\" in path:
        return "it holds a backslash"
    if _DRIVE.match(path):
        return "it names a drive"
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "it isn't under the root"
    if nfc(parts[0]).casefold().rstrip(" .") == ".musikata":
        return "it is in MusiKata's own folder"
    return None


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def device(part: str) -> bool:
    """Whether Windows takes the name for a device: one of `patterns.RESERVED` before its first
    dot, spaces after it aside (`CON`, `aux.mp3`, `COM1`, `nul.txt`; not `CONSOLE` or `COM10`)."""
    return part.partition(".")[0].rstrip(" ").upper() in patterns.RESERVED


@dataclass(frozen=True)
class Rule:
    """What a folder allows, or the strictest over many (the module's "What a folder allows"). The
    defaults allow everything: Linux's ext4 but for its lengths."""

    case: bool = True
    chars: frozenset[str] = frozenset()
    controls: bool = False
    devices: bool = False
    trailing: bool = False
    name_bytes: int | None = None
    name_units: int | None = None
    nfd_bytes: int | None = None
    nfd_units: int | None = None
    path_units: int | None = None
    form: str = ""
    forms: bool = False

    def key(self, path: str) -> str:
        """The key under which two paths are one name: NFC, folded when case is set aside."""
        p = nfc(path)
        return p if self.case else p.casefold()

    def held(self, path: str) -> str:
        """The name under which this folder holds `path`: two paths of one are one file here."""
        p = nfc(path) if self.forms or self.form else path
        return p if self.case else p.casefold()

    def stored(self, path: str) -> str:
        """`path` as this folder lists it once written: in the form it keeps."""
        if self.form == "NFD":
            return unicodedata.normalize("NFD", path)
        return nfc(path) if self.form else path

    def _part(self, part: str) -> str | None:
        if any(ch in self.chars for ch in part) or (
            self.controls and any(ch in CONTROLS for ch in part)
        ):
            return CHARACTER
        if self.trailing and part[-1] in " .":
            return TRAILING
        if self.devices and device(part):
            return DEVICE
        for text, most_bytes, most_units in (
            (nfc(part), self.name_bytes, self.name_units),
            (unicodedata.normalize("NFD", part), self.nfd_bytes, self.nfd_units),
        ):
            if most_bytes is not None and len(text.encode()) > most_bytes:
                return LONG
            if most_units is not None and _units(text) > most_units:
                return LONG
        return None

    def refuses(self, path: str) -> str | None:
        """Why some folder of the rule can't hold `path` (a path under the root), or None."""
        for part in path.split("/"):
            if (why := self._part(part)) is not None:
                return why
        if self.path_units is not None and _units(nfc(path)) > self.path_units:
            return PATH
        return None


STRICTEST = Rule(
    case=False, chars=frozenset(WINDOWS), controls=True, devices=True, trailing=True,
    name_bytes=NAME_MAX, name_units=NAME_MAX, nfd_bytes=NAME_MAX, nfd_units=NAME_MAX, form="NFD",
    forms=True,
)  # fmt: skip
LINUX = Rule(name_bytes=NAME_MAX)  # ext4, Btrfs, XFS
MACOS = Rule(case=False, nfd_units=NAME_MAX, form="NFD", forms=True)  # HFS+ (APFS keeps forms)
WINDOWS_NTFS = Rule(
    case=False, chars=frozenset(WINDOWS), controls=True, devices=True, trailing=True,
    name_units=NAME_MAX,
)  # fmt: skip


def _least(values: Iterable[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return min(known) if known else None


def strictest(rules: Iterable[Rule]) -> Rule:
    """The rule every one of `rules` can hold a name under (the module's "The strictest rule");
    none: the defaults."""
    rs = list(rules)
    forms = {r.form for r in rs}
    return Rule(
        case=all(r.case for r in rs),
        chars=frozenset().union(*(r.chars for r in rs)),
        controls=any(r.controls for r in rs),
        devices=any(r.devices for r in rs),
        trailing=any(r.trailing for r in rs),
        name_bytes=_least(r.name_bytes for r in rs),
        name_units=_least(r.name_units for r in rs),
        nfd_bytes=_least(r.nfd_bytes for r in rs),
        nfd_units=_least(r.nfd_units for r in rs),
        path_units=_least(r.path_units for r in rs),
        form="NFD" if "NFD" in forms else "NFC" if "NFC" in forms else "",
        forms=any(r.forms for r in rs),
    )


# ---------- `allow` entries


def allow_change(rule: Rule, folder: str = "") -> dict[str, Any]:
    """An `allow` entry's change: what the folder at `folder` under the root ("" the root itself)
    allows, its lengths as it measures them (a folder keeping NFD, of the names in NFD)."""
    nfd = rule.form == "NFD"
    return {
        "folder": folder, "case": rule.case, "chars": "".join(sorted(rule.chars)),
        "controls": rule.controls, "devices": rule.devices, "trailing": rule.trailing,
        "name_bytes": rule.nfd_bytes if nfd else rule.name_bytes,
        "name_units": rule.nfd_units if nfd else rule.name_units,
        "path_units": rule.path_units, "form": rule.form, "forms": rule.forms,
    }  # fmt: skip


_BOOLS = ("case", "controls", "devices", "trailing", "forms")
_LENGTHS = ("name_bytes", "name_units", "path_units")


def rule_from(change: object) -> Rule | None:
    """What an `allow` change says, or None when it isn't one; a field it lacks or a form it
    doesn't know read as STRICTEST's, so what isn't said is never taken as allowed."""
    if not isinstance(change, dict) or not isinstance(change.get("folder", ""), str):
        return None
    out: dict[str, Any] = {}
    for name in _BOOLS:
        v = change.get(name, getattr(STRICTEST, name))
        if not isinstance(v, bool):
            return None
        out[name] = v
    form = change.get("form", STRICTEST.form)
    out["form"] = form if form in _FORMS else STRICTEST.form
    for name in _LENGTHS:
        v = change.get(name, NAME_MAX if name != "path_units" else None)
        if v is not None and (
            not isinstance(v, int) or isinstance(v, bool) or not 0 < v <= LENGTH_MAX
        ):
            return None
        if name == "path_units":
            out[name] = v
        elif name not in change:  # unsaid: the longest name, in either form
            out[name] = out[f"nfd_{name[5:]}"] = v
        else:
            out["nfd_" + name[5:] if out["form"] == "NFD" else name] = v
    chars = change.get("chars", WINDOWS)
    if not isinstance(chars, str):
        return None
    out["chars"] = frozenset(chars)
    return Rule(**out)


def member_rules(entries: Iterable[logs.Entry], members: Collection[str]) -> dict[str, Rule]:
    """Each member's rule: the strictest over the folders its latest `allow` entry names (latest by
    time, then log identity and number), STRICTEST for one with none yet; other computers' and
    changes not of their shape passed by (an entry of none, passed by whole)."""
    latest: dict[str, tuple[tuple[int, str, int], list[Rule]]] = {}
    for e in entries:
        if e.kind != logs.ALLOW or not e.readable or e.time is None or e.computer not in members:
            continue
        changes = e.obj.get("changes")
        rules = [r for c in (changes if isinstance(changes, list) else ()) if (r := rule_from(c))]
        when, who = (e.time, e.log, e.n), e.computer
        if rules and who is not None and (who not in latest or latest[who][0] < when):
            latest[who] = (when, rules)
    return {m: strictest(latest[m][1]) if m in latest else STRICTEST for m in sorted(members)}


def rule_of(entries: Iterable[logs.Entry], members: Collection[str], own: Rule | None = None
            ) -> Rule:  # fmt: skip
    """The cluster's strictest rule (`member_rules`), with this copy's own folders' (`own`), which
    hold whatever its entries say."""
    rules = list(member_rules(entries, members).values())
    return strictest([*rules, own] if own is not None else rules)


# ---------- clashes


def _folders(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def _order(files: Mapping[str, int | None]) -> list[str]:
    return sorted(files, key=lambda p: (files[p] or 0, nfc(p), p))


def clashes(files: Mapping[str, int | None], rule: Rule) -> dict[str, str]:
    """Each of the library's paths (`files`, each with when it was added) that can't be made under
    `rule`, with why (the module's "A clash"): the earliest added keeps a name, and a folder the
    spelling of the earliest file under it."""
    out: dict[str, str] = {}
    held: dict[str, tuple[bool, str]] = {}  # each key: a folder's (True) or a file's, its spelling
    for p in _order(files):
        why = INVALID if problem(p) is not None else rule.refuses(p)
        if why is not None:
            out[p] = why
            continue
        q = nfc(p)
        made: list[tuple[str, str]] = []
        for folder in _folders(q):
            k = rule.key(folder)
            there = held.get(k)
            if there is None:
                made.append((k, folder))
            elif there != (True, folder):
                break
        else:
            if rule.key(q) not in held:
                for k, folder in made:
                    held[k] = (True, folder)
                held[rule.key(q)] = (False, q)
                continue
        out[p] = CASE
    return dict(sorted(out.items()))


def blame(path: str, why: str, rules: Mapping[str, Rule]) -> tuple[str, ...]:
    """The members (`rules`, each one's own) that can't make `path` for `why`: for CASE those that
    set case aside (all, for a file where a folder is), for INVALID all, for the rest those that
    refuse it; all of them when none does alone."""
    if why == CASE:
        out = [m for m, r in rules.items() if not r.case]
    elif why == INVALID:
        out = []
    else:
        out = [m for m, r in rules.items() if r.refuses(path) is not None]
    return tuple(sorted(out or rules))


# ---------- Rename everywhere


def _clean(part: str, rule: Rule, ext: str = "") -> str:
    plain = patterns.clean_part(part, ext)
    return "".join("_" if ch in rule.chars else ch for ch in plain) or "_"


def _name(folder: str, stem: str, tail: str) -> str:
    return f"{folder}/{stem}{tail}" if folder else f"{stem}{tail}"


def _cut(rule: Rule, folder: str, stem: str, tail: str) -> str | None:
    """`<folder>/<stem><tail>` with `stem` cut, whole characters and no dot or space left at its
    end, until the rule takes it; None when not even one character does."""
    while stem:
        if rule.refuses(new := _name(folder, stem, tail)) is None:
            return new
        stem = stem[:-1].rstrip(" .")
    return None


def _folder(rule: Rule, folders: list[str], part: str, taken: Collection[str],
            spelled: Mapping[str, str]) -> list[str]:  # fmt: skip
    """The folders once `part` is added under `folders`: the spelling the library holds for its
    key, else `part` cleaned and cut to the rule's longest name, numbered while a file holds its
    key."""
    cleaned = _clean(part, rule)
    k = 1
    while True:
        tail = "" if k == 1 else f" {k}"
        name = cleaned
        while name and rule._part(name + tail) is not None:
            name = name[:-1].rstrip(" .")
        at = "/".join([*folders, (name or "_") + tail])
        key = rule.key(at)
        if key in spelled:
            return spelled[key].split("/")
        if key not in taken:
            return at.split("/")
        k += 1


def spellings(files: Mapping[str, int | None], clashed: Collection[str], rule: Rule
              ) -> dict[str, str]:  # fmt: skip
    """The library's spelling of each folder (the module's "The library's spelling"): by the
    folder's key under `rule`, the spelling of the earliest added of the library's paths (`files`,
    each with when it was added) under it, those `clashed` passed by; each in NFC."""
    out: dict[str, str] = {}
    for p in _order(files):
        if p not in clashed:
            for folder in _folders(nfc(p)):
                out.setdefault(rule.key(folder), folder)
    return out


def renames(files: Mapping[str, int | None], clashed: Collection[str], rule: Rule
            ) -> dict[str, str]:  # fmt: skip
    """Rename everywhere: each path of `clashed` (of the library `files`, each with when it was
    added) to a name the rule takes, its key no other file's or folder's (the module's "Rename
    everywhere"), the earliest added renamed first. A path no name fits (a rule whose lengths
    leave no room for one) is left out."""
    clashed = set(clashed)
    taken = {rule.key(nfc(p)) for p in files if p not in clashed}  # the files' keys
    spelled = spellings(files, clashed, rule)  # a folder's key: its spelling
    out: dict[str, str] = {}
    for p in [p for p in _order(files) if p in clashed]:
        parts = nfc(p).split("/")
        folders: list[str] = []
        for part in parts[:-1]:
            folders = _folder(rule, folders, part, taken, spelled)
        last = parts[-1].rstrip(" .")
        stem, ext = posixpath.splitext(last)
        if len(ext) > 16:
            stem, ext = last, ""
        ext = "." + _clean(ext[1:], rule) if ext else ""
        stem = _clean(stem, rule, ext)
        new = None
        while new is None:
            new = _numbered(rule, "/".join(folders), stem, ext, taken, spelled)
            if new is None and not folders:
                break
            folders = folders[:-1]  # past the longest path even at one character: a folder up
        if new is None:
            continue
        taken.add(rule.key(new))
        for folder in _folders(new):
            spelled.setdefault(rule.key(folder), folder)
        out[p] = new
    return out


def _numbered(rule: Rule, folder: str, stem: str, ext: str, taken: Collection[str],
              spelled: Mapping[str, str]) -> str | None:  # fmt: skip
    """The first of `<stem><ext>`, `<stem> 2<ext>`, … in `folder` the rule takes whose key no file
    or folder holds; None when the first is too long even cut to one character."""
    k = 1
    while True:
        new = _cut(rule, folder, stem, ext if k == 1 else f" {k}{ext}")
        if new is None:
            return None
        if rule.key(new) not in taken and rule.key(new) not in spelled:
            return new
        k += 1


def rename_changes(renamed: Mapping[str, str], idents: Mapping[str, str]) -> list[dict[str, Any]]:
    """Rename everywhere's `move` changes: each renamed path (`renamed`) with its file's hash (an
    audio hash for a song, the whole hash for another file: `idents`)."""
    return [{"from": p, "to": renamed[p], "hash": idents[p]} for p in sorted(renamed)]


# ---------- the probe


class Probed(Protocol):
    """A folder of the probe's own, on the filesystem probed: names directly in it."""

    root_units: int  # UTF-16 units of the root's own full path and its separator

    def clear(self) -> None:
        """Everything in the folder removed (what an earlier probe left), the folder made."""

    def create(self, name: str) -> None:
        """An empty file made at `name`, never over one (FileExistsError); OSError if refused."""

    def listed(self) -> list[str]:
        """The names the folder holds, as the filesystem gives them."""

    def exists(self, name: str) -> bool: ...

    def deep(self, units: int) -> bool:
        """Whether a file at a path of `units` UTF-16 units under the root can be made."""

    def done(self) -> None:
        """The folder removed with all it holds."""


def _takes(fs: Probed, name: str, form: str = "") -> bool:
    """Whether the folder takes `name`: made, and listed back under it (in the form it keeps)."""
    try:
        fs.create(name)
    except OSError:
        return False
    want = nfc(name) if form else name
    return any((nfc(n) if form else n) == want for n in fs.listed())


def _longest(fs: Probed, at: int, char: str) -> int:
    """The longest name of `char` repeated the folder takes, at most `at`: 0 for none."""
    lo, hi = 0, at
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _takes(fs, char * mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


def probe(fs: Probed) -> Rule | None:
    """What the folder `fs` is in allows (the module's "The probe"); None when it can't be written
    in at all. Its files are removed before and after."""
    try:
        fs.clear()
        fs.create("probe")
    except OSError:
        with contextlib.suppress(OSError):  # what is left, the next probe removes
            fs.done()
        return None
    try:
        case = not fs.exists("PROBE")
        _takes(fs, "f\u00e9")  # é in NFC, then in NFD
        _takes(fs, "ge\u0301")
        names = fs.listed()
        form = (
            "NFD" if "fe\u0301" in names
            else "NFC" if "g\u00e9" in names
            else ""
        )  # fmt: skip
        forms = bool(form) or fs.exists("fe\u0301")
        chars = frozenset(ch for ch in WINDOWS if not _takes(fs, f"c{ord(ch)}{ch}x", form))
        controls = not _takes(fs, "c1\x01x", form)
        trailing = not (_takes(fs, "t.", form) and _takes(fs, "u ", form))
        devices = not (_takes(fs, "con", form) and _takes(fs, "nul.txt", form))
        longest = _longest(fs, LONGEST, "n")
        name_bytes = name_units = None
        if longest < LONGEST:  # three bytes a character: taken when counted in UTF-16 units
            if _takes(fs, "\u4e2d" * (longest // 3 + 1)):
                name_units = longest
            else:
                name_bytes = longest
        path_units = None
        if not fs.deep(MAX_PATH + 40):
            path_units = max(MAX_PATH - 1 - fs.root_units, 1)
        nfd = form == "NFD"
        return Rule(
            case, chars, controls, devices, trailing,
            name_bytes=None if nfd else name_bytes, name_units=None if nfd else name_units,
            nfd_bytes=name_bytes if nfd else None, nfd_units=name_units if nfd else None,
            path_units=path_units, form=form, forms=forms,
        )  # fmt: skip
    finally:
        with contextlib.suppress(OSError):  # what is left, the next probe removes
            fs.done()


class RealFs:
    """The probe's folder on a disk (`Probed`): `where`, a folder of its own (`probe_dir`), and
    `root`, the music root its paths are under."""

    def __init__(self, where: str, root: str) -> None:
        self.where = where
        self.root_units = _units(os.path.abspath(root)) + 1

    def _at(self, name: str) -> str:
        return os.path.join(self.where, name)

    def clear(self) -> None:
        self.done()
        os.makedirs(self.where, exist_ok=True)

    def create(self, name: str) -> None:
        fd = os.open(self._at(name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        os.close(fd)

    def listed(self) -> list[str]:
        return os.listdir(self.where)

    def exists(self, name: str) -> bool:
        return os.path.lexists(self._at(name))

    def deep(self, units: int) -> bool:
        base = _units(os.path.abspath(self.where)) + 1
        parts: list[str] = []
        while base + sum(len(p) + 1 for p in parts) < units:
            parts.append("d" * 60)
        try:
            folder = os.path.join(self.where, *parts)
            os.makedirs(folder, exist_ok=True)
            self.create(os.path.join(*parts, "f"))
        except OSError:
            return False
        return True

    def done(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(self.where)


def probe_dir(root: str, linked: str | None = None) -> str:
    """The probe's folder: in the root's `.musikata/sync/`, or hidden in a linked folder (the
    folder under the root, with /)."""
    if linked is None:
        return os.path.join(root, ".musikata", "sync", PROBE_DIR)
    return os.path.join(root, *linked.split("/"), LINKED_PROBE)
