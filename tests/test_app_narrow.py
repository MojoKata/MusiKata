"""What a narrow or short window shows (src/musikata/narrow.py, Sidebar.qml, Across.qml,
AcrossBar.qml, ViewHeader.qml; R6.3, R6.4, R18.3): the sidebar narrowed to its icons under 1,000
px of the interface's own width and open from it, its (<) button against that choice until the
width crosses the threshold, held open while a playlist's name is edited; the root's card on one
line when the sidebar is short; every table keeping all its columns, scrolling across with its
leading ones pinned once a column of text would be narrower than its least; a view's count going
into its title's tooltip before the title is elided. In the app: the sidebar at 150 % and 125 %,
its button by the keys, the tables scrolled by Shift+wheel with ← and → still seeking.

Why: at 150 % the 1280-wide window lays out in 853 (R18.3). An open sidebar leaves the view too
little room, and a table that drops its columns hides what the person came to read; a narrowed
sidebar that can't be opened, or opens and shuts against the person's press, is worse than none."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QAccessible, QGuiApplication, QWheelEvent
from PySide6.QtMultimedia import QAudioDevice
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, narrow, player, tour
from musikata.narrow import TABLES, Choice
from musikata_core import playlists, scanner
from musikata_core.tags import AudioInfo, Tags

# ---------- the sidebar (R6.3) ----------


@pytest.mark.parametrize(
    ("width", "folded"),
    [
        (853, True),  # 1280 at 150 %
        (999, True),
        (1000, False),
        (1024, False),  # 1280 at 125 %
        (1280, False),
        (2560, False),
    ],
)
def test_the_sidebar_narrows_to_its_icons_under_1000_px_and_opens_from_it(width, folded):
    assert narrow.collapsed(width, None) is folded


def test_the_button_holds_against_the_width_until_the_width_crosses_the_threshold():
    """The person's choice holds while the width stays on its side; once the width crosses, the
    automatic choice resumes, and still holds when the width comes back."""
    opened = narrow.pressed(853, None)  # narrow, so collapsed: pressed, it opens
    assert opened == Choice(collapsed=False, narrow=True)
    assert not narrow.collapsed(853, opened) and not narrow.collapsed(900, opened)
    assert narrow.after_width(900, opened) == opened  # still narrow: kept
    assert narrow.after_width(1100, opened) is None  # crossed: let go of
    assert narrow.collapsed(853, narrow.after_width(1100, opened))  # back: automatic again
    shut = narrow.pressed(1280, None)  # wide, so open: pressed, it narrows
    assert shut == Choice(collapsed=True, narrow=False) and narrow.collapsed(1280, shut)
    assert narrow.pressed(1280, shut) == Choice(collapsed=False, narrow=False)  # pressed again
    assert narrow.after_width(1280, None) is None


@pytest.mark.parametrize(("height", "lines"), [(445, 1), (509, 1), (510, 2), (712, 2)])
def test_the_root_card_takes_one_line_while_the_sidebar_is_short(height, lines):
    """R6.3, R2.1.1: 445 is the sidebar at 150 % of 800, 712 at 100 %."""
    assert narrow.card_lines(height) == lines


def test_the_bridge_follows_the_width_presses_and_holds_open_while_a_name_is_edited(qtbot):
    fold = narrow.Narrow()
    assert not fold.property("collapsed") and fold.property("sideWidth") == narrow.SIDEBAR
    with qtbot.waitSignal(fold.changed, timeout=WAIT):
        fold.lay_out(853)
    assert fold.property("collapsed") and fold.property("sideWidth") == narrow.ICONS
    fold.press()
    assert not fold.property("collapsed")
    fold.lay_out(900)  # still narrow: the press holds
    assert not fold.property("collapsed")
    fold.lay_out(1280)
    fold.lay_out(853)  # crossed and back: narrowed by itself again
    assert fold.property("collapsed")
    fold.setProperty("holdOpen", True)  # a playlist's name edited (R8.3)
    assert not fold.property("collapsed") and fold.property("holdOpen")
    fold.setProperty("holdOpen", True)  # no change
    fold.setProperty("holdOpen", False)
    assert fold.property("collapsed")
    assert fold.cardLines(445) == 1 and fold.header(100, 50, 400)["count"]
    assert (
        fold.columns("songs", 1012)["columns"] == narrow.columns(TABLES["songs"], 1012)["columns"]
    )
    fold.unwatch()  # none watched: nothing to let go of


def test_a_tours_step_narrows_the_sidebar_as_its_button_does_and_any_other_lets_go():
    """L17: the tour's Albums with the sidebar narrowed to its icons."""
    fold = narrow.Narrow()
    fold.lay_out(1280)
    fold.go({"view": "albums", "sidebar": "icons"})
    assert fold.property("collapsed")
    fold.lay_out(1920)  # the design point: still wide, still narrowed
    assert fold.property("collapsed")
    fold.go({"view": "albums", "sidebar": "icons"})  # again: nothing changes
    fold.go({"view": "albums"})
    assert not fold.property("collapsed")


