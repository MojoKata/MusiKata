"""Identify by sound's steps (src/musikata_core/online/identify.py; R16.6, R16.5.1, R16.9, R16.7,
A7.2, A7.3): each file fingerprinted, asked of AcoustID at its pace, the recording and its release
chosen, the release fetched from MusicBrainz and mapped as Look up tags maps it; the preview with
how sure each match is; the files not recognised left alone; what stops a run.

The answers are played back through the client (A7.8), each the service's own, recorded on
2026-11-29 with MusiKata's User-Agent and key: `acoustid/lookup-aria.json`, AcoustID's lookup of the
Aria of the Open Goldberg Variations (Kimiko Ishizaka, CC0; see test_online_acoustid.py), and
`musicbrainz/release-goldberg.json`, the release it leads to, as the run fetched it:
https://musicbrainz.org/ws/2/release/3c53507c-8a62-4c00-933f-d5bfda475b02?inc=recordings+artist-credits+labels+release-groups+genres&fmt=json
(its worldwide digital release of 2012-05-28, 32 tracks; recorded on 2026-11-29 too). Its German CD
of 2012, dated by its year only and the sparsest entry, ranks after every release dated within 2012.
The fingerprint is fpcalc's JSON of that Aria, played back (`run`, `acoustid/fpcalc-aria.json`); no
audio is committed. The shapes the recording doesn't show are varied from it (`odd`, `varied`): a
result under MIN_SCORE first, a recording that names no release before the real one, a single, and
an earlier release of its album that MusicBrainz hasn't (a 404); the compilation is AcoustID's own.
Mapping and the preview are shown on 10.1's recorded Nevermind (`musicbrainz/release.json`, see
test_online_musicbrainz.py).

Why: this decides what a file the user can't name is, and writes it into the file; a guess, a
doubtful match checked, a release the recording isn't on, or a run that sends without a key would
write or send what the user didn't choose."""

import json

import pytest
from fakes import FakeClock, FakeSleep, recorded, varied

from musikata_core.online import acoustid, fingerprint, http, identify, musicbrainz, tagging
from musikata_core.settings import Online
from musikata_core.tags import Tags

KEY = "a-test-key"
ARIA = "5ce6aad3-8a43-40b7-8af3-21cafd69fb7a"  # the Aria's recording
GOLDBERG = "3c53507c-8a62-4c00-933f-d5bfda475b02"  # the release it leads to, recorded
SPARSE = "2af1d3aa-699a-44b5-b505-9573a1ad5878"  # a German CD of it, dated by its year only
EARLIER = "f3a4b5c6-d7e8-4f9a-8b1c-2d3e4f5a6b7c"  # an earlier release of its album: a 404
SINGLE = "b2d3e4f5-a6b7-4c8d-9e0f-1a2b3c4d5e6f"  # a single of it, earlier still
COMPILATION = "39dd4c48-f75b-49ea-84e7-2065e13c6268"  # AcoustID's own: Best of Breitband, Vol. 5
HEARD = json.loads(recorded("acoustid/fpcalc-aria").body)  # fpcalc's JSON of the Aria
SPIRIT = (
    "5fb524f1-8cc8-4c04-a921-e34c0a911ea7"  # Smells Like Teen Spirit, on the recorded Nevermind
)


def played(fail=None, ran=None):
    """fpcalc played back: its recorded JSON of the Aria for each file; `fail`, a file it can't
    read; `ran`, a list each file run is added to."""

    def run(args, timeout, cancel):
        path = args[-1]
        if ran is not None:
            ran.append(path)
        if path == fail:
            return fingerprint.Ran(1, b"", b"ERROR: Could not read the input file\n")
        return fingerprint.Ran(0, recorded("acoustid/fpcalc-aria").body)

    return run


def client(*routes, sleep=None):
    clock = FakeClock()
    from fakes import Recorded

    net = Recorded(*routes)
    sleeper = sleep or FakeSleep(clock)
    c = http.Client(lambda s: True, net, None, clock, sleeper)
    c.net_, c.sleep_ = net, sleeper
    return c


