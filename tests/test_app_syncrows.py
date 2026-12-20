"""The Sync group's grid in Needs attention (R20.23, L40-attention-sync): each listing's words,
its kind and its pills as plain functions; the page's model with the grid in it, under its chip and
under All, narrowed by the search and the kinds, its counts and its selection; and in the window,
the chip's menu, the rows on one line and on two, and the pills' contrast."""

import re

import pytest
import tree
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from test_app_problems import index, settled, shell  # noqa: F401  # fixtures
from waits import WAIT

from musikata import layout, syncrows, tour
from musikata import sync as sync_app
from musikata.attention import AttentionModel, chips_of
from musikata.syncrows import Who, kind_of, listed, menu_of, problem_of, row_of
from musikata_core.sync import aside, engine, listings, replica

DESKTOP, LAPTOP, MEDIA = "desktop", "laptop", "media-pc"
WHO = {
    DESKTOP: Who("Desktop", 1, 1),
    LAPTOP: Who("Laptop", 2, 2, True),
    MEDIA: Who("Media-PC", 3, 3),
}
GULL = "LD/TT/01.flac"


def listing(field, *rows, songs=((GULL, "h"),), key=None, ahead=False, lid="", at=100):
    """A listing of `field`: each of `rows` a value and the computers that set it, latest first."""
    made = tuple(
        listings.Row(
            v, tuple(cs), tuple((c, 1) for c in cs), (at - n) if cs else None, songs, n == 0
        )
        for n, (v, cs) in enumerate(rows)
    )
    return listings.Listing(lid or f"{field}{key}{at}", field, made, tuple(songs), key, ahead)


def missing(n, lid="m"):
    songs = tuple((f"gone/{i:02}.flac", "h") for i in range(n)) if n > 1 else ((GULL, "h"),)
    return listing("missing", ("missing", [DESKTOP]), songs=songs, key=DESKTOP, lid=lid)


MANY = tuple((f"old/{i:04}.flac", "h") for i in range(1204))


# ---------- the words ----------


@pytest.mark.parametrize(
    "x, kind, said",
    [
        (listing("year", (1, [LAPTOP]), (2, [DESKTOP])), "changed",
         "Year changed on two computers"),
        (listing("year", (1, [LAPTOP]), (2, [DESKTOP]), (3, [MEDIA])), "changed",
         "Year changed on 3 computers"),
        (listing("year", (1, [LAPTOP]), (2, [DESKTOP]), (3, [])), "changed",
         "Year changed on two computers"),  # the value from before has no computer
        (listing("rating", (1, [LAPTOP]), (2, [DESKTOP])), "changed",
         "Rating changed on two computers"),
        (listing("cover", (1, [LAPTOP]), (2, [DESKTOP])), "changed",
         "Cover changed on two computers"),
        (listing("outside", (1, [LAPTOP]), (2, [DESKTOP])), "changed",
         "Other tags changed on two computers"),
        (listing("a_new_tag", (1, [LAPTOP]), (2, [DESKTOP])), "changed",
         "A_new_tag changed on two computers"),
        (listing("year", (1, [LAPTOP]), (2, []), ahead=True), "changed",
         "Year changed while Laptop's clock was ahead"),
        (listing("place", (1, [LAPTOP]), (2, []), ahead=True), "moved",
         "Moved while Laptop's clock was ahead"),
        (listing("year", (1, [LAPTOP]), (2, [LAPTOP])), "changed", "Year changed on Laptop"),
        (listing("place", ("a", [LAPTOP]), ("b", [DESKTOP])), "moved", "Moved on two computers"),
        (listing("files", ("", [LAPTOP]), ("", [DESKTOP])), "files", "Two files for one song"),
        (listing("files", ("", [LAPTOP]), ("", [DESKTOP]), ("", [MEDIA])), "files",
         "3 files for one song"),
        (listing("trash", ("tags", [LAPTOP]), ("trash", [DESKTOP])), "trashed",
         "Moved to trash on Desktop, edited on Laptop"),
        (listing("trash", ("replace", [LAPTOP]), ("move", [MEDIA]), ("trash", [DESKTOP])),
         "trashed", "Moved to trash on Desktop, moved on Media-PC, replaced on Laptop"),
        (listing("trash", ("rating", [LAPTOP, MEDIA]), ("trash", [DESKTOP])), "trashed",
         "Moved to trash on Desktop, edited on Laptop and Media-PC"),
        (listing("trash", ("trash", [DESKTOP]), ("file", [LAPTOP])), "trashed",
         "Moved to trash on Desktop, added on Laptop"),
        (missing(1), "missing", "Missing on Desktop"),
        (missing(21), "missing", "Desktop is missing 21 songs"),
        (listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP), "removed",
         "Laptop removed 1,204 songs"),
        (listing("alone", ("alone", [LAPTOP])), "differs", "Only on this computer"),
        (listing("apply", ({"reason": "in use"}, [])), "apply", "A change couldn't be applied"),
        (listing("name", ("colon", [LAPTOP]), key=LAPTOP), "named", "Can't be named on Laptop"),
        (listing("name", ("colon", [LAPTOP]), songs=MANY[:14], key=LAPTOP), "named",
         "Can't be named on Laptop: 14 songs"),
        (listing("year", (1, ["gone"]), (2, ["gone"])), "changed",
         "Year changed on another computer"),
    ],
)  # fmt: skip
def test_each_listing_says_its_problem_in_words_under_its_kind(x, kind, said):
    assert kind_of(x) == kind and problem_of(x, WHO) == said
    assert kind in syncrows.KINDS


