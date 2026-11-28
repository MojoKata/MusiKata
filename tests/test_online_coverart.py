"""The Cover Art Archive (src/musikata_core/online/coverart.py; R16.1, R16.3, R16.7, A7.5): a
release's list of images and an image fetched, played back through the client from recorded
answers (A7.8), in the shapes the archive writes (testing.md, "Shapes").

Why: Find online (R16.4) stands on these; an address in the list is fetched only when it is the
archive's own, over HTTPS, so nothing goes to a host R16.1 doesn't name.

The recorded answers (tests/data/online/coverart/): `none-404.html` is the archive's own, recorded
on 2026-11-28 with MusiKata's User-Agent (A7.2), its answer (a `404` in HTML) to
https://coverartarchive.org/release/c90d42c7-a19b-4908-9f8f-ac27e1d62929, a release it has nothing
for. The archive answers a release it has images of by a redirect to archive.org, which refused
every connection from where the answers were recorded, so `images.json` and `images-older.json`
are still written by hand, in the shape of the example answer of the archive's documentation
(https://musicbrainz.org/doc/Cover_Art_Archive/API: `images` with `approved`, `back`, `comment`,
`edit`, `front`, `id`, `image`, `thumbnails` and `types`, and `release`): `images.json`, a back
cover listed before the front, ids as numbers, `http://` and `https://` addresses, thumbnails at
250, 500 and 1200 beside the older `small` and `large`; `images-older.json`, as the archive
answered before its 1200 copies (`small` and `large` alone), an id as text, `front` null, types
null and holding what isn't text, and addresses on another host. A list with no images is made
from `images.json` (`varied`)."""

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import coverart, http

FOUND = "6f1c2a3e-8b4d-4e5f-9a1b-2c3d4e5f6a7b"
OLDER = "9c8b7a6f-5e4d-4c3b-8a2f-1e0d9c8b7a6f"
ARCHIVE = f"https://coverartarchive.org/release/{FOUND}"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_a_releases_images_are_listed_front_covers_first_with_their_sizes():
    c, net = client(("", recorded("coverart/images")))
    front, back = coverart.images(c, FOUND).value
    assert net.urls == [ARCHIVE]
    assert (front.id, front.front, front.types) == ("27182818284", True, ("Front", "Booklet"))
    assert front.at(500) == f"{ARCHIVE}/27182818284-500.jpg"
    assert front.at(600) == f"{ARCHIVE}/27182818284-1200.jpg"
    assert front.at(2000) == front.original == f"{ARCHIVE}/27182818284.jpg"
    assert (back.id, back.front, back.types) == ("31415926535", False, ("Back",))
    assert sorted(back.copies) == [250, 500, 1200]
    assert back.copies[500] == f"http://coverartarchive.org/release/{FOUND}/31415926535-500.jpg"


def test_an_older_answer_and_addresses_elsewhere_read_what_they_can():
    c, _net = client(("", recorded("coverart/images-older")))
    front, medium = coverart.images(c, OLDER).value
    assert front.id == "4242424242" and front.front  # front null, but its type says so
    assert sorted(front.copies) == [250, 500] and front.at(1200) == front.original
    assert medium.types == ("Medium",) and not medium.front
    assert medium.copies == {}  # a copy elsewhere, and one under a name it doesn't know


def test_an_image_is_fetched_over_https_from_the_archive_only():
    c, net = client(("", http.Answer(200, b"\xff\xd8jpeg")))
    got = coverart.image(c, f"http://coverartarchive.org/release/{FOUND}/27182818284-500.jpg")
    assert got.value == b"\xff\xd8jpeg"
    assert net.urls == [f"{ARCHIVE}/27182818284-500.jpg"] and net.calls[0][1]["Accept"] == "image/*"
    for elsewhere in (
        "https://example.org/release/x/1.jpg",
        f"https://coverartarchive.org.example.org/release/{FOUND}/1.jpg",
        f"https://coverartarchive.org:8443/release/{FOUND}/1.jpg",
        f"https://user@coverartarchive.org/release/{FOUND}/1.jpg",
        f"https://coverartarchive.org/release/{FOUND}/1.jpg?who=me",
        f"https://coverartarchive.org/release/{FOUND}/../../etc/1.jpg",
        f"ftp://coverartarchive.org/release/{FOUND}/1.jpg",
        "",
    ):
        assert coverart.image(c, elsewhere).failure.kind == http.REFUSED, elsewhere
    assert len(net.calls) == 1


def test_a_release_with_no_images_or_unknown_is_nothing_found_and_an_empty_image_broken():
    c, _net = client(("", varied("coverart/images", lambda a: a.update(images=[]))))
    assert coverart.images(c, FOUND).failure.kind == http.NOT_FOUND
    c, _net = client(("", recorded("coverart/none-404.html", 404)))
    assert coverart.images(c, FOUND).failure.kind == http.NOT_FOUND
    c, net = client(("", http.Answer(200, b"")))
    assert coverart.image(c, f"{ARCHIVE}/1.jpg").failure.kind == http.BROKEN
    assert coverart.images(c, "not an id").failure.kind == http.NOT_FOUND and len(net.calls) == 1
    c, _net = client(("", http.Answer(200, b'{"images": null}')))
    assert coverart.images(c, FOUND).failure.kind == http.BROKEN
