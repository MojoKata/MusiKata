"""MusicBrainz (src/musikata_core/online/musicbrainz.py; R16.1, R16.7, A7.4): the search for an
album's releases and a release with its recordings, each played back through the client from
recorded answers (A7.8), in the shapes MusicBrainz gives them (testing.md, "Shapes").

Why: Look up tags (R16.5) stands on these; a field missing, null or in another shape must read as
nothing, never as a crash, and nothing found must say so in R16.7's words.

The recorded answers (tests/data/online/musicbrainz/) are the service's own, recorded on
2026-11-28 with MusiKata's User-Agent (A7.2), one request at a time, untrimmed:
`search.json`, https://musicbrainz.org/ws/2/release/?query=release%3A%22Nevermind%22+AND+artist%3A
%22Nirvana%22&limit=10&fmt=json (dates to the day, to the year, `""` and missing; a country
missing; two bootlegs whose label is `null`; a release of two CDs); `search-none.json`, the same
search for an album and artist no one has; `release.json`,
https://musicbrainz.org/ws/2/release/9dce399d-3ec7-34a4-97d0-b4bac54e5f08?inc=recordings+artist-
credits+labels+release-groups+genres&fmt=json (Nevermind, Mobile Fidelity's CD of 1996, each
track's length beside its recording's; no genres of its own, its group's four with their counts);
`release-sparse.json`, the same for c90d42c7-a19b-4908-9f8f-ac27e1d62929 (Hound Dog's LUCKY and
HAPPY Live Best Hit: titles in Japanese, a year alone, no label, barcode or packaging, two discs
with no format, the first with no lengths at all, no genres anywhere): these two recorded again on
2026-11-29 with `genres` added (Look up tags' Keep my genres, R16.5.1), the same answers otherwise;
`404.json`, the same for 00000000-0000-4000-8000-000000000000, a release it hasn't; `503.json`,
its answer while it was busy (to a search, with `Retry-After: 1`). The shapes MusicBrainz can give
but these don't show (a date to the month, an artist credit of two in two scripts, a track's
length only on its recording, fields `null` or of another type, entries that aren't objects) are
made from them in the tests (`varied`)."""

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import http, musicbrainz

FOUND = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"
SPARSE = "c90d42c7-a19b-4908-9f8f-ac27e1d62929"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_a_search_finds_up_to_ten_releases_by_album_artist_and_title_best_first():
    c, net = client(("query=", recorded("musicbrainz/search")))
    got = musicbrainz.search(c, "Nirvana", "Nevermind").value
    assert net.urls == [
        "https://musicbrainz.org/ws/2/release/?query=release%3A%22Nevermind%22+AND+artist%3A"
        "%22Nirvana%22&limit=10&fmt=json"
    ]
    assert len(got) == 10
    assert got[1] == musicbrainz.Found(
        FOUND, "Nevermind", "Nirvana", "1996-03-12", "US", "Mobile Fidelity Sound Lab", "CD", 12,
        100,
    )  # fmt: skip
    assert got[1].year == 1996 and got[0].format == '12" Vinyl'
    assert (got[2].date, got[2].year) == ("2009", 2009)  # a year alone
    assert (got[4].format, got[4].tracks) == ("2×CD", 28)  # two CDs
    # a bootleg: no date, no country, its label null
    assert (got[5].date, got[5].year, got[5].country, got[5].label) == ("", None, "", "")
    assert (got[7].date, got[7].country) == ("", "AR")  # its date given as ""


def test_a_search_reads_the_shapes_it_can_take_beside_those_recorded():
    def change(answer):
        first, second, third = answer["releases"][:3]
        first["date"] = "2020-03"  # a date to the month
        first["artist-credit"] = [
            {"name": "Nirvana", "joinphrase": " & ", "artist": {"name": "Nirvana"}},
            {"name": "Марина Северная", "artist": {"name": "Марина Северная"}},
        ]
        second.update(
            {
                "country": None,
                "label-info": None,
                "score": "64",
                "media": [{"format": "Digital Media", "track-count": 11}, {"track-count": "2"}],
            }
        )
        del second["track-count"]
        third["artist-credit"] = [{"artist": {"name": "Nirvana"}}]  # no credited name
        answer["releases"][3:] = ["not a release", {"id": "not an id"}]

    c, _net = client(("", varied("musicbrainz/search", change)))
    first, second, third = musicbrainz.search(c, "Nirvana", "Nevermind").value
    assert (first.date, first.year) == ("2020-03", 2020)
    assert first.artist == "Nirvana & Марина Северная"
    assert (second.country, second.label, second.tracks, second.score) == ("", "", 13, 64)
    assert second.format == "Digital Media + (unknown)"
    assert third.artist == "Nirvana"  # no credited name: the artist's own


