"""Lyrics found online in the running app (src/musikata/lyricsonline.py, FindLyricsDialog.qml,
AlbumLyricsDialog.qml; R17.4, R16.2, R16.3, R16.7, R13.11, R4.9, R1.5.2): Find online… on the
song shown, the versions LRCLIB has listed timed first and the chosen one saved where Settings
says, with Undo; an album's Find lyrics, its songs without lyrics looked up one after another, a
row each, the progress, Cancel and Find again, and the checked ones saved as one change; R16.2's
question, a failure in R16.7's words, a read-only root's Save waiting; and what they say, as plain
functions.

LRCLIB is played back from its recorded answers (tests/data/online/lrclib/, A7.8: see
test_online_lyrics.py for each one's source and date), through the online client, never the
network; in the window, as the tour plays the services back (tour.Services).

Why: lyrics saved where the user didn't ask, an instrumental saved as nothing, a lookup that runs
on after Cancel, or a save that isn't one entry in the change history would change more than the
user chose, or more than Undo can put back."""

import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, FakeSleep, Recorded, recorded
from waits import WAIT

from musikata import lyrics, lyricsonline, tour
from musikata.albumart import Lookups, album_titled
from musikata.history import ChangeHistory
from musikata.lyricsonline import AlbumLyrics, FindLyrics, Row
from musikata_core import history, scanner, settings, tags
from musikata_core import lyrics as core
from musikata_core.online import http, lrclib
from musikata_core.online import lyrics as found_online
from musikata_core.tags import WriteError

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

NOW = datetime(2026, 11, 25, 20, 45, 12, tzinfo=UTC)
ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
FOLDER = ("Mara Okafor", "Kindling")
GET, SEARCH = "lrclib.net/api/get?", "lrclib.net/api/search?"
MISSING = http.Answer(404, recorded("lrclib/get-404").body)


def song_get(n):
    """The route of `get` for the album's song n."""
    return f"api/get?artist_name=Mara+Okafor&track_name=Song+{n}&"


def song_search(n):
    return f"api/search?artist_name=Mara+Okafor&track_name=Song+{n}&"


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Four FLACs of Kindling, made once."""
    d = tmp_path_factory.mktemp("made")
    out = []
    for n in range(1, 5):
        path = str(d / f"{n}.flac")
        demo.encode(path, "flac", 0.1, 330 + 55 * n)
        demo.tag(path, demo.Song(path, "flac", {"title": f"Song {n}", "artist": "Mara Okafor",
                                                "album": "Kindling", "albumartist": "Mara Okafor",
                                                "track": n}))  # fmt: skip
        out.append(path)
    return out


@pytest.fixture
def root(made, tmp_path):
    """Kindling's four songs, the first with timed lyrics beside it, in the index: (root, index,
    the songs' whole paths)."""
    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    folder = music.joinpath(*FOLDER)
    folder.mkdir(parents=True)
    batch, paths = [], []
    for n, src in enumerate(made, 1):
        full = folder / f"{n:02d}.flac"
        shutil.copyfile(src, full)
        st = full.stat()
        t, info = tags.read(str(full))
        rel = "/".join((*FOLDER, f"{n:02d}.flac"))
        batch.append(scanner.Read(scanner.Seen(rel, st.st_size, st.st_mtime_ns), t, info, rel))
        paths.append(str(full))
    (folder / "01.lrc").write_text("[00:01.00]its own words\n", encoding="utf-8")
    index = scanner_index(tmp_path, batch)
    yield str(music), index, paths
    index.close()


def scanner_index(tmp_path, batch):
    from musikata_core import db

    index = db.Index(str(tmp_path / "musikata.db"))
    index.write(lambda c: scanner.write_batch(c, batch, {}, {})).result()
    return index


class Trash:
    def __init__(self):
        self.got = []

    def __call__(self, path):
        self.got.append(os.path.basename(path))
        os.remove(path)
        return True


def write(job):
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


