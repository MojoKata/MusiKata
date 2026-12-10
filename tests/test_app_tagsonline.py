"""Look up tags in the running app (src/musikata/tagsonline.py, LookUpTagsDialog.qml; R16.5,
R16.5.1, R16.9, R16.2, R16.3, R16.7, R4.9, R1.5.2): an album's MusicBrainz releases listed best
first with their pills, the best chosen and previewed as Infer from path previews, another chosen
and the preview following; the options; Save writing the songs checked with their MusicBrainz ids
as one change Undo puts back; R16.2's question; failures said in R16.7's words; Cancel; and what
the dialog says, as plain functions.

The services are played back over the index (tour.Services, A7.8: four editions of each album,
their tracks the album's own songs, a deluxe one with two more), through the online client, never
the network; MusicBrainz's search finding nothing is its own answer, recorded
(tests/data/online/musicbrainz/search-none.json, test_online_musicbrainz.py says when).

Why: this dialog writes what a service says into the user's files; a release the user didn't choose,
a value they asked to keep, a song the release hasn't, or a save that isn't one entry Undo can put
back would change more than the user chose."""

import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, FakeSleep, recorded
from waits import WAIT

from musikata import preview, tagsonline, tour
from musikata.albumart import Lookups, album_titled
from musikata.edittags import Song as EditSong
from musikata.edittags import lookup_later
from musikata.history import ChangeHistory
from musikata.tagsonline import LookUpTags
from musikata_core import attention, db, history, scanner, settings, tags
from musikata_core.online import covers, http, match, musicbrainz, tagging
from musikata_core.tags import tools

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

NOW = datetime(2026, 11, 25, 20, 45, 12, tzinfo=UTC)
ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
TIDE = ("Neap Tide", "Spring Tide", "Slack Water", "Moonpull")
# T05's odd ones: Slack Water lacks its year, Moonpull's artist is in lower case
ODD = {3: {"year": None}, 4: {"artist": "lumen drift"}}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Tide Tables' four FLACs, tagged as T05 draws them, and a single on no album, made once."""
    d = tmp_path_factory.mktemp("made")
    out = []
    for n, title in enumerate(TIDE, 1):
        path = str(d / f"{n:02d} - {title}.flac")
        demo.encode(path, "flac", 0.1, 330 + 55 * n)
        song = {"title": title, "artist": "Lumen Drift", "album": "Tide Tables",
                "albumartist": "Lumen Drift", "track": n, "tracktotal": 4, "year": 2022,
                "genre": ["Electronic"], **ODD.get(n, {})}  # fmt: skip
        demo.tag(path, demo.Song(path, "flac", song))
        out.append(path)
    single = str(d / "single.flac")
    demo.encode(single, "flac", 0.1, 990)
    demo.tag(single, demo.Song(single, "flac", {"title": "Loose", "artist": "Nobody"}))
    return out, single


@pytest.fixture
def root(made, tmp_path):
    songs, single = made
    music = tmp_path / "Music"
    folder = music / "Lumen Drift" / "Tide Tables"
    folder.mkdir(parents=True)
    (music / ".musikata").mkdir()
    batch = []
    for src in [*songs, single]:
        full = (folder if src != single else music) / os.path.basename(src)
        shutil.copyfile(src, full)
        st = full.stat()
        t, info = tags.read(str(full))
        rel = os.path.relpath(full, music).replace(os.sep, "/")
        batch.append(scanner.Read(scanner.Seen(rel, st.st_size, st.st_mtime_ns), t, info, rel))
    index = db.Index(str(tmp_path / "musikata.db"))
    index.write(lambda c: scanner.write_batch(c, batch, {}, {})).result()
    yield str(music), index
    index.close()


