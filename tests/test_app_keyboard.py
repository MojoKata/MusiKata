"""Every action by the keyboard (R6.9, R18.2), through key events in the window: Tab reaches the
sidebar, the views' lists and grids, MusiKata's own buttons, checkboxes, radio buttons, chips and
stars; Enter and Space press what has the focus; the arrows move a grid's current tile and set a
rating; the Menu key and Shift+F10 open a list's, a playlist's, the mini player's and a button's
menus; Escape closes a dialog; and MusiKata's own focus rings show only while the keyboard is the
input in use (musikata.lastinput, Ring.qml, ListKeys.qml).

Why: a control only the mouse can reach is one a keyboard or screen reader user can't use at all;
most of MusiKata's buttons are drawn by MusiKata itself, so none of them was reachable until each
was made so, and nothing showed it but trying."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible
from PySide6.QtQml import QQmlComponent
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app
from musikata_core import playlists

PLAIN = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
K = Qt.Key


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(s.index, [
        {"path": f"Lumen Drift/Glass Harbor/0{n} Song {n}.flac", "title": f"Song {n}",
         "artist": "Lumen Drift", "album": "Glass Harbor", "track": n, "genres": ["Electronic"],
         "length": 200.0}
        for n in (1, 2, 3)
    ] + [
        {"path": "Mara Okafor/Kindling/01 Ember.flac", "title": "Ember", "artist": "Mara Okafor",
         "album": "Kindling", "track": 1, "genres": ["Folk"], "length": 180.0},
    ])  # fmt: skip
    s.library.reload()
    s.music = str(root)
    s.window.show()
    s.window.requestActivate()
    QTest.qWaitForWindowExposed(s.window)
    yield s
    s.close()


def press(window, key, modifiers=PLAIN):
    QTest.keyClick(window, key, modifiers)


def focused(shell):
    return shell.window.activeFocusItem()


def tab_to(shell, wanted, most=80):
    """Tab until `wanted` (a function of the item with the focus) holds; that item."""
    passed = []
    for _ in range(most):
        press(shell.window, K.Key_Tab)
        item = focused(shell)
        if item is not None and wanted(item):
            return item
        passed.append(item.objectName() or item.metaObject().className() if item else None)
    raise AssertionError(f"Tab never reached it, passing {passed}")


def named(name):
    return lambda item: item.objectName() == name


def within(item, holder):
    while item is not None:
        if item is holder:
            return True
        item = item.parentItem()
    return False


def view_item(shell):
    return tree.one(shell.window.contentItem(), "view").property("item")


def is_ring(item):
    return item.metaObject().className().startswith("Ring_")


def ring_of(item):
    """The focus ring a Ring.qml draws round `item`."""
    return next(c for c in item.childItems() if is_ring(c))


def kindling(shell):
    return shell.index.read().execute("SELECT id FROM album WHERE title = 'Kindling'").fetchone()[0]


@pytest.mark.slow
def test_tab_reaches_the_sidebar_and_enter_and_space_open_a_view(shell, qtbot):
    lib = shell.library
    tab_to(shell, named("side-songs"))
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: lib.property("section") == "songs", timeout=WAIT)
    tab_to(shell, named("side-genres"))
    press(shell.window, K.Key_Space)  # the button's, not the window's play and pause
    qtbot.waitUntil(lambda: lib.property("section") == "genres", timeout=WAIT)
    assert not shell.player.property("playing")


@pytest.mark.slow
def test_the_focus_ring_shows_only_while_the_keyboard_is_the_input(shell, qtbot):
    """The owner's choice: MusiKata's own items ring their focus after a key, never after a
    click, which hides it (R18.2, musikata.lastinput)."""
    item = tab_to(shell, named("side-albums"))
    ring = ring_of(item)
    assert ring.isVisible()
    centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, PLAIN, centre)
    qtbot.waitUntil(lambda: not ring.isVisible(), timeout=WAIT)
    press(shell.window, K.Key_Shift)  # any key: the keyboard again
    qtbot.waitUntil(lambda: ring.isVisible() or not item.hasActiveFocus(), timeout=WAIT)


@pytest.mark.slow
def test_the_menu_key_and_shift_f10_open_a_lists_menu_on_its_current_row(shell, qtbot):
    """R18.2: the right-click menu without the mouse; its first item, Play next, chosen by the
    keys the menu takes, cues the row's song."""
    lib, player = shell.library, shell.player
    lib.show("songs")
    qtbot.waitUntil(lambda: view_item(shell) is not None, timeout=WAIT)
    songs = lib.property("songs")
    tab_to(shell, lambda item: item is view_item(shell))
    press(shell.window, K.Key_Down)  # the first row, current and selected
    qtbot.waitUntil(lambda: songs.currentRow() == 0, timeout=WAIT)
    first = songs.row(0)["title"]
    press(shell.window, K.Key_Menu)
    press(shell.window, K.Key_Down)  # Play next, the menu's first
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: player.property("title") == first, timeout=WAIT)
    press(shell.window, K.Key_Down)
    qtbot.waitUntil(lambda: songs.currentRow() == 1, timeout=WAIT)
    press(shell.window, K.Key_F10, SHIFT)  # the same menu, by Shift+F10
    press(shell.window, K.Key_Escape)  # closed again, nothing chosen
    assert songs.currentRow() == 1 and player.property("title") == first