def make(kind, root, net, online=None, **kw):
    """FindLyrics or AlbumLyrics over `root`, the network `net` (fakes.Recorded) behind the
    client, its pace kept by a clock it moves; what it asked R16.2's buttons for (`asked_`), its
    change history (`history_`) and the songs it saved (`saved_`)."""
    music, index, _paths = root
    clock = FakeClock()
    gate = http.Gate(online or settings.Online(allowed=True))
    client = http.Client(gate, net, None, clock, FakeSleep(clock))
    asked = []
    lookups = Lookups(client, online=lambda: gate.online,
                      allow=lambda: asked.append("allow") or gate.set(allowed=True),
                      settings=lambda: asked.append("settings"))  # fmt: skip
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop",
                      settings.RootTags(), executor=ThreadPoolExecutor(1), watching=False,
                      message_ms=60_000)  # fmt: skip
    saved = []
    kw.setdefault("write", write)
    args = (music, index.read) if kind is AlbumLyrics else (music,)
    f = kind(*args, history=h, lookups=lookups, saved=saved.extend, trash=Trash(), **kw)
    f.net_, f.asked_, f.history_, f.saved_ = net, asked, h, saved
    return f


@pytest.fixture
def finds(root, qapp):
    made_ = []

    def make_one(kind, net, **kw):
        f = make(kind, root, net, **kw)
        made_.append(f)
        return f

    yield make_one
    for f in made_:
        f.shut()
        f.history_.close()


def looked(f, qtbot):
    qtbot.waitUntil(lambda: not f.property("finding"), timeout=WAIT)


def undone(f, qtbot):
    with qtbot.waitSignal(f.history_.messageChanged, timeout=WAIT):
        f.history_.undoMessage()
    qtbot.waitUntil(lambda: f.history_.property("message").get("text", "").startswith("Undone"),
                    timeout=WAIT)  # fmt: skip


# ---------- what they say (plain) ----------


def version(kind=found_online.TIMED, first=("one", "two"), **record):
    fields = {
        "id": "1",
        "title": "Amazing Grace",
        "artist": "Judy Collins",
        "album": "Colors",
        "length": 246.0,
        "instrumental": False,
        "plain": "",
        "timed": "",
        **record,
    }
    return found_online.Version(lrclib.Lyrics(**fields), kind, "text", first)


def test_what_find_online_says():
    asked = found_online.Asked("Lumen Drift", "Signal Fires", "Glass Harbor", 258.0)
    assert lyricsonline.asked_text(asked) == "Signal Fires · Lumen Drift · Glass Harbor · 4:18"
    assert lyricsonline.asked_text(found_online.Asked("", "")) == "Untitled"
    assert lyricsonline.asked_text(None) == ""
    view = lyricsonline.version_view(version(), True)
    assert view == {"word": "Timed", "tone": "accent", "tip": found_online.TIPS["Timed"],
                    "title": "Amazing Grace · Judy Collins", "detail": "Colors · 4:06",
                    "lines": "one\ntwo", "chosen": True}  # fmt: skip
    marked = lyricsonline.version_view(version(found_online.INSTRUMENTAL, (), title="", artist="",
                                               album="", length=None), False)  # fmt: skip
    assert (marked["word"], marked["tone"], marked["title"], marked["detail"], marked["lines"]) == (
        "Instrumental", "quiet", "Untitled", "", lyricsonline.NO_WORDS)  # fmt: skip
    assert lyricsonline.found_text(1) == "Found 1 version on lrclib.net"
    assert lyricsonline.found_text(3) == "Found 3 versions on lrclib.net"
    assert lyricsonline.song_description("Undertow") == "Lyrics found online for Undertow"
    assert lyricsonline.song_description("") == "Lyrics found online for a song"
    assert lyricsonline.under("/m/Music", "/m/Music/a/b.flac")
    assert not lyricsonline.under("/m/Music", "/m/Musical/b.flac")
    assert not lyricsonline.under("/m/Music", "/elsewhere/b.flac")