class Watched:
    """The played-back services, every URL asked noted; with `hold`, a release's fetch waits
    until `go` is set; with `offline`, no network at all."""

    def __init__(self, read, hold=False, offline=False):
        self.services = tour.Services(read)
        self.urls = []
        self.hold, self.offline, self.go = hold, offline, threading.Event()
        self.found = True

    def __call__(self, url, headers, timeout):
        self.urls.append(url)
        if self.offline:
            raise OSError("Network is unreachable")
        if not self.found and "query=" in url:
            return recorded("musicbrainz/search-none")
        if self.hold and "query=" not in url:
            self.go.wait(WAIT / 1000)
        return self.services(url, headers, timeout)


def make(root, net=None, online=None, available=lambda: True):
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
    look = LookUpTags(music, index.read, write, h, lookups, saved=saved.extend,
                      available=available)  # fmt: skip
    look.net_, look.asked_, look.history_, look.saved_ = net, asked, h, saved
    return look


def write(job):
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


@pytest.fixture
def look(root, qapp):
    f = make(root)
    yield f
    f.shut()
    f.history_.close()


def tide(index):
    return album_titled(index.read(), "Tide Tables")


def looked(f, qtbot):
    qtbot.waitUntil(lambda: f.property("opened") and not f.property("loading"), timeout=WAIT)


def rows(f):
    p = f.property("preview")
    return [p.row(i) for i in range(p.listed_count())]


def changed(f):
    """The rows whose cells change, each with its cells' old and new values."""
    return [(r["file"], cells) for r in rows(f)
            if (cells := [(c["old"], c["new"]) for c in r["cells"] if c["changed"]])]  # fmt: skip


def with_ids(f):
    """The rows changed by their MusicBrainz ids (a line under the file)."""
    return [r["file"] for r in rows(f) if [x["label"] for x in r["lines"]] == ["MusicBrainz ids"]]


def test_an_albums_releases_are_listed_best_first_and_the_best_is_previewed(root, look, qtbot):
    """R16.5, R16.5.1, T05: the releases that fit the album with how well each fits, the best
    chosen; the preview's rows, unchanged songs unchecked, each song's length beside its track's;
    the footer's counts and what was sent (R16.3)."""
    _music, index = root
    look.openAlbum(tide(index))
    assert look.property("opened") and look.property("loading")
    looked(look, qtbot)
    assert look.property("title") == "Look up tags · Tide Tables"
    assert look.property("about") == (
        "Releases on MusicBrainz that fit the 4 songs of this album. Nothing is written until you"
        " save.")  # fmt: skip
    releases = look.property("releases")
    assert [(r["title"], r["word"], r["chosen"]) for r in releases] == [
        ("Tide Tables", "Exact", True), ("Tide Tables", "Exact", False),
        ("Tide Tables", "Exact", False), ("Tide Tables (Deluxe)", "Close", False),
    ]  # fmt: skip
    assert releases[0]["line"] == "Lumen Drift · 2022 · GB · CD · Glasswork Records · 4 tracks"
    assert releases[3]["tip"] == "4 of 4 songs · 6 tracks · lengths within 1 s"
    assert (releases[0]["tone"], releases[3]["tone"]) == ("ok", "accent")
    assert changed(look) == [("03 - Slack Water.flac", [("(empty)", "2022")]),
                             ("04 - Moonpull.flac", [("lumen drift", "Lumen Drift")])]  # fmt: skip
    # none of the songs holds the release's ids yet (R16.9): each is changed, checked, by them
    first = rows(look)[0]
    assert first["changed"] and first["checked"] and first["extra"] == "0:00 · 0:00"
    assert with_ids(look) == [r["file"] for r in rows(look)] and len(rows(look)) == 4
    tip = first["lines"][0]["tip"]
    assert tip.startswith("Written:\nRelease: ") and tip.endswith("Now:\nNone")
    p = look.property("preview")
    assert [c["label"] for c in p.property("columns")] == ["#", "Title", "Artist", "Year"]
    assert p.property("extraHeading") == "Length · on release"
    assert look.property("footer") == "4 files · 6 changes · Undo puts them back"
    assert look.property("sent") == tagging.SENT and look.property("saveLabel") == "Save 4 files"
    look.toggle("save_ids")  # off: ids never count, the songs tagged right unchanged, unchecked
    assert with_ids(look) == [] and not rows(look)[0]["changed"]
    assert look.property("footer") == "2 files · 2 changes · Undo puts them back"
    assert look.property("saveLater") == ""
    assert sum("query=" in u for u in look.net_.urls) == 1  # the search, then each release