# ---------- the tables (R18.3) ----------


def test_a_wide_table_lays_its_columns_out_as_the_mockups_do():
    """1012 is Songs at 100 % in the 1280-wide window: its four columns of text share what the
    fixed ones leave, as L03 draws them, and nothing scrolls."""
    laid = narrow.columns(TABLES["songs"], 1012)
    assert not laid["scrolls"] and laid["width"] == 1012
    columns = laid["columns"]
    # the checkbox and the mark column (R2.8.2) lead
    assert columns[0] == [64, 28] and columns[1][0] == 108
    assert columns[1][1] == pytest.approx(0.31 * 574) and columns[8] == [956, 44]
    assert laid["pinned"] == pytest.approx(108 + 0.31 * 574 + 8)  # after the title


@pytest.mark.parametrize("name", list(TABLES))
def test_every_table_keeps_all_its_columns_and_scrolls_across_once_narrow(name):
    table = TABLES[name]
    for width in (300, 500, 700, 900, 1200, 1800):
        laid = narrow.columns(table, width)
        columns = laid["columns"]
        assert len(columns) == len(table.columns)
        for column, (x, w) in zip(table.columns, columns, strict=True):
            if column.absent:
                assert w == 0
                continue
            least = table.squeezed if column.share and laid["pinned"] > x else column.least
            assert w >= max(column.width, least) - 1e-6  # every one kept, at its least
        right = max(x + w for x, w in columns)
        assert right + table.end == pytest.approx(laid["width"])
        assert laid["scrolls"] == (laid["width"] > width)
        # the pinned ones lead, in order, before the first that scrolls
        assert laid["pinned"] == pytest.approx(sum(columns[table.pinned - 1]) + table.gap / 2)
        assert all(x >= laid["pinned"] for x, w in columns[table.pinned :] if w > 0)


def test_a_title_keeps_its_least_the_others_sharing_what_is_left():
    laid = narrow.columns(TABLES["songs"], 860)  # under what Songs needs to share by its shares
    widths = [w for _, w in laid["columns"]]
    assert widths[1] == narrow.TITLE and not laid["scrolls"]  # the title held at its least
    assert sum(widths[1:5]) == pytest.approx(860 - 438)  # the four of text share the rest
    assert narrow.columns(TABLES["songs"], 600)["width"] == 438 + 160 + 90 + 90 + 70


def test_in_a_table_too_narrow_for_them_the_pinned_title_gives_way():
    """At 150 % beside Edit tags in the narrowest window, Songs is 220 wide: its title gives way
    so the pinned columns take 60 % of it, never under its least squeezed (48; a name beside its
    cover more), and the rest still scroll."""
    laid = narrow.columns(TABLES["songs"], 220)
    title = laid["columns"][1]
    assert laid["pinned"] <= 220 and title[1] < narrow.TITLE and laid["scrolls"]
    assert laid["pinned"] == pytest.approx(max(220 * 0.6, 108 + 48 + 8))
    assert laid["columns"][2][0] == pytest.approx(title[0] + title[1] + 16)
    tiny = narrow.columns(TABLES["songs"], 100)
    assert tiny["columns"][1][1] == TABLES["songs"].squeezed == 48
    folders = narrow.columns(TABLES["folderList"], 100)  # its name beside its cover: 120 at least
    assert folders["columns"][2][1] == 120  # after the checkbox and # (#165)