def test_what_find_lyrics_says():
    loaded = lyrics.Loaded("/m/01.flac", None, None, False)
    row = Row("/m/01.flac", "", loaded)
    assert lyricsonline.row_view(row) == {
        "title": "01.flac", "state": "waiting", "foundText": "Waiting", "word": "", "tone": "",
        "tip": "", "checked": False, "checkable": False}  # fmt: skip
    assert lyricsonline.row_view(Row("/m/01.flac", "A", loaded, "looking"))["foundText"] == (
        "Looking…")  # fmt: skip
    got = lyricsonline.with_found(row, http.Result([version(first=("first line",))]))
    view = lyricsonline.row_view(got)
    assert (view["state"], view["foundText"], view["word"], view["checked"],
            view["checkable"]) == ("found", "first line", "Timed", True, True)  # fmt: skip
    marked = lyricsonline.with_found(row, http.Result([version(found_online.INSTRUMENTAL, ())]))
    assert lyricsonline.row_view(marked)["foundText"] == lyricsonline.NO_WORDS
    nothing = lyricsonline.with_found(got, http.failed(http.NOT_FOUND, "lrclib.net", "No lyrics"))
    assert (nothing.state, nothing.why, nothing.checked) == ("none", "Not found", False)
    broken = lyricsonline.with_found(row, http.failed(http.BROKEN, "lrclib.net"))
    assert lyricsonline.row_view(broken)["foundText"] == (
        "lrclib.net's answer couldn't be read. Try again later.")  # fmt: skip
    assert lyricsonline.looking_text(2, 9, "Neap Tide") == "Looking up 2 of 9 songs: Neap Tide…"
    rows = [got, nothing, row]
    assert lyricsonline.summary_text(rows, False) == "Found lyrics for 1 of 3 songs"
    assert lyricsonline.summary_text(rows, True) == "Stopped after 2 of 3 songs"
    assert lyricsonline.save_label(0) == "Save" and lyricsonline.save_label(1) == "Save 1 song"
    assert lyricsonline.album_description(7, "Glass Harbor") == (
        "Find lyrics: 7 songs of Glass Harbor")  # fmt: skip
    assert lyricsonline.album_description(1, "") == "Find lyrics: 1 song"
    assert lyricsonline.all_have_text("Kindling") == "Every song of Kindling has lyrics"
    assert lyricsonline.all_have_text("") == "Every song of this album has lyrics"


# ---------- Find online… (R17.4) ----------


@pytest.mark.slow
def test_find_online_lists_lrclibs_versions_timed_first_and_saves_the_chosen_as_an_lrc(
    root, finds, qtbot
):
    """R17.4, A7.6, R13.11's default, R4.9: `get` has nothing, so `search` lists three versions,
    timed first; the one chosen is saved beside the song as its `.lrc`, one entry in the change
    history, which Undo takes away."""
    _music, _index, paths = root
    net = Recorded((GET, MISSING), (SEARCH, recorded("lrclib/search")))
    f = finds(FindLyrics, net)
    assert f.property("title") == "Find lyrics online"
    f.open(paths[1])
    assert f.property("opened") and f.property("question") == {}
    looked(f, qtbot)
    assert f.property("about") == "Song 2 · Mara Okafor · Kindling · 0:00"
    assert [v["word"] for v in f.property("versions")] == ["Timed", "Timed", "Plain"]
    assert [v["chosen"] for v in f.property("versions")] == [True, False, False]
    assert f.property("status") == "Found 3 versions on lrclib.net"
    assert f.property("sent") == found_online.SENT and f.property("message") == ""
    assert f.property("saveLater") == "" and not f.property("canFindAgain")
    assert f.property("progress") == {}
    asked = net.urls[0]
    assert "track_name=Song+2" in asked and "album_name=Kindling" in asked
    f.choose(2)
    f.choose(9)  # no such version: nothing
    assert f.property("versions")[2]["chosen"]
    with qtbot.waitSignal(f.history_.messageChanged, timeout=WAIT):
        f.save()
    qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
    lrc = os.path.join(os.path.dirname(paths[1]), "02.lrc")
    with open(lrc, encoding="utf-8") as saved:
        assert saved.read().startswith("Amazing grace, how sweet the sound\n")
    assert tags.read(paths[1])[0].lyrics is None  # beside the song only: R13.11's default
    message = f.history_.property("message")
    entry = history.read(history.folder_of(root[0]), message["undo"])
    assert (entry.action, entry.description) == ("lyrics", "Lyrics found online for Song 2")
    undone(f, qtbot)
    assert not os.path.exists(lrc)


