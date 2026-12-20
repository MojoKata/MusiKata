"""Which change wins (A8.11, R20.21): what every copy's library becomes from the same entries,
whatever order they came in, and what lost, kept for the listings. Plain data in and out: the
library before the entries (`Library`, a folder model: each path's file with its whole hash, audio
hash, fields and non-sound fingerprint, and the values kept beside the files), the entries applied
(`log.Entry`), and those marked ahead; out comes the library they make (`Outcome`), the files a rule
sends to the trash, what lost (`Conflict`, which `listings` turns into listings) and the changes
that named nothing here.

    out = land(base, entries, ahead)     # the same on every copy holding the same entries
    out.library.files["Lumen Drift/Glass Harbor/04 Signal Fires.flac"].fields["year"]
    out.trashed, out.conflicts, out.passed
    write_list(lines, wanted)            # a playlist's new list over the lines its file holds

**Before and after.** Entry `e` came before `f` when `f`, or an entry `f` had seen, had seen it:
`f.seen[e.log] >= e.n`, `f` later in `e`'s log, or so through the entries held (`Causal.past`, the
closure of `seen` over them), since a copy may apply an entry before one it had seen (A8.10:
applying never waits for order between logs). Two entries neither of which came before the other
were made apart. **Latest** is the later `time`, then the greater log identity as text.

**The base is every copy's alike.** `land` trusts the library before the entries to be identical
on every copy (its paths in one form, each file's hashes and added time, its values), as the
snapshot and the log make it; a base that differs gives a library that differs, so the engine
checks it (#179's engine slice). Paths and the keys of values are taken in NFC whatever form the
base or an entry gives them.

**One order for a set.** The entries are landed one by one in an order worked out from the set
alone: by how much each had seen (the sum of its past), which puts every entry after those it came
after, then latest last. So any order of arrival, and any entry twice, gives the same library; the
rules below never ask which came first among entries made apart, only which is latest.

**What each change does** (A8.10's kinds; the changes of other kinds are other modules', and
passed by here). A song is named as A2.8 does, by path and audio hash (a file that isn't a song, by
path and whole hash), and found as its author knew it. A file is named by the entry that put its
bytes there (the base's path, a `file` entry, a `replace`'s new file), the same in every view (rule
B): when the hash a change names is or was held by more than one file, the song is the file at its
path in its author's own view (the base and what it had seen, landed alike), found here by that
entry; else by a name (path and hash) it was known by in the entries that author had seen (where
the base had it, where an entry put it or moved it, a losing move's `to` included, the latest
such); else by its hash alone, when one file holds it (several: passed by, as which is meant can't
be told); else the file at the path (replaced since):

- `tags` sets fields (`fields`, null clearing one), `rating` the field `rating` (`stars`): **per
  field**, each field's values kept while no later entry replaced them after seeing them (its
  **frontier**): the latest lands, every other is lost and listed;
- `move` (`from`, `to`, `hash`) sets the song's place, a field as any: the latest move lands,
  the song taken there whichever move landed last; one entry's moves land together (a swap, a
  run numbered up by one), every song leaving freed before any arrives;
- `file` (`path`, `sha256`, `size`, `hash` for a song, `fields`, `nonsound`, `added`) places a new
  file, `replace` (`path`, `hash`, `new`: the new file's) the song's new audio at its path, its old
  file to the trash; `outside` (`path`, `hash`, `sha256`, `nonsound`) the whole hash and non-sound
  fingerprint a change outside MusiKata's fields left (its field `outside`), kept only while it
  names the song's audio: a replacement and an outside change made apart keep both files (the
  old one changed, placed when it was, and the new rip, two files at one path), one naming audio
  the song never held is passed by; a field, a rating or a trash made without seeing the
  replacement that split a song lands on both its files, each judged by its own changes;
- **two files at one path**, placed there by a `file`, `replace` or `move` with different content:
  both kept, the later placed renamed (`renamed`) after its entry's `name`, the one from before the
  log the earliest; one file only when a `file` entry puts the same bytes (whole hash) where a file
  was put (by the base or a `file` entry) and nothing changed since, counting from its earliest
  add, a value kept beside it the two gave otherwise listed, the second file reported in the
  trash; a move never makes two files one.
  Two `replace`s of one song made apart are two files at its path;
- `trash` (`path`, `hash`): the song goes to the trash unless a change that keeps it (`tags`,
  `rating`, `move`, `replace`, `outside`) was made apart from the trash, or after it; then the
  change wins, the song stays (and goes back to the copy that removed it) and it is listed. When the
  file under a plain name goes to the trash, the earliest added of the files renamed from it takes
  the plain name back;
- `settings`, `exclude` and `include`, `dismiss` and `restore`, `rule`, `colour` and `playlist`
  (an ordinary playlist's whole list, each line a path and audio hash) each set one value kept
  beside the files (`Library.values`, by scope and key): the latest lands, the others are listed.
  None of them keeps a song from a trash;
- an entry marked ahead (A8.10) that lands a value over another is listed with the value it
  replaced;
- `settle` (`field`, `key`, `listing`, `entries`, `songs`, `value`: a choice on a listing,
  `listings.settle_change`) sets the value chosen on the songs it names (or the value beside the
  files its key names) as a change of that field does, made after seeing the listing: it closes
  every value its author had seen, and a value set apart from it stays, listed with the choice
  among its rows; two made apart are two values, the latest landed. Its trash listing's choice is
  `trash` (a trash) or a kept row (a change that keeps the song); its files at one path's, the
  files kept, each other file its author had seen sent to the trash, so two made apart keep every
  file either kept, listed again. A missing song's choice `trash` is a trash; `send` changes
  nothing here (its computer fetches it back, `listings.away`). A place chosen, or a field, keeps
  no song from a trash. The many-deletes hold's (`deletes`) is `apply`'s;
- `unsettle` (a choice's Undo: `settle`, the one it undoes, and `rows`, the listing's values)
  puts the rows' values back on the songs it names, each with its entry, as they were before the
  choice; for a trash or files at one path, it takes back what its settle judged.

**Listings as data.** A `Conflict` is one song's field (or `place`, `trash`, `files`, a value's
scope) with every value of its frontier: each entry's value, its computer and time, and whether it
landed. A value replaced by an entry made after seeing it is in none. `listings` groups them (the
same entries over several songs, one listing) and keeps them in `listings.json`.

A change that isn't its kind's shape, or names nothing here, is passed by (`Passed`): an entry
is data from another computer, so nothing in it raises."""

from __future__ import annotations

import dataclasses
import json
import posixpath
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from musikata_core import patterns
from musikata_core.sync import log as logs
from musikata_core.sync import names

Ref = tuple[str, int]  # an entry: its log identity and number

# what a conflict is about, beside a tag's name
RATING, PLACE, TRASH, FILES, OUTSIDE = "rating", "place", "trash", "files", "outside"
MISSING = "missing"  # a listing of a file a scan found gone (`listings.missing`)
# the scopes of the values kept beside the files (`Library.values`), each set by its kinds;
# `colour`, British, as the listings already written have it
SETTING, EXCLUDED, DISMISSED, RULE, COLOR, LIST = (
    "setting", "excluded", "dismissed", "rule", "colour", "list"
)  # fmt: skip
SCOPES = frozenset({SETTING, EXCLUDED, DISMISSED, RULE, COLOR, LIST})
_BY_PATH = frozenset({EXCLUDED, RULE, LIST})  # the scopes whose key is a path under the root
KEEPING = frozenset({logs.TAGS, logs.RATING, logs.MOVE, logs.REPLACE, logs.OUTSIDE})
CHOICES = frozenset({logs.SETTLE, logs.UNSETTLE})
# the listings whose choices other modules read: the many-deletes hold's (`apply.DELETES`), and a
# name some copy can't make (`listings.NAMED`: never settled, Rename everywhere renames)
ELSEWHERE = frozenset({"deletes", "name"})
NAME_MAX = 64  # characters of a computer's name a rename puts in
NAME_BYTES = 100  # and bytes of UTF-8: with the extension, room is left for the name's start
EXT_MAX = 16  # characters of an extension kept as one; past it, a dot in the name
NO_NAME = "Another computer"  # a rename's name when its computer's cleans to nothing

# a value's change: its kind's scope, the key's field in the change, the value's
_VALUES: dict[str, tuple[str, str, Callable[[Mapping[str, Any]], Any]]] = {
    logs.SETTINGS: (SETTING, "setting", lambda c: c.get("value")),
    logs.EXCLUDE: (EXCLUDED, "path", lambda c: True),
    logs.INCLUDE: (EXCLUDED, "path", lambda c: False),
    logs.DISMISS: (DISMISSED, "key", lambda c: True),
    logs.RESTORE: (DISMISSED, "key", lambda c: False),
    logs.RULE: (RULE, "path", lambda c: c.get("rule")),
    logs.COLOR: (COLOR, "computer", lambda c: c.get("colour")),
}


def nfc(path: str) -> str:
    return unicodedata.normalize("NFC", path)


def name_key(path: str) -> str:
    """The key under which two paths are one name, under the strictest rule (A8.15): NFC, case
    set aside."""
    return nfc(path).casefold()