def test_the_columns_scrolled_across_start_after_the_pinned_ones():
    playlist = narrow.columns(TABLES["playlist"], 500)  # handle, #, title pinned
    assert playlist["columns"][1][0] == 12 + 16 + 8  # the number's own gap
    assert playlist["pinned"] == pytest.approx(76 + 164 + 8)
    album = narrow.columns(TABLES["album"], 1012)  # a place kept for a column it hasn't
    assert album["columns"][2] == [750, 0] and album["columns"][3] == [766, 90]


# ---------- the grids (#148) ----------


@pytest.mark.parametrize(
    ("name", "width", "columns"),
    [
        ("small", 1010, 6),  # Albums and Folders' Small images in the 1280-wide window
        ("small", 1178, 7),  # with the sidebar narrowed to its icons (L17)
        ("small", 1009, 6),
        ("small", 167, 1),  # narrower than a cell: still one
        ("small", 0, 1),
        ("large", 1010, 4),  # L05
        ("cards", 1010, 3),  # L06
        ("cards", 737, 2),  # at 150 %, the sidebar narrowed
        ("genres", 1008, 4),  # G01
    ],
)
def test_a_grid_holds_as_many_tiles_of_its_one_size_as_fit_and_leaves_the_rest_at_the_end(
    name, width, columns
):
    """#148: each grid's tiles keep their one size at any width, as many to a row as fit with the
    room after each, the room left over at the row's end rather than stretching them."""
    laid = narrow.grid(narrow.GRIDS[name], width)
    tile = narrow.GRIDS[name]
    assert laid["columns"] == columns
    assert (laid["tileWidth"], laid["tileHeight"]) == (tile.width, tile.height)
    assert laid["cellWidth"] == tile.width + tile.across  # the same whatever the width
    assert laid["cellHeight"] == tile.height + tile.down
    if width >= laid["cellWidth"]:
        left = width - columns * laid["cellWidth"]
        assert 0 <= left < laid["cellWidth"]  # what doesn't make another column stays at the end


def test_the_grids_tiles_are_those_the_stretching_grids_had_at_their_least():
    """Albums' and Folders' Small images 150 (R2.6, R2.9.4), Large images about 220, a card 300 by
    96, a genre's tile 220 by 112: a tile's height holds its name and line under the cover."""
    grids = narrow.GRIDS
    assert (grids["small"].width, grids["small"].height) == (150, 206)
    assert (grids["large"].width, grids["large"].height) == (220, 280)
    assert (grids["cards"].width, grids["cards"].height) == (300, 96)
    assert (grids["genres"].width, grids["genres"].height) == (220, 112)


@pytest.mark.parametrize(
    ("current", "key", "count", "to"),
    [
        (-1, "down", 9, 0),  # none current: the first
        (0, "right", 9, 1),
        (0, "left", 9, 0),  # the first: stays
        (8, "right", 9, 8),  # the last: stays
        (1, "down", 9, 7),  # a line down, the real columns' step
        (7, "up", 9, 1),
        (2, "up", 9, 2),  # the first line: stays
        (4, "down", 9, 8),  # nothing below it, but a line after: the last
        (8, "down", 9, 8),
        (7, "down", 9, 7),  # the last line: stays
        (0, "down", 0, -1),  # nothing to step through
    ],
)
def test_the_arrow_keys_step_across_the_grids_real_columns(current, key, count, to):
    """R6.9, #148: ← → step by one, ↑ ↓ by the columns the grid has (6 here), a shorter last
    line reached from the line above it."""
    assert narrow.grid_step(current, key, 6, count) == to


def test_a_list_steps_by_one_row_whichever_arrow():
    assert narrow.grid_step(3, "down", 1, 9) == 4
    assert narrow.grid_step(3, "up", 1, 9) == 2


# ---------- the header (R6.4) ----------


