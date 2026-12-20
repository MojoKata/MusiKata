"""The logging edges (A8.10, A8.12, R20.13): every change MusiKata makes in a paired library becomes
entries of the sync log once it has finished, with only what it wrote, and the song record is
brought up in the same step, so the next scan finds nothing to log again.

    wrote = reported(root, outcome.saved, whole=scanner.whole_hash)  # a save's report, plain
    wrote = settings_changed(old, new) / excluded("Live") / playlist(path, lines) / dismissed(key)
    journal.log(wrote)                    # entries made, kept, applied; the record brought up
    complete(held)                        # a receiver: a save's parts land together

**What a save wrote** (`reported`), from what its batch's writer gave for each file (tags.Batch's
`Outcome.saved`): a song's fields written (`safe.Written`) are `tags`, only the fields it changed,
each by the name an entry gives it (history's, `genre`; a picture as the SHA-256 of its bytes); a
rating kept in `ratings.json` rather than in the file (R10.3, `Written.apart`) is `rating`; a file
moved (`organize.Moved`) is `move`, or `file` when it came from outside the root (R12.5: brought
in); a file or folder moved to the trash (`organize.Trashed`), and a copy deleted for good (R2.12),
is `trash`, a song each; an image file written beside the songs (`art.ImageWritten`: cover.jpg, an
`.lrc`) is `file` when new, `replace` when changed in place (a file that isn't a song, A8.12), and
`trash` when removed. A save writes only MusiKata's fields, but writing them can change another
program's frames (an ID3v2.3 save makes a v2.4 original date a year): the songs whose non-sound
fingerprint read again differs are `outside` changes too, parts of the same save (`outside_of`,
decision 4 of Dec 12); any other change outside MusiKata's fields only a scan finds.

**Values kept beside the files** travel as entries, never as files (R20.13): the root's
`settings.json` as `settings`, one per setting changed, by its path in the file
(`tags.history_days`); a folder excluded or included again (R2.11.1) as `exclude` and `include`; an
ordinary playlist's whole list as `playlist`, a smart one's rule as `rule`; a Needs attention entry
dismissed or restored (R2.8, R20.24) as `dismiss` and `restore`, keyed as A8.11 says
(`dismissal_key`); and `ratings.json`'s ratings as `rating`, which saves report.

**One save, one entry, in parts** (A8.10). An entry has one kind, so a save that wrote several
(Edit tags writing fields and a rating kept in `ratings.json`, an Undo putting back fields and
moving a file back) is an entry per kind, in A8.12's order; and a save past what one entry holds
(`SPLIT_AT`, under `wire.MAX_ENTRY`'s 64 MiB) is split under it. Such a save's entries follow each
other in the log, each marked `part` (its place and their count, `[2, 3]`), and a receiver applies
them only once it holds them all (`complete`), so the save lands as one. A save of one entry has no
`part`.

**Dismissals follow a folder** (R20.24, decision 6 of Dec 12): a dismissal about an album's folder
is keyed by the folder, so when a save's moves (Organize, an Undo) leave a folder with no song,
the dismissals about it in effect (`folder_dismissals`, from `ignored.json`) are logged with the
save (`followed`): each dismissed under the key of the folder most of its files went to and
restored under the old one's, by the rule the local follow keeps them by (`attention.follows`),
so every copy follows as this one does.

**The journal** (`Journal`) is the one handle the app's saves log through: it holds nothing until
sync's engine hands it the log, its keeper and the record (`attach`), and logs only while the
library is paired (`paired`); sync off or paused logs all the same (R20.13), as only the exchange
waits. Each entry is made in this folder's own log (`log.Log.make`), kept (`Keeper.keep`), taken
and marked applied, as this copy made it; the record's rows of the paths it touched are read again
as the scan reads them (`look`), and its counter moved on, in the same step (A8.12), so no scan
logs the change again. An entry that can't be made (this copy holds less of its own log than it
made, `log.OwnLogCut`) or kept stops there, the record left as it was: the next scan finds the rest
and logs it (A8.12). Saves run on the pool's threads and the exchange on the sync thread: every
call takes `lock`, which the engine takes too.

**Move to trash** in a paired library keeps where the trash put each file (`kept_trash`), as sync's
own trash steps do, so a song a winning edit brings back is restored from this copy's trash
(A8.14). **The change history's entries of sync** (A3.5): a received batch's from its steps
(`received_entry`, "From Laptop: …") and what a scan found from its difference (`found_entry`,
"Found on Desktop: …"), written unless the history is off (`keep_history`)."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from musikata_core import art, attention, history, rootfiles, scanner
from musikata_core.art import ImageWritten
from musikata_core.organize import Moved, Trashed
from musikata_core.sync import apply
from musikata_core.sync import log as logs
from musikata_core.sync import record as records
from musikata_core.sync.merge import FILES, MISSING, TRASH, canonical, nfc
from musikata_core.sync.record import Row
from musikata_core.tags import EXTENSIONS, Picture, TagReadError, Tags, Written, compose
from musikata_core.tags import pictures as read_pictures
from musikata_core.tags.read import read_whole

log = logging.getLogger(__name__)

JUDGED = frozenset(
    {TRASH, FILES, MISSING}
)  # the listings whose choice sends files to the trash itself
PART = "part"  # the field marking an entry one of a save's several: [its place, their count]
ENVELOPE = 1 << 20  # bytes an entry's envelope may take (its `seen` of many logs among them)
SPLIT_AT = logs.MAX_ENTRY - ENVELOPE  # bytes of changes one entry of a save holds at most
# the kinds a save's entries come in, in A8.12's order: moves first, so a song's later changes
# name it where it is now; a trash last, so nothing after names a song gone
ORDER = (
    logs.MOVE, logs.REPLACE, logs.OUTSIDE, logs.TAGS, logs.RATING, logs.FILE, logs.PLAYLIST,
    logs.RULE, logs.SETTINGS, logs.EXCLUDE, logs.INCLUDE, logs.DISMISS, logs.RESTORE, logs.TRASH,
    logs.SETTLE, logs.UNSETTLE,  # a choice after what it wrote, its Undo after what that put back
)  # fmt: skip


@dataclass(frozen=True)
class Wrote:
    """One change MusiKata made, as an entry holds it: its kind and its change (A8.10's shape of
    that kind); for a playlist's file, the list (`lines`) or rule (`rule`) the record keeps of it,
    as the scan reads them (A8.12), when the change doesn't say them itself (a new playlist's
    `file`); for a choice, the files it sent to the trash (`gone`), which its change says by its
    listing's songs."""

    kind: str
    change: Mapping[str, Any]
    lines: tuple[tuple[str, str | None], ...] | None = None
    rule: Any = None
    gone: tuple[str, ...] = ()


