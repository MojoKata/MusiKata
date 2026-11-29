"""Lyrics found online (src/musikata_core/online/lyrics.py; R17.4, R16.2, R16.3, R16.7, A7.6):
LRCLIB's `get` first and its `search` when that has nothing, what was found listed timed first, an
instrumental said as such and saved as a mark, R16.2's question and what is sent; played back
through the client from the recorded answers (A7.8).

The recorded answers (tests/data/online/lrclib/) are LRCLIB's own, recorded with MusiKata's
User-Agent (A7.2), one request at a time, of works in the public domain so no copyrighted lyrics
are committed (R16.10): `get.json`, `get-404.json` and `search.json` of Amazing Grace, recorded
on 2026-11-28 (see test_online_lrclib.py); and `get-instrumental.json`, recorded on 2026-11-28
for this file: https://lrclib.net/api/get?artist_name=Claude+Debussy&track_name=Clair+de+Lune&
album_name=Claude+Debussy+Plays+His+Own+Works&duration=216, Debussy's piano piece, a record LRCLIB
marks instrumental, with no lyrics at all (`plainLyrics` and `syncedLyrics` null). Shapes the
recordings don't show (testing.md, "Shapes": a record holding nothing, the same text twice, plain
lyrics in LRC form, timed lyrics that only say "Instrumental", lengths near and far) are made from
them (`varied`, `record`).

Why: Find online… and an album's Find lyrics stand on these. An instrumental saved as empty
lyrics would read as none and be looked up again; a near match listed before the exact song, or a
failure of the network taken for nothing found, would mislead."""

from dataclasses import replace

import pytest
from fakes import FakeClock, FakeSleep, Recorded, recorded, varied
from hypothesis import given
from hypothesis import strategies as st

from musikata_core import lyrics as core
from musikata_core.online import http, lrclib
from musikata_core.online import lyrics as found
from musikata_core.settings import Online

ALBUM = "Colors of the Day: The Best of Judy Collins"
GRACE = found.Asked("Judy Collins", "Amazing Grace", ALBUM, 245.8)
CLAIR = found.Asked("Claude Debussy", "Clair de Lune", "Claude Debussy Plays His Own Works", 216)
GET = "lrclib.net/api/get?"
SEARCH = "lrclib.net/api/search?"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def record(n, timed="", plain="", instrumental=False, length=200.0):
    return lrclib.Lyrics(str(n), f"Song {n}", "A", "B", length, instrumental, plain, timed)


def test_get_finds_the_exact_song_and_nothing_else_is_asked():
    c, net = client((GET, recorded("lrclib/get")))
    (version,) = found.find(c, GRACE).value
    assert [u.split("?")[0] for u in net.urls] == ["https://lrclib.net/api/get"]
    assert version.kind == found.TIMED and version.text.startswith("[00:00.78] Amazing grace")
    assert version.first == ("Amazing grace, how sweet the sound", "That saved a wretch like me")
    assert version.tip == "Timed lyrics: each line followed as the song plays"
    assert version.found.album == ALBUM and version.found.length == 246.0


def test_a_song_get_hasnt_is_searched_for_and_listed_timed_first():
    """A7.6: `get` first, `search` when it has nothing; the search's plain record (its first)
    after its two timed ones."""
    c, net = client((GET, recorded("lrclib/get-404", 404)), (SEARCH, recorded("lrclib/search")))
    versions = found.find(c, GRACE).value
    assert [u.split("?")[0].rsplit("/", 1)[1] for u in net.urls] == ["get", "search"]
    assert "album_name=Colors" in net.urls[1]
    assert [v.kind for v in versions] == [found.TIMED, found.TIMED, found.PLAIN]
    assert versions[2].found.album == "Golden Legends: Judy Collins" and versions[2].first == (
        "Amazing grace, how sweet the sound", "That saved a wretch like me")  # fmt: skip


def test_an_instrumental_is_said_so_and_saved_as_a_mark_never_as_empty_lyrics():
    """R17.2, LRCLIB's instrumental flag: a mark R17.2 shows as "Instrumental", which is lyrics,
    so the song isn't looked up again as one with none."""
    c, _net = client((GET, recorded("lrclib/get-instrumental")))
    (version,) = found.find(c, CLAIR).value
    assert version.kind == found.INSTRUMENTAL and version.first == ()
    assert version.found.instrumental and version.found.plain == version.found.timed == ""
    assert version.text == found.MARK
    marked = core.parse(version.text)
    assert marked.instrumental and not marked.empty
    assert version.tip == "LRCLIB marks this song instrumental: it has no words"


