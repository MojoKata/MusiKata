"""The same song more than once (R2.12, A2.6): exact copies, the same audio by its hash (A2.3), and
likely ones, the same artist and title once case, accents and punctuation are set aside, with
lengths within 2 seconds; the copy MusiKata proposes to keep; and what moving the others to the
trash gives it.

- **Finding them** (`found`) is two indexed queries over the index, never a pass over the files:
  the songs whose `audio_hash` another song has (the index of A2.1), and those whose `copy_key`,
  the normalised pair of artist and title (`song_key`, kept by the scan), another song has (its
  index, with the length). Only those songs are read, with their plays (R7.9, every computer's)
  and rating (R10); `group` makes them groups: songs joined by a hash or by a key with lengths
  within WITHIN seconds of the group's shortest, a song in one group at most. A group whose copies
  all share one hash is exact, any other likely.
- **The copy to keep** (`keep`): lossless over lossy, then the higher bit rate (copies of one
  audio hash count as one: their bit rates differ only by their tags), then the one whose path
  matches its tags (R3.9: `path_matches`, from the state the index keeps for it, a parameter of
  `keep`). Then the most played, the higher rated, the first by path.
- **The choice** (`Choice`, `start`): each copy kept, moved to the trash or deleted, as Review…'s
  two toggles have it (at most one on; neither keeps the copy); exact copies of the copy proposed
  start on Trash, likely ones kept (R2.12).
- **Who takes the plays** (`keeper`, `ranked`, `reasons`): the best by the keep rule of the copies
  kept, and why each copy ranks where it does against it.
- **The plan** (`plan`, `asks`): the copies going, each its way; the kept one takes their plays and
  their highest rating when it is higher than its own (R2.12); none kept, nobody does, and that,
  like a deletion, is asked first.

Plain functions over plain data (`song_key`, `group`, `keep`, `Choice`, `keeper`, `plan`, …) are
tested without an index; `found` reads one."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from . import rootfiles
from .patterns import MATCH

WITHIN = 2.0  # R2.12: likely copies' lengths are within 2 seconds
LOSSLESS = frozenset({"flac", "alac", "wav", "aiff"})  # R2.2's kinds that lose nothing
CHUNK = 500  # songs read at a time
_WORD = re.compile(r"[^\W_]+")  # a run of letters and digits, in any script

# a copy's state in Review… (R2.12): kept, moved to the trash, or deleted for good
KEEP, TRASH, DELETE = "keep", "trash", "delete"

# why the copy kept is kept (`keep`), by the first rule it wins on
LOSSLESS_WINS = "lossless"
BITRATE_WINS = "bitrate"
PATH_WINS = "path"
PLAYS_WINS = "plays"
RATING_WINS = "rating"
FIRST = "first"  # every rule ties: the first by path


# ---------- the key likely copies share (A2.6) ----------


def plain(text: str | None) -> str:
    """`text` with case, accents and punctuation set aside: its letters and digits only, in any
    script, case folded, each letter without its marks. "Signal Fires!" and "signal-fires" are
    "signalfires"; "Beyoncé" is "beyonce"."""
    letters = "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch)
    ).casefold()
    return "".join(_WORD.findall(letters))


def song_key(artist: str | None, title: str | None) -> str | None:
    """The normalised pair likely copies share (A2.6): the artist's and the title's `plain`
    text; None when either is empty, as a song without them can't be said to be another."""
    a, t = plain(artist), plain(title)
    return f"{a}\0{t}" if a and t else None


# ---------- copies and their groups ----------


@dataclass(frozen=True)
class Copy:
    """A song as a group of copies shows it (R2.12): its id and path under the root, its kind
    (R2.2), bit rate (bits a second), sample rate and length, its audio hash and `song_key`, its
    title, artist and album, its plays on every computer and its rating, its file's modification
    time in seconds, its album's id and cover thumbnail, and whether its tags match its path
    (R3.9's state, patterns.MATCH, FIX or BARE; None when no pattern fits it)."""

    song: int
    path: str
    kind: str | None = None
    bitrate: int | None = None
    sample_rate: int | None = None
    length: float | None = None
    hash: str | None = None
    key: str | None = None
    title: str = ""
    artist: str = ""
    album: str = ""
    plays: int = 0
    rating: int = 0
    modified: float | None = None
    album_id: int | None = None
    thumb: str | None = None
    path_state: int | None = None


