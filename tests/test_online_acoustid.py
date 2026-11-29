"""AcoustID (src/musikata_core/online/acoustid.py; R16.1, R16.6, R16.7, A7.3): a fingerprint's
lookup, played back through the client from recorded answers (A7.8), in the shapes AcoustID gives
them (testing.md, "Shapes"); and a lookup without MusiKata's application key, which Identify by
sound fills in, failing at once with a message, sending nothing.

Why: Identify by sound (R16.6) stands on this; a result naming no recording is "Not recognised",
never a guess, and AcoustID's own errors must say why rather than crash.

The recorded answers (tests/data/online/acoustid/): `error-key.json` and `error-no-key.json` are
AcoustID's own, recorded on 2026-11-28 with MusiKata's User-Agent (A7.2), its answers (each a
`400`) to https://api.acoustid.org/v2/lookup?client=a-test-key&meta=recordings+releasegroups+
compress&duration=30&fingerprint=AQAAAA&format=json, a key it doesn't know (code 4), and to the
same with `client=` empty (code 2). A lookup that finds something can't be recorded until
MusiKata has its own application key (A7.3, R16.6), so `lookup.json` and `lookup-unknown.json`
are still written by hand, in the shape of the example answer of AcoustID's web service
documentation (https://acoustid.org/webservice: `status`, `results` with `score`, `id` and
`recordings`, each with `duration`, `releasegroups`, `title`, `id` and `artists`; with `releases`
in `meta`, each release group's `releases`, each with `id`, `title`, `country` and `date` as an
object of `year`, `month` and `day`), with the demo library's names: `lookup.json`, a result naming
no recording before a surer one with two recordings, one with nothing but its id, a release group
with a field added, releases dated by a day, a year alone and not at all, one named twice (in two
groups) and one with no id; `lookup-unknown.json`, a fingerprint known but naming nothing."""

from fakes import FakeClock, FakeSleep, Recorded, recorded

from musikata_core.online import acoustid, http

KEY = "a-test-key"


def client(*routes):
    clock = FakeClock()
    net = Recorded(*routes)
    return http.Client(lambda s: True, net, None, clock, FakeSleep(clock)), net


def test_a_fingerprint_is_looked_up_with_its_length_and_the_surest_result_first():
    c, net = client(("", recorded("acoustid/lookup")))
    sure, unsure = acoustid.lookup(c, "AQADtEmUaEkS", 232.7, key=KEY).value
    assert net.urls == [
        "https://api.acoustid.org/v2/lookup?client=a-test-key&meta=recordings+releasegroups"
        "+releases+compress&duration=233&fingerprint=AQADtEmUaEkS&format=json"
    ]
    assert sure.score == 0.987 and unsure.recordings == ()
    named, bare = sure.recordings
    assert (named.title, named.length, named.artists) == (
        "Signal Fires",
        233.0,
        ("Lumen Drift", "Ana"),
    )
    assert [a.title for a in named.albums] == ["Tide Tables", "Signal Fires"]
    assert named.albums[1].type == "Single"
    assert (bare.title, bare.length, bare.artists, bare.albums) == ("", None, (), ())
    assert bare.releases == ()


def test_a_recordings_releases_are_read_with_their_albums_types_each_once():
    c, _net = client(("", recorded("acoustid/lookup")))
    named = acoustid.lookup(c, "AQAD", 233, key=KEY).value[0].recordings[0]
    assert named.releases == (
        acoustid.Release("e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b", "Tide Tables", "2022-03-18", "GB",
                         "Album"),
        acoustid.Release("f2a3b4c5-d6e7-4f8a-9b0c-1d2e3f4a5b6c", "Tide Tables", "2022", "US",
                         "Album"),
        acoustid.Release("a3b4c5d6-e7f8-4a9b-8c1d-2e3f4a5b6c7d", "Signal Fires", "", "",
                         "Single", ("Remix",)),
    )  # fmt: skip


def test_a_releases_date_is_written_as_musicbrainz_writes_it():
    assert acoustid.date_of({"year": 2003, "month": 5, "day": 1}) == "2003-05-01"
    assert acoustid.date_of({"year": 2003, "month": 5}) == "2003-05"
    assert acoustid.date_of({"year": "2003", "day": 1}) == "2003"  # no month: the year alone
    assert acoustid.date_of({"month": 5}) == acoustid.date_of(None) == ""
    assert acoustid.date_of({"year": 2003.5}) == acoustid.date_of({"year": True}) == ""
    assert acoustid.date_of(" 2003-05 ") == "2003-05"


def test_a_fingerprint_it_cant_name_is_not_recognised():
    c, _net = client(("", recorded("acoustid/lookup-unknown")))
    assert acoustid.lookup(c, "AQAD", 200, key=KEY).failure.kind == http.NOT_FOUND


def test_without_the_application_key_nothing_is_sent_and_it_says_why():
    assert acoustid.APPLICATION_KEY == ""  # set before the release (#28): R16.6 waits on it
    c, net = client(("", recorded("acoustid/lookup")))
    got = acoustid.lookup(c, "AQAD", 200)
    assert got.failure.kind == http.NO_KEY and net.calls == []
    assert got.failure.text == "This MusiKata has no key for api.acoustid.org, so it can't ask it."


def test_the_key_set_in_its_one_constant_is_read_at_each_lookup(monkeypatch):
    """Once MusiKata's key is set in APPLICATION_KEY, lookups send it with no other change."""
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "the-key")
    c, net = client(("", recorded("acoustid/lookup")))
    assert acoustid.lookup(c, "AQAD", 200).ok
    assert "client=the-key&" in net.urls[0]
    assert "client=the-key&" in acoustid.lookup_request("AQAD", 200).url


def test_its_own_error_says_why_beside_a_400_or_a_200(caplog):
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