def test_nothing_found_says_so_by_the_song():
    c, _net = client((GET, recorded("lrclib/get-404", 404)), (SEARCH, http.Answer(200, b"[]")))
    got = found.find(c, GRACE)
    assert got.failure.kind == http.NOT_FOUND
    assert got.failure.text == "No lyrics found for Amazing Grace by Judy Collins"
    assert found.no_lyrics(found.Asked("", "")) == "No lyrics found for this song"

    def nothing(records):
        for r in records:
            r.update(plainLyrics=None, syncedLyrics=None)

    c, _net = client((GET, recorded("lrclib/get-404", 404)), (SEARCH, varied("lrclib/search",
                                                                             nothing)))  # fmt: skip
    assert found.find(c, GRACE).failure.text == "No lyrics found for Amazing Grace by Judy Collins"


def test_a_failure_of_the_network_is_said_in_r16_7s_words_and_nothing_more_is_asked():
    c, net = client((GET, OSError("unreachable")))
    got = found.find(c, GRACE)
    assert got.failure.kind == http.OFFLINE and len(net.urls) == 1
    assert got.failure.text == "Couldn't reach lrclib.net. Check the connection and try again."
    c, net = client((GET, http.Answer(200, b"<html>")), (SEARCH, http.Answer(503, b"")))
    got = found.find(c, GRACE)  # a broken get is searched for; a search that stays busy says so
    assert got.failure.kind == http.NO_ANSWER and net.urls[1].startswith("https://lrclib.net/api/s")
    cancel = http.Cancel()
    cancel.set()
    assert found.find(client()[0], GRACE, cancel).failure.kind == http.CANCELLED


def test_without_a_length_only_search_is_asked_and_without_a_title_nothing_is():
    c, net = client((SEARCH, recorded("lrclib/search")))
    assert len(found.find(c, replace(GRACE, length=None)).value) == 3
    assert [u.split("?")[0] for u in net.urls] == ["https://lrclib.net/api/search"]
    c, net = client()
    got = found.find(c, found.Asked("Judy Collins", "  ", "", 200))
    assert got.failure.text == "This song has no title to look up" and net.urls == []


def test_versions_are_listed_timed_plain_instrumental_nearest_first_and_each_text_once():
    """R17.4's order, and the shapes of what LRCLIB gives: a record holding nothing passed by,
    the same text listed once, plain lyrics in LRC form timed (R17.1), timed lyrics that only
    say "Instrumental" an instrumental, CRLF read as LF."""
    timed = "[00:01.00]one\r\n[00:02.00]two\r\n[00:03.00]three"
    records = [
        record(1, plain="far\nplain", length=400),
        record(2, plain="near\nplain", length=201),
        record(3),  # nothing at all
        record(4, instrumental=True, plain="ignored"),
        record(5, timed=timed, plain="one"),
        record(6, timed=timed, length=199),  # the same text again
        record(7, plain="[00:05.00]lrc in the plain field"),
        record(8, timed="[00:01.00][Instrumental]"),
        record(9, timed="[00:01.00]", plain="only plain\nwords"),
    ]
    versions = found.ordered(records, 200.0)
    assert [(v.found.id, v.kind) for v in versions] == [
        ("5", found.TIMED), ("7", found.TIMED), ("2", found.PLAIN), ("9", found.PLAIN),
        ("1", found.PLAIN), ("4", found.INSTRUMENTAL),  # 8's mark is 4's text: listed once
    ]  # fmt: skip
    assert found.version_of(records[7]).kind == found.INSTRUMENTAL
    assert versions[0].text == "[00:01.00]one\n[00:02.00]two\n[00:03.00]three"
    assert versions[0].first == ("one", "two") and versions[3].first == ("only plain", "words")
    assert [v.found.id for v in found.ordered(records)][:3] == ["5", "7", "1"]  # length unknown
    assert found.ordered([]) == []


@pytest.mark.slow
@given(st.text(max_size=80), st.text(max_size=80), st.booleans())
def test_any_record_is_a_version_with_text_or_none_and_never_raises(timed, plain, instrumental):
    version = found.version_of(record(1, timed, plain, instrumental))
    assert version is None or (version.text and version.kind in found.TIPS)
    if version is not None and version.kind != found.INSTRUMENTAL:
        assert not core.parse(version.text).empty


def test_r16_2s_question_names_lrclib_and_what_is_sent():
    off = found.question(Online())
    assert off is not None and off.allow
    assert off.text == (
        "Online lookups are off. Finding lyrics sends the artist, title, album and length to "
        "lrclib.net; nothing else."
    )
    on = Online(allowed=True)
    assert found.question(on) is None
    assert found.question(replace(on, services={"lrclib": False})).text == (
        "Lookups from lrclib.net are off in Settings."
    )
    assert found.question(replace(on, services={"musicbrainz": False})) is None
    assert found.SENT == "Sent: the artist, title, album and length to lrclib.net"
