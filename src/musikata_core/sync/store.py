"""Sync's files (A8.1's `store` edge): this computer's key file in the shared settings folder (A8.4,
R20.2), the certificate's short-lived file TLS loads it from, and the plumbing of sync's JSON files
in a root's `.musikata/sync/` (A2.8, A2.10). What the bytes mean is `keys`' and each mechanism's;
this module only reads and writes them, in whatever state a disk, a person or another program left
them.

    found = load_key(settings.shared_dir(env))  # made when missing, made private, or an error
    found.key, found.made, found.mended
    load_identity(context, folder, found.key)    # the certificate into TLS, its file gone at once
    read_json(path, FORMAT)                      # Read(data, state, detail)
    write_json(path, data, FORMAT)               # written whole, its unknown fields as given

**The key file**, `sync-key.pem` (PKCS#8 PEM, `keys.private_pem`), readable by its user only:

- missing (the first start, or lost while the settings stayed): a new key is made and written, and
  the computer keeps its id (R20.2);
- what it holds isn't a key (empty, cut short, another kind of key: `keys.key_from_pem` says): the
  key is lost, so it is set aside as `sync-key.pem.broken` (one kept, the latest) and a new one
  made, never written over;
- readable or writable by other users (POSIX): made private again (`chmod 600`) and used;
- a folder in its place, anything else that isn't a file (a FIFO, a device: never opened to wait
  on), a file that can't be read, or one that can't be made private: sync can't run, and
  KeyStoreError says why; nothing there is removed or written over.

A key is written whole: to a new file beside it, created readable by its user only, flushed to the
disk, then linked in under its name, which fails when another MusiKata's key got there first; that
one is then read, so two starting at once end with one key (a filesystem without links gets the
file made in place, exclusively). Temporary files a crash left beside it are swept at each start.
Windows keeps a profile's files to their user by its own rights, so the POSIX permissions are
looked at on POSIX alone.

**The certificate's file.** Python's `ssl` loads a certificate and key only from a file, so
`load_identity` writes both (the certificate, then the key it holds in memory, never the file read
again) to a new temporary file beside the key, readable by its user only, loads it and deletes it
at once (A8.4). Nothing is read back or trusted from it.

**Sync's JSON files** (`.musikata/sync/<name>.json`, A8.9 to A8.18) are read in their shapes:
missing, unreadable, empty, cut short or not JSON, nested past wire's MAX_DEPTH, not UTF-8,
not an object (each broken: never written over), a BOM before it (Notepad's), its `format` missing
or not a number (read as this version's), newer (read, never written: A2.10); and written whole as
A2.8 writes the root's own files (through a temporary file of a name no one else has, made
exclusively), with `format` set and every field given kept, the ones this version doesn't know
included (the caller keeps them from what it read).

**The cluster's file**, `.musikata/sync/cluster.json` (A8.9), is read whole through
`cluster.from_file` and written whole through `cluster.to_file` (`load_cluster`, `save_cluster`):
its records, the notice, the marks of delivery and the records kept aside. One that is newer or
can't be read is never written; one broken (cut short, not JSON) holds no records this copy can
use, and is set aside as `cluster.json.broken` (the latest kept) before a pairing writes it anew.

**The listings**, `.musikata/sync/listings.json` (A8.11), read through `listings.from_file`
(`load_listings`: a listing not of its shape set apart and logged, and written back as it was;
unknown fields kept) and written whole through `listings.to_file` (`save_listings`), never over a
newer format's or one that couldn't be read, since the values in it are kept nowhere else; one
broken (cut short, not JSON, its listings not a list) is set aside as `listings.json.broken` (the
latest kept) and a fresh one written. A sync file holding NaN, Infinity or a lone surrogate, which
no JSON writes back, is broken.

**The song record**, `.musikata/sync/record.json` (A8.12), read through `record.from_file`
(`load_record`: a row not of its shape dropped and logged, unknown fields kept) and written whole
through `record.Record.to_file` (`save_record`) as compact JSON, a library of 50,000 songs being
megabytes. A newer format's is read, never written; one that can't be read isn't written over; one
broken, or not a record, is set aside as `record.json.broken` (the latest kept) before a fresh one
is written: what it held is worked out again by the comparison (R20.14).

**The changes set aside**, `.musikata/sync/aside.json` (A8.17), read through `aside.from_file`
(`load_aside`: a change not of its shape kept as it was and logged, unknown fields kept) and
written whole through `aside.to_file` (`save_aside`), never over a newer format's or one that
couldn't be read; one broken (cut short, not JSON, its changes not a list) is set aside as
`aside.json.broken` (the latest kept) and a fresh one written: its songs are tried again as their
steps come round. The batch being applied, `batch.json` (A8.13), is `apply.Folder`'s, written and
read through `write_json` and `read_json`.

**Which folder syncs each cluster here** (A8.9): `sync-folders.json` in the shared settings folder,
beside the key, names for each cluster the index (A2.9) of the one folder this computer pairs in it
(`load_folders`, `save_folders`), so a library folder copied to a second place on this computer,
whose `cluster.json` names this computer and its key as the first's does, isn't paired there.

**The log** (A8.10), `.musikata/sync/log/<log identity>/<n>.json`: each entry written once, whole,
as its bytes came (`LogFiles.keep`, the `log.Keeper` the exchange is given), never over another
entry of that number, its folder flushed after the rename; beside them `marks.json` (`log.Marks`:
the base, when entries were stored, those marked ahead), saved before the files of dropped entries
are removed (`LogFiles.drop`), and an entry past a message as it comes,
`<n>.<fingerprint>.waiting`, resumed from the bytes it holds. Marks missing or older than the files
take the base from the lowest entry (`log.restore`), and an own log held to less than this copy
made is said (`LogFound.cut`): it makes nothing until the others send the rest.
`load_log` reads them in their shapes: an entry file empty, cut short by a sync tool, not JSON or
not canonical, or whose name isn't its `n` (or its folder its log) is passed by, and it and those
after it come again from the other copies; a sync tool's conflicted copy (`12 (Desktop's
conflicted copy).json`, `12.sync-conflict-….json`, `12-Desktop.json`) is no entry, and one holding
another entry at a number held is a fork found here; a folder that isn't a log's, and files that
aren't the log's (`.DS_Store`, `desktop.ini`, a temporary file), are passed by. A waiting file of an
entry held or dropped (a crash between storing it and removing the file) is removed, and one past
what an entry may be (`wire.MAX_ENTRY`) is never listed.

**A new key** (A8.4, A8.9): before this computer pairs a library whose records remove or replace its
key, `renew_key` sets the key file aside as `sync-key-<fingerprint>.removed.pem` (never deleted:
the computer's other libraries still know it by it) and makes a new one."""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import re
import secrets
import ssl
import stat
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from musikata_core.sync import aside, cluster, keys, listings, record, wire
from musikata_core.sync import log as logs

