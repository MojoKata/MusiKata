"""AcoustID (src/musikata_core/online/acoustid.py; R16.1, R16.6, R16.7, A7.3): a fingerprint's
lookup, played back through the client from recorded answers (A7.8), in the shapes AcoustID gives
them (testing.md, "Shapes"); MusiKata's application key, read at each lookup; and a lookup in a
build whose key is emptied failing at once with a message, sending nothing.

Why: Identify by sound (R16.6) stands on this; a result naming no recording is "Not recognised",
never a guess, and AcoustID's own errors must say why rather than crash.

The recorded answers (tests/data/online/acoustid/) are AcoustID's own, recorded on 2026-11-29 with
MusiKata's User-Agent (A7.2) and its key (acoustid.APPLICATION_KEY), each a request of
`lookup_request`, with `meta=recordings releasegroups releases compress`: `lookup.json`, the lookup
of `fpcalc-variatio1.json`, the fingerprint and length fpcalc 1.6.2 (build/fpcalc/, as
fingerprint.command asks it) made of Variatio 1 of the Open Goldberg Variations (Kimiko Ishizaka,
2012, dedicated to the public domain under CC0; archive.org's OpenGoldbergVariations, its FLAC): one
result of one recording, its length as a fraction, two albums with their artists (a field MusiKata
doesn't read), five releases dated to the day and by the year alone, one with no country, one with
no title (its album's taken), each with `releaseevents`, `medium_count` and `track_count`;
`lookup-aria.json`, the same for the Aria (`fpcalc-aria.json`, from the item's Ogg Vorbis copy),
on a compilation too (`Other`, secondary type `Compilation`); `lookup-unknown.json`, the lookup of a
fingerprint of 30 seconds of a 440 Hz tone, generated (no result); `error-fingerprint.json`, its
`400` to a fingerprint it can't read (`AQAAAA`, code 3); `error-key.json` and `error-no-key.json`,
its `400`s to the same with a key it doesn't know (`client=a-test-key`, code 4) and with `client=`
empty (code 2). No audio is committed. The shapes AcoustID gives that these don't show (a result
naming no recording, a recording with nothing but its id, a release named under two albums, one
with no id or no date, a result known but naming nothing) are made from them in the tests
(`varied`)."""

import json

from fakes import FakeClock, FakeSleep, Recorded, recorded, varied

from musikata_core.online import acoustid, http

KEY = "a-test-key"
VARIATIO = "59abec89-6a51-4a40-bcf0-bcc4e4eb62c1"  # Variatio 1's recording on MusicBrainz


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def made(name="fpcalc-variatio1"):
    """fpcalc's JSON as recorded: its fingerprint and length."""
    value = json.loads(recorded(f"acoustid/{name}").body)
    return value["fingerprint"], value["duration"]


def odd(answer):
    """Variatio 1's lookup with a result naming no recording before it, a recording with nothing
    but its id after its own, and its second album naming a release of the first again, one with
    no id and one with no date."""
    answer["results"].insert(0, {"score": 0.62, "id": "aa11bb22-cc33-4dd4-8ee5-ff66aa77bb88"})
    recordings = answer["results"][1]["recordings"]
    recordings.append({"id": "0f0f0f0f-1e1e-4d2d-8c3c-4b4b4b4b4b4b"})
    first, second = recordings[0]["releasegroups"]
    second["releases"] += [
        dict(first["releases"][0]),
        {"title": "no id"},
        {"id": "a3b4c5d6-e7f8-4a9b-8c1d-2e3f4a5b6c7d", "title": "Undated"},
    ]


