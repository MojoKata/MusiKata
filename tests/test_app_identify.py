"""Identify by sound in the running app (src/musikata/identify.py, IdentifyDialog.qml; R16.6,
R16.5.1, R16.2, R16.3, R16.7, R1.5.2, R4.9, A7.3): files that say nothing identified one after
another with progress and Cancel, previewed as Look up tags previews with how sure each match is in
a pill, the files not recognised listed and left alone; Save writing the files checked as one change
Undo puts back; R16.2's question; R16.7's failures; and, in a build whose AcoustID key is
emptied, Identify by sound faded wherever it is offered, sending nothing; with MusiKata's key in its
one constant, offered with no other change.

The services are played back over the index as the tour plays them (tour.Services: AcoustID
recognises the files HEARD names as songs of an album the index has, on its first edition, and
nothing else; A7.8), and so are the fingerprints (tour.fingerprints): never fpcalc or the network.
The key is the tests' own, given, or acoustid.APPLICATION_KEY's, MusiKata's own or emptied by a
test.

Why: this writes what a fingerprint says a file is into a file the user can't name; a guess, a
doubtful match checked, a save that isn't one entry Undo can put back, or anything sent while
MusiKata has no key would change or send what the user didn't choose."""

import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, FakeSleep
from waits import WAIT

from musikata import identify as identify_app
from musikata import tour
from musikata.albumart import Lookups
from musikata.attention import SongFacts, bar_actions, heading_row
from musikata.edittags import identify_later
from musikata.history import ChangeHistory
from musikata.identify import IdentifyBySound
from musikata_core import attention, db, history, scanner, settings, tags
from musikata_core.headings import Heading
from musikata_core.online import acoustid, fingerprint, http, identify

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

KEY = "the-tests-key"
NOW = datetime(2026, 11, 25, 20, 45, 12, tzinfo=UTC)
ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
TIDE = ("Neap Tide", "Spring Tide", "Slack Water", "Moonpull")
# what AcoustID hears: track01 is Neap Tide (Sure), track02 Slack Water (Doubtful), track03 nothing
HEARD = {"track01.flac": ("Tide Tables", 0, 0.97), "track02.flac": ("Tide Tables", 2, 0.6)}


@pytest.fixture(autouse=True)
def heard(monkeypatch):
    monkeypatch.setattr(tour, "HEARD", HEARD)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Tide Tables' four FLACs, tagged, and three that say nothing, made once."""
    d = tmp_path_factory.mktemp("made")
    album, loose = [], []
    for n, title in enumerate(TIDE, 1):
        path = str(d / f"{n:02d} - {title}.flac")
        demo.encode(path, "flac", 0.1, 330 + 55 * n)
        demo.tag(path, demo.Song(path, "flac", {
            "title": title, "artist": "Lumen Drift", "album": "Tide Tables",
            "albumartist": "Lumen Drift", "track": n, "tracktotal": 4, "year": 2022,
            "genre": ["Electronic"]}))  # fmt: skip
        album.append(path)
    for n in range(1, 4):
        path = str(d / f"track{n:02d}.flac")
        demo.encode(path, "flac", 0.1, 700 + 40 * n)
        loose.append(path)
    return album, loose


def scanned(music, files, index):
    batch = []
    for full in files:
        st = os.stat(full)
        t, info = tags.read(full)
        rel = os.path.relpath(full, music).replace(os.sep, "/")
        batch.append(scanner.Read(scanner.Seen(rel, st.st_size, st.st_mtime_ns), t, info, rel))
    index.write(lambda c: scanner.write_batch(c, batch, {}, {})).result()


@pytest.fixture
def root(made, tmp_path):
    album, loose = made
    music = tmp_path / "Music"
    folder, incoming = music / "Lumen Drift" / "Tide Tables", music / "_Incoming"
    folder.mkdir(parents=True)
    incoming.mkdir()
    (music / ".musikata").mkdir()
    files = []
    for src in album:
        files.append(shutil.copyfile(src, folder / os.path.basename(src)))
    for src in loose:
        files.append(shutil.copyfile(src, incoming / os.path.basename(src)))
    index = db.Index(str(tmp_path / "musikata.db"))
    scanned(str(music), [str(f) for f in files], index)
    yield str(music), index
    index.close()