log = logging.getLogger(__name__)

KEY_FILE = "sync-key.pem"
BROKEN_SUFFIX = ".broken"
REMOVED_KEY = "sync-key-{}.removed.pem"  # a key this computer's records put out, set aside
SYNC_DIR = "sync"  # in a root's .musikata (A2.8)
CLUSTER_FILE = "cluster.json"
LISTINGS_FILE = "listings.json"
RECORD_FILE = "record.json"
ASIDE_FILE = "aside.json"
FOLDERS_FILE = "sync-folders.json"  # in the shared settings folder: the folder of each cluster
FOLDERS_FORMAT = 1

# a Read's state
OK = "ok"
MISSING = "missing"
BROKEN = "broken"  # empty, cut short, not JSON, not an object
UNREADABLE = "unreadable"
NEWER = "newer"  # a newer MusiKata's format: read, never written


class KeyStoreError(Exception):
    """The key file can't be used and isn't this module's to replace: a folder in its place, a file
    that can't be read, or one that can't be made private. The text says why, for the Sync page."""


@dataclass(frozen=True)
class KeyFound:
    """The key, whether it was made now (none, or a broken one set aside), and what was mended."""

    key: keys.Key
    made: bool = False
    mended: str = ""  # "made private again", "set aside as …", or ""


def key_path(folder: str) -> str:
    """Where this computer's key is kept: `sync-key.pem` in the shared settings folder."""
    return os.path.join(folder, KEY_FILE)


