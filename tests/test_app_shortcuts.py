"""Every key MusiKata answers (src/musikata/shortcuts.py; R6.9, #143): the Keyboard shortcuts sheet
(F1, X08) and docs/keyboard-shortcuts.md built from one list, so the two agree row for row; the
keys #143 adds (F1 the sheet, F2 Edit tags, F3 and Ctrl+F search, F5 Rescan library, F11 full
screen, Ctrl+M minimize, Ctrl+L the playing song in its list, Ctrl+N New playlist), each doing
what its row says and none of them acting behind a dialog.

Why: a page of keys that the app no longer answers, or a sheet that leaves out a key, is worse
than none; two hand-kept copies drift at the first change."""

import os
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QUrl
from PySide6.QtGui import QKeyEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, bridges, shortcuts, titlebar

PAGE = os.path.join(os.path.dirname(__file__), "..", "docs", "keyboard-shortcuts.md")
CTRL = Qt.KeyboardModifier.ControlModifier
PLAIN = Qt.KeyboardModifier.NoModifier
K = Qt.Key


def sections(text):
    """The page's "MusiKata's keys": each ### heading and the text under it."""
    ours = text.split("## MusiKata's keys", 1)[1].split("\n## ", 1)[0]
    return dict(re.findall(r"^### (.+?)\n(.*?)(?=^### |\Z)", ours, re.M | re.S))


def test_the_pages_tables_are_the_sheets_rows_group_for_group():
    """The page's "MusiKata's keys" holds a heading per group, in the sheet's order, each with
    the group's table and nothing else in a table."""
    with open(PAGE, encoding="utf-8") as f:
        found = sections(f.read())
    assert list(found) == [g.title for g in shortcuts.GROUPS]
    for g in shortcuts.GROUPS:
        tables = re.findall(r"^\|.*(?:\n\|.*)*", found[g.title], re.M)
        assert tables == [shortcuts.table(g)], g.title


def test_every_key_is_written_in_words():
    """Keys in words (Ctrl, Alt, Cmd, Shift, Up), never ⌘ ⌥ ⇧ ⌫ or arrows."""
    glyphs = re.compile("[⌘⌥⇧⌃⌫⌦←→↑↓]")
    for g in shortcuts.GROUPS:
        assert not glyphs.search(g.note + g.mac_note + g.aside)
        for r in g.rows:
            assert not glyphs.search(r.action + r.keys + r.on_mac + r.sheet), r
            assert "Cmd" not in r.keys and "Ctrl+" not in r.on_mac.replace("Ctrl+Cmd", ""), r


@pytest.mark.parametrize(
    ("keys", "drawn"),
    [
        ("Space", ["[Space]"]),
        ("Ctrl+Right / Ctrl+Left", ["[Ctrl+Right]", "/", "[Ctrl+Left]"]),
        ("/ or F3 or Ctrl+F", ["[/]", "or", "[F3]", "or", "[Ctrl+F]"]),
        ("Arrow keys, Home, End", ["[Arrow keys]", ",", "[Home]", ",", "[End]"]),
        ("Ctrl+1 to Ctrl+5", ["[Ctrl+1]", "to", "[Ctrl+5]"]),
        ("Ctrl+, or F9", ["[Ctrl+,]", "or", "[F9]"]),  # Ctrl+,'s comma is the key's
        ("Ctrl++ / Ctrl+-", ["[Ctrl++]", "/", "[Ctrl+-]"]),
        ("Shift+arrow keys", ["[Shift+arrow keys]"]),
    ],
)
def test_keys_are_drawn_as_keycaps_with_the_words_that_join_them(keys, drawn):
    got = shortcuts.caps(keys)
    assert [f"[{c['text']}]" if c["key"] else c["text"] for c in got] == drawn


