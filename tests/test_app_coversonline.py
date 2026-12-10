"""Find covers online in the running app (src/musikata/coversonline.py, FindCoversDialog.qml;
R16.4.1, R16.2, R16.3, R16.7, R4.9): Needs attention's albums with no cover or a small one looked
up one after another, a row each with the best cover found, its size and release, its match in a
pill, and a checkbox on for a clear match; the progress, Cancel stopping at once, Find again;
R16.2's question while lookups are off; a failure said in R16.7's words; Save writing the checked
covers as one change, with Undo; and what the rows say, as plain functions.

The services are played back over the index (tour.Services, A7.8: four editions of each album,
their tracks its own songs, Salt & Ember's three named otherwise, a doubtful match; covers Qt
paints), through the online client, never the network.

Why: the dialog writes the covers of many albums at once; a doubtful match checked, a lookup that
runs on after Cancel, or a save that isn't one entry in the change history would change more than
the user chose, or more than Undo can put back."""

import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, FakeSleep
from waits import WAIT

from musikata import coversonline, tour
from musikata.albumart import Lookups, album_titled
from musikata.coversonline import FindCovers, Found, Row
from musikata.history import ChangeHistory
from musikata_core import art, attention, db, history, scanner, settings, tags
from musikata_core.online import covers, http

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

