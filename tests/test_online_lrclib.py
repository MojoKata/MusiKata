"""LRCLIB (src/musikata_core/online/lrclib.py; R16.1, R16.7, R17.4, A7.6): `get` and `search`,
played back through the client from recorded answers (A7.8), in the shapes LRCLIB gives them
(testing.md, "Shapes").

Why: Find online in Now Playing's lyrics (R17.4) stands on these; a song it hasn't must say so,
and a record with no timed lyrics, no lyrics at all or a length as text must read as what it has.

The recorded answers (tests/data/online/lrclib/), written by hand in the shapes of the examples of
LRCLIB's API documentation (https://lrclib.net/docs: "Get lyrics with a track's signature" and
"Search for lyrics records", each record's `id`, `trackName`, `artistName`, `albumName`,
`duration`, `instrumental`, `plainLyrics` and `syncedLyrics`), with the demo library's names and
lyrics of our own: `get.json`, a song with plain lyrics in CRLF and timed ones, its length a
fraction; `get-404.json`, its documented answer for a song it hasn't (`TrackNotFound`);
`search.json`, a timed record, a plain one with no album, an instrumental with no lyrics and its
length as text, a record with no id and an entry that isn't a record."""

from fakes import FakeClock, FakeSleep, Recorded, recorded

from musikata_core.online import http, lrclib


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_get_finds_the_one_song_by_artist_title_album_and_length():
    c, net = client(("", recorded("lrclib/get")))
    got = lrclib.get(c, "Lumen Drift", "Signal Fires", "Tide Tables", 232.6).value
    assert net.urls == [
        "https://lrclib.net/api/get?artist_name=Lumen+Drift&track_name=Signal+Fires"
        "&album_name=Tide+Tables&duration=233"
    ]
    assert (got.id, got.title, got.artist, got.album, got.length) == (
        "3396226", "Signal Fires", "Lumen Drift", "Tide Tables", 233.0)  # fmt: skip
    assert not got.instrumental
    assert got.plain.splitlines() == [
        "Lanterns on the water", "Calling out across the bay", "", "Signal fires burning",
        "Until the break of day"]  # fmt: skip
    assert got.timed.startswith("[00:17.12] Lanterns") and got.timed.endswith("of day")


def test_a_song_it_hasnt_is_nothing_found():
    c, _net = client(("", recorded("lrclib/get-404", 404)))
    got = lrclib.get(c, "Lumen Drift", "Signal Fires", "", 233)
    assert got.failure.kind == http.NOT_FOUND and got.failure.text == "lrclib.net found nothing."
    assert "album_name" not in lrclib.get_request("A", "B", " ", 1).url  # no album: left out


def test_search_lists_near_matches_timed_plain_and_instrumental():
    c, net = client(("", recorded("lrclib/search")))
    timed, plain, instrumental = lrclib.search(
        c, "Lumen Drift", "Signal Fires", "Tide Tables"
    ).value
    assert net.urls == [
        "https://lrclib.net/api/search?artist_name=Lumen+Drift&track_name=Signal+Fires"
        "&album_name=Tide+Tables"
    ]
    assert timed.timed and timed.plain and timed.length == 233.0
    assert plain.timed == "" and plain.album == "" and plain.length == 251.5
    assert instrumental.instrumental and instrumental.plain == instrumental.timed == ""
    assert instrumental.length == 233.0


def test_a_search_that_finds_nothing_and_answers_that_arent_its_own():
    c, _net = client(("", http.Answer(200, b"[]")))
    assert lrclib.search(c, "A", "B", "").failure.kind == http.NOT_FOUND
    for body in (b'{"code": 400}', b"<html>", b'"text"'):
        c, _net = client(("", http.Answer(200, body)))
        assert lrclib.search(c, "A", "B", "").failure.kind == http.BROKEN
        assert lrclib.get(c, "A", "B", "", 1).failure.kind == http.BROKEN
