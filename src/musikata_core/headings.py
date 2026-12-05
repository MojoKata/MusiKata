"""Needs attention's page (R2.8, L09-needs-attention): each problem a heading with the songs it is
about under it, the chips that filter the headings, and the count the sidebar shows.

- **Headings** (`Heading`, `page`): every entry the survey keeps (problems.survey) and every one
  dismissed (the Ignored chip's), but a playlist's missing entry, which its playlist's page shows
  (R8.7). Each lists every song it is about, in the page's order: a group of copies its copies; a
  folder whose tags differ from its paths its songs that differ; an album, whose songs differ or
  with no cover or a small one, every song of it; a name spelled several ways every song with any
  of its spellings, one of each spelling first, the most used first (`one_each`); a song's own
  entry its song. They come in the chips' order (CHIPS), the suggestions after the problems, each
  kind as the survey found them.
- **A kind, one heading** (`SINGLES`, `gathered`): every file that couldn't be read, every file
  with the wrong extension, every song in the wrong encoding and every file whose tags and path
  say nothing is one heading of its kind
  ("Couldn't be read · 50 files"), at the place of the first, its songs under it; those dismissed
  one more under Ignored. Its fix and its Ignore act on every entry under it, and it counts as one
  problem; the Problems panel still shows each song's own.
- **The first few** (`cut`): a heading lists its first SHOWN songs, or a name's one a spelling,
  then "…and N more", never "…and 1 more", whose row would be the song itself.
- **The chips** (`chip_of`, `counts`, `shown`): All, the problems; a chip a kind; Suggestions (no
  cover, a small one, an album in one file), shown under their own chip only; Ignored, the entries
  dismissed.
- **The count** (`problem_count`, `kind_counts`): the problems, suggestions and those dismissed
  left out, and the songs they are about, each once: "14 problems across 427 songs".

Its queries are bounded by the entries, never the library: a folder, an album or a name's key at a
time through the index's indexes, run on the search thread with the survey. A song listed is read
for its row only as the page shows it."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import attention
from .attention import Entry
from .problems import Survey

SHOWN = 3  # the songs a heading lists before "…and N more"
CHUNK = 500
ALL, SUGGESTIONS, IGNORED = "all", "suggestions", "ignored"
# the problems' chips, in the page's order (L09): each a kind, or a kind's family
CHIPS = ("copies", "names", "paths", "encoding", "unreadable", "extensions", "unnamed", "albums")
CHIP_OF = {
    attention.COPIES: "copies",
    attention.NAMES_ARTIST: "names",
    attention.NAMES_ALBUM: "names",
    attention.NAMES_GENRE: "names",
    attention.PATH: "paths",
    attention.ENCODING: "encoding",
    attention.UNREADABLE: "unreadable",
    attention.MISNAMED: "extensions",
    attention.UNNAMED: "unnamed",
    attention.ALBUM_DIFFERS: "albums",
    attention.COVER_NONE: SUGGESTIONS,
    attention.COVER_SMALL: SUGGESTIONS,
    attention.ONE_FILE: SUGGESTIONS,
}
ORDER = (*CHIPS, SUGGESTIONS)
# a song's own problems, one heading a kind (`gathered`; the owner, Dec 4)
SINGLES = (attention.UNREADABLE, attention.MISNAMED, attention.ENCODING, attention.UNNAMED)


def chip_of(kind: str) -> str:
    """The chip a kind of entry is under: CHIPS' or SUGGESTIONS; "" for one the page doesn't list
    (a playlist's missing entry, R8.7)."""
    return CHIP_OF.get(kind, "")


@dataclass(frozen=True)
class Heading:
    """A problem or a suggestion as the page lists it: its entry, every song it is about in the
    page's order, how many of them lead before "…and N more" (0: the first SHOWN; a name's, one a
    spelling), and whether it was dismissed; a kind's heading (SINGLES), every entry under it,
    `entry` the first."""

    entry: Entry
    songs: tuple[int, ...]
    examples: int = 0
    ignored: bool = False
    entries: tuple[Entry, ...] = ()

    @property
    def every(self) -> tuple[Entry, ...]:
        """The entries it stands for, what its fix and its Ignore act on."""
        return self.entries or (self.entry,)

    @property
    def chip(self) -> str:
        return chip_of(self.entry.kind)

    @property
    def key(self) -> tuple[str, str]:
        """What tells it from every other heading: its kind and what it is about; a kind's
        heading (SINGLES), its kind and whether it was dismissed, whatever its first file."""
        if self.entry.kind in SINGLES:
            return self.entry.kind, IGNORED if self.ignored else ""
        return self.entry.kind, self.entry.about

    @property
    def problem(self) -> bool:
        """Whether it is a problem not dismissed: what the count counts."""
        return not self.ignored and self.chip in CHIPS


@dataclass(frozen=True)
class Page:
    """The page's headings, in its order, and of every song they list, its album (none left out)
    and whether its file couldn't be read: what the selection bar asks of a selection."""

    headings: tuple[Heading, ...] = ()
    albums: Mapping[int, int] = field(default_factory=dict)
    unreadable: frozenset[int] = frozenset()


def cut(n: int, examples: int = 0, shown: int = SHOWN) -> int:
    """How many of a heading's `n` songs it lists before "…and N more": its `examples` (else the
    first `shown`), or all of them when one more is all there would be."""
    lead = examples or shown
    return n if n <= lead + 1 else lead


def one_each(songs: Sequence[tuple[int, str]], order: Sequence[str]) -> tuple[tuple[int, ...], int]:
    """A name's songs, each with its spelling, in the page's order: the first song of each
    spelling of `order` (the most used first), then the rest in their order, each song once; and
    how many lead."""
    first: dict[str, int] = {}
    for song, value in songs:
        first.setdefault(value, song)
    lead = list(dict.fromkeys(first[v] for v in order if v in first))
    out = dict.fromkeys(lead)
    for song, _ in songs:
        out.setdefault(song)
    return tuple(out), len(lead)


def gathered(picked: Sequence[tuple[Entry, bool]]) -> list[tuple[tuple[Entry, ...], bool]]:
    """Entries, each with whether it was dismissed, as the page's headings take them, in their
    order: each its own, but those of a kind of SINGLES, which join the first of their kind
    dismissed as they are (or not)."""
    out: list[tuple[list[Entry], bool]] = []
    at: dict[tuple[str, bool], int] = {}
    for e, ignored in picked:
        if e.kind in SINGLES and (e.kind, ignored) in at:
            out[at[e.kind, ignored]][0].append(e)
            continue
        if e.kind in SINGLES:
            at[e.kind, ignored] = len(out)
        out.append(([e], ignored))
    return [(tuple(es), ignored) for es, ignored in out]


def shown(headings: Iterable[Heading], chip: str) -> list[Heading]:
    """The headings a chip shows: All, every problem; a kind's chip, its problems; Suggestions,
    the suggestions; Ignored, those dismissed."""
    if chip == IGNORED:
        return [h for h in headings if h.ignored]
    if chip == ALL:
        return [h for h in headings if h.problem]
    return [h for h in headings if not h.ignored and h.chip == chip]


def counts(headings: Iterable[Heading]) -> dict[str, int]:
    """How many headings each chip shows, by its name (ALL, CHIPS', SUGGESTIONS, IGNORED)."""
    out = dict.fromkeys((ALL, *ORDER, IGNORED), 0)
    for h in headings:
        if h.ignored:
            out[IGNORED] += 1
        else:
            out[h.chip] += 1
            out[ALL] += h.problem
    return out


def problem_count(headings: Iterable[Heading]) -> tuple[int, int]:
    """The problems (suggestions and those dismissed left out) and the songs they are about, each
    song once: what the sidebar's count and the page's header say."""
    problems = [h for h in headings if h.problem]
    return len(problems), len({s for h in problems for s in h.songs})


def kind_counts(headings: Iterable[Heading]) -> list[tuple[str, int]]:
    """The problems of each chip that has any, in CHIPS' order: the header's tooltip."""
    found = counts(headings)
    return [(chip, found[chip]) for chip in CHIPS if found[chip]]


# ---------- the songs each entry lists ----------


def _chunks(values: Sequence[Any]) -> Iterable[tuple[Any, ...]]:
    for i in range(0, len(values), CHUNK):
        yield tuple(values[i : i + CHUNK])


def _marks(n: int) -> str:
    return ", ".join("?" * n)


def _folders(c: sqlite3.Connection, folders: Sequence[str]) -> dict[str, list[int]]:
    """The songs of each folder whose tags differ from their paths (R3.9), by path."""
    out: dict[str, list[int]] = {}
    for part in _chunks(sorted(set(folders))):
        for song, folder in c.execute(
            "SELECT id, folder FROM song WHERE path_diff IS NOT NULL"
            f" AND folder IN ({_marks(len(part))}) ORDER BY path",
            part,
        ):
            out.setdefault(str(folder or ""), []).append(int(song))
    return out


def _albums(c: sqlite3.Connection, albums: Sequence[int]) -> dict[int, list[int]]:
    """The songs of each album, in its order (attention.SONG_ORDER)."""
    out: dict[int, list[int]] = {}
    for part in _chunks(sorted(set(albums))):
        for song, album in c.execute(
            f"SELECT id, album_id FROM song WHERE album_id IN ({_marks(len(part))})"
            f" ORDER BY album_id, {attention.SONG_ORDER}",
            part,
        ):
            out.setdefault(int(album), []).append(int(song))
    return out


def _artists(c: sqlite3.Connection, keys: Sequence[str]) -> dict[str, list[tuple[int, str]]]:
    """The songs of each artist's name key (as artist, else as album artist), by path, each with
    its spelling."""
    out: dict[str, list[tuple[int, str]]] = {}
    wanted = set(keys)
    for part in _chunks(sorted(wanted)):
        for song, a, a_nk, aa, aa_nk in c.execute(
            "SELECT id, artist, artist_nk, albumartist, albumartist_nk FROM song"
            f" WHERE artist_nk IN ({_marks(len(part))}) OR albumartist_nk IN"
            f" ({_marks(len(part))}) ORDER BY path",
            part + part,
        ):
            for name, key in ((a, a_nk), (aa, aa_nk)):
                if key in wanted:
                    out.setdefault(str(key), []).append((int(song), str(name)))
    return out


def _album_names(c: sqlite3.Connection, keys: Sequence[str]) -> dict[str, list[tuple[int, str]]]:
    """The songs of each album's name key, by path, each with its spelling."""
    out: dict[str, list[tuple[int, str]]] = {}
    for part in _chunks(sorted(set(keys))):
        for song, name, key in c.execute(
            f"SELECT id, album, album_nk FROM song WHERE album_nk IN ({_marks(len(part))})"
            " ORDER BY path",
            part,
        ):
            out.setdefault(str(key), []).append((int(song), str(name)))
    return out


def _genres(c: sqlite3.Connection, names: Sequence[str]) -> dict[str, list[int]]:
    """The songs of each genre, by path."""
    out: dict[str, list[int]] = {}
    for part in _chunks(sorted(set(names))):
        for song, genre in c.execute(
            "SELECT song.id, song_genre.genre FROM song_genre JOIN song ON song.id ="
            f" song_genre.song_id WHERE song_genre.genre IN ({_marks(len(part))})"
            " ORDER BY song.path",
            part,
        ):
            out.setdefault(str(genre), []).append(int(song))
    return out


def songs_of(c: sqlite3.Connection, entries: Sequence[Entry]) -> list[tuple[tuple[int, ...], int]]:
    """Each entry's songs in the page's order, and how many lead (0: the first SHOWN), in the
    order of `entries`."""
    paths = _folders(c, [attention.folder_of(e.about) for e in entries if e.kind == attention.PATH])
    albums = _albums(c, [e.album for e in entries if e.album is not None and e.kind in (
        attention.ALBUM_DIFFERS, attention.COVER_NONE, attention.COVER_SMALL)])  # fmt: skip
    artists = _artists(c, [e.key for e in entries if e.kind == attention.NAMES_ARTIST])
    named = _album_names(c, [e.key for e in entries if e.kind == attention.NAMES_ALBUM])
    genres = _genres(c, [n for e in entries if e.kind == attention.NAMES_GENRE for n in e.names])
    out: list[tuple[tuple[int, ...], int]] = []
    for e in entries:
        if e.kind == attention.COPIES:
            out.append((tuple(dict.fromkeys(copy.song for copy in e.copies)), 0))
        elif e.kind == attention.PATH:
            out.append((tuple(paths.get(attention.folder_of(e.about), ())), 0))
        elif e.kind in (attention.ALBUM_DIFFERS, attention.COVER_NONE, attention.COVER_SMALL):
            out.append((tuple(albums.get(e.album, ())) if e.album is not None else (), 0))
        elif e.kind == attention.NAMES_ARTIST:
            out.append(one_each(artists.get(e.key, []), e.names))
        elif e.kind == attention.NAMES_ALBUM:
            out.append(one_each(named.get(e.key, []), e.names))
        elif e.kind == attention.NAMES_GENRE:
            spelled = [(s, n) for n in e.names for s in genres.get(n, [])]  # the most used first
            out.append(one_each(spelled, e.names))
        else:
            out.append(((e.song,) if e.song is not None else (), 0))
    return out


def facts_of(c: sqlite3.Connection, songs: Iterable[int]) -> tuple[dict[int, int], frozenset[int]]:
    """Of `songs`: each one's album (those on none left out), and those whose file couldn't be
    read."""
    albums: dict[int, int] = {}
    broken: set[int] = set()
    for part in _chunks(sorted(set(songs))):
        for song, album, error in c.execute(
            f"SELECT id, album_id, error IS NOT NULL FROM song WHERE id IN ({_marks(len(part))})",
            part,
        ):
            if album is not None:
                albums[int(song)] = int(album)
            if error:
                broken.add(int(song))
    return albums, frozenset(broken)


def page(c: sqlite3.Connection, survey: Survey) -> Page:
    """The page for a survey: its entries and those it dismissed as headings, with their songs,
    in the page's order; and the facts of every song they list."""
    rank = {chip: i for i, chip in enumerate(ORDER)}
    picked = [
        (e, ignored)
        for ignored, entries in ((False, survey.entries), (True, survey.dismissed))
        for e in entries
        if chip_of(e.kind)
    ]
    picked.sort(key=lambda ei: (ei[1], rank[chip_of(ei[0].kind)]))  # stable: as found
    groups = gathered(picked)
    listed = iter(songs_of(c, [es[0] for es, _ in groups if es[0].kind not in SINGLES]))
    made: list[Heading] = []
    for es, ignored in groups:
        if es[0].kind in SINGLES:
            songs = tuple(dict.fromkeys(e.song for e in es if e.song is not None))
            made.append(Heading(es[0], songs, 0, ignored, es))
        else:
            songs, examples = next(listed)
            made.append(Heading(es[0], songs, examples, ignored))
    headings = tuple(made)
    albums, broken = facts_of(c, (s for h in headings for s in h.songs))
    return Page(headings, albums, broken)
