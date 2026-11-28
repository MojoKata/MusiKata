"""MusicBrainz (src/musikata_core/online/musicbrainz.py; R16.1, R16.7, A7.4): the search for an
album's releases and a release with its recordings, each played back through the client from
recorded answers (A7.8), in the shapes MusicBrainz gives them (testing.md, "Shapes").

Why: Look up tags (R16.5) stands on these; a field missing, null or in another shape must read as
nothing, never as a crash, and nothing found must say so in R16.7's words.

The recorded answers (tests/data/online/musicbrainz/), written by hand in the shapes of the web
service's JSON as its documentation gives them (https://musicbrainz.org/doc/MusicBrainz_API and
its /Search page), with the demo library's names in place of real ones: `search.json`, a search's
answer (`created`, `count`, `offset`, `releases` with `score`, `artist-credit`, `release-group`,
`date`, `country`, `label-info`, `track-count`, `media`), its releases dated to the day, the month
and the year, one credited to two artists in two scripts, one with fields `null`, and two entries
that aren't releases; `search-none.json`, a search that found nothing; `release.json`, a release
looked up with `inc=recordings+artist-credits+labels+release-groups` (every field the
documentation's release has, `media` with `tracks` and each track's `recording`), one track's
length only on its recording and one with none; `release-sparse.json`, a release with fields
`null`, a field added, titles in Japanese and Russian, a disc with no format, a track with no
position, a number as text, a track that isn't an object and a disc with no tracks;
`503.json`, the answer of its rate limit
(https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting); `404.json`, a release it hasn't."""

from fakes import FakeClock, FakeSleep, Recorded, recorded

from musikata_core.online import http, musicbrainz

FOUND = "6f1c2a3e-8b4d-4e5f-9a1b-2c3d4e5f6a7b"
SPARSE = "9c8b7a6f-5e4d-4c3b-8a2f-1e0d9c8b7a6f"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_a_search_finds_up_to_ten_releases_by_album_artist_and_title_best_first():
    c, net = client(("query=", recorded("musicbrainz/search")))
    got = musicbrainz.search(c, "Lumen Drift", "Tide Tables")
    assert net.urls == [
        "https://musicbrainz.org/ws/2/release/?query=release%3A%22Tide+Tables%22+AND+artist%3A"
        "%22Lumen+Drift%22&limit=10&fmt=json"
    ]
    first, second, third = got.value
    assert first == musicbrainz.Found(
        FOUND, "Tide Tables", "Lumen Drift", "2019-04-12", "GB", "Harbour Lights", "CD", 10, 100
    )
    assert first.year == 2019
    # several matching releases; dates as a day, a month and a year; two artists in two scripts
    assert second.artist == "Lumen Drift & Марина Северная" and second.date == "2020-03"
    assert second.year == 2020 and second.format == "2×CD" and second.tracks == 13
    assert second.label == ""
    # fields null or missing, a score as text, tracks counted from the media
    assert (third.country, third.label, third.tracks, third.score) == ("", "", 11, 64)
    assert third.format == "Digital Media + (unknown)" and third.year == 2021
    assert third.artist == "Lumen Drift"  # no credited name: the artist's own


def test_a_search_that_finds_nothing_says_so_in_r16_7s_words():
    c, _net = client(("", recorded("musicbrainz/search-none")))
    got = musicbrainz.search(c, "Lumen Drift", "Tide Tables")
    assert got.failure.kind == http.NOT_FOUND
    assert got.failure.text == "No release matches Tide Tables by Lumen Drift"
    assert musicbrainz.no_match("", "Tide Tables") == "No release matches Tide Tables"


def test_a_search_quotes_what_it_is_given_and_leaves_out_an_artist_it_hasnt():
    asked = musicbrainz.search_request("", ' 12" "Mixes" \\ ')
    assert dict(asked.query)["query"] == 'release:"12\\" \\"Mixes\\" \\\\"'
    assert "artist" not in dict(asked.query)["query"]