def test_the_sheet_shows_the_platforms_keys_in_two_columns():
    linux, mac = shortcuts.sheet_columns(False), shortcuts.sheet_columns(True)
    assert [g["title"] for g in linux[0]] == ["Playing", "Library and lists"]
    assert [g["title"] for g in linux[1]] == [
        "The window", "In the mini player", "In the equalizer's curve"
    ]  # fmt: skip

    def row(columns, text):
        found = [r for c in columns for g in c for r in g["rows"] if r["text"] == text]
        return " ".join(c["text"] for c in found[0]["caps"])

    assert row(linux, "Full screen") == "F11" and row(mac, "Full screen") == "Ctrl+Cmd+F"
    assert row(linux, "Edit tags") == "F2 or Ctrl+E" and row(mac, "Edit tags") == "F2 or Cmd+E"
    # the sheet's shorter words where the page's don't fit
    assert row(linux, "Remove from a playlist, or move to the trash") == "Delete"
    mini = linux[1][1]
    assert "Ctrl+Right" in mini["note"] and "Cmd+Right" in mac[1][1]["note"]
    assert linux[1][2]["aside"] == "a band's handle focused"


def test_the_sheet_opens_closes_and_toggles(qapp):
    sheet = shortcuts.Sheet(mac=False)
    assert not sheet.property("opened")
    sheet.toggle()
    assert sheet.property("opened")
    sheet.toggle()
    sheet.open()
    sheet.close()
    assert not sheet.property("opened")
    sheet.go({"view": "albums", "shortcuts": True})
    assert sheet.property("opened")
    sheet.go({"view": "albums"})
    assert not sheet.property("opened")


def test_full_screens_key_and_what_it_does():
    """F11, and on macOS Ctrl+Cmd+F (Qt's Ctrl+Meta+F); out of full screen to how it was."""
    assert titlebar.full_screen_key("linux") == "F11" == titlebar.full_screen_key("win32")
    assert titlebar.full_screen_key("darwin") == "Ctrl+Meta+F"
    assert titlebar.full_screen_action("windowed", "windowed") == "full"
    assert titlebar.full_screen_action("maximized", "windowed") == "full"
    assert titlebar.full_screen_action("fullscreen", "maximized") == "maximize"
    assert titlebar.full_screen_action("fullscreen", "windowed") == "restore"


def test_ctrl_l_shows_the_playing_song_in_the_list_open_else_on_its_album():
    assert bridges.playing_shown_where([False, True], True) == "here"
    assert bridges.playing_shown_where([], True) == "album"
    assert bridges.playing_shown_where([False], False) == "none"


# ---------- in the window ----------


class Actions:
    """The window's actions, written down rather than done."""

    def __init__(self):
        self.done = []

    def __getattr__(self, name):
        return lambda *_: self.done.append(name)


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
    s.window.show()
    s.window.requestActivate()
    QTest.qWaitForWindowExposed(s.window)
    yield s
    s.close()


def press(shell, key, modifiers=PLAIN):
    QTest.keyClick(shell.window, key, modifiers)


def test_f1_opens_the_sheet_with_every_row_and_f1_or_escape_closes_it(shell, qtbot, qtlog):
    sheet = shell.shortcuts
    press(shell, K.Key_F1)
    qtbot.waitUntil(lambda: sheet.property("opened"), timeout=WAIT)
    rows = [i for i in tree.walk(shell.window.contentItem()) if i.objectName() == "shortcutRow"]
    assert len(rows) == sum(len(g.rows) for g in shortcuts.GROUPS)
    assert shell.window.property("modal")  # nothing behind it takes a key
    press(shell, K.Key_F1)
    assert not sheet.property("opened")
    press(shell, K.Key_F1)
    qtbot.waitUntil(lambda: sheet.property("opened"), timeout=WAIT)
    press(shell, K.Key_Escape)
    qtbot.waitUntil(lambda: not sheet.property("opened"), timeout=WAIT)
    shell.about.open()  # under another dialog, F1 waits
    press(shell, K.Key_F1)
    assert not sheet.property("opened")
    assert not [r for r in qtlog.records if "qml" in r.message.lower()]