def test_a_search_that_finds_nothing_says_so_in_r16_7s_words():
    c, _net = client(("", recorded("musicbrainz/search-none")))
    got = musicbrainz.search(c, "Nobody Qwzx", "Zqxv Nothing Here")
    assert got.failure.kind == http.NOT_FOUND
    assert got.failure.text == "No release matches Zqxv Nothing Here by Nobody Qwzx"
    assert musicbrainz.no_match("", "Nevermind") == "No release matches Nevermind"


def test_a_search_quotes_what_it_is_given_and_leaves_out_an_artist_it_hasnt():
    asked = musicbrainz.search_request("", ' 12" "Mixes" \\ ')
    assert dict(asked.query)["query"] == 'release:"12\\" \\"Mixes\\" \\\\"'
    assert "artist" not in dict(asked.query)["query"]


def test_a_release_is_fetched_with_its_recordings():
    c, net = client(("", recorded("musicbrainz/release")))
    got = musicbrainz.release(c, FOUND).value
    assert net.urls == [
        f"https://musicbrainz.org/ws/2/release/{FOUND}?inc=recordings+artist-credits+labels"
        "+release-groups+genres&fmt=json"
    ]
    assert (got.title, got.artist, got.artist_sort, got.date, got.year, got.country) == (
        "Nevermind", "Nirvana", "Nirvana", "1996-03-12", 1996, "US")  # fmt: skip
    assert (got.label, got.catalog, got.barcode, got.format, got.group_type) == (
        "Mobile Fidelity Sound Lab", "UDCD 666", "015775166622", "CD", "Album")  # fmt: skip
    assert got.artist_id == "5b11f4ce-a62d-471e-81fc-a69a8278c7da" and got.discs == 1
    assert len(got.tracks) == 12
    assert got.tracks[0] == musicbrainz.Track(
        1, 1, "Smells Like Teen Spirit", 301.106, "Nirvana",
        "5fb524f1-8cc8-4c04-a921-e34c0a911ea7", "e18075e4-fb74-3896-8967-d4b1e683702f",
        ("5b11f4ce-a62d-471e-81fc-a69a8278c7da",),
    )  # fmt: skip
    assert got.artist_ids == ("5b11f4ce-a62d-471e-81fc-a69a8278c7da",)
    assert (got.group_id, got.group_date, got.media) == (
        "1b022e01-4da6-387b-8658-8678046e4cef", "1991-09-24", 1)  # fmt: skip
    # none of its own: its group's, the most given first
    assert got.genres == (("grunge", 52), ("alternative rock", 24), ("rock", 7), ("punk rock", 2))
    assert got.tracks[-1].title == "Something in the Way / Endless, Nameless"
    assert got.tracks[-1].length == 1235.16  # the track's, not its recording's 1235.066


def test_a_tracks_length_null_is_its_recordings_and_a_track_credit_its_own():
    def change(release):
        one, two = release["media"][0]["tracks"][:2]
        one["length"] = None  # the recording's then
        two["length"] = None
        two["recording"]["length"] = None  # none at all
        two["artist-credit"] = [
            {"name": "Nirvana", "joinphrase": " feat. ", "artist": {"name": "Nirvana"}},
            {"name": "Ana", "artist": {"name": "Ana"}},
        ]

    c, _net = client(("", varied("musicbrainz/release", change)))
    one, two = musicbrainz.release(c, FOUND).value.tracks[:2]
    assert one.length == 301.133
    assert two.length is None and two.artist == "Nirvana feat. Ana"


