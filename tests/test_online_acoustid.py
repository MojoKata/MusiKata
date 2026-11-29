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
`recordings`, each with `duration`, `releasegroups`, `title`, `id` and `artists`), with the demo
library's names: `lookup.json`, a result naming no recording before a surer one with two
recordings, one with nothing but its id, a release group with a field added;
`lookup-unknown.json`, a fingerprint known but naming nothing."""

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
        "+compress&duration=233&fingerprint=AQADtEmUaEkS&format=json"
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


def test_a_fingerprint_it_cant_name_is_not_recognised():
    c, _net = client(("", recorded("acoustid/lookup-unknown")))
    assert acoustid.lookup(c, "AQAD", 200, key=KEY).failure.kind == http.NOT_FOUND


def test_without_the_application_key_nothing_is_sent_and_it_says_why():
    assert acoustid.APPLICATION_KEY == ""  # Identify by sound fills it in (R16.6)
    c, net = client(("", recorded("acoustid/lookup")))
    got = acoustid.lookup(c, "AQAD", 200)
    assert got.failure.kind == http.NO_KEY and net.calls == []
    assert got.failure.text == "This MusiKata has no key for api.acoustid.org, so it can't ask it."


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