def test_the_count_goes_into_the_titles_tooltip_before_the_title_is_elided():
    both = narrow.header(80, 90, 300)
    assert both == {"title": 80, "count": True, "tip": False, "shown": True}
    tight = narrow.header(80, 90, 150)  # both don't fit: the count goes first, the title whole
    assert tight == {"title": 80, "count": False, "tip": True, "shown": True}
    elided = narrow.header(200, 90, 120)  # the title alone doesn't fit: elided
    assert elided == {"title": 120, "count": False, "tip": True, "shown": True}
    assert not narrow.header(200, 90, 30)["shown"]  # too little for a word
    assert narrow.header(30, 90, 30)["shown"]  # a short title whole
    assert narrow.header(80, 0, 60) == {"title": 60, "count": False, "tip": True, "shown": True}
    assert narrow.header(0, 0, 0)["shown"] is False


# ---------- in the app ----------


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                 FakeClock(), lambda: ThreadPoolExecutor(1),
                 lambda: player.Engine(output=QAudioDevice))  # fmt: skip
    batch = []
    for t in range(1, 13):
        tags = Tags(title=f"A song of some length {t}", artist="Lumen Drift",
                    album="Glass Harbor Remixed and Extended", track=t, year=2019,
                    genres=("Electronic",), rating=t % 6)  # fmt: skip
        path = f"Lumen Drift/Glass Harbor/{t:02d}.flac"
        batch.append(scanner.Read(scanner.Seen(path, 10, 1), tags,
                                  AudioInfo("flac", 200.0, 900, 44100, 2), path))  # fmt: skip
    s.index.write(lambda c: scanner.write_batch(c, batch, {}, {})).result()
    s.library.reload()
    s.window.resize(1280, 800)
    s.window.show()
    yield s
    s.close()


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)


def one(shell, name):
    return tree.one(shell.window.contentItem(), name)


def at_text_size(shell, qtbot, size):
    shell.zoom.set_text_size(size)
    width = 1280 / (size / 100)
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(width),
                    timeout=WAIT)  # fmt: skip


@pytest.mark.slow
def test_at_150_the_sidebar_shows_its_icons_and_at_125_it_is_open(shell, qtbot, qtlog):
    side, fold = one(shell, "sideScroll").parentItem(), one(shell, "sideFold")
    assert side.width() == narrow.SIDEBAR and fold.property("objectName") == "sideFold"
    at_text_size(shell, qtbot, 150)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    settle(shell, qtbot)
    # the icons alone: no label, the card its folder and dot, the button now (>)
    labels = [i for i in tree.walk(side) if i.inherits("QQuickText") and i.isVisible()
              and i.property("text") in ("MusiKata", "LIBRARY", "Albums", "PLAYLISTS")]  # fmt: skip
    assert labels == []
    assert one(shell, "rootFolder").isVisible() and not one(shell, "rootPath").isVisible()
    assert layout.faults(shell.window) == []
    # on the split line, level with the logo
    middle = one(shell, "sideLogo")
    logo_y = middle.mapToScene(QPointF(0, middle.height() / 2)).y()
    assert fold.mapToScene(QPointF(0, fold.height() / 2)).y() == pytest.approx(logo_y)
    edge = side.mapToScene(QPointF(side.width(), 0)).x()
    assert fold.mapToScene(QPointF(fold.width() / 2, 0)).x() == pytest.approx(edge)
    at_text_size(shell, qtbot, 125)
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    settle(shell, qtbot)
    assert layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_button_is_reached_by_tab_named_and_pressed_by_enter_and_space(shell, qtbot):
    side, fold = one(shell, "sideScroll").parentItem(), one(shell, "sideFold")
    source = tree.qml("Main.qml")
    item = tree.qml_item(source, "sideFold")
    assert 'qsTr("Expand sidebar") : qsTr("Collapse sidebar")' in item
    settle(shell, qtbot)
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is shell.window, timeout=WAIT)
    for _ in range(60):  # Tab until it has the focus
        if fold.hasActiveFocus():
            break
        QTest.keyClick(shell.window, Qt.Key.Key_Tab)
    assert fold.hasActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    assert shell.library.narrowing.property("collapsed")
    QTest.keyClick(shell.window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    # pressed open at 150 %, it stays open until the width crosses 1,000 and back
    at_text_size(shell, qtbot, 150)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    shell.window.resize(1400, 800)  # 933: still narrow
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(1400 / 1.5),
                    timeout=WAIT)  # fmt: skip
    assert side.width() == narrow.SIDEBAR
    shell.window.resize(1600, 800)  # 1,067: crossed
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(1600 / 1.5),
                    timeout=WAIT)  # fmt: skip
    shell.window.resize(1280, 800)  # back: narrowed by itself
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)