# ---------- what a save wrote


def tag_value(tags: Any, name: str) -> object:
    """Field `name` (compose.FIELDS') of `tags` as an entry and the record carry it: as the change
    history keeps it (history.value_of)."""
    return history.value_of(tags, name)


def fields_of(written: Written) -> dict[str, Any]:
    """The fields a save wrote into a song's file, by the names an entry gives them, new values
    only: each field it changed but one kept beside the file (`apart`); the cover as the SHA-256
    of its bytes (None: taken out), the other pictures as theirs, in order."""
    out: dict[str, Any] = {}
    for f in written.changed:
        if f in written.apart:
            continue
        if f == "cover":
            cover = written.cover_after
            out["cover"] = history.image_hash(cover.data) if cover is not None else None
        elif f == "others":
            out["others"] = [history.image_hash(p.data) for p in written.others_after or ()]
        else:
            out[history.ENTRY_NAMES[f]] = tag_value(written.tags, f)
    return dict(sorted(out.items()))


def tag_fields(tags: Tags, pictures: Sequence[Picture], typed: bool = True) -> dict[str, Any]:
    """A song's fields as the record keeps them (A8.12), the same names and values a `tags`
    change carries (`fields_of`), so the two compare: each field it holds (none, an empty list or
    object, and a compilation not set, left out); its cover as the SHA-256 of its bytes, its other
    pictures as theirs in the file's order (`typed`: the kind numbers its pictures, MP4's
    doesn't). A rating of 0 is none."""
    out: dict[str, Any] = {}
    for f in compose.FIELDS:
        if f in compose.PICTURES:
            continue
        v = tag_value(tags, f)
        if v is not None and v is not False and v != [] and v != {} and (f, v) != ("rating", 0):
            out[history.ENTRY_NAMES[f]] = v
    cover = compose.cover_of(pictures, typed)
    if cover is not None:
        out["cover"] = history.image_hash(cover.data)
    others = compose.others_of(pictures, typed)
    if others:
        out["others"] = [history.image_hash(p.data) for p in others]
    return dict(sorted(out.items()))


def looker(root: str) -> Callable[[str], Row | None]:
    """The scan's read of one file under `root` as the record's row (A8.12): None when no file is
    there; a song (one of R2.2's kinds that reads) by its audio hash, non-sound fingerprint and
    fields (`tag_fields`); any other file, or a song that can't be read, by its whole hash."""

    def look(path: str) -> Row | None:
        full = scanner.full_path(root, path)
        try:
            if not os.path.isfile(full):
                return None
            size = os.path.getsize(full)
            if os.path.splitext(full)[1].lower() in EXTENSIONS:
                with open(full, "rb") as fh:  # its tags and both hashes from one opening
                    try:
                        whole = read_whole(fh, full)
                    except TagReadError:
                        pass
                    else:
                        audio, nonsound = scanner.song_hashes(fh, size, whole.info.kind,
                                                              whole.others)  # fmt: skip
                        typed = whole.info.kind not in ("aac", "alac")
                        return Row(path, size, audio, None, nonsound,
                                   tag_fields(whole.tags, whole.pictures, typed))  # fmt: skip
            return Row(path, size, None, scanner.whole_hash(full))
        except OSError as e:
            log.warning("couldn't read %s for the song record: %s", path, e)
            return None

    return look


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reported(
    root: str,
    saved: Iterable[object],
    *,
    whole: Callable[[str], str | None],
    look: Callable[[str], Row | None] = lambda path: None,
) -> list[Wrote]:
    """What a save wrote (the module's "What a save wrote"), from what its batch's writer gave for
    each file, in order: `root` the music folder, `whole(full path)` a file's whole hash (None
    when it can't be read: a file brought in is then left to the next scan), `look(path)` the
    record's row of a path (a trashed file that isn't a song is named by its whole hash). A file
    outside the root is passed by."""
    out: list[Wrote] = []
    for w in saved:
        if isinstance(w, Written):
            path = rootfiles.path_under(root, w.path)
            if path is None:
                continue
            fields = fields_of(w)
            if fields:
                out.append(Wrote(logs.TAGS, {"path": path, "hash": w.audio_hash,
                                             "fields": fields}))  # fmt: skip
            if "rating" in w.changed and "rating" in w.apart:
                stars = w.tags.rating or 0
                out.append(Wrote(logs.RATING, {"path": path, "hash": w.audio_hash,
                                               "stars": stars}))  # fmt: skip
        elif isinstance(w, ImageWritten):
            path = rootfiles.path_under(root, w.path)
            if path is None or w.before == w.after:
                continue
            if w.after is None:
                assert w.before is not None
                out.append(Wrote(logs.TRASH, {"path": path, "hash": _sha(w.before)}))
                continue
            new = {"path": path, "sha256": _sha(w.after), "size": len(w.after)}
            if w.before is None:
                out.append(Wrote(logs.FILE, new))
            else:
                out.append(Wrote(logs.REPLACE, {"path": path, "hash": _sha(w.before),
                                                "new": new}))  # fmt: skip
        elif isinstance(w, Moved):
            path = rootfiles.path_under(root, w.path)
            if path is None:
                continue
            old = rootfiles.path_under(root, w.old)
            if old is not None:
                out.append(Wrote(logs.MOVE, {"from": old, "to": path, "hash": w.hash}))
                continue
            sha = whole(w.path)  # brought in from outside the root (R12.5): a new file
            if sha is None:
                log.warning("%s was brought in but can't be read: the next scan logs it", path)
                continue
            out.append(Wrote(logs.FILE, _brought(path, sha, w, look(path))))
        elif isinstance(w, Trashed):
            path = rootfiles.path_under(root, w.path)
            if path is None:
                continue
            for p, h in w.songs or ((path, w.hash),):
                if h is None:
                    row = look(p)
                    h = row.ident if row is not None else None
                out.append(Wrote(logs.TRASH, {"path": p, "hash": h}))
    return out


