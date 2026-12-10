"""Back and Forward, as in a browser (src/musikata/navigation.py; R6.11, R6.9, R2.9.1): the window's
one history of the places opened in it (each a step, a search one however many letters it takes,
Now Playing one over the place under it), the last 50 kept, the steps after the one shown dropped
by a new one; each place brought back as it was left, its search, its page's way back, its
selection and its scroll; and its inputs, the mouse's Back and Forward buttons, the trackpad's
swipe and Alt+Left / Alt+Right (Cmd+[ / Cmd+] on macOS too), none of them in a text box, behind a
dialog or in the mini player.

Why: Folders had a history of its own, and every other view none; a history that forgets the
scroll and the selection sends the user back to the top of a long list, which is no way back."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import Property, QCoreApplication, QEvent, QObject, QPointF, Qt, Signal, Slot
from PySide6.QtGui import QMouseEvent, QNativeGestureEvent, QPointingDevice
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, bridges, navigation, shortcuts
from musikata.navigation import MOST, History, Kept, Navigation, Place
from musikata.selection import Selection

ALBUMS = Place("albums")
SONGS = Place("songs")
GLASS = Place("album", 7, trail=(("albums", -1, ""),))
NOW = Place("albums", now=True)


# ---------- the history, plain ----------


def test_each_place_opened_is_a_step_that_back_and_forward_go_through():
    h = History(ALBUMS)
    assert not h.can_back() and not h.can_forward() and h.back() is None
    assert h.visit(GLASS) and h.visit(SONGS)
    assert not h.visit(SONGS)  # the place shown already: no step
    assert h.back().place == GLASS and h.back().place == ALBUMS and h.back() is None
    assert h.can_forward() and h.forward().place == GLASS
    assert h.forward().place == SONGS and h.forward() is None
    assert [s.place for s in h.steps] == [ALBUMS, GLASS, SONGS]


def test_a_place_opened_after_going_back_drops_the_steps_after_it():
    h = History(ALBUMS)
    h.visit(GLASS)
    h.visit(SONGS)
    h.back()
    h.back()
    h.visit(Place("artists"))
    assert [s.place.view for s in h.steps] == ["albums", "artists"] and not h.can_forward()


def test_only_the_last_50_steps_are_kept():
    h = History(Place("albums", search="0"))
    for n in range(1, 120):
        h.visit(Place("albums", search=str(n)))
    assert MOST == 50 and len(h.steps) == 50
    assert h.steps[0].place.search == "70" and h.current.place.search == "119"
    while h.back() is not None:
        pass
    assert h.current.place.search == "70"


def test_a_search_is_one_step_however_many_letters_it_takes():
    """Its first letter adds the step; typed on, the step changes in place; typed back to the
    step before it, it is gone; typed after the box was left (typing off), it is another step."""
    h = History(SONGS)
    typing = h.arrive(Place("songs", search="g"), False)
    for text in ("gl", "gla", "glass"):
        typing = h.arrive(Place("songs", search=text), typing)
    assert typing and [s.place.search for s in h.steps] == ["", "glass"]
    assert h.arrive(Place("songs", search="glass h"), False)  # the box left, then typed in
    assert [s.place.search for s in h.steps] == ["", "glass", "glass h"]
    assert not h.arrive(Place("songs", search="glass"), True)  # typed back: that step gone
    assert [s.place.search for s in h.steps] == ["", "glass"] and h.at == 1
    assert h.arrive(Place("songs", search="glas"), False)  # and what follows another
    assert [s.place.search for s in h.steps] == ["", "glass", "glas"]
    assert not h.arrive(GLASS, True)  # another place: a step, and no search typed on
    assert h.current.place == GLASS


def test_a_search_emptied_as_it_is_typed_is_no_step_at_all():
    h = History(SONGS)
    typing = h.arrive(Place("songs", search="n"), False)
    assert not h.arrive(SONGS, typing)
    assert [s.place for s in h.steps] == [SONGS] and not h.can_forward()


def test_now_playing_is_a_step_and_closing_it_goes_back_to_the_place_under_it():
    h = History(ALBUMS)
    h.arrive(NOW)
    assert h.current.place == NOW
    h.arrive(ALBUMS)  # closed
    assert h.current.place == ALBUMS and h.can_forward() and h.forward().place == NOW
    h.arrive(Place("album", 7, now=True))  # a page opened under it (Ctrl+L): a step
    h.arrive(Place("album", 7))  # closed over a place it wasn't opened over: a step too
    assert [s.place.view for s in h.steps] == ["albums", "albums", "album", "album"]


def test_a_step_keeps_how_its_place_was_left():
    h = History(ALBUMS)
    h.keep(Kept(1200.0, 14))
    h.visit(GLASS)
    h.keep(Kept(0.0, -1, ((frozenset({3}), 3, 3),)))
    assert h.back().kept == Kept(1200.0, 14)
    assert h.forward().kept.selection == ((frozenset({3}), 3, 3),)
    h.settle(Place("albums"))  # the page gone since: its view instead
    assert h.current.place == ALBUMS


def test_back_and_forward_are_alt_left_and_right_and_on_macos_cmd_brackets_too():
    assert navigation.keys(False) == (["Alt+Left"], ["Alt+Right"])
    assert navigation.keys(True) == (["Alt+Left", "Ctrl+["], ["Alt+Right", "Ctrl+]"])
    assert navigation.button_step(int(Qt.MouseButton.BackButton.value)) == -1
    assert navigation.button_step(int(Qt.MouseButton.ForwardButton.value)) == 1
    assert navigation.button_step(int(Qt.MouseButton.LeftButton.value)) == 0
    assert [navigation.swipe_step(a) for a in (180.0, 0.0, 90.0, 270.0)] == [-1, 1, 0, 0]


def test_the_sheet_and_the_page_list_back_and_forward_with_the_platforms_keys():
    """R6.9's sheet and docs/keyboard-shortcuts.md, from shortcuts.GROUPS: the keys the window's
    shortcuts answer (`keys`), in words (Qt's Ctrl+[ is Cmd+[ on macOS)."""
    rows = {r.sheet: r for g in shortcuts.GROUPS for r in g.rows}
    row = rows["Back / forward"]
    assert row.action == "Go back / forward, as in a browser"
    assert row.keys == "Alt+Left / Alt+Right or Back / Forward"
    assert navigation.keys(False) == (["Alt+Left"], ["Alt+Right"])
    assert navigation.OWN_KEYS == ("Back", "Forward")  # the keyboard's own, as Qt names them
    assert row.on_mac == "Cmd+[ / Cmd+] or Alt+Left / Alt+Right"
    assert [c["text"] for c in shortcuts.caps(row.on_mac) if c["key"]] == [
        "Cmd+[", "Cmd+]", "Alt+Left", "Alt+Right"
    ]  # fmt: skip


def test_a_selection_saved_comes_back_with_only_the_rows_still_listed():
    s = Selection()
    s.click([1, 2, 3, 4], 1)
    s.click([1, 2, 3, 4], 3, shift=True)
    kept = s.saved()
    s.clear()
    s.restore([1, 2, 4], kept)
    assert s.chosen([1, 2, 4]) == [2, 4] and s.anchor == 2 and s.current == 4
    s.restore([1], kept)
    assert s.chosen([1]) == [] and s.anchor is None and s.current is None


# ---------- the library's places ----------


class FakeNow(QObject):
    """Now Playing's bridge, opened and closed."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._opened = False

    @Slot()
    def open(self):
        if not self._opened:
            self._opened = True
            self.changed.emit()

    @Slot()
    def close(self):
        if self._opened:
            self._opened = False
            self.changed.emit()

    opened = Property(bool, lambda self: self._opened, notify=changed)


SONG_ROWS = [
    {"path": f"{artist}/{album}/{t:02d}.flac", "title": f"{album} {t}", "artist": artist,
     "album": album, "track": t, "genres": (genre,)}
    for artist, album, genre in (("Lumen Drift", "Glass Harbor", "Electronic"),
                                 ("Lumen Drift", "Tide Tables", "Electronic"),
                                 ("Mara Okafor", "Kindling", "Folk"))
    for t in (1, 2, 3)
]  # fmt: skip


@pytest.fixture
def lib(tmp_path, qapp):
    from musikata_core import db

    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, SONG_ROWS)
    library = bridges.Library(str(tmp_path / "Music"), index, str(tmp_path),
                              lambda: ThreadPoolExecutor(1))  # fmt: skip
    yield library
    library.close()
    index.close()


@pytest.fixture
def nav(lib):
    return Navigation(lib, FakeNow(), mac=False)


def album_id(lib, title):
    return lib._index.read().execute("SELECT id FROM album WHERE title = ?", (title,)).fetchone()[0]


def artist_id(lib, name):
    return lib._index.read().execute("SELECT id FROM artist WHERE name = ?", (name,)).fetchone()[0]


def song_id(lib, title):
    return lib._index.read().execute("SELECT id FROM song WHERE title = ?", (title,)).fetchone()[0]


def test_back_and_forward_bring_back_views_and_pages_with_their_way_back(lib, nav):
    lib.show("artists")
    lib.openArtist(artist_id(lib, "Lumen Drift"))
    lib.openAlbum(album_id(lib, "Tide Tables"))
    lib.show("songs")
    assert [s.place.view for s in nav.history.steps] == ["albums", "artists", "artist", "album",
                                                         "songs"]  # fmt: skip
    nav.back()
    assert lib.property("view") == "album" and lib.property("album").property("title") == (
        "Tide Tables"
    )
    assert lib.property("backText") == "Lumen Drift" and lib.property("section") == "artists"
    nav.back()
    assert lib.property("view") == "artist" and lib.property("backText") == "Artists"
    lib.back()  # the page's own way back: a step of its own, the steps after it dropped
    assert lib.property("view") == "artists" and not nav.property("canForward")
    nav.back()
    nav.back()
    assert lib.property("view") == "artists"
    nav.back()
    assert lib.property("view") == "albums" and not nav.property("canBack")
    nav.back()  # nothing before
    nav.forward()
    assert lib.property("view") == "artists" and nav.property("canForward")


def test_a_page_gone_since_opens_the_view_it_belongs_to(lib, nav):
    lib.openAlbum(album_id(lib, "Kindling"))
    lib.show("songs")
    index = lib._index
    index.write(lambda c: c.execute("DELETE FROM song WHERE album_id = (SELECT id FROM album"
                                    " WHERE title = 'Kindling')")).result()  # fmt: skip
    index.write(lambda c: c.execute("DELETE FROM album WHERE title = 'Kindling'")).result()
    nav.back()
    assert lib.property("view") == "albums" and nav.history.current.place.view == "albums"


def test_a_search_comes_back_with_its_place(lib, nav, qtbot):
    lib.show("songs")
    songs = lib.property("songs")
    for text in ("g", "gl", "glass"):
        lib.setSearch(text)
    nav.searchLeft()  # the box left: the next search is another step
    lib.setSearch("glass harbor 2")
    qtbot.waitUntil(lambda: songs.rowCount() == 1, timeout=WAIT)
    lib.openAlbum(album_id(lib, "Kindling"))
    assert [s.place.search for s in nav.history.steps] == ["", "", "glass", "glass harbor 2", ""]
    nav.back()
    assert lib.property("view") == "songs" and lib.property("search") == "glass harbor 2"
    qtbot.waitUntil(lambda: songs.rowCount() == 1, timeout=WAIT)
    nav.back()
    assert lib.property("search") == "glass" and songs.search_text() == "glass"
    qtbot.waitUntil(lambda: songs.rowCount() == 3, timeout=WAIT)
    nav.back()
    assert lib.property("search") == ""
    qtbot.waitUntil(lambda: songs.rowCount() == 9, timeout=WAIT)


def test_each_folder_opened_is_a_step_and_its_search_one_too(lib, nav, qtbot):
    folders = lib.property("folders")
    lib.show("folders")
    folders.open("Lumen Drift")
    folders.open("Lumen Drift/Tide Tables")
    folders.up()
    lib.setSearch("glass")
    model = folders.property("model")
    qtbot.waitUntil(lambda: model.filtered(), timeout=WAIT)
    steps = [(s.place.view, s.place.folder, s.place.search) for s in nav.history.steps]
    assert steps == [("albums", "", ""), ("folders", "", ""), ("folders", "Lumen Drift", ""),
                     ("folders", "Lumen Drift/Tide Tables", ""), ("folders", "Lumen Drift", ""),
                     ("folders", "Lumen Drift", "glass")]  # fmt: skip
    nav.back()
    assert lib.property("search") == "" and not model.searching()
    nav.back()
    assert folders.property("path") == "Lumen Drift/Tide Tables"
    nav.forward()
    nav.forward()
    assert folders.property("path") == "Lumen Drift" and lib.property("search") == "glass"
    qtbot.waitUntil(lambda: model.filtered(), timeout=WAIT)
    lib.show("folders")  # Folders asked for again: the root, a step
    assert folders.property("path") == "" and not nav.property("canForward")


def test_now_playing_is_a_step_and_closing_it_goes_back_a_step(lib):
    now = FakeNow()
    nav = Navigation(lib, now, mac=False)
    lib.show("songs")
    now.open()
    assert nav.history.current.place == Place("songs", now=True)
    now.close()
    assert nav.history.current.place == Place("songs") and nav.property("canForward")
    nav.forward()
    assert now.property("opened")
    nav.back()
    assert not now.property("opened") and lib.property("view") == "songs"
    nav.back()
    assert lib.property("view") == "albums"


def test_selections_come_back_once_their_rows_have_come(lib, nav, qtbot):
    lib.show("songs")
    songs = lib.property("songs")
    qtbot.waitUntil(lambda: songs.rowCount() == 9, timeout=WAIT)
    songs.click(1, False, False)
    songs.click(3, False, True)
    chosen = songs.selected_songs()
    lib.openAlbum(album_id(lib, "Kindling"))
    songs.clearSelection()
    nav.back()
    assert lib.property("view") == "songs"
    assert songs.selected_songs() == chosen and songs.currentRow() == 3
    lib.show("folders")
    folders = lib.property("folders")
    folders.open("Lumen Drift/Glass Harbor")
    model = folders.property("model")
    model.click(0, False, False)
    model.click(2, False, True)
    folders.open("Mara Okafor")
    lib.setSearch("ember")  # a search's rows come later
    nav.back()
    nav.back()
    assert folders.property("path") == "Lumen Drift/Glass Harbor"
    qtbot.waitUntil(lambda: folders.property("selectionCount") == 3, timeout=WAIT)


def test_the_view_tells_how_it_was_left_and_takes_it_back_once(lib, nav):
    told = []
    nav.saving.connect(lambda: nav.keep(*told[-1]) if told else None)
    taken = []
    nav.restoring.connect(lambda: taken.append(nav.take()))
    told.append((1200.0, 14))
    lib.show("songs")
    told.append((300.0, -1))
    nav.back()
    assert taken == [{"scroll": 1200.0, "current": 14}] and nav.take() == {}
    told.append((-5.0, 2))  # above the top: the top
    nav.forward()
    nav.back()
    assert taken[-1] == {"scroll": 0.0, "current": 2}


def test_the_mouse_buttons_and_the_swipe_go_back_and_forward_unless_a_dialog_is_open(lib, nav):
    window = QObject()
    window.setProperty("modal", False)
    lib.show("songs")

    def button(kind, which):
        return QMouseEvent(kind, QPointF(5, 5), QPointF(5, 5), which, which,
                           Qt.KeyboardModifier.NoModifier)  # fmt: skip

    def swipe(angle):
        return QNativeGestureEvent(Qt.NativeGestureType.SwipeNativeGesture,
                                   QPointingDevice.primaryPointingDevice(), 3, QPointF(5, 5),
                                   QPointF(5, 5), QPointF(5, 5), angle, QPointF())  # fmt: skip

    back, forward = Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton
    press, release = QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease
    assert nav.eventFilter(window, button(press, back))
    assert nav.eventFilter(window, button(release, back))  # taken, nothing more done
    assert lib.property("view") == "albums"
    assert nav.eventFilter(window, button(press, forward))
    assert lib.property("view") == "songs"
    assert not nav.eventFilter(window, button(press, Qt.MouseButton.LeftButton))
    assert nav.eventFilter(window, swipe(180.0))
    assert lib.property("view") == "albums"
    assert nav.eventFilter(window, swipe(0.0)) and lib.property("view") == "songs"
    assert not nav.eventFilter(window, swipe(90.0))
    window.setProperty("modal", True)  # a dialog open, or the mini player
    assert nav.eventFilter(window, button(press, back)) and nav.eventFilter(window, swipe(180.0))
    assert lib.property("view") == "songs"


# ---------- in the window ----------

MANY = [
    {"path": f"Artist {a:02d}/Album {a:02d}/{t:02d}.flac", "title": f"Song {a:02d}-{t}",
     "artist": f"Artist {a:02d}", "album": f"Album {a:02d}", "track": t, "length": 200.0}
    for a in range(60)
    for t in (1, 2, 3)
]  # fmt: skip


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(s.index, MANY)
    s.library.reload()
    s.window.show()
    s.window.requestActivate()
    QTest.qWaitForWindowExposed(s.window)
    yield s
    s.close()


def key(shell, which, held=Qt.KeyboardModifier.AltModifier):
    QTest.keyClick(shell.window, which, held)


def shown(shell, name):
    return [i for i in tree.named(shell.window.contentItem(), name) if i.isVisible()]


@pytest.mark.slow
def test_the_keys_the_mouse_buttons_and_the_swipe_go_back_and_forward_in_the_window(
    shell, qtbot, qtlog
):
    lib, nav = shell.library, shell.navigation
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: shell.window.isActive(), timeout=WAIT)
    lib.show("songs")
    lib.openAlbum(album_id(lib, "Album 03"))
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)
    key(shell, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    at = QPointF(700, 400).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.BackButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)
    QTest.mouseClick(shell.window, Qt.MouseButton.ForwardButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    swipe = QNativeGestureEvent(Qt.NativeGestureType.SwipeNativeGesture,
                                QPointingDevice.primaryPointingDevice(), 3, QPointF(700, 400),
                                QPointF(700, 400), QPointF(700, 400), 180.0, QPointF())  # fmt: skip
    QCoreApplication.sendEvent(shell.window, swipe)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)
    shell.now.open()  # Now Playing: a step, which Back closes
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: not shell.now.property("opened"), timeout=WAIT)
    shell.about.open()  # behind a dialog nothing goes back
    qtbot.waitUntil(lambda: shell.window.property("modal"), timeout=WAIT)
    key(shell, Qt.Key.Key_Left)
    QTest.mouseClick(shell.window, Qt.MouseButton.BackButton, Qt.KeyboardModifier(0), at)
    assert lib.property("view") == "songs"
    shell.about.close()
    shell.mini.toggle()  # nor in the mini player
    qtbot.waitUntil(lambda: shell.window.property("modal"), timeout=WAIT)
    key(shell, Qt.Key.Key_Left)
    assert lib.property("view") == "songs" and nav.property("canBack")
    shell.mini.toggle()
    qtbot.waitUntil(lambda: not shell.window.property("modal"), timeout=WAIT)
    assert not [r for r in qtlog.records if "qml" in r.message.lower()]


@pytest.mark.slow
def test_a_text_box_keeps_alt_left_and_its_search_is_one_step(shell, qtbot):
    lib, nav = shell.library, shell.navigation
    lib.show("songs")
    lib.openAlbum(album_id(lib, "Album 05"))
    lib.show("songs")
    field = tree.one(shell.window.contentItem(), "search")
    QTest.keyClick(shell.window, Qt.Key.Key_Slash)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    for ch in "song 04":  # a key each
        QTest.keyClick(shell.window, Qt.Key(ord(ch.upper())))
    qtbot.waitUntil(lambda: lib.property("search") == "song 04", timeout=WAIT)
    steps = len(nav.history.steps)
    key(shell, Qt.Key.Key_Left)  # the box's own: the view stays
    assert lib.property("view") == "songs" and lib.property("search") == "song 04"
    assert len(nav.history.steps) == steps and nav.history.current.place.search == "song 04"
    tree.one(shell.window.contentItem(), "songs").forceActiveFocus()  # the box left, for the list
    qtbot.waitUntil(lambda: not field.hasActiveFocus(), timeout=WAIT)
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: lib.property("search") == "", timeout=WAIT)
    assert lib.property("view") == "songs"
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)


@pytest.mark.slow
def test_the_keyboards_own_back_and_forward_keys_act_in_a_text_box_too(shell, qtbot):
    """Qt's Key_Back and Key_Forward (some Linux setups send them for the mouse's side buttons):
    no text box uses them, so they go back and forward with the search box focused; not behind a
    dialog, nor in the mini player."""
    lib = shell.library
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: shell.window.isActive(), timeout=WAIT)
    lib.show("songs")
    lib.openAlbum(album_id(lib, "Album 05"))
    plain = Qt.KeyboardModifier.NoModifier
    key(shell, Qt.Key.Key_Back, plain)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)
    field = tree.one(shell.window.contentItem(), "search")
    QTest.keyClick(shell.window, Qt.Key.Key_Slash)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    key(shell, Qt.Key.Key_Forward, plain)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    shell.about.open()
    qtbot.waitUntil(lambda: shell.window.property("modal"), timeout=WAIT)
    key(shell, Qt.Key.Key_Back, plain)
    assert lib.property("view") == "album"
    shell.about.close()
    shell.mini.toggle()
    qtbot.waitUntil(lambda: shell.window.property("modal"), timeout=WAIT)
    key(shell, Qt.Key.Key_Back, plain)
    assert lib.property("view") == "album"
    shell.mini.toggle()
    qtbot.waitUntil(lambda: not shell.window.property("modal"), timeout=WAIT)
    key(shell, Qt.Key.Key_Back, plain)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)


def scrolled(flick):
    return flick.property("contentY") - (flick.property("originY") - flick.property("topMargin"))


def made(shell):
    """Whether QML has made every item it was making in the background (the rows a list keeps
    ready past its edge): a view left while they are made drops them, and Qt says so ("Object or
    context destroyed during incubation"), which on a busy machine came after a scroll."""
    return shell.engine.incubationController().incubatingObjectCount() == 0


@pytest.mark.slow
def test_a_place_comes_back_scrolled_and_selected_as_it_was_left(shell, qtbot, qtlog):
    lib = shell.library
    lib.show("songs")
    songs = lib.property("songs")
    qtbot.waitUntil(lambda: songs.rowCount() == 180, timeout=WAIT)
    rows = tree.one(shell.window.contentItem(), "songs")
    qtbot.waitUntil(lambda: rows.property("contentHeight") > 3000, timeout=WAIT)
    rows.setProperty("contentY", rows.property("originY") + 2400)
    songs.click(70, False, False)
    qtbot.waitUntil(lambda: made(shell), timeout=WAIT)
    lib.openAlbum(album_id(lib, "Album 40"))
    qtbot.waitUntil(lambda: not shown(shell, "songs") or shown(shell, "songs")[0] != rows,
                    timeout=WAIT)  # fmt: skip
    qtbot.waitUntil(lambda: made(shell), timeout=WAIT)
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)
    back = tree.one(shell.window.contentItem(), "songs")
    qtbot.waitUntil(lambda: abs(scrolled(back) - 2400) < 1, timeout=WAIT)
    assert songs.selected_songs() == [songs.song_at(70)] and songs.currentRow() == 70
    qtbot.waitUntil(lambda: made(shell), timeout=WAIT)
    lib.show("albums")
    grid = tree.one(shell.window.contentItem(), "albums")
    qtbot.waitUntil(lambda: grid.property("contentHeight") > 1500, timeout=WAIT)
    grid.setProperty("contentY", grid.property("originY") + 900)
    grid.setProperty("currentIndex", 33)
    grid.setProperty("contentY", grid.property("originY") + 900)
    qtbot.waitUntil(lambda: made(shell), timeout=WAIT)
    lib.openAlbum(album_id(lib, "Album 07"))
    qtbot.waitUntil(lambda: lib.property("view") == "album" and made(shell), timeout=WAIT)
    key(shell, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: lib.property("view") == "albums", timeout=WAIT)
    again = tree.one(shell.window.contentItem(), "albums")
    qtbot.waitUntil(lambda: abs(scrolled(again) - 900) < 1, timeout=WAIT)
    assert again.property("currentIndex") == 33
    assert not [r for r in qtlog.records if "qml" in r.message.lower()]
