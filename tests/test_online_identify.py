"""Identify by sound's steps (src/musikata_core/online/identify.py; R16.6, R16.5.1, R16.9, R16.7,
A7.2, A7.3): each file fingerprinted, asked of AcoustID at its pace, the recording and its release
chosen, the release fetched from MusicBrainz and mapped as Look up tags maps it; the preview with
how sure each match is; the files not recognised left alone; what stops a run.

The answers are played back through the client (A7.8). MusiKata has no AcoustID application key yet
(acoustid.APPLICATION_KEY, A7.3), so a lookup that finds something can't be recorded:
`acoustid/lookup-nevermind.json` is written by hand in the shape of AcoustID's documented answer
with `meta=recordings releasegroups releases` (https://acoustid.org/webservice), naming the
recording of Smells Like Teen Spirit on the recorded Nevermind (`musicbrainz/release.json`, the
service's own): a result under MIN_SCORE first, then a surer one with a recording that names no
release and the real one, on a single, a compilation and two releases of Nevermind, the earlier of
which isn't recorded (a 404). The fingerprints are fpcalc's JSON, played back (`run`); a test
with a key injected stands for MusiKata's own.

Why: this decides what a file the user can't name is, and writes it into the file; a guess, a
doubtful match checked, a release the recording isn't on, or a run that sends without a key would
write or send what the user didn't choose."""

import json

import pytest
from fakes import FakeClock, FakeSleep, recorded

from musikata_core.online import acoustid, fingerprint, http, identify, musicbrainz, tagging
from musikata_core.settings import Online
from musikata_core.tags import Tags

KEY = "a-test-key"
SPIRIT = "5fb524f1-8cc8-4c04-a921-e34c0a911ea7"
NEVERMIND = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"
EARLIER = "f3a4b5c6-d7e8-4f9a-8b1c-2d3e4f5a6b7c"  # Nevermind of 1991: not recorded, a 404


def played(*names, fail=None):
    """fpcalc played back: a fingerprint per file, naming it; `fail`, a file it can't read."""

    def run(args, timeout, cancel):
        path = args[-1]
        if path == fail:
            return fingerprint.Ran(1, b"", b"ERROR: Could not read the input file\n")
        return fingerprint.Ran(0, json.dumps({"duration": 301.2, "fingerprint": f"AQAD{path}"})
                               .encode())  # fmt: skip

    return run


def client(*routes, sleep=None):
    clock = FakeClock()
    from fakes import Recorded

    net = Recorded(*routes)
    sleeper = sleep or FakeSleep(clock)
    c = http.Client(lambda s: True, net, None, clock, sleeper)
    c.net_, c.sleep_ = net, sleeper
    return c


def nevermind(**more):
    return client(
        ("api.acoustid.org", more.get("acoustid", recorded("acoustid/lookup-nevermind"))),
        (f"/ws/2/release/{EARLIER}", recorded("musicbrainz/404", 404)),
        (f"/ws/2/release/{NEVERMIND}", recorded("musicbrainz/release")),
        ("musicbrainz.org", recorded("musicbrainz/404", 404)),
    )


def test_the_surest_result_with_a_release_is_chosen_and_nothing_under_min_score():
    found = acoustid.parse_lookup(recorded("acoustid/lookup-nevermind").body)
    score, recording = identify.chosen(found)
    assert score == 0.962 and recording.id == SPIRIT  # its recording with no release passed by
    weak = [acoustid.Match("x", 0.49, found[0].recordings)]
    assert identify.chosen(weak) is None  # R16.6: it doesn't guess
    assert identify.chosen([]) is None
    bare = [acoustid.Match("x", 0.99, (acoustid.Recording("r", "T", None, (), ()),))]
    assert identify.chosen(bare) is None


