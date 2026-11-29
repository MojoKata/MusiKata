"""Look up tags (R16.5, R16.5.1, R16.9, A7.4): what a MusicBrainz release makes of an album's songs'
tags, as plain functions over plain data. The releases are found, fetched and scored by Find
online…'s steps (covers.releases: A7.4's search and match), so the two agree on which fits best.

- `paired`: each song's track on the release, as A7.4 matches them (match.placed: its title and
  length); a song left over is paired with the track at its own place (disc and number) when their
  lengths are within 3 s, as a track retitled is (its title corrected). A song paired with neither
  is one the release doesn't hold: listed apart and left alone (R16.5.1).
- `mapped`: a track's fields as R4.1 holds them, mapped as MusicBrainz Picard maps them (A7.4):
  the track's title and its artists as credited, joined as MusicBrainz joins them; the release's
  title and artists as the album and album artist; the track's number and the tracks of its disc,
  the disc's number and the release's discs (a release of one disc numbering only a song numbered
  already); the release's date, else its group's first; the
  release's genres, else its group's (those given most, as Picard keeps them); Compilation for a
  release by Various Artists. Left: what R4.1 has no field for (the original date, the label, the
  catalogue number, the barcode, the release's type, status, country, script and ASIN), the sort
  names (R2.13 sorts by its own rule), the composer (a work's, which the release doesn't carry),
  the comment, the rating and the cover (R16.4's).
- `ids_of`: the MusicBrainz ids saving writes with Save MusicBrainz ids (R16.9).
- `plan`: the preview of R16.5.1 as tags.tools.Planned: a song a row, its old and new values; Only
  fill empty tags or Correct tags that differ (R3.5); Keep my genres; Save MusicBrainz ids, a song
  whose ids are missing or others changed by them, a line under its file.
- `release_line`, `lengths_text`: what the dialog says of a release and of a song's length beside
  its track's."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

from musikata_core.online import covers, match, musicbrainz
from musikata_core.settings import Online
from musikata_core.tags import MusicBrainzIds, Tags, parse
from musikata_core.tags.case import tidy_case
from musikata_core.tags.tools import Planned, value_of
from musikata_core.tags.tools import Song as ToolSong

VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"  # MusicBrainz's Various Artists
GENRES_MAX = 5  # Picard's: at most five genres,
GENRES_MIN = 0.9  # each given by at least 90 % as many as the most given one
# the fields the mapping fills, in the preview's order (T05-look-up-tags: #, Title, Artist, Year)
FIELDS = ("track", "title", "artist", "year", "album", "albumartist", "tracktotal", "disc",
          "disctotal", "genres", "compilation")  # fmt: skip
SHOWN = ("track", "title", "artist", "year")  # always shown; the rest when one changes
NOT_ON = "Not on this release"  # R16.5.1: a song the release doesn't hold, left alone
SERVICES = (musicbrainz.SERVICE,)  # what looking up tags asks (R16.1)
SENDS = ("Looking up tags sends the album artist and title to musicbrainz.org, then the ids of "
         "the releases it finds; nothing else")  # fmt: skip
SENT = "Sent: the album artist and title, then release ids, to musicbrainz.org"


@dataclass(frozen=True)
class Song:
    """A song of the album as Look up tags sees it: its path (as the save's job takes it), its
    tags, and its length in seconds (None: not known)."""

    path: str
    tags: Tags
    length: float | None = None


@dataclass(frozen=True)
class Options:
    """R16.5.1's options: Only fill empty tags (`fill_only`) or Correct tags that differ (the
    default, R3.5); Keep my genres (on); Save MusicBrainz ids (on, as Settings says, R16.9)."""

    fill_only: bool = False
    keep_genres: bool = True
    save_ids: bool = True


@dataclass(frozen=True)
class Looked:
    """What a release makes of the album: the preview's Planned (the songs it holds first, in the
    album's order, then those it doesn't, noted), and for each of its songs the length beside its
    track's (`lengths_text`), and the place of its track on the release (None: none)."""

    planned: Planned
    lengths: tuple[str, ...]
    tracks: tuple[int | None, ...]


def question(online: Online) -> covers.Question | None:
    """R16.2's question before looking up tags while lookups, or MusicBrainz, are off; None when
    it may ask (covers.question's, in Look up tags' words)."""
    return covers.question(online, SERVICES, SENDS)


def paired(songs: Sequence[Song], release: musicbrainz.Release) -> list[int | None]:
    """Each song's track on the release (its place in `release.tracks`): A7.4's match by title and
    length (match.placed), then a song left over paired with the unused track at its own disc and
    number whose length is within match.TOLERANCE of its own; None for a song with neither."""
    asked = [match.Song(s.tags.title or "", s.length) for s in songs]
    found = match.placed(asked, release.tracks)
    used = {j for j in found if j is not None}
    for i, song in enumerate(songs):
        number = song.tags.track
        if found[i] is not None or number is None or song.length is None:
            continue
        disc = song.tags.disc or 1
        for j, t in enumerate(release.tracks):
            if (j not in used and (t.disc, t.position) == (disc, number) and t.length is not None
                    and abs(t.length - song.length) <= match.TOLERANCE):  # fmt: skip
                used.add(j)
                found[i] = j
                break
    return found


def genres_of(release: musicbrainz.Release) -> tuple[str, ...]:
    """The release's genres as they are written (Keep my genres off): those given most, as Picard
    keeps them (GENRES_MAX, GENRES_MIN), in Title Case as Tidy case makes it (R3.6.1), since
    MusicBrainz gives them in lower case and a library's are seldom so (R9.5)."""
    if not release.genres:
        return ()
    top = release.genres[0][1]
    kept = [name for name, count in release.genres if count >= top * GENRES_MIN]
    return parse.genres(tidy_case(name) for name in kept[:GENRES_MAX])