def test_a_row_names_its_song_and_its_computers_in_the_clusters_order():
    songs = {GULL: syncrows.Song(7, "Neap Tide", "Lumen Drift")}
    r = row_of(listing("year", (1, [MEDIA]), (2, [LAPTOP, DESKTOP])), songs, WHO)
    assert (r.title, r.artist, r.songs, r.time) == ("Neap Tide", "Lumen Drift", (7,), 100)
    assert r.pills == (("Desktop", 1), ("Laptop", 2), ("Media-PC", 3))
    assert r.text == "Neap Tide · Lumen Drift: Year changed on 3 computers"
    gone = row_of(missing(1), {}, WHO)  # a file the index lacks: by its name
    assert gone.text == "01: Missing on Desktop" and gone.songs == ()
    removed = row_of(listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP), songs, WHO)
    assert removed.text == "Laptop removed 1,204 songs" and len(removed.words) == 1204
    stranger = row_of(listing("year", (1, ["x"]), (2, [DESKTOP])), songs, WHO)
    assert stranger.pills == (("Desktop", 1), ("Another computer", 0))  # last, its name unknown
    two = listing("year", (1, [LAPTOP]), (2, [DESKTOP]), songs=((GULL, "h"), ("b.flac", "i")))
    assert row_of(two, songs, WHO).text == "2 songs: Year changed on two computers"


@pytest.mark.parametrize(
    "field, key, title, said",
    [
        ("list", "Playlists/Road Trip.m3u8", "Road Trip", "Playlist changed on two computers"),
        ("rule", "Playlists/Best.m3u8", "Best", "Rule changed on two computers"),
        ("excluded", "Kids/Vol. 1", "Vol. 1", "Skipped folder changed on two computers"),
        ("setting", "tags.rating_scale", "Rating scale in files",
         "Setting changed on two computers"),
        ("setting", "a.later", "a.later", "Setting changed on two computers"),
        ("colour", "DESKTOP", "Desktop", "Color changed on two computers"),
        ("dismissed", "k", "", "Ignored problem changed on two computers"),
    ],
)  # fmt: skip
def test_a_value_beside_the_files_is_named_by_what_it_is_of(field, key, title, said):
    r = row_of(listing(field, (1, [LAPTOP]), (2, [DESKTOP]), songs=(), key=key), {}, WHO)
    assert (r.kind, r.title, r.artist, r.problem) == ("changed", title, "", said)


def test_the_listings_shown_are_each_once_and_the_card_counts_the_same():
    x, hold = listing("year", (1, [LAPTOP]), (2, [DESKTOP]), lid="x"), missing(21, "hold")
    folder = replica.Shown(
        kept=(x, hold), holds=(hold,), unnamed=(listing("name", ("c", [LAPTOP]), lid="n"),),
        listed=(aside.Change("a.flac", "h", "in use"), aside.Change("b.flac", "", "name")),
        alone=("c.flac",),
    )  # fmt: skip
    found = listed(folder, LAPTOP)
    assert sorted(y.field for y in found) == ["alone", "apply", "apply", "missing", "name", "year"]
    assert sync_app.look_count(folder) == len(found) == 6
    assert listed(None) == [] and sync_app.look_count(None) == 0