def test_an_albums_release_comes_first_then_without_secondary_types_then_the_earliest():
    found = acoustid.parse_lookup(recorded("acoustid/lookup-nevermind").body)
    _score, recording = identify.chosen(found)
    assert [r.id for r in identify.ranked(recording)] == [
        EARLIER, NEVERMIND, "e2f3a4b5-c6d7-4e8f-9a0b-1c2d3e4f5a6b",
        "b2d3e4f5-a6b7-4c8d-9e0f-1a2b3c4d5e6f",
    ]  # fmt: skip
    r = acoustid.Release
    odd = acoustid.Recording("r", "T", None, (), (), (
        r("u", "", "", "", "Other"), r("e", "", "2001", "", "EP"), r("n", "", "", "", "Album"),
        r("a", "", "1999", "", "Album"),
    ))  # fmt: skip
    assert [x.id for x in identify.ranked(odd)] == ["a", "n", "e", "u"]  # undated after dated


def test_a_file_is_fingerprinted_looked_up_and_its_release_fetched_past_one_not_there():
    c = nevermind()
    steps = []
    got = identify.heard(c, "/m/track01.flac", "fpcalc", http.Cancel(), played(), KEY,
                         steps.append)  # fmt: skip
    h = got.value
    assert h.found and h.score == 0.962 and h.recording.id == SPIRIT
    assert h.release.id == NEVERMIND and h.release.tracks[h.track].title == (
        "Smells Like Teen Spirit"
    )
    assert steps == ["fingerprinting", "asking"]
    assert c.net_.urls[0] == (
        "https://api.acoustid.org/v2/lookup?client=a-test-key&meta=recordings+releasegroups"
        "+releases+compress&duration=301&fingerprint=AQAD%2Fm%2Ftrack01.flac&format=json"
    )  # R16.1: the fingerprint and length, and the application's key; never the file's tags
    assert [u.split("?")[0] for u in c.net_.urls[1:]] == [
        f"https://musicbrainz.org/ws/2/release/{EARLIER}",
        f"https://musicbrainz.org/ws/2/release/{NEVERMIND}",
    ]


def test_a_fingerprint_acoustid_cant_name_is_not_recognised():
    for answer in (recorded("acoustid/lookup-unknown"),
                   http.Answer(200, b'{"status": "ok", "results": []}')):  # fmt: skip
        c = client(("api.acoustid.org", answer))
        h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
        assert not h.found and h.why == identify.NOT_RECOGNISED
        assert [u for u in c.net_.urls if "musicbrainz" in u] == []


def test_a_result_too_unsure_to_take_is_not_recognised():
    weak = {"status": "ok", "results": [{"id": "x", "score": 0.3, "recordings": [
        {"id": SPIRIT, "releasegroups": [{"id": "g", "type": "Album", "releases": [
            {"id": NEVERMIND}]}]}]}]}  # fmt: skip
    c = client(("api.acoustid.org", http.Answer(200, json.dumps(weak).encode())))
    h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert h.why == identify.NOT_RECOGNISED and len(c.net_.urls) == 1  # no release asked for