@pytest.mark.slow
def test_the_exact_song_found_is_saved_in_the_tags_as_the_setting_says(root, finds, qtbot):
    """R13.11's `tags`: the song's tags hold the timed lyrics; no `.lrc`."""
    _music, _index, paths = root
    net = Recorded((GET, recorded("lrclib/get")))
    f = finds(FindLyrics, net, setting=lambda: "tags")
    f.open(paths[2])
    looked(f, qtbot)
    assert len(f.property("versions")) == 1 and [u.split("?")[0][-3:] for u in net.urls] == ["get"]
    with qtbot.waitSignal(f.history_.messageChanged, timeout=WAIT):
        f.save()
    qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
    assert tags.read(paths[2])[0].lyrics.startswith("[00:00.78] Amazing grace")
    assert not os.path.exists(os.path.join(os.path.dirname(paths[2]), "03.lrc"))
    assert len(f.saved_) == 1


@pytest.mark.slow
def test_an_instrumental_is_saved_as_a_mark_that_shows_instrumental(root, finds, qtbot):
    """R17.2, LRCLIB's instrumental: never saved as empty lyrics."""
    _music, _index, paths = root
    f = finds(FindLyrics, Recorded((GET, recorded("lrclib/get-instrumental"))))
    f.open(paths[3])
    looked(f, qtbot)
    (shown,) = f.property("versions")
    assert shown["word"] == "Instrumental" and shown["lines"] == lyricsonline.NO_WORDS
    with qtbot.waitSignal(f.history_.messageChanged, timeout=WAIT):
        f.save()
    qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
    read = lyrics.load(paths[3])
    assert read.found is not None and read.found.lyrics.instrumental
    assert lyrics.state_of("x", False, read.found) == lyrics.MARKED


@pytest.mark.slow
def test_find_online_asks_first_while_lookups_are_off_and_sends_nothing(root, finds, qtbot):
    """R16.2: Allow online lookups and Not now, or Settings… for LRCLIB off on its own."""
    _music, _index, paths = root
    net = Recorded((GET, recorded("lrclib/get")))
    f = finds(FindLyrics, net, online=settings.Online())
    f.open(paths[1])
    assert f.property("question")["first"] == "Allow online lookups"
    assert "Finding lyrics sends" in f.property("question")["text"]
    assert net.urls == [] and not f.property("finding")
    assert f.property("sent") == found_online.SENDS + "."
    f.notNow()
    assert not f.property("opened")
    f.open(paths[1])
    f.allowLookups()
    looked(f, qtbot)
    assert f.asked_ == ["allow"] and len(f.property("versions")) == 1
    f.close()
    assert f.property("versions") == []
    f.lookups.online = lambda: settings.Online(allowed=True, services={"lrclib": False})
    f.open(paths[1])
    assert f.property("question")["first"] == "Settings…"
    f.openSettings()
    assert f.asked_ == ["allow", "settings"] and not f.property("opened")
    f.notNow()  # closed already: nothing
    f.allowLookups()  # no question: nothing
    assert f.asked_ == ["allow", "settings"]


@pytest.mark.slow
def test_a_failure_is_said_in_r16_7s_words_and_find_again_asks_again(root, finds, qtbot):
    _music, _index, paths = root
    net = Recorded((GET, OSError("unreachable"), recorded("lrclib/get")))
    f = finds(FindLyrics, net)
    f.open(paths[1])
    looked(f, qtbot)
    assert f.property("message") == (
        "Couldn't reach lrclib.net. Check the connection and try again."
    )  # fmt: skip
    assert f.property("versions") == [] and f.property("canFindAgain")
    assert f.property("saveLater") == "Nothing found to save"
    f.save()  # nothing to save: nothing
    f.findAgain()
    looked(f, qtbot)
    assert len(f.property("versions")) == 1 and f.property("message") == ""
    f.cancel()  # nothing going on: closes
    assert not f.property("opened")
    f.findAgain()  # closed: nothing
    assert not f.property("finding")


