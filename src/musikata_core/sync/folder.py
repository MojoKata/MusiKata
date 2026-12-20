"""The music folder as sync's engine reaches it (A8.1's edges, #179's engine slice): the thin parts
of `replica` that touch a real disk, each small enough to read whole. Nothing here decides; each
only reads or writes what the logic said.

    read = Reader(root, reads=Reads(index))    # the scan's read of a file, from its last read
    rows = scan_rows(root, skip, read)         # every file the scan doesn't skip, as rows
    read.scanned(rows)                         # the reads kept in the index for a restart
    write = tag_writer(root)                   # a batch's `tags` step into a song (A3.4's save)
    Values(root).write(scope, key, value)      # a value kept beside the files, into its store
    found = load(root, computer, library, now) # record.json, base.json, aside.json and the log

**The scan's read** (`Reader`) is `journal.looker`'s (A8.12: the same form the journal's rows
take, `tag_fields`), answered from the file's last read while its size and modification time are
the same (the run's check before each step, `apply.Folder.matches`, never reads whole files again),
kept in the index across restarts (`Reads`: `sync_read`, decision 2 of Dec 12), and with the
rating `ratings.json` keeps for a song whose ratings are kept there (R10.3) in its fields, as a
save logs it (`rating`), so no scan finds it cleared.

**A tags step** (`tag_writer`): the fields an entry names written as a save writes them
(`tags.safe.save`, the cover and the other pictures from `blobs/` by their hash), but the rating of
a song whose ratings are kept in `ratings.json` (R10.3, R10.4), which goes there.

**The values kept beside the files** (`Values`, A8.13): a setting into the root's settings.json
(`settings.set_root`, by its group and field), an exclusion as a `.musikataignore` made or removed
(`scanner.ignore`, `unignore`), an ordinary playlist's list written over its file's lines
(`merge.write_list`, each entry's `#EXTINF` kept), a smart playlist's rule into its file's
`#MUSIKATA-RULE:` line; a computer's color is the cluster's (`engine` keeps it in cluster.json).
Each says the files it changed, read again into the record so no scan logs them; none of it goes
through the journal, so nothing is logged again."""

from __future__ import annotations

import json
import logging
import os
import posixpath
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from musikata_core import db, history, playlists, ratings, scanner, settings, smart
from musikata_core.sync import apply, journal, merge, record, store, transfer
from musikata_core.sync import aside as asides
from musikata_core.sync import log as logs
from musikata_core.sync.record import Row
from musikata_core.tags import EXTENSIONS, Picture, compose
from musikata_core.tags.safe import save as save_tags

log = logging.getLogger(__name__)

BASE_FILE = "base.json"


def write_ratings(root: str) -> bool:
    """R10.3's setting, the root's `tags.write_ratings` (True unless it is off)."""
    text, _ = settings.read_root(settings.root_path(root))
    data = settings.parse_root(text).data if text is not None else {}
    group = data.get("tags") if isinstance(data, dict) else None
    value = group.get("write_ratings") if isinstance(group, dict) else None
    return value is not False


def kept_apart(path: str, write: bool) -> bool:
    """Whether a song's rating is kept in ratings.json: its kind holds none, or the setting."""
    kind = EXTENSIONS.get(os.path.splitext(path)[1].lower())
    return kind is not None and not ratings.in_file(kind, write)


Read = tuple[int, int, Row]  # a file's size and modification time, and its row read then
TICK_NS = 2_000_000_000  # the coarsest disk clock (FAT's 2 s): a time newer than this, not kept