class Watched:
    """The played-back services, every URL asked noted; with `offline`, no network at all."""

    def __init__(self, read, offline=False):
        self.services = tour.Services(read)
        self.urls, self.offline = [], offline

    def __call__(self, url, headers, timeout):
        self.urls.append(url)
        if self.offline:
            raise OSError("Network is unreachable")
        return self.services(url, headers, timeout)


def write(job):
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


def make(root, net=None, online=None, available=lambda: True, key=lambda: KEY, writer=write,
         **kw):  # fmt: skip
    music, index = root
    clock = FakeClock()
    gate = http.Gate(online or settings.Online(allowed=True))
    net = net or Watched(index.read)
    client = http.Client(gate, net, None, clock, FakeSleep(clock))
    asked = []
    lookups = Lookups(client, online=lambda: gate.online,
                      allow=lambda: asked.append("allow") or gate.set(allowed=True),
                      settings=lambda: asked.append("settings"))  # fmt: skip
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop",
                      settings.RootTags(), executor=ThreadPoolExecutor(1), watching=False,
                      message_ms=60_000)  # fmt: skip
    saved = []
    options = dict(fpcalc=lambda: "fpcalc", run=tour.fingerprints, key=key)
    f = IdentifyBySound(music, index.read, writer, h, lookups, saved=saved.extend,
                        available=available, **{**options, **kw})  # fmt: skip
    f.net_, f.asked_, f.history_, f.saved_ = net, asked, h, saved
    return f


@pytest.fixture
def ident(root, qapp):
    f = make(root)
    yield f
    f.shut()
    f.history_.close()


def loose_ids(index):
    return [e.song for e in attention.unnamed(index.read())]


def done(f, qtbot):
    qtbot.waitUntil(lambda: f.property("opened") and not f.property("loading"), timeout=WAIT)


def rows(f):
    p = f.property("preview")
    return [p.row(i) for i in range(p.listed_count())]


def test_needs_attention_lists_the_files_whose_tags_and_path_say_nothing(root):
    """R2.8: the three loose files, never the album's songs."""
    _music, index = root
    found = attention.unnamed(index.read())
    assert [e.about for e in found] == [f"_Incoming/track0{n}.flac" for n in (1, 2, 3)]
    assert [e.title for e in found] == [f"track0{n}.flac" for n in (1, 2, 3)]
    assert all(e.kind == attention.UNNAMED and e.key == "_Incoming" for e in found)


def test_the_files_are_identified_one_after_another_and_previewed_with_how_sure_each_is(
    root, ident, qtbot
):
    """R16.6: each file fingerprinted and asked of AcoustID, the release's tags previewed as Look up
    tags previews them (R16.5.1), with how sure each match is in a pill, the doubtful one unchecked;
    the file not recognised listed as such and left alone; what was sent (R16.3)."""
    _music, index = root
    ident.open_entries(attention.unnamed(index.read()))
    assert ident.property("opened") and ident.property("loading")
    done(ident, qtbot)
    assert ident.property("about") == (
        "3 files, each fingerprinted on this computer and looked up on AcoustID. Nothing is"
        " written until you save."
    )
    assert ident.property("status") == "2 of 3 files recognised" and ident.property("ended")
    r = rows(ident)
    assert [x["file"] for x in r] == ["track01.flac", "track02.flac", "track03.flac"]
    assert [x["note"] for x in r] == ["", "", "Not recognised"]
    assert [x["mark"].get("word") for x in r] == ["Sure", "Doubtful", None]
    assert [x["mark"].get("tone") for x in r[:2]] == ["ok", "warn"]
    assert r[0]["mark"]["tip"].startswith("AcoustID is 97 % sure: Neap Tide by Lumen Drift, on"
                                          " Tide Tables (2022")  # fmt: skip
    assert [x["checked"] for x in r] == [True, False, False]  # Doubtful: unchecked
    assert not r[2]["changed"]
    titles = [c for c in r[0]["cells"] if c["changed"]]
    assert ("(empty)", "Neap Tide") in [(c["old"], c["new"]) for c in titles]
    p = ident.property("preview")
    assert p.property("extraHeading") == "Match"
    assert [c["label"] for c in p.property("columns")][:4] == ["#", "Title", "Artist", "Year"]
    assert ident.property("sent") == identify.SENT
    assert ident.property("footer").startswith("1 file · ")
    assert ident.property("saveLabel") == "Save 1 file" and ident.property("saveLater") == ""
    acoustid_asked = [u for u in ident.net_.urls if "acoustid" in u]
    assert len(acoustid_asked) == 3 and all("client=the-tests-key&" in u for u in acoustid_asked)
    assert all("Neap" not in u and "track0" not in u.split("fingerprint=")[0]
               for u in acoustid_asked)  # fmt: skip  # R16.3: the fingerprint and length only
    p.toggle(1)
    assert ident.property("saveLabel") == "Save 2 files"


