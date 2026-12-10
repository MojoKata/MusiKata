"""The views in the window (src/musikata/qml/; R2.6, R6.3, R6.4): Albums as a grid and a list, an
album's page, Artists and an artist's page each load with no QML warning, show their covers once
loaded off the GUI thread, keep their text in its boxes, and go where a click says; the header's
search box takes `/` and Esc and filters as the user types (R2.7), becomes its icon when the header
is narrow, and its sort and ⋮ menu do what they say.

Why: a QML view is only checked by loading it; a binding to a role that isn't there, or a cover
whose provider fails, shows only as a warning in the log and an empty tile."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock
from PySide6.QtCore import Q_ARG, QBuffer, QMetaObject, QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QColor, QImage
from PySide6.QtMultimedia import QAudioDevice
from PySide6.QtQml import QQmlComponent
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, player, tour
from musikata import dragging as dnd
from musikata_core import art, patterns, scanner
from musikata_core.tags import AudioInfo, Tags


def png(color):
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


ALBUMS = [  # artist, album, year, genre, songs, cover's colour (None: no cover)
    ("Lumen Drift", "Glass Harbor", 2019, "Electronic", 3, "#3366cc"),
    ("Lumen Drift", "Tide Tables", 2022, "Electronic", 2, "#33aa66"),
    ("Mara Okafor", "Kindling", None, None, 2, None),
    ("The Paper Lanterns", "Northbound Static", 2021, "Indie Rock", 2, "#cc6633"),
]


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                 FakeClock(), lambda: ThreadPoolExecutor(1),
                 lambda: player.Engine(output=QAudioDevice))  # fmt: skip
    images, batch = {}, []
    for artist, album, year, genre, n, color in ALBUMS:
        folder = f"{artist}/{album}"
        if color:
            os.makedirs(root / folder)
            (root / folder / "cover.png").write_bytes(png(color))
            images[folder] = [art.Image("cover.png", 1, 1)]
        for t in range(1, n + 1):
            tags = Tags(title=f"{album} {t}", artist=artist, album=album, track=t, year=year,
                        genres=(genre,) if genre else (), rating=t % 6)  # fmt: skip
            path = f"{folder}/{t:02d}.flac"
            info = AudioInfo("flac", 200.0, 900, 44100, 2)
            batch.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    s.index.write(lambda c: scanner.write_batch(c, batch, {}, images)).result()
    s.library.reload()
    s.window.show()
    yield s
    s.close()


def settle(shell, qtbot):
    """Renders the window, then waits for every cover it asked for."""
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    return shell.window.grabWindow()


def items(root, name):
    return tree.named(root, name)


def one(shell, name):
    found = items(shell.window.contentItem(), name)
    assert len(found) == 1, (name, found)
    return found[0]


def click(shell, item, x=None, y=None):
    at = item.mapToScene(QPointF(item.width() / 2 if x is None else x,
                                 item.height() / 2 if y is None else y)).toPoint()  # fmt: skip
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


@pytest.mark.slow
@pytest.mark.parametrize(
    "step",
    [
        {"view": "albums"},
        {"view": "album", "album": "Glass Harbor"},
        {"view": "album", "album": "Kindling"},
        {"view": "artists"},
        {"view": "artist", "artist": "Lumen Drift"},
        {"view": "artist", "artist": "Mara Okafor"},
        {"view": "songs"},
        {"view": "albums", "search": "zebra"},
        {"view": "artists", "search": "tide"},
        {"view": "songs", "search": "glass harbor 1"},
        {"view": "album", "album": "Glass Harbor", "search": "rating:>=2"},
        {"view": "album", "album": "Glass Harbor", "search": "zebra"},
        {"view": "artist", "artist": "Lumen Drift", "search": "tide"},
        {"view": "artist", "artist": "Lumen Drift", "search": "zebra"},
    ],
)
def test_each_view_loads_with_no_warning_and_its_text_in_its_boxes(shell, qtbot, qtlog, step):
    shell.library.go(step)
    settle(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []


@pytest.mark.slow
def test_albums_in_list_mode_load_too(shell, qtbot, qtlog):
    shell.library.setAlbumsMode("list")
    settle(shell, qtbot)
    rows = items(shell.window.contentItem(), "albumRows")[0]
    qtbot.waitUntil(lambda: rows.property("count") == 4, timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []


@pytest.mark.slow
def test_a_cover_is_shown_and_an_album_without_one_shows_the_dashed_tile(shell, qtbot):
    shell.library.go({"view": "album", "album": "Glass Harbor"})
    shot = settle(shell, qtbot)
    assert shot.pixelColor(232 + 28 + 110, 64 + 8 + 110).name() == "#3366cc"  # under the header
    shell.library.go({"view": "album", "album": "Kindling"})
    shot = settle(shell, qtbot)
    assert shot.pixelColor(232 + 28 + 110, 64 + 8 + 110).name() != "#3366cc"


@pytest.mark.slow
def test_clicks_open_a_view_an_album_its_artist_and_go_back(shell, qtbot):
    lib = shell.library
    settle(shell, qtbot)
    grid = items(shell.window.contentItem(), "albums")[0]
    qtbot.waitUntil(lambda: grid.property("count") == 4, timeout=WAIT)
    first = grid.property("contentItem").childItems()[0]
    dclick(shell, first, 40, 40)  # its cover: Glass Harbor, the first by artist and title
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    assert lib.property("album").property("title") == "Glass Harbor"
    settle(shell, qtbot)
    played = []
    shell.player._play.connect(lambda path, ticket: played.append(path))
    click(shell, one(shell, "play"))
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played[0].endswith(os.path.join("Lumen Drift", "Glass Harbor", "01.flac"))
    click(shell, one(shell, "artistName"))
    qtbot.waitUntil(lambda: lib.property("view") == "artist", timeout=WAIT)
    assert lib.property("artist").property("name") == "Lumen Drift"
    click(shell, one(shell, "back"))
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    click(shell, one(shell, "side-artists"))
    qtbot.waitUntil(lambda: lib.property("view") == "artists", timeout=WAIT)
    click(shell, one(shell, "side-songs"))
    qtbot.waitUntil(lambda: lib.property("view") == "songs", timeout=WAIT)


def dclick(shell, item, x, y):
    at = item.mapToScene(QPointF(x, y)).toPoint()
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def click_with(shell, item, modifiers, x=40, y=40):
    at = item.mapToScene(QPointF(x, y)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, modifiers, at)


def tiles_of(shell, kind):
    """The tiles of a kind shown (AlbumTile, ArtistTile, GenreTile, AlbumRow), by where they are."""
    found = [i for i in tree.walk(shell.window.contentItem())
             if i.metaObject().className().startswith(kind + "_QMLTYPE")
             and i.isVisible()]  # fmt: skip
    return sorted(found, key=lambda i: (i.mapToScene(QPointF(0, 0)).y(),
                                        i.mapToScene(QPointF(0, 0)).x()))  # fmt: skip


CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.mark.slow
@pytest.mark.parametrize(
    ("view", "model", "kind", "page", "bar", "two"),
    [
        ("albums", "albums", "AlbumTile", "album", "albumsBar", "2 albums"),
        ("artists", "artists", "ArtistTile", "artist", "artistsBar", "2 artists"),
        ("genres", "genreList", "GenreTile", "genre", "genresBar", "2 genres"),
    ],
)
def test_a_click_selects_albums_artists_and_genres_and_a_double_click_opens_them(
    shell, qtbot, qtlog, view, model, kind, page, bar, two
):
    """R6.12.2 (L01-albums): as Folders, a click selects a tile, Ctrl-click adds, the selection
    bar counts them, × clears; a double click opens it."""
    lib = shell.library
    lib.show(view)
    settle(shell, qtbot)
    picks = lib.property(model).property("picks")
    qtbot.waitUntil(lambda: len(tiles_of(shell, kind)) >= 2, timeout=WAIT)
    first, second = tiles_of(shell, kind)[:2]
    click(shell, first, 40, 40)
    qtbot.waitUntil(lambda: first.property("selected"), timeout=WAIT)
    assert lib.property("view") == view and picks.property("count") == 1
    shown = one(shell, bar)
    assert visible(shown) and shown.property("text") == picks.property("text")
    click_with(shell, second, CTRL)
    qtbot.waitUntil(lambda: picks.property("text") == two, timeout=WAIT)
    assert second.property("selected") and first.property("selected")
    click(shell, tree.one(shown, "clearSelection"))
    qtbot.waitUntil(lambda: picks.property("count") == 0, timeout=WAIT)
    assert not visible(shown)
    dclick(shell, second, 40, 40)
    qtbot.waitUntil(lambda: lib.property("view") == page, timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_with_open_on_double_click_off_a_click_opens_and_the_box_and_ctrl_click_select(
    shell, qtbot
):
    """R6.12.2: off, a click opens an album, a folder; Ctrl-click and the checkbox select."""
    lib = shell.library
    shell.prefs.set("appearance.open_on_double_click", False)
    settle(shell, qtbot)
    picks = lib.property("albums").property("picks")
    first, second = tiles_of(shell, "AlbumTile")[:2]
    click_with(shell, first, CTRL)
    qtbot.waitUntil(lambda: first.property("selected"), timeout=WAIT)
    click(shell, first, 20, 20)  # its checkbox, shown while it is selected: taken away
    qtbot.waitUntil(lambda: picks.property("count") == 0, timeout=WAIT)
    assert lib.property("view") == "albums"
    title = lib.property("albums").row(1)["title"]
    click(shell, second, 40, 40)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    assert lib.property("album").property("title") == title
    lib.show("folders")
    settle(shell, qtbot)
    folders = lib.property("folders")
    click(shell, tiles_of(shell, "FolderTile")[0], 40, 40)  # Lumen Drift
    qtbot.waitUntil(lambda: folders.property("path") == "Lumen Drift", timeout=WAIT)


@pytest.mark.slow
def test_the_albums_bar_plays_the_albums_selected_and_list_mode_and_a_page_select_too(shell, qtbot):
    """R6.12.2, R7.1: the bar's Play plays the albums selected from the first; Albums' list
    mode and an artist's page select and open their albums as the grid does."""
    lib = shell.library
    settle(shell, qtbot)
    played = []
    shell.player._play.connect(lambda path, ticket: played.append(path))
    tiles = tiles_of(shell, "AlbumTile")
    click(shell, tiles[1], 40, 40)  # Tide Tables
    bar = one(shell, "albumsBar")
    qtbot.waitUntil(lambda: visible(bar), timeout=WAIT)
    click(shell, tree.one(bar, "playSelection"))
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played[0].endswith(os.path.join("Lumen Drift", "Tide Tables", "01.flac"))
    assert lib.property("albums").property("picks").property("count") == 1  # kept: the bar's own
    lib.setAlbumsMode("list")
    settle(shell, qtbot)
    rows = tiles_of(shell, "AlbumRow")
    assert [r.property("selected") for r in rows] == [False, True, False, False]
    click_with(shell, rows[2], CTRL, 300, 24)
    qtbot.waitUntil(lambda: rows[2].property("selected"), timeout=WAIT)
    assert lib.property("albums").property("picks").property("text") == "2 albums"
    dclick(shell, rows[3], 300, 24)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    lib.setAlbumsMode("grid")
    artists = lib.property("artists")
    artists.reload()
    lib.openArtist(artists.row(0)["artistId"])  # Lumen Drift: two albums
    settle(shell, qtbot)
    on_page = tiles_of(shell, "AlbumTile")
    assert len(on_page) == 2
    click(shell, on_page[0], 40, 40)
    page_bar = one(shell, "pageAlbumsBar")
    qtbot.waitUntil(lambda: visible(page_bar), timeout=WAIT)
    assert page_bar.property("text") == "1 album" and lib.property("view") == "artist"
    dclick(shell, on_page[1], 40, 40)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)