@pytest.mark.slow
def test_cancel_stops_find_online_at_once(root, finds, qtbot):
    _music, _index, paths = root
    go = threading.Event()

    def held(url):
        go.wait(WAIT / 1000)
        return MISSING

    f = finds(FindLyrics, Recorded((GET, held)))
    try:
        f.open(paths[1])
        assert f.property("finding")
        assert f.property("progress") == {"text": "Asking lrclib.net…", "fraction": 0}
        assert f.property("saveLater") == "Finding lyrics…"
        f.cancel()
        looked(f, qtbot)
        assert f.property("message") == "" and f.property("versions") == []
        assert f.property("opened")
    finally:
        go.set()


@pytest.mark.slow
def test_save_waits_for_the_root_and_saves_nothing_for_a_song_outside_it(
    root, finds, qtbot, tmp_path
):
    """R2.10: Save waits while the root isn't there; a song played from outside the library has
    none saved; a song whose tags can't be read isn't looked up."""
    _music, _index, paths = root
    there = [False]
    f = finds(FindLyrics, Recorded((GET, recorded("lrclib/get"))), available=lambda: there[0])
    f.open(paths[1])
    looked(f, qtbot)
    assert f.property("saveLater") == lyrics.NOT_THERE
    f.save()
    assert f.property("opened") and not f.property("saving")
    outside = tmp_path / "elsewhere.flac"
    shutil.copyfile(paths[1], outside)
    there[0] = True
    f.open(str(outside))
    looked(f, qtbot)
    assert f.property("saveLater") == lyrics.NOT_HERE
    (tmp_path / "broken.flac").write_bytes(b"not audio")
    f.open(str(tmp_path / "broken.flac"))
    looked(f, qtbot)
    assert f.property("message") == "This song's tags couldn't be read"


@pytest.mark.slow
def test_a_save_that_fails_lists_the_file_and_retry_saves_it(root, finds, qtbot):
    """R4.7: the dialog stays open with the file that failed and why; Retry writes it."""
    _music, _index, paths = root
    failing = [True]

    def flaky(job):
        if failing[0]:
            raise WriteError(job.path, "it is read-only: let it be written to, then try again")
        return write(job)

    f = finds(FindLyrics, Recorded((GET, recorded("lrclib/get"))), setting=lambda: "tags",
              write=flaky)  # fmt: skip
    f.open(paths[1])
    looked(f, qtbot)
    f.save()
    assert f.property("saving") and f.property("saveLater") == "Saving…"
    assert f.property("progress") == {"text": "Saving…", "fraction": 0}
    qtbot.waitUntil(lambda: not f.property("saving"), timeout=WAIT)
    assert f.property("opened") and f.property("failed")["title"] == "1 file wasn't saved"
    failing[0] = False
    f.retry()
    qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
    assert tags.read(paths[1])[0].lyrics is not None
    f.dismissFailed()
    assert f.property("failed") == {}


@pytest.mark.slow
def test_the_tours_step_opens_find_online_on_the_song_shown_as_writable(root, finds, qtbot):
    _music, _index, paths = root
    f = finds(FindLyrics, Recorded((GET, recorded("lrclib/get"))))
    f.go({"view": "album", "findLyrics": True}, paths[1])
    assert f.property("opened") and f.property("shownWritable")
    looked(f, qtbot)
    f.go({"view": "albums"}, "")
    assert not f.property("opened") and not f.property("shownWritable")
    f.go({"view": "albums"}, "")  # closed already: nothing
    f.shut()
    f.open(paths[1])  # after the window closed: it can't look anything up
    assert f.property("message") == lyrics.NO_LOOKUPS


# ---------- Find lyrics, for an album (R17.4) ----------


def album_net(hold=None):
    """LRCLIB for Kindling: Song 2 timed, Song 3 nothing at all, Song 4 an instrumental."""
    return Recorded(
        (song_get(2), hold or recorded("lrclib/get")),
        (song_get(3), MISSING),
        (song_search(3), http.Answer(200, b"[]")),
        (song_get(4), recorded("lrclib/get-instrumental")),
    )