def canonical(value: Any) -> str:
    """A value in one form, to compare and to group by."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


# ---------- the folder model


@dataclass(frozen=True)
class File:
    """A file in the folder: its whole hash (`sha256`), size, audio hash (a song's), MusiKata's
    fields as it holds them (a rating among them), the fingerprint of what isn't sound and isn't
    MusiKata's (`nonsound`, A8.14), when it was added (UTC ms), and `origin`, the whole hash it
    arrived with: the same file through edits, moves and changes outside MusiKata's fields."""

    sha256: str
    size: int = 0
    hash: str | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)
    nonsound: str | None = None
    added: int = 0
    origin: str = ""

    def __post_init__(self) -> None:
        if not self.origin:
            object.__setattr__(self, "origin", self.sha256)

    @property
    def ident(self) -> str:
        """What an entry names it by beside its path: its audio hash, else its whole hash."""
        return self.hash or self.sha256


@dataclass(frozen=True)
class Library:
    """A library: each path's file, and the values kept beside the files by scope and key (a
    setting, an exclusion, a dismissal, a smart playlist's rule, a member's color, an ordinary
    playlist's list as a tuple of (path, hash) lines)."""

    files: Mapping[str, File] = field(default_factory=dict)
    values: Mapping[tuple[str, str], Any] = field(default_factory=dict)


# ---------- before and after


@dataclass(frozen=True)
class _E:
    """An entry as the merge reads it."""

    ref: Ref
    computer: str
    time: int
    kind: str
    name: str
    changes: tuple[Any, ...]
    ahead: bool

    @property
    def latest(self) -> tuple[int, str, int]:
        return (self.time, self.ref[0], self.ref[1])


class Causal:
    """Before and after among a set of entries: each one's **past**, every log's highest number it
    came after, through the `seen` of the entries held."""

    def __init__(self, entries: Iterable[logs.Entry]) -> None:
        self.entries: dict[Ref, logs.Entry] = {}
        for e in sorted(entries, key=lambda e: (e.log, e.n, e.fingerprint)):
            self.entries.setdefault((e.log, e.n), e)  # a fork's other bytes: one, the same
        self.held: dict[str, list[int]] = {}
        for log, n in sorted(self.entries):
            self.held.setdefault(log, []).append(n)
        self._past: dict[Ref, dict[str, int]] = {}
        self._order: list[Ref] | None = None

    def _held_at(self, log: str, n: int) -> Ref | None:
        """The entry held of `log` numbered `n` or the nearest below it (what it had seen, the
        entries since dropped aside)."""
        ns = self.held.get(log, [])
        lo, hi = 0, len(ns)
        while lo < hi:
            mid = (lo + hi) // 2
            if ns[mid] <= n:
                lo = mid + 1
            else:
                hi = mid
        return (log, ns[lo - 1]) if lo else None

    def _direct(self, ref: Ref) -> tuple[dict[str, int], list[Ref]]:
        e = self.entries[ref]
        seen = dict(e.seen or {})
        seen[e.log] = e.n - 1  # its own log: those before it, whatever its `seen` says
        deps = [d for log, n in sorted(seen.items()) if n and (d := self._held_at(log, n))]
        return seen, deps

    def past(self, ref: Ref) -> dict[str, int]:
        """Every log's highest number the entry came after (its own log's, those before it)."""
        stack, visiting = [ref], set()
        while stack:
            r = stack[-1]
            if r in self._past:
                stack.pop()
                continue
            seen, deps = self._direct(r)
            visiting.add(r)
            waiting = [d for d in deps if d not in self._past and d not in visiting]
            if waiting:
                stack.extend(waiting)
                continue
            for d in deps:  # one an entry claims in a loop (no true log makes one) adds nothing
                for log, n in self._past.get(d, {}).items():
                    seen[log] = max(seen.get(log, 0), n)
            self._past[r] = seen
            visiting.discard(r)
            stack.pop()
        return self._past[ref]

    def before(self, a: Ref, b: Ref) -> bool:
        """Whether `a` came before `b` (`b` made after seeing it)."""
        return a != b and self.past(b).get(a[0], 0) >= a[1]

    def apart(self, a: Ref, b: Ref) -> bool:
        """Whether `a` and `b` were made without seeing each other."""
        return a != b and not self.before(a, b) and not self.before(b, a)

    def order(self) -> list[Ref]:
        """The one order of the set every copy lands it in: each entry after those it came after
        (its past's sum is greater), then the latest last."""
        if self._order is not None:
            return self._order
        entries = self.entries

        def key(r: Ref) -> tuple[int, int, str, int]:
            e = entries[r]
            return (sum(self.past(r).values()), e.time or 0, r[0], r[1])

        self._order = sorted(entries, key=key)
        return self._order


# ---------- what is kept of a value


@dataclass(frozen=True)
class Item:
    """One entry's value: who set it, when, and the value; for an entry marked ahead, the value it
    replaced (`replaced`, None when none was there)."""

    ref: Ref
    computer: str
    time: int
    value: Any
    kind: str = ""
    replaced: Any = field(default=None, compare=False)  # this copy's mark of ahead


@dataclass(frozen=True)
class Conflict:
    """Values set apart, all kept for a listing: one song's field (`field`: a tag's name, `rating`,
    `outside`, `place`, `trash`, `files`) or one value beside the files (`field` its scope, `key`
    its key). `song` is the song's path and hash now (`files`: the plain path, and no hash);
    `items` each value with its entry, the one landed first (none for `files`, where all stay);
    `ahead`: an entry marked ahead landed its value over `items[1]`'s, which it may have seen;
    `trashed`: the song went to the trash since, `song` where it was then (another file may be
    there now)."""

    field: str
    song: tuple[str, str | None] | None
    key: str | None
    items: tuple[Item, ...]
    landed: bool = True
    ahead: bool = False
    trashed: bool = False  # its song went to the trash since: `song` is where it was


@dataclass(frozen=True)
class Passed:
    """A change passed by: its entry, its place among the entry's changes, and why."""

    ref: Ref
    index: int
    why: str


@dataclass(frozen=True)
class Trashed(File):
    """A file a rule sent to the trash (Move to trash, a song's old audio), as it was and where;
    `by`, the entry that sent it (the earliest trash standing, the replacement, the outside change
    that won: the many-deletes hold counts by its computer, A8.13), and `names`, each name (path
    and hash) the file was known by."""

    path: str = ""
    by: Item | None = field(default=None, compare=False)
    names: frozenset[tuple[str, str]] = field(default=frozenset(), compare=False)


@dataclass(frozen=True)
class Outcome:
    """What the entries make of the library: the files and values (`library`), the files a rule
    moved to the trash, each with where it was (Move to trash, a song's old audio; a file of the
    same bytes as one that stays included), what lost (`conflicts`), the changes
    passed by, for each path the paths and hashes its file was ever named by (`names`), those
    the files in the trash were (`gone`), and each file renamed beside another at one path,
    with that plain path, which it takes back when the other goes (`renamed`)."""

    library: Library
    trashed: tuple[Trashed, ...]
    conflicts: tuple[Conflict, ...]
    passed: tuple[Passed, ...]
    names: Mapping[str, frozenset[tuple[str, str]]]
    gone: frozenset[tuple[str, str]] = frozenset()
    renamed: Mapping[str, str] = field(default_factory=dict)  # each file renamed: its plain path


# ---------- the rename


def _cut(text: str, chars: int, size: int) -> str:
    """`text` cut to at most `chars` characters and `size` bytes of UTF-8 (none below 0), whole
    characters."""
    text = text[: max(chars, 0)]
    while len(text.encode("utf-8")) > max(size, 0):
        text = text[:-1]
    return text


def suffix_name(name: str) -> str:
    """A computer's display name as a rename puts it in: R12.1.1's replacements under the
    strictest rule (refused characters to `_`, no dots or spaces at its ends, a device name given
    a `_`), at most NAME_MAX characters and NAME_BYTES bytes, NO_NAME when nothing is left."""
    cleaned = patterns.clean_part(name)
    return _cut(cleaned, NAME_MAX, NAME_BYTES).rstrip(" .") or NO_NAME


def renamed(path: str, name: str, taken: Callable[[str], bool]) -> str:
    """`path` with ` (<name>)` before its extension, ` (<name> 2)`, ` (<name> 3)` and on while the
    name is `taken` (asked by `name_key`); its last part cut to the strictest length (R12.1.1's 120
    characters and 255 bytes) at the end of the name before the suffix. An "extension" past
    EXT_MAX characters is the name's, and a trailing dot or space is dropped (Windows drops them),
    so the suffix always fits."""
    folder, last = posixpath.split(nfc(path))
    stem, ext = posixpath.splitext(last.rstrip(" ."))
    if len(ext) > EXT_MAX:
        stem, ext = stem + ext, ""
    who = suffix_name(name)
    k = 1
    while True:
        suffix = f" ({who})" if k == 1 else f" ({who} {k})"
        tail = suffix + ext
        head = _cut(
            stem,
            patterns.PART_MAX - len(tail),
            patterns.BYTES_MAX - len(tail.encode("utf-8")),
        )
        out = posixpath.join(folder, head + tail)
        if not taken(name_key(out)):
            return out
        k += 1


