"""Matching a release against an album (A7.4): how well a MusicBrainz release fits the album's
songs. Each song is matched to a track of the release whose title is the same once case, accents
and punctuation are set aside, and whose length is within 3 seconds of the song's (a length either
side doesn't know isn't held against it); the score counts the songs matched, the release's tracks,
whether the matched tracks are in the songs' order, and how far apart their lengths are at most.
Its words are what the dialogs show: a quality in one word (`EXACT`, `CLOSE`, `DOUBTFUL`, a pill's
label) and the detail ("10 of 10 songs · lengths within 2 s", its tooltip).

- **Exact**: every song matched, the release has no other track, in the same order.
- **Close**: every song matched, but the release has more tracks (a deluxe edition) or holds them
  in another order.
- **Doubtful**: a song of the album has no track to match.

A score is *clear* (R16.4.1: its checkbox on) when it is Exact or Close: every song of the album was
found on the release by its title and length. Plain functions over plain data, used by Find online
(R16.4) and Look up tags (R16.5) alike."""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from musikata_core.online import musicbrainz

TOLERANCE = 3.0  # A7.4: a song's length within this many seconds of its track's
EXACT, CLOSE, DOUBTFUL = "Exact", "Close", "Doubtful"
QUALITIES = (EXACT, CLOSE, DOUBTFUL)  # best first


@dataclass(frozen=True)
class Song:
    """A song of the album as the match sees it: its title and length in seconds (None: not
    known)."""

    title: str
    length: float | None = None


@dataclass(frozen=True)
class Score:
    """How well a release fits an album (A7.4): the album's songs, the release's tracks, the songs
    matched, whether the matched tracks are in the songs' order, and the largest difference of
    length of a matched song and its track, in seconds (None: no lengths were compared)."""

    songs: int
    tracks: int
    matched: int
    ordered: bool = True
    within: float | None = None

    @property
    def quality(self) -> str:
        """EXACT, CLOSE or DOUBTFUL (the module's words)."""
        if not self.songs or self.matched < self.songs:
            return DOUBTFUL
        return EXACT if self.tracks == self.songs and self.ordered else CLOSE

    @property
    def clear(self) -> bool:
        """Whether the match is clear (R16.4.1's checkbox on): every song of the album found."""
        return self.quality != DOUBTFUL

    @property
    def text(self) -> str:
        """The detail a dialog shows: 10 of 10 songs · lengths within 2 s; with the release's
        tracks when it has others (12 tracks), and "in another order"."""
        parts = [f"{self.matched:,} of {self.songs:,} {'song' if self.songs == 1 else 'songs'}"]
        if self.tracks != self.songs:
            parts.append(f"{self.tracks:,} {'track' if self.tracks == 1 else 'tracks'}")
        if self.matched and not self.ordered:
            parts.append("in another order")
        if self.within is not None:
            parts.append(f"lengths within {max(1, math.ceil(self.within - 1e-9)):,} s")
        return " · ".join(parts)

    @property
    def rank(self) -> tuple[int, int, int, bool]:
        """Its place among others, the best the least: its quality, then the most songs matched,
        then the fewest tracks over or under, then in order. Equals keep the search's order."""
        return (QUALITIES.index(self.quality), -self.matched, abs(self.tracks - self.songs),
                not self.ordered)  # fmt: skip


def plain(title: str) -> str:
    """A title with case, accents and punctuation set aside (A7.4): "Signal Fires (Live)" and
    "signal fires live" are one; letters of every script are kept."""
    decomposed = unicodedata.normalize("NFKD", title)
    kept = "".join(
        ch if ch.isalnum() else " " for ch in decomposed if not unicodedata.combining(ch)
    )
    return " ".join(kept.casefold().split())


def _close(song: float | None, track: float | None) -> bool:
    return song is None or track is None or abs(song - track) <= TOLERANCE


def placed(songs: Sequence[Song], tracks: Sequence[musicbrainz.Track]) -> list[int | None]:
    """Each of the album's `songs` (in their order) matched to a track of the release (its place
    in `tracks`, in the release's order), as `score` matches them: an unused track of the same
    title and a length within TOLERANCE, the one nearest the song's own place first; None for a
    song with none."""
    titles = [plain(t.title) for t in tracks]
    used: set[int] = set()
    out: list[int | None] = []
    for i, song in enumerate(songs):
        wanted = plain(song.title)
        fits = [
            j
            for j, t in enumerate(tracks)
            if wanted and j not in used and titles[j] == wanted and _close(song.length, t.length)
        ]
        if not fits:
            out.append(None)
            continue
        j = min(fits, key=lambda j: (abs(j - i), j))
        used.add(j)
        out.append(j)
    return out


def score(songs: Sequence[Song], tracks: Sequence[musicbrainz.Track]) -> Score:
    """How well the release's `tracks` (in its order) fit the album's `songs` (in theirs): each
    song matched to a track as `placed` matches them."""
    found = placed(songs, tracks)
    places = [j for j in found if j is not None]
    within: float | None = None
    for song, j in zip(songs, found, strict=True):
        track = tracks[j].length if j is not None else None
        if song.length is not None and track is not None:
            gap = abs(song.length - track)
            within = gap if within is None else max(within, gap)
    ordered = all(a < b for a, b in pairwise(places))
    return Score(len(songs), len(tracks), len(places), ordered, within)


def ranked(
    songs: Sequence[Song], releases: Sequence[musicbrainz.Release]
) -> list[tuple[musicbrainz.Release, Score]]:
    """The releases scored against the album's songs, the best first (Score.rank); equals in the
    order given (the search's)."""
    scored = [(r, score(songs, r.tracks)) for r in releases]
    return sorted(scored, key=lambda rs: rs[1].rank)