def test_its_options_are_look_up_tags_and_the_preview_follows(root, ident, qtbot):
    """R16.5.1: Only fill empty tags, Keep my genres, Save MusicBrainz ids."""
    _music, index = root
    ident.open_songs(loose_ids(index))
    done(ident, qtbot)
    ident.setOption("mode", "fill")
    assert [m["chosen"] for m in ident.property("modes")] == [True, False]
    jobs = ident.property("preview").jobs()
    assert "mbids" in jobs[0].changes and jobs[0].changes["mbids"].recording
    ident.toggle("save_ids")
    assert all("mbids" not in j.changes for j in ident.property("preview").jobs())
    ident.toggle("keep_genres")
    assert [c["on"] for c in ident.property("checks")] == [False, False]
    ident.toggle("nothing")
    with pytest.raises(ValueError, match="no such option"):
        ident.setOption("tidy_case", True)


@pytest.mark.slow
def test_save_writes_the_files_checked_as_one_change_that_undo_puts_back(root, ident, qtbot):
    """R16.6, R3.8, R4.9, R16.9: the file checked written with its recording's ids, one entry in
    the change history, the doubtful one and the one not recognised left alone."""
    music, index = root
    ident.open_entries(attention.unnamed(index.read()))
    done(ident, qtbot)
    with qtbot.waitSignal(ident.history_.messageChanged, timeout=WAIT):
        ident.save()
    qtbot.waitUntil(lambda: not ident.property("opened"), timeout=WAIT)
    one, _ = tags.read(os.path.join(music, "_Incoming", "track01.flac"))
    two, _ = tags.read(os.path.join(music, "_Incoming", "track02.flac"))
    three, _ = tags.read(os.path.join(music, "_Incoming", "track03.flac"))
    assert (one.title, one.artist, one.album, one.year) == (
        "Neap Tide", "Lumen Drift", "Tide Tables", 2022)  # fmt: skip
    assert one.mbids.recording and one.mbids.album
    assert two.title is None and three.title is None
    assert len(ident.saved_) == 1
    entry = history.read(history.folder_of(music), ident.history_.property("message")["undo"])
    assert entry.action == "identify-by-sound"
    assert entry.description.startswith("Identify by sound: ") and entry.description.endswith(
        "on 1 song and their MusicBrainz ids")  # fmt: skip
    with qtbot.waitSignal(ident.history_.messageChanged, timeout=WAIT):
        ident.history_.undoMessage()
    qtbot.waitUntil(lambda: ident.history_.property("message").get("text", "").startswith(
        "Undone"), timeout=WAIT)  # fmt: skip
    one, _ = tags.read(os.path.join(music, "_Incoming", "track01.flac"))
    assert one.title is None and one.mbids == tags.MusicBrainzIds()


@pytest.mark.slow
def test_a_file_that_cant_be_saved_is_said_and_retry_writes_it_again(root, qtbot, qapp):
    """R4.7: a file the save couldn't write is named with why, Save becomes Retry, and Retry
    writes it; then the dialog closes."""
    _music, index = root
    refused = []

    def flaky(job):
        if not refused:
            refused.append(job.path)
            raise PermissionError(13, "Permission denied")
        return write(job)

    f = make(root, writer=flaky)
    try:
        f.open_songs(loose_ids(index))
        done(f, qtbot)
        f.save()
        assert f.property("saving") and f.property("saveLater") == "A save is going on"
        qtbot.waitUntil(lambda: not f.property("saving"), timeout=WAIT)
        assert f.property("problem").startswith("1 file wasn't saved: track01.flac")
        assert f.property("saveLabel") == "Retry 1 file" and f.property("saveLater") == ""
        assert f.property("failed")["title"] == "1 file wasn't saved"
        f.cancel()  # nothing goes on: the dialog closes as Cancel does
        f.open_songs(loose_ids(index))
        done(f, qtbot)
        f.save()
        qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
        assert f.property("failed") == {}
    finally:
        f.shut()
        f.history_.close()


