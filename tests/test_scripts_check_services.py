"""scripts/check-services.py, the weekly check of the real services (A7.8), played back here from
recorded answers: every service answering as MusiKata reads it passes; a service unreachable, or
answering in a shape MusiKata can no longer read, fails the run and is named.

Why: the weekly job is the only notice of a changed API before a user's lookup fails; a check that
passes whatever the services answer would give none.

The answers are the services' own, as tests/data/online/ recorded them (each test file of a service
says when and from where): the search the check makes (Nirvana's Nevermind), a release of it, and
AcoustID's answer to the lookup the check makes with MusiKata's key, of Variatio 1 of the Open
Goldberg Variations by the fingerprint fpcalc made of it (see test_online_acoustid.py)."""

import importlib.util
import json
import os

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import http

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "check_services", os.path.join(HERE, "..", "scripts", "check-services.py")
)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

# the first release the recorded search finds, which the check fetches (the recorded release is
# another of the same search's) and whose images it asks for first (the archive has none of it here)
RELEASE = "0fb1bdd3-1443-4569-943f-fc69c6424f99"
SERVICES = (
    ("musicbrainz.org/ws/2/release/?", recorded("musicbrainz/search")),
    (f"musicbrainz.org/ws/2/release/{RELEASE}", recorded("musicbrainz/release")),
    (f"coverartarchive.org/release/{RELEASE}", recorded("coverart/none-404.html", 404)),
    ("coverartarchive.org/release/", recorded("coverart/images")),
    ("lrclib.net/api/search", recorded("lrclib/search")),
    ("lrclib.net/api/get", recorded("lrclib/get")),
    ("api.acoustid.org", recorded("acoustid/lookup")),
)


def run(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    lines = []
    code = check.main(http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), lines.append)
    return code, lines, net


def test_every_service_answering_as_musikata_reads_it_passes():
    code, lines, net = run(*SERVICES)
    assert code == 0, lines
    assert lines == [f"{h}: answers as MusiKata reads it" for h in (
        "musicbrainz.org", "coverartarchive.org", "lrclib.net", "api.acoustid.org")]  # fmt: skip
    assert len({u.split("/")[2] for u in net.urls}) == 4  # one real request or more to each


def test_a_service_unreachable_or_answering_in_another_shape_fails_and_is_named():
    changed = {
        "musicbrainz.org/ws/2/release/?": http.Answer(200, b'{"items": []}'),
        "coverartarchive.org/release/": http.Answer(200, b'{"images": [{"image": "x"}]}'),
        "lrclib.net/api/search": OSError("Network is unreachable"),
        "api.acoustid.org": http.Answer(400, b"<html>Bad request</html>"),
    }
    code, lines, _net = run(*[(t, changed.get(t, a)) for t, a in SERVICES])
    assert code == 1
    assert [line.split(":")[0] for line in lines] == [
        "musicbrainz.org", "coverartarchive.org", "lrclib.net", "api.acoustid.org"]  # fmt: skip
    assert all("answers as MusiKata reads it" not in line for line in lines), lines
    assert "couldn't be read" in lines[0] and "Couldn't reach lrclib.net" in lines[2]
    assert "the lookup failed" in lines[3] and "refused" in lines[3]


def test_each_check_names_what_changed():
    assert check.check_coverart(None, []) == "none of the releases found has images"
    no_front = http.Answer(200, b'{"images": [{"image": "https://coverartarchive.org/release/'
                           + RELEASE.encode() + b'/1.jpg", "front": false}]}')  # fmt: skip
    code, lines, _net = run(*[(t, no_front if "coverart" in t else a) for t, a in SERVICES])
    assert "no front cover at 500 pixels" in lines[1]
    bare = http.Answer(200, b'[{"id": 1, "trackName": "x", "duration": 1}]')
    code, lines, _net = run(*[(t, bare if "search" in t and "lrclib" in t else a)
                              for t, a in SERVICES])  # fmt: skip
    assert "no song with lyrics" in lines[2]
    empty = http.Answer(200, b'{"id": "' + RELEASE.encode() + b'", "media": []}')
    code, lines, _net = run(*[(t, empty if RELEASE in t and "musicbrainz" in t else a)
                              for t, a in SERVICES])  # fmt: skip
    assert "no tracks" in lines[0] and code == 1


def test_acoustid_is_asked_with_musikatas_key_for_a_recording_it_knows(monkeypatch):
    routes = [(t, a) for t, a in SERVICES if "acoustid" not in t]
    code, lines, net = run(*SERVICES)
    made = json.loads(recorded("acoustid/fpcalc-variatio1").body)
    asked = net.urls[-1]
    assert code == 0 and f"client={check.acoustid.APPLICATION_KEY}&" in asked
    assert f"&duration=115&fingerprint={made['fingerprint']}&" in asked
    code, lines, _net = run(*routes, ("api.acoustid.org", recorded("acoustid/lookup-unknown")))
    assert code == 1 and "the lookup failed: api.acoustid.org found nothing" in lines[3]
    weak = varied("acoustid/lookup", lambda v: v["results"][0].update(score=0.3))
    code, lines, _net = run(*routes, ("api.acoustid.org", weak))
    assert code == 1 and lines[3].endswith("the lookup named no recording on a release")
    code, lines, _net = run(*routes, ("api.acoustid.org", recorded("acoustid/error-key", 400)))
    assert code == 1 and "invalid API key" in lines[3]
    monkeypatch.setattr(check.acoustid, "APPLICATION_KEY", "")  # a build whose key is emptied
    code, lines, net = run(*SERVICES)
    assert code == 1 and "no key for api.acoustid.org" in lines[3]
    assert not [u for u in net.urls if "acoustid" in u]