def _brought(path: str, sha: str, moved: Moved, row: Row | None) -> dict[str, Any]:
    """A file brought into the root (R12.5) as a `file` change: as the scan reads it when it can
    (`row`), else its path, whole hash, audio hash and the fields its save wrote."""
    if row is not None:
        return records._new(replace(row, sha256=sha))
    out: dict[str, Any] = {"path": path, "sha256": sha, "size": 0}
    if moved.hash is not None:
        out["hash"] = moved.hash
    if moved.written is not None:
        out["size"] = moved.written.size
        fields = fields_of(moved.written)
        if fields:
            out["fields"] = fields
    return out


# ---------- values kept beside the files


def _flat(data: Mapping[str, Any], at: str = "") -> dict[str, Any]:
    """A settings document as each setting's path in it (`tags.history_days`) and its value; a
    value that isn't an object is one setting."""
    out: dict[str, Any] = {}
    for k, v in data.items():
        if k == "format" and not at:
            continue
        name = f"{at}.{k}" if at else k
        if isinstance(v, Mapping) and v:
            out |= _flat(v, name)
        else:
            out[name] = v
    return out


def settings_of(root: str) -> dict[str, Any]:
    """The root's settings as its settings.json holds them, by their paths in it: what the library
    starts with as its first computer founds it (R20.22), each change since being an entry."""
    from musikata_core import settings

    text, _ = settings.read_root(settings.root_path(root))
    return _flat(settings.parse_root(text).data) if text is not None else {}