def test_without_the_key_it_is_faded_wherever_it_is_offered_and_sends_nothing(
    root, qtbot, qapp, monkeypatch
):
    """A7.3: in a build whose AcoustID key is emptied (acoustid.APPLICATION_KEY), Needs
    attention's heading and selection bar and the panel's menu show Identify by sound faded,
    saying it needs the key; the dialog opens on nothing and nothing is sent."""
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")
    _music, index = root
    e = attention.unnamed(index.read())[0]
    action = heading_row(Heading(e, (e.song,)))["actions"][0]
    assert (action["name"], action["label"], action["writes"]) == (
        "identify", "Identify…", False)  # fmt: skip
    assert action["later"] == identify.NO_KEY == "Identify by sound needs MusiKata's AcoustID key"
    bar = bar_actions([SongFacts(frozenset({attention.UNNAMED}))])  # a selection's (L09)
    assert bar[-1]["action"] == "identify" and bar[-1]["later"] == identify.NO_KEY
    assert identify_later(identify.unavailable(), False, False) == identify.NO_KEY
    f = make(root, key=lambda: None)
    try:
        assert f.unavailable() == identify.NO_KEY
        f.open_entries([e])
        f.open_songs(loose_ids(index))
        assert not f.property("opened") and f.net_.urls == []
    finally:
        f.shut()
        f.history_.close()


def test_with_the_key_set_in_its_one_constant_everything_works_with_no_other_change(
    root, qtbot, qapp, monkeypatch
):
    """A7.3: acoustid.APPLICATION_KEY holds MusiKata's key, so Identify by sound is offered
    unfaded and its lookups send that key, with nothing else changed; whatever key the constant
    holds is the one sent."""
    assert acoustid.APPLICATION_KEY  # MusiKata's own
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "musikatas-own-key")
    _music, index = root
    e = attention.unnamed(index.read())[0]
    assert heading_row(Heading(e, (e.song,)))["actions"][0]["later"] == ""
    assert bar_actions([SongFacts(frozenset({attention.UNNAMED}))])[-1]["later"] == ""
    f = make(root, key=lambda: None)  # the app's own: the constant as it is now
    try:
        assert f.unavailable() == ""
        f.open_entries([e])
        done(f, qtbot)
        asked = [u for u in f.net_.urls if "acoustid" in u]
        assert len(asked) == 1 and "client=musikatas-own-key&" in asked[0]
        assert [x["mark"].get("word") for x in rows(f)] == ["Sure"]
    finally:
        f.shut()
        f.history_.close()


