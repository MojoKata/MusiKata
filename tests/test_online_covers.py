"""Covers found online (src/musikata_core/online/covers.py; R16.4, R16.4.1, R16.2, R16.3, R16.7,
A7.4, A7.5): the releases of an album found and scored best first, a release's front cover, an
album's best cover at its full size, R16.2's question and what is sent; played back through the
client from the recorded answers (A7.8): MusicBrainz's own search for Nevermind and its 1996 CD
with its recordings (see test_online_musicbrainz.py), the Cover Art Archive's own image list of that
CD (see test_online_coverart.py), and an image's bytes.

Why: Find online… and Find covers online stand on these. A release that can't be fetched must not
end the lookup, a failure of the network must, and nothing may be sent that R16.1 doesn't name."""

from dataclasses import replace

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import covers, http, match, musicbrainz
from musikata_core.settings import Online

FOUND = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"  # the recorded release, the search's second
TWO_CDS = "af67f638-b9ff-4b76-9135-f9588ccdd281"  # the search's fifth: the 2021 edition on 2 CDs
RELEASE = musicbrainz.parse_release(recorded("musicbrainz/release").body)
ASKED = covers.Asked("Nirvana", "Nevermind", tuple(match.Song(t.title, t.length)
                                                    for t in RELEASE.tracks))  # fmt: skip
JPEG = b"\xff\xd8\xff\xe0 a jpeg's bytes"
SEARCH = ("ws/2/release/?", recorded("musicbrainz/search"))
ONE = (f"ws/2/release/{FOUND}", recorded("musicbrainz/release"))
NONE_ELSE = ("ws/2/release/", http.Answer(404, recorded("musicbrainz/404").body))
IMAGES = ("coverartarchive.org/release/", recorded("coverart/images"))


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def deluxe(release):
    """The recorded release as an edition with two more tracks: a Close match."""
    release["id"] = TWO_CDS
    tracks = release["media"][0]["tracks"]
    tracks += [dict(tracks[0], title="Bonus", position=13), dict(tracks[1], title="Extra")]


def test_r16_2s_question_comes_while_lookups_or_a_service_are_off():
    off = covers.question(Online())
    assert off is not None and off.allow
    assert off.text == (
        "Online lookups are off. Finding a cover sends the album artist and title to "
        "musicbrainz.org, and the releases' ids to coverartarchive.org; nothing else."
    )
    on = Online(allowed=True)
    assert covers.question(on) is None
    archive_off = covers.question(replace(on, services={"coverartarchive": False}))
    assert archive_off == covers.Question(
        "Lookups from coverartarchive.org are off in Settings.", False
    )
    both = covers.question(replace(on, services={"musicbrainz": "no", "coverartarchive": False}))
    assert both.text == "Lookups from musicbrainz.org and coverartarchive.org are off in Settings."
    assert covers.question(replace(on, services={"lrclib": False})) is None  # not one it asks


def test_what_is_sent_is_said_as_r16_3_asks():
    assert covers.SENT == (
        "Sent: the album artist and title to musicbrainz.org; the release's id to "
        "coverartarchive.org"
    )
    assert "musicbrainz.org" in covers.SENT_MANY and "coverartarchive.org" in covers.SENT_MANY


def test_the_releases_found_are_fetched_scored_and_ranked_best_first():
    c, net = client(
        SEARCH, ONE, (f"ws/2/release/{TWO_CDS}", varied("musicbrainz/release", deluxe)), NONE_ELSE
    )
    told = []
    got = covers.releases(c, ASKED, told=told.append).value
    assert [s.release.id for s in got] == [FOUND, TWO_CDS]
    assert [s.score.quality for s in got] == [match.EXACT, match.CLOSE]
    assert got[0].line == "1996 · US · CD"
    assert told[:3] == ["Asking musicbrainz.org…", "Checking release 1 of 10…",
                        "Checking release 2 of 10…"]  # fmt: skip
    assert len(net.urls) == 11  # the search, then each of the ten, one at a time
    assert all(u.startswith("https://musicbrainz.org/ws/2/release/") for u in net.urls)


def test_many_albums_at_once_stop_fetching_at_the_first_exact_match():
    c, net = client(SEARCH, ONE, NONE_ELSE)
    got = covers.releases(c, ASKED, enough=True).value
    assert [s.release.id for s in got] == [FOUND] and len(net.urls) == 3  # search, 1st, 2nd