@pytest.mark.slow
def test_a_grid_of_albums_takes_the_arrows_and_enter_opens_the_current_one(shell, qtbot):
    lib = shell.library
    lib.show("albums")
    shell.window.grabWindow()
    grid = tree.one(shell.window.contentItem(), "albums")
    tab_to(shell, lambda item: within(item, grid))  # its current tile, which the grid focuses
    assert grid.property("currentIndex") == 0
    press(shell.window, K.Key_Right)  # the next album, not a seek: selected (R6.12.2)
    qtbot.waitUntil(lambda: grid.property("currentIndex") == 1, timeout=WAIT)
    albums = lib.property("albums")
    picks = albums.property("picks")
    assert picks.selected() == [albums.row(1)["albumId"]]
    press(shell.window, K.Key_A, CTRL)  # every album
    qtbot.waitUntil(lambda: picks.property("count") == albums.count, timeout=WAIT)
    press(shell.window, K.Key_Escape)  # none
    qtbot.waitUntil(lambda: picks.property("count") == 0, timeout=WAIT)
    title = albums.row(1)["title"]
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    assert lib.property("album").property("title") == title


@pytest.mark.slow
def test_the_headers_sort_menu_opens_from_the_keyboard(shell, qtbot):
    lib = shell.library
    lib.show("albums")
    before = lib.property("sortText")
    tab_to(shell, named("sort"))
    press(shell.window, K.Key_Return)
    press(shell.window, K.Key_Down)
    press(shell.window, K.Key_Down)
    press(shell.window, K.Key_Return)  # the second sort, not the one chosen
    qtbot.waitUntil(lambda: lib.property("sortText") != before, timeout=WAIT)


@pytest.mark.slow
def test_the_songs_column_heads_sort_from_the_keyboard(shell, qtbot):
    """Songs has no sort menu: its column heads sort (R2.6), and each is a button of the keys."""
    lib = shell.library
    lib.show("songs")
    shell.window.grabWindow()
    songs = lib.property("songs")
    first = songs.row(0)["title"]
    tab_to(shell, named("head-title"))
    press(shell.window, K.Key_Return)
    press(shell.window, K.Key_Return)  # again: the other way
    qtbot.waitUntil(lambda: songs.row(0)["title"] != first and songs.row(0)["title"] == "Song 3",
                    timeout=WAIT)  # fmt: skip


@pytest.mark.slow
def test_a_playlists_menu_opens_from_the_keyboard(shell, qtbot):
    music = shell.music
    os.makedirs(os.path.join(music, "Playlists"))
    with open(os.path.join(music, "Playlists", "Car.m3u8"), "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n../Mara Okafor/Kindling/01 Ember.flac\n")
    found = {"Playlists": [playlists.Found("Car.m3u8", 1, 1)]}
    playlists.refresh(music, shell.index, found, lambda f: True)
    shell.library.reload()
    qtbot.waitUntil(lambda: len(tree.named(shell.window.contentItem(), "side-playlist")) == 1,
                    timeout=WAIT)  # fmt: skip
    tab_to(shell, named("side-playlist"))
    press(shell.window, K.Key_Menu)
    press(shell.window, K.Key_Down)  # Rename, its first
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: shell.playlists.property("editing") >= 0, timeout=WAIT)


