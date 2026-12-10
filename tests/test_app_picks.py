"""Selecting albums, artists and genres (src/musikata/picks.py; R6.12.2, #155): a click selects,
Ctrl-click adds or takes away, Shift-click takes the range, the checkbox adds or takes away, the
arrows move across the grid selecting, Ctrl+A and Esc; a double click or Enter opens, and so does a
plain click with Open on double-click off. The selection is held by key in the list models, and
stands for its songs in the list's order: what the selection bar plays and adds to a playlist."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import fill
from PySide6.QtCore import Qt
from waits import WAIT

from musikata import bridges, edittags, models, picks
from musikata.folders import FolderView
from musikata.genres import GenresModel
from musikata.selection import NOT_MINE
from musikata_core import db

K = Qt.Key
NONE = 0
SHIFT = int(Qt.KeyboardModifier.ShiftModifier.value)
CTRL = int(Qt.KeyboardModifier.ControlModifier.value)
ALT = int(Qt.KeyboardModifier.AltModifier.value)

LIBRARY = [
    {"path": "PL/1.mp3", "artist": "The Paper Lanterns", "album": "Northbound Static",
     "genres": ("Indie Rock",), "track": 1},
    {"path": "MO/S2.mp3", "artist": "Mara Okafor", "album": "Salt & Ember", "track": 2,
     "genres": ("Soul", "Folk")},
    {"path": "MO/S1.mp3", "artist": "Mara Okafor", "album": "Salt & Ember", "track": 1,
     "genres": ("Soul",)},
    {"path": "MO/K1.mp3", "artist": "Mara Okafor", "album": "Kindling", "genres": ("Folk",)},
]  # fmt: skip


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    fill(i, LIBRARY)
    yield i
    i.close()


def song(index, path):
    return index.read().execute("SELECT id FROM song WHERE path = ?", (path,)).fetchone()[0]


def a_list(keys, songs=None):
    """Picks over a fixed list of keys, each standing for the songs `songs` gives it."""
    songs = songs or {}
    return picks.Picks(lambda: keys, lambda k: (songs.get(k, []), f"name {k}"), "album", "albums")


def opened_of(p):
    got = []
    p.opened.connect(got.append)
    return got


# ---------- the rules, as plain functions ----------


def test_a_click_opens_only_with_open_on_double_click_off_and_no_key_held():
    assert not picks.opens_on_click(True, False, False)  # on: a click selects
    assert picks.opens_on_click(False, False, False)  # off: a plain click opens
    assert not picks.opens_on_click(False, True, False)  # off: Ctrl-click (Cmd) selects
    assert not picks.opens_on_click(False, False, True)  # off: Shift-click selects
    assert not picks.opens_on_click(True, True, True)


def test_the_bar_counts_in_its_words_and_says_what_play_and_add_to_playlist_do():
    assert picks.count_text(1, "album", "albums") == "1 album"
    assert picks.count_text(2, "artist", "artists") == "2 artists"
    assert picks.count_text(1200, "genre", "genres") == "1,200 genres"
    p = a_list([1])
    assert p.property("playTip") == "Play the albums selected, from the first"
    assert p.property("actions") == [{
        "label": "Add to playlist", "icon": "playlist",
        "tip": "Add the albums selected to a playlist", "key": "", "later": "",
        "action": "playlist",
    }]  # fmt: skip


def test_the_grid_takes_the_arrows_ctrl_a_and_esc_and_leaves_the_windows_keys():
    assert picks.key_of(int(K.Key_Left), NONE) == ("left", False)
    assert picks.key_of(int(K.Key_Down), SHIFT) == ("down", True)
    assert picks.key_of(int(K.Key_A), CTRL) == ("all", False)
    assert picks.key_of(int(K.Key_Escape), NONE) == ("clear", False)
    assert picks.key_of(int(K.Key_Right), CTRL) == ("", False)  # the next song (R6.9)
    assert picks.key_of(int(K.Key_Left), ALT) == ("", False)  # Back (R6.11)
    assert picks.key_of(int(K.Key_A), NONE) == ("", False)
    assert picks.key_of(int(K.Key_Return), NONE) == ("", False)  # Enter: the view's, it opens


# ---------- clicks ----------


def test_a_click_selects_one_ctrl_click_adds_shift_click_takes_the_range_and_the_box_toggles(
    qtbot,
):
    p = a_list([10, 11, 12, 13, 14])
    opened = opened_of(p)
    with qtbot.waitSignal(p.selectionChanged, timeout=WAIT):
        p.tap(1, False, False, True)
    assert p.selected() == [11] and p.has(11) and not p.has(10)
    p.tap(3, True, False, True)  # Ctrl: added
    assert p.selected() == [11, 13]
    p.tap(1, True, False, True)  # Ctrl on one selected: taken away
    assert p.selected() == [13]
    p.tap(0, False, True, True)  # Shift: the range from the one clicked last (row 1)
    assert p.selected() == [10, 11]
    p.toggle(4)  # its checkbox
    assert p.selected() == [10, 11, 14]
    p.toggle(0)
    assert p.selected() == [11, 14]
    assert p.property("count") == 2 and p.property("text") == "2 albums"
    p.tap(9, False, False, True)  # past the list: nothing
    p.tap(-1, False, False, False)
    assert p.property("count") == 2 and opened == []
    p.clearSelection()
    assert p.selected() == [] and p.property("text") == "0 albums"
    p.selectAll()
    assert p.selected() == [10, 11, 12, 13, 14]


def test_a_double_click_or_enter_opens_and_with_the_setting_off_so_does_a_plain_click():
    p = a_list([10, 11, 12])
    opened = opened_of(p)
    p.activate(2)  # a double click, or Enter on the current one
    assert opened == [12] and p.selected() == []
    p.activate(5)
    assert opened == [12]
    p.tap(0, False, False, False)  # Open on double-click off: a click opens
    assert opened == [12, 10] and p.selected() == []
    p.tap(1, True, False, False)  # off, Ctrl-click selects
    p.tap(2, False, True, False)  # off, Shift-click takes the range
    assert p.selected() == [11, 12] and opened == [12, 10]


def test_the_shown_callback_is_told_of_each_change_of_the_selection():
    told = []
    p = picks.Picks(lambda: [1, 2], lambda k: ([], ""), "genre", "genres", lambda: told.append(1))
    p.tap(0, False, False, True)
    p.toggle(1)
    p.clearSelection()
    p.activate(0)  # opening changes nothing
    assert len(told) == 3


# ---------- keys ----------


def test_the_arrows_move_across_the_grids_columns_selecting_and_shift_takes_the_range():
    p = a_list(list(range(7)))  # three to a line: 0 1 2 / 3 4 5 / 6
    assert p.press(int(K.Key_Right), NONE, 3, -1) == 0  # none current: the first
    assert p.selected() == [0]
    assert p.press(int(K.Key_Down), NONE, 3, 0) == 3
    assert p.selected() == [3]
    assert p.press(int(K.Key_Right), SHIFT, 3, 3) == 4
    assert p.press(int(K.Key_Down), SHIFT, 3, 4) == 6  # a shorter last line: its last tile
    assert p.selected() == [3, 4, 5, 6]
    assert p.press(int(K.Key_Up), NONE, 3, 6) == 3
    assert p.selected() == [3]
    p.clearSelection()
    assert p.press(int(K.Key_Left), SHIFT, 3, 2) == 1  # no anchor: the range from the current
    assert p.selected() == [1, 2]


def test_ctrl_a_selects_all_esc_clears_and_is_not_the_grids_with_nothing_selected():
    p = a_list([1, 2, 3])
    assert p.press(int(K.Key_A), CTRL, 3, -1) == -1 and p.selected() == [1, 2, 3]
    assert p.press(int(K.Key_Escape), NONE, 3, -1) == -1 and p.selected() == []
    assert p.press(int(K.Key_Escape), NONE, 3, -1) == NOT_MINE  # goes on to the window
    assert p.press(int(K.Key_Return), NONE, 3, 0) == NOT_MINE  # Enter opens: the view's
    assert p.press(int(K.Key_Right), CTRL, 3, 0) == NOT_MINE  # the next song
    assert a_list([]).press(int(K.Key_Down), NONE, 3, -1) == -1  # an empty grid


# ---------- what the selection stands for ----------


def test_the_selection_is_its_songs_in_the_lists_order_each_once_and_plays_from_the_first():
    songs = {1: [11, 12], 2: [21, 12], 3: [31]}  # 12 in two of them (a song of two genres)
    p = a_list([3, 1, 2], songs)
    assert p.selected_songs() == [] and p.queue_from_selection() == ([], "0 albums")
    p.tap(2, False, False, True)
    assert p.queue_from_selection() == ([21, 12], "name 2")  # one: its name
    p.tap(1, True, False, True)
    p.tap(0, True, False, True)
    assert p.selected_songs() == [31, 11, 12, 21]  # the list's order, not the clicks'
    assert p.queue_from_selection() == ([31, 11, 12, 21], "3 albums")
    # where the queue says one comes from, when that isn't its name (an album's title alone)
    titled = picks.Picks(lambda: [1, 2], lambda k: (songs[k], f"name {k}"), "album", "albums",
                         source=lambda k: f"title {k}")  # fmt: skip
    titled.tap(1, False, False, True)
    assert titled.queue_from_selection() == ([21, 12], "title 2")
    titled.selectAll()
    assert titled.queue_from_selection() == ([11, 12, 21], "2 albums")
    assert edittags.target_of(p) == ([31, 11, 12, 21], "4 songs")  # Add to playlist's


def test_a_drag_carries_the_selection_when_the_one_dragged_is_in_it_else_that_one_alone():
    """R6.10, #156 item 4, as Folders' drag: dragged while selected, an album carries every one
    selected, their songs each once in the list's order and their names; one not selected
    carries only itself, whatever else is selected."""
    songs = {1: [11, 12], 2: [21, 12], 3: [31]}
    p = a_list([3, 1, 2], songs)
    assert p.carried(1) == ([11, 12], ["name 1"])  # nothing selected: itself
    p.tap(2, False, False, True)
    p.tap(0, True, False, True)
    assert p.carried(2) == ([31, 21, 12], ["name 3", "name 2"])  # the list's order
    assert p.carried(3) == p.carried(2)
    assert p.carried(1) == ([11, 12], ["name 1"])  # not selected: itself alone
    assert p.selected() == [3, 2]  # a drag leaves the selection as it is


def test_what_is_gone_from_the_list_leaves_the_selection(qtbot):
    keys = [1, 2, 3]
    p = picks.Picks(lambda: keys, lambda k: ([], ""), "album", "albums")
    p.selectAll()
    p.keep()  # read again, the same: nothing said
    keys[:] = [3, 1]
    with qtbot.waitSignal(p.selectionChanged, timeout=WAIT):
        p.keep()
    assert p.selected() == [3, 1] and not p.has(2)


# ---------- in the models ----------


def roles(model, n):
    names = {bytes(v).decode(): k for k, v in model.roleNames().items()}
    return {name: model.data(model.index(n, 0), role) for name, role in names.items()}


def test_albums_say_which_are_selected_and_stand_for_their_songs_by_disc_and_track(index, qtbot):
    m = models.AlbumsModel(index.read)
    m.reload()
    p = m.property("picks")
    assert [m.row(i)["title"] for i in range(m.count)] == [
        "Kindling", "Salt & Ember", "Northbound Static"]  # fmt: skip
    with qtbot.waitSignal(m.dataChanged, timeout=WAIT):
        p.tap(1, False, False, True)
    assert [roles(m, i)["selected"] for i in range(3)] == [False, True, False]
    assert p.selected_songs() == [song(index, "MO/S1.mp3"), song(index, "MO/S2.mp3")]
    assert p.queue_from_selection()[1] == "Salt & Ember"  # its title alone, as its Play (#156)
    assert p.carried(m.row(1)["albumId"])[1] == ["Salt & Ember · Mara Okafor"]  # the drag's card
    p.tap(0, True, False, True)
    assert p.property("text") == "2 albums"
    m.filter_genre("Soul")  # read again: Kindling's genre is Folk, gone from the list
    assert [m.row(i)["title"] for i in range(m.count)] == ["Salt & Ember"]
    assert p.selected() == [m.row(0)["albumId"]] and p.property("count") == 1


def test_artists_say_which_are_selected_and_stand_for_their_songs(index):
    m = models.ArtistsModel(index.read)
    m.reload()
    p = m.property("picks")
    names = [m.row(i)["name"] for i in range(m.count)]
    assert names == ["Mara Okafor", "The Paper Lanterns"]
    p.tap(1, False, False, True)
    assert [roles(m, i)["selected"] for i in range(2)] == [False, True]
    assert p.selected_songs() == [song(index, "PL/1.mp3")]
    assert p.property("text") == "1 artist"


def test_genres_say_which_are_selected_and_a_song_of_two_is_played_once(index, qtbot):
    m = GenresModel(index.read)
    m.sort_by("name")
    assert [m.name_at(i) for i in range(m.rowCount())] == ["Folk", "Indie Rock", "Soul"]
    p = m.property("picks")
    with qtbot.waitSignal(m.dataChanged, timeout=WAIT):
        p.tap(0, False, False, True)
    p.tap(2, True, False, True)
    assert [roles(m, i)["selected"] for i in range(3)] == [True, False, True]
    assert sorted(p.selected_songs()) == sorted(
        song(index, s) for s in ("MO/S2.mp3", "MO/K1.mp3", "MO/S1.mp3"))  # fmt: skip
    assert len(p.selected_songs()) == 3 and p.property("text") == "2 genres"
    assert m.data(m.index(9, 0), Qt.ItemDataRole.UserRole + 5) is None
    m.sort_by("songs")  # the same genres in another order: still selected
    assert sorted(p.selected()) == ["Folk", "Soul"]


def test_a_libraries_views_and_pages_open_what_a_double_click_opens(index, tmp_path):
    lib = bridges.Library(
        str(tmp_path / "Music"), index, str(tmp_path), lambda: ThreadPoolExecutor(2)
    )
    albums, artists, genres = (lib.property(n).property("picks")
                               for n in ("albums", "artists", "genreList"))  # fmt: skip
    lib.property("albums").reload()
    albums.activate(0)
    assert lib.property("view") == "album" and lib.property("album").property("title") == "Kindling"
    lib.show("artists")
    lib.property("artists").reload()
    artists.activate(1)
    assert lib.property("view") == "artist"
    page = lib.property("artist").property("albums")
    assert page.count == 1
    page.property("picks").tap(0, False, False, False)  # off: a click opens
    assert lib.property("view") == "album"
    assert lib.property("album").property("title") == "Northbound Static"
    lib.show("genres")
    genres.activate(0)
    assert lib.property("view") == "genre"


def test_with_the_setting_off_a_click_opens_a_folder_and_selects_a_file(index, qapp):
    view = FolderView(index.read)
    model = view.property("model")
    rows = [model.row(i)["path"] for i in range(model.rowCount())]
    assert rows == ["MO", "PL"]
    view.tap(1, False, False, True)  # on: a click selects
    assert model.is_selected(1) and view.property("path") == ""
    view.tap(0, True, False, False)  # off, Ctrl-click selects
    assert model.is_selected(0)
    view.tap(0, False, False, False)  # off, a click opens
    assert view.property("path") == "MO"
    first = model.row(0)["path"]
    assert first == "MO/S1.mp3"  # its track 1 before K1, which has none (#165)
    view.tap(0, False, False, False)  # a file: selected either way
    assert model.is_selected(0) and view.property("path") == "MO"
    model.wait()
