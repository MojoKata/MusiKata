"""The tour (src/musikata/tour.py; A1.6): every screen saved at the mockups' size and checked at
both sizes, then at 150 % text in the mockups' size (R18.3) and saved again under 150/, and at
200 % in it grown as the window's smallest grows (1707 x 1067), saved under 200/, after the scan
ends, and what runs past its box failing it; a run takes the screens of the state it started
in: the library, the first start (X01) or a root that isn't there (X02)."""

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock, fill
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage
from PySide6.QtQml import QQmlComponent, QQmlIncubator
from PySide6.QtQuick import QQuickItem
from waits import WAIT

from musikata import app, tour
from musikata.miniplayer import MARGIN

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                 FakeClock(), lambda: ThreadPoolExecutor(1))  # fmt: skip
    yield s
    s.close()


def run(shell, out, qtbot, only="", start=None, mini=None):
    codes = []
    t = tour.Tour(shell.window, shell.library, str(out), only, codes.append, mini=mini,
                  zoom=shell.zoom)  # fmt: skip
    (start or t.start)()
    qtbot.waitUntil(lambda: bool(codes), timeout=WAIT)
    return t, codes[0]


def shots(t):
    """The screens a tour saved, as paths under its folder."""
    return [os.path.relpath(p, t.out) for p in t.saved]


def both(*names):
    """Each screen's pictures: at 100 %, 150 % and 200 % text."""
    return [p for n in names for p in (f"{n}.png", f"150/{n}.png", f"200/{n}.png")]


def test_the_tours_200_pass_is_in_the_mockups_size_grown_as_the_windows_smallest():
    """R18.3: above 150 % the window's smallest grows with the scale (scaling.least_size); the
    200 % pass is in the mockups' size grown so, its views given the room they have at 150 %."""
    assert tour.shot_at(100) == tour.shot_at(150) == tour.SHOT
    assert tour.shot_at(200) == (1707, 1067)
    assert [text for _, text in tour.PASSES] == [100, 100, 150, 200]
    assert tour.PASSES[-1][0] == tour.shot_at(200)


# A tour whose screens open menus (N09, G01, M02) runs in a process of its own: its layout check
# walks their items, as the tour's own process does, and a test never reaches a popup's items from
# Python (testing.md). Run in pytest's process, the next test crashed about half the time on this
# host, walking its new window's items (tour.analyzers) into a wrapper PySide kept of one gone.
ALONE = """
import json, os, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.join(sys.argv[2], "tests"))
from fakes import FakeClock, fill
from PySide6.QtGui import QGuiApplication
qt = QGuiApplication([])
from musikata import app, tour

tmp, only, mini = sys.argv[1], sys.argv[3], sys.argv[4] == "mini"
os.makedirs(os.path.join(tmp, "Music"))
s = app.load(os.path.join(tmp, "Music"), {"MUSIKATA_DATA": os.path.join(tmp, "data"), "HOME": tmp},
             FakeClock(), lambda: ThreadPoolExecutor(1))
fill(s.index, [{"path": "a.flac", "title": "Signal Fires", "artist": "Lumen Drift"}])
s.library.reload()
codes = []
def done(code):
    codes.append(code)
    qt.exit()
t = tour.Tour(s.window, s.library, os.path.join(tmp, "tour"), only, done, zoom=s.zoom,
              mini=s.mini if mini else None)
t.start()
qt.exec()
print(json.dumps({
    "code": codes, "faults": t.faults, "saved": [os.path.relpath(p, t.out) for p in t.saved],
    "factor": s.zoom.factor, "size": [s.window.width(), s.window.height()],
    "layout": open(os.path.join(tmp, "tour", "layout.txt")).read(),
}), flush=True)
os._exit(0)  # not Python's teardown of the windows: not what is checked
"""


def alone(tmp_path, only="", mini=False):
    """A tour of the screens `only` names (all of them by default) over a library of one song, in
    a process of its own: what it said, as a dict."""
    src = os.pathsep.join(p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=src)
    argv = [sys.executable, "-c", ALONE, str(tmp_path), ROOT, only, "mini" if mini else ""]
    # a hang's limit: the whole tour takes a minute alone, two beside busy workers on CI's cores
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