def test_a_fingerprint_is_looked_up_with_its_length_and_the_surest_result_first():
    c, net = client(("", recorded("acoustid/lookup")))
    fingerprint, length = made()
    (sure,) = acoustid.lookup(c, fingerprint, length, key=KEY).value
    assert net.urls == [
        "https://api.acoustid.org/v2/lookup?client=a-test-key&meta=recordings+releasegroups"
        f"+releases+compress&duration=115&fingerprint={fingerprint}&format=json"
    ]  # the fingerprint is base64 for URLs: sent as it is
    assert sure.score == 0.96628016 and sure.id == "9b580e03-b741-46be-9c22-26681ce9cced"
    (named,) = sure.recordings
    assert (named.id, named.title, named.length, named.artists) == (
        VARIATIO, "Goldberg Variations, BWV 988: Variatio 1 a 1 Clav.", 115.0,
        ("Kimiko Douglass-Ishizaka",),
    )  # fmt: skip
    assert [(a.title, a.type) for a in named.albums] == [
        ("Goldberg Variations, BWV 988", "Album"), ("Open Goldberg Variations", "Album"),
    ]  # fmt: skip
    c, _net = client(("", varied("acoustid/lookup", odd)))
    sure, unsure = acoustid.lookup(c, fingerprint, length, key=KEY).value
    assert sure.score == 0.96628016 and unsure.recordings == ()
    named, bare = sure.recordings
    assert named.id == VARIATIO
    assert (bare.title, bare.length, bare.artists, bare.albums) == ("", None, (), ())
    assert bare.releases == ()


def test_a_recordings_releases_are_read_with_their_albums_types_each_once():
    c, _net = client(("", recorded("acoustid/lookup")))
    named = acoustid.lookup(c, *made(), key=KEY).value[0].recordings[0]
    r = acoustid.Release
    goldberg = (
        r("3c53507c-8a62-4c00-933f-d5bfda475b02", "Open Goldberg Variations", "2012-05-28", "XW",
          "Album"),
        r("fc0a0afa-f96d-400f-8dc7-a802cd177f59", "Open Goldberg Variations", "2012-06-17", "XW",
          "Album"),
        r("d86d3987-6d1d-42cb-9c1c-bbc0ac51f7db",
          "J.S. Bach: Goldberg Variations, BWV 988 (The Open Goldberg Variations)", "2012-05-28",
          "", "Album"),
        r("b4154729-0b32-46d9-ba8f-04c337999102",
          "J.S. Bach: \u201cOpen\u201d Goldberg Variations, BWV 988 (Piano)", "2012-05-28", "XW",
          "Album"),
        r("2af1d3aa-699a-44b5-b505-9573a1ad5878", "Open Goldberg Variations", "2012", "DE",
          "Album"),  # no title of its own: its album's
    )  # fmt: skip
    assert named.releases == goldberg
    c, _net = client(("", varied("acoustid/lookup", odd)))
    named = acoustid.lookup(c, *made(), key=KEY).value[0].recordings[0]
    assert named.releases == (
        *goldberg,
        r("a3b4c5d6-e7f8-4a9b-8c1d-2e3f4a5b6c7d", "Undated", "", "", "Album"),
    )  # each once, and none with no id
    c, _net = client(("", recorded("acoustid/lookup-aria")))
    aria = acoustid.lookup(c, *made("fpcalc-aria"), key=KEY).value[0].recordings[0]
    assert aria.albums[-1] == acoustid.Album(
        "11c0fbd4-9e60-4180-b232-8a6886771a4c", "Best of Breitband, Volume 5", "Other"
    )
    assert aria.releases[-1] == r("39dd4c48-f75b-49ea-84e7-2065e13c6268",
                                  "Best of Breitband, Vol. 5", "2012", "DE", "Other",
                                  ("Compilation",))  # fmt: skip


def test_a_releases_date_is_written_as_musicbrainz_writes_it():
    assert acoustid.date_of({"year": 2003, "month": 5, "day": 1}) == "2003-05-01"
    assert acoustid.date_of({"year": 2003, "month": 5}) == "2003-05"
    assert acoustid.date_of({"year": "2003", "day": 1}) == "2003"  # no month: the year alone
    assert acoustid.date_of({"month": 5}) == acoustid.date_of(None) == ""
    assert acoustid.date_of({"year": 2003.5}) == acoustid.date_of({"year": True}) == ""
    assert acoustid.date_of(" 2003-05 ") == "2003-05"


