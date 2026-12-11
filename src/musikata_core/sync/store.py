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
- a folder in its place, a file that can't be read, or one that can't be made private: sync can't
  run, and KeyStoreError says why; nothing there is removed or written over.

A key is written whole: to a new file beside it, created readable by its user only, flushed to the
disk, then moved over (`os.replace`). Windows keeps a profile's files to their user by its own
rights, so the POSIX permissions are looked at on POSIX alone.

**The certificate's file.** Python's `ssl` loads a certificate and key only from a file, so
`load_identity` writes both (the certificate, then the key it holds in memory, never the file read
again) to a new temporary file beside the key, readable by its user only, loads it and deletes it
at once (A8.4). Nothing is read back or trusted from it.

**Sync's JSON files** (`.musikata/sync/<name>.json`, A8.9 to A8.18) are read in their shapes:
missing, unreadable, empty, cut short or not JSON, not an object, a BOM before it (Notepad's), its
`format` missing or not a number (read as this version's), newer (read, never written: A2.10);
and written whole as A2.8 writes the root's own files, with `format` set and every field given kept,
the ones this version doesn't know included (the caller keeps them from what it read)."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import ssl
import stat
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from musikata_core.sync import keys

log = logging.getLogger(__name__)

KEY_FILE = "sync-key.pem"
BROKEN_SUFFIX = ".broken"
SYNC_DIR = "sync"  # in a root's .musikata (A2.8)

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
    be used and mustn't be replaced."""
    path = key_path(folder)
    try:
        st = os.stat(path)
    except FileNotFoundError:
        key = new_key()
        _write_key(folder, path, key)
        log.info("made this computer's sync key: %s", path)
        return KeyFound(key, made=True)
    except OSError as e:
        raise KeyStoreError(f"{path} can't be read: {_why(e)}") from e
    if stat.S_ISDIR(st.st_mode):
        raise KeyStoreError(f"a folder is where the key belongs: {path}")
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise KeyStoreError(f"{path} can't be read: {_why(e)}") from e
    try:
        key = keys.key_from_pem(data)
    except keys.KeyFileError as e:
        aside = path + BROKEN_SUFFIX
        try:
            os.replace(path, aside)
        except OSError as e2:
            why = f"{path} isn't a key ({e}) and can't be set aside: {_why(e2)}"
            raise KeyStoreError(why) from e2
        key = new_key()
        _write_key(folder, path, key)
        log.warning("%s wasn't a key (%s): set aside as %s, and a new key made", path, e, aside)
        return KeyFound(key, made=True, mended=f"set aside as {os.path.basename(aside)}")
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


def _why(e: OSError) -> str:
    return e.strerror or str(e)


def _write_key(folder: str, path: str, key: keys.Key) -> None:
    """The key written whole: a new file beside it, its user's only, flushed, moved over."""
    try:
        os.makedirs(folder, exist_ok=True)
        _write_private(path, keys.private_pem(key))
    except OSError as e:
        raise KeyStoreError(f"{path} can't be written: {_why(e)}") from e


def _write_private(path: str, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=os.path.dirname(path) or ".")
    try:  # mkstemp makes the file readable and writable by its user alone
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def load_identity(context: ssl.SSLContext, folder: str, key: keys.Key) -> None:
    """The key's certificate and the key into a TLS context, through a temporary file beside the
    key, readable by its user only, deleted at once (A8.4). OSError or ssl.SSLError when it
    can't be."""
    fd, tmp = tempfile.mkstemp(prefix=".sync-cert-", suffix=".pem", dir=folder)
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
    """A sync file's content in whatever shape it was left: a BOM before it read past; not JSON
    or not an object, BROKEN; `format` missing or not a whole number, read as `current`; above
    it, NEWER."""
    try:
        data = json.loads(text.removeprefix("﻿"))
    except ValueError as e:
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


def read_json(path: str, current: int) -> Read:
    """The sync file at `path`, as parse_json reads it; MISSING when there is none, UNREADABLE when
    it can't be read. What was wrong is logged."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return Read(None, MISSING)
    except OSError as e:
        found = Read(None, UNREADABLE, f"it couldn't be read ({_why(e)})")
    else:
        found = parse_json(raw.decode("utf-8", errors="replace"), current)
    for problem in (found.detail, *found.problems):
        if problem:
            log.warning("%s: %s", path, problem)
    return found


def write_json(path: str, data: Mapping[str, object], current: int) -> bool:
    """`data` written whole to `path` at format `current` (a temporary file beside it, flushed,
    moved over: A2.8), its folder made; False, logged, when it can't be."""
    body = json.dumps({**data, "format": current}, indent=2, ensure_ascii=False) + "\n"
    tmp = path + ".tmp"  # as the root's other files: its permissions the system's default
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        log.warning("couldn't write %s: %s", path, _why(e))
        return False
    return True