@pytest.mark.slow
def test_the_mini_players_buttons_and_menu_take_the_keys(shell, qtbot):
    mini = shell.mini
    mini.open()
    window = shell.window  # as the mini player (R15.1)
    qtbot.waitUntil(window.isVisible, timeout=WAIT)
    window.requestActivate()
    QTest.qWaitForWindowExposed(window)
    shuffle = shell.player.property("shuffle")
    for _ in range(30):  # its buttons in the Tab order
        press(window, K.Key_Tab)
        item = window.activeFocusItem()
        if item is not None and item.objectName() == "miniShuffle":
            break
    assert window.activeFocusItem().objectName() == "miniShuffle"
    press(window, K.Key_Space)  # the button's, not the mini player's play and pause
    qtbot.waitUntil(lambda: shell.player.property("shuffle") != shuffle, timeout=WAIT)
    with qtbot.waitSignal(mini.menuRequested, timeout=WAIT):
        press(window, K.Key_Menu)
    press(window, K.Key_Escape)
    mini.full()


def made(shell, qml, **given):
    """A component of src/musikata/qml made in the window, with what it's given."""
    c = QQmlComponent(shell.engine)
    c.setData(qml.encode(), QUrl.fromLocalFile(app.QML))
    item = c.createWithInitialProperties(given)
    assert item is not None, c.errorString()
    item.setParentItem(shell.window.contentItem())
    shell.made = (c, item)  # kept for as long as the test runs
    return item