def test_a_fingerprint_it_cant_name_is_not_recognised():
    c, _net = client(("", recorded("acoustid/lookup-unknown")))
    assert acoustid.lookup(c, "AQAD", 30, key=KEY).failure.kind == http.NOT_FOUND
    known = varied("acoustid/lookup-unknown", lambda v: v["results"].append(
        {"score": 0.71, "id": "cc33dd44-ee55-4ff6-8aa7-bb88cc99dd00"}))  # fmt: skip
    c, _net = client(("", known))  # a fingerprint it knows, linked to no recording
    assert acoustid.lookup(c, "AQAD", 30, key=KEY).failure.kind == http.NOT_FOUND


def test_without_the_application_key_nothing_is_sent_and_it_says_why(monkeypatch):
    assert acoustid.APPLICATION_KEY  # MusiKata's own (A7.3); a build may empty it
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")
    c, net = client(("", recorded("acoustid/lookup")))
    got = acoustid.lookup(c, "AQAD", 200)
    assert got.failure.kind == http.NO_KEY and net.calls == []
    assert got.failure.text == "This MusiKata has no key for api.acoustid.org, so it can't ask it."


def test_the_key_set_in_its_one_constant_is_read_at_each_lookup(monkeypatch):
    """MusiKata's key, in APPLICATION_KEY, is what lookups send; whatever the constant holds is
    read at each lookup, with no other change."""
    c, net = client(("", recorded("acoustid/lookup")))
    assert acoustid.lookup(c, *made()).ok
    assert f"client={acoustid.APPLICATION_KEY}&" in net.urls[0]
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "the-key")
    c, net = client(("", recorded("acoustid/lookup")))
    assert acoustid.lookup(c, "AQAD", 200).ok
    assert "client=the-key&" in net.urls[0]
    assert "client=the-key&" in acoustid.lookup_request("AQAD", 200).url


def test_its_own_error_says_why_beside_a_400_or_a_200(caplog):
    c, _net = client(("", recorded("acoustid/error-fingerprint", 400)))
    got = acoustid.lookup(c, "AQAAAA", 30)  # MusiKata's key, a fingerprint it can't read
    assert got.failure.kind == http.REFUSED
    assert got.failure.detail == "AcoustID's error 3: invalid fingerprint"
    c, _net = client(("", recorded("acoustid/error-key", 400)))
    got = acoustid.lookup(c, "AQAD", 200, key="wrong")
    assert got.failure.kind == http.REFUSED and "invalid API key" in got.failure.detail
    c, _net = client(("", recorded("acoustid/error-key")))
    got = acoustid.lookup(c, "AQAD", 200, key="wrong")
    assert got.failure.kind == http.REFUSED and "error 4" in got.failure.detail
    c, _net = client(("", recorded("acoustid/error-no-key", 400)))
    got = acoustid.lookup(c, "AQAD", 200, key=KEY)
    assert got.failure.kind == http.REFUSED and "missing required parameter" in got.failure.detail
    c, _net = client(("", http.Answer(400, b"<html>bad request</html>")))
    got = acoustid.lookup(c, "AQAD", 200, key=KEY)
    assert got.failure.kind == http.REFUSED and "without its own error" in got.failure.detail
    c, _net = client(("", http.Answer(400, b'{"status": "ok", "results": []}')))
    assert acoustid.lookup(c, "AQAD", 200, key=KEY).failure.kind == http.REFUSED


def test_an_answer_that_isnt_a_lookups_is_broken_and_a_failure_passes_through():
    for body in (b'{"status": "weird"}', b"[]", b"no"):
        c, _net = client(("", http.Answer(200, body)))
        assert acoustid.lookup(c, "AQAD", 200, key=KEY).failure.kind == http.BROKEN
    c, _net = client(("", http.Answer(503, b"")))
    c = http.Client(lambda s: False, _net)
    assert acoustid.lookup(c, "AQAD", 200, key=KEY).failure.kind == http.OFF