def test_a_recording_no_release_of_which_can_be_had_says_so():
    c = client(("api.acoustid.org", recorded("acoustid/lookup-nevermind")),
               ("musicbrainz.org", recorded("musicbrainz/404", 404)))  # fmt: skip
    h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert not h.found and h.why == identify.NO_RELEASE and h.recording.id == SPIRIT
    assert len([u for u in c.net_.urls if "musicbrainz" in u]) == identify.TRIED
    other = client(("api.acoustid.org", recorded("acoustid/lookup-nevermind")),
                   ("musicbrainz.org", recorded("musicbrainz/release-sparse")))  # fmt: skip
    h = identify.heard(other, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert h.why == identify.NO_RELEASE  # releases that don't hold the recording


def test_a_file_fpcalc_cant_read_is_noted_and_a_lookup_that_fails_stops_the_run():
    c = nevermind()
    h = identify.heard(c, "/m/bad.flac", "fpcalc", http.Cancel(), played(fail="/m/bad.flac"),
                       KEY).value  # fmt: skip
    assert (
        h.why == "Couldn't be fingerprinted: fpcalc couldn't read it: Could not read the input file"
    )
    assert c.net_.calls == []
    off = client(("api.acoustid.org", OSError("Network is unreachable")))
    got = identify.heard(off, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY)
    assert got.failure.kind == http.OFFLINE
    assert (
        got.failure.text == "Couldn't reach api.acoustid.org. Check the connection and try again."
    )
    busy = client(("api.acoustid.org", recorded("acoustid/lookup-nevermind")),
                  ("musicbrainz.org", OSError("Network is unreachable")))  # fmt: skip
    got = identify.heard(busy, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY)
    assert got.failure.kind == http.OFFLINE and got.failure.host == "musicbrainz.org"


def test_files_are_identified_one_after_another_at_acoustids_pace():
    """A7.2: three requests a second to api.acoustid.org, by the clock the client is given."""
    c = nevermind()
    seen = []
    failure = identify.identified(c, ["/m/1.flac", "/m/2.flac", "/m/3.flac"], "fpcalc",
                                  http.Cancel(), lambda i, h: seen.append((i, h.found)),
                                  played(), KEY)  # fmt: skip
    assert failure is None and seen == [(0, True), (1, True), (2, True)]
    asked = [u for u in c.net_.urls if "acoustid" in u]
    assert [u.split("fingerprint=")[1].split("&")[0] for u in asked] == [
        "AQAD%2Fm%2F1.flac", "AQAD%2Fm%2F2.flac", "AQAD%2Fm%2F3.flac",
    ]  # fmt: skip
    unknown = client(("api.acoustid.org", recorded("acoustid/lookup-unknown")))
    assert identify.identified(unknown, ["/m/1.flac", "/m/2.flac", "/m/3.flac"], "fpcalc",
                               http.Cancel(), print, played(), KEY) is None  # fmt: skip
    assert unknown.sleep_.waits == pytest.approx([1 / 3, 1 / 3])  # AcoustID's pace, no more


def test_a_run_stops_at_a_failure_at_cancel_and_without_fpcalc_or_a_key():
    told = []
    off = client(("api.acoustid.org", OSError("Network is unreachable")))
    seen = []
    failure = identify.identified(off, ["/m/1.flac", "/m/2.flac"], "fpcalc", http.Cancel(),
                                  lambda i, h: seen.append(i), played(), KEY,
                                  lambda i, what: told.append((i, what)))  # fmt: skip
    assert failure.kind == http.OFFLINE and seen == [] and told == [(0, "fingerprinting"),
                                                                    (0, "asking")]  # fmt: skip
    cancel = http.Cancel()
    c = nevermind()
    failure = identify.identified(c, ["/m/1.flac", "/m/2.flac"], "fpcalc", cancel,
                                  lambda i, h: cancel.set(), played(), KEY)  # fmt: skip
    assert failure.kind == http.CANCELLED  # after the first: the second never asked
    assert len([u for u in c.net_.urls if "acoustid" in u]) == 1
    stopped = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(),
                             lambda a, t, k: fingerprint.Ran(-1, cancelled=True), KEY)  # fmt: skip
    assert stopped.failure.kind == http.CANCELLED
    quiet = nevermind()
    none = identify.identified(quiet, ["/m/1.flac"], None, http.Cancel(), print, played(), KEY)
    assert none.kind == identify.NO_FPCALC and none.text == fingerprint.MISSING
    assert identify.heard(quiet, "/m/1.flac", None, http.Cancel(), played(), KEY).failure.text == (
        fingerprint.MISSING
    )
    nokey = identify.identified(quiet, ["/m/1.flac"], "fpcalc", http.Cancel(), print, played())
    assert nokey.kind == http.NO_KEY and nokey.text == identify.NO_KEY
    assert quiet.net_.calls == []  # nothing sent


def test_without_the_key_it_is_unavailable_and_with_it_set_it_is_not(monkeypatch):
    assert (
        identify.unavailable()
        == identify.NO_KEY
        == ("Identify by sound needs MusiKata's AcoustID key, which comes in a later version")
    )
    assert identify.unavailable("given") == ""
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "musikatas-own")
    assert identify.unavailable() == ""
    c = nevermind()
    assert identify.identified(c, ["/m/1.flac"], "fpcalc", http.Cancel(), print, played()) is None
    assert "client=musikatas-own&" in c.net_.urls[0]