def key(shell, k):
    QTest.keyClick(shell.window, k, Qt.KeyboardModifier(0))


def type_text(shell, text):
    """Types lower-case letters, digits and ASCII marks into the window, a key each."""
    for ch in text:
        key(shell, Qt.Key(ord(ch.upper())))


def visible(item):
    return item.isVisible() and item.opacity() > 0


@pytest.mark.slow
def test_slash_opens_the_search_typing_filters_and_escape_clears_it(shell, qtbot):
    lib = shell.library
    settle(shell, qtbot)
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: shell.window.isActive(), timeout=WAIT)
    field = one(shell, "search")
    key(shell, Qt.Key.Key_Slash)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    type_text(shell, "tide")
    qtbot.waitUntil(lambda: lib.property("viewCount") == "1 of 4 albums", timeout=WAIT)
    assert lib.property("search") == "tide" and field.property("text") == "tide"
    key(shell, Qt.Key.Key_Slash)  # in the box, a / is text
    assert field.property("text") == "tide/" and lib.property("search") == "tide/"
    key(shell, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: lib.property("viewCount") == "4 albums", timeout=WAIT)
    assert field.property("text") == "" and field.hasActiveFocus()
    key(shell, Qt.Key.Key_Escape)  # empty: Esc leaves the box
    assert not field.hasActiveFocus()
    lib.show("songs")
    key(shell, Qt.Key.Key_Slash)
    type_text(shell, "rating:>=3")
    qtbot.waitUntil(lambda: lib.property("viewCount") == "1 of 9 songs", timeout=WAIT)
    key(shell, Qt.Key.Key_Escape)
    key(shell, Qt.Key.Key_Escape)