@dataclass(frozen=True)
class Group:
    """Copies of one song (R2.12): the copy proposed to keep first, the rest by path; whether
    they are likely copies (not all of one audio hash), and why the first is kept (`keep`)."""

    copies: tuple[Copy, ...]
    likely: bool
    why: str = FIRST

    @property
    def kept(self) -> Copy:
        return self.copies[0]


def lossless(kind: str | None) -> bool:
    """Whether a kind of R2.2 loses nothing (FLAC, ALAC, WAV, AIFF)."""
    return kind in LOSSLESS


def path_matches(copy: Copy) -> int:
    """R3.9 as the keep rule weighs it: 1 when the copy's tags match its path under the pattern
    detected for its folder, else 0."""
    return int(copy.path_state == MATCH)


def _rates(copies: Sequence[Copy]) -> dict[int, int]:
    """Each copy's bit rate as the keep rule compares it: copies of one audio hash are one audio,
    their bit rates the highest of them (a tag's size changes a file's bit rate, not its sound)."""
    best: dict[str, int] = {}
    for c in copies:
        if c.hash is not None:
            best[c.hash] = max(best.get(c.hash, 0), c.bitrate or 0)
    return {c.song: best[c.hash] if c.hash is not None else c.bitrate or 0 for c in copies}


def _ranks(copies: Sequence[Copy], matches: Callable[[Copy], int]) -> dict[int, tuple[int, ...]]:
    """Each copy's place by the keep rule, by song id: lossless, bit rate (`_rates`), path match,
    plays and rating, the higher the better."""
    rates = _rates(copies)
    return {
        c.song: (lossless(c.kind), rates[c.song], matches(c), c.plays, c.rating) for c in copies
    }


RULES = (LOSSLESS_WINS, BITRATE_WINS, PATH_WINS, PLAYS_WINS, RATING_WINS)  # in their order


def _rule(a: tuple[int, ...], b: tuple[int, ...]) -> str:
    """The first rule two places differ on (LOSSLESS_WINS, …), FIRST when they tie on all."""
    return next((rule for rule, x, y in zip(RULES, a, b, strict=True) if x != y), FIRST)


def ranked(copies: Sequence[Copy], matches: Callable[[Copy], int] = path_matches) -> list[Copy]:
    """The copies best first by R2.12's keep rule (`keep`), ties by path."""
    ranks = _ranks(copies, matches)
    return sorted(copies, key=lambda c: (tuple(-r for r in ranks[c.song]), c.path))


def keep(copies: Sequence[Copy], matches: Callable[[Copy], int] = path_matches) -> tuple[Copy, str]:
    """The copy to keep (R2.12) and why: lossless over lossy, then the higher bit rate, then the
    one whose path matches its tags (`matches`, R3.9's), then
    the most played, the higher rated, and the first by path. Why: the first of those rules it
    wins on against the next best (LOSSLESS_WINS, …, FIRST)."""
    if not copies:
        raise ValueError("no copies to keep one of")
    ordered = ranked(copies, matches)
    best = ordered[0]
    if len(ordered) == 1:
        return best, FIRST
    ranks = _ranks(copies, matches)
    return best, _rule(ranks[best.song], ranks[ordered[1].song])


