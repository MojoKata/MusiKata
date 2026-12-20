"""Another copy's dismissals taken here (R20.24, A8.11): which of this copy's Needs attention
entries a `dismiss` or a `restore` of the log is about, and what ignored.json keeps of it.

    named = read_key("wrong-encoding:<hash>:<tags>:<cover>")      # what a key names, or None
    made = take(pending, entries, dismissed, key_at, changed)     # for rootfiles.save_ignored

A key says the entry's kind and its song by its sound and tags, a file by its size and bytes, an
album's folder or a name by itself (`journal.dismissal_key`), so it is matched to the entries found
here, each keyed as this copy would have (`key_at`, `journal.key_of`); only those its kind and hash
fit are, as that reads a file. One that fits none waits: its song may still be on its way, or not
be read yet. It is tried again when the entries are found again.

Each is taken once (`Made.taken`, which the record's `values` keep): an album's key names its
folder alone, so a dismissal taken twice would dismiss again what a later change of its songs had
brought back. A restoral of what isn't dismissed here is taken with nothing to do."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from musikata_core import attention
from musikata_core.attention import Entry
from musikata_core.rootfiles import HASH, Dismissal
from musikata_core.sync.merge import nfc


@dataclass(frozen=True)
class Named:
    """What a key names: its kind, and a song's audio hash, a file's size, or what it is about."""

    kind: str
    hash: str | None = None
    size: int | None = None
    about: str = ""


@dataclass(frozen=True)
class Made:
    """The dismissals and restorals to keep, and the keys taken, each with its value."""

    kept: tuple[Dismissal, ...] = ()
    taken: Mapping[str, bool] = field(default_factory=dict)


def read_key(key: str) -> Named | None:
    """A key read; None for one of no kind this version knows (a later one's: it waits)."""
    kind, _, rest = key.partition(":")
    if kind not in attention.KINDS or not rest:
        return None
    if kind in attention.BY_SONG:
        parts = rest.split(":")
        if len(parts) == 3 and HASH.fullmatch(parts[0]):
            return Named(kind, hash=parts[0])
        if len(parts) == 2 and parts[0].isascii() and parts[0].isdigit():
            return Named(kind, size=int(parts[0]))
    return Named(kind, about=rest)


def _fits(n: Named, e: Entry) -> bool:
    if n.kind != e.kind:
        return False
    if n.hash is not None:
        return e.hash == n.hash
    if n.size is not None:
        return e.hash is None
    if n.kind in attention.NAMES:  # its spelling most used may not be the other copy's
        return attention.name_key(e.about) == attention.name_key(n.about)
    return nfc(e.about) == n.about


def take(
    pending: Mapping[str, bool],
    entries: Iterable[Entry],
    dismissed: Iterable[Entry],
    key_at: Callable[[Entry], str],
    changed: str,
) -> Made:
    """What `pending` (each key dismissed, True, or restored) makes of the entries found here and
    those `dismissed` here already, at `changed` (a UTC time as A2.10 writes it)."""
    by: dict[str, tuple[list[Entry], list[Entry]]] = {}
    for at, found in enumerate((entries, dismissed)):
        for e in found:
            by.setdefault(e.kind, ([], []))[at].append(e)
    kept: list[Dismissal] = []
    taken: dict[str, bool] = {}
    for key, on in pending.items():
        n = read_key(key)
        if n is None:
            continue
        here, gone = by.get(n.kind, ([], []))

        def match(of: list[Entry], n: Named = n, key: str = key) -> list[Entry]:
            found = [e for e in of if _fits(n, e)]
            named = n.hash is None and n.size is None
            return found if named else [e for e in found if key_at(e) == key]

        if on:
            new = match(here)
            kept += [attention.dismissal_of(e, changed) for e in new]
            if not new and not match(gone):
                continue  # not here, or not read yet
        else:
            kept += [attention.restoral_of(e, changed) for e in match(gone)]
        taken[key] = on
    return Made(tuple(kept), taken)