def wheel(shell, item, dx, dy, modifiers=Qt.KeyboardModifier.NoModifier):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    event = QWheelEvent(at, shell.window.mapToGlobal(at), QPoint(0, 0), QPoint(dx, dy),
                        Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase,
                        False)  # fmt: skip
    QGuiApplication.sendEvent(shell.window, event)


@pytest.mark.slow
def test_a_narrow_songs_keeps_its_columns_and_scrolls_them_across_by_shift_and_the_wheel(
    shell, qtbot, qtlog
):
    shell.library.go({"view": "songs"})
    at_text_size(shell, qtbot, 150)
    settle(shell, qtbot)
    bar = one(shell, "acrossBar")
    songs = one(shell, "songs")
    qtbot.waitUntil(lambda: bar.isVisible(), timeout=WAIT)
    assert bar.property("shift") == 0
    heads = [i.objectName() for i in tree.walk(shell.window.contentItem())
             if i.objectName().startswith("head-")]  # fmt: skip
    assert len(heads) == 9  # every column kept
    title = one(shell, "head-title")
    pinned_x = title.mapToScene(QPointF(0, 0)).x()
    artist = one(shell, "head-artist")
    artist_x = artist.mapToScene(QPointF(0, 0)).x()
    laid = shell.library.narrowing.columns("songs", songs.width())
    most = laid["width"] - songs.width()  # as far as it scrolls: the last column at the edge
    assert most > 48
    wheel(shell, songs, 0, -120, Qt.KeyboardModifier.ShiftModifier)  # a notch, Shift held
    qtbot.waitUntil(lambda: bar.property("shift") == pytest.approx(48), timeout=WAIT)
    assert artist.mapToScene(QPointF(0, 0)).x() == pytest.approx(artist_x - 48 * 1.5)
    assert title.mapToScene(QPointF(0, 0)).x() == pytest.approx(pinned_x)  # pinned
    assert songs.property("contentY") == 0  # not scrolled down meanwhile
    wheel(shell, songs, 120, 0)  # a touchpad's sideways, back
    qtbot.waitUntil(lambda: bar.property("shift") == pytest.approx(0), timeout=WAIT)
    for _ in range(40):
        wheel(shell, songs, -120, 0)
    qtbot.waitUntil(lambda: bar.property("shift") == pytest.approx(most), timeout=WAIT)
    settle(shell, qtbot)
    assert layout.faults(shell.window) == []  # what is scrolled out of view isn't a fault
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    # the keys' ← and → are left to seek (R6.9): the scrollbar is the mouse's
    shift = bar.property("shift")
    one(shell, "songs").parentItem().parentItem().forceActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Left)
    assert bar.property("shift") == shift
    at_text_size(shell, qtbot, 100)
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    assert bar.property("shift") == 0