def kindling(root):
    return album_titled(root[1].read(), "Kindling")


@pytest.mark.slow
def test_find_lyrics_looks_up_the_albums_songs_without_lyrics_one_after_another(root, finds, qtbot):
    """R17.4, A7.2: a row for each song with none (Song 1 has its .lrc), each looked up in turn:
    what was found checked, "Not found" unchecked; Save writes the checked ones as one change,
    which Undo takes back."""
    music, _index, paths = root
    net = album_net()
    f = finds(AlbumLyrics, net)
    assert f.property("title") == "Find lyrics"
    f.openAlbum(kindling(root))
    assert f.property("progress")["text"] in ("Reading the album's songs…",
                                              "Looking up 1 of 3 songs: Song 2…")  # fmt: skip
    looked(f, qtbot)
    rows = f.property("rows")
    assert [(r["title"], r["state"], r["word"], r["checked"]) for r in rows] == [
        ("Song 2", "found", "Timed", True), ("Song 3", "none", "", False),
        ("Song 4", "found", "Instrumental", True),
    ]  # fmt: skip
    assert rows[0]["foundText"] == "Amazing grace, how sweet the sound"
    assert rows[1]["foundText"] == "Not found" and not rows[1]["checkable"]
    assert f.property("status") == "Found lyrics for 2 of 3 songs"
    assert f.property("about") == (
        "Kindling: its songs without lyrics, looked up on LRCLIB; what's found is checked"
    )
    assert f.property("sent") == found_online.SENT_MANY and f.property("saveLater") == ""
    assert f.property("saveLabel") == "Save 2 songs" and not f.property("canFindAgain")
    asked = [(u.split("?")[0].rsplit("/", 1)[1], u.split("track_name=Song+")[1][0])
             for u in net.urls]  # fmt: skip
    assert asked == [("get", "2"), ("get", "3"), ("search", "3"), ("get", "4")]
    f.toggle(1)  # not found: no checkbox
    f.toggle(9)  # no such row
    assert f.property("saveLabel") == "Save 2 songs"
    with qtbot.waitSignal(f.history_.messageChanged, timeout=WAIT):
        f.save()
    qtbot.waitUntil(lambda: not f.property("opened"), timeout=WAIT)
    folder = os.path.dirname(paths[0])
    with open(os.path.join(folder, "02.lrc"), encoding="utf-8") as saved:
        assert saved.read().startswith("[00:00.78] Amazing grace")
    with open(os.path.join(folder, "04.lrc"), encoding="utf-8") as saved:
        assert saved.read() == found_online.MARK + "\n"
    assert not os.path.exists(os.path.join(folder, "03.lrc"))
    message = f.history_.property("message")
    entry = history.read(history.folder_of(music), message["undo"])
    assert (entry.action, entry.description) == ("lyrics", "Find lyrics: 2 songs of Kindling")
    undone(f, qtbot)
    assert not os.path.exists(os.path.join(folder, "02.lrc"))
    assert not os.path.exists(os.path.join(folder, "04.lrc"))


@pytest.mark.slow
def test_cancel_stops_find_lyrics_at_once_what_was_found_stays_and_find_again_goes_on(
    root, finds, qtbot
):
    """R16.7, A7.2: Cancel stops at once; the rows found stay, the rest wait for Find again,
    which looks up only those."""
    go = threading.Event()

    def held(url):
        go.wait(WAIT / 1000)
        return recorded("lrclib/get")

    net = Recorded((song_get(2), recorded("lrclib/get")), (song_get(3), held),
                   (song_get(4), recorded("lrclib/get-instrumental")))  # fmt: skip
    f = finds(AlbumLyrics, net)
    try:
        f.openAlbum(kindling(root))
        qtbot.waitUntil(lambda: [r["state"] for r in f.property("rows")][1:2] == ["looking"],
                        timeout=WAIT)  # fmt: skip
        assert f.property("progress")["text"] == "Looking up 2 of 3 songs: Song 3…"
        assert f.property("saveLater") == "Finding lyrics…"
        f.cancel()
        looked(f, qtbot)
        assert [r["state"] for r in f.property("rows")] == ["found", "waiting", "waiting"]
        assert f.property("status") == "Stopped after 1 of 3 songs"
        assert f.property("canFindAgain") and f.property("message") == ""
        go.set()
        asked = len(net.urls)
        f.toggle(0)
        assert f.property("saveLater") == "Check a song to save its lyrics"
        f.findAgain()
        looked(f, qtbot)
        assert [r["state"] for r in f.property("rows")] == ["found"] * 3
        assert not any("Song+2" in u for u in net.urls[asked:])
        assert not f.property("rows")[0]["checked"]  # as it was left
    finally:
        go.set()


