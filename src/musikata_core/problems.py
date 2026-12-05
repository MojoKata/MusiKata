"""A song's problems and suggestions (R2.8.1, R2.8.2): what Needs attention's entries
(musikata_core.attention) say of each song, so a library view can mark a song and a folder, and the
Problems panel list a song's own, with no query per row.

- **Levels.** A problem marks a song (`PROBLEMS`): a file that couldn't be read, a file with the
  wrong extension, the same song more than once, tags in the wrong encoding, tags that differ from
  the path, tags and path that say nothing, an album whose songs differ, names that differ only
  in case or spacing. A suggestion shows in the panel only (`SUGGESTIONS`): no cover, a small
  one, an album in one file. A playlist's missing entry is neither: it is about a playlist, not a
  song. A song's mark is red for a file that couldn't be read, amber for any other problem, none
  for suggestions alone (`mark_of`).
- **The songs an entry is about.** A song's own entry its song; a group of copies each of its
  copies; a folder whose tags differ from its paths each of its songs that differ; an album's
  covers every song of the album. A group problem (names that differ only in case or spacing, an
  album whose songs differ) is about the songs off its most used value: those the plain fix would
  change, as the Problems panel draws them (L31), each with the value it has (`Hit.has`); the
  group's values and their counts are its `Spread`s. Its songs on the most used value mark
  nothing, but the Problems panel shows them the group's card too, their own value highlighted
  (`Survey.members`, `Survey.shown`): a song listed on Needs attention as its spelling's example
  is part of the problem its heading names.
- **The survey** (`survey`): every entry the page finds (attention.found), those dismissed taken
  out as the page does (attention.dismissed), and the songs each is about. It runs where the page's
  list is found, on the search thread after a scan, a save or a dismissal; a view then looks up a
  song's mark by its id (`Survey.mark`) and a folder's by its path (`rollup`, `folder_mark`). Its
  queries are bounded by the entries, never the library: a key or an album's songs at a time,
  through the index's indexes. An album tile's dot rolls its songs' up the same way
  (`album_rollup`).

Ignoring a group problem ignores it for every song of the group: Ignore keeps the entry (A2.8),
which the group's songs share. A file that couldn't be read and was ignored stays listed, dimmed
(`Survey.ignored`), with no mark."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from . import attention, rootfiles
from .attention import Entry

PROBLEM, SUGGESTION = "problem", "suggestion"
WARN, ERR = "warn", "err"  # a mark's colours: amber and red (decision 3)
# the kinds that mark a song, in the order a mark's tooltip names them (L33)
PROBLEMS = (
    attention.COPIES,
    attention.PATH,
    attention.NAMES_ARTIST,
    attention.NAMES_ALBUM,
    attention.NAMES_GENRE,
    attention.ALBUM_DIFFERS,
    attention.ENCODING,
    attention.UNNAMED,
    attention.MISNAMED,
    attention.UNREADABLE,
)
SUGGESTIONS = (attention.COVER_NONE, attention.COVER_SMALL, attention.ONE_FILE)
# group problems: about the songs off the group's most used value
GROUPS = (*attention.NAMES, attention.ALBUM_DIFFERS)
CHUNK = 500


def level_of(kind: str) -> str:
    """Whether entries of `kind` are a problem (they mark a song) or a suggestion (the panel
    only); "" for a kind about no song (a playlist's missing entry)."""
    if kind in PROBLEMS:
        return PROBLEM
    return SUGGESTION if kind in SUGGESTIONS else ""


def mark_of(kinds: Collection[str]) -> str:
    """A song's mark for the kinds of its entries: ERR (red) for a file that couldn't be read,
    WARN (amber) for any other problem, "" for none or suggestions alone."""
    if attention.UNREADABLE in kinds:
        return ERR
    return WARN if any(k in PROBLEMS for k in kinds) else ""


def spread_of(values: Iterable[str]) -> tuple[tuple[str, int], ...]:
    """Values with how many have each, the most used first; of those used as often, the one met
    first."""
    counts = Counter(values)
    return tuple(sorted(counts.items(), key=lambda vc: -vc[1]))


@dataclass(frozen=True)
class Spread:
    """A group problem's values for one field (the artist's spellings, an album's years): each
    with how many songs have it, the most used first."""

    field: str
    values: tuple[tuple[str, int], ...]

    @property
    def top(self) -> str:
        return self.values[0][0] if self.values else ""


@dataclass(frozen=True)
class Hit:
    """A song's place in an entry: the entry (its index in Survey.entries) and, for a group
    problem, the value the song has of each field the group spreads over."""

    entry: int
    has: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Survey:
    """What needs attention now, by song: the entries not dismissed (as attention.find gives
    them), each song's hits on them, the paths of the songs hit, each group problem's spreads (by
    entry), the songs whose file couldn't be read and was ignored, the album of each song with a
    problem, and the entries dismissed (Needs attention's Ignored, R2.8)."""

    entries: tuple[Entry, ...] = ()
    songs: Mapping[int, tuple[Hit, ...]] = field(default_factory=dict)
    paths: Mapping[int, str] = field(default_factory=dict)
    spreads: Mapping[int, tuple[Spread, ...]] = field(default_factory=dict)
    ignored: frozenset[int] = frozenset()
    albums: Mapping[int, int] = field(default_factory=dict)  # a song with a problem: its album
    dismissed: tuple[Entry, ...] = ()
    # a group problem's songs on its most used value, each with its values: no mark, its card
    members: Mapping[int, tuple[Hit, ...]] = field(default_factory=dict)

    def hits(self, song: int) -> tuple[Hit, ...]:
        """The song's hits, its problems first in PROBLEMS' order, then its suggestions."""
        return self.songs.get(song, ())

    def shown(self, song: int) -> tuple[Hit, ...]:
        """What the Problems panel shows of the song (R2.8.1): its hits and the group problems it
        is on the most used value of, its problems first in PROBLEMS' order, then its
        suggestions."""
        members = self.members.get(song, ())
        return _order((*self.hits(song), *members), self.entries) if members else self.hits(song)

    def kinds(self, song: int) -> tuple[str, ...]:
        """The kinds of the song's problems, each once, in PROBLEMS' order."""
        found = {self.entries[h.entry].kind for h in self.hits(song)}
        return tuple(k for k in PROBLEMS if k in found)

    def mark(self, song: int) -> str:
        """The song's mark (`mark_of`)."""
        return mark_of(self.kinds(song))


def _order(hits: Iterable[Hit], entries: Sequence[Entry]) -> tuple[Hit, ...]:
    rank = {k: i for i, k in enumerate((*PROBLEMS, *SUGGESTIONS))}
    return tuple(sorted(hits, key=lambda h: (rank.get(entries[h.entry].kind, len(rank)), h.entry)))


def _chunks(values: Sequence[Any]) -> Iterable[tuple[Any, ...]]:
    for i in range(0, len(values), CHUNK):
        yield tuple(values[i : i + CHUNK])


def _marks(n: int) -> str:
    return ", ".join("?" * n)


Found = dict[int, list[Hit]]


def _add(out: Found, paths: dict[int, str], song: int, path: str, hit: Hit) -> None:
    out.setdefault(song, []).append(hit)
    paths[song] = path


def _names(
    c: sqlite3.Connection,
    entries: Sequence[tuple[int, Entry]],
    out: Found,
    paths: dict[int, str],
    members: Found,
) -> None:
    """The songs off each names entry's most used spelling (R2.8, R9.5): an artist's as artist or
    album artist, an album's, a genre's; and into `members`, those on it alone."""
    by_kind: dict[str, dict[str, tuple[int, Entry]]] = {}
    for i, e in entries:
        key = e.key if e.kind != attention.NAMES_GENRE else e.title
        by_kind.setdefault(e.kind, {})[key] = (i, e)
    artists = by_kind.get(attention.NAMES_ARTIST, {})
    for part in _chunks(sorted(artists)):
        for song, path, a, a_nk, aa, aa_nk in c.execute(
            "SELECT id, path, artist, artist_nk, albumartist, albumartist_nk FROM song"
            f" WHERE artist_nk IN ({_marks(len(part))}) OR albumartist_nk IN ({_marks(len(part))})"
            " ORDER BY path",
            part + part,
        ):
            off: list[tuple[int, str]] = []
            on: dict[int, str] = {}
            for name, key in ((a, a_nk), (aa, aa_nk)):
                if key in artists:
                    i, e = artists[key]
                    if name != e.title:
                        off.append((i, str(name)))
                    else:
                        on.setdefault(i, str(name))
            if off:  # the first spelling off the most used: the song's hit
                _add(out, paths, int(song), str(path), Hit(off[0][0], (("artist", off[0][1]),)))
            for i, name in on.items():
                if all(i != j for j, _ in off):
                    members.setdefault(int(song), []).append(Hit(i, (("artist", name),)))
    albums = by_kind.get(attention.NAMES_ALBUM, {})
    for part in _chunks(sorted(albums)):
        for song, path, name, key in c.execute(
            f"SELECT id, path, album, album_nk FROM song WHERE album_nk IN ({_marks(len(part))})"
            " ORDER BY path",
            part,
        ):
            i, e = albums[key]
            hit = Hit(i, (("album", str(name)),))
            if name != e.title:
                _add(out, paths, int(song), str(path), hit)
            else:
                members.setdefault(int(song), []).append(hit)
    genres = by_kind.get(attention.NAMES_GENRE, {})
    spelled = {n: (i, e) for i, e in genres.values() for n in e.names}
    off_seen: set[tuple[int, int]] = set()
    on_seen: dict[tuple[int, int], str] = {}
    for part in _chunks(sorted(spelled)):
        for song, path, name in c.execute(
            "SELECT song.id, song.path, song_genre.genre FROM song_genre JOIN song ON song.id ="
            f" song_genre.song_id WHERE song_genre.genre IN ({_marks(len(part))})"
            " ORDER BY song.path, song_genre.position",
            part,
        ):
            i, e = spelled[name]
            if name == e.title:
                on_seen.setdefault((int(song), i), str(name))
            elif (int(song), i) not in off_seen:
                off_seen.add((int(song), i))
                _add(out, paths, int(song), str(path), Hit(i, (("genre", str(name)),)))
    for (song, i), name in on_seen.items():
        if (song, i) not in off_seen:
            members.setdefault(song, []).append(Hit(i, (("genre", name),)))


def cover_value(has_cover: object, cover_key: object) -> str:
    """A song's embedded cover as an album's songs differ in it (attention.differs): "" for none,
    else its hash, or "?" when it isn't known (as no other cover)."""
    if not has_cover:
        return ""
    return str(cover_key) if cover_key else "?"


def _album_values(
    c: sqlite3.Connection, album_ids: Sequence[int]
) -> dict[int, list[tuple[int, str, dict[str, str]]]]:
    """Each album's songs, in its order, with their values of attention.FIELDS as an album's
    songs differ in them (attention.differs): text, "" for none."""
    genres: dict[int, list[str]] = {}
    out: dict[int, list[tuple[int, str, dict[str, str]]]] = {}
    for part in _chunks(sorted(album_ids)):
        marks = _marks(len(part))
        for song, g in c.execute(
            "SELECT song.id, song_genre.genre FROM song_genre JOIN song ON song.id ="
            f" song_genre.song_id WHERE song.album_id IN ({marks}) ORDER BY song_genre.position",
            part,
        ):
            genres.setdefault(int(song), []).append(str(g))
        for song, path, album_id, album, albumartist, year, has_cover, cover_key in c.execute(
            "SELECT id, path, album_id, album, albumartist, year, has_cover, cover_key FROM song"
            f" WHERE album_id IN ({marks}) ORDER BY {attention.SONG_ORDER}",
            part,
        ):
            values = {
                "album": (album or "").strip(),
                "albumartist": (albumartist or "").strip(),
                "year": str(year) if year else "",
                "genre": "; ".join(genres.get(int(song), [])),
                "cover": cover_value(has_cover, cover_key),
            }
            out.setdefault(int(album_id), []).append((int(song), str(path), values))
    return out


def _albums(
    c: sqlite3.Connection,
    entries: Sequence[tuple[int, Entry]],
    out: Found,
    paths: dict[int, str],
    spreads: dict[int, tuple[Spread, ...]],
    members: Found,
) -> None:
    """The songs off each differing album's most used value of a field it differs in (R2.8),
    each with its values of every such field; the album's spreads; and into `members`, its songs
    on the most used value of every such field."""
    wanted = [(i, e) for i, e in entries if e.album is not None]
    songs = _album_values(c, [int(e.album) for _, e in wanted if e.album is not None])
    for i, e in wanted:
        rows = songs.get(int(e.album or 0), [])
        spread = tuple(Spread(f, spread_of(v[f] for _, _, v in rows)) for f in e.fields)
        spreads[i] = spread
        for song, path, values in rows:
            hit = Hit(i, tuple((s.field, values[s.field]) for s in spread))
            if any(values[s.field] != s.top for s in spread):
                _add(out, paths, song, path, hit)
            else:
                members.setdefault(song, []).append(hit)


def _songs_of_folders(
    c: sqlite3.Connection, entries: Sequence[tuple[int, Entry]], out: Found, paths: dict[int, str]
) -> None:
    """The songs of each folder whose tags differ from their paths (R3.9) that differ."""
    by_folder = {attention.folder_of(e.about): i for i, e in entries}
    for part in _chunks(sorted(by_folder)):
        for song, path, folder in c.execute(
            "SELECT id, path, folder FROM song WHERE path_diff IS NOT NULL"
            f" AND folder IN ({_marks(len(part))}) ORDER BY path",
            part,
        ):
            _add(out, paths, int(song), str(path), Hit(by_folder[str(folder or "")]))


def _songs_of_albums(
    c: sqlite3.Connection, entries: Sequence[tuple[int, Entry]], out: Found, paths: dict[int, str]
) -> None:
    """Every song of each album with no cover or a small one (R5.6)."""
    by_album: dict[int, list[int]] = {}
    for i, e in entries:
        if e.album is not None:
            by_album.setdefault(int(e.album), []).append(i)
    for part in _chunks(sorted(by_album)):
        for song, path, album_id in c.execute(
            f"SELECT id, path, album_id FROM song WHERE album_id IN ({_marks(len(part))})"
            " ORDER BY path",
            part,
        ):
            for i in by_album[int(album_id)]:
                _add(out, paths, int(song), str(path), Hit(i))


def hits_of(
    c: sqlite3.Connection, entries: Sequence[Entry]
) -> tuple[Found, dict[int, str], dict[int, tuple[Spread, ...]], Found]:
    """The songs each of `entries` is about (by song id: their hits, in no order), their paths,
    each group problem's spreads (by its index in `entries`), and the songs on a group problem's
    most used value (by song id: their hits on it, in no order)."""
    out: Found = {}
    members: Found = {}
    paths: dict[int, str] = {}
    spreads: dict[int, tuple[Spread, ...]] = {}
    by_kind: dict[str, list[tuple[int, Entry]]] = {}
    for i, e in enumerate(entries):
        by_kind.setdefault(e.kind, []).append((i, e))
    for i, e in by_kind.get(attention.COPIES, []):
        for copy in e.copies:
            _add(out, paths, copy.song, copy.path, Hit(i))
    for kind in (attention.ENCODING, attention.UNNAMED, attention.UNREADABLE, attention.MISNAMED,
                 attention.ONE_FILE):  # fmt: skip
        for i, e in by_kind.get(kind, []):
            if e.song is not None:
                _add(out, paths, e.song, e.about, Hit(i))
    names = [p for k in attention.NAMES for p in by_kind.get(k, [])]
    if names:
        _names(c, names, out, paths, members)
        for i, e in names:
            spreads[i] = (Spread(_NAME_FIELD[e.kind], tuple(zip(e.names, e.counts, strict=True))),)
    if by_kind.get(attention.ALBUM_DIFFERS):
        _albums(c, by_kind[attention.ALBUM_DIFFERS], out, paths, spreads, members)
    if by_kind.get(attention.PATH):
        _songs_of_folders(c, by_kind[attention.PATH], out, paths)
    covers = by_kind.get(attention.COVER_NONE, []) + by_kind.get(attention.COVER_SMALL, [])
    if covers:
        _songs_of_albums(c, covers, out, paths)
    return out, paths, spreads, members


_NAME_FIELD = {
    attention.NAMES_ARTIST: "artist",
    attention.NAMES_ALBUM: "album",
    attention.NAMES_GENRE: "genre",
}


def survey(
    c: sqlite3.Connection,
    dismissals: Sequence[rootfiles.Dismissal] = (),
    same: Iterable[Iterable[str]] = (),
    min_side: int = attention.MIN_SIDE,
) -> Survey:
    """What needs attention now, by song (R2.8.1, R2.8.2): every group's entries but those
    dismissed, as attention.find gives them, and the songs each is about; the songs whose file
    couldn't be read and was ignored; the entries dismissed. `same` and `min_side` as
    attention.find's."""
    every = attention.found(c, same, min_side)
    kept = attention.dismissed(every, dismissals, attention.present_of(c, dismissals))
    shown = {id(e) for e in kept}
    ignored = frozenset(
        e.song
        for e in every
        if e.kind == attention.UNREADABLE and e.song is not None and id(e) not in shown
    )
    found, paths, spreads, on_top = hits_of(c, kept)
    songs = {song: _order(hits, kept) for song, hits in found.items()}
    members = {song: tuple(hits) for song, hits in on_top.items()}
    gone = tuple(e for e in every if id(e) not in shown)
    s = Survey(tuple(kept), songs, paths, spreads, ignored, dismissed=gone, members=members)
    marked = sorted(song for song in songs if s.kinds(song))
    albums: dict[int, int] = {}
    for part in _chunks(marked):
        for song, album in c.execute(
            "SELECT id, album_id FROM song WHERE album_id IS NOT NULL"
            f" AND id IN ({_marks(len(part))})",
            part,
        ):
            albums[int(song)] = int(album)
    return replace(s, albums=albums)


# ---------- folders (R2.9.5) ----------


def rollup(s: Survey) -> dict[str, Counter[str]]:
    """Each folder's problems beneath it (R2.9.5): of each kind, how many of the songs beneath it
    (at any depth) have it, by the folder's path under the root ("" the root's own)."""
    out: dict[str, Counter[str]] = {}
    for song in s.songs:
        kinds = s.kinds(song)
        if not kinds:
            continue
        folder = s.paths.get(song, "").rpartition("/")[0]
        while True:
            out.setdefault(folder, Counter()).update(kinds)
            if not folder:
                break
            folder = folder.rpartition("/")[0]
    return out


def album_rollup(s: Survey) -> dict[int, Counter[str]]:
    """Each album's problems (an album tile's dot, as R2.9.5's): of each kind, how many of its
    songs have it, by the album's id."""
    out: dict[int, Counter[str]] = {}
    for song, album in s.albums.items():
        out.setdefault(album, Counter()).update(s.kinds(song))
    return out


def folder_mark(counts: Mapping[str, int]) -> str:
    """A folder's dot for the problems beneath it: red where a file couldn't be read, amber for
    any other, "" for none."""
    return mark_of([k for k, n in counts.items() if n])