@pytest.mark.slow
def test_on_a_page_slash_opens_the_search_typing_filters_the_page_and_escape_clears_it(
    shell, qtbot, qtlog
):
    """L02-album, L11-artist: the header over a page, its way back where a view's title is, and
    its search box filtering the page's songs and albums (R2.7)."""
    lib = shell.library
    lib.go({"view": "album", "album": "Glass Harbor"})
    settle(shell, qtbot)
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: shell.window.isActive(), timeout=WAIT)
    field, songs = one(shell, "search"), one(shell, "albumSongs")
    assert visible(one(shell, "header")) and visible(one(shell, "back")) and visible(field)
    assert not visible(one(shell, "sort")) and not visible(one(shell, "modes"))
    assert field.property("placeholderText") == "Search this album"
    key(shell, Qt.Key.Key_Slash)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    type_text(shell, "rating:>=2")
    qtbot.waitUntil(lambda: songs.property("count") == 2, timeout=WAIT)
    assert lib.property("viewCount") == "2 of 3 songs" and visible(one(shell, "viewCount"))
    key(shell, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: songs.property("count") == 3, timeout=WAIT)
    assert field.property("text") == "" and lib.property("viewCount") == ""
    key(shell, Qt.Key.Key_Escape)
    click(shell, one(shell, "artistName"))
    qtbot.waitUntil(lambda: lib.property("view") == "artist", timeout=WAIT)
    settle(shell, qtbot)
    key(shell, Qt.Key.Key_Slash)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    type_text(shell, "tide")
    qtbot.waitUntil(lambda: lib.property("viewCount") == "1 of 2 albums", timeout=WAIT)
    assert field.property("text") == "tide"
    click(shell, one(shell, "back"))  # the album again, as it was left: its search empty
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    settle(shell, qtbot)
    assert field.property("text") == "" and one(shell, "albumSongs").property("count") == 3
    lib.show("albums")  # a view again: its title where the way back was
    settle(shell, qtbot)
    assert not visible(one(shell, "back")) and lib.property("viewCount") == "4 albums"
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_a_narrow_header_shows_the_search_as_its_icon_which_opens_it_over_the_title(
    shell, qtbot, qtlog
):
    c = QQmlComponent(
        shell.engine, QUrl.fromLocalFile(os.path.join(os.path.dirname(app.QML), "ViewHeader.qml"))
    )
    header = c.createWithInitialProperties({"library": shell.library})
    assert header is not None, c.errorString()
    header.setParentItem(shell.window.contentItem())
    header.setWidth(520)
    field = items(header, "search")[0]
    icon = items(header, "searchIcon")[0]
    count = items(header, "viewCount")[0]
    assert header.property("narrow") and not visible(field) and visible(icon)
    click(shell, icon)
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    assert visible(field) and not visible(icon) and not visible(count)
    assert field.x() == 20 and field.width() > 200  # over the title
    key(shell, Qt.Key.Key_Escape)
    assert not visible(field) and visible(icon) and visible(count)
    header.setWidth(1040)
    shell.window.grabWindow()  # laid out as drawn: the sort's label back (R18.3)
    assert not header.property("narrow") and visible(field) and not visible(icon)
    assert field.width() == 250
    header.setWidth(700)  # less room: the box narrows before it becomes its icon
    shell.window.grabWindow()
    assert visible(field) and 180 <= field.width() < 250
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_sort_menu_orders_albums_and_the_more_menu_rescans(shell, qtbot):
    """The sort menu lists the view's sorts, each setting its own; ⋮'s Rescan library rescans.
    The menus, Popups, are read from ViewHeader.qml, and act through the library's slots."""
    lib = shell.library
    settle(shell, qtbot)
    assert visible(one(shell, "sort")) and visible(one(shell, "more"))
    header = tree.qml("ViewHeader.qml")
    sorts = header[header.index("id: sortMenu") : header.index("id: moreMenu")]
    assert "model: header.library.sorts" in sorts and "text: modelData.label" in sorts
    assert "onTriggered: header.library.setSort(modelData.sort)" in sorts
    title = next(s for s in lib.property("sorts") if s["label"] == "Title")
    lib.setSort(title["sort"])
    qtbot.waitUntil(lambda: lib.property("sortText") == "Sort: Title", timeout=WAIT)
    assert lib.property("albums").row(0)["title"] == "Glass Harbor"
    rescan = tree.qml_item(header, "rescan")
    assert 'text: qsTr("Rescan library")' in rescan
    assert "onTriggered: header.library.rescan()" in rescan
    with qtbot.waitSignal(lib.scanningChanged, timeout=WAIT):
        lib.rescan()
    qtbot.waitUntil(lambda: not lib.property("scanning"), timeout=WAIT)


@pytest.mark.slow
def test_a_click_on_a_songs_column_header_sorts_by_it_and_again_the_other_way(shell, qtbot):
    lib = shell.library
    lib.show("songs")
    settle(shell, qtbot)
    click(shell, one(shell, "head-title"))
    qtbot.waitUntil(lambda: lib.property("songs").order() == ("title", False), timeout=WAIT)
    click(shell, one(shell, "head-title"))
    qtbot.waitUntil(lambda: lib.property("songs").order() == ("title", True), timeout=WAIT)
    assert lib.property("songs").row(0)["title"] == "Tide Tables 2"
    click(shell, one(shell, "head-"))  # the # column: no order of its own
    assert lib.property("songs").order() == ("title", True)


@pytest.mark.slow
def test_a_list_keeps_its_place_and_its_search_when_a_scan_changes_its_rows(shell, qtbot):
    """A watched change (R2.4) rescans while the user reads a list: the rows change under them,
    but the list stays where it was scrolled to, with the search typed."""
    lib = shell.library
    batch = [scanner.Read(scanner.Seen(f"Many/{n:03d}.flac", 10, 1),
                          Tags(title=f"Many {n:03d}", artist="Many"),
                          AudioInfo("flac", 200.0, 900, 44100, 2), f"many{n}")
             for n in range(120)]  # fmt: skip
    shell.index.write(lambda c: scanner.write_batch(c, batch, {})).result()
    lib.reload()
    lib.go({"view": "songs", "search": "many"})
    settle(shell, qtbot)
    songs = one(shell, "songs")
    qtbot.waitUntil(lambda: songs.property("count") == 120, timeout=WAIT)
    songs.setProperty("contentY", 1500.0)
    settle(shell, qtbot)
    more = [scanner.Read(scanner.Seen("Many/zzz.flac", 10, 1), Tags(title="Many more"),
                         AudioInfo("flac", 200.0, 900, 44100, 2), "more")]  # fmt: skip
    shell.index.write(lambda c: scanner.write_batch(c, more, {})).result()
    lib.reload()
    qtbot.waitUntil(lambda: songs.property("count") == 121, timeout=WAIT)
    settle(shell, qtbot)
    assert songs.property("contentY") == 1500.0
    assert lib.property("search") == "many" and lib.property("view") == "songs"


# ---------- selecting songs (R2.6, R7.1) ----------


def song_row(shell, list_name, title):
    rows = one(shell, list_name).property("contentItem").childItems()
    return next((r for r in rows if r.property("title") == title and visible(r)), None)


def at(item, x):
    return item.mapToScene(QPointF(x, item.height() / 2)).toPoint()


PLAIN = Qt.KeyboardModifier(0)


def click_row(shell, item, modifiers=PLAIN, button=Qt.MouseButton.LeftButton):
    """A click on a row, on its title."""
    QTest.mouseClick(shell.window, button, modifiers, at(item, 300))


def press(shell, k, modifiers=PLAIN):
    QTest.keyClick(shell.window, k, modifiers)


def selected_of(item):
    """What a row tells a screen reader of being selected (R18.1)."""
    return QAccessible.queryAccessibleInterface(item).state().selected