def settings_changed(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[Wrote]:
    """The root's settings changed (R13.9), from its `settings.json` as it was to as written: a
    `settings` change per setting whose value differs, by its path in the file, a setting gone
    as null; in order of path."""
    before, after = _flat(old), _flat(new)
    names = sorted(set(before) | set(after))
    return [
        Wrote(logs.SETTINGS, {"setting": n, "value": after.get(n)})
        for n in names
        if canonical(before.get(n)) != canonical(after.get(n))
    ]


def excluded(folder: str) -> Wrote:
    """A folder kept out of the library (R2.11.1), by its path under the root."""
    return Wrote(logs.EXCLUDE, {"path": folder})


def included(folder: str) -> Wrote:
    """A folder let back into the library (R2.11.1, R13.2)."""
    return Wrote(logs.INCLUDE, {"path": folder})


def playlist(path: str, lines: Iterable[tuple[str, str | None]]) -> Wrote:
    """An ordinary playlist's whole list after a change (R8): each line's path and audio hash."""
    held = tuple((p, h) for p, h in lines)
    return Wrote(logs.PLAYLIST, {"path": path, "lines": [[p, h] for p, h in held]}, lines=held)


def rule(path: str, value: Any) -> Wrote:
    """A smart playlist's rule after a change (R8.9): its text, as its file's rule line holds it."""
    return Wrote(logs.RULE, {"path": path, "rule": value}, rule=value)


def new_file(
    path: str,
    data: bytes,
    *,
    lines: Iterable[tuple[str, str | None]] | None = None,
    rule: Any = None,
) -> Wrote:
    """A file MusiKata made that isn't a song (a new playlist, R8.3; a copy of one, R8.4) as a
    `file` change, with the list or rule the record keeps of a playlist."""
    held = tuple(lines) if lines is not None else None
    return Wrote(logs.FILE, {"path": path, "sha256": _sha(data), "size": len(data)},
                 lines=held, rule=rule)  # fmt: skip


def moved(old: str, new: str, sha256: str | None) -> Wrote:
    """A file that isn't a song renamed (a playlist, R8.4), by its whole hash."""
    return Wrote(logs.MOVE, {"from": old, "to": new, "hash": sha256})


def trashed(path: str, sha256: str | None) -> Wrote:
    """A file that isn't a song moved to the trash (a playlist, R8.4), by its whole hash."""
    return Wrote(logs.TRASH, {"path": path, "hash": sha256})


def dismissal_key(
    kind: str,
    *,
    hash: str | None = None,
    fields: Mapping[str, Any] | None = None,
    cover: bytes | None = None,
    size: int = 0,
    sha256: str | None = None,
    about: str = "",
) -> str:
    """A Needs attention entry's key as a dismissal carries it (A8.11, R20.24), so every copy
    matches it whatever the file's modification time: its kind, then a song's audio hash with the
    SHA-256 of its tags in one form (each field, its text in NFC, sorted, as compact JSON) and of
    its cover's bytes ("" when none); a file with neither an audio hash nor tags, its size and
    whole hash; an entry about no file (an artist's names), what it is about, in NFC."""
    if hash is not None or fields:
        form = {k: nfc(v) if isinstance(v, str) else v for k, v in (fields or {}).items()}
        tags = _sha(canonical(form).encode())
        pic = _sha(cover) if cover is not None else ""
        return f"{kind}:{hash or ''}:{tags}:{pic}"
    if sha256 is not None:
        return f"{kind}:{size}:{sha256}"
    return f"{kind}:{nfc(about)}"


def key_of(
    root: str,
    kind: str,
    about: str,
    hash: str | None,
    tags_of: Callable[[str], Tags | None],
) -> str:
    """The key of a Needs attention entry dismissed or restored (a `rootfiles.Dismissal`'s kind,
    what it is about and its song's audio hash), worked out from the folder (`dismissal_key`): a
    song's fields as the index holds them (`tags_of`, by its path) and its cover's bytes read from
    its file (none when it can't be read); a file that isn't a song, its size and whole hash; what
    is no file (an album's folder, a name), what it is about."""
    full = scanner.full_path(root, about)
    if hash is not None:
        tags = tags_of(about)
        cover = None
        try:
            typed = EXTENSIONS.get(os.path.splitext(full)[1].lower()) not in ("aac", "alac")
            found = compose.cover_of(read_pictures(full), typed)
            cover = found.data if found is not None else None
        except TagReadError, OSError:
            pass
        fields = tag_fields(tags, ()) if tags is not None else {}
        return dismissal_key(kind, hash=hash, fields=fields, cover=cover)
    try:
        if os.path.isfile(full):
            return dismissal_key(kind, size=os.path.getsize(full), sha256=scanner.whole_hash(full))
    except OSError:
        pass
    return dismissal_key(kind, about=about)


def dismissed(key: str) -> Wrote:
    return Wrote(logs.DISMISS, {"key": key})


def restored(key: str) -> Wrote:
    return Wrote(logs.RESTORE, {"key": key})


def followed(
    wrote: Sequence[Wrote], rows: Mapping[str, Row], standing: Callable[[str], bool]
) -> list[Wrote]:
    """The dismissals a save's moves carry along (the module's "Dismissals follow a folder"): for
    each folder the moves leave with no song (none of the record's songs `rows` there but those
    the save moved away or trashed, and none moved in), to the folder most of its files went to
    (`attention.follows`, the local follow's rule), each dismissal about the old folder in effect
    (`standing(key)`) dismissed under the new folder's key and restored under the old one's."""
    moves = [(str(w.change["from"]), str(w.change["to"])) for w in wrote if w.kind == logs.MOVE]
    if not moves:
        return []
    record = {nfc(p): r for p, r in rows.items()}
    gone = {nfc(old) for old, _ in moves}
    gone |= {nfc(str(w.change["path"])) for w in wrote if w.kind == logs.TRASH}
    songs = {p.rpartition("/")[0] for p, r in record.items() if r.song and p not in gone}
    songs |= {nfc(new).rpartition("/")[0] for old, new in moves
              if (r := record.get(nfc(old))) is None or r.song}  # fmt: skip
    dismiss: list[Wrote] = []
    restore: list[Wrote] = []
    for old, dest in attention.follows(moves, lambda folder: nfc(folder) in songs).items():
        for kind in attention.BY_ALBUM:
            key = dismissal_key(kind, about=attention.folder_about(old))
            if standing(key):
                dismiss.append(dismissed(dismissal_key(kind, about=attention.folder_about(dest))))
                restore.append(restored(key))
    return dismiss + restore


def folder_dismissals(root: str) -> Callable[[str], bool]:
    """Whether a key is a dismissal about a folder (attention.BY_ALBUM) in effect in the root's
    ignored.json (the newest of its kind and folder, a restoral over the dismissal it undoes): what
    a save's moves carry along (`followed`). None in a root with no ignored.json."""
    found = rootfiles.read_ignored(rootfiles.ignored_of(root))
    newest: dict[tuple[str, str], rootfiles.Dismissal] = {}
    for d in found.entries if found is not None else ():
        if d.kind in attention.BY_ALBUM:
            there = newest.get((d.kind, d.about))
            if there is None or d.changed >= there.changed:
                newest[(d.kind, d.about)] = d
    keys = {dismissal_key(k, about=a) for (k, a), d in newest.items()
            if d.modified != attention.RESTORED}  # fmt: skip
    return keys.__contains__


# ---------- the entries of a save


def _plural(n: int, one: str) -> str:
    return f"{n:,} {one}" if n == 1 else f"{n:,} {one}s"


def describe(kind: str, changes: Sequence[Mapping[str, Any]]) -> str:
    """An entry's description for the list of copies: what it holds, in words."""
    n = len(changes)
    if kind in (logs.TAGS, logs.MOVE, logs.FILE, logs.REPLACE, logs.PLAYLIST, logs.RULE):
        return records._describe(kind, changes)
    if kind == logs.RATING:
        return f"Rating on {_plural(n, 'song')}"
    if kind == logs.TRASH:
        return f"Moved to the trash: {_plural(n, 'file')}"
    if kind == logs.SETTINGS:
        names = [str(c.get("setting")) for c in changes]
        return "Settings: " + ", ".join(names[:3]) + (" and more" if names[3:] else "")
    if kind in (logs.EXCLUDE, logs.INCLUDE):
        verb = "Excluded" if kind == logs.EXCLUDE else "Included again"
        return f"{verb}: " + ", ".join(str(c.get("path")) for c in changes[:3]) + (
            " and more" if changes[3:] else "")  # fmt: skip
    if kind in (logs.SETTLE, logs.UNSETTLE):
        verb = "Settled" if kind == logs.SETTLE else "Listed again"
        return f"{verb}: " + ", ".join(str(c.get("field")) for c in changes[:3])
    verb = "Dismissed" if kind == logs.DISMISS else "Restored"
    return f"{verb}: {_plural(n, 'entry')}".replace("entrys", "entries")


@dataclass(frozen=True)
class Part:
    """One entry of a save: its kind, description and changes."""

    kind: str
    description: str
    changes: tuple[Mapping[str, Any], ...]


def _bytes(change: Mapping[str, Any]) -> int:
    return records._size(change) + 1  # and the comma after it


def parts(wrote: Sequence[Wrote], most: int = SPLIT_AT) -> list[Part]:
    """A save's entries: its changes by kind, in ORDER (each kind's in the order made), each
    entry holding at most `most` bytes of changes (one change past it alone in an entry, which
    `make` then refuses past MAX_ENTRY)."""
    by_kind: dict[str, list[Mapping[str, Any]]] = {}
    for w in wrote:
        by_kind.setdefault(w.kind, []).append(w.change)
    out: list[Part] = []
    for kind in sorted(by_kind, key=lambda k: ORDER.index(k) if k in ORDER else len(ORDER)):
        part: list[Mapping[str, Any]] = []
        size = 0
        for c in by_kind[kind]:
            cost = _bytes(c)
            if part and size + cost > most:
                out.append(Part(kind, describe(kind, part), tuple(part)))
                part, size = [], 0
            part.append(c)
            size += cost
        out.append(Part(kind, describe(kind, part), tuple(part)))
    return out


def part_of(entry: logs.Entry) -> tuple[int, int] | None:
    """Where `entry` stands among its save's entries (its place from 1, their count); None for a
    save of one entry, or a `part` not of its shape (taken as one)."""
    v = entry.obj.get(PART)
    if (
        isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v)
        and 1 <= v[0] <= v[1] <= logs.MAX_N and v[1] > 1
    ):  # fmt: skip
        return v[0], v[1]
    return None


