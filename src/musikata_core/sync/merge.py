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
  replaced.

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
import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from musikata_core import patterns
from musikata_core.sync import log as logs

Ref = tuple[str, int]  # an entry: its log identity and number

# what a conflict is about, beside a tag's name
RATING, PLACE, TRASH, FILES, OUTSIDE = "rating", "place", "trash", "files", "outside"
# the scopes of the values kept beside the files (`Library.values`), each set by its kinds
SETTING, EXCLUDED, DISMISSED, RULE, COLOUR, LIST = (
    "setting", "excluded", "dismissed", "rule", "colour", "list"
)  # fmt: skip
SCOPES = frozenset({SETTING, EXCLUDED, DISMISSED, RULE, COLOUR, LIST})
KEEPING = frozenset({logs.TAGS, logs.RATING, logs.MOVE, logs.REPLACE, logs.OUTSIDE})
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
    logs.COLOUR: (COLOUR, "computer", lambda c: c.get("colour")),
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
    setting, an exclusion, a dismissal, a smart playlist's rule, a member's colour, an ordinary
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
    passed by, for each path the paths and hashes its file was ever named by (`names`), and
    those the files in the trash were (`gone`)."""

    library: Library
    trashed: tuple[Trashed, ...]
    conflicts: tuple[Conflict, ...]
    passed: tuple[Passed, ...]
    names: Mapping[str, frozenset[tuple[str, str]]]
    gone: frozenset[tuple[str, str]] = frozenset()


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


_DRIVE = re.compile(r"[A-Za-z]:")


def path_wrong(path: str) -> str | None:
    """Why `path` isn't a path a change or a row may name (None when it is): under the root, with
    `/` between its parts, none of them empty, `.` or `..`, no drive, backslash or NUL (as
    `history.under_root`), and not in the root's `.musikata` in any case or Unicode form, nor as
    Windows reads it (`.musikata.` and `.musikata ` are it there: trailing dots and spaces go).
    One check for the merge's changes and the record's and a snapshot's rows."""
    parts = path.split("/")
    if not path or "\\" in path or "\0" in path or _DRIVE.match(path):
        return "isn't a path under the root"
    if any(p in ("", ".", "..") for p in parts):
        return "isn't a path under the root"
    if name_key(parts[0]).rstrip(" .") == ".musikata":
        return "isn't a path under the root"
    return None


def _path(c: Mapping[str, Any], key: str) -> str:
    """A path a change names, NFC (`path_wrong`); else _Bad, the change passed by."""
    v = _str(c, key)
    if (why := path_wrong(v)) is not None:
        raise _Bad(why)
    return nfc(v)


def _opt_str(c: Mapping[str, Any], key: str) -> str | None:
    v = c.get(key)
    if v is not None and not isinstance(v, str):
        raise _Bad(f"{key} isn't text")
    return v or None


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


def _touches(e: logs.Entry) -> tuple[set[str], set[str]]:
    """The folders (by name key) and the hashes (audio or whole) an entry's changes name."""
    folders, hashes = set(), set()
    for c in e.obj.get("changes") or ():
        if not isinstance(c, dict):
            continue
        for part in (c, c.get("new")):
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
        return max(frontier, key=lambda x: (x.time, x.ref[0], x.ref[1]))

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
        for s, win in going:
            s.placer = self.read[win.ref]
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
            lines = c.get("lines")
            if not isinstance(lines, list) or not all(
                isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
                and (x[1] is None or isinstance(x[1], str)) for x in lines
            ):  # fmt: skip
                raise _Bad("lines isn't a list of paths and hashes")
            key = _path(c, "path")
            frontier = self.values.get((LIST, key), [])
            old = self.base_values.get((LIST, key))
            self.values[LIST, key] = self._set(frontier, e, [list(x) for x in lines], old)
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
                x.trashes.append(e)
                if all(self.causal.before(k.ref, e.ref) for k in x.keeps):
                    x.standing.append(e)
                self._judge(x)
        # other kinds are other modules' (the cluster's, the listings', the record's): passed by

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
        s.outside = []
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
            out.append(Conflict(name, song, key, (win, *rest)))
        if win.replaced is not None and canonical(win.replaced) != canonical(win.value):
            was = Item(("", 0), "", 0, win.replaced)
            out.append(Conflict(name, song, key, (win, was), ahead=True))
        return out

    def _trash(self, s: _Song, song: tuple[str, str]) -> list[Conflict]:
        apart = self.causal.apart
        trashes = [t for t in s.trashes if any(apart(t.ref, k.ref) for k in s.keeps)]
        keeps = [k for k in s.keeps if any(apart(k.ref, t.ref) for t in s.trashes)]
        if s.trashed:  # one of the adds found one file made apart from its trash: listed, the
            first = min(s.standing, key=lambda x: x.latest)  # trash landed (an add keeps none)
            adds = [a for a in s.adds if apart(a.ref, first.ref)]
            if not adds:
                return []
            items = [Item(first.ref, first.computer, first.time, TRASH, TRASH)]
            items += [Item(a.ref, a.computer, a.time, a.kind, a.kind) for a in adds]
            return [Conflict(TRASH, song, None, tuple(items), trashed=True)]
        if not trashes:
            return []
        items = [Item(k.ref, k.computer, k.time, k.kind, k.kind) for k in keeps]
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
            if len(s.outside) > 1:  # outside changes made apart: each loser's file overwritten
                win, f = self._winner(s.outside), self._now(s)
                for x in s.outside:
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