# a few screens of the library's, each kind the tour takes: a list, Now Playing's Cymatic with its
# controls, a menu open (a popup's items walked), Settings. Every screen at every pass is the
# `tour` job's, on the demo library (ci.md), which gates a merge as tier 1 does: this proves the
# tour itself, its passes, its pictures and its check, in a tenth of the time
FEW = ("L03-songs", "N20-now-playing-cymatic-controls", "N09-sleep-timer", "S01-settings-tags")


def test_the_few_are_screens_of_the_librarys_tour():
    assert set(FEW) <= set(tour.screens("library"))


@pytest.mark.slow
def test_the_tour_saves_each_screen_and_passes_when_nothing_runs_past_its_box(tmp_path):
    ran = alone(tmp_path, only=",".join(FEW))
    assert ran["code"] == [0] and ran["faults"] == []
    assert ran["saved"] == both(*(n for n in tour.screens("library") if n in FEW))
    saved = [tmp_path / "tour" / p for p in ran["saved"]]
    assert os.path.getsize(saved[0]) > 1000
    # the 150 % pass is of the mockups' size too, the 200 % one of it grown, and it ends at 100 %
    assert QImage(str(saved[1])).size().toTuple() == tour.SHOT and ran["factor"] == 1
    assert QImage(str(saved[2])).size().toTuple() == tour.shot_at(200)
    assert ran["layout"] == ""
    assert tuple(ran["size"]) == tour.shot_at(200)  # the last pass's size


@pytest.mark.slow
def test_the_mini_players_screens_are_its_own_window_and_its_menu_on_a_desktop(tmp_path):
    """M01, M02 (R15): taken of the window as the mini player at its layout's size, the menu's
    window beside it, and their texts checked against their boxes too."""
    ran = alone(tmp_path, only="M01-mini-strip,M02-mini-player-menu", mini=True)
    assert ran["code"] == [0] and ran["faults"] == []
    assert ran["saved"] == both("M01-mini-strip", "M02-mini-player-menu")
    strip, large, largest, menu, _, _ = (QImage(str(tmp_path / "tour" / p)) for p in ran["saved"])
    assert largest.width() > large.width() > strip.width()  # the window at 150 % and 200 %
    room = 2 * tour.ROOM
    assert (strip.width(), strip.height()) == (576 + 2 * MARGIN + room, 76 + 2 * MARGIN + room)
    assert strip.pixelColor(2, 2) == tour.DESKTOP
    assert menu.height() > 246 + room  # the Remote, with its menu over it
    assert tour.desktop([]).isNull()


def test_it_waits_for_the_scan_and_fails_on_a_text_past_its_box(shell, tmp_path, qtbot):
    card = shell.window.findChild(QQuickItem, "rootCard")
    c = QQmlComponent(shell.engine)
    c.setData(b'import QtQuick\nText { text: "a root whose name runs out of its card" }', QUrl())
    text = c.create()
    text.setParentItem(card)
    (tmp_path / "Music" / "Undertow.flac").write_bytes(b"not audio")
    with qtbot.waitSignal(shell.library.scanningChanged, timeout=WAIT):
        shell.library.rescan()  # the scan adds its row (unreadable) before the shot
    t, code = run(shell, tmp_path / "tour", qtbot, only="L03-songs")
    assert code == 1
    assert any("runs past rootCard" in f for f in t.faults)
    assert shell.library.property("songs").total() == 1  # its search aside
    written = (tmp_path / "tour" / "layout.txt").read_text()
    assert "L03-songs at 1280 x 800" in written and "L03-songs at 1920 x 1040" in written


def test_a_failed_scan_fails_the_tour(shell, tmp_path, qtbot):
    shell.library.last = OSError("no worker processes today")
    t, code = run(shell, tmp_path / "tour", qtbot, only="L01-albums")
    assert code == 1 and t.faults[-1].startswith("the scan failed")


def test_only_names_screens_that_exist(shell, tmp_path):
    with pytest.raises(ValueError, match="no such screen: Z99"):
        tour.Tour(shell.window, shell.library, str(tmp_path), "L03-songs,Z99")