NOW = datetime(2026, 11, 25, 20, 45, 12, tzinfo=UTC)
ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
ALBUMS = (("Lumen Drift", "Glass Harbor"), ("Mara Okafor", "Kindling"),
          ("Mara Okafor", "Salt & Ember"))  # fmt: skip


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Three FLACs of each album, no cover, made once."""
    d = tmp_path_factory.mktemp("made")
    out = {}
    for artist, album in ALBUMS:
        for n in range(1, 5):
            path = str(d / f"{album}-{n}.flac")
            demo.encode(path, "flac", 0.1, 330 + 55 * n)
            demo.tag(path, demo.Song(path, "flac", {"title": f"Song {n}", "artist": artist,
                                                    "album": album, "albumartist": artist,
                                                    "track": n}))  # fmt: skip
            out.setdefault(album, []).append(path)
    return out


@pytest.fixture
def root(made, tmp_path):
    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    batch = []
    for artist, album in ALBUMS:
        folder = music / artist / album
        folder.mkdir(parents=True)
        for n, src in enumerate(made[album], 1):
            full = folder / f"{n:02d}.flac"
            shutil.copyfile(src, full)
            st = full.stat()
            t, info = tags.read(str(full))
            rel = f"{artist}/{album}/{n:02d}.flac"
            batch.append(scanner.Read(scanner.Seen(rel, st.st_size, st.st_mtime_ns), t, info, rel))
    index = db.Index(str(tmp_path / "musikata.db"))
    index.write(lambda c: scanner.write_batch(c, batch, {}, {})).result()
    yield str(music), index
    index.close()


class Watched:
    """The played-back services, every URL asked noted; with `hold`, a search for that album
    waits until `go` is set."""

    def __init__(self, read, hold=""):
        self.services = tour.Services(read)
        self.urls = []
        self.hold, self.go = hold, threading.Event()

    def __call__(self, url, headers, timeout):
        self.urls.append(url)
        if self.hold and self.hold.replace(" ", "+") in url:
            self.go.wait(WAIT / 1000)
        return self.services(url, headers, timeout)


def entries(index):
    c = index.read()
    return [attention.Entry(attention.COVER_NONE, f"{a}/{t}", t, a, album=album_titled(c, t))
            for a, t in ALBUMS]  # fmt: skip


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
    f = FindCovers(music, index.read, write, h, lookups, saved=saved.extend,
                   trash=lambda p: os.remove(p) or True, available=available)  # fmt: skip
    f.net_, f.asked_, f.history_, f.saved_ = net, asked, h, saved
    return f


def write(job):
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


@pytest.fixture
def found(root, qapp):
    f = make(root)
    yield f
    f.shut()
    f.history_.close()


def looked(f, qtbot):
    qtbot.waitUntil(lambda: not f.property("finding"), timeout=WAIT)


def shown(f):
    return [(r["title"], r["state"], r["word"], r["checked"]) for r in f.property("rows")]


@pytest.mark.slow
def test_each_album_is_looked_up_one_after_another_a_clear_match_checked(root, found, qtbot):
    """R16.4.1, A7.2: a row per album with its best cover, its size, release and match; checked
    when every song of the album was found on the release, unchecked when the match is
    doubtful; one album's requests all made before the next one's."""
    _music, index = root
    found.open(entries(index))
    assert found.property("opened") and found.property("finding")
    looked(found, qtbot)
    assert shown(found) == [
        ("Glass Harbor", "found", "Exact", True),
        ("Kindling", "found", "Exact", True),
        ("Salt & Ember", "found", "Doubtful", False),
    ]
    row = found.property("rows")[2]
    assert row["tip"] == "1 of 4 songs · lengths within 1 s" and row["tone"] == "warn"
    assert row["release"] == "Salt & Ember · 2015 · GB · CD" and row["foundText"] == "1200 × 1200"
    assert row["found"].startswith("image://foundcovers/") and row["currentText"] == "No cover"
    assert not found.images.requestImage(str(row["album"]), None, None).isNull()
    assert found.property("status") == "Found covers for 3 of 3 albums"
    assert found.property("sent") == covers.SENT_MANY and found.property("progress") == {}
    assert found.property("saveLabel") == "Save 2 albums" and found.property("saveLater") == ""
    searches = [i for i, u in enumerate(found.net_.urls) if "query=" in u]
    firsts = [found.net_.urls.index(u) for u in found.net_.urls if u.endswith("/1.jpg")]
    assert len(searches) == 3 and firsts[0] < searches[1] and firsts[1] < searches[2]
    # Glass Harbor's first release is Exact: none after it is fetched (A7.4's best can't be beaten)
    assert (
        sum("ws/2/release/" in u and "query=" not in u for u in found.net_.urls[: searches[1]]) == 1
    )


@pytest.mark.slow
def test_save_writes_the_checked_covers_as_one_change_that_undo_puts_back(root, found, qtbot):
    """R16.4.1, R5.3, R4.9: each checked album's songs get the cover, shrunk to embed, and its
    folder a cover.jpg at full size, in one entry of the change history."""
    music, index = root
    found.open(entries(index))
    looked(found, qtbot)
    found.toggle(0)  # Glass Harbor unchecked: left as it is
    found.toggle(2)  # the doubtful one checked by hand
    found.toggle(9)  # no such row: nothing
    assert found.property("saveLabel") == "Save 2 albums"
    with qtbot.waitSignal(found.history_.messageChanged, timeout=WAIT):
        found.save()
    qtbot.waitUntil(lambda: not found.property("opened"), timeout=WAIT)
    kindling = os.path.join(music, "Mara Okafor", "Kindling")
    assert art.sniff(tags.pictures(os.path.join(kindling, "01.flac"))[0].data).width == 1200
    with open(os.path.join(kindling, "cover.jpg"), "rb") as cover_jpg:
        assert art.sniff(cover_jpg.read()).width == 1200
    glass = os.path.join(music, "Lumen Drift", "Glass Harbor")
    assert tags.pictures(os.path.join(glass, "01.flac")) == []
    assert not os.path.exists(os.path.join(glass, "cover.jpg"))
    assert len(found.saved_) == 8
    message = found.history_.property("message")
    assert message["text"] == "Saved 10 files" and message["undo"]
    entry = history.read(history.folder_of(music), message["undo"])
    assert (entry.action, entry.description) == ("album-art", "Find covers online: 2 albums")
    with qtbot.waitSignal(found.history_.messageChanged, timeout=WAIT):
        found.history_.undoMessage()
    qtbot.waitUntil(lambda: found.history_.property("message").get("text", "").startswith(
        "Undone"), timeout=WAIT)  # fmt: skip
    assert tags.pictures(os.path.join(kindling, "01.flac")) == []
    assert not os.path.exists(os.path.join(kindling, "cover.jpg"))


def test_cancel_stops_the_lookup_at_once_what_was_found_stays_and_find_again_goes_on(
    root, qtbot, qapp
):
    """R16.7, A7.2: Cancel stops at once; the rows found stay, the others wait for Find again,
    which looks up only those."""
    _music, index = root
    net = Watched(index.read, hold="Kindling")
    f = make(root, net)
    try:
        f.open(entries(index))
        qtbot.waitUntil(lambda: f.property("rows")[1]["state"] == "looking", timeout=WAIT)
        assert f.property("progress")["text"] == "Looking up 2 of 3 albums: Kindling…"
        assert f.property("saveLater") == "Finding covers…"
        f.cancel()
        looked(f, qtbot)
        assert [r["state"] for r in f.property("rows")] == ["found", "waiting", "waiting"]
        assert f.property("status") == "Stopped after 1 of 3 albums"
        assert f.property("canFindAgain") and f.property("message") == ""
        net.go.set()
        asked = len(net.urls)
        f.findAgain()
        looked(f, qtbot)
        assert [r["state"] for r in f.property("rows")] == ["found"] * 3
        assert not any("Glass+Harbor" in u for u in net.urls[asked:])
    finally:
        net.go.set()
        f.shut()
        f.history_.close()


def test_many_albums_ask_first_while_lookups_are_off_and_send_nothing(root, qtbot, qapp):
    """R16.2: Allow online lookups and Not now, or Settings… for a service off on its own."""
    _music, index = root
    f = make(root, online=settings.Online())
    try:
        f.open(entries(index))
        assert f.property("question")["first"] == "Allow online lookups"
        assert f.net_.urls == [] and not f.property("finding")
        assert f.property("sent").startswith("Finding a cover sends")
        f.notNow()
        assert not f.property("opened")
        f.open(entries(index))
        f.allowLookups()
        looked(f, qtbot)
        assert f.asked_ == ["allow"] and len(shown(f)) == 3
        f.close()
        f.lookups.online = lambda: settings.Online(allowed=True, services={"musicbrainz": False})
        f.open(entries(index))
        assert f.property("question")["first"] == "Settings…"
        f.openSettings()
        assert f.asked_ == ["allow", "settings"] and not f.property("opened")
    finally:
        f.shut()
        f.history_.close()


def test_no_network_stops_and_says_so_and_an_album_not_found_says_why(root, qtbot, qapp):
    """R16.7: no network stops the lookup, said in its words, and nothing changes; an album the
    service has nothing for says so on its row."""
    _music, index = root
    f = make(root, lambda url, headers, timeout: (_ for _ in ()).throw(OSError("unreachable")))
    try:
        f.open(entries(index))
        looked(f, qtbot)
        assert f.property("message") == (
            "Couldn't reach musicbrainz.org. Check the connection and try again."
        )
        assert [r["state"] for r in f.property("rows")] == ["waiting"] * 3
        assert f.property("saveLater") == "Check an album to save its cover"
    finally:
        f.shut()
        f.history_.close()
    gone = entries(index) + [attention.Entry(attention.COVER_NONE, "X/Y", "Not here", "Nobody",
                                             album=999)]  # fmt: skip
    f = make(root)
    try:
        f.open(gone)
        looked(f, qtbot)
        assert (
            f.property("rows")[3]["foundText"]
            == "This album's songs aren't in the library any more"
        )
    finally:
        f.shut()
        f.history_.close()


@pytest.mark.slow
def test_nothing_is_saved_while_the_root_isnt_there_and_a_tours_step_opens_it(root, qtbot, qapp):
    _music, index = root
    f = make(root, available=lambda: False)
    try:
        f.open(entries(index))
        looked(f, qtbot)
        f.save()
        assert (
            f.property("message") == "Nothing can be saved while the music folder isn't available"
        )

        class Model:
            def entries_of(self, *kinds):
                return entries(index) if attention.COVER_NONE in kinds else []

        f.go({"findCovers": 2}, Model())
        assert len(f.property("rows")) == 2 and f.property("shownWritable")
        looked(f, qtbot)
        f.go({"view": "albums"}, Model())
        assert not f.property("opened") and f.property("rows") == []
        assert not f.property("shownWritable")
    finally:
        f.shut()
        f.history_.close()


def test_what_a_row_and_the_dialog_say():
    small = attention.Entry(attention.COVER_SMALL, "A/B", "B", "A", album=3, thumb="t",
                            width=300, height=300)  # fmt: skip
    row = coversonline.row_of(small)
    assert (row.album, row.current, row.current_text) == (3, "image://covers/t", "300 × 300")
    assert coversonline.row_of(attention.Entry(attention.COVER_NONE, "A/C", "C")).current == ""
    view = coversonline.row_view(Row(1, "B", ""), 4)
    assert (view["artist"], view["foundText"], view["checkable"]) == ("Unknown artist", "Waiting",
                                                                      False)  # fmt: skip
    none = coversonline.with_found(Row(1, "B", "A", checked=True), Found("Nothing found"))
    assert (none.state, none.why, none.checked) == ("none", "Nothing found", False)
    assert coversonline.row_view(none, 4)["foundText"] == "Nothing found"
    looking = coversonline.row_view(Row(1, "B", "A", state="looking"), 4)
    assert looking["foundText"] == "Looking…"
    assert coversonline.looking_text(2, 3, "Kindling") == "Looking up 2 of 3 albums: Kindling…"
    rows = [Row(1, "A", "", state="found"), Row(2, "B", "", state="none"), Row(3, "C", "")]
    assert coversonline.summary_text(rows, False) == "Found covers for 1 of 3 albums"
    assert coversonline.summary_text(rows, True) == "Stopped after 2 of 3 albums"
    assert coversonline.save_label(0) == "Save" and coversonline.save_label(1) == "Save 1 album"
    assert coversonline.description_of(3) == "Find covers online: 3 albums"


def test_a_cover_found_that_cant_be_used_says_why():
    scored = covers.Scored(None, None)  # never read: the image is refused first
    got = coversonline.found_of(covers.Best(scored, None, b"not an image"))
    assert got.data is None and got.why.startswith("The cover found can't be used: it isn't")


# ---------- in the window ----------


@pytest.mark.slow
def test_find_covers_online_and_find_online_load_in_the_window_and_wait_on_a_read_only_root(
    made, tmp_path, qapp, qtbot, qtlog
):
    """R16.4.1 and R16.4 in the window, the services played back as the tour plays them: every
    text in its box, no QML warning; a read-only root's Save waits, saying why (R1.5.2), while
    finding still runs."""
    import tree

    from musikata import app, layout

    music = tmp_path / "Music"
    for artist, album in ALBUMS:
        folder = music / artist / album
        folder.mkdir(parents=True)
        for n, src in enumerate(made[album], 1):
            shutil.copyfile(src, folder / f"{n:02d}.flac")
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(music), env, FakeClock(datetime.now(UTC)), lambda: ThreadPoolExecutor(1),
                 services=tour.Services)  # fmt: skip
    try:
        # the services' pace kept by a clock the test moves (A7.2), not waited out in real time
        clock = FakeClock()
        gate = http.Gate(settings.Online(allowed=True))
        s.art.lookups.client = http.Client(gate, tour.Services(s.index.read), None, clock,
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

        s.library.show("attention")
        model = s.library.property("attention")
        covers = (attention.COVER_NONE, attention.COVER_SMALL)
        qtbot.waitUntil(lambda: len(model.entries_of(*covers)) == 3, timeout=WAIT)
        model.choose("suggestions")  # decision 7: Suggestions, Ctrl+A, Find covers…
        model.selectAll()
        qtbot.waitUntil(lambda: bool(find("coversSelection")), timeout=WAIT)
        assert find("coversSelection")[0].property("later") == ""  # it writes nothing itself
        s.attention.actSelection("covers")  # the selection bar's button, as it calls it
        f = s.covers_online
        qtbot.waitUntil(lambda: f.property("opened") and not f.property("finding"), timeout=WAIT)
        settled()
        assert layout.faults(s.window) == []
        assert len(find("findCoversRow")) == 3
        assert find("saveFindCovers")[0].property("later") == "Music root is readonly"
        f.close()
        f.go({"findCovers": 3}, model)  # the tour's: as a writable root shows it (L15)
        qtbot.waitUntil(lambda: f.property("opened") and not f.property("finding"), timeout=WAIT)
        settled()
        assert find("saveFindCovers")[0].property("later") == ""
        f.close()
        a = s.art
        a.openAlbum(album_titled(s.index.read(), "Kindling"))
        qtbot.waitUntil(lambda: a.property("opened") and not a.property("loading"), timeout=WAIT)
        a.findOnline()
        qtbot.waitUntil(lambda: len(find("artCard")) == 4, timeout=WAIT)
        settled()
        assert layout.faults(s.window) == []
        assert find("saveArt")[0].property("later") == "Music root is readonly"
        assert find("artSent")[0].property("visible")
        a.close()
        a.go({"art": "Kindling", "online": True}, s.library)  # the tour's (T04): as writable
        qtbot.waitUntil(lambda: a.property("opened") and len(find("artCard")) == 4, timeout=WAIT)
        settled()
        assert find("saveArt")[0].property("later") == ""
        a.close()
    finally:
        s.close()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