def complete(entries: Sequence[logs.Entry]) -> list[logs.Entry]:
    """`entries` of logs, each log's in order from the next to apply, cut before the first save
    whose parts aren't all among them, so a save lands as one (A8.10). A save whose first parts
    were before those given (applied already, or dropped) goes on with the rest."""
    by_log: dict[str, list[logs.Entry]] = {}
    for e in entries:
        by_log.setdefault(e.log, []).append(e)
    keep: set[tuple[str, int]] = set()
    for identity, run in by_log.items():
        held = {e.n for e in run}
        for e in run:
            p = part_of(e)
            if p is not None and e.n + p[1] - p[0] not in held:
                break
            keep.add((identity, e.n))
    return [e for e in entries if (e.log, e.n) in keep]


# ---------- the record brought up


def _touched(wrote: Iterable[Wrote]) -> list[str]:
    """The paths of library files the changes touched, in order, once each."""
    out: dict[str, None] = {}
    for w in wrote:
        c = w.change
        if w.kind == logs.MOVE:
            out |= {str(c["from"]): None, str(c["to"]): None}
        elif w.kind in (logs.TAGS, logs.FILE, logs.REPLACE, logs.OUTSIDE, logs.TRASH,
                        logs.PLAYLIST, logs.RULE):  # fmt: skip
            out[str(c["path"])] = None
        out |= dict.fromkeys(w.gone)
    return list(out)


def outside_of(
    rows: Mapping[str, Row],
    wrote: Sequence[Wrote],
    after: Mapping[str, Row],
    whole: Callable[[str], str | None],
) -> tuple[list[Wrote], dict[str, Row]]:
    """What a save changed of another program's frames (decision 4 of Dec 12): each song it
    touched whose non-sound fingerprint read again (`after`, `rows_after`'s) differs from its
    row before (`rows`; a moved one's, where it was), as an `outside` change with the file's
    whole hash (an ID3v2.3 save makes a v2.4 original date a year), logged with the save's other
    changes so no copy plans the old bytes back; the rows with those whole hashes. A song whose
    whole hash can't be worked out keeps its old fingerprint in the record: its scan logs it."""
    was: dict[str, Row | None] = {}
    said = {str(w.change["path"]) for w in wrote if w.kind == logs.OUTSIDE}  # logged as such
    for w in wrote:
        if w.kind == logs.MOVE:
            was[str(w.change["to"])] = rows.get(str(w.change["from"]))
    out, kept = [], dict(after)
    for path in _touched(wrote):
        if path in said:
            continue
        now, then = after.get(path), was.get(path, rows.get(path))
        if now is None or then is None or not now.song or now.hash != then.hash:
            continue  # gone, not a song, or other audio (a `replace`): no frames of its kept
        if None in (now.nonsound, then.nonsound) or now.nonsound == then.nonsound:
            continue
        sha = whole(path)
        if sha is None:
            kept[path] = replace(now, nonsound=then.nonsound)
            continue
        out.append(Wrote(logs.OUTSIDE, {"path": path, "hash": now.hash, "sha256": sha,
                                        "nonsound": now.nonsound}))  # fmt: skip
        kept[path] = replace(now, sha256=sha)
    return out, kept


def rows_after(
    rows: Mapping[str, Row], wrote: Sequence[Wrote], look: Callable[[str], Row | None]
) -> dict[str, Row]:
    """The record's rows once the changes are logged: each path they touched read again as the
    scan reads it (`look`; None: no file there, its row gone), keeping when it was added (a moved
    file's from where it was), a playlist's list or rule as its entry says; the rows under a
    folder excluded forgotten, as the scan forgets them (A8.12)."""
    out = dict(rows)
    before: dict[str, Row | None] = {}  # the row each path's file had: a moved file's, its old
    hints: dict[str, Wrote] = {}
    for w in wrote:
        if w.kind == logs.MOVE:
            before[str(w.change["to"])] = rows.get(str(w.change["from"]))
        elif w.kind == logs.EXCLUDE:
            folder = str(w.change["path"])
            out = {p: r for p, r in out.items() if not records.under(p, [folder])}
        if w.lines is not None or w.rule is not None:
            hints[str(w.change["path"])] = w
    for path in _touched(wrote):
        now = look(path)
        if now is None:
            out.pop(path, None)
            continue
        was = before.get(path, out.get(path))
        if was is not None:  # when it was added, and a playlist's list or rule, carried on
            now = replace(now, added=now.added if now.added is not None else was.added)
            if now.lines is None and now.rule is None and not now.song:
                now = replace(now, lines=was.lines, rule=was.rule)
        hint = hints.get(path)
        if hint is not None:  # the list or rule as the change says
            now = replace(now, lines=hint.lines, rule=hint.rule)
        out[path] = now
    return dict(sorted(out.items()))