def test_identifying_while_lookups_are_off_asks_first_and_sends_nothing(root, qtbot, qapp):
    """R16.2: Allow online lookups and Not now, or Settings… for AcoustID off on its own."""
    _music, index = root
    f = make(root, online=settings.Online())
    try:
        f.open_songs(loose_ids(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        assert f.property("question")["text"] == f"Online lookups are off. {identify.SENDS}."
        assert f.net_.urls == [] and f.property("sent") == identify.SENDS + "."
        f.notNow()
        assert not f.property("opened")
        f.open_songs(loose_ids(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        f.allowLookups()
        done(f, qtbot)
        assert f.asked_ == ["allow"] and f.property("ended")
        f.close()
        f.lookups.online = lambda: settings.Online(allowed=True, services={"acoustid": False})
        f.open_songs(loose_ids(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        assert f.property("question")["first"] == "Settings…"
        f.openSettings()
        assert f.asked_ == ["allow", "settings"] and not f.property("opened")
    finally:
        f.shut()
        f.history_.close()


def test_a_run_that_fails_says_which_in_r16_7s_words_and_nothing_changes(root, qtbot, qapp):
    """R16.7: no network said in its words; nothing to save; Identify again asks again."""
    _music, index = root
    net = Watched(index.read, offline=True)
    f = make(root, net)
    try:
        f.open_songs(loose_ids(index))
        done(f, qtbot)
        assert f.property("message") == (
            "Couldn't reach api.acoustid.org. Check the connection and try again."
        )
        assert not f.property("ended") and f.property("canFindAgain")
        assert f.property("saveLater") == "Nothing to save" and f.property("footer") == ""
        net.offline = False
        f.findAgain()
        done(f, qtbot)
        assert f.property("message") == "" and f.property("ended")
    finally:
        f.shut()
        f.history_.close()


def test_without_fpcalc_it_says_so_and_sends_nothing(root, qtbot, qapp):
    """A7.3: a build without fpcalc, or a development checkout without it: a plain failure."""
    _music, index = root
    f = make(root, fpcalc=lambda: None)
    try:
        f.open_songs(loose_ids(index))
        done(f, qtbot)
        assert f.property("message") == fingerprint.MISSING and f.net_.urls == []
    finally:
        f.shut()
        f.history_.close()


def test_cancel_stops_at_once_and_what_was_found_stays(root, qtbot, qapp):
    """R16.7: Cancel while it identifies stops it at once, fpcalc too; the files found before
    stay in the preview, the rest not looked up; Cancel again closes."""
    _music, index = root
    held, go = threading.Event(), threading.Event()

    def run(args, timeout, cancel):
        if args[-1].endswith("track02.flac"):
            held.set()
            cancel.wait(WAIT / 1000, until=go.is_set)
            if cancel.is_set():
                return fingerprint.Ran(-1, cancelled=True)
        return tour.fingerprints(args, timeout, cancel)

    f = make(root, run=run)
    try:
        f.open_songs(loose_ids(index))
        qtbot.waitUntil(held.is_set, timeout=WAIT)
        qtbot.waitUntil(lambda: f.property("status").startswith("Fingerprinting 2 of 3"),
                        timeout=WAIT)  # fmt: skip
        assert f.property("saveLater") == "Identifying…" and f.property("finding")
        assert 0 < f.property("progress") < 1
        f.cancel()
        qtbot.waitUntil(lambda: not f.property("finding"), timeout=WAIT)
        assert f.property("status") == "Stopped · 1 of 3 files recognised"
        assert [x["note"] for x in rows(f)] == ["", "Not looked up", "Not looked up"]
        f.cancel()
        assert not f.property("opened")
    finally:
        go.set()
        f.shut()
        f.history_.close()


def test_it_waits_where_it_cant_save_and_opens_as_the_tour_shows_it(root, qtbot, qapp):
    """R2.10: Save waits while the root isn't there; Save MusicBrainz ids as Settings says; the
    tour's step opens it on Needs attention's files as a writable root shows it, its own
    fingerprints and key; songs the index hasn't say so; without lookups it says so."""
    _music, index = root
    f = make(root, online=settings.Online(allowed=True, save_mbids=False), available=lambda: False,
             key=lambda: None)  # fmt: skip
    try:
        f.go({"view": "attention", "identify": True}, tour.fingerprints)
        done(f, qtbot)
        assert f.property("shownWritable") and f.property("saveLater") == identify_app.NOT_THERE
        assert [c["on"] for c in f.property("checks")] == [True, False]
        key = f"client={acoustid.APPLICATION_KEY}&"  # MusiKata's own, as the app sends it
        assert all(key in u for u in f.net_.urls if "acoustid" in u)
        f.save()  # not while the root is gone
        assert f.property("opened") and not f.property("saving")
        f.go({"view": "albums"})
        assert not f.property("opened") and not f.property("shownWritable")
        f.go({"view": "attention", "identify": True}, tour.fingerprints)
        done(f, qtbot)
        f.open_songs([9999])
        done(f, qtbot)
        assert f.property("message") == identify_app.NOTHING
        f.close()
        f.open_songs([])  # nothing: nothing opens
        assert not f.property("opened")
    finally:
        f.shut()
        f.history_.close()
    none = IdentifyBySound(root[0], index.read, write, key=lambda: KEY)  # no lookups: says so
    try:
        none.open_songs(loose_ids(index))
        done(none, qtbot)
        assert none.property("message") == identify_app.UNAVAILABLE
    finally:
        none.shut()


def test_what_identify_by_sound_says():
    assert identify_app.about_text(1).startswith("1 file, each fingerprinted")
    assert identify_app.progress_of(1, 12, "fingerprinting", "a.mp3") == (
        "Fingerprinting 2 of 12: a.mp3…"
    )
    assert identify_app.progress_of(0, 1, "asking", "a.mp3") == (
        "Asking api.acoustid.org about 1 of 1: a.mp3…"
    )
    assert identify_app.found_text(0, 1) == "Not recognised"
    assert identify_app.found_text(0, 3) == "None of the 3 files recognised"
    assert identify_app.found_text(1, 1) == "1 of 1 file recognised"
    assert identify_app.mark_of("Likely", "tip") == {"word": "Likely", "tip": "tip",
                                                     "tone": "accent"}  # fmt: skip
    assert identify_app.mark_of("", "") == {}
    assert identify_app.description_of(["title", "artist"], 2, False) == (
        "Identify by sound: Title and Artist on 2 songs"
    )


def test_the_panels_identify_by_sound_waits_on_the_key_and_on_changes_not_saved():
    assert identify_later("", False, False) == ""
    assert identify_later("", True, False) == "Save or revert your changes first"
    assert identify_later("", False, True) == "A save is going on"
    assert identify_later(identify.NO_KEY, True, True) == identify.NO_KEY


# ---------- in the window ----------


@pytest.mark.slow
def test_identify_by_sound_loads_in_the_window_and_waits_on_a_read_only_root(
    made, tmp_path, qapp, qtbot, qtlog
):
    """R16.6 in the window, opened from the Edit tags panel's ⋯ menu on a selection, the services
    and fingerprints played back: every text in its box, the Match column's pills, no QML
    warning; a read-only root's Save says "Music root is readonly" (R1.5.2) while identifying
    still runs; the tour's step shows it as writable."""
    import tree

    from musikata import app, layout

    album, loose = made
    music = tmp_path / "Music"
    (music / "_Incoming").mkdir(parents=True)
    (music / "Lumen Drift" / "Tide Tables").mkdir(parents=True)
    for src in album:
        shutil.copyfile(src, music / "Lumen Drift" / "Tide Tables" / os.path.basename(src))
    for src in loose:
        shutil.copyfile(src, music / "_Incoming" / os.path.basename(src))
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(music), env, FakeClock(datetime.now(UTC)), lambda: ThreadPoolExecutor(1),
                 services=tour.Services)  # fmt: skip
    try:
        clock = FakeClock()
        gate = http.Gate(settings.Online(allowed=True))
        s.identify.lookups.client = http.Client(gate, tour.Services(s.index.read), None, clock,
                                                FakeSleep(clock))  # fmt: skip
        s.identify._run_fpcalc, s.identify._fpcalc = tour.fingerprints, lambda: "fpcalc"
        s.library.rescan()
        qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT * 3)
        s.window.show()
        s.library.set_read_only(True)

        def find(name):
            return tree.named(s.window.contentItem(), name, visible=True)

        def settled():
            s.window.grabWindow()
            qtbot.waitUntil(lambda: not tour.loading(s.window.contentItem()), timeout=WAIT)
            s.window.grabWindow()

        ids = [e.song for e in attention.unnamed(s.index.read())]
        s.edit.edit_songs(ids)
        qtbot.waitUntil(lambda: s.edit.property("count") == 3, timeout=WAIT)
        item = next(t for t in s.edit.property("tools") if t["name"] == "identify")
        assert (item["label"], item["later"], item["writes"]) == ("Identify…", "", False)
        s.edit.runTool("identify")
        f = s.identify
        done(f, qtbot)
        settled()
        assert layout.faults(s.window) == []
        assert find("identifyPreview") and len(find("previewMark")) == 2
        assert find("saveIdentify")[0].property("later") == "Music root is readonly"
        assert find("previewExtraHeading")[0].property("text") == "Match"
        f.close()
        f.go({"view": "attention", "identify": True}, tour.fingerprints)  # the tour's
        done(f, qtbot)
        settled()
        assert layout.faults(s.window) == []
        assert find("saveIdentify")[0].property("later") == ""
        if os.environ.get("SHOT_"):
            s.window.grabWindow().save(os.environ["SHOT_"])
        f.close()
    finally:
        s.close()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