class Reads:
    """The scan's reads kept in the index (`sync_read`, A2.1; decision 2 of Dec 12), so a
    restart reads only the files changed since: `load` gives them all, `save` writes those read
    since and takes out those gone. A row that can't be read back is passed by (read again)."""

    def __init__(self, index: db.Index) -> None:
        self.index = index

    def load(self) -> dict[str, Read]:
        out = {}
        try:
            found = self.index.read().execute("SELECT path, size, mtime_ns, row FROM sync_read")
            for path, size, mtime, text in found:
                try:
                    out[path] = (size, mtime, record.row_of(json.loads(text)))
                except (ValueError, record.RecordError) as e:
                    log.warning("sync's kept read of %s passed by: %s", path, e)
        except sqlite3.Error as e:
            log.warning("sync's kept reads couldn't be read: every file is read again: %s", e)
        return out

    def save(self, read: Mapping[str, Read], gone: Collection[str]) -> None:
        rows = [(p, size, mtime, json.dumps(r.to_json(), ensure_ascii=False))
                for p, (size, mtime, r) in sorted(read.items())]  # fmt: skip

        def write(c: sqlite3.Connection) -> None:
            c.executemany("DELETE FROM sync_read WHERE path = ?", [(p,) for p in sorted(gone)])
            c.executemany(
                "INSERT INTO sync_read (path, size, mtime_ns, row) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (path) DO UPDATE SET size = excluded.size,"
                " mtime_ns = excluded.mtime_ns, row = excluded.row",
                rows,
            )

        try:
            self.index.write(write).result()
        except sqlite3.Error as e:
            log.warning("sync's reads couldn't be kept: the next start reads them again: %s", e)


class Reader:
    """The scan's read of one file under `root` (`journal.looker`), from its last read while its
    size and modification time are the same; `look` reads it whole (tests pass a fake). With
    `reads` (the index's, `Reads`), the reads are kept there too, so a restart reads only what
    changed: loaded at the first read, and written at the end of each scan (`scanned`). A file
    whose time is within the disk's coarsest tick of now (`TICK_NS`) is read but not kept, and
    one MusiKata wrote (`wrote`) is read whole again: a rewrite of the same size in one tick
    keeps size and time (L2 of the S9 review)."""

    def __init__(
        self,
        root: str,
        look: Callable[[str], Row | None] | None = None,
        most: int = 200_000,
        reads: Reads | None = None,
        now_ns: Callable[[], int] = time.time_ns,
    ) -> None:
        self.root, self._look = root, look or journal.looker(root)
        self._kept: dict[str, Read] = {}
        self._most = most
        self._apart: tuple[int, dict[str, int]] | None = None  # ratings.json's, by its mtime
        self._reads, self._loaded = reads, reads is None
        self._fresh: dict[str, Read] = {}  # read since the last `scanned`, to keep
        self._known: set[str] = set()  # the paths the index keeps a read of
        self._lock = threading.Lock()  # the scan's thread and a save's (the journal's look)
        self.looked = 0  # files read whole (not answered from a kept read)
        self._now = now_ns  # the wall clock, as file times are kept (tests pass their own)

    def _stat(self, path: str) -> tuple[int, int] | None:
        try:
            st = os.stat(scanner.full_path(self.root, path))
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        assert self._reads is not None
        found = self._reads.load()
        with self._lock:
            self._known = set(found)
            for path, read in list(found.items())[: self._most]:
                self._kept.setdefault(path, read)

    def __call__(self, path: str) -> Row | None:
        self._load()
        st = self._stat(path)
        if st is None:
            with self._lock:
                self._kept.pop(path, None)
            return None
        with self._lock:
            kept = self._kept.get(path)
        if kept is not None and kept[:2] == st:
            return self._rated(kept[2])
        row = self._look(path)
        self.looked += 1
        if row is None:
            return None
        if self._now() - st[1] < TICK_NS:  # its time within the disk's tick: a rewrite of the
            return self._rated(row)  # same size in that tick would read as this (L2): not kept
        with self._lock:
            if len(self._kept) >= self._most:
                self._kept.clear()
            self._kept[path] = self._fresh[path] = (*st, row)
        return self._rated(row)

    def wrote(self, paths: Iterable[str]) -> None:
        """MusiKata wrote these files (a save, a batch's step or value): their last reads let go
        of, so the next read reads them, whatever their size and time (L2 of the S9 review)."""
        with self._lock:
            for p in paths:
                self._kept.pop(p, None)
                self._fresh.pop(p, None)

    def scanned(self, seen: Collection[str]) -> None:
        """A whole scan ended, `seen` the paths it read: the reads since kept in the index, and
        those of paths it didn't see taken out."""
        if self._reads is None:
            return
        with self._lock:
            fresh, self._fresh = self._fresh, {}
            gone = self._known - set(seen)
            self._known = (self._known - gone) | set(fresh)
        self._reads.save(fresh, gone)

    def full(self, full: str) -> Row | None:
        """By its full path, as `apply.Folder` asks."""
        rel = os.path.relpath(full, self.root).replace(os.sep, "/")
        return self(rel)

    def _ratings(self) -> dict[str, int]:
        path = ratings.file_of(self.root)
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return {}
        if self._apart is None or self._apart[0] != mtime:
            found = ratings.read(path)
            stars = {e.path: e.stars for e in found.entries} if found is not None else {}
            self._apart = (mtime, stars)
        return self._apart[1]

    def _rated(self, row: Row) -> Row:
        if not row.song or not kept_apart(row.path, write_ratings(self.root)):
            return row
        stars = self._ratings().get(row.path, 0)
        fields = {k: v for k, v in row.fields.items() if k != "rating"}
        if stars:
            fields["rating"] = stars
        return replace(row, fields=dict(sorted(fields.items())))