def odd(answer):
    """The Aria's lookup in the shapes it doesn't show: a result under MIN_SCORE first, a recording
    naming no release before the Aria's own, a single of it, and an earlier release of its album
    (EARLIER, which MusicBrainz hasn't)."""
    result = answer["results"][0]
    aria = result["recordings"][0]
    aria["releasegroups"][0]["releases"].append(
        {"id": EARLIER, "title": "Open Goldberg Variations", "country": "XW",
         "date": {"year": 2011, "month": 12}})  # fmt: skip
    aria["releasegroups"].append(
        {
            "type": "Single",
            "id": "a9c0d9b1-6b5f-4d1f-9f67-2c3f5c2d1e0a",
            "title": "Aria",
            "releases": [{"id": SINGLE, "title": "Aria", "date": {"year": 2011, "month": 9}}],
        }
    )
    result["recordings"].insert(0, {"id": "0a0a0a0a-1b1b-4c2c-8d3d-4e4e4e4e4e4e", "title": "Aria"})
    answer["results"].insert(0, {"score": 0.41, "id": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
                                 "recordings": [{"id": "99999999-8888-4777-8666-555555555555",
                                                 "title": "Not this one", "releasegroups": [
        {"type": "Album", "id": "11111111-2222-4333-8444-555555555555", "title": "Elsewhere",
         "releases": [{"id": "22222222-3333-4444-8555-666666666666"}]}]}]})  # fmt: skip


def goldberg(**more):
    return client(
        ("api.acoustid.org", more.get("acoustid", varied("acoustid/lookup-aria", odd))),
        (f"/ws/2/release/{EARLIER}", recorded("musicbrainz/404", 404)),
        (f"/ws/2/release/{GOLDBERG}", recorded("musicbrainz/release-goldberg")),
        ("musicbrainz.org", recorded("musicbrainz/404", 404)),
    )


def test_the_surest_result_with_a_release_is_chosen_and_nothing_under_min_score():
    found = acoustid.parse_lookup(varied("acoustid/lookup-aria", odd).body)
    score, recording = identify.chosen(found)
    assert score == 0.9725738 and recording.id == ARIA  # its recording with no release passed by
    weak = [acoustid.Match("x", 0.49, found[0].recordings)]
    assert identify.chosen(weak) is None  # R16.6: it doesn't guess
    assert identify.chosen([]) is None
    bare = [acoustid.Match("x", 0.99, (acoustid.Recording("r", "T", None, (), ()),))]
    assert identify.chosen(bare) is None


def test_an_albums_release_comes_first_then_without_secondary_types_then_the_earliest():
    _score, recording = identify.chosen(
        acoustid.parse_lookup(recorded("acoustid/lookup-aria").body)
    )
    assert [r.id for r in identify.ranked(recording)] == [
        GOLDBERG, "b4154729-0b32-46d9-ba8f-04c337999102", "d86d3987-6d1d-42cb-9c1c-bbc0ac51f7db",
        "fc0a0afa-f96d-400f-8dc7-a802cd177f59", SPARSE, COMPILATION,
    ]  # fmt: skip  # three of 2012-05-28, one of 2012-06-17, then the one dated "2012"
    found = acoustid.parse_lookup(varied("acoustid/lookup-aria", odd).body)
    _score, recording = identify.chosen(found)
    ranked = [r.id for r in identify.ranked(recording)]
    assert ranked[:2] == [EARLIER, GOLDBERG] and ranked[-2:] == [SINGLE, COMPILATION]
    r = acoustid.Release
    other = acoustid.Recording("r", "T", None, (), (), (
        r("u", "", "", "", "Other"), r("e", "", "2001", "", "EP"), r("n", "", "", "", "Album"),
        r("c", "", "1990", "", "Album", ("Compilation",)), r("a", "", "1999", "", "Album"),
        r("y", "", "1999-06", "", "Album"), r("d", "", "1999-06-30", "", "Album"),
        r("m", "", "1999-07-01", "", "Album"), r("b", "", "1998-12-31", "", "Album"),
    ))  # fmt: skip
    assert [x.id for x in identify.ranked(other)] == [
        "b",  # 1998
        "d",  # 1999-06-30, before 1999-06, which names no day
        "y",
        "m",  # 1999-07-01, before 1999, which names no month
        "a",
        "n",  # undated after dated
        "c",
        "e",
        "u",
    ]