# ---------- the journal


def _whole(path: str) -> str | None:
    """A file's whole hash as the scan works it out; None when it can't be read."""
    try:
        return scanner.whole_hash(path)
    except OSError as e:
        log.warning("couldn't hash %s for the sync log: %s", path, e)
        return None


@dataclass
class _Attached:
    log: logs.Log
    keeper: logs.Keeper
    computer: str
    record: records.Record | None
    save_record: Callable[[records.Record], object]
    look: Callable[[str], Row | None]
    grew: Callable[[], object]
    sharing: Callable[[], bool] = lambda: False
    share: Callable[[Part, str | None], bool] = lambda part, name: False
    whole: Callable[[str], str | None] = lambda path: None


@dataclass
class Logged:
    """What `Journal.log` made: the entries, in order, and why it stopped short ("": it didn't)."""

    entries: list[logs.Entry] = field(default_factory=list)
    stopped: str = ""


class Journal:
    """The app's one handle on logging (the module's "The journal"): `now_ms()` this computer's
    clock in UTC milliseconds, `name()` its display name as an entry carries it, `paired()`
    whether the library is paired now. It logs nothing until `attach`."""

    def __init__(
        self,
        *,
        now_ms: Callable[[], int],
        name: Callable[[], str],
        paired: Callable[[], bool] = lambda: True,
    ) -> None:
        self.lock = threading.RLock()
        self._now_ms, self._name, self._paired = now_ms, name, paired
        self._on: _Attached | None = None

    def attach(
        self,
        log_: logs.Log,
        keeper: logs.Keeper,
        computer: str,
        *,
        record: records.Record | None = None,
        save_record: Callable[[records.Record], object] = lambda r: None,
        look: Callable[[str], Row | None] = lambda path: None,
        grew: Callable[[], object] = lambda: None,
        sharing: Callable[[], bool] = lambda: False,
        share: Callable[[Part, str | None], bool] = lambda part, name: False,
        whole: Callable[[str], str | None] = lambda path: None,
    ) -> None:
        """Sync's engine hands over this folder's log, where its entries are kept, this computer's
        id, the record (None: none yet; then only the log is written) with how it is saved, the
        scan's read of one file (`look`, a path under the root: its row, None when no file is
        there), and what to tell once the log grew (the exchange, to send it). While `sharing()`
        (another computer holds the shared folder's claim, A8.18) a save is written to this
        computer's own file instead (`share`: each part, with the display name a placing kind
        carries), never logged here. `whole` gives a file's whole hash (a path under the root;
        None: it can't be read), for the `outside` part of a save that changed another program's
        frames (`outside_of`)."""
        with self.lock:
            self._on = _Attached(log_, keeper, computer, record, save_record, look, grew, sharing,
                                 share, whole)  # fmt: skip

    def taken(self, record: records.Record | None) -> None:
        """The record as sync's engine has it now (a batch's, a scan's): the next save brings it
        up from there."""
        with self.lock:
            if self._on is not None:
                self._on.record = record

    def detach(self) -> None:
        with self.lock:
            self._on = None

    @property
    def record(self) -> records.Record | None:
        with self.lock:
            return self._on.record if self._on is not None else None

    @property
    def logging(self) -> bool:
        """Whether a change made now is logged: attached, and the library paired."""
        with self.lock:
            return self._on is not None and self._paired()

    def rows(self) -> Callable[[str], Row | None]:
        """The record's row of a path, for `reported` (None: none)."""
        rec = self.record
        held = dict(rec.rows) if rec is not None else {}
        return held.get

    def saved(
        self,
        root: str,
        saved: Sequence[object],
        whole: Callable[[str], str | None] = _whole,
        also: Sequence[Wrote] = (),
    ) -> Logged:
        """A save under `root` ended (tags.Batch's record told it, `history.Recording.finished`):
        what it wrote (`reported`, a file's whole hash by `whole`) logged, with the choice it was
        or undid (`also`, `choices`), the last of its parts; the files a choice on a trash or on
        files at one path sent to the trash are its choice's, not entries of their own. Nothing is
        worked out while not `logging`."""
        if not (saved or also) or not self.logging:
            return Logged()
        wrote = reported(root, saved, whole=whole, look=self.rows())
        if also and also[0].change.get("field") in JUDGED and also[0].kind == logs.SETTLE:
            gone = tuple(str(w.change["path"]) for w in wrote if w.kind == logs.TRASH)
            wrote = [w for w in wrote if w.kind != logs.TRASH]
            also = [replace(also[0], gone=gone), *also[1:]]
        if any(w.kind == logs.MOVE for w in wrote):  # the dismissals its moves carry along
            rec = self.record
            rows = dict(rec.rows) if rec is not None else {}
            wrote += followed(wrote, rows, folder_dismissals(root))
        return self.log([*wrote, *also])

    def settle_of(self, listing: str) -> tuple[str, int] | None:
        """The latest choice of the listing `listing` (its id) made in this folder that its log
        still holds: its log and number, which an Undo of it names; None for none."""
        with self.lock:
            on = self._on
            if on is None:
                return None
            own = on.log.own
            for n in range(on.log.highest(own), on.log.chain(own).base, -1):
                data = on.keeper.read(own, n)
                entry = logs.read(data) if data is not None else None
                if entry is None or entry.kind != logs.SETTLE or not entry.readable:
                    continue
                changes = entry.obj.get("changes")
                if any(isinstance(c, dict) and c.get("listing") == listing
                       for c in (changes if isinstance(changes, list) else ())):  # fmt: skip
                    return own, n
        return None

    def log(self, wrote: Sequence[Wrote], most: int = SPLIT_AT) -> Logged:
        """The changes of one save, or one value kept, logged as its entries (`parts`), each made
        in this folder's own log, kept, taken and applied; the record brought up with them
        (`rows_after`) and saved. Nothing while not `logging`, nor for no change."""
        out = Logged()
        if not wrote:
            return out
        with self.lock:
            on = self._on
            if on is None or not self._paired():
                return out
            after: dict[str, Row] | None = None
            if on.record is not None and not on.sharing():  # its files read again, once
                after = rows_after(on.record.rows, wrote, on.look)
                more, after = outside_of(on.record.rows, wrote, after, on.whole)
                wrote = [*wrote, *more]
            made = parts(wrote, most)
            count = len(made)
            if on.sharing():  # another computer syncs this folder: its claimer logs it (A8.18)
                for p in made:
                    named = self._name() if p.kind in logs.PLACING else None
                    if not on.share(p, named):
                        out.stopped = "this computer's saves file couldn't be written"
                        log.warning("a save wasn't kept for the claimer: %s", out.stopped)
                        break
                return out
            for i, p in enumerate(made, 1):
                extra = {PART: [i, count]} if count > 1 else None
                name = {"name": self._name()} if p.kind in logs.PLACING else {}
                try:
                    entry = on.log.make(on.computer, self._now_ms(), p.kind, p.description,
                                        p.changes, extra=extra, **name)  # fmt: skip
                except (logs.OwnLogCut, logs.EntryError) as e:
                    out.stopped = str(e)
                    break
                if not on.keeper.keep(entry):
                    out.stopped = f"entry {entry.n} of {entry.log} couldn't be kept"
                    break
                on.log.add(entry, self._now_ms())
                on.log.mark_applied(entry.log, entry.n)
                out.entries.append(entry)
            if out.stopped:
                log.warning("a save wasn't logged whole (%s): the next scan logs the rest",
                            out.stopped)  # fmt: skip
            if out.entries and not out.stopped and on.record is not None and after is not None:
                on.record = _brought_up(on.record, on.log, after)
                on.save_record(on.record)
            if out.entries:
                log.info("logged %d entries (%s) in %s, up to %d", len(out.entries),
                         ", ".join(e.kind for e in out.entries), on.log.own,
                         out.entries[-1].n)  # fmt: skip
                on.grew()
        return out