@pytest.mark.slow
def test_songs_keeps_its_title_whole_its_count_going_first_into_the_titles_tooltip(
    shell, qtbot, qtlog
):
    """R6.4, R18.3: beside Edit tags at 150 % in the narrowest window (960, its least) the
    header has 256 px; the count goes into the title's tooltip and "Songs" is never elided while
    it fits alone."""
    shell.library.go({"view": "songs"})
    shell.library.songs.toggle(0)
    shell.edit.editSelection(shell.library.songs)
    at_text_size(shell, qtbot, 150)
    shell.window.resize(960, 800)
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(640), timeout=WAIT)
    settle(shell, qtbot)
    header, title, count = one(shell, "header"), one(shell, "viewTitle"), one(shell, "viewCount")
    fit = header.property("fit")
    assert not fit["count"] and fit["tip"] and not count.isVisible()
    assert title.isVisible() and title.property("text") == "Songs"
    assert title.width() == pytest.approx(title.property("implicitWidth"))  # whole, not elided
    # the tooltip says the count (a Popup: read from the header's QML, never reached)
    tip = tree.qml_item(tree.qml("ViewHeader.qml"), "titleTip")
    assert 'header.leadText + " · " + header.library.viewCount' in tip
    assert "ToolTip.visible: titleHover.hovered && header.fit.tip" in tip
    assert header.property("leadText") == "Songs"
    assert layout.faults(shell.window) == []
    shell.window.resize(1280, 800)
    at_text_size(shell, qtbot, 100)  # room again: both whole
    qtbot.waitUntil(lambda: count.isVisible(), timeout=WAIT)
    assert not header.property("fit")["tip"]
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_root_card_takes_one_line_in_a_short_sidebar_and_a_name_edited_holds_it_open(
    shell, qtbot
):
    """R6.3, R2.1.1: at 150 % the sidebar is 445 tall; opened by its button, the card shows the
    folder, its path and its dot, its line in its tooltip. A new playlist's name edited while it
    is narrowed opens it until the name is kept (R8.3)."""
    side, card = one(shell, "sideScroll").parentItem(), one(shell, "rootCard")
    settle(shell, qtbot)
    assert one(shell, "rootLine").isVisible() and card.height() == 62
    at_text_size(shell, qtbot, 150)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    assert card.height() == card.width()  # its folder and dot alone
    shell.library.narrowing.press()
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    settle(shell, qtbot)
    assert one(shell, "rootPath").isVisible() and not one(shell, "rootLine").isVisible()
    assert card.height() == 40 and layout.faults(shell.window) == []
    # its line in its tooltip (a Popup: its text read from the card, its binding from the QML)
    assert card.property("tip") == shell.library.property("line")
    source = tree.qml_item(tree.qml("Sidebar.qml"), "rootCard")
    assert "ToolTip.text: card.tip" in source and 'card.tip !== ""' in source
    shell.library.narrowing.press()
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    shell.playlists.create()  # + : "New playlist", its name edited in the sidebar
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    field = one(shell, "playlistName")
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)


@pytest.mark.slow
def test_at_150_the_sidebars_playlists_scroll_under_its_foot_not_over_the_root_card(
    shell, qtbot, tmp_path
):
    """R6.3, R18.3, #143: at 150 % the narrowed sidebar is too short for its views and six
    playlists, which scroll above the root's card. Qt Quick's software renderer (the tour's)
    clipped none of their icons: those past the foot were drawn under the card, and the next
    between it and the now-playing bar (the tour's 150/L01-albums). The layout check finds such
    an icon; none is left."""
    store = playlists.Store(str(tmp_path / "Music"), shell.index)
    for name in ("Road Trip", "Evening Focus", "Sunday Morning", "Workout Mix", "Rainy Day",
                 "Four stars and up"):  # fmt: skip
        store.create(name=name)
    shell.library.reload()
    qtbot.waitUntil(lambda: one(shell, "sidePlaylists").property("count") == 6, timeout=WAIT)
    side, scroll = one(shell, "sideScroll").parentItem(), one(shell, "sideScroll")
    at_text_size(shell, qtbot, 150)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    settle(shell, qtbot)
    assert layout.software(shell.window)  # offscreen, as the tour
    assert scroll.property("contentHeight") > scroll.height()  # they scroll: some past its foot
    assert layout.faults(shell.window) == []


