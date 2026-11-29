"""The Cover Art Archive (src/musikata_core/online/coverart.py; R16.1, R16.3, R16.7, A7.5): a
release's list of images and an image fetched, played back through the client from recorded
answers (A7.8), in the shapes the archive writes (testing.md, "Shapes").

Why: Find online (R16.4) stands on these; an address in the list is fetched only when it is the
archive's own, over HTTPS, so nothing goes to a host R16.1 doesn't name.

The recorded answers (tests/data/online/coverart/) are the archive's own, recorded on 2026-11-28
and 29 with MusiKata's User-Agent (A7.2), one request at a time, each through the archive's
redirect to archive.org's download hosts: `images.json`,
https://coverartarchive.org/release/9dce399d-3ec7-34a4-97d0-b4bac54e5f08 (Nevermind's 1996 CD:
seven images, ids as numbers, `http://` addresses, thumbnails at 250, 500 and 1200 beside the older
`small` and `large`, its front cover first, a back cover typed Back and Spine, and a booklet's page
typed Front and Booklet beside it, which `front` says isn't the front cover); `images-older.json`,
the same for fc0a0afa-f96d-400f-8dc7-a802cd177f59 (the Open Goldberg Variations: an image whose id
is text and whose copies are only the older `small` and `large`); `front-500.jpg`, that image's
500-pixel copy (https://coverartarchive.org/release/fc0a0afa-f96d-400f-8dc7-a802cd177f59/
9935180443-500.jpg), a recording and score its makers gave to the public domain; and
`none-404.html`, the archive's `404` in HTML for c90d42c7-a19b-4908-9f8f-ac27e1d62929, a release it
has nothing for. The shapes the archive can give but these don't show (`front` null, types null or
holding what isn't text, addresses on another host, a list of no images) are made from them in the
tests (`varied`)."""

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import coverart, http

FOUND = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"
OLDER = "fc0a0afa-f96d-400f-8dc7-a802cd177f59"
ARCHIVE = f"https://coverartarchive.org/release/{FOUND}"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_a_releases_images_are_listed_front_covers_first_with_their_sizes():
    c, net = client(("", recorded("coverart/images")))
    found = coverart.images(c, FOUND).value
    assert net.urls == [ARCHIVE]
    front, back, *rest = found
    assert (front.id, front.front, front.types) == ("4286473684", True, ("Front",))
    assert front.at(500) == f"http://coverartarchive.org/release/{FOUND}/4286473684-500.jpg"
    assert front.at(600).endswith("/4286473684-1200.jpg")
    assert front.at(2000) == front.original
    assert front.original == f"http://coverartarchive.org/release/{FOUND}/4286473684.jpg"
    assert (back.id, back.front, back.types) == ("4286514208", False, ("Back", "Spine"))
    assert sorted(back.copies) == [250, 500, 1200]
    # a booklet's page typed Front, which `front` says isn't the front cover
    booklet = next(i for i in rest if i.id == "4286530109")
    assert booklet.types == ("Front", "Booklet") and not booklet.front
    assert [i.front for i in found] == [True] + [False] * 6


def test_an_older_answer_and_addresses_elsewhere_read_what_they_can():
    c, _net = client(("", recorded("coverart/images-older")))
    (front,) = coverart.images(c, OLDER).value
    assert front.id == "9935180443" and front.front  # an id as text
    assert sorted(front.copies) == [250, 500] and front.at(1200) == front.original

    def change(answer):
        image = answer["images"][0]
        image["front"] = None  # none said: its type says so
        medium = dict(image, front=None, types=["Medium", 7, None], id=4242)
        medium["thumbnails"] = {"large": "https://example.org/1-500.jpg", "huge": image["image"]}
        answer["images"].append(medium)
        answer["images"].append(dict(image, types=None, image="https://example.org/2.jpg"))

    c, _net = client(("", varied("coverart/images-older", change)))
    front, medium = coverart.images(c, OLDER).value
    assert front.front and medium.types == ("Medium",) and not medium.front
    assert medium.id == "4242" and medium.copies == {}  # a copy elsewhere, a name it doesn't know


def test_an_image_is_fetched_over_https_from_the_archive_only():
    jpeg = recorded("coverart/front-500.jpg").body
    c, net = client(("", http.Answer(200, jpeg)))
    got = coverart.image(c, f"http://coverartarchive.org/release/{OLDER}/9935180443-500.jpg")
    assert got.value == jpeg and jpeg[:2] == b"\xff\xd8"
    assert net.urls == [f"https://coverartarchive.org/release/{OLDER}/9935180443-500.jpg"]
    assert net.calls[0][1]["Accept"] == "image/*"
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