def load_key(
    folder: str,
    *,
    new_key: Callable[[], keys.Key] = keys.new_key,
    posix: bool = os.name == "posix",
) -> KeyFound:
    """This computer's key from the shared settings folder, made when missing or broken and made
    private again when others could read it, as the module's doc says. KeyStoreError when it can't
    be used and mustn't be replaced. What a crash left beside it (a certificate's file, a key not
    yet moved in) is swept first."""
    path = key_path(folder)
    sweep(folder)
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return _make(folder, path, new_key, "")
    except OSError as e:
        raise KeyStoreError(f"{path} can't be read: {_why(e)}") from e
    if stat.S_ISDIR(st.st_mode):
        raise KeyStoreError(f"a folder is where the key belongs: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise KeyStoreError(f"something that isn't a file is where the key belongs: {path}")
    data = _read_key_file(path)
    try:
        key = keys.key_from_pem(data)
    except keys.KeyFileError as e:
        aside = path + BROKEN_SUFFIX
        try:
            os.replace(path, aside)
        except OSError as e2:
            why = f"{path} isn't a key ({e}) and can't be set aside: {_why(e2)}"
            raise KeyStoreError(why) from e2
        log.warning("%s wasn't a key (%s): set aside as %s", path, e, aside)
        return _make(folder, path, new_key, f"set aside as {os.path.basename(aside)}")
    if posix and stat.S_IMODE(st.st_mode) & 0o077:
        try:
            os.chmod(path, 0o600)
        except OSError as e:
            raise KeyStoreError(
                f"{path} can be read by others and can't be made private: {_why(e)}"
            ) from e
        log.warning("%s could be read by other users: made private again", path)
        return KeyFound(key, mended="made private again")
    return KeyFound(key)


def _read_key_file(path: str) -> bytes:
    """The key file's bytes; it is opened without waiting (a FIFO put there in between never
    blocks) and must still be a regular file once open."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError as e:
        raise KeyStoreError(f"{path} can't be read: {_why(e)}") from e
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise KeyStoreError(f"something that isn't a file is where the key belongs: {path}")
        try:
            return f.read()
        except OSError as e:
            raise KeyStoreError(f"{path} can't be read: {_why(e)}") from e


def _make(folder: str, path: str, new_key: Callable[[], keys.Key], mended: str) -> KeyFound:
    """A new key written in, unless another MusiKata wrote one first: then that one is read, so
    both use one key."""
    key = new_key()
    if _create_key(folder, path, key):
        log.info("made this computer's sync key: %s", path)
        return KeyFound(key, made=True, mended=mended)
    try:
        theirs = keys.key_from_pem(_read_key_file(path))
    except keys.KeyFileError as e:
        raise KeyStoreError(f"{path} is being written by another MusiKata: {e}") from e
    log.info("another MusiKata made this computer's sync key first: %s", path)
    return KeyFound(theirs, mended=mended)


def _why(e: OSError) -> str:
    return e.strerror or str(e)


KEY_TMP = ".sync-key-"
CERT_TMP = ".sync-cert-"
SWEEP_AFTER = 60.0  # seconds: a temporary file older than this was left by a crash


def sweep(folder: str, now: float | None = None) -> list[str]:
    """The temporary files a crash left in the key's folder (a certificate's, a key not yet moved
    in), older than a minute, removed; their names."""
    now = time.time() if now is None else now
    gone: list[str] = []
    try:
        names = os.listdir(folder)
    except OSError:
        return gone
    for name in names:
        if not (name.startswith(CERT_TMP) or name.startswith(KEY_TMP)):
            continue
        p = os.path.join(folder, name)
        with contextlib.suppress(OSError):
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode) and now - st.st_mtime > SWEEP_AFTER:
                os.unlink(p)
                gone.append(name)
    return gone


def _create_key(folder: str, path: str, key: keys.Key) -> bool:
    """The key written whole to a new file beside it, its user's only, flushed, then linked in
    under its name, which fails if a key is there already (another MusiKata's, made meanwhile):
    False then. A filesystem without links gets the file made in place, exclusively."""
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=KEY_TMP, suffix=".tmp", dir=folder)
    except OSError as e:
        raise KeyStoreError(f"{path} can't be written: {_why(e)}") from e
    data = keys.private_pem(key)
    try:  # mkstemp makes the file readable and writable by its user alone
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
            return True
        except FileExistsError:
            return False
        except OSError:  # no links here (FAT, some shares): made in place, one maker only
            return _create_in_place(path, data)
    except OSError as e:
        raise KeyStoreError(f"{path} can't be written: {_why(e)}") from e
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


def _create_in_place(path: str, data: bytes) -> bool:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return True


def load_identity(context: ssl.SSLContext, folder: str, key: keys.Key) -> None:
    """The key's certificate and the key into a TLS context, through a temporary file beside the
    key, readable by its user only, deleted at once (A8.4). OSError or ssl.SSLError when it
    can't be."""
    fd, tmp = tempfile.mkstemp(prefix=CERT_TMP, suffix=".pem", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(keys.certificate_pem(key) + keys.private_pem(key))
        context.load_cert_chain(tmp)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


# ---------- sync's JSON files in .musikata/sync/


def sync_dir(root: str) -> str:
    """Where a root keeps sync's files: `<root>/.musikata/sync`."""
    return os.path.join(root, ".musikata", SYNC_DIR)


@dataclass(frozen=True)
class Read:
    """A sync file as read: its object (None when missing, unreadable or broken), its state, and
    what was wrong, for the log."""

    data: dict[str, object] | None
    state: str
    detail: str = ""
    problems: tuple[str, ...] = field(default=())

    @property
    def writable(self) -> bool:
        """Whether writing it back loses nothing a newer MusiKata or a person left: never a newer
        format's, nor one that couldn't be read whole (a sync tool's half-written copy)."""
        return self.state in (OK, MISSING)


def parse_json(text: str, current: int) -> Read:
    """A sync file's content in whatever shape it was left: a BOM before it read past; not JSON,
    nested past wire's MAX_DEPTH (checked before parsing, so the same on any system, whatever
    depth its parser reaches), or not an object, BROKEN; `format` missing or not a whole number,
    read as `current`; above it, NEWER. NaN, Infinity or a lone surrogate (`\\ud800`), which no
    JSON writes back, are BROKEN too."""
    text = text.removeprefix("\ufeff")
    if wire.depth(text) > wire.MAX_DEPTH:
        return Read(None, BROKEN, f"it is nested past {wire.MAX_DEPTH}")
    try:
        data = json.loads(text, parse_constant=_no_constant)
        json.dumps(data, ensure_ascii=False).encode("utf-8")  # a lone surrogate: not writable
    except (ValueError, UnicodeEncodeError) as e:
        return Read(None, BROKEN, f"it isn't JSON ({e})")
    if not isinstance(data, dict):
        return Read(None, BROKEN, "it isn't a JSON object")
    fmt = data.get("format")
    if isinstance(fmt, int) and not isinstance(fmt, bool):
        if fmt > current:
            why = f"it is format {fmt}, from a newer MusiKata: it is read, not written"
            return Read(data, NEWER, why)
        return Read(data, OK)
    problems = () if fmt is None else (f"format isn't a number: {fmt!r}; read as {current}",)
    return Read(data, OK, problems=problems)


def _no_constant(name: str) -> object:
    """NaN and Infinity, which JSON hasn't: what holds them isn't JSON."""
    raise ValueError(f"{name} isn't a JSON value")


def read_json(path: str, current: int) -> Read:
    """The sync file at `path`, as parse_json reads it; MISSING when there is none, UNREADABLE when
    it can't be read, BROKEN when it isn't UTF-8 (A2.10: never written over, so nothing in it is
    lost to a rewrite). What was wrong is logged."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return Read(None, MISSING)
    except OSError as e:
        found = Read(None, UNREADABLE, f"it couldn't be read ({_why(e)})")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            found = Read(None, BROKEN, f"it isn't UTF-8 ({e.reason} at byte {e.start})")
        else:
            found = parse_json(text, current)
    for problem in (found.detail, *found.problems):
        if problem:
            log.warning("%s: %s", path, problem)
    return found


def write_json(path: str, data: Mapping[str, object], current: int) -> bool:
    """`data` written whole to `path` at format `current` (a new temporary file beside it, of a
    name no one else has, flushed, moved over: A2.8), its folder made; False, logged, when it
    can't be. The temporary file is made exclusively, so nothing put at its name is followed."""
    body = json.dumps({**data, "format": current}, indent=2, ensure_ascii=False) + "\n"
    return write_bytes(path, body.encode("utf-8"))


def folder_gone(root: str) -> bool:
    """Whether the music folder `root` isn't there: it has no `.musikata/root.json`."""
    return not os.path.isfile(os.path.join(root, ".musikata", "root.json"))


def root_gone(path: str) -> bool:
    """Whether `path`, a file of a music folder's `.musikata`, has no such folder to be in: its
    `root.json` isn't there (the drive away, an empty mount point in its place, R2.10), so nothing
    is made there. False for a file kept elsewhere (the key's, the shared settings')."""
    root, home, _ = path.replace(os.sep, "/").rpartition("/.musikata/")
    return bool(home) and folder_gone(root)


def write_bytes(path: str, body: bytes) -> bool:
    """`body` written whole to `path` as `write_json` writes; False, logged, when it can't be, or
    when the music folder it is of isn't there (`root_gone`)."""
    folder = os.path.dirname(path)
    tmp, made = "", False
    if root_gone(path):
        log.warning("couldn't write %s: its music folder isn't there", path)
        return False
    try:
        os.makedirs(folder, exist_ok=True)
        for _ in range(16):
            tmp = os.path.join(folder, f".{os.path.basename(path)}.{secrets.token_hex(6)}.tmp")
            try:  # as the root's other files: its permissions the system's default (umask)
                fd = os.open(
                    tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666
                )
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
        log.warning("couldn't write %s: %s", path, _why(e))
        return False
    _sync_folder(folder)
    return True


def _sync_folder(folder: str) -> None:
    """A rename into `folder` flushed to the disk: on POSIX it lasts a power cut only once the
    folder is. Windows opens no folder this way, and a filesystem that can't flush one is left as
    it is."""
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def read_bytes(path: str) -> bytes | None:
    """A file's bytes as they are, to put back (`put_back`); None when there is none or it can't
    be read."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def put_back(path: str, body: bytes | None) -> bool:
    """A file put back as `read_bytes` found it: its bytes written whole, or, None, the file
    removed. False, logged, when it can't be."""
    if body is not None:
        return write_bytes(path, body)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("couldn't remove %s: %s", path, _why(e))
        return False
    return True


# ---------- a new key, before pairing again (A8.4, A8.9)


def renew_key(
    folder: str, old: keys.Key, *, new_key: Callable[[], keys.Key] = keys.new_key
) -> KeyFound:
    """A new key in place of `old`, which this computer's records put out (removed or replaced),
    made before it pairs again: the old key file set aside as `sync-key-<16 hex>.removed.pem`
    (never deleted: the computer's other libraries still know it by it), then a new key made as
    `load_key` makes one. When the key file no longer holds `old` (another MusiKata renewed it
    first), it is left as it is and its key used (`load_key`). KeyStoreError when the old one
    can't be set aside or the new one made; the old key file is then where it was."""
    path = key_path(folder)
    try:
        held = keys.key_from_pem(_read_key_file(path))
    except KeyStoreError, keys.KeyFileError:
        held = None  # lost or broken meanwhile: load_key makes or mends it
    if held is None or held.public != old.public:
        log.info("this computer's key was renewed already: %s is used as it is", path)
        return load_key(folder, new_key=new_key)
    aside = os.path.join(folder, REMOVED_KEY.format(keys.fingerprint(old.public)[:16]))
    try:
        os.replace(path, aside)
    except FileNotFoundError:
        pass  # lost meanwhile: a new one is made all the same
    except OSError as e:
        raise KeyStoreError(f"{path} can't be set aside for a new key: {_why(e)}") from e
    log.info("this computer's key was put out of a cluster: set aside as %s", aside)
    try:
        return _make(folder, path, new_key, f"set aside as {os.path.basename(aside)}")
    except KeyStoreError:
        with contextlib.suppress(OSError):  # the old one put back, unless another took its place
            if not os.path.exists(path):
                os.replace(aside, path)
        raise


# ---------- cluster.json (A8.9)


def cluster_path(root: str) -> str:
    """Where a root keeps its cluster: `<root>/.musikata/sync/cluster.json`."""
    return os.path.join(sync_dir(root), CLUSTER_FILE)


@dataclass(frozen=True)
class ClusterFile:
    """cluster.json as read: its content (`cluster.Kept`, no records when there is no file or none
    it can use), the file's state (a Read's: OK, MISSING, BROKEN, UNREADABLE, NEWER), and what was
    wrong, for the log and the Sync page."""

    kept: cluster.Kept
    state: str
    detail: str = ""

    @property
    def writable(self) -> bool:
        """Whether this copy may write the file: never over a newer format's or one it couldn't
        read; a broken one is set aside first."""
        return self.state in (OK, MISSING, BROKEN)


def load_cluster(root: str) -> ClusterFile:
    """The root's cluster.json, read in its shapes (`read_json`) and its content checked
    (`cluster.from_file`: records that don't check dropped, unknown fields kept); what was wrong
    is logged."""
    path = cluster_path(root)
    found = read_json(path, cluster.FORMAT)
    kept = cluster.from_file(found.data)
    for problem in kept.problems:
        log.warning("%s: %s", path, problem)
    if found.state == OK and kept.records is None:  # nothing in it usable: set aside, not lost
        return ClusterFile(kept, BROKEN, "it holds no records that can be used")
    return ClusterFile(kept, found.state, found.detail)


def set_aside_cluster(root: str) -> str:
    """A cluster.json that isn't this copy's own (another computer's, or a copy of the folder
    paired elsewhere) set aside before this copy writes its own: moved to the first free
    `cluster.json.other`, `cluster.json.other-2`, …; "" once done (or with none there), else why
    not."""
    path = cluster_path(root)
    for n in range(1, 100):
        aside = path + (".other" if n == 1 else f".other-{n}")
        if os.path.lexists(aside):
            continue
        try:
            os.replace(path, aside)
        except FileNotFoundError:
            return ""
        except OSError as e:
            return f"cluster.json isn't this computer's and can't be set aside: {_why(e)}"
        log.warning("%s isn't this computer's own: set aside as %s", path, os.path.basename(aside))
        return ""
    return "cluster.json isn't this computer's and there's no room to set it aside"


def save_cluster(root: str, kept: cluster.Kept, state: str) -> str:
    """cluster.json written whole (`cluster.to_file`) over the file last read in `state`: "" once
    written, else why not (a newer format's or an unreadable file: never written over; a write
    that failed). A broken one is set aside as `cluster.json.broken` first."""
    path = cluster_path(root)
    if state == NEWER:
        return "cluster.json is from a newer MusiKata: it is read, not written"
    if state == UNREADABLE:
        return "cluster.json can't be read, so it isn't written over"
    if state == BROKEN:
        try:
            os.replace(path, path + BROKEN_SUFFIX)
        except FileNotFoundError:
            pass
        except OSError as e:
            return f"cluster.json is broken and can't be set aside: {_why(e)}"
        log.warning("%s was broken: set aside as %s", path, CLUSTER_FILE + BROKEN_SUFFIX)
    if not write_json(path, cluster.to_file(kept), cluster.FORMAT):
        return f"{path} couldn't be written"
    return ""


# ---------- the listings (A8.11)


def listings_path(root: str) -> str:
    """Where a root keeps its listings: `<root>/.musikata/sync/listings.json`."""
    return os.path.join(sync_dir(root), LISTINGS_FILE)


@dataclass(frozen=True)
class ListingsFile:
    """listings.json as read: its content (`listings.Kept`), the file's state (a Read's) and what
    was wrong."""

    kept: listings.Kept
    state: str
    detail: str = ""

    @property
    def writable(self) -> bool:
        """Never over a newer format's or one that couldn't be read: its listings would be lost,
        and they are kept nowhere else; a broken one is set aside first."""
        return self.state in (OK, MISSING, BROKEN)


def load_listings(root: str) -> ListingsFile:
    """The root's listings.json, read in its shapes (`read_json`) and its listings checked
    (`listings.from_file`: one that isn't a listing dropped, unknown fields kept); what was wrong
    is logged."""
    path = listings_path(root)
    found = read_json(path, listings.FORMAT)
    kept = listings.from_file(found.data)
    for problem in kept.problems:
        log.warning("%s: %s", path, problem)
    if found.state == OK and not kept.whole:  # its listings not a list: set aside, not lost
        return ListingsFile(kept, BROKEN, "its listings aren't a list")
    return ListingsFile(kept, found.state, found.detail)


def save_listings(root: str, found: ListingsFile, items: list[listings.Listing]) -> str:
    """listings.json written whole over the file last read as `found` (its unknown fields and
    the listings this version couldn't read kept): "" once written, else why not (a newer
    format's, or one that couldn't be read: never written over; a write that failed). A broken
    one is set aside as `listings.json.broken` first."""
    if not found.writable:
        return f"listings.json is {found.state}: it isn't written over"
    path = listings_path(root)
    if found.state == BROKEN:
        why = _set_aside(path, LISTINGS_FILE)
        if why:
            return why
    data = listings.to_file(items, found.kept.extra, found.kept.unread)
    if not write_json(path, data, listings.FORMAT):
        return f"{path} couldn't be written"
    return ""


def _set_aside(path: str, name: str) -> str:
    """A broken sync file moved to `<name>.broken` (the latest kept) before a fresh one is
    written: "" once done or with none there, else why not."""
    try:
        os.replace(path, path + BROKEN_SUFFIX)
    except FileNotFoundError:
        return ""
    except OSError as e:
        return f"{name} is broken and can't be set aside: {_why(e)}"
    log.warning("%s was broken: set aside as %s", path, name + BROKEN_SUFFIX)
    return ""


# ---------- the changes set aside (A8.17)


def aside_path(root: str) -> str:
    """Where a root keeps its changes set aside: `<root>/.musikata/sync/aside.json`."""
    return os.path.join(sync_dir(root), ASIDE_FILE)


@dataclass(frozen=True)
class AsideFile:
    """aside.json as read: its content (`aside.Aside`), the file's state (a Read's) and what was
    wrong."""

    kept: aside.Aside
    state: str
    detail: str = ""

    @property
    def writable(self) -> bool:
        """Never over a newer format's or one that couldn't be read; a broken one is set aside
        first."""
        return self.state in (OK, MISSING, BROKEN)


def load_aside(root: str) -> AsideFile:
    """The root's aside.json, read in its shapes (`read_json`) and its changes checked
    (`aside.from_file`: one that isn't a change kept as it was, unknown fields kept); what was
    wrong is logged."""
    path = aside_path(root)
    found = read_json(path, aside.FORMAT)
    kept = aside.from_file(found.data)
    for problem in kept.problems:
        log.warning("%s: %s", path, problem)
    if found.state == OK and not kept.whole:  # its changes not a list: set aside, not lost
        return AsideFile(kept, BROKEN, "its changes aren't a list")
    return AsideFile(kept, found.state, found.detail)


def save_aside(root: str, found: AsideFile, kept: aside.Aside) -> str:
    """aside.json written whole over the file last read as `found`: "" once written, else why
    not (a newer format's, or one that couldn't be read: never written over; a write that
    failed). A broken one is set aside as `aside.json.broken` first."""
    if not found.writable:
        return f"aside.json is {found.state}: it isn't written over"
    path = aside_path(root)
    if found.state == BROKEN:
        why = _set_aside(path, ASIDE_FILE)
        if why:
            return why
    if not write_json(path, aside.to_file(kept), aside.FORMAT):
        return f"{path} couldn't be written"
    return ""


# ---------- the song record (A8.12)


def record_path(root: str) -> str:
    """Where a root keeps its song record: `<root>/.musikata/sync/record.json`."""
    return os.path.join(sync_dir(root), RECORD_FILE)


@dataclass(frozen=True)
class RecordFile:
    """record.json as read: its content (`record.Found`: the record, None when there is none it
    can use), the file's state (a Read's) and what was wrong."""

    found: record.Found
    state: str
    detail: str = ""

    @property
    def writable(self) -> bool:
        """Never over a newer format's or one that couldn't be read; a broken one is set aside
        first."""
        return self.state in (OK, MISSING, BROKEN)


def load_record(root: str) -> RecordFile:
    """The root's record.json, read in its shapes (`read_json`) and checked (`record.from_file`);
    one that holds no record is BROKEN. What was wrong is logged."""
    path = record_path(root)
    found = read_json(path, record.FORMAT)
    got = record.from_file(found.data)
    for problem in got.problems:
        log.warning("%s: %s", path, problem)
    if found.state in (OK, NEWER) and got.record is None:
        return RecordFile(got, BROKEN if found.state == OK else NEWER, "it holds no song record")
    return RecordFile(got, found.state, found.detail)


def save_record(root: str, kept: record.Record, state: str) -> str:
    """record.json written whole over the file last read in `state`: "" once written, else why not
    (a newer format's or an unreadable file: never written over; a write that failed). A broken
    one is set aside as `record.json.broken` first."""
    path = record_path(root)
    if state == NEWER:
        return "record.json is from a newer MusiKata: it is read, not written"
    if state == UNREADABLE:
        return "record.json can't be read, so it isn't written over"
    if state == BROKEN:
        why = _set_aside(path, RECORD_FILE)
        if why:
            return why
    data = kept.to_file()
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    if not write_bytes(path, body.encode("utf-8")):
        return f"{path} couldn't be written"
    return ""


# ---------- which folder syncs each cluster on this computer (A8.9)


def folders_path(folder: str) -> str:
    """`sync-folders.json` in the shared settings folder, beside the key."""
    return os.path.join(folder, FOLDERS_FILE)


def load_folders(folder: str) -> dict[str, str]:
    """For each cluster this computer pairs a folder in, that folder's index (A2.9's key), from
    `sync-folders.json`: none when it is missing, broken or unreadable (each said in the log), and
    entries that aren't a cluster id (64 hexadecimal digits) naming text passed by."""
    found = read_json(folders_path(folder), FOLDERS_FORMAT)
    marks = (found.data or {}).get("folders")
    if not isinstance(marks, dict):
        return {}
    return {
        k.lower(): v
        for k, v in marks.items()
        if isinstance(k, str) and len(k) == 64 and _is_hex(k) and isinstance(v, str) and v
    }


def save_folders(folder: str, marks: Mapping[str, str]) -> bool:
    """`sync-folders.json` written whole, keeping the fields this version doesn't know as the file
    has them; never over a newer format's or an unreadable one; a broken one (which named no
    folder) set aside as `sync-folders.json.broken` first. False when it isn't written."""
    path = folders_path(folder)
    found = read_json(path, FOLDERS_FORMAT)
    if found.state == BROKEN:
        try:
            os.replace(path, path + BROKEN_SUFFIX)
        except OSError as e:
            log.warning("%s is broken and can't be set aside: %s", path, _why(e))
            return False
    elif not found.writable:
        return False
    data = {k: v for k, v in (found.data or {}).items() if k != "folders"}
    return write_json(path, {**data, "folders": dict(sorted(marks.items()))}, FOLDERS_FORMAT)


def _is_hex(text: str) -> bool:
    return all(c in "0123456789abcdefABCDEF" for c in text)


# ---------- the log (A8.10)

LOG_DIR = "log"
MARKS_FILE = "marks.json"  # beside each log's entries: when stored, ahead, the base
MARKS_FORMAT = 1
_ENTRY_NAME = re.compile(r"([1-9][0-9]{0,15})\.json")
_WAITING_NAME = re.compile(r"([1-9][0-9]{0,15})\.([0-9a-f]{64})\.waiting")
_LOG_NAME = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def log_dir(root: str) -> str:
    """Where a root keeps its sync log: `<root>/.musikata/sync/log`."""
    return os.path.join(sync_dir(root), LOG_DIR)


class LogFiles:
    """A root's log on disk, as the exchange keeps it (`log.Keeper`)."""

    def __init__(self, root: str) -> None:
        self.folder = log_dir(root)

    def path(self, identity: str, n: int) -> str:
        return os.path.join(self.folder, identity, f"{n}.json")

    def keep(self, entry: logs.Entry) -> bool:
        """An entry written whole, once: a file there with its bytes is left as it is; one holding
        another entry of that log and number is never written over (False, logged: a fork, kept
        as found); one that isn't that entry (empty, cut short by a sync tool) is replaced."""
        path = self.path(entry.log, entry.n)
        there = read_bytes(path)
        if there == entry.data:
            return True
        if there is not None:
            other = _entry_of(there)
            if isinstance(other, logs.Entry) and (other.log, other.n) == (entry.log, entry.n):
                log.warning("%s holds another entry %d: never written over", path, entry.n)
                return False
        return write_bytes(path, entry.data)

    def size(self, identity: str, n: int) -> int | None:
        try:
            return os.stat(self.path(identity, n)).st_size
        except OSError:
            return None

    def read(self, identity: str, n: int, at: int = 0, size: int | None = None) -> bytes | None:
        try:
            with open(self.path(identity, n), "rb") as f:
                f.seek(at)
                return f.read(-1 if size is None else size)
        except OSError as e:
            log.warning("couldn't read %s: %s", self.path(identity, n), _why(e))
            return None

    def _waiting(self, identity: str, n: int, fp: str) -> str:
        return os.path.join(self.folder, identity, f"{n}.{fp}.waiting")

    def waiting(self) -> list[wire.Waiting]:
        out = []
        for identity in _listdir(self.folder):
            if not _LOG_NAME.fullmatch(identity):
                continue
            for name in _listdir(os.path.join(self.folder, identity)):
                if m := _WAITING_NAME.fullmatch(name):
                    with contextlib.suppress(OSError):
                        size = os.stat(os.path.join(self.folder, identity, name)).st_size
                        n = int(m.group(1))
                        if size <= wire.MAX_ENTRY and n <= wire.MAX_N:  # else no entry: passed by
                            out.append(wire.Waiting(identity, n, m.group(2), size))
        return sorted(out, key=lambda w: (w.log, w.n, w.fingerprint))

    def write_waiting(self, identity: str, n: int, fp: str, at: int, chunk: bytes) -> bool:
        path = self._waiting(identity, n, fp)
        if root_gone(path):
            log.warning("couldn't write %s: its music folder isn't there", path)
            return False
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
            with os.fdopen(fd, "r+b") as f:
                if os.fstat(f.fileno()).st_size < at:
                    log.warning("%s holds fewer than %d bytes: it starts again", path, at)
                    return False
                f.seek(at)
                f.write(chunk)
        except OSError as e:
            log.warning("couldn't write %s: %s", path, _why(e))
            return False
        return True

    def finish_waiting(self, identity: str, n: int, fp: str) -> bytes | None:
        return read_bytes(self._waiting(identity, n, fp))

    def drop_waiting(self, identity: str, n: int, fp: str) -> None:
        put_back(self._waiting(identity, n, fp), None)

    def drop(self, chain: logs.Chain) -> bool:
        """A log's files below what `chain` holds removed once its entries are dropped (A8.10):
        its marks saved first, so a crash between leaves files below the base the marks name,
        passed by when read; none removed when the marks can't be saved (False). Every entry and
        waiting file at or below the base goes, those a crash or a log taken again (`Log.add`)
        left there too."""
        if not self.save_marks(chain):
            return False
        where = os.path.join(self.folder, chain.identity)
        for name in _listdir(where):
            m = _ENTRY_NAME.fullmatch(name) or _WAITING_NAME.fullmatch(name)
            if m is not None and int(m.group(1)) <= chain.base:
                put_back(os.path.join(where, name), None)
        return True

    def save_marks(self, chain: logs.Chain) -> bool:
        """What is kept beside a log, written whole."""
        path = os.path.join(self.folder, chain.identity, MARKS_FILE)
        return write_json(path, logs.Marks.of(chain).to_json(), MARKS_FORMAT)


def _listdir(folder: str) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


@dataclass(frozen=True)
class LogFound:
    """A root's log as read: what it holds, what was passed by and why, the forks its files show
    (a sync tool's conflicted copy of an entry held), and `cut`, how far this copy made its own log
    when its files hold less of it (0 when they hold it all): it makes no entry until the others
    send the rest (`Log.own_cut`)."""

    log: logs.Log
    problems: tuple[str, ...] = ()
    forks: tuple[logs.Fork, ...] = ()
    cut: int = 0


def load_log(root: str, own: str, applied: Mapping[str, int], now_ms: int) -> LogFound:
    """The root's log, read in its shapes (the module's doc says which), `own` its folder's log
    identity and `applied` what it has applied of each log; what was wrong is logged."""
    folder = log_dir(root)
    entries: dict[str, list[logs.Entry]] = {}
    marks: dict[str, logs.Marks] = {}
    problems: list[str] = []
    copies: list[tuple[str, logs.Entry]] = []
    written: dict[tuple[str, int], int] = {}
    waits: list[tuple[str, int, str]] = []
    for identity in _listdir(folder):
        where = os.path.join(folder, identity)
        if not _LOG_NAME.fullmatch(identity) or not os.path.isdir(where):
            problems.append(f"{identity}: not a log's folder")
            continue
        held = entries.setdefault(identity, [])
        for name in _listdir(where):
            path = os.path.join(where, name)
            if name == MARKS_FILE:
                found = read_json(path, MARKS_FORMAT)
                if found.data is not None:
                    marks[identity], said = logs.Marks.from_json(found.data)
                    problems += [f"{identity}/{name}: {p}" for p in said]
                continue
            if w := _WAITING_NAME.fullmatch(name):
                waits.append((identity, int(w.group(1)), path))
                continue
            m = _ENTRY_NAME.fullmatch(name)
            if m is None and not name.endswith(".json") or name.startswith("."):
                continue  # not the log's: a temporary file, another program's
            entry, at = _read_entry(path)
            if isinstance(entry, str):
                problems.append(f"{identity}/{name}: {entry}")
            elif m is None:
                problems.append(f"{identity}/{name}: a sync tool's conflicted copy, passed by")
                if entry.log == identity:
                    copies.append((name, entry))
            elif (entry.log, entry.n) != (identity, int(m.group(1))):
                problems.append(f"{identity}/{name}: holds {entry.log} {entry.n}, not its name")
            else:
                held.append(entry)
                written[identity, entry.n] = at
    found_log, passed = logs.restore(own, entries, marks, applied, now_ms, written)
    problems += passed
    for identity, n, path in waits:  # held, or dropped: what a crash or another branch left
        if n <= found_log.highest(identity):
            put_back(path, None)
    cut = found_log.applied.get(own, 0) if found_log.own_cut() else 0
    if cut:
        has = found_log.highest(own)
        problems.append(
            f"{own}: its own log held to {has} of {cut} made here: it waits for the rest"
        )
    forks = []
    for name, entry in copies:
        mine = found_log.fingerprint_at(entry.log, entry.n)
        if mine is not None and mine != entry.fingerprint:
            forks.append(found_log.fork(entry.log, entry.n, entry.computer or ""))
            problems.append(f"{entry.log}/{name}: another entry {entry.n}: a fork")
    for problem in problems:
        log.warning("%s: %s", folder, problem)
    return LogFound(found_log, tuple(problems), tuple(forks), cut)


def _read_entry(path: str) -> tuple[logs.Entry | str, int]:
    """An entry's file as an entry, or why it isn't one; and when it was written (ms)."""
    try:
        with open(path, "rb") as f:
            at = os.fstat(f.fileno()).st_mtime_ns // 1_000_000
            data = f.read()
    except OSError:
        return "couldn't be read", 0
    return _entry_of(data), at


def _entry_of(data: bytes) -> logs.Entry | str:
    """Bytes as an entry, or why they aren't one."""
    if not data:
        return "empty"
    try:
        return logs.read(data)
    except logs.EntryError as e:
        return f"not an entry ({e})"