def _brought_up(rec: records.Record, log_: logs.Log, rows: Mapping[str, Row]) -> records.Record:
    """The record with its rows, its counter at the own log's highest and its own position
    moved there; what it had seen of the other logs as it was (a batch moves those, A8.13)."""
    own = log_.own
    n = log_.highest(own)
    fp = log_.fingerprint_at(own, n) or logs.NONE
    seen = dict(rec.seen) | ({own: (n, fp)} if n else {})
    return replace(rec, log=own, n=n, fingerprint=fp, seen=seen, rows=dict(rows))


# ---------- Move to trash, kept where the trash put it (decision 2 of Dec 12, A8.14)

TrashAt = art.Trash  # moves to the trash: where it went, or whether


def _contents(
    root: str, full: str, look: Callable[[str], Row | None]
) -> list[tuple[str, str, Row]]:
    """Each file at `full` (a file, or every file under a folder) before it goes to the trash: its
    path under the root, its path inside what goes ("" for the file itself), and its row as the
    scan reads it."""
    rel = rootfiles.path_under(root, full)
    if rel is None:
        return []
    if not os.path.isdir(full):
        row = look(rel)
        return [(rel, "", row)] if row is not None else []
    out = []
    for folder, _dirs, files in os.walk(full):
        for name in sorted(files):
            inside = os.path.relpath(os.path.join(folder, name), full)
            row = look(f"{rel}/{inside.replace(os.sep, '/')}")
            if row is not None:
                out.append((row.path, inside, row))
    return out


def kept_trash(
    root: str,
    trash: TrashAt,
    logging: Callable[[], bool],
    look: Callable[[str], Row | None] | None = None,
) -> Callable[[str], bool]:
    """Move to trash's own trash (R2.11, an `art.Trash`) in a paired library (`logging`): the file
    or folder moved by `trash` (`art.to_trash_at`), and where the trash put each file kept in
    `.musikata/sync/trashed.json` with its hashes (a song's audio hash, any other file's whole
    hash), as sync's own trash steps keep them (`apply.Folder.trash`), so a song a winning edit
    brings back is restored from this copy's trash. While not paired, or when `trash` says only
    whether it moved (a bool), nothing is kept; one that can't be kept is logged."""
    read = look or looker(root)

    def move(full: str) -> bool:
        if not logging():
            return bool(trash(full))
        files = _contents(root, full, read)
        where = trash(full)
        if not where:
            return False
        if isinstance(where, str) and files:
            binned = [
                apply.Binned(path, os.path.join(where, inside) if inside else where, row.size,
                             row.hash, row.sha256 if row.hash is None else None)
                for path, inside, row in files
            ]  # fmt: skip
            if not apply.save_binned(root, [*apply.load_binned(root), *binned]):
                log.warning("where %s went in the trash couldn't be kept", full)
        return True

    return move


# ---------- the change history's entries of sync (A3.5, R20.13, R20.16)