def test_choosing_another_release_and_each_option_changes_the_preview(root, look, qtbot):
    """R16.5, R16.5.1: the deluxe edition of a year later changes every song's year; Only fill
    empty tags keeps the artist the song has, while ids a song lacks are still written; Save
    MusicBrainz ids off leaves them out of the save; Keep my genres off has nothing to write when
    the release has no genres."""
    _music, index = root
    look.openAlbum(tide(index))
    looked(look, qtbot)
    look.choose(3)
    assert [r["chosen"] for r in look.property("releases")] == [False, False, False, True]
    assert [c for _f, cells in changed(look) for c in cells].count(("2022", "2023")) == 3
    look.choose(9)  # no such release: nothing
    look.choose(0)
    look.setOption("mode", "fill")
    assert [m["chosen"] for m in look.property("modes")] == [True, False]
    assert changed(look) == [("03 - Slack Water.flac", [("(empty)", "2022")])]
    assert len(with_ids(look)) == 4  # none had any: filled
    look.setOption("mode", "correct")
    look.toggle("keep_genres")
    assert look.property("checks") == [
        {"name": "keep_genres", "label": "Keep my genres", "on": False},
        {"name": "save_ids", "label": "Save MusicBrainz ids", "on": True},
    ]
    assert len(changed(look)) == 2  # the tour's releases have no genres
    jobs = look.property("preview").jobs()
    assert len(jobs) == 4 and all(j.changes["mbids"].album for j in jobs)
    look.toggle("save_ids")
    jobs = look.property("preview").jobs()
    assert len(jobs) == 2 and all("mbids" not in j.changes for j in jobs)
    look.toggle("nothing")  # not a checkbox: nothing
    with pytest.raises(ValueError, match="no such option"):
        look.setOption("tidy_case", True)


@pytest.mark.slow
def test_save_writes_the_songs_checked_with_their_ids_as_one_change_that_undo_puts_back(
    root, look, qtbot
):
    """R16.5.1, R3.8, R16.9, R4.9: the songs checked written through the batch, the release's and
    each recording's ids with their fields, in one entry of the change history; looked up again,
    a song with the release's ids is unchanged; Undo puts the old values and no ids back."""
    music, index = root
    look.openAlbum(tide(index))
    looked(look, qtbot)
    release_id = look.property("preview").jobs()[0].changes["mbids"].album
    with qtbot.waitSignal(look.history_.messageChanged, timeout=WAIT):
        look.save()
    qtbot.waitUntil(lambda: not look.property("opened"), timeout=WAIT)
    folder = os.path.join(music, "Lumen Drift", "Tide Tables")
    slack, _ = tags.read(os.path.join(folder, "03 - Slack Water.flac"))
    moon, _ = tags.read(os.path.join(folder, "04 - Moonpull.flac"))
    neap, _ = tags.read(os.path.join(folder, "01 - Neap Tide.flac"))
    assert slack.year == 2022 and moon.artist == "Lumen Drift"
    assert slack.mbids.album == release_id and neap.mbids.album == release_id
    assert neap.mbids.recording and neap.title == "Neap Tide"  # the tour's recordings' made-up ids
    assert len(look.saved_) == 4
    message = look.history_.property("message")
    entry = history.read(history.folder_of(music), message["undo"])
    assert (entry.action, entry.description) == (
        "look-up-tags", "Look up tags: Artist, Year and MusicBrainz ids on 4 songs")  # fmt: skip
    # looked up again: the song that holds the release's ids now is unchanged, unchecked (R16.9)
    look.openAlbum(tide(index))
    looked(look, qtbot)
    first = rows(look)[0]
    assert first["file"] == "01 - Neap Tide.flac" and not first["changed"] and not first["lines"]
    look.close()
    with qtbot.waitSignal(look.history_.messageChanged, timeout=WAIT):
        look.history_.undoMessage()
    qtbot.waitUntil(lambda: look.history_.property("message").get("text", "").startswith(
        "Undone"), timeout=WAIT)  # fmt: skip
    slack, _ = tags.read(os.path.join(folder, "03 - Slack Water.flac"))
    assert slack.year is None and slack.mbids == tags.MusicBrainzIds()