def test_the_menu_lists_all_and_the_kinds_that_have_a_row_each_with_its_count():
    n = dict.fromkeys(syncrows.KINDS, 0) | {"all": 1214, "changed": 1213, "missing": 1}
    menu = [k for k in menu_of(n, "missing").values() if k["listed"]]
    assert [(k["label"], k["count"], k["checked"]) for k in menu] == [
        ("All", "1,214", False), ("Changed", "1,213", False), ("Missing", "1", True)]  # fmt: skip
    chips = chips_of({"sync": 1214, "sync:missing": 1}, "sync", True, "missing")
    (chip,) = [c for c in chips if c["menu"]]
    assert chip["label"] == "Missing (1)" and chip["name"] == "sync" and chip["chosen"]
    assert not [c for c in chips_of({}, "all") if c["menu"]]  # not paired: no chip


def test_the_computers_are_the_clusters_in_their_colors_and_those_heard_of():
    from test_app_sync import snap, standing, state

    assert sync_app.who_of(None) == {}
    s = state(snap(), cluster=standing())
    who = sync_app.who_of(s)
    (this,) = [w for w in who.values() if w.this]
    assert sorted(w.color for w in who.values()) == sorted({w.color for w in who.values()})
    i = next(k for k, w in who.items() if w is this)
    s = state(snap(), cluster=standing(), colors=((i.upper(), "lime"),))
    assert sync_app.who_of(s)[i].color == sync_app.COLORS.index("lime")
    assert isinstance(s, engine.State)


# ---------- the page's model ----------


def rows(model):
    """Each row: its type, and its words."""
    out = [model.row(i) for i in range(model.rowCount())]
    return [(r["type"], r["line"] if r["type"] == "sync" else r["title"]) for r in out]


def grid(model):
    return [t for kind, t in rows(model) if kind == "sync"]


FIVE = [
    listing("year", (1, [LAPTOP]), (2, [DESKTOP]), lid="year", at=500),
    listing("rating", (1, [LAPTOP]), (2, [DESKTOP]), lid="stars", at=400,
            songs=(("LD/TT/02.flac", "h"),)),
    listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP, lid="gone", at=300),
    missing(1),
    listing("place", ("a", [LAPTOP]), ("b", [MEDIA]), lid="moved", at=90,
            songs=(("MO/K/01.flac", "h"),)),
]  # fmt: skip
WORDS = ["Neap Tide · Lumen Drift: Year changed on two computers",
         "Spring Tide · Lumen Drift: Rating changed on two computers",
         "Laptop removed 1,204 songs", "Neap Tide · Lumen Drift: Missing on Desktop",
         "Kindling · Mara Okafor: Moved on two computers"]  # fmt: skip


@pytest.fixture
def model(index, qapp):  # noqa: F811
    m = AttentionModel(index.read)
    m.refresh()
    return m


def chip(model, name="sync"):
    return next((c for c in model.property("chips") if c["name"] == name), None)


def test_under_its_chip_every_problem_is_a_row_the_latest_first(model):
    problems = model.total()
    assert chip(model) is None  # not paired
    model.set_sync([], WHO, True)
    assert chip(model)["label"] == "Sync" and model.total() == problems
    model.set_sync(FIVE, WHO, True)
    assert chip(model)["label"] == "Sync (5)" and model.total() == problems + 5
    assert chip(model, "all")["label"] == f"All ({problems + 5})"
    model.choose("sync")
    assert grid(model) == WORDS and model.rowCount() == 5 and model.shown() == 5
    assert model.row(0)["first"] and model.row(4)["last"] and not model.row(1)["first"]
    assert model.row(1)["pills"] == [
        {"name": "Desktop", "color": 1},
        {"name": "Laptop", "color": 2},
    ]
    assert model.property("coveredText") == "3 songs"  # those the index holds, each once
    model.set_sync(FIVE, WHO, False)  # left sync, its listings still to settle
    assert chip(model)["label"] == "Sync (5)"
    model.set_sync([], WHO, False)
    assert chip(model) is None and model.empty_text() == "No problems under Sync"


def test_under_all_it_is_a_section_of_three_rows_then_the_rest_in_place(model):
    before = rows(model)
    model.set_sync(FIVE, WHO, True)
    after = rows(model)
    assert after[: len(before)] == before
    assert after[len(before) :] == [("head", "Sync"), *(("sync", w) for w in WORDS[:3]),
                                    ("more", "…and 2 more")]  # fmt: skip
    assert model.row(len(before))["line"] == "5"
    model.expand(model.rowCount() - 1)
    assert rows(model)[len(before) + 1 :] == [("sync", w) for w in WORDS]
    assert model.row(model.rowCount() - 1)["last"]
    model.choose("names")
    assert grid(model) == []