def test_the_new_keys_do_what_their_rows_say(shell, qtbot):
    lib, lists = shell.library, shell.playlists
    lib.show("songs")
    songs = lib.property("songs")
    qtbot.waitUntil(lambda: songs.rowCount() == 4, timeout=WAIT)
    field = tree.one(shell.window.contentItem(), "search")
    for key, held in ((K.Key_F3, PLAIN), (K.Key_F, CTRL)):  # search, as / does
        shell.window.contentItem().forceActiveFocus()
        press(shell, key, held)
        qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    shell.window.contentItem().forceActiveFocus()
    songs.selectAll()
    press(shell, K.Key_F2)  # Edit tags, as Ctrl+E
    qtbot.waitUntil(lambda: shell.edit.property("opened"), timeout=WAIT)
    shell.edit.close()
    press(shell, K.Key_N, CTRL)  # New playlist, opened with its name to edit
    qtbot.waitUntil(lambda: lib.property("view") == "playlist", timeout=WAIT)
    qtbot.waitUntil(lambda: lists.property("editing") >= 0, timeout=WAIT)
    with qtbot.waitSignal(lib.scanningChanged, timeout=WAIT):
        press(shell, K.Key_F5)  # Rescan library
    qtbot.waitUntil(lambda: not lib.property("scanning"), timeout=WAIT)
    actions = Actions()
    shell.title_bar._actions = actions
    press(shell, K.Key_F11)
    press(shell, K.Key_M, CTRL)
    assert actions.done == ["full_screen", "minimize"]


def test_ctrl_l_selects_the_playing_song_where_it_is_listed_or_on_its_album(shell, qtbot):
    lib = shell.library
    lib.show_playing("Lumen Drift/Glass Harbor/02 Song 2.flac")
    lib.show("albums")
    press(shell, K.Key_L, CTRL)  # not listed in Albums: its album's page
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    tracks = lib.property("album").property("songs")
    qtbot.waitUntil(lambda: len(tracks.selected_songs()) == 1, timeout=WAIT)
    song = tracks.selected_songs()[0]
    lib.show("songs")
    songs = lib.property("songs")
    qtbot.waitUntil(lambda: songs.rowCount() == 4, timeout=WAIT)
    press(shell, K.Key_L, CTRL)  # listed here: selected where it is
    qtbot.waitUntil(lambda: songs.selected_songs() == [song], timeout=WAIT)
    assert lib.property("view") == "songs"


def test_no_new_key_acts_behind_a_dialog(shell, qtbot):
    lib = shell.library
    lib.show("songs")
    songs = lib.property("songs")
    qtbot.waitUntil(lambda: songs.rowCount() == 4, timeout=WAIT)
    songs.selectAll()
    lib.show_playing("Mara Okafor/Kindling/01 Ember.flac")
    shell.about.open()
    qtbot.waitUntil(lambda: shell.window.property("modal"), timeout=WAIT)
    for key, held in ((K.Key_F2, PLAIN), (K.Key_N, CTRL), (K.Key_L, CTRL), (K.Key_F5, PLAIN)):
        press(shell, key, held)
    assert not shell.edit.property("opened") and lib.property("view") == "songs"
    assert not lib.property("scanning")


def test_no_new_key_is_one_a_text_box_uses(qapp):
    """A text box claims the keys it uses before the window's shortcuts (a ShortcutOverride it
    accepts: Ctrl+A, Ctrl+Z, Backspace); it claims none of #143's, so none of them takes a key
    from what is being typed."""
    engine = QQmlEngine()
    c = QQmlComponent(engine)
    c.setData(b"import QtQuick\nTextInput { text: 'Glass Harbor'; focus: true }", QUrl())
    box = c.create()

    def claims(key, held=PLAIN):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, held)
        event.ignore()
        QCoreApplication.sendEvent(box, event)
        return event.isAccepted()

    assert claims(K.Key_A, CTRL) and claims(K.Key_Z, CTRL) and claims(K.Key_Backspace)
    for key, held in ((K.Key_F1, PLAIN), (K.Key_F2, PLAIN), (K.Key_F3, PLAIN), (K.Key_F5, PLAIN),
                      (K.Key_F11, PLAIN), (K.Key_F, CTRL), (K.Key_L, CTRL), (K.Key_M, CTRL),
                      (K.Key_N, CTRL)):  # fmt: skip
        assert not claims(key, held), key


def test_the_more_menu_offers_keyboard_shortcuts_after_the_theme():
    """R6.6, X07: read from the source, as a menu (a Popup) isn't touched from Python."""
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    assert (
        0 < menu.index('"themeItem"') < menu.index('"shortcutsItem"') < menu.index('"showAppLog"')
    )
    item = tree.qml_item(menu, "shortcutsItem")
    assert 'qsTr("Keyboard shortcuts")' in item and "header.shortcuts.open()" in item
    assert "shortcuts: win.shortcuts" in tree.qml("Main.qml")
