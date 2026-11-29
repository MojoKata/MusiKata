"""MusicBrainz (R16.1, A7.4), over its web service (`/ws/2`, JSON): the search for an album's
releases by its album artist and title, and a release with its recordings, fetched by its id. All
it is sent is what R16.1 says: the album artist and title, then the id of the release chosen.

Each answer is read into plain data in the shapes it comes in: fields missing, `null` or empty,
fields it doesn't know, dates as a year, a month or a day, a length missing, text in any script.
Matching a release against an album is A7.4's, and comes with Look up tags (R16.5)."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

from musikata_core.online import http

SERVICE = "musicbrainz"
HOST = http.HOSTS[SERVICE]
SEARCHED = 10  # A7.4: the search finds up to ten releases
# what a release is fetched with (A7.4): its recordings, the artists, its labels and its group
INCLUDED = "recordings artist-credits labels release-groups"
MBID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def is_mbid(value: str) -> bool:
    """Whether `value` is a MusicBrainz id: a UUID in lower case."""
    return MBID.fullmatch(value) is not None


def _quoted(value: str) -> str:
    """`value` as a phrase of the search's query language (Lucene): in quotes, its own quotes and
    backslashes escaped."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def search_request(artist: str, album: str) -> http.Request:
    """The search for the releases of `album` by `artist` (A7.4; an artist left out when there is
    none)."""
    query = f"release:{_quoted(album.strip())}"
    if artist.strip():
        query += f" AND artist:{_quoted(artist.strip())}"
    return http.Request(
        SERVICE, "/ws/2/release/", (("query", query), ("limit", str(SEARCHED)), ("fmt", "json"))
    )


def release_request(release_id: str) -> http.Request:
    """The release `release_id` with its recordings (A7.4)."""
    path = "/ws/2/release/" + urllib.parse.quote(release_id, safe="")
    return http.Request(SERVICE, path, (("inc", INCLUDED), ("fmt", "json")))


@dataclass(frozen=True)
class Found:
    """A release the search found: its id, title, artist (as credited), date (a year, a month or
    a day, "" when none), country, label, format of its media ("CD", "2×CD", "Digital Media"),
    number of tracks, and how well the search thinks it matches (0 to 100)."""

    id: str
    title: str
    artist: str
    date: str
    country: str
    label: str
    format: str
    tracks: int
    score: int

    @property
    def year(self) -> int | None:
        return year_of(self.date)


@dataclass(frozen=True)
class Track:
    """One track of a release: its disc and place on it, title, length in seconds (None when
    MusicBrainz has none), artist (as credited), and the recording's and the track's ids."""

    disc: int
    position: int
    title: str
    length: float | None
    artist: str
    recording_id: str
    track_id: str


@dataclass(frozen=True)
class Release:
    """A release with its recordings (A7.4): its id, title, artist as credited and that artist's
    id and sort name (the first credited), date, country, label, catalogue number, barcode, format,
    the release group's id and type, and its tracks in order."""

    id: str
    title: str
    artist: str
    artist_id: str
    artist_sort: str
    date: str
    country: str
    label: str
    catalog: str
    barcode: str
    format: str
    group_id: str
    group_type: str
    tracks: tuple[Track, ...]

    @property
    def year(self) -> int | None:
        return year_of(self.date)

    @property
    def discs(self) -> int:
        return max((t.disc for t in self.tracks), default=0)


def year_of(date: str) -> int | None:
    """The year of a date as MusicBrainz gives it: "2003", "2003-05" or "2003-05-01"."""
    head = date[:4]
    return int(head) if len(head) == 4 and head.isdigit() else None


def _credit(value: object) -> str:
    """An artist credit as it is shown: each artist's credited name and the phrase joining it to
    the next ("Ana & Lumen Drift")."""
    shown = ""
    for c in http.items(value, "artist-credit"):
        phrase = c.get("joinphrase")
        shown += http.text(c, "name") or http.text(http.group(c, "artist"), "name")
        shown += phrase if isinstance(phrase, str) else ""
    return shown.strip()