@pytest.mark.slow
def test_its_own_buttons_checkboxes_radios_and_chips_are_pressed_by_enter_and_space(shell, qtbot):
    """Btn.qml, Check.qml, Radio.qml and a filter Chip.qml: each in the Tab order, pressed by
    Enter or Space; a faded button (its action waiting) left out; a checkbox in a list's rows
    left to the list's keys."""
    root = made(
        shell,
        """
import QtQuick
import "."
Column {
    property int pressed: 0
    property int toggled: 0
    property int chosen: 0
    property int filtered: 0
    Btn { objectName: "b"; label: "Play"; onClicked: parent.pressed++ }
    Btn { objectName: "later"; label: "Later"; later: "Not yet" }
    Check { objectName: "c"; onToggled: parent.toggled++ }
    Check { objectName: "row"; reachable: false }
    Radio { objectName: "r"; label: "Only fill empty tags"; onClicked: parent.chosen++ }
    Chip { objectName: "chip"; label: "Jazz"; onClicked: parent.filtered++ }
    Chip { objectName: "state"; label: "Missing"; tone: "warn" }
}
""",
    )
    seen = []
    for _ in range(80):
        press(shell.window, K.Key_Tab)
        item = focused(shell)
        if item is not None and item.parentItem() is root:
            seen.append(item.objectName())
            {"b": lambda: press(shell.window, K.Key_Return),
             "c": lambda: press(shell.window, K.Key_Space),
             "r": lambda: press(shell.window, K.Key_Space),
             "chip": lambda: press(shell.window, K.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
             }.get(item.objectName(), lambda: None)()  # fmt: skip
        if seen[-1:] == ["chip"]:
            break
    assert seen == ["b", "c", "r", "chip"]
    assert [root.property(p) for p in ("pressed", "toggled", "chosen", "filtered")] == [1, 1, 1, 1]
    assert not shell.player.property("playing")  # Space pressed the box, not play


@pytest.mark.slow
def test_a_button_with_a_menu_opens_it_by_a_long_press_a_right_click_or_the_menu_key(shell, qtbot):
    """Btn.qml with `menus` (a folder of songs' Play, #143, L19): a click is its action; a long
    press, about half a second, a right click, the Menu key and Shift+F10 open its menu; its tip
    shows as its tooltip and is its description to a screen reader; one without a menu takes no
    long press as a menu."""
    root = made(
        shell,
        """
import QtQuick
import "."
Column {
    property int played: 0
    property int menus: 0
    Btn { objectName: "play"; label: "Play"; menus: true; tip: "Play 3 selected"
          onClicked: parent.played++; onMenu: parent.menus++ }
    Btn { objectName: "plain"; label: "Plain"; onMenu: parent.menus += 100 }
}
""",
    )
    play, plain = tree.one(root, "play"), tree.one(root, "plain")
    qtbot.waitUntil(lambda: play.width() > 0, timeout=WAIT)
    at = play.mapToScene(QPointF(play.width() / 2, play.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, PLAIN, at)
    qtbot.waitUntil(lambda: root.property("played") == 1, timeout=WAIT)
    assert root.property("menus") == 0
    QTest.mousePress(shell.window, Qt.MouseButton.LeftButton, PLAIN, at)
    qtbot.waitUntil(lambda: root.property("menus") == 1, timeout=WAIT)  # held: its menu
    QTest.mouseRelease(shell.window, Qt.MouseButton.LeftButton, PLAIN, at)
    assert root.property("played") == 1  # and no click after it
    QTest.mouseClick(shell.window, Qt.MouseButton.RightButton, PLAIN, at)
    qtbot.waitUntil(lambda: root.property("menus") == 2, timeout=WAIT)
    play.forceActiveFocus()
    press(shell.window, K.Key_Menu)
    press(shell.window, K.Key_F10, SHIFT)
    qtbot.waitUntil(lambda: root.property("menus") == 4, timeout=WAIT)
    assert root.property("played") == 1
    face = QAccessible.queryAccessibleInterface(play)
    assert face.text(QAccessible.Text.Description) == "Play 3 selected"
    source = tree.qml("Btn.qml")
    assert 'ToolTip.visible: hover.hovered && (!btn.available || btn.tip !== "")' in source
    assert "ToolTip.text: btn.available ? btn.tip : btn.later" in source
    there = plain.mapToScene(QPointF(plain.width() / 2, plain.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.RightButton, PLAIN, there)
    plain.forceActiveFocus()
    press(shell.window, K.Key_Menu)
    assert root.property("menus") == 4  # no menu: neither opens one


@pytest.mark.slow
def test_the_arrows_set_a_rating_a_star_at_a_time(shell, qtbot):
    stars = made(
        shell,
        """
import QtQuick
import "."
Stars {
    property string clicks: ""
    settable: true
    rating: 3
    onClicked: (star) => { clicks += star; rating = star }
}
""",
    )
    stars.forceActiveFocus()
    press(shell.window, K.Key_Right)
    press(shell.window, K.Key_Right)
    press(shell.window, K.Key_Right)  # at 5: nothing more
    press(shell.window, K.Key_Left)
    assert stars.property("clicks") == "454" and stars.property("rating") == 4
    assert shell.player.property("position") == 0  # the arrows weren't the window's seek


@pytest.mark.slow
def test_a_dialogs_close_button_is_pressed_by_the_keyboard_and_escape_closes_it(shell, qtbot):
    art = shell.art
    album = (
        shell.index.read().execute("SELECT id FROM album WHERE title = 'Kindling'").fetchone()[0]
    )
    art.openAlbum(album)
    qtbot.waitUntil(lambda: art.property("opened"), timeout=WAIT)
    tab_to(shell, named("closeArt"))
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: not art.property("opened"), timeout=WAIT)
    art.openAlbum(album)
    qtbot.waitUntil(lambda: art.property("opened"), timeout=WAIT)
    press(shell.window, K.Key_Escape)
    qtbot.waitUntil(lambda: not art.property("opened"), timeout=WAIT)


@pytest.mark.slow
def test_the_bars_buttons_and_a_pages_link_are_pressed_by_the_keys(shell, qtbot):
    """The now-playing bar's own round buttons (R6.5) and a link drawn as text (an album's
    artist, R2.6) each reached by Tab and pressed by Space or Enter."""
    player, lib = shell.player, shell.library
    shuffle = player.property("shuffle")
    tab_to(shell, named("shuffle"))
    press(shell.window, K.Key_Space)
    qtbot.waitUntil(lambda: player.property("shuffle") != shuffle, timeout=WAIT)
    album = (
        shell.index.read().execute("SELECT id FROM album WHERE title = 'Kindling'").fetchone()[0]
    )
    lib.openAlbum(album)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    tab_to(shell, named("artistName"))
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: lib.property("view") == "artist", timeout=WAIT)


@pytest.mark.slow
def test_in_folders_the_current_row_is_ringed_and_the_menu_key_opens_a_files_menu(shell, qtbot):
    lib, player = shell.library, shell.player
    lib.show("folders")
    folders = lib.property("folders")
    folders.open("Mara Okafor/Kindling")
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: folders.property("stripShown"), timeout=WAIT)
    tab_to(shell, lambda item: item is view_item(shell))
    press(shell.window, K.Key_Down)  # the first file, current and selected
    rows = tree.one(shell.window.contentItem(), "folderRows")
    first = rows.property("contentItem").childItems()
    qtbot.waitUntil(lambda: view_item(shell).property("current") == 0, timeout=WAIT)
    rings = [
        r for c in first for r in tree.walk(c) if r.metaObject().className().startswith("Ring_")
    ]
    assert any(r.isVisible() for r in rings)
    press(shell.window, K.Key_Menu)
    press(shell.window, K.Key_Down)  # Play next
    press(shell.window, K.Key_Return)
    qtbot.waitUntil(lambda: player.property("title") == "Ember", timeout=WAIT)