def test_the_search_and_the_kinds_narrow_it_and_say_how_many_are_left(model):
    model.set_sync(FIVE, WHO, True)
    model.choose("sync")
    model.set_search("neap")
    assert grid(model) == [WORDS[0], WORDS[3]]
    assert model.property("coveredText") == "2 of 5"
    model.set_search("old/0007 nothing")
    assert grid(model) == [] and "match" in model.empty_text()
    model.set_search("0007")  # one of the songs removed
    assert grid(model) == [WORDS[2]]
    model.set_search("")
    model.chooseKind("changed")
    assert grid(model) == WORDS[:2] and chip(model)["label"] == "Changed (2)"
    assert model.property("coveredText") == "2 of 5"
    menu = model.property("syncMenu")
    assert {k: v["checked"] for k, v in menu.items() if v["listed"]} == {
        "all": False, "changed": True, "moved": False, "missing": False, "removed": False,
    }  # fmt: skip
    model.set_sync(FIVE[2:], WHO, True)  # the last of the kind settled: every row again
    assert grid(model) == WORDS[2:] and chip(model)["label"] == "Sync (3)"
    model.chooseKind("missing")
    model.choose("all")
    model.choose("sync")  # another chip, then Sync: its kinds all listed
    assert len(grid(model)) == 3
    model.choose("all")
    model.set_search("kindling")
    assert ("head", "Sync") in rows(model) and grid(model) == [WORDS[4]]
    with pytest.raises(ValueError):
        model.chooseKind("nothing")


def test_a_row_is_selected_by_a_click_or_the_keys_and_the_songs_let_go(model):
    k = Qt.Key
    up, down, end, home, esc = (
        int(x) for x in (k.Key_Up, k.Key_Down, k.Key_End, k.Key_Home, k.Key_Escape)
    )
    model.set_sync(FIVE, WHO, True)
    song = next(i for i in range(model.rowCount()) if model.song_at(i) is not None)
    model.click(song, False, False)
    assert model.selected_songs()
    first = next(i for i in range(model.rowCount()) if model.sync_at(i) is not None)
    model.click(first, False, False)
    assert model.selected_songs() == [] and model.sync_selected() == "year"
    assert model.songs_at(first) == [] and model.heading_at(first) is None
    assert model.press(down, 0, 5) == first + 1 and model.sync_selected() == "stars"
    model.click(song, False, False)  # a song again: the grid's let go
    assert model.sync_selected() == "" and model.selected_songs()
    model.choose("sync")
    assert model.press(down, 0, 5) == 0  # none yet: the first
    assert model.press(end, 0, 5) == 4 and model.press(down, 0, 5) == 4
    assert model.press(up, 0, 5) == 3 and model.press(home, 0, 5) == 0
    model.set_sync(FIVE[1:], WHO, True)  # its problem settled
    assert model.sync_selected() == ""
    model.press(down, 0, 5)
    assert model.press(esc, 0, 5) == -1 and model.sync_selected() == ""
    model.show_sync("Kindling")
    assert model.sync_selected() == "moved"


def test_the_same_listings_again_change_nothing_and_a_scan_reads_their_names_anew(model, index):  # noqa: F811
    changed = []
    model.set_sync(FIVE, WHO, True)
    model.modelReset.connect(lambda: changed.append(1))
    model.set_sync(list(FIVE), dict(WHO), True)
    assert changed == []
    index.write(
        lambda c: c.execute("UPDATE song SET title = 'Low' WHERE path = ?", (GULL,))
    ).result()
    model.refresh()
    model.choose("sync")
    assert grid(model)[0] == "Low · Lumen Drift: Year changed on two computers"


def test_a_group_of_thousands_is_made_off_the_windows_thread_and_listed_at_once(
    index,  # noqa: F811
    qapp,
    qtbot,
):
    """R20.23: thousands open as quickly as three. Why: a first pairing lists a row a song."""
    model = AttentionModel(index.read)
    model.refresh()
    many = [listing("year", (1, [LAPTOP]), (2, [DESKTOP]), lid=f"{i}", at=i,
                    songs=((f"x/{i}.flac", "h"),)) for i in range(5000)]  # fmt: skip
    model.set_sync(many, WHO, True)
    assert model.total() < 5000  # still to come
    qtbot.waitUntil(lambda: model.total() >= 5000, timeout=WAIT)
    model.choose("sync")
    assert model.rowCount() == 5000 and len(model._made) == 0  # a row is made as it is shown
    model.set_sync([], WHO, True)
    assert model.rowCount() == 0