def test_nothing_found_or_nothing_fetched_says_why_in_r16_7s_words():
    c, _net = client(("", recorded("musicbrainz/search-none")))
    got = covers.releases(c, ASKED)
    assert got.failure.kind == http.NOT_FOUND
    assert got.failure.text == "No release matches Nevermind by Nirvana"
    c, _net = client(SEARCH, NONE_ELSE)
    assert covers.releases(c, ASKED).failure.kind == http.NOT_FOUND  # every release passed by
    c, _net = client(("", OSError("Network is unreachable")))
    got = covers.releases(c, ASKED)
    assert got.failure.text == "Couldn't reach musicbrainz.org. Check the connection and try again."
    c, _net = client(SEARCH, ("ws/2/release/", OSError("Network is unreachable")))
    assert covers.releases(c, ASKED).failure.kind == http.OFFLINE


def test_lookups_off_or_cancelled_send_nothing_more():
    clock = FakeClock()
    net = Recorded(SEARCH, ONE, NONE_ELSE)
    asked = []
    c = http.Client(lambda s: not asked.append(s) and len(asked) < 3, net, None, clock,
                    FakeSleep(clock))  # fmt: skip
    got = covers.releases(c, ASKED)
    assert got.failure.kind == http.OFF and len(net.urls) == 1
    cancel = http.Cancel()
    c, net = client(SEARCH, ONE, NONE_ELSE)
    told = []

    def stop(text):
        told.append(text)
        if len(told) == 2:
            cancel.set()

    got = covers.releases(c, ASKED, cancel, stop)
    assert got.failure.kind == http.CANCELLED and len(net.urls) == 1


def test_a_releases_front_cover_is_found_and_one_with_none_is_nothing_found():
    c, net = client(IMAGES)
    front = covers.front(c, FOUND).value
    assert front.front and front.at(500).endswith("4286473684-500.jpg")
    assert net.urls == [f"https://coverartarchive.org/release/{FOUND}"]
    backs = varied(  # its images but the front cover: a booklet's page typed Front is none
        "coverart/images", lambda a: a.update(images=[i for i in a["images"] if not i["front"]])
    )
    c, _net = client(("", backs))
    assert covers.front(c, FOUND).failure.kind == http.NOT_FOUND
    c, _net = client(("", recorded("coverart/none-404.html", 404)))
    assert covers.front(c, FOUND).failure.kind == http.NOT_FOUND


def test_an_albums_best_cover_is_fetched_at_its_full_size():
    image = ("/4286473684.", http.Answer(200, JPEG))
    c, net = client(SEARCH, ONE, NONE_ELSE, image, IMAGES)
    told = []
    best = covers.best(c, ASKED, told=told.append).value
    assert best.data == JPEG and best.scored.release.id == FOUND and best.image.front
    assert net.urls[-1].endswith("/4286473684.jpg")  # the original, not a copy
    assert told[-1] == "Fetching the cover of Nevermind…"


def test_the_best_match_without_a_cover_passes_to_the_next():
    c, net = client(
        SEARCH, ONE, (f"ws/2/release/{TWO_CDS}", varied("musicbrainz/release", deluxe)),
        NONE_ELSE, ("/4286473684.", http.Answer(200, JPEG)),  # its image, the other's list's
        (f"coverartarchive.org/release/{FOUND}", http.Answer(404, b"none")), IMAGES,
    )  # fmt: skip
    best = covers.best(c, replace(ASKED, songs=ASKED.songs[:11])).value
    assert best.scored.release.id == TWO_CDS and best.scored.score.quality == match.CLOSE
    c, _net = client(SEARCH, ONE, NONE_ELSE, ("coverartarchive.org/", http.Answer(404, b"")))
    got = covers.best(c, ASKED)
    assert got.failure.kind == http.NOT_FOUND
    assert got.failure.text == (
        "No release of Nevermind by Nirvana has a front cover in the Cover Art Archive"
    )
    assert covers.no_cover(replace(ASKED, artist="")) == (
        "No release of Nevermind has a front cover in the Cover Art Archive"
    )


def test_a_failure_of_the_network_ends_the_albums_lookup_and_a_broken_image_passes():
    c, _net = client(SEARCH, ONE, NONE_ELSE, ("coverartarchive.org/", OSError("unreachable")))
    assert covers.best(c, ASKED).failure.kind == http.OFFLINE
    image = ("/4286473684.", OSError("unreachable"))
    c, _net = client(SEARCH, ONE, NONE_ELSE, image, IMAGES)
    assert covers.best(c, ASKED).failure.kind == http.OFFLINE
    empty = ("/4286473684.", http.Answer(200, b""))
    c, _net = client(SEARCH, ONE, NONE_ELSE, empty, IMAGES)
    assert covers.best(c, ASKED).failure.kind == http.NOT_FOUND  # broken, then none left
    c, _net = client(("", OSError("unreachable")))
    assert covers.best(c, ASKED).failure.kind == http.OFFLINE