def test_a_screen_whose_covers_never_load_is_taken_anyway_and_fails(
    shell, tmp_path, qtbot, monkeypatch
):
    monkeypatch.setattr(tour, "loading", lambda item: True)
    monkeypatch.setattr(tour, "PATIENCE", 60)
    t, code = run(shell, tmp_path / "tour", qtbot, only="L01-albums")
    assert code == 1 and t.faults == ["L01-albums: covers still loading after 0 s"] * 4
    assert shots(t) == both("L01-albums")


def test_a_screen_whose_rows_are_never_made_is_taken_anyway_and_fails(
    shell, tmp_path, qtbot, monkeypatch
):
    monkeypatch.setattr(tour, "making", lambda window: True)
    monkeypatch.setattr(tour, "PATIENCE", 60)
    t, code = run(shell, tmp_path / "tour", qtbot, only="L01-albums")
    assert code == 1 and t.faults == ["L01-albums: QML still making items after 0 s"] * 4


def test_a_screen_whose_texts_keep_moving_is_taken_anyway_and_fails(
    shell, tmp_path, qtbot, monkeypatch
):
    looks = iter(range(1_000_000))
    monkeypatch.setattr(
        tour.layout, "where_texts_are", lambda window: [("x", next(looks), 0, 1, 1)]
    )
    monkeypatch.setattr(tour, "PATIENCE", 60)
    t, code = run(shell, tmp_path / "tour", qtbot, only="L01-albums")
    assert code == 1 and t.faults == ["L01-albums: texts still moving after 0 s"] * 4


def test_a_screen_is_taken_once_two_looks_find_its_texts_where_they_were(
    shell, tmp_path, qtbot, monkeypatch
):
    """A row laid out anew for a frame (its values over each other, L09 once on CI) is a passing
    state: the shot waits until the texts hold still, then the check runs as ever."""
    looks = []

    def where(window):
        looks.append(1)
        return [("x", min(len(looks), 3), 0, 1, 1)]  # moves twice, then holds

    monkeypatch.setattr(tour.layout, "where_texts_are", where)
    t, code = run(shell, tmp_path / "tour", qtbot, only="L01-albums")
    assert code == 0 and t.faults == [] and len(looks) >= 4


def test_what_qml_is_making_is_what_its_engine_still_incubates(shell, qtbot):
    """A list's rows past its edge are made a few each frame, asynchronously: a Row half made lays
    its texts over each other until it is complete, as L09's did on CI."""
    assert tour.making(shell.window) is False
    c = QQmlComponent(shell.engine)
    c.setData(b"import QtQuick\nRow { Repeater { model: 200; Text { text: index } } }", QUrl())
    made = QQmlIncubator(QQmlIncubator.IncubationMode.Asynchronous)
    c.create(made)
    assert tour.making(shell.window) is True
    qtbot.waitUntil(lambda: not tour.making(shell.window), timeout=WAIT)
    assert made.status() == QQmlIncubator.Status.Ready


def test_what_is_loading_is_what_a_visible_item_says(shell):
    root = shell.window.contentItem()
    assert tour.loading(root) is False
    root.setProperty("loading", True)
    assert tour.loading(root) is True
    root.setVisible(False)
    assert tour.loading(root) is False
    root.setVisible(True)


def test_each_screen_is_of_one_state_and_a_run_takes_those_of_its_own():
    states = {step.get("state", "library") for _, step in tour.STEPS}
    assert states == {"library", "first-run", "unavailable"}
    assert tour.screens("first-run") == [
        "X01-first-run", "S04-settings-first-start", "X10-first-run-pair",
        "X10-first-run-pair-words", "X10-first-run-pair-waiting", "X10-first-run-pair-paired",
    ]  # fmt: skip
    assert tour.screens("unavailable") == ["X02-root-unavailable"]
    assert tour.state_of(None) == "first-run"


def test_a_first_start_tours_its_window_alone(tmp_path, qtbot, qapp):
    first = app.first_start({"HOME": str(tmp_path), "MUSIKATA_DATA": str(tmp_path / "d")})
    codes = []
    t = tour.Tour(first.window, None, str(tmp_path / "tour"), "", codes.append, zoom=first.zoom,
                  prefs=first.prefs, first=first.first)  # fmt: skip
    t.start()
    qtbot.waitUntil(lambda: bool(codes), timeout=WAIT)
    assert codes == [0] and t.faults == []
    assert shots(t) == both("X01-first-run", "S04-settings-first-start", "X10-first-run-pair",
                            "X10-first-run-pair-words", "X10-first-run-pair-waiting",
                            "X10-first-run-pair-paired")  # fmt: skip
    first.close()