# ---------- a playlist's list over its lines


def write_list(
    lines: Sequence[tuple[str, str | None, Any]], wanted: Sequence[tuple[str, str | None]]
) -> list[tuple[str, str | None, Any]]:
    """A playlist's new list (`wanted`: each line's path and audio hash) written over the lines its
    file holds (each a path, a hash, and what the file keeps with it: its `#EXTINF`, comments):
    each wanted line takes the file's line for its song, matched by path and hash, then by hash
    (a song moved), then by path (its audio replaced), each in turn (a song listed twice keeps
    its own lines in their order), keeping what the file kept with it; a line not matched is new
    (None kept). Each match is looked up, never searched for."""
    keys: list[Callable[[str, str | None], Any]] = [
        lambda p, h: (nfc(p), h) if h is not None else None,
        lambda p, h: h,
        lambda p, h: nfc(p),
    ]
    used: set[int] = set()
    out: list[tuple[str, str | None, Any] | None] = [None] * len(wanted)
    for key in keys:
        free: dict[Any, list[int]] = {}
        for j, line in enumerate(lines):
            k = key(line[0], line[1])
            if j not in used and k is not None:
                free.setdefault(k, []).append(j)
        for k_list in free.values():
            k_list.reverse()  # popped from the end: the first line first
        for i, (path, h) in enumerate(wanted):
            k = key(path, h)
            if out[i] is not None or k is None:
                continue
            spare = free.get(k)  # each line in one list a pass: taken once
            if spare:
                j = spare.pop()
                used.add(j)
                out[i] = (path, h, lines[j][2])
    return [o if o is not None else (w[0], w[1], None) for o, w in zip(out, wanted, strict=True)]


# ---------- landing


class _Bad(ValueError):
    """A change that isn't its kind's shape."""


def _str(c: Mapping[str, Any], key: str) -> str:
    v = c.get(key)
    if not isinstance(v, str) or not v:
        raise _Bad(f"{key} isn't text")
    return v


# One check of a path a change or a row may name (`names.problem`: under the root, with `/`
# between its parts, none of them empty, `.` or `..`, no drive, backslash or NUL, as
# `history.under_root`, and not in the root's `.musikata` in any case or Unicode form, nor as
# Windows reads it), for the merge's changes, the record's and a snapshot's rows and the plan.
path_wrong = names.problem


def _path(c: Mapping[str, Any], key: str) -> str:
    """A path a change names, NFC (`path_wrong`); else _Bad, the change passed by."""
    v = _str(c, key)
    if path_wrong(v) is not None:
        raise _Bad("isn't a path under the root")
    return nfc(v)


def _opt_str(c: Mapping[str, Any], key: str) -> str | None:
    v = c.get(key)
    if v is not None and not isinstance(v, str):
        raise _Bad(f"{key} isn't text")
    return v or None


def _lines(v: Any) -> list[list[Any]]:
    """An ordinary playlist's list: each line a path and an audio hash (or None)."""
    if not isinstance(v, list) or not all(
        isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
        and (x[1] is None or isinstance(x[1], str)) for x in v
    ):  # fmt: skip
        raise _Bad("lines isn't a list of paths and hashes")
    return [list(x) for x in v]


def _ref(v: Any) -> Ref:
    if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0]
            and type(v[1]) is int and v[1] > 0):  # fmt: skip
        raise _Bad("isn't an entry: a log and a number")
    return (v[0], v[1])


def _chosen(name: str, v: Any) -> Any:
    """A song's value a settle chooses, in its field's shape: a place a path under the root, an
    outside change its whole hash and fingerprint, a rating a number or none."""
    if name == PLACE:
        return _path({"to": v}, "to")
    if name == OUTSIDE:
        if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0]
                and (v[1] is None or isinstance(v[1], str))):  # fmt: skip
            raise _Bad("value isn't a whole hash and a fingerprint")
        return (v[0], v[1])
    if name == RATING and v is not None and type(v) is not int:
        raise _Bad("value isn't a rating")
    return v


@dataclass(frozen=True)
class _RowOf:
    """A row an unsettle carries: its value, entries and computers, time and songs."""

    value: Any
    entries: tuple[Ref, ...]
    computers: tuple[str, ...]
    time: int | None
    songs: frozenset[tuple[str, str | None]]


def _rows(v: Any) -> list[_RowOf]:
    """An unsettle's `rows`, as `listings.json` writes a listing's."""
    if not isinstance(v, list) or not v:
        raise _Bad("rows isn't a list of rows")
    out = []
    for r in v:
        if not isinstance(r, dict) or "value" not in r:
            raise _Bad("a row without its value")
        entries, computers, songs = r.get("entries", []), r.get("computers", []), r.get("songs", [])
        if not (isinstance(entries, list) and isinstance(computers, list)
                and all(isinstance(x, str) for x in computers) and isinstance(songs, list)
                and all(isinstance(s, dict) for s in songs)):  # fmt: skip
            raise _Bad("a row not of its shape")
        try:
            time = logs._ms(r["time"]) if r.get("time") is not None else None
        except logs.EntryError:
            raise _Bad("a row's time isn't a time") from None
        named = frozenset((_path(s, "path"), _opt_str(s, "hash")) for s in songs)
        refs = tuple(_ref(x) for x in entries)
        out.append(_RowOf(r["value"], refs, tuple(computers), time, named))
    return out


def _covers(r: _RowOf, song: tuple[str, str | None] | None) -> bool:
    return song is None or song in r.songs


def _fields(c: Mapping[str, Any], key: str = "fields") -> dict[str, Any]:
    v = c.get(key, {})
    if not isinstance(v, dict):
        raise _Bad(f"{key} isn't an object")
    return dict(v)


def _file(c: Mapping[str, Any], when: int) -> File:
    size = c.get("size", 0)
    if type(size) is not int or size < 0:
        raise _Bad("size isn't a number")
    added = c.get("added")
    try:
        at = logs._ms(added) if added is not None else when
    except logs.EntryError:
        raise _Bad("added isn't a time") from None
    fields = {k: v for k, v in _fields(c).items() if v is not None}
    return File(
        _str(c, "sha256"), size, _opt_str(c, "hash"), fields, _opt_str(c, "nonsound"), at
    )  # fmt: skip


@dataclass
class _Song:
    """A file while the entries land: where it is, its content, each field's frontier, and the
    trashes and keeping changes made of it."""

    sid: int
    path: str
    file: File
    placer: _E | None
    fields: dict[str, list[Item]] = field(default_factory=dict)
    place: list[Item] = field(default_factory=list)
    outside: list[Item] = field(default_factory=list)
    replaces: list[_E] = field(default_factory=list)
    trashes: list[_E] = field(default_factory=list)
    keeps: list[_E] = field(default_factory=list)
    trashed: bool = False
    plain: str | None = None  # the path it was renamed from
    names: set[tuple[str, str]] = field(default_factory=set)
    files_with: str | None = None  # the plain path of the files at one path it is among
    old: list[tuple[File, _E | None]] = field(default_factory=list)  # replaced: file, placer
    born: tuple[Any, ...] = ()  # where it came from: the base's path, the entry that added it
    standing: list[_E] = field(default_factory=list)  # its trashes after every keeping change
    adds: list[_E] = field(default_factory=list)  # the file entries found one file in it
    settles: list[_E] = field(default_factory=list)  # the choices of its trash listing
    by_files: set[Ref] = field(default_factory=set)  # the choices of its files at one path
    chose: dict[Ref, Any] = field(default_factory=dict)  # a choice that kept it: the row chosen
    outside_lost: list[Item] = field(default_factory=list)  # outside values apart, settled


def _touches(e: logs.Entry) -> tuple[set[str], set[str]]:
    """The folders (by name key) and the hashes (audio or whole) an entry's changes name."""
    folders, hashes = set(), set()
    for c in e.obj.get("changes") or ():
        if not isinstance(c, dict):
            continue
        parts = [c, c.get("new")]
        if e.kind in CHOICES:  # a choice's songs, the files it keeps, the places it chooses
            rows: list[Any] = c["rows"] if isinstance(c.get("rows"), list) else []
            values = [c.get("value"), *(r.get("value") for r in rows if isinstance(r, dict))]
            for v in [*values, c.get("songs")]:
                if isinstance(v, list):
                    parts += v
                elif isinstance(v, str) and c.get("field") == PLACE:
                    folders.add(name_key(posixpath.dirname(v)))
        for part in parts:
            if not isinstance(part, dict):
                continue
            for k in ("path", "from", "to"):
                if isinstance(part.get(k), str):
                    folders.add(name_key(posixpath.dirname(part[k])))
            for k in ("hash", "sha256"):
                if isinstance(part.get(k), str):
                    hashes.add(part[k])
    return folders, hashes


