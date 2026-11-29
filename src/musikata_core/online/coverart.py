"""The Cover Art Archive (R16.1, A7.5): a release's list of images, and an image fetched. All it is
sent is what R16.1 says: the MusicBrainz id of a release (an image's address holds only that and
the image's own number).

The list gives each image's types ("Front", "Back", …) and its copies at 250, 500 and 1200 pixels
beside the original, in the shapes the archive writes: the older `small` and `large` beside the
sizes or alone, an id as a number or as text, `http://` addresses (fetched over HTTPS all the
same, A7.1), fields missing or `null`, images typed Front beside the one `front` names. An address
that isn't the archive's own is never fetched. The archive answers through a redirect to
archive.org's download hosts (`*.us.archive.org`, `*.ca.archive.org`), followed over HTTPS only
(http._HttpsOnly)."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field

from musikata_core.online import http
from musikata_core.online.musicbrainz import is_mbid

SERVICE = "coverartarchive"
HOST = http.HOSTS[SERVICE]
SIZES = (250, 500, 1200)  # A7.5: the copies the archive keeps besides the original
OLDER = {"small": 250, "large": 500}  # the names its older answers give two of them
# an image's path on the archive: the release's id, then the image's number and size, if any
IMAGE_PATH = re.compile(
    r"/release/(?P<release>[0-9a-f-]{36})/(?P<name>[0-9]+(?:-(?:250|500|1200))?\.[a-z]{3,4})"
)


@dataclass(frozen=True)
class Image:
    """An image of a release: its id, whether it is the front cover, its types, the original's
    address and the copies' by their size in pixels (SIZES)."""

    id: str
    front: bool
    types: tuple[str, ...]
    original: str
    copies: dict[int, str] = field(default_factory=dict)

    def at(self, size: int) -> str:
        """The address of the copy `size` pixels wide, else the nearest larger one, else the
        original (A7.5: candidates at 500, the chosen one at its full size)."""
        larger = sorted(s for s in self.copies if s >= size)
        return self.copies[larger[0]] if larger else self.original


def images_request(release_id: str) -> http.Request:
    """The list of the images of the release `release_id` (A7.5)."""
    return http.Request(SERVICE, "/release/" + urllib.parse.quote(release_id, safe=""))


def image_request(address: str) -> http.Request | None:
    """The request for an image the list named, over HTTPS to the archive, or None when the
    address isn't one of the archive's images (it is never fetched)."""
    parts = urllib.parse.urlsplit(address)
    if (
        parts.scheme not in ("http", "https")
        or parts.hostname != HOST
        or parts.port is not None
        or parts.query
        or parts.username
        or not IMAGE_PATH.fullmatch(parts.path)
    ):
        return None
    return http.Request(SERVICE, parts.path, image=True)


def _image(value: dict[str, object]) -> Image | None:
    original = http.text(value, "image")
    if image_request(original) is None:
        return None
    thumbs = http.group(value, "thumbnails")
    copies: dict[int, str] = {}
    for key in thumbs:
        size = OLDER.get(key) or (int(key) if key.isdigit() else 0)
        address = http.text(thumbs, key)
        if size and image_request(address) is not None and (key.isdigit() or size not in copies):
            copies[size] = address
    given = value.get("types")
    named = tuple(t.strip() for t in given if isinstance(t, str) and t.strip()) if isinstance(
        given, list) else ()  # fmt: skip
    # `front` marks the release's one front cover; other images typed Front are other fronts (a
    # booklet's page, another edition's sleeve), and only an answer without it is read by type
    given_front = value.get("front")
    front = given_front if isinstance(given_front, bool) else "Front" in named
    return Image(http.text(value, "id"), front, named, original, copies)


def parse_images(body: bytes) -> list[Image]:
    """The images of the release, its front covers first, as the archive lists them; Unreadable
    when the answer isn't a list of images."""
    answer = http.json_of(body)
    if not isinstance(answer, dict) or not isinstance(answer.get("images"), list):
        raise http.Unreadable("no images in the answer")
    found = [i for i in (_image(x) for x in http.items(answer, "images")) if i is not None]
    return sorted(found, key=lambda i: not i.front)


def images(
    client: http.Client, release_id: str, cancel: http.Cancel | None = None
) -> http.Result[list[Image]]:
    """The images of the release `release_id`, front covers first, or why there are none
    (R16.7: a release with none is nothing found)."""
    if not is_mbid(release_id):
        return http.failed(http.NOT_FOUND, HOST, detail=f"{release_id!r} isn't a release's id")
    got = http.parsed(client.get(images_request(release_id), cancel), parse_images, HOST)
    if got.failure is None and not got.value:
        return http.failed(http.NOT_FOUND, HOST)
    return got


def image(
    client: http.Client, address: str, cancel: http.Cancel | None = None
) -> http.Result[bytes]:
    """The bytes of the image at `address` (one the list named), or why it can't be had."""
    request = image_request(address)
    if request is None:
        return http.failed(http.REFUSED, HOST, detail=f"{address!r} isn't the archive's")
    got = client.get(request, cancel)
    if got.failure is None and not got.value:
        return http.failed(http.BROKEN, HOST, detail="an empty image")
    return got