def test_looking_up_tags_while_lookups_are_off_asks_first_and_sends_nothing(root, qtbot, qapp):
    """R16.2: Allow online lookups and Not now, or Settings… for MusicBrainz off on its own."""
    _music, index = root
    f = make(root, online=settings.Online())
    try:
        f.openAlbum(tide(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        assert f.property("question")["first"] == "Allow online lookups"
        assert f.property("question")["text"] == f"Online lookups are off. {tagging.SENDS}."
        assert f.net_.urls == [] and f.property("sent") == tagging.SENDS + "."
        f.notNow()
        assert not f.property("opened")
        f.openAlbum(tide(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        f.allowLookups()
        looked(f, qtbot)
        assert f.asked_ == ["allow"] and len(f.property("releases")) == 4
        f.close()
        f.lookups.online = lambda: settings.Online(allowed=True, services={"musicbrainz": False})
        f.openAlbum(tide(index))
        qtbot.waitUntil(lambda: f.property("question") != {}, timeout=WAIT)
        assert f.property("question")["first"] == "Settings…"
        f.openSettings()
        assert f.asked_ == ["allow", "settings"] and not f.property("opened")
    finally:
        f.shut()
        f.history_.close()


def test_a_lookup_that_fails_says_which_in_r16_7s_words_and_nothing_changes(root, qtbot, qapp):
    """R16.7: no network, or nothing found, said in its words; nothing to save; Look up again
    asks again."""
    _music, index = root
    net = Watched(index.read, offline=True)
    f = make(root, net)
    try:
        f.openAlbum(tide(index))
        looked(f, qtbot)
        assert f.property("message") == (
            "Couldn't reach musicbrainz.org. Check the connection and try again."
        )
        assert f.property("releases") == [] and f.property("canFindAgain")
        assert f.property("saveLater") == "Nothing to save" and f.property("footer") == ""
        net.offline = False
        f.findAgain()
        looked(f, qtbot)
        assert len(f.property("releases")) == 4 and f.property("message") == ""
        net.found = False  # MusicBrainz's search finding nothing (recorded)
        f.close()
        f.openAlbum(tide(index))
        looked(f, qtbot)
        assert f.property("message") == "No release matches Tide Tables by Lumen Drift"
    finally:
        f.shut()
        f.history_.close()


def test_cancel_stops_the_lookup_at_once_and_nothing_changes(root, qtbot, qapp):
    """R16.7, A7.2: Cancel while it looks up stops it at once; Cancel again closes."""
    _music, index = root
    net = Watched(index.read, hold=True)
    f = make(root, net)
    try:
        f.openAlbum(tide(index))
        qtbot.waitUntil(lambda: f.property("status").startswith("Checking release"), timeout=WAIT)
        assert f.property("saveLater") == "Looking up…" and f.property("finding")
        f.cancel()
        net.go.set()
        qtbot.waitUntil(lambda: not f.property("finding"), timeout=WAIT)
        assert f.property("status") == "Stopped" and f.property("releases") == []
        assert f.property("canFindAgain")
        f.cancel()
        assert not f.property("opened")
    finally:
        net.go.set()
        f.shut()
        f.history_.close()


def test_it_opens_from_the_panels_songs_and_an_album_entry_and_waits_where_it_cant_save(
    root, qtbot, qapp
):
    """R16.5: the Edit tags panel's songs of one album, Needs attention's album entry; songs on
    no album say why; Save MusicBrainz ids as Settings says; Save waits while the root isn't
    there (R2.10); the tour's step opens it as a writable root shows it."""
    _music, index = root
    f = make(root, online=settings.Online(allowed=True, save_mbids=False), available=lambda: False)
    try:
        c = index.read()
        ids = [i for (i,) in c.execute("SELECT id FROM song WHERE album_id IS NOT NULL")]
        f.open_songs(ids[1:])
        looked(f, qtbot)
        assert f.property("title") == "Look up tags · Tide Tables"
        assert f.property("saveLater") == tagsonline.NOT_THERE
        # Save MusicBrainz ids starts as Settings says (R13.10, R16.9): off here
        assert [c["on"] for c in f.property("checks")] == [True, False]
        f.save()  # not while the root is gone
        assert f.property("opened") and not f.property("saving")
        loose = [i for (i,) in c.execute("SELECT id FROM song WHERE album_id IS NULL")]
        f.open_songs(loose)
        looked(f, qtbot)
        assert f.property("message") == tagsonline.NOT_ONE and f.net_.urls.count(
            next(u for u in f.net_.urls if "query=" in u)) == 1  # fmt: skip
        f.open(attention.Entry(attention.COVER_NONE, "LD/TT", "Tide Tables", album=tide(index)))
        looked(f, qtbot)
        assert len(f.property("releases")) == 4
        f.open(attention.Entry(attention.COVER_NONE, "X", "X"))  # no album: nothing
        f.go({"view": "folders", "lookUp": "Tide Tables"})
        looked(f, qtbot)
        assert f.property("shownWritable")
        f.go({"view": "albums"})
        assert not f.property("opened") and not f.property("shownWritable")
        f.openAlbum(999)
        looked(f, qtbot)
        assert f.property("message") == "This album's songs aren't in the library any more"
        f.close()
    finally:
        f.shut()
        f.history_.close()
    none = LookUpTags(root[0], index.read, write)  # no lookups: says so
    try:
        none.openAlbum(tide(index))
        looked(none, qtbot)
        assert none.property("message") == tagsonline.UNAVAILABLE
    finally:
        none.shut()


def test_what_look_up_tags_says():
    assert tagsonline.title_of("") == "Look up tags"
    assert tagsonline.about_text(1).startswith("Releases on MusicBrainz that fit the 1 song of")
    release = musicbrainz.Release("r", "", "A", "", "", "2020", "", "", "", "", "CD", "", "",
                                  (musicbrainz.Track(1, 1, "X", 60.0, "A", "", ""),))  # fmt: skip
    row = tagsonline.release_row(covers.Scored(release, match.Score(2, 1, 1)), False)
    assert row == {"title": "(no title)", "line": "A · 2020 · CD · 1 track", "word": "Doubtful",
                   "tip": "1 of 2 songs · 1 track", "tone": "warn", "chosen": False}  # fmt: skip
    assert tagsonline.description_of(["artist"], 1) == "Look up tags: Artist on 1 song"
    assert tagsonline.counts_text(0, 0) == "Nothing will change"
    assert preview.line_of("year", tags.Tags(), tags.Tags(year=2022)) == {
        "label": "Year", "tip": "Written:\n2022\n\nNow:\n(empty)"}  # fmt: skip
    ids = tags.MusicBrainzIds("r", "g", ("a", "b"), (), "", "t")
    assert tools.ids_text(ids) == (
        "Release: r\nRelease group: g\nAlbum artists: a, b\nTrack: t")  # fmt: skip
    assert tools.ids_text(tags.MusicBrainzIds()) == "None"
    assert tagsonline.ids_in("/no/such/song.flac") == tags.MusicBrainzIds()  # logged
    assert tagsonline.counts_text(1, 2, False) == (
        "1 file · 2 changes · the change history is off: no Undo"
    )
    options = tagging.Options(fill_only=True, keep_genres=False, save_ids=False)
    assert [m["chosen"] for m in tagsonline.modes_of(options)] == [True, False]
    assert [c["on"] for c in tagsonline.checks_of(options)] == [False, False]


def test_the_panels_look_up_tags_waits_until_its_songs_are_one_albums():
    one = [EditSong(i, f"{i}.flac", tags.Tags(), album_id=7) for i in range(2)]
    assert lookup_later(one, False, False) == ""
    assert lookup_later(one, True, False) == "Save or revert your changes first"
    assert lookup_later(one, False, True) == "A save is going on"
    two = [*one, EditSong(9, "9.flac", tags.Tags(), album_id=8)]
    assert lookup_later(two, False, False) == "Edit one album's songs to look up its tags"
    loose = [EditSong(9, "9.flac", tags.Tags())]
    assert lookup_later(loose, False, False) == lookup_later([], False, False) != ""


# ---------- in the window ----------


@pytest.mark.slow
def test_look_up_tags_loads_in_the_window_and_waits_on_a_read_only_root(
    made, tmp_path, qapp, qtbot, qtlog
):
    """R16.5 in the window, the services played back as the tour plays them, opened from the Edit
    tags panel's ⋯ menu: every text in its box, no QML warning; a read-only root's Save waits,
    saying why (R1.5.2), while looking up still runs; the tour's step shows it as writable."""
    import tree

    from musikata import app, layout

    songs, _single = made
    folder = tmp_path / "Music" / "Lumen Drift" / "Tide Tables"
    folder.mkdir(parents=True)
    for src in songs:
        shutil.copyfile(src, folder / os.path.basename(src))
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(tmp_path / "Music"), env, FakeClock(datetime.now(UTC)),
                 lambda: ThreadPoolExecutor(1), services=tour.Services)  # fmt: skip
    try:
        clock = FakeClock()
        gate = http.Gate(settings.Online(allowed=True))
        s.tags_online.lookups.client = http.Client(gate, tour.Services(s.index.read), None, clock,
                                                   FakeSleep(clock))  # fmt: skip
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

        s.edit.editAlbum(album_titled(s.index.read(), "Tide Tables"), None)
        qtbot.waitUntil(lambda: s.edit.property("count") == 4, timeout=WAIT)
        item = next(t for t in s.edit.property("tools") if t["name"] == "lookup")
        assert (item["label"], item["later"], item["writes"]) == ("Look up…", "", False)
        s.edit.runTool("lookup")
        f = s.tags_online
        looked(f, qtbot)
        settled()
        assert layout.faults(s.window) == []
        assert find("lookUpReleases")[0].property("count") == 4 and find("lookUpPreview")
        assert find("saveLookUp")[0].property("later") == "Music root is readonly"
        assert find("previewExtraHeading")[0].property("text") == "Length · on release"
        f.close()
        f.go({"view": "folders", "lookUp": "Tide Tables"})  # the tour's (T05): as writable
        looked(f, qtbot)
        settled()
        assert layout.faults(s.window) == []
        assert find("saveLookUp")[0].property("later") == ""
        shown = find("lookUpReleases")[0]  # three shown whole, the fourth scrolled to
        assert shown.property("count") == 4 and shown.height() == 3 * 56 - 10
        assert all(r.width() > 0 for r in find("lookUpRelease"))
        if os.environ.get("SHOT_"):
            s.window.grabWindow().save(os.environ["SHOT_"])
        f.close()
    finally:
        s.close()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