class _Views:
    """What every landing of one set shares: each entry's author's view, worked out once (a view
    is a function of the base, the set and its entry alone, so the landing and every view inside
    it take the same one), and the base and the entries indexed by the folders and hashes they
    name, so a view lands only what can touch the files its entry names."""

    def __init__(self, base: Library, causal: Causal) -> None:
        self.base, self.causal = base, causal
        self.views: dict[Ref, _Landing] = {}
        self._index: tuple[dict[str, list[Any]], dict[str, list[Any]]] | None = None

    def _indexed(self) -> tuple[dict[str, list[Any]], dict[str, list[Any]]]:
        """Each folder's and each hash's base files (a path) and entries (a Ref)."""
        if self._index is None:
            by_folder: dict[str, list[Any]] = {}
            by_hash: dict[str, list[Any]] = {}
            for p, f in self.base.files.items():
                by_folder.setdefault(name_key(posixpath.dirname(p)), []).append(p)
                for h in {f.ident, f.sha256}:
                    by_hash.setdefault(h, []).append(p)
            for ref, e in self.causal.entries.items():
                if _read(e, ()) is None:
                    continue  # one no landing lands
                folders, hashes = _touches(e)
                for d in folders:
                    by_folder.setdefault(d, []).append(ref)
                for h in hashes:
                    by_hash.setdefault(h, []).append(ref)
            self._index = by_folder, by_hash
        return self._index

    def scope(self, ref: Ref) -> tuple[Library, list[Ref]]:
        """What the view of `ref` needs: the base files and the entries `ref` came after that are
        joined to what `ref` names through the folders and hashes they share (a file reaches a
        folder or takes a hash only by an entry naming both, or as the base held it), cut from the
        whole base, so a view worked out inside another is the one worked out here. Nothing else
        can be found by, or moved onto, a name `ref` names."""
        by_folder, by_hash = self._indexed()
        before = self.causal.before
        folders, hashes = _touches(self.causal.entries[ref])
        todo: list[tuple[dict[str, list[Any]], str]] = [(by_folder, d) for d in folders]
        todo += [(by_hash, h) for h in hashes]
        files: set[str] = set()
        refs: set[Ref] = set()
        while todo:
            index, key = todo.pop()
            for x in index.get(key, ()):
                if isinstance(x, str):
                    if x in files:
                        continue
                    files.add(x)
                    f = self.base.files[x]
                    more: tuple[set[str], set[str]] = (
                        {name_key(posixpath.dirname(x))}, {f.ident, f.sha256}
                    )  # fmt: skip
                else:
                    if x in refs or not before(x, ref):
                        continue
                    refs.add(x)
                    more = _touches(self.causal.entries[x])
                for d in more[0] - folders:
                    folders.add(d)
                    todo.append((by_folder, d))
                for h in more[1] - hashes:
                    hashes.add(h)
                    todo.append((by_hash, h))
        cut = Library({p: self.base.files[p] for p in files}, self.base.values)
        return cut, [r for r in self.causal.order() if r in refs]