@pytest.mark.slow
def test_songs_are_selected_by_clicks_checkboxes_and_keys_and_enter_plays_the_selection(
    shell, qtbot, qtlog
):
    lib, p = shell.library, shell.player
    songs = lib.property("songs")
    played = []  # what the player was handed, cued where there's no sound device
    p.nowPlaying.connect(played.append)
    lib.show("songs")
    settle(shell, qtbot)
    qtbot.waitUntil(lambda: song_row(shell, "songs", "Kindling 2") is not None, timeout=WAIT)

    def row(title):
        return song_row(shell, "songs", title)

    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    click_row(shell, row("Glass Harbor 2"))
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 1, timeout=WAIT)
    click_row(shell, row("Kindling 1"), ctrl)
    click_row(shell, row("Kindling 2"), shift)  # from Kindling 1
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 2, timeout=WAIT)
    assert row("Kindling 1").property("selected") and row("Kindling 2").property("selected")
    assert selected_of(row("Kindling 2")) and not selected_of(row("Glass Harbor 2"))
    # the current row's ring shows only once the keys are in use (R18.2): not after a click
    assert not row("Kindling 2").property("ringed")
    press(shell, Qt.Key.Key_Shift)
    qtbot.waitUntil(lambda: row("Kindling 2").property("ringed"), timeout=WAIT)
    assert not row("Kindling 1").property("ringed")
    bar = one(shell, "songsSelectionBar")
    qtbot.waitUntil(lambda: visible(bar), timeout=WAIT)
    assert one(shell, "selectionText").property("text") == "2 songs"
    check = [i for i in tree.walk(row("Tide Tables 1"))  # its checkbox, not the row's mark
             if i.property("mark") in ("all", "none")][0]  # fmt: skip
    click(shell, check)  # its checkbox: added
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 3, timeout=WAIT)
    press(shell, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 0, timeout=WAIT)
    assert not visible(bar)
    press(shell, Qt.Key.Key_A, ctrl)
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 9, timeout=WAIT)
    click(shell, one(shell, "selectAllSongs"))  # all selected: none
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 0, timeout=WAIT)
    press(shell, Qt.Key.Key_Up)  # the current row, Tide Tables 1, moves up and is selected
    press(shell, Qt.Key.Key_Up, shift)
    qtbot.waitUntil(lambda: songs.property("selectionCount") == 2, timeout=WAIT)
    assert row("Glass Harbor 2").property("selected") and row("Glass Harbor 3").property("selected")
    press(shell, Qt.Key.Key_Return)  # from the first selected, the rest of the list after it
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played == ["Lumen Drift/Glass Harbor/02.flac"] and len(p.queue.upcoming) == 7
    # a right click on a row in the selection: the menu (SongMenu.qml, a Popup: read from its
    # source) takes all of it, as the model's songs_at decides
    assert "onMenu: songMenu.openFor(view.songs, index)" in tree.qml("SongsView.qml")
    play_next = tree.qml_item(tree.qml("SongMenu.qml"), "playNext")
    assert "onTriggered: menu.player.playNext(menu.songs, menu.row)" in play_next
    n = next(i for i in range(songs.rowCount()) if songs.row(i)["title"] == "Glass Harbor 3")
    p.playNext(songs, n)
    qtbot.waitUntil(lambda: len(p.queue.upcoming) == 9, timeout=WAIT)
    assert [e.added for e in p.queue.upcoming[:3]] == [True, True, False]
    click(shell, one(shell, "playNextSelection"))  # the bar's Play next
    qtbot.waitUntil(lambda: len(p.queue.upcoming) == 11, timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_an_albums_songs_are_selected_and_enter_plays_them_and_up_next_takes_its_keys(
    shell, qtbot, qtlog
):
    lib, p = shell.library, shell.player
    played = []
    p.nowPlaying.connect(played.append)
    lib.go({"view": "album", "album": "Glass Harbor"})
    settle(shell, qtbot)
    tracks = lib.property("album").property("songs")
    qtbot.waitUntil(lambda: song_row(shell, "albumSongs", "Glass Harbor 3") is not None,
                    timeout=WAIT)  # fmt: skip
    click_row(shell, song_row(shell, "albumSongs", "Glass Harbor 2"))
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 1, timeout=WAIT)
    assert selected_of(song_row(shell, "albumSongs", "Glass Harbor 2"))
    press(shell, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 2, timeout=WAIT)
    press(shell, Qt.Key.Key_Enter)
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played == ["Lumen Drift/Glass Harbor/02.flac"] and len(p.queue.upcoming) == 1
    p.toggleUpNext()
    panel = one(shell, "upNext")
    qtbot.waitUntil(lambda: visible(panel), timeout=WAIT)
    rows = one(shell, "upNextRows").property("contentItem").childItems()
    nxt = next(r for r in rows if r.property("kind") == "next")
    click_row(shell, nxt)
    qtbot.waitUntil(lambda: nxt.property("selected") is True, timeout=WAIT)
    press(shell, Qt.Key.Key_Delete)
    qtbot.waitUntil(lambda: len(p.queue.upcoming) == 0, timeout=WAIT)
    press(shell, Qt.Key.Key_Escape)  # nothing selected now: Up next closes
    qtbot.waitUntil(lambda: not p.property("upNextOpen"), timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


# ---------- Folders (R2.9) ----------


@pytest.mark.slow
@pytest.mark.parametrize(
    "step",
    [
        {"view": "folders", "folder": "", "mode": "small"},
        {"view": "folders", "folder": "Lumen Drift", "mode": "large"},
        {"view": "folders", "folder": "", "mode": "cards", "select": ["Lumen Drift"]},
        {"view": "folders", "folder": "Lumen Drift", "mode": "list",
         "select": ["Lumen Drift/Tide Tables"]},
        {"view": "folders", "folder": "Lumen Drift/Glass Harbor"},
        {"view": "folders", "folder": "", "mode": "large", "search": "tide"},
        {"view": "folders", "folder": "", "mode": "list", "search": "tide"},
    ],
)  # fmt: skip
def test_folders_loads_in_every_mode_with_no_warning_and_its_text_in_its_boxes(
    shell, qtbot, qtlog, step
):
    shell.library.go(step)
    qtbot.waitUntil(lambda: not shell.library.property("searching"), timeout=WAIT)
    settle(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []
    shell.window.setWidth(1920)
    settle(shell, qtbot)
    assert layout.faults(shell.window) == []


def tiles(shell):
    found = [i for i in tree.walk(shell.window.contentItem()) if i.inherits("FolderTile_QMLTYPE")
             or (i.property("cover") is not None and i.property("line") is not None
                 and i.property("large") is not None)]  # fmt: skip
    return sorted(found, key=lambda i: (i.mapToScene(QPointF(0, 0)).y(),
                                        i.mapToScene(QPointF(0, 0)).x()))  # fmt: skip


@pytest.mark.slow
def test_a_folders_mosaic_and_cover_are_shown_and_one_with_no_art_its_dashed_tile(shell, qtbot):
    shell.library.go({"view": "folders", "folder": "", "mode": "small"})
    shot = settle(shell, qtbot)
    lumen, mara, lanterns = tiles(shell)
    for tile, x, color in ((lumen, 0.25, "#3366cc"), (lumen, 0.75, "#33aa66"),
                           (lanterns, 0.5, "#cc6633")):  # fmt: skip
        p = tile.mapToScene(QPointF(tile.width() * x, tile.width() / 2)).toPoint()
        got, want = shot.pixelColor(p), QColor(color)  # the thumbnails are JPEG: near, not exact
        assert max(abs(got.red() - want.red()), abs(got.green() - want.green()),
                   abs(got.blue() - want.blue())) <= 6, (got.name(), color)  # fmt: skip
    p = mara.mapToScene(QPointF(mara.width() / 2, mara.width() / 2)).toPoint()
    assert shot.pixelColor(p).name() not in ("#3366cc", "#33aa66", "#cc6633")


@pytest.mark.slow
def test_clicks_select_open_and_play_folders_and_the_crumbs_and_keys_go_up_and_back(shell, qtbot):
    lib = shell.library
    f = lib.property("folders")
    m = f.property("model")
    played = []  # what the player was handed, cued where there's no sound device
    shell.player.nowPlaying.connect(played.append)
    lib.go({"view": "folders", "folder": "", "mode": "small"})
    settle(shell, qtbot)
    lumen, mara, _ = tiles(shell)
    click(shell, lumen, 40, 40)
    qtbot.waitUntil(lambda: f.property("selectionCount") == 1, timeout=WAIT)
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     mara.mapToScene(QPointF(40, 40)).toPoint())  # fmt: skip
    qtbot.waitUntil(lambda: f.property("selectionText") == "2 folders · 7 songs",
                    timeout=WAIT)  # fmt: skip
    settle(shell, qtbot)
    click(shell, one(shell, "playSelection"))
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played == ["Lumen Drift/Glass Harbor/01.flac"]
    click(shell, one(shell, "clearSelection"))
    qtbot.waitUntil(lambda: f.property("selectionCount") == 0, timeout=WAIT)
    at = lumen.mapToScene(QPointF(40, 40)).toPoint()
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift", timeout=WAIT)
    assert lib.property("viewCount") == "2 folders · 5 songs"
    f.open("Lumen Drift/Tide Tables")
    settle(shell, qtbot)
    assert visible(one(shell, "strip"))
    crumb = [c for c in items(shell.window.contentItem(), "crumb") if c.property("text") ==
             "Lumen Drift"][0]  # fmt: skip
    click(shell, crumb)
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift", timeout=WAIT)
    shell.window.requestActivate()
    qtbot.waitUntil(lambda: shell.window.isActive(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift/Tide Tables", timeout=WAIT)
    key(shell, Qt.Key.Key_Backspace)
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift", timeout=WAIT)
    QTest.mouseClick(shell.window, Qt.MouseButton.BackButton, Qt.KeyboardModifier(0),
                     QPointF(700, 600).toPoint())  # the mouse's back button  # fmt: skip
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift/Tide Tables", timeout=WAIT)
    key(shell, Qt.Key.Key_Backspace)
    qtbot.waitUntil(lambda: f.property("path") == "Lumen Drift", timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    qtbot.waitUntil(lambda: f.property("path") == "", timeout=WAIT)
    settle(shell, qtbot)
    click(shell, tiles(shell)[2], 40, 40)  # The Paper Lanterns, then Enter opens it
    qtbot.waitUntil(lambda: f.property("selectionCount") == 1, timeout=WAIT)
    key(shell, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: f.property("path") == "The Paper Lanterns", timeout=WAIT)
    key(shell, Qt.Key.Key_Right)  # the next row selected
    key(shell, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: f.property("path") == "The Paper Lanterns/Northbound Static",
                    timeout=WAIT)  # fmt: skip
    key(shell, Qt.Key.Key_Down)
    key(shell, Qt.Key.Key_Return)  # a file: played
    qtbot.waitUntil(lambda: len(played) == 2, timeout=WAIT)
    assert played[1] == "The Paper Lanterns/Northbound Static/01.flac"
    assert m.rowCount() == 2


@pytest.mark.slow
def test_the_roots_slash_stands_before_the_crumbs_and_opens_the_root(shell, qtbot):
    """R2.9.1, #143: inside a folder a / stands for the root before the first crumb, as the ›
    between them, named for a screen reader as the root's title is; a click on it opens the root,
    where it goes with the crumbs."""
    lib = shell.library
    f = lib.property("folders")
    lib.go({"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "small"})
    settle(shell, qtbot)
    slash = one(shell, "rootCrumb")
    shown = [c for c in items(shell.window.contentItem(), "crumb") if visible(c)]
    assert visible(slash) and slash.property("text") == "/"
    assert [c.property("text") for c in shown] == ["Lumen Drift", "Tide Tables"]
    at = slash.mapToScene(QPointF(0, 0)).x()
    assert at + slash.width() <= shown[0].mapToScene(QPointF(0, 0)).x()  # before the first
    face = QAccessible.queryAccessibleInterface(slash)
    assert face.role() == QAccessible.Role.Link
    assert face.text(QAccessible.Text.Name) == "Your music folders"
    assert one(shell, "header").property("leadText") == "/ Lumen Drift › Tide Tables"
    assert layout.faults(shell.window) == []
    click(shell, slash)
    qtbot.waitUntil(lambda: f.property("path") == "", timeout=WAIT)
    settle(shell, qtbot)
    assert not visible(one(shell, "rootCrumb"))
    assert lib.property("title") == "Your music folders"


@pytest.mark.slow
def test_a_folder_of_songs_strip_has_play_and_a_plain_more_acting_on_the_selection_or_all(
    shell, qtbot, qtlog
):
    """R2.9.7, #143 (L08, L19): the strip's Play plays the folder, or the songs selected, saying
    "Play 2 selected" in its tooltip; its menu (a long press, a right click or the Menu key) has
    Play now, Play next and Add to queue; a plain ⋮ after it, no border, opens Infer from path,
    Edit tags, Album art, then Add to playlist ›, Organize files… and Show in folder, each
    on what the strip acts on, saying "(2 selected)". Infer from path, Edit tags and Album art
    are no longer buttons of their own. Both menus are RaisedMenus, the mini player's look."""
    lib = shell.library
    f = lib.property("folders")
    played = []
    shell.player.nowPlaying.connect(played.append)
    lib.go({"view": "folders", "folder": "Lumen Drift/Tide Tables", "mode": "small"})
    settle(shell, qtbot)
    play, more = one(shell, "playFolder"), one(shell, "folderMore")
    strip = f.property("strip")
    assert play.property("label") == "Play" and play.property("primary")
    assert play.property("menus") and play.property("tip") == ""
    assert play.mapToScene(QPointF(0, 0)).x() < more.mapToScene(QPointF(0, 0)).x()
    assert more.property("color").alpha() == 0  # plain: no box until the pointer is over it
    face = QAccessible.queryAccessibleInterface(more)
    assert face.role() == QAccessible.Role.ButtonMenu and face.text(QAccessible.Text.Name)
    gone = ("inferFolder", "editFolder", "folderArt")
    assert not [n for n in gone if items(shell.window.contentItem(), n)]
    assert layout.faults(shell.window) == []
    click(shell, play)
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played[-1] == "Lumen Drift/Tide Tables/01.flac"  # the folder, from its first
    m = f.property("model")
    m.click(1, False, False)
    qtbot.waitUntil(lambda: play.property("tip") == "Play 1 selected", timeout=WAIT)
    assert strip.property("note") == "(1 selected)"
    click(shell, play)
    qtbot.waitUntil(lambda: played[-1] == "Lumen Drift/Tide Tables/02.flac", timeout=WAIT)
    # the menus (Popups: read from FoldersView.qml, never touched), each entry the strip's
    view = tree.qml("FoldersView.qml")
    assert "onMenu: playMenu.popup(playFolder, 0, playFolder.height + 4)" in view
    assert "TapHandler { onTapped: folderMore.open() }" in view
    plays = view[view.index("id: playMenu") : view.index("id: stripMenu")]
    order = ["playNow", "playNextFolder", "addToQueueFolder"]
    assert [plays.index(f'objectName: "{n}"') for n in order] == sorted(
        plays.index(f'objectName: "{n}"') for n in order
    )
    assert (
        "RaisedMenu {\n        id: playMenu" in view
        and "RaisedMenu {\n        id: stripMenu" in view
    )
    for name, call in [
        ("playNow", "view.folders.playStrip()"),
        ("playNextFolder", "view.player.playNext(view.folders.strip, -1)"),
        ("addToQueueFolder", "view.player.addToQueue(view.folders.strip, -1)"),
        ("inferFolder", "view.infer.openSelection(view.folders.strip)"),
        ("editFolder", "view.edit.editSelection(view.folders.strip)"),
        ("folderArt", "view.art.openSongs(view.folders.strip.songs(), view.folders.title)"),
        ("organizeFolder", "view.organize.openSelection(view.folders.strip)"),
        ("revealFolder", "view.attention.showRow(view.folders.strip, -1)"),
    ]:
        entry = tree.qml_item(view, name)
        assert f"onChosen: {call}" in entry, name
        assert "detail: view.folders.strip.note" in entry, name
    menu = view[view.index("id: stripMenu") :]
    order = ["inferFolder", "editFolder", "folderArt", "stripPlaylists", "organizeFolder",
             "revealFolder"]  # fmt: skip
    found = [menu.index(f'objectName: "{n}"') for n in order]
    assert found == sorted(found)
    between = menu[found[2] : found[3]]
    assert "RaisedSeparator { }" in between  # Album art, a line, then Add to playlist
    # Add to playlist: the one menu of the playlists (AddToPlaylistMenu), adding the strip's
    adding = tree.qml_item(view, "stripPlaylists")
    assert "AddToPlaylistMenu {" in menu[found[2] : found[3]]
    for binding in ("songs: view.folders.strip", "row: -1", "detail: view.folders.strip.note"):
        assert binding in adding, binding
    playlists = tree.qml("AddToPlaylistMenu.qml")
    assert 'title: qsTr("Add to playlist")' in playlists
    assert "onChosen: menu.playlists.addTo(playlistId, menu.songs, menu.row)" in playlists
    assert "onChosen: menu.playlists.createFrom(menu.songs, menu.row)" in playlists
    # Play next and Add to queue: the song selected
    shell.player.addToQueue(strip, -1)
    m.clearSelection()
    qtbot.waitUntil(lambda: strip.property("note") == "", timeout=WAIT)
    assert len(strip.songs()) == 2
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_a_drag_box_and_lists_checkboxes_select_and_the_selection_stays_across_modes(shell, qtbot):
    lib = shell.library
    f = lib.property("folders")
    lib.go({"view": "folders", "folder": "", "mode": "small"})
    settle(shell, qtbot)
    lumen, mara, _ = tiles(shell)
    start = lumen.mapToScene(QPointF(-2, lumen.width() + 70)).toPoint()  # under the tiles
    end = mara.mapToScene(QPointF(30, 30)).toPoint()
    QTest.mousePress(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), start)
    for n in range(1, 11):
        QTest.mouseMove(shell.window, start + (end - start) * (n / 10))
    QTest.mouseRelease(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), end)
    qtbot.waitUntil(lambda: f.property("selectionCount") == 2, timeout=WAIT)
    lib.setMode("list")
    settle(shell, qtbot)
    assert f.property("selectionCount") == 2 and f.property("selectionState") == "some"
    click(shell, one(shell, "selectAll"))  # some selected: none
    qtbot.waitUntil(lambda: f.property("selectionState") == "none", timeout=WAIT)
    click(shell, one(shell, "selectAll"))  # none: all
    qtbot.waitUntil(lambda: f.property("selectionState") == "all", timeout=WAIT)
    click(shell, one(shell, "selectAll"))
    qtbot.waitUntil(lambda: f.property("selectionState") == "none", timeout=WAIT)
    rows = one(shell, "folderRows")
    check = [i for i in tree.walk(rows) if i.property("mark") in ("all", "none") and visible(i)][0]
    click(shell, check)
    qtbot.waitUntil(lambda: f.property("selectionCount") == 1, timeout=WAIT)


@pytest.mark.slow
def test_long_paths_fold_their_middle_crumbs_into_a_menu(shell, qtbot):
    deep = "/".join(["A rather long folder name"] * 6)
    fill_one = [scanner.Read(scanner.Seen(f"{deep}/1.flac", 10, 1), Tags(title="Deep"),
                             AudioInfo("flac", 200.0, 900, 44100, 2), "deep")]  # fmt: skip
    shell.index.write(lambda c: scanner.write_batch(c, fill_one, {})).result()
    shell.library.reload()
    shell.library.go({"view": "folders", "folder": deep})
    settle(shell, qtbot)
    shown = [c.property("text") for c in items(shell.window.contentItem(), "crumb")
             if visible(c)]  # fmt: skip
    assert shown[1] == "…" and len(shown) < 6
    assert layout.faults(shell.window) == []
    more = [c for c in items(shell.window.contentItem(), "crumb") if c.property("text") == "…"][0]
    # the folded crumbs' menu (a Popup: read from ViewHeader.qml) lists them, each opening its
    # folder
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index("id: foldedMenu") :]
    assert "? foldedMenu.popup(parent, 0, parent.height + 4)" in header
    assert "model: header.crumbList.slice(1, 1 + header.folded)" in menu
    assert "onTriggered: header.library.folders.open(modelData.path)" in menu
    assert more.isVisible()
    folded = one(shell, "header").property("folded")
    crumbs = shell.library.property("crumbs")
    shown_in_menu = crumbs[1 : 1 + folded]
    assert folded >= 1 and {c["name"] for c in shown_in_menu} == {"A rather long folder name"}
    shell.library.property("folders").open(shown_in_menu[0]["path"])
    qtbot.waitUntil(lambda: shell.library.property("folders").property("path").count("/") == 1,
                    timeout=WAIT)  # fmt: skip


@pytest.fixture
def crowded(tmp_path, qapp):
    """A root of 40 folders, each a song and its red cover: more lines of tiles than fit."""
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                 FakeClock(), lambda: ThreadPoolExecutor(1),
                 lambda: player.Engine(output=QAudioDevice))  # fmt: skip
    images, batch, red = {}, [], png("#cc3344")
    for n in range(1, 41):
        folder = f"Band {n:02d}"
        os.makedirs(root / folder)
        (root / folder / "cover.png").write_bytes(red)
        images[folder] = [art.Image("cover.png", 1, 1)]
        path = f"{folder}/01.flac"
        tags = Tags(title=f"Song {n}", artist=folder, album=f"Album {n}", track=1)
        info = AudioInfo("flac", 200.0, 900, 44100, 2)
        batch.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    s.index.write(lambda c: scanner.write_batch(c, batch, {}, images)).result()
    s.library.reload()
    s.window.resize(1280, 800)
    s.window.show()
    yield s
    s.close()


@pytest.mark.slow
@pytest.mark.parametrize("size", [100, 150])
@pytest.mark.parametrize("mode", ["large", "small", "cards"])
def test_a_grids_last_line_half_in_view_draws_every_tile(crowded, qtbot, mode, size):
    """R2.9.4, #143: the image modes lay a line of tiles out as one list's rows, the first holding
    the line's height and the rest drawn beside it from rows of no height at its foot. With the
    view's foot across a line, those rows lay past the view, which culled them: the line showed
    its first tile alone. Every tile of the line half in view is drawn, at 100 % and 150 %."""
    shell = crowded
    shell.zoom.set_text_size(size)
    width = 1280 / (size / 100)
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(width),
                    timeout=WAIT)  # fmt: skip
    shell.library.go({"view": "folders", "folder": "", "mode": mode})
    settle(shell, qtbot)
    rows = one(shell, "folderRows")
    columns, cell = rows.property("columns"), rows.property("cellHeight")
    assert columns >= 2 and rows.property("count") == 40
    line = 3  # the fourth line's top half in view, its foot past the view's: the view's last
    rows.setProperty("contentY", line * cell + cell / 2 - rows.height())
    settle(shell, qtbot)
    first = next(r for r in rows.property("contentItem").childItems()
                 if r.property("index") == line * columns)  # fmt: skip
    assert first.y() == pytest.approx(line * cell)
    image = settle(shell, qtbot)
    top = first.mapToScene(QPointF(0, 0)).y()
    assert top < rows.mapToScene(QPointF(0, rows.height())).y()  # in view
    inset = 30 if mode == "cards" else 20  # inside the cover: a card's sits at its left
    for column in range(columns):
        x = rows.mapToScene(QPointF(column * rows.property("cellWidth") + inset, 0)).x()
        y = top + inset * shell.zoom.factor
        seen = QColor(image.pixel(int(x), int(y)))
        red = seen.red() > 150 and seen.green() < 100 and seen.blue() < 100  # its cover
        assert red, f"column {column}: {seen.name()} at {x:.0f}, {y:.0f}"
    assert layout.faults(shell.window) == []


@pytest.mark.slow
@pytest.mark.parametrize(
    ("step", "name"),
    [
        ({"view": "albums"}, "albums"),
        ({"view": "artists"}, "artists"),
        ({"view": "folders", "folder": "", "mode": "small"}, "folderRows"),
        ({"view": "folders", "folder": "", "mode": "large"}, "folderRows"),
        ({"view": "folders", "folder": "", "mode": "cards"}, "folderRows"),
    ],
)
def test_every_grid_keeps_its_tiles_one_size_and_leaves_the_rest_at_the_rows_end(
    crowded, qtbot, step, name
):
    """R2.6.2, #148: a grid's cells keep their one size as the window widens, more of them to a
    row, the room they don't fill at the row's end; ↓ steps by the columns it has (R6.9)."""
    shell = crowded
    shell.library.go(step)
    settle(shell, qtbot)
    grid = one(shell, name)
    cells, columns = [], []
    for width in (1280, 1700):
        shell.window.setWidth(width)
        qtbot.waitUntil(lambda w=width: shell.window.contentItem().width() == w, timeout=WAIT)
        settle(shell, qtbot)
        cell = grid.property("cellWidth")
        assert grid.property("columns") == int(grid.width() // cell)  # as many as fit
        cells.append(cell)
        columns.append(grid.property("columns"))
    assert cells[0] == cells[1] and columns[1] > columns[0]
    grid.forceActiveFocus()
    qtbot.waitUntil(lambda: grid.hasActiveFocus() or grid.property("activeFocus"), timeout=WAIT)
    if name == "folderRows":
        folders = shell.library.property("folders")
        key(shell, Qt.Key.Key_Right)  # the first current, then the second
        key(shell, Qt.Key.Key_Left)
        key(shell, Qt.Key.Key_Down)
        qtbot.waitUntil(lambda: folders.property("model").is_selected(columns[1]), timeout=WAIT)
    else:
        grid.setProperty("currentIndex", 0)
        key(shell, Qt.Key.Key_Down)
        qtbot.waitUntil(lambda: grid.property("currentIndex") == columns[1], timeout=WAIT)


def cards(shell):
    found = [i for i in tree.walk(shell.window.contentItem())
             if i.metaObject().className().startswith("FolderCard_QMLTYPE")]  # fmt: skip
    return sorted(found, key=lambda i: (i.mapToScene(QPointF(0, 0)).y(),
                                        i.mapToScene(QPointF(0, 0)).x()))  # fmt: skip


@pytest.mark.slow
def test_a_folders_songs_follow_its_folders_in_every_mode_at_their_size_told_apart_by_style(
    shell, qtbot, qtlog
):
    """R2.9.4, R2.9.7, #148 (L26, L27): in a folder of folders and songs the strip heads it, and
    the mode governs its songs: in the image modes each song is a tile of the folders' size after
    them in the one grid, untinted, its name in the regular weight, its time under it, its mark
    (R2.8.2) naming its problems; in Cards a plain card; in List a row of the one table, its track
    number under # (#165), its path-match chip under FROM PATH. A song's tile is selected by a
    click, played by a double click, outlined with the cover's bars while it plays, and has the
    menu a folder's has."""
    lib = shell.library
    f = lib.property("folders")
    m = f.property("model")
    song = [scanner.Read(scanner.Seen("Lumen Drift/Harbor Lights.flac", 10, 1),
                         Tags(title="Harbor Lights", artist="Lumen Drift", track=7, disc=2),
                         AudioInfo("flac", 238.0, 900, 44100, 2), "harbor")]  # fmt: skip
    shell.index.write(lambda c: scanner.write_batch(c, song, {})).result()
    shell.index.write(lambda c: c.execute(
        "UPDATE song SET path_state = ?, encoding = 'cp1251', latin1 = 'title'"
        " WHERE path = 'Lumen Drift/Harbor Lights.flac'", (patterns.BARE,))).result()  # fmt: skip
    lib.reload()
    played = []
    shell.player.nowPlaying.connect(played.append)
    lib.go({"view": "folders", "folder": "Lumen Drift", "mode": "small"})
    settle(shell, qtbot)
    assert visible(one(shell, "strip")) and f.property("stripShown")
    glass, tide, harbor = tiles(shell)
    assert [t.property("song") for t in (glass, tide, harbor)] == [False, False, True]
    assert harbor.width() == glass.width() and harbor.height() == glass.height()
    assert harbor.mapToScene(QPointF(0, 0)).y() == glass.mapToScene(QPointF(0, 0)).y()  # one row
    assert harbor.property("line") == "3:58"
    mark = [i for i in tree.walk(harbor) if i.objectName() == "problemMark"][0]
    assert visible(mark)
    assert harbor.property("problem") == "Tags in the wrong encoding"  # its mark's (R2.8.2)
    assert not [i for i in tree.walk(glass) if i.objectName() == "problemMark" and visible(i)]
    assert layout.faults(shell.window) == []
    click(shell, harbor, 40, 40)
    qtbot.waitUntil(lambda: f.property("selectionText") == "1 song", timeout=WAIT)
    at = harbor.mapToScene(QPointF(40, 40)).toPoint()
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: bool(played), timeout=WAIT)
    assert played == ["Lumen Drift/Harbor Lights.flac"]
    m.set_playing("Lumen Drift/Harbor Lights.flac")
    qtbot.waitUntil(lambda: harbor.property("playing"), timeout=WAIT)
    bars = [i for i in tree.walk(harbor) if i.objectName() == "playingCover" and visible(i)]
    assert len(bars) == 1  # the cover's bars and line, on its panel (#146)
    view = tree.qml("FoldersView.qml")  # the right click's menu: the one a folder's has
    assert view.count("onMenu: songMenu.openFor(view.rowsModel, cell.index)") == 3
    lib.setMode("cards")
    settle(shell, qtbot)
    glass_card, _, harbor_card = cards(shell)
    assert harbor_card.width() == glass_card.width() and harbor_card.property("song")
    assert harbor_card.property("tint") == "" and harbor_card.property("line") == "3:58"
    assert layout.faults(shell.window) == []
    lib.setMode("list")
    settle(shell, qtbot)
    rows = [r for r in items(shell.window.contentItem(), "folderListRow") if visible(r)]
    assert [r.property("isFolder") for r in rows] == [True, True, False]
    chip = [i for i in tree.walk(rows[2]) if i.objectName() == "pathChip"][0]
    assert visible(chip) and chip.property("label") == "Untagged"
    # #165: # its track number alone, its disc unseen, before its name; a folder's empty
    number = [i for i in tree.walk(rows[2]) if i.property("text") == "7" and visible(i)]
    name = [i for i in tree.walk(rows[2]) if i.property("text") == "Harbor Lights.flac"]
    assert len(number) == 1 and number[0].x() < name[0].x()
    assert rows[0].property("track") == "" and not [
        i for i in tree.walk(rows[2]) if str(i.property("text") or "").startswith("2")
    ]  # fmt: skip
    head = [i for i in tree.walk(one(shell, "selectAll").parentItem()) if i.property("text") == "#"]
    assert len(head) == 1 and visible(head[0])
    assert layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


# ---------- disc headings (R2.6.3, #166) ----------

HYMNS = "Ironwood Choir/Hymns for Machines"


@pytest.fixture
def discs(tmp_path, qapp):
    """An album on two discs of 12 songs in its one folder, "1-01.flac" to "2-12.flac", the Disc
    total tagged on the first disc's alone; and a folder of bonus songs inside it."""
    root = tmp_path / "Music"
    root.mkdir()
    s = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                 FakeClock(), lambda: ThreadPoolExecutor(1),
                 lambda: player.Engine(output=QAudioDevice))  # fmt: skip
    batch, info = [], AudioInfo("flac", 200.0, 900, 44100, 2)
    for disc in (1, 2):
        for t in range(1, 13):
            tags = Tags(title=f"Hymn {disc}.{t}", artist="Ironwood Choir",
                        album="Hymns for Machines", track=t, disc=disc,
                        disctotal=2 if disc == 1 else None)  # fmt: skip
            path = f"{HYMNS}/{disc}-{t:02d}.flac"
            batch.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    bonus = Tags(title="Bonus", artist="Ironwood Choir", album="Hymns Bonus", track=1)
    path = f"{HYMNS}/Bonus/01.flac"
    batch.append(scanner.Read(scanner.Seen(path, 10, 1), bonus, info, path))
    s.index.write(lambda c: scanner.write_batch(c, batch, {})).result()
    s.library.reload()
    s.window.show()
    yield s
    s.close()