def _undoable(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Row fields by the names the change history keeps them (compose.FIELDS'), those Undo can
    put back: the pictures, whose bytes it doesn't keep here, and names it doesn't know left
    out."""
    return {history.FIELD_OF[k]: v for k, v in fields.items() if k in history.FIELD_OF}


def _tags_change(path: str, hash_: str | None, old: Mapping[str, Any],
                 new: Mapping[str, Any]) -> history.FileChange | None:  # fmt: skip
    """A song's fields changed from `old` to `new` (row fields) as the history keeps it: each that
    changed, its old value and the new; None when none Undo can put back did."""
    names = sorted(k for k in set(old) | set(new) if canonical(old.get(k)) != canonical(new.get(k)))
    before = _undoable({k: old.get(k) for k in names})
    after = _undoable({k: new.get(k) for k in names})
    if not before:
        return None
    return history.FileChange(path, hash_, before, after)


def received_files(steps: Iterable[apply.Step]) -> list[history.FileChange]:
    """The files of a batch received from other copies, as its change history entry keeps them
    (A3.5, A8.13), from the steps made: a song's fields written, its old values known (`was`); a
    move, its old place; a file placed that wasn't there, `added` (Undo moves it to the trash,
    asking first, R20.16); one moved to the trash, `trashed`. A change outside MusiKata's fields
    keeps nothing Undo could put back."""
    out: list[history.FileChange] = []
    for s in steps:
        if s.kind == apply.TAGS and s.was is not None and s.now is not None:
            change = _tags_change(s.path, s.was.ident, s.was.fields, s.now.fields)
            if change is not None:
                out.append(change)
        elif s.kind == apply.MOVE and s.to is not None:
            out.append(history.FileChange(s.to, s.song[1] or None, {}, moved_from=s.path))
        elif s.kind == apply.PLACE:
            ident = s.now.ident if s.now is not None else (s.song[1] or None)
            out.append(history.FileChange(s.path, ident, {}, added=True))
        elif s.kind == apply.TRASH:
            ident = s.was.ident if s.was is not None else (s.song[1] or None)
            out.append(history.FileChange(s.path, ident, {}, trashed=True))
    return history.combined(out)


def received_entry(
    steps: Sequence[apply.Step],
    senders: Sequence[str],
    names: Mapping[str, str],
    computer: str,
    when: datetime,
) -> history.Entry | None:
    """A batch received from other copies as its change history entry (R20.16, A3.5): on this
    computer (`computer`), at `when`, naming the computers it came from (`senders`, their ids;
    `names` their display names), "From Laptop: tags of 12 songs, 3 songs added"; None when it
    keeps no file."""
    files = received_files(steps)
    if not files:
        return None
    text = apply.describe(steps, [names.get(c, "another computer") for c in senders])
    return history.Entry("", when, computer, history.RECEIVED, text, tuple(files),
                         from_=tuple(senders))  # fmt: skip


def found_text(name: str, changes: Sequence[records.Change]) -> str:
    """What a scan found, as Change history says it (R20.13): "Found on Desktop: 3 songs added",
    `name` this computer's display name."""
    of: dict[str, int] = {}
    for c in changes:
        of[c.kind] = of.get(c.kind, 0) + len(c.changes)
    parts = []
    for kind, one, done in (
        (logs.TAGS, "song", "tags of {}"), (logs.OUTSIDE, "song", "{} changed outside MusiKata"),
        (logs.FILE, "file", "{} added"), (logs.REPLACE, "file", "{} replaced"),
        (logs.MOVE, "file", "{} moved"), (logs.MISSING, "file", "{} missing"),
        (logs.PLAYLIST, "playlist", "{} changed"), (logs.RULE, "smart playlist", "{} changed"),
    ):  # fmt: skip
        if of.get(kind):
            parts.append(done.format(_plural(of[kind], one)))
    return f"Found on {name}: {', '.join(parts) or 'nothing changed'}"


def found_files(
    rows: Mapping[str, Row], changes: Sequence[records.Change]
) -> list[history.FileChange]:
    """What a scan found as its change history entry's files (R20.13: "undoable where an old value
    is known"): a song's fields, their old values the record's (`rows`, as it held them before);
    a move, its old place; a file new, `added`; one gone, `deleted` (nothing can bring it back).
    A replaced file, a change outside MusiKata's fields and a playlist's list keep nothing Undo
    could put back."""
    out: list[history.FileChange] = []
    for change in changes:
        for c in change.changes:
            if change.kind == logs.TAGS:
                was = rows.get(str(c["path"]))
                if was is not None:
                    new = dict(was.fields) | dict(c["fields"])
                    done = _tags_change(str(c["path"]), c.get("hash"), was.fields, new)
                    if done is not None:
                        out.append(done)
            elif change.kind == logs.MOVE:
                out.append(history.FileChange(str(c["to"]), c.get("hash"), {},
                                              moved_from=str(c["from"])))  # fmt: skip
            elif change.kind == logs.FILE:
                ident = c.get("hash") or c.get("sha256")
                out.append(history.FileChange(str(c["path"]), ident, {}, added=True))
            elif change.kind == logs.MISSING:
                out.append(history.FileChange(str(c["path"]), c.get("hash"), {}, deleted=True))
    return history.combined(out)


def found_entry(
    rows: Mapping[str, Row],
    changes: Sequence[records.Change],
    name: str,
    computer: str,
    when: datetime,
) -> history.Entry | None:
    """What a scan found and logged in a paired library as its change history entry (R20.13): on
    this computer, at `when`, "Found on Desktop: …" (`name`, its display name); None when it
    keeps no file."""
    files = found_files(rows, changes)
    if not files:
        return None
    return history.Entry("", when, computer, history.FOUND, found_text(name, changes),
                         tuple(files))  # fmt: skip


def keep_history(root: str, entry: history.Entry | None, on: bool) -> history.Entry | None:
    """A received batch's or a scan's entry written into the root's change history, unless the
    history is off (`on`, R13.3: none then) or there is none; the entry as written. Raises
    OSError when it can't be written."""
    if entry is None or not on:
        return None
    return history.save_entry(history.folder_of(root), entry)