class _Landing:
    def __init__(
        self,
        base: Library,
        causal: Causal,
        ahead: Collection[Ref] = (),
        shared: _Views | None = None,
    ) -> None:
        self.causal = causal
        self.base, self.ahead = base, frozenset(ahead)
        self.shared = shared or _Views(base, causal)
        # the songs of each first birth (the base's path, the entry that added it): it, and the
        # files split off it by changes made apart
        self.kin: dict[tuple[Any, ...], list[int]] = {}
        self.change = 0  # the place of the change landing now in its entry
        self.songs: dict[int, _Song] = {}
        self.at: dict[str, int] = {}
        self.keys: dict[str, set[int]] = {}  # the songs at each name key (case twins: several)
        # each name a song was ever known by: its songs, each with the entry that named it so
        # (None: the base's); and each audio's (or whole hash's) songs
        self.named: dict[tuple[str, str], dict[int, dict[Ref | None, None]]] = {}
        self.hashed: dict[str, set[int]] = {}
        self.landing: Ref | None = None  # the entry landing now
        self.merged: dict[int, int] = {}  # a file found one with another: which
        # each old file a replacement took off, the replacement, and the song
        self.replaced: list[tuple[str, File, _E, int]] = []
        self.values: dict[tuple[str, str], list[Item]] = {}
        self.passed: list[Passed] = []
        self.base_values = {(sc, nfc(k)): v for (sc, k), v in base.values.items()}
        self.groups: dict[str, list[int]] = {}  # files at one path: their songs
        self.read: dict[Ref, _E] = {}  # the entries landed, as read
        self.renamed_from: dict[str, set[int]] = {}  # each plain path: the songs renamed from it
        # rule B: each file by the entry that put its bytes there (the base's path, a `file`
        # entry, a `replace`'s new file), the same in every view: its key, each key's file, a
        # file found one with another (its key, the other's), and each replaced file's key
        self.made_by: dict[int, tuple[Any, ...]] = {}
        self.by_key: dict[tuple[Any, ...], int] = {}
        self.alias: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        self.old_keys: dict[int, list[tuple[File, tuple[Any, ...]]]] = {}
        # each song a replacement split in two (made apart from another replacement or from an
        # outside change): the replacement, the old file's song and the new rip's
        self.splits: list[tuple[_E, int, int]] = []
        self.judged: dict[Ref, list[int]] = {}  # a choice of a trash or files: the songs it judged
        self._base = True  # the base's songs keep their paths
        for path in sorted(base.files, key=lambda p: (nfc(p), p)):
            self._new(nfc(path), base.files[path], None)
        self._base = False

    # ----- songs and their paths

    def _new(self, path: str, f: File, placer: _E | None) -> _Song:
        """A song at `path`; one from the base keeps its path beside a name one with it but for
        case (a folder from a filesystem that tells case apart: two songs, as there)."""
        s = _Song(len(self.songs), path, f, placer)
        self.songs[s.sid] = s
        s.born = ("base", path) if self._base else ("file", self.landing, self.change)
        self.kin.setdefault(s.born, []).append(s.sid)
        self._name(s)
        if self._base and path not in self.at:
            self._occupy(s, path)
        else:
            self._put(s, path, join=not self._base)
        if s.sid in self.merged:  # the file already there: one file, known by both entries
            self.alias[s.born] = self.made_by[self._live(s.sid).sid]
        else:
            self._key(s.sid, s.born)
        return s

    def _key(self, sid: int, key: tuple[Any, ...]) -> None:
        self.made_by[sid] = key
        self.by_key[key] = sid

    def _name(self, s: _Song) -> None:
        s.names.add((s.path, s.file.ident))
        self._learn(s, s.path, s.file.ident)
        self.hashed.setdefault(s.file.ident, set()).add(s.sid)

    def _learn(self, s: _Song, path: str, ident: str) -> None:
        """`s` known by the name (`path`, `ident`) from the entry landing now on."""
        s.names.add((path, ident))
        self.named.setdefault((path, ident), {}).setdefault(s.sid, {})[self.landing] = None

    def _live(self, sid: int) -> _Song:
        while sid in self.merged:
            sid = self.merged[sid]
        return self.songs[sid]

    def _taken(self, key: str) -> bool:
        return bool(self.keys.get(key))

    def _free(self, s: _Song) -> None:
        if self.at.get(s.path) == s.sid:
            del self.at[s.path]
            key = name_key(s.path)
            self.keys[key].discard(s.sid)
            if not self.keys[key]:
                del self.keys[key]

    def _occupy(self, s: _Song, path: str) -> None:
        s.path = path
        self.at[path] = s.sid
        self.keys.setdefault(name_key(path), set()).add(s.sid)
        self._name(s)

    def _occupant(self, s: _Song, path: str) -> _Song | None:
        """Another song at `path`, or at a name one with it but for case or Unicode form (the
        strictest rule, A8.15), else None."""
        sid = self.at.get(path)
        if sid is not None and sid != s.sid:
            return self.songs[sid]
        others = sorted(x for x in self.keys.get(name_key(path), ()) if x != s.sid)
        return self.songs[others[0]] if others else None

    @staticmethod
    def _placed(s: _Song) -> tuple[int, str, int, int]:
        """When `s` was placed where it is, to tell the later of two files: a file from before the
        log the earliest, then the latest of the entries that placed them."""
        return (*(s.placer.latest if s.placer else (-1, "", 0)), s.sid)

    def _put(self, s: _Song, path: str, join: bool = False) -> None:
        """`s` at `path`: placed by a file entry (`join`) on a file of the same bytes unchanged
        since, one file with it; else the later of the two renamed (a move never makes two files
        one: they may have been changed apart)."""
        o = self._occupant(s, path)
        if o is None:
            self._occupy(s, path)
            return
        if join and o.path == path and self._unchanged(o) and o.file.sha256 == s.file.sha256:
            self._merge(s, o)
            return
        group = self.groups.setdefault(path, [])
        for x in (o, s):
            if x.sid not in group:
                group.append(x.sid)
            x.files_with = path
        later, earlier = (s, o) if self._placed(s) > self._placed(o) else (o, s)
        target = path
        if earlier is s:
            target = o.path  # its own name, a case twin's spelling kept
            self._free(o)
            self._occupy(s, path)
        self._renamed(later, target)
        name = later.placer.name if later.placer else ""
        self._occupy(later, renamed(target, name, self._taken))

    @staticmethod
    def _unchanged(s: _Song) -> bool:
        """Whether `s` is where it was put (the base's, or a file entry's), and nothing changed
        its bytes since (no field, no outside change, not replaced, not moved there)."""
        put = s.placer is None or s.placer.kind == logs.FILE
        return put and not s.fields and not s.outside and s.file.sha256 == s.file.origin

    def _renamed(self, s: _Song, plain: str | None) -> None:
        """`s` renamed from `plain` (None: no longer), indexed by it for the plain name's return."""
        if s.plain is not None:
            self.renamed_from[s.plain].discard(s.sid)
        s.plain = plain
        if plain is not None:
            self.renamed_from.setdefault(plain, set()).add(s.sid)

    def _merge(self, s: _Song, into: _Song) -> None:
        """`s`, just added, is the file already at its path (the same bytes, unchanged since): one
        file, counting from its earliest add. A value kept beside it that the two adds gave
        otherwise (a rating) is set as two changes made apart: the latest lands, both listed."""
        self._free(s)
        self.merged[s.sid] = into.sid
        if s.file.added < into.file.added:
            into.file = File(**{**into.file.__dict__, "added": s.file.added})
        for known in sorted(s.names):
            self._learn(into, *known)
        theirs, mine = into.file.fields, s.file.fields
        for key in sorted(set(theirs) | set(mine)):
            if canonical(theirs.get(key)) == canonical(mine.get(key)):
                continue
            had = []
            if into.placer is not None:
                p = into.placer
                had = [Item(p.ref, p.computer, p.time, theirs.get(key), p.kind)]
            assert s.placer is not None  # a file entry's
            into.fields[key] = self._set(had, s.placer, mine.get(key), theirs.get(key))
        for add in (into.placer, s.placer):  # each add, for a trash made apart from it: listed
            if add is not None and add.kind == logs.FILE and add not in into.adds:
                into.adds.append(add)

    def _resolve(self, path: str, ident: str | None) -> _Song | None:
        """The song the entry landing names: the one known by its name (path and hash) in its
        author's view, its name given by the base or an entry it had seen, the latest such
        (moved or replaced since; a losing move's `to` names its song too); else the one file of
        that hash (moved since, a path it was never known by); else the one at the path (replaced
        since). A hash several files hold, with no name to tell them apart, names none of them
        (_Bad: which is unknown, so nothing is guessed)."""
        path = nfc(path)
        sid = self.at.get(path)
        if ident is None:
            return None if sid is None else self.songs[sid]
        songs = {self._live(x).sid for x in self.hashed.get(ident, ())}
        if len(songs) > 1:
            found = self._by_entry(path, ident)  # rule B: an audio several files hold or held
            if found is not None:
                return found
        holders: dict[int, list[Ref | None]] = {}  # each live song known so: the entries that did
        for x, gave in self.named.get((path, ident), {}).items():
            holders.setdefault(self._live(x).sid, []).extend(gave)
        if len(holders) == 1:
            ((x, refs),) = holders.items()
            if any(self._saw(r) for r in refs):  # the one its author saw: no view to work out
                return self._split(self.songs[x], ident)
        if holders:
            seen = {x: [r for r in refs if self._saw(r)] for x, refs in holders.items()}
            seen = {x: refs for x, refs in seen.items() if refs}
            pool = seen or holders  # the audio one file's: the latest that named it so
            x = max(pool, key=lambda x: max(self._when(r) for r in pool[x]))
            return self._split(self.songs[x], ident)
        if len(songs) > 1:  # and not in its author's view: which is unknown, nothing guessed
            raise _Bad("names audio several files hold: which is unknown")
        if songs:
            return self.songs[songs.pop()]
        return None if sid is None else self._split(self._live(sid), ident)

    def _by_entry(self, path: str, ident: str) -> _Song | None:
        """Rule B: the file at `path` with `ident` in the view of the author of the entry landing,
        found here by the entry that put its bytes there (replaced since apart from it: the file
        that holds them now); None when that view holds no such file there."""
        view = self._view()
        sid = view.at.get(path)
        if sid is None or view.songs[sid].file.ident != ident:
            return None
        key = view.made_by[sid]
        key = self.alias.get(key, key)
        here = self.by_key.get(key)
        if here is not None:
            return self._live(here)
        replaced = (
            x for x, olds in sorted(self.old_keys.items()) if any(k == key for _, k in olds)
        )
        other = next(replaced, None)  # every key is here or replaced here: the same entries landed
        return None if other is None else self._live(other)

    def _split(self, s: _Song, ident: str) -> _Song:
        """`s`, or the file split off it since that holds `ident` (changes made apart left two
        files: a change naming one's audio is that file's)."""
        if ident == s.file.ident or any(f.ident == ident for f, _ in s.old):
            return s
        kin = [self._live(x) for x in self.kin.get(_root(s.born), ())]
        tests: list[Callable[[_Song], bool]] = [
            lambda x: x.file.ident == ident,
            lambda x: any(f.ident == ident for f, _ in x.old),  # and replaced since
        ]
        return next((x for test in tests for x in kin if test(x)), s)

    def _view(self) -> _Landing:
        """The view of the author of the entry landing, worked out once for the set."""
        ref = self.landing
        assert ref is not None
        view = self.shared.views.get(ref)
        if view is None:
            view = self.shared.views[ref] = self._view_of(ref)
        return view

    def _view_of(self, ref: Ref) -> _Landing:
        """What the author of `ref` held when it made it: the base and the entries it had seen,
        landed in the one order; only those that can touch what `ref` names (`_Views.scope`)."""
        base, past = self.shared.scope(ref)
        view = _Landing(base, self.causal, self.ahead, self.shared)
        for r in past:
            e = _read(self.causal.entries[r], self.ahead)
            assert e is not None  # only those a landing lands are in its scope
            view.land(e)
        return view

    def _saw(self, ref: Ref | None) -> bool:
        """Whether the entry landing had seen `ref` (the base: always)."""
        return (
            ref is None
            or self.landing is None
            or ref == self.landing
            or (self.causal.before(ref, self.landing))
        )

    def _when(self, ref: Ref | None) -> tuple[int, int, str, int]:
        """Where `ref` falls in the order entries land in (the base first)."""
        if ref is None:
            return (-1, 0, "", 0)
        e = self.causal.entries[ref]
        return (sum(self.causal.past(ref).values()), e.time or 0, ref[0], ref[1])

    # ----- values

    def _frontier(self, frontier: list[Item], *items: Item) -> list[Item]:
        """The values kept once `items` are set: each kept while none set after seeing it."""
        out = list(frontier)
        for item in items:  # one entry setting a value twice: its later change
            out = [x for x in out if x.ref != item.ref and not self.causal.before(x.ref, item.ref)]
            out.append(item)
        return out

    @staticmethod
    def _winner(frontier: Sequence[Item]) -> Item:
        """The latest; of two libraries compared, what the kept one holds, until a change or a
        choice, made after seeing them or not (`_differ`)."""
        return max(frontier, key=lambda x: (x.kind != logs.DIFFERS, x.time, x.ref[0], x.ref[1]))

    def _differ(self, frontier: list[Item], e: _E, other: str, pair: Any) -> list[Item]:
        """A value two libraries compared hold otherwise (A8.12): the kept one's (`other`'s) and
        the author's own, both of the one entry, neither landed over the other."""
        if not isinstance(pair, list) or len(pair) != 2:
            raise _Bad("a value that differs isn't two")
        kept = [x for x in frontier if x.ref != e.ref and not self.causal.before(x.ref, e.ref)]
        return [*kept, Item(e.ref, other, e.time, pair[0], e.kind),
                Item(e.ref, e.computer, e.time - 1, pair[1], e.kind)]  # fmt: skip

    def _set(self, frontier: list[Item], e: _E, value: Any, old: Any = None) -> list[Item]:
        replaced = self._winner(frontier).value if frontier else old
        item = Item(e.ref, e.computer, e.time, value, e.kind, replaced if e.ahead else None)
        return self._frontier(frontier, item)

    def _now(self, s: _Song) -> File:
        """The file as its fields and changes have it now."""
        f = s.file
        fields = dict(f.fields)
        for name, frontier in s.fields.items():  # each set once at least
            fields[name] = self._winner(frontier).value
        sha, nonsound = f.sha256, f.nonsound
        if s.outside:
            sha, nonsound = self._winner(s.outside).value
        return File(sha, f.size, f.hash, {k: v for k, v in fields.items() if v is not None},
                    nonsound, f.added, f.origin)  # fmt: skip

    # ----- the kinds

    def land(self, e: _E) -> None:
        self.landing = e.ref
        self.read[e.ref] = e
        self.moving: dict[int, _Song] = {}  # this entry's moves' songs, placed at its end
        for i, c in enumerate(e.changes):
            self.change = i
            try:
                if not isinstance(c, dict):
                    raise _Bad("not an object")
                self._change(e, c)
            except _Bad as why:
                self.passed.append(Passed(e.ref, i, str(why)))
        if self.moving:
            self._go(list(self.moving.values()))
            for s in self.moving.values():
                if e.kind not in CHOICES:  # a place chosen keeps no song from a trash
                    self._keep(s, e)

    def _place(self, e: _E, c: Mapping[str, Any]) -> _Song:
        """A move's change: its song's place set (the latest move apart wins); its author knows
        it at `to`, by the audio it saw, winning or not."""
        s, to = self._song(c, "from"), _path(c, "to")
        self._learn(s, to, _opt_str(c, "hash") or s.file.ident)
        s.place = self._set(s.place, e, to, s.path)
        return s

    def _go(self, songs: list[_Song]) -> None:
        """Each song where its place's winner put it, all of one entry's moves at once (a swap,
        a run numbered up by one): every song leaving freed before any arrives. A song already
        there, or renamed from there, stays."""
        going = []
        for s in songs:
            win = self._winner(s.place)
            if win.value not in (s.path, s.plain):
                going.append((s, win))
        for s, win in going:  # (a place an unsettle put back, its entry dropped since: by it)
            s.placer = self.read.get(win.ref) or self.read[self.landing]  # type: ignore[index]
            if s.files_with is not None:  # off a name it was renamed to: no plain name back
                self.groups[s.files_with].remove(s.sid)
                self._renamed(s, None)
                s.files_with = None
            if s.trashed:
                s.path = win.value
            else:
                self._free(s)
        for s, win in going:
            if not s.trashed:
                self._put(s, win.value)

    def _song(self, c: Mapping[str, Any], key: str = "path") -> _Song:
        """The song a change names, known by that name from then on (the name its author saw it
        by, which another entry made there may name it by too)."""
        path, ident = _path(c, key), _opt_str(c, "hash")
        s = self._resolve(path, ident)
        if s is None:
            raise _Bad("names no song here")
        if ident:
            self._learn(s, path, ident)
        return s

    def _change(self, e: _E, c: Mapping[str, Any]) -> None:
        kind = e.kind
        if kind in _VALUES:
            scope, key_field, value_of = _VALUES[kind]
            key = _path(c, key_field) if key_field == "path" else nfc(_str(c, key_field))
            frontier = self.values.get((scope, key), [])
            old = self.base_values.get((scope, key))
            self.values[scope, key] = self._set(frontier, e, value_of(c), old)
        elif kind == logs.PLAYLIST:  # keys NFC, as every key beside the files
            key = _path(c, "path")
            frontier = self.values.get((LIST, key), [])
            old = self.base_values.get((LIST, key))
            self.values[LIST, key] = self._set(frontier, e, _lines(c.get("lines")), old)
        elif kind == logs.FILE:
            f, path = _file(c, e.time), _path(c, "path")
            self._learn(self._new(path, f, e), path, f.ident)  # where its author put it
        elif kind in (logs.TAGS, logs.RATING):
            s = self._song(c)
            if kind == logs.TAGS:
                fields = _fields(c)
            elif type(stars := c.get("stars")) is int:
                fields = {RATING: stars}
            else:
                raise _Bad("stars isn't a number")
            for x in (s, *self._also(s, e)):  # a split song: on both its files
                for name, value in sorted(fields.items()):
                    old = x.file.fields.get(name)
                    x.fields[name] = self._set(x.fields.get(name, []), e, value, old)
                self._keep(x, e)
        elif kind in CHOICES:
            self._choice(e, c)
        elif kind == logs.OUTSIDE:
            now, ident = (_str(c, "sha256"), _opt_str(c, "nonsound")), _opt_str(c, "hash")
            found = self._resolve(_path(c, "path"), ident)
            if found is not None and ident not in (
                None, found.file.ident, *(f.ident for f, _ in found.old)
            ):  # fmt: skip
                raise _Bad("names audio the song doesn't hold")
            s = self._song(c)
            if ident is not None and ident != s.file.ident:
                self._outside_old(s, e, ident, now)
                return
            s.outside = self._set(s.outside, e, now, (s.file.sha256, s.file.nonsound))
            self._keep(s, e)
        elif kind == logs.DIFFERS:
            self._differing(e, c)
        elif kind == logs.MOVE:
            s = self._place(e, c)
            self.moving[s.sid] = s
        elif kind == logs.REPLACE:
            s, new = self._song(c), c.get("new")
            if not isinstance(new, dict):
                raise _Bad("new isn't an object")
            f = _file(new, e.time)
            holder = self._replace(s, e, f)  # its author knows the new file where it named it
            self._learn(holder, _path(c, "path"), f.ident)
        elif kind == logs.TRASH:
            s = self._song(c)
            for x in (s, *self._also(s, e)):  # a split song: each file by its own keeping changes
                self._trash_by(x, e)
        # other kinds are other modules' (the cluster's, the record's): passed by

    def _differing(self, e: _E, c: Mapping[str, Any]) -> None:
        """A song, a playlist or a file two libraries compared hold otherwise: each field, its
        place, its list or its bytes as two values (`compare.differing`)."""
        other = _str(c, "with").lower()
        if "lines" in c:
            pair, key = c["lines"], _path(c, "path")
            if not isinstance(pair, list):
                raise _Bad("lines isn't two lists")
            lists = [_lines(x) for x in pair]
            self.values[LIST, key] = self._differ(self.values.get((LIST, key), []), e, other, lists)
            return
        s = self._song(c)
        for name, pair in sorted(_fields(c).items()):
            s.fields[name] = self._differ(s.fields.get(name, []), e, other, pair)
        if PLACE in c:
            s.place = self._differ(s.place, e, other, c[PLACE])
        if OUTSIDE in c:
            pair = c[OUTSIDE]
            if not isinstance(pair, list) or not all(
                isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) for v in pair
            ):
                raise _Bad("outside isn't two files")
            s.outside = self._differ(s.outside, e, other, [tuple(v) for v in pair])

    def _trash_by(self, s: _Song, e: _E) -> None:
        """`s` sent to the trash by `e`: standing when `e` came after every change that keeps it."""
        s.trashes.append(e)
        if all(self.causal.before(k.ref, e.ref) for k in s.keeps):
            s.standing.append(e)
        self._judge(s)

    # ----- a choice (settle) and its Undo (unsettle)

    def _choice(self, e: _E, c: Mapping[str, Any]) -> None:
        """A `settle` sets the value chosen as any change of its field does, made after seeing the
        listing (so it closes every value its author had seen, and one set apart from it stays,
        listed with it); an `unsettle` puts back the values its listing held (`rows`), or, for a
        trash or files at one path, takes back what its `settle` judged."""
        name = _str(c, "field")
        if name in ELSEWHERE:
            return  # the many-deletes hold's, `apply`'s
        undo = e.kind == logs.UNSETTLE
        rows = _rows(c.get("rows")) if undo else []
        if not undo and "value" not in c:
            raise _Bad("value missing")
        value = c.get("value")
        if name in SCOPES:
            key = _path(c, "key") if name in _BY_PATH else nfc(_str(c, "key"))
            frontier = self.values.get((name, key), [])
            if not undo:
                value = _lines(value) if name == LIST else value
                frontier = self._set(frontier, e, value, self.base_values.get((name, key)))
            else:
                frontier = self._restore(frontier, e, rows, None, name)
            if frontier:  # (an Undo with nothing to put back: none)
                self.values[name, key] = frontier
            return
        if c.get("key") is not None and name != MISSING:  # (its computer)
            raise _Bad("a song's listing has no key")
        if undo and name in (TRASH, FILES, MISSING):
            self._withdraw(_ref(c.get("settle")))
            return
        if name == FILES:
            self._keep_files(e, c, value)
            return
        songs = self._songs_of(c)
        if name == MISSING:  # a song missing on a computer: to the trash everywhere, or back to it
            for _, s in songs if value == TRASH else ():
                self.judged.setdefault(e.ref, []).append(s.sid)
                self._trash_by(s, e)
            return
        if name == TRASH:
            if not isinstance(value, str):
                raise _Bad("value isn't a row's")
            for _, s in songs:
                self.judged.setdefault(e.ref, []).append(s.sid)
                s.settles.append(e)
                if value == TRASH:
                    self._trash_by(s, e)
                else:  # kept: the change it keeps the song by
                    s.chose[e.ref] = value
                    self._keep(s, e)
            return
        if not undo:
            value = _chosen(name, value)
        for named, s in songs:
            for x in (s, *self._also(s, e)):  # a split song: on both its files
                if name == PLACE:
                    old: Any = x.path
                    frontier = x.place
                elif name == OUTSIDE:
                    old, frontier = (x.file.sha256, x.file.nonsound), x.outside
                else:
                    old, frontier = x.file.fields.get(name), x.fields.get(name, [])
                now = (
                    self._restore(frontier, e, rows, named, name)
                    if undo else self._set(frontier, e, value, old)
                )  # fmt: skip
                if not now:
                    continue  # nothing to put back on it
                if name == PLACE:
                    x.place = now
                    self.moving[x.sid] = x
                elif name == OUTSIDE:
                    if len(x.outside) > 1:  # its losers' files go to the trash all the same
                        x.outside_lost += x.outside
                    x.outside = now
                else:
                    x.fields[name] = now

    def _songs_of(self, c: Mapping[str, Any]) -> list[tuple[tuple[str, str | None], _Song]]:
        """The songs a choice names (`songs`: each path and hash), each by its name and as found
        here in its author's view; one found nowhere is passed by, the others land."""
        songs = c.get("songs")
        if not isinstance(songs, list) or not songs:
            raise _Bad("songs isn't a list of songs")
        out = []
        for v in songs:
            if not isinstance(v, dict):
                raise _Bad("a song isn't an object")
            path, ident = _path(v, "path"), _opt_str(v, "hash")
            s = self._resolve(path, ident)
            if s is not None:
                out.append(((path, ident), s))
        return out

    def _keep_files(self, e: _E, c: Mapping[str, Any], kept: Any) -> None:
        """Files at one path settled: each its author had seen kept when the choice names it
        (`value`, the files kept: path and audio or whole hash), else sent to the trash by it. Two
        choices made apart keep every file either kept: a keep is a change that keeps a file."""
        songs = c.get("songs")
        if not isinstance(songs, list) or len(songs) != 1 or not isinstance(songs[0], dict):
            raise _Bad("songs isn't the one path")
        if not isinstance(kept, list) or not kept or not all(isinstance(f, dict) for f in kept):
            raise _Bad("value isn't the files kept")
        path = _path(songs[0], "path")
        names = set()
        for f in kept:
            names.add((_path(f, "path"), _opt_str(f, "hash") or _str(f, "sha256")))
        group = {self._live(sid).sid: None for sid in self.groups.get(path, ())}
        for sid in group:
            x = self.songs[sid]
            if x.placer is not None and not self._saw(x.placer.ref):
                continue  # a file its author hadn't seen: still listed
            self.judged.setdefault(e.ref, []).append(sid)
            x.by_files.add(e.ref)
            if x.names & names:
                x.chose[e.ref] = FILES
                self._keep(x, e)
            else:
                self._trash_by(x, e)

    def _withdraw(self, ref: Ref) -> None:
        """What the choice `ref` judged of a trash or of files at one path, taken back: each song
        judged as if it had never been made."""
        if ref not in self.read:
            raise _Bad("undoes a choice not held")
        for sid in self.judged.pop(ref, ()):
            x = self.songs[sid]
            x.trashes = [t for t in x.trashes if t.ref != ref]
            x.keeps = [k for k in x.keeps if k.ref != ref]
            x.settles = [t for t in x.settles if t.ref != ref]
            x.by_files.discard(ref)
            x.chose.pop(ref, None)
            before = self.causal.before
            x.standing = [t for t in x.trashes if all(before(k.ref, t.ref) for k in x.keeps)]
            self._judge(x)

    def _restore(
        self,
        frontier: list[Item],
        e: _E,
        rows: list[_RowOf],
        song: tuple[str, str | None] | None,
        name: str,
    ) -> list[Item]:
        """The values `rows` held (on `song`, or all of them: a value beside the files) back in
        the frontier, each with its entry, computer and time (as the entry held says, else the
        row), in place of those the unsettle had seen; nothing to put back, the frontier as it
        was (none: none)."""
        back: list[Item] = []
        was = next((r.value for r in rows if not r.entries and _covers(r, song)), None)
        for r in rows:
            if not _covers(r, song):
                continue
            value = tuple(r.value) if name == OUTSIDE and isinstance(r.value, list) else r.value
            for i, ref in enumerate(r.entries):
                held = self.causal.entries.get(ref)
                if held is not None and held.computer is not None and held.time is not None:
                    who, when, kind = held.computer, held.time, held.kind
                else:  # dropped once stable: as the row says
                    who = r.computers[i] if len(r.computers) == len(r.entries) else (
                        r.computers[0] if r.computers else "")  # fmt: skip
                    when, kind = r.time or 0, ""
                if held is not None and held.kind == logs.DIFFERS and r.computers:
                    who = r.computers[0]  # both values are of the one entry (`_differ`)
                    when -= who == held.computer
                replaced = was if ref in self.ahead else None
                back.append(Item(ref, who, when, value, kind, replaced))
        if not back:
            return frontier
        kept = [x for x in frontier if not self.causal.before(x.ref, e.ref)]
        refs = {x.ref for x in kept}
        return kept + [x for x in back if x.ref not in refs]

    def _outside_old(self, s: _Song, e: _E, ident: str, now: tuple[str, str | None]) -> None:
        """An outside change of audio the song held before a replacement made apart from it: that
        file is kept, changed, beside the new one, placed when it was (two files at one path, the
        new rip the later, renamed), never in the trash."""
        old, placer = next(x for x in s.old if x[0].ident == ident)
        s.old.remove((old, placer))
        by = next(x[2] for x in self.replaced if x[1] is old)
        self.replaced = [x for x in self.replaced if x[1] is not old]
        kept = File(now[0], old.size, old.hash, old.fields, now[1], old.added, old.origin)
        spun = self._spin(s, kept, placer, {n for n in s.names if n[1] == ident})
        key = next(k for f, k in self.old_keys[s.sid] if f is old)
        self.old_keys[s.sid] = [(f, k) for f, k in self.old_keys[s.sid] if f is not old]
        self._key(spun.sid, key)
        self.splits.append((by, spun.sid, s.sid))
        spun.outside = self._set([], e, now, (old.sha256, old.nonsound))
        self._keep(spun, e)

    def _also(self, s: _Song, e: _E) -> list[_Song]:
        """The other files of the song `s` is a file of, split off by a replacement made apart from
        `e`: a change its author made without seeing the song split lands on both (A8.11)."""
        group, todo = {s.sid}, [s.sid]  # the song's files, through every split of it
        while todo:
            at = todo.pop()
            for _, a, b in self.splits:
                for y in (a, b) if at in (a, b) else ():
                    if y not in group:
                        group.add(y)
                        todo.append(y)
        out: dict[int, _Song] = {}
        for r, a, b in self.splits:  # each split its author didn't see: both its files
            if a in group and self.causal.apart(r.ref, e.ref):
                for y in (a, b):
                    song = self._live(y)
                    out[song.sid] = song
        out.pop(s.sid, None)
        return list(out.values())

    def _spin(self, s: _Song, f: File, e: _E | None, names: set[tuple[str, str]]) -> _Song:
        """A second file split off song `s` by changes made apart (`f`, placed by `e`, known by
        `names`), at its path (the plain one, when it was renamed beside another): two files at
        one path."""
        at = s.plain or s.path
        spun = _Song(len(self.songs), at, f, e)
        self.songs[spun.sid] = spun
        spun.born = ("spun", self.landing, self.change, s.born)
        self.kin.setdefault(_root(spun.born), []).append(spun.sid)
        for n in sorted(names):
            self._learn(spun, *n)
        self._put(spun, at)
        return spun

    def _replace(self, s: _Song, e: _E, new: File) -> _Song:
        """`s`'s audio replaced by `new`, its old file to the trash; made apart from another
        replacement or an outside change of it, a second file at its path. Gives the song holding
        the new file."""
        apart = [r for r in s.replaces if not self.causal.before(r.ref, e.ref)]
        changed = [x for x in s.outside if not self.causal.before(x.ref, e.ref)]
        s.replaces.append(e)
        if changed and not apart:  # the old file changed apart from it: both files kept
            fields = {**self._now(s).fields, **new.fields}
            new = File(**{**new.__dict__, "fields": fields})
            apart = [e]
        key = ("rip", e.ref, self.change)
        if apart:  # two replacements made apart: two files at one path, the new one its own
            # (it keeps the new file, not the one it never saw replaced or changed)
            spun = self._spin(s, new, e, {(s.path, new.ident)})
            self._key(spun.sid, key)
            self.splits.append((e, s.sid, spun.sid))
            self._keep(spun, e)
            return spun
        gone = self._now(s)
        self.replaced.append((s.path, gone, e, s.sid))
        s.old.append((gone, s.placer))
        self.old_keys.setdefault(s.sid, []).append((gone, self.made_by[s.sid]))
        self.by_key.pop(self.made_by[s.sid], None)
        self._key(s.sid, key)
        for name, value in sorted(new.fields.items()):  # the new file's own; the rest stay
            s.fields[name] = self._set(s.fields.get(name, []), e, value, s.file.fields.get(name))
        s.outside, s.outside_lost = [], []
        s.file, s.placer = File(**{**new.__dict__, "fields": s.file.fields}), e
        self._name(s)
        self._keep(s, e)
        return s

    def _keep(self, s: _Song, e: _E) -> None:
        s.keeps.append(e)
        s.standing = [t for t in s.standing if self.causal.before(e.ref, t.ref)]
        self._judge(s)

    def _judge(self, s: _Song) -> None:
        """Trashed when a trash came after every change that keeps it (one `standing`); else
        kept."""
        trashed = bool(s.standing)
        if trashed and not s.trashed:
            s.trashed = True
            self._free(s)
            back = [
                x for x in map(self.songs.__getitem__, sorted(self.renamed_from.get(s.path, ())))
                if not x.trashed and x.sid not in self.merged
            ]  # fmt: skip
            if back and not self._taken(name_key(s.path)):
                first = min(back, key=lambda x: (x.file.added, x.sid))
                self._renamed(first, None)
                self._free(first)
                self._occupy(first, s.path)
        elif not trashed and s.trashed:
            s.trashed = False
            at = s.path  # back at its name; one renamed whose name was taken since, beside the
            if s.plain is not None and self._occupant(s, at) is not None:  # plain name again
                self._renamed(s, None)
                at = s.files_with or at
                s.files_with = None
            self._put(s, at)

    # ----- what lost

    def conflicts(self) -> list[Conflict]:
        out: list[Conflict] = []
        live = [s for s in self.songs.values() if s.sid not in self.merged]
        for s in live:
            song = (s.path, s.file.ident)
            mine: list[Conflict] = []
            for name, frontier in sorted(s.fields.items()):
                mine += self._lost(name, song, None, frontier)
            mine += self._lost(OUTSIDE, song, None, s.outside)
            mine += self._lost(PLACE, song, None, s.place)
            out += [dataclasses.replace(c, trashed=True) for c in mine] if s.trashed else mine
            out += self._trash(s, song)
        for (scope, key), frontier in sorted(self.values.items()):
            out += self._lost(scope, None, key, frontier)
        for path, sids in sorted(self.groups.items()):
            kept = [self.songs[sid] for sid in sids if sid not in self.merged]
            kept = [x for x in kept if not x.trashed and x.files_with == path]
            if len(kept) > 1:
                items = tuple(
                    Item(
                        x.placer.ref if x.placer else ("", 0),
                        x.placer.computer if x.placer else "",
                        x.placer.time if x.placer else 0,
                        {"path": x.path, "sha256": self._now(x).sha256, "size": x.file.size}
                        | ({"hash": x.file.hash} if x.file.hash else {}),
                        x.placer.kind if x.placer else "",
                    )
                    for x in sorted(kept, key=lambda x: x.path)
                )
                out.append(Conflict(FILES, (path, None), None, items, landed=False))
        return out

    def _lost(
        self, name: str, song: tuple[str, str] | None, key: str | None, frontier: list[Item]
    ) -> list[Conflict]:
        if not frontier:
            return []
        win = self._winner(frontier)
        rest = sorted((x for x in frontier if x is not win), key=lambda x: (-x.time, x.ref))
        out = []
        if any(canonical(x.value) != canonical(win.value) for x in rest):  # one value: agreed
            out.append(Conflict(name, song, key, (win, *rest), landed=win.kind != logs.DIFFERS))
        if win.replaced is not None and canonical(win.replaced) != canonical(win.value):
            was = Item(("", 0), "", 0, win.replaced)
            out.append(Conflict(name, song, key, (win, was), ahead=True))
        return out

    def _trash(self, s: _Song, song: tuple[str, str]) -> list[Conflict]:
        apart, before = self.causal.apart, self.causal.before

        def listed(t: _E, k: _E) -> bool:
            """A trash and a change made apart, unless a choice of the trash listing came after
            both (settled), or both are choices of files at one path (that listing's)."""
            return (
                apart(t.ref, k.ref)
                and not (t.ref in s.by_files and k.ref in s.by_files)
                and not any(before(t.ref, x.ref) and before(k.ref, x.ref) for x in s.settles)
            )

        trashes = [t for t in s.trashes if any(listed(t, k) for k in s.keeps)]
        keeps = [k for k in s.keeps if any(listed(t, k) for t in s.trashes)]
        if s.trashed:  # one of the adds found one file made apart from its trash: listed, the
            first = min(s.standing, key=lambda x: x.latest)  # trash landed (an add keeps none)
            adds = [a for a in s.adds if listed(first, a)]
            if not adds:
                return []
            items = [Item(first.ref, first.computer, first.time, TRASH, TRASH)]
            items += [Item(a.ref, a.computer, a.time, a.kind, a.kind) for a in adds]
            return [Conflict(TRASH, song, None, tuple(items), trashed=True)]
        if not trashes:
            return []
        items = [Item(k.ref, k.computer, k.time, s.chose.get(k.ref, k.kind), k.kind) for k in keeps]
        items.sort(key=lambda x: (-x.time, x.ref))
        items += [Item(t.ref, t.computer, t.time, TRASH, TRASH) for t in trashes]
        return [Conflict(TRASH, song, None, tuple(items))]

    def outcome(self, base: Library) -> Outcome:
        files, names = {}, {}
        trashed: list[tuple[str, File, Item, frozenset[tuple[str, str]]]] = [
            (
                p,
                f,
                Item(e.ref, e.computer, e.time, None, e.kind),
                frozenset({(p, f.ident)} | {n for n in self.songs[sid].names if n[1] == f.ident}),
            )
            for p, f, e, sid in self.replaced
        ]
        gone = set()
        for s in self.songs.values():
            if s.sid in self.merged:
                continue
            apart = len(s.outside) > 1 and self._winner(s.outside).kind != logs.DIFFERS
            if apart or s.outside_lost:  # outside changes made apart: each loser's
                win, f = self._winner(s.outside), self._now(s)  # file overwritten (settled too)
                closed = [x for x in s.outside_lost if canonical(x.value) != canonical(win.value)]
                for x in [*s.outside, *closed]:
                    if x is not win:
                        sha, nonsound = x.value
                        lost = File(sha, f.size, f.hash, f.fields, nonsound, f.added, f.origin)
                        trashed.append((s.path, lost, win, frozenset(s.names)))
            if s.trashed:
                first = min(s.standing, key=lambda x: x.latest)
                by = Item(first.ref, first.computer, first.time, None, first.kind)
                trashed.append((s.path, self._now(s), by, frozenset(s.names)))
                gone |= s.names
            else:
                files[s.path] = self._now(s)
                names[s.path] = frozenset(s.names)
        for sid in sorted(self.merged):  # a file found one with another: its own copy goes to
            s, e = self.songs[sid], self.songs[sid].placer  # the trash (A8.11), after a rule's
            assert e is not None  # a file entry's       # (the same bytes there: the rule's kept)
            by = Item(e.ref, e.computer, e.time, None, e.kind)
            trashed.append((s.path, s.file, by, frozenset(s.names)))
        values = dict(self.base_values)
        for k, frontier in self.values.items():
            values[k] = self._winner(frontier).value
        kept: dict[tuple[str, str, int, str], Trashed] = {}
        for p, f, by, known in trashed:  # each file once: a song, and each old file its
            t = Trashed(**f.__dict__, path=p, by=by, names=known)  # replacements took off
            kept.setdefault(_trash_order(t), t)
        return Outcome(
            Library(dict(sorted(files.items())), dict(sorted(values.items()))),
            tuple(kept[k] for k in sorted(kept)),
            tuple(self.conflicts()),
            tuple(self.passed),
            names,
            frozenset(gone),
            {
                s.path: s.plain
                for s in self.songs.values()
                if s.plain is not None and s.path in files and s.sid not in self.merged
            },  # fmt: skip
        )