@pytest.mark.slow
def test_no_network_stops_find_lyrics_and_says_so_and_an_album_with_all_says_that(
    root, finds, qtbot
):
    f = finds(AlbumLyrics, Recorded(("lrclib.net", OSError("unreachable"))))
    f.openAlbum(kindling(root))
    looked(f, qtbot)
    assert f.property("message") == (
        "Couldn't reach lrclib.net. Check the connection and try again.")  # fmt: skip
    assert [r["state"] for r in f.property("rows")] == ["waiting"] * 3
    f.close()
    assert f.property("rows") == []
    folder = os.path.dirname(root[2][0])
    for n in (2, 3, 4):
        with open(os.path.join(folder, f"0{n}.lrc"), "w", encoding="utf-8") as lrc:
            lrc.write("[00:01.00]words\n")
    f.openAlbum(kindling(root))
    looked(f, qtbot)
    assert f.property("rows") == [] and f.property("message") == "Every song of Kindling has lyrics"
    asked = len(f.net_.urls)
    f.findAgain()
    looked(f, qtbot)
    assert len(f.net_.urls) == asked


@pytest.mark.slow
def test_find_lyrics_asks_first_while_lookups_are_off(root, finds, qtbot):
    net = album_net()
    f = finds(AlbumLyrics, net, online=settings.Online())
    f.openAlbum(kindling(root))
    assert f.property("question")["first"] == "Allow online lookups"
    assert f.property("rows") == [] and net.urls == []
    assert f.property("about") == (
        "The album's songs without lyrics, looked up on LRCLIB; what's found is checked"
    )
    f.allowLookups()
    looked(f, qtbot)
    assert len(f.property("rows")) == 3 and f.asked_ == ["allow"]


@pytest.mark.slow
def test_find_lyrics_saves_nothing_while_the_root_isnt_there_and_a_tours_step_opens_it(
    root, finds, qtbot
):
    f = finds(AlbumLyrics, album_net(), available=lambda: False)
    f.openAlbum(kindling(root))
    looked(f, qtbot)
    assert f.property("saveLater") == lyrics.NOT_THERE
    f.save()
    assert not f.property("saving")
    f.go({"view": "album", "albumLyrics": "Kindling"})
    assert f.property("opened") and f.property("shownWritable")
    looked(f, qtbot)
    assert len(f.property("rows")) == 3
    f.go({"view": "albums"})
    assert not f.property("opened") and f.property("rows") == []
    f.go({"view": "albums"})


@pytest.mark.slow
def test_a_song_whose_tags_cant_be_read_is_listed_and_said_so(root, finds, qtbot):
    with open(root[2][3], "wb") as broken:
        broken.write(b"not audio any more")
    f = finds(AlbumLyrics, album_net())
    f.openAlbum(kindling(root))
    looked(f, qtbot)
    row = f.property("rows")[2]
    assert (row["title"], row["foundText"]) == ("Song 4", "Its tags couldn't be read")


@pytest.mark.slow
def test_closing_the_window_stops_both_and_what_ends_after_changes_nothing(root, finds, qtbot):
    f = finds(AlbumLyrics, album_net())
    f.openAlbum(kindling(root))
    f.shut()
    f.openAlbum(kindling(root))
    assert f.property("message") == lyrics.NO_LOOKUPS and not f.property("finding")