def test_a_file_is_fingerprinted_looked_up_and_its_release_fetched_past_one_not_there():
    c = goldberg()
    steps = []
    got = identify.heard(c, "/m/track01.flac", "fpcalc", http.Cancel(), played(), KEY,
                         steps.append)  # fmt: skip
    h = got.value
    assert h.found and h.score == 0.9725738 and h.recording.id == ARIA
    assert h.release.id == GOLDBERG and h.release.tracks[h.track].title == (
        "Goldberg Variations, BWV 988: Aria"
    )
    assert steps == ["fingerprinting", "asking"]
    assert c.net_.urls[0] == (
        "https://api.acoustid.org/v2/lookup?client=a-test-key&meta=recordings+releasegroups"
        f"+releases+compress&duration=300&fingerprint={HEARD['fingerprint']}&format=json"
    )  # R16.1: the fingerprint and length, and the application's key; never the file's tags
    assert [u.split("?")[0] for u in c.net_.urls[1:]] == [
        f"https://musicbrainz.org/ws/2/release/{EARLIER}",
        f"https://musicbrainz.org/ws/2/release/{GOLDBERG}",
    ]
    c = goldberg(acoustid=recorded("acoustid/lookup-aria"))  # as AcoustID answered it
    h = identify.heard(c, "/m/track01.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert h.found and h.release.id == GOLDBERG and h.track == 0 and len(c.net_.urls) == 2


def test_a_fingerprint_acoustid_cant_name_is_not_recognised():
    known = varied("acoustid/lookup-unknown", lambda v: v["results"].append(
        {"score": 0.71, "id": "cc33dd44-ee55-4ff6-8aa7-bb88cc99dd00"}))  # fmt: skip
    for answer in (recorded("acoustid/lookup-unknown"), known):  # known, but naming nothing
        c = client(("api.acoustid.org", answer))
        h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
        assert not h.found and h.why == identify.NOT_RECOGNISED
        assert [u for u in c.net_.urls if "musicbrainz" in u] == []


def test_a_result_too_unsure_to_take_is_not_recognised():
    def weak(answer):
        answer["results"][0]["score"] = 0.3

    c = client(("api.acoustid.org", varied("acoustid/lookup-aria", weak)))
    h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert h.why == identify.NOT_RECOGNISED and len(c.net_.urls) == 1  # no release asked for


def test_a_recording_no_release_of_which_can_be_had_says_so():
    c = client(("api.acoustid.org", recorded("acoustid/lookup-aria")),
               ("musicbrainz.org", recorded("musicbrainz/404", 404)))  # fmt: skip
    h = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert not h.found and h.why == identify.NO_RELEASE and h.recording.id == ARIA
    assert len([u for u in c.net_.urls if "musicbrainz" in u]) == identify.TRIED
    other = client(("api.acoustid.org", recorded("acoustid/lookup-aria")),
                   ("musicbrainz.org", recorded("musicbrainz/release-sparse")))  # fmt: skip
    h = identify.heard(other, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY).value
    assert h.why == identify.NO_RELEASE  # releases that don't hold the recording


def test_a_file_fpcalc_cant_read_is_noted_and_a_lookup_that_fails_stops_the_run():
    c = goldberg()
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
    busy = client(("api.acoustid.org", recorded("acoustid/lookup-aria")),
                  ("musicbrainz.org", OSError("Network is unreachable")))  # fmt: skip
    got = identify.heard(busy, "/m/a.flac", "fpcalc", http.Cancel(), played(), KEY)
    assert got.failure.kind == http.OFFLINE and got.failure.host == "musicbrainz.org"


def test_files_are_identified_one_after_another_at_acoustids_pace():
    """A7.2: three requests a second to api.acoustid.org, by the clock the client is given."""
    c = goldberg()
    seen, ran, told = [], [], []
    failure = identify.identified(c, ["/m/1.flac", "/m/2.flac", "/m/3.flac"], "fpcalc",
                                  http.Cancel(), lambda i, h: seen.append((i, h.found)),
                                  played(ran=ran), KEY, lambda i, what: told.append(i))  # fmt: skip
    assert failure is None and seen == [(0, True), (1, True), (2, True)]
    assert ran == ["/m/1.flac", "/m/2.flac", "/m/3.flac"] and told == [0, 0, 1, 1, 2, 2]
    asked = [u for u in c.net_.urls if "acoustid" in u]
    assert len(asked) == 3 and all(f"fingerprint={HEARD['fingerprint']}&" in u for u in asked)
    unknown = client(("api.acoustid.org", recorded("acoustid/lookup-unknown")))
    assert identify.identified(unknown, ["/m/1.flac", "/m/2.flac", "/m/3.flac"], "fpcalc",
                               http.Cancel(), print, played(), KEY) is None  # fmt: skip
    assert unknown.sleep_.waits == pytest.approx([1 / 3, 1 / 3])  # AcoustID's pace, no more


def test_a_run_stops_at_a_failure_at_cancel_and_without_fpcalc_or_a_key(monkeypatch):
    told = []
    off = client(("api.acoustid.org", OSError("Network is unreachable")))
    seen = []
    failure = identify.identified(off, ["/m/1.flac", "/m/2.flac"], "fpcalc", http.Cancel(),
                                  lambda i, h: seen.append(i), played(), KEY,
                                  lambda i, what: told.append((i, what)))  # fmt: skip
    assert failure.kind == http.OFFLINE and seen == [] and told == [(0, "fingerprinting"),
                                                                    (0, "asking")]  # fmt: skip
    cancel = http.Cancel()
    c = goldberg()
    failure = identify.identified(c, ["/m/1.flac", "/m/2.flac"], "fpcalc", cancel,
                                  lambda i, h: cancel.set(), played(), KEY)  # fmt: skip
    assert failure.kind == http.CANCELLED  # after the first: the second never asked
    assert len([u for u in c.net_.urls if "acoustid" in u]) == 1
    stopped = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(),
                             lambda a, t, k: fingerprint.Ran(-1, cancelled=True), KEY)  # fmt: skip
    assert stopped.failure.kind == http.CANCELLED
    quiet = goldberg()
    none = identify.identified(quiet, ["/m/1.flac"], None, http.Cancel(), print, played(), KEY)
    assert none.kind == identify.NO_FPCALC and none.text == fingerprint.MISSING
    assert identify.heard(quiet, "/m/1.flac", None, http.Cancel(), played(), KEY).failure.text == (
        fingerprint.MISSING
    )
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")  # a build whose key is emptied
    nokey = identify.identified(quiet, ["/m/1.flac"], "fpcalc", http.Cancel(), print, played())
    assert nokey.kind == http.NO_KEY and nokey.text == identify.NO_KEY
    assert quiet.net_.calls == []  # nothing sent


def test_with_musikatas_key_it_is_available_and_without_one_it_is_not(monkeypatch):
    assert identify.unavailable() == "" and acoustid.APPLICATION_KEY  # MusiKata's own (A7.3)
    c = goldberg()
    assert identify.identified(c, ["/m/1.flac"], "fpcalc", http.Cancel(), print, played()) is None
    assert f"client={acoustid.APPLICATION_KEY}&" in c.net_.urls[0]
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")  # a build whose key is emptied
    assert (
        identify.unavailable()
        == identify.NO_KEY
        == "Identify by sound needs MusiKata's AcoustID key"
    )
    assert identify.unavailable("given") == ""
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "another")
    assert identify.unavailable() == ""  # read at each lookup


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
def test_no_key_given_or_set_sends_nothing(key, monkeypatch):
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")  # a build whose key is emptied
    c = goldberg()
    got = identify.heard(c, "/m/a.flac", "fpcalc", http.Cancel(), played(), key)
    assert got.failure.kind == http.NO_KEY and c.net_.calls == []
