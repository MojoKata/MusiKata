"""Covers found online (R16.4, R16.4.1, A7.4, A7.5): the steps Find online… and Find covers online
take through the client, as plain functions over plain data.

1. `releases`: MusicBrainz's search for the album's artist and title, each release found fetched
   with its recordings and scored against the album's songs (match, A7.4), the best first; for
   many albums at once (`enough`) the fetching stops at the first Exact match, which nothing
   after it can beat.
2. `front`: a release's front cover in the Cover Art Archive (A7.5), whose 500-pixel copy a
   candidate is shown from, and whose original is fetched once it is chosen (`coverart.image`).
3. `best`: R16.4.1's row for one album, the best match's cover with a front cover, fetched at its
   full size so its size can be said and saved.

What is sent is R16.1's and nothing else (the album artist and title, then the releases' ids), and
the dialogs say so in their footers (`SENDS`, `SENT`, R16.3). Before anything is asked, `question`
says whether R16.2's question is due, and in which words. A failure is the client's (R16.7, in its
words), and a search that finds nothing, or releases with no front cover, says so by the album."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from musikata_core.online import coverart, http, match, musicbrainz
from musikata_core.settings import Online

log = logging.getLogger(__name__)

SERVICES = (musicbrainz.SERVICE, coverart.SERVICE)  # what finding a cover asks (R16.1)
SENDS = ("Finding a cover sends the album artist and title to musicbrainz.org, and the "
         "releases' ids to coverartarchive.org; nothing else")  # fmt: skip
SENT = (
    "Sent: the album artist and title to musicbrainz.org; the release's id to coverartarchive.org"
)
SENT_MANY = "Sent: album artists and titles to musicbrainz.org; release ids to coverartarchive.org"
PREVIEW = 500  # A7.5: candidates are shown from the 500-pixel copy


@dataclass(frozen=True)
class Asked:
    """An album as it is looked up: its album artist and title, and its songs in their order
    (match.Song: title and length)."""

    artist: str
    title: str
    songs: tuple[match.Song, ...]


@dataclass(frozen=True)
class Scored:
    """A release found and how well it fits the album (match.Score)."""

    release: musicbrainz.Release
    score: match.Score

    @property
    def line(self) -> str:
        return release_line(self.release)


@dataclass(frozen=True)
class Question:
    """R16.2's question before a lookup while lookups are off: what it says, and whether its first
    button is Allow online lookups (lookups off) or Settings… (a service's own switch off)."""

    text: str
    allow: bool


def question(
    online: Online, services: Sequence[str] = SERVICES, sends: str = SENDS
) -> Question | None:
    """R16.2: the question Find online… asks while lookups are off, naming the services and what
    is sent (`sends`: Look up tags and Find lyrics say their own); while one of the services is
    switched off on its own, which; None when it may ask."""
    if not online.allowed:
        return Question(f"Online lookups are off. {sends}.", True)
    off = [http.HOSTS[s] for s in services if online.services.get(s, True) is not True]
    if off:
        return Question(f"Lookups from {' and '.join(off)} are off in Settings.", False)
    return None


def release_line(release: musicbrainz.Release) -> str:
    """What a cover's release is (R16.4): its year, country and format: 2015 · GB · CD."""
    year = release.year
    return " · ".join(p for p in (str(year) if year else "", release.country, release.format) if p)


def no_release(asked: Asked) -> str:
    """R16.7's words when the search finds nothing."""
    return musicbrainz.no_match(asked.artist, asked.title)


def no_cover(asked: Asked) -> str:
    """When the releases found have no front cover in the Cover Art Archive."""
    by = f" by {asked.artist}" if asked.artist else ""
    return f"No release of {asked.title}{by} has a front cover in the Cover Art Archive"


def _told(told: Callable[[str], None] | None, text: str) -> None:
    if told is not None:
        told(text)


def releases(
    client: http.Client,
    asked: Asked,
    cancel: http.Cancel | None = None,
    told: Callable[[str], None] | None = None,
    enough: bool = False,
) -> http.Result[list[Scored]]:
    """The releases MusicBrainz finds for the album, each fetched with its recordings and scored
    (A7.4), the best first; `told` hears what it is doing. With `enough`, it stops at the first
    Exact match. A release that can't be fetched is passed by (and logged); none fetched is the
    last one's failure, none found R16.7's "No release matches …"."""
    cancel = cancel or http.Cancel()
    _told(told, f"Asking {musicbrainz.HOST}…")
    found = musicbrainz.search(client, asked.artist, asked.title, cancel)
    if found.failure is not None:
        if found.failure.kind == http.NOT_FOUND:
            return http.failed(http.NOT_FOUND, musicbrainz.HOST, no_release(asked))
        return http.Result(failure=found.failure)
    assert found.value is not None
    fetched: list[musicbrainz.Release] = []
    last: http.Failure | None = None
    for n, f in enumerate(found.value, 1):
        _told(told, f"Checking release {n:,} of {len(found.value):,}…")
        got = musicbrainz.release(client, f.id, cancel)
        if got.failure is not None:
            if got.failure.kind in (http.CANCELLED, http.OFF):
                return http.Result(failure=got.failure)
            log.info("the release %s couldn't be fetched (%s): passed by", f.id, got.failure.kind)
            last = got.failure
            continue
        assert got.value is not None
        fetched.append(got.value)
        if enough and match.score(asked.songs, got.value.tracks).quality == match.EXACT:
            break
    if not fetched:
        assert last is not None
        return http.Result(failure=last)
    return http.Result([Scored(r, s) for r, s in match.ranked(asked.songs, fetched)])


def front(
    client: http.Client, release_id: str, cancel: http.Cancel | None = None
) -> http.Result[coverart.Image]:
    """The release's front cover in the Cover Art Archive (A7.5), or why there is none (a release
    with none is nothing found)."""
    got = coverart.images(client, release_id, cancel)
    if got.failure is not None:
        return http.Result(failure=got.failure)
    assert got.value is not None
    fronts = [i for i in got.value if i.front]
    if not fronts:
        return http.failed(http.NOT_FOUND, coverart.HOST, detail="no front cover")
    return http.Result(fronts[0])


@dataclass(frozen=True)
class Best:
    """R16.4.1's find for one album: the release its cover is of, with its score, the image, and
    its bytes at full size."""

    scored: Scored
    image: coverart.Image
    data: bytes


def gives_up(failure: http.Failure) -> bool:
    """Whether a failure ends the album's lookup, rather than passing to the next release: no
    network, no answer, lookups off or cancelled."""
    return failure.kind not in (http.NOT_FOUND, http.BROKEN, http.REFUSED)


def best(
    client: http.Client,
    asked: Asked,
    cancel: http.Cancel | None = None,
    told: Callable[[str], None] | None = None,
) -> http.Result[Best]:
    """R16.4.1: the best match's front cover at its full size: the releases in order of their
    score (stopping at the first Exact one, `releases`), the first with a front cover the archive
    gives; or why there is none (R16.7)."""
    cancel = cancel or http.Cancel()
    found = releases(client, asked, cancel, told, enough=True)
    if found.failure is not None:
        return http.Result(failure=found.failure)
    assert found.value is not None
    for scored in found.value:
        _told(told, f"Fetching the cover of {scored.release.title or asked.title}…")
        image = front(client, scored.release.id, cancel)
        if image.failure is not None:
            if gives_up(image.failure):
                return http.Result(failure=image.failure)
            continue
        assert image.value is not None
        data = coverart.image(client, image.value.original, cancel)
        if data.failure is not None:
            if gives_up(data.failure):
                return http.Result(failure=data.failure)
            continue
        assert data.value is not None
        return http.Result(Best(scored, image.value, data.value))
    return http.failed(http.NOT_FOUND, coverart.HOST, no_cover(asked))