def test_r16_2s_question_names_acoustid_and_musicbrainz_and_what_is_sent():
    q = identify.question(Online())
    assert q.allow and q.text == f"Online lookups are off. {identify.SENDS}."
    assert "fingerprint and length to api.acoustid.org" in q.text
    off = identify.question(Online(allowed=True, services={"acoustid": False}))
    assert not off.allow and off.text == "Lookups from api.acoustid.org are off in Settings."
    assert identify.question(Online(allowed=True)) is None


def test_how_sure_a_match_is_in_a_word_and_its_detail():
    assert [identify.sureness(s) for s in (1.0, 0.9, 0.89, 0.7, 0.69, 0.5)] == [
        "Sure", "Sure", "Likely", "Likely", "Doubtful", "Doubtful",
    ]  # fmt: skip
    release = musicbrainz.parse_release(recorded("musicbrainz/release").body)
    h = identify.Heard(0.962, None, release, 0)
    assert identify.detail(h) == (
        "AcoustID is 96 % sure: Smells Like Teen Spirit by Nirvana, on Nevermind (1996 · US)"
    )
    assert identify.detail(identify.Heard(0.5)) == "AcoustID is 50 % sure"


def songs(*tags):
    return [tagging.Song(f"/m/{n}.flac", t, 300.0) for n, t in enumerate(tags)]


def test_the_preview_lists_the_files_identified_first_and_leaves_the_rest_alone():
    release = musicbrainz.parse_release(recorded("musicbrainz/release").body)
    files = songs(Tags(), Tags(), Tags(), Tags(title="Track 4"))
    found = {
        1: identify.Heard(0.962, None, release, 0),
        2: identify.Heard(0.61, None, release, 2),
        0: identify.Heard(why=identify.NOT_RECOGNISED),
    }
    done = identify.plan(files, found, tagging.Options())
    p = done.planned
    assert [s.path for s in p.songs] == ["/m/1.flac", "/m/2.flac", "/m/0.flac", "/m/3.flac"]
    assert p.new[0].title == "Smells Like Teen Spirit" and p.new[0].album == "Nevermind"
    assert p.new[1].title == "Come as You Are" and p.new[1].artist == "Nirvana"
    assert p.new[2] == files[0].tags and p.new[3] == files[3].tags  # left alone
    assert p.notes == ("", "", identify.NOT_RECOGNISED, identify.NOT_LOOKED_UP)
    assert done.words == ("Sure", "Doubtful", "", "")
    assert done.checked == (True, False, False, False)  # a doubtful match unchecked
    assert done.details[0].startswith("AcoustID is 96 % sure: Smells Like Teen Spirit")
    assert p.columns[:3] == ("track", "title", "artist") and "album" in p.columns
    assert p.lines == ("mbids",) and p.new[0].mbids.recording == SPIRIT
    assert p.new[2].mbids == files[0].tags.mbids  # left alone
    assert p.changed(2) == () and p.changed(3) == ()
    jobs = p.jobs({0, 1, 2, 3})
    assert [j.path for j in jobs] == ["/m/1.flac", "/m/2.flac"]


def test_the_previews_options_are_look_up_tags():
    release = musicbrainz.parse_release(recorded("musicbrainz/release").body)
    files = songs(Tags(artist="nirvana", genres=("Rock",)))
    found = {0: identify.Heard(0.95, None, release, 0)}
    kept = identify.plan(files, found, tagging.Options(fill_only=True, save_ids=False))
    assert kept.planned.new[0].artist == "nirvana" and kept.planned.new[0].genres == ("Rock",)
    assert kept.planned.lines == () and "mbids" not in kept.planned.jobs({0})[0].changes
    corrected = identify.plan(files, found, tagging.Options(keep_genres=False))
    assert corrected.planned.new[0].artist == "Nirvana"
    assert corrected.planned.new[0].genres == ("Grunge",)
    assert "genres" in corrected.planned.columns and "genres" not in kept.planned.columns


def test_a_files_name_is_its_last_part():
    assert identify.name_of("/m/a/track01.mp3") == "track01.mp3"
    assert identify.name_of("C:\\Music\\track02.mp3") == "track02.mp3"


@pytest.mark.parametrize("key", ["", None])
def test_no_key_given_or_set_sends_nothing(key):
    c = nevermind()
    got = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), key)
    assert got.failure.kind == http.NO_KEY and c.net_.calls == []
