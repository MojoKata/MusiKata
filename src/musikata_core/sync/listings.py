"""The listings as data (A8.11, R20.21, R20.23): what lost when changes were made apart, worked out
from the entries by `merge` on every copy alike, grouped here into listings, and `listings.json`'s
content. Plain data in and out; the file is `store`'s.

    found = worked_out(merge.land(base, entries).conflicts)
    kept = combine(stored, found, held)            # those whose entries are gone stay as they were
    doc = to_file(kept, extra); read = from_file(doc)
    change = settle_change(listing, row.value)     # logged as a `settle`
    undo = unsettle_change((log, n), listing)        # its Undo, an `unsettle`
    kept = combine(kept, found, held, closed(entries))

**A listing** is one song's field (a tag, `rating`, `outside`), its `place`, its `trash`, its
`files` at one path, or one value kept beside the files (`field` its scope: a setting, an exclusion,
a dismissal, a smart playlist's rule, a member's color, an ordinary playlist's `list`; `key` which
one). It holds a **row** per distinct value: the value, the computers whose entries set it and
those entries, the latest of their times, the songs it covers, and whether it landed. Three
computers make one listing, not one a pair, and a value an entry replaced after seeing it is in
none (`merge`'s frontier).

**The same entries over several songs** (an album's year set two ways) are one listing: its songs
those the entries both touched, each row a value as it stands on the songs it covers (landed there
or not, and set by which entries), so a save whose values cross over songs (one numbered 2 and 1,
another apart 3 and 2) says each song's landed and lost values. Its **id** is the SHA-256 of
its field, its key (a value beside the files') and its entries (each log identity and number), so
every copy names it alike, and a listing whose entries change (a third value set apart) is a new
one. An entry marked ahead that landed a value over another is a listing of its own (`ahead`), the
value it replaced a row with no entry.

**Kept** (`combine`): what the entries held now work out replaces what was kept, but a kept listing
one of whose entries is no longer held (dropped once stable, A8.10) stays as it was, since its
values are no longer anywhere else, until a choice of it lands (`closed`).

**A choice** (`settle_change`) is one shape for every listing, `{field, key, listing, entries,
songs, value}`: the listing's field, key and id, its entries, the songs settled and the value
chosen; its Undo (`unsettle_change`) names the same listing, the settle it undoes and the
listing's rows. `merge` lands both: a settle sets the value chosen as a change made after seeing
the listing, so it closes every value its copy had seen and a value set apart from it lists the
listing again, the choice among its rows; an unsettle puts the rows back. The many-deletes hold's
settle (`apply.Hold.listing`) is this shape too, read by `apply.settled`.

**Listings that aren't conflicts** have one row. `missing`: a file one computer's scan found gone
(`key`, its computer), a listing a song, or one for them all past 20 in one scan; worked out from
the `missing` entries, and kept once those are dropped, until it is settled (`trash`, everywhere,
or `send`, back to that computer), the song is in the library no longer, or that computer has it
again (`missing`); its computer fetches none of these back meanwhile (`away`). `alone`: a song only
this copy holds, compared back in (A8.12), its own listing, of no entry and never logged. `apply`: a
change that can't be applied here (`failing`, from `aside.json`), worked out each time.

**listings.json** (`sync-listings.v1.schema.json`, A2.10), read in its shapes: a listing or row
missing what it needs, or of another type, set apart and said, and written back as it was; the
fields this version doesn't know kept, the file's, each listing's and each row's, through a
listing worked out again."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from musikata_core.sync import log as logs
from musikata_core.sync.merge import FILES, LIST, PLACE, RATING, Conflict, Ref, canonical, nfc
from musikata_core.sync.merge import TRASH as TRASH_

FORMAT = 1
MISSING, ALONE, APPLY = "missing", "alone", "apply"  # the listings that aren't conflicts: fields
DELETES, NAMED = "deletes", "name"  # `apply`'s many deletes, and a name some copy can't make
TRASH, SEND = "trash", "send"  # what settles a missing song, or one only here
TOGETHER = 20  # past this many songs missing in one scan, one listing for them all (R20.16)
ONE_ROW = frozenset({MISSING, ALONE})  # kept in listings.json with their one row
Song = tuple[str, str | None]  # a song's path and audio hash (a file's at one path: no hash)

_LISTING = ("id", "field", "key", "songs", "rows", "ahead", "trashed")
_ROW = ("value", "computers", "entries", "time", "songs", "landed")


@dataclass(frozen=True)
class Row:
    """One value of a listing: who set it (`computers`, `entries`), when (the latest of them; None
    for the value from before, an ahead listing's), the songs it covers, and whether it landed."""

    value: Any
    computers: tuple[str, ...]
    entries: tuple[Ref, ...]
    time: int | None
    songs: tuple[Song, ...]
    landed: bool
    extra: Mapping[str, Any] = dataclasses.field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Listing:
    """A listing: its id, field, key (a value beside the files'), songs, rows, whether it is an
    entry marked ahead's, and whether its songs went to the trash since (`songs` where they
    were)."""

    id: str
    field: str
    rows: tuple[Row, ...]
    songs: tuple[Song, ...] = ()
    key: str | None = None
    ahead: bool = False
    extra: Mapping[str, Any] = dataclasses.field(default_factory=dict, compare=False)
    trashed: bool = False

    @property
    def entries(self) -> frozenset[Ref]:
        return frozenset(r for row in self.rows for r in row.entries)


def listing_id(
    name: str, key: str | None, entries: Iterable[Ref], ahead: bool = False, trashed: bool = False,
    song: Song | None = None,
) -> str:  # fmt: skip
    """A listing's id, the same on every copy: its field, key and entries (and, for one whose
    songs were trashed since, that: its songs' other listings are apart; and for two libraries
    compared, the song: one entry holds many)."""
    doc = [name, key, sorted([list(r) for r in set(entries)]), ahead]
    if trashed:
        doc.append("trashed")
    if song is not None:
        doc += [song[0], song[1]]
    return hashlib.sha256(canonical(doc).encode()).hexdigest()


PAIRING = "pairing"  # the row over all that differs between two computers


NO_VALUES = frozenset({FILES, TRASH_, MISSING, ALONE, APPLY, NAMED, DELETES, PAIRING})


def compared(field: str, landed: bool) -> bool:
    """Whether a listing is of two libraries compared (R20.22): no copy's value landed, where a
    value does (files at one path all stay; the others are no values)."""
    return not landed and field not in NO_VALUES


def differs(x: Listing) -> bool:
    return len(x.rows) > 1 and compared(x.field, any(r.landed for r in x.rows))


def pairings(found: Iterable[Listing]) -> list[Listing]:
    """The rows over every listing of two libraries compared still waiting (R20.22), one a pair of
    computers with two or more: "Desktop and Laptop differ · 214 songs", a row a computer, its
    value the computer. Worked out each time, never kept: a choice of it is one of each."""
    by: dict[tuple[str, ...], list[Listing]] = {}
    for x in found:
        pair = tuple(sorted({c for r in x.rows for c in r.computers}))
        if differs(x) and len(pair) == 2:
            by.setdefault(pair, []).append(x)
    out = []
    for pair, xs in sorted(by.items()):
        if len(xs) < 2:
            continue
        songs = tuple(sorted({s for x in xs for s in x.songs}
                             | {(x.key, None) for x in xs if not x.songs and x.key},
                             key=_song_key))  # fmt: skip
        time = max(r.time or 0 for x in xs for r in x.rows)
        rows = tuple(Row(c, (c,), (), time, songs, False) for c in pair)
        out.append(Listing(_own_id(PAIRING, *pair), PAIRING, rows, songs))
    return out


def by_hand(x: Listing, entries: Iterable[logs.Entry]) -> bool:
    """Whether a change of the field, the place or the list that differs, made since, settled a
    listing of two libraries compared whose own entry was dropped (R20.22, R20.23)."""
    paths, hashes = {p for p, _ in x.songs}, {h for _, h in x.songs if h}
    for e in entries:
        changes = e.obj.get("changes") if e.readable else None
        for c in changes if isinstance(changes, list) else ():
            if not isinstance(c, dict):
                continue
            if e.kind == logs.PLAYLIST and x.field == LIST and c.get("path") == x.key:
                return True
            if c.get("hash") not in hashes and c.get("path", c.get("from")) not in paths:
                continue
            fields = c.get("fields")
            if (e.kind == logs.TAGS and isinstance(fields, dict) and x.field in fields) or (
                e.kind == logs.RATING and x.field == RATING
            ) or (e.kind == logs.MOVE and x.field == PLACE):  # fmt: skip
                return True
    return False


def _refs(c: Conflict) -> frozenset[Ref]:
    return frozenset(i.ref for i in c.items if i.ref[1])


def worked_out(conflicts: Iterable[Conflict]) -> list[Listing]:
    """The listings of `merge`'s conflicts: those of one field set by the same entries on several
    songs grouped into one, each value a row; in order of id."""
    groups: dict[tuple[Any, ...], list[Conflict]] = {}
    for c in conflicts:
        one = c.song if compared(c.field, c.landed) else None  # a row a song that differs (R20.22)
        groups.setdefault((c.field, c.key, c.ahead, _refs(c), c.trashed, one), []).append(c)
    out = []
    for (name, key, ahead, refs, trashed, one), cs in groups.items():
        rows: dict[tuple[str, bool, frozenset[Ref]], dict[str, Any]] = {}
        for c in cs:
            won = canonical(c.items[0].value) if c.landed else None
            values: dict[str, list[Any]] = {}  # each value on this song: its items
            for item in c.items:
                values.setdefault(canonical(item.value), []).append(item)
            for text, items in values.items():
                setters = [i for i in items if i.ref[1]]
                entries = frozenset(i.ref for i in setters)
                row = rows.setdefault(
                    (text, text == won, entries),
                    {"value": items[0].value, "computers": set(), "entries": set(entries),
                     "time": None, "songs": set(), "landed": text == won},
                )  # fmt: skip
                for i in setters:
                    row["computers"].add(i.computer)
                    row["time"] = max(row["time"] or 0, i.time)
                if c.song is not None:
                    row["songs"].add(c.song)
        songs = sorted({c.song for c in cs if c.song is not None}, key=_song_key)
        made = tuple(
            sorted(
                (
                    Row(
                        r["value"],
                        tuple(sorted(r["computers"])),
                        tuple(sorted(r["entries"])),
                        r["time"],
                        tuple(sorted(r["songs"], key=_song_key)),
                        r["landed"],
                    )
                    for r in rows.values()
                ),  # fmt: skip
                key=lambda r: (-(r.time or 0), canonical(r.value), [_song_key(x) for x in r.songs]),
            )
        )
        lid = listing_id(name, key, refs, ahead, trashed, one)
        out.append(Listing(lid, name, made, tuple(songs), key, ahead, trashed=trashed))
    return sorted(out, key=lambda x: x.id)


def _row_key(r: Row) -> tuple[str, bool, tuple[Ref, ...], tuple[Song, ...]]:
    """A row as one worked out again is the same row: its value where it stands."""
    return (canonical(r.value), r.landed, r.entries, r.songs)


def _song_key(s: Song) -> tuple[str, str]:
    return (s[0], s[1] or "")


def combine(
    kept: Iterable[Listing],
    found: Iterable[Listing],
    held: Collection[Ref],
    closed: Collection[str] = (),
) -> list[Listing]:
    """The listings to keep: those `found` from the entries held now, each keeping the fields a
    later version added to the one kept under its id (and to its rows, each the same value where
    it stands); each one kept
    before an entry of which is no longer `held` (dropped: its values are nowhere else); and each
    of no entry (one copy's own, as "Only on this computer"); each of these two until a choice of
    it lands (`closed`, its id: `closed`); in order of id."""
    kept = list(kept)
    before = {x.id: x for x in kept}
    held, closed = set(held), set(closed)
    out = {
        x.id: x for x in kept
        if x.id not in closed and (not x.entries or not x.entries <= held)
    }  # fmt: skip
    for x in found:
        old = before.get(x.id)
        if old is not None:
            extras = {_row_key(r): r.extra for r in old.rows}
            rows = tuple(
                dataclasses.replace(r, extra=extras.get(_row_key(r), r.extra)) for r in x.rows
            )
            x = dataclasses.replace(x, rows=rows, extra={**old.extra, **x.extra})
        out[x.id] = x
    return [out[k] for k in sorted(out)]


# ---------- a choice and its Undo


def settle_change(
    listing: Listing, value: Any, songs: Iterable[Song] | None = None
) -> dict[str, Any]:
    """A `settle`'s change, one shape for every listing: its `field`, `key`, id (`listing`), its
    entries (what this copy had seen of it; the entry's own `seen` says the rest), the `songs` it
    settles (the listing's unless given: a row's, say) and the `value` chosen (a row's value; for
    files at one path the files kept, each as its row has it; for many deletes `trash` or
    `keep`). The files a choice writes are parts of the same save."""
    chosen = listing.songs if songs is None else tuple(songs)
    return {
        "field": listing.field,
        "key": listing.key,
        "listing": listing.id,
        "entries": [list(r) for r in sorted(listing.entries)],
        "songs": [_song_json(s) for s in chosen],
        "value": value,
    }


def unsettle_change(settle: Ref, listing: Listing) -> dict[str, Any]:
    """An `unsettle`'s change, a choice's Undo: the settle's shape naming the same listing, the
    settle it undoes (`settle`, its log and number) and the listing's values (`rows`, as
    `listings.json` writes them), which every copy lists again, each with its computers."""
    return {
        "field": listing.field,
        "key": listing.key,
        "listing": listing.id,
        "entries": [list(r) for r in sorted(listing.entries)],
        "songs": [_song_json(s) for s in listing.songs],
        "settle": list(settle),
        "rows": [_row_json(r) for r in listing.rows],
    }


def closed(entries: Iterable[logs.Entry]) -> frozenset[str]:
    """The ids of the listings a `settle` among `entries` chose, but for those whose every such
    settle an `unsettle` among them undid: `combine` drops a kept listing so closed."""
    chosen: list[tuple[Ref, str]] = []
    undone: set[Any] = set()
    for e in entries:
        if e.kind not in (logs.SETTLE, logs.UNSETTLE) or not e.readable:
            continue
        changes = e.obj.get("changes")
        for c in changes if isinstance(changes, list) else ():
            if not isinstance(c, dict):
                continue
            if e.kind == logs.SETTLE and isinstance(c.get("listing"), str):
                chosen.append(((e.log, e.n), c["listing"]))
            elif e.kind == logs.UNSETTLE:
                undone.add(canonical(c.get("settle")))
    return frozenset(lid for ref, lid in chosen if canonical(list(ref)) not in undone)


# ---------- missing, only here, can't be applied (R20.14 to R20.16)


def _own_id(*parts: Any) -> str:
    return hashlib.sha256(canonical(list(parts)).encode()).hexdigest()


def _named(e: logs.Entry) -> list[Song]:
    """The songs an entry's changes name, each by its path and hash, one not of its shape passed
    by."""
    changes = e.obj.get("changes")
    return [(nfc(c["path"]), c["hash"].lower()) for c in (changes if isinstance(changes, list)
            else ()) if isinstance(c, dict) and isinstance(c.get("path"), str)
            and isinstance(c.get("hash"), str)]  # fmt: skip


def missing(
    entries: Iterable[logs.Entry],
    kept: Iterable[Listing],
    names: Mapping[str, Collection[tuple[str, str]]],
) -> list[Listing]:
    """The songs missing on a computer (R20.15), as listings: those the `missing` entries held say,
    and those `kept` whose entry was dropped since; but for those settled (`closed`), those no
    longer in the library (`names`, `merge.Outcome`'s: each file's every name), and those that
    computer has logged again since, found after all. In order of id."""
    entries = list(entries)
    there = {(nfc(p), h) for ns in names.values() for p, h in ns}
    again: dict[tuple[str, str | None], int] = {}  # a log and a file's hash: its latest `file`
    found: dict[str, Listing] = {}
    held = {(e.log, e.n) for e in entries}
    for e in entries:
        if not e.readable or e.computer is None:
            continue
        if e.kind == logs.FILE:
            for _, h in _named(e):
                again[e.log, h] = max(again.get((e.log, h), 0), e.n)
        if e.kind != logs.MISSING:
            continue
        songs = sorted(set(_named(e)), key=_song_key)
        each = [tuple(songs)] if len(songs) > TOGETHER else [(s,) for s in songs]
        for group in each:
            lid = _own_id(MISSING, e.computer, e.log, e.n, [list(s) for s in group])
            row = Row(MISSING, (e.computer,), ((e.log, e.n),), e.time, group, False)
            found[lid] = Listing(lid, MISSING, (row,), group, e.computer)
    for x in kept:
        if x.field == MISSING and (x.id in found or not x.entries <= held):
            found[x.id] = dataclasses.replace(found.get(x.id, x), extra=x.extra)
    done, out = closed(entries), []
    for x in found.values():
        since = {r for row in x.rows for r in row.entries}
        songs_ = tuple(s for s in x.songs if s in there
                       and not any(again.get((k, s[1]), 0) > n for k, n in since))  # fmt: skip
        if songs_ and x.id not in done:
            rows = tuple(dataclasses.replace(r, songs=songs_) for r in x.rows)
            out.append(dataclasses.replace(x, songs=songs_, rows=rows))
    return sorted(out, key=lambda x: x.id)


def away(found: Iterable[Listing], computer: str) -> frozenset[tuple[str, str]]:
    """The songs (path, hash) missing on `computer` and not settled: not fetched back to it until
    they are (R20.15)."""
    return frozenset((p, h) for x in found if x.field == MISSING and x.key == computer
                     for p, h in x.songs if h is not None)  # fmt: skip


def alone(songs: Iterable[Song], computer: str) -> list[Listing]:
    """The "Only on this computer" listings (R20.14): one a song only this copy holds."""
    out = []
    for s in songs:
        row = Row(ALONE, (computer,), (), None, (s,), False)
        out.append(Listing(_own_id(ALONE, computer, list(s)), ALONE, (row,), (s,)))
    return sorted(out, key=lambda x: x.id)


def failing(changes: Iterable[Any]) -> list[Listing]:
    """The "Couldn't apply" listings (R20.16): one a song set aside and listed (`aside.listed`:
    its reason, and what it said, the row's value). Worked out each time, never kept nor settled:
    Retry tries it again, and it goes once it is applied."""
    out = []
    for c in changes:
        song = (c.path, c.hash or None)
        row = Row({"reason": c.reason, "detail": c.detail}, (), (), c.since, (song,), False)
        out.append(Listing(_own_id(APPLY, *song), APPLY, (row,), (song,)))
    return sorted(out, key=lambda x: x.id)


# ---------- names some copy can't make (R20.17)


def unnamed(
    clashed: Mapping[str, str], idents: Mapping[str, str | None], who: Mapping[str, Sequence[str]]
) -> list[Listing]:
    """The "Can't be named on Laptop: 14 songs" listings (R20.17, A8.15): one per computer that
    can't make some of the library's names (`clashed`, each path's reason, `names.clashes`;
    `who`, each path's computers, `names.blame`; `idents`, each path's hash), a row per reason
    with its songs, none landed. Its id is its computer's and its songs', the same on every copy;
    worked out anew from the library each time (`with_unnamed`), never settled: Rename
    everywhere renames its songs, and the listing goes."""
    by: dict[str, dict[str, list[Song]]] = {}
    for path, why in clashed.items():
        for computer in who.get(path, ()):
            by.setdefault(computer, {}).setdefault(why, []).append((path, idents.get(path)))
    out = []
    for computer, reasons in by.items():
        songs = tuple(sorted({s for ss in reasons.values() for s in ss}, key=_sort_key))
        rows = tuple(
            Row(why, (computer,), (), None, tuple(sorted(ss, key=_sort_key)), False)
            for why, ss in sorted(reasons.items())
        )
        doc = [NAMED, computer, [list(_song_json(s).values()) for s in songs]]
        lid = hashlib.sha256(canonical(doc).encode()).hexdigest()
        out.append(Listing(lid, NAMED, rows, songs, computer))
    return sorted(out, key=lambda x: x.id)


def _sort_key(s: Song) -> tuple[str, str]:
    return s[0], s[1] or ""


def with_unnamed(kept: Iterable[Listing], found: Iterable[Listing]) -> list[Listing]:
    """The listings kept, those of names some copy can't make replaced by `found` (`unnamed`):
    worked out from the library each time, so one renamed since is gone."""
    out = {x.id: x for x in kept if x.field != NAMED} | {x.id: x for x in found}
    return [out[k] for k in sorted(out)]


# ---------- listings.json


def _song_json(s: Song) -> dict[str, Any]:
    return {"path": s[0]} | ({"hash": s[1]} if s[1] else {})


def _row_json(r: Row) -> dict[str, Any]:
    out: dict[str, Any] = {"value": r.value, "computers": list(r.computers)}
    out["entries"] = [list(e) for e in r.entries]
    if r.time is not None:
        out["time"] = logs.iso(r.time)
    out |= {"songs": [_song_json(s) for s in r.songs], "landed": r.landed}
    return out | dict(r.extra)


def to_json(x: Listing) -> dict[str, Any]:
    """One listing as `listings.json` writes it, and a choice's history entry keeps it."""
    item: dict[str, Any] = {"id": x.id, "field": x.field}
    if x.key is not None:
        item["key"] = x.key
    if x.songs:
        item["songs"] = [_song_json(s) for s in x.songs]
    if x.ahead:
        item["ahead"] = True
    if x.trashed:
        item["trashed"] = True
    item["rows"] = [_row_json(r) for r in x.rows]
    return item | dict(x.extra)


def to_file(
    listings: Sequence[Listing],
    extra: Mapping[str, Any] | None = None,
    unread: Sequence[Any] = (),
) -> dict[str, Any]:
    """`listings.json`'s content: the listings, then those this version couldn't read as they
    were (`unread`), and the fields of the file kept as read."""
    items = [to_json(x) for x in listings]
    return {"format": FORMAT, **dict(extra or {}), "listings": items + list(unread)}


@dataclass(frozen=True)
class Kept:
    """`listings.json` as read: its listings, the file's fields this version doesn't know, what
    was dropped, for the log, and each listing it couldn't read, as it was (written back with
    the rest: never lost to a save); `whole` false when its listings aren't a list at all."""

    listings: tuple[Listing, ...]
    extra: Mapping[str, Any]
    problems: tuple[str, ...]
    unread: tuple[Any, ...] = ()
    whole: bool = True


class _Wrong(ValueError):
    pass


def _song_of(v: Any) -> Song:
    if not isinstance(v, dict) or not isinstance(v.get("path"), str) or not v["path"]:
        raise _Wrong("a song without its path")
    h = v.get("hash")
    if h is not None and not isinstance(h, str):
        raise _Wrong("a song's hash isn't text")
    return (v["path"], h)


def _list(v: Any, what: str) -> list[Any]:
    if not isinstance(v, list):
        raise _Wrong(f"{what} isn't a list")
    return v


def _row_of(v: Any) -> Row:
    if not isinstance(v, dict) or "value" not in v:
        raise _Wrong("a row without its value")
    computers = _list(v.get("computers", []), "computers")
    if not all(isinstance(c, str) for c in computers):
        raise _Wrong("a row's computers aren't ids")
    entries = []
    for e in _list(v.get("entries", []), "entries"):
        if not (isinstance(e, list) and len(e) == 2 and isinstance(e[0], str)
                and type(e[1]) is int and e[1] > 0):  # fmt: skip
            raise _Wrong("a row's entry isn't a log and a number")
        entries.append((e[0], e[1]))
    time = None
    if v.get("time") is not None:
        try:
            time = logs._ms(v["time"])
        except logs.EntryError:
            raise _Wrong("a row's time isn't a time") from None
    songs = tuple(_song_of(s) for s in _list(v.get("songs", []), "songs"))
    landed = v.get("landed", False)
    if not isinstance(landed, bool):
        raise _Wrong("a row's landed isn't true or false")
    extra = {k: x for k, x in v.items() if k not in _ROW}
    return Row(v["value"], tuple(computers), tuple(entries), time, songs, landed, extra)


def _listing_of(v: Any) -> Listing:
    if not isinstance(v, dict):
        raise _Wrong("a listing isn't an object")
    lid, name, key = v.get("id"), v.get("field"), v.get("key")
    if not isinstance(lid, str) or not lid or not isinstance(name, str) or not name:
        raise _Wrong("a listing without its id or field")
    if key is not None and not isinstance(key, str):
        raise _Wrong(f"listing {lid}: its key isn't text")
    try:
        songs = tuple(_song_of(s) for s in _list(v.get("songs", []), "songs"))
        rows = tuple(_row_of(r) for r in _list(v.get("rows"), "rows"))
    except _Wrong as why:
        raise _Wrong(f"listing {lid}: {why}") from None
    if len(rows) < (1 if name in ONE_ROW else 2):
        raise _Wrong(f"listing {lid}: fewer than two rows")
    extra = {k: x for k, x in v.items() if k not in _LISTING}
    trashed = v.get("trashed") is True
    return Listing(lid, name, rows, songs, key, v.get("ahead") is True, extra, trashed)


def from_json(v: Any) -> Listing | None:
    """`to_json` read back; None for one that isn't a listing."""
    try:
        return _listing_of(v)
    except _Wrong:
        return None


def from_file(data: Mapping[str, Any] | None) -> Kept:
    """`listings.json`'s content (None: no file, or one that couldn't be read): its listings,
    each one that isn't a listing dropped and said; the file's other fields kept."""
    if data is None:
        return Kept((), {}, ())
    extra = {k: v for k, v in data.items() if k not in ("format", "listings")}
    raw = data.get("listings", [])
    if not isinstance(raw, list):
        return Kept((), extra, ("listings isn't a list",), whole=False)
    out, problems, ids, unread = [], [], set(), []
    for v in raw:
        try:
            x = _listing_of(v)
        except _Wrong as why:
            problems.append(str(why))
            unread.append(v)
            continue
        if x.id in ids:
            problems.append(f"listing {x.id} twice: the first kept")
            continue
        ids.add(x.id)
        out.append(x)
    return Kept(tuple(out), extra, tuple(problems), tuple(unread))