def test_a_root_that_isnt_there_tours_its_library_as_it_was(tmp_path, qtbot, qapp):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1))
    fill(s.index, [{"path": "a.flac", "title": "Signal Fires", "album": "Glass Harbor"}])
    s.close()
    shutil.rmtree(root)  # its drive unplugged (R2.10)
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), given=True)
    assert not root.exists() and s.library.property("available") is False
    t, code = run(s, tmp_path / "tour", qtbot, only="X02-root-unavailable,L01-albums")
    assert code == 0 and shots(t) == both("X02-root-unavailable")
    assert s.library.property("albumCountText") == "1 album"
    s.close()


# ---------- the online services, played back (T04, L15) ----------


def services(tmp_path):
    from musikata_core import db

    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, [{"path": f"MO/{album}/{n}.flac", "title": f"Song {n}", "artist": "Mara Okafor",
                  "albumartist": "Mara Okafor", "album": album, "track": n, "length": 200.0 + n,
                  "year": year}
                 for album, year in (("Kindling", None), ("Salt & Ember", 2018))
                 for n in range(1, 5)])  # fmt: skip
    return index, tour.Services(index.read)


def test_the_tours_services_find_four_editions_of_an_album_from_its_own_songs(tmp_path, qapp):
    """T04's releases: the album's own songs, a deluxe edition with two more, a year where the
    library has none; each with a front cover painted at the size asked for; nothing else is
    answered (A7.8: the tour never touches the network)."""
    from musikata_core import art
    from musikata_core.online import coverart, musicbrainz

    index, played = services(tmp_path)
    try:
        asked = musicbrainz.search_request("Mara Okafor", "Kindling").url
        found = musicbrainz.parse_search(played(asked, {}, 1).body)
        assert [(f.title, f.date, f.country, f.format, f.tracks) for f in found] == [
            ("Kindling", "2015", "GB", "CD", 4), ("Kindling", "2015", "US", "Digital Media", 4),
            ("Kindling (Deluxe)", "2016", "GB", "CD", 6), ("Kindling", "2015", "DE", "Vinyl", 4),
        ]  # fmt: skip
        release = musicbrainz.parse_release(
            played(musicbrainz.release_request(found[2].id).url, {}, 1).body
        )
        assert [(t.title, t.length) for t in release.tracks][:2] == [("Song 1", 201.0),
                                                                     ("Song 2", 202.0)]  # fmt: skip
        front = coverart.parse_images(played(coverart.images_request(found[0].id).url, {}, 1).body)
        assert front[0].front and sorted(front[0].copies) == [250, 500, 1200]
        preview = played(coverart.image_request(front[0].at(500)).url, {}, 1).body
        full = played(coverart.image_request(front[0].original).url, {}, 1).body
        assert art.sniff(preview).width == 500 and art.sniff(full).width == 1200
        salt = musicbrainz.search_request("Mara Okafor", "Salt & Ember").url
        doubtful = musicbrainz.parse_search(played(salt, {}, 1).body)[0]
        tracks = musicbrainz.parse_release(
            played(musicbrainz.release_request(doubtful.id).url, {}, 1).body
        ).tracks
        assert doubtful.date == "2018" and tracks[-1].title == "Song 4 (Live)"
        nothing = musicbrainz.search_request("Nobody", "Nothing").url
        assert musicbrainz.parse_search(played(nothing, {}, 1).body) == []
        assert played(musicbrainz.release_request("0" * 8 + "-0000-4000-8000-" + "0" * 12).url,
                      {}, 1).status == 404  # fmt: skip
        assert played(f"https://coverartarchive.org/release/{'1' * 8}-1111-4111-8111-"
                      f"{'1' * 12}", {}, 1).status == 404  # fmt: skip
        assert played("https://lrclib.net/api/get", {}, 1).status == 404
    finally:
        index.close()