def _components(copies: Sequence[Copy], within: float) -> list[list[Copy]]:
    """The copies joined by a shared hash, or a shared key with lengths within `within` seconds
    of the shortest of a run, each copy in one of them."""
    parent = list(range(len(copies)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i: int, j: int) -> None:
        parent[root(i)] = root(j)

    by_hash: dict[str, int] = {}
    by_key: dict[str, list[int]] = {}
    for i, c in enumerate(copies):
        if c.hash is not None:
            if c.hash in by_hash:
                join(i, by_hash[c.hash])
            else:
                by_hash[c.hash] = i
        if c.key is not None and c.length is not None:
            by_key.setdefault(c.key, []).append(i)
    for found in by_key.values():
        found.sort(key=lambda i: (copies[i].length or 0.0, copies[i].path))
        start = found[0]
        for i in found[1:]:
            if (copies[i].length or 0.0) - (copies[start].length or 0.0) <= within:
                join(i, start)
            else:
                start = i
    out: dict[int, list[Copy]] = {}
    for i, c in enumerate(copies):
        out.setdefault(root(i), []).append(c)
    return [g for g in out.values() if len(g) > 1]


def group(
    copies: Iterable[Copy],
    matches: Callable[[Copy], int] = path_matches,
    within: float = WITHIN,
) -> list[Group]:
    """The groups of copies among `copies` (R2.12): songs that share an audio hash, or a
    `song_key` with lengths within `within` seconds of the shortest of their run, joined however
    they are linked, so a song is in one group; each with the copy to keep first (`keep`), the rest
    by path. In the order of their kept copy's title, artist and path."""
    listed = sorted(copies, key=lambda c: c.path)
    out = []
    for found in _components(listed, within):
        kept, why = keep(found, matches)
        rest = tuple(c for c in found if c is not kept)
        hashes = {c.hash for c in found}
        out.append(Group((kept, *rest), len(hashes) > 1 or None in hashes, why))
    out.sort(key=lambda g: (g.kept.title.casefold(), g.kept.artist.casefold(), g.kept.path))
    return out


# ---------- the choice and the plan ----------


def exact(a: Copy, b: Copy) -> bool:
    """Whether two copies are exact copies: the same audio, by its hash (A2.3)."""
    return a.hash is not None and a.hash == b.hash


def initial(g: Group) -> tuple[int, frozenset[int]]:
    """The choice a group comes with (R2.12): its proposed copy kept, and the exact copies of it
    checked for the trash; likely ones come unchecked. By song id."""
    return g.kept.song, frozenset(c.song for c in g.copies[1:] if exact(c, g.kept))


@dataclass(frozen=True)
class Choice:
    """A group's choice in Review… (R2.12): the copies moved to the trash and those deleted for
    good, by song id, never both; every other copy is kept."""

    trash: frozenset[int] = frozenset()
    delete: frozenset[int] = frozenset()

    def state(self, song: int) -> str:
        """KEEP, TRASH or DELETE."""
        if song in self.delete:
            return DELETE
        return TRASH if song in self.trash else KEEP

    @property
    def going(self) -> frozenset[int]:
        """The copies that go, either way."""
        return self.trash | self.delete

    def toggled(self, song: int, state: str) -> Choice:
        """Trash or Delete (`state`) clicked on `song`: turned on and the other off, or, when it
        was the one on, turned off, the copy kept. ValueError for any other state."""
        if state not in (TRASH, DELETE):
            raise ValueError(f"only Trash and Delete toggle, not {state!r}: neither on is keep")
        now = KEEP if self.state(song) == state else state
        trash, delete = self.trash - {song}, self.delete - {song}
        if now == TRASH:
            trash |= {song}
        elif now == DELETE:
            delete |= {song}
        return Choice(trash, delete)


def start(g: Group) -> Choice:
    """The choice Review… opens with (R2.12): the exact copies of the copy proposed on Trash
    (`initial`), likely ones kept."""
    return Choice(trash=initial(g)[1])


def keeper(g: Group, choice: Choice, matches: Callable[[Copy], int] = path_matches) -> Copy | None:
    """The copy that takes the plays and highest rating of those going (R2.12): the best by the
    keep rule of the copies kept; None when none is."""
    return next((c for c in ranked(g.copies, matches) if c.song not in choice.going), None)


def reasons(
    g: Group, choice: Choice, matches: Callable[[Copy], int] = path_matches
) -> dict[int, tuple[str, bool]]:
    """Why each copy ranks where it does (R2.12's rule), by song id: the rule (LOSSLESS_WINS, …,
    FIRST) it first differs on from the copy kept (`keeper`; none kept, the best of them), and
    whether it is ahead on it. The kept one's own is against the next ranked below it: what it
    wins on, "" when none is below it."""
    order = ranked(g.copies, matches)
    ranks = _ranks(g.copies, matches)
    ref = keeper(g, choice, matches) or order[0]
    at = order.index(ref)
    out = {}
    for n, c in enumerate(order):
        if c is ref:
            below = order[at + 1] if at + 1 < len(order) else None
            out[c.song] = (_rule(ranks[c.song], ranks[below.song]) if below else "", True)
        else:
            out[c.song] = (_rule(ranks[c.song], ranks[ref.song]), n < at)
    return out


@dataclass(frozen=True)
class Plan:
    """What Clean up does for a group (R2.12): the copy kept that takes the others' plays and
    rating (None: none is kept), those moved to the trash and those deleted, the rating the kept
    copy takes (None: it keeps its own) and its plays once it has theirs."""

    kept: Copy | None
    trashed: tuple[Copy, ...]
    deleted: tuple[Copy, ...]
    stars: int | None
    plays: int

    @property
    def gone(self) -> tuple[Copy, ...]:
        """The copies going: those to the trash, then those deleted."""
        return self.trashed + self.deleted

    @property
    def taken(self) -> int:
        """The plays the kept copy takes: those of the copies going (0 when none is kept)."""
        return sum(c.plays for c in self.gone) if self.kept is not None else 0


def plan(g: Group, choice: Choice, matches: Callable[[Copy], int] = path_matches) -> Plan:
    """The plan of a group's choice (R2.12): the copies on Trash go to the trash and those on
    Delete are deleted; the copy kept (`keeper`) takes their plays, added to its own, and their
    highest rating when it is higher than its own. None kept: nobody takes them."""
    kept = keeper(g, choice, matches)
    trashed = tuple(c for c in g.copies if c.song in choice.trash)
    deleted = tuple(c for c in g.copies if c.song in choice.delete)
    if kept is None:
        return Plan(None, trashed, deleted, None, 0)
    best = max((c.rating for c in trashed + deleted), default=0)
    stars = best if best > kept.rating else None
    return Plan(kept, trashed, deleted, stars, kept.plays + sum(c.plays for c in trashed + deleted))


def asks(p: Plan) -> bool:
    """Whether Clean up asks first (R2.12): a copy deleted, which can't come back, or every copy
    going, the song leaving the library with its plays and rating."""
    return bool(p.deleted) or (bool(p.gone) and p.kept is None)


# ---------- in the index (A2.6) ----------

COLUMNS = (
    "song.id, song.path, song.kind, song.bitrate, song.sample_rate, song.length,"
    " song.audio_hash, song.copy_key, song.title, coalesce(song.artist, song.albumartist),"
    " song.album, song.rating, song.mtime_ns, song.album_id, album.thumb, song.path_state"
)


def candidates(c: sqlite3.Connection) -> list[int]:
    """The songs another song shares an audio hash or a `copy_key` with, by id: through the
    indexes on each (A2.6), never a pass over every song's row."""
    return [
        int(i)
        for (i,) in c.execute(
            "SELECT id FROM song WHERE audio_hash IN (SELECT audio_hash FROM song"
            " WHERE audio_hash IS NOT NULL GROUP BY audio_hash HAVING COUNT(*) > 1)"
            " UNION SELECT id FROM song WHERE copy_key IN (SELECT copy_key FROM song"
            " WHERE copy_key IS NOT NULL GROUP BY copy_key HAVING COUNT(*) > 1)"
        )
    ]


def read(c: sqlite3.Connection, songs: Sequence[int]) -> list[Copy]:
    """The songs of `songs` (by id) as copies, with their plays on every computer (R7.9)."""
    out: list[Copy] = []
    for i in range(0, len(songs), CHUNK):
        chunk = list(songs[i : i + CHUNK])
        marks = ", ".join("?" * len(chunk))
        rows = c.execute(
            f"SELECT {COLUMNS} FROM song LEFT JOIN album ON album.id = song.album_id"
            f" WHERE song.id IN ({marks})",
            chunk,
        ).fetchall()
        plays = rootfiles.totals(c, chunk)
        for (song, path, kind, bitrate, rate, length, h, key, title, artist, album, rating,
             mtime, album_id, thumb, state) in rows:  # fmt: skip
            out.append(Copy(
                int(song), str(path), kind, bitrate, rate, length, h, key, title or "",
                artist or "", album or "", plays.get(song, 0), int(rating or 0),
                mtime / 1e9 if mtime is not None and mtime >= 0 else None, album_id, thumb,
                state,
            ))  # fmt: skip
    return out


def found(c: sqlite3.Connection, matches: Callable[[Copy], int] = path_matches) -> list[Group]:
    """Every group of copies the index holds (R2.12, A2.6): the `candidates` read and grouped."""
    return group(read(c, candidates(c)), matches)
