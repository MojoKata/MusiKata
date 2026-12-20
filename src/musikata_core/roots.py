"""A root's id and finding its index (A2.9, R1.5): the index and caches of a root are kept under
its id, made when it's first opened and kept in <root>/.musikata/root.json, so a drive given
another letter or mount point keeps its index, and a copy of a root, keeping its id, gets one of
its own, kept under the id and its path. A paired root's index also keeps the log identity its
folder had when this computer last synced it (`synced_log`, A8.12's checks)."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import logging
import os
import secrets
import shutil
import sys
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from .clock import Clock, SystemClock

log = logging.getLogger(__name__)
KEEP = timedelta(days=180)  # an index not opened for longer is removed (A2.9)
FORMAT = 1  # root.json's and index.json's format (A2.10)


def roots_dir(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """Where this computer keeps each root's index (R1.5's table); MUSIKATA_DATA moves it
    (docs/process/development.md)."""
    if env.get("MUSIKATA_DATA"):
        return os.path.join(env["MUSIKATA_DATA"], "roots")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    if platform.startswith("win"):
        local = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return os.path.join(local, "MusiKata", "Roots")
    if platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "MusiKata", "Roots")
    data = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return os.path.join(data, "musikata", "roots")


def caches_dir(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """Where this computer keeps each root's caches, cover thumbnails among them (R1.5's table),
    each root's under its index's key; MUSIKATA_DATA moves them beside the indexes."""
    if env.get("MUSIKATA_DATA"):
        return os.path.join(env["MUSIKATA_DATA"], "cache")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    if platform.startswith("win"):
        local = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return os.path.join(local, "MusiKata", "Cache")
    if platform == "darwin":
        return os.path.join(home, "Library", "Caches", "MusiKata")
    return os.path.join(env.get("XDG_CACHE_HOME") or os.path.join(home, ".cache"), "musikata")


def logs_dir(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """Where this computer keeps the App log (R14.3, R1.5's table); MUSIKATA_DATA moves it beside
    the indexes and caches."""
    if env.get("MUSIKATA_DATA"):
        return os.path.join(env["MUSIKATA_DATA"], "logs")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    if platform.startswith("win"):
        local = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return os.path.join(local, "MusiKata", "Logs")
    if platform == "darwin":
        return os.path.join(home, "Library", "Logs", "MusiKata")
    state = env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    return os.path.join(state, "musikata")


def path_key(root: str) -> str:
    """The folder name of a root that holds no id of its own (R1.5.2): a hash of its path."""
    return "path-" + hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:16]


def copy_key(library: str, root: str) -> str:
    """The folder name of a second copy's index (A2.9): its library id, which it keeps, and a hash
    of its path."""
    return f"{library}-at-{hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:16]}"


def decide(recorded: str | None, root: str, recorded_holds_same_id: bool) -> str:
    """What opening `root` under an id whose index last opened it at `recorded` means: "use" (the
    same path, or a new index), "moved" (the old path no longer holds a root with this id) or
    "copy" (it still does, so this is a second copy of that library, with an index of its own)."""
    if recorded is None or os.path.normcase(recorded) == os.path.normcase(root):
        return "use"
    return "copy" if recorded_holds_same_id else "moved"


def stale(last_opened: Mapping[str, datetime], now: datetime) -> list[str]:
    """The index folders not opened for 180 days."""
    return sorted(name for name, when in last_opened.items() if now - when > KEEP)


@dataclass(frozen=True)
class Found:
    """Where a root's index is, under which key, and whether the root's .musikata can be
    written."""

    folder: str
    key: str
    writable: bool


def _read_json(path: str) -> dict[str, object] | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: str, data: Mapping[str, object], why: str) -> bool:
    """Written to a new temporary file beside it, of a name no one else has, made exclusively (so
    nothing put at its name is followed), flushed to the disk, and moved over (A2.8), and logged
    with `why` (R14.1); False, logged, when it can't be."""
    body = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    folder = os.path.dirname(path)
    tmp, made = "", False
    try:
        os.makedirs(folder, exist_ok=True)
        for _ in range(16):
            tmp = os.path.join(folder, f".{os.path.basename(path)}.{secrets.token_hex(6)}.tmp")
            try:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                fd = os.open(tmp, flags, 0o666)
                made = True
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError(errno.EEXIST, "no free temporary name", tmp)
        with os.fdopen(fd, "wb") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        if made:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        log.warning("couldn't write %s: %s", path, e)
        return False
    log.info("wrote %s: %s", path, why)
    return True


def root_id(root: str) -> str | None:
    """The id in <root>/.musikata/root.json, if it has one."""
    data = _read_json(os.path.join(root, ".musikata", "root.json"))
    value = data.get("id") if data else None
    return value if isinstance(value, str) and value else None


def _new_id(root: str, data: Mapping[str, object] | None) -> str | None:
    """A new id written into root.json, keeping its other fields (A2.10); None if it can't be."""
    new = str(uuid.uuid4())
    fields = dict(data or {})
    fields.update(format=fields.get("format", FORMAT), id=new)
    written = _write_json(os.path.join(root, ".musikata", "root.json"), fields, "the root's id")
    return new if written else None


def find_index(root: str, base: str, clock: Clock) -> Found:
    """The folder under `base` (roots_dir) that holds `root`'s index, made or moved as A2.9 says,
    with its index.json recording the path and when it was opened."""
    root = os.path.realpath(root)
    meta_path = os.path.join(root, ".musikata", "root.json")
    data = _read_json(meta_path)
    key = root_id(root) or _new_id(root, data)
    writable = key is not None and os.access(os.path.join(root, ".musikata"), os.W_OK)
    if key is not None:
        folder = os.path.join(base, key)
        recorded = (_read_json(os.path.join(folder, "index.json")) or {}).get("path")
        recorded = recorded if isinstance(recorded, str) else None
        same = recorded is not None and root_id(recorded) == key
        what = decide(recorded, root, same)
        if what == "copy":  # it keeps its id: a library's id changes only by pairing (R20.11)
            log.info("%s is a copy of %s: it gets an index of its own", root, recorded)
            key = copy_key(key, root)
        elif what == "moved":
            log.info("%s was at %s: its index follows it", root, recorded)
    else:
        key = path_key(root)
    folder = os.path.join(base, key)
    os.makedirs(folder, exist_ok=True)
    kept = _read_json(os.path.join(folder, "index.json")) or {}  # its other fields (`log`) kept
    record = kept | {"format": FORMAT, "path": root, "opened": clock.now().isoformat()}
    _write_json(os.path.join(folder, "index.json"), record, "where the root was opened, and when")
    return Found(folder, key, writable)


def synced_log(folder: str) -> str | None:
    """The log identity the root had when this computer last synced it (A2.9, A8.12), kept in
    its index's index.json: a folder whose song record names another was never synced here (a
    copied folder, a second copy of the library), or was synced by another computer since. None
    when this computer never synced it."""
    value = (_read_json(os.path.join(folder, "index.json")) or {}).get("log")
    return value if isinstance(value, str) and value else None


def keep_synced_log(folder: str, identity: str) -> bool:
    """`identity` kept as the root's log identity in its index's index.json (`synced_log`), its
    other fields kept; False, logged, when it can't be written."""
    path = os.path.join(folder, "index.json")
    data = (_read_json(path) or {}) | {"log": identity}
    data.setdefault("format", FORMAT)
    return _write_json(path, data, "the log identity the root syncs under")


def held_elsewhere(root: str, library: str, base: str) -> str | None:
    """Another root on this computer holding `library` (A2.9): the path its index under that id
    last opened it at, while that path still holds a root with that id and isn't `root`; else
    None."""
    recorded = (_read_json(os.path.join(base, library, "index.json")) or {}).get("path")
    if not isinstance(recorded, str):
        return None
    if os.path.normcase(recorded) == os.path.normcase(os.path.realpath(root)):
        return None
    return recorded if root_id(recorded) == library else None


def adopt(
    root: str, library: str, base: str, empty: Callable[[], bool], clock: Clock | None = None
) -> bool:
    """The library id pairing gives an empty root (R20.11, A2.9, A2.10), or one whose library is
    made one with another (R20.22: `empty` then always true, its index made again by a scan, as any
    cache): `empty()` asked again right before, and nothing written unless it holds, no other root
    here holds that library
    (`held_elsewhere`: the root would be its second copy, whose index A2.9 keys by its path, and
    pairing a second copy comes in a later version) and root.json isn't a later version's; then
    root.json's id rewritten, its other fields kept, and the root recorded as opened under the new
    id (its index.json, when that id has no place here yet), so another root taking that id is
    refused from now on. The index and caches the app has open stay where they are, under the old
    key, left to the 180-day sweep: the root opened again under the new id gets a new index, which
    loses nothing an empty root held. False when it isn't empty,
    another root here holds that library, root.json is a later version's, or it can't be
    written."""
    meta = os.path.join(root, ".musikata", "root.json")
    data = _read_json(meta)
    if root_id(root) == library:
        return True
    if data is not None and _newer(data.get("format")):
        log.info("%s's root.json is a later version's: it keeps its library id", root)
        return False
    other = held_elsewhere(root, library, base)
    if other is not None:
        log.info("%s holds that library already: %s keeps its library id", other, root)
        return False
    if not empty():
        log.info("%s isn't empty: it keeps its library id", root)
        return False
    fields = dict(data or {})
    fields.update(format=fields.get("format", FORMAT), id=library)
    if not _write_json(meta, fields, "the library id pairing gave it"):
        return False
    place = os.path.join(base, library)
    if not os.path.exists(place):
        when = (clock or SystemClock()).now().isoformat()
        record = {"format": FORMAT, "path": os.path.realpath(root), "opened": when}
        _write_json(os.path.join(place, "index.json"), record, "the root, under its new id")
    return True


def _newer(found: object) -> bool:
    """Whether root.json's `format` is a later version's (A2.10): rewritten by this one, what it
    doesn't know of the format could be wrong."""
    return isinstance(found, int) and not isinstance(found, bool) and found > FORMAT


def recorded(root: str, base: str) -> Found | None:
    """The index under `base` that last opened `root`, found by the path its index.json records,
    the most recently opened when several do, without reading or writing anything in the root: for
    a root that isn't there (R2.10), whose library is shown as it was. None when no index has
    opened it."""
    root = os.path.normcase(os.path.realpath(root))
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    found: list[tuple[str, str]] = []
    for name in names:
        data = _read_json(os.path.join(base, name, "index.json")) or {}
        path, when = data.get("path"), data.get("opened")
        if isinstance(path, str) and os.path.normcase(path) == root:
            found.append((when if isinstance(when, str) else "", name))
    if not found:
        return None
    name = max(found)[1]
    return Found(os.path.join(base, name), name, False)


def remove_stale(
    base: str, clock: Clock, keep: str | None = None, caches: str | None = None
) -> list[str]:
    """Removes each index folder under `base` not opened for 180 days (A2.9), but `keep`, and its
    caches under `caches` (caches_dir), which are kept under the same key; says which in the log,
    by the path each was last opened at and its key, and returns their keys."""
    opened: dict[str, datetime] = {}
    paths: dict[str, str] = {}
    try:
        names = os.listdir(base)
    except OSError:
        return []
    for name in names:
        data = _read_json(os.path.join(base, name, "index.json")) or {}
        when, path = data.get("opened"), data.get("path")
        if isinstance(when, str):
            try:
                opened[name] = datetime.fromisoformat(when)
            except ValueError:
                continue
            paths[name] = path if isinstance(path, str) else "a root"
    gone = [name for name in stale(opened, clock.now()) if name != keep]
    for name in gone:
        shutil.rmtree(os.path.join(base, name), ignore_errors=True)
        if caches is not None:
            shutil.rmtree(os.path.join(caches, name), ignore_errors=True)
        log.info(
            "removed the index and caches of %s (%s), not opened for 180 days", paths[name], name
        )
    return gone