# ---------- the pills' colors ----------


def _light(color):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(color[0]) + 0.7152 * lin(color[1]) + 0.0722 * lin(color[2])


def test_every_computers_name_reads_on_its_pill_in_both_themes():
    """R18.4's 4.5:1, over the pill's own tint, which lies on the surface on any row."""
    theme, pill = tree.qml("Theme.qml"), tree.qml("ComputerPill.qml")
    dark = re.search(r"var computers: (\[.*?\])", theme)[1]
    light = re.search(r"var computerInks: dark \? computers : (\[.*?\])", theme)[1]
    tints = re.search(r"Theme\.dark \? ([\d.]+) : ([\d.]+)", pill)
    surface = re.search(r'color surface: dark \? "(#\w+)" : "(#\w+)"', theme)
    for inks, tint, under in ((dark, tints[1], surface[1]), (light, tints[2], surface[2])):
        colors = re.findall(r"#\w{6}", inks)
        assert len(colors) == len(sync_app.COLORS) == len(set(colors))
        base = bytes.fromhex(under[1:])
        for c in colors:
            ink, t = bytes.fromhex(c[1:]), float(tint)
            on = [a * t + b * (1 - t) for a, b in zip(ink, base, strict=True)]
            a, b = sorted((_light(ink), _light(on)), reverse=True)
            assert (a + 0.05) / (b + 0.05) >= 4.5, c


# ---------- in the window ----------


def find(shell, name):  # noqa: F811
    return tree.named(shell.window.contentItem(), name, visible=True)


def click(shell, item):  # noqa: F811
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


@pytest.mark.slow
def test_the_chip_opens_its_kinds_and_the_rows_fit_one_line_or_two(shell, qtbot, qtlog):  # noqa: F811
    """L40 in the window: Sync clicked lists its rows and opens the menu of kinds; a kind picked
    there narrows it; a long song's row is the song over the problem; a click selects a row."""
    lib = shell.library
    long = listing("trash", ("tags", [LAPTOP]), ("move", [MEDIA]), ("trash", [DESKTOP]), lid="long",
                   at=900, songs=(("MO/" + "A very long name " * 6 + ".flac", "h"),))  # fmt: skip
    page_ = lib.property("attention")
    page_.set_sync([long, *FIVE], WHO, True)
    lib.show("attention")
    settled(shell, qtbot)
    qtbot.waitUntil(lambda: page_.property("chips")[9]["label"] == "Sync (6)", timeout=WAIT)
    (button,) = find(shell, "attentionChip-sync")
    chips_ = find(shell, "attentionChips")[0]
    chips_.setProperty("contentX", max(0, chips_.property("contentWidth") - chips_.width()))
    settled(shell, qtbot)
    click(shell, button)
    menu = shell.window.findChild(object, "syncKinds")
    qtbot.waitUntil(lambda: menu.property("opened"), timeout=WAIT)
    kinds = [i for i in tree.walk(menu.property("contentItem"))
             if i.objectName().startswith("syncKind-") and i.isVisible()]  # fmt: skip
    assert len(kinds) == 6  # All and the five kinds it has
    (button,) = find(shell, "attentionChip-sync")  # made anew as it was chosen
    left = button.mapToScene(QPointF(0, 0)).x()
    over = menu.property("parent").mapToScene(QPointF(menu.property("x"), 0)).x()
    assert over == pytest.approx(min(left, shell.window.width() - menu.property("width")), abs=1)
    settled(shell, qtbot)
    qtbot.waitUntil(lambda: len(find(shell, "syncRow")) == 6, timeout=WAIT)
    heights = {round(r.height()) for r in find(shell, "syncRow")}
    assert heights == {36, 54}
    assert len(find(shell, "syncPills")) == 6
    assert layout.faults(shell.window) == []
    page_.chooseKind("missing")
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not menu.property("visible"), timeout=WAIT)
    settled(shell, qtbot)
    (row,) = find(shell, "syncRow")
    click(shell, row)
    assert page_.sync_selected() == "m"
    page_.choose("all")
    settled(shell, qtbot)
    assert layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_a_window_closed_after_the_counts_changed_leaves_nothing_to_crash(shell, qtbot):  # noqa: F811
    """Why: the menu's rows were made anew with every count, and those let go of were deleted once
    their window was gone: Qt crashed."""
    from PySide6.QtCore import QCoreApplication, QEvent

    page_ = shell.library.property("attention")
    shell.library.show("attention")
    settled(shell, qtbot)
    for n in range(1, len(FIVE) + 1):
        page_.set_sync(FIVE[:n], WHO, True)
    settled(shell, qtbot)
    shell.release_window()  # as Keep running when no window is open does
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qtbot.wait(50)


