"""A choice on a listing as a save (R20.23, A8.11; decision 2 of Dec 12): the value a person picks
on one of sync's listings (`listings.Listing`) written into this copy's files as any edit is, by the
batch writer of saves (A3.4), kept in Change history as one entry, and logged with what it wrote as
the parts of one save, its `settle` the last, so that it lands whole on every copy; and its Undo.

    batch = choose(listing, value, root, where, write, record=..., described="Kept 2018 for …")
    batch.run()                                     # the files, then the settle, logged
    undoing(entry, journal) -> Undo | None          # its Undo's `also` and what its entry keeps

**What it writes** (`jobs`): a field or rating the value, on each of the listing's songs that is
here; a place a move; `trash`, and the files at one path that weren't kept, a move to the trash. A
value kept beside the files (a setting, an exclusion, a playlist's list or rule, a color), an
outside change's bytes, pictures this copy hasn't, and the deletes held are sync's own to write,
as it lands the `settle` here like any copy's; so is a file that couldn't be written now (open in
another program).

**Its entry** keeps the listing and the value (`kept`), whatever files it wrote, none among them
(the value every copy holds, chosen), so it can always be undone. **Its Undo** writes the old values
back, as any save's Undo does, then logs an `unsettle`, which lists the problem again on every copy
with every value it had; and an Undo of that, chooses again. A file a choice sent to the trash comes
back with it: sync restores it from the trash of a copy that has it (A8.14). One file of an entry
undone alone is an edit by hand, with no `unsettle`.

**The listings that aren't conflicts** (R20.14 to R20.17). A song missing on a computer: `trash`,
everywhere, or `send`, back to it. Many deletes held: `trash` lets them go, and `keep` logs the
songs kept here again as files, which brings them back on every copy (`also`); neither can be
undone, as every copy has acted on it. A song only here (`only_here`): sent to every copy as a new
file, which Undo takes back as it does any file a batch added, or to this computer's trash. Names
some copy can't make (`rename`): an ordinary save of moves, those of songs not here logged with it.

A choice's moves to the trash aren't logged as `trash` entries of their own: the `settle` says them,
so that its Undo takes them back."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from musikata_core import history, organize, scanner
from musikata_core.sync import apply, journal, listings, merge, names
from musikata_core.sync import log as logs
from musikata_core.sync.journal import Wrote
from musikata_core.sync.record import Row
from musikata_core.tags import Batch, Job, Picture, compose

ACTION = "settle"  # its entry's action in Change history

Song = listings.Song
Where = Callable[[str, str | None], str | None]  # a song's path now, from its path and hash


# ---------- what it writes


def jobs(
    listing: listings.Listing,
    value: Any,
    root: str,
    where: Where,
    picture: Callable[[str], bytes | None] = lambda sha: None,
    songs: Sequence[Song] | None = None,
) -> list[Job]:
    """The files a choice of `value` writes under `root`, in a batch's jobs (the module's "What it
    writes"): `where` gives where a song is now (None: not here), `picture` a picture's bytes by
    its hash (None: not here); `songs`, the songs chosen for (the listing's, unless given)."""
    name = listing.field
    here = [(p, h) for path, h in (listing.songs if songs is None else songs)
            if (p := where(path, h)) is not None]  # fmt: skip
    if name == merge.PLACE:
        if not isinstance(value, str) or history.under_root(value) is None:
            return []
        return organize.move_jobs(
            root, [organize.Move(p, value, hash=h) for p, h in here if p != value]
        )
    if name in (merge.TRASH, merge.MISSING):
        return [_trash(root, p, h) for p, h in here] if value == merge.TRASH else []
    if name == merge.FILES:
        left = [r.value for r in listing.rows if r.value not in value]
        found = [(where(str(f["path"]), f.get("hash")), f.get("hash")) for f in left]
        return [_trash(root, p, h) for p, h in found if p is not None]
    field = history.FIELD_OF.get(name) or (name if name == "cover" else None)
    if field is None:
        return []
    change: dict[str, object] = {field: value}
    if field == "cover" and value is not None:
        data = picture(str(value))
        if data is None:
            return []
        change = {"cover": Picture(compose.FRONT, compose.image_mime(data), data)}
    elif field == "rating":
        change = {"rating": value or 0}
    try:
        compose.normalize({k: v for k, v in change.items() if k != "cover"})
    except ValueError:  # another version's value: sync's own writer does what it can with it
        return []
    return [Job(scanner.full_path(root, p), dict(change)) for p, _ in here]


def _trash(root: str, path: str, hash_: str | None) -> Job:
    return organize.trash_job(root, organize.Going(path, hash_, songs=((path, hash_),)))


# ---------- what its entry keeps


def kept(
    listing: listings.Listing, value: Any, songs: Sequence[Song] | None = None, undo: bool = False
) -> dict[str, Any]:
    """What Change history keeps of a choice, or of its Undo (`undo`): the listing as
    `listings.json` writes it, the value and the songs chosen for when they aren't the listing's."""
    out: dict[str, Any] = {"listing": listings.to_json(listing), "value": value}
    if songs is not None:
        out["songs"] = [[p, h] for p, h in songs]
    if undo:
        out["undo"] = True
    return out


@dataclass(frozen=True)
class Kept:
    """A choice as its entry kept it, read back."""

    listing: listings.Listing
    value: Any
    songs: tuple[Song, ...] | None = None
    undo: bool = False


def read_all(kept_: Mapping[str, Any] | None) -> list[Kept] | None:
    """The choices an entry kept: its one, or each of a choice over many (`choose_all`); None when
    any isn't of its shape."""
    every = kept_.get("all") if kept_ is not None else None
    if not isinstance(every, list):
        one = read(kept_)
        return None if one is None else [one]
    found = [read(k) if isinstance(k, dict) else None for k in every]
    return [k for k in found if k is not None] if found and None not in found else None


def read(kept_: Mapping[str, Any] | None) -> Kept | None:
    """`kept` read back; None for none, or one that isn't of its shape (a file from outside: its
    files are undone, and no choice is)."""
    if kept_ is None or "value" not in kept_:
        return None
    found = listings.from_json(kept_.get("listing"))
    if found is None:
        return None
    songs = kept_.get("songs")
    if songs is not None and not (isinstance(songs, list) and all(
            isinstance(s, list) and len(s) == 2 and isinstance(s[0], str)
            and (s[1] is None or isinstance(s[1], str)) for s in songs)):  # fmt: skip
        return None
    chosen = None if songs is None else tuple((s[0], s[1]) for s in songs)
    return Kept(found, kept_["value"], chosen, kept_.get("undo") is True)


# ---------- the save, and its Undo


def settled(
    listing: listings.Listing, value: Any, songs: Sequence[Song] | None = None
) -> list[Wrote]:
    """The choice as the last part of its save."""
    return [Wrote(logs.SETTLE, listings.settle_change(listing, value, songs))]


def choose(
    listing: listings.Listing,
    value: Any,
    root: str,
    where: Where,
    write: Callable[[Job], Any],
    *,
    record: history.Recording,
    described: str,
    picture: Callable[[str], bytes | None] = lambda sha: None,
    songs: Sequence[Song] | None = None,
    trash: Callable[[str], Any],
    kept_here: Callable[[], Sequence[Row]] = tuple,
) -> Batch[Any]:
    """The batch of a choice, to run off the GUI thread: its files written by `write` (a save's
    writer), moved (a place) or sent to the trash (`trash`), its entry `described` in Change
    history (`record`), and all of it logged with the `settle`. For many deletes kept, `kept_here`
    gives the rows of those of its songs this copy holds, each with its whole hash."""

    def also() -> list[Wrote]:
        back = kept_here() if (listing.field, value) == (apply.DELETES, apply.KEEP) else ()
        files = [Wrote(logs.FILE, c) for c in apply.send_back(back)]
        return [*files, *settled(listing, value, songs)]

    record.choice(kept(listing, value, songs), also)
    return Batch(
        jobs(listing, value, root, where, picture, songs),
        history.with_covers(write, history.folder_of(root), trash),
        record=record,
        action=ACTION,
        description=described,
        then=lambda: True,  # kept and logged whatever files it wrote
    )


def choose_all(
    chosen: Sequence[tuple[listings.Listing, Any]],
    root: str,
    where: Where,
    write: Callable[[Job], Any],
    *,
    record: history.Recording,
    described: str,
    picture: Callable[[str], bytes | None] = lambda sha: None,
    trash: Callable[[str], Any],
) -> Batch[Any]:
    """The batch of one choice over many listings (R20.22's row over a pairing), each settled by
    its own value: one save, one entry in Change history whose Undo takes them all back. A song
    with several fields that differ is written once, then moved."""
    tagged: dict[str, dict[str, Any]] = {}
    moved: list[Job] = []
    for x, value in chosen:
        for job in jobs(x, value, root, where, picture):
            if x.field == merge.PLACE:
                moved.append(job)
            else:
                tagged.setdefault(job.path, {}).update(job.changes)
    record.choice({"all": [kept(x, value) for x, value in chosen]},
                  lambda: [w for x, value in chosen for w in settled(x, value)])  # fmt: skip
    return Batch(
        [*(Job(path, changes) for path, changes in tagged.items()), *moved],
        history.with_covers(write, history.folder_of(root), trash),
        record=record, action=ACTION, description=described, then=lambda: True,
    )  # fmt: skip


def only_here(
    song: Song,
    value: str,
    root: str,
    row: Callable[[], Row | None],
    *,
    record: history.Recording,
    described: str,
    trash: Callable[[str], Any],
) -> Batch[Any]:
    """The batch of a choice on a song only this copy holds (R20.14): `send` logs it as a new file
    (`row`, with its whole hash; None: it can't be read, nothing sent), its entry in Change history
    one that added it, so that its Undo asks first, then moves it to the trash on every computer;
    `trash` moves it to this computer's."""
    path, hash_ = song
    if value == listings.TRASH:
        return Batch([_trash(root, path, hash_)], organize.trasher(trash), record=record,
                     action=ACTION, description=described)  # fmt: skip
    record.note(history.FileChange(path, hash_, {}, added=True))

    def sent() -> list[Wrote]:
        found = row()
        return [Wrote(logs.FILE, c) for c in apply.send_back([found] if found else [])]

    record.with_it(sent)
    return Batch([], organize.trasher(trash), record=record, action=ACTION,
                 description=described, then=lambda: True)  # fmt: skip


def rename(
    renamed: Mapping[str, str],
    idents: Mapping[str, str],
    root: str,
    *,
    record: history.Recording,
    described: str,
) -> Batch[Any]:
    """Rename everywhere (R20.17): each path of `renamed` (`names.renames`) to the name every copy
    can make, as an ordinary save of moves; a file that isn't here (its name is one this computer
    can't make) has its move logged with them (`idents`, each path's hash)."""
    here = {p: to for p, to in renamed.items() if os.path.lexists(scanner.full_path(root, p))}
    rest = {p: to for p, to in renamed.items() if p not in here and p in idents}
    moves = [organize.Move(p, to, hash=idents.get(p)) for p, to in sorted(here.items())]
    record.with_it(lambda: [Wrote(logs.MOVE, c) for c in names.rename_changes(rest, idents)])
    return Batch(organize.move_jobs(root, moves), organize.move_file, record=record, action=ACTION,
                 description=described, then=lambda: bool(rest))  # fmt: skip


def undoing(entry: history.Entry, log_: journal.Journal | None, record: history.Recording) -> bool:
    """Has `record`, the Undo of `entry` whole, log its choice's Undo too and keep it in its own
    entry: an `unsettle` for a choice, the choice again for an Undo of one. Whether `entry` was a
    choice, and one that can still be taken back: a trash or files at one path, no longer in this
    copy's log (every copy applied it long ago), can't be."""
    every = read_all(entry.settle)
    if every is None or any(k.listing.field == apply.DELETES for k in every):
        return False  # (many deletes: every copy has acted on them)
    if every[0].undo:
        record.choice(_kept_all(every, False), lambda: [
            w for k in every for w in settled(k.listing, k.value, k.songs)])  # fmt: skip
        return True
    changes = []
    for k in every:
        ref = log_.settle_of(k.listing.id) if log_ is not None else None
        if ref is None and k.listing.field in journal.JUDGED:
            return False
        if ref is None:  # its rows say it all: any entry of the listing stands for it
            ref = next(iter(sorted(k.listing.entries)), None)
        if ref is None:
            return False
        changes.append(listings.unsettle_change(ref, k.listing))
    record.choice(_kept_all(every, True), lambda: [Wrote(logs.UNSETTLE, c) for c in changes])
    return True


def _kept_all(every: Sequence[Kept], undo: bool) -> dict[str, Any]:
    out = [kept(k.listing, k.value, k.songs, undo) for k in every]
    return out[0] if len(out) == 1 else {"all": out}
