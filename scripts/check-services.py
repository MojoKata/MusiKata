"""One real request to each online service MusiKata looks things up in (A7.8, R16.1), so a changed
API is noticed before a user notices it: MusicBrainz's search and a release it finds, the Cover Art
Archive's images of one of them, LRCLIB's search and get, and AcoustID's lookup. Each goes through
MusiKata's own client and service modules (src/musikata_core/online/), so an answer they can no
longer read fails here as it would in the app. Tier 1 never touches the network; this is the one
thing that does, by hand and once a week in CI (.github/workflows/services.yml).

    build/python-3.14/python/bin/python3 scripts/check-services.py

It needs truststore, as MusiKata does (A7.1): the release's Python with the packages MusiKata
carries (packaging/versions.env's RUNTIME). AcoustID is asked with MusiKata's own key
(acoustid.APPLICATION_KEY, A7.3) for a recording it knows: Variatio 1 of the Open Goldberg
Variations, by the fingerprint fpcalc made of it (FINGERPRINT, the one the tests play back).

Prints a line per service, and exits 1 when one couldn't be reached or answered in a shape MusiKata
can't read."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from musikata_core.online import (  # noqa: E402
    acoustid,
    coverart,
    fingerprint,
    http,
    identify,
    lrclib,
    musicbrainz,
)

ARTIST, ALBUM = "Nirvana", "Nevermind"  # an album every service has had for years
SONG = "Smells Like Teen Spirit"
# a recording AcoustID knows, as fpcalc fingerprinted it: Variatio 1 of the Open Goldberg Variations
FINGERPRINT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "data",
                           "online", "acoustid", "fpcalc-variatio1.json")  # fmt: skip


def check_musicbrainz(client):
    """The search finds releases of the album; the first is fetched with its recordings. Its
    releases' ids, for the Cover Art Archive."""
    found = musicbrainz.search(client, ARTIST, ALBUM)
    if not found.ok:
        return f"the search failed: {found.failure.text} {found.failure.detail}", []
    if not all(r.title and r.artist for r in found.value):
        return "the search's releases have no title or artist", []
    release = musicbrainz.release(client, found.value[0].id)
    if not release.ok:
        return f"the release failed: {release.failure.text} {release.failure.detail}", []
    if not release.value.tracks or not all(
        t.title and t.recording_id for t in release.value.tracks
    ):
        return "the release has no tracks, or tracks with no title or recording", []
    return "", [r.id for r in found.value]


def check_coverart(client, releases):
    """One of the releases found has images, a front cover among them, at 500 pixels."""
    for release_id in releases[:5]:
        got = coverart.images(client, release_id)
        if got.ok:
            if not any(i.front and 500 in i.copies for i in got.value):
                return "the images have no front cover at 500 pixels"
            return ""
        if got.failure.kind != http.NOT_FOUND:
            return f"the images failed: {got.failure.text} {got.failure.detail}"
    return "none of the releases found has images"


def check_lrclib(client):
    """The search finds the song, with lyrics; get finds it again by what the search gave."""
    found = lrclib.search(client, ARTIST, SONG, ALBUM)
    if not found.ok:
        return f"the search failed: {found.failure.text} {found.failure.detail}"
    first = next((x for x in found.value if x.plain or x.timed), None)
    if first is None or first.length is None:
        return "the search found no song with lyrics and a length"
    got = lrclib.get(client, first.artist, first.title, first.album, first.length)
    if not got.ok:
        return f"get failed: {got.failure.text} {got.failure.detail}"
    return "" if got.value.plain or got.value.timed else "get gave no lyrics"


def check_acoustid(client, made=FINGERPRINT):
    """With MusiKata's key, the lookup of the fingerprint in the file `made` (fpcalc's JSON) names a
    recording on a release, as Identify by sound takes one."""
    with open(made, "rb") as f:
        heard = fingerprint.parse(f.read())
    got = acoustid.lookup(client, heard.fingerprint, heard.length)
    if not got.ok:
        return f"the lookup failed: {got.failure.text} {got.failure.detail}"
    if identify.chosen(got.value) is None:
        return "the lookup named no recording on a release"
    return ""


def main(client=None, out=print):
    client = client or http.Client(lambda service: True)
    failed = 0
    found, releases = check_musicbrainz(client)
    for name, problem in (
        ("musicbrainz.org", found),
        ("coverartarchive.org", check_coverart(client, releases)),
        ("lrclib.net", check_lrclib(client)),
        ("api.acoustid.org", check_acoustid(client)),
    ):
        out(f"{name}: {problem or 'answers as MusiKata reads it'}")
        failed += bool(problem)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