@pytest.mark.slow
def test_the_tours_lyrics_are_lrclibs_shapes_over_the_librarys_own_songs(tmp_path):
    """N10's and L16's: timed by default, plain, an instrumental, nothing found, and N10's song,
    which `get` hasn't and `search` finds three versions of; never a song the library hasn't."""
    from musikata_core import db
    from musikata_core.online import lrclib
    from musikata_core.online import lyrics as found

    index = db.Index(str(tmp_path / "musikata.db"))
    titles = ("Tidewater", "Small Hours", "Harbor Lights (Reprise)", "Parallax", "Undertow")
    fill(index, [{"path": f"LD/{n}.flac", "title": t, "artist": "Lumen Drift",
                  "album": "Glass Harbor", "track": n}
                 for n, t in enumerate(titles, 1)])  # fmt: skip
    played = tour.Services(index.read)

    def get(title):
        answer = played(lrclib.get_request("Lumen Drift", title, "Glass Harbor", 1).url, {}, 1)
        return lrclib.parse_get(answer.body) if answer.status == 200 else answer.status

    def search(title):
        url = lrclib.search_request("Lumen Drift", title, "Glass Harbor").url
        return [found.version_of(r).kind for r in lrclib.parse_search(played(url, {}, 1).body)]

    try:
        timed = found.version_of(get("Tidewater"))
        assert timed.kind == found.TIMED and len(timed.first) == 2
        assert timed.found.album == "Glass Harbor" and timed.found.length > 60
        assert found.version_of(get("Small Hours")).kind == found.PLAIN
        assert found.version_of(get("Harbor Lights (Reprise)")).kind == found.INSTRUMENTAL
        assert get("Parallax") == 404 and search("Parallax") == []
        assert get("Undertow") == 404 and search("Undertow") == ["Timed", "Plain", "Timed"]
        assert search("Tidewater") == ["Timed"] and get("Not in the library") == 404
        assert played("https://lrclib.net/api/search", {}, 1).body == b"[]"
    finally:
        index.close()


def test_the_tours_covers_are_painted_as_t04_draws_them(qapp):
    from musikata_core import art

    for motif in ("sun", "rings", "target", "moon"):
        assert art.sniff(tour.cover_art(motif, 3, 64)) == art.ImageInfo("jpeg", 64, 64)


def test_the_tours_acoustid_recognises_the_files_heard_names_and_nothing_else(tmp_path, qapp):
    """T08: fpcalc played back, a fingerprint naming the file; AcoustID's answer naming the
    album's song on its first edition, in the shape it gives, with the score HEARD says; another
    fingerprint, or a file it doesn't name, recognised as nothing."""
    from musikata_core.online import acoustid, fingerprint, http, musicbrainz

    index, played = services(tmp_path)
    try:
        ran = tour.fingerprints(["fpcalc", "-json", "/x/untitled 03.mp3"], 5, http.Cancel())
        heard = fingerprint.parse(ran.out)
        assert tour.heard_of(heard.fingerprint) == "untitled 03.mp3" and heard.length == 200.0
        assert tour.heard_of("AQADtE") == tour.heard_of("TOUR!!") == ""
        asked = acoustid.lookup_request(heard.fingerprint, heard.length).url
        (match,) = acoustid.parse_lookup(played(asked, {}, 1).body)
        (recording,) = match.recordings
        assert match.score == 0.56 and recording.title == "Song 3"
        (release,) = recording.releases
        assert (release.title, release.group_type, release.country) == ("Kindling", "Album", "GB")
        fetched = musicbrainz.parse_release(
            played(musicbrainz.release_request(release.id).url, {}, 1).body
        )
        assert fetched.tracks[2].recording_id == recording.id
        other = fingerprint.parse(tour.fingerprints(["/x/track03.mp3"], 5, http.Cancel()).out)
        nothing = acoustid.lookup_request(other.fingerprint, 200).url
        assert acoustid.parse_lookup(played(nothing, {}, 1).body) == []
        gone = dict(tour.HEARD)
        tour.HEARD["track03.mp3"] = ("Nowhere", 0, 0.9)
        try:
            assert acoustid.parse_lookup(played(nothing, {}, 1).body) == []
        finally:
            tour.HEARD.clear()
            tour.HEARD.update(gone)
    finally:
        index.close()
