"""Changes set aside (A8.17, R20.16): a song whose change can't be made now (the file in use on
Windows, read-only, on a drive with no trash, a name the folder can't hold) waits in
`.musikata/sync/aside.json` with why and since when, and every later change to it waits behind it
while the rest flow on. Plain data in and out; the file is `store`'s, the steps `apply`'s.

    aside = from_file(data)                      # aside.json as read (`store.load_aside`)
    aside = aside.put(song, *reason_of(e), now)  # a step failed: set aside, or tried again
    aside.holds(song)                            # its later changes wait behind it
    aside.due(SCAN)                              # what to try again now
    aside.listed(now)                            # failing for a day: listed (R20.23)
    aside = aside.moot(planned)                  # a later entry left nothing to make
    doc = to_file(aside)

**A song** is named as the record names it (path and hash: its audio hash, else its whole hash),
where it is in this folder while its change waits; a new file's, where it is to go.

**Tried again** (`due`): at each start, after each scan and on **Retry**, every song set aside; as
a song stops playing (`STOPPED`), those at its path. A song held by a first pairing's listing
(`LISTING`, A8.12) isn't tried: it waits until the listing is settled (`released`), then its
changes go on in order. A change still failing a day after it was first set aside is listed
(`listed`: at 24 hours, not before); a song whose bytes no copy's folder nor any trash holds
(`UNHELD`, A8.14) at once, as Couldn't apply. A later entry that leaves nothing to make of a song
(its tags set back, say) makes it moot: `moot` drops it.

**aside.json** (`sync-aside.v1.schema.json`, A2.10), read in its shapes: a change missing what it
needs, or of another type, kept as it was and said, never dropped; the fields this version doesn't
know kept, the file's and each change's."""

from __future__ import annotations

import errno
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from musikata_core.sync import log as logs

FORMAT = 1
DAY_MS = 24 * 60 * 60 * 1000  # failing this long: listed

# why a change waits
IN_USE = "in use"  # open in another program (Windows)
READ_ONLY = "read-only"  # the file, its folder or its drive can't be written
NO_TRASH = "no trash"  # its drive has no trash: a delete waits
NAME = "name"  # a name this folder can't hold, or one a file the scan doesn't read holds
FAILED = "failed"  # any other error, said in `detail`
LISTING = "listing"  # held by a first pairing's listing until settled (A8.12)
UNHELD = "unheld"  # no copy's folder nor any trash holds its bytes (A8.14): listed at once
REASONS = frozenset({IN_USE, READ_ONLY, NO_TRASH, NAME, FAILED, LISTING, UNHELD})

# what tries songs again
START, SCAN, RETRY, STOPPED = "start", "scan", "retry", "stopped"

Song = tuple[str, str]  # a path and its hash

_CHANGE = ("path", "hash", "reason", "detail", "since", "tried", "tries", "listing")


class CantTrash(OSError):
    """A file the trash refused: its drive has none, or the system's trash didn't take it."""


def reason_of(e: OSError, platform: str = sys.platform) -> tuple[str, str]:
    """Why a step couldn't be made, from its error: the reason and the error's words."""
    detail = e.strerror or str(e)
    if isinstance(e, CantTrash):
        return NO_TRASH, detail
    if getattr(e, "winerror", None) in (32, 33) or e.errno in (errno.EBUSY, errno.ETXTBSY):
        return IN_USE, detail
    if platform.startswith("win") and isinstance(e, PermissionError):
        return IN_USE, detail  # Windows says a file another program holds is denied
    if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return READ_ONLY, detail
    if getattr(e, "winerror", None) == 123 or e.errno in (
        errno.EINVAL, errno.ENAMETOOLONG, errno.EILSEQ
    ):  # fmt: skip
        return NAME, detail
    return FAILED, detail


@dataclass(frozen=True)
class Change:
    """A song set aside: why (`reason`, `detail`), when it first failed (`since`) and was last
    tried (`tried`, UTC ms), how often it was tried, the listing that holds it (`LISTING`), and
    the fields this version doesn't know."""

    path: str
    hash: str
    reason: str
    detail: str = ""
    since: int = 0
    tried: int = 0
    tries: int = 1
    listing: str | None = None
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    @property
    def song(self) -> Song:
        return (self.path, self.hash)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"path": self.path, "hash": self.hash, "reason": self.reason}
        if self.detail:
            out["detail"] = self.detail
        out |= {"since": logs.iso(self.since), "tried": logs.iso(self.tried), "tries": self.tries}
        if self.listing is not None:
            out["listing"] = self.listing
        return out | {k: v for k, v in self.extra.items() if k not in out}