def test_a_release_with_fields_null_and_in_other_scripts_reads_what_it_has():
    c, _net = client(("", recorded("musicbrainz/release-sparse")))
    got = musicbrainz.release(c, SPARSE).value
    assert got.title == "LUCKY and HAPPY Live Best Hit" and got.artist == "Hound Dog"
    assert (got.date, got.year, got.country) == ("2000", 2000, "JP")
    assert (got.barcode, got.label, got.catalog) == ("", "", "")
    assert got.format == "2×(unknown)" and got.discs == 2 and len(got.tracks) == 31
    assert (got.tracks[1].disc, got.tracks[1].title, got.tracks[1].length) == (
        1, "俺はラッキースター", None)  # fmt: skip
    assert (got.tracks[15].disc, got.tracks[15].position, got.tracks[15].length) == (2, 1, 242.8)
    assert (got.group_date, got.genres, got.media, got.on_disc(1), got.on_disc(2)) == (
        "2000", (), 2, 15, 16)  # fmt: skip


def test_a_release_with_fields_of_other_types_added_or_missing_reads_what_it_has():
    def change(release):
        release.update(
            {
                "release-group": None,
                "something-new": {"added": "later"},
                "label-info": [{"catalog-number": None, "label": None}],
                "artist-credit": release["artist-credit"]
                + [
                    {
                        "name": "Марина Северная",
                        "joinphrase": "",
                        "artist": {"name": "Марина Северная"},
                    }
                ],
            }
        )
        release["artist-credit"][0]["joinphrase"] = " & "
        first, second = release["media"]
        second["format"] = "CD"
        first["tracks"][:3] = [
            {"position": "1", "length": "180000", "recording": {"title": "Отлив"}},
            {"title": "No position", "recording": None},
            "not a track",
        ]
        release["media"].append({"position": 3, "tracks": None})

    c, _net = client(("", varied("musicbrainz/release-sparse", change)))
    got = musicbrainz.release(c, SPARSE).value
    assert got.artist == "Hound Dog & Марина Северная" and got.artist_sort == "Hound Dog"
    assert (got.group_id, got.group_type, got.label, got.catalog) == ("", "", "", "")
    assert got.format == "2×(unknown) + CD" and got.discs == 2
    assert [(t.disc, t.position, t.title, t.length) for t in got.tracks[:2]] == [
        (1, 1, "Отлив", 180.0), (1, 2, "No position", None)]  # fmt: skip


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
    got = musicbrainz.search(c, "Nirvana", "Nevermind")
    assert got.ok and len(got.value) == 10 and len(net.calls) == 2


def test_a_lookup_while_offline_says_so_in_r16_7s_words():
    c, _net = client(("", OSError("Network is unreachable")))
    got = musicbrainz.search(c, "Nirvana", "Nevermind")
    assert got.failure.text == "Couldn't reach musicbrainz.org. Check the connection and try again."


def test_a_year_is_read_from_each_form_of_date():
    dates = ("2003", "2003-05", "2003-05-01", "", "19xx", "203")
    assert [musicbrainz.year_of(d) for d in dates] == [2003, 2003, 2003, None, None, None]


def test_genres_and_the_artists_ids_are_read_in_the_shapes_they_take():
    def change(release):
        release["genres"] = [  # the release's own win over its group's
            {"name": "grunge", "count": "3"}, {"name": "rock", "count": 3},
            {"name": "", "count": 9}, {"count": 9}, {"name": "rock", "count": 1},
            {"name": "noise", "count": None}, "not a genre",
        ]  # fmt: skip
        release["artist-credit"].append({"name": "Ana", "artist": {"id": "not an id"}})
        release["artist-credit"].append(
            {"name": "Ana", "artist": {"id": "0b11f4ce-a62d-471e-81fc-a69a8278c7da"}}
        )
        track = release["media"][0]["tracks"][0]
        track["artist-credit"] = None  # the recording's credit then
        release["media"][0]["tracks"][1]["artist-credit"] = []
        release["media"][0]["tracks"][1]["recording"]["artist-credit"] = None  # the release's

    c, _net = client(("", varied("musicbrainz/release", change)))
    got = musicbrainz.release(c, FOUND).value
    assert got.genres == (("grunge", 3), ("rock", 3), ("noise", 0))
    assert got.artist_ids == (
        "5b11f4ce-a62d-471e-81fc-a69a8278c7da", "0b11f4ce-a62d-471e-81fc-a69a8278c7da")  # fmt: skip
    assert got.tracks[0].artist_ids == ("5b11f4ce-a62d-471e-81fc-a69a8278c7da",)
    assert got.tracks[1].artist_ids == got.artist_ids