def _formats(media: list[dict[str, object]]) -> str:
    """The media's formats as MusicBrainz shows them: "CD", "2×CD", "CD + DVD"."""
    counted: dict[str, int] = {}
    for medium in media:
        name = http.text(medium, "format") or "(unknown)"
        counted[name] = counted.get(name, 0) + 1
    return " + ".join(f"{n}×{f}" if n > 1 else f for f, n in counted.items())


def _whole(value: object, key: str) -> int:
    n = http.number(value, key)
    return int(n) if n is not None and n >= 0 else 0


def parse_search(body: bytes) -> list[Found]:
    """The releases a search found, best first, as MusicBrainz ordered them; Unreadable when the
    answer isn't a search's."""
    answer = http.json_of(body)
    if not isinstance(answer, dict) or not isinstance(answer.get("releases"), list):
        raise http.Unreadable("no releases in the search's answer")
    found = []
    for r in http.items(answer, "releases"):
        release_id = http.text(r, "id")
        if not is_mbid(release_id):
            continue
        media = http.items(r, "media")
        labels = http.items(r, "label-info")
        tracks = _whole(r, "track-count") or sum(_whole(m, "track-count") for m in media)
        found.append(Found(
            release_id, http.text(r, "title"), _credit(r), http.text(r, "date"),
            http.text(r, "country"), http.text(http.group(labels[0], "label"), "name")
            if labels else "", _formats(media), tracks, _whole(r, "score"),
        ))  # fmt: skip
    return found


def parse_release(body: bytes) -> Release:
    """A release with its recordings; Unreadable when the answer isn't a release's."""
    r = http.json_of(body)
    release_id = http.text(r, "id")
    if not is_mbid(release_id):
        raise http.Unreadable("no release id in the answer")
    media = http.items(r, "media")
    tracks = []
    for n, medium in enumerate(media, 1):
        disc = int(http.number(medium, "position") or n)
        for place, t in enumerate(http.items(medium, "tracks"), 1):
            recording = http.group(t, "recording")
            ms = http.number(t, "length")
            if ms is None:
                ms = http.number(recording, "length")
            tracks.append(Track(
                disc, int(http.number(t, "position") or place),
                http.text(t, "title") or http.text(recording, "title"),
                ms / 1000 if ms is not None and ms > 0 else None,
                _credit(t) or _credit(recording) or _credit(r),
                http.text(recording, "id"), http.text(t, "id"),
            ))  # fmt: skip
    credits = http.items(r, "artist-credit")
    first = http.group(credits[0], "artist") if credits else {}
    labels = http.items(r, "label-info")
    label = labels[0] if labels else {}
    group = http.group(r, "release-group")
    return Release(
        release_id, http.text(r, "title"), _credit(r), http.text(first, "id"),
        http.text(first, "sort-name"), http.text(r, "date"), http.text(r, "country"),
        http.text(http.group(label, "label"), "name"), http.text(label, "catalog-number"),
        http.text(r, "barcode"), _formats(media), http.text(group, "id"),
        http.text(group, "primary-type"), tuple(tracks),
    )  # fmt: skip


def no_match(artist: str, album: str) -> str:
    """R16.7's words when nothing matches: "No release matches Tide Tables by Lumen Drift"."""
    return f"No release matches {album} by {artist}" if artist else f"No release matches {album}"


def search(
    client: http.Client, artist: str, album: str, cancel: http.Cancel | None = None
) -> http.Result[list[Found]]:
    """The releases MusicBrainz finds for `album` by `artist`, best first (A7.4), or why there
    are none (R16.7: none found says so in its words)."""
    got = http.parsed(client.get(search_request(artist, album), cancel), parse_search, HOST)
    if got.failure is not None and got.failure.kind != http.NOT_FOUND:
        return got
    if not got.value:
        return http.failed(http.NOT_FOUND, HOST, no_match(artist, album))
    return got


def release(
    client: http.Client, release_id: str, cancel: http.Cancel | None = None
) -> http.Result[Release]:
    """The release `release_id` with its recordings, or why it can't be had (R16.7)."""
    if not is_mbid(release_id):
        return http.failed(http.NOT_FOUND, HOST, detail=f"{release_id!r} isn't a release's id")
    return http.parsed(client.get(release_request(release_id), cancel), parse_release, HOST)