# ---------- in the window ----------


@pytest.mark.slow
def test_find_online_and_find_lyrics_load_in_the_window_and_wait_on_a_read_only_root(
    tmp_path, qapp, qtbot, qtlog
):
    """R17.4 in the window, LRCLIB played back as the tour plays it: Find online… from the lyrics
    view's button (through the Lyrics bridge), an album's Find lyrics (its ⋯ menu's item, which
    calls openAlbum); every text in its box, no QML warning; a read-only root's Save waits, saying
    why (R1.5.2), while finding still runs."""
    import tree

    from musikata import app, layout

    music = tmp_path / "Music"
    folder = music / "Lumen Drift" / "Glass Harbor"
    folder.mkdir(parents=True)
    for n, title in enumerate(("Tidewater", "Undertow", "Parallax", "Small Hours"), 1):
        path = str(folder / f"{n:02d}.flac")
        demo.encode(path, "flac", 0.1, 330 + 40 * n)
        demo.tag(path, demo.Song(path, "flac", {"title": title, "artist": "Lumen Drift",
                                                "album": "Glass Harbor", "track": n}))  # fmt: skip
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(music), env, FakeClock(datetime.now(UTC)), lambda: ThreadPoolExecutor(1),
                 services=tour.Services)  # fmt: skip
    try:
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

        s.player.go({"queue": "Glass Harbor", "at": 1})
        s.now.go({"nowPlaying": "none"})
        words = s.lyrics
        words.toggle()
        qtbot.waitUntil(lambda: words.property("state") == lyrics.MISSING_STATE, timeout=WAIT)
        settled()
        assert find("findLyrics")[0].property("later") == ""
        words.findOnline()  # the button's click (LyricsPanel.qml)
        f = s.find_lyrics
        qtbot.waitUntil(lambda: f.property("opened") and not f.property("finding"), timeout=WAIT)
        settled()
        assert len(find("findLyricsVersion")) == 3
        assert layout.faults(s.window) == []
        assert find("saveFindLyrics")[0].property("later") == "Music root is readonly"
        assert find("findLyricsSent")[0].property("visible")
        f.close()
        f.go({"findLyrics": True}, words.shown_path())  # the tour's (N10): as writable
        qtbot.waitUntil(lambda: f.property("opened") and not f.property("finding"), timeout=WAIT)
        settled()
        assert find("saveFindLyrics")[0].property("later") == ""
        f.close()
        words.toggle()
        a = s.album_lyrics
        a.openAlbum(album_titled(s.index.read(), "Glass Harbor"))
        qtbot.waitUntil(lambda: a.property("opened") and not a.property("finding"), timeout=WAIT)
        settled()
        assert len(find("albumLyricsRow")) == 4
        assert layout.faults(s.window) == []
        assert find("saveAlbumLyrics")[0].property("later") == "Music root is readonly"
        a.close()
    finally:
        s.close()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    with open(os.path.join(ROOT, "src", "musikata", "qml", "AlbumPage.qml"), encoding="utf-8") as q:
        page = q.read()
    item = page[page.index('objectName: "findAlbumLyrics"') :][:400]
    assert "page.lyrics.openAlbum(page.album.id)" in item and "later:" not in item


def test_the_lrc_saved_is_what_edit_would_save():
    """Find online… saves through 8.4's save (lyrics.jobs_of): the same jobs Edit… makes."""
    loaded = lyrics.Loaded("/m/a/01.flac", None, None, False)
    (job,) = lyrics.jobs_of("lrc", "[00:01.00]x", loaded)
    assert job.path == "/m/a/01.lrc" and job.changes == {"image": core.lrc_bytes("[00:01.00]x")}
    both = lyrics.jobs_of("both", "x", replace_lrc(loaded, "/m/a/01.LRC"))
    assert [j.path for j in both] == ["/m/a/01.LRC", "/m/a/01.flac"]
    assert lyrics.jobs_of("lrc", "  ", loaded) == []


def replace_lrc(loaded, lrc):
    from dataclasses import replace

    return replace(loaded, lrc=lrc)