def scan_rows(
    root: str,
    skip: Iterable[str],
    read: Callable[[str], Row | None],
    tree: scanner.Tree | None = None,
) -> dict[str, Row]:
    """Every file the scan doesn't skip (R20.15, `scanner.walk`), as the record's rows; `tree`
    gets what the walk went through (the links that lead nowhere among it)."""
    out = {}
    for seen in scanner.walk(root, skip, tree=tree):
        row = read(seen.path)
        if row is not None:
            out[seen.path] = row
    return out


def picture_of(root: str, sha: str) -> bytes | None:
    """A picture by its hash from `blobs/` (A8.14), its bytes checked."""
    import hashlib

    try:
        with open(os.path.join(transfer.blobs_dir(root), sha), "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data if hashlib.sha256(data).hexdigest() == sha else None


def changes_of(root: str, fields: Mapping[str, Any]) -> dict[str, object]:
    """An entry's fields as a save's changes (R4.1's names): every field the song holds, those it
    doesn't cleared; its cover and its other pictures from `blobs/` by hash (one not there is
    left as the file has it)."""
    cleared: dict[str, object] = {"genres": [], "compilation": False}
    out: dict[str, object] = {
        f: cleared.get(f) for f in history.ENTRY_NAMES if f not in ("rating", "mbids")
    }
    for name, value in fields.items():
        if name == "cover":
            data = picture_of(root, value) if isinstance(value, str) else None
            if value is None:
                out["cover"] = None
            elif data is not None:
                out["cover"] = Picture(compose.FRONT, compose.image_mime(data), data)
        elif name == "others":
            pics = [picture_of(root, v) for v in value] if isinstance(value, list) else []
            if all(p is not None for p in pics):
                out["others"] = tuple(Picture(0, compose.image_mime(p), p)
                                      for p in pics if p is not None)  # fmt: skip
        elif name in history.FIELD_OF and name != "rating":
            out[history.FIELD_OF[name]] = cleared.get(history.FIELD_OF[name]) if value is None \
                else value  # fmt: skip
    return out


def tag_writer(
    root: str,
    now: Callable[[], str] | None = None,
    options: Callable[[], Mapping[str, Any]] = dict,
) -> Callable[[str, Mapping[str, Any]], None]:
    """A batch's `tags` step written into the song at a full path (the module's "A tags step"),
    as a save writes it with the root's settings as they are at each write (`options`: the
    writer's ID3 version, modification times and rating scale, `tags.save`'s; none: its
    defaults)."""

    def write(full: str, fields: Mapping[str, Any]) -> None:
        rel = os.path.relpath(full, root).replace(os.sep, "/")
        apart = kept_apart(rel, write_ratings(root))
        changes = changes_of(root, fields)
        if not apart:
            changes["rating"] = fields.get("rating")
        save_tags(full, changes, audio_hash=scanner.audio_hash, **options())
        if apart:
            stars = fields.get("rating")
            when = now() if now is not None else logs.iso(0)
            kind = EXTENSIONS.get(os.path.splitext(rel)[1].lower(), "")
            audio = scanner.audio_hash(full, kind)
            entry = ratings.Entry(rel, audio, stars if isinstance(stars, int) else 0, when)
            ratings.save(ratings.file_of(root), [entry], lambda p: False)

    return write


# ---------- the values kept beside the files


def _rule_line(value: Any) -> str:
    return str(smart.RULE + json.dumps(value, ensure_ascii=False, separators=(",", ":")))


class Values:
    """A value kept beside the files written into its store (the module's "The values")."""

    def __init__(self, root: str) -> None:
        self.root = root

    def write(self, scope: str, key: str, value: Any) -> Sequence[str] | None:
        if scope == merge.SETTING:  # by its path in settings.json, at any depth (M3)
            return [] if settings.set_root_at(self.root, key.split("."), value) else None
        if scope == merge.EXCLUDED:
            if value:
                scanner.ignore(self.root, key)
            else:
                scanner.unignore(self.root, key)
            return []
        if scope == merge.LIST:
            return self._list(key, value)
        if scope == merge.RULE:
            return self._rule(key, value)
        return []  # a color: the cluster's (engine); a dismissal: #180's

    def holds(self, scope: str, key: str, value: Any) -> bool:
        """Whether the playlist's file at `key` holds the list or rule `value` now, as `write`
        writes it: what recovery asks of one a crash may have caught written (A8.13)."""
        if not os.path.isfile(scanner.full_path(self.root, key)):
            return False
        p, folder = self._read(key), posixpath.dirname(key)
        if scope == merge.RULE:
            return p.header[:1] == (_rule_line(value),)
        there = [playlists.resolve(e.location, folder, self.root) or e.location for e in p.entries]
        wanted = [str(x[0]) for x in value if isinstance(x, list) and len(x) == 2]
        return [merge.nfc(x) for x in there] == [merge.nfc(x) for x in wanted]

    def _read(self, key: str) -> playlists.Playlist:
        try:
            with open(scanner.full_path(self.root, key), "rb") as f:
                return playlists.parse(f.read(), playlists.kind_of(key) or "m3u8")
        except OSError:
            return playlists.Playlist()

    def _list(self, key: str, value: Any) -> list[str]:
        folder = posixpath.dirname(key)
        p = self._read(key)
        lines = []
        for e in p.entries:
            at = playlists.resolve(e.location, folder, self.root)
            lines.append((at or e.location, None, e))
        wanted = [(str(x[0]), x[1]) for x in value if isinstance(x, list) and len(x) == 2]
        out = []
        for path, _, kept in merge.write_list(lines, wanted):
            location = playlists.relative_to(path, folder)
            if isinstance(kept, playlists.Entry):
                out.append(replace(kept, location=location))
            else:
                out.append(playlists.Entry(location))
        self._write(key, replace(p, entries=tuple(out)))
        return [key]

    def _rule(self, key: str, value: Any) -> list[str]:
        p = self._read(key)
        line = _rule_line(value)
        header = [h for h in p.header if not h.upper().startswith(smart.RULE)]
        self._write(key, replace(p, header=(line, *header)))
        return [key]

    def _write(self, key: str, p: playlists.Playlist) -> None:
        full = scanner.full_path(self.root, key)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        playlists.write_file(full, playlists.compose(p, p.encoding))


# ---------- what the folder's sync files hold at start


def base_path(root: str) -> str:
    return os.path.join(store.sync_dir(root), BASE_FILE)


def save_base(root: str, library: str, base: Any) -> bool:
    from musikata_core.sync import replica

    return store.write_json(base_path(root), replica.base_to_file(library, base), 1)


@dataclass(frozen=True)
class Found:
    """A folder's sync files as read at start: the record (None: none, or one that isn't), its
    file's state, the merge base, the changes set aside and their file, the log, `batch.json`."""

    record: record.Record | None
    record_file: store.RecordFile
    base: Any
    aside: asides.Aside
    aside_file: store.AsideFile
    log: logs.Log
    batch: Mapping[str, Any] | None


def load(root: str, library: str, now_ms: int, identity: Callable[[], str]) -> Found:
    """record.json, base.json, aside.json, the log (its own identity the record's, else a new
    one) and batch.json, each read in its shapes."""
    from musikata_core.sync import replica

    rf = store.load_record(root)
    rec = rf.found.record
    rec = rec if rec is not None and rec.library == library else None
    base = replica.base_from_file(store.read_json(base_path(root), 1).data, library)
    af = store.load_aside(root)
    own = rec.log if rec is not None else identity()
    applied = {k: n for k, (n, _) in rec.seen.items()} if rec is not None else {}
    found = store.load_log(root, own, applied, now_ms)
    batch = store.read_json(os.path.join(store.sync_dir(root), apply.BATCH_FILE), apply.FORMAT)
    doc = batch.data if isinstance(batch.data, dict) else None
    if batch.state not in (store.MISSING, store.OK) and doc is None:
        doc = {}  # there, and can't be read: a cut (A8.12)
    return Found(rec, rf, base, af.kept, af, found.log, doc)