def row_at(rows, i):
    """Row `i` of the list `rows` as its delegate draws it; None while it isn't made."""
    content = rows.property("contentItem")
    found = [r for r in content.childItems() if r.property("index") == i
             and r.property("headed") is not None and r.isVisible()]  # fmt: skip
    return found[0] if found else None


def scroll_to(rows, qtbot, i, into):
    """`rows` scrolled so its top is `into` row `i`'s top (its heading's, when it has one)."""
    QMetaObject.invokeMethod(rows, "positionViewAtIndex", Q_ARG(int, i), Q_ARG(int, 0))
    qtbot.waitUntil(lambda: row_at(rows, i) is not None, timeout=WAIT)
    rows.setProperty("contentY", row_at(rows, i).y() + into)


def scene_y(item, y=0.0):
    return item.mapToScene(QPointF(0, y)).y()


@pytest.mark.slow
def test_an_albums_page_heads_each_disc_and_holds_its_heading_at_the_top_as_it_scrolls(
    discs, qtbot, qtlog
):
    """R2.6.3, as R11.4.3: "Disc 1 of 2" over the first disc's first song, "Disc 2 of 2" over the
    second's (its Disc total untagged, the first disc's says 2); scrolled, the heading of the disc
    at the top stays there, the rows going out of sight under it, until it goes with the disc's
    last row."""
    discs.library.go({"view": "album", "album": "Hymns for Machines"})
    settle(discs, qtbot)
    songs = one(discs, "albumSongs")
    tracks = discs.library.property("album").property("songs")
    qtbot.waitUntil(lambda: row_at(songs, 0) is not None, timeout=WAIT)
    assert row_at(songs, 0).property("heading") == "Disc 1 of 2"
    assert row_at(songs, 1).property("heading") == "" and row_at(songs, 1).property("headed") == 0
    assert tracks.group_of(12) == ("Disc 2 of 2", True)
    pinned = tree.one(discs.window.contentItem(), "albumPinned")
    assert not pinned.isVisible()  # every heading in its place
    scroll_to(songs, qtbot, 3, 10)  # into the first disc: its heading held at the top
    qtbot.waitUntil(lambda: pinned.isVisible(), timeout=WAIT)
    assert pinned.property("text") == "Disc 1 of 2" and pinned.property("y") == 0
    top = scene_y(songs.parentItem())  # the list's top, clipped away to the heading's foot
    assert top == pytest.approx(scene_y(pinned, 28), abs=1)
    assert layout.faults(discs.window) == []
    scroll_to(songs, qtbot, 11, -10)  # its last row's top 10 under the list's top: they go together
    qtbot.waitUntil(lambda: pinned.property("y") == pytest.approx(-18, abs=1), timeout=WAIT)
    assert pinned.property("text") == "Disc 1 of 2"
    scroll_to(songs, qtbot, 12, 40)  # into the second disc
    qtbot.waitUntil(lambda: pinned.property("text") == "Disc 2 of 2", timeout=WAIT)
    assert row_at(songs, 12).property("heading") == "Disc 2 of 2"
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_keys_clicks_and_drags_on_an_albums_page_go_over_its_disc_headings(discs, qtbot):
    """R2.6.3: a heading is no row: Shift+arrow, Shift-click and Ctrl+A select across discs, a
    click on a heading selects nothing, the arrows bring a row into view clear of the heading held
    at the top, and a drag carries the selection across discs, never from a heading."""
    lib = discs.library
    lib.go({"view": "album", "album": "Hymns for Machines"})
    settle(discs, qtbot)
    songs = one(discs, "albumSongs")
    tracks = lib.property("album").property("songs")
    scroll_to(songs, qtbot, 10, 0)
    qtbot.waitUntil(lambda: row_at(songs, 13) is not None, timeout=WAIT)
    click_row(discs, row_at(songs, 11))  # the first disc's last song
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 1, timeout=WAIT)
    press(discs, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)  # and the second's first
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 2, timeout=WAIT)
    chosen = set(tracks.selected_songs())
    assert [tracks.row(i)["title"] for i in range(24) if tracks.song_at(i) in chosen] == [
        "Hymn 1.12", "Hymn 2.1"]  # fmt: skip
    click_row(discs, row_at(songs, 13), Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 3, timeout=WAIT)
    heading = row_at(songs, 12)
    QTest.mouseClick(discs.window, Qt.MouseButton.LeftButton, PLAIN,
                     heading.mapToScene(QPointF(300, 14)).toPoint())  # fmt: skip
    qtbot.wait(100)  # nothing happens
    assert tracks.property("selectionCount") == 3
    ran = []  # a drag from a selected row carries the selection, across the discs
    discs.dragging._run = lambda drag: ran.append(json.loads(bytes(drag.mimeData().data(dnd.MIME))))
    start = row_at(songs, 12).mapToScene(QPointF(300, 28 + 20)).toPoint()
    QTest.mousePress(discs.window, Qt.MouseButton.LeftButton, PLAIN, start)
    for n in range(1, 8):
        QTest.mouseMove(discs.window, start + QPointF(n * 2, n * 6).toPoint())
    qtbot.waitUntil(lambda: ran != [], timeout=WAIT)
    QTest.mouseRelease(discs.window, Qt.MouseButton.LeftButton, PLAIN, start)
    assert ran[0]["songs"] == tracks.selected_songs() and len(ran[0]["songs"]) == 3
    press(discs, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)  # every song, both discs
    qtbot.waitUntil(lambda: tracks.property("selectionCount") == 24, timeout=WAIT)
    scroll_to(songs, qtbot, 5, 10)  # the first disc's heading held over row 5's top
    pinned = tree.one(discs.window.contentItem(), "albumPinned")
    qtbot.waitUntil(lambda: pinned.isVisible(), timeout=WAIT)
    click_row(discs, row_at(songs, 7))
    press(discs, Qt.Key.Key_Up)
    press(discs, Qt.Key.Key_Up)  # row 5, under the heading: brought down clear of it
    qtbot.waitUntil(lambda: tracks.currentRow() == 5, timeout=WAIT)
    row = row_at(songs, 5)
    qtbot.waitUntil(lambda: scene_y(row) >= scene_y(pinned, 28) - 1, timeout=WAIT)
    assert pinned.isVisible() and pinned.property("text") == "Disc 1 of 2"