def test_a_release_is_fetched_with_its_recordings():
    c, net = client(("", recorded("musicbrainz/release")))
    got = musicbrainz.release(c, FOUND).value
    assert net.urls == [
        f"https://musicbrainz.org/ws/2/release/{FOUND}?inc=recordings+artist-credits+labels"
        "+release-groups&fmt=json"
    ]
    assert (got.title, got.artist, got.artist_sort, got.date, got.year, got.country) == (
        "Tide Tables", "Lumen Drift", "Lumen Drift", "2019-04-12", 2019, "GB")  # fmt: skip
    assert (got.label, got.catalog, got.barcode, got.format, got.group_type) == (
        "Harbour Lights", "HRB 012", "5012345678900", "CD", "Album")  # fmt: skip
    assert got.artist_id == "1d2e3f4a-5b6c-4d7e-8f9a-0b1c2d3e4f5a" and got.discs == 1
    one, two, three = got.tracks
    assert one == musicbrainz.Track(
        1, 1, "Tidewater", 241.533, "Lumen Drift", "b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e",
        "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
    )  # fmt: skip
    assert two.length == 198.0  # the track's null: the recording's
    assert three.length is None and three.artist == "Lumen Drift feat. Ana"


def test_a_release_with_fields_null_added_and_in_other_scripts_reads_what_it_has():
    c, _net = client(("", recorded("musicbrainz/release-sparse")))
    got = musicbrainz.release(c, SPARSE).value
    assert got.title == "潮汐表" and got.artist == "Lumen Drift & Марина Северная"
    assert got.artist_sort == "Lumen Drift" and got.year == 2020
    assert (got.country, got.barcode, got.label, got.catalog, got.group_id) == ("", "", "", "", "")
    assert got.format == "CD + 2×(unknown)" and got.discs == 2
    assert [(t.disc, t.position, t.title, t.length) for t in got.tracks] == [
        (1, 1, "引き潮", 200.5), (2, 1, "Отлив", 180.0), (2, 2, "No position", None)]  # fmt: skip


def test_a_release_id_that_isnt_one_is_never_sent():
    c, net = client(("", recorded("musicbrainz/release")))
    for given in ("", "../../user", FOUND.upper(), FOUND + "x"):
        assert musicbrainz.release(c, given).failure.kind == http.NOT_FOUND
    assert net.calls == []


def test_a_release_it_hasnt_is_nothing_found_and_a_broken_answer_is_broken():
    c, _net = client(("", recorded("musicbrainz/404", 404)))
    assert musicbrainz.release(c, FOUND).failure.kind == http.NOT_FOUND
    for body in (b"<html>maintenance</html>", b'{"releases": "none"}', b"[]", b'{"id": null}'):
        c, _net = client(("", http.Answer(200, body)))
        assert musicbrainz.search(c, "A", "B").failure.kind in (http.BROKEN,)
        assert musicbrainz.release(c, FOUND).failure.kind == http.BROKEN


def test_its_rate_limits_503_is_waited_out_then_asked_again():
    c, net = client(("", recorded("musicbrainz/503", 503), recorded("musicbrainz/search")))
    got = musicbrainz.search(c, "Lumen Drift", "Tide Tables")
    assert got.ok and len(got.value) == 3 and len(net.calls) == 2


def test_a_lookup_while_offline_says_so_in_r16_7s_words():
    c, _net = client(("", OSError("Network is unreachable")))
    got = musicbrainz.search(c, "Lumen Drift", "Tide Tables")
    assert got.failure.text == "Couldn't reach musicbrainz.org. Check the connection and try again."


def test_a_year_is_read_from_each_form_of_date():
    dates = ("2003", "2003-05", "2003-05-01", "", "19xx", "203")
    assert [musicbrainz.year_of(d) for d in dates] == [2003, 2003, 2003, None, None, None]
