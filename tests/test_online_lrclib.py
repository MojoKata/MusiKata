"""LRCLIB (src/musikata_core/online/lrclib.py; R16.1, R16.7, R17.4, A7.6): `get` and `search`,
played back through the client from recorded answers (A7.8), in the shapes LRCLIB gives them
(testing.md, "Shapes").

Why: Find online in Now Playing's lyrics (R17.4) stands on these; a song it hasn't must say so,
and a record with no timed lyrics, no lyrics at all or a length as text must read as what it has.

The recorded answers (tests/data/online/lrclib/) are LRCLIB's own, recorded on 2026-11-28 with
MusiKata's User-Agent (A7.2), one request at a time, of a hymn whose words are in the public domain
(Amazing Grace, as Judy Collins sang it): `get.json`, https://lrclib.net/api/get?artist_name=
Judy+Collins&track_name=Amazing+Grace&album_name=Colors+of+the+Day%3A+The+Best+of+Judy+Collins&
duration=246 (plain and timed lyrics, and fields MusiKata doesn't read: `name`, `hasWordSync`);
`get-404.json`, the same for a song it hasn't (`TrackNotFound`); `search.json`,
https://lrclib.net/api/search?artist_name=Judy+Collins&track_name=Amazing+Grace, trimmed for size
to the first 3 of its 20 records (a plain record with no timed lyrics, then two timed ones; each
also carries a `lyricsfile` MusiKata doesn't read). The shapes LRCLIB can give but these don't
show (CRLF in lyrics, a length that is a fraction or text, an instrumental with no lyrics, a
record with no id, an entry that isn't a record) are made from them in the tests (`varied`)."""

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import http, lrclib


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


ALBUM = "Colors of the Day: The Best of Judy Collins"


def test_get_finds_the_one_song_by_artist_title_album_and_length():
    c, net = client(("", recorded("lrclib/get")))
    got = lrclib.get(c, "Judy Collins", "Amazing Grace", ALBUM, 245.8).value
    assert net.urls == [
        "https://lrclib.net/api/get?artist_name=Judy+Collins&track_name=Amazing+Grace"
        "&album_name=Colors+of+the+Day%3A+The+Best+of+Judy+Collins&duration=246"
    ]
    assert (got.id, got.title, got.artist, got.album, got.length) == (
        "9198222", "Amazing Grace", "Judy Collins", ALBUM, 246.0)  # fmt: skip
    assert not got.instrumental
    assert got.plain.splitlines()[:5] == [
        "Amazing grace, how sweet the sound", "That saved a wretch like me",
        "I once was lost, but now I am found", "Was blind, but now I see", ""]  # fmt: skip
    assert got.timed.startswith("[00:00.78] Amazing grace") and got.timed.endswith("[04:02.47]")


def test_lyrics_in_crlf_and_a_length_as_a_fraction_read_as_lrclib_means_them():
    def change(record):
        record["plainLyrics"] = record["plainLyrics"].replace("\n", "\r\n")
        record["duration"] = 245.83

    c, _net = client(("", varied("lrclib/get", change)))
    got = lrclib.get(c, "Judy Collins", "Amazing Grace", ALBUM, 246).value
    assert got.plain.splitlines()[0] == "Amazing grace, how sweet the sound"
    assert "\r" not in got.plain and got.length == 245.83


def test_a_song_it_hasnt_is_nothing_found():
    c, _net = client(("", recorded("lrclib/get-404", 404)))
    got = lrclib.get(c, "Nobody Qwzx", "Zqxv Nothing Here", "", 200)
    assert got.failure.kind == http.NOT_FOUND and got.failure.text == "lrclib.net found nothing."
    assert "album_name" not in lrclib.get_request("A", "B", " ", 1).url  # no album: left out


def test_search_lists_near_matches_timed_plain_and_instrumental():
    c, net = client(("", recorded("lrclib/search")))
    plain, timed, _other = lrclib.search(c, "Judy Collins", "Amazing Grace", "").value
    assert net.urls == [
        "https://lrclib.net/api/search?artist_name=Judy+Collins&track_name=Amazing+Grace"
    ]
    assert plain.timed == "" and plain.plain and plain.album == "Golden Legends: Judy Collins"
    assert timed.timed and timed.plain and timed.length == 225.0

    def change(records):
        records[0]["albumName"] = None  # a plain record with no album
        records[1].update({"instrumental": True, "plainLyrics": None, "syncedLyrics": None,
                           "duration": "233"})  # fmt: skip
        records[2]["id"] = None
        records.append("not a record")

    c, _net = client(("", varied("lrclib/search", change)))
    plain, instrumental = lrclib.search(c, "Judy Collins", "Amazing Grace", "").value
    assert plain.album == "" and plain.plain
    assert instrumental.instrumental and instrumental.plain == instrumental.timed == ""
    assert instrumental.length == 233.0


def test_a_search_that_finds_nothing_and_answers_that_arent_its_own():
    c, _net = client(("", http.Answer(200, b"[]")))
    assert lrclib.search(c, "A", "B", "").failure.kind == http.NOT_FOUND
    for body in (b'{"code": 400}', b"<html>", b'"text"'):
        c, _net = client(("", http.Answer(200, body)))
        assert lrclib.search(c, "A", "B", "").failure.kind == http.BROKEN
        assert lrclib.get(c, "A", "B", "", 1).failure.kind == http.BROKEN