@pytest.mark.slow
def test_syncs_listings_reach_the_page_as_they_change(shell):  # noqa: F811
    """The wiring (`app.follow_sync`), over the tour's L40 on Laptop."""
    page_ = shell.library.property("attention")
    assert chip(page_) is None
    toured, name, _ = tour.sync_shown("L40", shell.sync.now())
    shell.sync.go(toured, name)
    assert chip(page_)["label"] == "Sync (8)"
    page_.choose("sync")
    assert grid(page_)[5] == "Laptop removed 1,204 songs"
    assert shell.sync.card()["tip"].endswith("8 to look at")
    shell.sync.go(None)
    assert chip(page_) is None


def test_an_ignored_problems_row_is_named_by_its_song_or_what_it_is_about(index, qapp):  # noqa: F811
    h = "c" * 64
    index.write(
        lambda c: c.execute("UPDATE song SET audio_hash = ? WHERE path = ?", (h, GULL))
    ).result()
    keys = {
        "a": f"wrong-encoding:{h}:t:c",
        "b": "album-differs:LD/TT",
        "c": f"wrong-encoding:{'d' * 64}:t:c",
    }
    found = [listing("dismissed", (True, [LAPTOP]), (False, [DESKTOP]), songs=(), key=k, lid=i)
             for i, k in keys.items()]  # fmt: skip
    made = {r.id: r.title for r in syncrows.page(index.read(), found, WHO).rows}
    assert made == {"a": "Neap Tide", "b": "TT", "c": ""}


def apart(field, a, b, *, lid, songs=((GULL, "h"),), key=None):
    """A listing of two libraries compared (R20.22): neither value landed."""
    rows_ = tuple(listings.Row(v, (c,), (("log", 1),), 100 - n, songs, False)
                  for n, (v, c) in enumerate(((a, DESKTOP), (b, LAPTOP))))  # fmt: skip
    return listings.Listing(lid, field, rows_, tuple(songs), key)


@pytest.mark.parametrize(
    "x, said",
    [
        (apart("title", "A", "B", lid="t"), "Title differs between Desktop and Laptop"),
        (apart("place", "A", "B", lid="p"), "Place differs between Desktop and Laptop"),
        (apart("cover", "A", None, lid="c"), "Cover differs between Desktop and Laptop"),
        (apart("outside", ["s", "n"], ["t", "m"], lid="o"),
         "Other tags differ between Desktop and Laptop"),
        (apart("outside", ["s", None], ["t", None], lid="f"),
         "File differs between Desktop and Laptop"),
        (apart("list", [], [["a", "h"]], lid="l", songs=(), key="P/Road.m3u8"),
         "Playlist differs between Desktop and Laptop"),
    ],
)  # fmt: skip
def test_what_two_libraries_hold_otherwise_differs_between_them(x, said):
    assert kind_of(x) == "differs" and problem_of(x, WHO) == said


def test_one_row_stands_first_over_all_that_differs_and_marks_no_song_twice(model):
    found = [apart("title", "A", "B", lid="t"), apart("rating", 1, 2, lid="r"),
             apart("title", "C", "D", lid="u", songs=(("LD/TT/02.flac", "h"),))]  # fmt: skip
    folder = replica.Shown(kept=(*found, listing("year", (1, [LAPTOP]), (2, [DESKTOP]), at=900)))
    model.set_sync(listed(folder), WHO, True)
    model.choose("sync")
    assert grid(model)[0] == "Desktop and Laptop differ · 2 songs" and model.rowCount() == 5
    page_ = model._sync
    assert [len(r) for r in page_.about().values()] == [3, 1]  # its own rows: not the one over
    assert sync_app.look_count(folder) == 5
    model.chooseKind("differs")
    assert model.rowCount() == 4