def mapped(release: musicbrainz.Release, j: int) -> dict[str, object]:
    """Track `j`'s fields as R4.1 holds them, as Picard maps them (A7.4, the module's list): only
    those MusicBrainz gives; the year a (year, full date or None) pair; the genres as `genres_of`
    gives them; Compilation only for a release by Various Artists."""
    t = release.tracks[j]
    values: dict[str, object] = {
        "track": t.position or None, "title": t.title or None, "artist": t.artist or None,
        "album": release.title or None, "albumartist": release.artist or None,
        "tracktotal": release.on_disc(t.disc) or None, "disc": t.disc or None,
        "disctotal": max(release.media, release.discs) or None,
    }  # fmt: skip
    year, date = parse.year_and_date(release.date or release.group_date)
    if year is not None:
        values["year"] = (year, date)
    genres = genres_of(release)
    if genres:
        values["genres"] = genres
    if VARIOUS in release.artist_ids:
        values["compilation"] = True
    return {k: v for k, v in values.items() if v is not None}


def ids_of(release: musicbrainz.Release, j: int) -> MusicBrainzIds:
    """R16.9's ids for track `j`, as Picard writes them: the release's, its group's, its
    artists', the track's artists', the recording's and the track's."""
    t = release.tracks[j]
    return MusicBrainzIds(release.id, release.group_id, release.artist_ids, t.artist_ids,
                          t.recording_id, t.track_id)  # fmt: skip


def _empty(name: str, tags: Tags) -> bool:
    if name == "year":
        return tags.year is None
    value = getattr(tags, name)
    return value is None or value == () or value is False


def applied(old: Tags, values: Mapping[str, object], options: Options) -> Tags:
    """`old` with the mapped `values` (`mapped`'s) it takes: every one (Correct tags that differ),
    or those it has none of (Only fill empty tags, R3.5); its genres kept with Keep my genres; a
    year it has already keeps its own form (its full date, or none), as only the year is
    compared; a release of one disc numbers the disc only of a song numbered already, as "disc 1
    of 1" says nothing a song without it lacks."""
    fields: dict[str, object] = {}
    one_disc = values.get("disctotal") == 1 and old.disc is None and old.disctotal is None
    for name, value in values.items():
        if (name == "genres" and options.keep_genres) or (one_disc and name.startswith("disc")):
            continue
        if options.fill_only and not _empty(name, old):
            continue
        if name == "year":
            year, date = cast(tuple[int, str | None], value)
            if year != old.year:
                fields["year"], fields["date"] = year, date
        else:
            fields[name] = value
    return replace(old, **fields)  # type: ignore[arg-type]


def length_text(seconds: float | None) -> str:
    """A length as the preview shows it: 4:31; — for none."""
    if seconds is None:
        return "—"
    s = round(seconds)
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def lengths_text(song: float | None, track: float | None) -> str:
    """T05's last column: the song's length beside its track's on the release, 4:31 · 4:31."""
    return f"{length_text(song)} · {length_text(track)}"


def plan(songs: Sequence[Song], release: musicbrainz.Release, options: Options) -> Looked:
    """R16.5.1's preview of `release` over the album's `songs` (in its order): the songs it holds
    first, in that order, each with its new tags (`applied`) and, with Save MusicBrainz ids, the
    release's ids (`ids_of`): a song whose ids are missing or others is changed by them, shown as
    a line under its file (Planned.lines), so an album tagged right already can be given them
    (R16.9); then the songs it doesn't hold, unchanged and noted (NOT_ON). The columns are
    SHOWN's, and each other field the release changes on a song. With Save MusicBrainz ids off,
    a song's ids are never compared or written."""
    found = paired(songs, release)
    order = [i for i, j in enumerate(found) if j is not None]
    order += [i for i, j in enumerate(found) if j is None]
    rows: list[ToolSong] = []
    new: list[Tags] = []
    notes: list[str] = []
    lengths: list[str] = []
    tracks: list[int | None] = []
    for i in order:
        song, j = songs[i], found[i]
        rows.append(ToolSong(song.path, song.tags))
        tracks.append(j)
        if j is None:
            new.append(song.tags)
            notes.append(NOT_ON)
            lengths.append(lengths_text(song.length, None))
            continue
        now = applied(song.tags, mapped(release, j), options)
        new.append(replace(now, mbids=ids_of(release, j)) if options.save_ids else now)
        notes.append("")
        lengths.append(lengths_text(song.length, release.tracks[j].length))
    changed = {
        name
        for old, now in zip(rows, new, strict=True)
        for name in FIELDS
        if value_of(name, old.tags) != value_of(name, now)
    }
    columns = tuple(n for n in FIELDS if n in SHOWN or n in changed)
    lines = ("mbids",) if options.save_ids else ()
    planned = Planned(columns, tuple(rows), tuple(new), notes=tuple(notes), lines=lines)
    return Looked(planned, tuple(lengths), tuple(tracks))


def release_line(release: musicbrainz.Release) -> str:
    """What the dialog says of a release beside its title (R16.5, T05): its artist, year,
    country, format and label, and how many tracks it has: Lumen Drift · 2022 · GB · CD ·
    Glasswork Records · 9 tracks."""
    year = release.year
    n = len(release.tracks)
    parts = (release.artist, str(year) if year else "", release.country, release.format,
             release.label, f"{n:,} {'track' if n == 1 else 'tracks'}")  # fmt: skip
    return " · ".join(p for p in parts if p)