@pytest.mark.slow
def test_a_scans_bar_shows_under_the_cards_text_in_each_size_with_its_value_and_tooltip(
    shell, qtbot, qtlog
):
    """R2.3, R18.3: a first scan's bar, thin under the card's line (two lines), under its path
    (one line) and under its folder (narrowed to its icons), a ProgressBar to a screen reader with
    its value and the tooltip's text as its description; a moving stripe, busy to a screen reader,
    while the walk counts; gone when the scan ends."""
    side, card = one(shell, "sideScroll").parentItem(), one(shell, "rootCard")
    shell.library.go({"view": "albums", "scan": {"done": 4_800, "of": 12_000, "rate": 120.0}})
    settle(shell, qtbot)
    bar = one(shell, "rootProgress")
    tip = "Scanning… 4,800 of 12,000\n120 songs a second · about 1 minute left"

    def under(item):
        """The bar's top is under `item`'s foot, inside the card."""
        top = bar.mapToItem(card, QPointF(0, 0)).y()
        foot = item.mapToItem(card, QPointF(0, item.height())).y()
        return foot <= top and top + bar.height() <= card.height()

    def told():
        face = QAccessible.queryAccessibleInterface(bar)
        value = face.valueInterface()
        return (face.role(), face.text(QAccessible.Text.Name),
                face.text(QAccessible.Text.Description), value.currentValue(),
                value.maximumValue())  # fmt: skip

    # two lines: under the line, across the card
    assert bar.isVisible() and card.height() == 62 and under(one(shell, "rootLine"))
    assert bar.width() == card.width() - 24 and bar.height() == 3
    assert bar.property("value") == pytest.approx(0.4) and not bar.property("indeterminate")
    assert card.property("tip") == tip  # the rate and time left, the card having no room
    assert told() == (QAccessible.Role.ProgressBar, "Scanning… 4,800 of 12,000", tip, 0.4, 1.0)
    assert layout.faults(shell.window) == []
    # narrowed to its icons (150 %): under its folder, the tooltip naming the root first
    at_text_size(shell, qtbot, 150)
    qtbot.waitUntil(lambda: side.width() == narrow.ICONS, timeout=WAIT)
    settle(shell, qtbot)
    assert bar.isVisible() and under(one(shell, "rootFolder")) and bar.width() == 20
    assert card.property("tip") == shell.library.property("root") + "\n" + tip
    assert told()[2] == card.property("tip")
    # one line: under its path
    shell.library.narrowing.press()
    qtbot.waitUntil(lambda: side.width() == narrow.SIDEBAR, timeout=WAIT)
    settle(shell, qtbot)
    assert card.height() == 40 and bar.isVisible() and under(one(shell, "rootPath"))
    assert card.property("tip") == tip and layout.faults(shell.window) == []
    shell.library.narrowing.press()
    at_text_size(shell, qtbot, 100)
    # the walk counting: a stripe, busy (no end) to a screen reader, never a bar at 0
    shell.library.go({"view": "albums"})
    assert not bar.isVisible()
    shell.library.progress.start(first=True)
    qtbot.waitUntil(lambda: bar.isVisible(), timeout=WAIT)
    assert bar.property("indeterminate") and told()[4] == 0.0
    assert card.property("tip") == ""  # the card shows all there is: "Scanning…"
    shell.library.progress.end()
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_folders_glides_by_the_wheel_and_with_smooth_scrolling_off_steps_as_before(shell, qtbot):
    """R6.13: in Folders a notch glides the rows a step (100 px); Smooth scrolling off, Folders'
    own wheel moves them a notch's 120 px at once, as before."""
    shell.library.go({"view": "folders", "folder": "Lumen Drift/Glass Harbor", "mode": "list"})
    at_text_size(shell, qtbot, 150)  # the 12 rows taller than the view by more than 220 px
    shell.window.resize(1280, 600)
    settle(shell, qtbot)
    rows = one(shell, "folderRows")
    room = lambda: rows.property("contentHeight") + 80 - rows.height()  # noqa: E731
    qtbot.waitUntil(lambda: room() > 230, timeout=WAIT)
    start = rows.property("contentY")
    wheel(shell, rows, 0, -120)
    qtbot.waitUntil(lambda: rows.property("contentY") == pytest.approx(start + 100), timeout=WAIT)
    shell.prefs.set("appearance.smooth_scrolling", False)
    wheel(shell, rows, 0, -120)
    assert rows.property("contentY") == pytest.approx(start + 220)
