"""What is sent, and what never is (R16.1, R16.3, R16.2, A7.2, A7.8): every request each service
module can make, checked against an allow-list of the fields R16.1's table says it sends; and
nothing at all requested while lookups are off, through the client as the app makes it, with the
network's own calls watched.

Why: R16.3 promises that only what a lookup needs is sent, and nothing about the user; R16.2 that
nothing goes out while Allow online lookups is off. A field added to a request, or a request made
before the gate, would break either without a test of its own noticing. The allow-list is this
file's, not the modules', so widening what is sent takes a change here."""

import inspect
import socket
import urllib.parse

import pytest

from musikata_core import __version__, update
from musikata_core.online import acoustid, coverart, http, lrclib, musicbrainz

ID = "6f1c2a3e-8b4d-4e5f-9a1b-2c3d4e5f6a7b"
# R16.1's fields, given as values no constant holds, so each is found where it goes
GIVEN = {
    "album artist": "ALBUMARTIST",
    "album": "ALBUMTITLE",
    "artist": "SONGARTIST",
    "title": "SONGTITLE",
    "release": ID,
    "fingerprint": "FINGERPRINT",
    "key": "APPKEY",
}
# each request a module can make: the builder, its arguments, and the one URL R16.1 allows, its
# fields' places in braces; a length goes as whole seconds
ALLOWED = {
    "musicbrainz.search_request": (
        musicbrainz.search_request, (GIVEN["album artist"], GIVEN["album"]),
        "https://musicbrainz.org/ws/2/release/?query=release:\"{album}\" AND artist:\"{album "
        "artist}\"&limit=10&fmt=json",
    ),
    "musicbrainz.release_request": (
        musicbrainz.release_request, (GIVEN["release"],),
        "https://musicbrainz.org/ws/2/release/{release}?inc=recordings artist-credits labels "
        "release-groups genres&fmt=json",
    ),
    "coverart.images_request": (
        coverart.images_request, (GIVEN["release"],),
        "https://coverartarchive.org/release/{release}",
    ),
    "coverart.image_request": (
        coverart.image_request, (f"http://coverartarchive.org/release/{ID}/1234-500.jpg",),
        "https://coverartarchive.org/release/{release}/1234-500.jpg",
    ),
    "lrclib.get_request": (
        lrclib.get_request, (GIVEN["artist"], GIVEN["title"], GIVEN["album"], 233.4),
        "https://lrclib.net/api/get?artist_name={artist}&track_name={title}&album_name={album}"
        "&duration=233",
    ),
    "lrclib.search_request": (
        lrclib.search_request, (GIVEN["artist"], GIVEN["title"], GIVEN["album"]),
        "https://lrclib.net/api/search?artist_name={artist}&track_name={title}&album_name={album}",
    ),
    "update.latest_request": (
        update.latest_request, (),
        "https://api.github.com/repos/MojoKata/MusiKata/releases/latest",
    ),
    "update.asset_request": (  # a file of that release, by the id GitHub's answer gave it
        update.asset_request, (764092355,),
        "https://api.github.com/repos/MojoKata/MusiKata/releases/assets/764092355",
    ),
    "acoustid.lookup_request": (
        acoustid.lookup_request, (GIVEN["fingerprint"], 233.4, GIVEN["key"]),
        "https://api.acoustid.org/v2/lookup?client={key}&meta=recordings releasegroups releases"
        " compress&duration=233&fingerprint={fingerprint}&format=json",
    ),
}  # fmt: skip
# the fields of R16.1's table each service may be sent (the release's id, and the key, which
# names the application, A7.3)
FIELDS = {
    "musicbrainz": {"album artist", "album", "release"},
    "coverartarchive": {"release"},
    "lrclib": {"artist", "title", "album"},
    "acoustid": {"fingerprint", "key"},
    "github": set(),  # nothing but the request for MusiKata's latest release (R16.1)
}


def every_request_builder():
    return {
        f"{module.__name__.rpartition('.')[2]}.{name}"
        for module in (musicbrainz, coverart, lrclib, acoustid, update)
        for name, fn in inspect.getmembers(module, inspect.isfunction)
        if name.endswith("_request") and fn.__module__ == module.__name__
    }


def test_every_request_a_service_module_can_make_is_on_the_allow_list():
    assert every_request_builder() == set(ALLOWED)


@pytest.mark.parametrize("name", sorted(ALLOWED))
def test_each_request_sends_only_r16_1s_fields_and_musikatas_name(name):
    build, args, allowed = ALLOWED[name]
    request = build(*args)
    assert request.headers == {"User-Agent": http.USER_AGENT, "Accept": request.headers["Accept"]}
    named = f"MusiKata/{__version__} ( https://github.com/MojoKata/MusiKata )"
    assert request.headers["User-Agent"] == named
    url = urllib.parse.unquote_plus(request.url)
    fields = {k for k in GIVEN if "{" + k + "}" in allowed}
    assert fields <= FIELDS[request.service], name
    assert url == allowed.format_map({k: GIVEN[k] for k in fields}), name
    # nothing given that the service mayn't be sent reaches it
    for other in set(GIVEN) - FIELDS[request.service]:
        assert GIVEN[other] not in url or GIVEN[other] == ID


def test_nothing_about_the_user_or_the_computer_is_in_any_request():
    for _build, args, _url in ALLOWED.values():
        request = _build(*args)
        sent = request.url + str(request.headers)
        for private in (socket.gethostname(), "/home/", "C:\\", "Users", "rating", "plays"):
            assert private not in sent


def test_nothing_is_requested_at_all_while_lookups_are_off(monkeypatch):
    """A7.8: the client as the app makes it (the real urllib edge), every lookup of every
    service asked while Allow online lookups is off, and then while it is on but each service's
    own switch is off; the network's own calls are watched, and none is made."""
    made = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: made.append(a) or [])
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: made.append(a))
    monkeypatch.setattr(socket.socket, "connect", lambda self, *a: made.append(a))
    gate = http.Gate()
    c = http.Client(gate)
    image = f"https://coverartarchive.org/release/{ID}/1-500.jpg"

    def ask_everything():
        return [
            musicbrainz.search(c, "Lumen Drift", "Tide Tables"), musicbrainz.release(c, ID),
            coverart.images(c, ID), coverart.image(c, image),
            lrclib.get(c, "Lumen Drift", "Signal Fires", "Tide Tables", 233),
            lrclib.search(c, "Lumen Drift", "Signal Fires", "Tide Tables"),
            acoustid.lookup(c, "AQAD", 233, key="a-key"),
            update.check(c),  # never a lookup's: the lookups' client refuses GitHub
        ]  # fmt: skip

    assert {r.failure.kind for r in ask_everything()} == {http.OFF}
    gate.set(allowed=True, services=dict.fromkeys(http.HOSTS, False))
    assert {r.failure.kind for r in ask_everything()} == {http.OFF}
    assert made == []