@dataclass(frozen=True)
class Aside:
    """The songs set aside, by song; the file's fields this version doesn't know, the changes it
    couldn't read (kept as they were), and what was wrong; `whole`: its changes were a list."""

    changes: Mapping[Song, Change] = field(default_factory=dict)
    extra: Mapping[str, Any] = field(default_factory=dict)
    unread: tuple[Any, ...] = ()
    problems: tuple[str, ...] = ()
    whole: bool = True

    def holds(self, song: Song) -> bool:
        return song in self.changes

    def _with(self, changes: Mapping[Song, Change]) -> Aside:
        return replace(self, changes=dict(sorted(changes.items())))

    def put(self, song: Song, reason: str, detail: str, now: int) -> Aside:
        """`song` set aside for `reason` at `now`; tried again and failing, its first failure
        kept and its tries counted."""
        was = self.changes.get(song)
        if was is None:
            new = Change(song[0], song[1], reason, detail, now, now)
        else:
            new = replace(was, reason=reason, detail=detail, tried=now, tries=was.tries + 1)
        return self._with({**self.changes, song: new})

    def put_all(self, failed: Mapping[Song, tuple[str, str]], now: int) -> Aside:
        """`put` of each song in `failed` (its reason and detail) at once: a run's, never a sort
        of every change per song (20,000 failing steps were 53 s)."""
        if not failed:
            return self
        changes = dict(self.changes)
        for song, (reason, detail) in failed.items():
            was = changes.get(song)
            if was is None:
                changes[song] = Change(song[0], song[1], reason, detail, now, now)
            else:
                changes[song] = replace(
                    was, reason=reason, detail=detail, tried=now, tries=was.tries + 1
                )
        return self._with(changes)

    def rekey(self, song: Song, now_at: Song) -> Aside:
        """`song` set aside and since moved (its move made, a later change failing): kept under
        its new name, its first failure and its tries as they were."""
        was = self.changes.get(song)
        if was is None:
            return self
        changes = {k: c for k, c in self.changes.items() if k != song}
        changes[now_at] = replace(was, path=now_at[0], hash=now_at[1])
        return self._with(changes)

    def hold(self, song: Song, listing: str, now: int) -> Aside:
        """`song` held by a first pairing's listing (A8.12) until it is settled."""
        new = Change(song[0], song[1], LISTING, "", now, now, 1, listing)
        return self._with({**self.changes, song: new})

    def cleared(self, songs: Collection[Song]) -> Aside:
        """The songs whose changes were made: no longer set aside."""
        return self._with({k: c for k, c in self.changes.items() if k not in songs})

    def released(self, listings: Collection[str]) -> Aside:
        """The songs held by the listings settled: their changes go on, in order."""
        return self._with(
            {
                k: c
                for k, c in self.changes.items()
                if c.reason != LISTING or c.listing not in listings
            }
        )

    def moot(self, planned: Collection[Song]) -> Aside:
        """Only the songs a plan still has changes for (`planned`): a song a later entry left
        nothing to make of is dropped; one a listing holds stays until it is settled."""
        return self._with(
            {k: c for k, c in self.changes.items() if c.reason == LISTING or k in planned}
        )

    def due(self, why: str, paths: Collection[str] = ()) -> frozenset[Song]:
        """The songs to try again: at `START`, after a `SCAN` and on `RETRY` every one (Retry on
        some rows: those at `paths`), and as a song stops playing (`STOPPED`) those at `paths`;
        never one a listing holds."""
        every = why in (START, SCAN) or (why == RETRY and not paths)
        return frozenset(
            k for k, c in self.changes.items()
            if c.reason != LISTING and (every or (why in (RETRY, STOPPED) and c.path in paths))
        )  # fmt: skip

    def listed(self, now: int) -> tuple[Change, ...]:
        """The changes failing for a day or more, listed in Needs attention (R20.23); one whose
        bytes no copy holds (UNHELD) at once, as Couldn't apply."""
        return tuple(
            c for _, c in sorted(self.changes.items())
            if c.reason == UNHELD or (c.reason != LISTING and now - c.since >= DAY_MS)
        )  # fmt: skip


class _Wrong(ValueError):
    pass


def _text(v: Mapping[str, Any], name: str, empty: bool = False) -> str:
    x = v.get(name)
    if not isinstance(x, str) or (not x and not empty):
        raise _Wrong(f"its {name} isn't text")
    return x


def _change_of(v: Any) -> Change:
    if not isinstance(v, dict):
        raise _Wrong("a change isn't an object")
    path, h, reason = _text(v, "path"), _text(v, "hash"), _text(v, "reason")
    if reason not in REASONS:
        reason = FAILED  # a newer version's reason: tried again as any
    detail = v.get("detail", "")
    if not isinstance(detail, str):
        raise _Wrong("its detail isn't text")
    try:
        since, tried = logs._ms(v.get("since")), logs._ms(v.get("tried"))
    except logs.EntryError:
        raise _Wrong("its since or tried isn't a time") from None
    tries = v.get("tries", 1)
    if type(tries) is not int or tries < 1:
        raise _Wrong("its tries isn't a count")
    listing = v.get("listing")
    if listing is not None and not isinstance(listing, str):
        raise _Wrong("its listing isn't text")
    if reason == LISTING and listing is None:
        raise _Wrong("a listing's hold names no listing")
    extra = {k: x for k, x in v.items() if k not in _CHANGE}
    return Change(path, h, reason, detail, since, tried, tries, listing, extra)


def from_file(data: Mapping[str, Any] | None) -> Aside:
    """aside.json's content (None: no file); a change not of its shape kept unread and said, and
    `whole` False when the changes aren't a list (the file set aside before one is written)."""
    if data is None:
        return Aside()
    extra = {k: v for k, v in data.items() if k not in ("format", "changes")}
    items = data.get("changes", [])
    if not isinstance(items, list):
        return Aside(extra=extra, problems=("its changes aren't a list",), whole=False)
    changes: dict[Song, Change] = {}
    unread, problems = [], []
    for i, v in enumerate(items):
        try:
            c = _change_of(v)
        except _Wrong as e:
            unread.append(v)
            problems.append(f"change {i}: {e}; kept as it is")
            continue
        changes[c.song] = c  # a song twice: the later
    return Aside(dict(sorted(changes.items())), extra, tuple(unread), tuple(problems))


def to_file(aside: Aside) -> dict[str, Any]:
    """aside.json's content: its changes, those it couldn't read as they were, and its fields."""
    out: dict[str, Any] = {"format": FORMAT}
    out["changes"] = [c.to_json() for _, c in sorted(aside.changes.items())] + list(aside.unread)
    return out | {k: v for k, v in aside.extra.items() if k not in out}
