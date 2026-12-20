"""The first pairing of different libraries, and a copy compared back in (A8.12, R20.22, R20.14):
what the copy that took the other's snapshot logs of the comparison (`record.plan`'s, of the two
copies' files), so that every copy lists the same.

    made = logged(plan, whole, back_in=False)       # the changes of `differs`, and of `file`
    for part in split(made.differs): log.make(…, logs.DIFFERS, …, part)

- **A song that differs** in its fields (a rating among them), in the frames MusiKata doesn't read
  or in its place is one `differs` change: the library's name of it, the other copy (`with`), and
  each field, its place and its `outside`, as two values, the library's and this copy's.
- **A playlist** that differs is its two lists (`lines`), and any other file its two whole hashes
  (`outside`, as a file changed in place is).
- **Two different songs at one path**: this copy's is a new file there (`file`), so that the rule of
  two files at one path keeps both, the later renamed with its computer's name, and lists them.
- **What only this copy holds** is sent as new files on a first pairing; compared back in it isn't,
  as the others may have trashed it meanwhile (R20.14)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from musikata_core.sync import record
from musikata_core.sync.merge import OUTSIDE, PLACE, canonical
from musikata_core.sync.record import Held, Plan, Row

PART = 700_000  # bytes of changes an entry holds at most: room for what else it carries (A8.10)


@dataclass(frozen=True)
class Made:
    """What a comparison logs: the `differs` changes, and the `file` changes of the files sent."""

    differs: tuple[dict[str, Any], ...] = ()
    files: tuple[dict[str, Any], ...] = ()


def both_songs(h: Held) -> bool:
    """Whether two different songs are at one path: kept both, and never held."""
    return h.how == "file" and h.mine is not None and h.mine.song and h.theirs.song


def needed(plan: Plan, back_in: bool) -> list[str]:
    """This copy's files whose whole hash the changes need."""
    rows = [h.mine for h in plan.held if h.mine is not None]
    rows += [] if back_in else list(plan.here)
    return sorted({r.path for r in rows if r.sha256 is None})


Lists = Mapping[str, Any]  # the library's playlists' lists, by path (`merge.LIST`'s values)


def differing(h: Held, other: str, lists: Lists) -> dict[str, Any] | None:
    """The `differs` change of one held song or file; None when they don't differ after all."""
    t, m = h.theirs, h.mine
    if m is None or both_songs(h):
        return None
    out: dict[str, Any] = {"path": t.path, "hash": t.ident, "with": other}
    if t.path in lists and m.lines is not None:
        pair = [[list(x) for x in lists[t.path]], [list(x) for x in m.lines]]
        return {**out, "lines": pair} if pair[0] != pair[1] else None
    fields = {
        name: [t.fields.get(name), m.fields.get(name)]
        for name in sorted({*t.fields, *m.fields})
        if canonical(t.fields.get(name)) != canonical(m.fields.get(name))
    }
    if fields:
        out["fields"] = fields
    if h.how == "place":
        out[PLACE] = [t.path, m.path]
    frames = t.song and None not in (t.nonsound, m.nonsound) and t.nonsound != m.nonsound
    if (frames or (not t.song and t.sha256 != m.sha256)) and None not in (t.sha256, m.sha256):
        out[OUTSIDE] = [[t.sha256, t.nonsound], [m.sha256, m.nonsound]]
    return out if len(out) > 3 else None


def logged(
    plan: Plan,
    whole: Callable[[str], str | None],
    other: str,
    back_in: bool = False,
    lists: Lists | None = None,
) -> Made:
    """What `plan` logs, `other` the computer whose snapshot it compared; `whole` a file's whole
    hash (None: it can't be read, its file left for a later scan)."""

    def hashed(r: Row) -> Row:
        return r if r.sha256 is not None else replace(r, sha256=whole(r.path))

    differs, files = [], []
    for h in plan.held:
        if h.mine is None:
            continue
        mine = hashed(h.mine)
        h = replace(h, mine=mine)
        if both_songs(h):
            files.append(mine)
        elif (c := differing(h, other, lists or {})) is not None:
            differs.append(c)
    files += [] if back_in else [hashed(r) for r in plan.here]
    sent = sorted((r for r in files if r.sha256 is not None), key=lambda r: r.path)
    return Made(tuple(differs), tuple(record._new(r) for r in sent))


def split(changes: Iterable[Mapping[str, Any]], part: int = PART) -> Iterator[list[dict[str, Any]]]:
    """Changes in parts an entry can hold, in order."""
    out: list[dict[str, Any]] = []
    size = 0
    for c in changes:
        n = len(canonical(c).encode()) + 1
        if out and size + n > part:
            yield out
            out, size = [], 0
        out.append(dict(c))
        size += n
    if out:
        yield out