def _root(born: tuple[Any, ...]) -> tuple[Any, ...]:
    """Where a song first came from: a split-off file's, its song's."""
    while born and born[0] == "spun":
        born = born[3]
    return born


def _trash_order(t: Trashed) -> tuple[str, str, int, str]:
    return (t.path, t.sha256, t.added, canonical(dict(t.fields)))


def _read(e: logs.Entry, ahead: Collection[Ref]) -> _E | None:
    """An entry as the merge reads it; None for one it doesn't land (a newer format's, a kind
    passed by)."""
    if not e.readable or e.computer is None or e.time is None:
        return None
    changes = e.obj.get("changes")
    name = e.obj.get("name")
    return _E(
        (e.log, e.n),
        e.computer,
        e.time,
        e.kind,
        name if isinstance(name, str) else "",
        tuple(changes) if isinstance(changes, list) else (),
        (e.log, e.n) in ahead,
    )


def ready(
    applied: Mapping[str, int],
    held: Iterable[logs.Entry],
    floor: Mapping[str, int] | None = None,
) -> dict[str, int]:
    """How far a copy may apply each log (`applied` updated): an entry once every entry it had
    seen is applied here (or dropped, at or below its log's `floor`), so a change never lands
    before what its author saw, and a copy's `seen` is what its folder holds. `held` are the
    entries it may apply next (`Log.applicable`'s, a newer format's left out); one whose past
    never comes waits."""
    out = dict(applied)
    floor = floor or {}
    queues: dict[str, list[logs.Entry]] = {}  # each log's entries, the next last
    for e in sorted(held, key=lambda e: (e.log, -e.n)):
        queues.setdefault(e.log, []).append(e)
    moved = True
    while moved:
        moved = False
        for log, queue in queues.items():
            while queue:
                e = queue[-1]
                if e.n <= out.get(log, 0):  # applied already: never moved back
                    queue.pop()
                    continue
                if out.get(log, 0) != e.n - 1 and e.n - 1 > floor.get(log, 0):
                    break  # one before it still to come
                seen = e.seen or {}
                if not all(
                    n <= max(out.get(k, 0), floor.get(k, 0)) for k, n in seen.items() if k != log
                ):
                    break
                out[log] = e.n
                queue.pop()
                moved = True
    return out


def land(base: Library, entries: Iterable[logs.Entry], ahead: Collection[Ref] = ()) -> Outcome:
    """What `base` becomes once `entries` are applied, the same for the same set whatever the order
    or repeats; `ahead`, the entries marked ahead here (A8.10)."""
    causal = Causal(entries)
    ahead = frozenset(ahead)
    landing = _Landing(base, causal, ahead)
    for ref in causal.order():
        e = _read(causal.entries[ref], ahead)
        if e is not None:
            landing.land(e)
    return landing.outcome(base)