@pytest.mark.slow
def test_folders_list_heads_each_disc_after_its_folders_and_the_image_modes_do_not(
    discs, qtbot, qtlog
):
    """R2.6.3, R2.9.4: in List, after the folder of bonus songs, "Disc 1 of 2" and "Disc 2 of 2"
    over each disc's first song, held at the list's top as it scrolls by the rows' own heights;
    the arrows and a Shift-click go across the discs. Small images has no heading."""
    lib = discs.library
    lib.go({"view": "folders", "folder": HYMNS, "mode": "list"})
    settle(discs, qtbot)
    rows = one(discs, "folderRows")
    model = lib.property("folders").property("model")
    qtbot.waitUntil(lambda: row_at(rows, 1) is not None, timeout=WAIT)
    assert row_at(rows, 0).property("headed") == 0  # the folder: under none
    assert row_at(rows, 1).property("headed") == 28 and row_at(rows, 2).property("headed") == 0
    assert model.group_of(13) == ("Disc 2 of 2", True)
    pinned = tree.one(discs.window.contentItem(), "folderPinned")
    assert not pinned.isVisible()
    scroll_to(rows, qtbot, 0, 40)  # the folder going: no heading held
    discs.window.grabWindow()
    assert not pinned.isVisible()
    scroll_to(rows, qtbot, 3, 10)
    qtbot.waitUntil(lambda: pinned.isVisible(), timeout=WAIT)
    assert pinned.property("text") == "Disc 1 of 2" and pinned.property("y") == 0
    assert scene_y(rows.parentItem()) == pytest.approx(scene_y(pinned, 28), abs=1)
    assert layout.faults(discs.window) == []
    scroll_to(rows, qtbot, 10, 0)
    qtbot.waitUntil(lambda: row_at(rows, 14) is not None, timeout=WAIT)
    click_row(discs, row_at(rows, 12))  # the first disc's last song
    press(discs, Qt.Key.Key_Down)  # the second's first, selected
    qtbot.waitUntil(lambda: model.selected()[1] == [f"{HYMNS}/2-01.flac"], timeout=WAIT)
    click_row(discs, row_at(rows, 11), Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: len(model.selected()[1]) == 3, timeout=WAIT)
    lib.go({"view": "folders", "folder": HYMNS, "mode": "small"})
    settle(discs, qtbot)
    assert {model.group_of(i) for i in range(model.rowCount())} == {("", False)}
    cells = [
        r for r in rows.property("contentItem").childItems() if r.property("headed") is not None
    ]
    assert cells and {c.property("headed") for c in cells} == {0}
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
